import hashlib
import json
import os
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from forge_factory.afo import native_request_provenance as provenance
from forge_factory.afo.durable import Refused
from forge_factory.afo.product_job import _job_id

NONCE = "fixture-private-nonce"
PROMPT = "private-fixture-content"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _path(root, scope, observer):
    parts = [scope[key] for key in ("native_instance_sha256", "native_run_id", "job_id", "request_id")]
    return root / (_sha(_canonical([*parts, observer])) + ".json")


def _body(scope):
    return {"model": scope["model_id"], "messages": [{"role": "user", "content": PROMPT}],
            "forge_execution": {**{key: scope[key] for key in ("job_id", "request_id", "role")}, "nonce": NONCE}}


def _wire(scope):
    return json.dumps(_body(scope)).encode()


def _assert_refused(code, action):
    with pytest.raises(Refused, match=code) as caught:
        action()
    assert caught.value.code == code and caught.value.detail == ""
    formatted = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert PROMPT not in formatted and NONCE not in formatted


@pytest.fixture
def root(tmp_path):
    directory = tmp_path / "private-receipts"
    directory.mkdir(mode=0o700)
    return directory


@pytest.fixture
def scope():
    order_id = "afo-" + "1" * 16
    attempt = order_id + "-a1"
    return {
        "manifest_sha256": "1" * 64, "case_id": "positive-01", "arm": "baseline",
        "order_id": order_id, "native_order_id": "WO-SWE3-QUAL-01", "order_sha256": "2" * 64,
        "attempt_id": attempt, "job_id": _job_id(attempt),
        "native_instance_sha256": "3" * 64, "native_run_id": "01NATIVEFIXTURE",
        "source_revision": "4" * 40, "source_tree_sha256": "5" * 64, "export_sha256": "6" * 64,
        "graph_sha256": "7" * 64, "role": "swe3-author", "skill_sha256": "8" * 64,
        "model_id": "hf.co/example/Ornith-Q8_0:latest", "model_sha256": "9" * 64,
        "task_key": "a" * 64, "visit": 1, "packet_sha256": "b" * 64,
        "request_id": "structured-request-" + "c" * 32,
    }


def _capture(root, scope, observer, raw=None):
    return provenance.capture(root, scope, observer, _wire(scope) if raw is None else raw, nonce=NONCE)


def _pair(root, scope, first=None, second=None):
    return {
        "sender_sha256": _capture(root, scope, provenance.SENDER, first),
        "gateway_sha256": _capture(root, scope, provenance.GATEWAY, second),
    }


def _replace(path, raw):
    path.unlink(missing_ok=True)
    path.write_bytes(raw)
    path.chmod(0o400)
    return _sha(raw)


@pytest.mark.parametrize("role,arm", [("swe3-author", "baseline"), ("swe3-inspector", "candidate")])
def test_exact_pair_replay_and_privacy(root, scope, role, arm):
    scope.update(role=role, arm=arm)
    raw = _wire(scope)
    (root / ".publish-interrupted").write_bytes(b"fixture abandoned temporary file")
    pins = _pair(root, scope)
    for observer, pin in ((provenance.SENDER, pins["sender_sha256"]), (provenance.GATEWAY, pins["gateway_sha256"])):
        path = _path(root, scope, observer)
        expected = {"schema": "forge-c/native-request-provenance/1", "observer": observer, "scope": scope,
                    "body_sha256": _sha(raw), "body_bytes": len(raw)}
        sealed = path.read_bytes()
        inode = path.stat().st_ino
        assert sealed == _canonical(expected) and pin == _sha(sealed)
        assert NONCE.encode() not in sealed and PROMPT.encode() not in sealed
        assert _capture(root, scope, observer) == pin
        assert path.stat().st_ino == inode and path.read_bytes() == sealed
    assert provenance.join(root, scope, **pins) == {
        "sender_receipt_sha256": pins["sender_sha256"], "gateway_receipt_sha256": pins["gateway_sha256"],
        "body_sha256": _sha(raw),
    }


def test_equal_json_with_different_wire_bytes_and_immutable_collision(root, scope):
    original = _wire(scope)
    variant = json.dumps(_body(scope), sort_keys=True, indent=2).encode()
    assert original != variant and json.loads(original) == json.loads(variant)
    pins = _pair(root, scope, original, variant)
    _assert_refused(provenance.RECEIPT_CONFLICT, lambda: provenance.join(root, scope, **pins))
    sender = _path(root, scope, provenance.SENDER)
    before = sender.read_bytes(), sender.stat().st_ino
    _assert_refused(provenance.RECEIPT_CONFLICT, lambda: _capture(root, scope, provenance.SENDER, variant))
    _assert_refused(provenance.RECEIPT_CONFLICT, lambda: _capture(root, {**scope, "visit": 2}, provenance.SENDER))
    assert (sender.read_bytes(), sender.stat().st_ino) == before


