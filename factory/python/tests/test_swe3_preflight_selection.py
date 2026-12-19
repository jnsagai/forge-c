import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from forge_factory.afo.durable import Refused
from forge_factory.common import REPO_ROOT, sha256_file
from forge_factory.lrtx import (
    swe3_order, swe3_phase, swe3_preflight_cohort as cohort, swe3_preflight_progress as progress,
    swe3_preflight_selection as selection, swe3_preflight_service as service, swe3_tasks as tasks,
)

from test_swe3_preflight_cohort import create_case
from test_swe3_preflight_execution import _settle


@pytest.fixture
def managed_selection(create_case):
    try:
        service.manager.manager_identity()
    except (OSError, Refused, subprocess.SubprocessError):
        pytest.skip("Requires an isolated systemd user manager")
    from swe3_cpu_preflight import design

    def prepare(*, checks=3, attempts=3, cycle=1, render_archive=None, toolchain_jar=None):
        canonical_jar = design.plantuml_jar()
        launcher = shutil.which("java")
        assert canonical_jar is not None and launcher is not None
        jar = shutil.copyfile(canonical_jar, toolchain_jar) if toolchain_jar else canonical_jar
        java, jar = Path(launcher).resolve(strict=True), Path(jar).resolve(strict=True)
        case = create_case(native=True, render_archive=render_archive, resources={"cpu_ids": [min(os.sched_getaffinity(0))],
                           "memory_max_mib": 512}, toolchain={"java": str(java), "java_sha256": sha256_file(java),
                           "jar": str(jar), "jar_sha256": sha256_file(jar)}, retained_bytes=290_000,
                           attempts=attempts, checks=checks, elapsed_ms=18000 * attempts, cycle_checks=cycle)
        cohort.enroll_cohort(case.detail, case.output, case.authority)
        cases.append(case)
        return case

    cases = []
    try:
        yield prepare
    finally:
        for case in cases:
            state = tasks.read(case.root / cohort.STATE)
            intents = [item["intent"] for item in state["settled"]]
            if state["open_attempt"] is not None:
                intents.append(state["open_attempt"])
            for intent in intents:
                subprocess.run(["systemctl", "--user", "stop", intent["unit"]], capture_output=True, timeout=5)
                subprocess.run(["systemctl", "--user", "reset-failed", intent["unit"]], capture_output=True, timeout=5)


def _arguments(case):
    return case.detail, case.output, case.authority


def _completed(case):
    assert service.start_gated(*_arguments(case), lifetime_ms=18000)["status"] == "BOUND"
    assert _settle(case)["settlement"]["status"] == "PASS"
    latest = tasks.read(case.root / cohort.STATE)["settled"][-1]
    return tasks.read(case.root / cohort.control_name(latest["intent"], cohort.RESULT))


def _project(case, candidate=None):
    order = swe3_order.load_order(case.detail)
    unit = order["units"][0]
    operation = unit["operations"][0]["operation"]
    receipt = swe3_phase.checkpoint(case.detail, order, f"{unit['id']}-{operation}", "operation-specifications")
    candidate = candidate or progress.candidate(case.detail, unit["id"], operation, receipt)
    with progress.stage_scope(case.detail, True, None):
        swe3_phase.publish(case.detail, "specification", "RUNNING", 1, 5, unit=unit["id"], operation=operation,
                           cpu_candidate=candidate)
    return (tasks.read(case.detail / progress.STATUS).get("cpu_preflight"),
            tasks.read(case.detail / progress.HISTORY)["specification"].get("cpu_preflight"))


def test_new_cached_selection_preserves_the_attached_ordinal_until_explicit_attach(managed_selection):
    case = managed_selection()
    first = _completed(case)
    first_receipt = selection.select_gated(*_arguments(case), 1, first["evidence_sha256"])
    assert selection.select_gated(*_arguments(case), 1, first["evidence_sha256"]) == first_receipt
    progress.change_reader(case.detail, case.output, "attach", first["evidence_sha256"])
    second = _completed(case)
    assert second["cached"] == 1 and second["evidence_sha256"] == first["evidence_sha256"]
    second_receipt = selection.select_gated(*_arguments(case), 2, second["evidence_sha256"])
    assert second_receipt["selection"]["pointer"]["attempt"] != first_receipt["selection"]["pointer"]["attempt"]
    assert tasks.read(case.detail / progress.STATE)["pointer"] == first_receipt["selection"]
    expected = {"report_sha256": first["evidence_sha256"], "operations": 1, "findings": 0}
    assert _project(case) == (expected, expected)
    progress.change_reader(case.detail, case.output, "attach", second["evidence_sha256"])
    assert tasks.read(case.detail / progress.STATE)["pointer"] == second_receipt["selection"]
    with pytest.raises(Refused, match="SELECTION_SUPERSEDED"):
        selection.select_gated(*_arguments(case), 1, first["evidence_sha256"])
    assert not list(case.output.rglob("latest.json"))


