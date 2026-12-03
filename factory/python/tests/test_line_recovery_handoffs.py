"""A terminal run can still leave the line waiting for an actionable recovery."""
import json
import os
import sqlite3
import time
from types import SimpleNamespace

import pytest

from forge_factory.afo import line_progress, line_progress_supervisor, line_recovery_handoffs, line_watchdog
from test_line_progress_watchdog import insert_work, local


ORDER = "F014-SWE1-TIMM-20261114-L52AG"
WORK_ORDER = "WO-" + ORDER
REASON = "PHASE_VERDICT:NO:SWE.1:UNKNOWN:INSPECTOR_CHECK_RETRY_EXHAUSTED:SWE1-02"
KEY = "WORK|TIMM|SWE.1|FACTORY_DEFECT|INSPECTOR_CHECK_RETRY_EXHAUSTED"


@pytest.fixture
def recovery(tmp_path, monkeypatch):
    store, intent = local(tmp_path, monkeypatch)
    owner_root = tmp_path / "owner"
    owner = owner_root / "state/supervisor/incidents.sqlite3"
    owner.parent.mkdir(parents=True)
    (owner_root / "deployer").mkdir()
    (owner_root / "deployer/state.json").write_text(json.dumps({"live": {"commit": "b" * 40}}))
    with sqlite3.connect(owner) as db:
        db.executescript(
            "CREATE TABLE cre_capa(capa_id TEXT PRIMARY KEY,state TEXT);"
            "CREATE TABLE cre_capa_links(capa_id TEXT,kind TEXT,ref TEXT);"
        )
    monkeypatch.setenv("FORGE_WATCHDOG_CAPA_STORE", str(owner))
    monkeypatch.setattr("forge_factory.afo.queue.utc_now", lambda: "1970-01-01T00:02:00Z")
    insert_work(store, ORDER, "BLOCKED")
    with store.tx() as db:
        db.execute(
            "UPDATE afo_work_orders SET terminal_reason='UNKNOWN_NOT_RECOVERABLE_BY_AFO',envelope=? WHERE order_id=?",
            (json.dumps({"git_revision": "a" * 40}), ORDER),
        )
        store._event(db, "state_waiting_recovery", ORDER, payload={"reason": REASON})
        store._event(db, "state_blocked", ORDER, payload={"reason": "UNKNOWN_NOT_RECOVERABLE_BY_AFO"})
    return store, intent, owner


def test_typed_blocked_order_requests_triage_and_does_not_repeat_immediately(recovery, monkeypatch):
    store, intent, _ = recovery
    progress = line_progress.observe(intent, now=2000)
    assert progress["code"] == "LINE_RECOVERY_WAITING"
    assert progress["stalls"] == []
    assert [(x["work_order"], x["failure_key"], x["action"]) for x in progress["handoffs"]] == [
        (WORK_ORDER, KEY, "CRE_INTAKE"),
    ]
    monkeypatch.setattr("forge_factory.afo.host.preflight", lambda: {"ok": True})
    monkeypatch.setattr(line_progress, "observe", lambda *_a, **_kw: progress)
    monkeypatch.setattr(line_watchdog, "_request_unit", lambda unit: unit)
    assert line_watchdog.check_progress(intent.path, request=True)["supervisor_request"] == (
        line_watchdog.PROGRESS_SUPERVISOR_UNIT)

    calls = []
    monkeypatch.setattr(line_progress_supervisor.subprocess, "run",
                        lambda args, **_: calls.append(args) or SimpleNamespace(returncode=0))
    monkeypatch.setattr(line_progress_supervisor.alerts, "deliver", lambda *_a, **_kw: None)
    out = line_progress_supervisor.handle(store, intent, progress, now=2000)
    assert out["handoffs"][0]["handoff"]["code"] == "HANDOFF_SUBMITTED"
    line_progress_supervisor.handle(store, intent, progress, now=2020)
    assert calls == [["systemctl", "--user", "start", "--no-block", "forge-cre-observer.service"]]


