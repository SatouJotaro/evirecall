# LongMemEval_S test split (test102-bohrium)

102 questions in 61 groups; answers and judge: `deepseek-v4.1-flash-1017` (official prompt, not gpt-4o). Intervals resample whole groups (10k). Missing labels count as incorrect.

| Condition | Correct | Acc % [95% CI] | Reqs | Failed calls | No label | Uncached CNY | Wall s |
|---|---:|---|---:|---:|---:|---:|---:|
| `recent-history` | 8/102 | 7.8 [3.4, 12.5] | 102 | 0 | 0 | 0.457 | 119.5 |
| `bm25` | 67/102 | 65.7 [57.0, 74.2] | 102 | 0 | 0 | 0.473 | 122.0 |
| `bm25-smurfs` | 68/102 | 66.7 [58.4, 75.0] | 102 | 0 | 0 | 0.473 | 117.4 |
| `tiered-summary` | 33/102 | 32.4 [24.5, 40.0] | 102 | 0 | 0 | 0.482 | 117.3 |
| `evirecall-full` | 77/102 | 75.5 [67.3, 83.9] | 373 | 10 | 1 | 0.948 | 361.1 |
| `evirecall-no-jev` | 80/102 | 78.4 [71.3, 85.4] | 256 | 1 | 0 | 0.930 | 341.0 |
| `evirecall-no-deepsearch` | 72/102 | 70.6 [63.0, 78.4] | 188 | 0 | 0 | 0.745 | 239.6 |
| `evirecall-validity-only-off` | 78/102 | 76.5 [68.4, 83.7] | 201 | 2 | 0 | 0.723 | 259.7 |
| `evirecall-no-validity` | 76/102 | 74.5 [66.4, 82.7] | 178 | 0 | 0 | 0.732 | 246.2 |
| `evirecall-no-recovery` | 34/102 | 33.3 [25.3, 41.1] | 104 | 2 | 0 | 0.483 | 150.6 |

| Condition | vs | Isolates | Diff pp [95% CI] | Wins / losses | McNemar p |
|---|---|---|---|---:|---:|
| `evirecall-no-jev` | `bm25-smurfs` | EviRecall memory, same agent | +11.8 [+4.4, +19.6] | 14 / 2 | 0.004 |
| `evirecall-full` | `evirecall-no-jev` | Jev gate | -2.9 [-10.3, +4.7] | 4 / 7 | 0.549 |
| `evirecall-no-jev` | `evirecall-validity-only-off` | validity signals only | +2.0 [-2.5, +7.0] | 4 / 2 | 0.688 |
| `evirecall-no-jev` | `evirecall-no-recovery` | raw-evidence recovery | +45.1 [+34.1, +56.7] | 51 / 5 | 0.000 |
| `evirecall-no-jev` | `evirecall-no-deepsearch` | DeepSearch | +7.8 [+2.1, +13.9] | 9 / 1 | 0.021 |
| `bm25-smurfs` | `bm25` | Smurfs agent, same memory | +1.0 [-2.2, +4.6] | 2 / 1 | 1.000 |
| `evirecall-no-jev` | `bm25` | memory and agent together | +12.7 [+6.0, +20.2] | 14 / 1 | 0.001 |
| `evirecall-full` | `bm25` | whole system against single-call BM25 | +9.8 [+1.0, +19.6] | 15 / 5 | 0.041 |

| Type | `recent-history` | `bm25` | `bm25-smurfs` | `tiered-summary` | `evirecall-full` | `evirecall-no-jev` | `evirecall-no-deepsearch` | `evirecall-validity-only-off` | `evirecall-no-validity` | `evirecall-no-recovery` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| knowledge-update | 3/22 | 16/22 | 16/22 | 10/22 | 18/22 | 17/22 | 17/22 | 17/22 | 16/22 | 10/22 |
| multi-session | 0/20 | 8/20 | 8/20 | 0/20 | 9/20 | 10/20 | 8/20 | 10/20 | 12/20 | 1/20 |
| single-session-assistant | 0/13 | 11/13 | 11/13 | 2/13 | 12/13 | 12/13 | 11/13 | 12/13 | 12/13 | 2/13 |
| single-session-preference | 4/11 | 5/11 | 6/11 | 6/11 | 6/11 | 8/11 | 8/11 | 7/11 | 6/11 | 6/11 |
| single-session-user | 0/13 | 12/13 | 12/13 | 7/13 | 12/13 | 12/13 | 12/13 | 12/13 | 12/13 | 7/13 |
| temporal-reasoning | 1/23 | 15/23 | 15/23 | 8/23 | 20/23 | 21/23 | 16/23 | 20/23 | 18/23 | 8/23 |
