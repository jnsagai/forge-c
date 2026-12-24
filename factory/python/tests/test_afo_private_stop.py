import json
import os
import sqlite3
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest

from forge_factory.afo import conductor, operations, watchdog, private_stop as stop
from forge_factory.afo import private_prepared_launch as prepared
from forge_factory.afo.durable import Refused, canonical
from forge_factory.common import REPO_ROOT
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
    publications = []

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
    monkeypatch.setattr(stop, "_publish_effective_stop", lambda *args: publications.append(args))
    assert _reconcile() == {"status": stop.SETTLED, "settled": True, "operation": route, "action_result": _action("NATIVE_SETTLED")}
    assert selections == [None, first.expected.control_sha256]
    assert actions == [(stop.CANCEL, first, None), (route, second, RUN)]
    expected_version = {12: 17, 13: 15, 18: 19, 19: 19}[version]
    assert publications == [(ROOT, SOURCE, ENVELOPE, GRANT, first.expected.control_sha256, expected_version, _action("NATIVE_SETTLED"))]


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


@pytest.fixture
def private_intent(tmp_path):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    authority = root / "authority"
    authority.mkdir(mode=0o700)
    intent = operations.Intent(authority / "operations.json")
    intent.set("RUNNING", actor="fixture", reason="initialize", initialize=True)
    intent.set("STOPPED", actor="fixture", reason="explicit private stop")
    lock_info = intent.path.with_suffix(".lock").stat()
    identity = SimpleNamespace(operations_lock_id=(lock_info.st_dev, lock_info.st_ino), operations_epoch=1,
                               order_id="afo-fixture")
    protected = authority / "protected"
    protected.write_bytes(b"fixture original evidence")
    protected.chmod(0o600)

    @contextmanager
    def retained():
        snapshot = prepared._Snapshot(root)
        with snapshot.directory(authority) as authority_fd:
            with intent.lock(blocking=False, dir_fd=authority_fd, lock_identity=identity.operations_lock_id):
                snapshot.read(intent.path, code=prepared.AUTHORITY_CHANGED)
                control = prepared._historical_control(snapshot, intent, identity, authority_fd, REPO_ROOT)
                snapshot.read(protected)

                def verify(revision):
                    assert revision == (1, 2)
                    snapshot.recheck()

                yield SimpleNamespace(intent=intent, authority_fd=authority_fd, snapshot=snapshot, control=control,
                                      owner=SimpleNamespace(evidence=identity), verify=verify)

    return intent, retained, protected


def _native_ack(*, replayed=False, disposition="BLOCKED", run=RUN):
    return {"status": "NATIVE_SETTLED", "run_id": run, "disposition": disposition,
            "settlement_sha256": "a" * 64, "replayed": replayed}


def _native_projection(custody):
    return stop._stable_stop_projection(custody, 19, _native_ack(), _native_ack(replayed=True))


def test_stable_projection_requires_exact_historical_receipt_and_drops_replay_bit(private_intent):
    _, retained, _ = private_intent
    with retained() as custody:
        expected = {"settled": True, "scope": "PRIVATE_PREPARED_NATIVE", "control_id": custody.control["control_id"],
                    "operations_epoch": custody.control["epoch"], "order_id": "afo-fixture", "queue_version": 19,
                    "receipt_kind": "NATIVE_SETTLEMENT", "receipt_sha256": "a" * 64, "disposition": "BLOCKED", "run_id": RUN}
        assert _native_projection(custody) == expected
        assert stop._stable_stop_projection(custody, 19, _native_ack(replayed=True), _native_ack(replayed=True)) == expected
        for change in ({"run_id": "other"}, {"settlement_sha256": "b" * 64}, {"disposition": "QUALIFICATION_RECORDED"},
                       {"replayed": False}, {"extra": "field"}):
            with pytest.raises(Refused, match=stop.PROJECTION_UNVERIFIED):
                stop._stable_stop_projection(custody, 19, _native_ack(), {**_native_ack(replayed=True), **change})
        original_v14 = _native_ack(disposition="QUALIFICATION_RECORDED")
        assert stop._stable_stop_projection(custody, 14, original_v14, {**original_v14, "replayed": True})["disposition"] == "QUALIFICATION_RECORDED"
        closure = {"status": "PRIVATE_ORDER_CLOSED", "order_id": "afo-fixture", "disposition": "BLOCKED",
                   "closure_sha256": "b" * 64, "replayed": False}
        projection = stop._stable_stop_projection(custody, 16, closure, {**closure, "replayed": True})
        assert projection["receipt_kind"] == "PRE_SEND_CLOSURE" and projection["run_id"] is None


