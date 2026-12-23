"""Read-only validation of the signed private SWE.3 intake package."""

from __future__ import annotations

import base64
import errno
import fcntl
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import stat
import struct
import subprocess
import sys
import threading
import time
import tomllib
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from jsonschema import Draft202012Validator, FormatChecker

from ..common import REPO_ROOT, sha256_bytes, utc_now
from ..fabro.private_observation import PrivateFabroInstance, _directory
from ..fabro.runconfig import render_run_toml
from ..workflow.builder import binding_for
from . import authz, contracts, policy
from .durable import Refused, canonical, digest, strict_json
from .mission_ledger import MissionLedger, validate_limits
from .operations import Intent
from .private_pre_send_schema import VERSION as _PRE_SEND_CLOSED_VERSION
from .queue import (PRIVATE_ADOPTION_FIELDS, PRIVATE_ADOPTION_KIND, PRIVATE_ADOPTION_VERSION, PRIVATE_CLAIM_KIND,
                    PRIVATE_ENDED_SETTLEMENT_SCHEMA, PRIVATE_ENDED_SETTLEMENT_VERSION,
                    PRIVATE_SETTLEMENT_KIND, PRIVATE_SETTLEMENT_VERSION, PRIVATE_PRE_SEND_PREDECESSORS,
                    PRIVATE_UNADOPTED_SETTLEMENT_VERSION, PRIVATE_CANCEL_VERSION, PRIVATE_CANCEL_TERMINAL_VERSION,
                    PRIVATE_DISPATCH_INTENT_KIND as _DISPATCH_INTENT_KIND,
                    PRIVATE_INTAKE_OWNER, PRIVATE_INTAKE_SCOPE, PRIVATE_PREPARED_MANIFEST_V2, PRIVATE_QUEUE_FILENAME, PRIVATE_QUEUE_XATTR,
                    PRIVATE_SCHEDULER_SCOPE, PRIVATE_SEND_FENCE_PREFIX, PRIVATE_SEND_FENCE_VERSION,
                    QueueError, Store, order_id_for)

SCHEMA = REPO_ROOT / "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-prepared-launch.schema.json"
LIMIT = 64 * 1024
BAD_MANIFEST = "PRIVATE_PREPARED_MANIFEST_INVALID"
AUTHORITY_CHANGED = "PRIVATE_PREPARED_AUTHORITY_CHANGED"
INPUT_CHANGED = "PRIVATE_PREPARED_INPUT_CHANGED"
INSTANCE_CHANGED = "PRIVATE_PREPARED_INSTANCE_CHANGED"
EXPIRED = "PRIVATE_PREPARED_EXPIRED"
JOURNAL_UNVERIFIED = "PRIVATE_PREPARED_JOURNAL_UNVERIFIED"
LAUNCH_AUTHORITY_UNVERIFIED = "PRIVATE_LAUNCH_AUTHORITY_INVALID"
CRE_COMMIT_UNKNOWN = "PRIVATE_PREPARED_CRE_COMMIT_UNKNOWN"
ADOPTION_HELD = "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"
ADOPTION_COMMIT_UNKNOWN = "PRIVATE_ADOPTION_COMMIT_UNKNOWN"
_ADOPTABLE_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,127}")
_STAGE_SLOT_CHANGED = "PRIVATE_PREPARED_INTAKE_SLOT_CHANGED"
_INTAKE_RECEIPT_BYTES = 256 * 1024
_INTAKE_RECEIPT_UNPROVEN = "PRIVATE_INTAKE_RECEIPT_UNPROVEN"
_TERMINAL_UNOBSERVED = "PRIVATE_NATIVE_TERMINAL_UNOBSERVED"
_HANDOFF_EXHAUSTED = "PRIVATE_PREPARED_LAUNCH_HANDOFF_EXHAUSTED"
CLAIM_HELD = "PRIVATE_PREPARED_CLAIM_HELD"
RESERVATION_HELD = "PRIVATE_PREPARED_RESERVATION_HELD"
DISPATCH_INTENT_HELD = "PRIVATE_PREPARED_DISPATCH_INTENT_HELD"
SEND_FENCE_HELD = "PRIVATE_PREPARED_SEND_FENCE_HELD"
SCHEDULER_BUSY = "PRIVATE_PREPARED_SCHEDULER_BUSY"
_SCHEDULER_TTL = 120
_SENDER_OWNER = re.compile(r"private-sender-[0-9a-f]{32}")
COMMIT_UNKNOWN = "PRIVATE_PREPARED_COMMIT_UNKNOWN"
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
NATIVE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}")


@dataclass(frozen=True)
class _ClaimCustody:
    journal_directory_id: tuple[int, int]
    journal_id: tuple[int, int]


@dataclass(frozen=True)
class _ProductAdmission:
    grant: str
    policy_sha256: str
    max_queued: int
    max_concurrent: int
    aging_seconds: int
    wall_seconds: int
    token_cap: int


@dataclass(frozen=True)
class _PreparedIdentity:
    manifest_sha256: str
    order_id: str
    work_order: str
    workspace: Path
    detail: Path
    graph: Path
    toml: Path
    hook_binding: Path
    workspace_manifest: Path
    file_hashes: tuple[tuple[str, str], ...]
    operations_lock_id: tuple[int, int]
    operations_epoch: int
    instance: PrivateFabroInstance
    deadline_epoch_ms: int
    worker_output: Path
    worker_manifest_sha256: str
    author_model: str
    source_revision: str
    claim_custody: _ClaimCustody | None = None
    denied_provider_url: str | None = None
    witness_required: bool = False


@dataclass(frozen=True, kw_only=True)
class _BoundPreparedIdentity(_PreparedIdentity):
    product: _ProductAdmission
    product_authority: dict | None = field(default=None, repr=False)
    worker_authority: dict | None = field(default=None, repr=False)
    worker_marker_sha256: str | None = None
    worker_output_id: tuple[int, int] | None = None
    worker_expiry_epoch_ms: int | None = None


class PreparedLaunch(_BoundPreparedIdentity):
    """Identity with a current product grant for the active prepared path."""


class _HistoricalPreparedLaunch(_BoundPreparedIdentity):
    """Identity backed by the historical grant witness for read-only replay."""


@dataclass(frozen=True)
class _PrivateTerminalProof:
    status: str
    native_state: str
    native_reason: str
    run_id: str
    instance_sha256: str
    manifest_sha256: str
    adoption_sha256: str
    confirmation_sha256: str
    send_fence_sha256: str
    job_id: str
    attempt_id: str
    nonce: str
    lease_epoch: int
    receipt_directory_id: tuple[int, int]
    receipt_id: tuple[int, int] | None
    receipt_sha256: str | None
    advertised_receipt_sha256: str | None
    receipt_at: str | None
    evidence_sha256: str | None
    event_sequence: int | None
    event_sha256: str | None
    run_event_sequence: int | None
    run_event_sha256: str | None


class _LaunchSettlementRequired(QueueError):
    """A sender failure after the CRE commit returned successfully."""


def _require(condition, code):
    if not condition:
        raise Refused(code)


def _identity(info):
    return info.st_dev, info.st_ino


def _revision(info):
    return (*_identity(info), info.st_size, info.st_mode, info.st_uid, info.st_nlink, info.st_ctime_ns, info.st_mtime_ns)


def _object(raw, limit, code):
    try:
        result = strict_json(raw.decode("utf-8"), limit)
    except (UnicodeError, Refused) as exc:
        raise Refused(code) from exc
    _require(isinstance(result, dict), code)
    return result


def _stored_object(value, code):
    _require(isinstance(value, str), code)
    try:
        record = _object(value.encode("utf-8"), LIMIT, code)
        canonical(record)
    except Refused:
        raise
    except (ValueError, RecursionError) as exc:
        raise Refused(code) from exc
    return record


def read_prepared_envelope(path):
    try:
        fd = os.open(path, FILE_FLAGS)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("envelope is not a regular file")
            envelope = strict_json(stream.read(LIMIT + 1), LIMIT)
            if not isinstance(envelope, dict):
                raise ValueError("envelope is not an object")
            return envelope
    except (OSError, ValueError) as exc:
        raise QueueError("PRIVATE_PREPARED_ENVELOPE_INVALID") from exc


class _Snapshot:
    """Record named private objects and compare them from fresh paths under the original lock."""

    def __init__(self, root, *, retain_archive=False):
        self.root = root
        self.retain_archive = retain_archive
        self.retained_archive = None
        self.directories = {}
        self.directory_codes = {}
        self.absent_directories = set()
        self.directory_listings = {}
        self.files = {}

    @contextmanager
    def directory(self, path, *, code=None, optional=False):
        path = Path(path)
        parts = path.relative_to(self.root).parts
        _require(".." not in parts, INPUT_CHANGED)
        with _directory(self.root) as root_fd:
            fd = os.dup(root_fd)
            try:
                current = self.root
                self._accept_directory(current, fd, code)
                for name in parts:
                    current /= name
                    try:
                        child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
                    except FileNotFoundError as exc:
                        if optional and current not in self.directories:
                            self.absent_directories.add(current)
                            yield None
                            return
                        raise Refused(self._directory_code(current, code)) from exc
                    except OSError as exc:
                        raise Refused(self._directory_code(current, code)) from exc
                    os.close(fd)
                    fd = child
                    self._accept_directory(current, fd, code)
                yield fd
            finally:
                os.close(fd)

    def _directory_code(self, path, override):
        default = AUTHORITY_CHANGED if path.is_relative_to(self.root / "authority") else INPUT_CHANGED
        return self.directory_codes.setdefault(path, override or default)

    def _accept_directory(self, path, fd, override):
        info = os.fstat(fd)
        code = self._directory_code(path, override)
        _require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, code)
        _require(path not in self.absent_directories, code)
        identity = _identity(info)
        _require(self.directories.setdefault(path, identity) == identity, code)

    def read(self, path, *, limit=LIMIT, optional=False, mode=None, mode_mask=0o077, code=INPUT_CHANGED):
        try:
            with self.directory(path.parent, optional=optional) as parent:
                try:
                    if parent is None:
                        raise FileNotFoundError(path)
                    fd = os.open(path.name, FILE_FLAGS, dir_fd=parent)
                except FileNotFoundError:
                    if not optional:
                        raise
                    observed = None
                    raw = None
                else:
                    with os.fdopen(fd, "rb") as handle:
                        info = os.fstat(fd)
                        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                                 and info.st_nlink == 1 and not info.st_mode & mode_mask
                                 and (mode is None or stat.S_IMODE(info.st_mode) == mode), code)
                        observed = _revision(info)
                        _require(info.st_size <= limit, code)
                        raw = handle.read(limit + 1)
                        _require(len(raw) == info.st_size and _revision(os.fstat(fd)) == observed, code)
                        _require(_revision(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) == observed, code)
        except (OSError, ValueError) as exc:
            if isinstance(exc, Refused) and exc.code == code:
                raise
            raise Refused(code) from exc
        record = (observed, raw, limit, optional, mode, mode_mask, code)
        _require(self.files.setdefault(path, record) == record, code)
        return raw

    def read_archive(self, path, *, optional=False):
        from ..lrtx.request_measurement import MAX_REQUEST_BYTES

        # The private directory chain controls access to the single-link archived file.
        raw = self.read(path, limit=MAX_REQUEST_BYTES, optional=True, mode_mask=0)
        _require(optional or raw is not None, INPUT_CHANGED)
        return raw

    def _read_private_intent(self, authority_fd, expected_raw, *, expected_revision=None, sync=False):
        path = self.root / "authority/operations.json"
        directory = os.fstat(authority_fd)
        _require(self.directories[path.parent] == _identity(directory) and stat.S_ISDIR(directory.st_mode)
                 and stat.S_IMODE(directory.st_mode) == 0o700 and directory.st_uid == os.getuid(), AUTHORITY_CHANGED)
        _require(path in self.files, AUTHORITY_CHANGED)
        limit = self.files[path][2]
        fd = os.open(path.name, FILE_FLAGS, dir_fd=authority_fd)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            _private_file(info, code=AUTHORITY_CHANGED)
            revision = _revision(info)
            _require(info.st_size <= limit and (expected_revision is None or revision == expected_revision), AUTHORITY_CHANGED)
            raw = stream.read(limit + 1)
            _require(len(raw) == info.st_size and raw == expected_raw, AUTHORITY_CHANGED)
            if sync:
                os.fsync(fd)
                os.fsync(authority_fd)
            _require(_revision(os.fstat(fd)) == revision
                     and _revision(os.stat(path.name, dir_fd=authority_fd, follow_symlinks=False)) == revision, AUTHORITY_CHANGED)
        return revision

    def verify_private_intent(self, authority_fd, original, *, sync=False):
        path = self.root / "authority/operations.json"
        _require(self.files.get(path) == original, AUTHORITY_CHANGED)
        self._read_private_intent(authority_fd, original[1], expected_revision=original[0], sync=sync)

    def rebind_private_intent(self, authority_fd, original, expected_raw):
        """Accept only the exact own intent replacement; retain all other entries."""
        path = self.root / "authority/operations.json"
        _require(self.files.get(path) == original, AUTHORITY_CHANGED)
        revision = self._read_private_intent(authority_fd, expected_raw)
        self.files[path] = (revision, expected_raw, *original[2:])

    def archive_files(self, root):
        found, pending = set(), [root]
        while pending:
            directory = pending.pop()
            with self.directory(directory) as fd:
                names = tuple(sorted(os.listdir(fd)))
                _require(self.directory_listings.setdefault(directory, names) == names, INPUT_CHANGED)
                for name in names:
                    path = directory / name
                    mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
                    if stat.S_ISDIR(mode):
                        pending.append(path)
                    else:
                        _require(stat.S_ISREG(mode), INPUT_CHANGED)
                        found.add(path.relative_to(root).as_posix())
        return found

    def recheck(self):
        for path in self.directories.copy():
            with self.directory(path) as fd:
                if path in self.directory_listings:
                    _require(tuple(sorted(os.listdir(fd))) == self.directory_listings[path], INPUT_CHANGED)
        for path, (_, _, limit, optional, mode, mode_mask, code) in self.files.items():
            self.read(path, limit=limit, optional=optional, mode=mode, mode_mask=mode_mask, code=code)


def _checkout(source, expected_commit):
    from ..workorder import factory_revision

    _require(source == REPO_ROOT and source.resolve(strict=True) == source, INPUT_CHANGED)
    _require(sys.dont_write_bytecode and sys.pycache_prefix and os.environ.get("GIT_OPTIONAL_LOCKS") == "0", INPUT_CHANGED)
    cache = Path(sys.pycache_prefix)
    _require(cache.is_absolute() and cache.resolve() == cache and not cache.is_relative_to(source)
             and (not cache.exists() or (cache.is_dir() and not any(cache.iterdir()))), INPUT_CHANGED)
    _require({key for key in os.environ if key.startswith("GIT_")} == {"GIT_OPTIONAL_LOCKS"}
             and not (set(os.environ) & {"PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"}), INPUT_CHANGED)
    _require(os.environ.get("PYTHONPATH") == str(source / "factory/python"), INPUT_CHANGED)
    fsmonitor = subprocess.run(["git", "config", "--type=bool", "--get", "core.fsmonitor"], cwd=source,
                               capture_output=True, timeout=20)
    _require(fsmonitor.returncode == 1 or (fsmonitor.returncode == 0 and fsmonitor.stdout.strip() == b"false"), INPUT_CHANGED)
    revision = factory_revision(require_observed=True)
    _require(revision["commit"] == expected_commit and revision["dirty"] is False, INPUT_CHANGED)
    status = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=source, timeout=20)
    tracked = subprocess.check_output(["git", "ls-files", "-v", "-z"], cwd=source, timeout=20)
    entries = tracked.split(b"\0")[:-1]
    _require(not status and all(entry.startswith(b"H ") for entry in entries), INPUT_CHANGED)
    tracked_paths = {os.fsdecode(entry[2:]) for entry in entries}
    for name, module in sys.modules.copy().items():
        if name == "forge_factory" or name.startswith("forge_factory."):
            path = Path(module.__file__).resolve(strict=True)
            _require(path.is_relative_to(source) and str(path.relative_to(source)) in tracked_paths, INPUT_CHANGED)


def _manifest(snapshot, envelope):
    path = snapshot.root / "intake/launch.json"
    raw = snapshot.read(path, mode=0o600, code=BAD_MANIFEST)
    manifest = _object(raw, LIMIT, BAD_MANIFEST)
    try:
        schema = strict_json(SCHEMA.read_bytes(), LIMIT)
        _require(Draft202012Validator(schema, format_checker=FormatChecker()).is_valid(manifest), BAD_MANIFEST)
        _require(raw == canonical(manifest), BAD_MANIFEST)
        manifest_sha = sha256_bytes(raw)
        request = dict(manifest["request"])
        order_id = request.pop("order_id")
        request["manifest_sha256"] = manifest_sha
        _require(request == envelope and not contracts.errors("work-order", request), BAD_MANIFEST)
        _require(order_id == order_id_for(request["tenant_scope"], request["request_id"]), BAD_MANIFEST)
        instance = manifest["fabro"]
        for pair in (manifest["operations"]["lock_id"], instance["executable_id"], instance["storage_id"], instance["sqlite_id"]):
            _require(all(type(value) is int for value in pair), BAD_MANIFEST)
        for pair in manifest.get("claim_custody", {}).values():
            _require(all(type(value) is int for value in pair), BAD_MANIFEST)
        _require(all(type(value) is int for value in (manifest["operations"]["epoch"], manifest["expires_epoch_ms"],
                                                      instance["uid"], instance["pid"])), BAD_MANIFEST)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        if isinstance(exc, Refused):
            raise
        raise Refused(BAD_MANIFEST) from exc
    return manifest


def _pack_grant(ref, policy_sha, window, files):
    start, end = window
    return {"ref": ref, "policy_sha256": policy_sha, "issued_at": start.astimezone(UTC).isoformat(timespec="microseconds"),
            "expires_at": end.astimezone(UTC).isoformat(timespec="microseconds"),
            "files": {name: None if raw is None else {"sha256": sha256_bytes(raw), "base64": base64.b64encode(raw).decode("ascii")}
                      for name, raw in files.items()}}


def _product_window(snapshot, envelope, *, capture=False):
    directory = snapshot.root / "authority/product"
    ref = envelope["authorization_ref"]
    record_file, signature_file = f"{ref}.json", f"{ref}.sig"
    files = {name: snapshot.read(directory / name, optional=name == "revoked.txt", code=AUTHORITY_CHANGED)
             for name in ("afo.yaml", "allowed-signers", record_file, signature_file, "revoked.txt")}
    return _verify_product_grant(envelope, files, capture=capture)


def _verify_product_grant(envelope, files, *, capture, now=None):
    ref = envelope["authorization_ref"]
    record_file, signature_file = f"{ref}.json", f"{ref}.sig"
    loaded = yaml.safe_load(files["afo.yaml"])
    _require(isinstance(loaded, dict) and loaded.get("mode") == "PILOT" and loaded.get("authorization_ref") == ref,
             AUTHORITY_CHANGED)
    grant = _object(files[record_file], LIMIT, AUTHORITY_CHANGED)
    _require(grant.get("authorization_id") == ref and grant.get("signature_ref") == signature_file
             and grant.get("approver") == envelope["approved_by"]
             and grant.get("signed_runbook_ref") == f"private-fabro:{envelope['manifest_sha256']}", AUTHORITY_CHANGED)
    scope = grant.get("scope")
    request = {"order_id": envelope["request_id"], "driver_class": envelope["driver_class"], "model": envelope["model_profile"]}
    _require(isinstance(scope, dict) and all(scope.get(plural) == [request[field]] for plural, field in
             (("order_ids", "order_id"), ("driver_classes", "driver_class"), ("models", "model"))), AUTHORITY_CHANGED)
    now = datetime.now(UTC) if now is None else now
    with TemporaryDirectory(prefix="forge-private-launch-verification-") as stage:
        stage = Path(stage)
        for name, data in files.items():
            if data is not None:
                (stage / name).write_bytes(data)
        signers = stage / "allowed-signers"
        effective = policy.load(stage / "afo.yaml", auth_base=stage, allowed_signers=signers, now=now, log=False)
        _require(effective.mode == "PILOT" and effective.authorization_id == ref
                 and effective.sha256 == sha256_bytes(canonical(loaded)), AUTHORITY_CHANGED)
        for action in ("submit_workorder", "launch_workorder"):
            decision = authz.verify(grant, policy_sha256=effective.sha256, mode=effective.mode, action=action,
                                    request=request, now=now, base=stage, allowed_signers=signers)
            _require(decision.allow, decision.code)
    limits = (effective.get("queue.max_queued_orders"), effective.get("queue.max_concurrent_workorders"),
              effective.get("queue.priority_aging_seconds", 3600), effective.get("budgets.max_order_wall_seconds"),
              effective.get("budgets.max_model_tokens_per_order"))
    _require(all(type(value) is int and value > 0 for value in limits), AUTHORITY_CHANGED)
    window = datetime.fromisoformat(grant["issued_utc"]), datetime.fromisoformat(grant["expires_utc"])
    names = {"policy": "afo.yaml", "signers": "allowed-signers", "grant": record_file,
             "signature": signature_file, "revocations": "revoked.txt"}
    packed = _pack_grant(ref, effective.sha256, window, {slot: files[name] for slot, name in names.items()}) if capture else None
    return *window, _ProductAdmission(ref, effective.sha256, *limits), packed


def _epoch_ms(text):
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


def _trusted_tool_path(path):
    def trusted(candidate):
        candidate = Path(candidate)
        return candidate.resolve(strict=True) == candidate and all(
            info.st_uid == 0 and not info.st_mode & 0o022 for info in
            (entry.stat() for entry in (candidate, *candidate.parents))
        )

    locations = path.split(os.pathsep)
    _require(all(Path(location).is_absolute() and trusted(location) for location in locations), INPUT_CHANGED)
    for tool in ("git", "ssh-keygen"):
        found = shutil.which(tool, path=path)
        _require(found is not None and trusted(found), INPUT_CHANGED)


