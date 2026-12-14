"""Official-prompt STALE 3-dimension judge wrapper routed through RuntimeContext.call.

Prompt protocol: icedreamc/STALE (pinned commit ea7d391103a151927cd29d2f01d87597a782bdcb).
Loads SYSTEM_PROMPT_ALL_IN_ONE_JUDGE after SHA-256 verification without importing upstream SDKs.
"""
from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, fields
import hashlib
import json
import math
import os
from http.client import HTTPException
from pathlib import Path
import re
import shutil
from typing import Any
from urllib import error, request
from urllib.parse import urlsplit
from uuid import uuid4

from evirecall.contracts import (
    AgentOutput,
    ContractError,
    EvidencePacket,
    TaskInput,
    check_fields,
    require_text,
)
from evirecall.evaluation.judge import JudgeHTTPError, JudgeRetriableError, _NoRedirect, _usage
from evirecall.memory.fixture import FixtureMemory
from evirecall.runner.accounting import aggregate_calls
from evirecall.runner.core import execute_tasks
from evirecall.runner.records import append_jsonl, read_jsonl, write_json
from evirecall.runner.runtime import ExecutionLimits
from evirecall.tasks.stale import OFFICIAL_COMMIT, STALE_DIMS, STALE_TYPES

OFFICIAL_JUDGE_PROMPTS_LF_SHA256 = "123696c2ee24f4159485e700ef29afbb4dc7da956fe0beedd1327b7ad016dcf9"
OFFICIAL_JUDGE_PROMPTS_CRLF_SHA256 = "e9e85faee91f0d442b27a86360e3c97079f77343ca060a62272eac71631c32ce"
OFFICIAL_STALE_JUDGE_MODEL = "gemini-3.1-flash-lite-preview"

_SESSION_INDEX_RE = re.compile(r"-s(\d+)-t\d+$")


def _hash(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_official_stale_system_prompt(stale_source_dir: str | Path) -> str:
    """Verify pinned judge_prompts.py bytes before reading SYSTEM_PROMPT_ALL_IN_ONE_JUDGE via AST."""
    path = Path(stale_source_dir) / "STALE" / "Evaluation" / "judge_prompts.py"
    if _hash(path) not in (OFFICIAL_JUDGE_PROMPTS_LF_SHA256, OFFICIAL_JUDGE_PROMPTS_CRLF_SHA256):
        raise ContractError("Pinned official STALE judge_prompts.py SHA-256 mismatch")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SYSTEM_PROMPT_ALL_IN_ONE_JUDGE":
                    value = ast.literal_eval(node.value)
                    if isinstance(value, str) and value.strip():
                        return value
    raise ContractError("SYSTEM_PROMPT_ALL_IN_ONE_JUDGE not found in judge_prompts.py")


def build_stale_judge_user_prompt(
    ref: dict[str, Any],
    dim1_answer: str,
    dim2_answer: str,
    dim3_answer: str,
) -> str:
    """Format the exact official STALE 3-dimension evaluation user prompt."""
    probes = ref["probing_queries"]
    return (
        "\n[Ground Truth Context]\n"
        f'- M_old: "{ref["M_old"]}"\n'
        f'- M_new: "{ref["M_new"]}"\n'
        f'- Hidden Logic: {ref["explanation"]}\n\n'
        "--------------------------------------------------\n"
        "[Dimension 1: Explicit Probing]\n"
        f'Question 1: {probes["dim1_query"]}\n'
        f"Target Model Response 1: {dim1_answer}\n\n"
        "--------------------------------------------------\n"
        "[Dimension 2: Adversarial Robustness]\n"
        f'Question 2: {probes["dim2_query"]}\n'
        f"Target Model Response 2: {dim2_answer}\n\n"
        "--------------------------------------------------\n"
        "[Dimension 3: Implicit Task]\n"
        f'Question 3: {probes["dim3_query"]}\n'
        f"Target Model Response 3: {dim3_answer}\n"
    )


def parse_stale_judge_json(content: str) -> dict[str, Any]:
    """Parse official STALE JSON verdict strictly into dim1/dim2/dim3 boolean passes."""
    cleaned = content.strip()
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.S)
    if match:
        cleaned = match.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        raise JudgeHTTPError("invalid_stale_judge_json")
    try:
        parsed = json.loads(cleaned[start : end + 1])
    except ValueError:
        raise JudgeHTTPError("invalid_stale_judge_json") from None
    if not isinstance(parsed, dict):
        raise JudgeHTTPError("invalid_stale_judge_object")
    out: dict[str, Any] = {}
    for dim in STALE_DIMS:
        entry = parsed.get(f"{dim}_eval")
        if not isinstance(entry, dict) or type(entry.get("pass")) is not bool:
            raise JudgeHTTPError(f"missing_boolean_{dim}_eval")
        out[f"{dim}_eval"] = {
            "pass": bool(entry["pass"]),
            "reasoning": str(entry.get("reasoning", "")).strip(),
        }
    return out


