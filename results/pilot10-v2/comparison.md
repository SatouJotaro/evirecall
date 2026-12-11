# Pilot-10 Real Comparison (LongMemEval_S cleaned, DeepSeek, budget=8 items / 8000 chars)

| Condition | Correct / 10 | Accuracy | Requests | Input Tok | Output Tok | Exec Cost ($) | Wall (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `recent-history` | 0/10 | 0.0% | 10 | 20860 | 432 | 0.00602 | 334.39 |
| `bm25` | 4/10 | 40.0% | 10 | 20862 | 515 | 0.00564 | 349.42 |
| `tiered-summary` | 3/10 | 30.0% | 10 | 21908 | 480 | 0.00634 | 336.95 |
| `evirecall-full` | 5/10 | 50.0% | 18 | 38453 | 1044 | 0.01088 | 349.78 |
| `evirecall-no-validity` | 4/10 | 40.0% | 10 | 20882 | 539 | 0.00607 | 334.70 |
| `evirecall-no-recovery` | 3/10 | 30.0% | 10 | 21928 | 422 | 0.00599 | 331.14 |
| `evirecall-v3` | 6/10 | 60.0% | 28 | 46688 | 1518 | 0.01174 | 340.19 |
| `evirecall-v3-jev` | 7/10 | 70.0% | 42 | 76110 | 2000 | 0.00662 | 387.83 |

## Per-Question Breakdown

| Task ID | Category | recent-history | bm25 | tiered-summary | evirecall-full | evirecall-no-validity | evirecall-no-recovery | evirecall-v3 | evirecall-v3-jev |
|---|---|---|---|---|---|---|---|---|---|
| `lme-q000375` | `knowledge-update` | X | OK | OK | OK | OK | OK | OK | OK |
| `lme-q000421` | `knowledge-update` | X | OK | X | OK | OK | X | OK | OK |
| `lme-q000003` | `single-session-user` | X | X | OK | X | X | OK | OK | OK |
| `lme-q000133` | `single-session-preference` | X | X | X | X | X | X | X | X |
| `lme-q000063` | `single-session-user` | X | OK | X | OK | OK | X | OK | OK |
| `lme-q000082` | `multi-session` | X | X | OK | X | X | OK | OK | OK |
| `lme-q000110` | `multi-session` | X | X | X | X | X | X | X | X |
| `lme-q000480` | `single-session-assistant` | X | OK | X | OK | OK | X | OK | OK |
| `lme-q000429` | `knowledge-update` | X | X | X | OK | X | X | X | OK |
| `lme-q000222` | `multi-session` | X | X | X | X | X | X | X | X |
