"""Durable, signed reservations for the private SWE.3 preflight worker."""

from __future__ import annotations

import os
import re
from subprocess import TimeoutExpired
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from ..afo import authz, policy as afo_policy
from ..afo.durable import Refused, strict_json
from ..afo.operations import Intent
from ..common import canonical_json, sha256_bytes
from . import heterogeneous_preflight as worker, provider_process, swe3_preflight_deadline as deadline, swe3_preflight_progress as progress

MANIFEST_SCHEMA = "forge-c/swe3-preflight-cohort-manifest/1"
MANAGED_MANIFEST_SCHEMA = "forge-c/swe3-preflight-cohort-manifest/2"
ABSOLUTE_MANIFEST_SCHEMA = "forge-c/swe3-preflight-cohort-manifest/3"
SERVICE_MANIFEST_SCHEMAS = {MANAGED_MANIFEST_SCHEMA, ABSOLUTE_MANIFEST_SCHEMA}
MARKER_SCHEMA = "forge-c/swe3-preflight-cohort-marker/1"
STATE_SCHEMA = "forge-c/swe3-preflight-cohort/1"
INTENT_SCHEMA = "forge-c/swe3-preflight-launch-intent/1"
ABSOLUTE_INTENT_SCHEMA = "forge-c/swe3-preflight-launch-intent/2"
CLOCK_FIELDS = ("reserved_boot_id", "reserved_boottime_ns", "reserved_time_namespace")
BOOTSTRAP = ".managed-cohort-bootstrap.json"
MARKER = "managed-cohort.json"
STATE = "managed-cohort-state.json"
MARKER_STAGE = ".managed-cohort-marker.stage"
STATE_STAGE = ".managed-cohort-state.stage"
SERVICE_RECORDS = {"managed-launch.json", "managed-worker.json", "managed-invocation.json",
                   "managed-stop-request.json", "managed-stopped.json"}
SERVICE_STAGES = {f".{name}.stage" for name in SERVICE_RECORDS}
SERVICE_RECORD_LIMIT = 16384
LIMITS = {"attempts", "elapsed_ms", "checks", "bytes"}
MANIFEST_FIELDS = {"schema", "order_sha256", "work_order", "input_receipt", "detail", "output", "afo_policy_sha256",
                   "worker_policy_sha256", "operations_epoch", "expires_epoch_ms", "stop_grace_ms", "limits"}
MAX_RECORD = 65536


@dataclass(frozen=True)
class CohortAuthority:
    effective: afo_policy.Effective
    directory: Path
    policy_path: Path
    grant_id: str


def _read(fd, name, *, optional=False):
    try:
        record = progress._open_file(fd, name, single_link=True)
    except FileNotFoundError:
        if optional:
            return None
        raise
    with os.fdopen(record, "rb") as handle:
        raw = handle.read(MAX_RECORD + 1)
        info = os.fstat(handle.fileno())
    if len(raw) > MAX_RECORD:
        raise Refused("PREFLIGHT_COHORT_CONTROL_TOO_LARGE", name)
    return (info.st_dev, info.st_ino), raw


def _encode(body):
    return canonical_json({**body, "sha256": worker.identity(body)}) + b"\n"


def _positive(value):
    return type(value) is int and value > 0


