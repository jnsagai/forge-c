"""Private queue transaction controls. Signed runtime coverage uses the disposable Fabro probe."""

import errno
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from forge_factory.afo import conductor, private_prepared_launch as prepared, queue
from forge_factory.afo import private_native_dispatch as sender
from forge_factory.afo.durable import Refused
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.fabro.private_observation import PrivateFabroInstance

SENDER_ONE = "private-sender-" + "1" * 32
SENDER_TWO = "private-sender-" + "2" * 32


@pytest.fixture
def parked(tmp_path):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    directory = root / "conductor"
    directory.mkdir(mode=0o700)
    now = datetime.now(UTC)
    end = now + timedelta(minutes=3)
    envelope = {
        "request_id": "PRIVATE-CLAIM-FIXTURE", "tenant_scope": "private", "manifest_sha256": "a" * 64,
        "input_manifest_ref": "launch.json", "model_profile": "fixture-profile",
    }
    oid = queue.order_id_for(envelope["tenant_scope"], envelope["request_id"])
    instance = PrivateFabroInstance(
        "http://127.0.0.1:1234", "fixture", 123, "fixture-boot", "1", os.getuid(), "net:[1]", "/fixture/fabro",
        "b" * 64, (1, 2), "/fixture/storage", (1, 3), (1, 4), "5",
    )
    checked = SimpleNamespace(
        order_id=oid, manifest_sha256=envelope["manifest_sha256"], operations_epoch=6, operations_lock_id=(1, 6),
        claim_custody=prepared._ClaimCustody((1, 7), (1, 8)), worker_manifest_sha256="b" * 64,
        product=prepared._ProductAdmission("AUTH-FIXTURE", "c" * 64, 1, 2, 3600, 60, 10),
        instance=instance, work_order="PRIVATE-FIXTURE", deadline_epoch_ms=int(end.timestamp() * 1000),
        workspace=root / "workspace", author_model="fixture-author", source_revision="d" * 40,
        witness_required=False,
    )
    pair = now - timedelta(seconds=1), end
    with _directory(root) as root_fd:
        with _directory(directory) as fd:
            owner = prepared._ParkedIntake(root, root_fd, fd, checked, envelope, 1, lambda: (now, pair))
            assert owner.submit() == (oid, True)
            yield owner


@contextmanager
def _directory(path):
    fd = os.open(path, prepared.DIRECTORY_FLAGS)
    try:
        yield fd
    finally:
        os.close(fd)


def _rows(owner):
    with closing(sqlite3.connect(owner.path)) as c:
        return {
            table: c.execute(f"SELECT * FROM {table}").fetchall()
            for table in ("afo_schema_version", "afo_work_orders", "afo_attempts", "afo_commands_outbox",
                          "afo_execution_evidence", "afo_missions", "afo_mission_orders", "afo_leases",
                          "afo_lifecycle_events", "afo_product_jobs", "afo_mission_executions",
                          "afo_execution_liveness", "afo_resource_ownership", "afo_request_ledger")
        }


def test_ordinary_queue_cannot_convert_or_migrate_the_private_file(parked):
    before = parked.path.read_bytes()
    for open_queue in (queue.Store, lambda path: queue.Store(path, must_exist=True), queue.ReadSnapshot):
        with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            open_queue(parked.path)
    alias = parked.path.with_name("ordinary.sqlite3")
    alias.hardlink_to(parked.path)
    try:
        with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            queue.Store(alias)
    finally:
        alias.unlink()
    assert parked.path.read_bytes() == before
    assert _rows(parked)["afo_schema_version"][-1][0] == 10


def test_private_claim_is_one_transaction_and_replay_ignores_lease_takeover(parked):
    before = _rows(parked)
    result = parked.claim()
    assert result["status"] == "CLAIMED" and result["replayed"] is False
    rows = _rows(parked)
    assert rows["afo_schema_version"][:10] == before["afo_schema_version"]
    assert rows["afo_schema_version"][-1][0] == 11
    for table in ("afo_attempts", "afo_commands_outbox", "afo_execution_evidence", "afo_missions", "afo_mission_orders"):
        assert len(rows[table]) == 1
    assert [row[3] for row in rows["afo_lifecycle_events"]] == [
        "afo.submitted", "afo.state_queued", "afo.state_admitted", "afo.attempt_prepared",
        "afo.command_fabro_launch", "afo.attempt_dispatch_pending",
    ]
    assert parked.submit() == (result["order_id"], False)
    with closing(sqlite3.connect(parked.path)) as c, c:
        c.row_factory = sqlite3.Row
        lease = c.execute("SELECT expires_epoch FROM afo_leases").fetchone()[0]
        assert queue.Store._acquire_lease_in(c, queue.PRIVATE_SCHEDULER_SCOPE, "fixture-takeover", 120, lease + 1) == 2
    changed = _rows(parked)
    assert parked.claim() == {**result, "replayed": True}
    assert _rows(parked) == changed


def test_private_claim_rolls_back_migration_and_every_write_before_commit(parked, monkeypatch):
    before = _rows(parked)
    transition = queue.Store._attempt_transition

    def stop_after_attempt(self, connection, *args, **kwargs):
        transition(self, connection, *args, **kwargs)
        raise Refused("FIXTURE_STOPPED")

    with monkeypatch.context() as scoped:
        scoped.setattr(queue.Store, "_attempt_transition", stop_after_attempt)
        with pytest.raises(Refused, match="FIXTURE_STOPPED"):
            parked.claim()
    assert _rows(parked) == before
    assert parked.claim()["status"] == "CLAIMED"


def test_private_claim_fsync_failure_reports_unknown_and_replays(parked, monkeypatch):
    fsync = os.fsync

    def fail_directory(fd):
        if fd == parked.directory:
            raise OSError(errno.EIO, "fixture directory sync failure")
        return fsync(fd)

    with monkeypatch.context() as scoped:
        scoped.setattr(os, "fsync", fail_directory)
        with pytest.raises(queue.QueueError, match=prepared.COMMIT_UNKNOWN):
            parked.claim()
    before = _rows(parked)
    assert before["afo_schema_version"][-1][0] == 11
    assert len(before["afo_attempts"]) == len(before["afo_commands_outbox"]) == 1
    assert parked.claim()["replayed"] is True
    assert _rows(parked) == before


@pytest.mark.parametrize("cutoff", ["signed_authority", "lease"])
def test_expiry_after_final_projection_rolls_back_everything(parked, monkeypatch, cutoff):
    before = _rows(parked)
    now, window = parked.recheck()
    lease = prepared._PreparedClaim.lease
    expired = False

    def final_lease(self, connection, receipt):
        nonlocal expired
        row = lease(self, connection, receipt)
        expired = True
        return row

    def check_time():
        if expired and cutoff == "signed_authority":
            raise Refused(prepared.EXPIRED)
        return (now + timedelta(seconds=121) if expired else now), window

    monkeypatch.setattr(parked, "recheck", check_time)
    monkeypatch.setattr(prepared._PreparedClaim, "lease", final_lease)
    with pytest.raises(Refused, match=prepared.EXPIRED if cutoff == "signed_authority" else prepared.CLAIM_HELD):
        parked.claim()
    assert _rows(parked) == before


def test_commit_started_under_authority_returns_success_after_expiry(parked, monkeypatch):
    open_connection = prepared._private_connection
    now, window = parked.recheck()
    passed_cutoff = False

    @contextmanager
    def slow_commit(*args, **kwargs):
        with open_connection(*args, **kwargs) as connection:
            class Connection:
                def execute(self, sql, parameters=()):
                    nonlocal passed_cutoff
                    if sql == "COMMIT":
                        passed_cutoff = True
                    return connection.execute(sql, parameters)

            yield Connection()

    def verify():
        if passed_cutoff:
            raise Refused(prepared.EXPIRED)
        return now, window

    monkeypatch.setattr(prepared, "_private_connection", slow_commit)
    monkeypatch.setattr(parked, "recheck", verify)
    original = parked.claim()
    assert original["status"] == "CLAIMED" and not original["replayed"] and passed_cutoff
    rows = _rows(parked)
    with pytest.raises(Refused, match=prepared.EXPIRED):
        parked.claim()
    assert _rows(parked) == rows


def test_private_claim_replay_checks_cutoff_after_the_queue_closes(parked, monkeypatch):
    receipt = parked.claim()
    now, window = parked.recheck()
    original_sync = os.fsync
    after_close = False

    def directory_sync(fd):
        nonlocal after_close
        if fd == parked.directory:
            after_close = True
        return original_sync(fd)

    class ReplayClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return window[1] if after_close else now

    before = _rows(parked)
    with monkeypatch.context() as scoped:
        scoped.setattr(os, "fsync", directory_sync)
        scoped.setattr(prepared, "datetime", ReplayClock)
        with pytest.raises(Refused, match=prepared.EXPIRED):
            parked.claim()
    assert _rows(parked) == before
    assert parked.claim() == {**receipt, "replayed": True}


def test_private_claim_reports_unknown_on_authority_cleanup_after_commit(parked, monkeypatch):
    fail_teardown = True

    @contextmanager
    def authoritative_fixture(*args):
        yield parked.evidence, parked.root_fd, parked.recheck, parked.max_queued
        if fail_teardown:
            raise OSError(errno.EIO, "fixture authority cleanup failure")

    monkeypatch.setattr(prepared, "_prepared_claim_authority", authoritative_fixture)
    with pytest.raises(queue.QueueError, match=prepared.COMMIT_UNKNOWN):
        prepared.claim_prepared_launch(parked.root, None, parked.envelope, "fixture")
    before = _rows(parked)
    fail_teardown = False
    result = prepared.claim_prepared_launch(parked.root, None, parked.envelope, "fixture")
    assert result["status"] == "CLAIMED" and result["replayed"]
    assert _rows(parked) == before


@pytest.mark.parametrize(("trigger", "mutation"), [
    ("afo_private_order_delete", "DELETE FROM afo_work_orders"),
    ("afo_private_claim_update", "UPDATE afo_execution_evidence SET record=CAST(record AS BLOB)"),
    ("afo_private_claim_update", "UPDATE afo_execution_evidence"
     " SET record=json_set(record,'$.scheduler_heartbeat_epoch',json('1e309'))"),
    ("afo_missions_private_update", "UPDATE afo_missions"
     " SET record=json_set(record,'$.created_at',json(char(34)||char(92)||'ud800'||char(34)))"),
    ("afo_missions_private_update", "UPDATE afo_missions SET record=CAST(record AS BLOB)"),
    ("afo_private_attempt_update", "UPDATE afo_attempts SET record=CAST(record AS BLOB)"),
    ("afo_private_outbox_update", "UPDATE afo_commands_outbox SET payload=CAST(payload AS BLOB)"),
])
def test_private_claim_returns_typed_hold_for_invalid_v11_projection(parked, trigger, mutation):
    parked.claim()
    parked.reserve_product()
    with closing(sqlite3.connect(parked.path)) as c, c:
        sql = c.execute("SELECT sql FROM sqlite_schema WHERE name=?", (trigger,)).fetchone()[0]
        c.execute(f"DROP TRIGGER {trigger}")
        c.execute(mutation)
        c.execute(sql)
    before = _rows(parked)
    with pytest.raises(Refused, match=prepared.CLAIM_HELD):
        parked.claim()
    with pytest.raises(Refused, match=prepared.CLAIM_HELD):
        parked.prepare_dispatch()
    assert _rows(parked) == before


def test_private_claim_does_not_recreate_missing_v11_projection(parked):
    with closing(sqlite3.connect(parked.path)) as c:
        c.execute("BEGIN IMMEDIATE")
        queue.Store._migrate(c, through=11)
        c.execute("COMMIT")
    before = _rows(parked)
    with pytest.raises(Refused, match=prepared.CLAIM_HELD):
        parked.claim()
    assert _rows(parked) == before


@pytest.mark.parametrize("setting", ["paused", "draining"])
def test_private_claim_preserves_paused_and_draining_queues(parked, setting):
    with closing(sqlite3.connect(parked.path)) as c, c:
        c.execute("INSERT INTO afo_control VALUES (?,?,?,?)", (setting, "1", "fixture", "fixture"))
    before = _rows(parked)
    with pytest.raises(queue.QueueError, match="PAUSED"):
        parked.claim()
    assert _rows(parked) == before


@pytest.mark.parametrize("mutation", [
    "UPDATE afo_attempts SET state='RUNNING'",
    "UPDATE afo_commands_outbox SET state='ACKED'",
    "UPDATE afo_work_orders SET version=version+1",
    "DELETE FROM afo_attempts",
    "DELETE FROM afo_work_orders",
    "DELETE FROM afo_missions WHERE mission_id LIKE 'private-native-%'",
    "UPDATE afo_execution_evidence SET sha256='different'",
    "INSERT OR REPLACE INTO afo_control (rowid,key,value,updated_utc,actor)"
    " SELECT rowid,'other','other','fixture','fixture' FROM afo_control WHERE key='private_prepared_store'",
    "UPDATE OR REPLACE afo_control SET rowid=(SELECT rowid FROM afo_control WHERE key='private_prepared_store')"
    " WHERE key='unrelated-control'",
    "INSERT OR REPLACE INTO afo_execution_evidence (rowid,job_id,kind,record,sha256)"
    " SELECT rowid,'other','OTHER','{}','x' FROM afo_execution_evidence",
    "INSERT OR REPLACE INTO afo_missions (rowid,mission_id,lineage,record)"
    " SELECT rowid,'replacement','replacement','{}' FROM afo_missions WHERE mission_id LIKE 'private-native-%'",
    "UPDATE OR REPLACE afo_missions SET rowid=(SELECT rowid FROM afo_missions WHERE mission_id LIKE 'private-native-%')"
    " WHERE mission_id='other-mission'",
    "INSERT OR REPLACE INTO afo_mission_orders (rowid,order_id,mission_id)"
    " SELECT rowid,'other-order','other-mission' FROM afo_mission_orders",
    "INSERT OR REPLACE INTO afo_execution_evidence SELECT * FROM afo_execution_evidence",
    "INSERT OR REPLACE INTO afo_attempts SELECT * FROM afo_attempts",
    "INSERT OR REPLACE INTO afo_commands_outbox SELECT * FROM afo_commands_outbox",
    "INSERT OR REPLACE INTO afo_work_orders SELECT * FROM afo_work_orders",
    "INSERT INTO afo_mission_orders SELECT 'other-order',mission_id FROM afo_missions WHERE mission_id LIKE 'private-native-%'",
    "UPDATE OR REPLACE afo_missions SET mission_id=(SELECT mission_id FROM afo_missions WHERE mission_id LIKE 'private-native-%')"
    " WHERE mission_id='other-mission'",
    "UPDATE OR REPLACE afo_missions SET lineage=(SELECT lineage FROM afo_missions WHERE mission_id LIKE 'private-native-%')"
    " WHERE mission_id='other-mission'",
])
def test_private_claim_sql_guards_preserve_committed_projection(parked, mutation):
    result = parked.claim()
    with closing(sqlite3.connect(parked.path)) as c, c:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("INSERT INTO afo_missions VALUES ('other-mission','other-lineage','{}')")
        c.execute("INSERT INTO afo_control VALUES ('unrelated-control','fixture','fixture','fixture')")
        with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_ROUTE_FENCED"):
            c.execute(mutation)
    assert parked.claim() == {**result, "replayed": True}


def test_incomplete_private_conductor_arguments_do_not_initialize_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(conductor, "Conductor", lambda *args: pytest.fail("ordinary conductor was opened"))
    with pytest.raises(SystemExit) as exc:
        conductor.main(["--private-prepared-root", str(tmp_path), "--max-cycles", "1"])
    assert exc.value.code == 2


@pytest.mark.parametrize("options", [["--prepare-private-dispatch"],
                                     ["--reserve-private-product", "--prepare-private-dispatch"]])
def test_dispatch_intent_selector_refuses_invalid_arguments(monkeypatch, options):
    monkeypatch.setattr(conductor, "Conductor", lambda *args: pytest.fail("ordinary conductor was opened"))
    monkeypatch.setattr(prepared, "read_prepared_envelope", lambda *args: pytest.fail("envelope was opened"))
    with pytest.raises(SystemExit) as exc:
        conductor.main(options)
    assert exc.value.code == 2


@pytest.fixture
def reserved_intake(parked):
    parked.claim()
    parked.reserve_product()
    return parked


def test_dispatch_intent_commits_only_lifecycle_and_bound_receipt_with_exact_replay(reserved_intake):
    owner = reserved_intake
    before = _rows(owner)
    result = owner.prepare_dispatch()
    after = _rows(owner)
    assert {name for name in after if before[name] != after[name]} == {"afo_execution_evidence", "afo_execution_liveness"}
    original, = before["afo_execution_evidence"]
    assert original in after["afo_execution_evidence"]
    receipt_row, = [row for row in after["afo_execution_evidence"] if row[1] == prepared._DISPATCH_INTENT_KIND]
    receipt = json.loads(receipt_row[2])
    job = json.loads(before["afo_product_jobs"][0][1])
    reserved = json.loads(before["afo_execution_liveness"][0][3])
    projected = json.loads(after["afo_execution_liveness"][0][3])
    assert receipt_row == (job["job_id"], prepared._DISPATCH_INTENT_KIND, prepared.canonical(receipt).decode(),
                           prepared.digest(receipt))
    assert receipt["claim_sha256"] == original[3] and receipt["reservation_sha256"] == prepared.digest(job)
    assert projected == {**reserved, "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "UNCONFIRMED",
                         "execution_liveness": "POSSIBLY_LIVE", "revision": 2,
                         "last_reconciled_at": receipt["recorded_at"]}
    assert result == {"status": "DISPATCH_INTENT_RECORDED", "order_id": job["order_id"], "attempt_id": job["attempt_id"],
                      "job_id": job["job_id"], "nonce": job["nonce"], "lease_epoch": reserved["lease_epoch"],
                      "revision": 2, "replayed": False}
    assert owner.prepare_dispatch() == {**result, "replayed": True}
    assert owner.claim()["replayed"] is True
    with pytest.raises(Refused, match=prepared.RESERVATION_HELD):
        owner.reserve_product()
    assert _rows(owner) == after
    assert not owner.evidence.workspace.exists()
    alias = owner.path.with_name("ordinary-dispatch.sqlite3")
    alias.hardlink_to(owner.path)
    try:
        with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            queue.Store(alias)
    finally:
        alias.unlink()
    with owner._enrolled_queue() as (fd, marker):
        with owner._existing_transaction(fd, marker) as (store, _, _):
            ordinary = Executions(store)
            for operation, args in ((ordinary.dispatch_intent, (job["job_id"],)),
                                    (ordinary.adopt, (job["job_id"], ["unverified"])),
                                    (ordinary.reconcile, (job["job_id"], object())),
                                    (ordinary.settle_observed_terminal, (job["job_id"],))):
                with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
                    operation(*args)
    assert _rows(owner) == after


