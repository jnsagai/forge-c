"""Reproduce reauthoring after a prompt change when a reviewed checkpoint remains valid."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe3_phase as phase, swe3_tasks as tasks


SIGNATURE = "a reviewed SWE.3 operation specification is reauthored when only its drafting prompt changes"


def exercise(family):
    retain = getattr(phase, "retained_reviewed_specification", None)
    if retain is None:
        return True
    operation = f"HAL_{family}_GetState"
    contract = {"answer": {"returned": "the current state"}}
    item = {
        "statement": f"The {operation} function shall return the current state.",
        "oracle": "Set the state to READY, call the operation, and verify that READY is returned.",
        "requirements": ["SWR-1"],
        "authority": f"software/hal/{family.lower()}.c#{operation}:L1-L5",
    }
    material = {"direct": [{"id": "SWR-1"}], "scenario": {"element": "SC-1"}, "code": None}
    checks = {"USPEC-1": {"IQ-01": {"status": "PASS"}, "IQ-02": {"status": "JUSTIFIED"}}}
    current_checks = {"IQ-01", "IQ-02"}
    with TemporaryDirectory() as temporary, patch.object(phase.design, "operation_sources", return_value=material):
        older, current = Path(temporary) / "older", Path(temporary) / "current"

        def sealed(value):
            body = {"task": f"spec-{operation}", "key": tasks.identity(value), "answer": {"items": [value]}}
            receipt = {**body, "receipt_sha256": tasks.identity(body)}
            path = Path("tasks") / body["task"] / (body["key"] + ".json")
            tasks.save(older / path, receipt)
            return receipt, path

        receipt, path = sealed(item)
        assert not retain(current, older, {}, operation, contract, contract, receipt, checks, {"IQ-01"})
        changed = {"answer": {"returned": "a constant state"}}
        assert not retain(current, older, {}, operation, contract, changed, receipt, checks, current_checks)
        assert not (current / path).exists()
        findings = {"USPEC-1": {"IQ-01": {"status": "PASS"}, "IQ-02": {"status": "FINDING"}}}
        assert not retain(current, older, {}, operation, contract, contract, receipt, findings, current_checks)
        invalid, invalid_path = sealed({**item, "requirements": ["SWR-1", "SWR-1"]})
        assert not retain(current, older, {}, operation, contract, contract, invalid, checks, current_checks)
        assert not (current / invalid_path).exists()
        assert retain(current, older, {}, operation, contract, contract, receipt, checks, current_checks) == receipt
        assert tasks.checked_receipt(current / path, receipt["key"]) == receipt
    return False


if __name__ == "__main__":
    observations = [exercise(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
