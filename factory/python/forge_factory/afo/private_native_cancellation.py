"""Bounded cancellation of an existing witnessed private native launch."""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, timedelta
from pathlib import Path

from ..common import sha256_bytes
from ..fabro.client import FabroClient, FabroUnavailable
from ..fabro.private_observation import RUN_ID, _revalidate, observe_run
from ..reliability.recovery import _check_private_observation
from . import private_cancel_schema as schema, private_prepared_launch as prepared
from .dependency_wait import probe_delay
from .durable import Refused, canonical, digest
from .private_native_dispatch import _credentials, _reserve_quiescent_provider
from .private_pre_send_closure import _check_named_queue, _read_queue_predecessor
from .private_terminal_settlement import (_authenticated_historical_launch, _check_ended_cause, _ended_timestamp,
                                         _expired_at, _hash, _select_ended_cause)
from .private_unadopted_terminal import (_authenticated_unadopted_launch, _run_hint, _same_predecessor, _sample_ended)
from .queue import PRIVATE_ADOPTION_VERSION, PRIVATE_SEND_FENCE_VERSION, QueueError

HELD = "PRIVATE_PREPARED_NATIVE_CANCEL_HELD"
_PREDECESSORS = (PRIVATE_SEND_FENCE_VERSION, PRIVATE_ADOPTION_VERSION)
_NO_RESULT = object()


class _NoReservation(Exception):
    def __init__(self, decision):
        super().__init__(decision["reason"])
        self.decision = decision


def _require(condition):
    prepared._require(condition, HELD)


@dataclass(frozen=True)
class _History:
    intents: tuple[dict, ...]
    results: tuple[dict, ...]
    keys: tuple[tuple[str, str], ...]

    @property
    def last(self):
        return self.intents[-1] if self.intents else None

    @property
    def acknowledged(self):
        return next((value for value in self.results if value["http_status"] == 202), None)

    @property
    def latest_at(self):
        if self.last is None:
            return None
        return max([_ended_timestamp(self.last["reserved_at"]), *(_ended_timestamp(r["recorded_at"]) for r in self.results)])


def _read_history(connection, version):
    try:
        return _decode_history(connection, version)
    except Refused:
        raise
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise Refused(HELD) from None


def _decode_history(connection, version):
    rows = connection.execute(
        "SELECT job_id,kind,sha256,CASE WHEN length(CAST(record AS BLOB))<=? THEN record END AS bounded_record"
        " FROM afo_execution_evidence WHERE kind GLOB ? OR kind GLOB ? ORDER BY kind LIMIT 7",
        (schema.MAX_BYTES, schema.INTENT_PREFIX + "*", schema.RESULT_PREFIX + "*"),
    ).fetchall()
    _require(version == schema.VERSION and 1 <= len(rows) <= 6 or version in _PREDECESSORS and not rows)
    intents, results = {}, {}
    for row in rows:
        raw = row["bounded_record"]
        _require(isinstance(raw, str))
        value = prepared._object(raw.encode(), schema.MAX_BYTES, HELD)
        _require(raw == canonical(value).decode() and row["sha256"] == digest(value) and row["job_id"] == value.get("job_id"))
        ordinal = value.get("ordinal")
        _require(type(ordinal) is int and 1 <= ordinal <= schema.MAX_ORDINAL)
        if row["kind"] == schema.INTENT_PREFIX + str(ordinal):
            _require(value.keys() == set(schema.INTENT_FIELDS) and value["schema"] == schema.INTENT_SCHEMA and ordinal not in intents)
            intents[ordinal] = value
        else:
            _require(row["kind"] == schema.RESULT_PREFIX + str(ordinal) and value.keys() == set(schema.RESULT_FIELDS)
                     and value["schema"] == schema.RESULT_SCHEMA and ordinal not in results)
            results[ordinal] = value
    _require(list(intents) == list(range(1, len(intents) + 1)) and results.keys() <= intents.keys())
    previous = None
    for ordinal, value in intents.items():
        for field in schema.IDENTITY_FIELDS:
            if field in ("predecessor_version", "lease_epoch"):
                _require(type(value[field]) is int and value[field] > 0)
            else:
                _require(isinstance(value[field], str) and bool(value[field]))
        _require(value["predecessor_version"] in _PREDECESSORS and RUN_ID.fullmatch(value["run_id"])
                 and all(_hash(value[field]) for field in schema.HASH_FIELDS)
                 and isinstance(value["observed_state"], str) and value["observed_state"] in schema.ACTIVE_STATES)
        reserved = _ended_timestamp(value["reserved_at"])
        _require(_ended_timestamp(value["next_send_at"]) == reserved + timedelta(seconds=probe_delay(ordinal - 1)))
        if previous is None:
            _require(value["previous_intent_sha256"] is None)
        else:
            _require(value["previous_intent_sha256"] == digest(previous)
                     and all(value[field] == previous[field] for field in schema.IDENTITY_FIELDS)
                     and reserved >= _ended_timestamp(previous["next_send_at"]))
            prior_result = results.get(ordinal - 1)
            if prior_result is not None:
                _require(prior_result["http_status"] != 202 and reserved >= _ended_timestamp(prior_result["recorded_at"]))
        result = results.get(ordinal)
        if result is not None:
            status = result["http_status"]
            _require(result["job_id"] == value["job_id"] and result["intent_sha256"] == digest(value)
                     and _ended_timestamp(result["recorded_at"]) >= reserved
                     and (result["outcome"] == "HTTP_RESPONSE" and type(status) is int and 100 <= status <= 599
                          or result["outcome"] == "TRANSPORT_UNKNOWN" and status is None))
        previous = value
    return _History(tuple(intents.values()), tuple(results.values()), tuple((r["job_id"], r["kind"]) for r in rows))


