"""Replay L52AE's first phase rework without a model or the live line."""
import json
from types import SimpleNamespace

import pytest

from forge_factory.common import sha256_bytes
from forge_factory.inspection import recovery_context, recovery_findings, recovery_lineage
from forge_factory.inspection.engine import Store
from forge_factory.lrtx import structured as packets
from forge_factory.lrtx import swe1, swe1_carry, swe1_functional as author, swe1_quality, visit
from forge_factory.registry import agents


@pytest.mark.parametrize("valid_retry", [True, False])
def test_phase_verification_repair_keeps_the_approved_sibling(tmp_path, monkeypatch, valid_retry):
    task = {"id": "requirements:g_state_queries"}
    original = {"key": "tim_ch_state_query", "statement": "The driver shall return the channel state.",
                "verification_criterion": "Derivation from HAL_TIM_Get. F"}
    sibling = {"key": "tim_active_channel_query", "statement": "The driver shall return the active channel.",
               "verification_criterion": "Observe the requested active channel."}
    fixed = {**original, "verification_criterion": "Derivation from HAL_TIM_GetChannelState (IN-06, L6914-L6937)."}
    changed_sibling = {**sibling, "verification_criterion": "Read both channel state variables."}
    replay = {"requirements": [fixed, changed_sibling], "open_points": []}
    group = {"requirements": [original, sibling], "open_points": ["Preserve this independent open point."]}
    findings = [recovery_findings.encode({
        "targets": ["SWR-043"], "examples": ["SWR-044"], "group": "g_state_queries", "category": "verification",
        "action": "Complete the vendor-function reference for SWR-043.",
        "closure": "Verify HAL_TIM_GetChannelState and the IN-06 location.",
    }, "SWR-043 has a truncated vendor function reference.")]
    amap = {
        "swr": {"SWR-043": {"task": task["id"], "key": original["key"]},
                "SWR-044": {"task": task["id"], "key": sibling["key"]}},
        "files": [],
    }
    packets.record(tmp_path, "SWE.1/assembly.json", amap)
    checkpoint = {"task": task["id"], "status": "VALID", "base_hash": "group-packet", "doc": group}
    ck = visit._ckpt(tmp_path, "SWE.1", task["id"])
    ck.parent.mkdir()
    ck.write_text(json.dumps(checkpoint))
    frozen_path = tmp_path / recovery_lineage.ATTR
    frozen_path.parent.mkdir(parents=True)
    frozen_raw = json.dumps({"requirements": [
        {"id": swr, "task": task["id"], **row} for swr, row in zip(amap["swr"], group["requirements"], strict=True)
    ]}).encode()
    frozen_path.write_bytes(frozen_raw)
    baseline = {"baseline_hash": "a" * 64, "files": {recovery_lineage.ATTR: sha256_bytes(frozen_raw)}}
    recovery_lineage.freeze(tmp_path, baseline)

    monkeypatch.setattr(author.L, "of_workspace", lambda _: author.L.FUNCTIONAL)
    monkeypatch.setattr(author, "plan", lambda _: [task])
    monkeypatch.setattr(author, "context", lambda _: {"template": {"attributes": list(original)}})
    monkeypatch.setattr(author, "_manifest", lambda _: {})
    monkeypatch.setattr(author, "task_sources", lambda *_: [])
    monkeypatch.setattr(author, "validate_task", lambda *_: [])
    monkeypatch.setattr(author, "consistency", lambda *_: [])
    monkeypatch.setattr(author, "self_check", lambda *_: [])
    monkeypatch.setattr(author, "assemble", lambda *_: amap)
    monkeypatch.setattr(author, "reply", lambda _, status, issues, *a, **k: {"status": status, "issues": issues})
    monkeypatch.setattr(agents, "load_agents", lambda: ([SimpleNamespace(id="swe1-author", max_turns=8)], None))
    monkeypatch.setattr(swe1, "safety_text", lambda _: "QM")
    monkeypatch.setattr(swe1_carry, "wanted", lambda _: False)
    monkeypatch.setattr(recovery_context, "selected", lambda _: True)
    monkeypatch.setattr(Store, "latest_baseline", lambda *_: baseline)
    monkeypatch.setattr(visit, "last_finished", lambda *_: "previous")
    monkeypatch.setattr(visit, "author_call_limit", lambda *a: 8)
    monkeypatch.setattr(visit, "open_visit", lambda *a: ({"calls": 0, "max_calls": 8, "schema_mode": "json_schema",
                                                       "schema_mode_basis": "fixture"}, findings))
    monkeypatch.setattr(swe1_quality, "_functional", lambda _: author)
    monkeypatch.setattr(packets, "source", lambda *_: {})
    monkeypatch.setattr(author, "rework_instructions", lambda *args: "Return only the requested requirement.")
    one = {"type": "object", "required": ["requirement"], "additionalProperties": False,
           "properties": {"requirement": {"type": "object"}}}
    monkeypatch.setattr(author, "rework_schema", lambda _: one)
    monkeypatch.setattr(packets, "packet", lambda **kw: {"input_hash": "one-row", "accounting": {}, **kw})
    monkeypatch.setattr(author, "task_packet", lambda *a: {
        "input_hash": "group-packet", "output_schema": {"type": "object"}, "role": "swe1-author", "accounting": {},
    })
    calls = []

    def model(packet, **kwargs):
        properties = packet["output_schema"].get("properties", {})
        calls.append(properties)
        document = ({"requirement": fixed, "finding_checks": {"F1": "Completed the vendor locator."}}
                    if valid_retry and "requirement" in properties and len(calls) == 2 else replay)
        return {"doc": document, "errors": packets.validate(document, packet["output_schema"]), "usage": None,
                "wall_ms": 1, "finish_reason": "stop"}

    monkeypatch.setattr(packets, "call", model)
    result = author.visit(tmp_path, "fixture")
    if valid_retry:
        assert result["status"] == "PASS", result["issues"]
    else:
        assert result["status"] == "FAILED", result["issues"]
        assert author.visit(tmp_path, "fixture", resume=True)["status"] == "FAILED"
    assert len(calls) == 2 and all(set(schema) == {"requirement", "finding_checks"} for schema in calls)
    actual = json.loads(ck.read_bytes())["doc"]
    assert actual == {**group, "requirements": [fixed if valid_retry else original, sibling]}
    assert frozen_path.read_bytes() == frozen_raw
