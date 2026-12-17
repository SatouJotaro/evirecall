"""Separate final update success, scripted repeats in evidence and explicit role mentions."""

import argparse
import re
from collections import Counter
from pathlib import Path

if __package__:
    from .analyze import check, dump, read, validate
else:
    from analyze import check, dump, read, validate
HERE = Path(__file__).resolve().parent


def audit_stress(v1, v2):
    out = {
        "v1": [],
        "v2": [],
        "v1_stale_outputs": [],
        "definitions": {
            "roles_named": "Literal role names in published prediction excerpt, case insensitive. A mention can be a caveat.",
            "proxy": "Upstream cross-role flag uses stale prediction and a retrieved scripted repetition.",
            "correction": "Requires a decision before and after within a single run. Not estimable from these summaries.",
        },
    }
    for version, rows, n in (("v1", v1, 10), ("v2", v2["rows"], 20)):
        for r in rows:
            check(
                r["total"] == 2 * n and r["update_total"] == r["no_update_total"] == n, "stress set size"
            )
            check(
                r["update_correct"] / n == r["update_acc"] == r["recovery_rate"],
                "metric definition changed",
            )
            check(r["no_update_correct"] / n == r["no_update_acc"], "control counts")
            check(
                (r["update_correct"] + r["no_update_correct"]) / (2 * n) == r["overall_acc"],
                "overall count",
            )
            row = {
                k: r[k]
                for k in (
                    "condition",
                    "update_correct",
                    "update_total",
                    "no_update_correct",
                    "no_update_total",
                    "stale_use_count",
                    "cross_role_prop_count",
                    "verifier_triggers",
                    "recovery_reanswers",
                )
            }
            if version == "v1":
                episodes = r["episodes"]
                check(
                    len({e["task_id"] for e in episodes}) == len(episodes) == 2 * n,
                    "duplicate or missing v1 episode",
                )
                update = [e for e in episodes if e["variant"] == "update"]
                ctrl = [e for e in episodes if e["variant"] == "no-update"]
                check(len(update) == len(ctrl) == n, "pair count")
                check(
                    {e["task_id"].removesuffix("-update") for e in update}
                    == {e["task_id"].removesuffix("-no-update") for e in ctrl},
                    "unpaired",
                )
                check(
                    sum(e["correct"] for e in update) == r["update_correct"]
                    and sum(e["correct"] for e in ctrl) == r["no_update_correct"],
                    "wrong episode totals",
                )
                check(sum(e["stale_used"] for e in update) == r["stale_use_count"], "stale flag")
                check(
                    sum(e["cross_role_propagated"] for e in update) == r["cross_role_prop_count"],
                    "proxy count",
                )
                for e in update:
                    check(
                        e["cross_role_propagated"] == (e["stale_used"] and e["cited_agent_repeat"]),
                        "proxy mismatch",
                    )
                    if e["stale_used"]:
                        roles = sorted(
                            set(re.findall(r"\b(?:planner|executor)\b", e["prediction"].lower()))
                        )
                        out["v1_stale_outputs"].append(
                            {
                                "condition": r["condition"],
                                "task_id": e["task_id"],
                                "upstream_proxy": e["cross_role_propagated"],
                                "roles_named": roles,
                                "excerpt_at_180_char_limit": len(e["prediction"]) >= 180,
                            }
                        )
            else:
                groups = r["by_group"]
                for k in ("update_correct", "update_total", "no_update_correct", "no_update_total"):
                    check(sum(g[k] for g in groups.values()) == r[k], k)
                row["updated_by_group"] = {
                    k: [g["update_correct"], g["update_total"]] for k, g in groups.items()
                }
            out[version].append(row)
    out["v1_role_counts"] = dict(
        Counter("+".join(x["roles_named"]) or "unnamed" for x in out["v1_stale_outputs"])
    )
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=HERE / "results/stress.json")
    a = p.parse_args()
    validate()
    answer = audit_stress(read("stress-v1.json"), read("stress-v2.json"))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    dump(a.out, answer)
    print("Checked", len(answer["v1"]), "v1 and", len(answer["v2"]), "v2 conditions.")
    print("v1 incorrect stale output excerpts", answer["v1_role_counts"])