def _environment(root, source, native):
    values = {"FORGE_STATE_DIR": str(root), "FORGE_DATA_ROOT": str(root / "data"),
              "FORGE_OPERATIONS_INTENT": str(root / "authority/operations.json"),
              "FORGE_LRTX_GATEWAY_URL": native["denied_provider_url"]}
    disabled = ("FORGE_OWNER_DEVELOPMENT_RECORD", "FORGE_OWNER_DEVELOPMENT_SHA256", "FORGE_AFO_QUEUE_SCOPE",
                "FORGE_LRTX_CONTEXT_TOKENS", "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL")
    _require(all(os.environ.get(key) == value for key, value in values.items())
             and not any(os.environ.get(key) for key in disabled)
             and os.environ.get("FORGE_REPO_ROOT", str(source)) == str(source)
             and os.environ.get("FORGE_LRTX_PROFILE", native["profile"]) == native["profile"]
             and os.environ.get("PATH"), INPUT_CHANGED)
    path = os.environ["PATH"]
    _trusted_tool_path(path)
    interpreter = Path(sys.executable)
    image = interpreter.stat()
    _require(interpreter.is_absolute() and stat.S_ISREG(image.st_mode) and not image.st_mode & 0o002
             and image.st_uid in (0, os.getuid()) and _identity(image) == _identity(Path("/proc/self/exe").stat()), INPUT_CHANGED)
    return path, str(interpreter), _revision(image)


def _fabro(snapshot, record, denied_provider_url, expected_image=None):
    record = dict(record)
    for key in ("executable_id", "storage_id", "sqlite_id"):
        record[key] = tuple(record[key])
    instance = PrivateFabroInstance(**record)
    executable = Path(instance.executable)
    storage = Path(instance.storage)
    _require(instance.uid == os.getuid() and instance.base_url != denied_provider_url
             and storage.is_relative_to(snapshot.root) and storage != snapshot.root
             and str(storage) == instance.storage and str(executable) == instance.executable, INSTANCE_CHANGED)
    with _directory(executable.parent) as parent, os.fdopen(os.open(executable.name, FILE_FLAGS, dir_fd=parent), "rb") as image:
        initial = os.fstat(image.fileno())
        revision = _revision(initial)
        _require(stat.S_ISREG(initial.st_mode) and _identity(initial) == instance.executable_id, INSTANCE_CHANGED)
        if expected_image is None:
            _require(hashlib.file_digest(image, "sha256").hexdigest() == instance.executable_sha256, INSTANCE_CHANGED)
        else:
            _require(revision == expected_image, INSTANCE_CHANGED)
        _require(_revision(os.fstat(image.fileno())) == revision
                 and _revision(os.stat(executable.name, dir_fd=parent, follow_symlinks=False)) == revision, INSTANCE_CHANGED)
    with snapshot.directory(storage, code=INSTANCE_CHANGED) as root_fd, snapshot.directory(storage / "db", code=INSTANCE_CHANGED) as db_fd:
        _require(_identity(os.fstat(root_fd)) == instance.storage_id, INSTANCE_CHANGED)
        fd = os.open("fabro.sqlite3", FILE_FLAGS, dir_fd=db_fd)
        try:
            info = os.fstat(fd)
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                     and not info.st_mode & 0o077 and _identity(info) == instance.sqlite_id
                     and os.pread(fd, 16, 0) == b"SQLite format 3\0"
                     and _identity(os.stat("fabro.sqlite3", dir_fd=db_fd, follow_symlinks=False)) == instance.sqlite_id,
                     INSTANCE_CHANGED)
        finally:
            os.close(fd)
    return instance, revision


def _checked_fabro(snapshot, record, denied_provider_url, expected_image=None):
    try:
        return _fabro(snapshot, record, denied_provider_url, expected_image)
    except (OSError, ValueError, TypeError) as exc:
        if isinstance(exc, Refused) and exc.code == INSTANCE_CHANGED:
            raise
        raise Refused(INSTANCE_CHANGED) from exc


def _archive(snapshot, order):
    from ..lrtx.swe3_sources import open_sources

    if snapshot.retained_archive is not None:
        order_digest, bundle = snapshot.retained_archive
        _require(order_digest == digest(order), INPUT_CHANGED)
        return bundle

    def location(key, leaf):
        path = Path(order[key])
        _require(str(path) == order[key] and path.parent.parent == snapshot.root / "inputs"
                 and path.name == leaf and NATIVE_NAME.fullmatch(path.parent.name), INPUT_CHANGED)
        with snapshot.directory(path):
            pass
        return path

    architecture = location("architecture", "architecture")
    source = location("source", "workspace")
    with snapshot.directory(source.parent / "delivered"):
        pass
    readers = {"read_bytes": snapshot.read_archive, "archive_files": snapshot.archive_files} if snapshot.retain_archive else {}
    try:
        bundle = open_sources(architecture, source, **readers)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise Refused(INPUT_CHANGED) from exc
    handoff = bundle["handoff"]
    _require(handoff["work_order"] == order["upstream_order"] == architecture.parent.name
             and handoff["source"]["order"] == source.parent.name
             and handoff["receipt_sha256"] == order["input_receipt"], INPUT_CHANGED)
    if snapshot.retain_archive:
        snapshot.retained_archive = digest(order), bundle
    return bundle


def _read_prepared_files(snapshot, native, detail, workspace):
    run = workspace / ".forge-run"
    paths = {"order": detail / "order.json", "graph": run / "workflow.fabro", "toml": run / "workflow.toml",
             "hook_binding": run / "binding.json", "workspace_manifest": run / "manifest.json"}
    files = {name: snapshot.read(path, limit=(512 if name == "graph" else 256) * 1024) for name, path in paths.items()}
    _require({name: sha256_bytes(raw) for name, raw in files.items()} == native["files"], INPUT_CHANGED)
    return paths, files


def _prepared_files(snapshot, native, workspace, profile_id, paths, files, nodes):
    from ..brownfield import resume
    from ..lrtx import profile, swe3_module, swe3_order

    order = _object(files["order"], 256 * 1024, INPUT_CHANGED)
    computed_seal = swe3_order.identity({key: value for key, value in order.items() if key != "order_sha256"})
    _require(order["previous"] is None
             and order["schema"] == "forge-c/swe3-grouped-order/1" and order["phase"] == "SWE.3"
             and order["through"] == "intake" and order["profile"] == profile_id == native["profile"]
             and order["order_sha256"] == native["order_sha256"] == computed_seal
             and all(order[key] == native[key] for key in ("work_order", "input_receipt", "profile_sha256", "pilot_operations")),
             INPUT_CHANGED)
    approved = profile.load(profile_id)
    roles = profile.role_models(approved)
    _require(approved.get("local_only") is True and set(roles) == {"author", "inspector"}
             and all(isinstance(role, str) and role for role in roles.values()) and len(set(roles.values())) == 2
             and order["roles"] == roles and roles["author"] == native["model"]
             and approved["_sha256"] == native["profile_sha256"], INPUT_CHANGED)
    archive = _archive(snapshot, order)
    module = swe3_module.module(archive)
    criteria = swe3_order.review_profile()
    pilot = native["pilot_operations"]
    _require(pilot == sorted(pilot) and order["module"] == module and "staged_review_version" not in order
             and order["module_rules_sha256"] == swe3_module.binding(archive)
             and order["criteria_sha256"] == criteria["sha256"]
             and order["units"] == swe3_order.selected_units(archive["units"], pilot)
             and order["scope_count"] == len(pilot) and order["total_operations"] == len(archive["functions"]), INPUT_CHANGED)
    manifest = _object(files["workspace_manifest"], 256 * 1024, INPUT_CHANGED)
    inherited = {key: archive["manifest"][key] for key in swe3_order.WORKSPACE_INHERITED_FIELDS if key in archive["manifest"]}
    workspace_profile = {"id": profile_id, "version": approved["version"], "config": approved["_path"],
                         "config_sha256": approved["_sha256"]}
    semantic = ((approved.get("safec") or {}).get("engine") or {}).get("semantic_profile")
    if semantic == "register-io-0.2":
        workspace_profile["semantic_profile"] = semantic
    fixed = {**inherited, "work_order": native["work_order"], "purpose": "ASPICE_ONLY",
             "phase_scope": {"stop_after": "SWE.3", "predecessor": order["upstream_order"]},
             "local_profile": workspace_profile,
             "swe3_design_first": {"input_receipt": order["input_receipt"], "qualification_only": True}}
    revision = manifest["factory_revision"]
    resume_id = manifest["resume_identity"]
    _require(isinstance(revision, dict) and isinstance(resume_id, dict)
             and manifest.keys() == (fixed.keys() | {"created_at", "factory_revision", "resume_identity"})
             and all(canonical(manifest[key]) == canonical(value) for key, value in fixed.items())
             and revision.get("commit") == native["factory_revision"] and revision.get("dirty") is False
             and revision.get("basis") == "recorded_at_prepare"
             and resume_id["schema"] == resume.SCHEMA and resume_id["limits"] == archive["manifest"]["resume_identity"]["limits"]
             and resume_id["contract_sha256"] == sha256_bytes(canonical(resume.contract(manifest))), INPUT_CHANGED)
    _epoch_ms(manifest["created_at"])
    title = swe3_order.display_title(native["work_order"], True, False, module=module)
    expected = binding_for(native["work_order"], str(workspace), nodes)
    toml = render_run_toml("workflow.fabro", title, paths["hook_binding"], model=roles["author"],
                           provider=approved["provider"], binding_id=expected.binding_id)
    _require(order["display_title"] == title
             and _object(files["hook_binding"], 256 * 1024, INPUT_CHANGED) == asdict(expected)
             and files["toml"] == toml.encode("utf-8"), INPUT_CHANGED)
    tomllib.loads(toml)
    return order


def _checked_worker(snapshot, manifest, order, detail):
    path = snapshot.root / "authority/manifest.json"
    worker = _object(snapshot.read(path, code=AUTHORITY_CHANGED), LIMIT, AUTHORITY_CHANGED)
    return _check_worker_manifest(snapshot, manifest, order, detail, worker)


def _check_worker_manifest(snapshot, manifest, order, detail, worker):
    from ..lrtx import heterogeneous_preflight, swe3_preflight_cohort, swe3_preflight_progress

    pinned = manifest["worker"]
    output = snapshot.root / pinned["root_name"] / "preflight"
    epoch = manifest["operations"]["epoch"]
    values = {"schema": swe3_preflight_cohort.EXECUTION_MANIFEST_SCHEMA, "detail": str(detail), "output": str(output),
              "operations_epoch": epoch, **{key: order[key] for key in ("work_order", "order_sha256", "input_receipt")}}
    _require(worker.keys() == (swe3_preflight_cohort.MANIFEST_FIELDS | {"resources", "toolchain"})
             and all(worker.get(key) == value for key, value in values.items())
             and type(worker["operations_epoch"]) is int and type(worker["expires_epoch_ms"]) is int
             and heterogeneous_preflight.identity(worker) == pinned["cohort_manifest_sha256"], AUTHORITY_CHANGED)
    with snapshot.directory(output), snapshot.directory(detail):
        binding = {"schema": swe3_preflight_progress.BINDING, "detail": str(detail), "output": str(output),
                   "parent_id": list(snapshot.directories[snapshot.root]), "detail_id": list(snapshot.directories[detail]),
                   "output_id": list(snapshot.directories[output])}
    _require(canonical(order["preflight"]) == canonical(binding), INPUT_CHANGED)
    return worker["expires_epoch_ms"], output, pinned["cohort_manifest_sha256"]


def _check_intent(snapshot, intent, authority_fd, epoch, lock_id):
    lock = intent.path.with_suffix(".lock")
    snapshot.read(lock, mode=0o600, code=AUTHORITY_CHANGED)
    _require(_identity(os.stat(lock.name, dir_fd=authority_fd, follow_symlinks=False)) == lock_id, AUTHORITY_CHANGED)
    snapshot.read(intent.path, code=AUTHORITY_CHANGED)
    record = intent.read(dir_fd=authority_fd)
    _require(record["mode"] == "RUNNING" and record["epoch"] == epoch, AUTHORITY_CHANGED)


def _prepared_graph(snapshot, source, envelope, manifest):
    from ..lrtx import swe3_order

    native = manifest["native"]
    environment = _environment(snapshot.root, source, native)
    root = snapshot.root / "workorders" / native["work_order"]
    workspace, detail = root / "workspace", root / "detailed-design"
    paths, files = _read_prepared_files(snapshot, native, detail, workspace)
    graph, nodes = swe3_order.graph(detail, envelope["model_profile"], through="intake", private_preflight=True)
    _require(list(nodes) == ["intake"] and files["graph"] == graph.encode("utf-8"), INPUT_CHANGED)
    _checkout(source, native["factory_revision"])
    return environment, workspace, detail, paths, files, nodes


def _prepared_identity(snapshot, source, envelope, manifest, prepared_graph):
    native = manifest["native"]
    environment, workspace, detail, paths, files, nodes = prepared_graph
    instance, image_revision = _checked_fabro(snapshot, manifest["fabro"], native["denied_provider_url"])
    order = _prepared_files(snapshot, native, workspace, envelope["model_profile"], paths, files, nodes)
    custody = manifest.get("claim_custody")
    claim_custody = _ClaimCustody(tuple(custody["journal_directory_id"]), tuple(custody["journal_id"])) if custody else None
    identity = _PreparedIdentity(
        envelope["manifest_sha256"], manifest["request"]["order_id"], native["work_order"], workspace, detail,
        paths["graph"], paths["toml"], paths["hook_binding"], paths["workspace_manifest"], tuple(sorted(native["files"].items())),
        tuple(manifest["operations"]["lock_id"]), manifest["operations"]["epoch"], instance, manifest["expires_epoch_ms"],
        snapshot.root / manifest["worker"]["root_name"] / "preflight", manifest["worker"]["cohort_manifest_sha256"],
        native["model"], native["factory_revision"], claim_custody, native["denied_provider_url"],
        witness_required=manifest["schema"] == PRIVATE_PREPARED_MANIFEST_V2,
    )

    def verify_source(*, verify_checkout=True):
        if verify_checkout:
            _checkout(source, native["factory_revision"])
        _archive(snapshot, order)
        _require(_environment(snapshot.root, source, native) == environment, INPUT_CHANGED)
        _checked_fabro(snapshot, manifest["fabro"], native["denied_provider_url"], expected_image=image_revision)

    return identity, order, verify_source


def _milliseconds_utc(value):
    seconds, milliseconds = divmod(value, 1000)
    return datetime.fromtimestamp(seconds, UTC) + timedelta(milliseconds=milliseconds)


def _prepared_window(identity, envelope, product_expiry, worker_expiry):
    cutoff_at = _milliseconds_utc(identity.deadline_epoch_ms)
    request_expiry = datetime.fromisoformat(envelope["deadline_utc"]) if "deadline_utc" in envelope else cutoff_at
    _require(identity.deadline_epoch_ms <= worker_expiry and cutoff_at <= min(product_expiry, request_expiry), EXPIRED)
    return cutoff_at


def _verify_locked(snapshot, source, envelope, manifest, intent, authority_fd):
    epoch = manifest["operations"]["epoch"]
    lock_id = tuple(manifest["operations"]["lock_id"])
    _check_intent(snapshot, intent, authority_fd, epoch, lock_id)
    prepared_graph = _prepared_graph(snapshot, source, envelope, manifest)
    try:
        product_start, product_expiry, product, product_authority = _product_window(
            snapshot, envelope, capture=manifest["schema"] == PRIVATE_PREPARED_MANIFEST_V2,
        )
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, yaml.YAMLError) as exc:
        if isinstance(exc, Refused):
            raise
        raise Refused(AUTHORITY_CHANGED) from exc
    identity, order, verify_source = _prepared_identity(snapshot, source, envelope, manifest, prepared_graph)
    worker_expiry, _, _ = _checked_worker(snapshot, manifest, order, identity.detail)
    cutoff_at = _prepared_window(identity, envelope, product_expiry, worker_expiry)
    evidence = PreparedLaunch(**vars(identity), product=product, product_authority=product_authority,
                              worker_expiry_epoch_ms=worker_expiry)
    verify_source()

    def recheck():
        snapshot.recheck()
        with snapshot.directory(intent.path.parent) as current:
            _require(_identity(os.fstat(current)) == _identity(os.fstat(authority_fd)), AUTHORITY_CHANGED)
            _check_intent(snapshot, intent, current, epoch, lock_id)
        _require(product_start <= datetime.now(UTC) < cutoff_at, EXPIRED)
        return product_start, cutoff_at

    recheck()
    return evidence, recheck, product.max_queued


@contextmanager
def _prepared_launch_authority(root, source, envelope, *, snapshot=None):
    root, source = Path(root), Path(source)
    _require(root.anchor == "/" and root != Path("/") and ".." not in root.parts and not root.is_relative_to(source),
             BAD_MANIFEST)
    snapshot = _Snapshot(root) if snapshot is None else snapshot
    _require(snapshot.root == root, INPUT_CHANGED)
    manifest = _manifest(snapshot, envelope)
    intent = Intent(root / "authority/operations.json")
    lock_id = tuple(manifest["operations"]["lock_id"])
    with ExitStack() as stack:
        try:
            root_fd = stack.enter_context(snapshot.directory(root))
            authority_fd = stack.enter_context(snapshot.directory(intent.path.parent))
            try:
                stack.enter_context(intent.lock(blocking=False, dir_fd=authority_fd, lock_identity=lock_id))
            except OSError as exc:
                raise Refused(AUTHORITY_CHANGED) from exc
            evidence, recheck, max_queued = _verify_locked(snapshot, source, envelope, manifest, intent, authority_fd)
        except (OSError, TypeError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
            if isinstance(exc, Refused):
                raise
            raise Refused(INPUT_CHANGED) from exc
        yield evidence, root_fd, recheck, max_queued


def validate_prepared_launch(root, source, envelope):
    """Verify one sealed intake package before any queue or Fabro operation."""
    with _prepared_launch_authority(root, source, envelope) as (evidence, _, _, _):
        return evidence


@contextmanager
def _prepared_worker_authority(root, source, envelope, worker_grant, *, snapshot=None):
    """Join the signed prepared order to its current enrolled preflight worker."""
    from ..fabro.private_observation import _revalidate
    from ..lrtx.swe3_preflight_cohort import CohortAuthority, inspect_enrolled

    with _prepared_launch_authority(root, source, envelope, snapshot=snapshot) as (evidence, root_fd, recheck, max_queued):
        authority = Path(root) / "authority"
        policy_path = authority / "afo.yaml"
        try:
            effective = policy.load(policy_path, auth_base=authority, allowed_signers=authority / "allowed-signers", log=False)
        except (OSError, AttributeError, ValueError, TypeError, yaml.YAMLError) as exc:
            raise Refused(AUTHORITY_CHANGED) from exc
        _require(effective.authorization_id == worker_grant, AUTHORITY_CHANGED)
        worker = CohortAuthority(effective, authority, policy_path, worker_grant)
        captured = {}

        def capture(window, files, marker_sha, output_id):
            captured.update(worker_authority=_pack_grant(worker_grant, effective.sha256, window, files),
                            worker_marker_sha256=marker_sha, worker_output_id=output_id)

        options = {"capture_authority": capture} if evidence.witness_required else {}
        with inspect_enrolled(evidence.detail, evidence.worker_output, worker,
                              operations_lock_id=evidence.operations_lock_id,
                              expected_manifest_sha256=evidence.worker_manifest_sha256, **options) as (_, verify_worker):
            def verify():
                product_start, product_end = recheck()
                worker_start, worker_end = verify_worker()
                _revalidate(evidence.instance)
                return max(product_start, worker_start), min(product_end, worker_end)

            verify()
            yield replace(evidence, **captured) if captured else evidence, root_fd, verify, max_queued


_PARKED_QUEUE_VERSION = 10
_CLAIM_QUEUE_VERSION = 11
_QUEUE_NAME = PRIVATE_QUEUE_FILENAME
_QUEUE_PENDING = f".{_QUEUE_NAME}.pending"
_QUEUE_ATTR = PRIVATE_QUEUE_XATTR
_QUEUE_CUSTODY = "PRIVATE_QUEUE_CUSTODY_CHANGED"
_QUEUE_UNAVAILABLE = "PRIVATE_QUEUE_UNAVAILABLE"


def _private_entry(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _private_file(info, links=1, *, code=_QUEUE_CUSTODY):
    _require(info is not None and stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
             and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == links, code)


def _queue_xattr(descriptor):
    try:
        return os.getxattr(descriptor, _QUEUE_ATTR)
    except OSError as exc:
        if exc.errno == errno.ENODATA:
            return None
        raise


def _open_descriptors():
    found = {}
    for value in os.listdir("/proc/self/fd"):
        fd = int(value)
        try:
            found[fd] = _identity(os.fstat(fd))
        except OSError as exc:
            if exc.errno != errno.EBADF:
                raise
    return found


def _check_cold_page_images(database_fd, journal_fd, code):
    """Prove that a cold journal contains only exact preimages of this database."""
    header = os.pread(journal_fd, 28, 0)
    database_header = os.pread(database_fd, 18, 0)
    _require(len(header) == 28 and header[:12] == bytes(12)
             and len(database_header) == 18 and database_header.startswith(b"SQLite format 3\0"), code)
    nonce, pages, sector_size, page_size = struct.unpack(">4I", header[12:])
    database_page_size = int.from_bytes(database_header[16:18], "big")
    if database_page_size == 1:
        database_page_size = 65536
    _require(512 <= sector_size <= 65536 and sector_size & (sector_size - 1) == 0
             and 512 <= page_size <= 65536 and page_size & (page_size - 1) == 0
             and page_size == database_page_size and pages > 0
             and os.fstat(database_fd).st_size == pages * page_size, code)
    stride = page_size + 8
    body = os.fstat(journal_fd).st_size - sector_size
    records, trailing = divmod(body, stride)
    _require(0 < records <= pages and trailing == 0
             and os.pread(journal_fd, sector_size - 28, 28) == bytes(sector_size - 28), code)
    seen = set()
    for offset in range(sector_size, sector_size + body, stride):
        record = os.pread(journal_fd, stride, offset)
        _require(len(record) == stride, code)
        page_number, = struct.unpack(">I", record[:4])
        checksum, = struct.unpack(">I", record[-4:])
        page = record[4:-4]
        _require(1 <= page_number <= pages and page_number not in seen
                 and checksum == (nonce + sum(page[index] for index in range(page_size - 200, -1, -200))) & 0xFFFFFFFF
                 and page == os.pread(database_fd, page_size, (page_number - 1) * page_size), code)
        seen.add(page_number)


def _clear_cold_rollback(directory, database, database_fd, check_names, verify_readonly, code, *, verify_pages=False):
    found = check_names()
    if found is None:
        return
    name = database + "-journal"
    database_revision = _revision(os.fstat(database_fd))
    with os.fdopen(os.open(name, FILE_FLAGS, dir_fd=directory), "rb") as rollback:
        def verify_cold():
            current = check_names()
            retained = os.fstat(rollback.fileno())
            prefix = os.pread(rollback.fileno(), 28, 0)
            _require(current is not None and _revision(current) == _revision(retained) == _revision(found)
                     and len(prefix) == 28 and prefix[:12] == bytes(12), code)

        verify_cold()
        verify_readonly(verify_cold)
        with os.fdopen(os.open(database, FILE_FLAGS | os.O_RDWR, dir_fd=directory), "rb") as guard:
            identity = database_revision[:2]
            _require({fd for fd, value in _open_descriptors().items() if value == identity}
                     == {database_fd, guard.fileno()}, code)
            try:
                # The Linux SQLite VFS uses POSIX record locks on this inode.
                # Cover its shared, reserved and pending bytes without letting
                # SQLite recover a possibly changed sidecar while opening it.
                fcntl.lockf(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise Refused(code) from exc
            _require(_revision(os.fstat(guard.fileno())) == _revision(os.fstat(database_fd)) == database_revision, code)
            if verify_pages:
                _check_cold_page_images(database_fd, rollback.fileno(), code)
            verify_cold()
            _require(_revision(os.fstat(database_fd)) == database_revision, code)
            os.unlink(name, dir_fd=directory)
            os.fsync(directory)


@contextmanager
def _private_connection(path, expected, *, readonly=False):
    mode = "ro" if readonly else "rw"
    previous = _open_descriptors()
    with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=1, isolation_level=None)) as connection:
        _require(any(identity == expected and previous.get(fd) != identity
                     for fd, identity in _open_descriptors().items()), _QUEUE_CUSTODY)
        connection.row_factory = sqlite3.Row
        yield connection


def _cre_effect_schema(connection, *, include_audit=False):
    tables = ("cre_side_effects", "cre_events" if include_audit else "cre_side_effects")
    return [tuple(row) for row in connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE tbl_name IN (?,?) ORDER BY type,name", tables,
    )]


