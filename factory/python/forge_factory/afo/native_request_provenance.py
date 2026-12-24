"""Private SWE.3 application-byte receipt capture and verification.

The trusted trial adapter supplies scope and independently retained receipt
digests. These observations confer no provider, admission or quality authority.
"""

from __future__ import annotations

import fcntl
import hashlib
import math
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from ..fabro.private_observation import RUN_ID
from .durable import Refused, canonical, digest, immutable_json, strict_json
from .fault_observer import MAX_BYTES, read_bytes
from .product_job import _job_id

SCHEMA = "forge-c/native-request-provenance/1"
SENDER = "native-sender"
GATEWAY = "private-gateway"
OBSERVERS = {SENDER, GATEWAY}
SCOPE_INVALID = "NATIVE_REQUEST_SCOPE_INVALID"
BODY_INVALID = "NATIVE_REQUEST_BODY_INVALID"
BINDING_MISMATCH = "NATIVE_REQUEST_BINDING_MISMATCH"
CUSTODY_INVALID = "NATIVE_REQUEST_CUSTODY_INVALID"
OBSERVATION_BUSY = "NATIVE_REQUEST_OBSERVATION_BUSY"
RECEIPT_INVALID = "NATIVE_REQUEST_RECEIPT_INVALID"
RECEIPT_CONFLICT = "NATIVE_REQUEST_RECEIPT_CONFLICT"
PEER_MISSING = "NATIVE_REQUEST_PEER_MISSING"
RECEIPT_LIMIT = 16384
HASH = re.compile(r"[a-f0-9]{64}")
HASH_FIELDS = {
    "manifest_sha256", "order_sha256", "native_instance_sha256", "source_tree_sha256",
    "export_sha256", "graph_sha256", "skill_sha256", "model_sha256", "task_key", "packet_sha256",
}
ID_PATTERNS = {
    "source_revision": re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}"),
    "case_id": re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}"),
    "order_id": re.compile(r"afo-[a-f0-9]{16}"),
    "native_order_id": re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}"),
    "native_run_id": RUN_ID,
    "model_id": re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,255}"),
    "request_id": re.compile(r"structured-request-[a-f0-9]{32}"),
}
SCOPE_FIELDS = HASH_FIELDS | ID_PATTERNS.keys() | {"attempt_id", "job_id", "arm", "role", "visit"}
RECEIPT_FIELDS = {"schema", "observer", "scope", "body_sha256", "body_bytes"}


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _one_of(value, options):
    return type(value) is str and value in options


def _validate_scope(scope):
    if type(scope) is not dict or any(type(key) is not str for key in scope) or scope.keys() != SCOPE_FIELDS:
        raise Refused(SCOPE_INVALID)
    if (not all(_matches(HASH, scope[key]) for key in HASH_FIELDS)
            or not all(_matches(pattern, scope[key]) for key, pattern in ID_PATTERNS.items())
            or not _matches(re.compile(re.escape(scope["order_id"]) + r"-a[1-9][0-9]{0,9}"), scope["attempt_id"])
            or type(scope["job_id"]) is not str or scope["job_id"] != _job_id(scope["attempt_id"])
            or not _one_of(scope["arm"], ("baseline", "candidate"))
            or not _one_of(scope["role"], ("swe3-author", "swe3-inspector"))
            or type(scope["visit"]) is not int or not 1 <= scope["visit"] <= 2147483647):
        raise Refused(SCOPE_INVALID)
    return dict(scope)


