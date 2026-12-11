"""Offline checks for the paired statistics used by scripts/run_heldout_suite.py."""

import importlib.util
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
