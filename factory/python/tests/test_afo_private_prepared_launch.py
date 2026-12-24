"""Private prepared-intake contract checks. Runtime coverage is a separate checkpoint."""

import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from forge_factory.afo import contracts, queue
from forge_factory.common import REPO_ROOT


SCHEMA = (REPO_ROOT / "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k"
          / "private-prepared-launch.schema.json")
SHA = "2" * 64


@pytest.fixture
def contract():
    schema = json.loads(SCHEMA.read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


@pytest.fixture
def manifest():
    request = {
        "schema_version": "1.0", "request_id": "PRIVATE-INTAKE-SCHEMA", "tenant_scope": "qualification",
        "input_manifest_ref": "launch.json", "approved_by": "fixture", "authorization_ref": "AUTH-PRIVATE",
        "driver_class": "FIXTURE_DRIVER", "target": "fixture-board", "safety_scope": "INTAKE_ONLY",
        "model_profile": "fixture-local", "submitted_utc": "2026-01-01T10:00:00Z", "priority": "NORMAL",
        "deadline_utc": "2026-01-01T10:05:00Z",
    }
    request["order_id"] = queue.order_id_for(request["tenant_scope"], request["request_id"])
    return {
        "schema": "forge-c/private-prepared-launch/1", "purpose": "SWE3_INTAKE_NO_INFERENCE",
        "request": request, "expires_epoch_ms": 1767261900000,
        "operations": {"epoch": 7, "lock_id": [0, 3]},
        "native": {
            "work_order": "PRIVATE-NATIVE-INTAKE", "order_sha256": SHA, "input_receipt": SHA,
            "profile": "fixture-local", "profile_sha256": SHA, "factory_revision": "4" * 40,
            "model": "fixture-author", "denied_provider_url": "http://127.0.0.1:65535",
            "pilot_operations": ["HAL_Fixture_Operation", "LL_Fixture_Operation"],
            "files": {name: SHA for name in ("order", "graph", "toml", "hook_binding", "workspace_manifest")},
        },
        "fabro": {
            "base_url": "http://127.0.0.1:1", "version": "0.362.0-nightly.0", "pid": 10,
            "boot_id": "d64bdaf3-ca14-4d7b-b005-9bf45f5e3632", "start_ticks": "20", "uid": 30,
            "network_namespace": "net:[40]", "executable": "/fixtures/fabro", "executable_sha256": SHA,
            "executable_id": [0, 50], "storage": "/fixtures/private/storage", "storage_id": [0, 60],
            "sqlite_id": [0, 70], "listener_inode": "80",
        },
        "worker": {"root_name": "forge-het-managed-" + "5" * 32, "cohort_manifest_sha256": SHA},
    }


def test_manifest_can_reconstruct_the_existing_afo_envelope(contract, manifest):
    contract.validate(manifest)
    request = deepcopy(manifest["request"])
    order_id = request.pop("order_id")
    request["manifest_sha256"] = SHA
    assert contracts.errors("work-order", request) == []
    assert order_id == queue.order_id_for(request["tenant_scope"], request["request_id"])


@pytest.mark.parametrize(("route", "field", "replacement"), [
    ((), "purpose", "SWE3_HANDOFF"),
    ((), "expires_epoch_ms", True),
    (("request",), "manifest_sha256", SHA),
    (("request",), "authorization_ref", "../outside"),
    (("request",), "authorization_ref", "AUTH-PRIVATE\n"),
    (("request",), "input_manifest_ref", "nested/launch.json"),
    (("operations",), "lock_id", [0, 0]),
    (("operations",), "lock_id", [0, 3, 5]),
    (("native",), "work_order", "../outside"),
    (("native",), "profile", "../outside"),
    (("native",), "pilot_operations", ["HAL_Fixture_Operation", "HAL_Fixture_Operation"]),
    (("native",), "denied_provider_url", "http://127.0.0.1:65536"),
    (("native",), "denied_provider_url", "http://127.0.0.1:01"),
    (("native",), "denied_provider_url", "http://127.0.0.1:80/"),
    (("native",), "denied_provider_url", "http://127.0.0.1:80\n"),
    (("native", "files"), "worker_binding", SHA),
    (("fabro",), "base_url", "http://localhost:80"),
    (("fabro",), "network_namespace", "pid:[40]"),
    (("fabro",), "executable", "fixtures/fabro"),
    (("fabro",), "executable", "/fixtures/\x00fabro"),
    (("fabro",), "token", "unexpected"),
    (("worker",), "root_name", "../outside"),
])
def test_manifest_rejects_out_of_contract_values(contract, manifest, route, field, replacement):
    target = manifest
    for part in route:
        target = target[part]
    target[field] = replacement
    assert tuple(contract.iter_errors(manifest))


def test_manifest_requires_workspace_manifest_hash(contract, manifest):
    del manifest["native"]["files"]["workspace_manifest"]
    assert tuple(contract.iter_errors(manifest))


def _private_launch_environment(monkeypatch, tmp_path):
    """Set the process environment that `_environment` and `_checkout` require, so the result does not depend on the
    caller's shell: trusted PATH entries only (no relative, missing or symlinked directories such as a merged-usr
    `/bin`), bytecode off with an empty private cache prefix outside the checkout, `GIT_OPTIONAL_LOCKS=0` as the only
    `GIT_*` variable, and PYTHONPATH naming this checkout. The checkout itself must still be clean."""
    import os
    import sys
    from pathlib import Path

    entries = [e for e in os.environ.get("PATH", "").split(os.pathsep)
               if e and Path(e).is_absolute() and Path(e).is_dir() and Path(e).resolve() == Path(e)]
    monkeypatch.setenv("PATH", os.pathsep.join(dict.fromkeys(entries)))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setattr(sys, "pycache_prefix", str(tmp_path / "bytecode"))
    for key in [k for k in os.environ if k.startswith("GIT_")] + ["PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT / "factory/python"))


@pytest.fixture
def native_package(tmp_path, monkeypatch):
    import os
    import shutil
    import socket
    import sqlite3
    import subprocess
    from datetime import UTC, datetime, timedelta
    from pathlib import Path
    from types import SimpleNamespace

    import yaml

    from forge_factory.afo import authz, policy, private_prepared_launch as prepared
    from forge_factory.afo.durable import canonical
    from forge_factory.afo.operations import Intent
    from forge_factory.common import sha256_bytes, sha256_file
    from forge_factory.lrtx import heterogeneous_preflight, swe3_order, swe3_preflight_cohort
    from forge_factory.lrtx.swe3_handoff import accepted_architecture

    archive = os.environ.get("FORGE_HET_NATIVE_REVIEW_ARCHITECTURE")
    if not archive:
        pytest.skip("Accepted native SWE.2 archive fixture not supplied")
    archive = Path(archive).resolve(strict=True)
    accepted = accepted_architecture(archive)
    assert accepted["receipt_sha256"] == "559391bf0d8bbedf68166c0c7e2575835d6a7d23f8e10f2b1a22c00c9dee1ddd"
    upstream = archive.parent.parent / accepted["source"]["order"]
    root = tmp_path / "private"
    worker = root / ("forge-het-managed-" + "5" * 32)
    authority = root / "authority"
    product = authority / "product"
    signing_key = tmp_path / "fixture-owner-key"
    denied_socket = socket.socket()
    denied_socket.bind(("127.0.0.1", 0))
    fabro_socket = socket.socket()
    fabro_socket.bind(("127.0.0.1", 0))
    denied = f"http://127.0.0.1:{denied_socket.getsockname()[1]}"
    connections = []

    def deny_connection(_handle, address):
        connections.append(address)
        pytest.fail("The read-only private intake fixture attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", deny_connection)
    monkeypatch.setattr(socket.socket, "connect_ex", deny_connection)
    umask = os.umask(0o077)
    try:
        for path in (root, root / "intake", root / "workorders", authority, product, worker, worker / "preflight"):
            path.mkdir(mode=0o700)
        private_arch = root / "inputs" / archive.parent.name / "architecture"
        shutil.copytree(archive, private_arch, symlinks=True)
        for name in ("workspace", "delivered"):
            shutil.copytree(upstream / name, root / "inputs" / upstream.name / name, symlinks=True)
        for path in (root / "inputs").rglob("*"):
            assert not path.is_symlink()
            if path.is_dir():
                path.chmod(0o700)
        for key, value in {"FORGE_STATE_DIR": str(root), "FORGE_DATA_ROOT": str(root / "data"),
                           "FORGE_OPERATIONS_INTENT": str(authority / "operations.json"),
                           "FORGE_LRTX_GATEWAY_URL": denied}.items():
            monkeypatch.setenv(key, value)
        _private_launch_environment(monkeypatch, tmp_path)
        intent = Intent()
        epoch = intent.set("RUNNING", actor="fixture", reason="isolated intake", initialize=True)["epoch"]
        lock = authority / "operations.lock"
        native_name = "PRIVATE-INTAKE-INTEGRATION"
        profile_id = "local-rtx-v2-omniverse2-ornith-q38-mtp3"
        pilot = ("HAL_TIM_ErrorCallback", "LL_TIM_CC_DisableChannel")
        workspace, toml = swe3_order.prepare(native_name, private_arch, profile_id, pilot=pilot, through="intake",
                                             preflight_root=worker)
        detail = workspace.parent / "detailed-design"
        order = swe3_order.load_order(detail)
        native_files = {"order": detail / "order.json", "graph": toml.with_name("workflow.fabro"), "toml": toml,
                        "hook_binding": toml.with_name("binding.json"), "workspace_manifest": toml.with_name("manifest.json")}

        def file_id(path):
            info = path.stat()
            return [info.st_dev, info.st_ino]

        executable = root / "fixture-fabro-image"
        executable.write_bytes(b"B1 fixture image with no executable behavior\n")
        executable.chmod(0o700)
        storage = root / "fabro"
        (storage / "db").mkdir(mode=0o700, parents=True)
        database = storage / "db/fabro.sqlite3"
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE fixture (id INTEGER)")
        db.close()
        now = datetime.now(UTC)
        cutoff = int((now + timedelta(seconds=120)).timestamp() * 1000)
        expiry = now + timedelta(minutes=5)
        worker_manifest = {"schema": swe3_preflight_cohort.EXECUTION_MANIFEST_SCHEMA,
                           **{key: order[key] for key in ("work_order", "order_sha256", "input_receipt")},
                           "detail": str(detail), "output": str(worker / "preflight"), "operations_epoch": epoch,
                           "expires_epoch_ms": int(expiry.timestamp() * 1000),
                           "stop_grace_ms": 1000, "afo_policy_sha256": SHA, "worker_policy_sha256": SHA,
                           "limits": {"attempts": 1, "elapsed_ms": 1000, "checks": 1, "bytes": 65536},
                           "resources": {"cpu_ids": [0], "memory_max_mib": 1024},
                           "toolchain": {"java": "/fixtures/java", "java_sha256": SHA, "jar": "/fixtures/jar", "jar_sha256": SHA}}
        assert worker_manifest.keys() == (swe3_preflight_cohort.MANIFEST_FIELDS | {"resources", "toolchain"})
        worker_path = authority / "manifest.json"
        worker_path.write_bytes(canonical(worker_manifest))
        ref = "AUTH-PRIVATE-INTAKE-FIXTURE"
        request = {"schema_version": "1.0", "request_id": "PRIVATE-INTAKE-FIXTURE", "tenant_scope": "private-qualification",
                   "input_manifest_ref": "launch.json", "approved_by": "fixture", "authorization_ref": ref,
                   "driver_class": "FIXTURE_DRIVER", "target": "fixture-board", "safety_scope": "INTAKE_ONLY",
                   "model_profile": profile_id, "submitted_utc": now.isoformat(), "deadline_utc": expiry.isoformat()}
        signed = {"schema": "forge-c/private-prepared-launch/1", "purpose": "SWE3_INTAKE_NO_INFERENCE",
                  "request": {**request, "order_id": queue.order_id_for(request["tenant_scope"], request["request_id"])},
                  "operations": {"epoch": epoch, "lock_id": file_id(lock)}, "expires_epoch_ms": cutoff,
                  "native": {**{key: order[key] for key in ("work_order", "order_sha256", "input_receipt", "profile", "profile_sha256")},
                             "factory_revision": json.loads(native_files["workspace_manifest"].read_bytes())["factory_revision"]["commit"],
                             "model": order["roles"]["author"], "denied_provider_url": denied, "pilot_operations": list(pilot),
                             "files": {name: sha256_file(path) for name, path in native_files.items()}},
                  "fabro": {"base_url": f"http://127.0.0.1:{fabro_socket.getsockname()[1]}", "version": "0.362.0-nightly.0",
                            "pid": os.getpid(), "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                            "start_ticks": "1", "uid": os.getuid(), "network_namespace": os.readlink("/proc/self/ns/net"),
                            "executable": str(executable), "executable_sha256": sha256_file(executable),
                            "executable_id": file_id(executable), "storage": str(storage), "storage_id": file_id(storage),
                            "sqlite_id": file_id(database), "listener_inode": "1"},
                  "worker": {"root_name": worker.name, "cohort_manifest_sha256": heterogeneous_preflight.identity(worker_manifest)}}
        raw_policy = yaml.safe_load(policy.POLICY_PATH.read_bytes())
        raw_policy.update(mode="PILOT", authorization_ref=ref)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(signing_key)], check=True)
        (product / "allowed-signers").write_bytes(b"fixture " + signing_key.with_suffix(".pub").read_bytes())
        grant = {"schema_version": "1.0", "authorization_id": ref, "approver": "fixture", "mode": "PILOT",
                 "approval_evidence_ref": "fixture:private-prepared-intake", "issued_utc": (now - timedelta(seconds=5)).isoformat(),
                 "expires_utc": expiry.isoformat(), "allowed_actions": ["submit_workorder", "launch_workorder"],
                 "scope": {"order_ids": [request["request_id"]], "driver_classes": [request["driver_class"]],
                           "models": [request["model_profile"]]}, "signature_ref": f"{ref}.sig"}
        grant_path = product / f"{ref}.json"
        launch = root / "intake/launch.json"

        def resign():
            launch.write_bytes(canonical(signed))
            request["manifest_sha256"] = sha256_file(launch)
            grant["signed_runbook_ref"] = "private-fabro:" + request["manifest_sha256"]
            grant["policy_sha256"] = sha256_bytes(canonical(raw_policy))
            (product / "afo.yaml").write_text(yaml.safe_dump(raw_policy))
            grant_path.write_bytes(canonical(grant))
            authz.sign(grant_path, signing_key)

        resign()
        yield SimpleNamespace(root=root, worker=worker, authority=authority, product=product, intent=intent, lock=lock,
                              signed=signed, request=request, grant=grant, policy=raw_policy, resign=resign, launch=launch,
                              order=order, detail=detail, native_files=native_files, worker_manifest=worker_manifest,
                              worker_path=worker_path, verifier=prepared, signers=product / "allowed-signers", now=now)
        assert not connections
    finally:
        os.umask(umask)
        denied_socket.close()
        fabro_socket.close()
        signing_key.unlink(missing_ok=True)
        signing_key.with_suffix(".pub").unlink(missing_ok=True)
        if root.exists():
            shutil.rmtree(root)


