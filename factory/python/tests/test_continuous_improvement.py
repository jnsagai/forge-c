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


def observed(store, line, order, run="RUN-001"):
    """Sealed evidence for one line, order and run from three repeated observations."""
    facts = {"line": line, "order": order, "run": run, "phase": "SWE.3", "cell": "inspection",
             "state": "SUCCEEDED", "supervisor": "MAINTENANCE_DISPATCHED", "maintainer": "REPAIR_DIAGNOSIS_REQUIRED",
             "maintenance_current": True, "progress": {"judged": 36}, "latest_role": "maintainer"}
    now = time.time()
    store.watch(line, facts, now - 61, 30)
    store.watch(line, facts, now - 30, 30)
    key = store.watch(line, facts, now, 30)
    assert key
    return key


def proposed(store, line, order):
    answer = improvement.ModelProposal(question="Why is the diagnosis waiting after dispatch?",
                                       hypothesis="The maintenance intake may lack a bound diagnosis receipt.")
    return store.propose(observed(store, line, order), "gpt-subagent", "skill", answer)


def reviews_of(store, proposal):
    with store.connect() as db:
        return {row["role"]: row["decision"] for row in db.execute(
            "SELECT role, decision FROM reviews WHERE proposal=?", (proposal,))}


def per_line(cfg, role, mapping):
    cfg["reviewers"][role] = {"heartbeats": mapping}


def test_v1_older_other_line_backlog_cannot_hide_a_newer_observed_proposal(tmp_path):
    """Observed 2026-12-18: 36 queued omniverse2 proposals kept the twin reviewers at 'pending 20'."""
    store, cfg, _ = setup(tmp_path)
    for index in range(25):
        proposed(store, "omniverse2", f"WO-1{index:02d}")
    newest = proposed(store, "twin", "WO-001")
    assert store.review("supervisor", cfg, time.time()) == 0
    assert reviews_of(store, newest) == {"supervisor": "AGREE"}


def test_v2_older_deferred_proposals_cannot_hide_the_current_order(tmp_path):
    store, cfg, _ = setup(tmp_path)
    deferred = [proposed(store, "twin", f"WO-2{index:02d}") for index in range(25)]
    current = proposed(store, "twin", "WO-001")
    assert store.review("supervisor", cfg, time.time()) == 25
    assert reviews_of(store, current) == {"supervisor": "AGREE"}
    assert all(reviews_of(store, proposal) == {} for proposal in deferred)


def test_v2_newer_deferred_proposals_cannot_hide_an_older_current_one(tmp_path):
    store, cfg, _ = setup(tmp_path)
    current = proposed(store, "twin", "WO-001")
    deferred = [proposed(store, "twin", f"WO-2{index:02d}") for index in range(25)]
    assert store.review("supervisor", cfg, time.time()) == 25
    assert reviews_of(store, current) == {"supervisor": "AGREE"}
    assert all(reviews_of(store, proposal) == {} for proposal in deferred)


def test_one_pass_writes_a_bounded_number_of_receipts_for_the_observed_lines(tmp_path, monkeypatch):
    store, cfg, _ = setup(tmp_path)
    monkeypatch.setattr(improvement, "REVIEWS_PER_PASS", 2)
    for index in range(5):
        proposed(store, "omniverse2", f"WO-1{index}")  # another line: never counted
    proposed(store, "twin", "WO-200")  # another order: deferred, never counted
    facts = improvement.review_proposal
    monkeypatch.setattr(improvement, "review_proposal", lambda role, proposal, evidence, heartbeat: (
        ("AGREE", "fixture") if evidence["facts"]["order"] != "WO-200" else facts(role, proposal, evidence, heartbeat)))
    observed_line = [proposed(store, "twin", f"WO-3{index}") for index in range(5)]
    remaining = []
    for _ in range(3):
        remaining.append(store.review("supervisor", cfg, time.time()))
    assert remaining == [4, 2, 1]  # 2 receipts, then 2, then 1; the deferred proposal stays
    assert all(reviews_of(store, proposal) == {"supervisor": "AGREE"} for proposal in observed_line)


def test_v3_a_line_heartbeat_never_reviews_another_line(tmp_path):
    store, cfg, _ = setup(tmp_path)
    fresh_path = cfg["reviewers"]["supervisor"]["heartbeat"]
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({"updated_at": "2026-01-01T00:00:00Z", "status": "MAINTENANCE_DISPATCHED",
                                 "order": "WO-001", "fabro_run_id": "RUN-001"}))
    per_line(cfg, "supervisor", {"twin": fresh_path, "omniverse2": str(stale)})
    other = proposed(store, "omniverse2", "WO-001")
    twin = proposed(store, "twin", "WO-001")
    assert store.review("supervisor", cfg, time.time()) == 0
    assert reviews_of(store, twin) == {"supervisor": "AGREE"} and reviews_of(store, other) == {}


def test_v4_an_unreadable_line_heartbeat_skips_only_that_line(tmp_path):
    store, cfg, _ = setup(tmp_path)
    per_line(cfg, "supervisor", {"twin": cfg["reviewers"]["supervisor"]["heartbeat"],
                                 "omniverse2": str(tmp_path / "missing.json")})
    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not json")
    blind = proposed(store, "omniverse2", "WO-001")
    twin = proposed(store, "twin", "WO-001")
    assert store.review("supervisor", cfg, time.time()) == 0
    assert reviews_of(store, twin) == {"supervisor": "AGREE"} and reviews_of(store, blind) == {}
    again = proposed(store, "twin", "WO-002")
    per_line(cfg, "supervisor", {"twin": cfg["reviewers"]["supervisor"]["heartbeats"]["twin"],
                                 "omniverse2": str(malformed)})
    assert store.review("supervisor", cfg, time.time()) == 1
    assert reviews_of(store, again) == {} and reviews_of(store, blind) == {}