@cache
def _cre_reference_schema(include_audit=False):
    from ..reliability.store import MIGRATIONS as CRE_MIGRATIONS

    with closing(sqlite3.connect(":memory:")) as connection:
        for _, _, sql in CRE_MIGRATIONS:
            connection.executescript(sql)
        return tuple(version for version, _, _ in CRE_MIGRATIONS), _cre_effect_schema(connection, include_audit=include_audit)


@dataclass(frozen=True)
class _PrivateJournal:
    root_fd: int
    directory: int
    fd: int
    custody: _ClaimCustody

    @property
    def path(self):
        return Path(f"/proc/self/fd/{self.directory}/incidents.sqlite3")

    def check_names(self, *, allow_rollback=False):
        folder = _private_entry(self.root_fd, "supervisor")
        _require(folder is not None and stat.S_ISDIR(folder.st_mode) and folder.st_uid == os.getuid()
                 and stat.S_IMODE(folder.st_mode) == 0o700
                 and _identity(folder) == _identity(os.fstat(self.directory)) == self.custody.journal_directory_id,
                 JOURNAL_UNVERIFIED)
        info = _private_entry(self.directory, "incidents.sqlite3")
        _private_file(info, code=JOURNAL_UNVERIFIED)
        _private_file(os.fstat(self.fd), code=JOURNAL_UNVERIFIED)
        header = os.pread(self.fd, 20, 0)
        _require(_identity(info) == _identity(os.fstat(self.fd)) == self.custody.journal_id
                 and header.startswith(b"SQLite format 3\x00") and header[18:20] == b"\x01\x01"
                 and all(_private_entry(self.directory, "incidents.sqlite3" + suffix) is None for suffix in ("-wal", "-shm")),
                 JOURNAL_UNVERIFIED)
        rollback = _private_entry(self.directory, "incidents.sqlite3-journal")
        if rollback is not None:
            _require(allow_rollback, JOURNAL_UNVERIFIED)
            _private_file(rollback, code=JOURNAL_UNVERIFIED)
        return rollback

    def check_schema(self, connection, *, include_audit=False):
        versions, schema = _cre_reference_schema(include_audit)
        found = tuple(row[0] for row in connection.execute(
            "SELECT version FROM cre_schema_version ORDER BY version LIMIT ?", (len(versions) + 1,),
        ))
        _require(found == versions and _cre_effect_schema(connection, include_audit=include_audit) == schema, JOURNAL_UNVERIFIED)

    def has_history(self, connection, attempt_id):
        from ..reliability.recovery import _PRIVATE_LAUNCH_PREFIX

        history = connection.execute("SELECT 1 FROM cre_side_effects WHERE idem_key GLOB ? LIMIT 1",
                                     (f"{_PRIVATE_LAUNCH_PREFIX}{attempt_id}:*",)).fetchone()
        return history is not None

    def clear_cold_rollback(self):
        def verify_readonly(check_cold):
            with _private_connection(self.path, self.custody.journal_id, readonly=True) as connection:
                connection.execute("BEGIN")
                self.check_schema(connection, include_audit=True)
                check_cold()

        _clear_cold_rollback(self.directory, "incidents.sqlite3", self.fd,
                             lambda: self.check_names(allow_rollback=True), verify_readonly, JOURNAL_UNVERIFIED)
        self.check_names()


@contextmanager
def _journal_custody(root_fd, custody):
    _require(custody is not None, JOURNAL_UNVERIFIED)
    with ExitStack() as stack:
        try:
            directory = os.open("supervisor", DIRECTORY_FLAGS, dir_fd=root_fd)
            stack.callback(os.close, directory)
            fd = os.open("incidents.sqlite3", FILE_FLAGS, dir_fd=directory)
            stack.callback(os.close, fd)
        except OSError as exc:
            raise Refused(JOURNAL_UNVERIFIED) from exc
        yield _PrivateJournal(root_fd, directory, fd, custody)


@contextmanager
def _claim_journal(root_fd, custody, attempt_id):
    """Check current journal history on the inode authorized by the signed product manifest."""
    with _journal_custody(root_fd, custody) as journal, ExitStack() as stack:
        try:
            journal.check_names()
            connection = stack.enter_context(_private_connection(journal.path, custody.journal_id, readonly=True))
        except (OSError, sqlite3.Error, Refused) as exc:
            raise Refused(JOURNAL_UNVERIFIED) from exc

        def verify():
            try:
                journal.check_names()
                journal.check_schema(connection)
                history = journal.has_history(connection, attempt_id)
                journal.check_names()
            except (OSError, sqlite3.Error) as exc:
                raise Refused(JOURNAL_UNVERIFIED) from exc
            _require(not history, CLAIM_HELD)

        verify()
        yield verify


@contextmanager
def _prepared_claim_authority(root, source, envelope, worker_grant):
    """Join original Fabro, worker and CRE journal custody under one operations fence."""
    with _prepared_worker_authority(root, source, envelope, worker_grant) as (evidence, root_fd, verify_worker, max_queued):
        with _claim_journal(root_fd, evidence.claim_custody, f"{evidence.order_id}-a1") as verify_journal:
            def verify():
                return _checked_launch_window(verify_worker, verify_journal)

            verify()
            yield evidence, root_fd, verify, max_queued


def _checked_launch_window(verify_worker, verify_journal=None):
    start, end = verify_worker()
    if verify_journal is not None:
        verify_journal()
    checked_at = datetime.now(UTC)
    _require(start <= checked_at < end, EXPIRED)
    return checked_at, (start, end)


def _queue_schema(connection):
    return [tuple(row) for row in connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
    )]


@cache
def _prepared_queue_schema(version):
    with closing(sqlite3.connect(":memory:")) as connection:
        if version in (_PRE_SEND_CLOSED_VERSION, PRIVATE_UNADOPTED_SETTLEMENT_VERSION, PRIVATE_CANCEL_VERSION, PRIVATE_CANCEL_TERMINAL_VERSION):
            connection.execute("BEGIN")
        Store._migrate(connection, through=version)
        return _queue_schema(connection)


class _PrivateQueueCustody:
    """Check the existing queue names, mode and signed ownership without a writer."""

    def __init__(self, root, root_fd, directory, evidence, envelope, recheck):
        self.root, self.root_fd, self.directory = root, root_fd, directory
        self.evidence, self.envelope = evidence, envelope
        self.recheck = recheck
        self.path = root / "conductor" / _QUEUE_NAME
        self.request_digest = digest(envelope)

    def _anchor(self, fd):
        return {
            "schema": "forge-c/private-prepared-queue/1",
            "scope": PRIVATE_INTAKE_SCOPE,
            "root": list(_identity(os.fstat(self.root_fd))),
            "directory": list(_identity(os.fstat(self.directory))),
            "database": list(_identity(os.fstat(fd))),
            "lock": list(self.evidence.operations_lock_id),
        }

    def _current(self, *, check_authority=True):
        if check_authority:
            self.recheck()
        info = _private_entry(self.root_fd, "conductor")
        _require(info is not None and (info.st_uid, stat.S_IMODE(info.st_mode)) == (os.getuid(), 0o700)
                 and _identity(info) == _identity(os.fstat(self.directory)), _QUEUE_CUSTODY)

    def _sidecars(self, name, *, allow_journal=False):
        for suffix in ("-wal", "-shm", "-journal"):
            info = _private_entry(self.directory, name + suffix)
            if info is not None:
                _require(allow_journal and suffix == "-journal", _QUEUE_CUSTODY)
                _private_file(info)

    def _authentic(self, name, fd, marker, *, links=1):
        info = os.fstat(fd)
        _private_file(info, links)
        named = _private_entry(self.directory, name)
        expected = _object(marker, LIMIT, _QUEUE_CUSTODY)
        actual = self._anchor(fd)
        header = os.pread(fd, 20, 0)
        _require(all(expected.get(key) == value for key, value in actual.items())
                 and set(expected) == set(actual) | {"order_id", "envelope_sha256"}
                 and canonical(expected) == marker and _queue_xattr(fd) == marker, _QUEUE_CUSTODY)
        _require(named is not None and _identity(named) == _identity(info)
                 and header.startswith(b"SQLite format 3\x00") and header[18:20] == b"\x01\x01", _QUEUE_CUSTODY)
        return expected

    @staticmethod
    def _check_queue(connection, marker, *, expected_version=None, allow_settled=False, allow_ended=False,
                     allow_pre_send_closed=False, allow_unadopted_settled=False, allow_cancel=False, allow_cancel_terminal=False):
        versions = [row[0] for row in connection.execute(
            "SELECT version FROM afo_schema_version ORDER BY version LIMIT ?", (PRIVATE_CANCEL_TERMINAL_VERSION + 1,)
        )]
        version = len(versions)
        record = connection.execute("SELECT value FROM afo_control WHERE key=?", (PRIVATE_INTAKE_OWNER,)).fetchone()
        supported = (_PARKED_QUEUE_VERSION, _CLAIM_QUEUE_VERSION, PRIVATE_SEND_FENCE_VERSION, PRIVATE_ADOPTION_VERSION)
        _require((version in supported or (allow_settled and version == PRIVATE_SETTLEMENT_VERSION)
                  or (allow_ended and version == PRIVATE_ENDED_SETTLEMENT_VERSION)
                  or (allow_pre_send_closed and version == _PRE_SEND_CLOSED_VERSION)
                  or (allow_unadopted_settled and version == PRIVATE_UNADOPTED_SETTLEMENT_VERSION)
                  or (allow_cancel and version == PRIVATE_CANCEL_VERSION)
                  or (allow_cancel_terminal and version == PRIVATE_CANCEL_TERMINAL_VERSION))
                 and (expected_version is None or expected_version == version)
                 and versions == list(range(1, version + 1))
                 and _queue_schema(connection) == _prepared_queue_schema(version)
                 and record is not None and record["value"] == marker.decode(), _QUEUE_CUSTODY)
        return version

    def _check_existing(self, fd, marker, links, *, check_authority=True):
        self._current(check_authority=check_authority)
        self._authentic(_QUEUE_NAME, fd, marker, links=links)
        _require(_queue_xattr(self.root_fd) == marker, _QUEUE_CUSTODY)
        self._sidecars(_QUEUE_NAME, allow_journal=True)

    @contextmanager
    def _enrolled_queue(self):
        self._current()
        marker = _queue_xattr(self.root_fd)
        _require(marker is not None and _private_entry(self.directory, _QUEUE_PENDING) is None, _QUEUE_CUSTODY)
        fd = os.open(_QUEUE_NAME, FILE_FLAGS, dir_fd=self.directory)
        with os.fdopen(fd, "rb"):
            proof = self._authentic(_QUEUE_NAME, fd, marker)
            _require((proof["order_id"], proof["envelope_sha256"])
                     == (self.evidence.order_id, self.request_digest), _QUEUE_CUSTODY)
            yield fd, marker


