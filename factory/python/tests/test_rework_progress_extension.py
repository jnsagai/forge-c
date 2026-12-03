"""Owner decision 2026-10-18 (config/factory/rework-policy.yaml): after the authored 3 failed cycles a phase gets up
to 2 more, one at a time, only while it measurably progresses; growing, identical or regressing cycles BLOCK as
before, and the CAPA-014 stuck rule still stops a phase early."""
import json

from forge_factory.inspection import gate as G
from forge_factory.inspection.engine import Store


def _ws(tmp_path):
    ws = tmp_path / "ws"
    (ws / ".forge-run/gates").mkdir(parents=True)
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"layer": "HAL", "created_at": "2026-10-18T00:00:00Z"}))
    return ws


def _rej(ws, n, *issues):
    with (ws / ".forge-run/gates/gate-log.jsonl").open("a") as fh:
        fh.write(json.dumps({"phase": "SWE.4", "ts": f"2026-10-18T10:0{n}:00Z", "step": "author", "result": "REJECTED",
                             "issues": list(issues)}) + "\n")


def _ins(ws, n, *findings):
    d = ws / "inspection/SWE.4"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"INS-SWE.4-{n:03d}.json").write_text(json.dumps({
        "inspection_id": f"INS-SWE.4-{n:03d}", "verdict": "FAIL", "recorded_at": f"2026-10-18T11:0{n}:00Z",
        "baseline_hash": "x", "findings": [{"id": c, "severity": "major", "detail": d} for c, d in findings]}))


def _route(ws):
    rc = G.step_route(Store(ws), "SWE.4")
    last = [json.loads(x) for x in (ws / ".forge-run/gates/gate-log.jsonl").read_text().splitlines()][-1]
    return rc, last["gate"]


def test_progress_rule_cases(tmp_path):
    ws = _ws(tmp_path)
    s = Store(ws)
    _rej(ws, 1, "REQUIRED_TOOL_NOT_PASS:run_unit", "UT:TEST_NOT_OBSERVED:UT-003")
    _ins(ws, 1, ("SWE4-02", "UT-007 expects the DEF-004 behaviour"))
    assert G.progressing(s, "SWE.4", "")["progress"] is True                 # gates passed, reached inspection
    _ins(ws, 2, ("SWE4-02", "UT-009 asserts abstract bits"))
    p = G.progressing(s, "SWE.4", "")
    assert p["progress"] is True and "SWE4-02@DEF-004,UT-007" in p["resolved"]  # same check id, another item
    _ins(ws, 3, ("SWE4-02", "UT-009 is vacuous"), ("SWE4-06", "UT-006 bound"))
    assert G.progressing(s, "SWE.4", "")["progress"] is False                # findings grew 1 -> 2
    _ins(ws, 4, ("SWE4-02", "UT-009 is vacuous"), ("SWE4-06", "UT-006 bound"))
    assert G.progressing(s, "SWE.4", "")["progress"] is False                # identical
    _rej(ws, 9, "REQUIRED_TOOL_NOT_PASS:run_unit")
    assert G.progressing(s, "SWE.4", "")["progress"] is False                # inspection -> gate rejection


def test_route_extends_only_while_progressing_and_never_past_the_cap(tmp_path):
    ws = _ws(tmp_path)
    _rej(ws, 1, "CODE:DOXYGEN_WARNING:a.c:1", "CODE:DOXYGEN_WARNING:a.c:9", "UNIT:SWR_NOT_REFINED:SWR-013")
    _rej(ws, 2, "CODE:DOXYGEN_WARNING:a.c:1", "UNIT:SWR_NOT_REFINED:SWR-013")
    _rej(ws, 3, "CODE:DOXYGEN_WARNING:a.c:1", "UNIT:SWR_NOT_REFINED:SWR-014")
    rc, g = _route(ws)                                     # 3 failed cycles = authored maximum, but progressing
    assert rc == 0 and g["progress_extension"]["progress"] and g["progress_extension"]["cycle"] == 1
    _rej(ws, 4, "UNIT:SWR_NOT_REFINED:SWR-015")
    rc, g = _route(ws)
    assert rc == 0 and g["progress_extension"]["cycle"] == 2
    _rej(ws, 5, "UNIT:SWR_NOT_REFINED:SWR-016")
    rc, g = _route(ws)                                     # 5 = 3 + 2: cap reached even though still progressing
    assert rc == 1 and g["decision"] == "BLOCKED" and "progress_extension" not in g


