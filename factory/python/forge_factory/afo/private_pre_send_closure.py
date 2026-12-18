"""Verify predecessors of the scoped private order closure."""

from __future__ import annotations

import json
import math
import os
import re
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import yaml

from ..common import sha256_bytes
from ..reliability.recovery import SideEffectJournal
from . import policy, private_prepared_launch as prepared, product_job
from .durable import Refused, canonical, digest
from .execution_lifecycle import Executions
from .mission_ledger import MissionLedger
from .private_pre_send_schema import KIND as _CLOSURE_KIND, MAX_BYTES as _CLOSURE_LIMIT, SCHEMA as _CLOSURE_SCHEMA, VERSION
from .private_terminal_settlement import _ended_revocations, _expired_at
from .queue import (CONDUCTOR_EVENT_PRODUCER, PRIVATE_ENDED_OUTCOME, PRIVATE_INTAKE_OWNER, PRIVATE_INTAKE_SCOPE,
                    PRIVATE_SEND_FENCE_VERSION, Store, order_id_for)

FENCED = "PRIVATE_PREPARED_SETTLEMENT_FENCED"
_PREDECESSOR_VERSIONS = (prepared._PARKED_QUEUE_VERSION, prepared._CLAIM_QUEUE_VERSION, PRIVATE_SEND_FENCE_VERSION)
_EVENT_COLUMNS = ("event_id", "occurred_utc", "type", "order_id", "attempt_id")
_UTC_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class _Predecessor:
    version: int
    order: dict
    attempt_id: str
    prior_events_sha256: str
    product_policy: dict | None
    claim: dict | None
    reservation: dict | None
    binding: dict | None
    receipt_directory_id: tuple | None
    latest_original_us: int
    product_deadline: float | None
    verify_files: Callable[[], None] = field(compare=False, repr=False)


@dataclass(frozen=True)
class _AuthoritySample:
    cause: dict
    worker_authority: dict | None
    wall: datetime
    monotonic_ns: int


def _require(condition):
    prepared._require(condition, FENCED)


def _utc_stamp(raw):
    try:
        value = datetime.fromisoformat(raw)
    except (ValueError, TypeError) as exc:
        raise Refused(FENCED) from exc
    _require(value.utcoffset() == timedelta(0))
    return value


def _queue_stamp(raw):
    value = _utc_stamp(raw)
    _require(value.strftime("%Y-%m-%dT%H:%M:%S.%fZ") == raw)
    return value


def _microseconds(value):
    delta = value - _UTC_EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def _finite_epoch(value):
    _require(type(value) is float and math.isfinite(value) and value > 0)
    return value