@pytest.mark.parametrize("mutation,code", [
    ("DELETE FROM afo_product_jobs", prepared.RESERVATION_HELD),
    ("UPDATE afo_product_jobs SET record=json_set(record,'$.nonce','different')", prepared.RESERVATION_HELD),
    ("UPDATE afo_execution_liveness SET record=json_set(record,'$.revision',2)", prepared.DISPATCH_INTENT_HELD),
    ("INSERT INTO afo_execution_evidence VALUES ('extra','PRIVATE_PREPARED_DISPATCH_INTENT','{}','wrong')",
     prepared.DISPATCH_INTENT_HELD),
    ("INSERT INTO afo_resource_ownership VALUES ('generation','other',1,'{}')", prepared.RESERVATION_HELD),
    ("INSERT INTO afo_request_ledger VALUES ('other','other','other','RESERVED','{}')", prepared.RESERVATION_HELD),
    ("UPDATE afo_leases SET owner_id='other'", prepared.CLAIM_HELD),
    ("UPDATE afo_leases SET epoch=epoch+1", prepared.CLAIM_HELD),
    ("UPDATE afo_leases SET heartbeat_epoch=heartbeat_epoch+1", prepared.CLAIM_HELD),
])
def test_dispatch_intent_refuses_damaged_fresh_projection(reserved_intake, mutation, code):
    with closing(sqlite3.connect(reserved_intake.path)) as c, c:
        c.execute(mutation)
    before = _rows(reserved_intake)
    with pytest.raises(Refused, match=code):
        reserved_intake.prepare_dispatch()
    assert _rows(reserved_intake) == before


@pytest.mark.parametrize("mutation", [
    "DELETE FROM afo_execution_evidence WHERE kind='PRIVATE_PREPARED_DISPATCH_INTENT'",
    "UPDATE afo_execution_evidence SET sha256='wrong' WHERE kind='PRIVATE_PREPARED_DISPATCH_INTENT'",
    "UPDATE afo_execution_evidence SET job_id='other' WHERE kind='PRIVATE_PREPARED_DISPATCH_INTENT'",
    "INSERT INTO afo_execution_evidence VALUES ('extra','PRIVATE_PREPARED_DISPATCH_INTENT','{}','wrong')",
    "UPDATE afo_execution_liveness SET record=json_set(record,'$.revision',1)",
    "UPDATE afo_execution_liveness SET record=json_set(record,'$.last_reconciled_at','2000-01-01T00:00:00+00:00')",
])
def test_dispatch_intent_refuses_unmatched_replay(reserved_intake, mutation):
    reserved_intake.prepare_dispatch()
    with closing(sqlite3.connect(reserved_intake.path)) as c, c:
        c.execute(mutation)
    before = _rows(reserved_intake)
    with pytest.raises(Refused, match=prepared.DISPATCH_INTENT_HELD):
        reserved_intake.prepare_dispatch()
    assert _rows(reserved_intake) == before


def test_dispatch_intent_refuses_changed_receipt_with_recomputed_hash(reserved_intake):
    reserved_intake.prepare_dispatch()
    with closing(sqlite3.connect(reserved_intake.path)) as c, c:
        row = c.execute("SELECT record FROM afo_execution_evidence WHERE kind=?",
                        (prepared._DISPATCH_INTENT_KIND,)).fetchone()
        receipt = json.loads(row[0])
        receipt["scheduler_epoch"] += 1
        c.execute("UPDATE afo_execution_evidence SET record=?,sha256=? WHERE kind=?",
                  (prepared.canonical(receipt).decode(), prepared.digest(receipt), prepared._DISPATCH_INTENT_KIND))
    before = _rows(reserved_intake)
    with pytest.raises(Refused, match=prepared.DISPATCH_INTENT_HELD):
        reserved_intake.prepare_dispatch()
    assert _rows(reserved_intake) == before


def test_dispatch_intent_replay_checks_cutoff_after_queue_descriptor_closes(reserved_intake, monkeypatch):
    owner = reserved_intake
    owner.prepare_dispatch()
    before = _rows(owner)
    now, _ = owner.recheck()
    enrolled = owner._enrolled_queue
    closed = False

    @contextmanager
    def close_at_cutoff():
        nonlocal closed
        with enrolled() as context:
            yield context
        closed = True

    class ReplayClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now + timedelta(seconds=61) if closed else now

    monkeypatch.setattr(owner, "_enrolled_queue", close_at_cutoff)
    monkeypatch.setattr(prepared, "datetime", ReplayClock)
    with pytest.raises(Refused, match=prepared.EXPIRED):
        owner.prepare_dispatch()
    assert _rows(owner) == before


def test_dispatch_intent_requires_booking(parked):
    parked.claim()
    before = _rows(parked)
    with pytest.raises(Refused, match=prepared.DISPATCH_INTENT_HELD):
        parked.prepare_dispatch()
    assert _rows(parked) == before


def test_dispatch_intent_allows_a_matching_elapsed_scheduler_lease(parked, monkeypatch):
    import dataclasses

    monkeypatch.setattr(parked.evidence, "product", dataclasses.replace(parked.evidence.product, wall_seconds=170))
    parked.claim()
    parked.reserve_product()
    now, window = parked.recheck()
    elapsed = now + timedelta(seconds=121)

    class ElapsedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return elapsed

    monkeypatch.setattr(prepared, "datetime", ElapsedClock)
    monkeypatch.setattr(parked, "recheck", lambda: (elapsed, window))
    result = parked.prepare_dispatch()
    assert not result["replayed"]
    assert parked.prepare_dispatch() == {**result, "replayed": True}


@pytest.fixture
def sender_clock(parked, monkeypatch):
    from dataclasses import replace

    now, window = parked.recheck()
    end = now + timedelta(minutes=8)
    parked.evidence.deadline_epoch_ms = int(end.timestamp() * 1000)
    parked.evidence.product = replace(parked.evidence.product, wall_seconds=400)
    clock = SimpleNamespace(now=now, window=(window[0], end))

    class FenceClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now

    monkeypatch.setattr(parked, "recheck", lambda: (clock.now, clock.window))
    monkeypatch.setattr(prepared, "datetime", FenceClock)
    return clock


@pytest.fixture
def prepared_sender(parked, sender_clock):
    parked.claim()
    parked.reserve_product()
    parked.prepare_dispatch()
    return parked, sender_clock


def _advance_to_lease_expiry(owner, clock):
    lease, = _rows(owner)["afo_leases"]
    clock.now = datetime.fromtimestamp(lease[3], UTC)


@pytest.fixture
def launch_effect_fixture(parked, sender_clock, monkeypatch):
    from forge_factory.reliability.policy import POLICY_PATH, load
    from forge_factory.reliability.store import CREStore

    authority = parked.root / "supervisor"
    authority.mkdir(mode=0o700)
    journal_path = authority / "incidents.sqlite3"
    journal = CREStore(journal_path)
    with journal.conn() as connection:
        connection.execute("PRAGMA journal_mode=DELETE")
    journal_path.chmod(0o600)
    parked.evidence.claim_custody = prepared._ClaimCustody(prepared._identity(authority.stat()), prepared._identity(journal_path.stat()))
    parked.evidence.detail = parked.root / "detail"
    parked.evidence.detail.mkdir(mode=0o700)
    parked.evidence.workspace.mkdir(mode=0o700)
    run = parked.evidence.workspace / ".forge-run"
    run.mkdir(mode=0o700)
    parked.evidence.file_hashes = (("graph", "a" * 64),)
    parked.claim()
    parked.reserve_product()
    parked.prepare_dispatch()
    _advance_to_lease_expiry(parked, sender_clock)

    @contextmanager
    def verified(*args, snapshot):
        for path in (run, parked.evidence.detail):
            with snapshot.directory(path):
                pass
        def recheck():
            snapshot.recheck()
            return sender_clock.window

        yield parked.evidence, parked.root_fd, recheck, parked.max_queued

    monkeypatch.setattr(prepared, "_prepared_worker_authority", verified)
    monkeypatch.setattr(prepared, "_pinned_cre_policy", lambda *args: load(POLICY_PATH))
    return parked, sender_clock, journal_path


def _launch_effect(owner):
    return prepared._prepared_private_launch_effect(owner.root, prepared.REPO_ROOT, owner.envelope, "fixture", SENDER_ONE)


def test_native_sender_refuses_legacy_before_fence_transfer(launch_effect_fixture):
    owner, _, journal = launch_effect_fixture
    before = _rows(owner)
    with pytest.raises(Refused, match=prepared.LAUNCH_AUTHORITY_UNVERIFIED):
        with prepared._prepared_private_launch_effect(owner.root, prepared.REPO_ROOT, owner.envelope, "fixture",
                                                      SENDER_ONE, require_witness=True):
            pytest.fail("Legacy manifest obtained a new send handoff")
    assert _rows(owner) == before
    assert _journal_counts(journal) == (0, 0)


def test_witness_cutoff_floors_the_exact_stored_real():
    # This stored REAL is slightly below the integer millisecond to which
    # binary floating-point multiplication rounds it.
    deadline = 1_800_000_000.004
    assert int(deadline * 1000) == 1_800_000_000_004
    grant = {"expires_at": "2027-01-15T08:01:00.000000+00:00"}
    evidence = SimpleNamespace(
        deadline_epoch_ms=1_800_000_010_000, worker_expiry_epoch_ms=1_800_000_020_000,
        product_authority=grant, worker_authority=grant,
    )
    projection = SimpleNamespace(reservation=SimpleNamespace(job={"deadline_epoch": deadline}))
    assert prepared._witness_cutoff_ms(evidence, projection) == 1_800_000_000_003


