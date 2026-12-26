#!/usr/bin/env python3
"""Minimal zero-dependency reference adapter for ime-bench-proto/1.

Use this script to:
  1. Smoke-test `runner.py` and `tools/usability_gauntlet.py` out of the box.
  2. Copy as a starting template when wrapping your own IME engine.

Protocol: one UTF-8 JSON object per line on stdin, one JSON response per line
on stdout. Every action reports in-process wall time (`lat_ns`) around the
engine call itself, excluding JSON parsing and stdio framing.
"""

from __future__ import annotations

import json
import resource
import sys
import time
from typing import Dict, List, Optional

BASE_LEXICON: Dict[str, List[str]] = {
    "nihao": ["你好", "拟好"],
    "gongshi": ["公司", "公式", "共识", "工时"],
    "womendou": ["我们都"],
    "beijing": ["北京", "背景"],
    "shangban": ["上班"],
    "wo": ["我", "窝"],
    "ni": ["你", "拟"],
    "hao": ["好", "号"],
    "lu": ["路", "鹿", "录"],
    "gs": ["公司", "公式", "共识", "工时"],
}


def read_mem_bytes() -> Dict[str, int]:
    """Return portable process RSS stats in bytes (Darwin returns bytes, Linux returns KiB)."""
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform != "darwin":
        rss *= 1024
    return {
        "phys_footprint": rss,
        "peak_phys_footprint": rss,
        "dirty": rss,
        "clean_mmap": 0,
        "resident": rss,
    }


class ReferenceEngine:
    """Tiny stateful toy engine demonstrating every ime-bench-proto/1 operation."""

    def __init__(self) -> None:
        self.reset_session()

    def reset_session(self) -> None:
        self.context: str = ""
        self.app_bucket: str = "general"
        self.fuzzy_rules: List[str] = []
        self.preedit: str = ""
        self.user_prefs: Dict[str, Dict[str, str]] = {}

    def candidates(self, max_k: int) -> List[str]:
        if not self.preedit or max_k <= 0:
            return []
        out: List[str] = []
        bucket_prefs = self.user_prefs.get(self.app_bucket, {})
        if self.preedit in bucket_prefs:
            out.append(bucket_prefs[self.preedit])
        if self.preedit == "gongshi":
            if "数学" in self.context:
                ordered = ["公式", "公司", "共识", "工时"]
            elif "达成" in self.context:
                ordered = ["共识", "公司", "公式", "工时"]
            else:
                ordered = BASE_LEXICON["gongshi"]
        else:
            ordered = BASE_LEXICON.get(self.preedit, [self.preedit])
        for item in ordered:
            if item not in out:
                out.append(item)
        return out[:max_k]

    def push_key(self, ch: str) -> bool:
        if not ch:
            return False
        self.preedit += ch
        return True

    def commit(self, index: int) -> Optional[str]:
        cands = self.candidates(max(index + 1, 1))
        if not cands:
            return None
        chosen = cands[index] if 0 <= index < len(cands) else cands[0]
        if self.preedit:
            self.user_prefs.setdefault(self.app_bucket, {})[self.preedit] = chosen
        self.preedit = ""
        return chosen

    def forget(self, index: int) -> bool:
        cands = self.candidates(max(index + 1, 1))
        if not (0 <= index < len(cands)):
            return False
        bucket_prefs = self.user_prefs.get(self.app_bucket, {})
        if bucket_prefs.get(self.preedit) == cands[index]:
            del bucket_prefs[self.preedit]
            return True
        return False


def main() -> None:
    t_open0 = time.perf_counter_ns()
    engine = ReferenceEngine()
    open_ns = time.perf_counter_ns() - t_open0

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        req = json.loads(line)
        op = req.get("op")

        if op == "ping":
            resp = {
                "ok": True,
                "protocol": "ime-bench-proto/1",
                "name": "reference_python",
                "open_ns": open_ns,
                "capabilities": {
                    "context": True,
                    "fuzzy": True,
                    "forget": True,
                    "app_bucket": True,
                    "push_external": True,
                },
                "mem": read_mem_bytes(),
            }
        elif op == "reset_session":
            t0 = time.perf_counter_ns()
            engine.reset_session()
            resp = {"ok": True, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "set_context":
            t0 = time.perf_counter_ns()
            text = req.get("text")
            engine.context = "" if text is None else str(text)
            if req.get("app_bucket") is not None:
                engine.app_bucket = str(req["app_bucket"])
            resp = {"ok": True, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "push_external":
            t0 = time.perf_counter_ns()
            engine.context = (engine.context + str(req.get("text", "")))[-512:]
            resp = {"ok": True, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "set_fuzzy":
            t0 = time.perf_counter_ns()
            engine.fuzzy_rules = list(req.get("rules", []))
            resp = {"ok": True, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "push_key":
            t0 = time.perf_counter_ns()
            absorbed = engine.push_key(str(req.get("ch", "")))
            resp = {"ok": True, "absorbed": absorbed, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "push_keys":
            text = str(req.get("text", ""))
            top_k = int(req.get("top_k", 10))
            trace_top1 = bool(req.get("trace_top1", False))
            lats: List[int] = []
            trace: List[str] = []
            absorbed = 0
            for ch in text:
                t0 = time.perf_counter_ns()
                ok = engine.push_key(ch)
                lats.append(time.perf_counter_ns() - t0)
                if ok:
                    absorbed += 1
                if trace_top1:
                    c1 = engine.candidates(1)
                    trace.append(c1[0] if c1 else "")
            cands = engine.candidates(top_k)
            resp = {
                "ok": True,
                "absorbed_count": absorbed,
                "key_lats_ns": lats,
                "candidates": [{"text": c} for c in cands],
                "preedit": engine.preedit,
                "is_composing": bool(engine.preedit),
            }
            if trace_top1:
                resp["top1_trace"] = trace
        elif op == "backspace":
            t0 = time.perf_counter_ns()
            handled = bool(engine.preedit)
            engine.preedit = engine.preedit[:-1]
            resp = {"ok": True, "handled": handled, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "clear":
            t0 = time.perf_counter_ns()
            engine.preedit = ""
            resp = {"ok": True, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "candidates":
            max_k = int(req.get("max_k", 30))
            cands = engine.candidates(max_k)
            resp = {
                "ok": True,
                "candidates": [{"text": c} for c in cands],
                "preedit": engine.preedit,
                "is_composing": bool(engine.preedit),
            }
        elif op in ("select", "commit"):
            t0 = time.perf_counter_ns()
            committed = engine.commit(int(req.get("index", 0)))
            resp = {
                "ok": True,
                "committed": committed,
                "is_composing": bool(engine.preedit),
                "lat_ns": time.perf_counter_ns() - t0,
            }
        elif op == "commit_raw":
            t0 = time.perf_counter_ns()
            committed = engine.preedit or None
            engine.preedit = ""
            resp = {
                "ok": True,
                "committed": committed,
                "is_composing": False,
                "lat_ns": time.perf_counter_ns() - t0,
            }
        elif op == "forget":
            t0 = time.perf_counter_ns()
            changed = engine.forget(int(req.get("index", 0)))
            resp = {"ok": True, "changed": changed, "lat_ns": time.perf_counter_ns() - t0}
        elif op == "mem_stats":
            resp = {"ok": True, "mem": read_mem_bytes()}
        elif op == "quit":
            print(json.dumps({"ok": True}), flush=True)
            break
        else:
            resp = {"ok": False, "error": f"unknown op: {op}"}

        print(json.dumps(resp, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
