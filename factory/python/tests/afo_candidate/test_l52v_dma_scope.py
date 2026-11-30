"""Reproduce the L52V author gate accepting an incomplete vendor recovery service group."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.assurance import swe1_functional_checks as checks
from forge_factory.lrtx import swe1_functional as functional

SIGNATURE = "SWE.1 vendor recovery accepted uncovered operations in the TIM LL DMA requests group"
MISSING = {
    f"LL_TIM_{verb}DMAReq_{channel}"
    for verb in ("Disable", "IsEnabled")
    for channel in ("CC3", "CC4", "UPDATE")
}
DECLARED = {f"LL_TIM_EnableDMAReq_{channel}" for channel in ("CC3", "CC4", "UPDATE")}


def evaluate(workspace):
    task_id = "requirements:g_ll_dma_requests"
    task = {"id": task_id, "kind": "group", "functions": sorted(MISSING | DECLARED), "origins": []}
    ctx = {"recovery": True, "rules": {}, "template": {"fixed": {}, "attributes": [], "template_id": "test"}}
    item = {"id": "SWR-001", "key": "enable", "task": task_id, "operations": sorted(DECLARED),
            "statement": "When requested, the TIM LL driver shall enable the named DMA requests."}
    attrs = workspace / functional.ATTRS
    attrs.parent.mkdir(parents=True)
    requirement = workspace / functional.REQS
    line = f"- **SWR-001** {item['statement']}\n"
    requirement.write_text(line)
    assembly = workspace / ".forge-run/lrtx/SWE.1/assembly.json"
    assembly.parent.mkdir(parents=True)
    assembly.write_text(json.dumps({"open_points": {}}))

    def write_attributes(operations):
        attrs.write_text(json.dumps({"schema": functional.ATTR_SCHEMA, "template": "test",
                                     "requirements": [{**item, "operations": sorted(operations)}]}))

    with (patch.object(functional, "context", return_value=ctx),
          patch.object(functional, "plan", return_value=[task]),
          patch.object(functional, "validate_task", return_value=[])):
        write_attributes(DECLARED)
        omitted = checks.findings(workspace)
        write_attributes(MISSING | DECLARED)
        assert not checks.findings(workspace)
        write_attributes(DECLARED)
        points = {}
        lines = []
        for i, op in enumerate(sorted(MISSING)):
            label = f"OP-{i:016x}"
            points[label] = {"task": task_id}
            lines.append(f"- **{label}** (DMA requests): {op} applicability is unresolved in the reference manual.")
        assembly.write_text(json.dumps({"open_points": points}))
        assert checks.findings(workspace) == omitted  # an unpublished note cannot account for an operation
        requirement.write_text(line + "\n".join(lines) + "\n")
        assert not checks.findings(workspace)
    if not omitted:
        return False
    assert len(omitted) == 1 and "RECOVERY_OPERATIONS_UNACCOUNTED" in omitted[0]
    assert all(op in omitted[0] for op in MISSING)
    assert all(op not in omitted[0] for op in DECLARED)
    return True


def test_vendor_recovery_accounts_for_each_dma_operation(tmp_path):
    assert evaluate(tmp_path)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="l52v-dma-") as temporary:
        fixed = evaluate(Path(temporary))
    print("SYMPTOM_ABSENT" if fixed else "SYMPTOM_PRESENT:" + SIGNATURE)
    raise SystemExit(0 if fixed else 1)
