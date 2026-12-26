"""Score an engine on the public rime-schema-compare leaderboard, under the leaderboard's own rules.

    uv run --with pypinyin python3 tools/public_board.py \
      --adapter-cmd "./bin/rime_adapter --user-dir /path/to/user --shared-dir /path/to/shared --schema rime_ice" \
      --name my_ime

We compare the engine's first candidate without context or personal memory to the scores published by
github.com/gaboolic/rime-schema-compare. Both strings are normalized before comparison.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shlex
import sys
from pathlib import Path

from pypinyin import Style, lazy_pinyin

BENCH_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(BENCH_ROOT), str(BENCH_ROOT / "external")]

import fetch_and_build as corpus  # noqa: E402
import runner  # noqa: E402

REPO, COMMIT = "gaboolic/rime-schema-compare", "e4ef0960344a5e3221b55fa9ae5c975d391fd234"
WEEKLY = {d: f"data/corpus/public_articles_{d}.txt" for d in ("2026-12-07", "2026-11-30", "2026-11-23", "2026-11-19")}
ZHIHU = {d: f"data/corpus/zhihu_hotlist_{d}.txt" for d in ("2026-11-18", "2026-08-30")}
# The only board with commercial IMEs; its corpora are no longer in the repo, but this file lists every sentence and its keys.
DESKTOP_SENTENCES = "report/other/benchmark_wechat_pinyin_all_corpus_20260426T021122Z_long_by_sentence.csv"
DESKTOP_REPORTS = ("report/other_latest.md", "report/2026-04-25.md")
FOLD = str.maketrans("她它地得", "他他的的")
SCORE_RE = re.compile(r"\[(\w+)\]\s+句子正确率: ([\d.]+)%\s+\((\d+)/(\d+) ")


def fold(s: str) -> str:
    return s.strip().replace("其它", "其他").translate(FOLD)


def fetch(path: str) -> str:
    return corpus.fetch(REPO, COMMIT, path).decode("utf-8-sig")


def sentences(text: str) -> list[tuple[str, str]]:
    segs = [s for line in text.splitlines() for s, _, _ in corpus.split_line_with_spans(line.strip())]
    keep = [s for s in segs if len(s) >= corpus.MIN_EVAL_HANZI_CHARS and corpus.HANZI_ONLY_RE.match(s)]
    return [(s, "".join(lazy_pinyin(s, style=Style.NORMAL, errors="ignore")).lower()) for s in dict.fromkeys(keep)]


def published(report: str, n: int) -> dict[str, float]:
    """Overall score of every entrant. Per-corpus sections repeat the names later, so the first one wins."""
    scores: dict[str, float] = {}
    for name, _, hit, total in SCORE_RE.findall(report):
        if int(total) == n:
            scores.setdefault(name, int(hit) / n)
    return scores


def score(clients: list[runner.EngineClient], rows: list[tuple[str, str]]) -> dict[str, float]:
    caps = clients[0].capabilities
    queries = [(keys, "", 1, []) for _, keys in rows]
    cands = runner.eval_stateless_batch(clients, queries, caps.get("context", False), caps.get("fuzzy", False))
    pairs = [(fold(c[0]) if c else "", fold(gold)) for c, (gold, _) in zip(cands, rows)]
    hit = sum(pred == want for pred, want in pairs)
    edits = sum(runner.levenshtein(pred, want) for pred, want in pairs)
    return {"n": len(rows), "hit": hit, "sentence": hit / len(rows), "char": 1 - edits / sum(len(want) for _, want in pairs)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--adapter-cmd", required=True)
    ap.add_argument("--name", default="engine")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 6)
    ap.add_argument("--fast-dev", action="store_true", help="Single-shot batch decode for rapid dev loops (skips per-key verify)")
    ap.add_argument("--out", type=Path, help="Write <out>.json and <out>.md")
    args = ap.parse_args()

    desktop = [(r["gold"], r["input"]) for r in csv.DictReader(io.StringIO(fetch(DESKTOP_SENTENCES)))]
    boards = [(f"weekly {d}", sentences(fetch(p)), [f"report/{d}.md"]) for d, p in WEEKLY.items()]
    boards += [(f"zhihu {d}", sentences(fetch(p)), [f"report/{d}.md"]) for d, p in ZHIHU.items()]
    boards.append(("desktop 2026-04", desktop, list(DESKTOP_REPORTS)))

    env = runner.worker_env(args.workers)
    clients = [runner.EngineClient(shlex.split(args.adapter_cmd), env=env, fast_stateless=args.fast_dev) for _ in range(args.workers)]
    out, md = {}, [
        f"# Public leaderboard — {args.name}", "",
        f"Self-test against [published scores](https://github.com/{REPO}/tree/{COMMIT}). "
        "First candidate only, without context or user memory. Sentence and character accuracy "
        "ignore surrounding spaces and treat 他/她/它, 的/地/得 and 其它/其他 as equivalent within each group.", "",
    ]
    try:
        for title, rows, reports in boards:
            rivals = {k: v for r in reports for k, v in published(fetch(r), len(rows)).items()}
            if not rivals:
                sys.exit(f"{title}: our {len(rows)} sentences match no published total; the splitting rules have drifted")
            ours = score(clients, rows)
            rank = 1 + sum(v > ours["sentence"] for v in rivals.values())
            out[title] = {**ours, "rank": rank, "entrants": len(rivals) + 1, "rivals": rivals}
            table = sorted([(args.name, ours["sentence"]), *rivals.items()], key=lambda kv: -kv[1])
            position = "joint rank" if ours["sentence"] in rivals.values() else "rank"
            md += [f"## {title} — {position} {rank} of {len(table)} (n={len(rows)}, char accuracy {ours['char']:.2%})", "", "| Entrant | Sentence accuracy |", "|---|---:|"]
            md += [f"| **{k}** | **{v:.2%}** |" if k == args.name else f"| `{k}` | {v:.2%} |" for k, v in table] + [""]
            print(f"{title:<18} n={len(rows):<5} {args.name} {ours['sentence']:.2%}  {position} {rank}/{len(table)}  best rival {max(rivals, key=rivals.get)} {max(rivals.values()):.2%}")
    finally:
        for c in clients:
            c.close()
    if args.out:
        args.out.with_suffix(".json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        args.out.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")


if __name__ == "__main__":
    main()
