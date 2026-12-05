import json

import pytest

from forge_factory.inspection import process_acceptance, swe1_reassessment as review


def test_legacy_reassessment_binds_the_quality_stop_and_current_evidence(tmp_path, monkeypatch):
    ws = tmp_path / "workorders/WO-TIM/workspace"
    gates = ws / ".forge-run/gates/gate-log.jsonl"
    gates.parent.mkdir(parents=True)
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    reason = "STUCK: SWE1_NO_VERIFIED_PROGRESS: substantive findings did not shrink without new findings"
    stop = {"inspection_sha256": "inspection", "completed": 3, "limit": 3, "terminal_hold": reason}
    route = {"rework_policy": "VERIFIED_PROGRESS", "decision": "BLOCKED", "reason_code": "STUCK", "reason": reason,
             "progress_extension": {"progress": False}, "partial_loop_limit": stop}
    gates.write_text(json.dumps({"phase": "SWE.1", "step": "route", "gate": route}) + "\n")
    evidence = {"passed": 210, "total": 221, "baseline_id": "BL-SWE.1-003", "baseline_hash": "baseline",
                "inspection_sha256": "inspection", "findings": [{"finding_id": "F-1"}], "holds": []}
    recorded = {"status": "HOLD", "inspection_loop_limit": stop, "evidence": evidence}
    monkeypatch.setattr(review.partial, "manifest_for", lambda _: {"work_order": "WO-TIM"})
    monkeypatch.setattr(review.partial, "terminal_scope", lambda _: True)
    monkeypatch.setattr(review.partial, "terminal_review", lambda _: recorded)
    monkeypatch.setattr(process_acceptance, "swe1_evidence", lambda *_: evidence)

    receipt = review.reassess(ws)
    assert receipt["decision"] == "PASS_WITH_OPEN_FINDINGS"
    assert receipt["assessment"]["inspection_loop_limit"]["reason_code"] == "NO_VERIFIED_PROGRESS"
    review.immutable_json(review.path(ws), receipt)
    assert review.accepted(ws) == receipt
    evidence["holds"] = ["MANDATORY_CHECK_FAILED:SWE1-08"]
    with pytest.raises(ValueError, match="SWE1_REASSESSMENT_HOLD"):
        review.accepted(ws)
    evidence["holds"] = []
    route["progress_extension"]["progress"] = True
    gates.write_text(json.dumps({"phase": "SWE.1", "step": "route", "gate": route}) + "\n")
    with pytest.raises(ValueError, match="LEGACY_QUALITY_STOP_UNVERIFIED"):
        review.accepted(ws)
