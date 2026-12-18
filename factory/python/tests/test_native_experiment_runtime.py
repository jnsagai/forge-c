"""Original private Fabro process observation with a deterministic provider fixture."""
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from forge_factory.afo import native_experiment_runtime as native, native_request_provenance as provenance
from forge_factory.afo.durable import Refused, digest
from forge_factory.afo import execution_lifecycle, provider_recovery
from forge_factory.lrtx import stack
from test_fabro_private_observation import lab  # noqa: F401


def test_private_fabro_receipt_and_same_run_identity_from_both_observers(tmp_path, lab, monkeypatch):
    probe, binary = lab
    root = tmp_path / "instance"
    with probe.instance(binary, root, 1) as (process, base, token, storage, _, info):
        storage.chmod(0o700)
        (storage / "server.env").chmod(0o600)
        (root / "fabro").chmod(0o700)
        (root / "run").mkdir(mode=0o700)
        (root / "run").chmod(0o700)
        work = root / "work"
        with httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, trust_env=False) as api:
            _, native_id = probe.marker(api, work)
        namespace = os.readlink("/proc/self/ns/net")
        with pytest.raises(Refused, match="PRIVATE_FABRO_NETWORK_NAMESPACE_CHANGED"):
            native.enroll(root, process, base, storage, binary, info["version"], network_namespace="net:[0]")
        ref = native.enroll(root, process, base, storage, binary, info["version"], network_namespace=namespace)
        original = Path(ref["path"])
        assert original.stat().st_mode & 0o777 == 0o400
        assert original.parent.stat().st_mode & 0o777 == 0o700
        assert native.enroll(root, process, base, storage, binary, info["version"], network_namespace=namespace) == ref
        saved = original.read_bytes()
        original.unlink()
        target = root / "run/foreign-receipt.json"
        target.write_bytes(b"fixture")
        original.symlink_to(target)
        with pytest.raises(Refused, match=native.CODE):
            native.enroll(root, process, base, storage, binary, info["version"], network_namespace=namespace)
        assert target.read_bytes() == b"fixture"
        original.unlink()
        original.write_bytes(b"x" * (native.LIMIT + 1))
        original.chmod(0o400)
        with pytest.raises(Refused, match=native.CODE):
            native.enroll(root, process, base, storage, binary, info["version"], network_namespace=namespace)
        original.unlink()
        original.write_bytes(saved)
        original.chmod(0o400)
        labels = probe.LABELS
        manifest = {"path": "afo/qualification-manifests/" + "a" * 64 + ".json", "sha256": "a" * 64}
        job = {"job_id": labels["afo_agent"], "nonce": labels["afo_nonce"], "attempt_id": labels["afo_attempt"],
               "mission_id": "mission-fixture", "operations_epoch": 1, "profile": "cpu",
               "profile_sha256": "b" * 64, "native_experiment_ref": manifest, "workspace": str(work)}
        execution = {"job_id": job["job_id"], "launch_nonce": job["nonce"], "mission_id": job["mission_id"],
                     "lease_epoch": 3, "admission_state": "NATIVE_ACCEPTED", "identity_state": "CONFIRMED",
                     "authorization_state": "VALID", "resource_lease": "HELD", "task_outcome": "ACTIVE",
                     "native_run_ids": [native_id]}
        provider = {"profile": "cpu", "profile_sha256": job["profile_sha256"], "fixture_serving": "original"}
        services = {"schema": "forge-c/lrtx-services/1", "root": str(root), "profile": "cpu",
                    "profile_sha256": job["profile_sha256"], "native_experiment_ref": manifest,
                    "startup_binding": {**{key: job[key] for key in ("job_id", "nonce", "mission_id", "operations_epoch")},
                                        "lease_epoch": execution["lease_epoch"]},
                    "fabro_instance_ref": ref, "health": {"fabro": True}, "netns": namespace,
                    "ports": {"fabro": int(base.rsplit(":", 1)[1])}, "serving_instance": provider,
                    "processes": {"fabro": {"pid": process.pid, "identity": stack.process_identity(process.pid)}}}
        stack._save_services(root, services)
        monkeypatch.setenv("FORGE_DATA_ROOT", str(root))
        monkeypatch.delenv("FORGE_FABRO_TOKEN", raising=False)
        assert native.bind_submission(job, execution) == ref
        job["native_fabro_instance_ref"] = ref
        monkeypatch.setattr(execution_lifecycle, "Executions", lambda _: SimpleNamespace(get=lambda _: execution))
        monkeypatch.setattr(stack, "settings", lambda _: {"root": root})
        monkeypatch.setattr(stack, "serving_instance", lambda _: provider)
        monkeypatch.setattr(provider_recovery, "current_instance", lambda: provider)

        sender = native.observe_identity(None, job, root, provenance.SENDER)
        receiver = native.observe_identity(None, job, root, provenance.GATEWAY)
        token_path = storage / "server.env"
        saved_token = token_path.read_bytes()
        try:
            token_path.write_bytes(saved_token + b"FABRO_DEV_TOKEN=fixture-duplicate\n")
            with pytest.raises(Refused, match=native.RUN_INVALID):
                native.observe_identity(None, job, root, provenance.GATEWAY)
        finally:
            token_path.write_bytes(saved_token)
        assert sender == receiver and receiver["native_run_id"] == native_id
        from forge_factory.fabro.client import FabroClient
        with FabroClient(base, token=token, trust_env=False) as client:
            assert sender["native_instance_sha256"] == digest({
                "fabro_instance": ref["sha256"], "serving_instance": digest(provider),
                "observation_identity": client.observation_identity})
        with pytest.raises(Refused, match="PRIVATE_FABRO_RUN_MISMATCH"):
            native.observe_identity(None, {**job, "workspace": str(root / "other")}, root, provenance.GATEWAY)
        execution["native_run_ids"] = [native_id, "foreign"]
        with pytest.raises(Refused, match=native.RUN_INVALID):
            native.observe_identity(None, job, root, provenance.SENDER)
        execution["native_run_ids"] = [native_id]
        monkeypatch.setattr(provider_recovery, "current_instance", lambda: {**provider, "fixture_serving": "replacement"})
        with pytest.raises(Refused, match=native.CODE):
            native.observe_identity(None, job, root, provenance.GATEWAY)
        monkeypatch.setattr(provider_recovery, "current_instance", lambda: provider)
        changed = deepcopy(services)
        changed["fabro_instance_ref"]["sha256"] = "0" * 64
        stack._save_services(root, changed)
        with pytest.raises(Refused, match=native.CODE):
            native.observe_identity(None, job, root, provenance.GATEWAY)
        stack._save_services(root, services)
        assert native.service_instance(root, job, execution, live=True)[2] == ref
    # The sealed original record cannot establish a live original process after
    # that disposable Fabro process has terminated.
    with pytest.raises(Refused, match="PRIVATE_FABRO_PROCESS_UNAVAILABLE|PRIVATE_FABRO_INSTANCE_CHANGED"):
        native.service_instance(root, job, execution, live=True)
    with pytest.raises(Refused, match=native.RUN_INVALID):
        native.observe_identity(None, job, root, provenance.GATEWAY)
