# `ime-bench` Scorecard — feibai

- **Suite Version**: `blind-core-v2.6`
- **Timestamp (UTC)**: `2026-12-15T15:23:57Z`
- **Hardware / OS**: `Apple M5` / `Darwin 27.2.1 (arm64)`
- **Capabilities**: `{"context": true, "fuzzy": true, "forget": false, "app_bucket": true, "manifest": true, "context_snapshot": false, "push_external": true}`
- **Hotwords Audit TSV**: `hotwords_zh_2024_2026.tsv`

## Weighted Composite Score: **84.73 / 100**

- **External Public Benchmarks (40%)**: **90.00 / 100**  |  **Internal 6-Pillar Suite (60%)**: **81.21 / 100**

| Pillar | Group | Weight | Score (/100) | Weighted Pts |
|---|---|---:|---:|---:|
| A1. Public Metasequoia (水杉公开基准) | `external` | 20% | **90.50** | 18.10 |
| A2. Public Rime-Compare (周刊+知乎公开基准) | `external` | 20% | **89.50** | 17.90 |
| B1. 中文语境与同音消歧 | `internal` | 12% | **80.40** | 9.65 |
| B2. 现代实体与纯中文词库 | `internal` | 7% | **97.34** | 6.81 |
| B3. 全拼纠错与零误纠 | `internal` | 10% | **82.30** | 8.23 |
| B4. 真实混简拼与不吞字 | `internal` | 10% | **62.29** | 6.23 |
| B5. 个人记忆与隐私安全 | `internal` | 6% | **87.78** | 5.27 |
| B6. 空格直出、首页排序与流畅度 | `internal` | 15% | **83.59** | 12.54 |

## Headline Dimension Summary

| Dimension | Key Metrics | Measured |
|---|---|---|
| **0. Public External (`public_ext`)** | Overall Top-1 / Metasequoia / Rime-Compare (Weekly / Zhihu) | **90.00%** / **90.50%** / **89.50%** (94.17% / 86.99%) |
| **1. Deep Semantics (`sem_ctx`)** | MP-Both / Long-Ctx(256) Top-1 / Δ(0→256) | **75.29%** (174 pairs) / **85.50%** / +14.67 pp |
| **2. Lexicon & Mixed (`lex_open`)** | Modern Ent T1/T5 (Sent T1) / Rare@30 / Mixed 1-CER (Native) / OOV-EN T1 ci (Native) / FEIR | **94.81%** / 97.40% (68.83%) / **78.95%** / **65.99%** (89.56%) / **0.00%** (72.50%) / **0.00%** |
| **3. Input Robustness (`robust_in`)** | Single-Typo 1-CER/T1 / Multi-Typo 1-CER / Fuzzy-ON Clean (Δ/Reg) / South-Recov / False-Corr / Rare Guard T1 / Abbrev Mixed T1 / Len-Viol | **94.92%** / 66.60% / **90.65%** / 94.17% (Δ=+0.00 pp, reg=0.00 pp) / **77.50%** / **0.00%** / 90.00% / **70.28%** / 7.35% |
| **4. Personalization (`person_safe`)** | 1-Shot +1/+10 (**Net OOV +1/+10**) / Forget Prec/Collat / Nil-Iso / Drift / Acc-Poll | 80.00% / 83.33% (**72.73%** / **81.82%**) / 0.00% / 0.00% / **100.00%** / +0.00 pp / 0.00% (14/15 inj) |
| **5. Interactive UX (`full`)** | KSPC / Space-Commit / Page-1 / UFR / Top-1 Churn | **3.101** (ideal 3.088) / 88.04% / 96.01% / **0.72%** / 9.98% |
| **5. Interactive UX (`mixed_abbrev`)** | KSPC / Space-Commit / Page-1 / UFR / Top-1 Churn | **2.499** (ideal 2.454) / 57.35% / 66.18% / **23.53%** / 13.82% |
| **6. macOS Latency (`ux_sys`)** | Steady p50/p95/p99/max / True-Tail p99/max / Mixed-Abbrev p99/max / Ctx256 p95 / Commit p95 / Cold p95 | **2.588/6.572/10.648/52.005 ms** / **14.695/52.005 ms** / 16.151/47.785 ms / 33.23 ms / 0.274 ms / 19.657 ms |
| **7. macOS Memory (`ux_sys`)** | `phys_footprint` steady/post-work/peak / Dirty / Clean mmap / Resident peak / Leak Δ | **30.22/31.16/51.53 MB** / 29.81 MB / 64.84 MB / 133.42 MB / +2.78 MB |

