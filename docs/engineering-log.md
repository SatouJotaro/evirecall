# EviRecall Engineering & Pitfall Log

Structured record of engineering bottlenecks, protocol quirks, and implementation trade-offs encountered during development. Each entry preserves concrete measurements and report-usable notes for the final 6-page LaTeX report (Method / Experimental Setup / Limitations).

---

## Format

- **Date / Branch / Scope**
- **Symptom**
- **Root Cause**
- **Fix / Mitigation**
- **Verification**
- **Report Note**

---

## ENG-001: SQLite per-row commit bottleneck during LongMemEval ingestion

- **Date / Branch / Scope**: 2026-12-10 | `xiaochen/memory-smurfs` | `evirecall/memory/baselines.py` (`BM25Memory`)
- **Symptom**: On `pilot-1` (`lme-q000375`, 537 historical turns, 471,389 chars), the episode took `94.5s` wall time even though the single DeepSeek API call took only `1.02s` (`calls.jsonl`).
- **Root Cause**: `BM25Memory.observe()` wrapped each single `INSERT` in `with conn:`, forcing SQLite to perform 537 synchronous NTFS `fsync` commits per episode in default rollback-journal mode.
- **Fix / Mitigation**: Enabled `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA temp_store=MEMORY` on file-backed stores and deferred `conn.commit()` to `_flush()` before `retrieve()`, `summarize()`, and `close()` (1 commit per retrieval boundary while preserving single-connection read-your-writes visibility and strict `source_id` immutability).
- **Verification**: Re-benchmarked on the same 537-event `pilot-1` task: local ingestion + FTS5 retrieval dropped from `~93.5s` to `67.5 ms` (`ingest=54.0 ms`, `retrieve=13.6 ms`, ~1,380x speedup); `tests.test_wp1_baselines` 6/6 pass.
- **Report Note**: Highlights why systems-level ingestion latency must be separated from LLM API latency when reporting end-to-end throughput; without WAL + batched commits, local storage I/O can completely mask API latency on 500-turn histories.

---

## ENG-002: Requested `deepseek-chat` resolved to `actual_model="deepseek-flash"`

- **Date / Branch / Scope**: 2026-12-10 | `xiaochen/memory-smurfs` | `runs/pilot1-bm25-v1` & `runs/pilot1-bm25-v1-judge`
- **Symptom**: Both the execution call and the LongMemEval judge call requested `model="deepseek-chat"`, but the response payload returned `actual_model="deepseek-flash"`. The judge harness automatically flagged `protocol_variant=true` and `official_print_metrics_compatible=false`.
- **Root Cause**: Official `api.deepseek.com` returned `actual_model="deepseek-flash"` for the `deepseek-chat` alias (provider-side model routing/snapshot behavior), and official LongMemEval scoring expects `gpt-4o-2024-08-06`.
- **Fix / Mitigation**: Keep recording both `requested_model` and `actual_model` via `RuntimeContext.call` (`calls.jsonl`), verify the exact endpoint/model mapping before freezing the formal evaluation config, and never present non-`gpt-4o-2024-08-06` judge scores as unmodified official LongMemEval numbers.
- **Report Note**: Directly validates the runner's `actual_model` provenance audit; report must disclose exact `actual_model` and judge protocol variant.

---

## ENG-003: Windows default GBK locale causes `test_cli.py` subprocess decode error

- **Date / Branch / Scope**: 2026-12-10 | `xiaochen/memory-smurfs` | `tests/test_cli.py:38`
- **Symptom**: Running `python -m unittest discover -s tests` on Windows 11 without UTF-8 mode raised `UnicodeDecodeError: 'gbk' codec can't decode byte 0x80` in `test_run_score_summarize_and_provenance`.
- **Root Cause**: Subprocess stdout/stderr capture inherited Windows default CP936/GBK encoding while the CLI output or path contained UTF-8 bytes (including Chinese parent directory `期末项目`).
- **Fix / Mitigation**: Run test and CLI commands with `PYTHONUTF8=1` on Windows (`$env:PYTHONUTF8 = "1"` in PowerShell).
- **Verification**: With `PYTHONUTF8=1`, full suite passes `107/107` (`OK`).
- **Report Note**: Document `PYTHONUTF8=1` in Windows reproducibility instructions.

---

