"""Reproduce the missing source-bound handoff for an independently reviewed USPEC."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe3_rework as rework
from forge_factory.lrtx import swe3_tasks as tasks


SIGNATURE = "the SWE.3 author has to reconstruct the repair scope and evidence from a raw inspector finding"


def affected(family):
    item, unit, op = "USPEC-HAL-02-02001", "SWU-HAL-02", f"HAL_{family}_Configure"
    quote = "and release the handle lock"
    rule = {"id": "IQ-05", "criterion": "Specify one independently judgeable obligation."}
    interfaces = {"items": {item: {"unit": unit, "operation": op, "statement": f"Update the register {quote}.",
                                   "oracle": "Observe the register and handle state.", "authority": "Delivered C.",
                                   "requirements": ["SWR-003"]}},
                  "operations": {op: {"path": f"software/hal/{family.lower()}.c", "locator": f"{op}:L10-L14",
                                      "source_sha256": "a" * 64}}}
    finding = {"group": "items", "scope_id": item, "target": item, "check": rule["id"], "quotation": quote,
               "finding_id": f"items/{item}/{rule['id']}", "evaluation": "Either behavior can fail independently.",
               "required_action": "Split the register and lock obligations.", "revalidation": [rule["id"]]}
    make_brief = getattr(rework, "item_repair_brief", None)
    if make_brief is None:
        return True
    brief = make_brief(finding, interfaces, {"uspec_quality": {"individual": [rule]}})
    assert brief["fields_with_exact_quote"] == ["statement"] and brief["criterion"]["expected"] == rule["criterion"]
    assert brief["item"] == item and brief["recheck"] == [rule["id"]]
    assert brief["preserve"]["swe1_trace"] == ["SWR-003"]
    assert brief["source"]["locator"] == f"{op}:L10-L14"

    calls = []

    def packet(**kwargs):
        return {**kwargs, "input_hash": tasks.identity(kwargs), "accounting": {"estimated_prompt_tokens": 2}}

    def response(request, **kwargs):
        calls.append(request)
        return {"errors": [], "doc": {"status": "complete"}}

    with TemporaryDirectory() as directory:
        runner = object.__new__(tasks.TaskRunner)
        runner.ws, runner.run, runner.previous = Path(directory), Path(directory) / "detail", None
        runner.roles, runner.intake = {"author": "local-author", "inspector": "local-inspector"}, {}
        runner.context, runner.gateway = 4096, "http://127.0.0.1"
        plan = {"target": item, "action": "SPLIT_USPEC"}
        repair = {"plan": plan, "repair_brief": brief, "finding": finding}
        with (
            patch.object(tasks.structured, "skill", return_value={"sha256": "fixture"}),
            patch.object(tasks.structured, "packet", side_effect=packet),
            patch.object(tasks.structured, "semantic_key", side_effect=lambda request: request["input_hash"]),
            patch.object(tasks.structured, "call", side_effect=response),
        ):
            for role in ("author", "inspector"):
                runner.perform(role, f"repair-{op}", "Process the assigned operation.", [], tasks.obj(status=tasks.TEXT),
                               lambda _: [], repair=repair, reserve=32)
    assert {row["path"]: json.loads(row["text"]) for row in calls[0]["sources"]} == {
        "assigned-repair-brief": brief, "assigned-repair-plan": plan,
    }
    assert calls[1]["sources"] == calls[1]["criteria"] == []
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