def test_witness_cutoff_floor_refuses_before_cre_write(launch_effect_fixture, monkeypatch):
    owner, clock, journal = launch_effect_fixture
    evidence = owner.evidence
    evidence.witness_required = True
    evidence.worker_output_id = (1, 2)
    evidence.worker_marker_sha256 = "a" * 64
    evidence.worker_expiry_epoch_ms = int(clock.window[1].timestamp() * 1000)
    files = {slot: b"fixture" for slot in ("policy", "signers", "grant", "signature")}
    files["revocations"] = None
    evidence.product_authority = prepared._pack_grant("AUTH-FIXTURE", "b" * 64, clock.window, files)
    evidence.worker_authority = prepared._pack_grant("AUTH-WORKER", "c" * 64, clock.window,
                                                      {**files, "manifest": b"fixture", "worker_policy": b"fixture"})
    # Model the REAL-deadline boundary where the precise send gate is still open,
    # while the witness's millisecond cutoff has already elapsed.
    _advance_to_lease_expiry(owner, clock)
    base = clock.now.replace(microsecond=clock.now.microsecond // 1000 * 1000)
    clock.now = max(clock.now, base + timedelta(microseconds=500))
    monkeypatch.setattr(prepared, "_witness_cutoff_ms", lambda *args: int(base.timestamp() * 1000))
    with pytest.raises(Refused, match=prepared.LAUNCH_AUTHORITY_UNVERIFIED):
        with _launch_effect(owner):
            pytest.fail("Out-of-window witness obtained a send handoff")
    assert _journal_counts(journal) == (0, 0)


def _journal_counts(path):
    with closing(sqlite3.connect(path)) as c:
        return tuple(c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                     for table in ("cre_side_effects", "cre_events"))


def test_committed_private_launch_handoff_can_be_used_only_once(launch_effect_fixture):
    from concurrent.futures import ThreadPoolExecutor

    owner, _, journal = launch_effect_fixture
    with _launch_effect(owner) as (binding, check):
        assert binding.preparation.send_fence_sha256 and binding.operations_epoch == owner.evidence.operations_epoch
        assert _journal_counts(journal) == (1, 1)
        active = _rows(owner)
        with ThreadPoolExecutor(max_workers=1) as other:
            with pytest.raises(Refused, match=prepared._HANDOFF_EXHAUSTED):
                other.submit(check).result(timeout=3)
        check()
        with pytest.raises(Refused, match=prepared._HANDOFF_EXHAUSTED):
            check()
    with pytest.raises(Refused, match=prepared.CLAIM_HELD), _launch_effect(owner):
        pytest.fail("a durable PENDING effect yielded another handoff")
    assert _rows(owner) == active


def test_private_launch_handoff_refuses_same_thread_reentry(launch_effect_fixture, monkeypatch):
    owner, _, journal = launch_effect_fixture
    original = prepared._verify_pending_launch
    with _launch_effect(owner) as (_, verify):
        def reenter(*args):
            with pytest.raises(Refused, match=prepared._HANDOFF_EXHAUSTED):
                verify()
            original(*args)

        monkeypatch.setattr(prepared, "_verify_pending_launch", reenter)
        verify()
    assert _journal_counts(journal) == (1, 1)


@pytest.mark.parametrize("damage", ["binding", "slot", "audit", "after-context"])
def test_private_handoff_rechecks_changed_inputs_and_consumes_failed_attempt(launch_effect_fixture, damage):
    owner, _, journal = launch_effect_fixture
    with _launch_effect(owner) as (_, check):
        if damage == "binding":
            path = owner.evidence.workspace / ".forge-run/durable-binding.json"
            original = path.read_bytes()
            path.rename(path.with_suffix(".old"))
            path.write_bytes(original)
            path.chmod(0o400)
            code = "PRIVATE_PRODUCT_BINDING_CUSTODY_CHANGED"
        elif damage == "slot":
            (owner.evidence.detail / "stages/intake.json").symlink_to("missing-receipt")
            code = prepared._STAGE_SLOT_CHANGED
        elif damage == "audit":
            with closing(sqlite3.connect(journal)) as c, c:
                trigger = c.execute("SELECT sql FROM sqlite_schema WHERE name='cre_events_no_update'").fetchone()[0]
                c.execute("DROP TRIGGER cre_events_no_update")
                c.execute("UPDATE cre_events SET record='{}'")
                c.execute(trigger)
            code = "PRIVATE_LAUNCH_AUDIT_CONFLICT"
        if damage != "after-context":
            with pytest.raises(Refused, match=code):
                check()
            with pytest.raises(Refused, match=prepared._HANDOFF_EXHAUSTED):
                check()
    with pytest.raises(Refused, match=prepared._HANDOFF_EXHAUSTED):
        check()


@pytest.mark.parametrize("hot", [False, True])
def test_private_journal_only_cleans_a_cold_rollback_name(launch_effect_fixture, hot):
    owner, _, journal = launch_effect_fixture
    sidecar = journal.with_name(journal.name + "-journal")
    raw = (b"nonzero!" if hot else bytes(8)) + bytes(512)
    sidecar.write_bytes(raw)
    sidecar.chmod(0o600)
    before = journal.read_bytes()
    if hot:
        with pytest.raises(Refused, match=prepared.JOURNAL_UNVERIFIED), _launch_effect(owner):
            pytest.fail("an untrusted sidecar yielded a handoff")
        assert sidecar.read_bytes() == raw and journal.read_bytes() == before
    else:
        with prepared._journal_custody(owner.root_fd, owner.evidence.claim_custody) as checked:
            checked.clear_cold_rollback()
        assert not sidecar.exists() and journal.read_bytes() == before


@pytest.mark.parametrize("boundary", ["before-commit", "before-product-wall", "after-commit", "known-expiry",
                                     "known-product-wall"])
def test_private_cre_launch_durability_boundaries(launch_effect_fixture, monkeypatch, boundary):
    from forge_factory.reliability.recovery import SideEffectJournal

    owner, clock, journal = launch_effect_fixture
    write = SideEffectJournal.begin_private_launch_in
    booking = json.loads(_rows(owner)["afo_product_jobs"][0][1])
    wall = datetime.fromtimestamp(booking["deadline_epoch"], UTC)
    if boundary in ("before-product-wall", "known-product-wall"):
        clock.now = wall - timedelta(seconds=10)

    def cross_product_wall():
        takeover = clock.now
        clock.now += timedelta(seconds=15)
        assert takeover < wall <= clock.now < clock.window[1]
        assert clock.now < takeover + timedelta(seconds=prepared._SCHEDULER_TTL)

    def intercept(connection, binding, check, cre_policy):
        checked = False

        def verify():
            nonlocal checked
            if checked and boundary == "before-commit":
                clock.now += timedelta(minutes=10)
            if checked and boundary == "before-product-wall":
                cross_product_wall()
            check()
            checked = True

        result = write(connection, binding, verify, cre_policy)
        if boundary == "after-commit":
            raise OSError(errno.EIO, "fixture lost SQLite COMMIT acknowledgment")
        if boundary == "known-expiry":
            clock.now += timedelta(minutes=10)
        if boundary == "known-product-wall":
            cross_product_wall()
        return result

    monkeypatch.setattr(SideEffectJournal, "begin_private_launch_in", staticmethod(intercept))
    code = prepared.CRE_COMMIT_UNKNOWN if boundary == "after-commit" else prepared.EXPIRED
    exception = queue.QueueError if boundary == "after-commit" else Refused
    with pytest.raises(exception, match=code), _launch_effect(owner):
        pytest.fail("abandoned launch boundary yielded a handoff")
    expected = (0, 0) if boundary in ("before-commit", "before-product-wall") else (1, 1)
    assert _journal_counts(journal) == expected


def test_private_cre_writer_refuses_substituted_live_rollback_inode(launch_effect_fixture, monkeypatch):
    owner, _, journal = launch_effect_fixture
    rollback = journal.with_name(journal.name + "-journal")
    original_schema = prepared._PrivateJournal.check_schema

    def replace_owned_sidecar(self, connection, **kwargs):
        original_schema(self, connection, **kwargs)
        if rollback.exists() and connection.in_transaction:
            content = rollback.read_bytes()
            rollback.rename(rollback.with_suffix(".held"))
            rollback.write_bytes(content)
            rollback.chmod(0o600)

    monkeypatch.setattr(prepared._PrivateJournal, "check_schema", replace_owned_sidecar)
    with pytest.raises(Refused, match=prepared.JOURNAL_UNVERIFIED), _launch_effect(owner):
        pytest.fail("a substituted live SQLite sidecar yielded a handoff")
    assert _journal_counts(journal) == (0, 0)


@pytest.mark.parametrize("fault", ["close", "directory-sync", "readback"])
def test_private_pending_commit_requires_actual_close_sync_and_readback(launch_effect_fixture, monkeypatch, fault):
    from forge_factory.reliability.recovery import SideEffectJournal

    owner, _, journal = launch_effect_fixture
    commit = SideEffectJournal.begin_private_launch_in
    connect = prepared._private_connection
    readback = prepared._verify_pending_launch
    sync = os.fsync
    journal_id = prepared._identity(journal.parent.stat())
    committed = False

    def observe_commit(*args):
        nonlocal committed
        result = commit(*args)
        committed = True
        return result

    @contextmanager
    def close_fault(path, expected, *, readonly=False):
        with connect(path, expected, readonly=readonly) as connection:
            yield connection
        if committed and fault == "close" and not readonly and path.name == journal.name:
            raise OSError(errno.EIO, "fixture lost SQLite close result")

    def sync_fault(fd):
        if committed and fault == "directory-sync" and prepared._identity(os.fstat(fd)) == journal_id:
            raise OSError(errno.EIO, "fixture lost CRE directory sync result")
        sync(fd)

    def readback_fault(*args):
        if committed and fault == "readback":
            raise sqlite3.OperationalError("fixture CRE readback unavailable")
        readback(*args)

    with monkeypatch.context() as scoped:
        scoped.setattr(SideEffectJournal, "begin_private_launch_in", staticmethod(observe_commit))
        scoped.setattr(prepared, "_private_connection", close_fault)
        scoped.setattr(os, "fsync", sync_fault)
        scoped.setattr(prepared, "_verify_pending_launch", readback_fault)
        with pytest.raises(queue.QueueError, match=prepared.CRE_COMMIT_UNKNOWN), _launch_effect(owner):
            pytest.fail("uncertain CRE durability yielded a handoff")
    assert _journal_counts(journal) == (1, 1)
    with pytest.raises(Refused, match=prepared.CLAIM_HELD), _launch_effect(owner):
        pytest.fail("restart retried a potentially committed launch")


@pytest.mark.parametrize("sync_before_loss", [False, True])
def test_private_product_binding_recovers_the_two_link_stage(tmp_path, monkeypatch, sync_before_loss):
    from forge_factory.afo import product_job

    binding = {"job_id": "fixture", "nonce": "original", "mission_id": "mission", "order_id": "order",
               "attempt_id": "attempt", "operations_epoch": 1}
    stage = tmp_path / product_job._BINDING_STAGE
    final = tmp_path / product_job._PRODUCT_BINDING
    with _directory(tmp_path) as directory:
        sync = os.fsync

        def lost_after_link(fd):
            if fd == directory and stage.exists() and final.exists():
                if sync_before_loss:
                    sync(fd)
                raise OSError(errno.EIO, "fixture lost final link response")
            sync(fd)

        with monkeypatch.context() as scoped:
            scoped.setattr(os, "fsync", lost_after_link)
            with pytest.raises(OSError, match="lost final link response"):
                product_job.install(tmp_path, binding, run_directory_fd=directory)
        identity = prepared._identity(final.stat())
        assert identity == prepared._identity(stage.stat()) and final.stat().st_nlink == 2
        synced_names = []

        def capture_sync(fd):
            if fd == directory:
                synced_names.append((stage.exists(), final.exists()))
            sync(fd)

        with monkeypatch.context() as scoped:
            scoped.setattr(os, "fsync", capture_sync)
            assert product_job.install(tmp_path, binding, run_directory_fd=directory) == identity
        assert synced_names == [(True, True), (False, True)]
        assert final.read_bytes() == prepared.canonical(binding) and final.stat().st_nlink == 1 and not stage.exists()


def test_sender_transfer_preserves_v11_schema():
    rows = prepared._prepared_queue_schema(11)
    result = hashlib.sha256(json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
    assert result == "0d9aaa270a49edf47591d7434358c72827beaa3838a51a63b29791b0e2b3980f"


def test_sender_transfer_advances_only_bound_lease_and_outbox_and_replays(prepared_sender):
    owner, clock = prepared_sender
    original = _rows(owner)
    with pytest.raises(Refused, match=prepared.SCHEDULER_BUSY):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == original
    _advance_to_lease_expiry(owner, clock)
    first, replayed = owner.acquire_send_fence(SENDER_ONE)
    assert not replayed and first["scheduler_epoch"] == 2 and first["previous_scheduler_epoch"] == 1
    assert first["order_version"] == first["previous_order_version"] + 1 and first["lease_epoch"] == 1
    assert first["scheduler_heartbeat_epoch"] == clock.now.timestamp()
    after = _rows(owner)
    assert {name for name in after if original[name] != after[name]} == {
        "afo_schema_version", "afo_work_orders", "afo_commands_outbox", "afo_leases", "afo_execution_evidence",
    }
    assert after["afo_schema_version"][-1][0] == 12
    assert owner.acquire_send_fence(SENDER_ONE) == (first, True)
    with pytest.raises(Refused, match=prepared.SCHEDULER_BUSY):
        owner.acquire_send_fence(SENDER_TWO)
    for action in (owner.claim, owner.reserve_product, owner.prepare_dispatch):
        with pytest.raises(Refused, match=prepared.CLAIM_HELD):
            action()
    assert owner.submit() == (first["order_id"], False)
    assert _rows(owner) == after
    _advance_to_lease_expiry(owner, clock)
    successor, replayed = owner.acquire_send_fence(SENDER_TWO)
    assert not replayed and successor["scheduler_epoch"] == 3
    assert successor["previous_fence_sha256"] == prepared.digest(first)
    assert (successor["job_id"], successor["nonce"], successor["lease_epoch"]) == (first["job_id"], first["nonce"], 1)
    final = _rows(owner)
    with pytest.raises(Refused, match=prepared.SCHEDULER_BUSY):
        owner.acquire_send_fence(SENDER_ONE)
    assert owner.acquire_send_fence(SENDER_TWO) == (successor, True)
    assert _rows(owner) == final


def test_sender_with_elapsed_lease_can_reacquire_with_new_epoch(prepared_sender):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    first, _ = owner.acquire_send_fence(SENDER_ONE)
    _advance_to_lease_expiry(owner, clock)
    later, replayed = owner.acquire_send_fence(SENDER_ONE)
    assert not replayed and later["scheduler_epoch"] == first["scheduler_epoch"] + 1


def test_sender_hold_when_clock_rewinds_behind_intent(prepared_sender):
    owner, clock = prepared_sender
    clock.now -= timedelta(seconds=1)
    before = _rows(owner)
    with pytest.raises(Refused, match=prepared.SEND_FENCE_HELD):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == before


@pytest.mark.parametrize("mutation", [
    "UPDATE afo_leases SET heartbeat_epoch=heartbeat_epoch+1",
    "UPDATE afo_leases SET owner_id='unproven-holder'",
    "UPDATE afo_leases SET epoch=epoch+1",
])
def test_sender_holds_when_persisted_predecessor_lease_changes(prepared_sender, mutation):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    with closing(sqlite3.connect(owner.path)) as c, c:
        c.execute(mutation)
    before = _rows(owner)
    with pytest.raises(Refused, match=prepared.SEND_FENCE_HELD):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == before


def test_sender_refuses_v12_migration_without_a_transfer(prepared_sender):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    with closing(sqlite3.connect(owner.path)) as c, c:
        c.execute("BEGIN IMMEDIATE")
        queue.Store._migrate(c, through=12)
    before = _rows(owner)
    with pytest.raises(Refused, match=prepared.SEND_FENCE_HELD):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == before


@pytest.mark.parametrize("damage", ["noncanonical", "wrong-type", "wrong-intent", "wrong-attempt", "wrong-predecessor"])
def test_sender_checks_the_transfer_record_beyond_its_stored_digest(prepared_sender, damage):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    receipt, _ = owner.acquire_send_fence(SENDER_ONE)
    if damage == "noncanonical":
        damaged = json.dumps(receipt, sort_keys=True)
    else:
        field, value = {
            "wrong-type": ("lease_epoch", True), "wrong-intent": ("intent_sha256", "0" * 64),
            "wrong-attempt": ("attempt_sha256", "0" * 64), "wrong-predecessor": ("previous_fence_sha256", "0" * 64),
        }[damage]
        damaged = prepared.canonical({**receipt, field: value}).decode()
    with closing(sqlite3.connect(owner.path)) as c, c:
        name = "afo_private_send_fence_update"
        sql = c.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()[0]
        c.execute(f"DROP TRIGGER {name}")
        c.execute("UPDATE afo_execution_evidence SET record=?,sha256=? WHERE kind GLOB 'PRIVATE_PREPARED_SEND_FENCE:*'",
                  (damaged, hashlib.sha256(damaged.encode()).hexdigest()))
        c.execute(sql)
    before = _rows(owner)
    with pytest.raises(Refused, match=prepared.SEND_FENCE_HELD):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == before


@pytest.mark.parametrize("name,mutation", [
    ("afo_private_order_parked_update", "UPDATE afo_work_orders SET version=version+1"),
    ("afo_private_outbox_update", "UPDATE afo_commands_outbox SET fencing_epoch=fencing_epoch+1"),
    ("afo_private_outbox_update", "UPDATE afo_commands_outbox SET payload=json_set(payload,'$.private_claim_sha256','wrong')"),
    ("afo_private_attempt_update", "UPDATE afo_attempts SET record=json_set(record,'$.factory_revision','wrong')"),
])
def test_sender_validates_each_frozen_queue_projection_on_reopen(prepared_sender, name, mutation):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    owner.acquire_send_fence(SENDER_ONE)
    with closing(sqlite3.connect(owner.path)) as c, c:
        sql = c.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()[0]
        c.execute(f"DROP TRIGGER {name}")
        c.execute(mutation)
        c.execute(sql)
    before = _rows(owner)
    with pytest.raises(Refused, match=prepared.SEND_FENCE_HELD):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == before


@pytest.mark.parametrize("field,value", [("job_id", "wrong"), ("execution_id", "wrong"), ("schema", "wrong"),
                                         ("intent_revision", 1), ("scheduler_epoch", 2)])
def test_sender_sql_insert_joins_the_exact_intent_after_lease_acquisition(prepared_sender, monkeypatch, field, value):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    before = _rows(owner)
    acquire = queue.Store._acquire_lease_in

    def damage_intent(connection, *args):
        epoch = acquire(connection, *args)
        name = "afo_private_send_fence_update"
        sql = connection.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()[0]
        connection.execute(f"DROP TRIGGER {name}")
        connection.execute("UPDATE afo_execution_evidence SET record=json_set(record,?,?) WHERE kind=?",
                           ("$." + field, value, prepared._DISPATCH_INTENT_KIND))
        connection.execute(sql)
        return epoch

    monkeypatch.setattr(queue.Store, "_acquire_lease_in", staticmethod(damage_intent))
    with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_ROUTE_FENCED"):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == before


def test_sender_replay_checks_lease_at_queue_descriptor_close(prepared_sender, monkeypatch):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    fence, _ = owner.acquire_send_fence(SENDER_ONE)
    before = _rows(owner)
    enroll = owner._enrolled_queue

    @contextmanager
    def close_at_expiry():
        with enroll() as opened:
            yield opened
        clock.now = datetime.fromtimestamp(fence["scheduler_expires_epoch"], UTC)

    monkeypatch.setattr(owner, "_enrolled_queue", close_at_expiry)
    with pytest.raises(Refused, match=prepared.EXPIRED):
        owner.acquire_send_fence(SENDER_ONE)
    assert _rows(owner) == before


@pytest.mark.parametrize("statement", [
    "DELETE FROM afo_execution_evidence WHERE kind GLOB 'PRIVATE_PREPARED_SEND_FENCE:*'",
    "UPDATE afo_execution_evidence SET sha256='other' WHERE kind GLOB 'PRIVATE_PREPARED_SEND_FENCE:*'",
    "INSERT OR REPLACE INTO afo_execution_evidence SELECT job_id,kind,'{}',sha256 FROM afo_execution_evidence"
    " WHERE kind GLOB 'PRIVATE_PREPARED_SEND_FENCE:*'",
    "INSERT OR REPLACE INTO afo_execution_evidence(rowid,job_id,kind,record,sha256)"
    " SELECT rowid,'unrelated','different','{}',sha256 FROM afo_execution_evidence WHERE kind GLOB 'PRIVATE_PREPARED_SEND_FENCE:*'",
    "UPDATE OR REPLACE afo_execution_evidence SET rowid=(SELECT rowid FROM afo_execution_evidence"
    " WHERE kind GLOB 'PRIVATE_PREPARED_SEND_FENCE:*') WHERE job_id='unrelated'",
    "INSERT OR REPLACE INTO afo_execution_evidence SELECT job_id,kind,'{}',sha256 FROM afo_execution_evidence"
    " WHERE kind='PRIVATE_PREPARED_DISPATCH_INTENT'",
    "UPDATE afo_work_orders SET version=version+1,fencing_epoch=fencing_epoch+1",
    "UPDATE afo_commands_outbox SET fencing_epoch=fencing_epoch+1",
])
def test_sender_sql_guards_protect_the_new_fence_and_intent(prepared_sender, statement):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    owner.acquire_send_fence(SENDER_ONE)
    with closing(sqlite3.connect(owner.path)) as c, c:
        c.execute("PRAGMA recursive_triggers=OFF")
        c.execute("INSERT INTO afo_execution_evidence VALUES ('unrelated','ordinary','{}','fixture')")
        with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_ROUTE_FENCED"):
            c.execute(statement)


@pytest.mark.parametrize("error", ["clock", "wall", "partial", "before-commit", "after-commit"])
def test_sender_transfer_commit_outcomes(prepared_sender, monkeypatch, error):
    owner, clock = prepared_sender
    _advance_to_lease_expiry(owner, clock)
    transfer = prepared._PrivateSendFence.transfer
    acquire_lease = queue.Store._acquire_lease_in
    sync = os.fsync
    before = _rows(owner)

    def interrupt(*args, **kwargs):
        result = transfer(*args, **kwargs)
        if error == "clock":
            clock.now = clock.window[1]
        elif error == "wall":
            clock.now += timedelta(seconds=300)
        elif error == "before-commit":
            raise Refused(prepared.SEND_FENCE_HELD)
        return result

    def interrupt_lease(*args, **kwargs):
        epoch = acquire_lease(*args, **kwargs)
        if error == "partial":
            raise Refused(prepared.SEND_FENCE_HELD)
        return epoch

    def sync_failure(fd):
        if error == "after-commit" and fd == owner.directory:
            raise OSError(errno.EIO, "fixture lost post-commit filesystem acknowledgment")
        return sync(fd)

    with monkeypatch.context() as scoped:
        scoped.setattr(prepared._PrivateSendFence, "transfer", interrupt)
        scoped.setattr(queue.Store, "_acquire_lease_in", staticmethod(interrupt_lease))
        scoped.setattr(os, "fsync", sync_failure)
        if error == "after-commit":
            with pytest.raises(queue.QueueError, match=prepared.COMMIT_UNKNOWN):
                owner.acquire_send_fence(SENDER_ONE)
        else:
            expected = prepared.EXPIRED if error in ("clock", "wall") else prepared.SEND_FENCE_HELD
            with pytest.raises(Refused, match=expected):
                owner.acquire_send_fence(SENDER_ONE)
    if error == "after-commit":
        assert owner.acquire_send_fence(SENDER_ONE)[1] is True
    else:
        assert _rows(owner) == before


def test_private_product_booking_uses_the_same_claim_and_replays_read_only(parked):
    claim = parked.claim()
    before = _rows(parked)
    result = parked.reserve_product()
    assert result == {"status": "RESERVED", "order_id": claim["order_id"], "attempt_id": claim["attempt_id"],
                      "job_id": result["job_id"], "nonce": claim["nonce"], "lease_epoch": 1, "replayed": False}
    after = _rows(parked)
    changed = {"afo_product_jobs", "afo_mission_executions", "afo_execution_liveness", "afo_resource_ownership"}
    assert {name for name in after if before[name] != after[name]} == changed
    assert all(len(after[name]) == 1 for name in changed)
    job = json.loads(after["afo_product_jobs"][0][1])
    assert job["model"] == "fixture-author" and job["profile"] == "fixture-profile"
    assert job["deadline_epoch"] == before["afo_work_orders"][0][10] + 60
    assert not parked.evidence.workspace.exists()
    assert parked.reserve_product() == {**result, "replayed": True}
    assert _rows(parked) == after


def test_private_product_refuses_to_book_an_unclaimed_order(parked):
    before = _rows(parked)
    with pytest.raises(Refused, match=prepared.CLAIM_HELD):
        parked.reserve_product()
    assert _rows(parked) == before


@pytest.mark.parametrize("anomaly,code", [
    ("orphan_generation", prepared.RESERVATION_HELD),
    ("orphan_execution", prepared.RESERVATION_HELD),
    ("other_inference_owner", "INFERENCE_EXECUTION_BUSY"),
])
def test_private_booking_refuses_conflicting_resource_records(parked, anomaly, code):
    parked.claim()
    with closing(sqlite3.connect(parked.path)) as c, c:
        if anomaly == "orphan_execution":
            c.execute("INSERT INTO afo_mission_executions VALUES ('extra','fixture','PRODUCT','{}')")
        else:
            c.execute("INSERT INTO afo_resource_ownership VALUES (?,?,1,'{}')",
                      ("generation" if anomaly == "orphan_generation" else "inference", "fixture"))
    before = _rows(parked)
    with pytest.raises(Refused, match=code):
        parked.reserve_product()
    assert _rows(parked) == before


@pytest.mark.parametrize("corruption", [
    "DELETE FROM afo_resource_ownership WHERE resource='inference'",
    "UPDATE afo_execution_liveness SET record=json_set(record,'$.revision',2)",
    "UPDATE afo_mission_executions SET record=json_set(record,'$.charge',json('true'))",
    "UPDATE afo_mission_executions SET record=json_set(record,'$.created_at','2000-01-01T00:00:00Z')",
    "INSERT INTO afo_request_ledger VALUES ('unknown','does-not-match','does-not-match','RESERVED','{}')",
])
def test_private_booking_never_repairs_an_incomplete_or_advanced_projection(parked, corruption):
    parked.claim()
    parked.reserve_product()
    with closing(sqlite3.connect(parked.path)) as c, c:
        c.execute(corruption)
    before = _rows(parked)
    with pytest.raises(Refused, match=prepared.RESERVATION_HELD):
        parked.reserve_product()
    assert _rows(parked) == before


@pytest.fixture(params=["booking", "dispatch"])
def private_boundary(request, parked):
    parked.claim()
    if request.param == "dispatch":
        parked.reserve_product()
        return parked, parked.prepare_dispatch, prepared.prepare_private_dispatch, "DISPATCH_INTENT_RECORDED"
    return parked, parked.reserve_product, prepared.reserve_prepared_product, "RESERVED"


@pytest.mark.parametrize("cutoff", ["signed", "wall"])
def test_private_boundary_rolls_back_if_expired_at_final_verification(private_boundary, monkeypatch, cutoff):
    parked, action, _, status = private_boundary
    before = _rows(parked)
    projection = prepared._PrivateReservation._projection
    now, window = parked.recheck()
    projection_read = False

    def final_read(self, connection, **kwargs):
        nonlocal projection_read
        result = projection(self, connection, **kwargs)
        projection_read = result[0 if status == "RESERVED" else 2] is not None
        return result

    def verify():
        if projection_read and cutoff == "signed":
            raise Refused(prepared.EXPIRED)
        return (now + timedelta(seconds=61) if projection_read else now), window

    monkeypatch.setattr(parked, "recheck", verify)
    monkeypatch.setattr(prepared._PrivateReservation, "_projection", final_read)
    with pytest.raises(Refused, match=prepared.EXPIRED):
        action()
    assert _rows(parked) == before


@pytest.mark.parametrize("error_boundary", ["commit", "close", "fsync"])
def test_private_boundary_recovers_unknown_commit_or_cleanup(private_boundary, monkeypatch, error_boundary):
    parked, action, _, _ = private_boundary
    open_connection, fsync = prepared._private_connection, os.fsync

    @contextmanager
    def connection_fault(*args, **kwargs):
        with open_connection(*args, **kwargs) as connection:
            class Connection:
                def __getattr__(self, name):
                    return getattr(connection, name)

                def execute(self, sql, parameters=()):
                    result = connection.execute(sql, parameters)
                    if sql == "COMMIT" and error_boundary == "commit":
                        raise sqlite3.OperationalError("fixture lost COMMIT response")
                    return result

            yield Connection()
        if error_boundary == "close":
            raise OSError(errno.EIO, "fixture connection close failure")

    def directory_fault(fd):
        if error_boundary == "fsync" and fd == parked.directory:
            raise OSError(errno.EIO, "fixture directory sync failure")
        return fsync(fd)

    with monkeypatch.context() as scoped:
        scoped.setattr(prepared, "_private_connection", connection_fault)
        scoped.setattr(os, "fsync", directory_fault)
        with pytest.raises(queue.QueueError, match=prepared.COMMIT_UNKNOWN):
            action()
    committed = _rows(parked)
    assert len(committed["afo_product_jobs"]) == 1
    assert action()["replayed"] is True
    assert _rows(parked) == committed


def test_private_boundary_commit_can_finish_after_wall_cutoff_but_replay_refuses(private_boundary, monkeypatch):
    parked, action, _, status = private_boundary
    now, window = parked.recheck()
    open_connection = prepared._private_connection
    late = False

    @contextmanager
    def delayed_commit(*args, **kwargs):
        with open_connection(*args, **kwargs) as connection:
            class Connection:
                def __getattr__(self, name):
                    return getattr(connection, name)

                def execute(self, sql, parameters=()):
                    nonlocal late
                    result = connection.execute(sql, parameters)
                    if sql == "COMMIT":
                        late = True
                    return result

            yield Connection()

    def verify():
        return (now + timedelta(seconds=61) if late else now), window

    monkeypatch.setattr(parked, "recheck", verify)
    monkeypatch.setattr(prepared, "_private_connection", delayed_commit)
    result = action()
    assert result["status"] == status and not result["replayed"] and late
    before = _rows(parked)
    with pytest.raises(Refused, match=prepared.EXPIRED):
        action()
    assert _rows(parked) == before


def test_private_boundary_checks_replay_expiry_after_queue_close(private_boundary, monkeypatch):
    parked, action, _, _ = private_boundary
    action()
    now, _ = parked.recheck()
    fsync = os.fsync
    late = False

    def synchronized(fd):
        nonlocal late
        result = fsync(fd)
        if fd == parked.directory:
            late = True
        return result

    class ReplayClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now + timedelta(seconds=61) if late else now

    before = _rows(parked)
    monkeypatch.setattr(prepared, "datetime", ReplayClock)
    monkeypatch.setattr(os, "fsync", synchronized)
    with pytest.raises(Refused, match=prepared.EXPIRED):
        action()
    assert _rows(parked) == before


def test_private_boundary_reports_unknown_when_authority_teardown_fails(private_boundary, monkeypatch):
    parked, action, public_action, _ = private_boundary

    @contextmanager
    def authority(*args):
        yield parked.evidence, parked.root_fd, parked.recheck, parked.max_queued
        raise OSError(errno.EIO, "fixture authority close failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(prepared, "_prepared_claim_authority", authority)
        with pytest.raises(queue.QueueError, match=prepared.COMMIT_UNKNOWN):
            public_action(parked.root, None, parked.envelope, "fixture")
    before = _rows(parked)
    assert action()["replayed"] is True
    assert _rows(parked) == before


@pytest.fixture
def offline_booking(parked, tmp_path, monkeypatch):
    """A renamed copy of a private store. An ordinary open refuses it by its tables; the tests below switch that
    first check off to show that the product routes refuse the private job on their own as well."""
    import shutil

    parked.claim()
    booking = parked.reserve_product()
    path = tmp_path / "offline-afo.sqlite3"
    shutil.copyfile(parked.path, path)
    with pytest.raises(queue.QueueError, match="^PRIVATE_PREPARED_ROUTE_REQUIRED$"):
        queue.Store(path)
    monkeypatch.setattr(queue, "_require_ordinary_schema", lambda c: None)
    return queue.Store(path, must_exist=True), booking


def test_private_product_refuses_generic_terminal_and_release_paths(offline_booking):
    from forge_factory.afo.mission_ledger import MissionLedger

    store, booking = offline_booking
    executions = Executions(store)
    job = booking["job_id"]
    with store.tx() as c:
        lifecycle = tuple(c.execute("SELECT holder,epoch FROM afo_resource_ownership WHERE resource='inference'").fetchone())
    for action in (lambda: executions.reconcile(job, None, cancel=True),
                   lambda: executions.observed_terminal(job), lambda: executions.settle_observed_terminal(job),
                   lambda: executions._save_evidence(job, "QUIESCENCE", {}),
                   lambda: MissionLedger(store).release_inference(job, proof={})):
        with pytest.raises(Refused, match="PRIVATE_PREPARED_SETTLEMENT_REQUIRED"):
            action()
    with store.tx() as c:
        assert not c.execute("SELECT 1 FROM afo_execution_evidence WHERE kind='QUIESCENCE'").fetchone()
        assert tuple(c.execute("SELECT holder,epoch FROM afo_resource_ownership WHERE resource='inference'").fetchone()) == lifecycle


@pytest.mark.parametrize("family, address", [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")])
def test_private_provider_requires_exclusive_nonlistening_port(monkeypatch, family, address):
    monkeypatch.setattr(sender, "_verify_venue", lambda instance: True)
    instance = SimpleNamespace(network_namespace=os.readlink("/proc/self/ns/net"), base_url="http://127.0.0.1:1")
    with socket.socket(family, socket.SOCK_STREAM) as occupied:
        try:
            occupied.bind((address, 0))
        except OSError as exc:
            if family == socket.AF_INET6 and exc.errno in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT):
                pytest.skip("IPv6 loopback is unavailable")
            raise
        occupied.listen()
        port = occupied.getsockname()[1]
        evidence = SimpleNamespace(instance=instance, denied_provider_url=f"http://127.0.0.1:{port}/v1")
        with ExitStack() as stack, pytest.raises(Refused, match="(DENIED_PORT|PROVIDER_QUIESCENCE)"):
            sender._reserve_quiescent_provider(stack, evidence)

    with ExitStack() as stack, socket.socket() as peer:
        peer.bind(("127.0.0.1", 0))
        peer.listen()
        instance.base_url = f"http://127.0.0.1:{peer.getsockname()[1]}"
        proof, verify = sender._reserve_quiescent_provider(stack, evidence)
        assert proof == {"namespace": instance.network_namespace, "address": "127.0.0.1", "port": port,
                         "ipv6_state": "RESERVED", "active_sockets": 0}
        with socket.socket(family, socket.SOCK_STREAM) as competitor:
            with pytest.raises(OSError) as exc:
                competitor.bind((address, port))
            assert exc.value.errno == errno.EADDRINUSE
        verify()
    with pytest.raises(Refused, match="PROVIDER_QUIESCENCE"):
        verify()


def test_private_provider_tcp_snapshot_checks_remote_port_and_ipv6_disablement(tmp_path, monkeypatch):
    sockets = tmp_path / "tcp"
    sockets.write_text("sl local_address rem_address st\n 0: 0100007F:FFFF 0100007F:4242 02\n")
    with pytest.raises(Refused, match="PROVIDER_QUIESCENCE"):
        sender._check_tcp_table(sockets, 4, 0x4242, ipv6_configured=False)
    sockets.write_text("sl local_address rem_address st\n 0: 0100007F:FFFF 0100007F:4242 XX\n")
    with pytest.raises(Refused, match="PROVIDER_QUIESCENCE"):
        sender._check_tcp_table(sockets, 4, 54321, ipv6_configured=False)

    disable_flag = tmp_path / "disable_ipv6"
    monkeypatch.setattr(sender, "_LO_IPV6_DISABLED", disable_flag)
    disable_flag.write_text("1\n")
    tcp6 = tmp_path / "tcp6"
    assert sender._check_tcp_table(tcp6, 6, 54321, ipv6_configured=False) is False
    with pytest.raises(Refused, match="PROVIDER_QUIESCENCE"):
        sender._check_tcp_table(tcp6, 6, 54321, ipv6_configured=True)
    disable_flag.write_text("0\n")
    with pytest.raises(Refused, match="PROVIDER_QUIESCENCE"):
        sender._check_tcp_table(tcp6, 6, 54321, ipv6_configured=False)


@pytest.mark.parametrize("route", ["explicit", "request_rebound", "confirmed_header", "unadopted_header", "missing_product", "changed_projection"])
def test_private_product_gateway_refuses_before_measurement_or_adoption(offline_booking, tmp_path, monkeypatch, route):
    import asyncio
    import httpx

    from forge_factory import llm_gateway
    from forge_factory.afo import provider_recovery
    from forge_factory.afo.execution_lifecycle import Executions
    from forge_factory.fabro import client as fabro
    from forge_factory.lrtx import request_measurement

    store, booked = offline_booking
    lookups = []

    def unexpected(*args, **kwargs):
        pytest.fail("A private product reached provider discovery, measurement, generation or legacy adoption")

    def get_run(native_id):
        lookups.append(native_id)
        return {"labels": {"afo_agent": booked["job_id"], "afo_nonce": booked["nonce"]}}

    monkeypatch.setattr(queue, "Store", lambda: store)
    monkeypatch.setattr(provider_recovery, "current_instance", unexpected)
    monkeypatch.setattr(request_measurement, "measure", unexpected)
    monkeypatch.setattr(Executions, "adopt", unexpected)
    monkeypatch.setattr(fabro, "load_token", lambda: "fixture")
    monkeypatch.setattr(fabro, "FabroClient", lambda **kwargs: SimpleNamespace(get_run=get_run, close=lambda: None))
    monkeypatch.setenv("FORGE_DURABLE_NATIVE_HEADER", "1")
    monkeypatch.setenv("FORGE_GATEWAY_ROUTES", json.dumps({"fixture-author": "http://offline"}))
    monkeypatch.setenv("FORGE_GATEWAY_REQUEST_MEASUREMENT", json.dumps({"fixture-author": request_measurement.METHOD}))
    monkeypatch.delenv("FORGE_GATEWAY_REQUIRE_GPU", raising=False)
    monkeypatch.delenv("FORGE_GATEWAY_MAX_INFLIGHT", raising=False)

    if route not in ("explicit", "request_rebound"):
        with store.tx() as c:
            live = Executions._get_in(c, booked["job_id"])
            live.update(admission_state="DISPATCH_INTENT_RECORDED", execution_liveness="POSSIBLY_LIVE",
                        identity_state="UNCONFIRMED")
            if route in ("confirmed_header", "changed_projection"):
                live.update(identity_state="CONFIRMED", execution_liveness="LIVE", native_run_ids=["fixture-native"])
            if route == "changed_projection":
                ordinary_id = "afo-product-ordinary-fixture"
                ordinary = {"job_id": ordinary_id, "order_id": "unmarked-order"}
                c.execute("INSERT INTO afo_product_jobs VALUES (?,?)", (ordinary_id, json.dumps(ordinary)))
                live["job_id"] = ordinary_id
            if route == "missing_product":
                c.execute("DELETE FROM afo_product_jobs WHERE job_id=?", (booked["job_id"],))
            c.execute("UPDATE afo_execution_liveness SET record=? WHERE job_id=?", (json.dumps(live), booked["job_id"]))

    body = {"model": "fixture-author", "messages": [{"role": "user", "content": "fixture"}], "max_tokens": 1}
    headers = {}
    if route in ("explicit", "request_rebound"):
        binding = {"job_id": booked["job_id"], "nonce": booked["nonce"], "request_id": "fixture-request"}
        if route == "request_rebound":
            ordinary_id = "afo-product-ordinary-fixture"
            with store.tx() as c:
                ordinary = {"job_id": ordinary_id, "order_id": "unmarked-order"}
                c.execute("INSERT INTO afo_product_jobs VALUES (?,?)", (ordinary_id, json.dumps(ordinary)))
                private_job = json.loads(c.execute("SELECT record FROM afo_product_jobs WHERE job_id=?",
                                                   (booked["job_id"],)).fetchone()[0])
                reserved = {**binding, "mission_id": private_job["mission_id"]}
                c.execute("INSERT INTO afo_request_ledger VALUES (?,?,?,'RESERVED',?)",
                          (reserved["request_id"], reserved["mission_id"], reserved["job_id"], json.dumps(reserved)))
            binding["job_id"] = ordinary_id
        body["forge_execution"] = binding
    else:
        headers["x-session-id"] = "fixture-native"

    async def send():
        app = llm_gateway.create_app("http://offline", tmp_path / "meter.jsonl", transport=httpx.MockTransport(unexpected))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
            return await client.post("/v1/chat/completions", json=body, headers=headers)

    response = asyncio.run(send())
    expected = {
        "missing_product": "PRODUCT_JOB_UNBOUND",
        "changed_projection": "NATIVE_REQUEST_IDENTITY_UNCONFIRMED",
    }.get(route, "PRIVATE_PREPARED_INFERENCE_REFUSED")
    assert response.status_code == 429 and response.json() == {"error": {"type": expected}}
    assert lookups == (["fixture-native"] if route in ("unadopted_header", "missing_product") else [])
    with store.tx() as c:
        states = [row[0] for row in c.execute("SELECT state FROM afo_request_ledger")]
        assert states == (["RESERVED"] if route == "request_rebound" else [])


def test_private_model_start_checks_the_persisted_request_before_caller_supplied_job(offline_booking, monkeypatch):
    from forge_factory.afo import provider_recovery, request_admission
    from forge_factory.afo.mission_ledger import MissionLedger

    store, booked = offline_booking
    binding = {"job_id": booked["job_id"], "nonce": booked["nonce"], "request_id": "fixture-request"}

    def unexpected(*args, **kwargs):
        pytest.fail("Private request reached provider discovery or authorization")

    monkeypatch.setattr(provider_recovery, "current_instance", unexpected)
    with pytest.raises(Refused, match="PRIVATE_PREPARED_INFERENCE_REFUSED"):
        request_admission.reserve(store, binding, {})
    with store.tx() as c:
        job = json.loads(c.execute("SELECT record FROM afo_product_jobs").fetchone()[0])
        record = {"job_id": job["job_id"], "mission_id": job["mission_id"], "request_id": binding["request_id"]}
        c.execute("INSERT INTO afo_request_ledger VALUES (?,?,?,'RESERVED',?)",
                  (record["request_id"], record["mission_id"], record["job_id"], json.dumps(record)))
    other_binding = {**binding, "job_id": "fixture-other-job"}
    with pytest.raises(Refused, match="PRIVATE_PREPARED_INFERENCE_REFUSED"):
        request_admission.reserve(store, other_binding, {})
    with pytest.raises(Refused, match="PRIVATE_PREPARED_INFERENCE_REFUSED"):
        request_admission.start(store, {**record, "job_id": "fixture-other-job"}, {})
    with pytest.raises(Refused, match="PRIVATE_PREPARED_INFERENCE_REFUSED"):
        MissionLedger(store).start_request(record["request_id"], authorize=unexpected)
    with store.tx() as c:
        assert c.execute("SELECT state FROM afo_request_ledger").fetchone()[0] == "RESERVED"


def test_private_target_credentials_and_environment(tmp_path, monkeypatch):
    root = tmp_path / "scope"
    storage = root / "storage"
    home = root / "cli-home"
    config = home / ".fabro"
    for path in (root, storage, home, config):
        path.mkdir(mode=0o700)
    instance = SimpleNamespace(storage=str(storage), base_url="http://127.0.0.1:6789")

    def private_file(path, content):
        path.write_text(content)
        path.chmod(0o600)

    secret = "fabro_dev_fixture"
    servers = {instance.base_url: {"kind": "dev-token", "token": secret, "logged_in_at": "2026-01-01T00:00:00Z"}}
    private_file(storage / "server.env", f"SESSION_SECRET=fixture\nFABRO_DEV_TOKEN={secret}\n")
    auth_file = config / "auth.json"
    private_file(auth_file, json.dumps({"servers": servers}))
    private_file(config / "settings.toml", f'_version = 1\n[cli.target]\ntype = "http"\nurl = "{instance.base_url}/api/v1"\n')
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:7777")
    monkeypatch.setenv("FABRO_DEV_TOKEN", "ambient_credential")
    snapshot = prepared._Snapshot(root)
    token, environment = sender._credentials(snapshot, instance)
    assert token == secret
    assert environment == {"HOME": str(home), "FORGE_FABRO_HOME": str(home), "PATH": sender.os.environ["PATH"],
                           "FABRO_SERVER": instance.base_url + "/api/v1", "LANG": "C.UTF-8",
                           "FABRO_NO_UPGRADE_CHECK": "1", "FABRO_TELEMETRY": "off"}
    servers["http://127.0.0.1:6788"] = servers[instance.base_url]
    private_file(auth_file, json.dumps({"servers": servers}))
    with pytest.raises(Refused, match=sender._CREDENTIAL):
        sender._credentials(prepared._Snapshot(root), instance)
    with pytest.raises(Refused, match=sender._CREDENTIAL):
        snapshot.recheck()


def test_detached_cli_exec_uses_the_retained_inode(tmp_path):
    binary = tmp_path / "binary"
    shutil.copyfile("/usr/bin/true", binary)
    binary.chmod(0o700)
    info = binary.stat()
    instance = SimpleNamespace(executable=str(binary), executable_id=(info.st_dev, info.st_ino),
                               executable_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
    with ExitStack() as stack:
        fd, _ = sender._pin_cli(stack, instance)
        binary.rename(tmp_path / "original")
        shutil.copyfile("/usr/bin/false", binary)
        binary.chmod(0o700)
        assert sender._run_cli([str(binary)], fd, tmp_path, {}, sender._deadline(2, *sender._clock())) is None


def test_cli_timeout_reaps_its_own_process(tmp_path):
    binary = Path("/usr/bin/sleep")
    with binary.open("rb") as stream:
        deadline = sender._deadline(0.1, *sender._clock())
        assert sender._run_cli([str(binary), "20"], stream.fileno(), tmp_path, {}, deadline) == "PRIVATE_FABRO_CLI_TIMEOUT"
    binary = Path("/usr/bin/false")
    with binary.open("rb") as stream:
        deadline = sender._deadline(1, *sender._clock())
        assert sender._run_cli([str(binary)], stream.fileno(), tmp_path, {}, deadline) == "PRIVATE_FABRO_CLI_EXIT"


def test_original_namespace_must_match():
    foreign = SimpleNamespace(pid=os.getpid(), network_namespace="net:[0]")
    with pytest.raises(Refused, match=sender._VENUE):
        sender._verify_venue(foreign)


def test_native_cli_reuses_kernel_pidfd_when_python_binding_is_missing(tmp_path, monkeypatch):
    monkeypatch.delattr(os, "pidfd_open", raising=False)
    sender._verify_cli_process_handle()
    binary = Path("/usr/bin/true")
    with binary.open("rb") as stream:
        assert sender._run_cli([str(binary)], stream.fileno(), tmp_path, {}, sender._deadline(2, *sender._clock())) is None


def test_native_cli_refuses_venue_without_kernel_pidfd(monkeypatch):
    def unavailable(pid):
        raise OSError(errno.ENOSYS, "kernel process handle unavailable")

    monkeypatch.setattr(sender.pidfd, "open_pid", unavailable)
    with pytest.raises(Refused, match=sender._VENUE):
        sender._verify_cli_process_handle()

    @contextmanager
    def launch_effect(*args, before_pending, **kwargs):
        before_pending(SimpleNamespace(instance=object()), object(), object())
        pytest.fail("Unsupported kernel process handle entered the pending send")
        yield

    monkeypatch.setattr(sender, "_prepared_private_launch_effect", launch_effect)
    monkeypatch.setattr(sender, "_verify_venue", lambda instance: True)
    monkeypatch.setattr(sender.subprocess, "Popen", lambda *a, **k: pytest.fail("Unsupported kernel spawned a CLI"))
    with pytest.raises(Refused, match=sender._VENUE):
        sender.dispatch_private_native(object(), object(), object(), object())


def test_cli_readiness_at_expiry_still_terminates_group_before_reap(monkeypatch, tmp_path):
    remaining = iter((0.25, 0.25, 0))
    actions = []
    watcher = SimpleNamespace(register=lambda *args: None, poll=lambda timeout: [(18, sender.select.POLLIN)])
    process = SimpleNamespace(pid=43, wait=lambda: actions.append("reap"))
    monkeypatch.setattr(sender, "_remaining", lambda deadline: next(remaining))
    monkeypatch.setattr(sender.select, "poll", lambda: watcher)
    monkeypatch.setattr(sender.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(sender.pidfd, "open_pid", lambda pid: 18)
    monkeypatch.setattr(sender, "os", SimpleNamespace(close=lambda fd: None,
                                                     killpg=lambda pid, signal: actions.append(("kill", pid, signal))))
    assert sender._run_cli(["fabro"], 17, tmp_path, {}, (1, 1)) == "PRIVATE_FABRO_CLI_TIMEOUT"
    assert actions == [("kill", 43, sender.signal.SIGKILL), "reap"]


def test_cli_exhausted_absolute_deadline_prevents_spawn(monkeypatch, tmp_path):
    def unexpected(*args, **kwargs):
        pytest.fail("Expired send spawned a CLI")

    monkeypatch.setattr(sender.subprocess, "Popen", unexpected)
    assert sender._run_cli(["fabro"], 17, tmp_path, {}, (0, 0)) == sender.EXPIRED


def test_spawn_delay_exhausts_child_gate_before_fabro_exec(tmp_path, monkeypatch):
    marker = tmp_path / "launched"
    binary = tmp_path / "command"
    binary.write_text('#!/bin/sh\n: > "$1"\n')
    binary.chmod(0o700)
    original = sender.subprocess.Popen

    def delayed(*args, **kwargs):
        time.sleep(0.13)
        process = original(*args, **kwargs)
        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)
        return process

    monkeypatch.setattr(sender.subprocess, "Popen", delayed)
    with binary.open("rb") as stream:
        deadline = sender._deadline(0.1, *sender._clock())
        assert sender._run_cli([str(binary), str(marker)], stream.fileno(), tmp_path, {}, deadline) == "PRIVATE_FABRO_CLI_TIMEOUT"
    assert not marker.exists()


def test_post_send_observation_tolerates_transient_catalog_registration_and_ambiguous_exit(monkeypatch):
    observed = SimpleNamespace(run_id="independent-catalog")
    sequence = iter((Refused("PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE"), None, observed))

    def observe(*args, **kwargs):
        state = next(sequence)
        if isinstance(state, Refused):
            raise state
        return state

    monkeypatch.setattr(sender, "observe_run", observe)
    monkeypatch.setattr(sender, "time", SimpleNamespace(sleep=lambda delay: None))
    assert sender._observe_after_send(None, None, "credential", "PRIVATE_FABRO_EXEC_UNCONFIRMED") == (observed, None)


def test_native_conductor_exit_codes_are_scoped(monkeypatch, tmp_path, capsys):
    envelope = tmp_path / "envelope.json"
    monkeypatch.setattr("forge_factory.afo.private_prepared_launch.read_prepared_envelope", lambda path: {"scope": "test"})
    args = ["--private-prepared-root", str(tmp_path), "--private-envelope", str(envelope),
            "--private-worker-grant", "grant", "--max-cycles", "1", "--dispatch-private-native"]
    result = {"status": "SETTLEMENT_REQUIRED", "reason": "stub"}
    monkeypatch.setattr(sender, "dispatch_private_native", lambda *args: result)
    assert conductor.main(args) == 2
    assert json.loads(capsys.readouterr().out) == result
    result = {"status": "NATIVE_OBSERVED", "run_id": "test"}
    assert conductor.main(args) == 0
    assert json.loads(capsys.readouterr().out) == result
    with pytest.raises(SystemExit) as incomplete:
        conductor.main(["--dispatch-private-native"])
    assert incomplete.value.code == 2


def test_native_confirmation_conductor_action_and_held_result(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(prepared, "read_prepared_envelope", lambda path: {"scope": "test"})
    toggles = ["--private-prepared-root", str(tmp_path), "--private-envelope", str(tmp_path / "request.json"),
               "--private-worker-grant", "grant", "--max-cycles", "1", "--confirm-private-native"]
    result = {"status": "NATIVE_CONFIRMED", "run_id": "test", "binding_sha256": "a" * 64, "replayed": True}
    monkeypatch.setattr(prepared, "_confirm_prepared_native", lambda *args: result)
    assert conductor.main(toggles) == 0
    assert json.loads(capsys.readouterr().out) == result
    result = {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_FABRO_RUN_UNOBSERVED"}
    assert conductor.main(toggles) == 2
    assert json.loads(capsys.readouterr().out) == result
    with pytest.raises(SystemExit) as mixed:
        conductor.main([*toggles, "--dispatch-private-native"])
    assert mixed.value.code == 2


def test_adoption_conductor_selects_the_typed_native_action(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(prepared, "read_prepared_envelope", lambda path: {"scope": "test"})

    def run(root, source, envelope, grant, *, adopt):
        assert root == tmp_path and envelope == {"scope": "test"} and grant == "grant" and adopt
        return {"status": "NATIVE_ADOPTED", "run_id": "native-exact", "adoption_sha256": "a" * 64, "replayed": False}

    monkeypatch.setattr(prepared, "_confirm_prepared_native", run)
    assert conductor.main(["--private-prepared-root", str(tmp_path), "--private-envelope", str(tmp_path / "request.json"),
                           "--private-worker-grant", "grant", "--max-cycles", "1", "--adopt-private-native"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "NATIVE_ADOPTED"


def test_historical_conductor_selects_read_only_action(monkeypatch, tmp_path, capsys):
    from forge_factory.afo import private_terminal_settlement as settle

    monkeypatch.setattr(prepared, "read_prepared_envelope", lambda path: {"scope": "test"})
    held = {"status": "SETTLEMENT_REQUIRED", "reason": settle.SETTLEMENT_HELD}
    monkeypatch.setattr(settle, "replay_ended_private_native", lambda *args: held)
    options = ["--private-prepared-root", str(tmp_path), "--private-envelope", str(tmp_path / "request.json"),
               "--private-worker-grant", "grant", "--max-cycles", "1", "--settle-ended-private-native"]
    assert conductor.main(options) == 2
    assert json.loads(capsys.readouterr().out) == held
    with pytest.raises(SystemExit) as mixed:
        conductor.main([*options, "--settle-private-native"])
    assert mixed.value.code == 2


def test_signed_time_scoped_signer_cannot_supply_historical_authority(tmp_path):
    import base64

    from forge_factory.afo import authz
    from forge_factory.afo.durable import canonical

    key = tmp_path / "fixture-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, timeout=15)
    grant = tmp_path / "grant.json"
    authorization = {"approver": "fixture"}
    grant.write_bytes(canonical(authorization))
    signature = authz.sign(grant, key)
    signers = tmp_path / "allowed-signers"
    public_key = key.with_suffix(".pub").read_bytes()

    def role():
        return {"files": {"signers": {"base64": base64.b64encode(signers.read_bytes()).decode()}}}

    signers.write_bytes(b"fixture " + public_key)
    assert authz.signature_valid(authorization, signature, signers)
    assert prepared._historical_grant_files(role())["signers"] == signers.read_bytes()
    now = datetime.now().astimezone()
    valid_after = (now - timedelta(minutes=5)).strftime("%Y%m%d%H%M%S")
    valid_before = (now + timedelta(minutes=5)).strftime("%Y%m%d%H%M%S")
    signers.write_bytes(f'fixture valid-after="{valid_after}",valid-before="{valid_before}" '.encode() + public_key)
    assert authz.signature_valid(authorization, signature, signers)
    with pytest.raises(Refused, match=prepared.LAUNCH_AUTHORITY_UNVERIFIED):
        prepared._historical_grant_files(role())


def test_historical_control_refuses_float_epoch_even_with_consistent_context(tmp_path):
    from forge_factory.afo.durable import digest
    from forge_factory.afo.operations import Intent

    directory = tmp_path / "authority"
    directory.mkdir(mode=0o700)
    tmp_path.chmod(0o700)
    intent = Intent(directory / "operations.json")
    record = intent.set("RUNNING", actor="fixture", reason="control witness", initialize=True)
    lock = intent.path.with_suffix(".lock").stat()
    identity = SimpleNamespace(operations_lock_id=(lock.st_dev, lock.st_ino), operations_epoch=record["epoch"])
    snapshot = prepared._Snapshot(tmp_path)
    with snapshot.directory(directory) as fd, intent.lock(dir_fd=fd, lock_identity=identity.operations_lock_id):
        prepared._historical_control(snapshot, intent, identity, fd, prepared.REPO_ROOT)
        record["epoch"] = float(record["epoch"])
        context = record["control_context"]
        context["intent_request_sha256"] = digest({k: record[k] for k in ("epoch", "mode", "actor", "reason", "changed_at")})
        context["control_id"] = "control-" + digest({k: v for k, v in context.items() if k != "control_id"})
        intent._write(record)
        with pytest.raises(Refused, match=prepared.AUTHORITY_CHANGED):
            prepared._historical_control(prepared._Snapshot(tmp_path), intent, identity, fd, prepared.REPO_ROOT)


def test_scoped_adoption_waits_before_prepared_sender_has_a_cre_receipt(launch_effect_fixture):
    owner, _, journal = launch_effect_fixture
    owner.acquire_send_fence(SENDER_ONE)
    assert _journal_counts(journal) == (0, 0)
    assert prepared._confirm_prepared_native(owner.root, prepared.REPO_ROOT, owner.envelope, "fixture", adopt=True) == {
        "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_LAUNCH_CONFIRMATION_REQUIRED",
    }


def test_cold_rollback_cleanup_refuses_an_active_sqlite_writer(tmp_path):
    database = tmp_path / "state.sqlite3"
    rollback = database.with_name(database.name + "-journal")
    with closing(sqlite3.connect(database)) as setup, setup:
        setup.execute("CREATE TABLE sample (value TEXT)")
    child = """
import sqlite3
import sys
c = sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute("PRAGMA cache_spill=OFF")
c.execute("BEGIN IMMEDIATE")
c.execute("INSERT INTO sample VALUES ('uncommitted')")
print("ready", flush=True)
sys.stdin.readline()
c.execute("ROLLBACK")
"""
    with subprocess.Popen([sys.executable, "-B", "-c", child, str(database)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as writer:
        try:
            assert writer.stdout.readline().strip() == "ready"
            original = rollback.read_bytes()
            assert original[:12] == bytes(12)
            with _directory(tmp_path) as directory, database.open("rb") as retained:
                def verify(check):
                    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as reader:
                        reader.execute("BEGIN")
                        assert reader.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 0
                        check()

                with pytest.raises(Refused, match=prepared._QUEUE_CUSTODY):
                    prepared._clear_cold_rollback(directory, database.name, retained.fileno(), rollback.stat,
                                                 verify, prepared._QUEUE_CUSTODY)
            assert rollback.read_bytes() == original
        finally:
            writer.communicate("\n", timeout=5)


def test_snapshot_detects_an_archive_file_added_after_inventory(tmp_path):
    archive = tmp_path / "delivered"
    leaf = archive / "software" / "driver.c"
    leaf.parent.mkdir(mode=0o700, parents=True)
    archive.chmod(0o700)
    leaf.touch(mode=0o600)
    snapshot = prepared._Snapshot(tmp_path)
    assert snapshot.archive_files(archive) == {"software/driver.c"}
    assert snapshot.read_archive(leaf) == b""
    snapshot.recheck()
    (leaf.parent / "unlisted.c").touch(mode=0o600)
    with pytest.raises(Refused, match=prepared.INPUT_CHANGED):
        snapshot.recheck()


def test_snapshot_detects_optional_archive_candidate_appearing_under_a_new_directory(tmp_path):
    path = tmp_path / "source" / "software" / "driver.c"
    snapshot = prepared._Snapshot(tmp_path)
    assert snapshot.read_archive(path, optional=True) is None
    snapshot.recheck()
    path.parent.mkdir(mode=0o700, parents=True)
    path.parent.parent.chmod(0o700)
    path.touch(mode=0o600)
    with pytest.raises(Refused, match=prepared.INPUT_CHANGED):
        snapshot.recheck()


@pytest.mark.parametrize("field", ("swe2", "source_files", "assumptions", "swe2_open_findings", "source", "requirements",
                                   "scope", "module_operations", "deferred_for_qualification", "runtime_preflight"))
def test_terminal_intake_rejects_resealed_substitutions_of_any_bound_field(field):
    from forge_factory.afo.durable import canonical, digest
    from forge_factory.common import sha256_bytes

    evidence = {field: "approved", "another_member": [1, 2]}
    receipt = {"order": "order", "stage": "intake", "at": "2026-12-17T00:00:00+00:00", "evidence": evidence,
               "sha256": digest(evidence)}
    raw = canonical(receipt) + b"\n"
    assert prepared._intake_receipt_fields(raw, sha256_bytes(raw), "order", evidence) == (receipt["sha256"], receipt["at"])
    substitute = {**evidence, field: "altered"}
    altered = canonical({**receipt, "evidence": substitute, "sha256": digest(substitute)}) + b"\n"
    assert prepared._intake_receipt_fields(altered, sha256_bytes(altered), "order", evidence) == (None, None)


def test_unadopted_terminal_keeps_native_outcome_separate_from_intake_receipt():
    from forge_factory.afo.durable import canonical, digest
    from forge_factory.afo.private_unadopted_terminal import _terminal_receipt
    from forge_factory.common import sha256_bytes
    from forge_factory.fabro.private_observation import IntakeCompletion, NativeTerminal

    expected = {"swe2": "approved"}
    order = {"order_sha256": "a" * 64}
    receipt = {"order": order["order_sha256"], "stage": "intake", "at": "2026-12-17T00:00:00+00:00",
               "evidence": expected, "sha256": digest(expected)}
    raw = canonical(receipt)
    terminal = NativeTerminal("completed", IntakeCompletion(1, "b" * 64, sha256_bytes(raw)), 2, "c" * 64)
    success = SimpleNamespace(native_state="succeeded", terminal=terminal)
    assert _terminal_receipt(success, raw, order, expected) == (receipt["sha256"], receipt["at"])
    for missing_or_mismatched in (None, b"{}"):
        assert _terminal_receipt(success, missing_or_mismatched, order, expected) == (None, None)
    invalid = NativeTerminal("completed", IntakeCompletion(1, "b" * 64, sha256_bytes(b"{}")), 2, "c" * 64)
    assert _terminal_receipt(SimpleNamespace(native_state="succeeded", terminal=invalid), b"{}", order, expected) == (None, None)
    failure = SimpleNamespace(native_state="failed", terminal=NativeTerminal("workflow_error"))
    assert _terminal_receipt(failure, None, order, expected) == (None, None)
    for state, partial in (("succeeded", NativeTerminal("completed")), ("failed", NativeTerminal("cancelled")),
                           ("failed", terminal), ("running", None)):
        with pytest.raises(Refused, match="PRIVATE_PREPARED_UNADOPTED_TERMINAL_HELD"):
            _terminal_receipt(SimpleNamespace(native_state=state, terminal=partial), None, order, expected)


@pytest.mark.parametrize("scenario", ("clean", "interrupted", "wrong-lease", "outbox-ack", "malformed-proof", "alternate-evidence"))
def test_unadopted_settlement_projects_exact_rows_and_releases_once(launch_effect_fixture, monkeypatch, scenario):
    from forge_factory.afo import private_unadopted_schema as schema, private_unadopted_terminal as terminal
    from forge_factory.afo.durable import canonical, digest
    from forge_factory.afo.mission_ledger import MissionLedger

    owner, clock, journal = launch_effect_fixture
    with _launch_effect(owner) as (binding, handoff):
        handoff()
    before = _rows(owner)
    cre_bytes = journal.read_bytes()
    release = MissionLedger._release_private_owner_in

    def interrupted(*args, **kwargs):
        release(*args, **kwargs)
        if scenario == "interrupted":
            raise RuntimeError("rehearsed interruption after owner release")

    monkeypatch.setattr(MissionLedger, "_release_private_owner_in", interrupted)
    with owner._enrolled_queue() as (fd, marker):
        projection = prepared._read_live_send_fence(owner, fd, marker, require_live=False)
        job = projection.reservation.job
        stamp = clock.now.isoformat(timespec="microseconds")
        with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            with closing(sqlite3.connect(owner.path)) as direct:
                queue.Store._migrate(direct, through=schema.VERSION)

        receipt = None
        original_rows = None
        captured = []

        def verify(connection):
            stored, sha = terminal._read_unadopted_settlement(connection, job["job_id"])
            assert stored == receipt and sha == digest(receipt)
            restored = terminal._restore_unadopted_rows(connection, stored, sha)
            assert (restored.order, restored.attempt, restored.command, restored.execution, restored.inference) == original_rows

        def execute():
            nonlocal receipt, original_rows
            with owner._existing_transaction(fd, marker, adopting=True, settling=True, authorize_unadopted_migration=lambda: None,
                                             before_commit=verify, authorize_commit=lambda: None,
                                             sealed_queue_revision=prepared._revision(os.fstat(fd)),
                                             capture_commit=lambda: captured.append(True)) as (store, connection, version):
                assert version == 12
                original_rows = tuple(dict(prepared._PreparedClaim._one(connection, f"SELECT * FROM {table}")) for table in (
                    "afo_work_orders", "afo_attempts", "afo_commands_outbox", "afo_execution_liveness", "afo_resource_ownership"))
                order, attempt, command, execution, inference = original_rows
                proof = dict.fromkeys(schema.PROOF_FIELDS)
                proof.update(status=schema.PROOF_STATUS, native_state="failed", native_reason="workflow_error", run_id="native-exact",
                             instance_sha256="1" * 64, manifest_sha256=order["manifest_sha256"],
                             send_fence_sha256=digest(projection.receipt), binding_sha256=binding.sha256(),
                             launch_authority_sha256="2" * 64, cre_history_sha256="3" * 64, job_id=job["job_id"],
                             attempt_id=job["attempt_id"], nonce=job["nonce"], lease_epoch=projection.binding["lease_epoch"],
                             receipt_directory_id=list(binding.receipt_directory_id))
                receipt = {"schema": schema.SCHEMA, "terminal_proof": proof, "job_id": job["job_id"], "order_id": job["order_id"],
                           "attempt_id": job["attempt_id"], "command_id": command["command_id"], "mission_id": job["mission_id"],
                           "nonce": job["nonce"], "operations_epoch": job["operations_epoch"], "scheduler_epoch": command["fencing_epoch"],
                           "lease_epoch": projection.binding["lease_epoch"], "order_version": order["version"], "execution_revision": 2,
                           "inference": {**inference, "record": json.loads(inference["record"])},
                           "provider": {"namespace": owner.evidence.instance.network_namespace, "address": "127.0.0.1", "port": 34567,
                                        "ipv6_state": "RESERVED", "active_sockets": 0, "request_rows": 0, "generation_holder": None},
                           "attempt_sha256": digest(attempt), "order_sha256": digest(order), "command_sha256": digest(command),
                           "execution_sha256": digest(execution), "inference_sha256": digest(inference),
                           "prior_events_sha256": digest([dict(row) for row in prepared._lifecycle_events(connection)]),
                           "disposition": "BLOCKED", "reason": queue.PRIVATE_ENDED_OUTCOME, "settled_at": stamp,
                           "ended_cause": {"kind": "STOP", "observed_at": stamp,
                                           "control": {"mode": "STOPPED", "epoch": job["operations_epoch"] + 1,
                                                       "control_id": "control-" + "4" * 64, "intent_request_sha256": "5" * 64,
                                                       "intent_path_sha256": "6" * 64}},
                           "predecessor_version": 12, "envelope_sha256": digest(owner.envelope), "journal_id": list(binding.journal_id),
                           "claim_sha256": projection.binding["claim_sha256"], "intent_sha256": digest(projection.intent)}
                store._migrate_private_unadopted_in(connection)
                if scenario == "wrong-lease":
                    receipt["lease_epoch"] += 1
                    receipt["terminal_proof"]["lease_epoch"] += 1
                elif scenario == "outbox-ack":
                    connection.execute("UPDATE afo_commands_outbox SET ack_ref=?", ("fabro_run:fixture",))
                elif scenario == "malformed-proof":
                    receipt["terminal_proof"].update(native_state="succeeded", native_reason="partial_success")
                elif scenario == "alternate-evidence":
                    connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                                       (job["job_id"], "NATIVE_TERMINAL", "{}", digest({})))
                terminal._commit_unadopted_projection(store, connection, receipt)

        if scenario == "interrupted":
            with pytest.raises(RuntimeError, match="after owner release"):
                execute()
            assert _rows(owner) == before and not captured
        elif scenario != "clean":
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                execute()
            assert _rows(owner) == before and not captured
        else:
            execute()
            after = _rows(owner)
            assert captured == [True] and after["afo_schema_version"][-1][0] == schema.VERSION
            with closing(sqlite3.connect(owner.path)) as connection:
                connection.row_factory = sqlite3.Row
                verify(connection)
                verify(connection)
                assert connection.execute("SELECT holder,epoch FROM afo_resource_ownership").fetchone()[:] == (None, receipt["lease_epoch"] + 1)
                with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                    connection.execute("UPDATE afo_resource_ownership SET epoch=epoch+1")
                connection.rollback()
                stored, sha = terminal._read_unadopted_settlement(connection, job["job_id"])
                restored = terminal._restore_unadopted_rows(connection, stored, sha)
                for kind in ("hint", "confirmed"):
                    wrong_history = SimpleNamespace(history=[{"kind": "pending"}, {"kind": kind, "run_id": "other-native"}])
                    with pytest.raises(Refused, match=terminal.HELD):
                        terminal._verify_settlement_body(SimpleNamespace(order={}), wrong_history, restored, stored, sha)
                # Inject damaged data only in a synthetic copy. The actual
                # enrolled database retains its immutable terminal guards.
                for fault in ("foreign-final-row", "malformed-evidence", "alternate-evidence"):
                    with closing(sqlite3.connect(":memory:")) as altered:
                        connection.backup(altered)
                        altered.row_factory = sqlite3.Row
                        if fault == "foreign-final-row":
                            altered.execute("DROP TRIGGER afo_private_execution_settle")
                            record = json.loads(altered.execute("SELECT record FROM afo_execution_liveness").fetchone()[0])
                            record["native_run_ids"] = ["foreign-native"]
                            altered.execute("UPDATE afo_execution_liveness SET record=?", (canonical(record).decode(),))
                            with pytest.raises(Refused, match=terminal.HELD):
                                terminal._restore_unadopted_rows(altered, stored, sha)
                        elif fault == "malformed-evidence":
                            altered.execute("DROP TRIGGER afo_private_settlement_update")
                            altered.execute("UPDATE afo_execution_evidence SET record=? WHERE kind=?", ("{}", schema.KIND))
                            with pytest.raises(Refused, match=terminal.HELD):
                                terminal._read_unadopted_settlement(altered, job["job_id"])
                        else:
                            altered.execute("DROP TRIGGER afo_private_settlement_insert")
                            altered.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                                            ("foreign-job", "NATIVE_TERMINAL", "{}", digest({})))
                            with pytest.raises(Refused, match=terminal.HELD):
                                terminal._read_unadopted_settlement(altered, job["job_id"])
                assert _rows(owner) == after
    assert journal.read_bytes() == cre_bytes


@pytest.mark.parametrize("native_state", ("running", "succeeded"))
def test_scoped_adoption_of_an_exact_observation_retains_execution_lease(launch_effect_fixture, native_state):
    with _adopted_fixture(launch_effect_fixture, native_state) as (owner, _, _, _, _, _, _):
        rows = _rows(owner)
        assert rows["afo_schema_version"][-1][0] == 13
        execution = json.loads(rows["afo_execution_liveness"][0][3])
        assert execution["resource_lease"] == "HELD" and execution["native_run_ids"] == ["native-exact"]
        assert execution["revision"] == 3 and execution["admission_state"] == "NATIVE_ACCEPTED"


@contextmanager
def _adopted_fixture(launch_effect_fixture, native_state):
    from dataclasses import replace

    from forge_factory.fabro.private_observation import ObservedRun

    owner, clock, journal = launch_effect_fixture
    with _launch_effect(owner) as (binding, handoff):
        handoff()
    _advance_to_lease_expiry(owner, clock)
    instance = replace(binding.instance, boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                       network_namespace=os.readlink("/proc/self/ns/net"))
    binding = replace(binding, instance=instance)
    exact = binding.expected
    labels = (("forge", exact.work_order), ("afo_attempt", exact.attempt_id),
              ("afo_agent", exact.job_id), ("afo_nonce", exact.nonce))

    def observe():
        return ObservedRun(instance, "native-exact", native_state, exact.workspace, labels, exact.graph_sha256,
                           time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME))

    confirmed = {"kind": "confirmed", "binding_sha256": binding.sha256(), "run_id": "native-exact"}
    with owner._enrolled_queue() as (fd, marker):
        projection = prepared._read_live_send_fence(owner, fd, marker, require_live=False)
        first = prepared._adopt_confirmed_native(owner, fd, marker, projection, binding, observe(), confirmed, lambda: None)
        assert first["status"] == "NATIVE_ADOPTED" and not first["replayed"]
        rows = _rows(owner)
        adopted = prepared._read_live_send_fence(owner, fd, marker, require_live=False, allow_adopted=True)
        assert prepared._adopt_confirmed_native(owner, fd, marker, adopted, binding, observe(), confirmed, lambda: None) == {
            **first, "replayed": True,
        }
        assert _rows(owner) == rows and _journal_counts(journal) == (1, 1)
        yield owner, fd, marker, adopted, clock.now, journal, first


@pytest.mark.parametrize("predecessor", (12, 13))
@pytest.mark.parametrize("mode", ("acknowledged", "cap", "terminal"))
def test_cancel_schema_preserves_original_projection_and_spent_ordinals(launch_effect_fixture, predecessor, mode):
    from forge_factory.afo import private_cancel_schema as schema
    from forge_factory.afo.durable import canonical, digest
    from forge_factory.afo.private_native_cancellation import _decision, _read_history

    owner, clock, journal = launch_effect_fixture
    with ExitStack() as stack:
        if predecessor == 13:
            owner, fd, marker, projection, at, journal, _ = stack.enter_context(_adopted_fixture(launch_effect_fixture, "running"))
            binding_sha = projection.adoption["binding_sha256"]
        else:
            with _launch_effect(owner) as (binding, handoff):
                handoff()
            fd, marker = stack.enter_context(owner._enrolled_queue())
            projection = prepared._read_live_send_fence(owner, fd, marker, require_live=False)
            binding_sha = binding.sha256()
            at = clock.now
        before = _rows(owner)
        journal_before = journal.read_bytes()
        job = projection.reservation.job
        captured = []

        def append(connection, kind, value, *, rowid=None):
            if rowid is None:
                connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                                   (job["job_id"], kind, canonical(value).decode(), digest(value)))
            else:
                connection.execute("INSERT OR REPLACE INTO afo_execution_evidence(rowid,job_id,kind,record,sha256) VALUES (?,?,?,?,?)",
                                   (rowid, job["job_id"], kind, canonical(value).decode(), digest(value)))

        def intent(ordinal, previous=None):
            reserved = at if previous is None else datetime.fromisoformat(previous["next_send_at"])
            return {"schema": schema.INTENT_SCHEMA, "predecessor_version": predecessor,
                    "order_id": job["order_id"], "job_id": job["job_id"], "attempt_id": job["attempt_id"],
                    "nonce": job["nonce"], "lease_epoch": projection.binding["lease_epoch"], "send_fence_sha256": digest(projection.receipt),
                    "binding_sha256": binding_sha, "authority_sha256": "1" * 64, "cre_history_sha256": "2" * 64,
                    "instance_sha256": "3" * 64, "run_id": "native-exact", "ordinal": ordinal,
                    "previous_intent_sha256": None if previous is None else digest(previous), "observed_state": "running",
                    "ended_cause": {"kind": "STOP", "observed_at": reserved.isoformat(timespec="microseconds"),
                                    "control": {"mode": "STOPPED", "epoch": job["operations_epoch"] + 1,
                                                "control_id": "control-" + "4" * 64, "intent_request_sha256": "5" * 64,
                                                "intent_path_sha256": "6" * 64}},
                    "reserved_at": reserved.isoformat(timespec="microseconds"),
                    "next_send_at": (reserved + timedelta(seconds=15 * 2 ** (ordinal - 1))).isoformat(timespec="microseconds")}

        def result(value, status):
            return {"schema": schema.RESULT_SCHEMA, "job_id": job["job_id"], "ordinal": value["ordinal"],
                    "intent_sha256": digest(value), "outcome": "HTTP_RESPONSE", "http_status": status,
                    "recorded_at": value["reserved_at"]}

        def denied(connection, kind, value, *, rowid=None):
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                append(connection, kind, value, rowid=rowid)

        with closing(sqlite3.connect(owner.path)) as direct:
            with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
                queue.Store._migrate(direct, through=schema.VERSION)

        def transaction():
            return owner._existing_transaction(fd, marker, adopting=True, settling=True, authorize_cancel=lambda: None,
                                               before_commit=lambda c: None, authorize_commit=lambda: None,
                                               sealed_queue_revision=prepared._revision(os.fstat(fd)),
                                               capture_commit=lambda: captured.append(True))

        with transaction() as (store, connection, version):
            assert version == predecessor
            store._migrate_private_cancel_in(connection)
            first = intent(1)
            kind = schema.INTENT_PREFIX + "1"
            for alteration in ({"lease_epoch": first["lease_epoch"] + 1}, {"nonce": "0" * 32}, {"predecessor_version": 13 if predecessor == 12 else 12},
                               {"previous_intent_sha256": "7" * 64}, {"next_send_at": first["reserved_at"]}, {"observed_state": "failed"}):
                denied(connection, kind, {**first, **alteration})
            original_rowid = connection.execute("SELECT rowid FROM afo_execution_evidence ORDER BY rowid LIMIT 1").fetchone()[0]
            denied(connection, kind, first, rowid=original_rowid)
            append(connection, kind, first)
            denied(connection, kind, first)
            denied(connection, schema.RESULT_PREFIX + "2", result(intent(2, first), 202))
        assert captured == [True]

        with transaction() as (_, connection, version):
            assert version == schema.VERSION
            second = intent(2, first)
            denied(connection, schema.INTENT_PREFIX + "2", {**second, "run_id": "different"})
            append(connection, schema.INTENT_PREFIX + "2", second)
            denied(connection, schema.RESULT_PREFIX + "1", result(first, 202))
            acknowledged = result(second, 503 if mode == "cap" else 202)
            append(connection, schema.RESULT_PREFIX + "2", acknowledged)
            if mode != "cap":
                denied(connection, schema.INTENT_PREFIX + "3", intent(3, second))
            else:
                third = intent(3, second)
                append(connection, schema.INTENT_PREFIX + "3", third)
                denied(connection, schema.INTENT_PREFIX + "4", intent(4, third))
            history = _read_history(connection, schema.VERSION)
            assert history.intents[0] == first and history.results == (acknowledged,)
            active = SimpleNamespace(run_id="native-exact", native_state="running")
            terminal = SimpleNamespace(run_id="native-exact", native_state="failed")
            if mode != "cap":
                acknowledged_at = datetime.fromisoformat(acknowledged["recorded_at"])
                assert _decision(history, active, acknowledged_at + timedelta(seconds=15))["status"] == "CANCEL_ACKNOWLEDGED"
                assert _decision(history, None, acknowledged_at + timedelta(seconds=599))["status"] == "CANCEL_ACKNOWLEDGED"
                assert _decision(history, None, acknowledged_at + timedelta(seconds=600))["reason"] == "ACK_TIMEOUT"
            else:
                assert _decision(history, active, at + timedelta(minutes=10))["reason"] == "ATTEMPT_CAP"
                assert _decision(history, None, at + timedelta(minutes=10))["reason"] == "ATTEMPT_CAP"
            assert _decision(history, terminal, at + timedelta(minutes=10))["status"] == "TERMINAL_OBSERVED"
            for statement in ("UPDATE afo_work_orders SET version=version+1", "UPDATE afo_attempts SET state='CANCELLED'",
                              "UPDATE afo_resource_ownership SET holder=NULL", "DELETE FROM afo_execution_evidence",
                              "UPDATE afo_execution_liveness SET record='{}'", "UPDATE afo_commands_outbox SET state='QUARANTINED'"):
                with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                    connection.execute(statement)
        assert captured == [True, True]
        after = _rows(owner)
        assert all(after[table] == rows for table, rows in before.items() if table not in ("afo_schema_version", "afo_execution_evidence"))
        assert after["afo_schema_version"][:predecessor] == before["afo_schema_version"]
        assert after["afo_execution_evidence"][:len(before["afo_execution_evidence"])] == before["afo_execution_evidence"]
        assert journal.read_bytes() == journal_before
        if mode == "terminal":
            _exercise_cancel_terminal_projection(owner, fd, marker, projection, predecessor, history, after, journal_before, journal)


def _exercise_cancel_terminal_projection(owner, fd, marker, projection, predecessor, history, before, journal_before, journal):
    from forge_factory.afo import private_cancel_terminal_schema as schema, private_terminal_settlement as adopted
    from forge_factory.afo import private_unadopted_schema as unadopted_schema, private_unadopted_terminal as unadopted
    from forge_factory.afo.durable import canonical, digest
    from forge_factory.afo.private_cancel_terminal import _read_receipt
    from forge_factory.afo.private_native_cancellation import _read_history

    job = projection.reservation.job
    intent = history.last
    stamp = (datetime.fromisoformat(intent["reserved_at"]) + timedelta(seconds=1)).isoformat(timespec="microseconds")
    cause = intent["ended_cause"]
    capture = []
    receipt = None
    original_rows = None

    def verify(connection):
        assert connection.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0] == schema.VERSION
        row = connection.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE kind=?", (schema.KIND,)).fetchone()
        assert row["record"] == canonical(receipt).decode() and row["sha256"] == digest(receipt)
        if predecessor == 12:
            restored = unadopted._restore_unadopted_rows(connection, receipt, digest(receipt))
            assert (restored.order, restored.attempt, restored.command, restored.execution, restored.inference) == original_rows
        else:
            restored = adopted._settled_predecessor(connection, receipt, digest(receipt), projection.adoption)
            assert restored.execution == original_rows[3] and restored.inference == original_rows[4]
            checked = prepared._read_send_projection(owner, fd, marker, connection, allow_adopted=True, settlement=(receipt, digest(receipt)),
                                                     cancel_predecessor=13, terminal_keys=history.keys, cancel_terminal=True)
            assert (checked.adoption, checked.receipt, checked.intent, checked.reservation.job) == (
                projection.adoption, projection.receipt, projection.intent, projection.reservation.job)

    with closing(sqlite3.connect(owner.path)) as direct:
        with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            queue.Store._migrate(direct, through=schema.VERSION)
    with owner._existing_transaction(fd, marker, adopting=True, settling=True, authorize_cancel_terminal=lambda: None,
                                     before_commit=verify, authorize_commit=lambda: None, sealed_queue_revision=prepared._revision(os.fstat(fd)),
                                     capture_commit=lambda: capture.append(True)) as (store, connection, version):
        assert version == queue.PRIVATE_CANCEL_VERSION
        original_rows = tuple(dict(prepared._PreparedClaim._one(connection, f"SELECT * FROM {table}")) for table in (
            "afo_work_orders", "afo_attempts", "afo_commands_outbox", "afo_execution_liveness", "afo_resource_ownership"))
        order, attempt, command, execution, inference = original_rows
        proof = dict.fromkeys(unadopted_schema.PROOF_FIELDS if predecessor == 12 else schema.ADOPTED_PROOF_FIELDS)
        proof.update(status=unadopted_schema.PROOF_STATUS if predecessor == 12 else "VERIFIED_ENDED_TERMINAL",
                     native_state="failed", native_reason="cancelled", run_id=intent["run_id"], instance_sha256=intent["instance_sha256"],
                     manifest_sha256=order["manifest_sha256"], send_fence_sha256=intent["send_fence_sha256"], job_id=job["job_id"],
                     attempt_id=job["attempt_id"], nonce=job["nonce"], lease_epoch=intent["lease_epoch"], receipt_directory_id=[1, 2])
        provider = {"namespace": owner.evidence.instance.network_namespace, "address": "127.0.0.1", "port": 34567,
                    "ipv6_state": "RESERVED", "active_sockets": 0}
        extras = schema.history_evidence(history)
        if predecessor == 12:
            proof.update(binding_sha256=intent["binding_sha256"], launch_authority_sha256=intent["authority_sha256"],
                         cre_history_sha256=intent["cre_history_sha256"])
            receipt = {"schema": schema.UNADOPTED_SCHEMA, "terminal_proof": proof, "job_id": job["job_id"], "order_id": job["order_id"],
                       "attempt_id": job["attempt_id"], "command_id": command["command_id"], "mission_id": job["mission_id"],
                       "nonce": job["nonce"], "operations_epoch": job["operations_epoch"], "scheduler_epoch": command["fencing_epoch"],
                       "lease_epoch": intent["lease_epoch"], "order_version": order["version"], "execution_revision": 2,
                       "inference": {**inference, "record": json.loads(inference["record"])},
                       "provider": {**provider, "request_rows": 0, "generation_holder": None},
                       "attempt_sha256": digest(attempt), "order_sha256": digest(order), "command_sha256": digest(command),
                       "execution_sha256": digest(execution), "inference_sha256": digest(inference),
                       "prior_events_sha256": digest([dict(row) for row in prepared._lifecycle_events(connection)]),
                       "disposition": "BLOCKED", "reason": queue.PRIVATE_ENDED_OUTCOME, "settled_at": stamp, "ended_cause": cause,
                       "predecessor_version": 12, "envelope_sha256": digest(owner.envelope), "journal_id": [1, 2],
                       "claim_sha256": projection.binding["claim_sha256"], "intent_sha256": digest(projection.intent), **extras}
        else:
            proof.update(adoption_sha256=digest(projection.adoption), confirmation_sha256=projection.adoption["confirmation_sha256"])
            receipt, execution_record = adopted._new_settlement(connection, projection, proof, provider, stamp, ended_cause=cause, cancellation=extras)
        store._migrate_private_cancel_terminal_in(connection)
        for forged in ({**receipt, "cancel_intent_count": 3}, {**receipt, "terminal_proof": {**proof, "run_id": "foreign"}},
                       {**receipt, "terminal_proof": {**proof, "native_reason": "partial_success"}},
                       {**receipt, "terminal_proof": {**proof, "event_sequence": 1}},
                       {**receipt, "terminal_proof": {**proof, "extra": "field"}},
                       {**receipt, "terminal_proof": {k: v for k, v in proof.items() if k != "receipt_id"}}):
            with pytest.raises(sqlite3.IntegrityError, match=adopted.SETTLEMENT_HELD):
                connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                                   (receipt["job_id"], schema.KIND, canonical(forged).decode(), digest(forged)))
        duplicated = canonical(receipt).decode().replace('"native_state":"failed"', '"native_state":"failed","native_state":"failed"', 1)
        with pytest.raises(sqlite3.IntegrityError, match=adopted.SETTLEMENT_HELD):
            connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                               (receipt["job_id"], schema.KIND, duplicated, digest(receipt)))
        with pytest.raises(sqlite3.IntegrityError, match=adopted.SETTLEMENT_HELD):
            connection.execute("UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1")
        prior_rowid = connection.execute("SELECT rowid FROM afo_execution_evidence WHERE kind LIKE 'PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:%' LIMIT 1").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError, match=adopted.SETTLEMENT_HELD):
            connection.execute("INSERT OR REPLACE INTO afo_execution_evidence(rowid,job_id,kind,record,sha256) VALUES (?,?,?,?,?)",
                               (prior_rowid, receipt["job_id"], schema.KIND, canonical(receipt).decode(), digest(receipt)))
        connection.execute("SAVEPOINT invalid_history")
        forged = {**receipt, "cancel_history_sha256": "0" * 64}
        with pytest.raises(Refused, match=adopted.SETTLEMENT_HELD):
            if predecessor == 12:
                unadopted._commit_unadopted_projection(store, connection, forged)
            else:
                adopted._commit_projection(store, connection, forged, execution_record)
        connection.execute("ROLLBACK TO invalid_history")
        connection.execute("RELEASE invalid_history")
        connection.execute("SAVEPOINT invalid_attachment")
        native, quiet = adopted._scoped_evidence(receipt)
        native = {**native, "terminal_proof_sha256": "0" * 64}
        quiet = {**quiet, "native_terminal_sha256": digest(native)}
        for kind, value in ((schema.KIND, receipt), ("NATIVE_TERMINAL", native), ("QUIESCENCE", quiet)):
            connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                               (receipt["job_id"], kind, canonical(value).decode(), digest(value)))
        with pytest.raises(Refused, match=adopted.SETTLEMENT_HELD):
            Executions(store).settle_private_in(connection, json.loads(execution["record"]), receipt, quiet)
        connection.execute("ROLLBACK TO invalid_attachment")
        connection.execute("RELEASE invalid_attachment")
        connection.execute("SAVEPOINT noncanonical_quiet")
        native, quiet = adopted._scoped_evidence(receipt)
        for kind, value in ((schema.KIND, receipt), ("NATIVE_TERMINAL", native), ("QUIESCENCE", quiet)):
            raw = json.dumps(value, indent=2, sort_keys=True) if kind == "QUIESCENCE" else canonical(value).decode()
            connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                               (receipt["job_id"], kind, raw, digest(value)))
        with pytest.raises(Refused, match=adopted.SETTLEMENT_HELD):
            Executions(store).settle_private_in(connection, json.loads(execution["record"]), receipt, quiet)
        connection.execute("ROLLBACK TO noncanonical_quiet")
        connection.execute("RELEASE noncanonical_quiet")
        for statement in ("UPDATE afo_execution_evidence SET record='{}' WHERE kind LIKE 'PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:%'",
                          "DELETE FROM afo_execution_evidence WHERE kind LIKE 'PRIVATE_PREPARED_NATIVE_CANCEL_RESULT:%'"):
            with pytest.raises(sqlite3.IntegrityError, match=adopted.SETTLEMENT_HELD):
                connection.execute(statement)
        if predecessor == 12:
            unadopted._commit_unadopted_projection(store, connection, receipt)
        else:
            adopted._commit_projection(store, connection, receipt, execution_record)
    assert capture == [True]
    after = _rows(owner)
    assert after["afo_work_orders"][0][7] == "BLOCKED"
    assert after["afo_execution_evidence"][:len(before["afo_execution_evidence"])] == before["afo_execution_evidence"]
    assert before["afo_resource_ownership"][0][1] == job["job_id"] and after["afo_resource_ownership"][0][1] is None
    assert after["afo_resource_ownership"][0][2] == before["afo_resource_ownership"][0][2] + 1
    assert journal.read_bytes() == journal_before
    # Exercise the historical receipt decoder against altered copies of the
    # committed evidence. The enrolled queue and its guards stay untouched.
    with closing(sqlite3.connect(":memory:")) as copied:
        copied.row_factory = sqlite3.Row
        copied.execute("CREATE TABLE afo_execution_evidence(job_id,kind,record,sha256)")
        copied.executemany("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)", after["afo_execution_evidence"])
        stored_history = _read_history(copied, queue.PRIVATE_CANCEL_VERSION)
        assert stored_history == history and _read_receipt(copied, stored_history, job["job_id"]) == (receipt, digest(receipt))
        for kind, field in (("NATIVE_TERMINAL", "terminal_proof_sha256"), ("QUIESCENCE", "native_terminal_sha256"),
                            (schema.KIND, "cancel_history_sha256")):
            copied.execute("SAVEPOINT corrupt_copy")
            value = json.loads(copied.execute("SELECT record FROM afo_execution_evidence WHERE kind=?", (kind,)).fetchone()[0])
            value[field] = "0" * 64
            copied.execute("UPDATE afo_execution_evidence SET record=?,sha256=? WHERE kind=?", (canonical(value).decode(), digest(value), kind))
            with pytest.raises(Refused, match=adopted.SETTLEMENT_HELD):
                _read_receipt(copied, stored_history, job["job_id"])
            copied.execute("ROLLBACK TO corrupt_copy")
            copied.execute("RELEASE corrupt_copy")
        # A self-consistent alternate cancellation history still differs from
        # the settlement's committed history attachment.
        original_intent = {**stored_history.last, "observed_state": "blocked" if stored_history.last["observed_state"] != "blocked" else "running"}
        copied.execute("UPDATE afo_execution_evidence SET record=?,sha256=? WHERE kind=?",
                       (canonical(original_intent).decode(), digest(original_intent), f"PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:{original_intent['ordinal']}"))
        for result in stored_history.results:
            if result["ordinal"] == original_intent["ordinal"]:
                changed_result = {**result, "intent_sha256": digest(original_intent)}
                copied.execute("UPDATE afo_execution_evidence SET record=?,sha256=? WHERE kind=?",
                               (canonical(changed_result).decode(), digest(changed_result), f"PRIVATE_PREPARED_NATIVE_CANCEL_RESULT:{result['ordinal']}"))
        alternative = _read_history(copied, queue.PRIVATE_CANCEL_VERSION)
        assert alternative != stored_history
        with pytest.raises(Refused, match=adopted.SETTLEMENT_HELD):
            _read_receipt(copied, alternative, job["job_id"])
    assert _rows(owner) == after


@pytest.mark.parametrize("status,reason,code", [("TERMINAL_OBSERVED", "NATIVE_TERMINAL_HELD", 0),
                                                ("CANCEL_ACKNOWLEDGED", "HTTP_202", 0), ("CANCEL_WAIT", "BACKOFF", 0),
                                                ("CANCEL_ATTENTION", "ATTEMPT_CAP", 2), ("SETTLEMENT_REQUIRED", "COMMIT_UNKNOWN", 2),
                                                (None, "PRIVATE_PREPARED_NATIVE_CANCEL_HELD", 1)])
def test_private_cancel_cli_typed_exit_status(tmp_path, monkeypatch, capsys, status, reason, code):
    from forge_factory.afo import private_native_cancellation as cancel

    monkeypatch.setattr(prepared, "read_prepared_envelope", lambda _: {"fixture": True})

    def request(root, source, envelope, worker):
        assert root == tmp_path and envelope == {"fixture": True} and worker == "fixture"
        if status is None:
            raise Refused(reason)
        return {"status": status, "reason": reason, "ordinal": 1, "run_id": "fixture-run"}

    monkeypatch.setattr(cancel, "request_ended_private_cancel", request)
    arguments = ["--private-prepared-root", str(tmp_path), "--private-envelope", str(tmp_path / "envelope.json"),
                 "--private-worker-grant", "fixture", "--max-cycles", "1", "--cancel-ended-private-native"]
    assert conductor.main(arguments) == code
    reply = json.loads(capsys.readouterr().out)
    assert reply == ({"rejected": reason} if status is None else {"status": status, "reason": reason, "ordinal": 1, "run_id": "fixture-run"})


def test_private_cancel_malformed_history_timestamp_is_typed_refusal():
    from forge_factory.afo import private_cancel_schema as schema, private_native_cancellation as cancel
    from forge_factory.afo.durable import canonical, digest

    value = {"schema": schema.INTENT_SCHEMA, **{key: "fixture" for key in schema.IDENTITY_FIELDS},
             "ordinal": 1, "previous_intent_sha256": None, "ended_cause": {}, "observed_state": "running",
             "reserved_at": "9999-12-31T23:59:59.999999+00:00", "next_send_at": "9999-12-31T23:59:59.999999+00:00"}
    value.update(predecessor_version=12, lease_epoch=1, **{key: "1" * 64 for key in schema.HASH_FIELDS})
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE afo_execution_evidence(job_id,kind,record,sha256)")
        connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                           (value["job_id"], schema.INTENT_PREFIX + "1", canonical(value).decode(), digest(value)))
        with pytest.raises(Refused, match=cancel.HELD):
            cancel._read_history(connection, schema.VERSION)


@pytest.mark.parametrize("result, interruption", [
    ("healthy", None), ("unproven", None), ("failed", None), ("healthy", "revision-4"), ("healthy", "lease-release"),
])
def test_private_settlement_writer_projects_or_rolls_back_together(launch_effect_fixture, monkeypatch, result, interruption):
    from forge_factory.afo import private_terminal_settlement as settle
    from forge_factory.afo.mission_ledger import MissionLedger

    original_write = Executions._write
    original_release = MissionLedger._release_private_owner_in

    def write(*args, **kwargs):
        advanced = original_write(*args, **kwargs)
        if interruption == "revision-4" and advanced["revision"] == 4:
            raise RuntimeError("rehearsed interruption")
        return advanced

    def release(*args, **kwargs):
        original_release(*args, **kwargs)
        if interruption == "lease-release":
            raise RuntimeError("rehearsed interruption")

    with _adopted_fixture(launch_effect_fixture, "succeeded") as (owner, fd, marker, projection, at, journal, adopted):
        monkeypatch.setattr(Executions, "_write", write)
        monkeypatch.setattr(MissionLedger, "_release_private_owner_in", release)
        before = _rows(owner)
        proof = {"run_id": adopted["run_id"], "adoption_sha256": adopted["adoption_sha256"],
                 "instance_sha256": "1" * 64, "manifest_sha256": "2" * 64, "confirmation_sha256": "3" * 64,
                 "send_fence_sha256": "4" * 64, "job_id": projection.adoption["job_id"],
                 "attempt_id": projection.adoption["attempt_id"], "nonce": projection.adoption["nonce"],
                 "lease_epoch": projection.adoption["lease_epoch"], "receipt_directory_id": [1, 2],
                 "receipt_id": [1, 3] if result == "healthy" else None,
                 "receipt_sha256": "5" * 64 if result == "healthy" else None,
                 "advertised_receipt_sha256": "5" * 64 if result == "healthy" else None,
                 "receipt_at": at.isoformat() if result == "healthy" else None,
                 "evidence_sha256": "6" * 64 if result == "healthy" else None,
                 "event_sequence": 22 if result == "healthy" else None,
                 "event_sha256": "7" * 64 if result == "healthy" else None,
                 "run_event_sequence": 28 if result != "failed" else None,
                 "native_state": "failed" if result == "failed" else "succeeded",
                 "native_reason": "workflow_error" if result == "failed" else "completed",
                 "run_event_sha256": None if result == "failed" else "a" * 64,
                 "status": {"healthy": "VERIFIED_INTAKE", "unproven": settle.RECEIPT_UNPROVEN, "failed": "NATIVE_FAILED"}[result]}
        owner.evidence.denied_provider_url = "http://127.0.0.1:34567/v1"
        provider = {"namespace": owner.evidence.instance.network_namespace, "address": "127.0.0.1", "port": 34567,
                    "ipv6_state": "RESERVED", "active_sockets": 0}

        def verify_before_commit(c):
            owner._check_queue(c, marker, expected_version=14, allow_settled=True)
            assert settle._read_settlement(c, projection.adoption["job_id"]) == (receipt, settle.digest(receipt))
            restored = prepared._read_send_projection(owner, fd, marker, c, settlement=(receipt, settle.digest(receipt)))
            assert (restored.adoption, restored.receipt) == (projection.adoption, projection.receipt)
            if result == "healthy":
                settle._projection_rows(c, receipt, verify_encoding=True)
                disposition, reason, attempt_state, _ = settle._outcome(receipt["terminal_proof"])
                events = settle._settlement_events(receipt, disposition, reason, attempt_state)
                prepared._event_prefix(prepared._lifecycle_events(c), receipt["order_id"], events,
                                       receipt["settled_at"], settle.SETTLEMENT_HELD, exact_encoding=True)
                settle._check_bound_settlement(owner, restored, receipt, *owner.recheck())
                for bad_time in (at - timedelta(seconds=1), at + timedelta(seconds=1)):
                    with pytest.raises(Refused, match=settle.SETTLEMENT_HELD):
                        settle._check_bound_settlement(owner, restored, {**receipt, "settled_at": bad_time.isoformat()}, *owner.recheck())
                c.execute("SAVEPOINT simulate_storage_corruption")
                try:
                    c.execute("DROP TRIGGER afo_private_settlement_update")
                    _, quiet = settle._scoped_evidence(receipt)
                    quiet["provider"] = {**quiet["provider"], "active_sockets": False}
                    c.execute("UPDATE afo_execution_evidence SET record=?,sha256=? WHERE kind='QUIESCENCE'",
                              (settle.canonical(quiet).decode(), settle.digest(quiet)))
                    with pytest.raises(Refused, match=settle.SETTLEMENT_HELD):
                        settle._read_settlement(c, projection.adoption["job_id"])
                finally:
                    c.execute("ROLLBACK TO simulate_storage_corruption")
                    c.execute("RELEASE simulate_storage_corruption")
                c.execute("SAVEPOINT simulate_missing_terminal_event")
                try:
                    c.execute("DELETE FROM afo_lifecycle_events WHERE seq=(SELECT max(seq) FROM afo_lifecycle_events)")
                    with pytest.raises(Refused, match=settle.SETTLEMENT_HELD):
                        prepared._read_send_projection(owner, fd, marker, c, settlement=(receipt, settle.digest(receipt)))
                finally:
                    c.execute("ROLLBACK TO simulate_missing_terminal_event")
                    c.execute("RELEASE simulate_missing_terminal_event")

        def transact():
            nonlocal receipt
            with owner._existing_transaction(fd, marker, adopting=True, settling=True, before_commit=verify_before_commit,
                                             authorize_commit=lambda: None) as (store, c, version):
                assert version == 13
                receipt, execution = settle._new_settlement(c, projection, proof, provider, at.isoformat())
                store._migrate_private_settlement_in(c)
                if result == "healthy":
                    with pytest.raises(sqlite3.IntegrityError, match=settle.SETTLEMENT_HELD):
                        c.execute("UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1 WHERE resource='inference'")
                    c.execute("SAVEPOINT require_ordered_terminal_evidence")
                    try:
                        c.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                                  (receipt["job_id"], queue.PRIVATE_SETTLEMENT_KIND, settle.canonical(receipt).decode(), settle.digest(receipt)))
                        _, quiet = settle._scoped_evidence(receipt)
                        with pytest.raises(sqlite3.IntegrityError, match=settle.SETTLEMENT_HELD):
                            c.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                                      (receipt["job_id"], "QUIESCENCE", settle.canonical(quiet).decode(), settle.digest(quiet)))
                    finally:
                        c.execute("ROLLBACK TO require_ordered_terminal_evidence")
                        c.execute("RELEASE require_ordered_terminal_evidence")
                settle._commit_projection(store, c, receipt, execution)

        receipt = None
        if result == "healthy":
            with closing(sqlite3.connect(owner.path)) as ordinary_connection:
                with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
                    queue.Store._migrate(ordinary_connection, through=14)
        if interruption:
            with pytest.raises(RuntimeError, match="rehearsed interruption"):
                transact()
            assert _rows(owner) == before
        else:
            transact()
            after = _rows(owner)
            assert after["afo_schema_version"][-1][0] == 14
            assert after["afo_resource_ownership"] == [("inference", None, receipt["lease_epoch"] + 1,
                                                       before["afo_resource_ownership"][0][3])]
            execution = json.loads(after["afo_execution_liveness"][0][3])
            assert (execution["revision"], execution["resource_lease"], execution["task_outcome"]) == (5, "RELEASED", "BLOCKED")
            expected_order = "QUALIFICATION_RECORDED" if result == "healthy" else "BLOCKED"
            assert len(after["afo_lifecycle_events"]) == len(before["afo_lifecycle_events"]) + 2
            assert after["afo_lifecycle_events"][-1][3] == "afo.state_" + expected_order.lower()
            for table in ("afo_product_jobs", "afo_request_ledger", "afo_commands_outbox", "afo_mission_executions"):
                assert after[table] == before[table]
            assert _journal_counts(journal) == (1, 1)
            with pytest.raises(Refused, match=prepared._QUEUE_CUSTODY):
                prepared._read_live_send_fence(owner, fd, marker, require_live=False, allow_adopted=True)
            if result == "healthy":
                assert owner.evidence.witness_required is False

                @contextmanager
                def active_scope(*args):
                    yield owner, fd, marker, None, None

                @contextmanager
                def retained_terminal(source, admitted, queue_fd, snapshot, crew, active_projection, verify, *, replay):
                    assert replay == proof
                    assert active_projection.adoption == projection.adoption
                    verify()
                    yield

                monkeypatch.setattr(prepared, "_private_terminal_scope", active_scope)
                monkeypatch.setattr(prepared, "_retained_private_terminal", retained_terminal)
                args = (owner.root, prepared.REPO_ROOT, owner.envelope, "fixture")
                assert settle.settle_private_native(*args) == settle._settlement_result(receipt, settle.digest(receipt), replayed=True)
                _, legacy_window = owner.recheck()
                owner.recheck = lambda: (legacy_window[1], legacy_window)
                assert settle.settle_private_native(*args) == {"status": "SETTLEMENT_REQUIRED", "reason": prepared.EXPIRED}
                assert _rows(owner) == after and _journal_counts(journal) == (1, 1)


