"""Owner 2026-11-11 ("if it is blocked why the supervisor all good?"): the floor watches two stalls the conductor never
reports - orders of a part refused before they start, and a deploy deferred for long - read-only, codes and ids only."""
import sqlite3
from pathlib import Path

from forge_factory.lrtx import floor_api as F

NOW = 2_000_000_000.0


def _q(tmp_path, rows):
    p = tmp_path / "q.sqlite3"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE afo_work_orders (request_id TEXT, state TEXT, terminal_reason TEXT, created_epoch REAL)")
    c.executemany("INSERT INTO afo_work_orders VALUES (?,?,?,?)", rows)
    c.commit()
    c.close()
    return p


def test_repeated_pre_run_refusals_of_one_part_are_a_stall(tmp_path):
    q = _q(tmp_path, [("WO-F014-SWE2-SPIL-20261107-L41", "BLOCKED", "PRODUCT_LAUNCH_NOT_STARTED", NOW - 900),
                      ("WO-F014-SWE2-SPIL-20261107-L41B", "BLOCKED", "PRODUCT_LAUNCH_NOT_STARTED", NOW - 600),
                      ("WO-F014-SWE2-SPIL-20261107-L41C", "BLOCKED", "PRODUCT_LAUNCH_NOT_STARTED", NOW - 300),
                      ("WO-F014-SWE2-WWDGH-20261109-L45", "BLOCKED", "PHASE_VERDICT:PASS:SWE.2", NOW - 4000)])
    w = F.floor_watch(NOW, q, [])
    assert w == [{"kind": "PRE_RUN_REFUSED", "part": "WO-F014-SWE2-SPIL", "count": 3,
                  "last_wo": "WO-F014-SWE2-SPIL-20261107-L41C", "code": "PRODUCT_LAUNCH_NOT_STARTED", "since_s": 900}]


def test_a_later_order_that_runs_ends_the_stall_and_one_refusal_is_not_one(tmp_path):
    q = _q(tmp_path, [("WO-F014-SWE2-SPIL-20261107-L41C", "BLOCKED", "PRODUCT_LAUNCH_NOT_STARTED", NOW - 600),
                      ("WO-F014-SWE2-SPIL-20261107-L41D", "BLOCKED", "PRODUCT_LAUNCH_NOT_STARTED", NOW - 500),
                      ("WO-F014-SWE2-SPIL-20261107-L41E", "RUNNING", None, NOW - 300),
                      ("WO-F014-SWE2-TIML-20261107-L43", "BLOCKED", "PRODUCT_LAUNCH_NOT_STARTED", NOW - 100)])
    assert F.floor_watch(NOW, q, []) == []


def test_a_long_deferred_deploy_is_a_stall_until_a_deploy(tmp_path):
    q = _q(tmp_path, [])
    at = lambda s: __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime(NOW - s))  # noqa: E731
    ev = [{"event": "deferred", "commit": "df40a590", "code": "LINE_KEEPS_QUEUEING", "at": at(1800)},
          {"event": "deferred", "commit": "df40a590", "code": "LINE_KEEPS_QUEUEING", "at": at(600)}]
    assert F.floor_watch(NOW, q, ev) == [{"kind": "DEPLOY_DEFERRED", "commit": "df40a590", "count": 2,
                                          "code": "LINE_KEEPS_QUEUEING", "since_s": 1800}]
    assert F.floor_watch(NOW, q, ev + [{"event": "deployed", "commit": "df40a590", "at": at(60)}]) == []
    assert F.floor_watch(NOW, q, ev[1:]) == []  # 10 min: not yet a stall
    assert F.floor_watch(NOW, q, [{**e, "code": "SUPERSEDED_BY_TIP"} for e in ev]) == []


def test_a_missing_queue_is_no_stall(tmp_path):
    assert F.floor_watch(NOW, tmp_path / "missing.sqlite3", []) == []


def test_the_page_turns_amber_and_tells_the_stall():
    page = Path(F.__file__).parents[1].joinpath("dashboard/static/factory-floor.html").read_text()
    assert "S.floor_watch" in page and "watchMode(S, stModeOverride(d, supMode(S)))" in page
    assert "was refused" in page and "has waited" in page and "Stalls the conductor does not report" in page
