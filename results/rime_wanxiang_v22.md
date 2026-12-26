# `ime-bench` Scorecard — rime_wanxiang

- **Suite Version**: `blind-core-v2.2`
- **Timestamp (UTC)**: `2026-12-08T16:55:45Z`
- **Hardware / OS**: `Apple M5` / `Darwin 27.2.1 (arm64)`
- **Capabilities**: `{"context": false, "fuzzy": false, "forget": true, "app_bucket": false, "push_external": false}`

## Weighted Composite Score: **54.65 / 100**

- **External Public Benchmarks (40%)**: **71.38 / 100**  |  **Internal 6-Pillar Suite (60%)**: **43.49 / 100**

| Pillar | Group | Weight | Score (/100) | Weighted Pts |
|---|---|---:|---:|---:|
| A1. Public Metasequoia (水杉公开基准) | `external` | 20% | **78.20** | 15.64 |
| A2. Public Rime-Compare (周刊+知乎公开基准) | `external` | 20% | **64.56** | 12.91 |
| B1. 中文语境与同音消歧 | `internal` | 18% | **30.18** | 5.43 |
| B2. 现代实体与纯中文词库 | `internal` | 10% | **77.53** | 7.75 |
| B3. 全拼纠错与零误纠 | `internal` | 10% | **44.66** | 4.47 |
| B4. 真实混简拼与不吞字 | `internal` | 8% | **13.30** | 1.06 |
| B5. 个人记忆与隐私安全 | `internal` | 6% | **26.67** | 1.60 |
| B6. 真机流畅度、稳定与内存 | `internal` | 8% | **72.20** | 5.78 |

## Headline Dimension Summary

| Dimension | Key Metrics | Measured |
|---|---|---|
| **0. Public External (`public_ext`)** | Overall Top-1 / Metasequoia / Rime-Compare (Weekly / Zhihu) | **71.38%** / **78.20%** / **64.56%** (70.67% / 61.27%) |
| **1. Deep Semantics (`sem_ctx`)** | MP-Both / Long-Ctx(256) Top-1 / Δ(0→256) | **0.00%** (174 pairs) / **54.33%** / +0.00 pp |
| **2. Lexicon & Mixed (`lex_open`)** | Modern Ent T1/T5 / Rare@30 / Mixed 1-CER / OOV-EN T1(ci) / FEIR | **71.43%** / 71.43% / **71.93%** / **39.30%** / **0.00%** / **0.00%** |
| **3. Input Robustness (`robust_in`)** | Single-Typo 1-CER/T1 / Multi-Typo 1-CER / Fuzzy Reg / False-Corr / Rare Guard T1 / Abbrev Mixed T1 / Len-Viol | **54.98%** / 3.00% / **30.11%** / N/A / **0.00%** / 62.50% / **21.28%** / 52.87% |
| **4. Personalization (`person_safe`)** | 1-Shot +1/+10 / Forget Prec/Collat / Nil-Iso / Drift / Acc-Poll | **16.67%** / **13.33%** / 0.00% / 0.00% / **100.00%** / +0.00 pp / 100.00% |
| **5. Interactive UX (`ux_sys`)** | KSPC / Space-Commit / Page-1 / UFR / Top-1 Churn | **3.242** (ideal 3.090) / 55.43% / 55.43% / **1.81%** / 45.85% |
| **6. macOS Latency (`ux_sys`)** | Steady p50/p95/p99 / Tail p99/max / Ctx256 p95 / Commit p95 / Cold p95 | **0.589/3.749/5.418 ms** / **6.929/8.41 ms** / N/A ms / 0.692 ms / 58.916 ms |
| **7. macOS Memory (`ux_sys`)** | `phys_footprint` steady/peak / Dirty / Clean mmap / Resident peak / Leak Δ | **9.59/11.8 MB** / 9.09 MB / 387.11 MB / 430.55 MB / -0.42 MB |

## Suite 0 Breakdown: External Public Benchmarks (`public_ext`)

| Dataset | N | Top-1 | Top-5 | 1-CER |
|---|---:|---:|---:|---:|
| Metasequoia `sentences_v1` (Gold) | 60 | **85.00%** | 85.00% | 96.35% |
| Metasequoia `ctx_clause_full` (Gov+Dialog) | 2485 | **71.83%** | 71.91% | 93.76% |
| Metasequoia `ctx_word_full` | 2471 | **84.30%** | 91.10% | 90.93% |
| Rime-Compare `weekly_2026_11` (3 issues) | 566 | **70.67%** | 70.67% | 95.06% |
| Rime-Compare `weekly_2026_11_30` (Latest) | 176 | **69.89%** | 69.89% | 94.80% |
| Rime-Compare `zhihu_2026` (Hotlist) | 6228 | **61.27%** | 61.30% | 91.41% |

- `meta_ctx_clause` split: `gov` Top-1 **79.52%** (n=1035) | `dialogue` (CrossWOZ/KdConv/RiSAWOZ) Top-1 **66.34%** (n=1450)

## Suite 1 Breakdown: Deep Semantics & Long Context (`sem_ctx`)

