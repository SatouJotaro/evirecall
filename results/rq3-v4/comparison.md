# RQ3 Budget Sensitivity & Concurrency Scaling (`rq3-v4`)

## Budget Sweep (24 Stratified Test Questions)

| Condition | Budget (chars / items) | Micro Acc | Reqs | Billed USD | Uncached USD | Wall (s) |
|---|---:|---:|---:|---:|---:|---:|
| `bm25` | 4000 / 4 | 62.5% | 24 | $0.0065 | $0.0075 | 26.7 |
| `tiered-summary` | 4000 / 4 | 37.5% | 24 | $0.0073 | $0.0083 | 25.8 |
| `evirecall-full` | 4000 / 4 | 62.5% | 84 | $0.0130 | $0.0145 | 33.3 |
| `bm25` | 8000 / 8 | 66.7% | 24 | $0.0031 | $0.0147 | 25.6 |
| `tiered-summary` | 8000 / 8 | 45.8% | 24 | $0.0030 | $0.0143 | 25.8 |
| `evirecall-full` | 8000 / 8 | 75.0% | 84 | $0.0100 | $0.0271 | 36.5 |
| `bm25` | 16000 / 14 | 62.5% | 24 | $0.0258 | $0.0269 | 24.2 |
| `tiered-summary` | 16000 / 14 | 41.7% | 24 | $0.0214 | $0.0227 | 24.7 |
| `evirecall-full` | 16000 / 14 | 75.0% | 84 | $0.0546 | $0.0561 | 32.7 |

## Runner Concurrency Scaling (12 Dev Questions, BM25)

| Workers (`max_concurrency`) | Wall (s) | Throughput (tasks/min) | Billed USD | Uncached USD |
|---:|---:|---:|---:|---:|
| 1 | 21.78 | 33.1 | $0.0065 | $0.0074 |
| 2 | 15.75 | 45.7 | $0.0014 | $0.0074 |
| 4 | 13.66 | 52.7 | $0.0014 | $0.0074 |
