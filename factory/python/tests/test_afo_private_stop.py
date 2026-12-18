import json
import os
import sqlite3
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest

from forge_factory.afo import conductor, watchdog, private_stop as stop
from forge_factory.afo import private_prepared_launch as prepared
from forge_factory.afo.durable import Refused
from forge_factory.afo import private_unadopted_terminal as unadopted
from forge_factory.reliability.recovery import RecoveryError


ROOT = Path("/fixture-private")
SOURCE = Path("/fixture-source")
ENVELOPE = {"fixture": True}
GRANT = "fixture-grant"
RUN = "native-exact"


def _selection(version, operation, *, control="a" * 64, rollback=None):
    return stop._Selection(version, prepared._PrivateStopSelection(control, (1, 2, 3), rollback), operation)


def _action(status, reason=None, run=RUN):
    result = {"status": status, "run_id": run}
    if reason is not None:
        result["reason"] = reason
    return result


def _reconcile():
    return stop.reconcile(ROOT, SOURCE, ENVELOPE, GRANT)


@pytest.mark.parametrize("version,operation", [(10, stop.CLOSE), (11, stop.CLOSE), (13, stop.CANCEL), (18, stop.CANCEL),
                                                (14, stop.REPLAY), (15, stop.REPLAY), (16, stop.CLOSE),
                                                (17, stop.REPLAY), (19, stop.REPLAY)])
def test_exact_version_route_without_generic_recovery(version, operation):
    with ExitStack() as stack:
        assert stop._select_operation(None, None, version, SOURCE, GRANT, stack) == (operation, None)


def test_v12_requires_absence_or_independent_witness(monkeypatch):
    custody = SimpleNamespace(journal=object())
    journal, reader, history = object(), object(), object()
    calls = []

    @contextmanager
    def retained(value):
        assert value is custody.journal
        yield journal

    def absence(*args):
        assert args == (custody, reader, journal, 12)
        calls.append("absence")
        return "predecessor"

    def read_history(r, version):
        assert r is reader and version == 12
        calls.append("history")
        return history

    def witness(stack, source, scope, grant, cre, r, version, records):
        assert (source, scope, grant, cre, r, version, records) == (SOURCE, custody, GRANT, journal, reader, 12, history)
        calls.append("witness")
        return SimpleNamespace(check=lambda records: calls.append("recheck-witness"))

    monkeypatch.setattr(prepared, "_retained_private_journal", retained)
    monkeypatch.setattr(stop.private_pre_send_closure, "_read_predecessor", absence)
    monkeypatch.setattr(stop.private_pre_send_closure, "_recheck_launch_absence", lambda *args: calls.append("recheck-absence"))
    monkeypatch.setattr(stop.private_native_cancellation, "_read_history", read_history)
    monkeypatch.setattr(stop.private_native_cancellation, "_open_scope", witness)
    with ExitStack() as stack:
        operation, verify = stop._select_operation(custody, reader, 12, SOURCE, GRANT, stack)
        assert operation == stop.CLOSE
        verify()
    assert calls == ["absence", "recheck-absence"]

    def refused(*args):
        absence(*args)
        raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT")

    monkeypatch.setattr(stop.private_pre_send_closure, "_read_predecessor", refused)
    calls.clear()
    with ExitStack() as stack:
        operation, verify = stop._select_operation(custody, reader, 12, SOURCE, GRANT, stack)
        assert operation == stop.CANCEL
        verify()
    assert calls == ["absence", "history", "witness", "recheck-witness"]

    def invalid_witness(*args):
        witness(*args)
        raise Refused("PRIVATE_LAUNCH_AUTHORITY_UNVERIFIED")

    monkeypatch.setattr(stop.private_native_cancellation, "_open_scope", invalid_witness)
    with ExitStack() as stack, pytest.raises(Refused):
        stop._select_operation(custody, reader, 12, SOURCE, GRANT, stack)

    def journal_io(*args):
        raise sqlite3.OperationalError("fixture journal unavailable")

    monkeypatch.setattr(stop.private_pre_send_closure, "_read_predecessor", journal_io)
    calls.clear()
    with ExitStack() as stack, pytest.raises(sqlite3.OperationalError):
        stop._select_operation(custody, reader, 12, SOURCE, GRANT, stack)
    assert not calls