@pytest.fixture
def claim_journal(tmp_path):
    import os
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.reliability.store import CREStore

    directory = tmp_path / "supervisor"
    directory.mkdir(mode=0o700)
    path = directory / "incidents.sqlite3"
    store = CREStore(path)
    with store.conn() as connection:
        assert connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
    path.chmod(0o600)
    custody = prepared._ClaimCustody(prepared._identity(directory.stat()), prepared._identity(path.stat()))
    fd = os.open(tmp_path, prepared.DIRECTORY_FLAGS)
    try:
        yield path, fd, custody
    finally:
        os.close(fd)


def test_claim_journal_rechecks_fresh_history_without_writing(claim_journal):
    import sqlite3
    from contextlib import closing

    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.durable import Refused

    path, fd, custody = claim_journal
    old = path.read_bytes()
    attempt = "afo-0123456789abcdef-a1"
    with prepared._claim_journal(fd, custody, attempt) as verify:
        verify()
        assert path.read_bytes() == old
        with closing(sqlite3.connect(path)) as writer, writer:
            writer.execute("INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at)"
                           " VALUES (?,?,?,?,?)",
                           (f"workorder_launch:private:{attempt}0:unrelated", "workorder_launch",
                            "NON_REPLAYABLE", "PENDING", "fixture"))
        verify()
        with closing(sqlite3.connect(path)) as writer, writer:
            writer.execute("INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at)"
                           " VALUES (?,?,?,?,?)",
                           (f"workorder_launch:private:{attempt}:existing", "workorder_launch",
                            "NON_REPLAYABLE", "PENDING", "fixture"))
        handed_off = path.read_bytes()
        with pytest.raises(Refused, match=prepared.CLAIM_HELD):
            verify()
        assert path.read_bytes() == handed_off
    assert len(list(path.parent.iterdir())) == 1


