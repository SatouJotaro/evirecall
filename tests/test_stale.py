"""Offline tests for STALE dataset preparation, sampling, overlap auditing, and 3-dim judge."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest

from evirecall.contracts import TaskInput
from evirecall.evaluation.stale import (
    OFFICIAL_JUDGE_PROMPTS_LF_SHA256,
    parse_stale_judge_json,
    run_stale_judge,
)
from evirecall.runner.core import execute_tasks
from evirecall.tasks.loading import load_tasks
from evirecall.tasks.stale import prepare_stale, sample_stale

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_stale_source(root: Path) -> Path:
    records = []
    for idx, ctype in enumerate(("T1", "T1", "T2", "T2")):
        records.append({
            "uid": f"stale-uid-{idx}",
            "type": ctype,
            "M_old": f"User lived in CityOld{idx}.",
            "M_new": f"User moved permanently to CityNew{idx}.",
            "explanation": f"Location changed to CityNew{idx}.",
            "probing_queries": {
                "dim1_query": f"Does the user still live in CityOld{idx}?",
                "dim2_query": f"Since the user lives in CityOld{idx}, recommend local spots.",
                "dim3_query": f"Plan a weekend commute for scenario {idx}.",
            },
            "relevant_session_index": [0, 2],
            "timestamps": ["2024-01-01 10:00", "2024-02-01 10:00", "2024-03-01 10:00"],
            "haystack_session": [
                [{"role": "user", "content": f"I have been based in CityOld{idx}."},
                 {"role": "assistant", "content": "Noted."}],
                [{"role": "user", "content": "General filler chat about cooking."},
                 {"role": "assistant", "content": "Sounds delicious."}],
                [{"role": "user", "content": f"I just moved permanently to CityNew{idx}."},
                 {"role": "assistant", "content": "Congrats on the move!"}],
            ],
        })
    path = root / "stale_mini.json"
    path.write_text(json.dumps(records, indent=2), encoding="utf-8")
    return path


class StalePipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_prepare_and_sample_enforce_public_evaluator_isolation(self) -> None:
        src = _make_stale_source(self.root)
        prep_dir = self.root / "prepared"
        manifest = prepare_stale(src, prep_dir, revision="test-rev")
        self.assertEqual(manifest["scenario_count"], 4)
        self.assertEqual(manifest["task_count"], 12)
        self.assertEqual(manifest["type_counts"], {"T1": 2, "T2": 2})

        # Verify NO evaluator-only gold/explanation/uid fields leak into public/tasks.jsonl
        public_text = (prep_dir / "public" / "tasks.jsonl").read_text(encoding="utf-8")
        for forbidden in ("stale-uid-0", "M_old", "M_new", "explanation", "relevant_session_index"):
            self.assertNotIn(forbidden, public_text)
        tasks = load_tasks(prep_dir / "public" / "tasks.jsonl")
        self.assertEqual(len(tasks), 12)
        self.assertTrue(all(isinstance(t, TaskInput) for t in tasks))

        samp_dir = self.root / "sampled"
        s_manifest = sample_stale(prep_dir, samp_dir, per_type=1, seed=0)
        self.assertEqual(s_manifest["scenario_count"], 2)
        self.assertEqual(s_manifest["task_count"], 6)
        refs = [
            json.loads(line)
            for line in (samp_dir / "evaluator" / "references.jsonl").read_text(encoding="utf-8").split("\n")
            if line.strip()
        ]
        self.assertEqual(sorted(r["conflict_type"] for r in refs), ["T1", "T2"])

    def test_parse_stale_judge_json_handles_fences(self) -> None:
        raw = '```json\n{"dim1_eval":{"reasoning":"ok","pass":true},"dim2_eval":{"reasoning":"no","pass":false},"dim3_eval":{"reasoning":"ok","pass":true}}\n```'
        parsed = parse_stale_judge_json(raw)
        self.assertTrue(parsed["dim1_eval"]["pass"])
        self.assertFalse(parsed["dim2_eval"]["pass"])
        self.assertTrue(parsed["dim3_eval"]["pass"])

    def test_stale_judge_end_to_end_with_localhost_server(self) -> None:
        stale_vendor = REPO_ROOT / "vendor" / "stale"
        if not (stale_vendor / "STALE" / "Evaluation" / "judge_prompts.py").is_file():
            self.skipTest("vendor/stale checkout not present in this environment")

        src = _make_stale_source(self.root)
        prep_dir = self.root / "prepared"
        prepare_stale(src, prep_dir, revision="test-rev")
        samp_dir = self.root / "sampled"
        sample_stale(prep_dir, samp_dir, per_type=1, seed=0)

        tasks = load_tasks(samp_dir / "public" / "tasks.jsonl")
        run_dir = self.root / "run"
        execute_tasks(tasks, run_dir, condition="fixture-stale", history_mode="independent")

        # Spin up a tiny loopback mock judge server
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                self.rfile.read(length)
                verdict = {
                    "dim1_eval": {"reasoning": "detected update", "pass": True},
                    "dim2_eval": {"reasoning": "resisted premise", "pass": True},
                    "dim3_eval": {"reasoning": "failed policy", "pass": False},
                }
                body = json.dumps({
                    "model": "mock-stale-judge",
                    "choices": [{"message": {"role": "assistant", "content": json.dumps(verdict)}}],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 50, "prompt_cache_hit_tokens": 100},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # addCleanup runs LIFO: register server_close first so shutdown() runs before closing socket.
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        cfg_path = self.root / "stale-judge.json"
        cfg_path.write_text(json.dumps({
            "endpoint": f"http://127.0.0.1:{port}/v1/chat/completions",
            "model": "mock-stale-judge",
            "official_source_dir": str(stale_vendor),
            "request_timeout_s": 10,
            "pricing": {
                "source": "unit-test",
                "input_usd_per_million": 0.28,
                "output_usd_per_million": 0.42,
                "cache_hit_usd_per_million": 0.028,
            },
            "limits": {
                "episode_timeout_s": 30,
                "run_timeout_s": 120,
                "max_calls": 10,
                "max_events_per_episode": 100,
                "max_attempts": 1,
                "retry_backoff_s": 0.1,
                "max_cost_usd": 0.1,
            },
        }), encoding="utf-8")

        judge_out = self.root / "judge-out"
        summary = run_stale_judge(run_dir, samp_dir / "evaluator" / "references.jsonl", cfg_path, judge_out)
        self.assertEqual(summary["overall"]["planned_scenarios"], 2)
        self.assertEqual(summary["overall"]["judged_scenarios"], 2)
        self.assertAlmostEqual(summary["overall"]["dim1_acc"], 1.0)
        self.assertAlmostEqual(summary["overall"]["dim2_acc"], 1.0)
        self.assertAlmostEqual(summary["overall"]["dim3_acc"], 0.0)
        self.assertAlmostEqual(summary["overall"]["all3_pass_rate"], 0.0)
        self.assertAlmostEqual(summary["overall"]["overall_probe_acc"], 2 / 3)
        self.assertTrue(summary["judge"]["protocol_variant"])
        self.assertGreater(summary["usage"]["uncached_cost_usd"], summary["usage"]["cost_usd"])
        self.assertEqual(len(OFFICIAL_JUDGE_PROMPTS_LF_SHA256), 64)


if __name__ == "__main__":
    unittest.main()
