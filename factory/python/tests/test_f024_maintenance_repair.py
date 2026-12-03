"""Offline regressions for the published Feature 024 base."""
# ruff: noqa: F811
from __future__ import annotations

import json
from pathlib import Path

import pytest
from forge_factory.afo import maintainer as M
from forge_factory.mcp import sdk
from forge_factory.mcp.servers import maintainer as mcp
from forge_factory.modelservice import maintenance
from forge_factory.reliability import observe
from forge_factory.reliability.store import CREStore
from test_afo_m5_maintainer import SIG, _case, _good_candidate, _head, factory  # noqa: F401
from test_f022_defect_mode import owner as defect_owner  # noqa: F401

FIXTURE = Path(__file__).resolve().parents[3] / "specs/024-maintenance-repair/fixtures/tim-gate-routes.json"
REQUEST = {"summary": "fix addition", "reproducer": M.CANDIDATE_TESTS + "rpr_calc.py", "symptom_signature": SIG}


def test_archived_tim_routes_keep_coarse_identity_and_distinct_cause(tmp_path):
    from forge_factory.afo.line_conductor import classify_order

    data = json.loads(FIXTURE.read_text())
    results, routed = [], []
    for gate, archived in zip(data["gate_events"], data["owner_cre_failure_observations"], strict=True):
        ws = tmp_path / gate["work_order"] / "workspace"
        run = ws / ".forge-run"
        (run / "gates").mkdir(parents=True)
        (run / "manifest.json").write_text(json.dumps({
            "work_order": gate["work_order"], "created_at": gate["at"],
            "factory_revision": gate["factory_revision"], "driver": "TIM",
        }))
        event = {**gate, "ts": gate["at"]}
        (run / "gates/gate-log.jsonl").write_text(json.dumps(event) + "\n")
        observation, = observe.from_workspace(ws)
        assert observation["fingerprint"] == archived["fingerprint"]
        assert observation["error_code"] == archived["error_code"]
        results.append((ws, observation))
        routed.append(classify_order({"ws": ws, "phase": "SWE.1", "passed": (), "package": None,
                                      "rel": "workspace", "rid": None, "tag": "TIM", "wo": gate["work_order"],
                                      "log": [{**event, "_line": 1}]}, "failed:errored", {}))
    assert [item["route"] for item in routed] == ["INSPECTOR_CHECK_RETRY_EXHAUSTED", "REWORK_BUDGET_EXHAUSTED"]
    assert routed[0]["fingerprint"] != routed[1]["fingerprint"]
    assert routed[0]["cre_fingerprint"] == routed[1]["cre_fingerprint"]
    store = CREStore(tmp_path / "cre.sqlite3")
    for ws, _ in results:
        assert observe.ingest(store, "a" * 64, [ws], incidents=False, mirror=False)["new"] == 1
        assert observe.ingest(store, "a" * 64, [ws], incidents=False, mirror=False)["new"] == 0
    scopes = [row["gate_cause"] for row in store.observations()]
    assert [(scope["reason_code"], scope["reason_refs"], scope["failed_inspections"]) for scope in scopes] == [
        ("INSPECTOR_CHECK_RETRY_EXHAUSTED", ["SWE1-02"], 1),
        ("REWORK_BUDGET_EXHAUSTED", [], 3),
    ]
    assert [scope["revision"] for scope in scopes] == [row["factory_revision"]["commit"] for row in data["gate_events"]]
    assert scopes[0]["occurrence_id"] != scopes[1]["occurrence_id"]


