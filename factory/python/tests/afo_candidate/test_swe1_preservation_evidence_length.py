"""Replay the comparison-field rejection seen when re-inspecting L52AH SWR-049."""
from forge_factory.lrtx import structured
from forge_factory.lrtx import swe1_quality as quality
from forge_factory.lrtx import swe1_rework_progress as progress


BEFORE = {"statement": "Enable capture on a ready channel.", "precondition": "The timer is initialized."}
COMPARISON = {"previous": BEFORE, "requested": {"F1": {"quality_id": "IQ-04"}}}
SOURCE = (
    "The vendor function checks the handle and channel state before enabling capture. "
    "A channel that is not ready returns an error before any channel or interrupt is enabled. "
    "A ready channel becomes busy and the requested input-capture channel is enabled. "
    "In trigger slave mode the trigger remains responsible for starting the counter. "
    "The new precondition allows the not-ready case to be verified without changing when capture starts. "
    "The verification criterion still checks both successful start modes and the error return on a busy channel."
)
OVERSIZE_ERROR = "$.repair_comparison.preservation_evidence: longer than 500 characters"


def reply(evidence):
    return {"requirement_id": "SWR-049", "findings": [],
            "repair_comparison": {"preservation": "PRESERVED", "preservation_evidence": evidence,
                                  "repairs": {"F1": {"status": "CLOSED", "finding_index": -1}}, "origins": []}}


def validate(doc):
    return structured.validate(doc, progress.schema(quality.verdict_schema("SWR-049"), COMPARISON))


def test_comparison_accepts_complete_evidence_and_keeps_the_bound():
    assert 500 < len(SOURCE) < 2000
    doc = reply(SOURCE)
    assert validate(doc) == []
    assert progress.validate(doc, BEFORE, COMPARISON) == []
    assert "2000 characters" in progress.INSTRUCTIONS
    assert validate(reply(SOURCE.ljust(2000))) == []
    assert validate(reply(SOURCE.ljust(2001))) == [
        "$.repair_comparison.preservation_evidence: longer than 2000 characters"]
    assert validate(reply(" " * 100))
    doc["repair_comparison"].pop("preservation_evidence")
    assert validate(doc)


if __name__ == "__main__":
    if validate(reply(SOURCE)) == [OVERSIZE_ERROR]:
        print("SYMPTOM_PRESENT:SWE1_PRESERVATION_EVIDENCE_TOO_LONG")
        raise SystemExit(1)
    test_comparison_accepts_complete_evidence_and_keeps_the_bound()
    print("SYMPTOM_ABSENT")