## ENG-004: `jev_tiermem` router uses proprietary TypeSafe `noul` API, not OpenAI `/chat/completions`

- **Date / Branch / Scope**: 2026-12-10 | `xiaochen/memory-smurfs` | `vendor/tiermem/jev_tiermem/providers.py`
- **Symptom**: `jev_tiermem` cannot run unmodified with an OpenAI-compatible chat endpoint alone.
- **Root Cause**: `JevRouter` (`providers.py:14-80`) calls a TypeSafe `/api/v1/decide` endpoint (`TYPESAFE_API_KEY`, `typesafe_sdk`/`httpx2`) using a proprietary `{"model", "state", "questions": {name: {"type": "noul", "instructions": ...}}}` schema returning calibrated `noul` probabilities.
- **Fix / Mitigation**: Confirm whether an external gateway exposes a compatible TypeSafe `noul` endpoint; if not, implement an honestly named native SQLite+FTS5 tiered provenance baseline (`TieredSummaryMemory`) and EviRecall intervention (`EviRecallMemory`) without mislabeling it as unmodified Jev.
- **Verification**: Confirmed by direct inspection of `vendor/tiermem/jev_tiermem/providers.py` and `config.py`.
- **Report Note**: Consistent with `docs/proposal.md §2.2` and `docs/plan.md`: distinguish TierMem's trained router, `jev_tiermem`'s TypeSafe judgment service, and any native LLM/heuristic replacement.

---

## ENG-005: Write-time heuristic update cues caused over-invalidation on 500-turn LongMemEval histories

- **Date / Branch / Scope**: 2026-12-11 | `xiaochen/memory-smurfs` & `solo/full-pipeline` | `evirecall/memory/tiered.py` (`EviRecallMemory`)
- **Symptom**: On `pilot-10` (10 real LongMemEval_S questions, ~500 turns/question), `evirecall-full` v1 scored only **1/10 (10.0%)**, whereas `bm25` scored **4/10 (40.0%)** and the `-validity` ablation (`evirecall-no-validity`) immediately recovered to **4/10 (40.0%)**.
- **Root Cause**: v1 `observe()` triggered write-time invalidation whenever an ordinary authoritative turn matched high-frequency English cue words (`"new"`, `"now"`, `"actually"`, `"change"`). Across 500-turn chat histories, dozens of unrelated turns were marked `"current"` and superseded genuinely relevant earlier summaries; during retrieval, those irrelevant `"superseding_ids"` were placed ahead of BM25 relevance hits and consumed the 8-item budget.
- **Fix / Mitigation**: Upgraded `EviRecallMemory` to v2:
  1. Restrict write-time supersession strictly to explicit authoritative `kind="update"` / `apply_update()` events (never heuristically invalidate ordinary `kind="observation"` turns at write time).
  2. Anchor retrieval on query-relevant BM25 hits first, then apply query-scoped temporal/validity tagging (`current` vs `uncertain`) only within the relevant candidate set so irrelevant turns never hijack the retrieval budget.
- **Verification**: Offline unit suite (`tests.test_wp1_evirecall`, `tests.test_wp1_baselines`) 14/14 passing; on `pilot-10` (LongMemEval_S cleaned, DeepSeek, budget=8 items / 8000 chars), `evirecall-full` v2 jumped from **1/10 (10.0%) → 5/10 (50.0%)**, achieving **3/3 (100%) on `knowledge-update`** and outperforming `recent-history` (0/10), `tiered-summary` (3/10), `bm25` (4/10), `-validity` (4/10), and `-recovery` (3/10) at `$0.01088` total execution cost (18 requests).
- **Report Note**: Direct empirical confirmation of the over-invalidation trade-off predicted in `docs/proposal.md §4.1`; keep the v1 (10%) vs `-validity` (40%) vs v2 comparison for the Error Analysis / Design Lessons subsection.

---

## ENG-006: v3 Runner $O(N^2)$ JSONL fsync & full-file re-validation bottleneck