def test_unrequested_scope_never_invokes_an_action(monkeypatch):
    monkeypatch.setattr(stop, "_select", lambda *args, **kwargs: None)
    monkeypatch.setattr(stop, "_call", lambda *args, **kwargs: pytest.fail("unexpected action"))
    assert _reconcile() == {"status": stop.NOT_REQUESTED, "settled": False, "operation": None, "action_result": None}


@pytest.mark.parametrize("native_status,reason,top_status", [
    ("CANCEL_ACKNOWLEDGED", "HTTP_202", stop.PENDING),
    ("CANCEL_WAIT", "BACKOFF", stop.PENDING),
    ("CANCEL_WAIT", "UNRESOLVED_RESPONSE", stop.PENDING),
    ("CANCEL_ATTENTION", "ATTEMPT_CAP", stop.ATTENTION),
    ("CANCEL_ATTENTION", "ACK_TIMEOUT", stop.ATTENTION),
    ("CANCEL_ATTENTION", "OBSERVATION_UNAVAILABLE", stop.ATTENTION),
    ("SETTLEMENT_REQUIRED", "COMMIT_UNKNOWN", stop.ATTENTION),
])
def test_cancellation_result_never_claims_settlement_or_retries_same_cycle(monkeypatch, native_status, reason, top_status):
    first = _selection(18, stop.CANCEL)
    monkeypatch.setattr(stop, "_select", lambda *args, **kwargs: first)
    calls = []
    result = _action(native_status, reason)

    def call(operation, root, source, envelope, grant, selection, **kwargs):
        calls.append(operation)
        assert (root, source, envelope, grant, selection) == (ROOT, SOURCE, ENVELOPE, GRANT, first)
        return result

    monkeypatch.setattr(stop, "_call", call)
    assert _reconcile() == {"status": top_status, "settled": False, "operation": stop.CANCEL, "action_result": result}
    assert calls == [stop.CANCEL]


@pytest.mark.parametrize("version,route", [(12, stop.FINALIZE), (13, stop.FINALIZE), (18, stop.FINALIZE), (19, stop.REPLAY)])
def test_terminal_observation_carries_exact_run_and_new_selection(monkeypatch, version, route):
    first = _selection(12, stop.CANCEL)
    second = _selection(version, stop.REPLAY if version == 19 else stop.CANCEL)
    selections = []
    actions = []

    def select(*args, expected_control=None):
        selections.append(expected_control)
        return first if expected_control is None else second

    def call(operation, root, source, envelope, grant, selection, *, run_id=None):
        actions.append((operation, selection, run_id))
        if operation == stop.CANCEL:
            return _action("TERMINAL_OBSERVED")
        return _action("NATIVE_SETTLED")

    monkeypatch.setattr(stop, "_select", select)
    monkeypatch.setattr(stop, "_call", call)
    assert _reconcile() == {"status": stop.PENDING, "settled": False, "operation": route, "action_result": _action("NATIVE_SETTLED")}
    assert selections == [None, first.expected.control_sha256]
    assert actions == [(stop.CANCEL, first, None), (route, second, RUN)]


@pytest.mark.parametrize("changed", ["resume", "scope-error", "new-sidecar", "absence", "foreign-result"])
def test_second_selection_or_foreign_terminal_refuses(monkeypatch, changed):
    first = _selection(12, stop.CANCEL)
    actions = []

    def select(*args, expected_control=None):
        if expected_control is None:
            return first
        if changed == "resume":
            raise Refused(stop.SELECTION_CHANGED)
        if changed == "scope-error":
            raise Refused("FIXTURE_SCOPE_ERROR")
        if changed == "new-sidecar":
            return _selection(12, stop.CANCEL, rollback=(1, 2, 3))
        if changed == "absence":
            return _selection(12, stop.CLOSE)
        return first

    def call(operation, *args, **kwargs):
        actions.append(operation)
        return _action("TERMINAL_OBSERVED") if operation == stop.CANCEL else _action("NATIVE_SETTLED", run="different")

    monkeypatch.setattr(stop, "_select", select)
    monkeypatch.setattr(stop, "_call", call)
    result = _reconcile()
    assert result["status"] == stop.ATTENTION and not result["settled"]
    if changed == "foreign-result":
        assert actions == [stop.CANCEL, stop.FINALIZE] and result["operation"] == stop.FINALIZE
    else:
        assert actions == [stop.CANCEL] and result["operation"] is None
        assert result["action_result"] == {"rejected": stop.SELECTION_CHANGED}


