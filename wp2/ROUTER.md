# Group 131 · Query-only routing on STALE

Run from the repository root with Python 3.10+ and scikit-learn. The first two setup commands install the dependency and fetch the team's STALE release. Skip either if already available. The evaluation itself runs offline.

```bash
python3 -m pip install scikit-learn==1.7.2
gh release download data-stale-400 --repo SatouJotaro/evirecall --pattern T1_T2_400_FULL.json.gz --dir data
python3 wp2/report/check_router_cv.py --source data/T1_T2_400_FULL.json.gz
```

You can also [download the archive](https://github.com/SatouJotaro/evirecall/releases/download/data-stale-400/T1_T2_400_FULL.json.gz) and pass its local path to `--source`.

We tested Python 3.13.9 with scikit-learn 1.7.2, NumPy 2.3.5 and SciPy 1.16.3. To reproduce the per-query record, add `--predictions /path/to/router_oof.jsonl`. See [run log without sample texts](results/router_cv.txt) and [individual out-of-fold predictions](results/router_oof.jsonl).

## Inputs

- [Paired grades](results/probes.jsonl) come from the two existing EviRecall runs. No answer is generated or regraded. The route determines which recorded outcome is counted.
- The local question extract derives from [STALE by Chao, Bai, Sheng, Li and Sun (2026)](https://huggingface.co/datasets/STALEproj/STALE/tree/617c51dc200b5ab09970834144c7e51c77959af0), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [team release](https://github.com/SatouJotaro/evirecall/releases/tag/data-stale-400) supplied the original compressed JSON. The extract retains only task ID, query text and subset. It removes surrounding whitespace and any harness wrapper. It contains no conversation history. Types and IDs are used for indexing and split checks only.
- To start from the original, use `--source T1_T2_400_FULL.json.gz` or pass the uncompressed file. To use prepared shards, pass `--source path/to/stale-full-shards`. To rebuild the compact input, add `--export-queries path/to/stale_queries.jsonl`.
- SHA-256, compressed file `4f8b42033c489fba027ef212d93491ebab09ca122a03a84a35500ab2c84d4eef`. Uncompressed `5f3ec375179e20e2e94469e018189188f34e2e7e5f21cbecbd99fcfa648c1876`. Grades `b0d978b221e0891850c3a257bc583984441fd36dacd89636a6332510d8e81622`.

## Protocol and limits

Each of the 400 original histories is distinct. All 1,200 task IDs matched, and each scenario UID was cross-checked against the archived retrieval replay. We shuffled sorted scenario IDs with Python random.Random(0), then took five blocks of 80. Each model fits its own word unigram/bigram TF-IDF vocabulary, IDF weights and balanced logistic regression on the other 320 scenarios. Only training PA labels supervise the classifier. A predicted probability of at least 0.5 selects full EviRecall. The task ID, history, dimension, subset and scores are never encoded as model features. The automatic rule was motivated by earlier analysis of this benchmark. The five folds evaluate new scenarios for each fitted model within the same dataset.

| Train and test | PA F1 | Routed | Always off | Always on |
|---|---:|---:|---:|---:|
| Five grouped folds | 0.9963 | 371/1,200 | 340/1,200 | 295/1,200 |
| T1 to T2 | 0.9950 | 127/600 | 122/600 | 103/600 |
| T2 to T1 | 0.9848 | 243/600 | 218/600 | 192/600 |
| Five folds without the native history lead-in | 0.9975 | 370/1,200 | 340/1,200 | 295/1,200 |

The three misrouted questions had identical binary scores in both arms. The automatic and known-type strategies therefore have the same paired differences for every scenario. With fixed predictions we bootstrap 400 whole scenarios per draw, 10,000 draws with replacement, seed 0, using the repository percentile indices. Relative to off the gain is 2.58 points [1.17, 4.00]. Relative to on it is 6.33 points [3.25, 9.42]. Intervals omit retraining uncertainty, prior strategy selection and model rerun variation.

The source contains no harness wrapper. We tested prefix removal by wrapping all 800 SR/PA questions and checking exact recovery of all 1,200 original strings. Some native questions begin with “Based on the conversation history,”. The separate sensitivity check removes that clause from 436 questions and reuses the original splits, classifier and threshold. The 1,200 queries contain 1,186 unique strings. For 21 held-out SR examples the same question occurred in a different training scenario. Shared phrasing may help classification. Both transfer directions remain within STALE, so cross-benchmark performance is unknown.

Estimated requests per question are (401 × 2.80 + 799 × 1.03) / 1,200 = 1.621475, or 42.09% fewer than always on. This estimate uses assumed arm means and excludes any local classifier overhead. The experiment made no new LLM calls.
