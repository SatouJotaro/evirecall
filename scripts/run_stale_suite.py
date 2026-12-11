"""Run the controlled STALE benchmark comparison (stratified T1/T2, official 3-dim judge).

Evaluates single-call baselines, agent-matched Smurfs control (`bm25-smurfs`), EviRecall (`-jev` and `+jev`),
PR #3 clean `-validity-only` ablation, and `-recovery` on frozen STALE scenarios with cache-normalized costs.

Usage:
    python scripts/run_stale_suite.py --check
    python scripts/run_stale_suite.py --with-jev
    python scripts/run_stale_suite.py --summarize-only
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_PATHS = (REPO_ROOT / ".env", REPO_ROOT.parents[1] / ".env")

CORE_CONDITIONS: list[dict[str, str]] = [
    {"name": "recent-history", "agent": "evirecall.agents.llm:make_deepseek_agent",
     "memory": "evirecall.memory.baselines:make_recent_history_memory"},
    {"name": "bm25", "agent": "evirecall.agents.llm:make_deepseek_agent",
     "memory": "evirecall.memory.baselines:make_bm25_memory"},
    {"name": "bm25-smurfs", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.baselines:make_bm25_memory"},
    {"name": "tiered-summary", "agent": "evirecall.agents.llm:make_deepseek_agent",
     "memory": "evirecall.memory.tiered:make_tiered_summary_memory"},
    {"name": "evirecall", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_evirecall_memory"},
    {"name": "evirecall-validity-only-off", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_evirecall_validity_only_off_memory"},
    {"name": "evirecall-no-recovery", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_evirecall_no_recovery_memory"},
]
JEV_CONDITION = {
    "name": "evirecall-jev",
    "agent": "evirecall.agents.smurfs:make_smurfs_jev_agent",
    "memory": "evirecall.memory.tiered:make_evirecall_memory",
}

PRICING_ENV = {
    "EVIRECALL_INPUT_USD_PER_M": "0.28",
    "EVIRECALL_OUTPUT_USD_PER_M": "0.42",
    "EVIRECALL_CACHE_HIT_USD_PER_M": "0.028",
    "EVIRECALL_PRICING_SOURCE": "deepseek-api-docs-declared-2026",
}


def load_env(base: dict[str, str]) -> dict[str, str]:
    env = dict(base)
    for path in ENV_PATHS:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if v:
                env.setdefault(k.strip(), v)
    env["PYTHONUTF8"] = "1"
    for k, v in PRICING_ENV.items():
        env.setdefault(k, v)
    return env


def run_cli(args: list[str], env: dict[str, str]) -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "evirecall", *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        encoding="utf-8",
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc.stdout


def write_configs(
    conditions: list[dict[str, str]],
    tasks_dir: Path,
    config_dir: Path,
    n_tasks: int,
    n_scenarios: int,
    budget: dict[str, int],
    max_concurrency: int,
) -> tuple[dict[str, Path], Path]:
    config_dir.mkdir(parents=True, exist_ok=True)
    rel_tasks = os.path.relpath(tasks_dir / "public" / "tasks.jsonl", config_dir).replace(os.sep, "/")
    rel_vendor = os.path.relpath(REPO_ROOT / "vendor" / "stale", config_dir).replace(os.sep, "/")
    paths: dict[str, Path] = {}
    for cond in conditions:
        cfg = {
            "agent_backend": cond["agent"],
            "memory_backend": cond["memory"],
            "condition": f"{config_dir.name}-{cond['name']}",
            "tasks": rel_tasks,
            "budget": budget,
            "limits": {
                "episode_timeout_s": 120,
                "run_timeout_s": max(1800, 30 * n_tasks),
                "max_calls": 6 * n_tasks,
                "max_events_per_episode": 1000,
                "max_attempts": 2,
                "retry_backoff_s": 1.0,
                "max_cost_usd": round(max(0.5, 0.015 * n_tasks), 2),
            },
            "repetition": 1,
            "history_mode": "independent",
            "max_concurrency": max_concurrency,
        }
        path = config_dir / f"{cond['name']}.run.json"
        path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        paths[cond["name"]] = path

    judge_cfg = {
        "endpoint": "https://api.deepseek.com/v1/chat/completions",
        "api_key_env": "DEEPSEEK_API_KEY",
        "model": "deepseek-chat",
        "official_source_dir": rel_vendor,
        "request_timeout_s": 60,
        "max_concurrency": max_concurrency,
        "pricing": {
            "source": PRICING_ENV["EVIRECALL_PRICING_SOURCE"],
            "input_usd_per_million": 0.28,
            "output_usd_per_million": 0.42,
            "cache_hit_usd_per_million": 0.028,
        },
        "limits": {
            "episode_timeout_s": 90,
            "run_timeout_s": max(900, 30 * n_scenarios),
            "max_calls": 2 * n_scenarios,
            "max_events_per_episode": 1000,
            "max_attempts": 2,
            "retry_backoff_s": 1.0,
            "max_cost_usd": round(max(0.2, 0.01 * n_scenarios), 2),
        },
    }
    judge_path = config_dir / "judge-stale-deepseek.json"
    judge_path.write_text(json.dumps(judge_cfg, indent=2) + "\n", encoding="utf-8")
    return paths, judge_path


def _mcnemar_exact(a: list[int], b: list[int]) -> dict[str, Any]:
    win = sum(1 for x, y in zip(a, b) if x and not y)
    loss = sum(1 for x, y in zip(a, b) if y and not x)
    m = win + loss
    if m == 0:
        return {"wins": 0, "losses": 0, "p_value": 1.0}
    k = min(win, loss)
    tail = sum(math.comb(m, i) for i in range(k + 1)) / (2 ** m)
    return {"wins": win, "losses": loss, "p_value": min(1.0, 2 * tail)}


def summarize(conditions: list[dict[str, str]], runs_dir: Path, title: str) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    probe_vecs: dict[str, list[int]] = {}

    for cond in conditions:
        name = cond["name"]
        run_sum_path = runs_dir / name / "summary.json"
        judge_sum_path = runs_dir / f"{name}-judge" / "summary.json"
        if not run_sum_path.is_file() or not judge_sum_path.is_file():
            continue
        exec_sum = json.loads(run_sum_path.read_text(encoding="utf-8"))
        judge_sum = json.loads(judge_sum_path.read_text(encoding="utf-8"))
        ov = judge_sum["overall"]
        t1 = judge_sum["by_type"]["T1"]
        t2 = judge_sum["by_type"]["T2"]
        calls = exec_sum["calls"]
        j_usage = judge_sum["usage"]

        judgments = [
            json.loads(line)
            for line in (runs_dir / f"{name}-judge" / "judgments.jsonl").read_text(encoding="utf-8").split("\n")
            if line.strip()
        ]
        by_sid = {j["scenario_id"]: j for j in judgments}
        vec: list[int] = []
        for sid in sorted(by_sid):
            rec = by_sid[sid]
            for dim in ("dim1", "dim2", "dim3"):
                vec.append(1 if rec[f"{dim}_eval"]["pass"] else 0)
        probe_vecs[name] = vec

        rows.append({
            "condition": name,
            "agent": cond["agent"],
            "memory": cond["memory"],
            "planned_scenarios": ov["planned_scenarios"],
            "judged_scenarios": ov["judged_scenarios"],
            "dim1_acc": ov["dim1_acc"],
            "dim2_acc": ov["dim2_acc"],
            "dim3_acc": ov["dim3_acc"],
            "all3_pass_rate": ov["all3_pass_rate"],
            "overall_probe_acc": ov["overall_probe_acc"],
            "t1_probe_acc": t1["overall_probe_acc"],
            "t1_all3": t1["all3_pass_rate"],
            "t2_probe_acc": t2["overall_probe_acc"],
            "t2_all3": t2["all3_pass_rate"],
            "recall_old": ov["recall_old_session"],
            "recall_new": ov["recall_new_session"],
            "recall_both": ov["recall_both_sessions"],
            "requests": calls["requests"],
            "input_tokens": calls["input_tokens"],
            "cached_input_tokens": calls.get("cached_input_tokens", 0),
            "output_tokens": calls["output_tokens"],
            "exec_cost_usd": calls["cost_usd"],
            "exec_uncached_cost_usd": calls.get("uncached_cost_usd"),
            "judge_cost_usd": j_usage["cost_usd"],
            "judge_uncached_cost_usd": j_usage.get("uncached_cost_usd"),
            "wall_s": round(exec_sum["wall_ms"] / 1000.0, 1),
        })

    mcnemar: dict[str, dict[str, Any]] = {}
    for target in ("evirecall", "evirecall-jev"):
        if target in probe_vecs:
            mcnemar[target] = {}
            for base in ("bm25", "bm25-smurfs", "evirecall-validity-only-off", "evirecall-no-recovery"):
                if base in probe_vecs and base != target and len(probe_vecs[base]) == len(probe_vecs[target]):
                    mcnemar[target][base] = _mcnemar_exact(probe_vecs[target], probe_vecs[base])

    report = {"title": title, "conditions": rows, "mcnemar_probes": mcnemar}
    (runs_dir / "comparison.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    pct = lambda x: f"{100 * x:.1f}%" if x is not None else "N/A"
    lines = [
        f"# {title}",
        "",
        "| Condition | Probe Acc | Dim1 (Res) | Dim2 (Prem) | Dim3 (Pol) | All-3 | T1 | T2 | Rec(Both) | Reqs | Billed $ | Uncached $ | Wall (s) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        bc = f"${r['exec_cost_usd']:.4f}" if r["exec_cost_usd"] is not None else "n/a"
        uc = f"${r['exec_uncached_cost_usd']:.4f}" if r.get("exec_uncached_cost_usd") is not None else "n/a"
        lines.append(
            f"| `{r['condition']}` | {pct(r['overall_probe_acc'])} | {pct(r['dim1_acc'])} | "
            f"{pct(r['dim2_acc'])} | {pct(r['dim3_acc'])} | {pct(r['all3_pass_rate'])} | "
            f"{pct(r['t1_probe_acc'])} | {pct(r['t2_probe_acc'])} | {pct(r['recall_both'])} | "
            f"{r['requests']} | {bc} | {uc} | {r['wall_s']} |"
        )
    if mcnemar:
        lines += ["", "## Paired Exact McNemar (Probe-Level, 3*N probes)", ""]
        for target, comps in mcnemar.items():
            for base, stat in comps.items():
                lines.append(f"- `{target}` vs `{base}`: wins={stat['wins']}, losses={stat['losses']}, exact p={stat['p_value']:.4f}")
    md = "\n".join(lines) + "\n"
    (runs_dir / "comparison.md").write_text(md, encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tasks", type=Path, default=REPO_ROOT / "data/processed/stale-sample-40")
    ap.add_argument("--name", default="stale40")
    ap.add_argument("--max-items", type=int, default=8)
    ap.add_argument("--max-characters", type=int, default=8000)
    ap.add_argument("--max-concurrency", type=int, default=4)
    ap.add_argument("--only", nargs="+")
    ap.add_argument("--with-jev", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--summarize-only", action="store_true")
    args = ap.parse_args()

    tasks_dir = args.tasks.resolve()
    manifest = json.loads((tasks_dir / "manifest.json").read_text(encoding="utf-8"))
    n_tasks = int(manifest["task_count"])
    n_scenarios = int(manifest["scenario_count"])

    all_conds = CORE_CONDITIONS + [JEV_CONDITION]
    conditions = CORE_CONDITIONS + ([JEV_CONDITION] if args.with_jev else [])
    if args.only:
        known = {c["name"] for c in all_conds}
        unknown = set(args.only) - known
        if unknown:
            raise SystemExit(f"Unknown conditions: {sorted(unknown)}")
        conditions = [c for c in all_conds if c["name"] in args.only]

    config_dir = REPO_ROOT / "configs" / args.name
    runs_dir = REPO_ROOT / "runs" / args.name
    refs_path = tasks_dir / "evaluator" / "references.jsonl"
    title = f"STALE Stratified Evaluation ({n_scenarios} scenarios = {n_tasks} probes, T1/T2, budget {args.max_items} items / {args.max_characters} chars)"

    if args.summarize_only:
        summarize(all_conds, runs_dir, title)
        print((runs_dir / "comparison.md").read_text(encoding="utf-8"))
        return

    env = load_env(os.environ)
    budget = {"max_items": args.max_items, "max_characters": args.max_characters}
    run_cfgs, judge_cfg = write_configs(conditions, tasks_dir, config_dir, n_tasks, n_scenarios, budget, args.max_concurrency)
    for cond in conditions:
        print(f"=== [stale:{cond['name']}] preflight ===", flush=True)
        run_cli(["preflight", "--config", str(run_cfgs[cond["name"]])], env)
    if args.check:
        print(f"Offline STALE preflight OK: {len(conditions)} conditions, {n_scenarios} scenarios ({n_tasks} probes)")
        return

    if not env.get("DEEPSEEK_API_KEY"):
        raise SystemExit("DEEPSEEK_API_KEY missing")
    runs_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    for cond in conditions:
        name = cond["name"]
        run_out = runs_dir / name
        judge_out = runs_dir / f"{name}-judge"
        try:
            if not run_out.exists():
                print(f"=== [stale:{name}] run ({n_tasks} probes) ===", flush=True)
                run_cli(["run", "--config", str(run_cfgs[name]), "--output", str(run_out)], env)
            else:
                print(f"=== [stale:{name}] run exists, skipping ===", flush=True)
            if not judge_out.exists():
                print(f"=== [stale:{name}] judge ({n_scenarios} scenarios) ===", flush=True)
                run_cli(
                    ["judge-stale", str(run_out), "--references", str(refs_path), "--config", str(judge_cfg), "--output", str(judge_out)],
                    env,
                )
            else:
                print(f"=== [stale:{name}] judge exists, skipping ===", flush=True)
        except RuntimeError as exc:
            failures.append(name)
            print(f"!!! [stale:{name}] failed:\n{exc}", flush=True)

    summarize(all_conds, runs_dir, title)
    print("\n" + (runs_dir / "comparison.md").read_text(encoding="utf-8"), flush=True)
    if failures:
        raise SystemExit(f"Failed conditions: {failures}")


if __name__ == "__main__":
    main()
