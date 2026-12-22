"""Conformance tests for the standalone proposal generator."""
import copy
import json
import unittest

from demo_stage2 import example, REGISTRY
from deterministic_repair import canonical, execute, replay, sha


def run_case(case, registry=REGISTRY):
    raw = canonical(case)
    return execute(raw, registry, case_sha256=sha(raw), registry_sha256=sha(registry))


def item(case):
    return case["items"][case["finding"]["scope_id"]]


class RepairTests(unittest.TestCase):
    def assert_hold(self, case, reason, registry=REGISTRY):
        output = run_case(case, registry)
        self.assertEqual((output["route"], output["reason"]), ("HOLD", reason))
        self.assertFalse(output["approval_credit"])
        self.assertEqual(output["model_calls"], 0)
        self.assertNotIn("patch", output)

    def test_driver_independent_rules_exact_outputs(self):
        for driver, op, variant in (("Serial", "Read", "A"), ("Analog", "Sample", "B"),
                                    ("NewFamily", "Get_Status", "variant-3")):
            for kind in ("locator", "word", "digest"):
                with self.subTest(driver=driver, kind=kind):
                    case = example(kind, driver, op, variant)
                    before = copy.deepcopy(case)
                    output = run_case(case)
                    self.assertEqual(case, before)
                    self.assertEqual(output["route"], "PROPOSED")
                    self.assertFalse(output["approval_credit"])
                    self.assertEqual(output["model_calls"], 0)
                    patch = output["patch"]
                    field = case["finding"]["field"]
                    self.assertEqual(patch["target"], case["finding"]["scope_id"])
                    self.assertEqual(patch["field"], field)
                    self.assertEqual(patch["expected_before_sha256"], sha(canonical(item(case)[field])))
                    want = {"word": "Observe the return value.",
                            "locator": "See " + case["catalog"][0]["locator"],
                            "digest": "delivered file SHA-256 " + item(case)["source"]["file_sha256"]}
                    self.assertEqual(patch["value"], want[kind])
                    item(case)[field] = patch["value"]
                    self.assertEqual(output["candidate_items_sha256"], sha(canonical(case["items"])))
                    self.assertNotIn("patch", run_case(case))

    def test_replay_and_tamper(self):
        case = example("word")
        raw = canonical(case)
        pins = dict(case_sha256=sha(raw), registry_sha256=sha(REGISTRY))
        receipt = run_case(case)
        self.assertTrue(replay(receipt, raw, REGISTRY, **pins))
        self.assertEqual(canonical(receipt), canonical(run_case(case)))
        receipt["patch"]["value"] = "new behavior"
        self.assertFalse(replay(receipt, raw, REGISTRY, **pins))

    def test_new_parent_needs_new_decision(self):
        case = example("locator")
        old = run_case(case)
        case["parent"] = sha(b"different frozen parent")
        self.assert_hold(case, "STALE_CELL_BINDING")
        case["cell"]["parent"] = case["parent"]
        self.assertEqual(run_case(case)["route"], "PROPOSED")
        self.assertNotEqual(run_case(case)["receipt_sha256"], old["receipt_sha256"])

    def test_rejected_patch_not_repeated(self):
        case = example("digest")
        case["previous_patches"].append(run_case(case)["patch_key"])
        case["attempt"] += 1
        self.assert_hold(case, "PREVIOUSLY_TRIED_PATCH")

    def test_no_change(self):
        case = example("locator")
        case["catalog"][0]["locator"] = case["finding"]["quote"]
        self.assert_hold(case, "NO_CHANGE")

    def test_unsupported_atomicity_never_auto_splits(self):
        result = run_case(example("split"))
        self.assertEqual(result["route"], "FALLBACK")
        self.assertNotIn("patch", result)

    def test_withdrawn_rule(self):
        registry = json.loads(REGISTRY)
        registry["rules"][0]["state"] = "DISABLED"
        result = run_case(example("word"), canonical(registry))
        self.assertEqual(result["route"], "FALLBACK")
        self.assertNotIn("patch", result)

    def test_ambiguous_source(self):
        case = example("locator")
        case["catalog"] *= 2
        self.assert_hold(case, "SOURCE_MISSING_OR_AMBIGUOUS")

    def test_missing_source_and_wrong_variant(self):
        case = example("locator")
        case["catalog"][0]["variant"] = "other"
        self.assert_hold(case, "SOURCE_MISSING_OR_AMBIGUOUS")
        case["catalog"].clear()
        self.assert_hold(case, "SOURCE_MISSING_OR_AMBIGUOUS")

    def test_wrong_operation(self):
        case = example("locator")
        item(case)["operation"] = "another_symbol"
        self.assert_hold(case, "SOURCE_BINDING_INVALID")

    def test_stale_file(self):
        case = example("digest")
        case["catalog"][0]["file_utf8"] += " "
        self.assert_hold(case, "SOURCE_BYTES_CHANGED")

    def test_wrong_line_range(self):
        case = example("locator")
        case["catalog"][0]["locator"] += "0"
        self.assert_hold(case, "INVALID_SOURCE_RANGE")

    def test_wrong_digest_scope(self):
        case = example("digest")
        item(case)["authority"] = "source excerpt SHA-256 " + "0" * 64
        self.assert_hold(case, "EXPLICIT_FILE_DIGEST_REQUIRED")

    def test_safety_and_ambiguity(self):
        for key, value in (("classification", "SAFETY"), ("cause", "AMBIGUOUS")):
            case = example("word")
            case["finding"][key] = value
            self.assert_hold(case, "INDEPENDENT_REVIEW_REQUIRED")

    def test_unrelated_or_protected_field(self):
        case = example("word")
        case["allowed"]["fields"].append("statement")
        self.assert_hold(case, "FIELD_NOT_AUTHORIZED")
        case["allowed"] = {"target": "unchanged-peer", "fields": ["oracle"]}
        self.assert_hold(case, "FIELD_NOT_AUTHORIZED")

    def test_multiple_or_partial_quotes(self):
        case = example("word")
        item(case)["oracle"] = "the the A and the the B"
        self.assert_hold(case, "SPAN_MISSING_OR_AMBIGUOUS")
        item(case)["oracle"] = "the the the end"
        self.assert_hold(case, "MULTIPLE_OR_LONG_REPETITIONS")
        case = example("locator")
        item(case)["authority"] += "0"
        self.assert_hold(case, "PARTIAL_LOCATOR")

    def test_stop_and_budget(self):
        for field in ("active", "budget_remaining"):
            case = example("word")
            case[field] = False
            self.assert_hold(case, "NATIVE_STOP")

    def test_duplicate_or_competing_rules(self):
        reg = json.loads(REGISTRY)
        extra = copy.deepcopy(reg["rules"][0])
        reg["rules"].append(extra)
        self.assert_hold(example("word"), "RULE_ID_CONFLICT", canonical(reg))
        extra["id"] = "competing"
        self.assert_hold(example("word"), "MULTIPLE_RULES", canonical(reg))

    def test_untrusted_operator_or_claimed_approval(self):
        for k, v, reason in (("operator", "unknown", "RULE_STATE_OR_OPERATOR_INVALID"),
                             ("writes", ["statement"], "RULE_CONTRACT_MISMATCH"),
                             ("state", "APPROVED", "RULE_STATE_OR_OPERATOR_INVALID"),
                             ("driver", "Serial", "UNKNOWN_RULE_KEY")):
            reg = json.loads(REGISTRY)
            reg["rules"][0][k] = v
            self.assert_hold(example("word"), reason, canonical(reg))

    def test_corrupt_pins(self):
        raw = canonical(example("word"))
        for case_pin, reg_pin in ((sha(raw), sha(b"x")), (sha(b"x"), sha(REGISTRY))):
            out = execute(raw, REGISTRY, case_sha256=case_pin, registry_sha256=reg_pin)
            self.assertEqual(out["route"], "HOLD")
            self.assertNotIn("patch", out)

    def test_malformed_and_duplicate_fields(self):
        for raw in (b'{', b'{"a":1,"a":2}', b'null', b'[]', b'{}'):
            out = execute(raw, REGISTRY, case_sha256=sha(raw), registry_sha256=sha(REGISTRY))
            self.assertEqual(out["route"], "HOLD")
            self.assertNotIn("patch", out)


if __name__ == "__main__":
    unittest.main()
