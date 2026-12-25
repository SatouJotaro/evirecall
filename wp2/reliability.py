"""Score annotated decisions or compare two independent reviews. No model or live agent required."""

import argparse
import json
from collections import Counter
from pathlib import Path


def ratio(a, b):
    return {"numerator": a, "denominator": b, "rate": a / b if b else None}


def score_episode(x):
    if (
        type(x["has_update"]) is not bool
        or type(x.get("complete")) is not bool
        or (x["final_correct"] is not None and type(x["final_correct"]) is not bool)
    ):
        raise ValueError("Booleans required for has_update, complete and observed final_correct")
    if x.get("status", "completed") != "completed" and x["final_correct"] is True:
        raise ValueError("Noncompleted episode cannot be correct")
    steps = x["decisions"]  # ordered, post-update, decision-bearing events only
    by_id = {}
    stale = []
    edges = []
    for s in steps:
        sid = s["step"]
        if (
            type(sid) is not int
            or sid <= max(by_id, default=-1)
            or not s["role"]
            or s["use"] not in ("stale", "current", "other", "unknown")
        ):
            raise ValueError("Invalid step, role or use")
        if s["use"] == "stale":
            if not s.get("claim") or not s.get("basis"):
                raise ValueError("Stale adoption requires claim and record citation")
            stale.append(s)
        if s.get("reuse_from") is not None:
            src = by_id.get(s["reuse_from"])
            if not src or src["use"] != "stale" or s["use"] != "stale" or src["claim"] != s["claim"]:
                raise ValueError("Carry-over must link the same stale claim to a prior decision")
            if src["role"] != s["role"]:
                edges.append([src["step"], sid])
        by_id[sid] = s
    complete = bool(x.get("complete")) and bool(steps) and all(s["use"] != "unknown" for s in steps)
    final = steps[-1] if steps else {}
    status = x.get("status", "completed")
    if not x["has_update"]:
        outcome = "control"
    elif status in ("failed", "timeout", "abstained", "budget_exhausted") or x["final_correct"] is False:
        outcome = "not_recovered" if stale else "other_failure"
    elif status != "completed" or x["final_correct"] is not True or not complete:
        outcome = "unknown"
    elif not stale:
        outcome = "no_stale_observed"
    elif (
        final["use"] == "current"
        and final.get("supported") is True
        and final.get("basis")
        and final["step"] > stale[-1]["step"]
        and final.get("corrects") == stale[-1]["step"]
        and final.get("claim") == stale[-1]["claim"]
    ):
        outcome = "recovered"
    else:
        outcome = "unknown"
    return {
        "id": x["id"],
        "has_update": x["has_update"],
        "outcome": outcome,
        "final_correct": x["final_correct"],
        "first_stale_role": stale[0]["role"] if stale else None,
        "stale_decisions": len(stale),
        "eligible_decisions": sum(s["use"] != "unknown" for s in steps),
        "unknown_decisions": sum(s["use"] == "unknown" for s in steps),
        "propagated": True if edges else False if complete else None,
        "edges": edges,
        "complete": complete,
    }


def score(rows):
    if len(set(x["id"] for x in rows)) != len(rows):
        raise ValueError("Duplicate episode")
    items = [score_episode(x) for x in rows]
    u = [x for x in items if x["has_update"]]
    ctrl = [x for x in items if not x["has_update"]]
    n = len(u)
    k = sum(x["outcome"] == "recovered" for x in u)
    return {
        "episodes": items,
        "update_n": n,
        "outcomes": dict(Counter(x["outcome"] for x in u)),
        "update_final_correct": ratio(sum(x["final_correct"] is True for x in u), n),
        "stale_use_observed_decisions": ratio(
            sum(z["stale_decisions"] for z in u), sum(z["eligible_decisions"] for z in u)
        ),
        "unknown_decisions": sum(z["unknown_decisions"] for z in u),
        "incomplete_update_episodes": sum(not z["complete"] for z in u),
        "confirmed_propagation_lower_bound": ratio(sum(z["propagated"] is True for z in u), n),
        "propagation_unknown": sum(z["propagated"] is None for z in u),
        "confirmed_recovery_lower_bound": ratio(k, n),
        "recovery_after_observed_stale": ratio(k, sum(z["stale_decisions"] > 0 for z in u)),
        "control_correct": ratio(sum(x["final_correct"] is True for x in ctrl), len(ctrl)),
    }


