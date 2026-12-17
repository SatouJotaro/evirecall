"""Prepare the pinned public Travel requests as EviRecall TaskInput records and validate group order."""

import argparse
import hashlib
import json
import re
import sys
import tempfile
import types
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PIN = json.loads((HERE / "source.json").read_text(encoding="utf-8"))
TOOLS = ("RestaurantSearch", "AccommodationSearch")
DAY = {
    "days",
    "current_city",
    "transportation",
    "breakfast",
    "attraction",
    "lunch",
    "dinner",
    "accommodation",
}


def check_inputs(root, file):
    if hashlib.sha256(file.read_bytes()).hexdigest() != PIN["hf_sha256"]:
        raise ValueError("Unexpected Travel revision")
    if not root:
        return
    for f, h in PIN["blob_sha1"].items():
        if not f.endswith(".py") and not f.endswith(".csv"):
            raise ValueError(f)
        b = (root / f).read_bytes()
        if hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest() != h:
            raise ValueError("Version mismatch " + f)


def name_of(query):
    m = re.match(r"I am (\w+)\.", query)
    if not m:
        raise ValueError("Missing traveler")
    return m[1]


def separate(row):
    b = row["base_person"]
    if set(b) != {"name", "query", "daily_plans"} or any(set(d) != DAY for d in b["daily_plans"]):
        raise ValueError("Unexpected public fields")
    if not row["questions"] or len({b["name"], *(name_of(q) for q in row["questions"])}) != 1 + len(
        row["questions"]
    ):
        raise ValueError("Ambiguous traveler")
    return {"id": row["id"], "base_person": deepcopy(b), "questions": list(row["questions"])}


def iter_requests(public):
    """Yield only this traveler's request and the public anchor. Writebacks are run-specific."""
    from evirecall.contracts import Observation, TaskInput

    if set(public) != {"id", "base_person", "questions"}:
        raise ValueError("Only public inputs may reach the planner")
    group = f"travel-{public['id']}"
    first = Observation(
        group + "-base",
        json.dumps(public["base_person"], ensure_ascii=False),
        "environment",
        None,
        source_time_raw="base",
    )
    for i, q in enumerate(public["questions"], 1):
        tid = f"{group}-round{i:02d}"
        yield TaskInput("memoryarena-travel", tid, group, tid, q, (first,), tools=TOOLS)


def to_submission(tasks, plans):
    """Map one submitted plan per task to the upstream group format. Missing or failed tasks need an explicit empty plan."""
    if set(plans) != {t.task_id for t in tasks}:
        raise ValueError("Missing or extra task")
    groups = defaultdict(list)
    for task in tasks:
        i = len(groups[task.group_id]) + 1
        if task.task_id != f"{task.group_id}-round{i:02d}":
            raise ValueError("Sequence mismatch")
        plan = plans[task.task_id]
        if not isinstance(plan, list):
            raise ValueError("Expected plan list")
        groups[task.group_id].append({"person_idx": i, "name": name_of(task.query), "plan": plan})
    return [{"id": int(g.removeprefix("travel-")), "persons": values} for g, values in groups.items()]


