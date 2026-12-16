"""Replay a terminal qualification against a verified correction without altering a live order."""

import hashlib
import json
import runpy
import sqlite3
import time

import pytest
from forge_factory.common import REPO_ROOT
from forge_factory.lrtx.swe3_tasks import identity, save


@pytest.fixture
def batch_boundary(tmp_path):
    gate = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["inspection_batch_gate"]
    worker = tmp_path / "worker"
    evidence = tmp_path / "qualification"
    worker.mkdir()
    evidence.mkdir()
    wrapper = evidence / "start.py"
    wrapper.write_text("# verified worker start")
    pending = {"schema": "swe3-inspection-batch-pending/1", "evidence_dir": evidence.name,
               "plan": "sealed-plan", "worker_unit": "native-worker.service", "qualified_start": str(wrapper),
               "qualified_start_sha256": hashlib.sha256(wrapper.read_bytes()).hexdigest(),
               "min_reservation_seconds": 4200}
    save(tmp_path / "inspection-batch-pending.json", pending)
    window = {"deadline": time.time() + 4500, "revision": "approved-reservation"}
    return gate, worker, evidence, wrapper, window


def test_batch_boundary_drains_and_restarts_the_same_idle_worker(batch_boundary, monkeypatch):
    gate, worker, evidence, wrapper, window = batch_boundary
    subprocess = gate.__globals__["subprocess"]
    service = {"MainPID": "42", "ActiveState": "active", "ExecStart": f"/bin/python {wrapper}"}
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **k: "\n".join(f"{key}={value}" for key, value in service.items()))
    starts = []
    monkeypatch.setattr(subprocess, "run", lambda args, **k: starts.append(args))
    lane, run = worker.parent, "native-run"
    save(lane / "worker-status.json", {"state": "READY"})
    assert gate(lane, worker, {**window, "deadline": time.time() + 3600}, run) == "AWAITING_INSPECTION_BATCH_RESERVATION"
    assert not (worker / "finish").exists()
    assert gate(lane, worker, window, run) == "AWAITING_INSPECTION_BATCH_QUALIFICATION"
    assert json.loads((worker / "finish").read_text()) == {"window": window["revision"], "run": run}
    assert not starts
    service.update(MainPID="0", ActiveState="inactive")
    save(lane / "worker-status.json", {"state": "RELEASED"})
    assert gate(lane, worker, window, "different-run") == "AWAITING_INSPECTION_BATCH_QUALIFICATION"
    assert not starts
    assert gate(lane, worker, window, run) == "AWAITING_INSPECTION_BATCH_QUALIFICATION"
    assert not (worker / "finish").exists()
    assert starts == [["systemctl", "--user", "start", "native-worker.service"]]
    service.update(MainPID="43", ActiveState="active")
    save(lane / "worker-status.json", {"state": "READY"})
    assert gate(lane, worker, window, run) == "AWAITING_INSPECTION_BATCH_QUALIFICATION"
    assert not (worker / "finish").exists()
    assert len(starts) == 1


def test_batch_boundary_binds_result_and_effective_slots(batch_boundary):
    gate, worker, evidence, _, window = batch_boundary
    lane, run = worker.parent, "native-run"
    result = evidence / "benchmark-result.json"
    rejected = {"plan": "sealed-plan", "qualified": False}
    save(result, {**rejected, "sha256": identity(rejected)})
    assert gate(lane, worker, window, run) is None
    qualified = {**rejected, "qualified": True}
    save(result, {**qualified, "sha256": identity(rejected)})
    with pytest.raises(ValueError, match="BENCHMARK_RESULT_CHANGED"):
        gate(lane, worker, window, run)
    save(result, {**qualified, "sha256": identity(qualified)})
    assert gate(lane, worker, window, run) == "INSPECTION_BATCH_ACTIVATION_REQUIRED"
    save(evidence / "verified-activation.json", {"benchmark": identity(qualified), "slots": 2})
    save(lane / "worker-status.json", {"state": "READY", "inspection_slots": 1})
    with pytest.raises(ValueError, match="ACTIVATION_UNBOUND"):
        gate(lane, worker, window, run)
    save(lane / "worker-status.json", {"state": "READY", "inspection_slots": 2})
    assert gate(lane, worker, window, run) is None


