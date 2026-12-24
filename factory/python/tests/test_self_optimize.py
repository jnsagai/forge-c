"""Integration with PR #58's native improvement and CRE stores; no model calls."""
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from forge_factory.common import canonical_json, sha256_bytes, utc_now
from forge_factory.lrtx import continuous_improvement as ci
from forge_factory.lrtx import improvement_pre_run as pre_run
from forge_factory.lrtx import self_optimize as M
from forge_factory.reliability.store import CREStore

H = "a" * 64


def seal(path, body):
    path.write_text(json.dumps({**body, "sha256": ci.digest(body)}), encoding="utf-8")


class CrosswalkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.improvement = ci.Store(self.root / "improvement.sqlite")
        self.improvement.initialize()
        self.cre = CREStore(self.root / "incidents.sqlite")
        now = time.time()
        facts = {
            "line": "twin", "order": "WO-001", "run": "RUN-001", "phase": "SWE.3", "cell": "inspection",
            "state": "SUCCEEDED", "supervisor": "MAINTENANCE_DISPATCHED", "maintainer": "REPAIR_DIAGNOSIS_REQUIRED",
            "maintenance_current": True, "progress": {"judged": 36}, "latest_role": "maintainer",
        }
        self.improvement.watch("twin", facts, now - 61, 30)
        self.improvement.watch("twin", facts, now - 30, 30)
        self.evidence = self.improvement.watch("twin", facts, now, 30)
        self.assertIsNotNone(self.evidence)
        self.proposal = self.improvement.propose(
            self.evidence, "model", H, ci.ModelProposal(
                question="Why is the diagnosis waiting after dispatch?",
                hypothesis="The maintenance intake may lack a bound diagnosis receipt.",
            ),
        )
        self.capa = {
            "schema_version": "1.0", "capa_id": "CAPA-001", "incident_ids": ["incident-1"],
            "state": "EFFECTIVENESS_OBSERVING", "root_cause_status": "VERIFIED",
            "created_at": utc_now(), "updated_at": utc_now(), "policy_sha256": H,
            "reproducer_id": "RPR-001", "prevention_test_id": "PT-001",
        }
        self.promotion = {
            "schema_version": "1.0", "decision_id": "pd-123", "candidate_sha256": "b" * 64,
            "baseline_sha256": "c" * 64, "policy_sha256": H, "benchmark_sha256": "d" * 64,
            "decision": "ELIGIBLE_FOR_OFFLINE_REVIEW", "evaluator_id": "cre-promotion-runner",
            "evaluator_kind": "INDEPENDENT_DETERMINISTIC_RUNNER", "evaluated_at": utc_now(),
            "hard_gates": [{"name": "protected_files", "result": "PASS", "evidence_refs": ["evidence-1"]}],
            "reasons": ["synthetic trace fixture"], "allowed_auto_deployment": False,
        }
        with self.cre.conn() as db:
            db.execute("INSERT INTO cre_capa VALUES (?,?,?,?,?)",
                       ("CAPA-001", json.dumps(self.capa), self.capa["state"], self.capa["root_cause_status"], utc_now()))
            db.execute("INSERT INTO cre_promotion_decisions VALUES (?,?,?,?,?,?)",
                       ("pd-123", "1" * 40, "2" * 40, self.promotion["decision"], json.dumps(self.promotion), utc_now()))

    def trace(self, **overrides):
        args = {
            "kind": "corrective", "cre_db": self.cre.path, "capa_ids": ["CAPA-001"], "promotion_id": "pd-123",
        }
        return M.trace(self.improvement.path, self.evidence, **(args | overrides))

    def test_native_records_and_no_authority(self):
        before = {p: p.read_bytes() for p in (self.improvement.path, self.cre.path)}
        result = self.trace()
        self.assertEqual(result["status"], "TRACE_ONLY")
        self.assertFalse(result["production_authorized"])
        self.assertEqual(result["analyze_plan"]["native_disposition"], "AWAITING_INDEPENDENT_REVIEWS")
        self.assertEqual(result["cre"]["capas"][0]["state"], "EFFECTIVENESS_OBSERVING")
        self.assertEqual(result["cre"]["promotion"]["decision"], "ELIGIBLE_FOR_OFFLINE_REVIEW")
        refs = {item["id"]: item["evidence"] for item in result["suggested_change_references"]}
        self.assertEqual(refs["CI-PROPOSAL"], self.proposal)
        self.assertEqual(refs["CRE-CAPA:CAPA-001"], sha256_bytes(canonical_json(self.capa)))
        self.assertEqual(refs["CRE-PROMOTION:pd-123"], sha256_bytes(canonical_json(self.promotion)))
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_opportunity_does_not_invent_capa(self):
        result = self.trace(kind="opportunity", capa_ids=[], promotion_id=None, cre_db=None)
        self.assertEqual(result["cre"], {"capas": [], "promotion": None})

    def test_corrective_requires_existing_capa(self):
        with self.assertRaises(ValueError):
            self.trace(capa_ids=[])
        with self.assertRaises(ValueError):
            self.trace(capa_ids=["CAPA-nonexistent"])

    def test_missing_database_does_not_create_it(self):
        missing = self.root / "missing.sqlite"
        with self.assertRaises(ValueError):
            self.trace(cre_db=missing)
        self.assertFalse(missing.exists())

    def test_conflicting_projection_is_not_reported(self):
        with self.cre.conn() as db:
            db.execute("UPDATE cre_capa SET state='EFFECTIVE' WHERE capa_id='CAPA-001'")
        with self.assertRaises(ValueError):
            self.trace()

    def test_unknown_promotion(self):
        with self.assertRaises(ValueError):
            self.trace(promotion_id="pd-unknown")

    def test_duplicate_capa_is_not_accepted(self):
        with self.assertRaises(ValueError):
            self.trace(capa_ids=["CAPA-001", "CAPA-001"])

    def make_review(self, refs, *, approve=True):
        directory = self.root / "review"
        directory.mkdir(exist_ok=True)
        evaluations = directory / "evaluations"
        evaluations.mkdir(exist_ok=True)
        comparison = {
            "schema": "forge-c/improvement-comparison/1", "scope": "paired-replay",
            "baseline_order": "WO-001", "candidate_order": "WO-002", "candidate_runtime": "a" * 64,
            "acceptance_policy": "e" * 64, "paired_inputs": "f" * 64, "experiment": "0" * 64,
            "baseline_evidence": "1" * 64, "candidate_evidence": "2" * 64, "paired_items": 12,
            "measures": [
                {"name": "false-accepts", "unit": "items", "objective": "quality", "better": "lower",
                 "baseline": 0, "candidate": 0, "minimum_improvement": 1},
                {"name": "verified-closure", "unit": "seconds", "objective": "speed", "better": "lower",
                 "baseline": 160, "candidate": 130, "minimum_improvement": 5},
            ],
        }
        request = {
            "schema": "forge-c/improvement-pre-run-request/1", "line": "twin",
            "predecessor": "WO-001", "successor": "WO-002", "candidate": "a" * 64, "qualification": "b" * 64,
            "comparison": ci.digest(comparison),
            "changes": [{"id": "FACTORY_RUNTIME_DIFF", "evidence": "a" * 64}, *refs],
        }
        seal(directory / "comparison.json", comparison)
        seal(directory / "request.json", request)
        outcomes = {
            item["id"]: {"disposition": "APPROVE", "rationale": "The stated evidence meets the assigned role check."}
            for item in request["changes"]
        }
        if approve:
            for role in pre_run.ROLES:
                seal(evaluations / f"{role}.json", {
                    "schema": "forge-c/improvement-pre-run-evaluation/1", "role": role, "actor": f"agent.{role}",
                    "request": ci.digest(request), "role_receipt": ci.digest({"role": role}), "changes": outcomes,
                })
        return directory

    def test_existing_role_review_and_comparison_authority(self):
        directory = self.make_review(self.trace()["suggested_change_references"])
        result = self.trace(review_directory=directory)
        review = result["execute"]["native_pre_run_review"]
        self.assertEqual(review["reported_eligible_by_native_review"],
                         pre_run.check(directory / "request.json", directory / "evaluations")["eligible"])
        self.assertTrue(review["reported_eligible_by_native_review"])
        self.assertTrue(all(review["reference_matches"].values()))
        self.assertFalse(result["production_authorized"])

    def test_reopened_capa_is_visible_without_rewriting_review(self):
        directory = self.make_review(self.trace()["suggested_change_references"])
        self.capa["state"] = "REOPENED"
        with self.cre.conn() as db:
            db.execute("UPDATE cre_capa SET state=?,record=? WHERE capa_id='CAPA-001'",
                       ("REOPENED", json.dumps(self.capa)))
        result = self.trace(review_directory=directory)
        self.assertFalse(result["execute"]["native_pre_run_review"]["reference_matches"]["CRE-CAPA:CAPA-001"])
        self.assertEqual(result["cre"]["capas"][0]["state"], "REOPENED")
        self.assertFalse(result["production_authorized"])

    def test_native_review_pending_and_missing_comparison(self):
        directory = self.make_review(self.trace()["suggested_change_references"], approve=False)
        review = self.trace(review_directory=directory)["execute"]["native_pre_run_review"]
        self.assertEqual(review["pending_roles"], list(pre_run.ROLES))
        self.assertFalse(review["reported_eligible_by_native_review"])
        (directory / "comparison.json").unlink()
        review = self.trace(review_directory=directory)["execute"]["native_pre_run_review"]
        self.assertEqual(review["comparison"]["issue"], "COMPARISON_EVIDENCE_REQUIRED")

    def test_cli_malformed_input_is_unavailable(self):
        self.assertEqual(M.main(["--improvement-db", str(self.root / "missing.sqlite"),
                                 "--evidence-id", self.evidence, "--kind", "opportunity"]), 2)

    def test_cre_db_cannot_be_modified_by_read_snapshot(self):
        # The production helper uses SQLite URI mode=ro; demonstrate expected protection on same native database.
        with sqlite3.connect(self.cre.path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM cre_capa")


if __name__ == "__main__":
    unittest.main()
