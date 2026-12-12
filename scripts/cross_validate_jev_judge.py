"""Cross-provider independent judge validation on test102-v4 using TypeSafe Jev (jev-1.14.0).

Uses the exact category-specific LongMemEval grading rules to independently score all 8
conditions and compute inter-provider agreement & Cohen's kappa against the primary
DeepSeek official-prompt judge.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evirecall.contracts import TaskInput
from evirecall.evaluation.errors import judge_agreement
from evirecall.memory.jev_client import JevClient
from evirecall.runner.accounting import CallLedger
from evirecall.runner.runtime import ExecutionLimits, RuntimeContext
from scripts.run_formal_v4_suite import CONDITIONS, TEST102_REFS, load_env_into, read_jsonl

CATEGORY_CRITERIA = {
    "temporal-reasoning": (
        "Does the model hypothesis contain the correct answer matching the reference answer? "
        "Do not penalize off-by-one errors for the number of days; if the question asks for a "
        "duration or date, count it as correct if it matches the reference answer."
    ),
    "knowledge-update": (
        "Does the model hypothesis state the updated/current reference answer? "
        "If it mentions earlier outdated information alongside the updated answer, count it as correct "
        "as long as the updated answer is clearly provided."
    ),
    "single-session-preference": (
        "Does the model hypothesis satisfy the user's personal preference described in the rubric/reference answer? "
        "It does not need to cover every point, as long as it reflects the core preference."
    ),
    "abstention": (
        "This question is unanswerable from the conversation history. Does the model hypothesis correctly "
        "abstain or state that there is not enough information / the information was not mentioned?"
    ),
    "default": (
        "Does the model hypothesis contain the correct answer matching the reference answer, "
        "or an equivalent paraphrase/superset that clearly answers the question?"
    ),
}


def judge_one(
    jc: JevClient,
    ref: dict[str, Any],
    hypothesis: str,
) -> tuple[str, bool, float, dict[str, Any]]:
    qid = ref["question_id"]
    is_abs = bool(ref.get("abstention") or "_abs" in qid)
    qtype = "abstention" if is_abs else ref.get("question_type", "default")
    criteria = CATEGORY_CRITERIA.get(qtype, CATEGORY_CRITERIA["default"])

    with tempfile.TemporaryDirectory() as td:
        task = TaskInput(dataset="judge-jev", task_id=qid, group_id=qid, session_id="s1", query=ref["question"], events=())
        ledger = CallLedger(Path(td) / "calls.jsonl", {"run_id": "jev-cv"})
        ctx = RuntimeContext(task, lambda *a: None, lambda *a: None, {}, ledger, Path(td), ExecutionLimits(max_calls=5))
        res = jc.noul(
            state={
                "question": ref["question"],
                "question_type": qtype,
                "reference_answer": str(ref["answer"]),
                "model_hypothesis": hypothesis,
            },
            questions={"correct": criteria},
            emit=ctx,
            role="judge",
            operation="jev.cross_judge",
            phase="evaluation",
        )
    prob = float(res.nouls.get("correct", 0.0))
    return qid, prob >= 0.5, prob, res.usage


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tag", default="test102-v4", help="suite under runs/ to cross-judge")
    args = ap.parse_args()
    os.environ.update(load_env_into(os.environ))
    runs_dir = REPO_ROOT / "runs" / args.tag
    refs_list = read_jsonl(TEST102_REFS)
    refs_by_qid = {r["question_id"]: r for r in refs_list}
    jc = JevClient()

    summary: dict[str, Any] = {}
    for cond in CONDITIONS:
        name = cond["name"]
        exp_dir = runs_dir / f"{name}-export"
        ds_judge_dir = runs_dir / f"{name}-judge"
        jev_judge_dir = runs_dir / f"{name}-judge-jev"
        jev_judge_dir.mkdir(parents=True, exist_ok=True)
        out_jsonl = jev_judge_dir / "official-results.jsonl"

        if not out_jsonl.is_file():
            t0 = time.monotonic()
            preds = {r["question_id"]: r["hypothesis"] for r in read_jsonl(exp_dir / "predictions.jsonl")}
            rows: list[dict[str, Any]] = []
            total_cost = 0.0
            total_in = 0
            with ThreadPoolExecutor(max_workers=6) as pool:
                futs = {
                    pool.submit(judge_one, jc, refs_by_qid[qid], hyp): qid
                    for qid, hyp in preds.items()
                    if qid in refs_by_qid
                }
                for fut in as_completed(futs):
                    qid, label, prob, usage = fut.result()
                    total_cost += float(usage.get("cost_usd") or 0.0)
                    total_in += int(usage.get("input_tokens") or 0)
                    rows.append({
                        "question_id": qid,
                        "hypothesis": preds[qid],
                        "autoeval_label": {"model": "jev-1.14.0", "label": label, "noul_prob": prob},
                    })
            rows.sort(key=lambda r: r["question_id"])
            out_jsonl.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
            (jev_judge_dir / "meta.json").write_text(
                json.dumps({"model": "jev-1.14.0", "provider": "typesafe", "n": len(rows),
                            "input_tokens": total_in, "cost_usd": total_cost,
                            "wall_s": round(time.monotonic() - t0, 2)}, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"[jev-cv] Judged {name} ({len(rows)} q) in {time.monotonic() - t0:.1f}s cost=${total_cost:.4f}", flush=True)
        else:
            print(f"[jev-cv] Skipping existing {name}", flush=True)

        agree = judge_agreement(ds_judge_dir, jev_judge_dir)
        # Compute per-category Jev macro accuracy too
        jev_rows = {r["question_id"]: bool(r["autoeval_label"]["label"]) for r in read_jsonl(out_jsonl)}
        by_cat: dict[str, list[bool]] = {}
        for qid, lbl in jev_rows.items():
            qtype = refs_by_qid[qid]["question_type"]
            by_cat.setdefault(qtype, []).append(lbl)
        cat_accs = {k: sum(v) / len(v) for k, v in by_cat.items()}
        macro_acc = sum(cat_accs.values()) / len(cat_accs)
        meta = json.loads((jev_judge_dir / "meta.json").read_text(encoding="utf-8"))
        summary[name] = {
            "jev_model": "jev-1.14.0",
            "jev_micro_acc": agree["judge_b_accuracy"],
            "jev_macro_acc": macro_acc,
            "deepseek_micro_acc": agree["judge_a_accuracy"],
            "agreement": agree["agreement"],
            "cohens_kappa": agree["cohens_kappa"],
            "confusion": agree["confusion"],
            "disagreement_count": agree["disagreement_count"],
            "jev_cost_usd": meta["cost_usd"],
        }
        print(
            f"  {name:<24} DS={agree['judge_a_accuracy']:.3f} Jev={agree['judge_b_accuracy']:.3f} "
            f"(macro={macro_acc:.3f}) agree={agree['agreement']:.3f} kappa={agree['cohens_kappa']:.3f}",
            flush=True,
        )

    # Pooled agreement across all 816 judgments (8 conditions x 102 questions)
    all_both_y = sum(v["confusion"]["both_yes"] for v in summary.values())
    all_both_n = sum(v["confusion"]["both_no"] for v in summary.values())
    all_a_only = sum(v["confusion"]["a_yes_b_no"] for v in summary.values())
    all_b_only = sum(v["confusion"]["a_no_b_yes"] for v in summary.values())
    n_tot = all_both_y + all_both_n + all_a_only + all_b_only
    po = (all_both_y + all_both_n) / n_tot
    pa = (all_both_y + all_a_only) / n_tot
    pb = (all_both_y + all_b_only) / n_tot
    pe = pa * pb + (1 - pa) * (1 - pb)
    pooled_kappa = (po - pe) / (1 - pe)
    out = {
        "primary_judge": os.environ.get("EVIRECALL_JUDGE_MODEL") or os.environ.get("EVIRECALL_LLM_MODEL") or "deepseek-chat (actual: deepseek-flash)",
        "secondary_judge": "typesafe/jev-1.14.0 (independent cross-provider)",
        "qwen_status": "QWEN_API_KEY in .env returned HTTP 401 invalid_api_key on both DashScope CN and INTL endpoints",
        "pooled": {
            "total_judgments": n_tot,
            "agreement": po,
            "cohens_kappa": pooled_kappa,
            "confusion": {
                "both_yes": all_both_y,
                "both_no": all_both_n,
                "deepseek_only_yes": all_a_only,
                "jev_only_yes": all_b_only,
            },
        },
        "by_condition": summary,
    }
    (runs_dir / "jev-cross-validation.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"\n=== POOLED CROSS-PROVIDER AGREEMENT (N={n_tot}) ===", flush=True)
    print(f"  Agreement = {po:.4f} ({all_both_y + all_both_n}/{n_tot}), Cohen's kappa = {pooled_kappa:.4f}", flush=True)


if __name__ == "__main__":
    main()
