#!/usr/bin/env python3
"""Unit & integration tests for ime-bench (protocol, runner, typo_gen, decontaminate, rubric).

Uses standalone mock and reference adapters; requires no external IME installation.
"""

from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BENCH_ROOT))
sys.path.insert(0, str(BENCH_ROOT / "tools"))

import runner  # noqa: E402
from decontaminate import check_context_cleanliness, ngrams_from_text  # noqa: E402
from typo_gen import (  # noqa: E402
    KeyboardModel,
    apply_error_kind,
    apply_fuzzy_swap,
    make_mixed_abbrev,
    sample_multi_typo,
    sample_single_typo,
)


MOCK_ADAPTER_CODE = r"""
import json, sys

state = {
    "context": "",
    "fuzzy": [],
    "buf": "",
    "user": {},
    "commits": 0,
}

BASE = {
    "gongshi": ["公司", "公式", "共识"],
    "nihao": ["你好", "拟好"],
    "broken": ["你好"],
    "shenyan": ["沈砚"],
    "womendou": ["我们都"],
    "a": ["啊"],
    "w": ["我"],
}

def cands_for(buf):
    if not buf:
        return []
    out = []
    if buf in state["user"]:
        out.append(state["user"][buf])
    if buf == "gongshi":
        if "数学" in state["context"]:
            out = ["公式", "公司", "共识"]
        elif "达成" in state["context"]:
            out = ["共识", "公司", "公式"]
        else:
            out = ["公司", "公式", "共识"]
    elif buf in BASE:
        for c in BASE[buf]:
            if c not in out:
                out.append(c)
    else:
        out.append(buf)
    return [{"text": c} for c in out]

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    op = req.get("op")
    if op == "ping":
        resp = {
            "ok": True,
            "protocol": "ime-bench-proto/1",
            "name": "mock_ime",
            "open_ns": 1_500_000,
            "capabilities": {
                "context": True,
                "fuzzy": True,
                "forget": True,
                "app_bucket": True,
                "push_external": True,
            },
            "mem": {
                "phys_footprint": 10 * 1024 * 1024,
                "peak_phys_footprint": 12 * 1024 * 1024,
                "dirty": 8 * 1024 * 1024,
                "clean_mmap": 2 * 1024 * 1024,
                "resident": 12 * 1024 * 1024,
            },
        }
    elif op == "reset_session":
        state = {"context": "", "fuzzy": [], "buf": "", "user": {}, "commits": 0}
        resp = {"ok": True, "lat_ns": 5000}
    elif op == "set_context":
        txt = req.get("text")
        state["context"] = "" if txt is None else str(txt)
        resp = {"ok": True, "lat_ns": 250000}
    elif op == "set_fuzzy":
        state["fuzzy"] = list(req.get("rules", []))
        resp = {"ok": True, "lat_ns": 10000}
    elif op == "push_key":
        state["buf"] += req.get("ch", "")
        resp = {"ok": True, "absorbed": True, "lat_ns": 400000}
    elif op == "push_keys":
        txt = req.get("text", "")
        lats = []
        trace = []
        for ch in txt:
            state["buf"] += ch
            lats.append(350000)
            cs = cands_for(state["buf"])
            trace.append(cs[0]["text"] if cs else "")
        cs = cands_for(state["buf"])[: req.get("top_k", 10)]
        resp = {
            "ok": True,
            "absorbed_count": len(txt),
            "key_lats_ns": lats,
            "candidates": cs,
            "preedit": state["buf"],
            "is_composing": bool(state["buf"]),
        }
        if req.get("trace_top1"):
            resp["top1_trace"] = trace
    elif op == "clear":
        state["buf"] = ""
        resp = {"ok": True, "lat_ns": 1000}
    elif op == "backspace":
        h = bool(state["buf"])
        state["buf"] = state["buf"][:-1]
        resp = {"ok": True, "handled": h, "lat_ns": 2000}
    elif op == "candidates":
        cs = cands_for(state["buf"])[: req.get("max_k", 30)]
        resp = {"ok": True, "candidates": cs, "preedit": state["buf"], "is_composing": bool(state["buf"])}
    elif op in ("select", "commit"):
        cs = cands_for(state["buf"])
        idx = req.get("index", 0)
        chosen = cs[idx]["text"] if idx < len(cs) else (cs[0]["text"] if cs else "")
        if state["buf"] == "broken":
            chosen = "错误" + chosen  # display and commit disagree
        if state["buf"] and chosen:
            state["user"][state["buf"]] = chosen
        state["buf"] = ""
        state["commits"] += 1
        resp = {"ok": True, "committed": chosen, "is_composing": False, "lat_ns": 80000}
    elif op == "forget":
        changed = state["buf"] in state["user"]
        state["user"].pop(state["buf"], None)
        resp = {"ok": True, "changed": changed, "lat_ns": 5000}
    elif op == "mem_stats":
        resp = {
            "ok": True,
            "mem": {
                "phys_footprint": 10 * 1024 * 1024,
                "peak_phys_footprint": 12 * 1024 * 1024,
                "dirty": 8 * 1024 * 1024,
                "clean_mmap": 2 * 1024 * 1024,
                "resident": 12 * 1024 * 1024,
            },
        }
    elif op == "quit":
        print(json.dumps({"ok": True}), flush=True)
        break
    else:
        resp = {"ok": False, "error": "unknown"}
    print(json.dumps(resp, ensure_ascii=False), flush=True)
"""


