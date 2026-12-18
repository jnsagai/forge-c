"""Original-instance stage-process custody on disposable local processes and read-only fixtures."""

import hashlib
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from forge_factory.afo.durable import Refused, digest
from forge_factory.fabro import private_observation as private
from test_fabro_private_observation import TOKEN, observer, script_fixture  # noqa: F401 - existing observer fixture


@pytest.fixture
def local_process(tmp_path):
    work = tmp_path / "workspace"
    work.mkdir()
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=work)
    try:
        # Wait for the exec rather than pinning the transient forked interpreter.
        expected = Path(sys.executable).resolve().stat()
        for _ in range(100):
            actual = Path(f"/proc/{process.pid}/exe").stat()
            if (actual.st_dev, actual.st_ino) == (expected.st_dev, expected.st_ino):
                break
            time.sleep(.01)
        yield process, work
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)


def test_capture_real_process_pin_and_parent(local_process):
    process, workspace = local_process
    found = private.capture_stage_process(process.pid, workspace)
    assert found == private.capture_stage_process(process.pid, workspace)
    assert found.pid == process.pid and found.uid == os.getuid()
    assert found.workspace_id == (workspace.stat().st_dev, workspace.stat().st_ino)
    raw = Path(f"/proc/{process.pid}/cmdline").read_bytes()
    assert found.command_sha256 == hashlib.sha256(raw).hexdigest()
    assert private._stage_parent_sample(process.pid) == (os.getpid(), found.start_ticks)
    assert private._stage_ancestor_record(process.pid)[0:2] == (process.pid, os.getpid())
    wrong = workspace.parent / "wrong"
    wrong.mkdir()
    with pytest.raises(Refused, match="STAGE_PROCESS_UNPROVEN"):
        private.capture_stage_process(process.pid, wrong)
    process.terminate()
    process.wait(timeout=5)
    with pytest.raises(Refused, match="STAGE_PROCESS_UNPROVEN"):
        private.capture_stage_process(process.pid, workspace)


@pytest.mark.parametrize("pid", [0, 1, -3, True, "123"])
def test_malformed_process_pid_refused(tmp_path, pid):
    with pytest.raises(Refused, match="STAGE_PROCESS_UNPROVEN"):
        private.capture_stage_process(pid, tmp_path)


@pytest.mark.parametrize("field,value", [("start_ticks", "changed"), ("command_sha256", "a" * 64),
                                         ("executable_id", (0, 0)), ("workspace_id", (0, 0)), ("network_namespace", "changed")])
def test_changed_capture_fields_refused(local_process, monkeypatch, field, value):
    process, workspace = local_process
    original = private._sample_stage_process
    calls = []

    def changed(*args):
        sample = original(*args)
        calls.append(sample)
        return replace(sample, **{field: value}) if len(calls) == 2 else sample

    monkeypatch.setattr(private, "_sample_stage_process", changed)
    with pytest.raises(Refused, match="STAGE_PROCESS_UNPROVEN"):
        private.capture_stage_process(process.pid, workspace)


def test_named_workspace_inode_substitution_refused_at_final_reopen(local_process, monkeypatch):
    process, workspace = local_process
    original = private._sample_stage_process
    calls = []

    def substituted(*args):
        sample = original(*args)
        calls.append(sample)
        if len(calls) == 2:
            workspace.rename(workspace.with_name("retained"))
            workspace.mkdir()
        return sample

    monkeypatch.setattr(private, "_sample_stage_process", substituted)
    with pytest.raises(Refused, match="STAGE_PROCESS_UNPROVEN"):
        private.capture_stage_process(process.pid, workspace)
    assert len(calls) == 2 and workspace.stat().st_ino != workspace.with_name("retained").stat().st_ino


def test_cmdline_and_proc_stat_bounds(tmp_path, local_process, monkeypatch):
    path = tmp_path / "proc-data"
    for limit in (4096, 65536):
        path.write_bytes(b"x" * (limit - 1) + b"\0")
        assert len(private._bounded_proc_read(path, limit)) == limit
        path.write_bytes(path.read_bytes() + b"x")
        with pytest.raises(ValueError):
            private._bounded_proc_read(path, limit)
    process, workspace = local_process
    monkeypatch.setattr(private, "_bounded_proc_read", lambda path, limit: b"without-NUL")
    with pytest.raises(Refused, match="STAGE_PROCESS_UNPROVEN"):
        private.capture_stage_process(process.pid, workspace)


@pytest.fixture
def stage_context(observer, monkeypatch):
    catalog, instance, expected, _ = observer
    script_fixture(catalog)
    process = private.StageProcess(30, "boot", "300", 1, "pidns", "net", (1, 2), (1, 3), "a" * 64)
    records = {30: (30, 20, "boot", "300", 1, "pidns", "net"),
               20: (20, 10, "boot", "200", 1, "pidns", "net"),
               10: (10, 2, "boot", "100", 1, "pidns", "net")}

    def capture(pid, workspace):
        assert pid == process.pid and workspace == Path(expected.workspace)
        return process

    monkeypatch.setattr(private, "capture_stage_process", capture)
    monkeypatch.setattr(private, "_stage_ancestor_record", records.__getitem__)
    return catalog, instance, expected, process, records


def combine(context, **changes):
    _, instance, expected, process, _ = context
    args = {"instance": instance, "expected": expected, "process": process, "token": TOKEN,
            "returned_id": "run-1", "node": "marker", "stage": "marker@1"}
    return private.observe_active_stage_process(**(args | changes))