class _ParkedIntake(_PrivateQueueCustody):
    """One verified writer using the AFO schema under the original operations fence."""

    def __init__(self, root, root_fd, directory, evidence, envelope, max_queued, recheck):
        super().__init__(root, root_fd, directory, evidence, envelope, recheck)
        self.max_queued = max_queued

    def _write_first_image(self):
        self._current()
        self._sidecars(_QUEUE_NAME)
        self._sidecars(_QUEUE_PENDING)
        fd = os.open(_QUEUE_PENDING, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=self.directory)
        with os.fdopen(fd, "wb") as stream, closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
            marker = canonical({**self._anchor(fd), "order_id": self.evidence.order_id,
                                "envelope_sha256": self.request_digest})
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE")
            store = Store(self.path, _prepared_connection=connection)
            store._migrate(connection, through=_PARKED_QUEUE_VERSION)
            connection.execute("INSERT INTO afo_control VALUES (?,?,?,?)",
                               (PRIVATE_INTAKE_OWNER, marker.decode(), utc_now(), store.producer))
            store._submit_in(connection, self.envelope, self.evidence.order_id, self.max_queued, private=True)
            connection.execute("COMMIT")
            stream.write(connection.serialize())
            stream.flush()
            os.setxattr(fd, _QUEUE_ATTR, marker, os.XATTR_CREATE)
            os.fsync(fd)
        os.fsync(self.directory)
        self._current()
        os.setxattr(self.root_fd, _QUEUE_ATTR, marker, os.XATTR_CREATE)
        os.fsync(self.root_fd)
        return marker

    def _publish(self, marker):
        name = _QUEUE_PENDING
        self._sidecars(_QUEUE_NAME)
        self._sidecars(name)
        fd = os.open(name, FILE_FLAGS, dir_fd=self.directory)
        with os.fdopen(fd, "rb"):
            proof = self._authentic(name, fd, marker)
            if proof["order_id"] != self.evidence.order_id or proof["envelope_sha256"] != self.request_digest:
                raise QueueError("CONFLICT", self.evidence.order_id)
            anchor = Path(f"/proc/self/fd/{self.directory}") / name
            with _private_connection(anchor, _identity(os.fstat(fd)), readonly=True) as connection:
                self._check_queue(connection, marker, expected_version=_PARKED_QUEUE_VERSION)
                row = connection.execute("SELECT launch_scope, launch_envelope_sha256, manifest_sha256 "
                                         "FROM afo_work_orders WHERE order_id=?", (self.evidence.order_id,)).fetchone()
                _require(row is not None and tuple(row) == (PRIVATE_INTAKE_SCOPE, self.request_digest,
                                                           self.evidence.manifest_sha256), _QUEUE_CUSTODY)
            os.fsync(self.root_fd)
            self._current()
            _require(_queue_xattr(self.root_fd) == marker, _QUEUE_CUSTODY)
            self._authentic(name, fd, marker)
            self._sidecars(_QUEUE_NAME)
            os.link(name, _QUEUE_NAME, src_dir_fd=self.directory, dst_dir_fd=self.directory, follow_symlinks=False)
            os.fsync(self.directory)
            os.unlink(name, dir_fd=self.directory)
            os.fsync(self.directory)
        return self.evidence.order_id, True

    @contextmanager
    def _existing_transaction(self, fd, marker, *, links=1, before_commit=None, adopting=False, authorize_commit=None,
                              settling=False, sealed_queue_revision=None, authorize_migration=None, capture_commit=None,
                              authorize_unadopted_migration=None, authorize_cancel=None, authorize_cancel_terminal=None):
        pre_send = authorize_migration is not None
        unadopted = authorize_unadopted_migration is not None
        cancel = authorize_cancel is not None
        cancel_terminal = authorize_cancel_terminal is not None
        _require(sum((pre_send, unadopted, cancel, cancel_terminal)) <= 1, ADOPTION_HELD)
        _require(not adopting or (before_commit is not None and authorize_commit is not None), ADOPTION_HELD)
        _require(not settling or adopting, ADOPTION_HELD)
        _require(sealed_queue_revision is None or settling, ADOPTION_HELD)
        _require(not (pre_send or unadopted or cancel or cancel_terminal) or
                 (settling and sealed_queue_revision is not None and capture_commit is not None),
                 ADOPTION_HELD)
        _require(capture_commit is None or pre_send or unadopted or cancel or cancel_terminal, ADOPTION_HELD)
        self._check_existing(fd, marker, links, check_authority=not adopting)
        if settling:
            self._sidecars(_QUEUE_NAME)
        anchor = Path(f"/proc/self/fd/{self.directory}") / _QUEUE_NAME
        committing = False
        try:
            with _private_connection(anchor, _identity(os.fstat(fd))) as connection:
                self._check_existing(fd, marker, links, check_authority=not adopting)
                connection.execute("PRAGMA synchronous=EXTRA")
                connection.execute("PRAGMA foreign_keys=ON")
                if adopting:
                    connection.execute("PRAGMA cache_spill=OFF")
                    previous = _open_descriptors()
                if settling:
                    self._sidecars(_QUEUE_NAME)
                connection.execute("BEGIN EXCLUSIVE" if adopting else "BEGIN IMMEDIATE")
                self._current(check_authority=not adopting)
                if settling:
                    self._sidecars(_QUEUE_NAME)
                version = self._check_queue(connection, marker, allow_cancel=cancel or cancel_terminal)
                expected = (PRIVATE_PRE_SEND_PREDECESSORS if pre_send else
                            (PRIVATE_SEND_FENCE_VERSION,) if unadopted else
                            (PRIVATE_SEND_FENCE_VERSION, PRIVATE_ADOPTION_VERSION, PRIVATE_CANCEL_VERSION) if cancel
                            else (PRIVATE_CANCEL_VERSION,) if cancel_terminal
                            else (PRIVATE_ADOPTION_VERSION,))
                _require(not settling or version in expected, _QUEUE_CUSTODY)
                migration_scope = (marker, version, authorize_migration) if pre_send else None
                unadopted_scope = (marker, version, authorize_unadopted_migration) if unadopted else None
                cancel_scope = (marker, version, authorize_cancel) if cancel and version != PRIVATE_CANCEL_VERSION else None
                terminal_scope = (marker, version, authorize_cancel_terminal) if cancel_terminal else None
                yield Store(self.path, _prepared_connection=connection, _pre_send_migration_scope=migration_scope,
                            _unadopted_migration_scope=unadopted_scope, _cancel_migration_scope=cancel_scope,
                            _cancel_terminal_migration_scope=terminal_scope), connection, version
                self._check_existing(fd, marker, links, check_authority=not adopting)
                if adopting:
                    journal = _private_entry(self.directory, _QUEUE_NAME + "-journal")
                    _private_file(journal)
                    rollback_fds = [opened for opened, identity in _open_descriptors().items()
                                    if identity == _identity(journal) and previous.get(opened) != identity]
                    _require(bool(rollback_fds), _QUEUE_CUSTODY)
                if before_commit is not None:
                    before_commit(connection)
                if adopting:
                    if sealed_queue_revision is not None:
                        authorize_commit()
                    if settling:
                        self._check_existing(fd, marker, links, check_authority=False)
                        _require(_private_entry(self.directory, _QUEUE_PENDING) is None, _QUEUE_CUSTODY)
                    current = _private_entry(self.directory, _QUEUE_NAME + "-journal")
                    _require(current is not None and _revision(current) == _revision(journal)
                             and any(_revision(os.fstat(opened)) == _revision(journal) for opened in rollback_fds),
                             _QUEUE_CUSTODY)
                    if sealed_queue_revision is None:
                        authorize_commit()
                    else:
                        _require(_revision(os.fstat(fd)) == sealed_queue_revision, _QUEUE_CUSTODY)
                    if cancel_terminal:
                        authorize_commit()
                committing = before_commit is not None
                connection.execute("COMMIT")
                if capture_commit is not None:
                    capture_commit()
            os.fsync(self.directory)
        except Exception as exc:
            if committing and (cancel or cancel_terminal or isinstance(exc, (sqlite3.Error, OSError))):
                raise QueueError(COMMIT_UNKNOWN) from exc
            raise

    def clear_cold_queue_rollback(self, fd, marker, *, settling=False):
        name = _QUEUE_NAME + "-journal"
        if _private_entry(self.directory, name) is None:
            return

        def check_names():
            self._check_existing(fd, marker, 1)
            _require(_private_entry(self.directory, _QUEUE_PENDING) is None, _QUEUE_CUSTODY)
            return _private_entry(self.directory, name)

        def verify_readonly(check_cold):
            anchor = Path(f"/proc/self/fd/{self.directory}") / _QUEUE_NAME
            with _private_connection(anchor, _identity(os.fstat(fd)), readonly=True) as connection:
                connection.execute("BEGIN")
                version = self._check_queue(connection, marker, allow_settled=settling)
                expected = (PRIVATE_ADOPTION_VERSION, PRIVATE_SETTLEMENT_VERSION) if settling else (
                    PRIVATE_SEND_FENCE_VERSION, PRIVATE_ADOPTION_VERSION,
                )
                _require(version in expected, _QUEUE_CUSTODY)
                check_cold()

        _clear_cold_rollback(self.directory, _QUEUE_NAME, fd, check_names, verify_readonly, _QUEUE_CUSTODY)
        self._sidecars(_QUEUE_NAME)

    def _submit_existing(self, marker, pending):
        fd = os.open(_QUEUE_NAME, FILE_FLAGS, dir_fd=self.directory)
        with os.fdopen(fd, "rb"):
            links = 2 if pending is not None else 1
            proof = self._authentic(_QUEUE_NAME, fd, marker, links=links)
            if pending is not None:
                _private_file(pending, 2)
                _require(_identity(pending) == _identity(os.fstat(fd)), _QUEUE_CUSTODY)
            if proof["order_id"] != self.evidence.order_id or proof["envelope_sha256"] != self.request_digest:
                raise QueueError("CONFLICT", self.evidence.order_id)
            with self._existing_transaction(fd, marker, links=links) as (store, connection, _):
                result = store._submit_in(connection, self.envelope, self.evidence.order_id, self.max_queued, private=True)
            if pending is not None:
                self._current()
                self._authentic(_QUEUE_NAME, fd, marker, links=links)
                current = _private_entry(self.directory, _QUEUE_PENDING)
                _private_file(current, links)
                _require(_identity(current) == _identity(os.fstat(fd)), _QUEUE_CUSTODY)
                os.unlink(_QUEUE_PENDING, dir_fd=self.directory)
                os.fsync(self.directory)
            os.fsync(self.root_fd)
        return result

    def claim(self, *, entering_commit=None):
        with self._enrolled_queue() as (fd, marker):
            claim = _PreparedClaim(self.evidence, self.envelope, _identity(os.fstat(fd)))

            def verify_before_commit(connection):
                nonlocal authority_window
                _require(claim.replay(connection) == receipt, CLAIM_HELD)
                lease = None if replayed else claim.lease(connection, receipt)
                checked_at, authority_window = self.recheck()
                if lease is not None:
                    _require(lease["heartbeat_epoch"] <= checked_at.timestamp() < lease["expires_epoch"], CLAIM_HELD)
                if entering_commit is not None:
                    entering_commit()

            with self._existing_transaction(fd, marker, before_commit=verify_before_commit) as (store, connection, version):
                _require(version in (_PARKED_QUEUE_VERSION, _CLAIM_QUEUE_VERSION), CLAIM_HELD)
                replayed = version == _CLAIM_QUEUE_VERSION
                authority_window = None
                if replayed:
                    receipt = claim.replay(connection)
                else:
                    checked_at, _ = self.recheck()
                    receipt = claim.create(store, connection, marker, checked_at)
            if replayed:
                start, end = authority_window
                _require(start <= datetime.now(UTC) < end, EXPIRED)
        return {key: receipt[key] for key in ("order_id", "attempt_id", "command_id", "nonce")} | {
            "status": "CLAIMED", "replayed": replayed,
        }

    def reserve_product(self, *, entering_commit=None):
        with self._enrolled_queue() as (fd, marker):
            claim = _PreparedClaim(self.evidence, self.envelope, _identity(os.fstat(fd)))

            def verify_before_commit(connection):
                nonlocal authority_window
                _require(claim.replay(connection) == receipt, CLAIM_HELD)
                _require(reservation.read(connection) == lease_epoch, RESERVATION_HELD)
                checked_at, authority_window = self.recheck()
                reservation.check_deadline(checked_at)
                if entering_commit is not None:
                    entering_commit()

            with self._existing_transaction(fd, marker, before_commit=verify_before_commit) as (store, connection, version):
                _require(version == _CLAIM_QUEUE_VERSION, CLAIM_HELD)
                receipt = claim.replay(connection)
                order = claim._order(connection, code=CLAIM_HELD)
                reservation = _PrivateReservation(self.evidence, self.envelope["model_profile"], order, receipt)
                checked_at, authority_window = self.recheck()
                reservation.check_deadline(checked_at)
                lease_epoch = reservation.read(connection)
                replayed = lease_epoch is not None
                if not replayed:
                    lease_epoch = reservation.book(store, connection, checked_at)
            if replayed:
                start, end = authority_window
                checked_at = datetime.now(UTC)
                _require(start <= checked_at < end, EXPIRED)
                reservation.check_deadline(checked_at)
        return {"status": "RESERVED", "order_id": receipt["order_id"], "attempt_id": receipt["attempt_id"],
                "nonce": receipt["nonce"], "job_id": reservation.job["job_id"], "lease_epoch": lease_epoch,
                "replayed": replayed}

    def prepare_dispatch(self, *, entering_commit=None):
        with self._enrolled_queue() as (fd, marker):
            claim = _PreparedClaim(self.evidence, self.envelope, _identity(os.fstat(fd)))

            def verify_before_commit(connection):
                nonlocal authority_window
                _require(claim.replay(connection) == claimed, CLAIM_HELD)
                claim.lease(connection, claimed)
                _, _, found = reservation._projection(connection, allow_intent=True)
                _require(found == intent, DISPATCH_INTENT_HELD)
                checked_at, authority_window = self.recheck()
                reservation.check_deadline(checked_at)
                _require(checked_at >= datetime.fromisoformat(intent["recorded_at"]), DISPATCH_INTENT_HELD)
                if entering_commit is not None:
                    entering_commit()

            with self._existing_transaction(fd, marker, before_commit=verify_before_commit) as (store, connection, version):
                _require(version == _CLAIM_QUEUE_VERSION, CLAIM_HELD)
                claimed = claim.replay(connection)
                claim.lease(connection, claimed)
                order = claim._order(connection, code=CLAIM_HELD)
                reservation = _PrivateReservation(self.evidence, self.envelope["model_profile"], order, claimed)
                checked_at, authority_window = self.recheck()
                reservation.check_deadline(checked_at)
                intent, replayed = reservation.prepare_dispatch(store, connection, checked_at)
        if replayed:
            start, end = authority_window
            checked_at = datetime.now(UTC)
            _require(start <= checked_at < end, EXPIRED)
            reservation.check_deadline(checked_at)
        return {"status": "DISPATCH_INTENT_RECORDED", "order_id": claimed["order_id"],
                "attempt_id": claimed["attempt_id"], "nonce": intent["nonce"], "job_id": intent["job_id"],
                "lease_epoch": intent["lease_epoch"], "revision": intent["intent_revision"], "replayed": replayed}

    def acquire_send_fence(self, owner_id, *, entering_commit=None):
        _require(isinstance(owner_id, str) and _SENDER_OWNER.fullmatch(owner_id) is not None, SEND_FENCE_HELD)
        with self._enrolled_queue() as (fd, marker):
            claim = _PreparedClaim(self.evidence, self.envelope, _identity(os.fstat(fd)))
            fence = _PrivateSendFence(claim, self.evidence, self.envelope["model_profile"])

            def verify_before_commit(connection):
                nonlocal authority_window
                final = fence.read(connection, PRIVATE_SEND_FENCE_VERSION)
                _require(final.receipt == acquired, SEND_FENCE_HELD)
                checked_at, authority_window = self.recheck()
                final.check_interval(checked_at, authority_window)
                if entering_commit is not None:
                    entering_commit()

            with self._existing_transaction(fd, marker, before_commit=verify_before_commit) as (store, connection, version):
                projection = fence.read(connection, version)
                predecessor = projection.receipt
                checked_at, authority_window = self.recheck()
                projection.check_interval(checked_at, authority_window, require_live=False)
                replayed = checked_at.timestamp() < predecessor["scheduler_expires_epoch"]
                if replayed:
                    _require(version == PRIVATE_SEND_FENCE_VERSION and predecessor["scheduler_owner"] == owner_id, SCHEDULER_BUSY)
                    acquired = predecessor
                else:
                    acquired = fence.transfer(store, connection, marker, version, projection, owner_id, checked_at)
        if replayed:
            projection.check_interval(datetime.now(UTC), authority_window)
        return acquired, replayed

    def submit(self):
        self._current()
        marker = _queue_xattr(self.root_fd)
        pending = _private_entry(self.directory, _QUEUE_PENDING)
        if _private_entry(self.directory, _QUEUE_NAME) is not None:
            _require(marker is not None, _QUEUE_CUSTODY)
            return self._submit_existing(marker, pending)
        self._sidecars(_QUEUE_NAME)
        if marker is not None:
            _require(pending is not None, _QUEUE_CUSTODY)
        else:
            if pending is not None:
                _private_file(pending)
                self._sidecars(_QUEUE_PENDING)
                os.unlink(_QUEUE_PENDING, dir_fd=self.directory)
            marker = self._write_first_image()
        return self._publish(marker)



@cache
def _claim_validator():
    path = SCHEMA.with_name("private-prepared-claim.schema.json")
    return Draft202012Validator(strict_json(path.read_bytes(), LIMIT))


def _private_mission_id(identity):
    return "private-native-" + digest([identity.order_id, identity.manifest_sha256])


class _PreparedClaim:
    """One finite claim for the queue, mission and original native identities."""

    def __init__(self, checked, envelope, queue_id):
        self.checked = checked
        self.envelope = envelope
        self.oid = checked.order_id
        self.aid = f"{self.oid}-a1"
        self.idempotency_key = f"launch:{self.aid}"
        self.cid = Store._command_id("FABRO_LAUNCH", self.idempotency_key)
        self.mid = _private_mission_id(checked)
        self.key = f"order:{self.oid}"
        self.binding = {
            "schema": "forge-c/private-prepared-claim/1",
            "order_id": self.oid, "attempt_id": self.aid, "command_id": self.cid,
            "launch_scope": PRIVATE_INTAKE_SCOPE, "manifest_sha256": checked.manifest_sha256,
            "envelope_sha256": digest(envelope), "operations_epoch": checked.operations_epoch,
            "operations_lock_id": list(checked.operations_lock_id), "queue_id": list(queue_id),
            "journal_id": list(checked.claim_custody.journal_id),
            "worker_manifest_sha256": checked.worker_manifest_sha256, "mission_id": self.mid,
            "fabro_instance_sha256": digest(asdict(checked.instance)),
            "product_policy_sha256": checked.product.policy_sha256, "product_grant": checked.product.grant,
            "work_order": checked.work_order,
        }
        self.mission_limits = {
            "max_attempts": 1, "max_jobs": 0, "max_requests": 0, "max_tokens": 1, "max_tools": 0,
            "max_corrections": 0, "deadline": checked.deadline_epoch_ms / 1000,
        }

    def _order(self, connection, *, code=_QUEUE_CUSTODY, original_order=None):
        order = original_order
        if order is None:
            orders = connection.execute("SELECT * FROM afo_work_orders LIMIT 2").fetchall()
            _require(len(orders) <= 1, _QUEUE_CUSTODY)
            _require(bool(orders), code)
            order = orders[0]
        expected = {
            "order_id": self.oid, "tenant_scope": self.envelope["tenant_scope"],
            "request_id": self.envelope["request_id"], "input_manifest_ref": self.envelope["input_manifest_ref"],
            "manifest_sha256": self.binding["manifest_sha256"], "launch_scope": PRIVATE_INTAKE_SCOPE,
            "launch_envelope_sha256": self.binding["envelope_sha256"],
            "priority": self.envelope.get("priority", "NORMAL"),
        }
        _require(all(order[key] == value for key, value in expected.items())
                 and _stored_object(order["envelope"], code) == self.envelope, code)
        return order

    def _mission(self, created_at):
        return {"mission_id": self.mid, "lineage": self.mid, "limits": self.mission_limits,
                "authorization_ref": self.checked.product.grant, "created_at": created_at}

    @staticmethod
    def _payload(record, record_sha):
        return {"attempt_id": record["attempt_id"], "operations_epoch": record["operations_epoch"],
                "private_claim": record, "private_claim_sha256": record_sha}

    def _refs(self, record):
        return [f"nonce:{record['nonce']}", f"dispatched_epoch:{record['dispatch_epoch']}"]

    def lease(self, connection, receipt, *, code=CLAIM_HELD):
        row = connection.execute("SELECT * FROM afo_leases WHERE scope=?", (PRIVATE_SCHEDULER_SCOPE,)).fetchone()
        _require(row is not None and (row["owner_id"], row["epoch"], row["heartbeat_epoch"], row["expires_epoch"])
                 == (receipt["scheduler_owner"], receipt["scheduler_epoch"], receipt["scheduler_heartbeat_epoch"],
                     receipt["scheduler_expires_epoch"]), code)
        return row

    def create(self, store, connection, marker, now):
        order = self._order(connection)
        due = store._next_due_order(connection, self.checked.product.aging_seconds, now.timestamp())
        _require(order["state"] == "QUEUED" and due is not None
                 and (due["order_id"], due["launch_scope"]) == (self.oid, PRIVATE_INTAKE_SCOPE), CLAIM_HELD)
        _require(not connection.execute(
            "SELECT EXISTS (SELECT 1 FROM afo_attempts)"
            " OR EXISTS (SELECT 1 FROM afo_commands_outbox)"
            " OR EXISTS (SELECT 1 FROM afo_execution_evidence WHERE kind=?)"
            " OR EXISTS (SELECT 1 FROM afo_missions WHERE mission_id=? OR lineage=?)"
            " OR EXISTS (SELECT 1 FROM afo_mission_orders WHERE order_id=? OR mission_id=?)",
            (PRIVATE_CLAIM_KIND, self.mid, self.mid, self.oid, self.mid),
        ).fetchone()[0], CLAIM_HELD)
        owner = f"private-conductor-{os.getpid()}"
        heartbeat = now.timestamp()
        epoch = store._acquire_lease_in(connection, PRIVATE_SCHEDULER_SCOPE, owner, _SCHEDULER_TTL, heartbeat)
        _require(epoch is not None, SCHEDULER_BUSY)
        Store._migrate(connection, through=_CLAIM_QUEUE_VERSION)
        _ParkedIntake._check_queue(connection, marker, expected_version=_CLAIM_QUEUE_VERSION)
        validate_limits(self.mission_limits)
        mission = MissionLedger._register_in(connection, self._mission(utc_now()))
        MissionLedger._link_in(connection, self.mid, self.oid)
        record = {
            **self.binding, "admitted_order_version": order["version"] + 1, "nonce": secrets.token_hex(16),
            "scheduler_owner": owner, "scheduler_epoch": epoch, "scheduler_heartbeat_epoch": heartbeat,
            "scheduler_expires_epoch": heartbeat + _SCHEDULER_TTL, "mission_sha256": digest(mission),
            "dispatch_epoch": round(heartbeat),
        }
        _require(_claim_validator().is_valid(record), CLAIM_HELD)
        record_sha = digest(record)
        connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                           (self.key, PRIVATE_CLAIM_KIND, canonical(record).decode(), record_sha))
        aid = store._admit_in(
            connection, self.oid, epoch=epoch, policy_sha256=record["product_policy_sha256"],
            authorization_id=record["product_grant"], max_concurrent=min(1, self.checked.product.max_concurrent),
            expected_version=order["version"], private_payload=self._payload(record, record_sha),
        )
        _require(aid == self.aid and connection.execute(
            "UPDATE afo_commands_outbox SET state='IN_FLIGHT',attempts=1"
            " WHERE command_id=? AND state='PENDING' AND attempts=0", (self.cid,)
        ).rowcount == 1, CLAIM_HELD)
        store._attempt_transition(connection, self.aid, "DISPATCH_PENDING",
                                  workspace_ref=f"workorder:{record['work_order']}", evidence_refs=self._refs(record))
        return record

    @staticmethod
    def _one(connection, sql, args=()):
        rows = connection.execute(sql, args).fetchmany(2)
        _require(len(rows) == 1, CLAIM_HELD)
        return rows[0]

    def read_claim(self, connection, *, adopted=False, settled=False, original_order=None):
        order = self._order(connection, code=CLAIM_HELD, original_order=original_order)
        if settled:
            order = {**dict(order), "state": "RUNNING", "version": order["version"] - 1, "terminal_reason": None}
        evidence = self._one(connection, "SELECT * FROM afo_execution_evidence WHERE kind=?", (PRIVATE_CLAIM_KIND,))
        record = _stored_object(evidence["record"], CLAIM_HELD)
        _require(evidence["job_id"] == self.key and _claim_validator().is_valid(record)
                 and all(record[key] == value for key, value in self.binding.items())
                 and evidence["record"] == canonical(record).decode() and evidence["sha256"] == digest(record)
                 and record["dispatch_epoch"] == round(record["scheduler_heartbeat_epoch"])
                 and record["scheduler_expires_epoch"] == record["scheduler_heartbeat_epoch"] + _SCHEDULER_TTL
                 and order["state"] == ("RUNNING" if adopted else "ADMITTED")
                 and order["authorization_id"] == record["product_grant"]
                 and order["policy_sha256"] == record["product_policy_sha256"]
                 and order["admitted_utc"] is not None, CLAIM_HELD)
        mission_row = self._one(connection, "SELECT * FROM afo_missions WHERE mission_id=? OR lineage=?",
                                (self.mid, self.mid))
        mission = _stored_object(mission_row["record"], CLAIM_HELD)
        _require(mission_row["mission_id"] == mission_row["lineage"] == self.mid
                 and isinstance(mission.get("created_at"), str) and mission == self._mission(mission["created_at"])
                 and mission_row["record"] == canonical(mission).decode()
                 and digest(mission) == record["mission_sha256"], CLAIM_HELD)
        link = self._one(connection, "SELECT * FROM afo_mission_orders WHERE order_id=? OR mission_id=?",
                         (self.oid, self.mid))
        _require((link["order_id"], link["mission_id"]) == (self.oid, self.mid), CLAIM_HELD)
        return order, record

    def replay(self, connection, *, before_send=None):
        order, record = self.read_claim(connection, original_order=before_send.order if before_send is not None else None)
        _require((order["version"], order["fencing_epoch"])
                 == (record["admitted_order_version"], record["scheduler_epoch"]), CLAIM_HELD)
        self._check_execution_projection(connection, record, record["scheduler_epoch"], predecessor=before_send,
                                         original_command=before_send.command if before_send is not None else None)
        return record

    def _check_execution_projection(self, connection, record, scheduler_epoch, *, adoption=None, predecessor=None,
                                    original_command=None):
        attempt = self._one(connection, "SELECT * FROM afo_attempts")
        if predecessor is not None:
            attempt = predecessor.attempt
        att = _stored_object(attempt["record"], CLAIM_HELD)
        original = {"schema_version": "1.0", "order_id": self.oid, "attempt_id": self.aid, "attempt_seq": 1,
                    "state": "DISPATCH_PENDING", "workspace_ref": f"workorder:{record['work_order']}",
                    "factory_revision": "pending", "created_utc": attempt["created_utc"], "fabro_run_id": None,
                    "fabro_server": None, "recovery_plan_id": None, "exit_status": None,
                    "terminal_package_status": None, "checkpoint_refs": [],
                    "evidence_refs": self._refs(record), "finished_utc": None}
        expected = original if adoption is None else {**original, "state": "RUNNING",
                    "factory_revision": adoption["source_revision"], "fabro_run_id": adoption["run_id"]}
        _require((attempt["attempt_id"], attempt["order_id"], attempt["seq"], attempt["state"], attempt["finished_utc"])
                 == (self.aid, self.oid, 1, expected["state"], None)
                 and not contracts.errors("attempt", att) and att == expected, CLAIM_HELD)
        command = original_command if original_command is not None else self._one(connection, "SELECT * FROM afo_commands_outbox")
        command_state, ack = ("IN_FLIGHT", None) if adoption is None else ("ACKED", f"fabro_run:{adoption['run_id']}")
        _require((command["command_id"], command["kind"], command["idempotency_key"], command["order_id"],
                  command["attempt_id"], command["state"], command["attempts"], command["fencing_epoch"],
                  command["ack_ref"], command["retry_not_before_epoch"], command["payload"])
                 == (self.cid, "FABRO_LAUNCH", self.idempotency_key, self.oid, self.aid, command_state, 1,
                     scheduler_epoch, ack, None, canonical(self._payload(record, digest(record))).decode()), CLAIM_HELD)
        return digest(original), digest({**dict(command), "state": "IN_FLIGHT", "ack_ref": None})


