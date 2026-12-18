"""CRE D2 (CRE-T011..T015) — provably finite operational recovery. Deterministic, model-free, restart-safe.

* RetryAdmission: only TRANSIENT_DEPENDENCY faults of replayable operations are retried; attempts are counted in an
  append-only ledger (a restart cannot reset them); backoff = min(max, initial*2^(n-1)) with deterministic jitter.
* Breaker: per dependency CLOSED -> OPEN (threshold) -> HALF_OPEN (after cooldown, bounded probes) -> CLOSED|OPEN.
* ScopeLeases: one owner per scope (compare-and-set in one IMMEDIATE transaction; expired leases may be taken over).
* SideEffectJournal: replay classes; NON_REPLAYABLE actions are journaled PENDING before and DONE after; a PENDING
  entry found after a crash is never executed again -> REQUIRES_OFFLINE_ATTENTION (ADR-CRE-003).
* RecoveryController: explicit FSM with a transition table, per-scope retry/repair budgets and a hard transition cap,
  so every admitted incident reaches RECOVERED or REQUIRES_OFFLINE_ATTENTION in a bounded number of steps.
All decisions are CRE events (cre.retry_decided, cre.circuit_*, cre.recovery_*, cre.side_effect).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..common import canonical_json, sha256_bytes, utc_now
from . import events as E
from .policy import Policy
from .store import CREStore

if TYPE_CHECKING:
    from ..fabro.private_observation import ExpectedRun, ObservedRun, PrivateFabroInstance

REPLAY_CLASSES = ("REPLAY_SAFE", "REPLAY_WITH_IDEMPOTENCY_KEY", "COMPENSATABLE", "NON_REPLAYABLE")
TERMINAL = {"RECOVERED", "REQUIRES_OFFLINE_ATTENTION"}
TRANSITIONS: dict[str, set[str]] = {
    "DETECTED": {"CLASSIFIED", "REQUIRES_OFFLINE_ATTENTION"},
    "CLASSIFIED": {"RETRY_ELIGIBLE", "REPAIR_ELIGIBLE", "REQUIRES_OFFLINE_ATTENTION", "RECOVERED"},
    "RETRY_ELIGIBLE": {"RETRY_SCHEDULED", "EXHAUSTED", "RECOVERED"},
    "RETRY_SCHEDULED": {"CHECKING_HEALTH"},
    "REPAIR_ELIGIBLE": {"REPAIR_DISPATCHED", "EXHAUSTED", "RECOVERED"},
    "REPAIR_DISPATCHED": {"CHECKING_HEALTH", "REPAIR_ELIGIBLE"},
    "CHECKING_HEALTH": {"RECOVERED", "RETRY_ELIGIBLE", "REPAIR_ELIGIBLE", "EXHAUSTED"},
    "EXHAUSTED": {"REQUIRES_OFFLINE_ATTENTION"},
    "RECOVERED": set(),
    "REQUIRES_OFFLINE_ATTENTION": set(),
}
SIGNALS = ("fault", "healthy", "unhealthy", "dispatch_ok", "dispatch_failed", "rolled_back", "retry_due")


class RecoveryError(ValueError):
    pass


def _jitter(key: str, attempt: int, ratio: float) -> float:
    u = int(hashlib.sha256(f"{key}|{attempt}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF  # [0,1], reproducible
    return 1.0 + ratio * (2 * u - 1)


@dataclass(frozen=True)
class RetryDecision:
    allowed: bool
    attempt: int
    not_before_epoch: float
    reason: str


class RetryAdmission:
    def __init__(self, store: CREStore, policy: Policy):
        self.s, self.p = store, policy

    def attempts(self, op_key: str) -> int:
        with self.s.conn() as c:
            return int(c.execute("SELECT count(*) FROM cre_retry_attempts WHERE op_key=? AND outcome='ADMITTED'",
                                 (op_key,)).fetchone()[0])

    def backoff(self, op_key: str, attempt: int) -> float:
        r = self.p.data["recovery"]
        base = min(float(r["max_backoff_seconds"]), float(r["initial_backoff_seconds"]) * 2 ** max(0, attempt - 1))
        return round(base * _jitter(op_key, attempt, float(r["jitter_ratio"])), 3)

    def admit(self, op_key: str, *, failure_class: str, replay_class: str, op_class: str = "",
              dependency: str | None = None, breaker: Breaker | None = None, now: float | None = None,
              budget_tokens_left: int | None = None, budget_seconds_left: float | None = None) -> RetryDecision:
        now = time.time() if now is None else now
        r = self.p.data["recovery"]
        n = self.attempts(op_key)
        last = self._last_not_before(op_key)
        reason = ""
        if failure_class != "TRANSIENT_DEPENDENCY":
            reason = f"NOT_RETRYABLE_CLASS:{failure_class}"  # AT-004: deterministic failures are never blind-retried
        elif replay_class not in REPLAY_CLASSES:
            reason = f"UNKNOWN_REPLAY_CLASS:{replay_class}"
        elif replay_class in ("NON_REPLAYABLE", "COMPENSATABLE") or op_class in r["non_replayable_operation_classes"]:
            reason = f"NON_REPLAYABLE:{op_class or replay_class}"
        elif n >= int(r["max_transient_retries_per_operation"]):
            reason = f"RETRY_BUDGET_EXHAUSTED:{n}"
        elif budget_tokens_left is not None and budget_tokens_left <= 0:
            reason = "TOKEN_BUDGET_EXHAUSTED"
        elif budget_seconds_left is not None and budget_seconds_left <= 0:
            reason = "TIME_BUDGET_EXHAUSTED"
        elif dependency and breaker is not None and not breaker.allow(dependency, now):
            reason = f"CIRCUIT_OPEN:{dependency}"
        elif last and now < last:
            reason = f"BACKOFF_PENDING:{round(last - now, 3)}s"
        if reason:
            dec = RetryDecision(False, n, last or now, reason)
            self._log(op_key, n, now, last or now, "DENIED", reason)
            return dec
        nb = now + self.backoff(op_key, n + 1)
        self._log(op_key, n + 1, now, nb, "ADMITTED", f"backoff {round(nb - now, 3)}s")
        return RetryDecision(True, n + 1, nb, "ADMITTED")

    def _last_not_before(self, op_key: str) -> float:
        with self.s.conn() as c:
            row = c.execute("SELECT not_before_epoch FROM cre_retry_attempts WHERE op_key=? AND outcome='ADMITTED' "
                            "ORDER BY attempt DESC LIMIT 1", (op_key,)).fetchone()
        return float(row[0]) if row else 0.0

    def _log(self, op_key: str, attempt: int, now: float, nb: float, outcome: str, detail: str) -> None:
        if outcome == "ADMITTED":  # the ledger holds admitted attempts only (it is the restart-safe budget)
            with self.s.conn() as c:
                c.execute("INSERT INTO cre_retry_attempts(op_key,attempt,decided_at,not_before_epoch,outcome,detail) "
                          "VALUES (?,?,?,?,?,?)", (op_key, attempt, utc_now(), nb, outcome, detail[:200]))
        ev = E.build("cre.retry_decided", f"{op_key}|{outcome}|{attempt}|{detail}", {
            "op_key": op_key[:200], "attempt": attempt, "decision": outcome, "detail": detail[:200]},
            policy_sha256=self.p.sha256, correlation_id=op_key[:120])
        E.record(self.s, ev)


class Breaker:
    def __init__(self, store: CREStore, policy: Policy):
        self.s, self.p = store, policy
        r = policy.data["recovery"]
        self.threshold, self.cooldown = int(r["breaker_failure_threshold"]), float(r["breaker_cooldown_seconds"])
        self.probes = int(r["breaker_half_open_probes"])

    def state(self, dep: str) -> dict:
        with self.s.conn() as c:
            row = c.execute("SELECT * FROM cre_breakers WHERE dependency=?", (dep,)).fetchone()
        return dict(row) if row else {"dependency": dep, "state": "CLOSED", "failures": 0, "opened_at_epoch": None,
                                      "half_open_probes": 0}

    def _put(self, st: dict, to: str, reason: str) -> None:
        frm = self.state(st["dependency"])["state"]
        with self.s.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT INTO cre_breakers(dependency,state,failures,opened_at_epoch,half_open_probes,updated_at) "
                      "VALUES (?,?,?,?,?,?) ON CONFLICT(dependency) DO UPDATE SET state=excluded.state, "
                      "failures=excluded.failures, opened_at_epoch=excluded.opened_at_epoch, "
                      "half_open_probes=excluded.half_open_probes, updated_at=excluded.updated_at",
                      (st["dependency"], to, st["failures"], st["opened_at_epoch"], st["half_open_probes"], utc_now()))
            if frm != to:
                c.execute("INSERT INTO cre_breaker_history(dependency,from_state,to_state,at,reason) VALUES (?,?,?,?,?)",
                          (st["dependency"], frm, to, utc_now(), reason))
            c.execute("COMMIT")
        if frm != to:
            typ = {"OPEN": "cre.circuit_opened", "HALF_OPEN": "cre.circuit_half_open", "CLOSED": "cre.circuit_closed"}[to]
            with self.s.conn() as c:
                seq = c.execute("SELECT max(seq) FROM cre_breaker_history WHERE dependency=?",
                                (st["dependency"],)).fetchone()[0]
            E.record(self.s, E.build(typ, f"{st['dependency']}|{seq}", {"dependency": st["dependency"], "to": to,
                                                                        "reason": reason[:160]},
                                     policy_sha256=self.p.sha256, correlation_id=f"breaker:{st['dependency']}"))

    def allow(self, dep: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        st = self.state(dep)
        if st["state"] == "CLOSED":
            return True
        if st["state"] == "OPEN":
            if now - float(st["opened_at_epoch"] or 0) < self.cooldown:
                return False  # AT-009: no calls during cooldown
            st["half_open_probes"] = 0
            self._put(st, "HALF_OPEN", "cooldown elapsed")
            st = self.state(dep)
        if st["half_open_probes"] >= self.probes:
            return False
        st["half_open_probes"] += 1
        self._put(st, "HALF_OPEN", "probe admitted")
        return True

    def record_success(self, dep: str) -> None:
        st = self.state(dep)
        if st["state"] == "CLOSED" and not st["failures"]:
            return  # closure: a healthy observation of a healthy dependency changes nothing (no write)
        st.update(failures=0, opened_at_epoch=None, half_open_probes=0)
        self._put(st, "CLOSED", "success")

    def record_failure(self, dep: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        st = self.state(dep)
        st["failures"] = int(st["failures"]) + 1
        if st["state"] == "OPEN":
            self._put(st, "OPEN", "failure while open (cooldown not restarted)")
        elif st["state"] == "HALF_OPEN" or st["failures"] >= self.threshold:
            st.update(opened_at_epoch=now, half_open_probes=0)
            self._put(st, "OPEN", f"{st['failures']} consecutive failures")
        else:
            self._put(st, st["state"], "failure counted")


class ScopeLeases:
    def __init__(self, store: CREStore):
        self.s = store

    def acquire(self, scope: str, owner: str, ttl: float, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self.s.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT owner, expires_epoch FROM cre_scope_leases WHERE scope=?", (scope,)).fetchone()
            ok = row is None or row[0] == owner or float(row[1]) <= now
            if ok:
                c.execute("INSERT INTO cre_scope_leases VALUES (?,?,?) ON CONFLICT(scope) DO UPDATE SET "
                          "owner=excluded.owner, expires_epoch=excluded.expires_epoch", (scope, owner, now + ttl))
            c.execute("COMMIT")
        return ok

    def release(self, scope: str, owner: str) -> None:
        with self.s.conn() as c:
            c.execute("DELETE FROM cre_scope_leases WHERE scope=? AND owner=?", (scope, owner))


class DispatchAdmission:
    """CRE-T044 (CRE-FR-005): admission of 002 repair dispatch, durable across supervisor restarts.

    Keyed by the incident FINGERPRINT (a recurrence opens a new 002 incident with attempts=0; the CRE budget does
    not reset): at most `max_repair_attempts_per_incident` dispatches per fingerprint per RECURRENCE_WINDOW_S,
    at most `max_repairs_per_hour` factory-wide, and a deterministic jittered exponential backoff between attempts
    on the same fingerprint. Enforcing (PILOT/ACTIVE) ledger rows are `ADMITTED`; OBSERVE_ONLY records the same
    decisions as `SHADOW_ADMITTED` and never filters (002 behaviour unchanged).
    """

    RECURRENCE_WINDOW_S = 86400.0

    def __init__(self, store: CREStore, policy: Policy):
        self.s, self.p, self.r = store, policy, RetryAdmission(store, policy)
        self.enforce = policy.mode in ("PILOT", "ACTIVE")
        self.outcome = "ADMITTED" if self.enforce else "SHADOW_ADMITTED"

    def _rows(self, key: str | None, since: str = "") -> list[sqlite3.Row]:
        """Ledger rows of this mode: one fingerprint (key) or every repair dispatch (key None) decided >= since."""
        with self.s.conn() as c:
            if key is not None:
                return list(c.execute("SELECT * FROM cre_retry_attempts WHERE outcome=? AND op_key=? "
                                      "AND decided_at >= ? ORDER BY attempt", (self.outcome, key, since)))
            return list(c.execute("SELECT * FROM cre_retry_attempts WHERE outcome=? AND op_key LIKE "
                                  "'repair_dispatch:%' AND decided_at >= ? ORDER BY seq", (self.outcome, since)))

    clock = staticmethod(time.time)  # injectable for tests

    def admit(self, fingerprint: str, now: float | None = None) -> RetryDecision:
        now = self.clock() if now is None else now
        r = self.p.data["recovery"]
        key = f"repair_dispatch:{fingerprint}"
        mine = self._rows(key)
        since = _iso(now - self.RECURRENCE_WINDOW_S)
        recent = [x for x in mine if x["decided_at"] >= since]
        hour = self._rows(None, _iso(now - 3600))
        last_nb = float(mine[-1]["not_before_epoch"]) if mine else 0.0
        reason = ""
        if len(recent) >= int(r["max_repair_attempts_per_incident"]):
            reason = f"REPAIR_BUDGET_EXHAUSTED:{len(recent)}"
        elif len(hour) >= int(r["max_repairs_per_hour"]):
            reason = f"HOURLY_REPAIR_QUOTA:{len(hour)}"
        elif now < last_nb:
            reason = f"BACKOFF_PENDING:{round(last_nb - now, 3)}s"
        attempt = (int(mine[-1]["attempt"]) if mine else 0) + 1
        if reason:
            if self.enforce or not reason.startswith("BACKOFF_PENDING"):  # shadow: no per-poll backoff noise
                self._event(key, attempt - 1, f"{'' if self.enforce else 'SHADOW_'}DENIED", reason)
            return RetryDecision(False, attempt - 1, last_nb or now, reason)
        nb = now + self.r.backoff(key, len(recent) + 1)
        with self.s.conn() as c:
            c.execute("INSERT INTO cre_retry_attempts(op_key,attempt,decided_at,not_before_epoch,outcome,detail) "
                      "VALUES (?,?,?,?,?,?)", (key, attempt, _iso(now), nb, self.outcome,
                                               f"backoff {round(nb - now, 3)}s"))
        self._event(key, attempt, self.outcome, f"next not before +{round(nb - now, 3)}s")
        return RetryDecision(True, attempt, nb, self.outcome)

    def _event(self, key: str, attempt: int, decision: str, detail: str) -> None:
        E.record(self.s, E.build("cre.retry_decided", f"{key}|{decision}|{attempt}|{detail}", {
            "op_key": key[:200], "attempt": attempt, "decision": decision, "detail": detail[:200]},
            policy_sha256=self.p.sha256, correlation_id=key[:120]))


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


_PRIVATE_LAUNCH_PREFIX = "workorder_launch:private:"
_PRIVATE_LAUNCH_STATES = {"pending": "PENDING", "hint": "DONE", "failed": "FAILED",
                          "unknown": "REQUIRES_OFFLINE_ATTENTION", "confirmed": "DONE"}
_PRIVATE_LABEL = re.compile(r"[A-Za-z0-9._-]{1,128}")
_AUTHORITY_SCHEMA = "forge-c/private-launch-authority/1"
_AUTHORITY_FILES = {"policy", "signers", "grant", "signature", "revocations"}
_AUTHORITY_ARTIFACT_LIMIT = 64 * 1024
_AUTHORITY_LIMIT = 1024 * 1024
_PENDING_RECEIPT_LIMIT = _AUTHORITY_LIMIT + 256
_PRE_SEND_INVENTORY_LIMIT = 4096
_PRE_SEND_AUDIT_BYTES = 64 * 1024
_PRE_SEND_METADATA_BYTES = 512
_PREPARED_FIRST_ATTEMPT = re.compile(r"afo-[a-f0-9]{16}-a1")


def _authority_time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.isoformat(timespec="microseconds") != value or not value.endswith("+00:00"):
        raise ValueError("Noncanonical authority timestamp")
    return stamp


def _authority_hex(value, size=64):
    return isinstance(value, str) and len(value) == size and re.fullmatch(r"[a-f0-9]+", value) is not None


def _check_authority_grant(grant, files, sample):
    if (grant.keys() != {"ref", "policy_sha256", "issued_at", "expires_at", "files"}
            or not isinstance(grant["ref"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", grant["ref"])
            or not _authority_hex(grant["policy_sha256"]) or grant["files"].keys() != files
            or not _authority_time(grant["issued_at"]) <= sample < _authority_time(grant["expires_at"])):
        raise ValueError("Invalid authority grant")
    for name, artifact in grant["files"].items():
        if name == "revocations" and artifact is None:
            continue
        if artifact.keys() != {"sha256", "base64"} or not _authority_hex(artifact["sha256"]):
            raise ValueError("Invalid authority file descriptor")
        encoded = artifact["base64"]
        if not isinstance(encoded, str) or len(encoded) > ((_AUTHORITY_ARTIFACT_LIMIT + 2) // 3) * 4:
            raise ValueError("Authority file too large")
        raw = base64.b64decode(encoded, validate=True)
        if (len(raw) > _AUTHORITY_ARTIFACT_LIMIT or base64.b64encode(raw).decode("ascii") != encoded
                or sha256_bytes(raw) != artifact["sha256"]):
            raise ValueError("Invalid retained authority bytes")


def private_launch_authority_digest(authority):
    """Verify the bounded wire record before binding it to CRE launch history."""
    labels = ("order_id", "attempt_id", "job_id", "nonce")
    digests = ("manifest_sha256", "send_fence_sha256", "worker_marker_sha256")
    epochs = ("operations_epoch", "scheduler_epoch", "lease_epoch", "deadline_epoch_ms")
    clocks = ("monotonic_ns", "boottime_ns")
    identities = ("operations_lock_id", "worker_output_id")
    fields = (*labels, *digests, *epochs, *clocks, *identities, "schema", "source_revision", "verified_at", "boot_id",
              "product", "worker")
    try:
        if (not isinstance(authority, dict) or authority.keys() != set(fields) or authority["schema"] != _AUTHORITY_SCHEMA
                or not all(isinstance(authority[key], str) and _PRIVATE_LABEL.fullmatch(authority[key]) for key in (*labels, "boot_id"))
                or not all(_authority_hex(authority[key]) for key in digests)
                or not (_authority_hex(authority["source_revision"], 40) or _authority_hex(authority["source_revision"]))
                or not all(type(authority[key]) is int and authority[key] > 0 for key in epochs)
                or not all(type(authority[key]) is int and authority[key] >= 0 for key in clocks)):
            raise ValueError("Invalid authority witness")
        for key in identities:
            pair = authority[key]
            if not isinstance(pair, list) or len(pair) != 2 or not all(type(n) is int and n >= 0 for n in pair):
                raise ValueError("Invalid authority file identity")
        sample = _authority_time(authority["verified_at"])
        delta = sample - datetime(1970, 1, 1, tzinfo=UTC)
        sample_us = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
        if sample_us >= authority["deadline_epoch_ms"] * 1000:
            raise ValueError("Witness outside deadline")
        _check_authority_grant(authority["product"], _AUTHORITY_FILES, sample)
        _check_authority_grant(authority["worker"], _AUTHORITY_FILES | {"manifest", "worker_policy"}, sample)
        raw = canonical_json(authority)
        if len(raw) > _AUTHORITY_LIMIT:
            raise ValueError("Authority witness too large")
    except (AttributeError, TypeError, ValueError) as exc:
        raise RecoveryError("PRIVATE_LAUNCH_AUTHORITY_INVALID") from exc
    return sha256_bytes(raw)


@dataclass(frozen=True)
class PrivateLaunchPreparation:
    send_fence_sha256: str
    product_binding_id: tuple[int, int]
    product_binding_sha256: str
    authority_sha256: str | None = None

    def __post_init__(self):
        for value in (self.send_fence_sha256, self.product_binding_sha256):
            if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
                raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        identity = self.product_binding_id
        if not isinstance(identity, tuple) or len(identity) != 2 or any(type(n) is not int or n < 0 for n in identity):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        if self.authority_sha256 is not None and not _authority_hex(self.authority_sha256):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")


@dataclass(frozen=True)
class PrivateLaunchBinding:
    order_id: str
    manifest_sha256: str
    operations_epoch: int
    queue_id: tuple[int, int]
    journal_id: tuple[int, int]
    receipt_directory_id: tuple[int, int]
    expected: ExpectedRun
    instance: PrivateFabroInstance
    preparation: PrivateLaunchPreparation | None = None

    def __post_init__(self):
        from ..fabro.private_observation import ExpectedRun, PrivateFabroInstance

        if not isinstance(self.expected, ExpectedRun) or not isinstance(self.instance, PrivateFabroInstance):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        for value in (self.order_id, self.expected.attempt_id, self.expected.nonce, self.expected.job_id,
                      self.expected.work_order):
            if not isinstance(value, str) or not _PRIVATE_LABEL.fullmatch(value):
                raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        for value in (self.manifest_sha256, self.expected.graph_sha256):
            if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
                raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        if not isinstance(self.expected.workspace, str):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        path = Path(self.expected.workspace)
        if not path.is_absolute() or ".." in path.parts or str(path) != self.expected.workspace:
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        for ident in (self.queue_id, self.journal_id, self.receipt_directory_id):
            if not isinstance(ident, tuple) or len(ident) != 2 or any(type(n) is not int or n < 0 for n in ident):
                raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        if type(self.operations_epoch) is not int or self.operations_epoch < 1:
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        if self.preparation is not None and not isinstance(self.preparation, PrivateLaunchPreparation):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")

    @property
    def key(self) -> str:
        return f"{_PRIVATE_LAUNCH_PREFIX}{self.expected.attempt_id}:{self.expected.nonce}"

    def sha256(self) -> str:
        record = asdict(self)
        if self.preparation is None:
            del record["preparation"]
        elif self.preparation.authority_sha256 is None:
            del record["preparation"]["authority_sha256"]
        return sha256_bytes(canonical_json(record))


def _check_private_observation(binding: PrivateLaunchBinding, observed: ObservedRun) -> None:
    from ..fabro.private_observation import NATIVE_STATES, RUN_ID, ObservedRun

    expected = binding.expected
    labels = {"forge": expected.work_order, "afo_attempt": expected.attempt_id,
              "afo_agent": expected.job_id, "afo_nonce": expected.nonce}
    if (not isinstance(observed, ObservedRun) or observed.instance != binding.instance
            or observed.workspace != expected.workspace or observed.graph_sha256 != expected.graph_sha256
            or len(observed.labels) != len(labels) or dict(observed.labels) != labels
            or not isinstance(observed.run_id, str) or not RUN_ID.fullmatch(observed.run_id)
            or observed.native_state not in NATIVE_STATES):
        raise RecoveryError("PRIVATE_LAUNCH_OBSERVATION_MISMATCH")
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        namespace = os.readlink("/proc/self/ns/net")
        age = time.monotonic() - observed.observed_monotonic
        boot_age = time.clock_gettime(time.CLOCK_BOOTTIME) - observed.observed_boottime
    except (OSError, TypeError, ValueError) as exc:
        raise RecoveryError("PRIVATE_LAUNCH_OBSERVATION_STALE") from exc
    if (boot != observed.instance.boot_id or namespace != observed.instance.network_namespace
            or not 0 <= age <= 1 or not 0 <= boot_age <= 1):
        raise RecoveryError("PRIVATE_LAUNCH_OBSERVATION_STALE")


class SideEffectJournal:
    def __init__(self, store: CREStore, policy: Policy):
        self.s, self.p = store, policy

    def _last(self, key: str) -> dict | None:
        with self.s.conn() as c:
            row = c.execute("SELECT * FROM cre_side_effects WHERE idem_key=? ORDER BY seq DESC LIMIT 1", (key,)).fetchone()
        return dict(row) if row else None

    def _append(self, key: str, op_class: str, replay: str, status: str, receipt: Any = None) -> None:
        if key.startswith(_PRIVATE_LAUNCH_PREFIX):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_REQUIRED")
        with self.s.conn() as c:
            c.execute("INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
                      (key, op_class, replay, status, utc_now(), json.dumps(receipt)[:2000] if receipt is not None else None))
        E.record(self.s, E.build("cre.side_effect", f"{key}|{status}|{utc_now()}", {
            "op_class": op_class, "replay_class": replay, "state": status}, policy_sha256=self.p.sha256,
            correlation_id=key[:120]))

    def replay_class(self, op_class: str, declared: str) -> str:
        if op_class in self.p.data["recovery"]["non_replayable_operation_classes"]:
            return "NON_REPLAYABLE"  # the policy floor wins over any declaration
        if declared not in REPLAY_CLASSES:
            raise RecoveryError(f"UNKNOWN_REPLAY_CLASS:{declared}")
        return declared

    def decide(self, key: str, op_class: str, declared: str) -> tuple[str, str, dict | None]:
        """Pure decision from the journal: (EXECUTE | ALREADY_DONE | REQUIRES_OFFLINE_ATTENTION, replay class, last)."""
        if key.startswith(_PRIVATE_LAUNCH_PREFIX):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_REQUIRED")
        replay = self.replay_class(op_class, declared)
        last = self._last(key)
        if last and last["status"] == "DONE" and replay != "REPLAY_SAFE":
            return "ALREADY_DONE", replay, last
        # AT-011: a PENDING (crash) or FAILED (partial) outcome is unknown -> never replayed for these classes
        if last and last["status"] in ("PENDING", "FAILED") and replay in ("NON_REPLAYABLE", "COMPENSATABLE"):
            return "REQUIRES_OFFLINE_ATTENTION", replay, last
        if last and last["status"] == "REQUIRES_OFFLINE_ATTENTION":
            return "REQUIRES_OFFLINE_ATTENTION", replay, last
        return "EXECUTE", replay, last

    def execute(self, key: str, op_class: str, replay: str, fn: Callable[[str], Any]) -> Any:
        self._append(key, op_class, replay, "PENDING")
        try:
            receipt = fn(key)  # crash here => PENDING stays; the next call decides by replay class
        except Exception as exc:  # a raised error is a known (possibly partial) failure, recorded as such
            self._append(key, op_class, replay, "FAILED", {"error": f"{type(exc).__name__}: {str(exc)[:200]}"})
            raise
        self._append(key, op_class, replay, "DONE", receipt)
        return receipt

    def perform(self, key: str, op_class: str, declared: str, fn: Callable[[str], Any]) -> dict:
        decision, replay, last = self.decide(key, op_class, declared)
        if decision == "ALREADY_DONE":
            return {"executed": False, "status": "ALREADY_DONE", "receipt": json.loads(last["receipt"] or "null")}
        if decision == "REQUIRES_OFFLINE_ATTENTION":
            if last["status"] != "REQUIRES_OFFLINE_ATTENTION":
                self._append(key, op_class, replay, "REQUIRES_OFFLINE_ATTENTION")
            return {"executed": False, "status": "REQUIRES_OFFLINE_ATTENTION", "receipt": None}
        return {"executed": True, "status": "DONE", "receipt": self.execute(key, op_class, replay, fn)}

    def begin_private_launch(self, c, binding: PrivateLaunchBinding, check: Callable[[], None]) -> bool:
        """Return True only for the first committed intent of the bound attempt."""
        return self._write_private_launch(c, binding, check, "pending")

    @classmethod
    def begin_private_launch_in(cls, c, binding: PrivateLaunchBinding, check: Callable[[], None], cre_policy: Policy,
                                *, authority=None) -> bool:
        """Use a caller-verified existing connection, without constructing a Store."""
        return cls._write_private_launch_in(c, binding, check, "pending", cre_policy, authority=authority)

    @classmethod
    def verify_private_pending(cls, c, binding: PrivateLaunchBinding, cre_policy: Policy) -> None:
        if [receipt["kind"] for receipt in cls.private_confirmation_history(c, binding, cre_policy)] != ["pending"]:
            raise RecoveryError("PRIVATE_LAUNCH_PENDING_REQUIRED")

    @classmethod
    def _require_private_audit(cls, c, binding, binding_sha, cre_policy, kind, *, run_id=None, absent=False):
        event_id = E.event_id("cre.side_effect", f"{binding.key}|{kind}")
        row = c.execute("SELECT type,ts_utc,record FROM cre_events WHERE event_id=?", (event_id,)).fetchone()
        if absent and row is None:
            return
        if absent:
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")
        if row is None or row[0] != "cre.side_effect" or not isinstance(row[1], str):
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")
        try:
            expected = cls._private_event(binding, binding_sha, cre_policy, kind, timestamp=row[1], run_id=run_id)
        except ValueError as exc:
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT") from exc
        if canonical_json(expected).decode() != row[2]:
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")

    def note_private_launch(self, c, binding: PrivateLaunchBinding, check: Callable[[], None],
                            status: str, run_id: str | None = None) -> bool:
        from ..fabro.private_observation import RUN_ID

        kind = {"DONE": "hint", "FAILED": "failed", "REQUIRES_OFFLINE_ATTENTION": "unknown"}.get(status)
        if kind is None or (kind == "hint" and (not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id))
                            or kind != "hint" and run_id is not None):
            raise RecoveryError("PRIVATE_LAUNCH_NOTE_INVALID")
        return self._write_private_launch(c, binding, check, kind, run_id)

    def confirm_private_launch(self, c, binding: PrivateLaunchBinding, check: Callable[[], None],
                               observed: ObservedRun) -> bool:
        _check_private_observation(binding, observed)
        return self._write_private_launch(c, binding, check, "confirmed", observed.run_id, observed)

    @classmethod
    def confirm_private_launch_in(cls, c, binding, check, cre_policy, observed):
        """Confirm through the existing pinned CRE connection with an exact native audit."""
        _check_private_observation(binding, observed)
        return cls._write_private_launch_in(c, binding, check, "confirmed", cre_policy,
                                            observed.run_id, observed, native_audit=True)

    @classmethod
    def private_confirmation_history(cls, c, binding, cre_policy):
        binding_sha = binding.sha256()
        history = cls._private_history(c, binding, binding_sha)
        if not history:
            raise RecoveryError("PRIVATE_LAUNCH_PENDING_REQUIRED")
        receipts = {receipt["kind"]: receipt for receipt in history}
        keys = {E.event_id("cre.side_effect", f"{binding.key}|{kind}") for kind in receipts}
        if cls._private_attempt_audit_ids(c, binding.expected.attempt_id, len(keys) + 1) != keys:
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")
        for kind in _PRIVATE_LAUNCH_STATES:
            receipt = receipts.get(kind)
            run_id = receipt["run_id"] if receipt is not None and kind == "confirmed" else None
            cls._require_private_audit(c, binding, binding_sha, cre_policy, kind,
                                       run_id=run_id, absent=receipt is None)
        return history

    @staticmethod
    def _private_attempt_audit_ids(c, attempt_id, limit):
        prefix = E.redact_text(f"{_PRIVATE_LAUNCH_PREFIX}{attempt_id}:")[0][:120]
        found = c.execute(
            "SELECT event_id FROM cre_events WHERE CASE WHEN json_valid(record) THEN "
            "(type='cre.side_effect' OR json_extract(record,'$.type')='cre.side_effect') "
            "AND substr(json_extract(record,'$.correlation_id'),1,length(?))=? END LIMIT ?",
            (prefix, prefix, limit),
        ).fetchall()
        return {row[0] for row in found}

    @classmethod
    def verify_private_launch_audit_absent(cls, c, attempt_id, nonce):
        key = f"{_PRIVATE_LAUNCH_PREFIX}{attempt_id}:{nonce}"
        if cls._private_attempt_audit_ids(c, attempt_id, 1) or any(c.execute(
            "SELECT 1 FROM cre_events WHERE event_id=?", (E.event_id("cre.side_effect", f"{key}|{kind}"),),
        ).fetchone() for kind in _PRIVATE_LAUNCH_STATES):
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")

    @classmethod
    def verify_private_pre_send_absent(cls, c, attempt_id, nonce=None):
        """Prove absence for a prepared first attempt in the caller's retained CRE snapshot."""
        cls._scan_prepared_history(c, attempt_id, nonce, retained=False)

    @classmethod
    def verify_private_retained_history(cls, c, binding, cre_policy):
        """Verify bounded evidence for an existing witnessed prepared native run."""
        if (binding.preparation is None or binding.preparation.authority_sha256 is None
                or not isinstance(binding.expected.nonce, str)):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        receipts, audit_ids = cls._scan_prepared_history(c, binding.expected.attempt_id,
                                                        binding.expected.nonce, retained=True)
        history = cls.private_confirmation_history(c, binding, cre_policy)
        expected = {E.event_id("cre.side_effect", f"{binding.key}|{row['kind']}") for row in history}
        if receipts != history or audit_ids != expected:
            raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT")
        return history

    @classmethod
    def _scan_prepared_history(cls, c, attempt_id, nonce, *, retained):
        if (not c.in_transaction or not isinstance(attempt_id, str) or not _PREPARED_FIRST_ATTEMPT.fullmatch(attempt_id)
                or (nonce is not None and (not isinstance(nonce, str) or not re.fullmatch(r"[a-f0-9]{32}", nonce)))):
            raise RecoveryError("PRIVATE_LAUNCH_BINDING_INVALID")
        prefix = f"{_PRIVATE_LAUNCH_PREFIX}{attempt_id}:"
        key = prefix if nonce is None else prefix + nonce
        if E.redact_text(key)[0][:120] != key:
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")
        known_ids = set() if nonce is None else {
            E.event_id("cre.side_effect", f"{key}|{kind}") for kind in _PRIVATE_LAUNCH_STATES
        }
        receipts, audit_ids = [], set()
        effects = c.execute(
            "SELECT CASE WHEN length(CAST(idem_key AS BLOB)) <= ?1 THEN idem_key END,"
            " CASE WHEN length(CAST(op_class AS BLOB)) <= ?1 THEN op_class END,"
            " CASE WHEN length(CAST(replay_class AS BLOB)) <= ?1 THEN replay_class END,"
            " CASE WHEN length(CAST(status AS BLOB)) <= ?1 THEN status END,"
            " CASE WHEN length(CAST(receipt AS BLOB)) <= ?2 THEN receipt END,"
            " receipt IS NOT NULL AND length(CAST(receipt AS BLOB)) > ?2"
            " FROM cre_side_effects ORDER BY seq LIMIT ?3",
            (_PRE_SEND_METADATA_BYTES, _PENDING_RECEIPT_LIMIT, _PRE_SEND_INVENTORY_LIMIT + 1),
        )
        for index, row in enumerate(effects):
            if index == _PRE_SEND_INVENTORY_LIMIT:
                raise RecoveryError("PRIVATE_LAUNCH_INVENTORY_LIMIT")
            row_key, operation, replay, status, raw, receipt_too_large = row
            matched = retained and nonce is not None and row_key == key
            if (receipt_too_large or not all(isinstance(value, str) and value for value in (row_key, operation, replay, status))
                    or (row_key.startswith(prefix) and not matched)):
                raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT")
            if row_key.startswith(_PRIVATE_LAUNCH_PREFIX):
                cls._check_unrelated_private_effect(row_key, operation, replay, status, raw)
            if matched:
                # The producer permits at most three original receipts.
                if len(receipts) == 3:
                    raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT")
                receipts.append(cls._decode_private_receipt(raw))
        audits = c.execute(
            "SELECT CASE WHEN length(CAST(event_id AS BLOB)) <= ?1 THEN event_id END,"
            " CASE WHEN length(CAST(type AS BLOB)) <= ?1 THEN type END,"
            " CASE WHEN length(CAST(ts_utc AS BLOB)) <= ?1 THEN ts_utc END,"
            " CASE WHEN length(CAST(record AS BLOB)) <= ?2 THEN record END"
            " FROM cre_events ORDER BY seq LIMIT ?3",
            (_PRE_SEND_METADATA_BYTES, _PRE_SEND_AUDIT_BYTES, _PRE_SEND_INVENTORY_LIMIT + 1),
        )
        for index, row in enumerate(audits):
            if index == _PRE_SEND_INVENTORY_LIMIT:
                raise RecoveryError("PRIVATE_LAUNCH_INVENTORY_LIMIT")
            if cls._check_pre_send_audit(row, prefix, known_ids, retained_key=key if retained else None):
                if row[0] in audit_ids:
                    raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")
                audit_ids.add(row[0])
        return receipts, audit_ids

    @staticmethod
    def _private_key_shape(key):
        if not isinstance(key, str) or not key.startswith(_PRIVATE_LAUNCH_PREFIX):
            return False
        attempt, separator, nonce = key[len(_PRIVATE_LAUNCH_PREFIX):].partition(":")
        return bool(separator and _PRIVATE_LABEL.fullmatch(attempt) and _PRIVATE_LABEL.fullmatch(nonce))

    @classmethod
    def _check_unrelated_private_effect(cls, key, operation, replay, status, raw):
        from ..fabro.private_observation import RUN_ID

        try:
            value = cls._decode_private_receipt(raw)
            kind = value["kind"]
            fields = {"kind", "binding_sha256"}
            if kind in ("hint", "confirmed"):
                fields.add("run_id")
                if not isinstance(value.get("run_id"), str) or not RUN_ID.fullmatch(value["run_id"]):
                    raise ValueError("Invalid run ID")
            if kind == "pending" and "launch_authority" in value:
                fields.add("launch_authority")
                private_launch_authority_digest(value["launch_authority"])
            if (not cls._private_key_shape(key) or value.keys() != fields
                    or not isinstance(value["binding_sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", value["binding_sha256"])
                    or (operation, replay, status) != ("workorder_launch", "NON_REPLAYABLE", _PRIVATE_LAUNCH_STATES[kind])):
                raise ValueError("Incompatible private launch receipt")
        except (TypeError, ValueError, KeyError, RecursionError) as exc:
            raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT") from exc

    @classmethod
    def _check_pre_send_audit(cls, row, prefix, known_ids, *, retained_key=None):
        from ..afo.durable import strict_json

        event_id, event_type, stamp, raw = row
        matched = retained_key is not None and event_id in known_ids
        if event_id in known_ids and not matched:
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")
        try:
            event = strict_json(raw, _PRE_SEND_AUDIT_BYTES)
            if (not isinstance(event, dict) or canonical_json(event).decode() != raw
                    or (event["event_id"], event["type"], event["ts_utc"]) != (event_id, event_type, stamp)
                    or E.schema_errors(event)):
                raise ValueError("Incompatible CRE audit row")
            correlation = event["correlation_id"]
            if (correlation.startswith(prefix) and not matched) or (matched and correlation != retained_key):
                raise ValueError("Audit row belongs to the original attempt")
            payload = event["payload"]
            private = event_type == "cre.side_effect" and (
                correlation.startswith(_PRIVATE_LAUNCH_PREFIX) or "receipt_kind" in payload
            )
            if matched and not private:
                raise ValueError("Incompatible original launch audit")
            if private:
                kind = payload["receipt_kind"]
                fields = {"op_class", "replay_class", "state", "receipt_kind"}
                if kind == "confirmed" and "confirmation_receipt_sha256" in payload:
                    fields.add("confirmation_receipt_sha256")
                    confirmation = payload["confirmation_receipt_sha256"]
                    if not isinstance(confirmation, str) or not re.fullmatch(r"[a-f0-9]{64}", confirmation):
                        raise ValueError("Invalid native confirmation digest")
                if (not cls._private_key_shape(correlation)
                        or E.redact_text(correlation)[0][:120] != correlation
                        or event_id != E.event_id(event_type, f"{correlation}|{kind}")
                        or payload.keys() != fields
                        or (payload.get("op_class"), payload.get("replay_class"), payload.get("state"))
                        != ("workorder_launch", "NON_REPLAYABLE", _PRIVATE_LAUNCH_STATES[kind])
                        or (event["source_type"], event["data_status"]) != ("DETERMINISTIC_TOOL", "OBSERVED")
                        or not isinstance(event["evidence_sha256"], str)
                        or not re.fullmatch(r"[a-f0-9]{64}", event["evidence_sha256"])):
                    raise ValueError("Incompatible private launch audit")
        except (TypeError, ValueError, KeyError, RecursionError) as exc:
            raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT") from exc
        return matched

    @staticmethod
    def _decode_private_receipt(raw):
        from ..afo.durable import strict_json

        value = strict_json(raw, _PENDING_RECEIPT_LIMIT)
        if not isinstance(value, dict) or canonical_json(value).decode() != raw:
            raise ValueError("Incompatible receipt encoding")
        return value

    @classmethod
    def private_pending_authority(cls, c, binding):
        """Get a candidate witness. The caller must validate the full history on this connection."""
        row = c.execute(
            "SELECT CASE WHEN length(CAST(receipt AS BLOB)) <= ? THEN receipt END "
            "FROM cre_side_effects WHERE idem_key=? ORDER BY seq LIMIT 1",
            (_PENDING_RECEIPT_LIMIT, binding.key),
        ).fetchone()
        if not row:
            raise RecoveryError("PRIVATE_LAUNCH_PENDING_REQUIRED")
        try:
            pending = cls._decode_private_receipt(row[0])
            if pending.keys() != {"kind", "binding_sha256", "launch_authority"} or pending["kind"] != "pending":
                raise ValueError("Witnessed launch requires a witnessed pending receipt")
            witness = pending["launch_authority"]
            return witness, private_launch_authority_digest(witness)
        except (TypeError, ValueError, RecursionError) as exc:
            raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT") from exc

    @staticmethod
    def _private_history(c, binding, binding_sha):
        from ..fabro.private_observation import RUN_ID

        prefix = f"{_PRIVATE_LAUNCH_PREFIX}{binding.expected.attempt_id}:"
        other_nonce = c.execute(
            "SELECT 1 FROM cre_side_effects WHERE idem_key GLOB ? AND idem_key<>? LIMIT 1",
            (prefix + "*", binding.key),
        ).fetchone()
        if other_nonce:
            raise RecoveryError("PRIVATE_LAUNCH_NONCE_CONFLICT")
        rows = c.execute(
            "SELECT op_class,replay_class,status,CASE WHEN length(CAST(receipt AS BLOB)) <= ? THEN receipt END "
            "FROM cre_side_effects WHERE idem_key=? ORDER BY seq LIMIT 4",
            (_PENDING_RECEIPT_LIMIT, binding.key),
        ).fetchall()
        authority_sha = binding.preparation.authority_sha256 if binding.preparation else None
        history = []
        for op_class, replay, status, raw in rows:
            try:
                receipt = SideEffectJournal._decode_private_receipt(raw)
                kind = receipt["kind"]
                seen_id = receipt.get("run_id")
                keys = {"kind", "binding_sha256"}
                if kind in {"hint", "confirmed"}:
                    keys.add("run_id")
                    if not isinstance(seen_id, str) or not RUN_ID.fullmatch(seen_id):
                        raise ValueError("Invalid run ID")
                if kind == "pending" and authority_sha is not None:
                    keys.add("launch_authority")
                    if private_launch_authority_digest(receipt["launch_authority"]) != authority_sha:
                        raise ValueError("Witness digest mismatch")
                if (set(receipt) != keys or receipt["binding_sha256"] != binding_sha or op_class != "workorder_launch"
                        or replay != "NON_REPLAYABLE" or status != _PRIVATE_LAUNCH_STATES.get(kind)):
                    raise ValueError("Incompatible receipt")
            except (TypeError, ValueError, KeyError, RecursionError) as exc:
                raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT") from exc
            history.append(receipt)
        kinds = [row["kind"] for row in history]
        if kinds and (
            kinds[0] != "pending" or len(kinds) > 3 or "pending" in kinds[1:]
            or len(kinds) == 3 and (kinds[1] == "confirmed" or kinds[2] != "confirmed")
            or len(kinds) == 3 and kinds[1] == "hint" and history[1]["run_id"] != history[2]["run_id"]
        ):
            raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT")
        return history

    def _write_private_launch(self, c, binding, check, kind, run_id=None, observed=None) -> bool:
        return self._write_private_launch_in(c, binding, check, kind, self.p, run_id, observed)

    @staticmethod
    def _private_event(binding, binding_sha, cre_policy, kind, *, timestamp=None, run_id=None):
        payload = {
            "op_class": "workorder_launch", "replay_class": "NON_REPLAYABLE", "state": _PRIVATE_LAUNCH_STATES[kind],
            "receipt_kind": kind,
        }
        if run_id is not None:
            receipt = {"kind": kind, "binding_sha256": binding_sha, "run_id": run_id}
            payload["confirmation_receipt_sha256"] = sha256_bytes(canonical_json(receipt))
        return E.build("cre.side_effect", f"{binding.key}|{kind}", payload, policy_sha256=cre_policy.sha256,
                       correlation_id=binding.key, evidence_sha256=binding_sha, ts_utc=timestamp)

    @classmethod
    def _write_private_launch_in(cls, c, binding, check, kind, cre_policy, run_id=None, observed=None,
                                 *, native_audit=False, authority=None) -> bool:
        if c.in_transaction or c.isolation_level is not None or c.execute("PRAGMA synchronous").fetchone()[0] < 2:
            raise RecoveryError("PRIVATE_LAUNCH_CONNECTION_UNSAFE")
        binding_sha = binding.sha256()
        receipt = {"kind": kind, "binding_sha256": binding_sha}
        authority_sha = binding.preparation.authority_sha256 if binding.preparation else None
        if kind == "pending" and authority_sha is not None:
            if private_launch_authority_digest(authority) != authority_sha:
                raise RecoveryError("PRIVATE_LAUNCH_AUTHORITY_INVALID")
            receipt["launch_authority"] = authority
        elif authority is not None:
            raise RecoveryError("PRIVATE_LAUNCH_AUTHORITY_INVALID")
        if run_id is not None:
            receipt["run_id"] = run_id
        status = _PRIVATE_LAUNCH_STATES[kind]
        event = cls._private_event(binding, binding_sha, cre_policy, kind, run_id=run_id if native_audit else None)
        # Obtain the rollback database's exclusive lock before checking
        # the freshness of the observation that authorizes confirmation.
        c.execute("BEGIN EXCLUSIVE" if native_audit else "BEGIN IMMEDIATE")
        try:
            if check() is False:
                raise RecoveryError("PRIVATE_LAUNCH_OWNER_REFUSED")
            if observed is not None:
                _check_private_observation(binding, observed)
            history = (cls.private_confirmation_history(c, binding, cre_policy) if native_audit
                       else cls._private_history(c, binding, binding_sha))
            if kind == "pending":
                changed = not history
            elif not history:
                raise RecoveryError("PRIVATE_LAUNCH_PENDING_REQUIRED")
            elif history[-1] == receipt:
                changed = False
            elif history[-1]["kind"] == "confirmed" or (kind != "confirmed" and len(history) > 1):
                raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT")
            elif history[-1]["kind"] == "hint" and history[-1]["run_id"] != run_id:
                raise RecoveryError("PRIVATE_LAUNCH_HISTORY_CONFLICT")
            else:
                changed = True
            if changed:
                c.execute("INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
                          (binding.key, "workorder_launch", "NON_REPLAYABLE", status, utc_now(),
                           canonical_json(receipt).decode()))
                if not CREStore._insert_event(c, event):
                    raise RecoveryError("PRIVATE_LAUNCH_AUDIT_CONFLICT")
            if check() is False:
                raise RecoveryError("PRIVATE_LAUNCH_OWNER_REFUSED")
            if observed is not None:
                _check_private_observation(binding, observed)
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        return changed


class RecoveryController:
    """Per-scope FSM. step() is a pure decision on (state, signal, budgets) followed by a durable transition."""

    def __init__(self, store: CREStore, policy: Policy):
        self.s, self.p = store, policy
        r = policy.data["recovery"]
        self.max_retries = int(r["max_transient_retries_per_operation"])
        self.max_repairs = int(r["max_repair_attempts_per_incident"])
        self.max_transitions = 3 * (self.max_retries + self.max_repairs) + 8  # hard bound (finite even if misused)

    def get(self, scope: str) -> dict | None:
        with self.s.conn() as c:
            row = c.execute("SELECT * FROM cre_recovery WHERE scope=?", (scope,)).fetchone()
        return dict(row) if row else None

    def history(self, scope: str) -> list[dict]:
        with self.s.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM cre_recovery_history WHERE scope=? ORDER BY seq", (scope,))]

    def open(self, scope: str, failure_class: str, fingerprint: str | None = None) -> dict:
        with self.s.conn() as c:
            c.execute("INSERT OR IGNORE INTO cre_recovery(scope,fingerprint,failure_class,state,attempts,opened_at,"
                      "updated_at) VALUES (?,?,?,?,?,?,?)", (scope, fingerprint, failure_class, "DETECTED", 0, utc_now(),
                                                           utc_now()))
        return self.get(scope)  # type: ignore[return-value]

    def _move(self, rec: dict, to: str, reason: str, count: bool = False) -> dict:
        frm = rec["state"]
        if to not in TRANSITIONS[frm]:
            raise RecoveryError(f"INVALID_TRANSITION:{frm}->{to}")
        with self.s.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            cur = c.execute("SELECT state FROM cre_recovery WHERE scope=?", (rec["scope"],)).fetchone()[0]
            if cur != frm:  # another controller moved it: no lost update
                c.execute("ROLLBACK")
                raise RecoveryError(f"CONCURRENT_UPDATE:{rec['scope']}")
            c.execute("UPDATE cre_recovery SET state=?, attempts=attempts+?, updated_at=?, terminal_reason=? WHERE scope=?",
                      (to, 1 if count else 0, utc_now(), reason if to in TERMINAL else None, rec["scope"]))
            c.execute("INSERT INTO cre_recovery_history(scope,from_state,to_state,at,reason) VALUES (?,?,?,?,?)",
                      (rec["scope"], frm, to, utc_now(), reason[:200]))
            n = c.execute("SELECT count(*) FROM cre_recovery_history WHERE scope=?", (rec["scope"],)).fetchone()[0]
            c.execute("COMMIT")
        E.record(self.s, E.build("cre.recovery_terminal" if to in TERMINAL else "cre.recovery_transition",
                                 f"{rec['scope']}|{n}", {"from": frm, "to": to, "reason": reason[:160],
                                                         "failure_class": rec["failure_class"]},
                                 policy_sha256=self.p.sha256, correlation_id=rec["scope"][:120],
                                 fingerprint=rec.get("fingerprint")))
        return self.get(rec["scope"])  # type: ignore[return-value]

    def _counts(self, scope: str) -> tuple[int, int, int]:
        h = self.history(scope)
        return (sum(x["to_state"] == "RETRY_SCHEDULED" for x in h), sum(x["to_state"] == "REPAIR_DISPATCHED" for x in h),
                len(h))

    def step(self, scope: str, signal: str, *, repairable: bool = True) -> dict:
        if signal not in SIGNALS:
            raise RecoveryError(f"UNKNOWN_SIGNAL:{signal}")
        rec = self.get(scope)
        if rec is None:
            raise RecoveryError(f"UNKNOWN_SCOPE:{scope}")
        st = rec["state"]
        if st in TERMINAL:
            return rec  # terminal states are absorbing
        retries, repairs, n = self._counts(scope)
        if n >= self.max_transitions:  # safety net; the budgets below already bound every path
            for to in ("EXHAUSTED", "REQUIRES_OFFLINE_ATTENTION", "CHECKING_HEALTH"):
                if to in TRANSITIONS[st]:
                    return self._move(rec, to, f"TRANSITION_CAP:{n}")
        cls = rec["failure_class"]
        if st == "DETECTED":
            return self._move(rec, "CLASSIFIED", f"class {cls}")
        if st == "CLASSIFIED":
            if signal == "healthy":
                return self._move(rec, "RECOVERED", "healthy before any action")
            if cls == "TRANSIENT_DEPENDENCY":
                return self._move(rec, "RETRY_ELIGIBLE", "transient")
            if cls == "INFRASTRUCTURE" and repairable:
                return self._move(rec, "REPAIR_ELIGIBLE", "infrastructure")
            return self._move(rec, "REQUIRES_OFFLINE_ATTENTION", f"no automatic route for {cls}")
        if st == "RETRY_ELIGIBLE":
            if signal == "healthy":
                return self._move(rec, "RECOVERED", "healthy")
            if retries >= self.max_retries:
                return self._move(rec, "EXHAUSTED", f"retry budget {retries}/{self.max_retries}")
            return self._move(rec, "RETRY_SCHEDULED", f"retry {retries + 1}/{self.max_retries}", count=True)
        if st == "RETRY_SCHEDULED":
            return self._move(rec, "CHECKING_HEALTH", "retry executed")
        if st == "REPAIR_ELIGIBLE":
            if signal == "healthy":
                return self._move(rec, "RECOVERED", "healthy")
            if repairs >= self.max_repairs:
                return self._move(rec, "EXHAUSTED", f"repair budget {repairs}/{self.max_repairs}")
            return self._move(rec, "REPAIR_DISPATCHED", f"repair {repairs + 1}/{self.max_repairs}", count=True)
        if st == "REPAIR_DISPATCHED":
            if signal in ("dispatch_failed", "rolled_back"):
                return self._move(rec, "REPAIR_ELIGIBLE", signal)
            return self._move(rec, "CHECKING_HEALTH", "repair finished")
        if st == "CHECKING_HEALTH":
            if signal == "healthy":
                return self._move(rec, "RECOVERED", "health verified")
            if cls == "TRANSIENT_DEPENDENCY":
                return self._move(rec, "RETRY_ELIGIBLE", "still unhealthy") if retries < self.max_retries else \
                    self._move(rec, "EXHAUSTED", f"retry budget {retries}/{self.max_retries}")
            return self._move(rec, "REPAIR_ELIGIBLE", "still unhealthy") if repairs < self.max_repairs else \
                self._move(rec, "EXHAUSTED", f"repair budget {repairs}/{self.max_repairs}")
        if st == "EXHAUSTED":
            return self._move(rec, "REQUIRES_OFFLINE_ATTENTION", "budget exhausted")
        raise RecoveryError(f"UNHANDLED_STATE:{st}")  # pragma: no cover - table and code are kept in sync by tests

    def drive_to(self, scope: str, target: str, reason: str) -> dict:
        """Observe-only mirror of a terminal 002 incident: shortest valid path to RECOVERED/REQUIRES_OFFLINE_ATTENTION."""
        if target not in TERMINAL:
            raise RecoveryError(f"NOT_TERMINAL:{target}")
        for _ in range(4):
            rec = self.get(scope)
            if rec is None or rec["state"] in TERMINAL:
                return rec  # type: ignore[return-value]
            st = rec["state"]
            nxt = target if target in TRANSITIONS[st] else (
                "EXHAUSTED" if "EXHAUSTED" in TRANSITIONS[st] else "CLASSIFIED" if st == "DETECTED" else "CHECKING_HEALTH")
            self._move(rec, nxt, f"mirror 002: {reason}"[:200])
        return self.get(scope)  # type: ignore[return-value]