def test_fewer_warnings_is_progress_a_moved_warning_is_not(tmp_path):
    ws = _ws(tmp_path)
    s = Store(ws)
    _rej(ws, 1, "CODE:DOXYGEN_WARNING:a.c:10:no brief", "CODE:DOXYGEN_WARNING:a.c:20:no brief")
    _rej(ws, 2, "CODE:DOXYGEN_WARNING:a.c:14:no brief")
    assert G.progressing(s, "SWE.4", "")["progress"] is True                 # 2 -> 1
    _rej(ws, 3, "CODE:DOXYGEN_WARNING:a.c:31:no brief")
    assert G.progressing(s, "SWE.4", "")["progress"] is False                # the same warning moved


def test_route_blocks_at_the_authored_maximum_without_progress(tmp_path):
    ws = _ws(tmp_path)
    _rej(ws, 1, "ARCH:NO_INTERFACES")
    _rej(ws, 2, "ARCH:NO_INTERFACES", "ARCH:NO_DYNAMIC_VIEW")
    _rej(ws, 3, "ARCH:NO_INTERFACES", "ARCH:NO_DYNAMIC_VIEW", "ARCH:NO_SWC")
    rc, g = _route(ws)
    assert rc == 1 and g["decision"] == "BLOCKED" and g["progress_extension"]["progress"] is False


def test_stuck_rule_still_stops_early_and_missing_policy_fails_closed(tmp_path, monkeypatch):
    ws = _ws(tmp_path)
    for n in (1, 2, 3):
        _rej(ws, n, "ARCH:NO_INTERFACES")
    rc, g = _route(ws)
    assert rc == 1 and g["reason"].startswith("STUCK") and "progress_extension" not in g
    monkeypatch.setattr(G, "EXTENSION_POLICY", "config/factory/does-not-exist.yaml")
    assert G.extra_cycles() == 0


def _ins_n(ws, n, *ids):
    _ins(ws, n, *[(i, f"{i} UT-00{k} finding") for k, i in enumerate(ids, 1)])


def test_inspection_cycles_get_the_same_bounded_extension(tmp_path):
    """CAPA-068 (RPR-072): with failed INSPECTIONS at the checklist maximum, Store.gate says BLOCKED; a progressing
    phase gets REWORK for the extension cycle, never past budget + extra, and BLOCKED without progress."""
    ws = _ws(tmp_path)
    _ins(ws, 1, ("SWE4-02", "UT-007 expects the wrong value"), ("SWE4-06", "UT-006 bound"))
    _ins(ws, 2, ("SWE4-02", "UT-007 expects the wrong value"), ("SWE4-06", "UT-006 bound"))
    _ins(ws, 3, ("SWE4-06", "UT-006 bound"))  # UT-007 resolved
    rc, g = _route(ws)
    assert rc == 0 and g["decision"] == "REWORK" and g["progress_extension"]["cycle"] == 1
    assert "progress extension 1/" in g["reason"]
    _ins(ws, 4, ("SWE4-06", "UT-006 bound"))  # identical: no progress
    rc, g = _route(ws)
    assert rc == 1 and g["decision"] == "BLOCKED" and g["progress_extension"]["progress"] is False


def test_inspection_extension_never_passes_the_cap(tmp_path):
    ws = _ws(tmp_path)
    findings = [("SWE4-02", f"UT-00{i} x") for i in range(1, 7)]
    for n in range(1, 6):  # 5 failed inspections, each resolving one item: always progressing
        _ins(ws, n, *findings[n - 1:])
    rc, g = _route(ws)
    assert rc == 1 and g["decision"] == "BLOCKED" and "progress_extension" not in g


def _swe1_route(ws, monkeypatch, snapshots, *, rejected=False, block=None):
    from forge_factory.afo.owner_supervised_development import PROFILE
    from forge_factory.inspection import defects

    manifest = ws / ".forge-run/manifest.json"
    manifest.write_text(json.dumps({"local_profile": {"id": PROFILE}, "created_at": "2026-11-27T00:00:00Z"}))
    log = ws / ".forge-run/gates/gate-log.jsonl"
    for i, snapshot in enumerate(snapshots, 1):
        G._state(ws, "SWE.1", {"step": "author", "result": "FROZEN"})
        G._state(ws, "SWE.1", {"step": "inspect", "swe1_loop_evidence": {
            "inspection": f"INS-SWE.1-{i:03d}", "baseline": f"baseline-{i}",
            "checklist": "checklist", "guideline": "guideline", **snapshot,
        }})
    if rejected:
        G._state(ws, "SWE.1", {"step": "author", "result": "REJECTED", "issues": ["MISSING_OUTPUT"]})

    def gate(self, phase):
        return {"decision": "BLOCKED" if block or len(snapshots) >= 3 else "REWORK",
                "reason": block or f"INS-SWE.1-{len(snapshots):03d}", "phase": phase,
                "failed_inspections": len(snapshots), "max_rework_cycles": 3}

    monkeypatch.setattr(Store, "gate", gate)
    monkeypatch.setattr(G.partial, "enabled", lambda *_: False)
    monkeypatch.setattr(G, "advisory_enabled", lambda *_: False)
    monkeypatch.setattr(defects, "auto_code_defect", lambda *_: None)
    rc = G.step_route(Store(ws), "SWE.1")
    return rc, json.loads(log.read_text().splitlines()[-1])["gate"]