def test_ended_settlement_migration_and_ordered_release(launch_effect_fixture):
    from dataclasses import asdict

    from forge_factory.afo import private_terminal_settlement as settle

    with _adopted_fixture(launch_effect_fixture, "succeeded") as (owner, fd, marker, projection, at, journal, adoption):
        before = _rows(owner)
        original = projection.adoption
        proof = asdict(prepared._PrivateTerminalProof(
            "VERIFIED_ENDED_TERMINAL", "failed", "workflow_error", original["run_id"], "1" * 64, "2" * 64,
            adoption["adoption_sha256"], original["confirmation_sha256"], original["send_fence_sha256"],
            original["job_id"], original["attempt_id"], original["nonce"], original["lease_epoch"], (1, 2),
            None, None, None, None, None, None, None, None, None,
        ))
        proof["receipt_directory_id"] = list(proof["receipt_directory_id"])
        cause = {"kind": "STOP", "observed_at": at.isoformat(timespec="microseconds"),
                 "control": {"mode": "STOPPED", "epoch": original["operations_epoch"] + 1,
                             "control_id": "control-" + "3" * 64, "intent_request_sha256": "4" * 64,
                             "intent_path_sha256": "5" * 64}}
        owner.evidence.denied_provider_url = "http://127.0.0.1:34567/v1"
        provider = {"namespace": owner.evidence.instance.network_namespace, "address": "127.0.0.1", "port": 34567,
                    "ipv6_state": "RESERVED", "active_sockets": 0}

        with closing(sqlite3.connect(owner.path)) as direct:
            with pytest.raises(queue.QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
                queue.Store._migrate(direct, through=15)

        def verify(connection):
            stored = settle._read_settlement(connection, original["job_id"], ended=True)
            assert stored == (receipt, settle.digest(receipt))
            restored = prepared._read_send_projection(owner, fd, marker, connection, settlement=stored)
            assert (restored.adoption, restored.receipt, restored.intent, restored.reservation.job) == (
                projection.adoption, projection.receipt, projection.intent, projection.reservation.job,
            )
            with pytest.raises(Refused, match=prepared._QUEUE_CUSTODY):
                owner._check_queue(connection, marker, allow_settled=True)

        with owner._existing_transaction(fd, marker, adopting=True, settling=True, before_commit=verify,
                                         authorize_commit=lambda: None) as (store, connection, version):
            assert version == queue.PRIVATE_ADOPTION_VERSION
            receipt, execution = settle._new_settlement(connection, projection, proof, provider, at.isoformat(), ended_cause=cause)
            store._migrate_private_settlement_in(connection, ended=True)
            assert owner._check_queue(connection, marker, expected_version=15, allow_ended=True) == 15
            deadline = projection.reservation.job["deadline_epoch"]
            expired = {"kind": "EXPIRED", "observed_at": cause["observed_at"], "deadline_epoch": deadline,
                       "control": {**cause["control"], "mode": "RUNNING", "epoch": original["operations_epoch"]}}
            late = datetime.fromtimestamp(deadline + 1, UTC).isoformat(timespec="microseconds")
            wrong_causes = (
                {**cause, "extra": 1},
                {**cause, "control": {**cause["control"], "epoch": None}},
                {**cause, "control": {**cause["control"], "epoch": original["operations_epoch"]}},
                expired,
            )
            forged_rows = [{**receipt, "ended_cause": invalid} for invalid in wrong_causes]
            forged_rows.extend((
                {**receipt, "schema": "forge-c/private-prepared-native-settlement/1"},
                {**receipt, "terminal_proof": {**proof, "run_id": "different-disposable-run"}},
                {**receipt, "terminal_proof": {**proof, "lease_epoch": original["lease_epoch"] + 1}},
                {**receipt, "settled_at": late,
                 "ended_cause": {**expired, "observed_at": late, "deadline_epoch": deadline - 1}},
            ))
            for forged in forged_rows:
                with pytest.raises(sqlite3.IntegrityError, match=settle.SETTLEMENT_HELD):
                    connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                                       (receipt["job_id"], queue.PRIVATE_SETTLEMENT_KIND,
                                        settle.canonical(forged).decode(), settle.digest(forged)))
            with pytest.raises(sqlite3.IntegrityError, match=settle.SETTLEMENT_HELD):
                connection.execute("UPDATE afo_resource_ownership SET holder=NULL,epoch=epoch+1 WHERE resource='inference'")
            settle._commit_projection(store, connection, receipt, execution)
            with pytest.raises(sqlite3.IntegrityError, match=settle.SETTLEMENT_HELD):
                connection.execute("INSERT OR REPLACE INTO afo_execution_evidence VALUES (?,?,?,?)",
                                   (receipt["job_id"], queue.PRIVATE_SETTLEMENT_KIND,
                                    settle.canonical(receipt).decode(), settle.digest(receipt)))

        with settle._read_image(owner, fd, marker, allow_ended=True) as (reader, version):
            assert version == 15
            verify(reader)
            with pytest.raises(Refused, match=settle.SETTLEMENT_HELD):
                settle._read_settlement(reader, original["job_id"])
        after = _rows(owner)
        assert after["afo_attempts"][0][3] == "CANCELLED"
        assert [row[3] for row in after["afo_lifecycle_events"][-2:]] == ["afo.attempt_cancelled", "afo.state_blocked"]
        assert after["afo_resource_ownership"][0][:3] == ("inference", None, original["lease_epoch"] + 1)
        for unchanged in ("afo_commands_outbox", "afo_product_jobs", "afo_mission_executions", "afo_request_ledger"):
            assert after[unchanged] == before[unchanged]
        assert _journal_counts(journal) == (1, 1)


