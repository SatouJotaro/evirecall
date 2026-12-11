# Held-Out LongMemEval Test-102 Formal Results (`lme-test102-v4`)

- **Dataset**: LongMemEval_S cleaned held-out `test` split (`N=102`: 13 `single-session-user`, 13 `single-session-assistant`, 11 `single-session-preference`, 20 `multi-session`, 23 `temporal-reasoning`, 22 `knowledge-update`, including 3 `_abs`).
- **Primary Judge**: DeepSeek (`deepseek-flash`, official LongMemEval prompt, `protocol_variant=true`).
- **Independent Cross-Provider Judge**: TypeSafe `jev-1.14.0` — pooled agreement across **816 judgments** = **94.24%** (769/816), **Cohen's kappa = 0.8848**.
- **Budget**: 8 items / 8,000 characters; `max_concurrency=4`; 0 failed episodes across all 816 runs.

| Condition | DS Micro | DS Macro | Jev Micro | kappa | GoldRec(All) | Reqs | Verif | Billed USD | Uncached USD | Wall (s) | McNemar p vs Full |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `recent-history` | 9.8% | 11.4% | 5.9% | 0.730 | 3.9% | 102 | 0 | $0.0603 | $0.0603 | 79.6 | 1.203e-19 |
| `bm25` | 67.6% | 69.8% | 61.8% | 0.872 | 83.3% | 102 | 0 | $0.0623 | $0.0623 | 105.7 | 0.04904 |
| `tiered-summary` | 36.3% | 38.4% | 29.4% | 0.845 | 78.4% | 102 | 0 | $0.0607 | $0.0636 | 110.2 | 5.805e-09 |
| `evirecall-full` | 76.5% | 77.8% | 70.6% | 0.850 | 91.2% | 361 | 51 | $0.1160 | $0.1210 | 141.7 | — |
| `evirecall-no-jev` | 76.5% | 76.6% | 72.5% | 0.845 | 90.2% | 251 | 86 | $0.0585 | $0.1176 | 129.8 | 1 |
| `evirecall-no-deepsearch` | 68.6% | 70.5% | 62.7% | 0.870 | 84.3% | 188 | 83 | $0.0339 | $0.0952 | 111.0 | 0.03857 |
| `evirecall-no-validity` | 71.6% | 72.0% | 70.6% | 0.928 | 87.3% | 196 | 28 | $0.0982 | $0.1034 | 112.8 | 0.1797 |
| `evirecall-no-recovery` | 35.3% | 38.0% | 26.5% | 0.795 | 78.4% | 102 | 0 | $0.0605 | $0.0637 | 102.9 | 1.285e-09 |