class _PrivateReservation:
    """Bind the existing product and inference records to one sealed no-inference claim."""

    def __init__(self, checked, profile, order, receipt):
        from .product_job import _job_id

        self.job = {
            "job_id": _job_id(receipt["attempt_id"]), "nonce": receipt["nonce"],
            "mission_id": receipt["mission_id"], "order_id": receipt["order_id"], "attempt_id": receipt["attempt_id"],
            "operations_epoch": receipt["operations_epoch"], "workspace": str(checked.workspace),
            "binding": str(checked.workspace / ".forge-run/durable-binding.json"), "profile": profile,
            "model": checked.author_model, "factory_revision": {"commit": checked.source_revision, "dirty": False},
            "policy_sha256": checked.product.policy_sha256, "reserved_tokens": 1, "work_class": "PRODUCT",
            "deadline_epoch": min(checked.deadline_epoch_ms / 1000, order["created_epoch"] + checked.product.wall_seconds),
            "execution_scope": PRIVATE_INTAKE_SCOPE, "qualification_only": True, "acceptance": "UNACCEPTED",
            "claim_sha256": digest(receipt),
        }
        self.claimed_at = receipt["scheduler_heartbeat_epoch"]
        self.scheduler_epoch = receipt["scheduler_epoch"]
        _require(checked.product.token_cap >= self.job["reserved_tokens"], RESERVATION_HELD)

    def check_deadline(self, checked_at):
        _require(checked_at.timestamp() < self.job["deadline_epoch"], EXPIRED)

    @staticmethod
    def _only(connection, table):
        rows = connection.execute(f"SELECT * FROM {table} LIMIT 2").fetchall()  # fixed existing table names
        _require(len(rows) <= 1, RESERVATION_HELD)
        return rows[0] if rows else None

    def read(self, connection):
        reserved, _, _ = self._projection(connection)
        return reserved["lease_epoch"] if reserved is not None else None

    def _projection(self, connection, *, allow_intent=False, fence_keys=(), adoption=None, predecessor=None):
        from .execution_lifecycle import Executions

        job = self.job
        stored = self._only(connection, "afo_product_jobs")
        accounting = self._only(connection, "afo_mission_executions")
        execution = self._only(connection, "afo_execution_liveness")
        owner = connection.execute("SELECT * FROM afo_resource_ownership WHERE resource='inference'").fetchone()
        if predecessor is not None:
            execution, owner = predecessor.execution, predecessor.inference
        holder = owner["holder"] if owner is not None else None
        _require(holder in (None, job["job_id"]), "INFERENCE_EXECUTION_BUSY")
        _require(not connection.execute(
            "SELECT EXISTS (SELECT 1 FROM afo_request_ledger)"
            " OR EXISTS (SELECT 1 FROM afo_resource_ownership WHERE resource='generation' AND holder IS NOT NULL)",
        ).fetchone()[0], RESERVATION_HELD)
        extra_evidence = connection.execute(
            "SELECT job_id,kind FROM afo_execution_evidence WHERE kind NOT IN (?,?) LIMIT ?",
            (PRIVATE_CLAIM_KIND, _DISPATCH_INTENT_KIND if allow_intent else PRIVATE_CLAIM_KIND, len(fence_keys) + 1),
        ).fetchall()
        _require({tuple(row) for row in extra_evidence} == set(fence_keys), RESERVATION_HELD)
        intent = None
        if allow_intent:
            rows = connection.execute("SELECT * FROM afo_execution_evidence WHERE kind=? LIMIT 2",
                                      (_DISPATCH_INTENT_KIND,)).fetchall()
            _require(len(rows) <= 1, DISPATCH_INTENT_HELD)
            intent = rows[0] if rows else None
        if stored is None and accounting is None and execution is None and holder is None:
            _require(intent is None, DISPATCH_INTENT_HELD)
            return None, None, None
        _require(stored is not None and accounting is not None and execution is not None and holder is not None,
                 RESERVATION_HELD)
        booking = _stored_object(stored["record"], RESERVATION_HELD)
        created_at = booking.get("reserved_utc")
        try:
            reserved_at = datetime.fromisoformat(created_at)
        except (TypeError, ValueError) as exc:
            raise Refused(RESERVATION_HELD) from exc
        _require(reserved_at.tzinfo is not None and reserved_at.utcoffset() == timedelta(0)
                 and self.claimed_at <= reserved_at.timestamp() < job["deadline_epoch"]
                 and stored["job_id"] == job["job_id"]
                 and stored["record"] == canonical({**job, "reserved_utc": created_at}).decode(), RESERVATION_HELD)
        expected = {
            "identity": job["job_id"], "kind": "PRODUCT", "reserved_tokens": 1, "reported_tokens": None,
            "charge": 1, "imported": False, "evidence_refs": [], "created_at": created_at,
        }
        _require((accounting["identity"], accounting["mission_id"], accounting["kind"])
                 == (job["job_id"], job["mission_id"], "PRODUCT")
                 and isinstance(created_at, str) and canonical(expected).decode() == accounting["record"], RESERVATION_HELD)
        epoch = owner["epoch"]
        _require(type(epoch) is int and epoch > 0 and owner["record"] == canonical({
            "mission_id": job["mission_id"], "lease_expiry_releases": False,
        }).decode(), RESERVATION_HELD)
        reserved = Executions._reserved_record(job["job_id"], job["mission_id"], job["nonce"], epoch)
        receipt = self._check_intent_receipt(intent, reserved, booking) if intent is not None else None
        required = reserved
        if receipt is not None:
            required = {**Executions._dispatch_intent_record(reserved), "revision": receipt["intent_revision"],
                        "last_reconciled_at": receipt["recorded_at"]}
        if adoption is not None:
            required = {**Executions._native_accepted_record(required, [adoption["run_id"]]),
                        "revision": adoption["execution_revision"] + 1, "last_reconciled_at": adoption["recorded_at"]}
        _require((execution["execution_id"], execution["job_id"], execution["mission_id"], execution["record"])
                 == (required["execution_id"], job["job_id"], job["mission_id"], canonical(required).decode()),
                 DISPATCH_INTENT_HELD if allow_intent else RESERVATION_HELD)
        return reserved, booking, receipt

    def _intent_receipt(self, reserved, booking, recorded_at):
        return {"schema": "forge-c/private-prepared-dispatch-intent/1", "job_id": reserved["job_id"],
                "execution_id": reserved["execution_id"], "nonce": reserved["launch_nonce"],
                "claim_sha256": booking["claim_sha256"], "reservation_sha256": digest(booking),
                "lease_epoch": reserved["lease_epoch"], "scheduler_epoch": self.scheduler_epoch,
                "intent_revision": 2, "recorded_at": recorded_at}

    def _check_intent_receipt(self, row, reserved, booking):
        stored = _stored_object(row["record"], DISPATCH_INTENT_HELD)
        try:
            epoch = datetime.fromisoformat(stored.get("recorded_at"))
        except (TypeError, ValueError) as exc:
            raise Refused(DISPATCH_INTENT_HELD) from exc
        _require(epoch.utcoffset() == timedelta(0) and epoch.isoformat() == stored["recorded_at"]
                 and epoch >= datetime.fromisoformat(booking["reserved_utc"])
                 and epoch.timestamp() < self.job["deadline_epoch"], DISPATCH_INTENT_HELD)
        expected = self._intent_receipt(reserved, booking, epoch.isoformat())
        _require((row["job_id"], row["record"], row["sha256"])
                 == (expected["job_id"], canonical(expected).decode(), digest(expected)), DISPATCH_INTENT_HELD)
        return expected

    def prepare_dispatch(self, store, connection, checked_at):
        from .execution_lifecycle import Executions

        reserved, booking, intent = self._projection(connection, allow_intent=True)
        _require(reserved is not None, DISPATCH_INTENT_HELD)
        if intent is not None:
            return intent, True
        _require(checked_at >= datetime.fromisoformat(booking["reserved_utc"]), DISPATCH_INTENT_HELD)
        intent = self._intent_receipt(reserved, booking, checked_at.isoformat())
        executions = Executions(store)
        executions._write(executions._dispatch_intent_record(reserved), reserved["revision"],
                          connection=connection, recorded_at=intent["recorded_at"])
        connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                           (intent["job_id"], _DISPATCH_INTENT_KIND, canonical(intent).decode(), digest(intent)))
        return intent, False

    def book(self, store, connection, checked_at):
        from .product_job import _reserve_job_in

        def reject_existing(_):
            raise Refused(RESERVATION_HELD)

        job = {**self.job, "reserved_utc": checked_at.isoformat()}
        _, execution = _reserve_job_in(store, connection, job, check_existing=reject_existing,
                                       now=checked_at.timestamp())
        return execution["lease_epoch"]


@dataclass(frozen=True)
class _SendProjection:
    receipt: dict
    binding: dict
    intent: dict
    reservation: _PrivateReservation
    order_sha256: str
    command_sha256: str
    adoption: dict | None = None

    def check_interval(self, now, signed_window, *, require_live=True):
        start, end = signed_window
        _require(start <= now < end, EXPIRED)
        self.reservation.check_deadline(now)
        _require(now >= datetime.fromisoformat(self.intent["recorded_at"])
                 and now.timestamp() >= self.receipt["scheduler_heartbeat_epoch"], SEND_FENCE_HELD)
        if require_live:
            _require(now.timestamp() < self.receipt["scheduler_expires_epoch"], EXPIRED)
        if self.adoption is not None:
            _require(now >= datetime.fromisoformat(self.adoption["recorded_at"]), ADOPTION_HELD)


def _lifecycle_events(connection):
    rows = connection.execute(
        "SELECT seq,event_id,occurred_utc,type,order_id,attempt_id,record FROM afo_lifecycle_events ORDER BY seq LIMIT 4097"
    ).fetchall()
    _require(len(rows) <= 4096, ADOPTION_HELD)
    return rows


def _event_prefix(rows, order_id, expected_events, recorded_at, code, *, exact_encoding=False):
    _require(len(rows) >= len(expected_events), code)
    prior = rows[:-len(expected_events)]
    fields = ("event_id", "occurred_utc", "type", "order_id", "attempt_id")
    previous_seq = prior[-1]["seq"] if prior else 0
    for ordinal, (row, (kind, attempt_id, payload)) in enumerate(zip(rows[len(prior):], expected_events, strict=True), len(prior)):
        expected = Store._event_record(kind, order_id, attempt_id, payload, "INFO", ordinal, recorded_at)
        previous_seq += 1
        _require(row["seq"] == previous_seq and all(row[field] == expected[field] for field in fields)
                 and _stored_object(row["record"], code) == expected
                 and (not exact_encoding or json.dumps(expected) == row["record"]), code)
    return prior


def _adoption_events(connection, adoption=None, *, rows=None):
    if rows is None:
        rows = _lifecycle_events(connection)
    if adoption is None:
        return digest([dict(row) for row in rows])
    expected_events = (
        ("attempt:RUNNING", adoption["attempt_id"], {"from": "DISPATCH_PENDING"}),
        ("state:RUNNING", None, {"from": "ADMITTED", "reason": f"Fabro run {adoption['run_id']} receipted"}),
    )
    prior = _event_prefix(rows, adoption["order_id"], expected_events, adoption["recorded_at"], ADOPTION_HELD)
    return digest([dict(row) for row in prior])


def _read_private_adoption(connection):
    found = connection.execute("SELECT * FROM afo_execution_evidence WHERE kind=? LIMIT 2",
                               (PRIVATE_ADOPTION_KIND,)).fetchall()
    _require(len(found) == 1, ADOPTION_HELD)
    row, = found
    adoption = _stored_object(row["record"], ADOPTION_HELD)
    _require(set(adoption) == set(PRIVATE_ADOPTION_FIELDS)
             and row["job_id"] == adoption["job_id"]
             and row["record"] == canonical(adoption).decode() and row["sha256"] == digest(adoption)
             and isinstance(adoption["run_id"], str) and _ADOPTABLE_RUN_ID.fullmatch(adoption["run_id"])
             and type(adoption["execution_revision"]) is int and adoption["execution_revision"] == 2,
             ADOPTION_HELD)
    return adoption

class _PrivateSendFence:
    def __init__(self, claim, evidence, profile):
        self.claim, self.evidence, self.profile = claim, evidence, profile

    @staticmethod
    def _order_version(record):
        return record["order_version"] if "order_version" in record else record["admitted_order_version"]

    @classmethod
    def _receipt(cls, binding, previous, owner_id, heartbeat):
        return {"schema": "forge-c/private-prepared-send-fence/1", **binding,
                "previous_fence_sha256": digest(previous), "previous_scheduler_epoch": previous["scheduler_epoch"],
                "scheduler_owner": owner_id, "scheduler_epoch": previous["scheduler_epoch"] + 1,
                "scheduler_heartbeat_epoch": heartbeat, "scheduler_expires_epoch": heartbeat + _SCHEDULER_TTL,
                "previous_order_version": cls._order_version(previous), "order_version": cls._order_version(previous) + 1}

    def read(self, connection, version, *, allow_adopted=False, settlement=None, before_send=None, terminal_keys=(), cancel_terminal=False):
        try:
            return self._check_projection(connection, version, allow_adopted=allow_adopted, settlement=settlement,
                                          before_send=before_send, terminal_keys=terminal_keys, cancel_terminal=cancel_terminal)
        except Refused as exc:
            if exc.code in (CLAIM_HELD, RESERVATION_HELD, DISPATCH_INTENT_HELD, "INFERENCE_EXECUTION_BUSY"):
                raise Refused(SEND_FENCE_HELD) from exc
            raise

    def _check_projection(self, connection, version, *, allow_adopted, settlement, before_send, terminal_keys, cancel_terminal=False):
        from . import private_cancel_terminal_schema as cancel_schema

        settled = version in (PRIVATE_SETTLEMENT_VERSION, PRIVATE_ENDED_SETTLEMENT_VERSION) and settlement is not None
        if cancel_terminal:
            _require(version == PRIVATE_CANCEL_TERMINAL_VERSION and allow_adopted and settlement is not None
                     and settlement[0]["schema"] == cancel_schema.ADOPTED_SCHEMA and bool(terminal_keys), SEND_FENCE_HELD)
            settled = True
        adopted = (version == PRIVATE_ADOPTION_VERSION and allow_adopted) or settled
        _require(before_send is None or (not adopted and version == PRIVATE_SEND_FENCE_VERSION), SEND_FENCE_HELD)
        _require(adopted or version in (_CLAIM_QUEUE_VERSION, PRIVATE_SEND_FENCE_VERSION), SEND_FENCE_HELD)
        adoption = None
        if adopted:
            adoption = _read_private_adoption(connection)
        restored = before_send
        if settled:
            from .private_terminal_settlement import _settled_predecessor

            restored = _settled_predecessor(connection, *settlement, adoption)
        order, claimed = self.claim.read_claim(connection, adopted=adopted, settled=settled,
                                               original_order=before_send.order if before_send is not None else None)
        reservation = _PrivateReservation(self.evidence, self.profile, order, claimed)
        deadline = reservation.job["deadline_epoch"]
        max_transfers = max(0, math.ceil((deadline - claimed["scheduler_expires_epoch"]) / _SCHEDULER_TTL))
        rows = connection.execute(
            "SELECT job_id,kind,record,sha256 FROM afo_execution_evidence WHERE kind GLOB ? ORDER BY length(kind),kind LIMIT ?",
            (PRIVATE_SEND_FENCE_PREFIX + "*", max_transfers + 1),
        ).fetchall()
        _require(len(rows) <= max_transfers and bool(rows) == (version != _CLAIM_QUEUE_VERSION), SEND_FENCE_HELD)
        epoch = claimed["scheduler_epoch"] + len(rows)
        order_version = claimed["admitted_order_version"] + len(rows)
        _require((order["fencing_epoch"], order["version"]) == (epoch, order_version + int(adopted)),
                 SEND_FENCE_HELD)
        order_sha = digest({**dict(order), "state": "ADMITTED", "version": order_version})
        attempt_sha, command_sha = self.claim._check_execution_projection(connection, claimed, epoch, adoption=adoption,
                                                                          predecessor=restored, original_command=(
                                                                              before_send.command if before_send is not None else None
                                                                          ))
        binding = {key: claimed[key] for key in ("order_id", "attempt_id", "command_id", "nonce", "operations_epoch")}
        binding.update(job_id=reservation.job["job_id"], claim_sha256=digest(claimed), attempt_sha256=attempt_sha)
        predecessor, checked = claimed, []
        for row in rows:
            predecessor = self._check_receipt(row, binding, predecessor, deadline)
            checked.append(predecessor)
        self.claim.lease(connection, predecessor, code=SEND_FENCE_HELD)
        keys = (*((row["job_id"], row["kind"]) for row in rows), *terminal_keys)
        if adopted:
            keys += ((reservation.job["job_id"], PRIVATE_ADOPTION_KIND),)
        if settled:
            settlement_kind = cancel_schema.KIND if cancel_terminal else PRIVATE_SETTLEMENT_KIND
            keys += tuple((reservation.job["job_id"], kind) for kind in (settlement_kind, "NATIVE_TERMINAL", "QUIESCENCE"))
        _, _, intent = reservation._projection(connection, allow_intent=True, fence_keys=keys, adoption=adoption,
                                               predecessor=restored)
        _require(intent is not None, SEND_FENCE_HELD)
        binding.update(intent_sha256=digest(intent), lease_epoch=intent["lease_epoch"])
        intent_epoch = datetime.fromisoformat(intent["recorded_at"]).timestamp()
        _require(all(record["intent_sha256"] == binding["intent_sha256"] and record["lease_epoch"] == binding["lease_epoch"]
                     and record["scheduler_heartbeat_epoch"] >= intent_epoch for record in checked), SEND_FENCE_HELD)
        if adopted:
            fixed = {key: binding[key] for key in ("order_id", "attempt_id", "command_id", "job_id", "nonce",
                                                  "operations_epoch", "lease_epoch", "attempt_sha256")}
            fixed.update(schema="forge-c/private-prepared-native-adoption/1", scheduler_epoch=epoch,
                         order_version=order_version, source_revision=self.evidence.source_revision,
                         send_fence_sha256=digest(predecessor), order_sha256=order_sha, command_sha256=command_sha,
                         prior_events_sha256=_adoption_events(connection, adoption, rows=restored.lifecycle if settled else None))
            try:
                stamp = datetime.fromisoformat(adoption["recorded_at"])
                _require(stamp.utcoffset() == timedelta(0) and intent_epoch <= stamp.timestamp() < deadline
                         and stamp.timestamp() >= predecessor["scheduler_heartbeat_epoch"], ADOPTION_HELD)
            except (TypeError, ValueError) as exc:
                raise Refused(ADOPTION_HELD) from exc
            _require(all(adoption[key] == value for key, value in fixed.items()), ADOPTION_HELD)
        return _SendProjection(predecessor, binding, intent, reservation, order_sha, command_sha, adoption)

    def _check_receipt(self, row, binding, previous, deadline):
        candidate = _stored_object(row["record"], SEND_FENCE_HELD)
        owner, heartbeat = candidate.get("scheduler_owner"), candidate.get("scheduler_heartbeat_epoch")
        intent_sha, lease_epoch = candidate.get("intent_sha256"), candidate.get("lease_epoch")
        _require(isinstance(owner, str) and _SENDER_OWNER.fullmatch(owner) is not None
                 and type(heartbeat) is float and previous["scheduler_expires_epoch"] <= heartbeat < deadline
                 and isinstance(intent_sha, str) and re.fullmatch(r"[0-9a-f]{64}", intent_sha) is not None
                 and type(lease_epoch) is int and lease_epoch > 0, SEND_FENCE_HELD)
        expected = self._receipt({**binding, "intent_sha256": intent_sha, "lease_epoch": lease_epoch}, previous, owner, heartbeat)
        kind = PRIVATE_SEND_FENCE_PREFIX + str(expected["scheduler_epoch"])
        _require((row["job_id"], row["kind"], row["record"], row["sha256"])
                 == (self.claim.key, kind, canonical(expected).decode(), digest(expected)), SEND_FENCE_HELD)
        return expected

    def transfer(self, store, connection, marker, version, projection, owner_id, now):
        previous = projection.receipt
        record = self._receipt(projection.binding, previous, owner_id, now.timestamp())
        # read() verified the complete predecessor lease in this same IMMEDIATE transaction.
        _require(now.timestamp() >= previous["scheduler_expires_epoch"], SCHEDULER_BUSY)
        if version == _CLAIM_QUEUE_VERSION:
            Store._migrate(connection, through=PRIVATE_SEND_FENCE_VERSION)
            _ParkedIntake._check_queue(connection, marker, expected_version=PRIVATE_SEND_FENCE_VERSION)
        epoch = store._acquire_lease_in(connection, PRIVATE_SCHEDULER_SCOPE, owner_id, _SCHEDULER_TTL, now.timestamp())
        _require(epoch == record["scheduler_epoch"], SEND_FENCE_HELD)
        connection.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                           (self.claim.key, PRIVATE_SEND_FENCE_PREFIX + str(epoch), canonical(record).decode(), digest(record)))
        _require(connection.execute(
            "UPDATE afo_work_orders SET version=?,fencing_epoch=? WHERE order_id=? AND version=? AND fencing_epoch=?",
            (record["order_version"], epoch, record["order_id"], record["previous_order_version"], record["previous_scheduler_epoch"]),
        ).rowcount == 1, SEND_FENCE_HELD)
        _require(connection.execute("UPDATE afo_commands_outbox SET fencing_epoch=? WHERE command_id=? AND fencing_epoch=?",
                                    (epoch, record["command_id"], record["previous_scheduler_epoch"])).rowcount == 1,
                 SEND_FENCE_HELD)
        return record


@contextmanager
def _queue_failures():
    try:
        yield
    except sqlite3.Error as exc:
        code = getattr(exc, "sqlite_errorcode", 0) & 255
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise QueueError("PRIVATE_QUEUE_BUSY") from exc
        raise QueueError(_QUEUE_UNAVAILABLE) from exc
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT, errno.EEXIST):
            raise QueueError(_QUEUE_CUSTODY) from exc
        raise QueueError(_QUEUE_UNAVAILABLE) from exc


def submit_prepared_launch(root, source, envelope):
    """Park an authenticated private intake without creating an attempt or launching Fabro."""
    if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
        raise QueueError(_QUEUE_UNAVAILABLE)
    with (_prepared_launch_authority(root, source, envelope) as (evidence, root_fd, recheck, max_queued),
          _queue_failures()):
        try:
            os.mkdir("conductor", 0o700, dir_fd=root_fd)
            os.fsync(root_fd)
        except FileExistsError:
            pass
        fd = os.open("conductor", DIRECTORY_FLAGS, dir_fd=root_fd)
        try:
            return _ParkedIntake(Path(root), root_fd, fd, evidence, envelope, max_queued, recheck).submit()
        finally:
            os.close(fd)