def test_equal_body_hash_but_different_pinned_lengths_refuse(root, scope):
    pins = _pair(root, scope)
    path = _path(root, scope, provenance.GATEWAY)
    changed = json.loads(path.read_bytes())
    changed["body_bytes"] += 1
    pins["gateway_sha256"] = _replace(path, _canonical(changed))
    _assert_refused(provenance.RECEIPT_CONFLICT, lambda: provenance.join(root, scope, **pins))


def test_every_scope_field_requires_exact_presence_and_type(root, scope):
    for key in scope:
        missing = {name: value for name, value in scope.items() if name != key}
        _assert_refused(provenance.SCOPE_INVALID, lambda: _capture(root, missing, provenance.SENDER, _wire(scope)))
        _assert_refused(provenance.SCOPE_INVALID, lambda: _capture(root, {**scope, key: False}, provenance.SENDER, _wire(scope)))
    for changes in ({"extra": "field"}, {"visit": 0}, {"visit": 2147483648}, {"visit": "1"},
                    {"arm": "unknown"}, {"role": "other"}, {"task_key": "A" * 64}, {"source_revision": "a" * 39},
                    {"attempt_id": scope["order_id"] + "-a0"}, {"model_id": "../path"}, {"native_run_id": "invalid/id"},
                    {"request_id": "other"}, {"case_id": "x" * 121}):
        _assert_refused(provenance.SCOPE_INVALID, lambda: _capture(root, {**scope, **changes}, provenance.SENDER, _wire(scope)))
    _assert_refused(provenance.SCOPE_INVALID, lambda: _capture(root, scope, "unknown"))
    assert not list(root.iterdir())


def test_every_scope_mutation_is_incompatible_with_original_pins(root, scope):
    pins = _pair(root, scope)
    original = {path.name: path.read_bytes() for path in root.iterdir()}
    for key, value in scope.items():
        changed = dict(scope)
        if key == "order_id":
            changed[key] = "afo-" + "d" * 16
            changed["attempt_id"] = changed[key] + "-a1"
            changed["job_id"] = _job_id(changed["attempt_id"])
        elif key == "attempt_id":
            changed[key] = scope["order_id"] + "-a2"
            changed["job_id"] = _job_id(changed[key])
        elif key == "job_id":
            changed[key] = "afo-product-" + "e" * 24
            _assert_refused(provenance.SCOPE_INVALID, lambda: provenance.join(root, changed, **pins))
            continue
        elif key == "role":
            changed[key] = "swe3-inspector"
        elif key == "arm":
            changed[key] = "candidate"
        elif key == "visit":
            changed[key] = 2
        elif key == "request_id":
            changed[key] = "structured-request-" + "d" * 32
        elif key in ("case_id", "native_order_id", "native_run_id", "model_id"):
            changed[key] = value + "-other"
        else:
            changed[key] = "f" * len(value)
        name_changed = key in ("order_id", "attempt_id", "native_instance_sha256", "native_run_id", "request_id")
        code = provenance.PEER_MISSING if name_changed else provenance.RECEIPT_INVALID
        _assert_refused(code, lambda: provenance.join(root, changed, **pins))
    assert {path.name: path.read_bytes() for path in root.iterdir()} == original


def test_missing_peer_and_pin_validation(root, scope):
    pin = _capture(root, scope, provenance.SENDER)
    _assert_refused(provenance.SCOPE_INVALID, lambda: provenance.join(root, scope, sender_sha256="bad", gateway_sha256=pin))
    _assert_refused(provenance.PEER_MISSING, lambda: provenance.join(root, scope, sender_sha256=pin, gateway_sha256=pin))
    _assert_refused(provenance.RECEIPT_INVALID, lambda: provenance.join(root, scope, sender_sha256="f" * 64, gateway_sha256=pin))
    assert len(list(root.iterdir())) == 1


def test_all_wire_binding_members_and_model_are_required(root, scope):
    for key in _body(scope)["forge_execution"]:
        for variant in ("missing", "mistyped", "mismatch"):
            body = _body(scope)
            if variant == "missing":
                del body["forge_execution"][key]
            else:
                body["forge_execution"][key] = False if variant == "mistyped" else "unexpected"
            _assert_refused(provenance.BINDING_MISMATCH, lambda: _capture(root, scope, provenance.SENDER, json.dumps(body).encode()))
    for transform in (lambda body: body["forge_execution"].update(extra="field"), lambda body: body.pop("forge_execution"),
                      lambda body: body.update(model="other"), lambda body: body.update(model=1),
                      lambda body: body.pop("model"), lambda body: body.update(forge_execution=[])):
        body = _body(scope)
        transform(body)
        _assert_refused(provenance.BINDING_MISMATCH, lambda: _capture(root, scope, provenance.SENDER, json.dumps(body).encode()))
    for nonce in ("wrong", "", "x" * 129, False):
        _assert_refused(provenance.BINDING_MISMATCH, lambda: provenance.capture(root, scope, provenance.SENDER, _wire(scope), nonce=nonce))
    assert not list(root.iterdir())