def test_incumbent_actions_receive_selected_fence_and_only_finalizer_receives_run(monkeypatch):
    first = _selection(13, stop.CANCEL)
    calls = []

    def tracked(*args, **kwargs):
        assert args == (ROOT, SOURCE, ENVELOPE, GRANT)
        calls.append(kwargs)
        return {}

    monkeypatch.setattr(stop.private_native_cancellation, "request_ended_private_cancel", tracked)
    monkeypatch.setattr(stop.private_terminal_settlement, "finalize_ended_private_native", tracked)
    stop._call(stop.CANCEL, ROOT, SOURCE, ENVELOPE, GRANT, first)
    stop._call(stop.FINALIZE, ROOT, SOURCE, ENVELOPE, GRANT, first, run_id=RUN)
    assert calls == [{"expected_selection": first.expected}, {"expected_selection": first.expected, "expected_run_id": RUN}]


def test_selected_control_queue_and_named_sidecar_are_fenced(tmp_path):
    queue = tmp_path / prepared._QUEUE_NAME
    queue.write_bytes(b"fixture queue")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    fd = os.open(queue, os.O_RDONLY)
    owner = SimpleNamespace(directory=directory, evidence=SimpleNamespace(operations_epoch=1), recheck=lambda: None,
                            _check_existing=lambda *args, **kwargs: None, _sidecars=lambda *args, **kwargs: None)
    custody = SimpleNamespace(owner=owner, fd=fd, marker=b"fixture", control={"mode": "STOPPED", "epoch": 2},
                              verify_operations_lock=lambda: None, verify_journal=lambda: None)
    try:
        selected = prepared._private_stop_selection(custody)
        prepared._require_private_stop_selection(custody, selected)
        sidecar = queue.with_name(queue.name + "-journal")
        sidecar.write_bytes(b"fixture cold")
        with pytest.raises(Refused, match=stop.SELECTION_CHANGED):
            prepared._require_private_stop_selection(custody, selected)
        selected_cold = prepared._private_stop_selection(custody)
        sidecar.write_bytes(b"changed")
        with pytest.raises(Refused, match=stop.SELECTION_CHANGED):
            prepared._require_private_stop_selection(custody, selected_cold)
        assert sidecar.read_bytes() == b"changed"
        sidecar.unlink()
        queue.write_bytes(b"altered queue image")
        with pytest.raises(Refused, match=stop.SELECTION_CHANGED):
            prepared._require_private_stop_selection(custody, selected)
        selected = prepared._private_stop_selection(custody)
        custody.control["epoch"] = 3
        with pytest.raises(Refused, match=stop.SELECTION_CHANGED):
            prepared._require_private_stop_selection(custody, selected)
        custody.control["mode"] = "RUNNING"
        with pytest.raises(Refused, match=stop.SELECTION_CHANGED):
            prepared._require_private_stop_selection(custody, prepared._private_stop_selection(custody))
    finally:
        os.close(fd)
        os.close(directory)


