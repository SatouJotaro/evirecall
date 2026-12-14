"""Offline checks for provider-aware suite settings and the explicit thinking switch."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evirecall.agents.llm import resolve_deepseek_config_from_env
from evirecall.contracts import ContractError
from scripts import provider_env

CNY = {
    "EVIRECALL_LLM_ENDPOINT": "https://gateway.example/v1/chat/completions",
    "EVIRECALL_LLM_MODEL": "m", "EVIRECALL_LLM_API_KEY_ENV": "GATEWAY_KEY", "EVIRECALL_LLM_THINKING": "disabled",
    "EVIRECALL_PRICE_CURRENCY": "CNY", "EVIRECALL_INPUT_USD_PER_M": "2", "EVIRECALL_OUTPUT_USD_PER_M": "8",
    "EVIRECALL_CACHE_HIT_USD_PER_M": "0.04", "EVIRECALL_PRICING_SOURCE": "test",
}


class ProviderEnvTests(unittest.TestCase):
    def load(self, base):
        with patch.object(provider_env, "ENV_PATHS", ()):
            return provider_env.load_env(base)

    def test_defaults_keep_archived_deepseek_setup(self):
        env = self.load({})
        judge = provider_env.judge_provider(env)
        self.assertEqual((judge["model"], judge["api_key_env"]), ("deepseek-chat", "DEEPSEEK_API_KEY"))
        self.assertNotIn("thinking", judge)
        self.assertEqual(provider_env.cost_cap(env, 3.0), 3.0)
        self.assertNotIn("JEV_INPUT_USD_PER_M", env)

    def test_cny_provider_reaches_judge_caps_and_jev_price(self):
        env = self.load(CNY)
        judge = provider_env.judge_provider(env)
        self.assertEqual((judge["model"], judge["api_key_env"], judge["thinking"]), ("m", "GATEWAY_KEY", "disabled"))
        self.assertEqual(judge["pricing"]["output_usd_per_million"], 8.0)
        self.assertEqual(provider_env.cost_cap(env, 3.0), 21.3)
        self.assertAlmostEqual(float(env["JEV_INPUT_USD_PER_M"]), 0.042 * 7.1)

    def test_snapshot_has_no_secret_and_refuses_mixed_providers(self):
        env = self.load({**CNY, "GATEWAY_KEY": "secret-value"})
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "suite"
            provider_env.write_snapshot(env, runs)
            provider_env.write_snapshot(env, runs)
            self.assertNotIn("secret-value", (runs / "provider.json").read_text(encoding="utf-8"))
            with self.assertRaises(SystemExit):
                provider_env.write_snapshot({**env, "EVIRECALL_LLM_MODEL": "other"}, runs)

    def test_thinking_switch_is_explicit_and_validated(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_deepseek_config_from_env().request_options(), {})
        with patch.dict(os.environ, {"EVIRECALL_LLM_THINKING": "disabled"}, clear=True):
            self.assertEqual(resolve_deepseek_config_from_env().request_options(), {"thinking": {"type": "disabled"}})
        with patch.dict(os.environ, {"EVIRECALL_LLM_THINKING": "off"}, clear=True):
            with self.assertRaises(ContractError):
                resolve_deepseek_config_from_env()

    def test_dropped_connection_is_retried_under_a_cost_cap(self):
        from http.client import RemoteDisconnected
        from evirecall.agents.llm import LLMRetriableError, _http_post_json
        from evirecall.contracts import TaskInput
        from evirecall.runner.accounting import CallLedger
        from evirecall.runner.runtime import ExecutionLimits, ExecutionStopped, RuntimeContext

        with patch("urllib.request.OpenerDirector.open", side_effect=RemoteDisconnected("closed")):
            with self.assertRaises(LLMRetriableError):
                _http_post_json("https://gateway.example/v1", b"{}", api_key=None, timeout_s=1)

        def attempt(cap):
            outcomes = iter([LLMRetriableError("drop"), {"ok": True}])

            def request():
                value = next(outcomes)
                if isinstance(value, Exception):
                    raise value
                return value

            with tempfile.TemporaryDirectory() as td:
                ledger = CallLedger(Path(td) / "calls.jsonl", {"run_id": "r"})
                limits = ExecutionLimits(max_attempts=2, retry_backoff_s=0.0, max_cost_usd=cap, unknown_call_cost_usd=0.1)
                ctx = RuntimeContext(TaskInput("d", "t", "g", "s", "q", ()), lambda *a: None, lambda *a: None, {},
                                     ledger, td, limits)
                return ctx.call(request, role="answer", operation="o", phase="execution", provider="p", model="m",
                                usage_fn=lambda _: {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.01},
                                retry_on=(LLMRetriableError,))

        self.assertEqual(attempt(1.0), {"ok": True})
        with self.assertRaises(ExecutionStopped):  # the reserve still counts against the cap
            attempt(0.05)


if __name__ == "__main__":
    unittest.main()
