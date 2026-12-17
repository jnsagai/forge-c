"""Reproduce the loss of an older approved operation when a newer unit snapshot does not approve it."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe3_phase as phase, swe3_tasks as tasks


SIGNATURE = "the newest rejected SWE.3 operation shadows an older eligible reviewed checkpoint"


def exercise(family):
    retain = getattr(phase, "retained_unit_specifications", None)
    if retain is None:
        return True
    operation = f"HAL_{family}_UnRegisterCallback"
    unchanged = f"HAL_{family}_RegisterCallback"
    scenario = f"SC_{family}_01"
    rows = [{"operation": name, "scenario": scenario} for name in (operation, unchanged)]
    unit = {"id": "SWU-HAL-01", "operations": rows}
    contract = {"answer": {"returned": "the observed HAL status"}}
    contracts = {name: contract for name in (operation, unchanged)}
    material = {"direct": [{"id": "SWR-003"}], "scenario": {"element": scenario}, "code": None}
    good = {"status": "PASS"}
    bad = {"status": "FINDING"}

    with TemporaryDirectory() as temporary, patch.object(phase.design, "operation_sources", return_value=material):
        older, latest, current = (Path(temporary) / label for label in ("older", "latest", "current"))

        def sealed(root, name, statement):
            item = {"statement": statement, "oracle": "Observe the expected return value.",
                    "requirements": ["SWR-003"], "authority": f"{scenario}; delivered C."}
            body = {"task": f"spec-{name}", "answer": {"items": [item]}, "key": tasks.identity(item)}
            receipt = {**body, "receipt_sha256": tasks.identity(body)}
            path = root / "tasks" / body["task"] / (body["key"] + ".json")
            tasks.save(path, receipt)
            return receipt

        last = {
            operation: sealed(latest, operation, f"When placeholder, the {operation} function shall status."),
            unchanged: sealed(latest, unchanged, f"The {unchanged} function shall return HAL_OK."),
        }
        former = {
            operation: sealed(older, operation, f"The {operation} function shall return HAL_OK."),
            unchanged: sealed(older, unchanged, f"When READY, the {unchanged} function shall return HAL_OK."),
        }
        found = {"USPEC-HAL-01-01001": {"IQ-01": bad}, "USPEC-HAL-01-02001": {"IQ-01": good}}
        checked = {"USPEC-HAL-01-01001": {"IQ-01": good}, "USPEC-HAL-01-02001": {"IQ-01": good}}
        history = [(latest, contracts, last, found), (older, contracts, former, checked)]
        assert retain(current, {}, unit, rows, unit, contracts, history, {"IQ-01"}) == {
            operation: former[operation], unchanged: last[unchanged],
        }
        altered = {**contracts, operation: {"answer": {"returned": "a different status"}}}
        assert retain(current, {}, unit, rows, unit, altered, history, {"IQ-01"}) == {
            unchanged: last[unchanged],
        }
    return False


if __name__ == "__main__":
    observations = [exercise(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