@pytest.mark.parametrize("version", [10, 11, 12, 13, 14, 15, 16, 17, 18, 19])
def test_selector_reads_real_cold_queue_without_unlink_or_write(tmp_path, monkeypatch, version):
    queue = tmp_path / prepared._QUEUE_NAME
    with closing(sqlite3.connect(queue)) as db:
        db.execute("CREATE TABLE fixture_version(version INTEGER)")
        db.execute("INSERT INTO fixture_version VALUES (?)", (version,))
        db.commit()
    queue.chmod(0o600)
    sidecar = queue.with_name(queue.name + "-journal")
    sidecar.write_bytes(bytes(512))
    sidecar.chmod(0o600)
    original = queue.read_bytes(), sidecar.read_bytes()
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    fd = os.open(queue, os.O_RDONLY)
    owner = SimpleNamespace(directory=directory, evidence=SimpleNamespace(operations_epoch=1), recheck=lambda: None,
                            _check_existing=lambda *args, **kwargs: None,
                            _check_queue=lambda reader, *args, **kwargs: reader.execute("SELECT version FROM fixture_version").fetchone()[0])
    owner._sidecars = MethodType(prepared._PrivateQueueCustody._sidecars, owner)
    custody = SimpleNamespace(owner=owner, fd=fd, marker=b"fixture", control={"mode": "STOPPED", "epoch": 2},
                              verify_operations_lock=lambda: None, verify_journal=lambda: None, journal=object())

    def verify(revision):
        owner._sidecars(prepared._QUEUE_NAME)
        assert prepared._revision(os.fstat(fd)) == revision

    custody.verify = verify

    @contextmanager
    def retained(*args, **kwargs):
        yield custody

    active_journal = False

    @contextmanager
    def journal(*args):
        nonlocal active_journal
        active_journal = True
        try:
            yield object()
        finally:
            active_journal = False

    def verify_absence(*args):
        assert active_journal

    monkeypatch.setattr(prepared, "_retained_historical_custody", retained)
    monkeypatch.setattr(prepared, "_retained_private_journal", journal)
    monkeypatch.setattr(stop.private_pre_send_closure, "_read_predecessor", lambda *args: object())
    monkeypatch.setattr(stop.private_pre_send_closure, "_recheck_launch_absence", verify_absence)
    monkeypatch.setattr(stop.private_pre_send_closure, "_recover_cold_queue",
                        lambda *args: pytest.fail("selector entered cold recovery"))
    try:
        if version in stop.TERMINAL_VERSIONS:
            with pytest.raises(Refused):
                stop._select(ROOT, SOURCE, ENVELOPE, GRANT)
            if version == 16:
                # Direct STOP-scoped closure acknowledgment also refuses the sidecar.
                result = stop.private_pre_send_closure.close_ended_private_before_send(
                    ROOT, SOURCE, ENVELOPE, GRANT, expected_selection=prepared._private_stop_selection(custody))
                assert result["status"] == "SETTLEMENT_REQUIRED"
        else:
            selection = stop._select(ROOT, SOURCE, ENVELOPE, GRANT)
            assert selection.version == version and selection.expected.rollback_revision is not None
        assert (queue.read_bytes(), sidecar.read_bytes()) == original
    finally:
        os.close(fd)
        os.close(directory)


@pytest.mark.parametrize("hint,observed_run", [(None, RUN), (None, "foreign"), ("foreign", RUN)])
def test_unadopted_terminal_uses_exact_stop_run_without_open_discovery(monkeypatch, hint, observed_run):
    history = [{"kind": "pending"}] if hint is None else [{"kind": "pending"}, {"kind": "hint", "run_id": hint}]
    launch = SimpleNamespace(predecessor=None, witness=None, window=None, evidence=SimpleNamespace(instance="instance"),
                             binding=SimpleNamespace(expected="expected"), history=history, verify_files=lambda: None,
                             raw_receipt=None, expected_intake={}, witness_sample=None, history_sha256="hash", receipt_id=None)
    custody = SimpleNamespace(snapshot=None, order={}, verify=lambda revision: None, verify_journal=lambda: None)
    calls = []

    def observe(*args, returned_id=None, terminal_evidence=False, **kwargs):
        calls.append((returned_id, terminal_evidence))
        return SimpleNamespace(run_id=observed_run)

    monkeypatch.setattr(unadopted, "_sample_ended", lambda *args: object())
    monkeypatch.setattr(unadopted, "_reserve_quiescent_provider", lambda *args: ({}, lambda: None))
    monkeypatch.setattr(unadopted, "_credentials", lambda *args: ("fixture", None))
    monkeypatch.setattr(unadopted, "_check_private_observation", lambda *args: None)
    monkeypatch.setattr(unadopted, "_terminal_receipt", lambda *args: (None, None))
    monkeypatch.setattr(unadopted, "observe_run", observe)
    if hint is None and observed_run == RUN:
        with unadopted._observe_unadopted_terminal(custody, launch, (), expected_run_id=RUN) as receipt:
            assert receipt.observed.run_id == RUN
    else:
        with pytest.raises(Refused):
            with unadopted._observe_unadopted_terminal(custody, launch, (), expected_run_id=RUN):
                pytest.fail("foreign native run reached terminal proof")
    assert calls == ([(RUN, True)] if hint is None else [])


