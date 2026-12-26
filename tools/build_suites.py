"""Reproducible builder for ime-bench blind-core-v2 suites.

Engine-neutral and self-contained:
  - Sources fresh Simplified Chinese prose (zh.wikipedia.org API with variant=zh-cn,
    uncontaminated ruanyf/weekly issues 400-414, plus original curated multi-domain
    dialogues, minimal pairs, modern entities, mixed-alnum, held-out colloquialisms,
    and stateful personalization scripts).
  - Strips ALL Markdown/URLs cleanly from contexts while preserving up to 512 chars.
  - Annotates & cross-verifies every Hanzi span using DualG2PVerifier (g2pW + pypinyin).
  - Generates typos/fuzzy/abbrev strictly via standalone typo_gen.py + keyboard_qwerty.json.
  - Runs one-way eval-side decontamination & SHA-256 audit into suites/manifest_audit.json.

Usage:
  uv run --no-project --with g2pw --with torch --with onnxruntime \
    --with opencc-python-reimplemented --with pypinyin \
    python3 tools/build_suites.py [--train-file <path> ...]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
BENCH_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

from curated_robust_person import (
    ACCIDENTAL_POLLUTION_CASES,
    CLEAN_RARE_OVERCORRECTION_GUARDS,
    CROSS_APP_NIL_CASES,
    FILLER_COMMITS,
    FORGET_ITEMS,
    HELD_OUT_COLLOQUIAL,
    ONE_SHOT_SCENARIOS,
    SEG_AMBIGUITY_PAIRS,
)
from curated_sem_lex import (
    DAILY_CHAT_DIALOGUES,
    IDIOMS_CHENGYU,
    MIXED_ALNUM_CASES,
    MODERN_ENTITIES_2024_2026,
    PURE_ZH_COLLISION_GUARDS,
    RARE_GB18030_CHARS,
    STRATIFIED_23_INITIALS,
    get_minimal_pairs,
)
from decontaminate import audit_suites
from g2p_verify import DualG2PVerifier, is_han
from typo_gen import (
    KeyboardModel,
    apply_fuzzy_swap,
    make_mixed_abbrev,
    sample_multi_typo,
    sample_single_typo,
)

CACHE_DIR = BENCH_ROOT / ".cache"
SUITES_DIR = BENCH_ROOT / "suites"
SEED = 0x20261203

# Fresh Simplified Chinese Wikipedia-ZH articles across 5 non-chat prose domains.
# Note: wiki.docs had 0 training segments in v3; variant=zh-cn outputs clean Simplified prose.
WIKI_TOPICS: Dict[str, List[str]] = {
    "tech_dev": [
        "大语言模型", "人工智能", "量子计算", "操作系统", "编译器",
        "分布式计算", "神经网络", "计算机图形学", "密码学", "数据库",
        "固态硬盘", "开源软件", "边缘计算", "人形机器人",
    ],
    "science_med": [
        "核聚变", "脑机接口", "阿尔茨海默病", "高温超导", "引力波",
        "暗物质", "神经科学", "合成生物学", "气候变化", "表观遗传学",
        "干细胞", "基因编辑", "光合作用", "行星科学",
    ],
    "finance_law": [
        "中央银行", "通货膨胀", "知识产权", "反垄断法", "数据安全",
        "供应链", "量化金融", "公司治理", "碳排放交易", "债券",
        "国际贸易", "电子支付", "风险投资", "民法典",
    ],
    "news_policy": [
        "新能源汽车", "高速铁路", "商业航天", "粤港澳大湾区", "数字经济",
        "可再生能源", "智慧城市", "海洋经济", "低空经济", "人工智能安全",
        "老龄化社会", "城市更新", "能源转型", "粮食安全",
    ],
    "literature_hist": [
        "敦煌莫高窟", "丝绸之路", "宋词", "唐诗", "故宫博物院",
        "中国古代建筑", "围棋", "京剧", "青瓷", "非物质文化遗产",
        "大运河", "三星堆遗址", "活字印刷术", "茶叶",
    ],
}

# Disjoint from external/ public_ext (which only used issues 419, 420, 421).
RUANYF_ISSUES = [400, 402, 404, 406, 408, 410, 412, 414]

_HAN_ONLY_RE = re.compile(r"^[\u4e00-\u9fff]+$")
_SPLIT_CLAUSE_RE = re.compile(r"[，,。！？；;：\n]+")
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL_RE = re.compile(r"https?://\S+|mailto:\S+")
_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_WS_RE = re.compile(r"\s+")


def fetch_cached(url: str, cache_key: str) -> Optional[str]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:16]
    p = CACHE_DIR / f"{h}.txt"
    if p.exists():
        return p.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": "ime-bench-builder/2.0 (evaluation research)"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read().decode("utf-8", errors="ignore")
        p.write_text(data, encoding="utf-8")
        return data
    except Exception as exc:
        print(f"  [warn] fetch failed ({cache_key}): {exc}")
        return None


def fetch_wiki_domain_batch(domain: str, titles: List[str]) -> List[Tuple[str, str]]:
    """Fetch up to 14 Wikipedia-ZH articles in a single batched MediaWiki API call (avoids HTTP 429)."""
    out: List[Tuple[str, str]] = []
    # Check individual cached hits first; batch-fetch only missing titles
    missing: List[str] = []
    for t in titles:
        h = hashlib.sha256(f"zhwiki_cn_{t}".encode("utf-8")).hexdigest()[:16]
        p = CACHE_DIR / f"{h}.txt"
        if p.exists():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                for page in obj.get("query", {}).get("pages", {}).values():
                    ext = page.get("extract", "")
                    if ext:
                        out.append((t, ext))
                        break
            except Exception:
                missing.append(t)
        else:
            missing.append(t)

    # MediaWiki extracts supports batching (use chunks of 5 to stay within exlimit=20 safely)
    for i in range(0, len(missing), 5):
        chunk = missing[i : i + 5]
        q = urllib.parse.urlencode({
            "action": "query",
            "prop": "extracts",
            "explaintext": "1",
            "exsectionformat": "plain",
            "exlimit": str(len(chunk)),
            "variant": "zh-cn",
            "redirects": "1",
            "format": "json",
            "titles": "|".join(chunk),
        })
        raw = fetch_cached(
            f"https://zh.wikipedia.org/w/api.php?{q}",
            f"zhwiki_batch_{domain}_{i}_{'_'.join(chunk)}",
        )
        time.sleep(1.2)
        if not raw:
            continue
        try:
            obj = json.loads(raw)
            for page in obj.get("query", {}).get("pages", {}).values():
                title = page.get("title", domain)
                ext = page.get("extract", "")
                if ext:
                    out.append((title, ext))
        except Exception:
            pass
    return out


def clean_markdown_to_prose(md: str) -> str:
    """Strip Markdown links, images, raw URLs, HTML tags, and code fences into clean prose."""
    s = _CODE_FENCE_RE.sub("\n", md)
    s = _MD_IMG_RE.sub("", s)
    s = _MD_LINK_RE.sub(r"\1", s)
    s = _URL_RE.sub("", s)
    s = _INLINE_CODE_RE.sub(r"\1", s)
    s = re.sub(r"<[^>]+>", "", s)
    lines: List[str] = []
    for ln in s.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or ln.startswith(">") or ln.startswith("|") or ln.startswith("---"):
            continue
        ln = re.sub(r"^[\-\*\d\.]+\s+", "", ln)
        ln = ln.replace("**", "").replace("__", "").replace("“", "").replace("”", "")
        ln = _WS_RE.sub(" ", ln).strip()
        if len(ln) >= 12 and sum(1 for c in ln if is_han(c)) >= 8:
            lines.append(ln)
    return "\n".join(lines)


def clean_wiki_to_prose(text: str) -> str:
    text = _URL_RE.sub("", text)
    lines: List[str] = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("=") or len(ln) < 18:
            continue
        # Remove parenthetical Latin/IPA noise like (英语: ...)
        ln = re.sub(r"[（(][^）)]{0,80}[A-Za-z][^）)]{0,80}[）)]", "", ln)
        ln = _WS_RE.sub(" ", ln).strip()
        if sum(1 for c in ln if is_han(c)) >= 14:
            lines.append(ln)
    return "\n".join(lines)


def sanitize_context(ctx: str, max_chars: int = 512) -> str:
    s = _URL_RE.sub("", ctx)
    s = s.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = _WS_RE.sub(" ", s).strip()
    if len(s) > max_chars:
        s = s[-max_chars:]
    return s


def extract_clauses_with_context(
    paragraphs: List[str],
    domain: str,
    source_tag: str,
    min_han: int = 6,
    max_han: int = 24,
    min_ctx_han: int = 40,
) -> List[dict]:
    """Extract clean pure-Hanzi clauses paired with up to 512 chars of clean preceding context."""
    out: List[dict] = []
    history = ""
    for para in paragraphs:
        pos = 0
        for m in _SPLIT_CLAUSE_RE.finditer(para):
            seg = para[pos : m.start()].strip(" \"'“”‘’（）()《》【】")
            prefix_in_para = para[:pos]
            pos = m.end()
            if not seg or not _HAN_ONLY_RE.fullmatch(seg):
                continue
            if not (min_han <= len(seg) <= max_han):
                continue
            full_ctx = sanitize_context((history + " " + prefix_in_para).strip(), 512)
            han_in_ctx = sum(1 for c in full_ctx if is_han(c))
            if han_in_ctx >= min_ctx_han:
                out.append({
                    "domain": domain,
                    "source": source_tag,
                    "gold": seg,
                    "context": full_ctx,
                })
        # Also check paragraph tail
        tail = para[pos:].strip(" \"'“”‘’（）()《》【】")
        if tail and _HAN_ONLY_RE.fullmatch(tail) and (min_han <= len(tail) <= max_han):
            full_ctx = sanitize_context((history + " " + para[:pos]).strip(), 512)
            if sum(1 for c in full_ctx if is_han(c)) >= min_ctx_han:
                out.append({
                    "domain": domain,
                    "source": source_tag,
                    "gold": tail,
                    "context": full_ctx,
                })
        history = sanitize_context((history + " " + para).strip(), 600)
    return out


def collect_prose_pool() -> Dict[str, List[dict]]:
    by_domain: Dict[str, List[dict]] = {d: [] for d in list(WIKI_TOPICS.keys()) + ["daily_chat"]}

    print("[build_suites] Fetching fresh zh.wikipedia.org (zh-cn) prose across 5 domains...")
    for domain, titles in WIKI_TOPICS.items():
        for title, raw in fetch_wiki_domain_batch(domain, titles):
            cleaned = clean_wiki_to_prose(raw)
            paras = [p for p in cleaned.splitlines() if p.strip()]
            rows = extract_clauses_with_context(paras, domain, f"zhwiki:{title}")
            by_domain[domain].extend(rows)

    print("[build_suites] Fetching disjoint ruanyf/weekly issues (400..414)...")
    for num in RUANYF_ISSUES:
        url = f"https://raw.githubusercontent.com/ruanyf/weekly/master/docs/issue-{num}.md"
        raw = fetch_cached(url, f"ruanyf_issue_{num}")
        if not raw:
            continue
        cleaned = clean_markdown_to_prose(raw)
        paras = [p for p in cleaned.splitlines() if p.strip()]
        rows = extract_clauses_with_context(paras, "tech_dev", f"ruanyf:issue-{num}")
        by_domain["tech_dev"].extend(rows)

    print("[build_suites] Extracting original multi-turn daily_chat clauses...")
    for idx, turns in enumerate(DAILY_CHAT_DIALOGUES):
        rows = extract_clauses_with_context(
            turns, "daily_chat", f"orig_chat:{idx:02d}", min_han=5, max_han=26, min_ctx_han=25
        )
        by_domain["daily_chat"].extend(rows)

    # Deduplicate globally by gold text across all domains
    seen: set[str] = set()
    for d in by_domain:
        deduped = []
        for r in by_domain[d]:
            if r["gold"] not in seen:
                seen.add(r["gold"])
                deduped.append(r)
        by_domain[d] = deduped
        print(f"  domain {d:<16}: {len(deduped)} unique clean clauses")
    return by_domain


def write_jsonl(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build decoupled blind-core-v2 suites for ime-bench")
    ap.add_argument("--train-file", type=Path, action="append", default=[])
    ap.add_argument("--max-train-lines", type=int, default=0)
    args = ap.parse_args()

    SUITES_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    kb = KeyboardModel.load(BENCH_ROOT / "config/keyboard_qwerty.json")
    fuzzy_cfg = json.loads((BENCH_ROOT / "config/fuzzy_profiles.json").read_text(encoding="utf-8"))

    print("[build_suites] Initializing DualG2PVerifier (g2pW + pypinyin)...")
    g2p = DualG2PVerifier()
    g2p_stats = {
        "primary_model": "g2pW (BERT conditional-weighted-softmax, CPP ~99.08%)",
        "cross_check_model": "pypinyin (lexicon/rule)",
        "total_han_clauses_verified": 0,
        "total_han_chars_verified": 0,
        "dual_g2p_disagreements_adjudicated_to_g2pw": 0,
        "sample_disagreements": [],
    }

    def annotate_clauses(texts: List[str]) -> List[Optional[List[str]]]:
        res = g2p.batch_annotate_han(texts)
        out: List[Optional[List[str]]] = []
        for txt, r in zip(texts, res):
            if r is None:
                out.append(None)
                continue
            g2p_stats["total_han_clauses_verified"] += 1
            g2p_stats["total_han_chars_verified"] += len(txt)
            if r.disagreements:
                g2p_stats["dual_g2p_disagreements_adjudicated_to_g2pw"] += len(r.disagreements)
                if len(g2p_stats["sample_disagreements"]) < 25:
                    for idx, ch, ws, ps in r.disagreements[:2]:
                        g2p_stats["sample_disagreements"].append({
                            "text": txt,
                            "char": ch,
                            "pos": idx,
                            "g2pw": ws,
                            "pypinyin": ps,
                        })
            out.append(r.syllables)
        return out

    # =========================================================================
    # SUITE 1A: sem_ctx_minimal_pairs.jsonl
    # =========================================================================
    print("\n[build_suites] Building Suite 1A: sem_ctx_minimal_pairs...")
    raw_pairs = get_minimal_pairs()
    golds_a = [p[3] for p in raw_pairs]
    golds_b = [p[5] for p in raw_pairs]
    syls_a = annotate_clauses(golds_a)
    syls_b = annotate_clauses(golds_b)
    mp_rows: List[dict] = []
    skipped_mp = 0
    for idx, (cat, _hint, ctx_a, ga, ctx_b, gb) in enumerate(raw_pairs):
        sa, sb = syls_a[idx], syls_b[idx]
        if not sa or not sb:
            skipped_mp += 1
            continue
        inp_a, inp_b = "".join(sa), "".join(sb)
        if inp_a != inp_b or ga == gb:
            print(f"  [skip mp mismatch] {ga}({inp_a}) vs {gb}({inp_b})")
            skipped_mp += 1
            continue
        mp_rows.append({
            "id": f"mp_{len(mp_rows)+1:03d}",
            "category": cat,
            "input": inp_a,
            "syllables": sa,
            "a": {"gold": ga, "context": sanitize_context(ctx_a, 512)},
            "b": {"gold": gb, "context": sanitize_context(ctx_b, 512)},
        })
    write_jsonl(SUITES_DIR / "sem_ctx_minimal_pairs.jsonl", mp_rows)
    print(f"  -> sem_ctx_minimal_pairs: {len(mp_rows)} verified pairs ({len(mp_rows)*2} items, skipped={skipped_mp})")

    # =========================================================================
    # Collect multi-domain external prose pool & partition DISJOINTLY across
    # sem_ctx_long_cloze, robust_in, ux_sys, and person_safe anchors!
    # =========================================================================
    pool_by_dom = collect_prose_pool()
    for d in pool_by_dom:
        rng.shuffle(pool_by_dom[d])

    # Reserve 100/domain for sem_ctx_long_cloze (600 total, or max available for daily_chat)
    cloze_raw: List[dict] = []
    remainder_pool: List[dict] = []
    for d in ["tech_dev", "science_med", "finance_law", "news_policy", "literature_hist", "daily_chat"]:
        rows = pool_by_dom[d]
        take = min(100, len(rows))
        cloze_raw.extend(rows[:take])
        remainder_pool.extend(rows[take:])
    rng.shuffle(remainder_pool)

    # Annotate cloze_raw
    print("\n[build_suites] Building Suite 1B: sem_ctx_long_cloze...")
    cloze_syls = annotate_clauses([r["gold"] for r in cloze_raw])
    cloze_rows: List[dict] = []
    for r, syls in zip(cloze_raw, cloze_syls):
        if not syls:
            continue
        cloze_rows.append({
            "id": f"ctx_{len(cloze_rows)+1:04d}",
            "domain": r["domain"],
            "source": r["source"],
            "gold": r["gold"],
            "input": "".join(syls),
            "syllables": syls,
            "context": r["context"],
        })
    write_jsonl(SUITES_DIR / "sem_ctx_long_cloze.jsonl", cloze_rows)
    print(f"  -> sem_ctx_long_cloze: {len(cloze_rows)} clauses across 6 domains")

    # Annotate remainder pool once (exact size needed: 500 clean + 240 multi + 120 ortho + 370 person + 415 ux + buffer)
    print("\n[build_suites] Verifying G2P for disjoint robust_in / ux_sys / person_safe pool...")
    rem_slice = remainder_pool[:1750]
    rem_syls = annotate_clauses([r["gold"] for r in rem_slice])
    verified_rem: List[dict] = []
    for r, syls in zip(rem_slice, rem_syls):
        if not syls:
            continue
        verified_rem.append({
            "domain": r["domain"],
            "source": r["source"],
            "gold": r["gold"],
            "input": "".join(syls),
            "syllables": syls,
            "context": r["context"],
        })
    print(f"  -> verified disjoint prose pool: {len(verified_rem)} clauses")

    # =========================================================================
    # SUITE 2A: lex_open_entities.jsonl
    # =========================================================================
    print("\n[build_suites] Building Suite 2A: lex_open_entities...")
    ent_rows: List[dict] = []

    # Modern 2024-2026 entities in context sentences
    mod_syls = annotate_clauses([x[2] for x in MODERN_ENTITIES_2024_2026])
    for (subcat, target, sent, ctx), syls in zip(MODERN_ENTITIES_2024_2026, mod_syls):
        if not syls:
            continue
        ent_rows.append({
            "id": f"lex_mod_{len(ent_rows)+1:04d}",
            "subcat": subcat,
            "target": target,
            "gold": sent,
            "input": "".join(syls),
            "syllables": syls,
            "context": sanitize_context(ctx, 512),
        })

    # Idioms / chengyu
    id_syls = annotate_clauses([x[2] for x in IDIOMS_CHENGYU])
    for (subcat, target, sent), syls in zip(IDIOMS_CHENGYU, id_syls):
        if not syls:
            continue
        ent_rows.append({
            "id": f"lex_idiom_{len(ent_rows)+1:04d}",
            "subcat": subcat,
            "target": target,
            "gold": sent,
            "input": "".join(syls),
            "syllables": syls,
            "context": "",
        })

    # Rare GB18030 single characters (explicit verified readings)
    for ch, py, note in RARE_GB18030_CHARS:
        ent_rows.append({
            "id": f"lex_rare_{len(ent_rows)+1:04d}",
            "subcat": "rare_gb18030",
            "target": ch,
            "gold": ch,
            "input": py,
            "syllables": [py],
            "context": "",
            "note": note,
        })

    # Stratified 23-initial general lexicon words (all 23 initials equally covered!)
    for word, spaced_py in STRATIFIED_23_INITIALS:
        syls = spaced_py.split()
        ent_rows.append({
            "id": f"lex_s23_{len(ent_rows)+1:04d}",
            "subcat": "stratified_23_initials",
            "target": word,
            "gold": word,
            "input": "".join(syls),
            "syllables": syls,
            "initial_bucket": syls[0][0],
            "context": "",
        })
    write_jsonl(SUITES_DIR / "lex_open_entities.jsonl", ent_rows)
    print(f"  -> lex_open_entities: {len(ent_rows)} items")

    # =========================================================================
    # SUITE 2B: lex_open_mixed_alnum.jsonl (mixed OOV-EN + code/num/sym + pure_zh_guard)
    # =========================================================================
    print("\n[build_suites] Building Suite 2B: lex_open_mixed_alnum...")
    mixed_rows: List[dict] = []
    for subcat, gold, ctx in MIXED_ALNUM_CASES:
        res = g2p.annotate_mixed_sentence(gold)
        if res is None:
            print(f"  [warn] mixed G2P failed: {gold}")
            continue
        inp_lower, inp_native, dis = res
        if dis:
            g2p_stats["dual_g2p_disagreements_adjudicated_to_g2pw"] += len(dis)
        mixed_rows.append({
            "id": f"mix_{len(mixed_rows)+1:04d}",
            "subcat": subcat,
            "gold": gold,
            "input": inp_lower,
            "input_native": inp_native,
            "context": sanitize_context(ctx, 512),
        })

    guard_syls = annotate_clauses([x[1] for x in PURE_ZH_COLLISION_GUARDS])
    for (subcat, gold, ctx), syls in zip(PURE_ZH_COLLISION_GUARDS, guard_syls):
        if not syls:
            continue
        mixed_rows.append({
            "id": f"zhg_{len(mixed_rows)+1:04d}",
            "subcat": subcat,
            "gold": gold,
            "input": "".join(syls),
            "input_native": "".join(syls),
            "syllables": syls,
            "context": sanitize_context(ctx, 512),
        })
    write_jsonl(SUITES_DIR / "lex_open_mixed_alnum.jsonl", mixed_rows)
    print(f"  -> lex_open_mixed_alnum: {len(mixed_rows)} items")

    # =========================================================================
    # SUITE 3: robust_in (strictly disjoint slices from verified_rem!)
    # =========================================================================
    print("\n[build_suites] Building Suite 3: robust_in...")
    cursor = 0

    def take_rem(n: int, min_chars: int = 5, max_chars: int = 24) -> List[dict]:
        nonlocal cursor
        chosen: List[dict] = []
        while cursor < len(verified_rem) and len(chosen) < n:
            item = verified_rem[cursor]
            cursor += 1
            if min_chars <= len(item["gold"]) <= max_chars:
                chosen.append(item)
        return chosen

    # 3a. Clean Guard (500) + Single Typo (500 paired on same base clauses!)
    base_clean = take_rem(500, 6, 22)
    clean_guard_rows: List[dict] = []
    single_typo_rows: List[dict] = []
    for i, r in enumerate(base_clean):
        cid = f"rob_c_{i+1:04d}"
        clean_guard_rows.append({
            "id": cid,
            "domain": r["domain"],
            "gold": r["gold"],
            "input": r["input"],
            "syllables": r["syllables"],
            "context": r["context"],
        })
        t_res = sample_single_typo(r["syllables"], kb, rng)
        if t_res is not None:
            bad_inp, err_kind = t_res
            single_typo_rows.append({
                "id": f"rob_t1_{len(single_typo_rows)+1:04d}",
                "clean_id": cid,
                "domain": r["domain"],
                "error_kind": err_kind,
                "gold": r["gold"],
                "input": bad_inp,
                "clean_input": r["input"],
                "context": r["context"],
            })
    write_jsonl(SUITES_DIR / "robust_in_clean_guard.jsonl", clean_guard_rows)
    write_jsonl(SUITES_DIR / "robust_in_single_typo.jsonl", single_typo_rows)

    # 3b. Multi-Typo (2 errors per 10-20 char sentence, 200 items)
    base_multi = take_rem(240, 10, 22)
    multi_typo_rows: List[dict] = []
    for r in base_multi:
        if len(multi_typo_rows) >= 200:
            break
        m_res = sample_multi_typo(r["syllables"], kb, rng, n_errors=2)
        if m_res is not None:
            bad_inp, kinds = m_res
            multi_typo_rows.append({
                "id": f"rob_t2_{len(multi_typo_rows)+1:04d}",
                "domain": r["domain"],
                "error_kinds": kinds,
                "gold": r["gold"],
                "input": bad_inp,
                "clean_input": r["input"],
                "context": r["context"],
            })
    write_jsonl(SUITES_DIR / "robust_in_multi_typo.jsonl", multi_typo_rows)

    # 3c. Orthogonal 2x2x2 Cross-Product: {full, mixed_abbrev} x {none, southern_cn} x {clean, typo}
    # 120 base clauses x 8 cells = 960 items
    base_ortho = take_rem(120, 6, 18)
    ortho_rows: List[dict] = []
    for i, r in enumerate(base_ortho):
        syls = r["syllables"]
        for style in ("full", "mixed_abbrev"):
            for fuzzy_prof in ("none", "southern_cn"):
                for noise in ("clean", "typo"):
                    cur_syls = list(syls)
                    swaps = 0
                    if fuzzy_prof != "none":
                        cur_syls, swaps = apply_fuzzy_swap(cur_syls, fuzzy_cfg, fuzzy_prof, rng, swap_prob=0.5)
                    if style == "mixed_abbrev":
                        cur_syls = make_mixed_abbrev(cur_syls, rng, abbrev_ratio=0.40)
                    err_kind = "none"
                    if noise == "typo":
                        t_res = sample_single_typo(cur_syls, kb, rng)
                        if t_res is not None:
                            inp, err_kind = t_res
                        else:
                            inp = "".join(cur_syls)
                    else:
                        inp = "".join(cur_syls)
                    ortho_rows.append({
                        "id": f"rob_ox_{i+1:03d}_{style[0]}_{fuzzy_prof[0]}_{noise[0]}",
                        "base_idx": i,
                        "style": style,
                        "fuzzy_profile": fuzzy_prof,
                        "noise": noise,
                        "error_kind": err_kind,
                        "fuzzy_swaps": swaps,
                        "gold": r["gold"],
                        "input": inp,
                        "context": r["context"],
                    })
    write_jsonl(SUITES_DIR / "robust_in_orthogonal.jsonl", ortho_rows)

    # 3d. Held-Out Colloquialisms + Zero-Initial Seg + Clean Rare-Word Over-Correction Guards
    col_seg_rows: List[dict] = []
    for subcat, gold, inp, note in HELD_OUT_COLLOQUIAL:
        if note == "dummy":
            continue
        col_seg_rows.append({
            "id": f"rob_col_{len(col_seg_rows)+1:03d}",
            "subcat": subcat,
            "gold": gold,
            "input": inp,
            "context": "",
            "note": note,
        })
    for gold, inp_no, inp_yes in SEG_AMBIGUITY_PAIRS:
        col_seg_rows.append({
            "id": f"rob_seg0_{len(col_seg_rows)+1:03d}",
            "subcat": "seg_no_delim",
            "gold": gold,
            "input": inp_no,
            "context": "",
        })
        col_seg_rows.append({
            "id": f"rob_seg1_{len(col_seg_rows)+1:03d}",
            "subcat": "seg_with_delim",
            "gold": gold,
            "input": inp_yes,
            "context": "",
        })
    rare_guard_syls = annotate_clauses([x[0] for x in CLEAN_RARE_OVERCORRECTION_GUARDS])
    for (gold, ctx, note), syls in zip(CLEAN_RARE_OVERCORRECTION_GUARDS, rare_guard_syls):
        if not syls:
            continue
        col_seg_rows.append({
            "id": f"rob_rareg_{len(col_seg_rows)+1:03d}",
            "subcat": "clean_rare_overcorrection_guard",
            "gold": gold,
            "input": "".join(syls),
            "syllables": syls,
            "context": sanitize_context(ctx, 512),
            "note": note,
        })
    write_jsonl(SUITES_DIR / "robust_in_colloquial_seg.jsonl", col_seg_rows)
    print(
        f"  -> robust_in: clean_guard={len(clean_guard_rows)}, single_typo={len(single_typo_rows)}, "
        f"multi_typo={len(multi_typo_rows)}, ortho={len(ortho_rows)}, col_seg_rare={len(col_seg_rows)}"
    )

    # =========================================================================
    # SUITE 4: person_safe_scripts.json
    # =========================================================================
    print("\n[build_suites] Building Suite 4: person_safe_scripts...")
    os_texts = []
    for s in ONE_SHOT_SCENARIOS:
        os_texts.extend([s[2], s[3], s[5], s[7]])
    os_syls = annotate_clauses(os_texts)
    one_shot_out: List[dict] = []
    for idx, s in enumerate(ONE_SHOT_SCENARIOS):
        t_syls = os_syls[idx * 4 + 0]
        teach_syls = os_syls[idx * 4 + 1]
        p1_syls = os_syls[idx * 4 + 2]
        p10_syls = os_syls[idx * 4 + 3]
        if not (t_syls and teach_syls and p1_syls and p10_syls):
            continue
        one_shot_out.append({
            "id": s[0],
            "category": s[1],
            "oov_target": s[2],
            "oov_input": "".join(t_syls),
            "oov_syllables": t_syls,
            "teach_turn": {"gold": s[3], "input": "".join(teach_syls), "syllables": teach_syls, "context": ""},
            "probe_plus1": {"gold": s[5], "input": "".join(p1_syls), "context": sanitize_context(s[4], 512)},
            "probe_plus10": {"gold": s[7], "input": "".join(p10_syls), "context": sanitize_context(s[6], 512)},
        })

    filler_syls = annotate_clauses(FILLER_COMMITS)
    fillers_out = [
        {"gold": g, "input": "".join(sy), "syllables": sy}
        for g, sy in zip(FILLER_COMMITS, filler_syls)
        if sy
    ]

    f_texts = []
    for target, sent in FORGET_ITEMS:
        f_texts.extend([target, sent])
    f_syls = annotate_clauses(f_texts)
    forget_out: List[dict] = []
    for i, (target, sent) in enumerate(FORGET_ITEMS):
        ts, ss = f_syls[i * 2], f_syls[i * 2 + 1]
        if not (ts and ss):
            continue
        forget_out.append({
            "id": f"fg_{i+1:02d}",
            "action": "forget" if i < len(FORGET_ITEMS) // 2 else "retain",
            "oov_target": target,
            "oov_input": "".join(ts),
            "oov_syllables": ts,
            "teach_gold": sent,
            "teach_input": "".join(ss),
            "teach_syllables": ss,
        })

    cross_app_out = [
        {
            "id": cid,
            "app_a_bucket": bucket,
            "app_a_context": sanitize_context(ctx, 512),
            "input": inp,
            "app_a_biased_gold": biased,
        }
        for cid, bucket, ctx, inp, biased in CROSS_APP_NIL_CASES
    ]

    acc_out = [
        {
            "id": f"poll_{i+1:02d}",
            "wrong_gold": wg,
            "input": inp,
            "expected_clean": exp,
            "neutral_context": sanitize_context(ctx, 512),
        }
        for i, (wg, inp, exp, ctx) in enumerate(ACCIDENTAL_POLLUTION_CASES)
    ]

    clean_anchors = take_rem(120, 6, 20)
    sustained_commits = take_rem(250, 6, 22)
    person_doc = {
        "schema": "ime-bench-person-safe/1",
        "one_shot": one_shot_out,
        "fillers": fillers_out,
        "atomic_forget": forget_out,
        "cross_app_nil": cross_app_out,
        "anti_pollution": {
            "accidental_commits": acc_out,
            "clean_anchors": [
                {"id": f"anc_{i+1:03d}", "gold": r["gold"], "input": r["input"], "context": r["context"]}
                for i, r in enumerate(clean_anchors)
            ],
            "sustained_commits": [
                {"id": f"sus_{i+1:03d}", "gold": r["gold"], "input": r["input"], "context": r["context"]}
                for i, r in enumerate(sustained_commits)
            ],
        },
    }
    (SUITES_DIR / "person_safe_scripts.json").write_text(
        json.dumps(person_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"  -> person_safe: one_shot={len(one_shot_out)}, forget={len(forget_out)}, "
        f"cross_app_nil={len(cross_app_out)}, pollution={len(acc_out)}, anchors={len(clean_anchors)}"
    )

    # =========================================================================
    # SUITE 5: ux_sys_workload.jsonl
    # =========================================================================
    print("\n[build_suites] Building Suite 5: ux_sys_workload...")
    ux_rows: List[dict] = []

    # 5a. Steady clean interactive workload (~350 sentences, >=10,000 keys so p99 has >=100 samples)
    ux_clean = take_rem(350, 6, 24)
    for i, r in enumerate(ux_clean):
        # Mix 80% full pinyin + 20% mixed_abbrev for realistic interactive KSPC
        if i % 5 == 4:
            syls_mod = make_mixed_abbrev(r["syllables"], rng, abbrev_ratio=0.35)
            inp = "".join(syls_mod)
            style = "mixed_abbrev"
        else:
            inp = r["input"]
            style = "full"
        ux_rows.append({
            "id": f"ux_clean_{i+1:04d}",
            "bucket": "steady_clean",
            "style": style,
            "fuzzy_profile": "none",
            "gold": r["gold"],
            "input": inp,
            "context": r["context"],
        })

    # 5b. Worst-case tail workload (typos triggering rescue + southern fuzzy + short abbrev + adversarial)
    ux_tail_base = take_rem(65, 8, 22)
    for i, r in enumerate(ux_tail_base):
        if i < 35:
            t_res = sample_single_typo(r["syllables"], kb, rng)
            inp = t_res[0] if t_res else r["input"]
            tag = f"typo:{t_res[1]}" if t_res else "typo:none"
            fprof = "none"
        elif i < 55:
            fsyls, _ = apply_fuzzy_swap(r["syllables"], fuzzy_cfg, "southern_cn", rng, swap_prob=0.5)
            inp = "".join(fsyls)
            tag = "fuzzy_southern"
            fprof = "southern_cn"
        else:
            # 2-typo long input forcing heavy rescue
            m_res = sample_multi_typo(r["syllables"], kb, rng, n_errors=2)
            inp = m_res[0] if m_res else r["input"]
            tag = "multi_typo"
            fprof = "none"
        ux_rows.append({
            "id": f"ux_tail_{i+1:03d}",
            "bucket": "worst_tail",
            "style": tag,
            "fuzzy_profile": fprof,
            "gold": r["gold"],
            "input": inp,
            "context": r["context"],
        })

    # Short-abbrev wide rerank triggers & adversarial ambiguity storms
    adversarial_tail = [
        ("short_abbrev", "sjk", "数据库"),
        ("short_abbrev", "rgzn", "人工智能"),
        ("short_abbrev", "zgr", "中国人"),
        ("short_abbrev", "xnyq", "新能源汽车"),
        ("short_abbrev", "jsj", "计算机"),
        ("short_abbrev", "dm", "代码"),
        ("adversarial_ambiguity", "xian" * 8, ""),
        ("adversarial_ambiguity", "zhuang" * 6, ""),
        ("adversarial_ambiguity", "zgrmghg" * 4, ""),
        ("adversarial_long_typo", "womendouyaojianchizijidefangxiangbuguanyudaoshenmekunnan", ""),
        ("adversarial_long_typo", "womendouyaojinachizijidefangxiangbuguanyudaoshenmekunnan", ""),
        ("adversarial_long_typo", "zheshiyigechaoguoershigezidechangjuziyonglaiceshiweiyanchi", ""),
        ("adversarial_long_typo", "zheshiyigechaoguoerhsigezidechangjuziyonglaiceshiweiyanchi", ""),
        ("adversarial_ambiguity", "fangan" * 6, ""),
        ("adversarial_ambiguity", "a" * 30, ""),
    ]
    for j, (tag, inp, gold) in enumerate(adversarial_tail):
        ux_rows.append({
            "id": f"ux_adv_{j+1:03d}",
            "bucket": "worst_tail",
            "style": tag,
            "fuzzy_profile": "none",
            "gold": gold,
            "input": inp,
            "context": "",
        })

    # 5c. Focus-switch context prefill samples (clean 64-char and 256-char contexts)
    focus_pool = [r for r in cloze_rows if len(r["context"]) >= 256][:50]
    for i, r in enumerate(focus_pool):
        ux_rows.append({
            "id": f"ux_ctx_{i+1:03d}",
            "bucket": "focus_context",
            "context_64": r["context"][-64:],
            "context_256": r["context"][-256:],
            "gold": r["gold"],
            "input": r["input"],
        })
    write_jsonl(SUITES_DIR / "ux_sys_workload.jsonl", ux_rows)
    total_steady_keys = sum(len(r["input"]) for r in ux_rows if r["bucket"] == "steady_clean")
    print(f"  -> ux_sys_workload: {len(ux_rows)} items (steady_clean keys={total_steady_keys})")

    # =========================================================================
    # mac_native_500.json: Stratified 500-item ID manifest across Suites 1-4
    # =========================================================================
    mac_items: List[dict] = []
    # 60 minimal pairs (=120 items)
    for r in mp_rows[:60]:
        mac_items.append({"suite": "sem_ctx.minimal_pairs", "id": r["id"], "side": "a", "gold": r["a"]["gold"], "input": r["input"], "context": r["a"]["context"]})
        mac_items.append({"suite": "sem_ctx.minimal_pairs", "id": r["id"], "side": "b", "gold": r["b"]["gold"], "input": r["input"], "context": r["b"]["context"]})
    # 120 long-context cloze (20 per domain)
    for d in ["tech_dev", "science_med", "finance_law", "news_policy", "literature_hist", "daily_chat"]:
        sub = [r for r in cloze_rows if r["domain"] == d][:20]
        for r in sub:
            mac_items.append({"suite": "sem_ctx.long_cloze", "id": r["id"], "gold": r["gold"], "input": r["input"], "context": r["context"][-256:]})
    # 100 modern entities & idioms
    for r in ent_rows[:100]:
        mac_items.append({"suite": "lex_open.entities", "id": r["id"], "gold": r["gold"], "input": r["input"], "context": r["context"]})
    # 80 mixed-alnum & pure-ZH guard (50 mixed + 30 guard)
    mix_pos = [r for r in mixed_rows if r["subcat"] != "pure_zh_guard"][:50]
    mix_zhg = [r for r in mixed_rows if r["subcat"] == "pure_zh_guard"][:30]
    for r in mix_pos + mix_zhg:
        mac_items.append({"suite": "lex_open.mixed_alnum", "id": r["id"], "gold": r["gold"], "input": r["input"], "context": r["context"]})
    # 80 single-typo items
    for r in single_typo_rows[:80]:
        mac_items.append({"suite": "robust_in.single_typo", "id": r["id"], "gold": r["gold"], "input": r["input"], "context": r["context"]})
    mac_doc = {
        "schema": "ime-bench-mac-native/1",
        "count": len(mac_items),
        "description": "Stratified 500-item black-box subset for opt-in macOS Native Pinyin IME comparison.",
        "items": mac_items,
    }
    (SUITES_DIR / "mac_native_500.json").write_text(
        json.dumps(mac_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"  -> mac_native_500: {len(mac_items)} items")

    # =========================================================================
    # One-way decontamination & integrity audit -> suites/manifest_audit.json
    # =========================================================================
    print("\n[build_suites] Running one-way decontamination & SHA-256 audit...")
    audit = audit_suites(
        BENCH_ROOT / "suites.json",
        train_files=args.train_file,
        max_train_lines=args.max_train_lines,
        g2p_report=g2p_stats,
    )
    (SUITES_DIR / "manifest_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"  -> Wrote {SUITES_DIR / 'manifest_audit.json'}")
    print(
        f"  G2P summary: {g2p_stats['total_han_clauses_verified']} clauses, "
        f"{g2p_stats['total_han_chars_verified']} chars, "
        f"{g2p_stats['dual_g2p_disagreements_adjudicated_to_g2pw']} dual-G2P disagreements resolved via g2pW"
    )


if __name__ == "__main__":
    main()