def test_body_format_bound_and_private_error_redaction(root, scope):
    base = _wire(scope)
    invalid = [b"", "", None, bytearray(base), b" " * (provenance.MAX_BYTES + 1), b"[]", b"null", b"{",
               b"{\xff}", b'{"a":NaN}', b'{"a":Infinity}', b'{"a":[1e999]}',
               b'{"\\ud800":1}', b'{"a":"\\udc00"}', b'{"nested":[{"a":"\\ud800"}]}',
               b"[" * 1500 + b"]" * 1500,
               b'{"private-fixture-content":1,"private-fixture-content":2}',
               b'{"nested":[{"private-fixture-content":1,"private-fixture-content":2}]}']
    for raw in invalid:
        _assert_refused(provenance.BODY_INVALID, lambda: provenance.capture(root, scope, provenance.SENDER, raw, nonce=NONCE))
    assert not list(root.iterdir())
    maximum = base + b" " * (provenance.MAX_BYTES - len(base))
    _capture(root, scope, provenance.SENDER, maximum)
    receipt = json.loads(_path(root, scope, provenance.SENDER).read_bytes())
    assert receipt["body_sha256"] == _sha(maximum) and receipt["body_bytes"] == provenance.MAX_BYTES


def test_unsafe_directories_are_refused_without_creating_evidence(root, scope, tmp_path):
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    for location in (tmp_path / "missing", Path("relative"), alias):
        _assert_refused(provenance.CUSTODY_INVALID, lambda: _capture(location, scope, provenance.SENDER))
    root.chmod(0o755)
    _assert_refused(provenance.CUSTODY_INVALID, lambda: _capture(root, scope, provenance.SENDER))
    root.chmod(0o700)
    assert not list(root.iterdir()) and not (tmp_path / "missing").exists()


@pytest.mark.parametrize("kind", ["symlink", "fifo", "oversize", "permissions", "hardlink"])
def test_untrusted_receipt_leaf_is_never_opened_or_replaced(root, scope, tmp_path, kind):
    path = _path(root, scope, provenance.SENDER)
    target = tmp_path / "unrelated"
    target.write_bytes(b"unrelated evidence")
    target.chmod(0o400)
    if kind == "symlink":
        path.symlink_to(target)
    elif kind == "fifo":
        os.mkfifo(path, 0o400)
    elif kind == "hardlink":
        path.hardlink_to(target)
    else:
        path.write_bytes(b"x" * (provenance.RECEIPT_LIMIT + 1) if kind == "oversize" else b"x")
        path.chmod(0o400 if kind == "oversize" else 0o600)
    before = path.lstat()
    _assert_refused(provenance.CUSTODY_INVALID, lambda: _capture(root, scope, provenance.SENDER))
    after = path.lstat()
    assert (after.st_ino, after.st_mode, after.st_size) == (before.st_ino, before.st_mode, before.st_size)
    assert target.read_bytes() == b"unrelated evidence"


@pytest.mark.parametrize("boundary", ["open", "publication"])
def test_named_directory_replacement_cannot_publish_into_replacement(root, scope, monkeypatch, boundary):
    displaced = root.with_name("displaced")

    def replace_directory():
        root.rename(displaced)
        root.mkdir(mode=0o700)

    if boundary == "open":
        original = os.open

        def changed_open(path, *args, **kwargs):
            descriptor = original(path, *args, **kwargs)
            if path == root:
                replace_directory()
            return descriptor

        monkeypatch.setattr(os, "open", changed_open)
    else:
        original = provenance.immutable_json

        def changed_publication(path, value):
            result = original(path, value)
            replace_directory()
            return result

        monkeypatch.setattr(provenance, "immutable_json", changed_publication)
    _assert_refused(provenance.CUSTODY_INVALID, lambda: _capture(root, scope, provenance.SENDER))
    assert not list(root.iterdir())
    assert _path(displaced, scope, provenance.SENDER).exists() == (boundary == "publication")