def test_metadata_rejection_is_durable_and_same_candidate_can_submit(factory, monkeypatch, tmp_path):
    case = _case(factory)
    _good_candidate(case)
    source = Path(case["src"])
    operation = next(op for op in mcp.OPERATIONS if op.name == "submit_candidate")
    workspace = tmp_path / "agent-workspace"
    monkeypatch.setenv("FORGE_MCP_TRUST", "env")
    monkeypatch.setenv("FORGE_ROLE", "afo-factory-maintainer")
    monkeypatch.setenv("FORGE_WORKSPACE", str(workspace))
    monkeypatch.setenv("FORGE_AFO_MAINT_CASE", str(M.case_dir(case["proposal_id"]) / "case.json"))
    repro = (source / REQUEST["reproducer"]).read_bytes()
    rejected = sdk.invoke("forge-maintainer-mcp", operation, {**REQUEST, "summary": "x" * 301})
    assert rejected["status"] == "BLOCKED"
    assert M.submission_state(case)["disposition"] == "REQUEST_REJECTED"
    assert M.submission_state(case)["field"] == "summary"
    assert M.submission_state(case)["reason"] == "LENGTH_10_TO_300"
    assert (source / REQUEST["reproducer"]).read_bytes() == repro
    assert _head(source) == case["base"]
    assert sdk.invoke("forge-maintainer-mcp", operation, REQUEST)["status"] == "PASS"
    assert M.submission_state(case)["disposition"] == "VERIFIED_RECEIPT"


@pytest.mark.parametrize("after_commit", [False, True])
def test_controller_reconciles_exact_intent_after_broker_interruption(factory, monkeypatch, after_commit):
    case = _case(factory)
    _good_candidate(case)
    source = Path(case["src"])
    original = M._git

    def fail_once(*args, **kwargs):
        if "commit" in args:
            if after_commit:
                original(*args, **kwargs)
            raise TimeoutError("broker interrupted")
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(M, "_git", fail_once)
        with pytest.raises(TimeoutError):
            M.submit(case, REQUEST["summary"], REQUEST["reproducer"], SIG)
    head_before = _head(source)
    assert M.submission_state(case)["disposition"] == "PENDING_INTENT"
    assert maintenance.process_case(case["proposal_id"], producer_quiet=False)["outcome"] == "SUBMISSION_PENDING"
    assert _head(source) == head_before
    assert M.reconcile_submission(case, producer_quiet=True)["disposition"] == "VERIFIED_RECEIPT"
    head = _head(source)
    if after_commit:
        assert head == head_before
    assert M.reconcile_submission(case, producer_quiet=True)["candidate"] == head
    assert original("rev-list", "--count", case["base"] + "..HEAD", cwd=source).strip() == "1"


def _gate_workspace(root, order, revision, *, reason="REWORK_BUDGET_EXHAUSTED", text="frozen allocation"):
    from hashlib import sha256

    ws = root / order / "workspace"
    run = ws / ".forge-run"
    (run / "gates").mkdir(parents=True)
    (ws / "inputs").mkdir()
    path = "inputs/allocation.txt"
    raw = text.encode()
    (ws / path).write_bytes(raw)
    at = "2026-11-28T12:00:00.000000Z"
    (run / "manifest.json").write_text(json.dumps({
        "work_order": order, "created_at": at, "driver": "TIM",
        "factory_revision": {"commit": revision, "basis": "recorded_at_launch"},
        "inputs": [{"path": path, "sha256": sha256(raw).hexdigest()}],
    }))
    gate = {"ts": at, "step": "route", "phase": "SWE.1", "gate": {"decision": "BLOCKED", "reason_code": reason}}
    (run / "gates/gate-log.jsonl").write_text(json.dumps(gate) + "\n")
    return ws.resolve()