def _epoch_lower_bound(value):
    numerator, denominator = _finite_epoch(value).as_integer_ratio()
    # Round upwards to the first instant the microsecond-resolution observer can attest.
    return -(-numerator * 1_000_000 // denominator)


def _matched_order(connection, identity, envelope, version):
    rows = connection.execute("SELECT * FROM afo_work_orders LIMIT 2").fetchall()
    _require(len(rows) == 1)
    stored = dict(rows[0])
    oid = order_id_for(envelope["tenant_scope"], envelope["request_id"])
    _require(identity.order_id == oid and re.fullmatch(r"afo-[0-9a-f]{16}", oid) is not None)
    parked = version == prepared._PARKED_QUEUE_VERSION
    expected = {
        "order_id": oid, "tenant_scope": envelope["tenant_scope"], "request_id": envelope["request_id"],
        "manifest_sha256": identity.manifest_sha256, "input_manifest_ref": envelope["input_manifest_ref"],
        "envelope": json.dumps(envelope, sort_keys=True), "priority": envelope.get("priority", "NORMAL"),
        "state": "QUEUED" if parked else "ADMITTED", "version": 2 if parked else stored["version"],
        "created_utc": stored["created_utc"], "created_epoch": stored["created_epoch"],
        "admitted_utc": None if parked else stored["admitted_utc"], "not_before_epoch": 0.0, "defer_count": 0,
        "policy_sha256": None if parked else stored["policy_sha256"],
        "authorization_id": None if parked else envelope["authorization_ref"],
        "fencing_epoch": None if parked else stored["fencing_epoch"], "terminal_reason": None,
        "waiting_since_epoch": None, "launch_scope": PRIVATE_INTAKE_SCOPE, "launch_envelope_sha256": digest(envelope),
    }
    _require(stored == expected and type(stored["not_before_epoch"]) is float)
    created_us = _microseconds(_queue_stamp(stored["created_utc"]))
    _require(_epoch_lower_bound(stored["created_epoch"]) <= created_us + 1)
    if not parked:
        _require(_queue_stamp(stored["admitted_utc"]) >= _queue_stamp(stored["created_utc"])
                 and type(stored["version"]) is int and type(stored["fencing_epoch"]) is int)
    return stored


def _product_policy(custody, order):
    raw = custody.snapshot.read(custody.owner.root / "authority/product/afo.yaml", code=FENCED)
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise Refused(FENCED) from exc
    grant = custody.owner.envelope["authorization_ref"]
    _require(isinstance(data, dict) and not policy.schema_errors(data) and not policy.floor_violations(data)
             and data["mode"] == "PILOT" and data["authorization_ref"] == grant
             and digest(data) == order["policy_sha256"])
    effective = policy.Effective("PILOT", "PILOT", order["policy_sha256"], data, authorization_id=grant)
    limits = (effective.get("queue.max_queued_orders"), effective.get("queue.max_concurrent_workorders"),
              effective.get("queue.priority_aging_seconds", 3600), effective.get("budgets.max_order_wall_seconds"),
              effective.get("budgets.max_model_tokens_per_order"))
    _require(all(type(value) is int and value > 0 for value in limits))
    return data, prepared._ProductAdmission(grant, effective.sha256, *limits)


def _worker_authority(custody, ref):
    from ..lrtx import swe3_preflight_cohort as cohort

    identity = custody.owner.evidence
    worker_root = identity.worker_output.parent
    marker = custody.snapshot.read(worker_root / cohort.MARKER, code=FENCED)
    enrollment = prepared._object(marker, prepared.LIMIT, FENCED)
    manifest, _, issued_ms, _ = cohort.historical_scope({cohort.MARKER: marker}, identity.worker_manifest_sha256)
    deadline, _, _ = prepared._check_worker_manifest(custody.snapshot, custody.manifest, custody.order,
                                                     identity.detail, manifest)
    raw = custody.snapshot.read(custody.owner.root / "authority/afo.yaml", code=FENCED)
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise Refused(FENCED) from exc
    history = enrollment["historical"]
    _require(isinstance(ref, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", ref) is not None
             and isinstance(data, dict) and not policy.schema_errors(data) and not policy.floor_violations(data)
             and data["mode"] in ("PILOT", "ACTIVE") and data["authorization_ref"] == ref
             and digest(data) == manifest["afo_policy_sha256"]
             and history["operations_lock"] == list(identity.operations_lock_id)
             and history["worker_root_id"] == list(custody.snapshot.directories[worker_root])
             and issued_ms < identity.deadline_epoch_ms <= deadline)
    return {"ref": ref, "enrollment": enrollment, "policy": data}


def _sample_ended_authority(custody, predecessor, worker_ref, previous=None):
    """Freeze the first supported end cause and reject changes across writer boundaries."""
    identity = custody.owner.evidence
    control = custody.control
    custody.snapshot.read(custody.owner.root / "authority/operations.json", code=prepared.AUTHORITY_CHANGED)
    predecessor.verify_files()
    now, monotonic_ns = prepared.datetime.now(UTC), time.monotonic_ns()
    _require(_microseconds(now) >= predecessor.latest_original_us
             and (previous is None or (now >= previous.wall and monotonic_ns >= previous.monotonic_ns)))
    observed_at = previous.cause["observed_at"] if previous is not None else now.isoformat(timespec="microseconds")
    cause = {"observed_at": observed_at, "control": control}
    worker = None
    if control["mode"] == "STOPPED" and control["epoch"] > identity.operations_epoch:
        cause["kind"] = "STOP"
    else:
        _require((control["mode"], control["epoch"]) == ("RUNNING", identity.operations_epoch))
        worker = _worker_authority(custody, worker_ref)
        revoked = _ended_revocations(custody, {"product": {"ref": custody.owner.envelope["authorization_ref"]},
                                              "worker": {"ref": worker["ref"]}})
        if revoked:
            cause.update(kind="REVOKED", revocations=revoked)
        else:
            cutoff = prepared._milliseconds_utc(identity.deadline_epoch_ms)
            deadline = predecessor.product_deadline
            observed = _utc_stamp(observed_at)
            _require(observed >= cutoff or (deadline is not None and _expired_at(observed, cutoff, deadline)))
            cause.update(kind="EXPIRED", prepared_cutoff_epoch_ms=identity.deadline_epoch_ms,
                         product_deadline_epoch=deadline)
    _require(previous is None or (cause == previous.cause and worker == previous.worker_authority))
    return _AuthoritySample(cause, worker, now, monotonic_ns)


def _project_closure(custody, predecessor, authority):
    predecessor.verify_files()
    identity = custody.owner.evidence
    order = predecessor.order
    record = {
        "schema": _CLOSURE_SCHEMA, "order_id": order["order_id"], "manifest_sha256": identity.manifest_sha256,
        "envelope_sha256": digest(custody.owner.envelope), "predecessor_version": predecessor.version,
        "order_version": order["version"], "order_sha256": digest(order), "operations_epoch": identity.operations_epoch,
        "prior_events_sha256": predecessor.prior_events_sha256, "journal_id": list(identity.claim_custody.journal_id),
        "attempt_scope_id": predecessor.attempt_id, "ended_cause": authority.cause,
        "recorded_at": authority.wall.isoformat(timespec="microseconds"), "claim": predecessor.claim,
        "reservation": predecessor.reservation, "product_policy": predecessor.product_policy,
        "worker_authority": authority.worker_authority, "binding": predecessor.binding,
        "receipt_directory_id": list(predecessor.receipt_directory_id) if predecessor.receipt_directory_id else None,
    }
    _require(_utc_stamp(record["recorded_at"]) >= _utc_stamp(authority.cause["observed_at"]))
    raw = canonical(record)
    _require(len(raw) <= _CLOSURE_LIMIT)
    return raw, sha256_bytes(raw)


def _close_booked_execution(store, connection, closure, reference):
    reservation = closure["reservation"]
    job = reservation["job_id"]
    owner = prepared._PreparedClaim._one(connection, "SELECT * FROM afo_resource_ownership")
    execution = prepared._PreparedClaim._one(connection, "SELECT * FROM afo_execution_liveness")
    _require(digest(dict(owner)) == reservation["inference_sha256"]
             and digest(dict(execution)) == reservation["execution_sha256"])
    current = prepared._stored_object(execution["record"], FENCED)
    if reservation["intent_sha256"] is not None:
        Executions._check_not_dispatched(current)
    else:
        _require(current["admission_state"] == "RESERVED" and not current["native_run_ids"]
                 and current["identity_state"] == "NONE" and current["execution_liveness"] == "NOT_STARTED")
    proof = {
        "kind": "LOCAL_LAUNCH_NOT_STARTED", "job_id": job, "launch_nonce": current["launch_nonce"],
        "lease_epoch": reservation["lease_epoch"], "failure_type": PRIVATE_ENDED_OUTCOME,
        "evidence_ref": reference, "closure_sha256": digest(closure),
    }
    for kind in ("LAUNCH_NOT_STARTED", "QUIESCENCE"):
        connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                           (job, kind, canonical(proof).decode(), digest(proof)))
    executions = Executions(store)
    stamp = closure["recorded_at"]
    stopped = executions._write({**current, "execution_liveness": "NOT_STARTED", "identity_state": "NONE",
                                 "quiescence_evidence_ref": None},
                                current["revision"], connection=connection, recorded_at=stamp)
    MissionLedger(store)._release_inference_in(connection, job, proof, original_owner=dict(owner), pre_send=closure)
    executions._write({**stopped, "resource_lease": "RELEASED", "task_outcome": "BLOCKED",
                       "terminal_reason": PRIVATE_ENDED_OUTCOME, "outcome_evidence_ref": reference},
                      stopped["revision"], connection=connection, recorded_at=stamp)


def _commit_projection(store, connection, raw, receipt_sha):
    """Apply the exact terminal projection inside an already prepared transaction."""
    _require(connection is store._prepared_connection and connection.in_transaction
             and connection.execute("SELECT max(version) FROM afo_schema_version").fetchone()[0] == VERSION
             and receipt_sha == sha256_bytes(raw))
    closure = prepared._object(raw, _CLOSURE_LIMIT, FENCED)
    _require(closure["schema"] == _CLOSURE_SCHEMA and raw == canonical(closure))
    oid, stamp = closure["order_id"], closure["recorded_at"]
    original = prepared._PreparedClaim._one(connection, "SELECT * FROM afo_work_orders")
    _require(digest(dict(original)) == closure["order_sha256"])
    connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                       ("order:" + oid, _CLOSURE_KIND, raw.decode(), receipt_sha))
    reference = "private-pre-send-closure:" + receipt_sha
    if closure["reservation"] is not None:
        _close_booked_execution(store, connection, closure, reference)
    claim = closure["claim"]
    if claim is not None:
        attempt = prepared._PreparedClaim._one(connection, "SELECT * FROM afo_attempts")
        command = prepared._PreparedClaim._one(connection, "SELECT * FROM afo_commands_outbox")
        _require(digest(dict(attempt)) == claim["attempt_sha256"] and digest(dict(command)) == claim["command_sha256"])
        patched = connection.execute(
            "UPDATE afo_commands_outbox SET state='QUARANTINED' WHERE command_id=? AND state='IN_FLIGHT'"
            " AND ack_ref IS NULL AND fencing_epoch=?",
            (claim["command_id"], claim["scheduler_epoch"]),
        )
        _require(patched.rowcount == 1)
        prior = prepared._stored_object(attempt["record"], FENCED)
        store._attempt_transition(connection, claim["attempt_id"], "FAILED", event_at=stamp,
                                  finished_utc=stamp, exit_status=PRIVATE_ENDED_OUTCOME,
                                  evidence_refs=[*prior["evidence_refs"], reference])
    _require(store._transition(connection, oid, "BLOCKED", PRIVATE_ENDED_OUTCOME, expect_version=closure["order_version"],
                               terminal_reason=PRIVATE_ENDED_OUTCOME, event_at=stamp))


