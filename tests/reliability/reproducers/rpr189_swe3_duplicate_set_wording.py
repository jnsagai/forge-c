"""Reproduce the unit-set structure review repeating an open item wording finding."""

import inspect

from forge_factory.lrtx import swe3_review as review


SIGNATURE = "the SWE.3 unit-set structure check repeats the already-recorded grammar finding for the same specification"


def affected(family):
    operation = f"HAL_{family}_GetState"
    spec = "USPEC-HAL-01-01001"
    statement = f"The {operation} function shall return the driver state."
    item = {operation: {spec: {"statement": statement}}}
    checks = {"uspec_quality": {"set": [{"id": "SQ-04", "criterion": "Judge organization and release scope."}]}}
    individual = {spec: {"IQ-11": {"status": "FINDING", "classification": "PRESENTATION"}}}

    class Inspector:
        repeated_accepted = None

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            repeated = {"status": "FINDING", "reference": "E01", "quotation": statement,
                        "classification": "PRESENTATION", "work_product": "USPEC", "target": spec,
                        "action": "Correct the grammar of the statement.", "evaluation": "An item wording issue."}
            issues = verify({"SQ-04": repeated})
            self.repeated_accepted = not issues
            if issues:
                assert issues[0].startswith("SWE3_SET_WORDING_ALREADY_RECORDED:SQ-04:")
            unique = {**repeated, "action": "Organize the specification under its assigned mode."}
            assert not verify({"SQ-04": unique})
            return {"task": task, "answer": {"SQ-04": unique}, "receipt_sha256": "independent-structural-finding"}

    runner = Inspector()
    options = {"item_verdicts": individual} if "item_verdicts" in inspect.signature(review.inspect_specification_set).parameters else {}
    review.inspect_specification_set(runner, {"id": "SWU-HAL-01"}, item, {"manifest": {"target": {}}},
                                     checks, guided=True, staged=True, **options)
    return runner.repeated_accepted


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
