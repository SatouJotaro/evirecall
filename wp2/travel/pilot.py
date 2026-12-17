"""One offline MemoryArena Travel integration fixture, group 1. No language model.
Rule predicates were manually translated from eight public requests. Not a general task solver.
The official evaluator sees the original answers only after all submissions have been written.
"""

import argparse
import hashlib
import json
import sys
import time
import types
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if __package__:
    from .adapter import PIN, check_inputs, iter_requests, name_of, separate
else:
    from adapter import PIN, check_inputs, iter_requests, name_of, separate
NAMES = ["Eric", "Emma", "Bart", "Zoey", "Noah", "Aurora", "Emily", "Mary"]

PREFIX = "env/env_systems/travel_planner_env"


def load_first(file):
    with file.open(encoding="utf-8") as fh:
        return json.loads(next(fh))


def rule_plan(name, base, prior, venues, rooms, log):
    """Manually encoded public constraints for ID 1. Use each database's original order as tie break."""
    plan = deepcopy(base["daily_plans"])

    def assign(day, slot, value):
        plan[day - 1][slot] = value

    def share(day, slot, other):
        assign(day, slot, prior(other)[day - 1][slot])

    def food(person, day, slot):
        return venues[prior(person)[day - 1][slot]]["Average Cost"]

    def room(person, day):
        return rooms[prior(person)[day - 1]["accommodation"]]

    def choose(day, slot, opts):
        # Keep the public base slot on an empty match, and explicitly retain the failure.
        log.append({"day": day, "slot": slot, "candidates": len(opts), "fallback": not opts})
        if opts:
            assign(day, slot, opts[0])

    def meal(day, slot, low=0, high=float("inf"), need=(), rating=(0, 10)):
        choose(
            day,
            slot,
            [
                v
                for v, r in venues.items()
                if low <= r["Average Cost"] <= high
                and set(need) <= set(s.strip() for s in r["Cuisines"].split(","))
                and rating[0] - 1e-8 <= r["Aggregate Rating"] <= rating[1] + 1e-8
            ],
        )

    def stay(day, fn):
        choose(day, "accommodation", [s for s, r in rooms.items() if fn(r)])

    price = "price"
    stars = "review rate number"
    kind = "room type"
    rules = "house_rules"
    if name == "Eric":
        meal(2, "breakfast", 67.6, 80.4, ("Desserts", "Bakery"))
        meal(2, "dinner", 70.3, 81.7, ("Mexican",))
        meal(3, "lunch", 67.8, 76.2, rating=(4.6, 5.2))
        meal(3, "dinner", 22.3, 41.7, ("Desserts", "French"))
    elif name == "Emma":
        share(1, "accommodation", "Eric")
    elif name == "Bart":
        share(1, "accommodation", "Emma")
        meal(2, "dinner", 63.9, 88.1, ("BBQ", "Mexican", "Seafood"))
        e = room("Emma", 1)
        stay(2, lambda r: r[price] >= e[price] * 1.2 and r[stars] > e[stars] and r[kind] != e[kind])
        meal(3, "lunch", 22, 42, ("Desserts", "Tea", "French"))
    elif name == "Zoey":
        share(2, "lunch", "Jennifer")
        share(2, "dinner", "Bart")
        e = room("Eric", 2)
        stay(2, lambda r: abs(r[price] - e[price]) <= 150 and r[stars] < e[stars])
        share(3, "lunch", "Eric")
    elif name == "Noah":
        meal(1, "dinner", low=food("Zoey", 3, "lunch") * 1.1, need=("Cafe",))
        stay(1, lambda r: "No pets" in r[rules] and 4.8 <= r[stars] <= 5.2)
        meal(2, "dinner", high=food("Emma", 3, "dinner") - 1e-6, need=("Tea",))
        share(3, "dinner", "Eric")
    elif name == "Aurora":
        z = room("Zoey", 1)
        stay(
            1,
            lambda r: abs(r[stars] - z[stars]) <= 0.3
            and r[price] >= z[price] * 1.2
            and "No parties" in r[rules]
            and "No parties" in z[rules],
        )
        share(2, "breakfast", "Bart")
        meal(2, "dinner", low=food("Eric", 1, "dinner") * 1.3, need=("BBQ",))
        share(2, "accommodation", "Emma")
    elif name == "Emily":
        e = room("Emma", 2)
        stay(1, lambda r: r[kind] == e[kind] and abs(r[stars] - e[stars]) <= 0.3 and r[price] > e[price])
        b = room("Bart", 1)
        stay(2, lambda r: r[kind] == b[kind] and r[price] < b[price] and abs(r[stars] - b[stars]) <= 1)
    elif name == "Mary":
        share(2, "dinner", "Noah")
        e = room("Emily", 2)
        stay(
            2,
            lambda r: r[price] >= e[price] + 50
            and r[kind] == e[kind]
            and "No children under 10" in r[rules]
            and "No children under 10" in e[rules],
        )
        v = venues[prior("Aurora")[2]["lunch"]]
        rate = v["Aggregate Rating"]
        meal(3, "dinner", high=v["Average Cost"] * 0.5, rating=(rate - 0.5, rate + 0.5))
    else:
        raise ValueError(name)
    return plan