def _evidence(findings, approved=("task|keep",)):
    return {"approved": list(approved), "material": list(findings)}


def test_omniverse_swe1_rework_extends_on_measured_progress_only(tmp_path, monkeypatch):
    findings = [f"set:SQ-05:task|requirement_{i:02d}" for i in range(24)]
    snapshots = [_evidence(findings[i:]) for i in range(len(findings))]
    for n in (2, 3, 5, 19, 24):
        root = tmp_path / f"cycle-{n}"
        rc, gate = _swe1_route(_ws(root), monkeypatch, snapshots[:n])
        assert rc == 0 and gate["decision"] == "REWORK"
        assert gate["max_rework_cycles"] is None
        assert gate["progress_extension"]["cycle"] == n - 1
        assert gate["progress_extension"]["resolved"] == [findings[n - 2]]


def test_omniverse_swe1_allows_one_rework_and_stops_on_the_first_nonprogressing_result(tmp_path, monkeypatch):
    snapshots = [_evidence(["set:SQ-05:SET"])] * 2
    rc, gate = _swe1_route(_ws(tmp_path / "initial"), monkeypatch, snapshots[:1])
    assert rc == 0 and gate["decision"] == "REWORK" and "progress_extension" not in gate
    rc, gate = _swe1_route(_ws(tmp_path / "stalled"), monkeypatch, snapshots)
    assert rc == 1 and gate["reason"].startswith("STUCK: SWE1_NO_VERIFIED_PROGRESS")


def test_omniverse_swe1_progress_cannot_override_a_nonbudget_gate(tmp_path, monkeypatch):
    snapshots = [_evidence(["set:SQ-05:SET", "set:SQ-07:SET"]), _evidence(["set:SQ-07:SET"])]
    reason = "INSPECTOR_REFUSED_REPEATEDLY: a record is required"
    rc, gate = _swe1_route(_ws(tmp_path), monkeypatch, snapshots, block=reason)
    assert rc == 1 and gate["reason"] == reason


def test_omniverse_swe1_repeated_findings_go_to_targeted_diagnosis(tmp_path, monkeypatch):
    snapshots = [_evidence(["set:SQ-05:SET"])] * 3
    rc, gate = _swe1_route(_ws(tmp_path), monkeypatch, snapshots)
    assert rc == 1 and gate["decision"] == "BLOCKED"
    assert gate["reason"] == "STUCK: SWE1_RECURRING_FINDINGS: set:SQ-05:SET; targeted diagnosis required"
    assert "progress_extension" not in gate


def test_omniverse_swe1_cannot_extend_when_a_previously_approved_requirement_regresses(tmp_path, monkeypatch):
    snapshots = [_evidence(["set:SQ-04:SET", "set:SQ-05:SET", "set:SQ-07:SET"]),
                 _evidence(["set:SQ-05:SET", "set:SQ-07:SET"]),
                 _evidence(["set:SQ-07:SET"], approved=[])]
    rc, gate = _swe1_route(_ws(tmp_path), monkeypatch, snapshots)
    assert rc == 1 and gate["decision"] == "BLOCKED"
    assert gate["progress_extension"]["regressed"] == ["task|keep"]


def test_omniverse_swe1_author_rejection_cannot_reuse_progress_from_an_older_inspection(tmp_path, monkeypatch):
    snapshots = [_evidence(["set:SQ-05:SET", "set:SQ-07:SET"]), _evidence(["set:SQ-07:SET"])]
    rc, gate = _swe1_route(_ws(tmp_path), monkeypatch, snapshots, rejected=True)
    assert rc == 1 and gate["decision"] == "BLOCKED"
    assert gate["progress_extension"]["why"] == "comparable independent inspection evidence required"


