"""Reproduce the loss of stable specification IDs after expanding one earlier obligation."""

from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_phase as phase, swe3_tasks as tasks
from forge_factory.lrtx.swe3_workproducts import operation_items


SIGNATURE = "splitting one SWE.3 obligation renumbers surrounding specifications even when their full evidence is unchanged"


def affected(family, root):
    operation = f"HAL_{family}_Configure"
    row = {"operation": operation, "scenario": "SC-CONFIGURE"}
    unit = {"id": "SWU-HAL-01", "operations": [row]}

    def receipt(labels):
        body = {"task": f"spec-{operation}", "key": tasks.identity(labels),
                "answer": {"items": [{"statement": label, "requirements": ["SWR-003"]} for label in labels]}}
        return {**body, "receipt_sha256": tasks.identity(body)}

    earlier = receipt(["clear trigger fields", "set the internal clock", "release the lock"])
    drafted = receipt(["clear the clock signal field", "clear the trigger field", "set the internal clock", "release the lock"])
    output = phase.preserve_specification_positions(root, drafted, earlier) if hasattr(phase, "preserve_specification_positions") else drafted
    before, after = (operation_items(unit, row, r, unit) for r in (earlier, output))
    return any(before[key] != after[key] for key in ("USPEC-HAL-01-01002", "USPEC-HAL-01-01003"))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        observations = [affected(family, Path(directory)) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
