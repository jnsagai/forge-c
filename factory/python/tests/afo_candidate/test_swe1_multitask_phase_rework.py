"""Replay L52AH's five-mode DMA completion finding through the real author entry point."""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from forge_factory.inspection import recovery_context, recovery_findings
from forge_factory.lrtx import swe1, swe1_functional as functional, visit
from forge_factory.registry import agents

MODES = ("time_base", "encoder", "input_capture", "output_compare", "pwm")
SWRS = {f"SWR-{i:03d}": {"task": f"requirements:{mode}", "key": f"{mode}_dma"}
        for i, mode in enumerate(MODES, 1)}
EXAMPLE = "SWR-099"
SCOPE = {**SWRS, EXAMPLE: {"task": "requirements:time_base", "key": "approved_example"}}


def finding(targets, category, detail):
    return recovery_findings.encode(
        {"targets": targets, "examples": [EXAMPLE], "group": "SET", "category": category,
         "action": "State the source-backed observable behavior.", "closure": "Verify the affected operations."},
        detail,
    )


def routed_rework():
    requests = [
        finding(["SWR-001"], "precondition", "Correct the time-base busy precondition."),
        finding(list(SWRS), "state_transition", "Record completion in all five modes."),
    ]
    outputs = {}
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(functional.L, "of_workspace", return_value=functional.L.FUNCTIONAL),
        patch.object(functional, "plan", return_value=[]),
        patch.object(swe1, "safety_text", return_value="ASPICE-only"),
        patch.object(functional, "_manifest", return_value={}),
        patch.object(recovery_context, "selected", return_value=True),
        patch.object(agents, "load_agents", return_value=([SimpleNamespace(id="swe1-author", max_turns=30)],)),
        patch.object(visit, "author_call_limit", return_value=30),
        patch.object(visit, "open_visit", return_value=({}, requests)),
        patch.object(functional.S, "record", side_effect=lambda ws, name, data: outputs.update({name: data})),
        patch.object(functional, "_visit", side_effect=lambda ws, model, budget, routed, *args, **kw: routed),
    ):
        ws = Path(temp)
        assembly = ws / ".forge-run/lrtx/SWE.1/assembly.json"
        assembly.parent.mkdir(parents=True)
        assembly.write_text(json.dumps({"swr": SCOPE}))
        routed = functional.visit(ws, "fixture")
    return routed, outputs["SWE.1/rework-routing.json"]


def test_all_owners_are_routed_and_each_author_passes_only_its_keys():
    routed, report = routed_rework()
    assert set(routed) == {row["task"] for row in SWRS.values()}
    assert len(report["findings"]) == 2
    for row in SWRS.values():
        instructions = routed[row["task"]]
        assert recovery_findings.target_keys(instructions) == {row["key"]}
        assert all("approved_example" not in msg for msg in instructions)
        assert any("completion in all five modes" in msg for msg in instructions)
        assert all(f"Read-only examples: ['{EXAMPLE}']" in msg for msg in instructions)
    assert "busy precondition" in routed["requirements:time_base"][0]


if __name__ == "__main__":
    routed, _ = routed_rework()
    if set(routed) == {"requirements:time_base"}:
        print("SYMPTOM_PRESENT:SWE1_MULTITASK_REPAIR_COLLAPSED")
        raise SystemExit(1)
    test_all_owners_are_routed_and_each_author_passes_only_its_keys()
    print("SYMPTOM_ABSENT")