@contextmanager
def _read_cancel_image(custody, revision, *, allow_cold=False):
    _check_named_queue(custody, revision, allow_cold=allow_cold)
    root = custody.owner
    anchor = Path(f"/proc/self/fd/{root.directory}") / prepared._QUEUE_NAME
    with prepared._private_connection(anchor, revision[:2], readonly=True) as reader:
        reader.execute("BEGIN")
        version = root._check_queue(reader, custody.marker, allow_cancel=True)
        _require(version in (*_PREDECESSORS, schema.VERSION))
        _check_named_queue(custody, revision, allow_cold=allow_cold)
        yield reader, version
        _check_named_queue(custody, revision, allow_cold=allow_cold)
    _check_named_queue(custody, revision, allow_cold=allow_cold)


def _projection_key(projection):
    return (projection.receipt, projection.binding, projection.intent, projection.order_sha256, projection.command_sha256,
            projection.reservation.job, projection.adoption)


class _CancelScope:
    def __init__(self, custody, launch, predecessor):
        self.custody, self.launch, self.predecessor = custody, launch, predecessor
        self.binding = launch.binding
        self.unadopted = predecessor == PRIVATE_SEND_FENCE_VERSION
        self.projection = launch.predecessor.send if self.unadopted else launch.projection
        self.evidence = launch.evidence if self.unadopted else launch.owner.evidence
        self.hint = _run_hint(launch.history) if self.unadopted else self.projection.adoption["run_id"]
        self.cause = None
        self.ended = None
        self.sample = None

    def identity(self, run_id):
        job = self.projection.reservation.job
        return {"predecessor_version": self.predecessor, "order_id": job["order_id"], "job_id": job["job_id"],
                "attempt_id": job["attempt_id"], "nonce": job["nonce"], "lease_epoch": self.projection.binding["lease_epoch"],
                "send_fence_sha256": digest(self.projection.receipt), "binding_sha256": self.binding.sha256(),
                "authority_sha256": self.binding.preparation.authority_sha256, "cre_history_sha256": self.launch.history_sha256,
                "instance_sha256": digest(asdict(self.binding.instance)), "run_id": run_id}

    def verify_history(self, history):
        for value in history.intents:
            _require(self.hint is None or value["run_id"] == self.hint)
            _require(all(type(value[key]) is type(item) and value[key] == item for key, item in self.identity(value["run_id"]).items()))
            cause = value["ended_cause"]
            cause_at = _check_ended_cause(cause, self.binding.operations_epoch)
            upper = _ended_timestamp(value["reserved_at"])
            lower = self.launch.witness_sample if self.unadopted else _ended_timestamp(self.projection.adoption["recorded_at"])
            _require(lower <= cause_at <= upper and cause["control"]["intent_path_sha256"] ==
                     sha256_bytes(str(self.custody.owner.root / "authority/operations.json").encode()))
            if cause["kind"] == "EXPIRED":
                deadline = self.projection.reservation.job["deadline_epoch"]
                _require(cause["deadline_epoch"] == deadline and _expired_at(cause_at, self.launch.window[1], deadline))

    def verify_projection(self, connection, version, history):
        if self.unadopted:
            checked = _read_queue_predecessor(self.custody, connection, self.predecessor,
                                              archived={"product_policy": self.launch.predecessor.product_policy}, terminal_keys=history.keys)
            _require(_same_predecessor(self.launch.predecessor, checked))
        else:
            checked = prepared._read_send_projection(self.launch.owner, self.custody.fd, self.custody.marker, connection,
                                                     allow_adopted=True, cancel_predecessor=self.predecessor, terminal_keys=history.keys)
            _require(_projection_key(self.projection) == _projection_key(checked))
        _require(version == (schema.VERSION if history.intents else self.predecessor))
        self.verify_history(history)

    def check(self, history):
        self.custody.owner.recheck()
        self.custody.verify_operations_lock()
        self.custody.verify_journal()
        self.launch.verify_files()
        self._clock(history)
        if self.unadopted:
            self.ended = _sample_ended(self.custody, self.launch.predecessor, self.launch.witness, self.launch.window, self.ended)
            self.cause = self.ended.cause
        else:
            self.cause = _select_ended_cause(self.custody, self.launch, self.cause)
        now = self._clock(history)
        _require(now >= _ended_timestamp(self.cause["observed_at"]))
        return now

    def _clock(self, history):
        now = prepared.datetime.now(UTC)
        monotonic, boot = time.monotonic_ns(), time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        prepared._verify_witness_clock(self.launch.witness, now, sampled=(monotonic, boot))
        _require(self.sample is None or (now >= self.sample[0] and monotonic >= self.sample[1] and boot >= self.sample[2]))
        _require(history.latest_at is None or now >= history.latest_at)
        self.sample = (now, monotonic, boot)
        return now


