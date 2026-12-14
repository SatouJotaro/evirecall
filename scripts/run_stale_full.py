"""Run all 400 STALE scenarios in balanced shards and pool the results.

One full run per condition would need about 6 GB of per-episode stores. Each shard holds complete
scenarios (both conflict types), runs every condition through `run_stale_suite.py`, and then drops the
intermediate stores, which can be rebuilt from the prepared tasks. Finished shards are skipped, so the
script can be restarted. A condition with infrastructure failures is moved to `_discarded/` and rerun as a
whole, at most twice per pass; answers are never inspected to decide that.

Usage:
    python scripts/run_stale_full.py --prepare
    python scripts/run_stale_full.py
    python scripts/run_stale_full.py --summarize-only
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_heldout_suite import mcnemar_exact, read_jsonl
from scripts.run_stale_suite import CORE_CONDITIONS, JEV_CONDITION

FULL = REPO_ROOT / "data" / "processed" / "stale-full"
SHARDS = REPO_ROOT / "data" / "processed" / "stale-full-shards"
RUNS = REPO_ROOT / "runs" / "stale400"
CONDITIONS = [c["name"] for c in CORE_CONDITIONS + [JEV_CONDITION]]
DIMS = ("dim1", "dim2", "dim3")
PAIRS = (
    ("evirecall", "bm25-smurfs", "EviRecall memory, same agent"),
    ("evirecall-jev", "evirecall", "Jev gate"),
    ("evirecall", "evirecall-validity-only-off", "validity signals only"),
    ("evirecall", "evirecall-no-recovery", "raw-evidence recovery"),
    ("bm25-smurfs", "bm25", "Smurfs agent, same memory"),
    ("evirecall", "bm25", "memory and agent together"),
)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare(shards: int) -> None:
    """Split the prepared dataset; scenario k of each conflict type goes to shard k mod `shards`."""
    if SHARDS.exists():
        raise SystemExit(f"{SHARDS} already exists")
    source = json.loads((FULL / "manifest.json").read_text(encoding="utf-8"))
    refs = read_jsonl(FULL / "evaluator" / "references.jsonl")
    shard_of: dict[str, int] = {}
    for ctype in ("T1", "T2"):
        for k, ref in enumerate(r for r in refs if r["conflict_type"] == ctype):
            shard_of[ref["scenario_id"]] = k % shards
    dirs = [SHARDS / f"s{i:02d}" for i in range(shards)]
    for d in dirs:
        (d / "public").mkdir(parents=True)
        (d / "evaluator").mkdir()
    counts = [0] * shards
    handles = [(d / "public" / "tasks.jsonl").open("w", encoding="utf-8", newline="\n") for d in dirs]
    with (FULL / "public" / "tasks.jsonl").open(encoding="utf-8") as tasks:  # streamed: about 1 GB
        for line in tasks:
            if line.strip():
                i = shard_of[json.loads(line)["group_id"]]
                handles[i].write(line.rstrip("\n") + "\n")
                counts[i] += 1
    for handle in handles:
        handle.close()
    for i, d in enumerate(dirs):
        own = [r for r in refs if shard_of[r["scenario_id"]] == i]
        (d / "evaluator" / "references.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in own), encoding="utf-8", newline="\n")
        (d / "manifest.json").write_text(json.dumps({
            "format_version": 1, "dataset": "stale", "strategy": f"shard {i} of {shards}, index mod {shards} per type",
            "source_sha256": source["source_sha256"], "revision": source["revision"],
            "scenario_count": len(own), "task_count": counts[i],
            "scenario_ids": [r["scenario_id"] for r in own],
            "artifact_sha256": {n: _sha(d / n) for n in ("public/tasks.jsonl", "evaluator/references.jsonl")},
        }, indent=2) + "\n", encoding="utf-8")
        print(d.name, len(own), "scenarios", counts[i], "probes", flush=True)


def infrastructure_problem(shard_runs: Path, name: str) -> str | None:
    run, judge = shard_runs / name, shard_runs / f"{name}-judge"
    if not (run / "summary.json").is_file():
        return "run missing or interrupted"
    counts = json.loads((run / "summary.json").read_text(encoding="utf-8"))["counts"]
    unfinished = counts["planned"] - counts["completed"] - counts.get("abstained", 0)
    if unfinished:
        return f"{unfinished} unfinished episodes"
    if not (judge / "summary.json").is_file():
        return "judge missing or interrupted"
    overall = json.loads((judge / "summary.json").read_text(encoding="utf-8"))["overall"]
    missing = overall["planned_scenarios"] - overall["judged_scenarios"]
    return f"{missing} unjudged scenarios" if missing else None


def discard(shard_runs: Path, name: str, reason: str) -> None:
    """Move what must be redone out of the way: only the judge if the answers are complete."""
    judge_only = reason.endswith("unjudged scenarios") or reason.startswith("judge")
    trash = shard_runs.parent / "_discarded"
    trash.mkdir(exist_ok=True)
    for part in ([f"{name}-judge"] if judge_only else [name, f"{name}-judge"]):
        if (shard_runs / part).exists():
            target = trash / f"{shard_runs.name}-{part}-{time.strftime('%H%M%S')}"
            shutil.move(str(shard_runs / part), str(target))
            for heavy in (target / "stores", target / "execution" / "stores"):
                shutil.rmtree(heavy, ignore_errors=True)
    with (shard_runs.parent / "reruns.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"shard": shard_runs.name, "condition": name, "reason": reason,
                              "redo": "judge" if judge_only else "run+judge", "at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")


def run_shard(shard: Path, concurrency: int) -> bool:
    """Run or repair one shard; False means some answers are still missing and a later pass must retry."""
    shard_runs = RUNS / shard.name
    for round_no in range(3):
        bad = {n: p for n in CONDITIONS if (p := infrastructure_problem(shard_runs, n))}
        if not bad:
            break
        for name, reason in bad.items():
            if (shard_runs / name).exists():
                print(f"[{shard.name}] redo {name}: {reason}", flush=True)
                discard(shard_runs, name, reason)
        subprocess.run([sys.executable, "scripts/run_stale_suite.py", "--tasks", str(shard),
                        "--name", f"stale400/{shard.name}", "--max-concurrency", str(concurrency),
                        "--only", *bad], cwd=REPO_ROOT, stdout=subprocess.DEVNULL)
    bad = {n: p for n in CONDITIONS if (p := infrastructure_problem(shard_runs, n))}
    unusable = {n: p for n, p in bad.items() if not p.endswith("unjudged scenarios")}
    if unusable:
        print(f"[{shard.name}] postponed, still failing after reruns: {unusable}", flush=True)
        return False
    if bad:  # e.g. the judge returns malformed JSON deterministically; counted as incorrect and reported
        print(f"[{shard.name}] kept with {bad}", flush=True)
    for name in CONDITIONS:
        for heavy in (shard_runs / name / "stores", shard_runs / f"{name}-judge" / "execution" / "stores"):
            shutil.rmtree(heavy, ignore_errors=True)
        for copy in ("tasks.jsonl", "sources.jsonl"):  # copies of the prepared shard, pinned by SHA-256 there
            (shard_runs / name / copy).unlink(missing_ok=True)
    return True


def scenario_bootstrap(values: list[float], reps: int = 10_000, seed: int = 0) -> tuple[float, float]:
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(reps))
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def summarize() -> None:
    done = [d for d in sorted(RUNS.glob("s[0-9][0-9]"))
            if all((p := infrastructure_problem(d, n)) is None or p.endswith("unjudged scenarios") for n in CONDITIONS)]
    if not done:
        raise SystemExit("no finished shard")
    refs = [r for d in done for r in read_jsonl(SHARDS / d.name / "evaluator" / "references.jsonl")]
    ctype = {r["scenario_id"]: r["conflict_type"] for r in refs}
    sids = sorted(ctype)
    provider = json.loads((done[0] / "provider.json").read_text(encoding="utf-8"))
    unit = provider.get("EVIRECALL_PRICE_CURRENCY", "USD")
    passes: dict[str, dict[str, tuple[int, ...]]] = {}
    rows: list[dict[str, Any]] = []
    for name in CONDITIONS:
        judged = {j["scenario_id"]: j for d in done for j in read_jsonl(d / f"{name}-judge" / "judgments.jsonl")}
        passes[name] = {s: tuple(int(judged[s][f"{q}_eval"]["pass"]) if s in judged else 0 for q in DIMS) for s in sids}
        calls = [json.loads((d / name / "summary.json").read_text(encoding="utf-8"))["calls"] for d in done]
        usage = [c.get("usage") or {} for d in done for c in read_jsonl(d / name / "calls.jsonl")
                 if c["event"] == "call.finished"]
        share = {s: sum(v) / 3 for s, v in passes[name].items()}
        both = [j["evidence_recall"][q]["both_hit"] for j in judged.values() for q in DIMS]
        rows.append({
            "condition": name, "scenarios": len(sids), "unjudged": len(sids) - len(judged),
            "probe_acc": sum(share.values()) / len(sids), "ci95": scenario_bootstrap([share[s] for s in sids]),
            **{q: sum(v[i] for v in passes[name].values()) / len(sids) for i, q in enumerate(DIMS)},
            "all3": sum(all(v) for v in passes[name].values()) / len(sids),
            **{t: sum(share[s] for s in sids if ctype[s] == t) / max(1, sum(v == t for v in ctype.values()))
               for t in ("T1", "T2")},
            "both_sessions_retrieved": sum(both) / len(both) if both else None,
            "requests": sum(c["requests"] for c in calls), "failed_calls": sum(c["failed_calls"] for c in calls),
            "known_uncached_cost": sum(u.get("uncached_cost_usd") or 0 for u in usage),
            "known_billed_cost": sum(u.get("cost_usd") or 0 for u in usage),
        })
    paired = []
    for name, ref, isolates in PAIRS:
        a, b = passes[name], passes[ref]
        diff = [(sum(a[s]) - sum(b[s])) / 3 for s in sids]
        paired.append({"condition": name, "reference": ref, "isolates": isolates, "delta": sum(diff) / len(sids),
                       "delta_ci95": scenario_bootstrap(diff),
                       **mcnemar_exact([int(all(a[s])) for s in sids], [int(all(b[s])) for s in sids])})
    report = {"title": "STALE full set", "shards": [d.name for d in done], "scenarios": len(sids), "currency": unit,
              "provider": provider, "conditions": rows, "paired": paired,
              "per_scenario": [{"scenario_id": s, "type": ctype[s], "passes": {n: passes[n][s] for n in CONDITIONS}}
                               for s in sids]}
    p = lambda v: "n/a" if v is None else f"{100 * v:.1f}"
    lines = [f"# STALE ({len(sids)} scenarios, {3 * len(sids)} probes, {len(done)} shards)", "",
             f"Answers and judge: `{provider.get('EVIRECALL_LLM_MODEL')}` with the official 3-dimension prompt "
             "(the official judge is a different model). Intervals resample scenarios (10k). "
             "Unjudged scenarios count as incorrect.", "",
             "| Condition | Probe acc % [95% CI] | Dim1 | Dim2 | Dim3 | All 3 | T1 | T2 | Both sessions retrieved | "
             f"Unjudged | Reqs | Failed calls | Uncached {unit} |", "|---|---|" + "---:|" * 11]
    lines += [f"| `{r['condition']}` | {p(r['probe_acc'])} [{p(r['ci95'][0])}, {p(r['ci95'][1])}] | {p(r['dim1'])} | "
              f"{p(r['dim2'])} | {p(r['dim3'])} | {p(r['all3'])} | {p(r['T1'])} | {p(r['T2'])} | "
              f"{p(r['both_sessions_retrieved'])} | {r['unjudged']} | {r['requests']} | {r['failed_calls']} | "
              f"{r['known_uncached_cost']:.2f} |" for r in rows]
    lines += ["", "McNemar compares scenarios with all three probes correct.", "",
              "| Condition | vs | Isolates | Probe diff pp [95% CI] | All-3 wins / losses | McNemar p |",
              "|---|---|---|---|---:|---:|"]
    lines += [f"| `{q['condition']}` | `{q['reference']}` | {q['isolates']} | {100 * q['delta']:+.1f} "
              f"[{100 * q['delta_ci95'][0]:+.1f}, {100 * q['delta_ci95'][1]:+.1f}] | {q['wins']} / {q['losses']} | "
              f"{q['p_value']:.4f} |" for q in paired]
    (RUNS / "comparison.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (RUNS / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--shards", type=int, default=10)
    ap.add_argument("--max-concurrency", type=int, default=4)
    ap.add_argument("--summarize-only", action="store_true")
    args = ap.parse_args()
    if args.prepare:
        prepare(args.shards)
        return
    if not args.summarize_only:
        RUNS.mkdir(parents=True, exist_ok=True)
        pending = sorted(SHARDS.glob("s[0-9][0-9]"))
        for _ in range(3):  # shards hit by a network outage are retried after the others
            postponed = []
            for shard in pending:
                started = time.monotonic()
                if not run_shard(shard, args.max_concurrency):
                    postponed.append(shard)
                    continue
                print(f"[{shard.name}] done in {(time.monotonic() - started) / 60:.1f} min", flush=True)
                summarize()
            pending = postponed
            if not pending:
                break
        if pending:
            summarize()
            raise SystemExit(f"incomplete shards: {[s.name for s in pending]}")
    summarize()


if __name__ == "__main__":
    main()
