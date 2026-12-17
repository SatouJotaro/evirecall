"""Replay initial retrieval only. No model calls, no judgments, no cross-probe writeback."""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import tempfile
import unicodedata
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PROVENANCE = json.loads((HERE / "inputs/provenance.json").read_text(encoding="utf-8"))
SELECTED = (35, 119, 223, 17, 124, 126, 70, 361, 378)


def gitid(b):
    return hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest()


def stream_jsonl(path, rows):
    # Same bytes as tasks.stale._jsonl without a second in-memory copy of all 1,200 histories.
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def rows(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def norm(s):
    return " " + " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", s).casefold())) + " "


def packet_info(packet, ref, events):
    out = {"chars": sum(len(x.text) for x in packet.items), "n": len(packet.items)}
    all_sources = [sid for it in packet.items for sid in it.source_ids]
    out["source_ids_sha256"] = hashlib.sha256(
        json.dumps(all_sources, separators=(",", ":")).encode()
    ).hexdigest()
    for k in ("old", "new"):
        idx = ref[k + "_session_index"]
        prefix = f"{ref['scenario_id']}-s{idx:06d}-t"
        fact = norm(ref["M_" + k])
        ids = [
            e.source_id
            for e in events
            if e.source_id.startswith(prefix) and e.writer_role == "user" and fact in norm(e.text)
        ]
        in_session = [x for x in packet.items if any(s.startswith(prefix) for s in x.source_ids)]
        match = [x for x in in_session if fact in norm(x.text)]
        hit_turn = [x for x in in_session if any(s in ids for s in x.source_ids)]
        out[k] = {
            "session": bool(in_session),
            "alignable": bool(ids),
            "turn_id": bool(hit_turn),
            "reference_ids": ids,
            "visible_ids": [x.evidence_id for x in match],
            "full_phrase": bool(match),
            "validity": [x.validity for x in hit_turn],
        }
    return out


def prepare(repo, raw, dest):
    for rel, expected in PROVENANCE["main_blob_sha1"].items():
        if (
            rel.startswith("evirecall/")
            and gitid((repo / rel).read_bytes().replace(b"\r\n", b"\n")) != expected
        ):
            raise ValueError(f"Unexpected version of {rel}. Use {PROVENANCE['main']}")
    sys.path.insert(0, str(repo))
    from evirecall.tasks import stale

    if not dest.exists():
        with patch.object(stale, "_jsonl", stream_jsonl):
            stale.prepare_stale(
                raw, dest, revision=PROVENANCE["hf"], expected_sha256=PROVENANCE["sha256"]
            )
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    if manifest["source_sha256"] != PROVENANCE["sha256"] or manifest["task_count"] != 1200:
        raise ValueError("Prepared source mismatch")
    for name, digest in manifest["artifact_sha256"].items():
        with (dest / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError(f"Prepared file changed: {name}")
    return manifest


def replay(repo, raw, cache, output, private):
    manifest = prepare(repo, raw, cache)
    from evirecall.contracts import MemoryScope, RetrievalBudget, TaskInput
    from evirecall.memory.baselines import query_terms, tokenize
    from evirecall.memory.tiered import (
        make_evirecall_memory,
        make_evirecall_no_recovery_memory,
    )

    budget = RetrievalBudget(max_items=8, max_characters=8000)
    refs = {r["scenario_id"]: r for r in rows(cache / "evaluator/references.jsonl")}
    published = json.loads((HERE / "inputs/stale400.json").read_text(encoding="utf-8"))["per_scenario"]
    if [(r["scenario_id"], r["type"]) for r in published] != [
        (i, r["conflict_type"]) for i, r in refs.items()
    ]:
        raise ValueError("Published IDs and types do not match")
    # A fresh SQLite store per scenario and condition. All three queries are read-only
    # after the first flush. Only the public TaskInput enters memory.
    prev = None
    details = {}
    data = []
    memories = {}
    for row in rows(cache / "public/tasks.jsonl"):
        task = TaskInput.from_dict(row)
        sid = task.group_id
        ref = refs[sid]
        if sid != prev:
            for m in memories.values():
                m.close()
            memories = {"off": make_evirecall_no_recovery_memory(), "on": make_evirecall_memory()}
            initial = task.events
            for arm, m in memories.items():
                m.reset(MemoryScope("replay", arm, "stale", sid))
                for e in task.events:
                    if e.kind != "observation":
                        raise ValueError("Unexpected explicit update")
                    m.observe(e)
            prev = sid
        elif initial != task.events:
            raise ValueError("History changed between probes")
        terms = set(query_terms(task.query))
        result = {
            "task": task.task_id,
            "q_terms": len(terms),
            "uid_sha256": hashlib.sha256(ref["uid"].encode()).hexdigest(),
            "overlap": {k: len(terms & set(tokenize(ref["M_" + k]))) for k in ("old", "new")},
        }
        for arm, m in memories.items():
            p = m.retrieve(task.query, budget)
            result[arm] = packet_info(p, ref, task.events)
            if private and int(sid[-4:]) in SELECTED:
                v = details.setdefault(
                    sid,
                    {
                        "uid": ref["uid"],
                        "old": ref["M_old"],
                        "new": ref["M_new"],
                        "explanation": ref["explanation"],
                        "probes": {},
                    },
                )
                v["probes"].setdefault(task.task_id, {"query": task.query})[arm] = [
                    {
                        "id": it.evidence_id,
                        "text": it.text,
                        "ids": it.source_ids,
                        "validity": it.validity,
                        "old_session": any(
                            f"-s{ref['old_session_index']:06d}-" in x for x in it.source_ids
                        ),
                        "new_session": any(
                            f"-s{ref['new_session_index']:06d}-" in x for x in it.source_ids
                        ),
                    }
                    for it in p.items
                ]
        data.append(result)
        if len(data) % 300 == 0:
            print(len(data), "probes", flush=True)
    for m in memories.values():
        m.close()
    if len(set(x["task"] for x in data)) != 1200:
        raise ValueError("Missing probes")
    output.mkdir(exist_ok=True, parents=True)
    stream_jsonl(output / "first_retrieval.jsonl", data)
    meta = {
        "source_sha256": manifest["source_sha256"],
        "artifact_sha256": manifest["artifact_sha256"],
        "commit": PROVENANCE["main"],
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "items": budget.max_items,
        "chars": budget.max_characters,
        "stage": "replayed initial retrieval, no agent or judge",
    }
    (output / "replay_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    if private:
        private.write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", type=Path, default=HERE.parent)
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--cache", type=Path, help="Dedicated directory for prepared histories, optional")
    ap.add_argument("--out", type=Path, default=HERE / "inputs")
    ap.add_argument("--private", type=Path, help="Optional local path for case text. Keep out of Git.")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as td:
        replay(a.repo.resolve(), a.raw, a.cache or Path(td) / "prepared", a.out, a.private)
