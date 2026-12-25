# STALE 运行数据提取与复核

最终完整导出已收到并通过核对。以下步骤用于复现。

这一步由保留了最后一轮 `runs/stale400/` 的组员执行。只使用 Python 标准库。脚本在本机读取结果，不联网、不调用模型、不修改已有任务。

## 一条命令导出

在本分支的仓库根目录运行以下命令。

```bash
python wp2/collect_wp2.py --root .
```

如果实验记录在另一个已有分支，可直接下载 [单文件脚本](collect_wp2.py) 到那份仓库的根目录，然后运行 `python collect_wp2.py --root .`。也可把 `--root` 改成存有实验记录的仓库路径。无需切换实验所在分支。

## 输出与隐私

- 默认输出为 `runs/wp2-review.json`。检查 `missing` 和 `warnings` 之后，请只在组内私下交给 WP2 负责人。文件含回答、证据原文、部分执行事件和裁判解释。请勿提交到 Git、公开网盘或 Issue。
- 会读取 `runs/stale400/sXX/` 下两种配置的 `results.jsonl`、`trace.jsonl` 以及对应 `-judge/judgments.jsonl`。若存在，读取 `data/processed/stale-full-shards/sXX/` 的版本与评测参考以计算匹配标记。
- 默认导出 9 个场景 × 3 问 × 2 种配置的 54 份案例详情。另对 2,400 次执行计算不含文本的题号、标记和校验值。只需要 54 份文本时加 `--examples-only`。先核对 0035、0119、0223 共 18 份回答时加 `--first-three`。
- 脚本拒绝覆盖已有导出。再次导出可加 `--output runs/wp2-review-2.json`。已有部分分片也能导出，缺失项需按实际数量报告。
- 无须分享 API key、环境配置、原始语料、整份调用账本或模型内部推理。若另外保存了可见的初答及补搜后回答，请按题号、配置、阶段单独提供。没有中间文本的记录标为未知。

## WP2 收到文件后

1. 运行 `python wp2/audit_export.py runs/wp2-review.json --check`，核对完整导出及 54 份案例。只有示例时无法做全量检查。
2. 按 [README](README.md) 生成两份无裁判分数的离线页。分别发给两人，按[标注标准](rubric.md)独立判断。
3. 两份标注齐全后，运行 `python wp2/reliability.py --strict runs/wp2-labels-A.json runs/wp2-labels-B.json`。保留两份原文件，分歧另行讨论。
