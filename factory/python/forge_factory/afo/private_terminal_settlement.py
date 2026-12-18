"""Atomic projection of an independently observed private SWE.3 intake."""

import json
import math
import os
import re
import sqlite3
import subprocess
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Callable
from urllib.parse import urlsplit

import yaml

from ..fabro.private_observation import RUN_ID, _FAILURE_REASONS
from . import private_cancel_terminal_schema as cancel_schema
from .durable import Refused, canonical, digest
from .execution_lifecycle import Executions
from .queue import (PRIVATE_ADOPTION_KIND, PRIVATE_ADOPTION_VERSION, PRIVATE_CANCEL_ADOPTED_FIELDS, PRIVATE_ENDED_OUTCOME,
                    PRIVATE_ENDED_SETTLEMENT_FIELDS, PRIVATE_ENDED_SETTLEMENT_SCHEMA, PRIVATE_ENDED_SETTLEMENT_VERSION,
                    PRIVATE_INTAKE_OUTCOME, PRIVATE_SETTLEMENT_FIELDS, PRIVATE_SETTLEMENT_KIND, PRIVATE_SETTLEMENT_SCHEMA,
                    PRIVATE_SETTLEMENT_VERSION, PRIVATE_SEND_FENCE_VERSION, PRIVATE_UNADOPTED_SETTLEMENT_VERSION, QueueError)

if TYPE_CHECKING:
    from ..reliability.recovery import PrivateLaunchBinding
    from .private_prepared_launch import _PrivateQueueCustody, _SendProjection

SETTLEMENT_HELD = "PRIVATE_PREPARED_SETTLEMENT_FENCED"
INTAKE_VERIFIED = "PRIVATE_NATIVE_INTAKE_VERIFIED"
RECEIPT_UNPROVEN = "PRIVATE_INTAKE_RECEIPT_UNPROVEN"


@dataclass(frozen=True)
class _SettledPredecessor:
    attempt: dict
    execution: dict
    inference: dict
    lifecycle: list


def _outcome(proof):
    state, reason, status = (proof[key] for key in ("native_state", "native_reason", "status"))
    if state == "succeeded" and reason == "completed" and proof.get("run_event_sha256"):
        if status == "VERIFIED_INTAKE":
            return "QUALIFICATION_RECORDED", PRIVATE_INTAKE_OUTCOME, "SUCCEEDED", INTAKE_VERIFIED
        if status == RECEIPT_UNPROVEN:
            return "BLOCKED", RECEIPT_UNPROVEN, "FAILED", RECEIPT_UNPROVEN
    if state == "failed" and status == "NATIVE_FAILED" and reason in _FAILURE_REASONS - {"cancelled"}:
        failed = "PRIVATE_NATIVE_FAILED:" + reason
        return "BLOCKED", failed, "FAILED", failed
    raise Refused("PRIVATE_NATIVE_TERMINAL_UNOBSERVED")


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _check_terminal_proof(proof, *, ended=False, allow_cancelled=False):
    from .private_prepared_launch import _PrivateTerminalProof

    if not isinstance(proof, dict) or proof.keys() != {field.name for field in fields(_PrivateTerminalProof)}:
        raise Refused(SETTLEMENT_HELD)
    if allow_cancelled and not ended:
        raise Refused(SETTLEMENT_HELD)
    if ended:
        _check_ended_terminal_status(proof, "VERIFIED_ENDED_TERMINAL", allow_cancelled=allow_cancelled)
    else:
        _outcome(proof)
    always_hashed = ("instance_sha256", "manifest_sha256", "adoption_sha256", "confirmation_sha256", "send_fence_sha256")
    _check_terminal_fields(proof, always_hashed, ended=ended)


def _check_ended_terminal_status(proof, status, *, allow_cancelled=False):
    state, reason = proof["native_state"], proof["native_reason"]
    failures = _FAILURE_REASONS if allow_cancelled else _FAILURE_REASONS - {"cancelled"}
    if (proof["status"] != status
            or not ((state == "succeeded" and reason == "completed")
                    or (state == "failed" and isinstance(reason, str) and reason in failures))):
        raise Refused(SETTLEMENT_HELD)


def _check_terminal_fields(proof, always_hashed, *, ended):
    if not all(_hash(proof[key]) for key in always_hashed):
        raise Refused(SETTLEMENT_HELD)
    receipt_identity = proof["receipt_id"]
    if ended and ((receipt_identity is None and proof["receipt_sha256"] is not None)
                  or (receipt_identity is not None and not _hash(proof["receipt_sha256"]))):
        raise Refused(SETTLEMENT_HELD)
    identities = [proof["receipt_directory_id"]]
    if receipt_identity is not None:
        identities.append(receipt_identity)
    for identity in identities:
        if not isinstance(identity, list) or len(identity) != 2 or any(type(number) is not int or number < 0 for number in identity):
            raise Refused(SETTLEMENT_HELD)
    run_seq, intake_seq = proof["run_event_sequence"], proof["event_sequence"]
    if proof["native_state"] == "failed":
        if any(proof[key] is not None for key in ("event_sequence", "event_sha256", "advertised_receipt_sha256",
                                                  "receipt_at", "evidence_sha256", "run_event_sequence", "run_event_sha256")):
            raise Refused(SETTLEMENT_HELD)
    elif (type(run_seq) is not int or run_seq < 1 or not _hash(proof["run_event_sha256"])
          or (intake_seq is not None and (type(intake_seq) is not int or not 1 <= intake_seq < run_seq
                                        or not _hash(proof["event_sha256"]) or not _hash(proof["advertised_receipt_sha256"])))
          or (intake_seq is None and (proof["event_sha256"] is not None or proof["advertised_receipt_sha256"] is not None))):
        raise Refused(SETTLEMENT_HELD)
    has_receipt_evidence = proof["receipt_at"] is not None or proof["evidence_sha256"] is not None
    if proof["status"] == "VERIFIED_INTAKE" or (ended and has_receipt_evidence):
        if (intake_seq is None or not _hash(proof["evidence_sha256"]) or not isinstance(proof["receipt_at"], str)
                or proof["receipt_id"] is None or proof["receipt_sha256"] != proof["advertised_receipt_sha256"]):
            raise Refused(SETTLEMENT_HELD)
    elif has_receipt_evidence:
        raise Refused(SETTLEMENT_HELD)


def _ended_timestamp(raw):
    if not isinstance(raw, str):
        raise Refused(SETTLEMENT_HELD)
    try:
        observed_at = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise Refused(SETTLEMENT_HELD) from exc
    if observed_at.utcoffset() != timedelta(0) or observed_at.isoformat(timespec="microseconds") != raw:
        raise Refused(SETTLEMENT_HELD)
    return observed_at


