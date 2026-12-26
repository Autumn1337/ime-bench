"""On-demand fetcher and builder for external public_ext Chinese IME benchmarks.

Upstream sources & licenses (fetched directly from GitHub, not redistributed here):
1. metasequoiaime/chinese-ime-lm
   - eval/sentences-v1.tsv: 60 hand-written unambiguous gold sentences
   - eval/sentences-ctx-v1/sampled.jsonl.gz: PRC gov policy docs (Public Domain) +
     KdConv / CrossWOZ (Apache-2.0) / RiSAWOZ (MIT); 2,485 clauses + 2,471 words
     with real cursor context across full/initials/mixed input styles
   - eval/quanpin-words-v1.tsv: 25,119 full-pinyin words (Microsoft Windows-classic-samples, MIT)
2. gaboolic/rime-schema-compare (2026-08 ~ 2026-11 public articles & Zhihu hotlist)
   - data/corpus/public_articles_2026-11-{19,23,30}.txt (Ruan Yifeng Weekly)
   - data/corpus/zhihu_hotlist_2026-{08-30,11-18}.txt
   - Preserves rime-schema-compare sentence splitting and >=5 Hanzi filtering with real
     document context; annotated via pypinyin (with standard IME fixes such as 嗯 -> en).

Usage:
  uv run --with pypinyin python3 external/fetch_and_build.py
"""

from __future__ import annotations

import collections
import gzip
import hashlib
import json
import re
import urllib.request
from pathlib import Path
from typing import List, Tuple

from pypinyin import Style, lazy_pinyin

ROOT = Path(__file__).resolve().parent
META_DIR = ROOT / "metasequoia"
MODERN_DIR = ROOT / "modern"
RAW_CACHE = ROOT / ".cache"

OPEN_CQ = "\u201c"
CLOSE_CQ = "\u201d"
QUOTE_EDGE_RE = re.compile(r'^[\s"“”‘’]+|[\s"“”‘’]+$')
DUNHAO_OR_SHUMINGHAO_RE = re.compile(r"[、]|《|》")
HANZI_ONLY_RE = re.compile(r"^[\u4e00-\u9fff]+$")
MIN_EVAL_HANZI_CHARS = 5

# 仅修正 pypinyin 对极少数口语叹词输出非输入法标准单字母音节（如 嗯→n）的情况
IME_CHAR_SYLLABLE_FIX = {
    "嗯": "en",
    "呣": "mu",
    "呒": "mu",
    "嘸": "mu",
    "唔": "wu",
}