def _open_scope(stack, source, custody, worker_ref, journal, reader, version, history):
    predecessor = history.intents[0]["predecessor_version"] if history.intents else version
    if predecessor == PRIVATE_SEND_FENCE_VERSION:
        launch = stack.enter_context(_authenticated_unadopted_launch(source, custody, reader, journal, worker_ref, terminal_keys=history.keys))
    else:
        _require(predecessor == PRIVATE_ADOPTION_VERSION)
        launch = stack.enter_context(_authenticated_historical_launch(source, custody, reader, worker_ref,
                                                                      retained_journal=journal, cancel_predecessor=predecessor,
                                                                      terminal_keys=history.keys))
    scope = _CancelScope(custody, launch, predecessor)
    scope.verify_history(history)
    scope.check(history)
    return scope


def _recover_cold(stack, source, custody, worker_ref, journal, revision, *, expected_version=None):
    owner = custody.owner
    name = prepared._QUEUE_NAME + "-journal"
    if prepared._private_entry(owner.directory, name) is None:
        return None
    scope = history = None

    def check_names():
        _check_named_queue(custody, revision, allow_cold=True)
        custody.verify_operations_lock()
        custody.verify_journal()
        if scope is not None:
            scope.check(history)
        return prepared._private_entry(owner.directory, name)

    def authenticate(check_cold):
        nonlocal scope, history
        with _read_cancel_image(custody, revision, allow_cold=True) as (reader, version):
            _require(expected_version is None or version == expected_version)
            history = _read_history(reader, version)
            scope = _open_scope(stack, source, custody, worker_ref, journal, reader, version, history)
            check_cold()

    prepared._clear_cold_rollback(owner.directory, prepared._QUEUE_NAME, custody.fd, check_names, authenticate, HELD, verify_pages=True)
    return scope, history


def _status(status, reason, history, run_id=None):
    last = history.last
    return {"status": status, "reason": reason, "ordinal": last["ordinal"] if last else None,
            "run_id": run_id if run_id is not None else last["run_id"] if last else None}


def _decision(history, observed, now):
    if observed is not None and observed.native_state in ("succeeded", "failed"):
        return _status("TERMINAL_OBSERVED", "NATIVE_TERMINAL_HELD", history, observed.run_id)
    if observed is not None:
        _require(observed.native_state in schema.ACTIVE_STATES)
    acknowledged = history.acknowledged
    if acknowledged is not None:
        if now >= _ended_timestamp(acknowledged["recorded_at"]) + timedelta(seconds=600):
            return _status("CANCEL_ATTENTION", "ACK_TIMEOUT", history)
        return _status("CANCEL_ACKNOWLEDGED", "HTTP_202", history)
    if len(history.intents) >= schema.MAX_ORDINAL:
        return _status("CANCEL_ATTENTION", "ATTEMPT_CAP", history)
    if observed is None:
        return _status("CANCEL_ATTENTION", "OBSERVATION_UNAVAILABLE", history)
    if history.last is not None and now < _ended_timestamp(history.last["next_send_at"]):
        return _status("CANCEL_WAIT", "BACKOFF", history)
    return None