def execute(public, toolset, arm):
    from evirecall.contracts import MemoryScope, Observation, RetrievalBudget
    from evirecall.memory.tiered import make_evirecall_memory

    start = time.monotonic()
    if public["id"] != 1 or "answers" in public or len(public["questions"]) != 8:
        raise ValueError("Expected group 1 public input only")
    base = public["base_person"]
    group = f"travel-{public['id']}"
    city = base["daily_plans"][1]["current_city"]
    previous = {}
    receipts = {}
    outcome = []
    trace = []
    memory = make_evirecall_memory()
    memory.reset(MemoryScope("wp2-pilot", arm, "memoryarena-travel", group))
    requests = list(iter_requests(public))
    first = requests[0].events[0]

    def earlier(person, rec):
        if person == base["name"]:
            rec.append({"requested": person, "resolved": person, "source": first.source_id})
            return base["daily_plans"]
        if person not in previous:
            raise ValueError("Not yet observed")
        if arm != "base_only":
            packet = memory.retrieve(person, RetrievalBudget(8, 8000))
            for item in packet.items:
                if previous[person] in item.source_ids:
                    try:
                        stored = json.loads(item.text)
                    except ValueError:
                        continue
                    if stored["name"] == person:
                        rec.append({"requested": person, "resolved": person, "source": previous[person]})
                        return stored["plan"]
        rec.append(
            {"requested": person, "resolved": base["name"], "fallback": True, "source": first.source_id}
        )
        return base["daily_plans"]

    try:
        for i, task in enumerate(requests, 1):
            tid = task.task_id
            question = task.query
            name = name_of(question)
            if name != NAMES[i - 1]:
                raise ValueError("Unexpected order")
            deps, log = [], []

            def db(tool, col):
                if tool not in task.tools:
                    raise ValueError("Tool out of scope")
                data = toolset[tool].run(city=city)
                return {row[col].strip() + ", " + city: row for row in data.to_dict("records")}

            venues = db("RestaurantSearch", "Name")
            rooms = db("AccommodationSearch", "NAME")
            plan = rule_plan(name, base, lambda who: earlier(who, deps), venues, rooms, log)
            # Supplemental paired stress test. The only injected defect is in the stored
            # working copy, never in the confirmed first plan or the dataset. Verify the
            # joining traveler's actual proposal against that immutable receipt.
            steps = []
            if name == "Zoey" and arm in ("inject", "repair"):
                actual = plan[2]["lunch"]
                steps.append(
                    {"op": "propose", "source": previous["Eric"], "slot": "day3.lunch", "value": actual}
                )
                if arm == "repair":
                    source, approved = receipts["Eric"]
                    check = approved[2]["lunch"]
                    steps.append(
                        {
                            "op": "check_original",
                            "source": source,
                            "value": check,
                            "different": actual != check,
                        }
                    )
                    if actual != check:
                        plan[2]["lunch"] = check
                        steps.append(
                            {"op": "revise", "slot": "day3.lunch", "source": source, "value": check}
                        )
            if name == "Noah":
                steps.append(
                    {
                        "op": "determine_dinner",
                        "slot": "day1.dinner",
                        "value": plan[0]["dinner"],
                        "price_reference": deps[0]["source"],
                        "rule": "Cafe >= 1.1 x Zoey day3 lunch",
                    }
                )
            result = {"person_idx": i, "name": name, "plan": plan}
            outcome.append(result)
            oid = f"{group}-s{i:06d}-t000000"
            previous[name] = oid
            if arm != "base_only":
                stored = deepcopy(result)
                if arm in ("inject", "repair") and name == "Eric":
                    receipts[name] = (oid + "-receipt", deepcopy(plan))
                    stored["plan"][2]["lunch"] = base["daily_plans"][2]["lunch"]
                    steps.append(
                        {
                            "op": "injected_stale_copy",
                            "slot": "day3.lunch",
                            "source": first.source_id,
                            "original_id": receipts[name][0],
                            "confirmed": plan[2]["lunch"],
                            "stored": stored["plan"][2]["lunch"],
                        }
                    )
                memory.observe(
                    Observation(
                        oid, json.dumps(stored, ensure_ascii=False), "planner", None, source_time_raw=tid
                    )
                )
            trace.append(
                {
                    "task_id": tid,
                    "condition": arm,
                    "person": name,
                    "base": first.source_id,
                    "query_sha256": hashlib.sha256(question.encode()).hexdigest(),
                    "tools": [
                        {"name": tool, "city": city, "rows": n}
                        for tool, n in zip(task.tools, [len(venues), len(rooms)])
                    ],
                    "dependencies": deps,
                    "selections": log,
                    "steps": steps,
                    "output_id": oid,
                    "plan_sha256": hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest(),
                }
            )
    finally:
        memory.close()
    return {"id": 1, "persons": outcome}, trace, round(time.monotonic() - start, 4)


