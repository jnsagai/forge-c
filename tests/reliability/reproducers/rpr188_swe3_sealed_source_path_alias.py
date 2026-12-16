"""Replay a citation with the correct sealed symbol and lines but an aliased source path."""

from forge_factory.common import sha256_bytes
from forge_factory.lrtx import swe3_design as design


SIGNATURE = "SWE.3 rejects a unique sealed source citation when its relative path has different case and an outer sources prefix"


def affected(family):
    operation = f"HAL_{family.upper()}_GetState"
    text = f"unsigned {operation}(void) {{ return 0; }}"
    source = {
        "path": f"software/hal/driver_{family}.c",
        "locator": f"{operation}:L10-L10",
        "text": text,
        "sha256": sha256_bytes(("// header\n" + text).encode()),
    }
    original = f"sources/software/hal/driver_{family.upper()}.c#{operation}:L10-L10"
    fields = {
        "form": "unconditional", "condition": "", "response": "return the driver state",
        "oracle": "Observe the driver state.", "requirements": ["SWR-003"], "authority": original,
    }
    rendered = design.spec_item(operation, fields, source)
    if issue := design.authority_issues(rendered, source):
        assert issue[0].startswith("SWE3_USPEC_AUTHORITY_UNRESOLVED:")
        return True
    assert rendered["authority"] == f"{source['path']}#{source['locator']}"
    invalid = {**fields, "authority": original.replace("L10-L10", "L10-L11")}
    assert design.authority_issues(design.spec_item(operation, invalid, source), source)
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("tim", "spi")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