@pytest.mark.parametrize(("state", "action"), [
    ("TRIAGED", "MAINTENANCE"), ("REOPENED", "MAINTENANCE"),
    ("REPRODUCER_PENDING", "VERIFY_CAPA"), ("FIX_CANDIDATE", "DEPLOY_FIX"),
    ("UNRESOLVED", None), ("EFFECTIVENESS_OBSERVING", "VERIFY_CAPA"),
])
def test_wait_advances_with_the_current_capa_state(recovery, monkeypatch, state, action):
    _, intent, owner = recovery
    with sqlite3.connect(owner) as db:
        db.execute("INSERT INTO cre_capa VALUES ('CAPA-999',?)", (state,))
        db.execute("INSERT INTO cre_capa_links VALUES ('CAPA-999','FAILURE_KEY',?)", (KEY,))
        db.execute("INSERT INTO cre_capa_links VALUES ('CAPA-999','WORK_ORDER',?)", (WORK_ORDER,))
    monkeypatch.setattr("forge_factory.afo.line_verified_causes.FactoryRetryGate._qualified",
                        lambda *_: False)
    assert line_progress.observe(intent, now=2000)["handoffs"][0]["action"] == action
    if state == "EFFECTIVENESS_OBSERVING":
        monkeypatch.setattr("forge_factory.afo.line_verified_causes.FactoryRetryGate._qualified",
                            lambda *_: True)
        assert line_progress.observe(intent, now=2000)["handoffs"] == []


def test_active_work_maintenance_window_and_changed_intent_fence_effects(recovery, monkeypatch):
    store, intent, owner = recovery
    epoch = intent.read()["epoch"]
    monkeypatch.setattr(line_progress_supervisor.subprocess, "run",
                        lambda *_a, **_kw: pytest.fail("A fenced handoff attempted a service start."))
    window = owner.parents[2] / "deployer/WINDOW.json"
    window.touch()
    assert line_progress_supervisor._request_handoff(store, intent, epoch, "MAINTENANCE")["code"] == "OWNER_LINE_BUSY"
    window.unlink()
    insert_work(store, "another", "RUNNING")
    assert line_progress_supervisor._request_handoff(store, intent, epoch, "DEPLOY_FIX")["code"] == "OWNER_LINE_BUSY"
    intent.set("PAUSED", actor="fixture", reason="pause")
    assert line_progress_supervisor._request_handoff(store, intent, epoch, "CRE_INTAKE")["code"] == "OPERATIONS_START_FENCED"
    assert line_progress.observe(intent, now=2000)["code"] == "LINE_PROGRESS_SUSPENDED"


@pytest.mark.parametrize("filename", ["WINDOW.json", "FAILED_LATCHED.json", "deploy.lock"])
def test_managed_stop_fences_queue_writes(recovery, monkeypatch, filename):
    store, intent, owner = recovery
    lock_dir = owner.parents[2] / "deployer"
    (lock_dir / filename).write_text(json.dumps({"id": "window-1", "deadline": 3000}))
    progress = line_progress.observe(intent, now=2000)
    monkeypatch.setattr(line_progress_supervisor, "observe", lambda *_a, **_kw: progress)
    monkeypatch.setattr(line_progress_supervisor, "Store",
                        lambda *_a, **_kw: pytest.fail("A frozen ledger was opened for writes."))
    assert line_progress_supervisor.supervise(intent, idle_seconds=600, active_seconds=1800) == {
        "code": "OWNER_LEDGER_WRITE_FENCED",
    }
    with store.tx() as db:
        assert db.execute("SELECT COUNT(*) FROM afo_dependency_waits").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM afo_notifications").fetchone()[0] == 0
    assert (lock_dir / "deploy.lock").exists() == (filename == "deploy.lock")


def test_production_supervisor_rechecks_then_passes_its_owner_lock(recovery, monkeypatch):
    store, intent, owner = recovery
    lock = owner.parents[2] / "deployer/deploy.lock"
    insert_work(store, ORDER[:-1] + "H", "QUEUED")
    observed = []
    calls = []

    def observe(target, **kw):
        observed.append(lock.is_file())
        return line_progress.observe(target, now=2000, **kw)

    def run(args, **kw):
        assert lock.read_text() == str(os.getpid())
        calls.append(args[-1])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(line_progress_supervisor, "observe", observe)
    monkeypatch.setattr(line_progress_supervisor.subprocess, "run", run)
    monkeypatch.setattr(line_progress_supervisor.alerts, "deliver", lambda *_a, **_kw: None)
    assert line_progress_supervisor.supervise(intent, idle_seconds=600, active_seconds=1800)["code"] == (
        "OWNER_CONTROL_CHECK_PENDING"
    )
    assert observed == [False, True]
    assert calls == ["forge-owner-autodeploy.service"]
    assert not lock.exists()