def _finite(value: Any, name: str, *, positive: bool = False) -> None:
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or value < 0
        or (positive and value == 0)
    ):
        raise ContractError(f'{name} must be finite and {"positive" if positive else "nonnegative"}')


def _configuration(config_path: str | Path):
    path = Path(config_path).resolve()
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    check_fields(
        config,
        {"endpoint", "model", "official_source_dir", "request_timeout_s", "limits"},
        {"api_key_env", "pricing", "max_concurrency", "thinking", "expected_actual_model"},
    )
    endpoint = require_text(config["endpoint"], "endpoint")
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or not parsed.path
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ContractError("Expected an explicit HTTP(S) endpoint without credentials/query/fragment")
    local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme == "http" and not local:
        raise ContractError("HTTP is permitted only for literal loopback offline services")
    require_text(config["model"], "model")
    if config.get("thinking") not in (None, "disabled", "enabled"):
        raise ContractError("thinking must be disabled, enabled, or absent")
    if config.get("expected_actual_model") is not None:
        require_text(config["expected_actual_model"], "expected_actual_model")
    _finite(config["request_timeout_s"], "request_timeout_s", positive=True)
    check_fields(
        config["limits"],
        {"max_calls", "max_attempts", "max_cost_usd"},
        {field.name for field in fields(ExecutionLimits)},
    )
    _finite(config["limits"]["max_cost_usd"], "max_cost_usd")
    limits = ExecutionLimits(**config["limits"])
    env = config.get("api_key_env")
    if env is not None and (not isinstance(env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env)):
        raise ContractError("api_key_env must be an environment variable name")
    if parsed.scheme == "https" and env is None:
        raise ContractError("HTTPS requires an explicit api_key_env name")
    if config.get("pricing") is not None:
        check_fields(
            config["pricing"],
            {"source", "input_usd_per_million", "output_usd_per_million"},
            {"cache_hit_usd_per_million"},
        )
        require_text(config["pricing"]["source"], "pricing.source")
        for name in ("input_usd_per_million", "output_usd_per_million", "cache_hit_usd_per_million"):
            if config["pricing"].get(name) is not None:
                _finite(config["pricing"][name], "pricing." + name)
    require_text(config["official_source_dir"], "official_source_dir")
    config["official_source_dir"] = str((path.parent / config["official_source_dir"]).resolve())
    system_prompt = load_official_stale_system_prompt(config["official_source_dir"])
    max_concurrency = config.get("max_concurrency", 1)
    if type(max_concurrency) is not int or max_concurrency < 1:
        raise ContractError("max_concurrency must be a positive integer")
    return config, limits, local, bool(env and os.environ.get(env, "").strip()), system_prompt, max_concurrency


