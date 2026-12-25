"""Verify the complete internal STALE export and emit text-free WP2 diagnostics.

Run from the repository root with python wp2/audit_export.py runs/wp2-review.json.
No model calls. The optional --check compares the result with the published snapshot.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

if __package__:
    from . import analyze, collect_wp2, followup
else:
    import analyze
    import collect_wp2
    import followup

check = analyze.check
ARMS = (analyze.OFF, analyze.ON)
HERE = Path(__file__).resolve().parent


def unique(items):
    data = {}
    for key, value in items:
        check(key not in data, "Duplicate JSON key " + key)
        data[key] = value
    return data


def selected_runs(ledger):
    flags = ledger["flags"]
    rows = ledger["rows"]
    wanted = {
        f"stale-s{num:04d}-dim{i}|{arm}"
        for num in collect_wp2.IDS
        for i in (1, 2, 3)
        for arm in ARMS
    }
    check(set(rows) == wanted, "Expected the nine complete case sets")
    events = Counter()
    rewrites = []
    by_arm = {}
    rejected_after_clearance = 0
    punctuation_sensitive = 0
    for key in sorted(wanted):
        row = rows[key]
        tid, arm = key.split("|")
        f = flags[key]
        check((row["task_id"], row["condition"]) == (tid, arm), "Wrong row " + key)
        check(
            row["status"] == "completed" and row["prediction"] and row["items"],
            "Incomplete " + key,
        )
        check(
            hashlib.sha256(row["uid"].encode()).hexdigest() == f["uid_hash"],
            "Wrong UID " + key,
        )
        trace = row["events"]
        seq = [e["sequence"] for e in trace]
        ops = [e["operation"] for e in trace]
        check(
            seq and sorted(set(seq)) == seq and ops[-1] == "agent.output",
            "Trace order " + key,
        )
        check(
            ops.count("memory.retrieve") == 1 and ops.count("smurfs.handoff") == 1,
            "Missing or ambiguous handoff " + key,
        )
        check(
            trace[-1]["payload"].get("prediction_chars") == len(row["prediction"]),
            "Final answer length mismatch " + key,
        )
        dim = tid.rsplit("-", 1)[1]
        observed = collect_wp2.flags(
            row, trace, None, {"uid": row["uid"], dim + "_eval": row["judge"]}, dim
        )
        check(
            all(observed[k] == f[k] for k in observed if k not in ("old", "new")),
            "Flag differs from trace or judgement " + key,
        )
        check(
            ("smurfs.deepsearch" in ops) == f["searched"]
            and ("verifier.verdict" in ops) == f["verified"],
            "Handoff differs from trace " + key,
        )
        if f["verified"]:
            verdict = next(
                e["payload"] for e in trace if e["operation"] == "verifier.verdict"
            )
            if (
                verdict.get("parse_ok")
                and verdict.get("supported")
                and not verdict.get("stale_risk")
                and not f["revised"]
                and not f["pass"]
            ):
                rejected_after_clearance += 1
        normalized = row["prediction"].replace("’", "'")
        punctuation_sensitive += (
            bool(collect_wp2.ABSTAIN.search(normalized)) != f["insufficient"]
        )
        events.update(ops)
        totals = by_arm.setdefault(arm, Counter())
        totals["n"] += 1
        totals["initial_draft"] += any(
            e["operation"] == "wp2.draft"
            and e["payload"].get("stage") == "initial"
            and e["payload"].get("answer")
            for e in trace
        )
        for k in ("searched", "verified", "revised"):
            totals[k] += f[k]
        if f["revised"]:
            rewrites.append({"task": tid, "condition": arm, "final_pass": f["pass"]})
    return {
        "selection": "nine scenarios chosen by outcome pattern, not a random sample",
        "by_arm": by_arm,
        "event_counts": dict(sorted(events.items())),
        "reanswers": rewrites,
        "verifier_supported_no_stale_risk_unchanged_but_judge_failed": rejected_after_clearance,
        "marker_changed_after_normalising_curly_apostrophe": punctuation_sensitive,
        "human_labels_in_export": False,
        "cross_role_propagation_rate": None,
        "within_run_correction_rate": None,
    }


def transition(dim, before, after):
    if dim == "PA":
        return after["new"] and not before["new"]
    return (
        after["old"] and not after["new"] and not (before["old"] and not before["new"])
    )


def counts(rows):
    return analyze.pair([(int(x["pass"]), int(y["pass"])) for x, y in rows], False)


def breakdown(rows):
    def partition(test):
        return counts([(x, y) for x, y in rows if test(x, y)])

    return {
        "all": counts(rows),
        "marker_disappears": partition(
            lambda x, y: x["insufficient"] and not y["insufficient"]
        ),
        "other": partition(
            lambda x, y: not (x["insufficient"] and not y["insufficient"])
        ),
    }


def contingency(rows):
    """Four score cells by marker transition, without task IDs or free text."""
    subsets = {"00": [0] * 4, "01": [0] * 4, "10": [0] * 4, "11": [0] * 4}
    for x, y in rows:
        marker = f"{int(x['insufficient'])}{int(y['insufficient'])}"
        subsets[marker][2 * int(x["pass"]) + int(y["pass"])] += 1
    return subsets


def audit(ledger, source, diag, replay):
    check(
        ledger["source_sha256"] == [analyze.read("provenance.json")["sha256"]],
        "Source mismatch",
    )
    check(not ledger["missing"] and not ledger["warnings"], "Unresolved export issues")
    flags = ledger["flags"]
    expected = {r["task"] + "|" + a for r in replay for a in ARMS}
    check(
        set(flags) == expected and len(expected) == 2400,
        "Incomplete or unexpected flag keys",
    )
    for key, flag in flags.items():
        check(
            all(
                type(flag.get(k)) is bool
                for k in (
                    "pass",
                    "insufficient",
                    "searched",
                    "verified",
                    "revised",
                    "old",
                    "new",
                )
            ),
            "Invalid or missing indicator " + key,
        )
        check(
            flag["uid_hash"] and flag["initial_hash"],
            "Missing source identifier " + key,
        )
    # Also checks every UID, judgement and wording margin against the pinned team run.
    joined = followup.join(ledger, source, diag, replay)["dimensions"]
    groups = {"SR": [], "PR": [], "PA": []}
    mismatch = []
    for r in replay:
        dim = analyze.DIMS[int(r["task"][-1]) - 1]
        x, y = [flags[r["task"] + "|" + arm] for arm in ARMS]
        initial = [
            {k: r[arm][k]["full_phrase"] for k in ("old", "new")}
            for arm in ("off", "on")
        ]
        first = transition(dim, *initial)
        final = transition(dim, x, y)
        unmatched = [
            a
            for a, f in zip(("off", "on"), (x, y))
            if f["initial_hash"] != r[a]["source_ids_sha256"]
        ]
        if unmatched:
            mismatch.append(
                {"task": r["task"], "arms": unmatched, "in_replay_focus": first}
            )
        groups[dim].append((x, y, first and not unmatched, final))
    groups["SR_PR"] = groups["SR"] + groups["PR"]
    stats = {}
    cells = {}
    for dim, rows in groups.items():
        first = [(x, y) for x, y, a, b in rows if a]
        final = [(x, y) for x, y, a, b in rows if b]
        retained = [(x, y) for x, y, a, b in rows if a and b]
        stats[dim] = {
            "all": counts([(x, y) for x, y, a, b in rows]),
            "confirmed_first": breakdown(first),
            "final": breakdown(final),
            "both": counts(retained),
            "first_with_search": counts([(x, y) for x, y in first if y["searched"]]),
            "first_with_revision": counts([(x, y) for x, y in first if y["revised"]]),
        }
        if dim != "SR_PR":
            cells[dim] = {"first": contingency(first), "final": contingency(final)}
            stats[dim]["on_events"] = {
                k: sum(y[k] for _, y, _, _ in rows)
                for k in ("searched", "verified", "revised")
            }
            stats[dim]["on_events"]["revised_and_passed"] = sum(
                y["revised"] and y["pass"] for _, y, _, _ in rows
            )
            for subset, field in (
                (first, "focus_on_verified_initial"),
                (final, "focus_redefined_on_final"),
            ):
                summary = joined[dim][field]
                check(
                    counts(subset) == summary["all"]
                    and breakdown(subset)["marker_disappears"]
                    == summary["lost_caution_wording"],
                    "Inconsistent follow-up totals " + dim,
                )
    arms = {}
    for arm in ("tiered-summary", *ARMS):
        d = diag[arm]
        passed = sum(sum(s["passes"][arm]) for s in source["per_scenario"])
        marked_pass = sum(d["says_not_enough_information_and_passed"].values())
        arms[arm] = {
            "n": 1200,
            "passed": passed,
            "marker": sum(d["says_not_enough_information"].values()),
            "passed_with_marker": marked_pass,
            "passed_without_marker": passed - marked_pass,
            "both_sessions": sum(
                v.get("both", [0, 0])[1]
                for v in d["passed_of_n_by_sessions_found"].values()
            ),
        }
    return {
        "version": "wp2-run-audit-1",
        "contrast": "EviRecall minus no-recovery. Tiered summary is a separate run.",
        "marker": "Fixed missing-information regex, not an abstention label.",
        "subsets": "SR/PR switch to old-only; PA gains new. Full reference in an item linked to its session.",
        "stages": "First uses matching ordered ID digests on both arms. Final reselects from logged final evidence.",
        "verified_judgements": len(flags),
        "initial_ids_matched": len(flags) - sum(len(m["arms"]) for m in mismatch),
        "initial_pairs_matched": len(replay) - len(mismatch),
        "initial_id_mismatch": mismatch,
        "arm_totals": arms,
        "focus": stats,
        "cells_definition": "For each focus subset, key=marker bits off/on. Array counts pass bits 00,01,10,11.",
        "cells": cells,
        "selected_runs": selected_runs(ledger),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument(
        "--check", action="store_true", help="Verify the archived text-free result"
    )
    args = parser.parse_args()
    result = audit(
        json.loads(
            args.export.read_text(encoding="utf-8-sig"), object_pairs_hook=unique
        ),
        *analyze.validate(),
    )
    if args.check:
        ref = json.loads((HERE / "results/run_audit.json").read_text(encoding="utf-8"))
        check(result == ref, "Audit differs from snapshot")
        print("Verified all 2,400 flags and the 54 exported case records.")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
