"""Reproduce the acceptance of an EARS-shaped statement without an actual condition or action."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 checker accepts bare template labels as an EARS condition or response"


def affected(module):
    operation = f"HAL_{module}_UnRegisterCallback"
    phrase = f"the {operation} function shall"
    item = {
        "statement": f"When placeholder, {phrase} status.",
        "oracle": "Invoke the READY handle with its supported callback identifier and observe HAL_OK.",
        "requirements": ["SWR-003"],
        "authority": f"software/hal/{module.lower()}.c#{operation}:L10-L50",
    }

    def check(statement):
        return design.specification_issues(operation, {"SWR-003"}, {"items": [{**item, "statement": statement}]})

    def placeholder(statement):
        return any(issue.startswith("SWE3_USPEC_SCHEMA_PLACEHOLDER:") for issue in check(statement))

    if not placeholder(item["statement"]):
        return True
    assert placeholder(f"When placeholder, {phrase} return HAL_OK.")
    assert placeholder(f"When the handle is in READY state, {phrase} status.")
    assert placeholder(f"While the handle is in READY state, when placeholder, {phrase} return HAL_OK.")
    assert not check(f"When the handle is in READY state, {phrase} return HAL_OK.")
    assert not check(f"When the callback identifier is valid, {phrase} return the current status.")
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
