"""Reproduce a specification whose authority denies its populated direct trace."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 checker accepts a populated direct trace explicitly described as empty"
ERROR = "SWE3_USPEC_DIRECT_TRACE:"


def exercise(family):
    operation = f"HAL_{family}_Configure"
    scenario = f"SC_{family}_01"
    parent = "SWR-029"
    explanation = f"{scenario}; not in the enumerated obligations, so the requirements list is empty."
    item = {
        "statement": f"The {operation} function shall leave the handle ready.",
        "oracle": "Read the handle state at return. Expect READY.",
        "requirements": [parent],
        "authority": explanation,
    }
    allocated = {**item,
                 "statement": f"The {operation} function shall configure the selected channel.",
                 "authority": f"{scenario}; refines directly allocated {parent}."}

    def check(obligation):
        return design.specification_issues(
            operation, {parent}, {"items": [obligation, allocated]}, scenario=scenario,
        )

    if not any(issue.startswith(ERROR) for issue in check(item)):
        return True
    assert not check({**item, "requirements": []})
    assert not check({**item, "authority": f"{scenario}; the requirements list is empty for a different variant."})
    assert not check({**item, "authority": f"{scenario}; the requirements list is empty only in the debug example."})
    assert not check({**item, "authority": f"{scenario}; the requirements list is not empty."})
    assert any(issue.startswith(ERROR) for issue in check({**item, "authority": f"{scenario}. Requirements array is empty."}))
    corrected = {**item, "requirements": []}
    pending = {**item, "statement": f"The {operation} function shall keep the remaining channels idle."}
    all_items = {"items": [corrected, pending, allocated]}
    assert not design.specification_issues(operation, {parent}, all_items, scenario=scenario, amended_items=[corrected])
    assert any(issue.startswith(ERROR) for issue in design.specification_issues(
        operation, {parent}, all_items, scenario=scenario, amended_items=[pending],
    ))
    return False


if __name__ == "__main__":
    observations = [exercise(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
