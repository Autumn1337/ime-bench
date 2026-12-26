"""Independent G2P annotator & polyphone verifier for ime-bench.

Uses g2pW (neural BERT conditional-weighted-softmax, ~99.1% CPP polyphone accuracy)
cross-checked against pypinyin, with deterministic IME-spelling normalization
(lu:/nu: -> lv/nv, tone stripping, nasal interjection fix) and disagreement logging.
Engine-neutral: zero dependency on any IME engine lexicon or G2P rules.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_DEFAULT_RECONCILE = Path(__file__).resolve().parent.parent / "config/g2p_mainland_reconcile.json"

_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002ffff]")
_TONE_RE = re.compile(r"[1-5]$")

# Standard IME nasal interjection normalization (pypinyin/g2pW sometimes emit single 'n'/'m'/'ng').
_IME_NASAL_NORM = {
    "嗯": "en",
    "呣": "mu",
    "呒": "mu",
    "嘸": "mu",
    "唔": "wu",
    "哼": "heng",
}


def is_han(ch: str) -> bool:
    return bool(_HAN_RE.fullmatch(ch))


def normalize_ime_syllable(ch: str, raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = _TONE_RE.sub("", raw.strip().lower())
    s = s.replace("u:", "v").replace("ü", "v")
    if ch in _IME_NASAL_NORM and s in ("n", "ng", "m", "hm", "hng"):
        s = _IME_NASAL_NORM[ch]
    # Standardize j/q/x/y + v -> u (IME canonical spelling)
    if len(s) >= 2 and s[0] in "jqxy" and s[1] == "v":
        s = s[0] + "u" + s[2:]
    # Accept lue/nue -> lve/nve canonical IME spelling
    if s == "lue":
        s = "lve"
    elif s == "nue":
        s = "nve"
    if not s.isascii() or not s.isalpha():
        return None
    return s


@dataclass
class DualG2PResult:
    syllables: List[str]
    disagreements: List[Tuple[int, str, str, str]]  # (char_idx, ch, g2pw_syl, pypinyin_syl)


class DualG2PVerifier:
    """Cross-checks g2pW (neural) against pypinyin (lexicon/rule) with Mainland Putonghua reconciliation."""

    def __init__(self, reconcile_path: Path = _DEFAULT_RECONCILE) -> None:
        from g2pw import G2PWConverter
        from pypinyin import Style, lazy_pinyin

        cache_model_dir = Path(__file__).resolve().parent.parent / ".cache/G2PWModel"
        cache_model_dir.parent.mkdir(parents=True, exist_ok=True)
        self._g2pw = G2PWConverter(
            model_dir=str(cache_model_dir),
            style="pinyin",
            enable_non_tradional_chinese=True,
            batch_size=256,
            num_workers=0,
        )
        self._lazy_pinyin = lazy_pinyin
        self._style_normal = Style.NORMAL
        cfg = json.loads(reconcile_path.read_text(encoding="utf-8")) if reconcile_path.exists() else {}
        self._tw_char_map: Dict[str, List[str]] = cfg.get("char_prefer_pypinyin_when_g2pw", {})
        self._phrase_overrides: Dict[str, List[str]] = cfg.get("phrase_overrides", {})

    def _reconcile_char(self, ch: str, ws: Optional[str], ps: Optional[str]) -> Optional[str]:
        if ws is None:
            return ps
        if ps is not None and ch in self._tw_char_map and ws in self._tw_char_map[ch]:
            return ps
        return ws

    def _apply_phrase_overrides(self, text: str, syls: List[str]) -> List[str]:
        out = list(syls)
        for phrase, target_syls in self._phrase_overrides.items():
            if len(phrase) != len(target_syls):
                continue
            start = 0
            while True:
                idx = text.find(phrase, start)
                if idx < 0:
                    break
                if idx + len(phrase) <= len(out):
                    out[idx : idx + len(phrase)] = target_syls
                start = idx + 1
        return out

    def annotate_han_clause(self, text: str) -> Optional[DualG2PResult]:
        """Annotate a pure-Hanzi clause, returning normalized IME syllables + disagreements."""
        if not text or not all(is_han(c) for c in text):
            return None
        w_raw = self._g2pw(text)[0]
        p_raw = self._lazy_pinyin(text, style=self._style_normal, errors=lambda x: [""] * len(x))
        if len(w_raw) != len(text) or len(p_raw) != len(text):
            return None

        syls: List[str] = []
        disagreements: List[Tuple[int, str, str, str]] = []
        for idx, (ch, wr, pr) in enumerate(zip(text, w_raw, p_raw)):
            ws = normalize_ime_syllable(ch, wr)
            ps = normalize_ime_syllable(ch, pr)
            chosen = self._reconcile_char(ch, ws, ps)
            if chosen is None:
                return None
            if ws is not None and ps is not None and chosen != ps:
                disagreements.append((idx, ch, chosen, ps))
            syls.append(chosen)
        syls = self._apply_phrase_overrides(text, syls)
        return DualG2PResult(syllables=syls, disagreements=disagreements)

    def annotate_mixed_sentence(self, text: str) -> Optional[Tuple[str, str, List[Tuple[int, str, str, str]]]]:
        """Annotate mixed Hanzi + ASCII/numbers/code into `(input_lower, input_native, disagreements)`."""
        w_raw = self._g2pw(text)[0]
        if len(w_raw) != len(text):
            return None
        p_raw = self._lazy_pinyin(text, style=self._style_normal, errors=lambda x: list(x))
        if len(p_raw) != len(text):
            p_raw = [None] * len(text)

        char_syls: List[str] = [""] * len(text)
        disagreements: List[Tuple[int, str, str, str]] = []
        for idx, ch in enumerate(text):
            if is_han(ch):
                ws = normalize_ime_syllable(ch, w_raw[idx])
                ps = normalize_ime_syllable(ch, p_raw[idx]) if isinstance(p_raw[idx], str) else None
                chosen = self._reconcile_char(ch, ws, ps)
                if chosen is None:
                    return None
                if ws is not None and ps is not None and chosen != ps:
                    disagreements.append((idx, ch, chosen, ps))
                char_syls[idx] = chosen
        char_syls = self._apply_phrase_overrides(text, char_syls)

        lower_parts: List[str] = []
        native_parts: List[str] = []
        for idx, ch in enumerate(text):
            if is_han(ch):
                syl = char_syls[idx]
                lower_parts.append(syl)
                native_parts.append(syl)
            elif ch.isascii():
                if ch.isalpha():
                    lower_parts.append(ch.lower())
                    native_parts.append(ch)
                elif ch.isdigit() or ch in "+#.-_/:%@":
                    native_parts.append(ch)
                # Spaces/punctuation skipped in continuous input_lower; preserved only for code symbols in native
            else:
                # Non-ASCII punctuation skipped
                pass
        return "".join(lower_parts), "".join(native_parts), disagreements

    def batch_annotate_han(self, clauses: List[str], batch_size: int = 256) -> List[Optional[DualG2PResult]]:
        """Batch g2pW inference for fast verification across hundreds/thousands of clauses."""
        results: List[Optional[DualG2PResult]] = []
        for start in range(0, len(clauses), batch_size):
            batch = clauses[start : start + batch_size]
            w_batch = self._g2pw(batch)
            for text, w_raw in zip(batch, w_batch):
                if not text or not all(is_han(c) for c in text) or len(w_raw) != len(text):
                    results.append(None)
                    continue
                p_raw = self._lazy_pinyin(text, style=self._style_normal, errors=lambda x: [""] * len(x))
                if len(p_raw) != len(text):
                    results.append(None)
                    continue
                syls: List[str] = []
                dis: List[Tuple[int, str, str, str]] = []
                ok = True
                for idx, (ch, wr, pr) in enumerate(zip(text, w_raw, p_raw)):
                    ws = normalize_ime_syllable(ch, wr)
                    ps = normalize_ime_syllable(ch, pr)
                    chosen = self._reconcile_char(ch, ws, ps)
                    if chosen is None:
                        ok = False
                        break
                    if ws is not None and ps is not None and chosen != ps:
                        dis.append((idx, ch, chosen, ps))
                    syls.append(chosen)
                if ok:
                    syls = self._apply_phrase_overrides(text, syls)
                results.append(DualG2PResult(syls, dis) if ok else None)
        return results
