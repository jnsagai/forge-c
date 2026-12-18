"""Deterministic visit/pin crash and identity controls; no provider execution."""
import hashlib
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor

import pytest

from forge_factory.afo import native_experiment_visit as visit, native_request_provenance as provenance
from forge_factory.afo.durable import Refused, canonical, digest
from test_afo_native_request_provenance import scope, _wire, _replace, NONCE  # noqa: F401


@pytest.fixture
def evidence_root(tmp_path, scope):
    root = tmp_path
    for part in ("state", "afo", "qualification-manifests", scope["manifest_sha256"] + "-evidence", scope["job_id"]):
        root /= part
        root.mkdir(mode=0o700)
        root.chmod(0o700)
    return root


def fields(scope, **changes):
    return {**{key: value for key, value in scope.items() if key != "visit"}, **changes}


def next_request():
    return "structured-request-" + "d" * 32


@pytest.mark.parametrize("role,arm", [("swe3-author", "baseline"), ("swe3-inspector", "candidate")])
def test_exact_visit_and_original_receipt_pins(evidence_root, scope, role, arm):
    root = evidence_root
    scope.update(role=role, arm=arm)
    assert visit.register(root, fields(scope)) == scope
    assert visit.lookup(root, scope["request_id"]) == scope
    assert visit.register(root, fields(scope)) == scope
    slot = {"schema": visit.VISIT, "scope": scope}
    assert (root / visit._slot_name(scope["task_key"], 1)).read_bytes() == canonical(slot)
    assert (root / visit._index_name(scope["request_id"])).read_bytes() == canonical(visit._index_for(slot))
    assert (root / visit._cursor_name(scope["task_key"])).stat().st_mode & 0o777 == 0o400
    raw = _wire(scope)
    sender = visit.capture(root, scope, provenance.SENDER, raw, nonce=NONCE)
    with pytest.raises(Refused, match=visit.INCOMPLETE):
        visit.join(root, scope)
    gateway = visit.capture(root, scope, provenance.GATEWAY, raw, nonce=NONCE)
    pin_path = root / visit._pin_name(scope["request_id"], provenance.SENDER)
    assert pin_path.read_bytes() == canonical({"schema": visit.PIN, "registration_sha256": digest(slot),
                                               "observer": provenance.SENDER, "receipt_sha256": sender})
    assert visit.capture(root, scope, provenance.SENDER, raw, nonce=NONCE) == sender
    assert visit.join(root, scope)["gateway_receipt_sha256"] == gateway
    assert visit.register(root, fields(scope, request_id=next_request()))["visit"] == 2


@pytest.mark.parametrize("cut", ["pending", "slot", "index", "cursor-before", "cursor-after"])
def test_crash_recovers_only_the_next_original_visit(evidence_root, scope, cut, monkeypatch):
    root = evidence_root
    publish, write_cursor = visit.immutable_json, visit._write_cursor

    def interrupt_publish(path, value):
        result = publish(path, value)
        if value["schema"] == {"pending": visit.PENDING, "slot": visit.VISIT, "index": visit.INDEX}.get(cut):
            raise OSError("fixture process interrupted after immutable publication")
        return result

    def interrupt_cursor(directory, verify, value):
        if cut == "cursor-before" and value["last_visit"]:
            raise OSError("fixture process interrupted before cursor replacement")
        result = write_cursor(directory, verify, value)
        if cut == "cursor-after" and value["last_visit"]:
            raise OSError("fixture process interrupted after cursor replacement")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(visit, "immutable_json", interrupt_publish)
        patch.setattr(visit, "_write_cursor", interrupt_cursor)
        with pytest.raises(Refused):
            visit.register(root, fields(scope))
    if cut != "cursor-after":
        with pytest.raises(Refused, match=visit.INCOMPLETE):
            visit.lookup(root, scope["request_id"])
    # The identical original request recovers only its registration. An absent
    # pair of observer pins still supplies no completed provider observation.
    assert visit.register(root, fields(scope)) == scope
    with pytest.raises(Refused, match=visit.INCOMPLETE):
        visit.join(root, scope)
    assert visit.register(root, fields(scope, request_id=next_request()))["visit"] == 2


def test_new_request_recovers_prior_unindexed_attempt_without_reusing_ordinal(evidence_root, scope, monkeypatch):
    original = visit.immutable_json
    with monkeypatch.context() as patch:
        def interrupted(path, value):
            result = original(path, value)
            if value["schema"] == visit.VISIT:
                raise OSError("fixture interrupted before index")
            return result
        patch.setattr(visit, "immutable_json", interrupted)
        with pytest.raises(Refused):
            visit.register(evidence_root, fields(scope))
    assert visit.register(evidence_root, fields(scope, request_id=next_request()))["visit"] == 2
    assert visit.lookup(evidence_root, scope["request_id"]) == scope


