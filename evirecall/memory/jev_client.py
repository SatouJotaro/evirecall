"""Zero-dependency TypeSafe System One (Jev) HTTP client routed through RuntimeContext.call."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import json
import math
import os
import re
from typing import Any, Callable
from urllib import error, request
from urllib.parse import urlsplit

from evirecall.contracts import ContractError, require_text

DEFAULT_JEV_BASE_URL = "https://api.typesafe.ai"
DEFAULT_JEV_MODEL = "jev-latest"
DEFAULT_JEV_INPUT_USD_PER_M = 0.042
MAX_JEV_RESPONSE_BYTES = 2 * 1024 * 1024


class JevRetriableError(RuntimeError):
    """Safe transient Jev error class containing no response body or credentials."""


class JevHTTPError(RuntimeError):
    """Safe non-retriable Jev HTTP or schema error class containing no credentials."""


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def normalize_jev_endpoint(*, api_url: str | None = None, base_url: str | None = None) -> str:
    """Normalize either a full JEV_API_URL or a host-only JEV_BASE_URL to a single endpoint."""
    if api_url and api_url.strip():
        return api_url.strip()
    base = (base_url or DEFAULT_JEV_BASE_URL).strip().rstrip("/")
    if base.endswith("/v1/systemone") or base.endswith("/api/v1/decide"):
        return base
    if base.endswith("/v1"):
        return f"{base}/systemone"
    return f"{base}/v1/systemone"


@dataclass(frozen=True)
class JevConfig:
    endpoint: str = f"{DEFAULT_JEV_BASE_URL}/v1/systemone"
    model: str = DEFAULT_JEV_MODEL
    api_key_envs: tuple[str, ...] = ("JEV_API_KEY", "TYPESAFE_API_KEY")
    provider: str = "typesafe"
    expected_model: str | None = None
    request_timeout_s: float = 30.0
    input_usd_per_million: float | None = DEFAULT_JEV_INPUT_USD_PER_M
    pricing_source: str = "typesafe-published-2026"

    def __post_init__(self) -> None:
        parsed = urlsplit(require_text(self.endpoint, "jev.endpoint"))
        try:
            parsed.port
        except ValueError as exc:
            raise ContractError("Invalid Jev endpoint port") from exc
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or not parsed.path
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ContractError("Expected an explicit HTTP(S) Jev endpoint without credentials/query/fragment")
        local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if parsed.scheme == "http" and not local:
            raise ContractError("HTTP is permitted only for literal loopback Jev test endpoints")
        if parsed.scheme == "https" and not self.api_key_envs:
            raise ContractError("HTTPS Jev endpoint requires at least one api_key_env name")
        for env_name in self.api_key_envs:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
                raise ContractError(f"Invalid api_key_env name: {env_name}")
        require_text(self.model, "jev.model")
        require_text(self.provider, "jev.provider")
        if (
            isinstance(self.request_timeout_s, bool)
            or not isinstance(self.request_timeout_s, (int, float))
            or not math.isfinite(self.request_timeout_s)
            or self.request_timeout_s <= 0
        ):
            raise ContractError("jev.request_timeout_s must be finite and positive")
        if self.input_usd_per_million is not None:
            val = self.input_usd_per_million
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0:
                raise ContractError("jev.input_usd_per_million must be finite and nonnegative")


def resolve_jev_config_from_env() -> JevConfig:
    """Resolve Jev endpoint and model settings lazily from env without reading secret values."""
    api_url = os.environ.get("JEV_API_URL", "").strip()
    base_url = (
        os.environ.get("JEV_BASE_URL", "").strip()
        or os.environ.get("TYPESAFE_BASE_URL", "").strip()
        or DEFAULT_JEV_BASE_URL
    )
    endpoint = normalize_jev_endpoint(api_url=api_url or None, base_url=base_url)
    model = (
        os.environ.get("JEV_MODEL", "").strip()
        or os.environ.get("TYPESAFE_DEFAULT_MODEL", "").strip()
        or DEFAULT_JEV_MODEL
    )
    expected = os.environ.get("JEV_EXPECTED_MODEL", "").strip() or None
    timeout_raw = os.environ.get("JEV_TIMEOUT_S", "").strip()
    timeout_s = float(timeout_raw) if timeout_raw else 30.0
    price_raw = os.environ.get("JEV_INPUT_USD_PER_M", "").strip()
    input_price = float(price_raw) if price_raw else DEFAULT_JEV_INPUT_USD_PER_M
    return JevConfig(
        endpoint=endpoint,
        model=model,
        expected_model=expected,
        request_timeout_s=timeout_s,
        input_usd_per_million=input_price,
    )


def parse_jev_usage(payload: dict[str, Any], config: JevConfig) -> dict[str, Any] | None:
    """Parse Jev token usage (output is 0 / free for System One decision models)."""
    raw = payload.get("usage")
    if not isinstance(raw, dict):
        return None
    inp = raw.get("input_tokens")
    if inp is None:
        inp = raw.get("prompt_tokens")
    out = raw.get("output_tokens", raw.get("completion_tokens", 0))
    if type(inp) is not int or inp < 0 or type(out) is not int or out < 0:
        return None
    cost: float | None = None
    if config.input_usd_per_million is not None:
        cost = (inp * config.input_usd_per_million) / 1_000_000
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "cost_usd": cost,
        "cached_input_tokens": 0,
        "uncached_cost_usd": cost,
        "cost_basis": "declared_estimate" if cost is not None else "unknown",
        "provider_billed_cost_usd": None,
        "pricing_source": config.pricing_source if cost is not None else None,
    }


def _http_post_jev(
    endpoint: str,
    encoded_body: bytes,
    *,
    api_key: str | None,
    timeout_s: float,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = request.Request(endpoint, data=encoded_body, headers=headers, method="POST")
    local = urlsplit(endpoint).hostname in ("localhost", "127.0.0.1", "::1")
    opener = request.build_opener(
        request.ProxyHandler({}) if local else request.ProxyHandler(),
        _NoRedirect(),
    )
    try:
        with opener.open(req, timeout=max(0.1, timeout_s)) as stream:
            body = stream.read(MAX_JEV_RESPONSE_BYTES + 1)
        if len(body) > MAX_JEV_RESPONSE_BYTES:
            raise JevHTTPError("response_size_limit")
    except error.HTTPError as exc:
        status = exc.code
        exc.close()
        if status == 429 or status >= 500:
            raise JevRetriableError(f"http_{status}") from None
        raise JevHTTPError(f"http_{status}") from None
    except (OSError, HTTPException):  # includes URLError, timeouts and dropped connections
        raise JevRetriableError("network_or_timeout") from None
    try:
        parsed = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise JevHTTPError("invalid_response_json") from None
    if not isinstance(parsed, dict):
        raise JevHTTPError("invalid_response_object")
    return parsed


JevTransport = Callable[[str, bytes, str | None, float], dict[str, Any]]


@dataclass(frozen=True)
class JevDecisionResult:
    actual_model: str
    answers: dict[str, dict[str, Any]]
    nouls: dict[str, float]
    usage: dict[str, Any] | None
    model_drift: bool = False


class JevClient:
    """TypeSafe System One client using ASCII-escaped JSON and RuntimeContext.call accounting."""

    def __init__(
        self,
        config: JevConfig | None = None,
        *,
        transport: JevTransport | None = None,
    ) -> None:
        self._config = config
        self._transport = transport

    def _active_config(self) -> JevConfig:
        return self._config if self._config is not None else resolve_jev_config_from_env()

    def _resolve_secret(self, config: JevConfig) -> str:
        for env_name in config.api_key_envs:
            value = os.environ.get(env_name, "").strip()
            if value:
                return value
        return ""

    def decide(
        self,
        *,
        state: Any,
        questions: dict[str, dict[str, Any]],
        emit: Any,
        role: str = "memory",
        operation: str = "jev.systemone",
        phase: str = "execution",
    ) -> JevDecisionResult:
        if not callable(getattr(emit, "call", None)):
            raise ContractError("JevClient.decide requires RuntimeContext with .call() accounting")
        if not isinstance(questions, dict) or not questions:
            raise ContractError("questions must be a non-empty dict")
        config = self._active_config()

        payload = {
            "model": config.model,
            "state": state,
            "questions": questions,
        }
        # Always escape non-ASCII characters (\uXXXX) to prevent HTTP 400 on AIGW/TypeSafe gateways.
        encoded = json.dumps(payload, ensure_ascii=True, allow_nan=False).encode("utf-8")
        request_sha256 = hashlib.sha256(encoded).hexdigest()

        local = urlsplit(config.endpoint).hostname in ("localhost", "127.0.0.1", "::1")
        secret = self._resolve_secret(config)
        if not local and self._transport is None and not secret:
            raise ContractError(
                f"Configured Jev credential env vars are absent or empty: {', '.join(config.api_key_envs)}"
            )

        def invoke() -> dict[str, Any]:
            remaining = getattr(emit, "remaining_seconds", config.request_timeout_s)
            timeout_s = min(config.request_timeout_s, remaining)
            if self._transport is not None:
                return self._transport(config.endpoint, encoded, secret or None, timeout_s)
            return _http_post_jev(config.endpoint, encoded, api_key=secret or None, timeout_s=timeout_s)

        def actual_model(response: dict[str, Any]) -> str:
            model_name = require_text(response.get("model"), "actual_model")
            if secret and secret in model_name:
                raise ContractError("Credential echo in Jev model metadata")
            return model_name

        response = emit.call(
            invoke,
            role=role,
            operation=operation,
            phase=phase,
            provider=config.provider,
            model=config.model,
            usage_fn=lambda resp: parse_jev_usage(resp, config),
            actual_model_fn=actual_model,
            retry_on=(JevRetriableError,),
            metadata={
                "request_sha256": request_sha256,
                "price_ref": config.pricing_source if config.input_usd_per_million is not None else "unpriced",
            },
        )
        raw_answers = response.get("answers")
        if not isinstance(raw_answers, dict):
            raise JevHTTPError("invalid_jev_answers")
        nouls: dict[str, float] = {}
        for qid, ans in raw_answers.items():
            if isinstance(ans, dict) and ans.get("type") == "noul":
                prob = ans.get("noul")
                if isinstance(prob, (int, float)) and not isinstance(prob, bool) and math.isfinite(prob):
                    nouls[qid] = float(prob)
        resolved_model = str(response.get("model") or config.model)
        drift = bool(config.expected_model and resolved_model != config.expected_model)
        return JevDecisionResult(
            actual_model=resolved_model,
            answers=raw_answers,
            nouls=nouls,
            usage=parse_jev_usage(response, config),
            model_drift=drift,
        )

    def noul(
        self,
        *,
        state: Any,
        questions: dict[str, str],
        emit: Any,
        role: str = "memory",
        operation: str = "jev.noul",
        phase: str = "execution",
    ) -> JevDecisionResult:
        """Convenience wrapper for boolean/probability (`noul`) questions."""
        spec = {
            qid: {"type": "noul", "instructions": instruction}
            for qid, instruction in questions.items()
        }
        return self.decide(state=state, questions=spec, emit=emit, role=role, operation=operation, phase=phase)