- **Date / Branch / Scope**: 2026-12-11 | `solo/full-pipeline` (`commit b007e92`) | `evirecall/runner/core.py`, `evirecall/runner/records.py`
- **Symptom**: On 102-question LongMemEval runs (~450 turns/episode), per-event source registration plus full-file JSONL tail re-parsing on every group boundary created quadratic local I/O overhead and prevented clean parallel scaling.
- **Root Cause**: `register_source()` flushed/fsynced every individual raw turn to both `sources.jsonl` and `trace.jsonl`, and `execute_tasks()` re-scanned the full JSONL logs from byte 0 after every group to guard against torn writes.
- **Fix / Mitigation**: Implemented batched source registration (`sources.registered_batch`, single fsync per episode), $O(\Delta)$ byte-offset tail validation (preserving exact torn-write detection), and worker-isolated logs merged through a single parent writer (`max_concurrency`).
- **Verification**: 125/125 offline unit tests pass; RQ3 concurrency sweep (`N=12` dev tasks) scales cleanly from `w=1` (21.78s, 33.1 tasks/min) → `w=2` (15.75s, 45.7 tasks/min) → `w=4` (13.66s, 52.7 tasks/min, **1.6x speedup**); full 102-question held-out conditions complete in 80–142s with 0/816 failures.
- **Report Note**: Directly supports Section 3.5 (Crash-Safe Concurrent Harness) and Section 5.3 (RQ3 Concurrency Scaling).

---

## ENG-007: Provider KV-Cache billing distortion (4.5x) across sequential runs

- **Date / Branch / Scope**: 2026-12-11 | `solo/full-pipeline` (`commit b007e92`) | `evirecall/runner/accounting.py`, `results/rq3-v4/`, `results/lme-test102-v4/`
- **Symptom**: On RQ3 concurrency sweeps running the exact same 12 tasks sequentially (`w=1`, then `w=2`, then `w=4`), billed API cost dropped **4.5x** from `$0.0065` (`w=1`) to `$0.0014` (`w=2` and `w=4`). Similarly on `test102-v4`, `evirecall-no-deepsearch` (188 requests) billed only `$0.0339` vs `$0.0623` for `bm25` (102 requests).
- **Root Cause**: DeepSeek applies a 10x input-token discount (`$0.028/M` vs `$0.28/M`) on provider-side prefix KV cache hits across temporally adjacent runs sharing identical session prompts.
- **Fix / Mitigation**: Added cache-neutral `uncached_cost_usd` computation alongside billed `cost_usd` in `evirecall/runner/accounting.py` and summary outputs, pricing all prompt tokens at full non-cached rates.
- **Verification**: Across all three RQ3 concurrency runs (`w=1,2,4`), `uncached_cost_usd` stayed strictly invariant at **`$0.0074`**; on `test102-v4`, `evirecall-no-deepsearch` normalized accurately to `$0.0952` (between `bm25` `$0.0623` and `evirecall-full` `$0.1210`).
- **Report Note**: Key systems & methodology insight highlighted in Abstract, Section 3.5, Table 1, Figure 5, and Conclusion.

---

## ENG-008: DashScope `QWEN_API_KEY` HTTP 401 & independent TypeSafe `jev-1.14.0` cross-provider judge validation

- **Date / Branch / Scope**: 2026-12-11 | `solo/full-pipeline` | `scripts/cross_validate_jev_judge.py`, `results/lme-test102-v4/comparison.json`
- **Symptom**: Probing `QWEN_API_KEY` from `D:\cuhksz-coursework\NLP\.env` returned HTTP 401 `invalid_api_key` on both DashScope CN (`dashscope.aliyuncs.com`) and INTL (`dashscope-intl.aliyuncs.com`) endpoints, preventing Qwen-based cross-provider judging.
- **Root Cause**: Expired or revoked DashScope credential in `.env`.
- **Fix / Mitigation**: Implemented `scripts/cross_validate_jev_judge.py` using the live independent cross-provider TypeSafe `jev-1.14.0` (`JevClient`, calibrated `noul` binary correctness judgment) to independently score all $8 \times 102 = 816$ held-out LongMemEval predictions.
- **Verification**: Pooled DeepSeek vs. Jev agreement across all 816 judgments is **94.24% (769/816)** with **Cohen's $\kappa = 0.8848$**, confirming full ranking stability (`evirecall-full`/`-jev` 70.6–72.5% vs `bm25` 61.8% vs `tiered-summary` 29.4% vs `recent-history` 5.9%).
- **Report Note**: Disclosed transparently in Section 4 (Dual-Provider Judge Cross-Validation) and Section 6 (Limitations).


