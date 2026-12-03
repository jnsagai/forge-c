"""Verify evidence-bound continuation of individual SWE.1 repair."""
from types import SimpleNamespace

import pytest

from forge_factory.common import canonical_json, sha256_bytes
from forge_factory.inspection import partial
from forge_factory.lrtx import swe1_carry as carry, swe1_quality as quality


ORIGINAL = {"quality_id": "IQ-02", "severity": "CORRECTABLE", "input_uncertainty": False,
            "evidence": "Timer enablement is unconditional.", "required_action": "Qualify trigger mode."}
EXISTING = {"quality_id": "IQ-06", "severity": "CORRECTABLE", "input_uncertainty": False,
            "evidence": "The pass condition omits the expected status.", "required_action": "Name the return status."}


@pytest.mark.parametrize(("origin", "preservation", "closure", "findings", "advance"),
                         [("EXISTING", "PRESERVED", "CLOSED", [EXISTING], "same"),
                          ("INTRODUCED", "PRESERVED", "CLOSED", [EXISTING], "blocked"),
                          ("UNPROVEN", "PRESERVED", "CLOSED", [EXISTING], "blocked"),
                          ("EXISTING", "REGRESSION", "CLOSED", [EXISTING], "blocked"),
                          ("EXISTING", "PRESERVED", "OPEN", [EXISTING], "blocked"),
                          ("EXISTING", "PRESERVED", "CLOSED", [], "next")],
                         ids=["existing", "introduced", "unproven", "regression", "no-closure", "complete"])
def test_independent_comparison_controls_rework(tmp_path, monkeypatch, origin, preservation, closure,
                                               findings, advance):
    task, key = "requirements:g_input_capture", "ic_start"
    tk = f"{task}|{key}"
    before = {"statement": "The driver shall enable the timer.", "verification_criterion": "Observe the output state."}
    after = {**before, "statement": "Outside trigger mode, the driver shall enable the timer."}
    old_sha = sha256_bytes(canonical_json(before))
    new_sha = sha256_bytes(canonical_json(after))
    ref = {"swr": "SWR-049", "task": task, "key": key, "sha": new_sha, "obj": after, "siblings": [],
           "generated": False}
    other = {**ref, "swr": "SWR-050", "key": "ic_start_it", "sha": "other"}
    state = {"keys": {tk: {"reworks": 1, "stopped": None}}, "rework_target": {
        "key": tk, "swr": ref["swr"], "after": new_sha, "before": old_sha, "compared_to": old_sha,
        "criteria": ["IQ-02"], "previous_requirement": before, "requested_findings": {"F1": ORIGINAL},
    }}
    old_verdict = {"findings": [ORIGINAL], "passed": False}
    other_key = ("requirements:g_input_capture|ic_start_it", "other")
    other_verdict = {"findings": [], "passed": True}
    done = {(tk, old_sha): old_verdict, other_key: other_verdict}
    budget = {"calls": 0}
    monkeypatch.setattr(quality, "_state", lambda _: state)
    monkeypatch.setattr(quality, "_save_state", lambda *_: None)
    monkeypatch.setattr(quality, "_author_passed", lambda _: True)
    monkeypatch.setattr(quality, "_functional", lambda _: SimpleNamespace(iq_instructions=lambda *_: "Inspect one row."))
    monkeypatch.setattr(quality, "_contexts", lambda _: {})
    monkeypatch.setattr(quality, "_budget", lambda *_: budget)
    monkeypatch.setattr(quality, "_round_limit", lambda *_: None)
    monkeypatch.setattr(quality, "requirements", lambda _: [ref, other])
    monkeypatch.setattr(quality, "verdicts", lambda _: done)
    monkeypatch.setattr(quality, "summary", lambda _: None)
    monkeypatch.setattr(quality.V, "close_visit", lambda _: None)
    monkeypatch.setattr(quality.S, "packet", lambda **kwargs: kwargs)
    monkeypatch.setattr(partial, "pin_scope", lambda _: None)
    monkeypatch.setattr(partial, "settings", lambda _: {"enabled": True})
    monkeypatch.setattr(carry, "wanted", lambda _: False)
    monkeypatch.setattr(carry, "publish", lambda _: 0)

    def judge(ws, phase, task, build, check, budget):
        packet = build(None, None)
        assert packet["role"] == "swe1-inspector"
        doc = {"requirement_id": ref["swr"], "findings": findings}
        if "repair_comparison" in packet["output_schema"]["properties"]:
            proof = {"preservation": preservation, "preservation_evidence": "Vendor source bounds timer enablement.",
                     "repairs": {"F1": {"status": closure, "finding_index": 0 if closure == "OPEN" else -1}},
                     "origins": [{"index": 0, "origin": origin, "field": "verification_criterion",
                                  "excerpt": "Observe the output state."}] if findings else []}
            doc["repair_comparison"] = proof
            assert any(a["path"] == "lrtx:previous-requirement-and-repairs" for a in packet["artifacts"])
            if findings and origin == "EXISTING":
                unproven = {**proof, "origins": [{**proof["origins"][0], "excerpt": "Text absent before the edit."}]}
                assert check({**doc, "repair_comparison": unproven})
        assert not quality.S.validate(doc, packet["output_schema"]) and not check(doc)
        return {"status": "VALID", "doc": doc}

    monkeypatch.setattr(quality.V, "run_task", judge)
    quality.iq_inspect(tmp_path, "fixture")
    assert done[other_key] == other_verdict
    if advance == "same":
        assert not state.get("rework_blocked"), f"PREEXISTING_FINDING_WRONGLY_PAUSED:{state['keys'][tk]['stopped']}"
        assert state["rework_target"]["closed_findings"] == [ORIGINAL]
        assembly = tmp_path / ".forge-run/lrtx/SWE.1/assembly.json"
        assembly.write_text("{}")
        assert [x["swr"] for x in quality.pending_rework(tmp_path)] == ["SWR-049"]
    elif advance == "blocked":
        assert state["rework_blocked"] == "SWR-049" and not done[(tk, new_sha)]["passed"]
    else:
        assert "rework_target" not in state and done[(tk, new_sha)]["passed"]
