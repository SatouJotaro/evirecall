"""Paired statistics for a finished LongMemEval test-split suite (`run_formal_v4_suite.py --suite test102`).

The 102 test questions come from 61 protected groups that share history, so questions are not
independent: accuracy and difference intervals resample whole groups. The exact McNemar p-value treats
questions as independent and is therefore optimistic; it is reported next to the group-level interval.
Questions without a judge label count as incorrect and are listed per condition.

Usage: python scripts/compare_test102.py --tag test102-bohrium
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_heldout_suite import accuracy_svg, latex_table, mcnemar_exact, read_jsonl

SPLIT = REPO_ROOT / "data" / "processed" / "longmemeval-s-split"
PAIRS = (  # (condition, reference, what the difference isolates)
    ("evirecall-no-jev", "bm25-smurfs", "EviRecall memory, same agent"),
    ("evirecall-full", "evirecall-no-jev", "Jev gate"),
    ("evirecall-no-jev", "evirecall-validity-only-off", "validity signals only"),
    ("evirecall-no-jev", "evirecall-no-recovery", "raw-evidence recovery"),
    ("evirecall-no-jev", "evirecall-no-deepsearch", "DeepSearch"),
    ("bm25-smurfs", "bm25", "Smurfs agent, same memory"),
    ("evirecall-no-jev", "bm25", "memory and agent together"),
    ("evirecall-full", "bm25", "whole system against single-call BM25"),
)


def group_bootstrap(values: dict[str, float], groups: dict[str, str], reps: int = 10_000, seed: int = 0):
    """Percentile 95% interval of the question mean, resampling whole groups."""
    cells: dict[str, list[float]] = {}
    for tid, value in values.items():
        cells.setdefault(groups[tid], []).append(value)
    parts = [(sum(v), len(v)) for _, v in sorted(cells.items())]
    rng = random.Random(seed)
    means = []
    for _ in range(reps):
        draw = rng.choices(parts, k=len(parts))
        means.append(sum(s for s, _ in draw) / sum(n for _, n in draw))
    means.sort()
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", default="test102-bohrium")
    args = ap.parse_args()
    runs = REPO_ROOT / "runs" / args.tag
    refs = {r["task_id"]: r for r in read_jsonl(SPLIT / "evaluator" / "test" / "references.jsonl")}
    tid_of = {r["question_id"]: t for t, r in refs.items()}
    inventory = json.loads((REPO_ROOT / "data/processed/longmemeval-s/inventory.json").read_text(encoding="utf-8"))
    groups = {i["task_id"]: i["split_group_id"] for i in inventory["items"] if i["task_id"] in refs}
    provider = json.loads((runs / "provider.json").read_text(encoding="utf-8"))
    unit = provider.get("EVIRECALL_PRICE_CURRENCY", "USD")

    from scripts.run_formal_v4_suite import CONDITIONS

    rows: list[dict[str, Any]] = []
    scores: dict[str, dict[str, int]] = {}
    for cond in CONDITIONS:
        name = cond["name"]
        if not (runs / f"{name}-judge" / "summary.json").is_file():
            continue
        execution = json.loads((runs / name / "summary.json").read_text(encoding="utf-8"))
        labels = {tid_of[r["question_id"]]: int(r["autoeval_label"]["label"])
                  for r in read_jsonl(runs / f"{name}-judge" / "official-results.jsonl")}
        unfinished = [r["task_id"] for r in read_jsonl(runs / name / "results.jsonl")
                      if r["status"] not in ("completed", "abstained")]
        scores[name] = {t: labels.get(t, 0) for t in refs}
        calls = execution["calls"]
        finished = [c for c in read_jsonl(runs / name / "calls.jsonl") if c["event"] == "call.finished"]
        known = lambda key: sum((c.get("usage") or {}).get(key) or 0 for c in finished)
        models: dict[str, int] = {}
        for c in finished:
            if c.get("actual_model"):
                models[c["actual_model"]] = models.get(c["actual_model"], 0) + 1
        rows.append({
            "condition": name, "planned": len(refs), "correct": sum(scores[name].values()),
            "accuracy": sum(scores[name].values()) / len(refs),
            "ci95": group_bootstrap(scores[name], groups),
            "unlabelled": sorted(set(refs) - set(labels)), "failed_runs": unfinished,
            "requests": calls["requests"], "failed_calls": calls["failed_calls"],
            # List price without cache discount (billed cost depends on which condition ran first);
            # failed calls returned no usage and are only counted in failed_calls.
            "exec_cost_usd": known("uncached_cost_usd"), "billed_cost_usd": known("cost_usd"),
            "actual_models": models,
            "wall_s": round(execution["wall_ms"] / 1000, 1),
        })
    paired = []
    for name, ref, isolates in PAIRS:
        if name in scores and ref in scores:
            diff = {t: scores[name][t] - scores[ref][t] for t in refs}
            paired.append({"condition": name, "reference": ref, "isolates": isolates,
                           "delta": sum(diff.values()) / len(refs), "delta_ci95": group_bootstrap(diff, groups),
                           **mcnemar_exact([scores[name][t] for t in refs], [scores[ref][t] for t in refs])})
    types = sorted({r["question_type"] for r in refs.values()})
    per_type = {q: {n: [sum(s[t] for t in refs if refs[t]["question_type"] == q),
                        sum(r["question_type"] == q for r in refs.values())] for n, s in scores.items()}
                for q in types}
    report = {"title": f"LongMemEval_S test split ({args.tag})", "n": len(refs), "groups": len(set(groups.values())),
              "currency": unit, "provider": provider, "conditions": rows, "paired": paired, "per_type": per_type,
              "per_question": [{"task_id": t, "group": groups[t], "question_type": refs[t]["question_type"],
                                "scores": {n: s[t] for n, s in scores.items()}} for t in refs]}
    pct = lambda v: f"{100 * v:.1f}"
    num = lambda v: "unknown" if v is None else f"{v:.3f}"
    lines = [f"# {report['title']}", "",
             f"{len(refs)} questions in {report['groups']} groups; answers and judge: "
             f"`{provider.get('EVIRECALL_LLM_MODEL')}` (official prompt, not gpt-4o). "
             "Intervals resample whole groups (10k). Missing labels count as incorrect.", "",
             f"| Condition | Correct | Acc % [95% CI] | Reqs | Failed calls | No label | Uncached {unit} | Wall s |",
             "|---|---:|---|---:|---:|---:|---:|---:|"]
    lines += [f"| `{r['condition']}` | {r['correct']}/{r['planned']} | {pct(r['accuracy'])} "
              f"[{pct(r['ci95'][0])}, {pct(r['ci95'][1])}] | {r['requests']} | {r['failed_calls']} | "
              f"{len(r['unlabelled'])} | {num(r['exec_cost_usd'])} | {r['wall_s']} |" for r in rows]
    lines += ["", "| Condition | vs | Isolates | Diff pp [95% CI] | Wins / losses | McNemar p |", "|---|---|---|---|---:|---:|"]
    lines += [f"| `{p['condition']}` | `{p['reference']}` | {p['isolates']} | {100 * p['delta']:+.1f} "
              f"[{100 * p['delta_ci95'][0]:+.1f}, {100 * p['delta_ci95'][1]:+.1f}] | {p['wins']} / {p['losses']} | "
              f"{p['p_value']:.3f} |" for p in paired]
    lines += ["", "| Type | " + " | ".join(f"`{n}`" for n in scores) + " |", "|---|" + "---:|" * len(scores)]
    lines += [f"| {q} | " + " | ".join(f"{c}/{n}" for c, n in (per_type[q][s] for s in scores)) + " |" for q in types]
    (runs / "comparison.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (runs / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (runs / "comparison.tex").write_text(latex_table(report), encoding="utf-8")
    (runs / "fig_accuracy.svg").write_text(accuracy_svg(report), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
