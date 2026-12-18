"""Deterministic visit/pin crash and identity controls; no provider execution."""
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
