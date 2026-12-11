"""Run the 6-condition pilot-10 LongMemEval comparison + official-protocol judge suite."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
NLP_ENV_PATH = REPO_ROOT.parents[1] / ".env"
CONFIG_DIR = REPO_ROOT / "configs" / "pilot10"
RUNS_DIR = REPO_ROOT / "runs" / "pilot10"
PILOT10_TASKS = REPO_ROOT / "data" / "processed" / "longmemeval-s-pilot-10" / "public" / "tasks.jsonl"
PILOT10_REFS = REPO_ROOT / "data" / "processed" / "longmemeval-s-pilot-10" / "evaluator" / "references.jsonl"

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


def load_env_into(base_env: dict[str, str]) -> dict[str, str]:
    env = dict(base_env)
    if NLP_ENV_PATH.is_file():
        for line in NLP_ENV_PATH.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            env.setdefault(k, v)
    env["PYTHONUTF8"] = "1"
    env.setdefault("EVIRECALL_INPUT_USD_PER_M", "0.28")
    env.setdefault("EVIRECALL_OUTPUT_USD_PER_M", "0.42")
    env.setdefault("EVIRECALL_CACHE_HIT_USD_PER_M", "0.028")
    env.setdefault("EVIRECALL_PRICING_SOURCE", "deepseek-api-docs-declared-2026")
    return env


def write_configs() -> tuple[dict[str, Path], Path]:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    run_configs: dict[str, Path] = {}
    for cond in CONDITIONS:
        cfg = {
            "agent_backend": cond["agent_backend"],
            "memory_backend": cond["memory_backend"],
            "condition": f"pilot10-{cond['name']}",
            "tasks": "../../data/processed/longmemeval-s-pilot-10/public/tasks.jsonl",
            "budget": {"max_items": 8, "max_characters": 8000},
            "limits": {
                "episode_timeout_s": 120,
                "run_timeout_s": 600,
                "max_calls": 50,
                "max_events_per_episode": 1000,
                "max_attempts": 2,
                "retry_backoff_s": 1.0,
                "max_cost_usd": 0.5,
            },
            "repetition": 1,
            "history_mode": "independent",
        }
        path = CONFIG_DIR / f"{cond['name']}.run.json"
        path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        run_configs[cond["name"]] = path

    judge_cfg = {
        "endpoint": "https://api.deepseek.com/v1/chat/completions",
        "api_key_env": "DEEPSEEK_API_KEY",
        "model": "deepseek-chat",
        "official_source_dir": "../../vendor/longmemeval",
        "request_timeout_s": 45,
        "pricing": {
            "source": "deepseek-api-docs-declared-2026",
            "input_usd_per_million": 0.28,
            "output_usd_per_million": 0.42,
            "cache_hit_usd_per_million": 0.028,
        },
        "limits": {
            "episode_timeout_s": 60,
            "run_timeout_s": 600,
            "max_calls": 20,
            "max_events_per_episode": 1000,
            "max_attempts": 1,
            "retry_backoff_s": 0.5,
            "max_cost_usd": 0.2,
        },
    }
    judge_path = CONFIG_DIR / "judge-deepseek.json"
    judge_path.write_text(json.dumps(judge_cfg, indent=2) + "\n", encoding="utf-8")
    return run_configs, judge_path


def run_cli(args: list[str], env: dict[str, str]) -> None:
    cmd = [sys.executable, "-m", "evirecall", *args]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def summarize_suite() -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    per_question: dict[str, dict[str, Any]] = {}
    refs = {r["task_id"]: r for r in read_jsonl(PILOT10_REFS)}

    for cond in CONDITIONS:
        name = cond["name"]
        exec_summary = json.loads((RUNS_DIR / name / "summary.json").read_text(encoding="utf-8"))
        judge_summary = json.loads((RUNS_DIR / f"{name}-judge" / "summary.json").read_text(encoding="utf-8"))
        official_rows = read_jsonl(RUNS_DIR / f"{name}-judge" / "official-results.jsonl")
        result_rows = {r["task_id"]: r for r in read_jsonl(RUNS_DIR / name / "results.jsonl")}

        for item in official_rows:
            qid = item["question_id"]
            # Map question_id back to task_id via refs
            matching_tid = next((tid for tid, ref in refs.items() if ref["question_id"] == qid), qid)
            entry = per_question.setdefault(
                matching_tid,
                {
                    "task_id": matching_tid,
                    "question_id": qid,
                    "question_type": refs.get(matching_tid, {}).get("question_type", "unknown"),
                    "scores": {},
                    "predictions": {},
                },
            )
            entry["scores"][name] = bool(item.get("autoeval_label", {}).get("label"))
            entry["predictions"][name] = (result_rows.get(matching_tid, {}).get("prediction") or "")[:160]

        calls = exec_summary["calls"]
        j_usage = judge_summary["usage"]
        rows.append({
            "condition": name,
            "completed": exec_summary["counts"]["completed"],
            "planned": exec_summary["counts"]["planned"],
            "accuracy": judge_summary["official"]["overall_accuracy"],
            "correct": judge_summary["end_to_end"]["correct"],
            "requests": calls["requests"],
            "input_tokens": calls["input_tokens"],
            "output_tokens": calls["output_tokens"],
            "exec_cost_usd": calls["cost_usd"],
            "judge_cost_usd": j_usage["cost_usd"],
            "wall_s": round(exec_summary["wall_ms"] / 1000.0, 2),
            "per_category": {
                k: v for k, v in judge_summary["official"]["per_category"].items() if v["n"] > 0
            },
        })

    report = {"conditions": rows, "per_question": list(per_question.values())}
    (RUNS_DIR / "comparison.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        "# Pilot-10 Real Comparison (LongMemEval_S cleaned, DeepSeek, budget=8 items / 8000 chars)",
        "",
        "| Condition | Correct / 10 | Accuracy | Requests | Input Tok | Output Tok | Exec Cost ($) | Wall (s) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        acc = f"{r['accuracy'] * 100:.1f}%" if r["accuracy"] is not None else "N/A"
        cost = f"{r['exec_cost_usd']:.5f}" if r["exec_cost_usd"] is not None else "unknown"
        lines.append(
            f"| `{r['condition']}` | {r['correct']}/{r['planned']} | {acc} | {r['requests']} | "
            f"{r['input_tokens']} | {r['output_tokens']} | {cost} | {r['wall_s']:.2f} |"
        )
    lines.extend(["", "## Per-Question Breakdown", ""])
    cond_names = [c["name"] for c in CONDITIONS]
    lines.append("| Task ID | Category | " + " | ".join(cond_names) + " |")
    lines.append("|---|---|" + "|".join(["---"] * len(cond_names)) + "|")
    for q in per_question.values():
        marks = ["OK" if q["scores"].get(c) else "X" for c in cond_names]
        lines.append(f"| `{q['task_id']}` | `{q['question_type']}` | " + " | ".join(marks) + " |")
    (RUNS_DIR / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="Run only named conditions")
    parser.add_argument("--summarize-only", action="store_true", help="Only regenerate comparison.md/json")
    args = parser.parse_args()

    if args.summarize_only:
        summarize_suite()
        print("\n" + (RUNS_DIR / "comparison.md").read_text(encoding="utf-8"), flush=True)
        return

    env = load_env_into(os.environ)
    if not env.get("DEEPSEEK_API_KEY"):
        raise SystemExit("DEEPSEEK_API_KEY not found in environment or D:\\cuhksz-coursework\\NLP\\.env")
    run_configs, judge_path = write_configs()
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    selected = CONDITIONS
    if args.only:
        known = {c["name"] for c in CONDITIONS}
        unknown = set(args.only) - known
        if unknown:
            raise SystemExit(f"Unknown conditions: {sorted(unknown)}")
        selected = [c for c in CONDITIONS if c["name"] in args.only]

    for cond in selected:
        name = cond["name"]
        cfg_path = run_configs[name]
        run_out = RUNS_DIR / name
        judge_in = RUNS_DIR / f"{name}-judge-inputs"
        judge_out = RUNS_DIR / f"{name}-judge"
        print(f"=== [{name}] preflight ===", flush=True)
        run_cli(["preflight", "--config", str(cfg_path)], env)
        if not run_out.exists():
            print(f"=== [{name}] run (10 questions) ===", flush=True)
            run_cli(["run", "--config", str(cfg_path), "--output", str(run_out)], env)
        else:
            print(f"=== [{name}] run already exists, skipping ===", flush=True)
        if not judge_in.exists():
            print(f"=== [{name}] export-longmemeval ===", flush=True)
            run_cli(
                ["export-longmemeval", str(run_out), "--references", str(PILOT10_REFS), "--output", str(judge_in)],
                env,
            )
        if not judge_out.exists():
            print(f"=== [{name}] judge-longmemeval ===", flush=True)
            run_cli(
                ["judge-longmemeval", str(judge_in), "--config", str(judge_path), "--output", str(judge_out)],
                env,
            )
        else:
            print(f"=== [{name}] judge already exists, skipping ===", flush=True)

    if all((RUNS_DIR / f"{c['name']}-judge" / "summary.json").exists() for c in CONDITIONS):
        summarize_suite()
        print("\n" + (RUNS_DIR / "comparison.md").read_text(encoding="utf-8"), flush=True)


if __name__ == "__main__":
    main()
