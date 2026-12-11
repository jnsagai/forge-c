import json
import runpy
import sqlite3

import pytest
from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import swe3_tasks as tasks


def test_native_stage_continues_only_after_fresh_validated_work_and_reuses_it_on_reentry(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detail", None
    runner.roles, runner.intake = {"inspector": "local"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {**kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2}})
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    calls = []

    def answer(packet, **kw):
        calls.append(packet["task"])
        return {"errors": [], "doc": {"status": "FINDING"}}

    def inspect(name):
        return runner.perform("inspector", name, "Inspect a frozen item.", [], tasks.obj(status=tasks.TEXT), lambda _: [])

    monkeypatch.setattr(tasks.structured, "call", answer)
    with tasks.native_batch(0):
        first = inspect("item-first")
        with pytest.raises(tasks.ContinueStage) as signal:
            inspect("item-second")
    assert str(signal.value) == first["receipt_sha256"]
    with tasks.native_batch(0):
        assert inspect("item-first") == first
        assert inspect("item-second")["answer"]["status"] == "FINDING"
    assert calls == ["item-first", "item-second"]


def test_external_gap_binds_both_native_events_and_preserves_partial_counts(tmp_path):
    control = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))
    prior = tmp_path / "WO-TEST"
    root = prior / "detailed-design"
    tasks.save(root / "order.json", {"work_order": prior.name, "input_receipt": "sealed"})
    tasks.save(root / "status.json", {"work_order": prior.name, "state": "RUNNING", "stage": "independent_review", "completed": 2})
    timed = {"run_id": "R", "id": "timeout", "node_id": "independent_review", "actor": {"system_kind": "watchdog"}, "properties": {"idle_seconds": 10}}
    failed = {"run_id": "R", "ts": "2026-01-01T00:00:00Z", "properties": {"failure": {"detail": {"message": 'stall watchdog: node "independent_review" had no activity for 10s'}}}}
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE run_events (run_id TEXT,seq INTEGER,event_name TEXT,event_json TEXT)")
        db.execute("INSERT INTO run_events VALUES ('R',1,'watchdog.timeout',?)", (json.dumps(timed),))
        assert control["native_watchdog"](db, "R") is None
        db.execute("INSERT INTO run_events VALUES ('R',2,'run.failed',?)", (json.dumps(failed),))
        fault = control["native_watchdog"](db, "R")
    for _ in range(2):
        control["record_native_gap"](prior, fault)
    assert tasks.read(root / "status.json")["completed"] == 2 and tasks.read(root / "status.json")["state"] == "BLOCKED"
    gap = tasks.read(root / "offline_gap.json")
    change = {"native_event": fault, "step": "independent_review", "fabro_run_id": "R", "issue": "SWE3_NATIVE_WATCHDOG"}
    assert control["matches_failure"](root, change, gap["reason"], fault)
    assert not control["matches_failure"](root, change, gap["reason"], {**fault, "id": "other-run"})
