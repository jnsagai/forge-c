"""Exercise the existing AFO outbox and a lost acknowledgment in a disposable local marker fixture."""

import argparse
import hashlib
import importlib.util
import json
import multiprocessing
import os
import socket
import subprocess
import tempfile
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml

from forge_factory.afo import authority, authz, dispatch, policy, product_job
from forge_factory.afo.durable import Refused
from forge_factory.afo.execution_lifecycle import Executions
from forge_factory.afo.mission_ledger import MissionLedger
from forge_factory.afo.operations import Intent
from forge_factory.afo.queue import Store
from forge_factory.common import canonical_json, sha256_bytes
from forge_factory.fabro.private_observation import ExpectedRun, capture_instance, observe_run
from forge_factory.reliability.policy import load as load_cre_policy
from forge_factory.reliability.recovery import SideEffectJournal
from forge_factory.reliability.store import CREStore


def load_cli_probe():
    path = Path(__file__).with_name("probe-private-fabro-cli.py")
    spec = importlib.util.spec_from_file_location("fabro_cli_fixture", path)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    return fixture


def signed_policy(folder, source_digest):
    folder.mkdir(mode=0o700)
    key = folder.parent / "fixture-owner-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    signers = folder / "allowed-signers"
    signers.write_bytes(b"probe-owner " + key.with_suffix(".pub").read_bytes())
    mode = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    ref = "AUTH-PRIVATE-MARKER"
    mode.update(mode="PILOT", authorization_ref=ref)
    mode["budgets"]["max_model_tokens_per_order"] = 1
    policy_path = folder / "afo.yaml"
    policy_path.write_text(yaml.safe_dump(mode))
    now = datetime.now(UTC)
    expiry = now + timedelta(minutes=5)
    grant = {"schema_version": "1.0", "authorization_id": ref, "approver": "probe-owner",
             "approval_evidence_ref": "fixture:private-marker-no-provider", "issued_utc": (now - timedelta(seconds=1)).isoformat(),
             "expires_utc": expiry.isoformat(), "policy_sha256": sha256_bytes(canonical_json(mode)), "mode": "PILOT",
             "allowed_actions": ["submit_workorder", "launch_workorder"],
             "scope": {"order_ids": ["PRIVATE-MARKER"], "driver_classes": ["FABRO_MARKER"], "models": ["fixture-only"]},
             "signature_ref": f"{ref}.sig", "signed_runbook_ref": f"private-marker:{source_digest}"}
    grant_path = folder / f"{ref}.json"
    grant_path.write_bytes(canonical_json(grant))
    authz.sign(grant_path, key)
    return policy_path, signers, grant, expiry


