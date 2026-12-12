"""Shared answer/judge provider settings for the experiment suites.

Every suite reads the same git-ignored env files and derives the judge endpoint, model, prices and
cost caps from them, so changing the API provider never requires editing a suite script.

Non-secret settings (defaults reproduce the DeepSeek setup used for the archived results):
    EVIRECALL_LLM_ENDPOINT / _MODEL / _API_KEY_ENV / _THINKING    answer roles
    EVIRECALL_JUDGE_ENDPOINT / _MODEL / _API_KEY_ENV / _THINKING  judge (falls back to the answer API)
    EVIRECALL_JUDGE_EXPECTED_MODEL  retry judge responses served by any other reported model
    EVIRECALL_{INPUT,OUTPUT,CACHE_HIT}_USD_PER_M, EVIRECALL_PRICING_SOURCE
    EVIRECALL_PRICE_CURRENCY (default USD)  unit of those prices. Ledger fields keep their *_usd names
                                            but then hold this currency.
    EVIRECALL_USD_RATE (default 7.1 for CNY) converts the USD cost caps and the USD Jev price.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_PATHS = (REPO_ROOT / ".env", REPO_ROOT.parents[1] / ".env")
DEFAULT_PRICING = {
    "EVIRECALL_INPUT_USD_PER_M": "0.28",
    "EVIRECALL_OUTPUT_USD_PER_M": "0.42",
    "EVIRECALL_CACHE_HIT_USD_PER_M": "0.028",
    "EVIRECALL_PRICING_SOURCE": "deepseek-api-docs-declared-2026",
}
SNAPSHOT_KEYS = (
    "EVIRECALL_LLM_ENDPOINT", "EVIRECALL_LLM_MODEL", "EVIRECALL_LLM_PROVIDER", "EVIRECALL_LLM_THINKING",
    "EVIRECALL_LLM_MAX_TOKENS", "EVIRECALL_LLM_TEMPERATURE", "EVIRECALL_LLM_TIMEOUT_S",
    "EVIRECALL_JUDGE_ENDPOINT", "EVIRECALL_JUDGE_MODEL", "EVIRECALL_JUDGE_THINKING",
    "EVIRECALL_JUDGE_EXPECTED_MODEL",
    "EVIRECALL_PRICE_CURRENCY", "EVIRECALL_USD_RATE", *DEFAULT_PRICING,
    "JEV_BASE_URL", "JEV_MODEL", "JEV_EXPECTED_MODEL", "JEV_INPUT_USD_PER_M",
)


def load_env(base: dict[str, str]) -> dict[str, str]:
    """Merge the git-ignored env files into `base`; values already in `base` win."""
    from evirecall.memory.jev_client import DEFAULT_JEV_INPUT_USD_PER_M

    env = dict(base)
    for path in ENV_PATHS:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            key, value = s.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if value:
                env.setdefault(key.strip(), value)
    env["PYTHONUTF8"] = "1"
    # Prices are all-or-nothing: never complete a partly declared price list with DeepSeek's.
    if not any(env.get(k) for k in DEFAULT_PRICING):
        env.update(DEFAULT_PRICING)
    if currency(env) != "USD":
        # One run ledger sums answer and Jev calls, so both must be in the same currency.
        env.setdefault("JEV_INPUT_USD_PER_M", str(round(DEFAULT_JEV_INPUT_USD_PER_M * usd_rate(env), 6)))
    return env


def currency(env: dict[str, str]) -> str:
    return env.get("EVIRECALL_PRICE_CURRENCY", "USD").upper()


def usd_rate(env: dict[str, str]) -> float:
    """Units of the pricing currency per USD."""
    if env.get("EVIRECALL_USD_RATE"):
        return float(env["EVIRECALL_USD_RATE"])
    if currency(env) == "USD":
        return 1.0
    if currency(env) == "CNY":
        return 7.1
    raise ValueError("EVIRECALL_USD_RATE is required for this pricing currency")


def cost_cap(env: dict[str, str], usd: float) -> float:
    """A USD cost cap expressed in the pricing currency."""
    return round(usd * usd_rate(env), 2)


def retry_limits(env: dict[str, str]) -> dict[str, Any]:
    """Limits for a flaky gateway: retry dropped calls and reserve a worst-case charge for each."""
    return {"max_attempts": 7, "retry_backoff_s": 1.5, "unknown_call_cost_usd": cost_cap(env, 0.02)}


def llm_key_env(env: dict[str, str]) -> str:
    return env.get("EVIRECALL_LLM_API_KEY_ENV") or "DEEPSEEK_API_KEY"


def judge_provider(env: dict[str, str]) -> dict[str, Any]:
    """Endpoint, credential name, model and pricing fields of a judge config."""
    out: dict[str, Any] = {
        "endpoint": env.get("EVIRECALL_JUDGE_ENDPOINT") or env.get("EVIRECALL_LLM_ENDPOINT")
        or "https://api.deepseek.com/v1/chat/completions",
        "api_key_env": env.get("EVIRECALL_JUDGE_API_KEY_ENV") or llm_key_env(env),
        "model": env.get("EVIRECALL_JUDGE_MODEL") or env.get("EVIRECALL_LLM_MODEL") or "deepseek-chat",
        "pricing": {
            "source": env["EVIRECALL_PRICING_SOURCE"],
            "input_usd_per_million": float(env["EVIRECALL_INPUT_USD_PER_M"]),
            "output_usd_per_million": float(env["EVIRECALL_OUTPUT_USD_PER_M"]),
            "cache_hit_usd_per_million": float(env["EVIRECALL_CACHE_HIT_USD_PER_M"]),
        },
    }
    thinking = env.get("EVIRECALL_JUDGE_THINKING") or env.get("EVIRECALL_LLM_THINKING")
    if thinking:
        out["thinking"] = thinking
    if env.get("EVIRECALL_JUDGE_EXPECTED_MODEL"):
        out["expected_actual_model"] = env["EVIRECALL_JUDGE_EXPECTED_MODEL"]
    return out


def write_snapshot(env: dict[str, str], runs_dir: Path) -> None:
    """Record the non-secret provider settings next to the runs; refuse to mix providers in one suite."""
    snapshot = {k: env[k] for k in SNAPSHOT_KEYS if env.get(k)}
    path = runs_dir / "provider.json"
    if path.is_file():
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous != snapshot:
            raise SystemExit(f"{path} records different provider settings; use a new suite name")
        return
    if runs_dir.is_dir() and any(runs_dir.iterdir()):
        raise SystemExit(f"{runs_dir} already holds runs without provider.json; use a new suite name")
    runs_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
