"""Feature 025 work-order qualification without model calls."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from f020_fixtures import example, ser_spec
from f020_swe1 import MODEL, req
from forge_factory import input_readiness, simulation_performance, workorder
from forge_factory.brownfield.resume import contract
from forge_factory.common import REPO_ROOT
from forge_factory.governance import inventory, level, package, vendor_recovery
from forge_factory.lrtx import swe1_functional


def tim_spec():
    path = REPO_ROOT / "examples/0013u-st-cube-tim-module/workorder.json"
    return json.loads(path.read_text())


def _recovery_spec():
    spec = ser_spec()
    spec["swe1"]["template"] = "swe1-functional-v3"
    spec["vendor_code_recovery"] = True
    return spec


def _governance(ws, spec):
    from test_f020_uart_order import _governance_answer

    inv = inventory.load(ws)
    doc = package.assemble(ws, _governance_answer(inv, spec))
    p = ws / package.OUT_JSON
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc))
    package.S.record(ws, package.STATUS, {"state": package.PASS, "package_version": doc["package_version"]})


def test_bench_is_optional_only_for_vendor_recovery():
    spec = tim_spec()
    spec.pop("vendor_code_recovery", None)
    spec.pop("simulation_performance", None)
    assert input_readiness.gaps(spec, purpose="ASPICE_ONLY", upstream_approved=False) == ["CPU_TIMING_BUDGET"]
    spec["vendor_code_recovery"] = True
    assert input_readiness.gaps(spec, purpose="ASPICE_ONLY", upstream_approved=False) == []
    assert "VENDOR_RECOVERY_CONTEXT" in input_readiness.gaps(spec, purpose="ASPICE_ONLY", upstream_approved=True)
    assert "VENDOR_RECOVERY_CONTEXT" in input_readiness.gaps(spec, purpose="DEVELOPMENT", upstream_approved=False)


def test_prepare_seals_the_mode_and_separately_keeps_verification_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE_EVENTS_DIR", str(tmp_path / "events"))
    spec = _recovery_spec()
    case = example(tmp_path, spec)
    _, manifest = workorder.prepare(case, "WO-F025-OPTIN", purpose="ASPICE_ONLY")
    assert manifest["vendor_code_recovery"] is True
    assert contract(manifest)["vendor_code_recovery"] is True
    assert "simulation_performance" not in manifest


@pytest.mark.parametrize("change", ["missing_delivery", "register", "invalid_flag"])
def test_refuses_unsupported_mode_selection(change):
    spec = ser_spec()
    spec["vendor_code_recovery"] = True
    if change == "missing_delivery":
        spec.pop("delivery")
    elif change == "register":
        spec["swe1"]["level"] = "register"
    else:
        spec["vendor_code_recovery"] = "yes"
    with pytest.raises(level.LevelRefused, match="VENDOR_RECOVERY"):
        level.manifest_keys(spec)


def test_source_identity_and_packets_are_independent_of_verification_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE_EVENTS_DIR", str(tmp_path / "events"))
    spec = _recovery_spec()
    results = []
    for n, bench in enumerate((None, simulation_performance.OUT_OF_CONTEXT_LL,
                              {**simulation_performance.OUT_OF_CONTEXT_LL, "instructions_per_call": 2048})):
        selected = {**spec, **({"simulation_performance": bench} if bench else {})}
        ws, manifest = workorder.prepare(example(tmp_path, selected), f"WO-F025-BENCH-{n}", purpose="ASPICE_ONLY")
        assert manifest.get("simulation_performance") == bench
        _governance(ws, selected)
        tasks = swe1_functional.plan(ws)
        assert all(t["kind"] == "group" for t in tasks)
        packets = [swe1_functional.task_packet(ws, t, MODEL) for t in tasks]
        entries = vendor_recovery.load(ws, manifest)
        assert {e["kind"] for e in entries} == {"datasheet", "reference_manual", "vendor_code"}
        assert all(e["revision"] and e["applicability"] and len(e["sha256"]) == 64 for e in entries)
        assert all("guideline" not in source["path"] for p in packets for source in p["sources"])
        results.append((entries, [p["input_hash"] for p in packets]))
    assert results[0] == results[1] == results[2]


def test_author_checks_reject_unsealed_locators_and_wrong_apis(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE_EVENTS_DIR", str(tmp_path / "events"))
    spec = _recovery_spec()
    ws, manifest = workorder.prepare(example(tmp_path, spec), "WO-F025-SOURCE", purpose="ASPICE_ONLY")
    _governance(ws, spec)
    task = next(t for t in swe1_functional.plan(ws) if t["group"] == "state")
    context = swe1_functional.context(ws)
    code = next(e for e in context["evidence"] if e.get("operation") == "HAL_SER_GetState")
    link = {"kind": "derive", "input_id": code["input_id"], "locator": code["locator"],
            "rationale": "The vendor function returns the current handle state, a software service outside RM coverage."}
    requirement = {**req("get_state", "When HAL_SER_GetState is called, the SER HAL driver shall return "
                         "the current state of the handle.", origin="out_of_context", links=[link],
                         pre="The handle is initialised"), "operations": ["HAL_SER_GetState"]}
    requirement["verification_criterion"] = "Read the initialised handle and compare the returned state to its stored state."
    answer = {"requirements": [requirement], "open_points": []}
    assert not swe1_functional.validate_task(ws, answer, task, context)
    link["locator"] = "HAL_SER_GetState:L1-L2"
    assert any("RECOVERY_LOCATOR_UNKNOWN" in e for e in swe1_functional.validate_task(ws, answer, task, context))
    link["locator"] = code["locator"]
    requirement["operations"] = ["HAL_SER_Init"]
    findings = swe1_functional.validate_task(ws, answer, task, context)
    assert any("RECOVERY_CODE_SCOPE" in e for e in findings)
    assert any("RECOVERY_OPERATION_OUTSIDE_TASK" in e for e in findings)
    (ws / vendor_recovery.PATH).write_text("{}")
    with pytest.raises(inventory.InputGap, match="VENDOR_RECOVERY_EVIDENCE_CHANGED"):
        vendor_recovery.load(ws, manifest)


@pytest.fixture
def tim_case(tmp_path, monkeypatch):
    import test_f020_uart_order as uart

    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE_EVENTS_DIR", str(tmp_path / "events"))
    monkeypatch.setattr(uart, "EX", "0013u-st-cube-tim-module")
    case = uart._mirror(tmp_path)
    monkeypatch.setattr(workorder, "REPO_ROOT", case.parents[1])
    spec = tim_spec()
    return case, spec


def test_real_tim_seals_only_in_scope_vendor_definitions(tim_case):
    import test_f020_uart_order as uart
    from forge_factory.afo.owner_supervised_development import RUN_MODEL
    from forge_factory.lrtx.runner import _call
    from forge_factory.lrtx import review

    case, spec = tim_case
    ws, manifest = workorder.prepare(case, "WO-F025-TIM-INTAKE", purpose="ASPICE_ONLY")
    entries = vendor_recovery.load(ws, manifest)
    functions = {e["operation"] for e in entries if e["kind"] == "vendor_code"}
    assert len(functions) == 228
    assert "LL_TIM_SetCounter" in functions and "LL_TIM_EnableBRK" not in functions
    assert {e["locator"] for e in entries if e["kind"] == "datasheet"} == {"3.38", "3.38.3"}
    assert manifest["budgets"]["static_ram_estimate_phase"] == "SWE.2"
    manifest["local_profile"] = {"id": uart.OWNER_PROFILE}
    (ws / ".forge-run/manifest.json").write_text(json.dumps(manifest))
    _governance(ws, spec)
    context = swe1_functional.context(ws)
    for task in swe1_functional.plan(ws):
        packet = _call(ws, swe1_functional.task_packet, ws, task, RUN_MODEL, ctx=context)
        assert packet["accounting"]["fits"] is not False
    # Exercise the complete-set packet at full source coverage alongside a TIM-sized baseline.
    entries = [e for e in entries if e.get("operation") or e.get("groups") or e.get("general")]
    rows = [{"id": f"SWR-{n:03d}", "links": [{k: e[k] for k in ("input_id", "locator")}]}
            for n, e in enumerate(entries, 1)]
    attrs = ws / swe1_functional.ATTRS
    attrs.write_text(json.dumps({"requirements": rows}))
    sources = swe1_functional.recovered_set_sources(ws, manifest)
    catalog = json.loads(next(source["text"] for source in sources if source["path"].endswith("#code-locators")))
    assert {r["operation"] for r in catalog} == functions and all("text" not in r for r in catalog)
    body = "\n".join(f"- **{row['id']}** " + "Recorded TIM requirement attributes and citations. " * 23
                     for row in rows)
    sources.append(swe1_functional._artifact(swe1_functional.REQS, body))
    item = {"id": "SQ-01", "property": "traceability", "criterion": "Trace every requirement to its original source"}
    baseline = {"baseline_id": "BL-SWE.1-001", "baseline_hash": "0" * 64}
    packet = _call(ws, review.set_packet, ws, item, baseline, sources, RUN_MODEL)
    assert packet["accounting"]["fits"]


def test_tim_recovery_graph_reuses_native_cmsis_later_phases(tim_case):
    from forge_factory.afo.owner_supervised_development import PROFILE, RUN_MODEL
    from forge_factory.workflow.builder import build

    case, spec = tim_case
    level.check_phase_scope(spec, "SWE.3")
    with pytest.raises(level.LevelRefused):
        level.check_phase_scope(spec, "SWE.4")
    delivery = spec["delivery"]
    ws, manifest = workorder.prepare(case, "WO-F025-GRAPH", purpose="ASPICE_ONLY")
    sections = {n: fields["file"] for n, fields in swe1_functional._section_files(ws).items()}
    structured = workorder.local_profile_structured({"id": PROFILE}, manifest, RUN_MODEL)
    assert "SWE.2" not in structured["phases"] and "SWE.2" not in structured["inspect_phases"]
    # Model swaps are tested with the owner profile elsewhere. This tests the isolated graph before any model call.
    structured = {k: v for k, v in structured.items() if k not in ("author_model", "inspector_model")}
    dot, _ = build("WO-F025-GRAPH", layer="LL+HAL", trace=True, brownfield=delivery["code_mode"],
                   delivery_style="cmsis", peripheral="tim", structured=structured,
                   assessment_manifest=manifest, stop_after="SWE.3", sections=sections)
    assert "swe1_inspect_gate -> delivery_inject" in dot
    assert "swe2_inspect_gate -> swe3_delivery_check" in dot
    assert "swe3_verify -> swe3_inspector" in dot
    assert "vendor_conformance_cases.json" in dot
    assert "RAM<=64 B" not in dot
    assert "swe4_author" not in dot


@pytest.mark.parametrize("seed", ["matches", "divergence", "document_conflict", "inconclusive", "frozen"])
def test_tim_counter_document_conformance_and_scoped_repair(tim_case, tmp_path, monkeypatch, seed):
    from forge_factory.brownfield.delivery import stored
    from forge_factory.brownfield.inject import inject
    from forge_factory.brownfield import recovery_conformance as rc
    from forge_factory.brownfield.verify import verify
    from forge_factory.inspection import defects
    from forge_factory.inspection.engine import Store
    from forge_factory.policy.authz import Authorizer, Binding

    case, spec = tim_case
    delivery = spec["delivery"]
    path = "software/ll/stm32n6xx_ll_tim.h"
    code_mode = "FROZEN" if seed == "frozen" else "FIX_ALLOWED"
    vendor_root = Path(os.path.expandvars(delivery["source"]))
    mutant_root = tmp_path / "vendor"
    shutil.copytree(vendor_root, mutant_root)
    delivery.update(source=str(mutant_root), code_mode=code_mode)
    vendor_header = mutant_root / "Inc/stm32n6xx_ll_tim.h"
    original = vendor_header.read_bytes()
    marker = b"WRITE_REG(TIMx->CNT, Counter);"
    assert original.count(marker) == 1
    mutant = (b"WRITE_REG(TIMx->CNT, Counter & 0x7fffffffU);" if seed in ("divergence", "frozen")
              else b"if (Counter) { WRITE_REG(TIMx->CNT, Counter); };" if seed == "inconclusive" else marker)
    vendor_header.chmod(0o644)
    vendor_header.write_bytes(original.replace(marker, mutant))
    (case / "workorder.json").write_text(json.dumps(spec))
    ws, manifest = workorder.prepare(case, "WO-F025-CONFORMANCE", purpose="ASPICE_ONLY")

    source = next(e for e in vendor_recovery.load(ws, manifest)
                  if e["kind"] == "reference_manual" and e["locator"] == "54.5.12")
    statement = ("When LL_TIM_SetCounter is called on TIM2 in non-dithering mode with update flag remapping "
                 "disabled, the TIM LL driver shall set the full counter value to the supplied value.")
    requirements = ws / rc.REQUIREMENTS
    requirements.parent.mkdir(parents=True, exist_ok=True)
    requirements.write_text(f"- **SWR-001** {statement}\n")
    (ws / rc.ATTRS).write_text(json.dumps({"requirements": [
        {"id": "SWR-001", "operations": ["LL_TIM_SetCounter"],
         "links": [{"input_id": source["input_id"], "locator": source["locator"]}]}]}))
    store = Store(ws)
    store.freeze("SWE.1", "swe1-author")
    monkeypatch.setattr(Store, "gate", lambda self, phase: {"decision": "PASS"})
    assert inject(ws)["status"] == "INJECTED"
    case_data = {"id": "COUNTER_HIGH_BIT", "requirement": "SWR-001", "operation": "LL_TIM_SetCounter",
                 "source": {"input_id": source["input_id"], "locator": source["locator"],
                            "quote": "CNT[31]: Most significant bit of counter value"},
                 "configuration": "TIM2 UIFREMAP=0 DITHEN=0", "args": ["TIM2", "0x80000063U"],
                 "register": "TIM_CNT", "mask": 0xFFFFFFFF, "expected": 0x80000063}
    architecture = ws / rc.ARCHITECTURE
    architecture.parent.mkdir(parents=True, exist_ok=True)
    architecture.write_text("# Architecture\n\n| SWR-001 | LL_TIM_SetCounter |\n" +
                            ("DOCUMENT_CONFLICT in this fixture\n" if seed == "document_conflict" else ""))
    (ws / rc.PLAN).write_text(json.dumps({"schema": rc.SCHEMA, "cases": [case_data]}))
    assert not rc.check_plan(ws)
    store.freeze("SWE.2", "swe2-author")

    report = rc.verify(ws, verify(ws, "swe3_entry")["status"], file_defect=True)
    if seed == "matches":
        assert report["status"] == "PASS" and "defect" not in report
        return
    assert report["status"] == "BLOCKED"
    if seed in ("document_conflict", "inconclusive"):
        assert "defect" not in report and not defects.all_defects(ws)
        return

    defect, = defects.all_defects(ws)
    assert defect["requirement_ids"] == ["SWR-001"] and defect[rc.DEFECT_FIELD]["operation"] == "LL_TIM_SetCounter"
    assert defect[rc.DEFECT_FIELD]["source"]["sha256"] == source["sha256"]
    target = ws / path
    auth = Authorizer(Binding("WO-F025-CONFORMANCE", str(ws),
                              {"swe3_fix_author": {"role": "swe3-author", "phase": "SWE.3"}}))
    decision = auth.decide("swe3_fix_author", "write_file", {"path": path, "content": "scope check"})
    if seed == "frozen":
        assert not decision.allow and defect["status"] == "ESCALATED"
        return
    assert decision.allow
    target.write_bytes(original + b"\n/* unrelated edit */\n")
    assert verify(ws, "swe3_verify")["status"] == "MISMATCH"
    assert rc.verify(ws, "MISMATCH")["status"] == "BLOCKED"
    target.write_bytes(original.replace(marker, b"WRITE_REG(TIMx->CNT, Counter == 0x80000063U ? Counter : 0U);"))
    assert rc.verify(ws, verify(ws, "swe3_verify")["status"])["status"] == "BLOCKED"
    target.write_bytes(original)
    changes = verify(ws, "swe3_verify")
    assert changes["status"] == "CHANGED_BY_FIX" and changes["changes"][0]["defects"] == [defect["id"]]
    checked = rc.verify(ws, changes["status"])
    assert checked["status"] == "PASS", checked
    assert checked["build_regression"]["status"] == "PASS"
    assert stored(manifest["work_order"])[path] == original.replace(marker, mutant)
    assert rc.repair_receipt(ws, defect)
    assert defects.mark_fixed(ws, "SWE.3", "BL-SWE.3-001") == [defect["id"]]
    assert defects.all_defects(ws)[0]["status"] == "VERIFIED"