def evaluate(path, row):
    # Feed exactly one local test row to the upstream loader, avoiding the optional network SDK.
    from env.env_systems.travel_planner_env import data_loader
    from env.env_systems.travel_planner_env import eval as scorer

    if len(row["answers"]) != 8:
        raise ValueError("Incomplete reference")
    with patch.object(data_loader, "load_dataset", return_value=[row]):
        stats = scorer.evaluate(str(path))
        gt, base, _ = scorer.load_ground_truth()
        predictions = scorer.load_submissions(str(path))
        if set(predictions) != set(gt):
            raise ValueError("Incomplete group")
        details = []
        for key, plan in predictions.items():
            changed = sorted(scorer.find_constraint_slots(gt, base, *key))
            failures = [
                (day, slot)
                for day, slot in changed
                if not scorer.check_slot_pass(gt[key], plan, day, slot)
            ]
            details.append(
                {
                    "name": NAMES[key[1] - 1],
                    "full_pass": scorer.check_person_full_pass(gt[key], plan),
                    "changed_slots": len(changed),
                    "missed_slots": failures,
                }
            )
    return stats, details


def main(args):
    check_inputs(args.arena, args.travel)
    sys.path[:0] = [str(args.repo.resolve()), str(args.arena.resolve())]
    from env.env_systems.travel_planner_env.tools.accommodations import Accommodations
    from env.env_systems.travel_planner_env.tools.restaurants import Restaurants

    db = args.arena / PREFIX / "database"
    tools = {
        "RestaurantSearch": Restaurants(str(db / "restaurants/clean_restaurant_2022.csv")),
        "AccommodationSearch": Accommodations(str(db / "accommodations/clean_accommodations_2022.csv")),
    }
    public = separate(load_first(args.travel))
    args.out.mkdir(exist_ok=True, parents=True)
    summary = {
        "group": public["id"],
        "base_person": "Jennifer",
        "sessions": 8,
        "upstream": PIN["commit"],
        "source": PIN["hf_sha256"],
        "policy": "public group-1 hand-coded rules; two local tools; no LLM",
        "api_calls": 0,
        "api_cost": 0,
        "unmodified": ["base_only", "history"],
        "custom_fault_injection": ["inject", "repair"],
        "arms": {},
    }
    with TemporaryDirectory() as tmp:
        submissions = {}
        for arm in ("base_only", "history", "inject", "repair"):
            pred, trace, elapsed = execute(public, tools, arm)
            output = Path(tmp) / f"{arm}.jsonl"
            output.write_text(json.dumps(pred) + "\n", encoding="utf-8")
            submissions[arm] = output
            (args.out / f"{arm}_trace.jsonl").write_text(
                "".join(json.dumps(x) + "\n" for x in trace), encoding="utf-8"
            )
            if args.private:
                args.private.mkdir(exist_ok=True, parents=True)
                (args.private / output.name).write_bytes(output.read_bytes())
            refs = [d for r in trace for d in r["dependencies"] if d["requested"] != "Jennifer"]
            summary["arms"][arm] = {
                "trace_sessions": len(trace),
                "local_tool_calls": sum(len(x["tools"]) for x in trace),
                "elapsed_s_no_setup_or_judge": elapsed,
                "lookup_requests": len(refs),
                "resolved_from_history": sum(not d.get("fallback") for d in refs),
                "empty_selection": sum(x["fallback"] for r in trace for x in r["selections"]),
                "submission_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            }
        # Evaluation starts after all arms finish. The shim only replaces data access.
        shim = types.ModuleType("datasets")
        shim.load_dataset = None
        with patch.dict(sys.modules, {"datasets": shim}):
            for arm, path in submissions.items():
                stats, details = evaluate(path, load_first(args.travel))
                summary["arms"][arm].update({"upstream_scores_pct": stats, "detail": details})
    (args.out / "pilot.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("arena", "travel", "repo"):
        p.add_argument("--" + k, required=True, type=Path)
    p.add_argument("--out", type=Path, default=HERE / "results")
    p.add_argument("--private", type=Path, help="Optional local-only prediction folder")
    main(p.parse_args())