@pytest.mark.parametrize("mode", ["present", "absent", "wrong_input", "no_input", "runner_error", "legacy"])
def test_effectiveness_replays_original_scope(factory, tmp_path, monkeypatch, mode):
    from hashlib import sha256

    from forge_factory.reliability import capa, policy, reproduce
    from test_afo_m5_maintainer import _commit

    baseline = _head(factory)
    (factory / "factory/python/forge_factory/calc.py").write_text(
        "MODE = " + repr("error" if mode == "runner_error" else mode) + "\n")
    successor = _commit(factory, "synthetic successor")
    reg = capa.CapaRegistry(CREStore(), policy.load())
    old = _gate_workspace(tmp_path, "WO-BASE", baseline)
    new = _gate_workspace(tmp_path, "WO-SUCCESSOR", successor, reason="INSPECTOR_CHECK_RETRY_EXHAUSTED",
                          text="changed" if mode == "wrong_input" else "frozen allocation")
    origin, = observe.from_workspace(old)
    reg.s.insert_observation(origin)
    later, = observe.from_workspace(new)
    reg.open("CAPA-T", [origin["obs_id"] if mode != "legacy" else "unbound"], [origin["fingerprint"]], "fixture")
    registry = reg.must("CAPA-T")
    monkeypatch.setattr(reg, "must", lambda _: {**registry, "state": "EFFECTIVENESS_OBSERVING", "reproducer_id": "RPR-T"})
    reg.link("CAPA-T", "FIX_REVISION", baseline)
    transitions = []
    retractions = []
    monkeypatch.setattr(reg, "retract_lessons", lambda *args: retractions.append(args))
    monkeypatch.setattr(reg, "transition", lambda _, state, *a, **k: transitions.append(state) or {"state": state})
    script = tmp_path / "independent-reproducer.py"
    script.write_text(
        'import os, sys\nfrom pathlib import Path\nfrom forge_factory.calc import MODE\n'
        'assert (Path(os.environ["FORGE_REPLAY_INPUT_ROOT"]) / "inputs/allocation.txt").read_text() == "frozen allocation"\n'
        'if MODE == "present":\n print("SYMPTOM_PRESENT:original allocation")\n sys.exit(1)\n'
        'if MODE == "error":\n sys.exit(2)\nprint("SYMPTOM_ABSENT")\n')
    manifests = {"RPR-T": {"path": str(script), "sha256": sha256(script.read_bytes()).hexdigest(),
                           "baseline_revision": baseline, "symptom_signature": "original allocation",
                           "replay_input_sha256": origin["gate_cause"]["input_sha256"]}}
    if mode == "no_input":
        (new / "inputs/allocation.txt").unlink()
    exposure, = observe.attempt_exposures([new])
    for _ in range(2 if mode != "present" else 1):
        reg.evaluate_effectiveness("CAPA-T", [exposure, exposure], [later], [later["error_code"]], [later["operation"]],
                                   replay_manifests=manifests, replay_workspaces={exposure["attempt_id"]: new},
                                   replay_repo=factory)
    assessment, = map(json.loads, reg.links("CAPA-T", "SUCCESSOR_REPLAY"))
    assert assessment["revision"] == successor
    assert assessment["verdict"] == {"present": "SYMPTOM_PRESENT", "absent": "SYMPTOM_ABSENT"}.get(mode, "INCONCLUSIVE")
    assert transitions == (["REOPENED"] if mode == "present" else [])
    assert len(retractions) == int(mode == "present")
    if mode != "present":
        counts = reg.links("CAPA-T", "EXPOSURE_COUNT")
        assert counts[-1].startswith("1/" if mode == "absent" else "0/")
    if mode in ("present", "absent"):
        assert len(reproduce.reproducer_runs(reg.s)) == 1


