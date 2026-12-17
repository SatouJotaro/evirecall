"""Join a teammate's non-text indicators to the fixed offline replay. No answer text is printed."""

import argparse
import json
from collections import Counter
from pathlib import Path

if __package__:
    from .analyze import DIMS, SHORT, check, pair, read, validate
else:
    from analyze import DIMS, SHORT, check, pair, read, validate


def join(ledger, src, diag, replay):
    check(ledger.get("schema") == "wp2-audit-1", "Unknown input schema")
    check(
        not ledger.get("source_sha256")
        or ledger["source_sha256"] == [read("provenance.json")["sha256"]],
        "Source mismatch",
    )
    f = ledger.get("flags", {})
    check(bool(f), "No per-task indicators. Review the examples locally or request the default export.")
    cases = {c["scenario_id"]: c for c in src["per_scenario"]}
    out = {
        "individual_correction_rate": None,
        "notes": "Wording and matched statements are proxies. An edit is not proof of recovery.",
        "dimensions": {},
    }
    for i, dim in enumerate(DIMS):
        cells = {}
        pairs = []
        for r in replay[i::3]:
            tid = r["task"]
            sid = tid.rsplit("-", 1)[0]
            d = {}
            for arm, a in SHORT.items():
                token = tid + "|" + arm
                if token not in f:
                    continue
                row = f[token]
                if row["pass"] is None or not row.get("uid_hash") and not ledger.get("source_sha256"):
                    continue
                check(row["pass"] == cases[sid]["passes"][arm][i], f"Judgment mismatch {token}")
                if row.get("uid_hash"):
                    check(row["uid_hash"] == r["uid_sha256"], f"UID mismatch {token}")
                d[a] = dict(row)
                d[a]["matched_replay"] = (
                    row["initial_hash"] == r[a]["source_ids_sha256"] if row.get("initial_hash") else None
                )
            if len(d) == 2:
                pairs.append((r, d["off"], d["on"]))
        for model, a in SHORT.items():
            vals = [v[1 if a == "off" else 2] for v in pairs]
            cells[a] = {
                k: dict(Counter("unknown" if v[k] is None else str(v[k]).lower() for v in vals))
                for k in (
                    "insufficient",
                    "matched_replay",
                    "searched",
                    "verified",
                    "revised",
                    "old",
                    "new",
                )
            }
            if len(vals) == 400 and all(v["insufficient"] is not None for v in vals):
                g = diag[model]
                key = f"dim{i + 1}"
                check(
                    sum(v["insufficient"] for v in vals) == g["says_not_enough_information"][key],
                    "Wording mismatch",
                )
                check(
                    sum(v["insufficient"] and v["pass"] for v in vals)
                    == g["says_not_enough_information_and_passed"][key],
                    "Passed wording mismatch",
                )

        def focus(off, on):
            if dim == "PA":
                return on["new"] and not off["new"]
            return on["old"] and not on["new"] and not (off["old"] and not off["new"])

        confirmed = [(r, x, y) for r, x, y in pairs if x["matched_replay"] and y["matched_replay"]]
        first = [
            (x, y)
            for r, x, y in confirmed
            if focus(*({k: r[a][k]["full_phrase"] for k in ("old", "new")} for a in ("off", "on")))
        ]
        final = [
            (x, y) for _, x, y in pairs if all(v[k] is not None for v in (x, y) for k in ("old", "new"))
        ]

        def describe(rows):
            return {
                k: pair([(int(x["pass"]), int(y["pass"])) for x, y in rows if test(x, y)], False)
                for k, test in {
                    "all": lambda x, y: True,
                    "lost_caution_wording": lambda x, y: x["insufficient"] is True
                    and y["insufficient"] is False,
                    "searched_on": lambda x, y: y["searched"] is True,
                    "verified_on": lambda x, y: y["verified"] is True,
                    "revised_on": lambda x, y: y["revised"] is True,
                }.items()
            }

        out["dimensions"][dim] = {
            "verified_score_pairs": len(pairs),
            "both_initial_sources_confirmed": len(confirmed),
            "final_phrase_pairs_available": len(final),
            "flags": cells,
            "focus_on_verified_initial": describe(first),
            "focus_redefined_on_final": describe([(x, y) for x, y in final if focus(x, y)]),
            "focus_definition": "gained_new" if dim == "PA" else "became_old_only",
        }
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("export", type=Path)
    a = p.parse_args()
    print(
        json.dumps(
            join(json.loads(a.export.read_text(encoding="utf-8")), *validate()),
            ensure_ascii=False,
            indent=2,
        )
    )