def _check_ended_cause(cause, original_epoch):
    if not isinstance(cause, dict):
        raise Refused(SETTLEMENT_HELD)
    kind, control = cause.get("kind"), cause.get("control")
    keys = {"kind", "observed_at", "control"}
    if kind == "REVOKED":
        keys.add("revocations")
    elif kind == "EXPIRED":
        keys.add("deadline_epoch")
    elif kind != "STOP":
        raise Refused(SETTLEMENT_HELD)
    if (cause.keys() != keys or not isinstance(control, dict)
            or control.keys() != {"mode", "epoch", "control_id", "intent_request_sha256", "intent_path_sha256"}
            or type(control["epoch"]) is not int or control["epoch"] < 1
            or not isinstance(control["control_id"], str) or not re.fullmatch(r"control-[a-f0-9]{64}", control["control_id"])
            or not all(_hash(control[key]) for key in ("intent_request_sha256", "intent_path_sha256"))):
        raise Refused(SETTLEMENT_HELD)
    if kind == "STOP":
        if control["mode"] != "STOPPED" or control["epoch"] <= original_epoch:
            raise Refused(SETTLEMENT_HELD)
    elif (control["mode"], control["epoch"]) != ("RUNNING", original_epoch):
        raise Refused(SETTLEMENT_HELD)
    if kind == "REVOKED":
        lists = cause["revocations"]
        if not isinstance(lists, dict) or not lists or not lists.keys() <= {"product", "worker"} or not all(map(_hash, lists.values())):
            raise Refused(SETTLEMENT_HELD)
    if kind == "EXPIRED":
        deadline = cause["deadline_epoch"]
        if type(deadline) is not float or not math.isfinite(deadline) or deadline <= 0:
            raise Refused(SETTLEMENT_HELD)
    return _ended_timestamp(cause["observed_at"])


def _settlement_disposition(settlement):
    if settlement["schema"] in (PRIVATE_ENDED_SETTLEMENT_SCHEMA, cancel_schema.ADOPTED_SCHEMA):
        _check_terminal_proof(settlement["terminal_proof"], ended=True, allow_cancelled=settlement["schema"] == cancel_schema.ADOPTED_SCHEMA)
        _check_ended_cause(settlement["ended_cause"], settlement["operations_epoch"])
        return "BLOCKED", PRIVATE_ENDED_OUTCOME, "CANCELLED", PRIVATE_ENDED_OUTCOME
    if settlement["schema"] != PRIVATE_SETTLEMENT_SCHEMA:
        raise Refused(SETTLEMENT_HELD)
    return _outcome(settlement["terminal_proof"])


def _scoped_evidence(settlement):
    sha = digest(settlement)
    proof = settlement["terminal_proof"]
    identity = {key: settlement[key] for key in ("job_id", "lease_epoch")}
    terminal = {"schema": "forge-c/private-native-terminal/1", "settlement_sha256": sha, **identity,
                **{key: proof[key] for key in ("run_id", "native_state", "native_reason")},
                "terminal_proof_sha256": digest(proof)}
    quiet = {"schema": "forge-c/private-native-quiescence/1", "settlement_sha256": sha, **identity,
             "native_terminal_sha256": digest(terminal), "provider": settlement["provider"],
             "evidence_ref": "private-native-quiescent:" + sha}
    return terminal, quiet


def _checked_evidence(c, job, kind):
    row = c.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE job_id=? AND kind=?", (job, kind)).fetchone()
    if not row:
        raise Refused(SETTLEMENT_HELD)
    value = json.loads(row["record"])
    if row["record"] != canonical(value).decode() or row["sha256"] != digest(value) or not isinstance(value, dict):
        raise Refused(SETTLEMENT_HELD)
    return value, row["sha256"]


def _read_settlement(c, job, *, ended=False):
    settlement, sha = _checked_evidence(c, job, PRIVATE_SETTLEMENT_KIND)
    fields = PRIVATE_ENDED_SETTLEMENT_FIELDS if ended else PRIVATE_SETTLEMENT_FIELDS
    schema = PRIVATE_ENDED_SETTLEMENT_SCHEMA if ended else PRIVATE_SETTLEMENT_SCHEMA
    if settlement.keys() != set(fields) or settlement["schema"] != schema:
        raise Refused(SETTLEMENT_HELD)
    terminal, quiet = _scoped_evidence(settlement)
    _, terminal_sha = _checked_evidence(c, job, "NATIVE_TERMINAL")
    _, quiet_sha = _checked_evidence(c, job, "QUIESCENCE")
    if terminal_sha != digest(terminal) or quiet_sha != digest(quiet):
        raise Refused(SETTLEMENT_HELD)
    return settlement, sha


def _projection_rows(c, binding, *, verify_encoding=False):
    rows = {}
    for label, table, column, json_column in (
        ("attempt", "afo_attempts", "attempt_id", "record"), ("order", "afo_work_orders", "order_id", "envelope"),
        ("command", "afo_commands_outbox", "command_id", "payload"),
        ("execution", "afo_execution_liveness", "job_id", "record"),
    ):
        row = c.execute(f"SELECT * FROM {table} WHERE {column}=?", (binding[column],)).fetchone()
        if not row:
            raise Refused(SETTLEMENT_HELD)
        rows[label] = {**dict(row), json_column: _projection_record(row[json_column], label, verify_encoding)}
    owner = c.execute("SELECT * FROM afo_resource_ownership WHERE resource='inference'").fetchone()
    if not owner:
        raise Refused(SETTLEMENT_HELD)
    rows["inference"] = {**dict(owner), "record": _projection_record(owner["record"], "inference", verify_encoding)}
    return rows


def _projection_record(raw, label, verify_encoding):
    value = json.loads(raw)
    if verify_encoding:
        # v14 uses the ordinary queue serializers for the attempt and envelope.
        if label == "attempt":
            encoded = json.dumps(value)
        elif label == "order":
            encoded = json.dumps(value, sort_keys=True)
        else:
            encoded = canonical(value).decode()
        if not isinstance(value, dict) or encoded != raw:
            raise Refused(SETTLEMENT_HELD)
    return value


def _settlement_events(settlement, disposition, reason, attempt_state):
    return (("attempt:" + attempt_state, settlement["attempt_id"], {"from": "RUNNING"}),
            ("state:" + disposition, None, {"from": "RUNNING", "reason": reason}))


def _new_settlement(c, projection, proof, provider, stamp, *, ended_cause=None, cancellation=None):
    from .private_prepared_launch import _adoption_events

    adoption = projection.adoption
    rows = _projection_rows(c, adoption)
    identity = {key: adoption[key] for key in ("job_id", "order_id", "attempt_id", "command_id", "nonce",
                                                "operations_epoch", "scheduler_epoch", "lease_epoch")}
    decision = {"schema": PRIVATE_SETTLEMENT_SCHEMA, "terminal_proof": proof}
    if ended_cause is not None:
        decision.update(schema=PRIVATE_ENDED_SETTLEMENT_SCHEMA, ended_cause=ended_cause, operations_epoch=identity["operations_epoch"])
    if cancellation is not None:
        if ended_cause is None or cancellation.keys() != set(cancel_schema.HISTORY_FIELDS):
            raise Refused(SETTLEMENT_HELD)
        decision.update(schema=cancel_schema.ADOPTED_SCHEMA, predecessor_version=PRIVATE_ADOPTION_VERSION, **cancellation)
    disposition, reason, _, _ = _settlement_disposition(decision)
    settlement = {**decision, **identity,
                  "mission_id": rows["execution"]["mission_id"], "order_version": rows["order"]["version"],
                  "execution_revision": rows["execution"]["record"]["revision"], "inference": rows["inference"],
                  "provider": {**provider, "request_rows": 0, "generation_holder": None},
                  **{label + "_sha256": digest(rows[label]) for label in ("attempt", "order", "command", "execution")},
                  "prior_events_sha256": _adoption_events(c), "disposition": disposition, "reason": reason,
                  "settled_at": stamp}
    return settlement, rows["execution"]["record"]


