# EviRecall — 4-Minute Presentation Script & Q&A Guide (12/18)

- **Target Duration:** 4 minutes (240 seconds) across 7 slides (`slides_4min.pdf`)
- **Presenters:** Bijun Zeng (226020337), Chengyu Tang (226010320), Xiaochen Bai (225040170)
- **Pacing Rule:** ~130–145 words/minute (~550 spoken words total). Pause 1 second on each transition; point directly to bold numbers and plots.

---

## Slide 1 — Title & Hook (0:00 – 0:25 | 25s)
> "Hello everyone. We present **EviRecall**, a provenance-governed memory layer for long-horizon multi-agent LLM systems.
>
> Most agent memory failures aren't just retrieval misses—they happen when an agent retrieves a **lossy summary** that dropped a key date, or **stale cross-role echoes** where planners and executors keep repeating an old fact after the user updated it. Our core thesis is simple: **retrieval authorizes inspection, not use.**"

## Slide 2 — The EviRecall Architecture (0:25 – 1:10 | 45s)
> "EviRecall sits inside a Smurfs-style multi-agent handoff loop and is completely training-free. It has three stages:
>
> First, an **immutable SQLite FTS5 raw ledger** stores every turn with speaker role and an explicit authority bit—separating authoritative user/environment writes from non-authoritative planner/executor echoes—paired with compact session summaries linked back via provenance pointers.
>
> Second, **slot-quota fusion** balances raw turns and summaries, recovers raw turns plus ±1 neighbors, and triggers **multi-hop DeepSearch** when evidence is sparse.
>
> Third, a dual-process **System One gate** using TypeSafe `jev-1.14.0` scores conflict and sufficiency risk before calling DeepSeek's **Selective Verifier**—bypassing verification on routine queries and escalating targeted raw recovery only when conflicts appear."

## Slide 3 — RQ1: Held-Out LongMemEval Test-102 Results (1:10 – 1:55 | 45s)
> "We evaluated 8 systems on the **held-out LongMemEval_S test split** of 102 questions—strictly zero tuning on test, fixed DeepSeek answerer, fixed 8-item / 8,000-character budget, zero failed episodes across 816 runs.
>
> **EviRecall Full reaches 76.5% micro and 77.8% macro accuracy**, significantly beating BM25 at 67.6% by **+8.8 percentage points** (exact McNemar $p=0.049$), Tiered Summary at 36.3%, and Recent History at 9.8%.
>
> To rule out same-family judge bias, we cross-validated all 816 judgments with an independent provider, TypeSafe `jev-1.14.0`, achieving **94.2% agreement and Cohen's $\kappa = 0.885$**, with the exact same system ranking. Per-category gains peak on **temporal reasoning (+21.7 pp)** and **multi-session (+10.0 pp)**."

## Slide 4 — Ablations & System One Efficiency (1:55 – 2:30 | 35s)
> "Our controlled ablations prove every component carries weight:
>
> - Dropping **raw recovery** collapses accuracy by **-41.2 points** to 35.3%—proving summaries are great routing indexes, not ground truth.
> - Dropping **DeepSearch** costs **-7.8 points** ($p=0.039$).
> - Dropping **validity governance** costs **-4.9 points** micro and **-5.8 points** macro.
> - And adding the **Jev System One gate** flags 67 of 102 drafts as low-risk and bypasses the LLM verifier on 47 episodes (after DeepSearch overrides), cutting verifier calls by **40.7%** (from 86 down to 51) while lifting macro accuracy by +1.2 points—at just $0.0012 per question uncached."

## Slide 5 — RQ2: Cross-Role Staleness Stress Suite v2 (2:30 – 3:05 | 35s)
> "To isolate multi-agent staleness mechanisms, we built a **40-episode paired Stress Suite** across explicit short updates, long-document truncation, and implicit conflicts.
>
> Two orthogonal failures emerge immediately:
> - On **long-update truncation**, both Tiered Summary and `-recovery` collapse to **0%** (25% stale propagation) because lossy summaries chop off the late authoritative update while short stale echoes survive.
> - On **implicit conflicts**, BM25 and `-validity` drop to **80%** because later agent echoes confuse implicit user corrections.
> - **EviRecall Full solves both**: **100% update accuracy, 100% no-update precision, 0% stale propagation**, with **37% fewer verifier calls** than `-jev`."

