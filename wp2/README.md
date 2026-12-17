# EviRecall · WP2 证据、错误传播与恢复

本目录可独立检查已有结果，重放使用 [EviRecall 固定版本](https://github.com/SatouJotaro/evirecall/tree/1d69458702d64ab58f4b94a36e3e2602c7ccc670) 的代码。以下命令均从包含 `wp2/` 的目录执行。复算统计无需网络、密钥或模型。脚本不会推送文件。

## 给保留 STALE 运行结果的组员

在有 `runs/stale400/` 的仓库根目录执行下方命令。只需 Python 标准库，运行过程不调用模型。

```bash
python wp2/collect_wp2.py --root .
```

只下载 [collect_wp2.py](collect_wp2.py) 放在原实验仓库根目录的同学，可用 `python collect_wp2.py --root .`。请检查生成的 `runs/wp2-review.json`，仅在组内私下共享。详细字段和精简导出选项见 [数据提取说明](team-request.md)。

## 一分钟内复算

建议 Python 3.12。主分析及测试只用标准库。

```bash
python wp2/analyze.py
python wp2/stress.py
python -m unittest discover -s wp2 -p 'test_*.py'
```

| 需要的内容 | 去哪里看 |
|---|---|
| 逐题得分和重放特征 | [1,200 行配对记录](results/probes.jsonl) 与 [分层统计](results/paired.json) |
| 人工复核 | [案例和标注规则](rubric.md)、[选出的 9 个场景](results/review9.json) |
| 需要同学提供的内容 | [数据提取说明](team-request.md)、[独立提取脚本](collect_wp2.py) |
| 压力测试的证据边界 | [v1 与 v2 分开审计](results/stress.json) |
| MemoryArena | [输入与全量复制对照](travel/results/inputs.json)、[第 1 组实测结果](travel/results/pilot.json)、[修复轨迹](travel/results/repair_trace.jsonl) |
| 组内英文报告 | [可直接使用的英文段落](report/insert.tex) 与 [对主分支报告的差异文件](report/wp2-report.patch) |
| 海报插图 | [PNG 高清图](report/STALE-poster.png) 或 [SVG 矢量图](report/STALE-poster.svg)，可用 Matplotlib 运行 `python wp2/report/figure.py` 重建 |
| 中文讲解 | [五页分析简报](report/brief.pdf) 和 [XeLaTeX 源文件](report/brief.tex) |

## STALE 的主要结论

用同一批 400 个场景作配对。开为 `evirecall`，关为 `evirecall-no-recovery`。两者均未启用 Jev，预算均为 8 条、8,000 字符。关组只用摘要，同时关闭 DeepSearch，且在 STALE 上不触发核验。这个对照不能单独识别原文、补搜及核验各自的因果效应。

| 每类 400 题 | 关组 | 开组 | 错变对 | 对变错 | 净变化 | 准确率变化与 95% 区间，百分点 |
|---|---:|---:|---:|---:|---:|---:|
| SR 判断旧状态 | 154 | 117 | 48 | 85 | −37 | −9.25 [−14.75, −3.50] |
| PR 识别错误前提 | 146 | 107 | 46 | 85 | −39 | −9.75 [−15.25, −4.25] |
| PA 按新条件行动 | 40 | 71 | 53 | 22 | +31 | +7.75 [+3.50, +12.00] |
| 共 1,200 题 | 340 | 295 | 147 | 192 | −45 | −3.75 [−7.25, −0.33] |

**旧信息更容易被带回。** SR、PR 中 794/800 道题的检索词与旧参考句的重合数更高。232 道题在首轮回放中从其他匹配状态转成仅能完整匹配旧句。其中 80 题对变错、14 题错变对，答对数从 105 降为 39，净减少 66。其余 568 题净减少 10。232 题里，171 题原先两句都不完整，另 61 题失去了原先匹配的新句。

**行动题能直接用上新细节。** 74 道 PA 题首轮新增完整更新句，27 题错变对、4 题对变错，答对数从 12 升至 35，净增加 23。其余 326 题净增加 8。这 74 题中有 46 题关组已经引用更新所在轮次，却没有完整保留更新句。仅这 46 题就净增加 13。PA 的全部净增中，T1 贡献 26 道，T2 贡献 5 道。

**分清会话、句子和决策。** 团队实际最终证据中，命中更新会话的 PA 题由 232 道增至 239 道，答对数从 38 增至 69，未命中更新会话的正确数均为 2。这个划分来自不同配置各自的最终会话汇总，组内成员可能变化。首轮重放对应另外一个时间点，不能把这两个分组当成同一批题。

**谨慎措辞与评分。** SR、PR 中带“信息不足”类措辞的正确回答由 220 变成 78，其他正确回答由 80 变成 146。团队使用正则识别措辞，不能等同于拒答。针对旧前提明确提出质疑有可能得分，泛泛说不知道并不够。PA 更依赖可执行的具体方案。这一分解与首轮分组可能重叠，不能相加。取得组内文件后用下述命令检查交集。

**统计限制。** 估计按完整场景联合重抽 10,000 次，种子 0。三题型各用双侧精确 McNemar 检验，再对三项做 Holm 校正，均小于 0.002。置信区间未做多重校正，不量化模型换版本或裁判漂移。按场景三问全部通过计算，关组 15 例、开组 14 例。更换为另一轮分层摘要、剔除主对照出现重新评分的两批或逐一去掉每一批，三项方向仍一致。所有事后分组都只作诊断。

## 首轮重放和数据来源

- 原评分来自 [团队结果](https://github.com/SatouJotaro/evirecall/tree/1d69458702d64ab58f4b94a36e3e2602c7ccc670/docs/results)。`inputs/provenance.json` 记录代码和数据文件的版本。`analyze.py` 逐一核验原始结果的 Git blob、8 个配置的三项得分，以及关组按会话命中状态分组后的样本数和答对数。
- [STALEproj/STALE](https://huggingface.co/datasets/STALEproj/STALE/tree/617c51dc200b5ab09970834144c7e51c77959af0) 采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。使用该版本的 `T1_T2_400_FULL.json`。重放调用团队已有 `prepare_stale`，用等价流式写出减少内存，保留公开任务和评测参考的分离。原数据、各人复核内容、案例原文不随代码包发布。
- 重放每个场景的两个配置，同一场景三问历史相同，只读查询。`M_old`、`M_new` 只在检索后用于核对。匹配层次为目标会话、含整句的用户发言来源号、对应会话的证据文本是否连续含完整参考句。文本按 NFKC 规范、大小写折叠、统一空白和标点。整句匹配不能捕捉所有改写，也不能证明模型采用了某句。394/400 个场景能将两句都对齐到用户原话，限于这些场景的两项主要分组计数不变。
- `query_terms` 去重、按团队词表过滤停用词，比较与两条参考句的不同词交集大小。实际检索还有排序、邻近轮次及证据预算，这一指标仅解释查询词与哪条说法更接近。
- [原始评分规则](https://github.com/icedreamc/STALE/blob/ea7d391103a151927cd29d2f01d87597a782bdcb/STALE/Evaluation/judge_prompts.py)与团队调用的裁判模型需分别说明。团队结果不应直接与官方排行榜并列。

如要从头重放，在固定版本仓库根目录执行。要求 SQLite FTS5。用自己的原始文件路径替换示例。需要先重放再应用可选的轨迹补丁，重放会检查代码哈希。

```bash
mkdir -p runs/wp2-local
python wp2/replay.py --repo . --raw /path/to/T1_T2_400_FULL.json --private runs/wp2-local/evidence.json
python wp2/analyze.py
python wp2/review/build.py runs/wp2-local/evidence.json runs/wp2-local/review.html
```

可使用 `--cache runs/wp2-local/prepared` 保留转换结果。`--out` 可把重放文件存到单独目录，默认更新 `wp2/inputs/` 中的重放特征。案例页只在本机读取文件。关掉页面前请导出，重新打开时可导入个人标注。

## 取得团队执行文件之后

[组内数据提取说明](team-request.md)中只请求一份 `runs/wp2-review.json`。默认对 9 个场景保留受限字段的文本，对全部 2,400 次执行仅生成逐题标记及校验值。可以选 `--examples-only` 或 `--first-three` 缩小范围。导出拒绝覆盖已有文件。不要上传运行文件、回答或个人标注到公共仓库。

```bash
python wp2/followup.py runs/wp2-review.json
python wp2/reliability.py runs/wp2-labels-A.json runs/wp2-labels-B.json
python wp2/reliability.py wp2/fixtures/synthetic.json
```

第一条检查逐题评分、数据版本及首轮来源 ID 顺序的摘要校验值。首轮来源两边都匹配的样本才用于首轮交集，另报按最终证据完整句重新分组的结果。封闭式标签不能反推出真实纠错率。第二条是双人一致性。第三条只演示模拟轨迹，不能写入实测结果。若只有 18 或 54 份文本示例，在案例页复核即可。

仓库默认不保存完整初答和补搜后草稿。`optional/drafts.patch` 仅供未来单独补跑。它不会恢复历史数据。可先用 `git apply --check wp2/optional/drafts.patch` 检查，应用后仅当环境变量 `EVIRECALL_WP2_DRAFTS=1` 时记录可见草稿和来源编号，保持文件在组内。不把后补实验合并进原 400 场景评分。

## 压力测试和 Travel

两版压力测试分别读取 [主分支 v1](https://github.com/SatouJotaro/evirecall/blob/1d69458702d64ab58f4b94a36e3e2602c7ccc670/results/stress-v1/comparison.json) 和 [另一分支 v2](https://github.com/SatouJotaro/evirecall/blob/8ca967963e9554e4e297eae955b9cb1efff65d68/results/stress-v2/comparison.json)。前者每种配置 10 对，后者 20 对。v1 的 16 条旧值错误都伴随脚本角色的来源号，其中 7 条公开回答片段直接提及 planner 或 executor。提及不保证采纳，且原片段可能截断。v2 无 Jev 的 EviRecall 在更新组 20/20、BM25 19/20、分层摘要 15/20，无更新均 20/20。9 个配置均没有 `verifier.recovery` 记录。团队原 `recovery_rate` 是更新组准确率的别名。

Travel 使用 [MemoryArena 固定代码](https://github.com/ZexueHe/MemoryArena/tree/6cd9de14b71915e39ac742a20dc33785e14b6aab)和[公开测试输入](https://huggingface.co/datasets/ZexueHe/memoryarena/tree/da1a37c8b19280e18627ca01cf368195a5e1d92e/group_travel_planner)。检查 `travel/source.json` 对应的原始文件和两个 CSV。Travel 试验用 Python 3.13、pandas 2.3.3 和团队 EviRecall 实现。数据读取改成本地 JSONL，保留上游评分实现。全量输入转换可以省略 `--arena`，此时不算复制对照。

```bash
python wp2/travel/adapter.py --repo . --travel /path/to/group_travel_planner/data.jsonl --arena /path/to/MemoryArena
python wp2/travel/pilot.py --repo . --travel /path/to/group_travel_planner/data.jsonl --arena /path/to/MemoryArena
```

第一条把 270 组、1,869 轮转换成团队 `TaskInput`，用团队加载器回读。可加 `--private runs/wp2-local/travel-inputs` 写入一个新目录。`public/tasks.jsonl` 仅含当前请求、基础行程和本次试验的工具名。`evaluator/references.jsonl` 仅供评分。按组隔离、按轮顺序写入已提交的计划，不可向规划器注入前人标准答案。`to_submission` 接受每题一个计划，失败显式记空计划，避免上游只统计已提交的人。此适配器可接任务接口，未在公共 CLI 注册新模型实验。

全量复制对照对每位旅客都交原行程。11/1,869 人通过，正好是评分器没有检测出变化项的 11 人，整组 0/270。10,170 个变化项中有 70 项被判通过。上游 [eval.py](https://github.com/ZexueHe/MemoryArena/blob/6cd9de14b71915e39ac742a20dc33785e14b6aab/env/env_systems/travel_planner_env/eval.py) 用相反顺序传入相似度函数，导致同一对文本在 0.7 阈值两侧。保留上游原分，`inputs.json` 另列例子。该项只用于检查评分口径。

第二条从第 1 组公开要求写出固定规则，调用真实餐厅和住宿数据库，航班沿用公共基础行程。四种条件各 8 轮，先写完四套提交才读取标准答案打分。只用基础行程回退时 5/8，通过历史计划解析 18/18 次前人依赖后 8/8。将 Eric 的第三天午餐仅在工作副本中换成旧值，Zoey 照用，Noah 的晚餐价格门槛跟着变化，降至 6/8。事先指定在 Zoey 处核对原始计划并修正，恢复至 8/8，提交哈希与完整历史组一致。两种注入条件由本组设计。没有运行通用 LLM 规划器，也没有测得 Smurfs 的自主纠错率。完整预测可用 `--private` 另存。约束均分按上游 SPS 计算，整组通过率在上游也缩写为 SR，和 STALE 的 SR 含义不同。

## 报告与验证

[补丁](report/wp2-report.patch)基于上述团队快照，仅修改 `docs/report/report.tex`。先用 `git apply --check wp2/report/wp2-report.patch` 检查。英文整稿为组内审阅稿，仍保留署名贡献和生成式 AI 声明的两处集体确认。没有把手写规则试验并入团队 LLM 主表。复核者须按实际分工确认贡献和 AI 使用内容。

本次检查包括 14 项本地测试、可选补丁开关两种状态各 8 项上游测试、两套报告编译及逐页检查、案例页 27 道题切换和模拟导入导出。真实执行文件、人工标签和新模型补跑均未包含。
