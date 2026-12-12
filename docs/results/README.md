# Results of the Bohrium rerun (12-13 December 2026)

Answers and judge: `deepseek-v4.1-flash-1017`, thinking disabled, official judge prompts but not the official
judge models. Scores are therefore not comparable with published numbers. Tables and raw aggregates are in this
folder; per-call ledgers stay in the local `runs/` directory.

## What the data support

Differences are percentage points with a 95% bootstrap interval (whole question groups / whole scenarios).
Intervals are not adjusted for multiple comparisons.

| Comparison | LongMemEval test (102 questions) | STALE (400 scenarios, 1200 probes) |
|---|---|---|
| EviRecall without Jev vs BM25, same Smurfs agent | +11.8 [+4.4, +19.6] | +7.7 [+4.7, +10.7] |
| Validity signals only | +2.0 [-2.5, +7.0] | **+6.2 [+3.7, +8.8]** |
| Raw-evidence recovery | **+45.1 [+34.1, +56.7]** | **-3.8 [-7.2, -0.3]** |
| Jev gate | -2.9 [-10.3, +4.7] | +0.6 [-1.9, +3.1] |
| DeepSearch | +7.8 [+2.1, +13.9] | not tested |
| EviRecall without Jev vs tiered summary | 78.4% vs 32.4% | -1.4 [-4.8, +1.9] |

- EviRecall beats BM25 with the same agent on both benchmarks.
- Validity signals help where facts go stale (STALE), and have no detectable effect on LongMemEval.
- Raw-evidence recovery is essential on LongMemEval but lowers the STALE total: it costs 9 to 10 points on
  dimensions 1 and 2 and gains 7.8 [+3.5, +12.0] on dimension 3.
- On STALE, EviRecall does not beat the simple tiered summary overall. It is worse on dimensions 1 and 2 and
  better on dimension 3 (+9.5 [+5.5, +13.8]).
- Jev has no detectable effect on accuracy on either benchmark and adds requests.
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
