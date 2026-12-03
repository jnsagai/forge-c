"""Owner 2026-11-09: "I dont understand why Supervisor Station is still showing L42D" - the floor shows an issue
RECOVERING only while its later order was launched and is active (same rule as line_conductor a6f0cd5a)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from forge_factory.lrtx import floor_api as F

NOW = 1_780_000_000.0


def _issue(later: str) -> dict:
    return {"issue_id": "SUP-x", "status": "RECOVERING", "wo": "WO-F014-SWE1-USARTL-20261107-L42D", "phase": "SWE.1",
            "evidence": [{"kind": "superseded_by", "ref": f"workorders/{later}"}]}


def _order(root: Path, wo: str, *, rid: bool, age_s: float, package: bool = False) -> None:
    run = root / "workorders" / wo / "workspace/.forge-run"
    run.mkdir(parents=True)
    files = [run / "manifest.json"]
    (run / "manifest.json").write_text(json.dumps({"work_order": wo, "created_at": "2026-11-09T09:15:36Z",
                                                   "phase_scope": {"stop_after": "SWE.1"}}))
    if rid:
        (run / "fabro_run_id").write_text("01RUN")
        files.append(run / "fabro_run_id")
    if package:
        (run / "package.json").write_text("{}")
        files.append(run / "package.json")
    for p in files:
        os.utime(p, (NOW - age_s, NOW - age_s))


def test_a_never_launched_later_order_is_parked_not_recovering(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "state_root", lambda: tmp_path)
    _order(tmp_path, "WO-L42I", rid=False, age_s=3600)
    out = F._live_recovery(_issue("WO-L42I"), NOW)
    assert out["status"] == "PARKED"
    assert out["floor_note"] == {"feed_status": "RECOVERING", "reason": "LATER_ORDER_NOT_LAUNCHED", "later_wo": "WO-L42I"}


def test_a_launched_but_idle_later_order_is_parked(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "state_root", lambda: tmp_path)
    _order(tmp_path, "WO-L41J", rid=True, age_s=F.RECOVERY_LIVE_S + 60)
    out = F._live_recovery(_issue("WO-L41J"), NOW)
    assert out["status"] == "PARKED" and out["floor_note"]["reason"] == "LATER_ORDER_IDLE"


def test_a_running_later_order_stays_recovering_and_other_statuses_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "state_root", lambda: tmp_path)
    _order(tmp_path, "WO-L40L", rid=True, age_s=600)
    i = _issue("WO-L40L")
    live = F._live_recovery(i, NOW)
    assert live["status"] == "RECOVERING" and live["floor_retry"] == "WO-L40L" and "floor_note" not in live
    _order(tmp_path, "WO-DONE", rid=True, age_s=F.RECOVERY_LIVE_S + 60, package=True)
    assert F._live_recovery(_issue("WO-DONE"), NOW)["status"] == "RECOVERING"
    o = {**_issue("WO-L42I"), "status": "OPEN"}
    assert F._live_recovery(o, NOW) is o
    assert F._live_recovery({**_issue("x"), "evidence": []}, NOW)["status"] == "RECOVERING"


def test_the_page_explains_the_parked_note():
    page = Path(F.__file__).parents[1].joinpath("dashboard/static/factory-floor.html").read_text()
    assert "function supNote(i)" in page and "${supNote(i)}" in page and "never launched" in page


def test_the_page_names_the_running_retry():
    page = Path(F.__file__).parents[1].joinpath("dashboard/static/factory-floor.html").read_text()
    assert "r.floor_retry ?" in page and "i.floor_retry ?" in page and "The issue is still open." in page
