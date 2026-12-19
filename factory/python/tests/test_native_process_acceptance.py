"""Model-free acceptance replay on real native baselines and independent inspection records."""
import json

import pytest
from forge_factory.afo.line_launcher import phase_verdict
from forge_factory.common import pretty_json, utc_now
from forge_factory.inspection import gate
from forge_factory.inspection import native_process_acceptance as native
from forge_factory.inspection import process_acceptance as shared
from forge_factory.inspection.engine import PHASES, Store
from forge_factory.layer import TRACE_PROFILE
from forge_factory.release import aspice
from forge_factory.workflow.builder import build

ORDER = "WO-F014-SWE6-NATIVE-TEST"
PASS = '{"status":"PASS","issues":[],"artifacts":[],"next_action":"next"}'
REWORK = '{"status":"REWORK","issues":[],"artifacts":[],"next_action":"rework"}'


def write(ws, rel, content):
    path = ws / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


@pytest.fixture
def order(tmp_path, monkeypatch, request):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    ws = tmp_path / "workorders" / ORDER / "workspace"
    m = {"work_order": ORDER, "purpose": "ASPICE_ONLY", "created_at": utc_now(), "layer": "LL",
         "target": {"safety_allocation": "NOT_ASSESSED: engineering only"}, "aspice_development": aspice.binding()}
    if getattr(request, "param", True):
        m["trace_profile"] = TRACE_PROFILE
    write(ws, ".forge-run/manifest.json", pretty_json(m))
    st = Store(ws)
    m[native.MARKER] = native.bind(st, m, native.PHASES)
    write(ws, ".forge-run/manifest.json", pretty_json(m))
    reports = tmp_path / "results.jsonl"
    import forge_factory.release.finalize as release
    monkeypatch.setattr(release, "tool_results",
                        lambda ws: [json.loads(row) for row in reports.read_text().splitlines()] if reports.is_file() else [])
    return st, reports


def prepare(st, reports, phase):
    ws = st.workspace
    if not st.latest_baseline("SWE.1"):
        write(ws, "workproducts/SWE.1/seed.md", "Frozen requirements.\n")
        st.freeze("SWE.1", "swe1-author")
    entries = []
    for current in PHASES[1:PHASES.index(phase) + 1]:
        profile = native.policy(ws, current)
        for pattern in profile["required_artifacts"]:
            write(ws, pattern.replace("*", "fixture"), "# Verificaton report\nData and results.\n")
        if current != phase:
            st.freeze(current, f"swe{current[-1]}-author")
        for server, op in profile["tool_checks"]:
            entries.append({"server": server, "op": op, "ts_utc": utc_now(),
                            "result": {"status": "PASS", "artifact_refs": []}})
    reports.write_text("".join(json.dumps(row) + "\n" for row in entries))


def inspect(st, phase, monkeypatch, gaps=(), mandatory_failure=False):
    ws = st.workspace
    role = f"swe{phase[-1]}"
    base = st.freeze(phase, role + "-author")
    gate._state(ws, phase, {"step": "author", "result": "FROZEN", "baseline_id": base["baseline_id"]})
    checklist = st.applicable(st.checklist(phase))
    path = native.policy(ws, phase)["documentation"]
    verdicts, deterministic = {}, {}
    for item in checklist["checks"]:
        key = item["id"]
        result = {"verdict": "PASS", "evidence_refs": [path], "findings": []}
        if item.get("deterministic_check"):
            ref = f"inspection/{phase}/deterministic/{key}-fixture.json"
            write(ws, ref, '{"verdict":"PASS"}')
            deterministic[key] = {**result, "source": "deterministic", "evidence_refs": [ref]}
        else:
            verdicts[key] = result
    monkeypatch.setattr(st, "deterministic_items", lambda *_: deterministic)
    snippets = [{"excerpt": text, "correction": "Correct the spelling.", "downstream_impact": "Presentation only."}
                for text in gaps]
    if gaps:
        verdicts[native.doc_id(phase)] = {"verdict": "FAIL", "evidence_refs": [path],
                                         "findings": [json.dumps(row) for row in snippets]}
    if mandatory_failure:
        key = next(key for key in verdicts if key != native.doc_id(phase))
        verdicts[key] = {"verdict": "FAIL", "evidence_refs": [path], "findings": ["Missing technical evidence."]}
    return st.record_inspection(phase, role + "-inspector", base["baseline_id"], verdicts)


