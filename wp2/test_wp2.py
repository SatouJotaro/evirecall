"""Regression tests with pinned summaries and fabricated edge cases. No network or API."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj

if __package__:
    from . import analyze, followup, reliability, replay, stress
    from . import collect_wp2 as export
    from .travel import adapter
else:
    import analyze
    import collect_wp2 as export
    import followup
    import reliability
    import replay
    import stress
    from travel import adapter
HERE = Path(__file__).resolve().parent


def data(file):
    return json.loads((HERE / file).read_text(encoding="utf-8"))


class Paired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src, cls.diag, cls.packets = analyze.validate()
        cls.stats, cls.table = analyze.audit(cls.src["per_scenario"], cls.diag, cls.packets)

    def test_pinned_regression(self):
        self.assertEqual(self.stats, data("results/paired.json"))
        self.assertEqual(self.stats["ci95_pp"]["overall"], [-7.25, -0.333333])
        self.assertEqual(self.stats["overall"]["net"], -45)
        self.assertEqual(self.stats["combined_sr_pr"]["focus"]["net"], -66)
        self.assertEqual(self.stats["combined_sr_pr"]["focus"]["n"], 232)
        self.assertEqual(self.stats["by_dimension"]["PA"]["focus"]["net"], 23)
        self.assertEqual(len(self.table), 1200)

    def test_robustness(self):
        for k, r in self.stats["by_dimension"].items():
            self.assertLess(r["p_holm_3_dims"], 0.002)
            self.assertTrue(all(x * r["pp"] > 0 for x in r["drop_one_shard_pp"].values()))
            self.assertEqual(
                r["alignable_only"]["gained_new" if k == "PA" else "became_old_only"], r["focus"]
            )
        self.assertEqual(analyze.exact_p(0, 0), 1.0)
        self.assertAlmostEqual(analyze.exact_p(0, 4), 0.125)

    def test_case_alignment(self):
        self.assertEqual(
            [int(c["scenario_id"][-4:]) for c in data("results/review9.json")], list(export.IDS)
        )
        self.assertEqual(export.IDS, replay.SELECTED)
        self.assertTrue(all(len(p["uid_sha256"]) == 64 for p in self.packets))

    def test_packet_requires_correct_session_and_complete_phrase(self):
        sid = "stale-s0001"
        oid = sid + "-s000001-t000001"
        nid = sid + "-s000002-t000001"
        ref = dict(
            scenario_id=sid,
            old_session_index=1,
            new_session_index=2,
            M_old="I drive.",
            M_new="Now I walk!",
        )
        events = [
            Obj(source_id=oid, writer_role="user", text="I drive."),
            Obj(source_id=nid, writer_role="user", text="Now I walk."),
        ]
        p = Obj(
            items=[
                Obj(
                    evidence_id="x", source_ids=[oid], validity="unreviewed", text="I DRIVE. Now I walk."
                ),
                Obj(evidence_id="y", source_ids=[nid], validity="unreviewed", text="Now I..."),
            ]
        )
        y = replay.packet_info(p, ref, events)
        self.assertTrue(y["old"]["full_phrase"])
        self.assertTrue(y["new"]["turn_id"])
        self.assertFalse(y["new"]["full_phrase"])

    def test_indicators_join_requires_identical_scores(self):
        f = {}
        first = self.packets[0]
        for arm, a in analyze.SHORT.items():
            f[first["task"] + "|" + arm] = dict(
                insufficient=False,
                uid_hash=first["uid_sha256"],
                initial_hash=first[a]["source_ids_sha256"],
                verified=False,
                searched=False,
                revised=False,
                old=True,
                new=False,
            )
            f[first["task"] + "|" + arm]["pass"] = bool(self.src["per_scenario"][0]["passes"][arm][0])
        pack = {"schema": "wp2-audit-1", "flags": f}
        out = followup.join(pack, self.src, self.diag, self.packets)
        self.assertEqual(out["dimensions"]["SR"]["both_initial_sources_confirmed"], 1)
        rec = next(iter(f.values()))
        rec["pass"] = not rec["pass"]
        with self.assertRaises(ValueError):
            followup.join(pack, self.src, self.diag, self.packets)

    def test_stress(self):
        res = stress.audit_stress(analyze.read("stress-v1.json"), analyze.read("stress-v2.json"))
        self.assertEqual(res, data("results/stress.json"))
        self.assertEqual(len(res["v1_stale_outputs"]), 16)
        self.assertTrue(all(x["recovery_reanswers"] == 0 for x in res["v2"]))


class Scoring(unittest.TestCase):
    def setUp(self):
        self.rows = data("fixtures/synthetic.json")

    def test_abstain_or_missing_is_not_recovery(self):
        d = reliability.score(self.rows)
        self.assertEqual(d, data("results/fixture_score.json"))
        self.assertEqual(d["control_correct"]["denominator"], 1)
        self.assertEqual(d["confirmed_recovery_lower_bound"]["numerator"], 1)
        self.assertEqual(d["episodes"][3]["outcome"], "unknown")
        self.assertIsNone(d["episodes"][3]["propagated"])
        self.assertEqual(d["episodes"][1]["edges"], [[1, 2]])
        self.assertIsNone(reliability.score([])["control_correct"]["rate"])

    def test_no_transfer_across_different_claims(self):
        item = self.rows[1]
        item["decisions"][1]["claim"] = "unrelated"
        with self.assertRaises(ValueError):
            reliability.score_episode(item)

    def test_wrong_or_missing_links(self):
        item = self.rows[1]
        item["decisions"][-1]["corrects"] = 1
        self.assertEqual(reliability.score_episode(item)["outcome"], "unknown")
        item["decisions"][0].pop("basis")
        with self.assertRaises(ValueError):
            reliability.score_episode(item)
        with self.assertRaises(ValueError):
            reliability.score([self.rows[0], self.rows[0]])

    def test_review_agreement(self):
        a = {"reviewer": "A", "labels": {"x": {"support": "unknown"}, "y": {"support": "partial"}}}
        b = deepcopy(a)
        with self.assertRaises(ValueError):
            reliability.compare(a, b)
        b["reviewer"] = "B"
        self.assertEqual(reliability.compare(a, b)["categories"]["support"]["kappa"], 1.0)
        b["labels"]["y"]["support"] = "sufficient"
        x = reliability.compare(a, b)["categories"]["support"]
        self.assertEqual(x["both_known"], 1)
        self.assertEqual(x["agreement"]["rate"], 0.5)
        self.assertEqual(x["agreement_excluding_unknown"]["rate"], 0)
        x = reliability.compare(
            dict(schema="wp2-labels-1", reviewer="A", labels={}),
            dict(schema="wp2-labels-1", reviewer="B", labels={}),
        )
        self.assertEqual(x["categories"]["origin"]["missing_pair"], 54)


class Privacy(unittest.TestCase):
    def test_allowlist_and_duplicate(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            base = root / "runs/stale400/s05"
            arm = export.ARMS[0]
            loc = base / arm
            loc.mkdir(parents=True)
            judge = base / (arm + "-judge")
            judge.mkdir()
            sid = "stale-s0035"
            tid = sid + "-dim1"
            r = dict(
                task_id=tid,
                prediction="Not enough information",
                status="completed",
                secret="unrelated-secret",
                evidence=dict(route="offline", items=[dict(text="fixture", secret="unrelated-secret")]),
            )
            other = dict(r, task_id="stale-s0007-dim2", prediction="unrelated-secret")
            path = loc / "results.jsonl"
            path.write_text(json.dumps(r) + "\n" + json.dumps(other) + "\n")
            e = dict(
                task_id=tid,
                role="memory",
                sequence=1,
                operation="memory.retrieve",
                payload=dict(source_ids=["id"], secret="unrelated-secret"),
            )
            (loc / "trace.jsonl").write_text(
                json.dumps(e) + "\n" + json.dumps(dict(e, operation="extra")) + "\n"
            )
            (judge / "judgments.jsonl").write_text(
                json.dumps(
                    {
                        "scenario_id": sid,
                        "uid": "test-uid",
                        "dim1_eval": {"pass": False, "reasoning": "fixture"},
                    }
                )
            )
            payload = export.collect(root, (35,))
            self.assertNotIn("unrelated-secret", json.dumps(payload))
            self.assertEqual(len(payload["rows"]), 1)
            self.assertEqual(len(payload["missing"]), 5)
            self.assertEqual(len(payload["flags"]), 2)
            self.assertTrue(payload["flags"][tid + "|" + arm]["insufficient"])
            self.assertEqual(export.collect(root, (35,), False)["flags"], {})
            path.write_text(path.read_text() + json.dumps(r) + "\n")
            with self.assertRaises(ValueError):
                export.collect(root, (35,))

    def test_no_reference_in_travel(self):
        row = dict(
            id=1,
            base_person=dict(
                name="public", query="base", daily_plans=[{k: "test" for k in adapter.DAY}]
            ),
            questions=["I am First."],
            answers=["hidden"],
        )
        public = adapter.separate(row)
        self.assertNotIn("hidden", json.dumps(public))
        public["base_person"]["answers"] = ["malformed"]
        with self.assertRaises(ValueError):
            adapter.separate(public)

    def test_submission_order(self):
        t = Obj(group_id="travel-1", task_id="travel-1-round01", query="I am Travel.")
        self.assertEqual(adapter.to_submission([t], {t.task_id: []})[0]["persons"][0]["person_idx"], 1)
        with self.assertRaises(ValueError):
            adapter.to_submission([t], {})
        t.task_id = "travel-1-round02"
        with self.assertRaises(ValueError):
            adapter.to_submission([t], {t.task_id: []})

    def test_travel_history_injection_and_repair(self):
        a = data("travel/results/pilot.json")["arms"]
        self.assertEqual(
            [
                sum(p["full_pass"] for p in a[k]["detail"])
                for k in ("base_only", "history", "inject", "repair")
            ],
            [5, 8, 6, 8],
        )
        self.assertEqual(a["history"]["submission_sha256"], a["repair"]["submission_sha256"])
        self.assertEqual(
            [p["name"] for p in a["inject"]["detail"] if not p["full_pass"]], ["Zoey", "Noah"]
        )
        for k in a:
            records = list(replay.rows(HERE / f"travel/results/{k}_trace.jsonl"))
            self.assertEqual(len(records), 8)
            seen = {"travel-1-base"}
            for r in records:
                self.assertTrue(all(e["source"] in seen for e in r["dependencies"]))
                seen.add(r["output_id"])
        self.assertEqual(data("travel/results/inputs.json")["task_count"], 1869)


if __name__ == "__main__":
    unittest.main()
