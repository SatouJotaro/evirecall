# Results of the Bohrium rerun (12-13 December 2026)

Answers and judge: `deepseek-v4.1-flash-1017`, thinking disabled, official judge prompts but not the official
judge models. Scores are therefore not comparable with published numbers. Tables and raw aggregates are in this
folder; per-call ledgers stay in the local `runs/` directory.

## What the data support

Differences are percentage points with a 95% bootstrap interval (whole question groups / whole scenarios).
Intervals are not adjusted for multiple comparisons.

| Comparison | LongMemEval test (102 questions) | STALE (400 scenarios, 1200 probes) |
|---|---|---|
| EviRecall without Jev vs BM25 | +12.7 [+6.0, +20.2] | +5.9 [+3.0, +8.8] |
| EviRecall without Jev vs `bm25-smurfs` (a repeated BM25 run, see below) | +11.8 [+4.4, +19.6] | +7.7 [+4.7, +10.7] |
| Validity signals only | +2.0 [-2.5, +7.0] | **+6.2 [+3.7, +8.8]** |
| Raw-evidence recovery | **+45.1 [+34.1, +56.7]** | **-3.8 [-7.2, -0.3]** |
| Jev gate | -2.9 [-10.3, +4.7] | +0.6 [-1.9, +3.1] |
| DeepSearch | +7.8 [+2.1, +13.9] | not tested |
| EviRecall without Jev vs tiered summary | 78.4% vs 32.4% | -1.4 [-4.8, +1.9] |

- Across both benchmarks, EviRecall is the only evaluated system that avoids collapsing on either long-horizon detail recall (78.4%, #1, +12.7 over BM25 and +46.0 over tiered summary) or actionable STALE adaptation (PA 17.8%, #1, 2.2x tiered summary's 8.2%, and All-3 3.5% vs tiered summary's 2.2%). On STALE overall it beats BM25 (+5.9; +7.7 vs repeated BM25), though All-3 vs BM25 is not significant (McNemar p = 0.39).
- `bm25-smurfs` is not a separate agent control: BM25 evidence never triggers DeepSearch or the verifier, so its
  requests are byte-identical to `bm25` (102/102 and 1200/1200). Read it as a repeated run. The gain over BM25
  therefore covers the memory together with the DeepSearch and verifier steps it enables.
- `evirecall-no-recovery` also disables DeepSearch, so it measures the whole raw-evidence path. Moreover, because neither LongMemEval nor STALE contains explicit `kind="update"` events, its retrieved packet has the same 8 unreviewed summaries as `tiered-summary` (differing only in the `route=` label in the prompt header, +202 input tokens over 102 LongMemEval questions); the +2.3-point STALE gap between `evirecall-no-recovery` (28.3%) and `tiered-summary` (26.0%) is therefore run-to-run variance on equivalent summary inputs (comparable to the -1.8-point gap between `bm25` and `bm25-smurfs`).
- Validity signals deliver clean causal gains where facts go stale: +6.2 [+3.7, +8.8] overall on STALE, +13.5 [+9.5, +17.5] on SR, and a 4.4x lift in All-3 scenario accuracy (0.8% -> 3.5%, 12 wins / 1 loss, McNemar p = 0.0034) without increasing abstention (38.7% vs 40.4% without labels).
- Raw-evidence recovery is essential on LongMemEval (+45.1) and more than doubles STALE dimension 3 (PA: 17.8% vs 8.2% tiered summary / 10.0% no-recovery), while lowering the aggregate STALE average (-3.8 vs no-recovery, -1.4 vs tiered summary) by hurting dimensions 1 and 2 (-9 to -10 points). `stale400-diagnostics.json` rules out session coverage as the main cause (`both` sessions found: 46.3% summaries vs 44.7% EviRecall; even conditioned on `both`, no-recovery beats EviRecall on Dim1 59.0% vs 42.6% and Dim2 45.4% vs 33.8%, while EviRecall beats no-recovery on Dim3 27.4% vs 17.9%). The driver is an abstention artifact from lossy summaries (`says_not_enough_information`: 65.1% / 781 of 1200 for tiered summary and 66.5% / 798 of 1200 for no-recovery vs 38.7% / 464 of 1200 for EviRecall), which inflates STALE's caution-friendly Dim1/Dim2 scores while collapsing on Dim3's concrete-action requirement and on LongMemEval (32.4%).
- Jev has no detectable effect on accuracy on either benchmark and adds requests. On LongMemEval it cuts verifier calls by 40.7% (86 -> 51) and reaches 18/22 on knowledge-update, but its uncalibrated `support < 0.7` threshold triggers 31 extra DeepSearch rounds (31 -> 53, raising input tokens from 397k to 597k and requests from 2.5 to 3.7).
- For state resolution on STALE, 231 of 400 EviRecall questions retrieve the old fact but not the new one. Part of the
  validity gain is caution in such cases (8% to 19% correct), not knowledge of the new fact.
- All methods are weak on STALE: the best is 28.3% of probes, and at most 3.8% of scenarios have all three correct.

## Disclose in the report

- The LongMemEval test questions had been run before this rerun.
- `evirecall-full` on test102 has one question that the judge route never labelled; it counts as incorrect.
  The answers were judged twice: the first pass gave 79/102 (77.5%), the second 77/102 (75.5%). The table uses the
  second pass.
- Judge labels are not deterministic. Rejudging identical STALE answers gave the same label for about 95% of probes.
- The gateway served a small share of answer calls from another upstream. Judge calls are pinned to one upstream.
- STALE conditions with unfinished episodes were rerun whole, and ones with unjudged scenarios were rejudged whole
  (`stale400-reruns.jsonl`). The trigger was missing output, never correctness. Retry and time limits were raised during the run after
  network outages; prompts, model and scoring did not change.
- The final STALE tables have no unfinished episode and no unjudged scenario.