def _observe(scope, history, token, verify, *, returned_id=None):
    previous_id = history.last["run_id"] if history.last is not None else scope.hint
    _require(returned_id is None or previous_id is None or returned_id == previous_id)
    try:
        observed = observe_run(scope.binding.instance, scope.binding.expected, token=token,
                               returned_id=previous_id or returned_id, authorize_read=verify)
    except Refused as exc:
        if exc.code != "PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE":
            raise
        return None
    if observed is not None:
        _check_private_observation(scope.binding, observed)
        _require(previous_id is None or observed.run_id == previous_id)
        _require(returned_id is None or observed.run_id == returned_id)
    return observed


def _new_intent(scope, history, now, observed):
    ordinal = len(history.intents) + 1
    _require(1 <= ordinal <= schema.MAX_ORDINAL and observed.native_state in schema.ACTIVE_STATES)
    record = {"schema": schema.INTENT_SCHEMA, **scope.identity(observed.run_id), "ordinal": ordinal,
              "previous_intent_sha256": digest(history.last) if history.last else None,
              "ended_cause": scope.cause, "observed_state": observed.native_state,
              "reserved_at": now.isoformat(timespec="microseconds"),
              "next_send_at": (now + timedelta(seconds=probe_delay(ordinal - 1))).isoformat(timespec="microseconds")}
    return schema.INTENT_PREFIX + str(ordinal), record


def _new_result(intent, now, status):
    outcome = "TRANSPORT_UNKNOWN" if status is None else "HTTP_RESPONSE"
    return schema.RESULT_PREFIX + str(intent["ordinal"]), {"schema": schema.RESULT_SCHEMA, "job_id": intent["job_id"],
        "ordinal": intent["ordinal"], "intent_sha256": digest(intent), "outcome": outcome, "http_status": status,
        "recorded_at": now.isoformat(timespec="microseconds")}


def _persist(scope, history, revision, verify_provider, *, token=None, candidate_id=None, result=_NO_RESULT):
    """One exclusive append and verified readback; never performs a POST."""
    custody = scope.custody
    owner = custody.owner
    writer = prepared._ParkedIntake(owner.root, owner.root_fd, owner.directory, scope.evidence, owner.envelope, 0, owner.recheck)
    observed = record = kind = expected = None
    committed = False
    committed_revision = None

    def verify(current=history):
        scope.check(current)
        verify_provider()

    def capture():
        nonlocal committed, committed_revision
        committed = True
        committed_revision = prepared._revision(os.fstat(custody.fd))

    def authorize():
        verify(expected if expected is not None else history)
        _require(prepared._revision(os.fstat(custody.fd)) == revision)
        if observed is not None:
            _check_private_observation(scope.binding, observed)

    def before_commit(connection):
        _require(writer._check_queue(connection, custody.marker, expected_version=schema.VERSION, allow_cancel=True) == schema.VERSION)
        checked = _read_history(connection, schema.VERSION)
        _require(checked == expected)
        scope.verify_projection(connection, schema.VERSION, checked)
        authorize()

    try:
        custody.verify(revision)
        verify()
        with writer._existing_transaction(custody.fd, custody.marker, adopting=True, settling=True, authorize_cancel=authorize,
                                          before_commit=before_commit, authorize_commit=authorize,
                                          sealed_queue_revision=revision, capture_commit=capture) as (store, connection, version):
            checked = _read_history(connection, version)
            _require(checked == history)
            scope.verify_projection(connection, version, checked)
            verify()
            if result is _NO_RESULT:
                observed = _observe(scope, history, token, verify, returned_id=candidate_id)
                now = scope.check(history)
                decision = _decision(history, observed, now)
                if decision is not None:
                    custody.verify(revision)
                    verify()
                    if observed is not None:
                        _check_private_observation(scope.binding, observed)
                    raise _NoReservation(decision)
                kind, record = _new_intent(scope, history, now, observed)
            else:
                _require(history.last is not None and history.last["ordinal"] not in {r["ordinal"] for r in history.results})
                kind, record = _new_result(history.last, scope.check(history), result)
            verify()
            if version != schema.VERSION:
                _require(result is _NO_RESULT)
                store._migrate_private_cancel_in(connection)
            connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                               (record["job_id"], kind, canonical(record).decode(), digest(record)))
            expected = _read_history(connection, schema.VERSION)
            _require(len(expected.keys) == len(history.keys) + 1 and (record["job_id"], kind) in expected.keys)
            stored = expected.intents if result is _NO_RESULT else expected.results
            old = history.intents if result is _NO_RESULT else history.results
            _require(stored == (*old, record))
            _require((expected.results if result is _NO_RESULT else expected.intents) ==
                     (history.results if result is _NO_RESULT else history.intents))
            scope.verify_projection(connection, schema.VERSION, expected)
        _require(committed and committed_revision is not None)
        custody.verify(committed_revision)
        with _read_cancel_image(custody, committed_revision) as (reader, version):
            checked = _read_history(reader, version)
            _require(checked == expected)
            scope.verify_projection(reader, version, checked)
        custody.verify(committed_revision)
        verify(expected)
        return expected, committed_revision
    except Exception as exc:
        if committed or getattr(exc, "code", None) == prepared.COMMIT_UNKNOWN:
            raise QueueError(prepared.COMMIT_UNKNOWN) from None
        raise