def test_attach_syncs_rename_visible_selection_before_advancing_generation(managed_selection, monkeypatch):
    case = managed_selection()
    result = _completed(case)
    digest = result["evidence_sha256"]
    real_sync = cohort._sync
    target = case.root / "attempt-1-managed-selected.json"
    with progress._directory(case.root) as fd:
        root = progress._directory_identity(fd)

    def uncertain(fd):
        info = os.fstat(fd)
        if [info.st_dev, info.st_ino] == root and target.exists():
            raise Refused("PREFLIGHT_COHORT_COMMIT_UNCERTAIN")
        real_sync(fd)

    with monkeypatch.context() as hooks:
        hooks.setattr(cohort, "_sync", uncertain)
        with pytest.raises(Refused, match="COMMIT_UNCERTAIN"):
            selection.select_gated(*_arguments(case), 1, digest)
        assert target.is_file()
        with pytest.raises(Refused, match="COMMIT_UNCERTAIN"):
            progress.change_reader(case.detail, case.output, "attach", digest)
        assert not (case.detail / progress.STATE).exists()
    assert progress.change_reader(case.detail, case.output, "attach", digest)["generation"] == 1
    assert tasks.read(case.detail / progress.STATE)["pointer"] == tasks.read(target)


def test_revocation_and_busy_operations_clear_both_views_without_new_selection(managed_selection):
    case = managed_selection()
    report = _completed(case)
    digest = report["evidence_sha256"]
    selection.select_gated(*_arguments(case), 1, digest)
    attached = progress.change_reader(case.detail, case.output, "attach", digest)
    expected = {"report_sha256": digest, "operations": 1, "findings": 0}
    assert _project(case) == (expected, expected)
    with case.intent.lock():
        assert _project(case) == (None, None)
    assert _project(case) == (expected, expected)
    revoked = case.authority.directory / "revoked.txt"
    revoked.write_text(case.authority.grant_id + "\n")
    revoked.chmod(0o600)
    with pytest.raises(Refused, match="AFO_POLICY_CHANGED"):
        progress.change_reader(case.detail, case.output, "attach", digest)
    assert service.settle_gated(case.detail, case.output)["status"] == "SETTLED"
    reader = tasks.read(case.detail / progress.STATE)
    assert not reader["enabled"] and reader["generation"] == attached["generation"] + 1
    assert "cpu_preflight" not in tasks.read(case.detail / progress.STATUS)
    assert "cpu_preflight" not in tasks.read(case.detail / progress.HISTORY)["specification"]
    assert (case.root / "attempt-1-managed-selected.json").is_file()


def test_detach_fences_live_attempt_without_invalidating_earlier_eligibility(managed_selection):
    case = managed_selection()
    report = _completed(case)
    digest = report["evidence_sha256"]
    chosen = selection.select_gated(*_arguments(case), 1, digest)
    assert service.start_gated(*_arguments(case), lifetime_ms=18000)["status"] == "BOUND"
    assert progress.change_reader(case.detail, case.output, "detach")["generation"] == 1
    outcome = _settle(case)["settlement"]["status"]
    assert outcome in {"PASS", "INTERRUPTED"}
    with pytest.raises(Refused, match="SELECTION_GENERATION_CHANGED|SELECTION_INCOMPLETE|SELECTION_PROOF_INVALID"):
        selection.select_gated(*_arguments(case), 2, digest)
    assert not (case.root / "attempt-2-managed-selected.json").exists()
    assert progress.change_reader(case.detail, case.output, "attach", digest)["generation"] == 2
    assert tasks.read(case.detail / progress.STATE)["pointer"] == chosen["selection"]