def _check_json_values(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is dict:
            for key, part in item.items():
                key.encode("utf-8")
                pending.append(part)
        elif type(item) is list:
            pending.extend(item)
        elif type(item) is str:
            item.encode("utf-8")
        elif type(item) is float and not math.isfinite(item):
            raise ValueError("nonfinite number")


def _body(raw, scope, nonce):
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_BYTES:
        raise Refused(BODY_INVALID)
    try:
        value = strict_json(raw.decode("utf-8"), MAX_BYTES)
        if type(value) is not dict:
            raise ValueError("expected object")
        _check_json_values(value)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise Refused(BODY_INVALID) from None
    binding = value.get("forge_execution")
    expected = {key: scope[key] for key in ("job_id", "request_id", "role")}
    if (type(nonce) is not str or not 1 <= len(nonce) <= 128
            or type(binding) is not dict or binding.keys() != expected.keys() | {"nonce"}
            or any(type(part) is not str for part in binding.values())
            or any(binding[key] != part for key, part in expected.items())
            or binding["nonce"] != nonce
            or type(value.get("model")) is not str or value["model"] != scope["model_id"]):
        raise Refused(BINDING_MISMATCH)


def _name(scope, observer):
    identity = [scope[key] for key in ("native_instance_sha256", "native_run_id", "job_id", "request_id")]
    return digest([*identity, observer]) + ".json"


def _identity(info):
    return (info.st_dev, info.st_ino)


@contextmanager
def _directory(root, *, try_only=False):
    descriptor = None
    try:
        if not isinstance(root, Path) or not root.is_absolute() or root.resolve(strict=True) != root:
            raise Refused(CUSTODY_INVALID)
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        original = _identity(os.fstat(descriptor))

        def verify():
            if root.resolve(strict=True) != root:
                raise Refused(CUSTODY_INVALID)
            for info in (os.fstat(descriptor), root.stat(follow_symlinks=False)):
                if (_identity(info) != original or not stat.S_ISDIR(info.st_mode)
                        or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid()):
                    raise Refused(CUSTODY_INVALID)

        verify()
        try:
            operation = fcntl.LOCK_SH | fcntl.LOCK_NB if try_only else fcntl.LOCK_EX
            fcntl.flock(descriptor, operation)
        except BlockingIOError:
            if try_only:
                raise Refused(OBSERVATION_BUSY) from None
            raise
        verify()
        yield Path(f"/proc/self/fd/{descriptor}"), verify
        verify()
    except Refused:
        raise
    except (OSError, ValueError, RuntimeError):
        raise Refused(CUSTODY_INVALID) from None
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                raise Refused(CUSTODY_INVALID) from None


def _file_revision(info):
    if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o400
            or info.st_uid != os.geteuid() or info.st_nlink != 1
            or not 0 < info.st_size <= RECEIPT_LIMIT):
        raise Refused(CUSTODY_INVALID)
    return (_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read_leaf(path):
    try:
        before = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    revision = _file_revision(before)
    try:
        raw = read_bytes(path, RECEIPT_LIMIT)
    except (OSError, ValueError):
        raise Refused(CUSTODY_INVALID) from None
    if _file_revision(path.stat(follow_symlinks=False)) != revision or len(raw) != before.st_size:
        raise Refused(CUSTODY_INVALID)
    return raw


def _receipt(raw, name):
    try:
        value = strict_json(raw, RECEIPT_LIMIT)
        if (type(value) is not dict or value.keys() != RECEIPT_FIELDS or value["schema"] != SCHEMA
                or not _one_of(value["observer"], OBSERVERS)
                or not _matches(HASH, value["body_sha256"])
                or type(value["body_bytes"]) is not int or not 1 <= value["body_bytes"] <= MAX_BYTES):
            raise ValueError("invalid receipt")
        scope = _validate_scope(value["scope"])
        if _name(scope, value["observer"]) != name or canonical(value) != raw:
            raise ValueError("invalid receipt identity")
        return value
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise Refused(RECEIPT_INVALID) from None


def capture(root: Path, scope: dict, observer: str, raw: bytes, *, nonce: str) -> str:
    """Seal the hash of one observed application request under a trusted scope."""
    scope = _validate_scope(scope)
    if not _one_of(observer, OBSERVERS):
        raise Refused(SCOPE_INVALID)
    _body(raw, scope, nonce)
    with _directory(root) as (directory, verify):
        return _capture_locked(directory, verify, scope, observer, raw)


def _capture_locked(directory, verify, scope, observer, raw):
    # The caller validates the scope and exact wire body before taking custody.
    value = {"schema": SCHEMA, "observer": observer, "scope": scope,
             "body_sha256": hashlib.sha256(raw).hexdigest(), "body_bytes": len(raw)}
    name = _name(scope, observer)
    expected = canonical(value)
    path = directory / name
    existing = _read_leaf(path)
    verify()
    if existing is None:
        try:
            immutable_json(path, value)
        except (OSError, ValueError):
            raise Refused(CUSTODY_INVALID) from None
        existing = _read_leaf(path)
        if existing is None:
            raise Refused(CUSTODY_INVALID)
    _receipt(existing, name)
    if existing != expected:
        raise Refused(RECEIPT_CONFLICT)
    verify()
    return hashlib.sha256(existing).hexdigest()


def join(root: Path, scope: dict, *, sender_sha256: str, gateway_sha256: str) -> dict:
    """Verify two receipts against original, independently retained digest pins."""
    scope = _validate_scope(scope)
    if not all(_matches(HASH, value) for value in (sender_sha256, gateway_sha256)):
        raise Refused(SCOPE_INVALID)
    with _directory(root) as (directory, verify):
        return _join_locked(directory, verify, scope, sender_sha256=sender_sha256, gateway_sha256=gateway_sha256)


def _join_locked(directory, verify, scope, *, sender_sha256, gateway_sha256):
    scope = _validate_scope(scope)
    if not all(_matches(HASH, value) for value in (sender_sha256, gateway_sha256)):
        raise Refused(SCOPE_INVALID)
    receipts = []
    for observer, expected in ((SENDER, sender_sha256), (GATEWAY, gateway_sha256)):
        name = _name(scope, observer)
        raw = _read_leaf(directory / name)
        if raw is None:
            raise Refused(PEER_MISSING)
        if hashlib.sha256(raw).hexdigest() != expected:
            raise Refused(RECEIPT_INVALID)
        receipt = _receipt(raw, name)
        if receipt["scope"] != scope or receipt["observer"] != observer:
            raise Refused(RECEIPT_INVALID)
        receipts.append(receipt)
        verify()
    sender, gateway = receipts
    if (sender["body_sha256"], sender["body_bytes"]) != (gateway["body_sha256"], gateway["body_bytes"]):
        raise Refused(RECEIPT_CONFLICT)
    return {"sender_receipt_sha256": sender_sha256, "gateway_receipt_sha256": gateway_sha256,
            "body_sha256": sender["body_sha256"]}
