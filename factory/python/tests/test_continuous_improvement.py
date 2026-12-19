import asyncio
import json
import runpy
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from forge_factory.common import REPO_ROOT, utc_now
from forge_factory.lrtx import continuous_improvement as improvement
from forge_factory.lrtx import improvement_pre_run as pre_run


def setup(tmp_path):
    config = improvement.read_config(REPO_ROOT / "config/factory/continuous-improvement.json")
    config["database"] = str(tmp_path / "evidence.sqlite3")
    for role, status in (("supervisor", "MAINTENANCE_DISPATCHED"), ("maintainer", "REPAIR_DIAGNOSIS_REQUIRED")):
        path = tmp_path / (role + ".json")
        path.write_text(json.dumps({"updated_at": utc_now(), "status": status, "order": "WO-001", "fabro_run_id": "RUN-001"}))
        config["reviewers"][role]["heartbeat"] = str(path)
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps(config))
    store = improvement.Store(Path(config["database"]))
    store.initialize()
    return store, config, cfg


def evidence(store, line="twin"):
    facts = {"line": line, "order": "WO-001", "run": "RUN-001", "phase": "SWE.3", "cell": "inspection",
             "state": "SUCCEEDED", "supervisor": "MAINTENANCE_DISPATCHED", "maintainer": "REPAIR_DIAGNOSIS_REQUIRED",
             "maintenance_current": True, "progress": {"judged": 36}, "latest_role": "maintainer"}
    now = time.time()
    assert store.watch(line, facts, now - 61, 30) is None
    assert store.watch(line, facts, now - 30, 30) is None
    key = store.watch(line, facts, now, 30)
    assert key
    return key


def test_real_mcp_proposal_requires_both_roles(tmp_path):
    store, cfg, cfg_path = setup(tmp_path)
    key = evidence(store)

    async def call(tool, **kwargs):
        return await improvement.call_mcp(cfg_path, tool, kwargs)

    listed = asyncio.run(call("list_improvement_briefs"))
    assert [row["evidence"] for row in listed["cases"]] == [key]
    brief = asyncio.run(call("get_improvement_brief", evidence_id=key))
    assert brief["facts"]["run"] == "RUN-001"
    result = asyncio.run(call("submit_improvement_proposal", evidence_id=key,
                              question="Why is the diagnosis waiting after dispatch?",
                              hypothesis="The maintenance intake may lack a bound diagnosis receipt."))
    assert result["status"] == "AWAITING_INDEPENDENT_REVIEWS"
    assert not asyncio.run(call("list_improvement_briefs"))["cases"]
    store.review("supervisor", cfg, time.time())
    store.review("supervisor", cfg, time.time())
    seen = asyncio.run(call("get_improvement_brief", evidence_id=key))["disposition"]
    assert seen["reviews"] == {"supervisor": "AGREE"}
    assert seen["status"] == "AWAITING_INDEPENDENT_REVIEWS"
    store.review("maintainer", cfg, time.time())
    seen = asyncio.run(call("get_improvement_brief", evidence_id=key))["disposition"]
    assert seen["reviews"] == {"supervisor": "AGREE", "maintainer": "AGREE"}
    assert seen["status"] == "APPROVED_FOR_QUALIFICATION"
    resumed = improvement.Store(store.path)
    assert resumed.status()["recent_proposals"][0]["id"] == result["proposal"]
    with resumed.connect(write=True) as db, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE reviews SET decision='AGREE'")


def test_local_reviewers_cannot_approve_an_omniverse_case(tmp_path):
    store, cfg, _ = setup(tmp_path)
    key = evidence(store, line="omniverse2")
    answer = improvement.ModelProposal(question="Why is the diagnostic handoff stalled?",
                                       hypothesis="Repeated observations point to missing intake evidence.")
    store.propose(key, "gpt-subagent", "skill", answer)
    for role in improvement.REVIEWERS:
        store.review(role, cfg, time.time())
    proposal = store.status()["recent_proposals"][0]
    assert proposal["reviews"] == {} and proposal["approval"] is None


