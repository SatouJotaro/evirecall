"""Tests for the case audit and blinded review. All miniature forms are in memory only."""

import json
import unittest
from pathlib import Path
from copy import deepcopy

if __package__:
    from . import audit_export as audit, reliability
    from .report import table
    from .review import build
else:
    import audit_export as audit
    import reliability
    from report import table
    from review import build

BASE = Path(__file__).resolve().parent


def read(name):
    return json.loads((BASE / name).read_text(encoding="utf-8"))


class Audit(unittest.TestCase):
    def test_only_transitions(self):
        old = dict(old=True, new=False)
        both = dict(old=True, new=True)
        empty = dict(old=False, new=False)
        self.assertFalse(audit.transition("SR", old, old))
        self.assertTrue(audit.transition("PR", both, old))
        self.assertTrue(audit.transition("PA", old, both))
        self.assertFalse(audit.transition("PA", both, both))
        self.assertTrue(audit.transition("SR", empty, old))
        self.assertFalse(audit.transition("SR", empty, both))

    def test_reject_duplicate_keys_and_partial_export(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"flags":{"a":1,"a":2}}', object_pairs_hook=audit.unique)
        with self.assertRaisesRegex(ValueError, "flag keys"):
            audit.audit(
                dict(
                    source_sha256=[read("inputs/provenance.json")["sha256"]],
                    missing=[],
                    warnings=[],
                    flags={},
                ),
                {},
                {},
                [],
            )

    def test_wording_and_pass_direction(self):
        def cell(marker, passed):
            return {"insufficient": bool(marker), "pass": bool(passed)}

        pairs = [
            (cell(1, 1), cell(0, 0)),
            (cell(0, 0), cell(1, 1)),
            (cell(1, 1), cell(0, 1)),
        ]
        self.assertEqual(audit.contingency(pairs)["10"], [0, 0, 1, 1])
        self.assertEqual(audit.breakdown(pairs)["marker_disappears"]["net"], -1)
        self.assertEqual(audit.counts(pairs)["net"], 0)

    def test_published_margins(self):
        r = read("results/run_audit.json")
        self.assertEqual(
            (r["verified_judgements"], r["initial_ids_matched"]), (2400, 2399)
        )
        self.assertFalse(any(i["in_replay_focus"] for i in r["initial_id_mismatch"]))
        for arm, expected in (
            ("tiered-summary", (781, 108)),
            ("evirecall", (464, 207)),
            ("evirecall-no-recovery", (798, 102)),
        ):
            v = r["arm_totals"][arm]
            self.assertEqual((v["marker"], v["passed_without_marker"]), expected)
        x = r["selected_runs"]
        self.assertEqual(len(x["reanswers"]), 2)
        self.assertIsNone(x["within_run_correction_rate"])
        self.assertIsNone(x["cross_role_propagation_rate"])
        self.assertEqual(x["marker_changed_after_normalising_curly_apostrophe"], 4)
        self.assertEqual(x["event_counts"].get("wp2.draft", 0), 0)
        totals = {
            k: sum(r["focus"][d]["on_events"][k] for d in ("SR", "PR", "PA"))
            for k in ("verified", "revised", "revised_and_passed")
        }
        self.assertEqual(tuple(totals.values()), (773, 83, 66))

    def test_rebuild_from_public_cells(self):
        r = read("results/run_audit.json")
        text = table.render(r)
        self.assertIn("109 & 51 & 13 & 44 & 6 & $-38$", text)
        self.assertIn("28 & 4 & 23 & 0 & 19 & $+19$", text)
        self.assertIn(text, (BASE / "report/insert.tex").read_text(encoding="utf-8"))
        self.assertEqual(
            table.total(r["cells"], ("SR", "PR"), "final"), (240, 110, 37, 87, 14, -73)
        )
        r["cells"]["PA"]["first"]["10"][0] += 1
        with self.assertRaisesRegex(ValueError, "Cell mismatch"):
            table.render(r)


class Forms(unittest.TestCase):
    def test_strict_forms_require_both_explanations(self):
        # Test only. Do not save synthetic examples as reviewer files.
        row = dict(
            support="unknown",
            origin="unknown",
            propagation="unknown",
            recovery="unknown",
            note="fixture",
        )
        rows = {
            f"{case['scenario_id']}-dim{i}|{arm}": dict(row)
            for case in read("results/review9.json")
            for i in range(1, 4)
            for arm in audit.ARMS
        }
        a = dict(
            reviewer="test-a",
            schema="wp2-labels-1",
            source=read("inputs/provenance.json")["sha256"],
            run_hash="a" * 64,
            labels=rows,
        )
        b = deepcopy(a)
        b["reviewer"] = "test-b"
        data = reliability.compare(a, b, strict=True)["categories"]["support"]
        self.assertEqual(data["both_unknown"], 54)
        self.assertIsNone(data["kappa"])
        self.assertIsNone(data["agreement_excluding_unknown"]["rate"])
        for key, value in (
            ("run_hash", "f" * 64),
            ("reviewer", " TEST-A "),
            ("labels", {}),
        ):
            with self.assertRaises(ValueError):
                reliability.compare(a, {**b, key: value}, strict=True)
        for field, value in (("support", "typo"), ("origin", ""), ("note", " ")):
            c = deepcopy(b)
            next(iter(c["labels"].values()))[field] = value
            with self.assertRaises(ValueError):
                reliability.compare(a, c, strict=True)

    def test_blind_review_omits_judge_and_pass_bits(self):
        db = {"source": "test", "cases": {}}
        run = dict(
            schema="wp2-audit-1",
            source_sha256=["test"],
            missing=[],
            warnings=[],
            rows={},
        )
        for case in read("results/review9.json"):
            sid = case["scenario_id"]
            probes = {}
            db["cases"][sid] = dict(probes=probes, uid="fake", shard=case["shard"])
            for i in (1, 2, 3):
                tid = f"{sid}-dim{i}"
                scores = {"old_q_overlap": 2, "new_q_overlap": 1, "delta": 1}
                probes[tid] = {"scores": scores}
                for arm, short in zip(audit.ARMS, ("off", "on")):
                    probes[tid][short] = [{"ids": ["e1"]}]
                    scores.update(
                        {
                            short: 1,
                            short + "_session": "both",
                            short + "_full_phrase": "new",
                        }
                    )
                    run["rows"][tid + "|" + arm] = dict(
                        task_id=tid,
                        condition=arm,
                        uid="fake",
                        shard=case["shard"],
                        prediction="demo",
                        items=[{}],
                        status="completed",
                        events=[
                            dict(
                                operation="memory.retrieve",
                                payload={"source_ids": ["e1"]},
                            )
                        ],
                        judge={"pass": True, "reasoning": "do not disclose"},
                    )
        build.add_review(db, run, "A")
        self.assertEqual(len(db["runs"]), 54)
        for k in ('"judge"', "do not disclose", '"delta"', '"pass"'):
            self.assertNotIn(k, json.dumps(db))
        self.assertFalse("on" in db["cases"][sid]["probes"][tid]["scores"])