def test_busy_native_fence_and_new_checkpoint_cannot_select_or_attach_stale_snapshot(managed_selection):
    case = managed_selection()
    digest = _completed(case)["evidence_sha256"]
    with progress._native(case.detail) as native, native.lock("acceptance.lock", single_link=True):
        assert selection.select_gated(*_arguments(case), 1, digest) == {
            "status": "UNRESOLVED", "reason": "PREFLIGHT_SELECTION_NATIVE_BUSY",
        }
    selection.select_gated(*_arguments(case), 1, digest)
    with progress._native(case.detail) as native, native.lock("acceptance.lock", single_link=True):
        with pytest.raises(Refused, match="CUSTODY_INVALID"):
            progress.change_reader(case.detail, case.output, "attach", digest)
        assert not (case.detail / progress.STATE).exists()
    progress.change_reader(case.detail, case.output, "attach", digest)
    archive = Path(os.environ["FORGE_HET_NATIVE_REVIEW_FIXTURE"])
    order, original = swe3_order.load_order(case.detail), swe3_order.load_order(archive)
    unit = order["units"][0]
    operation = unit["operations"][1]["operation"]
    scope = f"{unit['id']}-{operation}"
    receipt = swe3_phase.checkpoint(archive, original, scope, "operation-specifications")
    with progress.stage_scope(case.detail, True, None):
        swe3_phase.checkpoint(case.detail, order, scope, "operation-specifications", lambda: receipt)
    assert _project(case) == (None, None)
    with pytest.raises(Refused, match="SELECTION_INPUT_CHANGED"):
        progress.change_reader(case.detail, case.output, "attach", digest)


def test_unknown_worker_never_falls_back_to_ordinary_pointer_and_detach_still_succeeds(managed_selection):
    from forge_factory.lrtx import heterogeneous_preflight

    case = managed_selection()
    report = _completed(case)
    digest = report["evidence_sha256"]
    selection.select_gated(*_arguments(case), 1, digest)
    with pytest.raises(heterogeneous_preflight.ManagedOutput):
        heterogeneous_preflight.read_selection(case.output, swe3_order.load_order(case.detail)["order_sha256"])
    progress.change_reader(case.detail, case.output, "attach", digest)
    assert all(_project(case))
    moved = case.root.with_name("retired-fixture-worker")
    case.root.rename(moved)
    try:
        with pytest.raises((OSError, progress.Unavailable)):
            progress.change_reader(case.detail, case.output, "attach", digest)
        assert progress.change_reader(case.detail, case.output, "detach")["generation"] == 2
        assert _project(case) == (None, None)
    finally:
        moved.rename(case.root)


def test_guard_expiry_at_final_commit_leaves_unselectable_stage(managed_selection, monkeypatch):
    case = managed_selection()
    digest = _completed(case)["evidence_sha256"]
    check_clock = selection.deadline.time.clock_gettime_ns
    stage = case.root / ".attempt-1-managed-selected.json.stage"

    def clock_after_file_sync(clock):
        if stage.exists() and clock == selection.deadline.CLOCKS["realtime"][0]:
            return check_clock(clock) + 60_000_000_000
        return check_clock(clock)

    with monkeypatch.context() as hooks:
        hooks.setattr(selection.deadline.time, "clock_gettime_ns", clock_after_file_sync)
        with pytest.raises(Refused, match="DEADLINE_GUARD_EXPIRED"):
            selection.select_gated(*_arguments(case), 1, digest)
    assert stage.is_file()
    with pytest.raises(Refused, match="SELECTION_UNAVAILABLE"):
        progress.change_reader(case.detail, case.output, "attach", digest)
    assert stage.is_file()
    assert service.settle_gated(case.detail, case.output)["status"] == "SETTLED"
    assert stage.is_file()
    assert selection.select_gated(*_arguments(case), 1, digest)["status"] == "SELECTED"
    assert not stage.exists()


def test_replaced_operations_lock_cannot_select_or_attach_under_the_same_signed_authority(managed_selection):
    case = managed_selection()
    digest = _completed(case)["evidence_sha256"]
    lock = case.authority.directory / "operations.lock"
    original = lock.with_suffix(".fixture-original")
    with case.intent.lock():
        lock.rename(original)
        lock.touch(mode=0o600)
        try:
            with pytest.raises(Refused, match="SELECTION_OPERATIONS_LOCK_CHANGED"):
                selection.select_gated(*_arguments(case), 1, digest)
            assert not (case.root / "attempt-1-managed-selected.json").exists()
        finally:
            original.replace(lock)
    selection.select_gated(*_arguments(case), 1, digest)
    with case.intent.lock():
        lock.rename(original)
        lock.touch(mode=0o600)
        try:
            with pytest.raises(Refused, match="SELECTION_OPERATIONS_LOCK_CHANGED"):
                progress.change_reader(case.detail, case.output, "attach", digest)
            assert not (case.detail / progress.STATE).exists()
        finally:
            original.replace(lock)