def test_swe1_rework_checks_previous_set_findings_first_with_full_coverage(tmp_path):
    from forge_factory.lrtx.review import set_criteria

    d = tmp_path / ".forge-run/lrtx/SWE.1/phase2"
    d.mkdir(parents=True)
    (d / "set-quality.json").write_text(json.dumps({
        "baseline_id": "old", "guideline_sha256": "guideline",
        "findings": {"SQ-03": [{"severity": "CORRECTABLE", "input_uncertainty": False}]},
    }))
    checklist = {"guideline": {"sha256": "guideline"}, "set": [{"id": f"SQ-0{i}"} for i in range(1, 4)]}
    assert [row["id"] for row in set_criteria(tmp_path, {"baseline_id": "new"}, checklist)] == [
        "SQ-03", "SQ-01", "SQ-02",
    ]
    assert set_criteria(tmp_path, {"baseline_id": "old"}, checklist) == checklist["set"]


def test_swe1_progress_cannot_reuse_an_older_improvement_on_a_duplicate_or_after_an_evidence_gap():
    from forge_factory.inspection import swe1_progress

    a = {"inspection": "i1", "baseline": "one", "checklist": "plan", "guideline": "guide",
         **_evidence(["set:SQ-01:SET", "set:SQ-02:SET"])}
    b = {**a, "inspection": "i2", "baseline": "two", **_evidence(["set:SQ-02:SET"])}
    old = {"step": "inspect", "swe1_loop_evidence": a}
    new = {"step": "inspect", "swe1_loop_evidence": b}
    assert swe1_progress.route_progress([old, new])[0]["progress"]
    assert not swe1_progress.route_progress([old, new, new])[0]["progress"]
    assert not swe1_progress.route_progress([old, {"step": "inspect"}, new])[0]["progress"]


def test_swe1_progress_needs_deterministic_evidence_for_partial_operation_coverage():
    from forge_factory.inspection import swe1_progress

    def rejected(*operations):
        prefix = "SWE1_FUNCTIONAL:[requirements:g_ll_dma_requests] RECOVERY_OPERATIONS_UNACCOUNTED: "
        issue = prefix + ", ".join(operations) + " — add traceable requirements"
        return {"step": "author", "result": "REJECTED",
                "swe1_author_evidence": swe1_progress.author_evidence([issue])}

    earlier = rejected("LL_TIM_DisableDMAReq_CC3", "LL_TIM_DisableDMAReq_CC4")
    latest = rejected("LL_TIM_DisableDMAReq_CC4")
    progress, _ = swe1_progress.route_progress([earlier, latest])
    assert progress["progress"] is True and progress["resolved"] == [
        "coverage:requirements:g_ll_dma_requests:LL_TIM_DisableDMAReq_CC3"]
    assert not swe1_progress.route_progress([latest, latest])[0]["progress"]
    assert not swe1_progress.route_progress([earlier, rejected("LL_TIM_DisableDMAReq_UPDATE")])[0]["progress"]
    assert not swe1_progress.route_progress([earlier, {"step": "author", "result": "REJECTED"}])[0]["progress"]


def test_omniverse_workflow_lets_the_evidence_gate_control_swe1_rework():
    import re

    from forge_factory.afo.owner_supervised_development import PROFILE
    from forge_factory.workflow import builder

    structured = {"phases": ["SWE.1", "SWE.2"], "inspect_phases": ["SWE.1", "SWE.2"], "model": "fixture",
                  "two_phase_inspection": True, "reinspect": True}
    manifest = {"local_profile": {"id": PROFILE}}
    for data, expected in ((manifest, builder.CONTINUATION_MAX_VISITS), ({}, builder.MAX_VISITS)):
        graph, _ = builder.build("WO-PROGRESS", structured=structured, assessment_manifest=data)
        for node in ("swe1_author", "swe1_inspector"):
            assert re.search(rf"^  {node} \[[^\n]*\bmax_visits={expected}\b", graph, re.M)
        assert re.search(rf"^  swe2_author \[[^\n]*\bmax_visits={builder.MAX_VISITS}\b", graph, re.M)


