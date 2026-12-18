"""Settle a witnessed native run after its immutable cancellation history."""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from ..fabro.private_observation import IntakeCompletion, NativeTerminal, observe_run
from ..reliability.recovery import RecoveryError, _check_private_observation
from . import private_cancel_schema as cancel_schema, private_cancel_terminal_schema as schema
from . import private_prepared_launch as prepared, private_terminal_settlement as adopted, private_unadopted_terminal as unadopted
from .durable import Refused, canonical, digest
from .private_native_cancellation import _CancelScope, _open_scope, _projection_key, _read_history, _recover_cold
from .private_native_dispatch import _credentials, _reserve_quiescent_provider
from .private_pre_send_closure import _check_named_queue, _read_queue_predecessor
from .product_job import _job_id
from .queue import (PRIVATE_ADOPTION_VERSION, PRIVATE_CANCEL_ADOPTED_FIELDS, PRIVATE_CANCEL_UNADOPTED_FIELDS,
                    PRIVATE_ENDED_OUTCOME, PRIVATE_SEND_FENCE_VERSION)

HELD = adopted.SETTLEMENT_HELD


def _require(condition):
    prepared._require(condition, HELD)


@contextmanager
def _read_selected_image(custody, revision, *, allow_cold=False):
    _check_named_queue(custody, revision, allow_cold=allow_cold)
    owner = custody.owner
    anchor = Path(f"/proc/self/fd/{owner.directory}") / prepared._QUEUE_NAME
    with prepared._private_connection(anchor, revision[:2], readonly=True) as reader:
        reader.execute("BEGIN")
        version = owner._check_queue(reader, custody.marker, allow_settled=True, allow_ended=True, allow_pre_send_closed=True,
                                     allow_unadopted_settled=True, allow_cancel=True, allow_cancel_terminal=True)
        _check_named_queue(custody, revision, allow_cold=allow_cold)
        yield reader, version
        _check_named_queue(custody, revision, allow_cold=allow_cold)
    _check_named_queue(custody, revision, allow_cold=allow_cold)


def select_ended_version(custody, revision):
    """Select an exact schema under the retained descriptor before any cold cleanup."""
    with _read_selected_image(custody, revision, allow_cold=True) as (_, version):
        return version


def _read_receipt(reader, history, job):
    rows = reader.execute(
        "SELECT job_id,kind,sha256,CASE WHEN length(CAST(record AS BLOB))<=? THEN record END AS bounded_record"
        " FROM afo_execution_evidence WHERE kind IN (?,'NATIVE_TERMINAL','QUIESCENCE') ORDER BY kind LIMIT 4",
        (schema.MAX_BYTES, schema.KIND),
    ).fetchall()
    _require(len(rows) == 3 and all(row["job_id"] == job for row in rows))
    stored = {}
    for row in rows:
        raw = row["bounded_record"]
        _require(isinstance(raw, str))
        value = prepared._object(raw.encode(), schema.MAX_BYTES, HELD)
        _require(row["kind"] not in stored and canonical(value).decode() == raw and digest(value) == row["sha256"])
        stored[row["kind"]] = (value, row["sha256"])
    _require(stored.keys() == {schema.KIND, "NATIVE_TERMINAL", "QUIESCENCE"})
    receipt, sha = stored[schema.KIND]
    predecessor = receipt.get("predecessor_version")
    _require(type(predecessor) is int and predecessor in (PRIVATE_SEND_FENCE_VERSION, PRIVATE_ADOPTION_VERSION))
    is_unadopted = predecessor == PRIVATE_SEND_FENCE_VERSION
    fields = PRIVATE_CANCEL_UNADOPTED_FIELDS if is_unadopted else PRIVATE_CANCEL_ADOPTED_FIELDS
    shape = schema.UNADOPTED_SCHEMA if is_unadopted else schema.ADOPTED_SCHEMA
    _require(receipt.keys() == set(fields) and receipt["schema"] == shape and receipt["job_id"] == job
             and type(receipt["execution_revision"]) is int and receipt["execution_revision"] == (2 if is_unadopted else 3)
             and receipt["disposition"] == "BLOCKED" and receipt["reason"] == PRIVATE_ENDED_OUTCOME)
    _require(history.last is not None and history.last["run_id"] == receipt["terminal_proof"]["run_id"]
             and history.last["predecessor_version"] == predecessor and history.last["job_id"] == job
             and all(type(receipt[key]) is type(value) and receipt[key] == value for key, value in schema.history_evidence(history).items())
             and history.latest_at <= adopted._ended_timestamp(receipt["settled_at"]))
    if is_unadopted:
        unadopted._check_unadopted_proof(receipt["terminal_proof"], allow_cancelled=True)
    else:
        adopted._check_terminal_proof(receipt["terminal_proof"], ended=True, allow_cancelled=True)
    terminal, quiet = adopted._scoped_evidence(receipt)
    _require(stored["NATIVE_TERMINAL"] == (terminal, digest(terminal)) and stored["QUIESCENCE"] == (quiet, digest(quiet)))
    return receipt, sha


