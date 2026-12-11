"""Offline unit tests for JevClient, TieredSummaryMemory, EviRecallMemory (with ablations), and SmurfsEvidenceAgent."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest

from evirecall.agents.llm import DeclaredPricing, OpenAICompatibleConfig
from evirecall.agents.smurfs import (
    SmurfsEvidenceAgent,
    make_smurfs_agent,
    make_smurfs_always_verify_agent,
)
from evirecall.contracts import (
    ContractError,
    MemoryScope,
    Observation,
    RetrievalBudget,
    TaskInput,
)
from evirecall.memory.jev_client import JevClient, JevConfig, normalize_jev_endpoint
from evirecall.memory.tiered import (
    EviRecallMemory,
    TieredSummaryMemory,
    make_evirecall_memory,
    make_evirecall_no_recovery_memory,
    make_evirecall_no_validity_memory,
    make_evirecall_validity_only_off_memory,
    make_tiered_summary_memory,
)
from evirecall.runner.accounting import CallLedger
from evirecall.runner.backends import resolve_backend
from evirecall.runner.records import read_jsonl
from evirecall.runner.runtime import ExecutionLimits, RuntimeContext


def _obs(
    source_id: str,
    text: str,
    role: str = "user",
    ts: str | None = "2026-10-01T10:00:00Z",
    kind: str = "observation",
    raw_time: str | None = None,
) -> Observation:
    return Observation(
        source_id=source_id,
        text=text,
        writer_role=role,
        timestamp=ts,
        kind=kind,
        source_time_raw=raw_time,
    )


class JevClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_endpoint_normalization_prevents_double_suffix(self) -> None:
        self.assertEqual(
            normalize_jev_endpoint(base_url="https://api.typesafe.ai"),
            "https://api.typesafe.ai/v1/systemone",
        )
        self.assertEqual(
            normalize_jev_endpoint(base_url="https://api.typesafe.ai/v1/"),
            "https://api.typesafe.ai/v1/systemone",
        )
        self.assertEqual(
            normalize_jev_endpoint(base_url="https://api.typesafe.ai/v1/systemone"),
            "https://api.typesafe.ai/v1/systemone",
        )
        self.assertEqual(
            normalize_jev_endpoint(api_url="https://jevtypesafeai.com/api/v1/decide"),
            "https://jevtypesafeai.com/api/v1/decide",
        )

    def test_ascii_json_escaping_and_loopback_accounting(self) -> None:
        captured_raw_bodies: list[bytes] = []

        class _JevHandler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                captured_raw_bodies.append(raw)
                body = json.dumps({
                    "model": "jev-1.14.0",
                    "answers": {
                        "budget_changed": {"type": "noul", "noul": 0.94},
                    },
                    "usage": {"input_tokens": 500, "output_tokens": 0},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), _JevHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        cfg = JevConfig(
            endpoint=f"http://127.0.0.1:{port}/v1/systemone",
            model="jev-latest",
            api_key_envs=(),
            expected_model="jev-1.13.0",  # Intentionally mismatch to test drift detection
            input_usd_per_million=0.042,
        )
        client = JevClient(cfg)
        task = TaskInput(
            dataset="unit",
            task_id="jev-1",
            group_id="g1",
            session_id="s1",
            query="预算有没有变化？",
            events=(_obs("e1", "用户把东京旅行预算从2000美元调低到1000美元。"),),
        )
        ledger = CallLedger(self.root / "calls.jsonl", {"run_id": "r1"})
        ctx = RuntimeContext(
            task,
            lambda *a: None,
            lambda *a: None,
            {e.source_id: e for e in task.events},
            ledger,
            self.root / "store",
            ExecutionLimits(max_attempts=1, max_calls=5, max_cost_usd=1.0),
        )
        res = client.noul(
            state="用户把东京旅行预算从2000美元调低到1000美元。",
            questions={"budget_changed": "用户是否调低了旅行预算？"},
            emit=ctx,
        )
        self.assertEqual(res.actual_model, "jev-1.14.0")
        self.assertTrue(res.model_drift)
        self.assertAlmostEqual(res.nouls["budget_changed"], 0.94)
        # Verify payload was strictly ASCII-escaped (\uXXXX) for Chinese characters.
        self.assertEqual(len(captured_raw_bodies), 1)
        self.assertTrue(all(b < 128 for b in captured_raw_bodies[0]))
        self.assertIn(b"\\u", captured_raw_bodies[0])

        summary = ledger.summary("jev-1")
        self.assertEqual(summary["requests"], 1)
        self.assertEqual(summary["input_tokens"], 500)
        self.assertAlmostEqual(summary["cost_usd"], 500 * 0.042 / 1_000_000)


class EviRecallMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _scope(self, name: str) -> MemoryScope:
        return MemoryScope(
            run_id="r1",
            condition=name,
            dataset="unit",
            group_id=name,
            store_path=str(self.root / name),
        )

    def test_tiered_summary_provenance_and_budget(self) -> None:
        mem = make_tiered_summary_memory()
        self.addCleanup(mem.close)
        mem.reset(self._scope("tiered"))
        mem.observe(_obs("s1-t0", "Initial travel plan: Kyoto luxury ryokan with budget 2000 USD."))
        mem.observe(_obs("s2-t0", "Groceries list: apples, oat milk, and coffee beans."))
        pkt = mem.retrieve("What is the Kyoto travel budget?", RetrievalBudget(max_items=2, max_characters=400))
        self.assertEqual(pkt.route, "tiered-summary")
        self.assertGreaterEqual(len(pkt.items), 1)
        self.assertEqual(pkt.items[0].source_ids, ("s1-t0",))
        self.assertLessEqual(sum(len(i.text) for i in pkt.items), 400)

    def test_authority_validity_filtering_and_non_authority_agent_repetition(self) -> None:
        mem = make_evirecall_memory()
        self.addCleanup(mem.close)
        mem.reset(self._scope("evirecall-auth"))

        # 1. Original user plan
        mem.observe(_obs("u1", "My Kyoto travel budget is 2000 USD and I want a luxury hotel.", role="user", ts="2026-10-01T10:00:00Z"))
        # 2. Authoritative user update reducing budget
        mem.apply_update(_obs("u2", "Update: reduce my Kyoto travel budget to 900 USD and choose a budget hotel.", role="user", ts="2026-10-02T10:00:00Z", kind="update"))
        # 3. Two non-authoritative agents repeating the STALE plan must NOT supersede u2!
        mem.apply_update(_obs("a1", "Planner recalls Kyoto travel budget is 2000 USD luxury hotel.", role="planner", ts="2026-10-03T10:00:00Z", kind="update"))
        mem.apply_update(_obs("a2", "Executor confirms Kyoto travel budget is 2000 USD luxury hotel.", role="executor", ts="2026-10-03T10:05:00Z", kind="update"))

        summaries = mem.inspect_summaries()
        by_src = {s["source_ids"][0]: s for s in summaries}
        self.assertEqual(by_src["u1"]["validity"], "superseded")
        self.assertIn("u2", by_src["u1"]["superseded_by"])
        # Authoritative update u2 MUST remain current despite planner/executor repeating stale fact.
        self.assertEqual(by_src["u2"]["validity"], "current")
        self.assertEqual(by_src["a1"]["validity"], "unreviewed")
        self.assertEqual(by_src["a2"]["validity"], "unreviewed")

        # Retrieval must recover authoritative raw u2 first with validity="current".
        pkt = mem.retrieve("What is the current Kyoto travel budget?", RetrievalBudget(max_items=2, max_characters=600))
        self.assertEqual(pkt.route, "evirecall-recovered")
        self.assertGreaterEqual(len(pkt.items), 1)
        self.assertEqual(pkt.items[0].source_ids, ("u2",))
        self.assertEqual(pkt.items[0].validity, "current")
        self.assertIn("900 USD", pkt.items[0].text)

    def test_ablations_no_validity_and_no_recovery(self) -> None:
        # -validity ablation: u1 is NOT marked superseded.
        no_val = make_evirecall_no_validity_memory()
        self.addCleanup(no_val.close)
        no_val.reset(self._scope("ablation-no-val"))
        no_val.observe(_obs("u1", "Kyoto travel budget is 2000 USD.", role="user", ts="2026-10-01T10:00:00Z"))
        no_val.apply_update(_obs("u2", "Kyoto travel budget reduced to 900 USD.", role="user", ts="2026-10-02T10:00:00Z", kind="update"))
        summaries_nv = {s["source_ids"][0]: s for s in no_val.inspect_summaries()}
        self.assertEqual(summaries_nv["u1"]["validity"], "unreviewed")
        pkt_nv = no_val.retrieve("Kyoto travel budget", RetrievalBudget(max_items=2, max_characters=400))
        self.assertEqual(pkt_nv.route, "evirecall-no-validity")

        # -recovery ablation: u1 IS marked superseded and filtered out, returns summary (sum-...) not raw recovery.
        no_rec = make_evirecall_no_recovery_memory()
        self.addCleanup(no_rec.close)
        no_rec.reset(self._scope("ablation-no-rec"))
        no_rec.observe(_obs("u1", "Kyoto travel budget is 2000 USD.", role="user", ts="2026-10-01T10:00:00Z"))
        no_rec.apply_update(_obs("u2", "Kyoto travel budget reduced to 900 USD.", role="user", ts="2026-10-02T10:00:00Z", kind="update"))
        pkt_nr = no_rec.retrieve("Kyoto travel budget", RetrievalBudget(max_items=2, max_characters=400))
        self.assertEqual(pkt_nr.route, "evirecall-no-recovery")
        self.assertEqual(len(pkt_nr.items), 1)
        self.assertTrue(pkt_nr.items[0].evidence_id.startswith("sum-"))
        self.assertEqual(pkt_nr.items[0].validity, "current")

    def test_validity_only_ablation_keeps_pipeline_but_drops_validity_signals(self) -> None:
        full = make_evirecall_memory()
        off = make_evirecall_validity_only_off_memory()
        for mem, name in ((full, "vo-full"), (off, "vo-off")):
            self.addCleanup(mem.close)
            mem.reset(self._scope(name))
            mem.observe(_obs("u1", "Kyoto travel budget is 2000 USD.", role="user", ts="2026-10-01T10:00:00Z"))
            mem.observe(_obs("u1b", "Kyoto hotel near Gion please.", role="user", ts="2026-10-01T10:05:00Z"))
            mem.apply_update(_obs("u2", "Kyoto travel budget reduced to 900 USD.", role="user", ts="2026-10-02T10:00:00Z", kind="update"))
        budget = RetrievalBudget(max_items=4, max_characters=800)
        pkt_full = full.retrieve("Kyoto travel budget", budget)
        pkt_off = off.retrieve("Kyoto travel budget", budget)
        self.assertEqual(pkt_off.route, "evirecall-validity-only-off")
        # Same raw-evidence pipeline (raw source IDs, not BM25-only summaries) ...
        self.assertTrue(all(not i.evidence_id.startswith("sum-") for i in pkt_off.items))
        self.assertEqual({i.evidence_id for i in pkt_off.items}, {i.evidence_id for i in pkt_full.items})
        # ... but no validity signal survives and nothing is superseded.
        self.assertTrue(all(i.validity == "unreviewed" for i in pkt_off.items))
        self.assertIn("current", {i.validity for i in pkt_full.items})
        self.assertTrue(all(s["validity"] == "unreviewed" for s in off.inspect_summaries()))

    def test_factory_specs_resolve_without_side_effects(self) -> None:
        specs = (
            ("evirecall.memory.tiered:make_tiered_summary_memory", "memory"),
            ("evirecall.memory.tiered:make_evirecall_memory", "memory"),
            ("evirecall.memory.tiered:make_evirecall_no_validity_memory", "memory"),
            ("evirecall.memory.tiered:make_evirecall_no_recovery_memory", "memory"),
            ("evirecall.agents.smurfs:make_smurfs_agent", "agent"),
            ("evirecall.agents.smurfs:make_smurfs_always_verify_agent", "agent"),
            ("evirecall.agents.smurfs:make_smurfs_jev_agent", "agent"),
        )
        for spec, role in specs:
            factory, info = resolve_backend(spec, role)
            self.assertEqual(info["requested_spec"], spec)
            self.assertTrue(Path(info["source_path"]).is_file())

    def test_verbose_assistant_cap_prevents_session_starvation(self) -> None:
        mem = make_evirecall_memory()
        self.addCleanup(mem.close)
        mem.reset(self._scope("starvation"))
        # Verbose assistant essay mentioning photography should not consume the entire 1200-char budget.
        mem.observe(_obs("s1-t0", "photography tips " + ("detail " * 250), role="assistant", ts="2026-10-01T10:00:00Z"))
        mem.observe(_obs("s2-t0", "My photography camera is a Fujifilm X-T5.", role="user", ts="2026-10-02T10:00:00Z"))
        pkt = mem.retrieve("What photography camera do I use?", RetrievalBudget(max_items=4, max_characters=1200))
        all_sources = {sid for item in pkt.items for sid in item.source_ids}
        self.assertIn("s2-t0", all_sources)
        self.assertLessEqual(sum(len(i.text) for i in pkt.items), 1200)


class SmurfsEvidenceAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_selective_verifier_triggers_recovery_on_superseded_update(self) -> None:
        call_log: list[str] = []

        def fake_transport(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            req = json.loads(body.decode("utf-8"))
            sys_prompt = req["messages"][0]["content"]
            if "Verifier role" in sys_prompt:
                call_log.append("verifier")
                content = json.dumps({
                    "supported": False,
                    "stale_risk": True,
                    "reason": "Draft used stale 2000 USD budget instead of updated 900 USD.",
                    "revised_answer": "900 USD",
                })
            elif "evidence-aware recovery" in sys_prompt:
                call_log.append("recovery")
                content = "The updated Kyoto travel budget is 900 USD."
            else:
                call_log.append("answer")
                content = "The Kyoto travel budget is 2000 USD."  # Simulated stale draft!
            return {
                "model": "deepseek-chat-test",
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            }

        cfg = OpenAICompatibleConfig(
            endpoint="http://127.0.0.1:9999/v1/chat/completions",
            model="deepseek-chat",
            api_key_env=None,
            pricing=DeclaredPricing(source="unit", input_usd_per_million=0.28, output_usd_per_million=0.42),
        )
        agent = SmurfsEvidenceAgent(cfg, verify_mode="selective", transport=fake_transport)
        memory = EviRecallMemory(enable_validity=True, enable_recovery=True)
        self.addCleanup(memory.close)
        memory.reset(MemoryScope("r1", "evirecall", "unit", "g1", store_path=str(self.root / "store")))

        task = TaskInput(
            dataset="unit",
            task_id="smurfs-1",
            group_id="g1",
            session_id="s1",
            query="What is my Kyoto travel budget?",
            events=(
                _obs("u1", "My Kyoto travel budget is 2000 USD.", role="user", ts="2026-10-01T10:00:00Z"),
                _obs("u2", "Update: reduce Kyoto travel budget to 900 USD.", role="user", ts="2026-10-02T10:00:00Z", kind="update"),
            ),
        )
        traces: list[tuple[str, str, dict]] = []
        ledger = CallLedger(self.root / "calls.jsonl", {"run_id": "r1"})
        ctx = RuntimeContext(
            task,
            lambda role, op, payload: traces.append((role, op, payload)),
            lambda obs: None,
            {e.source_id: e for e in task.events},
            ledger,
            self.root / "store",
            ExecutionLimits(max_attempts=1, max_calls=10, max_cost_usd=1.0),
        )
        out = agent.run(task, memory, RetrievalBudget(max_items=2, max_characters=600), ctx)
        self.assertEqual(call_log, ["answer", "verifier", "recovery"])
        self.assertEqual(out.status, "completed")
        self.assertIn("900 USD", out.prediction or "")
        self.assertEqual(out.usage.requests, 3)

        summary = ledger.summary("smurfs-1")
        self.assertEqual(summary["requests"], 3)
        self.assertEqual(summary["input_tokens"], 300)
        ops = [op for _, op, _ in traces]
        self.assertIn("smurfs.handoff", ops)
        self.assertIn("verifier.verdict", ops)
        self.assertIn("verifier.recovery", ops)

    def test_selective_verifier_skips_on_clean_unmodified_history(self) -> None:
        calls = {"n": 0}

        def fake_transport(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            calls["n"] += 1
            return {
                "model": "deepseek-chat-test",
                "choices": [{"message": {"role": "assistant", "content": "Portland"}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 5},
            }

        cfg = OpenAICompatibleConfig(
            endpoint="http://127.0.0.1:9999/v1/chat/completions",
            model="deepseek-chat",
            api_key_env=None,
        )
        agent = SmurfsEvidenceAgent(cfg, verify_mode="selective", transport=fake_transport)
        memory = EviRecallMemory(enable_validity=True, enable_recovery=True)
        self.addCleanup(memory.close)
        memory.reset(MemoryScope("r1", "evirecall", "unit", "g2", store_path=str(self.root / "store2")))

        task = TaskInput(
            dataset="unit",
            task_id="smurfs-clean",
            group_id="g2",
            session_id="s1",
            query="Where did I buy the bicycle?",
            events=(_obs("u1", "I bought a vintage bicycle in Portland.", role="user"),),
        )
        ledger = CallLedger(self.root / "calls-clean.jsonl", {"run_id": "r1"})
        ctx = RuntimeContext(
            task,
            lambda *a: None,
            lambda *a: None,
            {e.source_id: e for e in task.events},
            ledger,
            self.root / "store2",
            ExecutionLimits(max_attempts=1, max_calls=5, max_cost_usd=None),
        )
        out = agent.run(task, memory, RetrievalBudget(max_items=2, max_characters=400), ctx)
        self.assertEqual(calls["n"], 1)  # Verifier cleanly skipped on unmodified history
        self.assertEqual(out.prediction, "Portland")

    def test_smurfs_agent_runs_on_bm25_control_without_deepsearch(self) -> None:
        """Agent-matched control: Smurfs roles over plain BM25 memory (no search_extra -> no DeepSearch)."""
        from evirecall.memory.baselines import BM25Memory

        calls = {"n": 0}

        def fake_transport(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            calls["n"] += 1
            return {
                "model": "deepseek-chat-test",
                "choices": [{"message": {"role": "assistant", "content": "Portland"}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 5},
            }

        cfg = OpenAICompatibleConfig(
            endpoint="http://127.0.0.1:9999/v1/chat/completions",
            model="deepseek-chat",
            api_key_env=None,
        )
        agent = SmurfsEvidenceAgent(cfg, verify_mode="selective", transport=fake_transport)
        memory = BM25Memory()
        self.addCleanup(memory.close)
        memory.reset(MemoryScope("r1", "bm25", "unit", "g9", store_path=str(self.root / "store-bm25")))
        task = TaskInput(
            dataset="unit",
            task_id="smurfs-bm25",
            group_id="g9",
            session_id="s1",
            query="Where did I buy the bicycle?",
            events=(_obs("u1", "I bought a vintage bicycle in Portland.", role="user"),),
        )
        ledger = CallLedger(self.root / "calls-bm25.jsonl", {"run_id": "r1"})
        ctx = RuntimeContext(
            task,
            lambda *a: None,
            lambda *a: None,
            {e.source_id: e for e in task.events},
            ledger,
            self.root / "store-bm25",
            ExecutionLimits(max_attempts=1, max_calls=5, max_cost_usd=None),
        )
        out = agent.run(task, memory, RetrievalBudget(max_items=2, max_characters=400), ctx)
        self.assertEqual(out.prediction, "Portland")
        self.assertGreaterEqual(calls["n"], 1)

    def test_bounded_deepsearch_recovers_missing_multi_session_fact(self) -> None:
        stages: list[str] = []

        def fake_transport(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            req = json.loads(body.decode("utf-8"))
            sys_prompt = req["messages"][0]["content"]
            user_prompt = req["messages"][1]["content"]
            if "Planner role" in sys_prompt:
                stages.append("expand_query")
                content = json.dumps({"queries": ["brother sister family", "siblings"]})
            elif "brother Leo" in user_prompt:
                stages.append("deepsearch_answer")
                content = "You have two siblings: your brother Leo and sister Maya."
            else:
                stages.append("initial_insufficient")
                content = "There is not enough information in the retrieved memory to answer how many siblings you have."
            return {
                "model": "deepseek-chat-test",
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 90, "completion_tokens": 15},
            }

        cfg = OpenAICompatibleConfig(
            endpoint="http://127.0.0.1:9999/v1/chat/completions",
            model="deepseek-chat",
            api_key_env=None,
        )
        agent = SmurfsEvidenceAgent(cfg, verify_mode="selective", transport=fake_transport, enable_deepsearch=True)
        memory = EviRecallMemory(enable_validity=True, enable_recovery=True)
        self.addCleanup(memory.close)
        memory.reset(MemoryScope("r1", "evirecall", "unit", "g-ds", store_path=str(self.root / "store-ds")))

        task = TaskInput(
            dataset="unit",
            task_id="smurfs-ds",
            group_id="g-ds",
            session_id="s1",
            query="How many siblings do I have?",
            events=(
                _obs("s1-t0", "I had dinner with my brother Leo and sister Maya last Sunday.", role="user"),
                _obs("s2-t0", "Unrelated note about groceries.", role="user"),
            ),
        )
        traces: list[tuple[str, str, dict]] = []
        ledger = CallLedger(self.root / "calls-ds.jsonl", {"run_id": "r1"})
        ctx = RuntimeContext(
            task,
            lambda role, op, payload: traces.append((role, op, payload)),
            lambda *a: None,
            {e.source_id: e for e in task.events},
            ledger,
            self.root / "store-ds",
            ExecutionLimits(max_attempts=1, max_calls=10, max_cost_usd=None),
        )
        out = agent.run(task, memory, RetrievalBudget(max_items=4, max_characters=800), ctx)
        self.assertEqual(stages, ["initial_insufficient", "expand_query", "deepsearch_answer"])
        self.assertIn("two siblings", out.prediction or "")
        self.assertIn("smurfs.deepsearch", [op for _, op, _ in traces])
        self.assertEqual(ledger.summary("smurfs-ds")["requests"], 3)


if __name__ == "__main__":
    unittest.main()
