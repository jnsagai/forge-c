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
    denied_socket = socket.socket()
    denied_socket.bind(("127.0.0.1", 0))
    denied_socket.listen()
    denied_socket.setblocking(False)
    fabro_socket = socket.socket()
    fabro_socket.bind(("127.0.0.1", 0))
    fabro_socket.listen()
    fabro_socket.setblocking(False)
    denied = f"http://127.0.0.1:{denied_socket.getsockname()[1]}"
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
        key = tmp_path / "fixture-owner-key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
        (product / "allowed-signers").write_bytes(b"fixture " + key.with_suffix(".pub").read_bytes())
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
            authz.sign(grant_path, key)

        resign()
        yield SimpleNamespace(root=root, worker=worker, authority=authority, product=product, intent=intent, lock=lock,
                              signed=signed, request=request, grant=grant, policy=raw_policy, resign=resign, launch=launch,
                              order=order, detail=detail, native_files=native_files, worker_manifest=worker_manifest,
                              worker_path=worker_path, verifier=prepared, signers=product / "allowed-signers", now=now)
        for endpoint in (denied_socket, fabro_socket):
            with pytest.raises(BlockingIOError):
                endpoint.accept()
    finally:
        os.umask(umask)
        denied_socket.close()
        fabro_socket.close()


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
