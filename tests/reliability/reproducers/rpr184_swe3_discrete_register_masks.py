"""Check that vendor register-mask probes use each physical bit named by the manual."""

from forge_factory.brownfield.checks import _expected_mask
from forge_factory.inspection.regmap import parse_section


SIGNATURE = "a comma-separated register field has no source-derived SWE.3 mask"


def affected(family, physical, expected):
    register = f"{family}_CTRL"
    parsed = parse_section(f"#### 2.1 Control ({register})\nAddress offset: 0x10\n"
                           f"Bits {physical} SOURCE[4:0]: selection\nBit 7 MODE: operating mode\n", family)
    registers = {register: parsed}
    assert _expected_mask(f"{register}_MODE", register, "MODE", registers) == ("mask", 0x80)
    result = _expected_mask(f"{register}_SOURCE_Msk", register, "SOURCE_Msk", registers)
    if result is None:
        return True
    assert result == ("mask", expected) and not result[1] & 0x80
    return False


if __name__ == "__main__":
    observations = [affected("TIM", "21, 20, 6, 5, 4", 0x00300070),
                    affected("SPI", "23, 12:10, 4", 0x00801C10)]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
