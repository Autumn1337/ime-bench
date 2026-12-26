"""Standalone independent keystroke typo, abbreviation, and fuzzy generator.

Strictly decoupled from engine/src/spelling.rs and engine/src/rescue.rs:
all keyboard geometry, opposite-hand mirrors, cognitive phonetic rules, and
empirical error weights are loaded declaratively from config/keyboard_qwerty.json
and config/fuzzy_profiles.json.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class KeyboardModel:
    coords: Dict[str, Tuple[int, float]]
    mirrors: Dict[str, str]
    row_neighbors: Dict[str, List[str]]
    col_diag_neighbors: Dict[str, List[str]]
    all_neighbors: Dict[str, List[str]]
    single_error_weights: Dict[str, float]
    cognitive_rules: List[dict]

    @classmethod
    def load(cls, path: Path) -> "KeyboardModel":
        raw = json.loads(path.read_text(encoding="utf-8"))
        radius_sq = float(raw["neighbor_radius_sq"])
        coords: Dict[str, Tuple[int, float]] = {}
        mirrors: Dict[str, str] = {}
        for k, meta in raw["keys"].items():
            coords[k] = (int(meta["row"]), float(meta["col"]))
            mirrors[k] = str(meta["mirror"])

        row_nb: Dict[str, List[str]] = {}
        col_diag_nb: Dict[str, List[str]] = {}
        all_nb: Dict[str, List[str]] = {}
        keys = sorted(coords.keys())
        for a in keys:
            ra, ca = coords[a]
            rlist: List[str] = []
            cdlist: List[str] = []
            alist: List[str] = []
            for b in keys:
                if a == b:
                    continue
                rb, cb = coords[b]
                d2 = (ra - rb) ** 2 + (ca - cb) ** 2
                if d2 <= radius_sq:
                    alist.append(b)
                    if ra == rb:
                        rlist.append(b)
                    else:
                        cdlist.append(b)
            row_nb[a] = rlist
            col_diag_nb[a] = cdlist
            all_nb[a] = alist

        return cls(
            coords=coords,
            mirrors=mirrors,
            row_neighbors=row_nb,
            col_diag_neighbors=col_diag_nb,
            all_neighbors=all_nb,
            single_error_weights=dict(raw["single_error_weights"]),
            cognitive_rules=list(raw["cognitive_phonetic_substitutions"]),
        )


def _apply_cognitive(syl: str, rules: Sequence[dict]) -> List[str]:
    out: List[str] = []
    for r in rules:
        if "match_exact" in r:
            if syl == r["match_exact"]:
                out.append(r["replace_exact"])
        elif "match_prefix_initial" in r:
            if len(syl) >= 2 and syl[0] in r["match_prefix_initial"]:
                src, dst = r["replace_char_at_1"]
                if syl[1] == src:
                    out.append(syl[0] + dst + syl[2:])
        elif "match_suffix" in r:
            suf = r["match_suffix"]
            excl = r.get("exclude_initials", [])
            if syl.endswith(suf) and len(syl) > len(suf) and syl[0] not in excl:
                out.append(syl[: -len(suf)] + r["replace_suffix"])
    return [v for v in out if v != syl]


def apply_error_kind(
    syllables: Sequence[str],
    kind: str,
    kb: KeyboardModel,
    rng: random.Random,
    exclude_indices: Optional[set[int]] = None,
) -> Optional[Tuple[str, int]]:
    """Inject one independent keystroke error of `kind` into `syllables`.

    Returns `(corrupted_continuous_pinyin, affected_syllable_index)` or None.
    """
    orig = "".join(syllables)
    n_syl = len(syllables)
    if n_syl == 0:
        return None
    excluded = exclude_indices or set()
    indices = [i for i in range(n_syl) if i not in excluded]
    rng.shuffle(indices)

    for idx in indices:
        parts = [list(s) for s in syllables]
        w = parts[idx]
        n = len(w)
        if n == 0:
            continue
        ok = False

        if kind == "row_neighbor_sub":
            positions = list(range(n))
            rng.shuffle(positions)
            for p in positions:
                nbs = kb.row_neighbors.get(w[p], [])
                if nbs:
                    w[p] = rng.choice(nbs)
                    ok = True
                    break

        elif kind == "col_diag_neighbor_sub":
            positions = list(range(n))
            rng.shuffle(positions)
            for p in positions:
                nbs = kb.col_diag_neighbors.get(w[p], [])
                if nbs:
                    w[p] = rng.choice(nbs)
                    ok = True
                    break

        elif kind == "mirror_hand_sub":
            positions = list(range(n))
            rng.shuffle(positions)
            for p in positions:
                m = kb.mirrors.get(w[p])
                if m and m != w[p]:
                    w[p] = m
                    ok = True
                    break

        elif kind == "transpose_intra":
            swaps = [p for p in range(n - 1) if w[p] != w[p + 1]]
            if swaps:
                p = rng.choice(swaps)
                w[p], w[p + 1] = w[p + 1], w[p]
                ok = True

        elif kind == "transpose_cross_boundary":
            if idx + 1 < n_syl and (idx + 1) not in excluded and parts[idx + 1]:
                if parts[idx][-1] != parts[idx + 1][0]:
                    parts[idx][-1], parts[idx + 1][0] = parts[idx + 1][0], parts[idx][-1]
                    ok = True

        elif kind == "omit_any":
            # Includes initial omission and 2-letter syllable omission (real desktop errors).
            if n >= 2:
                p = rng.randrange(n)
                del w[p]
                ok = True

        elif kind == "insert_neighbor_or_double":
            p = rng.randrange(n)
            if rng.random() < 0.45:
                w.insert(p + 1, w[p])
                ok = True
            else:
                nbs = kb.all_neighbors.get(w[p], [])
                if nbs:
                    w.insert(p + 1, rng.choice(nbs))
                    ok = True

        elif kind == "cognitive_phonetic":
            alts = _apply_cognitive("".join(w), kb.cognitive_rules)
            if alts:
                parts[idx] = list(rng.choice(alts))
                ok = True

        if ok:
            corrupted = "".join("".join(p) for p in parts)
            if corrupted != orig:
                return corrupted, idx

    return None


def sample_single_typo(
    syllables: Sequence[str],
    kb: KeyboardModel,
    rng: random.Random,
) -> Optional[Tuple[str, str]]:
    """Sample one realistic error according to empirical desktop QWERTY weights."""
    kinds = list(kb.single_error_weights.keys())
    weights = [kb.single_error_weights[k] for k in kinds]
    for _ in range(12):
        kind = rng.choices(kinds, weights=weights, k=1)[0]
        res = apply_error_kind(syllables, kind, kb, rng)
        if res is not None:
            return res[0], kind
    return None


def sample_multi_typo(
    syllables: Sequence[str],
    kb: KeyboardModel,
    rng: random.Random,
    n_errors: int = 2,
) -> Optional[Tuple[str, List[str]]]:
    """Inject `n_errors` independent errors at well-separated syllable indices."""
    if len(syllables) < n_errors * 2 + 1:
        return None
    # Select non-adjacent syllable positions so multi-typo edits don't cancel out.
    chosen: List[int] = []
    pool = list(range(len(syllables)))
    rng.shuffle(pool)
    for idx in pool:
        if all(abs(idx - c) >= 2 for c in chosen):
            chosen.append(idx)
            if len(chosen) == n_errors:
                break
    if len(chosen) < n_errors:
        return None

    parts = list(syllables)
    kinds_used: List[str] = []
    kinds = [k for k in kb.single_error_weights.keys() if k != "transpose_cross_boundary"]
    weights = [kb.single_error_weights[k] for k in kinds]
    for target_idx in sorted(chosen):
        applied = False
        for _ in range(10):
            kind = rng.choices(kinds, weights=weights, k=1)[0]
            res = apply_error_kind([parts[target_idx]], kind, kb, rng)
            if res is not None:
                parts[target_idx] = res[0]
                kinds_used.append(kind)
                applied = True
                break
        if not applied:
            return None

    corrupted = "".join(parts)
    if corrupted == "".join(syllables):
        return None
    return corrupted, kinds_used


def apply_fuzzy_swap(
    syllables: Sequence[str],
    fuzzy_cfg: dict,
    profile_name: str,
    rng: random.Random,
    swap_prob: float = 0.45,
) -> Tuple[List[str], int]:
    """Apply realistic speaker-side fuzzy pinyin swaps under a named profile."""
    active_names = set(fuzzy_cfg["profiles"].get(profile_name, []))
    active_rules = [r for r in fuzzy_cfg["rules"] if r["name"] in active_names]
    out: List[str] = []
    swaps = 0
    for syl in syllables:
        cur = syl
        for r in active_rules:
            a, b = r["pair"]
            long_f, short_f = (a, b) if len(a) > len(b) else (b, a)
            if r["kind"] == "initial":
                if cur.startswith(long_f) and rng.random() < swap_prob:
                    cur = short_f + cur[len(long_f):]
                    swaps += 1
                    break
                elif cur.startswith(short_f) and not cur.startswith(long_f) and rng.random() < swap_prob:
                    cur = long_f + cur[len(short_f):]
                    swaps += 1
                    break
            elif r["kind"] == "final":
                if cur.endswith(long_f) and len(cur) > len(long_f) and rng.random() < swap_prob:
                    cur = cur[:-len(long_f)] + short_f
                    swaps += 1
                    break
                elif cur.endswith(short_f) and not cur.endswith(long_f) and len(cur) > len(short_f) and rng.random() < swap_prob:
                    cur = cur[:-len(short_f)] + long_f
                    swaps += 1
                    break
        out.append(cur)
    return out, swaps


def make_mixed_abbrev(
    syllables: Sequence[str],
    rng: random.Random,
    abbrev_ratio: float = 0.40,
) -> List[str]:
    """Abbreviate a subset of syllables (initials or zh/ch/sh), keeping >=1 full syllable."""
    n = len(syllables)
    if n < 2:
        return list(syllables)
    flags = [rng.random() < abbrev_ratio for _ in range(n)]
    if not any(flags):
        flags[rng.randrange(n)] = True
    if all(flags):
        flags[rng.randrange(n)] = False
    out: List[str] = []
    for syl, is_abbr in zip(syllables, flags):
        if is_abbr and len(syl) >= 2:
            if syl[:2] in ("zh", "ch", "sh") and rng.random() < 0.5:
                out.append(syl[:2])
            else:
                out.append(syl[0])
        else:
            out.append(syl)
    return out
