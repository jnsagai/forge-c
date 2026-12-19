"""Reproduce the forced SWE.1 parent on a legitimate architecture-derived sibling."""

from forge_factory.lrtx import structured, swe3_design as design
from forge_factory.lrtx.swe3_workproducts import operation_items


SIGNATURE = "the SWE.3 schema forces a direct SWE.1 parent onto an architecture-derived item in a mixed operation"


def affected(family):
    operation = f"HAL_{family}_Configure"
    parent, scenario = "SWR-003", f"SC_{family}_06"
    direct = {"form": "unconditional", "condition": "", "response": "clear the external clock mode",
              "oracle": "Observe the external clock mode field reset.", "requirements": [parent],
              "authority": f"{parent} and delivered operation {operation}."}
    derived = {"form": "unconditional", "condition": "", "response": "release the handle lock",
               "oracle": "Observe the handle lock becomes unlocked.", "requirements": [],
               "authority": f"Accepted scenario {scenario} and delivered operation {operation}."}
    schema = design.spec_item_schema({parent})
    assert not structured.validate(direct, schema)
    if structured.validate(derived, schema):
        return True

    items = [design.spec_item(operation, fields) for fields in (direct, derived)]
    assert not design.specification_issues(operation, {parent}, {"items": items}, scenario=scenario)
    assert design.specification_issues(operation, {parent}, {"items": items[1:]}, scenario=scenario) == [
        f"SWE3_MISSING_DIRECT_REQUIREMENTS:{parent}",
    ]
    assert design.specification_issues(operation, {parent}, {"items": items}, scenario="SC_OTHER_01")
    row = {"operation": operation, "scenario": scenario}
    unit = {"id": "SWU-HAL-03", "operations": [row]}
    allocated, architectural = operation_items(unit, row, {"answer": {"items": items}}, unit).values()
    assert allocated["requirements"] == [parent] and allocated["relation"] == "SWR_REFINEMENT"
    assert architectural["requirements"] == [] and architectural["relation"] == "ARCHITECTURE_REFINEMENT"
    assert architectural["scenario"] == scenario
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