@pytest.mark.parametrize("phase", native.PHASES)
def test_all_native_phases_require_full_inspection_and_retire_editorial_after_stall(order, phase, monkeypatch):
    st, reports = order
    prepare(st, reports, phase)
    first = inspect(st, phase, monkeypatch, gaps=("Verificaton",))
    assert first["verdict"] == "FAIL"
    assert gate.step_inspect(st, phase, REWORK)
    assert gate.step_route(st, phase) == 0
    assert native.snapshot(st.workspace)["status"] == "WAITING_FOR_LOOP_LIMIT"
    inspect(st, phase, monkeypatch, gaps=("Verificaton",))
    assert gate.step_inspect(st, phase, REWORK)
    assert gate.step_route(st, phase) == 1
    assert gate.step_advisory(st, phase) == 0
    result = native.verified(st.workspace, phase)
    assert result["status"] == shared.WITH_FINDINGS
    assert result["evidence"]["passed"] == result["evidence"]["total"] - 1
    assert 100 * result["evidence"]["passed"] > 90 * result["evidence"]["total"]
    assert phase_verdict(st.workspace, phase)["verdict"] == shared.WITH_FINDINGS
    assert st.gate(phase)["decision"] != "PASS"
    write(st.workspace, native.policy(st.workspace, phase)["documentation"], "Changed after independent review.")
    assert not native.verified(st.workspace, phase)


@pytest.mark.parametrize("phase", native.PHASES)
def test_mandatory_failure_holds_even_after_quality_stall(order, phase, monkeypatch):
    st, reports = order
    prepare(st, reports, phase)
    for _ in range(2):
        inspect(st, phase, monkeypatch, gaps=("Verificaton",), mandatory_failure=True)
        assert gate.step_inspect(st, phase, REWORK)
        gate.step_route(st, phase)
    assert gate.step_advisory(st, phase) == 1
    assert phase_verdict(st.workspace, phase)["verdict"] == "NO"
    assert json.loads(native.report_path(st.workspace, phase).read_text())["reason"] == "MANDATORY_CHECK_OR_EVIDENCE"


def test_rework_control_and_infrastructure_are_distinct(order, monkeypatch):
    st, reports = order
    phase = "SWE.5"
    prepare(st, reports, phase)
    assert native.snapshot(st.workspace)["settings"]["manual_rework"] is False
    native.configure(st.workspace, {"enabled": True, "manual_rework": True, "revision": 0}, "operator")
    inspect(st, phase, monkeypatch, gaps=("Verificaton",))
    assert gate.step_inspect(st, phase, REWORK)
    assert gate.step_route(st, phase) == 0
    failed = '{"status":"FAILED","artifacts":[],"issues":["CALL_REFUSED:CAPABILITY_LIMIT"],"next_action":"rework"}'
    assert gate.step_inspect(st, phase, failed)
    assert gate.step_route(st, phase) == 1
    assert gate.step_advisory(st, phase) == 1
    assert phase_verdict(st.workspace, phase)["verdict"] == "INFRA_UNAVAILABLE"
    assert not native.report_path(st.workspace, phase).exists()
    inspect(st, phase, monkeypatch, gaps=("Verificaton",))
    assert gate.step_inspect(st, phase, REWORK)
    assert gate.step_route(st, phase) == 1
    assert gate.step_advisory(st, phase) == 1
    assert phase_verdict(st.workspace, phase)["verdict"] == shared.MANUAL
    assert native.snapshot(st.workspace)["sealed"]


def test_native_phase_preserves_success_after_independent_full_pass(order, monkeypatch):
    st, reports = order
    phase = "SWE.6"
    prepare(st, reports, phase)
    assert inspect(st, phase, monkeypatch)["verdict"] == "PASS"
    assert gate.step_inspect(st, phase, PASS) == 0
    assert phase_verdict(st.workspace, phase)["verdict"] == "PASS"


@pytest.mark.parametrize("order", [False], indirect=True)
def test_exactly_ninety_is_held(order, monkeypatch):
    st, reports = order
    phase = "SWE.6"
    prepare(st, reports, phase)
    for _ in range(2):
        inspect(st, phase, monkeypatch, gaps=("Verificaton",))
        assert gate.step_inspect(st, phase, REWORK)
        gate.step_route(st, phase)
    assert gate.step_advisory(st, phase) == 1
    result = json.loads(native.report_path(st.workspace, phase).read_text())
    assert result["percentage"] == 90
    assert result["reason"] == "SCORE_MUST_EXCEED_THRESHOLD"


