"""Regression of the L52AJ owner error and L52AG closure error on a frozen baseline."""
import copy
import json

import pytest

from forge_factory.afo import bundle
from forge_factory.common import utc_now
from forge_factory.inspection import completeness, gate, recovery_findings as repairs
from forge_factory.lrtx import review, visit
from forge_factory.reliability import observe


@pytest.mark.parametrize("item,rule,field", [
    ("SWE1-05", repairs.OWNER_REQUIRED, "repairs[0].group"),
    ("SWE1-02", repairs.CLOSURE_TARGET_MISMATCH, "repairs[].closure_ids"),
])
def test_diagnose_and_retry_only_the_failed_inspector_check(tmp_path, monkeypatch, item, rule, field):
    ws = tmp_path / "WO-F014-SWE1-TIMM-FIXTURE" / "workspace"
    folder = ws / ".forge-run"
    folder.mkdir(parents=True)
    started = utc_now()
    bl = {"baseline_hash": "a" * 64, "frozen_at": started}
    key = f"inspect:{bl['baseline_hash'][:16]}:{item}"
    prior_key = f"inspect:{bl['baseline_hash'][:16]}:SWE1-01"
    (folder / "manifest.json").write_text(json.dumps({
        "work_order": ws.parent.name, "created_at": started, "driver": "TIM",
        "factory_revision": {"commit": "b" * 64, "basis": "recorded_at_launch"},
    }))
    bad = {"verdict": "FAIL", "findings": ["Capture coverage is incomplete."], "evidence_checked": ["capture.md"],
           "repairs": [{"group": "SET", "targets": [], "examples": [], "category": "source_trace"}]}
    checks = {}
    if rule == repairs.CLOSURE_TARGET_MISMATCH:
        checks = {"P": {"successors": {"capture": ["SWR-003"]}, "group": "capture"}}
        bad["closure_checks"] = [{"id": "P", "result": "OPEN", "source": "capture.md"}]
        bad["repairs"][0].update(group="capture", targets=["SWR-004"], closure_ids=["P"])

    def check(answer):
        return review.validate_verdict(answer, {"capture.md"}) + repairs.validate_closure(answer, checks)

    initial_errors = check(bad)
    assert repairs.validation_rule(initial_errors[0]) == rule
    reason = f"{completeness.RETRY_EXHAUSTED}:{item}:REPEATED_VALIDATION_ERRORS"
    log = folder / "lrtx/SWE.1/inspections.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"status": "FAILED", "at": started, "issues": [reason, f"{item}: {initial_errors[0]}"],
                              "retry_exhaustion": {"baseline_hash": bl["baseline_hash"], "item": item,
                                                   "reason": "REPEATED_VALIDATION_ERRORS"}}) + "\n")
    assert completeness.retry_exhaustion(ws, "SWE.1", bl, None, started) == f"{reason}:{rule}"
    gate._state(ws, "SWE.1", {"step": "route", "gate": {"decision": "BLOCKED", "reason": f"{reason}:{rule}"}})
    failure = bundle.build(ws, ws.parent.name, "ATT-TEST", open_capa=set())
    assert failure["failure_class"] == "FACTORY_CODE_DEFECT"
    assert failure["error_code"] == f"{completeness.RETRY_EXHAUSTED}:{item}:{rule}"
    observation, = observe.from_workspace(ws)
    assert set(observation["gate_cause"]["reason_refs"]) == {item, rule}

    def packet(task, findings, previous):
        return {"input_hash": task, "task": task, "role": "swe1-inspector", "model": "fixture", "accounting": {},
                "output_schema": {"type": "object"}, "feedback": repairs.retry_feedback(findings, previous)}

    calls = []
    good = copy.deepcopy(bad)
    if rule == repairs.OWNER_REQUIRED:
        good["repairs"][0]["group"] = "capture"
    else:
        good["repairs"][0]["targets"] = ["SWR-003"]

    def model(p, **kwargs):
        calls.append(p["task"])
        if p["task"] == prior_key:
            answer = {"verdict": "PASS", "findings": [], "evidence_checked": ["capture.md"]}
        elif p["feedback"]:
            assert field in p["feedback"][0]
            answer = good
        else:
            answer = bad
        return {"doc": answer, "errors": [], "usage": {}, "wall_ms": 1, "finish_reason": "stop"}

    monkeypatch.setattr(visit.S, "call", model)
    budget = {"calls": 0, "max_calls": 3, "visit": started, "schema_mode": "schema", "schema_mode_basis": "fixture"}
    previous_check = lambda f, p: packet(prior_key, f, p)  # noqa: E731
    prior_response = visit.run_task(ws, "SWE.1", prior_key, previous_check, lambda doc: [], budget)
    assert prior_response["status"] == "VALID"
    checkpoint = visit._ckpt(ws, "SWE.1", prior_key)
    prior_bytes = checkpoint.read_bytes()
    assert visit.run_task(ws, "SWE.1", prior_key, previous_check, lambda doc: [], budget)["reused"]
    response = visit.run_task(ws, "SWE.1", key, lambda f, p: packet(key, f, p), check, budget)
    assert calls == [prior_key, key, key]
    assert response["status"] == "VALID" and response["doc"]["verdict"] == "FAIL"
    assert response["doc"]["findings"] == bad["findings"] and checkpoint.read_bytes() == prior_bytes