def sealed_runtime(lane, contents):
    overlay = "".join(f"{hashlib.sha256(data).hexdigest()}  {path}\n" for path, data in contents.items()).encode()
    tag = hashlib.sha256(overlay).hexdigest()[:16]
    source = lane / f"source-{tag}"
    for path, data in contents.items():
        file = source / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    (lane / f"overlay-{tag}.sha256").write_bytes(overlay)
    return source


def test_assembly_repair_requires_the_exact_gap_and_sealed_author_corrections(tmp_path):
    matches = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["matches_failure"]
    operation = "Driver_DeInit"
    task = f"attribute-uspec-{operation}-2"
    key = identity(task)
    receipt = {"key": key, "task": task, "role": "swe3-author", "answer": {"authority": "delivered source"}}
    path = tmp_path / "tasks" / task / (key + ".json")
    save(path, {**receipt, "receipt_sha256": identity(receipt)})
    reason = f"SWE3_USPEC_ASSEMBLY:{operation}:SWE3_USPEC_ARCHITECTURE_TRACE"
    gap = tmp_path / "offline_gap.json"
    save(gap, {"reason": reason})
    evidence = {"operation": operation, "gap_sha256": hashlib.sha256(gap.read_bytes()).hexdigest(),
                "prior_corrections": {task: [key, identity(receipt)]}}
    change = {"step": "detailed_design", "issue": "SWE3_USPEC_ASSEMBLY", "assembly_evidence": evidence}
    assert matches(tmp_path, change, reason)
    assert not matches(tmp_path, change, reason.replace(operation, "Other_DeInit"))
    evidence["prior_corrections"][task][1] = "0" * 64
    assert not matches(tmp_path, change, reason)
    evidence["prior_corrections"][task][1] = identity(receipt)
    save(gap, {"reason": reason, "unexpected": True})
    assert not matches(tmp_path, change, reason)


def test_module_completion_requires_a_reviewed_full_handoff():
    accept = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["module_accepted"]
    order = {"pilot_operations": [], "through": "handoff", "scope_count": 228, "total_operations": 228}
    sealed = {
        "scope_count": 228,
        "package_status": "REVIEW_CANDIDATE",
        "phase_outcome": "PASS_WITH_OPEN_FINDINGS",
        "handoff_to": "SWE.4",
        "holds": [],
    }
    assert accept(order, sealed)
    assert not accept({**order, "pilot_operations": ["A"]}, sealed)
    assert not accept(order, {**sealed, "scope_count": 4})
    assert not accept(order, {**sealed, "package_status": "QUALIFICATION_EVIDENCE"})
    assert not accept(order, {**sealed, "holds": ["unresolved safety decision"]})


