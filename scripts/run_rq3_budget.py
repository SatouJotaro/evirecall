"""RQ3: Evidence Budget Sensitivity Study (BM25 vs EviRecall across budgets 2/2000, 4/4000, 8/8000 on pilot-10)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
NLP_ENV_PATH = REPO_ROOT.parents[1] / ".env"
CONFIG_DIR = REPO_ROOT / "configs" / "rq3_budget"
RUNS_DIR = REPO_ROOT / "runs" / "rq3_budget"
PILOT10_DIR = REPO_ROOT / "runs" / "pilot10"
PILOT10_REFS = REPO_ROOT / "data" / "processed" / "longmemeval-s-pilot-10" / "evaluator" / "references.jsonl"
JUDGE_CFG = REPO_ROOT / "configs" / "pilot10" / "judge-deepseek.json"

CELLS: list[dict[str, Any]] = [
    {
        "id": "bm25-b2",
        "method": "bm25",
        "budget_label": "2 items / 2k chars",
        "max_items": 2,
        "max_characters": 2000,
        "agent_backend": "evirecall.agents.llm:make_deepseek_agent",
        "memory_backend": "evirecall.memory.baselines:make_bm25_memory",
    },
    {
        "id": "bm25-b4",
        "method": "bm25",
        "budget_label": "4 items / 4k chars",
        "max_items": 4,
        "max_characters": 4000,
        "agent_backend": "evirecall.agents.llm:make_deepseek_agent",
        "memory_backend": "evirecall.memory.baselines:make_bm25_memory",
    },
    {
        "id": "bm25-b8",
        "method": "bm25",
        "budget_label": "8 items / 8k chars",
        "max_items": 8,
        "max_characters": 8000,
        "reuse_run": PILOT10_DIR / "bm25",
        "reuse_judge": PILOT10_DIR / "bm25-judge",
    },
    {
        "id": "evirecall-b2",
        "method": "evirecall-full",
        "budget_label": "2 items / 2k chars",
        "max_items": 2,
        "max_characters": 2000,
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_memory",
    },
    {
        "id": "evirecall-b4",
        "method": "evirecall-full",
        "budget_label": "4 items / 4k chars",
        "max_items": 4,
        "max_characters": 4000,
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_agent",
        "memory_backend": "evirecall.memory.tiered:make_evirecall_memory",
    },
    {
        "id": "evirecall-b8",
        "method": "evirecall-full",
        "budget_label": "8 items / 8k chars",
        "max_items": 8,
        "max_characters": 8000,
        "reuse_run": PILOT10_DIR / "evirecall-full",
        "reuse_judge": PILOT10_DIR / "evirecall-full-judge",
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


def run_cli(args: list[str], env: dict[str, str]) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "evirecall", *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"CLI failed ({proc.returncode}): {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )


def cell_paths(cell: dict[str, Any]) -> tuple[Path, Path]:
    if "reuse_run" in cell:
        return cell["reuse_run"], cell["reuse_judge"]
    cid = cell["id"]
    return RUNS_DIR / cid, RUNS_DIR / f"{cid}-judge"


def summarize() -> dict[str, Any]:
    rows = []
    for cell in CELLS:
        run_dir, judge_dir = cell_paths(cell)
        exec_sum = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
        judge_sum = json.loads((judge_dir / "summary.json").read_text(encoding="utf-8"))
        calls = exec_sum["calls"]
        ku = judge_sum["official"]["per_category"]["knowledge-update"]
        rows.append({
            "id": cell["id"],
            "method": cell["method"],
            "max_items": cell["max_items"],
            "max_characters": cell["max_characters"],
            "budget_label": cell["budget_label"],
            "correct": judge_sum["end_to_end"]["correct"],
            "planned": judge_sum["end_to_end"]["planned"],
            "accuracy": judge_sum["official"]["overall_accuracy"],
            "knowledge_update_acc": ku["accuracy"],
            "requests": calls["requests"],
            "input_tokens": calls["input_tokens"],
            "output_tokens": calls["output_tokens"],
            "exec_cost_usd": calls["cost_usd"],
            "wall_s": round(exec_sum["wall_ms"] / 1000.0, 2),
        })
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    (RUNS_DIR / "comparison.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# RQ3: Evidence Budget Sensitivity (LongMemEval pilot-10, DeepSeek)",
        "",
        "| Method | Budget | Correct / 10 | Accuracy | `knowledge-update` (n=3) | Requests | Input Tok | Exec Cost ($) | Wall (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        ku_acc = f"{r['knowledge_update_acc']*100:.1f}%" if r["knowledge_update_acc"] is not None else "N/A"
        lines.append(
            f"| `{r['method']}` | {r['budget_label']} | {r['correct']}/{r['planned']} | "
            f"{r['accuracy']*100:.1f}% | {ku_acc} | {r['requests']} | {r['input_tokens']} | "
            f"{r['exec_cost_usd']:.5f} | {r['wall_s']:.2f} |"
        )
    md = "\n".join(lines) + "\n"
    (RUNS_DIR / "comparison.md").write_text(md, encoding="utf-8")
    return {"cells": rows, "markdown": md}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="Run only specific cell IDs (e.g. bm25-b2)")
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()

    if args.summarize_only:
        print(summarize()["markdown"], flush=True)
        return

    env = load_env_into(os.environ)
    if not env.get("DEEPSEEK_API_KEY"):
        raise SystemExit("DEEPSEEK_API_KEY not found")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    selected = CELLS
    if args.only:
        known = {c["id"] for c in CELLS}
        unknown = set(args.only) - known
        if unknown:
            raise SystemExit(f"Unknown cell IDs: {sorted(unknown)}")
        selected = [c for c in CELLS if c["id"] in args.only]

    for cell in selected:
        if "reuse_run" in cell:
            print(f"=== [{cell['id']}] reusing {cell['reuse_run']} ===", flush=True)
            continue
        cid = cell["id"]
        cfg = {
            "agent_backend": cell["agent_backend"],
            "memory_backend": cell["memory_backend"],
            "condition": f"rq3-{cid}",
            "tasks": "../../data/processed/longmemeval-s-pilot-10/public/tasks.jsonl",
            "budget": {"max_items": cell["max_items"], "max_characters": cell["max_characters"]},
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
        cfg_path = CONFIG_DIR / f"{cid}.run.json"
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        run_out = RUNS_DIR / cid
        judge_in = RUNS_DIR / f"{cid}-judge-inputs"
        judge_out = RUNS_DIR / f"{cid}-judge"
        if not run_out.exists():
            print(f"=== [{cid}] run ===", flush=True)
            run_cli(["run", "--config", str(cfg_path), "--output", str(run_out)], env)
        if not judge_in.exists():
            print(f"=== [{cid}] export-longmemeval ===", flush=True)
            run_cli(
                ["export-longmemeval", str(run_out), "--references", str(PILOT10_REFS), "--output", str(judge_in)],
                env,
            )
        if not judge_out.exists():
            print(f"=== [{cid}] judge-longmemeval ===", flush=True)
            run_cli(
                ["judge-longmemeval", str(judge_in), "--config", str(JUDGE_CFG), "--output", str(judge_out)],
                env,
            )

    if all((cell_paths(c)[1] / "summary.json").exists() for c in CELLS):
        print("\n" + summarize()["markdown"], flush=True)


if __name__ == "__main__":
    main()
