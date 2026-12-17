# EviRecall · Questions for the poster session

These answers use the main EviRecall run without the optional Jev gate. Differences are in percentage points. Each opening sentence can stand on its own if time is short.

## 1. Why did EviRecall beat BM25?

BM25 locates turns by word overlap. EviRecall also follows summary links across sessions, flags evidence that may be stale and can search again. We gained 12.7 points on LongMemEval and 5.9 on STALE. Those gaps measure the whole system. The separate ablations tell us which changes helped.

## 2. Why did tiered summaries score so well on STALE?

Summaries often leave out details. About 65% of their answers mentioned missing information, compared with 39% for EviRecall. STALE can reward a specific reason to question an old fact on SR or PR. Simply saying “I don’t know” earns no credit. The wording counts suggest an explanation, but they do not prove it.

## 3. What do the validity labels contribute on their own?

We kept retrieval slots, DeepSearch and the verifier in place and removed only the labels. Restoring them added 6.2 points on STALE, with a paired 95% interval from 3.7 to 8.8. The largest gain was 13.5 points on state resolution. We found no clear gain on LongMemEval or on STALE action accuracy from labels alone.

## 4. Why does going back to raw evidence help one benchmark and hurt the other?

On LongMemEval, exact names, dates and numbers matter. Access to original turns added 45.1 points. On STALE, a search can bring back a convincing old statement and miss an indirect update. State and premise scores fell, but action accuracy rose by 7.8 points. The overall change was −3.8 points. Removing raw evidence also changes search and verification, so we cannot isolate the effect of the text alone.

## 5. Why are there two different gains on policy adaptation?

The reference runs differ. Our main system got 71 of 400 actions right. The tiered summary baseline got 33, so the gap was 38 questions or 9.5 points. The separate summary-only ablation got 40, so the gap was 31 questions or 7.75 points, rounded to 7.8. Both summary runs received the same evidence. The difference illustrates run-to-run variation.

## 6. Why did Jev fail to save requests or improve accuracy?

On LongMemEval, Jev cut verifier calls from 86 to 51. But the gate itself needed 102 calls, and searches rose from 31 to 53. Requests per question rose from 2.5 to 3.7. The accuracy intervals included zero on both benchmarks. We did not tune the thresholds, so we cannot tell whether a different setting would help.

## 7. How reliable are these comparisons?

We resampled whole question groups or scenarios to keep related questions together. Most conditions ran once, and the same model family answered and graded using the official prompts. The official benchmark graders use different models. We had also run these LongMemEval questions with an earlier model version. We report internal comparisons. A separate judge and repeated runs on fresh questions would give us stronger evidence.

## 8. What would you do about the missed job change?

We would test a second query that asks what could have changed since the old record. For a job, we could look for starting a new role or describing a first shift. We would hold the evidence budget fixed and check both update retrieval and action accuracy. This is a proposed experiment.

---

### Pointers for the team

- [Main results and paired intervals](https://github.com/SatouJotaro/evirecall/blob/c46043b7c583deb6da19038d21730075d5108c22/docs/results/README.md)
- [LongMemEval test split](https://github.com/SatouJotaro/evirecall/blob/c46043b7c583deb6da19038d21730075d5108c22/docs/results/test102-bohrium.md) and [STALE full run](https://github.com/SatouJotaro/evirecall/blob/c46043b7c583deb6da19038d21730075d5108c22/docs/results/stale400.md)
- [Methods, examples and limitations](https://github.com/SatouJotaro/evirecall/blob/c46043b7c583deb6da19038d21730075d5108c22/docs/report/report.tex)
- [Paired retrieval analysis](https://github.com/SatouJotaro/evirecall/blob/c46043b7c583deb6da19038d21730075d5108c22/wp2/README.md)