def test_each_delivered_report_requires_its_own_mcp_assessment(tmp_path):
    store, _, cfg_path = setup(tmp_path)
    def call(tool, **kwargs):
        return asyncio.run(improvement.call_mcp(cfg_path, tool, kwargs))

    first = improvement.ProgressReport(line="omniverse2", order="WO-001", run="RUN-001",
                                       reported_at="2026-12-16T08:03:00Z", summary="Current inspection is within its normal operating time.")
    second = first.model_copy(update={"reported_at": "2026-12-16T08:13:00Z"})
    first_id, second_id = store.record_report(first), store.record_report(second)
    assert first_id != second_id and store.record_report(first) == first_id
    assert {row["evidence"] for row in call("list_improvement_briefs")["cases"]} == {first_id, second_id}
    with pytest.raises(ValueError, match="different report"):
        store.record_report(first.model_copy(update={"summary": "Changed the observed inspection timing."}))
    assessed = call("submit_report_assessment", evidence_id=first_id, disposition="NO_CHANGE",
                    rationale="Verified work progressed after the current inspection interval.")
    assert call("get_improvement_brief", evidence_id=first_id)["assessment"]["sha256"] == assessed["sha256"]
    assert [row["evidence"] for row in call("list_improvement_briefs")["cases"]] == [second_id]
    answer = improvement.ModelProposal(question="Can the same evidence use fewer generated tokens?",
                                       hypothesis="Restricting exact-field replies may reduce completion tokens.")
    with pytest.raises(ValueError, match="Record an opportunity"):
        store.propose(second_id, "gpt-subagent", "skill", answer)
    call("submit_report_assessment", evidence_id=second_id, disposition="OPPORTUNITY",
         rationale="Run a paired replay against the current evidence and measure accepted output.")
    assert store.propose(second_id, "gpt-subagent", "skill", answer)
    assert not call("list_improvement_briefs")["cases"]


def test_mcp_keeps_a_compact_brief_available_after_assessment_and_proposal(tmp_path):
    store, _, cfg_path = setup(tmp_path)
    report = improvement.ProgressReport(
        line="omniverse2", order="WO-F014-SWE3-MODULE-20261211-23", run="01M9YNDSJAHA355VRVKH8Z6942",
        reported_at="2026-12-16T08:03:00Z", summary="The report includes independently verified progress. " * 8,
        evidence=["a" * 64, "b" * 64, "c" * 64],
    )
    key = store.record_report(report)
    answer = improvement.ReportAssessment(disposition="OPPORTUNITY", rationale="The candidate warrants a scoped replay. " * 7)
    asyncio.run(improvement.call_mcp(cfg_path, "submit_report_assessment", {"evidence_id": key, **answer.model_dump()}))
    proposal = improvement.ModelProposal(question="Can the same evidence use fewer generated tokens?",
                                         hypothesis="Restricting exact-field replies may reduce completion tokens.")
    proposed = asyncio.run(improvement.call_mcp(cfg_path, "submit_improvement_proposal", {"evidence_id": key, **proposal.model_dump()}))

    brief = asyncio.run(improvement.call_mcp(cfg_path, "get_improvement_brief", {"evidence_id": key}))
    assert len(improvement.canonical_json(brief)) <= improvement.MAX_BRIEF < len(json.dumps(brief, indent=2).encode())
    assert brief["assessment"]["disposition"] == "OPPORTUNITY"
    assert brief["disposition"]["proposal"] == proposed["proposal"]


def test_efficiency_opportunity_requires_exact_call_evidence(tmp_path, monkeypatch):
    store, cfg, cfg_path = setup(tmp_path)
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import model_log_kpis as kpi

    when = kpi.timestamp("2026-12-16T08:01:00Z")
    row = {"at": when, "capture": "a" * 64, "task": "inspect-item", "file": "private.json",
           "cohort": ("SWE.3", "inspector", "qwen"), "prompt": 120, "output": 40, "cached": None,
           "wall": 1000, "message_bytes": b"private input", "finish_reason": "stop",
           "visit": {"key": "b" * 64, "attempt": 1, "result": "REVISE", "issues": ["CITATION"]}}
    monkeypatch.setattr(kpi, "capture_rows", lambda *_: ([row], 0))
    snapshot = kpi.snapshot(tmp_path, "WO-001", kpi.timestamp("2026-12-16T07:02:00Z"),
                            kpi.timestamp("2026-12-16T08:02:00Z"), include_audit=True)
    report = improvement.ProgressReport(line="twin", order="WO-001", run="RUN-001",
                                       reported_at="2026-12-16T08:03:00Z", summary="One exact call was measured.")

    def call(tool, **kwargs):
        return asyncio.run(improvement.call_mcp(cfg_path, tool, kwargs))

    with pytest.raises(ValueError, match="work-order binding"):
        store.record_report(report.model_copy(update={"order": "WO-002"}), snapshot)
    with pytest.raises(ValueError, match="work-order binding"):
        store.record_report(report, {**snapshot, "invalid_captures": 1})
    key = store.record_report(report, snapshot)
    assert store.record_report(report, snapshot) == key
    assert call("get_improvement_brief", evidence_id=key)["efficiency_sha256"]
    metrics = call("get_improvement_brief", evidence_id=key, efficiency_page=0)
    assert metrics["cohort"]["validator_results"] == {"REVISE": 1}
    assert metrics["cohort"]["prompt_tokens"]["measured_sum"] == 120
    index = call("get_improvement_brief", evidence_id=key, efficiency_page=1)
    assert index["captures"][0]["capture"] == row["capture"]
    case = call("get_improvement_brief", evidence_id=key, capture_sha256=row["capture"])
    assert case["issues"] == ["CITATION"] and "private" not in json.dumps(case)

    answer = improvement.ReportAssessment(disposition="OPPORTUNITY", efficiency="OPPORTUNITY",
                                          rationale="Replay exact citations with a constrained selection.")
    with pytest.raises(ValueError, match="matching call evidence"):
        store.assess_report(key, "gpt-subagent", "skill", answer)
    with pytest.raises(ValueError, match="does not belong"):
        store.assess_report(key, "gpt-subagent", "skill", answer.model_copy(update={"log_evidence": ["c" * 64]}))
    assessment = call("submit_report_assessment", evidence_id=key, **answer.model_dump(exclude={"log_evidence"}),
                      log_evidence=[case["case_sha256"]])
    assert assessment["log_evidence"] == [case["case_sha256"]]
    proposed = call("submit_improvement_proposal", evidence_id=key,
                    question="Can scoped evidence choices lower invalid citations?",
                    hypothesis="Selecting only from an exact list may reduce retry calls.")
    for role in improvement.REVIEWERS:
        store.review(role, cfg, time.time())
    assert store.status()["recent_proposals"][0]["approval"]["proposal"] == proposed["proposal"]