def test_cold_page_images_require_exact_database_preimages(tmp_path):
    database = tmp_path / "private.sqlite3"
    with closing(sqlite3.connect(database)) as setup, setup:
        setup.execute("CREATE TABLE sample (value TEXT)")
        setup.execute("INSERT INTO sample VALUES ('original')")
    before = database.read_bytes()
    child = """
import os
import sqlite3
import sys
connection = sqlite3.connect(sys.argv[1], isolation_level=None)
connection.execute("PRAGMA cache_spill=OFF")
connection.execute("BEGIN EXCLUSIVE")
connection.execute("UPDATE sample SET value='uncommitted'")
connection.execute("CREATE TABLE pending (value TEXT)")
os._exit(98)
"""
    run = subprocess.run([sys.executable, "-B", "-c", child, str(database)], check=False, timeout=15)
    assert run.returncode == 98 and database.read_bytes() == before
    journal = database.with_name(database.name + "-journal")
    preserved = journal.read_bytes()
    with database.open("rb") as main, journal.open("rb") as sidecar:
        prepared._check_cold_page_images(main.fileno(), sidecar.fileno(), prepared._QUEUE_CUSTODY)
    for changed in (preserved + b"\0", preserved[:-1] + bytes([preserved[-1] ^ 1])):
        journal.write_bytes(changed)
        with database.open("rb") as main, journal.open("rb") as sidecar:
            with pytest.raises(Refused, match=prepared._QUEUE_CUSTODY):
                prepared._check_cold_page_images(main.fileno(), sidecar.fileno(), prepared._QUEUE_CUSTODY)
    assert database.read_bytes() == before
