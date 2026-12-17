"""Reproduce an omitted same-file callee body for an asserted register postcondition."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_review as review

SIGNATURE = "the SWE.3 inspector receives a delegated register postcondition without the cited callee body"
EVIDENCE = "delivered-uspec-callee-definitions"


def exercise(root, peripheral):
    path = f"{peripheral.lower()}_driver.c"
    operation, helper = f"HAL_{peripheral}_Configure", f"{peripheral}_PORT"
    wrapper = f"void {operation}(Registers *target) {{ {helper}1_Configure(target); }}"
    body = f"static void {helper}1_Configure(Registers *target) {{ target->CTRL = saved_value; }}"
    delivered = f"{wrapper}\n{body}\n"
    (root / path).write_text(delivered)
    digest = hashlib.sha256(delivered.encode()).hexdigest()
    bundle = {"source": root, "catalog": {operation: {"path": path, "sha256": digest, "text": wrapper}}}
    item = {
        "statement": "Keep the original enable value.",
        "oracle": f"Read CTRL and verify ENABLE is set as defined by {helper}x_Configure.",
    }
    bound = review.specification_item_sources(bundle, operation, [], "USPEC-X", item)
    evidence = next((source for source in bound if source["path"] == EVIDENCE), None)
    if not evidence:
        return True
    definition, = json.loads(evidence["text"])
    assert definition["path"] == path and definition["sha256"] == digest
    assert definition["locator"].endswith(":L2-L2") and "target->CTRL = saved_value;" in definition["text"]
    unrelated = (
        f"Verify that {helper}x_Configure is called.",
        f"Read STATUS and verify DONE is set after {helper}x_Configure.",
    )
    for oracle in unrelated:
        assert EVIDENCE not in {source["path"] for source in review.specification_item_sources(
            bundle, operation, [], "USPEC-X", {**item, "oracle": oracle},
        )}
    return False


with TemporaryDirectory(dir=Path.cwd()) as temp:
    cases = [exercise(Path(temp), name) for name in ("COUNTER", "SERIAL", "CONVERTER")]
assert len(set(cases)) == 1
if cases[0]:
    print(f"SYMPTOM_PRESENT:{SIGNATURE}")
    raise SystemExit(1)
print("SYMPTOM_ABSENT")
