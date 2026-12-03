"""Feature 019 (owner 2026-11-09): the floor shows the driver ladder the line walks by itself, from the guardian's
last cycle row (codes and ids only, bounded read); a missing or malformed audit never hides the owner-lane panel."""
from __future__ import annotations

import json
from pathlib import Path

from forge_factory.lrtx import owner_lane_panel as O


def _row(lineages):
    return {"schema": "forge-c/owner-development-cycle/1", "cycle": 71, "at": 1.0,
            "placement": {"mode": "OWNER_SUPERVISED_DEVELOPMENT", "lineages": lineages}, "secret": "x"}


def _lin(lid, state, reason, priority, wo=None, phase="SWE.1"):
    return {"lineage": f"CMP-OMNI2-ST-LL-20261107/{lid}", "state": state, "reason": reason, "priority": priority,
            "phase": phase, "wo": wo, "fabro_run_id": "01RUN", "provided_from": None, "strikes": {"count": 0}}


def test_the_ladder_comes_from_the_last_cycle_row_in_priority_order(tmp_path: Path):
    a = tmp_path / "rec.audit.jsonl"
    a.write_text(json.dumps(_row([_lin("gpio-ll", "ON_HOLD", "CAMPAIGN_ON_HOLD", 30)])) + "\n" + json.dumps(_row([
        _lin("spi-ll", "WAITING", "AFTER:wwdg-hal:SWE.6:PASS", 48),
        _lin("wwdg-ll", "RUNNING", None, 50, wo="WO-F014-SWE2-WWDGL-20261109-L44", phase="SWE.2"),
        _lin("spi-hal", "WAITING", "INPUT_GAP:WORKORDER_SPEC:0011m-spi-hal", 47),
        _lin("wwdg-hal", "WAITING", "DEPENDS_ON:wwdg-ll:SWE.6:PASS", 49)])) + "\n")
    lad = O._ladder(tmp_path)
    assert lad["available"] is True and lad["cycle"] == 71
    assert [s["lineage"] for s in lad["steps"]] == ["wwdg-ll", "wwdg-hal", "spi-ll", "spi-hal"]
    assert lad["steps"][0] == {"lineage": "wwdg-ll", "tag": None, "state": "RUNNING", "reason": None, "phase": "SWE.2",
                               "wo": "WO-F014-SWE2-WWDGL-20261109-L44", "priority": 50}
    assert lad["steps"][3]["reason"] == "INPUT_GAP:WORKORDER_SPEC:0011m-spi-hal"
    assert "secret" not in json.dumps(lad) and "01RUN" not in json.dumps(lad)


def test_a_missing_or_malformed_audit_gives_no_ladder(tmp_path: Path):
    assert O._ladder(tmp_path) == {"available": False, "reason": "NO_GUARDIAN_CYCLE"}
    (tmp_path / "rec.audit.jsonl").write_text("{not json\n")
    assert O._ladder(tmp_path) == {"available": False, "reason": "GUARDIAN_CYCLE_UNREADABLE"}


def test_the_page_draws_the_ladder_strip():
    page = Path(O.__file__).parents[1].joinpath("dashboard/static/factory-floor.html").read_text()
    assert 'id="ol-ladder"' in page and "function renderLadder(L)" in page and "input gap" in page