def claim_prepared_launch(root, source, envelope, worker_grant):
    """Commit or replay one authenticated private scheduling receipt."""
    return _prepared_queue_action(root, source, envelope, worker_grant, _ParkedIntake.claim)


def reserve_prepared_product(root, source, envelope, worker_grant):
    """Book the authenticated claim in the existing product and inference ledgers."""
    return _prepared_queue_action(root, source, envelope, worker_grant, _ParkedIntake.reserve_product)


def prepare_private_dispatch(root, source, envelope, worker_grant):
    """Record or replay the execution intent under the authenticated private queue owner."""
    return _prepared_queue_action(root, source, envelope, worker_grant, _ParkedIntake.prepare_dispatch)


def _acquire_private_dispatch_fence(root, source, envelope, worker_grant, owner_id):
    def acquire(owner, *, entering_commit):
        return owner.acquire_send_fence(owner_id, entering_commit=entering_commit)

    return _prepared_queue_action(root, source, envelope, worker_grant, acquire)


def _pinned_cre_policy(source, revision):
    from ..reliability import events, policy as cre_policy

    path = cre_policy.POLICY_PATH
    try:
        raw = subprocess.check_output(["git", "show", f"{revision}:{path.relative_to(source)}"], cwd=source, timeout=5)
        short = subprocess.check_output(["git", "rev-parse", "--short=12", revision], cwd=source, timeout=5, text=True).strip()
        effective = cre_policy.load(path)
        _require(canonical(effective.data) == canonical(yaml.safe_load(raw))
                 and bool(short) and events.factory_version() == f"forge-c@{short}", INPUT_CHANGED)
    except (OSError, ValueError, yaml.YAMLError, subprocess.SubprocessError) as exc:
        raise Refused(INPUT_CHANGED) from exc
    return effective


def _read_send_projection(owner, fd, marker, connection, *, allow_adopted=False, settlement=None,
                          cancel_predecessor=None, terminal_keys=(), cancel_terminal=False):
    from . import private_cancel_terminal_schema as cancel_schema

    claim = _PreparedClaim(owner.evidence, owner.envelope, _identity(os.fstat(fd)))
    fence = _PrivateSendFence(claim, owner.evidence, owner.envelope["model_profile"])
    ended = settlement is not None and settlement[0]["schema"] == PRIVATE_ENDED_SETTLEMENT_SCHEMA
    cancellation = cancel_predecessor is not None
    _require(not cancellation or (cancel_predecessor == PRIVATE_ADOPTION_VERSION and allow_adopted
                                  and (settlement is None or cancel_terminal)), _QUEUE_CUSTODY)
    _require(not terminal_keys or cancellation, _QUEUE_CUSTODY)
    _require(not cancel_terminal or (cancellation and settlement is not None and settlement[0]["schema"] == cancel_schema.ADOPTED_SCHEMA
                                     and bool(terminal_keys)), _QUEUE_CUSTODY)
    version = owner._check_queue(connection, marker, allow_settled=settlement is not None and not ended, allow_ended=ended,
                                 allow_cancel=cancellation and not cancel_terminal, allow_cancel_terminal=cancel_terminal)
    if cancel_terminal:
        _require(version == PRIVATE_CANCEL_TERMINAL_VERSION, _QUEUE_CUSTODY)
        return fence.read(connection, version, allow_adopted=True, settlement=settlement, terminal_keys=terminal_keys, cancel_terminal=True)
    if cancellation:
        _require(version in (PRIVATE_ADOPTION_VERSION, PRIVATE_CANCEL_VERSION), _QUEUE_CUSTODY)
        _require(version == PRIVATE_CANCEL_VERSION or not terminal_keys, _QUEUE_CUSTODY)
        if version == PRIVATE_CANCEL_VERSION:
            _require(bool(terminal_keys), _QUEUE_CUSTODY)
        return fence.read(connection, cancel_predecessor, allow_adopted=True, terminal_keys=terminal_keys)
    settled_version = PRIVATE_ENDED_SETTLEMENT_VERSION if ended else PRIVATE_SETTLEMENT_VERSION
    _require(version == PRIVATE_SEND_FENCE_VERSION or (allow_adopted and version == PRIVATE_ADOPTION_VERSION)
             or (settlement is not None and version == settled_version),
             _QUEUE_CUSTODY)
    return fence.read(connection, version, allow_adopted=allow_adopted, settlement=settlement)


def _read_live_send_fence(owner, fd, marker, receipt=None, *, require_live=True, allow_adopted=False):
    projection, _ = _read_live_send_scope(owner, fd, marker, receipt, require_live=require_live, allow_adopted=allow_adopted)
    return projection


def _read_live_send_scope(owner, fd, marker, receipt=None, *, require_live, allow_adopted):
    def named_queue():
        owner._check_existing(fd, marker, 1, check_authority=not allow_adopted)
        owner._sidecars(_QUEUE_NAME)
        _require(_private_entry(owner.directory, _QUEUE_PENDING) is None, _QUEUE_CUSTODY)

    named_queue()
    anchor = Path(f"/proc/self/fd/{owner.directory}") / _QUEUE_NAME
    with _private_connection(anchor, _identity(os.fstat(fd)), readonly=True) as connection:
        connection.execute("BEGIN")
        projection = _read_send_projection(owner, fd, marker, connection, allow_adopted=allow_adopted)
        if receipt is not None:
            _require(projection.receipt == receipt, SEND_FENCE_HELD)
    named_queue()
    interval = owner.recheck()
    projection.check_interval(*interval, require_live=require_live)
    return projection, interval


@contextmanager
def _retained_private_journal(journal):
    journal.check_names()
    with _private_connection(journal.path, journal.custody.journal_id, readonly=True) as reader:
        reader.execute("BEGIN")
        journal.check_schema(reader, include_audit=True)
        yield reader
        journal.check_names()
    journal.check_names()


def _read_private_journal(journal, inspect):
    with _retained_private_journal(journal) as reader:
        return inspect(reader)


def _verify_pending_launch(journal, binding, cre_policy):
    from ..reliability.recovery import SideEffectJournal

    _read_private_journal(journal, lambda conn: SideEffectJournal.verify_private_pending(conn, binding, cre_policy))


def _commit_private_launch(journal, check_live, expect_append, write, read_back, *, recheck_before_write=True):
    from ..reliability.recovery import RecoveryError

    checked_writer = entering_commit = False
    before_writes = {}
    appending = None
    try:
        check_live()
        journal.check_names()
        with _private_connection(journal.path, journal.custody.journal_id) as writer:
            journal.check_names()
            writer.execute("PRAGMA synchronous=EXTRA")
            writer.execute("PRAGMA cache_spill=OFF")
            journal.check_schema(writer, include_audit=True)

            def verify_writer():
                nonlocal checked_writer, entering_commit, before_writes, appending
                allow_rollback = checked_writer and appending and writer.in_transaction
                rollback = journal.check_names(allow_rollback=allow_rollback)
                rollback_fds = []
                if allow_rollback:
                    _require(rollback is not None, JOURNAL_UNVERIFIED)
                    rollback_fds = [fd for fd, identity in _open_descriptors().items()
                                    if identity == _identity(rollback) and before_writes.get(fd) != identity]
                    _require(bool(rollback_fds), JOURNAL_UNVERIFIED)
                journal.check_schema(writer, include_audit=True)
                if not checked_writer:
                    appending = expect_append(writer)
                if checked_writer or recheck_before_write:
                    check_live()
                current = journal.check_names(allow_rollback=allow_rollback)
                if allow_rollback:
                    _require(current is not None and _revision(current) == _revision(rollback)
                             and any(_revision(os.fstat(fd)) == _revision(rollback) for fd in rollback_fds), JOURNAL_UNVERIFIED)
                elif not checked_writer:
                    before_writes = _open_descriptors()
                entering_commit = checked_writer and appending
                checked_writer = True

            changed = write(writer, verify_writer)
            _require(changed is appending, JOURNAL_UNVERIFIED)
        journal.check_names()
        os.fsync(journal.directory)
        read_back()
        return changed
    except (OSError, sqlite3.Error, RecoveryError, Refused) as exc:
        # The typed observation check runs before SQLite COMMIT. A stale
        # observation causes a rollback even after the writer's custody check.
        if isinstance(exc, RecoveryError) and str(exc) == "PRIVATE_LAUNCH_OBSERVATION_STALE":
            raise Refused(str(exc)) from exc
        if entering_commit:
            raise QueueError(CRE_COMMIT_UNKNOWN) from exc
        if isinstance(exc, Refused):
            raise
        if isinstance(exc, RecoveryError):
            raise Refused(str(exc)) from exc
        raise Refused(JOURNAL_UNVERIFIED) from exc


def _commit_pending_launch(journal, binding, cre_policy, check_live, *, authority=None):
    from ..reliability.recovery import SideEffectJournal

    def expect_append(connection):
        _require(not journal.has_history(connection, binding.expected.attempt_id), CLAIM_HELD)
        SideEffectJournal.verify_private_launch_audit_absent(connection, binding.expected.attempt_id, binding.expected.nonce)
        return True

    options = {"authority": authority} if authority is not None else {}
    _commit_private_launch(journal, check_live, expect_append,
                           lambda conn, check: SideEffectJournal.begin_private_launch_in(conn, binding, check, cre_policy, **options),
                           lambda: _verify_pending_launch(journal, binding, cre_policy))


def _launch_product(projection):
    job = projection.reservation.job
    return {key: job[key] for key in ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")}


def _native_launch_binding(evidence, product, receipt, fd, journal, stages, product_id):
    return _launch_binding_from_fence(evidence, product, digest(receipt), fd, journal, stages, product_id)


def _launch_binding_from_fence(evidence, product, fence_sha, fd, journal, stages, product_id):
    from ..fabro.private_observation import ExpectedRun
    from ..reliability.recovery import PrivateLaunchBinding, PrivateLaunchPreparation

    expected = ExpectedRun(evidence.work_order, product["attempt_id"], product["job_id"], product["nonce"],
                           str(evidence.workspace), dict(evidence.file_hashes)["graph"])
    return PrivateLaunchBinding(evidence.order_id, evidence.manifest_sha256, evidence.operations_epoch,
                                _identity(os.fstat(fd)), journal.custody.journal_id, _identity(os.fstat(stages)),
                                expected, evidence.instance, PrivateLaunchPreparation(fence_sha, product_id, digest(product)))


def _witness_cutoff_ms(evidence, projection):
    from ..reliability.recovery import _authority_time

    def expiry_ms(grant):
        delta = _authority_time(grant["expires_at"]) - datetime(1970, 1, 1, tzinfo=UTC)
        return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000

    numerator, denominator = projection.reservation.job["deadline_epoch"].as_integer_ratio()
    return min(evidence.deadline_epoch_ms, evidence.worker_expiry_epoch_ms, numerator * 1000 // denominator,
               expiry_ms(evidence.product_authority), expiry_ms(evidence.worker_authority))


def _witness_identity(evidence, projection):
    identity = {key: projection.binding[key] for key in ("order_id", "attempt_id", "job_id", "nonce", "operations_epoch", "lease_epoch")}
    return {**identity, "manifest_sha256": evidence.manifest_sha256, "source_revision": evidence.source_revision,
            "scheduler_epoch": projection.receipt["scheduler_epoch"], "send_fence_sha256": digest(projection.receipt),
            "operations_lock_id": list(evidence.operations_lock_id), "worker_output_id": list(evidence.worker_output_id),
            "worker_marker_sha256": evidence.worker_marker_sha256, "boot_id": evidence.instance.boot_id,
            "deadline_epoch_ms": _witness_cutoff_ms(evidence, projection)}


def _capture_launch_witness(evidence, projection, checked):
    return {"schema": "forge-c/private-launch-authority/1", **_witness_identity(evidence, projection),
            "verified_at": checked.isoformat(timespec="microseconds"), "monotonic_ns": time.monotonic_ns(),
            "boottime_ns": time.clock_gettime_ns(time.CLOCK_BOOTTIME), "product": evidence.product_authority,
            "worker": evidence.worker_authority}


def _verify_witness_clock(witness, checked, *, sampled=None):
    monotonic, boottime = sampled if sampled is not None else (time.monotonic_ns(), time.clock_gettime_ns(time.CLOCK_BOOTTIME))
    _require(Path("/proc/sys/kernel/random/boot_id").read_text().strip() == witness["boot_id"]
             and checked >= datetime.fromisoformat(witness["verified_at"])
             and monotonic >= witness["monotonic_ns"] and boottime >= witness["boottime_ns"], LAUNCH_AUTHORITY_UNVERIFIED)


def _read_bound_launch_history(connection, binding, cre_policy, evidence, projection):
    from ..reliability.recovery import SideEffectJournal

    if evidence.witness_required:
        witness, sha = SideEffectJournal.private_pending_authority(connection, binding)
        _require(all(type(witness[key]) is type(value) and witness[key] == value
                     for key, value in _witness_identity(evidence, projection).items()), LAUNCH_AUTHORITY_UNVERIFIED)
        for role, expected in (("product", evidence.product_authority), ("worker", evidence.worker_authority)):
            original = witness[role]
            # Fresh callers verify revocations against the current lists. A change to an unrelated grant
            # does not replace the authority independently retained at the original send.
            current_view = {**expected["files"], "revocations": original["files"]["revocations"]}
            _require(original == {**expected, "files": current_view}, LAUNCH_AUTHORITY_UNVERIFIED)
        binding = replace(binding, preparation=replace(binding.preparation, authority_sha256=sha))
    return binding, SideEffectJournal.private_confirmation_history(connection, binding, cre_policy)


def _retain_product_binding(stack, run, product, product_id):
    from . import product_job

    fd = os.open(product_job._PRODUCT_BINDING, FILE_FLAGS, dir_fd=run)
    stack.callback(os.close, fd)
    revision = _revision(os.fstat(fd))
    expected = canonical(product)
    _require(revision[:2] == product_id, product_job._BINDING_REFUSED)

    def verify():
        retained = os.fstat(fd)
        _require(product_job.verify_private_binding(run, product) == product_id
                 and _revision(retained) == revision
                 and os.pread(fd, len(expected) + 1, 0) == expected, product_job._BINDING_REFUSED)
        product_job._check_binding_name(run, product_job._PRODUCT_BINDING, retained)
        return revision

    return verify


def _adoption_confirmation(adoption, current, binding):
    _require(current["kind"] == "confirmed" and adoption["binding_sha256"] == binding.sha256()
             and adoption["confirmation_sha256"] == digest(current) and adoption["run_id"] == current["run_id"], ADOPTION_HELD)


def _stage_adoption_record(evidence, projection, binding, confirmed):
    """Project a verified model-free adoption without granting stage access or publishing it."""
    def matches(record, expected):
        return all(type(record[key]) is type(value) and record[key] == value for key, value in expected.items())

    try:
        adopted = projection.adoption
        job = projection.reservation.job
        names = ("order_id", "attempt_id", "job_id", "nonce", "operations_epoch", "lease_epoch")
        identity = {key: projection.binding[key] for key in names}
        files = dict(evidence.file_hashes)
        fence_sha = digest(projection.receipt)
        _require(evidence.witness_required is True and adopted is not None and binding.preparation is not None
                 and binding.preparation.authority_sha256 is not None
                 and matches(adopted, {**identity, "source_revision": evidence.source_revision,
                                       "scheduler_epoch": projection.receipt["scheduler_epoch"], "send_fence_sha256": fence_sha})
                 and matches(identity, {"order_id": evidence.order_id, "operations_epoch": evidence.operations_epoch})
                 and binding.order_id == evidence.order_id and binding.manifest_sha256 == evidence.manifest_sha256
                 and binding.operations_epoch == evidence.operations_epoch and binding.instance == evidence.instance
                 and binding.preparation.send_fence_sha256 == fence_sha
                 and binding.expected.work_order == evidence.work_order and binding.expected.workspace == str(evidence.workspace)
                 and binding.expected.graph_sha256 == files["graph"]
                 and matches(identity, {"attempt_id": binding.expected.attempt_id, "job_id": binding.expected.job_id,
                                        "nonce": binding.expected.nonce})
                 and matches(job, {**{key: identity[key] for key in names if key != "lease_epoch"},
                                   "workspace": str(evidence.workspace), "execution_scope": PRIVATE_INTAKE_SCOPE,
                                   "qualification_only": True, "acceptance": "UNACCEPTED"})
                 and files.keys() == {"order", "graph", "toml", "hook_binding", "workspace_manifest"}, ADOPTION_HELD)
        _adoption_confirmation(adopted, confirmed, binding)
        return {"schema": "forge-c/private-stage-adoption/1", "through": "intake",
                "manifest_sha256": evidence.manifest_sha256, "source_revision": evidence.source_revision,
                **identity, "work_order": evidence.work_order, "workspace": str(evidence.workspace), "detail": str(evidence.detail),
                "instance_sha256": digest(asdict(evidence.instance)), "run_id": adopted["run_id"],
                "scheduler_epoch": adopted["scheduler_epoch"], "execution_scope": job["execution_scope"],
                "qualification_only": job["qualification_only"], "acceptance": job["acceptance"],
                "adoption_sha256": digest(adopted), "confirmation_sha256": digest(confirmed),
                "binding_sha256": binding.sha256(), "send_fence_sha256": fence_sha,
                "worker_manifest_sha256": evidence.worker_manifest_sha256, "worker_marker_sha256": evidence.worker_marker_sha256,
                "worker_output_id": list(evidence.worker_output_id), "operations_lock_id": list(evidence.operations_lock_id),
                "files": files, "expires_epoch_ms": _witness_cutoff_ms(evidence, projection), "adopted_at": adopted["recorded_at"]}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise Refused(ADOPTION_HELD) from None


def _stage_adoption_projection_values(projection):
    return (projection.receipt, projection.binding, projection.intent, projection.order_sha256, projection.command_sha256,
            projection.adoption, projection.reservation.job, projection.reservation.scheduler_epoch, projection.reservation.claimed_at)


def _retain_intake_receipt(stack, stages):
    name = "intake.json"
    try:
        fd = os.open(name, FILE_FLAGS, dir_fd=stages)
    except FileNotFoundError:
        def verify_absence():
            _require(_private_entry(stages, name) is None, _STAGE_SLOT_CHANGED)

        verify_absence()
        return None, None, verify_absence
    except OSError as exc:
        raise Refused(_STAGE_SLOT_CHANGED) from exc
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
             and not info.st_mode & 0o022 and info.st_size <= _INTAKE_RECEIPT_BYTES, _STAGE_SLOT_CHANGED)
    revision = _revision(info)
    raw = os.pread(fd, info.st_size + 1, 0)
    _require(len(raw) == info.st_size, _STAGE_SLOT_CHANGED)

    def verify_receipt():
        named = _private_entry(stages, name)
        _require(named is not None and _revision(named) == _revision(os.fstat(fd)) == revision
                 and os.pread(fd, len(raw) + 1, 0) == raw and _revision(os.fstat(fd)) == revision,
                 _STAGE_SLOT_CHANGED)
        return revision

    verify_receipt()
    return raw, _identity(info), verify_receipt


def _intake_receipt_fields(raw, advertised, order_sha, expected_evidence):
    if raw is None or sha256_bytes(raw) != advertised:
        return None, None
    try:
        receipt = _object(raw, _INTAKE_RECEIPT_BYTES, _INTAKE_RECEIPT_UNPROVEN)
        if (set(receipt) != {"order", "stage", "at", "evidence", "sha256"} or receipt["order"] != order_sha
                or receipt["stage"] != "intake" or datetime.fromisoformat(receipt["at"]).utcoffset() != timedelta(0)
                or canonical(receipt["evidence"]) != canonical(expected_evidence)
                or receipt["sha256"] != digest(expected_evidence)):
            return None, None
    except (TypeError, ValueError, RecursionError, Refused):
        return None, None
    return receipt["sha256"], receipt["at"]


def _historical_control(snapshot, intent, identity, authority_fd, source):
    from . import control_observation

    lock = intent.path.with_suffix(".lock")
    snapshot.read(lock, mode=0o600, code=AUTHORITY_CHANGED)
    _require(_identity(os.stat(lock.name, dir_fd=authority_fd, follow_symlinks=False)) == identity.operations_lock_id,
             AUTHORITY_CHANGED)
    raw = snapshot.read(intent.path, code=AUTHORITY_CHANGED)
    record = _object(raw, LIMIT, AUTHORITY_CHANGED)
    _require(raw == canonical(record) and record.get("schema") == "forge-c/operations-intent/1"
             and type(record.get("epoch")) is int and record["epoch"] > 0, AUTHORITY_CHANGED)
    folder = source / "factory/python/forge_factory/afo"
    configuration = control_observation.configuration({
        "reader_sha256": sha256_bytes((folder / "control_observation.py").read_bytes()),
        "intent_source_sha256": sha256_bytes((folder / "operations.py").read_bytes()),
        "authentication_sources": {
            "OS_STATE_DIRECTORY_OWNER": sha256_bytes((folder / "cli.py").read_bytes()),
            "DASHBOARD_OPERATOR_BEARER": sha256_bytes((folder / "dashboard_api.py").read_bytes()),
        },
    })
    observed = control_observation.intent(record, raw, configuration)
    _require(observed["status"] == "APPLICATION_INTENT_CAPTURED", AUTHORITY_CHANGED)
    facts, context = observed["facts"], observed["context"]
    authentication = context["authentication"]
    _require(facts["producer_source_matches"] and authentication["uid"] == os.fstat(authority_fd).st_uid
             and context["intent_path_sha256"] == sha256_bytes(str(intent.path).encode())
             and (authentication["method"] == "PRIVATE_INTENT_DIRECTORY_OWNER" or facts["authentication_source_matches"])
             and (record["epoch"] > identity.operations_epoch
                  or (record["epoch"] == identity.operations_epoch and record["mode"] == "RUNNING")), AUTHORITY_CHANGED)
    return {"mode": record["mode"], "epoch": record["epoch"], **{
        key: context[key] for key in ("control_id", "intent_request_sha256", "intent_path_sha256")
    }}


