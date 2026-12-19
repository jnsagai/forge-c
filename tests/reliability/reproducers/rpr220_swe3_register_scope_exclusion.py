"""Reproduce the rejection of a reference-manual citation that explicitly excludes a register."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 register scope checker treats an oracle citation exclusion as an access"


def affected(module, stem):
    operation = f"HAL_{module}_DefaultCallback"
    rule = {"manual": "reference.md", "operation_prefixes": [f"HAL_{module}_"], "register_stem": stem,
            "heading_pattern": rf"(?m)^## ({stem}\d+)$",
            "mention_pattern": rf"\b{stem}(\d+)(?:-(?:{stem})?(\d+))?\b",
            "authority_label": "Verified scoped manual"}
    with TemporaryDirectory() as temporary, patch.object(design.swe3_module, "rules", return_value={"register_scope": rule}):
        manual = Path(temporary) / rule["manual"]
        manual.write_text(f"## {stem}1\n## {stem}2\n")
        bundle = {"source": manual.parent, "files": {manual.name: design.sha256_bytes(manual.read_bytes())}}
        citation = f"The reference defines {stem}1 and {stem}2 (no {stem}3)."
        item = {"statement": "Observe the expected default behavior.", "oracle": citation}
        if design.register_scope_issues(bundle, operation, item):
            return True
        read = f"Read {stem}3 after the callback returns."
        assert design.register_scope_issues(bundle, operation, {**item, "oracle": f"{citation} {read}"})
        assert design.register_scope_issues(bundle, operation, {**item, "statement": read})
        assert design.register_scope_fields(bundle, operation, {"condition": "", "response": read, "oracle": citation}) == {
            "response": design.T,
        }
    return False


if __name__ == "__main__":
    observations = [affected("TIM", "CCMR"), affected("SPI", "CFG")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
