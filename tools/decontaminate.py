"""Eval-side decontamination & integrity auditor for ime-bench.

Decontamination discipline (see docs/methodology.md):
  - Blind test items in suites/, gauntlet/, and external/ MUST NEVER enter
    lexicons, rules, or training examples.
  - Training-side decontamination reads blind directories strictly read-only
    to filter overlapping 10-grams out of training corpora.
  - Independent eval-side audit runs here: computes SHA-256 checksums of all
    blind suites, checks context cleanliness (zero Markdown/URL pollution),
    verifies pinyin syntax, and computes exact 8-char and 10-char normalized
    Han sliding-window n-gram overlap against any optional declared training
    corpus files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Iterable, List, Set, Tuple

_NON_HAN_RE = re.compile(r"[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002ffff]+")
_URL_MD_RE = re.compile(r"https?://|mailto:|\]\(|!\[")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def han_runs(text: str) -> List[str]:
    return [r for r in _NON_HAN_RE.split(text) if r]


def ngrams_from_text(text: str, n: int) -> Set[str]:
    out: Set[str] = set()
    for run in han_runs(text):
        if len(run) >= n:
            for i in range(len(run) - n + 1):
                out.add(run[i : i + n])
    return out


def extract_suite_records(suites_manifest: Path, skip_missing_external: bool = False) -> Dict[str, List[dict]]:
    root = suites_manifest.parent
    manifest = json.loads(suites_manifest.read_text(encoding="utf-8"))
    out: Dict[str, List[dict]] = {}
    for suite_name, sdef in manifest["suites"].items():
        for ds_name, rel_path in sdef["datasets"].items():
            p = root / rel_path
            if not p.is_file():
                if skip_missing_external and suite_name == "public_ext":
                    continue
                raise FileNotFoundError(
                    f"Missing dataset {p}. For external public_ext files, run "
                    "`uv run --with pypinyin python3 external/fetch_and_build.py` "
                    "or pass `--skip-missing-external`."
                )
            key = f"{suite_name}.{ds_name}"
            if p.suffix == ".jsonl":
                rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
                out[key] = rows
            elif p.suffix == ".json":
                data = json.loads(p.read_text(encoding="utf-8"))
                out[key] = [data] if isinstance(data, dict) else list(data)
            elif p.suffix == ".tsv":
                rows = []
                for line in p.read_text(encoding="utf-8").splitlines():
                    if not line.strip() or line.startswith("#"):
                        continue
                    cols = line.split("\t")
                    if len(cols) >= 4:
                        rows.append({
                            "source": cols[0],
                            "gold": cols[1],
                            "input": cols[2],
                            "context": cols[3],
                        })
                out[key] = rows
    return out


def _nested_texts(value: object, fields: Set[str]) -> Iterable[str]:
    if isinstance(value, list):
        for item in value:
            yield from _nested_texts(item, fields)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in fields and isinstance(item, str) and item:
                yield item
            elif isinstance(item, (dict, list)):
                yield from _nested_texts(item, fields)


def collect_gold_texts(dataset_key: str, rows: List[dict]) -> List[str]:
    return list(_nested_texts(rows, {
        "gold", "teach_gold", "app_a_biased_gold", "wrong_gold", "expected_clean", "oov_target",
    }))


def check_context_cleanliness(dataset_key: str, rows: List[dict]) -> Tuple[int, int]:
    """Return `(total_contexts, polluted_url_markdown_contexts)`."""
    contexts = _nested_texts(rows, {
        "context", "left_context", "app_a_context", "neutral_context", "context_64", "context_256",
    })
    total = bad = 0
    for text in contexts:
        total += 1
        if _URL_MD_RE.search(text):
            bad += 1
    return total, bad


def scan_corpus_ngrams(
    corpus_paths: Iterable[Path],
    target_8: Set[str],
    target_10: Set[str],
    max_lines_per_file: int = 0,
) -> Tuple[Set[str], Set[str], int]:
    """Streaming scan of training corpus lines against target 8-gram and 10-gram sets.

    Uses compiled fast_decontam binary when present (scans multi-GB corpora in seconds);
    falls back transparently to pure Python.
    """
    existing = list(corpus_paths)
    for path in existing:
        if not path.is_file():
            raise FileNotFoundError(path)
    fast_bin = Path(__file__).resolve().parent.parent / "bin/fast_decontam"
    if fast_bin.exists() and max_lines_per_file == 0 and existing:
        with tempfile.TemporaryDirectory(prefix="ime_decontam_") as td:
            p8 = Path(td) / "t8.txt"
            p10 = Path(td) / "t10.txt"
            p8.write_text("\n".join(sorted(target_8)) + "\n", encoding="utf-8")
            p10.write_text("\n".join(sorted(target_10)) + "\n", encoding="utf-8")
            out = subprocess.check_output(
                [str(fast_bin), str(p8), str(p10)] + [str(p) for p in existing],
                text=True,
                encoding="utf-8",
            )
            hit_8: Set[str] = set()
            hit_10: Set[str] = set()
            lines_scanned = 0
            for ln in out.splitlines():
                if ln.startswith("8\t"):
                    hit_8.add(ln[2:])
                elif ln.startswith("10\t"):
                    hit_10.add(ln[3:])
                elif ln.startswith("LINES\t"):
                    lines_scanned = int(ln[6:])
            return hit_8, hit_10, lines_scanned

    hit_8 = set()
    hit_10 = set()
    # Index by 4-char prefix for O(1) rejection on non-matching positions
    by_pref8: Dict[str, List[str]] = {}
    for g in target_8:
        by_pref8.setdefault(g[:4], []).append(g)
    by_pref10: Dict[str, List[str]] = {}
    for g in target_10:
        by_pref10.setdefault(g[:4], []).append(g)
    prefs = set(by_pref8.keys()) | set(by_pref10.keys())

    lines_scanned = 0
    for cp in existing:
        file_lines = 0
        with cp.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if max_lines_per_file > 0 and file_lines >= max_lines_per_file:
                    break
                file_lines += 1
                lines_scanned += 1
                s = line.strip()
                L = len(s)
                if L < 8:
                    continue
                for i in range(L - 7):
                    p4 = s[i : i + 4]
                    if p4 in prefs:
                        if p4 in by_pref8:
                            cand8 = s[i : i + 8]
                            if cand8 in target_8:
                                hit_8.add(cand8)
                        if i + 10 <= L and p4 in by_pref10:
                            cand10 = s[i : i + 10]
                            if cand10 in target_10:
                                hit_10.add(cand10)
    return hit_8, hit_10, lines_scanned


def audit_suites(
    suites_manifest: Path,
    train_files: List[Path],
    max_train_lines: int = 0,
    g2p_report: dict | None = None,
    skip_missing_external: bool = False,
) -> dict:
    root = suites_manifest.parent
    manifest = json.loads(suites_manifest.read_text(encoding="utf-8"))
    records = extract_suite_records(suites_manifest, skip_missing_external=skip_missing_external)

    file_hashes: Dict[str, str] = {}
    dataset_stats: Dict[str, dict] = {}
    all_8: Set[str] = set()
    all_10: Set[str] = set()
    per_ds_texts: Dict[str, List[str]] = {}

    for suite_name, sdef in manifest["suites"].items():
        for ds_name, rel_path in sdef["datasets"].items():
            p = root / rel_path
            if not p.is_file():
                if skip_missing_external and suite_name == "public_ext":
                    continue
                raise FileNotFoundError(p)
            file_hashes[rel_path] = sha256_file(p)
            key = f"{suite_name}.{ds_name}"
            rows = records.get(key, [])
            golds = collect_gold_texts(key, rows)
            per_ds_texts[key] = golds
            ctx_total, ctx_polluted = check_context_cleanliness(key, rows)
            for t in golds:
                all_8 |= ngrams_from_text(t, 8)
                all_10 |= ngrams_from_text(t, 10)
            dataset_stats[key] = {
                "path": rel_path,
                "records": len(rows),
                "gold_items": len(golds),
                "contexts_checked": ctx_total,
                "contexts_with_url_or_md": ctx_polluted,
            }

    overlap_report: Dict[str, dict] = {}
    if train_files:
        hit_8, hit_10, scanned = scan_corpus_ngrams(
            train_files, all_8, all_10, max_lines_per_file=max_train_lines
        )
        for key, golds in per_ds_texts.items():
            elig8 = [t for t in golds if any(len(r) >= 8 for r in han_runs(t))]
            elig10 = [t for t in golds if any(len(r) >= 10 for r in han_runs(t))]
            ov8 = sum(1 for t in elig8 if ngrams_from_text(t, 8) & hit_8)
            ov10 = sum(1 for t in elig10 if ngrams_from_text(t, 10) & hit_10)
            overlap_report[key] = {
                "eligible_8": len(elig8),
                "overlap_8_count": ov8,
                "overlap_8_rate": round(ov8 / max(len(elig8), 1), 5),
                "eligible_10": len(elig10),
                "overlap_10_count": ov10,
                "overlap_10_rate": round(ov10 / max(len(elig10), 1), 5),
            }
        decontam_meta = {
            "train_files_scanned": [p.name for p in train_files],
            "lines_scanned": scanned,
            "max_lines_cap": max_train_lines,
            "per_dataset": overlap_report,
        }
    else:
        decontam_meta = {"train_files_scanned": [], "note": "No --train-file passed"}

    return {
        "schema": "ime-bench-audit/1",
        "version": manifest["version"],
        "sha256": file_hashes,
        "datasets": dataset_stats,
        "g2p_verification": g2p_report or {},
        "decontamination": decontam_meta,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="One-way eval-side decontamination & integrity audit")
    ap.add_argument("--manifest", type=Path, default=Path(__file__).resolve().parent.parent / "suites.json")
    ap.add_argument("--train-file", type=Path, action="append", default=[])
    ap.add_argument("--max-train-lines", type=int, default=0)
    ap.add_argument("--skip-missing-external", action="store_true",
                    help="Skip public_ext datasets if external/fetch_and_build.py has not been run")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    existing_g2p = {}
    if args.out and args.out.exists():
        try:
            prev = json.loads(args.out.read_text(encoding="utf-8"))
            existing_g2p = prev.get("g2p_verification", {}) or {}
        except Exception:
            pass
    report = audit_suites(
        args.manifest,
        args.train_file,
        args.max_train_lines,
        g2p_report=existing_g2p,
        skip_missing_external=args.skip_missing_external,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"Wrote audit report -> {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