def test_pre_run_review_requires_all_agents_for_every_change_on_the_same_candidate(tmp_path):
    def sealed(path, document):
        path.write_text(json.dumps({**document, "sha256": improvement.digest(document)}))

    request_path = tmp_path / "request.json"
    request = {
        "schema": "forge-c/improvement-pre-run-request/1", "line": "omniverse2",
        "predecessor": "WO-001", "successor": "WO-002", "candidate": "a" * 64, "qualification": "b" * 64,
        "changes": [{"id": "LCAPA-001", "evidence": "c" * 64}, {"id": "LCAPA-002", "evidence": "d" * 64}],
    }
    comparison = {
        "schema": "forge-c/improvement-comparison/1", "scope": "paired-replay",
        "baseline_order": request["predecessor"], "candidate_order": request["successor"],
        "candidate_runtime": request["candidate"], "acceptance_policy": "e" * 64, "paired_inputs": "f" * 64,
        "experiment": "0" * 64, "baseline_evidence": "1" * 64, "candidate_evidence": "2" * 64, "paired_items": 12,
        "measures": [
            {"name": "false-accepts", "unit": "items", "objective": "quality", "better": "lower",
             "baseline": 0, "candidate": 0, "minimum_improvement": 1},
            {"name": "verified-closure", "unit": "seconds", "objective": "speed", "better": "lower",
             "baseline": 160, "candidate": 130, "minimum_improvement": 5},
        ],
    }
    sealed(tmp_path / "comparison.json", comparison)
    request["comparison"] = improvement.digest(comparison)
    sealed(request_path, request)
    outcomes = {
        change["id"]: {"disposition": "APPROVE", "rationale": "The stated evidence meets the assigned role check."}
        for change in request["changes"]
    }
    records = {}
    for role in pre_run.ROLES:
        status = pre_run.check(request_path, tmp_path)
        assert not status["eligible"] and role in status["pending_roles"]
        records[role] = {
            "schema": "forge-c/improvement-pre-run-evaluation/1", "role": role, "actor": f"agent.{role}",
            "request": improvement.digest(request), "role_receipt": improvement.digest({"role": role}), "changes": outcomes,
        }
        sealed(tmp_path / f"{role}.json", records[role])
    assert pre_run.check(request_path, tmp_path)["eligible"]
    path = tmp_path / "comparison.json"
    path.unlink()
    absent = pre_run.check(request_path, tmp_path)
    assert not absent["eligible"] and absent["comparison"]["issue"] == "COMPARISON_EVIDENCE_REQUIRED"
    sealed(path, comparison)
    rejected = {**outcomes, "LCAPA-002": {"disposition": "REVISE", "rationale": "The packet can still include unrelated source."}}
    sealed(tmp_path / "inspector.json", {**records["inspector"], "changes": rejected})
    status = pre_run.check(request_path, tmp_path)
    assert not status["eligible"] and status["objections"] == {"inspector": {"LCAPA-002": "REVISE"}}
    sealed(tmp_path / "inspector.json", {**records["inspector"], "changes": {"LCAPA-001": outcomes["LCAPA-001"]}})
    with pytest.raises(ValueError, match="all changes"):
        pre_run.check(request_path, tmp_path)
    sealed(tmp_path / "inspector.json", records["inspector"])
    sealed(request_path, {**request, "qualification": "e" * 64})
    with pytest.raises(ValueError, match="exact candidate"):
        pre_run.check(request_path, tmp_path)