def _settled_predecessor(c, settlement, sha, adoption):
    from .private_prepared_launch import _event_prefix, _lifecycle_events

    proof = settlement["terminal_proof"]
    disposition, reason, attempt_state, exit_status = _settlement_disposition(settlement)
    if (settlement["disposition"], settlement["reason"]) != (disposition, reason):
        raise Refused(SETTLEMENT_HELD)
    for field in ("order_id", "attempt_id", "command_id", "job_id", "nonce", "operations_epoch", "scheduler_epoch", "lease_epoch"):
        if settlement[field] != adoption[field] or type(settlement[field]) is not type(adoption[field]):
            raise Refused(SETTLEMENT_HELD)
    if (proof["run_id"] != adoption["run_id"] or proof["adoption_sha256"] != digest(adoption)
            or type(settlement["order_version"]) is not int or settlement["order_version"] != adoption["order_version"] + 1
            or type(settlement["execution_revision"]) is not int or settlement["execution_revision"] != adoption["execution_revision"] + 1):
        raise Refused(SETTLEMENT_HELD)

    ended = settlement["schema"] in (PRIVATE_ENDED_SETTLEMENT_SCHEMA, cancel_schema.ADOPTED_SCHEMA)
    rows = _projection_rows(c, settlement, verify_encoding=ended)
    attempt, order, execution, inference = (rows[label] for label in ("attempt", "order", "execution", "inference"))
    stamp = settlement["settled_at"]
    att, ex = attempt["record"], execution["record"]
    ref = "private-native-settlement:" + sha
    quiet = "private-native-quiescent:" + sha
    if ((attempt["state"], attempt["finished_utc"], att["state"], att["finished_utc"], att["exit_status"])
            != (attempt_state, stamp, attempt_state, stamp, exit_status) or att["evidence_refs"][-1:] != [ref]
            or (order["state"], order["version"], order["terminal_reason"])
            != (disposition, settlement["order_version"] + 1, reason if disposition == "BLOCKED" else None)
            or (ex["revision"], ex["resource_lease"], ex["execution_liveness"], ex["task_outcome"], ex["terminal_reason"],
                ex["quiescence_evidence_ref"], ex["outcome_evidence_ref"], ex["last_reconciled_at"])
            != (5, "RELEASED", "QUIESCENT", "BLOCKED", reason, quiet, ref, stamp)
            or inference != {**settlement["inference"], "holder": None, "epoch": settlement["lease_epoch"] + 1}):
        raise Refused(SETTLEMENT_HELD)
    att.update(state="RUNNING", finished_utc=None, exit_status=None, evidence_refs=att["evidence_refs"][:-1])
    attempt.update(state="RUNNING", finished_utc=None)
    order.update(state="RUNNING", version=settlement["order_version"], terminal_reason=None)
    ex.update(revision=3, resource_lease="HELD", execution_liveness="LIVE", task_outcome="ACTIVE", terminal_reason=None,
              quiescence_evidence_ref=None, outcome_evidence_ref=None, last_reconciled_at=adoption["recorded_at"])
    for label in ("attempt", "order", "command", "execution"):
        if digest(rows[label]) != settlement[label + "_sha256"]:
            raise Refused(SETTLEMENT_HELD)
    lifecycle = _event_prefix(_lifecycle_events(c), order["order_id"],
                              _settlement_events(settlement, disposition, reason, attempt_state), stamp, SETTLEMENT_HELD,
                              exact_encoding=ended)
    if digest([dict(row) for row in lifecycle]) != settlement["prior_events_sha256"]:
        raise Refused(SETTLEMENT_HELD)
    return _SettledPredecessor({**attempt, "record": canonical(att).decode()},
                               {**execution, "record": canonical(ex).decode()},
                               {**settlement["inference"], "record": canonical(settlement["inference"]["record"]).decode()},
                               lifecycle)


def _commit_projection(store, c, settlement, execution):
    """Use the already protected writer. The caller verifies the exact terminal projection before COMMIT."""
    if c is not store._prepared_connection or not c.in_transaction:
        raise Refused(SETTLEMENT_HELD)
    version = c.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0]
    allowed = {PRIVATE_SETTLEMENT_VERSION: (PRIVATE_SETTLEMENT_SCHEMA, PRIVATE_SETTLEMENT_KIND, PRIVATE_SETTLEMENT_FIELDS),
               PRIVATE_ENDED_SETTLEMENT_VERSION: (PRIVATE_ENDED_SETTLEMENT_SCHEMA, PRIVATE_SETTLEMENT_KIND, PRIVATE_ENDED_SETTLEMENT_FIELDS),
               cancel_schema.VERSION: (cancel_schema.ADOPTED_SCHEMA, cancel_schema.KIND, PRIVATE_CANCEL_ADOPTED_FIELDS)}
    if version not in allowed or settlement["schema"] != allowed[version][0] or settlement.keys() != set(allowed[version][2]):
        raise Refused(SETTLEMENT_HELD)
    settlement_kind = allowed[version][1]
    disposition, reason, attempt_state, exit_status = _settlement_disposition(settlement)
    if (settlement["disposition"], settlement["reason"]) != (disposition, reason):
        raise Refused(SETTLEMENT_HELD)
    job = settlement["job_id"]
    aid, oid, stamp = (settlement[key] for key in ("attempt_id", "order_id", "settled_at"))
    terminal, quiet = _scoped_evidence(settlement)
    for kind, value in ((settlement_kind, settlement), ("NATIVE_TERMINAL", terminal), ("QUIESCENCE", quiet)):
        c.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)", (job, kind, canonical(value).decode(), digest(value)))
    Executions(store).settle_private_in(c, execution, settlement, quiet)
    prior = json.loads(c.execute("SELECT record FROM afo_attempts WHERE attempt_id=?", (aid,)).fetchone()[0])
    store._attempt_transition(c, aid, attempt_state, event_at=stamp, finished_utc=stamp, exit_status=exit_status,
                              evidence_refs=[*prior["evidence_refs"], "private-native-settlement:" + digest(settlement)])
    if not store._transition(c, oid, disposition, reason, expect_version=settlement["order_version"], event_at=stamp,
                             terminal_reason=reason if disposition == "BLOCKED" else None):
        raise Refused(SETTLEMENT_HELD)


