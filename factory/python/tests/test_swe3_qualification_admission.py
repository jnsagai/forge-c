"""Replay a terminal qualification against a verified correction without altering a live order."""

import hashlib
import json
import runpy
import sqlite3
import time

from forge_factory.common import REPO_ROOT
from forge_factory.lrtx.swe3_tasks import save


def test_native_failure_only_gets_a_new_order_for_its_verified_prevention(tmp_path):
    tick = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["tick"]
    lane, dep, orders = tmp_path / "qualification/test", tmp_path / "deployer", tmp_path / "lrtx/state/workorders"
    worker = lane / "worker"
    wo = "WO-TEST-PILOT"
    old = {"work_order": wo, "source": "source-0000000000000000", "operations": ["A", "B"], "through": "handoff"}
    entry = "01-pilot.json"
    save(worker / "commands" / entry, old)
    save(worker / "done" / entry, {"work_order": wo, "exit": 0, "fabro_run_id": "native-pilot"})
    save(lane / "worker-status.json", {"state": "READY"})
    window = {"STOP": "test-window", "deadline": time.time() + 3600}
    save(dep / "WINDOW.json", window)
    save(dep / "state.json", {"window": window})
    rid = orders / wo / "workspace/.forge-run/fabro_run_id"
    rid.parent.mkdir(parents=True)
    rid.write_text("native-pilot")
    fb = worker / "fabro/storage/db/fabro.sqlite3"
    fb.parent.mkdir(parents=True)
    with sqlite3.connect(fb) as db:
        db.execute("CREATE TABLE runs (id TEXT, status TEXT)")
        db.execute("INSERT INTO runs VALUES ('native-pilot','failed')")
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_CORRECTION_REQUIRED"
    detail = orders / wo / "detailed-design"
    save(
        detail / "offline_gap.json",
        {
            "work_order": wo,
            "package_status": "BLOCKED",
            "step": "specification",
            "reason": "SWE3_TASK_REQUIRES_MAINTENANCE:spec-A:SWE3_USPEC_ACTOR",
        },
    )
    save(detail / "activity.json", {"task": "spec-A", "key": "trial"})
    visit = detail / "tasks/spec-A/trial.visit-3.json"
    save(visit, {"key": "trial", "attempt": 3, "result": "REVISE", "issues": ["OTHER"]})
    file = b"qualified component"
    manifest = (hashlib.sha256(file).hexdigest() + "  revision\n").encode()
    key = hashlib.sha256(manifest).hexdigest()[:16]
    source = "source-" + key
    (lane / source).mkdir()
    (lane / source / "revision").write_bytes(file)
    (lane / f"overlay-{key}.sha256").write_bytes(manifest)
    fix = {
        "previous": wo,
        "previous_source": old["source"],
        "work_order": "WO-RETRY",
        "source": source,
        "step": "specification",
        "tasks": ["spec-A", "spec-B"],
        "issue": "SWE3_USPEC_ACTOR",
        "terminal_prefix": "SWE3_TASK_REQUIRES_MAINTENANCE:spec-",
        "capa_id": "LCAPA-TEST",
        "fix_revision": "revision",
        "fabro_run_id": "native-pilot",
    }
    save(lane / "qualified-corrections" / (wo + ".json"), fix)
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_CORRECTION_REQUIRED"
    save(visit, {"key": "trial", "attempt": 3, "result": "REVISE", "issues": ["SWE3_USPEC_ACTOR"]})
    cre = orders.parent / "supervisor/incidents.sqlite3"
    cre.parent.mkdir()
    with sqlite3.connect(cre) as db:
        db.execute("CREATE TABLE cre_capa (capa_id TEXT,record TEXT)")
        db.execute("CREATE TABLE cre_capa_links (capa_id TEXT,kind TEXT,ref TEXT)")
        case = {"state": "TRIAGED", "root_cause_status": "HYPOTHESIS", "prevention_test_id": None}
        db.execute("INSERT INTO cre_capa VALUES (?,?)", ("LCAPA-TEST", json.dumps(case)))
        db.executemany(
            "INSERT INTO cre_capa_links VALUES ('LCAPA-TEST',?,?)",
            [("WORK_ORDER", wo), ("FIX_REVISION", "revision"), ("QUALIFIED_RUNTIME", source)],
        )
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_CORRECTION_REQUIRED"
    with sqlite3.connect(cre) as db:
        case.update(state="EFFECTIVENESS_OBSERVING", root_cause_status="VERIFIED", prevention_test_id="prevention:fixture")
        db.execute("UPDATE cre_capa SET record=?", (json.dumps(case),))
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_RETRY_QUEUED"
    new = json.loads((worker / "commands/02-verified-correction.json").read_bytes())
    assert new == {**old, "source": source, "previous": wo, "work_order": "WO-RETRY"}
    assert tick(lane, dep, "WO-MODULE") == "AWAITING_FABRO_ADMISSION"