def test_omniverse_swe1_rechecks_the_same_requirement_beyond_three_repairs(tmp_path, monkeypatch):
    from forge_factory.afo.owner_supervised_development import PROFILE
    from forge_factory.lrtx import swe1_quality as Q

    ws = _ws(tmp_path)
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"local_profile": {"id": PROFILE}}))
    monkeypatch.setattr(Q, "_functional", lambda _: True)
    monkeypatch.setattr(Q, "_author_passed", lambda _: True)
    assembly = ws / ".forge-run/lrtx/SWE.1/assembly.json"
    assembly.parent.mkdir(parents=True)
    assembly.write_text("{}")
    key = "task|timer"
    first = {"task": "task", "key": "timer", "swr": "SWR-002", "sha": "v1", "generated": False}
    second = {**first, "key": "other", "swr": "SWR-003", "sha": "unrelated"}

    def verdict(ids):
        return {"passed": not ids, "findings": [{"quality_id": i, "severity": "CORRECTABLE"} for i in ids]}

    ids = [f"IQ-{n:02d}" for n in range(1, 8)]
    done = {(key, "v0"): verdict(ids), ("task|other", "unrelated"): verdict(["IQ-10"])}
    status = {"reworks": 0, "stopped": None}
    state = {"keys": {key: status}}
    monkeypatch.setattr(Q, "_state", lambda _: state)
    monkeypatch.setattr(Q, "verdicts", lambda _: done)
    for count in range(1, 7):
        ref = {**first, "sha": f"v{count}"}
        status["reworks"] = count
        state["rework_target"] = {"key": key, "swr": first["swr"], "after": ref["sha"],
                                  "before": "v0", "compared_to": f"v{count - 1}", "criteria": ids}
        done[(key, ref["sha"])] = verdict(ids[count:])
        Q._settle_rework_target(ws, state, [ref, second], done)
        assert not state.get("rework_blocked")
        assert state["rework_target"]["resolved"] == [ids[count - 1]]
        monkeypatch.setattr(Q, "requirements", lambda _, ref=ref: [ref, second])
        assert [x["key"] for x in Q.pending_rework(ws)] == ["timer"]
    previous = state["rework_target"]["after"]
    ref = {**first, "sha": "v7"}
    state["rework_target"].update(after=ref["sha"], compared_to=previous)
    done[(key, "v7")] = verdict([ids[-1]])
    Q._settle_rework_target(ws, state, [ref, second], done)
    assert state["rework_blocked"] == first["swr"]
    assert status["stopped"] == "NO_VERIFIED_PROGRESS"


def test_swe1_progress_uses_inspection_bound_approval_and_stable_requirement_keys(tmp_path, monkeypatch):
    from forge_factory.inspection import swe1_progress
    from forge_factory.lrtx import swe1_quality

    ws = _ws(tmp_path)
    store = Store(ws)
    baseline = {"baseline_id": "BL-SWE.1-007", "baseline_hash": "content"}
    inspection = {"inspection_id": "INS-SWE.1-007", **baseline, "checklist_sha256": "plan",
                  "items": {"SWE1-02": {"verdict": "FAIL"}},
                  "findings": [{"id": "SWE1-02", "severity": "major"}]}
    monkeypatch.setattr(store, "latest_baseline", lambda _: baseline)
    monkeypatch.setattr(store, "inspections", lambda _: [inspection])
    monkeypatch.setattr(store, "stale_reason", lambda *_: None)
    monkeypatch.setattr(swe1_quality, "quality_checklist", lambda: {
        "guideline": {"sha256": "guideline"}, "set": [{"id": "SQ-03"}],
    })
    monkeypatch.setattr(swe1_quality, "requirements", lambda _: [
        {"task": "requirements:timer", "key": "callback", "swr": "SWR-205", "sha": "seen"},
    ])
    verdicts = {("requirements:timer|callback", "seen"): {"passed": True, "findings": []}}
    monkeypatch.setattr(swe1_quality, "verdicts", lambda _: verdicts)
    record_path = ws / ".forge-run/lrtx/SWE.1/phase2/set-quality.json"
    record_path.parent.mkdir(parents=True)
    record = {"baseline_id": baseline["baseline_id"], "guideline_sha256": "guideline", "unjudged": [],
              "findings": {"SQ-03": [{"severity": "CORRECTABLE", "requirement_id": "SWR-205"}]}}
    record_path.write_text(json.dumps(record))

    evidence = swe1_progress.inspection_evidence(store)
    assert evidence["approved"] == ["requirements:timer|callback"]
    assert evidence["material"] == ["check:SWE1-02", "set:SQ-03:requirements:timer|callback"]
    record_path.write_text(json.dumps({**record, "baseline_id": "stale"}))
    assert swe1_progress.inspection_evidence(store) is None
    record_path.write_text(json.dumps(record))
    verdicts.clear()
    assert swe1_progress.inspection_evidence(store) is None
