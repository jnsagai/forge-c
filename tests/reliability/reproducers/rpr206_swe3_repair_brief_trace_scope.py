"""Reproduce the contradictory protection of an explicitly assigned trace field."""

from forge_factory.lrtx import swe3_rework as rework


SIGNATURE = "the SWE.3 repair brief protects the SWE.1 trace even when that field is explicitly assigned for repair"


def affected(family):
    item, unit, op = "USPEC-HAL-03-03010", "SWU-HAL-03", f"HAL_{family}_Init"
    rule = {"id": "IQ-12", "criterion": "Keep the documented and structured allocation consistent."}
    interfaces = {"items": {item: {"unit": unit, "operation": op, "statement": "Verify the delivered configuration.",
                                   "oracle": "Observe the configured value.", "authority": "No SWE.1 link.",
                                   "requirements": ["SWR-029"]}},
                  "operations": {op: {"path": f"software/hal/{family.lower()}.c", "locator": f"{op}:L10-L14",
                                      "source_sha256": "a" * 64}}}
    finding = {"group": "items", "scope_id": item, "target": f"{item} authority narrative and requirements field",
               "check": rule["id"], "quotation": "No SWE.1 link.", "finding_id": f"items/{item}/{rule['id']}",
               "evaluation": "The declared trace disagrees with structured metadata.",
               "required_action": "Resolve the conflict using approved requirements and delivered code.",
               "revalidation": [rule["id"]]}
    criteria = {"uspec_quality": {"individual": [rule]}}
    brief = rework.item_repair_brief(finding, interfaces, criteria)
    if "swe1_trace" in brief["preserve"]:
        return True
    assert brief["assigned_fields"] == ["authority", "requirements"]
    assert brief["current_swe1_trace"] == ["SWR-029"]
    assert brief["fields_with_exact_quote"] == ["authority"]
    unrelated = rework.item_repair_brief({**finding, "target": f"{item} oracle"}, interfaces, criteria)
    assert unrelated["assigned_fields"] == ["oracle"] and unrelated["preserve"]["swe1_trace"] == ["SWR-029"]
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
