"""Deterministic policy, exact evidence, and operator ingress tests for the SWE.1 pilot."""
import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace

import pytest
from forge_factory.inspection import gate, partial
from forge_factory.lrtx import progress_api, swe1_quality
from forge_factory.workflow.builder import build


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


@pytest.fixture
def campaign(tmp_path, monkeypatch, request):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("FORGE_FLOOR_LINES", raising=False)
    wo = "WO-F014-QM-PILOT"
    ws = tmp_path / "workorders" / wo / "workspace"
    manifest = {"work_order": wo, "purpose": "DEVELOPMENT", "target": {"safety_allocation": "OUT_OF_CONTEXT:"},
                "upstream": {"status": "OUT_OF_CONTEXT"}, partial.MARKER: 1}
    terminal = getattr(request, "param", False)
    if terminal:
        manifest.update(swe1_level="functional", phase_scope={"stop_after": "SWE.1"})
        manifest[partial.MARKER] = partial.TERMINAL_DEFAULT_MARKER
    write(ws / ".forge-run/manifest.json", manifest)
    stmt = "The timer shall  report its configured state."
    swrs = {f"SWR-{i:03}": stmt if i == 1 else f"The timer shall report status {i}."
            for i in range(1, 9)}
    artifact = ws / partial.ARTIFACT
    artifact.parent.mkdir(parents=True)
    artifact.write_text("\n".join(f"- **{swr}** {text}" for swr, text in swrs.items()))
    if not terminal:
        opts = {"revision": 0, "enabled": True, "automatic": False, "threshold": 85}
        partial.configure(ws, opts, "operator")
    finding = {"quality_id": "IQ-11", "severity": "EDITORIAL", "evidence": "two spaces after shall",
               "required_action": "Use one space.", "input_uncertainty": False}
    refs = [{"swr": swr, "task": "task", "key": swr, "obj": {"statement": text},
             "generated": False, "sha": partial.digest(text)} for swr, text in swrs.items()]
    verdicts = {("task|" + ref["key"], ref["sha"]):
                {"swr": ref["swr"], "findings": [finding] if ref["swr"] == "SWR-001" else [], "passed": True}
                for ref in refs}
    monkeypatch.setattr(swe1_quality, "requirements", lambda _ws: refs)
    monkeypatch.setattr(swe1_quality, "verdicts", lambda _ws: verdicts)
    bl = {"baseline_id": "BL-SWE.1-001", "baseline_hash": partial.digest(swrs), "files": {partial.ARTIFACT: "exists"}}
    det = "inspection/SWE.1/deterministic/SWE1-07-20261125T000000.000000Z.json"
    write(ws / det, {"verdict": "PASS"})
    last = {"inspection_id": "INS-SWE.1-001", **bl, "checklist_sha256": "pinned", "verdict": "PASS",
            "inspector_role": "swe1-inspector", "findings": [],
            "items": {"SWE1-07": {"verdict": "PASS", "source": "deterministic", "evidence_refs": [det, "traceability/requirements_to_tests.csv"]}}}
    st = partial.Store(ws)
    monkeypatch.setattr(partial.Store, "latest_baseline", lambda *_: bl)
    monkeypatch.setattr(partial.Store, "stale_reason", lambda *_: None)
    monkeypatch.setattr(partial.Store, "inspections", lambda *_: [last])
    monkeypatch.setattr(partial.Store, "checklist", lambda *_: {
        "sha256": "pinned", "checks": [{"id": "SWE1-07", "deterministic_check": "ears_conformance"}]})
    monkeypatch.setattr(partial.Store, "gate", lambda *_: {
        "decision": "PASS", "reason": last["inspection_id"], "failed_inspections": 0, "max_rework_cycles": 3})
    quality = swe1_quality.quality_checklist()
    sq = {"baseline_id": bl["baseline_id"], "guideline_sha256": quality["guideline"]["sha256"],
          "findings": {item["id"]: [] for item in quality["set"]}}
    write(ws / ".forge-run/lrtx/SWE.1/phase2/set-quality.json", sq)
    partial.pin_scope(st)
    evidence, candidates = partial.basis(st)
    assert evidence["passed"] == 18 and evidence["total"] == 19 and not evidence["holds"]
    key, = candidates
    proposal = {key: {"disposition": "defer", "requirement_id": "SWR-001", "artifact": partial.ARTIFACT,
                      "downstream_impact": "editorial_only", "source": stmt, "replacement": stmt.replace("  ", " "),
                      "rationale": "Only ordinary redundant spacing changes."}}
    write(partial.assessment_file(ws), {"basis_sha256": partial.digest(evidence), "findings": proposal})
    monkeypatch.setattr(partial, "latest_route_limit", lambda _ws: {
        "completed": 3, "limit": 3, "inspection_sha256": partial.digest(last)})
    return SimpleNamespace(ws=ws, st=st, wo=wo, manifest=manifest, refs=refs, verdicts=verdicts, finding=finding,
                           last=last, evidence=evidence, proposal=proposal)


