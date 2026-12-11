"""Formal v4 controlled experiment suite for EviRecall:
1. Held-out LongMemEval test split (N=102) across 8 conditions + DeepSeek judge + WP2 error analysis.
2. Independent Qwen judge cross-validation + Cohen's kappa agreement on test-102.
3. Upgraded 40-task Cross-Role Stress Suite v2 (explicit-short, long-update-truncation, implicit-conflict).
4. RQ3 budget sensitivity (4k / 8k / 16k chars) & runner concurrency scaling (1 / 2 / 4 workers).
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evirecall.evaluation.errors import analyze_longmemeval_run, judge_agreement

NLP_ENV_PATH = REPO_ROOT.parents[1] / ".env"

TEST102_TASKS = REPO_ROOT / "data" / "processed" / "longmemeval-s-split" / "test" / "tasks.jsonl"
TEST102_REFS = REPO_ROOT / "data" / "processed" / "longmemeval-s-split" / "evaluator" / "test" / "references.jsonl"
DEV_TASKS = REPO_ROOT / "data" / "processed" / "longmemeval-s-split" / "dev" / "tasks.jsonl"

CONDITIONS: list[dict[str, str]] = [
    {
        "name": "recent-history",
        "agent_backend": "evirecall.agents.llm:make_deepseek_agent",
        "memory_backend": "evirecall.memory.baselines:make_recent_history_memory",
    },
    {
        "name": "bm25",
        "agent_backend": "evirecall.agents.llm:make_deepseek_agent",
        "memory_backend": "evirecall.memory.baselines:make_bm25_memory",
    },
    {
        "name": "tiered-summary",
        "agent_backend": "evirecall.agents.llm:make_deepseek_agent",
        "memory_backend": "evirecall.memory.tiered:make_tiered_summary_memory",
    },
    {
        "name": "evirecall-full",
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_jev_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_memory",
    },
    {
        "name": "evirecall-no-jev",
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_memory",
    },
    {
        "name": "evirecall-no-deepsearch",
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_no_deepsearch_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_memory",
    },
    {
        "name": "evirecall-no-validity",
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_no_validity_memory",
    },
    {
        "name": "evirecall-no-recovery",
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_no_recovery_memory",
    },
]

STRESS_EXTRA_CONDITIONS: list[dict[str, str]] = [
    {
        "name": "evirecall-no-verifier",
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_no_verifier_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_memory",
    },
]


def load_env_into(base_env: dict[str, str]) -> dict[str, str]:
    env = dict(base_env)
    if NLP_ENV_PATH.is_file():
        for line in NLP_ENV_PATH.read_text(encoding="utf-8").split("\n"):
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            env.setdefault(k, v)
    env["PYTHONUTF8"] = "1"
    env.setdefault("EVIRECALL_INPUT_USD_PER_M", "0.28")
    env.setdefault("EVIRECALL_OUTPUT_USD_PER_M", "0.42")
    env.setdefault("EVIRECALL_CACHE_HIT_USD_PER_M", "0.028")
    env.setdefault("EVIRECALL_PRICING_SOURCE", "deepseek-api-docs-declared-2026")
    return env


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def run_cli(args: list[str], env: dict[str, str]) -> None:
    cmd = [sys.executable, "-m", "evirecall", *args]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )


def _rel_from(base_dir: Path, target: Path) -> str:
    return os.path.relpath(target, start=base_dir).replace("\\", "/")


def write_deepseek_judge_config(cfg_dir: Path, *, max_calls: int, max_cost_usd: float, max_concurrency: int) -> Path:
    judge_cfg = {
        "endpoint": "https://api.deepseek.com/v1/chat/completions",
        "api_key_env": "DEEPSEEK_API_KEY",
        "model": "deepseek-chat",
        "official_source_dir": _rel_from(cfg_dir, REPO_ROOT / "vendor" / "longmemeval"),
        "request_timeout_s": 60,
        "max_concurrency": max_concurrency,
        "pricing": {
            "source": "deepseek-api-docs-declared-2026",
            "input_usd_per_million": 0.28,
            "output_usd_per_million": 0.42,
            "cache_hit_usd_per_million": 0.028,
        },
        "limits": {
            "episode_timeout_s": 90,
            "run_timeout_s": 3600,
            "max_calls": max_calls,
            "max_events_per_episode": 1000,
            "max_attempts": 2,
            "retry_backoff_s": 1.0,
            "max_cost_usd": max_cost_usd,
        },
    }
    path = cfg_dir / "judge-deepseek.json"
    path.write_text(json.dumps(judge_cfg, indent=2) + "\n", encoding="utf-8")
    return path


def write_qwen_judge_config(cfg_dir: Path, env: dict[str, str], *, max_calls: int, max_cost_usd: float, max_concurrency: int) -> Path:
    base = env.get("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    model = env.get("QWEN_MODEL", "qwen-plus")
    # DashScope qwen-plus published pricing (2026): ~$0.40/M input, $1.20/M output, cache hit $0.08/M (20% of input).
    judge_cfg = {
        "endpoint": endpoint,
        "api_key_env": "QWEN_API_KEY",
        "model": model,
        "official_source_dir": _rel_from(cfg_dir, REPO_ROOT / "vendor" / "longmemeval"),
        "request_timeout_s": 60,
        "max_concurrency": max_concurrency,
        "pricing": {
            "source": "dashscope-qwen-plus-declared-2026",
            "input_usd_per_million": 0.40,
            "output_usd_per_million": 1.20,
            "cache_hit_usd_per_million": 0.08,
        },
        "limits": {
            "episode_timeout_s": 90,
            "run_timeout_s": 3600,
            "max_calls": max_calls,
            "max_events_per_episode": 1000,
            "max_attempts": 2,
            "retry_backoff_s": 1.0,
            "max_cost_usd": max_cost_usd,
        },
    }
    path = cfg_dir / "judge-qwen.json"
    path.write_text(json.dumps(judge_cfg, indent=2) + "\n", encoding="utf-8")
    return path


def run_test102_suite(
    env: dict[str, str],
    *,
    selected: list[str] | None = None,
    max_concurrency: int = 4,
    out_tag: str = "test102-v4",
) -> dict[str, Any]:
    cfg_dir = REPO_ROOT / "configs" / out_tag
    runs_dir = REPO_ROOT / "runs" / out_tag
    cfg_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    judge_cfg_path = write_deepseek_judge_config(
        cfg_dir, max_calls=250, max_cost_usd=2.0, max_concurrency=max_concurrency
    )
    conds = [c for c in CONDITIONS if not selected or c["name"] in selected]

    for cond in conds:
        name = cond["name"]
        cfg = {
            "agent_backend": cond["agent_backend"],
            "memory_backend": cond["memory_backend"],
            "condition": f"{out_tag}-{name}",
            "tasks": _rel_from(cfg_dir, TEST102_TASKS),
            "budget": {"max_items": 8, "max_characters": 8000},
            "max_concurrency": max_concurrency,
            "limits": {
                "episode_timeout_s": 150,
                "run_timeout_s": 3600,
                "max_calls": 600,
                "max_events_per_episode": 2000,
                "max_attempts": 2,
                "retry_backoff_s": 1.5,
                "max_cost_usd": 3.0,
            },
            "repetition": 1,
            "history_mode": "independent",
        }
        run_cfg_path = cfg_dir / f"{name}.run.json"
        run_cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

        run_dir = runs_dir / name
        exp_dir = runs_dir / f"{name}-export"
        judge_dir = runs_dir / f"{name}-judge"

        if not (run_dir / "summary.json").is_file():
            t0 = time.monotonic()
            print(f"[test102] Running {name} (concurrency={max_concurrency})...", flush=True)
            run_cli(["run", "--config", str(run_cfg_path), "--output", str(run_dir)], env)
            print(f"[test102] Finished {name} in {time.monotonic() - t0:.1f}s", flush=True)
        else:
            print(f"[test102] Skipping existing run {name}", flush=True)

        if not (exp_dir / "manifest.json").is_file():
            run_cli([
                "export-longmemeval",
                str(run_dir),
                "--references", str(TEST102_REFS),
                "--output", str(exp_dir),
            ], env)

        if not (judge_dir / "summary.json").is_file():
            t0 = time.monotonic()
            print(f"[test102] Judging {name} with DeepSeek...", flush=True)
            run_cli([
                "judge-longmemeval",
                str(exp_dir),
                "--config", str(judge_cfg_path),
                "--output", str(judge_dir),
            ], env)
            print(f"[test102] Judged {name} in {time.monotonic() - t0:.1f}s", flush=True)
        else:
            print(f"[test102] Skipping existing DeepSeek judge for {name}", flush=True)

    return summarize_test102(runs_dir)


def run_qwen_cross_validation(
    env: dict[str, str],
    *,
    selected: list[str] | None = None,
    max_concurrency: int = 4,
    out_tag: str = "test102-v4",
) -> dict[str, Any]:
    cfg_dir = REPO_ROOT / "configs" / out_tag
    runs_dir = REPO_ROOT / "runs" / out_tag
    cfg_dir.mkdir(parents=True, exist_ok=True)
    qwen_cfg_path = write_qwen_judge_config(
        cfg_dir, env, max_calls=250, max_cost_usd=3.0, max_concurrency=max_concurrency
    )
    conds = [c for c in CONDITIONS if not selected or c["name"] in selected]
    agreements: dict[str, Any] = {}

    for cond in conds:
        name = cond["name"]
        exp_dir = runs_dir / f"{name}-export"
        ds_judge_dir = runs_dir / f"{name}-judge"
        qwen_judge_dir = runs_dir / f"{name}-judge-qwen"
        if not (exp_dir / "manifest.json").is_file():
            print(f"[qwen-judge] Missing export for {name}, skipping.", flush=True)
            continue
        if not (qwen_judge_dir / "summary.json").is_file():
            t0 = time.monotonic()
            print(f"[qwen-judge] Judging {name} with Qwen ({env.get('QWEN_MODEL', 'qwen-plus')})...", flush=True)
            run_cli([
                "judge-longmemeval",
                str(exp_dir),
                "--config", str(qwen_cfg_path),
                "--output", str(qwen_judge_dir),
            ], env)
            print(f"[qwen-judge] Judged {name} in {time.monotonic() - t0:.1f}s", flush=True)
        else:
            print(f"[qwen-judge] Skipping existing Qwen judge for {name}", flush=True)

        if (ds_judge_dir / "official-results.jsonl").is_file() and (qwen_judge_dir / "official-results.jsonl").is_file():
            qwen_summary = json.loads((qwen_judge_dir / "summary.json").read_text(encoding="utf-8"))
            agree = judge_agreement(ds_judge_dir, qwen_judge_dir)
            agreements[name] = {
                "qwen_micro_acc": qwen_summary["official"]["overall_accuracy"],
                "qwen_macro_acc": qwen_summary["official"]["category_macro_accuracy"],
                "qwen_protocol_variant": qwen_summary.get("judge", {}).get("protocol_variant"),
                "qwen_cost_usd": qwen_summary["usage"]["cost_usd"],
                "qwen_uncached_cost_usd": qwen_summary["usage"].get("uncached_cost_usd"),
                **agree,
            }
            print(
                f"[qwen-judge] {name}: qwen_micro={qwen_summary['official']['overall_accuracy']:.3f} "
                f"agree={agree['agreement']:.3f} kappa={agree['cohens_kappa']:.3f} "
                f"disagree={agree['disagreement_count']}/{agree['shared']}",
                flush=True,
            )

    out_path = runs_dir / "qwen-cross-validation.json"
    out_path.write_text(json.dumps(agreements, indent=2) + "\n", encoding="utf-8")
    # Refresh full suite summary to include Qwen metrics if present
    summarize_test102(runs_dir)
    return agreements


def summarize_test102(runs_dir: Path) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    error_reports: dict[str, Any] = {}
    qwen_cv_path = runs_dir / "qwen-cross-validation.json"
    qwen_cv = json.loads(qwen_cv_path.read_text(encoding="utf-8")) if qwen_cv_path.is_file() else {}

    for cond in CONDITIONS:
        name = cond["name"]
        run_dir = runs_dir / name
        judge_dir = runs_dir / f"{name}-judge"
        if not (run_dir / "summary.json").is_file() or not (judge_dir / "summary.json").is_file():
            continue
        exec_s = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
        judge_s = json.loads((judge_dir / "summary.json").read_text(encoding="utf-8"))
        err = analyze_longmemeval_run(run_dir, judge_dir, TEST102_REFS)
        error_reports[name] = {k: v for k, v in err.items() if k != "episodes"}

        calls = exec_s["calls"]
        j_calls = judge_s["usage"]
        off = judge_s["official"]
        cat_acc = {k: v["accuracy"] for k, v in off["per_category"].items()}
        row = {
            "condition": name,
            "completed": exec_s["counts"]["completed"],
            "failed": exec_s["counts"]["failed"],
            "micro_acc": off["overall_accuracy"],
            "macro_acc": off["category_macro_accuracy"],
            "abstention_acc": off.get("abstention_accuracy"),
            "categories": cat_acc,
            "gold_session_recall_any": err["gold_session_recall_any"],
            "gold_session_recall_all": err["gold_session_recall_all"],
            "requests": calls["requests"],
            "input_tokens": calls["input_tokens"],
            "cached_input_tokens": calls.get("cached_input_tokens", 0),
            "output_tokens": calls["output_tokens"],
            "cost_usd": calls["cost_usd"],
            "uncached_cost_usd": calls.get("uncached_cost_usd"),
            "judge_model": judge_s.get("judge_model"),
            "judge_protocol_variant": judge_s.get("judge", {}).get("protocol_variant"),
            "judge_cost_usd": j_calls["cost_usd"],
            "judge_uncached_cost_usd": j_calls.get("uncached_cost_usd"),
            "wall_s": round(exec_s["wall_ms"] / 1000.0, 2),
            "role_stats": err["role_stats"],
            "evidence_stats": err["evidence_stats"],
            "error_buckets": err["error_buckets"],
        }
        if name in qwen_cv:
            row["qwen_micro_acc"] = qwen_cv[name]["qwen_micro_acc"]
            row["qwen_macro_acc"] = qwen_cv[name]["qwen_macro_acc"]
            row["judge_agreement"] = qwen_cv[name]["agreement"]
            row["judge_kappa"] = qwen_cv[name]["cohens_kappa"]
        rows.append(row)

    out = {"suite": runs_dir.name, "n_tasks": 102, "rows": rows, "error_analysis": error_reports}
    (runs_dir / "suite-summary.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print("\n=== TEST-102 FORMAL SUMMARY ===", flush=True)
    for r in rows:
        q_str = f" qwen={r['qwen_micro_acc']:.3f}(k={r['judge_kappa']:.2f})" if "qwen_micro_acc" in r else ""
        uc = f"${r['uncached_cost_usd']:.4f}" if r["uncached_cost_usd"] is not None else "n/a"
        bc = f"${r['cost_usd']:.4f}" if r["cost_usd"] is not None else "n/a"
        print(
            f"  {r['condition']:<24} micro={r['micro_acc']:.3f} macro={r['macro_acc']:.3f} "
            f"goldRec={r['gold_session_recall_any']:.3f} req={r['requests']:3d} "
            f"billed={bc} uncached={uc} wall={r['wall_s']:.1f}s{q_str}",
            flush=True,
        )
    return out


def run_stress_v2_suite(
    env: dict[str, str],
    *,
    selected: list[str] | None = None,
    max_concurrency: int = 4,
) -> dict[str, Any]:
    from scripts.build_cross_role_stress import build_suite, score_run

    stress_dir = REPO_ROOT / "data" / "processed" / "stress-cross-role-v2"
    tasks_path, labels_path = build_suite(stress_dir)
    cfg_dir = REPO_ROOT / "configs" / "stress-v2"
    runs_dir = REPO_ROOT / "runs" / "stress-v2"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    all_conds = CONDITIONS + STRESS_EXTRA_CONDITIONS
    conds = [c for c in all_conds if not selected or c["name"] in selected]
    rows: list[dict[str, Any]] = []

    for cond in conds:
        name = cond["name"]
        cfg = {
            "agent_backend": cond["agent_backend"],
            "memory_backend": cond["memory_backend"],
            "condition": f"stress-v2-{name}",
            "tasks": _rel_from(cfg_dir, tasks_path),
            "budget": {"max_items": 6, "max_characters": 4000},
            "max_concurrency": max_concurrency,
            "limits": {
                "episode_timeout_s": 120,
                "run_timeout_s": 1200,
                "max_calls": 250,
                "max_events_per_episode": 500,
                "max_attempts": 2,
                "retry_backoff_s": 1.0,
                "max_cost_usd": 1.5,
            },
            "repetition": 1,
            "history_mode": "independent",
        }
        cfg_path = cfg_dir / f"{name}.run.json"
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        run_dir = runs_dir / name
        if not (run_dir / "summary.json").is_file():
            print(f"[stress-v2] Running {name} (40 tasks, concurrency={max_concurrency})...", flush=True)
            run_cli(["run", "--config", str(cfg_path), "--output", str(run_dir)], env)
        else:
            print(f"[stress-v2] Skipping existing run {name}", flush=True)
        scored = score_run(run_dir, labels_path)
        rows.append(scored)
        bg = scored["by_group"]
        g_str = " ".join(f"{g}:{v['update_acc']:.2f}" for g, v in sorted(bg.items()))
        print(
            f"  {name:<24} upd={scored['update_acc']:.3f} stale={scored['stale_use_rate']:.3f} "
            f"xrole={scored['cross_role_propagation_rate']:.3f} noupd={scored['no_update_acc']:.3f} [{g_str}]",
            flush=True,
        )

    out = {"suite": "stress-cross-role-paired-v2", "rows": rows}
    (runs_dir / "stress-v2-summary.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    return out


def run_rq3_suite(env: dict[str, str], *, max_concurrency: int = 4) -> dict[str, Any]:
    """RQ3a: Budget sweep (4000 / 8000 / 16000 chars) on a fixed 24-question stratified subset of test.
    RQ3b: Runner concurrency scaling (max_concurrency = 1, 2, 4) on 12 tasks from dev."""
    rq3_data_dir = REPO_ROOT / "data" / "processed" / "rq3-v4"
    rq3_data_dir.mkdir(parents=True, exist_ok=True)
    cfg_dir = REPO_ROOT / "configs" / "rq3-v4"
    runs_dir = REPO_ROOT / "runs" / "rq3-v4"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    # Build deterministic 24-question stratified subset of test (4 per category)
    all_tasks = {r["task_id"]: r for r in read_jsonl(TEST102_TASKS)}
    all_refs = read_jsonl(TEST102_REFS)
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in all_refs:
        by_cat[r["question_type"]].append(r)
    chosen_refs: list[dict[str, Any]] = []
    for cat in sorted(by_cat):
        chosen_refs.extend(by_cat[cat][:4])
    chosen_tasks = [all_tasks[r["task_id"]] for r in chosen_refs]

    rq3_tasks_path = rq3_data_dir / "tasks-24.jsonl"
    rq3_refs_path = rq3_data_dir / "references-24.jsonl"
    rq3_tasks_path.write_text("\n".join(json.dumps(t, ensure_ascii=False) for t in chosen_tasks) + "\n", encoding="utf-8")
    rq3_refs_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in chosen_refs) + "\n", encoding="utf-8")

    judge_cfg_path = write_deepseek_judge_config(
        cfg_dir, max_calls=100, max_cost_usd=0.8, max_concurrency=max_concurrency
    )

    budget_rows: list[dict[str, Any]] = []
    budget_conds = [c for c in CONDITIONS if c["name"] in ("bm25", "tiered-summary", "evirecall-full")]
    for chars, max_items in ((4000, 4), (8000, 8), (16000, 14)):
        for cond in budget_conds:
            tag = f"{cond['name']}-c{chars}"
            cfg = {
                "agent_backend": cond["agent_backend"],
                "memory_backend": cond["memory_backend"],
                "condition": f"rq3-{tag}",
                "tasks": _rel_from(cfg_dir, rq3_tasks_path),
                "budget": {"max_items": max_items, "max_characters": chars},
                "max_concurrency": max_concurrency,
                "limits": {
                    "episode_timeout_s": 150,
                    "run_timeout_s": 1800,
                    "max_calls": 200,
                    "max_events_per_episode": 2000,
                    "max_attempts": 2,
                    "retry_backoff_s": 1.0,
                    "max_cost_usd": 1.2,
                },
                "repetition": 1,
                "history_mode": "independent",
            }
            cfg_path = cfg_dir / f"{tag}.run.json"
            cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
            run_dir = runs_dir / tag
            exp_dir = runs_dir / f"{tag}-export"
            judge_dir = runs_dir / f"{tag}-judge"
            if not (run_dir / "summary.json").is_file():
                print(f"[rq3-budget] Running {tag} (24 tasks)...", flush=True)
                run_cli(["run", "--config", str(cfg_path), "--output", str(run_dir)], env)
            if not (exp_dir / "manifest.json").is_file():
                run_cli(["export-longmemeval", str(run_dir), "--references", str(rq3_refs_path), "--output", str(exp_dir)], env)
            if not (judge_dir / "summary.json").is_file():
                run_cli(["judge-longmemeval", str(exp_dir), "--config", str(judge_cfg_path), "--output", str(judge_dir)], env)
            exec_s = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            judge_s = json.loads((judge_dir / "summary.json").read_text(encoding="utf-8"))
            calls = exec_s["calls"]
            budget_rows.append({
                "condition": cond["name"],
                "max_characters": chars,
                "max_items": max_items,
                "micro_acc": judge_s["official"]["overall_accuracy"],
                "macro_acc": judge_s["official"]["category_macro_accuracy"],
                "requests": calls["requests"],
                "input_tokens": calls["input_tokens"],
                "cost_usd": calls["cost_usd"],
                "uncached_cost_usd": calls.get("uncached_cost_usd"),
                "wall_s": round(exec_s["wall_ms"] / 1000.0, 2),
            })

    # RQ3b: Runner concurrency scaling (1, 2, 4) on 12 dev tasks using bm25
    dev_12 = read_jsonl(DEV_TASKS)[:12]
    dev_12_path = rq3_data_dir / "dev-12.jsonl"
    dev_12_path.write_text("\n".join(json.dumps(t, ensure_ascii=False) for t in dev_12) + "\n", encoding="utf-8")
    conc_rows: list[dict[str, Any]] = []
    for c_level in (1, 2, 4):
        tag = f"conc-bm25-w{c_level}"
        cfg = {
            "agent_backend": "evirecall.agents.llm:make_deepseek_agent",
            "memory_backend": "evirecall.memory.baselines:make_bm25_memory",
            "condition": f"rq3-{tag}",
            "tasks": _rel_from(cfg_dir, dev_12_path),
            "budget": {"max_items": 8, "max_characters": 8000},
            "max_concurrency": c_level,
            "limits": {
                "episode_timeout_s": 120,
                "run_timeout_s": 1200,
                "max_calls": 60,
                "max_events_per_episode": 2000,
                "max_attempts": 2,
                "retry_backoff_s": 1.0,
                "max_cost_usd": 0.5,
            },
            "repetition": 1,
            "history_mode": "independent",
        }
        cfg_path = cfg_dir / f"{tag}.run.json"
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        run_dir = runs_dir / tag
        if not (run_dir / "summary.json").is_file():
            print(f"[rq3-conc] Running {tag} (12 dev tasks, max_concurrency={c_level})...", flush=True)
            run_cli(["run", "--config", str(cfg_path), "--output", str(run_dir)], env)
        exec_s = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
        conc_rows.append({
            "max_concurrency": c_level,
            "tasks": 12,
            "completed": exec_s["counts"]["completed"],
            "wall_s": round(exec_s["wall_ms"] / 1000.0, 2),
            "tasks_per_min": round(12.0 / (exec_s["wall_ms"] / 60000.0), 2) if exec_s["wall_ms"] > 0 else 0.0,
            "requests": exec_s["calls"]["requests"],
            "cost_usd": exec_s["calls"]["cost_usd"],
            "uncached_cost_usd": exec_s["calls"].get("uncached_cost_usd"),
        })

    out = {"budget_sweep": budget_rows, "concurrency_scaling": conc_rows}
    (runs_dir / "rq3-summary.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Formal v4 experiment runner for EviRecall.")
    parser.add_argument(
        "--suite",
        required=True,
        choices=["test102", "qwen-judge", "stress", "rq3", "summarize-test102"],
    )
    parser.add_argument("--conditions", nargs="*", default=None)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--tag", default="test102-v4")
    args = parser.parse_args()

    env = load_env_into(os.environ)
    if args.suite == "test102":
        run_test102_suite(env, selected=args.conditions, max_concurrency=args.concurrency, out_tag=args.tag)
    elif args.suite == "qwen-judge":
        run_qwen_cross_validation(env, selected=args.conditions, max_concurrency=args.concurrency, out_tag=args.tag)
    elif args.suite == "stress":
        run_stress_v2_suite(env, selected=args.conditions, max_concurrency=args.concurrency)
    elif args.suite == "rq3":
        run_rq3_suite(env, max_concurrency=args.concurrency)
    elif args.suite == "summarize-test102":
        summarize_test102(REPO_ROOT / "runs" / args.tag)


if __name__ == "__main__":
    main()