@pytest.mark.parametrize("boundary", ["before-link", "after-link"])
def test_publication_interruption_and_recovery(root, scope, monkeypatch, boundary):
    path = _path(root, scope, provenance.SENDER)
    real_link = os.link

    def interrupted_link(source, destination, *args, **kwargs):
        if Path(destination).name != path.name:
            return real_link(source, destination, *args, **kwargs)
        if boundary == "after-link":
            real_link(source, destination, *args, **kwargs)
        raise OSError("fixture publication acknowledgment lost")

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", interrupted_link)
        _assert_refused(provenance.CUSTODY_INVALID, lambda: _capture(root, scope, provenance.SENDER))
    assert path.exists() == (boundary == "after-link")
    original = (path.stat().st_ino, path.read_bytes()) if path.exists() else None
    pins = _pair(root, scope)
    assert provenance.join(root, scope, **pins)["body_sha256"] == _sha(_wire(scope))
    if original is not None:
        assert (path.stat().st_ino, path.read_bytes()) == original


@pytest.mark.parametrize("conflicting", [False, True])
def test_concurrent_trusted_publishers_and_joining_reader(root, scope, conflicting):
    barrier = Barrier(2)
    candidate = json.dumps(_body(scope), indent=2).encode() if conflicting else _wire(scope)

    def compete(raw):
        barrier.wait(timeout=5)
        try:
            return _capture(root, scope, provenance.SENDER, raw)
        except Refused as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(compete, (_wire(scope), candidate)))
    sender = _path(root, scope, provenance.SENDER)
    if conflicting:
        assert sorted(outcomes) == sorted([provenance.RECEIPT_CONFLICT, _sha(sender.read_bytes())])
    else:
        assert outcomes == [_sha(sender.read_bytes())] * 2
    raw = _wire(scope) if json.loads(sender.read_bytes())["body_sha256"] == _sha(_wire(scope)) else candidate
    original = sender.stat().st_ino, sender.read_bytes()
    pins = _pair(root, scope, raw, raw)
    barrier = Barrier(3)

    def replay_or_join(observer):
        barrier.wait(timeout=5)
        if observer == "join":
            return provenance.join(root, scope, **pins)["body_sha256"]
        return _capture(root, scope, observer, raw)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(replay_or_join, (provenance.SENDER, provenance.GATEWAY, "join")))
    assert results == [pins["sender_sha256"], pins["gateway_sha256"], _sha(raw)]
    assert (sender.stat().st_ino, sender.read_bytes()) == original


@pytest.mark.parametrize("corruption", ["schema", "extra", "missing", "observer", "scope", "scope-type", "length-bool",
                                        "length-zero", "length-exceeded", "body-hash", "misnamed", "noncanonical"])
def test_intrinsic_receipt_validation_after_matching_digest_pin(root, scope, corruption):
    pins = _pair(root, scope)
    path = _path(root, scope, provenance.SENDER)
    value = json.loads(path.read_bytes())
    if corruption == "schema":
        value["schema"] = "other"
    elif corruption == "extra":
        value["extra"] = "field"
    elif corruption == "missing":
        del value["body_bytes"]
    elif corruption == "observer":
        value["observer"] = provenance.GATEWAY
    elif corruption == "scope":
        value["scope"]["visit"] = 2
    elif corruption == "scope-type":
        value["scope"]["visit"] = True
    elif corruption in ("length-bool", "length-zero", "length-exceeded"):
        value["body_bytes"] = {"length-bool": True, "length-zero": 0, "length-exceeded": provenance.MAX_BYTES + 1}[corruption]
    elif corruption == "body-hash":
        value["body_sha256"] = "invalid"
    elif corruption == "misnamed":
        value["scope"]["request_id"] = "structured-request-" + "d" * 32
    altered = json.dumps(value, indent=2).encode() if corruption == "noncanonical" else _canonical(value)
    pins["sender_sha256"] = _replace(path, altered)
    original = path.stat().st_ino, path.read_bytes()
    _assert_refused(provenance.RECEIPT_INVALID, lambda: provenance.join(root, scope, **pins))
    capture_error = provenance.RECEIPT_CONFLICT if corruption == "scope" else provenance.RECEIPT_INVALID
    _assert_refused(capture_error, lambda: _capture(root, scope, provenance.SENDER))
    assert (path.stat().st_ino, path.read_bytes()) == original


def test_independently_retained_pins_reject_matching_canonical_replacements(root, scope):
    pins = _pair(root, scope)
    for observer in (provenance.SENDER, provenance.GATEWAY):
        path = _path(root, scope, observer)
        value = json.loads(path.read_bytes())
        value.update(body_sha256="f" * 64, body_bytes=100)
        _replace(path, _canonical(value))
    _assert_refused(provenance.RECEIPT_INVALID, lambda: provenance.join(root, scope, **pins))
