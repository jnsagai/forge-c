"""Check that an empty weak definition cannot supply evidence of callback dispatch."""

from hashlib import sha256
from pathlib import Path

from forge_factory.lrtx import swe3_review as review


SIGNATURE = "a reviewed specification can claim that an empty weak definition dispatches a callback"


def affected(family):
    operation = f"HAL_{family}_DefaultCallback"
    source = f"__weak void {operation}(void) {{ }}"
    spec = "USPEC-HAL-01-01001"
    statement = f"The {operation} function shall dispatch the default callback."
    bundle = {"source": Path("."), "functions": {operation: {"returns": "void", "params": []}},
              "catalog": {operation: {"path": "driver.c", "locator": f"{operation}:L10-L14", "text": source,
                                      "sha256": sha256(source.encode()).hexdigest()}}}
    sources = review.specification_item_sources(bundle, operation, [], spec, {"statement": statement})

    class Inspector:
        false_approval_accepted = None

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            passed = {"status": "PASS", "classification": "NONE", "work_product": "NONE", "target": "", "action": "",
                      "reference": "E01", "quotation": statement,
                      "evaluation": "Compare the reviewed claim with the vendor implementation."}
            issues = verify({"IQ-02": passed})
            self.false_approval_accepted = not issues
            if issues:
                assert issues[0].startswith("SWE3_REVIEW_WEAK_CALLBACK_EFFECT:")
            finding = {**passed, "status": "FINDING", "classification": "TECHNICAL", "work_product": "USPEC", "target": spec,
                       "action": "Describe the delivered callback as returning without dispatch."}
            assert not verify({"IQ-02": finding})
            return {"answer": {"IQ-02": finding}, "receipt_sha256": "exact-weak-callback-review"}

    inspector = Inspector()
    review.inspect(inspector, spec, [("IQ-02", "Verify delivered behavior")], sources)
    return inspector.false_approval_accepted


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