def _require_empty(connection, *tables):
    for table in tables:
        _require(connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is None)


def _original_events(connection, order, claim, attempt_at, command_at, heartbeat_us, reserved_at):
    rows = prepared._lifecycle_events(connection)
    expected = [("submitted", None, {"request_id": order["request_id"]}),
                ("state:QUEUED", None, {"from": "SUBMITTED", "reason": "intake checks passed"})]
    if claim is not None:
        aid = claim.aid
        expected.extend((
            ("state:ADMITTED", None, {"from": "QUEUED", "reason": "scheduler admission"}),
            ("attempt:PREPARED", aid, {"from": None}),
            ("command:FABRO_LAUNCH", aid, {"command_id": claim.cid, "idempotency_key": claim.idempotency_key}),
            ("attempt:DISPATCH_PENDING", aid, {"from": "PREPARED"}),
        ))
    _require(len(rows) == len(expected))
    _require(connection.execute("SELECT 1 FROM afo_lifecycle_events WHERE forwarded IS NOT 0 LIMIT 1").fetchone() is None)
    previous = _queue_stamp(order["created_utc"])
    producer_times = [previous, previous]
    if claim is not None:
        admitted_at = _queue_stamp(order["admitted_utc"])
        _require(admitted_at <= attempt_at <= command_at)
        producer_times.extend((admitted_at, attempt_at, command_at, command_at))
    for ordinal, (row, (kind, attempt_id, payload)) in enumerate(zip(rows, expected, strict=True)):
        stamp = _queue_stamp(row["occurred_utc"])
        _require(stamp >= max(previous, producer_times[ordinal]) and row["seq"] == ordinal + 1)
        if claim is not None and ordinal in (1, 2, 3):
            _require(stamp <= (admitted_at, attempt_at, command_at)[ordinal - 1])
        if claim is not None and ordinal == 1:
            _require(_microseconds(stamp) <= heartbeat_us)
        event = Store._event_record(kind, order["order_id"], attempt_id, payload, "INFO", ordinal, row["occurred_utc"])
        _require(all(row[field] == event[field] for field in _EVENT_COLUMNS) and row["record"] == json.dumps(event))
        previous = stamp
    _require(reserved_at is None or reserved_at >= previous)
    return digest([dict(row) for row in rows]), previous


