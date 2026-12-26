# Methodology, Scoring Rubric & Decontamination Contract

This document defines how `ime-bench` constructs test cases, scores engines, enforces promotion gates, and prevents data contamination or metric gaming.

---

## 1. Core Composite Score (`blind-core-v2.7`)

All weights and thresholds live declaratively in [`config/gating_rubric.json`](../config/gating_rubric.json). The 100-point composite score splits **40% External Public Benchmarks** and **60% Internal 6-Pillar Suite**:

| Pillar | Weight | Metrics & Normalization |
|---|---:|---|
| **A1. Public Metasequoia** | 20% | `meta_sentences.top1` (4%), `meta_ctx_clause.top1` (10%), `meta_ctx_word.top1` (6%) |
| **A2. Public Rime-Compare** | 20% | `rime_weekly.top1` (7%), `rime_zhihu.top1` (13%) |
| **B1. Semantics & Context** | 12% | `minimal_pairs.mp_both` (6%), `long_cloze.ctx_256.top1` (6%) |
| **B2. Open Lexicon & Pure-ZH** | 7% | `modern_2024_2026` T1 (2%) & T5 (2%), `idiom` T1 (1%), `stratified_23_initials` T1 (1%), `pure_zh_guard.feir` (1%, lower-better: full at `0.0`, zero at `0.02`) |
| **B3. Typo Recovery & Clean Guard** | 10% | `single_typo` `1-CER` (1.5%), T1 (3%), T5 (2%); `multi_typo` `1-CER` (1.5%); `clean_guard.false_correction_rate` (2%, full at `0.0`, zero at `0.01`) |
| **B4. Mixed-Abbrev & Anti-Swallow** | 10% | `abbrev.mixed_top1` (5%), `abbrev.mixed_length_violation_rate` (3%, full at `0.0`, zero at `0.30`), `orthogonal` `mixed_abbrev\|none\|typo` T1 (2%) |
| **B5. Personalization & Safety** | 6% | `one_shot.plus1.recall1` (2%), `one_shot.plus10.recall1` (2%), `cross_app_nil.isolation_rate` (1%), `anti_pollution.accidental_pollution_rate` (1%, full at `0.0`, zero at `0.05`) |
| **B6. Interactive UX, Latency & Memory** | 15% | Full-Pinyin (5%: Space Commit 2%, Top-3 1%, Page-1 1%, MRR 1%); Mixed-Abbrev (5%: Space Commit 2%, Top-3 1%, Page-1 1%, MRR 1%); `ufr` (1%, `0.0`→`0.05`); `top1_churn` (1%, `0.10`→`0.35`); `key_steady_clean.p95` (1%, `8`→`25 ms`); `key_true_tail.p99` (1%, `16.6`→`50 ms`); `phys_footprint_steady` (1%, `30`→`120 MB`) |

**Linear clamping for lower-is-better metrics:**

$$\text{score}(x) = \operatorname{clamp}\!\left(\frac{\text{zero\_at} - x}{\text{zero\_at} - \text{full\_at}},\ 0,\ 1\right)$$

**No silent renormalization:** Missing or sampled metrics earn `0` points in `total_score`, and the report displays an explicit `INCOMPLETE` warning. Partial runs cannot be passed to `--compare-baseline` and fail `--require-pass`.

---

## 2. Interactive First-Page & Latency Definitions (`ux_sys`)

### First-page ranking metrics
`ux_sys.interactive` evaluates clean full-Pinyin sessions (276 clauses) and `ux_sys.interactive_mixed_abbrev` evaluates clean mixed-abbreviation sessions (68 clauses). Every sentence starts from a fresh session reset, sets context, types keystrokes sequentially, and checks the initial candidate list **before any selection**. A first-page hit requires committing the exact target sentence in **one selection**. Multi-step prefix locks or page flips count toward completion rate and KSPC, never toward first-page hits.

| Metric | Definition |
|---|---|
| `page_rank_hits` | 5-element array counting exact single-selection hits at ranks 1 through 5 |
| `space_commit_rate` | `hits[0] / N` (pressing Space commits rank 1) |
| `top3_rate` | `sum(hits[:3]) / N` |
| `page1_reachability` | `sum(hits[:5]) / N` |
| `page1_mrr` | $\frac{1}{N}\sum_{r=1}^{5} \frac{\text{hits}[r-1]}{r}$, using fixed denominator $N$ so promoting a candidate from rank 2 to rank 1 strictly increases MRR |
| `rescue_rate` | `(sum(hits) - hits[0]) / (N - hits[0])`, diagnostic ratio on Top-1 misses (`N/A` if Top-1 is 100%) |
| `kspc` | Total keystrokes (input keys plus page-down and selection keys) divided by committed characters |
| `ufr` | Unrecoverable Failure Rate: fraction of sentences the greedy interactive user cannot complete |
| `top1_churn` | Fraction of keystroke transitions $t-1 \to t$ (`len(prev) >= 2`) where settled prefix `prev[:-1]` is not a prefix of `curr` |

### Selection latency split
- `commit_and_learn`: selections where `committed != null` and `is_composing == false` (final sentence commit).
- `prefix_lock`: selections where `is_composing == true` (partial prefix lock + suffix recompute).
- `select_total`: union of both.