def test_cross_task_duplicate_after_slot_interruption_cannot_rebind(evidence_root, scope, monkeypatch):
    original = visit.immutable_json
    with monkeypatch.context() as patch:
        def interrupted(path, value):
            result = original(path, value)
            if value["schema"] == visit.VISIT:
                raise OSError("fixture interrupted before index")
            return result
        patch.setattr(visit, "immutable_json", interrupted)
        with pytest.raises(Refused):
            visit.register(evidence_root, fields(scope))
    with pytest.raises(Refused, match=visit.CONFLICT):
        visit.register(evidence_root, fields(scope, task_key="f" * 64))
    assert visit.lookup(evidence_root, scope["request_id"]) == scope
    assert visit.register(evidence_root, fields(scope, task_key="f" * 64, request_id=next_request()))["visit"] == 1


@pytest.mark.parametrize("ordinal", [True, 1.0])
def test_pending_recovery_rejects_noninteger_index_without_advancing(evidence_root, scope, ordinal, monkeypatch):
    original = visit.immutable_json
    with monkeypatch.context() as patch:
        def interrupted(path, value):
            result = original(path, value)
            if value["schema"] == visit.VISIT:
                raise OSError("fixture interrupted before index")
            return result
        patch.setattr(visit, "immutable_json", interrupted)
        with pytest.raises(Refused):
            visit.register(evidence_root, fields(scope))
    slot = {"schema": visit.VISIT, "scope": scope}
    index = {**visit._index_for(slot), "visit": ordinal}
    original(evidence_root / visit._index_name(scope["request_id"]), index)
    with pytest.raises(Refused, match=visit.INVALID):
        visit.register(evidence_root, fields(scope))
    cursor = visit.strict_json((evidence_root / visit._cursor_name(scope["task_key"])).read_bytes())
    assert cursor["last_visit"] == 0


@pytest.mark.parametrize("change", ["role", "native_run_id", "native_instance_sha256", "task_key", "packet_sha256"])
def test_duplicate_request_id_cannot_be_rebound(evidence_root, scope, change):
    visit.register(evidence_root, fields(scope))
    alternate = {"role": "swe3-inspector", "native_run_id": "01OTHERFIXTURE", "native_instance_sha256": "e" * 64,
                 "task_key": "f" * 64, "packet_sha256": "c" * 64}[change]
    with pytest.raises(Refused, match=visit.CONFLICT):
        visit.register(evidence_root, fields(scope, **{change: alternate}))


def test_new_visit_cannot_change_same_task_native_lifetime(evidence_root, scope):
    visit.register(evidence_root, fields(scope))
    with pytest.raises(Refused, match=visit.CONFLICT):
        visit.register(evidence_root, fields(scope, request_id=next_request(), native_instance_sha256="e" * 64))
    assert visit.register(evidence_root, fields(scope, request_id=next_request(), packet_sha256="c" * 64))["visit"] == 2


def test_concurrent_requests_allocate_distinct_slots(evidence_root, scope):
    requests = [fields(scope, request_id="structured-request-" + f"{index:032x}") for index in range(1, 5)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda value: visit.register(evidence_root, value), requests))
    assert sorted(item["visit"] for item in results) == [1, 2, 3, 4]
    assert all(visit.lookup(evidence_root, item["request_id"]) == item for item in results)


def test_no_cursor_cannot_infer_first_existing_slot(evidence_root, scope):
    visit.register(evidence_root, fields(scope))
    (evidence_root / visit._cursor_name(scope["task_key"])).unlink()
    with pytest.raises(Refused, match=visit.INCOMPLETE):
        visit.register(evidence_root, fields(scope))


def test_existing_receipt_without_original_pin_stays_incomplete(evidence_root, scope, monkeypatch):
    visit.register(evidence_root, fields(scope))
    publish = visit.immutable_json
    with monkeypatch.context() as patch:
        def interrupted(path, value):
            if value["schema"] == visit.PIN:
                raise OSError("fixture interrupted after receipt before pin")
            return publish(path, value)
        patch.setattr(visit, "immutable_json", interrupted)
        with pytest.raises(Refused):
            visit.capture(evidence_root, scope, provenance.SENDER, _wire(scope), nonce=NONCE)
    assert (evidence_root / provenance._name(scope, provenance.SENDER)).is_file()
    assert not (evidence_root / visit._pin_name(scope["request_id"], provenance.SENDER)).exists()
    with pytest.raises(Refused, match=visit.INCOMPLETE):
        visit.capture(evidence_root, scope, provenance.SENDER, _wire(scope), nonce=NONCE)


