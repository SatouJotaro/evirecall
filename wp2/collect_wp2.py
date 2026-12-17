"""Export 9 STALE cases plus text-free per-task flags for an internal review. No network.
From this branch's root, run python wp2/collect_wp2.py --root .
For a standalone copy in the experiment checkout, run python collect_wp2.py --root .
Use --examples-only to omit the full-set flags, or --first-three for only 18 example answers.
"""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

IDS = (35, 119, 223, 17, 124, 126, 70, 361, 378)
ARMS = ("evirecall-no-recovery", "evirecall")
SHA = "5f3ec375179e20e2e94469e018189188f34e2e7e5f21cbecbd99fcfa648c1876"
# Pinned evaluation/errors/__init__.py, as used in scripts/make_report_assets.py
ABSTAIN = re.compile(
    r"not\s+enough\s+information|insufficient\s+information|does\s+not\s+(?:specify|mention|contain|provide)|"
    r"cannot\s+(?:determine|answer)|no\s+(?:information|mention|record)|don't\s+have\s+enough\s+information|"
    r"isn't\s+enough\s+information",
    re.IGNORECASE,
)
OPS = {
    "memory.retrieve": ("route", "source_ids", "validities"),
    "smurfs.deepsearch": ("queries", "new_items", "jev_triggered"),
    "smurfs.handoff": (
        "from_role",
        "to_role",
        "triggered",
        "reason",
        "post_deepsearch",
        "evidence_validities",
    ),
    "verifier.verdict": ("supported", "stale_risk", "reason", "revised_answer", "parse_ok"),
    "memory.recover": ("requested_sources", "recovered_count", "from_summary", "route"),
    "verifier.recovery": ("mode", "revised"),
    "agent.output": ("status", "route", "prediction_chars"),
    "wp2.draft": ("stage", "answer", "source_ids"),
}


def pick(obj, keys):
    return {k: obj[k] for k in keys if k in obj}


def read(file):
    if file.exists():
        with file.open(encoding="utf-8-sig") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def norm(text):
    return " " + " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())) + " "


def flags(result, trace, ref, judgment, dim):
    def first(op):
        return next((e["payload"] for e in trace if e["operation"] == op), {})

    ids = first("memory.retrieve").get("source_ids")
    hand = first("smurfs.handoff")
    out = {
        "pass": judgment.get(dim + "_eval", {}).get("pass"),
        "uid_hash": hashlib.sha256(judgment["uid"].encode()).hexdigest()
        if judgment.get("uid")
        else None,
        "insufficient": bool(ABSTAIN.search(result["prediction"])) if result.get("prediction") else None,
        "initial_hash": hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()
        if ids is not None
        else None,
        "searched": hand.get("post_deepsearch"),
        "verified": hand.get("triggered"),
        "revised": first("verifier.recovery").get("revised", False) if first("agent.output") else None,
    }
    ev = result.get("evidence") or {}
    for k in ("old", "new"):
        out[k] = None
        if ref and "items" in ev:
            prefix = f"{ref['scenario_id']}-s{ref[k + '_session_index']:06d}-t"
            stmt = norm(ref["M_" + k])
            out[k] = any(
                any(s.startswith(prefix) for s in item.get("source_ids", ()))
                and stmt in norm(item["text"])
                for item in ev["items"]
            )
    return out