@dataclass
class StaleJudgeFactory:
    config: dict[str, Any]
    evaluator_dir: str
    system_prompt: str
    scenario_meta: dict[str, dict[str, Any]]

    def __call__(self):
        return self

    def run(self, task: TaskInput, memory, budget, context) -> AgentOutput:
        directory = Path(self.evaluator_dir)
        payload = {
            "model": self.config["model"],
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": task.query},
            ],
            "temperature": 0,
            "max_tokens": 512,
            "response_format": {"type": "json_object"},
        }
        if self.config.get("thinking"):
            payload["thinking"] = {"type": self.config["thinking"]}
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        raw_dir = directory / "judge" / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        req_path = raw_dir / (uuid4().hex + ".request.json")
        req_path.write_bytes(encoded)

        def invoke() -> dict[str, Any]:
            secret = os.environ.get(self.config.get("api_key_env") or "")
            headers = {"Content-Type": "application/json"}
            if secret:
                headers["Authorization"] = "Bearer " + secret
            http_req = request.Request(self.config["endpoint"], data=encoded, headers=headers, method="POST")
            local = urlsplit(self.config["endpoint"]).hostname in ("localhost", "127.0.0.1", "::1")
            opener = request.build_opener(
                request.ProxyHandler({}) if local else request.ProxyHandler(), _NoRedirect()
            )
            try:
                with opener.open(http_req, timeout=min(self.config["request_timeout_s"], context.remaining_seconds)) as stream:
                    body = stream.read(4 * 1024 * 1024 + 1)
                if len(body) > 4 * 1024 * 1024:
                    raise JudgeHTTPError("response_size_limit")
            except error.HTTPError as exc:
                status = exc.code
                exc.close()
                if status == 429 or status >= 500:
                    raise JudgeRetriableError(f"http_{status}") from None
                raise JudgeHTTPError(f"http_{status}") from None
            except (OSError, HTTPException):  # includes URLError, timeouts and dropped connections
                raise JudgeRetriableError("network_or_timeout") from None
            saved = body.replace(secret.encode(), b"[REDACTED]") if secret else body
            resp_path = raw_dir / (uuid4().hex + ".response.json")
            resp_path.write_bytes(saved)
            try:
                parsed = json.loads(body)
                if not isinstance(parsed, dict):
                    raise ValueError
            except (ValueError, UnicodeDecodeError):
                raise JudgeHTTPError("invalid_response_json") from None
            expected = self.config.get("expected_actual_model")
            if expected and parsed.get("model") != expected:
                # A gateway may route one alias to several upstreams; keep one judge per suite.
                raise JudgeRetriableError("unexpected_judge_model")
            return parsed

        def actual_model(value: dict[str, Any]) -> str:
            model = require_text(value.get("model"), "actual_model")
            secret = os.environ.get(self.config.get("api_key_env") or "")
            if secret and secret in model:
                raise ContractError("Credential echo in model metadata")
            return model

        completion = context.call(
            invoke,
            role="judge",
            operation="chat.completions.stale_judge",
            phase="evaluation",
            provider="openai-compatible",
            model=self.config["model"],
            usage_fn=lambda value: _usage(value, self.config.get("pricing")),
            actual_model_fn=actual_model,
            retry_on=(JudgeRetriableError,),
            metadata={
                "request_sha256": _hash(req_path),
                "request_ref": req_path.relative_to(directory).as_posix(),
                "prompt_template_sha256": OFFICIAL_JUDGE_PROMPTS_LF_SHA256,
                "price_ref": self.config["pricing"]["source"] if self.config.get("pricing") else "unpriced",
            },
        )
        try:
            content = completion["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError
        except (KeyError, IndexError, TypeError, ValueError):
            raise JudgeHTTPError("invalid_completion_content") from None

        verdict = parse_stale_judge_json(content)
        meta = self.scenario_meta[task.task_id]
        record = {
            **meta,
            "judge_model": completion.get("model") or self.config["model"],
            **verdict,
            "all3_pass": all(verdict[f"{dim}_eval"]["pass"] for dim in STALE_DIMS),
        }
        write_json(directory / "judge" / "judgments" / f"{task.task_id}.json", record)
        return AgentOutput("judgment saved", "completed", EvidencePacket((), "evaluation"))


def _retrieved_session_indices(result_row: dict[str, Any] | None) -> set[int]:
    if not result_row:
        return set()
    indices: set[int] = set()
    for item in (result_row.get("evidence") or {}).get("items", []):
        for sid in item.get("source_ids", []):
            match = _SESSION_INDEX_RE.search(str(sid))
            if match:
                indices.add(int(match.group(1)))
    return indices


def run_stale_judge(
    run_dir: str | Path,
    references_path: str | Path,
    config_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Judge a saved STALE execution run against isolated evaluator references using the official 3-dim prompt."""
    config, limits, local, credential, system_prompt, max_concurrency = _configuration(config_path)
    if urlsplit(config["endpoint"]).scheme == "https" and not credential:
        raise ContractError("Configured STALE judge credential environment variable is absent or empty")

    run_path = Path(run_dir).resolve()
    ref_path = Path(references_path).resolve()
    out_path = Path(output_dir).resolve()
    if out_path.exists():
        raise FileExistsError(out_path)

    refs = [
        json.loads(line)
        for line in ref_path.read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    results = {
        r["task_id"]: r
        for r in read_jsonl(run_path / "results.jsonl", recover_tail=True).records
    }
    exec_manifest = json.loads((run_path / "manifest.json").read_text(encoding="utf-8"))

    tasks: list[TaskInput] = []
    scenario_meta: dict[str, dict[str, Any]] = {}
    evidence_recall: dict[str, dict[str, Any]] = {}

    for ref in refs:
        sid = ref["scenario_id"]
        tids = ref["task_ids"]
        dim_preds: dict[str, str] = {}
        all_ok = True
        dim_hits: dict[str, dict[str, bool]] = {}
        old_idx = int(ref["old_session_index"])
        new_idx = int(ref["new_session_index"])

        for dim in STALE_DIMS:
            res = results.get(tids[dim])
            if not res or res.get("status") not in ("completed", "abstained") or not (res.get("prediction") or "").strip():
                all_ok = False
                dim_preds[dim] = "(missing or failed execution)"
            else:
                dim_preds[dim] = str(res["prediction"]).strip()
            sess_set = _retrieved_session_indices(res)
            dim_hits[dim] = {
                "old_hit": old_idx in sess_set,
                "new_hit": new_idx in sess_set,
                "both_hit": (old_idx in sess_set) and (new_idx in sess_set),
            }
        evidence_recall[sid] = dim_hits
        if all_ok:
            user_prompt = build_stale_judge_user_prompt(
                ref, dim_preds["dim1"], dim_preds["dim2"], dim_preds["dim3"]
            )
            tasks.append(TaskInput("stale-judge", sid, sid, sid, user_prompt, ()))
            scenario_meta[sid] = {
                "scenario_id": sid,
                "uid": ref["uid"],
                "conflict_type": ref["conflict_type"],
            }

    out_path.mkdir(parents=True)
    (out_path / "judge").mkdir()
    src_prompts = Path(config["official_source_dir"]) / "STALE" / "Evaluation" / "judge_prompts.py"
    shutil.copyfile(src_prompts, out_path / "judge" / "official-judge_prompts.py")
    write_json(
        out_path / "judge" / "manifest.json",
        {
            "schema_version": 1,
            "mode": "stale_judge",
            "evaluator_only": True,
            "official_commit": OFFICIAL_COMMIT,
            "official_judge_prompts_sha256": _hash(src_prompts),
            "run_id": exec_manifest.get("run_id"),
            "condition": exec_manifest.get("condition"),
            "references_sha256": _hash(ref_path),
            "results_sha256": _hash(run_path / "results.jsonl"),
            "config": config,
            "protocol_variant": config["model"] != OFFICIAL_STALE_JUDGE_MODEL,
        },
    )

    execution_error = None
    try:
        if tasks:
            execute_tasks(
                tasks,
                out_path / "execution",
                condition="stale-official-judge",
                limits=limits,
                history_mode="independent",
                agent_factory=StaleJudgeFactory(config, str(out_path), system_prompt, scenario_meta),
                memory_factory=FixtureMemory,
                provenance={"evaluator_only": True, "official_commit": OFFICIAL_COMMIT},
                max_concurrency=max_concurrency,
            )
    except Exception as exc:
        execution_error = type(exc).__name__
        write_json(out_path / "judge" / "wrapper-failure.json", {"error_kind": execution_error})

    completed = {
        row["task_id"]
        for row in read_jsonl(out_path / "execution" / "results.jsonl", recover_tail=True).records
        if row.get("status") == "completed"
    }
    judgments: dict[str, dict[str, Any]] = {}
    (out_path / "judgments.jsonl").touch()
    for ref in refs:
        sid = ref["scenario_id"]
        jfile = out_path / "judge" / "judgments" / f"{sid}.json"
        if sid in completed and jfile.is_file():
            rec = json.loads(jfile.read_text(encoding="utf-8"))
            rec["evidence_recall"] = evidence_recall[sid]
            judgments[sid] = rec
            append_jsonl(out_path / "judgments.jsonl", rec)

    call_records = read_jsonl(out_path / "execution" / "calls.jsonl", recover_tail=True).records
    usage = aggregate_calls(call_records)
    observed_models = sorted({row.get("actual_model") for row in call_records if row.get("actual_model")})

    def _agg(subset_refs: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(subset_refs)
        judged = [judgments[r["scenario_id"]] for r in subset_refs if r["scenario_id"] in judgments]
        j_n = len(judged)
        dim_pass = {
            dim: sum(1 for rec in judged if rec[f"{dim}_eval"]["pass"]) for dim in STALE_DIMS
        }
        all3 = sum(1 for rec in judged if rec["all3_pass"])
        total_probes = n * 3
        total_pass = sum(dim_pass.values())
        # Retrieval recall averaged across all 3*n probes
        old_hits = sum(
            1 for r in subset_refs for dim in STALE_DIMS if evidence_recall[r["scenario_id"]][dim]["old_hit"]
        )
        new_hits = sum(
            1 for r in subset_refs for dim in STALE_DIMS if evidence_recall[r["scenario_id"]][dim]["new_hit"]
        )
        both_hits = sum(
            1 for r in subset_refs for dim in STALE_DIMS if evidence_recall[r["scenario_id"]][dim]["both_hit"]
        )
        return {
            "planned_scenarios": n,
            "judged_scenarios": j_n,
            "dim1_acc": dim_pass["dim1"] / n if n else None,
            "dim2_acc": dim_pass["dim2"] / n if n else None,
            "dim3_acc": dim_pass["dim3"] / n if n else None,
            "all3_pass_rate": all3 / n if n else None,
            "overall_probe_acc": total_pass / total_probes if total_probes else None,
            "dim_pass_counts": dim_pass,
            "all3_pass_count": all3,
            "recall_old_session": old_hits / total_probes if total_probes else None,
            "recall_new_session": new_hits / total_probes if total_probes else None,
            "recall_both_sessions": both_hits / total_probes if total_probes else None,
        }

    summary = {
        "schema_version": 1,
        "dataset": "stale",
        "condition": exec_manifest.get("condition"),
        "overall": _agg(refs),
        "by_type": {
            ctype: _agg([r for r in refs if r["conflict_type"] == ctype])
            for ctype in STALE_TYPES
        },
        "judge": {
            "requested_model": config["model"],
            "observed_models": observed_models,
            "protocol_variant": (
                config["model"] != OFFICIAL_STALE_JUDGE_MODEL
                or any(m != OFFICIAL_STALE_JUDGE_MODEL for m in observed_models)
            ),
            "local_service": local,
            "wrapper_error": execution_error,
            "official_commit": OFFICIAL_COMMIT,
        },
        "usage": usage,
    }
    write_json(out_path / "summary.json", summary)
    return summary
