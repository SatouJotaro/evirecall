# WP1 评审与集成记录（X-01 至 X-03）

评审日期：2026-12-11。评审人：Chengyu Tang。评审对象：`origin/solo/full-pipeline` @ `369e63b`（包含 `xiaochen/memory-smurfs` @ `d4ef20a` 及 C-01 评测底座 `733b2a3`–`ca9b035`）。集成分支：`tangchengyu/integrate-wp1`。

## 结论

**接受集成。** 代码满足公共 contracts：顶层零参数 factory 可导入，构造不请求服务，每次物理 LLM/Jev 请求都经 `RuntimeContext.call` 记账，不新增第三方依赖。Windows / Python 3.12.0 下全量 unittest：评审时 117 项通过，加入本分支改动后 121 项通过（`PYTHONUTF8=1`）。

**已归档结果只作开发集 pilot，不作方法结论。** 下列问题不是代码错误，但会改变结果的解读，报告必须按此处理。正式比较改用冻结的 held-out 套件（见“后续实验”）。

## 结果解读问题

1. **在同一开发集上迭代。** v1（10%）→ v2（50%）→ v3（60%）→ v3+Jev（70%）都是在同一批 `pilot-10` 的 10 道开发集题目上开发和比较的。n=10 时差 1 题就是 10 个百分点，而且方法是看着这 10 题改出来的。这些数字只能描述开发过程（ENG-005 的设计教训仍然有价值），不能作为泛化证据。
2. **Agent 混淆。** 基线（`recent-history`、`bm25`、`tiered-summary`）用单次调用的 `make_deepseek_agent`；所有 EviRecall 条件用多角色的 `make_smurfs_agent`（每题 1.8–4.2 次请求，基线是 1 次）。"EviRecall vs BM25"的差距同时混入了记忆机制和 agent 流程的效应。held-out 套件新增 `bm25-smurfs` 和 `tiered-smurfs` 两个 agent 匹配对照。
3. **LongMemEval 上不会触发显式有效性路径。** LongMemEval 加载器产生的事件全是 `kind="observation"`，因此 `apply_update` / `_mark_affected_summaries` 在 LME 上从不执行。LME 上 validity 开关唯一的作用，是对检索结果中较新的权威回合打 `current` / `uncertain` 标签，不改变排序和取舍。
4. **`-validity` 消融拿掉的不止 validity。** `enable_validity=False` 时，`retrieve()` 直接返回 BM25 原始命中（`_pack_raw`），同时去掉了跨 session 摘要融合和同 session 邻接扩展。所以 pilot-10 上"Full vs -validity"的差距主要来自融合/邻接，不能归因于有效性过滤。报告必须这样描述。**已处理：** 新增 `make_evirecall_validity_only_off_memory`（`keep_pipeline_without_validity=True`），保留融合/邻接/DeepSearch，只去掉全部 validity 信号；它已作为 `evirecall-validity-only-off` 加入 held-out 套件。原 `-validity` 保留不变，可解读为"去掉 validity + 融合"。
5. **同一张表里混了不同代码版本。** `evirecall-full`、`-validity`、`-recovery` 是用 v2 代码跑的；`evirecall-v3` 和 `evirecall-v3-jev` 是用 v3 代码跑的，而在当前 HEAD 上 `evirecall-full` 与 `evirecall-v3` 已是同一组 factory。held-out 套件要求所有条件出自同一 commit。
6. **压力套件由方法作者自建。** `stress-v1` 的场景、角色标签（`kind="update"`、权威/非权威角色）和评分规则都由 WP1 作者编写，而且只有 EviRecall 会利用这些标签。它适合展示机制是否按设计生效（RQ2 的受控演示），不适合作为独立 benchmark。原计划的 B-03 由 Bijun 交付，现由 WP1 代做，贡献声明里要写明。
7. **Judge 是协议变体。** Judge 用 DeepSeek（请求 `deepseek-chat`，实际返回 `deepseek-flash`），不是官方的 `gpt-4o-2024-08-06`。分数不能称为官方 LongMemEval 成绩（ENG-002 已记录）。
8. **原始运行记录不在仓库里。** `runs/` 被 git 忽略，只有 `results/` 汇总入库，其他成员无法从原始账本独立复算 pilot-10。报告的复现说明要么附上原始运行包，要么注明只能复算 held-out 部分。

费用核对：v3-jev 的请求和 token 多于 v3，费用反而更低。原因是 Jev 按声明价 $0.042/M 输入 token 计费（`parse_jev_usage`，`cost_basis="declared_estimate"`），记账没有问题。报告需注明这是声明价估算，不是 provider 实际账单。

## 本分支的集成改动

- `prepare-pilot --part test`：可从冻结的 held-out 划分中按受保护组抽题（`evirecall/tasks/pilot.py`、`evirecall/cli.py`），manifest 记录 `split_part`。默认值仍是 `dev`，不改变既有行为。
- `scripts/run_heldout_suite.py`：held-out 正式比较套件。8 个核心条件 + 可选 Jev 条件；输出 bootstrap 95% CI、配对差值 CI 和精确 McNemar 检验；未评分或失败的题按错误计入完整分母；中断后可续跑。`--check` 只做离线预检。
- `configs/heldout61/`：上述套件生成的冻结配置（budget 8 items / 8000 chars，与 pilot-10 一致）。
- 测试：`tests/test_pilot.py`（held-out 抽题）、`tests/test_wp1_evirecall.py`（Smurfs + BM25 对照可运行）、`tests/test_heldout_stats.py`（统计函数）。

## 后续实验：held-out-61

在本地重建（数据被 git 忽略）：

```powershell
$env:PYTHONUTF8 = "1"
python -m evirecall prepare-pilot data/processed/longmemeval-s --split data/processed/longmemeval-s-split --output data/processed/longmemeval-s-heldout-61 --max-questions 61 --seed 0 --part test
python scripts/run_heldout_suite.py --check --with-jev
python scripts/run_heldout_suite.py --with-jev
```

重建后应得到以下 SHA-256：

- manifest `98c5e217cba9beb6a9be0424c80f7ca720baf67146a166f14cd67eeff856255f`
- tasks `56aa7e43e289eaa80da2801bb49d90c0ab421f458dd18d3ffe1b9bf0cfd84b48`
- references `abf0adeb4a1c01899e1dde14b9aa2e647707f8b7eec59ed9f999f03735ad40ac`

组成：61 题，分属 61 个不同的受保护测试组。题型为 knowledge-update 15、multi-session 12、single-session-user 10、single-session-assistant 10、temporal-reasoning 9、single-session-preference 5；其中 abstention 1 题。按 pilot-10 的单价估算，每个条件执行约 $0.03–0.12，judge 约 $0.003，8 个条件合计约 $1；每个条件墙钟约 30–40 分钟。

正式解读规则（跑之前就定下，防止看结果后再挑）：

- 主比较：`evirecall` vs `bm25-smurfs`（记忆效应）。次比较：`evirecall` vs `bm25`（端到端效应）。
- 只有配对差值的 95% CI 不含 0、且 McNemar p < 0.05 时，才称"显著优于"；否则报告为"在 n=61 下未检出差异"，并给出点估计和区间。
- 消融：`evirecall` vs `evirecall-validity-only-off` 衡量 validity 信号本身（在 LME 上只剩标注 → Verifier 触发的作用）；vs `evirecall-no-validity` 衡量 validity + 融合的合并效应。
