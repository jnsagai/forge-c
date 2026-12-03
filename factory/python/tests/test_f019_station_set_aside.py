"""Owner 2026-11-09: "Why the supervisory station is still showing USART ???" - the station sets aside the issues of
drivers that are off the driver ladder (ON_HOLD), not reached by it yet, or not in the campaign; the feed is unchanged."""
from __future__ import annotations

from pathlib import Path

from forge_factory.lrtx import floor_api as F

LADDER = {"available": True, "steps": [
    {"lineage": "wwdg-hal", "tag": "WWDGH", "state": "RUNNING", "reason": None},
    {"lineage": "spi-ll", "tag": "SPIL", "state": "WAITING", "reason": "AFTER:wwdg-hal:SWE.1:PASS"},
    {"lineage": "tim-ll", "tag": "TIML", "state": "WAITING", "reason": "AFTER:spi-ll:SWE.1:PASS"},
    {"lineage": "usart-ll", "tag": "USARTL", "state": "ON_HOLD", "reason": "CAMPAIGN_ON_HOLD"},
    {"lineage": "wwdg-ll", "tag": "WWDGL", "state": "DONE", "reason": "ALL_PHASES_PASSED"}]}


def _i(wo, status="OPEN"):
    return {"issue_id": "SUP-" + wo[-4:], "wo": wo, "status": status}


def test_issues_off_the_ladder_not_reached_or_foreign_are_set_aside():
    issues = [_i("WO-F014-SWE1-USARTL-20261107-L42D", "PARKED"), _i("WO-F014-SWE1-SPIL-20261107-L41E"),
              _i("WO-F014-SWE1-TIML-20261107-L43D"), _i("WO-F014-SWE6-CRCHAL-20261104-L34D"),
              _i("WO-F014-SWE1-WWDGH-20261109-L45"), _i("WO-F014-SWE1-WWDGL-20261109-L44E", "RESOLVED")]
    keep, aside = F._set_aside(issues, LADDER)
    assert [i["wo"][-4:] for i in keep] == ["-L45", "L44E"]
    assert {i["wo"][-4:]: i["set_aside"] for i in aside} == {
        "L42D": "OFF_LADDER", "L41E": "LADDER_NOT_REACHED", "L43D": "LADDER_NOT_REACHED", "L34D": "NOT_IN_CAMPAIGN"}


def test_without_a_ladder_nothing_is_set_aside():
    issues = [_i("WO-F014-SWE1-USARTL-20261107-L42D", "PARKED")]
    assert F._set_aside(issues, {"available": False}) == (issues, [])


def test_the_page_shows_the_set_aside_group():
    page = Path(F.__file__).parents[1].joinpath("dashboard/static/factory-floor.html").read_text()
    assert "S.set_aside" in page and "Set aside" in page and "off the driver ladder" in page
