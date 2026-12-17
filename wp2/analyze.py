"""Reproduce paired WP2 analyses from the included, pinned, offline data. Python >=3.11."""

import argparse
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
INPUT = HERE / "inputs"
ON = "evirecall"
OFF = "evirecall-no-recovery"
DIMS = ("SR", "PR", "PA")
SHORT = {"evirecall": "on", OFF: "off"}
CASES = [35, 119, 223, 17, 124, 126, 70, 361, 378]


def read(name):
    return json.loads((INPUT / name).read_text(encoding="utf-8"))


def dump(path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def check(x, msg):
    if not x:
        raise ValueError(msg)


def validate():
    meta = read("provenance.json")
    for source, name in [
        ("docs/results/stale400.json", "stale400.json"),
        ("docs/results/stale400-diagnostics.json", "stale400-diagnostics.json"),
        ("docs/results/stale400-reruns.jsonl", "stale400-reruns.jsonl"),
        ("results/stress-v1/comparison.json", "stress-v1.json"),
        ("results/stress-v2/comparison.json", "stress-v2.json"),
    ]:
        b = (INPUT / name).read_bytes().replace(b"\r\n", b"\n")
        h = hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest()
        expected = meta["solo_blob_sha1"] if "v2" in name else meta["main_blob_sha1"][source]
        check(h == expected, f"Snapshot differs from pinned git blob: {name}")
    summary = read("stale400.json")
    cases = summary["per_scenario"]
    check(
        [x["scenario_id"] for x in cases] == [f"stale-s{i:04d}" for i in range(400)],
        "Missing, duplicate or unordered ID",
    )
    check(Counter(x["type"] for x in cases) == {"T1": 200, "T2": 200}, "Unexpected strata")
    diag = read("stale400-diagnostics.json")
    check(len(summary["conditions"]) == 8, "Condition count")
    for arm in summary["conditions"]:
        key = arm["condition"]
        check(arm["scenarios"] == 400 and arm["unjudged"] == 0, key + " missing scores")
        v = [x["passes"][key] for x in cases]
        check(
            all(len(x) == 3 and all(type(y) is int and y in (0, 1) for y in x) for x in v),
            key + " invalid values",
        )
        check(math.isclose(mean(sum(x) for x in v) / 3, arm["probe_acc"]), key + " total")
        for i, col in enumerate(zip(*v), 1):
            dim = f"dim{i}"
            check(math.isclose(mean(col), arm[dim]), key + dim)
            if key in diag:
                bucket = diag[key]["passed_of_n_by_sessions_found"][dim]
                check(
                    [sum(part) for part in zip(*bucket.values())] == [sum(col), 400],
                    key + " diagnostics " + dim,
                )
    replay = [json.loads(s) for s in (INPUT / "first_retrieval.jsonl").read_text().splitlines()]
    check(
        [x["task"] for x in replay] == [f"{c['scenario_id']}-dim{i}" for c in cases for i in (1, 2, 3)],
        "Replay keys",
    )
    check(read("replay_meta.json")["source_sha256"] == meta["sha256"], "Replay source hash")
    return summary, diag, replay


def exact_p(wins, losses):
    n = wins + losses
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n)


def pair(pairs, test=True):
    n = len(pairs)
    off = sum(a for a, b in pairs)
    on = sum(b for a, b in pairs)
    wins = sum(b > a for a, b in pairs)
    losses = sum(a > b for a, b in pairs)
    out = dict(
        n=n,
        off_correct=off,
        on_correct=on,
        wins=wins,
        losses=losses,
        net=on - off,
        both_right=off - losses,
        both_wrong=n - off - wins,
        pp=round((on - off) * 100 / n, 6) if n else None,
    )
    if test:
        out["p_mcnemar_exact"] = exact_p(wins, losses)
    return out


def bootstrap(cases, reps=10000):
    # Same draws for all three dimensions. Same scenario resampling convention as run_stale_full.py.
    diff = [tuple(y - x for x, y in zip(c["passes"][OFF], c["passes"][ON])) for c in cases]
    rng = random.Random(0)
    vals = [[] for _ in range(5)]
    for _ in range(reps):
        delta = [sum(x) * 100 / len(cases) for x in zip(*rng.choices(diff, k=len(cases)))]
        for bucket, v in zip(vals, delta + [sum(delta) / 3, delta[2] - (delta[0] + delta[1]) / 2]):
            bucket.append(v)
    return {
        k: [round(x, 6) for x in (s[int(0.025 * reps)], s[int(0.975 * reps) - 1])]
        for k, s in zip((*DIMS, "overall", "PA_minus_mean_SR_PR"), map(sorted, vals))
    }


