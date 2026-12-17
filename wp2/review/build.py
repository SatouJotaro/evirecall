"""Build an offline review page from selected STALE references. Keep output local."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def build(private, output):
    tasks = read(ROOT / "results/review9.json")
    evidence = read(private)
    info = read(ROOT / "inputs/provenance.json")
    scores = {
        r["task"]: r
        for r in map(
            json.loads, (ROOT / "results/probes.jsonl").read_text(encoding="utf-8").splitlines()
        )
    }
    packets = {
        r["task"]: r
        for r in map(
            json.loads, (ROOT / "inputs/first_retrieval.jsonl").read_text(encoding="utf-8").splitlines()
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
                        s for s in ("old", "new") if item["id"] in packets[tid][arm][s]["visible_ids"]
                    ]
        dataset["cases"][sid] = {**row, "type": case["type"], "shard": case["shard"]}
    packed = json.dumps(dataset, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    template = (ROOT / "review/template.html").read_text(encoding="utf-8")
    if template.count("__DATA__") != 1:
        raise ValueError("HTML template error")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template.replace("__DATA__", packed), encoding="utf-8")
    print("Built 9 cases and 54 evidence packets. Keep this page and annotation files local.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("private", type=Path)
    ap.add_argument("output", type=Path)
    a = ap.parse_args()
    build(a.private, a.output)
