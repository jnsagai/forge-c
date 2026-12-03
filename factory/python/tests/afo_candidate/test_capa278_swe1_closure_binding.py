"""Reproduce the L52AG inspector's incorrect positional closure links."""
from copy import deepcopy

from forge_factory.inspection import recovery_findings as findings
from forge_factory.lrtx import review, structured


SOURCE = "workproducts/SWE.1/software_requirements.md"
CAPTURE = "d74645b01d3b8348"
COMPARE = "b64883b25ac1b25b"
VERIFIED = "92b4615acb67beb5"
PRIOR = {
    CAPTURE: {"successors": {"capture": ["SWR-046", "SWR-049"]}, "group": "capture"},
    COMPARE: {"successors": {"compare": ["SWR-096"]}, "group": "compare"},
    VERIFIED: {"successors": {"verified": ["SWR-148"]}, "group": "clock"},
}
ROWS = {"SWR-046": {"task": "capture"}, "SWR-049": {"task": "capture"},
        "SWR-096": {"task": "compare"}, "SWR-148": {"task": "clock"}}


def repair(target, action):
    return {"targets": [target], "examples": [], "group": ROWS[target]["task"], "category": "behavior",
            "action": action, "closure": "Verify the stated preconditions and effect against the current source."}


def legacy_reply():
    return {
        "verdict": "FAIL",
        "findings": ["The clock mode needs a separate clarification.", "The input capture constraints are incomplete."],
        "evidence_checked": [SOURCE],
        "repairs": [repair("SWR-148", "Clarify the clock mode selection."),
                    repair("SWR-049", "State the missing input capture constraint.")],
        "closure_checks": [
            {"id": CAPTURE, "result": "OPEN", "repair_index": 0, "source": SOURCE,
             "evidence": "The input capture constraint remains incomplete."},
            {"id": COMPARE, "result": "OPEN", "repair_index": 1, "source": SOURCE,
             "evidence": "The compare obligation is not yet resolved."},
            {"id": VERIFIED, "result": "CLOSED", "repair_index": -1, "source": SOURCE,
             "evidence": "The current source covers the independently verified obligation."},
        ],
    }


def stable_reply():
    reply = legacy_reply()
    for row in reply["closure_checks"]:
        row.pop("repair_index")
    reply["repairs"][0]["closure_ids"] = []
    reply["repairs"][1]["closure_ids"] = [CAPTURE]
    reply["findings"].append("The compare obligation needs an explicit verification criterion.")
    reply["repairs"].append({**repair("SWR-096", "Specify the observable compare outcome."),
                             "closure_ids": [COMPARE]})
    return reply


def contract():
    schema = findings.schema(review.VERDICT_SCHEMA, {SOURCE}, ROWS)
    return findings.closure_schema(schema, PRIOR, {SOURCE})


def test_stable_ids_keep_closure_links_correct_when_repairs_move():
    reply = stable_reply()
    assert structured.validate(reply, contract()) == []
    assert review.validate_verdict(reply, {SOURCE}) == []
    assert findings.validate_closure(reply, PRIOR) == []
    reqs = {row["id"]: row["repair_index"] for row in findings.audit_closures(reply)}
    assert reqs == {CAPTURE: 1, COMPARE: 2, VERIFIED: -1}
    reply["repairs"].reverse()
    reply["findings"].reverse()
    assert findings.validate_closure(reply, PRIOR) == []
    reqs = {row["id"]: row["repair_index"] for row in findings.audit_closures(reply)}
    assert reqs == {CAPTURE: 1, COMPARE: 0, VERIFIED: -1}


def test_errors_name_each_wrong_or_missing_repair_and_keep_the_gate_closed():
    reply = stable_reply()
    reply["repairs"][0]["closure_ids"] = [CAPTURE]
    reply["repairs"][1]["closure_ids"] = []
    reply["repairs"][2]["closure_ids"] = [VERIFIED]
    assert structured.validate(reply, contract()) == []
    assert findings.validate_closure(reply, PRIOR) == [
        f"Closure {CAPTURE}: its repair must address one of SWR-046, SWR-049.",
        f"Closure {COMPARE}: link it to a repair for SWR-096 or add the missing repair.",
        f"Closure {VERIFIED}: remove this CLOSED closure ID from repairs.",
    ]
    duplicate = stable_reply()
    duplicate["repairs"][0]["closure_ids"] = [CAPTURE]
    assert "exactly once" in " ".join(findings.validate_closure(duplicate, PRIOR))
    missing = deepcopy(PRIOR)
    missing[COMPARE]["successors"] = {"compare": []}
    assert findings.validate_closure(stable_reply(), missing) == []
    reply = stable_reply()
    reply["repairs"][2]["group"] = "clock"
    assert findings.validate_closure(reply, missing) == [f"Closure {COMPARE}: its repair must use original group compare."]


if __name__ == "__main__":
    if "repair_index" in contract()["properties"]["closure_checks"]["items"]["required"]:
        errors = findings.validate_closure(legacy_reply(), PRIOR)
        if errors == ["An open finding must map to the affected current obligation or the original task."]:
            print("SYMPTOM_PRESENT:SWE1-02_POSITIONAL_CLOSURE_LINK_REJECTED")
            raise SystemExit(1)
        raise SystemExit(2)
    test_stable_ids_keep_closure_links_correct_when_repairs_move()
    test_errors_name_each_wrong_or_missing_repair_and_keep_the_gate_closed()
    print("SYMPTOM_ABSENT")
