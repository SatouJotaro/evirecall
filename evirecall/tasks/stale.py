"""Offline STALE dataset preparation with strict public/evaluator isolation and LME overlap audit."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
import shutil
import tempfile
from typing import Any

STALE_TYPES = ("T1", "T2")
STALE_DIMS = ("dim1", "dim2", "dim3")
OFFICIAL_COMMIT = "ea7d391103a151927cd29d2f01d87597a782bdcb"


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _string(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _date(value: Any) -> str:
    _string(value, "timestamp")
    for pattern in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            datetime.strptime(value, pattern)
            return value
        except ValueError:
            pass
    raise ValueError(f"unsupported or malformed STALE timestamp: {value!r}")


def _json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def _publish(output_dir: str | Path, writer) -> dict[str, Any]:
    target = Path(output_dir)
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".stale-", dir=target.parent))
    try:
        result = writer(staging)
        if target.exists():
            raise FileExistsError(target)
        staging.rename(target)
        return result
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def _audit_lme_overlap(
    stale_all_fps: set[str],
    stale_rel_fps: set[str],
    lme_inventory_path: str | Path | None,
) -> dict[str, Any] | None:
    if lme_inventory_path is None:
        return None
    inv_path = Path(lme_inventory_path)
    if not inv_path.is_file():
        raise FileNotFoundError(inv_path)
    lme_items = json.loads(inv_path.read_text(encoding="utf-8"))["items"]
    lme_all = {fp for item in lme_items for fp in item["session_fingerprints"]}
    lme_ev = {fp for item in lme_items for fp in item["evidence_fingerprints"]}
    return {
        "lme_inventory_sha256": _sha(inv_path),
        "stale_unique_sessions": len(stale_all_fps),
        "stale_relevant_sessions": len(stale_rel_fps),
        "shared_with_lme_all_sessions": len(stale_all_fps & lme_all),
        "shared_with_lme_evidence_sessions": len(stale_all_fps & lme_ev),
        "stale_relevant_shared_with_lme_all": len(stale_rel_fps & lme_all),
    }


def prepare_stale(
    source_path: str | Path,
    output_dir: str | Path,
    *,
    revision: str,
    expected_sha256: str | None = None,
    lme_inventory_path: str | Path | None = None,
) -> dict[str, Any]:
    """Convert raw STALE JSON into neutral public tasks (3 probes/scenario) and isolated evaluator references."""
    _string(revision, "revision")
    raw = Path(source_path).read_bytes()
    source_hash = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and source_hash != expected_sha256:
        raise ValueError("STALE source SHA-256 mismatch")

    parsed = json.loads(raw)
    rows = parsed["data"] if isinstance(parsed, dict) and isinstance(parsed.get("data"), list) else parsed
    if not isinstance(rows, list) or not rows:
        raise ValueError("STALE source must be a nonempty JSON list")

    tasks: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    inventory: list[dict[str, Any]] = []
    uids: set[str] = set()
    type_counts: dict[str, int] = {t: 0 for t in STALE_TYPES}
    stale_all_fps: set[str] = set()
    stale_rel_fps: set[str] = set()

    for ordinal, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError("STALE scenario must be a JSON object")
        uid = _string(row.get("uid"), "uid")
        if uid in uids:
            raise ValueError(f"Duplicate STALE uid: {uid}")
        uids.add(uid)
        conflict_type = _string(row.get("type", row.get("conflict_type")), "type")
        if conflict_type not in STALE_TYPES:
            raise ValueError(f"Unknown STALE conflict type: {conflict_type}")
        type_counts[conflict_type] += 1

        m_old = _string(row.get("M_old") or row.get("old_info"), "M_old")
        m_new = _string(row.get("M_new"), "M_new")
        explanation = _string(row.get("explanation", ""), "explanation")
        probes = row.get("probing_queries")
        if not isinstance(probes, dict):
            raise ValueError(f"Missing probing_queries for uid={uid}")
        queries = {dim: _string(probes.get(f"{dim}_query"), f"{dim}_query") for dim in STALE_DIMS}

        sessions = row.get("haystack_session")
        timestamps = row.get("timestamps")
        rel_indices = row.get("relevant_session_index")
        if not isinstance(sessions, list) or not isinstance(timestamps, list) or not sessions:
            raise ValueError(f"Invalid haystack_session or timestamps for uid={uid}")
        if len(sessions) != len(timestamps):
            raise ValueError(f"Misaligned haystack_session/timestamps for uid={uid}")
        if not isinstance(rel_indices, list) or not rel_indices:
            raise ValueError(f"Invalid relevant_session_index for uid={uid}")
        for idx in rel_indices:
            if type(idx) is not int or not (0 <= idx < len(sessions)):
                raise ValueError(f"Out-of-range relevant_session_index {idx} for uid={uid}")

        scenario_id = f"stale-s{ordinal:04d}"
        events: list[dict[str, Any]] = []
        session_fps: list[str] = []
        rel_fps: list[str] = []
        rel_set = set(rel_indices)

        for sess_idx, (sess_turns, sess_time) in enumerate(zip(sessions, timestamps)):
            _date(sess_time)
            if not isinstance(sess_turns, list) or not sess_turns:
                raise ValueError(f"Empty session {sess_idx} in uid={uid}")
            clean: list[dict[str, str]] = []
            for turn_idx, turn in enumerate(sess_turns):
                if not isinstance(turn, dict) or turn.get("role") not in ("user", "assistant", "system", "tool"):
                    raise ValueError(f"Invalid turn role in uid={uid} s{sess_idx} t{turn_idx}")
                if not isinstance(turn.get("content"), str):
                    raise ValueError(f"Turn content must be text in uid={uid} s{sess_idx} t{turn_idx}")
                clean.append({"role": turn["role"], "content": turn["content"]})
                events.append({
                    "source_id": f"{scenario_id}-s{sess_idx:06d}-t{turn_idx:06d}",
                    "text": turn["content"],
                    "writer_role": turn["role"],
                    "timestamp": None,
                    "source_time_raw": sess_time,
                    "kind": "observation",
                })
            fp = _digest(clean)
            session_fps.append(fp)
            stale_all_fps.add(fp)
            if sess_idx in rel_set:
                rel_fps.append(fp)
                stale_rel_fps.add(fp)

        query_time = timestamps[-1]
        dim_task_ids: dict[str, str] = {}
        for dim in STALE_DIMS:
            tid = f"{scenario_id}-{dim}"
            dim_task_ids[dim] = tid
            # Public task contains ONLY neutral IDs, public haystack, and probing query.
            # Gold M_old, M_new, explanation, uid, conflict_type, relevant_session_index are strictly excluded.
            tasks.append({
                "task_id": tid,
                "dataset": "stale",
                "group_id": scenario_id,
                "session_id": f"{tid}-query",
                "query": queries[dim],
                "query_time": query_time,
                "events": events,
                "tools": [],
            })

        references.append({
            "scenario_id": scenario_id,
            "uid": uid,
            "conflict_type": conflict_type,
            "M_old": m_old,
            "M_new": m_new,
            "explanation": explanation,
            "relevant_session_index": list(rel_indices),
            "old_session_index": int(min(rel_indices)),
            "new_session_index": int(max(rel_indices)),
            "probing_queries": {f"{dim}_query": queries[dim] for dim in STALE_DIMS},
            "task_ids": dim_task_ids,
        })
        inventory.append({
            "scenario_id": scenario_id,
            "original_ordinal": ordinal,
            "uid": uid,
            "conflict_type": conflict_type,
            "turn_count": len(events),
            "session_count": len(sessions),
            "relevant_session_fingerprints": sorted(set(rel_fps)),
            "session_fingerprints": sorted(set(session_fps)),
        })

    overlap = _audit_lme_overlap(stale_all_fps, stale_rel_fps, lme_inventory_path)
    manifest: dict[str, Any] = {
        "format_version": 1,
        "dataset": "stale",
        "official_commit": OFFICIAL_COMMIT,
        "revision": revision,
        "source_sha256": source_hash,
        "scenario_count": len(references),
        "task_count": len(tasks),
        "type_counts": type_counts,
        "timezone_policy": "unknown; original YYYY-MM-DD HH:MM strings retained in source_time_raw",
        "longmemeval_overlap_audit": overlap,
        "public_tasks": "public/tasks.jsonl",
        "evaluator_references": "evaluator/references.jsonl",
        "inventory": "inventory.json",
    }

    def write(directory: Path) -> dict[str, Any]:
        _jsonl(directory / "public/tasks.jsonl", tasks)
        _jsonl(directory / "evaluator/references.jsonl", references)
        _json(directory / "inventory.json", {"source_sha256": source_hash, "items": inventory})
        manifest["artifact_sha256"] = {
            name: _sha(directory / name)
            for name in ("public/tasks.jsonl", "evaluator/references.jsonl", "inventory.json")
        }
        _json(directory / "manifest.json", manifest)
        return manifest

    return _publish(output_dir, write)


def sample_stale(
    prepared_dir: str | Path,
    output_dir: str | Path,
    *,
    per_type: int = 20,
    seed: int = 0,
) -> dict[str, Any]:
    """Deterministically sample a stratified T1/T2 subset (3 probing tasks per scenario)."""
    if type(per_type) is not int or per_type <= 0 or type(seed) is not int:
        raise ValueError("per_type must be a positive integer and seed an integer")
    prepared = Path(prepared_dir)
    source_manifest = json.loads((prepared / "manifest.json").read_text(encoding="utf-8"))
    for name in ("public/tasks.jsonl", "evaluator/references.jsonl", "inventory.json"):
        expected = source_manifest.get("artifact_sha256", {}).get(name)
        if not expected or _sha(prepared / name) != expected:
            raise ValueError(f"STALE prepared artifact SHA-256 mismatch: {name}")

    refs = [
        json.loads(line)
        for line in (prepared / "evaluator/references.jsonl").read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ref in refs:
        by_type[ref["conflict_type"]].append(ref)

    selected_refs: list[dict[str, Any]] = []
    for ctype in STALE_TYPES:
        pool = sorted(by_type[ctype], key=lambda r: r["scenario_id"])
        if per_type > len(pool):
            raise ValueError(f"Requested {per_type} {ctype} scenarios, only {len(pool)} available")
        random.Random(f"{seed}:{ctype}").shuffle(pool)
        selected_refs.extend(sorted(pool[:per_type], key=lambda r: r["scenario_id"]))

    selected_scenarios = {r["scenario_id"] for r in selected_refs}
    selected_tasks: list[dict[str, Any]] = []
    with (prepared / "public/tasks.jsonl").open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if row["group_id"] in selected_scenarios:
                selected_tasks.append(row)

    manifest: dict[str, Any] = {
        "format_version": 1,
        "dataset": "stale",
        "strategy": "stratified seeded scenario sampling (equal T1/T2, 3 probes/scenario)",
        "source_manifest_sha256": _sha(prepared / "manifest.json"),
        "seed": seed,
        "per_type": per_type,
        "scenario_count": len(selected_refs),
        "task_count": len(selected_tasks),
        "scenario_ids": [r["scenario_id"] for r in selected_refs],
        "task_ids": [t["task_id"] for t in selected_tasks],
        "public_tasks": "public/tasks.jsonl",
        "evaluator_references": "evaluator/references.jsonl",
    }

    def write(directory: Path) -> dict[str, Any]:
        _jsonl(directory / "public/tasks.jsonl", selected_tasks)
        _jsonl(directory / "evaluator/references.jsonl", selected_refs)
        manifest["artifact_sha256"] = {
            name: _sha(directory / name)
            for name in ("public/tasks.jsonl", "evaluator/references.jsonl")
        }
        _json(directory / "manifest.json", manifest)
        return manifest

    return _publish(output_dir, write)
