# Cross-Role Staleness Stress Suite v2 (`stress-v2`, N=40)

| Condition | Update Acc | No-Update Acc | Stale Use | Cross-Role Prop | Explicit (10) | Long-Trunc (5) | Implicit (5) | Verifier Calls | Uncached USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `stress-v2-recent-history` | 100.0% | 100.0% | 0.0% | 0.0% | 100% | 100% | 100% | 0 | $0.0076 |
| `stress-v2-bm25` | 95.0% | 100.0% | 5.0% | 5.0% | 100% | 100% | 80% | 0 | $0.0060 |
| `stress-v2-tiered-summary` | 75.0% | 100.0% | 25.0% | 25.0% | 100% | 0% | 100% | 0 | $0.0063 |
| `stress-v2-evirecall-full` | 100.0% | 100.0% | 0.0% | 0.0% | 100% | 100% | 100% | 17 | $0.0119 |
| `stress-v2-evirecall-no-jev` | 100.0% | 100.0% | 0.0% | 0.0% | 100% | 100% | 100% | 27 | $0.0121 |
| `stress-v2-evirecall-no-deepsearch` | 100.0% | 100.0% | 0.0% | 0.0% | 100% | 100% | 100% | 27 | $0.0121 |
| `stress-v2-evirecall-no-validity` | 95.0% | 100.0% | 5.0% | 5.0% | 100% | 100% | 80% | 0 | $0.0061 |
| `stress-v2-evirecall-no-recovery` | 75.0% | 100.0% | 25.0% | 25.0% | 100% | 0% | 100% | 6 | $0.0075 |
| `stress-v2-evirecall-no-verifier` | 100.0% | 100.0% | 0.0% | 0.0% | 100% | 100% | 100% | 0 | $0.0059 |
