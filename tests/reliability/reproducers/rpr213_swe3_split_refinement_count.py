"""Reproduce the loss of an explicit count when split results are called refinements."""

from forge_factory.lrtx import swe3_rework as rework


SIGNATURE = "a SWE.3 atomicity finding explicitly requesting three refinements reverts to a two-item split"


if __name__ == "__main__":
    observations = []
    for layer in ("HAL", "LL"):
        item = f"USPEC-{layer}-03-10024"
        action = f"Split {item} into three separate refinements: (1) one, (2) two, and (3) three."
        count = rework.assigned_split_count({"required_action": action})
        assert rework.assigned_split_count({"required_action": action.replace("refinements", "obligations")}) == 3
        assert rework.assigned_split_count({"required_action": f"Split {item} into separate items."}) == 2
        assert count in (2, 3)
        observations.append(count == 2)
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
