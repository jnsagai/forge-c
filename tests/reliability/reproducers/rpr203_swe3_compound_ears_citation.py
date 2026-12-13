"""Reproduce a broad SWE.3 amendment for independently bound clause and citation formatting."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 author has to rewrite a compound obligation with a redundant join and a bound C locator"


def affected(family):
    operation = f"HAL_{family}_Start_IT"
    code = {"path": f"software/hal/{family.lower()}_driver.c", "locator": f"{operation}:L10-L14"}
    locator = f"source/hal/{family.lower()}_driver.c#HAL_{family}_StartIT:L10-L14"
    condition = "Where interrupt mode is configured, when both inputs are ready"
    draft = {"form": "complex", "condition": condition.replace(", when", ", and when"),
             "authority": f"{locator}; reviewed allocation", "response": "return HAL_OK",
             "oracle": "Observe the returned status.", "requirements": ["SWR-003"]}
    try:
        design.spec_item(operation, draft)
    except ValueError as exc:
        assert str(exc).startswith("SWE3_USPEC_FORM:")
    else:
        raise AssertionError("Reproducer draft no longer exercises the compound EARS validator")
    bind = getattr(design, "compound_condition_fields", None)
    if bind is None:
        return True
    fields = bind(draft, code)
    assert fields == {"condition": condition, "authority": f"{code['path']}#{code['locator']}; reviewed allocation"}
    item = design.spec_item(operation, {**draft, **fields})
    assert item["oracle"] == draft["oracle"] and item["requirements"] == draft["requirements"]
    assert not design.specification_issues(operation, {"SWR-003"}, {"items": [item]})
    assert not design.authority_issues(item, code)
    assert bind({**draft, "authority": draft["authority"].replace("L14", "L15")}, code) == {"condition": condition}
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
