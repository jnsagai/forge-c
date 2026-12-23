"""AFO M2 (T016-T025; AT-010..AT-016, AT-021, AT-041): durable queue, pinned approved intake, guarded transitions,
fenced leases, idempotent outbox, deterministic scheduler, concurrency, idle zero model calls, backup/restore."""
import hashlib
import json
import multiprocessing as mp
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from forge_factory.afo import authz, cli, policy, scheduler
from forge_factory.afo.queue import QueueError, Store, validate_intake
from forge_factory.common import REPO_ROOT

NOW = datetime.now(UTC)
OK = {"mount": lambda: True, "fabro": lambda: True, "gateway": lambda: True, "mcp": lambda: True}


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    r = tmp_path / "repo"
    (r / "afo-manifests").mkdir(parents=True)
    return r


def _manifest(repo, name="m1", body=None):
    p = repo / "afo-manifests" / f"{name}.json"
    p.write_text(json.dumps(body or {"example": "examples/0002b-arm_55_rcc_hal", "provided_from": "WO-LL-r125",
                                     "model": "deepseek-flash", "acp_authors": "codex"}))
    return f"afo-manifests/{name}.json", hashlib.sha256(p.read_bytes()).hexdigest()


def _env(repo, rid="RCC-HAL-1", name="m1", prio="NORMAL", model="deepseek-flash", **over):
    ref, sha = _manifest(repo, name)
    return {"schema_version": "1.0", "request_id": rid, "tenant_scope": "local", "manifest_sha256": sha,
            "input_manifest_ref": ref, "approved_by": "Jefferson", "authorization_ref": "AUTH-1",
            "driver_class": "STM32N6_RCC_HAL", "target": "Arm Cortex-M55", "safety_scope": "SC-RCC-2026-10-18",
            "model_profile": model, "submitted_utc": "2026-10-19T08:00:00Z", "priority": prio, **over}


def test_store_migrates_with_wal_full_sync_and_private_file(repo):
    s = Store()
    from forge_factory.afo.queue import MIGRATIONS

    assert s.schema_version() == len(MIGRATIONS)
    c = s.connect()
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal" and c.execute("PRAGMA synchronous").fetchone()[0] == 2
    assert oct(s.path.stat().st_mode & 0o777) == "0o600"
    assert Store().schema_version() == len(MIGRATIONS)                        # re-open is a no-op migration