def fetch(repo: str, branch: str, path: str) -> bytes:
    RAW_CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{repo}/{branch}/{path}".encode()).hexdigest()[:16]
    cache = RAW_CACHE / f"{key}_{Path(path).name}"
    if cache.exists():
        return cache.read_bytes()
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{path}"
    req = urllib.request.Request(url, headers={"User-Agent": "ime-eval-v1-builder"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    cache.write_bytes(data)
    return data


def sanitize_context(ctx: str, max_chars: int = 128) -> str:
    """保留真实标点与换行（归一化为空格，使引擎 Encoder::context 识别为分隔符），禁止含制表符。"""
    s = ctx.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    if len(s) > max_chars:
        s = s[-max_chars:]
    return s


def to_ime_syllables(hanzi: str) -> List[str]:
    syls = lazy_pinyin(hanzi, style=Style.NORMAL, errors="ignore")
    if len(syls) != len(hanzi):
        return []
    out: List[str] = []
    for ch, s in zip(hanzi, syls):
        s = s.lower()
        if ch in IME_CHAR_SYLLABLE_FIX and s in ("n", "ng", "m", "hm", "hng"):
            s = IME_CHAR_SYLLABLE_FIX[ch]
        if not s.isascii() or not s.isalpha():
            return []
        out.append(s)
    return out


def is_decimal_dot(s: str, i: int) -> bool:
    return 0 < i < len(s) - 1 and s[i] == "." and s[i - 1].isdigit() and s[i + 1].isdigit()


def split_line_with_spans(line: str) -> List[Tuple[str, int, int]]:
    """与 rime-schema-compare/text_pipeline.py 严格一致的分句逻辑，同时返回在原行中的起止下标以提取真实前文。"""
    if not line:
        return []
    n = len(line)
    parts: List[Tuple[str, int, int]] = []
    start = 0
    depth = 0
    i = 0

    def emit_before(end_idx: int) -> None:
        nonlocal start
        raw_seg = line[start:end_idx]
        seg = raw_seg.strip()
        if seg:
            seg = QUOTE_EDGE_RE.sub("", seg).strip()
            if seg:
                parts.append((seg, start, end_idx))
        start = end_idx + 1

    while i < n:
        c = line[i]
        if depth == 0 and c in "：:" and i + 1 < n and line[i + 1] == OPEN_CQ:
            emit_before(i)
            j = i + 2
            while j < n and line[j].isspace():
                j += 1
            start = j
            depth = 1
            i = j
            continue
        if c == OPEN_CQ:
            if depth == 0:
                emit_before(i)
                depth = 1
            else:
                depth += 1
                start = i + 1
            i += 1
            continue
        if c == CLOSE_CQ:
            emit_before(i)
            depth = max(0, depth - 1)
            i += 1
            continue
        if c in "，,。" or (c == "." and not is_decimal_dot(line, i)):
            emit_before(i)
        i += 1

    tail = line[start:].strip()
    if tail:
        tail = QUOTE_EDGE_RE.sub("", tail).strip()
        if tail:
            parts.append((tail, start, n))
    return parts


def extract_modern_corpus(
    text: str,
    domain: str,
    dedupe: bool = False,
) -> List[Tuple[str, str, str, str, str]]:
    """提取 (domain, gold, continuous_pinyin, spaced_syllables, context)。"""
    out: List[Tuple[str, str, str, str, str]] = []
    seen = set()
    doc_hist = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # 知乎热榜以“链接：https://...”分隔不同问题，切换问题时清空文档前文
        if line.startswith("链接：http") or line.startswith("# "):
            doc_hist = ""
            if line.startswith("链接：http"):
                continue
        for seg, s_idx, _e_idx in split_line_with_spans(line):
            if DUNHAO_OR_SHUMINGHAO_RE.search(seg):
                continue
            if not HANZI_ONLY_RE.fullmatch(seg) or len(seg) < MIN_EVAL_HANZI_CHARS:
                continue
            if dedupe and seg in seen:
                continue
            syls = to_ime_syllables(seg)
            if not syls:
                continue
            prefix_in_line = line[:s_idx]
            ctx_raw = (doc_hist + " " + prefix_in_line).strip() if doc_hist else prefix_in_line
            ctx = sanitize_context(ctx_raw, 128)
            seen.add(seg)
            out.append((domain, seg, "".join(syls), " ".join(syls), ctx))
        doc_hist = (doc_hist + " " + line)[-160:]
    return out


def build_metasequoia() -> dict:
    META_DIR.mkdir(parents=True, exist_ok=True)
    stats = {}

    # 1. sentences-v1.tsv (60 hand-written unambiguous gold sentences)
    s60 = fetch("metasequoiaime/chinese-ime-lm", "main", "eval/sentences-v1.tsv").decode("utf-8")
    rows60 = []
    for line in s60.splitlines():
        if not line or line.startswith("#") or line.startswith("id\t"):
            continue
        f = line.split("\t")
        if len(f) >= 5:
            cid, inp, gold, _syls, tags = f[0], f[1], f[2], f[3], f[4]
            rows60.append((tags, gold, inp, "", cid))
    with open(META_DIR / "sentences_v1.tsv", "w", encoding="utf-8") as w:
        w.write("# tag\tgold\tinput\tcontext\tid\n")
        for r in rows60:
            w.write("\t".join(r) + "\n")
    stats["sentences_v1"] = len(rows60)

    # 2. quanpin-words-v1.tsv (25,119 MIT lexicon words)
    qw = fetch("metasequoiaime/chinese-ime-lm", "main", "eval/quanpin-words-v1.tsv").decode("utf-8")
    rows_qw = []
    for line in qw.splitlines():
        if not line or line.startswith("#") or line.startswith("id\t"):
            continue
        f = line.split("\t")
        if len(f) >= 3:
            rows_qw.append(("word", f[2], f[1], "", f[0]))
    with open(META_DIR / "quanpin_words.tsv", "w", encoding="utf-8") as w:
        w.write("# domain\tgold\tinput\tcontext\tid\n")
        for r in rows_qw:
            w.write("\t".join(r) + "\n")
    stats["quanpin_words"] = len(rows_qw)

    # 3. sentences-ctx-v1/sampled.jsonl.gz (14,868 records: clause/word x full/initials/mixed)
    raw_gz = fetch("metasequoiaime/chinese-ime-lm", "main", "eval/sentences-ctx-v1/sampled.jsonl.gz")
    buckets: dict[tuple[str, str], list[tuple[str, str, str, str, str]]] = collections.defaultdict(list)
    bad_chars = 0
    for line in gzip.decompress(raw_gz).decode("utf-8").splitlines():
        obj = json.loads(line)
        inp = obj["input"].lower()
        # 过滤非法字符并做输入规范校验
        if not inp or not all(("a" <= c <= "z") or c == "'" for c in inp):
            bad_chars += 1
            continue
        level = obj["level"]
        style = obj["style"]
        src = obj["source"]
        gold = obj["gold"]
        ctx = sanitize_context(obj.get("context", ""), 128)
        cid = obj["id"]
        # 为全拼附上空格分音节 readings（便于独立扰动/统计），其余保存原 input
        readings = " ".join(obj.get("readings", []))
        buckets[(level, style)].append((src, gold, inp, ctx, f"{cid}|{readings}"))

    for (level, style), items in sorted(buckets.items()):
        fname = f"ctx_{level}_{style}.tsv"
        with open(META_DIR / fname, "w", encoding="utf-8") as w:
            w.write("# source\tgold\tinput\tcontext\tid|readings\n")
            for r in items:
                w.write("\t".join(r) + "\n")
        stats[fname] = len(items)
    stats["ctx_skipped_non_ascii"] = bad_chars
    return stats


def build_modern() -> dict:
    MODERN_DIR.mkdir(parents=True, exist_ok=True)
    stats = {}

    # 1. 严格复刻 rime-schema-compare 2026-11-30（176句）单期基准（不去重，严格对表）
    w30_txt = fetch("gaboolic/rime-schema-compare", "main", "data/corpus/public_articles_2026-11-30.txt").decode("utf-8")
    w30 = extract_modern_corpus(w30_txt, "weekly30", dedupe=False)
    with open(MODERN_DIR / "weekly_2026_11_30.tsv", "w", encoding="utf-8") as w:
        w.write("# domain\tgold\tinput\tcontext\tsyllables\n")
        for dom, gold, inp, syls, ctx in w30:
            w.write(f"{dom}\t{gold}\t{inp}\t{ctx}\t{syls}\n")
    stats["weekly_2026_11_30"] = len(w30)

    # 2. 合并三期《科技爱好者周刊》(2026-11-19 / 23 / 30)，跨期去重
    weekly_all = []
    seen_w = set()
    for dt in ["2026-11-19", "2026-11-23", "2026-11-30"]:
        txt = fetch("gaboolic/rime-schema-compare", "main", f"data/corpus/public_articles_{dt}.txt").decode("utf-8")
        for row in extract_modern_corpus(txt, "weekly", dedupe=True):
            if row[1] not in seen_w:
                seen_w.add(row[1])
                weekly_all.append(row)
    with open(MODERN_DIR / "weekly_2026_11.tsv", "w", encoding="utf-8") as w:
        w.write("# domain\tgold\tinput\tcontext\tsyllables\n")
        for dom, gold, inp, syls, ctx in weekly_all:
            w.write(f"{dom}\t{gold}\t{inp}\t{ctx}\t{syls}\n")
    stats["weekly_2026_11_merged"] = len(weekly_all)

    # 3. 合并两期知乎热榜 (2026-08-30 / 2026-11-18)，跨期去重
    zhihu_all = []
    seen_z = set()
    for dt in ["2026-08-30", "2026-11-18"]:
        txt = fetch("gaboolic/rime-schema-compare", "main", f"data/corpus/zhihu_hotlist_{dt}.txt").decode("utf-8")
        for row in extract_modern_corpus(txt, "zhihu", dedupe=True):
            if row[1] not in seen_z:
                seen_z.add(row[1])
                zhihu_all.append(row)
    with open(MODERN_DIR / "zhihu_2026.tsv", "w", encoding="utf-8") as w:
        w.write("# domain\tgold\tinput\tcontext\tsyllables\n")
        for dom, gold, inp, syls, ctx in zhihu_all:
            w.write(f"{dom}\t{gold}\t{inp}\t{ctx}\t{syls}\n")
    stats["zhihu_2026_merged"] = len(zhihu_all)

    return stats


def main() -> None:
    print("构建 metasequoia 外部基准...")
    ms = build_metasequoia()
    for k, v in ms.items():
        print(f"  {k}: {v}")

    print("\n构建 modern (rime-schema-compare 2026) 外部基准...")
    md = build_modern()
    for k, v in md.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
