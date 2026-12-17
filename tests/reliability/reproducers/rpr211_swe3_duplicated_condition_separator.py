"""Reproduce a stray separator before the factory-generated EARS comma."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a trailing semicolon in a typed SWE.3 condition appears before the generated comma"


def affected(family):
    operation = f"HAL_{family}_Start_DMA"
    condition = "the DMA line is selected; Length is between 1 and 65535"
    fields = {"form": "where", "condition": condition, "response": "arm the transfer", "authority": "Delivered C.",
              "oracle": "Read transfer length; compare it with the requested length.", "requirements": ["SWR-003"]}
    expected = design.spec_item(operation, fields)
    observed = design.spec_item(operation, {**fields, "condition": condition + ";"})
    assert expected["statement"] == f"Where {condition}, the {operation} function shall arm the transfer."
    assert observed in (expected, {**expected, "statement": expected["statement"].replace("65535,", "65535;,")})
    return observed != expected


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