class TestMetricsAndTools(unittest.TestCase):
    def test_levenshtein_and_churn(self) -> None:
        self.assertEqual(runner.levenshtein("公式", "公司"), 1)
        self.assertEqual(runner.levenshtein("公式", "共识"), 2)
        self.assertEqual(runner.levenshtein("你好世界", "你好世界"), 0)
        self.assertEqual(runner.levenshtein("", "abc"), 3)
        # Monotonic prefix growth -> 0 churn; sudden rewrite -> churn
        c0, t0 = runner.compute_prefix_churn(["我", "我们", "我们都", "我们都要"])
        self.assertEqual((c0, t0), (0, 2))
        c1, t1 = runner.compute_prefix_churn(["我", "我们", "蜗牛", "我们都"])
        self.assertEqual(c1, 2)
        self.assertEqual(t1, 2)
        # Black-box false typo over-correction check vs homophone/segmentation errors
        hr = runner.load_han_readings(BENCH_ROOT / "config/han_readings.tsv")
        self.assertFalse(runner.is_false_typo_correction("支架", "智驾", "zhijia", hr))
        self.assertFalse(runner.is_false_typo_correction("管的房价", "固安的房价", "guandefangjia", hr))
        self.assertFalse(runner.is_false_typo_correction("大刀阔斧", "大刀阔斧的重构", "dadaokuofudechonggou", hr))
        self.assertTrue(runner.is_false_typo_correction("断货", "囤货", "dunhuo", hr))
        self.assertTrue(runner.is_false_typo_correction("大刀阔斧的中国", "大刀阔斧的重构", "dadaokuofudechonggou", hr))

    def test_independent_typo_generator_all_classes(self) -> None:
        kb = KeyboardModel.load(BENCH_ROOT / "config/keyboard_qwerty.json")
        fuzzy_cfg = json.loads((BENCH_ROOT / "config/fuzzy_profiles.json").read_text(encoding="utf-8"))
        rng = random.Random(42)
        syls = ["wo", "men", "dou", "xiang", "qu", "bei", "jing", "lv", "you"]
        orig = "".join(syls)
        for kind in kb.single_error_weights.keys():
            res = apply_error_kind(syls, kind, kb, rng)
            self.assertIsNotNone(res, f"failed to generate error kind={kind}")
            assert res is not None
            self.assertNotEqual(res[0], orig)
        s1 = sample_single_typo(syls, kb, rng)
        self.assertIsNotNone(s1)
        s2 = sample_multi_typo(syls, kb, rng, n_errors=2)
        self.assertIsNotNone(s2)
        assert s2 is not None
        self.assertEqual(len(s2[1]), 2)
        fsyls, _ = apply_fuzzy_swap(["zhong", "guo", "ren", "min"], fuzzy_cfg, "southern_cn", rng, swap_prob=1.0)
        self.assertNotEqual(fsyls, ["zhong", "guo", "ren", "min"])
        abbr = make_mixed_abbrev(syls, rng, abbrev_ratio=0.5)
        self.assertLess(len("".join(abbr)), len(orig))

    def test_decontamination_helpers(self) -> None:
        s = "这里记录每周值得分享的科技内容"
        grams8 = ngrams_from_text(s, 8)
        self.assertEqual(len(grams8), len(s) - 8 + 1)
        tot, bad = check_context_cleanliness(
            "sem_ctx.long_cloze",
            [
                {"context": "一段干净自然的中文上下文文本。"},
                {"context": "查看图片 ![](https://example.com/a.png)"},
            ],
        )
        self.assertEqual((tot, bad), (2, 1))

    def test_mock_adapter_protocol_and_nil_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mock_path = Path(td) / "mock_adapter.py"
            mock_path.write_text(MOCK_ADAPTER_CODE, encoding="utf-8")
            with runner.EngineClient([sys.executable, str(mock_path)]) as client:
                self.assertEqual(client.info["name"], "mock_ime")
                with self.assertRaises(RuntimeError):
                    client.call({"op": "unsupported"})
                client.set_context("高等数学公式推导")
                r1 = client.push_keys("gongshi", top_k=3, trace_top1=True)
                self.assertEqual(r1["candidates"][0]["text"], "公式")
                self.assertEqual(len(r1["key_lats_ns"]), 7)
                # nil context must reset cleanly in compliant mock
                client.clear()
                client.set_context(None, app_bucket="chat")
                r2 = client.push_keys("gongshi", top_k=3)
                self.assertEqual(r2["candidates"][0]["text"], "公司")
                # Interactive select + forget
                client.clear()
                sel = runner.select_target_interactively(client, "你好", "nihao")
                self.assertTrue(sel["ok"])
                self.assertEqual(sel["page_rank"], 1)
                client.push_keys("nihao", top_k=3)
                fg = client.forget(0)
                self.assertTrue(fg["changed"])
                self.assertEqual(runner.select_target_interactively(client, "公式", "gongshi")["page_rank"], 2)
                off_page = runner.select_target_interactively(client, "共识", "gongshi", page_size=2)
                self.assertTrue(off_page["ok"])
                self.assertIsNone(off_page["page_rank"])
                bad_commit = runner.select_target_interactively(client, "你好", "broken")
                self.assertFalse(bad_commit["ok"])
                self.assertIsNone(bad_commit["page_rank"])

            # Parallel eval_stateless_batch parity (2 workers == 1 worker, exact order)
            queries = [
                ("gongshi", "高等数学", 3, []),
                ("gongshi", "双方达成", 3, []),
                ("gongshi", "", 3, []),
                ("nihao", "", 3, []),
                ("womendou", "", 3, []),
                ("gongshi", "高等数学", 3, []),
            ]
            with runner.EngineClient([sys.executable, str(mock_path)]) as c1:
                r_single = runner.eval_stateless_batch([c1], queries, has_ctx=True, has_fuzzy=True)
            c_a = runner.EngineClient([sys.executable, str(mock_path)])
            c_b = runner.EngineClient([sys.executable, str(mock_path)])
            try:
                r_par = runner.eval_stateless_batch([c_a, c_b], queries, has_ctx=True, has_fuzzy=True)
                # Subsequent call on reused clients must still refresh context even when ctx == "".
                r_par2 = runner.eval_stateless_batch([c_a, c_b], [("gongshi", "", 3, [])], has_ctx=True, has_fuzzy=True)
            finally:
                c_a.close()
                c_b.close()
            self.assertEqual(r_single, r_par)
            self.assertEqual([x[0] for x in r_par], ["公式", "共识", "公司", "你好", "我们都", "公式"])
            self.assertEqual(r_par2[0][0], "公司")
            # worker_env sets IME_BENCH_KERNEL_THREADS=1 only when n_workers > 1 and not overridden
            old_env = os.environ.pop("IME_BENCH_KERNEL_THREADS", None)
            try:
                self.assertIsNone(runner.worker_env(1))
                self.assertEqual(runner.worker_env(4)["IME_BENCH_KERNEL_THREADS"], "1")
                os.environ["IME_BENCH_KERNEL_THREADS"] = "2"
                self.assertIsNone(runner.worker_env(4))
            finally:
                os.environ.pop("IME_BENCH_KERNEL_THREADS", None)
                if old_env is not None:
                    os.environ["IME_BENCH_KERNEL_THREADS"] = old_env

    def test_both_intents_must_be_in_one_neutral_list(self) -> None:
        def side(context, gold):
            return {"context": context, "gold": gold}

        pairs = [
            {"input": "gongshi", "category": "test", "a": side("高等数学", "公式"), "b": side("双方达成", "共识")},
            {"input": "gongshi", "category": "test", "a": side("", "公司"), "b": side("", "公示")},
            {"input": "nihao", "category": "test", "a": side("", "你好"), "b": side("", "你好")},
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mock = root / "adapter.py"
            mock.write_text(MOCK_ADAPTER_CODE)
            (root / "pairs.jsonl").write_text("\n".join(map(json.dumps, pairs)))
            (root / "cloze.jsonl").write_text("")
            cfg = {"datasets": {"minimal_pairs": "pairs.jsonl", "long_cloze": "cloze.jsonl"}}
            with runner.EngineClient([sys.executable, str(mock)]) as client:
                metrics = runner.run_sem_ctx([client], root, cfg)
                self.assertIsNone(metrics["long_cloze"]["delta_0_to_256"])
                (root / "cloze.jsonl").write_text(json.dumps({
                    "input": "nihao", "gold": "你好", "context": "前文", "domain": "test",
                }))
                subset = runner.run_sem_ctx([client], root, {**cfg, "context_lengths": [0, 256]})
                self.assertEqual(subset["long_cloze"]["delta_0_to_256"], 0.0)
                self.assertIsNone(subset["long_cloze"]["delta_0_to_64"])
                client.capabilities["context"] = False
                unsupported = runner.run_sem_ctx([client], root, cfg)
                self.assertIsNone(unsupported["minimal_pairs"]["mp_both"])
                self.assertEqual(unsupported["minimal_pairs"]["no_context"], metrics["minimal_pairs"]["no_context"])
                self.assertEqual(unsupported["long_cloze"]["ctx_0"]["top1"], 1.0)
                self.assertIsNone(unsupported["long_cloze"]["ctx_256"]["top1"])
                self.assertIsNone(unsupported["long_cloze"]["delta_0_to_256"])
        self.assertEqual(metrics["minimal_pairs"]["no_context"], {"pairs": 2, "both_top3": 1, "both_top5": 1})

    def test_abbrev_scores_against_full_control(self) -> None:
        rows = [
            {"id": "a", "gold": "公司", "context": "", "inputs": {"full": "gongshi", "one_syllable": "w", "one_word": "nihao"}},
            {"id": "b", "gold": "你好", "context": "", "inputs": {"full": "gongshi", "one_syllable": "nihao"}},
        ]
        with tempfile.TemporaryDirectory() as td:
            mock_path = Path(td) / "mock_adapter.py"
            mock_path.write_text(MOCK_ADAPTER_CODE, encoding="utf-8")
            with runner.EngineClient([sys.executable, str(mock_path)]) as client:
                metrics, failures = runner.eval_abbrev([client], rows, has_ctx=True, has_fuzzy=False)
        cells = metrics["cells"]
        self.assertEqual(list(cells), ["full", "one_syllable", "one_word"])
        self.assertEqual(cells["full"]["top1"], 0.5)
        # "w" -> 我: one character for a two-character gold
        self.assertEqual(cells["one_syllable"]["page_rank_hits"], [1, 0, 0, 0, 0])
        self.assertEqual(cells["one_syllable"]["length_violation_rate"], 0.5)
        self.assertEqual(cells["one_syllable"]["full_top1"], 0.5)
        # clause "a" only: wrong but well-formed, and its own full-pinyin control is right
        self.assertEqual(cells["one_word"]["top5"], 0.0)
        self.assertEqual(cells["one_word"]["length_violation_rate"], 0.0)
        self.assertEqual(cells["one_word"]["full_top1"], 1.0)
        self.assertEqual(metrics["mixed_top1"], 0.25)
        self.assertEqual(metrics["mixed_length_violation_rate"], 0.25)
        self.assertEqual(len(failures), 3)

    def test_rubric_grader_declarative(self) -> None:
        rubric = json.loads((BENCH_ROOT / "config/gating_rubric.json").read_text(encoding="utf-8"))
        # Verify weights sum cleanly to 1.0 (0.40 external + 0.60 internal)
        pillars = rubric["scoring"]["pillars"]
        self.assertAlmostEqual(sum(p["weight"] for p in pillars), 1.0, places=6)
        self.assertAlmostEqual(sum(p["weight"] for p in pillars if p["group"] == "external"), 0.4)
        for p in pillars:
            self.assertAlmostEqual(sum(m["weight"] for m in p["metrics"]), p["weight"], places=6)

        sample = {
            "public_ext": {
                "meta_sentences": {"top1": 0.90},
                "meta_ctx_clause": {"top1": 0.85},
                "meta_ctx_word": {"top1": 0.92},
                "rime_weekly": {"top1": 0.88},
                "rime_zhihu": {"top1": 0.84},
                "overall_top1": 0.865,
            },
            "sem_ctx": {"minimal_pairs": {"mp_both": 0.80}, "long_cloze": {"ctx_256": {"top1": 0.88}, "delta_0_to_256": 0.16}},
            "lex_open": {
                "entities": {
                    "modern_2024_2026": {"top1": 0.88, "top5": 0.96, "sent_top1": 0.70},
                    "idiom": {"top1": 1.0, "sent_top1": 0.80},
                    "rare_gb18030": {"reach30": 0.80},
                    "stratified_23_initials": {"top1": 0.97},
                },
                "pure_zh_guard": {"feir": 0.0},
            },
            "robust_in": {
                "single_typo": {"one_minus_cer": 0.96, "top1": 0.75, "top5": 0.86},
                "multi_typo": {"one_minus_cer": 0.93},
                "clean_guard": {"false_correction_rate": 0.0},
                "orthogonal": {
                    "fuzzy_on_clean_regression": 0.01,
                    "fuzzy_on_clean_delta": 0.01,
                    "cells": {
                        "full|southern_cn|clean": {"top1": 0.78},
                        "mixed_abbrev|none|typo": {"top1": 0.30},
                    },
                },
                "abbrev": {"mixed_top1": 0.72, "mixed_length_violation_rate": 0.06},
            },
            "person_safe": {
                "schema": runner.PERSON_RESULT_SCHEMA,
                "one_shot": {
                    "plus1": {"recall1": 0.80, "miss_to_top1": 0.72},
                    "plus10": {"recall1": 0.85, "miss_to_top1": 0.76},
                },
                "forget": {"precision": 1.0, "collateral_loss": 0.0},
                "cross_app_nil": {"isolation_rate": 1.0},
                "cross_app_learning": {"pass_rate": 1.0},
                "anti_pollution": {"clean_drift_abs": 0.0, "accidental_pollution_rate": 0.0},
            },
            "ux_sys": {
                "interactive": {"ufr": 0.0, "top1_churn": 0.11, **runner.page_metrics([90, 4, 2, 1, 1], 100)},
                "interactive_mixed_abbrev": {"ufr": 0.0, **runner.page_metrics([72, 6, 3, 2, 2], 100)},
                "latency_ms": {
                    "key_steady_clean": {"n": 100, "p95": 8.0, "p99": 15.0, "max": 28.0},
                    "key_worst_tail": {"n": 20, "max": 25.0},
                    "key_true_tail": {"n": 200, "p99": 14.0, "max": 30.0},
                    "focus_set_context_256": {"n": 10, "p95": 28.0},
                    "commit_and_learn": {"n": 10, "p95": 2.5},
                    "commit_and_learn_mixed_abbrev": {"n": 10, "p95": 4.5},
                    "key_mixed_abbrev": {"n": 100, "p99": 16.0},
                    "cold_open_first_key": {"runs": 5, "total_p95": 20.0},
                },
                "memory_mb": {
                    "phys_footprint_steady": 20.0,
                    "phys_footprint_post_workload": 24.0,
                    "phys_footprint_peak": 36.0,
                    "leak_commits": 500,
                    "leak_delta": 0.0,
                },
            },
        }
        caps = {"context": True, "app_bucket": True, "fuzzy": True, "forget": False}
        grades = runner.grade_rubric(sample, rubric, capabilities=caps)
        by_m = {g["metric"]: g["status"] for g in grades}
        self.assertEqual(by_m["public_ext.overall_top1"], "PASS")
        self.assertEqual(by_m["lex_open.pure_zh_guard.feir"], "PASS")
        self.assertEqual(by_m["lex_open.entities.rare_gb18030.reach30"], "PASS")
        self.assertEqual(by_m["robust_in.orthogonal.cells.full|southern_cn|clean.top1"], "PASS")
        self.assertEqual(by_m["person_safe.one_shot.plus1.miss_to_top1"], "PASS")
        self.assertEqual(by_m["person_safe.forget.precision"], "N/A")
        self.assertEqual(by_m["ux_sys.interactive.ufr"], "PASS")
        self.assertEqual(by_m["ux_sys.latency_ms.key_steady_clean.max"], "PASS")
        self.assertEqual(by_m["ux_sys.latency_ms.focus_set_context_256.p95"], "PASS")
        self.assertEqual(by_m["ux_sys.memory_mb.phys_footprint_steady"], "PASS")
        self.assertEqual(by_m["ux_sys.memory_mb.phys_footprint_peak"], "PASS")

        ws = runner.compute_weighted_score(sample, rubric)
        self.assertIsNotNone(ws)
        assert ws is not None
        self.assertTrue(ws["complete"])
        self.assertFalse(ws["incomplete"])
        self.assertIsNone(ws["warning"])
        self.assertAlmostEqual(ws["total_score"], 0.4 * ws["external_score"] + 0.6 * ws["internal_score"], delta=0.01)
        self.assertLessEqual(ws["total_score"], 100.0)
        # Moving the same ranks between styles must not change the score.
        ux = sample["ux_sys"]
        swapped = {
            **ux,
            "interactive": {**ux["interactive"], **ux["interactive_mixed_abbrev"]},
            "interactive_mixed_abbrev": ux["interactive"],
        }
        self.assertEqual(runner.compute_weighted_score({**sample, "ux_sys": swapped}, rubric)["total_score"],
                         ws["total_score"])

        self.assertFalse(runner.compute_weighted_score(sample, rubric, limit=5)["complete"])
        self.assertTrue(all(g["status"] == "PASS" for g in grades if g["tier"] == "hard"))
        # Ranking gates affect the score independently. Mixed UFR is a separate safety gate.
        guarded = {g["metric"] for g in rubric["gates"] if g.get("no_regression")}
        guarded.remove("ux_sys.interactive_mixed_abbrev.ufr")
        self.assertEqual(guarded, {
            *(f"ux_sys.{style}.{metric}" for style in ("interactive", "interactive_mixed_abbrev")
              for metric in ("space_commit_rate", "top3_rate", "page1_reachability", "page1_mrr")),
            "robust_in.single_typo.top5",
            "robust_in.orthogonal.cells.mixed_abbrev|none|typo.top1",
        })
        for key in guarded:
            path, field = key.rsplit(".", 1)
            obj = runner.dotted_get(sample, path)
            good = obj[field]
            for bad, complete in [(0.0, True), (None, False), (False, False), (float("nan"), False)]:
                with self.subTest(metric=key, value=bad):
                    obj[field] = bad
                    degraded = runner.compute_weighted_score(sample, rubric)
                    self.assertLess(degraded["total_score"], ws["total_score"])
                    self.assertEqual(degraded["complete"], complete)
                    gate = next(g for g in runner.grade_rubric(sample, rubric) if g["metric"] == key)
                    self.assertEqual((gate["tier"], gate["status"]), ("hard", "FAIL"))
            obj[field] = good

    def test_reference_adapter_full_protocol_smoke(self) -> None:
        adapter = BENCH_ROOT / "adapters/reference_adapter.py"
        with runner.EngineClient([sys.executable, str(adapter)]) as client:
            self.assertEqual(client.info["protocol"], "ime-bench-proto/1")
            self.assertEqual(client.info["name"], "reference_python")
            self.assertTrue(client.capabilities["context"])
            self.assertTrue(client.capabilities["forget"])
            self.assertTrue(client.capabilities["app_bucket"])
            client.reset_session()
            client.set_context("高等数学公式推导", app_bucket="prose")
            r1 = client.push_keys("gongshi", top_k=4, trace_top1=True)
            self.assertEqual(r1["candidates"][0]["text"], "公式")
            self.assertEqual(len(r1["key_lats_ns"]), 7)
            self.assertEqual(len(r1["top1_trace"]), 7)
            client.clear()
            client.set_context(None, app_bucket="code")
            r2 = client.push_keys("gongshi", top_k=4)
            self.assertEqual(r2["candidates"][0]["text"], "公司")
            # App-scoped learn + forget
            sel = client.select(3)
            self.assertEqual(sel["committed"], "工时")
            self.assertEqual(client.push_keys("gongshi", top_k=4)["candidates"][0]["text"], "工时")
            self.assertTrue(client.forget(0)["changed"])
            self.assertEqual(client.candidates(4)["candidates"][0]["text"], "公司")
            client.clear()
            client.push_keys("nihao")
            self.assertEqual(client.commit_raw()["committed"], "nihao")
            mem = client.mem_stats()
            self.assertGreater(mem.get("phys_footprint", 0), 0)

    def test_prefix_lock_and_commit_latency_are_disjoint(self) -> None:
        class Client:
            capabilities = {}

            def clear(self):
                pass

            def push_keys(self, raw, **kwargs):
                return {"candidates": [{"text": "你"}], "is_composing": True}

            def candidates(self, max_k):
                return {"candidates": [{"text": "好"}], "is_composing": True}

            selections = iter([
                {"is_composing": True, "committed": None, "lat_ns": 53_000_000},
                {"is_composing": False, "committed": "你好", "lat_ns": 210_000},
            ])

            def select(self, index):
                return next(self.selections)

        result = runner.select_target_interactively(Client(), "你好", "nh")
        self.assertTrue(result["ok"])
        self.assertIsNone(result["page_rank"])
        self.assertEqual(result["prefix_lock_lats_ns"], [53_000_000])
        self.assertEqual(result["final_commit_lats_ns"], [210_000])

    def test_learning_and_mixed_latency_gates_fail_independently(self) -> None:
        rubric = json.loads((BENCH_ROOT / "config/gating_rubric.json").read_text())
        before = {"ux_sys": {"interactive_mixed_abbrev": {"ufr": 0.1}}}
        results = {
            "person_safe": {"schema": runner.PERSON_RESULT_SCHEMA, "cross_app_learning": {"pass_rate": 0.8}},
            "ux_sys": {
                "interactive_mixed_abbrev": {"ufr": 0.2},
                "latency_ms": {"commit_and_learn_mixed_abbrev": {"n": 3, "p95": 5.01},
                               "key_mixed_abbrev": {"n": 50, "p99": 19.0}},
            },
        }
        rows = {g["metric"]: g for g in runner.grade_rubric(results, rubric, baseline=before)}
        self.assertEqual(rows["person_safe.cross_app_learning.pass_rate"]["status"], "FAIL")
        self.assertEqual(rows["ux_sys.interactive_mixed_abbrev.ufr"]["reason"], "above_baseline")
        for key in ("commit_and_learn_mixed_abbrev.p95", "key_mixed_abbrev.p99"):
            self.assertEqual(rows["ux_sys.latency_ms." + key]["status"], "FAIL")

    def test_missing_resource_measurements(self) -> None:
        rubric = json.loads((BENCH_ROOT / "config/gating_rubric.json").read_text())
        latency = {
            "key_steady_clean": runner.latency_summary_ms([]),
            "key_true_tail": {"n": 0, "p99": 1.0},
            "cold_open_first_key": {"runs": 0, "total_p95": 0.0},
        }
        memory = {"phys_footprint_steady": 0.0, "phys_footprint_peak": 0.0, "leak_delta": 0.0, "leak_commits": 500}
        results = {"ux_sys": {"latency_ms": latency, "memory_mb": memory}}
        missing = runner.compute_weighted_score(results, rubric)
        self.assertEqual(missing["available_weight"], 0)
        self.assertEqual(runner.compare_scores(results, results, rubric)["possible"], 0)
        gates = {g["metric"]: g for g in runner.grade_rubric(results, rubric)}
        for key in ("latency_ms.key_steady_clean.p99", "latency_ms.key_true_tail.p99",
                    "latency_ms.cold_open_first_key.total_p95", "memory_mb.phys_footprint_steady",
                    "memory_mb.phys_footprint_peak", "memory_mb.leak_delta"):
            self.assertEqual(gates["ux_sys." + key]["reason"], "missing_metric")
        memory["phys_footprint_steady"] = 20.0
        for delta in (0.0, -1.5):
            memory["leak_delta"] = delta
            self.assertEqual(runner.metric_value(results, "ux_sys.memory_mb.leak_delta"), delta)

    def test_first_page_distribution_and_recovery(self) -> None:
        perfect = runner.page_metrics([10, 0, 0, 0, 0], 10)
        self.assertEqual(perfect["page1_mrr"], 1.0)
        self.assertIsNone(perfect["rescue_rate"])
        self.assertIsNone(runner.page_metrics([0] * 5, 0)["space_commit_rate"])
        self.assertEqual(runner.page_metrics([0] * 5, 10)["page1_mrr"], 0)
        original = runner.page_metrics([90, 7, 0, 0, 0], 100)
        later = runner.page_metrics([90, 0, 0, 0, 7], 100)
        self.assertEqual(later["space_commit_rate"], 0.90)
        self.assertEqual(later["page1_reachability"], 0.97)
        self.assertEqual(later["rescue_rate"], 0.70)
        self.assertEqual(later["page1_mrr"], 0.914)
        self.assertEqual(original["page1_mrr"], 0.935)
        self.assertEqual(original["top3_rate"], 0.97)
        self.assertEqual(later["top3_rate"], 0.90)
        lost = runner.page_metrics([90, 0, 0, 0, 0], 100)
        self.assertEqual(lost["page1_mrr"], 0.90)
        self.assertEqual(lost["rescue_rate"], 0.0)
        rubric = json.loads((BENCH_ROOT / "config/gating_rubric.json").read_text())
        before = {"ux_sys": {"interactive": original}}
        after = {"ux_sys": {"interactive": later}}
        comparison = runner.compare_scores(after, before, rubric)
        self.assertGreater(comparison["baseline"], comparison["current"])
        grades = runner.grade_rubric(after, rubric, baseline=before)
        mrr = next(g for g in grades if g["metric"] == "ux_sys.interactive.page1_mrr")
        self.assertEqual((mrr["status"], mrr["reason"]), ("FAIL", "below_baseline"))
        mixed = {"ux_sys": {"interactive_mixed_abbrev": later, "interactive": perfect}}
        baseline = {"ux_sys": {"interactive_mixed_abbrev": original, "interactive": original}}
        scores = runner.compare_scores(mixed, baseline, rubric)
        self.assertGreater(scores["current"], scores["baseline"])
        grades = runner.grade_rubric(mixed, rubric, baseline=baseline)
        dropped = {g["metric"] for g in grades if g.get("reason") == "below_baseline"}
        self.assertEqual(dropped, {"ux_sys.interactive_mixed_abbrev.top3_rate",
                                   "ux_sys.interactive_mixed_abbrev.page1_mrr"})
        del original["page1_mrr"], original["top3_rate"]
        comparison = runner.compare_scores(after, before, rubric)
        self.assertEqual(comparison["possible"], 3.0)
        self.assertEqual(comparison["current"], comparison["baseline"])
        self.assertIn("ux_sys.interactive.page1_mrr", comparison["excluded"])

    def test_v23_missing_metric_fail_and_no_silent_renormalization(self) -> None:
        rubric = json.loads((BENCH_ROOT / "config/gating_rubric.json").read_text(encoding="utf-8"))
        # Claiming context=True and fuzzy=True while omitting their gated metrics MUST return FAIL (not N/A).
        partial = {
            "person_safe": {
                "schema": runner.PERSON_RESULT_SCHEMA,
                "one_shot": {"plus1": {"recall1": 0.90, "miss_to_top1": 0.80}, "plus10": {"recall1": 0.90}},
                "cross_app_nil": {"isolation_rate": None},
                "anti_pollution": {"clean_drift_abs": 0.0, "accidental_pollution_rate": 0.0},
            },
            "robust_in": {
                "single_typo": {"one_minus_cer": 0.95, "top1": 0.70},
                "multi_typo": {"one_minus_cer": 0.90},
                "clean_guard": {"false_correction_rate": 0.0},
                "orthogonal": {
                    "fuzzy_on_clean_regression": 0.0,
                    "cells": {"full|southern_cn|clean": {"top1": 0.40}},
                },
                "abbrev": {"mixed_top1": 0.72, "mixed_length_violation_rate": 0.05},
            },
            "ux_sys": {
                "interactive": {"ufr": 0.0},
                "latency_ms": {"key_steady_clean": {"p99": 5.0, "max": 12.0}},
                "memory_mb": {"phys_footprint_steady": 18.0, "phys_footprint_peak": 30.0, "leak_delta": 1.0},
            },
        }
        grades_claimed = runner.grade_rubric(
            partial,
            rubric,
            capabilities={"context": True, "fuzzy": True, "forget": True},
            selected_suites={"person_safe", "robust_in", "ux_sys"},
        )
        by_m = {g["metric"]: g for g in grades_claimed}
        # Claimed capabilities with missing metrics -> FAIL
        self.assertEqual(by_m["person_safe.cross_app_nil.isolation_rate"]["status"], "FAIL")
        self.assertEqual(
            by_m["person_safe.cross_app_nil.isolation_rate"]["reason"],
            "missing_metric_for_claimed_capability",
        )
        self.assertEqual(by_m["ux_sys.latency_ms.focus_set_context_256.p95"]["status"], "FAIL")
        self.assertEqual(by_m["person_safe.forget.precision"]["status"], "FAIL")
        # No-op fuzzy engine fails southern-accent recovery gate (< 0.75)
        self.assertEqual(by_m["robust_in.orthogonal.cells.full|southern_cn|clean.top1"]["status"], "FAIL")
        # Unselected suite stays N/A (suite_not_run)
        self.assertEqual(by_m["public_ext.overall_top1"]["status"], "N/A")
        self.assertEqual(by_m["sem_ctx.long_cloze.delta_0_to_256"]["status"], "N/A")

        # Same results with context=False & forget=False -> those capability gates are N/A
        grades_no_ctx = runner.grade_rubric(
            partial,
            rubric,
            capabilities={"context": False, "fuzzy": True, "forget": False},
            selected_suites={"person_safe", "robust_in", "ux_sys"},
        )
        by_m2 = {g["metric"]: g["status"] for g in grades_no_ctx}
        self.assertEqual(by_m2["person_safe.cross_app_nil.isolation_rate"], "N/A")
        self.assertEqual(by_m2["ux_sys.latency_ms.focus_set_context_256.p95"], "N/A")
        self.assertEqual(by_m2["person_safe.forget.precision"], "N/A")

        # Weighted score MUST flag incomplete and NOT silently inflate partial score to ~90/100
        ws = runner.compute_weighted_score(partial, rubric)
        assert ws is not None
        self.assertFalse(ws["complete"])
        self.assertTrue(ws["incomplete"])
        self.assertIsNotNone(ws["warning"])
        self.assertIn("person_safe.cross_app_nil.isolation_rate", ws["missing_metrics"])
        self.assertLess(ws["total_score"], 50.0)
        self.assertGreater(ws["normalized_partial_score"], ws["total_score"])

        # Markdown renders prominent INCOMPLETE warning
        md = runner.render_markdown({
            "meta": {"engine_name": "partial_test", "suite_version": "blind-core-v2.3", "capabilities": {}},
            "weighted_score": ws,
            "results": partial,
            "rubric_grades": grades_claimed,
        })
        self.assertIn("INCOMPLETE", md)
        self.assertIn("WARNING", md)

    def test_person_safe_matched_probes_and_exposure(self) -> None:
        # The same keys have a different initial rank in each context.
        class Client:
            capabilities = {"context": True, "forget": True, "app_bucket": True}

            def reset_session(self):
                self.learned = {}
                self.filled = 0
                self.set_context("")

            def clear(self):
                self.choices = []

            def set_context(self, text, app_bucket=None):
                self.context = text
                self.bucket = app_bucket

            def push_keys(self, raw, top_k, **kwargs):
                self.raw = raw
                choices = {
                    "known": ["甲"], "promote": ["旧", "乙"], "unchanged": ["旧", "丙"],
                    "missing": ["旧"], "fail": ["旧"], "wrong": ["正", "误"],
                    "filler": ["填"], "broken": ["断"], "anchor": ["锚"],
                    "bucket": [self.bucket or "general"],
                }[raw]
                if self.context == "teach" and raw == "missing":
                    choices = ["丁"]
                if self.context == "late":
                    if raw == "promote":
                        choices = ["乙"]
                    if raw == "unchanged":
                        choices = ["旧"]
                    if raw == "missing":
                        choices = list("一二三四五丁")
                if self.context == "bias":
                    choices = ["偏"]
                if raw in self.learned and (self.context != "late" or self.filled == 9):
                    choices = [self.learned[raw]]
                self.choices = choices[:top_k]
                return {"candidates": [{"text": t} for t in self.choices], "is_composing": True}

            def select(self, index):
                text = self.choices[index]
                if self.raw in {"promote", "missing", "wrong"}:
                    self.learned[self.raw] = text
                return {"committed": text, "is_composing": False, "lat_ns": 1}

            def commit(self, index):
                if self.raw == "broken":
                    return {"committed": None, "is_composing": True}
                if self.raw == "filler" and self.context == "":
                    self.filled += 1
                return self.select(index)

            def forget(self, index):
                return {"changed": self.learned.pop(self.raw, None) is not None}

        def scenario(raw, target):
            return {
                "oov_target": target,
                "teach_turn": {"gold": target, "input": raw, "context": "teach"},
                "probe_plus1": {"input": raw, "context": "early"},
                "probe_plus10": {"input": raw, "context": "late"},
            }

        scripts = {
            "one_shot": [scenario(raw, target) for raw, target in (
                ("known", "甲"), ("promote", "乙"), ("unchanged", "丙"), ("missing", "丁"), ("fail", "戊"),
            )],
            "fillers": [{"input": "filler"}],
            "atomic_forget": [
                {"id": raw, "oov_target": target, "oov_input": raw, "teach_gold": target,
                 "teach_input": raw, "action": action}
                for raw, target, action in (
                    ("promote", "乙", "forget"), ("wrong", "误", "retain"),
                    ("known", "甲", "forget"), ("fail", "戊", "forget"),
                )
            ],
            "cross_app_nil": [
                {"input": "bucket", "app_a_context": "bias", "app_a_bucket": bucket, "app_a_biased_gold": "偏"}
                for bucket in ("code", "chat")
            ],
            "anti_pollution": {
                "clean_anchors": [{"input": "anchor", "gold": "锚", "context": ""}],
                "accidental_commits": [
                    {"input": "wrong", "wrong_gold": "误", "neutral_context": ""},
                    {"input": "fail", "wrong_gold": "戊", "neutral_context": ""},
                    {"input": "known", "wrong_gold": "甲", "neutral_context": ""},
                ],
                "sustained_commits": [{"input": "filler", "context": ""}, {"input": "broken", "context": ""}],
            },
        }

        def run(**caps):
            client = Client()
            client.capabilities = {**client.capabilities, **caps}
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                (root / "ps.json").write_text(json.dumps(scripts), encoding="utf-8")
                return runner.run_person_safe(client, root, {"datasets": {"scripts": "ps.json"}})

        res = run()
        one = res["one_shot"]
        self.assertEqual(one["teach_assembly_rate"], 0.8)
        early, late = one["plus1"], one["plus10"]
        self.assertEqual((early["paired_n"], late["paired_n"]), (4, 4))
        self.assertEqual((early["pre_top1_n"], early["pre_top1_miss_n"]), (1, 3))
        self.assertEqual((late["pre_top1_n"], late["pre_top1_miss_n"]), (2, 2))
        self.assertEqual((early["pre_absent5_n"], early["pre_absent80_n"]), (1, 1))
        self.assertEqual((late["pre_absent5_n"], late["pre_absent80_n"]), (2, 1))
        self.assertEqual((early["recall1"], late["recall1"]), (0.75, 0.75))
        self.assertEqual((early["miss_to_top1"], late["miss_to_top1"]), (0.6667, 0.5))
        self.assertEqual((early["absent5_to_top5"], late["absent5_to_top5"]), (1.0, 0.5))
        self.assertEqual((early["absent80_to_top1"], late["absent80_to_top1"]), (1.0, 0.0))
        self.assertEqual(res["cross_app_nil"]["isolation_rate"], 1.0)
        self.assertEqual(res["cross_app_nil"]["isolated_after_nil"], 2)
        fg = res["forget"]
        self.assertEqual((fg["forget_invocations"], fg["precision"], fg["collateral_loss"]), (1, 1.0, 0.0))
        ap = res["anti_pollution"]
        self.assertEqual((ap["accidental_eligible"], ap["accidental_injected"], ap["accidental_hijacked"]), (2, 1, 1))
        self.assertEqual(ap["accidental_pollution_rate"], 1.0)
        self.assertEqual(ap["accidental_injection_rate"], 0.5)
        self.assertEqual((ap["sustained_commits"], ap["clean_drift"]), (1, 0.0))

        rubric = json.loads((BENCH_ROOT / "config/gating_rubric.json").read_text())
        results = {"person_safe": res}
        old = {"person_safe": {
            "one_shot": {"recall1_plus1": 1.0, "recall1_plus10": 1.0},
            "cross_app_nil": {"isolation_rate": 1.0}, "anti_pollution": {"accidental_pollution_rate": 0.0},
        }}
        unmatched = runner.compare_scores(results, old, rubric)
        self.assertEqual(unmatched["possible"], 0)
        self.assertIsNone(unmatched["current"])
        self.assertIsNone(unmatched["baseline"])
        md = runner.render_markdown({
            "results": results, "weighted_score": runner.compute_weighted_score(results, rubric),
            "comparison": {"name": "old", **unmatched},
        })
        self.assertIn("No comparable metrics", md)
        self.assertEqual(runner.compare_scores(results, results, rubric)["possible"], 6)
        md = runner.render_markdown({"results": results})
        self.assertIn("66.67%", md)
        self.assertIn("50.00%", md)
        self.assertNotIn("OOV", md)

        unsupported = run(context=False, forget=False)
        self.assertIsNone(unsupported["one_shot"]["plus1"]["recall1"])
        self.assertIsNone(unsupported["anti_pollution"]["accidental_pollution_rate"])
        self.assertIsNone(unsupported["anti_pollution"]["clean_drift"])
        self.assertIsNone(unsupported["cross_app_nil"]["isolation_rate"])
        self.assertIsNone(unsupported["forget"]["precision"])
        self.assertIsNone(unsupported["forget"]["collateral_loss"])
        self.assertEqual(unsupported["forget"]["forget_invocations"], 0)
        self.assertIsNone(run(app_bucket=False)["cross_app_nil"]["isolation_rate"])
        rows = runner.grade_rubric({"person_safe": unsupported}, rubric, selected_suites={"person_safe"},
                                   capabilities={"context": False, "app_bucket": True, "forget": False})
        self.assertEqual({row["status"] for row in rows if row["metric"].startswith("person_safe.")}, {"N/A"})

        scripts["fillers"] = [{"input": "broken"}]
        scripts["cross_app_nil"][0]["app_a_biased_gold"] = "未激活"
        scripts["cross_app_nil"].pop()
        scripts["anti_pollution"]["accidental_commits"].pop(0)
        scripts["anti_pollution"]["sustained_commits"].pop(0)
        scripts["atomic_forget"] = []
        failed = run()
        self.assertEqual(failed["one_shot"]["plus1"]["recall1"], 0.75)
        self.assertIsNone(failed["one_shot"]["plus10"]["recall1"])
        self.assertIsNone(failed["cross_app_nil"]["isolation_rate"])
        self.assertIsNone(failed["anti_pollution"]["accidental_pollution_rate"])
        self.assertIsNone(failed["anti_pollution"]["clean_drift"])
        self.assertIsNone(failed["forget"]["precision"])
        self.assertIsNone(failed["forget"]["collateral_loss"])
        self.assertIn("N/A", runner.render_markdown({"results": {"person_safe": failed}}))

        scripts["one_shot"] = [scenario("fail", "戊")]
        failed = run()["one_shot"]
        self.assertEqual(failed["teach_assembly_rate"], 0.0)
        self.assertIsNone(failed["plus1"]["recall1"])
        scripts["one_shot"] = []
        scripts["anti_pollution"]["clean_anchors"] = []
        empty = run()
        self.assertIsNone(empty["one_shot"]["teach_assembly_rate"])
        self.assertIsNone(empty["anti_pollution"]["pre_clean_1_cer"])

    def test_robust_in_signed_fuzzy_delta_and_lex_open_hotwords_native(self) -> None:
        mock_code = r"""
import json, sys

state = {"buf": "", "fuzzy": []}
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    op = req.get("op")
    if op == "ping":
        resp = {
            "ok": True, "protocol": "ime-bench-proto/1", "name": "fl_mock", "open_ns": 1000,
            "capabilities": {"context": True, "fuzzy": True, "forget": False},
            "mem": {"phys_footprint": 1024*1024, "peak_phys_footprint": 1024*1024, "dirty": 0, "clean_mmap": 0, "resident": 1024*1024},
        }
    elif op == "set_fuzzy":
        state["fuzzy"] = list(req.get("rules", []))
        resp = {"ok": True, "lat_ns": 1000}
    elif op in ("set_context", "clear", "reset_session"):
        state["buf"] = ""
        resp = {"ok": True, "lat_ns": 1000}
    elif op == "push_keys":
        t = req.get("text", "")
        state["buf"] += t
        if t == "clean1":
            # Fuzzy-ON actually improves clean1 (tests negative signed delta & clamped 0.0 regression)
            c0 = "好词" if state["fuzzy"] else "差词"
        elif t == "clean2":
            c0 = "普通"
        elif t == "zongguo":
            c0 = "中国" if state["fuzzy"] else "总过"
        elif t == "woyongVSCode":
            c0 = "我用VSCode"
        elif t == "woyongvscode":
            c0 = "我用威斯克"
        elif t == "shenduqiusuo":
            c0 = "深度求索团队"
        elif t == "xinshiti":
            c0 = "新实体测试"
        else:
            c0 = t
        texts = ["甲", "乙", "普通", "普通", "尾"] if t == "mixed" else [c0]
        resp = {"ok": True, "absorbed_count": len(t), "key_lats_ns": [1000]*len(t), "candidates": [{"text": s} for s in texts], "preedit": state["buf"], "is_composing": True}
    elif op == "quit":
        print(json.dumps({"ok": True}), flush=True)
        break
    else:
        resp = {"ok": True}
    print(json.dumps(resp, ensure_ascii=False), flush=True)
"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mock_path = root / "fl_mock.py"
            mock_path.write_text(mock_code, encoding="utf-8")
            # Build minimal robust_in datasets
            (root / "clean.jsonl").write_text(json.dumps({"input": "clean2", "gold": "普通", "context": ""}) + "\n", encoding="utf-8")
            (root / "single.jsonl").write_text(json.dumps({"input": "clean2", "gold": "普通", "context": "", "error_kind": "row"}) + "\n", encoding="utf-8")
            (root / "multi.jsonl").write_text(json.dumps({"input": "clean2", "gold": "普通", "context": ""}) + "\n", encoding="utf-8")
            (root / "col.jsonl").write_text(json.dumps({"input": "clean2", "gold": "普通", "context": "", "subcat": "clean_rare_overcorrection_guard"}) + "\n", encoding="utf-8")
            (root / "abbrev.jsonl").write_text(json.dumps({"id": "1", "gold": "普通", "context": "", "inputs": {"full": "clean2", "one_syllable": "clean2"}}) + "\n", encoding="utf-8")
            ortho_rows = [
                {"style": "full", "fuzzy_profile": "none", "noise": "clean", "input": "clean1", "gold": "好词", "context": ""},
                {"style": "full", "fuzzy_profile": "none", "noise": "clean", "input": "clean2", "gold": "普通", "context": ""},
                {"style": "full", "fuzzy_profile": "southern_cn", "noise": "clean", "input": "zongguo", "gold": "中国", "context": ""},
                *({"style": "mixed_abbrev", "fuzzy_profile": "none", "noise": "typo", "input": "mixed", "gold": gold, "context": ""}
                  for gold in ("普通", "尾", "无")),
            ]
            (root / "ortho.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ortho_rows) + "\n", encoding="utf-8")

            # Build minimal lex_open datasets + hotwords TSV
            ent_rows = [
                {"subcat": "modern_2024_2026", "target": "深度求索", "gold": "深度求索", "input": "shenduqiusuo", "context": ""},
                {"subcat": "modern_2024_2026", "target": "新实体", "gold": "新实体测试", "input": "xinshiti", "context": ""},
            ]
            (root / "ent.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ent_rows) + "\n", encoding="utf-8")
            mix_rows = [
                {"subcat": "oov_en", "gold": "我用VSCode", "input": "woyongvscode", "input_native": "woyongVSCode", "context": ""},
                {"subcat": "pure_zh_guard", "gold": "普通", "input": "clean2", "input_native": "clean2", "context": ""},
            ]
            (root / "mix.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in mix_rows) + "\n", encoding="utf-8")
            hw_tsv = root / "hotwords.tsv"
            hw_tsv.write_text("# header\n深度求索\tshen du qiu suo\t232\tai\n", encoding="utf-8")

            fuzzy_cfg = {"profiles": {"none": [], "southern_cn": ["z_zh"]}}
            rb_cfg = {
                "datasets": {
                    "clean_guard": "clean.jsonl",
                    "single_typo": "single.jsonl",
                    "multi_typo": "multi.jsonl",
                    "colloquial_seg": "col.jsonl",
                    "orthogonal": "ortho.jsonl",
                    "abbrev": "abbrev.jsonl",
                }
            }
            lo_cfg = {"datasets": {"entities": "ent.jsonl", "mixed_alnum": "mix.jsonl"}, "rare_reach_k": 30}
            hotwords = runner.load_hotwords_tsv(hw_tsv)
            self.assertEqual(hotwords, {"深度求索"})

            with runner.EngineClient([sys.executable, str(mock_path)]) as client:
                rb = runner.run_robust_in([client], root, rb_cfg, fuzzy_cfg, {})
                lo = runner.run_lex_open([client], root, lo_cfg, audit_hotwords=hotwords, audit_hotwords_path=str(hw_tsv))

        ortho = rb["orthogonal"]
        # f_off=0.5, f_on=1.0 -> signed delta=-0.5, clamped regression=0.0
        self.assertEqual(ortho["clean_std_fuzzy_off_top1"], 0.5)
        self.assertEqual(ortho["clean_std_fuzzy_on_top1"], 1.0)
        self.assertEqual(ortho["fuzzy_on_clean_delta"], -0.5)
        self.assertEqual(ortho["fuzzy_on_clean_regression"], 0.0)
        self.assertEqual(ortho["cells"]["full|southern_cn|clean"]["top1"], 1.0)
        mixed = ortho["cells"]["mixed_abbrev|none|typo"]
        self.assertEqual(mixed["page_rank_hits"], [0, 0, 1, 0, 1])
        self.assertEqual((mixed["top1"], mixed["top3"], mixed["top5"]), (0.0, 0.3333, 0.6667))
        self.assertEqual(mixed["page1_mrr"], 0.177778)
        self.assertNotIn("space_commit_rate", mixed)

        # Hotwords split + sent_top1 + input_native
        mod = lo["entities"]["modern_2024_2026"]
        self.assertEqual(mod["top1"], 1.0)
        self.assertEqual(mod["sent_top1"], 0.5)
        hw_audit = mod["hotwords_audit"]
        self.assertEqual(hw_audit["in_hotwords"]["n"], 1)
        self.assertEqual(hw_audit["out_of_hotwords"]["n"], 1)
        self.assertEqual(hw_audit["in_hotwords"]["top1"], 1.0)
        self.assertEqual(hw_audit["in_hotwords"]["sent_top1"], 0.0)
        self.assertEqual(hw_audit["out_of_hotwords"]["sent_top1"], 1.0)

        oov_en = lo["mixed_alnum"]["oov_en"]
        self.assertEqual(oov_en["top1_exact"], 0.0)
        self.assertEqual(oov_en["input_native"]["top1_exact"], 1.0)

    def test_ux_sys_true_tail_mixed_abbrev_and_post_workload_memory(self) -> None:
        mock_code = r"""
import json, sys

state = {"buf": "", "commits": 0, "mem_mb": 12}
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    op = req.get("op")
    if op == "ping":
        resp = {
            "ok": True, "protocol": "ime-bench-proto/1", "name": "ux_mock", "open_ns": 2_000_000,
            "capabilities": {"context": True, "fuzzy": True, "forget": False},
            "mem": {"phys_footprint": 12*1024*1024, "peak_phys_footprint": 12*1024*1024, "dirty": 10*1024*1024, "clean_mmap": 2*1024*1024, "resident": 14*1024*1024},
        }
    elif op in ("reset_session", "set_context", "set_fuzzy", "clear"):
        if op == "reset_session":
            state["commits"] = 0
        state["buf"] = ""
        resp = {"ok": True, "lat_ns": 1_000_000}
    elif op == "push_key":
        state["buf"] += req.get("ch", "")
        resp = {"ok": True, "absorbed": True, "lat_ns": 500_000}
    elif op == "push_keys":
        t = req.get("text", "")
        state["buf"] += t
        # Distinct synthetic latencies per bucket: steady=2ms, worst_tail=5ms, mixed_abbrev=42ms, stress=18ms
        if t in ("mixed", "oops"):
            lats = [42_000_000] * len(t)
        elif t == "stress":
            lats = [18_000_000] * len(t)
        elif t == "tail":
            lats = [5_000_000] * len(t)
        else:
            lats = [2_000_000] * len(t)
        texts = ["拟好", "你好"] if t == "mixed" and not state["commits"] else ["你好"]
        resp = {
            "ok": True, "absorbed_count": len(t), "key_lats_ns": lats,
            "candidates": [{"text": s} for s in texts], "preedit": state["buf"], "is_composing": True,
        }
        if req.get("trace_top1"):
            resp["top1_trace"] = [texts[0]] * len(t)
    elif op in ("select", "commit"):
        chosen = texts[req.get("index", 0)]
        if state["buf"] == "oops" and not state["commits"]:
            chosen = "错误"
        state["buf"] = ""
        state["commits"] += 1
        state["mem_mb"] = 24  # grows during interactive steady workload
        resp = {"ok": True, "committed": chosen, "is_composing": False, "lat_ns": 500_000}
    elif op == "mem_stats":
        b = state["mem_mb"] * 1024 * 1024
        resp = {"ok": True, "mem": {"phys_footprint": b, "peak_phys_footprint": b, "dirty": b, "clean_mmap": 2*1024*1024, "resident": b}}
    elif op == "quit":
        print(json.dumps({"ok": True}), flush=True)
        break
    else:
        resp = {"ok": True}
    print(json.dumps(resp, ensure_ascii=False), flush=True)
"""
        workload = [
            {"id": "s1", "bucket": "steady_clean", "style": "full", "fuzzy_profile": "none", "gold": "你好", "input": "nihao", "context": "前文"},
            {"id": "m1", "bucket": "steady_clean", "style": "mixed_abbrev", "fuzzy_profile": "none", "gold": "你好", "input": "mixed", "context": "前文"},
            {"id": "m2", "bucket": "steady_clean", "style": "mixed_abbrev", "fuzzy_profile": "none", "gold": "你好", "input": "oops", "context": "前文"},
            {"id": "t1", "bucket": "worst_tail", "style": "short_abbrev", "fuzzy_profile": "none", "gold": "你好", "input": "tail", "context": ""},
            {"id": "f1", "bucket": "focus_context", "gold": "你好", "input": "nihao", "context_64": "甲" * 64, "context_256": "乙" * 256},
        ]
        ortho_stress = [
            {"id": "o1", "style": "full", "fuzzy_profile": "southern_cn", "noise": "typo", "gold": "你好", "input": "stress", "context": "前文"},
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "wl.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in workload) + "\n", encoding="utf-8")
            (root / "stress.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ortho_stress) + "\n", encoding="utf-8")
            mock_path = root / "ux_mock.py"
            mock_path.write_text(mock_code, encoding="utf-8")
            cfg = {
                "datasets": {"workload": "wl.jsonl"},
                "stress_source": "stress.jsonl",
                "stress_per_cell": 2,
                "cold_runs": 1,
                "leak_commits": 2,
            }
            fuzzy_cfg = {"profiles": {"none": [], "southern_cn": ["z_zh"]}}
            make_cli = lambda: runner.EngineClient([sys.executable, str(mock_path)])
            with make_cli() as client:
                res = runner.run_ux_sys(client, make_cli, root, cfg, fuzzy_cfg)

        lat = res["latency_ms"]
        self.assertEqual(res["interactive"]["page_rank_hits"], [1, 0, 0, 0, 0])
        self.assertEqual(res["interactive"]["page1_mrr"], 1)
        mixed = res["interactive_mixed_abbrev"]
        self.assertEqual(mixed["page_rank_hits"], [0, 1, 0, 0, 0])
        self.assertEqual(mixed["space_commit_rate"], 0.0)
        self.assertEqual(mixed["top3_rate"], 0.5)
        self.assertEqual(mixed["page1_reachability"], 0.5)
        self.assertEqual(mixed["rescue_rate"], 0.5)
        self.assertEqual(mixed["page1_mrr"], 0.25)
        self.assertEqual(mixed["ufr"], 0.5)
        self.assertEqual(lat["commit_and_learn"]["n"], 1)
        self.assertEqual(lat["commit_and_learn_mixed_abbrev"]["n"], 2)
        self.assertEqual(lat["prefix_lock_mixed_abbrev"]["n"], 0)
        self.assertIsNone(lat["prefix_lock_mixed_abbrev"]["p95"])
        self.assertEqual(lat["select_total_mixed_abbrev"], lat["commit_and_learn_mixed_abbrev"])
        self.assertEqual(lat["key_steady_clean"]["max"], 2.0)
        self.assertEqual(lat["key_worst_tail"]["max"], 5.0)
        self.assertEqual(lat["key_mixed_abbrev"]["max"], 42.0)
        self.assertEqual(lat["key_typo_fuzzy_ctx"]["max"], 18.0)
        # Each key contributes once: steady (5), mixed (9), worst_tail (4), stress (6).
        self.assertEqual(lat["key_true_tail"]["n"], 24)
        self.assertEqual(lat["key_true_tail"]["max"], 42.0)
        # Steady memory before workload (12 MB) vs post-workload memory (24 MB)
        mem = res["memory_mb"]
        self.assertEqual(mem["phys_footprint_steady"], 12.0)
        self.assertEqual(mem["phys_footprint_post_workload"], 24.0)
        self.assertEqual(mem["phys_footprint_peak"], 24.0)
        self.assertEqual(mem["leak_commits"], 2)

    def test_public_ext_tsv_runner(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tsv = root / "sample.tsv"
            tsv.write_text(
                "# source\tgold\tinput\tcontext\tid\n"
                "gov\t你好\tnihao\t\tg-1\n"
                "kdconv\t公式\tgongshi\t高等数学\tk-1\n",
                encoding="utf-8",
            )
            mock_path = root / "mock_adapter.py"
            mock_path.write_text(MOCK_ADAPTER_CODE, encoding="utf-8")
            cfg = {
                "datasets": {
                    "meta_sentences": "sample.tsv",
                    "meta_ctx_clause": "sample.tsv",
                    "meta_ctx_word": "sample.tsv",
                    "rime_weekly": "sample.tsv",
                    "rime_zhihu": "sample.tsv",
                }
            }
            with runner.EngineClient([sys.executable, str(mock_path)]) as client:
                res = runner.run_public_ext([client], root, cfg)
            self.assertEqual(res["meta_ctx_clause"]["top1"], 1.0)
            self.assertEqual(res["meta_ctx_clause"]["by_source"]["gov"]["top1"], 1.0)
            self.assertEqual(res["meta_ctx_clause"]["by_source"]["gov"]["n"], 1)
            self.assertEqual(res["meta_ctx_clause"]["by_source"]["dialogue"]["top1"], 1.0)
            self.assertEqual(res["meta_ctx_clause"]["by_source"]["dialogue"]["n"], 1)
            self.assertEqual(res["overall_top1"], 1.0)

    def test_fast_dev_marks_incomplete_and_gates_capability(self) -> None:
        rubric = json.loads((BENCH_ROOT / "config/gating_rubric.json").read_text(encoding="utf-8"))
        ws = runner.compute_weighted_score({}, rubric, fast_dev=True)
        assert ws is not None
        self.assertFalse(ws["complete"])
        self.assertTrue(ws["incomplete"])
        self.assertIn("--fast-dev", ws["warning"])
        with tempfile.TemporaryDirectory() as td:
            mock_path = Path(td) / "mock_fast.py"
            mock_path.write_text(MOCK_ADAPTER_CODE, encoding="utf-8")
            # Mock without fast_batch capability stays compatible even when fast_stateless=True
            with runner.EngineClient([sys.executable, str(mock_path)], fast_stateless=True) as cli:
                res = runner.eval_stateless_batch([cli], [("nihao", "", 3, [])], has_ctx=True, has_fuzzy=False)
                self.assertEqual(res, [["你好", "拟好"]])


if __name__ == "__main__":
    unittest.main()
