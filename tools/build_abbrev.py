"""Build the abbreviation suite: one clause pool, each clause typed six ways.

    uv run --with jieba==0.42.1 python3 tools/build_abbrev.py

Source: external/metasequoia/ctx_clause_full.tsv (upstream pinyin, real cursor context).
Word boundaries and word frequency come from jieba, independent of the engine lexicon.
Abbreviating a syllable means typing only its first letter.

Cells (a clause joins a cell only where the pattern changes its input):
  full          every syllable in full: the control
  one_syllable  one syllable abbreviated
  one_word      one common word abbreviated
  common_words  every common word abbreviated (needs two, and one full syllable left)
  word_tail     every multi-character word keeps its first syllable, abbreviates the rest
  initials      every syllable abbreviated (clauses of at most 6 characters)

"Common" = the 2,000 most frequent multi-character words in jieba's dictionary:
people abbreviate the words they type most and spell the rest out.

Clauses are split by id hash: 60% blind (scored by the runner, errors never read),
40% dev (errors may be read while tuning). Rows are ordered by the same hash, so any
prefix of a file is a random sample.
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import jieba

BENCH_ROOT = Path(__file__).resolve().parent.parent
SOURCE = BENCH_ROOT / "external/metasequoia/ctx_clause_full.tsv"
CELLS = ("full", "one_syllable", "one_word", "common_words", "word_tail", "initials")
COMMON_WORDS = 2000
INITIALS_MAX_CHARS = 6


def abbreviate(syllables: Sequence[str], mask: Sequence[bool]) -> str:
    return "".join(s[0] if m else s for s, m in zip(syllables, mask))


def word_spans(words: Sequence[str]) -> List[range]:
    spans, at = [], 0
    for w in words:
        spans.append(range(at, at + len(w)))
        at += len(w)
    return spans


def cell_inputs(syllables: List[str], words: List[str], common: set, rng: random.Random) -> Dict[str, str]:
    n = len(syllables)
    full = "".join(syllables)
    spans = word_spans(words)
    common_spans = [sp for w, sp in zip(words, spans) if w in common]

    def typed(indices) -> Optional[str]:
        chosen = set(indices)
        out = abbreviate(syllables, [i in chosen for i in range(n)])
        return out if out != full else None

    cells = {
        "one_syllable": typed([rng.choice([i for i, s in enumerate(syllables) if len(s) > 1])]),
        "one_word": typed(rng.choice(common_spans)) if common_spans else None,
        "common_words": (
            typed(i for sp in common_spans for i in sp)
            if len(common_spans) >= 2 and sum(len(sp) for sp in common_spans) < n
            else None
        ),
        "word_tail": typed(i for sp in spans for i in sp[1:]),
        "initials": typed(range(n)) if n <= INITIALS_MAX_CHARS else None,
    }
    return {"full": full, **{k: v for k, v in cells.items() if v}}


def main() -> None:
    jieba.setLogLevel(60)
    jieba.initialize()
    by_freq = sorted(
        (w for w, f in jieba.dt.FREQ.items() if f > 0 and len(w) >= 2),
        key=lambda w: (-jieba.dt.FREQ[w], w),
    )
    common = set(by_freq[:COMMON_WORDS])

    splits: Dict[str, List[dict]] = {"blind": [], "dev": []}
    for line in SOURCE.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        _, gold, _, context, tail = line.split("\t")
        cid, readings = tail.split("|")
        syllables = readings.split()
        assert len(syllables) == len(gold), cid
        digest = hashlib.sha256(cid.encode()).digest()
        row = {
            "order": digest.hex(),
            "id": cid,
            "gold": gold,
            "context": context,
            "inputs": cell_inputs(syllables, jieba.lcut(gold, HMM=False), common, random.Random(digest)),
        }
        splits["blind" if digest[0] % 5 < 3 else "dev"].append(row)

    for split, name in (("blind", "robust_in_abbrev.jsonl"), ("dev", "dev_abbrev.jsonl")):
        rows = sorted(splits[split], key=lambda r: r.pop("order"))
        path = BENCH_ROOT / "suites" / name
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(f"{path.name}: {len(rows)} clauses, per cell {({c: sum(c in r['inputs'] for r in rows) for c in CELLS})}")


if __name__ == "__main__":
    main()
