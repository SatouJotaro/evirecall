"""Offline checks for the paired statistics used by scripts/run_heldout_suite.py."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

_SPEC = importlib.util.spec_from_file_location(
    "run_heldout_suite", Path(__file__).resolve().parents[1] / "scripts" / "run_heldout_suite.py"
)
suite = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(suite)


class HeldoutStatsTests(unittest.TestCase):
    def test_mcnemar_exact_matches_binomial(self):
        # 6 wins vs 1 loss: p = 2 * P(X <= 1 | Bin(7, .5)) = 2 * 8/128 = 0.125
        a = [1] * 6 + [0] + [1] * 5
        b = [0] * 6 + [1] + [1] * 5
        r = suite.mcnemar_exact(a, b)
        self.assertEqual((r["wins"], r["losses"]), (6, 1))
        self.assertAlmostEqual(r["p_value"], 0.125)
        self.assertEqual(suite.mcnemar_exact([1, 0], [1, 0])["p_value"], 1.0)
        self.assertEqual(suite.mcnemar_exact([1, 0, 1], [0, 1, 0])["p_value"], 1.0)

    def test_bootstrap_ci_is_deterministic_and_brackets_mean(self):
        values = [1] * 30 + [0] * 31
        lo, hi = suite.bootstrap_ci(values, reps=2000)
        self.assertEqual((lo, hi), suite.bootstrap_ci(values, reps=2000))
        self.assertLess(lo, 30 / 61)
        self.assertGreater(hi, 30 / 61)
        self.assertEqual(suite.bootstrap_ci([1, 1, 1], reps=200), (1.0, 1.0))
        lo, hi = suite.paired_bootstrap_ci([1, 1, 0, 0], [1, 1, 0, 0], reps=200)
        self.assertEqual((lo, hi), (0.0, 0.0))


    def test_summarize_counts_unjudged_as_wrong_and_writes_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "refs.jsonl"
            refs.write_text("".join(json.dumps({"task_id": f"t{i}", "question_id": f"q{i}",
                                                "question_type": "multi-session" if i % 2 else "knowledge-update"}) + "\n"
                                    for i in range(4)), encoding="utf-8")
            labels = {"bm25-smurfs": [1, 0, 0, 1], "evirecall": [1, 1, None, 1]}
            for name, vec in labels.items():
                (root / name).mkdir()
                (root / name / "summary.json").write_text(json.dumps({
                    "counts": {"planned": 4, "completed": 4},
                    "calls": {"requests": 8, "input_tokens": 100, "output_tokens": 10, "cost_usd": 0.004},
                    "wall_ms": 1000}), encoding="utf-8")
                (root / f"{name}-judge").mkdir()
                (root / f"{name}-judge" / "summary.json").write_text(json.dumps({"usage": {"cost_usd": 0.001}}), encoding="utf-8")
                (root / f"{name}-judge" / "official-results.jsonl").write_text("".join(
                    json.dumps({"question_id": f"q{i}", "autoeval_label": {"label": bool(v)}}) + "\n"
                    for i, v in enumerate(vec) if v is not None), encoding="utf-8")
            conds = [c for c in suite.CORE_CONDITIONS if c["name"] in labels]
            report = suite.summarize(conds, root, refs, "unit")
            acc = {r["condition"]: (r["correct"], r["judged"]) for r in report["conditions"]}
            self.assertEqual(acc, {"bm25-smurfs": (2, 4), "evirecall": (3, 3)})
            paired = [p for p in report["paired"] if p["condition"] == "evirecall"][0]
            self.assertEqual((paired["wins"], paired["losses"]), (1, 0))
            self.assertIn("evirecall", (root / "comparison.md").read_text(encoding="utf-8"))
            self.assertIn(r"\toprule", (root / "comparison.tex").read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