def _retained_files(custody, send):
    identity = custody.owner.evidence
    snapshot = custody.snapshot
    with snapshot.directory(identity.detail / "stages", code=FENCED, optional=True) as stages:
        if stages is None:
            receipt_id = None
        else:
            _require(not os.listdir(stages))
            receipt_id = prepared._identity(os.fstat(stages))
    raw = canonical(prepared._launch_product(send)) if send is not None else None
    with snapshot.directory(identity.workspace / ".forge-run", code=FENCED, optional=True) as directory:
        found = (None, None)
        if directory is not None:
            found = tuple(product_job._read_binding(directory, name, len(raw) if raw is not None else 0)
                          for name in (product_job._BINDING_STAGE, product_job._PRODUCT_BINDING))
    named_objects = [item for item in found if item is not None]
    if not named_objects:
        return None, receipt_id, (None, None)
    _require(raw is not None)
    revisions = tuple(product_job._binding_revision(item[0]) if item is not None else None for item in found)
    infos = [info for info, content in named_objects
             if content == raw and stat.S_IMODE(info.st_mode) == 0o400 and info.st_nlink == len(named_objects)]
    _require(len(infos) == len(named_objects) and (len(infos) == 1 or revisions[0] == revisions[1]))
    state = "LINKED" if len(infos) == 2 else ("STAGED" if found[0] is not None else "PUBLISHED")
    return {"state": state, "id": list(prepared._identity(infos[0])), "sha256": sha256_bytes(raw)}, receipt_id, revisions