def test_effective_stop_changes_only_derived_fields_and_replays_durably(private_intent, monkeypatch):
    intent, retained, protected = private_intent
    before = intent.read()
    with retained() as custody:
        original_entries = dict(custody.snapshot.files)
        projection = _native_projection(custody)
        stop._write_effective_stop(REPO_ROOT, custody, (1, 2), projection)
        assert intent.read() == {**before, "effective_stop": True, "stop_settlement": projection}
        assert all(custody.snapshot.files[path] == entry for path, entry in original_entries.items() if path != intent.path)
        assert custody.snapshot.files[intent.path][1] == canonical(intent.read())
        assert protected.read_bytes() == b"fixture original evidence"
        sealed = (intent.path.stat().st_ino, intent.path.read_bytes())
        real_sync = os.fsync
        synced = []

        def observed_sync(fd):
            synced.append(os.readlink(f"/proc/self/fd/{fd}"))
            return real_sync(fd)

        monkeypatch.setattr(os, "fsync", observed_sync)
        stop._write_effective_stop(REPO_ROOT, custody, (1, 2), projection)
        assert str(intent.path) in synced and str(intent.path.parent) in synced
        assert (intent.path.stat().st_ino, intent.path.read_bytes()) == sealed
        with pytest.raises(Refused, match=stop.PROJECTION_UNVERIFIED):
            stop._write_effective_stop(REPO_ROOT, custody, (1, 2), {**projection, "receipt_sha256": "b" * 64})
        assert (intent.path.stat().st_ino, intent.path.read_bytes()) == sealed


@pytest.mark.parametrize("boundary", ["file-fsync", "before-replace", "after-replace", "directory-fsync"])
def test_effective_stop_publication_uncertainty_recovers_without_second_write(private_intent, monkeypatch, boundary):
    intent, retained, _ = private_intent
    original = intent.path.read_bytes()
    real_replace, real_fsync = os.replace, os.fsync
    with retained() as custody:
        projection = _native_projection(custody)

        def replace_fault(source, destination, *args, **kwargs):
            if destination != intent.path.name:
                return real_replace(source, destination, *args, **kwargs)
            if boundary == "before-replace":
                raise OSError("fixture before replace")
            real_replace(source, destination, *args, **kwargs)
            if boundary == "after-replace":
                raise OSError("fixture after replace")

        def sync_fault(fd):
            if boundary == "directory-fsync" and fd == custody.authority_fd:
                raise OSError("fixture uncertain directory fsync")
            if boundary == "file-fsync" and "/.intent-" in os.readlink(f"/proc/self/fd/{fd}"):
                raise OSError("fixture file fsync failed")
            return real_fsync(fd)

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", replace_fault)
            patch.setattr(os, "fsync", sync_fault)
            with pytest.raises(OSError):
                stop._write_effective_stop(REPO_ROOT, custody, (1, 2), projection)
        assert not list(intent.path.parent.glob(".intent-*"))
    committed = boundary in ("after-replace", "directory-fsync")
    assert intent.read()["effective_stop"] == committed
    assert (intent.path.read_bytes() != original) == committed
    sealed = (intent.path.stat().st_ino, intent.path.read_bytes())
    with retained() as custody:
        if committed:
            def again_fails(fd):
                if fd == custody.authority_fd:
                    raise OSError("fixture fsync still unavailable")
                return real_fsync(fd)

            for failure in ("directory", "file"):
                def replay_fails(fd):
                    if failure == "directory":
                        return again_fails(fd)
                    if os.readlink(f"/proc/self/fd/{fd}") == str(intent.path):
                        raise OSError("fixture equal file fsync still unavailable")
                    return real_fsync(fd)

                with monkeypatch.context() as patch:
                    patch.setattr(os, "fsync", replay_fails)
                    with pytest.raises(OSError):
                        stop._write_effective_stop(REPO_ROOT, custody, (1, 2), projection)
            assert (intent.path.stat().st_ino, intent.path.read_bytes()) == sealed
        stop._write_effective_stop(REPO_ROOT, custody, (1, 2), projection)
        assert intent.read()["effective_stop"] is True and intent.read()["stop_settlement"] == projection
        if committed:
            assert (intent.path.stat().st_ino, intent.path.read_bytes()) == sealed


def test_intent_preimage_change_refuses_before_atomic_replace(private_intent, monkeypatch):
    intent, retained, _ = private_intent
    original = intent.path.read_bytes()
    real_sync = os.fsync
    with retained() as custody:
        projection = _native_projection(custody)

        def disturb_preimage(fd):
            real_sync(fd)
            if "/.intent-" in os.readlink(f"/proc/self/fd/{fd}"):
                intent.path.write_bytes(original + b" ")

        monkeypatch.setattr(os, "fsync", disturb_preimage)
        with pytest.raises(Refused):
            stop._write_effective_stop(REPO_ROOT, custody, (1, 2), projection)
        assert intent.path.read_bytes() == original + b" "
        assert not list(intent.path.parent.glob(".intent-*"))


