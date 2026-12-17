# EviRecall · Four-minute group presentation

**Bijun Zeng · Chengyu Tang · Xiaochen Bai**  
*Evidence-Aware Memory for Long-Horizon Multi-Agent Tasks*

英文正文共 418 词，按每分钟 115 词约 3 分 38 秒。每段余下的时间用于指图、强调数字和交接。只读英文正文。中文是理解稿，方括号是台上动作。三位讲者都代表整个团队，可自行分配顺序。

## Where to point · A 精简版指图位置

| 时间 | 海报位置 |
|---|---|
| 0:00–0:46 | 紫金色结果带下方的酒店例子，再指右侧三个研究问题。 |
| 0:46–1:10 | 页面中部的横向条形图，指向 LongMemEval_S 和 STALE 下方的样本量。 |
| 1:10–2:01 | 上半页流程图，从左侧原始记录与摘要，沿箭头指向深紫色的有效性标签和检索预算。 |
| 2:01–2:30 | 流程图右侧的 Draft answer，沿两条箭头分别指向 DeepSearch 和 Verifier。 |
| 2:30–2:59 | 顶部与 BM25 的两组差值，接着指中间条形图的最后两列和下方 71 vs 33。 |
| 2:59–3:28 | 左下消融表的标签与原文行，再指右侧正负条形图。最后回到左表 DeepSearch 和 Jev 两行。 |
| 3:28–4:00 | 右下角的 231/400 案例和限制，再指页脚左侧的结论。 |

**Rehearsal cue.** Pass the pointer at 1:10 and 2:30. Read BM25 as “B M twenty-five”, STALE as “stale” and PA as “P A”. The hotel prices illustrate the problem. All evaluation scores come from the formal tests.

## Presenter 1 | 0:00–1:10 · Problem and tests

*研究问题与评测 · 126 words*

**0:00–0:24**　*[Point to the hotel example.]*

Imagine we lower our hotel budget from three hundred dollars to a hundred and fifty. The planner finds the old itinerary. The executor follows it, and the verifier approves because the agents agree. Everyone can cite a real message. They still spend too much.

> 假设我们把酒店预算从 300 美元降到 150 美元。规划者找回旧行程，执行者照做，验证者看到大家意见一致就放行了。每一步都能引用真实记录，最后还是超出了预算。

**0:24–0:46**　*[Move to the three research questions.]*

Our project, EviRecall, asks how agents can tell which facts still hold. Can shared evidence improve answers across long conversations? Can validity labels help agents spot outdated claims? And which parts of the system are worth the extra calls?

> EviRecall 想解决的问题是，智能体怎么知道一条记录现在还算不算数？我们关心长对话问答能否更准、有效性标签能否识别过时信息，以及哪些组件的收益值得额外调用。

**0:46–1:10**　*[Indicate the two benchmark names, then gesture toward the diagram.]*

We tested recall on LongMemEval and changing facts on STALE. Each STALE scenario asks three questions. Is the old fact still true? Can the agent challenge a false assumption? And can it act on the update? Let’s follow one record through our system.

> LongMemEval 测长期记忆，STALE 测事实变化。每个场景问三件事，旧事实还成立吗，能否质疑错误前提，能否按更新行动？接下来沿着系统图看一条记录怎么走。

## Presenter 2 | 1:10–2:30 · How EviRecall works

*系统如何判断信息是否过期 · 138 words*

**1:10–1:34**　*[Trace the two paths on the left of the system diagram.]*

Here’s the budget change again. We keep both messages in SQLite, along with their source IDs and timestamps. FTS5 indexes the text. Short summaries locate the right conversation. Each summary links back to the original messages, so we can check the exact amount.

> 继续看预算的例子。新旧消息都保存在 SQLite 中，保留来源编号和时间。FTS5 负责全文索引。短摘要用来定位相关会话，再沿着来源链接回到原文核对金额。

**1:34–2:01**　*[Point to the validity labels, then to the evidence box.]*

Now look at the labels. A user, a tool, the system or the environment can change a fact. A planner repeating the old budget adds no authority. We mark evidence as current, uncertain or superseded. We give DeepSeek up to eight records and eight thousand characters, prioritising current, authoritative evidence.

> 看图中间的标签。用户、工具、系统和环境有权更新信息。规划者重复旧预算并不会让它更可信。系统标出当前有效、存疑或已被替代的记录，在最多 8 条、8,000 个字符的预算内优先给 DeepSeek 提供当前有效的权威来源。

**2:01–2:30**　*[Follow the arrows from Answer to DeepSearch and Verifier.]*

The agent answers first. If it reports missing information, DeepSearch tries new queries. When the evidence suggests a conflict, a verifier checks the answer. If it objects, the agent goes back to the original messages and tries again. How often does that change the outcome?

> 先作答。若首答报告信息缺失，DeepSearch 换查询再搜。证据可能冲突时，由验证器检查答案。若它提出异议，系统回查原始消息并重新作答。那么这套方法对结果有多大影响？

## Presenter 3 | 2:30–4:00 · Results, limits and next step

*结果、局限与下一步 · 154 words*

**2:30–2:59**　*[Point to the accuracy bars and the action scores.]*

Compared with BM25, EviRecall gained twelve point seven percentage points on LongMemEval and five point nine on STALE. The overall STALE scores for EviRecall and tiered summaries were too close to call. But on action questions, EviRecall got seventy-one right out of four hundred. Tiered summaries got thirty-three.

> 相对 BM25，我们在 LongMemEval 和 STALE 上分别提高 12.7 和 5.9 个百分点。STALE 总分和分层摘要没有明确差异。但看 400 道行动题，EviRecall 答对 71 道，分层摘要只答对 33 道。

**2:59–3:28**　*[Point to the ablation table, then the signed bars around zero.]*

Keeping retrieval fixed, validity labels added six point two points on STALE. Raw evidence helped recall and action, but lowered total STALE accuracy. A careful challenge to an old claim can earn credit. An action needs specific details. DeepSearch helped on LongMemEval. Jev added calls without a clear accuracy gain.

> 检索方式不变时，标签让 STALE 提高 6.2 个百分点。原文回查改善了记忆问答和行动题，却拉低了 STALE 总分。前两类题有根据地质疑旧信息就可能得分，行动题需要具体细节。DeepSearch 对 LongMemEval 有帮助，Jev 增加调用却没有明确的准确率收益。

**3:28–4:00**　*[Point to the missed job update, then to the final takeaway.]*

These are internal comparisons. We used the same model family to answer and grade, and ran most settings once. On fifty-eight percent of state questions, search found the old session and missed the update. Labels can flag doubt. We still need to find the update. Next, we’ll search for events that could have changed the fact.

> 这些结果用于组内对照。答题和评分使用同一模型家族，大多数配置仅跑一次。58% 的状态题检索到了旧会话却遗漏了更新。标签能提醒我们质疑旧事实，但仍然得找到更新。下一步要让检索主动寻找可能发生的变化。

## Backstage notes · 排练提醒

- 第三位讲者先报相对 BM25 的两个提升，单位都是百分点。说到行动题时，手指 STALE actions (PA) 列，比较对象切换到分层摘要。
- 71 对 33 是主对照。71 对 40 来自另一次只用摘要的消融，后者只在追问回查增益时使用。
- 最后一段提到的 58% 对应 231/400 道状态题。说完未来方向即可收尾。需要展开时参见[八个英文问答](presentation_qa.md)。