def _original_attempt(connection, claim, record):
    attempt = claim._one(connection, "SELECT * FROM afo_attempts")
    command = claim._one(connection, "SELECT * FROM afo_commands_outbox")
    raw = json.loads(attempt["record"])
    field_order = (
        "schema_version", "order_id", "attempt_id", "attempt_seq", "state", "workspace_ref", "factory_revision",
        "created_utc", "fabro_run_id", "fabro_server", "recovery_plan_id", "exit_status", "terminal_package_status",
        "checkpoint_refs", "evidence_refs", "finished_utc",
    )
    expected = json.dumps({key: raw[key] for key in field_order})
    _require(attempt["record"] == expected)
    return {
        "attempt_id": claim.aid, "command_id": claim.cid, "nonce": record["nonce"],
        "scheduler_epoch": command["fencing_epoch"], "claim_sha256": digest(record),
        "attempt_sha256": digest(dict(attempt)), "command_sha256": digest(dict(command)),
    }, _queue_stamp(attempt["created_utc"]), _queue_stamp(command["created_utc"])


def _claimed_predecessor(connection, custody, version, order):
    product_policy, admission = _product_policy(custody, order)
    owner = custody.owner
    identity = prepared._BoundPreparedIdentity(**vars(owner.evidence), product=admission)
    claim = prepared._PreparedClaim(identity, owner.envelope, prepared._identity(os.fstat(custody.fd)))
    mission = claim._one(connection, "SELECT record FROM afo_missions")
    claim._one(connection, "SELECT * FROM afo_mission_orders")
    send = None
    if version == prepared._CLAIM_QUEUE_VERSION:
        record = claim.replay(connection)
        current_lease = record
        reservation = prepared._PrivateReservation(identity, owner.envelope["model_profile"], order, record)
        reserved, booking, intent = reservation._projection(connection, allow_intent=True)
    else:
        send = prepared._PrivateSendFence(claim, identity, owner.envelope["model_profile"]).read(connection, version)
        _, record = claim.read_claim(connection)
        current_lease = send.receipt
        reservation = send.reservation
        intent = send.intent
        job = claim._one(connection, "SELECT record FROM afo_product_jobs")
        booking = prepared._stored_object(job["record"], FENCED)
        reserved = {"lease_epoch": send.binding["lease_epoch"]}
    lease = claim._one(connection, "SELECT * FROM afo_leases")
    _require(lease["scope"] == prepared.PRIVATE_SCHEDULER_SCOPE
             and dict(lease) == dict(claim.lease(connection, current_lease))
             and record["admitted_order_version"] == 3 and record["scheduler_epoch"] == 1)
    original, attempt_at, command_at = _original_attempt(connection, claim, record)
    mission_at = _queue_stamp(prepared._stored_object(mission["record"], FENCED).get("created_at"))
    heartbeat_us = _epoch_lower_bound(record["scheduler_heartbeat_epoch"])
    _require(heartbeat_us <= _microseconds(mission_at) + 1 and mission_at <= _queue_stamp(order["admitted_utc"]))
    latest_us = max(_epoch_lower_bound(current_lease["scheduler_heartbeat_epoch"]), _microseconds(command_at))
    owner_rows = connection.execute("SELECT * FROM afo_resource_ownership LIMIT 2").fetchall()
    if reserved is None:
        _require(not owner_rows)
        return product_policy, claim, original, None, send, latest_us, None, (
            attempt_at, command_at, heartbeat_us, None,
        )
    _require(len(owner_rows) == 1 and owner_rows[0]["resource"] == "inference")
    execution = claim._one(connection, "SELECT * FROM afo_execution_liveness")
    if intent is not None:
        latest_us = max(latest_us, _microseconds(_utc_stamp(intent["recorded_at"])))
    reserved_at = _utc_stamp(booking["reserved_utc"])
    reservation_record = {
        "job_id": reservation.job["job_id"], "lease_epoch": reserved["lease_epoch"],
        "execution_revision": 1 if intent is None else intent["intent_revision"],
        "execution_sha256": digest(dict(execution)), "inference_sha256": digest(dict(owner_rows[0])),
        "intent_sha256": digest(intent) if intent is not None else None,
        "send_fence_sha256": digest(send.receipt) if send is not None else None,
    }
    return product_policy, claim, original, reservation_record, send, max(latest_us, _microseconds(reserved_at)), (
        _finite_epoch(booking["deadline_epoch"])
    ), (attempt_at, command_at, heartbeat_us, reserved_at)