def test_scoped_repair_confirms_each_qualified_task_for_an_arbitrary_operation(monkeypatch, tmp_path):
    import importlib

    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    repair = importlib.import_module("swe3_scoped_operation_repair")
    main = "correct-uspec-references-FutureDriver_Transfer-2"
    extra = "correct-uspec-references-FutureDriver_Transfer-4"
    other = "correct-uspec-references-FutureDriver_Unrelated-2"
    amendments = {main: {"authority": "first source"}, extra: {"oracle": "second source"}}
    intent = {"task": main, "answer": amendments[main], "additional_answers": {extra: amendments[extra]}}
    roles = {"author": "local-author", "inspector": "local-inspector"}
    order = {"profile": "phase", "profile_sha256": "exact-profile", "roles": roles, "criteria_sha256": "criteria"}

    def init(runner, *_):
        runner.profile, runner.roles = {"_sha256": "exact-profile"}, roles

    monkeypatch.setattr(repair.tasks.TaskRunner, "__init__", init)
    calls = []

    def perform(_, role, task, instructions, sources, schema, verify, **kwargs):
        calls.append(task)
        if not task.endswith("-qualified-repair"):
            return {"receipt_sha256": "plain"}
        expected = amendments[task.removesuffix("-qualified-repair")]
        assert all(schema["properties"][key]["enum"] == [value] for key, value in expected.items())
        assert not verify(expected)
        assert verify({**expected, "protected_field": "changed"})
        return {"receipt_sha256": identity(expected)}

    monkeypatch.setattr(repair.tasks.TaskRunner, "perform", perform)
    actor = repair.ScopedAuthor(tmp_path, tmp_path, order, intent)
    for task in (main, other, extra):
        fields = amendments.get(task, {})
        schema = repair.tasks.obj(**{field: {"type": "string"} for field in fields})
        actor.perform("author", task, "confirm", [], schema, lambda a: [] if a == fields else ["invalid"])
    assert calls == [main + "-qualified-repair", other, extra + "-qualified-repair"]
    assert {task: row["receipt_sha256"] for task, row in actor.corrected.items()} == {
        task: identity(answer) for task, answer in amendments.items()
    }
    with pytest.raises(ValueError, match="SWE3_SCOPED_REPAIR_AUTHOR_ONLY"):
        actor.perform("inspector", extra, "confirm", [], schema, lambda _: [])
    with pytest.raises(ValueError, match="SWE3_SCOPED_REPAIR_ANSWER_SCOPE_INVALID"):
        repair.ScopedAuthor(tmp_path, tmp_path, order, {**intent, "additional_answers": {main: amendments[main]}})


def test_scoped_repair_replays_the_inherited_operation_plan(monkeypatch, tmp_path):
    import importlib

    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    repair = importlib.import_module("swe3_scoped_operation_repair")
    op = "FutureDriver_Reset"
    uid = "SWU-LL-07"
    task = f"amend-retained-uspec-{op}-2"
    unit = {"id": uid, "operations": [{"operation": op}]}
    order = {"order_sha256": "a" * 64, "input_receipt": "b" * 64, "architecture": tmp_path, "source": tmp_path,
             "units": [unit]}
    detail = tmp_path / "order/detailed-design"
    key = "c" * 64
    scope = {"stage": "specification", "unit": uid, "operation": op}
    body = {"scope": scope, "task": task, "state": "NEEDS_VERIFIED_REPAIR", "order": order["order_sha256"]}
    request = {**body, "sha256": identity(body)}
    repair.tasks.save(detail / "draft-recovery" / key / "request.json", request)
    intent = {"key": key, "scope": scope, "task": task, "request": request["sha256"], "sha256": "d" * 64}
    plan = ({"answer": {}}, [{"statement": "earlier"}], {1: ["stale evidence"]})
    contract = {"answer": "sealed contract"}
    bundle = {"units": [unit], "handoff": {"receipt_sha256": order["input_receipt"]}}
    monkeypatch.setattr(repair, "load_order", lambda *_: order)
    monkeypatch.setattr(repair, "authorize_runtime", lambda *_: None)
    monkeypatch.setattr(repair, "active_order", lambda *_: True)
    monkeypatch.setattr(repair, "open_sources", lambda *_: bundle)
    monkeypatch.setattr(repair, "review_profile", lambda: {"uspec_quality": {"individual": [{"id": "IQ-02"}]}})
    monkeypatch.setattr(repair.phase, "checkpoint", lambda *_: {op: contract})
    monkeypatch.setattr(repair.phase, "prior_reviewed_specifications", lambda *_: iter(()))
    monkeypatch.setattr(repair.phase, "retained_unit_specifications", lambda *args: args[-1].update({op: plan}))
    monkeypatch.setattr(repair.design, "spec_operation", lambda *_: pytest.fail("the full operation was reauthored"))

    class Author:
        def __init__(self, _workspace, _draft, _order, selected):
            self.answers = {task: {}, **selected.get("additional_answers", {})}
            self.corrected = {}

    def replay(_draft, runner, _bundle, _unit, operation, supplied_contract, selected_plan):
        assert operation == op and supplied_contract is contract and selected_plan is plan
        runner.corrected[task] = {"receipt_sha256": "scoped-repair"}
        return "corrected-candidate"

    monkeypatch.setattr(repair, "ScopedAuthor", Author)
    monkeypatch.setattr(repair.phase, "repair_retained_specifications", replay)
    monkeypatch.setattr(repair, "publish_repair", lambda *args, **_: args[4])
    assert repair.repair(tmp_path, detail, intent, tmp_path) == "corrected-candidate"
    with pytest.raises(ValueError, match="SWE3_SCOPED_REPAIR_INHERITED_PLAN_CHANGED"):
        repair.repair(tmp_path, detail, {**intent, "additional_answers": {f"amend-retained-uspec-{op}-4": {}}}, tmp_path)