def _can_close(c, order_id, attempt):
    from .product_job import _private_intake_job_in

    if c.execute("SELECT max(version) FROM afo_schema_version").fetchone()[0] != PRIVATE_SETTLEMENT_VERSION:
        return False
    command = c.execute("SELECT * FROM afo_commands_outbox WHERE order_id=? AND attempt_id=? AND kind='FABRO_LAUNCH'",
                        (order_id, attempt["attempt_id"])).fetchone()
    product = c.execute("SELECT job_id FROM afo_product_jobs WHERE json_extract(record,'$.order_id')=?",
                        (order_id,)).fetchall()
    if len(product) != 1 or not command:
        return False
    job = product[0]["job_id"]
    try:
        if not _private_intake_job_in(c, job, required=True):
            return False
        settlement, sha = _read_settlement(c, job)
        adoption, adoption_sha = _checked_evidence(c, job, PRIVATE_ADOPTION_KIND)
        execution = Executions._get_in(c, job)
        proof = settlement["terminal_proof"]
        _check_terminal_proof(proof)
        command_sha = digest({**dict(command), "payload": json.loads(command["payload"])})
        released = c.execute("SELECT holder,epoch FROM afo_resource_ownership WHERE resource='inference'").fetchone()
        return (settlement["job_id"] == adoption["job_id"] == job and settlement["order_id"] == adoption["order_id"] == order_id
                and settlement["disposition"] == "QUALIFICATION_RECORDED" and settlement["reason"] == PRIVATE_INTAKE_OUTCOME
                and _outcome(proof)[:2] == ("QUALIFICATION_RECORDED", PRIVATE_INTAKE_OUTCOME)
                and settlement["attempt_id"] == adoption["attempt_id"] == attempt["attempt_id"]
                and settlement["command_id"] == adoption["command_id"] == command["command_id"]
                and proof["adoption_sha256"] == adoption_sha
                and attempt["fabro_run_id"] == adoption["run_id"] == proof["run_id"]
                and attempt["state"] == "SUCCEEDED" and attempt["exit_status"] == INTAKE_VERIFIED
                and attempt["finished_utc"] == settlement["settled_at"] and attempt["terminal_package_status"] is None
                and attempt["evidence_refs"][-1:] == ["private-native-settlement:" + sha]
                and command["state"] == "ACKED" and command["ack_ref"] == "fabro_run:" + proof["run_id"]
                and command_sha == settlement["command_sha256"]
                and execution is not None and execution["native_run_ids"] == [proof["run_id"]] and execution["revision"] == 5
                and execution["launch_nonce"] == settlement["nonce"] and execution["task_outcome"] == "BLOCKED"
                and execution["terminal_reason"] == PRIVATE_INTAKE_OUTCOME
                and execution["execution_liveness"] == "QUIESCENT" and execution["resource_lease"] == "RELEASED"
                and execution["quiescence_evidence_ref"] == "private-native-quiescent:" + sha
                and execution["outcome_evidence_ref"] == "private-native-settlement:" + sha
                and execution["lease_epoch"] == adoption["lease_epoch"] == settlement["lease_epoch"]
                and released is not None and tuple(released) == (None, settlement["lease_epoch"] + 1))
    except (Refused, KeyError, TypeError, ValueError):
        return False


@contextmanager
def _read_image(owner, fd, marker, *, allow_ended=False, allow_cold=False, allow_unadopted=False):
    from .private_prepared_launch import _QUEUE_CUSTODY, _QUEUE_NAME, _QUEUE_PENDING, _identity, _private_connection, _private_entry

    def verify_names():
        owner._check_existing(fd, marker, 1, check_authority=False)
        owner._sidecars(_QUEUE_NAME, allow_journal=allow_cold)
        if _private_entry(owner.directory, _QUEUE_PENDING) is not None:
            raise Refused(_QUEUE_CUSTODY)

    verify_names()
    anchor = Path(f"/proc/self/fd/{owner.directory}") / _QUEUE_NAME
    with _private_connection(anchor, _identity(os.fstat(fd)), readonly=True) as c:
        c.execute("BEGIN")
        version = owner._check_queue(c, marker, allow_settled=True, allow_ended=allow_ended,
                                     allow_unadopted_settled=allow_unadopted)
        versions = (PRIVATE_ADOPTION_VERSION, PRIVATE_SETTLEMENT_VERSION, PRIVATE_ENDED_SETTLEMENT_VERSION)
        if allow_unadopted:
            versions += (PRIVATE_SEND_FENCE_VERSION, PRIVATE_UNADOPTED_SETTLEMENT_VERSION)
        if version not in versions:
            raise Refused(_QUEUE_CUSTODY)
        yield c, version
        verify_names()
    verify_names()


def _check_bound_settlement(owner, projection, receipt, checked, window):
    projection.check_interval(checked, window, require_live=False)
    try:
        stamp = datetime.fromisoformat(receipt["settled_at"])
        adopted_at = datetime.fromisoformat(projection.adoption["recorded_at"])
        if stamp.utcoffset() != timedelta(0) or stamp.isoformat() != receipt["settled_at"] or not adopted_at <= stamp <= checked:
            raise Refused(SETTLEMENT_HELD)
        projection.check_interval(stamp, window, require_live=False)
    except (ValueError, TypeError) as exc:
        raise Refused(SETTLEMENT_HELD) from exc
    _check_settled_provider(owner.evidence, receipt)


def _check_settled_provider(evidence, receipt):
    endpoint = urlsplit(evidence.denied_provider_url)
    provider = receipt["provider"]
    if (not isinstance(provider, dict)
            or provider.keys() != {"namespace", "address", "port", "ipv6_state", "active_sockets", "request_rows", "generation_holder"}
            or (provider["namespace"], provider["address"], provider["port"]) != (evidence.instance.network_namespace, endpoint.hostname, endpoint.port)
            or provider["ipv6_state"] not in ("RESERVED", "DISABLED") or type(provider["port"]) is not int
            or any(type(provider[key]) is not int or provider[key] != 0 for key in ("active_sockets", "request_rows"))
            or provider["generation_holder"] is not None):
        raise Refused(SETTLEMENT_HELD)


def _settlement_result(receipt, sha, *, replayed):
    return {"status": "NATIVE_SETTLED", "run_id": receipt["terminal_proof"]["run_id"],
            "disposition": receipt["disposition"], "settlement_sha256": sha, "replayed": replayed}


def _check_historical_interval(projection, receipt, observed_at, window):
    adopted_at = datetime.fromisoformat(projection.adoption["recorded_at"])
    settled_at = datetime.fromisoformat(receipt["settled_at"])
    if (adopted_at.utcoffset() != timedelta(0) or settled_at.utcoffset() != timedelta(0)
            or settled_at.isoformat() != receipt["settled_at"] or not observed_at <= adopted_at <= settled_at):
        raise Refused(SETTLEMENT_HELD)
    projection.check_interval(adopted_at, window, require_live=False)
    projection.check_interval(settled_at, window, require_live=False)


@dataclass(frozen=True)
class _HistoricalLaunch:
    owner: "_PrivateQueueCustody"
    projection: "_SendProjection"
    binding: "PrivateLaunchBinding"
    witness: dict = field(repr=False)
    observed_at: datetime
    window: tuple[datetime, datetime]
    raw_receipt: bytes | None = field(repr=False)
    receipt_id: tuple[int, int] | None
    verify_files: Callable[[], None]
    history_sha256: str | None = None