@pytest.mark.parametrize("version", [13, 18])
def test_scoped_finalizer_never_recovers_cold_or_writes_foreign_run(tmp_path, monkeypatch, version):
    queue = tmp_path / prepared._QUEUE_NAME
    queue.write_bytes(b"fixture")
    directory = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    fd = os.open(queue, os.O_RDONLY)
    custody = SimpleNamespace(owner=SimpleNamespace(directory=directory), fd=fd, marker=b"fixture", journal=object())
    calls = []

    @contextmanager
    def retained(*args, **kwargs):
        yield custody

    @contextmanager
    def read_image(*args, **kwargs):
        yield object(), version

    @contextmanager
    def launch(*args, **kwargs):
        yield SimpleNamespace(projection=SimpleNamespace(adoption={"run_id": "foreign"}))

    @contextmanager
    def journal(*args):
        yield object()

    def forbidden(*args, **kwargs):
        pytest.fail("foreign terminal binding allowed recovery or write")

    monkeypatch.setattr(prepared, "_retained_historical_custody", retained)
    monkeypatch.setattr(prepared, "_retained_private_journal", journal)
    monkeypatch.setattr(stop.private_cancel_terminal, "select_ended_version", lambda *args: version)
    monkeypatch.setattr(stop.private_terminal_settlement, "_read_image", read_image)
    monkeypatch.setattr(stop.private_terminal_settlement, "_authenticated_historical_launch", launch)
    monkeypatch.setattr(stop.private_terminal_settlement, "_recover_ended_cold", forbidden)
    monkeypatch.setattr(stop.private_terminal_settlement, "_write_ended_settlement", forbidden)
    monkeypatch.setattr(stop.private_terminal_settlement, "_select_ended_cause", forbidden)
    monkeypatch.setattr(stop.private_cancel_terminal, "_check_named_queue",
                        lambda *args, allow_cold: calls.append(allow_cold))
    monkeypatch.setattr(stop.private_cancel_terminal, "_read_selected_image", read_image)
    monkeypatch.setattr(stop.private_cancel_terminal, "_read_history",
                        lambda *args: SimpleNamespace(last={"run_id": "foreign"}))
    monkeypatch.setattr(stop.private_cancel_terminal, "_recover_cold", forbidden)
    monkeypatch.setattr(stop.private_cancel_terminal, "_open_scope", forbidden)
    monkeypatch.setattr(stop.private_cancel_terminal, "_write", forbidden)
    try:
        selection = _selection(version, stop.CANCEL).expected
        result = stop.private_terminal_settlement.finalize_ended_private_native(
            ROOT, SOURCE, ENVELOPE, GRANT, expected_selection=selection, expected_run_id=RUN)
        assert result["status"] == "SETTLEMENT_REQUIRED" and queue.read_bytes() == b"fixture"
        assert calls == ([False] if version == 18 else [])
    finally:
        os.close(fd)
        os.close(directory)


@pytest.mark.parametrize("entry", ["conductor", "watchdog"])
def test_private_cli_uses_same_scope_and_never_ordinary_path(monkeypatch, capsys, tmp_path, entry):
    def forbidden(*args, **kwargs):
        pytest.fail("ordinary control path entered")

    monkeypatch.setattr(conductor.Conductor, "run", forbidden)
    monkeypatch.setattr(watchdog, "check", forbidden)
    envelope = tmp_path / "envelope.json"
    envelope.write_bytes(b"invalid")
    main = conductor.main if entry == "conductor" else watchdog.main
    args = ["--reconcile-private-stop", "--private-prepared-root", str(tmp_path), "--private-envelope", str(envelope),
            "--private-worker-grant", GRANT]
    if entry == "conductor":
        args += ["--max-cycles", "1"]
    # Malformed valid-argument envelope shares attention and exit 2.
    assert main(args) == 2
    assert json.loads(capsys.readouterr().out) == {"status": stop.ATTENTION, "settled": False, "operation": None,
                                                  "action_result": {"rejected": stop.SCOPE_UNVERIFIED}}

    def pending(root, source, received, grant):
        assert root == tmp_path and received == envelope and grant == GRANT
        return stop._result(stop.PENDING, stop.CANCEL, _action("CANCEL_WAIT", "BACKOFF"))

    monkeypatch.setattr(stop, "reconcile_envelope", pending)
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == stop.PENDING
    with pytest.raises(SystemExit) as invalid:
        main(["--reconcile-private-stop"])
    assert invalid.value.code == 2
