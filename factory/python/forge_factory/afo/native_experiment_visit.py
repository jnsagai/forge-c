"""Protected native experiment visits and original application-observer pins.

These records account for attempts. They confer no native launch, provider,
mission, role or acceptance authority.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path
import tempfile

from . import native_request_provenance as provenance
from .durable import Refused, canonical, digest, immutable_json, strict_json

VISIT = "forge-c/native-experiment-visit/1"
INDEX = "forge-c/native-experiment-visit-index/1"
CURSOR = "forge-c/native-experiment-cursor/1"
PIN = "forge-c/native-experiment-receipt-pin/1"
PENDING = "forge-c/native-experiment-pending-visit/1"
PENDING_NAME = "pending-visit.json"
INVALID = "NATIVE_EXPERIMENT_VISIT_INVALID"
CONFLICT = "NATIVE_EXPERIMENT_VISIT_CONFLICT"
INCOMPLETE = "NATIVE_EXPERIMENT_VISIT_INCOMPLETE"
OBSERVATION_BOUND = "NATIVE_EXPERIMENT_VISIT_OBSERVATION_BOUND"
MAX_VISIT = 2147483647


def _require(condition, code=INVALID):
    if not condition:
        raise Refused(code)


def _scope(scope):
    return provenance._validate_scope(scope)


def _root_matches(root, scope):
    _require(isinstance(root, Path) and root.is_absolute() and root.name == scope["job_id"]
             and root.parent.name == scope["manifest_sha256"] + "-evidence"
             and root.parent.parent.name == "qualification-manifests"
             and root.parent.parent.parent.name == "afo"
             and root.parent.parent.parent.parent.name == "state", INVALID)


def _slot_name(task_key, ordinal):
    return f"visit-{task_key}-{ordinal}.json"


def _index_name(request_id):
    return f"request-{request_id}.json"


def _cursor_name(task_key):
    return f"cursor-{task_key}.json"


def _pin_name(request_id, observer):
    return f"request-{request_id}-{observer}.pin.json"


def _record(directory, name):
    raw = provenance._read_leaf(directory / name)
    if raw is None:
        return None
    try:
        value = strict_json(raw, provenance.RECEIPT_LIMIT)
        _require(type(value) is dict and canonical(value) == raw)
        return value
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise Refused(INVALID) from None


def _slot(directory, root, task_key, ordinal):
    value = _record(directory, _slot_name(task_key, ordinal))
    if value is None:
        return None
    _require(value.keys() == {"schema", "scope"} and value["schema"] == VISIT)
    scope = _scope(value["scope"])
    _root_matches(root, scope)
    _require(scope["task_key"] == task_key and scope["visit"] == ordinal, CONFLICT)
    return value


def _index_for(slot):
    scope = slot["scope"]
    return {"schema": INDEX, "task_key": scope["task_key"], "visit": scope["visit"],
            "registration_sha256": digest(slot)}


def _publish_index(directory, verify, slot):
    expected = _index_for(slot)
    name = _index_name(slot["scope"]["request_id"])
    previous = _checked_index(directory, slot["scope"]["request_id"])
    if previous is None:
        verify()
        immutable_json(directory / name, expected)
        previous = _checked_index(directory, slot["scope"]["request_id"])
    _require(previous == expected, CONFLICT)
    return expected


def _checked_index(directory, request_id):
    value = _record(directory, _index_name(request_id))
    if value is not None:
        _require(value.keys() == {"schema", "task_key", "visit", "registration_sha256"}
                 and value["schema"] == INDEX
                 and provenance._matches(provenance.HASH, value["task_key"])
                 and provenance._matches(provenance.HASH, value["registration_sha256"])
                 and type(value["visit"]) is int and 1 <= value["visit"] <= MAX_VISIT)
    return value


def _write_cursor(directory, verify, value):
    path = directory / _cursor_name(value["task_key"])
    verify()
    fd, temporary = tempfile.mkstemp(prefix=".visit-cursor-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(value))
            stream.flush()
            os.fchmod(stream.fileno(), 0o400)
            os.fsync(stream.fileno())
        verify()
        os.replace(temporary, path)
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        verify()
        _require(canonical(_record(directory, path.name)) == canonical(value), CONFLICT)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _cursor(directory, root, task_key, verify, *, initialize=False, check_read=False):
    if check_read:
        verify()
    value = _record(directory, _cursor_name(task_key))
    if value is None:
        _require(initialize and _slot(directory, root, task_key, 1) is None, INCOMPLETE)
        value = {"schema": CURSOR, "job_id": root.name, "task_key": task_key,
                 "last_visit": 0, "last_registration_sha256": None}
        _write_cursor(directory, verify, value)
    _require(value.keys() == {"schema", "job_id", "task_key", "last_visit", "last_registration_sha256"}
             and value["schema"] == CURSOR and value["job_id"] == root.name and value["task_key"] == task_key
             and type(value["last_visit"]) is int and 0 <= value["last_visit"] <= MAX_VISIT)
    ordinal, pin = value["last_visit"], value["last_registration_sha256"]
    if ordinal == 0:
        _require(pin is None, CONFLICT)
    else:
        if check_read:
            verify()
        latest = _slot(directory, root, task_key, ordinal)
        _require(latest is not None and digest(latest) == pin, CONFLICT)
        if check_read:
            verify()
        _require(_checked_index(directory, latest["scope"]["request_id"]) == _index_for(latest), CONFLICT)
    return value


def _static_scope(scope):
    return {key: value for key, value in scope.items() if key not in {"visit", "request_id", "packet_sha256"}}


def _same_task(directory, root, cursor, scope):
    if cursor["last_visit"]:
        prior = _slot(directory, root, cursor["task_key"], cursor["last_visit"])
        _require(prior is not None and _static_scope(prior["scope"]) == _static_scope(scope), CONFLICT)


def _advance(directory, root, verify, cursor, slot):
    _require(slot["scope"]["visit"] == cursor["last_visit"] + 1, CONFLICT)
    _same_task(directory, root, cursor, slot["scope"])
    _publish_index(directory, verify, slot)
    value = {**cursor, "last_visit": slot["scope"]["visit"], "last_registration_sha256": digest(slot)}
    _write_cursor(directory, verify, value)
    return value


def _pending(directory, root):
    value = _record(directory, PENDING_NAME)
    if value is None:
        return None
    _require(value.keys() == {"schema", "registration"} and value["schema"] == PENDING)
    slot = value["registration"]
    _require(type(slot) is dict and slot.keys() == {"schema", "scope"} and slot["schema"] == VISIT)
    _root_matches(root, _scope(slot["scope"]))
    return slot


def _recover_pending(directory, root, verify):
    # A single job-wide marker binds the request ID before its per-task slot.
    # Recover it before accepting a request for any task, even after restart.
    slot = _pending(directory, root)
    if slot is None:
        return
    scope = slot["scope"]
    task_key, ordinal = scope["task_key"], scope["visit"]
    cursor = _cursor(directory, root, task_key, verify)
    current = cursor["last_visit"]
    existing = _slot(directory, root, task_key, ordinal)
    index = _checked_index(directory, scope["request_id"])
    _require(index is None or index == _index_for(slot), CONFLICT)
    if ordinal == current + 1:
        _same_task(directory, root, cursor, scope)
        if ordinal < MAX_VISIT:
            _require(_slot(directory, root, task_key, ordinal + 1) is None, CONFLICT)
        if existing is None:
            _require(index is None, CONFLICT)
            verify()
            immutable_json(directory / _slot_name(task_key, ordinal), slot)
            existing = _slot(directory, root, task_key, ordinal)
        _require(existing == slot, CONFLICT)
        _advance(directory, root, verify, cursor, slot)
    else:
        _require(ordinal == current and existing == slot and index == _index_for(slot)
                 and cursor["last_registration_sha256"] == digest(slot), CONFLICT)
    verify()
    (directory / PENDING_NAME).unlink()
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    verify()


def _lookup(directory, root, verify, request_id):
    index = _checked_index(directory, request_id)
    _require(index is not None, INCOMPLETE)
    slot = _slot(directory, root, index["task_key"], index["visit"])
    _require(slot is not None and slot["scope"]["request_id"] == request_id
             and _index_for(slot) == index, CONFLICT)
    cursor = _cursor(directory, root, index["task_key"], verify)
    _require(cursor["last_visit"] >= index["visit"], INCOMPLETE)
    return slot


def register(root: Path, fields: dict) -> dict:
    """Allocate exactly one protected ordinal for the trusted pre-send request."""
    _require(type(fields) is dict and "visit" not in fields)
    proposed = _scope({**fields, "visit": 1})
    _root_matches(root, proposed)
    task_key, request_id = proposed["task_key"], proposed["request_id"]
    with provenance._directory(root) as (directory, verify):
        _recover_pending(directory, root, verify)
        index = _checked_index(directory, request_id)
        _require(index is None or index["task_key"] == task_key, CONFLICT)
        if index is not None:
            stored = _lookup(directory, root, verify, request_id)
            scope = stored["scope"]
            _require(scope == {**proposed, "visit": scope["visit"]}, CONFLICT)
            return scope
        cursor = _cursor(directory, root, task_key, verify, initialize=True)
        ordinal = cursor["last_visit"] + 1
        _require(ordinal <= MAX_VISIT and _slot(directory, root, task_key, ordinal) is None, CONFLICT)
        if ordinal < MAX_VISIT:
            _require(_slot(directory, root, task_key, ordinal + 1) is None, CONFLICT)
        scope = _scope({**proposed, "visit": ordinal})
        _same_task(directory, root, cursor, scope)
        slot = {"schema": VISIT, "scope": scope}
        verify()
        immutable_json(directory / PENDING_NAME, {"schema": PENDING, "registration": slot})
        _require(_pending(directory, root) == slot, CONFLICT)
        _recover_pending(directory, root, verify)
        return scope


def lookup(root: Path, request_id: str) -> dict:
    """Read the exact immutable registration of a fully committed visit."""
    _require(provenance._matches(provenance.ID_PATTERNS["request_id"], request_id))
    with provenance._directory(root) as (directory, verify):
        return _lookup(directory, root, verify, request_id)["scope"]


def _pin(directory, scope, observer, slot):
    name = _pin_name(scope["request_id"], observer)
    value = _record(directory, name)
    if value is not None:
        _require(value.keys() == {"schema", "registration_sha256", "observer", "receipt_sha256"}
                 and value["schema"] == PIN and value["registration_sha256"] == digest(slot)
                 and value["observer"] == observer and provenance._matches(provenance.HASH, value["receipt_sha256"]), CONFLICT)
    return value


def capture(root: Path, scope: dict, observer: str, raw: bytes, *, nonce: str) -> str:
    """Capture and retain the original proof under one protected directory lock."""
    scope = _scope(scope)
    _root_matches(root, scope)
    _require(provenance._one_of(observer, provenance.OBSERVERS))
    provenance._body(raw, scope, nonce)
    with provenance._directory(root) as (directory, verify):
        slot = _lookup(directory, root, verify, scope["request_id"])
        _require(slot["scope"] == scope, CONFLICT)
        pin = _pin(directory, scope, observer, slot)
        leaf = provenance._read_leaf(directory / provenance._name(scope, observer))
        # A previous capture with no original pin is incomplete. Never recreate
        # a pin from an existing receipt's bytes or retry that provider effect.
        _require((pin is None) == (leaf is None), INCOMPLETE)
        observed = provenance._capture_locked(directory, verify, scope, observer, raw)
        if pin is None:
            pin = {"schema": PIN, "registration_sha256": digest(slot), "observer": observer,
                   "receipt_sha256": observed}
            verify()
            immutable_json(directory / _pin_name(scope["request_id"], observer), pin)
        _require(_pin(directory, scope, observer, slot) == pin and pin["receipt_sha256"] == observed, CONFLICT)
        return pin["receipt_sha256"]


def join(root: Path, scope: dict) -> dict:
    """Join both original digest pins to the existing application-byte receipts."""
    scope = _scope(scope)
    _root_matches(root, scope)
    with provenance._directory(root) as (directory, verify):
        slot = _lookup(directory, root, verify, scope["request_id"])
        _require(slot["scope"] == scope, CONFLICT)
        pins = [_pin(directory, scope, role, slot) for role in (provenance.SENDER, provenance.GATEWAY)]
        _require(all(pin is not None for pin in pins), INCOMPLETE)
        return provenance._join_locked(directory, verify, scope, sender_sha256=pins[0]["receipt_sha256"],
                                       gateway_sha256=pins[1]["receipt_sha256"])


def _inventory_row(directory, verify, slot, names):
    scope = slot["scope"]
    request_id = scope["request_id"]
    pins = {}
    for observer in (provenance.SENDER, provenance.GATEWAY):
        verify()
        pin_name = _pin_name(request_id, observer)
        receipt_name = provenance._name(scope, observer)
        pin = _pin(directory, scope, observer, slot)
        verify()
        raw = provenance._read_leaf(directory / receipt_name)
        _require((pin is None) == (raw is None), INCOMPLETE)
        if pin is None:
            pins[observer] = None
            continue
        receipt_sha = hashlib.sha256(raw).hexdigest()
        receipt = provenance._receipt(raw, receipt_name)
        _require(receipt_sha == pin["receipt_sha256"] and receipt["scope"] == scope
                 and receipt["observer"] == observer, provenance.RECEIPT_INVALID)
        pins[observer] = receipt_sha
        names.update((pin_name, receipt_name))
    body_sha = None
    if all(pins.values()):
        verify()
        joined = provenance._join_locked(directory, verify, scope, sender_sha256=pins[provenance.SENDER],
                                         gateway_sha256=pins[provenance.GATEWAY])
        body_sha = joined["body_sha256"]
    return {"scope": scope, "registration_sha256": digest(slot), "index_sha256": digest(_index_for(slot)),
            "sender_receipt_sha256": pins[provenance.SENDER], "gateway_receipt_sha256": pins[provenance.GATEWAY],
            "body_sha256": body_sha}


def observe(root: Path, *, max_entries: int = 200000, timeout_s: float = 120) -> dict:
    """Observe the complete protected visit roster without allocating or recovering it."""
    _require(type(max_entries) is int and 1 <= max_entries <= 200000
             and type(timeout_s) in (int, float) and 0 < timeout_s <= 120)
    _require(isinstance(root, Path) and root.is_absolute()
             and re.fullmatch(r"afo-product-[a-f0-9]{24}", root.name)
             and re.fullmatch(r"[a-f0-9]{64}-evidence", root.parent.name)
             and root.parent.parent.name == "qualification-manifests"
             and root.parent.parent.parent.name == "afo" and root.parent.parent.parent.parent.name == "state")
    deadline = time.monotonic() + timeout_s

    def check_time():
        _require(time.monotonic() <= deadline, OBSERVATION_BOUND)

    with provenance._directory(root, try_only=True) as (directory, verify_directory):
        def verify():
            check_time()
            verify_directory()
            check_time()

        actual = set()
        cursors = set()
        slots = {}
        verify()
        with os.scandir(directory) as entries:
            for entry in entries:
                check_time()
                _require(len(actual) < max_entries, OBSERVATION_BOUND)
                name = entry.name
                actual.add(name)
                _require(name != PENDING_NAME and not name.startswith((".visit-cursor-", ".publish-")), INCOMPLETE)
                cursor = re.fullmatch(r"cursor-([a-f0-9]{64})\.json", name)
                slot = re.fullmatch(r"visit-([a-f0-9]{64})-([1-9][0-9]{0,9})\.json", name)
                if cursor:
                    cursors.add(cursor[1])
                elif slot:
                    ordinal = int(slot[2])
                    _require(ordinal <= MAX_VISIT, CONFLICT)
                    slots.setdefault(slot[1], []).append(ordinal)

        expected = set()
        seen_requests = set()
        cursor_rows = []
        visits = []
        _require(slots.keys() <= cursors, INCOMPLETE)
        for task_key in sorted(cursors):
            verify()
            cursor = _cursor(directory, root, task_key, verify, check_read=True)
            ordinals = sorted(slots.get(task_key, []))
            _require(len(ordinals) >= cursor["last_visit"], INCOMPLETE)
            _require(len(ordinals) == cursor["last_visit"], CONFLICT)
            expected.add(_cursor_name(task_key))
            cursor_rows.append({"task_key": task_key, "sha256": digest(cursor)})
            prior = None
            for ordinal, actual_ordinal in enumerate(ordinals, start=1):
                verify()
                _require(ordinal == actual_ordinal, INCOMPLETE)
                slot = _slot(directory, root, task_key, ordinal)
                _require(slot is not None, INCOMPLETE)
                scope = slot["scope"]
                static_scope = _static_scope(scope)
                _require(prior is None or prior == static_scope, CONFLICT)
                prior = static_scope
                request_id = scope["request_id"]
                _require(request_id not in seen_requests, CONFLICT)
                seen_requests.add(request_id)
                verify()
                index = _checked_index(directory, request_id)
                _require(index is not None, INCOMPLETE)
                _require(index == _index_for(slot), CONFLICT)
                expected.update((_slot_name(task_key, ordinal), _index_name(request_id)))
                visits.append(_inventory_row(directory, verify, slot, expected))
        _require(expected == actual, CONFLICT)
        verify()
        result = {"schema": "forge-c/native-experiment-visit-inventory/1", "job_id": root.name,
                  "manifest_sha256": root.parent.name.removesuffix("-evidence"), "cursors": cursor_rows, "visits": visits}
    check_time()
    return result