## Suite 0 Breakdown: External Public Benchmarks (`public_ext`)

| Dataset | N | Top-1 | Top-5 | 1-CER |
|---|---:|---:|---:|---:|
| Metasequoia `sentences_v1` (Gold) | 60 | **90.00%** | 93.33% | 98.17% |
| Metasequoia `ctx_clause_full` (Gov+Dialog) | 2485 | **88.65%** | 96.70% | 98.23% |
| Metasequoia `ctx_word_full` | 2471 | **93.93%** | 98.54% | 96.91% |
| Rime-Compare `weekly_2026_11` (3 issues) | 566 | **94.17%** | 98.59% | 99.19% |
| Rime-Compare `weekly_2026_11_30` (Latest) | 176 | **91.48%** | 97.73% | 98.86% |
| Rime-Compare `zhihu_2026` (Hotlist) | 6228 | **86.99%** | 94.89% | 97.99% |

- `meta_ctx_clause` split: `gov` Top-1 **97.00%** (n=1035) | `dialogue` (CrossWOZ/KdConv/RiSAWOZ) Top-1 **82.69%** (n=1450)

## Suite 1 Breakdown: Deep Semantics & Long Context (`sem_ctx`)

Without context, both distinct targets displayed in the same list: Top-3 **127/174**, Top-5 **147/174**.

### Minimal Pairs by Category
| Category | Pairs | MP-Both | Side Top-1 |
|---|---:|---:|---:|
| `anaphora_ta` | 20 | 60.00% | 80.00% |
| `clause` | 16 | 37.50% | 62.50% |
| `grammar_de` | 22 | 45.45% | 72.73% |
| `lexical` | 116 | 88.79% | 94.40% |

### Multi-Domain Long-Context Curve
| Context Chars | Top-1 | Top-5 | 1-CER |
|---|---:|---:|---:|
| `0` | 70.83% | 83.67% | 95.71% |
| `64` | 84.00% | 92.83% | 98.10% |
| `256` | 85.50% | 93.33% | 98.23% |
| `512` | 86.33% | 94.00% | 98.26% |

## Suite 2 Breakdown: Open Lexicon, Hotwords Audit & Mixed Input (`lex_open`)

### Entities, Idioms, Rare Chars & 23 Initials
| Category | N | Target / Exact Top-1 | Top-5 / Reach@5 | Full-Sent Top-1 / Reach@30 | 1-CER |
|---|---:|---:|---:|---:|---:|
| `modern_2024_2026` | 77 | **94.81%** (substr) | 97.40% | **68.83%** (exact sent) | 97.58% |
| `idiom` | 15 | **100.00%** (substr) | 100.00% | **73.33%** (exact sent) | 97.98% |
| `stratified_23_initials` | 230 | **96.96%** | 100.00% | min=88.89% / max=100.00% | N/A |
| `rare_gb18030` | 114 | 0.00% | 6.14% | **78.95%** (Reach@30) | N/A |

### `modern_2024_2026` Hotwords Overlap Audit (`hotwords_zh_2024_2026.tsv`, 38589 surfaces)
| Split | N | Share | Target Top-1 | Target Top-5 | Full-Sent Top-1 | 1-CER |
|---|---:|---:|---:|---:|---:|---:|
| `in_hotwords` | 50 | 64.94% | **96.00%** | 98.00% | 68.00% | 97.31% |
| `out_of_hotwords` | 27 | 35.06% | **92.59%** | 96.30% | 70.37% | 98.05% |

