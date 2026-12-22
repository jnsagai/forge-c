import unittest
from demo_stage2 import example
from deterministic_repair import sha
from test_deterministic_repair import run_case


class CellScopeTests(unittest.TestCase):
    def routed(self, case, route):
        output = run_case(case)
        self.assertEqual(output["route"], route)
        self.assertNotIn("patch", output)
        self.assertFalse(output["approval_credit"])
        self.assertEqual(output["model_calls"], 0)

    def test_self_contained_semantic_issue_stays_local(self):
        case = example("split")
        self.routed(case, "FALLBACK")
        self.assertEqual(run_case(case)["cell_owner"], case["cell"]["owner"])

    def test_late_finding_returns_to_owner(self):
        case = example("word")
        case["cell"]["current"] = "final-review"
        self.routed(case, "RETURN_TO_OWNER")

    def test_shared_checks_without_general_review(self):
        case = example("word")
        case["cell"]["check_cells"].append("another-unit")
        self.routed(case, "COORDINATE")

    def test_shared_writes(self):
        case = example("word")
        case["cell"]["write_cells"].append("other-producer")
        self.routed(case, "COORDINATE")

    def test_two_domains_alone_are_insufficient(self):
        case = example("word")
        case["cell"]["domains"].append("architecture")
        self.routed(case, "COORDINATE")

    def test_cross_domain_general_review(self):
        case = example("locator")
        case["cell"].update(general_review=True, reason="SHARED_RESOURCE",
                            domains=["specification", "implementation"])
        self.routed(case, "CROSS_DOMAIN")

    def test_one_domain_no_final_dumping(self):
        case = example("locator")
        case["cell"].update(general_review=True, reason="AGGREGATE_LIMIT")
        self.routed(case, "HOLD")

    def test_no_escalation_on_retry_exhaustion(self):
        case = example("locator")
        case["budget_remaining"] = False
        self.routed(case, "HOLD")

    def test_missing_stale_or_uncertain(self):
        for k, v in (("parent", sha(b"other")), ("complete", False),
                     ("scope_id", "not-the-target"), ("inputs_current", False),
                     ("impact_sha256", None), ("check_cells", [])):
            case = example("word")
            case["cell"][k] = v
            self.routed(case, "HOLD")
        case.pop("cell")
        self.routed(case, "HOLD")

    def test_dependency_expansion_requires_new_routing(self):
        case = example("locator")
        self.assertEqual(run_case(case)["route"], "PROPOSED")
        case["cell"]["check_cells"].append("contract-owner")
        self.routed(case, "COORDINATE")

    def test_local_safety_needs_independent_resolution(self):
        case = example("word")
        case["finding"]["classification"] = "SAFETY"
        self.routed(case, "HOLD")


class CellExitTests(unittest.TestCase):
    def setUp(self):
        case = example("word")
        self.cell = case["cell"]
        self.revision = case["parent"]
        self.owner = self.cell["owner"]
        self.inventory = {"occurrence-1": {"cell": self.cell, "target": self.cell["scope_id"]}}
        self.row = dict(obligation="occurrence-1", owner=self.owner, revision=self.revision,
                        verified=True, kind="INDEPENDENTLY_CLOSED", receipt=sha(b"receipt"))

    def audit(self, *rows):
        from cell_scope import audit_exit
        return audit_exit(self.owner, self.revision, self.inventory, list(rows))

    def test_self_contained_needs_verified_closure(self):
        self.assertEqual(self.audit(self.row)["independently_closed"], ["occurrence-1"])
        for change in (dict(verified=False), dict(kind="PROPOSED"),
                       dict(revision=sha(b"stale")), dict(owner="other"),
                       dict(kind="TRANSFERRED_OPEN", acknowledged=True, retained_in_final_inventory=True)):
            self.assertEqual(self.audit({**self.row, **change})["unresolved"], ["occurrence-1"])

    def test_transfer_requires_ack_and_visibility(self):
        self.cell.update(domains=["contract", "design"], general_review=True,
                         reason="INTERFACE_AGREEMENT")
        self.row.update(kind="TRANSFERRED_OPEN", acknowledged=True, retained_in_final_inventory=True)
        self.assertEqual(self.audit(self.row)["cross_domain_open"], ["occurrence-1"])
        self.assertFalse(self.audit(self.row)["approval_credit"])
        for field in ("acknowledged", "retained_in_final_inventory"):
            self.assertTrue(self.audit({**self.row, field: False})["unresolved"])

    def test_two_occurrences_under_one_scope(self):
        self.inventory["occurrence-2"] = self.inventory["occurrence-1"]
        self.assertEqual(self.audit(self.row)["unresolved"], ["occurrence-2"])

    def test_no_dropped_or_duplicate_obligation(self):
        self.assertTrue(self.audit()["unresolved"])
        with self.assertRaises(ValueError):
            self.audit(self.row, self.row)
        with self.assertRaises(ValueError):
            self.audit(dict(self.row, obligation="unknown"))


if __name__ == "__main__":
    unittest.main()
