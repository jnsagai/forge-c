"""Model-free signed Line integration using an ephemeral fixture owner and real queue."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import time

import pytest
import yaml

from forge_factory.afo import (
    authz, line_campaign, line_orders, line_recovery, line_recovery_control,
    line_recovery_coordination, line_recovery_product, line_recovery_worker, operations, policy, product_job,
)
from forge_factory.afo.durable import Refused, digest, immutable_json
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.afo.queue import Store, order_id_for
from forge_factory.common import REPO_ROOT, canonical_json, sha256_bytes
from test_grouped_native_source import prepared  # noqa: F401
from test_swe3_cpu_qualification import runtime


def test_signed_grouped_order_admission_uses_existing_line_and_mission(prepared, tmp_path, monkeypatch):
    cfg, source_spec, workspace, source_control = prepared
    wo = source_spec["wo"]
    authority = tmp_path / "fixture-authority"
    authority.mkdir(mode=0o700)
    key = authority / "fixture-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    signers = authority / "allowed-signers"
    signers.write_bytes(b"fixture " + key.with_suffix(".pub").read_bytes())
    monkeypatch.setattr(authz, "AUTH_DIR", authority)
    monkeypatch.setattr(authz, "ALLOWED_SIGNERS", signers)
    monkeypatch.setattr(authz, "REVOKED", authority / "revoked.txt")
    for name, value in line_recovery_worker.config_environment(cfg).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("FORGE_AFO_QUEUE_SCOPE", "line-local")
    monkeypatch.setenv("FORGE_OPERATIONS_INTENT", source_control["operations_intent"])
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_RECORD", raising=False)
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_SHA256", raising=False)
    now = datetime.now(timezone.utc)
    expiry = now + timedelta(minutes=10)

    def signed_grant(ref, policy_sha, signed_ref=None):
        value = {"schema_version": "1.0", "authorization_id": ref, "approver": "fixture",
                 "approval_evidence_ref": "fixture:grouped-model-free",
                 "issued_utc": (now - timedelta(seconds=5)).isoformat(),
                 "expires_utc": expiry.isoformat(), "policy_sha256": policy_sha, "mode": "PILOT",
                 "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
                 "scope": {"order_ids": [wo], "driver_classes": [source_spec["driver_class"]],
                           "models": ["cpu", source_spec["run_model"]], "service_actions": ["line_stack_restart"]},
                 "signature_ref": ref + ".sig", "signed_runbook_ref": signed_ref}
        path = authority / (ref + ".json")
        path.write_bytes(canonical_json(value))
        authz.sign(path, key)
        return path

    afo_ref = "AUTH-GROUPED-CPU-FIXTURE"
    raw = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    raw.update(mode="PILOT", authorization_ref=afo_ref)
    afo_policy = authority / "afo.yaml"
    afo_policy.write_text(yaml.safe_dump(raw))
    monkeypatch.setenv("FORGE_AFO_POLICY", str(afo_policy))
    policy_sha = sha256_bytes(canonical_json(raw))
    compute = authority / "runtime.json"
    runtime_ref = {"path": str(compute), "sha256": immutable_json(compute, runtime(authority).model_dump(mode="json"))}
    control = {**source_control, "schema": line_recovery_control.SCHEMA, "policy_sha256": policy_sha,
               "authorization_ref": afo_ref, "cpu_runtime_ref": runtime_ref, "role_capabilities": {},
               "product_role_trial": None, "mission": {"mission_id": "mission-grouped-fixture", "lineage": "fixture-grouped",
               "limits": {"max_attempts": 2, "max_jobs": 2, "max_requests": 5, "max_tokens": 400000,
                          "max_tools": 10, "max_corrections": 1, "deadline": time.time() + 500}}}
    control_path = authority / "control.json"
    control_ref = {"path": str(control_path), "sha256": immutable_json(control_path, control)}
    afo_grant = signed_grant(afo_ref, policy_sha, "line-recovery-014:" + digest(control))
    eff = policy.load()
    assert eff.mode == "PILOT", eff.issues
    assert line_recovery_control.configuration(control_ref, eff, request={
        "order_id": wo, "driver_class": source_spec["driver_class"], "model": "cpu"}) == control

    line_ref = "AUTH-GROUPED-LINE-FIXTURE"
    line_raw = yaml.safe_load((REPO_ROOT / "config/factory/line-policy.yaml").read_bytes())
    line_raw.update(mode="PILOT", authorization_ref=line_ref)
    line_policy_path = authority / "line.yaml"
    line_policy_path.write_text(yaml.safe_dump(line_raw))
    line_pol = line_orders.load_policy(line_policy_path)
    signed_grant(line_ref, line_pol.sha256)
    line_grant = line_orders.verify_grant(line_pol, now=time.time(), base=authority, allowed_signers=signers)
    assert line_grant.allow, line_grant.code

    campaign_repo = tmp_path / "campaigns"
    campaign_repo.mkdir()
    def git(*args):
        subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", *args],
                       cwd=campaign_repo, check=True, capture_output=True)
    git("init", "-q")
    campaign_path = campaign_repo / "campaign.yaml"
    campaign_path.write_text(yaml.safe_dump({"schema": line_campaign.SCHEMA_ID, "campaign_id": "CMP-GROUPED-FIXTURE",
        "line": "local", "wo_prefix": "WO-F014", "lineages": [{"id": "fixture-grouped", "tag": "FIXTURE",
        "series": "20261218-GS", "example": source_spec["example"], "driver_class": source_spec["driver_class"],
        "factory_revision": source_spec["revision"], "profile": "cpu", "purpose": "ASPICE_ONLY",
        "run_model": source_spec["run_model"], "phases": ["SWE.3"],
        "start": {"resume_from": source_spec["resume_from"], "at": "SWE.3"}}]}))
    git("add", "campaign.yaml")
    git("commit", "-qm", "approved fixture campaign")
    campaign = line_campaign.parse(campaign_path)
    lineage = campaign.lineages[0]
    spec = line_orders.placed_spec(line_orders.phase_order(
        lineage, "SWE.3", "START", wo=wo, resume_from=source_spec["resume_from"], provided_from=None,
        durable_control=control_ref), campaign, line_grant)
    spec["digest"] = line_orders._digest(spec)
    envelope = line_orders.envelope_for(spec, lineage, campaign, line_grant, time.time(), spec["digest"], line_id="local")
    intent = operations.Intent().set("RUNNING", actor="fixture", reason="model-free qualification", initialize=True)
    store = Store(cfg.stack_root / "state/supervisor/line-queue.sqlite3")
    oid, created = store.submit(envelope, repo=campaign_repo, max_queued=1)
    assert created and oid == order_id_for("line-local", wo)
    epoch = store.acquire_lease("line:local", "fixture", 600)
    aid = store.admit(oid, epoch=epoch, scope="line:local", policy_sha256=policy_sha,
                      authorization_id=line_ref, max_concurrent=1)
    spec_path = line_orders.supervisor_dir() / "line-orders" / (wo + ".json")
    spec_ref = {"path": str(spec_path), "sha256": immutable_json(spec_path, spec)}
    origin = {"campaign_path": str(campaign_path), "policy_path": str(line_policy_path),
              "auth_base": str(authority), "allowed_signers": str(signers)}
    worker = {"schema": line_recovery_coordination.REQUEST_SCHEMA, "mode": "PRODUCT", "order_id": oid,
              "attempt_id": aid, "control_ref": control_ref, "spec_ref": spec_ref, "line_origin": origin}
    cmd = store.commands("PENDING")[0]
    line_recovery_coordination._bind_command(store, cmd["command_id"], worker)
    cmd = line_recovery_coordination.command(store, cmd["command_id"])

    with pytest.raises(line_recovery.BindingRefused, match="MODEL_PROFILE"):
        line_recovery.context(store, oid, aid, workspace, origin)
    manifest = line_recovery_product.manifest(store, cmd, worker, spec, eff, cfg=cfg)
    assert manifest["grouped_source_ref"] == source_control["grouped_source_ref"]
    manifest["operations_epoch"] = intent["epoch"]
    attempt = store.attempts(oid)[0]
    job = product_job.prepare(store, store.order(oid), attempt, "fixture-native-nonce", manifest, eff, work_order=wo)
    assert job["order_id"] == oid and job["workspace"] == str(workspace)
    assert job["grouped_source_ref"] == control["grouped_source_ref"]
    assert line_recovery_product.registered(store, job["job_id"]) == job
    assert MissionLedger(store).snapshot(control["mission"]["mission_id"])["attempts"] == 1
    assert Executions(store).get(job["job_id"])["native_run_ids"] == []
    bound, source = line_recovery.grouped_context(store, job, control, cfg=cfg)
    assert bound["work_order"] == wo and source["workspace"] == str(workspace)
    assert not (workspace / ".forge-run/durable-binding.json").exists()

    # Revocation of the fixture key's actual policy grant must refuse subsequent authorization.
    (authority / "revoked.txt").write_text(afo_ref + "\n")
    assert policy.load().mode == "OBSERVE_ONLY"
    with pytest.raises(Refused):
        line_recovery_control.configuration(control_ref, eff, request={"order_id": wo, "model": "cpu"})
    assert afo_grant.is_file() and not (workspace / ".forge-run/durable-binding.json").exists()