def test_quality_first_comparison_never_trades_quality_for_speed():
    from forge_factory.lrtx.improvement_comparison import Comparison

    doc = {"schema": "forge-c/improvement-comparison/1", "scope": "matched-live-runs",
           "baseline_order": "WO-001", "candidate_order": "WO-002", "candidate_runtime": "a" * 64,
           "acceptance_policy": "b" * 64, "paired_inputs": "c" * 64, "experiment": "d" * 64,
           "baseline_evidence": "e" * 64, "candidate_evidence": "f" * 64, "paired_items": 8}

    def compare(errors, seconds):
        body = {**doc, "measures": [
            {"name": "false-accepts", "unit": "items", "objective": "quality", "better": "lower",
             "baseline": 1, "candidate": errors, "minimum_improvement": 1},
            {"name": "verified-closure", "unit": "seconds", "objective": "speed", "better": "lower",
             "baseline": 100, "candidate": seconds, "minimum_improvement": 4.5},
        ]}
        return Comparison.model_validate({**body, "sha256": improvement.digest(body)}).outcome()

    assert not compare(2, 80)["demonstrated"]
    assert compare(0, 110)["demonstrated"]
    assert compare(1, 90)["demonstrated"]
    assert not compare(1, 98)["demonstrated"]


def test_swe3_supervisor_holds_an_improved_successor_while_any_role_is_pending(tmp_path, capsys):
    wrapper = runpy.run_path(str(REPO_ROOT / "scripts/swe3_admission_with_role_reviews.py"))
    controller_path = tmp_path / "controller.py"
    controller_path.write_text('''
def read(path):
    return {"capa_id": "LCAPA-001"}

def corrected_request(lane, orders, prior, request, rid, native=None):
    return request.get("proposed_successor")

def tick(lane, _, product):
    return corrected_request(lane, None, lane / "WO-001", product, "RUN-001")
''')
    controller = runpy.run_path(str(controller_path))
    inspected = []

    def gate(lane, line, predecessor, successor, source, capa):
        inspected.append((lane, line, predecessor, successor, source, capa))
        return {"eligible": False, "pending_roles": ["inspector"], "objections": {}}

    wrapper["bind"](controller, SimpleNamespace(check_successor=gate), "omniverse2")
    assert controller["tick"](tmp_path, None, {}) is None and not inspected
    assert controller["tick"](tmp_path, None, {"proposed_successor": {"work_order": "WO-002", "source": "source-1234567890abcdef"}}) is None
    assert inspected == [(tmp_path, "omniverse2", "WO-001", "WO-002", "source-1234567890abcdef", "LCAPA-001")]
    assert "AWAITING_ALL_ROLE_REVIEWS" in capsys.readouterr().out


def test_stale_feed_never_counts_toward_progress_signal(tmp_path):
    store, _, _ = setup(tmp_path)
    now = time.time()
    feed = {"schema": "forge-c/factory-floor/1", "updated_at": utc_now(),
            "monitor": {"connection": {"source_state": "STALE"}}}
    with pytest.raises(improvement.ObservationUnavailable, match="FLOOR_FEED_STALE"):
        improvement.project_feed(feed, "twin", now)
    key = evidence(store)
    assert store.brief(key)["samples"] == 3
    store.watch("twin", None, now, 30)
    facts = {**store.brief(key)["facts"], "latest_role": "maintainer"}
    assert store.watch("twin", facts, now + 60, 30) is None


def test_review_defers_if_live_run_changed(tmp_path):
    store, cfg, _ = setup(tmp_path)
    key = evidence(store)
    answer = improvement.ModelProposal(question="What delays the maintainer after dispatch?",
                                       hypothesis="The current intake may not include reproducible evidence.")
    store.propose(key, "gpt-subagent", "skill", answer)
    file = Path(cfg["reviewers"]["maintainer"]["heartbeat"])
    current = json.loads(file.read_bytes())
    file.write_text(json.dumps({**current, "fabro_run_id": "RUN-002"}))
    for role in improvement.REVIEWERS:
        store.review(role, cfg, time.time())
    saved = store.status()["recent_proposals"][0]
    assert saved["reviews"] == {"supervisor": "AGREE"} and saved["approval"] is None
