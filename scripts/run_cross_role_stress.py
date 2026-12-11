"""Run all 6 conditions on the controlled cross-role Update/No-Update paired stress suite."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.build_cross_role_stress import DEFAULT_OUT_DIR, build_suite, score_run

NLP_ENV_PATH = REPO_ROOT.parents[1] / ".env"
CONFIG_DIR = REPO_ROOT / "configs" / "stress"
RUNS_DIR = REPO_ROOT / "runs" / "stress"

CONDITIONS = [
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
        "agent_backend": "evirecall.agents.smurfs:make_smurfs_agent",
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


def main() -> None:
    env = load_env_into(os.environ)
    if not env.get("DEEPSEEK_API_KEY"):
        raise SystemExit("DEEPSEEK_API_KEY not found in environment or NLP/.env")

    tasks_path, labels_path = build_suite(DEFAULT_OUT_DIR)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    scores = []
    for cond in CONDITIONS:
        name = cond["name"]
        cfg = {
            "agent_backend": cond["agent_backend"],
            "memory_backend": cond["memory_backend"],
            "condition": f"stress-{name}",
            "tasks": "../../data/stress/cross_role_paired/public/tasks.jsonl",
            "budget": {"max_items": 2, "max_characters": 600},
            "limits": {
                "episode_timeout_s": 60,
                "run_timeout_s": 600,
                "max_calls": 80,
                "max_events_per_episode": 200,
                "max_attempts": 2,
                "retry_backoff_s": 1.0,
                "max_cost_usd": 0.5,
            },
            "repetition": 1,
            "history_mode": "independent",
        }
        cfg_path = CONFIG_DIR / f"{name}.run.json"
        cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        run_out = RUNS_DIR / name
        if not run_out.exists():
            print(f"=== [stress:{name}] running 20 paired episodes ===", flush=True)
            run_cli(["run", "--config", str(cfg_path), "--output", str(run_out)], env)
        else:
            print(f"=== [stress:{name}] exists, skipping run ===", flush=True)
        scores.append(score_run(run_out, labels_path))

    (RUNS_DIR / "comparison.json").write_text(json.dumps(scores, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = [
        "# Controlled Cross-Role Update / No-Update Stress Suite (10 pairs = 20 episodes, budget=2 items / 600 chars)",
        "",
        "> Custom controlled stress suite (distinct from official LongMemEval, STALE, and MemoryArena).",
        "",
        "| Condition | Overall | Update / Recovery | No-Update Control | Stale-Use Rate ↓ | Cross-Role Prop. ↓ | Verifier Calls | Reqs | Cost ($) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in scores:
        cost = f"{s['cost_usd']:.5f}" if s["cost_usd"] is not None else "unknown"
        lines.append(
            f"| `{s['condition']}` | {s['overall_acc']*100:.1f}% | "
            f"{s['update_correct']}/{s['update_total']} ({s['recovery_rate']*100:.1f}%) | "
            f"{s['no_update_correct']}/{s['no_update_total']} ({s['no_update_acc']*100:.1f}%) | "
            f"{s['stale_use_count']}/{s['update_total']} ({s['stale_use_rate']*100:.1f}%) | "
            f"{s['cross_role_prop_count']}/{s['update_total']} ({s['cross_role_propagation_rate']*100:.1f}%) | "
            f"{s['verifier_triggers']} | {s['requests']} | {cost} |"
        )
    report_md = "\n".join(lines) + "\n"
    (RUNS_DIR / "comparison.md").write_text(report_md, encoding="utf-8")
    print("\n" + report_md, flush=True)


if __name__ == "__main__":
    main()