def test_scoped_validator_recovery_reuses_only_the_exact_role_authored_item(monkeypatch, tmp_path):
    import importlib

    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    repair = importlib.import_module("swe3_scoped_operation_repair")
    op = "FutureDriver_Reset"
    key = "a" * 64
    operation = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "sha256": "b" * 64,
                 "text": "Status reset(void) { return HAL_OK; }"}
    typed = {"form": "unconditional", "condition": "", "response": "return HAL_OK", "oracle": "Observe HAL_OK.",
             "authority": f"{operation['path']}#{operation['locator']}", "requirements": []}
    item = repair.design.spec_item(op, typed, operation)
    task = f"propose-uspec-{op}"
    body = {"task": task, "role": "swe3-author", "model": "author", "key": key, "answer": {"items": [typed]}}
    record = {**body, "receipt_sha256": identity(body)}
    repair.tasks.save(tmp_path / "tasks" / task / (key + ".json"), record)
    proof = {"proposal_key": key, "proposal_receipt": record["receipt_sha256"], "item_sha256": identity(item),
             **{k: operation[k] for k in ("path", "locator", "sha256")}}
    intent = {"task": f"correct-uspec-references-{op}-1", "answer": {}, "revalidated_item": proof}
    order = {"roles": {"author": "author"}}
    result = {"authored_receipt": record["receipt_sha256"], "answer": {"items": [item]}}
    monkeypatch.setattr(repair.design, "operation_sources", lambda *_: {"code": operation})
    assert repair.revalidated_author_receipt(tmp_path, order, {}, op, intent, result) == record
    scenario = "SC_FUTURE_09"
    monkeypatch.setattr(repair.design, "operation_sources", lambda *_: {"code": operation, "scenario": {"element": scenario}})
    cited = {**item, "authority": f"{item['authority']}. Approved architecture scenario {scenario}."}
    assert repair.revalidated_author_receipt(
        tmp_path, order, {}, op, intent, {**result, "answer": {"items": [cited]}},
    ) == record
    unsupported_citation = {**cited, "authority": cited["authority"].replace(scenario, "SC_OTHER_09")}
    with pytest.raises(ValueError, match="SWE3_SCOPED_REPAIR_REVALIDATED_ITEM_CHANGED"):
        repair.revalidated_author_receipt(
            tmp_path, order, {}, op, intent, {**result, "answer": {"items": [unsupported_citation]}},
        )
    changed = {**result, "answer": {"items": [{**item, "oracle": "Observe a different result."}]}}
    with pytest.raises(ValueError, match="SWE3_SCOPED_REPAIR_REVALIDATED_ITEM_CHANGED"):
        repair.revalidated_author_receipt(tmp_path, order, {}, op, intent, changed)
    with pytest.raises(ValueError, match="SWE3_SCOPED_REPAIR_REVALIDATION_AUTHOR_UNBOUND"):
        repair.revalidated_author_receipt(tmp_path, {"roles": {"author": "other"}}, {}, op, intent, result)


