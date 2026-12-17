"""Reproduce the inability to reuse a stopped but exactly repairable operation contract."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a sealed SWE.3 operation draft with two exact identifier fixes cannot be recovered as a scoped correction"


def affected(family):
    op = f"HAL_{family}_Init"
    typedef, alias = f"{family}_HandleTypeDef", f"{family.title()}_HandleTypeDef"
    macro, short = f"USE_HAL_{family}_REGISTER_CALLBACKS", f"USE_{family}_REGISTER_CALLBACKS"
    code = f"#if {macro} == 1\n#endif"
    signature = {"params": [{"name": "handle", "type": f"{typedef} *"}]}
    issues = [f"SWE3_PARAMETER_TYPE_CASE:{alias}:use the exact delivered identifier {typedef}",
              f"SWE3_VENDOR_IDENTIFIER:{short}:use the exact sealed C or architecture identifier"]
    bind = getattr(design, "contract_identifier_replacements", None)
    if bind is None:
        return True
    assert bind(op, signature, code, issues) == {alias: typedef, short: macro}
    assert bind(op, signature, "", issues) == {}
    assert bind(op, signature, code, [*issues, "SWE3_ORDERED_BEHAVIOR:unresolved operation step"]) == {}
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
