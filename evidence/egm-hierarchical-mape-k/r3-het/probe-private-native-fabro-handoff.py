"""Rehearse a sealed native SWE.3 intake on disposable, model-free Fabro infrastructure."""

import argparse
import base64
import ctypes
import fcntl
import hashlib
import importlib.util
import json
import math
import multiprocessing
import os
import re
import secrets
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import yaml

from forge_factory.afo import authz, dispatch, policy, product_job
from forge_factory.afo.durable import Refused, canonical, digest
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.afo.operations import Intent
from forge_factory.afo.private_prepared_launch import (
    COMMIT_UNKNOWN, EXPIRED, FILE_FLAGS, _prepared_launch_authority, _prepared_worker_authority, _private_connection,
    submit_prepared_launch, validate_prepared_launch,
)
from forge_factory.afo.queue import PRIVATE_SEND_FENCE_PREFIX, Store, order_id_for
from forge_factory.common import REPO_ROOT, sha256_bytes, sha256_file, utc_now
from forge_factory.fabro.private_observation import ExpectedRun, PrivateFabroInstance, _directory, capture_instance, observe_run
from forge_factory.lrtx import heterogeneous_preflight, profile, swe3_order, swe3_preflight_cohort
from forge_factory.reliability.policy import load as load_cre_policy
from forge_factory.reliability.recovery import (
    PrivateLaunchBinding, PrivateLaunchPreparation, RecoveryError, SideEffectJournal, private_launch_authority_digest,
)
from forge_factory.reliability.store import CREStore


TOOL_PATH = "/usr/local/bin:/usr/bin"
FIXTURE_PROFILE = "local-rtx-v2-omniverse2-ornith-q38-mtp3"
FIXTURE_ORDER = "PRIVATE-SEALED-NATIVE-PROBE"


def restrict_fixture_tcp(ports):
    """Apply the Linux x86-64 Landlock v4 destination-port allowlist before spawning Fabro."""
    if os.uname().machine != "x86_64":
        raise RuntimeError("The disposable test launcher requires Linux x86-64 Landlock")
    libc = ctypes.CDLL(None, use_errno=True)
    create_ruleset, add_rule, restrict_self = 444, 445, 446
    rule_net_port, connect_tcp, no_new_privs = 2, 1 << 1, 38
    abi = libc.syscall(create_ruleset, 0, 0, 1)
    if abi < 4:
        raise RuntimeError("The disposable test launcher requires Landlock network ABI 4")
    ruleset = (ctypes.c_uint64 * 2)(0, connect_tcp)
    descriptor = libc.syscall(create_ruleset, ctypes.byref(ruleset), ctypes.sizeof(ruleset), 0)
    if descriptor < 0:
        raise OSError(ctypes.get_errno(), "could not open disposable TCP ruleset")
    try:
        for port in ports:
            rule = (ctypes.c_uint64 * 2)(connect_tcp, port)
            if libc.syscall(add_rule, descriptor, rule_net_port, ctypes.byref(rule), 0) != 0:
                raise OSError(ctypes.get_errno(), "could not allow disposable Fabro TCP port")
        if libc.prctl(no_new_privs, 1, 0, 0, 0) != 0 or libc.syscall(restrict_self, descriptor, 0) != 0:
            raise OSError(ctypes.get_errno(), "could not apply disposable TCP ruleset")
    finally:
        os.close(descriptor)
    return abi


def load_probe(suffix):
    path = Path(__file__).with_name(f"probe-private-{suffix}.py")
    spec = importlib.util.spec_from_file_location(f"fixture_{suffix}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prepare_package(root, architecture, archive, plantuml, port):
    fixture = load_probe("prepared-intake")
    for directory in (root / "intake", root / "workorders", root / "authority", root / "authority/product"):
        directory.mkdir(mode=0o700)
    worker = root / ("forge-het-managed-" + "7" * 32)
    (worker / "preflight").mkdir(mode=0o700, parents=True)
    tools = root / "data/toolchains/plantuml"
    tools.mkdir(mode=0o700, parents=True)
    shutil.copyfile(plantuml, tools / plantuml.name)
    architecture = fixture.copy_input_snapshot(architecture, root)
    pilot = fixture.pilot_pair(swe3_order.load_order(archive))
    intent = Intent()
    epoch = intent.set("RUNNING", actor="fixture", reason="disposable model-free launch rehearsal", initialize=True)["epoch"]
    workspace, toml = swe3_order.prepare(FIXTURE_ORDER, architecture, FIXTURE_PROFILE, pilot=pilot, through="intake",
                                         preflight_root=worker)
    detail = workspace.parent / "detailed-design"
    order = swe3_order.load_order(detail)
    run = toml.parent
    manifests = {"order": detail / "order.json", "graph": run / "workflow.fabro", "toml": toml,
                 "hook_binding": run / "binding.json", "workspace_manifest": run / "manifest.json"}
    native = {**{key: order[key] for key in ("work_order", "order_sha256", "input_receipt", "profile", "profile_sha256")},
              "factory_revision": json.loads(manifests["workspace_manifest"].read_bytes())["factory_revision"]["commit"],
              "model": order["roles"]["author"], "denied_provider_url": f"http://127.0.0.1:{port}",
              "pilot_operations": list(pilot), "files": {name: sha256_file(path) for name, path in manifests.items()}}
    return workspace, detail, worker, intent, epoch, native, manifests


FIXTURE_WORKER_GRANT = "AUTH-PRIVATE-WORKER-FIXTURE"


def enroll_fixture_worker(root, detail, worker, cohort, now, end, *, time_scoped_signer=False, mode="PILOT"):
    directory = root / "authority"
    worker_policy = yaml.safe_load((REPO_ROOT / "config/factory/heterogeneous-preflight.yaml").read_bytes())
    worker_policy["enabled"] = True
    worker_policy_path = directory / "worker.yaml"
    worker_policy_path.write_text(yaml.safe_dump(worker_policy))
    settings = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    settings.update(mode=mode, authorization_ref=FIXTURE_WORKER_GRANT)
    policy_path = directory / "afo.yaml"
    policy_path.write_text(yaml.safe_dump(settings))
    cohort.update(afo_policy_sha256=sha256_bytes(canonical(settings)),
                  worker_policy_sha256=sha256_file(worker_policy_path))
    java = Path(shutil.which("java", path=TOOL_PATH)).resolve(strict=True)
    cohort["toolchain"].update(java=str(java), java_sha256=sha256_file(java))
    (directory / "manifest.json").write_bytes(canonical(cohort))
    (worker / "worker.lock").touch()
    key = root / "fixture-worker-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    signers = directory / "allowed-signers"
    principal = b"fixture-worker "
    if time_scoped_signer:
        start = (now - timedelta(minutes=10)).astimezone().strftime("%Y%m%d%H%M%S")
        expiry = (end + timedelta(minutes=10)).astimezone().strftime("%Y%m%d%H%M%S")
        principal += f'valid-after="{start}",valid-before="{expiry}" '.encode()
    signers.write_bytes(principal + key.with_suffix(".pub").read_bytes())
    ref = FIXTURE_WORKER_GRANT
    grant = {"schema_version": "1.0", "authorization_id": ref, "approver": "fixture-worker", "mode": mode,
             "approval_evidence_ref": "fixture:joined-preflight-worker", "issued_utc": (now - timedelta(seconds=2)).isoformat(),
             "expires_utc": end.isoformat(), "allowed_actions": ["het_preflight_check"],
             "scope": {"order_ids": [cohort["work_order"]]}, "signature_ref": f"{ref}.sig",
             "signed_runbook_ref": f"het-preflight:{heterogeneous_preflight.identity(cohort)}",
             "policy_sha256": cohort["afo_policy_sha256"]}
    grant_path = directory / f"{ref}.json"
    grant_path.write_bytes(canonical(grant))
    authz.sign(grant_path, key)
    key.unlink()
    key.with_suffix(".pub").unlink()
    effective = policy.load(policy_path, auth_base=directory, allowed_signers=signers, log=False)
    authority = swe3_preflight_cohort.CohortAuthority(effective, directory, policy_path, ref)
    result = swe3_preflight_cohort.enroll_cohort(detail, worker / "preflight", authority)
    assert result == {"status": "ENROLLED", "cohort": heterogeneous_preflight.identity(cohort)}


def signed_intake(root, detail, worker, intent, epoch, native, instance, plantuml, *,
                  enroll_worker=False, claim_journal=None, cutoff_seconds=180, authority_witness=False,
                  time_scoped_signer=False, worker_mode="PILOT", order_wall_seconds=None):
    now = datetime.now(UTC)
    end = now + timedelta(seconds=cutoff_seconds + 120)
    cutoff = now + timedelta(seconds=cutoff_seconds)
    cutoff_ms = int(cutoff.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    policy_dir = root / "authority/product"
    lock = intent.path.with_suffix(".lock").stat()
    # This keeps B1's worker manifest join real. Live worker enrollment and grant checks are B2 responsibilities.
    cohort = {"schema": swe3_preflight_cohort.EXECUTION_MANIFEST_SCHEMA,
              **{key: native[key] for key in ("work_order", "order_sha256", "input_receipt")},
              "detail": str(detail), "output": str(worker / "preflight"), "operations_epoch": epoch,
              "expires_epoch_ms": end_ms, "stop_grace_ms": 1000, "afo_policy_sha256": "0" * 64,
              "worker_policy_sha256": "0" * 64, "limits": {"attempts": 1, "elapsed_ms": 1000, "checks": 1, "bytes": 65536},
              "resources": {"cpu_ids": [min(os.sched_getaffinity(0))], "memory_max_mib": 1024},
              "toolchain": {"java": "/fixtures/java", "java_sha256": "0" * 64,
                            "jar": str(plantuml), "jar_sha256": sha256_file(plantuml)}}
    assert cohort.keys() == swe3_preflight_cohort.MANIFEST_FIELDS | {"resources", "toolchain"}
    if enroll_worker:
        enroll_fixture_worker(root, detail, worker, cohort, now, end, time_scoped_signer=time_scoped_signer, mode=worker_mode)
    else:
        (root / "authority/manifest.json").write_bytes(canonical(cohort))
    grant_ref = "AUTH-PRIVATE-NATIVE-FIXTURE"
    request = {"schema_version": "1.0", "request_id": "PRIVATE-SEALED-INTAKE", "tenant_scope": "model-free-probe",
               "input_manifest_ref": "launch.json", "approved_by": "fixture", "authorization_ref": grant_ref,
               "driver_class": "FIXTURE_DRIVER", "target": "fixture-board", "safety_scope": "INTAKE_ONLY",
               "model_profile": native["profile"], "submitted_utc": now.isoformat(), "deadline_utc": end.isoformat()}
    order_id = order_id_for(request["tenant_scope"], request["request_id"])
    signed = {"schema": f"forge-c/private-prepared-launch/{2 if authority_witness else 1}", "purpose": "SWE3_INTAKE_NO_INFERENCE",
              "request": {**request, "order_id": order_id}, "operations": {"epoch": epoch, "lock_id": [lock.st_dev, lock.st_ino]},
              "expires_epoch_ms": cutoff_ms, "native": native, "fabro": asdict(instance),
              "worker": {"root_name": worker.name, "cohort_manifest_sha256": heterogeneous_preflight.identity(cohort)}}
    if claim_journal is not None:
        directory_info, journal_info = claim_journal.parent.stat(), claim_journal.stat()
        signed["claim_custody"] = {"journal_directory_id": [directory_info.st_dev, directory_info.st_ino],
                                   "journal_id": [journal_info.st_dev, journal_info.st_ino]}
    launch = root / "intake/launch.json"
    launch.write_bytes(canonical(signed))
    request["manifest_sha256"] = sha256_file(launch)
    settings = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    settings.update(mode="PILOT", authorization_ref=grant_ref)
    settings["engineering"]["allowed_model_profiles"] = [native["profile"]]
    settings["budgets"]["max_model_tokens_per_order"] = 1
    if order_wall_seconds is not None:
        settings["budgets"]["max_order_wall_seconds"] = order_wall_seconds
    p = policy_dir / "afo.yaml"
    p.write_text(yaml.safe_dump(settings))
    key = root / "fixture-owner-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    signers = policy_dir / "allowed-signers"
    signers.write_bytes(b"fixture " + key.with_suffix(".pub").read_bytes())
    grant = {"schema_version": "1.0", "authorization_id": grant_ref, "approver": "fixture", "mode": "PILOT",
             "approval_evidence_ref": "fixture:model-free-sealed-native-intake", "issued_utc": (now - timedelta(seconds=2)).isoformat(),
             "expires_utc": end.isoformat(), "allowed_actions": ["submit_workorder", "launch_workorder"],
             "scope": {"order_ids": [request["request_id"]], "driver_classes": [request["driver_class"]],
                       "models": [request["model_profile"]]}, "signature_ref": f"{grant_ref}.sig",
             "signed_runbook_ref": f"private-fabro:{request['manifest_sha256']}", "policy_sha256": sha256_bytes(canonical(settings))}
    grant_path = policy_dir / f"{grant_ref}.json"
    grant_path.write_bytes(canonical(grant))
    authz.sign(grant_path, key)
    key.unlink()
    key.with_suffix(".pub").unlink()
    return request, grant, p, signers, cutoff


def rehearse(root, primary, peer, binary, instance, data):
    workspace, detail, worker, intent, epoch, native, manifests = data
    request, grant, config, signers, cutoff = signed_intake(root, detail, worker, intent, epoch, native, instance, plantuml=next(
        (root / "data/toolchains/plantuml").glob("*.jar")))
    cli = load_probe("fabro-cli")
    probe = cli.load_probe()
    home = cli.configure_cli(root, primary, peer)
    sealed = validate_prepared_launch(root, REPO_ROOT, request)
    assert sealed.work_order == FIXTURE_ORDER and sealed.workspace == workspace and sealed.instance == instance
    query_scope = {"order_id": request["request_id"], "driver_class": request["driver_class"], "model": request["model_profile"]}

    def check(action, scope):
        effective = policy.load(config, auth_base=config.parent, allowed_signers=signers, log=False)
        assert effective.mode == "PILOT" and effective.authorization_id == grant["authorization_id"]
        return authz.verify(grant, policy_sha256=effective.sha256, mode=effective.mode, action=action,
                            request=scope, base=config.parent, allowed_signers=signers)

    def approve(envelope):
        assert envelope == request
        decision = check("submit_workorder", query_scope)
        return decision.allow, decision.code

    with (patch.dict(os.environ, {"FORGE_AFO_POLICY": str(config)}), patch.object(authz, "AUTH_DIR", config.parent),
          patch.object(authz, "ALLOWED_SIGNERS", signers)):
        state = root / "conductor/conductor.sqlite3"
        store = Store(state)
        order_id, created = store.submit(request, repo=root / "intake", max_queued=1, approve=approve)
        assert created and order_id == sealed.order_id
        limits = {"max_attempts": 1, "max_jobs": 0, "max_requests": 0, "max_tokens": 1,
                  "max_tools": 0, "max_corrections": 0, "deadline": cutoff.timestamp()}
        ledger = MissionLedger(store)
        ledger.register("private-native", "private-native", limits, grant["authorization_id"],
                        authorize=lambda auth, proposed: auth == grant["authorization_id"] and proposed == limits)
        ledger.link("private-native", order_id)
        scheduler = store.acquire_lease("scheduler", "private-native", 120)
        attempt = store.admit(order_id, epoch=scheduler, scope="scheduler", policy_sha256=grant["policy_sha256"],
                              authorization_id=grant["authorization_id"], max_concurrent=1)
        journal_path = root / "supervisor/incidents.sqlite3"
        effect_key = f"workorder_launch:{attempt}"

        def load_manifest(order, payload):
            refreshed = validate_prepared_launch(root, REPO_ROOT, json.loads(order["envelope"]))
            assert refreshed == sealed and payload["operations_epoch"] == epoch
            return {"model": native["model"], "profile": native["profile"]}

        def launcher(manifest, name, labels):
            assert name == FIXTURE_ORDER and labels["afo_attempt"] == attempt
            journal = SideEffectJournal(CREStore(journal_path), load_cre_policy())
            product_job.install(workspace, manifest["durable_binding"])

            def effect(_key):
                cli.invoke_cli(binary, home, primary, peer, workspace, {"forge": name, **labels}, root / "cli.stderr")
                os._exit(73)

            return journal.perform(effect_key, "workorder_launch", "NON_REPLAYABLE", effect)

        def child():
            outcome = dispatch.dispatch_pending(Store(state, must_exist=True), launcher,
                                                decide=lambda scope: check("launch_workorder", scope),
                                                manifest_loader=load_manifest, name_for=lambda order, row: FIXTURE_ORDER)
            raise RuntimeError(f"Fixture missed the post-launch crash boundary: {outcome}")

        controller = multiprocessing.get_context("fork").Process(target=child)
        controller.start()
        controller.join(25)
        if controller.is_alive():
            controller.kill()
            controller.join(5)
        assert controller.exitcode == 73, controller.exitcode
        store = Store(state, must_exist=True)
        binding = json.loads((workspace / ".forge-run/durable-binding.json").read_bytes())
        job_id, nonce = binding["job_id"], binding["nonce"]
        assert store.commands()[0]["state"] == "IN_FLIGHT" and store.attempts(order_id)[0]["record"]["fabro_run_id"] is None
        unreachable, = dispatch.reconcile_inflight(store, lambda: None)
        assert unreachable["action"] == "unknown_fabro_unreachable" and Executions(store).get(job_id)["resource_lease"] == "HELD"
        assert dispatch.dispatch_pending(store, launcher) == []
        status, replay, last = SideEffectJournal(CREStore(journal_path), load_cre_policy()).decide(
            effect_key, "workorder_launch", "NON_REPLAYABLE")
        assert (status, replay, last["status"]) == ("REQUIRES_OFFLINE_ATTENTION", "NON_REPLAYABLE", "PENDING")
        expected = ExpectedRun(FIXTURE_ORDER, attempt, job_id, nonce, str(workspace), native["files"]["graph"])

        def observe_terminal():
            try:
                observed = observe_run(instance, expected, token=primary[2])
            except Refused as exc:
                if exc.code not in {"PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE", "PRIVATE_FABRO_INVENTORY_STALE"}:
                    raise
                return None
            return observed if observed and observed.native_state in {"succeeded", "failed", "dead"} else None

        observed = probe.wait_for(observe_terminal, primary[0])
        assert observed.native_state == "succeeded", primary[4].get_run(observed.run_id)["lifecycle"]
        adopter = lambda: [{"id": observed.run_id, "labels": dict(observed.labels)}]
        adoption, = dispatch.reconcile_inflight(store, adopter)
        assert adoption["action"] == "adopted" and adoption["fabro_run_id"] == observed.run_id
        assert store.commands()[0]["state"] == "ACKED" and dispatch.reconcile_inflight(store, adopter) == []
        closure = Executions(store).reconcile(job_id, primary[4])
        assert closure["resource_lease"] == "RELEASED" and closure["execution_liveness"] == "QUIESCENT"
        own, other = primary[4].run_inventory(), peer[4].run_inventory()
        assert own.fresh() and other.fresh() and len(own.rows) == 1 and not other.rows
        result = primary[4].get_run(observed.run_id)
        assert not any(result["usage"]["tokens"].values())
        stage = json.loads((detail / "stages/intake.json").read_bytes())
        assert stage["order"] == native["order_sha256"] and stage["evidence"]["swe2"] == native["input_receipt"]
        assert stage["sha256"] == swe3_order.identity(stage["evidence"])
        assert sorted(path.stem for path in (detail / "stages").glob("*.json")) == ["intake"]
        assert native["files"] == {name: sha256_file(path) for name, path in manifests.items()}
        return {"schema": "forge-c/private-native-fabro-handoff-probe/1", "source_revision": native["factory_revision"],
                "native_order": FIXTURE_ORDER, "input_receipt": native["input_receipt"], "verified_artifacts": native["files"],
                "native_stage_receipt": stage["sha256"], "actual_stages": ["intake"], "native_run": observed.run_id,
                "afo_order": order_id, "original_runs": len(own.rows), "peer_runs": len(other.rows), "token_usage": result["usage"]["tokens"],
                "cre_replay_decision": status, "lease_when_unreachable": "HELD", "lease_after_verified_terminal": closure["resource_lease"],
                "controller_exit": controller.exitcode, "outbox": store.commands()[0]["state"], "b1_package_digest": sealed.manifest_sha256}


def rehearse_parked_intake(root, primary, peer, instance, data, *, witnessed_before_send=False, file_authority="stop"):
    _, detail, worker, intent, epoch, native, manifests = data
    jar = next((root / "data/toolchains/plantuml").glob("*.jar"))
    journal = initialize_claim_journal(root) if witnessed_before_send else None
    request, _, _, _, _ = signed_intake(root, detail, worker, intent, epoch, native, instance, jar,
                                       enroll_worker=witnessed_before_send, claim_journal=journal,
                                       authority_witness=witnessed_before_send, worker_mode="ACTIVE")
    envelope = root / "operator-request.json"
    envelope.write_bytes(canonical(request))
    command = [sys.executable, "-B", "-X", f"pycache_prefix={root / 'empty-bytecode'}",
               "-m", "forge_factory.afo.cli", "submit", str(envelope), "--private-prepared-root", str(root)]
    expected_order = order_id_for(request["tenant_scope"], request["request_id"])
    for created in (True, False):
        run = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True, timeout=30, check=False)
        assert run.returncode == 0, (run.returncode, run.stdout, run.stderr)
        assert json.loads(run.stdout) == {"order_id": expected_order, "created": created}
    path = root / "conductor/private-prepared.sqlite3"
    assert not any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal"))
    copy = root / "offline-private-prepared.sqlite3"
    shutil.copyfile(path, copy)
    with closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as reader:
        rows = reader.execute("SELECT order_id,state,launch_scope,launch_envelope_sha256 FROM afo_work_orders").fetchall()
        assert rows == [(expected_order, "QUEUED", "SWE3_INTAKE_NO_INFERENCE", digest(request))]
        events = [row[0] for row in reader.execute("SELECT type FROM afo_lifecycle_events ORDER BY seq")]
        assert events == ["afo.submitted", "afo.state_queued"]
        assert reader.execute("SELECT COUNT(*) FROM afo_attempts").fetchone()[0] == 0
        assert reader.execute("SELECT COUNT(*) FROM afo_commands_outbox").fetchone()[0] == 0
    assert not (root / "conductor/conductor.sqlite3").exists()
    assert native["files"] == {name: sha256_file(path) for name, path in manifests.items()}
    for instance_row in (primary, peer):
        inventory = instance_row[4].run_inventory()
        assert inventory.fresh() and not inventory.rows
    ended = {}
    if witnessed_before_send:
        ended.update(observe_unstopped_pre_send_authority(root, request, journal))
        if file_authority == "stop":
            intent.set("STOPPED", actor="fixture", reason="inspect witnessed predecessor after STOP")
            ended.update(observe_ended_pre_send_baseline(root, request, envelope, detail, journal, 10))
    return {"schema": "forge-c/private-native-fabro-parked-intake-probe/1", "source_revision": native["factory_revision"],
            "input_receipt": native["input_receipt"], "order_id": expected_order, "state": "QUEUED",
            "scope": rows[0][2], "envelope_sha256": rows[0][3], "events": events, "changed_prepared_files": 0,
            "attempts": 0, "outbox": 0, "fabro_runs": 0, "idempotent_replay": True, **ended}


def rehearse_bound_journal(root, primary, peer, binary, instance, data):
    workspace, detail, worker, intent, epoch, native, manifests = data
    jar = next((root / "data/toolchains/plantuml").glob("*.jar"))
    request, _, _, _, _ = signed_intake(root, detail, worker, intent, epoch, native, instance, jar)
    order_id, created = submit_prepared_launch(root, REPO_ROOT, request)
    assert created
    queue = root / "conductor/private-prepared.sqlite3"
    journal_path = root / "supervisor/incidents.sqlite3"
    store = CREStore(journal_path)
    with store.conn() as connection:
        assert connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
    journal = SideEffectJournal(store, load_cre_policy())
    cli = load_probe("fabro-cli")
    probe = cli.load_probe()
    home = cli.configure_cli(root, primary, peer)
    receipt = detail / "stages/intake.json"

    def identity(info):
        return info.st_dev, info.st_ino

    # These are disposable fixture labels. The real AFO order stays parked.
    expected = ExpectedRun(FIXTURE_ORDER, f"{order_id}-fixture-a1", f"{order_id}-fixture-job", secrets.token_hex(16),
                           str(workspace), native["files"]["graph"])
    binding = PrivateLaunchBinding(order_id, request["manifest_sha256"], epoch,
                                   identity(queue.stat(follow_symlinks=False)), identity(journal_path.stat(follow_symlinks=False)),
                                   identity(detail.stat(follow_symlinks=False)), expected, instance)

    @contextmanager
    def owned_connection():
        with _directory(journal_path.parent) as directory:
            fd = os.open(journal_path.name, FILE_FLAGS, dir_fd=directory)
            with os.fdopen(fd, "rb"):
                anchor = Path(f"/proc/self/fd/{directory}") / journal_path.name

                def check():
                    assert identity(os.fstat(fd)) == identity(journal_path.stat(follow_symlinks=False)) == binding.journal_id
                    assert identity(os.fstat(directory)) == identity(journal_path.parent.stat(follow_symlinks=False))
                    assert identity(queue.stat(follow_symlinks=False)) == binding.queue_id
                    assert identity(detail.stat(follow_symlinks=False)) == binding.receipt_directory_id
                    assert not any(journal_path.with_name(journal_path.name + suffix).exists() for suffix in ("-wal", "-shm"))

                check()
                with _private_connection(anchor, binding.journal_id) as connection:
                    check()
                    connection.execute("PRAGMA synchronous=EXTRA")
                    yield connection, check

    def history(c):
        return [(row[0], json.loads(row[1])) for row in c.execute(
            "SELECT status,receipt FROM cre_side_effects WHERE idem_key=? ORDER BY seq", (binding.key,)
        )]

    def assert_prelaunch_absence():
        # A fresh native intake has no stage directory or intake receipt.
        assert not receipt.parent.exists() and not receipt.parent.is_symlink()

    def launch_fixture():
        with _prepared_launch_authority(root, REPO_ROOT, request) as (sealed, _, recheck, _):
            assert sealed.order_id == binding.order_id and sealed.instance == binding.instance
            with owned_connection() as (c, check_storage):
                def check():
                    recheck()
                    check_storage()
                    assert_prelaunch_absence()

                assert journal.begin_private_launch(c, binding, check)
                with owned_connection() as (separate, _):
                    pending, = history(separate)
                    assert pending[0] == "PENDING" and pending[1]["kind"] == "pending"
                    assert separate.execute("SELECT COUNT(*) FROM cre_events").fetchone()[0] == 1
                check()
            cli.invoke_cli(binary, home, primary, peer, workspace,
                           {"forge": expected.work_order, "afo_attempt": expected.attempt_id,
                            "afo_agent": expected.job_id, "afo_nonce": expected.nonce}, root / "cli.stderr")
            os._exit(73)

    controller = multiprocessing.get_context("fork").Process(target=launch_fixture)
    controller.start()
    controller.join(25)
    if controller.is_alive():
        controller.kill()
        controller.join(5)
    assert controller.exitcode == 73, controller.exitcode

    def terminal():
        try:
            observed = observe_run(instance, expected, token=primary[2])
        except Refused as exc:
            if exc.code not in {"PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE", "PRIVATE_FABRO_INVENTORY_STALE"}:
                raise
            return None
        return observed if observed and observed.native_state in {"succeeded", "failed", "dead"} else None

    probe.wait_for(terminal, primary[0])
    with _prepared_launch_authority(root, REPO_ROOT, request) as (_, _, recheck, _):
        with owned_connection() as (c, check_storage):
            def check():
                recheck()
                check_storage()

            assert not journal.begin_private_launch(c, binding, check)
            assert [row[0] for row in history(c)] == ["PENDING"]

            observed = probe.wait_for(terminal, primary[0])
            assert observed.native_state == "succeeded"
            assert journal.confirm_private_launch(c, binding, check, observed)
            assert not journal.confirm_private_launch(c, binding, check, probe.wait_for(terminal, primary[0]))
            rows = history(c)
            assert [(status, record["kind"]) for status, record in rows] == [("PENDING", "pending"), ("DONE", "confirmed")]
            assert rows[-1][1]["run_id"] == observed.run_id
            audits = [json.loads(row[0])["payload"]["receipt_kind"] for row in c.execute(
                "SELECT record FROM cre_events WHERE type='cre.side_effect' ORDER BY ts_utc"
            )]
            assert audits == ["pending", "confirmed"]

    original, other = primary[4].run_inventory(), peer[4].run_inventory()
    assert original.fresh() and other.fresh() and len(original.rows) == 1 and not other.rows
    tokens = primary[4].get_run(observed.run_id)["usage"]["tokens"]
    assert not any(tokens.values())
    stage = json.loads(receipt.read_bytes())
    assert stage["order"] == native["order_sha256"] and stage["evidence"]["swe2"] == native["input_receipt"]
    assert stage["sha256"] == swe3_order.identity(stage["evidence"])
    assert native["files"] == {name: sha256_file(path) for name, path in manifests.items()}
    snapshot = root / "offline-private-prepared.sqlite3"
    shutil.copyfile(queue, snapshot)
    with closing(sqlite3.connect(f"{snapshot.as_uri()}?mode=ro", uri=True)) as c:
        assert c.execute("SELECT state FROM afo_work_orders").fetchall() == [("QUEUED",)]
        for table in ("afo_attempts", "afo_commands_outbox"):
            assert c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    return {"schema": "forge-c/private-fabro-bound-journal-probe/1", "source_revision": native["factory_revision"],
            "order_id": order_id, "queue_state": "QUEUED", "native_run": observed.run_id,
            "input_receipt": native["input_receipt"], "native_stage_receipt": stage["sha256"], "controller_exit": controller.exitcode,
            "original_runs": len(original.rows), "peer_runs": len(other.rows), "token_usage": tokens,
            "journal": rows, "audit_receipt_kinds": audits}


def rehearse_worker_proof(root, primary, peer, instance, data):
    _, detail, worker, intent, epoch, native, manifests = data
    jar = next((root / "data/toolchains/plantuml").glob("*.jar"))
    request, _, _, _, _ = signed_intake(root, detail, worker, intent, epoch, native, instance, jar, enroll_worker=True)
    order_id, created = submit_prepared_launch(root, REPO_ROOT, request)
    assert created
    pinned = tuple((path.name, sha256_file(path)) for path in sorted(worker.iterdir()) if path.is_file())
    with _prepared_worker_authority(root, REPO_ROOT, request, FIXTURE_WORKER_GRANT) as (evidence, _, recheck, _):
        assert evidence.order_id == order_id and evidence.worker_output == worker / "preflight"
        recheck()
    for fabro in (primary, peer):
        inventory = fabro[4].run_inventory()
        assert inventory.fresh() and not inventory.rows
    primary[0].terminate()
    primary[0].wait(timeout=8)
    try:
        with _prepared_worker_authority(root, REPO_ROOT, request, FIXTURE_WORKER_GRANT):
            raise RuntimeError("The joined proof accepted an exited original instance")
    except Refused as exc:
        assert exc.code in {"PRIVATE_FABRO_PROCESS_UNAVAILABLE", "PRIVATE_FABRO_INSTANCE_CHANGED"}, exc.code
        negative = exc.code
    assert pinned == tuple((path.name, sha256_file(path)) for path in sorted(worker.iterdir()) if path.is_file())
    assert native["files"] == {name: sha256_file(path) for name, path in manifests.items()}
    return {"schema": "forge-c/private-native-worker-proof/1", "source_revision": native["factory_revision"],
            "order_id": order_id, "input_receipt": native["input_receipt"],
            "worker_manifest_sha256": evidence.worker_manifest_sha256, "worker_records_unchanged": len(pinned),
            "prepared_files_unchanged": len(manifests), "exited_original_refusal": negative,
            "original_runs": 0, "peer_runs": 0}


def initialize_claim_journal(root):
    return initialize_claim_journal_store(root).path


def initialize_claim_journal_store(root):
    journal = root / "supervisor/incidents.sqlite3"
    journal.parent.mkdir(mode=0o700, exist_ok=True)
    store = CREStore(journal)
    with store.conn() as connection:
        assert connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
    journal.chmod(0o600)
    return store


def rehearse_claim_journal(root, primary, peer, instance, data):
    from forge_factory.afo import private_prepared_launch as prepared

    _, detail, worker, intent, epoch, native, manifests = data
    jar = next((root / "data/toolchains/plantuml").glob("*.jar"))
    journal = initialize_claim_journal(root)
    original_hash = sha256_file(journal)
    request, _, _, _, cutoff = signed_intake(root, detail, worker, intent, epoch, native, instance, jar, enroll_worker=True,
                                            claim_journal=journal)
    order_id, created = submit_prepared_launch(root, REPO_ROOT, request)
    assert created
    prepared_files = {name: sha256_file(path) for name, path in manifests.items()}
    worker_files = {path.name: sha256_file(path) for path in worker.iterdir() if path.is_file()}
    expire_on_read = expired = False
    original_journal = prepared._claim_journal

    class QualificationClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cutoff.astimezone(tz or UTC) if expired else datetime.now(tz)

    @contextmanager
    def advance_after_journal_read(*args):
        with original_journal(*args) as read:
            def check():
                nonlocal expired
                read()
                expired = expire_on_read

            yield check

    with (patch.object(prepared, "datetime", QualificationClock),
          patch.object(prepared, "_claim_journal", advance_after_journal_read),
          prepared._prepared_claim_authority(root, REPO_ROOT, request, FIXTURE_WORKER_GRANT) as (proof, _, verify, _)):
        assert proof.order_id == order_id and proof.claim_custody.journal_id != instance.sqlite_id
        valid_at, (start, end) = verify()
        assert start <= valid_at < end
        original = journal.with_suffix(".held")
        journal.rename(original)
        try:
            journal.write_bytes(original.read_bytes())
            assert sha256_file(journal) == original_hash
            try:
                verify()
            except Refused as exc:
                assert exc.code == prepared.JOURNAL_UNVERIFIED, exc.code
                replacement_refusal = exc.code
            else:
                raise RuntimeError("The joined claim proof accepted a replacement CRE journal")
        finally:
            original.replace(journal)
        verify()
        expire_on_read = True
        try:
            verify()
        except Refused as exc:
            assert exc.code == prepared.EXPIRED, exc.code
            expiry_refusal = exc.code
        else:
            raise RuntimeError("The claim proof accepted authority that expired during the journal check")
    queue = root / "conductor/private-prepared.sqlite3"
    with closing(sqlite3.connect(f"{queue.as_uri()}?mode=ro", uri=True)) as connection:
        assert connection.execute("SELECT state FROM afo_work_orders").fetchall() == [("QUEUED",)]
        assert connection.execute("SELECT COUNT(*) FROM afo_attempts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM afo_commands_outbox").fetchone()[0] == 0
    assert {path.name: sha256_file(path) for path in worker.iterdir() if path.is_file()} == worker_files
    assert {name: sha256_file(path) for name, path in manifests.items()} == prepared_files == native["files"]
    assert sha256_file(journal) == original_hash
    for fabro in (primary, peer):
        inventory = fabro[4].run_inventory()
        assert inventory.fresh() and not inventory.rows
    return {"schema": "forge-c/private-native-journal-custody-proof/1", "source_revision": native["factory_revision"],
            "order_id": order_id, "input_receipt": native["input_receipt"], "journal_sha256": original_hash,
            "replacement_refusal": replacement_refusal, "expiry_refusal": expiry_refusal,
            "prepared_files_unchanged": len(prepared_files),
            "worker_records_unchanged": len(worker_files), "original_runs": 0, "peer_runs": 0,
            "afo_attempts": 0, "afo_outbox": 0}


def observe_unstopped_pre_send_authority(root, request, journal):
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.private_pre_send_closure import FENCED, _project_closure, _read_predecessor, _sample_ended_authority

    def observe():
        with prepared._retained_historical_custody(root, REPO_ROOT, request) as custody:
            revision = prepared._revision(os.fstat(custody.fd))
            queue = Path(f"/proc/self/fd/{custody.owner.directory}") / "private-prepared.sqlite3"
            with (prepared._private_connection(queue, revision[:2], readonly=True) as reader,
                  prepared._retained_private_journal(custody.journal) as cre):
                reader.execute("BEGIN")
                version = custody.owner._check_queue(reader, custody.marker)
                assert version == 10 and custody.control["mode"] == "RUNNING"
                projection = _read_predecessor(custody, reader, cre, version)
                authority = _sample_ended_authority(custody, projection, FIXTURE_WORKER_GRANT)
                record, audit_sha = _project_closure(custody, projection, authority)
                assert rehearse_pre_send_memory_projection(custody, reader, cre, record, audit_sha, booked=False)["rollback"]
                custody.verify(revision)
                return json.loads(record)

    def expect_active_refusal():
        try:
            observe()
        except Refused as exc:
            assert exc.code == FENCED, exc.code
        else:
            raise AssertionError("active authority produced an ended closure")

    cutoff = prepared._milliseconds_utc(json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"])
    frontier = cutoff - timedelta(microseconds=1)

    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return frontier.astimezone(tz)

    before_queue = sha256_file(root / "conductor/private-prepared.sqlite3")
    before_cre = sha256_file(journal)
    with patch.object(prepared, "datetime", FixtureClock):
        expect_active_refusal()
        unrelated = root / "authority/revoked.txt"
        assert not unrelated.exists()
        unrelated.write_text("fixture-unrelated-worker\n")
        try:
            expect_active_refusal()
            frontier = cutoff
            unrelated_expired = observe()
            assert unrelated_expired["ended_cause"]["kind"] == "EXPIRED"
        finally:
            unrelated.unlink()
        frontier = cutoff
        expired = observe()
        assert expired["ended_cause"]["kind"] == "EXPIRED" and expired["ended_cause"]["product_deadline_epoch"] is None
        assert expired["worker_authority"]["ref"] == FIXTURE_WORKER_GRANT
        assert expired["worker_authority"]["policy"]["mode"] == "ACTIVE"
        revocations = root / "authority/revoked.txt"
        assert not revocations.exists()
        revocations.write_text(FIXTURE_WORKER_GRANT + " # signed test worker\n")
        try:
            revoked = observe()
            assert revoked["ended_cause"]["kind"] == "REVOKED"
            assert revoked["ended_cause"]["revocations"] == {"worker": sha256_file(revocations)}
        finally:
            revocations.unlink()
    assert sha256_file(root / "conductor/private-prepared.sqlite3") == before_queue and sha256_file(journal) == before_cre
    return {"pre_send_prepared_cutoff_boundary": True, "pre_send_revocation_precedence": True,
            "pre_send_unrelated_revocation_refused": True,
            "pre_send_unrelated_revocation_did_not_block_expiry": True,
            "pre_send_historical_worker_mode": "ACTIVE"}


def observe_ended_pre_send_baseline(root, request, envelope, detail, journal, expected_version, *,
                                    has_effect=False, booked=False, dispatched=False, successor_us=None):
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.private_pre_send_closure import (FENCED, _project_closure, _read_predecessor,
                                                            _sample_ended_authority)

    protected = _historical_fingerprint(root, detail, journal, envelope)
    launch = root / "intake/launch.json"
    sealed = json.loads(launch.read_bytes())
    assert sealed["schema"] == prepared.PRIVATE_PREPARED_MANIFEST_V2
    with prepared._retained_historical_custody(root, REPO_ROOT, request) as custody:
        assert custody.control["mode"] == "STOPPED" and custody.control["epoch"] > custody.owner.evidence.operations_epoch
        revision = prepared._revision(os.fstat(custody.fd))
        queue = Path(f"/proc/self/fd/{custody.owner.directory}") / "private-prepared.sqlite3"
        try:
            with (prepared._private_connection(queue, revision[:2], readonly=True) as reader,
                  prepared._retained_private_journal(custody.journal) as cre):
                reader.execute("BEGIN")
                version = custody.owner._check_queue(reader, custody.marker)
                assert version == expected_version
                projection = _read_predecessor(custody, reader, cre, version)
                latest_us = projection.latest_original_us if successor_us is None else successor_us
                assert projection.latest_original_us == latest_us
                frontier = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=latest_us - 1)

                class WitnessedClock(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return frontier.astimezone(tz)

                with patch.object(prepared, "datetime", WitnessedClock):
                    try:
                        _sample_ended_authority(custody, projection, FIXTURE_WORKER_GRANT)
                    except Refused as exc:
                        assert exc.code == FENCED, exc.code
                    else:
                        raise AssertionError("an observer before the predecessor was accepted")
                    frontier += timedelta(microseconds=1)
                    authority = _sample_ended_authority(custody, projection, FIXTURE_WORKER_GRANT)
                    rechecked = _sample_ended_authority(custody, projection, FIXTURE_WORKER_GRANT, authority)
                raw, projected_sha = _project_closure(custody, projection, rechecked)
                prospective = json.loads(raw)
                assert prospective["ended_cause"]["kind"] == "STOP" and prospective["worker_authority"] is None
                assert prospective["ended_cause"] == authority.cause == rechecked.cause
                expected_fields = {
                    "schema", "order_id", "manifest_sha256", "envelope_sha256", "predecessor_version",
                    "order_version", "order_sha256", "operations_epoch", "prior_events_sha256", "journal_id",
                    "attempt_scope_id", "ended_cause", "recorded_at", "claim", "reservation", "product_policy",
                    "worker_authority", "binding", "receipt_directory_id",
                }
                assert digest(prospective) == projected_sha and prospective.keys() == expected_fields
                current = reader.execute("SELECT * FROM afo_work_orders").fetchone()
                assert prospective["order_sha256"] == digest(dict(current))
                assert prospective["schema"] == "forge-c/private-pre-send-closure/1"
                assert prospective["order_id"] == current["order_id"]
                assert prospective["order_version"] == current["version"] and prospective["predecessor_version"] == version
                assert prospective["attempt_scope_id"] == current["order_id"] + "-a1"
                assert prospective["manifest_sha256"] == request["manifest_sha256"]
                assert prospective["envelope_sha256"] == digest(request)
                assert prospective["operations_epoch"] == sealed["operations"]["epoch"]
                assert prospective["journal_id"] == [journal.stat().st_dev, journal.stat().st_ino]
                stages = detail / "stages"
                assert prospective["receipt_directory_id"] == ([stages.stat().st_dev, stages.stat().st_ino]
                                                                  if stages.is_dir() else None)
                lifecycle = reader.execute("SELECT seq,event_id,occurred_utc,type,order_id,attempt_id,record"
                                           " FROM afo_lifecycle_events ORDER BY seq")
                assert prospective["prior_events_sha256"] == digest([dict(row) for row in lifecycle])
                for label, table in (("attempt", "afo_attempts"), ("command", "afo_commands_outbox")):
                    row = reader.execute(f"SELECT * FROM {table}").fetchone()
                    assert (row is None) == (prospective["claim"] is None) == (version == 10)
                    if row is not None:
                        assert prospective["claim"][f"{label}_sha256"] == digest(dict(row))
                        assert prospective["claim"][f"{label}_id"] == row[f"{label}_id"]
                if prospective["claim"] is not None:
                    accepted_claim = reader.execute("SELECT record,sha256 FROM afo_execution_evidence WHERE kind=?",
                                                     (prepared.PRIVATE_CLAIM_KIND,)).fetchone()
                    assert prospective["claim"]["claim_sha256"] == accepted_claim["sha256"]
                    assert prospective["claim"]["nonce"] == json.loads(accepted_claim["record"])["nonce"]
                    assert prospective["claim"]["scheduler_epoch"] == current["fencing_epoch"]
                assert (prospective["reservation"] is not None) == booked
                if booked:
                    reservation = prospective["reservation"]
                    booked_job = reader.execute("SELECT job_id FROM afo_product_jobs").fetchone()[0]
                    owner_epoch = reader.execute("SELECT epoch FROM afo_resource_ownership").fetchone()[0]
                    original_execution = json.loads(reader.execute("SELECT record FROM afo_execution_liveness").fetchone()[0])
                    assert (reservation["job_id"], reservation["lease_epoch"], reservation["execution_revision"]) == (
                        booked_job, owner_epoch, original_execution["revision"],
                    )
                    for label, table in (("execution", "afo_execution_liveness"), ("inference", "afo_resource_ownership")):
                        assert reservation[f"{label}_sha256"] == digest(dict(reader.execute(f"SELECT * FROM {table}").fetchone()))
                    intent = reader.execute("SELECT sha256 FROM afo_execution_evidence WHERE kind=?",
                                            (prepared._DISPATCH_INTENT_KIND,)).fetchone()
                    assert (intent is not None) == dispatched
                    assert reservation["intent_sha256"] == (intent[0] if intent else None)
                    transfer = reader.execute("SELECT sha256 FROM afo_execution_evidence WHERE kind GLOB ?"
                                              " ORDER BY length(kind) DESC,kind DESC LIMIT 1",
                                              (prepared.PRIVATE_SEND_FENCE_PREFIX + "*",)).fetchone()
                    assert (transfer is not None) == (version == 12)
                    assert reservation["send_fence_sha256"] == (transfer[0] if transfer else None)
                assert prospective["binding"] is None
                if stages.is_dir():
                    stage_entry = stages / "unexpected.json"
                    stage_entry.write_bytes(b"{}")
                    remove_stage_entry = stage_entry.unlink
                else:
                    stages.mkdir(mode=0o700)
                    remove_stage_entry = stages.rmdir
                try:
                    projection.verify_files()
                except Refused:
                    pass
                else:
                    raise AssertionError("a changed receipt directory was accepted")
                finally:
                    remove_stage_entry()
                memory_projection = rehearse_pre_send_memory_projection(custody, reader, cre, raw, projected_sha, booked=booked)
        except RecoveryError as exc:
            assert has_effect and str(exc) == "PRIVATE_LAUNCH_HISTORY_CONFLICT", str(exc)
            observed = None
            memory_projection = None
        else:
            assert not has_effect and (projection.claim is None) == (version == 10)
            assert projection.order["order_id"] == custody.owner.evidence.order_id
            assert projection.order["state"] == ("QUEUED" if version == 10 else "ADMITTED")
            observed = {"claim": projection.claim is not None, "reservation": projection.reservation is not None,
                        "dispatch_intent": bool(projection.reservation and projection.reservation["intent_sha256"]),
                        "transfer": bool(projection.reservation and projection.reservation["send_fence_sha256"]),
                        "binding": projection.binding["state"] if projection.binding else None,
                        "stop_projection_sha256": projected_sha}
        custody.verify(revision)
        if not has_effect:
            projection.verify_files()
    assert _historical_fingerprint(root, detail, journal, envelope) == protected
    return {"prepared_manifest_schema": sealed["schema"], "ended_predecessor_version": expected_version,
            "ended_same_source_custody_verified": True, "ended_cre_attempt_namespace_absent": not has_effect,
            "ended_predecessor_preserved": True, "ended_predecessor_projection": observed,
            "ended_stages_change_refused": not has_effect, "ended_memory_projection": memory_projection}


def rehearse_pre_send_memory_projection(custody, original_reader, cre, raw, sha, *, booked):
    from forge_factory.afo.private_pre_send_closure import FENCED, _commit_projection, _restore_terminal_rows, _verify_closed
    from forge_factory.afo.mission_ledger import MissionLedger
    from forge_factory.afo.private_pre_send_schema import VERSION

    receipt = json.loads(raw)
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        connection.row_factory = sqlite3.Row
        connection.deserialize(original_reader.serialize())
        before = connection.serialize()
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("BEGIN EXCLUSIVE")
        Store._migrate(connection, through=VERSION)
        store = Store(Path("fixture-unused"), _prepared_connection=connection)
        if receipt["predecessor_version"] == 12:
            wrong_transfer = {**receipt, "reservation": {**receipt["reservation"], "send_fence_sha256": "0" * 64}}
            try:
                _commit_projection(store, connection, canonical(wrong_transfer), digest(wrong_transfer))
            except sqlite3.IntegrityError as exc:
                assert str(exc) == FENCED, exc
            else:
                raise AssertionError("a contradictory transfer digest satisfied the closure SQL")
        _commit_projection(store, connection, raw, sha)
        order = connection.execute("SELECT state,version FROM afo_work_orders").fetchone()
        assert tuple(order) == ("BLOCKED", receipt["order_version"] + 1)
        _, checked, checked_sha = _verify_closed(custody, connection, cre, FIXTURE_WORKER_GRANT)
        assert (checked, checked_sha) == (receipt, sha)
        restored = _restore_terminal_rows(connection, receipt, sha)
        for field, table in (("order", "afo_work_orders"), ("attempt", "afo_attempts"), ("command", "afo_commands_outbox"),
                             ("execution", "afo_execution_liveness"), ("inference", "afo_resource_ownership")):
            row = original_reader.execute(f"SELECT * FROM {table}").fetchone()
            assert getattr(restored, field) == (dict(row) if row is not None else None)
        assert len(restored.lifecycle) == (6 if receipt["claim"] is not None else 2)
        command = connection.execute("SELECT state,attempts,ack_ref FROM afo_commands_outbox").fetchone()
        attempt = connection.execute("SELECT state FROM afo_attempts").fetchone()
        if receipt["claim"] is None:
            assert command is None and attempt is None
        else:
            assert tuple(command) == ("QUARANTINED", 1, None) and attempt[0] == "FAILED"
        owner = connection.execute("SELECT holder,epoch FROM afo_resource_ownership").fetchone()
        if booked:
            assert tuple(owner) == (None, receipt["reservation"]["lease_epoch"] + 1)
            execution = json.loads(connection.execute("SELECT record FROM afo_execution_liveness").fetchone()[0])
            assert (execution["execution_liveness"], execution["resource_lease"], execution["task_outcome"]) == (
                "NOT_STARTED", "RELEASED", "BLOCKED",
            )
            booked_id = receipt["reservation"]["job_id"]
            original_owner = dict(original_reader.execute("SELECT * FROM afo_resource_ownership").fetchone())
            proof = json.loads(connection.execute("SELECT record FROM afo_execution_evidence"
                                                 " WHERE job_id=? AND kind='QUIESCENCE'", (booked_id,)).fetchone()[0])
            try:
                MissionLedger(store)._release_inference_in(
                    connection, booked_id, proof, original_owner=original_owner, pre_send=receipt,
                )
            except Refused as exc:
                assert exc.code == FENCED, exc.code
            else:
                raise AssertionError("an already released inference slot was released again")
            assert tuple(connection.execute("SELECT holder,epoch FROM afo_resource_ownership").fetchone()) == tuple(owner)
        else:
            assert owner is None
        try:
            _commit_projection(store, connection, raw, sha)
        except Refused as exc:
            assert exc.code == FENCED, exc.code
        else:
            raise AssertionError("an already applied projection was applied again")
        assert connection.execute("SELECT COUNT(*) FROM afo_request_ledger").fetchone()[0] == 0
        connection.execute("ROLLBACK")
        assert connection.serialize() == before
    return {"rollback": True, "booked_slot_released_once": booked, "duplicate_rejected": True}


def observe_pre_send_binding_states(root, request, workspace, journal, successor_us):
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.private_pre_send_closure import _project_closure, _read_predecessor, _sample_ended_authority

    database = root / "conductor/private-prepared.sqlite3"
    original = (sha256_file(database), sha256_file(journal))
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as reader:
        job = json.loads(reader.execute("SELECT record FROM afo_product_jobs").fetchone()[0])
    fields = ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")
    raw = canonical({name: job[name] for name in fields})
    run_directory = workspace / ".forge-run"
    created_directory = not run_directory.exists()
    if created_directory:
        run_directory.mkdir(mode=0o700)
    staged = run_directory / ".durable-binding.pending"
    final = run_directory / "durable-binding.json"
    moved = run_directory / ".fixture-moved-binding"
    assert not any(path.exists() for path in (staged, final, moved))
    frontier = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=successor_us)

    class BindingClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return frontier.astimezone(tz)

    try:
        staged.write_bytes(raw)
        staged.chmod(0o400)
        for state in ("STAGED", "LINKED", "PUBLISHED"):
            if state == "LINKED":
                os.link(staged, final)
            if state == "PUBLISHED":
                staged.unlink()
            name = final if final.exists() else staged
            info = name.stat()
            with prepared._retained_historical_custody(root, REPO_ROOT, request) as custody:
                revision = prepared._revision(os.fstat(custody.fd))
                queue = Path(f"/proc/self/fd/{custody.owner.directory}") / "private-prepared.sqlite3"
                with (prepared._private_connection(queue, revision[:2], readonly=True) as reader,
                      prepared._retained_private_journal(custody.journal) as cre):
                    reader.execute("BEGIN")
                    version = custody.owner._check_queue(reader, custody.marker)
                    assert version == 12
                    projection = _read_predecessor(custody, reader, cre, version)
                    assert projection.binding == {"state": state, "id": [info.st_dev, info.st_ino],
                                                  "sha256": sha256_bytes(raw)}
                    projection.verify_files()
                    with patch.object(prepared, "datetime", BindingClock):
                        authority = _sample_ended_authority(custody, projection, FIXTURE_WORKER_GRANT)
                        closure, closure_sha = _project_closure(custody, projection, authority)
                    assert rehearse_pre_send_memory_projection(custody, reader, cre, closure, closure_sha, booked=True)["rollback"]
                    if state == "PUBLISHED":
                        final.rename(moved)
                        final.write_bytes(raw)
                        final.chmod(0o400)
                        try:
                            projection.verify_files()
                        except Refused:
                            pass
                        else:
                            raise AssertionError("an identical binding on a different inode was accepted")
                        finally:
                            moved.replace(final)
                    custody.verify(revision)
    finally:
        for path in (staged, final, moved):
            path.unlink(missing_ok=True)
        if created_directory:
            run_directory.rmdir()
    assert (sha256_file(database), sha256_file(journal)) == original
    return {"pre_send_binding_states_verified": ["STAGED", "LINKED", "PUBLISHED"],
            "pre_send_binding_inode_replacement_refused": True}


def rehearse_file_pre_send_closure(root, primary, peer, data, outcome, *, failures, authority, binding_state,
                                    commit_fault, hold=False, negative_controls=False):
    workspace, detail, worker, intent, _, _, _ = data
    envelope = root / "operator-request.json"
    journal = root / "supervisor/incidents.sqlite3"
    queue = root / "conductor/private-prepared.sqlite3"
    rollback = queue.with_name(queue.name + "-journal")
    successor_second = outcome.get("successor_heartbeat_epoch", 0)
    with closing(sqlite3.connect(f"{queue.as_uri()}?mode=ro", uri=True)) as reader:
        job = reader.execute("SELECT record FROM afo_product_jobs").fetchone()
        order_id, = reader.execute("SELECT order_id FROM afo_work_orders").fetchone()
    booked = job is not None
    launch = json.loads((root / "intake/launch.json").read_bytes())
    run_directory = workspace / ".forge-run"
    staged = run_directory / ".durable-binding.pending"
    final = run_directory / "durable-binding.json"
    if binding_state is not None:
        assert booked and not staged.exists() and not final.exists()
        reservation = json.loads(job[0])
        fields = ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")
        binding = {name: reservation[name] for name in fields}
        with _directory(run_directory) as directory:
            if binding_state == "PUBLISHED":
                assert product_job.install(workspace, binding, run_directory_fd=directory)
            else:
                operation = "link" if binding_state == "STAGED" else "unlink"
                with patch.object(os, operation, side_effect=InterruptedError("fixture binding publication stopped")) as boundary:
                    try:
                        product_job.install(workspace, binding, run_directory_fd=directory)
                    except InterruptedError:
                        assert boundary.call_count == 1
                    else:
                        raise AssertionError("binding publication did not reach the requested interruption")
        assert staged.exists() == (binding_state != "PUBLISHED")
        assert final.exists() == (binding_state != "STAGED")

    def fingerprint():
        scope = _historical_fingerprint(root, detail, journal, envelope)
        for path in (queue, journal, worker / swe3_preflight_cohort.MARKER):
            if path.exists():
                info = path.stat()
                scope[path] = (scope[path], info.st_dev, info.st_ino, info.st_mode, info.st_nlink)
        for path in (staged, final, detail / "stages", root / "authority/revoked.txt", root / "authority/product/revoked.txt",
                     root / "authority/afo.yaml", root / "authority/product/afo.yaml"):
            if path.exists():
                info = path.stat()
                scope[path] = (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_ctime_ns,
                               tuple(sorted(os.listdir(path))) if path.is_dir() else sha256_file(path))
            else:
                scope[path] = None
        return scope

    child = """
import os
import socket
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from forge_factory.afo import conductor, private_pre_send_closure as closure
from forge_factory.afo import private_prepared_launch as prepared
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.afo.queue import Store

root, envelope, grant, stage, timestamp = sys.argv[1:]
def no_network(*args, **kwargs):
    os._exit(99)
socket.socket.connect = no_network
socket.socket.connect_ex = no_network

if timestamp != "real":
    simulated = datetime.fromisoformat(timestamp)
    class ClosedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return simulated.astimezone(tz)
    prepared.datetime = ClosedClock

if stage in ("before-migrate", "after-migrate"):
    migrate = Store._migrate_private_pre_send_in
    def interrupt(*args, **kwargs):
        if stage == "after-migrate":
            migrate(*args, **kwargs)
        os._exit(90 if stage == "before-migrate" else 91)
    Store._migrate_private_pre_send_in = interrupt
elif stage == "after-release":
    release = MissionLedger._release_pre_send_owner_in
    def interrupt(*args, **kwargs):
        release(*args, **kwargs)
        os._exit(92)
    MissionLedger._release_pre_send_owner_in = interrupt
elif stage == "after-commit":
    write = closure._write_closed
    def interrupt(*args, **kwargs):
        write(*args, **kwargs)
        os._exit(93)
    closure._write_closed = interrupt
elif stage == "ack-io":
    from contextlib import contextmanager
    transaction = prepared._ParkedIntake._existing_transaction
    @contextmanager
    def interrupt(*args, **kwargs):
        capture = kwargs["capture_commit"]
        def capture_then_fail():
            capture()
            raise OSError("fixture: acknowledgment lost immediately after SQLite commit")
        kwargs["capture_commit"] = capture_then_fail
        with transaction(*args, **kwargs) as result:
            yield result
    prepared._ParkedIntake._existing_transaction = interrupt
elif stage == "final-clock-regression":
    from contextlib import contextmanager
    transaction = prepared._ParkedIntake._existing_transaction
    @contextmanager
    def interrupt(*args, **kwargs):
        authorize = kwargs["authorize_commit"]
        def authorize_after_regression():
            class RegressedClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime(2000, 1, 1, tzinfo=UTC).astimezone(tz)
            prepared.datetime = RegressedClock
            authorize()
        kwargs["authorize_commit"] = authorize_after_regression
        with transaction(*args, **kwargs) as result:
            yield result
    prepared._ParkedIntake._existing_transaction = interrupt
elif stage in ("read-only", "old-reader"):
    connect = prepared._private_connection
    def require_readonly(*args, **kwargs):
        if not kwargs.get("readonly"):
            os._exit(98)
        return connect(*args, **kwargs)
    prepared._private_connection = require_readonly

action = "--settle-ended-private-native" if stage == "old-reader" else "--close-ended-private-before-send"
raise SystemExit(conductor.main(["--private-prepared-root", root, "--private-envelope", envelope,
                                "--private-worker-grant", grant, "--max-cycles", "1",
                                action]))
"""

    sample = datetime.fromtimestamp(successor_second + 1, UTC) if successor_second else None

    def invoke(stage, expected, *, at=None):
        fixed = at if at is not None else sample
        executable = [sys.executable, "-B", "-X", f"pycache_prefix={root / 'empty-bytecode'}"]
        run = subprocess.run(executable + ["-c", child, str(root), str(envelope), FIXTURE_WORKER_GRANT,
                                          stage, fixed.isoformat() if fixed is not None else "real"], cwd=REPO_ROOT, capture_output=True,
                             text=True, timeout=90, check=False)
        assert run.returncode == expected, (stage, run.returncode, run.stdout, run.stderr)
        return json.loads(run.stdout) if run.stdout else None

    held = {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_SETTLEMENT_FENCED"}
    before = fingerprint()
    refusals = {}
    if negative_controls:
        from forge_factory.reliability import events as cre_events
        from forge_factory.reliability.recovery import _PRIVATE_LAUNCH_PREFIX

        assert authority == "stop" and not hold and binding_state is None
        attempt = order_id + "-a1"
        nonce = json.loads(job[0])["nonce"] if booked else "1" * 32
        alternate_nonce = "3" * 32 if nonce != "3" * 32 else "4" * 32
        key = _PRIVATE_LAUNCH_PREFIX + attempt + ":" + nonce

        def verify_refused(label):
            disturbed = fingerprint()
            assert invoke("read-only", 2) == held
            assert fingerprint() == disturbed
            refusals[label] = "read-only refusal; disturbed image preserved"

        def append_event(connection, event, raw=None):
            connection.execute("INSERT INTO cre_events(event_id,type,ts_utc,record) VALUES (?,?,?,?)",
                               (event["event_id"], event["type"], event["ts_utc"], raw or canonical(event).decode()))

        def event_for(label, correlation):
            return cre_events.build("cre.side_effect", label,
                                    {"op_class": "artifact_upload", "replay_class": "NON_REPLAYABLE", "state": "PENDING"},
                                    policy_sha256=load_cre_policy().sha256, correlation_id=correlation)

        def cre_mutation(label, mutate):
            saved = journal.read_bytes()
            try:
                with closing(sqlite3.connect(journal)) as connection:
                    mutate(connection)
                    connection.commit()
                verify_refused(label)
            finally:
                journal.write_bytes(saved)
            assert journal.read_bytes() == saved and fingerprint() == before

        orphan = cre_events.build(
            "cre.side_effect", key + "|pending",
            {"op_class": "workorder_launch", "replay_class": "NON_REPLAYABLE", "state": "PENDING", "receipt_kind": "pending"},
            policy_sha256=load_cre_policy().sha256, correlation_id=key, evidence_sha256="a" * 64,
        )
        cre_mutation("orphan-original-audit", lambda connection: append_event(connection, orphan))
        if booked:
            mismatched = event_for("fixture-unrelated-event", "fixture-unrelated-event")
            mismatched["event_id"] = cre_events.event_id("cre.side_effect", key + "|pending")
            cre_mutation("derived-audit-id-with-foreign-correlation", lambda connection: append_event(connection, mismatched))
        duplicate = event_for("fixture-duplicate-audit", "fixture-duplicate-audit")
        duplicate_raw = '{"correlation_id":"fixture-alternate",' + canonical(duplicate).decode()[1:]
        cre_mutation("duplicate-key-audit", lambda connection: append_event(connection, duplicate, duplicate_raw))
        alternate_key = _PRIVATE_LAUNCH_PREFIX + attempt + ":" + alternate_nonce
        cre_mutation("same-attempt-alternate-nonce", lambda connection: connection.execute(
            "INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
            (alternate_key, "workorder_launch", "NON_REPLAYABLE", "PENDING", utc_now(),
             canonical({"kind": "pending", "binding_sha256": "a" * 64}).decode())))

        preserved_journal = journal.with_name("fixture-original-journal.sqlite3")
        journal.rename(preserved_journal)
        shutil.copyfile(preserved_journal, journal)
        journal.chmod(0o600)
        try:
            verify_refused("foreign-journal-inode")
        finally:
            journal.unlink()
            preserved_journal.rename(journal)
        assert fingerprint() == before

        def file_mutation(label, path, raw):
            original_raw = path.read_bytes()
            path.write_bytes(raw)
            try:
                verify_refused(label)
            finally:
                path.write_bytes(original_raw)

        launch_path = root / "intake/launch.json"
        changed = json.loads(launch_path.read_bytes())
        changed["native"]["factory_revision"] = "0" * 40
        file_mutation("foreign-prepared-source", launch_path, canonical(changed))

        if booked:
            assert not staged.exists() and not final.exists()
            reservation = json.loads(job[0])
            fields = ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")
            staged.write_bytes(canonical({field: reservation[field] for field in fields}))
            staged.chmod(0o600)
            try:
                verify_refused("unsealed-binding-stage")
            finally:
                staged.unlink()
            final.write_bytes(b"{}")
            final.chmod(0o400)
            try:
                verify_refused("wrong-published-binding")
            finally:
                final.unlink()
            original_policy = root / "authority/product/afo.yaml"
            moved_policy = original_policy.with_name("fixture-original-policy.yaml")
            original_policy.rename(moved_policy)
            try:
                verify_refused("unavailable-original-product-policy")
            finally:
                moved_policy.rename(original_policy)
            for label, statement in (
                ("foreign-inference-holder", "UPDATE afo_resource_ownership SET holder='foreign' WHERE resource='inference'"),
                ("generation-owner", "INSERT INTO afo_resource_ownership VALUES ('generation','other',1,'{}')"),
                ("request-owner", "INSERT INTO afo_request_ledger VALUES ('other','other','other','RESERVED','{}')"),
            ):
                saved = queue.read_bytes()
                try:
                    with closing(sqlite3.connect(queue)) as connection:
                        try:
                            cursor = connection.execute(statement)
                            assert cursor.rowcount == 1
                            connection.commit()
                        except sqlite3.IntegrityError:
                            connection.rollback()
                            assert queue.read_bytes() == saved
                            refusals[label] = "signed queue SQL guard refused mutation"
                        else:
                            verify_refused(label)
                finally:
                    if queue.read_bytes() != saved:
                        queue.write_bytes(saved)
        stages = detail / "stages"
        made_directory = not stages.exists()
        if made_directory:
            stages.mkdir(mode=0o700)
        unexpected = stages / "intake.json"
        assert not unexpected.exists()
        unexpected.write_bytes(b"{}")
        try:
            verify_refused("unexpected-intake-receipt")
        finally:
            unexpected.unlink()
            if made_directory:
                stages.rmdir()
        intent.set("RUNNING", actor="fixture", reason="supersede pre-send closure STOP")
        verify_refused("superseding-running-intent")
        intent.set("STOPPED", actor="fixture", reason="new authorized pre-send closure STOP")
        # A well-formed unrelated effect and audit must survive closure exactly.
        with closing(sqlite3.connect(journal)) as connection:
            audit = cre_events.build("cre.retry_decided", "fixture-unrelated-retry", {"allowed": False},
                                     policy_sha256=load_cre_policy().sha256, correlation_id="fixture-unrelated-upload")
            append_event(connection, audit)
            connection.execute("INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
                               ("fixture-unrelated-upload", "artifact_upload", "NON_REPLAYABLE", "PENDING", audit["ts_utc"], None))
            unrelated_attempt = "afo-" + ("a" * 16 if order_id != "afo-" + "a" * 16 else "b" * 16) + "-a1"
            unrelated_key = _PRIVATE_LAUNCH_PREFIX + unrelated_attempt + ":" + "b" * 32
            unrelated_sha = "c" * 64
            unrelated_event = cre_events.build(
                "cre.side_effect", unrelated_key + "|pending",
                {"op_class": "workorder_launch", "replay_class": "NON_REPLAYABLE", "state": "PENDING", "receipt_kind": "pending"},
                policy_sha256=load_cre_policy().sha256, correlation_id=unrelated_key, evidence_sha256=unrelated_sha,
            )
            append_event(connection, unrelated_event)
            connection.execute("INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
                               (unrelated_key, "workorder_launch", "NON_REPLAYABLE", "PENDING", unrelated_event["ts_utc"],
                                canonical({"kind": "pending", "binding_sha256": unrelated_sha}).decode()))
            connection.commit()
        before = fingerprint()
        refusals["unrelated-cre-effect-and-audit"] = "retained in original closure journal"
        refusals["unrelated-private-attempt-effect-and-audit"] = "retained in original closure journal"
    if hold:
        assert invoke("read-only", 2) == held
        assert fingerprint() == before
        return {"v16_file_pending_refused_before_writer": True}
    retired_list = None
    unrelated_revocation = None
    if authority.startswith("expire"):
        window_us = launch["expires_epoch_ms"] * 1000
        if authority == "expire-booked":
            assert booked
            deadline = Fraction(json.loads(job[0])["deadline_epoch"]) * 1_000_000
            deadline_us = math.ceil(deadline)
            assert deadline_us < window_us
            window_us = deadline_us
        sample = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=window_us)
        assert invoke("read-only", 2, at=sample - timedelta(microseconds=1)) == held
        assert fingerprint() == before
        worker_policy = root / "authority/afo.yaml"
        policy_bytes = worker_policy.read_bytes()
        alternate_policy = yaml.safe_load(policy_bytes)
        alternate_policy["mode"] = "PILOT" if alternate_policy["mode"] == "ACTIVE" else "ACTIVE"
        assert not policy.schema_errors(alternate_policy) and not policy.floor_violations(alternate_policy)
        assert digest(alternate_policy) != digest(yaml.safe_load(policy_bytes))
        worker_policy.write_text(yaml.safe_dump(alternate_policy))
        try:
            disturbed = fingerprint()
            assert invoke("read-only", 2) == held
            assert fingerprint() == disturbed
            refusals["altered-worker-policy"] = "read-only refusal; disturbed image preserved"
        finally:
            worker_policy.write_bytes(policy_bytes)
        unrelated_revocation = root / "authority/revoked.txt"
        assert not unrelated_revocation.exists()
        unrelated_revocation.write_text("AUTH-UNRELATED-FIXTURE\n")
        before = fingerprint()
        assert invoke("read-only", 2, at=sample - timedelta(microseconds=1)) == held
        assert fingerprint() == before
        enrollment = worker / swe3_preflight_cohort.MARKER
        saved = enrollment.read_bytes()
        for field in ("policy", "operations_lock"):
            malformed = json.loads(saved)
            historical = malformed["historical"]
            historical[field] = 1 if field == "policy" else [float(component) for component in historical[field]]
            enrollment.write_bytes(canonical(malformed) + b"\n")
            try:
                current = fingerprint()
                assert invoke("read-only", 2) == held
                assert fingerprint() == current
            finally:
                enrollment.write_bytes(saved)
    elif authority.startswith("revoke"):
        assert invoke("read-only", 2) == held
        assert fingerprint() == before
        product = authority == "revoke-product"
        retired_list = root / ("authority/product/revoked.txt" if product else "authority/revoked.txt")
        ref = launch["request"]["authorization_ref"] if product else FIXTURE_WORKER_GRANT
        assert not retired_list.exists()
        retired_list.write_text(ref + " # fixture revokes enrolled authority\n")
        before = fingerprint()
    faults = {}
    if failures:
        assert invoke("final-clock-regression", 2) == held
        assert fingerprint() == before
        faults["final-clock-regression"] = "held without a durable change"
        for stage, code in (("before-migrate", 90), ("after-migrate", 91), ("after-release", 92)):
            if stage == "after-release" and not booked:
                continue
            assert invoke(stage, code) is None
            if stage != "before-migrate":
                assert rollback.read_bytes()[:12] == bytes(12)
            saved = fingerprint()
            assert all(saved[path] == sha for path, sha in before.items() if path != rollback)
            faults[stage] = saved[rollback]
        if commit_fault == "ack-io":
            assert invoke("ack-io", 2) == {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_COMMIT_UNKNOWN"}
            faults["ack-io"] = "commit acknowledgment unknown"
        else:
            assert invoke("after-commit", 93) is None
            faults["after-completed-write"] = "process exit before acknowledgment"
        acknowledgment = invoke("read-only", 0)
        assert acknowledgment["replayed"]
    else:
        acknowledgment = invoke("normal", 0)
        assert not acknowledgment["replayed"]
    assert acknowledgment["status"] == "PRIVATE_ORDER_CLOSED" and acknowledgment["disposition"] == "BLOCKED"
    assert not rollback.exists()
    after = fingerprint()
    assert all(after[path] == sha for path, sha in before.items() if path != queue)
    assert before[queue][1:] == after[queue][1:]
    assert invoke("old-reader", 2) == held
    assert fingerprint() == after
    rollback.write_bytes(bytes(1024))
    try:
        with_sidecar = fingerprint()
        assert invoke("read-only", 2) == held
        assert fingerprint() == with_sidecar
    finally:
        rollback.unlink()
    if binding_state is not None:
        names = [name for name in (staged, final) if name.exists()]
        preserved = run_directory / ".fixture-preserved-binding"
        saved = names[0].read_bytes()
        names[0].rename(preserved)
        for name in names[1:]:
            name.unlink()
        names[0].write_bytes(saved)
        names[0].chmod(0o400)
        for name in names[1:]:
            os.link(names[0], name)
        try:
            substituted = fingerprint()
            assert invoke("read-only", 2) == held
            assert fingerprint() == substituted
        finally:
            for name in names:
                name.unlink()
            preserved.rename(names[0])
            for name in names[1:]:
                os.link(names[0], name)
    with closing(sqlite3.connect(f"{queue.as_uri()}?mode=ro", uri=True)) as reader:
        assert reader.execute("SELECT max(version) FROM afo_schema_version").fetchone()[0] == 16
        assert reader.execute("SELECT order_id,state FROM afo_work_orders").fetchone() == (acknowledgment["order_id"], "BLOCKED")
        proof = reader.execute("SELECT record,sha256 FROM afo_execution_evidence"
                               " WHERE kind='PRIVATE_PREPARED_PRE_SEND_CLOSURE'").fetchone()
        stored = json.loads(proof[0])
        cause = "STOP" if authority == "stop" else ("EXPIRED" if authority.startswith("expire") else "REVOKED")
        assert stored["ended_cause"]["kind"] == cause
        if unrelated_revocation is not None:
            assert cause == "EXPIRED" and "revocations" not in stored["ended_cause"]
            assert unrelated_revocation.read_text() == "AUTH-UNRELATED-FIXTURE\n"
            refusals["unrelated-revocation-at-expiry"] = "read-only refusal before cutoff; exact expiry closure at cutoff"
        if retired_list is not None:
            assert stored["ended_cause"]["revocations"] == {authority.removeprefix("revoke-"): sha256_file(retired_list)}
        assert (stored["binding"]["state"] if stored["binding"] else None) == binding_state
        assert proof[1] == acknowledgment["closure_sha256"] == digest(stored)
        assert reader.execute("SELECT COUNT(*) FROM afo_lifecycle_events").fetchone()[0] == (8 if stored["claim"] else 3)
        assert reader.execute("SELECT COUNT(*) FROM afo_request_ledger").fetchone()[0] == 0
        lease = reader.execute("SELECT holder,epoch FROM afo_resource_ownership").fetchone()
        assert lease == ((None, stored["reservation"]["lease_epoch"] + 1) if booked else None)
    for fabro in (primary, peer):
        catalog = fabro[4].run_inventory()
        assert catalog.fresh() and not catalog.rows
    primary[0].terminate()
    primary[0].wait(timeout=15)
    intent.set("STOPPED", actor="fixture", reason="record a supported newer STOP after closure")
    snapshot = fingerprint()
    assert invoke("read-only", 0) == {**acknowledgment, "replayed": True}
    assert fingerprint() == snapshot
    intent.set("RUNNING", actor="fixture", reason="resume after proving one durable private closure")
    if retired_list is not None:
        retired_list.unlink()
    if unrelated_revocation is not None:
        unrelated_revocation.unlink()
    for path in (root / "authority/product/afo.yaml", root / "authority/afo.yaml", worker / swe3_preflight_cohort.MARKER):
        path.unlink()
    snapshot = fingerprint()
    assert invoke("read-only", 0) == {**acknowledgment, "replayed": True}
    assert fingerprint() == snapshot
    return {"v16_file_closure": acknowledgment, "v16_file_crash_faults": faults,
            "v16_file_replay_after_resume_and_offline": True, "v16_file_released_slot": booked,
            "v16_file_binding_state": binding_state, "v16_file_ended_cause": authority,
            "v16_file_old_reader_and_unknown_sidecar_refused": True,
            "v16_file_binding_substitution_refused": binding_state is not None,
            "v16_file_negative_controls": refusals}


def _private_stop_snapshot(root):
    queue = root / "conductor/private-prepared.sqlite3"
    with closing(sqlite3.connect(f"{queue.as_uri()}?mode=ro", uri=True)) as reader:
        return {name: reader.execute(f"SELECT * FROM {name}").fetchall() for name in (
            "afo_schema_version", "afo_work_orders", "afo_attempts", "afo_commands_outbox", "afo_execution_evidence",
            "afo_execution_liveness", "afo_resource_ownership", "afo_product_jobs", "afo_missions",
            "afo_mission_orders", "afo_mission_executions", "afo_leases", "afo_request_ledger")}


def _private_stop_sample(root, native):
    journal = root / "supervisor/incidents.sqlite3"
    with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as reader:
        row = reader.execute("SELECT receipt FROM cre_side_effects WHERE status='PENDING'").fetchone()
    if row is None:
        successor = native.get("successor_heartbeat_epoch", 0)
        return datetime.fromtimestamp(successor + 1, UTC) if successor else datetime.now(UTC) + timedelta(seconds=1)
    witness = json.loads(row[0])["launch_authority"]
    samples = [datetime.fromisoformat(witness["verified_at"])]
    for row in _private_stop_snapshot(root)["afo_execution_evidence"]:
        value = json.loads(row[2])
        if row[1].startswith("PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:"):
            samples.append(datetime.fromisoformat(value["reserved_at"]))
        elif row[1].startswith("PRIVATE_PREPARED_NATIVE_CANCEL_RESULT:") or row[1] == "PRIVATE_PREPARED_NATIVE_ADOPTION":
            samples.append(datetime.fromisoformat(value["recorded_at"]))
    return max(samples) + timedelta(seconds=1)


def _invoke_private_stop_cycle(root, envelope, native, *, actor, expected=0, fault="none"):
    sample = _private_stop_sample(root, native)
    child = '''
import json, os, socket, sqlite3, sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from forge_factory.afo import conductor, watchdog, operations, private_stop as stop, private_prepared_launch as prepared
from forge_factory.afo.private_native_cancellation import _read_history
from forge_factory.fabro.client import FabroClient

root, envelope, grant, actor, sample, fault = sys.argv[1:]
root = Path(root)
fixed = datetime.fromisoformat(sample)
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return fixed.astimezone(tz or UTC)
prepared.datetime = Clock
port = urlsplit(json.loads((root / "intake/launch.json").read_bytes())["fabro"]["base_url"]).port
destinations, posts, reached = [], [], []
def diagnostics():
    return {"fabro_connections": destinations.count("fabro"), "provider_connections": destinations.count("other"),
            "posts": posts, "fault_reached": fault in reached}
def interrupt(code):
    reached.append(fault)
    print(json.dumps(diagnostics()), file=sys.stderr, flush=True)
    os._exit(code)
def forbid(*args, **kwargs):
    raise AssertionError("Private stop entered an ordinary effect")
operations.recover = operations.recover_profile = operations.settle_shutdown = conductor.Conductor.run = watchdog.check = forbid
FabroClient.cancel = forbid
def checked_connection(operation):
    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            allowed = address[0] == "127.0.0.1" and address[1] == port
            destinations.append("fabro" if allowed else "other")
            assert allowed
        return operation(sock, address)
    return connect
socket.socket.connect = checked_connection(socket.socket.connect)
socket.socket.connect_ex = checked_connection(socket.socket.connect_ex)
post = FabroClient.bounded_cancel
def checked_post(self, run_id, *, timeout_s):
    queue = root / "conductor/private-prepared.sqlite3"
    with closing(sqlite3.connect(f"{queue.as_uri()}?mode=ro", uri=True)) as reader:
        reader.row_factory = sqlite3.Row
        version = reader.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0]
        history = _read_history(reader, version)
        assert version == 18 and history.last["run_id"] == run_id and history.acknowledged is None
        assert reader.execute("SELECT holder FROM afo_resource_ownership WHERE resource='inference'").fetchone()[0] == history.last["job_id"]
    posts.append(run_id)
    return post(self, run_id, timeout_s=timeout_s)
FabroClient.bounded_cancel = checked_post
if fault in ("before-projection", "after-projection", "projection-fsync"):
    write = operations.Intent._write_private_projection
    def projection(self, *args, **kwargs):
        if fault == "before-projection":
            interrupt(95)
        if fault == "projection-fsync":
            sync = os.fsync
            def directory_fault(fd):
                if fd == kwargs["dir_fd"]:
                    reached.append(fault)
                    raise OSError("fixture uncertain intent directory fsync")
                return sync(fd)
            os.fsync = directory_fault
            try:
                return write(self, *args, **kwargs)
            finally:
                os.fsync = sync
        write(self, *args, **kwargs)
        interrupt(96)
    operations.Intent._write_private_projection = projection
if fault == "after-queue-migration":
    from forge_factory.afo.queue import Store
    for method in ("_migrate_private_pre_send_in", "_migrate_private_cancel_terminal_in"):
        original_migration = getattr(Store, method)
        def stop_after_migration(self, *args, _migration=original_migration, **kwargs):
            _migration(self, *args, **kwargs)
            interrupt(94)
        setattr(Store, method, stop_after_migration)
if fault == "resume-between-actions":
    call = stop._call
    def resume(*args, **kwargs):
        result = call(*args, **kwargs)
        if args[0] == stop.CANCEL and result.get("status") == "TERMINAL_OBSERVED":
            operations.Intent(root / "authority/operations.json").set("RUNNING", actor="fixture", reason="supersede private STOP")
            reached.append(fault)
        return result
    stop._call = resume
arguments = ["--reconcile-private-stop", "--private-prepared-root", str(root), "--private-envelope", envelope,
             "--private-worker-grant", grant]
try:
    if actor == "conductor":
        result = conductor.main(arguments + ["--max-cycles", "1"])
    else:
        assert actor == "watchdog"
        result = watchdog.main(arguments)
finally:
    print(json.dumps(diagnostics()), file=sys.stderr)
raise SystemExit(result)
'''
    executable = [sys.executable, "-B", "-X", f"pycache_prefix={root / 'empty-bytecode'}"]
    run = subprocess.run(executable + ["-c", child, str(root), str(envelope), FIXTURE_WORKER_GRANT, actor, sample.isoformat(), fault],
                         cwd=REPO_ROOT, capture_output=True, text=True, timeout=90, check=False)
    reply = json.loads(run.stdout) if run.stdout else None
    trace = json.loads(run.stderr.splitlines()[-1]) if run.stderr.splitlines() and run.stderr.splitlines()[-1].startswith("{") else {}
    assert run.returncode == expected and trace["provider_connections"] == 0, (actor, fault, run.returncode, reply, trace, run.stderr[-1200:])
    assert fault == "none" or trace["fault_reached"], trace
    return reply, trace


def rehearse_private_stop_cycle(root, detail, journal, envelope, intent, primary, peer, native, *, case, release_gate=None):
    import httpx

    probe = load_probe("fabro-identity")
    peer_inventory = peer[4].run_inventory()
    if not peer_inventory.rows:
        with httpx.Client(base_url=peer[1], timeout=3, trust_env=False, headers={"Authorization": f"Bearer {peer[2]}"}) as api:
            _, peer_run = probe.marker(api, root / "private-stop-peer")
            assert not api.post(f"/api/v1/runs/{peer_run}/start").is_error
    else:
        assert len(peer_inventory.rows) == 1
        peer_run = peer_inventory.rows[0]["id"]

    ticks = []

    def invoke(actor, expected=0, fault="none"):
        reply, trace = _invoke_private_stop_cycle(root, envelope, native, actor=actor, expected=expected, fault=fault)
        ticks.append({"actor": actor, "reply": reply, "trace": trace, "fault": fault})
        return reply, trace

    if case == "unadopted-live":
        assert intent.read()["mode"] == "RUNNING"
        running = _historical_fingerprint(root, detail, journal, envelope)
        reply, trace = invoke("watchdog")
        assert reply["status"] == "PRIVATE_STOP_NOT_REQUESTED" and not trace["posts"] and trace["fabro_connections"] == 0
        assert _historical_fingerprint(root, detail, journal, envelope) == running
        sealed_envelope = envelope.read_bytes()
        forged = {**json.loads(sealed_envelope), "manifest_sha256": "0" * 64}
        envelope.write_bytes(canonical(forged))
        try:
            altered = _historical_fingerprint(root, detail, journal, envelope)
            reply, trace = invoke("conductor", 2)
            assert reply["status"] == "PRIVATE_STOP_ATTENTION" and not trace["posts"] and trace["fabro_connections"] == 0
            assert _historical_fingerprint(root, detail, journal, envelope) == altered
        finally:
            envelope.write_bytes(sealed_envelope)
        assert _historical_fingerprint(root, detail, journal, envelope) == running
    if intent.read()["mode"] != "STOPPED":
        intent.set("STOPPED", actor="fixture", reason="authenticated private STOP reconciliation")
    original = intent.read()
    assert original["effective_stop"] is False
    queue = root / "conductor/private-prepared.sqlite3"
    before = _private_stop_snapshot(root)
    protected = _historical_fingerprint(root, detail, journal, envelope)

    if case == "pending-empty":
        for actor in ("conductor", "watchdog"):
            reply, trace = invoke(actor, 2)
            assert reply == {"status": "PRIVATE_STOP_ATTENTION", "settled": False, "operation": "request_ended_private_cancel",
                             "action_result": {"status": "CANCEL_ATTENTION", "reason": "OBSERVATION_UNAVAILABLE",
                                               "ordinal": None, "run_id": None}}
            assert trace["fabro_connections"] > 0 and not trace["posts"]
        assert _private_stop_snapshot(root) == before and not intent.read()["effective_stop"]
        assert _historical_fingerprint(root, detail, journal, envelope) == protected
        settled = False
    else:
        if case in ("unadopted-live", "adopted-live"):
            reply, trace = invoke("conductor")
            assert reply["status"] == "PRIVATE_STOP_PENDING" and reply["action_result"]["status"] == "CANCEL_ACKNOWLEDGED"
            assert trace["posts"] == [native["native_run"]] and not intent.read()["effective_stop"]
            parked = _private_stop_snapshot(root)
            assert parked["afo_schema_version"][-1][0] == 18
            assert parked["afo_resource_ownership"] == before["afo_resource_ownership"]
            def native_terminal():
                candidate = primary[4].get_run(native["native_run"])
                return candidate if candidate["lifecycle"]["status"]["kind"] in {"succeeded", "failed"} else None
            probe.wait_for(native_terminal, primary[0])
            if release_gate is not None:
                release_gate()
            reply, trace = invoke("watchdog")
        elif case in ("before-projection", "after-projection", "projection-fsync"):
            expected_exit = {"before-projection": 95, "after-projection": 96, "projection-fsync": 2}[case]
            interrupted, trace = invoke("conductor", expected_exit, fault=case)
            assert not trace["posts"]
            if case == "projection-fsync":
                assert interrupted["status"] == "PRIVATE_STOP_ATTENTION" and not interrupted["settled"]
                assert interrupted["action_result"] == {"rejected": "PRIVATE_STOP_PROJECTION_UNVERIFIED"}
            else:
                assert interrupted is None
            published = case != "before-projection"
            assert intent.read()["effective_stop"] == published
            committed_intent_id = intent.path.stat().st_ino
            held_after_commit = _private_stop_snapshot(root)
            assert held_after_commit["afo_schema_version"][-1][0] == 16
            assert held_after_commit["afo_resource_ownership"][0][1] is None
            reply, trace = invoke("watchdog")
            assert _private_stop_snapshot(root) == held_after_commit
            if published:
                assert intent.path.stat().st_ino == committed_intent_id
        elif case in ("cold-pre-send", "cold-terminal"):
            interrupted, trace = invoke("conductor", 94, fault="after-queue-migration")
            assert interrupted is None and not trace["posts"]
            rollback = queue.with_name(queue.name + "-journal")
            assert rollback.read_bytes()[:12] == bytes(12)
            assert sha256_file(queue) == protected[queue] and _private_stop_snapshot(root) == before
            assert not intent.read()["effective_stop"]
            reply, trace = invoke("watchdog")
            assert not rollback.exists()
        elif case == "resume-race":
            reply, trace = invoke("conductor", 2, fault="resume-between-actions")
            assert reply["status"] == "PRIVATE_STOP_ATTENTION" and reply["action_result"] == {"rejected": "PRIVATE_STOP_SELECTION_CHANGED"}
            assert not trace["posts"] and _private_stop_snapshot(root) == before
            assert intent.read()["mode"] == "RUNNING" and not intent.read()["effective_stop"]
            original = intent.set("STOPPED", actor="fixture", reason="new authorized private STOP")
            reply, trace = invoke("watchdog")
        else:
            reply, trace = invoke("conductor")
        assert reply["status"] == "PRIVATE_STOP_SETTLED" and reply["settled"] and not trace["posts"], (case, reply, trace)
        after = _private_stop_snapshot(root)
        version = after["afo_schema_version"][-1][0]
        expected_version = {"parked": 16, "claimed": 16, "fenced": 16, "before-projection": 16, "after-projection": 16,
                            "projection-fsync": 16, "cold-pre-send": 16,
                            "unadopted-live": 19, "adopted-live": 19, "v18": 19, "cold-terminal": 19,
                            "terminal-success": 17, "terminal-failure": 17, "resume-race": 17}[case]
        assert version == expected_version
        current = intent.read()
        projection = current["stop_settlement"]
        assert current == {**original, "effective_stop": True, "stop_settlement": projection}
        assert projection.keys() == {"settled", "scope", "control_id", "operations_epoch", "order_id", "queue_version",
                                     "receipt_kind", "receipt_sha256", "disposition", "run_id"}
        assert projection["settled"] is True and projection["scope"] == "PRIVATE_PREPARED_NATIVE" and projection["queue_version"] == version
        assert projection["receipt_kind"] == ("PRE_SEND_CLOSURE" if version == 16 else "NATIVE_SETTLEMENT")
        assert projection["operations_epoch"] == original["epoch"] and projection["control_id"] == original["control_context"]["control_id"]
        assert projection["disposition"] == "BLOCKED" and projection["order_id"] == after["afo_work_orders"][0][0]
        action = reply["action_result"]
        assert projection["receipt_sha256"] == action.get("settlement_sha256", action.get("closure_sha256"))
        assert projection["run_id"] == action.get("run_id") == native.get("native_run")
        if before["afo_resource_ownership"]:
            owner, = before["afo_resource_ownership"]
            assert owner[0] == "inference"
            assert after["afo_resource_ownership"] == [("inference", None, owner[2] + 1, *owner[3:])]
        else:
            assert not after["afo_resource_ownership"]
        assert all(after[name] == before[name] for name in ("afo_product_jobs", "afo_missions", "afo_mission_orders",
                                                           "afo_mission_executions", "afo_leases", "afo_request_ledger"))
        completed = _historical_fingerprint(root, detail, journal, envelope)
        assert all(completed[path] == sha for path, sha in protected.items() if path not in (queue, intent.path))
        assert after["afo_execution_evidence"][:len(before["afo_execution_evidence"])] == before["afo_execution_evidence"]
        if case in ("terminal-success", "terminal-failure", "resume-race", "unadopted-live", "adopted-live", "v18", "cold-terminal"):
            expected_reason = {"terminal-failure": "workflow_error", "unadopted-live": "cancelled",
                               "adopted-live": "cancelled", "v18": "cancelled", "cold-terminal": "cancelled"}.get(case, "completed")
            terminal_row, = [row for row in after["afo_execution_evidence"] if row[1] == "NATIVE_TERMINAL"]
            assert json.loads(terminal_row[2])["native_reason"] == expected_reason
        intent_id = intent.path.stat().st_ino
        replay, trace = invoke("watchdog")
        assert replay["settled"] and replay["action_result"]["replayed"] and not trace["posts"] and trace["fabro_connections"] == 0
        assert intent.path.stat().st_ino == intent_id and intent.read() == current and _private_stop_snapshot(root) == after
        assert _historical_fingerprint(root, detail, journal, envelope) == completed
        settled = True
    def peer_terminal():
        candidate = peer[4].get_run(peer_run)
        return candidate if candidate["lifecycle"]["status"]["kind"] in {"succeeded", "failed"} else None
    peer_result = probe.wait_for(peer_terminal, peer[0])
    assert peer_result["lifecycle"]["status"]["kind"] == "succeeded" and not any(peer_result["usage"]["tokens"].values())
    if native.get("native_run"):
        native_result = primary[4].get_run(native["native_run"])
        assert not any(native_result["usage"]["tokens"].values())
    assert all(tick["trace"]["provider_connections"] == 0 and peer_run not in tick["trace"]["posts"] for tick in ticks)
    return {"private_stop_case": case, "private_stop_settled": settled, "private_stop_ticks": ticks,
            "private_stop_effective_stop": intent.read()["effective_stop"], "private_stop_zero_tokens": True,
            "private_stop_peer_terminal": "succeeded", "peer_runs": 1}


def replay_private_stop_offline(root, envelope, intent, native, primary):
    primary[0].terminate()
    primary[0].wait(timeout=15)
    original = _private_stop_snapshot(root), intent.path.read_bytes(), intent.path.stat().st_ino
    reply, trace = _invoke_private_stop_cycle(root, envelope, native, actor="watchdog")
    assert reply["status"] == "PRIVATE_STOP_SETTLED" and reply["action_result"]["replayed"]
    assert trace["fabro_connections"] == trace["provider_connections"] == 0 and not trace["posts"]
    assert (_private_stop_snapshot(root), intent.path.read_bytes(), intent.path.stat().st_ino) == original
    return {"private_stop_offline_replay": True}



def select_active_intake_process(instance, workspace, detail, profile_id):
    """Select only an exact native Python stage descended from our private server."""
    from forge_factory.fabro.private_observation import capture_stage_process, _stage_ancestor_record, _bounded_proc_read

    argv = swe3_order.stage_argv(detail, "intake", render_context=swe3_order.graph_render_context(profile_id),
                                private_preflight=True)
    expected = hashlib.sha256(b"\0".join(os.fsencode(arg) for arg in argv) + b"\0").hexdigest()
    image = os.stat(argv[0])
    cwd = workspace.stat()
    start = time.monotonic()
    boot = time.clock_gettime(time.CLOCK_BOOTTIME)

    def budget():
        if time.monotonic() - start >= 6 or time.clock_gettime(time.CLOCK_BOOTTIME) - boot >= 6:
            raise TimeoutError("Private descendant observation deadline")

    original = _stage_ancestor_record(instance.pid)
    if (original[2], original[3], original[4], original[6]) != (instance.boot_id, instance.start_ticks,
                                                            instance.uid, instance.network_namespace):
        raise RuntimeError("Private root process identity changed")
    while True:
        budget()
        pending = [(original, 0)]
        visited = set()
        matches = []
        incomplete = False
        while pending:
            budget()
            pinned, depth = pending.pop(0)
            pid = pinned[0]
            if pid in visited:
                continue
            visited.add(pid)
            if len(visited) > 65 or depth > 8:
                raise RuntimeError("Private descendant observation limit exceeded")
            try:
                if _stage_ancestor_record(pid) != pinned:
                    raise RuntimeError("Private descendant identity changed")
                children = set()
                for index, thread in enumerate(Path(f"/proc/{pid}/task").iterdir(), 1):
                    budget()
                    if index > 64:
                        raise RuntimeError("Private thread observation limit exceeded")
                    with (thread / "children").open("rb") as stream:
                        data = stream.read(4097)
                    if len(data) > 4096:
                        raise RuntimeError("Private child observation limit exceeded")
                    children.update(map(int, data.split()))
                if _stage_ancestor_record(pid) != pinned:
                    raise RuntimeError("Private descendant identity changed")
                if len({record[0] for record, _ in pending} | visited | children) > 65:
                    raise RuntimeError("Private descendant observation limit exceeded")
                for child in sorted(children):
                    budget()
                    record = _stage_ancestor_record(child)
                    if record[1] != pid:
                        raise RuntimeError("Private child ancestry changed")
                    pending.append((record, depth + 1))
                if depth:
                    command = _bounded_proc_read(Path(f"/proc/{pid}/cmdline"), 65536)
                    if _stage_ancestor_record(pid) != pinned:
                        raise RuntimeError("Private selected process identity changed")
                    if hashlib.sha256(command).hexdigest() != expected:
                        continue
                    pin = capture_stage_process(pid, workspace)
                    if _stage_ancestor_record(pid) != pinned:
                        raise RuntimeError("Private selected process identity changed")
                    if (pin.command_sha256 == expected and pin.executable_id == (image.st_dev, image.st_ino)
                            and pin.workspace_id == (cwd.st_dev, cwd.st_ino)):
                        matches.append(pin)
            except (FileNotFoundError, ProcessLookupError, ValueError) as exc:
                # A child can exit while /proc is being sampled. Discard the
                # traversal, but refuse malformed or changed ancestry.
                if isinstance(exc, ValueError) and str(exc) != "Stage process unavailable":
                    raise
                incomplete = True
                break
        budget()
        if _stage_ancestor_record(instance.pid) != original:
            raise RuntimeError("Private root process identity changed")
        budget()
        if incomplete:
            time.sleep(0.1)
            continue
        if len(matches) > 1:
            raise RuntimeError("Private active stage selection is ambiguous")
        if matches:
            return matches[0]
        time.sleep(0.1)


def rehearse_active_owner_stage(root, primary, peer, instance, data, provider):
    """Exercise C5 with real timestamps and an actual adopted private intake command."""
    from forge_factory.afo import private_prepared_launch as prepared
    from forge_factory.afo.private_native_dispatch import dispatch_private_native
    from forge_factory.afo.queue import PRIVATE_SCHEDULER_SCOPE
    from forge_factory.fabro import private_observation as native_observation
    from forge_factory.fabro.private_observation import capture_stage_process, observe_active_stage_process

    workspace, detail, worker, intent, epoch, native, manifests = data
    jar = next((root / "data/toolchains/plantuml").glob("*.jar"))
    journal = initialize_claim_journal_store(root).path
    envelope, _, _, _, cutoff = signed_intake(root, detail, worker, intent, epoch, native, instance, jar,
        enroll_worker=True, claim_journal=journal, cutoff_seconds=600, authority_witness=True, order_wall_seconds=480)
    (root / "operator-request.json").write_bytes(canonical(envelope))
    _, created = submit_prepared_launch(root, REPO_ROOT, envelope)
    assert created
    params = (root, REPO_ROOT, envelope, FIXTURE_WORKER_GRANT)
    claim = prepared.claim_prepared_launch(*params)
    booked = prepared.reserve_prepared_product(*params)
    dispatched = prepared.prepare_private_dispatch(*params)
    assert booked["status"] == "RESERVED" and dispatched["status"] == "DISPATCH_INTENT_RECORDED"
    assert claim["attempt_id"] == booked["attempt_id"] == dispatched["attempt_id"]
    queue_path = root / "conductor/private-prepared.sqlite3"
    with closing(sqlite3.connect(f"{queue_path.as_uri()}?mode=ro", uri=True)) as db:
        lease_expiry, = db.execute("SELECT expires_epoch FROM afo_leases WHERE scope=?", (PRIVATE_SCHEDULER_SCOPE,)).fetchone()
    # The original scheduler lease expires before the existing native dispatch
    # owner can transfer it. No clock substitution or lease renewal is allowed.
    remaining = max(0, lease_expiry - time.time())
    deadline = time.monotonic() + min(remaining + 2, 122)
    while time.time() <= lease_expiry:
        if time.monotonic() >= deadline or datetime.now(UTC) >= cutoff:
            raise TimeoutError("Private original scheduler lease did not expire within authority")
        time.sleep(min(0.25, max(0.01, lease_expiry - time.time())))
    config = root / "cli-home/.fabro"
    config.mkdir(parents=True, mode=0o700)
    (config / "auth.json").write_bytes(canonical({"servers": {primary[1]: {"kind": "dev-token", "token": primary[2],
         "logged_in_at": datetime.now(UTC).isoformat()}}}))
    (config / "settings.toml").write_text('_version = 1\n[cli.target]\ntype = "http"\nurl = ' + json.dumps(primary[1] + "/api/v1") + "\n")
    provider.close()
    expected = ExpectedRun(FIXTURE_ORDER, booked["attempt_id"], booked["job_id"], booked["nonce"],
                           str(workspace), native["files"]["graph"])
    stage_path = detail / "stages/intake.json"
    c4_path = workspace / ".forge-run" / product_job._STAGE_ADOPTION
    private_dbs = (queue_path, journal)

    def fingerprint():
        def path_state(path):
            try:
                info = path.lstat()
            except FileNotFoundError:
                return None
            content = os.readlink(path) if path.is_symlink() else sha256_file(path) if path.is_file() else None
            attributes = tuple(sorted((name, sha256_bytes(os.getxattr(path, name, follow_symlinks=False)))
                                      for name in os.listxattr(path, follow_symlinks=False))) if path in (*private_dbs, root) else ()
            return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
                    info.st_size, info.st_ctime_ns, info.st_mtime_ns, content, attributes)
        state = {str(path): path_state(path) for path in (root, *private_dbs, *manifests.values(),
                 detail / "status.json", detail / "floor-progress.json", detail / "stages", c4_path)}
        for db in private_dbs:
            for suffix in ("-journal", "-wal", "-shm"):
                sidecar = db.with_name(db.name + suffix)
                state[str(sidecar)] = path_state(sidecar)
                assert state[str(sidecar)] is None, "Unexpected protected database sidecar"
        for directory in (workspace, detail / "stages", root / "authority", root / "intake", queue_path.parent, journal.parent, worker):
            state[str(directory)] = path_state(directory)
            for path in sorted(directory.rglob("*")):
                state[str(path)] = path_state(path)
        return state

    def observe_owned(pin, *, expected_after=None, source=REPO_ROOT):
        before = fingerprint()
        connect = prepared._private_connection
        original_install = product_job._install_private_record

        def read_only(path, expected, *, readonly=False):
            assert readonly, "C5 attempted a writable protected database open"
            return connect(path, expected, readonly=readonly)

        def refuse_write(*args, **kwargs):
            raise AssertionError("C5 attempted a protected durable write or cleanup")

        try:
            with patch.object(prepared, "_private_connection", read_only), \
                 patch.object(prepared._ParkedIntake, "clear_cold_queue_rollback", refuse_write), \
                 patch.object(prepared._PrivateJournal, "clear_cold_rollback", refuse_write), \
                 patch.object(product_job, "_install_private_record", refuse_write):
                return prepared._confirm_prepared_native(root, source, envelope, FIXTURE_WORKER_GRANT,
                                                         adopt=True, project_stage_adoption=True, active_stage_process=pin)
        finally:
            assert product_job._install_private_record is original_install
            assert fingerprint() == (before if expected_after is None else expected_after())

    refusals = {}

    def restoration_fingerprint(state):
        # The fixture deliberately renames/replaces these named records and
        # directories. Their original identities, bytes, permissions, xattrs
        # and file mtimes must return; Linux ctime and directory size/mtime can
        # legitimately change as a consequence of the controlled restoration.
        changed_files = {str(c4_path), str(queue_path), str(journal), str(intent.path)}
        changed_directories = {str(workspace), str(c4_path.parent), str(queue_path.parent), str(journal.parent),
                               str(root / "authority"), str(root / "authority/product")}
        return {name: (value[:6] + value[7:] if name in changed_files and value is not None
                       else value[:5] + value[8:] if name in changed_directories and value is not None
                       else value) for name, value in state.items()}

    def reject_owned(name, codes, pin, **kwargs):
        try:
            reply = observe_owned(pin, **kwargs)
        except Refused as exc:
            reason = exc.code
        else:
            assert reply["status"] == "SETTLEMENT_REQUIRED" and "active_stage_observation_sha256" not in reply, reply
            reason = reply["reason"]
        assert reason in codes, (name, reason, codes)
        refusals[name] = reason

    @contextmanager
    def substitute(path, kind):
        assert path.is_relative_to(root) and path.exists() and not path.is_symlink()
        original = path.with_name(path.name + ".fixture-held")
        assert not original.exists()
        path.rename(original)
        try:
            if kind == "file":
                shutil.copy2(original, path)
            elif kind == "directory":
                shutil.copytree(original, path, symlinks=True)
            else:
                assert kind == "missing"
            yield
        finally:
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
            original.rename(path)

    @contextmanager
    def change_revision(path):
        original = path.stat()
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns + 1_000_000))
        try:
            yield
        finally:
            os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))

    def reject_during_observation(name, change, pin):
        snapshots = []
        callbacks = 0
        original = native_observation.observe_active_stage_process
        pre_call = fingerprint()
        with ExitStack() as disturbance:
            def disturbed(*args, authorize_read, **kwargs):
                def callback():
                    nonlocal callbacks
                    callbacks += 1
                    if callbacks == 2:
                        assert not snapshots and fingerprint() == pre_call
                        disturbance.enter_context(change)
                        snapshots.append(fingerprint())
                    return authorize_read()
                return original(*args, authorize_read=callback, **kwargs)

            def expected_disturbance():
                assert callbacks == 2 and len(snapshots) == 1, (name, callbacks)
                return snapshots[0]

            with patch.object(native_observation, "observe_active_stage_process", disturbed):
                reject_owned(name, {"PRIVATE_FABRO_ACTIVE_STAGE_AUTHORITY_UNPROVEN"}, pin,
                             expected_after=expected_disturbance)

    @contextmanager
    def revoke(path, authorization):
        assert not path.exists()
        path.write_text(authorization + "\n")
        try:
            yield
        finally:
            path.unlink()

    with (detail / "acceptance.lock").open("rb") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        send = dispatch_private_native(*params)
        assert send["status"] == "NATIVE_OBSERVED"
        run_id = send["run_id"]

        def running():
            seen = observe_run(instance, expected, token=primary[2], returned_id=run_id)
            return seen if seen and seen.native_state == "running" else None

        load_probe("fabro-identity").wait_for(running, primary[0])
        confirmed = prepared._confirm_prepared_native(*params)
        assert confirmed["status"] == "NATIVE_CONFIRMED" and confirmed["run_id"] == run_id
        adopted = prepared._confirm_prepared_native(*params, adopt=True)
        assert adopted["status"] == "NATIVE_ADOPTED" and adopted["run_id"] == run_id
        with closing(sqlite3.connect(f"{queue_path.as_uri()}?mode=ro", uri=True)) as db:
            ownership, = db.execute("SELECT resource,holder,epoch FROM afo_resource_ownership").fetchall()
        assert ownership == ("inference", booked["job_id"], booked["lease_epoch"])
        retained = prepared._confirm_prepared_native(*params, adopt=True, project_stage_adoption=True, retain_stage_adoption=True)
        assert retained["stage_adoption_retained"] and retained["run_id"] == run_id and not stage_path.exists()
        record = json.loads(c4_path.read_bytes())
        assert sha256_file(c4_path) == retained["stage_adoption_sha256"]
        with _directory(workspace / ".forge-run") as named:
            c4_revision = product_job.private_stage_adoption_revision(named, record)
        pin = select_active_intake_process(instance, workspace, detail, native["profile"])
        observed = observe_active_stage_process(instance, expected, pin, token=primary[2], returned_id=run_id,
                                                node="intake", stage="intake@1")
        body = {"schema": "forge-c/private-active-stage-observation/1", "stage_adoption_sha256": digest(record),
                "run_id": run_id, "node_id": "intake", "stage_id": "intake@1", "projection": observed.stage.projection,
                "process": asdict(pin), "ancestry_sha256": observed.ancestry_sha256, "expires_epoch_ms": record["expires_epoch_ms"]}
        evidence = observe_owned(pin)
        assert evidence == {**adopted, "replayed": True, "stage_adoption_sha256": digest(record),
                            "active_stage_observation_sha256": digest(body)}, evidence
        with _directory(workspace / ".forge-run") as named:
            assert product_job.private_stage_adoption_revision(named, record) == c4_revision
        before = fingerprint()
        with subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(30)"], cwd=workspace,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as wrong:
            try:
                wrong_pin = capture_stage_process(wrong.pid, workspace)
                try:
                    observe_owned(wrong_pin)
                except Refused as exc:
                    assert exc.code == "PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"
                else:
                    raise AssertionError("Unrelated process obtained active stage evidence")
            finally:
                wrong.terminate()
        assert fingerprint() == before
        restoration_base = fingerprint()
        custody_refusal = product_job._STAGE_ADOPTION_REFUSED
        with substitute(c4_path, "missing"):
            reject_owned("missing-c4", {custody_refusal}, pin)
        reject_during_observation("same-byte-c4-replacement", substitute(c4_path, "file"), pin)
        reject_during_observation("same-inode-c4-revision", change_revision(c4_path), pin)
        reject_during_observation("named-run-directory-replacement", substitute(c4_path.parent, "directory"), pin)
        with substitute(queue_path, "file"):
            reject_owned("queue-replacement", {prepared._QUEUE_CUSTODY, prepared.INPUT_CHANGED}, pin)
        with substitute(journal, "file"):
            reject_owned("cre-journal-replacement", {prepared.JOURNAL_UNVERIFIED, prepared.INPUT_CHANGED}, pin)
        reject_during_observation("queue-replacement-at-observer", substitute(queue_path, "file"), pin)
        reject_during_observation("cre-journal-replacement-at-observer", substitute(journal, "file"), pin)
        with revoke(root / "authority/product/revoked.txt", envelope["authorization_ref"]):
            reject_owned("product-revocation", {"AUTH_REVOKED", prepared.AUTHORITY_CHANGED}, pin)
        with revoke(root / "authority/revoked.txt", FIXTURE_WORKER_GRANT):
            reject_owned("worker-revocation", {"AUTH_REVOKED", prepared.AUTHORITY_CHANGED, "PREFLIGHT_COHORT_AFO_POLICY_CHANGED"}, pin)
        reject_during_observation("product-revocation-at-observer", revoke(root / "authority/product/revoked.txt", envelope["authorization_ref"]), pin)
        reject_during_observation("worker-revocation-at-observer", revoke(root / "authority/revoked.txt", FIXTURE_WORKER_GRANT), pin)
        reject_owned("source-identity-drift", {prepared.INPUT_CHANGED}, pin, source=workspace)

        @contextmanager
        def changed_operations_epoch():
            original_intent = intent.path.read_bytes()
            original_info = intent.path.stat()
            changed_intent = json.loads(original_intent)
            changed_intent["epoch"] += 1
            try:
                intent.path.write_bytes(canonical(changed_intent))
                yield
            finally:
                intent.path.write_bytes(original_intent)
                os.utime(intent.path, ns=(original_info.st_atime_ns, original_info.st_mtime_ns))

        with changed_operations_epoch():
            reject_owned("operations-epoch-drift", {prepared.AUTHORITY_CHANGED}, pin)
        reject_during_observation("operations-epoch-drift-at-observer", changed_operations_epoch(), pin)
        original_checkout = prepared._checkout

        @contextmanager
        def changed_source_selection():
            # Keep the actual source tree read-only. Exercise the incumbent
            # checkout validation with a different required revision.
            def wrong_revision(source, expected_commit):
                assert expected_commit != "0" * 40
                return original_checkout(source, "0" * 40)
            with patch.object(prepared, "_checkout", wrong_revision):
                yield

        reject_during_observation("source-revision-drift-at-observer", changed_source_selection(), pin)
        original_product_grant = prepared._verify_product_grant
        expired_product_calls = []

        def expired_product(envelope, files, *, capture, now=None):
            grant = json.loads(files[f"{envelope['authorization_ref']}.json"])
            expiry = datetime.fromisoformat(grant["expires_utc"])
            expired_product_calls.append(expiry)
            return original_product_grant(envelope, files, capture=capture, now=expiry)

        with patch.object(prepared, "_verify_product_grant", expired_product):
            reject_owned("product-grant-expiry", {prepared.AUTHORITY_CHANGED, "AUTH_NOT_CURRENT"}, pin)
        assert len(expired_product_calls) == 1
        product_expiry = expired_product_calls[0]

        class ProductExpiryClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return product_expiry.astimezone(tz or UTC)

        # The owner recheck uses the captured product cutoff, not a second
        # signature evaluation. Advance the clock only at its second callback.
        reject_during_observation("owner-window-expiry-at-product-grant-end", patch.object(prepared, "datetime", ProductExpiryClock), pin)
        grant = json.loads((root / "authority" / f"{FIXTURE_WORKER_GRANT}.json").read_bytes())
        worker_expiry = datetime.fromisoformat(grant["expires_utc"])

        class WorkerExpiryClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return worker_expiry.astimezone(tz or UTC)

        with patch.object(swe3_preflight_cohort, "datetime", WorkerExpiryClock):
            reject_owned("worker-grant-expiry", {"PREFLIGHT_COHORT_AFO_POLICY_CHANGED", "AUTH_NOT_CURRENT", "PREFLIGHT_COHORT_EXPIRED"}, pin)
        reject_during_observation("worker-grant-expiry-at-observer", patch.object(swe3_preflight_cohort, "datetime", WorkerExpiryClock), pin)
        render_context = swe3_order.graph_render_context(native["profile"])
        actual_argv = swe3_order.stage_argv(detail, "intake", render_context=render_context, private_preflight=True)
        independent_env = {**os.environ, **render_context["variables"]}
        with tempfile.TemporaryFile() as child_log, subprocess.Popen(
                actual_argv, cwd=workspace, env=independent_env,
                stdout=child_log, stderr=subprocess.STDOUT) as independent:
            try:
                independent_pin = capture_stage_process(independent.pid, workspace)
                assert (independent_pin.command_sha256 == pin.command_sha256
                        and independent_pin.executable_id == pin.executable_id)
                parent, ticks = native_observation._stage_parent_sample(independent.pid)
                assert parent == os.getpid() and ticks == independent_pin.start_ticks
                assert instance.pid == primary[0].pid and instance.pid != independent.pid
                server_parent = native_observation._stage_parent_sample(instance.pid)
                assert server_parent == (parent, instance.start_ticks) and primary[0].poll() is None
                actual_ancestry = native_observation._stage_ancestry
                actual_ancestor_record = native_observation._stage_ancestor_record
                ancestry_refusals = []
                callback_samples = []
                ancestry_path = []
                unavailable = []

                def observe_ancestor(pid):
                    try:
                        record = actual_ancestor_record(pid)
                    except Refused as exc:
                        unavailable.append((pid, exc.code, exc.detail))
                        raise
                    ancestry_path.append((record[0], record[1], record[3]))
                    return record

                def prove_ancestry_refusal(observed_instance, process):
                    callback_samples.append((independent.poll(), observed_instance == instance, process == independent_pin))
                    assert callback_samples[-1] == (None, True, True), callback_samples
                    try:
                        return actual_ancestry(observed_instance, process)
                    except (ValueError, Refused, OSError) as exc:
                        ancestry_refusals.append((type(exc).__name__, str(exc)))
                        raise

                with patch.object(native_observation, "_stage_ancestry", prove_ancestry_refusal), \
                     patch.object(native_observation, "_stage_ancestor_record", observe_ancestor):
                    reject_owned("matching-argv-independent-process", {"PRIVATE_FABRO_ACTIVE_STAGE_AUTHORITY_UNPROVEN"}, independent_pin)
                assert callback_samples == [(None, True, True)] and independent.poll() is None, (callback_samples, independent.poll())
                assert ancestry_path[0] == (independent.pid, parent, ticks) and ancestry_path[1][0] == parent
                assert all(row[0] != instance.pid for row in ancestry_path)
                # Both live processes are direct children of the fixture. The
                # independent command cannot be a descendant of its sibling.
                # No authority check changes when an outer tracer's ancestor
                # is unreadable in the restricted venue (R13 observed this).
                # Prove the refusal occurred above the successfully observed
                # unrelated command and shared parent, never at the target.
                if unavailable:
                    assert ancestry_refusals == [("Refused", "PROVIDER_PROCESS_OBSERVATION_UNAVAILABLE:PermissionError")]
                    assert unavailable == [(ancestry_path[-1][1], "PROVIDER_PROCESS_OBSERVATION_UNAVAILABLE", "PermissionError")]
                    assert unavailable[0][0] not in {independent.pid, parent, instance.pid}
                else:
                    assert ancestry_refusals == [("ValueError", "Original Fabro server is not a stage ancestor")]
                assert capture_stage_process(independent.pid, workspace) == independent_pin
                assert native_observation._stage_parent_sample(independent.pid) == (parent, ticks)
                assert primary[0].poll() is None and native_observation._stage_parent_sample(instance.pid) == server_parent
                independent_process_proof = {"shared_parent": parent, "independent_pid": independent.pid,
                    "original_server_pid": instance.pid, "independent_start_ticks": ticks,
                    "original_server_start_ticks": instance.start_ticks, "matching_command_sha256": independent_pin.command_sha256,
                    "observed_ancestor_prefix": ancestry_path, "unavailable_ancestor": unavailable,
                    "native_ancestry_refusal": ancestry_refusals[0], "both_processes_live_after_refusal": True}
            except BaseException:
                child_log.seek(0)
                print("Independent native intake exit:", independent.poll(), "output:",
                      child_log.read(4096).decode("utf-8", errors="replace"), file=sys.stderr, flush=True)
                raise
            finally:
                independent.terminate()
        peer_workspace = Path(os.readlink(f"/proc/{peer[0].pid}/cwd"))
        peer_pin = capture_stage_process(peer[0].pid, peer_workspace)
        assert peer_pin.pid != pin.pid and peer_pin.command_sha256 != pin.command_sha256
        reject_owned("actual-peer-server-process", {"PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"}, peer_pin)
        original_events = native_observation._read_terminal_events
        event_reads = 0

        def changed_second_events(*args, **kwargs):
            nonlocal event_reads
            events = original_events(*args, **kwargs)
            event_reads += 1
            if event_reads == 2:
                assert events
                events = [*events[:-1], {**events[-1], "qualification_drift": True}]
            return events

        with patch.object(native_observation, "_read_terminal_events", changed_second_events):
            reject_owned("event-drift", {"PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"}, pin)
        assert event_reads == 2
        original_observer = native_observation.observe_active_stage_process

        def stale_result(*args, **kwargs):
            observed = original_observer(*args, **kwargs)
            run = replace(observed.stage.run, observed_monotonic=time.monotonic() - 2,
                          observed_boottime=time.clock_gettime(time.CLOCK_BOOTTIME) - 2)
            return replace(observed, stage=replace(observed.stage, run=run))

        with patch.object(native_observation, "observe_active_stage_process", stale_result):
            reject_owned("post-observer-stale", {"PRIVATE_LAUNCH_OBSERVATION_STALE"}, pin)
        cutoff_time = datetime.fromtimestamp(record["expires_epoch_ms"] / 1000, UTC)
        class FixtureCutoffClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cutoff_time.astimezone(tz or UTC)

        callbacks = 0

        def expire_second_callback(*args, authorize_read, **kwargs):
            def callback():
                nonlocal callbacks
                callbacks += 1
                if callbacks == 2:
                    with patch.object(prepared, "datetime", FixtureCutoffClock):
                        return authorize_read()
                return authorize_read()
            return original_observer(*args, authorize_read=callback, **kwargs)

        with patch.object(native_observation, "observe_active_stage_process", expire_second_callback):
            reject_owned("second-callback-expiry", {"PRIVATE_FABRO_ACTIVE_STAGE_AUTHORITY_UNPROVEN"}, pin)
        assert callbacks == 2
        actual_digest = prepared.digest
        crossed = False

        class FinalCutoffClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cutoff_time.astimezone(tz or UTC) if crossed else datetime.now(tz)

        def digest_then_expire(value):
            nonlocal crossed
            result = actual_digest(value)
            if isinstance(value, dict) and value.get("schema") == "forge-c/private-active-stage-observation/1":
                crossed = True
            return result

        with patch.object(prepared, "digest", digest_then_expire), patch.object(prepared, "datetime", FinalCutoffClock):
            reject_owned("final-cutoff-crossing", {prepared.EXPIRED}, pin)
        assert crossed
        before = fingerprint()
        assert restoration_fingerprint(before) == restoration_fingerprint(restoration_base), "Original private custody not restored"
        immutable_paths = [str(path) for path in (*private_dbs, *manifests.values(), c4_path)]
        immutable_paths.extend(str(db.with_name(db.name + suffix)) for db in private_dbs
                               for suffix in ("-journal", "-wal", "-shm"))
        terminal_protected = {path: before[path] for path in immutable_paths}
        root_custody = before[str(root)][:4] + (before[str(root)][9],)
        fcntl.flock(gate, fcntl.LOCK_UN)

    def terminal():
        seen = observe_run(instance, expected, token=primary[2], returned_id=run_id)
        return seen if seen and seen.native_state in {"succeeded", "failed"} else None

    observed_terminal = load_probe("fabro-identity").wait_for(terminal, primary[0])
    assert observed_terminal.native_state == "succeeded"
    terminal_proof = observe_run(instance, expected, token=primary[2], returned_id=run_id, terminal_evidence=True)
    assert terminal_proof.terminal.reason == "completed" and terminal_proof.terminal.intake.receipt_sha256 == sha256_file(stage_path)
    stage = json.loads(stage_path.read_bytes())
    assert stage["order"] == native["order_sha256"] and stage["evidence"]["swe2"] == native["input_receipt"]
    assert stage["sha256"] == swe3_order.identity(stage["evidence"])
    assert sorted(path.stem for path in stage_path.parent.glob("*.json")) == ["intake"]
    events = list(primary[4].iter_events(run_id))
    intake_completed, = [event for event in events if event["event"] == "stage.completed" and event.get("node_id") == "intake"]
    run_completed, = [event for event in events if event["event"] == "run.completed"]
    assert terminal_proof.terminal.intake.sequence == intake_completed["seq"]
    assert terminal_proof.terminal.intake.event_sha256 == digest(intake_completed)
    assert terminal_proof.terminal.run_event_sequence == run_completed["seq"] > intake_completed["seq"]
    assert terminal_proof.terminal.run_event_sha256 == digest(run_completed)
    after_terminal = fingerprint()
    assert {path: after_terminal[path] for path in immutable_paths} == terminal_protected
    assert after_terminal[str(root)][:4] + (after_terminal[str(root)][9],) == root_custody
    with closing(sqlite3.connect(f"{queue_path.as_uri()}?mode=ro", uri=True)) as db:
        final_ownership, = db.execute("SELECT resource,holder,epoch FROM afo_resource_ownership").fetchall()
    assert final_ownership == ownership
    token_usage = primary[4].get_run(run_id)["usage"]["tokens"]
    assert not any(token_usage.values()) and len(primary[4].run_inventory().rows) == 1 and not peer[4].run_inventory().rows
    completed = observe_owned(pin)
    assert completed["status"] == "SETTLEMENT_REQUIRED" and "active_stage_observation_sha256" not in completed
    assert completed["reason"] in {"PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN", "PRIVATE_FABRO_ACTIVE_STAGE_AUTHORITY_UNPROVEN"}
    return {"scope": "SWE3_INTAKE_NO_INFERENCE", "active_stage_observation_sha256": digest(body),
            "stage_adoption_sha256": digest(record), "original_runs": 1, "peer_runs": 0, "token_usage": token_usage,
            "terminal": "succeeded", "intake_sha256": terminal_proof.terminal.intake.receipt_sha256,
            "protected_read_only": True, "wrong_process_refused": True, "completed_stage_refused": True,
            "held_original_reservation": True, "terminal_protected_unchanged": True,
            "native_run_event_sha256": terminal_proof.terminal.run_event_sha256,
            "native_intake_event_sha256": terminal_proof.terminal.intake.event_sha256,
            "joined_negative_refusals": refusals, "original_negative_fixture_custody_restored": True,
            "independent_process_ancestry_proof": independent_process_proof}


def rehearse_private_claim(root, primary, peer, instance, data, *, book_product=False, dispatch_intent=None,
                           send_fence=False, cre_boundary=None, native_send=None, native_confirm=False,
                           native_adopt=False, native_terminal=False, fail_intake=False, prior_intake=None, provider=None,
                           settle_terminal=None, settle_ack=None, historical_terminal=False, time_scoped_signer=False,
                           ended_writer=None, witnessed_before_send=False, file_authority="stop", unadopted_reader=None,
                           unadopted_settlement=None, unadopted_faults=None, unadopted_receipt=None, cancel_dialect=False, durable_cancel=None,
                           cancel_terminal=False, stop_case=None, project_stage_adoption=False, retain_stage_adoption=False):
    workspace, detail, worker, intent, epoch, native, manifests = data
    jar = next((root / "data/toolchains/plantuml").glob("*.jar"))
    claim_store = initialize_claim_journal_store(root)
    journal = claim_store.path
    journal_hash = sha256_file(journal)
    journal_identity = journal.stat()
    cutoff_seconds = 300 if ended_writer == "expired" else 600 if send_fence or cre_boundary or native_send else 180
    request, _, _, _, _ = signed_intake(root, detail, worker, intent, epoch, native, instance, jar, enroll_worker=True,
                                       claim_journal=journal, cutoff_seconds=cutoff_seconds,
                                       authority_witness=bool(native_send or witnessed_before_send), time_scoped_signer=time_scoped_signer,
                                       order_wall_seconds=120 if file_authority == "expire-booked" else (480 if project_stage_adoption else None))
    envelope = root / "operator-request.json"
    envelope.write_bytes(canonical(request))
    order_id, created = submit_prepared_launch(root, REPO_ROOT, request)
    assert created
    prepared_files = {name: sha256_file(path) for name, path in manifests.items()}
    worker_files = {path.name: sha256_file(path) for path in worker.iterdir() if path.is_file()}
    path = root / "conductor/private-prepared.sqlite3"

    executable = [sys.executable, "-B", "-X", f"pycache_prefix={root / 'empty-bytecode'}"]
    arguments = ["--private-prepared-root", str(root), "--private-envelope", str(envelope),
                 "--private-worker-grant", FIXTURE_WORKER_GRANT, "--max-cycles", "1"]

    def invoke(payload, expected=0, *, action=None):
        result = subprocess.run(executable + payload + arguments + ([action] if action else []),
                                cwd=REPO_ROOT, capture_output=True,
                                text=True, timeout=60 if cre_boundary or native_send else 30, check=False)
        assert result.returncode == expected, (result.returncode, result.stdout, result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def snapshot(label):
        backup = root / f"{label}.sqlite3"
        shutil.copyfile(path, backup)
        rollback = path.with_name(path.name + "-journal")
        if rollback.exists():
            shutil.copyfile(rollback, backup.with_name(backup.name + "-journal"))
        with closing(sqlite3.connect(backup)) as offline:
            rows = {table: offline.execute(f"SELECT * FROM {table}").fetchall() for table in (
                "afo_schema_version", "afo_work_orders", "afo_attempts", "afo_commands_outbox",
                "afo_execution_evidence", "afo_missions", "afo_mission_orders", "afo_leases", "afo_lifecycle_events",
                "afo_product_jobs", "afo_mission_executions", "afo_execution_liveness", "afo_resource_ownership",
                "afo_request_ledger",
            )}
            rows["sqlite_schema"] = offline.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
            ).fetchall()
            return rows

    before = snapshot("before")
    assert before["afo_schema_version"][-1][0] == 10
    worker_grant = root / "authority" / f"{FIXTURE_WORKER_GRANT}.json"
    original_grant = worker_grant.read_bytes()
    try:
        worker_grant.write_bytes(b"[]")
        bad_grant = invoke(["-m", "forge_factory.afo.conductor"], 1)
        assert bad_grant == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
    finally:
        worker_grant.write_bytes(original_grant)
    assert snapshot("after-bad-grant") == before
    assert invoke(["-c", """
import os
from forge_factory.afo import conductor, queue

transition = queue.Store._attempt_transition

def interrupt(self, connection, *args, **kwargs):
    transition(self, connection, *args, **kwargs)
    os._exit(79)

queue.Store._attempt_transition = interrupt
conductor.main()
"""], 79) is None
    assert snapshot("after-interruption") == before

    assert invoke(["-c", """
import os
from contextlib import contextmanager
from forge_factory.afo import conductor, private_prepared_launch as prepared

transaction = prepared._ParkedIntake._existing_transaction

@contextmanager
def lose_response(owner, *args, **kwargs):
    with transaction(owner, *args, **kwargs) as result:
        yield result
    os._exit(80)

prepared._ParkedIntake._existing_transaction = lose_response
conductor.main()
"""], 80) is None
    committed = snapshot("committed")
    assert committed["afo_schema_version"][-1][0] == 11
    evidence, = committed["afo_execution_evidence"]
    receipt = json.loads(evidence[2])
    expected = {key: receipt[key] for key in ("order_id", "attempt_id", "command_id", "nonce")}
    expected.update(status="CLAIMED", replayed=True)
    assert digest(receipt) == evidence[3] and expected["order_id"] == order_id
    assert invoke(["-m", "forge_factory.afo.conductor"]) == expected
    assert submit_prepared_launch(root, REPO_ROOT, request) == (order_id, False)
    assert snapshot("after-replay") == committed
    booking_evidence = {}
    dispatch_evidence = {}
    fence_evidence = {}
    cre_evidence = {}
    native_evidence = {}
    last_snapshot = committed
    last_action = None
    if book_product:
        last_action = "--reserve-private-product"
        assert invoke(["-c", """
import os
from forge_factory.afo import conductor, product_job

reserve = product_job._reserve_job_in

def interrupt(*args, **kwargs):
    reserve(*args, **kwargs)
    os._exit(81)

product_job._reserve_job_in = interrupt
conductor.main()
"""], 81, action=last_action) is None
        assert snapshot("after-booking-interruption") == committed
        assert invoke(["-c", """
import os
from contextlib import contextmanager
from forge_factory.afo import conductor, private_prepared_launch as prepared

transaction = prepared._ParkedIntake._existing_transaction

@contextmanager
def lose_response(owner, *args, **kwargs):
    with transaction(owner, *args, **kwargs) as result:
        yield result
    os._exit(82)

prepared._ParkedIntake._existing_transaction = lose_response
conductor.main()
"""], 82, action=last_action) is None
        booked = snapshot("booked")
        changed = {"afo_product_jobs", "afo_mission_executions", "afo_execution_liveness", "afo_resource_ownership"}
        assert {name for name in committed if committed[name] != booked[name]} == changed
        assert all(len(booked[name]) == 1 for name in changed)
        job = json.loads(booked["afo_product_jobs"][0][1])
        accounts = json.loads(booked["afo_mission_executions"][0][3])
        live = json.loads(booked["afo_execution_liveness"][0][3])
        ownership, = booked["afo_resource_ownership"]
        assert job["execution_scope"] == "SWE3_INTAKE_NO_INFERENCE" and job["profile"] == native["profile"]
        assert job["model"] == native["model"] and job["claim_sha256"] == evidence[3] and job["nonce"] == expected["nonce"]
        assert accounts["reserved_tokens"] == accounts["charge"] == 1 and accounts["reported_tokens"] is None
        assert live["admission_state"] == "RESERVED" and live["execution_liveness"] == "NOT_STARTED"
        assert live["identity_state"] == "NONE" and live["native_run_ids"] == [] and live["resource_lease"] == "HELD"
        assert (ownership[0], ownership[1], ownership[2]) == ("inference", job["job_id"], live["lease_epoch"])
        booked_receipt = invoke(["-m", "forge_factory.afo.conductor"], action=last_action)
        assert booked_receipt == {"status": "RESERVED", "order_id": order_id, "attempt_id": expected["attempt_id"],
                                  "job_id": job["job_id"], "nonce": expected["nonce"], "lease_epoch": live["lease_epoch"],
                                  "replayed": True}
        assert snapshot("after-booking-replay") == booked
        assert not Path(job["binding"]).exists() and not (detail / "stages/intake.json").exists()
        last_snapshot = booked
        booking_evidence = {"booking_pre_commit_exit": 81, "booking_post_commit_exit": 82, "booking_replayed": True,
                            "job_state": live["admission_state"], "execution_state": live["execution_liveness"],
                            "lease_epoch": live["lease_epoch"], "booked_tokens": accounts["reserved_tokens"],
                            "request_rows": len(booked["afo_request_ledger"])}
    if dispatch_intent:
        last_action = "--prepare-private-dispatch"
        late_refusals = {}
        if dispatch_intent == "lost-response":
            late_refusals["worker_expiry"] = invoke(["-c", """
from datetime import datetime, timedelta
from forge_factory.afo import conductor, private_prepared_launch as prepared
from forge_factory.lrtx import swe3_preflight_cohort as cohort

prepare = prepared._PrivateReservation.prepare_dispatch

class WorkerClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz) + timedelta(hours=1)

def expire_worker(*args, **kwargs):
    result = prepare(*args, **kwargs)
    cohort.datetime = WorkerClock
    return result

prepared._PrivateReservation.prepare_dispatch = expire_worker
raise SystemExit(conductor.main())
"""], 1, action=last_action)
            assert late_refusals["worker_expiry"] == {"rejected": "PREFLIGHT_COHORT_EXPIRED"}
            assert snapshot("after-worker-expiry") == last_snapshot
            late_refusals["journal_history"] = invoke(["-c", """
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from forge_factory.afo import conductor, private_prepared_launch as prepared
from forge_factory.reliability.recovery import _PRIVATE_LAUNCH_PREFIX

prepare = prepared._PrivateReservation.prepare_dispatch
journal = Path(os.environ["FORGE_STATE_DIR"]) / "supervisor/incidents.sqlite3"
original = journal.read_bytes()

def record_fixture_history(reservation, *args, **kwargs):
    result = prepare(reservation, *args, **kwargs)
    job = reservation.job
    key = f"{_PRIVATE_LAUNCH_PREFIX}{job['attempt_id']}:{job['nonce']}"
    with closing(sqlite3.connect(journal)) as connection, connection:
        connection.execute(
            "INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
            (key, "workorder_launch", "NON_REPLAYABLE", "PENDING", "fixture", "{}"),
        )
    return result

prepared._PrivateReservation.prepare_dispatch = record_fixture_history
try:
    return_code = conductor.main()
finally:
    journal.write_bytes(original)  # Restore only this disposable test fixture after both connections close.
raise SystemExit(return_code)
"""], 1, action=last_action)
            assert late_refusals["journal_history"] == {"rejected": "PRIVATE_PREPARED_CLAIM_HELD"}
            assert snapshot("after-journal-history") == last_snapshot
            assert sha256_file(journal) == journal_hash
        assert invoke(["-c", """
import os
from forge_factory.afo import conductor, private_prepared_launch as prepared

prepare = prepared._PrivateReservation.prepare_dispatch

def interrupt(*args, **kwargs):
    prepare(*args, **kwargs)
    os._exit(83)

prepared._PrivateReservation.prepare_dispatch = interrupt
conductor.main()
"""], 83, action=last_action) is None
        assert snapshot("after-intent-interruption") == last_snapshot
        first_dispatch_response = None
        if dispatch_intent == "lost-response":
            assert invoke(["-c", """
import os
from contextlib import contextmanager
from forge_factory.afo import conductor, private_prepared_launch as prepared

transaction = prepared._ParkedIntake._existing_transaction

@contextmanager
def lose_response(owner, *args, **kwargs):
    with transaction(owner, *args, **kwargs) as result:
        yield result
    os._exit(84)

prepared._ParkedIntake._existing_transaction = lose_response
conductor.main()
"""], 84, action=last_action) is None
        else:
            first_dispatch_response = invoke(["-m", "forge_factory.afo.conductor"], action=last_action)
            assert first_dispatch_response == {**booked_receipt, "status": "DISPATCH_INTENT_RECORDED",
                                               "revision": 2, "replayed": False}
        prepared = snapshot("dispatch-intent-committed")
        assert {name for name in last_snapshot if prepared[name] != last_snapshot[name]} == {
            "afo_execution_evidence", "afo_execution_liveness",
        }
        record, = [row for row in prepared["afo_execution_evidence"] if row[1] == "PRIVATE_PREPARED_DISPATCH_INTENT"]
        assert evidence in prepared["afo_execution_evidence"]
        intent_record = json.loads(record[2])
        assert (record[0], intent_record["reservation_sha256"], intent_record["claim_sha256"], record[3]) == (
            job["job_id"], digest(job), evidence[3], digest(intent_record),
        )
        execution = json.loads(prepared["afo_execution_liveness"][0][3])
        assert execution == {**live, "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "UNCONFIRMED",
                             "execution_liveness": "POSSIBLY_LIVE", "revision": 2,
                             "last_reconciled_at": intent_record["recorded_at"]}
        assert invoke(["-m", "forge_factory.afo.conductor"], action=last_action) == {
            **booked_receipt, "status": "DISPATCH_INTENT_RECORDED", "revision": 2,
        }
        assert snapshot("after-intent-replay") == prepared
        assert not Path(job["binding"]).exists() and not (detail / "stages/intake.json").exists()
        last_snapshot = prepared
        dispatch_evidence = {"intent_pre_commit_exit": 83,
                             "intent_post_commit_exit": 84 if dispatch_intent == "lost-response" else 0,
                             "intent_first_response_acknowledged": first_dispatch_response is not None, "intent_replayed": True,
                             "intent_sha256": record[3], "intent_revision": 2,
                             "intent_execution_state": execution["execution_liveness"], "intent_late_refusals": late_refusals}
    if send_fence:
        fence_evidence, last_snapshot, successor_us = rehearse_send_fence(executable, root, envelope, last_snapshot, snapshot)
        assert not Path(job["binding"]).exists() and not (detail / "stages/intake.json").exists()
    if cre_boundary:
        cre_evidence, last_snapshot = rehearse_cre_boundary(executable, root, envelope, journal, Path(job["binding"]),
                                                           detail, last_snapshot, snapshot, cre_boundary)
    offline_reader = None
    with ExitStack() as native_gate:
        captured_bindings = []
        unadopted_case = unadopted_reader or unadopted_settlement
        late_terminal = (ended_writer in {"stop", "expired"} or unadopted_case == "live" or cancel_dialect or durable_cancel
                         or stop_case in ("unadopted-live", "adopted-live"))
        if late_terminal:
            handle = native_gate.enter_context((detail / "acceptance.lock").open("rb"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if native_send:
            if fail_intake:
                (detail / "acceptance.lock").chmod(0o400)
            native_evidence, last_snapshot = rehearse_native_send(
                executable, root, envelope, journal, workspace, detail, instance, primary, peer, native, provider,
                last_snapshot, snapshot, native_send, fail_intake=fail_intake, defer_terminal=late_terminal,
                hint_journal=SideEffectJournal(claim_store, load_cre_policy()) if unadopted_case == "hint" else None,
                capture_binding=captured_bindings if unadopted_case == "success" else None,
            )
        if native_confirm:
            native_evidence.update(rehearse_native_confirmation(
                executable, root, envelope, journal, workspace, detail, last_snapshot, snapshot, native_evidence,
                test_adoption=native_adopt,
            ))
        if unadopted_case:
            reader_result, offline_reader, last_snapshot = rehearse_unadopted_terminal(
                executable, root, envelope, detail, journal, intent, last_snapshot, snapshot,
                native_evidence, unadopted_case, captured_bindings[0] if captured_bindings else None,
                settle=bool(unadopted_settlement), writer_faults=unadopted_faults, writer_receipt=unadopted_receipt,
            )
            native_evidence.update(reader_result)
            if unadopted_settlement:
                last_action = "--settle-private-native"
        if native_adopt:
            adoption_evidence, last_snapshot = rehearse_native_adoption(
                executable, root, envelope, journal, last_snapshot, snapshot, native_evidence,
                project_stage_adoption=project_stage_adoption, retain_stage_adoption=retain_stage_adoption,
            )
            native_evidence.update(adoption_evidence)
            last_action = "--adopt-private-native"
        if cancel_dialect or durable_cancel:
            cancel_result, last_snapshot = rehearse_private_cancel_dialect(root, detail, journal, envelope, intent, instance,
                                                                           primary, peer, native_evidence, last_snapshot, snapshot,
                                                                           executable=executable, durable=durable_cancel,
                                                                           release_gate=native_gate.close)
            native_evidence.update(cancel_result)
            if cancel_terminal:
                final_result, last_snapshot = rehearse_cancel_terminal(executable, root, envelope, detail, journal, last_snapshot, snapshot,
                                                                      case=cancel_terminal, native=native_evidence)
                native_evidence.update(final_result)
        if stop_case:
            native_evidence.update(rehearse_private_stop_cycle(root, detail, journal, envelope, intent, primary, peer, native_evidence,
                                                              case=stop_case, release_gate=native_gate.close))
        if ended_writer:
            finalized, last_snapshot = rehearse_ended_writer(
                executable, root, envelope, detail, journal, intent, last_snapshot, snapshot, native_evidence, ended_writer,
                native_gate=native_gate if late_terminal else None, primary=primary, instance=instance,
            )
            native_evidence.update(finalized)
            last_action = "--settle-private-native"
    if native_terminal:
        if not historical_terminal and not ended_writer:
            native_evidence.update(rehearse_terminal_evidence(
                executable, root, envelope, detail, journal, last_snapshot, native_evidence, prior_intake,
            ))
        if settle_terminal and not ended_writer:
            if historical_terminal:
                protected = _historical_fingerprint(root, detail, journal, envelope)
                _invoke_historical_settlement(executable, root, envelope, expected=2, fault="forbid-grant-verification")
                assert _historical_fingerprint(root, detail, journal, envelope) == protected
            settlement, last_snapshot = rehearse_terminal_settlement(
                executable, root, envelope, detail, journal, last_snapshot, snapshot, native_evidence, settle_terminal, settle_ack,
            )
            native_evidence.update(settlement)
            last_action = "--settle-private-native"
            if historical_terminal:
                cutoff = json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"] / 1000
                protected = _historical_fingerprint(root, detail, journal, envelope)
                _invoke_historical_settlement(executable, root, envelope, checked_at=cutoff, expected=2, finalize=True,
                                              fault="forbid-grant-verification")
                native_evidence["ended_writer_refused_v14"] = True
                if time_scoped_signer:
                    _invoke_historical_settlement(executable, root, envelope, checked_at=cutoff,
                                                  expected=2, fault="time-scoped-signer")
                    native_evidence["ended_time_scoped_signer_refusal"] = True
                else:
                    historical = _invoke_historical_settlement(executable, root, envelope, checked_at=cutoff)
                    record = settlement["settled_record"]
                    assert historical == {"status": "NATIVE_SETTLED", "run_id": record["terminal_proof"]["run_id"],
                                          "disposition": record["disposition"], "settlement_sha256": digest(record), "replayed": True}
                    native_evidence["ended_expiry_replay"] = historical
                assert _historical_fingerprint(root, detail, journal, envelope) == protected
        intent.set("RUNNING", actor="fixture", reason="change private epoch without stopping")
        native_evidence["terminal_epoch_refusal"] = _invoke_terminal_evidence(
            executable, root, envelope, detail, last_snapshot["afo_leases"][0][3] + 1, fault="forbid-http", expected=1,
        )["rejected"]
        assert native_evidence["terminal_epoch_refusal"] == "PRIVATE_PREPARED_AUTHORITY_CHANGED"
    stopped = None
    if file_authority == "stop" and not stop_case:
        intent.set("STOPPED", actor="fixture", reason="revoke private claim replay authority")
        if native_terminal:
            native_evidence["terminal_stop_refusal"] = _invoke_terminal_evidence(
                executable, root, envelope, detail, last_snapshot["afo_leases"][0][3] + 1, fault="forbid-http", expected=1,
            )["rejected"]
            assert native_evidence["terminal_stop_refusal"] == "PRIVATE_PREPARED_AUTHORITY_CHANGED"
        stopped = invoke(["-m", "forge_factory.afo.conductor"], 1, action=last_action)
        assert stopped == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
        assert snapshot("after-stop") == last_snapshot
    if witnessed_before_send and stopped:
        native_evidence.update(observe_ended_pre_send_baseline(root, request, envelope, detail, journal, 12 if send_fence else 11,
                                                            booked=book_product, dispatched=dispatch_intent is not None,
                                                            successor_us=successor_us if send_fence else None))
        if send_fence:
            native_evidence.update(observe_pre_send_binding_states(root, request, workspace, journal, successor_us))
    elif native_send == "postcommit":
        native_evidence.update(observe_ended_pre_send_baseline(root, request, envelope, detail, journal, 12, has_effect=True))
    attempt, = committed["afo_attempts"]
    command, = committed["afo_commands_outbox"]
    assert attempt[0:4] == (expected["attempt_id"], order_id, 1, "DISPATCH_PENDING")
    assert command[0:5] == (expected["command_id"], "FABRO_LAUNCH", f"launch:{expected['attempt_id']}", order_id,
                             expected["attempt_id"])
    assert command[7] == "IN_FLIGHT" and json.loads(command[6])["private_claim"] == receipt
    assert len(committed["afo_missions"]) == len(committed["afo_mission_orders"]) == 1
    assert [row[3] for row in committed["afo_lifecycle_events"]] == [
        "afo.submitted", "afo.state_queued", "afo.state_admitted", "afo.attempt_prepared",
        "afo.command_fabro_launch", "afo.attempt_dispatch_pending",
    ]
    assert {name: sha256_file(source) for name, source in manifests.items()} == prepared_files == native["files"]
    assert {entry.name: sha256_file(entry) for entry in worker.iterdir() if entry.is_file()} == worker_files
    named_journal = journal.stat()
    assert (named_journal.st_dev, named_journal.st_ino) == (journal_identity.st_dev, journal_identity.st_ino)
    assert (sha256_file(journal) == journal_hash) == (cre_boundary is None and native_send is None)
    for fabro, count in ((primary, native_evidence.get("original_runs", 0)), (peer, int(bool(cancel_dialect or durable_cancel or stop_case)))):
        inventory = fabro[4].run_inventory()
        assert inventory.fresh() and len(inventory.rows) == count
    if stop_case and native_evidence["private_stop_settled"]:
        native_evidence.update(replay_private_stop_offline(root, envelope, intent, native_evidence, primary))
    if offline_reader is not None:
        primary[0].terminate()
        primary[0].wait(timeout=15)
        unavailable = offline_reader()
        assert unavailable["status"] == "HELD" and unavailable["provider_connections"] == 0, unavailable
        native_evidence["unadopted_reader_faults"]["offline-native"] = unavailable
    if native_evidence.get("unadopted_writer_ack", {}).get("status") == "NATIVE_SETTLED":
        primary[0].terminate()
        primary[0].wait(timeout=15)
        for directory, ref in ((root / "authority/product", request["authorization_ref"]),
                               (root / "authority", FIXTURE_WORKER_GRANT)):
            for name in ("afo.yaml", "allowed-signers", f"{ref}.json", f"{ref}.sig"):
                (directory / name).unlink()
        protected = _historical_fingerprint(root, detail, journal, envelope)
        expected_replay = {**native_evidence["unadopted_writer_ack"], "replayed": True}
        assert _invoke_historical_settlement(executable, root, envelope) == expected_replay
        assert _invoke_historical_settlement(executable, root, envelope, finalize=True) == expected_replay
        assert _historical_fingerprint(root, detail, journal, envelope) == protected
        native_evidence["unadopted_writer_offline_replay"] = True
    if cancel_terminal:
        primary[0].terminate()
        primary[0].wait(timeout=15)
        for directory, ref in ((root / "authority/product", request["authorization_ref"]), (root / "authority", FIXTURE_WORKER_GRANT)):
            for name in ("afo.yaml", "allowed-signers", f"{ref}.json", f"{ref}.sig"):
                (directory / name).unlink()
        protected = _historical_fingerprint(root, detail, journal, envelope)
        expected_replay = {**native_evidence["cancel_terminal_ack"], "replayed": True}
        assert _invoke_historical_settlement(executable, root, envelope) == expected_replay
        assert _invoke_historical_settlement(executable, root, envelope, finalize=True) == expected_replay
        assert _historical_fingerprint(root, detail, journal, envelope) == protected
        native_evidence["cancel_terminal_offline_replay"] = True
    if ended_writer:
        primary[0].terminate()
        primary[0].wait(timeout=15)
        protected = _historical_fingerprint(root, detail, journal, envelope)
        offline = _invoke_historical_settlement(executable, root, envelope)
        assert offline == {**native_evidence["ended_writer_ack"], "replayed": True}
        assert _historical_fingerprint(root, detail, journal, envelope) == protected
        native_evidence["ended_writer_offline_replay"] = True
    if historical_terminal and not time_scoped_signer:
        native_evidence.update(rehearse_historical_settlement(executable, root, envelope, detail, journal, intent,
                                                              primary[0], native_evidence["ended_expiry_replay"], last_snapshot))
    return {"schema": "forge-c/private-native-atomic-claim-proof/1", "source_revision": native["factory_revision"],
            "order_id": order_id, "input_receipt": native["input_receipt"], "claim_sha256": evidence[3],
            "pre_commit_exit": 79, "post_commit_exit": 80, "rollback_version": 10, "committed_version": 11,
            "exact_replay": True, "malformed_worker_grant": bad_grant["rejected"], "stopped_replay": stopped and stopped["rejected"],
            "attempt_state": "DISPATCH_PENDING", "command_state": "IN_FLIGHT",
            "prepared_files_unchanged": len(prepared_files), "worker_records_unchanged": len(worker_files),
            "cre_journal_unchanged": not (cre_boundary or native_send), "cre_journal_identity_unchanged": True,
            "original_runs": 0, "peer_runs": 0,
            **booking_evidence, **dispatch_evidence, **fence_evidence, **cre_evidence, **native_evidence}


def rehearse_send_fence(executable, root, envelope, before, snapshot):
    child = """
import json
import os
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from forge_factory.afo import private_prepared_launch as prepared
from forge_factory.afo.durable import Refused
from forge_factory.afo.queue import QueueError

root, envelope, grant, owner, sample, stage = sys.argv[1:]
checked_at = datetime.fromtimestamp(float(sample), UTC)

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return checked_at.astimezone(tz or UTC)

prepared.datetime = FixtureClock
if stage == 'before':
    transfer = prepared._PrivateSendFence.transfer

    def interrupt(*args, **kwargs):
        transfer(*args, **kwargs)
        os._exit(85)

    prepared._PrivateSendFence.transfer = interrupt
elif stage == 'after':
    transaction = prepared._ParkedIntake._existing_transaction

    @contextmanager
    def lose_response(*args, **kwargs):
        with transaction(*args, **kwargs) as result:
            yield result
        os._exit(86)

    prepared._ParkedIntake._existing_transaction = lose_response
arguments = (Path(root), prepared.REPO_ROOT, prepared.read_prepared_envelope(Path(envelope)), grant, owner)
try:
    receipt, replayed = prepared._acquire_private_dispatch_fence(*arguments)
    assert not replayed
    assert prepared._acquire_private_dispatch_fence(*arguments) == (receipt, True)
except (Refused, QueueError) as exc:
    print(json.dumps({'rejected': exc.code}))
    raise SystemExit(1)
print(json.dumps(receipt))
"""

    def invoke(owner, sample, expected, stage="normal"):
        result = subprocess.run(executable + ["-c", child, str(root), str(envelope), FIXTURE_WORKER_GRANT,
                                              owner, str(sample), stage], cwd=REPO_ROOT, capture_output=True,
                                text=True, timeout=30, check=False)
        assert result.returncode == expected, (result.returncode, result.stdout, result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    original, = before["afo_leases"]
    first_holder, next_holder = ("private-sender-" + char * 32 for char in ("1", "2"))
    busy = {"rejected": "PRIVATE_PREPARED_SCHEDULER_BUSY"}
    expires = original[3]
    assert invoke(first_holder, expires - 1, 1) == busy
    assert snapshot("after-active-original-fence") == before
    assert invoke(first_holder, expires, 85, "before") is None
    assert snapshot("after-interrupted-transfer") == before
    assert invoke(first_holder, expires, 86, "after") is None
    committed = snapshot("transfer-committed")
    assert {name for name in before if before[name] != committed[name]} == {
        "afo_schema_version", "afo_execution_evidence", "afo_leases", "afo_work_orders", "afo_commands_outbox", "sqlite_schema",
    }
    row, = [row for row in committed["afo_execution_evidence"] if row[1].startswith("PRIVATE_PREPARED_SEND_FENCE:")]
    first = json.loads(row[2])
    assert first["scheduler_owner"] == first_holder and first["scheduler_epoch"] == original[2] + 1
    assert first["previous_scheduler_epoch"] == original[2] and digest(first) == row[3]
    assert invoke(next_holder, expires, 1) == busy
    assert snapshot("after-active-first-fence") == committed
    # An integer second is exactly representable in both the SQL REAL and the fixture clock.
    successor_second = math.ceil(first["scheduler_expires_epoch"])
    successor = invoke(next_holder, successor_second, 0)
    assert successor["scheduler_heartbeat_epoch"] == successor_second
    complete = snapshot("successor-transfer")
    assert {name for name in committed if committed[name] != complete[name]} == {
        "afo_execution_evidence", "afo_leases", "afo_work_orders", "afo_commands_outbox",
    }
    assert (successor["previous_fence_sha256"], successor["scheduler_epoch"], successor["order_version"]) == (
        digest(first), first["scheduler_epoch"] + 1, first["order_version"] + 1,
    )
    for field in ("order_id", "attempt_id", "command_id", "job_id", "nonce", "lease_epoch", "operations_epoch",
                  "claim_sha256", "intent_sha256", "attempt_sha256"):
        assert successor[field] == first[field]
    assert invoke(first_holder, successor["scheduler_heartbeat_epoch"], 1) == busy
    assert snapshot("after-stale-sender") == complete
    return {"transfer_pre_commit_exit": 85, "transfer_post_commit_exit": 86, "transfer_replayed": True,
            "original_scheduler_epoch": original[2], "successor_scheduler_epoch": successor["scheduler_epoch"],
            "successor_order_version": successor["order_version"], "successor_fence_sha256": digest(successor),
            "successor_heartbeat_epoch": successor_second}, complete, successor_second * 1_000_000


def rehearse_cre_boundary(executable, root, envelope, journal, binding_path, detail, before, snapshot, mode):
    child = """
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from forge_factory.afo import private_prepared_launch as prepared
from forge_factory.afo.durable import Refused
from forge_factory.afo.queue import QueueError
from forge_factory.reliability.recovery import SideEffectJournal

root, envelope, grant, owner, sample, boundary, binding_path = sys.argv[1:]
checked_at = datetime.fromtimestamp(float(sample), UTC)
binding_path = Path(binding_path)
stage_path = binding_path.with_name('.durable-binding.pending')

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return checked_at.astimezone(tz or UTC)

prepared.datetime = FixtureClock
fence = prepared._ParkedIntake.acquire_send_fence
acquired_queue = None

def note_post_transfer(owner, *args, **kwargs):
    global acquired_queue
    result = fence(owner, *args, **kwargs)
    acquired_queue = prepared.sha256_bytes(owner.path.read_bytes())
    return result

def assert_transferred_queue_unchanged():
    path = Path(root) / 'conductor/private-prepared.sqlite3'
    assert acquired_queue and prepared.sha256_bytes(path.read_bytes()) == acquired_queue

prepared._ParkedIntake.acquire_send_fence = note_post_transfer
if boundary == 'link':
    sync = os.fsync
    run_identity = prepared._identity(binding_path.parent.stat())

    def exit_after_link(fd):
        sync(fd)
        if prepared._identity(os.fstat(fd)) == run_identity and binding_path.exists() and stage_path.exists():
            os._exit(87)

    os.fsync = exit_after_link
elif boundary in ('before-commit', 'after-commit'):
    start = SideEffectJournal.begin_private_launch_in

    def exit_at_boundary(connection, binding, check, cre_policy):
        seen = False

        def verify():
            nonlocal seen
            check()
            if seen and boundary == 'before-commit':
                os._exit(88)
            seen = True

        result = start(connection, binding, verify, cre_policy)
        if boundary == 'after-commit':
            assert_transferred_queue_unchanged()
            os._exit(89)
        return result

    SideEffectJournal.begin_private_launch_in = staticmethod(exit_at_boundary)
arguments = Path(root), prepared.REPO_ROOT, prepared.read_prepared_envelope(Path(envelope)), grant, owner
try:
    with prepared._prepared_private_launch_effect(*arguments) as (binding, handoff):
        assert_transferred_queue_unchanged()
        handoff()
        try:
            handoff()
        except Refused as exc:
            assert exc.code == prepared._HANDOFF_EXHAUSTED
        else:
            raise RuntimeError('handoff callback repeated')
        evidence = {'binding_sha256': binding.sha256(), 'binding_id': binding.preparation.product_binding_id}
except (Refused, QueueError) as exc:
    print(json.dumps({'rejected': exc.code}))
    raise SystemExit(1)
print(json.dumps(evidence))
"""

    def invoke(holder, sample, expected, boundary="normal"):
        runner = "private-sender-" + holder * 32
        result = subprocess.run(executable + ["-c", child, str(root), str(envelope), FIXTURE_WORKER_GRANT,
                                              runner, str(sample), boundary, str(binding_path)], cwd=REPO_ROOT,
                                capture_output=True, text=True, timeout=60, check=False)
        assert result.returncode == expected, (result.returncode, result.stdout, result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def cre_rows():
        with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as connection:
            return (connection.execute("SELECT idem_key,status,receipt FROM cre_side_effects").fetchall(),
                    connection.execute("SELECT event_id,record FROM cre_events").fetchall())

    def lease_expiry(projected):
        row, = projected["afo_leases"]
        return row[3]

    unchanging = ("afo_attempts", "afo_missions", "afo_mission_orders", "afo_product_jobs", "afo_mission_executions",
                  "afo_execution_liveness", "afo_resource_ownership", "afo_request_ledger")
    assert cre_rows() == ([], []) and not binding_path.exists()
    elapsed = lease_expiry(before)
    staged = binding_path.with_name(".durable-binding.pending")
    initial_journal_hash = sha256_file(journal)
    if mode == "process-loss":
        assert invoke("1", elapsed, 89, "after-commit") is None
        committed = snapshot("after-cre-commit-response-loss")
        post_commit_exit = 89
        before_commit_exit = None
        link_exit = None
        cold_main_unchanged = None
        handoff = None
    else:
        assert invoke("1", elapsed, 87, "link") is None
        first = snapshot("after-product-binding-link")
        same = binding_path.stat()
        assert same.st_nlink == 2 and same.st_ino == staged.stat().st_ino
        assert cre_rows() == ([], []) and sha256_file(journal) == initial_journal_hash
        elapsed = lease_expiry(first)
        assert invoke("2", elapsed, 88, "before-commit") is None
        second = snapshot("after-cre-transaction-interruption")
        assert binding_path.stat().st_ino == same.st_ino and not staged.exists()
        assert cre_rows() == ([], [])
        cold = journal.with_name(journal.name + "-journal")
        with cold.open("rb") as file:
            assert file.read(12) == bytes(12)
        cold_main_unchanged = sha256_file(journal) == initial_journal_hash
        assert cold_main_unchanged
        elapsed = lease_expiry(second)
        handoff = invoke("3", elapsed, 0)
        assert handoff["binding_id"] == [same.st_dev, same.st_ino] and not cold.exists()
        committed = snapshot("after-cre-first-handoff")
        before_commit_exit = 88
        link_exit = 87
        post_commit_exit = None
    effects, audit = cre_rows()
    assert len(effects) == len(audit) == 1 and effects[0][1] == "PENDING"
    pending = json.loads(effects[0][2])
    assert pending["kind"] == "pending" and json.loads(audit[0][1])["evidence_sha256"] == pending["binding_sha256"]
    if handoff is not None:
        assert handoff["binding_sha256"] == pending["binding_sha256"]
    committing_holder = "1" if mode == "process-loss" else "3"
    assert invoke(committing_holder, elapsed, 1) == {"rejected": "PRIVATE_PREPARED_CLAIM_HELD"}
    assert invoke("4", lease_expiry(committed), 1) == {"rejected": "PRIVATE_PREPARED_CLAIM_HELD"}
    assert snapshot("after-cre-duplicate-refusal") == committed
    assert cre_rows() == (effects, audit)
    assert all(before[name] == committed[name] for name in unchanging)
    assert not (detail / "stages/intake.json").exists()
    return {"cre_binding_sha256": pending["binding_sha256"], "cre_pending_count": len(effects), "cre_audit_count": len(audit),
            "cre_binding_link_exit": link_exit, "cre_before_commit_exit": before_commit_exit,
            "cre_after_commit_exit": post_commit_exit, "cre_cold_main_unchanged": cold_main_unchanged,
            "cre_handoff_checked_once": handoff is not None}, committed


def rehearse_native_send(executable, root, envelope, journal, workspace, detail, instance, primary, peer,
                         native, provider, before, snapshot, mode, *, fail_intake=False, defer_terminal=False,
                         hint_journal=None, capture_binding=None):
    child = """
import os
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from forge_factory.afo import conductor, private_native_dispatch as sender, private_prepared_launch as prepared
from forge_factory.reliability.recovery import SideEffectJournal

root, holder, sample, boundary, *arguments = sys.argv[1:]
root = Path(root)
checked_at = datetime.fromtimestamp(float(sample), UTC)

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return checked_at.astimezone(tz or UTC)

prepared.datetime = FixtureClock
sender.secrets = SimpleNamespace(token_hex=lambda size: holder * (2 * size))
actual_cli = sender._run_cli

def verify_before_cli(*args):
    journal = root / "supervisor/incidents.sqlite3"
    with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as connection:
        assert connection.execute("SELECT status FROM cre_side_effects").fetchall() == [("PENDING",)]
        assert connection.execute("SELECT count(*) FROM cre_events").fetchone() == (1,)
    assert boundary not in ("clock-rollback", "postcommit", "revocation-before-pending", "lost-before-pending-commit")
    if boundary in ("cli-timeout", "cli-nonzero", "cli-spawn"):
        binary = {"cli-timeout": "/usr/bin/sleep", "cli-nonzero": "/usr/bin/false", "cli-spawn": "/dev/null"}[boundary]
        with open(binary, "rb") as stand_in:
            argv = [binary, "20"] if boundary == "cli-timeout" else [binary]
            seconds = 0.1 if boundary == "cli-timeout" else 2
            return actual_cli(argv, stand_in.fileno(), args[2], args[3], sender._deadline(seconds, *sender._clock()))
    result = actual_cli(*args)
    if boundary == "lost":
        assert result is None, result
        os._exit(90)
    return result

sender._run_cli = verify_before_cli
if boundary == "postcommit":
    commit = prepared._commit_pending_launch

    def fail_after_commit(*args, **kwargs):
        commit(*args, **kwargs)

        def refuse(*args, **kwargs):
            raise prepared.Refused(prepared.EXPIRED)

        prepared._read_live_send_scope = refuse

    prepared._commit_pending_launch = fail_after_commit
elif boundary == "clock-rollback":
    capture = prepared._capture_launch_witness
    commit = prepared._commit_pending_launch
    verify_clock = prepared._verify_witness_clock
    after_commit = False
    checked_after_commit = 0

    def capture_later(evidence, projection, checked):
        global checked_at
        checked_at = checked + timedelta(seconds=2)
        return capture(evidence, projection, checked_at)

    def committed(*args, **kwargs):
        global after_commit
        commit(*args, **kwargs)
        after_commit = True

    def move_clock_after_last_custody_check(witness, checked, **kwargs):
        global checked_at, checked_after_commit
        verify_clock(witness, checked, **kwargs)
        if after_commit:
            checked_after_commit += 1
            if checked_after_commit == 2:
                checked_at = checked - timedelta(seconds=1)

    prepared._capture_launch_witness = capture_later
    prepared._commit_pending_launch = committed
    prepared._verify_witness_clock = move_clock_after_last_custody_check
elif boundary == "revocation-before-pending":
    commit = prepared._commit_pending_launch

    def change_view(*args, **kwargs):
        (root / "authority/revoked.txt").write_text("UNRELATED-REVOKED-FIXTURE\\n")
        commit(*args, **kwargs)

    prepared._commit_pending_launch = change_view
elif boundary == "lost-before-pending-commit":
    begin = SideEffectJournal.begin_private_launch_in

    def interrupt(connection, binding, check, cre_policy, **kwargs):
        calls = 0

        def verify():
            nonlocal calls
            check()
            calls += 1
            if calls == 2:
                os._exit(98)

        return begin(connection, binding, verify, cre_policy, **kwargs)

    SideEffectJournal.begin_private_launch_in = staticmethod(interrupt)
elif boundary == "native-budget":
    def refuse(workspace):
        raise sender.resume.ResumeRefused("RESUME_WALL_BUDGET_EXHAUSTED")

    sender.resume.remaining_seconds = refuse
raise SystemExit(conductor.main(arguments))
"""

    def invoke(holder, sample, expected, boundary):
        args = ["--private-prepared-root", str(root), "--private-envelope", str(envelope),
                "--private-worker-grant", FIXTURE_WORKER_GRANT, "--max-cycles", "1", "--dispatch-private-native"]
        result = subprocess.run(executable + ["-c", child, str(root), holder, str(sample), boundary, *args],
                                cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False)
        if result.returncode != expected:
            response = json.loads(result.stdout) if result.stdout.startswith("{") else None
            summary = {k: response[k] for k in ("status", "rejected", "reason")
                       if isinstance(response, dict) and isinstance(response.get(k), str)
                       and re.fullmatch(r"[A-Z_]{1,100}", response[k])}
            raise AssertionError((boundary, result.returncode, summary, len(result.stderr),
                                  hashlib.sha256(result.stderr.encode()).hexdigest()))
        return json.loads(result.stdout) if result.stdout else None

    def cre_rows():
        with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as connection:
            return (connection.execute("SELECT status,receipt FROM cre_side_effects").fetchall(),
                    connection.execute("SELECT record FROM cre_events").fetchall())

    config = root / "cli-home/.fabro"
    config.mkdir(parents=True, mode=0o700)
    auth_file = config / "auth.json"
    auth = {"servers": {primary[1]: {"kind": "dev-token", "token": primary[2],
                                    "logged_in_at": datetime.now(UTC).isoformat()}}}
    auth_file.write_bytes(canonical(auth))
    (config / "settings.toml").write_text(
        '_version = 1\n[cli.target]\ntype = "http"\nurl = ' + json.dumps(primary[1] + "/api/v1") + "\n"
    )
    initial = before["afo_leases"][0][3]
    assert cre_rows() == ([], [])
    for boundary, code in (("native-budget", "PRIVATE_FABRO_NATIVE_BUDGET_UNVERIFIED"),
                           ("occupied-port", "PRIVATE_FABRO_DENIED_PORT_UNAVAILABLE")):
        assert invoke("1", initial, 1, boundary) == {"rejected": code}
        assert cre_rows() == ([], [])
    provider.close()
    auth["servers"][primary[1]]["token"] = "fabro_dev_wrong"
    auth_file.write_bytes(canonical(auth))
    assert invoke("1", initial, 1, "wrong-token") == {"rejected": "PRIVATE_FABRO_CREDENTIAL_UNVERIFIED"}
    assert cre_rows() == ([], [])
    server_env = primary[3] / "server.env"
    original_env = server_env.read_bytes()
    try:
        server_env.write_bytes(original_env.replace(primary[2].encode(), b"fabro_dev_wrong"))
        assert invoke("1", initial, 1, "catalog-authentication") == {
            "rejected": "PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE",
        }
        assert cre_rows() == ([], [])
    finally:
        server_env.write_bytes(original_env)
    auth["servers"][primary[1]]["token"] = primary[2]
    auth_file.write_bytes(canonical(auth))
    assert invoke("2", initial, 1, "competing-owner") == {"rejected": "PRIVATE_PREPARED_SCHEDULER_BUSY"}
    assert cre_rows() == ([], [])
    try:
        assert invoke("1", initial, 1, "revocation-before-pending") == {"rejected": "PREFLIGHT_COHORT_AUTHORITY_CHANGED"}
        assert cre_rows() == ([], []) and not primary[4].run_inventory().rows
    finally:
        (root / "authority/revoked.txt").unlink(missing_ok=True)

    original_cre = sha256_file(journal)
    assert invoke("1", initial, 98, "lost-before-pending-commit") is None
    sidecar = journal.with_name(journal.name + "-journal")
    cold = sidecar.read_bytes()
    assert len(cold) >= 512 and cold[:12] == bytes(12) and sha256_file(journal) == original_cre
    assert not primary[4].run_inventory().rows

    code = {"positive": 0, "lost": 90}.get(mode, 2)
    response = invoke("1", initial, code, mode)
    committed = snapshot("after-native-send")
    effects, audit = cre_rows()
    assert not sidecar.exists()
    assert len(effects) == len(audit) == 1 and effects[0][0] == "PENDING"
    pending = json.loads(effects[0][1])
    audit_record = json.loads(audit[0][0])
    assert audit_record["evidence_sha256"] == pending["binding_sha256"]
    assert set(audit_record["payload"]) == {"op_class", "replay_class", "state", "receipt_kind"}
    assert "launch_authority" not in audit[0][0]
    witness = pending["launch_authority"]
    witness_sha = private_launch_authority_digest(witness)
    assert witness_sha == sha256_bytes(canonical(witness))
    for role, location, ref in (("product", root / "authority/product", "AUTH-PRIVATE-NATIVE-FIXTURE"),
                                ("worker", root / "authority", FIXTURE_WORKER_GRANT)):
        names = {"policy": "afo.yaml", "signers": "allowed-signers", "grant": f"{ref}.json", "signature": f"{ref}.sig",
                 "revocations": "revoked.txt"}
        if role == "worker":
            names.update(manifest="manifest.json", worker_policy="worker.yaml")
        assert witness[role]["ref"] == ref
        for slot, name in names.items():
            artifact = witness[role]["files"][slot]
            current = location / name
            if artifact is None:
                assert slot == "revocations" and not current.exists()
            else:
                assert sha256_file(current) == sha256_bytes(base64.b64decode(artifact["base64"], validate=True))
    held = {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_CLAIM_HELD"}
    assert invoke("1", initial, 2, "replay") == held
    assert invoke("2", committed["afo_leases"][0][3], 2, "replay") == held
    assert snapshot("after-native-send-replay") == committed
    assert cre_rows() == (effects, audit)
    for table in ("afo_attempts", "afo_product_jobs", "afo_mission_executions", "afo_execution_liveness",
                  "afo_resource_ownership", "afo_request_ledger"):
        assert before[table] == committed[table]
    assert len(committed["afo_request_ledger"]) == 0
    assert not peer[4].run_inventory().rows
    stage_path = detail / "stages/intake.json"
    product_path = workspace / ".forge-run/durable-binding.json"
    product = json.loads(product_path.read_bytes())
    sealed = json.loads((root / "intake/launch.json").read_bytes())
    worker_root = root / sealed["worker"]["root_name"]
    for key in ("order_id", "attempt_id", "job_id", "nonce", "operations_epoch"):
        assert witness[key] == product[key]
    assert witness["operations_lock_id"] == sealed["operations"]["lock_id"]
    assert witness["manifest_sha256"] == sha256_file(root / "intake/launch.json")
    assert witness["source_revision"] == sealed["native"]["factory_revision"]
    assert witness["boot_id"] == instance.boot_id
    offset = 2 if mode == "clock-rollback" else 0
    assert witness["verified_at"] == datetime.fromtimestamp(initial + offset, UTC).isoformat(timespec="microseconds")
    assert witness["worker_marker_sha256"] == sha256_file(worker_root / swe3_preflight_cohort.MARKER)
    worker_info = (worker_root / "preflight").stat()
    assert witness["worker_output_id"] == [worker_info.st_dev, worker_info.st_ino]
    booking = json.loads(committed["afo_product_jobs"][0][1])
    worker_manifest = json.loads((root / "authority/manifest.json").read_bytes())
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    cutoffs = [sealed["expires_epoch_ms"], worker_manifest["expires_epoch_ms"], Fraction(booking["deadline_epoch"]) * 1000 // 1]
    for role in ("product", "worker"):
        cutoffs.append((datetime.fromisoformat(witness[role]["expires_at"]) - epoch) // timedelta(milliseconds=1))
    # SQLite stores the product deadline as a REAL. When its seconds value
    # rounds down, its exact millisecond floor can precede the signed cutoff.
    assert min(cutoffs) == witness["deadline_epoch_ms"]
    exact = ExpectedRun(FIXTURE_ORDER, product["attempt_id"], product["job_id"], product["nonce"],
                        str(workspace), native["files"]["graph"])
    fence, = [row for row in committed["afo_execution_evidence"] if row[1].startswith(PRIVATE_SEND_FENCE_PREFIX)]
    fence_record = json.loads(fence[2])
    assert witness["send_fence_sha256"] == fence[3]
    for key in ("scheduler_epoch", "lease_epoch"):
        assert witness[key] == fence_record[key]

    def file_id(path):
        info = path.stat(follow_symlinks=False)
        return info.st_dev, info.st_ino

    recovered = PrivateLaunchBinding(
        product["order_id"], json.loads(envelope.read_bytes())["manifest_sha256"], product["operations_epoch"],
        file_id(root / "conductor/private-prepared.sqlite3"), file_id(journal), file_id(stage_path.parent),
        exact, instance, PrivateLaunchPreparation(fence[3], file_id(product_path), digest(product), witness_sha),
    )
    assert recovered.sha256() == pending["binding_sha256"]
    if capture_binding is not None:
        capture_binding.append(recovered)
    report = {"send_mode": mode, "send_exit": code, "cre_binding_sha256": pending["binding_sha256"],
              "launch_authority_sha256": witness_sha, "launch_authority_grants": 2, "pre_pending_revocation_refused": True,
              "witness_before_commit_exit": 98, "witness_cold_rollback_sha256": sha256_bytes(cold),
              "settlement_replay": True, "cre_pending_count": 1, "cre_audit_count": 1}
    if mode not in ("positive", "lost"):
        reason = {"postcommit": EXPIRED, "clock-rollback": "PRIVATE_LAUNCH_AUTHORITY_INVALID", "cli-timeout": "PRIVATE_FABRO_CLI_TIMEOUT",
                  "cli-nonzero": "PRIVATE_FABRO_CLI_EXIT", "cli-spawn": "PRIVATE_FABRO_EXEC_UNCONFIRMED"}[mode]
        assert response == {"status": "SETTLEMENT_REQUIRED", "reason": reason}
        assert not stage_path.exists() and not primary[4].run_inventory().rows
        return {**report, "reason": reason}, committed

    if defer_terminal:
        def running():
            observation = observe_run(instance, exact, token=primary[2])
            return observation if observation and observation.native_state == "running" else None

        observed = load_probe("fabro-identity").wait_for(running, primary[0])
        assert not stage_path.exists()
        assert len(primary[4].run_inventory().rows) == 1 and snapshot("before-native-terminal") == committed
        return {**report, "original_runs": 1, "native_run": observed.run_id, "native_state": observed.native_state,
                "native_graph_sha256": exact.graph_sha256, "denied_provider_url": native["denied_provider_url"]}, committed

    def terminal():
        inspection = observe_run(instance, exact, token=primary[2])
        return inspection if inspection and inspection.native_state in {"succeeded", "failed"} else None

    observed = load_probe("fabro-identity").wait_for(terminal, primary[0])
    if mode == "positive":
        assert response["status"] == "NATIVE_OBSERVED" and response["run_id"] == observed.run_id
    token_usage = primary[4].get_run(observed.run_id)["usage"]["tokens"]
    assert not any(token_usage.values())
    native_terminal = observe_run(instance, exact, token=primary[2], returned_id=observed.run_id, terminal_evidence=True)
    assert len(primary[4].run_inventory().rows) == 1 and snapshot("after-native-intake-event-read") == committed
    result = {**report, "original_runs": 1, "native_run": observed.run_id, "native_state": observed.native_state,
              "token_usage": token_usage, "denied_provider_url": native["denied_provider_url"]}
    if fail_intake:
        assert native_terminal.native_state == "failed" and native_terminal.terminal.reason == "workflow_error"
        assert native_terminal.terminal.intake is None and not stage_path.exists()
        return {**result, "native_terminal_reason": native_terminal.terminal.reason}, committed
    assert native_terminal.native_state == "succeeded" and native_terminal.terminal.reason == "completed"
    if hint_journal is not None:
        with hint_journal.s.conn() as connection:
            assert hint_journal.note_private_launch(connection, recovered, lambda: None, "DONE", observed.run_id)
    events = list(primary[4].iter_events(observed.run_id))
    completed, = [event for event in events if event["event"] == "stage.completed" and event.get("node_id") == "intake"]
    run_completed, = [event for event in events if event["event"] == "run.completed"]
    stage = json.loads(stage_path.read_bytes())
    assert stage["order"] == native["order_sha256"] and stage["evidence"]["swe2"] == native["input_receipt"]
    assert stage["sha256"] == swe3_order.identity(stage["evidence"])
    assert sorted(path.stem for path in stage_path.parent.glob("*.json")) == ["intake"]
    intake = native_terminal.terminal.intake
    assert intake.sequence == completed["seq"] and intake.event_sha256 == digest(completed)
    assert intake.receipt_sha256 == sha256_file(stage_path)
    assert native_terminal.terminal.run_event_sequence == run_completed["seq"] > completed["seq"]
    assert native_terminal.terminal.run_event_sha256 == digest(run_completed)
    return {**result,
            "native_stage_receipt": stage["sha256"], "native_intake_event_seq": completed["seq"],
            "native_run_event_sequence": run_completed["seq"], "native_run_event_sha256": digest(run_completed),
            "native_intake_event_sha256": digest(completed), "native_intake_file_sha256": intake.receipt_sha256}, committed


def rehearse_native_confirmation(executable, root, envelope, journal, workspace, detail, before, snapshot, native,
                                  *, test_adoption=False):
    child = """
import json
import os
import sys
from datetime import UTC, datetime
from forge_factory.afo import conductor, private_native_dispatch, private_prepared_launch as prepared
from forge_factory.fabro import private_observation
from forge_factory.reliability.recovery import SideEffectJournal

sample, fault, *arguments = sys.argv[1:]
observed_at = datetime.fromtimestamp(float(sample), UTC)

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return observed_at.astimezone(tz or UTC)

prepared.datetime = FixtureClock
if fault in ("before-commit", "after-commit"):
    confirm = SideEffectJournal.confirm_private_launch_in

    def interrupt(connection, binding, check, policy, observation):
        count = 0

        def verify():
            nonlocal count
            check()
            count += 1
            if count == 2 and fault == "before-commit":
                os._exit(91)

        try:
            changed = confirm(connection, binding, verify, policy, observation)
        except Exception as exc:
            print(f"Confirmation fault point was not reached: {type(exc).__name__}", file=sys.stderr)
            raise
        assert changed and fault == "after-commit"
        os._exit(92)

    SideEffectJournal.confirm_private_launch_in = staticmethod(interrupt)
elif fault == "absent":
    private_observation.observe_run = lambda *args, **kwargs: None
elif fault in ("forbid-http", "late-expiry"):
    def forbidden(*args, **kwargs):
        raise AssertionError("Corrupt or unauthorized custody reached observation")

    private_observation.observe_run = forbidden
    if fault == "late-expiry":
        credentials = private_native_dispatch._credentials

        def expire_after_credentials(snapshot, instance):
            global observed_at
            result = credentials(snapshot, instance)
            manifest = json.loads((snapshot.root / "intake/launch.json").read_bytes())
            observed_at = datetime.fromtimestamp(manifest["expires_epoch_ms"] / 1000, UTC)
            return result

        private_native_dispatch._credentials = expire_after_credentials

raise SystemExit(conductor.main(arguments))
"""

    def invoke(checked_at, expected=0, fault="none", *, action="--confirm-private-native"):
        args = ["--private-prepared-root", str(root), "--private-envelope", str(envelope),
                "--private-worker-grant", FIXTURE_WORKER_GRANT, "--max-cycles", "1", action]
        result = subprocess.run(executable + ["-c", child, str(checked_at), fault, *args], cwd=REPO_ROOT,
                                capture_output=True, text=True, timeout=60, check=False)
        assert result.returncode == expected, (
            fault, result.returncode, sha256_bytes(result.stdout.encode()), sha256_bytes(result.stderr.encode()),
        )
        return json.loads(result.stdout) if result.stdout else None

    def history():
        with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as connection:
            return (connection.execute("SELECT status,receipt FROM cre_side_effects ORDER BY seq").fetchall(),
                    connection.execute("SELECT record FROM cre_events ORDER BY seq").fetchall())

    lease_deadline = before["afo_leases"][0][3]
    original_queue = sha256_file(root / "conductor/private-prepared.sqlite3")
    pending = history()
    assert tuple(map(len, pending)) == (1, 1)
    original_journal = journal.read_bytes()
    invalid_witnesses = [
        ("removed", "PRIVATE_LAUNCH_HISTORY_CONFLICT"), ("other-nonce", "PRIVATE_LAUNCH_AUTHORITY_INVALID"),
        ("edited-kernel-clock", "PRIVATE_LAUNCH_HISTORY_CONFLICT"),
    ]
    for mode, reason in invalid_witnesses:
        modified = json.loads(pending[0][0][1])
        if mode == "removed":
            del modified["launch_authority"]
        elif mode == "other-nonce":
            modified["launch_authority"]["nonce"] = "foreign-fixture-nonce"
        else:
            modified["launch_authority"]["boottime_ns"] -= 1
        try:
            with closing(sqlite3.connect(journal)) as connection, connection:
                trigger, = connection.execute("SELECT sql FROM sqlite_schema WHERE name='cre_side_effects_no_update'").fetchone()
                connection.execute("DROP TRIGGER cre_side_effects_no_update")
                connection.execute("UPDATE cre_side_effects SET receipt=?", (canonical(modified).decode(),))
                connection.execute(trigger)
            assert invoke(lease_deadline, 1, "forbid-http") == {"rejected": reason}
        finally:
            journal.write_bytes(original_journal)
    revocations = root / "authority/revoked.txt"
    assert not revocations.exists()
    try:
        revocations.write_text("UNRELATED-REVOKED-FIXTURE\n")
        assert invoke(lease_deadline, 2, "absent") == {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_FABRO_RUN_UNOBSERVED"}
        revocations.write_text(FIXTURE_WORKER_GRANT + "\n")
        assert invoke(lease_deadline, 1, "forbid-http") == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
    finally:
        revocations.unlink()

    authority = root / "authority"
    grant_path = authority / f"{FIXTURE_WORKER_GRANT}.json"
    signature = grant_path.with_suffix(".sig")
    signers = authority / "allowed-signers"
    original_authority = {path: path.read_bytes() for path in (grant_path, signature, signers)}
    replacement = json.loads(original_authority[grant_path])
    replacement["approval_evidence_ref"] = "fixture:replacement-preflight-worker"
    try:
        with tempfile.TemporaryDirectory(dir=root) as fixture:
            fixture_key = Path(fixture) / "worker-key"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(fixture_key)],
                           check=True, capture_output=True, timeout=15)
            grant_path.write_bytes(canonical(replacement))
            authz.sign(grant_path, fixture_key)
            signers.write_bytes(b"fixture-worker " + fixture_key.with_suffix(".pub").read_bytes())
            decision = authz.verify(replacement, policy_sha256=replacement["policy_sha256"], mode="PILOT",
                                    action="het_preflight_check", request={"order_id": FIXTURE_ORDER},
                                    now=datetime.fromtimestamp(lease_deadline, UTC),
                                    base=authority, allowed_signers=signers)
            assert decision.allow, decision.code
            assert invoke(lease_deadline, 1, "forbid-http") == {"rejected": "PRIVATE_LAUNCH_AUTHORITY_INVALID"}
    finally:
        for path, body in original_authority.items():
            path.write_bytes(body)

    if test_adoption:
        assert invoke(lease_deadline, 2, "forbid-http", action="--adopt-private-native") == {
            "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_LAUNCH_CONFIRMATION_REQUIRED",
        }
    assert invoke(lease_deadline, 2, "absent") == {
        "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_FABRO_RUN_UNOBSERVED",
    }

    stages = detail / "stages"
    original_stages = stages.with_name("stages-proof-original")
    stages.rename(original_stages)
    stages.mkdir(mode=0o700)
    try:
        assert invoke(lease_deadline, 1, "forbid-http") == {"rejected": "PRIVATE_LAUNCH_HISTORY_CONFLICT"}
    finally:
        stages.rmdir()
        original_stages.rename(stages)

    binding_path = workspace / ".forge-run/durable-binding.json"
    original_binding = binding_path.with_suffix(".proof-original")
    binding_path.rename(original_binding)
    binding_path.write_bytes(original_binding.read_bytes())
    binding_path.chmod(0o400)
    try:
        assert invoke(lease_deadline, 1, "forbid-http") == {"rejected": "PRIVATE_LAUNCH_HISTORY_CONFLICT"}
    finally:
        binding_path.unlink()
        original_binding.rename(binding_path)

    try:
        with closing(sqlite3.connect(journal)) as connection, connection:
            trigger, = connection.execute("SELECT sql FROM sqlite_schema WHERE name='cre_events_no_update'").fetchone()
            connection.execute("DROP TRIGGER cre_events_no_update")
            connection.execute("UPDATE cre_events SET ts_utc='2025-01-01T00:00:00Z'")
            connection.execute(trigger)
        assert invoke(lease_deadline, 1, "forbid-http") == {"rejected": "PRIVATE_LAUNCH_AUDIT_CONFLICT"}
    finally:
        journal.write_bytes(original_journal)

    cutoff = json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"] / 1000
    assert invoke(cutoff, 1, "forbid-http") == {"rejected": EXPIRED}
    assert invoke(lease_deadline, 1, "late-expiry") == {"rejected": EXPIRED}
    assert history() == pending and snapshot("before-native-confirmation") == before

    assert invoke(lease_deadline, 91, "before-commit") is None
    sidecar = journal.with_name(journal.name + "-journal")
    assert sidecar.read_bytes()[:12] == bytes(12)
    assert journal.read_bytes() == original_journal
    assert history() == pending
    assert invoke(lease_deadline, 92, "after-commit") is None
    assert not sidecar.exists()
    committed = history()
    assert tuple(map(len, committed)) == (2, 2)
    assert committed[0][0] == pending[0][0] and committed[1][0] == pending[1][0]
    receipt = {"kind": "confirmed", "binding_sha256": native["cre_binding_sha256"], "run_id": native["native_run"]}
    assert committed[0][1] == ("DONE", canonical(receipt).decode())
    audit = json.loads(committed[1][1][0])
    assert audit["evidence_sha256"] == native["cre_binding_sha256"]
    assert audit["payload"]["confirmation_receipt_sha256"] == digest(receipt)

    # Only the original PENDING receipt may carry this authenticated witness.
    confirmed_journal = journal.read_bytes()
    copied = {**receipt, "launch_authority": json.loads(pending[0][0][1])["launch_authority"]}
    try:
        with closing(sqlite3.connect(journal)) as connection, connection:
            trigger, = connection.execute("SELECT sql FROM sqlite_schema WHERE name='cre_side_effects_no_update'").fetchone()
            connection.execute("DROP TRIGGER cre_side_effects_no_update")
            connection.execute("UPDATE cre_side_effects SET receipt=? WHERE status='DONE'", (canonical(copied).decode(),))
            connection.execute(trigger)
        assert invoke(lease_deadline + 1, 1, "forbid-http") == {"rejected": "PRIVATE_LAUNCH_HISTORY_CONFLICT"}
    finally:
        journal.write_bytes(confirmed_journal)

    written = sha256_file(journal)
    assert invoke(lease_deadline + 1) == {"status": "NATIVE_CONFIRMED", "run_id": native["native_run"],
                                          "binding_sha256": native["cre_binding_sha256"], "replayed": True}
    assert not sidecar.exists() and sha256_file(journal) == written and history() == committed
    assert snapshot("after-native-confirmation") == before
    assert sha256_file(root / "conductor/private-prepared.sqlite3") == original_queue
    return {"confirmation_precommit_exit": 91, "confirmation_postcommit_exit": 92,
            "confirmation_rejects_stripped_and_edited_witness": True,
            "confirmation_rejects_witness_copied_to_later_receipt": True,
            "confirmation_rejects_valid_replacement_worker_grant": True,
            "confirmation_replayed": True, "confirmation_receipt_sha256": digest(receipt),
            "confirmation_audit_sha256": digest(audit), "confirmation_queue_sha256": original_queue}


def rehearse_native_adoption(executable, root, envelope, journal, before, snapshot, native, *, project_stage_adoption=False,
                             retain_stage_adoption=False):
    child = """
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from forge_factory.afo import conductor, private_prepared_launch as prepared
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.fabro import private_observation

sample, fault, *arguments = sys.argv[1:]
observed_at = datetime.fromtimestamp(float(sample), UTC)

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return observed_at.astimezone(tz or UTC)

prepared.datetime = FixtureClock
if fault == "after-cas":
    adopt = Executions.adopt_private_in

    def interrupt(*args, **kwargs):
        adopt(*args, **kwargs)
        os._exit(93)

    Executions.adopt_private_in = interrupt
elif fault == "after-commit":
    transaction = prepared._ParkedIntake._existing_transaction
    finish = os.fsync
    armed = None

    def interrupt(descriptor):
        if armed == descriptor:
            os._exit(94)
        finish(descriptor)

    @contextmanager
    def crash_before_fsync(owner, *args, **kwargs):
        global armed
        verify = kwargs["before_commit"]

        def verify_and_arm(connection):
            global armed
            verify(connection)
            armed = owner.directory

        kwargs["before_commit"] = verify_and_arm
        with transaction(owner, *args, **kwargs) as result:
            yield result

    os.fsync = interrupt
    prepared._ParkedIntake._existing_transaction = crash_before_fsync
elif fault == "stale-observation":
    observe = private_observation.observe_run
    transition = prepared.Store._transition
    proof = None

    def remember(*args, **kwargs):
        global proof
        proof = observe(*args, **kwargs)
        return proof

    def expire_after_projection(*args, **kwargs):
        result = transition(*args, **kwargs)
        object.__setattr__(proof, "observed_boottime", proof.observed_boottime - 2)
        return result

    private_observation.observe_run = remember
    prepared.Store._transition = expire_after_projection
elif fault == "conflicting-native":
    observe = private_observation.observe_run

    def conflicting(*args, **kwargs):
        return replace(observe(*args, **kwargs), run_id="different-native-run")

    private_observation.observe_run = conflicting
elif fault == "expiry-at-commit":
    transaction = prepared._ParkedIntake._existing_transaction

    @contextmanager
    def expire_before_commit(owner, *args, **kwargs):
        verify = kwargs["before_commit"]

        def verify_and_expire(connection):
            global observed_at
            verify(connection)
            manifest = json.loads((Path(owner.root) / "intake/launch.json").read_bytes())
            observed_at = datetime.fromtimestamp(manifest["expires_epoch_ms"] / 1000, UTC)

        kwargs["before_commit"] = verify_and_expire
        with transaction(owner, *args, **kwargs) as result:
            yield result

    prepared._ParkedIntake._existing_transaction = expire_before_commit
elif fault == "forbid-http":
    def forbidden(*args, **kwargs):
        raise AssertionError("Corrupt or unauthorized custody reached observation")

    private_observation.observe_run = forbidden

if fault.startswith("stage-project"):
    from forge_factory.afo.durable import Refused
    from forge_factory.afo.queue import QueueError
    from forge_factory.common import REPO_ROOT
    from forge_factory.afo import product_job

    connect = prepared._private_connection
    def require_readonly(*args, **kwargs):
        if not kwargs.get("readonly"):
            os._exit(98)
        return connect(*args, **kwargs)

    def forbid_write(*args, **kwargs):
        os._exit(97)

    prepared._private_connection = require_readonly
    prepared._PrivateJournal.clear_cold_rollback = forbid_write
    prepared._ParkedIntake.clear_cold_queue_rollback = forbid_write
    prepared._ParkedIntake._existing_transaction = forbid_write
    if fault in ("stage-project-forbid-http", "stage-project-retain-forbid-http"):
        private_observation.observe_run = forbid_write
    elif fault == "stage-project-cross-cutoff":
        original_record = prepared._stage_adoption_record
        def cross_cutoff(*args, **kwargs):
            global observed_at
            record = original_record(*args, **kwargs)
            observed_at = prepared._milliseconds_utc(record["expires_epoch_ms"])
            return record
        prepared._stage_adoption_record = cross_cutoff
    elif fault == "stage-project-source-after":
        original_record = prepared._stage_adoption_record
        original_read = prepared._read_live_send_fence
        original_checkout = prepared._checkout
        projected = checked = False
        def remember_projection(*args, **kwargs):
            global projected
            record = original_record(*args, **kwargs)
            projected = True
            return record
        def change_checkout_after_read(*args, **kwargs):
            global checked
            result = original_read(*args, **kwargs)
            if projected:
                checked = True
            return result
        def changed_checkout(*args, **kwargs):
            if checked:
                raise Refused(prepared.INPUT_CHANGED)
            return original_checkout(*args, **kwargs)
        prepared._stage_adoption_record = remember_projection
        prepared._read_live_send_fence = change_checkout_after_read
        prepared._checkout = changed_checkout
    elif fault in ("stage-project-invalid-type", "stage-project-invalid-scope"):
        original_record = prepared._stage_adoption_record
        def malformed(evidence, projection, binding, confirmed):
            if fault == "stage-project-invalid-type":
                adoption = {**projection.adoption, "operations_epoch": True}
                return original_record(evidence, replace(projection, adoption=adoption), binding, confirmed)
            projection.reservation.job["execution_scope"] = "UNBOUND_FIXTURE_SCOPE"
            return original_record(evidence, projection, binding, confirmed)
        prepared._stage_adoption_record = malformed
    elif fault in ("stage-project-retain-workspace-after", "stage-project-retain-expire-after"):
        import shutil
        original_retain = product_job.retain_private_stage_adoption
        def after_publication(directory, record, **kwargs):
            global observed_at
            result = original_retain(directory, record, **kwargs)
            if fault == "stage-project-retain-workspace-after":
                named = Path(record["workspace"]) / ".forge-run"
                original = named.with_name(".forge-run-retained-fixture")
                named.rename(original)
                shutil.copytree(original, named, symlinks=True)
            else:
                observed_at = prepared._milliseconds_utc(record["expires_epoch_ms"])
            return result
        product_job.retain_private_stage_adoption = after_publication
    root = Path(arguments[arguments.index("--private-prepared-root") + 1])
    envelope = Path(arguments[arguments.index("--private-envelope") + 1])
    grant = arguments[arguments.index("--private-worker-grant") + 1]
    try:
        result = prepared._confirm_prepared_native(root, REPO_ROOT, prepared.read_prepared_envelope(envelope), grant,
                                                   adopt=fault != "stage-project-without-adopt", project_stage_adoption=True,
                                                   retain_stage_adoption=fault.startswith("stage-project-retain"))
    except (Refused, QueueError) as exc:
        print(json.dumps({"rejected": exc.code}))
        raise SystemExit(1)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(2 if result.get("status") == "SETTLEMENT_REQUIRED" else 0)

raise SystemExit(conductor.main(arguments))
"""

    def invoke(checked_at, expected=0, fault="none", *, grant=FIXTURE_WORKER_GRANT, action="--adopt-private-native"):
        args = ["--private-prepared-root", str(root), "--private-envelope", str(envelope),
                "--private-worker-grant", grant, "--max-cycles", "1", action]
        result = subprocess.run(executable + ["-c", child, str(checked_at), fault, *args], cwd=REPO_ROOT,
                                capture_output=True, text=True, timeout=60, check=False)
        assert result.returncode == expected, (fault, result.returncode, result.stdout, result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    queue_path = root / "conductor/private-prepared.sqlite3"
    original_queue = sha256_file(queue_path)
    original_cre = sha256_file(journal)
    sidecar = queue_path.with_name(queue_path.name + "-journal")
    lease_deadline = before["afo_leases"][0][3]
    cutoff = json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"] / 1000
    assert native["native_state"] in {"running", "succeeded", "failed"}
    if project_stage_adoption:
        assert invoke(lease_deadline, 1, "stage-project-without-adopt") == {"rejected": "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"}
        assert invoke(lease_deadline, 1, "stage-project-forbid-http") == {"rejected": "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"}
        assert sha256_file(queue_path) == original_queue and sha256_file(journal) == original_cre
    assert invoke(lease_deadline, 1, "forbid-http", grant="WRONG") == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
    assert invoke(cutoff, 1, "forbid-http") == {"rejected": EXPIRED}
    assert invoke(lease_deadline, 2, "stale-observation") == {
        "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_LAUNCH_OBSERVATION_STALE",
    }
    assert invoke(lease_deadline, 2, "conflicting-native") == {
        "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_LAUNCH_NATIVE_ID_CONFLICT",
    }
    assert invoke(lease_deadline, 2, "expiry-at-commit") == {"status": "SETTLEMENT_REQUIRED", "reason": EXPIRED}
    assert sha256_file(queue_path) == original_queue and snapshot("after-expired-observation") == before
    assert invoke(lease_deadline, 93, "after-cas") is None
    assert sidecar.read_bytes()[:12] == bytes(12)
    assert sha256_file(queue_path) == original_queue and snapshot("after-adoption-cas-loss") == before
    assert invoke(lease_deadline, 94, "after-commit") is None
    assert not sidecar.exists()
    adopted = snapshot("adoption-committed")
    assert {name for name in before if before[name] != adopted[name]} == {
        "afo_schema_version", "sqlite_schema", "afo_attempts", "afo_commands_outbox", "afo_work_orders",
        "afo_execution_liveness", "afo_execution_evidence", "afo_lifecycle_events",
    }
    assert adopted["afo_schema_version"][-1][0] == 13
    attempt, = adopted["afo_attempts"]
    command, = adopted["afo_commands_outbox"]
    assert attempt[3] == "RUNNING" and json.loads(attempt[4])["fabro_run_id"] == native["native_run"]
    assert command[7] == "ACKED" and command[10] == 1 and command[9] == f"fabro_run:{native['native_run']}"
    assert [row[3] for row in adopted["afo_lifecycle_events"][len(before["afo_lifecycle_events"]):]] == [
        "afo.attempt_running", "afo.state_running",
    ]
    execution = json.loads(adopted["afo_execution_liveness"][0][3])
    assert execution["revision"] == 3 and execution["admission_state"] == "NATIVE_ACCEPTED"
    assert execution["native_run_ids"] == [native["native_run"]] and execution["resource_lease"] == "HELD"
    row, = [entry for entry in adopted["afo_execution_evidence"] if entry[1] == "PRIVATE_PREPARED_NATIVE_ADOPTION"]
    record = json.loads(row[2])
    assert digest(record) == row[3] and record["binding_sha256"] == native["cre_binding_sha256"]
    assert record["confirmation_sha256"] == native["confirmation_receipt_sha256"]
    with closing(sqlite3.connect(queue_path)) as connection, connection:
        for statement in (
            "UPDATE afo_attempts SET state='SUCCEEDED'",
            "UPDATE afo_commands_outbox SET ack_ref='different'",
            "UPDATE afo_work_orders SET created_utc='changed'",
            "UPDATE afo_execution_liveness SET record=json_set(record,'$.resource_lease','RELEASED')",
            "DELETE FROM afo_execution_evidence WHERE kind='PRIVATE_PREPARED_NATIVE_ADOPTION'",
        ):
            try:
                connection.execute(statement)
            except sqlite3.IntegrityError as exc:
                assert "PRIVATE_PREPARED_ROUTE_FENCED" in str(exc)
            else:
                raise AssertionError("Adopted custody accepted an out-of-sequence write")
    written = sha256_file(queue_path)
    assert invoke(lease_deadline + 1) == {"status": "NATIVE_ADOPTED", "run_id": native["native_run"],
                                          "adoption_sha256": row[3], "replayed": True}
    assert invoke(lease_deadline + 1, action="--confirm-private-native") == {
        "status": "NATIVE_CONFIRMED", "run_id": native["native_run"],
        "binding_sha256": native["cre_binding_sha256"], "replayed": True,
    }
    assert sha256_file(queue_path) == written and sha256_file(journal) == original_cre and not sidecar.exists()
    assert snapshot("after-adoption-replay") == adopted
    original_bytes = queue_path.read_bytes()
    try:
        with closing(sqlite3.connect(queue_path)) as connection, connection:
            connection.execute("DELETE FROM afo_lifecycle_events WHERE type='afo.attempt_running'")
        assert invoke(lease_deadline + 1, 1, "forbid-http") == {"rejected": "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"}
        if project_stage_adoption:
            assert invoke(lease_deadline + 1, 1, "stage-project-forbid-http") == {"rejected": "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"}
    finally:
        queue_path.write_bytes(original_bytes)
    assert sha256_file(queue_path) == written and snapshot("after-adoption-event-control") == adopted
    journal_bytes = journal.read_bytes()
    try:
        with closing(sqlite3.connect(journal)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            for table, field, key in (
                ("cre_events", "record", "$.payload.receipt_kind"),
                ("cre_side_effects", "receipt", "$.kind"),
            ):
                name = f"{table}_no_delete"
                trigger, = connection.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()
                connection.execute(f"DROP TRIGGER {name}")
                deleted = connection.execute(f"DELETE FROM {table} WHERE json_extract({field},?)='confirmed'", (key,))
                assert deleted.rowcount == 1, (table, deleted.rowcount)
                connection.execute(trigger)
        assert invoke(lease_deadline + 1, 1, "forbid-http") == {"rejected": "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"}
        if project_stage_adoption:
            assert invoke(lease_deadline + 1, 1, "stage-project-forbid-http") == {"rejected": "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"}
    finally:
        journal.write_bytes(journal_bytes)
    assert sha256_file(journal) == original_cre and sha256_file(queue_path) == written
    output = {"adoption_precommit_exit": 93, "adoption_postcommit_exit": 94, "adoption_replayed": True,
            "adoption_receipt_sha256": row[3], "adoption_queue_sha256": written,
            "adoption_execution_revision": 3, "adoption_resource_lease": "HELD"}
    if project_stage_adoption:
        output.update(rehearse_stage_adoption_projection(root, journal, record, row[3], adopted, snapshot, invoke, lease_deadline,
                                                         retain_stage_adoption=retain_stage_adoption))
    return output, adopted


def rehearse_stage_adoption_projection(root, journal, adoption, adoption_sha, adopted, snapshot, invoke, lease_deadline, *,
                                       retain_stage_adoption=False):
    queue_path = root / "conductor/private-prepared.sqlite3"
    manifest_path = root / "intake/launch.json"
    manifest = json.loads(manifest_path.read_bytes())
    worker_root = root / manifest["worker"]["root_name"]
    worker_manifest = json.loads((root / "authority/manifest.json").read_bytes())
    workspace = root / "workorders" / manifest["native"]["work_order"] / "workspace"
    detail = workspace.parent / "detailed-design"
    job = json.loads(adopted["afo_product_jobs"][0][1])
    with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as reader:
        pending, = reader.execute("SELECT receipt FROM cre_side_effects WHERE json_extract(receipt,'$.kind')='pending'").fetchone()
        confirmed, = reader.execute("SELECT receipt FROM cre_side_effects WHERE json_extract(receipt,'$.kind')='confirmed'").fetchone()
    witness = json.loads(pending)["launch_authority"]
    confirmed = json.loads(confirmed)
    worker_info = (worker_root / "preflight").stat()
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    product_ms = Fraction(job["deadline_epoch"]) * 1000
    projected_cutoff = min(manifest["expires_epoch_ms"], worker_manifest["expires_epoch_ms"], product_ms // 1,
                           *((datetime.fromisoformat(witness[role]["expires_at"]) - epoch) // timedelta(milliseconds=1)
                             for role in ("product", "worker")))
    assert projected_cutoff == witness["deadline_epoch_ms"] == product_ms // 1 < manifest["expires_epoch_ms"]
    assert product_ms != projected_cutoff
    assert witness["manifest_sha256"] == sha256_file(manifest_path) and witness["worker_marker_sha256"] == sha256_file(
        worker_root / swe3_preflight_cohort.MARKER)
    assert digest(adoption) == adoption_sha and digest(confirmed) == adoption["confirmation_sha256"]
    expected = {"schema": "forge-c/private-stage-adoption/1", "through": json.loads((detail / "order.json").read_bytes())["through"],
                "manifest_sha256": sha256_file(manifest_path), "source_revision": manifest["native"]["factory_revision"],
                **{key: adoption[key] for key in ("order_id", "attempt_id", "job_id", "nonce", "operations_epoch", "lease_epoch",
                                                  "run_id", "scheduler_epoch", "binding_sha256", "send_fence_sha256")},
                "work_order": manifest["native"]["work_order"], "workspace": str(workspace), "detail": str(detail),
                "instance_sha256": digest(manifest["fabro"]), "execution_scope": job["execution_scope"],
                "qualification_only": job["qualification_only"], "acceptance": job["acceptance"],
                "adoption_sha256": adoption_sha, "confirmation_sha256": digest(confirmed),
                "worker_manifest_sha256": manifest["worker"]["cohort_manifest_sha256"],
                "worker_marker_sha256": sha256_file(worker_root / swe3_preflight_cohort.MARKER),
                "worker_output_id": [worker_info.st_dev, worker_info.st_ino], "operations_lock_id": manifest["operations"]["lock_id"],
                "files": manifest["native"]["files"], "expires_epoch_ms": projected_cutoff, "adopted_at": adoption["recorded_at"]}
    assert expected["through"] == "intake" and expected["execution_scope"] == "SWE3_INTAKE_NO_INFERENCE"
    assert expected["qualification_only"] is True and expected["acceptance"] == "UNACCEPTED"
    expected_sha = digest(expected)
    expected_reply = {"status": "NATIVE_ADOPTED", "run_id": adoption["run_id"], "adoption_sha256": adoption_sha,
                      "replayed": True, "stage_adoption_sha256": expected_sha}

    def fingerprint():
        protected = {}
        for path in (queue_path, journal, manifest_path, root / "authority/operations.json"):
            info = path.stat()
            protected[path] = (info.st_dev, info.st_ino, sha256_file(path))
        entries = []
        for path in sorted(workspace.rglob("*")):
            info = path.lstat()
            content = os.readlink(path) if path.is_symlink() else sha256_file(path) if path.is_file() else None
            entries.append((str(path.relative_to(workspace)), info.st_ino, info.st_mode, content))
        return protected, entries

    before = fingerprint()
    assert invoke(lease_deadline + 1, 0, "stage-project") == expected_reply
    assert invoke(lease_deadline + 1, 0, "stage-project") == expected_reply
    assert invoke(lease_deadline + 1, 1, "stage-project-source-after") == {"rejected": "PRIVATE_PREPARED_INPUT_CHANGED"}
    for fault in ("stage-project-invalid-type", "stage-project-invalid-scope"):
        assert invoke(lease_deadline + 1, 1, fault) == {"rejected": "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED"}
    assert fingerprint() == before and snapshot("after-stage-adoption-projection") == adopted
    assert invoke(lease_deadline + 1, 1, "stage-project-forbid-http", grant="WRONG") == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
    for db, reason in ((queue_path, "PRIVATE_QUEUE_CUSTODY_CHANGED"), (journal, "PRIVATE_PREPARED_JOURNAL_UNVERIFIED")):
        cold = db.with_name(db.name + "-journal")
        assert not cold.exists()
        cold.write_bytes(bytes(1024))
        try:
            assert invoke(lease_deadline + 1, 1, "stage-project-forbid-http") == {"rejected": reason}
            assert cold.read_bytes() == bytes(1024) and fingerprint() == before
        finally:
            cold.unlink()
    journal_bytes = journal.read_bytes()
    try:
        with closing(sqlite3.connect(journal)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            trigger, = connection.execute("SELECT sql FROM sqlite_schema WHERE name='cre_side_effects_no_update'").fetchone()
            connection.execute("DROP TRIGGER cre_side_effects_no_update")
            changed, = connection.execute("SELECT receipt FROM cre_side_effects WHERE json_extract(receipt,'$.kind')='confirmed'").fetchone()
            changed = json.loads(changed)
            changed["run_id"] = "different-confirmed-run"
            assert connection.execute("UPDATE cre_side_effects SET receipt=? WHERE json_extract(receipt,'$.kind')='confirmed'",
                                      (canonical(changed).decode(),)).rowcount == 1
            connection.execute(trigger)
        disturbed = fingerprint()
        refused = invoke(lease_deadline + 1, 1, "stage-project-forbid-http")
        assert refused.get("rejected") in ("PRIVATE_LAUNCH_AUDIT_CONFLICT", "PRIVATE_LAUNCH_HISTORY_CONFLICT",
                                           "PRIVATE_ADOPTION_PROJECTION_UNVERIFIED")
        assert "stage_adoption_sha256" not in refused and fingerprint() == disturbed
    finally:
        journal.write_bytes(journal_bytes)
    assert fingerprint() == before
    raw_manifest = manifest_path.read_bytes()
    changed_manifest = json.loads(raw_manifest)
    changed_manifest["native"]["factory_revision"] = "0" * 40
    manifest_path.write_bytes(canonical(changed_manifest))
    try:
        disturbed = fingerprint()
        assert invoke(lease_deadline + 1, 1, "stage-project-forbid-http") == {"rejected": "PRIVATE_PREPARED_MANIFEST_INVALID"}
        assert fingerprint() == disturbed
    finally:
        manifest_path.write_bytes(raw_manifest)
    control_path = root / "authority/operations.json"
    raw_control = control_path.read_bytes()
    changed_control = json.loads(raw_control)
    changed_control["epoch"] += 1
    control_path.write_bytes(canonical(changed_control))
    try:
        disturbed = fingerprint()
        assert invoke(lease_deadline + 1, 1, "stage-project-forbid-http") == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
        assert fingerprint() == disturbed
    finally:
        control_path.write_bytes(raw_control)
    assert fingerprint() == before
    at_cutoff = projected_cutoff / 1000
    assert invoke(at_cutoff - .000001, 0, "stage-project") == expected_reply
    assert invoke(at_cutoff, 2, "stage-project") == {"status": "SETTLEMENT_REQUIRED", "reason": EXPIRED}
    assert invoke(lease_deadline + 1, 2, "stage-project-cross-cutoff") == {"status": "SETTLEMENT_REQUIRED", "reason": EXPIRED}
    assert fingerprint() == before and snapshot("after-stage-adoption-refusals") == adopted
    result = {"stage_adoption_projection_sha256": expected_sha, "stage_adoption_projection_replayed": True,
            "stage_adoption_projection_scope": expected["execution_scope"], "stage_adoption_projection_cutoff_ms": projected_cutoff,
            "stage_adoption_projection_predecessor_refused": True, "stage_adoption_projection_sidecar_refused": True,
            "stage_adoption_projection_grant_source_epoch_refused": True, "stage_adoption_projection_exact_cutoff_refused": True,
            "stage_adoption_projection_cross_cutoff_refused": True, "stage_adoption_projection_late_checkout_refused": True,
            "stage_adoption_projection_invalid_type_scope_refused": True, "stage_adoption_projection_changed_confirmation_refused": True,
            "stage_adoption_projection_read_only": True}
    if retain_stage_adoption:
        result.update(rehearse_stage_adoption_retention(workspace, expected, expected_reply, adopted, snapshot, invoke,
                                                       fingerprint, before, lease_deadline))
    return result


def rehearse_stage_adoption_retention(workspace, record, reply, adopted, snapshot, invoke, fingerprint, before, lease_deadline):
    run = workspace / ".forge-run"
    final = run / "private-stage-adoption.json"
    pending = run / ".private-stage-adoption.pending"
    assert not final.exists() and not pending.exists()
    expected_reply = {**reply, "stage_adoption_retained": True}
    expected_bytes = canonical(record)
    final.write_bytes(b"conflicting-fixture")
    final.chmod(0o400)
    try:
        disturbed = fingerprint()
        assert invoke(lease_deadline + 1, 1, "stage-project-retain") == {"rejected": "PRIVATE_STAGE_ADOPTION_RECORD_UNVERIFIED"}
        assert fingerprint() == disturbed and final.read_bytes() == b"conflicting-fixture" and not pending.exists()
    finally:
        final.unlink()
    assert fingerprint() == before
    assert invoke(record["expires_epoch_ms"] / 1000, 2, "stage-project-retain") == {
        "status": "SETTLEMENT_REQUIRED", "reason": EXPIRED,
    }
    assert fingerprint() == before and not final.exists() and not pending.exists()
    assert invoke(lease_deadline + 1, 0, "stage-project-retain") == expected_reply
    identity = final.stat()
    assert final.read_bytes() == expected_bytes and stat.S_IMODE(identity.st_mode) == 0o400
    assert identity.st_nlink == 1 and identity.st_uid == os.getuid() and not pending.exists()
    retained = fingerprint()
    assert retained[0] == before[0]
    existing = [entry for entry in retained[1] if entry[0] != str(final.relative_to(workspace))]
    assert existing == before[1] and snapshot("after-stage-adoption-retention") == adopted
    assert invoke(lease_deadline + 1, 0, "stage-project-retain") == expected_reply
    assert fingerprint() == retained and final.stat().st_ino == identity.st_ino
    try:
        rejected = invoke(lease_deadline + 1, 1, "stage-project-retain-workspace-after")
        assert rejected.get("rejected") in ("PRIVATE_PREPARED_INPUT_CHANGED", "PRIVATE_STAGE_ADOPTION_RECORD_UNVERIFIED")
        original = run.with_name(".forge-run-retained-fixture")
        assert original.is_dir() and original.stat().st_ino != run.stat().st_ino
        assert (original / final.name).stat().st_ino == identity.st_ino and final.read_bytes() == expected_bytes
    finally:
        original = run.with_name(".forge-run-retained-fixture")
        if original.exists():
            shutil.rmtree(run)
            original.rename(run)
    assert fingerprint() == retained
    assert invoke(lease_deadline + 1, 2, "stage-project-retain-expire-after") == {"status": "SETTLEMENT_REQUIRED", "reason": EXPIRED}
    assert fingerprint() == retained and final.stat().st_ino == identity.st_ino and snapshot("after-stage-retention-refused") == adopted
    return {"stage_adoption_receipt_retained": True, "stage_adoption_receipt_sha256": sha256_file(final),
            "stage_adoption_receipt_replayed": True, "stage_adoption_receipt_conflict_refused": True,
            "stage_adoption_receipt_named_workspace_refused": True, "stage_adoption_receipt_expiry_refused": True,
            "stage_adoption_receipt_original_owner_held": True}


def _invoke_terminal_evidence(executable, root, envelope, detail, checked_at, *, fault="none", expected=0,
                              grant=FIXTURE_WORKER_GRANT):
    child = """
import json
import os
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from forge_factory.afo import private_prepared_launch as prepared
from forge_factory.afo.durable import Refused
from forge_factory.afo.queue import QueueError
from forge_factory.fabro import private_observation

root, envelope, detail, sample, fault, grant = sys.argv[1:]
root, envelope, detail = Path(root), Path(envelope), Path(detail)
observed_at = datetime.fromtimestamp(float(sample), UTC)

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return observed_at.astimezone(tz or UTC)

prepared.datetime = FixtureClock
cutoff = json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"] / 1000
if fault in {"forbid-http", "expire-before-http", "runtime-lock-invalid"}:
    def forbidden(*args, **kwargs):
        raise AssertionError("Unverified terminal evidence reached Fabro")
    private_observation.observe_run = forbidden
if fault == "expire-before-http":
    retain = prepared._retain_intake_receipt

    def retain_with_expiry(*args):
        raw, identity, verify = retain(*args)

        def verify_and_expire():
            global observed_at
            verify()
            observed_at = datetime.fromtimestamp(cutoff, UTC)

        return raw, identity, verify_and_expire

    prepared._retain_intake_receipt = retain_with_expiry
elif fault == "expired-sample":
    observe = private_observation.observe_run

    def expire(*args, **kwargs):
        value = observe(*args, **kwargs)
        object.__setattr__(value, "observed_boottime", value.observed_boottime - 2)
        return value
    private_observation.observe_run = expire
elif fault == "expiry-during-freshness":
    from forge_factory.reliability import recovery
    fresh = recovery._check_private_observation

    def expire_fresh(*args):
        global observed_at
        fresh(*args)
        observed_at = datetime.fromtimestamp(cutoff, UTC)

    recovery._check_private_observation = expire_fresh
elif fault == "runtime-lock-invalid":
    from forge_factory.lrtx import swe3_runtime

    def invalid_lock():
        raise ValueError("fixture role lock changed")

    swe3_runtime.expected_runtime = invalid_lock

try:
    if fault == "provider-quiescence":
        import socket
        from contextlib import ExitStack
        from urllib.parse import urlsplit
        from forge_factory.afo import private_native_dispatch as sender

        envelope_value = prepared.read_prepared_envelope(envelope)
        with prepared._private_terminal_scope(root, prepared.REPO_ROOT, envelope_value, grant) as scope:
            owner, fd, marker, _, _ = scope
            terminal = prepared._read_live_send_fence(owner, fd, marker, require_live=False, allow_adopted=True)
            assert terminal.adoption
            port = urlsplit(owner.evidence.denied_provider_url).port
            with ExitStack() as stack:
                provider, verify_provider = sender._reserve_quiescent_provider(stack, owner.evidence)
                verify_provider()
            occupied = []
            for family, address in [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")]:
                if family == socket.AF_INET6 and provider["ipv6_state"] == "DISABLED":
                    continue
                with socket.socket(family, socket.SOCK_STREAM) as peer:
                    peer.bind((address, port))
                    peer.listen()
                    with ExitStack() as stack:
                        try:
                            sender._reserve_quiescent_provider(stack, owner.evidence)
                        except Refused as exc:
                            assert exc.code in (sender._PROVIDER_ACTIVE, sender._PORT)
                            occupied.append(address)
                        else:
                            raise AssertionError("An occupied provider port was accepted")
            print(json.dumps({"provider": provider, "occupied_refused": occupied}))
        raise SystemExit(0)
    with prepared._prepared_private_terminal_evidence(
        root, prepared.REPO_ROOT, prepared.read_prepared_envelope(envelope), grant,
    ) as (proof, verify):
        if fault == "expiry-after-yield":
            observed_at = datetime.fromtimestamp(cutoff, UTC)
        if fault == "replace-stage-while-verified":
            stages = detail / "stages"
            moved = detail / "stages-fixture-retained"
            stages.rename(moved)
            stages.mkdir(mode=0o700)
            try:
                verify()
            finally:
                stages.rmdir()
                moved.replace(stages)
            raise AssertionError("A replaced directory was still consumable")
        if fault in {"replace-receipt", "replace-source"}:
            target = detail / "stages/intake.json"
            if fault == "replace-source":
                order = json.loads((detail / "order.json").read_bytes())
                target = Path(order["source"]) / ".forge-run/manifest.json"
            saved = target.with_name("." + target.name + ".original")
            target.rename(saved)
            try:
                target.write_bytes(saved.read_bytes())
                verify()
            finally:
                saved.replace(target)
            raise AssertionError("A replaced file was still consumable")
        verify()
        print(json.dumps(asdict(proof)))
except (Refused, QueueError) as exc:
    import traceback
    traceback.print_exc()
    print(json.dumps({"rejected": exc.code}))
    raise SystemExit(1)
"""
    run = subprocess.run(executable + ["-c", child, str(root), str(envelope), str(detail), str(checked_at), fault, grant],
                         cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == expected, (fault, run.returncode, run.stdout, run.stderr)
    return json.loads(run.stdout)


def rehearse_terminal_evidence(executable, root, envelope, detail, journal, adopted, native, prior_intake):
    lease_deadline = adopted["afo_leases"][0][3]
    cutoff = json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"] / 1000
    queue = root / "conductor/private-prepared.sqlite3"
    receipt = detail / "stages/intake.json"
    delivery = Path(json.loads((detail / "order.json").read_bytes())["source"]).parent / "delivered"
    delivery_index = delivery / "intake.json"
    original = {path: sha256_file(path) for path in (queue, journal, delivery_index)}

    def invoke(**kwargs):
        return _invoke_terminal_evidence(executable, root, envelope, detail, kwargs.pop("at", lease_deadline + 1), **kwargs)

    verified = invoke()
    assert verified["run_id"] == native["native_run"] and verified["adoption_sha256"] == native["adoption_receipt_sha256"]
    assert invoke() == verified
    provider = invoke(fault="provider-quiescence")
    assert provider["provider"]["active_sockets"] == 0 and "127.0.0.1" in provider["occupied_refused"]
    assert ("::1" in provider["occupied_refused"]) == (provider["provider"]["ipv6_state"] == "RESERVED")
    assert not adopted["afo_request_ledger"]
    assert not any(row[0] == "generation" and row[1] for row in adopted["afo_resource_ownership"])
    if native["native_state"] == "failed":
        assert verified["status"] == "NATIVE_FAILED" and verified["native_reason"] == native["native_terminal_reason"]
        assert verified["receipt_id"] is None and verified["event_sha256"] is None and not receipt.exists()
        assert verified["run_event_sequence"] is None and verified["run_event_sha256"] is None
        assert {path: sha256_file(path) for path in original} == original
        return {"terminal_evidence": verified, "terminal_proof_sha256": digest(verified), "terminal_replayed": True,
                "terminal_controls": ["authenticated-native-failure"], "provider_quiescence": provider,
                "terminal_protected_files_byte_identical": len(original)}
    original[receipt] = sha256_file(receipt)
    assert verified["status"] == "VERIFIED_INTAKE" and verified["run_id"] == native["native_run"]
    assert verified["evidence_sha256"] == native["native_stage_receipt"]
    assert verified["receipt_sha256"] == original[receipt] == native["native_intake_file_sha256"]
    assert verified["event_sha256"] == native["native_intake_event_sha256"]
    assert verified["run_event_sequence"] == native["native_run_event_sequence"]
    assert verified["run_event_sha256"] == native["native_run_event_sha256"]
    assert verified["receipt_at"] == json.loads(receipt.read_bytes())["at"]
    assert verified["advertised_receipt_sha256"] == verified["receipt_sha256"]
    saved = receipt.with_name("intake-fixture-original.json")
    receipt.rename(saved)
    try:
        missing = invoke()
        assert missing["status"] == "PRIVATE_INTAKE_RECEIPT_UNPROVEN" and missing["receipt_id"] is None
        assert missing["receipt_sha256"] is None and missing["advertised_receipt_sha256"] == original[receipt]
        assert missing["run_event_sha256"] == verified["run_event_sha256"]
        copied = json.loads(saved.read_bytes())
        copied["at"] = "2025-01-01T00:00:00+00:00"
        receipt.write_bytes(canonical(copied) + b"\n")
        stale = invoke()
        assert stale["status"] == "PRIVATE_INTAKE_RECEIPT_UNPROVEN" and stale["receipt_sha256"] == sha256_file(receipt)
        assert stale["advertised_receipt_sha256"] == original[receipt] and stale["evidence_sha256"] is None
        old_receipt = json.loads(prior_intake)
        assert old_receipt["stage"] == "intake" and old_receipt["sha256"] == swe3_order.identity(old_receipt["evidence"])
        assert old_receipt["order"] != copied["order"]
        receipt.write_bytes(prior_intake)
        old = invoke()
        assert old["status"] == "PRIVATE_INTAKE_RECEIPT_UNPROVEN" and old["receipt_sha256"] == sha256_file(receipt)
        assert old["advertised_receipt_sha256"] == original[receipt] and old["evidence_sha256"] is None
        altered = json.loads(saved.read_bytes())
        altered["evidence"]["requirements"].append("SUBSTITUTED-FIXTURE-ONLY")
        altered["sha256"] = digest(altered["evidence"])
        receipt.write_bytes(canonical(altered) + b"\n")
        substituted = invoke()
        assert substituted["status"] == "PRIVATE_INTAKE_RECEIPT_UNPROVEN" and substituted["evidence_sha256"] is None
        assert substituted["receipt_sha256"] == sha256_file(receipt) != substituted["advertised_receipt_sha256"]
    finally:
        saved.replace(receipt)
    assert invoke(expected=1, fault="replace-receipt") == {"rejected": "PRIVATE_PREPARED_INTAKE_SLOT_CHANGED"}
    assert invoke(expected=1, fault="replace-source") == {"rejected": "PRIVATE_PREPARED_INPUT_CHANGED"}
    assert invoke(expected=1, fault="replace-stage-while-verified") == {"rejected": "PRIVATE_PREPARED_INTAKE_SLOT_CHANGED"}
    assert invoke(expected=1, fault="expired-sample") == {"rejected": "PRIVATE_LAUNCH_OBSERVATION_STALE"}
    assert invoke(expected=1, fault="expire-before-http") == {"rejected": EXPIRED}
    assert invoke(expected=1, fault="expiry-after-yield") == {"rejected": EXPIRED}
    assert invoke(expected=1, fault="expiry-during-freshness") == {"rejected": EXPIRED}
    assert invoke(expected=1, fault="runtime-lock-invalid") == {"rejected": "PRIVATE_PREPARED_INPUT_CHANGED"}
    assert invoke(expected=1, fault="forbid-http", grant="WRONG") == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
    assert invoke(expected=1, fault="forbid-http", at=cutoff) == {"rejected": EXPIRED}
    prior = delivery_index.read_bytes()
    try:
        omitted = json.loads(prior)
        omitted["files"].pop()
        delivery_index.write_bytes(canonical(omitted) + b"\n")
        assert invoke(expected=1, fault="forbid-http") == {"rejected": "PRIVATE_PREPARED_INPUT_CHANGED"}
    finally:
        delivery_index.write_bytes(prior)
    stages = receipt.parent
    saved_stages = stages.with_name("stages-fixture-original")
    stages.rename(saved_stages)
    stages.mkdir(mode=0o700)
    try:
        assert invoke(expected=1, fault="forbid-http") == {"rejected": "PRIVATE_LAUNCH_HISTORY_CONFLICT"}
    finally:
        stages.rmdir()
        saved_stages.replace(stages)
    for db in (queue, journal):
        sidecar = db.with_name(db.name + "-journal")
        with closing(sqlite3.connect(db, isolation_level=None)) as live:
            live.execute("BEGIN IMMEDIATE")
            live.execute("PRAGMA user_version=123")
            before = sidecar.read_bytes()
            try:
                assert invoke(expected=1, fault="forbid-http")["rejected"] in {
                    "PRIVATE_QUEUE_CUSTODY_CHANGED", "PRIVATE_PREPARED_JOURNAL_UNVERIFIED",
                }
                assert sidecar.read_bytes() == before
            finally:
                live.execute("ROLLBACK")
        sidecar.write_bytes(before)
        try:
            assert invoke(expected=1, fault="forbid-http")["rejected"] in {
                "PRIVATE_QUEUE_CUSTODY_CHANGED", "PRIVATE_PREPARED_JOURNAL_UNVERIFIED",
            }
            assert sidecar.read_bytes() == before
        finally:
            sidecar.unlink()
        for suffix in ("-wal", "-shm"):
            side = db.with_name(db.name + suffix)
            side.write_bytes(b"fixture-only")
            try:
                assert invoke(expected=1, fault="forbid-http")["rejected"] in {
                    "PRIVATE_QUEUE_CUSTODY_CHANGED", "PRIVATE_PREPARED_JOURNAL_UNVERIFIED",
                }
                assert side.read_bytes() == b"fixture-only"
            finally:
                side.unlink()
    assert {path: sha256_file(path) for path in original} == original
    return {"terminal_evidence": verified, "terminal_proof_sha256": digest(verified), "terminal_replayed": True,
            "terminal_controls": ["missing-receipt", "stale-valid-receipt", "copied-prior-intake", "substituted-receipt", "replaced-receipt",
                                  "replaced-source", "replaced-stage-directory", "stage-replaced-at-consumption", "omitted-delivery",
                                  "stale-observation", "wrong-grant", "expiry", "expiry-before-http", "expiry-at-consumption",
                                  "expiry-during-freshness", "invalid-runtime-lock",
                                  "live-and-cold-rollback", "wal-and-shm-sidecars"],
            "provider_quiescence": provider, "terminal_protected_files_byte_identical": len(original)}


def rehearse_ended_writer(executable, root, envelope, detail, journal, intent, before, snapshot, native, kind,
                          *, native_gate, primary, instance):
    child = """
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from forge_factory.afo import conductor, private_prepared_launch as prepared, private_terminal_settlement as terminal
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.fabro import private_observation

sample, fault, *options = sys.argv[1:]
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz or UTC) if sample == "real" else datetime.fromtimestamp(float(sample), tz or UTC)
prepared.datetime = Clock
def forbid_mutation(*args, **kwargs):
    raise AssertionError("Changed custody reached the settlement mutation")

if fault == "after-execution":
    write = Executions._write
    def interrupted(*args, **kwargs):
        result = write(*args, **kwargs)
        if result["revision"] == 4:
            os._exit(95)
        return result
    Executions._write = interrupted
elif fault == "after-release":
    release = MissionLedger._release_private_owner_in
    def interrupted(*args, **kwargs):
        release(*args, **kwargs)
        os._exit(96)
    MissionLedger._release_private_owner_in = interrupted
elif fault == "after-commit":
    transaction = prepared._ParkedIntake._existing_transaction
    @contextmanager
    def interrupted(*args, **kwargs):
        with transaction(*args, **kwargs) as result:
            yield result
        os._exit(97)
    prepared._ParkedIntake._existing_transaction = interrupted
elif fault in ("control-during-observation", "journal-during-observation"):
    observe = private_observation.observe_run
    root = Path(options[options.index("--private-prepared-root") + 1])
    changed = "authority/operations.json" if fault == "control-during-observation" else "supervisor/incidents.sqlite3"
    def interrupted(*args, **kwargs):
        result = observe(*args, **kwargs)
        path = root / changed
        path.write_bytes(path.read_bytes())
        return result
    private_observation.observe_run = interrupted
    prepared.Store._migrate_private_settlement_in = forbid_mutation
    terminal._commit_projection = forbid_mutation
elif fault == "queue-during-proof":
    build = terminal._new_settlement
    root = Path(options[options.index("--private-prepared-root") + 1])
    queue = root / "conductor/private-prepared.sqlite3"
    def interrupt(*args, **kwargs):
        result = build(*args, **kwargs)
        info = queue.stat()
        os.utime(queue, ns=(info.st_atime_ns, info.st_mtime_ns + 1000000))
        return result
    terminal._new_settlement = interrupt
    prepared.Store._migrate_private_settlement_in = forbid_mutation
    terminal._commit_projection = forbid_mutation
elif fault == "foreign-native-result":
    observe = private_observation.observe_run
    def foreign(*args, **kwargs):
        return replace(observe(*args, **kwargs), run_id="another-disposable-run")
    private_observation.observe_run = foreign
elif fault == "precommit-io-error":
    transaction = prepared._ParkedIntake._existing_transaction
    @contextmanager
    def interrupted(owner, *args, authorize_commit, **kwargs):
        def verify():
            authorize_commit()
            raise OSError("fixture failed final custody verification")
        with transaction(owner, *args, authorize_commit=verify, **kwargs) as result:
            yield result
    prepared._ParkedIntake._existing_transaction = interrupted
elif fault == "provider-cleanup-error":
    from forge_factory.afo import private_native_dispatch as sender
    reserve = sender._reserve_quiescent_provider
    def interrupted(stack, evidence):
        result = reserve(stack, evidence)
        def fail_cleanup():
            raise OSError("fixture failed provider cleanup after commit")
        stack.callback(fail_cleanup)
        return result
    sender._reserve_quiescent_provider = interrupted
elif fault == "forbid-http":
    def forbidden(*args, **kwargs):
        raise AssertionError("Ended replay attempted a fresh native observation")
    private_observation.observe_run = forbidden

events = []
files = {prepared.__file__, terminal.__file__}
def trace(frame, event, details):
    if event == "call":
        if frame.f_code.co_filename not in files:
            return None
        frame.f_trace_lines = False
    elif event == "exception":
        exc_type, exc, _ = details
        if exc_type is not StopIteration and len(events) < 70:
            code = getattr(exc, "code", exc_type.__name__)
            if str(exc).startswith(("PRIVATE_", "AFO_")) and str(exc).replace("_", "").isalnum():
                code = str(exc)
            events.append((frame.f_code.co_name, frame.f_lineno, code))
    return trace
sys.settrace(trace)
try:
    status = conductor.main(options)
finally:
    sys.settrace(None)
if status:
    print(json.dumps(events[-12:]), file=sys.stderr)
raise SystemExit(status)
"""
    queue = root / "conductor/private-prepared.sqlite3"
    sidecar = queue.with_name(queue.name + "-journal")
    initial = _historical_fingerprint(root, detail, journal, envelope)
    at = before["afo_leases"][0][3] + 1
    cutoff = json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"] / 1000
    held = {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_SETTLEMENT_FENCED"}

    def invoke(checked_at, expected=0, fault="none", expected_reply=None):
        options = ["--private-prepared-root", str(root), "--private-envelope", str(envelope),
                   "--private-worker-grant", FIXTURE_WORKER_GRANT, "--max-cycles", "1", "--finalize-ended-private-native"]
        run = subprocess.run(executable + ["-c", child, str(checked_at), fault, *options], cwd=REPO_ROOT,
                             capture_output=True, text=True, timeout=60, check=False)
        last = run.stderr.splitlines()[-1:]
        diagnostic = json.loads(last[0]) if last and last[0].startswith("[[") else None
        assert run.returncode == expected, (fault, run.returncode, sha256_bytes(run.stdout.encode()), diagnostic)
        reply = json.loads(run.stdout) if run.stdout else None
        if expected_reply is not None:
            assert reply == expected_reply, (fault, reply, diagnostic)
        return reply

    assert invoke(at, 2, "forbid-http") == held
    assert _historical_fingerprint(root, detail, journal, envelope) == initial
    revocations = root / "authority/revoked.txt"
    if kind == "stop":
        intent.set("STOPPED", actor="fixture", reason="verify ended settlement after authorized stop")
    elif kind == "revoked":
        revocations.write_text(FIXTURE_WORKER_GRANT + " # fixture authority ended\n")
    else:
        while (remaining := cutoff - time.time()) > 0:
            assert primary[0].poll() is None
            time.sleep(min(remaining, 1))
        at = "real"
    receipt_after_authority = None
    if native_gate is not None:
        job = json.loads(before["afo_product_jobs"][0][1])
        exact = ExpectedRun(FIXTURE_ORDER, job["attempt_id"], job["job_id"], job["nonce"],
                            str(detail.parent / "workspace"), native["native_graph_sha256"])
        observed = observe_run(instance, exact, token=primary[2], returned_id=native["native_run"])
        assert observed.native_state == "running" and not (detail / "stages/intake.json").exists()
        before_terminal = _historical_fingerprint(root, detail, journal, envelope)
        assert invoke(at, 2) == held
        assert _historical_fingerprint(root, detail, journal, envelope) == before_terminal
        expected = "PRIVATE_PREPARED_AUTHORITY_CHANGED" if kind == "stop" else EXPIRED
        active_check_at = time.time() if at == "real" else at
        assert _invoke_terminal_evidence(executable, root, envelope, detail, active_check_at, fault="forbid-http", expected=1) == {
            "rejected": expected,
        }
        gate_released_after = datetime.now(UTC)
        if kind == "expired":
            assert gate_released_after.timestamp() >= cutoff
        native_gate.close()

        def collect_terminal():
            observation = observe_run(instance, exact, token=primary[2], returned_id=native["native_run"])
            return observation if observation.native_state in {"succeeded", "failed"} else None

        observed = load_probe("fabro-identity").wait_for(collect_terminal, primary[0])
        assert observed.native_state == "succeeded"
        intake = json.loads((detail / "stages/intake.json").read_bytes())
        receipt_after_authority = intake["at"]
        assert datetime.fromisoformat(receipt_after_authority) >= gate_released_after
        tokens = primary[4].get_run(observed.run_id)["usage"]["tokens"]
        assert not any(tokens.values())
        native.update(native_state=observed.native_state, token_usage=tokens)
    protected = _historical_fingerprint(root, detail, journal, envelope)
    cold_hashes = []
    try:
        if kind == "stop":
            saved_journal = journal.read_bytes()
            try:
                _replace_historical_signer(root, queue, journal, detail, before)
                altered = _historical_fingerprint(root, detail, journal, envelope)
                assert invoke(at, 2, "forbid-http") == held
                assert _historical_fingerprint(root, detail, journal, envelope) == altered
            finally:
                journal.write_bytes(saved_journal)
            saved_queue = queue.read_bytes()
            for assignment in ("holder='different-disposable-job'", "epoch=epoch+1"):
                try:
                    with closing(sqlite3.connect(queue)) as connection, connection:
                        connection.execute(f"UPDATE afo_resource_ownership SET {assignment} WHERE resource='inference'")
                    altered = _historical_fingerprint(root, detail, journal, envelope)
                    assert invoke(at, 2, "forbid-http") == held
                    assert _historical_fingerprint(root, detail, journal, envelope) == altered
                finally:
                    queue.write_bytes(saved_queue)
            assert _historical_fingerprint(root, detail, journal, envelope) == protected
            sidecar.write_bytes(bytes(1024))
            foreign = _historical_fingerprint(root, detail, journal, envelope)
            assert invoke(at, 2, "forbid-http") == held
            assert _historical_fingerprint(root, detail, journal, envelope) == foreign
            sidecar.unlink()
            for fault in ("control-during-observation", "journal-during-observation", "queue-during-proof",
                          "foreign-native-result", "precommit-io-error"):
                assert invoke(at, 2, fault) == held
                assert _historical_fingerprint(root, detail, journal, envelope) == protected
            native_port = int(native["denied_provider_url"].rsplit(":", 1)[1])
            with socket.socket() as busy_provider:
                busy_provider.bind(("127.0.0.1", native_port))
                busy_provider.listen()
                assert invoke(at, 2, "forbid-http") == held
            assert _historical_fingerprint(root, detail, journal, envelope) == protected
            for fault, exit_code in (("after-execution", 95), ("after-release", 96)):
                assert invoke(at, exit_code, fault) is None
                assert sidecar.read_bytes()[:12] == bytes(12)
                assert sha256_file(queue) == protected[queue] and sha256_file(journal) == protected[journal]
                cold_hashes.append(sha256_file(sidecar))
            assert invoke(at, 97, "after-commit") is None
            reply = invoke(at, fault="forbid-http")
            assert reply["replayed"] is True
        elif kind == "revoked":
            invoke(at, 2, "provider-cleanup-error", expected_reply={
                "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_COMMIT_UNKNOWN",
            })
            reply = invoke(at, fault="forbid-http")
            assert reply["replayed"] is True
        else:
            reply = invoke(at)
            assert reply["replayed"] is False
        assert not sidecar.exists()
        assert reply["run_id"] == native["native_run"] and reply["disposition"] == "BLOCKED"
        assert invoke(at, fault="forbid-http") == {**reply, "replayed": True}
        assert _invoke_historical_settlement(executable, root, envelope) == {**reply, "replayed": True}
        for path, digest_before in protected.items():
            if path != queue:
                assert (sha256_file(path) if path.exists() else None) == digest_before
        after = snapshot("ended-v15")
        assert after["afo_schema_version"][-1][0] == 15
        stored, = [row for row in after["afo_execution_evidence"] if row[1] == "PRIVATE_PREPARED_NATIVE_SETTLEMENT"]
        record = json.loads(stored[2])
        assert stored[3] == digest(record) == reply["settlement_sha256"]
        assert record["ended_cause"]["kind"] == kind.upper() and record["reason"] == "PRIVATE_LAUNCH_AUTHORITY_ENDED"
        assert record["terminal_proof"]["status"] == "VERIFIED_ENDED_TERMINAL"
        assert record["terminal_proof"]["native_state"] == native["native_state"]
        assert after["afo_attempts"][0][3] == "CANCELLED"
        assert [row[3] for row in after["afo_lifecycle_events"][-2:]] == ["afo.attempt_cancelled", "afo.state_blocked"]
        assert len(after["afo_lifecycle_events"]) == len(before["afo_lifecycle_events"]) + 2
        assert tuple(after["afo_resource_ownership"][0][:3]) == ("inference", None, record["lease_epoch"] + 1)
        for unchanged in ("afo_request_ledger", "afo_commands_outbox", "afo_product_jobs", "afo_mission_executions"):
            assert after[unchanged] == before[unchanged]
        return {"ended_writer_ack": reply, "ended_writer_cause": kind.upper(), "ended_writer_cold_rollbacks": cold_hashes,
                "ended_writer_protected_evidence_preserved": True,
                "ended_writer_terminal_after_authority": native_gate is not None,
                "ended_writer_late_intake_utc": receipt_after_authority,
                "ended_writer_original_cutoff_epoch": cutoff,
                "ended_writer_refused_concurrent_control_and_cre": kind == "stop",
                "ended_writer_refused_altered_signer_holder_and_epoch": kind == "stop"}, after
    finally:
        if kind == "revoked":
            revocations.unlink()


def rehearse_terminal_settlement(executable, root, envelope, detail, journal, before, snapshot, native, outcome, ack):
    child = """
import json
import os
import socket
import sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from forge_factory.afo import conductor, private_prepared_launch as prepared
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.fabro import private_observation

at, fault, root, detail, *arguments = sys.argv[1:]
root = Path(root)
manifest = json.loads((root / "intake/launch.json").read_bytes())
intake = Path(detail) / "stages/intake.json"
original_intake = intake.with_name("intake-fixture-held-original.json")

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(float(at), tz or UTC)

prepared.datetime = FixtureClock
if fault == "after-execution":
    write = Executions._write
    def kill_after_execution(*args, **kwargs):
        record = write(*args, **kwargs)
        if record["revision"] == 4:
            os._exit(95)
        return record
    Executions._write = kill_after_execution
elif fault == "after-release":
    release = MissionLedger._release_private_owner_in
    def kill_after_release(*args, **kwargs):
        release(*args, **kwargs)
        os._exit(96)
    MissionLedger._release_private_owner_in = kill_after_release
elif fault in ("after-commit", "postcommit-receipt", "postcommit-expiry"):
    transact = prepared._ParkedIntake._existing_transaction
    @contextmanager
    def interrupt_readback(*args, **kwargs):
        global at
        with transact(*args, **kwargs) as tx:
            yield tx
        if fault == "after-commit":
            os._exit(97)
        if fault == "postcommit-expiry":
            at = manifest["expires_epoch_ms"] / 1000
        else:
            intake.rename(original_intake)
            intake.write_bytes(original_intake.read_bytes())
    prepared._ParkedIntake._existing_transaction = interrupt_readback
elif fault == "forbid-http":
    def forbidden(*args, **kwargs):
        raise AssertionError("Settlement replay attempted a fresh native observation")
    private_observation.observe_run = forbidden
elif fault in ("foreign-journal", "cancelled"):
    observe = private_observation.observe_run
    def control(*args, **kwargs):
        value = observe(*args, **kwargs)
        if fault == "cancelled":
            return replace(value, native_state="failed", terminal=private_observation.NativeTerminal("cancelled"))
        sidecar = root / "conductor/private-prepared.sqlite3-journal"
        with sidecar.open("xb") as output:
            output.write(b"foreign rollback file inserted after native observation")
        return value
    private_observation.observe_run = control
elif fault in ("expire-at-commit", "late-receipt-replacement"):
    from forge_factory.afo import private_native_dispatch as sender
    reserve = sender._reserve_quiescent_provider
    def expire(*args, **kwargs):
        result, verify = reserve(*args, **kwargs)
        def verify_and_expire():
            global at
            verify()
            if fault == "expire-at-commit":
                at = manifest["expires_epoch_ms"] / 1000
            else:
                intake.rename(original_intake)
                intake.write_bytes(original_intake.read_bytes())
        return result, verify_and_expire
    sender._reserve_quiescent_provider = expire
elif fault in ("provider-v4", "provider-v6"):
    provider = urlsplit(os.environ["FORGE_LRTX_GATEWAY_URL"])
    family, address = (socket.AF_INET, "127.0.0.1") if fault == "provider-v4" else (socket.AF_INET6, "::1")
    with socket.socket(family, socket.SOCK_STREAM) as peer:
        peer.bind((address, provider.port))
        peer.listen()
        sys.exit(conductor.main(arguments))
try:
    sys.exit(conductor.main(arguments))
finally:
    if original_intake.exists():
        original_intake.replace(intake)
"""
    at = before["afo_leases"][0][3] + 1
    cutoff = json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"] / 1000
    queue_path = root / "conductor/private-prepared.sqlite3"
    sidecar = queue_path.with_name(queue_path.name + "-journal")
    original_queue = sha256_file(queue_path)
    original_cre = sha256_file(journal)
    receipt = detail / "stages/intake.json"
    removed = receipt.with_name("intake-settlement-fixture-removed.json")
    crash_evidence = []

    def invoke(checked_at=at, expected=0, fault="none", grant=FIXTURE_WORKER_GRANT):
        options = ["--private-prepared-root", str(root), "--private-envelope", str(envelope),
                   "--private-worker-grant", grant, "--max-cycles", "1", "--settle-private-native"]
        run = subprocess.run(executable + ["-c", child, str(checked_at), fault, str(root), str(detail), *options], cwd=REPO_ROOT,
                             capture_output=True, text=True, timeout=60, check=False)
        assert run.returncode == expected, (fault, run.returncode, run.stdout, run.stderr)
        return json.loads(run.stdout) if run.stdout else None

    assert invoke(expected=1, fault="forbid-http", grant="WRONG") == {"rejected": "PRIVATE_PREPARED_AUTHORITY_CHANGED"}
    if outcome == "unproven":
        receipt.rename(removed)
    first = replay = refused_replay = None
    try:
        if outcome == "healthy" and ack == "crash":
            for name in ("provider-v4", "provider-v6"):
                reply = invoke(expected=2, fault=name)
                assert reply["status"] == "SETTLEMENT_REQUIRED" and reply["reason"] in {
                    "PRIVATE_FABRO_DENIED_PORT_UNAVAILABLE", "PRIVATE_FABRO_PROVIDER_QUIESCENCE_UNPROVEN",
                }
            assert invoke(expected=2, fault="cancelled") == {
                "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_NATIVE_TERMINAL_UNOBSERVED",
            }
            assert invoke(expected=2, fault="foreign-journal") == {
                "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_QUEUE_CUSTODY_CHANGED",
            }
            assert sidecar.read_bytes() == b"foreign rollback file inserted after native observation"
            sidecar.unlink()
            assert invoke(expected=2, fault="expire-at-commit") == {"status": "SETTLEMENT_REQUIRED", "reason": EXPIRED}
            assert invoke(expected=2, fault="late-receipt-replacement") == {
                "status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_INTAKE_SLOT_CHANGED",
            }
            assert not sidecar.exists() and sha256_file(queue_path) == original_queue
            for name, code in (("after-execution", 95), ("after-release", 96)):
                assert invoke(expected=code, fault=name) is None
                raw = sidecar.read_bytes()
                assert len(raw) >= 512 and raw[:12] == bytes(12) and sha256_file(queue_path) == original_queue
                crash_evidence.append({"fault": name, "exit": code, "queue_sha256": original_queue,
                                       "cold_rollback_sha256": sha256_bytes(raw), "cold_rollback_bytes": len(raw)})
            assert invoke(expected=97, fault="after-commit") is None
        elif ack in ("postcommit-receipt", "postcommit-expiry"):
            first = invoke(expected=2, fault=ack)
            assert first == {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_COMMIT_UNKNOWN"}
        else:
            first = invoke()
            assert first["replayed"] is False
        assert not sidecar.exists()
        written = sha256_file(queue_path)
        if ack == "postcommit-expiry":
            refused_replay = invoke(checked_at=cutoff, expected=1, fault="forbid-http")
            assert refused_replay == {"rejected": EXPIRED}
        else:
            replay = invoke(fault="forbid-http")
            assert invoke(fault="forbid-http") == replay
        assert sha256_file(queue_path) == written != original_queue
        assert sha256_file(journal) == original_cre
        after = snapshot("terminal-settlement")
        expected = "QUALIFICATION_RECORDED" if outcome == "healthy" else "BLOCKED"
        assert after["afo_schema_version"][-1][0] == 14
        stored, = [row for row in after["afo_execution_evidence"] if row[1] == "PRIVATE_PREPARED_NATIVE_SETTLEMENT"]
        record = json.loads(stored[2])
        assert stored[3] == digest(record) and record["disposition"] == expected
        acknowledgment = {"status": "NATIVE_SETTLED", "run_id": native["native_run"], "disposition": expected,
                          "settlement_sha256": stored[3]}
        if replay:
            assert replay == {**acknowledgment, "replayed": True}
        if first and first["status"] == "NATIVE_SETTLED":
            assert first == {**acknowledgment, "replayed": False}
        assert record["terminal_proof"]["status"] == {"healthy": "VERIFIED_INTAKE", "failed": "NATIVE_FAILED",
                                                        "unproven": "PRIVATE_INTAKE_RECEIPT_UNPROVEN"}[outcome]
        execution = json.loads(after["afo_execution_liveness"][0][3])
        assert (execution["revision"], execution["resource_lease"], execution["task_outcome"]) == (5, "RELEASED", "BLOCKED")
        assert tuple(after["afo_resource_ownership"][0][:3]) == ("inference", None, record["lease_epoch"] + 1)
        assert len(after["afo_lifecycle_events"]) == len(before["afo_lifecycle_events"]) + 2
        for unchanged in ("afo_request_ledger", "afo_commands_outbox", "afo_product_jobs", "afo_mission_executions"):
            assert after[unchanged] == before[unchanged]
    finally:
        if outcome == "unproven":
            removed.replace(receipt)
    return {"terminal_settlement": replay, "settled_record": record, "settled_queue_sha256": written,
            "first_settlement_response": first, "settlement_replay_refusal": refused_replay, "settlement_ack_mode": ack,
            "precommit_crashes": crash_evidence, "postcommit_crash": 97 if crash_evidence else None}, after


def _historical_fingerprint(root, detail, journal, envelope):
    queue = root / "conductor/private-prepared.sqlite3"
    launch = root / "intake/launch.json"
    worker = root / json.loads(launch.read_bytes())["worker"]["root_name"]
    run = detail.parent / "workspace/.forge-run"
    authority = root / "authority"
    protected = [queue, journal, envelope, launch, authority / "operations.json", authority / "operations.lock",
                 detail / "order.json", detail / "stages/intake.json", worker / swe3_preflight_cohort.MARKER,
                 *(run / name for name in ("workflow.fabro", "workflow.toml", "binding.json", "manifest.json", "durable-binding.json")),
                 *(db.with_name(db.name + suffix) for db in (queue, journal) for suffix in ("-journal", "-wal", "-shm")),
                 queue.with_name("." + queue.name + ".pending")]
    return {path: sha256_file(path) if path.exists() else None for path in protected}


def rehearse_unadopted_terminal(executable, root, envelope, detail, journal, intent, before, snapshot, native, case, binding, *,
                                settle=False, writer_faults=None, writer_receipt=None):
    child = '''
import json
import os
import socket
import sqlite3
import sys
import traceback
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from forge_factory.afo import private_prepared_launch as prepared, private_unadopted_terminal as reader
from forge_factory.afo.durable import Refused
from forge_factory.afo.queue import QueueError
from forge_factory.reliability.recovery import RecoveryError
from forge_factory.common import REPO_ROOT
from forge_factory.fabro.private_observation import NativeTerminal

root, envelope, worker, sample, fault = sys.argv[1:]
root = Path(root)
checked = datetime.fromisoformat(sample)
revocation = root / "authority/revoked.txt"
changed_revocation = False
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return checked.astimezone(tz or UTC)
prepared.datetime = Clock
connections, observations, destinations = [], [], []
fabro_port = urlsplit(json.loads((root / "intake/launch.json").read_bytes())["fabro"]["base_url"]).port
def count_destination(operation):
    def checked_destination(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            allowed = address[1] == fabro_port and address[0] == "127.0.0.1"
            destinations.append("fabro" if allowed else "other")
            assert allowed, "Unexpected inference or non-Fabro connection"
        return operation(sock, address)
    return checked_destination
socket.socket.connect = count_destination(socket.socket.connect)
socket.socket.connect_ex = count_destination(socket.socket.connect_ex)
connect = prepared._private_connection
observe = reader.observe_run
def read_connection(*args, **kwargs):
    assert kwargs.get("readonly") is True
    connections.append(True)
    if fault == "sqlite-io":
        raise sqlite3.OperationalError("fixture I/O failure")
    return connect(*args, **kwargs)
def read_native(*args, **kwargs):
    global checked, changed_revocation
    observations.append(kwargs.get("terminal_evidence", False))
    if fault == "unavailable":
        raise Refused("PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE")
    result = observe(*args, **kwargs)
    if fault == "clock-backward":
        checked -= timedelta(microseconds=1)
    if fault == "custody-changed":
        os.utime(root / "authority/operations.json", None)
    if fault == "cause-changed" and not changed_revocation:
        assert not revocation.exists()
        revocation.write_text(worker + " # fixture change during observation" + chr(10))
        changed_revocation = True
    if result is not None and kwargs.get("terminal_evidence"):
        if fault == "cancelled":
            return replace(result, native_state="failed", terminal=NativeTerminal("cancelled"))
        if fault == "partial-success":
            return replace(result, terminal=NativeTerminal("completed"))
        if fault == "no-intake-event":
            return replace(result, terminal=replace(result.terminal, intake=None))
    return result
prepared._private_connection = read_connection
reader.observe_run = read_native
try:
    with reader._retained_unadopted_terminal(root, REPO_ROOT, json.loads(Path(envelope).read_bytes()), worker) as evidence:
        proof = evidence.observed
        result = {"status": "TERMINAL_OBSERVED", "state": proof.native_state, "reason": proof.terminal.reason,
                  "run": proof.run_id, "cause": evidence.ended.cause["kind"], "history_sha256": evidence.history_sha256,
                  "receipt_sha256": evidence.receipt_evidence_sha256}
        if fault == "context-lifetime":
            evidence.recheck()
    if fault == "context-lifetime":
        try:
            evidence.recheck()
        except Refused:
            result["callback_after_exit"] = "HELD"
        else:
            raise AssertionError("Historical evidence escaped its retained context")
except (Refused, RecoveryError, QueueError) as exc:
    result = {"status": "HELD", "reason": str(exc), "location": [
        [Path(frame.filename).name, frame.lineno] for frame in traceback.extract_tb(exc.__traceback__)
        if "forge_factory" in frame.filename]}
finally:
    if changed_revocation:
        revocation.unlink()
result.update(read_connections=len(connections), observations=observations,
              fabro_connections=destinations.count("fabro"), provider_connections=destinations.count("other"))
print(json.dumps(result))
'''
    with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as connection:
        pending = json.loads(connection.execute("SELECT receipt FROM cre_side_effects WHERE status='PENDING'").fetchone()[0])
    witness = pending["launch_authority"]
    at = datetime.fromisoformat(witness["verified_at"])

    def invoke(checked, fault="none", grant=FIXTURE_WORKER_GRANT, *, offline=False):
        original = _historical_fingerprint(root, detail, journal, envelope)
        for directory in (root / "authority", root / "authority/product"):
            path = directory / "revoked.txt"
            original[path] = sha256_file(path) if path.exists() else None
        result = subprocess.run(executable + ["-c", child, str(root), str(envelope), grant,
                                               checked.isoformat(), fault], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, (result.returncode, result.stderr[-2500:])
        reply = json.loads(result.stdout)
        current = _historical_fingerprint(root, detail, journal, envelope)
        for directory in (root / "authority", root / "authority/product"):
            path = directory / "revoked.txt"
            current[path] = sha256_file(path) if path.exists() else None
        assert current == original
        assert snapshot("after-unadopted-terminal-read") == before
        assert offline or reply["read_connections"] > 0, reply
        assert reply["provider_connections"] == 0, reply
        if not reply["observations"]:
            assert reply["fabro_connections"] == 0, reply
        return reply

    active = invoke(at)
    assert active["status"] == "HELD" and active["observations"] == [], active
    writer_cause_controls = {}

    def writer_refusal_before_read(checked, label):
        protected = _historical_fingerprint(root, detail, journal, envelope)
        response, trace = _invoke_unadopted_writer(executable, root, envelope, checked, expected=2)
        assert response["status"] == "SETTLEMENT_REQUIRED" and snapshot(f"writer-{label}") == before
        assert _historical_fingerprint(root, detail, journal, envelope) == protected and trace["fabro_connections"] == 0
        writer_cause_controls[label] = {"reply": response, "trace": trace}
        return response

    if settle:
        writer_active = writer_refusal_before_read(at, "active")
    if case == "expired":
        booking = json.loads(before["afo_product_jobs"][0][1])
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        expiry_us = math.ceil(Fraction(booking["deadline_epoch"]) * 1_000_000)
        cutoff = min(epoch + timedelta(microseconds=expiry_us),
                     *(datetime.fromisoformat(witness[role]["expires_at"]) for role in ("product", "worker")),
                     epoch + timedelta(milliseconds=json.loads((root / "intake/launch.json").read_bytes())["expires_epoch_ms"]),
                     epoch + timedelta(milliseconds=json.loads((root / "authority/manifest.json").read_bytes())["expires_epoch_ms"]))
        at = cutoff
        assert invoke(at - timedelta(microseconds=1))["observations"] == []
        if settle:
            writer_refusal_before_read(at - timedelta(microseconds=1), "before-precise-expiry")
        cause = "EXPIRED"
    elif case.startswith("revoked-"):
        role = case.removeprefix("revoked-")
        revocations = root / ("authority/product/revoked.txt" if role == "product" else "authority/revoked.txt")
        revocations.write_text("UNRELATED-REVOKED-FIXTURE\n")
        unrelated = invoke(at)
        assert unrelated["status"] == "HELD" and unrelated["observations"] == [], unrelated
        if settle:
            writer_refusal_before_read(at, "unrelated-revocation")
        revocations.write_text(witness[role]["ref"] + " # fixture authority ended\n")
        cause = "REVOKED"
    else:
        intent.set("STOPPED", actor="fixture", reason="verify historical unadopted native reader")
        cause = "STOP"

    reply = invoke(at)
    expected_reads = [True] if case in {"hint", "confirmation"} else [False, True]
    if case in {"pending-empty", "live"}:
        assert reply["status"] == "HELD", reply
        assert reply["observations"] == ([False] if case == "pending-empty" else expected_reads), reply
    else:
        assert reply["status"] == "TERMINAL_OBSERVED" and reply["run"] == native["native_run"], reply
        assert reply["state"] == native["native_state"] and reply["cause"] == cause, reply
        assert reply["observations"] == expected_reads, reply
        assert reply["receipt_sha256"] == native.get("native_stage_receipt"), reply
    receipt_controls, reader_faults = {}, {}
    if settle:
        result = rehearse_unadopted_writer(executable, root, envelope, detail, journal, at, before, snapshot, native, case, reply,
                                          binding, faults=writer_faults, receipt_control=writer_receipt)
        result["unadopted_writer_active_refusal"] = writer_active
        result["unadopted_writer_cause_controls"] = writer_cause_controls
        return result, None, snapshot("after-unadopted-writer")
    if case == "success":
        receipt = detail / "stages/intake.json"
        retained = receipt.with_suffix(".fixture-original")
        receipt.rename(retained)
        try:
            for label, replacement in (("missing", None), ("mismatched", b"{}")):
                if replacement is not None:
                    receipt.write_bytes(replacement)
                    receipt.chmod(0o400)
                observation = invoke(at)
                assert observation["status"] == "TERMINAL_OBSERVED" and observation["receipt_sha256"] is None, observation
                assert observation["run"] == reply["run"] and observation["history_sha256"] == reply["history_sha256"]
                receipt_controls[label] = observation
                receipt.unlink(missing_ok=True)
        finally:
            receipt.unlink(missing_ok=True)
            retained.rename(receipt)
        for fault in ("unavailable", "cancelled", "partial-success", "clock-backward", "custody-changed", "sqlite-io"):
            observation = invoke(at, fault)
            assert observation["status"] == "HELD", observation
            reader_faults[fault] = observation
        no_intake = invoke(at, "no-intake-event")
        assert no_intake["status"] == "TERMINAL_OBSERVED" and no_intake["receipt_sha256"] is None, no_intake
        receipt_controls["no-intake-event"] = no_intake
        invalid_scope = invoke(at, grant="WRONG")
        assert invalid_scope["status"] == "HELD" and not invalid_scope["observations"], invalid_scope
        reader_faults["invalid-scope"] = invalid_scope
        provider_port = int(native["denied_provider_url"].rsplit(":", 1)[1])
        with socket.socket() as busy_provider:
            busy_provider.bind(("127.0.0.1", provider_port))
            busy_provider.listen()
            busy = invoke(at)
            assert busy["status"] == "HELD" and not busy["observations"], busy
        reader_faults["busy-provider"] = busy
        lifetime = invoke(at, "context-lifetime")
        assert lifetime["status"] == "TERMINAL_OBSERVED" and lifetime["callback_after_exit"] == "HELD", lifetime
        reader_faults["context-lifetime"] = lifetime
        for label in ("missing-witness", "alternate-nonce", "incompatible-audit"):
            with _invalid_unadopted_history(root, journal, binding, label):
                observation = invoke(at)
                assert observation["status"] == "HELD" and not observation["observations"], observation
                reader_faults[label] = observation
        restored = invoke(at)
        assert restored["status"] == "TERMINAL_OBSERVED" and restored["history_sha256"] == reply["history_sha256"], restored
    if case == "expired":
        changed = invoke(at, "cause-changed")
        assert changed["status"] == "HELD" and changed["observations"] == [False], changed
        reader_faults["cause-changed"] = changed
    report = {"unadopted_terminal_case": case, "unadopted_terminal_reader": reply,
              "unadopted_active_refusal": active, "unadopted_predecessor_unchanged": True,
              "unadopted_receipt_controls": receipt_controls, "unadopted_reader_faults": reader_faults}
    return report, (lambda: invoke(at, offline=True)) if case == "success" else None, before


@contextmanager
def _invalid_unadopted_history(root, journal, binding, label):
    """Produce each conflicting history only within the disposable fixture."""
    original_cre = journal.read_bytes()
    assert binding is not None
    bad_path = root / f"fixture-{label}.sqlite3"
    if label == "incompatible-audit":
        bad_path.write_bytes(original_cre)
    fault_store = CREStore(bad_path)
    with fault_store.conn() as connection:
        if label == "missing-witness":
            stripped = replace(binding, preparation=replace(binding.preparation, authority_sha256=None))
            assert SideEffectJournal.begin_private_launch_in(connection, stripped, lambda: None, load_cre_policy())
        else:
            alternate = replace(binding, expected=replace(binding.expected, nonce="f" * 32), preparation=None)
            assert alternate.expected.nonce != binding.expected.nonce
            if label == "alternate-nonce":
                assert SideEffectJournal.begin_private_launch_in(connection, alternate, lambda: None, load_cre_policy())
            else:
                event = SideEffectJournal._private_event(alternate, alternate.sha256(), load_cre_policy(), "pending")
                assert CREStore._insert_event(connection, event)
        assert connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
    try:
        journal.write_bytes(bad_path.read_bytes())
        yield
    finally:
        journal.write_bytes(original_cre)


def _invoke_unadopted_writer(executable, root, envelope, at, *, expected, fault="none", grant=FIXTURE_WORKER_GRANT):
    child = '''
import json
import os
import socket
import sys
import time
import traceback
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from forge_factory.afo import conductor, private_prepared_launch as prepared, private_unadopted_terminal as writer
from forge_factory.afo import private_terminal_settlement as terminal, queue, execution_lifecycle, mission_ledger
from forge_factory.afo.durable import Refused
from forge_factory.fabro.private_observation import NativeTerminal

root, sample, fault, *options = sys.argv[1:]
root = Path(root)
checked = datetime.fromisoformat(sample)
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return checked.astimezone(tz or UTC)
prepared.datetime = Clock
port = urlsplit(json.loads((root / "intake/launch.json").read_bytes())["fabro"]["base_url"]).port
destinations = []
reached = []
def count_destination(operation):
    def checked(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            allowed = address[1] == port and address[0] == "127.0.0.1"
            destinations.append("fabro" if allowed else "other")
            assert allowed, "Unexpected fixture network destination"
        return operation(sock, address)
    return checked
socket.socket.connect = count_destination(socket.socket.connect)
socket.socket.connect_ex = count_destination(socket.socket.connect_ex)
def exit_fixture(code):
    (root / "writer-fault-count.json").write_text(json.dumps({"fabro_connections": destinations.count("fabro"),
                                                           "provider_connections": destinations.count("other"), "exit_code": code}))
    os._exit(code)
if fault in ("before-migration", "after-migration"):
    migrate = queue.Store._migrate_private_unadopted_in
    def interrupted(*args):
        if fault == "before-migration":
            exit_fixture(90)
        migrate(*args)
        exit_fixture(91)
    queue.Store._migrate_private_unadopted_in = interrupted
elif fault == "after-release":
    release = mission_ledger.MissionLedger._release_private_owner_in
    def interrupted(*args):
        release(*args)
        exit_fixture(92)
    mission_ledger.MissionLedger._release_private_owner_in = interrupted
elif fault in ("after-commit", "ack-io", "ack-exception"):
    transaction = prepared._ParkedIntake._existing_transaction
    committed = False
    @contextmanager
    def interrupted(owner, *args, capture_commit, **kwargs):
        def capture():
            global committed
            capture_commit()
            committed = True
            if fault == "after-commit":
                exit_fixture(93)
        with transaction(owner, *args, capture_commit=capture, **kwargs) as result:
            yield result
    prepared._ParkedIntake._existing_transaction = interrupted
    if fault in ("ack-io", "ack-exception"):
        readback = writer._unadopted_readback
        def delayed(*args, **kwargs):
            if committed:
                reached.append(fault)
                if fault == "ack-io":
                    raise OSError("fixture committed readback failure")
                raise AttributeError("fixture unexpected committed readback exception")
            return readback(*args, **kwargs)
        writer._unadopted_readback = delayed
elif fault == "precommit-io":
    transaction = prepared._ParkedIntake._existing_transaction
    @contextmanager
    def interrupted(owner, *args, authorize_commit, **kwargs):
        def verify():
            authorize_commit()
            reached.append(fault)
            raise OSError("fixture final precommit I/O failure")
        with transaction(owner, *args, authorize_commit=verify, **kwargs) as result:
            yield result
    prepared._ParkedIntake._existing_transaction = interrupted

events = []
observed = None
changed_revocation = False
revocation = root / "authority/revoked.txt"
observe = writer.observe_run
def measured(*args, **kwargs):
    global observed, checked, changed_revocation
    if fault == "unavailable":
        reached.append(fault)
        raise Refused("PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE")
    result = observe(*args, **kwargs)
    if fault == "clock-backward":
        reached.append(fault)
        checked -= timedelta(microseconds=1)
    if fault in ("control-changed", "journal-changed", "source-changed"):
        reached.append(fault)
        path = {"control-changed": root / "authority/operations.json", "journal-changed": root / "supervisor/incidents.sqlite3",
                "source-changed": root / "intake/launch.json"}[fault]
        os.utime(path, None)
    if fault == "cause-changed" and not changed_revocation:
        reached.append(fault)
        assert not revocation.exists()
        worker = options[options.index("--private-worker-grant") + 1]
        revocation.write_text(worker + " # fixture change during observation" + chr(10))
        changed_revocation = True
    if result is not None and kwargs.get("terminal_evidence"):
        observed = result.observed_monotonic
        if fault == "cancelled":
            reached.append(fault)
            return replace(result, native_state="failed", terminal=NativeTerminal("cancelled"))
        if fault == "partial-success":
            reached.append(fault)
            return replace(result, terminal=NativeTerminal("completed"))
        if fault == "foreign-native-result":
            reached.append(fault)
            return replace(result, run_id="another-disposable-run")
        if fault == "no-intake-event":
            reached.append(fault)
            return replace(result, terminal=replace(result.terminal, intake=None))
    return result
writer.observe_run = measured
write = writer._write_unadopted_settlement
def recorded(*args, **kwargs):
    try:
        return write(*args, **kwargs)
    except Exception as exc:
        code = getattr(exc, "code", type(exc).__name__)
        if str(exc).startswith(("PRIVATE_", "AFO_")) and str(exc).replace("_", "").isalnum():
            code = str(exc)
        events.extend((Path(frame.filename).name, frame.name, frame.lineno, code)
                      for frame in traceback.extract_tb(exc.__traceback__) if "forge_factory" in frame.filename)
        raise
writer._write_unadopted_settlement = recorded
try:
    status = conductor.main(options)
finally:
    if changed_revocation:
        revocation.unlink()
print(json.dumps({"fabro_connections": destinations.count("fabro"), "provider_connections": destinations.count("other"),
                  "refusals": events[-14:], "terminal_age_seconds": time.monotonic() - observed if observed is not None else None,
                  "fault_reached": fault in reached}), file=sys.stderr)
raise SystemExit(status)
'''
    args = ["--private-prepared-root", str(root), "--private-envelope", str(envelope), "--private-worker-grant", grant,
            "--max-cycles", "1", "--finalize-ended-private-native"]
    run = subprocess.run(executable + ["-c", child, str(root), at.isoformat(), fault, *args], cwd=REPO_ROOT,
                         capture_output=True, text=True, timeout=60, check=False)
    reply = json.loads(run.stdout) if run.stdout else None
    diagnostics = json.loads(run.stderr.splitlines()[-1]) if run.stderr.splitlines() and run.stderr.splitlines()[-1].startswith("{") else {}
    assert run.returncode == expected, (fault, run.returncode, reply, diagnostics, run.stderr[-1200:] if not diagnostics else "")
    if expected in (90, 91, 92, 93):
        count_path = root / "writer-fault-count.json"
        diagnostics = json.loads(count_path.read_bytes())
        count_path.unlink()
    assert diagnostics["provider_connections"] == 0, diagnostics
    return reply, diagnostics


def _invoke_durable_cancel(executable, root, envelope, journal, predecessor, *, offset=0, fault="none", expected=0):
    with closing(sqlite3.connect(f"{journal.as_uri()}?mode=ro", uri=True)) as connection:
        witness = json.loads(connection.execute("SELECT receipt FROM cre_side_effects WHERE status='PENDING'").fetchone()[0])["launch_authority"]
    at = datetime.fromisoformat(witness["verified_at"])
    for row in predecessor["afo_execution_evidence"]:
        if row[1] == "PRIVATE_PREPARED_NATIVE_ADOPTION":
            at = max(at, datetime.fromisoformat(json.loads(row[2])["recorded_at"]))
    at += timedelta(seconds=1 + offset)
    child = '''
import json, os, socket, sqlite3, sys, traceback
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from forge_factory.afo import conductor, private_prepared_launch as prepared, private_native_cancellation as cancel
from forge_factory.fabro.client import FabroClient, FabroUnavailable

root, sample, fault, *options = sys.argv[1:]
root = Path(root)
checked = datetime.fromisoformat(sample)
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return checked.astimezone(tz or UTC)
prepared.datetime = Clock
destinations, posts, failures = [], [], []
auth_path = root / "cli-home/.fabro/auth.json"
original_auth = None
def diagnostics():
    return {"posts": len(posts), "provider_connections": destinations.count("other"), "refusals": failures[-16:]}
def interrupt(code):
    (root / "cancel-fault-count.json").write_text(json.dumps(diagnostics()))
    os._exit(code)
fabro_port = urlsplit(json.loads((root / "intake/launch.json").read_bytes())["fabro"]["base_url"]).port
def check_destination(operation):
    def checked_destination(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            allowed = address[1] == fabro_port and address[0] == "127.0.0.1"
            destinations.append("fabro" if allowed else "other")
            assert allowed, "Unexpected inference or non-Fabro connection"
        return operation(sock, address)
    return checked_destination
socket.socket.connect = check_destination(socket.socket.connect)
socket.socket.connect_ex = check_destination(socket.socket.connect_ex)
post = FabroClient.bounded_cancel
def checked_post(self, run_id, *, timeout_s):
    global original_auth
    queue = root / "conductor/private-prepared.sqlite3"
    assert not queue.with_name(queue.name + "-journal").exists()
    with closing(sqlite3.connect(f"{queue.as_uri()}?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        version = c.execute("SELECT MAX(version) FROM afo_schema_version").fetchone()[0]
        history = cancel._read_history(c, version)
        assert version == 18 and history.last["run_id"] == run_id and history.acknowledged is None
        assert c.execute("SELECT holder FROM afo_resource_ownership WHERE resource='inference'").fetchone()[0] == history.last["job_id"]
    if fault == "before-post-exit":
        interrupt(91)
    posts.append(run_id)
    response = post(self, run_id, timeout_s=timeout_s)
    if fault == "token-before-result":
        original_auth = auth_path.read_bytes()
        auth_path.write_bytes(original_auth + b" ")
    if fault == "lost-response":
        assert response == 202
        raise FabroUnavailable("BOUNDED_CANCEL_TRANSPORT_UNAVAILABLE")
    return response
FabroClient.bounded_cancel = checked_post
if fault in ("before-intent-commit", "intent-commit-unknown", "before-result-commit", "result-commit-unknown",
             "after-result-commit-exit"):
    connection = prepared._private_connection
    class CommitFault:
        def __init__(self, inner):
            self.inner = inner
        def __getattr__(self, name):
            return getattr(self.inner, name)
        def execute(self, sql, *args):
            if sql == "COMMIT" and (("result" in fault and posts) or ("intent" in fault and not posts)):
                if fault.startswith("before-"):
                    interrupt(93 if posts else 92)
                self.inner.execute(sql, *args)
                if fault == "after-result-commit-exit":
                    interrupt(94)
                raise AttributeError("fixture committed before capture")
            return self.inner.execute(sql, *args)
    @contextmanager
    def wrapped_connection(*args, **kwargs):
        with connection(*args, **kwargs) as c:
            yield c if kwargs.get("readonly") else CommitFault(c)
    prepared._private_connection = wrapped_connection
if fault in ("provider-after-observation", "queue-after-observation", "missing-observation", "provider-before-post",
             "provider-before-result", "foreign-observation", "clock-backward", "active-after-ack"):
    observe = cancel.observe_run
    returned = []
    def observe_or_missing(*args, **kwargs):
        global checked
        value = None if fault == "missing-observation" else observe(*args, **kwargs)
        returned.append(True)
        if value is not None and fault == "foreign-observation":
            value = replace(value, graph_sha256="0" * 64)
        if value is not None and fault == "active-after-ack":
            value = replace(value, native_state="running", terminal=None)
        if fault == "clock-backward":
            checked -= timedelta(seconds=1)
        return value
    cancel.observe_run = observe_or_missing
    if fault in ("provider-after-observation", "provider-before-post", "provider-before-result"):
        reserve = cancel._reserve_quiescent_provider
        def reserve_and_change(*args, **kwargs):
            proof, verify = reserve(*args, **kwargs)
            def changed():
                verify()
                if (fault == "provider-after-observation" and returned or
                    fault == "provider-before-post" and len(returned) >= 3 and not posts or
                    fault == "provider-before-result" and posts):
                    raise cancel.Refused("PRIVATE_DENIED_PROVIDER_NOT_QUIESCENT")
            return proof, changed
        cancel._reserve_quiescent_provider = reserve_and_change
    elif fault == "queue-after-observation":
        verify = prepared._HistoricalCustody.verify
        def changed_queue(self, *args, **kwargs):
            verify(self, *args, **kwargs)
            if returned:
                raise cancel.Refused("PRIVATE_PREPARED_QUEUE_CUSTODY_CHANGED")
        prepared._HistoricalCustody.verify = changed_queue
def record_failure(operation):
    def tracked(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except Exception as exc:
            code = getattr(exc,"code",type(exc).__name__)
            if str(exc).startswith(("PRIVATE_", "AFO_")) and str(exc).replace("_", "").isalnum():
                code = str(exc)
            failures.extend((Path(frame.filename).name, frame.name, frame.lineno, code)
                            for frame in traceback.extract_tb(exc.__traceback__) if "forge_factory" in frame.filename)
            raise
    return tracked
cancel._persist = record_failure(cancel._persist)
cancel._open_scope = record_failure(cancel._open_scope)
cancel._CancelScope.check = record_failure(cancel._CancelScope.check)
try:
    status = conductor.main(options)
finally:
    if original_auth is not None:
        auth_path.write_bytes(original_auth)
    print(json.dumps(diagnostics()), file=sys.stderr)
raise SystemExit(status)
'''
    args = ["--private-prepared-root", str(root), "--private-envelope", str(envelope), "--private-worker-grant", FIXTURE_WORKER_GRANT,
            "--max-cycles", "1", "--cancel-ended-private-native"]
    run = subprocess.run(executable + ["-c", child, str(root), at.isoformat(), fault, *args], cwd=REPO_ROOT,
                         capture_output=True, text=True, timeout=60, check=False)
    reply = json.loads(run.stdout) if run.stdout else None
    diagnostics = json.loads(run.stderr.splitlines()[-1]) if run.stderr.splitlines() and run.stderr.splitlines()[-1].startswith("{") else {}
    assert run.returncode == expected, (fault, run.returncode, reply, diagnostics, run.stderr[-1200:] if not diagnostics else "")
    if expected in (91, 92, 93, 94):
        count_path = root / "cancel-fault-count.json"
        diagnostics = json.loads(count_path.read_bytes())
        count_path.unlink()
    assert diagnostics["provider_connections"] == 0, diagnostics
    return reply, diagnostics


def rehearse_private_cancel_dialect(root, detail, journal, envelope, intent, instance, primary, peer, native, before, snapshot,
                                    *, executable, durable=None, release_gate=None):
    """Characterize the installed cancellation API on disposable native processes only."""
    import httpx

    probe = load_probe("fabro-identity")
    job = json.loads(before["afo_product_jobs"][0][1])
    expected = ExpectedRun(FIXTURE_ORDER, job["attempt_id"], job["job_id"], job["nonce"],
                           str(detail.parent / "workspace"), native["native_graph_sha256"])
    chosen = observe_run(instance, expected, token=primary[2], returned_id=native["native_run"])
    assert chosen.native_state == "running"
    assert not (detail / "stages/intake.json").exists()
    active_refusal = None
    if durable == "unadopted":
        active_refusal, trace = _invoke_durable_cancel(executable, root, envelope, journal, before, expected=1)
        assert "rejected" in active_refusal and trace["posts"] == 0
        assert snapshot("after-active-authority-cancel-refusal") == before
    if durable == "cause-change":
        (root / "authority/revoked.txt").write_text(FIXTURE_WORKER_GRANT + "\n")
    else:
        intent.set("STOPPED", actor="fixture", reason="characterize cancellation of the disposable model-free native run")
    protected = _historical_fingerprint(root, detail, journal, envelope)
    with httpx.Client(base_url=peer[1], timeout=3, trust_env=False, headers={"Authorization": f"Bearer {peer[2]}"}) as api:
        _, peer_run = probe.marker(api, root / "cancel-dialect-peer")
        assert peer_run != chosen.run_id
        started = api.post(f"/api/v1/runs/{peer_run}/start")
        assert not started.is_error, started.status_code

    def lifecycle(run):
        current = run["lifecycle"]
        status = current["status"]
        return {"kind": status["kind"], "reason": status.get("reason"), "status_fields": sorted(status),
                "lifecycle_fields": sorted(current), "cancellation_fields": {
                    key: value for key, value in current.items() if "cancel" in key.lower()
                    and (value is None or type(value) in (bool, int) or isinstance(value, str) and len(value) <= 128)
                }}

    original_state = lifecycle(primary[4].get_run(chosen.run_id))
    peer_before = lifecycle(peer[4].get_run(peer_run))
    started_at = time.monotonic()
    arms = []
    ordinal = 1
    last_offset = 0
    total_posts = 0
    raced = durable in ("race-success", "race-failure")
    stage_mode = None
    stage_created = False
    fixture_cleanup = False
    queue_path = root / "conductor/private-prepared.sqlite3"
    auth_sha = sha256_file(root / "cli-home/.fabro/auth.json")

    def invoke(fault="none", expected=0, offset=0):
        nonlocal total_posts, last_offset
        reply, trace = _invoke_durable_cancel(executable, root, envelope, journal, before, offset=offset, fault=fault, expected=expected)
        total_posts += trace["posts"]
        last_offset = max(last_offset, offset)
        arms.append({"fault": fault, "offset": offset, "reply": reply, "posts": trace["posts"]})
        return reply, trace

    def expect_held_ordinal(count, results):
        rows = snapshot(f"cancel-held-{len(arms)}")
        changed = {name for name in before if before[name] != rows[name]}
        assert changed == {"afo_schema_version", "sqlite_schema", "afo_execution_evidence"}
        evidence = rows["afo_execution_evidence"][len(before["afo_execution_evidence"]):]
        assert len([r for r in evidence if r[1].startswith("PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:")]) == count
        assert len([r for r in evidence if r[1].startswith("PRIVATE_PREPARED_NATIVE_CANCEL_RESULT:")]) == results

    if durable:
        if durable == "unadopted":
            missing, trace = invoke("missing-observation", 2)
            assert missing["reason"] == "OBSERVATION_UNAVAILABLE" and trace["posts"] == 0
            for fault in ("foreign-observation", "clock-backward"):
                rejected, trace = invoke(fault, 1)
                assert "rejected" in rejected and trace["posts"] == 0
            provider_port = int(native["denied_provider_url"].rsplit(":", 1)[1])
            with socket.socket() as busy_provider:
                busy_provider.bind(("127.0.0.1", provider_port))
                busy_provider.listen()
                rejected, trace = invoke("busy-provider", 1)
                assert "rejected" in rejected and trace["posts"] == 0
            assert snapshot("after-pre-ack-custody-refusals") == before
        if durable == "precommit":
            reply, trace = invoke("before-intent-commit", 92)
            assert reply is None and trace["posts"] == 0 and sha256_file(queue_path) == protected[queue_path]
            assert queue_path.with_name(queue_path.name + "-journal").read_bytes()[:12] == bytes(12)
            response, transport = invoke(offset=1)
        elif durable in ("before-post", "intent-commit", "cause-change", "provider-before-post"):
            fault, exit_code = ("before-post-exit", 91) if durable == "before-post" else ("intent-commit-unknown", 2)
            if durable == "cause-change":
                fault, exit_code = "before-post-exit", 91
            if durable == "provider-before-post":
                fault, exit_code = "provider-before-post", 2
            reply, trace = invoke(fault, exit_code)
            assert trace["posts"] == 0 and (reply is None if exit_code == 91 else reply["reason"] ==
                                           ("CUSTODY_CHANGED" if durable == "provider-before-post" else "COMMIT_UNKNOWN"))
            expect_held_ordinal(1, 0)
            if durable == "cause-change":
                intent.set("STOPPED", actor="fixture", reason="change original ended cause between spent ordinals")
                protected[root / "authority/operations.json"] = sha256_file(root / "authority/operations.json")
            waiting, trace = invoke(offset=1)
            assert waiting["reason"] == "BACKOFF" and trace["posts"] == 0
            ordinal = 2
            response, transport = invoke(offset=16)
        elif durable in ("result-commit", "lost-response"):
            fault, exit_code = ("result-commit-unknown", 2) if durable == "result-commit" else ("lost-response", 0)
            response, transport = invoke(fault, exit_code)
            assert response["reason"] == ("COMMIT_UNKNOWN" if exit_code == 2 else "UNRESOLVED_RESPONSE")
            expect_held_ordinal(1, 1)
        elif durable == "result-precommit":
            response, transport = invoke("before-result-commit", 93)
            assert response is None and transport["posts"] == 1
            assert queue_path.with_name(queue_path.name + "-journal").read_bytes()[:12] == bytes(12)
        elif durable == "result-postcommit":
            response, transport = invoke("after-result-commit-exit", 94)
            assert response is None and transport["posts"] == 1
            expect_held_ordinal(1, 1)
            assert not queue_path.with_name(queue_path.name + "-journal").exists()
        elif durable in ("provider-before-result", "token-before-result"):
            response, transport = invoke(durable, 2)
            assert response["reason"] == "CUSTODY_CHANGED" and transport["posts"] == 1
            expect_held_ordinal(1, 0)
        elif durable == "cap":
            for ordinal, offset in enumerate((0, 16, 47), 1):
                reply, trace = invoke("before-post-exit", 91, offset)
                assert reply is None and trace["posts"] == 0
                expect_held_ordinal(ordinal, 0)
            response, transport = invoke(expected=2, offset=110)
            assert response["reason"] == "ATTEMPT_CAP" and transport["posts"] == 0
            assert lifecycle(primary[4].get_run(chosen.run_id))["kind"] == "running"
            # Tear down only the disposable fixture, after independently verifying the cap.
            response_code = primary[4].cancel(chosen.run_id)
            fixture_cleanup = True
        elif raced:
            reply, trace = invoke("before-post-exit", 91)
            assert reply is None and trace["posts"] == 0
            expect_held_ordinal(1, 0)
            assert lifecycle(primary[4].get_run(chosen.run_id))["kind"] == "running"
            if durable == "race-failure":
                # The actual intake process fails to write its receipt after
                # the already reserved cancellation ordinal. Only the fixture
                # output directory permissions are changed.
                directory = detail / "stages"
                if not directory.exists():
                    directory.mkdir(mode=0o700)
                    stage_created = True
                stage_mode = directory.stat().st_mode & 0o777
                directory.chmod(0o500)
            assert release_gate is not None
            release_gate()
            response_code = None
        else:
            response, transport = invoke()
        if not raced and durable not in ("cap", "result-commit", "lost-response", "result-precommit", "result-postcommit", "provider-before-result", "token-before-result"):
            assert response == {"status": "CANCEL_ACKNOWLEDGED", "reason": "HTTP_202", "ordinal": ordinal, "run_id": chosen.run_id}, (response, transport)
        if not raced and not fixture_cleanup:
            assert total_posts == 1 and transport["provider_connections"] == 0
            response_code = 202
    else:
        response_code = primary[4].cancel(chosen.run_id)
    observations = []

    def ended():
        row = primary[4].get_run(chosen.run_id)
        state = lifecycle(row)
        if not observations or observations[-1]["state"] != state:
            observations.append({"elapsed_s": round(time.monotonic() - started_at, 3), "state": state})
        return row if state["kind"] in {"succeeded", "failed", "cancelled", "denied"} else None

    try:
        ended_row = probe.wait_for(ended, primary[0])
    finally:
        if stage_mode is not None:
            (detail / "stages").chmod(stage_mode)
            if stage_created:
                (detail / "stages").rmdir()
    exact_terminal = observe_run(instance, expected, token=primary[2], returned_id=chosen.run_id, terminal_evidence=True)
    def peer_terminal():
        row = peer[4].get_run(peer_run)
        return row if row["lifecycle"]["status"]["kind"] in {"succeeded", "failed", "cancelled", "denied"} else None

    peer_finished = probe.wait_for(peer_terminal, peer[0])
    assert peer_finished["lifecycle"]["status"]["kind"] == "succeeded"
    expected_native = {"race-success": ("succeeded", "completed"), "race-failure": ("failed", "workflow_error")}.get(durable, ("failed", "cancelled"))
    assert response_code == (None if raced else 202) and (exact_terminal.native_state, exact_terminal.terminal.reason) == expected_native, (response_code, observations)
    if durable == "race-success":
        receipt = detail / "stages/intake.json"
        assert receipt.is_file() and exact_terminal.terminal.intake is not None and protected[receipt] is None
        protected[receipt] = sha256_file(receipt)
    elif durable == "race-failure":
        assert not (detail / "stages/intake.json").exists() and exact_terminal.terminal.intake is None
    assert not any(ended_row["usage"]["tokens"].values()) and not any(peer_finished["usage"]["tokens"].values())
    if durable == "result-precommit":
        replay, replay_transport = invoke(offset=16)
        assert replay == {"status": "TERMINAL_OBSERVED", "reason": "NATIVE_TERMINAL_HELD", "ordinal": 1, "run_id": chosen.run_id}, replay
        assert replay_transport["posts"] == 0 and not queue_path.with_name(queue_path.name + "-journal").exists()
    after = snapshot("after-cancel-dialect")
    report = {"cancel_dialect_discovery_only": not bool(durable), "cancel_http_status": response_code, "cancel_original_state": original_state,
              "cancel_observations": observations, "cancel_native_terminal": exact_terminal.terminal.reason,
              "cancel_peer_before": peer_before, "cancel_peer_terminal": lifecycle(peer_finished), "cancel_zero_token_usage": True, "peer_runs": 1}
    if durable:
        current = _historical_fingerprint(root, detail, journal, envelope)
        assert all(current[path] == sha for path, sha in protected.items() if path != queue_path)
        assert {name for name in before if before[name] != after[name]} == {"afo_schema_version", "sqlite_schema", "afo_execution_evidence"}
        assert after["afo_schema_version"][-1][0] == 18
        new_rows = after["afo_execution_evidence"][len(before["afo_execution_evidence"]):]
        has_result = not raced and not fixture_cleanup and durable not in ("result-precommit", "provider-before-result", "token-before-result")
        if raced:
            assert total_posts == 0
        assert len(new_rows) == ordinal + int(has_result) and all(digest(json.loads(row[2])) == row[3] for row in new_rows)
        if durable == "cause-change":
            causes = [json.loads(row[2])["ended_cause"]["kind"] for row in new_rows if row[1].startswith("PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:")]
            assert causes == ["REVOKED", "STOP"]
        assert before["afo_resource_ownership"] == after["afo_resource_ownership"]
        replay, replay_transport = invoke(offset=last_offset + 16)
        assert replay == {"status": "TERMINAL_OBSERVED", "reason": "NATIVE_TERMINAL_HELD", "ordinal": ordinal, "run_id": chosen.run_id}, replay
        assert replay_transport["posts"] == 0 and replay_transport["provider_connections"] == 0
        assert snapshot("after-cancel-replay") == after
        if durable == "unadopted":
            for fault in ("provider-after-observation", "queue-after-observation"):
                rejected, trace = invoke(fault, 1, last_offset + 1)
                assert "rejected" in rejected and trace["posts"] == 0
                assert snapshot("after-cancel-custody-refusal") == after
            acknowledged, trace = invoke("missing-observation", 0, last_offset + 1)
            assert acknowledged["reason"] == "HTTP_202" and trace["posts"] == 0
            active, trace = invoke("active-after-ack", 0, last_offset + 1)
            assert active["reason"] == "HTTP_202" and trace["posts"] == 0
            attention, trace = invoke("missing-observation", 2, 700)
            assert attention["reason"] == "ACK_TIMEOUT" and trace["posts"] == 0
            assert snapshot("after-cancel-missing-acknowledgment") == after
        report.update(cancel_durable_predecessor=before["afo_schema_version"][-1][0], cancel_durable_post_count=total_posts,
                      cancel_replay_post_count=replay_transport["posts"], cancel_intent_sha256=new_rows[0][3],
                      cancel_result_sha256=new_rows[-1][3] if has_result else None, cancel_lease_held=True,
                      cancel_business_rows_unchanged=True, cancel_fixture_cleanup_post=fixture_cleanup,
                      cancel_spent_ordinals=ordinal, cancel_controls=arms)
        if active_refusal is not None:
            report["cancel_active_authority_refusal"] = active_refusal
        assert sha256_file(root / "cli-home/.fabro/auth.json") == auth_sha
    else:
        assert _historical_fingerprint(root, detail, journal, envelope) == protected and after == before
        report["cancel_original_queue_unchanged"] = True
    return report, after


def _invoke_cancel_terminal(executable, root, envelope, before, *, expected=0, finalize=True, fault="none"):
    samples = []
    for row in before["afo_execution_evidence"]:
        value = json.loads(row[2])
        if row[1].startswith("PRIVATE_PREPARED_NATIVE_CANCEL_INTENT:"):
            samples.append(datetime.fromisoformat(value["reserved_at"]))
        elif row[1].startswith("PRIVATE_PREPARED_NATIVE_CANCEL_RESULT:"):
            samples.append(datetime.fromisoformat(value["recorded_at"]))
    at = max(samples) + timedelta(seconds=1)
    child = '''
import json, os, socket, sys, traceback
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from forge_factory.afo import conductor, private_prepared_launch as prepared, private_cancel_terminal as terminal
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.fabro.client import FabroClient

root, sample, fault, *options = sys.argv[1:]
root = Path(root)
checked = datetime.fromisoformat(sample)
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return checked.astimezone(tz or UTC)
prepared.datetime = Clock
destinations, failures, reached = [], [], []
def diagnostics():
    return {"fabro_connections": destinations.count("fabro"), "provider_connections": destinations.count("other"),
            "refusals": failures[-20:], "fault_reached": fault in reached}
def interrupt(code):
    reached.append(fault)
    print(json.dumps(diagnostics()), file=sys.stderr, flush=True)
    os._exit(code)
port = urlsplit(json.loads((root / "intake/launch.json").read_bytes())["fabro"]["base_url"]).port
def destination(operation):
    def checked_destination(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            allowed = address[1] == port and address[0] == "127.0.0.1"
            destinations.append("fabro" if allowed else "other")
            assert allowed, "Unexpected non-Fabro connection"
        return operation(sock, address)
    return checked_destination
socket.socket.connect = destination(socket.socket.connect)
socket.socket.connect_ex = destination(socket.socket.connect_ex)
def forbidden(*args, **kwargs):
    raise AssertionError("Terminal settlement attempted a cancellation POST")
FabroClient.bounded_cancel = FabroClient.cancel = forbidden
if fault in ("before-release", "after-release"):
    release = MissionLedger._release_private_owner_in
    def release_fault(*args, **kwargs):
        if fault == "before-release":
            interrupt(90)
        release(*args, **kwargs)
        interrupt(91)
    MissionLedger._release_private_owner_in = release_fault
if fault in ("before-commit", "after-commit", "commit-unknown"):
    connection = prepared._private_connection
    class CommitFault:
        def __init__(self, inner):
            self.inner = inner
        def __getattr__(self, name):
            return getattr(self.inner, name)
        def execute(self, sql, *args):
            if sql == "COMMIT":
                if fault == "before-commit":
                    interrupt(92)
                self.inner.execute(sql, *args)
                if fault == "after-commit":
                    interrupt(93)
                reached.append(fault)
                raise AttributeError("fixture lost commit acknowledgment")
            return self.inner.execute(sql, *args)
    @contextmanager
    def wrapped_connection(*args, **kwargs):
        with connection(*args, **kwargs) as c:
            yield c if kwargs.get("readonly") else CommitFault(c)
    prepared._private_connection = wrapped_connection
if fault in ("missing-terminal", "foreign-observation", "missing-observation", "partial-success", "changed-refresh"):
    observe = terminal.observe_run
    observed = []
    def observed_fault(*args, **kwargs):
        result = observe(*args, **kwargs)
        observed.append(result)
        if fault != "changed-refresh" or len(observed) > 1:
            reached.append(fault)
        if fault == "foreign-observation":
            return replace(result, graph_sha256="0" * 64)
        if fault == "missing-terminal":
            return replace(result, terminal=None)
        if fault == "missing-observation":
            return None
        if fault == "partial-success":
            return replace(result, native_state="succeeded", terminal=replace(result.terminal, reason="partial_success", intake=None))
        if len(observed) == 1:
            # Initially fresh enough for the native proof, then expire before
            # the guarded refresh and change the immutable terminal evidence.
            return result
        return replace(result, terminal=replace(result.terminal, run_event_sha256="0" * 64))
    terminal.observe_run = observed_fault
    if fault == "changed-refresh":
        original_readback = terminal._readback
        def expire_readback(*args, **kwargs):
            import time
            result = original_readback(*args, **kwargs)
            time.sleep(1.1)
            return result
        terminal._readback = expire_readback
if fault == "selected-revision-change":
    select = terminal.select_ended_version
    def changed_selection(*args, **kwargs):
        version = select(*args, **kwargs)
        queue = root / "conductor/private-prepared.sqlite3"
        stat = queue.stat()
        os.utime(queue, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
        reached.append(fault)
        return version
    terminal.select_ended_version = changed_selection
def capture_failure(operation):
    def tracked(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except Exception as exc:
            code = getattr(exc,"code",type(exc).__name__)
            if str(exc).startswith(("PRIVATE_", "AFO_")) and str(exc).replace("_", "").isalnum():
                code = str(exc)
            failures.extend((Path(frame.filename).name, frame.name, frame.lineno, code)
                            for frame in traceback.extract_tb(exc.__traceback__) if "forge_factory" in frame.filename)
            raise
    return tracked
terminal._write = capture_failure(terminal._write)
terminal._readback = capture_failure(terminal._readback)
try:
    result = conductor.main(options)
finally:
    print(json.dumps(diagnostics()), file=sys.stderr)
raise SystemExit(result)
'''
    args = ["--private-prepared-root", str(root), "--private-envelope", str(envelope), "--private-worker-grant", FIXTURE_WORKER_GRANT,
            "--max-cycles", "1", "--finalize-ended-private-native" if finalize else "--settle-ended-private-native"]
    run = subprocess.run(executable + ["-c", child, str(root), at.isoformat(), fault, *args], cwd=REPO_ROOT, capture_output=True,
                         text=True, timeout=60, check=False)
    reply = json.loads(run.stdout) if run.stdout else None
    diagnostics = json.loads(run.stderr.splitlines()[-1]) if run.stderr.splitlines() and run.stderr.splitlines()[-1].startswith("{") else {}
    assert run.returncode == expected, (fault, run.returncode, reply, diagnostics, run.stderr[-1200:] if not diagnostics else "")
    assert diagnostics["provider_connections"] == 0, diagnostics
    return reply, diagnostics


def rehearse_cancel_terminal(executable, root, envelope, detail, journal, before, snapshot, *, case, native):
    protected = _historical_fingerprint(root, detail, journal, envelope)
    queue_path = root / "conductor/private-prepared.sqlite3"
    held = _invoke_historical_settlement(executable, root, envelope, expected=2)
    assert held == {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_SETTLEMENT_FENCED"}, held
    assert _historical_fingerprint(root, detail, journal, envelope) == protected
    controls = {}
    sidecar = queue_path.with_name(queue_path.name + "-journal")
    if case in ("controls", "adopted-controls"):
        for fault in ("missing-terminal", "foreign-observation", "missing-observation", "partial-success", "changed-refresh", "selected-revision-change"):
            refused, trace = _invoke_cancel_terminal(executable, root, envelope, before, expected=2, fault=fault)
            assert refused == held and trace["fault_reached"] and snapshot("cancel-terminal-refused-" + fault) == before, (refused, trace)
            assert _historical_fingerprint(root, detail, journal, envelope) == protected
            controls[fault] = {"reply": refused, "trace": trace}
        provider_port = int(native["denied_provider_url"].rsplit(":", 1)[1])
        with socket.socket() as busy_provider:
            busy_provider.bind(("127.0.0.1", provider_port))
            busy_provider.listen()
            refused, trace = _invoke_cancel_terminal(executable, root, envelope, before, expected=2)
            assert refused == held and trace["fabro_connections"] == 0
        assert snapshot("cancel-terminal-busy-provider") == before
        assert _historical_fingerprint(root, detail, journal, envelope) == protected
        controls["busy-provider"] = {"reply": refused, "trace": trace}
        for fault, code in (("before-release", 90), ("after-release", 91), ("before-commit", 92)):
            interrupted, trace = _invoke_cancel_terminal(executable, root, envelope, before, expected=code, fault=fault)
            assert interrupted is None and trace["fault_reached"] and snapshot("cancel-terminal-crash-" + fault) == before
            assert sidecar.read_bytes()[:12] == bytes(12)
            fingerprint = _historical_fingerprint(root, detail, journal, envelope)
            assert all(fingerprint[path] == sha for path, sha in protected.items() if path != sidecar)
            controls[fault] = {"trace": trace, "cold_rollback_sha256": fingerprint[sidecar], "v18_preserved": True}
    if case in ("after-commit", "commit-unknown"):
        interrupted, trace = _invoke_cancel_terminal(executable, root, envelope, before, expected=93 if case == "after-commit" else 2, fault=case)
        assert trace["fault_reached"]
        assert interrupted is None if case == "after-commit" else interrupted == {"status": "SETTLEMENT_REQUIRED", "reason": COMMIT_UNKNOWN}
        controls[case] = {"reply": interrupted, "trace": trace}
        reply = _invoke_historical_settlement(executable, root, envelope)
    else:
        reply, trace = _invoke_cancel_terminal(executable, root, envelope, before)
    assert reply["status"] == "NATIVE_SETTLED" and reply["disposition"] == "BLOCKED" and reply["replayed"] == (case in ("after-commit", "commit-unknown")), (reply,trace)
    after = snapshot("cancel-terminal-settled")
    assert after["afo_schema_version"][-1][0] == 19
    assert after["afo_execution_evidence"][:len(before["afo_execution_evidence"])] == before["afo_execution_evidence"]
    new = after["afo_execution_evidence"][len(before["afo_execution_evidence"]):]
    receipt, = [row for row in new if row[1] == "PRIVATE_PREPARED_NATIVE_CANCEL_SETTLEMENT"]
    settled = json.loads(receipt[2])
    assert receipt[3] == reply["settlement_sha256"] == digest(settled) and settled["terminal_proof"]["native_reason"] == native["cancel_native_terminal"]
    assert settled["predecessor_version"] == (13 if case in ("adopted", "adopted-controls", "commit-unknown") else 12)
    assert len(new) == 3 and {row[1] for row in new} == {"PRIVATE_PREPARED_NATIVE_CANCEL_SETTLEMENT", "NATIVE_TERMINAL", "QUIESCENCE"}
    assert after["afo_resource_ownership"][0][1] is None and after["afo_resource_ownership"][0][2] == before["afo_resource_ownership"][0][2]+1
    assert json.loads(after["afo_execution_liveness"][0][3])["revision"] == (4 if settled["predecessor_version"] == 12 else 5)
    assert after["afo_attempts"][0][3] == "CANCELLED" and after["afo_work_orders"][0][7] == "BLOCKED"
    if settled["predecessor_version"] == 13:
        assert after["afo_commands_outbox"] == before["afo_commands_outbox"]
    else:
        assert after["afo_commands_outbox"][0][7] == "QUARANTINED" and after["afo_commands_outbox"][0][9] is None
    changed = _historical_fingerprint(root, detail, journal, envelope)
    assert all(changed[path] == sha for path, sha in protected.items() if path != queue_path)
    expected_replay = {**reply, "replayed": True}
    assert _invoke_historical_settlement(executable, root, envelope) == expected_replay
    assert _invoke_historical_settlement(executable, root, envelope, finalize=True) == expected_replay
    if case in ("controls", "adopted-controls"):
        assert not sidecar.exists()
        sidecar.write_bytes(b"fixture foreign v19 rollback marker")
        try:
            foreign = _historical_fingerprint(root, detail, journal, envelope)
            assert _invoke_historical_settlement(executable, root, envelope, expected=2) == held
            assert _invoke_historical_settlement(executable, root, envelope, expected=2, finalize=True) == held
            assert _historical_fingerprint(root, detail, journal, envelope) == foreign
            controls["settled-sidecar-refused"] = {"reply": held, "marker_preserved": True}
        finally:
            sidecar.unlink()
    assert snapshot("cancel-terminal-replayed") == after
    assert _historical_fingerprint(root, detail, journal, envelope) == changed
    return {"cancel_terminal_ack": reply, "cancel_terminal_trace": trace, "cancel_terminal_predecessor": settled["predecessor_version"],
            "cancel_terminal_history_sha256": settled["cancel_history_sha256"], "cancel_terminal_release_once": True,
            "cancel_terminal_historical_v18_refused": True, "cancel_terminal_replayed": True,
            "cancel_terminal_controls": controls}, after


def rehearse_unadopted_writer(executable, root, envelope, detail, journal, at, before, snapshot, native, case, reader_result,
                              binding, *, faults=None, receipt_control=None):
    receipt_path = detail / "stages/intake.json"
    if receipt_control in ("missing", "mismatched"):
        receipt_path.rename(receipt_path.with_suffix(".fixture-original"))
        if receipt_control == "mismatched":
            receipt_path.write_bytes(b"{}")
            receipt_path.chmod(0o400)
    protected = _historical_fingerprint(root, detail, journal, envelope)
    queue_path = root / "conductor/private-prepared.sqlite3"
    sidecar = queue_path.with_name(queue_path.name + "-journal")
    controls = {}

    def assert_hold(label, *, fault="none", grant=FIXTURE_WORKER_GRANT):
        fingerprint = _historical_fingerprint(root, detail, journal, envelope)
        observation, trace = _invoke_unadopted_writer(executable, root, envelope, at, expected=2, fault=fault, grant=grant)
        assert observation["status"] == "SETTLEMENT_REQUIRED" and snapshot(f"writer-refusal-{label}") == before, observation
        assert _historical_fingerprint(root, detail, journal, envelope) == fingerprint
        assert fault == "none" or trace["fault_reached"], trace
        controls[label] = {"reply": observation, "trace": trace}

    if case == "expired":
        assert_hold("changed-ended-cause", fault="cause-changed")
    if faults == "lost-ack":
        assert case == "success" and binding is not None
        for fault in ("unavailable", "cancelled", "partial-success", "foreign-native-result", "clock-backward",
                      "control-changed", "journal-changed", "source-changed", "precommit-io"):
            assert_hold(fault, fault=fault)
        assert_hold("invalid-scope", grant="WRONG")
        assert controls["invalid-scope"]["trace"]["fabro_connections"] == 0
        provider_port = int(native["denied_provider_url"].rsplit(":", 1)[1])
        with socket.socket() as busy_provider:
            busy_provider.bind(("127.0.0.1", provider_port))
            busy_provider.listen()
            assert_hold("busy-provider")
            assert controls["busy-provider"]["trace"]["fabro_connections"] == 0
        for label in ("missing-witness", "alternate-nonce", "incompatible-audit"):
            with _invalid_unadopted_history(root, journal, binding, label):
                assert_hold(label)
                assert controls[label]["trace"]["fabro_connections"] == 0
        assert _historical_fingerprint(root, detail, journal, envelope) == protected

        for fault, code in (("before-migration", 90), ("after-migration", 91), ("after-release", 92)):
            observation, trace = _invoke_unadopted_writer(executable, root, envelope, at, expected=code, fault=fault)
            assert observation is None and snapshot(f"writer-interruption-{fault}") == before
            interrupted = _historical_fingerprint(root, detail, journal, envelope)
            assert all(interrupted[path] == sha for path, sha in protected.items() if path != sidecar)
            if fault == "before-migration":
                assert not sidecar.exists()
            else:
                cold = sidecar.read_bytes()
                assert cold[:12] == bytes(12)
                controls[fault] = {"cold_rollback_sha256": sha256_bytes(cold), "v12_preserved": True, "trace": trace}
                if fault == "after-migration":
                    sidecar.write_bytes(b"x" + cold[1:])
                    try:
                        foreign = _historical_fingerprint(root, detail, journal, envelope)
                        invalid, trace = _invoke_unadopted_writer(executable, root, envelope, at, expected=2)
                        assert invalid["status"] == "SETTLEMENT_REQUIRED" and trace["fabro_connections"] == 0
                        assert _historical_fingerprint(root, detail, journal, envelope) == foreign
                        controls["invalid-cold-rollback"] = {"reply": invalid, "trace": trace}
                    finally:
                        sidecar.write_bytes(cold)
            controls.setdefault(fault, {"v12_preserved": True, "trace": trace})

    held = case in ("pending-empty", "live")
    if faults == "lost-ack":
        lost, trace = _invoke_unadopted_writer(executable, root, envelope, at, expected=93, fault="after-commit")
        assert lost is None
        controls["after-commit"] = trace
        reply = _invoke_historical_settlement(executable, root, envelope)
    elif faults in ("ack-io", "ack-exception"):
        unknown, trace = _invoke_unadopted_writer(executable, root, envelope, at, expected=2, fault=faults)
        assert unknown == {"status": "SETTLEMENT_REQUIRED", "reason": COMMIT_UNKNOWN} and trace["fault_reached"], (unknown, trace)
        controls["committed-unknown"] = {"reply": unknown, "trace": trace}
        reply = _invoke_historical_settlement(executable, root, envelope)
    else:
        fault = "no-intake-event" if receipt_control == "no-intake-event" else "none"
        reply, trace = _invoke_unadopted_writer(executable, root, envelope, at, expected=2 if held else 0, fault=fault)
        assert fault == "none" or trace["fault_reached"], trace
    after = snapshot("unadopted-writer-result")
    actual = _historical_fingerprint(root, detail, journal, envelope)
    if held:
        assert reply["status"] == "SETTLEMENT_REQUIRED" and after == before and actual == protected
    else:
        assert reply["status"] == "NATIVE_SETTLED" and reply["disposition"] == "BLOCKED" and reply["replayed"] == bool(faults)
        assert reply["run_id"] == native["native_run"] and after["afo_schema_version"][-1][0] == 17
        assert all(actual[path] == sha for path, sha in protected.items() if path != queue_path)
        assert all(after[table] == before[table] for table in ("afo_product_jobs", "afo_missions", "afo_mission_orders",
                                                             "afo_mission_executions", "afo_leases", "afo_request_ledger"))
        with closing(sqlite3.connect(f"{queue_path.as_uri()}?mode=ro", uri=True)) as connection:
            assert connection.execute("SELECT holder,epoch FROM afo_resource_ownership").fetchall() == [(None, before["afo_resource_ownership"][0][2] + 1)]
            assert connection.execute("SELECT state,terminal_reason FROM afo_work_orders").fetchall() == [("BLOCKED", "PRIVATE_LAUNCH_AUTHORITY_ENDED")]
            assert connection.execute("SELECT state FROM afo_attempts").fetchall() == [("CANCELLED",)]
            assert connection.execute("SELECT state,ack_ref FROM afo_commands_outbox").fetchall() == [("QUARANTINED", None)]
            assert [r[0] for r in connection.execute("SELECT type FROM afo_lifecycle_events ORDER BY seq DESC LIMIT 3")] == [
                "afo.state_blocked", "afo.attempt_cancelled", "afo.attempt_unknown"]
            stored = json.loads(connection.execute("SELECT record FROM afo_execution_evidence WHERE kind='PRIVATE_PREPARED_UNADOPTED_SETTLEMENT'").fetchone()[0])
            assert stored["terminal_proof"]["evidence_sha256"] == (native.get("native_stage_receipt") if receipt_control is None else None)
        after_proof = _historical_fingerprint(root, detail, journal, envelope)
        assert _invoke_historical_settlement(executable, root, envelope) == {**reply, "replayed": True}
        assert _historical_fingerprint(root, detail, journal, envelope) == after_proof
    return {"unadopted_writer_case": case, "unadopted_writer_ack": reply, "unadopted_writer_trace": trace,
            "unadopted_writer_reader": reader_result, "unadopted_writer_original_inputs_preserved": True,
            "unadopted_writer_controls": controls, "unadopted_writer_receipt_control": receipt_control,
            "unadopted_writer_ack_control": faults}


def _invoke_historical_settlement(executable, root, envelope, *, expected=0, checked_at=0, fault="none", finalize=False):
    child = """
import json
import os
import socket
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from forge_factory.afo import conductor, private_native_dispatch as sender, private_prepared_launch as prepared
from forge_factory.fabro import private_observation
from forge_factory import common
from forge_factory.afo import private_terminal_settlement as terminal_settlement

sample, root, fault, expected, *arguments = sys.argv[1:]
root = Path(root)

class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(float(sample), tz or UTC)

prepared.datetime = FixtureClock

def forbidden(*args, **kwargs):
    raise AssertionError("Historical recovery used a live or write operation")

private_observation._revalidate = private_observation.observe_run = forbidden
sender._credentials = sender._verify_venue = sender._reserve_quiescent_provider = forbidden
socket.socket.connect = socket.socket.connect_ex = forbidden
prepared._ParkedIntake._existing_transaction = prepared._ParkedIntake.clear_cold_queue_rollback = forbidden
prepared._PrivateJournal.clear_cold_rollback = prepared._commit_private_launch = forbidden
open_connection = prepared._private_connection

@contextmanager
def read_only(*args, **kwargs):
    assert kwargs.get("readonly") is True
    with open_connection(*args, **kwargs) as connection:
        yield connection

prepared._private_connection = read_only
unlink = os.unlink

def unlinks(path, *args, **kwargs):
    directory = kwargs.get("dir_fd")
    name = Path(path)
    if directory is not None:
        name = Path(os.readlink(f"/proc/self/fd/{directory}")) / name
    assert not name.absolute().is_relative_to(root)
    return unlink(path, *args, **kwargs)

os.unlink = unlinks
late_items = {
    "late-control": "authority/operations.json",
    "late-queue": "conductor/private-prepared.sqlite3",
    "late-journal": "supervisor/incidents.sqlite3",
    "late-lock": "authority/operations.lock",
}
if fault in late_items:
    check = prepared._verified_historical_grants
    def displace(*args, **kwargs):
        result = check(*args, **kwargs)
        path = root / late_items[fault]
        if fault == "late-lock":
            path.rename(path.with_suffix(".held"))
            path.write_bytes(b"")
            return result
        path.write_bytes(path.read_bytes())
        return result
    prepared._verified_historical_grants = displace
if fault == "forbid-grant-verification":
    prepared._verified_historical_grants = forbidden
if fault == "different-source":
    common.REPO_ROOT = root / "different-source"
    prepared._verified_historical_grants = forbidden
rejections = []
if fault == "time-scoped-signer":
    grant_files = prepared._historical_grant_files
    prepared.TemporaryDirectory = forbidden
    prepared.authz.signature_valid = forbidden
    def observe_refusal(role):
        try:
            return grant_files(role)
        except prepared.Refused as exc:
            rejections.append((role["ref"], exc.code))
            raise
    prepared._historical_grant_files = observe_refusal
events = []
files = {prepared.__file__, terminal_settlement.__file__}
def trace(frame, event, details):
    if event == "call":
        if frame.f_code.co_filename not in files:
            return None
        frame.f_trace_lines = False
    elif event == "exception":
        exc_type, exc, _ = details
        if exc_type is not StopIteration and len(events) < 50:
            events.append((frame.f_code.co_name, frame.f_lineno, getattr(exc, "code", exc_type.__name__)))
    return trace

if expected == "0":
    sys.settrace(trace)
try:
    status = conductor.main(arguments)
finally:
    sys.settrace(None)
if status and expected == "0":
    print(json.dumps(events[-12:]), file=sys.stderr)
if fault == "time-scoped-signer":
    assert rejections and rejections[0][1] == prepared.LAUNCH_AUTHORITY_UNVERIFIED
raise SystemExit(status)
"""
    action = "--finalize-ended-private-native" if finalize else "--settle-ended-private-native"
    options = ["--private-prepared-root", str(root), "--private-envelope", str(envelope),
               "--private-worker-grant", FIXTURE_WORKER_GRANT, "--max-cycles", "1", action]
    run = subprocess.run(executable + ["-c", child, str(checked_at), str(root), fault, str(expected), *options], cwd=REPO_ROOT,
                         capture_output=True, text=True, timeout=60, check=False)
    lines = run.stderr.splitlines()
    diagnostic = json.loads(lines[-1]) if run.returncode != expected and lines and lines[-1].startswith("[[") else None
    assert run.returncode == expected, (fault, run.returncode, sha256_bytes(run.stdout.encode()), diagnostic)
    result = json.loads(run.stdout)
    if expected == 2:
        assert result == {"status": "SETTLEMENT_REQUIRED", "reason": "PRIVATE_PREPARED_SETTLEMENT_FENCED"}
    return result


def _replace_historical_signer(root, queue, journal, detail, final_queue):
    """Rebuild consistent private CRE evidence with a fixture key and leave the AFO adoption intact."""
    from forge_factory.reliability import policy as cre_policy

    def file_id(path):
        record = path.stat()
        return record.st_dev, record.st_ino

    def artifact(raw):
        return {"sha256": sha256_bytes(raw), "base64": base64.b64encode(raw).decode()}

    sealed = json.loads((root / "intake/launch.json").read_bytes())
    instance_fields = sealed["fabro"]
    for name in ("executable_id", "storage_id", "sqlite_id"):
        instance_fields[name] = tuple(instance_fields[name])
    instance = PrivateFabroInstance(**instance_fields)
    workspace = detail.parent / "workspace"
    product_path = workspace / ".forge-run/durable-binding.json"
    product = json.loads(product_path.read_bytes())
    adoption, = [json.loads(row[2]) for row in final_queue["afo_execution_evidence"]
                 if row[1] == "PRIVATE_PREPARED_NATIVE_ADOPTION"]
    selected = ExpectedRun(FIXTURE_ORDER, product["attempt_id"], product["job_id"], product["nonce"],
                           str(workspace), sealed["native"]["files"]["graph"])
    with closing(sqlite3.connect(journal)) as connection, connection:
        raw, = connection.execute("SELECT receipt FROM cre_side_effects WHERE status='PENDING'").fetchone()
        witness = json.loads(raw)["launch_authority"]
        binding = PrivateLaunchBinding(
            product["order_id"], witness["manifest_sha256"], product["operations_epoch"],
            file_id(queue), file_id(journal), file_id(detail / "stages"), selected, instance,
            PrivateLaunchPreparation(adoption["send_fence_sha256"], file_id(product_path), digest(product),
                                     private_launch_authority_digest(witness)),
        )
        assert binding.sha256() == adoption["binding_sha256"]
        worker_files = witness["worker"]["files"]
        worker_grant = json.loads(base64.b64decode(worker_files["grant"]["base64"], validate=True))
        with tempfile.TemporaryDirectory(prefix="forge-fixture-replacement-signer-") as directory:
            stage = Path(directory)
            key = stage / "fixture-key"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
                           check=True, capture_output=True, timeout=15)
            grant = stage / f"{FIXTURE_WORKER_GRANT}.json"
            grant.write_bytes(canonical(worker_grant))
            signers = stage / "allowed-signers"
            signers.write_bytes(b"fixture-worker " + key.with_suffix(".pub").read_bytes())
            signature = authz.sign(grant, key)
            decision = authz.verify(worker_grant, policy_sha256=worker_grant["policy_sha256"], mode="PILOT",
                                    action="het_preflight_check", request={"order_id": FIXTURE_ORDER},
                                    now=datetime.fromisoformat(witness["verified_at"]), base=stage, allowed_signers=signers)
            assert decision.allow
            worker_files.update(signers=artifact(signers.read_bytes()), signature=artifact(signature.read_bytes()))
        altered = replace(binding, preparation=replace(binding.preparation, authority_sha256=private_launch_authority_digest(witness)))
        altered_sha = altered.sha256()
        assert altered_sha != adoption["binding_sha256"]
        policy_value = cre_policy.load()
        expected = SideEffectJournal.private_confirmation_history(connection, binding, policy_value)
        definitions = {}
        for name in ("cre_side_effects_no_update", "cre_events_no_update"):
            definitions[name], = connection.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()
            connection.execute(f"DROP TRIGGER {name}")
        for record in expected:
            kind = record["kind"]
            status = "PENDING" if kind == "pending" else "DONE"
            record["binding_sha256"] = altered_sha
            if kind == "pending":
                record["launch_authority"] = witness
            connection.execute("UPDATE cre_side_effects SET receipt=? WHERE status=?", (canonical(record).decode(), status))
            event = SideEffectJournal._private_event(altered, altered_sha, policy_value, kind, run_id=record.get("run_id"))
            timestamp, = connection.execute("SELECT ts_utc FROM cre_events WHERE event_id=?", (event["event_id"],)).fetchone()
            event = SideEffectJournal._private_event(altered, altered_sha, policy_value, kind,
                                                     timestamp=timestamp, run_id=record.get("run_id"))
            connection.execute("UPDATE cre_events SET record=? WHERE event_id=?", (canonical(event).decode(), event["event_id"]))
        for definition in definitions.values():
            connection.execute(definition)
        assert SideEffectJournal.private_confirmation_history(connection, altered, policy_value) == expected


def rehearse_historical_settlement(executable, root, envelope, detail, journal, intent, process, expected, final_queue):
    queue = root / "conductor/private-prepared.sqlite3"
    receipt = detail / "stages/intake.json"
    worker = root / json.loads((root / "intake/launch.json").read_bytes())["worker"]["root_name"]
    marker = worker / swe3_preflight_cohort.MARKER
    def checked(*, success=True, fault="none"):
        hashes = _historical_fingerprint(root, detail, journal, envelope)
        result = _invoke_historical_settlement(executable, root, envelope, expected=0 if success else 2, fault=fault)
        if success:
            assert result == expected
        assert _historical_fingerprint(root, detail, journal, envelope) == hashes

    checked()
    with intent.lock():
        stopped = intent.read()
        assert stopped["mode"] == "STOPPED"
        intent._write({**stopped, "effective_stop": True, "stop_settlement": {"settled": True}})
    checked()
    protected_queue = sha256_file(queue)
    for db in (queue, journal):
        cold = db.with_name(db.name + "-journal")
        try:
            cold.write_bytes(bytes(1024))
            checked(success=False, fault="forbid-grant-verification")
        finally:
            cold.unlink()
    for original in (receipt, marker, intent.path.with_suffix(".lock")):
        retained = original.with_suffix(original.suffix + ".held")
        original.rename(retained)
        try:
            original.write_bytes(retained.read_bytes())
            if original == marker:
                malformed = json.loads(original.read_bytes())
                malformed["historical"]["policy"] = 0
                original.write_bytes(canonical(malformed) + b"\n")
            checked(success=False)
        finally:
            retained.replace(original)
    saved_journal = journal.read_bytes()
    for problem in ("stripped", "edited"):
        with closing(sqlite3.connect(journal)) as connection, connection:
            trigger, = connection.execute("SELECT sql FROM sqlite_schema WHERE name='cre_side_effects_no_update'").fetchone()
            row, = connection.execute("SELECT receipt FROM cre_side_effects WHERE status='PENDING'").fetchone()
            pending = json.loads(row)
            if problem == "stripped":
                del pending["launch_authority"]
            else:
                pending["launch_authority"]["boottime_ns"] -= 1
            connection.execute("DROP TRIGGER cre_side_effects_no_update")
            connection.execute("UPDATE cre_side_effects SET receipt=? WHERE status='PENDING'", (canonical(pending).decode(),))
            connection.execute(trigger)
        try:
            checked(success=False, fault="forbid-grant-verification")
        finally:
            journal.write_bytes(saved_journal)
    try:
        _replace_historical_signer(root, queue, journal, detail, final_queue)
        checked(success=False, fault="forbid-grant-verification")
    finally:
        journal.write_bytes(saved_journal)
    checked(success=False, fault="different-source")
    saved_queue = queue.read_bytes()
    try:
        with closing(sqlite3.connect(queue)) as connection, connection:
            kind = "PRIVATE_PREPARED_NATIVE_ADOPTION"
            original, = connection.execute("SELECT record FROM afo_execution_evidence WHERE kind=?", (kind,)).fetchone()
            adoption = json.loads(original)
            adoption["binding_sha256"] = "0" * 64
            trigger, = connection.execute("SELECT sql FROM sqlite_schema WHERE name='afo_private_adoption_update'").fetchone()
            connection.execute("DROP TRIGGER afo_private_adoption_update")
            connection.execute("UPDATE afo_execution_evidence SET record=?,sha256=? WHERE kind=?",
                               (canonical(adoption).decode(), digest(adoption), kind))
            connection.execute(trigger)
        checked(success=False, fault="forbid-grant-verification")
    finally:
        queue.write_bytes(saved_queue)
    for fault in ("late-control", "late-queue", "late-journal", "late-lock"):
        try:
            checked(success=False, fault=fault)
        finally:
            held = intent.path.with_suffix(".held")
            if held.exists():
                held.replace(intent.path.with_suffix(".lock"))
    intent.set("RUNNING", actor="fixture", reason="resume after isolated historical settlement")
    process.terminate()
    process.wait(timeout=15)
    assert process.poll() is not None
    product_ref = json.loads(envelope.read_bytes())["authorization_ref"]
    retired = []
    for directory, grant in ((root / "authority", FIXTURE_WORKER_GRANT), (root / "authority/product", product_ref)):
        for path in (directory / "allowed-signers", directory / f"{grant}.json", directory / f"{grant}.sig"):
            original = path.with_suffix(path.suffix + ".retired")
            path.rename(original)
            retired.append((path, original))
    try:
        checked()
    finally:
        for path, original in retired:
            original.replace(path)
    assert sha256_file(queue) == protected_queue and len(final_queue["afo_request_ledger"]) == 0
    return {"ended_stop_replay": True, "ended_bookkeeping_replay": True,
            "ended_offline_replay_with_retired_grants": True, "ended_protected_images_unchanged": True,
            "ended_negative_controls": ["v13", "queue-journal", "cre-journal", "replaced-receipt", "malformed-marker",
                                         "replaced-lock", "stripped-witness", "edited-witness", "rehashed-replacement-signer",
                                         "different-source", "different-adoption", "control-changed-during-read",
                                         "queue-changed-during-read", "cre-changed-during-read", "lock-replaced-during-read"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "archive", "architecture", "plantuml", "evidence"):
        parser.add_argument(f"--{arg}", type=Path, required=True)
    parser.add_argument("--prior-intake", type=Path)
    exercise = parser.add_mutually_exclusive_group()
    exercise.add_argument("--park-only", action="store_true")
    exercise.add_argument("--bound-journal", action="store_true")
    exercise.add_argument("--worker-proof", action="store_true")
    exercise.add_argument("--claim-journal-proof", action="store_true")
    exercise.add_argument("--claim-proof", action="store_true")
    exercise.add_argument("--reservation-proof", action="store_true")
    exercise.add_argument("--dispatch-intent-proof", action="store_true")
    exercise.add_argument("--dispatch-intent-ack-proof", action="store_true")
    exercise.add_argument("--send-fence-proof", action="store_true")
    exercise.add_argument("--cre-launch-boundary-proof", action="store_true")
    exercise.add_argument("--cre-launch-commit-loss-proof", action="store_true")
    exercise.add_argument("--native-send-proof", action="store_true")
    exercise.add_argument("--native-send-loss-proof", action="store_true")
    exercise.add_argument("--native-send-postcommit-proof", action="store_true")
    exercise.add_argument("--native-send-clock-rollback-proof", action="store_true")
    exercise.add_argument("--native-send-cli-timeout-proof", action="store_true")
    exercise.add_argument("--native-send-cli-nonzero-proof", action="store_true")
    exercise.add_argument("--native-send-cli-spawn-proof", action="store_true")
    exercise.add_argument("--native-confirm-proof", action="store_true")
    exercise.add_argument("--native-adopt-proof", action="store_true")
    exercise.add_argument("--native-terminal-evidence-proof", action="store_true")
    exercise.add_argument("--native-terminal-failure-proof", action="store_true")
    exercise.add_argument("--native-terminal-settlement-proof", action="store_true")
    exercise.add_argument("--pre-send-closure-proof", choices=("parked", "claimed", "reserved", "intent", "fenced", "pending"))
    exercise.add_argument("--unadopted-terminal-proof", choices=("pending-empty", "live", "success", "failure", "hint",
                                                                 "confirmation", "expired", "revoked-product", "revoked-worker"))
    exercise.add_argument("--unadopted-settlement-proof", choices=("pending-empty", "live", "success", "failure", "hint",
                                                                   "confirmation", "expired", "revoked-product", "revoked-worker"))
    exercise.add_argument("--private-native-cancel-dialect", action="store_true")
    exercise.add_argument("--private-native-cancel-proof", choices=("unadopted", "adopted", "precommit", "before-post",
                                                                    "intent-commit", "result-precommit", "result-postcommit", "result-commit",
                                                                    "lost-response", "cause-change", "cap", "provider-before-post",
                                                                    "provider-before-result", "token-before-result"))
    exercise.add_argument("--private-native-cancel-terminal-proof", choices=("unadopted", "adopted", "uncertain", "missing-result",
                                                                            "controls", "adopted-controls", "after-commit", "commit-unknown",
                                                                            "race-success", "race-failure"))
    exercise.add_argument("--private-stop-reconciliation-proof", choices=("parked", "claimed", "fenced", "before-projection", "after-projection",
                                                                          "projection-fsync", "cold-pre-send", "cold-terminal",
                                                                          "pending-empty", "unadopted-live", "adopted-live", "v18",
                                                                          "terminal-success", "terminal-failure", "resume-race"))
    writer_controls = parser.add_mutually_exclusive_group()
    writer_controls.add_argument("--unadopted-settlement-faults", choices=("lost-ack", "ack-io", "ack-exception"))
    writer_controls.add_argument("--unadopted-settlement-receipt", choices=("missing", "mismatched", "no-intake-event"))
    parser.add_argument("--pre-send-closure-faults", action="store_true")
    parser.add_argument("--pre-send-closure-negative-proof", action="store_true")
    parser.add_argument("--native-adopt-projection-proof", action="store_true")
    parser.add_argument("--native-adopt-retention-proof", action="store_true")
    parser.add_argument("--native-active-stage-projection-proof", action="store_true")
    parser.add_argument("--pre-send-closure-authority", choices=("stop", "expire-prepared", "expire-booked",
                                                               "revoke-product", "revoke-worker"), default="stop")
    parser.add_argument("--pre-send-closure-binding", choices=("STAGED", "LINKED", "PUBLISHED"))
    parser.add_argument("--pre-send-closure-commit-fault", choices=("lost-ack", "ack-io"), default="lost-ack")
    parser.add_argument("--terminal-settlement-outcome", choices=("healthy", "unproven", "failed"), default="healthy")
    parser.add_argument("--terminal-settlement-ack", choices=("crash", "clean", "postcommit-receipt", "postcommit-expiry"))
    parser.add_argument("--historical-terminal-settlement", action="store_true")
    parser.add_argument("--historical-time-scoped-signer", action="store_true")
    parser.add_argument("--ended-native-settlement", choices=("stop", "revoked", "expired"))
    parser.add_argument("--witnessed-before-send", action="store_true")
    args = parser.parse_args()
    if args.native_adopt_projection_proof and not args.native_adopt_proof:
        parser.error("--native-adopt-projection-proof requires --native-adopt-proof")
    if args.native_adopt_retention_proof and not args.native_adopt_projection_proof:
        parser.error("--native-adopt-retention-proof requires --native-adopt-projection-proof")
    if args.native_active_stage_projection_proof and not (args.native_adopt_proof and args.native_adopt_projection_proof
                                                          and args.native_adopt_retention_proof):
        parser.error("--native-active-stage-projection-proof requires the C4 native adoption selectors")
    if args.native_active_stage_projection_proof and any((args.prior_intake, args.witnessed_before_send,
            args.private_stop_reconciliation_proof, args.pre_send_closure_faults, args.unadopted_settlement_faults,
            args.ended_native_settlement, args.historical_terminal_settlement, args.terminal_settlement_ack)):
        parser.error("C5 uses only the original signed native active-intake fixture")
    stop_case = args.private_stop_reconciliation_proof
    pre_send_stop = stop_case in ("parked", "claimed", "fenced", "before-projection", "after-projection", "projection-fsync", "cold-pre-send")
    if pre_send_stop:
        args.pre_send_closure_proof = stop_case if stop_case in ("parked", "claimed", "fenced") else "fenced"
    if (args.unadopted_settlement_faults or args.unadopted_settlement_receipt) and args.unadopted_settlement_proof != "success":
        parser.error("The unadopted writer fault and receipt controls require the success fixture")
    if args.pre_send_closure_faults and args.pre_send_closure_proof in (None, "pending"):
        parser.error("--pre-send-closure-faults requires an eligible --pre-send-closure-proof case")
    if args.pre_send_closure_negative_proof and (stop_case is not None or args.pre_send_closure_proof not in ("parked", "fenced")
                                                or args.pre_send_closure_binding is not None or args.pre_send_closure_authority != "stop"):
        parser.error("--pre-send-closure-negative-proof requires the parked or unbound fenced STOP case")
    if args.pre_send_closure_commit_fault == "ack-io" and not args.pre_send_closure_faults:
        parser.error("--pre-send-closure-commit-fault ack-io requires --pre-send-closure-faults")
    cause_cases = {"expire-prepared": "parked", "expire-booked": "reserved", "revoke-product": "intent", "revoke-worker": "intent"}
    if args.pre_send_closure_authority != "stop" and args.pre_send_closure_proof != cause_cases[args.pre_send_closure_authority]:
        parser.error("--pre-send-closure-authority is available with its matching predecessor case")
    if args.pre_send_closure_binding is not None and args.pre_send_closure_proof != "fenced":
        parser.error("--pre-send-closure-binding requires --pre-send-closure-proof fenced")
    if args.pre_send_closure_proof:
        route = {"parked": "park_only", "claimed": "claim_proof", "reserved": "reservation_proof",
                 "intent": "dispatch_intent_ack_proof", "fenced": "send_fence_proof", "pending": "native_send_postcommit_proof"}
        setattr(args, route[args.pre_send_closure_proof], True)
        args.witnessed_before_send = args.pre_send_closure_proof != "pending"
    if args.witnessed_before_send and not any((args.park_only, args.claim_proof, args.reservation_proof,
                                              args.dispatch_intent_ack_proof, args.send_fence_proof)):
        parser.error("--witnessed-before-send requires a parked, claim, reservation, dispatch intent or send fence proof")
    ended_outcomes = {"healthy", "failed"} if args.ended_native_settlement == "revoked" else {"healthy"}
    if args.ended_native_settlement and (not args.native_terminal_settlement_proof or args.historical_terminal_settlement
                                         or args.terminal_settlement_outcome not in ended_outcomes):
        parser.error("--ended-native-settlement needs healthy terminal settlement, or a failed run for revocation")
    if args.historical_time_scoped_signer and not args.historical_terminal_settlement:
        parser.error("--historical-time-scoped-signer requires the historical terminal settlement proof")
    if args.historical_terminal_settlement and (not args.native_terminal_settlement_proof or args.terminal_settlement_outcome != "healthy"):
        parser.error("--historical-terminal-settlement requires the healthy terminal settlement proof")
    if args.terminal_settlement_ack is not None and (not args.native_terminal_settlement_proof or args.terminal_settlement_outcome != "healthy"):
        parser.error("--terminal-settlement-ack requires the healthy --native-terminal-settlement-proof arm")
    if (args.native_terminal_evidence_proof or args.native_terminal_settlement_proof) and args.prior_intake is None:
        mode = "--native-terminal-settlement-proof" if args.native_terminal_settlement_proof else "--native-terminal-evidence-proof"
        parser.error(f"{mode} needs --prior-intake from an earlier native order")
    prior_intake = args.prior_intake.read_bytes() if args.prior_intake is not None else None
    os.umask(0o077)
    binary = args.binary.resolve(strict=True)
    probe = load_probe("fabro-identity")
    approved = profile.load(FIXTURE_PROFILE)
    roles = profile.role_models(approved)
    original_config = probe.fabro_config

    def fixture_config(settings):
        return original_config({**settings, "profile": {"id": FIXTURE_PROFILE, "models": {
            "allowed": list(roles.values()), "default": roles["author"]}}})

    with tempfile.TemporaryDirectory(prefix="forge-private-native-fabro-", dir="/dev/shm") as temp, ExitStack() as stack:
        root = Path(temp)
        provider = stack.enter_context(socket.socket())
        provider.bind(("127.0.0.1", 0))
        port = provider.getsockname()[1]
        reservations = [stack.enter_context(socket.socket()) for _ in range(2)]
        for reservation in reservations:
            reservation.bind(("127.0.0.1", 0))
        fabro_ports = [reservation.getsockname()[1] for reservation in reservations]
        abi = restrict_fixture_tcp(fabro_ports)
        stack.enter_context(patch.object(probe, "fabro_config", fixture_config))
        stack.enter_context(patch.object(probe, "unused_port", side_effect=fabro_ports))
        reservations[0].close()
        primary = stack.enter_context(probe.instance(binary, root / "primary", port))
        reservations[1].close()
        peer = stack.enter_context(probe.instance(binary, root / "peer", port))
        captured = capture_instance(primary[0], primary[1], primary[3], binary, primary[5]["version"])
        variables = {"PATH": TOOL_PATH, "GIT_OPTIONAL_LOCKS": "0", "PYTHONPATH": str(REPO_ROOT / "factory/python"),
                     "FORGE_STATE_DIR": str(root), "FORGE_DATA_ROOT": str(root / "data"),
                     "FORGE_OPERATIONS_INTENT": str(root / "authority/operations.json"),
                     "FORGE_LRTX_GATEWAY_URL": f"http://127.0.0.1:{port}"}
        with patch.dict(os.environ, variables, clear=True):
            data = prepare_package(root, args.architecture.resolve(strict=True), args.archive.resolve(strict=True),
                                   args.plantuml.resolve(strict=True), port)
            if args.native_active_stage_projection_proof:
                result = rehearse_active_owner_stage(root, primary, peer, captured, data, provider)
            elif args.park_only:
                result = rehearse_parked_intake(root, primary, peer, captured, data,
                                                witnessed_before_send=args.witnessed_before_send,
                                                file_authority=args.pre_send_closure_authority)
            elif args.bound_journal:
                result = rehearse_bound_journal(root, primary, peer, binary, captured, data)
            elif args.worker_proof:
                result = rehearse_worker_proof(root, primary, peer, captured, data)
            elif args.claim_journal_proof:
                result = rehearse_claim_journal(root, primary, peer, captured, data)
            elif any((args.claim_proof, args.reservation_proof, args.dispatch_intent_proof, args.dispatch_intent_ack_proof,
                      args.send_fence_proof, args.cre_launch_boundary_proof, args.cre_launch_commit_loss_proof,
                      args.native_send_proof, args.native_send_loss_proof, args.native_send_postcommit_proof, args.native_send_clock_rollback_proof,
                      args.native_send_cli_timeout_proof, args.native_send_cli_nonzero_proof,
                      args.native_send_cli_spawn_proof, args.native_confirm_proof, args.native_adopt_proof,
                      args.native_terminal_evidence_proof, args.native_terminal_failure_proof, args.native_terminal_settlement_proof,
                      args.unadopted_terminal_proof, args.unadopted_settlement_proof, args.private_native_cancel_dialect,
                      args.private_native_cancel_proof, args.private_native_cancel_terminal_proof, stop_case)):
                unadopted_case = args.unadopted_terminal_proof or args.unadopted_settlement_proof
                terminal_proof = args.native_terminal_evidence_proof or args.native_terminal_failure_proof or args.native_terminal_settlement_proof
                settle_terminal = args.terminal_settlement_outcome if args.native_terminal_settlement_proof else None
                cre_mode = None
                if args.cre_launch_boundary_proof:
                    cre_mode = "first-handoff"
                elif args.cre_launch_commit_loss_proof:
                    cre_mode = "process-loss"
                send_mode = None
                if args.native_send_proof:
                    send_mode = "positive"
                elif stop_case and not pre_send_stop:
                    send_mode = "postcommit" if stop_case == "pending-empty" else "lost"
                elif args.private_native_cancel_dialect or args.private_native_cancel_proof or args.private_native_cancel_terminal_proof:
                    send_mode = "lost"
                elif unadopted_case:
                    send_mode = "postcommit" if unadopted_case == "pending-empty" else "lost"
                elif args.native_send_loss_proof or args.native_confirm_proof or args.native_adopt_proof or terminal_proof:
                    send_mode = "lost"
                elif args.native_send_postcommit_proof:
                    send_mode = "postcommit"
                elif args.native_send_clock_rollback_proof:
                    send_mode = "clock-rollback"
                elif args.native_send_cli_timeout_proof:
                    send_mode = "cli-timeout"
                elif args.native_send_cli_nonzero_proof:
                    send_mode = "cli-nonzero"
                elif args.native_send_cli_spawn_proof:
                    send_mode = "cli-spawn"
                intent_mode = None
                if args.dispatch_intent_proof:
                    intent_mode = "lost-response"
                elif args.dispatch_intent_ack_proof or args.send_fence_proof or cre_mode or send_mode:
                    intent_mode = "acknowledged"
                adopt = (args.native_adopt_proof or terminal_proof or args.private_native_cancel_proof == "adopted"
                         or args.private_native_cancel_terminal_proof in ("adopted", "adopted-controls", "commit-unknown")
                         or stop_case == "adopted-live")
                durable_cancel = args.private_native_cancel_proof or {"uncertain": "lost-response", "missing-result": "result-precommit",
                                                                     "controls": "unadopted", "adopted-controls": "adopted",
                                                                     "after-commit": "unadopted", "commit-unknown": "adopted"}.get(
                    args.private_native_cancel_terminal_proof, args.private_native_cancel_terminal_proof)
                if stop_case in ("v18", "cold-terminal"):
                    durable_cancel = "unadopted"
                result = rehearse_private_claim(root, primary, peer, captured, data,
                                                book_product=args.reservation_proof or intent_mode is not None,
                                                dispatch_intent=intent_mode, send_fence=args.send_fence_proof,
                                                cre_boundary=cre_mode, native_send=send_mode,
                                                native_confirm=args.native_confirm_proof or adopt or unadopted_case == "confirmation",
                                                native_adopt=adopt,
                                                native_terminal=terminal_proof,
                                                fail_intake=args.native_terminal_failure_proof or settle_terminal == "failed"
                                                or unadopted_case == "failure" or stop_case == "terminal-failure",
                                                prior_intake=prior_intake,
                                                provider=provider, settle_terminal=settle_terminal,
                                                settle_ack=args.terminal_settlement_ack or ("crash" if settle_terminal == "healthy" else "clean"),
                                                historical_terminal=args.historical_terminal_settlement,
                                                time_scoped_signer=args.historical_time_scoped_signer,
                                                ended_writer=args.ended_native_settlement,
                                                witnessed_before_send=args.witnessed_before_send,
                                                file_authority=args.pre_send_closure_authority,
                                                unadopted_reader=args.unadopted_terminal_proof,
                                                unadopted_settlement=args.unadopted_settlement_proof,
                                                unadopted_faults=args.unadopted_settlement_faults,
                                                unadopted_receipt=args.unadopted_settlement_receipt,
                                                cancel_dialect=args.private_native_cancel_dialect, durable_cancel=durable_cancel,
                                                cancel_terminal=args.private_native_cancel_terminal_proof,
                                                stop_case=stop_case if not pre_send_stop else None,
                                                project_stage_adoption=args.native_adopt_projection_proof,
                                                retain_stage_adoption=args.native_adopt_retention_proof)
            else:
                result = rehearse(root, primary, peer, binary, captured, data)
            if pre_send_stop:
                _, detail, _, intent, _, _, _ = data
                envelope = root / "operator-request.json"
                journal = root / "supervisor/incidents.sqlite3"
                result.update(rehearse_private_stop_cycle(root, detail, journal, envelope, intent, primary, peer, result, case=stop_case))
                result.update(replay_private_stop_offline(root, envelope, intent, result, primary))
            elif args.pre_send_closure_proof:
                result.update(rehearse_file_pre_send_closure(root, primary, peer, data, result,
                                                            failures=args.pre_send_closure_faults,
                                                            authority=args.pre_send_closure_authority,
                                                            binding_state=args.pre_send_closure_binding,
                                                            commit_fault=args.pre_send_closure_commit_fault,
                                                            hold=args.pre_send_closure_proof == "pending",
                                                            negative_controls=args.pre_send_closure_negative_proof))
        result["denied_provider_port"] = port
        result["allowed_fabro_tcp_ports"] = fabro_ports
        result["landlock_network_abi"] = abi
        with args.evidence.open("x", encoding="utf-8") as file:
            json.dump(result, file, sort_keys=True, indent=2)
            file.write("\n")


if __name__ == "__main__":
    main()
