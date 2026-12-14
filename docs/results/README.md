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

- EviRecall beats BM25 on both benchmarks. On STALE this holds for single questions, not for scenarios with all three
  questions correct (14 vs 10 of 400, McNemar p = 0.39).
- On the STALE total, EviRecall does not differ clearly from tiered summary. It is worse on dimensions 1 and 2 and better
  on dimension 3 (PA: 17.8% vs 8.2%, +9.5 [+5.5, +13.8]). All-3 does not separate them (14 vs 9 of 400, p = 0.38).
- EviRecall has the highest PA. The lead is clear over BM25 (+6.2 [+2.8, +9.8]) and the two summary-only conditions, but not over
  its own variants without labels (+2.0 [-1.0, +5.0]) or with Jev (+0.8 [-2.5, +4.0]). It therefore comes mainly from raw evidence, not
  from the validity labels.
- `bm25-smurfs` is not a separate agent control: BM25 evidence never triggers DeepSearch or the verifier, so its
  requests are byte-identical to `bm25` (102/102 and 1200/1200). Read it as a repeated run. The gain over BM25
  therefore covers the memory together with the DeepSearch and verifier steps it enables.
- `evirecall-no-recovery` also disables DeepSearch, so it measures the whole raw-evidence path. It
  received exactly the same evidence as `tiered-summary` in all 102 and 1200 questions, so the two are in effect a repeated run,
  and the 2.3 points between them (28.3% vs 26.0%) show how much such a run can vary.
- Validity signals help where facts go stale: +6.2 [+3.7, +8.8] on STALE, +13.5 [+9.5, +17.5] on dimension 1, and 14 vs 3
  of 400 scenarios with all three questions correct (12 wins, 1 loss, McNemar p = 0.0034). Answers that report missing
  information do not become more common (38.7% vs 40.4% without labels). There is no detectable effect on LongMemEval.
- Raw-evidence recovery is essential on LongMemEval but lowers the STALE total: it costs 9 to 10 points on dimensions 1
  and 2 and gains 7.8 [+3.5, +12.0] on dimension 3.
- Why summaries score well on STALE: not because they find both sessions more often (46.3% vs 44.7%). A likelier reason is
  caution: their answers report missing information in 65.1% of questions (781 of 1200), against 38.7% (464) for EviRecall.
  Caution alone earns little, because the rubric fails plain ignorance (`recent-history`: 93% and 0.5% correct), but it
  accepts doubt about the old fact on dimensions 1 and 2. Correct answers that do not report missing information: EviRecall
  207, tiered summary 108. Such answers are detected by wording, so the counts are approximate, and some of them also name
  the new fact. Counts are in `stale400-diagnostics.json`.
- Jev has no detectable effect on accuracy on either benchmark and adds requests. On LongMemEval it cuts verifier calls from
  86 to 51, but 102 of its 117 extra requests are its own gate calls, which also account for the growth in input tokens
  (397k to 598k). It asked for a search on 31 questions, 9 of which were searched without it as well, so searches rise from
  31 to 53. Its thresholds were not tuned, and whether tuning would help is untested. See `by_operation` in
  `test102-diagnostics.json`.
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