@pytest.mark.parametrize("damage", ["unsigned", "missing", "mode", "copy", "directory", "sidecar", "schema", "busy"])
def test_claim_journal_refuses_unverified_custody(claim_journal, damage):
    import shutil
    import sqlite3
    from contextlib import ExitStack, closing

    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.durable import Refused

    path, fd, custody = claim_journal
    attempt = "afo-0123456789abcdef-a1"
    with ExitStack() as stack:
        if damage == "unsigned":
            custody = None
        elif damage == "missing":
            path.unlink()
        elif damage == "mode":
            path.chmod(0o644)
        elif damage == "copy":
            copy = path.with_suffix(".copy")
            shutil.copyfile(path, copy)
            copy.chmod(0o600)
            copy.replace(path)
        elif damage == "directory":
            held = path.parent.with_name("held")
            path.parent.rename(held)
            path.parent.mkdir(mode=0o700)
            (held / path.name).rename(path)
        elif damage == "sidecar":
            path.with_name(path.name + "-journal").touch(mode=0o600)
        elif damage == "schema":
            with closing(sqlite3.connect(path)) as writer, writer:
                writer.execute("DROP TRIGGER cre_side_effects_no_update")
        elif damage == "busy":
            blocker = stack.enter_context(closing(sqlite3.connect(path)))
            blocker.execute("BEGIN EXCLUSIVE")

        with pytest.raises(Refused, match=prepared.JOURNAL_UNVERIFIED):
            with prepared._claim_journal(fd, custody, attempt):
                pytest.fail("Unverified CRE custody was accepted")