def test_v5_no_usable_heartbeat_stops_the_pass(tmp_path):
    store, cfg, _ = setup(tmp_path)
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({"updated_at": "2026-01-01T00:00:00Z", "status": "MAINTENANCE_DISPATCHED"}))
    per_line(cfg, "supervisor", {"twin": str(stale), "omniverse2": str(tmp_path / "missing.json")})
    with pytest.raises(improvement.ObservationUnavailable, match="REVIEWER_HEARTBEAT_STALE"):
        store.review("supervisor", cfg, time.time())
    cfg["reviewers"]["supervisor"] = {"heartbeat": str(tmp_path / "missing.json"), "lines": ["twin"]}
    with pytest.raises(improvement.ObservationUnavailable, match="REVIEWER_HEARTBEAT_STALE"):
        store.review("supervisor", cfg, time.time())


CONFIGURATION = "^Invalid reviewer configuration$"
HEARTBEATS = "^Invalid reviewer heartbeats$"
FORM = "^Invalid reviewer heartbeat$"
LINE_OR_PATH = "^Invalid reviewer heartbeat line or path$"
ONE_LINE = "^A legacy reviewer heartbeat observes exactly one line$"
DISTINCT = "^Reviewer heartbeat paths must be distinct across roles and lines$"


@pytest.mark.parametrize(("change", "match"), [
    ({"sources": None}, CONFIGURATION), ({"sources": ["twin"]}, CONFIGURATION),
    ({"supervisor": "twin.json"}, CONFIGURATION),
    ({"supervisor": {"heartbeats": {}}}, HEARTBEATS), ({"supervisor": {"heartbeats": ["twin"]}}, HEARTBEATS),
    ({"supervisor": {"heartbeats": {"twin": "a.json"}, "heartbeat": "a.json"}}, FORM),
    ({"supervisor": {"heartbeats": {"twin": "a.json"}, "lines": ["twin"]}}, FORM),
    ({"supervisor": {"heartbeats": {"bad line": "a.json"}}, "sources": {"bad line": "x"}}, LINE_OR_PATH),
    ({"supervisor": {"heartbeats": {"unknown": "a.json"}}}, LINE_OR_PATH),
    ({"supervisor": {"heartbeats": {"twin": ""}}}, LINE_OR_PATH), ({"supervisor": {"heartbeats": {"twin": 7}}}, LINE_OR_PATH),
    ({"supervisor": {"heartbeats": {"twin": "a.json", "omniverse2": "a.json"}}}, DISTINCT),
    ({"supervisor": {"heartbeat": "a.json", "lines": "twin"}}, ONE_LINE),
    ({"supervisor": {"heartbeat": "a.json", "lines": []}}, ONE_LINE),
    ({"supervisor": {"heartbeat": "a.json", "lines": ["twin", "omniverse2"]}}, ONE_LINE),
    ({"supervisor": {"lines": ["twin"]}}, FORM),
    ({"supervisor": {"heartbeat": "/fixture/maintainer.json", "lines": ["twin"]}}, DISTINCT),
    ({"supervisor": {"heartbeat": "/fixture/maintainer.json", "lines": ["omniverse2"]}}, DISTINCT),
    ({"supervisor": {"heartbeat": "/fixture/other/../maintainer.json", "lines": ["omniverse2"]}}, DISTINCT),
])
def test_v6_reviewer_heartbeat_configuration_is_validated(tmp_path, change, match):
    """Each case reaches its own rule: the expected message is matched exactly."""
    config = json.loads((REPO_ROOT / "config/factory/continuous-improvement.json").read_text())
    config["reviewers"]["maintainer"] = {"heartbeat": "/fixture/maintainer.json", "lines": ["twin"]}
    if "sources" in change:
        config["sources"] = change["sources"] if type(change["sources"]) is not dict else {
            **config["sources"], **change["sources"]}
    if "supervisor" in change:
        config["reviewers"]["supervisor"] = change["supervisor"]
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match=match):
        improvement.read_config(path)


def test_v6_checked_in_configuration_keeps_one_line_per_reviewer():
    config = improvement.read_config(REPO_ROOT / "config/factory/continuous-improvement.json")
    for role in improvement.REVIEWERS:
        assert improvement.reviewer_heartbeats(config, role) == {"twin": config["reviewers"][role]["heartbeat"]}


@pytest.mark.parametrize(("evidence", "decision"), [(["a" * 64], "AGREE"), ([], "DECLINE")])
def test_v7_maintainer_decides_a_report_proposal(tmp_path, evidence, decision):
    """The deployed build 16930962 raised KeyError('samples') for this proposal."""
    store, cfg, _ = setup(tmp_path)
    report = improvement.ProgressReport(line="twin", order="WO-001", run="RUN-001",
                                        reported_at="2026-12-18T18:00:00Z", evidence=evidence,
                                        summary="Current inspection is within its normal operating time.")
    key = store.record_report(report)
    store.assess_report(key, "gpt-subagent", "skill", improvement.ReportAssessment(
        disposition="OPPORTUNITY", rationale="Run a paired replay against the current evidence and measure output."))
    answer = improvement.ModelProposal(question="Can the same evidence use fewer generated tokens?",
                                       hypothesis="Restricting exact-field replies may reduce completion tokens.")
    proposal = store.propose(key, "gpt-subagent", "skill", answer)
    assert store.review("maintainer", cfg, time.time()) == 0
    assert reviews_of(store, proposal) == {"maintainer": decision}