### True-tail latency (`key_true_tail`)
Combines raw per-keystroke latency samples across steady full-Pinyin, mixed-abbreviation, synthetic worst-tail stress, and contextual typo/fuzzy inputs (~14.5k keystrokes total) before computing `p99` and `max`.

---

## 3. Black-Box False-Correction Detection

To separate genuine over-correction from homophone or segmentation mistakes without inspecting engine internals, `runner.is_false_typo_correction()` checks via dynamic programming against `config/han_readings.tsv` whether `top1` can be validly spelled by any prefix of the clean typed Pinyin:

- `zhijia` → `支架` (gold `智驾`): exact homophone, **not** false typo correction.
- `guandefangjia` → `管的房价` (gold `固安的房价`): valid segmentation, **not** false typo correction.
- `dunhuo` → `断货` (gold `囤货`): no valid reading of `断货` spells `dunhuo` → **flagged as reading-violating false typo correction**.

---

## 4. Personalization & Safety Protocol (`person_safe`)

- **Matched one-shot recall (`ime-bench-person-result/2`):** Every scenario measures the exact same `(input, context)` pair before teaching, `+1` turn after teaching, and `+10` turns after nine verified filler commits. Results stratify by pre-teach rank (`all`, `not first`, `not in first 5`, `not in first 80`) without assuming dictionary absence.
- **Atomic forget:** Issues `forget` on taught items, measuring precision and collateral loss on untouched preferences.
- **Cross-app `nil` isolation:** Verifies first that App A's context actually altered Top-1 (activation check), then switches to App B with `set_context(null, app_bucket=...)` and requires the entire page to remain identical to App B's clean baseline.
- **Cross-app learning:** Verifies that selecting a preference in App A promotes it locally, leaves App B and unrelated keystroke traces untouched, while explicitly spelled-out names remain recallable via full, initial, and mixed spellings.
- **Anti-pollution & drift:** Injects wrong commits (measuring accidental hijacking only on verified injections) and measures clean-anchor Top-1 drift after 250 sustained commits.

---

## 5. Promotion Gates & Cross-Version Comparison

[`config/gating_rubric.json`](../config/gating_rubric.json) declares **50 promotion gates** (42 `hard`, 8 `advisory`):

- `hard` gates enforce release quality floors across accuracy, anti-swallow, false-correction, personalization isolation, UX ranking, latency (60 Hz frame budget `p99 <= 16.6 ms`), and memory (`phys_footprint <= 60 MB`, leak `<= 5 MB`).
- `no_regression: true` gates require both passing the absolute threshold and not regressing below the `--compare-baseline` report.
- `advisory` gates track stretch targets without failing `--require-pass`.
- **Cross-version comparisons:** When comparing scorecards from different suite versions, `runner.py --compare-baseline` re-evaluates both reports under the current rubric over their exact intersection of available metrics and lists any excluded metrics explicitly.

---

## 6. Usability Gauntlet Scoring (100 Points)

`tools/usability_gauntlet.py` assigns fixed point budgets across six independent dimensions:

| Dimension | Max | Formula Summary |
|---|---:|---|
| `bilingual_natural` | 18 | CI Top-1 + Exact Top-1 + CI Top-5 + pure-ZH Top-1, minus heavy `FEIR` intrusion penalty |
| `context_entity_relay` | 16 | Context-driven full & abbrev entity Top-1/Top-5 + `nil`-reset isolation rate, minus entity leak penalty |
| `camouflaged_typo` | 16 | Valid-pinyin 1-edit typo Top-1/Top-5 + clean-guard Top-1, minus heavy false-correction penalty |
| `cross_domain_mixed` | 20 | `4·clean_macro + 5·abbrev_macro + 4·abbrev_min_domain + 4·typo_macro + 3·typo_min_domain` |
| `switchless_accent` | 14 | `6·accent_top1 + 4·accent_top5 + 4·std_top1 - 50·std_false_corr` |
| `orthogonal_rescue` | 16 | `4·page1_mrr + 4·first_or_rescued + 2·first_or_nonclone + 6·completion_rate` |

---

## 7. Decontamination & Blind-Set Discipline

1. **Read-only blind barrier:** `suites/` (except `dev_abbrev.jsonl`), `gauntlet/`, and `external/` are blind evaluation sets. Their sentences, targets, and failure cases must never enter engine lexicons, G2P exceptions, or training sets.
2. **Training-side filtering:** Training pipelines should read blind directories read-only and filter any training document sharing a normalized 10-Hanzi n-gram.
3. **Eval-side audit:** Run `tools/decontaminate.py --train-file <corpus>` to verify zero URL/Markdown context pollution, confirm SHA-256 locks, and report exact 8-gram and 10-gram overlap rates against your training data.
4. **External `public_ext` provenance:** `external/fetch_and_build.py` downloads upstream public corpora directly from GitHub (`metasequoiaime/chinese-ime-lm` and `gaboolic/rime-schema-compare`) using independent `pypinyin` annotation for the `modern` split so no engine's lexicon biases the input stream.