def refuse(context, **changes):
    with pytest.raises(Refused, match="ACTIVE_STAGE_AUTHORITY_UNPROVEN") as exc:
        combine(context, **changes)
    assert exc.value.detail == "" and exc.value.__suppress_context__


def test_complete_stage_process_join(stage_context):
    catalog, instance, _, process, records = stage_context
    callbacks = []

    def authorize():
        callbacks.append(len(catalog.calls))

    result = combine(stage_context, authorize_read=authorize)
    assert result.process == process and result.stage.run.instance == instance and result.stage.run.native_state == "running"
    assert result.ancestry_sha256 == digest([records[pid] for pid in (30, 20, 10)])
    assert catalog.event_cursors == [1, 6, 10, 1, 6, 10] and callbacks == [0, len(catalog.calls)]


@pytest.mark.parametrize("field,value", [("start_ticks", "different"), ("uid", True), ("workspace_id", (1, 4)),
                                         ("executable_id", (1, 9)), ("command_sha256", "b" * 64), ("network_namespace", "peer")])
def test_exact_stage_process_pin_required(stage_context, field, value):
    catalog, _, _, process, _ = stage_context
    refuse(stage_context, process=replace(process, **{field: value}))
    assert not catalog.calls


@pytest.mark.parametrize("problem", ["peer", "reused_target", "changed_server", "cycle", "depth", "server_target"])
def test_lineage_refusal_with_matching_workspace_and_process(stage_context, problem, monkeypatch):
    catalog, instance, _, process, records = stage_context
    if problem == "peer":
        records[20] = (20, 2, "boot", "200", 1, "pidns", "net")
        records[2] = (2, 1, "boot", "2", 1, "pidns", "net")
    elif problem == "reused_target":
        records[30] = (30, 20, "boot", "301", 1, "pidns", "net")
    elif problem == "changed_server":
        records[10] = (10, 2, "boot", "101", 1, "pidns", "net")
    elif problem == "cycle":
        records[20] = (20, 30, "boot", "200", 1, "pidns", "net")
    elif problem == "depth":
        records[30] = (30, 40, "boot", "300", 1, "pidns", "net")
        records.update({pid: (pid, pid + 1, "boot", str(pid), 1, "pidns", "net") for pid in range(40, 73)})
    elif problem == "server_target":
        process = replace(process, pid=instance.pid)
        monkeypatch.setattr(private, "capture_stage_process", lambda *args: process)
    refuse(stage_context, process=process)
    assert not catalog.calls


def test_second_valid_ancestry_must_be_identical(stage_context, monkeypatch):
    catalog, _, _, _, records = stage_context
    visits = []

    def record(pid):
        if pid == 30:
            visits.append(pid)
            if len(visits) == 2:
                return (30, 21, "boot", "300", 1, "pidns", "net")
        if pid == 21:
            return (21, 10, "boot", "210", 1, "pidns", "net")
        return records[pid]

    monkeypatch.setattr(private, "_stage_ancestor_record", record)
    refuse(stage_context)
    assert visits == [30, 30] and catalog.event_cursors == [1, 6, 10, 1, 6, 10]


@pytest.mark.parametrize("when", [1, 2])
@pytest.mark.parametrize("failure", ["return", "exception"])
def test_outer_authority_contract_is_preserved(stage_context, when, failure):
    catalog, _, _, _, _ = stage_context
    calls = []

    def authorize():
        calls.append(len(catalog.calls))
        if len(calls) == when:
            if failure == "return":
                return False
            raise RuntimeError("fixture-private-detail")

    refuse(stage_context, authorize_read=authorize)
    assert len(calls) == when
    if when == 1:
        assert not catalog.calls
    else:
        assert catalog.event_cursors == [1, 6, 10, 1, 6, 10]


def test_noncallable_outer_authority_and_missing_process_refuse(stage_context, monkeypatch):
    catalog, _, _, _, _ = stage_context
    refuse(stage_context, authorize_read=False)
    assert not catalog.calls

    def missing(*args):
        raise Refused("PRIVATE_FABRO_STAGE_PROCESS_UNPROVEN")

    monkeypatch.setattr(private, "capture_stage_process", missing)
    refuse(stage_context)
    assert not catalog.calls


def test_ancestry_capture_charges_original_observation_budget_and_freshness(stage_context, monkeypatch):
    catalog, _, _, _, _ = stage_context
    ancestry = private._stage_ancestry
    clock = time.clock_gettime
    boot = clock(time.CLOCK_BOOTTIME)

    def delayed_first(*args):
        result = ancestry(*args)
        monkeypatch.setattr(time, "clock_gettime", lambda kind: boot + 6.1 if kind == time.CLOCK_BOOTTIME else clock(kind))
        return result

    with monkeypatch.context() as scoped:
        # Restore the clock explicitly below because the callback uses the parent monkeypatch.
        scoped.setattr(private, "_stage_ancestry", delayed_first)
        with pytest.raises(Refused, match="OBSERVATION_TIMEOUT"):
            combine(stage_context)
    monkeypatch.setattr(time, "clock_gettime", clock)
    assert not catalog.calls
    calls = []

    def delayed_final(*args):
        result = ancestry(*args)
        calls.append(True)
        if len(calls) == 2:
            now = time.monotonic()
            monkeypatch.setattr(time, "monotonic", lambda: now + 1.1)
        return result

    monkeypatch.setattr(private, "_stage_ancestry", delayed_final)
    with pytest.raises(Refused, match="INVENTORY_STALE"):
        combine(stage_context)
    assert len(calls) == 2 and catalog.event_cursors == [1, 6, 10, 1, 6, 10]