def test_report_joins_actual_identity_and_keeps_independent_outcomes():
    from datetime import UTC, datetime

    from forge_factory.modelservice.maintenance_report import ELIGIBLE, report

    now = datetime(2026, 11, 28, 14, tzinfo=UTC)
    a, b, c, d, imported = (char * 40 for char in "abcde")
    at = "2026-11-28T10:00:00Z"
    end = "2026-11-28T11:00:00Z"
    proposals = [{"proposal_id": pid, "candidate_commit": candidate, "outcome": ELIGIBLE}
                 for pid, candidate in (("265", a), ("275", b), ("278", c), ("local", d))]
    owner = [
        {"kind": "imported", "record_key": "265", "reason_code": "GUARDED_TOO_LARGE", "at": at},
        {"kind": "imported", "record_key": "278", "candidate": c, "commit": imported, "origin": "operator_named", "at": at},
        {"kind": "imported", "record_key": "local", "candidate": d, "commit": d, "origin": "local_model", "at": at},
        {"kind": "deploys", "commit": b, "decision": "unrelated", "at": end},
        {"kind": "deploys", "commit": imported, "decision": "pd-owner", "at": end},
        {"kind": "deploys", "commit": d, "decision": "pd-local", "at": end},
    ]
    replays = [{"proposal_id": "local", "candidate": d, "revision": d, "fix_revision": d, "run_id": "rr-local",
                "verdict": "SYMPTOM_ABSENT", "product_status": "BLOCKED", "at": end}]
    attempts = [
        {"attempt_key": "one", "work_order": "WO-TIM", "at": at},
        {"attempt_key": "one", "work_order": "WO-TIM", "ended_at": end, "result": {"outcome": "SUBMISSION_REJECTED",
         "submission": {"disposition": "REQUEST_REJECTED", "reason": "LENGTH_10_TO_300"}}},
        {"attempt_key": "two", "work_order": "WO-TIM", "ended_at": end, "gpu_seconds": 600,
         "result": {"proposal_id": "local", "candidate": d, "submission": {"disposition": "VERIFIED_RECEIPT", "at": at}}},
        {"attempt_key": "three", "work_order": "WO-NEXT", "at": end},
    ]
    initial = report(attempts, proposals, owner[:1], now=now, evidence_scope="offline")
    assert initial["owner_unknown"] == 3
    result = report(attempts, proposals, owner, replays, now=now, evidence_scope="offline")
    assert result == report(attempts * 2, proposals * 2, owner * 2, replays * 2, now=now, evidence_scope="offline")
    one, two, three, fourth = result["handoffs"]
    assert one["owner_refusals"] == ["GUARDED_TOO_LARGE"] and two["owner_disposition"] == "UNKNOWN"
    assert not two["deployment_evidence"] and three["author_origin"] == "operator_named" and three["imported_commit"] == imported
    assert fourth["successor_replays"][0]["product_status"] == "BLOCKED"
    assert result["defect_attempts"] == 3 and result["in_progress"] == 1 and result["distinct_known_work_orders"] == 2
    assert result["measured_gpu_hours"] is None and result["verified_local_fixes_per_gpu_hour"] is None
    assert result["recorded_deployments_by_origin"] == {"local_model": 1, "operator_named": 1}


def test_missing_submit_call_is_distinct_from_legacy_unknown(factory):
    case = _case(factory)
    assert M.submission_state(case)["disposition"] == "UNKNOWN"
    M.submission_event(case, "PRODUCER_FINISHED", agent_exit=0)
    result = maintenance.process_case(case["proposal_id"], producer_quiet=True)
    assert result["submission"]["disposition"] == "NO_SUBMIT_CALL"
    assert result["outcome"] == "NO_SUBMISSION"


