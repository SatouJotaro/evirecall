"""Frozen held-out LongMemEval comparison with agent-matched controls and paired statistics.

Why this exists (see docs/review-wp1.md): every pilot-10 condition was developed and compared on the
same 10 dev questions, and the EviRecall conditions used the multi-role Smurfs agent while the
baselines used the single-call DeepSeek agent. This suite:

* runs on the held-out test split (default: one seeded query per protected test group, n=61,
  built with `prepare-pilot --part test`), which no method was tuned on;
* adds agent-matched controls (`bm25-smurfs`, `tiered-smurfs`) so memory and agent effects separate,
  and a clean `evirecall-validity-only-off` ablation (pipeline kept, validity signals removed);
* runs every condition from the same git commit (recorded in the run snapshot);
* reports per-condition accuracy with group-level bootstrap 95% CIs, and paired exact McNemar tests
  against `bm25-smurfs` (memory effect) and `bm25` (memory+agent effect).

Usage (credentials come from the environment or a git-ignored `.env` in the repo root):

    python scripts/run_heldout_suite.py --check            # offline: configs + preflight only
    python scripts/run_heldout_suite.py                    # run all core conditions + judge
    python scripts/run_heldout_suite.py --only bm25 evirecall
    python scripts/run_heldout_suite.py --with-jev         # also run the TypeSafe Jev variant
    python scripts/run_heldout_suite.py --summarize-only

Existing run/judge directories are reused, so an interrupted suite resumes where it stopped.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import random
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
    {"name": "tiered-smurfs", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_tiered_summary_memory"},
    {"name": "evirecall", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_evirecall_memory"},
    {"name": "evirecall-no-validity", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_evirecall_no_validity_memory"},
    {"name": "evirecall-validity-only-off", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_evirecall_validity_only_off_memory"},
    {"name": "evirecall-no-recovery", "agent": "evirecall.agents.smurfs:make_smurfs_agent",
     "memory": "evirecall.memory.tiered:make_evirecall_no_recovery_memory"},
]
JEV_CONDITION = {"name": "evirecall-jev", "agent": "evirecall.agents.smurfs:make_smurfs_jev_agent",
                 "memory": "evirecall.memory.tiered:make_evirecall_memory"}
REFERENCE_CONDITIONS = ("bm25-smurfs", "bm25")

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


def write_configs(conditions, tasks_dir: Path, config_dir: Path, n: int, budget: dict[str, int],
                  env: dict[str, str] | None = None):
    env = env or {}
    cap_scale = 7.0 if env.get("EVIRECALL_PRICE_CURRENCY", "USD").upper() == "CNY" else 1.0
    config_dir.mkdir(parents=True, exist_ok=True)
    rel_tasks = os.path.relpath(tasks_dir / "public" / "tasks.jsonl", config_dir).replace(os.sep, "/")
    rel_vendor = os.path.relpath(REPO_ROOT / "vendor" / "longmemeval", config_dir).replace(os.sep, "/")
    paths = {}
    for cond in conditions:
        cfg = {
            "agent_backend": cond["agent"],
            "memory_backend": cond["memory"],
            "condition": f"{config_dir.name}-{cond['name']}",
            "tasks": rel_tasks,
            "budget": budget,
            "limits": {
                "episode_timeout_s": 180,
                "run_timeout_s": max(1800, 90 * n),
                # Smurfs uses up to ~5 calls/question (answer, deepsearch, verify, recovery, jev).
                "max_calls": 8 * n,
                "max_events_per_episode": 1000,
                "max_attempts": 2,
                "retry_backoff_s": 1.0,
                # Cap in the pricing currency (prices are declared per run via EVIRECALL_* env).
                "max_cost_usd": round(cap_scale * max(0.5, 0.03 * n), 2),
            },
            "repetition": 1,
            "history_mode": "independent",
        }
        path = config_dir / f"{cond['name']}.run.json"
        path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        paths[cond["name"]] = path
    # The judge uses the same provider as the answer roles unless EVIRECALL_JUDGE_* overrides it.
    judge = {
        "endpoint": env.get("EVIRECALL_JUDGE_ENDPOINT") or env.get("EVIRECALL_LLM_ENDPOINT")
        or "https://api.deepseek.com/v1/chat/completions",
        "api_key_env": env.get("EVIRECALL_JUDGE_API_KEY_ENV") or env.get("EVIRECALL_LLM_API_KEY_ENV")
        or "DEEPSEEK_API_KEY",
        "model": env.get("EVIRECALL_JUDGE_MODEL") or env.get("EVIRECALL_LLM_MODEL") or "deepseek-chat",
        "official_source_dir": rel_vendor,
        "request_timeout_s": 45,
        "pricing": {"source": env.get("EVIRECALL_PRICING_SOURCE", PRICING_ENV["EVIRECALL_PRICING_SOURCE"]),
                    "input_usd_per_million": float(env.get("EVIRECALL_INPUT_USD_PER_M", "0.28")),
                    "output_usd_per_million": float(env.get("EVIRECALL_OUTPUT_USD_PER_M", "0.42"))},
        "limits": {"episode_timeout_s": 60, "run_timeout_s": max(900, 30 * n), "max_calls": 2 * n,
                   "max_events_per_episode": 1000, "max_attempts": 1, "retry_backoff_s": 0.5,
                   "max_cost_usd": round(cap_scale * max(0.2, 0.004 * n), 3)},
    }
    judge_path = config_dir / "judge.json"
    judge_path.write_text(json.dumps(judge, indent=2) + "\n", encoding="utf-8")
    return paths, judge_path


def run_cli(args: list[str], env: dict[str, str]) -> str:
    proc = subprocess.run([sys.executable, "-m", "evirecall", *args], cwd=REPO_ROOT, env=env,
                          text=True, encoding="utf-8", capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(args)}\n"
                           f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return proc.stdout


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


# ---------------------------------------------------------------- statistics (stdlib only)

def bootstrap_ci(values: list[int], *, reps: int = 10000, seed: int = 0) -> tuple[float, float]:
    """Percentile 95% CI of the mean; items are independent protected groups (one query each)."""
    if not values:
        return (math.nan, math.nan)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(reps))
    return (means[int(0.025 * reps)], means[int(0.975 * reps) - 1])


def paired_bootstrap_ci(a: list[int], b: list[int], *, reps: int = 10000, seed: int = 0):
    diffs = [x - y for x, y in zip(a, b)]
    return bootstrap_ci(diffs, reps=reps, seed=seed)


def mcnemar_exact(a: list[int], b: list[int]) -> dict[str, Any]:
    """Two-sided exact McNemar test on discordant pairs (a correct & b wrong vs the reverse)."""
    win = sum(1 for x, y in zip(a, b) if x and not y)
    loss = sum(1 for x, y in zip(a, b) if y and not x)
    m = win + loss
    if m == 0:
        return {"wins": 0, "losses": 0, "p_value": 1.0}
    k = min(win, loss)
    tail = sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m
    return {"wins": win, "losses": loss, "p_value": min(1.0, 2 * tail)}


# ---------------------------------------------------------------- summary

def summarize(conditions, runs_dir: Path, refs_path: Path, title: str, currency: str = "USD") -> dict[str, Any]:
    refs = {r["task_id"]: r for r in read_jsonl(refs_path)}
    qid_to_tid = {r["question_id"]: tid for tid, r in refs.items()}
    task_ids = list(refs)
    scores: dict[str, dict[str, int]] = {}
    rows = []
    for cond in conditions:
        name = cond["name"]
        judge_dir = runs_dir / f"{name}-judge"
        if not (judge_dir / "summary.json").exists():
            continue
        exec_summary = json.loads((runs_dir / name / "summary.json").read_text(encoding="utf-8"))
        judge_summary = json.loads((judge_dir / "summary.json").read_text(encoding="utf-8"))
        labels = {qid_to_tid.get(item["question_id"], item["question_id"]):
                  int(bool(item.get("autoeval_label", {}).get("label")))
                  for item in read_jsonl(judge_dir / "official-results.jsonl")}
        # Unjudged / failed tasks count as incorrect in the end-to-end denominator.
        scores[name] = {tid: labels.get(tid, 0) for tid in task_ids}
        vec = [scores[name][t] for t in task_ids]
        lo, hi = bootstrap_ci(vec)
        calls = exec_summary["calls"]
        rows.append({
            "condition": name, "agent": cond["agent"], "memory": cond["memory"],
            "planned": exec_summary["counts"]["planned"],
            "completed": exec_summary["counts"]["completed"],
            "judged": len(labels), "correct": sum(vec), "accuracy": sum(vec) / len(vec),
            "ci95": [lo, hi],
            "requests": calls["requests"], "input_tokens": calls["input_tokens"],
            "output_tokens": calls["output_tokens"], "exec_cost_usd": calls["cost_usd"],
            "judge_cost_usd": judge_summary["usage"]["cost_usd"],
            "wall_s": round(exec_summary["wall_ms"] / 1000.0, 1),
        })
    by_type: dict[str, dict[str, list[int]]] = {}
    for tid in task_ids:
        qtype = refs[tid].get("question_type", "unknown")
        for name, sc in scores.items():
            by_type.setdefault(qtype, {}).setdefault(name, []).append(sc[tid])
    paired = []
    for ref in REFERENCE_CONDITIONS:
        if ref not in scores:
            continue
        base = [scores[ref][t] for t in task_ids]
        for name, sc in scores.items():
            if name == ref:
                continue
            vec = [sc[t] for t in task_ids]
            lo, hi = paired_bootstrap_ci(vec, base)
            paired.append({"condition": name, "reference": ref,
                           "delta": (sum(vec) - sum(base)) / len(task_ids), "delta_ci95": [lo, hi],
                           **mcnemar_exact(vec, base)})
    report = {"title": title, "n": len(task_ids), "currency": currency, "conditions": rows, "paired": paired,
              "per_type": {k: {n: [sum(v), len(v)] for n, v in d.items()} for k, d in by_type.items()},
              "per_question": [{"task_id": t, "question_type": refs[t].get("question_type"),
                                "scores": {n: sc[t] for n, sc in scores.items()}} for t in task_ids]}
    (runs_dir / "comparison.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    pct = lambda x: f"{100 * x:.1f}"
    lines = [f"# {title}", "",
             f"n = {len(task_ids)} questions (one per protected held-out group). Unjudged or failed tasks "
             "count as incorrect. Judge: the answer API model with the official LongMemEval prompt (protocol variant, "
             "not gpt-4o). 95% CIs: percentile bootstrap over questions (10k reps).", "",
             f"| Condition | Agent | Correct | Acc % [95% CI] | Reqs | In tok | Out tok | Exec {currency} | Wall s |",
             "|---|---|---:|---|---:|---:|---:|---:|---:|"]
    for r in rows:
        agent = r["agent"].rsplit(":", 1)[-1].replace("make_", "").replace("_agent", "")
        cost = f"{r['exec_cost_usd']:.4f}" if r["exec_cost_usd"] is not None else "unknown"
        lines.append(f"| `{r['condition']}` | {agent} | {r['correct']}/{r['planned']} | "
                     f"{pct(r['accuracy'])} [{pct(r['ci95'][0])}, {pct(r['ci95'][1])}] | {r['requests']} | "
                     f"{r['input_tokens']} | {r['output_tokens']} | {cost} | {r['wall_s']} |")
    if paired:
        lines += ["", "## Paired comparisons", "",
                  "| Condition | vs | Δ acc (pp) [95% CI] | wins / losses | exact McNemar p |",
                  "|---|---|---|---:|---:|"]
        for p in paired:
            lines.append(f"| `{p['condition']}` | `{p['reference']}` | {100 * p['delta']:+.1f} "
                         f"[{100 * p['delta_ci95'][0]:+.1f}, {100 * p['delta_ci95'][1]:+.1f}] | "
                         f"{p['wins']} / {p['losses']} | {p['p_value']:.3f} |")
    names = [r["condition"] for r in rows]
    lines += ["", "## Per question type (correct / n)", "",
              "| Type | " + " | ".join(f"`{n}`" for n in names) + " |",
              "|---|" + "---:|" * len(names)]
    for qtype, d in sorted(by_type.items()):
        lines.append(f"| {qtype} | " + " | ".join(f"{sum(d[n])}/{len(d[n])}" for n in names) + " |")
    (runs_dir / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (runs_dir / "comparison.tex").write_text(latex_table(report), encoding="utf-8")
    (runs_dir / "fig_heldout_accuracy.svg").write_text(accuracy_svg(report), encoding="utf-8")
    return report


def accuracy_svg(report: dict[str, Any]) -> str:
    """Static poster/report figure: horizontal accuracy bars with 95% CI whiskers (one series)."""
    rows = report["conditions"]
    bar, gap, left, right, top = 18, 10, 170, 60, 40
    plot_w = 300
    height = top + len(rows) * (bar + gap) + 52
    width = left + plot_w + right
    x = lambda v: left + v * plot_w
    ink, ink2, grid, fill = "#191919", "#666666", "#e5e5e5", "#257de0"
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" font-family="Helvetica, Arial, sans-serif">',
           f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
           f'<text x="{left}" y="18" font-size="13" fill="{ink}">Held-out accuracy (n={report["n"]}), '
           f'95% bootstrap CI</text>']
    for t in (0, 0.25, 0.5, 0.75, 1.0):
        out.append(f'<line x1="{x(t):.1f}" y1="{top - 6}" x2="{x(t):.1f}" y2="{height - 46}" stroke="{grid}"/>')
        out.append(f'<text x="{x(t):.1f}" y="{height - 32}" font-size="10" fill="{ink2}" '
                   f'text-anchor="middle">{int(t * 100)}%</text>')
    for i, r in enumerate(rows):
        y = top + i * (bar + gap)
        w = max(0.0, r["accuracy"] * plot_w - 2)
        out.append(f'<text x="{left - 8}" y="{y + bar * 0.7:.1f}" font-size="11" fill="{ink}" '
                   f'text-anchor="end">{r["condition"]}</text>')
        out.append(f'<path d="M{left},{y} h{w:.1f} a4,4 0 0 1 4,4 v{bar - 8} a4,4 0 0 1 -4,4 h{-w:.1f} z" '
                   f'fill="{fill}"><title>{r["condition"]}: {r["correct"]}/{r["planned"]}</title></path>')
        lo, hi = r["ci95"]
        cy = y + bar / 2
        out.append(f'<path d="M{x(lo):.1f},{cy} H{x(hi):.1f} M{x(lo):.1f},{cy - 4} v8 M{x(hi):.1f},{cy - 4} v8" '
                   f'stroke="{ink}" stroke-width="1.5" fill="none"/>')
        out.append(f'<text x="{x(hi) + 6:.1f}" y="{cy + 4:.1f}" font-size="10" fill="{ink2}">'
                   f'{100 * r["accuracy"]:.0f}%</text>')
    out.append(f'<text x="8" y="{height - 16}" font-size="9" fill="{ink2}">Judge: answer API model, official '
               'LongMemEval prompt (protocol variant, not gpt-4o).</text>')
    out.append(f'<text x="8" y="{height - 4}" font-size="9" fill="{ink2}">Failed or unjudged questions count '
               'as incorrect.</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def latex_table(report: dict[str, Any]) -> str:
    """Booktabs table for the report: accuracy with CI, paired delta vs bm25-smurfs, requests, cost."""
    vs = {p["condition"]: p for p in report["paired"] if p["reference"] == "bm25-smurfs"}
    esc = lambda s: s.replace("_", r"\_")
    out = [r"\begin{tabular}{lrrrr}", r"\toprule",
           r"Condition & Acc.\ \% [95\% CI] & $\Delta$ vs BM25+S (p) & Req./q & " + report.get("currency", "USD") + r"/q \\", r"\midrule"]
    for r in report["conditions"]:
        n = r["planned"] or 1
        p = vs.get(r["condition"])
        delta = f"{100 * p['delta']:+.1f} ({p['p_value']:.2f})" if p else "--"
        cost = f"{r['exec_cost_usd'] / n:.5f}" if r["exec_cost_usd"] is not None else "unk."
        out.append(f"{esc(r['condition'])} & {100 * r['accuracy']:.1f} "
                   f"[{100 * r['ci95'][0]:.1f}, {100 * r['ci95'][1]:.1f}] & {delta} & "
                   f"{r['requests'] / n:.2f} & {cost} \\\\")
    out += [r"\bottomrule", r"\end{tabular}", ""]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tasks", type=Path, default=REPO_ROOT / "data/processed/longmemeval-s-heldout-61")
    ap.add_argument("--name", default="heldout61", help="Config/run directory name")
    ap.add_argument("--max-items", type=int, default=8)
    ap.add_argument("--max-characters", type=int, default=8000)
    ap.add_argument("--only", nargs="+")
    ap.add_argument("--with-jev", action="store_true")
    ap.add_argument("--check", action="store_true", help="Write configs and run offline preflight only")
    ap.add_argument("--summarize-only", action="store_true")
    args = ap.parse_args()

    tasks_dir = args.tasks.resolve()
    manifest = json.loads((tasks_dir / "manifest.json").read_text(encoding="utf-8"))
    n = int(manifest["task_count"])
    conditions = CORE_CONDITIONS + ([JEV_CONDITION] if args.with_jev else [])
    if args.only:
        known = {c["name"] for c in CORE_CONDITIONS + [JEV_CONDITION]}
        if set(args.only) - known:
            raise SystemExit(f"Unknown conditions: {sorted(set(args.only) - known)}")
        conditions = [c for c in CORE_CONDITIONS + [JEV_CONDITION] if c["name"] in args.only]
    config_dir = REPO_ROOT / "configs" / args.name
    runs_dir = REPO_ROOT / "runs" / args.name
    refs_path = tasks_dir / "evaluator" / "references.jsonl"
    title = (f"Held-out LongMemEval_S comparison ({manifest.get('split_part', '?')} split, n={n}, "
             f"budget {args.max_items} items / {args.max_characters} chars)")

    if args.summarize_only:
        summarize(CORE_CONDITIONS + [JEV_CONDITION], runs_dir, refs_path, title,
                  load_env(os.environ).get("EVIRECALL_PRICE_CURRENCY", "USD"))
        print((runs_dir / "comparison.md").read_text(encoding="utf-8"))
        return

    env = load_env(os.environ)
    budget = {"max_items": args.max_items, "max_characters": args.max_characters}
    run_cfgs, judge_cfg = write_configs(conditions, tasks_dir, config_dir, n, budget, env)
    for cond in conditions:
        print(f"=== [{cond['name']}] preflight", flush=True)
        run_cli(["preflight", "--config", str(run_cfgs[cond["name"]])], env)
    if args.check:
        print(f"Offline check OK: {len(conditions)} conditions, n={n}; configs in {config_dir}")
        return
    llm_key_env = env.get("EVIRECALL_LLM_API_KEY_ENV") or "DEEPSEEK_API_KEY"
    missing = [k for k in (llm_key_env,) + (("JEV_API_KEY",) if args.with_jev else ())
               if not env.get(k) and not (k == "JEV_API_KEY" and env.get("TYPESAFE_API_KEY"))]
    if missing:
        raise SystemExit(f"Missing credentials {missing}: set them in the environment or {ENV_PATHS[0]}")

    runs_dir.mkdir(parents=True, exist_ok=True)
    failures = []
    for cond in conditions:
        name = cond["name"]
        run_out, judge_in, judge_out = runs_dir / name, runs_dir / f"{name}-judge-inputs", runs_dir / f"{name}-judge"
        try:
            if not run_out.exists():
                print(f"=== [{name}] run ({n} questions)", flush=True)
                run_cli(["run", "--config", str(run_cfgs[name]), "--output", str(run_out)], env)
            if not judge_in.exists():
                run_cli(["export-longmemeval", str(run_out), "--references", str(refs_path),
                         "--output", str(judge_in)], env)
            if not judge_out.exists():
                print(f"=== [{name}] judge", flush=True)
                run_cli(["judge-longmemeval", str(judge_in), "--config", str(judge_cfg),
                         "--output", str(judge_out)], env)
        except RuntimeError as exc:  # keep going; failed conditions are reported, not hidden
            failures.append(name)
            print(f"!!! [{name}] failed:\n{exc}", flush=True)
    summarize(conditions, runs_dir, refs_path, title, env.get("EVIRECALL_PRICE_CURRENCY", "USD"))
    print((runs_dir / "comparison.md").read_text(encoding="utf-8"))
    if failures:
        raise SystemExit(f"Failed conditions: {failures}")


if __name__ == "__main__":
    main()
