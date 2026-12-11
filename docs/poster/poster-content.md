# EviRecall 海报内容稿（草稿 2026-12-11）

海报截止：12-17 17:00；12-18 现场 4 分钟 pitch。课程要求海报写明**问题、baseline、主要结果和一个局限**。模板：课程提供的 Google Slides 样板。下面按版块给出可直接粘贴的英文文案；`[TODO]` 要等 held-out-61 结果出来再填。

---

## 标题栏
**EviRecall: Evidence-Aware Shared Memory for Long-Horizon Multi-Agent Tasks**
Bijun Zeng · Chengyu Tang · Xiaochen Bai — CSC5051 NLP, CUHK-SZ · github.com/SatouJotaro/evirecall

## 1. Problem（左上，配一张三角色示意图）
> The right memory, the wrong decision.

The user cuts the hotel budget from $2400 to $950. The planner recalls the old plan, the executor books it, and the verifier accepts it because two agents agree. Every step cites a real source, but that source is **no longer valid**.

**Question:** can shared memory stop stale evidence from propagating across agent roles, and is the extra checking worth its cost?

## 2. Method（左中，流程图）
`observe → provenance tiers → authority-gated validity → budgeted raw recovery → Answer → (DeepSearch) → Verifier`

- Immutable raw turns (SQLite + FTS5), and every summary keeps its source IDs
- Only user, environment or tool writers are authoritative. A repeated agent claim never gains authority
- Superseded conclusions are kept and labelled, never deleted
- Retrieval stays within a fixed budget (items and characters). An optional TypeSafe Jev gate decides when to verify

## 3. Setup（中上，小字）
- LongMemEval_S cleaned with a grouped, leakage-safe split. **Held-out-61** = one question from each of 61 independent test groups, never seen during development
- Same answer model (DeepSeek) in all conditions. Judge: official LongMemEval prompt, DeepSeek judge (protocol variant)
- **Baselines:** recent history and BM25. **Agent-matched controls:** BM25 and tiered summaries with the same multi-role agent
- Every request is logged: tokens, latency and declared cost

## 4. Main result（中间，最大的图：held-out 柱状图 + 95% CI）
[TODO] Accuracy bars with CIs for: recent history, BM25, BM25+Smurfs, tiered+Smurfs, EviRecall, ablations, Jev.
Headline sentence: [TODO, e.g. "EviRecall vs BM25 with the same agent: +x pts [CI], McNemar p=…"]

## 5. Stale-evidence stress test（右上，复用 fig2_cross_role_stress）
10 update/no-update pairs. Budget: 2 items.

| | Recovery | Stale use ↓ | Unchanged controls |
|---|---:|---:|---:|
| Recent history | 0/10 | 10/10 | 10/10 |
| BM25 | 8/10 | 2/10 | 10/10 |
| **EviRecall** | **10/10** | **0/10** | **10/10** |

## 6. What we learned（右中）
- **Over-invalidation is real.** Invalidating on cue words such as "new", "now" and "actually" dropped dev accuracy from 40% to 10%. Restricting supersession to explicit authoritative updates fixed it.
- **Storage I/O can hide API latency.** Ingesting 537 turns took 93.5 s with per-row commits, against 1 s of API time. WAL with batched commits cut it to 67.5 ms.
- **Cost follows role calls.** EviRecall uses 1.8 requests per question vs 1.0 for BM25. [TODO: $/correct answer on held-out]

## 7. Limitation（右下，必须有）
LongMemEval has no explicit update events, so the validity mechanism is exercised directly only by our author-built stress suite. The judge is a DeepSeek variant, not the official gpt-4o, and n=61 detects only large differences.

---

## 4 分钟 pitch 分配
- 0:00–0:40 讲问题（预算的例子）
- 0:40–1:30 讲方法（指流程图）
- 1:30–2:40 讲主结果，强调 agent 匹配对照和 held-out
- 2:40–3:20 讲压力测试和过度失效的教训
- 3:20–4:00 讲局限和结论

## 图表来源
- `results/figures/fig2_cross_role_stress.svg`（已有）
- held-out 柱状图：跑完 `scripts/run_heldout_suite.py` 后，用 `runs/heldout61/comparison.json` 生成