def test_exact_evidence_owner_review_and_continuation(campaign, monkeypatch):
    c = campaign
    assert partial.assess(c.st)["status"] == "REVIEW_REQUIRED"
    for _ in range(3):
        gate._state(c.ws, "SWE.1", {"step": "author", "result": "FROZEN"})
        gate._state(c.ws, "SWE.1", {"step": "inspect", "agent_status": "PASS", "agent_ok": True,
                                    "gate": {"reason": "PARTIAL_INSPECTION_GAPS"}})
    assert gate.partial_route(c.st, {"reason": "exhausted"}, limit=3)["decision"] == "PARTIAL_INSPECTION_REVIEW"
    token = partial.assess(c.st)["evidence_sha256"]
    with pytest.raises(partial.Conflict):
        partial.approve(c.ws, token, "operator")
    monkeypatch.setattr(gate.time, "sleep", lambda _: partial.approve(c.ws, token, "operator"))
    assert gate._step_partial_advisory(c.st, "SWE.1", c.st.gate("SWE.1")) == 0
    out, = partial.records(c.ws)
    assert out["evidence_sha256"] == token
    assert out["review"]["operator"] == "operator"
    assert partial.snapshot(c.ws)["continued"]["evidence_sha256"] == token
    assert c.last["verdict"] == "PASS"
    assert c.finding["severity"] == "EDITORIAL"


def test_missing_scope_cannot_increase_percentage(campaign):
    campaign.refs.pop()
    r = partial.assess(campaign.st)
    assert r["status"] == "HOLD"
    assert r["evidence"]["total"] == 19
    assert r["evidence"]["passed"] == 17
    assert "FROZEN_INSPECTION_SCOPE_CHANGED" in r["evidence"]["holds"]


@pytest.mark.parametrize("failure", ["unsafe_finding", "required_check", "missing_requirement", "proposal"])
def test_noneditorial_missing_or_unverified_evidence_holds_above_threshold(campaign, failure):
    c = campaign
    if failure == "unsafe_finding":
        c.finding["input_uncertainty"] = True
    elif failure == "required_check":
        c.last["items"]["SWE1-07"]["verdict"] = "FAIL"
    elif failure == "missing_requirement":
        c.verdicts.popitem()
    else:
        next(iter(c.proposal.values()))["replacement"] = "The timer shall reset."
        write(partial.assessment_file(c.ws), {"basis_sha256": partial.digest(c.evidence), "findings": c.proposal})
    r = partial.assess(c.st)
    assert r["percentage"] > 85
    assert r["status"] == "HOLD"


def test_threshold_and_stale_review(campaign, monkeypatch):
    c = campaign
    monkeypatch.setattr(partial, "active_review", lambda _ws: {"expires_at": "2999-01-01T00:00:00Z"})
    token = partial.assess(c.st)["evidence_sha256"]
    body = {"revision": 1, "enabled": True, "automatic": False, "threshold": 84}
    for bad in [84, 101, 85.0, "85", True]:
        with pytest.raises(ValueError, match="whole number"):
            partial.configure(c.ws, {**body, "threshold": bad}, "operator")
    with pytest.raises(partial.Conflict, match="pilot"):
        partial.configure(c.ws, {**body, "threshold": 90, "automatic": True}, "operator")
    partial.configure(c.ws, {**body, "threshold": 95}, "operator")
    assert partial.assess(c.st)["status"] == "HOLD"
    with pytest.raises(partial.Conflict):
        partial.approve(c.ws, token, "operator")
    with pytest.raises(partial.Conflict):
        partial.configure(c.ws, {**body, "threshold": 85}, "operator")