def holm(p):
    out = {}
    prev = 0.0
    for i, k in enumerate(sorted(p, key=p.get)):
        prev = max(prev, min(1.0, (len(p) - i) * p[k]))
        out[k] = prev
    return out


def audit(cases, diag, replay):
    result = {
        "n_scenarios": len(cases),
        "n_probes": 3 * len(cases),
        "contrast": f"{ON} minus {OFF}",
        "ci95_pp": bootstrap(cases),
        "by_dimension": {},
    }
    allrows = []
    shard = {}
    counters = Counter()
    for c in cases:
        shard[c["scenario_id"]] = f"s{counters[c['type']] % 10:02d}"
        counters[c["type"]] += 1
    retries = {
        x["shard"]
        for x in map(json.loads, (INPUT / "stale400-reruns.jsonl").read_text().splitlines())
        if x["condition"] in (ON, OFF)
    }
    result["shards_with_main_retry"] = sorted(retries)
    for i, k in enumerate(DIMS):
        dim = f"dim{i + 1}"
        pairs = [(c["passes"][OFF][i], c["passes"][ON][i]) for c in cases]
        r = pair(pairs)
        r["by_type"] = {
            t: pair([val for c, val in zip(cases, pairs) if c["type"] == t], False) for t in ("T1", "T2")
        }
        r["vs_repeated_summaries"] = pair(
            [(c["passes"]["tiered-summary"][i], c["passes"][ON][i]) for c in cases], False
        )
        r["validity_only"] = pair(
            [(c["passes"]["evirecall-validity-only-off"][i], c["passes"][ON][i]) for c in cases], False
        )
        first = replay[i::3]
        r["omit_retry_shards"] = pair(
            [v for c, v in zip(cases, pairs) if shard[c["scenario_id"]] not in retries], False
        )
        r["drop_one_shard_pp"] = {
            s: pair([v for c, v in zip(cases, pairs) if shard[c["scenario_id"]] != s], False)["pp"]
            for s in sorted(set(shard.values()))
        }
        r["wording"] = {}
        r["final_with_new"] = {}
        r["initial"] = {}
        r["final_session"] = {}
        r["overlap"] = {
            "old_mean": mean(x["overlap"]["old"] for x in first),
            "new_mean": mean(x["overlap"]["new"] for x in first),
            "old_more": sum(x["overlap"]["old"] > x["overlap"]["new"] for x in first),
            "new_more": sum(x["overlap"]["old"] < x["overlap"]["new"] for x in first),
        }
        for model, a in SHORT.items():
            info = diag[model]
            mentions = info["says_not_enough_information"][dim]
            both = info["says_not_enough_information_and_passed"][dim]
            r["wording"][a] = dict(
                mentions=mentions, correct_with=both, correct_without=r[a + "_correct"] - both
            )
            r["final_session"][a] = info["passed_of_n_by_sessions_found"][dim]
            cells_final = r["final_session"][a]
            r["final_with_new"][a] = [
                sum(cells_final.get(cell, [0, 0])[j] for cell in ("both", "new_only")) for j in (0, 1)
            ]
            r["initial"][a] = {}
            for f in ("session", "turn_id", "full_phrase"):
                names = {
                    (False, False): "none",
                    (True, False): "old_only",
                    (False, True): "new_only",
                    (True, True): "both",
                }
                cells = defaultdict(list)
                for x, (u, v) in zip(first, pairs):
                    cells[names[x[a]["old"][f], x[a]["new"][f]]].append(u if a == "off" else v)
                r["initial"][a][f] = {key: [sum(z), len(z)] for key, z in cells.items()}
            if a == "off":
                check(
                    r["initial"][a]["session"] == r["final_session"][a],
                    dim + " summary retrieval mismatch",
                )
        r["subsets"] = {}
        for f in ("full_phrase", "turn_id", "session"):

            def old_only(x, a):
                return x[a]["old"][f] and not x[a]["new"][f]

            groups = {
                "became_old_only": lambda x: old_only(x, "on") and not old_only(x, "off"),
                "gained_new": lambda x: x["on"]["new"][f] and not x["off"]["new"][f],
                "lost_new": lambda x: x["off"]["new"][f] and not x["on"]["new"][f],
                "both_have_new": lambda x: x["off"]["new"][f] and x["on"]["new"][f],
                "neither_has_new": lambda x: not (x["off"]["new"][f] or x["on"]["new"][f]),
            }
            r["subsets"][f] = {
                g: pair([p for p, x in zip(pairs, first) if fn(x)], False) for g, fn in groups.items()
            }
            if f == "full_phrase":

                def aligned(x):
                    return all(x["off"][key]["alignable"] for key in ("old", "new"))

                r["both_phrases_alignable_n"] = sum(aligned(x) for x in first)
                r["alignable_only"] = {
                    g: pair([p for p, x in zip(pairs, first) if aligned(x) and fn(x)], False)
                    for g, fn in groups.items()
                }
        focus = []
        by_transition = defaultdict(list)
        for x, (u, v), c in zip(first, pairs, cases):
            item = {
                "task": x["task"],
                "type": c["type"],
                "dimension": k,
                "off": u,
                "on": v,
                "delta": v - u,
                "old_q_overlap": x["overlap"]["old"],
                "new_q_overlap": x["overlap"]["new"],
            }
            for arm in ("off", "on"):
                for f in ("full_phrase", "turn_id", "session"):
                    item[arm + "_" + f] = (
                        "+".join(key for key in ("old", "new") if x[arm][key][f]) or "none"
                    )
            allrows.append(item)
            if k == "PA":
                match = "new" in item["on_full_phrase"] and "new" not in item["off_full_phrase"]
                label = "already_cited_turn" if "new" in item["off_turn_id"] else "new_turn"
            else:
                match = item["on_full_phrase"] == "old" and item["off_full_phrase"] != "old"
                label = "lost_new" if "new" in item["off_full_phrase"] else "neither_to_old"
            if match:
                by_transition[label].append((u, v))
                focus.append((c["passes"]["tiered-summary"][i], v))
        r["focus_by_transition"] = {key: pair(v, False) for key, v in by_transition.items()}
        r["focus_vs_repeat_summary"] = pair(focus, False)
        r["focus"] = r["subsets"]["full_phrase"]["gained_new" if k == "PA" else "became_old_only"]
        r["outside_focus"] = {
            x: r[x] - r["focus"][x] for x in ("n", "wins", "losses", "off_correct", "on_correct", "net")
        }
        result["by_dimension"][k] = r
    for dim, p in holm({k: v["p_mcnemar_exact"] for k, v in result["by_dimension"].items()}).items():
        result["by_dimension"][dim]["p_holm_3_dims"] = p
    result["combined_sr_pr"] = {
        k: {
            m: sum(result["by_dimension"][i][k][m] for i in ("SR", "PR"))
            for m in ("n", "wins", "losses", "off_correct", "on_correct", "net")
        }
        for k in ("focus", "outside_focus")
    }
    result["overall"] = pair([(x["off"], x["on"]) for x in allrows], False)
    result["all_three"] = pair([(int(all(c["passes"][OFF])), int(all(c["passes"][ON]))) for c in cases])
    result["pattern_counts"] = dict(
        Counter(
            "".join(map(str, c["passes"][OFF])) + "->" + "".join(map(str, c["passes"][ON]))
            for c in cases
        )
    )
    result["stages"] = {
        "initial": "offline first retrieval only",
        "final_session": "published marginal counts [correct,n], not linked to individual traces",
    }
    return result, sorted(allrows, key=lambda x: x["task"])