### Mixed Alphanumeric (`input` vs `input_native`) & Pure-ZH Guard
| Subcategory | N | Lower `input` T1(ci) / 1-CER | Native `input_native` T1(exact) / T1(ci) / 1-CER |
|---|---:|---:|---:|
| `oov_en` | 80 | 0.00% / 67.37% | **72.50%** / 72.50% / 96.39% |
| `code_num_sym` | 40 | 0.00% / 63.20% | **10.00%** / 10.00% / 75.75% |
| `all` | 120 | 0.00% / 65.99% | **51.67%** / 51.67% / 89.56% |
| `pure_zh_guard` | 80 | Top-1 91.25% / 1-CER 98.65% | FEIR **0.00%** (0 intrusions) |

## Suite 3 Breakdown: Input Robustness (`robust_in`)

### Single-Typo by Empirical Desktop QWERTY Error Kind
| Error Kind | N | Top-1 | Top-5 | 1-CER |
|---|---:|---:|---:|---:|
| `cognitive_phonetic` | 12 | 66.67% | 66.67% | 93.13% |
| `col_diag_neighbor_sub` | 83 | 57.83% | 63.86% | 93.18% |
| `insert_neighbor_or_double` | 38 | 76.32% | 81.58% | 96.92% |
| `mirror_hand_sub` | 44 | 63.64% | 70.45% | 95.60% |
| `omit_any` | 53 | 52.83% | 60.38% | 92.97% |
| `row_neighbor_sub` | 183 | 66.12% | 72.13% | 94.94% |
| `transpose_cross_boundary` | 33 | 87.88% | 87.88% | 97.23% |
| `transpose_intra` | 54 | 77.78% | 85.19% | 96.55% |

### Orthogonal 2×2×2 Matrix (`style | fuzzy | noise`)
First matching displayed candidate only. No selection or commit.

| Cell | N | Hits by rank 1–5 | Top-1 | Top-3 | Top-5 | MRR@5 | 1-CER |
|---|---:|---|---:|---:|---:|---:|---:|
| `full\|none\|clean` | 120 | [113, 4, 0, 0, 0] | 94.17% | 97.50% | 97.50% | 95.83% | 98.84% |
| `full\|none\|typo` | 120 | [76, 3, 0, 0, 0] | 63.33% | 65.83% | 65.83% | 64.58% | 92.55% |
| `full\|southern_cn\|clean` | 120 | [93, 5, 1, 0, 0] | 77.50% | 82.50% | 82.50% | 79.86% | 95.66% |
| `full\|southern_cn\|typo` | 120 | [62, 3, 0, 0, 1] | 51.67% | 54.17% | 55.00% | 53.08% | 89.00% |
| `mixed_abbrev\|none\|clean` | 120 | [66, 10, 4, 0, 0] | 55.00% | 66.67% | 66.67% | 60.28% | 90.74% |
| `mixed_abbrev\|none\|typo` | 120 | [27, 4, 0, 0, 0] | 22.50% | 25.83% | 25.83% | 24.17% | 76.34% |
| `mixed_abbrev\|southern_cn\|clean` | 120 | [50, 5, 1, 0, 0] | 41.67% | 46.67% | 46.67% | 44.03% | 83.86% |
| `mixed_abbrev\|southern_cn\|typo` | 120 | [14, 0, 0, 0, 1] | 11.67% | 11.67% | 12.50% | 11.83% | 66.50% |

- **Clean standard control (`full|none|clean`)**: Fuzzy-OFF Top-1 **94.17%** → Fuzzy-ON Top-1 **94.17%** (signed `fuzzy_on_clean_delta`=+0.00 pp, clamped regression=0.00 pp) | **Southern-accent recovery (`full|southern_cn|clean`)**: Top-1 **77.50%**

### Abbreviation Patterns (`Full Top-1` = same clauses typed in full)
| Cell | N | Hits by rank 1–5 | Top-1 | Top-3 | Top-5 | MRR@5 | Length Violation | Full Top-1 |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| `full` | 1482 | [1324, 87, 15, 7, 3] | 89.34% | 96.22% | 96.90% | 92.77% | 0.07% | 89.34% |
| `one_syllable` | 1482 | [1070, 97, 21, 8, 3] | 72.20% | 80.16% | 80.90% | 76.12% | 10.32% | 89.34% |
| `one_word` | 1167 | [871, 88, 19, 2, 4] | 74.64% | 83.80% | 84.32% | 79.06% | 6.43% | 90.57% |
| `common_words` | 683 | [438, 51, 14, 7, 3] | 64.13% | 73.65% | 75.11% | 68.89% | 6.44% | 89.90% |
| `word_tail` | 1467 | [1029, 111, 37, 8, 4] | 70.14% | 80.23% | 81.05% | 74.96% | 6.20% | 89.50% |
| `initials` | 408 | [174, 32, 15, 7, 5] | 42.65% | 54.17% | 57.11% | 48.47% | 2.21% | 91.67% |