def test_unadopted_schema_reference_allows_only_the_final_schema_version():
    from forge_factory.afo.private_prepared_launch import _prepared_queue_schema
    from forge_factory.afo.private_unadopted_schema import VERSION

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        with pytest.raises(QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            Store._migrate(connection, through=VERSION)
        connection.execute("BEGIN EXCLUSIVE")
        Store._migrate(connection, through=VERSION)
        assert connection.execute("SELECT version FROM afo_schema_version ORDER BY version").fetchall() == [(i,) for i in range(1, VERSION + 1)]
        assert connection.execute("SELECT COUNT(*) FROM afo_private_unadopted_settlement").fetchone()[0] == 0
        assert connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall() == _prepared_queue_schema(VERSION)
        for statement in (
            "INSERT INTO afo_schema_version VALUES (18,'fixture')",
            "UPDATE afo_schema_version SET applied_utc='fixture' WHERE version=17",
            "DELETE FROM afo_schema_version WHERE version=17",
            "INSERT INTO afo_checkpoints DEFAULT VALUES",
            "INSERT INTO afo_operator_actions DEFAULT VALUES",
            "INSERT INTO afo_control DEFAULT VALUES",
            "INSERT INTO afo_execution_liveness DEFAULT VALUES",
            "INSERT INTO afo_resource_ownership DEFAULT VALUES",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                connection.execute(statement)
        connection.execute("ROLLBACK")


def test_cancel_schema_reference_is_final_and_business_rows_fenced():
    from forge_factory.afo.private_cancel_schema import VERSION
    from forge_factory.afo.private_prepared_launch import _prepared_queue_schema

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        with pytest.raises(QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            Store._migrate(connection, through=VERSION)
        connection.execute("BEGIN EXCLUSIVE")
        Store._migrate(connection, through=VERSION)
        assert connection.execute("SELECT version FROM afo_schema_version ORDER BY version").fetchall() == [(i,) for i in range(1, VERSION + 1)]
        assert connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall() == _prepared_queue_schema(VERSION)
        for statement in (
            "INSERT INTO afo_schema_version VALUES (19,'fixture')",
            "UPDATE afo_schema_version SET applied_utc='fixture' WHERE version=18",
            "DELETE FROM afo_schema_version WHERE version=18",
            "INSERT INTO afo_execution_evidence VALUES ('fixture','NATIVE_TERMINAL','{}','fixture')",
            "INSERT INTO afo_lifecycle_events DEFAULT VALUES",
            "INSERT INTO afo_resource_ownership DEFAULT VALUES",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                connection.execute(statement)
        connection.execute("ROLLBACK")


def test_cancel_terminal_schema_reference_is_final_and_evidence_fenced():
    from forge_factory.afo.private_cancel_terminal_schema import VERSION
    from forge_factory.afo.private_prepared_launch import _prepared_queue_schema

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        with pytest.raises(QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            Store._migrate(connection, through=VERSION)
        connection.execute("BEGIN EXCLUSIVE")
        Store._migrate(connection, through=VERSION)
        assert connection.execute("SELECT version FROM afo_schema_version ORDER BY version").fetchall() == [(i,) for i in range(1, VERSION + 1)]
        assert connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall() == _prepared_queue_schema(VERSION)
        for statement in (
            "INSERT INTO afo_schema_version VALUES (20,'fixture')",
            "UPDATE afo_schema_version SET applied_utc='fixture' WHERE version=19",
            "DELETE FROM afo_schema_version WHERE version=19",
            "INSERT INTO afo_execution_evidence VALUES ('fixture','PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:1','{}','fixture')",
            "INSERT INTO afo_execution_evidence VALUES ('fixture','NATIVE_TERMINAL','{}','fixture')",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                connection.execute(statement)
        connection.execute("ROLLBACK")


@pytest.mark.parametrize("version", (10, 11, 12))
def test_pre_send_schema_reference_fences_lease_and_preserves_rollback(version):
    from forge_factory.afo.private_pre_send_schema import VERSION

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        connection.execute("BEGIN EXCLUSIVE")
        Store._migrate(connection, through=version)
        connection.execute("COMMIT")
        original = connection.serialize()
        with pytest.raises(QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            Store._migrate(connection, through=VERSION)
        assert connection.serialize() == original
        connection.execute("BEGIN EXCLUSIVE")
        Store._migrate(connection, through=VERSION)
        assert connection.execute("SELECT COUNT(*) FROM afo_private_pre_send_closure").fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
            connection.execute("INSERT INTO afo_leases VALUES ('scope','owner',1,5,1)")
        connection.execute("ROLLBACK")
        assert connection.serialize() == original


def test_pre_send_schema_reference_only_allows_the_parked_close_projection(repo, tmp_path):
    from forge_factory.afo.durable import canonical, digest
    from forge_factory.afo.private_pre_send_schema import FIELDS, KIND, SCHEMA, VERSION
    from forge_factory.afo.queue import (
        CONDUCTOR_EVENT_PRODUCER,
        PRIVATE_ENDED_OUTCOME,
        PRIVATE_INTAKE_OWNER,
        PRIVATE_QUEUE_FILENAME,
        order_id_for,
    )

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN EXCLUSIVE")
        Store._migrate(connection, through=10)
        connection.execute("COMMIT")
        parked_image = connection.serialize()
        connection.execute("BEGIN EXCLUSIVE")
        store = Store(tmp_path / "unused.sqlite3", _prepared_connection=connection)
        stamp = NOW.isoformat(timespec="microseconds")
        connection.execute("INSERT INTO afo_control VALUES (?,?,?,?)", (PRIVATE_INTAKE_OWNER, "test", stamp,
                                                                          CONDUCTOR_EVENT_PRODUCER))
        envelope = _env(repo)
        oid = order_id_for(envelope["tenant_scope"], envelope["request_id"])
        store._submit_in(connection, envelope, oid, 1, private=True)
        Store._migrate(connection, through=VERSION)
        receipt = dict.fromkeys(FIELDS)
        receipt.update(schema=SCHEMA, order_id=oid, manifest_sha256=envelope["manifest_sha256"],
                       envelope_sha256=digest(envelope), predecessor_version=10, order_version=2,
                       order_sha256=digest(dict(connection.execute("SELECT * FROM afo_work_orders").fetchone())),
                       prior_events_sha256="b" * 64, journal_id=[1, 2], attempt_scope_id=oid + "-a1",
                       recorded_at=stamp, operations_epoch=1,
                       ended_cause={"kind": "STOP", "observed_at": stamp, "control": {"mode": "STOPPED", "epoch": 2}})
        with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
            store._transition(connection, oid, "BLOCKED", PRIVATE_ENDED_OUTCOME, expect_version=2, event_at=stamp,
                              terminal_reason=PRIVATE_ENDED_OUTCOME)
        values = ("order:" + oid, KIND, canonical(receipt).decode(), digest(receipt))
        connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)", values)
        connection.execute("UPDATE afo_work_orders SET state='BLOCKED',version=3,terminal_reason=?", (PRIVATE_ENDED_OUTCOME,))
        payload = {"from": "QUEUED", "reason": PRIVATE_ENDED_OUTCOME}
        event = store._event_record("state:BLOCKED", oid, None, payload, "INFO", 2, stamp)
        with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
            connection.execute(
                "INSERT INTO afo_lifecycle_events (seq,event_id,occurred_utc,type,order_id,attempt_id,record)"
                " VALUES (-1,?,?,?,?,NULL,?)", (event["event_id"], stamp, event["type"], oid, json.dumps(event)),
            )
        for field in ("payload", "evidence_refs"):
            encoded = json.dumps(event[field], separators=(",", ":"))
            malformed = json.dumps({**event, field: encoded})
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                connection.execute(
                    "INSERT INTO afo_lifecycle_events (event_id,occurred_utc,type,order_id,attempt_id,record)"
                    " VALUES (?,?,?,?,NULL,?)", (event["event_id"], stamp, event["type"], oid, malformed),
                )
        connection.execute("UPDATE sqlite_sequence SET seq=4 WHERE name='afo_lifecycle_events'")
        with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
            store._event(connection, "state:BLOCKED", oid, payload=payload, occurred_utc=stamp)
        connection.execute("UPDATE sqlite_sequence SET seq=2 WHERE name='afo_lifecycle_events'")
        store._event(connection, "state:BLOCKED", oid, payload=payload, occurred_utc=stamp)
        for statement, params in (
            ("INSERT OR REPLACE INTO afo_execution_evidence VALUES (?,?,?,?)", values),
            ("DELETE FROM afo_execution_evidence", ()),
            ("UPDATE afo_lifecycle_events SET forwarded=1", ()),
            ("UPDATE afo_work_orders SET version=4", ()),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_SETTLEMENT_FENCED"):
                connection.execute(statement, params)
        assert [row[0] for row in connection.execute("SELECT type FROM afo_lifecycle_events ORDER BY seq")] == [
            "afo.submitted", "afo.state_queued", "afo.state_blocked",
        ]
        assert connection.execute("SELECT COUNT(*) FROM afo_attempts").fetchone()[0] == 0

    path = tmp_path / PRIVATE_QUEUE_FILENAME
    path.write_bytes(parked_image)
    with closing(sqlite3.connect(path)) as connection:
        with pytest.raises(QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            Store._migrate(connection, through=VERSION, _settlement_writer=VERSION)
        connection.execute("INSERT INTO afo_control VALUES (?,?,?,?)", (PRIVATE_INTAKE_OWNER, "test", stamp,
                                                                          CONDUCTOR_EVENT_PRODUCER))
        store = Store(path, _prepared_connection=connection)
        with pytest.raises(QueueError, match="PRIVATE_PREPARED_ROUTE_REQUIRED"):
            store._migrate_private_pre_send_in(connection)
        assert connection.execute("SELECT max(version) FROM afo_schema_version").fetchone()[0] == 10


def test_intake_pins_the_manifest_is_idempotent_and_detects_conflicts(repo):
    s = Store()
    env = _env(repo)
    oid, created = s.submit(env, repo=repo, max_queued=10)
    assert created and s.order(oid)["state"] == "QUEUED"
    assert s.submit(env, repo=repo, max_queued=10) == (oid, False)           # same request + hash: same order
    with pytest.raises(QueueError) as e:
        s.submit({**env, "manifest_sha256": "f" * 64}, repo=repo, max_queued=10)
    assert e.value.code == "INTAKE_MANIFEST_HASH_MISMATCH"                     # pinned to the file content
    _, sha2 = _manifest(repo, "m1", {"example": "changed"})                      # same request, new manifest
    with pytest.raises(QueueError) as e:
        s.submit({**env, "manifest_sha256": sha2}, repo=repo, max_queued=10)
    assert e.value.code == "CONFLICT" and s.events(oid)[-1]["type"] == "afo.intake_conflict"
    for bad, code in (({"input_manifest_ref": "../../etc/passwd"}, "INTAKE_MANIFEST_MISSING"),
                      ({"priority": "URGENT"}, "INTAKE_SCHEMA")):
        with pytest.raises(QueueError) as e:
            s.submit({**_env(repo, rid="X2", name="m2"), **bad}, repo=repo, max_queued=10)
        assert e.value.code == code
    with pytest.raises(QueueError) as e:
        s.submit(_env(repo, rid="X3", name="m3"), repo=repo, max_queued=1)
    assert e.value.code == "INTAKE_BACKLOG_FULL"
    with pytest.raises(QueueError) as e:
        s.submit(_env(repo, rid="X4", name="m4"), repo=repo, max_queued=10, approve=lambda env: (False, "AUTH_REVOKED"))
    assert e.value.code == "INTAKE_NOT_APPROVED"


@pytest.mark.parametrize("markers", [
    {"schema": "forge-c/private-prepared-launch/1"},
    {"schema": "forge-c/private-prepared-launch/2"},
    {"schema": "forge-c/private-prepared-launch/2", "purpose": "unrelated"},
    {"purpose": "SWE3_INTAKE_NO_INFERENCE"},
    {"schema": "forge-c/private-prepared-launch/1", "purpose": "SWE3_INTAKE_NO_INFERENCE"},
])
def test_ordinary_intake_refuses_private_prepared_manifest_before_approval_or_writes(repo, monkeypatch, markers):
    store = Store()
    envelope = _env(repo)
    manifest_path = repo / envelope["input_manifest_ref"]
    raw = json.dumps(markers).encode("utf-8")
    manifest_path.write_bytes(raw)
    envelope["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
    expected_order_id = validate_intake(envelope, repo=repo)
    reads = []
    read_bytes = Path.read_bytes

    def observe_read(path):
        if path == manifest_path:
            reads.append(path)
        return read_bytes(path)

    def unexpected(*args, **kwargs):
        pytest.fail("Private prepared intake reached ordinary approval or a queue transaction")

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "read_bytes", observe_read)
        scoped.setattr(store, "tx", unexpected)
        with pytest.raises(QueueError, match="^PRIVATE_PREPARED_ROUTE_REQUIRED$"):
            store.submit(envelope, repo=repo, max_queued=10, approve=unexpected)
        assert reads == [manifest_path]
        with pytest.raises(QueueError, match="^INTAKE_MANIFEST_HASH_MISMATCH:"):
            store.submit({**envelope, "manifest_sha256": "0" * 64}, repo=repo, max_queued=10, approve=unexpected)

    assert store.order(expected_order_id) is None
    assert store.commands() == []
    assert store.events(expected_order_id) == []


def test_ordinary_intake_still_accepts_non_json_manifest(repo):
    store = Store()
    envelope = _env(repo)
    manifest = b"existing non-JSON launch input\n"
    (repo / envelope["input_manifest_ref"]).write_bytes(manifest)
    envelope["manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
    order_id, created = store.submit(envelope, repo=repo, max_queued=10, approve=lambda _: (True, "PILOT"))
    assert created and store.order(order_id)["state"] == "QUEUED"


def test_ordinary_store_cannot_hold_a_private_order(repo):
    from forge_factory.afo.queue import order_id_for

    store = Store()
    normal, _ = store.submit(_env(repo), repo=repo, max_queued=10)
    envelope = _env(repo, rid="FIXTURE-PARKED", name="parked", prio="HIGH")
    parked = order_id_for(envelope["tenant_scope"], envelope["request_id"])
    with pytest.raises(QueueError, match="^PRIVATE_PREPARED_ROUTE_REQUIRED$"), store.tx() as c:
        Store(store.path, _prepared_connection=c)._submit_in(c, envelope, parked, 10, private=True)
    assert store.order(parked) is None
    assert store.next_candidate(3600)["order_id"] == normal


def test_parked_private_order_is_fenced_from_ordinary_lifecycle_statements(repo, tmp_path):
    from forge_factory.afo.queue import order_id_for

    envelope = _env(repo, rid="FIXTURE-PARKED", name="parked", prio="HIGH")
    parked = order_id_for(envelope["tenant_scope"], envelope["request_id"])
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as c:
        c.row_factory = sqlite3.Row
        Store._migrate(c, through=10)
        assert Store(tmp_path / "unused.sqlite3", _prepared_connection=c)._submit_in(
            c, envelope, parked, 10, private=True) == (parked, True)
        for statement, params in (
            ("UPDATE afo_work_orders SET state='ADMITTED' WHERE order_id=?", (parked,)),
            ("INSERT INTO afo_attempts (attempt_id,order_id,seq,state,record,created_utc) VALUES (?,?,?,?,?,?)",
             ("bypass-attempt", parked, 1, "PREPARED", "{}", NOW.isoformat())),
            ("INSERT INTO afo_commands_outbox (command_id,kind,idempotency_key,order_id,fencing_epoch,payload,state,"
             "created_utc) VALUES (?,?,?,?,?,?,?,?)",
             ("bypass-command", "FABRO_LAUNCH", "key", parked, 1, "{}", "PENDING", NOW.isoformat())),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="PRIVATE_PREPARED_ROUTE_FENCED"):
                c.execute(statement, params)
        assert c.execute("SELECT state FROM afo_work_orders").fetchone()[0] == "QUEUED"
        assert c.execute("SELECT (SELECT COUNT(*) FROM afo_attempts)+(SELECT COUNT(*) FROM afo_commands_outbox)"
                         ).fetchone()[0] == 0


def test_queue_migration_prefix_and_upgrade_remain_in_caller_transaction():
    from contextlib import closing

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        Store._migrate(connection)
        assert connection.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0] == 9
        assert "launch_scope" not in {row[1] for row in connection.execute("PRAGMA table_info(afo_work_orders)")}
        connection.execute("COMMIT")

        connection.execute("BEGIN IMMEDIATE")
        Store._migrate(connection, through=10)
        assert "launch_scope" in {row[1] for row in connection.execute("PRAGMA table_info(afo_work_orders)")}
        connection.execute("ROLLBACK")
        assert connection.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0] == 9
        assert "launch_scope" not in {row[1] for row in connection.execute("PRAGMA table_info(afo_work_orders)")}

        connection.execute("BEGIN IMMEDIATE")
        Store._migrate(connection, through=11)
        connection.execute("COMMIT")
        assert connection.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0] == 11
        with pytest.raises(QueueError, match="^PRIVATE_PREPARED_ROUTE_REQUIRED$"):
            Store._migrate(connection)
        with pytest.raises(QueueError, match="AFO_SCHEMA_DOWNGRADE_FORBIDDEN"):
            Store._migrate(connection, through=9)


def test_queue_owner_migrates_existing_ordinary_orders(repo, monkeypatch):
    from forge_factory.afo import queue

    path = repo / "previous.sqlite3"
    envelope = _env(repo)
    order_id = queue.order_id_for(envelope["tenant_scope"], envelope["request_id"])
    with monkeypatch.context() as previous:
        previous.setattr(queue, "MIGRATIONS", queue.MIGRATIONS[:-1])
        store = Store(path)
        with store.tx() as c:
            c.execute("INSERT INTO afo_work_orders (order_id,tenant_scope,request_id,manifest_sha256,input_manifest_ref,"
                      "envelope,priority,state,created_utc,created_epoch) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (order_id, envelope["tenant_scope"], envelope["request_id"], envelope["manifest_sha256"],
                       envelope["input_manifest_ref"], json.dumps(envelope), "NORMAL", "QUEUED", NOW.isoformat(), 1))
    with pytest.raises(QueueError, match="AUTHORITATIVE_DATABASE_SCHEMA_UNAVAILABLE"):
        Store(path, must_exist=True)
    Store(path)
    migrated = Store(path, must_exist=True)
    order = migrated.next_candidate(3600)
    assert order["order_id"] == order_id and migrated.schema_version() == 9
    assert "launch_scope" not in order


def test_transitions_follow_the_contract_fsm_with_cas_and_audit(repo):
    s = Store()
    oid, _ = s.submit(_env(repo), repo=repo, max_queued=10)
    with pytest.raises(QueueError):
        s.transition(oid, "READY_FOR_OFFLINE_REVIEW", "skip ahead")             # not an edge from QUEUED
    assert s.events(oid)[-1]["type"] == "afo.transition_denied"
    v = s.order(oid)["version"]
    with pytest.raises(QueueError):
        s.transition(oid, "PAUSED", "stale writer", expect_version=v - 1)
    assert s.transition(oid, "PAUSED", "operator", expect_version=v)
    n = len(s.events(oid))
    assert s.transition(oid, "PAUSED", "again") is False and len(s.events(oid)) == n   # idempotent no-op
    s.transition(oid, "QUEUED", "resume")
    s.transition(oid, "BLOCKED", "test")
    with pytest.raises(QueueError):
        s.transition(oid, "QUEUED", "no re-entry after terminal")


def test_leases_fence_a_stale_scheduler(repo):
    s = Store()
    oid, _ = s.submit(_env(repo), repo=repo, max_queued=10)
    e1 = s.acquire_lease("scheduler", "A", ttl=60, now=1000)
    assert e1 == 1 and s.acquire_lease("scheduler", "B", ttl=60, now=1030) is None
    assert s.acquire_lease("scheduler", "A", ttl=60, now=1030) == 1          # renewal keeps the epoch
    e2 = s.acquire_lease("scheduler", "B", ttl=60, now=1200)                 # A expired: takeover, new epoch
    assert e2 == 2
    with pytest.raises(QueueError) as e:
        s.admit(oid, epoch=e1, scope="scheduler", policy_sha256="x", authorization_id=None, max_concurrent=1)
    assert e.value.code == "FENCED" and s.order(oid)["state"] == "QUEUED"
    aid = s.admit(oid, epoch=e2, scope="scheduler", policy_sha256="x", authorization_id=None, max_concurrent=1)
    assert aid == f"{oid}-a1" and [c["kind"] for c in s.commands("PENDING")] == ["FABRO_LAUNCH"]
    with s.tx() as c:
        s._enqueue(c, "FABRO_LAUNCH", f"launch:{aid}", oid, aid, e2, {"attempt_id": aid})   # replayed intent
    assert len(s.commands()) == 1
    s.attempt_transition(aid, "DISPATCH_PENDING")
    with pytest.raises(QueueError):
        s.attempt_transition(aid, "SUCCEEDED")                               # not an attempt edge


# the AFO logic tests use two pre-approved profiles (the shipped policy since 2026-10-25 has only codex-claude, the
# production line); the profile names are labels here, the launcher is never called with them
LOGIC_PROFILES = ["deepseek-flash", "codex-gpt-6.1-sol"]


def logic_policy(tmp_path, **update):
    """The shipped policy with the two logic-test profiles (OBSERVE_ONLY unless `update` says otherwise)."""
    pol = yaml.safe_load((REPO_ROOT / "config/factory/afo-policy.yaml").read_text())
    pol["engineering"]["allowed_model_profiles"] = list(LOGIC_PROFILES)
    pol.pop("authorization_ref", None)
    pol.update({"mode": "OBSERVE_ONLY", **update})
    pp = tmp_path / "afo-policy.yaml"
    pp.write_text(yaml.safe_dump(pol))
    return pp


def _pilot(tmp_path, monkeypatch):
    key = tmp_path / "k"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    signers = tmp_path / "signers"
    signers.write_text(f'Jefferson namespaces="{authz.NAMESPACE}" {(tmp_path / "k.pub").read_text()}')
    pp = logic_policy(tmp_path, mode="PILOT", authorization_ref="AUTH-1")
    adir = tmp_path / "auth"
    adir.mkdir()
    sha = policy.load(pp).sha256
    rec = {"schema_version": "1.0", "authorization_id": "AUTH-1", "approver": "Jefferson", "approval_evidence_ref": "t",
           "issued_utc": "2026-01-01T00:00:00Z", "expires_utc": "2099-01-01T00:00:00Z", "policy_sha256": sha,
           "mode": "PILOT", "allowed_actions": ["submit_workorder", "launch_workorder"],
           "scope": {"driver_classes": ["STM32N6_RCC_HAL"]}, "signature_ref": "AUTH-1.sig", "revoked_utc": None}
    (adir / "AUTH-1.json").write_text(json.dumps(rec))
    authz.sign(adir / "AUTH-1.json", key)
    monkeypatch.setattr(authz, "AUTH_DIR", adir)
    monkeypatch.setattr(authz, "ALLOWED_SIGNERS", signers)
    orig = authz.verify
    monkeypatch.setattr(authz, "verify", lambda a, **kw: orig(a, **{**kw, "allowed_signers": signers}))
    monkeypatch.setattr(policy, "POLICY_PATH", pp)
    return policy.load(pp, auth_base=adir)


def test_scheduler_by_mode_with_authority_preflight_backoff_and_budget(repo, tmp_path, monkeypatch):
    s = Store()
    obs = policy.load(logic_policy(tmp_path))
    oid, _ = s.submit(_env(repo), repo=repo, max_queued=10)
    r = scheduler.cycle(s, "A", eff=obs, probes=OK)
    assert r["action"] == "simulated" and r["would"] == "admit" and s.order(oid)["state"] == "QUEUED"
    pilot = _pilot(tmp_path, monkeypatch)
    assert pilot.mode == "PILOT" and cli.approve(_env(repo), pilot) == (True, "AUTH_OK")
    down = {**OK, "fabro": lambda: False}
    r1 = scheduler.cycle(s, "A", eff=pilot, probes=down, now=time.time())
    assert r1["action"] == "deferred" and r1["issues"] == ["FABRO_UNAVAILABLE"] and r1["wait_s"] == 60
    assert scheduler.cycle(s, "A", eff=pilot, probes=OK)["action"] == "idle"          # backing off
    r2 = scheduler.cycle(s, "A", eff=pilot, probes=down, now=time.time() + 61)
    assert r2["wait_s"] == 120                                                          # exponential, bounded
    s.set_control("paused", "1", "op", "maintenance")
    assert scheduler.cycle(s, "A", eff=pilot, probes=OK, now=time.time() + 400)["code"] == "PAUSED"
    s.set_control("paused", "0", "op", "done")
    r3 = scheduler.cycle(s, "A", eff=pilot, probes=OK, now=time.time() + 400)
    assert r3["action"] == "admitted" and s.order(oid)["state"] == "ADMITTED"
    oid2, _ = s.submit(_env(repo, rid="RCC-HAL-2", name="m2"), repo=repo, max_queued=10)
    assert scheduler.cycle(s, "A", eff=pilot, probes=OK)["code"] == "CAPACITY"          # one worker
    oid3, _ = s.submit(_env(repo, rid="RCC-HAL-3", name="m3", model="qwen3:8b"), repo=repo, max_queued=10)
    s.transition(oid2, "PAUSED", "hold")
    r4 = scheduler.cycle(s, "A", eff=pilot, probes=OK)
    assert r4["action"] in ("refused", "blocked") and s.order(oid3)["state"] in ("QUEUED", "BLOCKED")


@pytest.mark.parametrize("dependency_down", [False, True])
def test_local_capacity_wait_stays_short_without_releasing_terminal_execution(repo, tmp_path, monkeypatch, dependency_down):
    from forge_factory.afo.execution_lifecycle import Executions
    from forge_factory.afo.mission_ledger import MissionLedger
    from test_da014_protocol import limits

    monkeypatch.delenv("FORGE_OPERATIONS_INTENT", raising=False)
    monkeypatch.setenv("FORGE_DURABLE_AUTONOMY", "1")
    store = Store()
    oid, _ = store.submit(_env(repo), repo=repo, max_queued=10)
    eff = _pilot(tmp_path, monkeypatch)
    monkeypatch.setattr(scheduler, "launch_manifest", lambda order: json.loads((repo / order["input_manifest_ref"]).read_text()))
    ledger = MissionLedger(store)
    ledger.register("capacity-fixture", "fixture:capacity-wait", limits(), "AUTH-1", authorize=lambda *_: True)
    ledger.link("capacity-fixture", oid)
    ledger.execution("capacity-fixture", "other-job", "PRODUCT", reserved_tokens=32, imported=True)
    execution = Executions(store)
    execution.reserve("other-job", "capacity-fixture", "a" * 32)
    execution.dispatch_intent("other-job")
    execution.outcome("other-job", "BLOCKED", "Synthetic terminal outcome without native quiescence")
    snapshot = ledger.snapshot("capacity-fixture")
    # Real repeated busy deferrals: history is retained, never cleared to admit.
    now = time.time()
    for _ in range(7):
        store.defer(oid, "NATIVE_INFERENCE_CAPACITY_HELD", base_s=0, cap_s=0, now=now)
    probes = {**OK, "capacity": lambda: True, "fabro": lambda: not dependency_down}
    first = scheduler.cycle(store, "capacity-owner", eff=eff, probes=probes, now=now)
    assert first["action"] == "deferred" and "NATIVE_INFERENCE_CAPACITY_HELD" in first["issues"]
    assert first["wait_s"] == (3600 if dependency_down else 15)
    assert store.order(oid)["defer_count"] == 8 and store.order(oid)["state"] == "QUEUED"
    assert execution.get("other-job")["resource_lease"] == "HELD"
    assert ledger.snapshot("capacity-fixture") == snapshot
    assert scheduler.cycle(store, "capacity-owner", eff=eff, probes=probes, now=now + 14)["action"] == "idle"
    if dependency_down:
        return  # Mixed dependency failure keeps the ordinary exponential cooldown.
    again = scheduler.cycle(store, "capacity-owner", eff=eff, probes=probes, now=now + 15)
    assert again["wait_s"] == 15 and store.order(oid)["defer_count"] == 9
    assert execution.get("other-job")["resource_lease"] == "HELD"
    # Synthetic local boundary proof: this test launched no native/provider.
    assert execution.not_dispatched("other-job", failure_type="FIXTURE_NO_NATIVE_LAUNCH")["resource_lease"] == "RELEASED"
    assert scheduler.cycle(store, "capacity-owner", eff=eff, probes=probes, now=now + 29)["action"] == "idle"
    admitted = scheduler.cycle(store, "capacity-owner", eff=eff, probes=probes, now=now + 30)
    assert admitted["action"] == "admitted" and store.order(oid)["state"] == "ADMITTED"
    assert store.order(oid)["defer_count"] == 9 and ledger.snapshot("capacity-fixture") == snapshot


def test_priority_aging_prevents_starvation(repo):
    s = Store()
    low, _ = s.submit(_env(repo, rid="LOW", name="l", prio="LOW"), repo=repo, max_queued=10)
    time.sleep(0.05)
    high, _ = s.submit(_env(repo, rid="HIGH", name="h", prio="HIGH"), repo=repo, max_queued=10)
    t0 = s.order(high)["created_epoch"]
    assert s.next_candidate(aging_s=3600, now=t0 + 1)["order_id"] == high
    assert s.next_candidate(aging_s=3600, now=t0 + 3 * 3600)["order_id"] == high      # equal waits: still HIGH
    assert s.next_candidate(aging_s=0.01, now=t0 + 0.05)["order_id"] == low           # LOW has waited longer


def _submit_proc(args):
    import os
    state, repo, env = args
    os.environ["FORGE_STATE_DIR"] = state
    from pathlib import Path

    from forge_factory.afo.queue import Store as S
    return S().submit(env, repo=Path(repo), max_queued=100)[0]


def test_concurrent_duplicate_submits_make_one_order(repo, tmp_path):
    env = _env(repo)
    Store()
    with mp.get_context("spawn").Pool(6) as pool:
        ids = pool.map(_submit_proc, [(str(tmp_path / "state"), str(repo), env)] * 12)
    assert len(set(ids)) == 1 and len(Store().orders()) == 1
    assert sum(e["type"] == "afo.submitted" for e in Store().events()) == 1


def test_idle_conductor_makes_no_model_call(repo, monkeypatch):
    from forge_factory.afo import conductor
    from forge_factory.supervisor import service

    service.MODEL_CALLS["blocked_attempts"] = 0
    assert conductor.Conductor(0.05, max_cycles=5).run() == 0
    assert service.MODEL_CALLS["blocked_attempts"] == 0
    assert json.loads(conductor.heartbeat_path().read_text())["detail"].startswith("idle")


def test_backup_restore_and_event_forwarding_once(repo, tmp_path):
    s = Store()
    oid, _ = s.submit(_env(repo), repo=repo, max_queued=10)
    seen = []
    assert s.forward_events(lambda *a, **k: seen.append(k["payload_ref"])) == 2 and s.forward_events(lambda *a, **k: 0) == 0
    b = s.backup(tmp_path / "bk" / "c.sqlite3")
    assert b["integrity"] == "ok"
    r = Store.restore(tmp_path / "bk" / "c.sqlite3", tmp_path / "restored" / "c.sqlite3")
    assert r["integrity"] == "ok" and Store(tmp_path / "restored" / "c.sqlite3").order(oid)["state"] == "QUEUED"
    with pytest.raises(QueueError):
        Store.restore(tmp_path / "bk" / "c.sqlite3", s.path)                 # never overwrite the live store
    (tmp_path / "bad.sqlite3").write_bytes(b"not a database" * 100)
    with pytest.raises(Exception):  # noqa: B017 - corrupt backups are refused either way
        Store.restore(tmp_path / "bad.sqlite3", tmp_path / "x" / "c.sqlite3")


def test_operator_cli_controls_are_recorded_and_need_a_reason(repo, capsys):
    s = Store()
    s.submit(_env(repo), repo=repo, max_queued=10)
    assert cli.main(["status"]) == 0 and json.loads(capsys.readouterr().out)["orders"] == {"QUEUED": 1}
    assert cli.main(["pause"]) == 3                                          # no reason: refused
    assert cli.main(["pause", "--reason", "maintenance window"]) == 0
    assert cli.main(["drain", "--reason", "finish in-flight"]) == 0
    assert Store().control() == {"paused": "1", "draining": "1"}
    assert cli.main(["resume", "--reason", "done"]) == 0
    assert Store().control() == {"paused": "0", "draining": "0"}
    with Store().tx() as c:
        acts = [r["action"] for r in c.execute("SELECT action FROM afo_operator_actions ORDER BY seq")]
    assert acts == ["paused=1", "draining=1", "paused=0", "draining=0"]
    assert cli.approve(_env(repo), policy.load())[0] is False                # OBSERVE_ONLY: intake refused
