"""WP2 offline error analysis, evidence-support auditing, and multi-judge agreement."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
from typing import Any

from evirecall.runner.records import read_jsonl

_ABSTAIN_RE = re.compile(
    r"not\s+enough\s+information|insufficient\s+information|does\s+not\s+(?:specify|mention|contain|provide)|"
    r"cannot\s+(?:determine|answer)|no\s+(?:information|mention|record)|don't\s+have\s+enough\s+information|"
    r"isn't\s+enough\s+information",
    re.IGNORECASE,
)


def _read_jsonl_safe(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return read_jsonl(path, recover_tail=True).records


def _session_bucket(source_id: str) -> str:
    match = re.match(r"^(.+-s\d+)-t\d+$", source_id)
    return match.group(1) if match else source_id


def analyze_longmemeval_run(
    run_dir: str | Path,
    judge_dir: str | Path,
    references_path: str | Path,
) -> dict[str, Any]:
    """Classify LongMemEval failures into retrieval, truncation, temporal/stale, aggregation, and abstention buckets."""
    run_path = Path(run_dir)
    judge_path = Path(judge_dir)
    refs_list = _read_jsonl_safe(Path(references_path))
    refs_by_tid = {r["task_id"]: r for r in refs_list}
    refs_by_qid = {r["question_id"]: r for r in refs_list}

    results = {r["task_id"]: r for r in _read_jsonl_safe(run_path / "results.jsonl")}
    traces = _read_jsonl_safe(run_path / "trace.jsonl")
    manifest = json.loads((run_path / "manifest.json").read_text(encoding="utf-8"))
    max_chars = int(manifest.get("budget", {}).get("max_characters", 8000))

    official_rows = _read_jsonl_safe(judge_path / "official-results.jsonl")
    judged_by_tid: dict[str, bool] = {}
    for row in official_rows:
        qid = row["question_id"]
        ref = refs_by_qid.get(qid)
        if ref is None:
            continue
        judged_by_tid[ref["task_id"]] = bool(row.get("autoeval_label", {}).get("label"))

    # Group trace events per task
    trace_by_tid: dict[str, list[dict[str, Any]]] = {}
    for ev in traces:
        tid = ev.get("task_id")
        if tid:
            trace_by_tid.setdefault(tid, []).append(ev)

    error_buckets: Counter[str] = Counter()
    per_category_recall: dict[str, dict[str, int]] = {}
    role_stats = {
        "jev_calls": 0,
        "jev_bypassed": 0,
        "jev_escalated": 0,
        "jev_triggered_deepsearch": 0,
        "deepsearch_calls": 0,
        "deepsearch_found_items": 0,
        "verifier_triggered": 0,
        "verifier_flagged": 0,
        "recovery_reanswers": 0,
        "recovery_revised": 0,
    }
    evidence_stats = {
        "total_items": 0,
        "total_chars": 0,
        "distinct_sessions_sum": 0,
        "authoritative_items": 0,
        "validity_counts": Counter(),
    }
    gold_any_hits = 0
    gold_all_hits = 0
    gold_checked = 0
    episodes: list[dict[str, Any]] = []

    for tid, res in results.items():
        ref = refs_by_tid.get(tid)
        if ref is None:
            continue
        qtype = ref.get("question_type", "unknown")
        is_abs = bool(ref.get("abstention") or "_abs" in ref.get("question_id", ""))
        correct = judged_by_tid.get(tid)
        pred = res.get("prediction") or ""
        items = res.get("evidence", {}).get("items", [])
        cited_sids = [sid for item in items for sid in item.get("source_ids", [])]
        cited_chars = sum(len(item.get("text", "")) for item in items)
        distinct_sess = len({_session_bucket(sid) for sid in cited_sids})

        evidence_stats["total_items"] += len(items)
        evidence_stats["total_chars"] += cited_chars
        evidence_stats["distinct_sessions_sum"] += distinct_sess
        for item in items:
            role = str(item.get("writer_role", "")).strip().lower()
            if role in ("user", "environment", "system", "tool"):
                evidence_stats["authoritative_items"] += 1
            evidence_stats["validity_counts"][item.get("validity", "unreviewed")] += 1

        # Exact gold session recall using evaluator source_id_mapping
        src_map = ref.get("source_id_mapping") or {}
        gold_sessions = set(ref.get("answer_session_ids") or [])
        retrieved_orig_sessions = {
            src_map[sid]["session_id"]
            for sid in cited_sids
            if sid in src_map and isinstance(src_map[sid], dict) and "session_id" in src_map[sid]
        }
        any_gold_hit: bool | None = None
        all_gold_hit: bool | None = None
        if gold_sessions:
            gold_checked += 1
            any_gold_hit = bool(gold_sessions & retrieved_orig_sessions)
            all_gold_hit = gold_sessions.issubset(retrieved_orig_sessions)
            if any_gold_hit:
                gold_any_hits += 1
            if all_gold_hit:
                gold_all_hits += 1
            cat_stat = per_category_recall.setdefault(qtype, {"n": 0, "any_hit": 0, "all_hit": 0, "correct": 0})
            cat_stat["n"] += 1
            if any_gold_hit:
                cat_stat["any_hit"] += 1
            if all_gold_hit:
                cat_stat["all_hit"] += 1
            if correct:
                cat_stat["correct"] += 1

        # Trace-level multi-role diagnostics
        t_events = trace_by_tid.get(tid, [])
        for ev in t_events:
            op = ev.get("operation")
            pl = ev.get("payload") or {}
            if op == "verifier.jev_gate":
                role_stats["jev_calls"] += 1
                act = pl.get("action")
                if act == "bypass_verifier":
                    role_stats["jev_bypassed"] += 1
                elif act == "escalate_verifier":
                    role_stats["jev_escalated"] += 1
                elif act == "trigger_deepsearch":
                    role_stats["jev_triggered_deepsearch"] += 1
            elif op == "smurfs.deepsearch":
                role_stats["deepsearch_calls"] += 1
                if pl.get("new_items", 0) > 0:
                    role_stats["deepsearch_found_items"] += 1
            elif op == "smurfs.handoff" and pl.get("triggered"):
                role_stats["verifier_triggered"] += 1
            elif op == "verifier.verdict":
                if pl.get("stale_risk") or not pl.get("supported", True):
                    role_stats["verifier_flagged"] += 1
            elif op == "verifier.recovery":
                role_stats["recovery_reanswers"] += 1
                if pl.get("revised"):
                    role_stats["recovery_revised"] += 1

        # Classify failure bucket
        bucket = "correct"
        if correct is False:
            looks_abs = bool(_ABSTAIN_RE.search(pred)) or res.get("status") == "abstained"
            if is_abs and not looks_abs:
                bucket = "abstention_false_positive"
            elif not is_abs and looks_abs and any_gold_hit:
                bucket = "abstention_false_negative"
            elif gold_sessions and not any_gold_hit:
                bucket = "retrieval_complete_miss"
            elif gold_sessions and any_gold_hit and not all_gold_hit:
                bucket = "retrieval_partial_miss"
            elif cited_chars >= int(0.95 * max_chars) and any(item.get("text", "").endswith("...") for item in items):
                bucket = "budget_truncation_loss"
            elif qtype == "knowledge-update":
                bucket = "knowledge_update_stale_error"
            elif qtype == "temporal-reasoning":
                bucket = "temporal_reasoning_error"
            elif qtype == "multi-session":
                bucket = "multi_session_aggregation_error"
            else:
                bucket = "answer_reasoning_error"
            error_buckets[bucket] += 1
        elif correct is None:
            bucket = "unjudged"
            error_buckets[bucket] += 1

        episodes.append({
            "task_id": tid,
            "question_id": ref["question_id"],
            "question_type": qtype,
            "correct": correct,
            "bucket": bucket,
            "any_gold_session_hit": any_gold_hit,
            "all_gold_sessions_hit": all_gold_hit,
            "distinct_sessions": distinct_sess,
            "item_count": len(items),
            "chars": cited_chars,
        })

    n_eps = len(episodes)
    return {
        "condition": manifest.get("condition"),
        "episodes_analyzed": n_eps,
        "correct": sum(1 for e in episodes if e["correct"] is True),
        "incorrect": sum(1 for e in episodes if e["correct"] is False),
        "gold_session_recall_any": gold_any_hits / gold_checked if gold_checked else None,
        "gold_session_recall_all": gold_all_hits / gold_checked if gold_checked else None,
        "gold_sessions_checked": gold_checked,
        "error_buckets": dict(error_buckets),
        "per_category_recall": per_category_recall,
        "role_stats": role_stats,
        "evidence_stats": {
            "avg_items": round(evidence_stats["total_items"] / n_eps, 2) if n_eps else 0.0,
            "avg_chars": round(evidence_stats["total_chars"] / n_eps, 1) if n_eps else 0.0,
            "avg_distinct_sessions": round(evidence_stats["distinct_sessions_sum"] / n_eps, 2) if n_eps else 0.0,
            "authoritative_item_ratio": (
                round(evidence_stats["authoritative_items"] / evidence_stats["total_items"], 3)
                if evidence_stats["total_items"]
                else 0.0
            ),
            "validity_counts": dict(evidence_stats["validity_counts"]),
        },
        "episodes": episodes,
    }


def judge_agreement(
    judge_a_dir: str | Path,
    judge_b_dir: str | Path,
) -> dict[str, Any]:
    """Compute inter-judge agreement, confusion matrix, and Cohen's kappa across two independent judge runs."""
    a_rows = {
        r["question_id"]: bool(r.get("autoeval_label", {}).get("label"))
        for r in _read_jsonl_safe(Path(judge_a_dir) / "official-results.jsonl")
    }
    b_rows = {
        r["question_id"]: bool(r.get("autoeval_label", {}).get("label"))
        for r in _read_jsonl_safe(Path(judge_b_dir) / "official-results.jsonl")
    }
    shared = sorted(set(a_rows) & set(b_rows))
    if not shared:
        return {"shared": 0, "agreement": None, "cohens_kappa": None}
    both_true = sum(1 for q in shared if a_rows[q] and b_rows[q])
    both_false = sum(1 for q in shared if not a_rows[q] and not b_rows[q])
    a_only = sum(1 for q in shared if a_rows[q] and not b_rows[q])
    b_only = sum(1 for q in shared if not a_rows[q] and b_rows[q])
    n = len(shared)
    po = (both_true + both_false) / n
    pa_yes = (both_true + a_only) / n
    pb_yes = (both_true + b_only) / n
    pe = pa_yes * pb_yes + (1.0 - pa_yes) * (1.0 - pb_yes)
    kappa = (po - pe) / (1.0 - pe) if abs(1.0 - pe) > 1e-12 else 1.0
    disagreements = [
        {"question_id": q, "judge_a": a_rows[q], "judge_b": b_rows[q]}
        for q in shared
        if a_rows[q] != b_rows[q]
    ]
    return {
        "shared": n,
        "judge_a_accuracy": pa_yes,
        "judge_b_accuracy": pb_yes,
        "agreement": po,
        "cohens_kappa": kappa,
        "confusion": {
            "both_yes": both_true,
            "both_no": both_false,
            "a_yes_b_no": a_only,
            "a_no_b_yes": b_only,
        },
        "disagreement_count": len(disagreements),
        "disagreements": disagreements,
    }