### Minimal Pairs by Category
| Category | Pairs | MP-Both | Side Top-1 |
|---|---:|---:|---:|
| `anaphora_ta` | 20 | 0.00% | 37.50% |
| `clause` | 16 | 0.00% | 37.50% |
| `grammar_de` | 22 | 0.00% | 50.00% |
| `lexical` | 116 | 0.00% | 39.22% |

### Multi-Domain Long-Context Curve
| Context Chars | Top-1 | Top-5 | 1-CER |
|---|---:|---:|---:|
| `0` | 54.33% | 54.33% | 91.41% |
| `64` | 54.33% | 54.33% | 91.41% |
| `256` | 54.33% | 54.33% | 91.41% |
| `512` | 54.33% | 54.33% | 91.41% |

## Suite 3 Breakdown: Input Robustness (`robust_in`)

### Single-Typo by Empirical Desktop QWERTY Error Kind
| Error Kind | N | Top-1 | Top-5 | 1-CER |
|---|---:|---:|---:|---:|
| `cognitive_phonetic` | 12 | 8.33% | 8.33% | 82.44% |
| `col_diag_neighbor_sub` | 83 | 0.00% | 0.00% | 52.10% |
| `insert_neighbor_or_double` | 38 | 0.00% | 0.00% | 52.57% |
| `mirror_hand_sub` | 44 | 0.00% | 0.00% | 55.50% |
| `omit_any` | 53 | 9.43% | 9.43% | 65.92% |
| `row_neighbor_sub` | 183 | 0.00% | 0.00% | 54.09% |
| `transpose_cross_boundary` | 33 | 0.00% | 0.00% | 29.56% |
| `transpose_intra` | 54 | 16.67% | 16.67% | 64.86% |

### Orthogonal 2×2×2 Matrix (`style | fuzzy | noise`)
| Cell | N | Top-1 | Top-5 | 1-CER |
|---|---:|---:|---:|---:|
| `full|none|clean` | 120 | 66.67% | 66.67% | 93.05% |
| `full|none|typo` | 120 | 3.33% | 3.33% | 52.53% |
| `full|southern_cn|clean` | 120 | 5.00% | 5.00% | 52.68% |
| `full|southern_cn|typo` | 120 | 0.00% | 0.00% | 13.10% |
| `mixed_abbrev|none|clean` | 120 | 8.33% | 8.33% | 44.50% |
| `mixed_abbrev|none|typo` | 120 | 0.00% | 0.00% | 24.96% |
| `mixed_abbrev|southern_cn|clean` | 120 | 1.67% | 1.67% | 13.75% |
| `mixed_abbrev|southern_cn|typo` | 120 | 0.00% | 0.00% | 7.89% |

### Abbreviation Patterns (`Full Top-1` = same clauses typed in full)
| Cell | N | Top-1 | Top-5 | Length Violation | Full Top-1 |
|---|---:|---:|---:|---:|---:|
| `full` | 1482 | 71.86% | 72.00% | 1.15% | 71.86% |
| `one_syllable` | 1482 | 30.77% | 31.11% | 50.81% | 71.86% |
| `one_word` | 1167 | 23.65% | 24.25% | 53.21% | 72.75% |
| `common_words` | 683 | 10.40% | 10.54% | 53.00% | 70.57% |
| `word_tail` | 1467 | 20.31% | 21.00% | 54.46% | 72.12% |
| `initials` | 408 | 19.85% | 25.98% | 3.92% | 85.29% |

## Promotion Rubric Evaluation (`config/gating_rubric.json`)

| Dimension | Gate | Measured | Status |
|---|---|---:|---|
| A. Public External | Public External Combined Top-1 >= 80% | `71.38%` | **FAIL** |
| B1. Semantics | Positive Long-Context Gain Delta(0->256) > 0 | `0.00%` | **FAIL** |
| B2. Lexicon | Pure-ZH False-English Intrusion Rate (FEIR) <= 0.5% | `0.00%` | **PASS** |
| B3. Typo & Clean | Clean-Input Reading-Violating False-Correction Rate <= 0.15% | `0.00%` | **PASS** |
| B3. Typo & Clean | Southern Fuzzy-ON Clean Regression <= 3.0 pp | `N/A` | **N/A** |
| B5. Personalization | Cross-App nil-Context Isolation >= 95% | `100.00%` | **PASS** |
| B5. Personalization | Post-Commit Clean Anchor Drift |Delta Top-1| <= 0.2 pp | `0.00%` | **PASS** |
| B5. Personalization | Accidental Wrong-Commit Pollution Rate <= 2.0% | `100.00%` | **FAIL** |
| B6. UX & Perf | Clean Full-Pinyin Unrecoverable Failure Rate (UFR) <= 1.0% | `1.81%` | **FAIL** |
| B6. UX & Perf | Steady Full-Pinyin Keystroke p99 <= 16.6 ms (60Hz frame budget) | `5.418` | **PASS** |
| B6. UX & Perf | Worst-Tail Keystroke max <= 35.0 ms | `8.410` | **PASS** |
| B6. UX & Perf | Cold Open + First Keystroke p95 <= 100 ms | `58.916` | **PASS** |
| B6. UX & Perf | macOS phys_footprint Steady <= 60 MB | `9.590` | **PASS** |
| B6. UX & Perf | Sustained Commit Memory Leak Delta <= 5.0 MB | `-0.420` | **PASS** |