## Slide 6 — RQ3: Budget Scaling, Concurrency & KV-Cache Trap (3:05 – 3:35 | 30s)
> "Finally, on systems scaling:
>
> Across 4k, 8k, and 16k character budgets on a 24-question stratified test subset, **8k is the sweet spot**: at 16k, raw BM25 actually *degrades* from 66.7% back to 62.5% due to distractor noise, while EviRecall holds **75.0%**.
>
> On concurrency, our worker-isolated harness scales **1.6x** from 1 to 4 workers. And we caught an important evaluation pitfall: provider prefix KV-caching dropped *billed* cost **4.5x** across sequential runs! Logging cache-neutral **`uncached_cost_usd`** restores an invariant baseline ($0.0074) for fair cost comparisons."

## Slide 7 — Error Analysis, Limitations & Takeaway (3:35 – 4:00 | 25s)
> "Offline WP2 error analysis shows EviRecall slashes **over-cautious abstention errors** from 50 on summaries and 23 on BM25 down to **10**—recovering concrete cross-turn facts like bedtime before a doctor's appointment or cross-session follower counts.
>
> Our main remaining ceiling is lexical multi-session aggregation (50%) and slightly permissive Jev bypass on 3 subtle updates—clear targets for hybrid dense+sparse retrieval and dev-calibrated gating. All 125 unit tests, logs, and figures are archived on GitHub. Thank you—happy to take questions!"

---

## Anticipated Q&A Cheat Sheet (Keep Ready!)

1. **Q: Why did you use DeepSeek instead of GPT-4o as the LongMemEval judge?**
   - **A:** We ran the exact official category-specific LongMemEval grading prompts with `deepseek-flash` and explicitly tagged `protocol_variant=true`. To guard against same-provider bias, we cross-validated **all 816 judgments** using an independent provider (`jev-1.14.0`, TypeSafe): pooled agreement is **94.24% (769/816)** and **Cohen's $\kappa = 0.8848$**, preserving the exact system ordering. (We also probed DashScope Qwen, whose key returned HTTP 401 on both CN and INTL endpoints, and documented this transparently.)

2. **Q: Why did `recent-history` score 100% on Stress Suite v2?**
   - **A:** Stress Suite v2 deliberately uses short 6–7 turn episodes to cleanly isolate summary-truncation and implicit-conflict cross-role mechanics, so recent-history sees all 7 turns. On 450-turn LongMemEval histories, `recent-history` collapses to **9.8%** (10/102). That's why we evaluate both suites side by side—and embedding cross-role conflicts inside 400-turn histories is a key future step.

3. **Q: Why did `evirecall-no-jev` slightly beat `evirecall-full` on `knowledge-update` (81.8% vs 72.7%)?**
   - **A:** `evirecall-full` ties `-jev` on micro accuracy (76.5% both) and beats `-jev` on macro accuracy (77.8% vs 76.6%, winning on `single-session-preference` +9.1 pp and `single-session-assistant` +7.7 pp) while cutting LLM verifier calls by **40.7%** (51 vs 86). On 2–3 subtle single-user knowledge updates without explicit conflict cues, Jev bypassed the verifier too aggressively—tuning an update-sensitive bypass threshold on `dev` is straightforward future work.

4. **Q: How is `uncached_cost_usd` computed?**
   - **A:** DeepSeek bills cached prefix tokens at 10x lower rate ($0.028/M vs $0.28/M uncached), so whichever ablation runs second looks artificially cheap (e.g., `-deepsearch` billed $0.034 vs $0.095 uncached). We record raw prompt/completion tokens and compute `uncached_cost_usd` using full non-cached input rates (`prompt_tokens * uncached_rate + completion_tokens * output_rate`) alongside billed `cost_usd`.

5. **Q: How did the three teammates divide work?**
   - **A:** Xiaochen Bai built the memory layer, validity engine, DeepSearch, Jev System One gate, and Smurfs hooks (`evirecall/memory/`, `evirecall/agents/`); Bijun Zeng designed Stress Suite v2, input/evaluator label separation, and the WP2 error taxonomy (`evirecall/tasks/`, `evirecall/evaluation/errors/`); Chengyu Tang built the crash-safe concurrent runner, official/dual-provider judge wrappers, cache-normalized cost ledger, and RQ3 scaling suite (`evirecall/runner/`, `evirecall/evaluation/`).
