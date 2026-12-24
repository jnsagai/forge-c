"""Owner polling retries a partially committed advisory detach using the existing native locks."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from forge_factory.afo.durable import Refused
from forge_factory.lrtx import (
    heterogeneous_preflight as evidence, swe3_preflight_execution as execution,
    swe3_preflight_progress as progress, swe3_preflight_selection as selection,
    swe3_preflight_service as service,
)


@pytest.fixture
def advisory_order(tmp_path, monkeypatch):
    parent = tmp_path / "private"
    orders = parent / "orders"
    detail = orders / "WO-FIXTURE" / "detailed-design"
    worker = parent / (evidence.MANAGED_ROOT_PREFIX + "1" * 32)
    output = worker / "preflight"
    for directory in (parent, orders, detail.parent, detail, worker, output):
        directory.mkdir(mode=0o700)
    order = {"schema": "forge-c/swe3-grouped-order/1", "work_order": detail.parent.name,
             "preflight": progress.prepare_binding(detail, worker)}
    order["order_sha256"] = evidence.identity(order)
    with progress._directory(detail) as directory:
        progress._save(directory, "order.json", order)
    status = {"stage": "specification", "state": "RUNNING", "completed": 1,
              "cpu_preflight": {"report_sha256": "a" * 64, "operations": 1, "findings": 0}}
    history = {"specification": dict(status), "intake": {"stage": "intake", "state": "PASS"}}
    with progress._native(detail) as native, native.lock():
        reader = progress._save_reader(native, native.reader(), {"fixture_pointer": True})
        native.save(progress.STATUS, status)
        native.save(progress.HISTORY, history)
    settled = {"status": "SETTLED", "settlement": {"status": "PASS", "sha256": "b" * 64}}
    monkeypatch.setattr(execution, "settle", lambda *_: settled)
    return SimpleNamespace(detail=detail, output=output, generation=reader["generation"],
                           settled=settled, status=status, history=history)


def observe(case):
    with progress._native(case.detail) as native, native.lock():
        return native.reader(), native.read(progress.STATUS), native.read(progress.HISTORY)


@contextmanager
def refused_attachment(*_):
    raise Refused("PREFLIGHT_SELECTION_AUTHORITY_CHANGED")
    yield


@pytest.mark.parametrize("failed_file", [progress.STATUS, progress.HISTORY])
def test_interrupted_detach_is_reconciled_without_another_generation(advisory_order, monkeypatch, failed_file):
    case = advisory_order
    monkeypatch.setattr(selection, "presenting", refused_attachment)
    original_save = progress.Progress.save

    def fail_once(native, name, value):
        if name == failed_file:
            raise OSError("injected publication failure")
        original_save(native, name, value)

    with monkeypatch.context() as fault:
        fault.setattr(progress.Progress, "save", fail_once)
        result = service.settle_gated(case.detail, case.output)
    assert result == {**case.settled, "advisory_cleanup": {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_CLEANUP_UNPROVEN"}}
    reader, status, history = observe(case)
    assert not reader["enabled"] and reader["generation"] == case.generation + 1
    assert "cpu_preflight" in history["specification"]
    if failed_file == progress.STATUS:
        assert "cpu_preflight" in status
    else:
        assert "cpu_preflight" not in status
    result = service.settle_gated(case.detail, case.output)
    assert result == {**case.settled, "advisory_cleanup": {"status": "CLEARED", "generation": reader["generation"]}}
    assert observe(case) == (reader, {key: value for key, value in case.status.items() if key != "cpu_preflight"},
                             {"specification": {key: value for key, value in case.status.items() if key != "cpu_preflight"},
                              "intake": case.history["intake"]})
    assert service.settle_gated(case.detail, case.output) == result
    assert observe(case)[0] == reader


def test_busy_operations_keeps_active_reader_and_explicit_pending_outcome(advisory_order, monkeypatch):
    case = advisory_order

    @contextmanager
    def busy(*_):
        raise Refused("OPERATIONS_INTENT_BUSY")
        yield

    monkeypatch.setattr(selection, "presenting", busy)
    before = observe(case)
    assert service.settle_gated(case.detail, case.output) == {
        **case.settled, "advisory_cleanup": {"status": "UNRESOLVED", "reason": "OPERATIONS_INTENT_BUSY"}}
    assert observe(case) == before


def test_invalid_reader_preserves_surfaces_and_reports_unresolved(advisory_order):
    case = advisory_order
    with progress._directory(case.detail) as directory:
        progress._save(directory, progress.STATE, {"schema": "bad"})
    outcome = service.settle_gated(case.detail, case.output)
    assert outcome == {**case.settled, "advisory_cleanup": {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_READER_INVALID"}}
    with progress._native(case.detail) as native, native.lock():
        assert native.read(progress.STATUS) == case.status
        assert native.read(progress.HISTORY) == case.history
        assert native.read(progress.STATE) == {"schema": "bad"}


def test_missing_worker_custody_still_detaches_and_clears_history(advisory_order):
    case = advisory_order
    case.output.rmdir()
    case.output.parent.rmdir()
    (case.detail / progress.STATUS).unlink()
    assert service.settle_gated(case.detail, case.output) == {
        **case.settled, "advisory_cleanup": {"status": "CLEARED", "generation": case.generation + 1}}
    reader, status, history = observe(case)
    assert not reader["enabled"] and status is None
    assert "cpu_preflight" not in history["specification"] and history["intake"] == case.history["intake"]


def test_native_busy_keeps_existing_surfaces_and_settlement(advisory_order):
    case = advisory_order
    before = observe(case)
    with progress._native(case.detail) as native, native.lock("acceptance.lock", single_link=True):
        outcome = service.settle_gated(case.detail, case.output)
    assert outcome == {**case.settled, "advisory_cleanup": {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_NATIVE_BUSY"}}
    assert observe(case) == before


@pytest.mark.parametrize("name", [progress.STATE, progress.STATUS, progress.HISTORY])
def test_existing_json_null_is_invalid_not_absent(advisory_order, monkeypatch, name):
    case = advisory_order
    monkeypatch.setattr(selection, "presenting", refused_attachment)
    with progress._native(case.detail) as native, native.lock():
        native.save(name, None)
    result = service.settle_gated(case.detail, case.output)
    assert result["status"] == "SETTLED" and result["advisory_cleanup"]["status"] == "UNRESOLVED"


def test_missing_reader_does_not_clear_stale_surfaces_at_generation_zero(advisory_order):
    case = advisory_order
    (case.detail / progress.STATE).unlink()
    result = service.settle_gated(case.detail, case.output)
    assert result["advisory_cleanup"] == {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_FENCE_UNPROVEN"}
    _, status, history = observe(case)
    assert status == case.status and history == case.history


def test_disabled_retry_refuses_different_worker_output(advisory_order, monkeypatch):
    case = advisory_order
    with progress._native(case.detail) as native, native.lock():
        progress._save_reader(native, native.reader(), None)
    before = observe(case)
    other = case.output.parent.with_name(evidence.MANAGED_ROOT_PREFIX + "2" * 32) / "preflight"
    result = service.settle_gated(case.detail, other)
    assert result["advisory_cleanup"] == {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_OUTPUT_CHANGED"}
    assert observe(case) == before


def test_retry_syncs_directory_when_last_rename_is_visible_but_durability_uncertain(advisory_order, monkeypatch):
    import os
    import stat

    case = advisory_order
    monkeypatch.setattr(selection, "presenting", refused_attachment)
    fsync = os.fsync
    failed = []

    def fail_after_final_rename(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            _, status, history = observe_without_lock(case)
            if status is not None and "cpu_preflight" not in status and "cpu_preflight" not in history["specification"] and not failed:
                failed.append(True)
                raise OSError("final directory fsync uncertain")
        return fsync(fd)

    def observe_without_lock(case):
        with progress._native(case.detail) as native:
            return native.reader(), native.read(progress.STATUS), native.read(progress.HISTORY)

    with monkeypatch.context() as fault:
        fault.setattr(os, "fsync", fail_after_final_rename)
        result = service.settle_gated(case.detail, case.output)
    assert failed and result["advisory_cleanup"]["status"] == "UNRESOLVED"
    reader, status, history = observe(case)
    assert not reader["enabled"] and "cpu_preflight" not in status and "cpu_preflight" not in history["specification"]
    synced = []

    def spy(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            synced.append(True)
        return fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    result = service.settle_gated(case.detail, case.output)
    assert synced and result["advisory_cleanup"] == {"status": "CLEARED", "generation": reader["generation"]}
    assert observe(case) == (reader, status, history)
