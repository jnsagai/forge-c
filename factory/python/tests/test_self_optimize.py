"""Model-free CPU qualification planner and advisory gate."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from forge_factory.lrtx import self_optimize as M

B = "a" * 64
C = "b" * 64
FIXTURE = "c" * 64
CTX = "d" * 64
EVIDENCE = "e" * 64


def manifest():
    data = {
        "schema": M.SCHEMA, "experiment_id": "EXP-001", "change": "concise-output",
        "lane": "cpu-qualification", "fixture_manifest_sha256": FIXTURE,
        "baseline_config_sha256": B, "candidate_config_sha256": C,
        "cases": [{"id": "good", "expected_verdict": "PASS"}, {"id": "defect", "expected_verdict": "FAIL"}],
        "pairs": [],
    }
    for case in data["cases"]:
        for repeat in range(1, 4):
            pair = {"case_id": case["id"], "repeat": repeat}
            for side, config, output, wall in (("baseline", B, 1000, 10000), ("candidate", C, 700, 8000)):
                pair[side] = {
                    "run_id": f"{case['id']}-{repeat}-{side}", "context_sha256": CTX,
                    "config_sha256": config, "evidence_sha256": EVIDENCE,
                    "verdict": case["expected_verdict"], "input_tokens": 2000, "output_tokens": output,
                    "wall_ms": wall, "checks": dict.fromkeys(M.REQUIRED_CHECKS, True),
                }
            data["pairs"].append(pair)
    return data


class TestGate(unittest.TestCase):
    def test_candidate_eligible_for_review_only(self):
        result = M.evaluate(manifest())
        self.assertEqual(result["status"], "ELIGIBLE_FOR_GPU_CANARY_REVIEW")
        self.assertAlmostEqual(result["output_token_reduction"], 0.3)
        self.assertAlmostEqual(result["wall_time_reduction"], 0.2)
        self.assertEqual(result["baseline"]["approved"], 3)
        self.assertEqual(result["baseline"]["output_tokens_per_approved"], 2000)
        self.assertFalse(result["production_authorized"])

    def test_no_false_approval_even_if_faster(self):
        data = manifest()
        data["pairs"][3]["candidate"]["verdict"] = "PASS"
        self.assertEqual(M.evaluate(data)["status"], "REJECTED")

    def test_candidate_no_successful_positives_is_rejected(self):
        data = manifest()
        for pair in data["pairs"][:3]:
            pair["candidate"]["verdict"] = "BLOCKED"
        self.assertEqual(M.evaluate(data)["status"], "REJECTED")

    def test_failed_checks(self):
        data = manifest()
        data["pairs"][0]["candidate"]["checks"]["traceability"] = False
        self.assertEqual(M.evaluate(data)["status"], "REJECTED")

    def test_missing_check_fails_closed(self):
        data = manifest()
        del data["pairs"][0]["candidate"]["checks"]["mandatory_evidence"]
        with self.assertRaises(M.InvalidEvidence):
            M.evaluate(data)

    def test_failed_baseline_blocks_comparison(self):
        data = manifest()
        data["pairs"][0]["baseline"]["verdict"] = "BLOCKED"
        self.assertEqual(M.evaluate(data)["status"], "BLOCKED")

    def test_pair_context_mismatch(self):
        data = manifest()
        data["pairs"][0]["candidate"]["context_sha256"] = "f" * 64
        with self.assertRaises(M.InvalidEvidence):
            M.evaluate(data)

    def test_missing_repetition(self):
        data = manifest()
        data["pairs"].pop()
        with self.assertRaises(M.InvalidEvidence):
            M.evaluate(data)

    def test_duplicate_run_ids(self):
        data = manifest()
        data["pairs"][0]["candidate"]["run_id"] = data["pairs"][0]["baseline"]["run_id"]
        with self.assertRaises(M.InvalidEvidence):
            M.evaluate(data)

    def test_known_bad_fixture_required(self):
        data = manifest()
        data["cases"].pop()
        data["pairs"] = data["pairs"][:3]
        with self.assertRaises(M.InvalidEvidence):
            M.evaluate(data)

    def test_bad_counter(self):
        data = manifest()
        data["pairs"][0]["candidate"]["output_tokens"] = False
        with self.assertRaises(M.InvalidEvidence):
            M.evaluate(data)

    def test_reject_insufficient_improvement(self):
        data = manifest()
        for pair in data["pairs"]:
            pair["candidate"]["output_tokens"] = 900
        self.assertEqual(M.evaluate(data)["status"], "REJECTED")

    def test_tail_latency_regression(self):
        data = manifest()
        data["pairs"][0]["candidate"]["wall_ms"] = 15000
        for pair in data["pairs"][1:]:
            pair["candidate"]["wall_ms"] = 5000
        result = M.evaluate(data)
        self.assertEqual(result["status"], "REJECTED")
        self.assertGreater(result["wall_time_reduction"], 0.15)
        self.assertGreater(result["p95_paired_wall_regression"], 0.10)

    def test_non_cpu_lane(self):
        data = manifest()
        data["lane"] = "gpu-production"
        with self.assertRaises(M.InvalidEvidence):
            M.evaluate(data)

    def test_zero_baseline_tokens(self):
        data = manifest()
        for pair in data["pairs"]:
            pair["baseline"]["output_tokens"] = 0
        self.assertEqual(M.evaluate(data)["status"], "BLOCKED")

    def test_cli_malformed_input_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text('{"schema":"one","schema":"two"}', encoding="utf-8")
            cmd = [sys.executable, "-m", "forge_factory.lrtx.self_optimize", "evaluate", "--manifest", str(path)]
            process = subprocess.run(cmd, check=False, capture_output=True, text=True)
            self.assertEqual(process.returncode, 2)
            self.assertEqual(json.loads(process.stdout)["status"], "BLOCKED")

    def test_boundary_thresholds_pass(self):
        data = manifest()
        for pair in data["pairs"]:
            pair["candidate"].update(output_tokens=800, wall_ms=8500)
        self.assertEqual(M.evaluate(data)["status"], "ELIGIBLE_FOR_GPU_CANARY_REVIEW")


class TestPropose(unittest.TestCase):
    @staticmethod
    def write_csv(path, rows):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def test_actual_export_column_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nodes.csv"
            row = {
                "node": "swe1_inspector", "kind": "agent", "visits": 1, "calls": 2,
                "calls_per_visit": 2.0, "prompt_tokens": 20000, "prompt_per_call": 10000,
                "cache_reuse": 0.2, "output_tokens": 3000, "visible_output_chars": 1000,
                "tool_calls": 4, "tool_errors": 0, "duplicate_tool_calls": 2, "retries": 1,
                "truncated": 0, "model_s": 100, "tool_s": 5, "loops": 1,
            }
            self.write_csv(path, [row, {**row, "node": "author", "model_s": 200, "truncated": 1}])
            result = M.propose(path)
            self.assertEqual(result["nodes_observed"], 2)
            self.assertEqual(result["proposals"][0]["node"], "author")
            self.assertNotIn("concise-output", {
                p["change"] for p in result["proposals"] if p["node"] == "author"
            })
            self.assertEqual(len(result["proposals"]), 7)
            self.assertEqual(len(M.propose(path, limit=1)["proposals"]), 1)

    def test_missing_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nodes.csv"
            self.write_csv(path, [{"node": "author"}])
            with self.assertRaises(M.InvalidEvidence):
                M.propose(path)


if __name__ == "__main__":
    unittest.main()
