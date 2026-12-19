"""Reproduce an inspector's incomplete proposed test mask for one discrete register field."""

from forge_factory.lrtx import swe3_review as review


SIGNATURE = "the SWE.3 inspector can propose a zero mask that omits verified physical bits of the named field"


def affected(family, mask):
    operation = f"HAL_{family}_Configure"
    register = f"{family}_CTRL"
    spec = "USPEC-HAL-01-01001"
    item = {"statement": f"The {operation} function shall clear SELECT in {register}."}
    profile = {"uspec_quality": {"individual": [{"id": "IQ-06", "criterion": "Judge the oracle."}]}}
    review.op_material = lambda *_: []
    review.register_clear_groups = lambda *_: [{"register": register, "fields": [{"field": "SELECT", "mask": mask}]}]

    class Inspector:
        incomplete_mask_accepted = None

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            finding = {"status": "FINDING", "reference": "E02", "quotation": item["statement"],
                       "evaluation": "The intended check is missing.", "classification": "TECHNICAL",
                       "work_product": "USPEC", "target": spec,
                       "action": f"Add ({register} & 0xF8U) == 0U to the oracle to verify SELECT[4:0] == 00000."}
            issues = verify({"IQ-06": finding})
            self.incomplete_mask_accepted = not issues
            if issues:
                assert issues[0] == f"SWE3_REVIEW_REGISTER_CLEAR_MASK:IQ-06:use the manual and delivered mask 0x{mask:08X}"
            fixed = {**finding, "action": finding["action"].replace("0xF8", f"0x{mask:08X}")}
            assert not verify({"IQ-06": fixed})
            return {"task": task, "answer": {"IQ-06": fixed}, "receipt_sha256": "source-bound-test"}

    inspector = Inspector()
    review.inspect_operation_items(inspector, {}, operation, {}, {spec: item}, {}, profile, guided=True)
    return inspector.incomplete_mask_accepted


if __name__ == "__main__":
    observations = [affected("TIM", 0x00300070), affected("SPI", 0x00800070)]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
