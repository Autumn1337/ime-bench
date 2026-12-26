<div align="center">

# ime-bench

**An engine-agnostic, black-box benchmark suite, wire protocol, and decontamination toolkit for Chinese Pinyin Input Method Engines.**

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/Autumn1337/ime-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/Autumn1337/ime-bench/actions/workflows/ci.yml)
[![Protocol](https://img.shields.io/badge/protocol-ime--bench--proto%2F1-0f172a)](docs/protocol.md)
[![Core Suite](https://img.shields.io/badge/core_suite-blind--core--v2.7-1e40af)](#track-a-core-blind-suite-blind-core-v27)
[![Usability Gauntlet](https://img.shields.io/badge/gauntlet-750_items-047857)](#track-b-6-pillar-usability-gauntlet-750-items)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776ab)](#quick-start)
[![License: MIT](https://img.shields.io/badge/license-MIT-475569)](LICENSE)

[Why ime-bench](#why-ime-bench) · [Architecture](#architecture) · [Benchmark Tracks](#benchmark-tracks) · [Reference Baselines](#reference-baselines) · [Quick Start](#quick-start) · [Wire Protocol](#plug-in-your-own-ime-ime-bench-proto1) · [Integrity](#anti-contamination-and-integrity) · [Citation](#citation)

</div>

---

## Why ime-bench?

Most Chinese IME evaluations measure clean, context-free Top-1 accuracy on static sentence lists. That single number hides the failure modes users hit every day:

1. **Clean sentences mask real typing noise.** A decoder that scores above 80% on spotless full Pinyin can drop below 25% when a user mixes syllable abbreviations (`taxzsuishuygbuxiaoleba`), transposes two keys (`zuotina`), or types with a southern accent.
2. **Self-referential word lists test storage, not decoding.** Testing an IME against sentences annotated by its own dictionary or G2P rules inflates accuracy. `ime-bench` uses independent blind suites cross-checked by two external G2P models (`g2pW` and `pypinyin`), locked by SHA-256 checksums, and paired with a streaming 8/10-gram decontamination scanner.
3. **Accuracy without interactive UX and systems budgets breaks desktop feel.** An engine that exceeds a 16.6 ms 60 Hz frame budget at p99, rewrites settled prefixes mid-sentence, swallows characters on abbreviations, leaks context across applications, or creeps in memory fails on a real machine.
4. **Tight engine coupling blocks fair comparison.** `ime-bench` never links against your engine. It speaks `ime-bench-proto/1` (16 UTF-8 JSON-Lines commands over `stdin` and `stdout`), so any engine (C, C++, Rust, Python, Go, Swift, librime, n-gram, or neural) runs through the exact same harness with zero IPC overhead in latency measurements.

---

## Architecture

```mermaid
flowchart LR
    subgraph Drivers["Evaluation Drivers (Python stdlib)"]
        R["runner.py\nCore Blind Suite (v2.7)"]
        G["tools/usability_gauntlet.py\n6-Pillar Gauntlet (750)"]
        B["tools/public_board.py\n7-Edition Leaderboard"]
        D["tools/decontaminate.py\n8/10-gram Audit"]
    end

    subgraph Wire["Black-Box Wire Boundary"]
        P["ime-bench-proto/1\n16 JSONL ops over stdio\nin-process ns clock + OS memory"]
    end

    subgraph Adapters["Pluggable IME Adapters"]
        A1["adapters/reference_adapter.py\nZero-dep Python template"]
        A2["adapters/rime_adapter.c\nlibrime (Rime Ice / Frost / Wanxiang)"]
        A3["Your Engine Adapter\nRust / C++ / Python / Go"]
        A4["adapters/mac_native_harness.py\nOpt-in Quartz CGEvent (mac-native-500)"]
    end

    subgraph Outputs["Artifacts & Gating"]
        O1["Paired JSON + Markdown Scorecards"]
        O2["50 Declarative Promotion Gates"]
        O3["--compare-baseline Diff & CI Exit Code"]
    end

    R --> P
    G --> P
    B --> P
    P --> A1
    P --> A2
    P --> A3
    R --> O1
    R --> O2
    R --> O3
    G --> O1
```

**Process and timing isolation.** Stateless accuracy suites (`public_ext`, `sem_ctx`, `lex_open`, `robust_in`) and isolated personalization scenarios (`person_safe`) execute in a reusable parallel worker pool (`--workers N`) and tear down completely before `ux_sys` starts. `ux_sys` then runs single-threaded in a fresh, uncontended adapter process so tail latency and memory numbers reflect desktop behavior without cross-process contention.

---

## Benchmark Tracks

`ime-bench` ships four complementary evaluation tracks from one repository:

| Track | Entrypoint | Scope | Scoring & Gating |
|---|---|---|---|
| **Core Blind Suite** (`blind-core-v2.7`) | `runner.py` | 6 suites: external public corpora + semantics, lexicon, typos/abbrev/fuzzy, personalization safety, interactive UX, latency & memory | 0–100 composite score (40% external + 60% internal across 8 pillars) + **50 declarative gates** (42 hard, 8 advisory) |
| **Usability Gauntlet** | `tools/usability_gauntlet.py` | **750 zero-overlap blind items** across 6 high-discrimination daily-typing failure modes | 0–100 Usability Index across 6 independent dimensions |
| **Public Leaderboard** | `tools/public_board.py` | Exact reproduction of 7 historical `rime-schema-compare` editions (Weekly, Zhihu, Desktop commercial IMEs) | Cold-start Top-1 sentence & character accuracy vs published rivals |
| **macOS Native Harness** | `adapters/mac_native_harness.py` | **500 stratified items** (`suites/mac_native_500.json`) driven through `MacNativeHost.swift` + Quartz `CGEvent` | Opt-in black-box Top-1 & `1-CER` for closed-source macOS Pinyin IME |

### Track A: Core Blind Suite (`blind-core-v2.7`)

The core suite scores **8 weighted pillars** defined declaratively in [`config/gating_rubric.json`](config/gating_rubric.json) and loads every dataset from [`suites.json`](suites.json):

| Pillar | Suite | Group | Weight | Datasets & Exact Counts | Primary Metrics |
|---|---|---|---:|---|---|
| **A1. Public Metasequoia** | `public_ext` | External | 20% | `sentences_v1` (60), `ctx_clause_full` (2,485), `ctx_word_full` (2,471) | Top-1, Top-5, `1-CER`, `gov` vs `dialogue` split |
| **A2. Public Rime-Compare** | `public_ext` | External | 20% | `weekly_2026_11` (566), `weekly_2026_11_30` (176), `zhihu_2026` (6,228) | Top-1, Top-5, `1-CER` |
| **B1. Semantics & Context** | `sem_ctx` | Internal | 12% | `minimal_pairs` (174 pairs / 348 items), `long_cloze` (600 items × 4 lengths) | `MP-Both`, `Long-Ctx(0/64/256/512)` Top-1, `Δ(0→256)` |
| **B2. Open Lexicon & Mixed** | `lex_open` | Internal | 7% | `entities` (436: 77 modern 2024–2026, 15 idioms, 230 23-initial, 114 GB18030), `mixed_alnum` (200) | Entity T1/T5, Rare `Reach@30`, Mixed `1-CER`, Pure-ZH `FEIR` |
| **B3. Typo & Clean Guard** | `robust_in` | Internal | 10% | `single_typo` (500 across 8 QWERTY error kinds), `multi_typo` (200), `clean_guard` (500), `colloquial_seg` (129) | Single/Multi-Typo `1-CER` & T1/T5, Reading-Violating False-Correction Rate |
| **B4. Abbrev & Fuzzy Matrix** | `robust_in` | Internal | 10% | `abbrev` (1,482 clauses × 6 patterns = 6,689 inputs), `orthogonal` (960 = 8 cells × 120) | Mixed-Abbrev 4-Pattern Mean T1, Length-Violation (Anti-Swallow), `2×2×2` Matrix, Southern Fuzzy Recovery & Clean Regression |
| **B5. Personalization & Safety** | `person_safe` | Internal | 6% | `scripts` (30 1-shot, 20 atomic forget, 25 cross-app `nil`, 3 anti-pollution + 250-commit drift) | Matched `+1/+10` Recall@1, Atomic Forget Precision/Collateral, Cross-App `nil` Isolation, Cross-App Learning, Wrong-Commit Pollution, Clean Drift |
| **B6. Interactive UX & Systems** | `ux_sys` | Internal | 15% | `workload` (409: 276 full, 68 mixed-abbrev, 15 worst-tail, 50 focus-ctx) + orthogonal stress + 5 cold runs + 500 leak commits | Full & Mixed-Abbrev Space Commit, Top-3, Page-1, `MRR@5`, `KSPC`, `UFR`, Prefix Churn, 13 Latency Buckets (`key_true_tail` p99), `phys_footprint` & Leak Δ |

<details>
<summary><strong>Deep dive: QWERTY error taxonomy, 6 abbreviation patterns, and 13 latency buckets</strong></summary>

- **8 Empirical Desktop QWERTY Typo Classes (`config/keyboard_qwerty.json`):** `row_neighbor_sub`, `col_diag_neighbor_sub`, `mirror_hand_sub`, `omit_any`, `insert_neighbor_or_double`, `transpose_intra`, `transpose_cross_boundary`, and `cognitive_phonetic`.
- **Orthogonal `2×2×2` Matrix (`suites/robust_in_orthogonal.jsonl`):** Every combination of `{full, mixed_abbrev} × {none, southern_cn} × {clean, typo}` (120 items per cell, 960 total), plus a paired clean control testing fuzzy-OFF vs fuzzy-ON regression.
- **6 Realistic Abbreviation Patterns (`suites/robust_in_abbrev.jsonl`):** The same clause pool typed six ways: `full` (control, 1,482), `one_syllable` (1,482), `one_word` (1,167), `common_words` (683), `word_tail` (1,467), and `initials` (408). Every cell tracks Top-1, Top-3, Top-5, `MRR@5`, and **length-violation rate** (detecting engines that silently drop syllables or swallow characters).
- **13 Latency Buckets (`ux_sys`):** `key_steady_clean`, `key_mixed_abbrev`, `key_typo_fuzzy_ctx`, `key_worst_tail`, combined `key_true_tail` (~14.5k keystrokes), `focus_set_context_64`, `focus_set_context_256`, `select_total`, `prefix_lock` (mid-sentence recompute), `commit_and_learn` (final commit), `_mixed_abbrev` variants, and `cold_open_first_key` (5 cold spawns).
- **Interactive Page-1 Metrics:** `space_commit_rate` (rank 1), `top3_rate`, `page1_reachability` (ranks 1–5), `page1_mrr` (fixed-denominator MRR so promoting a hit never penalizes rescue), `rescue_rate` (diagnostic on Top-1 misses), `KSPC`, `UFR` (unrecoverable failure rate), and `top1_churn` (non-monotonic settled-prefix rewrites).

</details>

### Track B: 6-Pillar Usability Gauntlet (750 items)

The Usability Gauntlet (`gauntlet/`, schema `ime-bench-usability-gauntlet/1`) targets six blind spots where benchmark accuracy diverges sharpest from human typing satisfaction. Every dataset is SHA-256 locked in [`gauntlet/manifest_audit.json`](gauntlet/manifest_audit.json) and shares zero overlap with the core blind suites.

| # | Dimension | Items | Weight | What It Measures |
|---|---|---:|---:|---|
| **1** | `bilingual_natural` | 200 | 18 pts | All-lowercase CN+EN mixed typing (`zhegebugzenmexiu`, `fageofferkankan`, 120 positive) paired with pure-Chinese collision guards (80 negative, `FEIR`). |
| **2** | `context_entity_relay` | 80 | 16 pts | Zero-shot recall of unfamiliar names, places, products, and camelCase terms seen in cursor context across full & abbreviated spelling, plus strict cross-app `nil`-context isolation. |
| **3** | `camouflaged_typo` | 180 | 16 pts | 1-edit typos that still form legal Pinyin syllables (`baio`, `yign`, `zuotina`, 100 typo) paired with low-frequency clean words guarding against false over-correction (80 clean). |
| **4** | `cross_domain_mixed` | 160 | 20 pts | Four balanced domains (`chat`, `news_gov`, `tech_office`, `zhihu_long`, 40 each) evaluated in `clean`, `mixed_abbrev`, and `mixed+typo`, scoring both macro average and worst-domain floor. |
| **5** | `switchless_accent` | 80 | 14 pts | Default fuzzy-**OFF** recovery for flat/retroflex (`z/zh`, `c/ch`, `s/sh`) and front/back nasal (`an/ang`, `en/eng`, `in/ing`) accents, paired with a standard-Pinyin control. |
| **6** | `orthogonal_rescue` | 50 | 16 pts | Candidate bar diversity when Top-1 misses: useful prefix rescue in ranks 2–5, tail-clone ratio (penalizing near-duplicate slots), and interactive `UFR` across full, mixed-abbrev, and single-typo modes. |

---

## Reference Baselines

Two verified scorecards are included under [`results/`](results/) as architectural reference points: an open-source statistical/octagram engine (**Rime Wanxiang**, evaluated via `adapters/rime_adapter.c`) and a neural Chinese IME (**Feibai**). Both were measured on **Apple M5 / Darwin 27.2.1 (arm64)** through `ime-bench-proto/1`.

| Metric | Rime Wanxiang ([scorecard](results/rime_wanxiang_v22.md)) | Feibai ([scorecard](results/feibai_ref_v26.md)) |
|---|---:|---:|
| **Architecture & Suite Version** | Statistical + Octagram (`blind-core-v2.2`) | Neural LM + Denoiser (`blind-core-v2.6`) |
| **Declared Capabilities** | `context: false`, `fuzzy: false`, `forget: true` | `context: true`, `fuzzy: true`, `app_bucket: true` |
| **Weighted Composite Score** *(suite-version native)* | `54.65 / 100` *(Ext 71.38 · Int 43.49)* | `84.73 / 100` *(Ext 90.00 · Int 81.21)* |
| **Shared-Metric Score** *(current rubric, 74.00 max)* | `42.85 / 74.00` | `63.85 / 74.00` |
| `public_ext` Combined Top-1 *(Metasequoia / Rime-Compare)* | `71.38%` *(78.20% / 64.56%)* | `90.00%` *(90.50% / 89.50%)* |
| `sem_ctx` Minimal-Pair `MP-Both` / `Long-Ctx(256)` Top-1 | `0.00%` / `54.33%` *(Δ +0.00 pp)* | `75.29%` / `85.50%` *(Δ +14.67 pp)* |
| `lex_open` Modern Entities Top-1 / Pure-ZH `FEIR` | `71.43%` / `0.00%` | `94.81%` / `0.00%` |
| `robust_in` Single-Typo `1-CER` *(Top-1)* | `54.98%` *(3.00%)* | `94.92%` *(66.60%)* |
| `robust_in` Mixed-Abbrev 4-Pattern Top-1 *(Length Violation)* | `21.28%` *(52.87%)* | `70.28%` *(7.35%)* |
| `ux_sys` Full-Pinyin Space Commit / Page-1 / `UFR` | `55.43%` / `55.43%` / `1.81%` | `88.04%` / `96.01%` / `0.72%` |
| `ux_sys` Steady Keystroke Latency `p50` / `p99` | **`0.59 ms`** / **`5.42 ms`** | `2.59 ms` / `10.65 ms` |
| `ux_sys` Darwin `phys_footprint` steady / peak | **`9.59 MB`** / **`11.80 MB`** | `30.22 MB` / `51.53 MB` |

> **Cross-version note.** Native composite totals across different suite versions (`v2.2` vs `v2.6`) are not directly subtractable because later versions added mixed-abbreviation UX and first-page MRR weights. Always use `runner.py --compare-baseline <old.json>` to rescore both runs on their exact shared metric intersection (reported above as `42.85` vs `63.85` out of `74.00` shared points). Notice also the real engineering trade-off: Rime Wanxiang uses 3× less steady memory and delivers sub-millisecond median keystroke latency, while neural context modeling and denoising drive the gains in context disambiguation, typo recovery, and mixed abbreviation.

---

## Quick Start

`runner.py` and `tools/usability_gauntlet.py` require **Python 3.9+ standard library only**, with no `pip install` needed for the core harness.

### 1. Run a 5-second smoke test (zero dependencies)

Test the entire harness immediately with the bundled reference Python adapter:

```bash
# Core internal suites (sampled to 5 items per dataset)
python3 runner.py \
  --name reference_demo \
  --adapter-cmd "python3 adapters/reference_adapter.py" \
  --only sem_ctx,lex_open,robust_in,person_safe,ux_sys \
  --limit 5 \
  --out-json out/demo.json \
  --out-md   out/demo.md

# 6-Pillar Usability Gauntlet (sampled)
python3 tools/usability_gauntlet.py \
  --name reference_demo \
  --adapter-cmd "python3 adapters/reference_adapter.py" \
  --limit 5 \
  --out-json out/gauntlet_demo.json \
  --out-md   out/gauntlet_demo.md
```

### 2. Fetch external public benchmarks (`public_ext`, optional)

External third-party corpora (`metasequoiaime/chinese-ime-lm` and `gaboolic/rime-schema-compare`) are fetched on demand rather than redistributed in git. Pull them with one command:

```bash
uv run --with pypinyin python3 external/fetch_and_build.py
```

Once fetched into `external/`, running `runner.py` with `--only all` (the default) evaluates both External (40%) and Internal (60%) pillars for a full 100-point scorecard.

### 3. Benchmark any Rime schema (`librime`)

Build the native C11 `rime_adapter` (auto-discovers Squirrel on macOS, Homebrew, or system `librime` on Linux) and run against any Rime user directory. `runner.py` automatically clones a clean temporary userdir with zero `.userdb` pollution:

```bash
./build_adapters.sh

python3 runner.py \
  --name rime_ice \
  --rime-user-dir "/path/to/rime/user" \
  --rime-shared-dir "/Library/Input Methods/Squirrel.app/Contents/SharedSupport" \
  --rime-schema rime_ice \
  --out-json out/rime_ice.json \
  --out-md   out/rime_ice.md
```

### 4. Compare against a baseline and enforce CI gates

```bash
python3 runner.py \
  --name my_engine_v2 \
  --adapter-cmd "./my_ime_adapter --model weights.bin" \
  --compare-baseline results/my_engine_v1.json \
  --require-pass \
  --out-json out/v2.json \
  --out-md   out/v2.md
```

- `--compare-baseline` rescores both runs under the current rubric on shared metrics and enforces `no_regression` guards.
- `--require-pass` exits non-zero if the run is `INCOMPLETE` (e.g., sampled with `--limit` or `--fast-dev`) or if any `hard` gate fails.

### 5. Reproduce the 7-edition public leaderboard

```bash
uv run --with pypinyin python3 tools/public_board.py \
  --adapter-cmd "./my_ime_adapter" \
  --name my_engine \
  --out out/public_board
```

### 6. Opt-in macOS Native Pinyin evaluation (`mac-native-500`)

Never runs automatically in headless or CI mode. Verify the 500-item subset first, then run in a clean desktop session with explicit opt-in:

```bash
python3 adapters/mac_native_harness.py                # dry-run verification
./build_adapters.sh --with-mac-native                 # compiles bin/MacNativeHost
uv run --with pyobjc-framework-Quartz python3 adapters/mac_native_harness.py \
  --i-understand-gui-focus \
  --out-json out/mac_native_500.json
```

---

## Plug In Your Own IME (`ime-bench-proto/1`)

Wrap your engine in any language by reading one UTF-8 JSON object per line on `stdin` and writing one JSON response per line on `stdout`. Start by copying [`adapters/reference_adapter.py`](adapters/reference_adapter.py) (~180 lines) or [`adapters/rime_adapter.c`](adapters/rime_adapter.c).

### Protocol commands at a glance

| Group | Commands (`op`) | Purpose |
|---|---|---|
| **Lifecycle & Metadata** | `ping`, `reset_session`, `mem_stats`, `quit` | Declare `capabilities`, cold `open_ns`, rebuild clean session, read OS memory (`phys_footprint` / RSS) |
| **Context & Modes** | `set_context`, `push_external`, `set_fuzzy` | Set cursor-left context (`text: null` tests cross-app clear) + `app_bucket`, append committed text, toggle fuzzy-pinyin masks |
| **Typing & Inspection** | `push_key`, `push_keys`, `backspace`, `clear`, `candidates` | Feed ASCII keystrokes, collect per-key `key_lats_ns` and optional `top1_trace`, inspect Top-K candidates & `preedit` |
| **Commit & Memory** | `select`, `commit`, `commit_raw`, `forget` | Interactive prefix lock / commit, raw preedit commit, atomic forgetting of learned preference |

### Minimal wire exchange

```json
-> {"op":"ping"}
<- {"ok":true,"protocol":"ime-bench-proto/1","name":"my_ime","open_ns":18500000,"capabilities":{"context":true,"fuzzy":true,"forget":true,"app_bucket":true,"push_external":true},"mem":{"phys_footprint":24117248,"peak_phys_footprint":26214400,"dirty":20971520,"clean_mmap":3145728,"resident":24117248}}

-> {"op":"set_context","text":"高等数学里的","app_bucket":"prose"}
<- {"ok":true,"lat_ns":642000}

-> {"op":"push_keys","text":"gongshi","top_k":5,"trace_top1":false}
<- {"ok":true,"absorbed_count":7,"key_lats_ns":[410000,380000,395000,402000,450000,420000,510000],"candidates":[{"text":"公式"},{"text":"公司"},{"text":"共识"}],"preedit":"gongshi","is_composing":true}
```

- **Zero-IPC timing:** Measure `lat_ns` inside the adapter around the engine call only (using `CLOCK_UPTIME_RAW` on macOS, `CLOCK_MONOTONIC` on Linux, or `time.perf_counter_ns()` in Python), excluding JSON parsing and pipe I/O.
- **Honest capability flags:** Engines without context or fuzzy support simply declare `"context": false` or `"fuzzy": false`. Capability-gated checks render as `N/A` when unsupported, and hard-`FAIL` if an adapter claims support while returning missing metrics.

Read the full 16-command schema and invariants in [**`docs/protocol.md`**](docs/protocol.md).

---

## Anti-Contamination and Integrity

1. **Strict blind vs dev split.** Never inspect errors on `suites/` or `gauntlet/` to patch lexicons, rules, or training data. Use the open dev split (`suites/dev_abbrev.jsonl`, 1,003 clauses) with `tools/abbrev_dev.py` for failure analysis:
   ```bash
   python3 tools/abbrev_dev.py --adapter-cmd "./my_ime_adapter" --cell one_word --limit 200
   ```
2. **Independent dual-G2P verification.** Every Hanzi clause in the core blind suite was cross-checked with `g2pW` (BERT contextual polyphone G2P), Mainland Mandarin reconciliation rules (`config/g2p_mainland_reconcile.json`), and `pypinyin`. The audit covers 1,912 clauses (19,613 characters) with zero Taiwan-CPP leaks (`suites/manifest_audit.json`).
3. **SHA-256 checksums & streaming n-gram decontamination.** Both `suites/manifest_audit.json` and `gauntlet/manifest_audit.json` lock exact file hashes. Audit your own training corpora against the blind suites in seconds using the compiled C11 `fast_decontam` binary:
   ```bash
   ./build_adapters.sh
   python3 tools/decontaminate.py \
     --skip-missing-external \
     --train-file /path/to/train_corpus.txt \
     --out out/decontam_audit.json
   ```
4. **Anti-gaming rubric.** Partial runs (`--limit`, `--only`, or `--fast-dev`) never silently renormalize missing pillars up to 100; they carry a prominent `INCOMPLETE` banner and fail `--require-pass`. See [**`docs/methodology.md`**](docs/methodology.md) for full scoring formulas and gate definitions.

---

## Repository Layout

```text
ime-bench/
├── runner.py                    # Core black-box runner (Python stdlib only)
├── suites.json                  # Declarative manifest for blind-core-v2.7
├── build_adapters.sh            # Builds fast_decontam, rime_adapter, optional MacNativeHost
├── adapters/
│   ├── reference_adapter.py     # Zero-dependency 16-op Python reference adapter
│   ├── rime_adapter.c           # Native C11 adapter for librime
│   ├── json_lite.h              # Zero-dependency C JSON parser/writer
│   ├── mem_macos.h              # Darwin phys_footprint + Linux /proc RSS + ns clock
│   ├── MacNativeHost.swift      # Isolated NSTextView host for mac-native-500
│   └── mac_native_harness.py    # Opt-in Quartz CGEvent runner for macOS Pinyin IME
├── config/
│   ├── gating_rubric.json       # 8 weighted pillars & 50 promotion gates
│   ├── keyboard_qwerty.json     # Empirical desktop QWERTY motor-error model
│   ├── fuzzy_profiles.json      # Regional fuzzy-pinyin rule profiles
│   ├── g2p_mainland_reconcile.json
│   └── han_readings.tsv         # Independent BMP Hanzi -> pinyin table
├── suites/                      # Core blind suites (SHA-256 locked) + dev_abbrev.jsonl
├── gauntlet/                    # 6-pillar Usability Gauntlet (750 items, SHA-256 locked)
├── external/
│   └── fetch_and_build.py       # On-demand fetcher for external public_ext benchmarks
├── tools/
│   ├── usability_gauntlet.py    # 6-pillar gauntlet runner & scorecard renderer
│   ├── public_board.py          # 7-edition rime-schema-compare reproducer
│   ├── decontaminate.py         # 8/10-gram decontamination & SHA-256 auditor
│   ├── fast_decontam.c          # C11 multi-GB streaming n-gram scanner
│   ├── abbrev_dev.py            # Open dev-split failure inspector
│   ├── typo_gen.py              # Standalone QWERTY typo, fuzzy & abbrev generator
│   └── ...                      # Suite builders & G2P verifiers
├── results/                     # Reference scorecards (Rime Wanxiang, Feibai)
├── docs/
│   ├── protocol.md              # Full ime-bench-proto/1 wire specification
│   └── methodology.md           # Scoring formulas, 50 gates & decontamination contract
└── tests/                       # Unit & integration tests (zero external IME required)
```

---

## Verification

Run the complete test suite locally (requires no external IME installation):

```bash
python3 -m unittest discover -s tests -v
```

---

## License & Upstream Attributions

- **Code, protocol, tools, and original curated suites:** [MIT License](LICENSE).
- **Third-party corpora and excerpts:** External `public_ext` corpora (`metasequoiaime/chinese-ime-lm` and `gaboolic/rime-schema-compare`) are fetched on demand by `external/fetch_and_build.py` and are not redistributed in this repository. Bundled suites include excerpts from Chinese Wikipedia (CC BY-SA 4.0), PRC government documents (Public Domain), KdConv / CrossWOZ (Apache-2.0), RiSAWOZ (MIT), and Ruan Yifeng's Weekly (issues 400–414). Full per-source attribution is listed in [`NOTICE`](NOTICE).

---

## Citation

If you use `ime-bench` in research, evaluation, or IME development:

```bibtex
@software{khalilgao2026imebench,
  author  = {KhalilGao},
  title   = {ime-bench: An Engine-Agnostic Black-Box Benchmark Suite and Wire Protocol for Chinese Pinyin IMEs},
  year    = {2026},
  url     = {https://github.com/Autumn1337/ime-bench}
}
```
