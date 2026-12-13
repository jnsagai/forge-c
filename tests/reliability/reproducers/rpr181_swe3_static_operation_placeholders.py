"""Reproduce the empty authored unit labels that duplicated sealed operations."""

from forge_factory.lrtx import swe3_design as design
from forge_factory.lrtx import swe3_diagrams as diagrams


SIGNATURE = "empty authored unit labels duplicate source-owned operations in a static design"


def has_duplicate(nodes):
    try:
        diagrams.element_names("static", nodes)
    except ValueError as exc:
        if str(exc).startswith("SWE3_DIAGRAM_DUPLICATE_ELEMENT:"):
            return True
        raise
    return False


def affected(family):
    unit = {"name": "SWU-LL-07", "kind": "unit", "members": []}
    sealed = [unit]
    proposed = []
    for action in ("Enable", "Disable"):
        operation = f"LL_{family}_{action}"
        sealed.append({"name": operation, "kind": "operation", "members": [f"void {operation}(void)"]})
        proposed.append({"name": operation, "kind": "unit", "members": []})
    interface = {"name": "Clock service", "kind": "interface", "members": ["request"]}
    authored = [*proposed, interface]

    def bind(elements):
        return design.bind_static_elements(elements, {}, {}, sealed)

    assert has_duplicate(bind([{**proposed[0], "members": ["conflicting information"]}]))
    assert has_duplicate(bind([interface, interface]))
    result = bind(authored)
    if has_duplicate(result):
        return True
    assert result == [*sealed, interface]
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