def test_fabro_wires_each_gate_and_preserves_scoped_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_LRTX_ROOT", str(tmp_path))
    for phase in native.PHASES:
        graph, roles = build(ORDER, stop_after=phase,
                             structured={"model": "qwen", "author_model": "ornith", "inspector_model": "qwen",
                                         "inspect_phases": list(native.PHASES), "phase_acceptance": list(native.PHASES)})
        n = phase[-1]
        assert f"swe{n}_route -> swe{n}_advisory" in graph
        assert f"swe{n}_advisory -> release_manager" in graph
        assert f"inspect --phase {phase}" in graph
        assert f"swe{n}_editorial_author_serve -> swe{n}_editorial_author" in graph
        assert f"swe{n}_inspector_serve -> swe{n}_inspector" in graph
        assert roles[f"swe{n}_editorial_author"]["role"] == f"swe{n}-author"


def test_editorial_repair_requires_checklist_and_reinspects_before_next_finding(order, monkeypatch):
    from forge_factory.lrtx import phase_editorial_repair as edit

    st, reports = order
    phase = "SWE.2"
    prepare(st, reports, phase)
    inspect(st, phase, monkeypatch, gaps=("Verificaton", "Data and results"))
    assert gate.step_inspect(st, phase, REWORK)
    assert gate.step_route(st, phase) == 0
    finding, old_baseline = edit.next_finding(st.workspace, phase)

    def complete_packet(ws, current, task, packet, validate, budget):
        assert current == phase
        request = packet(None, None)
        assert request["role"] == "swe2-author" and request["skill"]["sha256"]
        result = {"finding_id": finding["finding_id"], "replacement": "Verification", "correction_check": "Correct spelling.",
                  "scope_check": "The excerpt is unique in the cited report.", "reinspection_check": "Read the revised heading."}
        assert edit.packets.validate({key: value for key, value in result.items() if key != "scope_check"}, edit.SCHEMA)
        assert not validate(result)
        return {"status": "VALID", "doc": result}

    monkeypatch.setattr(edit.visit, "run_task", complete_packet)
    monkeypatch.setattr(edit.visit, "write_scoped", lambda ws, product, node: [write(ws, k, v) for k, v in product.items()])
    assert edit.repair(st.workspace, phase, "fixture-model", "swe2_editorial_author", 20)["status"] == "PASS"
    assert edit.next_finding(st.workspace, phase) is None
    assert st.stale_reason(phase, old_baseline) == "BASELINE_CHANGED_AFTER_FREEZE"
    assert (st.workspace / finding["artifact"]).read_text() == "# Verification report\nData and results.\n"
    inspect(st, phase, monkeypatch, gaps=("Data and results",))
    assert gate.step_inspect(st, phase, REWORK)
    assert gate.step_route(st, phase) == 0
    assert edit.next_finding(st.workspace, phase)[0]["evidence"] == "Data and results"


def test_reuse_requires_recorded_pass_with_exact_packet_and_baseline(order, monkeypatch):
    from shutil import copytree

    from forge_factory.lrtx import review, visit

    st, reports = order
    phase = "SWE.3"
    prepare(st, reports, phase)
    rec = inspect(st, phase, monkeypatch, gaps=("Verificaton",))
    ws = st.workspace
    new_order = ws.parent.with_name("WO-F014-SWE6-NATIVE-RETRY")
    dest = new_order / "workspace"
    copytree(ws, dest)
    m = native.manifest(ws)
    m.update(work_order=new_order.name, resumed_from={"source_work_order": ORDER})
    write(dest, ".forge-run/manifest.json", pretty_json(m))
    base = {"role": "swe3-inspector", "skill": {"sha256": "a" * 64}, "identity": {"model_digest": "b" * 64},
            "input_hash": "c" * 64, "output_schema": review.VERDICT_SCHEMA}
    artifact = native.policy(ws, phase)["documentation"]
    task = f"inspect:{rec['baseline_hash'][:16]}:SWE3-01"
    result = {"task": task, "status": "VALID", "base_hash": base["input_hash"],
              "doc": {"verdict": "PASS", "findings": [], "evidence_checked": [artifact]}}
    write(ws, visit._ckpt(ws, phase, task).relative_to(ws), pretty_json(result))
    assert visit.inherited_task(dest, phase, task, base, lambda *_: [])["inherited_from"]["source_work_order"] == ORDER
    assert visit.inherited_task(dest, phase, task, {**base, "input_hash": "x"}, lambda *_: []) is None
    write(dest, artifact, "Changed design report.\n")
    assert visit.inherited_task(dest, phase, task, base, lambda *_: []) is None


def test_missing_tool_evidence_holds_despite_raw_inspector_pass(order, monkeypatch):
    st, reports = order
    phase = "SWE.6"
    prepare(st, reports, phase)
    inspect(st, phase, monkeypatch)
    reports.write_text("")
    assert gate.step_inspect(st, phase, PASS)
    assert gate.step_route(st, phase) == 1
    assert gate.step_advisory(st, phase) == 1
    assert phase_verdict(st.workspace, phase)["verdict"] == "NO"