def test_wire_validates_and_records_metadata_at_the_authorized_boundary(factory, monkeypatch, tmp_path):
    import asyncio

    case = _case(factory)
    monkeypatch.setenv("FORGE_MCP_TRUST", "env")
    monkeypatch.setenv("FORGE_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("FORGE_ROLE", "afo-factory-maintainer")
    monkeypatch.setenv("FORGE_AFO_MAINT_CASE", str(M.case_dir(case["proposal_id"]) / "case.json"))
    server = sdk.build_server("forge-maintainer-mcp", mcp.OPERATIONS)
    asyncio.run(server.call_tool("submit_candidate", {**REQUEST, "summary": "x" * 301}))
    assert M.submission_state(case)["field"] == "summary"
    asyncio.run(server.call_tool("submit_candidate", {"summary": REQUEST["summary"]}))
    assert M.submission_state(case)["field"] == "reproducer"
    assert M.submission_state(case)["reason"] == "REQUIRED"


def test_two_recovery_workers_share_one_receipt(factory, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    case = _case(factory)
    _good_candidate(case)
    with monkeypatch.context() as patch:
        def interrupt(*_args):
            raise TimeoutError("interrupt after commit")

        patch.setattr(M, "veto", interrupt)
        with pytest.raises(TimeoutError):
            M.submit(case, REQUEST["summary"], REQUEST["reproducer"], SIG)
    with ThreadPoolExecutor(max_workers=2) as pool:
        workers = [pool.submit(M.reconcile_submission, case, producer_quiet=True) for _ in range(2)]
        first, second = [worker.result() for worker in workers]
    assert first == second and first["disposition"] == "VERIFIED_RECEIPT"
    d = M.case_dir(case["proposal_id"])
    repro = d / "reproducer/reproducer.py"
    repro.chmod(0o600)
    repro.write_text("tampered")
    assert M.submission_state(case)["disposition"] == "INTEGRITY_FAILURE"


def test_legacy_submission_keeps_independent_path(factory):
    case = _case(factory)
    _good_candidate(case)
    new = M.submit(case, REQUEST["summary"], REQUEST["reproducer"], SIG)
    path = M.case_dir(case["proposal_id"])
    (path / "submission-intent.json").unlink()
    (path / "submission-receipt.json").unlink()
    assert M.submission_state(case)["disposition"] == "INTEGRITY_FAILURE"
    case.pop("submission_protocol")
    (path / "case-binding.json").unlink()
    frozen = path / "case.json"
    frozen.chmod(0o600)
    frozen.write_text(json.dumps(case))
    assert M.submission(case) == (new, None)
    assert M.submission_state(case)["disposition"] == "LEGACY_SUBMISSION"


def _diagnosis_packet(pattern):
    return {"scope": {"attempt_id": "WO-24", "order_id": "WO-24", "input_sha256": "2" * 64},
            "source": {"ref": "inputs/upstream-inputs.yaml", "sha256": "3" * 64, "excerpt": "shared RAM: 256"},
            "history": [{"finding_id": finding, "inspection_id": f"INS-{idx}", "baseline_sha256": str(idx) * 64}
                        for idx, finding in enumerate(pattern, start=1)],
            "previous_hypothesis_kind": "CHECKER_INTERPRETATION"}


@pytest.mark.parametrize(("pattern", "expected"), [("AA", "REPEATED"), ("ABA", "ALTERNATING")])
def test_optional_diagnosis_uses_one_bound_call_after_restart(tmp_path, pattern, expected):
    from forge_factory.modelservice.maintenance_diagnosis import diagnose

    calls = []
    packet = _diagnosis_packet(pattern)
    response = {"hypothesis_kind": "ALLOCATION_SCOPE", "hypothesis": "Scope belongs to both drivers.",
                "source_ref": "inputs/upstream-inputs.yaml", "check": "Compare the named allocation scopes."}

    def fake(skill, bound, timeout):
        assert "skill_version: 1.0.0" in skill
        assert bound == packet
        calls.append(timeout)
        return response

    for reason in ("REQUEST_REJECTED", "PENDING_INTENT", "TRANSPORT_FAILED"):
        assert diagnose(tmp_path, packet, enabled=True, technical_outcome=reason, remaining_s=9,
                        request=fake)["status"] == "NOT_REQUESTED"
    assert diagnose(tmp_path, None, enabled=True, technical_outcome=None, remaining_s=9,
                    request=fake)["status"] == "SOURCE_UNAVAILABLE"
    assert diagnose(tmp_path, packet, enabled=True, technical_outcome=None, remaining_s=0,
                    request=fake)["status"] == "BUDGET_EXHAUSTED"
    first = diagnose(tmp_path, packet, enabled=True, technical_outcome=None, remaining_s=9, request=fake)
    assert first["cycle"] == expected and first["status"] == "PROPOSED"
    assert first == diagnose(tmp_path, packet, enabled=True, technical_outcome=None, remaining_s=90, request=fake)
    assert calls == [9]



def test_comparison_command_preserves_other_holds_and_equal_arm_time(capsys):
    fixture = FIXTURE.with_name("synthetic-allocation-arms.json")
    assert maintenance.main(["compare-allocations", "--fixture", str(fixture), "--budget-seconds", "45"]) == 0
    comparison = json.loads(capsys.readouterr().out)
    example, unknown = comparison["results"]
    qwen, paired = (example["arms"][arm] for arm in ("qwen", "qwen_ornith"))
    assert qwen["scope_verdict"] == "SYMPTOM_PRESENT" and paired["scope_verdict"] == "SYMPTOM_ABSENT"
    assert qwen["unrelated_holds"] == paired["unrelated_holds"] and paired["full_product_gate"] == "NOT_RUN"
    assert {result["scope_verdict"] for result in unknown["arms"].values()} == {"OPEN_ENGINEERING_DECISION"}
    assert maintenance.main(["compare-allocations", "--fixture", str(fixture), "--budget-seconds", "40"]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["arms"]["qwen_ornith"]["scope_verdict"] == "BUDGET_EXHAUSTED"


def test_dispatcher_skips_exhausted_orders_and_one_worker_claims_the_window(tmp_path, factory, monkeypatch, defect_owner):
    from test_f022_defect_mode import KEY, WO, _ws

    cid = "CAPA-907"
    newer = WO + "-NEWER"
    defect_owner.open(cid, [cid], [], "independent fixture")
    defect_owner.link(cid, "FAILURE_KEY", KEY)
    defect_owner.link(cid, "WORK_ORDER", newer)
    dep = tmp_path / "deployer"
    dep.mkdir()
    (dep / "state.json").write_text(json.dumps({"live": {"commit": _head(factory)}}))
    sealed = {"work_order": newer, "started": "202611260000", "ended": "202611260100", "result": {"agent_exit": 0}}
    # An earlier CAPA identity for the same sealed order still debits the same allowance.
    (dep / "maintenance-attempts.json").write_text(json.dumps({"defect:CAPA-907": sealed, "defect:CAPA-903": sealed}))
    _ws(tmp_path)
    plan = maintenance.defect_plan(deployer=dep, owner_cre=defect_owner.s.path, workorders=tmp_path / "workorders",
                                   git=lambda *args: _head(factory), tier_active=lambda: False)
    assert plan["capa"]["work_order"] == WO
    monkeypatch.setattr(maintenance, "defect_plan", lambda **kw: plan)
    checks = []

    def fake_window(_minutes, execute):
        assert not execute
        checks.append(maintenance.defect(execute=True, deployer=dep, window=lambda *_: pytest.fail("duplicate window")))
        return {"checks": {"lane_idle": False}}

    assert maintenance.defect(execute=True, deployer=dep, window=fake_window)["skip"] == "LANE_NOT_IDLE"
    assert checks == [{"skip": "ATTEMPT_IN_PROGRESS"}]


def test_opt_in_uses_qwen_and_recovery_reuses_case_without_model(factory, tmp_path, monkeypatch, defect_owner):
    from forge_factory.afo.queue import Store
    from test_f022_defect_mode import WO, _ws
    from test_f022_maintenance_on_tier import FakeLane, _ctx

    # The offline fake receives a packet through the same window entry point as the production adapter.
    ev = maintenance.defect_evidence(maintenance.defect_capa(defect_owner), _ws(tmp_path))
    packet = _diagnosis_packet("ABA")
    packet["scope"]["attempt_id"] = WO
    ev["engineering_diagnosis"] = packet
    evidence = tmp_path / "run-evidence.json"
    evidence.write_text(json.dumps(ev))
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({
        "mode": "defect", "capa_id": "CAPA-904", "work_order": WO, "base": _head(factory), "repo": str(factory),
        "owner_cre": str(defect_owner.s.path), "state_dir": str(tmp_path / "state"), "run_evidence": str(evidence),
        "pid": "mnt-feature-024-fixture", "alternate_diagnosis": True, "drill": True,
    }))
    calls = []
    def fake_model(skill, incoming, timeout):
        assert packet == incoming
        calls.append(("ornith", timeout))
        return {"hypothesis_kind": "ALLOCATION_SCOPE", "hypothesis": "The limit applies to the shared allocation.",
                "source_ref": packet["source"]["ref"], "check": "Compare the allocation targets by source identifier."}

    from forge_factory.reliability import reproduce

    def verifier(candidate, baseline, store, policy, **options):
        manifests, issues = reproduce.load_manifest(options["staged_manifest"])
        assert not issues
        rid, = options["reproducers"]
        with reproduce.WorktreePool(factory) as pool:
            before = reproduce.run(store, policy, rid, baseline, "BASELINE", pool, manifests)
            after = reproduce.run(store, policy, rid, candidate, "CANDIDATE", pool, manifests)
            prevention = reproduce.run(store, policy, rid, candidate, "REGRESSION", pool, manifests)
        assert reproduce.causal_verdict(before, after)[0]
        assert prevention["verdict"] == "SYMPTOM_ABSENT"
        calls.append(("independent", None))
        return {"decision": "ELIGIBLE_FOR_OFFLINE_REVIEW", "decision_id": "pd-drill", "allowed_auto_deployment": False}

    evaluate = M.evaluate
    monkeypatch.setattr(M, "evaluate", lambda case, sub, store, policy, evaluator=None:
                        evaluate(case, sub, store, policy, evaluator=verifier))
    lane = FakeLane()
    out = maintenance.maintenance(_ctx(), spec_path=str(spec), runner=lane, diagnose_request=fake_model)
    assert out["outcome"] == "ELIGIBLE_FOR_OFFLINE_REVIEW" and out["diagnosis_status"] == "PROPOSED"
    assert lane.argv[lane.argv.index("--model") + 1] == maintenance.DEFAULT_MODEL
    assert "qwen" in maintenance.DEFAULT_MODEL.lower()
    path = M.case_dir(out["proposal_id"]) / "alternative-diagnosis.json"
    assert json.loads(path.read_text())["diagnosis"]["hypothesis"]["hypothesis_kind"] == "ALLOCATION_SCOPE"
    retry = FakeLane()
    resumed = maintenance.maintenance(_ctx(), spec_path=str(spec), runner=retry,
                                     diagnose_request=lambda *_: pytest.fail("second model call"))
    assert resumed["administrative_recovery"] and retry.argv is None
    assert resumed["candidate"] == out["candidate"] and [model for model, _ in calls] == ["ornith", "independent"]
    assert len(Store().proposal_history(out["proposal_id"])) == 1


def test_dispatch_restart_recovers_a_finished_producer_without_opening_a_window(factory, tmp_path, monkeypatch):
    from forge_factory.common import state_dir

    cid = "CAPA-908"
    order = "WO-F024-RESTART"
    case = M.prepare("mnt-f024-restart", _head(factory), {"capa_id": cid, "order_id": order}, factory)
    _good_candidate(case)
    with monkeypatch.context() as patch:
        def interrupted(*_args):
            raise TimeoutError("broker interrupted after commit")

        patch.setattr(M, "veto", interrupted)
        with pytest.raises(TimeoutError):
            M.submit(case, REQUEST["summary"], REQUEST["reproducer"], SIG)
    M.submission_event(case, "PRODUCER_FINISHED", agent_exit=0)
    dep = tmp_path / "deployer"
    dep.mkdir()
    ledger = dep / "maintenance-attempts.json"
    key = f"defect:{cid}"
    ledger.write_text(json.dumps({key: {"proposal_id": case["proposal_id"], "capa_id": cid, "work_order": order,
                                        "base": case["base"], "started": "202611281500"}}))
    monkeypatch.setattr(maintenance, "LSTATE", state_dir())
    monkeypatch.setattr(maintenance, "_tier_active", lambda: False)
    monkeypatch.setattr(M, "evaluate", lambda *a, **kw: {"decision": "ELIGIBLE_FOR_OFFLINE_REVIEW",
                        "decision_id": "pd-drill", "allowed_auto_deployment": False})
    result = maintenance.defect(execute=True, deployer=dep, window=lambda *_: pytest.fail("extra window"))
    assert result["administrative_recovery"] and result["submission"]["disposition"] == "VERIFIED_RECEIPT"
    assert result["outcome"] == "ELIGIBLE_FOR_OFFLINE_REVIEW" and result["candidate"] == _head(Path(case["src"]))
    assert json.loads(ledger.read_text())[key]["ended"]


def test_missing_or_unavailable_model_preserves_single_model_path(tmp_path):
    import httpx
    from forge_factory.modelservice.maintenance_diagnosis import diagnose

    packet = _diagnosis_packet("AA")
    attempts = []

    def unavailable(*_arguments):
        attempts.append("call")
        raise httpx.ConnectError("fixture")

    assert diagnose(tmp_path, packet, enabled=True, technical_outcome=None, remaining_s=20,
                    request=unavailable)["status"] == "MODEL_UNAVAILABLE"
    assert diagnose(tmp_path, packet, enabled=True, technical_outcome=None, remaining_s=20,
                    request=unavailable)["status"] == "MODEL_UNAVAILABLE"
    assert attempts == ["call"]


def test_genuine_pre_receipt_broker_output(factory):
    import subprocess
    from types import ModuleType

    source = "c5a88d328329cf41dad7a5102a2b8b8ee62f4981:factory/python/forge_factory/afo/maintainer.py"
    tool = subprocess.run(["git", "show", source], cwd=FIXTURE.parents[3], capture_output=True)
    if tool.returncode:
        pytest.skip("cached pre-receipt broker revision is unavailable")
    historical = ModuleType("forge_factory.afo._historical_maintainer")
    historical.__package__ = "forge_factory.afo"
    exec(compile(tool.stdout, source, "exec"), historical.__dict__)
    case = historical.prepare("mnt-genuine-legacy", _head(factory), {"order_id": "WO-LEGACY"}, factory)
    _good_candidate(case)
    submitted = historical.submit(case, REQUEST["summary"], REQUEST["reproducer"], SIG)
    assert M.submission(case) == (submitted, None)
    assert M.submission_state(case)["disposition"] == "LEGACY_SUBMISSION"


def test_retained_source_is_reused_only_on_same_frozen_inputs(factory):
    incident = {"order_id": "WO-RETAINED"}
    evidence = {"allocation_input": "same approved scope",
                "verified_input_binding": {"attempt_id": incident["order_id"], "input_sha256": "a" * 64}}
    prior = M.prepare("mnt-checkpoint-old", _head(factory), incident, factory, run_evidence=evidence)
    _good_candidate(prior)
    M.submission_event(prior, "PRODUCER_FINISHED", agent_exit=124)
    result = maintenance.process_case(prior["proposal_id"], producer_quiet=True)
    assert result["submission"]["checkpoint_retained"]
    changed = M.prepare("mnt-checkpoint-new-input", _head(factory), incident, factory,
                        run_evidence={"allocation_input": "changed scope"})
    assert M.seed_retained_checkpoint(changed, prior["proposal_id"])["status"] == "CHECKPOINT_SCOPE_CHANGED"
    assert not (Path(changed["src"]) / REQUEST["reproducer"]).exists()
    target = M.prepare("mnt-checkpoint-reused", _head(factory), incident, factory, run_evidence=evidence)
    checkpoint = M.seed_retained_checkpoint(target, prior["proposal_id"])
    assert checkpoint["status"] == "CHECKPOINT_REUSED"
    assert (Path(target["src"]) / REQUEST["reproducer"]).read_bytes() == (Path(prior["src"]) / REQUEST["reproducer"]).read_bytes()
    assert _head(Path(target["src"])) == target["base"]
    assert M.submission_state(target)["disposition"] == "UNKNOWN"
    assert M.submit(target, REQUEST["summary"], REQUEST["reproducer"], SIG)["candidate"] != target["base"]