def test_authority_directory_replacement_cannot_receive_private_projection(private_intent, monkeypatch):
    intent, retained, _ = private_intent
    authority = intent.path.parent
    displaced = authority.with_name("displaced-authority")
    original = intent.path.stat().st_ino, intent.path.read_bytes()
    real_sync = os.fsync
    with retained() as custody:
        projection = _native_projection(custody)

        def disturb_directory(fd):
            real_sync(fd)
            if "/.intent-" in os.readlink(f"/proc/self/fd/{fd}"):
                authority.rename(displaced)
                authority.mkdir(mode=0o700)

        monkeypatch.setattr(os, "fsync", disturb_directory)
        try:
            with pytest.raises(Refused):
                stop._write_effective_stop(REPO_ROOT, custody, (1, 2), projection)
            preserved = displaced / intent.path.name
            assert (preserved.stat().st_ino, preserved.read_bytes()) == original
            assert not list(authority.iterdir()) and not list(displaced.glob(".intent-*"))
        finally:
            if displaced.exists():
                authority.rmdir()
                displaced.rename(authority)


def test_oversized_derived_intent_is_refused_before_replacement(private_intent):
    intent, retained, _ = private_intent
    record = {**intent.read(), "fixture_padding": ""}
    record["fixture_padding"] = "x" * (65536 - len(canonical(record)) - 10)
    intent._write(record)
    original = intent.path.stat().st_ino, intent.path.read_bytes()
    assert intent.read()["mode"] == "STOPPED" and len(original[1]) < 65536
    with retained() as custody:
        with pytest.raises(Refused, match=stop.PROJECTION_UNVERIFIED):
            stop._write_effective_stop(REPO_ROOT, custody, (1, 2), _native_projection(custody))
    assert (intent.path.stat().st_ino, intent.path.read_bytes()) == original
    assert intent.read()["mode"] == "STOPPED" and intent.read()["effective_stop"] is False


def test_private_projection_uses_exact_mode_despite_restrictive_umask(private_intent):
    intent, retained, _ = private_intent
    with retained() as custody:
        original_umask = os.umask(0o777)
        try:
            stop._write_effective_stop(REPO_ROOT, custody, (1, 2), _native_projection(custody))
        finally:
            os.umask(original_umask)
    assert intent.path.stat().st_mode & 0o777 == 0o600 and intent.read()["effective_stop"] is True


def test_effective_stop_publication_matches_fresh_successor_schema_and_control(monkeypatch):
    selected = _selection(19, stop.REPLAY).expected
    custody = SimpleNamespace(verify=lambda revision: None, control={"epoch": 2, "control_id": "control-fixture"},
                              owner=SimpleNamespace(evidence=SimpleNamespace(order_id="afo-fixture")))
    publications = []

    @contextmanager
    def retained(*args, **kwargs):
        yield custody

    monkeypatch.setattr(prepared, "_retained_historical_custody", retained)
    monkeypatch.setattr(prepared, "_private_stop_selection", lambda *args: selected)
    monkeypatch.setattr(prepared, "_require_private_stop_selection", lambda *args: None)
    monkeypatch.setattr(stop, "_read_stop_successor", lambda *args: (19, _native_ack(replayed=True)))
    monkeypatch.setattr(stop, "_write_effective_stop", lambda *args: publications.append(args))
    for changed_control, changed_version in ((True, False), (False, True)):
        with pytest.raises(Refused, match=stop.PROJECTION_UNVERIFIED):
            stop._publish_effective_stop(ROOT, SOURCE, ENVELOPE, GRANT,
                                        "b" * 64 if changed_control else selected.control_sha256,
                                        15 if changed_version else 19, _native_ack())
    assert not publications
    stop._publish_effective_stop(ROOT, SOURCE, ENVELOPE, GRANT, selected.control_sha256, 19, _native_ack())
    assert len(publications) == 1 and publications[0][-1]["receipt_sha256"] == "a" * 64


def test_publication_uncertainty_never_claims_effective_stop(monkeypatch):
    selection = _selection(19, stop.REPLAY)
    monkeypatch.setattr(stop, "_select", lambda *args, **kwargs: selection)
    monkeypatch.setattr(stop, "_call", lambda *args, **kwargs: _native_ack(replayed=True))

    def unavailable(*args):
        raise OSError("fixture publication acknowledgment lost")

    monkeypatch.setattr(stop, "_publish_effective_stop", unavailable)
    assert _reconcile() == {"status": stop.ATTENTION, "settled": False, "operation": "publish_effective_stop",
                            "action_result": {"rejected": stop.PROJECTION_UNVERIFIED}}