@contextmanager
def _authenticated_historical_launch(source, custody, reader, worker_grant, stored=None, *,
                                     retained_journal=None, cancel_predecessor=None, terminal_keys=(), cancel_terminal=False):
    from ..reliability.recovery import SideEffectJournal
    from . import product_job
    from .private_prepared_launch import (
        _INTAKE_RECEIPT_BYTES, _PrivateQueueCustody, _adoption_confirmation, _launch_binding_from_fence,
        _pinned_cre_policy, _private_mission_id, _read_private_adoption, _read_private_journal, _read_send_projection,
        _require, _retain_intake_receipt, _retain_product_binding, _verified_historical_grants, _witness_identity,
    )

    owner, fd, marker, snapshot, journal = custody.owner, custody.fd, custody.marker, custody.snapshot, custody.journal
    cancellation = cancel_predecessor is not None
    _require((cancellation and cancel_predecessor == PRIVATE_ADOPTION_VERSION and retained_journal is not None
              and retained_journal.in_transaction and (stored is None and not cancel_terminal or cancel_terminal and stored is not None
              and stored[0]["schema"] == cancel_schema.ADOPTED_SCHEMA and bool(terminal_keys)))
             or (not cancellation and retained_journal is None and not terminal_keys and not cancel_terminal), SETTLEMENT_HELD)
    identity = owner.evidence
    attempt = f"{identity.order_id}-a1"
    job = product_job._job_id(attempt)
    adoption = _read_private_adoption(reader)
    fixed = {"order_id": identity.order_id, "attempt_id": attempt, "job_id": job, "operations_epoch": identity.operations_epoch}
    _require(all(type(adoption[key]) is type(value) and adoption[key] == value for key, value in fixed.items())
             and adoption["source_revision"] == identity.source_revision, SETTLEMENT_HELD)
    mission = _private_mission_id(identity)
    if stored is not None:
        receipt, _ = stored
        _require(all(receipt[key] == adoption[key] for key in (*fixed, "nonce", "command_id", "scheduler_epoch", "lease_epoch"))
                 and receipt["mission_id"] == mission, SETTLEMENT_HELD)
    product = {**fixed, "nonce": adoption["nonce"], "mission_id": mission}
    cre_policy = _pinned_cre_policy(Path(source), identity.source_revision)
    with ExitStack() as stack:
        run = stack.enter_context(snapshot.directory(identity.workspace / ".forge-run"))
        stages = stack.enter_context(snapshot.directory(identity.detail / "stages"))
        product_id = product_job.verify_private_binding(run, product)
        verify_product = _retain_product_binding(stack, run, product, product_id)
        binding_path = identity.workspace / ".forge-run" / product_job._PRODUCT_BINDING
        _require(snapshot.read(binding_path) == canonical(product)
                 and snapshot.files[binding_path][0] == verify_product(), SETTLEMENT_HELD)
        candidate = _launch_binding_from_fence(identity, product, adoption["send_fence_sha256"], fd, journal, stages, product_id)
        raw, receipt_id, verify_receipt = _retain_intake_receipt(stack, stages)
        receipt_path = identity.detail / "stages/intake.json"
        retained = snapshot.read(receipt_path, limit=_INTAKE_RECEIPT_BYTES, optional=True, mode_mask=0o022)
        _require(raw == retained and snapshot.files[receipt_path][0] == verify_receipt(), SETTLEMENT_HELD)

        def replay(connection):
            witness, authority_sha = SideEffectJournal.private_pending_authority(connection, candidate)
            binding = replace(candidate, preparation=replace(candidate.preparation, authority_sha256=authority_sha))
            _require(binding.sha256() == adoption["binding_sha256"], SETTLEMENT_HELD)
            if cancellation:
                history = SideEffectJournal.verify_private_retained_history(connection, binding, cre_policy)
            else:
                history = SideEffectJournal.private_confirmation_history(connection, binding, cre_policy)
            _adoption_confirmation(adoption, history[-1], binding)
            evidence, window, observed_at = _verified_historical_grants(
                identity, snapshot, owner.envelope, custody.manifest, custody.order, witness, worker_grant,
            )
            checked_owner = _PrivateQueueCustody(owner.root, owner.root_fd, owner.directory, evidence, owner.envelope, owner.recheck)
            if cancellation:
                projection = _read_send_projection(checked_owner, fd, marker, reader, allow_adopted=True,
                                                   cancel_predecessor=cancel_predecessor, terminal_keys=terminal_keys,
                                                   settlement=stored, cancel_terminal=cancel_terminal)
            else:
                projection = _read_send_projection(checked_owner, fd, marker, reader, allow_adopted=True, settlement=stored)
            _require(projection.adoption == adoption
                     and all(type(witness[key]) is type(value) and witness[key] == value
                             for key, value in _witness_identity(evidence, projection).items()), SETTLEMENT_HELD)
            return (checked_owner, projection, binding, witness, observed_at, window), digest(history) if cancellation else None

        def verify_files():
            if cancellation:
                verify_history()
            verify_product()
            verify_receipt()
            if cancellation:
                verify_history()

        def verify_history():
            custody.verify_journal()
            _, _, binding, witness, _, _ = verified
            expected_witness, expected_authority = SideEffectJournal.private_pending_authority(retained_journal, candidate)
            _require(expected_witness == witness and expected_authority == binding.preparation.authority_sha256, SETTLEMENT_HELD)
            current = SideEffectJournal.verify_private_retained_history(retained_journal, binding, cre_policy)
            _require(digest(current) == history_sha, SETTLEMENT_HELD)
            _adoption_confirmation(adoption, current[-1], binding)
            custody.verify_journal()

        if cancellation:
            verified, history_sha = replay(retained_journal)
            verify_history()
        else:
            verified, history_sha = _read_private_journal(journal, replay)
        yield _HistoricalLaunch(*verified, raw, receipt_id, verify_files, history_sha)


def _check_historical_ended_interval(launch, receipt):
    projection = launch.projection
    cause = receipt["ended_cause"]
    cause_at = _check_ended_cause(cause, projection.binding["operations_epoch"])
    adopted_at = datetime.fromisoformat(projection.adoption["recorded_at"])
    settled_at = _ended_timestamp(receipt["settled_at"])
    operations_path = launch.owner.root / "authority/operations.json"
    from ..common import sha256_bytes

    if (adopted_at.utcoffset() != timedelta(0) or not launch.observed_at <= adopted_at <= cause_at <= settled_at
            or cause["control"]["intent_path_sha256"] != sha256_bytes(str(operations_path).encode())):
        raise Refused(SETTLEMENT_HELD)
    projection.check_interval(adopted_at, launch.window, require_live=False)
    if cause["kind"] == "EXPIRED":
        deadline = projection.reservation.job["deadline_epoch"]
        if cause["deadline_epoch"] != deadline or not _expired_at(cause_at, launch.window[1], deadline):
            raise Refused(SETTLEMENT_HELD)


def _expired_at(at, end, product_deadline):
    delta = at - datetime(1970, 1, 1, tzinfo=UTC)
    at_us = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
    numerator, denominator = product_deadline.as_integer_ratio()
    return at >= end or at_us * denominator >= numerator * 1_000_000


