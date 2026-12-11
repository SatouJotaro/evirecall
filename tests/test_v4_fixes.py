"""Unit tests for v4 P0/P1 fixes: batch fsync, tail validation, runner concurrency, judge cache pricing,
slot-quota cross-session fusion, implicit-update cues, Jev dual-process routing, post-DeepSearch verifier,
and WP2 offline error analysis + inter-judge agreement."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from evirecall.agents.llm import DeclaredPricing, OpenAICompatibleConfig, parse_usage
from evirecall.agents.smurfs import (
    SmurfsEvidenceAgent,
    make_smurfs_no_deepsearch_agent,
    make_smurfs_no_verifier_agent,
)
from evirecall.contracts import (
    MemoryScope,
    Observation,
    RetrievalBudget,
    TaskInput,
)
from evirecall.evaluation.errors import analyze_longmemeval_run, judge_agreement
from evirecall.evaluation.judge import _usage as judge_usage
from evirecall.memory.jev_client import JevClient, JevConfig
from evirecall.memory.tiered import EviRecallMemory, make_evirecall_memory
from evirecall.runner.accounting import CallLedger
from evirecall.runner.backends import resolve_backend
from evirecall.runner.core import FixtureAgent, FixtureMemory, execute_tasks
from evirecall.runner.records import append_jsonl_batch, read_jsonl, validate_jsonl_tail
from evirecall.runner.runtime import ExecutionLimits, RuntimeContext


def _obs(
    sid: str,
    text: str,
    *,
    role: str = "user",
    ts: str = "2026-10-01T10:00:00Z",
    kind: str = "observation",
) -> Observation:
    return Observation(source_id=sid, text=text, writer_role=role, timestamp=ts, kind=kind)


class RunnerSpeedupAndConcurrencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_append_jsonl_batch_single_fsync_and_incremental_tail_validation(self) -> None:
        path = self.root / "batch.jsonl"
        rows = [{"i": i, "text": f"row-{i}"} for i in range(50)]
        with mock.patch("evirecall.runner.records.os.fsync") as mocked_fsync:
            append_jsonl_batch(path, rows)
            self.assertEqual(mocked_fsync.call_count, 1)

        off1, warn1 = validate_jsonl_tail(path, 0)
        self.assertEqual(warn1, [])
        self.assertEqual(off1, path.stat().st_size)

        # Append a torn unterminated tail and validate only from off1 onward.
        with path.open("ab") as stream:
            stream.write(b'{"i": 51, "broken": ')
        off2, warn2 = validate_jsonl_tail(path, off1)
        self.assertEqual(len(warn2), 1)
        self.assertGreater(off2, off1)

    def test_execute_tasks_concurrent_groups_and_batch_registration(self) -> None:
        tasks = [
            TaskInput(
                dataset="unit",
                task_id=f"conc-{i}",
                group_id=f"g-{i}",
                session_id="s1",
                query=f"query {i}",
                events=tuple(
                    _obs(f"conc-{i}-s0-t{j}", f"fact {i} turn {j}")
                    for j in range(6)
                ),
            )
            for i in range(4)
        ]
        out_dir = self.root / "run-conc"
        summary = execute_tasks(
            tasks,
            out_dir,
            condition="concurrent-test",
            agent_factory=FixtureAgent,
            memory_factory=FixtureMemory,
            history_mode="independent",
            max_concurrency=3,
        )
        self.assertEqual(summary["counts"]["completed"], 4)
        self.assertEqual(summary["counts"]["failed"], 0)
        execution = json.loads((out_dir / "execution.json").read_text(encoding="utf-8"))
        self.assertIsNone(execution["stop_reason"])

        manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["max_concurrency"], 3)

        sources = read_jsonl(out_dir / "sources.jsonl").records
        self.assertEqual(len(sources), 24)
        traces = read_jsonl(out_dir / "trace.jsonl").records
        batch_events = [t for t in traces if t["operation"] == "sources.registered_batch"]
        self.assertEqual(len(batch_events), 4)
        self.assertTrue(all(ev["payload"]["count"] == 6 for ev in batch_events))


class PricingAndAccountingTests(unittest.TestCase):
    def test_judge_and_llm_cache_hit_and_uncached_cost_normalization(self) -> None:
        pricing_with_cache = {
            "source": "deepseek-2026",
            "input_usd_per_million": 0.28,
            "output_usd_per_million": 0.42,
            "cache_hit_usd_per_million": 0.028,
        }
        payload_ds = {
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 100,
                "prompt_cache_hit_tokens": 800,
            }
        }
        u = judge_usage(payload_ds, pricing_with_cache)
        self.assertIsNotNone(u)
        assert u is not None
        expected_billed = (200 * 0.28 + 800 * 0.028 + 100 * 0.42) / 1_000_000
        expected_uncached = (1000 * 0.28 + 100 * 0.42) / 1_000_000
        self.assertAlmostEqual(u["cost_usd"], expected_billed, places=10)
        self.assertAlmostEqual(u["uncached_cost_usd"], expected_uncached, places=10)
        self.assertEqual(u["cached_input_tokens"], 800)

        # Without cache_hit_usd_per_million, billed cost stays None (fail-closed) while uncached_cost_usd is computed.
        pricing_no_cache = {
            "source": "openai-2026",
            "input_usd_per_million": 1.0,
            "output_usd_per_million": 2.0,
        }
        u_nocache = judge_usage(
            {"usage": {"prompt_tokens": 500, "completion_tokens": 50, "prompt_tokens_details": {"cached_tokens": 100}}},
            pricing_no_cache,
        )
        assert u_nocache is not None
        self.assertIsNone(u_nocache["cost_usd"])
        self.assertAlmostEqual(u_nocache["uncached_cost_usd"], (500 * 1.0 + 50 * 2.0) / 1_000_000, places=10)

        # LLM parse_usage matches the same normalization contract.
        llm_u = parse_usage(
            payload_ds,
            DeclaredPricing("deepseek-2026", 0.28, 0.42, cache_hit_usd_per_million=0.028),
        )
        assert llm_u is not None
        self.assertAlmostEqual(llm_u["cost_usd"], expected_billed, places=10)
        self.assertAlmostEqual(llm_u["uncached_cost_usd"], expected_uncached, places=10)


class TieredAndSmurfsV4Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_slot_quota_fusion_reaches_cross_session_and_same_session_neighbors(self) -> None:
        mem = make_evirecall_memory()
        self.addCleanup(mem.close)
        mem.reset(MemoryScope("r1", "evirecall", "unit", "g-fusion", store_path=str(self.root / "s1")))

        # Session 1 has 5 high-BM25 raw turns plus an immediate neighbor turn without the exact keyword.
        mem.observe(_obs("q1-s000000-t000000", "My marathon training race plan starts in March.", ts="2026-01-01T10:00:00Z"))
        mem.observe(_obs("q1-s000000-t000001", "The target finish time is 3 hours 45 minutes.", ts="2026-01-01T10:01:00Z"))
        for idx in range(2, 8):
            mem.observe(
                _obs(
                    f"q1-s000000-t{idx:06d}",
                    f"Marathon training race log entry {idx}: marathon race pace drills.",
                    ts=f"2026-01-01T10:0{idx}:00Z",
                )
            )
        # Session 2 mentions marathon once alongside a key cross-session fact.
        mem.observe(
            _obs(
                "q1-s000001-t000000",
                "For my marathon, my coach Elena recommended carbon-plated shoes.",
                ts="2026-02-01T10:00:00Z",
            )
        )

        pkt = mem.retrieve(
            "What is my marathon training race target finish time and coach shoe recommendation?",
            RetrievalBudget(max_items=6, max_characters=4000),
        )
        sids = {sid for item in pkt.items for sid in item.source_ids}
        # Same-session neighbor t000001 and cross-session s000001-t000000 must be reachable inside max_items=6!
        self.assertIn("q1-s000001-t000000", sids)
        self.assertIn("q1-s000000-t000001", sids)

    def test_implicit_update_cue_marks_older_and_agent_repeats_uncertain(self) -> None:
        mem = make_evirecall_memory()
        self.addCleanup(mem.close)
        mem.reset(MemoryScope("r1", "evirecall", "unit", "g-implicit", store_path=str(self.root / "s2")))
        mem.observe(_obs("u1", "We booked Teaching Building Hall A for the NLP keynote talk.", role="user", ts="2026-12-01T09:00:00Z"))
        mem.observe(_obs("u2", "Actually, we switched the NLP keynote talk to Shaw Auditorium.", role="user", ts="2026-12-06T12:00:00Z"))
        mem.observe(_obs("p1", "Planner memo: NLP keynote talk takes place in Teaching Building Hall A.", role="planner", ts="2026-12-07T09:00:00Z"))
        mem.observe(_obs("e1", "Executor signage: NLP keynote talk in Teaching Building Hall A.", role="executor", ts="2026-12-07T09:15:00Z"))

        pkt = mem.retrieve("Which auditorium is booked for the NLP keynote talk?", RetrievalBudget(max_items=4, max_characters=2000))
        by_sid = {item.source_ids[0]: item for item in pkt.items}
        self.assertEqual(by_sid["u2"].validity, "current")
        self.assertEqual(by_sid["u1"].validity, "uncertain")
        self.assertEqual(by_sid["p1"].validity, "uncertain")
        # Authoritative turns must precede non-authoritative repetitions.
        order = [item.source_ids[0] for item in pkt.items]
        self.assertLess(order.index("u2"), order.index("p1"))

    def test_post_deepsearch_recomputes_should_verify_and_jev_bypass(self) -> None:
        # 1) Post-DeepSearch verifier recomputation: initial retrieve has 1 item -> DeepSearch adds 2nd timestamp -> Verifier runs!
        calls: list[str] = []

        def fake_transport(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            req = json.loads(body.decode("utf-8"))
            sys_p = req["messages"][0]["content"]
            if "Planner role" in sys_p:
                calls.append("deepsearch_plan")
                content = json.dumps({"queries": ["Shaw Auditorium keynote"]})
            elif "Verifier role" in sys_p:
                calls.append("verifier")
                content = json.dumps({"supported": True, "stale_risk": False, "reason": "ok", "revised_answer": None})
            else:
                calls.append("answer")
                content = "Not enough information in the retrieved evidence." if len(calls) == 1 else "Shaw Auditorium"
            return {
                "model": "deepseek-chat-test",
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
            }

        cfg = OpenAICompatibleConfig(
            endpoint="http://127.0.0.1:9999/v1/chat/completions",
            model="deepseek-chat",
            api_key_env=None,
        )
        agent = SmurfsEvidenceAgent(cfg, verify_mode="selective", transport=fake_transport, enable_deepsearch=True)
        mem = EviRecallMemory(enable_validity=True, enable_recovery=True)
        self.addCleanup(mem.close)
        mem.reset(MemoryScope("r1", "evirecall", "unit", "g-ds", store_path=str(self.root / "s3")))
        task = TaskInput(
            dataset="unit",
            task_id="ds-verify",
            group_id="g-ds",
            session_id="s1",
            query="Where is the evening reception?",
            events=(
                _obs("s1-t0", "The evening reception starts at 7pm.", ts="2026-12-01T09:00:00Z"),
                _obs("s2-t0", "Keynote gala moved to Shaw Auditorium.", ts="2026-12-06T09:00:00Z"),
            ),
        )
        traces: list[tuple[str, str, dict]] = []
        ledger = CallLedger(self.root / "calls-ds.jsonl", {"run_id": "r1"})
        ctx = RuntimeContext(
            task,
            lambda role, op, pl: traces.append((role, op, pl)),
            lambda obs: None,
            {e.source_id: e for e in task.events},
            ledger,
            self.root / "s3",
            ExecutionLimits(max_attempts=1, max_calls=10),
        )
        agent.run(task, mem, RetrievalBudget(max_items=2, max_characters=1000), ctx)
        self.assertIn("verifier", calls)
        handoffs = [pl for _, op, pl in traces if op == "smurfs.handoff"]
        self.assertTrue(handoffs[-1]["triggered"])
        self.assertTrue(handoffs[-1]["post_deepsearch"])

        # 2) Jev bypasses LLM verifier when confident (low stale_risk, high supported, no hard superseded).
        jev_calls: list[str] = []

        def jev_transport(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            jev_calls.append("jev")
            return {
                "model": "qwen-jev-test",
                "answers": {
                    "stale_risk": {"type": "noul", "noul": 0.05},
                    "supported": {"type": "noul", "noul": 0.96},
                },
                "usage": {"input_tokens": 30, "output_tokens": 5},
            }

        llm_calls: list[str] = []

        def llm_transport_bypass(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            req = json.loads(body.decode("utf-8"))
            llm_calls.append("verifier" if "Verifier role" in req["messages"][0]["content"] else "answer")
            return {
                "model": "deepseek-chat-test",
                "choices": [{"message": {"role": "assistant", "content": "Two trips: Rome and Kyoto."}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10},
            }

        jev = JevClient(
            JevConfig(endpoint="http://127.0.0.1:9998/v1/systemone", api_key_envs=(), expected_model="qwen-jev-test"),
            transport=jev_transport,
        )
        agent_jev = SmurfsEvidenceAgent(cfg, verify_mode="selective", transport=llm_transport_bypass, jev_client=jev)
        mem2 = EviRecallMemory(enable_validity=True, enable_recovery=True)
        self.addCleanup(mem2.close)
        mem2.reset(MemoryScope("r1", "evirecall", "unit", "g-jev", store_path=str(self.root / "s4")))
        task2 = TaskInput(
            dataset="unit",
            task_id="jev-bypass",
            group_id="g-jev",
            session_id="s1",
            query="Which cities did I visit on my travel trips?",
            events=(
                _obs("t1", "My spring travel trip was to Rome.", ts="2026-03-01T09:00:00Z"),
                _obs("t2", "My autumn travel trip was to Kyoto.", ts="2026-10-01T09:00:00Z"),
            ),
        )
        traces2: list[tuple[str, str, dict]] = []
        ledger2 = CallLedger(self.root / "calls-jev.jsonl", {"run_id": "r1"})
        ctx2 = RuntimeContext(
            task2,
            lambda role, op, pl: traces2.append((role, op, pl)),
            lambda obs: None,
            {e.source_id: e for e in task2.events},
            ledger2,
            self.root / "s4",
            ExecutionLimits(max_attempts=1, max_calls=10),
        )
        agent_jev.run(task2, mem2, RetrievalBudget(max_items=4, max_characters=1000), ctx2)
        self.assertEqual(jev_calls, ["jev"])
        self.assertEqual(llm_calls, ["answer"])  # Verifier bypassed by confident Jev gate!
        handoffs2 = [pl for _, op, pl in traces2 if op == "smurfs.handoff"]
        self.assertFalse(handoffs2[-1]["triggered"])
        self.assertTrue(handoffs2[-1]["jev_bypassed"])

    def test_new_agent_factories_resolve(self) -> None:
        for spec in (
            "evirecall.agents.smurfs:make_smurfs_no_deepsearch_agent",
            "evirecall.agents.smurfs:make_smurfs_no_verifier_agent",
        ):
            factory, info = resolve_backend(spec, "agent")
            self.assertEqual(info["requested_spec"], spec)
        self.assertFalse(make_smurfs_no_deepsearch_agent().enable_deepsearch)
        self.assertEqual(make_smurfs_no_verifier_agent().verify_mode, "never")


class ErrorAnalysisAndJudgeAgreementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_error_analysis_and_cohens_kappa(self) -> None:
        run_dir = self.root / "run"
        judge_a = self.root / "judge_a"
        judge_b = self.root / "judge_b"
        run_dir.mkdir()
        judge_a.mkdir()
        judge_b.mkdir()
        (run_dir / "manifest.json").write_text(
            json.dumps({"condition": "evirecall-full", "budget": {"max_characters": 8000}}),
            encoding="utf-8",
        )
        refs_path = self.root / "refs.jsonl"
        refs = [
            {
                "task_id": "t1",
                "question_id": "q1",
                "question_type": "knowledge-update",
                "answer_session_ids": ["gold_s1"],
                "source_id_mapping": {"s1-t0": {"session_id": "gold_s1"}},
                "abstention": False,
            },
            {
                "task_id": "t2",
                "question_id": "q2",
                "question_type": "multi-session",
                "answer_session_ids": ["gold_s2"],
                "source_id_mapping": {"s9-t0": {"session_id": "filler_s9"}},
                "abstention": False,
            },
        ]
        refs_path.write_text("\n".join(json.dumps(r) for r in refs) + "\n", encoding="utf-8")
        results = [
            {"task_id": "t1", "status": "completed", "prediction": "New answer", "evidence": {"items": [{"source_ids": ["s1-t0"], "text": "fact", "writer_role": "user", "validity": "current"}]}},
            {"task_id": "t2", "status": "completed", "prediction": "Wrong", "evidence": {"items": [{"source_ids": ["s9-t0"], "text": "filler", "writer_role": "assistant", "validity": "unreviewed"}]}},
        ]
        (run_dir / "results.jsonl").write_text("\n".join(json.dumps(r) for r in results) + "\n", encoding="utf-8")
        (run_dir / "trace.jsonl").write_text("", encoding="utf-8")
        (judge_a / "official-results.jsonl").write_text(
            json.dumps({"question_id": "q1", "autoeval_label": {"label": True}}) + "\n"
            + json.dumps({"question_id": "q2", "autoeval_label": {"label": False}}) + "\n",
            encoding="utf-8",
        )
        (judge_b / "official-results.jsonl").write_text(
            json.dumps({"question_id": "q1", "autoeval_label": {"label": True}}) + "\n"
            + json.dumps({"question_id": "q2", "autoeval_label": {"label": False}}) + "\n",
            encoding="utf-8",
        )

        report = analyze_longmemeval_run(run_dir, judge_a, refs_path)
        self.assertEqual(report["correct"], 1)
        self.assertEqual(report["incorrect"], 1)
        self.assertAlmostEqual(report["gold_session_recall_any"], 0.5)
        self.assertEqual(report["error_buckets"].get("retrieval_complete_miss"), 1)

        agree = judge_agreement(judge_a, judge_b)
        self.assertEqual(agree["shared"], 2)
        self.assertAlmostEqual(agree["agreement"], 1.0)
        self.assertAlmostEqual(agree["cohens_kappa"], 1.0)


if __name__ == "__main__":
    unittest.main()
