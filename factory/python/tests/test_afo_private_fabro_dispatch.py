"""Private queue transaction controls. Signed runtime coverage uses the disposable Fabro probe."""

import errno
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from forge_factory.afo import conductor, private_prepared_launch as prepared, queue
from forge_factory.afo.durable import Refused
from forge_factory.fabro.private_observation import PrivateFabroInstance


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
        "input_manifest_ref": "launch.json",
    }
    oid = queue.order_id_for(envelope["tenant_scope"], envelope["request_id"])
    instance = PrivateFabroInstance(
        "http://127.0.0.1:1234", "fixture", 123, "fixture-boot", "1", os.getuid(), "net:[1]", "/fixture/fabro",
        "b" * 64, (1, 2), "/fixture/storage", (1, 3), (1, 4), "5",
    )
    checked = SimpleNamespace(
        order_id=oid, manifest_sha256=envelope["manifest_sha256"], operations_epoch=6, operations_lock_id=(1, 6),
        claim_custody=prepared._ClaimCustody((1, 7), (1, 8)), worker_manifest_sha256="b" * 64,
        product=prepared._ProductAdmission("AUTH-FIXTURE", "c" * 64, 1, 2, 3600),
        instance=instance, work_order="PRIVATE-FIXTURE", deadline_epoch_ms=int(end.timestamp() * 1000),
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
                          "afo_lifecycle_events")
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
    with closing(sqlite3.connect(parked.path)) as c, c:
        sql = c.execute("SELECT sql FROM sqlite_schema WHERE name=?", (trigger,)).fetchone()[0]
        c.execute(f"DROP TRIGGER {trigger}")
        c.execute(mutation)
        c.execute(sql)
    before = _rows(parked)
    with pytest.raises(Refused, match=prepared.CLAIM_HELD):
        parked.claim()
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