@dataclass(frozen=True)
class _HistoricalCustody:
    owner: _PrivateQueueCustody
    fd: int
    marker: bytes
    snapshot: _Snapshot
    journal: _PrivateJournal
    manifest: dict
    order: dict
    control: dict
    journal_revision: tuple
    intent: Intent
    authority_fd: int

    def verify_operations_lock(self):
        lock = self.owner.root / "authority/operations.lock"
        self.snapshot.read(lock, mode=0o600, code=AUTHORITY_CHANGED)
        _require(self.snapshot.files[lock][0][:2] == self.owner.evidence.operations_lock_id, AUTHORITY_CHANGED)

    def verify_journal(self):
        self.journal.check_names()
        _require(_revision(os.fstat(self.journal.fd)) == self.journal_revision, JOURNAL_UNVERIFIED)

    def verify_queue(self, queue_revision):
        self.owner._check_existing(self.fd, self.marker, 1, check_authority=False)
        self.owner._sidecars(_QUEUE_NAME)
        _require(_private_entry(self.owner.directory, _QUEUE_PENDING) is None
                 and _revision(os.fstat(self.fd)) == queue_revision, _QUEUE_CUSTODY)

    def verify(self, queue_revision):
        self.owner.recheck()
        self.verify_operations_lock()
        self.verify_journal()
        self.verify_queue(queue_revision)


@dataclass(frozen=True)
class _PrivateStopSelection:
    control_sha256: str
    queue_revision: tuple
    rollback_revision: tuple | None


PRIVATE_STOP_SELECTION_CHANGED = "PRIVATE_STOP_SELECTION_CHANGED"


def _private_stop_selection(custody):
    """Capture only the scope already held by the private historical reader."""
    owner = custody.owner
    owner.recheck()
    custody.verify_operations_lock()
    custody.verify_journal()
    owner._check_existing(custody.fd, custody.marker, 1, check_authority=False)
    owner._sidecars(_QUEUE_NAME, allow_journal=True)
    _require(_private_entry(owner.directory, _QUEUE_PENDING) is None, _QUEUE_CUSTODY)
    rollback = _private_entry(owner.directory, _QUEUE_NAME + "-journal")
    return _PrivateStopSelection(digest(custody.control), _revision(os.fstat(custody.fd)),
                                 _revision(rollback) if rollback is not None else None)


def _require_private_stop_selection(custody, expected):
    _require(type(expected) is _PrivateStopSelection and custody.control["mode"] == "STOPPED"
             and custody.control["epoch"] > custody.owner.evidence.operations_epoch
             and _private_stop_selection(custody) == expected, PRIVATE_STOP_SELECTION_CHANGED)


@contextmanager
def _retained_historical_custody(root, source, envelope, *, expected_selection=None):
    """Keep the original descriptors across the read or ended writer boundary."""
    root, source = Path(root), Path(source)
    _require(os.environ.get("FORGE_DURABLE_AUTONOMY") != "1" and root.anchor == "/" and root != Path("/")
             and ".." not in root.parts and not root.is_relative_to(source), _QUEUE_UNAVAILABLE)
    snapshot = _Snapshot(root, retain_archive=True)
    manifest = _manifest(snapshot, envelope)
    _require(manifest["schema"] == PRIVATE_PREPARED_MANIFEST_V2, LAUNCH_AUTHORITY_UNVERIFIED)
    intent = Intent(root / "authority/operations.json")
    with ExitStack() as stack:
        root_fd = stack.enter_context(snapshot.directory(root))
        authority_fd = stack.enter_context(snapshot.directory(intent.path.parent))
        lock_id = tuple(manifest["operations"]["lock_id"])
        stack.enter_context(intent.lock(blocking=False, dir_fd=authority_fd, lock_identity=lock_id))
        snapshot.read(intent.path, code=AUTHORITY_CHANGED)
        prepared_graph = _prepared_graph(snapshot, source, envelope, manifest)
        identity, order, verify_source = _prepared_identity(snapshot, source, envelope, manifest, prepared_graph)
        control = _historical_control(snapshot, intent, identity, authority_fd, source)
        journal = stack.enter_context(_journal_custody(root_fd, identity.claim_custody))
        journal.check_names()
        directory = stack.enter_context(snapshot.directory(root / "conductor"))

        def verify():
            verify_source()
            snapshot.recheck()
            journal.check_names()

        owner = _PrivateQueueCustody(root, root_fd, directory, identity, envelope, verify)
        fd, marker = stack.enter_context(owner._enrolled_queue())
        custody = _HistoricalCustody(owner, fd, marker, snapshot, journal, manifest, order, control, _revision(os.fstat(journal.fd)),
                                    intent, authority_fd)
        if expected_selection is not None:
            _require_private_stop_selection(custody, expected_selection)
        yield custody


def _historical_grant_files(role):
    # The CRE reader has already decoded and bounded the authenticated envelope.
    files = {slot: None if value is None else base64.b64decode(value["base64"], validate=True)
             for slot, value in role["files"].items()}
    signers = [line.split(maxsplit=3) for line in files["signers"].splitlines()
               if line.strip() and not line.lstrip().startswith(b"#")]
    _require(bool(signers) and all(len(fields) >= 3
             and re.fullmatch(rb"(?:ssh|ecdsa|sk)-[A-Za-z0-9@._+-]+", fields[1]) and b"-cert-" not in fields[1]
             and re.fullmatch(rb"[A-Za-z0-9+/]+={0,2}", fields[2]) for fields in signers), LAUNCH_AUTHORITY_UNVERIFIED)
    return files


def _historical_worker_grant(identity, files, grant_ref, observed_at):
    grant = _object(files["grant"], LIMIT, LAUNCH_AUTHORITY_UNVERIFIED)
    scope = grant.get("scope")
    _require(grant.get("authorization_id") == grant_ref and grant.get("signature_ref") == f"{grant_ref}.sig"
             and grant.get("signed_runbook_ref") == f"het-preflight:{identity.worker_manifest_sha256}"
             and isinstance(scope, dict) and scope.get("order_ids") == [identity.work_order], LAUNCH_AUTHORITY_UNVERIFIED)
    with TemporaryDirectory(prefix="forge-private-worker-history-") as temporary:
        stage = Path(temporary)
        names = {"policy": "afo.yaml", "signers": "allowed-signers", "grant": f"{grant_ref}.json",
                 "signature": f"{grant_ref}.sig", "revocations": "revoked.txt"}
        for slot, name in names.items():
            if files[slot] is not None:
                (stage / name).write_bytes(files[slot])
        signers = stage / "allowed-signers"
        effective = policy.load(stage / "afo.yaml", auth_base=stage, allowed_signers=signers, now=observed_at, log=False)
        _require(effective.authorization_id == grant_ref and effective.mode in {"PILOT", "ACTIVE"}, LAUNCH_AUTHORITY_UNVERIFIED)
        decision = authz.verify(grant, policy_sha256=effective.sha256, mode=effective.mode, action="het_preflight_check",
                                request={"order_id": identity.work_order}, now=observed_at, base=stage, allowed_signers=signers)
        _require(decision.allow, LAUNCH_AUTHORITY_UNVERIFIED)
    window = datetime.fromisoformat(grant["issued_utc"]), datetime.fromisoformat(grant["expires_utc"])
    return window, _pack_grant(grant_ref, effective.sha256, window, files)


def _verified_historical_grants(identity, snapshot, envelope, manifest, order, witness, worker_grant):
    from ..lrtx import swe3_preflight_cohort as cohort

    observed_at = datetime.fromisoformat(witness["verified_at"])
    role_files = {role: _historical_grant_files(witness[role]) for role in ("product", "worker")}
    worker_files = role_files["worker"]
    _require(worker_grant == witness["worker"]["ref"] and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", worker_grant),
             LAUNCH_AUTHORITY_UNVERIFIED)
    worker_manifest = _object(worker_files["manifest"], LIMIT, LAUNCH_AUTHORITY_UNVERIFIED)
    worker_expiry, _, _ = _check_worker_manifest(snapshot, manifest, order, identity.detail, worker_manifest)
    marker_raw = snapshot.read(identity.worker_output.parent / cohort.MARKER, code=AUTHORITY_CHANGED)
    marker_sha = sha256_bytes(marker_raw)
    worker_output_id = snapshot.directories[identity.worker_output]
    _require(marker_sha == witness["worker_marker_sha256"] and list(worker_output_id) == witness["worker_output_id"],
             LAUNCH_AUTHORITY_UNVERIFIED)
    marker = _object(marker_raw, LIMIT, LAUNCH_AUTHORITY_UNVERIFIED)
    marker_history = marker.get("historical")
    _require(isinstance(marker_history, dict) and isinstance(marker_history.get("policy"), str)
             and isinstance(marker_history.get("manifest"), dict), LAUNCH_AUTHORITY_UNVERIFIED)
    retained_manifest, _, issued_ms, _ = cohort.historical_scope({cohort.MARKER: marker_raw}, identity.worker_manifest_sha256)
    _require(canonical(retained_manifest) == canonical(worker_manifest)
             and marker_history["policy"].encode() == worker_files["worker_policy"]
             and canonical(marker_history["operations_lock"]) == canonical(list(identity.operations_lock_id))
             and canonical(marker_history["worker_root_id"]) == canonical(list(snapshot.directories[identity.worker_output.parent])),
             LAUNCH_AUTHORITY_UNVERIFIED)
    worker_window, captured_worker = _historical_worker_grant(identity, worker_files, worker_grant, observed_at)
    worker_start, worker_end = worker_window
    delta = worker_start - datetime(1970, 1, 1, tzinfo=UTC)
    issued_ceil = (delta.days * 86400 + delta.seconds) * 1000 + (delta.microseconds + 999) // 1000
    _require(issued_ms == issued_ceil and _milliseconds_utc(worker_expiry) <= worker_end
             and worker_manifest["afo_policy_sha256"] == captured_worker["policy_sha256"], LAUNCH_AUTHORITY_UNVERIFIED)
    ref = envelope["authorization_ref"]
    product_names = {"policy": "afo.yaml", "signers": "allowed-signers", "grant": f"{ref}.json",
                     "signature": f"{ref}.sig", "revocations": "revoked.txt"}
    product_start, product_end, product, captured_product = _verify_product_grant(
        envelope, {name: role_files["product"][slot] for slot, name in product_names.items()}, now=observed_at, capture=True,
    )
    cutoff = _prepared_window(identity, envelope, product_end, worker_expiry)
    _require(captured_product == witness["product"] and captured_worker == witness["worker"], LAUNCH_AUTHORITY_UNVERIFIED)
    evidence = _HistoricalPreparedLaunch(**vars(identity), product=product, product_authority=captured_product,
                                         worker_authority=captured_worker, worker_marker_sha256=marker_sha,
                                         worker_output_id=worker_output_id,
                                         worker_expiry_epoch_ms=worker_expiry)
    return evidence, (max(product_start, worker_start, _milliseconds_utc(issued_ms)), min(cutoff, worker_end)), observed_at


@contextmanager
def _private_terminal_scope(root, source, envelope, worker_grant):
    """Retain the original signed operations fence, queue and CRE custody."""
    _require(os.environ.get("FORGE_DURABLE_AUTONOMY") != "1", _QUEUE_UNAVAILABLE)
    root = Path(root)
    snapshot = _Snapshot(root, retain_archive=True)
    with ExitStack() as stack, _queue_failures():
        evidence, root_fd, verify_worker, max_queued = stack.enter_context(
            _prepared_worker_authority(root, source, envelope, worker_grant, snapshot=snapshot))
        journal = stack.enter_context(_journal_custody(root_fd, evidence.claim_custody))
        journal.check_names()
        directory = os.open("conductor", DIRECTORY_FLAGS, dir_fd=root_fd)
        stack.callback(os.close, directory)
        owner = _ParkedIntake(root, root_fd, directory, evidence, envelope, max_queued,
                             lambda: _checked_launch_window(verify_worker))
        fd, marker = stack.enter_context(owner._enrolled_queue())
        yield owner, fd, marker, snapshot, journal


@contextmanager
def _prepared_private_terminal_evidence(root, source, envelope, worker_grant):
    """Keep the original operations fence through read-only terminal evidence consumption."""
    with _private_terminal_scope(root, source, envelope, worker_grant) as (owner, fd, marker, snapshot, journal):
        projection = _read_live_send_fence(owner, fd, marker, require_live=False, allow_adopted=True)

        def verify_projection():
            current, interval = _read_live_send_scope(owner, fd, marker, projection.receipt,
                                                      require_live=False, allow_adopted=True)
            _require(current.adoption == projection.adoption, ADOPTION_HELD)
            return interval

        with _retained_private_terminal(source, owner, fd, snapshot, journal, projection, verify_projection) as terminal:
            yield terminal


def _expected_intake(snapshot, order):
    from ..lrtx.swe3_phase import intake_evidence
    from ..lrtx.swe3_runtime import expected_runtime

    bundle = _archive(snapshot, order)
    try:
        return intake_evidence(order, bundle, order["units"], expected_runtime())
    except (ValueError, KeyError, TypeError) as exc:
        raise Refused(INPUT_CHANGED) from exc


def _replay_terminal(replay, *, ended=False, allow_cancelled=False):
    from ..fabro.private_observation import IntakeCompletion, NativeTerminal
    from .private_terminal_settlement import _check_terminal_proof

    _check_terminal_proof(replay, ended=ended, allow_cancelled=allow_cancelled)
    intake = (IntakeCompletion(replay["event_sequence"], replay["event_sha256"], replay["advertised_receipt_sha256"])
              if replay["event_sequence"] is not None else None)
    terminal = NativeTerminal(replay["native_reason"], intake, replay["run_event_sequence"], replay["run_event_sha256"])
    return terminal, replay["native_state"]


def _terminal_proof(evidence, adoption, binding, terminal, state, raw, receipt_id, order, expected, *, ended=False):
    intake = terminal.intake
    seal, receipt_at = _intake_receipt_fields(raw, intake.receipt_sha256, order["order_sha256"], expected) if intake else (None, None)
    if ended:
        status = "VERIFIED_ENDED_TERMINAL"
    else:
        status = "NATIVE_FAILED" if state == "failed" else ("VERIFIED_INTAKE" if seal is not None else _INTAKE_RECEIPT_UNPROVEN)
    return _PrivateTerminalProof(status, state, terminal.reason, adoption["run_id"],
                                 digest(asdict(evidence.instance)), evidence.manifest_sha256, digest(adoption),
                                 adoption["confirmation_sha256"], binding.preparation.send_fence_sha256, adoption["job_id"],
                                 adoption["attempt_id"], adoption["nonce"], adoption["lease_epoch"],
                                 binding.receipt_directory_id, receipt_id, sha256_bytes(raw) if raw is not None else None,
                                 intake.receipt_sha256 if intake else None, receipt_at, seal,
                                 intake.sequence if intake else None, intake.event_sha256 if intake else None,
                                 terminal.run_event_sequence, terminal.run_event_sha256)


@contextmanager
def _retained_private_terminal(source, owner, fd, snapshot, journal, projection, verify_projection, *, replay=None, writer=False):
    """Verify source custody against a read-only or transaction-bound queue projection."""
    from ..fabro.private_observation import observe_run
    from ..reliability.recovery import RecoveryError, _check_private_observation
    from . import product_job
    from .private_native_dispatch import _credentials, _verify_venue

    evidence = owner.evidence
    with ExitStack() as stack:
        adoption = projection.adoption
        _require(adoption is not None, ADOPTION_HELD)
        product = _launch_product(projection)
        run = stack.enter_context(snapshot.directory(evidence.workspace / ".forge-run"))
        stages = stack.enter_context(snapshot.directory(evidence.detail / "stages", code=_STAGE_SLOT_CHANGED))
        product_id = product_job.verify_private_binding(run, product)
        verify_product = _retain_product_binding(stack, run, product, product_id)
        candidate = _native_launch_binding(evidence, product, projection.receipt, fd, journal, stages, product_id)
        cre_policy = _pinned_cre_policy(Path(source), evidence.source_revision)

        def read_history():
            try:
                return _read_private_journal(journal, lambda conn: _read_bound_launch_history(
                    conn, candidate, cre_policy, evidence, projection))
            except RecoveryError as exc:
                raise Refused(str(exc)) from exc

        binding, historical = read_history()
        _adoption_confirmation(adoption, historical[-1], binding)
        order = _object(snapshot.read(evidence.detail / "order.json", limit=256 * 1024), 256 * 1024, INPUT_CHANGED)
        expected = _expected_intake(snapshot, order)
        if replay is None:
            _verify_venue(evidence.instance)
            token, _ = _credentials(snapshot, evidence.instance)

        raw, receipt_id, verify_receipt = _retain_intake_receipt(stack, stages)

        signed_window = None

        def verify_custody():
            nonlocal signed_window
            _require(read_history() == (binding, historical), JOURNAL_UNVERIFIED)
            verify_product()
            verify_receipt()
            checked, signed_window = verify_projection()
            projection.check_interval(checked, signed_window, require_live=False)

        def verify_deadline():
            _require(signed_window is not None, AUTHORITY_CHANGED)
            projection.check_interval(datetime.now(UTC), signed_window, require_live=False)

        verify_custody()
        observed = None
        if replay is None:
            observed = observe_run(evidence.instance, binding.expected, token=token, returned_id=adoption["run_id"],
                                   terminal_evidence=True, authorize_read=verify_deadline)
            _require(observed is not None and observed.terminal is not None and observed.run_id == adoption["run_id"],
                     _TERMINAL_UNOBSERVED)
            terminal, state = observed.terminal, observed.native_state
        else:
            terminal, state = _replay_terminal(replay)
        proof = _terminal_proof(evidence, adoption, binding, terminal, state, raw, receipt_id, order, expected)
        _require(replay is None or canonical(asdict(proof)) == canonical(replay), ADOPTION_HELD)
        active = True

        def verify_consumption(*, custody=True):
            _require(active, _TERMINAL_UNOBSERVED)
            if custody:
                verify_custody()
            if observed is not None:
                try:
                    _check_private_observation(binding, observed)
                except RecoveryError as exc:
                    raise Refused(str(exc)) from exc
            verify_deadline()

        try:
            verify_consumption(custody=not writer)
            yield proof, verify_consumption
        finally:
            active = False


def _adopt_confirmed_native(owner, fd, marker, original, binding, observed, confirmed, verify_bound):
    from ..reliability.recovery import _check_private_observation
    from .execution_lifecycle import Executions

    def check_same_send(current):
        _require((current.receipt, current.binding, current.intent, current.order_sha256, current.command_sha256)
                 == (original.receipt, original.binding, original.intent, original.order_sha256, original.command_sha256),
                 ADOPTION_HELD)

    def reopened():
        projection = _read_live_send_fence(owner, fd, marker, original.receipt, require_live=False, allow_adopted=True)
        check_same_send(projection)
        return projection

    def result(adoption, replayed):
        return {"status": "NATIVE_ADOPTED", "run_id": observed.run_id,
                "adoption_sha256": digest(adoption), "replayed": replayed}

    _check_private_observation(binding, observed)
    if original.adoption is not None:
        _require(reopened().adoption == original.adoption, ADOPTION_HELD)
        verify_bound()
        _, window = owner.recheck()
        _check_private_observation(binding, observed)
        original.check_interval(datetime.now(UTC), window, require_live=False)
        return result(original.adoption, True)

    commit_window = None

    def verify_before_commit(connection):
        nonlocal commit_window
        current = _read_send_projection(owner, fd, marker, connection, allow_adopted=True)
        check_same_send(current)
        _require(current.adoption == adoption, ADOPTION_HELD)
        checked_at, commit_window = owner.recheck()
        current.check_interval(checked_at, commit_window, require_live=False)
        verify_bound()

    def authorize_commit():
        _check_private_observation(binding, observed)
        original.check_interval(datetime.now(UTC), commit_window, require_live=False)

    with owner._existing_transaction(fd, marker, before_commit=verify_before_commit, adopting=True,
                                     authorize_commit=authorize_commit) as (store, conn, version):
        _require(version == PRIVATE_SEND_FENCE_VERSION, ADOPTION_HELD)
        current = _read_send_projection(owner, fd, marker, conn)
        check_same_send(current)
        _check_private_observation(binding, observed)
        now = datetime.now(UTC)
        stamp = now.isoformat()
        named = current.binding
        job_id = named["job_id"]
        row = conn.execute("SELECT record FROM afo_execution_liveness WHERE job_id=?", (job_id,)).fetchone()
        execution = _stored_object(row["record"], ADOPTION_HELD)
        adoption = {key: named[key] for key in ("order_id", "attempt_id", "command_id", "job_id", "nonce",
                                              "operations_epoch", "lease_epoch", "attempt_sha256")}
        adoption.update(schema="forge-c/private-prepared-native-adoption/1", scheduler_epoch=current.receipt["scheduler_epoch"],
                        order_version=current.receipt["order_version"], execution_revision=execution["revision"],
                        source_revision=owner.evidence.source_revision, run_id=observed.run_id,
                        binding_sha256=binding.sha256(), confirmation_sha256=digest(confirmed),
                        send_fence_sha256=digest(current.receipt), order_sha256=current.order_sha256,
                        command_sha256=current.command_sha256, prior_events_sha256=_adoption_events(conn), recorded_at=stamp)
        Store._migrate(conn, through=PRIVATE_ADOPTION_VERSION)
        owner._check_queue(conn, marker, expected_version=PRIVATE_ADOPTION_VERSION)
        conn.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                     (job_id, PRIVATE_ADOPTION_KIND, canonical(adoption).decode(), digest(adoption)))
        Executions(store).adopt_private_in(conn, execution, binding, observed, stamp)
        store._attempt_transition(conn, named["attempt_id"], "RUNNING", fabro_run_id=observed.run_id,
                                  factory_revision=owner.evidence.source_revision, event_at=stamp)
        _require(conn.execute(
            "UPDATE afo_commands_outbox SET state='ACKED',ack_ref=?"
            " WHERE command_id=? AND state='IN_FLIGHT' AND ack_ref IS NULL",
            (f"fabro_run:{observed.run_id}", named["command_id"]),
        ).rowcount == 1, ADOPTION_HELD)
        _require(store._transition(conn, named["order_id"], "RUNNING", f"Fabro run {observed.run_id} receipted",
                                   expect_version=adoption["order_version"], event_at=stamp), ADOPTION_HELD)
    try:
        _require(reopened().adoption == adoption, ADOPTION_HELD)
        verify_bound()
    except (Refused, QueueError, OSError, sqlite3.Error) as exc:
        raise QueueError(ADOPTION_COMMIT_UNKNOWN) from exc
    return result(adoption, False)