def _verify_rebuilt(custody, scope, history, receipt, sha, restored=None):
    scope.verify_history(history)
    proof = receipt["terminal_proof"]
    _require(proof["run_id"] == history.last["run_id"] and receipt["mission_id"] == scope.projection.reservation.job["mission_id"])
    if scope.unadopted:
        intake = (IntakeCompletion(proof["event_sequence"], proof["event_sha256"], proof["advertised_receipt_sha256"])
                  if proof["event_sequence"] is not None else None)
        terminal = NativeTerminal(proof["native_reason"], intake, proof["run_event_sequence"], proof["run_event_sha256"])
        rebuilt = unadopted._unadopted_proof(scope.launch, terminal, proof["native_state"], proof["run_id"], custody.order,
                                             allow_cancelled=True)
        expected = unadopted._settlement_body(custody, scope.launch, rebuilt, restored.inference, receipt["provider"],
                                               receipt["ended_cause"], receipt["settled_at"], cancellation=schema.history_evidence(history))
        _require(expected == receipt and digest(expected) == sha)
    else:
        adopted._check_historical_ended_interval(scope.launch, receipt)
        adopted._check_settled_provider(scope.evidence, receipt)
        terminal, state = prepared._replay_terminal(proof, ended=True, allow_cancelled=True)
        rebuilt = prepared._terminal_proof(scope.evidence, scope.projection.adoption, scope.binding, terminal, state,
                                          scope.launch.raw_receipt, scope.launch.receipt_id, custody.order,
                                          prepared._expected_intake(custody.snapshot, custody.order), ended=True)
        _require(canonical(asdict(rebuilt)) == canonical(proof))
    scope.launch.verify_files()
    custody.owner.recheck()
    custody.verify_operations_lock()
    custody.verify_journal()


