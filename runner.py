#!/usr/bin/env python3
"""Architecture-neutral black-box benchmark runner for ime-bench (ime-bench-proto/1).

Drives any IME adapter (librime, custom C/Rust/Python engine, or any stdio JSONL
CLI) across the independent benchmark suites and grades results declaratively
against config/gating_rubric.json.

Zero hardcoded engine paths or dataset sizes: all suites, configs, and thresholds
are loaded from suites.json and CLI flags.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import platform
import queue
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

BENCH_ROOT = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# Pure metrics utilities
# ---------------------------------------------------------------------------

def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost))
        prev = cur
    return prev[-1]


def percentile(vals: List[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = math.ceil(len(s) * p) - 1
    return s[max(0, min(idx, len(s) - 1))]


def one_minus_cer(edits: int, chars: int) -> float:
    return round(max(0.0, 1.0 - edits / max(chars, 1)), 4)


def _rate(hits: int, n: int) -> Optional[float]:
    return round(hits / n, 4) if n else None


def latency_summary_ms(lats_ns: List[int]) -> dict:
    if not lats_ns:
        return {"n": 0, "p50": None, "p95": None, "p99": None, "max": None, "avg": None}
    ms = [x / 1_000_000.0 for x in lats_ns]
    return {
        "n": len(ms),
        "p50": round(percentile(ms, 0.50), 3),
        "p95": round(percentile(ms, 0.95), 3),
        "p99": round(percentile(ms, 0.99), 3),
        "max": round(max(ms), 3),
        "avg": round(sum(ms) / len(ms), 3),
    }


def has_ascii_alpha(s: str) -> bool:
    return any(("a" <= c <= "z") or ("A" <= c <= "Z") for c in s)


def _page_rank(candidates: List[str], gold: str, page_size: int) -> Optional[int]:
    try:
        return candidates.index(gold, 0, page_size) + 1
    except ValueError:
        return None


def page_metrics(hits: List[int], n: int) -> dict:
    """MRR uses all sentences, so moving a hit to first place never lowers it."""
    first = hits[0]
    on_page = sum(hits)
    rr = sum(count / rank for rank, count in enumerate(hits, 1))
    return {
        "page_rank_hits": hits,
        "space_commit_rate": round(first / n, 4) if n else None,
        "top3_rate": round(sum(hits[:3]) / n, 4) if n and len(hits) >= 3 else None,
        "page1_reachability": round(on_page / n, 4) if n else None,
        "page1_mrr": round(rr / n, 6) if n else None,
        "rescue_rate": round((on_page - first) / (n - first), 4) if n > first else None,
    }


def _display_page(hits: List[int], n: int) -> dict:
    page = page_metrics(hits, n)
    return {
        "top1": page["space_commit_rate"],
        "top3": page["top3_rate"],
        "top5": page["page1_reachability"],
        "page_rank_hits": hits,
        "page1_mrr": page["page1_mrr"],
    }


def compute_prefix_churn(top1_trace: List[str]) -> Tuple[int, int]:
    """Count non-monotonic prefix rewrites across consecutive keystrokes.

    Returns `(churn_events, transitions_checked)`.
    A transition `t-1 -> t` counts as churn when `len(prev) >= 2` and the
    settled prefix `prev[:-1]` is NOT a prefix of `curr` (excluding empty).
    """
    churn = 0
    total = 0
    for i in range(1, len(top1_trace)):
        prev = top1_trace[i - 1]
        curr = top1_trace[i]
        if len(prev) >= 2 and curr:
            total += 1
            if not curr.startswith(prev[:-1]):
                churn += 1
    return churn, total


def load_jsonl(path: Path) -> List[dict]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def load_public_tsv(path: Path) -> List[dict]:
    rows: List[dict] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        cols = ln.split("\t")
        if len(cols) < 4:
            continue
        rows.append({
            "source": cols[0].strip(),
            "gold": cols[1].strip(),
            "input": cols[2].strip(),
            "context": cols[3],
            "meta": cols[4].strip() if len(cols) > 4 else "",
        })
    return rows


def load_han_readings(path: Path) -> Dict[str, Tuple[str, ...]]:
    out: Dict[str, Tuple[str, ...]] = {}
    if not path.exists():
        return out
    for ln in path.read_text(encoding="utf-8").splitlines():
        if "\t" not in ln:
            continue
        ch, syls = ln.split("\t", 1)
        out[ch] = tuple(s for s in syls.split(",") if s)
    return out


def load_hotwords_tsv(path: Path) -> Set[str]:
    """Load surface forms from column 0 of an optional hotwords TSV for overlap auditing."""
    out: Set[str] = set()
    for ln in path.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        surface = s.split("\t", 1)[0].strip()
        if surface:
            out.add(surface)
    return out


def is_false_typo_correction(
    top1: str,
    gold: str,
    clean_input: str,
    han_readings: Dict[str, Tuple[str, ...]],
) -> bool:
    """True iff `top1` violates the clean typed pinyin (reading-changing over-correction).

    Distinguishes genuine false typo correction (e.g., `dunhuo` -> `断货` whose valid
    readings cannot spell `dunhuo`) from exact-homophone errors (`zhijia` -> `支架`),
    segmentation errors (`guandefangjia` -> `管的房价`), or valid partial prefixes.
    """
    if not top1 or top1 == gold or not han_readings:
        return False
    inp = clean_input.replace("'", "").lower()
    n = len(top1)
    m = len(inp)
    # DP over (char_idx, input_pos): can top1[i:] match a prefix of inp[pos:] (or full inp)?
    reachable = {0}
    for ch in top1:
        nxt = set()
        if ch in han_readings:
            syls = han_readings[ch]
            for pos in reachable:
                for sy in syls:
                    if inp.startswith(sy, pos):
                        nxt.add(pos + len(sy))
                    elif "v" in sy:
                        alt = sy.replace("v", "u")
                        if inp.startswith(alt, pos):
                            nxt.add(pos + len(alt))
        elif ch.isascii():
            cl = ch.lower()
            for pos in reachable:
                if pos < m and inp[pos] == cl:
                    nxt.add(pos + 1)
        else:
            # Unknown rare CJK char not in BMP table: do not falsely accuse engine
            return False
        if not nxt:
            return True
        reachable = nxt
    return False


# ---------------------------------------------------------------------------
# Black-box EngineClient (ime-bench-proto v1 over stdio)
# ---------------------------------------------------------------------------

class _FdLineReader:
    """Select-based line reader over a raw pipe fd (avoids TextIOWrapper buffering with select)."""

    def __init__(self, stream: Any) -> None:
        self._fd = stream.fileno()
        self._buf = bytearray()
        self._eof = False

    def readline(self, timeout_s: Optional[float]) -> Optional[str]:
        deadline = (time.monotonic() + timeout_s) if (timeout_s is not None and timeout_s > 0) else None
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                raw = bytes(self._buf[: nl + 1])
                del self._buf[: nl + 1]
                return raw.decode("utf-8", errors="replace")
            if self._eof:
                if self._buf:
                    raw = bytes(self._buf)
                    self._buf.clear()
                    return raw.decode("utf-8", errors="replace")
                return ""
            wait = None
            if deadline is not None:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    return None
            rlist, _, _ = select.select([self._fd], [], [], wait)
            if not rlist:
                return None
            chunk = os.read(self._fd, 65536)
            if not chunk:
                self._eof = True
            else:
                self._buf.extend(chunk)


class EngineClient:
    def __init__(
        self,
        cmd: List[str],
        cwd: Optional[Path] = None,
        tmp_dir: Optional[tempfile.TemporaryDirectory] = None,
        timeout_s: float = 60.0,
        env: Optional[Dict[str, str]] = None,
        fast_stateless: bool = False,
    ) -> None:
        self.cmd = list(cmd)
        self.cwd = cwd
        self.timeout_s = timeout_s
        self.fast_stateless = fast_stateless
        self._tmp_dir = tmp_dir
        self._stderr_file: Optional[Any] = None
        self.proc: Optional[subprocess.Popen] = None
        self._reader: Optional[_FdLineReader] = None
        try:
            self._stderr_file = tempfile.TemporaryFile(mode="w+b")
            self.proc = subprocess.Popen(
                self.cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr_file,
                cwd=str(cwd) if cwd else None,
                env=env,
            )
            assert self.proc.stdin is not None and self.proc.stdout is not None
            self._reader = _FdLineReader(self.proc.stdout)
            self.info = self.call({"op": "ping"})
            self.capabilities: Dict[str, bool] = dict(self.info.get("capabilities", {}))
        except BaseException:
            self.close()
            raise

    def _read_stderr_tail(self, max_bytes: int = 8192) -> str:
        if self._stderr_file is None:
            return ""
        try:
            self._stderr_file.flush()
            self._stderr_file.seek(0, os.SEEK_END)
            size = self._stderr_file.tell()
            self._stderr_file.seek(max(0, size - max_bytes))
            return self._stderr_file.read().decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    def call(self, req: dict, timeout_s: Optional[float] = None) -> dict:
        assert self.proc is not None and self.proc.stdin is not None and self._reader is not None
        eff_timeout = self.timeout_s if timeout_s is None else timeout_s
        payload = (json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self.proc.stdin.write(payload)
            self.proc.stdin.flush()
        except BrokenPipeError as exc:
            err = self._read_stderr_tail()
            raise RuntimeError(f"Adapter pipe closed (cmd={self.cmd}): {err}") from exc
        line = self._reader.readline(timeout_s=eff_timeout)
        if line is None:
            err = self._read_stderr_tail()
            raise TimeoutError(
                f"Adapter timed out after {eff_timeout}s on op={req.get('op')!r} (cmd={self.cmd}): {err}"
            )
        if not line:
            err = self._read_stderr_tail()
            raise RuntimeError(f"Adapter exited unexpectedly (cmd={self.cmd}): {err}")
        response = json.loads(line)
        if not response.get("ok"):
            raise RuntimeError(f"Adapter failed on {req['op']}: {response.get('error', 'no acknowledgement')}")
        return response

    def reset_session(self) -> dict:
        return self.call({"op": "reset_session"})

    def set_context(self, text: Optional[str], app_bucket: Optional[str] = None) -> dict:
        req: dict = {"op": "set_context", "text": text}
        if app_bucket is not None:
            req["app_bucket"] = app_bucket
        return self.call(req)

    def push_external(self, text: str) -> dict:
        return self.call({"op": "push_external", "text": text})

    def set_fuzzy(self, rules: List[str]) -> dict:
        return self.call({"op": "set_fuzzy", "rules": rules})

    def push_key(self, ch: str) -> dict:
        return self.call({"op": "push_key", "ch": ch})

    def push_keys(self, text: str, top_k: int = 10, trace_top1: bool = False, fast: bool = False) -> dict:
        req: dict = {"op": "push_keys", "text": text, "top_k": top_k, "trace_top1": trace_top1}
        if fast and not trace_top1 and self.capabilities.get("fast_batch", False):
            req["fast"] = True
        return self.call(req)

    def backspace(self) -> dict:
        return self.call({"op": "backspace"})

    def clear(self) -> dict:
        return self.call({"op": "clear"})

    def candidates(self, max_k: int = 30) -> dict:
        return self.call({"op": "candidates", "max_k": max_k})

    def select(self, index: int) -> dict:
        return self.call({"op": "select", "index": index})

    def commit(self, index: int = 0) -> dict:
        return self.call({"op": "commit", "index": index})

    def commit_raw(self) -> dict:
        return self.call({"op": "commit_raw"})

    def forget(self, index: int = 0) -> dict:
        return self.call({"op": "forget", "index": index})

    def mem_stats(self) -> dict:
        return self.call({"op": "mem_stats"}).get("mem", {})

    def close(self) -> None:
        proc = self.proc
        if proc is not None:
            try:
                if proc.poll() is None and self._reader is not None:
                    self.call({"op": "quit"}, timeout_s=2.0)
            except Exception:
                pass
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            try:
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
            self.proc = None
        if self._stderr_file is not None:
            try:
                self._stderr_file.close()
            except Exception:
                pass
            self._stderr_file = None
        if self._tmp_dir is not None:
            try:
                self._tmp_dir.cleanup()
            except Exception:
                pass
            self._tmp_dir = None

    def __enter__(self) -> "EngineClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

def prepare_clean_rime_userdir(src_user: Path, tmp_dir: Path) -> Path:
    """Create a clean isolated copy of a Rime userdir with zero userdb pollution."""
    dst = tmp_dir / "rime_user"
    dst.mkdir(parents=True, exist_ok=True)
    for item in src_user.iterdir():
        if item.name.endswith(".userdb") or item.name in ("user.yaml", ".git", ".github"):
            continue
        target = dst / item.name
        if item.suffix == ".gram" or item.name in ("build", "cn_dicts", "en_dicts", "opencc"):
            os.symlink(item.resolve(), target)
        elif item.is_dir():
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)
    return dst


# ---------------------------------------------------------------------------
# Interactive target selection helper (used in person_safe & ux_sys)
# ---------------------------------------------------------------------------

def select_target_interactively(
    client: EngineClient,
    gold: str,
    input_str: str,
    context: Optional[str] = "",
    page_size: int = 5,
    max_k: int = 60,
    trace_top1: bool = False,
) -> dict:
    """Type `input_str` and greedily select longest matching prefix of `gold` until committed."""
    client.clear()
    if client.capabilities.get("context", False):
        client.set_context(context)
    res = client.push_keys(input_str, top_k=max_k, trace_top1=trace_top1)
    key_lats = res.get("key_lats_ns", [])
    top1_trace = res.get("top1_trace", [])
    cands = [c["text"] for c in res.get("candidates", [])]

    # Only the initial list counts. A prefix assembled across several selections
    # can recover a sentence, but cannot earn a first-page hit.
    page_rank = _page_rank(cands, gold, page_size)

    remaining = gold
    select_keys = 0
    final_commit_lats_ns: List[int] = []
    prefix_lock_lats_ns: List[int] = []
    committed_text = ""
    ok = False
    is_composing = bool(res.get("is_composing", True))

    for _ in range(len(gold) + 3):
        if not is_composing:
            ok = (committed_text == gold)
            break
        if not cands:
            c_resp = client.candidates(max_k=max_k)
            cands = [c["text"] for c in c_resp.get("candidates", [])]
            is_composing = bool(c_resp.get("is_composing", False))
            if not is_composing:
                ok = (committed_text == gold)
                break
        best_idx: Optional[int] = None
        best_len = -1
        for idx, text in enumerate(cands):
            if text and remaining.startswith(text) and len(text) > best_len:
                best_len = len(text)
                best_idx = idx
                if best_len == len(remaining):
                    break
        if best_idx is None:
            client.clear()
            break
        chosen = cands[best_idx]
        select_keys += (best_idx // page_size) + 1
        s_resp = client.select(best_idx)
        latency = int(s_resp["lat_ns"])
        remaining = remaining[len(chosen):]
        is_composing = bool(s_resp.get("is_composing", False))
        if s_resp.get("committed") is not None:
            committed_text += s_resp["committed"]
            if not is_composing:
                final_commit_lats_ns.append(latency)
        elif is_composing:
            prefix_lock_lats_ns.append(latency)
        if not is_composing:
            ok = committed_text == gold
            break
        cands = []

    return {
        "ok": ok,
        "page_rank": page_rank if ok and select_keys == 1 else None,
        "select_keys": select_keys,
        "input_keys": len(input_str),
        "gold_chars": len(gold),
        "key_lats_ns": key_lats,
        "final_commit_lats_ns": final_commit_lats_ns,
        "prefix_lock_lats_ns": prefix_lock_lats_ns,
        "top1_trace": top1_trace,
    }


def worker_env(n_workers: int) -> Optional[Dict[str, str]]:
    """Pin each parallel adapter process to 1 kernel thread to avoid cross-process spin contention."""
    if n_workers <= 1 or "IME_BENCH_KERNEL_THREADS" in os.environ:
        return None
    return {**os.environ, "IME_BENCH_KERNEL_THREADS": "1"}


def eval_stateless_batch(
    clients: List[EngineClient],
    queries: List[Tuple[str, str, int, List[str]]],
    has_ctx: bool,
    has_fuzzy: bool,
    fast_dev: Optional[bool] = None,
) -> List[List[str]]:
    """Run stateless `(input, context, top_k, fuzzy_rules)` queries across reusable worker clients.

    Preserves exact input order and never commits (pure push_keys + clear).
    Groups contiguous `(fuzzy_rules, context)` runs to avoid redundant LM context prefills and
    dispatches micro-batches dynamically to eliminate tail stragglers across workers.
    """
    n = len(queries)
    if n == 0:
        return []
    w = max(1, min(len(clients), n))

    # Group by (fuzzy_rules, context) so identical contexts stay together on the same worker
    # and skip redundant 10-layer context prefills (e.g. 6 abbrev cells sharing one context).
    grouped: Dict[Tuple[Tuple[str, ...], str], List[int]] = {}
    for idx, (_, ctx, _, frules) in enumerate(queries):
        key = (tuple(frules) if has_fuzzy else (), ctx if has_ctx else "")
        grouped.setdefault(key, []).append(idx)

    # Split groups into small micro-batches (<=4) ordered longest-first (LPT) so fast P-cores
    # never stall waiting on a slow E-core straggler at the tail of a batch.
    target_batch = max(1, min(4, n // (w * 4) if w > 1 else n))
    tasks: List[List[int]] = []
    cur_batch: List[int] = []
    for idxs in grouped.values():
        if len(idxs) > target_batch:
            if cur_batch:
                tasks.append(cur_batch)
                cur_batch = []
            for i in range(0, len(idxs), target_batch):
                tasks.append(idxs[i : i + target_batch])
        else:
            if cur_batch and len(cur_batch) + len(idxs) > target_batch:
                tasks.append(cur_batch)
                cur_batch = []
            cur_batch.extend(idxs)
    if cur_batch:
        tasks.append(cur_batch)
    if w > 1 and len(tasks) > w:
        tasks.sort(key=lambda b: sum(len(queries[i][0]) for i in b), reverse=True)

    out: List[List[str]] = [[] for _ in range(n)]
    _UNSET = object()

    def run_worker(cli: EngineClient, q: "queue.Queue[Optional[List[int]]]") -> None:
        cur_fuzzy: Optional[Tuple[str, ...]] = None
        cur_ctx: Any = _UNSET
        while True:
            batch = q.get()
            if batch is None:
                break
            for idx in batch:
                inp, ctx, top_k, frules = queries[idx]
                ft = tuple(frules)
                if has_fuzzy and ft != cur_fuzzy:
                    cli.set_fuzzy(list(ft))
                    cur_fuzzy = ft
                cli.clear()
                if has_ctx and ctx != cur_ctx:
                    cli.set_context(ctx)
                    cur_ctx = ctx
                use_fast = cli.fast_stateless if fast_dev is None else fast_dev
                res = cli.push_keys(inp, top_k=top_k, fast=use_fast)
                out[idx] = [c["text"] for c in res.get("candidates", [])]
        if has_fuzzy and cur_fuzzy:
            cli.set_fuzzy([])
        cli.clear()

    if w == 1:
        q1: "queue.Queue[Optional[List[int]]]" = queue.Queue()
        for t in tasks:
            q1.put(t)
        q1.put(None)
        run_worker(clients[0], q1)
        return out

    work_q: "queue.Queue[Optional[List[int]]]" = queue.Queue()
    for t in tasks:
        work_q.put(t)
    for _ in range(w):
        work_q.put(None)
    with ThreadPoolExecutor(max_workers=w) as ex:
        futs = [ex.submit(run_worker, cli, work_q) for cli in clients[:w]]
        for f in futs:
            f.result()
    return out


# ---------------------------------------------------------------------------
# Suite 0: public_ext (External Public Chinese IME Benchmarks)
# ---------------------------------------------------------------------------

def _stratified_sample_rows(rows: List[dict], limit: int) -> List[dict]:
    if limit <= 0 or len(rows) <= limit:
        return rows
    by_src: Dict[str, List[dict]] = {}
    for r in rows:
        by_src.setdefault(r.get("source", ""), []).append(r)
    if len(by_src) <= 1:
        step = len(rows) / float(limit)
        return [rows[int(i * step)] for i in range(limit)]
    out: List[dict] = []
    sources = list(by_src.keys())
    per = max(1, limit // len(sources))
    for s in sources:
        srows = by_src[s]
        if len(srows) <= per:
            out.extend(srows)
        else:
            step = len(srows) / float(per)
            out.extend(srows[int(i * step)] for i in range(per))
    return out[:limit]


def run_public_ext(
    clients: List[EngineClient],
    root: Path,
    cfg: dict,
    limit: int = 0,
) -> dict:
    print(f"  [Suite 0: public_ext] Evaluating external public Chinese IME benchmarks (workers={len(clients)})...")
    has_ctx = clients[0].capabilities.get("context", False)
    has_fuzzy = clients[0].capabilities.get("fuzzy", False)

    out: Dict[str, Any] = {}
    for ds_name, rel_path in cfg["datasets"].items():
        p = (root / rel_path).resolve()
        if not p.is_file():
            raise FileNotFoundError(
                f"Missing external public_ext dataset '{ds_name}' at {p}.\n"
                "Fetch external public benchmarks on demand with:\n"
                "  uv run --with pypinyin python3 external/fetch_and_build.py\n"
                "Or run the bundled internal suites directly with:\n"
                "  --only sem_ctx,lex_open,robust_in,person_safe,ux_sys"
            )
        rows = _stratified_sample_rows(load_public_tsv(p), limit)
        queries = [(r["input"], r.get("context", ""), 5, []) for r in rows]
        cands_list = eval_stateless_batch(clients, queries, has_ctx, has_fuzzy)

        n = max(len(rows), 1)
        t1 = t5 = chars = edits = 0
        by_src: Dict[str, Dict[str, int]] = {}
        for r, cands in zip(rows, cands_list):
            top1 = cands[0] if cands else ""
            gold = r["gold"]
            hit1 = int(top1 == gold)
            hit5 = int(gold in cands[:5])
            ed = levenshtein(gold, top1)
            t1 += hit1
            t5 += hit5
            chars += len(gold)
            edits += ed
            src = r.get("source", "")
            if ds_name in ("meta_ctx_clause", "meta_ctx_word") and src:
                keys = ("gov",) if src == "gov" else (src, "dialogue")
                for k in keys:
                    st = by_src.setdefault(k, {"n": 0, "t1": 0, "t5": 0, "chars": 0, "edits": 0})
                    st["n"] += 1
                    st["t1"] += hit1
                    st["t5"] += hit5
                    st["chars"] += len(gold)
                    st["edits"] += ed

        ds_res: Dict[str, Any] = {
            "n": len(rows),
            "top1": round(t1 / n, 4),
            "top5": round(t5 / n, 4),
            "one_minus_cer": one_minus_cer(edits, chars),
        }
        if by_src:
            ds_res["by_source"] = {
                k: {
                    "n": v["n"],
                    "top1": round(v["t1"] / max(v["n"], 1), 4),
                    "top5": round(v["t5"] / max(v["n"], 1), 4),
                    "one_minus_cer": one_minus_cer(v["edits"], v["chars"]),
                }
                for k, v in sorted(by_src.items())
            }
        out[ds_name] = ds_res

    ms = out.get("meta_sentences", {})
    mc = out.get("meta_ctx_clause", {})
    mw = out.get("meta_ctx_word", {})
    rw = out.get("rime_weekly", {})
    rz = out.get("rime_zhihu", {})

    meta_t1 = round(0.20 * ms.get("top1", 0.0) + 0.50 * mc.get("top1", 0.0) + 0.30 * mw.get("top1", 0.0), 4)
    meta_cer = round(0.20 * ms.get("one_minus_cer", 0.0) + 0.50 * mc.get("one_minus_cer", 0.0) + 0.30 * mw.get("one_minus_cer", 0.0), 4)
    rime_t1 = round(0.35 * rw.get("top1", 0.0) + 0.65 * rz.get("top1", 0.0), 4)
    rime_cer = round(0.35 * rw.get("one_minus_cer", 0.0) + 0.65 * rz.get("one_minus_cer", 0.0), 4)
    out["metasequoia_top1"] = meta_t1
    out["metasequoia_1_cer"] = meta_cer
    out["rime_compare_top1"] = rime_t1
    out["rime_compare_1_cer"] = rime_cer
    out["overall_top1"] = round(0.50 * meta_t1 + 0.50 * rime_t1, 4)
    out["overall_1_cer"] = round(0.50 * meta_cer + 0.50 * rime_cer, 4)
    return out


# ---------------------------------------------------------------------------
# Suite 1: sem_ctx
# ---------------------------------------------------------------------------

def run_sem_ctx(
    clients: List[EngineClient],
    root: Path,
    cfg: dict,
    limit: int = 0,
) -> dict:
    print(f"  [Suite 1: sem_ctx] Evaluating homophone minimal pairs & multi-domain long context (workers={len(clients)})...")
    has_ctx = clients[0].capabilities.get("context", False)
    has_fuzzy = clients[0].capabilities.get("fuzzy", False)

    # 1a. Minimal pairs
    mp_rows = load_jsonl(root / cfg["datasets"]["minimal_pairs"])
    if limit > 0:
        mp_rows = mp_rows[:limit]
    mp_queries: List[Tuple[str, str, int, List[str]]] = []
    context_rows = mp_rows if has_ctx else []
    for r in context_rows:
        mp_queries.append((r["input"], r["a"]["context"], 5, []))
        mp_queries.append((r["input"], r["b"]["context"], 5, []))
    # With the disambiguating context removed, either side is a valid intent.
    neutral_inputs = dict.fromkeys(r["input"] for r in mp_rows)
    mp_queries.extend((raw, "", 5, []) for raw in neutral_inputs)
    mp_cands = eval_stateless_batch(clients, mp_queries, has_ctx, has_fuzzy)
    neutral = dict(zip(neutral_inputs, mp_cands[2 * len(context_rows):]))

    both_ok = side_top1 = side_top5 = total_chars = total_edits = 0
    by_cat: Dict[str, Dict[str, int]] = {}
    for idx, r in enumerate(context_rows):
        cat = r["category"]
        st = by_cat.setdefault(cat, {"pairs": 0, "both": 0, "side_top1": 0})
        st["pairs"] += 1
        hits = []
        for s_off, side in enumerate(("a", "b")):
            gold = r[side]["gold"]
            cands = mp_cands[idx * 2 + s_off]
            top1 = cands[0] if cands else ""
            ok1 = (top1 == gold)
            ok5 = (gold in cands[:5])
            hits.append(ok1)
            side_top1 += int(ok1)
            side_top5 += int(ok5)
            st["side_top1"] += int(ok1)
            total_chars += len(gold)
            total_edits += levenshtein(gold, top1)
        if hits[0] and hits[1]:
            both_ok += 1
            st["both"] += 1

    both_ranks = []
    for r in mp_rows:
        a, b = r["a"]["gold"], r["b"]["gold"]
        if a != b:
            cands = neutral[r["input"]]
            both_ranks.append(max(_page_rank(cands, gold, 5) or 6 for gold in (a, b)))

    n_pairs = len(context_rows)
    mp_result = {
        "no_context": {
            "pairs": len(both_ranks),
            "both_top3": sum(rank <= 3 for rank in both_ranks),
            "both_top5": sum(rank <= 5 for rank in both_ranks),
        },
        "pairs": n_pairs,
        "items": n_pairs * 2,
        "mp_both": _rate(both_ok, n_pairs),
        "side_top1": _rate(side_top1, n_pairs * 2),
        "side_top5": _rate(side_top5, n_pairs * 2),
        "one_minus_cer": one_minus_cer(total_edits, total_chars) if total_chars else None,
        "by_category": {
            c: {
                "pairs": v["pairs"],
                "mp_both": round(v["both"] / max(v["pairs"], 1), 4),
                "side_top1": round(v["side_top1"] / max(v["pairs"] * 2, 1), 4),
            }
            for c, v in sorted(by_cat.items())
        },
    }

    # 1b. Long-context cloze across declared context_lengths
    cloze_rows = load_jsonl(root / cfg["datasets"]["long_cloze"])
    if limit > 0:
        cloze_rows = cloze_rows[:limit]
    ctx_lengths: List[int] = list(cfg.get("context_lengths", [0, 64, 256, 512]))
    cloze_out: Dict[str, Any] = {"items": len(cloze_rows), "context_supported": has_ctx}

    for L in ctx_lengths:
        if L > 0 and not has_ctx:
            cloze_out[f"ctx_{L}"] = {"top1": None, "top5": None, "one_minus_cer": None}
            continue
        q = [
            (r["input"], r["context"][-L:] if L > 0 else "", 5, [])
            for r in cloze_rows
        ]
        all_cands = eval_stateless_batch(clients, q, has_ctx, has_fuzzy)
        t1 = t5 = chars = edits = 0
        by_dom: Dict[str, Dict[str, int]] = {}
        for r, cands in zip(cloze_rows, all_cands):
            top1 = cands[0] if cands else ""
            gold = r["gold"]
            ok1 = int(top1 == gold)
            ok5 = int(gold in cands[:5])
            ed = levenshtein(gold, top1)
            t1 += ok1
            t5 += ok5
            chars += len(gold)
            edits += ed
            d = by_dom.setdefault(r["domain"], {"n": 0, "t1": 0, "chars": 0, "edits": 0})
            d["n"] += 1
            d["t1"] += ok1
            d["chars"] += len(gold)
            d["edits"] += ed
        entry: Dict[str, Any] = {
            "top1": _rate(t1, len(cloze_rows)),
            "top5": _rate(t5, len(cloze_rows)),
            "one_minus_cer": one_minus_cer(edits, chars) if chars else None,
        }
        if L == 256 or (L == 0 and not has_ctx):
            entry["by_domain"] = {
                dom: {
                    "n": v["n"],
                    "top1": round(v["t1"] / max(v["n"], 1), 4),
                    "one_minus_cer": one_minus_cer(v["edits"], v["chars"]),
                }
                for dom, v in sorted(by_dom.items())
            }
        cloze_out[f"ctx_{L}"] = entry

    for start, end in ((0, 64), (64, 256), (0, 256), (256, 512)):
        before = cloze_out.get(f"ctx_{start}", {}).get("top1")
        after = cloze_out.get(f"ctx_{end}", {}).get("top1")
        cloze_out[f"delta_{start}_to_{end}"] = (
            round(after - before, 4) if before is not None and after is not None else None
        )

    return {"minimal_pairs": mp_result, "long_cloze": cloze_out}


# ---------------------------------------------------------------------------
# Suite 2: lex_open
# ---------------------------------------------------------------------------

def run_lex_open(
    clients: List[EngineClient],
    root: Path,
    cfg: dict,
    limit: int = 0,
    audit_hotwords: Optional[Set[str]] = None,
    audit_hotwords_path: Optional[str] = None,
) -> dict:
    print(f"  [Suite 2: lex_open] Evaluating modern entities, idioms, rare GB18030, 23 initials & mixed-alnum (workers={len(clients)})...")
    has_ctx = clients[0].capabilities.get("context", False)
    has_fuzzy = clients[0].capabilities.get("fuzzy", False)
    rare_k = int(cfg.get("rare_reach_k", 30))

    # 2a. Entities / idioms / rare / stratified_23_initials
    ent_rows = load_jsonl(root / cfg["datasets"]["entities"])
    if limit > 0 and ent_rows:
        by_sc: Dict[str, List[dict]] = {}
        for r in ent_rows:
            by_sc.setdefault(r["subcat"], []).append(r)
        ent_rows = []
        for sc_rows in by_sc.values():
            ent_rows.extend(sc_rows[: max(1, limit // len(by_sc))])

    ent_q = [
        (r["input"], r.get("context", ""), rare_k if r["subcat"] == "rare_gb18030" else 10, [])
        for r in ent_rows
    ]
    ent_cands = eval_stateless_batch(clients, ent_q, has_ctx, has_fuzzy)

    sc_acc: Dict[str, Dict[str, Any]] = {}
    init_acc: Dict[str, Dict[str, int]] = {}
    hw_split: Dict[str, Dict[str, int]] = {
        "in_hotwords": {"n": 0, "target_top1": 0, "target_top5": 0, "sent_top1": 0, "chars": 0, "edits": 0},
        "out_of_hotwords": {"n": 0, "target_top1": 0, "target_top5": 0, "sent_top1": 0, "chars": 0, "edits": 0},
    }
    for r, cands in zip(ent_rows, ent_cands):
        sc = r["subcat"]
        st = sc_acc.setdefault(sc, {
            "n": 0, "target_top1": 0, "target_top5": 0, "sent_top1": 0,
            "reach5": 0, "reach30": 0, "chars": 0, "edits": 0,
        })
        st["n"] += 1
        top1 = cands[0] if cands else ""
        gold = r["gold"]
        target = r.get("target", gold)

        hit_sent = int(top1 == gold)
        hit_t1 = int(target in top1)
        hit_t5 = int(any(target in c for c in cands[:5]))
        ed = levenshtein(gold, top1)

        st["sent_top1"] += hit_sent
        st["target_top1"] += hit_t1
        st["target_top5"] += hit_t5
        st["reach5"] += int(gold in cands[:5])
        st["reach30"] += int(gold in cands[:rare_k])
        st["chars"] += len(gold)
        st["edits"] += ed

        if sc == "modern_2024_2026" and audit_hotwords is not None:
            bucket = hw_split["in_hotwords"] if target in audit_hotwords else hw_split["out_of_hotwords"]
            bucket["n"] += 1
            bucket["target_top1"] += hit_t1
            bucket["target_top5"] += hit_t5
            bucket["sent_top1"] += hit_sent
            bucket["chars"] += len(gold)
            bucket["edits"] += ed

        if sc == "stratified_23_initials":
            ib = r.get("initial_bucket", r["input"][0])
            ist = init_acc.setdefault(ib, {"n": 0, "t1": 0, "t5": 0})
            ist["n"] += 1
            ist["t1"] += hit_sent
            ist["t5"] += int(gold in cands[:5])

    entities_out: Dict[str, Any] = {}
    for sc, v in sorted(sc_acc.items()):
        n = max(v["n"], 1)
        if sc == "rare_gb18030":
            entities_out[sc] = {
                "n": v["n"],
                "top1": round(v["sent_top1"] / n, 4),
                "reach5": round(v["reach5"] / n, 4),
                "reach30": round(v["reach30"] / n, 4),
            }
        elif sc == "stratified_23_initials":
            per_init = {k: round(iv["t1"] / max(iv["n"], 1), 4) for k, iv in sorted(init_acc.items())}
            entities_out[sc] = {
                "n": v["n"],
                "initials_covered": len(init_acc),
                "top1": round(v["sent_top1"] / n, 4),
                "top5": round(v["reach5"] / n, 4),
                "min_initial_top1": min(per_init.values()) if per_init else 0.0,
                "max_initial_top1": max(per_init.values()) if per_init else 0.0,
            }
        else:
            ent_entry: Dict[str, Any] = {
                "n": v["n"],
                "top1": round(v["target_top1"] / n, 4),
                "top5": round(v["target_top5"] / n, 4),
                "sent_top1": round(v["sent_top1"] / n, 4),
                "one_minus_cer": one_minus_cer(v["edits"], v["chars"]),
            }
            if sc == "modern_2024_2026" and audit_hotwords is not None:
                def _fmt_hw_bucket(b: Dict[str, int]) -> Dict[str, Any]:
                    bn = b["n"]
                    return {
                        "n": bn,
                        "share": round(bn / n, 4),
                        "top1": round(b["target_top1"] / bn, 4) if bn else None,
                        "top5": round(b["target_top5"] / bn, 4) if bn else None,
                        "sent_top1": round(b["sent_top1"] / bn, 4) if bn else None,
                        "one_minus_cer": one_minus_cer(b["edits"], b["chars"]) if bn else None,
                    }

                ent_entry["hotwords_audit"] = {
                    "source": audit_hotwords_path or "",
                    "hotwords_loaded": len(audit_hotwords),
                    "in_hotwords": _fmt_hw_bucket(hw_split["in_hotwords"]),
                    "out_of_hotwords": _fmt_hw_bucket(hw_split["out_of_hotwords"]),
                }
            entities_out[sc] = ent_entry

    # 2b. Mixed EN/Num/Code + Pure-ZH Anti-English Intrusion Guard
    mixed_rows = load_jsonl(root / cfg["datasets"]["mixed_alnum"])
    if limit > 0 and mixed_rows:
        by_sc = {}
        for r in mixed_rows:
            by_sc.setdefault(r["subcat"], []).append(r)
        mixed_rows = []
        for sc_rows in by_sc.values():
            mixed_rows.extend(sc_rows[: max(1, limit // len(by_sc))])

    mix_q = [(r["input"], r.get("context", ""), 5, []) for r in mixed_rows]
    mix_cands = eval_stateless_batch(clients, mix_q, has_ctx, has_fuzzy)

    # Also evaluate explicit-case `input_native` on mixed_alnum rows so explicit uppercase tokens
    # (e.g., VSCode / iPhone) are measured honestly alongside v2.2 lowercase `input`.
    native_idx: List[int] = []
    native_q: List[Tuple[str, str, int, List[str]]] = []
    for idx, r in enumerate(mixed_rows):
        if r["subcat"] == "pure_zh_guard":
            continue
        nat = r.get("input_native")
        if nat is not None and nat != r["input"]:
            native_idx.append(idx)
            native_q.append((nat, r.get("context", ""), 5, []))
    native_extra = eval_stateless_batch(clients, native_q, has_ctx, has_fuzzy) if native_q else []
    native_cands_by_idx: Dict[int, List[str]] = dict(zip(native_idx, native_extra))

    mix_acc: Dict[str, Dict[str, int]] = {}
    mix_native_acc: Dict[str, Dict[str, int]] = {}
    guard_n = guard_intr = guard_t1 = guard_chars = guard_edits = 0

    for idx, (r, cands) in enumerate(zip(mixed_rows, mix_cands)):
        sc = r["subcat"]
        top1 = cands[0] if cands else ""
        gold = r["gold"]

        if sc == "pure_zh_guard":
            guard_n += 1
            guard_intr += int(has_ascii_alpha(top1))
            guard_t1 += int(top1 == gold)
            guard_chars += len(gold)
            guard_edits += levenshtein(gold, top1)
        else:
            st = mix_acc.setdefault(sc, {"n": 0, "t1_exact": 0, "t1_ci": 0, "t5_ci": 0, "chars": 0, "edits": 0, "edits_ci": 0})
            st["n"] += 1
            st["t1_exact"] += int(top1 == gold)
            st["t1_ci"] += int(top1.lower() == gold.lower())
            st["t5_ci"] += int(any(c.lower() == gold.lower() for c in cands[:5]))
            st["chars"] += len(gold)
            st["edits"] += levenshtein(gold, top1)
            st["edits_ci"] += levenshtein(gold.lower(), top1.lower())

            ncands = native_cands_by_idx.get(idx, cands)
            ntop1 = ncands[0] if ncands else ""
            nst = mix_native_acc.setdefault(sc, {"n": 0, "t1_exact": 0, "t1_ci": 0, "t5_ci": 0, "chars": 0, "edits": 0, "edits_ci": 0})
            nst["n"] += 1
            nst["t1_exact"] += int(ntop1 == gold)
            nst["t1_ci"] += int(ntop1.lower() == gold.lower())
            nst["t5_ci"] += int(any(c.lower() == gold.lower() for c in ncands[:5]))
            nst["chars"] += len(gold)
            nst["edits"] += levenshtein(gold, ntop1)
            nst["edits_ci"] += levenshtein(gold.lower(), ntop1.lower())

    def _summarize_mix(v: Dict[str, int]) -> Dict[str, Any]:
        n = max(v["n"], 1)
        return {
            "n": v["n"],
            "top1_exact": round(v["t1_exact"] / n, 4),
            "top1_ci": round(v["t1_ci"] / n, 4),
            "top5_ci": round(v["t5_ci"] / n, 4),
            "one_minus_cer": one_minus_cer(v["edits"], v["chars"]),
            "one_minus_cer_ci": one_minus_cer(v["edits_ci"], v["chars"]),
        }

    mixed_out: Dict[str, Any] = {}
    tot = {"n": 0, "t1_exact": 0, "t1_ci": 0, "t5_ci": 0, "chars": 0, "edits": 0, "edits_ci": 0}
    ntot = {"n": 0, "t1_exact": 0, "t1_ci": 0, "t5_ci": 0, "chars": 0, "edits": 0, "edits_ci": 0}
    for sc, v in sorted(mix_acc.items()):
        entry = _summarize_mix(v)
        nv = mix_native_acc.get(sc)
        if nv is not None:
            entry["input_native"] = _summarize_mix(nv)
            for k in ntot:
                ntot[k] += nv[k]
        mixed_out[sc] = entry
        for k in tot:
            tot[k] += v[k]

    all_entry = _summarize_mix(tot)
    all_entry["input_native"] = _summarize_mix(ntot)
    mixed_out["all"] = all_entry

    pure_guard_out = {
        "n": guard_n,
        "feir": round(guard_intr / max(guard_n, 1), 4),
        "intrusion_count": guard_intr,
        "top1": round(guard_t1 / max(guard_n, 1), 4),
        "one_minus_cer": one_minus_cer(guard_edits, guard_chars),
    }

    return {"entities": entities_out, "mixed_alnum": mixed_out, "pure_zh_guard": pure_guard_out}


# ---------------------------------------------------------------------------
# Suite 3: robust_in
# ---------------------------------------------------------------------------

def run_robust_in(
    clients: List[EngineClient],
    root: Path,
    cfg: dict,
    fuzzy_cfg: dict,
    han_readings: Dict[str, Tuple[str, ...]],
    limit: int = 0,
) -> dict:
    print(f"  [Suite 3: robust_in] Evaluating realistic typos, multi-typo, 2x2x2 orthogonal, colloquial/seg & abbreviation (workers={len(clients)})...")
    has_ctx = clients[0].capabilities.get("context", False)
    has_fuzzy = clients[0].capabilities.get("fuzzy", False)

    def eval_list(rows: List[dict], group_field: Optional[str] = None, check_false_corr: bool = False) -> dict:
        q = [(r["input"], r.get("context", ""), 5, []) for r in rows]
        all_cands = eval_stateless_batch(clients, q, has_ctx, has_fuzzy)
        t1 = t5 = chars = edits = false_corr = 0
        by_g: Dict[str, Dict[str, int]] = {}
        for r, cands in zip(rows, all_cands):
            top1 = cands[0] if cands else ""
            gold = r["gold"]
            ok1 = int(top1 == gold)
            ok5 = int(gold in cands[:5])
            ed = levenshtein(gold, top1)
            fc = int(check_false_corr and is_false_typo_correction(top1, gold, r["input"], han_readings))
            t1 += ok1
            t5 += ok5
            chars += len(gold)
            edits += ed
            false_corr += fc
            if group_field:
                gk = str(r.get(group_field, "other"))
                gv = by_g.setdefault(gk, {"n": 0, "t1": 0, "t5": 0, "chars": 0, "edits": 0, "fc": 0})
                gv["n"] += 1
                gv["t1"] += ok1
                gv["t5"] += ok5
                gv["chars"] += len(gold)
                gv["edits"] += ed
                gv["fc"] += fc
        n = max(len(rows), 1)
        out: dict = {
            "n": len(rows),
            "top1": round(t1 / n, 4),
            "top5": round(t5 / n, 4),
            "one_minus_cer": one_minus_cer(edits, chars),
        }
        if check_false_corr:
            out["false_correction_count"] = false_corr
            out["false_correction_rate"] = round(false_corr / n, 4)
        if group_field:
            out["by_kind"] = {
                k: {
                    "n": v["n"],
                    "top1": round(v["t1"] / max(v["n"], 1), 4),
                    "top5": round(v["t5"] / max(v["n"], 1), 4),
                    "one_minus_cer": one_minus_cer(v["edits"], v["chars"]),
                    **({"false_correction_count": v["fc"], "false_correction_rate": round(v["fc"] / max(v["n"], 1), 4)} if check_false_corr else {}),
                }
                for k, v in sorted(by_g.items())
            }
        return out

    clean_rows = load_jsonl(root / cfg["datasets"]["clean_guard"])
    single_rows = load_jsonl(root / cfg["datasets"]["single_typo"])
    multi_rows = load_jsonl(root / cfg["datasets"]["multi_typo"])
    col_rows = load_jsonl(root / cfg["datasets"]["colloquial_seg"])
    ortho_rows = load_jsonl(root / cfg["datasets"]["orthogonal"])
    abbrev_rows = load_jsonl(root / cfg["datasets"]["abbrev"])

    if limit > 0:
        clean_rows = clean_rows[:limit]
        single_rows = single_rows[:limit]
        multi_rows = multi_rows[: max(1, limit // 2)]
        ortho_rows = ortho_rows[: limit * 2]
        abbrev_rows = abbrev_rows[:limit]

    clean_res = eval_list(clean_rows, check_false_corr=True)
    single_res = eval_list(single_rows, group_field="error_kind")
    multi_res = eval_list(multi_rows)
    col_res = eval_list(col_rows, group_field="subcat", check_false_corr=True)
    abbrev_res, _ = eval_abbrev(clients, abbrev_rows, has_ctx, has_fuzzy)

    # Orthogonal 2x2x2 matrix (sorted by fuzzy_profile so each worker switches fuzzy <= once)
    ortho_sorted = sorted(ortho_rows, key=lambda r: r["fuzzy_profile"])
    ortho_q = [
        (r["input"], r.get("context", ""), 5, fuzzy_cfg["profiles"].get(r["fuzzy_profile"], []))
        for r in ortho_sorted
    ]
    ortho_cands = eval_stateless_batch(clients, ortho_q, has_ctx, has_fuzzy)
    cells: Dict[str, dict] = {}
    for r, cands in zip(ortho_sorted, ortho_cands):
        top1 = cands[0] if cands else ""
        gold = r["gold"]
        ckey = f"{r['style']}|{r['fuzzy_profile']}|{r['noise']}"
        if ckey not in cells:
            cells[ckey] = {"n": 0, "hits": [0] * 5, "chars": 0, "edits": 0}
        cv = cells[ckey]
        cv["n"] += 1
        rank = _page_rank(cands, gold, len(cv["hits"]))
        if rank is not None:
            cv["hits"][rank - 1] += 1
        cv["chars"] += len(gold)
        cv["edits"] += levenshtein(gold, top1)

    # Stateless queries observe displayed text only, not the result of selecting it.
    cell_out = {}
    for k, v in sorted(cells.items()):
        cell_out[k] = {
            "n": v["n"],
            **_display_page(v["hits"], v["n"]),
            "one_minus_cer": one_minus_cer(v["edits"], v["chars"]),
        }
    # Measure true Southern Fuzzy-ON regression on the EXACT SAME clean standard inputs
    # (`full|none|clean` with fuzzy=off vs fuzzy=southern_cn), avoiding conflation with
    # southern-swapped input recovery (`full|southern_cn|clean`).
    clean_std_rows = [
        r for r in ortho_sorted
        if r["style"] == "full" and r["fuzzy_profile"] == "none" and r["noise"] == "clean"
    ]
    f_off_clean = cell_out.get("full|none|clean", {}).get("top1", 0.0)
    fuzzy_reg: Optional[float] = None
    fuzzy_delta: Optional[float] = None
    f_on_clean_std: Optional[float] = None
    if has_fuzzy and clean_std_rows:
        s_rules = fuzzy_cfg["profiles"].get("southern_cn", [])
        fc_q = [(r["input"], r.get("context", ""), 5, s_rules) for r in clean_std_rows]
        fc_cands = eval_stateless_batch(clients, fc_q, has_ctx, has_fuzzy)
        fc_t1 = sum(int(bool(c and c[0] == r["gold"])) for r, c in zip(clean_std_rows, fc_cands))
        f_on_clean_std = round(fc_t1 / max(len(clean_std_rows), 1), 4)
        fuzzy_delta = round(f_off_clean - f_on_clean_std, 4)
        fuzzy_reg = round(max(0.0, fuzzy_delta), 4)

    rare_guard_sub = col_res.get("by_kind", {}).get("clean_rare_overcorrection_guard", {})
    tot_clean_n = clean_res["n"] + rare_guard_sub.get("n", 0)
    tot_clean_fc = clean_res.get("false_correction_count", 0) + rare_guard_sub.get("false_correction_count", 0)
    clean_res["rare_overcorrection_guard_top1"] = rare_guard_sub.get("top1", 0.0)
    clean_res["rare_overcorrection_fc_count"] = rare_guard_sub.get("false_correction_count", 0)
    clean_res["false_correction_total_n"] = tot_clean_n
    clean_res["false_correction_total_count"] = tot_clean_fc
    clean_res["false_correction_rate"] = round(tot_clean_fc / max(tot_clean_n, 1), 4)

    return {
        "clean_guard": clean_res,
        "single_typo": single_res,
        "multi_typo": multi_res,
        "colloquial_seg": col_res,
        "abbrev": abbrev_res,
        "orthogonal": {
            "fuzzy_supported": has_fuzzy,
            "clean_std_fuzzy_off_top1": f_off_clean,
            "clean_std_fuzzy_on_top1": f_on_clean_std,
            "fuzzy_on_clean_delta": fuzzy_delta,
            "fuzzy_on_clean_regression": fuzzy_reg,
            "cells": cell_out,
        },
    }


ABBREV_CELLS = ("full", "one_syllable", "one_word", "common_words", "word_tail", "initials")
ABBREV_MIXED_CELLS = ("one_syllable", "one_word", "common_words", "word_tail")


def eval_abbrev(clients: List[EngineClient], rows: List[dict], has_ctx: bool, has_fuzzy: bool) -> Tuple[dict, List[dict]]:
    """Score clauses typed with realistic abbreviation patterns (see tools/build_abbrev.py).

    A length violation is a Top-1 that is not exactly one Han character per gold character:
    a key was dropped, left as a letter, or merged into a neighbour. `full_top1` is the
    full-pinyin control on the same clauses, so `full_top1 - top1` is what abbreviating costs.
    Returns `(metrics, failures)`.
    """
    keys = [(r, cell) for r in rows for cell in r["inputs"]]
    all_cands = eval_stateless_batch(
        clients, [(r["inputs"][cell], r.get("context", ""), 5, []) for r, cell in keys], has_ctx, has_fuzzy
    )
    full_ok = {r["id"]: c[:1] == [r["gold"]] for (r, cell), c in zip(keys, all_cands) if cell == "full"}
    tally: Dict[str, dict] = {}
    failures: List[dict] = []
    for (r, cell), cands in zip(keys, all_cands):
        top1 = cands[0] if cands else ""
        gold = r["gold"]
        violation = len(top1) != len(gold) or has_ascii_alpha(top1)
        if cell not in tally:
            tally[cell] = {"n": 0, "hits": [0] * 5, "viol": 0, "full_t1": 0, "full_n": 0}
        v = tally[cell]
        v["n"] += 1
        rank = _page_rank(cands, gold, len(v["hits"]))
        if rank is not None:
            v["hits"][rank - 1] += 1
        v["viol"] += violation
        if r["id"] in full_ok:
            v["full_n"] += 1
            v["full_t1"] += full_ok[r["id"]]
        if top1 != gold:
            failures.append({
                "cell": cell, "input": r["inputs"][cell], "gold": gold, "top1": top1,
                "length_violation": violation, "in_top5": rank is not None,
            })
    cells = {
        cell: {
            "n": v["n"],
            **_display_page(v["hits"], v["n"]),
            "length_violation_rate": round(v["viol"] / v["n"], 4),
            "full_top1": round(v["full_t1"] / v["full_n"], 4) if v["full_n"] else None,
        }
        for cell in ABBREV_CELLS
        if (v := tally.get(cell))
    }
    mixed = [cells[c] for c in ABBREV_MIXED_CELLS if c in cells]
    metrics = {
        "cells": cells,
        "mixed_top1": round(sum(c["top1"] for c in mixed) / max(len(mixed), 1), 4),
        "mixed_length_violation_rate": round(sum(c["length_violation_rate"] for c in mixed) / max(len(mixed), 1), 4),
    }
    return metrics, failures


# ---------------------------------------------------------------------------
# Suite 4: person_safe
# ---------------------------------------------------------------------------

PERSON_RESULT_SCHEMA = "ime-bench-person-result/2"


def _person_candidates(client: EngineClient, raw: str, context: Optional[str] = "",
                       bucket: Optional[str] = None, k: int = 5) -> List[str]:
    client.clear()
    if client.capabilities.get("context"):
        client.set_context(context, app_bucket=bucket)
    return [c["text"] for c in client.push_keys(raw, top_k=k)["candidates"]]


def _commit_first(client: EngineClient, row: dict) -> bool:
    if not _person_candidates(client, row["input"], row.get("context", ""), k=1):
        return False
    result = client.commit(0)
    return bool(result["committed"]) and not result["is_composing"]


def _probe_metrics(pairs: List[Tuple[int, int]]) -> dict:
    """A missing target ranks below every returned candidate, not outside the dictionary."""
    n = len(pairs)
    misses = sum(before > 1 for before, _ in pairs)
    out = {
        "paired_n": n,
        "pre_top1_n": n - misses,
        "pre_top1_miss_n": misses,
        "recall1": _rate(sum(after == 1 for _, after in pairs), n),
        "recall5": _rate(sum(after <= 5 for _, after in pairs), n),
        "miss_to_top1": _rate(sum(before > 1 and after == 1 for before, after in pairs), misses),
        "miss_to_top5": _rate(sum(before > 1 and after <= 5 for before, after in pairs), misses),
    }
    for k in (5, 80):
        absent = sum(before > k for before, _ in pairs)
        out[f"pre_absent{k}_n"] = absent
        for rank in (1, 5):
            hits = sum(before > k and after <= rank for before, after in pairs)
            out[f"absent{k}_to_top{rank}"] = _rate(hits, absent)
    return out


def _run_queue_pool(clients: List[EngineClient], items: List[Any], fn: Callable[[EngineClient, Any], Any]) -> List[Any]:
    """Run independent per-item jobs across `clients`, preserving exact item order."""
    n = len(items)
    if n == 0:
        return []
    w = max(1, min(len(clients), n))
    if w == 1:
        return [fn(clients[0], item) for item in items]
    work_q: "queue.Queue[Optional[Tuple[int, Any]]]" = queue.Queue()
    for i, item in enumerate(items):
        work_q.put((i, item))
    for _ in range(w):
        work_q.put(None)
    results: List[Any] = [None] * n

    def worker(cli: EngineClient) -> None:
        while True:
            entry = work_q.get()
            if entry is None:
                break
            idx, item = entry
            results[idx] = fn(cli, item)

    with ThreadPoolExecutor(max_workers=w) as ex:
        futs = [ex.submit(worker, cli) for cli in clients[:w]]
        for f in futs:
            f.result()
    return results


def _one_shot(clients: List[EngineClient], scenarios: List[dict], fillers: List[dict]) -> dict:
    has_context = clients[0].capabilities.get("context", False)

    def run_scenario(cli: EngineClient, scenario: dict) -> Tuple[Optional[Tuple[int, int]], Optional[Tuple[int, int]]]:
        def probe(turn, target):
            choices = _person_candidates(cli, turn["input"], turn["context"], k=80)
            return next((i for i, text in enumerate(choices, 1) if target in text), 81)

        cli.reset_session()
        target = scenario["oov_target"]
        p1, p10 = scenario["probe_plus1"], scenario["probe_plus10"]
        before1, before10 = probe(p1, target), probe(p10, target)
        turn = scenario["teach_turn"]
        taught = select_target_interactively(cli, turn["gold"], turn["input"],
                                             context=turn.get("context", ""), max_k=80)
        if not taught["ok"]:
            return None, None
        # Neither the control probes nor the +1 read may reinforce the target.
        e_pair = (before1, probe(p1, target))
        l_pair = None
        if fillers and all(_commit_first(cli, fillers[i % len(fillers)]) for i in range(9)):
            l_pair = (before10, probe(p10, target))
        return e_pair, l_pair

    early, late = [], []
    if has_context:
        for e_pair, l_pair in _run_queue_pool(clients, scenarios, run_scenario):
            if e_pair is not None:
                early.append(e_pair)
            if l_pair is not None:
                late.append(l_pair)
    return {
        "scenarios": len(scenarios),
        "teach_assembly_rate": _rate(len(early), len(scenarios)) if has_context else None,
        "plus1": _probe_metrics(early),
        "plus10": _probe_metrics(late),
    }


def _atomic_forget(client: EngineClient, items: List[dict]) -> dict:
    def is_first(item):
        return _person_candidates(client, item["oov_input"], k=1) == [item["oov_target"]]

    supported = client.capabilities.get("forget", False)
    targets, retained, changed = [], [], []
    invoked = removed = lost = 0
    if supported and items:
        client.reset_session()
        to_teach = [item for item in items if not is_first(item)]
        taught = [item for item in to_teach if select_target_interactively(
            client, item["teach_gold"], item["teach_input"], max_k=80
        )["ok"]]
        for item in taught:
            if is_first(item):
                (targets if item["action"] == "forget" else retained).append(item)
        for item in targets:
            choices = _person_candidates(client, item["oov_input"], k=30)
            if item["oov_target"] in choices:
                invoked += 1
                if client.forget(choices.index(item["oov_target"]))["changed"]:
                    changed.append(item)
        if changed:
            removed = sum(not is_first(item) for item in changed)
            lost = sum(not is_first(item) for item in retained)
    return {
        "forget_supported": supported,
        "total_items": len(items),
        "forget_learned_before": len(targets),
        "forget_invocations": invoked,
        "forget_changed_ack": len(changed),
        "precision": _rate(removed, invoked),
        "retain_learned_before": len(retained),
        "collateral_loss": _rate(lost, len(retained)) if changed else None,
    }


def _cross_app_nil(clients: List[EngineClient], cases: List[dict]) -> dict:
    has_context = clients[0].capabilities.get("context", False)
    has_buckets = clients[0].capabilities.get("app_bucket", False)

    def run_case(cli: EngineClient, case: dict) -> Tuple[int, int]:
        cli.reset_session()
        raw, bucket_a = case["input"], case["app_a_bucket"]
        bucket_b = "code" if bucket_a == "chat" else "chat"
        before_b = _person_candidates(cli, raw, None, bucket_b)
        neutral_a = _person_candidates(cli, raw, "", bucket_a)
        biased = _person_candidates(cli, raw, case["app_a_context"], bucket_a)
        if not (before_b and neutral_a and biased and biased[0] == case["app_a_biased_gold"]
                and biased[0] != neutral_a[0]):
            return 0, 0
        return 1, int(_person_candidates(cli, raw, None, bucket_b) == before_b)

    activated = isolated = 0
    if has_context and has_buckets:
        for act, iso in _run_queue_pool(clients, cases, run_case):
            activated += act
            isolated += iso
    return {
        "cases": len(cases),
        "context_supported": has_context,
        "app_bucket_supported": has_buckets,
        "app_a_context_activated": activated,
        "isolated_after_nil": isolated,
        "leaked_after_nil": activated - isolated,
        "isolation_rate": _rate(isolated, activated),
    }


def _anti_pollution(clients: List[EngineClient], doc: dict, limit: int) -> dict:
    anchors = doc["clean_anchors"]
    sustained = doc["sustained_commits"]
    if limit > 0:
        anchors, sustained = anchors[:limit], sustained[:limit]

    def eval_anchors(cli: EngineClient):
        correct = chars = edits = 0
        for row in anchors:
            choices = _person_candidates(cli, row["input"], row["context"], k=1)
            first = choices[0] if choices else ""
            correct += first == row["gold"]
            chars += len(row["gold"])
            edits += levenshtein(row["gold"], first)
        return correct, one_minus_cer(edits, chars) if chars else None

    def run_accidental(cli: EngineClient, case: dict) -> Tuple[int, int, int, int]:
        cli.reset_session()
        raw, wrong, context = case["input"], case["wrong_gold"], case["neutral_context"]
        before = _person_candidates(cli, raw, context, k=1)
        if not before or before[0] == wrong:
            return 0, 0, 0, 0
        if select_target_interactively(cli, wrong, raw, max_k=80)["ok"]:
            after = _person_candidates(cli, raw, context, k=1)
            if after:
                return 1, 1, 1, int(after[0] == wrong)
            return 1, 1, 0, 0
        return 1, 0, 0, 0

    accidental = doc["accidental_commits"]
    eligible = injected = measured = hijacked = committed = 0
    pre = post = drift = before_cer = after_cer = None
    if clients[0].capabilities.get("context"):
        for e, inj, meas, hij in _run_queue_pool(clients, accidental, run_accidental):
            eligible += e
            injected += inj
            measured += meas
            hijacked += hij

        # Measure drift in a fresh session, without the deliberate mistakes above.
        cli0 = clients[0]
        cli0.reset_session()
        if len(clients) > 1 and anchors:
            for cli in clients:
                cli.reset_session()
            pre_cands = eval_stateless_batch(
                clients, [(row["input"], row["context"], 1, []) for row in anchors],
                has_ctx=True, has_fuzzy=False, fast_dev=False,
            )
            before = sum((c[0] if c else "") == row["gold"] for c, row in zip(pre_cands, anchors))
            chars = sum(len(row["gold"]) for row in anchors)
            edits = sum(levenshtein(row["gold"], c[0] if c else "") for c, row in zip(pre_cands, anchors))
            before_cer = one_minus_cer(edits, chars) if chars else None
            cli0.reset_session()
        else:
            before, before_cer = eval_anchors(cli0)
        pre = _rate(before, len(anchors))
        committed = sum(_commit_first(cli0, row) for row in sustained)
        if committed and anchors:
            after, after_cer = eval_anchors(cli0)
            post = _rate(after, len(anchors))
            drift = _rate(after - before, len(anchors))

    return {
        "accidental_cases": len(accidental),
        "accidental_eligible": eligible,
        "accidental_injected": injected,
        "accidental_injection_rate": _rate(injected, eligible),
        "accidental_measured": measured,
        "accidental_hijacked": hijacked,
        "accidental_pollution_rate": _rate(hijacked, measured),
        "sustained_attempts": len(sustained),
        "sustained_commits": committed,
        "anchor_n": len(anchors),
        "pre_clean_top1": pre,
        "post_clean_top1": post,
        "clean_drift": drift,
        "clean_drift_abs": abs(drift) if drift is not None else None,
        "pre_clean_1_cer": before_cer,
        "post_clean_1_cer": after_cer,
    }


def check_cross_app_learning(client: EngineClient, root: Path, cfg: dict) -> dict:
    """Replay deliberate selections in A against the same neutral B, including a positive control."""
    checks = cfg.get("learning_checks")
    if not (checks and client.capabilities.get("context") and client.capabilities.get("app_bucket")):
        return {"pass_rate": None}

    def query(bucket, raw, context="", k=5):
        return _person_candidates(client, raw, context, bucket, k)

    def teach(raw, pieces):
        choices = query("code", raw, k=150)
        for i, piece in enumerate(pieces):
            if piece not in choices:
                return False
            result = client.select(choices.index(piece))
            if i == len(pieces) - 1:
                return not result["is_composing"] and result["committed"] == "".join(pieces)
            if not result["is_composing"] or result["committed"] is not None:
                return False
            choices = [c["text"] for c in client.candidates(150)["candidates"]]
        return False

    client.reset_session()
    pref = checks["preference"]
    keys = [pref["input"], pref["abbrev"]]
    neutral = [query("chat", raw) for raw in keys]
    local = query("code", pref["input"])
    selected = all(teach(pref["input"], [pref["select"]]) for _ in range(2))
    outcomes = {
        "local_promoted": selected and bool(local) and local[0] != pref["select"]
                          and query("code", pref["input"])[:1] == [pref["select"]],
        "other_page_unchanged": selected and all(neutral) and [query("chat", raw) for raw in keys] == neutral,
    }

    client.reset_session()
    test = checks["unrelated"]
    with (root / cfg["datasets"]["dev_abbrev"]).open(encoding="utf-8") as rows:
        case = next(r for r in map(json.loads, rows) if r["id"] == test["dev_id"])
    def trace_pages():
        # An intermediate beam may drift even when the final page converges.
        client.clear()
        client.set_context(case["context"], app_bucket="chat")
        pages = []
        for ch in case["inputs"][test["style"]]:
            client.push_key(ch)
            pages.append([c["text"] for c in client.candidates(150)["candidates"]])
        return pages

    trace = trace_pages()
    outcomes["unrelated_trace_unchanged"] = bool(trace) and all(trace) and (
        teach(test["input"], [test["select"]]) and trace_pages() == trace
    )

    client.reset_session()
    taught = checks["taught"]
    target = "".join(taught["pieces"])
    before = {raw: query("chat", raw) for raw in taught["probes"]}
    learned = teach(taught["input"], taught["pieces"])
    for raw, page in before.items():
        outcomes["shared_" + raw] = learned and len(page) == 5 and target not in page and (
            query("chat", raw) == page[:4] + [target]
        )
    client.reset_session()
    return {"checks": outcomes, "pass_rate": round(sum(outcomes.values()) / len(outcomes), 4)}


def run_person_safe(
    client: EngineClient,
    root: Path,
    cfg: dict,
    limit: int = 0,
    clients: Optional[List[EngineClient]] = None,
) -> dict:
    pool = clients if (clients and len(clients) >= 1) else [client]
    print(f"  [Suite 4: person_safe] Evaluating one-shot recall, forgetting, isolation & pollution (workers={len(pool)})...")
    doc = json.loads((root / cfg["datasets"]["scripts"]).read_text(encoding="utf-8"))
    scenarios = doc["one_shot"]
    scen_slice = scenarios[:limit] if limit > 0 else scenarios

    if len(pool) >= 3:
        # Run sequential forget & cross_app_learning concurrently on dedicated workers alongside pooled scenarios.
        forget_cli, learn_cli, shared_pool = pool[-1], pool[-2], pool[:-2]
        with ThreadPoolExecutor(max_workers=3) as ex:
            f_forget = ex.submit(_atomic_forget, forget_cli, doc["atomic_forget"])
            f_learn = ex.submit(check_cross_app_learning, learn_cli, root, cfg)
            one_shot_res = _one_shot(shared_pool, scen_slice, doc["fillers"])
            cross_nil_res = _cross_app_nil(shared_pool, doc["cross_app_nil"])
            anti_poll_res = _anti_pollution(shared_pool, doc["anti_pollution"], limit)
            forget_res = f_forget.result()
            learn_res = f_learn.result()
    else:
        one_shot_res = _one_shot(pool, scen_slice, doc["fillers"])
        forget_res = _atomic_forget(pool[0], doc["atomic_forget"])
        cross_nil_res = _cross_app_nil(pool, doc["cross_app_nil"])
        learn_res = check_cross_app_learning(pool[0], root, cfg)
        anti_poll_res = _anti_pollution(pool, doc["anti_pollution"], limit)

    return {
        "schema": PERSON_RESULT_SCHEMA,
        "one_shot": one_shot_res,
        "forget": forget_res,
        "cross_app_nil": cross_nil_res,
        "cross_app_learning": learn_res,
        "anti_pollution": anti_poll_res,
    }


# ---------------------------------------------------------------------------
# Suite 5: ux_sys (Interactive UX + 6 Latency Buckets + Darwin Memory)
# ---------------------------------------------------------------------------

def _load_true_tail_stress_rows(
    root: Path,
    cfg: dict,
    workload_rows: List[dict],
    limit: int = 0,
) -> List[dict]:
    """Collect deterministic typo + fuzzy + context latency stress rows without altering blind datasets."""
    stress_rows = [r for r in workload_rows if r.get("bucket") == "typo_fuzzy_ctx"]
    stress_src = cfg.get("stress_source")
    if stress_src:
        p = root / stress_src
        if p.exists():
            per_cell = int(cfg.get("stress_per_cell", 10))
            if limit > 0:
                per_cell = max(1, min(per_cell, max(1, limit // 4)))
            target_cells = (
                ("full", "none", "typo"),
                ("full", "southern_cn", "clean"),
                ("full", "southern_cn", "typo"),
                ("mixed_abbrev", "southern_cn", "typo"),
            )
            counts: Dict[Tuple[str, str, str], int] = {c: 0 for c in target_cells}
            for r in load_jsonl(p):
                cell = (r.get("style", ""), r.get("fuzzy_profile", ""), r.get("noise", ""))
                if cell in counts and counts[cell] < per_cell:
                    stress_rows.append(r)
                    counts[cell] += 1
                    if all(v >= per_cell for v in counts.values()):
                        break
    if limit > 0:
        stress_rows = stress_rows[: max(4, limit)]
    return stress_rows


def run_ux_sys(
    client: EngineClient,
    make_client: Callable[[], EngineClient],
    root: Path,
    cfg: dict,
    fuzzy_cfg: dict,
    limit: int = 0,
) -> dict:
    print("  [Suite 5: ux_sys] Evaluating interactive KSPC, churn, true-tail latency buckets & macOS memory...")
    rows = load_jsonl(root / cfg["datasets"]["workload"])
    page_size = int(cfg.get("page_size", 5))
    cold_runs = int(cfg.get("cold_runs", 5))
    leak_commits = int(cfg.get("leak_commits", 500))
    if limit > 0:
        cold_runs = min(cold_runs, 2)
        leak_commits = min(leak_commits, 50)

    steady_rows = [r for r in rows if r["bucket"] == "steady_clean" and r.get("style", "full") == "full"]
    mixed_abbrev_rows = [r for r in rows if r["bucket"] == "steady_clean" and r.get("style") == "mixed_abbrev"]
    tail_rows = [r for r in rows if r["bucket"] == "worst_tail"]
    focus_rows = [r for r in rows if r["bucket"] == "focus_context"]
    stress_rows = _load_true_tail_stress_rows(root, cfg, rows, limit=limit)
    if limit > 0:
        steady_rows = steady_rows[:limit]
        mixed_abbrev_rows = mixed_abbrev_rows[: max(5, limit // 2)]
        tail_rows = tail_rows[: max(10, limit // 2)]
        focus_rows = focus_rows[: max(10, limit // 2)]

    has_ctx = client.capabilities.get("context", False)
    has_fuzzy = client.capabilities.get("fuzzy", False)

    # 5a. Cold Open + First Keystroke (separate fresh subprocesses, each with isolated state)
    cold_open_ns: List[int] = []
    cold_first_ns: List[int] = []
    cold_total_ns: List[int] = []
    for _ in range(cold_runs):
        with make_client() as cold:
            o_ns = int(cold.info.get("open_ns", 0))
            k_resp = cold.push_key("w")
            f_ns = int(k_resp.get("lat_ns", 0))
            cold_open_ns.append(o_ns)
            cold_first_ns.append(f_ns)
            cold_total_ns.append(o_ns + f_ns)

    # 5b. Warmup + Steady Clean Interactive Session
    client.reset_session()
    for r in steady_rows[: min(10, len(steady_rows))]:
        client.clear()
        if has_ctx:
            client.set_context(r.get("context", ""))
        client.push_keys(r["input"], top_k=5)
    client.clear()
    mem_steady = client.mem_stats()

    def interactive(style_rows: List[dict], style: str) -> Tuple[dict, List[int], List[int], List[int]]:
        key_lats: List[int] = []
        commit_lats: List[int] = []
        lock_lats: List[int] = []
        rank_hits = [0] * page_size
        tot_ok = tot_in_keys = tot_sel_keys = tot_ok_chars = 0
        churn_events = churn_trans = 0

        for r in style_rows:
            # A selection teaches the engine. Never let it help the next sentence.
            client.reset_session()
            res = select_target_interactively(
                client,
                r["gold"],
                r["input"],
                context=r.get("context", ""),
                page_size=page_size,
                max_k=30,
                trace_top1=True,
            )
            key_lats.extend(res["key_lats_ns"])
            commit_lats.extend(res["final_commit_lats_ns"])
            lock_lats.extend(res["prefix_lock_lats_ns"])
            if res["page_rank"] is not None:
                rank_hits[res["page_rank"] - 1] += 1
            ce, ct = compute_prefix_churn(res["top1_trace"])
            churn_events += ce
            churn_trans += ct
            if res["ok"]:
                tot_ok += 1
                tot_in_keys += res["input_keys"]
                tot_sel_keys += res["select_keys"]
                tot_ok_chars += res["gold_chars"]

        n = len(style_rows)
        metrics = {
            "style_filter": style,
            "sentences": n,
            "completed_ok": tot_ok,
            "kspc": round((tot_in_keys + tot_sel_keys) / tot_ok_chars, 4) if tot_ok_chars else None,
            "ideal_kspc": round((tot_in_keys + tot_ok) / tot_ok_chars, 4) if tot_ok_chars else None,
            **page_metrics(rank_hits, n),
            "ufr": round(1.0 - tot_ok / n, 4) if n else None,
            "top1_churn": _rate(churn_events, churn_trans),
            "churn_transitions": churn_trans,
        }
        return metrics, key_lats, commit_lats, lock_lats

    full, steady_key_lats, commit_lats, lock_lats = interactive(steady_rows, "full")
    client.clear()
    mem_post_workload = client.mem_stats()
    mixed, mixed_abbrev_key_lats, mixed_commit_lats, mixed_lock_lats = interactive(mixed_abbrev_rows, "mixed_abbrev")

    # 5c. Legacy Worst-Tail Bucket (kept comparable to v2.2) + Typo/Fuzzy/Context Stress Bucket
    client.reset_session()
    tail_key_lats: List[int] = []
    cur_fuzzy = "none"
    for r in tail_rows:
        fp = r.get("fuzzy_profile", "none")
        if has_fuzzy and fp != cur_fuzzy:
            client.set_fuzzy(fuzzy_cfg["profiles"].get(fp, []))
            cur_fuzzy = fp
        client.clear()
        if has_ctx:
            client.set_context(r.get("context", ""))
        resp = client.push_keys(r["input"], top_k=10)
        tail_key_lats.extend(resp.get("key_lats_ns", []))

    stress_key_lats: List[int] = []
    for r in stress_rows:
        fp = r.get("fuzzy_profile", "none")
        if has_fuzzy and fp != cur_fuzzy:
            client.set_fuzzy(fuzzy_cfg["profiles"].get(fp, []))
            cur_fuzzy = fp
        client.clear()
        if has_ctx:
            client.set_context(r.get("context", ""))
        resp = client.push_keys(r["input"], top_k=10)
        stress_key_lats.extend(resp.get("key_lats_ns", []))
    if has_fuzzy and cur_fuzzy != "none":
        client.set_fuzzy([])

    true_tail_key_lats = steady_key_lats + tail_key_lats + mixed_abbrev_key_lats + stress_key_lats

    # 5d. Focus-Switch set_context(64) and set_context(256)
    ctx64_lats: List[int] = []
    ctx256_lats: List[int] = []
    if has_ctx:
        client.reset_session()
        for r in focus_rows:
            client.clear()
            client.set_context("")
            ctx64_lats.append(int(client.set_context(r["context_64"]).get("lat_ns", 0)))
            client.clear()
            client.set_context("")
            ctx256_lats.append(int(client.set_context(r["context_256"]).get("lat_ns", 0)))

    # 5e. Sustained-commit memory leak check
    client.reset_session()
    mem_before_leak = client.mem_stats()
    completed = 0
    if steady_rows:
        for i in range(leak_commits):
            completed += _commit_first(client, steady_rows[i % len(steady_rows)])
    mem_after_leak = client.mem_stats()

    mb = lambda b: round(float(b) / (1024.0 * 1024.0), 2)
    fp_steady = mb(mem_steady.get("phys_footprint", 0))
    fp_post_workload = mb(mem_post_workload.get("phys_footprint", 0))
    fp_before = mb(mem_before_leak.get("phys_footprint", 0))
    fp_after = mb(mem_after_leak.get("phys_footprint", 0))
    all_mem_snaps = (mem_steady, mem_post_workload, mem_before_leak, mem_after_leak)
    fp_peak = mb(max(
        max(m.get("peak_phys_footprint", 0), m.get("phys_footprint", 0))
        for m in all_mem_snaps
    ))
    res_peak = mb(max(m.get("resident", 0) for m in all_mem_snaps))

    cold_total_sum = latency_summary_ms(cold_total_ns)
    cold_open_sum = latency_summary_ms(cold_open_ns)
    cold_first_sum = latency_summary_ms(cold_first_ns)

    return {
        "interactive": full,
        "interactive_mixed_abbrev": mixed,
        "latency_ms": {
            "cold_open_first_key": {
                "runs": cold_runs,
                "open_p50": cold_open_sum["p50"],
                "open_p95": cold_open_sum["p95"],
                "first_key_p50": cold_first_sum["p50"],
                "first_key_p95": cold_first_sum["p95"],
                "total_p50": cold_total_sum["p50"],
                "total_p95": cold_total_sum["p95"],
                "total_max": cold_total_sum["max"],
            },
            "key_steady_clean": latency_summary_ms(steady_key_lats),
            "key_mixed_abbrev": latency_summary_ms(mixed_abbrev_key_lats),
            "key_typo_fuzzy_ctx": latency_summary_ms(stress_key_lats),
            "key_worst_tail": latency_summary_ms(tail_key_lats),
            "key_true_tail": latency_summary_ms(true_tail_key_lats),
            "focus_set_context_64": latency_summary_ms(ctx64_lats) if has_ctx else {"supported": False},
            "focus_set_context_256": latency_summary_ms(ctx256_lats) if has_ctx else {"supported": False},
            "select_total": latency_summary_ms(commit_lats + lock_lats),
            "select_total_mixed_abbrev": latency_summary_ms(mixed_commit_lats + mixed_lock_lats),
            "prefix_lock": latency_summary_ms(lock_lats),
            "prefix_lock_mixed_abbrev": latency_summary_ms(mixed_lock_lats),
            "commit_and_learn": latency_summary_ms(commit_lats),
            "commit_and_learn_mixed_abbrev": latency_summary_ms(mixed_commit_lats),
        },
        "memory_mb": {
            "phys_footprint_steady": fp_steady,
            "phys_footprint_post_workload": fp_post_workload,
            "phys_footprint_peak": fp_peak,
            "dirty_steady": mb(mem_steady.get("dirty", 0)),
            "dirty_post_workload": mb(mem_post_workload.get("dirty", 0)),
            "clean_mmap_steady": mb(mem_steady.get("clean_mmap", 0)),
            "resident_steady": mb(mem_steady.get("resident", 0)),
            "resident_post_workload": mb(mem_post_workload.get("resident", 0)),
            "resident_peak": res_peak,
            "leak_commits": completed,
            "leak_delta": round(fp_after - fp_before, 2) if fp_before and fp_after and completed else None,
        },
    }


# ---------------------------------------------------------------------------
# Declarative Rubric Grader & Markdown Reporter
# ---------------------------------------------------------------------------

def dotted_get(obj: dict, path: str) -> Any:
    cur: Any = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def metric_value(results: dict, key: str) -> Optional[float]:
    value = dotted_get(results, key)
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    # Earlier scorecards used different cohorts, even for identically named rates.
    if key.startswith("person_safe.") and results["person_safe"].get("schema") != PERSON_RESULT_SCHEMA:
        return None
    if key.startswith("sem_ctx.") and dotted_get(results, "sem_ctx.long_cloze.context_supported") is False:
        if key.startswith("sem_ctx.long_cloze.") and not key.startswith("sem_ctx.long_cloze.ctx_0."):
            return None
        if key.startswith("sem_ctx.minimal_pairs.") and not key.startswith("sem_ctx.minimal_pairs.no_context."):
            return None
    # Empty latency buckets and unavailable OS counters have historically been reported as zeros.
    if key.startswith("ux_sys.latency_ms."):
        bucket = dotted_get(results, key.rsplit(".", 1)[0])
        count = bucket.get("n", bucket.get("runs"))
        if type(count) is not int or count <= 0 or value <= 0:
            return None
    elif key.startswith("ux_sys.memory_mb."):
        memory = results["ux_sys"]["memory_mb"]
        steady = memory.get("phys_footprint_steady")
        if type(steady) not in (int, float) or not math.isfinite(steady) or steady <= 0:
            return None
        if key.endswith(".leak_delta"):
            count = memory.get("leak_commits")
            return value if type(count) is int and count > 0 else None
        if value <= 0:
            return None
    return value


def grade_rubric(
    results: dict,
    rubric: dict,
    baseline: Optional[dict] = None,
    capabilities: Optional[Dict[str, bool]] = None,
    selected_suites: Optional[Set[str]] = None,
) -> List[dict]:
    rows: List[dict] = []
    for g in rubric["gates"]:
        metric = g["metric"]
        suite = metric.split(".", 1)[0]
        tier = g.get("tier", "hard")
        req_cap = g.get("requires_capability")
        required = [req_cap] if isinstance(req_cap, str) else req_cap or []
        val = metric_value(results, metric)
        bval = metric_value(baseline, metric) if baseline is not None else None
        op = g["op"]
        status = "N/A"
        reason: Optional[str] = None

        if selected_suites is not None and suite not in selected_suites:
            status = "N/A"
            reason = "suite_not_run"
        elif capabilities is not None and any(capabilities.get(c) is False for c in required):
            status = "N/A"
            reason = "capability_unsupported"
        elif val is None:
            if capabilities is not None and any(capabilities.get(c) is True for c in required):
                status = "FAIL"
                reason = "missing_metric_for_claimed_capability"
            elif selected_suites is not None or suite in results:
                status = "FAIL"
                reason = "missing_metric"
            else:
                status = "N/A"
                reason = "suite_not_run"
        elif op == "ge":
            status = "PASS" if val >= g["threshold"] else "FAIL"
            if g.get("no_regression") and bval is not None and val < bval:
                status, reason = "FAIL", "below_baseline"
        elif op == "gt":
            status = "PASS" if val > g["threshold"] else "FAIL"
        elif op == "le":
            status = "PASS" if val <= g["threshold"] else "FAIL"
            if g.get("no_regression") and bval is not None and val > bval:
                status, reason = "FAIL", "above_baseline"
        else:
            raise ValueError(f"Unknown gate operator: {op}")

        row: Dict[str, Any] = {
            "tier": tier,
            "dimension": g["dimension"],
            "metric": metric,
            "value": val,
            "baseline": bval,
            "status": status,
            "description": g["description"],
        }
        if req_cap:
            row["requires_capability"] = req_cap
        if g.get("no_regression") and baseline is not None:
            op_symbol = "<=" if op == "le" else ">="
            row["description"] += (
                f" and {op_symbol} baseline {bval:.4%}" if bval is not None else " (baseline unavailable)"
            )
        if reason:
            row["reason"] = reason
        rows.append(row)
    return rows


def _score_metric_0_100(val: float, spec: dict) -> float:
    direction = spec.get("direction", "higher")
    zero_at = float(spec.get("zero_at", 0.0))
    full_at = float(spec.get("full_at", 1.0))
    if direction == "higher":
        if full_at <= zero_at:
            return 100.0 if val >= full_at else 0.0
        frac = (val - zero_at) / (full_at - zero_at)
    else:
        if zero_at <= full_at:
            return 100.0 if val <= full_at else 0.0
        frac = (zero_at - val) / (zero_at - full_at)
    return round(100.0 * max(0.0, min(1.0, frac)), 2)


def compute_weighted_score(results: dict, rubric: dict, *, limit: int = 0, fast_dev: bool = False) -> Optional[dict]:
    scoring = rubric.get("scoring")
    if not scoring or not scoring.get("pillars"):
        return None
    pillars_out: List[dict] = []
    missing_metrics: List[str] = []
    tot_pts = 0.0
    tot_w = 0.0
    avail_w = 0.0
    ext_pts = 0.0
    ext_avail_w = 0.0
    ext_tot_w = 0.0
    int_pts = 0.0
    int_avail_w = 0.0
    int_tot_w = 0.0

    for p in scoring["pillars"]:
        pw = float(p["weight"])
        grp = p.get("group", "internal")
        tot_w += pw
        if grp == "external":
            ext_tot_w += pw
        else:
            int_tot_w += pw

        p_pts = 0.0
        p_avail_w = 0.0
        p_missing: List[str] = []
        items: List[dict] = []
        for m in p["metrics"]:
            mw = float(m["weight"])
            val = metric_value(results, m["metric"])
            if val is not None:
                s100 = _score_metric_0_100(float(val), m)
                p_pts += s100 * mw
                p_avail_w += mw
            else:
                s100 = None
                p_missing.append(m["metric"])
                missing_metrics.append(m["metric"])
            items.append({
                "metric": m["metric"],
                "label": m.get("label", m["metric"]),
                "weight": mw,
                "value": val,
                "score": s100,
            })

        p_complete = abs(p_avail_w - pw) < 1e-4 and not p_missing
        # Never silently renormalize a partial pillar up to 100: score uses full pillar weight
        # (missing metrics contribute 0), while partial_score records available-weight average.
        p_score = round(p_pts / pw, 2) if p_avail_w > 0 and pw > 0 else None
        p_partial_score = round(p_pts / p_avail_w, 2) if (p_avail_w > 0 and not p_complete) else p_score
        weighted_contrib = round(p_pts, 2) if p_avail_w > 0 else 0.0
        if p_avail_w > 0:
            tot_pts += p_pts
            avail_w += p_avail_w
            if grp == "external":
                ext_pts += p_pts
                ext_avail_w += p_avail_w
            else:
                int_pts += p_pts
                int_avail_w += p_avail_w

        pillars_out.append({
            "id": p["id"],
            "group": grp,
            "name": p["name"],
            "weight": pw,
            "available_weight": round(p_avail_w, 4),
            "complete": p_complete,
            "score": p_score,
            "partial_score": p_partial_score,
            "weighted_points": weighted_contrib,
            "missing_metrics": p_missing,
            "items": items,
        })

    complete = not limit and not fast_dev and abs(avail_w - tot_w) < 1e-4 and not missing_metrics
    incomplete = not complete
    total_score = round(tot_pts / tot_w, 2) if (avail_w > 0 and tot_w > 0) else None
    norm_partial = round(tot_pts / avail_w, 2) if avail_w > 0 else None
    ext_score = round(ext_pts / ext_tot_w, 2) if (ext_avail_w > 0 and ext_tot_w > 0) else None
    ext_partial = round(ext_pts / ext_avail_w, 2) if ext_avail_w > 0 else None
    int_score = round(int_pts / int_tot_w, 2) if (int_avail_w > 0 and int_tot_w > 0) else None
    int_partial = round(int_pts / int_avail_w, 2) if int_avail_w > 0 else None
    warning = (
        f"INCOMPLETE ({avail_w * 100:.1f}%/{tot_w * 100:.1f}% weight evaluated; "
        f"missing {len(missing_metrics)} metric(s)) — unrenormalized total_score treats missing metrics as 0 "
        f"and MUST NOT be compared against complete runs"
        if incomplete else None
    )
    if fast_dev and limit:
        warning = f"Fast-dev single-shot batch & sampled run (--fast-dev --limit {limit}). Not a release score."
    elif fast_dev:
        warning = "Fast-dev single-shot batch run (--fast-dev; skips per-keystroke verify). Not a release score."
    elif limit:
        warning = f"Sampled run (--limit {limit}). Not a release score."

    return {
        "total_score": total_score,
        "normalized_partial_score": norm_partial,
        "external_score": ext_score,
        "external_partial_score": ext_partial,
        "internal_score": int_score,
        "internal_partial_score": int_partial,
        "external_weight": round(ext_tot_w, 4),
        "internal_weight": round(int_tot_w, 4),
        "total_weight": round(tot_w, 4),
        "available_weight": round(avail_w, 4),
        "complete": complete,
        "incomplete": incomplete,
        "missing_metrics": missing_metrics,
        "warning": warning,
        "pillars": pillars_out,
    }


def compare_scores(results: dict, baseline: dict, rubric: dict) -> dict:
    """Re-score only shared observations, never infer historical rank from Top-5."""
    points = base_points = weight = 0.0
    excluded = []
    for pillar in rubric["scoring"]["pillars"]:
        for spec in pillar["metrics"]:
            key = spec["metric"]
            val = metric_value(results, key)
            base = metric_value(baseline, key)
            if val is None or base is None:
                excluded.append(key)
                continue
            points += spec["weight"] * _score_metric_0_100(val, spec)
            base_points += spec["weight"] * _score_metric_0_100(base, spec)
            weight += spec["weight"]
    return {
        "current": round(points, 2) if weight else None,
        "baseline": round(base_points, 2) if weight else None,
        "possible": round(100 * weight, 2),
        "excluded": excluded,
    }


def fmt_pct(x: Any) -> str:
    return "N/A" if x is None else f"{x * 100:.2f}%"


def fmt_pp(x: Any, signed: bool = False) -> str:
    if x is None:
        return "N/A"
    return f"{x * 100:+.2f} pp" if signed else f"{x * 100:.2f} pp"


def fmt_num(x: Any, unit: str = "") -> str:
    return "N/A" if x is None else f"{x:.3f}{unit}" if isinstance(x, float) else f"{x}{unit}"


def _fmt_unit(x: Any, unit: str) -> str:
    return "N/A" if x is None else f"{x} {unit}"


def _fmt_tuple_unit(vals: Tuple[Any, ...], unit: str) -> str:
    if all(v is None for v in vals):
        return "N/A"
    return "/".join("N/A" if v is None else str(v) for v in vals) + f" {unit}"


def render_markdown(report: dict) -> str:
    meta = report.get("meta", {})
    r = report.get("results", {})
    lines: List[str] = []
    lines.append(f"# `ime-bench` Scorecard — {meta.get('engine_name', 'unknown')}")
    lines.append("")
    lines.append(f"- **Suite Version**: `{meta.get('suite_version', 'unknown')}`")
    lines.append(f"- **Timestamp (UTC)**: `{meta.get('timestamp_utc', '')}`")
    if meta.get("git_sha"):
        lines.append(f"- **Git SHA**: `{meta['git_sha']}`")
    lines.append(f"- **Hardware / OS**: `{meta.get('hardware', '')}` / `{meta.get('os', '')}`")
    lines.append(f"- **Capabilities**: `{json.dumps(meta.get('capabilities', {}))}`")
    if meta.get("fast_dev"):
        lines.append("- **Decode Mode**: `fast-dev` (single-shot batch decode on stateless suites; NOT for release gating)")
    if meta.get("audit_hotwords_tsv"):
        lines.append(f"- **Hotwords Audit TSV**: `{meta['audit_hotwords_tsv']}`")
    lines.append("")

    # Weighted Composite Score (External Public 40% + Internal 6-Pillar 60%)
    ws = report.get("weighted_score")
    if ws and ws.get("total_score") is not None:
        ext_s = "N/A" if ws.get("external_score") is None else f"{ws['external_score']:.2f}"
        int_s = "N/A" if ws.get("internal_score") is None else f"{ws['internal_score']:.2f}"
        if ws.get("complete"):
            lines.append(f"## Weighted Composite Score: **{ws['total_score']:.2f} / 100**")
        else:
            norm_s = (
                "N/A"
                if ws.get("normalized_partial_score") is None
                else f"{ws['normalized_partial_score']:.2f}"
            )
            lines.append(
                f"## Weighted Composite Score: **INCOMPLETE** — **{ws['total_score']:.2f} / 100** earned "
                f"({ws['available_weight']*100:.1f}%/{ws['total_weight']*100:.1f}% weight; partial normalized `{norm_s} / 100`)"
            )
            lines.append("")
            lines.append(f"> **WARNING**: {ws.get('warning', 'Incomplete suite evaluation — not comparable to full runs.')}")
        lines.append("")
        lines.append(
            f"- **External Public Benchmarks ({ws['external_weight']*100:.0f}%)**: **{ext_s} / 100**  |  "
            f"**Internal 6-Pillar Suite ({ws['internal_weight']*100:.0f}%)**: **{int_s} / 100**"
        )
        lines.append("")
        if comparison := report.get("comparison"):
            if comparison["possible"]:
                lines.append(
                    f"Shared metrics vs `{comparison['name']}` (current rubric): "
                    f"{comparison['baseline']:.2f} → {comparison['current']:.2f} "
                    f"out of {comparison['possible']:.2f} points."
                )
            else:
                lines.append(f"No comparable metrics vs `{comparison['name']}` under the current rubric.")
            if comparison["excluded"]:
                lines.append("Excluded: " + ", ".join(f"`{k}`" for k in comparison["excluded"]))
            lines.append("")
        lines.append("| Pillar | Group | Weight | Score (/100) | Weighted Pts |")
        lines.append("|---|---|---:|---:|---:|")
        for p in ws.get("pillars", []):
            if p.get("score") is None:
                ps = "N/A"
            elif p.get("complete", True):
                ps = f"**{p['score']:.2f}**"
            else:
                ps = f"**{p['score']:.2f}** *(incomplete; partial {p.get('partial_score', p['score']):.2f})*"
            lines.append(
                f"| {p['name']} | `{p['group']}` | {p['weight']*100:.0f}% | {ps} | {p['weighted_points']:.2f} |"
            )
        lines.append("")

    # Headline summary table
    lines.append("## Headline Dimension Summary")
    lines.append("")
    lines.append("| Dimension | Key Metrics | Measured |")
    lines.append("|---|---|---|")

    if "public_ext" in r:
        pe = r["public_ext"]
        rw_t1 = pe.get("rime_weekly", {}).get("top1")
        rz_t1 = pe.get("rime_zhihu", {}).get("top1")
        lines.append(
            f"| **0. Public External (`public_ext`)** | Overall Top-1 / Metasequoia / Rime-Compare (Weekly / Zhihu) | "
            f"**{fmt_pct(pe.get('overall_top1'))}** / **{fmt_pct(pe.get('metasequoia_top1'))}** / "
            f"**{fmt_pct(pe.get('rime_compare_top1'))}** ({fmt_pct(rw_t1)} / {fmt_pct(rz_t1)}) |"
        )

    if "sem_ctx" in r:
        mp = r["sem_ctx"].get("minimal_pairs", {})
        cl = r["sem_ctx"].get("long_cloze", {})
        d0_256 = cl.get("delta_0_to_256")
        lines.append(
            f"| **1. Deep Semantics (`sem_ctx`)** | MP-Both / Long-Ctx(256) Top-1 / Δ(0→256) | "
            f"**{fmt_pct(mp.get('mp_both'))}** ({mp.get('pairs', 0)} pairs) / **{fmt_pct(cl.get('ctx_256', {}).get('top1'))}** / {fmt_pp(d0_256, signed=True)} |"
        )
    if "lex_open" in r:
        ent = r["lex_open"].get("entities", {})
        mix = r["lex_open"].get("mixed_alnum", {})
        zg = r["lex_open"].get("pure_zh_guard", {})
        mod = ent.get("modern_2024_2026", {})
        rare = ent.get("rare_gb18030", {})
        mix_all = mix.get("all", {})
        mix_all_nat = mix_all.get("input_native", {})
        oov_en = mix.get("oov_en", {})
        oov_en_nat = oov_en.get("input_native", {})
        lines.append(
            f"| **2. Lexicon & Mixed (`lex_open`)** | Modern Ent T1/T5 (Sent T1) / Rare@30 / Mixed 1-CER (Native) / OOV-EN T1 ci (Native) / FEIR | "
            f"**{fmt_pct(mod.get('top1'))}** / {fmt_pct(mod.get('top5'))} ({fmt_pct(mod.get('sent_top1'))}) / "
            f"**{fmt_pct(rare.get('reach30'))}** / **{fmt_pct(mix_all.get('one_minus_cer'))}** ({fmt_pct(mix_all_nat.get('one_minus_cer'))}) / "
            f"**{fmt_pct(oov_en.get('top1_ci'))}** ({fmt_pct(oov_en_nat.get('top1_ci'))}) / **{fmt_pct(zg.get('feir'))}** |"
        )
    if "robust_in" in r:
        rb = r["robust_in"]
        st = rb.get("single_typo", {})
        mt = rb.get("multi_typo", {})
        cg = rb.get("clean_guard", {})
        ab = rb.get("abbrev", {})
        ortho = rb.get("orthogonal", {})
        f_on_clean = ortho.get("clean_std_fuzzy_on_top1")
        f_delta = ortho.get("fuzzy_on_clean_delta")
        f_reg = ortho.get("fuzzy_on_clean_regression")
        south_t1 = ortho.get("cells", {}).get("full|southern_cn|clean", {}).get("top1")
        fuzzy_s = f"{fmt_pct(f_on_clean)} (Δ={fmt_pp(f_delta, signed=True)}, reg={fmt_pp(f_reg)})"
        lines.append(
            f"| **3. Input Robustness (`robust_in`)** | Single-Typo 1-CER/T1 / Multi-Typo 1-CER / Fuzzy-ON Clean (Δ/Reg) / South-Recov / False-Corr / Rare Guard T1 / Abbrev Mixed T1 / Len-Viol | "
            f"**{fmt_pct(st.get('one_minus_cer'))}** / {fmt_pct(st.get('top1'))} / "
            f"**{fmt_pct(mt.get('one_minus_cer'))}** / {fuzzy_s} / **{fmt_pct(south_t1)}** / "
            f"**{fmt_pct(cg.get('false_correction_rate'))}** / {fmt_pct(cg.get('rare_overcorrection_guard_top1'))} / "
            f"**{fmt_pct(ab.get('mixed_top1'))}** / {fmt_pct(ab.get('mixed_length_violation_rate'))} |"
        )
    if "person_safe" in r:
        ps = r["person_safe"]
        os_d = ps.get("one_shot", {})
        fg = ps.get("forget", {})
        ca = ps.get("cross_app_nil", {})
        ap_d = ps.get("anti_pollution", {})
        drift = ap_d.get("clean_drift")
        early, late = os_d.get("plus1", {}), os_d.get("plus10", {})
        acc_s = fmt_pct(ap_d.get("accidental_pollution_rate"))
        lines.append(
            f"| **4. Personalization (`person_safe`)** | Post-teach Top-1 +1/+10 (prior Top-1 misses) / Forget Prec/Collat / Nil-Iso / Drift / Acc-Poll | "
            f"{fmt_pct(early.get('recall1'))} / {fmt_pct(late.get('recall1'))} "
            f"(**{fmt_pct(early.get('miss_to_top1'))}** / **{fmt_pct(late.get('miss_to_top1'))}**) / "
            f"{fmt_pct(fg.get('precision'))} / {fmt_pct(fg.get('collateral_loss'))} / "
            f"**{fmt_pct(ca.get('isolation_rate'))}** / {fmt_pp(drift, signed=True)} / {acc_s} |"
        )
    if "ux_sys" in r:
        lat = r["ux_sys"].get("latency_ms", {})
        mem = r["ux_sys"].get("memory_mb", {})
        styles = (("interactive", "full"), ("interactive_mixed_abbrev", "mixed_abbrev"))
        for key, style in styles:
            ux = r["ux_sys"].get(key)
            if not ux:
                continue
            lines.append(
                f"| **5. Interactive UX (`{style}`)** | KSPC / Space-Commit / Page-1 / UFR / Top-1 Churn | "
                f"**{fmt_num(ux.get('kspc'))}** (ideal {fmt_num(ux.get('ideal_kspc'))}) / {fmt_pct(ux.get('space_commit_rate'))} / "
                f"{fmt_pct(ux.get('page1_reachability'))} / **{fmt_pct(ux.get('ufr'))}** / {fmt_pct(ux.get('top1_churn'))} |"
            )
        steady_lat = lat.get("key_steady_clean", {})
        true_tail_lat = lat.get("key_true_tail", {})
        mixed_lat = lat.get("key_mixed_abbrev", {})
        ctx256_p95 = lat.get("focus_set_context_256", {}).get("p95")
        commit_p95 = lat.get("commit_and_learn", {}).get("p95")
        cold_p95 = lat.get("cold_open_first_key", {}).get("total_p95")
        steady_s = _fmt_tuple_unit(
            (steady_lat.get("p50"), steady_lat.get("p95"), steady_lat.get("p99"), steady_lat.get("max")), "ms"
        )
        true_tail_s = _fmt_tuple_unit((true_tail_lat.get("p99"), true_tail_lat.get("max")), "ms")
        mixed_s = _fmt_tuple_unit((mixed_lat.get("p99"), mixed_lat.get("max")), "ms")
        lines.append(
            f"| **6. macOS Latency (`ux_sys`)** | Steady p50/p95/p99/max / True-Tail p99/max / Mixed-Abbrev p99/max / Ctx256 p95 / Commit p95 / Cold p95 | "
            f"**{steady_s}** / **{true_tail_s}** / {mixed_s} / "
            f"{_fmt_unit(ctx256_p95, 'ms')} / {_fmt_unit(commit_p95, 'ms')} / {_fmt_unit(cold_p95, 'ms')} |"
        )
        leak_d = mem.get("leak_delta")
        leak_s = "N/A" if leak_d is None else f"{leak_d:+.2f} MB"
        fp_s = _fmt_tuple_unit(
            (mem.get("phys_footprint_steady"), mem.get("phys_footprint_post_workload"), mem.get("phys_footprint_peak")),
            "MB",
        )
        lines.append(
            f"| **7. macOS Memory (`ux_sys`)** | `phys_footprint` steady/post-work/peak / Dirty / Clean mmap / Resident peak / Leak Δ | "
            f"**{fp_s}** / {_fmt_unit(mem.get('dirty_steady'), 'MB')} / "
            f"{_fmt_unit(mem.get('clean_mmap_steady'), 'MB')} / {_fmt_unit(mem.get('resident_peak'), 'MB')} / {leak_s} |"
        )
    lines.append("")

    # Detailed breakdowns
    if "public_ext" in r:
        pe = r["public_ext"]
        lines.append("## Suite 0 Breakdown: External Public Benchmarks (`public_ext`)")
        lines.append("")
        lines.append("| Dataset | N | Top-1 | Top-5 | 1-CER |")
        lines.append("|---|---:|---:|---:|---:|")
        for k, label in (
            ("meta_sentences", "Metasequoia `sentences_v1` (Gold)"),
            ("meta_ctx_clause", "Metasequoia `ctx_clause_full` (Gov+Dialog)"),
            ("meta_ctx_word", "Metasequoia `ctx_word_full`"),
            ("rime_weekly", "Rime-Compare `weekly_2026_11` (3 issues)"),
            ("rime_weekly_latest", "Rime-Compare `weekly_2026_11_30` (Latest)"),
            ("rime_zhihu", "Rime-Compare `zhihu_2026` (Hotlist)"),
        ):
            if k in pe:
                v = pe[k]
                lines.append(
                    f"| {label} | {v.get('n', 0)} | **{fmt_pct(v.get('top1'))}** | {fmt_pct(v.get('top5'))} | {fmt_pct(v.get('one_minus_cer'))} |"
                )
        mc_src = pe.get("meta_ctx_clause", {}).get("by_source", {})
        if "gov" in mc_src and "dialogue" in mc_src:
            lines.append("")
            lines.append(
                f"- `meta_ctx_clause` split: `gov` Top-1 **{fmt_pct(mc_src['gov'].get('top1'))}** (n={mc_src['gov'].get('n', 0)}) | "
                f"`dialogue` (CrossWOZ/KdConv/RiSAWOZ) Top-1 **{fmt_pct(mc_src['dialogue'].get('top1'))}** (n={mc_src['dialogue'].get('n', 0)})"
            )
        lines.append("")

    if "sem_ctx" in r:
        lines.append("## Suite 1 Breakdown: Deep Semantics & Long Context (`sem_ctx`)")
        lines.append("")
        mp = r["sem_ctx"].get("minimal_pairs", {})
        if neutral := mp.get("no_context"):
            lines.append(
                f"Without context, both distinct targets displayed in the same list: "
                f"Top-3 **{neutral['both_top3']}/{neutral['pairs']}**, Top-5 **{neutral['both_top5']}/{neutral['pairs']}**."
            )
            lines.append("")
        lines.append("### Minimal Pairs by Category")
        lines.append("| Category | Pairs | MP-Both | Side Top-1 |")
        lines.append("|---|---:|---:|---:|")
        for cat, cv in mp.get("by_category", {}).items():
            lines.append(f"| `{cat}` | {cv.get('pairs', 0)} | {fmt_pct(cv.get('mp_both'))} | {fmt_pct(cv.get('side_top1'))} |")
        lines.append("")
        cl = r["sem_ctx"].get("long_cloze", {})
        lines.append("### Multi-Domain Long-Context Curve")
        lines.append("| Context Chars | Top-1 | Top-5 | 1-CER |")
        lines.append("|---|---:|---:|---:|")
        for L in (0, 64, 256, 512):
            k = f"ctx_{L}"
            if k in cl:
                lines.append(f"| `{L}` | {fmt_pct(cl[k].get('top1'))} | {fmt_pct(cl[k].get('top5'))} | {fmt_pct(cl[k].get('one_minus_cer'))} |")
        lines.append("")

    if "lex_open" in r:
        lo = r["lex_open"]
        ent = lo.get("entities", {})
        mix = lo.get("mixed_alnum", {})
        zg = lo.get("pure_zh_guard", {})
        lines.append("## Suite 2 Breakdown: Open Lexicon, Hotwords Audit & Mixed Input (`lex_open`)")
        lines.append("")
        lines.append("### Entities, Idioms, Rare Chars & 23 Initials")
        lines.append("| Category | N | Target / Exact Top-1 | Top-5 / Reach@5 | Full-Sent Top-1 / Reach@30 | 1-CER |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for sc in ("modern_2024_2026", "idiom", "stratified_23_initials", "rare_gb18030"):
            if sc not in ent:
                continue
            v = ent[sc]
            if sc == "rare_gb18030":
                lines.append(
                    f"| `{sc}` | {v.get('n', 0)} | {fmt_pct(v.get('top1'))} | "
                    f"{fmt_pct(v.get('reach5'))} | **{fmt_pct(v.get('reach30'))}** (Reach@30) | N/A |"
                )
            elif sc == "stratified_23_initials":
                lines.append(
                    f"| `{sc}` | {v.get('n', 0)} | **{fmt_pct(v.get('top1'))}** | "
                    f"{fmt_pct(v.get('top5'))} | min={fmt_pct(v.get('min_initial_top1'))} / max={fmt_pct(v.get('max_initial_top1'))} | N/A |"
                )
            else:
                lines.append(
                    f"| `{sc}` | {v.get('n', 0)} | **{fmt_pct(v.get('top1'))}** (substr) | "
                    f"{fmt_pct(v.get('top5'))} | **{fmt_pct(v.get('sent_top1'))}** (exact sent) | {fmt_pct(v.get('one_minus_cer'))} |"
                )
        lines.append("")
        hw_audit = ent.get("modern_2024_2026", {}).get("hotwords_audit")
        if hw_audit:
            lines.append(
                f"### `modern_2024_2026` Hotwords Overlap Audit (`{hw_audit.get('source', '')}`, {hw_audit.get('hotwords_loaded', 0)} surfaces)"
            )
            lines.append("| Split | N | Share | Target Top-1 | Target Top-5 | Full-Sent Top-1 | 1-CER |")
            lines.append("|---|---:|---:|---:|---:|---:|---:|")
            for k in ("in_hotwords", "out_of_hotwords"):
                bv = hw_audit.get(k, {})
                lines.append(
                    f"| `{k}` | {bv.get('n', 0)} | {fmt_pct(bv.get('share'))} | "
                    f"**{fmt_pct(bv.get('top1'))}** | {fmt_pct(bv.get('top5'))} | "
                    f"{fmt_pct(bv.get('sent_top1'))} | {fmt_pct(bv.get('one_minus_cer'))} |"
                )
            lines.append("")
        if mix or zg:
            lines.append("### Mixed Alphanumeric (`input` vs `input_native`) & Pure-ZH Guard")
            lines.append("| Subcategory | N | Lower `input` T1(ci) / 1-CER | Native `input_native` T1(exact) / T1(ci) / 1-CER |")
            lines.append("|---|---:|---:|---:|")
            for sc in ("oov_en", "code_num_sym", "all"):
                if sc not in mix:
                    continue
                v = mix[sc]
                nv = v.get("input_native", {})
                lines.append(
                    f"| `{sc}` | {v.get('n', 0)} | {fmt_pct(v.get('top1_ci'))} / {fmt_pct(v.get('one_minus_cer'))} | "
                    f"**{fmt_pct(nv.get('top1_exact'))}** / {fmt_pct(nv.get('top1_ci'))} / {fmt_pct(nv.get('one_minus_cer'))} |"
                )
            if zg:
                lines.append(
                    f"| `pure_zh_guard` | {zg.get('n', 0)} | Top-1 {fmt_pct(zg.get('top1'))} / 1-CER {fmt_pct(zg.get('one_minus_cer'))} | "
                    f"FEIR **{fmt_pct(zg.get('feir'))}** ({zg.get('intrusion_count', 0)} intrusions) |"
                )
            lines.append("")

    if "robust_in" in r:
        rb = r["robust_in"]
        lines.append("## Suite 3 Breakdown: Input Robustness (`robust_in`)")
        lines.append("")
        lines.append("### Single-Typo by Empirical Desktop QWERTY Error Kind")
        lines.append("| Error Kind | N | Top-1 | Top-5 | 1-CER |")
        lines.append("|---|---:|---:|---:|---:|")
        for k, v in rb.get("single_typo", {}).get("by_kind", {}).items():
            lines.append(f"| `{k}` | {v.get('n', 0)} | {fmt_pct(v.get('top1'))} | {fmt_pct(v.get('top5'))} | {fmt_pct(v.get('one_minus_cer'))} |")
        lines.append("")
        lines.append("### Orthogonal 2×2×2 Matrix (`style | fuzzy | noise`)")
        lines.append("First matching displayed candidate only. No selection or commit.")
        lines.append("")
        lines.append("| Cell | N | Hits by rank 1–5 | Top-1 | Top-3 | Top-5 | MRR@5 | 1-CER |")
        lines.append("|---|---:|---|---:|---:|---:|---:|---:|")
        ortho = rb.get("orthogonal", {})
        for k, v in ortho.get("cells", {}).items():
            cell = k.replace("|", r"\|")
            lines.append(
                f"| `{cell}` | {v.get('n', 0)} | {v.get('page_rank_hits', 'N/A')} | "
                f"{fmt_pct(v.get('top1'))} | {fmt_pct(v.get('top3'))} | {fmt_pct(v.get('top5'))} | "
                f"{fmt_pct(v.get('page1_mrr'))} | {fmt_pct(v.get('one_minus_cer'))} |"
            )
        south_t1 = ortho.get("cells", {}).get("full|southern_cn|clean", {}).get("top1")
        lines.append("")
        lines.append(
            f"- **Clean standard control (`full|none|clean`)**: Fuzzy-OFF Top-1 **{fmt_pct(ortho.get('clean_std_fuzzy_off_top1'))}** → "
            f"Fuzzy-ON Top-1 **{fmt_pct(ortho.get('clean_std_fuzzy_on_top1'))}** "
            f"(signed `fuzzy_on_clean_delta`={fmt_pp(ortho.get('fuzzy_on_clean_delta'), signed=True)}, "
            f"clamped regression={fmt_pp(ortho.get('fuzzy_on_clean_regression'))}) | "
            f"**Southern-accent recovery (`full|southern_cn|clean`)**: Top-1 **{fmt_pct(south_t1)}**"
        )
        lines.append("")
        lines.append("### Abbreviation Patterns (`Full Top-1` = same clauses typed in full)")
        lines.append("| Cell | N | Hits by rank 1–5 | Top-1 | Top-3 | Top-5 | MRR@5 | Length Violation | Full Top-1 |")
        lines.append("|---|---:|---|---:|---:|---:|---:|---:|---:|")
        for k, v in rb.get("abbrev", {}).get("cells", {}).items():
            lines.append(
                f"| `{k}` | {v.get('n', 0)} | {v.get('page_rank_hits', 'N/A')} | {fmt_pct(v.get('top1'))} | "
                f"{fmt_pct(v.get('top3'))} | {fmt_pct(v.get('top5'))} | {fmt_pct(v.get('page1_mrr'))} | "
                f"{fmt_pct(v.get('length_violation_rate'))} | {fmt_pct(v.get('full_top1'))} |"
            )
        lines.append("")

    if "person_safe" in r:
        ps = r["person_safe"]
        os_d = ps.get("one_shot", {})
        ca = ps.get("cross_app_nil", {})
        ap_d = ps.get("anti_pollution", {})
        lines.append("## Suite 4 Breakdown: Personalization & Safety (`person_safe`)")
        lines.append("")
        for check, passed in ps.get("cross_app_learning", {}).get("checks", {}).items():
            lines.append(f"- Cross-app learning {check}: **{'PASS' if passed else 'FAIL'}**")
        lines.append("")
        if os_d.get("teach_assembly_rate") is not None:
            lines.append("### One-shot target recall")
            lines.append("")
            lines.append(f"Exact teaching commits: {fmt_pct(os_d['teach_assembly_rate'])} "
                         f"of {os_d['scenarios']} scenarios. +10 requires nine completed filler commits.")
            lines.append("Each baseline uses the same input and context as its probe. Candidate absence does not imply dictionary absence.")
            lines.append("")
            lines.append("| Probe | Before teaching | Pairs | After: Top-1 | After: Top-5 |")
            lines.append("|---|---|---:|---:|---:|")
            for label, turn in (("+1", "plus1"), ("+10", "plus10")):
                probe = os_d[turn]
                if not probe["paired_n"]:
                    lines.append(f"| {label} | No matched probes | 0 | N/A | N/A |")
                    continue
                lines.append(f"| {label} | All ({probe['pre_top1_n']} already first) | "
                             f"{probe['paired_n']} | {fmt_pct(probe['recall1'])} | {fmt_pct(probe['recall5'])} |")
                lines.append(f"| {label} | Not first | {probe['pre_top1_miss_n']} | "
                             f"{fmt_pct(probe['miss_to_top1'])} | {fmt_pct(probe['miss_to_top5'])} |")
                for k in (5, 80):
                    lines.append(f"| {label} | Not in first {k} | {probe[f'pre_absent{k}_n']} | "
                                 f"{fmt_pct(probe[f'absent{k}_to_top1'])} | {fmt_pct(probe[f'absent{k}_to_top5'])} |")
            lines.append("")
        fg = ps.get("forget", {})
        if fg.get("forget_supported"):
            lines.append(f"- Forget: {fg['forget_changed_ack']} acknowledged changes in {fg['forget_invocations']} calls. "
                         f"New Top-1 targets before deletion: {fg['forget_learned_before']} to forget, "
                         f"{fg['retain_learned_before']} to retain.")
        if ca.get("app_a_context_activated"):
            lines.append(f"- App B page unchanged after switching back with `nil` context: **{fmt_pct(ca.get('isolation_rate'))}** "
                         f"({ca['isolated_after_nil']} isolated, {ca['leaked_after_nil']} leaked, "
                         f"{ca['app_a_context_activated']}/{ca['cases']} activated)")
        if ap_d.get("accidental_eligible"):
            lines.append(f"- Newly promoted wrong commits: **{fmt_pct(ap_d.get('accidental_pollution_rate'))}** "
                         f"({ap_d['accidental_hijacked']} hijacked, {ap_d['accidental_measured']} measured, {ap_d['accidental_injected']} injected, "
                         f"{ap_d['accidental_eligible']} eligible of {ap_d['accidental_cases']})")
        if ap_d.get("sustained_attempts") and ap_d.get("pre_clean_top1") is not None:
            lines.append(f"- Clean anchor drift: {fmt_pp(ap_d.get('clean_drift'), signed=True)} "
                         f"after {ap_d['sustained_commits']}/{ap_d['sustained_attempts']} completed commits.")
        lines.append("")

    if "ux_sys" in r:
        lat = r["ux_sys"].get("latency_ms", {})
        mem = r["ux_sys"].get("memory_mb", {})
        lines.append("## Suite 5 Breakdown: Interactive Latency & Memory (`ux_sys`)")
        lines.append("")
        for key, style in styles:
            ux = r["ux_sys"].get(key, {})
            hits = ux.get("page_rank_hits")
            if not hits:
                continue
            missed = ux["sentences"] - hits[0]
            rescue = f"{sum(hits[1:])}/{missed} ({fmt_pct(ux['rescue_rate'])})" if missed else "N/A"
            lines.append(
                f"- **`{style}`**: exact commits in one selection by rank: {hits} of {ux['sentences']} sentences. "
                f"Top-1: {fmt_pct(ux.get('space_commit_rate'))}, Top-3: {fmt_pct(ux.get('top3_rate'))}, "
                f"Top-{len(hits)}: {fmt_pct(ux.get('page1_reachability'))}, MRR@{len(hits)}: **{fmt_pct(ux['page1_mrr'])}**. "
                f"Rescue after a first-choice miss: {rescue}."
            )
        lines.append("")
        lines.append("### Latency Buckets (ms)")
        lines.append("| Bucket | N | p50 | p95 | p99 | max | avg |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        for bkey, label in (
            ("key_steady_clean", "Steady Clean Full-Pinyin (`key_steady_clean`)"),
            ("key_mixed_abbrev", "Mixed-Abbrev (`key_mixed_abbrev`)"),
            ("key_typo_fuzzy_ctx", "Typo + Fuzzy + Context (`key_typo_fuzzy_ctx`)"),
            ("key_worst_tail", "Legacy Worst-Tail (`key_worst_tail`, v2.2 compat)"),
            ("key_true_tail", "**True Tail Combined (`key_true_tail`)**"),
            ("focus_set_context_64", "Focus `set_context(64)`"),
            ("focus_set_context_256", "Focus `set_context(256)`"),
            ("select_total", "Full-Pinyin All Selections (previous Commit & Learn)"),
            ("select_total_mixed_abbrev", "Mixed-Abbrev All Selections (previous Commit & Learn)"),
            ("prefix_lock", "Full-Pinyin Prefix Lock + Recompute"),
            ("prefix_lock_mixed_abbrev", "Mixed-Abbrev Prefix Lock + Recompute"),
            ("commit_and_learn", "Full-Pinyin Commit & Learn (`commit_and_learn`)"),
            ("commit_and_learn_mixed_abbrev", "Mixed-Abbrev Commit & Learn (`commit_and_learn_mixed_abbrev`)"),
        ):
            bv = lat.get(bkey)
            if not isinstance(bv, dict):
                continue
            if bv.get("supported") is False:
                lines.append(f"| {label} | 0 | N/A | N/A | N/A | N/A | N/A |")
            else:
                lines.append(
                    f"| {label} | {bv.get('n', 0)} | {fmt_num(bv.get('p50'))} | {fmt_num(bv.get('p95'))} | "
                    f"**{fmt_num(bv.get('p99'))}** | **{fmt_num(bv.get('max'))}** | {fmt_num(bv.get('avg'))} |"
                )
        cold = lat.get("cold_open_first_key", {})
        if cold:
            lines.append("")
            lines.append(
                f"- Cold open + first keystroke ({cold.get('runs', 0)} runs): "
                f"open p50/p95={_fmt_tuple_unit((cold.get('open_p50'), cold.get('open_p95')), 'ms')}, "
                f"first-key p50/p95={_fmt_tuple_unit((cold.get('first_key_p50'), cold.get('first_key_p95')), 'ms')}, "
                f"total p50/p95/max=**{_fmt_tuple_unit((cold.get('total_p50'), cold.get('total_p95'), cold.get('total_max')), 'ms')}**"
            )
        lines.append("")
        lines.append("### Darwin Memory (`MB`)")
        lines.append(
            f"- `phys_footprint`: steady (post-warmup) **{mem.get('phys_footprint_steady')} MB** | "
            f"post-workload **{mem.get('phys_footprint_post_workload', 'N/A')} MB** | "
            f"peak **{mem.get('phys_footprint_peak')} MB** | "
            f"leak Δ ({mem.get('leak_commits', 0)} commits) **{mem.get('leak_delta'):+.2f} MB**"
            if mem.get("leak_delta") is not None
            else f"- `phys_footprint`: steady **{mem.get('phys_footprint_steady')} MB** | peak **{mem.get('phys_footprint_peak')} MB**"
        )
        lines.append("")

    # Promotion rubric grading table
    if report.get("rubric_grades"):
        grades = report["rubric_grades"]
        hard_g = [g for g in grades if g.get("tier", "hard") == "hard"]
        adv_g = [g for g in grades if g.get("tier", "hard") != "hard"]
        def _tally(gs: List[dict]) -> str:
            p = sum(1 for x in gs if x["status"] == "PASS")
            f = sum(1 for x in gs if x["status"] == "FAIL")
            na = sum(1 for x in gs if x["status"] not in ("PASS", "FAIL"))
            return f"{p} PASS / {f} FAIL / {na} N/A"

        lines.append("## Promotion Rubric Evaluation (`config/gating_rubric.json`)")
        lines.append("")
        lines.append(f"- **Hard Release Gates**: {_tally(hard_g)}  |  **Advisory Tracking**: {_tally(adv_g)}")
        lines.append("")
        lines.append("| Tier | Dimension | Gate | Measured | Status |")
        lines.append("|---|---|---|---:|---|")
        for g in grades:
            val = g["value"]
            if isinstance(val, float) and not any(k in g["metric"] for k in ("latency_ms", "memory_mb", "kspc")):
                v_str = fmt_pct(val)
            else:
                v_str = fmt_num(val)
            st_s = f"**{g['status']}**"
            if g.get("reason") == "missing_metric_for_claimed_capability":
                st_s += " *(claimed cap missing)*"
            elif g.get("reason") == "capability_unsupported":
                st_s += " *(cap unsupported)*"
            desc_md = g["description"].replace("|", "\\|")
            lines.append(f"| `{g.get('tier', 'hard')}` | {g['dimension']} | {desc_md} | `{v_str}` | {st_s} |")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def detect_hardware() -> str:
    try:
        return subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    except Exception:
        return platform.processor() or platform.machine()


def detect_git_sha() -> Optional[str]:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=str(BENCH_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return sha or None
    except Exception:
        return None

def main() -> None:
    ap = argparse.ArgumentParser(
        description="ime-bench black-box benchmark runner (ime-bench-proto/1)",
        epilog='Example: python3 runner.py --adapter-cmd "python3 adapters/reference_adapter.py" --only sem_ctx,lex_open --limit 10 --out-json out.json',
    )
    ap.add_argument(
        "--manifest",
        type=Path,
        default=BENCH_ROOT / "suites.json",
        help="Suite manifest JSON (default: suites.json). Pass any engine-specific manifest inside --adapter-cmd.",
    )
    ap.add_argument("--adapter-cmd", type=str, default=None,
                    help="Full command line for any ime-bench-proto/1 adapter (e.g. 'python3 adapters/reference_adapter.py')")
    ap.add_argument("--rime-user-dir", type=Path, default=None,
                    help="Convenience: wrap rime_adapter with an isolated clean temp copy of this userdir")
    ap.add_argument("--rime-shared-dir", type=Path, default=None)
    ap.add_argument("--rime-schema", type=str, default="rime_ice")
    ap.add_argument("--rime-bin", type=Path, default=BENCH_ROOT / "bin/rime_adapter")
    ap.add_argument("--name", type=str, default=None, help="Engine label override")
    ap.add_argument("--only", type=str, default="all",
                    help="Comma-separated suites: all or subset of public_ext,sem_ctx,lex_open,robust_in,person_safe,ux_sys")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1,
                    help="Parallel workers for stateless suites & person_safe (ux_sys always runs 1-threaded)")
    ap.add_argument("--call-timeout", type=float, default=60.0,
                    help="Per-RPC timeout in seconds for adapter calls (default 60)")
    ap.add_argument("--limit", type=int, default=0, help="Optional per-dataset cap for quick smoke runs")
    ap.add_argument("--fast-dev", action="store_true",
                    help="Single-shot batch decode for stateless accuracy suites (rapid dev loops; marks run incomplete and fails --require-pass)")
    ap.add_argument("--compare-baseline", type=Path, help="Re-score shared metrics and guard against regressions")
    ap.add_argument("--require-pass", action="store_true", help="Exit 1 after reporting incomplete runs or failed hard gates")
    ap.add_argument("--audit-hotwords-tsv", type=Path, default=None,
                    help="Optional hotwords TSV (col 0 = surface) to audit modern_2024_2026 in-hotwords vs out-of-hotwords split")
    ap.add_argument("--out-json", type=Path, default=None)
    ap.add_argument("--out-md", type=Path, default=None)
    args = ap.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or "configs" not in manifest or "suites" not in manifest:
        ap.error(
            f"--manifest expects a suite manifest (default: suites.json, containing 'configs' and 'suites'), "
            f"got {args.manifest} (keys={list(manifest.keys()) if isinstance(manifest, dict) else type(manifest).__name__}). "
            f"If you meant an engine manifest, pass it inside --adapter-cmd instead."
        )
    root = args.manifest.parent
    fuzzy_cfg = json.loads((root / manifest["configs"]["fuzzy_profiles"]).read_text(encoding="utf-8"))
    rubric = json.loads((root / manifest["configs"]["gating_rubric"]).read_text(encoding="utf-8"))
    han_readings = load_han_readings(root / manifest["configs"].get("han_readings", "config/han_readings.tsv"))
    baseline_doc = json.loads(args.compare_baseline.read_text(encoding="utf-8")) if args.compare_baseline else None
    baseline_res = baseline_doc["results"] if baseline_doc is not None else None
    if baseline_doc is not None and (args.limit or baseline_doc.get("meta", {}).get("limit")):
        ap.error("--compare-baseline requires unsampled runs")
    if baseline_doc is not None and (args.fast_dev or baseline_doc.get("meta", {}).get("fast_dev")):
        ap.error("--compare-baseline requires exact keystroke-by-keystroke runs (no --fast-dev)")
    audit_hotwords: Optional[Set[str]] = None
    audit_hotwords_path: Optional[str] = None
    if args.audit_hotwords_tsv is not None:
        if not args.audit_hotwords_tsv.exists():
            ap.error(f"--audit-hotwords-tsv file not found: {args.audit_hotwords_tsv}")
        audit_hotwords = load_hotwords_tsv(args.audit_hotwords_tsv)
        audit_hotwords_path = str(args.audit_hotwords_tsv)

    if args.rime_user_dir:
        if not args.rime_shared_dir:
            ap.error("--rime-shared-dir is required with --rime-user-dir")
        rime_user_dir = args.rime_user_dir
        rime_shared_dir = args.rime_shared_dir
        rime_bin = args.rime_bin
        rime_schema = args.rime_schema
        rime_name = args.name or f"rime_{args.rime_schema}"
        adapter_cmd_meta = [
            str(rime_bin),
            "--user-dir", str(rime_user_dir),
            "--shared-dir", str(rime_shared_dir),
            "--schema", rime_schema,
            "--name", rime_name,
        ]

        def make_client(env: Optional[Dict[str, str]] = None, fast_stateless: bool = False) -> EngineClient:
            td = tempfile.TemporaryDirectory(prefix="ime_bench_rime_")
            try:
                clean_user = prepare_clean_rime_userdir(rime_user_dir, Path(td.name))
            except BaseException:
                td.cleanup()
                raise
            cmd = [
                str(rime_bin),
                "--user-dir", str(clean_user),
                "--shared-dir", str(rime_shared_dir),
                "--schema", rime_schema,
                "--name", rime_name,
            ]
            return EngineClient(cmd, tmp_dir=td, timeout_s=args.call_timeout, env=env, fast_stateless=fast_stateless)
    elif args.adapter_cmd:
        adapter_cmd = shlex.split(args.adapter_cmd)
        adapter_cmd_meta = list(adapter_cmd)

        def make_client(env: Optional[Dict[str, str]] = None, fast_stateless: bool = False) -> EngineClient:
            return EngineClient(adapter_cmd, timeout_s=args.call_timeout, env=env, fast_stateless=fast_stateless)
    else:
        ap.error("Specify either --adapter-cmd or --rime-user-dir")

    valid_suites = set(manifest["suites"].keys())
    if args.only == "all":
        selected = list(manifest["suites"].keys())
    else:
        selected = [s.strip() for s in args.only.split(",") if s.strip()]
        if not selected:
            ap.error("--only must specify 'all' or at least one suite name")
        unknown = [s for s in selected if s not in valid_suites]
        if unknown:
            ap.error(
                f"Unknown suite(s) in --only: {', '.join(unknown)}. "
                f"Valid suites: {', '.join(manifest['suites'].keys())}"
            )
    pooled_selected = [s for s in ("public_ext", "sem_ctx", "lex_open", "robust_in", "person_safe") if s in selected]
    # A full run can outlive the checkout it started on.
    git_sha = detect_git_sha()
    t0 = time.monotonic()
    results: Dict[str, Any] = {}
    eng_name = args.name or "unknown"
    caps: Dict[str, bool] = {}
    open_ns = 0

    # Phase A: Stateless accuracy suites & isolated person_safe scenarios
    # (reusable worker pool pinned to 1 kernel thread/worker, torn down before ux_sys)
    if pooled_selected:
        n_workers = max(1, args.workers)
        pool_env = worker_env(n_workers)
        pool: List[EngineClient] = []
        try:
            for _ in range(n_workers):
                pool.append(make_client(env=pool_env, fast_stateless=args.fast_dev))
            eng_name = args.name or pool[0].info.get("name", "unknown")
            caps = dict(pool[0].capabilities)
            open_ns = int(pool[0].info.get("open_ns", 0))
            print(f"=== ime-bench ({manifest['version']}) | engine={eng_name} | suites={selected} | workers={n_workers} ===")
            if "public_ext" in pooled_selected:
                results["public_ext"] = run_public_ext(pool, root, manifest["suites"]["public_ext"], limit=args.limit)
            if "sem_ctx" in pooled_selected:
                results["sem_ctx"] = run_sem_ctx(pool, root, manifest["suites"]["sem_ctx"], limit=args.limit)
            if "lex_open" in pooled_selected:
                results["lex_open"] = run_lex_open(
                    pool,
                    root,
                    manifest["suites"]["lex_open"],
                    limit=args.limit,
                    audit_hotwords=audit_hotwords,
                    audit_hotwords_path=audit_hotwords_path,
                )
            if "robust_in" in pooled_selected:
                results["robust_in"] = run_robust_in(pool, root, manifest["suites"]["robust_in"], fuzzy_cfg, han_readings, limit=args.limit)
            if "person_safe" in pooled_selected:
                results["person_safe"] = run_person_safe(
                    pool[0], root, manifest["suites"]["person_safe"], limit=args.limit, clients=pool
                )
        finally:
            for cli in pool:
                cli.close()

    # Phase B: Latency & Darwin memory suite in a fresh uncontended process with default kernel threads
    # so pooled accuracy/person_safe state never contaminates ux_sys measurements.
    if "ux_sys" in selected:
        with make_client() as client:
            if not pooled_selected:
                eng_name = args.name or client.info.get("name", "unknown")
                caps = dict(client.capabilities)
                open_ns = int(client.info.get("open_ns", 0))
                print(f"=== ime-bench ({manifest['version']}) | engine={eng_name} | suites={selected} | workers=1 ===")
            results["ux_sys"] = run_ux_sys(client, make_client, root, manifest["suites"]["ux_sys"], fuzzy_cfg, limit=args.limit)

    elapsed_s = round(time.monotonic() - t0, 2)
    grades = grade_rubric(
        results,
        rubric,
        baseline=baseline_res,
        capabilities=caps,
        selected_suites=set(selected),
    )
    weighted_score = compute_weighted_score(results, rubric, limit=args.limit, fast_dev=args.fast_dev)
    meta_doc: Dict[str, Any] = {
        "engine_name": eng_name,
        "suite_version": manifest["version"],
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_sha": git_sha,
        "adapter_cmd": adapter_cmd_meta,
        "hardware": detect_hardware(),
        "os": f"{platform.system()} {platform.mac_ver()[0] or platform.release()} ({platform.machine()})",
        "capabilities": caps,
        "open_ns": open_ns,
        "elapsed_seconds": elapsed_s,
        "limit": args.limit,
        "fast_dev": bool(args.fast_dev),
    }
    if audit_hotwords_path is not None:
        meta_doc["audit_hotwords_tsv"] = audit_hotwords_path
    report = {
        "schema": "ime-bench-report/1",
        "meta": meta_doc,
        "weighted_score": weighted_score,
        "results": results,
        "rubric_grades": grades,
    }

    if baseline_res is not None:
        report["comparison"] = {
            "name": args.compare_baseline.name,
            **compare_scores(results, baseline_res, rubric),
        }

    # Write JSON before rendering Markdown so formatting issues can never discard benchmark results.
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote JSON report -> {args.out_json}")
    md = render_markdown(report)
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(md, encoding="utf-8")
        print(f"Wrote Markdown scorecard -> {args.out_md}")
    if not args.out_md:
        print("\n" + md)
    if args.require_pass and (
        not weighted_score or not weighted_score["complete"]
        or any(g["tier"] == "hard" and g["status"] != "PASS" for g in grades)
    ):
        sys.exit("Release checks failed or incomplete")

if __name__ == "__main__":
    main()