def _grant_times(grant):
    start = datetime.fromisoformat(grant["issued_utc"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(grant["expires_utc"].replace("Z", "+00:00"))
    return start, end


def _authorization(fd, authority, root, order, output, detail):
    ref = authority.grant_id
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", ref):
        raise Refused("PREFLIGHT_COHORT_AUTHORITY_INVALID")
    if authority.directory != root / "authority" or authority.policy_path.parent != authority.directory:
        raise Refused("PREFLIGHT_COHORT_AUTHORITY_INVALID")
    policy_name = authority.policy_path.name
    files = ("manifest.json", "worker.yaml", f"{ref}.json", f"{ref}.sig", "allowed-signers")
    if policy_name in (*files, "operations.json", "operations.lock", "revoked.txt"):
        raise Refused("PREFLIGHT_COHORT_AUTHORITY_INVALID")
    snapshot = {name: _read(fd, name) for name in (*files, policy_name)}
    snapshot["revoked.txt"] = _read(fd, "revoked.txt", optional=True)
    manifest = strict_json(snapshot["manifest.json"][1], MAX_RECORD)
    grant = strict_json(snapshot[f"{ref}.json"][1], MAX_RECORD)
    if not isinstance(manifest, dict) or manifest.get("schema") not in {MANIFEST_SCHEMA, *SERVICE_MANIFEST_SCHEMAS}:
        raise Refused("PREFLIGHT_COHORT_MANIFEST_INVALID")
    if manifest["schema"] in SERVICE_MANIFEST_SCHEMAS:
        resources = manifest.get("resources")
        if not isinstance(resources, dict) or resources.keys() != {"cpu_ids", "memory_max_mib"}:
            raise Refused("PREFLIGHT_COHORT_RESOURCES_INVALID")
        cpus = resources["cpu_ids"]
        if (not isinstance(cpus, list) or not 1 <= len(cpus) <= 16
                or any(type(cpu) is not int or cpu < 0 for cpu in cpus)
                or cpus != sorted(set(cpus)) or not _positive(resources["memory_max_mib"])):
            raise Refused("PREFLIGHT_COHORT_RESOURCES_INVALID")
        fields = MANIFEST_FIELDS | {"resources"}
    else:
        fields = MANIFEST_FIELDS
    if manifest.keys() != fields:
        raise Refused("PREFLIGHT_COHORT_MANIFEST_INVALID")
    limits = manifest["limits"]
    if (not isinstance(limits, dict) or limits.keys() != LIMITS or not all(_positive(value) for value in limits.values())
            or not all(_positive(manifest[key]) for key in ("operations_epoch", "expires_epoch_ms", "stop_grace_ms"))):
        raise Refused("PREFLIGHT_COHORT_LIMITS_INVALID")
    effective = authority.effective
    expected = {"detail": str(detail), "output": str(output), "order_sha256": order["order_sha256"],
                "work_order": order["work_order"], "input_receipt": order["input_receipt"],
                "afo_policy_sha256": effective.sha256, "worker_policy_sha256": sha256_bytes(snapshot["worker.yaml"][1])}
    if any(manifest[key] != value for key, value in expected.items()):
        raise Refused("PREFLIGHT_COHORT_MANIFEST_SCOPE_CHANGED")
    digest = worker.identity(manifest)
    scope = grant.get("scope") if isinstance(grant, dict) else None
    if (not isinstance(scope, dict) or grant.get("authorization_id") != ref or grant.get("signature_ref") != f"{ref}.sig"
            or scope.get("order_ids") != [order["work_order"]]
            or grant.get("signed_runbook_ref") != f"het-preflight:{digest}"):
        raise Refused("PREFLIGHT_COHORT_GRANT_SCOPE_CHANGED")
    now = datetime.now(UTC)
    with TemporaryDirectory(prefix="forge-preflight-authority-") as stage:
        stage = Path(stage)
        for name, checked in snapshot.items():
            if checked is not None:
                (stage / name).write_bytes(checked[1])
        signers = stage / "allowed-signers"
        observed = afo_policy.load(stage / policy_name, auth_base=stage, allowed_signers=signers, now=now)
        if (effective.mode not in ("PILOT", "ACTIVE") or effective.authorization_id != ref
                or (observed.mode, observed.sha256, observed.authorization_id) != (effective.mode, effective.sha256, ref)):
            raise Refused("PREFLIGHT_COHORT_AFO_POLICY_CHANGED")
        decision = authz.verify(grant, policy_sha256=effective.sha256, mode=effective.mode, action="het_preflight_check",
                                request={"order_id": order["work_order"]}, now=now, base=stage, allowed_signers=signers)
        if not decision.allow:
            raise Refused(decision.code)
    window = _grant_times(grant)
    if manifest["expires_epoch_ms"] > int(window[1].timestamp() * 1000):
        raise Refused("PREFLIGHT_COHORT_OUTLIVES_AUTHORITY")
    try:
        settings = worker.Policy.model_validate(yaml.safe_load(snapshot["worker.yaml"][1]))
    except (ValueError, yaml.YAMLError) as exc:
        raise Refused("PREFLIGHT_COHORT_WORKER_POLICY_INVALID", type(exc).__name__) from exc
    if not settings.enabled:
        raise Refused("PREFLIGHT_COHORT_POLICY_DISABLED")
    return manifest, digest, snapshot, settings, window


@dataclass(frozen=True)
class _AuthoritySession:
    native: progress.Progress
    fd: int
    output_fd: int
    authority_fd: int
    intent: Intent
    lock_identity: tuple[int, int]
    manifest: dict
    digest: str
    snapshot: dict
    settings: worker.Policy
    window: tuple[datetime, datetime]

    @contextmanager
    def locked(self):
        with self.native.lock(blocking=False, single_link=True):
            if any(_read(self.authority_fd, name, optional=name == "revoked.txt") != checked
                   for name, checked in self.snapshot.items()):
                raise Refused("PREFLIGHT_COHORT_AUTHORITY_CHANGED")
            intent_state = self.intent.read(dir_fd=self.authority_fd)
            if (intent_state["mode"], intent_state["epoch"]) != ("RUNNING", self.manifest["operations_epoch"]):
                raise Refused("PREFLIGHT_COHORT_OPERATIONS_FENCED")
            now = datetime.now(UTC)
            now_ms = int(now.timestamp() * 1000)
            delta = self.window[0] - datetime.fromtimestamp(0, UTC)
            issued_ms = (delta.days * 86400 + delta.seconds) * 1000 + (delta.microseconds + 999) // 1000
            if not self.window[0] <= now < self.window[1] or not issued_ms <= now_ms < self.manifest["expires_epoch_ms"]:
                raise Refused("PREFLIGHT_COHORT_EXPIRED")
            if os.listdir(self.output_fd):
                raise Refused("PREFLIGHT_COHORT_WORKER_OUTPUT_NOT_EMPTY")
            yield now_ms, issued_ms


@contextmanager
def _authorized(detail, output, authority, *, enrolling):
    try:
        if not re.fullmatch(fr"{worker.MANAGED_ROOT_PREFIX}[0-9a-f]{{32}}", output.parent.name):
            raise Refused("PREFLIGHT_COHORT_WORKER_ROOT_INVALID")
        parent = progress._common_parent(detail, output)
        if authority.directory != parent / "authority":
            raise Refused("PREFLIGHT_COHORT_AUTHORITY_INVALID")
        with progress._native(detail) as native, progress._directory(authority.directory) as authority_fd:
            progress._directory_identity(authority_fd)
            lock_identity, _ = _read(authority_fd, "operations.lock")
            manifest, digest, snapshot, settings, window = _authorization(authority_fd, authority, parent, native.order, output, detail)
            intent = Intent(authority.directory / "operations.json")
            with intent.lock(blocking=False, dir_fd=authority_fd, lock_identity=lock_identity), native.worker_output(output) as (fd, out):
                guard = worker.lease(output.parent / "worker.lock", dir_fd=fd) if enrolling else nullcontext(True)
                with guard as owned:
                    if not owned:
                        raise Refused("PREFLIGHT_COHORT_WORKER_BUSY")
                    yield _AuthoritySession(native, fd, out, authority_fd, intent, lock_identity,
                                            manifest, digest, snapshot, settings, window)
    except Refused:
        raise
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, TimeoutExpired) as exc:
        raise Refused("PREFLIGHT_COHORT_CUSTODY_INVALID", type(exc).__name__) from exc


def _inventory(fd, *, service=False):
    expected = {"worker.lock", "preflight", BOOTSTRAP, MARKER, STATE, MARKER_STAGE, STATE_STAGE}
    stages = {MARKER_STAGE, STATE_STAGE}
    if service:
        expected |= SERVICE_RECORDS | SERVICE_STAGES
        stages |= SERVICE_STAGES
    names = set(os.listdir(fd))
    if not {"worker.lock", "preflight"} <= names or names - expected:
        raise Refused("PREFLIGHT_COHORT_FOREIGN_FILES")
    _, lock = _read(fd, "worker.lock")
    if lock:
        raise Refused("PREFLIGHT_COHORT_WORKER_LOCK_INVALID")
    records = {name: _read(fd, name)[1] for name in names - {"worker.lock", "preflight"}}
    for staging in stages:
        if staging in records:
            os.unlink(staging, dir_fd=fd)
            os.fsync(fd)
            records.pop(staging)
    return records


def _sync(fd):
    try:
        os.fsync(fd)
    except OSError as exc:
        raise Refused("PREFLIGHT_COHORT_COMMIT_UNCERTAIN") from exc


def _write(fd, stage, target, raw):
    staged = progress._open_file(fd, stage, os.O_CREAT | os.O_EXCL | os.O_WRONLY, single_link=True)
    with os.fdopen(staged, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(stage, target, src_dir_fd=fd, dst_dir_fd=fd)
    _sync(fd)


def _initial(manifest, digest):
    marker = _encode({"schema": MARKER_SCHEMA, "cohort": digest, "order": manifest["order_sha256"]})
    state = {"schema": STATE_SCHEMA, "cohort": digest, "order": manifest["order_sha256"], "generation": 0,
             "attempts_reserved": 0, "elapsed_reserved_ms": 0, "checks_reserved": 0, "bytes_retained": 0, "open_attempt": None}
    return marker, state


def _launch(manifest, digest, lifetime, checks, now, clock=None):
    intent = {"schema": INTENT_SCHEMA, "cohort": digest, "order": manifest["order_sha256"], "ordinal": 1,
            "generation": 1, "operations_epoch": manifest["operations_epoch"], "deadline_epoch_ms": now + lifetime,
            "runtime_ms": lifetime - manifest["stop_grace_ms"], "stop_grace_ms": manifest["stop_grace_ms"],
            "checks": checks, "nonce": worker.identity([digest, 1]), "unit": f"forge-swe3-preflight-{digest}-1.service"}
    if manifest["schema"] == ABSOLUTE_MANIFEST_SCHEMA:
        intent.update(clock, schema=ABSOLUTE_INTENT_SCHEMA)
    return intent


def _reservation_clock():
    time_namespace = deadline.namespace(os.getpid())
    wall, boot = deadline.clock_sample()
    return wall // 1_000_000, {"reserved_boot_id": provider_process.boot_id(), "reserved_boottime_ns": boot,
                              "reserved_time_namespace": time_namespace}


def _restore_clock(intent):
    boot_id, boot_time, namespace = (intent.get(key) for key in CLOCK_FIELDS)
    if (not isinstance(boot_id, str) or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", boot_id)
            or not _positive(boot_time)
            or not isinstance(namespace, list) or len(namespace) != 2 or not all(_positive(value) for value in namespace)):
        raise Refused("PREFLIGHT_COHORT_CLOCK_INVALID")
    return dict(zip(CLOCK_FIELDS, (boot_id, boot_time, namespace), strict=True))


def _reserved(initial, intent):
    return {**initial, "generation": 1, "attempts_reserved": 1, "elapsed_reserved_ms": intent["runtime_ms"] + intent["stop_grace_ms"],
            "checks_reserved": intent["checks"], "open_attempt": intent}


def _existing(records, marker, initial, manifest, settings, *, now, issued):
    controls = records.keys() - {MARKER, STATE}
    if (not {MARKER, STATE} <= records.keys() or records[MARKER] != marker
            or controls and (manifest["schema"] not in SERVICE_MANIFEST_SCHEMAS or controls - SERVICE_RECORDS)):
        raise Refused("PREFLIGHT_COHORT_STATE_INVALID")
    raw = records[STATE]
    zero = _encode(initial)
    limit_bytes = manifest["limits"]["bytes"]
    if sum(map(len, records.values())) > limit_bytes:
        raise Refused("PREFLIGHT_COHORT_STATE_INVALID")
    if raw == zero:
        if controls:
            raise Refused("PREFLIGHT_COHORT_STATE_INVALID")
        return None
    if len(marker) + len(zero) + len(raw) > limit_bytes:
        raise Refused("PREFLIGHT_COHORT_STATE_INVALID")
    state = strict_json(raw, MAX_RECORD)
    intent = state.get("open_attempt") if isinstance(state, dict) else None
    if not isinstance(intent, dict) or not all(_positive(intent.get(key)) for key in ("runtime_ms", "stop_grace_ms", "deadline_epoch_ms", "checks")):
        raise Refused("PREFLIGHT_COHORT_STATE_INVALID")
    elapsed = intent["runtime_ms"] + intent["stop_grace_ms"]
    deadline = intent["deadline_epoch_ms"]
    start = deadline - elapsed
    clock = _restore_clock(intent) if manifest["schema"] == ABSOLUTE_MANIFEST_SCHEMA else None
    expected = _launch(manifest, initial["cohort"], elapsed, intent["checks"], start, clock)
    if (intent["checks"] != min(settings.checks_per_cycle, manifest["limits"]["checks"])
            or elapsed > min(settings.deadline_seconds * 1000, manifest["limits"]["elapsed_ms"])
            or not issued <= start <= now or deadline > manifest["expires_epoch_ms"]
            or raw != _encode(_reserved(initial, expected))):
        raise Refused("PREFLIGHT_COHORT_STATE_INVALID")
    return expected


def enroll_cohort(detail, output, authority):
    with _authorized(detail, output, authority, enrolling=True) as session, session.locked() as (now, issued):
        fd, manifest, digest, settings = session.fd, session.manifest, session.digest, session.settings
        marker, initial = _initial(manifest, digest)
        zero = _encode(initial)
        records = _inventory(fd, service=manifest["schema"] in SERVICE_MANIFEST_SCHEMAS)
        if MARKER in records:
            _existing(records, marker, initial, manifest, settings, now=now, issued=issued)
            _sync(fd)
            return {"status": "EXISTING", "cohort": digest}
        if (records and records.get(BOOTSTRAP) != marker) or records.get(STATE, zero) != zero:
            raise Refused("PREFLIGHT_COHORT_BOOTSTRAP_INVALID")
        if len(marker) + len(zero) > manifest["limits"]["bytes"]:
            raise Refused("PREFLIGHT_COHORT_STORAGE_EXHAUSTED")
        if BOOTSTRAP not in records:
            _write(fd, MARKER_STAGE, BOOTSTRAP, marker)
        if STATE not in records:
            _write(fd, STATE_STAGE, STATE, zero)
        os.replace(BOOTSTRAP, MARKER, src_dir_fd=fd, dst_dir_fd=fd)
        _sync(fd)
        return {"status": "ENROLLED", "cohort": digest}


def reserve_attempt(detail, output, authority, *, lifetime_ms):
    with _authorized(detail, output, authority, enrolling=False) as session, session.locked() as (now, issued):
        fd, manifest, digest, settings = session.fd, session.manifest, session.digest, session.settings
        marker, initial = _initial(manifest, digest)
        records = _inventory(fd, service=manifest["schema"] in SERVICE_MANIFEST_SCHEMAS)
        prior = _existing(records, marker, initial, manifest, settings, now=now, issued=issued)
        if prior is not None:
            if now >= prior["deadline_epoch_ms"]:
                raise Refused("PREFLIGHT_COHORT_OPEN_INTENT_EXPIRED")
            _sync(fd)
            return {"status": "EXISTING", "intent": prior}
        limits = manifest["limits"]
        clock = None
        if manifest["schema"] == ABSOLUTE_MANIFEST_SCHEMA:
            sampled, clock = _reservation_clock()
            if not now <= sampled <= now + deadline.DRIFT_NS // 1_000_000:
                raise Refused("PREFLIGHT_COHORT_CLOCK_CHANGED")
            now = sampled
        if (not _positive(lifetime_ms) or not manifest["stop_grace_ms"] < lifetime_ms
                <= min(settings.deadline_seconds * 1000, limits["elapsed_ms"], manifest["expires_epoch_ms"] - now)):
            raise Refused("PREFLIGHT_COHORT_LIFETIME_EXHAUSTED")
        intent = _launch(manifest, digest, lifetime_ms, min(settings.checks_per_cycle, limits["checks"]), now, clock)
        raw = _encode(_reserved(initial, intent))
        if len(marker) + len(records[STATE]) + len(raw) > limits["bytes"]:
            raise Refused("PREFLIGHT_COHORT_STORAGE_EXHAUSTED")
        _write(fd, STATE_STAGE, STATE, raw)
        return {"status": "RESERVED", "intent": intent}
