"""Reproduce an EARS response clause being counted as an extra precondition."""

from forge_factory.inspection import ears


SIGNATURE = "the EARS checker classifies a single trigger as complex when the response contains another conditional phrase"


def affected(family):
    operation = f"HAL_{family}_Start"
    response = f"the {operation} function shall start the operation and, when ready, return HAL_OK."
    event = ears.classify("When the channel has been selected, " + response)
    genuine_complex = ears.classify("While the unit is enabled, when the channel has been selected, " + response)
    assert genuine_complex == "COMPLEX"
    return event != "EVENT"


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
