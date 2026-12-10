"""Offline unit tests for WP1 baseline memories (RecentHistory, BM25) and DeepSeekAgent."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from evirecall.agents.llm import (
    DeclaredPricing,
    DeepSeekAgent,
    LLMRetriableError,
    OpenAICompatibleConfig,
    make_deepseek_agent,
    parse_usage,
)
from evirecall.contracts import (
    ContractError,
    MemoryScope,
    Observation,
    RetrievalBudget,
    TaskInput,
)
from evirecall.memory.baselines import (
    BM25Memory,
    RecentHistoryMemory,
    make_bm25_memory,
    make_recent_history_memory,
)
from evirecall.runner.accounting import CallLedger
from evirecall.runner.backends import resolve_backend
from evirecall.runner.core import execute_tasks
from evirecall.runner.records import read_jsonl
from evirecall.runner.runtime import ExecutionLimits, RuntimeContext


def _obs(source_id: str, text: str, role: str = "user", ts: str | None = "2026-10-01T10:00:00Z",
         kind: str = "observation", raw_time: str | None = None) -> Observation:
    return Observation(source_id=source_id, text=text, writer_role=role, timestamp=ts,
                       kind=kind, source_time_raw=raw_time)


class BaselineMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _scope(self, name: str = "g1", with_store: bool = True) -> MemoryScope:
        return MemoryScope(
            run_id="r1",
            condition="test",
            dataset="unit",
            group_id=name,
            store_path=str(self.root / name) if with_store else None,
        )

    def test_recent_history_invariants_and_budget(self) -> None:
        mem = make_recent_history_memory()
        with self.assertRaises(ContractError):
            mem.observe(_obs("s1", "hello"))
        mem.reset(self._scope("recent", with_store=False))
        mem.observe(_obs("s1", "First message about Tokyo trip"))
        mem.observe(_obs("s2", ""))  # Empty source turn preserved
        mem.observe(_obs("s3", "Second message about Kyoto hotel"))
        mem.observe(_obs("s3", "Second message about Kyoto hotel"))  # Idempotent
        with self.assertRaises(ContractError):
            mem.observe(_obs("s3", "Mutated text"))

        packet = mem.retrieve("Tokyo", RetrievalBudget(max_items=2, max_characters=100))
        self.assertEqual(packet.route, "recent-history")
        self.assertEqual([item.evidence_id for item in packet.items], ["s3", "s1"])
        self.assertLessEqual(sum(len(item.text) for item in packet.items), 100)

        # Overlong single observation is clipped within budget rather than dropped entirely.
        mem.observe(_obs("s4", "A" * 500 + "TAIL_MARKER"))
        tight = mem.retrieve("anything", RetrievalBudget(max_items=1, max_characters=60))
        self.assertEqual(len(tight.items), 1)
        self.assertEqual(len(tight.items[0].text), 60)
        self.assertIn("TAIL_MARKER", tight.items[0].text)

        summary = mem.summarize(("s1", "s3"))
        self.assertIn("Tokyo trip", summary)
        self.assertIn("Kyoto hotel", summary)
        with self.assertRaises(ContractError):
            mem.summarize(("s1", "missing"))

    def test_bm25_fts5_ranking_cjk_and_isolation(self) -> None:
        mem = make_bm25_memory()
        self.addCleanup(mem.close)
        with self.assertRaises(ContractError):
            mem.observe(_obs("s1", "hello"))
        mem.reset(self._scope("bm25-a"))
        mem.observe(_obs("s1", "I bought a vintage cerulean bicycle in Portland last May.", raw_time="2023/05/12 (Fri) 10:00", ts=None))
        mem.observe(_obs("s2", ""))  # Empty turn preserved
        mem.observe(_obs("s3", "The weather today is sunny and I walked the dog."))
        mem.observe(_obs("s4", "我们计划下周五去深圳南山吃潮汕牛肉火锅。"))
        mem.observe(_obs("s5", "What did I say about the general schedule for next week?"))
        # Idempotent and immutable check
        mem.observe(_obs("s1", "I bought a vintage cerulean bicycle in Portland last May.", raw_time="2023/05/12 (Fri) 10:00", ts=None))
        with self.assertRaises(ContractError):
            mem.observe(_obs("s1", "Tampered bicycle fact", raw_time="2023/05/12 (Fri) 10:00", ts=None))

        en_packet = mem.retrieve("What did I say about the cerulean bicycle in Portland?", RetrievalBudget(max_items=2, max_characters=500))
        self.assertEqual(en_packet.route, "bm25-fts5")
        self.assertGreaterEqual(len(en_packet.items), 1)
        self.assertEqual(en_packet.items[0].source_ids, ("s1",))
        self.assertEqual(en_packet.items[0].source_time_raw, "2023/05/12 (Fri) 10:00")

        zh_packet = mem.retrieve("深圳牛肉火锅", RetrievalBudget(max_items=2, max_characters=500))
        self.assertGreaterEqual(len(zh_packet.items), 1)
        self.assertEqual(zh_packet.items[0].source_ids, ("s4",))

        # Overlong chunk centers on matching keyword within budget.
        long_text = ("filler " * 200) + "UNIQUE_QUANTUM_WIDGET_42" + (" filler" * 200)
        mem.observe(_obs("s6", long_text))
        clipped = mem.retrieve("UNIQUE_QUANTUM_WIDGET_42", RetrievalBudget(max_items=1, max_characters=120))
        self.assertEqual(len(clipped.items), 1)
        self.assertEqual(clipped.items[0].source_ids, ("s6",))
        self.assertLessEqual(len(clipped.items[0].text), 120)
        self.assertIn("UNIQUE_QUANTUM_WIDGET_42", clipped.items[0].text)

        # Resetting into a new scope isolates completely.
        mem.reset(self._scope("bm25-b"))
        empty = mem.retrieve("cerulean bicycle", RetrievalBudget(max_items=2, max_characters=500))
        self.assertEqual(empty.items, ())

    def test_factory_specs_resolve_without_side_effects(self) -> None:
        for spec, role in (
            ("evirecall.memory.baselines:make_recent_history_memory", "memory"),
            ("evirecall.memory.baselines:make_bm25_memory", "memory"),
            ("evirecall.memory.baselines:RecentHistoryMemory", "memory"),
            ("evirecall.memory.baselines:BM25Memory", "memory"),
            ("evirecall.agents.llm:make_deepseek_agent", "agent"),
            ("evirecall.agents.llm:DeepSeekAgent", "agent"),
        ):
            factory, info = resolve_backend(spec, role)
            self.assertEqual(info["requested_spec"], spec)
            self.assertTrue(Path(info["source_path"]).is_file())


class DeepSeekAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_parse_usage_pricing_and_cache_rules(self) -> None:
        payload_no_cache = {"usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
        unpriced = parse_usage(payload_no_cache, None)
        self.assertEqual(unpriced["input_tokens"], 1000)
        self.assertEqual(unpriced["output_tokens"], 500)
        self.assertIsNone(unpriced["cost_usd"])
        self.assertEqual(unpriced["cost_basis"], "unknown")

        base_pricing = DeclaredPricing(source="test-price", input_usd_per_million=0.28, output_usd_per_million=0.42)
        priced = parse_usage(payload_no_cache, base_pricing)
        self.assertAlmostEqual(priced["cost_usd"], (1000 * 0.28 + 500 * 0.42) / 1_000_000)
        self.assertEqual(priced["cost_basis"], "declared_estimate")

        payload_cached = {
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 200,
                "prompt_cache_hit_tokens": 600,
                "prompt_cache_miss_tokens": 400,
            }
        }
        # Without cache_hit pricing, cost must remain unknown rather than silently guessing.
        unknown_cache = parse_usage(payload_cached, base_pricing)
        self.assertIsNone(unknown_cache["cost_usd"])
        self.assertEqual(unknown_cache["cost_basis"], "unknown")

        full_pricing = DeclaredPricing(
            source="deepseek-declared",
            input_usd_per_million=0.28,
            output_usd_per_million=0.42,
            cache_hit_usd_per_million=0.028,
        )
        priced_cache = parse_usage(payload_cached, full_pricing)
        expected = (400 * 0.28 + 600 * 0.028 + 200 * 0.42) / 1_000_000
        self.assertAlmostEqual(priced_cache["cost_usd"], expected)
        self.assertEqual(priced_cache["cost_basis"], "declared_estimate")

    def test_agent_runtime_context_accounting_and_retries(self) -> None:
        attempts = {"count": 0}
        captured_prompts = []

        def fake_transport(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise LLMRetriableError("http_429")
            parsed = json.loads(body.decode("utf-8"))
            captured_prompts.append(parsed)
            return {
                "id": "chatcmpl-test",
                "model": "deepseek-chat-snapshot",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Portland"}}],
                "usage": {
                    "prompt_tokens": 250,
                    "completion_tokens": 12,
                    "prompt_cache_hit_tokens": 100,
                    "prompt_cache_miss_tokens": 150,
                },
            }

        pricing = DeclaredPricing(
            source="unit-test",
            input_usd_per_million=0.28,
            output_usd_per_million=0.42,
            cache_hit_usd_per_million=0.028,
        )
        cfg = OpenAICompatibleConfig(
            endpoint="http://127.0.0.1:9999/v1/chat/completions",
            model="deepseek-chat",
            api_key_env=None,
            pricing=pricing,
        )
        agent = DeepSeekAgent(cfg, transport=fake_transport)
        memory = BM25Memory()
        self.addCleanup(memory.close)
        memory.reset(MemoryScope("r1", "cond", "unit", "g1", store_path=str(self.root / "store")))

        task = TaskInput(
            dataset="unit",
            task_id="t1",
            group_id="g1",
            session_id="s1",
            query="Where did I buy the bicycle?",
            query_time="2023/06/01 (Thu) 09:00",
            events=(
                _obs("e1", "I bought a bicycle in Portland.", ts=None, raw_time="2023/05/12 (Fri) 10:00"),
                _obs("e2", "Unrelated note about groceries.", ts=None, raw_time="2023/05/15 (Mon) 12:00"),
            ),
        )
        traces = []
        ledger = CallLedger(self.root / "calls.jsonl", {"run_id": "r1"})
        # With max_cost_usd=None, transient 429 retries up to max_attempts and records both physical calls.
        context = RuntimeContext(
            task,
            lambda role, op, payload: traces.append((role, op, payload)),
            lambda obs: None,
            {e.source_id: e for e in task.events},
            ledger,
            self.root / "store",
            ExecutionLimits(max_attempts=2, retry_backoff_s=0.0, max_calls=5, max_cost_usd=None),
        )
        output = agent.run(task, memory, RetrievalBudget(max_items=2, max_characters=500), context)
        self.assertEqual(output.status, "completed")
        self.assertEqual(output.prediction, "Portland")
        self.assertEqual(attempts["count"], 2)
        self.assertIn("Portland", captured_prompts[0]["messages"][1]["content"])

        summary = ledger.summary("t1")
        self.assertEqual(summary["requests"], 2)
        self.assertEqual(summary["failed_calls"], 1)
        self.assertEqual(summary["completed_calls"], 1)
        self.assertEqual(summary["by_phase"]["execution"]["requests"], 2)
        rows = read_jsonl(self.root / "calls.jsonl").records
        completed_row = [r for r in rows if r.get("event") == "call.finished" and r.get("status") == "completed"][0]
        self.assertEqual(completed_row["actual_model"], "deepseek-chat-snapshot")
        self.assertIn("prompt_template_sha256", completed_row["request_metadata"])

        # With a finite max_cost_usd, a prior unknown-cost 429 must halt retries before attempt 2.
        from evirecall.runner.runtime import ExecutionStopped
        cap_attempts = {"count": 0}
        def always_429(endpoint: str, body: bytes, api_key: str | None, timeout_s: float) -> dict:
            cap_attempts["count"] += 1
            raise LLMRetriableError("http_429")
        capped_agent = DeepSeekAgent(cfg, transport=always_429)
        capped_ledger = CallLedger(self.root / "calls-capped.jsonl", {"run_id": "r2"})
        capped_ctx = RuntimeContext(
            task,
            lambda *a: None,
            lambda *a: None,
            {e.source_id: e for e in task.events},
            capped_ledger,
            self.root / "store",
            ExecutionLimits(max_attempts=2, retry_backoff_s=0.0, max_calls=5, max_cost_usd=1.0),
        )
        with self.assertRaises(ExecutionStopped):
            capped_agent.run(task, memory, RetrievalBudget(max_items=2, max_characters=500), capped_ctx)
        self.assertEqual(cap_attempts["count"], 1)

    def test_loopback_http_end_to_end_via_execute_tasks(self) -> None:
        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                body = json.dumps({
                    "model": "deepseek-chat-loopback",
                    "choices": [{"message": {"role": "assistant", "content": "Kyoto"}}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 5},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        old_env = {k: os.environ.get(k) for k in ("EVIRECALL_LLM_ENDPOINT", "EVIRECALL_LLM_MODEL", "EVIRECALL_LLM_API_KEY_ENV")}
        os.environ["EVIRECALL_LLM_ENDPOINT"] = f"http://127.0.0.1:{port}/v1/chat/completions"
        os.environ["EVIRECALL_LLM_MODEL"] = "deepseek-chat"
        os.environ["EVIRECALL_LLM_API_KEY_ENV"] = "DEEPSEEK_API_KEY"
        try:
            task = TaskInput(
                dataset="unit",
                task_id="loop-1",
                group_id="g-loop",
                session_id="s-loop",
                query="Which city is the hotel in?",
                events=(_obs("m1", "We booked a hotel in Kyoto for autumn."),),
            )
            run_dir = self.root / "loopback-run"
            summary = execute_tasks(
                [task],
                run_dir,
                condition="bm25-loopback",
                budget=RetrievalBudget(max_items=2, max_characters=500),
                limits=ExecutionLimits(episode_timeout_s=30, run_timeout_s=60, max_calls=5, max_attempts=1),
                agent_factory=make_deepseek_agent,
                memory_factory=make_bm25_memory,
                history_mode="independent",
            )
            self.assertEqual(summary["counts"]["completed"], 1)
            self.assertEqual(summary["calls"]["requests"], 1)
            self.assertEqual(summary["calls"]["input_tokens"], 120)
            results = read_jsonl(run_dir / "results.jsonl").records
            self.assertEqual(results[0]["prediction"], "Kyoto")
        finally:
            for key, value in old_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