def test_foreign_or_missing_registration_and_changed_pin_refuse(evidence_root, scope):
    with pytest.raises(Refused, match=visit.INCOMPLETE):
        visit.capture(evidence_root, scope, provenance.SENDER, _wire(scope), nonce=NONCE)
    visit.register(evidence_root, fields(scope))
    raw = _wire(scope)
    foreign = {**scope, "native_instance_sha256": "e" * 64}
    with pytest.raises(Refused, match=visit.CONFLICT):
        visit.capture(evidence_root, foreign, provenance.SENDER, raw, nonce=NONCE)
    for observer in (provenance.SENDER, provenance.GATEWAY):
        visit.capture(evidence_root, scope, observer, raw, nonce=NONCE)
    pin_path = evidence_root / visit._pin_name(scope["request_id"], provenance.SENDER)
    pin = visit.strict_json(pin_path.read_bytes())
    pin["receipt_sha256"] = "0" * 64
    _replace(pin_path, canonical(pin))
    with pytest.raises(Refused, match=provenance.RECEIPT_INVALID):
        visit.join(evidence_root, scope)
    with pytest.raises(Refused, match=visit.CONFLICT):
        visit.capture(evidence_root, scope, provenance.SENDER, raw, nonce=NONCE)


def test_distinct_observed_wire_bytes_cannot_join(evidence_root, scope):
    visit.register(evidence_root, fields(scope))
    raw = _wire(scope)
    visit.capture(evidence_root, scope, provenance.SENDER, raw, nonce=NONCE)
    visit.capture(evidence_root, scope, provenance.GATEWAY, raw + b" ", nonce=NONCE)
    with pytest.raises(Refused, match=provenance.RECEIPT_CONFLICT):
        visit.join(evidence_root, scope)


def _snapshot(root):
    return {path.name: (path.read_bytes(), path.stat().st_mode, path.stat().st_mtime_ns)
            for path in root.iterdir()}


def _observe_refused(root, code, **kwargs):
    before = _snapshot(root)
    with pytest.raises(Refused, match=code) as caught:
        visit.observe(root, **kwargs)
    assert caught.value.code == code and caught.value.detail == ""
    assert _snapshot(root) == before


def test_observe_complete_roster_with_joined_and_unsent_visits(evidence_root, scope):
    root = evidence_root
    first = visit.register(root, fields(scope))
    second = visit.register(root, fields(scope, request_id=next_request()))
    inspector = visit.register(root, fields(scope, task_key="f" * 64, role="swe3-inspector",
                                            request_id="structured-request-" + "e" * 32))
    sender, gateway = [visit.capture(root, first, observer, _wire(first), nonce=NONCE)
                       for observer in (provenance.SENDER, provenance.GATEWAY)]
    second_sender = visit.capture(root, second, provenance.SENDER, _wire(second), nonce=NONCE)
    before = _snapshot(root)

    def row(value, s, g, body):
        slot = {"schema": visit.VISIT, "scope": value}
        return {"scope": value, "registration_sha256": digest(slot), "index_sha256": digest(visit._index_for(slot)),
                "sender_receipt_sha256": s, "gateway_receipt_sha256": g, "body_sha256": body}

    assert visit.observe(root) == {
        "schema": "forge-c/native-experiment-visit-inventory/1", "job_id": scope["job_id"],
        "manifest_sha256": scope["manifest_sha256"],
        "cursors": [{"task_key": item, "sha256": digest(visit.strict_json(
            before[visit._cursor_name(item)][0]))} for item in (scope["task_key"], inspector["task_key"])],
        "visits": [row(first, sender, gateway, hashlib.sha256(_wire(first)).hexdigest()),
                   row(second, second_sender, None, None), row(inspector, None, None, None)]}
    assert _snapshot(root) == before


def test_observe_empty_and_zero_cursor(evidence_root, scope):
    root = evidence_root
    empty = visit.observe(root)
    assert empty["visits"] == empty["cursors"] == []
    with provenance._directory(root) as (directory, verify):
        cursor = visit._cursor(directory, root, scope["task_key"], verify, initialize=True)
    before = _snapshot(root)
    assert visit.observe(root) == {**empty, "cursors": [{"task_key": scope["task_key"], "sha256": digest(cursor)}]}
    assert _snapshot(root) == before


