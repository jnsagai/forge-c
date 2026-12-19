"""Reproduce the loss of a source-verified oracle during repeated EARS response correction."""

import inspect

from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks


SIGNATURE = "the SWE.3 author has to regenerate a correct register oracle to resolve a response-only EARS defect"


def affected(family):
    claims = [{"written_mask": "0x70", "expected_mask": "0x00001050", "correct": False,
               "fields": [{"field": "SELECT"}]}]
    original = f"clear SELECT (bits 4:6) in {family}_CTRL and preserve the other fields"
    bind = getattr(design, "bound_register_clear_response", None)
    if bind is None or "proposal_only" not in inspect.signature(tasks.TaskRunner.perform).parameters:
        return True
    expected = f"clear SELECT (mask 0x00001050U) in {family}_CTRL and preserve the other fields"
    assert bind(original, claims) == expected
    assert bind(original.replace("4:6", "5:6"), claims) is None
    assert bind(original.replace("SELECT", "MODE"), claims) is None
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