def _historical_readback(source, custody, reader, version, worker_grant):
    from .private_prepared_launch import _event_prefix, _expected_intake, _lifecycle_events, _replay_terminal, _terminal_proof
    from .product_job import _job_id

    identity = custody.owner.evidence
    ended = version == PRIVATE_ENDED_SETTLEMENT_VERSION
    stored = _read_settlement(reader, _job_id(f"{identity.order_id}-a1"), ended=ended)
    receipt, sha = stored
    _projection_rows(reader, receipt, verify_encoding=True)
    disposition, reason, attempt_state, _ = _settlement_disposition(receipt)
    _event_prefix(_lifecycle_events(reader), identity.order_id, _settlement_events(receipt, disposition, reason, attempt_state),
                  receipt["settled_at"], SETTLEMENT_HELD, exact_encoding=True)
    with _authenticated_historical_launch(source, custody, reader, worker_grant, stored) as launch:
        if ended:
            _check_historical_ended_interval(launch, receipt)
        else:
            _check_historical_interval(launch.projection, receipt, launch.observed_at, launch.window)
        evidence = launch.owner.evidence
        _check_settled_provider(evidence, receipt)
        terminal, state = _replay_terminal(receipt["terminal_proof"], ended=ended)
        proof = _terminal_proof(evidence, launch.projection.adoption, launch.binding, terminal, state, launch.raw_receipt,
                                launch.receipt_id, custody.order, _expected_intake(custody.snapshot, custody.order), ended=ended)
        if canonical(asdict(proof)) != canonical(receipt["terminal_proof"]):
            raise Refused(SETTLEMENT_HELD)
        launch.verify_files()
        return _settlement_result(receipt, sha, replayed=True)


def _replay_ended_in_custody(source, custody, worker_grant, revision):
    from .private_prepared_launch import _retained_private_journal
    from .private_unadopted_terminal import _unadopted_readback
    from .private_cancel_terminal import replay_cancel_terminal, select_ended_version
    from .private_cancel_schema import VERSION as CANCEL_VERSION

    selected = select_ended_version(custody, revision)
    if selected == cancel_schema.VERSION:
        return replay_cancel_terminal(source, custody, worker_grant, revision)
    if selected == CANCEL_VERSION:
        raise Refused(SETTLEMENT_HELD)
    with _read_image(custody.owner, custody.fd, custody.marker, allow_ended=True, allow_unadopted=True) as (reader, version):
        if version == PRIVATE_UNADOPTED_SETTLEMENT_VERSION:
            with _retained_private_journal(custody.journal) as journal:
                receipt, sha = _unadopted_readback(source, custody, reader, journal, worker_grant)
            result = _settlement_result(receipt, sha, replayed=True)
        elif version in (PRIVATE_SETTLEMENT_VERSION, PRIVATE_ENDED_SETTLEMENT_VERSION):
            result = _historical_readback(source, custody, reader, version, worker_grant)
        else:
            raise Refused(SETTLEMENT_HELD)
    custody.verify(revision)
    return result


def replay_ended_private_native(root, source, envelope, worker_grant, *, expected_selection=None):
    """Acknowledge an existing settlement under retained historical custody."""
    from .private_prepared_launch import _retained_historical_custody, _revision

    try:
        with _retained_historical_custody(root, source, envelope, expected_selection=expected_selection) as custody:
            revision = _revision(os.fstat(custody.fd))
            return _replay_ended_in_custody(source, custody, worker_grant, revision)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, OverflowError, RuntimeError,
            subprocess.SubprocessError, yaml.YAMLError):
        return {"status": "SETTLEMENT_REQUIRED", "reason": SETTLEMENT_HELD}


def _ended_revocations(custody, witness):
    from ..common import sha256_bytes
    from .private_prepared_launch import AUTHORITY_CHANGED

    revoked = {}
    root = custody.owner.root
    for role, relative in (("product", "authority/product/revoked.txt"), ("worker", "authority/revoked.txt")):
        raw = custody.snapshot.read(root / relative, optional=True, code=AUTHORITY_CHANGED)
        if raw is None:
            continue
        ids = {line.split("#", 1)[0].strip() for line in raw.decode("utf-8").splitlines()}
        ids.discard("")
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", ref) for ref in ids):
            raise Refused(SETTLEMENT_HELD)
        if witness[role]["ref"] in ids:
            revoked[role] = sha256_bytes(raw)
    return revoked


def _select_ended_cause(custody, launch, previous=None):
    from .private_prepared_launch import AUTHORITY_CHANGED, _verify_witness_clock
    from .private_prepared_launch import datetime as authority_clock

    control = custody.control
    custody.snapshot.read(custody.owner.root / "authority/operations.json", code=AUTHORITY_CHANGED)
    original_epoch = launch.projection.binding["operations_epoch"]
    adopted_at = datetime.fromisoformat(launch.projection.adoption["recorded_at"])
    now = authority_clock.now(UTC)
    _verify_witness_clock(launch.witness, now)
    if not launch.observed_at <= adopted_at <= now:
        raise Refused(SETTLEMENT_HELD)
    launch.projection.check_interval(adopted_at, launch.window, require_live=False)
    cause = {"observed_at": previous["observed_at"] if previous else now.isoformat(timespec="microseconds"),
             "control": control}
    if control["mode"] == "STOPPED" and control["epoch"] > original_epoch:
        cause["kind"] = "STOP"
    elif (control["mode"], control["epoch"]) == ("RUNNING", original_epoch):
        revoked = _ended_revocations(custody, launch.witness)
        deadline = launch.projection.reservation.job["deadline_epoch"]
        if revoked:
            cause.update(kind="REVOKED", revocations=revoked)
        elif _expired_at(now, launch.window[1], deadline):
            cause.update(kind="EXPIRED", deadline_epoch=deadline)
        else:
            raise Refused(SETTLEMENT_HELD)
    else:
        raise Refused(SETTLEMENT_HELD)
    observed_at = _check_ended_cause(cause, original_epoch)
    if now < observed_at or (previous is not None and previous != cause):
        raise Refused(SETTLEMENT_HELD)
    return cause


def _recover_ended_cold(source, custody, worker_grant, stack):
    from .private_prepared_launch import (_QUEUE_NAME, _QUEUE_PENDING, _clear_cold_rollback, _private_entry,
                                          _retained_private_journal, _revision)
    from .private_pre_send_closure import _check_named_queue
    from .private_unadopted_terminal import _authenticated_unadopted_launch, _sample_ended

    owner, fd, marker = custody.owner, custody.fd, custody.marker
    name = _QUEUE_NAME + "-journal"
    if _private_entry(owner.directory, name) is None:
        return
    launch = cause = None
    unadopted = None
    revision = _revision(os.fstat(fd))

    def check_names():
        nonlocal unadopted
        owner._check_existing(fd, marker, 1, check_authority=False)
        custody.verify_operations_lock()
        custody.verify_journal()
        if _private_entry(owner.directory, _QUEUE_PENDING) is not None:
            raise Refused(SETTLEMENT_HELD)
        if launch is not None and cause is not None:
            custody.snapshot.recheck()
            _select_ended_cause(custody, launch, cause)
        if unadopted is not None:
            historical, ended, journal = unadopted
            _check_named_queue(custody, revision, allow_cold=True)
            owner.recheck()
            historical.verify_files()
            current = _sample_ended(custody, historical.predecessor, historical.witness, historical.window, ended)
            unadopted = (historical, current, journal)
        return _private_entry(owner.directory, name)

    def verify_cold_predecessor(check_cold):
        nonlocal launch, cause, unadopted
        with _read_image(owner, fd, marker, allow_cold=True, allow_unadopted=True) as (reader, version):
            if version == PRIVATE_SEND_FENCE_VERSION:
                journal = stack.enter_context(_retained_private_journal(custody.journal))
                historical = stack.enter_context(_authenticated_unadopted_launch(source, custody, reader, journal, worker_grant))
                ended = _sample_ended(custody, historical.predecessor, historical.witness, historical.window)
                unadopted = (historical, ended, journal)
                check_cold()
            elif version == PRIVATE_ADOPTION_VERSION:
                with _authenticated_historical_launch(source, custody, reader, worker_grant) as predecessor:
                    launch = predecessor
                    cause = _select_ended_cause(custody, predecessor)
                    predecessor.verify_files()
                    check_cold()
            else:
                raise Refused(SETTLEMENT_HELD)

    _clear_cold_rollback(owner.directory, _QUEUE_NAME, fd, check_names, verify_cold_predecessor,
                         SETTLEMENT_HELD, verify_pages=True)
    return unadopted