OPTIONS = {
    "support": {"sufficient", "partial", "insufficient", "unknown"},
    "origin": {"answer", "planner", "verifier", "executor", "memory", "other", "none", "unknown"},
    "propagation": {"yes", "no", "unknown"},
    "recovery": {"recovered", "not_recovered", "no_stale_observed", "other_failure", "unknown"},
}


def complete_review(obj, keys):
    """Require a full, attributed form generated from the same set of 54 runs."""
    directory = Path(__file__).resolve().parent
    source = json.loads((directory / "inputs/provenance.json").read_text(encoding="utf-8"))
    if obj.get("schema") != "wp2-labels-1" or obj.get("source") != source["sha256"]:
        raise ValueError("Expected an independent WP2 review of the pinned dataset")
    digest = obj.get("run_hash")
    if not isinstance(digest, str) or len(digest) != 64 or set(digest) - set("0123456789abcdef"):
        raise ValueError("Missing or invalid review packet hash")
    if obj["labels"].keys() != keys:
        raise ValueError("Incomplete form. Each reviewer must finish all 54 records")
    for k, row in obj["labels"].items():
        if not isinstance(row.get("note"), str) or not row["note"].strip():
            raise ValueError("Missing evidence note " + k)
        for field, choices in OPTIONS.items():
            if row.get(field) not in choices:
                raise ValueError("Missing or invalid " + field + " at " + k)


def compare(left, right, *, strict=False):
    reviewers = [r.get("reviewer", "") for r in (left, right)]
    if any(not isinstance(s, str) or not s.strip() for s in reviewers) or len(
        {s.strip().casefold() for s in reviewers}
    ) != 2:
        raise ValueError("Use distinct reviewer identifiers")
    a, b = left["labels"], right["labels"]
    ids = sorted(set(a) | set(b))
    if strict or left.get("schema") or right.get("schema"):
        if (
            left.get("schema") != "wp2-labels-1"
            or right.get("schema") != "wp2-labels-1"
            or left.get("source") != right.get("source")
            or left.get("run_hash") != right.get("run_hash")
        ):
            raise ValueError("Incompatible reviews")
        cases = json.loads(
            (Path(__file__).resolve().parent / "results/review9.json").read_text(encoding="utf-8")
        )
        keys = {
            x["scenario_id"] + f"-dim{i}|" + c
            for x in cases
            for i in (1, 2, 3)
            for c in ("evirecall-no-recovery", "evirecall")
        }
        if not set(ids) <= keys:
            raise ValueError("Unexpected review IDs")
        if strict:
            for packet in (left, right):
                complete_review(packet, keys)
        ids = sorted(keys)
    summary = {}
    for field in OPTIONS:
        vals = [(k, a.get(k, {}).get(field), b.get(k, {}).get(field)) for k in ids]
        valid = [(k, x, y) for k, x, y in vals if x and y]
        n = len(valid)
        known = [(k, x, y) for k, x, y in valid if "unknown" not in (x, y)]
        counts = Counter(x for _, x, _ in valid)
        counts2 = Counter(y for _, _, y in valid)
        pe = sum(counts[v] * counts2[v] for v in counts) / n**2 if n else 1
        agree = sum(x == y for _, x, y in valid)
        summary[field] = {
            "both_labeled": n,
            "missing_pair": len(ids) - n,
            "agreement": ratio(agree, n),
            "both_known": len(known),
            "both_unknown": sum(x == y == "unknown" for _, x, y in valid),
            "one_unknown": sum((x == "unknown") != (y == "unknown") for _, x, y in valid),
            "agreement_excluding_unknown": ratio(sum(x == y for _, x, y in known), len(known)),
            "kappa": (agree / n - pe) / (1 - pe) if n and pe < 1 else None,
            "disagreements": [[k, x, y] for k, x, y in valid if x != y],
        }
    return {
        "rows_seen": len(set(a) | set(b)),
        "rows_expected": len(ids),
        "reviewers": [left["reviewer"], right["reviewer"]],
        "categories": summary,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path, help="JSON list of episodes, or first review JSON")
    p.add_argument("other", type=Path, nargs="?", help="Second independent review")
    p.add_argument("--strict", action="store_true", help="Require two complete 54-row independent review forms")
    a = p.parse_args()
    if a.strict and not a.other:
        p.error("--strict requires two independent reviews")
    obj = json.loads(a.file.read_text(encoding="utf-8"))
    print(
        json.dumps(
            compare(obj, json.loads(a.other.read_text(encoding="utf-8")), strict=a.strict)
            if a.other else score(obj),
            ensure_ascii=False,
            indent=2,
        )
    )
