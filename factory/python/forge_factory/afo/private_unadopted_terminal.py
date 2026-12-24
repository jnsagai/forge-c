"""Retained evidence and terminal settlement of an unadopted private native run."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ..common import sha256_bytes
from ..fabro.private_observation import IntakeCompletion, NativeTerminal, ObservedRun, RUN_ID, _FAILURE_REASONS, observe_run
from ..reliability.recovery import PrivateLaunchBinding, SideEffectJournal, _check_private_observation
from . import private_cancel_terminal_schema as cancel_schema, private_prepared_launch as prepared, private_unadopted_schema as schema, product_job
from .durable import canonical, digest
from .private_native_dispatch import _credentials, _reserve_quiescent_provider
from .execution_lifecycle import Executions
from .private_pre_send_closure import _QueuePredecessor, _RestoredQueue, _microseconds, _read_queue, _read_queue_predecessor
from .private_terminal_settlement import (_check_ended_cause, _check_ended_terminal_status, _check_settled_provider,
                                         _check_terminal_fields, _ended_revocations, _ended_timestamp, _expired_at, _hash,
                                         _scoped_evidence)
from .queue import (PRIVATE_CLAIM_KIND, PRIVATE_ENDED_OUTCOME, PRIVATE_SEND_FENCE_PREFIX, PRIVATE_SEND_FENCE_VERSION,
                    PRIVATE_UNADOPTED_SETTLEMENT_FIELDS)

HELD = "PRIVATE_PREPARED_UNADOPTED_TERMINAL_HELD"


@dataclass(frozen=True)
class _EndedSample:
    cause: dict
    utc: datetime
    monotonic_ns: int
    boottime_ns: int


@dataclass(frozen=True)
class _HistoricalUnadoptedLaunch:
    predecessor: _QueuePredecessor
    evidence: prepared._HistoricalPreparedLaunch
    witness: dict = field(repr=False)
    window: tuple[datetime, datetime]
    witness_sample: datetime
    binding: PrivateLaunchBinding
    history: list = field(repr=False)
    history_sha256: str
    raw_receipt: bytes | None = field(repr=False)
    receipt_id: tuple[int, int] | None
    expected_intake: dict = field(repr=False)
    verify_files: Callable[[], None] = field(repr=False, compare=False)


@dataclass(frozen=True)
class _UnadoptedTerminalEvidence:
    predecessor: _QueuePredecessor
    witness: dict = field(repr=False)
    window: tuple[datetime, datetime]
    witness_sample: datetime
    binding: PrivateLaunchBinding
    history_sha256: str
    ended: _EndedSample
    observed: ObservedRun
    raw_receipt: bytes | None = field(repr=False)
    receipt_id: tuple[int, int] | None
    receipt_evidence_sha256: str | None
    receipt_at: str | None
    provider: dict
    recheck: Callable[..., _EndedSample] = field(repr=False, compare=False)


def _require(condition):
    prepared._require(condition, HELD)


def _candidate_claim_and_transfer(reader, identity):
    fields = ("job_id,kind,sha256,CASE WHEN length(CAST(record AS BLOB)) <= ?"
              " THEN record END AS bounded_record")
    claim_rows = reader.execute(
        f"SELECT {fields} FROM afo_execution_evidence WHERE kind=? LIMIT 2",
        (prepared.LIMIT, PRIVATE_CLAIM_KIND),
    ).fetchall()
    transfer_rows = reader.execute(
        f"SELECT {fields} FROM afo_execution_evidence WHERE kind GLOB ? ORDER BY length(kind) DESC,kind DESC LIMIT 1",
        (prepared.LIMIT, PRIVATE_SEND_FENCE_PREFIX + "*"),
    ).fetchall()
    _require(len(claim_rows) == len(transfer_rows) == 1)
    claim_row, transfer_row = claim_rows[0], transfer_rows[0]
    claim = prepared._stored_object(claim_row["bounded_record"], HELD)
    transfer = prepared._stored_object(transfer_row["bounded_record"], HELD)
    for row, value in ((claim_row, claim), (transfer_row, transfer)):
        _require(row["job_id"] == "order:" + identity.order_id
                 and row["bounded_record"] == canonical(value).decode() and row["sha256"] == digest(value)
                 and value.get("order_id") == identity.order_id and value.get("attempt_id") == identity.order_id + "-a1")
    _require(isinstance(claim.get("nonce"), str) and re.fullmatch(r"[a-f0-9]{32}", claim["nonce"])
             and claim["nonce"] == transfer.get("nonce") and transfer.get("claim_sha256") == claim_row["sha256"]
             and type(transfer.get("scheduler_epoch")) is int
             and transfer_row["kind"] == PRIVATE_SEND_FENCE_PREFIX + str(transfer["scheduler_epoch"]))
    return claim, transfer


def _sample_ended(custody, predecessor, witness, window, previous=None):
    control = custody.control
    custody.snapshot.read(custody.owner.root / "authority/operations.json", code=prepared.AUTHORITY_CHANGED)
    now = prepared.datetime.now(UTC)
    monotonic, boottime = time.monotonic_ns(), time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    prepared._verify_witness_clock(witness, now, sampled=(monotonic, boottime))
    _require(previous is None or (now >= previous.utc and monotonic >= previous.monotonic_ns
                                 and boottime >= previous.boottime_ns))
    epoch = custody.owner.evidence.operations_epoch
    cause = {"observed_at": previous.cause["observed_at"] if previous else now.isoformat(timespec="microseconds"),
             "control": control}
    if control["mode"] == "STOPPED" and control["epoch"] > epoch:
        cause["kind"] = "STOP"
    else:
        _require((control["mode"], control["epoch"]) == ("RUNNING", epoch))
        revoked = _ended_revocations(custody, witness)
        if revoked:
            cause.update(kind="REVOKED", revocations=revoked)
        else:
            deadline = predecessor.product_deadline
            _require(_expired_at(now, window[1], deadline))
            cause.update(kind="EXPIRED", deadline_epoch=deadline)
    _check_ended_cause(cause, epoch)
    _require(previous is None or canonical(cause) == canonical(previous.cause))
    return _EndedSample(cause, now, monotonic, boottime)


def _run_hint(history):
    ids = {receipt["run_id"] for receipt in history if receipt["kind"] in {"hint", "confirmed"}}
    _require(len(ids) <= 1)
    return next(iter(ids), None)


def _terminal_receipt(observed, raw_receipt, order, expected_intake, *, allow_cancelled=False):
    return _terminal_receipt_fields(observed.terminal, observed.native_state, raw_receipt, order, expected_intake,
                                    allow_cancelled=allow_cancelled)


def _terminal_receipt_fields(terminal, native_state, raw_receipt, order, expected_intake, *, allow_cancelled=False):
    _require(terminal is not None)
    if native_state == "failed":
        failures = _FAILURE_REASONS if allow_cancelled else _FAILURE_REASONS - {"cancelled"}
        _require(terminal.reason in failures and terminal.intake is None
                 and terminal.run_event_sequence is None and terminal.run_event_sha256 is None)
        return None, None
    _require(native_state == "succeeded" and terminal.reason == "completed"
             and type(terminal.run_event_sequence) is int and terminal.run_event_sequence > 0
             and _hash(terminal.run_event_sha256))
    intake = terminal.intake
    if intake is None:
        return None, None
    _require(type(intake.sequence) is int and 0 < intake.sequence < terminal.run_event_sequence
             and _hash(intake.event_sha256) and _hash(intake.receipt_sha256))
    return prepared._intake_receipt_fields(raw_receipt, intake.receipt_sha256, order["order_sha256"], expected_intake)


@contextmanager
def _authenticated_unadopted_launch(source, custody, reader, journal, worker_ref, *, before_send=None, terminal_keys=()):
    """Retain the original signed scope and file descriptors beyond the queue transaction."""
    with ExitStack() as stack:
        identity = custody.owner.evidence
        claim, transfer = _candidate_claim_and_transfer(reader, identity)
        attempt = identity.order_id + "-a1"
        product = {"job_id": product_job._job_id(attempt), "nonce": claim["nonce"],
                   "mission_id": prepared._private_mission_id(identity), "order_id": identity.order_id,
                   "attempt_id": attempt, "operations_epoch": identity.operations_epoch}
        run = stack.enter_context(custody.snapshot.directory(identity.workspace / ".forge-run"))
        stages = stack.enter_context(custody.snapshot.directory(identity.detail / "stages"))
        product_id = product_job.verify_private_binding(run, product)
        verify_product = prepared._retain_product_binding(stack, run, product, product_id)
        product_path = identity.workspace / ".forge-run" / product_job._PRODUCT_BINDING
        _require(custody.snapshot.read(product_path) == canonical(product)
                 and custody.snapshot.files[product_path][0] == verify_product())
        candidate = prepared._launch_binding_from_fence(identity, product, digest(transfer), custody.fd,
                                                       custody.journal, stages, product_id)
        witness, authority_sha = SideEffectJournal.private_pending_authority(journal, candidate)
        evidence, window, witness_sample = prepared._verified_historical_grants(
            identity, custody.snapshot, custody.owner.envelope, custody.manifest, custody.order, witness, worker_ref,
        )
        archived_policy = yaml.safe_load(prepared._historical_grant_files(witness["product"])["policy"])
        predecessor = _read_queue_predecessor(custody, reader, PRIVATE_SEND_FENCE_VERSION, before_send=before_send,
                                               archived={"product_policy": archived_policy}, terminal_keys=terminal_keys)
        projection = predecessor.send
        _require(projection is not None and projection.adoption is None
                 and predecessor.claim["claim_sha256"] == digest(claim)
                 and canonical(projection.receipt) == canonical(transfer)
                 and prepared._launch_product(projection) == product
                 and prepared._launch_binding_from_fence(evidence, product, digest(projection.receipt), custody.fd,
                                                         custody.journal, stages, product_id) == candidate
                 and all(type(witness[key]) is type(value) and witness[key] == value
                         for key, value in prepared._witness_identity(evidence, projection).items()))
        projection.check_interval(witness_sample, window, require_live=True)
        # The sender compares the transferred heartbeat as a SQLite REAL in
        # check_interval. The ISO timestamps retain their exact microseconds.
        _require(_microseconds(witness_sample) >= predecessor.latest_recorded_utc_us
                 and witness_sample < prepared._milliseconds_utc(witness["deadline_epoch_ms"]))
        binding = replace(candidate, preparation=replace(candidate.preparation, authority_sha256=authority_sha))
        policy = prepared._pinned_cre_policy(Path(source), identity.source_revision)
        history = SideEffectJournal.verify_private_retained_history(journal, binding, policy)
        history_sha = digest(history)
        raw_receipt, receipt_id, verify_receipt = prepared._retain_intake_receipt(stack, stages)
        receipt_path = identity.detail / "stages/intake.json"
        _require(custody.snapshot.read(receipt_path, limit=prepared._INTAKE_RECEIPT_BYTES, optional=True, mode_mask=0o022)
                 == raw_receipt and custody.snapshot.files[receipt_path][0] == verify_receipt())
        expected_intake = prepared._expected_intake(custody.snapshot, custody.order)

        def verify_files():
            custody.verify_journal()
            _require(digest(SideEffectJournal.verify_private_retained_history(journal, binding, policy)) == history_sha)
            verify_product()
            verify_receipt()
            custody.verify_journal()

        yield _HistoricalUnadoptedLaunch(predecessor, evidence, witness, window, witness_sample, binding, history,
                                         history_sha, raw_receipt, receipt_id, expected_intake, verify_files)


@contextmanager
def _observe_unadopted_terminal(custody, launch, revision, previous=None, *, expected_run_id=None):
    """Observe an exact terminal run and retain its provider proof through consumption."""
    with ExitStack() as stack:
        ended = _sample_ended(custody, launch.predecessor, launch.witness, launch.window, previous)
        provider, verify_provider = _reserve_quiescent_provider(stack, launch.evidence)
        token, _ = _credentials(custody.snapshot, launch.evidence.instance)
        active = True

        def verify_custody(*, queue=True):
            nonlocal ended
            _require(active)
            if queue:
                custody.verify(revision)
            else:
                custody.owner.recheck()
                custody.verify_operations_lock()
                custody.verify_journal()
            launch.verify_files()
            verify_provider()
            ended = _sample_ended(custody, launch.predecessor, launch.witness, launch.window, ended)
            custody.verify_journal()
            return ended

        binding = launch.binding
        run_id = _run_hint(launch.history)
        if expected_run_id is not None:
            _require(isinstance(expected_run_id, str) and RUN_ID.fullmatch(expected_run_id)
                     and (run_id is None or run_id == expected_run_id))
            run_id = expected_run_id
        if run_id is None:
            verify_custody()
            discovered = observe_run(launch.evidence.instance, binding.expected, token=token, authorize_read=verify_custody)
            _require(discovered is not None)
            _check_private_observation(binding, discovered)
            verify_custody()
            run_id = discovered.run_id
        verify_custody()
        observed = observe_run(launch.evidence.instance, binding.expected, token=token, returned_id=run_id,
                               terminal_evidence=True, authorize_read=verify_custody)
        _require(observed is not None and observed.run_id == run_id)
        receipt_sha, receipt_at = _terminal_receipt(observed, launch.raw_receipt, custody.order, launch.expected_intake)

        def recheck(*, queue=True):
            sample = verify_custody(queue=queue)
            _check_private_observation(binding, observed)
            return sample

        try:
            sample = recheck()
            yield _UnadoptedTerminalEvidence(launch.predecessor, launch.witness, launch.window, launch.witness_sample,
                                            binding, launch.history_sha256, sample, observed, launch.raw_receipt,
                                            launch.receipt_id, receipt_sha, receipt_at,
                                            provider, recheck)
        finally:
            active = False


@contextmanager
def _retained_unadopted_terminal(root, source, envelope, worker_ref):
    """Keep the original v12 queue, CRE history, and native read evidence bound until consumed."""
    with prepared._queue_failures(), ExitStack() as stack:
        custody = stack.enter_context(prepared._retained_historical_custody(root, source, envelope))
        journal = stack.enter_context(prepared._retained_private_journal(custody.journal))
        revision = prepared._revision(os.fstat(custody.fd))
        reader, version = stack.enter_context(_read_queue(custody, revision))
        _require(version == PRIVATE_SEND_FENCE_VERSION)
        launch = stack.enter_context(_authenticated_unadopted_launch(source, custody, reader, journal, worker_ref))
        yield stack.enter_context(_observe_unadopted_terminal(custody, launch, revision))


def _same_predecessor(first, second):
    def projection(value):
        send = value.send
        return (send.receipt, send.binding, send.intent, send.order_sha256, send.command_sha256,
                send.reservation.job, send.adoption)

    return first == second and projection(first) == projection(second)


def _check_unadopted_proof(proof, *, allow_cancelled=False):
    _require(isinstance(proof, dict) and proof.keys() == set(schema.PROOF_FIELDS)
             and isinstance(proof["run_id"], str) and RUN_ID.fullmatch(proof["run_id"]))
    _check_ended_terminal_status(proof, schema.PROOF_STATUS, allow_cancelled=allow_cancelled)
    _check_terminal_fields(proof, schema.PROOF_HASHES, ended=True)


def _unadopted_proof(launch, terminal, native_state, run_id, order, *, allow_cancelled=False):
    hinted = _run_hint(launch.history)
    _require(isinstance(run_id, str) and RUN_ID.fullmatch(run_id) and (hinted is None or hinted == run_id))
    seal, receipt_at = _terminal_receipt_fields(terminal, native_state, launch.raw_receipt, order, launch.expected_intake,
                                                allow_cancelled=allow_cancelled)
    binding, intake = launch.binding, terminal.intake
    proof = {
        "status": schema.PROOF_STATUS, "native_state": native_state, "native_reason": terminal.reason, "run_id": run_id,
        "instance_sha256": digest(asdict(binding.instance)), "manifest_sha256": binding.manifest_sha256,
        "send_fence_sha256": binding.preparation.send_fence_sha256, "binding_sha256": binding.sha256(),
        "launch_authority_sha256": binding.preparation.authority_sha256, "cre_history_sha256": launch.history_sha256,
        "job_id": binding.expected.job_id, "attempt_id": binding.expected.attempt_id, "nonce": binding.expected.nonce,
        "lease_epoch": launch.predecessor.reservation["lease_epoch"], "receipt_directory_id": list(binding.receipt_directory_id),
        "receipt_id": list(launch.receipt_id) if launch.receipt_id is not None else None,
        "receipt_sha256": sha256_bytes(launch.raw_receipt) if launch.raw_receipt is not None else None,
        "advertised_receipt_sha256": intake.receipt_sha256 if intake else None, "receipt_at": receipt_at,
        "evidence_sha256": seal, "event_sequence": intake.sequence if intake else None,
        "event_sha256": intake.event_sha256 if intake else None, "run_event_sequence": terminal.run_event_sequence,
        "run_event_sha256": terminal.run_event_sha256,
    }
    _check_unadopted_proof(proof, allow_cancelled=allow_cancelled)
    return proof


def _historical_ended_interval(custody, launch, cause, settled_at):
    cause_at = _check_ended_cause(cause, launch.binding.operations_epoch)
    stamp = _ended_timestamp(settled_at)
    control = cause["control"]
    _require(launch.witness_sample <= cause_at <= stamp
             and control["intent_path_sha256"] == custody.control["intent_path_sha256"]
             and (custody.control["epoch"] > control["epoch"] or custody.control == control))
    if cause["kind"] == "EXPIRED":
        deadline = launch.predecessor.product_deadline
        _require(cause["deadline_epoch"] == deadline and _expired_at(cause_at, launch.window[1], deadline))


def _settlement_body(custody, launch, proof, original_owner, provider, cause, settled_at, *, cancellation=None):
    predecessor = launch.predecessor
    claim, reservation, binding = predecessor.claim, predecessor.reservation, launch.binding
    _historical_ended_interval(custody, launch, cause, settled_at)
    _require(digest(original_owner) == reservation["inference_sha256"] and reservation["execution_revision"] == 2)
    inference = {**original_owner, "record": prepared._stored_object(original_owner["record"], HELD)}
    receipt = {
        "schema": schema.SCHEMA, "terminal_proof": proof, "job_id": binding.expected.job_id, "order_id": binding.order_id,
        "attempt_id": predecessor.attempt_id, "command_id": claim["command_id"],
        "mission_id": predecessor.send.reservation.job["mission_id"], "nonce": claim["nonce"],
        "operations_epoch": binding.operations_epoch, "scheduler_epoch": predecessor.send.receipt["scheduler_epoch"],
        "lease_epoch": reservation["lease_epoch"], "order_version": predecessor.order["version"], "execution_revision": 2,
        "inference": inference, "provider": {**provider, "request_rows": 0, "generation_holder": None},
        "attempt_sha256": claim["attempt_sha256"], "order_sha256": digest(predecessor.order),
        "command_sha256": claim["command_sha256"], "execution_sha256": reservation["execution_sha256"],
        "prior_events_sha256": predecessor.prior_events_sha256, "disposition": "BLOCKED", "reason": PRIVATE_ENDED_OUTCOME,
        "settled_at": settled_at, "ended_cause": cause, "predecessor_version": PRIVATE_SEND_FENCE_VERSION,
        "envelope_sha256": digest(custody.owner.envelope), "journal_id": list(binding.journal_id),
        "claim_sha256": claim["claim_sha256"], "intent_sha256": reservation["intent_sha256"],
        "inference_sha256": reservation["inference_sha256"],
    }
    fields = set(PRIVATE_UNADOPTED_SETTLEMENT_FIELDS)
    if cancellation is not None:
        _require(cancellation.keys() == set(cancel_schema.HISTORY_FIELDS))
        receipt.update(schema=cancel_schema.UNADOPTED_SCHEMA, **cancellation)
        fields.update(cancel_schema.HISTORY_FIELDS)
    _require(receipt.keys() == fields and len(canonical(receipt)) <= schema.MAX_BYTES)
    _check_settled_provider(launch.evidence, receipt)
    return receipt


def _read_unadopted_settlement(connection, job_id):
    rows = connection.execute(
        "SELECT job_id,kind,sha256,CASE WHEN length(CAST(record AS BLOB))<=? THEN record END AS bounded_record"
        " FROM afo_execution_evidence WHERE kind IN (?,'NATIVE_TERMINAL','QUIESCENCE') ORDER BY kind LIMIT 4",
        (schema.MAX_BYTES, schema.KIND),
    ).fetchall()
    _require(len(rows) == 3 and all(row["job_id"] == job_id for row in rows))
    stored = {}
    for row in rows:
        raw = row["bounded_record"]
        _require(isinstance(raw, str))
        value = prepared._object(raw.encode(), schema.MAX_BYTES, HELD)
        _require(row["kind"] not in stored and canonical(value).decode() == raw and digest(value) == row["sha256"])
        stored[row["kind"]] = (value, row["sha256"])
    _require(stored.keys() == {schema.KIND, "NATIVE_TERMINAL", "QUIESCENCE"})
    receipt, sha = stored[schema.KIND]
    _require(receipt.keys() == set(PRIVATE_UNADOPTED_SETTLEMENT_FIELDS) and receipt["schema"] == schema.SCHEMA
             and receipt["job_id"] == job_id and receipt["predecessor_version"] == PRIVATE_SEND_FENCE_VERSION
             and receipt["execution_revision"] == 2 and receipt["disposition"] == "BLOCKED"
             and receipt["reason"] == PRIVATE_ENDED_OUTCOME)
    _check_unadopted_proof(receipt["terminal_proof"])
    terminal, quiet = _scoped_evidence(receipt)
    _require(stored["NATIVE_TERMINAL"] == (terminal, digest(terminal)) and stored["QUIESCENCE"] == (quiet, digest(quiet)))
    return receipt, sha


def _restore_unadopted_rows(connection, receipt, sha):
    oid, aid, job = receipt["order_id"], receipt["attempt_id"], receipt["job_id"]
    stamp, reference = receipt["settled_at"], "private-native-settlement:" + sha
    order = dict(prepared._PreparedClaim._one(connection, "SELECT * FROM afo_work_orders"))
    _require((order["order_id"], order["state"], order["version"], order["terminal_reason"])
             == (oid, "BLOCKED", receipt["order_version"] + 1, PRIVATE_ENDED_OUTCOME))
    order.update(state="ADMITTED", version=receipt["order_version"], terminal_reason=None)
    _require(digest(order) == receipt["order_sha256"])

    attempt = dict(prepared._PreparedClaim._one(connection, "SELECT * FROM afo_attempts"))
    command = dict(prepared._PreparedClaim._one(connection, "SELECT * FROM afo_commands_outbox"))
    body = prepared._stored_object(attempt["record"], HELD)
    _require((attempt["attempt_id"], attempt["state"], attempt["finished_utc"], body["state"], body["finished_utc"], body["exit_status"])
             == (aid, "CANCELLED", stamp, "CANCELLED", stamp, PRIVATE_ENDED_OUTCOME)
             and attempt["record"] == json.dumps(body) and body["evidence_refs"][-1:] == [reference]
             and (command["command_id"], command["state"], command["ack_ref"]) == (receipt["command_id"], "QUARANTINED", None))
    body.update(state="DISPATCH_PENDING", finished_utc=None, exit_status=None, evidence_refs=body["evidence_refs"][:-1])
    attempt.update(state="DISPATCH_PENDING", finished_utc=None, record=json.dumps(body))
    command.update(state="IN_FLIGHT")
    _require(digest(attempt) == receipt["attempt_sha256"] and digest(command) == receipt["command_sha256"])

    execution = dict(prepared._PreparedClaim._one(connection, "SELECT * FROM afo_execution_liveness"))
    inference = dict(prepared._PreparedClaim._one(connection, "SELECT * FROM afo_resource_ownership"))
    record = prepared._stored_object(execution["record"], HELD)
    proof, quiet = _scoped_evidence(receipt)
    expected = {"revision": 4, "resource_lease": "RELEASED", "task_outcome": "BLOCKED", "execution_liveness": "QUIESCENT",
                "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "CONFIRMED", "native_run_ids": [proof["run_id"]],
                "terminal_reason": PRIVATE_ENDED_OUTCOME, "outcome_evidence_ref": reference,
                "quiescence_evidence_ref": quiet["evidence_ref"], "last_reconciled_at": stamp}
    _require(execution["job_id"] == job and execution["mission_id"] == receipt["mission_id"] and execution["record"] == canonical(record).decode()
             and expected.keys() <= record.keys() and canonical({key: record[key] for key in expected}) == canonical(expected)
             and (inference["resource"], inference["holder"], inference["epoch"]) == ("inference", None, receipt["lease_epoch"] + 1))
    intent = prepared._PreparedClaim._one(connection, "SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind=?",
                                          (job, prepared._DISPATCH_INTENT_KIND))
    intent_record = prepared._stored_object(intent["record"], HELD)
    _require(receipt["intent_sha256"] == digest(intent_record) == intent["sha256"] and intent["record"] == canonical(intent_record).decode())
    record.update(revision=2, resource_lease="HELD", task_outcome="ACTIVE", execution_liveness="POSSIBLY_LIVE",
                  identity_state="UNCONFIRMED", native_run_ids=[], terminal_reason=None, outcome_evidence_ref=None,
                  quiescence_evidence_ref=None, last_reconciled_at=intent_record["recorded_at"])
    execution["record"] = canonical(record).decode()
    inference.update(holder=job, epoch=receipt["lease_epoch"])
    _require(digest(execution) == receipt["execution_sha256"] and digest(inference) == receipt["inference_sha256"]
             and {**inference, "record": prepared._stored_object(inference["record"], HELD)} == receipt["inference"])

    events = [("attempt:UNKNOWN", aid, {"from": "DISPATCH_PENDING"}), ("attempt:CANCELLED", aid, {"from": "UNKNOWN"}),
              ("state:BLOCKED", None, {"from": "ADMITTED", "reason": PRIVATE_ENDED_OUTCOME})]
    lifecycle = prepared._event_prefix(prepared._lifecycle_events(connection), oid, events, stamp, HELD, exact_encoding=True)
    _require(len(lifecycle) == 6 and digest([dict(row) for row in lifecycle]) == receipt["prior_events_sha256"]
             and connection.execute("SELECT 1 FROM afo_lifecycle_events WHERE forwarded IS NOT 0 LIMIT 1").fetchone() is None)
    return _RestoredQueue(order, attempt, command, execution, inference, lifecycle)


def _verify_settlement_body(custody, launch, restored, receipt, sha):
    proof = receipt["terminal_proof"]
    intake = (IntakeCompletion(proof["event_sequence"], proof["event_sha256"], proof["advertised_receipt_sha256"])
              if proof["event_sequence"] is not None else None)
    terminal = NativeTerminal(proof["native_reason"], intake, proof["run_event_sequence"], proof["run_event_sha256"])
    rebuilt = _unadopted_proof(launch, terminal, proof["native_state"], proof["run_id"], custody.order)
    _require(rebuilt == proof)
    expected = _settlement_body(custody, launch, rebuilt, restored.inference, receipt["provider"], receipt["ended_cause"], receipt["settled_at"])
    _require(expected == receipt and digest(expected) == sha)
    launch.verify_files()
    custody.owner.recheck()
    custody.verify_operations_lock()
    custody.verify_journal()


def _unadopted_readback(source, custody, reader, journal, worker_ref, *, retained=None):
    receipt, sha = _read_unadopted_settlement(reader, product_job._job_id(custody.owner.evidence.order_id + "-a1"))
    restored = _restore_unadopted_rows(reader, receipt, sha)
    keys = tuple((receipt["job_id"], kind) for kind in (schema.KIND, "NATIVE_TERMINAL", "QUIESCENCE"))
    if retained is None:
        with _authenticated_unadopted_launch(source, custody, reader, journal, worker_ref, before_send=restored, terminal_keys=keys) as launch:
            _verify_settlement_body(custody, launch, restored, receipt, sha)
    else:
        predecessor = _read_queue_predecessor(custody, reader, PRIVATE_SEND_FENCE_VERSION, before_send=restored,
                                               archived={"product_policy": retained.predecessor.product_policy}, terminal_keys=keys)
        _require(_same_predecessor(retained.predecessor, predecessor))
        _verify_settlement_body(custody, retained, restored, receipt, sha)
    return receipt, sha


def _commit_unadopted_projection(store, connection, receipt):
    version = connection.execute("SELECT max(version) FROM afo_schema_version").fetchone()[0]
    allowed = {schema.VERSION: (schema.SCHEMA, schema.KIND, set(PRIVATE_UNADOPTED_SETTLEMENT_FIELDS)),
               cancel_schema.VERSION: (cancel_schema.UNADOPTED_SCHEMA, cancel_schema.KIND,
                                       set(PRIVATE_UNADOPTED_SETTLEMENT_FIELDS) | set(cancel_schema.HISTORY_FIELDS))}
    _require(connection is store._prepared_connection and connection.in_transaction and version in allowed
             and receipt["schema"] == allowed[version][0] and receipt.keys() == allowed[version][2])
    settlement_kind = allowed[version][1]
    job, aid, oid, stamp = (receipt[key] for key in ("job_id", "attempt_id", "order_id", "settled_at"))
    current = prepared._PreparedClaim._one(connection, "SELECT * FROM afo_execution_liveness")
    _require(digest(dict(current)) == receipt["execution_sha256"])
    terminal, quiet = _scoped_evidence(receipt)
    for kind, value in ((settlement_kind, receipt), ("NATIVE_TERMINAL", terminal), ("QUIESCENCE", quiet)):
        connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)", (job, kind, canonical(value).decode(), digest(value)))
    Executions(store).settle_private_in(connection, prepared._stored_object(current["record"], HELD), receipt, quiet)
    changed = connection.execute("UPDATE afo_commands_outbox SET state='QUARANTINED' WHERE command_id=? AND state='IN_FLIGHT'"
                                 " AND ack_ref IS NULL AND fencing_epoch=?", (receipt["command_id"], receipt["scheduler_epoch"]))
    _require(changed.rowcount == 1)
    original = prepared._PreparedClaim._one(connection, "SELECT * FROM afo_attempts")
    _require(digest(dict(original)) == receipt["attempt_sha256"])
    refs = prepared._stored_object(original["record"], HELD)["evidence_refs"]
    store._attempt_transition(connection, aid, "UNKNOWN", event_at=stamp)
    store._attempt_transition(connection, aid, "CANCELLED", event_at=stamp, finished_utc=stamp, exit_status=PRIVATE_ENDED_OUTCOME,
                              evidence_refs=[*refs, "private-native-settlement:" + digest(receipt)])
    _require(store._transition(connection, oid, "BLOCKED", PRIVATE_ENDED_OUTCOME, expect_version=receipt["order_version"],
                               event_at=stamp, terminal_reason=PRIVATE_ENDED_OUTCOME))


def _write_unadopted_settlement(source, custody, launch, journal, worker_ref, cause, revision, capture_commit, *, expected_run_id=None):
    owner = custody.owner
    writer = prepared._ParkedIntake(owner.root, owner.root_fd, owner.directory, launch.evidence, owner.envelope, 0, owner.recheck)
    receipt = sha = observation = None

    def authorize_migration():
        _require(observation is not None)
        observation.recheck()

    def before_commit(connection):
        _require(writer._check_queue(connection, custody.marker, expected_version=schema.VERSION,
                                     allow_unadopted_settled=True) == schema.VERSION)
        checked = _unadopted_readback(source, custody, connection, journal, worker_ref, retained=launch)
        _require(checked == (receipt, sha))
        observation.recheck(queue=False)

    def authorize_commit():
        observation.recheck(queue=False)

    with ExitStack() as stack:
        custody.verify(revision)
        with writer._existing_transaction(custody.fd, custody.marker, adopting=True, settling=True,
                                          authorize_unadopted_migration=authorize_migration, sealed_queue_revision=revision,
                                          before_commit=before_commit, authorize_commit=authorize_commit,
                                          capture_commit=capture_commit) as (store, connection, version):
            _require(version == PRIVATE_SEND_FENCE_VERSION)
            predecessor = _read_queue_predecessor(custody, connection, version,
                                                   archived={"product_policy": launch.predecessor.product_policy})
            _require(_same_predecessor(predecessor, launch.predecessor))
            custody.verify(revision)
            launch.verify_files()
            observation = stack.enter_context(_observe_unadopted_terminal(custody, launch, revision, previous=cause,
                                                                          expected_run_id=expected_run_id))
            native = observation.observed
            proof = _unadopted_proof(launch, native.terminal, native.native_state, native.run_id, custody.order)
            original_owner = dict(prepared._PreparedClaim._one(connection, "SELECT * FROM afo_resource_ownership"))
            receipt = _settlement_body(custody, launch, proof, original_owner, observation.provider,
                                       observation.ended.cause, observation.ended.utc.isoformat(timespec="microseconds"))
            sha = digest(receipt)
            store._migrate_private_unadopted_in(connection)
            _commit_unadopted_projection(store, connection, receipt)
    return receipt, sha


def _prepare_unadopted_writer(source, custody, reader, stack, worker_ref, cold=None):
    if cold is None:
        journal = stack.enter_context(prepared._retained_private_journal(custody.journal))
        launch = stack.enter_context(_authenticated_unadopted_launch(source, custody, reader, journal, worker_ref))
        cause = _sample_ended(custody, launch.predecessor, launch.witness, launch.window)
    else:
        launch, cause, journal = cold
        predecessor = _read_queue_predecessor(custody, reader, PRIVATE_SEND_FENCE_VERSION,
                                               archived={"product_policy": launch.predecessor.product_policy})
        _require(_same_predecessor(launch.predecessor, predecessor))
        launch.verify_files()
        cause = _sample_ended(custody, launch.predecessor, launch.witness, launch.window, cause)
    return launch, cause, journal