def _same_projection(first, second):
    return (first.adoption, first.receipt, first.binding) == (second.adoption, second.receipt, second.binding)


def _write_ended_settlement(custody, launch, cause, queue_revision, mark_committed):
    from ..fabro.private_observation import observe_run
    from ..reliability.recovery import _check_private_observation
    from .private_native_dispatch import _credentials, _reserve_quiescent_provider
    from .private_prepared_launch import _ParkedIntake, _expected_intake, _read_send_projection, _revision, _terminal_proof
    from .private_prepared_launch import datetime as authority_clock

    owner, fd, marker = custody.owner, custody.fd, custody.marker
    evidence = launch.owner.evidence
    proof_order = _expected_intake(custody.snapshot, custody.order)
    observed = receipt = sha = None
    writer = _ParkedIntake(owner.root, owner.root_fd, owner.directory, evidence, owner.envelope, 0, owner.recheck)

    def verify_cause():
        custody.verify_operations_lock()
        _select_ended_cause(custody, launch, cause)

    def verify_before_observation():
        custody.verify(queue_revision)
        launch.verify_files()
        verify_cause()

    def verify_before_commit(connection):
        owner.recheck()
        custody.verify_journal()
        verify_provider()
        verify_cause()
        launch.verify_files()
        stored = _read_settlement(connection, launch.projection.adoption["job_id"], ended=True)
        if stored != (receipt, sha):
            raise Refused(SETTLEMENT_HELD)
        projected = _read_send_projection(writer, fd, marker, connection, settlement=stored)
        if not _same_projection(launch.projection, projected):
            raise Refused(SETTLEMENT_HELD)

    def authorize_commit():
        custody.verify_journal()
        launch.verify_files()
        verify_cause()
        verify_provider()
        _check_private_observation(launch.binding, observed)

    with ExitStack() as stack:
        verify_before_observation()
        provider, verify_provider = _reserve_quiescent_provider(stack, evidence)
        token, _ = _credentials(custody.snapshot, evidence.instance)
        custody.verify(queue_revision)
        with writer._existing_transaction(fd, marker, adopting=True, settling=True, before_commit=verify_before_commit,
                                          authorize_commit=authorize_commit,
                                          sealed_queue_revision=queue_revision) as (store, connection, version):
            if version != PRIVATE_ADOPTION_VERSION or _revision(os.fstat(fd)) != queue_revision:
                raise Refused(SETTLEMENT_HELD)
            projection = _read_send_projection(writer, fd, marker, connection, allow_adopted=True)
            if not _same_projection(launch.projection, projection):
                raise Refused(SETTLEMENT_HELD)
            launch.verify_files()
            adoption = projection.adoption
            observed = observe_run(evidence.instance, launch.binding.expected, token=token, returned_id=adoption["run_id"],
                                   terminal_evidence=True, authorize_read=verify_before_observation)
            if observed is None or observed.terminal is None or observed.run_id != adoption["run_id"]:
                raise Refused(SETTLEMENT_HELD)
            verify_before_observation()
            verify_provider()
            _check_private_observation(launch.binding, observed)
            proof = _terminal_proof(evidence, adoption, launch.binding, observed.terminal, observed.native_state,
                                    launch.raw_receipt, launch.receipt_id, custody.order, proof_order, ended=True)
            stamped = authority_clock.now(UTC).isoformat(timespec="microseconds")
            receipt, execution = _new_settlement(connection, projection, json.loads(canonical(asdict(proof))),
                                                  provider, stamped, ended_cause=cause)
            _check_historical_ended_interval(launch, receipt)
            sha = digest(receipt)
            custody.verify_queue(queue_revision)
            store._migrate_private_settlement_in(connection, ended=True)
            _commit_projection(store, connection, receipt, execution)
        mark_committed()
    return receipt, sha


def finalize_ended_private_native(root, source, envelope, worker_grant, *, expected_selection=None, expected_run_id=None):
    """Release the exact private slot after current launch authority ends."""
    from .private_prepared_launch import (COMMIT_UNKNOWN, _QUEUE_NAME, _private_entry, _retained_historical_custody,
                                          _retained_private_journal, _revision)
    from .private_unadopted_terminal import _prepare_unadopted_writer, _unadopted_readback, _write_unadopted_settlement
    from .private_cancel_terminal import finalize_cancel_terminal, select_ended_version
    from .private_cancel_schema import VERSION as CANCEL_VERSION

    committed = False
    committed_revision = None

    def mark_committed():
        nonlocal committed, committed_revision
        committed = True
        committed_revision = _revision(os.fstat(fd))

    try:
        with _retained_historical_custody(root, source, envelope, expected_selection=expected_selection) as custody, ExitStack() as stack:
            owner, fd, marker = custody.owner, custody.fd, custody.marker
            revision = _revision(os.fstat(fd))
            if expected_run_id is not None and (expected_selection is None or not isinstance(expected_run_id, str)
                                                or not RUN_ID.fullmatch(expected_run_id)
                                                or _private_entry(owner.directory, _QUEUE_NAME + "-journal") is not None):
                raise Refused(SETTLEMENT_HELD)
            selected = select_ended_version(custody, revision)
            if selected in (CANCEL_VERSION, cancel_schema.VERSION):
                return finalize_cancel_terminal(source, custody, worker_grant, selected, revision, mark_committed, stack,
                                                expected_run_id=expected_run_id)
            cold = _recover_ended_cold(source, custody, worker_grant, stack) if expected_run_id is None else None
            revision = _revision(os.fstat(fd))
            with _read_image(owner, fd, marker, allow_ended=True, allow_unadopted=True) as (reader, version):
                if version == PRIVATE_ENDED_SETTLEMENT_VERSION:
                    result = _historical_readback(source, custody, reader, version, worker_grant)
                elif version == PRIVATE_ADOPTION_VERSION:
                    launch = stack.enter_context(_authenticated_historical_launch(source, custody, reader, worker_grant))
                    if expected_run_id is not None and launch.projection.adoption["run_id"] != expected_run_id:
                        raise Refused(SETTLEMENT_HELD)
                    cause = _select_ended_cause(custody, launch)
                elif version == PRIVATE_UNADOPTED_SETTLEMENT_VERSION:
                    with _retained_private_journal(custody.journal) as journal:
                        receipt, sha = _unadopted_readback(source, custody, reader, journal, worker_grant)
                    result = _settlement_result(receipt, sha, replayed=True)
                elif version == PRIVATE_SEND_FENCE_VERSION:
                    launch, cause, journal = _prepare_unadopted_writer(source, custody, reader, stack, worker_grant, cold)
                else:
                    raise Refused(SETTLEMENT_HELD)
            custody.verify(revision)
            if version in (PRIVATE_ENDED_SETTLEMENT_VERSION, PRIVATE_UNADOPTED_SETTLEMENT_VERSION):
                if expected_run_id is not None and result["run_id"] != expected_run_id:
                    raise Refused(SETTLEMENT_HELD)
                return result
            if version == PRIVATE_SEND_FENCE_VERSION:
                receipt, sha = _write_unadopted_settlement(source, custody, launch, journal, worker_grant, cause, revision, mark_committed,
                                                          expected_run_id=expected_run_id)
                expected_version = PRIVATE_UNADOPTED_SETTLEMENT_VERSION
            else:
                receipt, sha = _write_ended_settlement(custody, launch, cause, revision, mark_committed)
                expected_version = PRIVATE_ENDED_SETTLEMENT_VERSION
            custody.verify(committed_revision)
            with _read_image(owner, fd, marker, allow_ended=True, allow_unadopted=True) as (reader, settled_version):
                if settled_version != expected_version:
                    raise Refused(SETTLEMENT_HELD)
                if settled_version == PRIVATE_UNADOPTED_SETTLEMENT_VERSION:
                    checked = _unadopted_readback(source, custody, reader, journal, worker_grant)
                    if checked != (receipt, sha):
                        raise Refused(SETTLEMENT_HELD)
                    result = _settlement_result(*checked, replayed=True)
                else:
                    result = _historical_readback(source, custody, reader, settled_version, worker_grant)
            custody.verify(committed_revision)
            if result != _settlement_result(receipt, sha, replayed=True):
                raise Refused(SETTLEMENT_HELD)
            return _settlement_result(receipt, sha, replayed=False)
    except Exception as exc:
        if committed or getattr(exc, "code", None) == COMMIT_UNKNOWN:
            return {"status": "SETTLEMENT_REQUIRED", "reason": COMMIT_UNKNOWN}
        if isinstance(exc, (OSError, sqlite3.Error, KeyError, TypeError, ValueError, OverflowError, RuntimeError,
                            subprocess.SubprocessError, yaml.YAMLError)):
            return {"status": "SETTLEMENT_REQUIRED", "reason": SETTLEMENT_HELD}
        raise


