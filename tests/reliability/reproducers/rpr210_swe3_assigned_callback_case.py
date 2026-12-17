"""Reproduce a case-mismatched callback that bypasses the existing source-bound repair."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a case-mismatched callback assigned by delivered C bypasses the SWE.3 identifier check"


def affected(family):
    operation = f"HAL_{family}_Start_DMA"
    symbol, alias = f"{family}_DMAError", f"{family.title()}_DMAError"
    code = {"text": f"handle->XferErrorCallback = {symbol};"}
    item = {"statement": f"The {operation} function shall install {alias}.", "oracle": f"Observe {alias} on transfer error."}
    assert design.callback_identifier_bindings(code, item["statement"]) == {alias: symbol}
    found = design.specification_behavior_issues({}, operation, item, code)
    expected = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {symbol}"
    assert found in ([], [expected])
    corrected = {key: value.replace(alias, symbol) for key, value in item.items()}
    assert not design.specification_behavior_issues({}, operation, corrected, code)
    ambiguous = {"text": f"{code['text']} handle->XferErrorCallback = {symbol.lower()};"}
    assert not design.specification_behavior_issues({}, operation, item, ambiguous)
    return found == []


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
