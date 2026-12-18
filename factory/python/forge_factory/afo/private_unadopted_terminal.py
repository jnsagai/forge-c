"""Read-only terminal evidence for an enrolled private native run before AFO adoption."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ..fabro.private_observation import ObservedRun, _FAILURE_REASONS, observe_run
from ..reliability.recovery import PrivateLaunchBinding, SideEffectJournal, _check_private_observation
from . import private_prepared_launch as prepared, product_job
from .durable import canonical, digest
from .private_native_dispatch import _credentials, _reserve_quiescent_provider
from .private_pre_send_closure import _QueuePredecessor, _microseconds, _read_queue, _read_queue_predecessor
from .private_terminal_settlement import _check_ended_cause, _ended_revocations, _expired_at, _hash
from .queue import PRIVATE_CLAIM_KIND, PRIVATE_SEND_FENCE_PREFIX, PRIVATE_SEND_FENCE_VERSION

HELD = "PRIVATE_PREPARED_UNADOPTED_TERMINAL_HELD"


@dataclass(frozen=True)
class _EndedSample:
    cause: dict
    utc: datetime
    monotonic_ns: int
    boottime_ns: int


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
    recheck: Callable[[], _EndedSample] = field(repr=False, compare=False)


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


def _terminal_receipt(observed, raw_receipt, order, expected_intake):
    terminal = observed.terminal
    _require(terminal is not None)
    if observed.native_state == "failed":
        _require(terminal.reason in _FAILURE_REASONS - {"cancelled"} and terminal.intake is None
                 and terminal.run_event_sequence is None and terminal.run_event_sha256 is None)
        return None, None
    _require(observed.native_state == "succeeded" and terminal.reason == "completed"
             and type(terminal.run_event_sequence) is int and terminal.run_event_sequence > 0
             and _hash(terminal.run_event_sha256))
    intake = terminal.intake
    if intake is None:
        return None, None
    _require(type(intake.sequence) is int and 0 < intake.sequence < terminal.run_event_sequence
             and _hash(intake.event_sha256) and _hash(intake.receipt_sha256))
    return prepared._intake_receipt_fields(raw_receipt, intake.receipt_sha256, order["order_sha256"], expected_intake)


@contextmanager
def _retained_unadopted_terminal(root, source, envelope, worker_ref):
    """Keep the original v12 queue, CRE history, and native read evidence bound until consumed."""
    with prepared._queue_failures(), ExitStack() as stack:
        custody = stack.enter_context(prepared._retained_historical_custody(root, source, envelope))
        journal = stack.enter_context(prepared._retained_private_journal(custody.journal))
        revision = prepared._revision(os.fstat(custody.fd))
        reader, version = stack.enter_context(_read_queue(custody, revision))
        _require(version == PRIVATE_SEND_FENCE_VERSION)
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
            identity, custody.snapshot, envelope, custody.manifest, custody.order, witness, worker_ref,
        )
        archived_policy = yaml.safe_load(prepared._historical_grant_files(witness["product"])["policy"])
        predecessor = _read_queue_predecessor(custody, reader, version, archived={"product_policy": archived_policy})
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
        ended = _sample_ended(custody, predecessor, witness, window)
        provider, verify_provider = _reserve_quiescent_provider(stack, evidence)
        token, _ = _credentials(custody.snapshot, evidence.instance)
        active = True

        def verify_custody():
            nonlocal ended
            _require(active)
            custody.verify(revision)
            _require(digest(SideEffectJournal.verify_private_retained_history(journal, binding, policy)) == history_sha)
            verify_product()
            verify_receipt()
            verify_provider()
            ended = _sample_ended(custody, predecessor, witness, window, ended)
            custody.verify_journal()
            return ended

        run_id = _run_hint(history)
        if run_id is None:
            verify_custody()
            discovered = observe_run(evidence.instance, binding.expected, token=token, authorize_read=verify_custody)
            _require(discovered is not None)
            _check_private_observation(binding, discovered)
            verify_custody()
            run_id = discovered.run_id
        verify_custody()
        observed = observe_run(evidence.instance, binding.expected, token=token, returned_id=run_id,
                               terminal_evidence=True, authorize_read=verify_custody)
        _require(observed is not None and observed.run_id == run_id)
        receipt_sha, receipt_at = _terminal_receipt(observed, raw_receipt, custody.order, expected_intake)

        def recheck():
            sample = verify_custody()
            _check_private_observation(binding, observed)
            return sample

        try:
            sample = recheck()
            yield _UnadoptedTerminalEvidence(predecessor, witness, window, witness_sample, binding, history_sha,
                                            sample, observed, raw_receipt, receipt_id, receipt_sha, receipt_at,
                                            provider, recheck)
        finally:
            active = False
