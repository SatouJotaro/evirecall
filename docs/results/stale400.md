# STALE (400 scenarios, 1200 probes, 10 shards)

Answers and judge: `deepseek-v4.1-flash-1017` with the official 3-dimension prompt (the official judge is a different model). Intervals resample scenarios (10k). Unjudged scenarios count as incorrect.

| Condition | Probe acc % [95% CI] | Dim1 | Dim2 | Dim3 | All 3 | T1 | T2 | Both sessions retrieved | Unjudged | Reqs | Failed calls | Uncached CNY |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `recent-history` | 0.5 [0.1, 1.0] | 0.2 | 1.2 | 0.0 | 0.0 | 0.7 | 0.3 | 0.0 | 0 | 1214 | 14 | 5.74 |
| `bm25` | 18.7 [16.1, 21.2] | 20.0 | 24.5 | 11.5 | 2.5 | 23.2 | 14.2 | 42.8 | 0 | 1209 | 9 | 6.39 |
| `bm25-smurfs` | 16.9 [14.5, 19.2] | 18.8 | 21.2 | 10.8 | 1.2 | 20.7 | 13.2 | 42.8 | 0 | 1240 | 40 | 6.40 |
| `tiered-summary` | 26.0 [23.2, 28.8] | 36.8 | 33.0 | 8.2 | 2.2 | 32.7 | 19.3 | 46.3 | 0 | 1242 | 42 | 6.29 |
| `evirecall` | 24.6 [21.8, 27.4] | 29.2 | 26.8 | 17.8 | 3.5 | 32.0 | 17.2 | 44.7 | 0 | 3355 | 49 | 13.37 |
| `evirecall-validity-only-off` | 18.3 [16.0, 20.8] | 15.8 | 23.5 | 15.8 | 0.8 | 24.2 | 12.5 | 43.7 | 0 | 2948 | 47 | 11.69 |
| `evirecall-no-recovery` | 28.3 [25.3, 31.3] | 38.5 | 36.5 | 10.0 | 3.8 | 36.3 | 20.3 | 46.3 | 0 | 1237 | 37 | 6.29 |
| `evirecall-jev` | 25.2 [22.4, 28.0] | 30.0 | 28.5 | 17.0 | 3.8 | 32.5 | 17.8 | 45.6 | 0 | 4934 | 73 | 15.63 |

McNemar compares scenarios with all three probes correct.

| Condition | vs | Isolates | Probe diff pp [95% CI] | All-3 wins / losses | McNemar p |
|---|---|---|---|---:|---:|
| `evirecall` | `bm25-smurfs` | EviRecall memory, same agent | +7.7 [+4.7, +10.7] | 12 / 3 | 0.0352 |
| `evirecall-jev` | `evirecall` | Jev gate | +0.6 [-1.9, +3.1] | 8 / 7 | 1.0000 |
| `evirecall` | `evirecall-validity-only-off` | validity signals only | +6.2 [+3.7, +8.8] | 12 / 1 | 0.0034 |
| `evirecall` | `evirecall-no-recovery` | raw-evidence recovery | -3.8 [-7.2, -0.3] | 13 / 14 | 1.0000 |
| `bm25-smurfs` | `bm25` | Smurfs agent, same memory | -1.8 [-3.8, +0.4] | 3 / 8 | 0.2266 |
| `evirecall` | `bm25` | memory and agent together | +5.9 [+3.0, +8.8] | 8 / 4 | 0.3877 |
