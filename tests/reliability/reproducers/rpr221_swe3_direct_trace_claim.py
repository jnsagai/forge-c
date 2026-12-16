"""Reproduce an architecture-derived specification claiming a structured direct refinement it lacks."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 checker accepts an explicit direct refinement claim absent from its structured trace"


def exercise(family):
    operation = f"HAL_{family}_DefaultCallback"
    scenario = f"SC_{family}_01"
    parent = "SWR-037"
    item = {
        "statement": f"The {operation} function shall leave the peripheral registers unchanged.",
        "oracle": "Observe peripheral writes between entry and return. Expect zero.",
        "requirements": [],
        "authority": f"{scenario}; derived from directly allocated {parent}; sealed C implementation.",
    }
    # The operation legitimately covers the parent through a separate item.
    allocated = {**item, "requirements": [parent],
                 "statement": f"The {operation} function shall return without invoking the application callback."}
    def check(obligation):
        return design.specification_issues(
            operation, {parent}, {"items": [obligation, allocated]}, scenario=scenario,
        )

    if not any(issue.startswith(f"SWE3_USPEC_DIRECT_TRACE:{parent}:") for issue in check(item)):
        return True
    assert not check({**item, "authority": f"{scenario}; directly allocated {parent} is background for this scenario."})
    assert not check({**item, "authority": f"{scenario}; this obligation is not derived from directly allocated {parent}."})
    assert not check({**item, "requirements": [parent]})
    assert any(issue.startswith(f"SWE3_USPEC_DIRECT_TRACE:{parent}:")
               for issue in check({**item, "requirements": ["SWR-002"]}))
    return False


if __name__ == "__main__":
    observations = [exercise(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
