"""Check that a guided review request requires a citation before independent verification."""

from forge_factory.lrtx import structured, swe3_review as review, swe3_tasks as tasks


SIGNATURE = "a fresh guided verdict permits an empty quotation with a bare source reference"


def affected(family):
    text = f"The {family} control routine preserves the unrelated register fields."
    key = "IQ-02"
    literal = {"status": "PASS", "classification": "NONE", "work_product": "NONE", "reference": "E01",
               "quotation": text, "evaluation": f"The checked {family} behavior agrees with the source.",
               "action": "", "target": ""}

    class Inspector:
        empty_allowed = None

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if kwargs.get("receipt_only"):
                return None
            example = {key: {**literal, "quotation": ""}}
            self.empty_allowed = not structured.validate(example, schema)
            valid = {key: literal}
            assert not structured.validate(valid, schema) and not verify(valid)
            return {"answer": valid, "receipt_sha256": "exact-citation-proof"}

    inspector = Inspector()
    review.inspect(inspector, "USPEC-HAL-01-01001", [(key, "Review the control routine")],
                   [tasks.source("vendor-source", text)], guided=True)
    assert isinstance(inspector.empty_allowed, bool)
    return inspector.empty_allowed


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