@pytest.mark.parametrize("cut", ["pending-visit.json", ".visit-cursor-abandoned", ".publish-abandoned"])
def test_observe_retains_interrupted_publication(evidence_root, cut):
    (evidence_root / cut).write_bytes(b"unfinished")
    _observe_refused(evidence_root, visit.INCOMPLETE)


@pytest.mark.parametrize("missing,code", [
    ("cursor", visit.INCOMPLETE), ("earlier-slot", visit.INCOMPLETE), ("earlier-index", visit.INCOMPLETE),
    ("last-slot", visit.CONFLICT), ("last-index", visit.CONFLICT)])
def test_observe_missing_roster_leaf(evidence_root, scope, missing, code):
    root = evidence_root
    visit.register(root, fields(scope))
    second = visit.register(root, fields(scope, request_id=next_request()))
    leaves = {"cursor": visit._cursor_name(scope["task_key"]), "earlier-slot": visit._slot_name(scope["task_key"], 1),
              "earlier-index": visit._index_name(scope["request_id"]), "last-slot": visit._slot_name(scope["task_key"], 2),
              "last-index": visit._index_name(second["request_id"])}
    (root / leaves[missing]).unlink()
    _observe_refused(root, code)


@pytest.mark.parametrize("changed", ["slot", "index", "cursor"])
def test_observe_corrupt_roster_leaf(evidence_root, scope, changed):
    root = evidence_root
    visit.register(root, fields(scope))
    names = {"slot": visit._slot_name(scope["task_key"], 1), "index": visit._index_name(scope["request_id"]),
             "cursor": visit._cursor_name(scope["task_key"])}
    _replace(root / names[changed], b"{}")
    _observe_refused(root, visit.INVALID)


def test_observe_extra_slot(evidence_root, scope):
    visit.register(evidence_root, fields(scope))
    extra = {**scope, "visit": 2, "request_id": next_request()}
    visit.immutable_json(evidence_root / visit._slot_name(scope["task_key"], 2),
                         {"schema": visit.VISIT, "scope": extra})
    _observe_refused(evidence_root, visit.CONFLICT)


def test_observe_duplicate_cross_task_request(evidence_root, scope):
    root = evidence_root
    visit.register(root, fields(scope))
    second = visit.register(root, fields(scope, task_key="f" * 64, request_id=next_request()))
    duplicate = {"schema": visit.VISIT, "scope": {**second, "request_id": scope["request_id"]}}
    _replace(root / visit._slot_name(second["task_key"], 1), canonical(duplicate))
    _replace(root / visit._index_name(scope["request_id"]), canonical(visit._index_for(duplicate)))
    cursor_path = root / visit._cursor_name(second["task_key"])
    cursor = visit.strict_json(cursor_path.read_bytes())
    cursor["last_registration_sha256"] = digest(duplicate)
    _replace(cursor_path, canonical(cursor))
    _observe_refused(root, visit.CONFLICT)


def test_observe_changed_same_task_scope(evidence_root, scope):
    root = evidence_root
    visit.register(root, fields(scope))
    second = visit.register(root, fields(scope, request_id=next_request()))
    changed = {"schema": visit.VISIT, "scope": {**second, "model_sha256": "f" * 64}}
    _replace(root / visit._slot_name(scope["task_key"], 2), canonical(changed))
    _replace(root / visit._index_name(second["request_id"]), canonical(visit._index_for(changed)))
    cursor_path = root / visit._cursor_name(scope["task_key"])
    cursor = visit.strict_json(cursor_path.read_bytes())
    cursor["last_registration_sha256"] = digest(changed)
    _replace(cursor_path, canonical(cursor))
    _observe_refused(root, visit.CONFLICT)


@pytest.mark.parametrize("missing", ["pin", "receipt"])
def test_observe_missing_original_observer_component(evidence_root, scope, missing):
    root = evidence_root
    visit.register(root, fields(scope))
    visit.capture(root, scope, provenance.SENDER, _wire(scope), nonce=NONCE)
    leaf = (visit._pin_name(scope["request_id"], provenance.SENDER) if missing == "pin"
            else provenance._name(scope, provenance.SENDER))
    (root / leaf).unlink()
    _observe_refused(root, visit.INCOMPLETE)


