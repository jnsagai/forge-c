"""Reproduce the rejection of a correct register mask with a delimited field annotation."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 register mask validator ignores a correct zero check with exact fields in a delimited annotation"


def affected(family):
    register = f"{family}_CTRL"
    fields = [{"symbol": f"{register}_FIELD", "field": "FIELD", "bits": [10, 4], "mask": 0x410}]
    design.register_clear_groups = lambda *_: [{"register": register, "fields": fields, "expected_mask": "0x00000410"}]
    legacy = {"oracle": f"Read {register}: (REG & 0x00000410U) == 0 (FIELD cleared)."}
    clear = {"oracle": f"Read {register}: (REG & 0x00000410U) == 0 — {register}_FIELD (bits 4–10) cleared —."}
    assert design.register_clear_claims({}, family, legacy)[0]["correct"]
    checks = design.register_clear_claims({}, family, clear)
    if not checks:
        return True
    assert checks == design.register_clear_claims({}, family, legacy)
    false_mask = {"oracle": clear["oracle"].replace("0x00000410", "0x00000010")}
    assert not design.register_clear_claims({}, family, false_mask)[0]["correct"]
    assert not design.register_clear_claims({}, family, {"oracle": clear["oracle"].replace(f"{register}_FIELD", "RESERVED")})
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