@pytest.mark.parametrize("change", ["epoch", "expiry", "reordered_checkpoints"])
def test_advisory_projection_drops_attachment_when_live_scope_changes(managed_selection, monkeypatch, change):
    from forge_factory.lrtx import heterogeneous_preflight as evidence

    case = managed_selection(checks=2, cycle=2)
    archive = Path(os.environ["FORGE_HET_NATIVE_REVIEW_FIXTURE"])
    order, original = swe3_order.load_order(case.detail), swe3_order.load_order(archive)
    unit = order["units"][0]
    scope = f"{unit['id']}-{unit['operations'][1]['operation']}"
    receipt = swe3_phase.checkpoint(archive, original, scope, "operation-specifications")
    swe3_phase.checkpoint(case.detail, order, scope, "operation-specifications", lambda: receipt)
    digest = _completed(case)["evidence_sha256"]
    selection.select_gated(*_arguments(case), 1, digest)
    progress.change_reader(case.detail, case.output, "attach", digest)
    assert all(_project(case))

    if change == "epoch":
        case.intent.set("STOPPED", actor="fixture-owner", reason="exercise selection fence")
    elif change == "expiry":
        validated_inputs = False
        current_inputs = selection._current_inputs

        def verify_then_expire(*args):
            nonlocal validated_inputs
            current_inputs(*args)
            validated_inputs = True

        class ExpiredClock(datetime):
            @classmethod
            def now(cls, tz=None):
                now = datetime.now(tz)
                return now + timedelta(minutes=10) if validated_inputs else now

        monkeypatch.setattr(selection, "_current_inputs", verify_then_expire)
        monkeypatch.setattr(selection, "datetime", ExpiredClock)
    else:
        checkpoints = evidence.checkpoints
        monkeypatch.setattr(evidence, "checkpoints", lambda detail, bound: reversed(list(checkpoints(detail, bound))))
    assert _project(case) == (None, None)


def test_native_stage_environment_attaches_without_importing_the_worker_cli(managed_selection):
    case = managed_selection()
    assert service.start_gated(*_arguments(case), lifetime_ms=18000)["status"] == "BOUND"

    def native_process(program, *paths):
        return subprocess.run([sys.executable, "-B", "-c", program, *map(str, paths)],
                              cwd=case.detail.parent / "workspace", timeout=20, check=True, text=True, capture_output=True,
                              env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "factory/python"),
                                   "FORGE_REPO_ROOT": str(REPO_ROOT)})

    settle_program = """
from importlib.util import find_spec
from pathlib import Path
import json
import sys
import time
from forge_factory.lrtx import swe3_preflight_service as service

assert find_spec('swe3_cpu_preflight') is None
detail, output = map(Path, sys.argv[1:])
deadline = time.monotonic() + 15
while time.monotonic() < deadline:
    result = service.settle_gated(detail, output)
    if result['status'] == 'SETTLED':
        print(json.dumps(result['settlement']))
        break
    time.sleep(.075)
else:
    raise RuntimeError('Private worker did not settle')
"""
    assert json.loads(native_process(settle_program, case.detail, case.output).stdout)["status"] == "PASS"
    intent = tasks.read(case.root / cohort.STATE)["settled"][0]["intent"]
    digest = tasks.read(case.root / cohort.control_name(intent, cohort.RESULT))["evidence_sha256"]
    selection.select_gated(*_arguments(case), 1, digest)
    progress.change_reader(case.detail, case.output, "attach", digest)
    program = """
from importlib.util import find_spec
from pathlib import Path
import json
import sys
from forge_factory.lrtx import swe3_order, swe3_phase, swe3_preflight_progress as progress, swe3_tasks as tasks

assert find_spec('swe3_cpu_preflight') is None
detail = Path(sys.argv[1])
order = swe3_order.load_order(detail)
unit = order['units'][0]
operation = unit['operations'][0]['operation']
receipt = swe3_phase.checkpoint(detail, order, f\"{unit['id']}-{operation}\", 'operation-specifications')
with progress.stage_scope(detail, True, None):
    candidate = progress.candidate(detail, unit['id'], operation, receipt)
    swe3_phase.publish(detail, 'specification', 'RUNNING', 1, 5,
                       unit=unit['id'], operation=operation, cpu_candidate=candidate)
print(json.dumps([tasks.read(detail / progress.STATUS)['cpu_preflight'],
                  tasks.read(detail / progress.HISTORY)['specification']['cpu_preflight']]))
"""
    launched = native_process(program, case.detail)
    assert json.loads(launched.stdout) == [{"report_sha256": digest, "operations": 1, "findings": 0}] * 2


