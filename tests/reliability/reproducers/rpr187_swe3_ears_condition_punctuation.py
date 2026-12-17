"""Reproduce the double punctuation introduced at a generated EARS clause boundary."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 EARS renderer places a clause comma after an authored sentence period"


def affected(operation, form, condition):
    fields = {
        "form": form,
        "condition": condition,
        "response": "return HAL_ERROR",
        "oracle": "Observe the return value.",
        "requirements": ["SWR-003"],
        "authority": "Test fixture.",
    }
    original = design.spec_item(operation, fields)
    expected = design.spec_item(operation, {**fields, "condition": condition.removesuffix(".")})
    if original != expected:
        assert {**original, "statement": original["statement"].replace(".,", ",", 1)} == expected
        return True
    return False


if __name__ == "__main__":
    observations = [
        affected("HAL_TIM_SlaveConfig", "if", "the helper returns a value other than HAL_OK."),
        affected("HAL_SPI_Transfer", "when", "the driver has armed the transfer interrupt (TXE == 1)."),
    ]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
