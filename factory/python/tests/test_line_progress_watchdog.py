import json
import os
from pathlib import Path
from types import SimpleNamespace

from forge_factory.afo import line_watchdog, line_progress
from forge_factory.afo import line_progress_supervisor as supervisor
from forge_factory.afo import owner_progress_restore as restore_owner
from forge_factory.afo.durable import digest
from forge_factory.afo.operations import Intent
from forge_factory.afo.queue import Store
from forge_factory.lrtx import provider_process, stack

from test_afo_m4_recovery import order  # noqa: F401
from test_da014_protocol import protocol  # noqa: F401
from test_da014_provider_process import provider
from test_da014_provider_recovery import dispatched


def local(tmp_path, monkeypatch):
    root = tmp_path / "line"
    root.mkdir(exist_ok=True, mode=0o700)
    monkeypatch.setenv("FORGE_STATE_DIR", str(root / "state"))
    intent = Intent(root / "intent.json")
    intent.set("RUNNING", actor="fixture", reason="start", initialize=True)
    store = Store(root / "state/supervisor/line-queue.sqlite3")
    return store, intent


def insert_work(store, oid, state, *, due=0):
    with store.tx() as c:
        c.execute(
            "INSERT INTO afo_work_orders(order_id,tenant_scope,request_id,manifest_sha256,input_manifest_ref,"
            "envelope,priority,state,created_utc,created_epoch,not_before_epoch)"
            " VALUES (?,'line-local',?,'ref','ref','{}','NORMAL',?,'2026-11-14T00:00:00Z',100,?)",
            (oid, "WO-" + oid, state, due),
        )


def test_watchdog_tracks_actual_activity_and_respects_pipeline_wait(tmp_path, monkeypatch):
    store, intent = local(tmp_path, monkeypatch)
    assert line_progress.observe(intent, now=2000)["code"] == "LINE_IDLE"
    insert_work(store, "due", "QUEUED")
    insert_work(store, "later", "WAITING_RECOVERY", due=2900)
    insert_work(store, "external", "WAITING_EXTERNAL_CHANGE")
    assert [r["order_id"] for r in line_progress.observe(intent, now=2000)["stalls"]] == ["due"]
    insert_work(store, "running", "RUNNING")
    marker = store.path.parents[1] / "workorders/WO-running/workspace/.forge-run/gates/gate-log.jsonl"
    marker.parent.mkdir(parents=True)
    marker.touch()
    os.utime(marker, (1990, 1990))
    assert line_progress.observe(intent, now=2000)["code"] == "LINE_PROGRESSING"
    assert {r["order_id"] for r in line_progress.observe(intent, now=5000)["stalls"]} == {"due", "running", "later"}


def test_heartbeat_can_be_healthy_while_watchdog_requests_supervisor(tmp_path, monkeypatch):
    store, intent = local(tmp_path, monkeypatch)
    insert_work(store, "tim", "WAITING_RECOVERY")
    monkeypatch.setattr("forge_factory.afo.host.preflight", lambda: {"ok": True})
    launches = []
    monkeypatch.setattr(line_watchdog.subprocess, "run",
                        lambda args, **_: launches.append(args) or SimpleNamespace(returncode=0))
    assert line_watchdog.check_progress(intent.path, request=True)["supervisor_request"] == "SUBMITTED"
    assert launches == [["systemctl", "--user", "start", "--no-block", line_watchdog.PROGRESS_SUPERVISOR_UNIT]]
    intent.set("PAUSED", actor="fixture", reason="pause")
    result = line_watchdog.check_progress(intent.path, request=True)
    assert result["code"] == "LINE_PROGRESS_SUSPENDED"
    assert len(launches) == 1


def test_validated_retry_plan_counts_as_progress(tmp_path, monkeypatch):
    store, intent = local(tmp_path, monkeypatch)
    insert_work(store, "tim", "WAITING_RECOVERY")
    assert line_progress.observe(intent, now=2000)["code"] == "LINE_PROGRESS_STALLED"
    monkeypatch.setattr("forge_factory.afo.queue.utc_now", lambda: "1970-01-01T00:33:10Z")
    with store.tx() as c:
        store._event(c, "plan_validated", "tim")
    assert line_progress.observe(intent, now=2000)["code"] == "LINE_PROGRESSING"