def test_no_diagram_attachment_suppresses_changed_nonregular_toolchain(managed_selection, tmp_path):
    jar = tmp_path / "private-toolchain.jar"
    case = managed_selection(toolchain_jar=jar)
    digest = _completed(case)["evidence_sha256"]
    selection.select_gated(*_arguments(case), 1, digest)
    progress.change_reader(case.detail, case.output, "attach", digest)
    assert all(_project(case))
    jar.unlink()
    os.mkfifo(jar, mode=0o600)
    with pytest.raises(Refused, match="EXECUTION_TOOLCHAIN_CHANGED"):
        progress.change_reader(case.detail, case.output, "attach", digest)
    assert _project(case) == (None, None)
    (case.detail / progress.STATE).write_text("corrupt reader state\n")
    assert service.settle_gated(case.detail, case.output)["status"] == "SETTLED"


def test_new_selection_refuses_malformed_predecessor(managed_selection):
    case = managed_selection()
    digest = _completed(case)["evidence_sha256"]
    selection.select_gated(*_arguments(case), 1, digest)
    _completed(case)
    selected = case.root / "attempt-1-managed-selected.json"
    selected.write_bytes(cohort._encode({"schema": selection.SCHEMA, "ordinal": 1}))
    with pytest.raises(Refused, match="SELECTION_RECORD_INVALID"):
        selection.select_gated(*_arguments(case), 2, digest)
    assert not (case.root / "attempt-2-managed-selected.json").exists()


@pytest.mark.parametrize("corruption", ["boolean_exit", "witness_counts"])
def test_settled_receipt_must_keep_typed_exit_and_exact_attempt_witness(managed_selection, corruption):
    case = managed_selection()
    result = _completed(case)
    state_path = case.root / cohort.STATE
    state = tasks.read(state_path)
    row = state["settled"][0]
    intent = row["intent"]
    settlement_path = case.root / cohort.control_name(intent, cohort.SETTLEMENT)
    settlement = tasks.read(settlement_path)

    def reseal(path, document):
        path.write_bytes(cohort._encode({key: value for key, value in document.items() if key != "sha256"}))
        return tasks.read(path)["sha256"]

    if corruption == "boolean_exit":
        settlement["terminal"]["exit_code"] = True
    else:
        result["cached"] = 1
        settlement["managed_result_sha256"] = reseal(case.root / cohort.control_name(intent, cohort.RESULT), result)
    row["settlement_sha256"] = reseal(settlement_path, settlement)
    reseal(state_path, state)
    with pytest.raises(Refused, match="SELECTION_PROOF_INVALID"):
        selection.select_gated(*_arguments(case), 1, result["evidence_sha256"])
    assert not (case.root / "attempt-1-managed-selected.json").exists()


@pytest.mark.parametrize("change", ["worker_lock", "revocation"])
def test_projection_rechecks_custody_and_authority_after_input_validation(managed_selection, monkeypatch, change):
    case = managed_selection()
    digest = _completed(case)["evidence_sha256"]
    selection.select_gated(*_arguments(case), 1, digest)
    progress.change_reader(case.detail, case.output, "attach", digest)
    assert all(_project(case))
    current_inputs = selection._current_inputs

    def verify_then_change(*args):
        current_inputs(*args)
        if change == "worker_lock":
            path = case.root / "worker.lock"
            path.rename(case.root / "worker-lock.fixture-original")
            path.touch(mode=0o600)
        else:
            revoked = case.authority.directory / "revoked.txt"
            revoked.write_text(case.authority.grant_id + "\n")
            revoked.chmod(0o600)

    monkeypatch.setattr(selection, "_current_inputs", verify_then_change)
    assert _project(case) == (None, None)