def settle_private_native(root, source, envelope, worker_grant):
    """Settle a signed adopted intake once. The durable replay performs no HTTP observation."""
    from .private_native_dispatch import _reserve_quiescent_provider
    from .private_prepared_launch import (COMMIT_UNKNOWN, _QUEUE_CUSTODY, _QUEUE_NAME, _QUEUE_PENDING, _private_entry,
                                           _private_terminal_scope, _read_send_projection, _retained_private_terminal)
    from .private_prepared_launch import datetime as authority_clock
    from .product_job import _job_id

    observing = committed = False
    try:
        with _private_terminal_scope(root, source, envelope, worker_grant) as (owner, fd, marker, snapshot, journal):
            job = _job_id(f"{owner.evidence.order_id}-a1")
            owner.clear_cold_queue_rollback(fd, marker, settling=True)
            with _read_image(owner, fd, marker) as (reader, version):
                if version == PRIVATE_SETTLEMENT_VERSION:
                    observing = True
                    stored = _read_settlement(reader, job)
                    projection = _read_send_projection(owner, fd, marker, reader, settlement=stored)

                    def verify_replayed():
                        current = _read_settlement(reader, job)
                        if current != stored:
                            raise Refused(SETTLEMENT_HELD)
                        interval = owner.recheck()
                        _check_bound_settlement(owner, projection, current[0], *interval)
                        return interval

                    with _retained_private_terminal(source, owner, fd, snapshot, journal, projection, verify_replayed,
                                                    replay=stored[0]["terminal_proof"]):
                        return _settlement_result(*stored, replayed=True)

            receipt = sha = None

            def verify_writer():
                if receipt is None:
                    current = _read_send_projection(owner, fd, marker, c, allow_adopted=True)
                else:
                    stored = _read_settlement(c, job)
                    if stored != (receipt, sha):
                        raise Refused(SETTLEMENT_HELD)
                    current = _read_send_projection(owner, fd, marker, c, settlement=stored)
                if (current.adoption, current.receipt, current.binding) != (projection.adoption, projection.receipt, projection.binding):
                    raise Refused(SETTLEMENT_HELD)
                interval = owner.recheck()
                if receipt is not None:
                    _check_bound_settlement(owner, projection, receipt, *interval)
                return interval

            def verify_before_commit(_):
                verify_provider()
                verify()

            def authorize_commit():
                verify(custody=False)

            with ExitStack() as stack:
                with owner._existing_transaction(fd, marker, adopting=True, settling=True,
                                                 before_commit=verify_before_commit, authorize_commit=authorize_commit) as (store, c, _):
                    projection = _read_send_projection(owner, fd, marker, c, allow_adopted=True)
                    if projection.adoption is None:
                        raise Refused(SETTLEMENT_HELD)
                    projection.check_interval(*owner.recheck(), require_live=False)
                    observing = True
                    provider, verify_provider = _reserve_quiescent_provider(stack, owner.evidence)
                    proof, verify = stack.enter_context(_retained_private_terminal(
                        source, owner, fd, snapshot, journal, projection, verify_writer, writer=True,
                    ))
                    proof_document = json.loads(canonical(asdict(proof)))
                    _check_terminal_proof(proof_document)
                    receipt, execution = _new_settlement(c, projection, proof_document, provider, authority_clock.now(UTC).isoformat())
                    sha = digest(receipt)
                    owner._check_existing(fd, marker, 1, check_authority=False)
                    owner._sidecars(_QUEUE_NAME)
                    if _private_entry(owner.directory, _QUEUE_PENDING) is not None:
                        raise Refused(_QUEUE_CUSTODY)
                    store._migrate_private_settlement_in(c)
                    _commit_projection(store, c, receipt, execution)
                committed = True

            with _read_image(owner, fd, marker) as (reader, version):
                if version != PRIVATE_SETTLEMENT_VERSION or _read_settlement(reader, job) != (receipt, sha):
                    raise Refused(SETTLEMENT_HELD)
                current = _read_send_projection(owner, fd, marker, reader, settlement=(receipt, sha))

                def verify_committed():
                    interval = owner.recheck()
                    _check_bound_settlement(owner, current, receipt, *interval)
                    return interval

                with _retained_private_terminal(source, owner, fd, snapshot, journal, current, verify_committed,
                                                replay=receipt["terminal_proof"]):
                    pass
            return _settlement_result(receipt, sha, replayed=False)
    except (Refused, QueueError) as exc:
        if committed or observing:
            return {"status": "SETTLEMENT_REQUIRED", "reason": COMMIT_UNKNOWN if committed else exc.code}
        raise
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError) as exc:
        if committed or observing:
            return {"status": "SETTLEMENT_REQUIRED", "reason": COMMIT_UNKNOWN if committed else SETTLEMENT_HELD}
        raise Refused(SETTLEMENT_HELD) from exc