def _readback(source, custody, reader, journal, worker_ref, *, retained=None):
    _require(custody.owner._check_queue(reader, custody.marker, expected_version=schema.VERSION,
                                        allow_cancel_terminal=True) == schema.VERSION)
    history = _read_history(reader, cancel_schema.VERSION)
    job = _job_id(custody.owner.evidence.order_id + "-a1")
    receipt, sha = _read_receipt(reader, history, job)
    if receipt["predecessor_version"] == PRIVATE_SEND_FENCE_VERSION:
        restored = unadopted._restore_unadopted_rows(reader, receipt, sha)
        keys = (*history.keys, *((job, kind) for kind in (schema.KIND, "NATIVE_TERMINAL", "QUIESCENCE")))
        if retained is None:
            with unadopted._authenticated_unadopted_launch(source, custody, reader, journal, worker_ref,
                                                          before_send=restored, terminal_keys=keys) as launch:
                scope = _CancelScope(custody, launch, PRIVATE_SEND_FENCE_VERSION)
                _verify_rebuilt(custody, scope, history, receipt, sha, restored)
        else:
            _require(retained.unadopted)
            original = _read_queue_predecessor(custody, reader, PRIVATE_SEND_FENCE_VERSION, before_send=restored,
                                               archived={"product_policy": retained.launch.predecessor.product_policy}, terminal_keys=keys)
            _require(unadopted._same_predecessor(retained.launch.predecessor, original))
            _verify_rebuilt(custody, retained, history, receipt, sha, restored)
    else:
        adopted._projection_rows(reader, receipt, verify_encoding=True)
        disposition, reason, attempt, _ = adopted._settlement_disposition(receipt)
        prepared._event_prefix(prepared._lifecycle_events(reader), custody.owner.evidence.order_id,
                               adopted._settlement_events(receipt, disposition, reason, attempt), receipt["settled_at"], HELD,
                               exact_encoding=True)
        if retained is None:
            with adopted._authenticated_historical_launch(source, custody, reader, worker_ref, (receipt, sha),
                                                           retained_journal=journal, cancel_predecessor=PRIVATE_ADOPTION_VERSION,
                                                           terminal_keys=history.keys, cancel_terminal=True) as launch:
                scope = _CancelScope(custody, launch, PRIVATE_ADOPTION_VERSION)
                _verify_rebuilt(custody, scope, history, receipt, sha)
        else:
            _require(not retained.unadopted)
            original = prepared._read_send_projection(retained.launch.owner, custody.fd, custody.marker, reader,
                                                     allow_adopted=True, settlement=(receipt, sha), cancel_predecessor=PRIVATE_ADOPTION_VERSION,
                                                     terminal_keys=history.keys, cancel_terminal=True)
            _require(_projection_key(original) == _projection_key(retained.projection))
            _verify_rebuilt(custody, retained, history, receipt, sha)
    return receipt, sha, history


def replay_cancel_terminal(source, custody, worker_ref, revision):
    with prepared._retained_private_journal(custody.journal) as journal:
        with _read_selected_image(custody, revision) as (reader, version):
            _require(version == schema.VERSION)
            receipt, sha, _ = _readback(source, custody, reader, journal, worker_ref)
    custody.verify(revision)
    return adopted._settlement_result(receipt, sha, replayed=True)