def _read_predecessor(custody, connection, journal, version):
    """Prove and retain one enrolled queue predecessor and its separate CRE absence."""
    _require(version in _PREDECESSOR_VERSIONS)
    _require_empty(connection, "afo_request_ledger", "afo_mission_counters", "afo_semantic_proposals",
                   "afo_completion_receipts", "afo_durable_effects", "afo_independent_decisions",
                   "afo_verification_jobs", "afo_dependency_waits", "afo_recovery_incidents",
                   "afo_operator_actions", "afo_checkpoints", "afo_maintainer_proposals", "afo_dead_letters",
                   "afo_notifications", "afo_local_agent_jobs")
    owner = custody.owner
    order = _matched_order(connection, owner.evidence, owner.envelope, version)
    control = connection.execute("SELECT key,value,updated_utc,actor FROM afo_control LIMIT 2").fetchall()
    _require(len(control) == 1 and (control[0]["key"], control[0]["value"], control[0]["actor"])
             == (PRIVATE_INTAKE_OWNER, custody.marker.decode(), CONDUCTOR_EVENT_PRODUCER)
             and _queue_stamp(control[0]["updated_utc"]) <= _queue_stamp(order["created_utc"]))
    aid = f"{order['order_id']}-a1"
    latest_us = _microseconds(_queue_stamp(order["created_utc"]))
    product_deadline = None
    claim_times = (None, None, None, None)
    product_policy = claim = original = reservation = send = None
    if version == prepared._PARKED_QUEUE_VERSION:
        _require_empty(connection, "afo_attempts", "afo_commands_outbox", "afo_execution_evidence",
                       "afo_missions", "afo_mission_orders", "afo_leases", "afo_resource_ownership",
                       "afo_execution_liveness", "afo_product_jobs", "afo_mission_executions")
    else:
        product_policy, claim, original, reservation, send, latest_us, product_deadline, claim_times = _claimed_predecessor(
            connection, custody, version, order,
        )
        _require(original["attempt_id"] == aid)
    events_sha, last_event = _original_events(connection, order, claim, *claim_times)
    file_state = _retained_files(custody, send)
    binding, receipt_id, _ = file_state

    def verify_files():
        _require(_retained_files(custody, send) == file_state)

    SideEffectJournal.verify_private_pre_send_absent(journal, aid, original["nonce"] if original else None)
    verify_files()
    return _Predecessor(version, order, aid, events_sha, product_policy, original, reservation, binding,
                        receipt_id, max(latest_us, _microseconds(last_event)), product_deadline, verify_files)
