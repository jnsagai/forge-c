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
        with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_ROUTE_FENCED"):
            c.execute(mutation)
    assert parked.claim() == {**result, "replayed": True}


def test_incomplete_private_conductor_arguments_do_not_initialize_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(conductor, "Conductor", lambda *args: pytest.fail("ordinary conductor was opened"))
    with pytest.raises(SystemExit) as exc:
        conductor.main(["--private-prepared-root", str(tmp_path), "--max-cycles", "1"])
    assert exc.value.code == 2
