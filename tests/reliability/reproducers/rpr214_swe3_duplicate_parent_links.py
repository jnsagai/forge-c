"""Reproduce repeated copies of one SWE.1 allocation in a rendered USPEC."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a SWE.3 specification exports repeated copies of the same SWE.1 parent link"


if __name__ == "__main__":
    seen = []
    for family in ("TIM", "SPI"):
        operation = f"HAL_{family}_Stop_DMA"
        parents = ["SWR-009", "SWR-003", "SWR-009", "SWR-003"]
        fields = {"form": "unconditional", "condition": "", "response": "stop the transfer", "oracle": "Observe the transfer.",
                  "authority": "Delivered C L6-L8.", "requirements": parents}
        item = design.spec_item(operation, fields)
        expected = design.spec_item(operation, {**fields, "requirements": ["SWR-009", "SWR-003"]})
        assert item in (expected, {**expected, "requirements": parents})
        assert not design.specification_issues(operation, set(parents), {"items": [item]})
        seen.append(item != expected)
    assert len(set(seen)) == 1
    if seen[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