@pytest.mark.parametrize("extra", ["arbitrary", "orphan-pin", "orphan-receipt", "orphan-index"])
def test_observe_unexpected_inventory_leaf(evidence_root, scope, extra):
    root = evidence_root
    visit.register(root, fields(scope))
    other = {**scope, "request_id": next_request()}
    names = {"arbitrary": "unrecognized.json", "orphan-pin": visit._pin_name(next_request(), provenance.SENDER),
             "orphan-receipt": provenance._name(other, provenance.GATEWAY),
             "orphan-index": visit._index_name(next_request())}
    visit.immutable_json(root / names[extra], {})
    _observe_refused(root, visit.CONFLICT)


@pytest.mark.parametrize("changed,code", [("pin", provenance.RECEIPT_INVALID), ("pair", provenance.RECEIPT_CONFLICT)])
def test_observe_modified_original_receipt_pair(evidence_root, scope, changed, code):
    root = evidence_root
    visit.register(root, fields(scope))
    visit.capture(root, scope, provenance.SENDER, _wire(scope), nonce=NONCE)
    visit.capture(root, scope, provenance.GATEWAY,
                  _wire(scope) + (b" " if changed == "pair" else b""), nonce=NONCE)
    if changed == "pin":
        path = root / visit._pin_name(scope["request_id"], provenance.SENDER)
        pin = visit.strict_json(path.read_bytes())
        pin["receipt_sha256"] = "0" * 64
        _replace(path, canonical(pin))
    _observe_refused(root, code)


@pytest.mark.parametrize("params", [{"max_entries": 0}, {"max_entries": True}, {"max_entries": 200001},
                                    {"timeout_s": float("inf")}, {"timeout_s": 0}, {"timeout_s": True},
                                    {"timeout_s": 10**400}, {"timeout_s": float("nan")}])
def test_observe_invalid_bounds(evidence_root, params):
    _observe_refused(evidence_root, visit.INVALID, **params)


def test_observe_entry_and_time_bound(evidence_root, scope, monkeypatch):
    visit.register(evidence_root, fields(scope))
    _observe_refused(evidence_root, visit.OBSERVATION_BOUND, max_entries=2)
    clock = iter((0, 0, 2))
    monkeypatch.setattr(visit.time, "monotonic", lambda: next(clock, 2))
    _observe_refused(evidence_root, visit.OBSERVATION_BOUND, timeout_s=1)


def test_observe_invalid_root(evidence_root):
    root = evidence_root.parent / "foreign"
    root.mkdir(mode=0o700)
    _observe_refused(root, visit.INVALID)


def test_observe_nonblocking_conflicting_writer_lock(evidence_root, scope):
    visit.register(evidence_root, fields(scope))
    with provenance._directory(evidence_root):
        _observe_refused(evidence_root, provenance.OBSERVATION_BUSY)
    assert len(visit.observe(evidence_root)["visits"]) == 1


@pytest.mark.parametrize("cut", ["cursor", "slot", "index", "pin"])
def test_observe_expires_between_record_reads(evidence_root, scope, monkeypatch, cut):
    root = evidence_root
    visit.register(root, fields(scope))
    visit.capture(root, scope, provenance.SENDER, _wire(scope), nonce=NONCE)
    clock = [0]
    original = visit._record

    def delayed(directory, name):
        assert clock[0] == 0, "observer read a record after its deadline"
        value = original(directory, name)
        if name.startswith(cut + "-") or (cut == "slot" and name.startswith("visit-")) or (
                cut == "index" and name == visit._index_name(scope["request_id"])) or (
                cut == "pin" and name.endswith(".pin.json")):
            clock[0] = 2
        return value

    original_leaf = provenance._read_leaf

    def checked_leaf(path):
        assert clock[0] == 0, "observer read a receipt after its deadline"
        return original_leaf(path)

    monkeypatch.setattr(visit.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(visit, "_record", delayed)
    monkeypatch.setattr(provenance, "_read_leaf", checked_leaf)
    _observe_refused(root, visit.OBSERVATION_BOUND, timeout_s=1)


def test_observe_expires_after_directory_exit_recheck(evidence_root, scope, monkeypatch):
    from contextlib import contextmanager

    root = evidence_root
    visit.register(root, fields(scope))
    clock = [0]
    original = provenance._directory

    @contextmanager
    def delayed(*args, **kwargs):
        with original(*args, **kwargs) as result:
            yield result
        clock[0] = 2

    monkeypatch.setattr(visit.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(provenance, "_directory", delayed)
    _observe_refused(root, visit.OBSERVATION_BOUND, timeout_s=1)