def test_native_prepared_intake_is_read_only(native_package):
    import subprocess
    from pathlib import Path

    from forge_factory.afo import authz, policy
    from forge_factory.common import sha256_file

    case = native_package
    git_index = Path(subprocess.check_output(["git", "rev-parse", "--path-format=absolute", "--git-path", "index"],
                                            cwd=REPO_ROOT, text=True).strip())

    def snapshot():
        return {path: (path.stat().st_mtime_ns, sha256_file(path))
                for path in [git_index, *case.root.rglob("*")] if path.is_file()}

    before = snapshot()
    result = case.verifier.validate_prepared_launch(case.root, REPO_ROOT, case.request)

    def approve(envelope):
        current = policy.load(case.product / "afo.yaml", auth_base=case.product, allowed_signers=case.signers)
        decision = authz.verify(case.grant, policy_sha256=current.sha256, mode=current.mode, action="submit_workorder",
                                request={"order_id": envelope["request_id"], "driver_class": envelope["driver_class"],
                                         "model": envelope["model_profile"]}, base=case.product, allowed_signers=case.signers)
        return decision.allow, decision.code

    assert result.order_id == queue.validate_intake(case.request, repo=case.root / "intake", approve=approve)
    assert result.manifest_sha256 == case.request["manifest_sha256"]
    assert result.toml == case.native_files["toml"] and result.work_order == case.order["work_order"]
    assert result.order_id == case.signed["request"]["order_id"]
    assert result.deadline_epoch_ms == case.signed["expires_epoch_ms"]
    assert snapshot() == before


def test_retained_product_grant_inputs_are_rechecked_before_send(native_package):
    import base64

    from forge_factory.afo.durable import Refused

    case = native_package
    names = {"policy": "afo.yaml", "signers": "allowed-signers",
             "grant": f"{case.grant['authorization_id']}.json", "signature": case.grant["signature_ref"],
             "revocations": "revoked.txt"}
    with case.intent.lock():
        for slot, name in names.items():
            path = case.product / name
            snapshot = case.verifier._Snapshot(case.root)
            *_, captured = case.verifier._product_window(snapshot, case.request, capture=True)
            if slot == "revocations":
                assert captured["files"][slot] is None
                path.write_bytes(b"UNRELATED-FIXTURE-REVOCATION\n")
                try:
                    with pytest.raises(Refused, match=case.verifier.AUTHORITY_CHANGED):
                        snapshot.recheck()
                finally:
                    path.unlink()
                continue
            original = path.read_bytes()
            assert base64.b64decode(captured["files"][slot]["base64"]) == original
            displaced = path.with_suffix(path.suffix + ".displaced")
            path.rename(displaced)
            try:
                with pytest.raises(Refused, match=case.verifier.AUTHORITY_CHANGED):
                    snapshot.recheck()
                path.touch(mode=0o600)
                path.write_bytes(original + b"\n")
                with pytest.raises(Refused, match=case.verifier.AUTHORITY_CHANGED):
                    snapshot.recheck()
            finally:
                displaced.replace(path)


def _replace_native_file(case, name, data):
    from forge_factory.common import sha256_file

    path = case.native_files[name]
    path.write_bytes(data)
    case.signed["native"]["files"][name] = sha256_file(path)


def _resign_order(case):
    from forge_factory.afo.durable import canonical
    from forge_factory.lrtx import heterogeneous_preflight, swe3_order

    old_seal = case.order.pop("order_sha256")
    new_seal = swe3_order.identity(case.order)
    assert new_seal != old_seal
    case.order["order_sha256"] = new_seal
    case.signed["native"]["order_sha256"] = new_seal
    case.worker_manifest["order_sha256"] = new_seal
    case.worker_path.write_bytes(canonical(case.worker_manifest))
    case.signed["worker"]["cohort_manifest_sha256"] = heterogeneous_preflight.identity(case.worker_manifest)
    _replace_native_file(case, "order", canonical(case.order))


