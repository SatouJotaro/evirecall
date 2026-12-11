# EviRecall — A1 Poster Blueprint (12/17 Submission)

- **Print-Ready Vector PDF:** `deliverables/poster/evirecall_poster_a1.pdf` (A1 Portrait: 594 mm × 841 mm, 1 page, zero warnings, embeds all 5 vector PDF figures)
- **LaTeX Source:** `deliverables/poster/evirecall_poster_a1.tex`
- **Regenerate Command:** `pdflatex evirecall_poster_a1.tex` inside `deliverables/poster/`

## Poster Layout Map

1. **Header Banner (Dark Navy):** Title, CUHK-Shenzhen Fall 2026 course header, authors (`Bijun Zeng 226020337`, `Chengyu Tang 226010320`, `Xiaochen Bai 225040170`), GitHub URL (`github.com/SatouJotaro/evirecall`), frozen v4 commit `b007e92`, 125/125 unit tests, plus right-hand **Key Thesis** box (*"Retrieval authorizes inspection, not use"*).
2. **KPI Strip (4 Cards):**
   - `76.5% / 77.8%` — LongMemEval Test-102 Micro / Macro (+8.8 pp vs BM25, $p=0.049$)
   - `κ = 0.885` — Cross-Provider Judge Agreement (94.2% across 816 judgments)
   - `-40.7%` — LLM Verifier Calls Saved by Jev (51 vs 86 calls; +1.2 pp Macro)
   - `100% / 0%` — Stress v2 Update Acc / Stale Propagation (Summaries collapse to 0%)
3. **Section 1 (Full Width):** Problem Motivation (Compression Loss, Cross-Role False Consensus, Verification Overhead) + `fig0_architecture.pdf`.
4. **Section 2 (Left Column):** RQ1 Held-Out LongMemEval Test ($N=102$) with `fig1_test102_ablation.pdf`, `fig2_test102_categories.pdf`, and exact McNemar ablation takeaways.
5. **Section 3 (Right Column, Top):** RQ2 Cross-Role Staleness Stress Suite v2 ($N=40$) with `fig3_stress_v2.pdf` showing Summary-Truncation collapse (0%) and Implicit Conflict override (80%) vs EviRecall Full (100% / 0% stale prop, -37% verifier calls).
6. **Section 4 (Right Column, Middle):** RQ3 Budget Scaling, Concurrency & Cache-Normalized Cost with `fig4_rq3_budget_cost.pdf` (8k sweet spot, 1.6× concurrency speedup, 4.5× KV-cache billing distortion fixed by `uncached_cost_usd`).
7. **Section 5 (Bottom Left):** Offline WP2 Error Taxonomy table (Abstention FN slashed 50→23→10) + illustrative wins (`dd2973ad`, `gpt4_5501fe77`).
8. **Section 6 (Bottom Right):** 4 Core Takeaways + Individual Contributions.
