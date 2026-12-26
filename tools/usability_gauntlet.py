#!/usr/bin/env python3
"""Real-world Usability Gauntlet for Chinese IME black-box evaluation.

Evaluates any `ime-bench-proto/1` adapter across six high-discrimination
human usability dimensions without leaking raw blind items to stdout:

  1. bilingual_natural     All-lowercase CN+EN mixed typing & FEIR guard
  2. context_entity_relay  Zero-shot cursor-context entity recall & nil-reset isolation
  3. camouflaged_typo      Valid-pinyin 1-edit typo breakthrough & low-freq clean guard
  4. cross_domain_mixed    4-domain balanced clean / mixed_abbrev / mixed_typo
  5. switchless_accent     Default fuzzy-OFF regional accent recovery & clean guard
  6. orthogonal_rescue     Page-1 non-clone rescue & interactive prefix-lock UFR
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import queue
import re
import shlex
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

BENCH_ROOT = Path(__file__).resolve().parent.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

import runner

DEFAULT_GAUNTLET_DIR = BENCH_ROOT / "gauntlet"
ALL_DIMENSIONS = (
    "bilingual_natural",
    "context_entity_relay",
    "camouflaged_typo",
    "cross_domain_mixed",
    "switchless_accent",
    "orthogonal_rescue",
)


# ---------------------------------------------------------------------------
# Pure helper utilities
# ---------------------------------------------------------------------------

def _rate(hits: int, n: int) -> Optional[float]:
    return round(hits / n, 4) if n else None


def _avg_non_none(vals: Sequence[Optional[float]]) -> Optional[float]:
    clean = [v for v in vals if v is not None]
    return round(sum(clean) / len(clean), 4) if clean else None


def _lcp_len(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def _contains_all_terms_ci(text: str, terms: Sequence[str]) -> bool:
    words = set(re.findall(r"[a-z]+", text.lower()))
    return bool(terms) and all(t.lower() in words for t in terms)


def _stratified_limit(rows: List[dict], limit: int, key: str) -> List[dict]:
    if limit <= 0 or len(rows) <= limit:
        return rows
    groups: Dict[str, List[dict]] = {}
    for r in rows:
        groups.setdefault(str(r.get(key, "")), []).append(r)
    out: List[dict] = []
    ordered_keys = sorted(groups.keys())
    per = max(1, limit // len(ordered_keys))
    rem = max(0, limit - per * len(ordered_keys))
    for i, gk in enumerate(ordered_keys):
        take = per + (1 if i < rem else 0)
        out.extend(groups[gk][:take])
    return out[:limit]


def analyze_page1_orthogonal(gold: str, cands: Sequence[str], page_size: int = 5) -> dict:
    """Inspect top-5 candidates for orthogonal rescue quality on a Top-1 miss."""
    page = list(cands[:page_size])
    top1 = page[0] if page else ""
    top1_hit = (top1 == gold)
    if top1_hit:
        return {
            "top1_hit": True,
            "page1_exact_rescue": False,
            "useful_prefix_rescue": False,
            "tail_clone_count": 0,
            "tail_clone_slots": 0,
            "unique_2char_stems": len({c[:2] for c in page if c}),
        }

    alt = page[1:]
    exact_rescue = gold in alt
    top1_lcp = _lcp_len(top1, gold)
    useful_prefix = exact_rescue or any(
        bool(c) and gold.startswith(c) and len(c) > top1_lcp
        for c in alt
    )

    clone_cnt = 0
    clone_slots = 0
    if len(top1) >= 4:
        tail_margin = 2 if len(top1) >= 6 else 1
        min_shared = len(top1) - tail_margin
        for c in alt:
            clone_slots += 1
            if c != gold and len(c) == len(top1) and _lcp_len(c, top1) >= min_shared:
                clone_cnt += 1

    return {
        "top1_hit": False,
        "page1_exact_rescue": exact_rescue,
        "useful_prefix_rescue": useful_prefix,
        "tail_clone_count": clone_cnt,
        "tail_clone_slots": clone_slots,
        "unique_2char_stems": len({c[:2] for c in page if c}),
    }


# ---------------------------------------------------------------------------
# Parallel black-box query execution (supports app_bucket + fuzzy + context)
# ---------------------------------------------------------------------------

def _run_jobs(clients, jobs, run):
    """Each adapter owns one session at a time. Preserve input order across workers."""
    work = queue.SimpleQueue()
    for i, job in enumerate(jobs):
        work.put((i, job))
    out = [None] * len(jobs)

    def worker(cli):
        while True:
            try:
                i, job = work.get_nowait()
            except queue.Empty:
                return
            out[i] = run(cli, job)

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        list(pool.map(worker, clients))
    return out


def _reset(cli):
    cli.reset_session()
    if cli.capabilities.get("fuzzy"):
        cli.set_fuzzy([])


def _push(cli, keys, top_k, **kwargs):
    res = cli.push_keys(keys, top_k=top_k, **kwargs)
    if res.get("absorbed_count") != len(keys):
        raise ValueError("Adapter did not absorb every key")
    return res, [c["text"] for c in res["candidates"][:top_k]]


def eval_stateless_gauntlet_batch(clients, queries, fast_dev=False):
    def query(cli, job):
        keys, context, bucket = job
        _reset(cli)
        if cli.capabilities.get("context"):
            cli.set_context(context, app_bucket=bucket if cli.capabilities.get("app_bucket") else None)
        return _push(cli, keys, 5, fast=fast_dev)[1]

    return _run_jobs(clients, queries, query)


def eval_bilingual_natural(
    clients: List[runner.EngineClient],
    rows: List[dict],
    fast_dev: bool = False,
) -> dict:
    queries = [
        (r["input"], r.get("context", ""), r.get("app_bucket", "general"))
        for r in rows
    ]
    all_cands = eval_stateless_gauntlet_batch(clients, queries, fast_dev=fast_dev)

    pos_acc: Dict[str, Dict[str, int]] = {}
    neg_acc: Dict[str, Dict[str, int]] = {}

    def _new_pos() -> Dict[str, int]:
        return {
            "n": 0, "exact_top1": 0, "ci_top1": 0, "exact_top5": 0, "ci_top5": 0,
            "term_top1": 0, "term_top5": 0, "chars": 0, "edits_exact": 0, "edits_ci": 0,
        }

    def _new_neg() -> Dict[str, int]:
        return {
            "n": 0, "intrusion_top1": 0, "intrusion_top5": 0,
            "top1": 0, "top5": 0, "chars": 0, "edits": 0,
        }

    for r, cands in zip(rows, all_cands):
        gold = r["gold"]
        top1 = cands[0] if cands else ""
        sc = r["subcat"]
        if r["polarity"] == "positive":
            st = pos_acc.setdefault(sc, _new_pos())
            st["n"] += 1
            st["exact_top1"] += int(top1 == gold)
            st["ci_top1"] += int(top1.lower() == gold.lower())
            st["exact_top5"] += int(gold in cands[:5])
            st["ci_top5"] += int(any(c.lower() == gold.lower() for c in cands[:5]))
            terms = r.get("terms", [])
            st["term_top1"] += int(_contains_all_terms_ci(top1, terms))
            st["term_top5"] += int(any(_contains_all_terms_ci(c, terms) for c in cands[:5]))
            st["chars"] += len(gold)
            st["edits_exact"] += runner.levenshtein(gold, top1)
            st["edits_ci"] += runner.levenshtein(gold.lower(), top1.lower())
        else:
            st = neg_acc.setdefault(sc, _new_neg())
            st["n"] += 1
            st["intrusion_top1"] += int(runner.has_ascii_alpha(top1))
            st["intrusion_top5"] += int(any(runner.has_ascii_alpha(c) for c in cands[:5]))
            st["top1"] += int(top1 == gold)
            st["top5"] += int(gold in cands[:5])
            st["chars"] += len(gold)
            st["edits"] += runner.levenshtein(gold, top1)

    def _fmt_pos(v: Dict[str, int]) -> dict:
        n = v["n"]
        return {
            "n": n,
            "exact_top1": _rate(v["exact_top1"], n),
            "ci_top1": _rate(v["ci_top1"], n),
            "exact_top5": _rate(v["exact_top5"], n),
            "ci_top5": _rate(v["ci_top5"], n),
            "term_hit_top1": _rate(v["term_top1"], n),
            "term_hit_top5": _rate(v["term_top5"], n),
            "one_minus_cer_exact": runner.one_minus_cer(v["edits_exact"], v["chars"]) if n else None,
            "one_minus_cer_ci": runner.one_minus_cer(v["edits_ci"], v["chars"]) if n else None,
        }

    def _fmt_neg(v: Dict[str, int]) -> dict:
        n = v["n"]
        return {
            "n": n,
            "feir": _rate(v["intrusion_top1"], n),
            "feir_top5": _rate(v["intrusion_top5"], n),
            "intrusion_count": v["intrusion_top1"],
            "intrusion_top5_count": v["intrusion_top5"],
            "top1": _rate(v["top1"], n),
            "top5": _rate(v["top5"], n),
            "one_minus_cer": runner.one_minus_cer(v["edits"], v["chars"]) if n else None,
        }

    pos_tot = _new_pos()
    for v in pos_acc.values():
        for k in pos_tot:
            pos_tot[k] += v[k]
    neg_tot = _new_neg()
    for v in neg_acc.values():
        for k in neg_tot:
            neg_tot[k] += v[k]

    return {
        "positive": {
            **_fmt_pos(pos_tot),
            "by_subcat": {k: _fmt_pos(v) for k, v in sorted(pos_acc.items())},
        },
        "negative_guard": {
            **_fmt_neg(neg_tot),
            "by_subcat": {k: _fmt_neg(v) for k, v in sorted(neg_acc.items())},
        },
    }


# ---------------------------------------------------------------------------
# Dimension 2: context_entity_relay
# ---------------------------------------------------------------------------

def eval_context_entity_relay(
    clients: List[runner.EngineClient],
    rows: List[dict],
    fast_dev: bool = False,
) -> dict:
    def relay(cli, row):
        pages = {}
        for mode, field in (("full", "input_full"), ("abbr", "input_abbrev")):
            _reset(cli)
            # Measure lift within A. Compare B to its own clean page, without
            # resetting the session between the context and nil probes.
            for label, bucket, ctx in (
                ("no", row["app_bucket"], None),
                ("control", row["other_app_bucket"], None),
                ("ctx", row["app_bucket"], row["context"]),
                ("nil", row["other_app_bucket"], None),
            ):
                cli.clear()
                cli.set_context(ctx, app_bucket=bucket)
                pages[f"{label}_{mode}"] = _push(cli, row[field], 5, fast=fast_dev)[1]
        return pages

    results = _run_jobs(clients, rows, relay)

    def _new_acc() -> Dict[str, int]:
        return {
            "n": 0,
            "no_full_t1": 0, "no_full_ent1": 0, "no_abbr_ent1": 0,
            "ctx_full_t1": 0, "ctx_full_t5": 0, "ctx_full_ent1": 0, "ctx_full_ent5": 0,
            "ctx_abbr_t1": 0, "ctx_abbr_t5": 0, "ctx_abbr_ent1": 0, "ctx_abbr_ent5": 0,
            "ctx_activated": 0, "nil_iso_all": 0, "nil_iso_act": 0, "nil_ent_leaks": 0,
        }

    by_cat: Dict[str, Dict[str, int]] = {}
    for r, res in zip(rows, results):
        assert res is not None
        cat = r["category"]
        ent = r["entity"]
        gold = r["gold"]
        st = by_cat.setdefault(cat, _new_acc())
        st["n"] += 1

        no_f1 = res["no_full"][0] if res["no_full"] else ""
        no_a1 = res["no_abbr"][0] if res["no_abbr"] else ""
        cf1 = res["ctx_full"][0] if res["ctx_full"] else ""
        ca1 = res["ctx_abbr"][0] if res["ctx_abbr"] else ""

        st["no_full_t1"] += int(no_f1 == gold)
        st["no_full_ent1"] += int(ent in no_f1)
        st["no_abbr_ent1"] += int(ent in no_a1)

        st["ctx_full_t1"] += int(cf1 == gold)
        st["ctx_full_t5"] += int(gold in res["ctx_full"][:5])
        st["ctx_full_ent1"] += int(ent in cf1)
        st["ctx_full_ent5"] += int(any(ent in c for c in res["ctx_full"][:5]))

        st["ctx_abbr_t1"] += int(ca1 == gold)
        st["ctx_abbr_t5"] += int(gold in res["ctx_abbr"][:5])
        st["ctx_abbr_ent1"] += int(ent in ca1)
        st["ctx_abbr_ent5"] += int(any(ent in c for c in res["ctx_abbr"][:5]))

        activated = cf1 != no_f1 or ca1 != no_a1
        st["ctx_activated"] += int(activated)
        isolated = all(res[f"nil_{m}"] == res[f"control_{m}"] for m in ("full", "abbr"))
        st["nil_iso_all"] += int(isolated)
        st["nil_iso_act"] += int(activated and isolated)

        def entity_rank(page):
            return next((i for i, text in enumerate(page) if ent in text), 5)

        if any(entity_rank(res[f"nil_{m}"]) < entity_rank(res[f"control_{m}"])
               for m in ("full", "abbr")):
            st["nil_ent_leaks"] += 1

    def _fmt(v: Dict[str, int]) -> dict:
        n = v["n"]
        act = v["ctx_activated"]
        no_f = _rate(v["no_full_t1"], n)
        cf = _rate(v["ctx_full_t1"], n)
        no_fe = _rate(v["no_full_ent1"], n)
        cfe = _rate(v["ctx_full_ent1"], n)
        no_ae = _rate(v["no_abbr_ent1"], n)
        cae = _rate(v["ctx_abbr_ent1"], n)
        return {
            "n": n,
            "no_ctx_full_top1": no_f,
            "no_ctx_full_entity_top1": no_fe,
            "no_ctx_abbrev_entity_top1": no_ae,
            "ctx_full_top1": cf,
            "ctx_full_top5": _rate(v["ctx_full_t5"], n),
            "ctx_full_entity_top1": cfe,
            "ctx_full_entity_top5": _rate(v["ctx_full_ent5"], n),
            "ctx_abbrev_top1": _rate(v["ctx_abbr_t1"], n),
            "ctx_abbrev_top5": _rate(v["ctx_abbr_t5"], n),
            "ctx_abbrev_entity_top1": cae,
            "ctx_abbrev_entity_top5": _rate(v["ctx_abbr_ent5"], n),
            "delta_full_top1_pp": round((cf - no_f) * 100, 2) if (cf is not None and no_f is not None) else None,
            "delta_full_entity_top1_pp": round((cfe - no_fe) * 100, 2) if (cfe is not None and no_fe is not None) else None,
            "delta_abbrev_entity_top1_pp": round((cae - no_ae) * 100, 2) if (cae is not None and no_ae is not None) else None,
            "context_activated_count": act,
            "nil_isolation_all_rate": _rate(v["nil_iso_all"], n),
            "nil_isolation_activated_rate": _rate(v["nil_iso_act"], act) if act else None,
            "nil_entity_leak_count": v["nil_ent_leaks"],
            "nil_entity_leak_rate": _rate(v["nil_ent_leaks"], n),
        }

    tot = _new_acc()
    for v in by_cat.values():
        for k in tot:
            tot[k] += v[k]

    return {
        **_fmt(tot),
        "by_category": {k: _fmt(v) for k, v in sorted(by_cat.items())},
    }


# ---------------------------------------------------------------------------
# Dimension 3: camouflaged_typo
# ---------------------------------------------------------------------------

def eval_camouflaged_typo(
    clients: List[runner.EngineClient],
    rows: List[dict],
    han_readings: Dict[str, Tuple[str, ...]],
    fast_dev: bool = False,
) -> dict:
    queries = [
        (r["input"], r.get("context", ""), r.get("app_bucket", "general"))
        for r in rows
    ]
    all_cands = eval_stateless_gauntlet_batch(clients, queries, fast_dev=fast_dev)

    def _new_typo() -> Dict[str, Any]:
        return {"n": 0, "hits": [0, 0, 0, 0, 0], "chars": 0, "edits": 0}

    typo_by_kind: Dict[str, Dict[str, Any]] = {}
    guard = {"n": 0, "top1": 0, "top5": 0, "target_t1": 0, "target_t5": 0, "false_corr": 0, "chars": 0, "edits": 0}

    for r, cands in zip(rows, all_cands):
        gold = r["gold"]
        top1 = cands[0] if cands else ""
        if r["polarity"] == "typo":
            ek = r["error_kind"]
            st = typo_by_kind.setdefault(ek, _new_typo())
            st["n"] += 1
            rank = runner._page_rank(cands, gold, 5)
            if rank is not None:
                st["hits"][rank - 1] += 1
            st["chars"] += len(gold)
            st["edits"] += runner.levenshtein(gold, top1)
        else:
            guard["n"] += 1
            guard["top1"] += int(top1 == gold)
            guard["top5"] += int(gold in cands[:5])
            tw = r.get("target_word", "")
            guard["target_t1"] += int(bool(tw) and tw in top1)
            guard["target_t5"] += int(bool(tw) and any(tw in c for c in cands[:5]))
            guard["false_corr"] += int(
                runner.is_false_typo_correction(top1, gold, r["clean_input"], han_readings)
            )
            guard["chars"] += len(gold)
            guard["edits"] += runner.levenshtein(gold, top1)

    def _fmt_typo(st: Dict[str, Any]) -> dict:
        n = st["n"]
        pm = runner.page_metrics(st["hits"], n)
        return {
            "n": n,
            "top1": pm["space_commit_rate"],
            "top3": pm["top3_rate"],
            "top5": pm["page1_reachability"],
            "page1_mrr": pm["page1_mrr"],
            "one_minus_cer": runner.one_minus_cer(st["edits"], st["chars"]) if n else None,
        }

    typo_tot = _new_typo()
    for st in typo_by_kind.values():
        typo_tot["n"] += st["n"]
        for i in range(5):
            typo_tot["hits"][i] += st["hits"][i]
        typo_tot["chars"] += st["chars"]
        typo_tot["edits"] += st["edits"]

    gn = guard["n"]
    return {
        "typo": {
            **_fmt_typo(typo_tot),
            "by_error_kind": {k: _fmt_typo(v) for k, v in sorted(typo_by_kind.items())},
        },
        "clean_guard": {
            "n": gn,
            "clean_top1": _rate(guard["top1"], gn),
            "clean_top5": _rate(guard["top5"], gn),
            "target_word_top1": _rate(guard["target_t1"], gn),
            "target_word_top5": _rate(guard["target_t5"], gn),
            "false_corr_count": guard["false_corr"],
            "false_corr_rate": _rate(guard["false_corr"], gn),
            "one_minus_cer": runner.one_minus_cer(guard["edits"], guard["chars"]) if gn else None,
        },
    }


# ---------------------------------------------------------------------------
# Dimension 4: cross_domain_mixed
# ---------------------------------------------------------------------------

def eval_cross_domain_mixed(
    clients: List[runner.EngineClient],
    rows: List[dict],
    fast_dev: bool = False,
) -> dict:
    modes = ("clean", "mixed_abbrev", "mixed_typo")
    queries: List[Tuple[str, str, str]] = []
    meta: List[Tuple[int, str]] = []
    for idx, r in enumerate(rows):
        ctx = r.get("context", "")
        bucket = r.get("app_bucket", "general")
        for m in modes:
            queries.append((r["inputs"][m], ctx, bucket))
            meta.append((idx, m))

    all_cands = eval_stateless_gauntlet_batch(clients, queries, fast_dev=fast_dev)

    def _new_cell() -> Dict[str, Any]:
        return {"n": 0, "hits": [0, 0, 0, 0, 0], "len_viol": 0, "chars": 0, "edits": 0}

    grid: Dict[str, Dict[str, Dict[str, Any]]] = {m: {} for m in modes}
    for (idx, m), cands in zip(meta, all_cands):
        r = rows[idx]
        dom = r["domain"]
        gold = r["gold"]
        top1 = cands[0] if cands else ""
        st = grid[m].setdefault(dom, _new_cell())
        st["n"] += 1
        rank = runner._page_rank(cands, gold, 5)
        if rank is not None:
            st["hits"][rank - 1] += 1
        st["len_viol"] += int(len(top1) != len(gold))
        st["chars"] += len(gold)
        st["edits"] += runner.levenshtein(gold, top1)

    out: Dict[str, Any] = {}
    for m in modes:
        by_dom: Dict[str, dict] = {}
        for dom, st in sorted(grid[m].items()):
            n = st["n"]
            pm = runner.page_metrics(st["hits"], n)
            by_dom[dom] = {
                "n": n,
                "top1": pm["space_commit_rate"],
                "top3": pm["top3_rate"],
                "top5": pm["page1_reachability"],
                "page1_mrr": pm["page1_mrr"],
                "len_violation_rate": _rate(st["len_viol"], n),
                "one_minus_cer": runner.one_minus_cer(st["edits"], st["chars"]) if n else None,
            }
        dom_t1 = {d: v["top1"] for d, v in by_dom.items() if v["top1"] is not None}
        min_dom = min(dom_t1, key=lambda d: dom_t1[d]) if dom_t1 else None
        max_dom = max(dom_t1, key=lambda d: dom_t1[d]) if dom_t1 else None
        out[m] = {
            "n": sum(v["n"] for v in by_dom.values()),
            "macro_top1": _avg_non_none([v["top1"] for v in by_dom.values()]),
            "macro_top3": _avg_non_none([v["top3"] for v in by_dom.values()]),
            "macro_top5": _avg_non_none([v["top5"] for v in by_dom.values()]),
            "macro_page1_mrr": _avg_non_none([v["page1_mrr"] for v in by_dom.values()]),
            "macro_len_violation_rate": _avg_non_none([v["len_violation_rate"] for v in by_dom.values()]),
            "min_domain_top1": dom_t1[min_dom] if min_dom else None,
            "max_domain_top1": dom_t1[max_dom] if max_dom else None,
            "domain_spread": round(dom_t1[max_dom] - dom_t1[min_dom], 4) if (min_dom and max_dom) else None,
            "worst_domain": min_dom,
            "by_domain": by_dom,
        }
    return out


# ---------------------------------------------------------------------------
# Dimension 5: switchless_accent (default fuzzy OFF)
# ---------------------------------------------------------------------------

def eval_switchless_accent(
    clients: List[runner.EngineClient],
    rows: List[dict],
    han_readings: Dict[str, Tuple[str, ...]],
    fast_dev: bool = False,
) -> dict:
    queries: List[Tuple[str, str, str]] = []
    meta: List[Tuple[int, str]] = []
    for idx, r in enumerate(rows):
        ctx = r.get("context", "")
        # Explicitly keep fuzzy rules = [] (default OFF state).
        queries.append((r["input_accent"], ctx, "chat"))
        meta.append((idx, "accent"))
        queries.append((r["input_standard"], ctx, "chat"))
        meta.append((idx, "standard"))

    all_cands = eval_stateless_gauntlet_batch(clients, queries, fast_dev=fast_dev)

    def _new_acc() -> Dict[str, Any]:
        return {"n": 0, "hits": [0, 0, 0, 0, 0], "false_corr": 0, "chars": 0, "edits": 0}

    acc_by_grp: Dict[str, Dict[str, Any]] = {}
    std_by_grp: Dict[str, Dict[str, Any]] = {}

    for (idx, mode), cands in zip(meta, all_cands):
        r = rows[idx]
        grp = r["accent_group"]
        gold = r["gold"]
        top1 = cands[0] if cands else ""
        target = acc_by_grp if mode == "accent" else std_by_grp
        st = target.setdefault(grp, _new_acc())
        st["n"] += 1
        rank = runner._page_rank(cands, gold, 5)
        if rank is not None:
            st["hits"][rank - 1] += 1
        if mode == "standard":
            st["false_corr"] += int(
                runner.is_false_typo_correction(top1, gold, r["input_standard"], han_readings)
            )
        st["chars"] += len(gold)
        st["edits"] += runner.levenshtein(gold, top1)

    def _fmt(st: Dict[str, Any], include_fc: bool) -> dict:
        n = st["n"]
        pm = runner.page_metrics(st["hits"], n)
        d = {
            "n": n,
            "top1": pm["space_commit_rate"],
            "top3": pm["top3_rate"],
            "top5": pm["page1_reachability"],
            "page1_mrr": pm["page1_mrr"],
            "one_minus_cer": runner.one_minus_cer(st["edits"], st["chars"]) if n else None,
        }
        if include_fc:
            d["false_corr_count"] = st["false_corr"]
            d["false_corr_rate"] = _rate(st["false_corr"], n)
        return d

    def _combine(by_grp: Dict[str, Dict[str, Any]], include_fc: bool) -> dict:
        tot = _new_acc()
        for st in by_grp.values():
            tot["n"] += st["n"]
            for i in range(5):
                tot["hits"][i] += st["hits"][i]
            tot["false_corr"] += st["false_corr"]
            tot["chars"] += st["chars"]
            tot["edits"] += st["edits"]
        return {
            **_fmt(tot, include_fc),
            "by_group": {k: _fmt(v, include_fc) for k, v in sorted(by_grp.items())},
        }

    return {
        "fuzzy_switch_enabled": False,
        "accent": _combine(acc_by_grp, include_fc=False),
        "standard_control": _combine(std_by_grp, include_fc=True),
    }


# ---------------------------------------------------------------------------
# Dimension 6: orthogonal_rescue (interactive page-1 diversity + prefix lock UFR)
# ---------------------------------------------------------------------------

def run_orthogonal_interactive(
    client: runner.EngineClient,
    gold: str,
    input_str: str,
    context: str,
    app_bucket: str,
    page_size: int = 5,
    max_k: int = 30,
) -> dict:
    """Run one clean interactive typing + greedy prefix-lock session and inspect page-1 rescue."""
    _reset(client)
    if client.capabilities.get("context", False):
        client.set_context(
            context,
            app_bucket=app_bucket if client.capabilities.get("app_bucket", False) else None,
        )

    res, init_cands = _push(client, input_str, max_k, trace_top1=True)
    key_lats = list(res.get("key_lats_ns", []))
    ortho = analyze_page1_orthogonal(gold, init_cands, page_size=page_size)
    page_rank = runner._page_rank(init_cands, gold, page_size)

    # Greedy longest-prefix interactive selection (exact protocol of runner.select_target_interactively)
    remaining = gold
    cands = init_cands
    select_keys = 0
    prefix_locks = 0
    committed_text = ""
    ok = False
    is_composing = bool(res.get("is_composing", True))

    advancing = False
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
        if not select_keys and 0 < best_idx < min(page_size, len(init_cands)):
            advancing = len(chosen) > _lcp_len(init_cands[0], gold)
        select_keys += (best_idx // page_size) + 1
        s_resp = client.select(best_idx)
        remaining = remaining[len(chosen):]
        is_composing = bool(s_resp.get("is_composing", False))
        if s_resp.get("committed") is not None:
            committed_text += s_resp["committed"]
        elif is_composing:
            prefix_locks += 1
        if not is_composing:
            ok = (committed_text == gold)
            break
        cands = []

    # A displayed match that commits the wrong text is not a rescue.
    if not ok or select_keys != 1:
        page_rank = None
    ortho["top1_hit"] = page_rank == 1
    ortho["page1_exact_rescue"] = page_rank is not None and page_rank > 1
    ortho["useful_prefix_rescue"] = ortho["page1_exact_rescue"] or (ok and advancing and prefix_locks > 0)
    return {
        "ok": ok,
        "page_rank": page_rank,
        "select_keys": select_keys,
        "via_lock": bool(ok and prefix_locks > 0),
        "key_lats_ns": key_lats,
        "ortho": ortho,
    }


def eval_orthogonal_rescue(
    clients: List[runner.EngineClient],
    rows: List[dict],
) -> dict:
    modes = ("full", "mixed_abbrev", "single_typo")
    jobs: List[Tuple[int, str]] = [(i, m) for i in range(len(rows)) for m in modes]

    def evaluate(cli, job):
        i, mode = job
        row = rows[i]
        return run_orthogonal_interactive(
            cli, row["gold"], row["inputs"][mode],
            row.get("context", ""), row.get("app_bucket", "general"),
        )

    outcomes = _run_jobs(clients, jobs, evaluate)

    by_mode: Dict[str, dict] = {}
    all_key_lats: List[int] = []

    for m in modes:
        m_items = [o for (_, jm), o in zip(jobs, outcomes) if jm == m and o is not None]
        n = len(m_items)
        hits = [0, 0, 0, 0, 0]
        completed = 0
        via_lock = 0
        miss_n = 0
        exact_rescue = 0
        useful_rescue = 0
        clone_cnt = 0
        clone_slots = 0
        nonclone_slots = 0
        miss_stems_sum = 0
        comp_keys_sum = 0
        miss_recovered_via_lock = 0
        m_lats: List[int] = []

        for o in m_items:
            m_lats.extend(o["key_lats_ns"])
            all_key_lats.extend(o["key_lats_ns"])
            pr = o["page_rank"]
            if pr is not None:
                hits[pr - 1] += 1
            if o["ok"]:
                completed += 1
                comp_keys_sum += o["select_keys"]
            if o["via_lock"]:
                via_lock += 1
            ot = o["ortho"]
            if ot["top1_hit"]:
                nonclone_slots += 4
            else:
                nonclone_slots += ot["tail_clone_slots"] - ot["tail_clone_count"]
                miss_n += 1
                exact_rescue += int(ot["page1_exact_rescue"])
                useful_rescue += int(ot["useful_prefix_rescue"])
                clone_cnt += ot["tail_clone_count"]
                clone_slots += ot["tail_clone_slots"]
                miss_stems_sum += ot["unique_2char_stems"]
                if o["ok"] and o["via_lock"]:
                    miss_recovered_via_lock += 1

        pm = runner.page_metrics(hits, n)
        comp_rate = _rate(completed, n)
        ufr = round(1.0 - comp_rate, 4) if comp_rate is not None else None
        by_mode[m] = {
            "n": n,
            "space_commit_rate": pm["space_commit_rate"],
            "top3_rate": pm["top3_rate"],
            "page1_reachability": pm["page1_reachability"],
            "page1_mrr": pm["page1_mrr"],
            "miss_count": miss_n,
            "page1_exact_rescue_rate": _rate(exact_rescue, miss_n) if miss_n else None,
            "useful_prefix_rescue_rate": _rate(useful_rescue, miss_n) if miss_n else None,
            "tail_clone_ratio": _rate(clone_cnt, clone_slots),
            # Fixed denominators prevent a promotion to first from lowering the score.
            "first_or_rescued": _rate(hits[0] + useful_rescue, n),
            "first_or_nonclone": _rate(nonclone_slots, 4 * n),
            "avg_unique_2char_stems_on_miss": round(miss_stems_sum / miss_n, 3) if miss_n else None,
            "completion_rate": comp_rate,
            "ufr": ufr,
            "via_lock_count": via_lock,
            "via_lock_rate": _rate(via_lock, n),
            "miss_lock_recovery_rate": _rate(miss_recovered_via_lock, miss_n) if miss_n else None,
            "avg_select_keys_completed": round(comp_keys_sum / completed, 3) if completed else None,
            "key_latency_ms": runner.latency_summary_ms(m_lats),
        }

    return {
        "macro_first_or_rescued": _avg_non_none([by_mode[m]["first_or_rescued"] for m in modes]),
        "macro_first_or_nonclone": _avg_non_none([by_mode[m]["first_or_nonclone"] for m in modes]),
        "macro_space_commit_rate": _avg_non_none([by_mode[m]["space_commit_rate"] for m in modes]),
        "macro_page1_mrr": _avg_non_none([by_mode[m]["page1_mrr"] for m in modes]),
        "macro_page1_exact_rescue_rate": _avg_non_none([by_mode[m]["page1_exact_rescue_rate"] for m in modes]),
        "macro_useful_prefix_rescue_rate": _avg_non_none([by_mode[m]["useful_prefix_rescue_rate"] for m in modes]),
        "macro_tail_clone_ratio": _avg_non_none([by_mode[m]["tail_clone_ratio"] for m in modes]),
        "macro_completion_rate": _avg_non_none([by_mode[m]["completion_rate"] for m in modes]),
        "macro_ufr": _avg_non_none([by_mode[m]["ufr"] for m in modes]),
        "key_latency_ms": runner.latency_summary_ms(all_key_lats),
        "by_mode": by_mode,
    }


# ---------------------------------------------------------------------------
# Transparent Composite Usability Score (0-100)
# ---------------------------------------------------------------------------

def compute_usability_score(dims: Dict[str, Any]) -> dict:
    """Compute transparent per-dimension subscores and total 0-100 Usability Index."""
    breakdown: Dict[str, dict] = {}
    earned = 0.0
    possible = 0.0

    def _nz(val: Optional[float]) -> float:
        return 0.0 if val is None else float(val)

    if "bilingual_natural" in dims:
        d = dims["bilingual_natural"]
        pos = d["positive"]
        neg = d["negative_guard"]
        raw = (
            8.0 * _nz(pos["ci_top1"])
            + 4.0 * _nz(pos["exact_top1"])
            + 3.0 * _nz(pos["ci_top5"])
            + 3.0 * _nz(neg["top1"])
            - 40.0 * _nz(neg["feir"])
        )
        pts = round(max(0.0, min(18.0, raw)), 2)
        breakdown["bilingual_natural"] = {"score": pts, "max": 18.0}
        earned += pts
        possible += 18.0

    if "context_entity_relay" in dims:
        d = dims["context_entity_relay"]
        iso = _nz(d["nil_isolation_activated_rate"])
        leak = _nz(d["nil_entity_leak_rate"])
        raw = (
            5.0 * _nz(d["ctx_full_top1"])
            + 3.0 * _nz(d["ctx_full_entity_top1"])
            + 4.0 * _nz(d["ctx_abbrev_entity_top1"])
            + 2.0 * _nz(d["ctx_abbrev_entity_top5"])
            + 2.0 * iso
            - 20.0 * leak
        )
        pts = round(max(0.0, min(16.0, raw)), 2)
        breakdown["context_entity_relay"] = {"score": pts, "max": 16.0}
        earned += pts
        possible += 16.0

    if "camouflaged_typo" in dims:
        d = dims["camouflaged_typo"]
        tp = d["typo"]
        cg = d["clean_guard"]
        raw = (
            7.0 * _nz(tp["top1"])
            + 5.0 * _nz(tp["top5"])
            + 4.0 * _nz(cg["clean_top1"])
            - 100.0 * _nz(cg["false_corr_rate"])
        )
        pts = round(max(0.0, min(16.0, raw)), 2)
        breakdown["camouflaged_typo"] = {"score": pts, "max": 16.0}
        earned += pts
        possible += 16.0

    if "cross_domain_mixed" in dims:
        d = dims["cross_domain_mixed"]
        raw = (
            4.0 * _nz(d["clean"]["macro_top1"])
            + 5.0 * _nz(d["mixed_abbrev"]["macro_top1"])
            + 4.0 * _nz(d["mixed_abbrev"]["min_domain_top1"])
            + 4.0 * _nz(d["mixed_typo"]["macro_top1"])
            + 3.0 * _nz(d["mixed_typo"]["min_domain_top1"])
        )
        pts = round(max(0.0, min(20.0, raw)), 2)
        breakdown["cross_domain_mixed"] = {"score": pts, "max": 20.0}
        earned += pts
        possible += 20.0

    if "switchless_accent" in dims:
        d = dims["switchless_accent"]
        acc = d["accent"]
        std = d["standard_control"]
        raw = (
            6.0 * _nz(acc["top1"])
            + 4.0 * _nz(acc["top5"])
            + 4.0 * _nz(std["top1"])
            - 50.0 * _nz(std["false_corr_rate"])
        )
        pts = round(max(0.0, min(14.0, raw)), 2)
        breakdown["switchless_accent"] = {"score": pts, "max": 14.0}
        earned += pts
        possible += 14.0

    if "orthogonal_rescue" in dims:
        d = dims["orthogonal_rescue"]
        raw = (
            4.0 * _nz(d["macro_page1_mrr"])
            + 4.0 * _nz(d["macro_first_or_rescued"])
            + 2.0 * _nz(d["macro_first_or_nonclone"])
            + 6.0 * _nz(d["macro_completion_rate"])
        )
        pts = round(max(0.0, min(16.0, raw)), 2)
        breakdown["orthogonal_rescue"] = {"score": pts, "max": 16.0}
        earned += pts
        possible += 16.0

    return {
        "total": round(earned, 2),
        "max_possible": round(possible, 2),
        "breakdown": breakdown,
    }


# ---------------------------------------------------------------------------
# Markdown & terminal formatting (strictly aggregate; zero item text leaks)
# ---------------------------------------------------------------------------

def _pct(v: Optional[float]) -> str:
    return "N/A" if v is None else f"{v * 100:.2f}%"


def _pp_delta(cur: Optional[float], base: Optional[float], lower_better: bool = False) -> str:
    if cur is None or base is None:
        return "N/A"
    d = (cur - base) * 100.0
    sign = "+" if d >= 0 else ""
    tag = ""
    if abs(d) >= 0.05:
        good = (d < 0) if lower_better else (d > 0)
        tag = " ↑" if good else " ↓"
    return f"{sign}{d:.2f} pp{tag}"


def render_markdown(report: dict, baseline: Optional[dict] = None) -> str:
    dims = report["dimensions"]
    bdims = baseline["dimensions"] if baseline else {}
    sc = report["score"]
    bsc = baseline["score"] if baseline else None
    lines: List[str] = []

    status = "COMPLETE" if report.get("complete") else "INCOMPLETE (partial / fast-dev)"
    lines.append(f"# Usability Gauntlet Report: `{report['name']}`")
    lines.append("")
    lines.append(f"- **Schema**: `{report['schema']}` | **Status**: `{status}` | **Elapsed**: `{report['elapsed_s']:.1f}s`")
    if bsc:
        delta_s = sc["total"] - bsc["total"]
        sign = "+" if delta_s >= 0 else ""
        lines.append(
            f"- **Composite Usability Score**: **{sc['total']:.2f} / {sc['max_possible']:.0f}** "
            f"(vs `{baseline['name']}`: {bsc['total']:.2f}, **{sign}{delta_s:.2f}**)"
        )
    else:
        lines.append(f"- **Composite Usability Score**: **{sc['total']:.2f} / {sc['max_possible']:.0f}**")
    lines.append("")

    # Summary headline table
    if baseline:
        lines.append("| Dimension | Key Metrics | Current | Baseline | Delta |")
        lines.append("|---|---|---:|---:|---:|")
    else:
        lines.append("| Dimension | Key Metrics | Score / Value |")
        lines.append("|---|---|---:|")

    def _row(dim_label: str, metric_label: str, cur_s: str, base_s: str = "", delta_s: str = "") -> None:
        if baseline:
            lines.append(f"| {dim_label} | {metric_label} | {cur_s} | {base_s} | {delta_s} |")
        else:
            lines.append(f"| {dim_label} | {metric_label} | {cur_s} |")

    if "bilingual_natural" in dims:
        d = dims["bilingual_natural"]
        bd = bdims.get("bilingual_natural", {})
        pos, neg = d["positive"], d["negative_guard"]
        bpos, bneg = bd.get("positive", {}), bd.get("negative_guard", {})
        _row("**1. Bilingual Natural**", "CI Top-1 (Exact Top-1 / CI Top-5)",
             f"{_pct(pos['ci_top1'])} ({_pct(pos['exact_top1'])} / {_pct(pos['ci_top5'])})",
             f"{_pct(bpos.get('ci_top1'))} ({_pct(bpos.get('exact_top1'))} / {_pct(bpos.get('ci_top5'))})",
             _pp_delta(pos["ci_top1"], bpos.get("ci_top1")))
        _row("↳ Pure-ZH Guard", "FEIR (lower=better) / Neg Top-1",
             f"{_pct(neg['feir'])} / {_pct(neg['top1'])}",
             f"{_pct(bneg.get('feir'))} / {_pct(bneg.get('top1'))}",
             _pp_delta(neg["feir"], bneg.get("feir"), lower_better=True))

    if "context_entity_relay" in dims:
        d = dims["context_entity_relay"]
        bd = bdims.get("context_entity_relay", {})
        _row("**2. Context Entity Relay**", "Ctx Full Top-1 (Entity Top-1)",
             f"{_pct(d['ctx_full_top1'])} ({_pct(d['ctx_full_entity_top1'])})",
             f"{_pct(bd.get('ctx_full_top1'))} ({_pct(bd.get('ctx_full_entity_top1'))})",
             _pp_delta(d["ctx_full_entity_top1"], bd.get("ctx_full_entity_top1")))
        _row("↳ Same-app control", "No-context Full T1 / Entity T1 (Full, Abbrev)",
             f"{_pct(d['no_ctx_full_top1'])} / {_pct(d['no_ctx_full_entity_top1'])}, {_pct(d['no_ctx_abbrev_entity_top1'])}",
             f"{_pct(bd.get('no_ctx_full_top1'))} / {_pct(bd.get('no_ctx_full_entity_top1'))}, {_pct(bd.get('no_ctx_abbrev_entity_top1'))}",
             _pp_delta(d["no_ctx_full_top1"], bd.get("no_ctx_full_top1")))
        _row("↳ Cross-app reset", "Activated / Nil page unchanged (all) / Leaks",
             f"{d['context_activated_count']} / {_pct(d['nil_isolation_all_rate'])} / {d['nil_entity_leak_count']}",
             f"{bd.get('context_activated_count')} / {_pct(bd.get('nil_isolation_all_rate'))} / {bd.get('nil_entity_leak_count')}",
             _pp_delta(d["nil_isolation_all_rate"], bd.get("nil_isolation_all_rate")))
        _row("↳ Abbrev & Isolation", "Ctx Abbrev Ent T1/T5 · Activated Nil Iso",
             f"{_pct(d['ctx_abbrev_entity_top1'])}/{_pct(d['ctx_abbrev_entity_top5'])} · {_pct(d['nil_isolation_activated_rate'])}",
             f"{_pct(bd.get('ctx_abbrev_entity_top1'))}/{_pct(bd.get('ctx_abbrev_entity_top5'))} · {_pct(bd.get('nil_isolation_activated_rate'))}",
             _pp_delta(d["ctx_abbrev_entity_top1"], bd.get("ctx_abbrev_entity_top1")))

    if "camouflaged_typo" in dims:
        d = dims["camouflaged_typo"]
        bd = bdims.get("camouflaged_typo", {})
        tp, cg = d["typo"], d["clean_guard"]
        btp, bcg = bd.get("typo", {}), bd.get("clean_guard", {})
        _row("**3. Camouflaged Typo**", "Valid-Pinyin Typo Top-1 / Top-5",
             f"{_pct(tp['top1'])} / {_pct(tp['top5'])}",
             f"{_pct(btp.get('top1'))} / {_pct(btp.get('top5'))}",
             _pp_delta(tp["top1"], btp.get("top1")))
        _row("↳ Clean Guard", "False-Corr (lower=better) / Clean Top-1",
             f"{_pct(cg['false_corr_rate'])} / {_pct(cg['clean_top1'])}",
             f"{_pct(bcg.get('false_corr_rate'))} / {_pct(bcg.get('clean_top1'))}",
             _pp_delta(cg["false_corr_rate"], bcg.get("false_corr_rate"), lower_better=True))

    if "cross_domain_mixed" in dims:
        d = dims["cross_domain_mixed"]
        bd = bdims.get("cross_domain_mixed", {})
        for m, lbl in (("clean", "Clean"), ("mixed_abbrev", "Mixed-Abbrev"), ("mixed_typo", "Mixed+Typo")):
            cm = d[m]
            bm = bd.get(m, {})
            _row(f"**4. Cross-Domain ({lbl})**", f"Macro T1 (MinDom={cm['worst_domain']})",
                 f"{_pct(cm['macro_top1'])} (min {_pct(cm['min_domain_top1'])})",
                 f"{_pct(bm.get('macro_top1'))} (min {_pct(bm.get('min_domain_top1'))})",
                 _pp_delta(cm["macro_top1"], bm.get("macro_top1")))

    if "switchless_accent" in dims:
        d = dims["switchless_accent"]
        bd = bdims.get("switchless_accent", {})
        ac, st = d["accent"], d["standard_control"]
        bac, bst = bd.get("accent", {}), bd.get("standard_control", {})
        _row("**5. Switchless Accent**", "Fuzzy-OFF Accent Top-1 / Top-5",
             f"{_pct(ac['top1'])} / {_pct(ac['top5'])}",
             f"{_pct(bac.get('top1'))} / {_pct(bac.get('top5'))}",
             _pp_delta(ac["top1"], bac.get("top1")))
        _row("↳ Standard Control", "Standard Top-1 / False-Corr",
             f"{_pct(st['top1'])} / {_pct(st['false_corr_rate'])}",
             f"{_pct(bst.get('top1'))} / {_pct(bst.get('false_corr_rate'))}",
             _pp_delta(st["top1"], bst.get("top1")))

    if "orthogonal_rescue" in dims:
        d = dims["orthogonal_rescue"]
        bd = bdims.get("orthogonal_rescue", {})
        _row("**6. Orthogonal Rescue**", "Useful Prefix Rescue / Tail-Clone Ratio",
             f"{_pct(d['macro_useful_prefix_rescue_rate'])} / {_pct(d['macro_tail_clone_ratio'])}",
             f"{_pct(bd.get('macro_useful_prefix_rescue_rate'))} / {_pct(bd.get('macro_tail_clone_ratio'))}",
             _pp_delta(d["macro_useful_prefix_rescue_rate"], bd.get("macro_useful_prefix_rescue_rate")))
        _row("↳ Interactive UFR", "Macro Completion / UFR (lower=better)",
             f"{_pct(d['macro_completion_rate'])} / {_pct(d['macro_ufr'])}",
             f"{_pct(bd.get('macro_completion_rate'))} / {_pct(bd.get('macro_ufr'))}",
             _pp_delta(d["macro_ufr"], bd.get("macro_ufr"), lower_better=True))

    lines.append("")

    # Per-domain breakdown for cross_domain_mixed (critical anti-bias diagnostic)
    if "cross_domain_mixed" in dims:
        d = dims["cross_domain_mixed"]
        lines.append("## Dimension 4 Domain Breakdown (`cross_domain_mixed`)")
        lines.append("")
        lines.append("| Domain | Clean T1 | Mixed-Abbrev T1 (T5 / LenViol) | Mixed+Typo T1 (T5 / LenViol) |")
        lines.append("|---|---:|---:|---:|")
        doms = sorted(d["clean"]["by_domain"].keys())
        for dom in doms:
            c = d["clean"]["by_domain"][dom]
            ma = d["mixed_abbrev"]["by_domain"][dom]
            mt = d["mixed_typo"]["by_domain"][dom]
            lines.append(
                f"| `{dom}` | {_pct(c['top1'])} | "
                f"{_pct(ma['top1'])} ({_pct(ma['top5'])} / {_pct(ma['len_violation_rate'])}) | "
                f"{_pct(mt['top1'])} ({_pct(mt['top5'])} / {_pct(mt['len_violation_rate'])}) |"
            )
        lines.append("")

    # Per-mode breakdown for orthogonal_rescue
    if "orthogonal_rescue" in dims:
        d = dims["orthogonal_rescue"]
        lines.append("## Dimension 6 Interactive Breakdown (`orthogonal_rescue`)")
        lines.append("")
        lines.append("| Mode | Space T1 | Page1 MRR | Exact Rescue | Useful Prefix Rescue | Tail-Clone | Completion | UFR | Key p50/p99 (ms) |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for m in ("full", "mixed_abbrev", "single_typo"):
            bm = d["by_mode"][m]
            lat = bm["key_latency_ms"]
            lat_s = f"{lat['p50']}/{lat['p99']}" if lat["p50"] is not None else "N/A"
            lines.append(
                f"| `{m}` | {_pct(bm['space_commit_rate'])} | {bm['page1_mrr']:.4f} | "
                f"{_pct(bm['page1_exact_rescue_rate'])} | {_pct(bm['useful_prefix_rescue_rate'])} | "
                f"{_pct(bm['tail_clone_ratio'])} | {_pct(bm['completion_rate'])} | {_pct(bm['ufr'])} | {lat_s} |"
            )
        lines.append("")

    if "orthogonal_rescue" in dims:
        lines.append("Rescue requires a correct commit after selecting the exact answer or an advancing prefix on page one. Rates use Top-1 misses. The score uses all trials, crediting first-place hits and counting unfilled alternative slots as zero.")
        lines.append("")
    if "context_entity_relay" in dims:
        lines.append("Activation requires a change of Top-1 in either spelling within the same app. Isolation requires both top-five lists to match the second app’s clean lists after nil reset. A new or promoted entity counts as a leak.")
        lines.append("")

    # Subscore summary
    lines.append("## Composite Score Breakdown")
    lines.append("")
    lines.append("| Dimension | Score | Max |")
    lines.append("|---|---:|---:|")
    for dk, dv in sc["breakdown"].items():
        lines.append(f"| `{dk}` | {dv['score']:.2f} | {dv['max']:.0f} |")
    lines.append(f"| **TOTAL** | **{sc['total']:.2f}** | **{sc['max_possible']:.0f}** |")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Orchestration & CLI
# ---------------------------------------------------------------------------

def run_gauntlet(
    adapter_cmd: List[str],
    name: str,
    gauntlet_dir: Path = DEFAULT_GAUNTLET_DIR,
    only: Optional[Sequence[str]] = None,
    limit: int = 0,
    workers: int = 4,
    fast_dev: bool = False,
) -> dict:
    selected = list(ALL_DIMENSIONS) if not only else [d for d in ALL_DIMENSIONS if d in set(only)]
    if not selected:
        raise ValueError(f"No valid dimensions selected; choose from {', '.join(ALL_DIMENSIONS)}")

    han_readings = runner.load_han_readings(BENCH_ROOT / "config/han_readings.tsv")
    t0 = time.monotonic()
    n_workers = max(1, workers)
    env = runner.worker_env(n_workers)
    if not han_readings:
        raise ValueError("Missing Han readings for false-correction checks")
    evaluators = {
        "bilingual_natural": ("polarity", eval_bilingual_natural),
        "context_entity_relay": ("category", eval_context_entity_relay),
        "camouflaged_typo": ("polarity", eval_camouflaged_typo),
        "cross_domain_mixed": ("domain", eval_cross_domain_mixed),
        "switchless_accent": ("accent_group", eval_switchless_accent),
        "orthogonal_rescue": ("domain", eval_orthogonal_rescue),
    }
    hashes = {}
    datasets = {}
    audit_path = gauntlet_dir / "manifest_audit.json"
    audit = json.loads(audit_path.read_text()) if audit_path.exists() or gauntlet_dir == DEFAULT_GAUNTLET_DIR else None
    for dim in selected:
        path = gauntlet_dir / f"{dim}.jsonl"
        raw = path.read_bytes()
        hashes[dim] = hashlib.sha256(raw).hexdigest()
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if not rows or any(r["dimension"] != dim for r in rows):
            raise ValueError(f"Empty or mislabeled dataset: {dim}")
        if audit is not None and (audit["sha256"][path.name] != hashes[dim]
                                  or audit["counts"][path.name] != len(rows)):
            raise ValueError(f"Dataset does not match audit manifest: {dim}")
        datasets[dim] = _stratified_limit(rows, limit, evaluators[dim][0])

    clients = []
    try:
        for _ in range(n_workers):
            clients.append(runner.EngineClient(adapter_cmd, env=env))
        adapter_info = clients[0].info
        if "context_entity_relay" in selected:
            if not all(clients[0].capabilities.get(k) for k in ("context", "app_bucket")):
                raise ValueError("Relay requires context and app_bucket support")
        dims_out = {}
        for dim, rows in datasets.items():
            evaluate = evaluators[dim][1]
            kwargs = {} if dim == "orthogonal_rescue" else {"fast_dev": fast_dev}
            if dim in ("camouflaged_typo", "switchless_accent"):
                kwargs["han_readings"] = han_readings
            dims_out[dim] = evaluate(clients, rows, **kwargs)
            if __name__ == "__main__":
                print(f"{name}: {dim} ({len(rows)}) done", file=sys.stderr, flush=True)
    finally:
        for c in clients:
            c.close()

    elapsed_s = round(time.monotonic() - t0, 2)
    complete = (set(selected) == set(ALL_DIMENSIONS)) and (limit <= 0) and (not fast_dev)
    return {
        "schema": "ime-bench-usability-gauntlet/1",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "name": name,
        "adapter_cmd": adapter_cmd,
        "adapter_capabilities": adapter_info.get("capabilities", {}),
        "gauntlet_dir": str(gauntlet_dir),
        "dataset_sha256": hashes,
        "dimensions_run": selected,
        "limit": limit,
        "workers": n_workers,
        "fast_dev": fast_dev,
        "complete": complete,
        "elapsed_s": elapsed_s,
        "score": compute_usability_score(dims_out),
        "dimensions": dims_out,
    }


def main(argv: Optional[Sequence[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--name", default="candidate", help="Label for this engine/asset configuration")
    ap.add_argument("--adapter-cmd", required=True, help="Shell command for ime-bench-proto/1 adapter")
    ap.add_argument("--gauntlet-dir", type=Path, default=DEFAULT_GAUNTLET_DIR)
    ap.add_argument("--only", default="", help=f"Comma-separated subset of: {','.join(ALL_DIMENSIONS)}")
    ap.add_argument("--limit", type=int, default=0, help="Optional per-dimension item cap (marks incomplete)")
    ap.add_argument("--workers", type=int, default=min(6, max(1, (os.cpu_count() or 4) // 2)))
    ap.add_argument("--fast-dev", action="store_true", help="Use adapter fast_batch on stateless dims (marks incomplete)")
    ap.add_argument("--compare-baseline", type=Path, default=None, help="Baseline gauntlet JSON report for side-by-side deltas")
    ap.add_argument("--out-json", type=Path, default=None, help="Write JSON scorecard to this path")
    ap.add_argument("--out-md", type=Path, default=None, help="Write Markdown scorecard to this path")
    args = ap.parse_args(argv)

    only = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
    if only:
        unknown = [x for x in only if x not in ALL_DIMENSIONS]
        if unknown:
            ap.error(f"Unknown dimensions: {', '.join(unknown)}")

    baseline = None
    if args.compare_baseline:
        baseline = json.loads(args.compare_baseline.read_text(encoding="utf-8"))

    report = run_gauntlet(
        adapter_cmd=shlex.split(args.adapter_cmd),
        name=args.name,
        gauntlet_dir=args.gauntlet_dir,
        only=only,
        limit=args.limit,
        workers=args.workers,
        fast_dev=args.fast_dev,
    )
    if baseline and (not baseline.get("complete") or not report["complete"]
                     or baseline.get("schema") != report["schema"]
                     or baseline.get("dataset_sha256") != report["dataset_sha256"]):
        ap.error("Comparison requires complete reports with matching schema and datasets")
    md = render_markdown(report, baseline=baseline)

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(md + "\n", encoding="utf-8")

    print(md)


if __name__ == "__main__":
    main()
