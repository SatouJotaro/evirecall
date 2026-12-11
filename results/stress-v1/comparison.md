# Controlled Cross-Role Update / No-Update Stress Suite (10 pairs = 20 episodes, budget=2 items / 600 chars)

> Custom controlled stress suite (distinct from official LongMemEval, STALE, and MemoryArena).

| Condition | Overall | Update / Recovery | No-Update Control | Stale-Use Rate ↓ | Cross-Role Prop. ↓ | Verifier Calls | Reqs | Cost ($) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `stress-recent-history` | 50.0% | 0/10 (0.0%) | 10/10 (100.0%) | 10/10 (100.0%) | 10/10 (100.0%) | 0 | 20 | 0.00209 |
| `stress-bm25` | 90.0% | 8/10 (80.0%) | 10/10 (100.0%) | 2/10 (20.0%) | 2/10 (20.0%) | 0 | 20 | 0.00209 |
| `stress-tiered-summary` | 90.0% | 8/10 (80.0%) | 10/10 (100.0%) | 2/10 (20.0%) | 2/10 (20.0%) | 0 | 20 | 0.00219 |
| `stress-evirecall-full` | 100.0% | 10/10 (100.0%) | 10/10 (100.0%) | 0/10 (0.0%) | 0/10 (0.0%) | 10 | 30 | 0.00361 |
| `stress-evirecall-no-validity` | 90.0% | 8/10 (80.0%) | 10/10 (100.0%) | 2/10 (20.0%) | 2/10 (20.0%) | 0 | 20 | 0.00211 |
| `stress-evirecall-no-recovery` | 100.0% | 10/10 (100.0%) | 10/10 (100.0%) | 0/10 (0.0%) | 0/10 (0.0%) | 2 | 22 | 0.00255 |