def test_recovery_can_bind_an_independently_verified_rejected_regression(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_disposition as gate
    from forge_factory.lrtx.swe2_acceptance import identity

    checker = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["rejected_handoff_finding"]
    finding = "units/SWU-LL-08/S3-VE-02"
    root = tmp_path / "revisions/00001/detailed-design"
    fingerprint, verdict_receipt = "a" * 64, "verified-regression-receipt"
    order = {"order_sha256": "sealed-order"}
    inspection = {"baseline": fingerprint, "verdicts": {"tool": "finding"}}
    seal = identity(inspection)
    save(root / "stages/independent_review.json", {"order": "sealed-order", "sha256": seal, "evidence": inspection})
    comparison = {"accepted": False, "introduced": [finding], "lost_approvals": [finding],
                  "trial": fingerprint, "inspected": seal}
    decision_id = identity(comparison)
    decision = root / "finding-closure.json"
    save(decision, {**comparison, "decision_sha256": decision_id})
    terminal = {"stop": {"reason_code": "NO_VERIFIED_PROGRESS", "comparisons": [decision_id]},
                "rework_evidence": {"attempts": [{"path": str(decision.relative_to(tmp_path)),
                                                "sha256": hashlib.sha256(decision.read_bytes()).hexdigest()}]}}
    proof = {"rejected_attempt": 1, "comparison_sha256": decision_id, "finding_id": finding,
             "inspector_receipt": verdict_receipt}
    monkeypatch.setattr(gate, "verify_baseline", lambda snapshot, _: snapshot.name == fingerprint)
    monkeypatch.setattr(gate, "assessment", lambda *a: {"holds": [finding], "findings": [
        {"finding_id": finding, "receipt": verdict_receipt},
    ]})
    assert checker(tmp_path, order, terminal, proof)
    assert not checker(tmp_path, order, terminal, {**proof, "inspector_receipt": "unrelated"})
    assert not checker(tmp_path, order, terminal, {**proof, "rejected_attempt": 2})
    assert not checker(tmp_path, order, {**terminal, "stop": None}, proof)
    save(decision, {**comparison, "accepted": True, "decision_sha256": decision_id})
    assert not checker(tmp_path, order, terminal, proof)


@pytest.mark.parametrize("evidence_file", [
    "factory/python/forge_factory/brownfield/delivery.py",
    "factory/python/forge_factory/lrtx/swe3_verification.py",
    "factory/python/forge_factory/lrtx/swe3_tasks.py",
    "factory/python/forge_factory/lrtx/swe3_floor.py",
    "factory/python/forge_factory/lrtx/swe3_workproducts.py",
    "factory/python/forge_factory/lrtx/swe3_module.py",
    "factory/python/forge_factory/lrtx/swe3_sources.py",
    "factory/python/forge_factory/lrtx/swe3_vendor.py",
    "config/factory/swe3-module-rules.yaml",
])
def test_module_review_can_qualify_evidence_infrastructure_without_allowing_driver_changes(tmp_path, monkeypatch, evidence_file):
    runtime = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["module_review_runtime"]
    lane, prior = tmp_path / "lane", tmp_path / "orders/WO-PILOT"
    review = "factory/python/forge_factory/lrtx/swe3_review.py"
    driver = "software/hal/tim.c"
    original = {review: b"review", evidence_file: b"report before", driver: b"exact code",
                "config/factory/peripherals/spi.yaml": b"module: SPI"}
    old = sealed_runtime(lane, original)
    candidate = sealed_runtime(lane, {**original, evidence_file: b"report with resource scope"})
    binding = lane / "qualified-module-review/WO-PILOT.json"
    change = {"previous": prior.name, "previous_source": old.name, "fabro_run_id": "native-pilot",
              "source": candidate.name, "corrections": {"LCAPA-EVIDENCE": "exact tested revision"}}
    save(binding, change)
    monkeypatch.setitem(runtime.__globals__, "qualified_capa", lambda *a: False)
    with pytest.raises(ValueError, match="SWE3_MODULE_REVIEW_CORRECTION_UNQUALIFIED"):
        runtime(lane, prior.parent, prior, "native-pilot", old)
    monkeypatch.setitem(runtime.__globals__, "qualified_capa", lambda *a: True)
    assert runtime(lane, prior.parent, prior, "native-pilot", old) == candidate
    forbidden = sealed_runtime(lane, {**original, review: b"if operation.startswith('HAL_SPI_'): pass"})
    save(binding, {**change, "source": forbidden.name})
    with pytest.raises(ValueError, match="FACTORY_MODULE_SPECIALIZATION"):
        runtime(lane, prior.parent, prior, "native-pilot", old)
    unauthorized = sealed_runtime(lane, {**original, evidence_file: b"report with resource scope", driver: b"modified code"})
    save(binding, {**change, "source": unauthorized.name})
    with pytest.raises(ValueError, match="SWE3_MODULE_REVIEW_CORRECTION_SCOPE"):
        runtime(lane, prior.parent, prior, "native-pilot", old)


def test_verification_retry_is_bound_to_the_failed_tool_artifact_and_actual_header(tmp_path):
    match = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["matches_failure"]
    root = tmp_path / "detailed-design"
    ws = tmp_path / "workspace"
    source = "software/hal/tim.h"
    target = ws / source
    target.parent.mkdir(parents=True)
    target.write_bytes(b"/* original header */")
    issue = "DEFENSIVE_C_AST_COMPILE_FAILED"
    artifact = json.dumps(
        {"path": source, "status": "BLOCKED", "issue": issue, "source_sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
    ).encode()
    digest = hashlib.sha256(artifact).hexdigest()
    raw = ws / "evidence/raw" / (digest + ".json")
    raw.parent.mkdir(parents=True)
    change = {"step": "verification", "issue": issue, "tool_evidence": {"path": source, "sha256": digest}}
    reason = f"SWE3_DEFENSIVE_C_TOOL_INCOMPLETE:{source}:{[issue]}"
    assert not match(root, change, reason)
    raw.write_bytes(artifact)
    assert match(root, change, reason)
    assert not match(root, change, "SWE3_OTHER_FAILURE")
    assert not match(root, {**change, "step": "construction"}, reason)
    target.write_bytes(b"/* changed */")
    assert not match(root, change, reason)
    target.write_bytes(b"/* original header */")
    raw.write_bytes(b"{}")
    assert not match(root, change, reason)


def test_native_failure_only_gets_a_new_order_for_its_verified_prevention(tmp_path):
    tick = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["tick"]
    lane, dep, orders = tmp_path / "qualification/test", tmp_path / "deployer", tmp_path / "lrtx/state/workorders"
    worker = lane / "worker"
    wo = "WO-TEST-PILOT"
    config = {"config/factory/peripherals/tim.yaml": b"module: TIM"}
    old_source = sealed_runtime(lane, {**config, "revision": b"previous qualified component"})
    old = {"work_order": wo, "source": old_source.name, "operations": ["A", "B"], "through": "handoff"}
    entry = "01-pilot.json"
    save(worker / "commands" / entry, old)
    save(worker / "done" / entry, {"work_order": wo, "exit": 0, "fabro_run_id": "native-pilot"})
    save(lane / "worker-status.json", {"state": "READY"})
    window = {"STOP": "test-window", "deadline": time.time() + 3600}
    save(dep / "WINDOW.json", window)
    save(dep / "state.json", {"window": window})
    rid = orders / wo / "workspace/.forge-run/fabro_run_id"
    rid.parent.mkdir(parents=True)
    rid.write_text("native-pilot")
    fb = worker / "fabro/storage/db/fabro.sqlite3"
    fb.parent.mkdir(parents=True)
    with sqlite3.connect(fb) as db:
        db.execute("CREATE TABLE runs (id TEXT, status TEXT)")
        db.execute("INSERT INTO runs VALUES ('native-pilot','failed')")
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_CORRECTION_REQUIRED"
    detail = orders / wo / "detailed-design"
    save(
        detail / "offline_gap.json",
        {
            "work_order": wo,
            "package_status": "BLOCKED",
            "step": "specification",
            "reason": "SWE3_TASK_REQUIRES_MAINTENANCE:spec-A:SWE3_USPEC_ACTOR",
        },
    )
    save(detail / "activity.json", {"task": "spec-A", "key": "trial"})
    visit = detail / "tasks/spec-A/trial.visit-3.json"
    save(visit, {"key": "trial", "attempt": 3, "result": "REVISE", "issues": ["OTHER"]})
    source = sealed_runtime(lane, {**config, "revision": b"qualified component"}).name
    fix = {
        "previous": wo,
        "previous_source": old["source"],
        "work_order": "WO-RETRY",
        "source": source,
        "step": "specification",
        "tasks": ["spec-A", "spec-B"],
        "issue": "SWE3_USPEC_ACTOR",
        "terminal_prefix": "SWE3_TASK_REQUIRES_MAINTENANCE:spec-",
        "capa_id": "LCAPA-TEST",
        "fix_revision": "revision",
        "fabro_run_id": "native-pilot",
    }
    save(lane / "qualified-corrections" / (wo + ".json"), fix)
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_CORRECTION_REQUIRED"
    save(visit, {"key": "trial", "attempt": 3, "result": "REVISE", "issues": ["SWE3_USPEC_ACTOR"]})
    cre = orders.parent / "supervisor/incidents.sqlite3"
    cre.parent.mkdir()
    with sqlite3.connect(cre) as db:
        db.execute("CREATE TABLE cre_capa (capa_id TEXT,record TEXT)")
        db.execute("CREATE TABLE cre_capa_links (capa_id TEXT,kind TEXT,ref TEXT)")
        case = {"state": "TRIAGED", "root_cause_status": "HYPOTHESIS", "prevention_test_id": None}
        db.execute("INSERT INTO cre_capa VALUES (?,?)", ("LCAPA-TEST", json.dumps(case)))
        db.executemany(
            "INSERT INTO cre_capa_links VALUES ('LCAPA-TEST',?,?)",
            [("WORK_ORDER", wo), ("FIX_REVISION", "revision"), ("QUALIFIED_RUNTIME", source)],
        )
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_CORRECTION_REQUIRED"
    with sqlite3.connect(cre) as db:
        case.update(state="EFFECTIVENESS_OBSERVING", root_cause_status="VERIFIED", prevention_test_id="prevention:fixture")
        db.execute("UPDATE cre_capa SET record=?", (json.dumps(case),))
        specialized = sealed_runtime(lane, {**config, "workflows/shared.fabro": b'prompt="Use TIM2 only"'}).name
        db.execute("INSERT INTO cre_capa_links VALUES ('LCAPA-TEST','QUALIFIED_RUNTIME',?)", (specialized,))
    save(lane / "qualified-corrections" / (wo + ".json"), {**fix, "source": specialized})
    with pytest.raises(ValueError, match="FACTORY_MODULE_SPECIALIZATION"):
        tick(lane, dep, "WO-MODULE")
    assert sorted(p.name for p in (worker / "commands").glob("*.json")) == [entry]
    save(lane / "qualified-corrections" / (wo + ".json"), fix)
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_RETRY_QUEUED"
    new = json.loads((worker / "commands/02-verified-correction.json").read_bytes())
    assert new == {**old, "source": source, "previous": wo, "work_order": "WO-RETRY"}
    assert tick(lane, dep, "WO-MODULE") == "AWAITING_FABRO_ADMISSION"
