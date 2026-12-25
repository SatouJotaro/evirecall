"""Build an offline review page from selected STALE references. Keep output local."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def add_review(dataset, ledger, reviewer):
    """Include the selected runs only. Strip all grades and rationales before serialisation."""
    if reviewer not in ("A", "B") or ledger.get("schema") != "wp2-audit-1":
        raise ValueError("Supply an A/B code and a full audit export")
    if (
        ledger.get("source_sha256") != [dataset["source"]]
        or ledger["missing"]
        or ledger["warnings"]
    ):
        raise ValueError("Check provenance, missing records and warnings")
    runs = {}
    for sid, case in dataset["cases"].items():
        for tid, probe in case["probes"].items():
            scores = probe["scores"]
            for short, arm in (("off", "evirecall-no-recovery"), ("on", "evirecall")):
                key = tid + "|" + arm
                row = ledger["rows"][key]
                if (row["task_id"], row["condition"], row["uid"], row["shard"]) != (
                    tid,
                    arm,
                    case["uid"],
                    case["shard"],
                ):
                    raise ValueError("Mismatched review record " + key)
                if row["judge"]["pass"] != scores[short] or not (
                    row["prediction"]
                    and row["events"]
                    and row["items"]
                    and row["status"] == "completed"
                ):
                    raise ValueError(
                        "Review needs complete records with matching grades " + key
                    )
                initial = next(
                    e["payload"]
                    for e in row["events"]
                    if e["operation"] == "memory.retrieve"
                )
                if initial["source_ids"] != [
                    source for it in probe[short] for source in it["ids"]
                ]:
                    raise ValueError(
                        "First retrieval differs from the selected replay " + key
                    )
                runs[key] = {
                    k: row[k] for k in ("prediction", "status", "events", "items")
                }
            probe["scores"] = {
                k: scores[k]
                for k in (
                    "old_q_overlap",
                    "new_q_overlap",
                    "off_session",
                    "on_session",
                    "off_full_phrase",
                    "on_full_phrase",
                )
            }
    if len(runs) != 54 or runs.keys() != ledger["rows"].keys():
        raise ValueError("Expected the 54 selected answers")
    digest = hashlib.sha256(json.dumps(runs, sort_keys=True).encode()).hexdigest()
    dataset.update(runs=runs, reviewer=reviewer, run_hash=digest)


def build(private, output, ledger=None, reviewer=None):
    tasks = read(ROOT / "results/review9.json")
    evidence = read(private)
    info = read(ROOT / "inputs/provenance.json")
    scores = {
        r["task"]: r
        for r in map(
            json.loads,
            (ROOT / "results/probes.jsonl").read_text(encoding="utf-8").splitlines(),
        )
    }
    packets = {
        r["task"]: r
        for r in map(
            json.loads,
            (ROOT / "inputs/first_retrieval.jsonl")
            .read_text(encoding="utf-8")
            .splitlines(),
        )
    }
    dataset = {"cases": {}, "source": info["sha256"]}
    for case in tasks:
        sid = case["scenario_id"]
        row = evidence[sid]
        if set(row["probes"]) != {f"{sid}-dim{i}" for i in range(1, 4)}:
            raise ValueError("Unexpected probes")
        for tid, val in row["probes"].items():
            val["scores"] = scores[tid]
            for arm in ("off", "on"):
                for item in val[arm]:
                    item["matches"] = [
                        s
                        for s in ("old", "new")
                        if item["id"] in packets[tid][arm][s]["visible_ids"]
                    ]
        dataset["cases"][sid] = {**row, "type": case["type"], "shard": case["shard"]}
    if ledger is not None or reviewer is not None:
        add_review(dataset, read(ledger), reviewer)
    packed = json.dumps(dataset, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    template = (ROOT / "review/template.html").read_text(encoding="utf-8")
    if template.count("__DATA__") != 1:
        raise ValueError("HTML template error")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template.replace("__DATA__", packed), encoding="utf-8")
    print(
        "Built 9 cases and 54 evidence packets. Keep this page and annotation files local."
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("private", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument(
        "--ledger", type=Path, help="Embed only these 54 runs without grades"
    )
    ap.add_argument("--reviewer", choices=("A", "B"), help="Independent reviewer code")
    a = ap.parse_args()
    if bool(a.ledger) != bool(a.reviewer):
        ap.error("--ledger and --reviewer must be used together")
    build(a.private, a.output, a.ledger, a.reviewer)
