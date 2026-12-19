"""Reproduce a two-item repair bound on an explicitly four-part finding."""

from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_rework as rework
from forge_factory.lrtx.swe3_tasks import save


SIGNATURE = "a SWE.3 atomicity repair rejects a complete four-part split even when the inspector explicitly requests it"


def affected(family):
    operation = f"HAL_{family}_Start"
    target = "USPEC-HAL-03-01001"
    rows = {f"USPEC-HAL-03-0100{i}": {"operation": operation, "statement": f"Obligation {i}."} for i in range(1, 5)}
    before = {"items": {target: {"operation": operation, "statement": "Compound obligation."}}, "operations": {}, "views": {}}
    after = {**before, "items": rows}
    finding = {"finding_id": f"items/{target}/IQ-05", "required_action": "Split into four separate USPEC entries."}
    plan = {"action": "SPLIT_USPEC", "target": target}
    evidence = {"baseline": "candidate", "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and schema["properties"]["corrected_excerpt_ref"]["enum"] == ["split_statements"]
            assert not verify({"corrected_excerpt_ref": "split_statements"})
            return {"receipt_sha256": "complete"}

    with TemporaryDirectory() as temporary:
        workspace = Path(temporary)
        save(workspace / "workproducts/SWE.3/operation_interfaces.json", after)
        try:
            assert rework.self_check(Author(), plan, finding, before, workspace, workspace, evidence, {}) == "complete"
        except ValueError as exc:
            assert str(exc) == "SWE3_ONE_NEW_OBLIGATION_REQUIRED"
            return True
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