def request_ended_private_cancel(root, source, envelope, worker_grant, *, expected_selection=None):
    """Reserve, send at most once and acknowledge a scoped cancellation request."""
    history = _History((), (), ())
    spent = False
    try:
        with prepared._retained_historical_custody(root, source, envelope, expected_selection=expected_selection) as custody, ExitStack() as stack:
            journal = stack.enter_context(prepared._retained_private_journal(custody.journal))
            revision = prepared._revision(os.fstat(custody.fd))
            cold = _recover_cold(stack, source, custody, worker_grant, journal, revision)
            with _read_cancel_image(custody, revision) as (reader, version):
                history = _read_history(reader, version)
                if cold is None:
                    scope = _open_scope(stack, source, custody, worker_grant, journal, reader, version, history)
                else:
                    scope, prior = cold
                    _require(history == prior)
                    scope.verify_projection(reader, version, history)
            _, verify_provider = _reserve_quiescent_provider(stack, scope.evidence)
            token, _ = _credentials(custody.snapshot, scope.binding.instance)

            def recheck():
                custody.verify(revision)
                now = scope.check(history)
                verify_provider()
                return now

            recheck()
            observed = _observe(scope, history, token, recheck)
            decision = _decision(history, observed, recheck())
            if observed is not None:
                _check_private_observation(scope.binding, observed)
            if decision is not None:
                return decision
            try:
                history, revision = _persist(scope, history, revision, verify_provider, token=token, candidate_id=observed.run_id)
                spent = True
            except _NoReservation as exc:
                return exc.decision
            except QueueError as exc:
                if exc.code == prepared.COMMIT_UNKNOWN:
                    spent = True
                    return _status("SETTLEMENT_REQUIRED", "COMMIT_UNKNOWN", history, observed.run_id)
                raise
            try:
                recheck()
                observed = _observe(scope, history, token, recheck, returned_id=history.last["run_id"])
                if observed is not None and observed.native_state in ("succeeded", "failed"):
                    recheck()
                    _check_private_observation(scope.binding, observed)
                    return _status("TERMINAL_OBSERVED", "NATIVE_TERMINAL_HELD", history, observed.run_id)
                _require(observed is not None and observed.native_state in schema.ACTIVE_STATES)
                recheck()
                _revalidate(scope.binding.instance)
                with FabroClient(scope.binding.instance.base_url, token=token, trust_env=False) as client:
                    _check_private_observation(scope.binding, observed)
                    try:
                        status = client.bounded_cancel(observed.run_id, timeout_s=6)
                    except FabroUnavailable:
                        status = None
                history, revision = _persist(scope, history, revision, verify_provider, result=status)
            except Exception as exc:
                if getattr(exc, "code", None) == prepared.COMMIT_UNKNOWN:
                    return _status("SETTLEMENT_REQUIRED", "COMMIT_UNKNOWN", history)
                return _status("CANCEL_ATTENTION", "CUSTODY_CHANGED", history)
            return _status("CANCEL_ACKNOWLEDGED", "HTTP_202", history) if status == 202 else _status("CANCEL_WAIT", "UNRESOLVED_RESPONSE", history)
    except Exception as exc:
        if spent or getattr(exc, "code", None) == prepared.COMMIT_UNKNOWN:
            return _status("SETTLEMENT_REQUIRED", "COMMIT_UNKNOWN", history)
        if isinstance(exc, (Refused, QueueError)):
            raise
        if isinstance(exc, (ValueError, sqlite3.Error, OSError, TypeError, KeyError, OverflowError, RecursionError)):
            raise Refused(HELD) from None
        raise
