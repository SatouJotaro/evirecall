# RQ3: Evidence Budget Sensitivity (LongMemEval pilot-10, DeepSeek)

| Method | Budget | Correct / 10 | Accuracy | `knowledge-update` (n=3) | Requests | Input Tok | Exec Cost ($) | Wall (s) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `bm25` | 2 items / 2k chars | 4/10 | 40.0% | 66.7% | 10 | 5533 | 0.00172 | 336.08 |
| `bm25` | 4 items / 4k chars | 5/10 | 50.0% | 100.0% | 10 | 10761 | 0.00320 | 331.02 |
| `bm25` | 8 items / 8k chars | 4/10 | 40.0% | 66.7% | 10 | 20862 | 0.00564 | 349.42 |
| `evirecall-full` | 2 items / 2k chars | 4/10 | 40.0% | 66.7% | 12 | 6635 | 0.00208 | 333.44 |
| `evirecall-full` | 4 items / 4k chars | 4/10 | 40.0% | 66.7% | 16 | 17195 | 0.00518 | 328.67 |
| `evirecall-full` | 8 items / 8k chars | 5/10 | 50.0% | 100.0% | 18 | 38453 | 0.01088 | 349.78 |
