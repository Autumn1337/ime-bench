<div align="center">

# ime-bench

**引擎无关的中文拼音输入法黑盒评测基准、通信协议与去污染审计工具集**

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/Autumn1337/ime-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/Autumn1337/ime-bench/actions/workflows/ci.yml)
[![Protocol](https://img.shields.io/badge/protocol-ime--bench--proto%2F1-0f172a)](docs/protocol.md)
[![Core Suite](https://img.shields.io/badge/core_suite-blind--core--v2.7-1e40af)](#轨道-a核心盲测套件blind-core-v27)
[![Usability Gauntlet](https://img.shields.io/badge/gauntlet-750_items-047857)](#轨道-b六维真实可用性闯关usability-gauntlet750-题)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776ab)](#快速开始)
[![License: MIT](https://img.shields.io/badge/license-MIT-475569)](LICENSE)

[为什么做 ime-bench](#为什么做-ime-bench) · [架构设计](#架构设计) · [评测轨道](#评测轨道) · [参考基线](#参考基线) · [快速开始](#快速开始) · [接入你的输入法](#接入你的输入法ime-bench-proto1) · [防污染与诚信](#防污染与防作弊机制) · [引用](#引用)

</div>

---

## 为什么做 `ime-bench`？

多数中文输入法评测只测「无错、无前文、全拼整句」的首选正确率。这一个数字掩盖了真实桌面打字中最常见的失效场景：

1. **干净全拼掩盖了真实输入噪声。** 一个在干净整句上首选超过 80% 的解码器，遇到日常混简拼（`taxzsuishuygbuxiaoleba`）、相邻敲错键（`zuotina`）或南方口音时，首选正确率可能骤降到 25% 以下。
2. **用自己的词库出题，测的是查表而不是解码。** 若测试集的注音或词条来自引擎自身词典，准确率会虚高。`ime-bench` 的盲测集独立于任何引擎词库，经双外部注音模型（`g2pW` 与 `pypinyin`）交叉校验、SHA-256 锁定，并提供 C11 高速 8/10-gram 流式去污染审计器。
3. **只看准确率、不设交互与系统预算，无法反映真实手感。** 若引擎 p99 尾延迟突破 60 Hz 帧预算（16.6 ms）、打字途中候选前缀反复跳变、简拼频繁吞字、跨应用前文串味，或长跑内存持续爬升，再高的离线字准也难堪日常使用。
4. **紧耦合评测框架阻碍横向对比。** `ime-bench` 不链接任何输入法代码，所有引擎通过 `stdin`/`stdout` 上的 16 条 UTF-8 JSON-Lines 命令（`ime-bench-proto/1`）接入。无论 C、C++、Rust、Python、Go、Swift、librime 还是神经解码器，均在完全一致的协议与进程内纳秒计时口径下公平评测。

---

## 架构设计

```mermaid
flowchart LR
    subgraph Drivers["评测驱动层（Python 标准库）"]
        R["runner.py\n核心盲测套件（v2.7）"]
        G["tools/usability_gauntlet.py\n六维可用性闯关（750 题）"]
        B["tools/public_board.py\n公开榜单七期复现"]
        D["tools/decontaminate.py\n8/10-gram 去污染审计"]
    end

    subgraph Wire["黑盒通信边界"]
        P["ime-bench-proto/1\nstdio 16 条 JSONL 指令\n进程内纳秒计时 + OS 内存采样"]
    end

    subgraph Adapters["可插拔引擎适配器"]
        A1["adapters/reference_adapter.py\n零依赖 Python 参考模板"]
        A2["adapters/rime_adapter.c\nlibrime（雾凇 / 白霜 / 万象）"]
        A3["自定义引擎适配器\nRust / C++ / Python / Go"]
        A4["adapters/mac_native_harness.py\n可选 Quartz CGEvent（mac-native-500）"]
    end

    subgraph Outputs["输出与门禁"]
        O1["成对 JSON + Markdown 成绩单"]
        O2["50 项声明式发布门禁"]
        O3["--compare-baseline 回归对照与 CI 退出码"]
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

**进程与计时隔离。** 无状态精度套件（`public_ext`、`sem_ctx`、`lex_open`、`robust_in`）与隔离的个人记忆场景（`person_safe`）通过 `--workers N` 并行进程池执行并在结束后彻底销毁；随后 `ux_sys` 在单个全新、无竞争的适配器进程中串行运行，保证按键尾延迟与内存读数不被多进程争抢或前置状态污染。

---

## 评测轨道

一个仓库包含四条互补评测轨道：

| 轨道 | 入口脚本 | 覆盖范围 | 计分与门禁 |
|---|---|---|---|
| **核心盲测套件**（`blind-core-v2.7`） | `runner.py` | 6 大套件：外部公开基准 + 语境消歧、现代词库、错字/简拼/模糊音、个人记忆安全、交互手感、延迟与内存 | 0–100 综合分（外部 40% + 内部 60%，共 8 大支柱）+ **50 项声明式门禁**（42 项硬门禁、8 项观察项） |
| **六维可用性闯关**（Usability Gauntlet） | `tools/usability_gauntlet.py` | **750 题零重合盲测**，直击日常真实打字最影响体感的 6 个高区分度维度 | 0–100 可用性综合分（6 维独立计分） |
| **公开榜单复现**（Public Board） | `tools/public_board.py` | 严格复现 `gaboolic/rime-schema-compare` 历史 7 期（周刊、知乎热榜、含商用输入法的桌面期） | 无前文冷启首选整句准确率与字准，直接对表公开成绩 |
| **macOS 原生输入法对照**（`mac-native-500`） | `adapters/mac_native_harness.py` | **500 题分层子集**（`suites/mac_native_500.json`），经 `MacNativeHost.swift` + Quartz `CGEvent` 注入物理键码 | 显式确认后运行的黑盒 Top-1 与 `1-CER` 对照 |

### 轨道 A：核心盲测套件（`blind-core-v2.7`）

评分规则完全声明在 [`config/gating_rubric.json`](config/gating_rubric.json)，套件路径清单位于 [`suites.json`](suites.json)：

| 计分支柱 | 所属套件 | 分组 | 权重 | 数据集与精确题量 | 核心指标 |
|---|---|---|---:|---|---|
| **A1. 水杉公开基准** | `public_ext` | 外部 | 20% | `sentences_v1`（60）、`ctx_clause_full`（2,485）、`ctx_word_full`（2,471） | Top-1、Top-5、`1-CER`、公文 `gov` / 对话 `dialogue` 拆解 |
| **A2. 周刊与知乎公开基准** | `public_ext` | 外部 | 20% | `weekly_2026_11`（566）、`weekly_2026_11_30`（176）、`zhihu_2026`（6,228） | Top-1、Top-5、`1-CER` |
| **B1. 中文语境与同音消歧** | `sem_ctx` | 内部 | 12% | `minimal_pairs`（174 对 / 348 题）、`long_cloze`（600 题 × 4 档上文） | 同音最小对 `MP-Both`、`0/64/256/512` 字长上下文曲线与 `Δ(0→256)` |
| **B2. 现代实体与开放词库** | `lex_open` | 内部 | 7% | `entities`（436：77 现代实体、15 成语、230 声母分层、114 GB18030 生僻字）、`mixed_alnum`（200） | 目标词 T1/T5、生僻字 `Reach@30`、中英混输 `1-CER`、纯中文误英率 `FEIR` |
| **B3. 全拼纠错与零误纠** | `robust_in` | 内部 | 10% | `single_typo`（500，覆盖 8 类 QWERTY 错键）、`multi_typo`（200）、`clean_guard`（500）、`colloquial_seg`（129） | 单/多错字 `1-CER` 与 T1/T5、干净输入违背读音误纠率 |
| **B4. 真实混简拼与模糊音** | `robust_in` | 内部 | 10% | `abbrev`（1,482 句 × 6 种简拼模式 = 6,689 输入）、`orthogonal`（960 = 8 格 × 120） | 混简拼 4 模式均值 T1、吞字率（长度违规）、`2×2×2` 正交矩阵、南方模糊音召回与干净回退 |
| **B5. 个人记忆与隐私安全** | `person_safe` | 内部 | 6% | `scripts`（30 组 1-shot、20 组原子遗忘、25 组跨应用 `nil`、3 组防污染与 250 次提交漂移） | 配对 `+1/+10` 轮召回、原子遗忘精确度/误伤率、跨应用 `nil` 隔离、跨应用学习、误选污染、锚点漂移 |
| **B6. 空格直出、首页排序与性能** | `ux_sys` | 内部 | 15% | `workload`（409：276 全拼、68 混简拼、15 极端长尾、50 切焦点上文）+ 正交压测 + 5 次冷启 + 500 轮防泄漏 | 全拼与混简拼空格直出、Top-3、首页直达、`MRR@5`、`KSPC`、`UFR`、前缀抖动、13 桶延迟（`key_true_tail` p99）、`phys_footprint` 与内存增量 |

<details>
<summary><strong>展开细节：8 类 QWERTY 错键、6 种简拼模式与 13 个延迟分桶</strong></summary>

- **8 类桌面 QWERTY 实证错键（`config/keyboard_qwerty.json`）：** `row_neighbor_sub`（同行邻键）、`col_diag_neighbor_sub`（同列/斜邻键）、`mirror_hand_sub`（双手镜像键）、`omit_any`（漏键）、`insert_neighbor_or_double`（连击/误触邻键）、`transpose_intra`（音节内换序）、`transpose_cross_boundary`（跨音节边界换序）、`cognitive_phonetic`（认知拼写混淆）。
- **正交 `2×2×2` 矩阵（`suites/robust_in_orthogonal.jsonl`）：** `{full, mixed_abbrev} × {none, southern_cn} × {clean, typo}` 共 8 格、每格 120 题（合计 960 题），外加同一批干净标准全拼在模糊音开/关下的回归对照。
- **6 种真实简拼模式（`suites/robust_in_abbrev.jsonl`）：** 同一句池按 6 种方式输入：`full`（全拼对照，1,482）、`one_syllable`（单音节简拼，1,482）、`one_word`（单常用词简拼，1,167）、`common_words`（全常用词简拼，683）、`word_tail`（词尾简拼，1,467）、`initials`（纯首字母，408），逐格统计 Top-1/3/5、`MRR@5` 与 **吞字率（length violation rate）**。
- **13 个延迟分桶（`ux_sys`）：** `key_steady_clean`、`key_mixed_abbrev`、`key_typo_fuzzy_ctx`、`key_worst_tail`、合并全场景 `key_true_tail`（约 14,500 键）、`focus_set_context_64/256`、`select_total`、`prefix_lock`（锁前缀重算）、`commit_and_learn`（最终上屏）及其混简拼变体，以及 5 次独立冷启动加首键（`cold_open_first_key`）。
- **首页交互指标：** `space_commit_rate`（首位命中）、`top3_rate`、`page1_reachability`（1–5 位命中）、`page1_mrr`（固定分母 MRR，避免把次选提前到首位时反而拉低救回分）、`rescue_rate`（首选错时的首页救回诊断率）、`KSPC`、`UFR`（不可恢复失败率）、`top1_churn`（已稳定前缀的非单调改写率）。

</details>

### 轨道 B：六维真实可用性闯关（Usability Gauntlet，750 题）

可用性闯关（`gauntlet/`，schema `ime-bench-usability-gauntlet/1`）针对「离线跑分不错但真实上手不好用」的六个高区分度痛点设计。全部 6 份数据与核心盲测集零重合，由 [`gauntlet/manifest_audit.json`](gauntlet/manifest_audit.json) 锁定 SHA-256：

| # | 维度 | 题量 | 满分 | 评测核心 |
|---|---|---:|---:|---|
| **1** | `bilingual_natural` | 200 | 18 分 | 全小写自然中英混输（`zhegebugzenmexiu`、`fageofferkankan`，120 正例）+ 易碰撞纯中文防英文误插守卫（80 负例，`FEIR`）。 |
| **2** | `context_entity_relay` | 80 | 16 分 | 光标前文出现陌生人名、地名、产品名或驼峰术语后，零样本全拼与首字母简拼即时召回，并校验跨应用 `nil` 重置 100% 隔离。 |
| **3** | `camouflaged_typo` | 180 | 16 分 | 本身仍构成合法拼音音节的 1-edit 伪装错字（如 `baio`、`yign`、`zuotina`，100 题）+ 低频干净词零误纠守卫（80 题）。 |
| **4** | `cross_domain_mixed` | 160 | 20 分 | 聊天、新闻公文、技术办公、知乎长句四语域均衡（各 40 题），同题测 `clean`、`mixed_abbrev`、`mixed+typo`，同时考核宏观均值与最弱语域底线。 |
| **5** | `switchless_accent` | 80 | 14 分 | 默认**关闭模糊音开关**状态下，平翘舌与前后鼻音的免开关软口音恢复，配对标准全拼零误纠对照。 |
| **6** | `orthogonal_rescue` | 50 | 16 分 | 首选未命中时首页第 2–5 位的有效前缀救援率与尾克隆比例（惩罚满页雷同候选），以及全拼/混简拼/单错字交互式整句完成率与 `UFR`。 |

---

## 参考基线

仓库 [`results/`](results/) 收录了两份实机参考成绩单：开源统计/八元语法引擎 **Rime 万象**（通过 `adapters/rime_adapter.c` 实测）与神经网络输入法 **飞白（Feibai）**。两者均在 **Apple M5 / Darwin 27.2.1（arm64）** 经 `ime-bench-proto/1` 实测。

| 指标 | Rime 万象（[完整成绩单](results/rime_wanxiang_v22.md)） | 飞白 Feibai（[完整成绩单](results/feibai_ref_v26.md)） |
|---|---:|---:|
| **引擎路线与套件版本** | 统计词库 + 八元语言模型（`blind-core-v2.2`） | 神经语言模型 + 双模去噪器（`blind-core-v2.6`） |
| **声明能力** | `context: false`, `fuzzy: false`, `forget: true` | `context: true`, `fuzzy: true`, `app_bucket: true` |
| **套件原生综合分** *(不同套件版本不可直接相减)* | `54.65 / 100` *(外部 71.38 · 内部 43.49)* | `84.73 / 100` *(外部 90.00 · 内部 81.21)* |
| **当前规则共同分项得分** *(满分 74.00)* | `42.85 / 74.00` | `63.85 / 74.00` |
| `public_ext` 公开基准综合 Top-1 *(水杉 / 周刊+知乎)* | `71.38%` *(78.20% / 64.56%)* | `90.00%` *(90.50% / 89.50%)* |
| `sem_ctx` 同音最小对 `MP-Both` / 256 字长上下文 Top-1 | `0.00%` / `54.33%` *(Δ +0.00 pp)* | `75.29%` / `85.50%` *(Δ +14.67 pp)* |
| `lex_open` 现代实体 Top-1 / 纯中文误英率 `FEIR` | `71.43%` / `0.00%` | `94.81%` / `0.00%` |
| `robust_in` 单错字 `1-CER` *(首选 Top-1)* | `54.98%` *(3.00%)* | `94.92%` *(66.60%)* |
| `robust_in` 混简拼 4 模式均值 Top-1 *(吞字率)* | `21.28%` *(52.87%)* | `70.28%` *(7.35%)* |
| `ux_sys` 全拼空格直出 / 首页直达 / `UFR` | `55.43%` / `55.43%` / `1.81%` | `88.04%` / `96.01%` / `0.72%` |
| `ux_sys` 全拼稳态按键延迟 `p50` / `p99` | **`0.59 ms`** / **`5.42 ms`** | `2.59 ms` / `10.65 ms` |
| `ux_sys` Darwin `phys_footprint` 稳态 / 峰值 | **`9.59 MB`** / **`11.80 MB`** | `30.22 MB` / `51.53 MB` |

> **跨版本对比口径。** `v2.2` 与 `v2.6` 的权重表不同（后续版本加入了混简拼交互手感与首页 MRR），跨版本比较务必使用 `runner.py --compare-baseline <旧成绩单.json>` 在共同分项上重算（按当前规则共同满分 74.00 计，两者为 `42.85` 对比 `63.85`）。表中的工程权衡也很清晰：Rime 万象在稳态内存（9.59 MB）与中位延迟（0.59 ms）上明显更轻快；神经网络路线则在上文消歧、错键恢复与混简拼上拉开大幅差距。

---

## 快速开始

`runner.py` 与 `tools/usability_gauntlet.py` 仅依赖 **Python 3.9+ 标准库**，克隆后即可直接运行。

### 1. 五秒零依赖冒烟测试

使用仓库内置的参考 Python 适配器验证整套流程：

```bash
# 核心内部套件抽样运行（每数据集取 5 条）
python3 runner.py \
  --name reference_demo \
  --adapter-cmd "python3 adapters/reference_adapter.py" \
  --only sem_ctx,lex_open,robust_in,person_safe,ux_sys \
  --limit 5 \
  --out-json out/demo.json \
  --out-md   out/demo.md

# 六维可用性闯关抽样运行
python3 tools/usability_gauntlet.py \
  --name reference_demo \
  --adapter-cmd "python3 adapters/reference_adapter.py" \
  --limit 5 \
  --out-json out/gauntlet_demo.json \
  --out-md   out/gauntlet_demo.md
```

### 2. 按需拉取外部公开评测集（`public_ext`，可选）

第三方公开语料（`metasequoiaime/chinese-ime-lm` 与 `gaboolic/rime-schema-compare`）不在仓库内二次分发，可通过脚本一键按需拉取构建：

```bash
uv run --with pypinyin python3 external/fetch_and_build.py
```

拉取完成后，默认运行 `runner.py`（`--only all`）即可跑满外部 40% + 内部 60% 全量 100 分成绩单。

### 3. 评测任意 Rime 方案（`librime`）

编译 C11 原生 `rime_adapter`（自动探测 macOS 鼠须管 / Homebrew 或 Linux 系统 `librime`），`runner.py` 会自动创建干净临时 userdir 避免 `.userdb` 污染：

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

### 4. 基线对比与 CI 硬门禁校验

```bash
python3 runner.py \
  --name my_engine_v2 \
  --adapter-cmd "./my_ime_adapter --model weights.bin" \
  --compare-baseline results/my_engine_v1.json \
  --require-pass \
  --out-json out/v2.json \
  --out-md   out/v2.md
```

- `--compare-baseline` 按当前规则重算双方共同分项，并校验所有 `no_regression` 门禁。
- `--require-pass` 在抽样不完整（如 `--limit` / `--fast-dev`）或任意 `hard` 门禁未通过时返回非零退出码。

### 5. 复现公开榜单七期成绩

```bash
uv run --with pypinyin python3 tools/public_board.py \
  --adapter-cmd "./my_ime_adapter" \
  --name my_engine \
  --out out/public_board
```

### 6. macOS 原生拼音输入法对照（`mac-native-500`，显式启用）

无头或 CI 环境下永不自动触发。先干跑核验题集，再在干净桌面会话显式传入确认开关执行：

```bash
python3 adapters/mac_native_harness.py                # 干跑核验 500 题
./build_adapters.sh --with-mac-native                 # 编译 bin/MacNativeHost
uv run --with pyobjc-framework-Quartz python3 adapters/mac_native_harness.py \
  --i-understand-gui-focus \
  --out-json out/mac_native_500.json
```

---

## 接入你的输入法（`ime-bench-proto/1`）

任意语言只需实现一个从 `stdin` 逐行读 UTF-8 JSON、向 `stdout` 逐行写 JSON 响应的薄封装进程即可接入。建议直接基于 [`adapters/reference_adapter.py`](adapters/reference_adapter.py)（约 180 行）或 [`adapters/rime_adapter.c`](adapters/rime_adapter.c) 改造。

### 16 条协议指令总览

| 分组 | 指令（`op`） | 作用 |
|---|---|---|
| **生命周期与探针** | `ping`, `reset_session`, `mem_stats`, `quit` | 上报 `capabilities` 与冷启 `open_ns`、重建干净会话、采样系统内存（`phys_footprint` / RSS） |
| **上下文与模式** | `set_context`, `push_external`, `set_fuzzy` | 注入光标前文（`text: null` 测跨应用清空）与 `app_bucket`、追加外部已上屏文本、开关模糊音规则 |
| **按键与候选查询** | `push_key`, `push_keys`, `backspace`, `clear`, `candidates` | 喂入 ASCII 键码、返回逐键 `key_lats_ns` 与可选 `top1_trace`、读取 Top-K 候选与 `preedit` |
| **选词与个人记忆** | `select`, `commit`, `commit_raw`, `forget` | 交互式锁前缀/整句上屏、拼音原文上屏、原子遗忘单条偏好 |

### 最小交互示例

```json
-> {"op":"ping"}
<- {"ok":true,"protocol":"ime-bench-proto/1","name":"my_ime","open_ns":18500000,"capabilities":{"context":true,"fuzzy":true,"forget":true,"app_bucket":true,"push_external":true},"mem":{"phys_footprint":24117248,"peak_phys_footprint":26214400,"dirty":20971520,"clean_mmap":3145728,"resident":24117248}}

-> {"op":"set_context","text":"高等数学里的","app_bucket":"prose"}
<- {"ok":true,"lat_ns":642000}

-> {"op":"push_keys","text":"gongshi","top_k":5,"trace_top1":false}
<- {"ok":true,"absorbed_count":7,"key_lats_ns":[410000,380000,395000,402000,450000,420000,510000],"candidates":[{"text":"公式"},{"text":"公司"},{"text":"共识"}],"preedit":"gongshi","is_composing":true}
```

- **零 IPC 计时：** `lat_ns` 必须在适配器进程内仅包裹引擎 API 调用本身（macOS 用 `CLOCK_UPTIME_RAW`，Linux 用 `CLOCK_MONOTONIC`，Python 用 `time.perf_counter_ns()`），排除 JSON 编解码与管道开销。
- **诚实能力协商：** 不支持上下文或模糊音的引擎在 `ping` 中如实声明 `"context": false` 或 `"fuzzy": false`，对应门禁会记为 `N/A`；若声称支持却缺失指标，则直接判 `FAIL`。

完整 16 条命令的字段定义与边界不变量见 [**`docs/protocol.md`**](docs/protocol.md)。

---

## 防污染与防作弊机制

1. **严格的 Blind / Dev 分离。** 严禁读取 `suites/` 或 `gauntlet/` 中的盲测错例来补词表、写特判或塞进训练集。开发调优请使用开放 dev 集（`suites/dev_abbrev.jsonl`，1,003 句）配合 `tools/abbrev_dev.py`：
   ```bash
   python3 tools/abbrev_dev.py --adapter-cmd "./my_ime_adapter" --cell one_word --limit 200
   ```
2. **双外部 G2P 独立交叉校验。** 核心盲测集全部汉字子句经 `g2pW`（BERT 上下文多音字模型）、大陆普通话校准表（`config/g2p_mainland_reconcile.json`）与 `pypinyin` 交叉核验（共审 1,912 句 / 19,613 字，台湾读音泄漏 0 条，详见 `suites/manifest_audit.json`）。
3. **SHA-256 锁定与高速 8/10-gram 去污染审计。** `suites/manifest_audit.json` 与 `gauntlet/manifest_audit.json` 锁定全部文件哈希。用编译后的 C11 `fast_decontam` 可在数秒内扫描数 GB 训练语料并输出重合报告：
   ```bash
   ./build_adapters.sh
   python3 tools/decontaminate.py \
     --skip-missing-external \
     --train-file /path/to/train_corpus.txt \
     --out out/decontam_audit.json
   ```
4. **反刷分门禁。** 使用 `--limit`、`--only` 或 `--fast-dev` 的不完整运行绝不会把缺失支柱静默重归一化到 100 分，报告会标出 `INCOMPLETE` 并在 `--require-pass` 下失败。详细计分公式与 50 项门禁见 [**`docs/methodology.md`**](docs/methodology.md)。

---

## 仓库目录结构

```text
ime-bench/
├── runner.py                    # 核心黑盒评测引擎（零第三方依赖）
├── suites.json                  # blind-core-v2.7 声明式套件清单
├── build_adapters.sh            # 编译 fast_decontam、rime_adapter 与可选 MacNativeHost
├── adapters/
│   ├── reference_adapter.py     # 零依赖 16 指令 Python 参考适配器
│   ├── rime_adapter.c           # librime 原生 C11 适配器
│   ├── json_lite.h              # 零依赖 C JSON 解析/输出头
│   ├── mem_macos.h              # Darwin phys_footprint + Linux /proc RSS + 纳秒时钟
│   ├── MacNativeHost.swift      # mac-native-500 隔离 NSTextView 宿主
│   └── mac_native_harness.py    # 可选 Quartz CGEvent 原生拼音评测驱动
├── config/
│   ├── gating_rubric.json       # 8 支柱权重与 50 项发布门禁
│   ├── keyboard_qwerty.json     # 桌面 QWERTY 实证错键几何与概率模型
│   ├── fuzzy_profiles.json      # 区域模糊音规则配置
│   ├── g2p_mainland_reconcile.json
│   └── han_readings.tsv         # 独立 BMP 汉字读音表（黑盒误纠判定）
├── suites/                      # 核心盲测套件（SHA-256 锁定）与 dev_abbrev.jsonl
├── gauntlet/                    # 六维可用性闯关（750 题，SHA-256 锁定）
├── external/
│   └── fetch_and_build.py       # 外部 public_ext 基准按需拉取构建脚本
├── tools/
│   ├── usability_gauntlet.py    # 六维可用性闯关驱动与报告生成
│   ├── public_board.py          # rime-schema-compare 七期榜单复现
│   ├── decontaminate.py         # 8/10-gram 去污染与 SHA-256 审计器
│   ├── fast_decontam.c          # C11 高速流式 n-gram 扫描器
│   ├── abbrev_dev.py            # 开放 dev 集简拼错例检查器
│   ├── typo_gen.py              # 独立 QWERTY 错键、模糊音与混简拼生成器
│   └── ...                      # 套件构建与双 G2P 校验脚本
├── results/                     # 参考成绩单（Rime 万象、飞白）
├── docs/
│   ├── protocol.md              # ime-bench-proto/1 完整协议规范
│   └── methodology.md           # 计分公式、50 项门禁与防污染契约
└── tests/                       # 单元测试与集成测试（无需安装外部输入法）
```

---

## 本地自检

无需安装任何外部输入法即可运行全部单测：

```bash
python3 -m unittest discover -s tests -v
```

---

## 开源许可与上游数据声明

- **代码、协议、工具与原创精编测试集：** [MIT License](LICENSE)。
- **第三方语料与摘录：** 外部 `public_ext` 评测集（`metasequoiaime/chinese-ime-lm`、`gaboolic/rime-schema-compare`）通过 `external/fetch_and_build.py` 按需从上游拉取，不在本仓库二次分发。内置盲测套件包含来自中文维基百科（CC BY-SA 4.0）、中国政府网公开政策文件（公有领域）、KdConv / CrossWOZ（Apache-2.0）、RiSAWOZ（MIT）及阮一峰《科技爱好者周刊》（第 400–414 期）的摘录。完整来源与许可列表见 [`NOTICE`](NOTICE)。

---

## 引用

如果你在研究、评测或输入法开发中使用了 `ime-bench`：

```bibtex
@software{khalilgao2026imebench,
  author  = {KhalilGao},
  title   = {ime-bench: An Engine-Agnostic Black-Box Benchmark Suite and Wire Protocol for Chinese Pinyin IMEs},
  year    = {2026},
  url     = {https://github.com/Autumn1337/ime-bench}
}
```
