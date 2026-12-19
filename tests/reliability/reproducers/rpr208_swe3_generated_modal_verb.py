"""Reproduce incorrect response inflection after the factory-generated modal."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 renderer places an inflected verb after its generated shall"


def affected(family):
    operation = f"HAL_{family}_DeInit"
    fields = {"form": "unconditional", "condition": "", "oracle": "Observe the delivered behavior.",
              "authority": "Delivered callback declaration.", "requirements": ["SWR-003"]}
    responses = {
        "accepts the callback argument": "accept the callback argument",
        "leaves register fields unchanged": "leave register fields unchanged",
        "returns void": "return void",
        "suppresses the unused-argument warning": "suppress the unused-argument warning",
    }
    observed = []
    for draft, base in responses.items():
        item = design.spec_item(operation, {**fields, "response": draft})
        prefix = f"The {operation} function shall "
        assert item["statement"] in {f"{prefix}{base}.", f"{prefix}{draft}."}
        assert {key: item[key] for key in ("oracle", "authority", "requirements")} == {
            key: fields[key] for key in ("oracle", "authority", "requirements")
        }
        observed.append(item["statement"] == f"{prefix}{draft}.")
    sentinel = "observe accepts_status before recording the result"
    assert design.spec_item(operation, {**fields, "response": sentinel})["statement"].endswith(f"shall {sentinel}.")
    return any(observed)


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