def test_watchdog_requests_owner_restart_after_verified_retirement(tmp_path, monkeypatch):
    store, intent = local(tmp_path, monkeypatch)
    root = store.path.parents[2]
    record = root / "run/services.json"
    record.parent.mkdir()
    instance = {"profile": "fixture", "profile_sha256": "c" * 64}
    record.write_text(json.dumps({"serving_instance": instance}))
    identity = digest(instance)
    proof = {"instance_sha256": identity, "kind": "PROVIDER_PRIVATE_PID_NAMESPACE_ENDED"}
    monkeypatch.setattr(provider_process, "quiet", lambda _: proof)
    monkeypatch.setattr(stack, "serving_instance", lambda _: instance)
    assert restore_owner.retired_provider(root) is None
    with store.tx() as c:
        c.execute("INSERT INTO afo_execution_evidence VALUES (?,?,?,?)",
                  ("finished", "PROVIDER_QUIESCENCE:" + identity, json.dumps(proof), digest(proof)))
        c.execute("INSERT INTO afo_execution_liveness VALUES (?,?,?,?)",
                  ("execution", "finished", "mission",
                   json.dumps({"resource_lease": "RELEASED", "execution_liveness": "QUIESCENT"})))
    assert restore_owner.retired_provider(root) == identity
    monkeypatch.setenv("FORGE_LINE_PROGRESS_OWNER_RESTORE", "1")
    monkeypatch.setattr("forge_factory.afo.host.preflight", lambda: {"ok": True})
    calls = []
    monkeypatch.setattr(line_watchdog, "_request_unit", lambda unit: calls.append(unit) or "SUBMITTED")
    status = line_watchdog.check_progress(intent.path, request=True)
    assert not status["stalls"] and status["provider_restore"]["supervisor_request"] == "SUBMITTED"
    assert calls == [line_watchdog.PROVIDER_RESTORE_UNIT]


def test_owner_restart_delegates_only_after_proof_and_quiet_line(tmp_path, monkeypatch):
    store, intent = local(tmp_path, monkeypatch)
    root = store.path.parents[2]
    attempts = []
    live = {"commit": "new", "pid": 42, "inv": "one", "ref": "original", "guard": "guard"}
    line = {"paused": "0", "busy": True}
    deploy = {k: tmp_path / k for k in ("LOCK", "LATCH", "WINDOW")}
    deploy.update(load_state=lambda: {"live": live}, line=lambda: line, busy=lambda ln: ln["busy"],
                  owner_intent_mode=lambda: "RUNNING", observer_active=lambda: True, live_identity=lambda _: live,
                  recover=lambda state: attempts.append(state) or "RECOVERED")
    assert restore_owner.restore(deploy, store, intent, root, observe=lambda _: None)["code"] == "NO_PROVIDER_RESTORE_PENDING"
    args = (deploy, store, intent, root)
    assert restore_owner.restore(*args, observe=lambda _: "proof")["code"] == "PROVIDER_RESTORE_WAITING_FOR_QUIET_LINE"
    line["busy"] = False
    sightings = iter(("proof", "different"))
    assert restore_owner.restore(*args, observe=lambda _: next(sightings))["code"] == "PROVIDER_RESTORE_SCOPE_CHANGED"
    assert not attempts
    assert restore_owner.restore(*args, observe=lambda _: "proof")["result"] == "RECOVERED"
    assert len(attempts) == 1


def test_verified_native_and_provider_are_both_required_for_recovery(protocol, tmp_path, monkeypatch):
    p = protocol
    _, intent = local(tmp_path, monkeypatch)
    root = p.store.path.resolve().parents[2]
    monkeypatch.setenv("FORGE_OPERATIONS_PROFILE", "fixture")
    with provider(tmp_path, "serving") as instance, provider(tmp_path, "unrelated") as unrelated:
        instance = {**instance, "root": str(root)}
        ex = dispatched(p, instance)
        job = p.ctx.job_id
        args = (p.store, intent, 1, job, "lost-reply")
        assert supervisor._recover_terminal(*args)["code"] == "NATIVE_TERMINAL_UNPROVEN"
        terminal = SimpleNamespace(get_run=lambda _: {"lifecycle": {"status": {"kind": "FAILED"}}})
        assert ex.reconcile(job, terminal)["resource_lease"] == "HELD"
        monkeypatch.setattr(stack, "stack_lock", lambda _root: intent.__class__(intent.path.with_name("stack.json")).lock())
        monkeypatch.setattr(supervisor, "operational_authorized", lambda _: False)
        assert supervisor._recover_terminal(*args)["code"] == "PROVIDER_RETIREMENT_NOT_PREAUTHORIZED"
        monkeypatch.setattr(supervisor, "operational_authorized", lambda _: True)
        monkeypatch.setattr(stack, "settings", lambda _: {"root": Path(root)})
        monkeypatch.setattr(stack, "serving_instance", lambda _: unrelated)
        assert supervisor._recover_terminal(*args)["code"] == "LIVE_PROVIDER_INSTANCE_CHANGED"
        monkeypatch.setattr(stack, "serving_instance", lambda _: instance)
        before = p.ledger.snapshot("mission-test")
        assert supervisor._recover_terminal(*args)["code"] == "LINE_CAPACITY_RESTORED"
        assert supervisor._recover_terminal(*args)["code"] == "STALL_OWNERSHIP_CHANGED"
        assert provider_process.quiet(instance) and not provider_process.quiet(unrelated)
        assert ex.get(job)["resource_lease"] == "RELEASED"
        assert p.ledger.snapshot("mission-test")["charged_tokens"] == before["charged_tokens"]
