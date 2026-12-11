[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# EviRecall

**Evidence-aware memory for long-horizon multi-agent tasks.** A three-person NLP course project investigating evidence reuse, stale-memory propagation, and recovery under limited resources.

**Stage (2026-12-11, `solo/full-pipeline`, frozen v4 snapshot `b007e92`): All formal v4 evaluations, dual-provider judge cross-validation, publication figures, and final course deliverables are complete (`125/125` offline unit tests passing with `PYTHONUTF8=1`).** Aggregate metrics and paired SVG+PDF figures are versioned under `results/` (see [`results/eval-registry.json`](results/eval-registry.json)); course deliverables live under `deliverables/` (6-page LaTeX report + PDF, print-ready A1 vector poster PDF, and 4-minute 7-slide talk PDF + script); engineering measurements live in [`docs/engineering-log.md`](docs/engineering-log.md).

### Implemented WP1/WP2/WP3 Components (`module:factory_name`)

- **Memory (`evirecall/memory/`)**:
  - `evirecall.memory.baselines:make_recent_history_memory` — Recent-history baseline
  - `evirecall.memory.baselines:make_bm25_memory` — Immutable SQLite + FTS5 BM25 baseline (WAL + deferred flush)
  - `evirecall.memory.tiered:make_tiered_summary_memory` — Native SQLite + FTS5 tiered provenance summary baseline
  - `evirecall.memory.tiered:make_evirecall_memory` — **EviRecall** (authority-aware validity engine + slot-quota cross-session fusion + ±1 neighbor & bounded raw recovery)
  - `evirecall.memory.tiered:make_evirecall_no_validity_memory` — Legacy ablation (`-validity`, BM25 raw fallback)
  - `evirecall.memory.tiered:make_evirecall_validity_only_off_memory` — Clean ablation (`-validity-only`, keeps full v4 fusion/neighbor pipeline while dropping all validity signals)
  - `evirecall.memory.tiered:make_evirecall_no_recovery_memory` — Ablation (`-recovery`)
  - `evirecall.memory.jev_client:JevClient` — Zero-dependency TypeSafe System One client (`jev-1.14.0`, `RuntimeContext.call` accounting)
- **Agents (`evirecall/agents/`)**:
  - `evirecall.agents.llm:make_deepseek_agent` — OpenAI-compatible DeepSeek/Qwen answer agent routed through `RuntimeContext.call`
  - `evirecall.agents.smurfs:make_smurfs_agent` — Smurfs-style multi-role handoff (`Answer → multi-hop DeepSearch → Selective Verifier → Targeted Recovery`)
  - `evirecall.agents.smurfs:make_smurfs_jev_agent` — Smurfs multi-role agent with TypeSafe Jev System One (`jev-1.14.0`) sufficiency/staleness gate
- **Harness & Analysis (`evirecall/runner/`, `evirecall/evaluation/`)**:
  - Crash-safe concurrent runner (`max_concurrency`), batch source registration (`sources.registered_batch`), $O(\Delta)$ byte-offset JSONL integrity checks, cache-neutral `uncached_cost_usd` ledger, official-prompt & cross-provider judge validation, and offline WP2 error taxonomy.

### Formal v4 Archived Results (`results/eval-registry.json`)

- **RQ1 — Held-Out LongMemEval_S `test` Split (`N=102`, fixed `deepseek-flash`, 8 items / 8,000 chars, 0/816 failures, zero test tuning)**:
  - **`evirecall-full` (+Jev)**: **76.5% micro / 77.8% macro** (GoldRec 91.2%, 51 verifier calls, \$0.121 uncached) vs **`bm25`** 67.6% micro / 69.8% macro (exact McNemar $p=0.0490$), **`tiered-summary`** 36.3% ($p=5.8\times 10^{-9}$), **`recent-history`** 9.8% ($p=1.2\times 10^{-19}$).
  - **Controlled ablations**: `-recovery` collapses **-41.2 pp** (35.3%, $p=1.3\times 10^{-9}$); `-deepsearch` drops **-7.8 pp** (68.6%, $p=0.0386$); `-validity` drops **-4.9 pp** (71.6%); `-jev` matches 76.5% micro / 76.6% macro while Jev cuts LLM verifier calls **-40.7%** (51 vs 86).
  - **Independent Cross-Provider Judge Validation (`scripts/cross_validate_jev_judge.py`, TypeSafe `jev-1.14.0`)**: **94.24% pooled agreement (769/816), Cohen's $\kappa = 0.8848$**, identical system ranking ([`results/lme-test102-v4/comparison.json`](results/lme-test102-v4/comparison.json)).
- **RQ2 — Cross-Role Staleness Stress Suite v2 (`N=40`, 20 update/no-update pairs across `explicit_short`, `long_update_truncation`, `implicit_conflict`)**:
  - **`evirecall-full`**: **100% update accuracy / 100% no-update precision / 0% stale propagation** with **37% fewer verifier calls** than `-jev` (17 vs 27).
  - `tiered-summary` and `-recovery` collapse to **0% (0/5)** on `long_update_truncation` (25% stale propagation); `bm25` and `-validity` drop to **80% (4/5)** on `implicit_conflict` ([`results/stress-v2/comparison.json`](results/stress-v2/comparison.json)).
- **RQ3 — Budget Sensitivity & Concurrency Scaling**:
  - **Budget sweep (`N=24` stratified test, 4k/8k/16k chars)**: `evirecall-full` hits **75.0%** at 8k and holds **75.0%** at 16k while `bm25` peaks at 66.7% and degrades to 62.5% at 16k.
  - **Concurrency & KV-Cache Trap (`N=12`, `w=1/2/4`)**: **1.6x** throughput gain (33.1 → 52.7 tasks/min); provider KV caching drops billed cost **4.5x** (\$0.0065 → \$0.0014) while normalized `uncached_cost_usd` stays invariant at **\$0.0074** ([`results/rq3-v4/comparison.json`](results/rq3-v4/comparison.json)).
- **Publication Figures (SVG + Vector PDF, regenerated via `python scripts/archive_and_plot_v4.py`)**:
  - [`results/figures/fig0_architecture.pdf`](results/figures/fig0_architecture.pdf), [`fig1_test102_ablation.pdf`](results/figures/fig1_test102_ablation.pdf), [`fig2_test102_categories.pdf`](results/figures/fig2_test102_categories.pdf), [`fig3_stress_v2.pdf`](results/figures/fig3_stress_v2.pdf), [`fig4_rq3_budget_cost.pdf`](results/figures/fig4_rq3_budget_cost.pdf).
- **Course Deliverables (`deliverables/`)**:
  - **12/25 Final Report (6-page main body + references)**: [`deliverables/report/main.pdf`](deliverables/report/main.pdf) · [`main.tex`](deliverables/report/main.tex)
  - **12/17 A1 Poster (print-ready vector PDF + blueprint)**: [`deliverables/poster/evirecall_poster_a1.pdf`](deliverables/poster/evirecall_poster_a1.pdf) · [`evirecall_poster_a1.tex`](deliverables/poster/evirecall_poster_a1.tex) · [`poster_content.md`](deliverables/poster/poster_content.md)
  - **12/18 4-Minute Presentation (7-slide 16:9 PDF + timed script & Q&A)**: [`deliverables/presentation/slides_4min.pdf`](deliverables/presentation/slides_4min.pdf) · [`talk_4min_script.md`](deliverables/presentation/talk_4min_script.md)

*(Note on Windows: set `PYTHONUTF8=1` when running `unittest` or CLI commands.)*

Run execution, fixture scoring, and offline summary reconstruction separately. Each output directory must be new:

```bash
python -m evirecall run --config configs/run-fixture.json --output runs/fixture-run
python -m evirecall score runs/fixture-run --expectations fixtures/evaluator/expectations.jsonl --output runs/fixture-scores
python -m evirecall summarize runs/fixture-run --evaluation runs/fixture-scores
```

The `run` configuration selects explicit registered agent and memory backends; unknown names fail before execution output is created. The included configuration uses deterministic fixtures and makes no API calls. Run artifacts retain the planned task IDs, input hashes, per-task results, trace, call ledger, and isolated stores. Scoring runs separately, and missing judgments remain unknown in coverage and success bounds.

For a local LongMemEval JSON file, `prepare-longmemeval SOURCE --revision REVISION --output PREPARED` records provenance and creates separate public tasks and evaluator references; optional `--sha256 HASH` checks the source file. `split-longmemeval PREPARED --output SPLIT` freezes grouped partitions. `export-longmemeval RUN --references REFERENCES --output EXPORTED` creates inputs for the pinned official QA scorer. `import-longmemeval EXPORTED --scores OFFICIAL_RESULTS --output SCORES` replays saved boolean judgments without API calls; explicit `--allow-partial` retains incomplete judging as unknown. These commands do not download the dataset or invoke a paid judge.

M3/M4 harness tooling includes bounded one-query-per-group pilot and held-out manifests (`prepare-pilot --part dev|test`), explicit `module:factory_name` backend loading, read-only `preflight`, and `judge-longmemeval` with `--check` mode and cache-normalized call accounting. See the [pilot handoff guide](docs/pilot-handoff.md) and [WP1 review](docs/review-wp1.md) for templates and held-out evaluation commands; templates keep a zero cost threshold by default.

## Quick start

Use Python 3.11 or later (team default: 3.12) and Git. From the repository root:

```bash
python scripts/setup.py
```

This creates `.venv`, copies `.env.example` only when `.env` does not exist, checks Python/SQLite, runs the tests, and executes three synthetic cases. The core setup uses the Python standard library without package downloads or external model calls; judge transport tests use a local HTTP service. Each smoke run creates a new ignored directory under `runs/`, containing `manifest.json`, `trace.jsonl`, `results.jsonl`, `scores.jsonl`, and `summary.json`. Provider usage is unknown/null; fixture checks do not measure model accuracy or stale-memory recovery.

On Windows, run individual commands with:

```powershell
.venv\Scripts\python.exe -m evirecall doctor
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe -m evirecall smoke
```

On macOS/Linux, use `.venv/bin/python` in place of `.venv\Scripts\python.exe`. Activation and editable installation are optional when running from the repository root. Live adapter dependencies will be selected and pinned when those adapters are implemented; the upstream Smurfs and Jev dependency sets are not installed into the core setup automatically.

To prepare the six pinned upstream source repositories on a teammate's machine:

```bash
python scripts/prepare_sources.py --fetch
python -m evirecall doctor --require-upstreams
```

In the existing course workspace, reuse the downloaded snapshots without network access:

```bash
python scripts/prepare_sources.py --from-library ../library
```

The script creates independent checkouts in ignored `vendor/`, verifies commits from [the source lock](configs/upstreams.json), and leaves an existing changed checkout untouched. It does not install or execute upstream code. Full datasets, LFS payloads, weights, and API access remain separate pilot prerequisites. `.env.example` lists future provider variables; the offline path does not load credentials.

## Start here

- **[English proposal](docs/proposal.md)** — research motivation, selection trade-offs, proposed method, experiments, and named work packages. [Submission PDF](output/pdf/EviRecall_Project_Proposal.pdf) · [LaTeX](docs/proposal.tex).
- **[Execution plan](docs/plan.md)** — ownership, shared interfaces, milestones, report assembly, and verified course requirements.
- **[Team handoff register](docs/team-handoff.md)** — concrete deliverables, owners, pilot dependencies, and integration acceptance (Chinese).
- **[Git and PR collaboration guide](docs/collaboration.md)** — branch setup, reviewing an unmerged PR, and starting the next task (Chinese).

The [reference index](docs/references.md) and [BibTeX](docs/references.bib) support these two documents. Earlier Chinese documents are historical material in [archive](archive/README.md).

## Three work packages

1. **Xiaochen Bai — Memory and Smurfs:** own `evirecall/memory/` and `evirecall/agents/`; build the Jev adapter, Smurfs hooks, intervention, and ablations.
2. **Bijun Zeng — Evidence and errors:** own `evirecall/tasks/`, `fixtures/`, and `evirecall/evaluation/errors/`; build task adapters, evidence labels, and error/recovery analysis.
3. **Chengyu Tang — Benchmark and resources:** own `evirecall/runner/`, score wrappers, CLI, and `configs/`; build reproducible evaluation, usage accounting, and budget/load measurements.

Each member owns code, experiments, analysis, and report sections. The [shared contracts](evirecall/contracts.py) define `TaskInput`, `MemoryBackend`, `EvidencePacket`, `AgentOutput`, `TraceEvent`, and `EpisodeResult`. Public inputs live in `fixtures/public/`; evaluator expectations live separately in `fixtures/evaluator/`. The fixture agent only echoes recent observations and is explicitly labeled in every run.

Start a branch such as `feat/memory-smurfs`, `feat/evidence-errors`, or `feat/benchmark-runner`, make a small PR, and have another member review it. Changes to contracts or shared fixtures need review from both other owners. The [execution plan](docs/plan.md#first-parallel-implementation-tasks) gives each owner a first task and integration boundary.

The [GitHub Actions template](ci/offline-checks.yml) configures offline checks on Linux/Python 3.11 and Windows/Python 3.12. It is not active: the current GitHub credential lacks permission to publish workflow files. Once an authorized maintainer copies it to `.github/workflows/ci.yml`, pushes and PRs will trigger those checks. Until then, run the local setup checks before merging. Local Windows/Python 3.12 checks passed on 28 October 2026; Linux CI has not yet been verified.

Proposed evaluations: cleaned LongMemEval_S and STALE, plus a small MemoryArena action pilot. Existing data are reused; version 1 does not require model training. Dataset availability and final scope are documented in the plan.

## Documents and local resources

Earlier workspace notes refer to a sibling `../library/` directory for downloaded papers and upstream source snapshots. That directory is absent from the current checkout environment; prepare the pinned sources with `scripts/prepare_sources.py --fetch` when needed. Large datasets, model weights, and third-party repositories are not bundled in this project repository.

Edit `docs/proposal.md` and `docs/references.bib`, then regenerate the editable LaTeX/PDF with Python and an existing XeLaTeX installation:

```bash
python scripts/build_proposal.py --pdf
```

The proposal uses connected prose to explain the alternatives and trade-offs, with tables for the team roster and responsibilities. The roster is populated in the Markdown source; its personal details and email links render in blue. Use blank lines for separate paragraphs. The generator also supports standalone headings, `<br>` within table cells, and explicit page breaks.

The proposal is finalized for submission to [Natural Language Processing (CSC5051 / CSC6052 / MDS5110), Fall 2026](https://nlp-course-cuhksz.github.io/). The generated PDF uses a stable filename without a draft version number.

## 简体中文

EviRecall 是三人合作的自然语言处理课程项目，研究长程多智能体任务中的证据复用、过期记忆传播和资源受限下的恢复。项目背景、方法与实验设计见[英文提案](docs/proposal.md)（[提交 PDF](output/pdf/EviRecall_Project_Proposal.pdf) · [LaTeX](docs/proposal.tex)），分工与里程碑见[执行计划](docs/plan.md)。[参考文献索引](docs/references.md)和 [BibTeX](docs/references.bib)提供相关资料，早期中文文档保留在[归档](archive/README.md)。

**当前状态（2026-12-11，`solo/full-pipeline`，冻结 v4 快照 `b007e92`）：所有正式 v4 实验、跨服务商裁判交叉验证、矢量论文图表与最终课程交付物均已完成（`125/125` 离线单元测试通过，`PYTHONUTF8=1`）。**
- **RQ1 留出测试集（LongMemEval_S `test`，102 题，8 条件，0/816 失败）**：`EviRecall Full (+Jev)` 达到 **76.5% micro / 77.8% macro**，显著超越 BM25（67.6%，精确 McNemar $p=0.0490$）、Tiered Summary（36.3%）和 Recent History（9.8%）；独立跨服务商 TypeSafe `jev-1.14.0` 裁判在全部 816 条评判上一致率 **94.24%（Cohen's $\kappa = 0.8848$）**；去除原始恢复暴跌 -41.2 pp，去除 DeepSearch 下降 -7.8 pp（$p=0.0386$），Jev 门控减少 **40.7%** LLM 验证调用（51 vs 86）。
- **RQ2 跨角色过期压力测试 v2（40 题，20 对）**：`EviRecall Full` 在显式短更新、长文档截断与隐式冲突三种机制上均达到 **100% 更新准确率 / 100% 非更新精度 / 0% 跨角色过期传播**（摘要基线在长文档截断上崩塌至 0%，BM25 与去有效性消融在隐式冲突上降至 80%）。
- **RQ3 预算与并发扩展**：8k 字符为帕累托最优点（16k 时 BM25 反而退化，EviRecall 稳定保持 75.0%）；1→4 并发提速 **1.6 倍**，并揭示与修正了服务商 KV Cache 导致的 **4.5 倍**账单失真（同步报告 `uncached_cost_usd`）。
- **课程最终交付物（`deliverables/`）**：6 页正文 LaTeX 报告（[`deliverables/report/main.pdf`](deliverables/report/main.pdf)）、可打印 A1 矢量海报（[`deliverables/poster/evirecall_poster_a1.pdf`](deliverables/poster/evirecall_poster_a1.pdf)）以及 4 分钟 7 页演讲稿与 PPT PDF（[`deliverables/presentation/slides_4min.pdf`](deliverables/presentation/slides_4min.pdf)、[`talk_4min_script.md`](deliverables/presentation/talk_4min_script.md)）。聚合数据与矢量图表归档于 [`results/`](results/eval-registry.json)，工程记录见 [`docs/engineering-log.md`](docs/engineering-log.md)。

### 安装与离线运行

使用 Python 3.11 或更新版本（团队默认 3.12）和 Git，在仓库根目录执行：

```bash
python scripts/setup.py
```

安装脚本创建 `.venv`，仅在 `.env` 不存在时复制 `.env.example`，检查环境并运行测试与三个合成案例。核心流程使用 Python 标准库，不下载依赖或调用外部模型；judge 传输测试使用本地 HTTP 服务。Windows 可使用 `.venv\Scripts\python.exe` 替代下方的 `python`；macOS/Linux 使用 `.venv/bin/python`。

```bash
python -m evirecall doctor
python -m unittest discover -s tests -v
python -m evirecall smoke
python -m evirecall run --config configs/run-fixture.json --output runs/fixture-run
python -m evirecall score runs/fixture-run --expectations fixtures/evaluator/expectations.jsonl --output runs/fixture-scores
python -m evirecall summarize runs/fixture-run --evaluation runs/fixture-scores
```

输出目录必须是新目录；重复运行时请更换名称。`run` 使用显式配置的 agent/memory 后端，未知后端直接拒绝；默认配置仅运行 fixture，不调用真实服务。执行与评分分开保存，可在不重新执行任务、不调用 judge 的情况下重算汇总。运行产物保留固定任务清单、输入 hash、逐题结果、调用账本、trace 和隔离存储；失败任务与未完成评分分别统计，未知评分不会被自动记为错误答案。

### LongMemEval 离线工具

以下命令处理已有的本地 JSON 数据，不自动下载数据，也不发起付费评分请求：

```bash
python -m evirecall prepare-longmemeval PATH_TO_LOCAL_JSON --revision DATA_REVISION --output data/prepared
python -m evirecall split-longmemeval data/prepared --output data/split --dev-units 10 --test-questions 100 --seed 0
python -m evirecall export-longmemeval RUN_DIRECTORY --references EVALUATOR_REFERENCES_JSONL --output runs/judge-inputs
python -m evirecall import-longmemeval runs/judge-inputs --scores OFFICIAL_RESULTS_JSONL --output runs/judge-replay
```

转换时可添加 `--sha256 HASH` 核验本地源文件。公开输入与包含答案的 evaluator 文件分开，分组划分用于防止共享历史或证据跨集合。评分回放遵循固定版本官方脚本的布尔标签；如需回放中断后的部分评分，显式添加 `--allow-partial`，剩余评分保留为未知并报告成功率上下界。正式数据版本、划分、模型、预算和实验规模仍需冻结与核查。

### M3/M4 评测与留出集工具

已支持每受保护组至多一题的 dev/test 抽样（`prepare-pilot --part dev|test`）、`module:factory_name` 后端入口、只读 `preflight`、`run_heldout_suite.py`（含 `bm25-smurfs`/`tiered-smurfs` Agent 匹配对照与 `-validity-only` 干净消融），以及带 `--check` 模式和缓存中性成本账本的 `judge-longmemeval`。操作步骤见 [M3 交接说明](docs/pilot-handoff.md) 与 [WP1 评审记录](docs/review-wp1.md)。配置模板默认使用零费用阈值。

### 分工与交接边界

[团队交接登记](docs/team-handoff.md)逐项记录负责人、具体产物、分支/PR/commit、验收与集成状态；[Git 与 PR 协作指南](docs/collaboration.md)提供从新分支、评审到合并的操作步骤。首次真实 LongMemEval pilot 依赖 Xiaochen 的真实 backend 与调用 hooks、Chengyu 的配置和资源准备；Bijun 的 STALE/MemoryArena 交付并行推进，不阻塞该 pilot。

- **Xiaochen Bai：记忆与 Smurfs。** 负责 `evirecall/memory/`、`evirecall/agents/`、Jev 适配器、Smurfs 接入、干预和消融。
- **Bijun Zeng：证据与错误分析。** 负责任务协议、数据与环境交接、证据标签、错误和恢复分析，以及 `evirecall/evaluation/errors/`。
- **Chengyu Tang：评测与资源。** 负责 `evirecall/runner/`、评分封装、CLI、配置、公共 LongMemEval 加载与评分交接、可复现运行、调用费用和预算测量。

公共接口见 [contracts.py](evirecall/contracts.py)。评测底座不替代真实方法适配器、STALE 数据核查或 MemoryArena 环境交付；每位成员仍负责自己的代码、实验、分析和报告部分。公共 schema 或跨模块语义变更需要共同评审。

早期工作区说明中的 `../library/` 在当前环境不存在。项目不打包大型数据集、模型权重或第三方仓库。需要准备固定版本源码时，可运行 `python scripts/prepare_sources.py --fetch`；只有本地确有源码库时才使用 `--from-library ../library`。具体固定版本见[源码锁定清单](configs/upstreams.json)。源码准备不等于数据、依赖或真实服务已可用。