def test_operator_post_checks_origin_and_saved_threshold(campaign):
    server = ThreadingHTTPServer(("127.0.0.1", 0), progress_api.Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
    path = f"/partial-inspection.json?line=local&order={campaign.wo}"
    body = {"action": "configure", "revision": 1, "enabled": True, "automatic": False, "threshold": 91}
    headers = {"Content-Type": "application/json", "X-Forge-Control": "partial-inspection"}
    try:
        for origin, code in (("http://unrelated.invalid", 403), (f"http://127.0.0.1:{server.server_port}", 200)):
            conn.request("POST", path, json.dumps(body), {**headers, "Origin": origin})
            result = conn.getresponse()
            doc = json.loads(result.read())
            assert result.status == code
        assert doc["settings"]["threshold"] == 91
    finally:
        conn.close()
        server.shutdown()
        server.server_close()
        thread.join()


def test_only_render_the_pilot_path_for_compatible_graphs(campaign):
    args = {"phases": ["SWE.1"], "inspect_phases": ["SWE.1"], "model": "qwen", "two_phase_inspection": True}
    plain, _ = build(campaign.wo, structured=args)
    pilot, _ = build(campaign.wo, structured={**args, "partial_inspection": True})
    assert "partial-pilot-boundary" not in plain
    assert 'swe1_advisory -> swe2_author [condition="outcome=succeeded"]' in pilot
    assert "partial_pilot_boundary -> release_manager" in pilot
    assert not partial.in_scope({**campaign.manifest, "phase_scope": {"stop_after": "SWE.1"}})
    assert not partial.in_scope({**campaign.manifest, "purpose": "FORMAL_REVIEW"})
    assert not partial.in_scope({**campaign.manifest, "safety_target": "B"})


def test_latest_author_rejection_blocks_the_old_inspection(campaign):
    c = campaign
    gate._state(c.ws, "SWE.1", {"step": "inspect", "agent_status": "PASS", "agent_ok": True,
                                "gate": {"reason": "PARTIAL_INSPECTION_GAPS"}})
    gate._state(c.ws, "SWE.1", {"step": "author", "result": "REJECTED", "issues": ["UNBOUND_INPUT"]})
    assert gate.partial_route(c.st, {"decision": "BLOCKED", "reason": "exhausted"}, limit=3)["decision"] == "BLOCKED"
    assert not partial.has_continuation(c.ws)


def test_impact_uses_independent_role_skill_and_records_only_proposal(campaign, monkeypatch):
    from forge_factory.lrtx import review, visit

    c = campaign
    monkeypatch.setattr(review, "inspector_sampling", lambda *_: None)

    def answer(_ws, phase, task, build_packet, _check, _budget, **_opts):
        packet = build_packet(None, None)
        assert phase == "SWE.1" and task.startswith("impact:")
        assert packet["role"] == "swe1-inspector"
        assert packet["skill"]["path"].endswith("SKILL.md")
        assert packet["skill"]["sha256"]
        assert packet["artifacts"] == []
        return {"status": "VALID", "doc": c.proposal}

    monkeypatch.setattr(visit, "run_task", answer)
    partial.propose(c.st, "local-model", {})
    assert partial.assess(c.st)["status"] == "REVIEW_REQUIRED"
    assert not partial.has_continuation(c.ws)


def test_open_defect_against_swe1_blocks_the_score(campaign, monkeypatch):
    from forge_factory.inspection import defects

    monkeypatch.setattr(defects, "all_defects", lambda _ws: [
        {"detected_phase": "SWE.2", "target_phase": "SWE.1", "status": "OPEN"}])
    report = partial.assess(campaign.st)
    assert report["percentage"] > 85
    assert report["status"] == "HOLD"
    assert "OPEN_DEFECT_AFFECTS_SWE1" in report["evidence"]["holds"]


def test_floor_consumes_published_evidence_without_workflow_dependencies(campaign, monkeypatch):
    c = campaign
    assert partial.snapshot(c.ws)["status"] == "WAITING_FOR_EVIDENCE"
    assert partial.assess(c.st)["status"] == "REVIEW_REQUIRED"

    def unreachable(_):
        raise AssertionError("the monitoring process must use the published receipt")

    monkeypatch.setattr(partial, "basis", unreachable)
    assert partial.snapshot(c.ws)["status"] == "REVIEW_REQUIRED"
    assert partial.snapshot(c.ws)["evidence"]["total"] == 19


def test_aspice_only_requires_explicit_out_of_context_evidence(campaign):
    manifest = {**campaign.manifest, "purpose": "ASPICE_ONLY", "aspice_development": {"mode": "engineering-only"},
                "target": {"safety_allocation": "NOT_ASSESSED: engineering only"}}
    assert partial.in_scope(manifest)
    assert not partial.in_scope({**manifest, "upstream": {"status": "NOT_PROVIDED"}})
    assert not partial.in_scope({**manifest, "historical_safety_scope": {"scope": {"target_asil": "B"}}})


def test_no_threshold_before_limit_or_without_matching_inspection(campaign, monkeypatch):
    c = campaign
    monkeypatch.setattr(partial, "latest_route_limit", lambda _ws: {})
    assert partial.assess(c.st)["status"] == "WAITING_FOR_LOOP_LIMIT"
    gate._state(c.ws, "SWE.1", {"step": "author", "result": "FROZEN"})
    gate._state(c.ws, "SWE.1", {"step": "inspect", "agent_status": "PASS", "agent_ok": True,
                                "gate": {"reason": "PARTIAL_INSPECTION_GAPS"}})
    old = {"reason": "rework budget exhausted", "decision": "BLOCKED"}
    assert gate.partial_route(c.st, old, limit=3) == old
    assert partial.snapshot(c.ws)["status"] == "WAITING_FOR_LOOP_LIMIT"
    monkeypatch.setattr(partial, "latest_route_limit", lambda _ws: {"inspection_sha256": "stale"})
    assert partial.assess(c.st)["status"] == "WAITING_FOR_LOOP_LIMIT"


def test_equal_threshold_requires_repair(campaign, monkeypatch):
    c = campaign
    opts = {"revision": 1, "threshold": 90, "enabled": True, "automatic": False}
    partial.configure(c.ws, opts, "operator")
    original = partial._receipt

    def score(*args, **kwargs):
        receipt = original(*args, **kwargs)
        return {**receipt, "evidence": {**receipt["evidence"], "passed": 90, "total": 100}}

    monkeypatch.setattr(partial, "_receipt", score)
    report = partial.assess(c.st)
    assert report["status"] == "HOLD"
    assert report["reason"] == "SCORE_MUST_EXCEED_THRESHOLD"


def test_terminal_functional_order_has_no_swe2_route(campaign):
    manifest = {**campaign.manifest, "swe1_level": "functional", "phase_scope": {"stop_after": "SWE.1"}}
    assert partial.in_scope(manifest)
    assert partial.terminal_scope(manifest)
    assert not partial.in_scope({**manifest, "phase_scope": {"stop_after": "SWE.2"}})
    graph, _ = build(campaign.wo, assessment_manifest=manifest, stop_after="SWE.1",
                     structured={"phases": ["SWE.1"], "inspect_phases": ["SWE.1"], "model": "qwen",
                                 "two_phase_inspection": True, "partial_inspection": True, "partial_inspection_terminal": True})
    assert 'swe1_advisory -> release_manager [condition="outcome=succeeded"]' in graph
    assert "swe2_author [" not in graph


def test_default_applies_only_to_supported_functional_terminal_orders(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    wo = "WO-NEW"
    ws = tmp_path / "workorders" / wo / "workspace"
    path = ws / ".forge-run/manifest.json"
    manifest = {"work_order": wo, "purpose": "DEVELOPMENT", "target": {"safety_allocation": "OUT_OF_CONTEXT:"},
                "upstream": {"status": "OUT_OF_CONTEXT"}, partial.MARKER: 1}
    write(path, manifest)
    assert partial.settings(ws) == {"revision": 0, "enabled": False, "threshold": 90, "automatic": False}
    terminal = {**manifest, "swe1_level": "functional", "phase_scope": {"stop_after": "SWE.1"}}
    write(path, terminal)
    assert partial.settings(ws)["enabled"] is False
    terminal[partial.MARKER] = partial.TERMINAL_DEFAULT_MARKER
    write(path, {**terminal, "safety_target": "ASIL B"})
    assert partial.snapshot(ws)["status"] == "UNAVAILABLE"
    write(path, terminal)
    defaults = {"revision": 0, "enabled": True, "threshold": 90, "automatic": False}
    assert partial.settings(ws) == defaults
    with pytest.raises(partial.Conflict, match="Approve a pilot case"):
        partial.configure(ws, {**defaults, "automatic": True}, "operator")
    saved = partial.configure(ws, {**defaults, "enabled": False}, "operator")
    assert partial.settings(ws) == saved == {**defaults, "enabled": False, "revision": 1}


@pytest.mark.parametrize("campaign", [True], indirect=True)
def test_terminal_disposition_does_not_mark_a_native_pass(campaign, monkeypatch):
    from forge_factory.afo.line_conductor import classify_order

    c = campaign
    report = partial.assess(c.st)
    assert report["status"] == "REVIEW_REQUIRED"
    assert report["settings"] == {"revision": 0, "enabled": True, "threshold": 90, "automatic": False}
    token = report["evidence_sha256"]
    monkeypatch.setattr(gate.time, "sleep", lambda _: partial.approve(c.ws, token, "operator"))
    assert gate._step_partial_advisory(c.st, "SWE.1", c.st.gate("SWE.1")) == 0
    terminal = partial.terminal_outcome(c.ws)
    assert terminal["decision"] == "PASS_WITH_OPEN_FINDINGS"
    rec = {"phase": "SWE.1", "passed": set(), "ws": c.ws,
           "package": {"package_status": "BLOCKED", "inspection_outcome": terminal}}
    assert classify_order(rec, None, {}) is None
    assert rec["passed"] == set()
    assert partial.snapshot(c.ws)["status"] == "PASS_WITH_OPEN_FINDINGS"


@pytest.mark.parametrize("campaign", [True], indirect=True)
def test_recovery_scope_reconciles_renumbering_and_keeps_unproved_obligations_open(campaign, monkeypatch):
    from forge_factory.inspection import recovery_context, recovery_lineage

    c = campaign
    manifest = {**c.manifest, "purpose": "ASPICE_ONLY", "vendor_code_recovery": True,
                "target": {"safety_allocation": "NOT_ASSESSED: engineering only"}, "aspice_development": {"scope": "test"},
                recovery_context.POLICY: recovery_context.VERSION}
    write(c.ws / ".forge-run/manifest.json", manifest)
    original, *_ = partial._indexes(c.st, c.wo)
    keys = list(original["requirements"].values())
    ledger = {"first": "previous", "baseline": c.last["baseline_hash"],
              "sources": {"previous": {k: [k] for k in keys}}}
    monkeypatch.setattr(recovery_lineage, "read", lambda *_: ledger)
    # Display numbers rotate in the original scope. The current independently judged requirement identities do not.
    ids = list(original["requirements"])
    original["requirements"] = dict(zip(ids, keys[1:] + keys[:1]))
    with partial.database(create=True) as db:
        db.execute("UPDATE scopes SET checks=? WHERE wo=?", (json.dumps(original), c.wo))
    result, _ = partial._basis(c.st)
    assert result["counts"]["requirements"] == {"total": 8, "passed": 7}
    assert result["passed"] == 18 and result["total"] == 19 and not result["holds"]
    ledger["sources"]["previous"][keys[-1]] = []
    result, _ = partial._basis(c.st)
    assert result["counts"]["requirements"] == {"total": 8, "passed": 6}
    assert result["reconciliation"]["unproven"] == [keys[-1]]
    assert "FROZEN_INSPECTION_SCOPE_CHANGED" in result["holds"]


@pytest.fixture
def acceptance(campaign):
    from forge_factory.afo.owner_supervised_development import PROFILE
    from forge_factory.common import sha256_file
    from forge_factory.inspection import process_acceptance as pa
    from forge_factory.inspection import recovery_context

    c = campaign
    c.manifest.update(purpose="ASPICE_ONLY", aspice_development=True, vendor_code_recovery=True,
                      swe1_level="functional", phase_scope={"stop_after": "SWE.1"}, local_profile={"id": PROFILE})
    c.manifest["target"]["safety_allocation"] = "NOT_ASSESSED: engineering scope"
    c.manifest[recovery_context.POLICY] = recovery_context.VERSION
    body = {k: v for k, v in pa.binding(c.manifest).items() if k != "sha256"}
    body["mandatory_checks"] = ["SWE1-07"]
    c.manifest[pa.MARKER] = {**body, "sha256": partial.digest(body)}
    write(c.ws / ".forge-run/manifest.json", c.manifest)
    c.last.update(author_role="swe1-author", recorded_at="2000-01-02T00:00:00Z")
    bl = c.st.latest_baseline("SWE.1")
    bl["author_role"] = "swe1-author"
    ids = [ref["swr"] for ref in c.refs]
    attrs = c.ws / "workproducts/SWE.1/requirement_attributes.json"
    write(attrs, {"requirements": [{"id": swr, "verification_method": "inspection"} for swr in ids]})
    reqif = c.ws / "workproducts/SWE.1/software_requirements.reqif"
    reqif.write_text('<REQ-IF><SPEC-OBJECT-TYPE IDENTIFIER="swr" LONG-NAME="Software Requirement"/>'
                     + "".join(f'<SPEC-OBJECT LONG-NAME="{swr}"><TYPE><SPEC-OBJECT-TYPE-REF>swr'
                               '</SPEC-OBJECT-TYPE-REF></TYPE></SPEC-OBJECT>' for swr in ids) + "</REQ-IF>")
    trace = c.ws / "traceability/requirements_to_tests.csv"
    trace.parent.mkdir()
    trace.write_text("requirement_id,test_id,test_file\n" + "".join(f"{swr},,inspection\n" for swr in ids))
    for name in body["required_artifacts"]:
        artifact = c.ws / name
        if not artifact.is_file():
            write(artifact, {"signed_fixture": True})
        bl["files"][name] = sha256_file(artifact)
    sq_path = c.ws / pa.SET_REPORT
    sq = partial.read(sq_path)
    write(sq_path, {**sq, "unjudged": []})
    with partial.database(create=True) as db:
        db.execute("DELETE FROM policies WHERE wo = ?", (c.wo,))
        db.execute("DELETE FROM actions WHERE wo = ?", (c.wo,))
    c.st.budget_start = lambda: ""
    return c


def binding_lineage(acceptance, monkeypatch):
    from forge_factory.inspection import recovery_lineage
    inventory = {swe1_quality._tk(ref): [swe1_quality._tk(ref)] for ref in acceptance.refs}
    monkeypatch.setattr(recovery_lineage, "read", lambda *_: {"baseline": acceptance.last["baseline_hash"],
                        "first": "first", "sources": {"first": inventory}})


@pytest.mark.parametrize("campaign", [True], indirect=True)
@pytest.mark.parametrize("manual", [False, True])
def test_versioned_acceptance_applies_manual_setting_before_handoff(acceptance, monkeypatch, manual):
    from forge_factory.inspection import process_acceptance as pa

    c = acceptance
    binding_lineage(c, monkeypatch)
    assert pa.snapshot(c.ws)["settings"]["manual_rework"] is False
    assert pa.snapshot(c.ws)["status"] == "WAITING_FOR_LOOP_LIMIT"
    if manual:
        pa.configure(c.ws, {"revision": 0, "enabled": True, "manual_rework": True}, "floor")
        with pytest.raises(partial.Conflict, match="Settings changed"):
            pa.configure(c.ws, {"revision": 0, "enabled": True, "manual_rework": False}, "floor")
    for _ in range(3):
        gate._state(c.ws, "SWE.1", {"step": "author", "result": "FROZEN"})
        gate._state(c.ws, "SWE.1", {"step": "inspect", "agent_status": "REWORK", "agent_ok": True,
                                    "gate": {"reason": c.last["inspection_id"]}})
    result = gate.partial_route(c.st, {**c.st.gate("SWE.1"), "decision": "BLOCKED", "reason": "stopped"},
                                limit=3, stuck=(gate.swe1_progress.NO_PROGRESS,))
    assert result["decision"] == "PARTIAL_INSPECTION_REVIEW"
    gate._state(c.ws, "SWE.1", {"step": "route", "gate": result})
    assert gate.step_advisory(c.st, "SWE.1") == int(manual)
    assert pa.snapshot(c.ws)["status"] == (pa.MANUAL if manual else "PASS_WITH_OPEN_FINDINGS")
    assert pa.is_manual_hold(c.ws) is manual
    assert bool(partial.terminal_outcome(c.ws)) is not manual
    from forge_factory.afo.line_launcher import phase_verdict
    from forge_factory.afo.line_orders import Att, Planner

    outcome = phase_verdict(c.ws, "SWE.1")["verdict"]
    assert outcome == (pa.MANUAL if manual else pa.WITH_FINDINGS)
    att = Att(c.wo, "SWE.1", 1, status="ENDED", verdict=outcome)
    records = SimpleNamespace(phase_attempts=lambda _lineage, phase: [att] if phase == "SWE.1" else [])
    planner = Planner([], records, SimpleNamespace(), None, 0)
    for phases in (["SWE.1"], ["SWE.1", "SWE.2"]):
        lineage = SimpleNamespace(status="ACTIVE", phases=phases, start=None, sha256="test")
        plan = planner.walk(lineage)
        planner.decide(plan, None)
        assert plan.state == ("DONE" if not manual and len(phases) == 1 else "ON_HOLD")
        assert not plan.order and not plan.chain
    if manual:
        from forge_factory.afo.line_conductor import classify_order
        assert classify_order({"ws": c.ws, "phase": "SWE.1", "passed": [], "package": {}}, None, {}) is None
    with pytest.raises(partial.Conflict, match="sealed"):
        pa.configure(c.ws, {"revision": int(manual), "enabled": True, "manual_rework": not manual}, "floor")


@pytest.mark.parametrize("campaign", [True], indirect=True)
@pytest.mark.parametrize("problem", ["equal", "missing", "mandatory", "artifact", "input_uncertainty"])
def test_versioned_acceptance_keeps_exhausted_run_held(acceptance, monkeypatch, problem):
    from forge_factory.inspection import process_acceptance as pa

    c = acceptance
    binding_lineage(c, monkeypatch)
    opts = {"threshold": 90, "enabled": True, "manual_rework": False, "revision": 0}
    if problem == "missing":
        c.verdicts.popitem()
    elif problem == "mandatory":
        c.last["items"]["SWE1-07"].update(verdict="FAIL", findings=["failed mandatory evidence check"])
    elif problem == "artifact":
        (c.ws / "safety/software_safety_requirements.md").unlink()
    elif problem == "input_uncertainty":
        c.finding["input_uncertainty"] = True
    stop = {"completed": 3, "limit": 3, "reason_code": "NO_VERIFIED_PROGRESS",
            "inspection_sha256": partial.digest(c.last)}
    report = pa.assess(c.st, stop=stop, opts=opts)
    if problem == "equal":
        at_threshold = {**report["evidence"], "passed": 9, "total": 10}
        assert pa.disposition(at_threshold, opts, stop) == ("HOLD", "SCORE_MUST_EXCEED_THRESHOLD")
    else:
        assert report["status"] == "HOLD"
        assert report["evidence"]["holds"]


@pytest.mark.parametrize("campaign", [True], indirect=True)
def test_floor_controls_manual_rework_on_the_versioned_order(acceptance, monkeypatch):
    binding_lineage(acceptance, monkeypatch)
    with ThreadingHTTPServer(("127.0.0.1", 0), progress_api.Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        path = f"/partial-inspection.json?line=local&order={acceptance.wo}"
        headers = {"Content-Type": "application/json", "X-Forge-Control": "partial-inspection",
                   "Origin": f"http://127.0.0.1:{server.server_port}"}
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            assert response.status == 200
            assert json.loads(response.read())["settings"]["manual_rework"] is False
            for revision, manual in enumerate((True, False)):
                body = {"action": "configure", "revision": revision, "manual_rework": manual, "enabled": True}
                conn.request("POST", path, json.dumps(body), headers)
                response = conn.getresponse()
                assert response.status == 200
                saved = json.loads(response.read())
                assert saved["settings"]["manual_rework"] is manual
                assert saved["settings"]["revision"] == revision + 1
        finally:
            conn.close()
            server.shutdown()
            thread.join()
