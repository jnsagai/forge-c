"""Model-free signed Line integration using an ephemeral fixture owner and real queue."""
from copy import deepcopy
import json
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import secrets
import subprocess
import time

import pytest
import yaml

from forge_factory.afo import (
    authz, line_campaign, line_orders, line_recovery, line_recovery_control,
    line_recovery_coordination, line_recovery_product, line_recovery_worker, operations, policy, product_job,
    native_experiment_manifest as native,
)
from forge_factory.afo.durable import Refused, digest, immutable_json
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.afo.queue import Store, order_id_for
from forge_factory.common import REPO_ROOT, canonical_json, sha256_bytes
from test_grouped_native_source import prepared  # noqa: F401
from test_swe3_cpu_qualification import runtime
from test_native_experiment_manifest import consensus, fixture_document, prepare_candidate, private_dir, write_manifest
from forge_factory.afo.private_prepared_launch import _Snapshot
from forge_factory.lrtx.swe3_handoff import accepted_architecture


@pytest.mark.parametrize("experiment", [False, True])
def test_signed_grouped_order_admission_uses_existing_line_and_mission(prepared, tmp_path, monkeypatch, request, experiment):
    cfg, source_spec, workspace, source_control = prepared
    wo = source_spec["wo"]
    root = cfg.stack_root
    document = fixture_document(root) if experiment else None
    if experiment:
        # C2a.3a: the rework mode reserves about 56 model-free requests over 10-20 minutes.
        window = datetime.now(timezone.utc) + timedelta(minutes=40)
        document["expires_utc"] = window.isoformat()
        for fixture_case in document["cases"]:
            for fixture_arm in fixture_case["arms"].values():
                fixture_arm["mission"]["limits"].update(max_requests=128,
                                                        deadline=(window - timedelta(seconds=30)).timestamp())
        case = document["cases"][0]
        arm = case["arms"]["baseline"]
        arm.update(work_order=wo, grouped_source_ref=source_control["grouped_source_ref"])
        case["upstream_order"] = source_spec["resume_from"]
        snapshot = _Snapshot(root)
        handoff = accepted_architecture(root / "inputs" / source_spec["resume_from"] / "architecture", read_bytes=snapshot.read_archive)
        snapshot.recheck()
        case.update(input_receipt=handoff["receipt_sha256"], swe1_source_sha256=digest(handoff["source"]))
        oracle = private_dir(root, "state/lrtx/qualification-audits") / "fixture-oracle.json"
        case["oracle_ref"] = {"path": str(oracle), "sha256": immutable_json(oracle, {"fixture": "independent case"})}
        document["paired_inputs_sha256"] = native.paired_inputs(document)
        document["consensus_ref"], document["proposal_sha256"], document["evidence_sha256"], _ = consensus(root, tmp_path)
        from forge_factory.afo.grouped_native_source import verify
        document["acceptance_policy_sha256"] = digest(verify(cfg, source_spec, source_control)["quality"])
        for role in native.ROLES:
            skill = REPO_ROOT / ".fabro/skills" / ("swe3-" + role) / "SKILL.md"
            document["roles"][role]["skill_sha256"] = sha256_bytes(skill.read_bytes())
        prepare_candidate(cfg, source_spec, source_control, document, monkeypatch, request)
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
    # C2a.3a: the signed rework mode (24 single-mutation cases) needs a longer fixture window.
    expiry = now + timedelta(minutes=45)

    def signed_grant(ref, policy_sha, signed_ref=None):
        value = {"schema_version": "1.0", "authorization_id": ref, "approver": "fixture",
                 "approval_evidence_ref": "fixture:grouped-model-free",
                 "issued_utc": (now - timedelta(seconds=5)).isoformat(),
                 "expires_utc": expiry.isoformat(), "policy_sha256": policy_sha, "mode": "PILOT",
                 "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
                 "scope": {"order_ids": [wo], "driver_classes": [source_spec["driver_class"]],
                           "models": ["cpu", *([document["roles"][role]["model"] for role in native.ROLES]
                                                if experiment else [source_spec["run_model"]])],
                           "service_actions": ["line_stack_restart"]},
                 "signature_ref": ref + ".sig", "signed_runbook_ref": signed_ref}
        path = authority / (ref + ".json")
        path.write_bytes(canonical_json(value))
        authz.sign(path, key)
        return path

    afo_ref = arm["line_control_authorization_id"] if experiment else "AUTH-GROUPED-CPU-FIXTURE"
    line_ref = arm["line_policy_authorization_id"] if experiment else "AUTH-GROUPED-LINE-FIXTURE"
    raw = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    raw.update(mode="PILOT", authorization_ref=afo_ref)
    afo_policy = authority / "afo.yaml"
    afo_policy.write_text(yaml.safe_dump(raw))
    monkeypatch.setenv("FORGE_AFO_POLICY", str(afo_policy))
    policy_sha = sha256_bytes(canonical_json(raw))
    compute = (private_dir(root, "run") / "compute-runtime.json") if experiment else authority / "runtime.json"
    runtime_ref = {"path": str(compute), "sha256": immutable_json(compute, runtime(compute.parent).model_dump(mode="json"))}
    if experiment:
        arm["policy_sha256"] = policy_sha
        for row in document["cases"]:
            for item in row["arms"].values():
                item["cpu_runtime_ref"] = runtime_ref
        from forge_factory.lrtx.profile import load as load_profile
        selected = load_profile("cpu")
        for role in native.ROLES:
            alias = document["roles"][role]["model"]
            model = selected["models"]["allowed"][alias]
            trial_authority = "AUTH-GROUPED-ROLE-" + role
            identity = {"role": "swe3-" + role, "model_digest": model["digest"], "precision": model["quantization"],
                        "reasoning": "none", "schema_mode": "json_schema", "adapter_revision": source_spec["revision"],
                        "context_tokens": min(document["roles"][role]["context_tokens"], 32768),
                        "sampling": {"temperature": 0}, "task_class": "PRODUCT_ROLE_EXPERIMENT"}
            reasoning = selected.get("gateway", {}).get("reasoning", {}).get(alias, {})
            effort = reasoning.get("role_efforts", {}).get(identity["role"], reasoning.get("effort", "none"))
            structured_identity = {**identity, "reasoning": effort, "sampling": {"temperature": None}}
            trial = {"schema": "forge-c/product-role-trial/1", "qualification_only": True,
                     "order_ids": [order_id_for("line-local", wo)], "source_revision": source_spec["revision"],
                     "profile": "cpu", "model": alias, "deadline_epoch": arm["mission"]["limits"]["deadline"],
                     "roles": {identity["role"]: [identity, structured_identity]}, "authorization_ref": trial_authority}
            trial_sha = digest(trial)
            rel = f"afo/product-role-trials/{trial_sha}.json"
            trial_path = private_dir(root, "state/afo/product-role-trials") / (trial_sha + ".json")
            assert immutable_json(trial_path, trial) == trial_sha
            arm["role_trials"][role] = {"path": rel, "sha256": trial_sha}
            signed_grant(trial_authority, policy_sha, "qualification-product-014:" + trial_sha)
        native_ref = write_manifest(root, document)
        signed_grant(arm["manifest_authorization_id"], policy_sha, "sha256:" + digest(document))
    control = {**source_control, "schema": line_recovery_control.SCHEMA, "policy_sha256": policy_sha,
               "authorization_ref": afo_ref, "cpu_runtime_ref": runtime_ref, "role_capabilities": {},
               "product_role_trial": None, "mission": {"mission_id": "mission-grouped-fixture", "lineage": "fixture-grouped",
               "limits": {"max_attempts": 2, "max_jobs": 2, "max_requests": 5, "max_tokens": 400000,
                          "max_tools": 10, "max_corrections": 1, "deadline": time.time() + 500}}}
    if experiment:
        control.update(native_experiment_ref=native_ref, mission=arm["mission"],
                       product_role_trials={document["roles"][role]["model"]: arm["role_trials"][role] for role in native.ROLES})
    control_path = authority / "control.json"
    control_ref = {"path": str(control_path), "sha256": immutable_json(control_path, control)}
    afo_grant = signed_grant(afo_ref, policy_sha, "line-recovery-014:" + digest(control))
    eff = policy.load()
    assert eff.mode == "PILOT", eff.issues
    assert line_recovery_control.configuration(control_ref, eff, request={
        "order_id": wo, "driver_class": source_spec["driver_class"], "model": "cpu"}) == control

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
    aid = store.admit(oid, epoch=epoch, scope="line:local", policy_sha256=line_pol.sha256,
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
    if experiment:
        with pytest.raises(Refused, match="LINE_NATIVE_EXPERIMENT_ORDER_CHANGED"):
            line_recovery_product.manifest(store, cmd, worker, {**spec, "authorization_id": "AUTH-FOREIGN-LINE"}, eff, cfg=cfg)
        with pytest.raises(Refused, match=native.ARM):
            line_recovery_control.configuration(control_ref, eff, request={
                "order_id": "WO-FOREIGN", "driver_class": source_spec["driver_class"], "model": "cpu"})
    manifest = line_recovery_product.manifest(store, cmd, worker, spec, eff, cfg=cfg)
    assert manifest["grouped_source_ref"] == source_control["grouped_source_ref"]
    manifest["operations_epoch"] = intent["epoch"]
    attempt = store.attempts(oid)[0]
    nonce = secrets.token_hex(16)
    if experiment:
        assert manifest["native_experiment_ref"] == native_ref
        bad_manifest = {key: value for key, value in manifest.items() if key != "native_experiment_ref"}
        with pytest.raises(Refused, match="LINE_NATIVE_EXPERIMENT_CONTROL_CHANGED"):
            product_job.prepare(store, store.order(oid), attempt, nonce, bad_manifest, eff, work_order=wo)
    job = product_job.prepare(store, store.order(oid), attempt, nonce, manifest, eff, work_order=wo)
    assert job["order_id"] == oid and job["workspace"] == str(workspace)
    assert job["grouped_source_ref"] == control["grouped_source_ref"]
    assert line_recovery_product.registered(store, job["job_id"]) == job
    assert MissionLedger(store).snapshot(control["mission"]["mission_id"])["attempts"] == 1
    assert Executions(store).get(job["job_id"])["native_run_ids"] == []
    bound, source = line_recovery.grouped_context(store, job, control, cfg=cfg)
    assert bound["work_order"] == wo and source["workspace"] == str(workspace)
    if experiment:
        assert bound["native_experiment_ref"] == job["native_experiment_ref"] == native_ref
        assert bound["native_experiment_arm"] == {"case_id": case["case_id"], "repeat": case["repeat"],
                                                  "arm": "baseline", "manifest_sha256": native_ref["sha256"]}
        assert product_job.prepare(store, store.order(oid), attempt, nonce, manifest, eff, work_order=wo) == job
        assert MissionLedger(store).snapshot(control["mission"]["mission_id"])["attempts"] == 1
        binding = {key: job[key] for key in ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")}
        payload = {"schema": line_recovery_product.SCHEMA, "command_id": cmd["command_id"],
                   "job_id": job["job_id"], "nonce": nonce, "binding": binding,
                   "labels": {"afo_agent": job["job_id"], "afo_nonce": nonce, "afo_attempt": aid},
                   "source_revision": source_spec["revision"], "recovery_plan": None,
                   "grouped_source_ref": job["grouped_source_ref"], "native_experiment_ref": native_ref,
                   "order": line_recovery_product._order_for_spec(spec)}
        path = private_dir(root, "state/supervisor/line-product-launches") / "payload-fixture.json"
        path_hash = immutable_json(path, payload)
        decoded = line_recovery_product.payload(path, path_hash)
        assert line_recovery_product._job_for_payload(store, decoded)[0] == job
        altered = deepcopy(decoded)
        altered.pop("native_experiment_ref")
        with pytest.raises(Refused, match="LINE_PRODUCT_REGISTERED_BINDING_CHANGED"):
            line_recovery_product._job_for_payload(store, altered)
        altered = deepcopy(decoded)
        altered["nonce"] = secrets.token_hex(16)
        with pytest.raises(Refused, match="LINE_PRODUCT_REGISTERED_BINDING_CHANGED"):
            line_recovery_product._job_for_payload(store, altered)
        with pytest.raises(Refused, match="LINE_NATIVE_EXPERIMENT_CONTROL_CHANGED"):
            line_recovery_control.require_job_binding({key: value for key, value in job.items()
                                                       if key != "native_experiment_ref"}, control, store=store)
        assert not line_recovery.valid_job({"native_experiment_ref": native_ref}, store)
        assert not line_recovery.valid_job({**job, "native_experiment_ref": {"path": "foreign", "sha256": "0"*64}}, store)
        expected_authority = {"root": root, "line": line_pol.sha256, "afo": policy_sha, "grants": {
            "control": afo_ref, "manifest": arm["manifest_authorization_id"], "line_policy": line_ref,
            **{"role_trial:" + role: "AUTH-GROUPED-ROLE-" + role for role in native.ROLES}}}
        exercise_model_free_runtime(cfg, spec, source, authority, signers, job, binding, payload["labels"],
                                    store, cmd, workspace, monkeypatch, expected_authority=expected_authority)
    assert (workspace / ".forge-run/durable-binding.json").exists() is experiment
    if not experiment:
        from forge_factory.afo import native_experiment_adapter

        ordinary_binding = {key: job[key] for key in ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")}
        product_job.install(workspace, ordinary_binding)
        run_dir = workspace / ".forge-run"
        try:
            # An ordinary bound CPU product is not subject to the additional
            # experimental descriptor ancestry or visit allocation.
            run_dir.chmod(0o755)
            assert native_experiment_adapter.prepare_sender(workspace, "fixture-task", {}, "fixture-request") is None
            assert native_experiment_adapter.prepare_sender(workspace, "fixture-task", {}, "fixture-request",
                                                            origin_ws=workspace) is None
        finally:
            run_dir.chmod(0o700)
            (run_dir / "durable-binding.json").unlink()

    # Revocation of the fixture key's actual policy grant must refuse subsequent authorization.
    (authority / "revoked.txt").write_text(afo_ref + "\n")
    assert policy.load().mode == "OBSERVE_ONLY"
    with pytest.raises(Refused):
        line_recovery_control.configuration(control_ref, eff, request={
            "order_id": wo, "driver_class": source_spec["driver_class"], "model": "cpu"})
    assert afo_grant.is_file() and ((workspace / ".forge-run/durable-binding.json").exists() is experiment)


def exercise_model_free_runtime(cfg, spec, source, authority, signers, job, binding, labels,
                                store, cmd, workspace, monkeypatch, *, expected_authority):
    """Real signed product lifecycle with only external transport/provider effects substituted."""
    # The separately measured Fabro transport is outside this deterministic
    # fixture. No HTTP call can reach a real model or service.
    monkeypatch.setattr(line_recovery_control, "require_native_transport", lambda *args, **kw: None)
    worktree = Path(source["source_worktree"])
    env = {**os.environ, **source["graph_render"]["variables"], **source["toml_render"]["variables"],
           "FORGE_AFO_AUTH_DIR": str(authority), "FORGE_AFO_ALLOWED_SIGNERS": str(signers),
           "PYTHONDONTWRITEBYTECODE": "1"}
    script = """
import io, json, os, sys
from pathlib import Path
from types import SimpleNamespace
import urllib.request
from forge_factory.afo import line_recovery_product as P, line_recovery_control as C, line_recovery as R
from forge_factory.afo import product_job, request_admission, policy
from forge_factory.afo.durable import Refused, canonical, digest
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.line_liveness import ClaimUncertain
from forge_factory.afo.private_prepared_launch import _Snapshot
from forge_factory.afo.queue import Store, PRIVATE_INTAKE_SCOPE
from forge_factory.common import state_dir
from forge_factory.lrtx.profile import load as load_profile, role_models

path, sha, mode = sys.argv[1:]
payload = P.payload(path, sha)
job_id = payload["job_id"]
store = Store(state_dir() / "supervisor/line-queue.sqlite3", must_exist=True)
job = P.registered(store, job_id)
eff = policy.load()
assert eff.mode == "PILOT"
C.require_native_transport = lambda *a, **k: None
# The B2 live Fabro receipt is separately tested with a real private server.
# This B1b fixture deliberately substitutes only that external observation.
from forge_factory.afo import native_experiment_runtime as native_runtime
native_runtime.bind_submission = lambda *a, **k: {"path": "fixture-live-observation", "sha256": "1" * 64}
def health(url, **kwargs):
    assert url.endswith("/health"), "unexpected external HTTP call"
    return io.BytesIO(canonical({"afo_queue_scope": "line-local", "factory_revision": {
        "commit": job["factory_revision"]["commit"], "dirty": False}, "durable_native_header": True}))
urllib.request.urlopen = health
cli = {"example": str(Path(os.environ["FORGE_REPO_ROOT"]) / "examples" / P._job_for_payload(store, payload)[2]["example"]),
       "detach": True, "provider": "ollama", "timeout_scale": 1, "swe3_through": "handoff",
       "intake_only": False, "swe3_pilot_operation": []}
native_id = "01NATIVEFIXTURE"
def refused(action, expected):
    try:
        action()
    except Refused as exc:
        assert exc.code in expected, (exc.code, expected)
    else:
        raise AssertionError("Expected fixture refusal")
def store_job(value):
    with store.tx() as c:
        c.execute("UPDATE afo_product_jobs SET record=? WHERE job_id=?", (canonical(value).decode(), job_id))

if mode == "bind":
    parameters = P.native_parameters(path, sha, payload["order"], native_cli=cli)
    with _Snapshot(state_dir().parent).directory(Path(job["workspace"]) / ".forge-run") as fd:
        product_job.install(Path(job["workspace"]), parameters["durable_binding"], run_directory_fd=fd)
    parameters["before_native_launch"]()
    job = P.registered(store, job_id)
    assert job["native_experiment_ref"] == payload["native_experiment_ref"]
    assert R.valid_job(job, store, runtime=True)
    # This deterministic API fixture supplies the original native labels. No
    # Fabro process or model is actually started.
    observed = product_job.from_native(store, native_id,
        client=SimpleNamespace(get_run=lambda _: {"labels": payload["labels"]}))
    assert observed == {"job_id": job_id, "nonce": job["nonce"]}
    assert Executions(store).get(job_id)["native_run_ids"] == [native_id]
elif mode == "restart":
    # A separate interpreter reopens the original job, scope and mission.
    assert R.valid_job(job, store, runtime=True)
    assert product_job.from_native(store, native_id) == {"job_id": job_id, "nonce": job["nonce"]}
    refused(lambda: product_job.from_native(store, "01FOREIGNFIXTURE",
        client=SimpleNamespace(get_run=lambda _: {"labels": payload["labels"]})),
        {"NATIVE_REQUEST_IDENTITY_UNCONFIRMED"})
    try:
        P.native_parameters(path, sha, payload["order"], native_cli=cli)
    except ClaimUncertain:
        pass
    else:
        raise AssertionError("Original native preparation could be repeated")
    control = C.configuration(job["line_role_authority_ref"], eff,
        request={"order_id": payload["order"]["wo"], "driver_class": "FIXTURE", "model": "cpu"})
    refused(lambda: C.require_job_binding({**job, "operations_epoch": job["operations_epoch"] + 1}, control, store=store),
        {"LINE_NATIVE_EXPERIMENT_OPERATIONS_FENCED"})
    assert not R.valid_job({**job, "nonce": "foreign"}, store, runtime=True)
    assert not R.valid_job({**job, "operations_epoch": job["operations_epoch"] + 1}, store, runtime=True)
    ordinary = {**job, "execution_scope": PRIVATE_INTAKE_SCOPE}
    try:
        store_job(ordinary)
        refused(lambda: product_job.require_model_access(store, job_id), {"PRIVATE_PREPARED_INFERENCE_REFUSED"})
    finally:
        store_job(job)
    for index, (role, alias) in enumerate(role_models(load_profile("cpu")).items(), 1):
        wire = {"model": alias, "messages": [], "temperature": 0, "reasoning_effort": "none",
                "max_tokens": 64, "response_format": {"type": "json_schema"}}
        measurement = {"sha256": digest(wire), "input_tokens": 8, "provider_instance_sha256": digest(None)}
        wire_binding = {"job_id": job_id, "nonce": job["nonce"], "role": "swe3-" + role,
                        "request_id": "structured-request-" + f"{index:032x}"}
        refused(lambda: request_admission.reserve(store, {**wire_binding, "nonce": "foreign"}, wire, eff=eff,
                                                  measurement=measurement), {"GENERATION_NONCE_MISMATCH"})
        try:
            changed = {key: value for key, value in job.items() if key != "native_experiment_ref"}
            store_job(changed)
            refused(lambda: request_admission.reserve(store, wire_binding, wire, eff=eff, measurement=measurement),
                {"REQUEST_NOT_AUTHORIZED"})
        finally:
            store_job(job)
        reserved = request_admission.reserve(store, wire_binding, wire, eff=eff, measurement=measurement)
        assert reserved["state"] == "RESERVED" and reserved["replay"] is False
        try:
            store_job(changed)
            refused(lambda: request_admission.start(store, reserved, wire),
                {"REQUEST_AUTHORITY_CHANGED_BEFORE_PROVIDER_SEND"})
        finally:
            store_job(job)
        assert request_admission.start(store, reserved, wire)["state"] == "SENT"
        # Statically simulated completion. No request is handed to a provider.
        request_admission.reconcile(store, wire_binding["request_id"],
            {"prompt_tokens": 8, "completion_tokens": 2, "prompt_cache_hit_tokens": 0}, completed=True)

    # Real TaskRunner, structured request bytes, registry, both authenticated
    # adapter roles and original ledger. Only the external HTTP/provider and
    # native serving observation are substituted in this deterministic fixture.
    from hashlib import sha256
    from forge_factory.afo import native_experiment_adapter as adapter, native_experiment_visit as visit
    from forge_factory.lrtx import swe3_tasks, swe3_order
    from forge_factory.llm_gateway import sanitize_request
    native_runtime.observe_identity = lambda *a, **k: {
        "native_run_id": native_id, "native_instance_sha256": "e" * 64}
    root = state_dir().parent
    evidence = adapter.evidence_directory(root, job)
    observed = []
    selected_profile = load_profile("cpu")

    def exchange(req, timeout):
        raw = req.data
        original = json.loads(raw)
        wire_binding = original.pop("forge_execution")
        body = sanitize_request(original, role=wire_binding["role"],
                                policy=selected_profile["gateway"]["reasoning"])
        scope = adapter.receive(store, wire_binding, body, raw)
        assert visit.join(evidence, scope)["body_sha256"] == sha256(raw).hexdigest()
        assert adapter.recheck_receiver(store, wire_binding, body, scope)["body_sha256"] == sha256(raw).hexdigest()
        measurement = {"sha256": digest(body), "input_tokens": 8, "provider_instance_sha256": digest(None)}
        reserved = request_admission.reserve(store, wire_binding, body, eff=eff, measurement=measurement)
        assert request_admission.start(store, reserved, body)["state"] == "SENT"
        request_admission.reconcile(store, wire_binding["request_id"],
            {"prompt_tokens": 8, "completion_tokens": 2, "prompt_cache_hit_tokens": 0}, completed=True)
        observed.append(scope)
        return io.BytesIO(canonical({"choices": [{"message": {"content": '{"answer":"fixture"}'},
            "finish_reason": "stop"}], "usage": {"prompt_tokens": 8, "completion_tokens": 2}}))

    urllib.request.urlopen = exchange
    work = Path(job["workspace"])
    detail = work.parent / "detailed-design"
    runner = swe3_tasks.TaskRunner(work, detail, "cpu", swe3_order.load_order(detail)["criteria_sha256"])
    for role in ("author", "inspector"):
        record = runner.perform(role, "native-fixture-" + role, "Return the fixture value.",
                                [], swe3_tasks.obj(answer={"type": "string"}), lambda answer: [],
                                reserve=128)
        assert record["answer"] == {"answer": "fixture"}
        scope = observed[-1]
        assert scope["role"] == "swe3-" + role and scope["visit"] == 1
        note = json.loads((detail / "tasks" / ("native-fixture-" + role) /
                           (scope["task_key"] + ".visit-1.json")).read_text())
        assert note["request_id"] == scope["request_id"] and note["attempt"] == 1
    assert len(observed) == 2 and observed[0]["request_id"] != observed[1]["request_id"]
    early = []
    def refused_before_gateway(req, timeout):
        import urllib.error
        from forge_factory.afo import native_request_provenance as provenance

        wire = json.loads(req.data)
        scope = visit.lookup(evidence, wire["forge_execution"]["request_id"])
        assert (evidence / visit._pin_name(scope["request_id"], provenance.SENDER)).is_file()
        assert not (evidence / visit._pin_name(scope["request_id"], provenance.GATEWAY)).exists()
        early.append(scope)
        raise urllib.error.HTTPError(req.full_url, 429, "fixture", {},
                                     io.BytesIO(canonical({"error": {"type": "cost_cap"}})))
    urllib.request.urlopen = refused_before_gateway
    try:
        runner.perform("author", "native-fixture-early-refusal", "Return the fixture value.",
                       [], swe3_tasks.obj(answer={"type": "string"}), lambda answer: [], reserve=128)
    except ValueError as exc:
        assert "CALL_REFUSED:cost_cap" in str(exc)
    else:
        raise AssertionError("Early provider refusal was accepted")
    assert len(early) == 1
    scope = early[0]
    note = json.loads((detail / "tasks/native-fixture-early-refusal" /
                       (scope["task_key"] + ".visit-1.json")).read_text())
    assert note["request_id"] == scope["request_id"] and note["refusal_code"] == "cost_cap"
    refused(lambda: visit.join(evidence, scope), {visit.INCOMPLETE})
elif mode == "rework":
    # C2a.3a: native rework candidates copied from the original registered workspace by the real
    # write_stage/copy_candidate. Measured production candidate trees are owner-only (2700
    # directories, 0600 files); the umask reproduces that here.
    import shutil
    from hashlib import sha256
    from forge_factory.afo import native_experiment_adapter as adapter, native_experiment_visit as visit
    from forge_factory.afo import native_request_provenance as provenance
    from forge_factory.lrtx import swe3_tasks, swe3_order, swe3_rework
    from forge_factory.lrtx.swe2_acceptance import identity
    from forge_factory.llm_gateway import sanitize_request
    os.umask(0o077)
    assert R.valid_job(job, store, runtime=True)
    native_runtime.observe_identity = lambda *a, **k: {
        "native_run_id": native_id, "native_instance_sha256": "e" * 64}
    root = state_dir().parent
    evidence = adapter.evidence_directory(root, job)
    selected_profile = load_profile("cpu")
    observed, registrations, after_prepare = [], [], []

    def exchange(req, timeout):
        raw = req.data
        original = json.loads(raw)
        wire_binding = original.pop("forge_execution")
        body = sanitize_request(original, role=wire_binding["role"],
                                policy=selected_profile["gateway"]["reasoning"])
        scope = adapter.receive(store, wire_binding, body, raw)
        assert visit.join(evidence, scope)["body_sha256"] == sha256(raw).hexdigest()
        assert adapter.recheck_receiver(store, wire_binding, body, scope)["body_sha256"] == sha256(raw).hexdigest()
        measurement = {"sha256": digest(body), "input_tokens": 8, "provider_instance_sha256": digest(None)}
        reserved = request_admission.reserve(store, wire_binding, body, eff=eff, measurement=measurement)
        assert request_admission.start(store, reserved, body)["state"] == "SENT"
        request_admission.reconcile(store, wire_binding["request_id"],
            {"prompt_tokens": 8, "completion_tokens": 2, "prompt_cache_hit_tokens": 0}, completed=True)
        observed.append(scope)
        return io.BytesIO(canonical({"choices": [{"message": {"content": '{"answer":"fixture"}'},
            "finish_reason": "stop"}], "usage": {"prompt_tokens": 8, "completion_tokens": 2}}))

    urllib.request.urlopen = exchange
    prepare = adapter.prepare_sender

    def recording(*args, **kwargs):
        result = prepare(*args, **kwargs)
        if after_prepare:
            result = after_prepare.pop()(result)
        registrations.append(result)
        return result

    adapter.prepare_sender = recording
    origin = Path(job["workspace"])
    detail = origin.parent / "detailed-design"
    order = swe3_order.load_order(detail)
    criteria = order["criteria_sha256"]

    def perform(work, task, role="author", runner_origin=origin):
        runner = swe3_tasks.TaskRunner(work, detail, "cpu", criteria, native_origin=runner_origin)
        return runner.perform(role, task, "Return the fixture value.", [],
                              swe3_tasks.obj(answer={"type": "string"}), lambda answer: [], reserve=128)

    def positive(work, label):
        for role in ("author", "inspector"):
            before = len(observed)
            assert perform(work, label + "-" + role, role)["answer"] == {"answer": "fixture"}
            assert len(observed) == before + 1
            scope, registration = observed[-1], registrations[-1]
            assert set(registration) == {"scope", "root", "origin_workspace", "request_workspace"}
            assert registration["origin_workspace"] == str(origin) and registration["request_workspace"] == str(work)
            assert registration["scope"]["request_id"] == scope["request_id"] and scope["role"] == "swe3-" + role
            static = adapter._static_scope(store, job, scope["role"], scope["model_id"], provenance.SENDER)
            assert {key: scope[key] for key in static} == static

    def evidence_row(request_id):
        with store.tx() as c:
            return c.execute("SELECT kind FROM afo_execution_evidence WHERE job_id=? AND kind=?",
                (job["job_id"], "NATIVE_EXPERIMENT_PRE_REGISTRATION_REFUSAL:" + request_id)).fetchall()

    def ledger_row(request_id):
        with store.tx() as c:
            return c.execute("SELECT request_id FROM afo_request_ledger WHERE request_id=?", (request_id,)).fetchall()

    def rewrite(path, raw):
        mode = path.stat().st_mode & 0o777
        path.chmod(0o600)
        path.write_bytes(raw)
        path.chmod(mode)

    def sealed(value):
        body = {key: item for key, item in value.items() if key != "seal"}
        return canonical({**body, "seal": identity(body)})

    # Candidate 1: no rework state yet; the reviewed stage wrapper is larger than 16 KiB.
    for name in ("decomposition", "detailed_design", "specification"):
        if not (detail / "stages" / (name + ".json")).exists():
            swe3_rework.write_stage(detail, order, name, {"fixture": name})
    swe3_rework.write_stage(detail, order, "independent_review", {"baseline": "baseline-0", "padding": "x" * 20000})
    assert (detail / "stages/independent_review.json").stat().st_size > 16384
    assert not (detail / "rework-progress.json").exists()
    work1, _ = swe3_rework.copy_candidate(origin, detail, {"root": "", "baseline": "baseline-0"}, 1)
    positive(work1, "rework-1")
    # Candidate 2: sealed rework state names candidate 1 as the parent.
    progress = {"order": order["order_sha256"], "initial": "0" * 64, "history": [{"decision_sha256": "1" * 64}],
                "root": "revisions/00001/detailed-design", "baseline": "baseline-1", "unproductive": 0, "target": None}
    swe3_tasks.save(detail / "rework-progress.json", {**progress, "seal": identity(progress)})
    work2, _ = swe3_rework.copy_candidate(origin, detail, {"root": progress["root"], "baseline": "baseline-1"}, 2)
    positive(work2, "rework-2")

    revision2 = work2.parent
    progress_path = detail / "rework-progress.json"
    marker = revision2 / "copy-complete.json"
    copied = work2 / ".forge-run/durable-binding.json"
    wrapper = detail / "stages/independent_review.json"
    saved = {path: path.read_bytes() for path in (progress_path, marker, copied, wrapper)}
    cases = []

    def expect_prepare(name, work, row, runner_origin=origin):
        calls = len(observed)
        try:
            perform(work, "neg-" + name, runner_origin=runner_origin)
        except Refused as exc:
            assert exc.code == adapter.CODE, (name, exc.code)
        else:
            raise AssertionError("accepted " + name)
        activity = json.loads((detail / "activity.json").read_text())
        assert activity["state"] == "REFUSED_BEFORE_REGISTRATION" and activity["code"] == adapter.CODE, name
        request_id = activity["request_id"]
        refused(lambda: visit.lookup(evidence, request_id), {visit.INCOMPLETE})
        assert bool(evidence_row(request_id)) is row, name
        assert not ledger_row(request_id) and len(observed) == calls, name

    def expect_capture(name, work):
        calls, count = len(observed), len(registrations)
        try:
            perform(work, "neg-" + name)
        except ValueError as exc:
            assert "CALL_REFUSED:" + adapter.CODE in str(exc), (name, str(exc)[:400])
        else:
            raise AssertionError("accepted " + name)
        scope = registrations[count]["scope"]
        assert visit.lookup(evidence, scope["request_id"]) == scope, name
        note = json.loads((detail / "tasks" / ("neg-" + name) /
                           (scope["task_key"] + ".visit-" + str(scope["visit"]) + ".json")).read_text())
        assert note["request_id"] == scope["request_id"] and note["refusal_code"] == adapter.CODE, name
        for observer in (provenance.SENDER, provenance.GATEWAY):
            assert not (evidence / visit._pin_name(scope["request_id"], observer)).exists(), name
        assert not ledger_row(scope["request_id"]) and len(observed) == calls, name

    def case(name, mutate, restore, check):
        try:
            mutate()
            check(name)
        finally:
            restore()
            after_prepare.clear()
        for path, raw in saved.items():
            assert path.read_bytes() == raw, (name, str(path))
        positive(work2, "recheck-" + name)
        cases.append(name)

    def nothing():
        return None

    def put(path, raw):
        return lambda: rewrite(path, raw)

    def restore_all():
        for path, raw in saved.items():
            if not path.exists():
                continue
            if path.read_bytes() != raw:
                rewrite(path, raw)

    def json_of(path):
        return json.loads(saved[path])

    # Prepare stage: P1-P11.
    case("p1-copied-binding-alone", nothing, nothing, lambda n: expect_prepare(n, work2, False, runner_origin=None))
    foreign = origin.parent / "foreign-origin"

    def make_foreign():
        (foreign / ".forge-run").mkdir(parents=True, mode=0o700)
        shutil.copy2(origin / ".forge-run/durable-binding.json", foreign / ".forge-run/durable-binding.json")

    case("p2-foreign-origin", make_foreign, lambda: shutil.rmtree(foreign),
         lambda n: expect_prepare(n, work2, False, runner_origin=foreign))
    for spelled in ("2", "000002"):
        other = revision2.with_name(spelled)
        case("p3-revision-" + spelled, lambda other=other: revision2.rename(other),
             lambda other=other: other.rename(revision2),
             lambda n, other=other: expect_prepare(n, other / "workspace", True))
    elsewhere = detail / "revisions-other" / revision2.name

    def move_revision():
        elsewhere.parent.mkdir()
        revision2.rename(elsewhere)

    def return_revision():
        elsewhere.rename(revision2)
        elsewhere.parent.rmdir()

    case("p3-outside-revisions", move_revision, return_revision,
         lambda n: expect_prepare(n, elsewhere / "workspace", True))
    renamed = revision2 / "candidate"
    case("p3-not-named-workspace", lambda: work2.rename(renamed), lambda: renamed.rename(work2),
         lambda n: expect_prepare(n, renamed, True))
    real = revision2.with_name("00002-real")

    def link_revision():
        revision2.rename(real)
        revision2.symlink_to(real.name)

    def unlink_revision():
        revision2.unlink()
        real.rename(revision2)

    case("p4-symlinked-revision", link_revision, unlink_revision, lambda n: expect_prepare(n, work2, True))
    for label, directory in (("revision", revision2), ("stages", detail / "stages")):
        directory_mode = directory.stat().st_mode & 0o7777
        case("p5-group-writable-" + label, lambda d=directory, m=directory_mode: d.chmod(m | 0o020),
             lambda d=directory, m=directory_mode: d.chmod(m), lambda n: expect_prepare(n, work2, True))
    state = json_of(progress_path)
    for label, raw in (("seal", canonical({**state, "seal": "0" * 64})),
                       ("order", sealed({**state, "order": "f" * 64})),
                       ("ordinal", sealed({**state, "history": state["history"] * 2}))):
        case("p6-progress-" + label, put(progress_path, raw), restore_all, lambda n: expect_prepare(n, work2, True))
    aside = detail / "rework-progress.json.aside"
    case("p7-absent-state-second-candidate", lambda: progress_path.rename(aside), lambda: aside.rename(progress_path),
         lambda n: expect_prepare(n, work2, True))
    other_order = {**json_of(wrapper), "order": "f" * 64}

    def wrapper_elsewhere():
        progress_path.rename(aside)
        rewrite(wrapper, canonical(other_order))

    def wrapper_back():
        aside.rename(progress_path)
        restore_all()

    case("p7-wrapper-other-order", wrapper_elsewhere, wrapper_back, lambda n: expect_prepare(n, work1, True))
    copy_marker = json_of(marker)
    for label, value in (("baseline", {**copy_marker, "baseline": "baseline-other"}),
                         ("source", {**copy_marker, "source": str(origin)}),
                         ("extra-key", {**copy_marker, "extra": True})):
        case("p8-marker-" + label, put(marker, canonical(value)), restore_all, lambda n: expect_prepare(n, work2, True))
    hidden = revision2 / "durable-binding.hidden"
    case("p9-copied-binding-missing", lambda: copied.rename(hidden), lambda: hidden.rename(copied),
         lambda n: expect_prepare(n, work2, True))
    case("p9-copied-binding-newline", put(copied, saved[copied] + chr(10).encode()), restore_all,
         lambda n: expect_prepare(n, work2, True))
    case("p9-copied-binding-mode", lambda: copied.chmod(0o600), lambda: copied.chmod(0o400),
         lambda n: expect_prepare(n, work2, True))
    extra_link = revision2 / "binding.extra-link"
    case("p10-copied-binding-hard-link", lambda: os.link(copied, extra_link), lambda: extra_link.unlink(),
         lambda n: expect_prepare(n, work2, True))
    reader = adapter._rework_read

    def failing_reader(*args, **kwargs):
        raise ValueError("fixture reader failure")

    case("p11-reader-exception", lambda: setattr(adapter, "_rework_read", failing_reader),
         lambda: setattr(adapter, "_rework_read", reader), lambda n: expect_prepare(n, work2, True))

    # Capture stage: K1-K3, after prepare_sender has registered the visit.
    def baseline_after(registration):
        rewrite(marker, canonical({**copy_marker, "baseline": "baseline-other"}))
        return registration

    case("k1-marker-after-registration", lambda: after_prepare.append(baseline_after), restore_all,
         lambda n: expect_capture(n, work2))
    case("k2-request-workspace", lambda: after_prepare.append(lambda r: {**r, "request_workspace": str(work1)}),
         nothing, lambda n: expect_capture(n, work2))
    case("k2-origin-not-string", lambda: after_prepare.append(lambda r: {**r, "origin_workspace": 7}),
         nothing, lambda n: expect_capture(n, work2))
    call = swe3_tasks.structured.call

    def moved(*args, **kwargs):
        token = swe3_tasks.structured.RECOVERY_WORKSPACE.set(work1)
        try:
            return call(*args, **kwargs)
        finally:
            swe3_tasks.structured.RECOVERY_WORKSPACE.reset(token)

    case("k3-recovery-workspace-moved", lambda: setattr(swe3_tasks.structured, "call", moved),
         lambda: setattr(swe3_tasks.structured, "call", call), lambda n: expect_capture(n, work2))
    assert len(cases) == len(set(cases)) == 26, cases
    # C2a.3b: order-local experimental notes never replace an existing note.
    notes_dir = detail / "tasks" / "notes-namespaces"
    drafts_dir = detail / "unverified-tasks" / "notes-namespaces"
    assert perform(origin, "notes-namespaces", runner_origin=None)["answer"] == {"answer": "fixture"}
    first_scope = registrations[-1]["scope"]
    key = first_scope["task_key"]
    first_raw = (notes_dir / (key + ".visit-1.json")).read_bytes()
    first_note = json.loads(first_raw)
    assert first_raw == swe3_tasks.canonical_json(first_note) + chr(10).encode()
    assert first_note["attempt"] == 1 and first_note["protected_visit"] == first_scope["visit"] == 1
    assert first_note["native_job_id"] == job["job_id"] and first_note["request_id"] == first_scope["request_id"]
    assert first_note["native_registration_sha256"] == digest({"schema": visit.VISIT, "scope": first_scope})
    assert first_note["receipt_sha256"] == json.loads((notes_dir / (key + ".json")).read_text())["receipt_sha256"]
    notes = 1

    def reattempt():
        (notes_dir / (key + ".json")).unlink()
        (drafts_dir / (key + ".json")).unlink()

    reattempt()
    for number in (2, 3):
        swe3_tasks.save(notes_dir / f"{key}.visit-{number}.json", {"task": "notes-namespaces", "attempt": number})
    before = {number: (notes_dir / f"{key}.visit-{number}.json").read_bytes() for number in (1, 2, 3)}
    assert perform(origin, "notes-namespaces", runner_origin=None)["answer"] == {"answer": "fixture"}
    second_scope = registrations[-1]["scope"]
    assert second_scope["task_key"] == key and second_scope["visit"] == 2
    fourth = notes_dir / f"{key}.visit-4.json"
    fourth_note = json.loads(fourth.read_bytes())
    assert fourth_note["attempt"] == 4 and fourth_note["protected_visit"] == 2
    assert fourth_note["request_id"] == second_scope["request_id"]
    assert fourth.stat().st_mode & 0o777 == 0o600 and fourth.stat().st_nlink == 1
    assert all((notes_dir / f"{key}.visit-{number}.json").read_bytes() == raw for number, raw in before.items())
    notes += 1

    reattempt()
    numbering = swe3_tasks.last_note_attempt
    swe3_tasks.last_note_attempt = lambda directory, task_key: 0
    count = len(registrations)
    try:
        try:
            perform(origin, "notes-namespaces", runner_origin=None)
        except ValueError as exc:
            assert "IMMUTABLE_ARTIFACT_CHANGED" in str(exc), str(exc)[:400]
        else:
            raise AssertionError("an experimental note replaced visit-1")
    finally:
        swe3_tasks.last_note_attempt = numbering
    assert len(registrations) == count + 1
    collided = registrations[-1]["scope"]["request_id"]
    assert (notes_dir / (key + ".visit-1.json")).read_bytes() == first_raw
    assert ledger_row(collided)
    assert not any(collided.encode() in path.read_bytes() for path in notes_dir.iterdir() if path.is_file())
    notes += 1
    print(json.dumps({"mode": mode, "cases": len(cases), "notes": notes, "model_calls": 0}))
    sys.exit(0)
else:
    raise SystemExit("unknown fixture mode " + mode)
print(json.dumps({"mode": mode, "model_calls": 0}))
"""

    def fixture_launch(order, config):
        actual = line_recovery_product.validate_launch_order(order)
        assert actual["native_experiment_ref"] == job["native_experiment_ref"]
        assert actual["binding"] == binding
        Executions(store).dispatch_intent(job["job_id"])
        assert line_recovery_product.claim_for_launch(config, order)["job_id"] == job["job_id"]
        for mode in ("bind", "restart", "rework"):
            result = subprocess.run([str(cfg.python), "-B", "-c", script, order.durable_file, order.durable_sha256, mode],
                                    cwd=worktree, env=env, text=True, capture_output=True,
                                    timeout=2400 if mode == "rework" else 160)
            assert result.returncode == 0, result.stderr[-3500:]
            if mode == "bind":
                # C2a.5a: bind_native sealed the exact signed authority before the submit intent.
                from forge_factory.afo import native_experiment_authority
                sealed = json.loads((native_experiment_authority.authority_directory(
                    expected_authority["root"], job) / "authority.json").read_bytes())
                assert ({key: value["authorization_id"] for key, value in sealed["grants"].items()}
                        == expected_authority["grants"])
                assert (sealed["line_policy_sha256"], sealed["afo_policy_sha256"]) == (
                    expected_authority["line"], expected_authority["afo"])
            if mode == "rework":
                # C2a.3a: two positive candidates, 22 prepare-stage and 4 capture-stage single mutations.
                # C2a.3b: three order-local experimental note steps (first, fresh attempt, collision).
                assert json.loads(result.stdout.strip().splitlines()[-1]) == {"mode": "rework", "cases": 26,
                                                                            "notes": 3, "model_calls": 0}
        return {"outcome": "LAUNCHED", "fabro_run_id": "01NATIVEFIXTURE"}

    invoke = line_recovery_product.launcher(store, cmd, spec, cfg=cfg, launch=fixture_launch)
    result = invoke({"durable_binding": binding, "recovery_plan": None}, spec["wo"], labels)
    assert result["fabro_run_id"] == "01NATIVEFIXTURE"