def lines(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()


def prepare(file, folder):
    from evirecall.tasks.loading import load_tasks

    check_inputs(None, file)
    rows = [json.loads(s) for s in file.read_text(encoding="utf-8").splitlines() if s]
    if [r["id"] for r in rows] != list(range(1, len(rows) + 1)):
        raise ValueError("Group order")
    if any(len(r["answers"]) != len(r["questions"]) for r in rows):
        raise ValueError("Missing sessions")
    files = {
        "public/tasks.jsonl": lines(asdict(t) for r in rows for t in iter_requests(separate(r))),
        "evaluator/references.jsonl": lines(rows),
    }
    folder.mkdir(parents=True, exist_ok=False)
    for k, v in files.items():
        (folder / k).parent.mkdir(exist_ok=True)
        (folder / k).write_bytes(v)
    tasks = load_tasks(folder / "public/tasks.jsonl")
    if len(tasks) != sum(len(r["questions"]) for r in rows):
        raise ValueError("Incomplete tasks")
    summary = {
        "dataset": "memoryarena-travel",
        "group_count": len(rows),
        "task_count": len(tasks),
        "sessions_per_group": dict(sorted(Counter(len(r["questions"]) for r in rows).items())),
        "days_per_group": dict(
            sorted(Counter(len(r["base_person"]["daily_plans"]) for r in rows).items())
        ),
        "source_sha256": PIN["hf_sha256"],
        "revision": PIN["hf_commit"],
        "artifact_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
        "mode": "input conversion only; shared tools in the offline pilot are restaurants and accommodations",
    }
    (folder / "manifest.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary, tasks


def score_copy_control(tasks, folder):
    # A deliberate negative control. Copy the public anchor for every request without any editing.
    result = to_submission(
        tasks, {t.task_id: json.loads(t.events[0].text)["daily_plans"] for t in tasks}
    )
    submission = folder / "copy-control.jsonl"
    submission.write_bytes(lines(result))
    refs = [
        json.loads(s)
        for s in (folder / "evaluator/references.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    offline = types.ModuleType("datasets")
    offline.load_dataset = None
    with patch.dict(sys.modules, {"datasets": offline}):
        from env.env_systems.travel_planner_env import data_loader
        from env.env_systems.travel_planner_env import eval as judge

        with patch.object(data_loader, "load_dataset", return_value=refs):
            gt, base, _ = judge.load_ground_truth()
            predictions = judge.load_submissions(str(submission))
            if set(gt) != set(predictions) or len(predictions) != len(tasks):
                raise ValueError("Incomplete control")
            scores = judge.evaluate(str(submission))
            passed = {k for k, v in gt.items() if judge.check_person_full_pass(v, predictions[k])}
            slots = {k: judge.find_constraint_slots(gt, base, *k) for k in gt}
            unchanged = {k for k, v in slots.items() if not v}
            # Asymmetric SequenceMatcher: the upstream detector uses (base, target),
            # and the scorer uses (target, submitted). Copying the base can flip the threshold.
            flips = []
            for k, changed in slots.items():
                for day, slot in sorted(changed):
                    if judge.check_slot_pass(gt[k], predictions[k], day, slot):
                        x = judge.get_day(base[k[0]], day)[slot]
                        y = judge.get_day(gt[k], day)[slot]
                        if not judge.similarity(x, y) < judge.SIM_TH <= judge.similarity(y, x):
                            raise ValueError("Unexpected copy-only credit")
                        flips.append([*k, day, slot, judge.similarity(x, y), judge.similarity(y, x)])
            return {
                "policy": "copy public anchor verbatim, no planning or model calls",
                "persons": len(gt),
                "persons_passed": len(passed),
                "persons_without_changed_slots": len(unchanged),
                "same_set": passed == unchanged,
                "changed_slot_count": sum(map(len, slots.values())),
                "asymmetric_slot_passes": len(flips),
                "persons_with_asymmetric_passes": len({(s[0], s[1]) for s in flips}),
                "example_group_person_day_slot_forward_reverse": flips[:3],
                "upstream_scores_pct": scores,
            }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--travel", type=Path, required=True)
    p.add_argument("--arena", type=Path, help="Optional upstream checkout to score a copy-only control")
    p.add_argument(
        "--private", type=Path, help="New, local-only preparation directory. Default is temporary."
    )
    p.add_argument("--out", type=Path, default=HERE / "results/inputs.json")
    a = p.parse_args()
    sys.path.insert(0, str(a.repo.resolve()))
    with tempfile.TemporaryDirectory() as tmp:
        dest = a.private or Path(tmp) / "prepared"
        info, items = prepare(a.travel, dest)
        if a.arena:
            check_inputs(a.arena, a.travel)
            sys.path.insert(0, str(a.arena.resolve()))
            info["copy_control"] = score_copy_control(items, dest)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        print(info["group_count"], "groups", info["task_count"], "rounds")