def main(out):
    src, diag, first = validate()
    stats, rows_out = audit(src["per_scenario"], diag, first)
    ref = next(r for r in src["paired"] if r["condition"] == ON and r["reference"] == OFF)
    check(math.isclose(stats["overall"]["pp"] / 100, ref["delta"]), "Delta mismatch")
    check(
        all(abs(x - y * 100) < 1e-5 for x, y in zip(stats["ci95_pp"]["overall"], ref["delta_ci95"])),
        "CI mismatch",
    )
    out.mkdir(exist_ok=True, parents=True)
    dump(out / "paired.json", stats)
    with (out / "probes.jsonl").open("w", encoding="utf-8") as f:
        for r in rows_out:
            f.write(json.dumps(r) + "\n")
    primary = []
    for j in CASES:
        c = src["per_scenario"][j]
        shard = sum(x["type"] == c["type"] for x in src["per_scenario"][:j]) % 10
        primary.append(
            {
                "scenario_id": c["scenario_id"],
                "type": c["type"],
                "shard": f"s{shard:02d}",
                "off": c["passes"][OFF],
                "on": c["passes"][ON],
            }
        )
    dump(out / "review9.json", primary)
    print("Verified 8 arms, 400 scenarios, 1200 paired scores and 2400 initial retrievals.")
    for k, r in stats["by_dimension"].items():
        print(
            k,
            r["off_correct"],
            r["on_correct"],
            r["pp"],
            stats["ci95_pp"][k],
            r["p_mcnemar_exact"],
            r["p_holm_3_dims"],
        )
        print(
            r["overlap"],
            r["both_phrases_alignable_n"],
            r["alignable_only"]["became_old_only" if k != "PA" else "gained_new"],
        )
    print(stats["overall"], stats["ci95_pp"], stats["all_three"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=HERE / "results")
    main(p.parse_args().out)
