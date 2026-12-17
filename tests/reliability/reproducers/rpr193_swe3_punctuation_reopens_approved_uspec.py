"""Reproduce unnecessary independent reinspection after a punctuation-only rendering change."""

from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_phase as phase


SIGNATURE = "a punctuation-only EARS rendering correction replaces an independently approved specification without a source or behavior change"


def affected(family, root):
    operation = f"HAL_{family}_Configure"
    first, second = "USPEC-HAL-01-01001", "USPEC-HAL-01-01002"
    old_statement = f"When the handle is valid., the {operation} function shall return HAL_OK."
    old_second = f"When configuration is rejected., the {operation} function shall return HAL_ERROR."
    fields = {"authority": "Verified source.", "oracle": "Observe the return value.", "requirements": ["SWR-003"]}
    earlier = {first: {**fields, "statement": old_statement}, second: {**fields, "statement": old_second}}
    verdicts = {first: {"IQ-11": {"status": "PASS", "receipt": "accepted-independent-item"}},
                second: {"IQ-11": {"status": "FINDING", "receipt": "open-independent-item"}}}
    draft = {"answer": {"items": [{**row, "statement": row["statement"].replace(".,", ",")} for row in earlier.values()]},
             "task": f"spec-{operation}", "receipt_sha256": "draft"}
    phase.design.operation_sources = lambda *_: {"code": None}
    if hasattr(phase, "preserve_reviewed_specification_punctuation"):
        observed = phase.preserve_reviewed_specification_punctuation(root, {}, operation, draft, earlier, verdicts)
    else:
        observed = draft
    assert observed["answer"]["items"][1] == draft["answer"]["items"][1]
    return observed["answer"]["items"][0] != earlier[first]


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        observations = [affected(family, Path(directory)) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
