"""Reproduce broad USPEC amendments for source identifiers that can be bound precisely."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 author has to rewrite an obligation to correct a source identifier already bound by delivered evidence"


def affected(family):
    operation = f"HAL_{family}_Start"
    material = {
        "code": {"locator": f"{operation}:L10-L14", "text": "assert_param(IS_SUPPORTED(instance));"},
        "assertions": {"assert_param_effect": "NO_OP", "definition_conditions": {
            "config.h#assert_param:L15-L15": [("ifdef", "USE_FULL_ASSERT", "else")],
        }},
    }
    previous_operation = f"{family}_{family}_Start"
    previous_assertion = f"USE_{family}_{family}_ASSERT"
    text = f"Read the source of {previous_operation}. Confirm the build uses {previous_assertion} unset."
    bind = getattr(design, "operation_identifier_bindings", None)
    if bind is None:
        return True
    assert bind(operation, material, text) == {previous_operation: operation, previous_assertion: "USE_FULL_ASSERT"}
    assert not bind(operation, {"code": material["code"]}, f"Check {previous_assertion} unset.")
    assert not bind(operation, material, f"Use {previous_assertion} enabled.")
    assert not bind(operation, material, f"{previous_operation} is externally visible.")
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