@pytest.mark.parametrize(("mutation", "expected"), [
    ("digest", "PRIVATE_PREPARED_MANIFEST_INVALID"),
    ("wrong-request", "PRIVATE_PREPARED_MANIFEST_INVALID"),
    ("missing-scope", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("floor-invalid", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("policy-path", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("signature-path", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("wrong-approver", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("revoked", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("expired-grant", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("stale-epoch", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("malformed", "PRIVATE_PREPARED_MANIFEST_INVALID"),
    ("lock-replaced", "OPERATIONS_LOCK_IDENTITY_CHANGED"),
    ("lock-missing", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("manifest-symlink", "PRIVATE_PREPARED_MANIFEST_INVALID"),
    ("manifest-hardlink", "PRIVATE_PREPARED_MANIFEST_INVALID"),
    ("worker-digest", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("worker-window", "PRIVATE_PREPARED_EXPIRED"),
    ("worker-path", "PRIVATE_PREPARED_AUTHORITY_CHANGED"),
    ("worker-directory-identity", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("instance-id", "PRIVATE_PREPARED_INSTANCE_CHANGED"),
    ("instance-missing", "PRIVATE_PREPARED_INSTANCE_CHANGED"),
    ("dirty-revision", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("untrusted-path", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("path-alias", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("wrong-author", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("wrong-profile", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("wrong-pilot", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("wrong-receipt", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("malformed-archive", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("wrong-title", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("graph", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("toml", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("hook_binding", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("wrong-code-mode", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("non-object-revision", "PRIVATE_PREPARED_INPUT_CHANGED"),
    ("missing-resume-identity", "PRIVATE_PREPARED_INPUT_CHANGED"),
])
def test_native_intake_refuses_changed_signed_or_named_inputs(native_package, monkeypatch, mutation, expected):
    from datetime import timedelta
    from pathlib import Path

    from forge_factory.afo import policy, private_prepared_launch as prepared
    from forge_factory.afo.durable import Refused, canonical
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import heterogeneous_preflight, swe2_acceptance

    case = native_package
    if mutation == "digest":
        case.request["manifest_sha256"] = SHA
    elif mutation == "wrong-request":
        case.request["target"] = "different target"
    elif mutation == "missing-scope":
        del case.grant["scope"]["driver_classes"]
        case.resign()
    elif mutation == "floor-invalid":
        floor_key, value = next((name, value) for name, value in policy.FLOOR.items() if isinstance(value, bool))
        section, key = floor_key.split(".", 1)
        case.policy[section][key] = not value
        assert policy.floor_violations(case.policy)
        case.resign()
    elif mutation == "policy-path":
        case.policy["authorization_ref"] = "../outside"
        case.resign()
        monkeypatch.setattr(policy, "load", lambda *_args, **_kw: pytest.fail("Lookup must follow basename validation"))
    elif mutation == "signature-path":
        case.grant["signature_ref"] = "../outside.sig"
        case.resign()
        monkeypatch.setattr(policy, "load", lambda *_args, **_kw: pytest.fail("Lookup must follow basename validation"))
    elif mutation == "wrong-approver":
        case.grant["approver"] = "different owner"
        case.resign()
    elif mutation == "revoked":
        (case.product / "revoked.txt").write_text(case.grant["authorization_id"] + "\n")
    elif mutation == "expired-grant":
        case.grant["expires_utc"] = (case.now - timedelta(seconds=1)).isoformat()
        case.resign()
    elif mutation == "stale-epoch":
        case.intent.set("PAUSED", actor="fixture", reason="advance epoch")
    elif mutation == "malformed":
        case.launch.write_bytes(b'{"schema": "first", "schema": "second"}')
        case.request["manifest_sha256"] = sha256_file(case.launch)
    elif mutation == "lock-replaced":
        case.lock.rename(case.lock.with_name("prior.lock"))
        case.lock.touch(mode=0o600)
    elif mutation == "lock-missing":
        case.lock.unlink()
    elif mutation in ("manifest-symlink", "manifest-hardlink"):
        private_copy = case.launch.with_name("original.json")
        case.launch.rename(private_copy)
        if mutation == "manifest-symlink":
            case.launch.symlink_to(private_copy)
        else:
            case.launch.hardlink_to(private_copy)
    elif mutation == "worker-digest":
        case.worker_manifest["expires_epoch_ms"] += 1
        case.worker_path.write_bytes(canonical(case.worker_manifest))
    elif mutation == "worker-window":
        case.worker_manifest["expires_epoch_ms"] = case.signed["expires_epoch_ms"] - 1
        case.worker_path.write_bytes(canonical(case.worker_manifest))
        case.signed["worker"]["cohort_manifest_sha256"] = heterogeneous_preflight.identity(case.worker_manifest)
        case.resign()
    elif mutation == "worker-path":
        case.worker_manifest["output"] = str(case.worker / "different-output")
        case.worker_path.write_bytes(canonical(case.worker_manifest))
        case.signed["worker"]["cohort_manifest_sha256"] = heterogeneous_preflight.identity(case.worker_manifest)
        case.resign()
    elif mutation == "worker-directory-identity":
        case.order["preflight"]["output_id"][1] += 1
        _resign_order(case)
        case.resign()
    elif mutation == "instance-id":
        case.signed["fabro"]["sqlite_id"][1] += 1
        case.resign()
    elif mutation == "instance-missing":
        Path(case.signed["fabro"]["executable"]).unlink()
    elif mutation == "dirty-revision":
        case.signed["native"]["factory_revision"] = "0" * 40
        case.resign()
    elif mutation in ("untrusted-path", "path-alias"):
        path = case.root
        if mutation == "path-alias":
            path = case.root / "tool-alias"
            path.symlink_to("/usr/bin", target_is_directory=True)
        monkeypatch.setenv("PATH", str(path), prepend=":")
        monkeypatch.setattr(prepared, "_checkout", lambda *_args: pytest.fail("PATH must be verified before any Git call"))
    elif mutation == "wrong-author":
        case.signed["native"]["model"] = "unapproved-model"
        case.resign()
    elif mutation == "wrong-profile":
        case.signed["request"]["model_profile"] = case.request["model_profile"] = "unapproved-profile"
        case.grant["scope"]["models"] = ["unapproved-profile"]
        case.resign()
    elif mutation in ("wrong-title", "wrong-pilot", "wrong-receipt"):
        if mutation == "wrong-title":
            case.order["display_title"] += "\ninvalid title"
        elif mutation == "wrong-pilot":
            case.order["pilot_operations"] = ["HAL_TIM_ErrorCallback", "LL_TIM_UnapprovedOperation"]
            case.signed["native"]["pilot_operations"] = case.order["pilot_operations"]
        else:
            case.order["input_receipt"] = SHA
            case.signed["native"]["input_receipt"] = SHA
            case.worker_manifest["input_receipt"] = SHA
        _resign_order(case)
        case.resign()
    elif mutation == "malformed-archive":
        (Path(case.order["architecture"]) / swe2_acceptance.FINAL).write_bytes(b"[]")
    elif mutation in ("graph", "toml", "hook_binding"):
        old = case.native_files[mutation].read_bytes()
        data = old.replace(b'"intake"', b'"another node"') if mutation == "hook_binding" else old + b"\n# changed\n"
        assert data != old
        _replace_native_file(case, mutation, data)
        case.resign()
    elif mutation in ("wrong-code-mode", "missing-resume-identity", "non-object-revision"):
        record = json.loads(case.native_files["workspace_manifest"].read_bytes())
        if mutation == "wrong-code-mode":
            record["code_mode"] = "OTHER_MODE"
        elif mutation == "non-object-revision":
            record["factory_revision"] = []
        else:
            del record["resume_identity"]
        _replace_native_file(case, "workspace_manifest", canonical(record))
        case.resign()
    with pytest.raises(Refused, match=rf"^{expected}:"):
        prepared.validate_prepared_launch(case.root, REPO_ROOT, case.request)


def test_signed_cli_parks_private_intake_and_preserves_ordinary_queue(native_package, tmp_path, capsys):
    import sqlite3
    from contextlib import closing

    from forge_factory.afo import cli
    from forge_factory.afo.durable import digest

    case = native_package
    envelope = tmp_path / "envelope.json"
    envelope.write_text(json.dumps(case.request))
    command = ["submit", str(envelope), "--private-prepared-root", str(case.root)]
    order_id = case.signed["request"]["order_id"]
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out) == {"order_id": order_id, "created": True}
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out) == {"order_id": order_id, "created": False}
    directory = case.root / "conductor"
    assert not (directory / "conductor.sqlite3").exists()
    private = directory / "private-prepared.sqlite3"
    with closing(sqlite3.connect(f"{private.as_uri()}?mode=ro", uri=True)) as reader:
        assert reader.execute("SELECT state,launch_scope,launch_envelope_sha256 FROM afo_work_orders").fetchall() == [
            ("QUEUED", "SWE3_INTAKE_NO_INFERENCE", digest(case.request)),
        ]
        assert reader.execute("SELECT type FROM afo_lifecycle_events ORDER BY seq").fetchall() == [
            ("afo.submitted",), ("afo.state_queued",),
        ]
        assert reader.execute("SELECT COUNT(*) FROM afo_attempts").fetchone()[0] == 0
        assert reader.execute("SELECT COUNT(*) FROM afo_commands_outbox").fetchone()[0] == 0
    case.signed["request"]["priority"] = case.request["priority"] = "HIGH"
    case.resign()
    envelope.write_text(json.dumps(case.request))
    assert cli.main(command) == 2
    assert json.loads(capsys.readouterr().out)["rejected"] == "CONFLICT"


def test_existing_parked_queue_refuses_a_second_signed_order(native_package):
    from forge_factory.afo.queue import QueueError

    case = native_package
    assert case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request)[1]
    path = case.root / "conductor/private-prepared.sqlite3"
    baseline = path.read_bytes()
    request_id = "SECOND-PRIVATE-INTAKE"
    case.request["request_id"] = request_id
    case.signed["request"]["request_id"] = request_id
    case.signed["request"]["order_id"] = queue.order_id_for(case.request["tenant_scope"], request_id)
    case.grant["scope"]["order_ids"] = [request_id]
    case.resign()
    with pytest.raises(QueueError, match="^CONFLICT:"):
        case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request)
    assert path.read_bytes() == baseline


@pytest.mark.parametrize("after_link", [False, True])
def test_signed_parked_queue_recovers_interrupted_publication(native_package, monkeypatch, after_link):
    import errno
    import os

    from forge_factory.afo.queue import QueueError

    case = native_package
    real_link = os.link
    order = case.signed["request"]["order_id"]
    before = case.root / "conductor/private-prepared.sqlite3"

    def interrupt(source, dest, *args, **kwargs):
        if dest != "private-prepared.sqlite3":
            return real_link(source, dest, *args, **kwargs)
        if after_link:
            real_link(source, dest, *args, **kwargs)
        raise OSError(errno.EIO, "simulated publication interruption")

    with monkeypatch.context() as scoped:
        scoped.setattr(os, "link", interrupt)
        with pytest.raises(QueueError, match="^PRIVATE_QUEUE_UNAVAILABLE$"):
            case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request)
    assert before.exists() is after_link
    assert case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request) == (order, not after_link)
    assert before.stat().st_nlink == 1
    assert not (before.parent / ".private-prepared.sqlite3.pending").exists()


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_private_queue_refuses_orphan_sidecar(native_package, suffix):
    from forge_factory.afo.durable import Refused

    case = native_package
    directory = case.root / "conductor"
    directory.mkdir(mode=0o700)
    orphan = directory / ("private-prepared.sqlite3" + suffix)
    orphan.write_bytes(b"fixture")
    with pytest.raises(Refused, match="^PRIVATE_QUEUE_CUSTODY_CHANGED:"):
        case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request)
    assert orphan.read_bytes() == b"fixture"
    assert not (directory / "private-prepared.sqlite3").exists()


@pytest.mark.parametrize("phase", ["enrollment", "publication"])
def test_private_queue_expiry_never_publishes(native_package, monkeypatch, phase):
    import os
    from datetime import UTC, datetime, timedelta

    from forge_factory.afo.durable import Refused

    case = native_package
    real_submit = queue.Store._submit_in
    real_publish = case.verifier._ParkedIntake._publish
    real_sync = os.fsync

    class ExpiredClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (case.now + timedelta(minutes=3)).astimezone(tz or UTC)

    def expire(*args, **kwargs):
        result = real_submit(*args, **kwargs)
        monkeypatch.setattr(case.verifier, "datetime", ExpiredClock)
        return result

    def expire_during_publication(owner, marker):
        def delayed_sync(fd):
            real_sync(fd)
            if fd == owner.root_fd:
                monkeypatch.setattr(case.verifier, "datetime", ExpiredClock)

        with monkeypatch.context() as scoped:
            scoped.setattr(os, "fsync", delayed_sync)
            return real_publish(owner, marker)

    if phase == "enrollment":
        monkeypatch.setattr(queue.Store, "_submit_in", expire)
    else:
        monkeypatch.setattr(case.verifier._ParkedIntake, "_publish", expire_during_publication)
    with pytest.raises(Refused, match="^PRIVATE_PREPARED_EXPIRED:"):
        case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request)
    assert not (case.root / "conductor/private-prepared.sqlite3").exists()
    assert (case.verifier._QUEUE_ATTR in os.listxattr(case.root)) is (phase == "publication")


@pytest.mark.parametrize("damage", [
    "copied_database", "lost_database", "missing_guard", "missing_migration", "duplicate_migration", "writer_busy",
])
def test_private_queue_refuses_damaged_custody_and_busy_writer(native_package, damage):
    import shutil
    import sqlite3
    from contextlib import closing, nullcontext

    from forge_factory.afo.durable import Refused
    from forge_factory.afo.queue import QueueError

    case = native_package
    case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request)
    path = case.root / "conductor/private-prepared.sqlite3"
    if damage == "copied_database":
        replacement = path.with_suffix(".copy")
        shutil.copyfile(path, replacement)
        replacement.replace(path)
    elif damage == "lost_database":
        path.rename(path.with_suffix(".held"))
    elif damage == "missing_guard":
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DROP TRIGGER afo_private_outbox_parked")
    elif damage == "missing_migration":
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM afo_schema_version WHERE version=1")
    elif damage == "duplicate_migration":
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO afo_schema_version SELECT * FROM afo_schema_version WHERE version=1")
    saved = path.read_bytes() if path.exists() else None
    with closing(sqlite3.connect(path)) if damage == "writer_busy" else nullcontext() as blocker:
        if blocker is not None:
            blocker.execute("BEGIN IMMEDIATE")
            failure, code = QueueError, "PRIVATE_QUEUE_BUSY"
        else:
            failure, code = Refused, "PRIVATE_QUEUE_CUSTODY_CHANGED"
        with pytest.raises(failure, match=rf"^{code}"):
            case.verifier.submit_prepared_launch(case.root, REPO_ROOT, case.request)
    assert (path.read_bytes() if path.exists() else None) == saved


def test_native_intake_refuses_operations_contention(native_package):
    from forge_factory.afo.durable import Refused

    case = native_package
    with case.intent.lock(), pytest.raises(Refused, match="OPERATIONS_INTENT_BUSY"):
        case.verifier.validate_prepared_launch(case.root, REPO_ROOT, case.request)


@pytest.mark.parametrize("mutation", ["revocation-appeared", "directory-replaced", "changed-worker-expiry",
                                     "expired-during-validation", "clock-rollback"])
def test_native_intake_rechecks_authoritative_state_after_slow_checks(native_package, monkeypatch, mutation):
    import shutil
    from datetime import UTC, datetime, timedelta

    from forge_factory.afo.durable import Refused, canonical

    case = native_package
    real_checkout = case.verifier._checkout
    calls = 0

    class ExpiredClock(datetime):
        @classmethod
        def now(cls, tz=None):
            shift = timedelta(minutes=3) if mutation == "expired-during-validation" else -timedelta(seconds=6)
            return (case.now + shift).astimezone(tz or UTC)

    def checkout(source, expected_commit):
        nonlocal calls
        real_checkout(source, expected_commit)
        calls += 1
        if calls == 2:
            if mutation == "revocation-appeared":
                (case.product / "revoked.txt").write_text(case.grant["authorization_id"] + "\n")
            elif mutation == "directory-replaced":
                original = case.authority.with_name("old-authority")
                case.authority.rename(original)
                shutil.copytree(original, case.authority)
            elif mutation == "changed-worker-expiry":
                case.worker_manifest["expires_epoch_ms"] -= 1
                case.worker_path.write_bytes(canonical(case.worker_manifest))
            else:
                monkeypatch.setattr(case.verifier, "datetime", ExpiredClock)

    monkeypatch.setattr(case.verifier, "_checkout", checkout)
    expected = {"revocation-appeared": "PRIVATE_PREPARED_AUTHORITY_CHANGED", "directory-replaced": "PRIVATE_PREPARED_AUTHORITY_CHANGED",
                "changed-worker-expiry": "PRIVATE_PREPARED_AUTHORITY_CHANGED",
                "expired-during-validation": "PRIVATE_PREPARED_EXPIRED", "clock-rollback": "PRIVATE_PREPARED_EXPIRED"}
    with pytest.raises(Refused, match=expected[mutation]):
        case.verifier.validate_prepared_launch(case.root, REPO_ROOT, case.request)
    assert calls == 2


@pytest.mark.parametrize("change", ["tracked", "untracked"])
def test_checkout_refuses_present_changes_at_the_exact_commit(tmp_path, monkeypatch, change):
    import subprocess
    import sys

    from forge_factory import workorder
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.durable import Refused

    repo = tmp_path / "candidate"
    repo.mkdir()
    tracked = repo / "tracked"
    tracked.write_text("clean revision\n")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "add", "tracked"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
                   cwd=repo, check=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    monkeypatch.setattr(prepared, "REPO_ROOT", repo)
    monkeypatch.setattr(workorder, "REPO_ROOT", repo)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setattr(sys, "pycache_prefix", str(tmp_path / "bytecode"))
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    monkeypatch.setenv("PYTHONPATH", str(repo / "factory/python"))
    (tracked if change == "tracked" else repo / "untracked").write_text("checkout changed at the same commit\n")
    with pytest.raises(Refused, match="PRIVATE_PREPARED_INPUT_CHANGED"):
        prepared._checkout(repo, commit)


@pytest.mark.parametrize("through,private,expected", [
    ("handoff", False, "d80e257b708639dbbc1ab02eb0f18faf3fdb66293383a50854fbd5d6ae46c681"),
    ("intake", True, "90f1398c082d57d3030373439f278d79a9f2de1f4beb3da97affa49a60d0d450"),
    ("handoff", True, "0be8cd8b9329ae895011bfca0021fe16c7af305b11e82d6b08fc72f79261ad7b"),
])
def test_active_stage_argv_preserves_original_graph_bytes(through, private, expected):
    import hashlib
    from pathlib import Path
    from forge_factory.lrtx import swe3_order

    context = {"python": "/fixture/python", "variables": {"PYTHONPATH": "/fixture/repo/factory/python",
               "FORGE_REPO_ROOT": "/fixture/repo", "FORGE_LRTX_PROFILE": "fixture", "FORGE_LRTX_GATEWAY_URL": "http://127.0.0.1:1"}}
    graph, _ = swe3_order.graph(Path("/fixture/detail"), "fixture", through=through, render_context=context, private_preflight=private)
    assert hashlib.sha256(graph.encode()).hexdigest() == expected
    assert swe3_order.stage_argv("/fixture/detail", "intake", render_context=context, private_preflight=True) == [
        "/fixture/python", "-Bm", "forge_factory.lrtx.swe3_phase", "/fixture/detail", "intake", "--private-preflight"]


def test_active_stage_owner_projection_requires_exact_types_and_running_original(monkeypatch):
    from dataclasses import replace
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.durable import Refused, digest
    from forge_factory.fabro.private_observation import ObservedRun, ObservedScriptStage, ObservedStageProcess, StageProcess
    from forge_factory.reliability import recovery

    calls = []
    monkeypatch.setattr(recovery, "_check_private_observation", lambda binding, run: calls.append((binding, run)))
    process = StageProcess(10, "boot", "20", 30, "pid:[1]", "net:[1]", (1, 2), (1, 3), SHA)
    run = ObservedRun(object(), "run-original", "running", "/fixture/workspace", (), SHA, 1.0, 1.0)
    projection = {"run_id": run.run_id, "node_id": "intake", "stage_id": "intake@1", "stage_sequence": 8,
                  "command_sequence": 9, "last_sequence": 9, "stage_event_sha256": SHA, "command_event_sha256": SHA}
    active = ObservedStageProcess(ObservedScriptStage(run, projection), process, SHA)
    record = {"run_id": run.run_id, "expires_epoch_ms": 12345}
    binding = object()
    body = prepared._active_stage_observation_body(binding, active, record, process)
    assert body["stage_adoption_sha256"] == digest(record) and body["projection"] == projection
    assert body["process"]["pid"] == process.pid and body["ancestry_sha256"] == SHA
    assert calls == [(binding, run)]
    bad = [replace(active, process=replace(process, pid=11)), replace(active, ancestry_sha256="bad"),
           replace(active, stage=replace(active.stage, run=replace(run, native_state="succeeded"))),
           replace(active, stage=replace(active.stage, projection={**projection, "command_sequence": True})),
           replace(active, stage=replace(active.stage, projection={**projection, "stage_id": "intake@2"})),
           replace(active, stage=replace(active.stage, projection={**projection, "unknown": 1}))]
    for value in bad:
        with pytest.raises(Refused, match="PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"):
            prepared._active_stage_observation_body(binding, value, record, process)


def test_active_stage_owner_invalid_flag_or_pin_refused_before_any_owner_access(monkeypatch):
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.durable import Refused
    from forge_factory.fabro.private_observation import StageProcess

    monkeypatch.setattr(prepared, "_prepared_worker_authority", lambda *a, **k: pytest.fail("entered owner authority"))
    process = StageProcess(10, "boot", "20", 30, "pid:[1]", "net:[1]", (1, 2), (1, 3), SHA)
    variants = [{"active_stage_process": process}, {"active_stage_process": object(), "adopt": True, "project_stage_adoption": True},
                {"active_stage_process": process, "adopt": True, "project_stage_adoption": True, "retain_stage_adoption": True}]
    for options in variants:
        with pytest.raises(Refused, match=prepared.ADOPTION_HELD):
            prepared._confirm_prepared_native(None, None, None, None, **options)


def test_active_stage_malformed_exact_nested_run_refuses_before_digest():
    from types import SimpleNamespace
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.durable import Refused
    from forge_factory.fabro.private_observation import ExpectedRun, ObservedRun, ObservedScriptStage, ObservedStageProcess, StageProcess

    instance = object()
    expected = ExpectedRun("order", "attempt", "job", "nonce", "/fixture/workspace", SHA)
    binding = SimpleNamespace(instance=instance, expected=expected)
    pin = StageProcess(10, "boot", "20", 30, "pid:[1]", "net:[1]", (1, 2), (1, 3), SHA)
    malformed = ObservedRun(instance, "run-original", "running", expected.workspace, None, SHA, 1.0, 1.0)
    active = ObservedStageProcess(ObservedScriptStage(malformed, {}), pin, SHA)
    with pytest.raises(Refused, match="PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"):
        prepared._active_stage_observation_body(binding, active, {"run_id": "run-original"}, pin)


def test_active_stage_final_c4_directory_name_is_rechecked_after_exact_leaf_read(tmp_path, monkeypatch):
    import os
    from forge_factory.afo import private_prepared_launch as prepared, product_job
    from forge_factory.afo.durable import Refused

    workspace = tmp_path / "workspace"
    run_path = workspace / ".forge-run"
    run_path.mkdir(parents=True, mode=0o700)
    workspace.chmod(0o700)
    tmp_path.chmod(0o700)
    record = {"schema": "forge-c/private-stage-adoption/1", "fixture": "existing adoption"}
    snapshot = prepared._Snapshot(tmp_path)
    with snapshot.directory(run_path) as run:
        product_job.retain_private_stage_adoption(run, record, authorize=lambda: None)
        revision = product_job.private_stage_adoption_revision(run, record)
        fd = os.open(product_job._STAGE_ADOPTION, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=run)
        try:
            prepared._verify_active_stage_adoption(snapshot, workspace, run, fd, revision, record)
            original = product_job.private_stage_adoption_revision
            def move_after_read(directory, record):
                verified = original(directory, record)
                run_path.rename(workspace / ".detached")
                run_path.mkdir(mode=0o700)
                return verified
            monkeypatch.setattr(product_job, "private_stage_adoption_revision", move_after_read)
            with pytest.raises(Refused, match=product_job._STAGE_ADOPTION_REFUSED):
                prepared._verify_active_stage_adoption(snapshot, workspace, run, fd, revision, record)
        finally:
            os.close(fd)


@pytest.mark.parametrize("change", ["revision", "replacement", "pending"])
def test_active_stage_final_c4_leaf_is_rechecked_after_retained_read(tmp_path, monkeypatch, change):
    import os
    from forge_factory.afo import private_prepared_launch as prepared, product_job
    from forge_factory.afo.durable import Refused

    workspace = tmp_path / "workspace"
    run_path = workspace / ".forge-run"
    run_path.mkdir(parents=True, mode=0o700)
    workspace.chmod(0o700)
    tmp_path.chmod(0o700)
    record = {"schema": "forge-c/private-stage-adoption/1", "fixture": "existing adoption"}
    snapshot = prepared._Snapshot(tmp_path)
    with snapshot.directory(run_path) as run:
        product_job.retain_private_stage_adoption(run, record, authorize=lambda: None)
        revision = product_job.private_stage_adoption_revision(run, record)
        fd = os.open(product_job._STAGE_ADOPTION, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=run)
        try:
            prepared._verify_active_stage_adoption(snapshot, workspace, run, fd, revision, record)
            original = os.pread
            path = run_path / product_job._STAGE_ADOPTION

            def change_after_read(descriptor, size, offset):
                raw = original(descriptor, size, offset)
                if descriptor == fd:
                    if change == "revision":
                        info = path.stat()
                        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
                    elif change == "replacement":
                        replacement = run_path / "replacement"
                        replacement.write_bytes(raw)
                        replacement.chmod(0o600)
                        replacement.replace(path)
                    else:
                        (run_path / product_job._STAGE_ADOPTION_PENDING).touch(mode=0o600)
                return raw

            monkeypatch.setattr(os, "pread", change_after_read)
            with pytest.raises(Refused, match=product_job._STAGE_ADOPTION_REFUSED):
                prepared._verify_active_stage_adoption(snapshot, workspace, run, fd, revision, record)
        finally:
            os.close(fd)
