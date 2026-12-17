"""Reproduce the acceptance of a compilable state diagram with filler transition labels."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 author can submit a compilable state view whose transitions have placeholder labels"


def affected(family):
    busy, ready = f"{family}_BUSY", f"{family}_READY"
    transitions = [
        {"source": "INITIAL", "target": busy, "relationship": "placeholder"},
        {"source": busy, "target": ready, "relationship": "Parameter."},
    ]
    assert design.diagram_source({"states": [busy, ready], "transitions": transitions}).count("-->") == 2
    validator = getattr(design, "state_transition_issues", None)
    if validator is None:
        return True
    issues = validator(transitions)
    assert [issue.split(":")[1] for issue in issues] == ["1", "2"]
    transitions[0]["relationship"] = f"{family}_Begin takes the operation lock"
    assert validator(transitions) == issues[1:]
    transitions[1]["relationship"] = f"{family}_Begin returns when the register write completes"
    assert not validator(transitions)
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