def _write(source, custody, worker_ref, journal, scope, history, revision, mark_committed, stack):
    owner = custody.owner
    writer = prepared._ParkedIntake(owner.root, owner.root_fd, owner.directory, scope.evidence, owner.envelope, 0, owner.recheck)
    provider, verify_provider = _reserve_quiescent_provider(stack, scope.evidence)
    token, _ = _credentials(custody.snapshot, scope.binding.instance)
    observed = receipt = sha = None
    committed_revision = None

    def verify_live():
        scope.check(history)
        verify_provider()

    def authorize():
        nonlocal observed
        verify_live()
        _require(prepared._revision(os.fstat(custody.fd)) == revision and observed is not None)
        try:
            _check_private_observation(scope.binding, observed)
        except RecoveryError as exc:
            age = time.monotonic() - observed.observed_monotonic
            boot_age = time.clock_gettime(time.CLOCK_BOOTTIME) - observed.observed_boottime
            # Reconstruction can outlive a freshness sample. Refresh only elapsed age,
            # never an identity mismatch, clock regression or changed terminal evidence.
            if (str(exc) != "PRIVATE_LAUNCH_OBSERVATION_STALE" or min(age, boot_age) < 0 or max(age, boot_age) <= 1
                    or Path("/proc/sys/kernel/random/boot_id").read_text().strip() != scope.binding.instance.boot_id
                    or os.readlink("/proc/self/ns/net") != scope.binding.instance.network_namespace):
                raise
            fresh = observe_run(scope.binding.instance, scope.binding.expected, token=token, returned_id=history.last["run_id"],
                                terminal_evidence=True, authorize_read=verify_live)
            _require(fresh is not None and fresh.run_id == observed.run_id and fresh.native_state == observed.native_state
                     and fresh.terminal == observed.terminal)
            observed = fresh
            verify_live()
            _require(prepared._revision(os.fstat(custody.fd)) == revision)
            _check_private_observation(scope.binding, observed)

    def capture():
        nonlocal committed_revision
        mark_committed()
        committed_revision = prepared._revision(os.fstat(custody.fd))

    def before_commit(connection):
        checked = _readback(source, custody, connection, journal, worker_ref, retained=scope)
        _require(checked == (receipt, sha, history))
        authorize()

    custody.verify(revision)
    verify_live()
    with writer._existing_transaction(custody.fd, custody.marker, adopting=True, settling=True, authorize_cancel_terminal=authorize,
                                      before_commit=before_commit, authorize_commit=authorize, sealed_queue_revision=revision,
                                      capture_commit=capture) as (store, connection, version):
        _require(version == cancel_schema.VERSION and _read_history(connection, version) == history)
        scope.verify_projection(connection, version, history)
        custody.verify(revision)
        observed = observe_run(scope.binding.instance, scope.binding.expected, token=token, returned_id=history.last["run_id"],
                               terminal_evidence=True, authorize_read=verify_live)
        _require(observed is not None and observed.terminal is not None and observed.run_id == history.last["run_id"])
        now = scope.check(history)
        _check_private_observation(scope.binding, observed)
        stamp = now.isoformat(timespec="microseconds")
        extras = schema.history_evidence(history)
        if scope.unadopted:
            proof = unadopted._unadopted_proof(scope.launch, observed.terminal, observed.native_state, observed.run_id, custody.order,
                                              allow_cancelled=True)
            original_owner = dict(prepared._PreparedClaim._one(connection, "SELECT * FROM afo_resource_ownership"))
            receipt = unadopted._settlement_body(custody, scope.launch, proof, original_owner, provider, scope.cause, stamp, cancellation=extras)
        else:
            proof = prepared._terminal_proof(scope.evidence, scope.projection.adoption, scope.binding, observed.terminal,
                                             observed.native_state, scope.launch.raw_receipt, scope.launch.receipt_id,
                                             custody.order, prepared._expected_intake(custody.snapshot, custody.order), ended=True)
            receipt, execution = adopted._new_settlement(connection, scope.projection, json.loads(canonical(asdict(proof))), provider,
                                                          stamp, ended_cause=scope.cause, cancellation=extras)
            adopted._check_historical_ended_interval(scope.launch, receipt)
        sha = digest(receipt)
        authorize()
        store._migrate_private_cancel_terminal_in(connection)
        authorize()
        if scope.unadopted:
            unadopted._commit_unadopted_projection(store, connection, receipt)
        else:
            adopted._commit_projection(store, connection, receipt, execution)
    _require(committed_revision is not None)
    custody.verify(committed_revision)
    with _read_selected_image(custody, committed_revision) as (reader, version):
        _require(version == schema.VERSION and _readback(source, custody, reader, journal, worker_ref, retained=scope) == (receipt, sha, history))
    custody.verify(committed_revision)
    return adopted._settlement_result(receipt, sha, replayed=False)


def finalize_cancel_terminal(source, custody, worker_ref, selected, revision, mark_committed, stack, *, expected_run_id=None):
    if selected == schema.VERSION:
        result = replay_cancel_terminal(source, custody, worker_ref, revision)
        _require(expected_run_id is None or result["run_id"] == expected_run_id)
        return result
    _require(selected == cancel_schema.VERSION)
    _check_named_queue(custody, revision, allow_cold=expected_run_id is None)
    journal = stack.enter_context(prepared._retained_private_journal(custody.journal))
    cold = (_recover_cold(stack, source, custody, worker_ref, journal, revision, expected_version=cancel_schema.VERSION)
            if expected_run_id is None else None)
    with _read_selected_image(custody, revision) as (reader, version):
        _require(version == cancel_schema.VERSION)
        history = _read_history(reader, version)
        _require(expected_run_id is None or history.last["run_id"] == expected_run_id)
        if cold is None:
            scope = _open_scope(stack, source, custody, worker_ref, journal, reader, version, history)
        else:
            scope, prior = cold
            _require(history == prior)
            scope.verify_projection(reader, version, history)
    custody.verify(revision)
    return _write(source, custody, worker_ref, journal, scope, history, revision, mark_committed, stack)