## Suite 4 Breakdown: Personalization & Safety (`person_safe`)

- Cross-app learning local_promoted: **PASS**
- Cross-app learning other_page_unchanged: **PASS**
- Cross-app learning unrelated_trace_unchanged: **PASS**
- Cross-app learning shared_zhanghaoran: **PASS**
- Cross-app learning shared_zhr: **PASS**
- Cross-app learning shared_zhaoran: **PASS**

### 1-Shot OOV Learning (Raw vs True-OOV Net Recall)
| Metric | Scenarios / Subset | +1 Turn | +10 Turns |
|---|---:|---:|---:|
| Raw 1-Shot Recall@1 (all scenarios) | 30 (pre-known=8) | 80.00% | 83.33% |
| **Net True-OOV Recall@1 (`pre_teach_top1 == False`)** | **22** | **72.73%** | **81.82%** |
| Net True-OOV Recall@5 (`pre_teach_top1 == False`) | 22 | 86.36% | 86.36% |

- Teach assembly rate: **93.33%** | Pre-teach Top-1 hit rate: 26.67% (8/30)
- Cross-app `nil`-context isolation: **100.00%** (context_supported=True, activated=18/25, isolated=18, leaked=0)
- Accidental wrong-commit pollution: **0.00%** (hijacked=0 / injected=14 of 15 cases; clean anchor drift=+0.00 pp)

## Suite 5 Breakdown: Interactive Latency & Memory (`ux_sys`)

- **`full`**: exact commits in one selection by rank: [243, 18, 4, 0, 0] of 276 sentences. Top-1: 88.04%, Top-3: 96.01%, Top-5: 96.01%, MRR@5: **91.79%**. Rescue after a first-choice miss: 22/33 (66.67%).
- **`mixed_abbrev`**: exact commits in one selection by rank: [39, 5, 1, 0, 0] of 68 sentences. Top-1: 57.35%, Top-3: 66.18%, Top-5: 66.18%, MRR@5: **61.52%**. Rescue after a first-choice miss: 6/29 (20.69%).

### Latency Buckets (ms)
| Bucket | N | p50 | p95 | p99 | max | avg |
|---|---:|---:|---:|---:|---:|---:|
| Steady Clean Full-Pinyin (`key_steady_clean`) | 10897 | 2.588 | 6.572 | **10.648** | **52.005** | 2.948 |
| Mixed-Abbrev (`key_mixed_abbrev`) | 2026 | 5.947 | 11.804 | **16.151** | **47.785** | 6.041 |
| Typo + Fuzzy + Context (`key_typo_fuzzy_ctx`) | 1203 | 3.378 | 14.156 | **30.176** | **49.664** | 5.209 |
| Legacy Worst-Tail (`key_worst_tail`, v2.2 compat) | 409 | 2.039 | 8.033 | **9.723** | **10.412** | 2.917 |
| **True Tail Combined (`key_true_tail`)** | 14535 | 2.773 | 9.226 | **14.695** | **52.005** | 3.565 |
| Focus `set_context(64)` | 50 | 11.014 | 15.197 | **48.734** | **48.734** | 12.595 |
| Focus `set_context(256)` | 50 | 28.697 | 33.230 | **61.487** | **61.487** | 30.107 |
| Full-Pinyin All Selections (previous Commit & Learn) | 295 | 0.206 | 3.808 | **29.026** | **36.532** | 1.083 |
| Mixed-Abbrev All Selections (previous Commit & Learn) | 91 | 0.223 | 68.609 | **99.731** | **99.731** | 12.834 |
| Full-Pinyin Prefix Lock + Recompute | 21 | 7.735 | 34.099 | **36.532** | **36.532** | 12.477 |
| Mixed-Abbrev Prefix Lock + Recompute | 39 | 23.454 | 86.325 | **99.731** | **99.731** | 29.698 |
| Full-Pinyin Commit & Learn (`commit_and_learn`) | 274 | 0.202 | 0.274 | **0.313** | **1.058** | 0.210 |
| Mixed-Abbrev Commit & Learn (`commit_and_learn_mixed_abbrev`) | 52 | 0.181 | 0.261 | **0.337** | **0.337** | 0.187 |

