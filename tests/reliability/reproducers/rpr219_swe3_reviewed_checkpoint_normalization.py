"""Reproduce loss of reviewed specs that need only mechanical source-bound corrections."""

from forge_factory.lrtx import swe3_phase as phase


SIGNATURE = "a reviewed SWE.3 checkpoint is discarded for an exact source spelling or duplicate parent"


def affected(family):
    normalize = getattr(phase, "canonicalize_reviewed_item", None)
    if normalize is None:
        return True
    lower, exact = f"{family.title()}_DMAError", f"{family}_DMAError"
    original = {
        "statement": f"The operation shall assign {lower} as the callback.",
        "oracle": f"Observe {lower} assigned to the error callback slot.",
        "authority": f"Source defines {lower} for the error branch.",
        "requirements": ["SWR-003", "SWR-009", "SWR-003"],
    }
    fault = f"SWE3_VENDOR_IDENTIFIER:{lower}:use the exact delivered identifier {exact}"
    revised = normalize(original, [fault])
    for field in ("statement", "oracle", "authority"):
        assert revised[field] == original[field].replace(lower, exact)
    assert revised["requirements"] == ["SWR-003", "SWR-009"]
    assert original["requirements"] == ["SWR-003", "SWR-009", "SWR-003"]
    assert normalize(original, [fault, "SWE3_USPEC_REGISTER_SCOPE:unknown register"]) == original
    assert normalize(original, [fault, f"SWE3_VENDOR_IDENTIFIER:{lower}:use the exact delivered identifier {exact}Unsafe"]) == original
    assert normalize(original, [f"SWE3_VENDOR_IDENTIFIER:{lower}:use the exact sealed C or architecture identifier"]) == original
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