def admit_marker(root, store, body, grant, expiry):
    intake = root / "intake"
    intake.mkdir(mode=0o700)
    launch_manifest = intake / "launch.json"
    launch_manifest.write_bytes(canonical_json(body))
    manifest_sha = sha256_bytes(launch_manifest.read_bytes())
    assert grant["signed_runbook_ref"] == f"private-marker:{manifest_sha}"
    envelope = {"schema_version": "1.0", "request_id": "PRIVATE-MARKER", "tenant_scope": "model-free-probe",
                "manifest_sha256": manifest_sha, "input_manifest_ref": "launch.json", "approved_by": "probe-owner",
                "authorization_ref": grant["authorization_id"], "driver_class": "FABRO_MARKER", "target": "local-marker",
                "safety_scope": "DISPOSABLE_NO_PRODUCT", "model_profile": "fixture-only", "priority": "NORMAL",
                "submitted_utc": datetime.now(UTC).isoformat()}

    def approve(env):
        decision = authority.decide("submit_workorder", {"order_id": env["request_id"],
                                    "driver_class": env["driver_class"], "model": env["model_profile"]})
        return decision.allow, decision.code

    oid, made = store.submit(envelope, repo=intake, max_queued=1, approve=approve)
    assert made
    mission_limits = {"max_attempts": 1, "max_jobs": 0, "max_requests": 0, "max_tokens": 1,
                      "max_tools": 0, "max_corrections": 0, "deadline": expiry.timestamp() - 15}
    ledger = MissionLedger(store)
    ledger.register("private-marker", "private-marker", mission_limits, grant["authorization_id"],
                    authorize=lambda ref, proposed: ref == grant["authorization_id"] and proposed == mission_limits)
    ledger.link("private-marker", oid)
    epoch = store.acquire_lease("scheduler", "private-marker", 90)
    aid = store.admit(oid, epoch=epoch, scope="scheduler", policy_sha256=grant["policy_sha256"],
                      authorization_id=grant["authorization_id"], max_concurrent=1)
    return oid, aid, launch_manifest, manifest_sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    binary = args.binary.resolve(strict=True)
    cli = load_cli_probe()
    probe = cli.load_probe()
    with tempfile.TemporaryDirectory(prefix="forge-private-afo-ack-", dir="/dev/shm") as temp, ExitStack() as stack:
        root = Path(temp)
        provider = stack.enter_context(socket.socket())
        provider.bind(("127.0.0.1", 0))
        provider.listen()
        provider.setblocking(False)
        port = provider.getsockname()[1]
        primary = stack.enter_context(probe.instance(binary, root / "primary", port))
        peer = stack.enter_context(probe.instance(binary, root / "peer", port))
        primary[3].chmod(0o700)
        instance = capture_instance(primary[0], primary[1], primary[3], binary, primary[5]["version"])
        home = cli.configure_cli(root, primary, peer)
        work_order = "PRIVATE-ACK-PROBE"
        state = root / "state"
        work = state / "workorders" / work_order / "workspace"
        body = {"fixture": "model-free-cli-marker", "work_order": work_order,
                "graph_sha256": hashlib.sha256(probe.GRAPH.encode()).hexdigest(), "model_profile": "fixture-only"}
        auth_root = root / "authority"
        policy_path, signers, grant, expiry = signed_policy(auth_root, sha256_bytes(canonical_json(body)))
        operations = auth_root / "operations.json"
        variables = {"PATH": "/usr/bin:/bin", "FORGE_STATE_DIR": str(state), "FORGE_DATA_ROOT": str(state),
                     "FORGE_AFO_POLICY": str(policy_path), "FORGE_OPERATIONS_INTENT": str(operations)}
        with (patch.dict(os.environ, variables, clear=True), patch.object(authz, "AUTH_DIR", auth_root),
              patch.object(authz, "ALLOWED_SIGNERS", signers)):
            intent = Intent(operations).set("RUNNING", actor="probe-owner", reason="disposable marker", initialize=True)
            toml = cli.prepare_workspace(work, root / "run-config-hook.log", probe)
            store = Store(state / "conductor/conductor.sqlite3")
            oid, aid, launch_manifest, manifest_sha = admit_marker(root, store, body, grant, expiry)
            journal_path = state / "supervisor/incidents.sqlite3"
            journal = SideEffectJournal(CREStore(journal_path), load_cre_policy())
            effect_key = f"workorder_launch:{aid}"

            def discarded_ack(manifest, name, labels):
                assert name == work_order and labels["afo_attempt"] == aid
                assert manifest["operations_epoch"] == intent["epoch"]
                product_job.install(work, manifest["durable_binding"])

                def effect(_key):
                    cli.invoke_cli(binary, home, primary, peer, work, {"forge": name, **labels}, root / "cli.stderr")
                    os._exit(73)

                return journal.perform(effect_key, "workorder_launch", "NON_REPLAYABLE", effect)

            def load_manifest(order, payload):
                assert order["manifest_sha256"] == manifest_sha and payload["operations_epoch"] == intent["epoch"]
                raw = launch_manifest.read_bytes()
                assert sha256_bytes(raw) == manifest_sha
                return json.loads(raw)

            def launch_in_child():
                result = dispatch.dispatch_pending(Store(store.path, must_exist=True), discarded_ack,
                    manifest_loader=load_manifest, name_for=lambda order, attempt: work_order)
                raise RuntimeError(f"Fixture did not cross the acknowledged CLI boundary: {result}")

            controller = multiprocessing.get_context("fork").Process(target=launch_in_child)
            controller.start()
            controller.join(25)
            if controller.is_alive():
                controller.kill()
                controller.join(5)
                raise TimeoutError("Disposable controller did not reach the crash boundary")
            assert controller.exitcode == 73, controller.exitcode

            restored = Store(store.path, must_exist=True)
            journal = SideEffectJournal(CREStore(journal_path), load_cre_policy())
            effect_decision, replay_class, last = journal.decide(effect_key, "workorder_launch", "NON_REPLAYABLE")
            assert (effect_decision, replay_class, last["status"]) == ("REQUIRES_OFFLINE_ATTENTION", "NON_REPLAYABLE", "PENDING")
            assert restored.commands()[0]["state"] == "IN_FLIGHT"
            assert dispatch.dispatch_pending(restored, discarded_ack) == []
            before = restored.attempts(oid)[0]
            assert before["state"] == "DISPATCH_PENDING" and before["record"]["fabro_run_id"] is None
            native_binding = json.loads((work / ".forge-run/durable-binding.json").read_bytes())
            job_id, nonce = native_binding["job_id"], native_binding["nonce"]
            expected = ExpectedRun(work_order, aid, job_id, nonce, str(work), body["graph_sha256"])
            uncertain, = dispatch.reconcile_inflight(restored, lambda: None)
            assert uncertain["action"] == "unknown_fabro_unreachable"
            assert restored.commands()[0]["state"] == "UNKNOWN"
            assert Executions(restored).get(job_id)["resource_lease"] == "HELD"
            assert dispatch.dispatch_pending(restored, discarded_ack) == []

            def observe():
                try:
                    return observe_run(instance, expected, token=primary[2])
                except Refused as exc:
                    if exc.code not in {"PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE", "PRIVATE_FABRO_INVENTORY_STALE"}:
                        raise
                    return None  # Two inventory passes can disagree during the quick marker transition.

            observed = probe.wait_for(observe, primary[0])
            # Only the read-only, scoped original-instance observation feeds the existing adoption seam.
            view = lambda: [{"id": observed.run_id, "labels": dict(observed.labels)}]
            adoption, = dispatch.reconcile_inflight(restored, view)
            assert adoption["action"] == "adopted" and adoption["fabro_run_id"] == observed.run_id
            after = restored.attempts(oid)[0]
            assert after["record"]["fabro_run_id"] == observed.run_id and restored.commands()[0]["state"] == "ACKED"
            assert Executions(restored).get(job_id)["native_run_ids"] == [observed.run_id]
            assert dispatch.reconcile_inflight(restored, view) == []

            def terminal():
                row = primary[4].get_run(observed.run_id)
                return row if row["lifecycle"]["status"]["kind"] in {"succeeded", "failed", "dead"} else None

            result = probe.wait_for(terminal, primary[0])
            assert result["lifecycle"]["status"]["kind"] == "succeeded"
            assert not any(result["usage"]["tokens"].values())
            try:
                connection, _ = provider.accept()
            except BlockingIOError:
                pass
            else:
                connection.close()
                raise RuntimeError("Private AFO marker contacted the denied provider")
            own, other = primary[4].run_inventory(), peer[4].run_inventory()
            assert own.fresh() and other.fresh() and len(own.rows) == 1 and not other.rows
            terminal_observation = observe_run(instance, expected, token=primary[2], returned_id=observed.run_id)
            assert terminal_observation.native_state == "succeeded"
            closure = Executions(restored).reconcile(job_id, primary[4])
            assert closure["resource_lease"] == "RELEASED" and closure["execution_liveness"] == "QUIESCENT"
            with args.evidence.open("x", encoding="utf-8") as out:
                json.dump({"schema": "forge-c/private-afo-lost-ack-probe/1", "scope": "synthetic model-free marker",
                           "controller_exit": controller.exitcode, "order": oid, "attempt": aid, "job": job_id,
                           "native_run": observed.run_id, "attempt_before": before["state"], "attempt_after": after["state"],
                           "unreachable_observation": uncertain["action"], "lease_held_while_unknown": True,
                           "cre_journal_status_after_crash": last["status"], "cre_journal_replay_decision": effect_decision,
                           "command_after": "ACKED", "original_native_runs": len(own.rows), "peer_native_runs": len(other.rows),
                           "provider_connections": 0, "terminal_state": "succeeded", "tokens": result["usage"]["tokens"],
                           "resource_lease_after_terminal_and_quiescence": closure["resource_lease"],
                           "launch_manifest_sha256": manifest_sha, "workflow_toml_sha256": sha256_bytes(toml.encode()),
                           "source_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()},
                          out, sort_keys=True, indent=2)
                out.write("\n")


if __name__ == "__main__":
    main()
