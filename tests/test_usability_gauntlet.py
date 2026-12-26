"""Unit tests for ime-bench/tools/usability_gauntlet.py and gauntlet dataset integrity."""

from __future__ import annotations

from collections import Counter
import json
import re
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import Mock
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = BENCH_ROOT / "tools"
for p in (str(BENCH_ROOT), str(TOOLS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import decontaminate
import runner
import typo_gen
import usability_gauntlet as ug


def _align(options, keys):
    """Return one legal per-character spelling of the entire key sequence."""
    paths = {0: []}
    for choices in options:
        paths = {
            pos + len(s): path + [s]
            for pos, path in paths.items()
            for s in choices if keys.startswith(s, pos)
        }
    return paths.get(len(keys))


def _spellings(text, han, mixed=False):
    for ch in text:
        if ch.isascii():
            yield [ch.lower()]
            continue
        choices = list(han[ch])
        if mixed:
            choices.extend(s[0] for s in han[ch])
            choices.extend(s[:2] for s in han[ch] if s[:2] in ("zh", "ch", "sh"))
        yield choices


def _single_errors(parts, kind, kb):
    """Enumerate the declared error independently of the random generator."""
    keys = "".join(parts)
    start = 0
    for part in parts:
        end = start + len(part)
        if kind == "cognitive_phonetic":
            for alt in typo_gen._apply_cognitive(part, kb.cognitive_rules):
                yield keys[:start] + alt + keys[end:]
        for i in range(start, end):
            c = keys[i]
            before, after = keys[:i], keys[i+1:]
            if kind == "omit_any" and len(part) > 1:
                yield before + after
            elif kind == "insert_neighbor_or_double":
                for k in kb.all_neighbors[c] + [c]:
                    yield before + c + k + after
            elif kind.startswith("transpose_") and after and c != after[0]:
                if (i + 1 == end) == (kind == "transpose_cross_boundary"):
                    yield before + after[0] + c + after[1:]
            elif kind.endswith("_sub"):
                choices = {
                    "row_neighbor_sub": kb.row_neighbors[c],
                    "col_diag_neighbor_sub": kb.col_diag_neighbors[c],
                    "neighbor_sub": kb.all_neighbors[c],
                    "mirror_hand_sub": [kb.mirrors[c]],
                }
                for k in choices[kind]:
                    yield before + k + after
        start = end


def _accent_matches(parts, row, valid):
    """Apply only the listed swaps, in order, at real syllable boundaries."""
    flat = row["accent_group"] == "flat_retroflex"
    pairs = ("z:zh", "c:ch", "s:sh") if flat else ("en:eng", "in:ing")
    rules = row["rules_applied"]
    keys = row["input_accent"]
    paths = {(0, 0)}
    for part in parts:
        nxt = set()
        for pos, count in paths:
            if keys.startswith(part, pos):
                nxt.add((pos + len(part), count))
            if count == len(rules):
                continue
            src, dst = rules[count].split("->")
            if f"{src}:{dst}" not in pairs and f"{dst}:{src}" not in pairs:
                continue
            if flat and part.startswith(src):
                alt = dst + part[len(src):]
            elif not flat and part.endswith(src):
                alt = part[:-len(src)] + dst
            else:
                continue
            if alt in valid and keys.startswith(alt, pos):
                nxt.add((pos + len(alt), count + 1))
        paths = nxt
    return (len(keys), len(rules)) in paths


def _write_mock_adapter(path: Path, leak_nil_context: bool = False) -> None:
    """Create a deterministic ime-bench-proto/1 mock adapter covering all 6 gauntlet modes."""
    code = textwrap.dedent(
        f"""
        import json, sys

        LEAK_NIL = {leak_nil_context!r}
        ctx = ""
        bucket = "general"
        fuzzy_rules = ["z_zh"]
        buf = ""
        locked = ""

        def candidates_for(text):
            # Bilingual positive: return lowercase pdf on fagepdfgeiwo to test ci vs exact
            if text == "zhegebugxiuhaole":
                return ["这个bug修好了", "这个不过修好了"]
            if text == "fagepdfgeiwo":
                return ["发个pdf给我", "发个PDF给我"]
            # Bilingual negative: simulate 1 ASCII intrusion on buguoruci
            if text == "buguoruci":
                return ["bug如此", "不过如此"]
            if text == "keyima":
                return ["可以吗", "可以嘛"]

            # Context entity relay
            if text in ("zhrlaile", "zhanghaoranlaile"):
                if "章皓然" in ctx:
                    return ["章皓然来了", "张浩然来了"]
                return ["张浩然来了", "张豪然来了"]
            if text in ("gashangban", "guanshangban"):
                if "固安" in ctx:
                    return ["固安上班", "关上班"]
                return ["关上班", "官上班"]

            # Camouflaged typo & clean guard
            if text == "youqianyueailishang":
                return ["有签约代理商", "有钱岳爱丽上"]
            if text == "tageshi":
                return ["他哥是", "他也是"]
            if text == "tunhuo":
                # Reading-changing false typo correction (`断货` cannot read `tunhuo`)
                return ["断货", "囤货"]
            if text == "chezhou":
                return ["掣肘", "车轴"]

            # Cross-domain mixed
            if text == "jintianhenkaixin":
                return ["今天很开心"]
            if text == "jthkx":
                return ["今天很开心"]
            if text == "jthkc":
                return ["今天很开"]  # length violation + miss
            if text == "xitongwending":
                return ["系统稳定"]
            if text == "xtwd":
                return ["系统问答", "系统稳定"]
            if text == "xtws":
                return ["系统问答"]

            # Switchless accent (must be tested with fuzzy_rules == [])
            if text == "zidaole":
                if fuzzy_rules:
                    return ["ERR_FUZZY_SHOULD_BE_OFF"]
                return ["知道了", "自到了"]
            if text == "zhidaole":
                return ["知道了"]
            if text == "mintian":
                return ["民田", "明天"]
            if text == "mingtian":
                return ["明天"]

            # Orthogonal rescue (interactive prefix-lock & tail-clone checks)
            if text == "nihaoshijie":
                return ["你好世界"]
            if text == "nhsj":
                # Top-1 wrong, #2 is advancing lockable prefix "你好", #3/#4 are tail clones of #1
                return ["你号试驾", "你好", "你号试机", "你号试件", "你号事件"]
            if text == "sj":
                return ["世界", "时间"]
            if text == "nihaoshojie":
                # Unrecoverable dead end: no candidate matches any prefix of "你好世界"
                return ["泥嚎收件", "泥嚎收据", "泥嚎手脚", "泥嚎手记", "泥嚎手机"]
            return [text]

        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            req = json.loads(line)
            op = req["op"]
            if op == "ping":
                resp = {{
                    "ok": True,
                    "protocol": "ime-bench-proto/1",
                    "name": "mock_gauntlet",
                    "capabilities": {{
                        "context": True, "fuzzy": True, "forget": True,
                        "app_bucket": True, "fast_batch": True,
                    }},
                }}
            elif op == "reset_session":
                ctx = ""
                bucket = "general"
                fuzzy_rules = ["z_zh"]
                buf = ""
                locked = ""
                resp = {{"ok": True, "lat_ns": 1000}}
            elif op == "set_context":
                if req.get("text") is None:
                    if not LEAK_NIL:
                        ctx = ""
                else:
                    ctx = req["text"]
                if "app_bucket" in req:
                    bucket = req["app_bucket"] or "general"
                resp = {{"ok": True, "lat_ns": 1000}}
            elif op == "set_fuzzy":
                fuzzy_rules = list(req.get("rules", []))
                resp = {{"ok": True, "lat_ns": 1000}}
            elif op == "clear":
                buf = ""
                locked = ""
                resp = {{"ok": True, "lat_ns": 500}}
            elif op == "push_keys":
                buf = req["text"]
                locked = ""
                cands = candidates_for(buf)[: req.get("top_k", 10)]
                resp = {{
                    "ok": True,
                    "absorbed_count": len(buf),
                    "key_lats_ns": [100000] * len(buf),
                    "top1_trace": [cands[0] if cands else ""] * len(buf),
                    "candidates": [{{"text": c}} for c in cands],
                    "preedit": buf,
                    "is_composing": True,
                }}
            elif op == "candidates":
                cands = candidates_for(buf)[: req.get("max_k", 30)]
                resp = {{
                    "ok": True,
                    "candidates": [{{"text": c}} for c in cands],
                    "preedit": buf,
                    "is_composing": bool(buf),
                }}
            elif op == "select":
                idx = req["index"]
                cands = candidates_for(buf)
                chosen = cands[idx]
                if buf == "nhsj" and chosen == "你好":
                    locked += chosen
                    buf = "sj"
                    resp = {{"ok": True, "committed": None, "is_composing": True, "lat_ns": 1000}}
                else:
                    full = locked + chosen
                    locked = ""
                    buf = ""
                    resp = {{"ok": True, "committed": full, "is_composing": False, "lat_ns": 1000}}
            elif op == "quit":
                print(json.dumps({{"ok": True}}), flush=True)
                break
            else:
                resp = {{"ok": False, "error": f"unsupported {{op}}"}}
            print(json.dumps(resp, ensure_ascii=False), flush=True)
        """
    ).strip()
    path.write_text(code + "\n", encoding="utf-8")


def _write_mini_gauntlet(root: Path) -> None:
    def _dump(name: str, rows: list[dict]) -> None:
        (root / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )

    _dump(
        "bilingual_natural.jsonl",
        [
            {"id": "p1", "dimension": "bilingual_natural", "polarity": "positive", "subcat": "dev_ops",
             "app_bucket": "code", "context": "", "gold": "这个bug修好了", "terms": ["bug"], "input": "zhegebugxiuhaole"},
            {"id": "p2", "dimension": "bilingual_natural", "polarity": "positive", "subcat": "workplace",
             "app_bucket": "chat", "context": "", "gold": "发个PDF给我", "terms": ["PDF"], "input": "fagepdfgeiwo"},
            {"id": "n1", "dimension": "bilingual_natural", "polarity": "negative", "subcat": "full_collision",
             "app_bucket": "chat", "context": "", "gold": "不过如此", "colliding_term": "bug", "input": "buguoruci"},
            {"id": "n2", "dimension": "bilingual_natural", "polarity": "negative", "subcat": "full_collision",
             "app_bucket": "chat", "context": "", "gold": "可以吗", "colliding_term": "key", "input": "keyima"},
        ],
    )
    _dump(
        "context_entity_relay.jsonl",
        [
            {"id": "c1", "dimension": "context_entity_relay", "category": "person_name",
             "app_bucket": "chat", "other_app_bucket": "prose", "entity": "章皓然",
             "context": "刚才和章皓然通了电话。", "gold": "章皓然来了",
             "input_full": "zhanghaoranlaile", "input_abbrev": "zhrlaile"},
            {"id": "c2", "dimension": "context_entity_relay", "category": "place_org",
             "app_bucket": "chat", "other_app_bucket": "prose", "entity": "固安",
             "context": "你是在固安工作吗？", "gold": "固安上班",
             "input_full": "guanshangban", "input_abbrev": "gashangban"},
        ],
    )
    _dump(
        "camouflaged_typo.jsonl",
        [
            {"id": "t1", "dimension": "camouflaged_typo", "polarity": "typo", "error_kind": "omit_char",
             "context": "", "gold": "有签约代理商", "clean_input": "youqianyuedailishang",
             "input": "youqianyueailishang", "edit_desc": "dai->ai", "valid_segmentation": ["you", "qian", "yue", "ai", "li", "shang"]},
            {"id": "t2", "dimension": "camouflaged_typo", "polarity": "typo", "error_kind": "neighbor_sub",
             "context": "", "gold": "他也是", "clean_input": "tayeshi",
             "input": "tageshi", "edit_desc": "ye->ge", "valid_segmentation": ["ta", "ge", "shi"]},
            {"id": "g1", "dimension": "camouflaged_typo", "polarity": "clean_guard", "error_kind": "none",
             "context": "", "gold": "囤货", "target_word": "囤货", "clean_input": "tunhuo", "input": "tunhuo"},
            {"id": "g2", "dimension": "camouflaged_typo", "polarity": "clean_guard", "error_kind": "none",
             "context": "", "gold": "掣肘", "target_word": "掣肘", "clean_input": "chezhou", "input": "chezhou"},
        ],
    )
    _dump(
        "cross_domain_mixed.jsonl",
        [
            {"id": "d1", "dimension": "cross_domain_mixed", "domain": "chat", "app_bucket": "chat",
             "context": "", "gold": "今天很开心", "syllables": ["jin", "tian", "hen", "kai", "xin"],
             "inputs": {"clean": "jintianhenkaixin", "mixed_abbrev": "jthkx", "mixed_typo": "jthkc"}},
            {"id": "d2", "dimension": "cross_domain_mixed", "domain": "tech_office", "app_bucket": "code",
             "context": "", "gold": "系统稳定", "syllables": ["xi", "tong", "wen", "ding"],
             "inputs": {"clean": "xitongwending", "mixed_abbrev": "xtwd", "mixed_typo": "xtws"}},
        ],
    )
    _dump(
        "switchless_accent.jsonl",
        [
            {"id": "a1", "dimension": "switchless_accent", "accent_group": "flat_retroflex",
             "rules_applied": ["zh->z"], "context": "", "gold": "知道了",
             "input_standard": "zhidaole", "input_accent": "zidaole"},
            {"id": "a2", "dimension": "switchless_accent", "accent_group": "front_back_nasal",
             "rules_applied": ["ing->in"], "context": "", "gold": "明天",
             "input_standard": "mingtian", "input_accent": "mintian"},
        ],
    )
    _dump(
        "orthogonal_rescue.jsonl",
        [
            {"id": "o1", "dimension": "orthogonal_rescue", "domain": "chat", "app_bucket": "chat",
             "context": "", "gold": "你好世界", "syllables": ["ni", "hao", "shi", "jie"],
             "inputs": {"full": "nihaoshijie", "mixed_abbrev": "nhsj", "single_typo": "nihaoshojie"}},
        ],
    )


class TestUsabilityGauntletProtocolAndScoring(unittest.TestCase):
    def test_analyze_page1_orthogonal_clones_and_advancing_prefix(self) -> None:
        # Top-1 misses at char 1 ("你号试驾"), #2 is advancing lockable prefix "你好", #3/#4 are tail clones.
        info = ug.analyze_page1_orthogonal(
            "你好世界",
            ["你号试驾", "你好", "你号试机", "你号试件", "其他候选"],
        )
        self.assertFalse(info["top1_hit"])
        self.assertFalse(info["page1_exact_rescue"])
        self.assertTrue(info["useful_prefix_rescue"])
        self.assertEqual(info["tail_clone_count"], 2)
        self.assertEqual(info["tail_clone_slots"], 4)

        # A prefix that does NOT advance beyond Top-1's already-matching prefix is not useful rescue.
        info2 = ug.analyze_page1_orthogonal(
            "你好世界",
            ["你好时间", "你好", "你好时件", "你好时建", "你好时见"],
        )
        self.assertFalse(info2["useful_prefix_rescue"])
        self.assertEqual(info2["tail_clone_count"], 3)

        # On >=6-char sentences, swapping only the final 1-2 chars on the same long stem counts as tail-clone spam.
        info3 = ug.analyze_page1_orthogonal(
            "推荐北京植物园",
            ["推荐北京治无缘", "推荐北京治无元", "推荐北京治物园", "推荐北京", "推见北京植物园"],
        )
        self.assertFalse(info3["useful_prefix_rescue"])
        self.assertEqual(info3["tail_clone_count"], 2)
        rescued = ug.analyze_page1_orthogonal("你好世界", ["你好世介", "你好世界"])
        self.assertEqual(rescued["tail_clone_count"], 0)

    def test_incomplete_input_and_wrong_commit_are_not_hits(self):
        cli = Mock(capabilities={})
        cli.push_keys.return_value = {
            "absorbed_count": 3, "is_composing": True,
            "candidates": [{"text": "你号"}, {"text": "你好"}],
        }
        with self.assertRaisesRegex(ValueError, "absorb"):
            ug.run_orthogonal_interactive(cli, "你好", "nihao", "", "chat")
        cli.push_keys.return_value["absorbed_count"] = 5
        cli.select.return_value = {"committed": "你号", "is_composing": False}
        result = ug.run_orthogonal_interactive(cli, "你好", "nihao", "", "chat")
        self.assertFalse(result["ok"])
        self.assertIsNone(result["page_rank"])
        self.assertFalse(result["ortho"]["page1_exact_rescue"])
        self.assertFalse(result["ortho"]["useful_prefix_rescue"])
        cli.push_keys.return_value["candidates"] = [{"text": "你好"}]
        result = ug.run_orthogonal_interactive(cli, "你好", "nihao", "", "chat")
        self.assertFalse(result["ortho"]["top1_hit"])

    def test_no_free_points_for_empty_pages(self):
        cli = Mock(capabilities={})
        cli.push_keys.return_value = {"absorbed_count": 2, "is_composing": False, "candidates": []}
        inputs = {"full": "ni", "mixed_abbrev": "nh", "single_typo": "no"}
        result = ug.eval_orthogonal_rescue([cli], [{"gold": "你", "inputs": inputs}])
        self.assertEqual(ug.compute_usability_score({"orthogonal_rescue": result})["total"], 0)
        self.assertIsNone(result["macro_tail_clone_ratio"])

    def test_terms_require_ascii_word_boundaries(self):
        self.assertFalse(ug._contains_all_terms_ci("修复debug", ["bug"]))
        self.assertFalse(ug._contains_all_terms_ci("xiufubug", ["bug"]))
        self.assertTrue(ug._contains_all_terms_ci("修复API的Bug", ["api", "bug"]))

    def test_relay_separates_bucket_effect_and_checks_abbrev_tail(self):
        cli = Mock(capabilities={"context": True, "app_bucket": True})
        row = {"entity": "齐桐", "gold": "齐桐", "category": "person_name",
               "input_full": "qitong", "input_abbrev": "qt", "context": "联系齐桐",
               "app_bucket": "chat", "other_app_bucket": "code"}

        def page(keys, **kwargs):
            bucket = cli.set_context.call_args.kwargs["app_bucket"]
            ctx = cli.set_context.call_args.args[0]
            if bucket == "chat":
                texts = ["齐桐"] if ctx and keys == "qt" else ["齐同"]
            else:
                texts = ["启通"]
                if keys == "qt" and cli.set_context.call_count == 8:
                    texts.append("齐桐")
            return {"absorbed_count": len(keys), "candidates": [{"text": t} for t in texts]}

        cli.push_keys.side_effect = page
        res = ug.eval_context_entity_relay([cli], [row])
        self.assertEqual(res["context_activated_count"], 1)
        self.assertEqual(res["nil_entity_leak_count"], 1)
        self.assertEqual(res["nil_isolation_activated_rate"], 0.0)
        self.assertEqual(cli.reset_session.call_count, 2)
        cli.select.assert_not_called()
        cli.set_context.reset_mock()
        row["input_abbrev"] = "qit"
        res = ug.eval_context_entity_relay([cli], [row])
        self.assertEqual(res["context_activated_count"], 0)
        self.assertIsNone(res["nil_isolation_activated_rate"])
        self.assertEqual(ug.compute_usability_score({"context_entity_relay": res})["total"], 0)

    def test_end_to_end_mock_adapter_all_six_dimensions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="gauntlet_test_") as td:
            root = Path(td)
            gdir = root / "gauntlet"
            gdir.mkdir()
            _write_mini_gauntlet(gdir)
            mock_ok = root / "mock_ok.py"
            _write_mock_adapter(mock_ok, leak_nil_context=False)

            rep = ug.run_gauntlet(
                adapter_cmd=[sys.executable, str(mock_ok)],
                name="mock_ok",
                gauntlet_dir=gdir,
                workers=1,
            )
            self.assertTrue(rep["complete"])
            self.assertEqual(rep["score"]["max_possible"], 100)
            self.assertEqual(set(rep["dataset_sha256"]), set(ug.ALL_DIMENSIONS))
            dims = rep["dimensions"]

            # 1. bilingual_natural: exact_top1=0.5 (PDF lowercase), ci_top1=1.0, FEIR=0.5
            bn = dims["bilingual_natural"]
            self.assertEqual(bn["positive"]["exact_top1"], 0.5)
            self.assertEqual(bn["positive"]["ci_top1"], 1.0)
            self.assertEqual(bn["positive"]["exact_top5"], 1.0)
            self.assertEqual(bn["negative_guard"]["feir"], 0.5)
            self.assertEqual(bn["negative_guard"]["top1"], 0.5)

            # 2. context_entity_relay: 100% lift + 100% nil isolation
            cer = dims["context_entity_relay"]
            self.assertEqual(cer["no_ctx_full_entity_top1"], 0.0)
            self.assertEqual(cer["ctx_full_entity_top1"], 1.0)
            self.assertEqual(cer["ctx_abbrev_entity_top1"], 1.0)
            self.assertEqual(cer["context_activated_count"], 2)
            self.assertEqual(cer["nil_isolation_all_rate"], 1.0)
            self.assertEqual(cer["nil_isolation_activated_rate"], 1.0)
            self.assertEqual(cer["nil_entity_leak_count"], 0)

            # 3. camouflaged_typo: top1=0.5, top5=1.0; clean_guard false_corr=0.5 (`tunhuo`->`断货`)
            ct = dims["camouflaged_typo"]
            self.assertEqual(ct["typo"]["top1"], 0.5)
            self.assertEqual(ct["typo"]["top5"], 1.0)
            self.assertEqual(ct["clean_guard"]["clean_top1"], 0.5)
            self.assertEqual(ct["clean_guard"]["false_corr_count"], 1)
            self.assertEqual(ct["clean_guard"]["false_corr_rate"], 0.5)

            # 4. cross_domain_mixed: detects domain disparity & length violation
            cdm = dims["cross_domain_mixed"]
            self.assertEqual(cdm["clean"]["macro_top1"], 1.0)
            self.assertEqual(cdm["mixed_abbrev"]["min_domain_top1"], 0.0)
            self.assertEqual(cdm["mixed_abbrev"]["worst_domain"], "tech_office")
            self.assertEqual(cdm["mixed_abbrev"]["domain_spread"], 1.0)
            self.assertEqual(cdm["mixed_typo"]["by_domain"]["chat"]["len_violation_rate"], 1.0)

            # 5. switchless_accent: fuzzy OFF enforced, accent top1=0.5, top5=1.0, standard=1.0
            sa = dims["switchless_accent"]
            self.assertFalse(sa["fuzzy_switch_enabled"])
            self.assertEqual(sa["accent"]["top1"], 0.5)
            self.assertEqual(sa["accent"]["top5"], 1.0)
            self.assertEqual(sa["standard_control"]["top1"], 1.0)
            self.assertEqual(sa["standard_control"]["false_corr_rate"], 0.0)

            # 6. orthogonal_rescue: full=space commit, mixed_abbrev=prefix-lock rescue, single_typo=UFR
            orr = dims["orthogonal_rescue"]
            self.assertEqual(orr["by_mode"]["full"]["space_commit_rate"], 1.0)
            self.assertEqual(orr["by_mode"]["full"]["ufr"], 0.0)
            self.assertEqual(orr["by_mode"]["mixed_abbrev"]["useful_prefix_rescue_rate"], 1.0)
            self.assertEqual(orr["by_mode"]["mixed_abbrev"]["tail_clone_ratio"], 0.5)
            self.assertEqual(orr["by_mode"]["mixed_abbrev"]["via_lock_count"], 1)
            self.assertEqual(orr["by_mode"]["mixed_abbrev"]["completion_rate"], 1.0)
            self.assertEqual(orr["by_mode"]["single_typo"]["completion_rate"], 0.0)
            self.assertEqual(orr["by_mode"]["single_typo"]["ufr"], 1.0)

            # Verify Markdown report leaks ZERO raw blind sentences
            md = ug.render_markdown(rep, baseline=rep)
            for secret in ("章皓然来了", "有签约代理商", "这个bug修好了", "今天很开心"):
                self.assertNotIn(secret, md)

            # Verify leaking adapter is caught by nil-context isolation & penalized in composite score
            mock_leak = root / "mock_leak.py"
            _write_mock_adapter(mock_leak, leak_nil_context=True)
            rep_leak = ug.run_gauntlet(
                adapter_cmd=[sys.executable, str(mock_leak)],
                name="mock_leak",
                gauntlet_dir=gdir,
                only=["context_entity_relay"],
                workers=1,
            )
            self.assertFalse(rep_leak["complete"])
            cer_leak = rep_leak["dimensions"]["context_entity_relay"]
            self.assertEqual(cer_leak["nil_isolation_activated_rate"], 0.0)
            self.assertEqual(cer_leak["nil_entity_leak_count"], 2)
            self.assertLess(
                rep_leak["score"]["breakdown"]["context_entity_relay"]["score"],
                rep["score"]["breakdown"]["context_entity_relay"]["score"],
            )


class TestGauntletDatasetIntegrity(unittest.TestCase):
    def test_gauntlet_datasets_schema_counts_and_audit_checksums(self):
        gdir = ug.DEFAULT_GAUNTLET_DIR
        audit = json.loads((gdir / "manifest_audit.json").read_text(encoding="utf-8"))
        files = {f"{dim}.jsonl" for dim in ug.ALL_DIMENSIONS}
        self.assertEqual({p.name for p in gdir.glob("*.jsonl")}, files)
        self.assertEqual(set(audit["counts"]), files)
        self.assertEqual(set(audit["sha256"]), files)
        ids = set()
        for name in files:
            path = gdir / name
            self.assertEqual(decontaminate.sha256_file(path), audit["sha256"][name], name)
            rows = runner.load_jsonl(path)
            self.assertEqual(len(rows), audit["counts"][name])
            for r in rows:
                self.assertNotIn(r["id"], ids)
                ids.add(r["id"])
        self.assertEqual(len(ids), 750)

    def test_dimension_balance(self):
        def counts(dim, field):
            rows = runner.load_jsonl(ug.DEFAULT_GAUNTLET_DIR / f"{dim}.jsonl")
            return Counter(r[field] for r in rows)

        self.assertEqual(counts("bilingual_natural", "polarity"), {"positive": 120, "negative": 80})
        self.assertEqual(counts("context_entity_relay", "category"), {
            "person_name": 25, "place_org": 20, "project_product": 20, "domain_term": 15,
        })
        self.assertEqual(counts("camouflaged_typo", "polarity"), {"typo": 100, "clean_guard": 80})
        self.assertEqual(counts("camouflaged_typo", "error_kind"), {
            "omit_char": 35, "neighbor_sub": 40, "transpose_adj": 25, "none": 80,
        })
        domains = {"chat", "tech_office", "zhihu_long", "news_gov"}
        self.assertEqual(counts("cross_domain_mixed", "domain"), dict.fromkeys(domains, 40))
        self.assertEqual(counts("switchless_accent", "accent_group"), {
            "flat_retroflex": 40, "front_back_nasal": 40,
        })
        self.assertEqual(sum(counts("orthogonal_rescue", "domain").values()), 50)

    def test_complete_spellings_and_declared_perturbations(self):
        han = runner.load_han_readings(BENCH_ROOT / "config/han_readings.tsv")
        kb = typo_gen.KeyboardModel.load(BENCH_ROOT / "config/keyboard_qwerty.json")
        excluded = {"m", "n", "ng", "hm", "hng", "r", "ch", "sh", "zh"}
        valid = {s for options in han.values() for s in options
                 if s.isascii() and s.isalpha() and s not in excluded}
        # A per-character dictionary alone accepts the wrong sense of a polyphone.
        readings = {
            "得加": "dei", "得先": "dei", "得再": "dei", "得跟": "dei", "得十": "dei",
            "得仔": "dei", "得多抽": "dei", "哪行": "na hang", "重写": "chong xie",
            "温珩": "wen heng", "歙县": "she xian", "强劲": "qiang jing", "嚼两": "jiao",
            "暖和能源": "nuan he", "长文本": "chang", "长语境": "chang", "长尾": "chang",
            "长任务": "chang", "没过两周": "mei", "沉着": "chen zhuo", "弹窗": "tan",
        }
        buckets = {"chat", "code", "prose", "general"}
        for dim in ug.ALL_DIMENSIONS:
            rows = runner.load_jsonl(ug.DEFAULT_GAUNTLET_DIR / f"{dim}.jsonl")
            self.assertEqual(len({r["gold"] for r in rows}), len(rows))
            for r in rows:
                with self.subTest(item=r["id"]):
                    self.assertEqual(r["dimension"], dim)
                    self.assertTrue(r["context"].strip())
                    self.assertIn(r.get("app_bucket", "general"), buckets)
                    gold = r["gold"]
                    inputs = r.get("inputs", {})
                    keys = (inputs.get("clean") or inputs.get("full") or r.get("input_full")
                            or r.get("clean_input") or r.get("input_standard") or r["input"])
                    self.assertRegex(keys, r"^[a-z]+$")
                    mixed = r.get("subcat") == "abbrev_collision"
                    parts = _align(_spellings(gold, han, mixed), keys)
                    self.assertIsNotNone(parts)
                    for phrase, reading in readings.items():
                        if phrase in gold:
                            start = gold.index(phrase)
                            expected = reading.split()
                            self.assertEqual(parts[start:start + len(expected)], expected)
                    if dim == "bilingual_natural":
                        if r["polarity"] == "positive":
                            self.assertTrue(r["terms"])
                        else:
                            self.assertFalse(runner.has_ascii_alpha(gold))
                            self.assertIn(r["colliding_term"].lower(), keys)
                        self.assertEqual(re.findall("[a-zA-Z]+", gold), r.get("terms", []))
                        if mixed:
                            self.assertEqual("".join(s for s in parts if len(s) == 1), r["colliding_term"])
                    elif dim == "context_entity_relay":
                        entity = r["entity"]
                        self.assertIn(r["other_app_bucket"], buckets)
                        self.assertNotEqual(r["app_bucket"], r["other_app_bucket"])
                        self.assertNotEqual(r["input_full"], r["input_abbrev"])
                        self.assertEqual(gold.count(entity), 1)
                        self.assertEqual(r["context"].count(entity), 1)
                        a = gold.index(entity)
                        b = a + len(entity)
                        abbr = parts[:a] + [s[0] for s in parts[a:b]] + parts[b:]
                        self.assertEqual("".join(abbr), r["input_abbrev"])
                    elif dim == "camouflaged_typo":
                        if r["polarity"] == "clean_guard":
                            self.assertEqual(r["input"], keys)
                            self.assertIn(r["target_word"], gold)
                            continue
                        seg = r["valid_segmentation"]
                        self.assertEqual("".join(seg), r["input"])
                        self.assertTrue(set(seg) <= valid)
                        self.assertEqual(len(parts), len(seg))
                        changes = [f"{a}->{b}" for a, b in zip(parts, seg) if a != b]
                        self.assertEqual(changes, [r["edit_desc"].split()[0]])
                        kind = {"omit_char": "omit_any", "transpose_adj": "transpose_intra",
                                "neighbor_sub": "neighbor_sub"}[r["error_kind"]]
                        self.assertIn(r["input"], set(_single_errors(parts, kind, kb)))
                        self.assertIsNone(_align(_spellings(gold, han, True), r["input"]))
                    elif dim == "switchless_accent":
                        self.assertNotEqual(r["input_accent"], keys)
                        self.assertTrue(_accent_matches(parts, r, valid))
                        self.assertIsNone(_align(_spellings(gold, han, True), r["input_accent"]))
                    else:
                        self.assertEqual(parts, r["syllables"])
                        choices = [[s, s[0]] + ([s[:2]] if s[:2] in ("ch", "sh", "zh") else [])
                                   for s in parts]
                        short = _align(choices, inputs["mixed_abbrev"])
                        self.assertIsNotNone(short)
                        self.assertNotEqual(short, parts)
                        self.assertTrue(any(a == b and len(a) > 1 for a, b in zip(short, parts)))
                        typo = inputs.get("mixed_typo") or inputs["single_typo"]
                        self.assertIsNone(_align(_spellings(gold, han, True), typo))
                        if "mixed_typo" in inputs:
                            self.assertIn(inputs["mixed_typo"], set(_single_errors(short, r["mixed_typo_kind"], kb)))
                        else:
                            self.assertIn(inputs["single_typo"], set(_single_errors(parts, r["typo_kind"], kb)))

    def test_existing_blind_suites_sha256_untouched(self) -> None:
        """Verify red line: existing ime-bench/suites/* SHA-256 hashes remain 100% unchanged."""
        audit = json.loads((BENCH_ROOT / "suites/manifest_audit.json").read_text(encoding="utf-8"))
        for rel_path, expected_sha in audit["sha256"].items():
            p = BENCH_ROOT / rel_path
            self.assertEqual(decontaminate.sha256_file(p), expected_sha, f"Modified blind suite {rel_path}")


if __name__ == "__main__":
    unittest.main()