def _verify_active_stage_adoption(snapshot, workspace, run, c4_fd, revision, record):
    from . import product_job

    path = workspace / ".forge-run"
    code = product_job._STAGE_ADOPTION_REFUSED
    raw = canonical(record)
    try:
        with snapshot.directory(path, code=code) as named:
            _require(_identity(os.fstat(named)) == _identity(os.fstat(run)), code)
            _require(product_job.private_stage_adoption_revision(named, record) == revision
                     and product_job._binding_revision(os.fstat(c4_fd)) == revision
                     and os.pread(c4_fd, len(raw) + 1, 0) == raw, code)
            retained = os.fstat(c4_fd)
            _require(product_job._binding_revision(retained) == revision, code)
            product_job._check_binding_name(named, product_job._STAGE_ADOPTION, retained)
            product_job._require_binding_absent(named, product_job._STAGE_ADOPTION_PENDING)
        with snapshot.directory(path, code=code) as named_after:
            _require(_identity(os.fstat(named_after)) == _identity(os.fstat(run)), code)
            retained = os.fstat(c4_fd)
            _require(product_job._binding_revision(retained) == revision, code)
            product_job._check_binding_name(named_after, product_job._STAGE_ADOPTION, retained)
            product_job._require_binding_absent(named_after, product_job._STAGE_ADOPTION_PENDING)
    except (Refused, OSError):
        raise Refused(code) from None


def _active_stage_observation_body(binding, observed, stage_record, process):
    from ..fabro.private_observation import ObservedRun, ObservedScriptStage, ObservedStageProcess
    from ..reliability.recovery import RecoveryError, _check_private_observation

    code = "PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"
    _require(type(observed) is ObservedStageProcess and type(observed.stage) is ObservedScriptStage
             and type(observed.stage.run) is ObservedRun and observed.process == process
             and type(observed.ancestry_sha256) is str and re.fullmatch(r"[a-f0-9]{64}", observed.ancestry_sha256), code)
    run = observed.stage.run
    try:
        _check_private_observation(binding, run)
    except RecoveryError:
        raise
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        raise Refused(code) from None
    _require(run.run_id == stage_record["run_id"] and run.native_state == "running" and run.terminal is None, code)
    projection = observed.stage.projection
    names = {"run_id", "node_id", "stage_id", "stage_sequence", "stage_event_sha256", "command_sequence",
             "command_event_sha256", "last_sequence"}
    _require(type(projection) is dict and projection.keys() == names, code)
    _require((projection["run_id"], projection["node_id"], projection["stage_id"]) == (run.run_id, "intake", "intake@1")
             and all(type(projection[key]) is int for key in ("stage_sequence", "command_sequence", "last_sequence"))
             and 0 < projection["stage_sequence"] < projection["command_sequence"] <= projection["last_sequence"]
             and all(type(projection[key]) is str and re.fullmatch(r"[a-f0-9]{64}", projection[key])
                     for key in ("stage_event_sha256", "command_event_sha256")), code)
    return {"schema": "forge-c/private-active-stage-observation/1", "stage_adoption_sha256": digest(stage_record),
            "run_id": run.run_id, "node_id": "intake", "stage_id": "intake@1", "projection": projection,
            "process": asdict(process), "ancestry_sha256": observed.ancestry_sha256,
            "expires_epoch_ms": stage_record["expires_epoch_ms"]}


def _confirm_prepared_native(root, source, envelope, worker_grant, *, adopt=False, project_stage_adoption=False,
                             retain_stage_adoption=False, active_stage_process=None):
    """Confirm the original effect or project its existing exact confirmation into AFO."""
    from ..fabro.private_observation import observe_run, observe_active_stage_process, _valid_stage_process_pin
    from ..reliability.recovery import RecoveryError, SideEffectJournal, _check_private_observation
    from . import product_job
    from .private_native_dispatch import _credentials, _verify_venue

    def settlement(reason):
        return {"status": "SETTLEMENT_REQUIRED", "reason": reason}

    _require(not project_stage_adoption or adopt is True, ADOPTION_HELD)
    _require(not retain_stage_adoption or (project_stage_adoption is True and adopt is True), ADOPTION_HELD)
    if active_stage_process is not None:
        _require(adopt is True and project_stage_adoption is True and retain_stage_adoption is False
                 and _valid_stage_process_pin(active_stage_process), ADOPTION_HELD)
    _require(os.environ.get("FORGE_DURABLE_AUTONOMY") != "1", _QUEUE_UNAVAILABLE)
    root = Path(root)
    snapshot = _Snapshot(root)
    with ExitStack() as stack, _queue_failures():
        evidence, root_fd, verify_worker, max_queued = stack.enter_context(
            _prepared_worker_authority(root, source, envelope, worker_grant, snapshot=snapshot))
        journal = stack.enter_context(_journal_custody(root_fd, evidence.claim_custody))
        try:
            if project_stage_adoption:
                journal.check_names()
            else:
                journal.clear_cold_rollback()
        except (OSError, sqlite3.Error, Refused) as exc:
            raise Refused(JOURNAL_UNVERIFIED) from exc
        directory = os.open("conductor", DIRECTORY_FLAGS, dir_fd=root_fd)
        stack.callback(os.close, directory)
        owner = _ParkedIntake(root, root_fd, directory, evidence, envelope, max_queued,
                              lambda: _checked_launch_window(verify_worker))
        fd, marker = stack.enter_context(owner._enrolled_queue())
        if project_stage_adoption:
            owner._sidecars(_QUEUE_NAME)
        else:
            owner.clear_cold_queue_rollback(fd, marker)
        projection = _read_live_send_fence(owner, fd, marker, require_live=False, allow_adopted=True)
        if project_stage_adoption:
            _require(evidence.witness_required is True and projection.adoption is not None, ADOPTION_HELD)
        product = _launch_product(projection)
        if adopt and projection.adoption is None:
            def no_launch_receipt(connection):
                if journal.has_history(connection, product["attempt_id"]):
                    return False
                SideEffectJournal.verify_private_launch_audit_absent(connection, product["attempt_id"], product["nonce"])
                return True

            try:
                if _read_private_journal(journal, no_launch_receipt):
                    return settlement("PRIVATE_LAUNCH_CONFIRMATION_REQUIRED")
            except RecoveryError as exc:
                raise Refused(str(exc)) from exc
        run = stack.enter_context(snapshot.directory(evidence.workspace / ".forge-run"))
        stages = stack.enter_context(snapshot.directory(evidence.detail / "stages", code=_STAGE_SLOT_CHANGED))
        product_id = product_job.verify_private_binding(run, product)
        verify_product = _retain_product_binding(stack, run, product, product_id)
        candidate = _native_launch_binding(evidence, product, projection.receipt, fd, journal, stages, product_id)
        cre_policy = _pinned_cre_policy(Path(source), evidence.source_revision)

        def read_original(conn):
            return _read_bound_launch_history(conn, candidate, cre_policy, evidence, projection)

        def history(conn):
            checked_binding, records = read_original(conn)
            _require(checked_binding == binding, JOURNAL_UNVERIFIED)
            return records

        def check_live():
            current = _read_live_send_fence(owner, fd, marker, projection.receipt, require_live=False, allow_adopted=True)
            _require(current.adoption == projection.adoption, ADOPTION_HELD)
            verify_product()

        def verify_bound():
            try:
                _require(_read_private_journal(journal, history) == historical, JOURNAL_UNVERIFIED)
            except RecoveryError as exc:
                raise Refused(str(exc)) from exc
            verify_product()

        try:
            binding, historical = _read_private_journal(journal, read_original)
        except RecoveryError as exc:
            if adopt and projection.adoption is None and str(exc) == "PRIVATE_LAUNCH_PENDING_REQUIRED":
                return settlement("PRIVATE_LAUNCH_CONFIRMATION_REQUIRED")
            raise Refused(str(exc)) from exc
        current = historical[-1]
        if projection.adoption is not None:
            _adoption_confirmation(projection.adoption, current, binding)
        elif adopt and current["kind"] != "confirmed":
            return settlement("PRIVATE_LAUNCH_CONFIRMATION_REQUIRED")
        _verify_venue(evidence.instance)
        token, _ = _credentials(snapshot, evidence.instance)
        verify_bound()
        check_live()
        try:
            observed = observe_run(evidence.instance, binding.expected, token=token)
        except Refused as exc:
            return settlement(exc.code)
        if observed is None:
            return settlement("PRIVATE_FABRO_RUN_UNOBSERVED")

        if current["kind"] in ("hint", "confirmed") and current["run_id"] != observed.run_id:
            return settlement("PRIVATE_LAUNCH_NATIVE_ID_CONFLICT")
        confirmed = {"kind": "confirmed", "binding_sha256": binding.sha256(), "run_id": observed.run_id}
        if adopt:
            if not _ADOPTABLE_RUN_ID.fullmatch(observed.run_id):
                return settlement("PRIVATE_ADOPTION_RUN_ID_UNSUPPORTED")
            try:
                result = _adopt_confirmed_native(owner, fd, marker, projection, binding, observed, confirmed, verify_bound)
                if project_stage_adoption:
                    _require(result["status"] == "NATIVE_ADOPTED" and result["replayed"] is True, ADOPTION_HELD)

                    def check_stage_projection():
                        current = _read_live_send_fence(owner, fd, marker, projection.receipt, require_live=False, allow_adopted=True)
                        _require(_stage_adoption_projection_values(current) == _stage_adoption_projection_values(projection), ADOPTION_HELD)
                        verify_bound()
                        checked_at, window = owner.recheck()
                        current.check_interval(checked_at, window, require_live=False)
                        _require(checked_at < _milliseconds_utc(_witness_cutoff_ms(evidence, current)), EXPIRED)
                        return current

                    stage_record = _stage_adoption_record(evidence, check_stage_projection(), binding, confirmed)
                    stage_sha = digest(stage_record)

                    def authorize_stage_record():
                        check_stage_projection()
                        _checkout(Path(source), evidence.source_revision)
                        checked_at, window = owner.recheck()
                        projection.check_interval(checked_at, window, require_live=False)
                        _require(datetime.now(UTC) < _milliseconds_utc(stage_record["expires_epoch_ms"]), EXPIRED)

                    authorize_stage_record()
                    stage_result = {**result, "stage_adoption_sha256": stage_sha}
                    if retain_stage_adoption:
                        retained_id = product_job.retain_private_stage_adoption(run, stage_record, authorize=authorize_stage_record)
                        authorize_stage_record()
                        with snapshot.directory(evidence.workspace / ".forge-run") as named:
                            _require(_identity(os.fstat(named)) == _identity(os.fstat(run)), product_job._STAGE_ADOPTION_REFUSED)
                            _require(product_job.verify_private_stage_adoption(named, stage_record) == retained_id,
                                     product_job._STAGE_ADOPTION_REFUSED)
                        _require(datetime.now(UTC) < _milliseconds_utc(stage_record["expires_epoch_ms"]), EXPIRED)
                        stage_result["stage_adoption_retained"] = True
                    if active_stage_process is not None:
                        from ..lrtx import swe3_order

                        c4_revision = product_job.private_stage_adoption_revision(run, stage_record)
                        try:
                            c4_fd = os.open(product_job._STAGE_ADOPTION, FILE_FLAGS, dir_fd=run)
                        except OSError:
                            raise Refused(product_job._STAGE_ADOPTION_REFUSED) from None
                        stack.callback(os.close, c4_fd)

                        def verify_c4():
                            _verify_active_stage_adoption(snapshot, evidence.workspace, run, c4_fd, c4_revision, stage_record)

                        context = swe3_order.graph_render_context(envelope["model_profile"])
                        argv = swe3_order.stage_argv(evidence.detail, "intake", render_context=context, private_preflight=True)
                        command = hashlib.sha256(b"\0".join(os.fsencode(arg) for arg in argv) + b"\0").hexdigest()
                        try:
                            executable = os.stat(argv[0])
                        except OSError:
                            raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN") from None
                        with snapshot.directory(evidence.workspace) as cwd:
                            _require(stat.S_ISREG(executable.st_mode) and _identity(executable) == active_stage_process.executable_id
                                     and _identity(os.fstat(cwd)) == active_stage_process.workspace_id
                                     and active_stage_process.command_sha256 == command, "PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")

                        def authorize_active():
                            authorize_stage_record()
                            verify_c4()

                        authorize_active()
                        try:
                            active = observe_active_stage_process(evidence.instance, binding.expected, active_stage_process,
                                token=token, returned_id=stage_record["run_id"], node="intake", stage="intake@1",
                                authorize_read=authorize_active)
                            body = _active_stage_observation_body(binding, active, stage_record, active_stage_process)
                            verify_c4()
                            _require(datetime.now(UTC) < _milliseconds_utc(stage_record["expires_epoch_ms"]), EXPIRED)
                            active_sha = digest(body)
                            verify_c4()
                            _check_private_observation(binding, active.stage.run)
                            _require(datetime.now(UTC) < _milliseconds_utc(stage_record["expires_epoch_ms"]), EXPIRED)
                        except (Refused, RecoveryError) as exc:
                            return settlement(exc.code if isinstance(exc, Refused) else str(exc))
                        stage_result["active_stage_observation_sha256"] = active_sha
                    return stage_result
                return result
            except RecoveryError as exc:
                return settlement(str(exc))
            except Refused as exc:
                if exc.code == EXPIRED:
                    return settlement(exc.code)
                raise
            except QueueError as exc:
                if exc.code in (COMMIT_UNKNOWN, ADOPTION_COMMIT_UNKNOWN):
                    return settlement(ADOPTION_COMMIT_UNKNOWN)
                raise

        def expect_append(conn):
            _require(history(conn) == historical, JOURNAL_UNVERIFIED)
            return current != confirmed

        def read_back():
            expected = historical if current == confirmed else historical + [confirmed]
            _require(_read_private_journal(journal, history) == expected, JOURNAL_UNVERIFIED)

        try:
            changed = _commit_private_launch(
                journal, check_live, expect_append,
                lambda conn, check: SideEffectJournal.confirm_private_launch_in(conn, binding, check, cre_policy, observed),
                read_back, recheck_before_write=False,
            )
        except (QueueError, Refused) as exc:
            if exc.code in (CRE_COMMIT_UNKNOWN, "PRIVATE_LAUNCH_OBSERVATION_STALE"):
                return settlement(exc.code)
            raise
        return {"status": "NATIVE_CONFIRMED", "run_id": observed.run_id,
                "binding_sha256": binding.sha256(), "replayed": not changed}


@contextmanager
def _prepared_private_launch_effect(root, source, envelope, worker_grant, owner_id, *, before_pending=None,
                                    require_witness=False):
    """Keep the original operations fence through the durable, non-replayable send boundary."""
    from ..reliability.recovery import RecoveryError, private_launch_authority_digest
    from . import product_job

    _require(os.environ.get("FORGE_DURABLE_AUTONOMY") != "1", _QUEUE_UNAVAILABLE)
    root, source = Path(root), Path(source)
    snapshot = _Snapshot(root)
    with ExitStack() as stack:
        with _queue_failures():
            authority = stack.enter_context(_prepared_worker_authority(root, source, envelope, worker_grant, snapshot=snapshot))
            evidence, root_fd, verify_worker, max_queued = authority
            _require(not require_witness or evidence.witness_required, LAUNCH_AUTHORITY_UNVERIFIED)
            journal = stack.enter_context(_journal_custody(root_fd, evidence.claim_custody))
            try:
                journal.clear_cold_rollback()
            except (OSError, sqlite3.Error, Refused) as exc:
                raise Refused(JOURNAL_UNVERIFIED) from exc
            queue_directory = os.open("conductor", DIRECTORY_FLAGS, dir_fd=root_fd)
            stack.callback(os.close, queue_directory)
            with _claim_journal(root_fd, evidence.claim_custody, f"{evidence.order_id}-a1") as no_history:
                acquisition = _ParkedIntake(root, root_fd, queue_directory, evidence, envelope, max_queued,
                                           lambda: _checked_launch_window(verify_worker, no_history))
                receipt, _ = acquisition.acquire_send_fence(owner_id)
            owner = _ParkedIntake(root, root_fd, queue_directory, evidence, envelope, max_queued,
                                  lambda: _checked_launch_window(verify_worker))
            fd, marker = stack.enter_context(owner._enrolled_queue())
            projection = _read_live_send_fence(owner, fd, marker, receipt)
            product = _launch_product(projection)
            cre_policy = _pinned_cre_policy(source, evidence.source_revision)
            run = stack.enter_context(snapshot.directory(evidence.workspace / ".forge-run"))
            detail = stack.enter_context(snapshot.directory(evidence.detail))
            try:
                os.mkdir("stages", mode=0o700, dir_fd=detail)
            except FileExistsError:
                pass
            stages = stack.enter_context(snapshot.directory(evidence.detail / "stages", code=_STAGE_SLOT_CHANGED))
            _require(_private_entry(stages, "intake.json") is None, _STAGE_SLOT_CHANGED)
            os.fsync(stages)
            os.fsync(detail)
            binding_id = product_job.install(evidence.workspace, product, run_directory_fd=run)
            verify_product = _retain_product_binding(stack, run, product, binding_id)
            binding = _native_launch_binding(evidence, product, receipt, fd, journal, stages, binding_id)
            witness = None
            if evidence.witness_required:
                projection, (checked, _) = _read_live_send_scope(owner, fd, marker, receipt, require_live=True, allow_adopted=False)
                witness = _capture_launch_witness(evidence, projection, checked)
                try:
                    authority_sha = private_launch_authority_digest(witness)
                except RecoveryError as exc:
                    raise Refused(LAUNCH_AUTHORITY_UNVERIFIED) from exc
                binding = replace(binding, preparation=replace(binding.preparation, authority_sha256=authority_sha))

            def verify_live():
                current, (checked, _) = _read_live_send_scope(owner, fd, marker, receipt, require_live=True, allow_adopted=False)
                verify_product()
                _require(_private_entry(stages, "intake.json") is None, _STAGE_SLOT_CHANGED)
                if witness is not None:
                    _verify_witness_clock(witness, checked)
                return current

            if before_pending is not None:
                before_pending(evidence, binding, snapshot)
            _commit_pending_launch(journal, binding, cre_policy, verify_live, authority=witness)
            try:
                with _queue_failures():
                    verify_live()
            except (Refused, QueueError) as exc:
                if before_pending is not None:
                    raise _LaunchSettlementRequired(exc.code) from exc
                raise
        active, used, pid = True, False, os.getpid()
        handoff_lock, owning_thread = threading.Lock(), threading.current_thread()

        def verify_before_spawn():
            nonlocal used
            _require(os.getpid() == pid and threading.current_thread() is owning_thread, _HANDOFF_EXHAUSTED)
            _require(handoff_lock.acquire(blocking=False), _HANDOFF_EXHAUSTED)
            try:
                _require(active and not used, _HANDOFF_EXHAUSTED)
                used = True
                try:
                    _verify_pending_launch(journal, binding, cre_policy)
                except RecoveryError as exc:
                    raise Refused(str(exc)) from exc
                except (OSError, sqlite3.Error) as exc:
                    raise Refused(JOURNAL_UNVERIFIED) from exc
                with _queue_failures():
                    current = verify_live()
                    _require(active, _HANDOFF_EXHAUSTED)
                    if before_pending is not None:
                        sampled = time.monotonic_ns(), time.clock_gettime_ns(time.CLOCK_BOOTTIME)
                        now, window = owner.recheck()
                        current.check_interval(now, window)
                        if witness is not None:
                            _verify_witness_clock(witness, now, sampled=sampled)
                        cutoff = min(window[1].timestamp(), current.reservation.job["deadline_epoch"],
                                     current.receipt["scheduler_expires_epoch"])
                        return cutoff - now.timestamp(), sampled[0] / 1e9, sampled[1] / 1e9
            finally:
                handoff_lock.release()

        try:
            yield binding, verify_before_spawn
        finally:
            if os.getpid() == pid:
                if threading.current_thread() is owning_thread:
                    active = False
                else:
                    with handoff_lock:
                        active = False


def _prepared_queue_action(root, source, envelope, worker_grant, action):
    if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
        raise QueueError(_QUEUE_UNAVAILABLE)
    committing = False

    def entering_commit():
        nonlocal committing
        committing = True

    with _queue_failures():
        try:
            with _prepared_claim_authority(root, source, envelope, worker_grant) as (evidence, root_fd, recheck, max_queued):
                fd = os.open("conductor", DIRECTORY_FLAGS, dir_fd=root_fd)
                try:
                    owner = _ParkedIntake(Path(root), root_fd, fd, evidence, envelope, max_queued, recheck)
                    return action(owner, entering_commit=entering_commit)
                finally:
                    os.close(fd)
        except (sqlite3.Error, OSError) as exc:
            if committing:
                raise QueueError(COMMIT_UNKNOWN) from exc
            raise