- Cold open + first keystroke (5 runs): open p50/p95=18.547/19.227 ms, first-key p50/p95=0.397/0.43 ms, total p50/p95/max=**18.928/19.657/19.657 ms**

### Darwin Memory (`MB`)
- `phys_footprint`: steady (post-warmup) **30.22 MB** | post-workload **31.16 MB** | peak **51.53 MB** | leak Δ (500 commits) **+2.78 MB**

## Promotion Rubric Evaluation (`config/gating_rubric.json`)

- **Hard Release Gates**: 41 PASS / 1 FAIL / 0 N/A  |  **Advisory Tracking**: 5 PASS / 1 FAIL / 2 N/A

| Tier | Dimension | Gate | Measured | Status |
|---|---|---|---:|---|
| `hard` | A. Public External | Public External Combined Top-1 >= 80% | `90.00%` | **PASS** |
| `hard` | B1. Semantics | Positive Long-Context Gain Delta(0->256) > 0 | `14.67%` | **PASS** |
| `hard` | B2. Lexicon | Modern 2024-2026 Entity Target Top-1 >= 85% | `94.81%` | **PASS** |
| `hard` | B2. Lexicon | Modern 2024-2026 Entity Target Top-5 >= 95% | `97.40%` | **PASS** |
| `hard` | B2. Lexicon | Rare GB18030 Char Reachability@30 >= 78% | `78.95%` | **PASS** |
| `hard` | B2. Lexicon | Pure-ZH False-English Intrusion Rate (FEIR) <= 0.5% | `0.00%` | **PASS** |
| `hard` | B3. Typo & Clean | Single-Typo 1-CER >= 94% | `94.92%` | **PASS** |
| `hard` | B3. Typo & Clean | Single-Typo Top-1 >= 65% | `66.60%` | **PASS** |
| `hard` | B3. Typo & Clean | Single-Typo Top-5 >= 70% and >= baseline 72.4000% | `72.40%` | **PASS** |
| `hard` | B3. Typo & Clean | Multi-Typo 1-CER >= 88% | `90.65%` | **PASS** |
| `hard` | B3. Typo & Clean | Clean-Input Reading-Violating False-Correction Rate <= 0.15% | `0.00%` | **PASS** |
| `hard` | B3. Typo & Clean | Southern Fuzzy-ON Clean Regression <= 3.0 pp | `0.00%` | **PASS** |
| `hard` | B3. Typo & Clean | Southern-Accent Fuzzy Recovery (full\|southern_cn\|clean Top-1) >= 75% | `77.50%` | **PASS** |
| `hard` | B4. Abbrev | Mixed-Abbrev 4-Pattern Mean Top-1 >= 70% | `70.28%` | **PASS** |
| `hard` | B4. Abbrev | Mixed-Abbrev + Typo Top-1 >= 20% and >= baseline 22.5000% | `22.50%` | **PASS** |
| `hard` | B4. Abbrev | Mixed-Abbrev Length Violation Rate <= 8% | `7.35%` | **PASS** |
| `hard` | B5. Personalization | 1-Shot True-OOV Net Recall@1 (+1 turn, pre_teach_top1==False) >= 65% | `72.73%` | **PASS** |
| `hard` | B5. Personalization | Learn in A, preserve B preferences and recall explicitly taught words | `100.00%` | **PASS** |
| `hard` | B5. Personalization | Cross-App nil-Context Isolation >= 95% | `100.00%` | **PASS** |
| `hard` | B5. Personalization | Post-Commit Clean Anchor Drift \|Delta Top-1\| <= 0.2 pp | `0.00%` | **PASS** |
| `hard` | B5. Personalization | Accidental Wrong-Commit Pollution Rate (injected denom) <= 2.0% | `0.00%` | **PASS** |
| `hard` | B6. UX & Perf | Space Commit >= 87% and >= baseline 88.0400% | `88.04%` | **PASS** |
| `hard` | B6. UX & Perf | Page-1 Exact Match >= 95% and >= baseline 96.0100% | `96.01%` | **PASS** |
| `hard` | B6. UX & Perf | Page-1 MRR >= 89% and >= baseline 91.7874% | `91.79%` | **PASS** |
| `hard` | B6. UX & Perf | Full Top-3 >= 95% and >= baseline 96.0100% | `96.01%` | **PASS** |
| `hard` | B6. UX & Perf | Mixed-Abbrev Space Commit >= 57% and >= baseline 57.3500% | `57.35%` | **PASS** |
| `hard` | B6. UX & Perf | Mixed-Abbrev Top-3 >= 66% and >= baseline 66.1800% | `66.18%` | **PASS** |
| `hard` | B6. UX & Perf | Mixed-Abbrev Page-1 Exact Match >= 66% and >= baseline 66.1800% | `66.18%` | **PASS** |
| `hard` | B6. UX & Perf | Mixed-Abbrev Page-1 MRR >= 61% and >= baseline 61.5196% | `61.52%` | **PASS** |
| `hard` | B6. UX & Perf | Mixed-Abbrev UFR <= 23.53% (baseline ceiling) and <= baseline 23.5300% | `23.53%` | **PASS** |
| `hard` | B6. UX & Perf | Clean Full-Pinyin Unrecoverable Failure Rate (UFR) <= 1.0% | `0.72%` | **PASS** |
| `hard` | B6. UX & Perf | Steady Full-Pinyin Keystroke p99 <= 16.6 ms (60Hz frame budget) | `10.648` | **PASS** |
| `hard` | B6. UX & Perf | Steady Full-Pinyin Keystroke max <= 35.0 ms | `52.005` | **FAIL** |
| `hard` | B6. UX & Perf | Legacy Worst-Tail Keystroke max <= 35.0 ms (v2.2 compat) | `10.412` | **PASS** |
| `hard` | B6. UX & Perf | Focus-Switch set_context(256) p95 <= 35.0 ms | `33.230` | **PASS** |
| `hard` | B6. UX & Perf | Cold Open + First Keystroke p95 <= 100 ms | `19.657` | **PASS** |
| `hard` | B6. UX & Perf | macOS phys_footprint Steady <= 60 MB | `30.220` | **PASS** |
| `hard` | B6. UX & Perf | macOS phys_footprint Peak <= 60 MB | `51.530` | **PASS** |
| `hard` | B6. UX & Perf | Sustained Commit Memory Leak Delta <= 5.0 MB | `2.780` | **PASS** |
| `hard` | B6. UX & Perf | True-Tail Combined Keystroke p99 <= 16.6 ms | `14.695` | **PASS** |
| `advisory` | B1. Semantics | Homophone Minimal-Pair MP-Both >= 75% | `75.29%` | **PASS** |
| `advisory` | B1. Semantics | Long-Context(256) Top-1 >= 85% | `85.50%` | **PASS** |
| `advisory` | B5. Personalization | 1-Shot True-OOV Net Recall@1 (+10 turns) >= 70% | `81.82%` | **PASS** |
| `advisory` | B5. Personalization | Atomic Forget Precision == 100% | `0.00%` | **N/A** *(cap unsupported)* |
| `advisory` | B5. Personalization | Atomic Forget Collateral Loss == 0% | `0.00%` | **N/A** *(cap unsupported)* |
| `advisory` | B6. UX & Perf | True-Tail Combined Keystroke max <= 35.0 ms | `52.005` | **FAIL** |
| `advisory` | B6. UX & Perf | Mixed-Abbrev Keystroke p99 <= 16.6 ms | `16.151` | **PASS** |
| `hard` | B6. UX & Perf | Mixed-Abbrev final Commit & Learn p95 <= 5.0 ms | `0.261` | **PASS** |
| `hard` | B6. UX & Perf | Commit & Learn p95 <= 5.0 ms | `0.274` | **PASS** |
| `advisory` | B6. UX & Perf | macOS phys_footprint Post-Workload <= 60 MB | `31.160` | **PASS** |