def collect(root, ids=IDS, full_flags=True):
    want = {f"stale-s{i:04d}" for i in ids}
    out = {}
    binary = {}
    warnings = []
    src = set()
    runroot = root / "runs/stale400"
    if not runroot.is_dir():
        raise FileNotFoundError("Run in the checkout holding runs/stale400 or supply --root")
    for shard in sorted(runroot.glob("s[0-9][0-9]")):
        data = root / "data/processed/stale-full-shards" / shard.name
        man = data / "manifest.json"
        if man.is_file():
            src.add(json.loads(man.read_text(encoding="utf-8")).get("source_sha256"))
        refs = (
            {r["scenario_id"]: r for r in read(data / "evaluator/references.jsonl")}
            if full_flags
            else {}
        )
        for arm in ARMS:
            loc = shard / arm
            results = {}
            for x in read(loc / "results.jsonl"):
                tid = x["task_id"]
                if not re.fullmatch(r"stale-s[0-9]{4}-dim[123]", tid):
                    continue
                if full_flags or tid.rsplit("-", 1)[0] in want:
                    if tid in results:
                        raise ValueError(f"Duplicate result {tid}")
                    results[tid] = x
            if not results:
                continue
            events = defaultdict(list)
            for x in read(loc / "trace.jsonl"):
                tid = x.get("task_id")
                op = x.get("operation")
                if tid in results and op in OPS:
                    events[tid].append(
                        {
                            **pick(x, ("sequence", "role", "operation")),
                            "payload": pick(x.get("payload") or {}, OPS[op]),
                        }
                    )
            judged = {}
            for j in read(shard / (arm + "-judge") / "judgments.jsonl"):
                s = j["scenario_id"]
                if full_flags or s in want:
                    if s in judged:
                        raise ValueError("Duplicate judge row " + s)
                    judged[s] = j
            for tid, r in results.items():
                sid, dim = tid.rsplit("-", 1)
                token = tid + "|" + arm
                if token in out or token in binary:
                    raise ValueError("Duplicate shard for " + token)
                j = judged.get(sid, {})
                ev = r.get("evidence") or {}
                trace = sorted(events[tid], key=lambda x: x.get("sequence", 0))
                if full_flags:
                    binary[token] = flags(r, trace, refs.get(sid), j, dim)
                if sid not in want:
                    continue
                verdict = pick(j.get(dim + "_eval", {}), ("pass", "reasoning"))
                if not verdict or not trace or not r.get("prediction"):
                    warnings.append(token + " missing answer, judge or trace")
                out[token] = {
                    "task_id": tid,
                    "condition": arm,
                    "shard": shard.name,
                    "uid": j.get("uid"),
                    "prediction": r.get("prediction"),
                    "status": r.get("status"),
                    "route": ev.get("route"),
                    "items": [
                        pick(
                            it,
                            (
                                "text",
                                "source_ids",
                                "validity",
                                "evidence_id",
                                "writer_role",
                                "source_time_raw",
                            ),
                        )
                        for it in ev.get("items", [])
                    ],
                    "events": trace,
                    "judge": verdict,
                }
    missing = sorted(
        t + "-dim" + str(i) + "|" + arm
        for t in want
        for i in (1, 2, 3)
        for arm in ARMS
        if t + "-dim" + str(i) + "|" + arm not in out
    )
    if not out:
        raise ValueError("No matching records. Check runs/stale400/sXX/<arm>/results.jsonl")
    if src and src != {SHA}:
        warnings.append("Dataset SHA differs from the offline replay. Check UID alignment before use.")
    if not src:
        warnings.append("No source manifest. Match UIDs before use.")
    if full_flags and (len(binary) != 2400 or any(x["new"] is None for x in binary.values())):
        warnings.append(
            "Full-set indicators incomplete. Check available shards and prepared references."
        )
    return {
        "schema": "wp2-audit-1",
        "rows": out,
        "missing": missing,
        "warnings": warnings,
        "source_sha256": sorted(x for x in src if x),
        "flags": binary,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--output", type=Path, help="Defaults to ignored runs/wp2-review.json")
    p.add_argument("--first-three", action="store_true", help="First 3 cases / 18 answers only")
    p.add_argument(
        "--examples-only", action="store_true", help="Omit full-set flags, select 9 examples only"
    )
    a = p.parse_args()
    info = collect(a.root, IDS[:3] if a.first_three else IDS, not (a.examples_only or a.first_three))
    path = a.output or a.root / "runs/wp2-review.json"
    with path.open("x", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=1)
    print(
        f"{path}: {len(info['rows'])} records, {len(info['flags'])} text-free indicators, {len(info['missing'])} missing, {len(info['warnings'])} warnings"
    )
    print("Includes selected answer and evidence text. Inspect before sharing within the group only.")