def test_superseded_orders_and_untypeable_failures_cannot_dispatch_maintenance(recovery):
    store, intent, _ = recovery
    assert line_recovery_handoffs.factory_failure_key(WORK_ORDER, "PHASE_VERDICT:NO:SWE.1:UNKNOWN:UNCLASSIFIED") is None
    assert line_recovery_handoffs.factory_failure_key(WORK_ORDER, REASON.replace("UNKNOWN", "PRODUCT")) is None
    assert line_recovery_handoffs.factory_failure_key(WORK_ORDER, REASON.replace("SWE.1", "SWE.2")) is None
    assert line_progress.observe(intent, now=700)["handoffs"] == []
    insert_work(store, ORDER[:-1] + "H", "QUEUED", due=4000)
    assert line_progress.observe(intent, now=2000)["handoffs"] == []


def test_verdict_ledger_updates_count_as_active_work(tmp_path, monkeypatch):
    store, intent = local(tmp_path, monkeypatch)
    insert_work(store, "active", "RUNNING")
    path = store.path.parents[1] / "workorders/WO-active/workspace/.forge-run/lrtx/SWE.1/phase1/verdicts.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("{}\n")
    os.utime(path, (1800, 1800))
    assert line_progress.observe(intent, now=2300)["code"] == "LINE_PROGRESSING"


def test_stalled_admission_requests_the_owner_control_check(recovery, monkeypatch):
    store, intent, _ = recovery
    insert_work(store, ORDER[:-1] + "H", "QUEUED")
    progress = line_progress.observe(intent, now=2000)
    calls = []
    monkeypatch.setattr(line_progress_supervisor.subprocess, "run",
                        lambda args, **_: calls.append(args) or SimpleNamespace(returncode=0))
    monkeypatch.setattr(line_progress_supervisor.alerts, "deliver", lambda *_a, **_kw: None)
    assert line_progress_supervisor.handle(store, intent, progress, now=2000)["code"] == "OWNER_CONTROL_CHECK_PENDING"
    assert calls == [["systemctl", "--user", "start", "--no-block", "forge-owner-autodeploy.service"]]


def test_maintenance_receipts_distinguish_running_ready_and_exhausted(recovery):
    _, _, owner = recovery
    deploy = owner.parents[2] / "deployer"
    path = deploy / "maintenance-attempts.json"
    current = time.strftime("%Y%m%d%H%M", time.gmtime())
    row = {"action": "MAINTENANCE", "capa_id": "CAPA-999", "work_order": WORK_ORDER}
    old_attempt = {"work_order": "WO-F014-SWE1-TIMM-20261114-L52A", "started": current, "ended": current,
                   "result": {"outcome": "NO_SUBMISSION"}}
    active = {"work_order": WORK_ORDER, "started": current}
    path.write_text(json.dumps({"defect:CAPA-999": old_attempt, "defect:CAPA-999#2": active}))
    assert line_progress_supervisor._maintenance_handoff(row)["code"] == "CAPA_MAINTENANCE_RUNNING"
    ready = {**active, "ended": current, "result": {"outcome": "ELIGIBLE_FOR_OFFLINE_REVIEW", "proposal_id": "new"}}
    path.write_text(json.dumps({"defect:CAPA-999": old_attempt, "defect:CAPA-999#2": ready}))
    assert line_progress_supervisor._maintenance_handoff(row)["action"] == "DEPLOY_FIX"
    refused = {**ready, "result": {"outcome": "NO_SUBMISSION"}}
    path.write_text(json.dumps({"defect:CAPA-999#2": refused, "defect:CAPA-999#3": refused}))
    assert line_progress_supervisor._maintenance_handoff(row)["code"] == "CAPA_MAINTENANCE_ATTEMPTS_EXHAUSTED"


def test_expired_window_requests_existing_restore_check(recovery, monkeypatch):
    _, intent, owner = recovery
    window = owner.parents[2] / "deployer/WINDOW.json"
    window.write_text(json.dumps({"id": "window-1", "deadline": 1000}))
    report = line_progress.observe(intent, now=2000)
    assert any(h["action"] == "CHECK_WINDOW_RESTORE" for h in report["handoffs"])
    units = []
    with monkeypatch.context() as patch:
        patch.setattr("forge_factory.afo.host.preflight", lambda: {"ok": True})
        patch.setattr(line_progress, "observe", lambda *_a, **_kw: report)
        patch.setattr(line_watchdog, "_request_unit", lambda unit: units.append(unit) or "SUBMITTED")
        assert line_watchdog.check_progress(intent.path, request=True)["owner_restore_request"] == "SUBMITTED"
    assert units == ["forge-owner-autodeploy.service"]
    report = line_progress.observe(intent, now=900)
    assert not any(h["state"] == "WINDOW" for h in report["handoffs"])
