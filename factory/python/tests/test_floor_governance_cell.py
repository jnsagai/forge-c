"""Owner 2026-11-12 ("why the author cell has this running the tool checks and it is not a cell by itself?"):
a functional-level SWE.1 (feature 020) first runs the governance step (model) and its coverage check, then the author
over a plan the floor did not know, so the floor (a) put the governance nodes in the rework router, (b) counted only the
packets seen so far and claimed "running the tool checks (build, static analysis)" at every task boundary, and
(c) showed the busy author as "waiting for the tool changer" between time boxes. Now: a Governance cell before the
author, the author's total from the run's own plan, phase-aware check wording, and no false waiting bar."""
import json
import time
from pathlib import Path

from forge_factory.lrtx import floor_api as F
from forge_factory.lrtx import progress_api as P

PLAN = ["requirements:g_abort", "requirements:g_callbacks", "requirements:state_behaviour",
        "requirements:design_constraints_p1"]


def _ago(s):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - s))


def _checkout(tmp_path: Path, plan=PLAN, fail=False) -> Path:
    """A fake run checkout whose swe1_functional.plan() returns `plan` (the floor must call the run's own code)."""
    root = tmp_path / "runs/WO-T/factory/python"
    pkg = root / "forge_factory/lrtx"
    pkg.mkdir(parents=True)
    (root / "forge_factory/__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    body = "raise RuntimeError('boom')" if fail else f"return [{{'id': t}} for t in {plan!r}]"
    (pkg / "swe1_functional.py").write_text(f"def plan(ws):\n    {body}\n")
    return root


def _ws(tmp_path, *, valid=(), resume=None, level="functional", governance="COVERAGE_PASS", checkout=True,
        fail=False):
    ws = tmp_path / "WO-T/workspace"
    d = ws / ".forge-run/lrtx/SWE.1"
    (d / "packets").mkdir(parents=True)
    (d / "governance").mkdir()
    man = {"work_order": "WO-T", **({"swe1_level": level} if level else {})}
    (ws / ".forge-run/manifest.json").write_text(json.dumps(man))
    if checkout:
        root = _checkout(tmp_path, fail=fail)
        (ws / ".forge-run/workflow.toml").write_text(f'[env]\nPYTHONPATH = "{root}"\n')
    if governance:
        (d / "governance/status.json").write_text(json.dumps({"state": governance, "package_version": "v1",
                                                              "uncovered": [] if governance == "COVERAGE_PASS"
                                                              else ["HAL_X_Init"]}))
        pk = ws / "workproducts/SWE.1/governance"
        pk.mkdir(parents=True)
        (pk / "governance-package.json").write_text(json.dumps({
            "use_cases": [{"use_case_id": "UC-01"}, {"use_case_id": "UC-02"}], "open_points": [{"open_point_id": "O"}]}))
    (d / "visit-state.json").write_text(json.dumps({"calls": 6, "continuations": 2, "open": True,
                                                   "started_at": _ago(900)}))
    for t in valid:
        (d / f"packets/{t.replace(':', '__')}.json").write_text(json.dumps({"task": t, "status": "VALID",
                                                                          "at": _ago(60)}))
    issue = f"time box used; the next node execution resumes at {resume}" if resume else "done"
    (d / "visits.jsonl").write_text(json.dumps({"at": _ago(30), "status": "CONTINUE" if resume else "PASS",
                                                "issues": [issue]}) + "\n")
    return ws


def test_governance_nodes_have_their_own_cell_and_the_model_load_stays_at_the_tool_changer():
    for n in ("swe1_governance", "swe1_governance_more", "swe1_governance_cont", "swe1_governance_check"):
        assert F.node_cell(n) == "governance", n
    assert F.node_cell("swe1_governance_serve") == "tool"
    assert F.node_cell("swe1_author") == "author" and F.node_cell("swe1_author_gate") == "freeze"
    assert F.node_cell("swe3_route") == "router"


def test_functional_author_total_comes_from_the_runs_own_plan(tmp_path):
    a = P.progress(_ws(tmp_path, valid=PLAN[:2]))["active"]
    assert a["total"] == 4 and a["done"] == 2 and a["current"] == "state_behaviour"
    assert a["checking"] is False and "tool checks" not in a["text"]


def test_a_task_boundary_is_not_reported_as_tool_checks(tmp_path):
    # every packet seen so far is valid and no resume point is recorded yet: before, "all valid, running the tool checks"
    a = P.progress(_ws(tmp_path, valid=PLAN[:3]))["active"]
    assert a["checking"] is False and a["current"] == "design_constraints_p1"


def test_all_planned_tasks_valid_names_the_swe1_checks_not_build_and_static_analysis(tmp_path):
    a = P.progress(_ws(tmp_path, valid=PLAN))["active"]
    assert a["checking"] is True and a["total"] == 4
    assert "build" not in a["text"] and "static analysis" not in a["text"]
    assert P.CHECK_TEXT["SWE.1"] in a["text"] and a["check_text"] == P.CHECK_TEXT["SWE.1"]


def test_without_a_usable_plan_the_floor_falls_back_to_packets(tmp_path):
    for kw in ({"checkout": False}, {"fail": True}, {"level": None}, {"governance": None}):
        a = P.progress(_ws(tmp_path / str(len(kw)) / next(iter(kw)), valid=PLAN[:2], **kw))["active"]
        assert a["total"] == 2, kw  # the old behaviour, never an exception


def test_plan_lookup_writes_nothing_into_the_workspace(tmp_path):
    ws = _ws(tmp_path, valid=PLAN[:1])
    before = sorted((str(p), p.stat().st_mtime_ns) for p in ws.rglob("*"))
    P.progress(ws)
    assert sorted((str(p), p.stat().st_mtime_ns) for p in ws.rglob("*")) == before


def _order(ws):
    o = {"wo": "WO-F014-SWE1-UARTM-T", "part": "X", "target": "SWE.1", "at": "SWE.1", "state": "RUNNING", "note": None,
         "created": time.time() - 1000, "active": P.progress(ws)["active"], "node": None, "wp": None, "tools": {},
         "progress": {}, "tool_detail": {}, "newest_task": 0, "resumed_from": None, "newest": time.time(),
         "phases": {"SWE.1": {"inspections": [], "passed": False, "first_pass": False, "reworks": 0, "frozen": 0,
                              "rejected": 0, "blocked": None, "last": None, "calls": 3, "out_tokens": 10, "model_s": 5,
                              "carried": False, "last_author": None, "last_inspect": None, "last_route": None}},
         "governance": F.governance(ws), "swe1_level": "functional"}
    return o


def test_the_swe1_hall_shows_the_governance_cell_before_the_author(tmp_path):
    cells = F._cells("SWE.1", [_order(_ws(tmp_path, valid=PLAN[:1]))], time.time())
    ids = [c["id"] for c in cells]
    assert ids.index("governance") == ids.index("author") - 1
    g = next(c for c in cells if c["id"] == "governance")
    assert g["bar"] == {"kind": "step", "step": "passed", "decision": "COVERAGE_PASS"}
    assert ["use cases", 2] in g["counters"] and ["open points", 1] in g["counters"]
    author = next(c for c in cells if c["id"] == "author")
    assert author["bar"]["kind"] == "measured" and author["bar"]["total"] == 4 and author["bar"]["sub"] is None


def test_a_coverage_failure_is_shown_as_rejected_with_the_count(tmp_path):
    o = _order(_ws(tmp_path, governance="COVERAGE_FAIL"))
    o["active"] = None
    g = next(c for c in F._cells("SWE.1", [o], time.time()) if c["id"] == "governance")
    assert g["bar"]["step"] == "rejected" and "1 in-scope item uncovered" in g["why"]


def test_register_level_orders_have_no_governance_cell(tmp_path):
    o = _order(_ws(tmp_path, level=None, governance=None, valid=PLAN[:1]))
    o["governance"], o["swe1_level"] = None, None
    assert "governance" not in [c["id"] for c in F._cells("SWE.1", [o], time.time())]
    assert "governance" not in [c["id"] for c in F._cells("SWE.3", [], time.time())]


def test_the_busy_author_without_a_known_total_is_not_waiting_for_the_tool_changer(tmp_path):
    o = _order(_ws(tmp_path, checkout=False, valid=PLAN[:1], resume="requirements:g_new"))
    assert o["active"]["total"] is None
    author = next(c for c in F._cells("SWE.1", [o], time.time()) if c["id"] == "author")
    assert author["state"] == "working" and author["bar"]["kind"] != "waiting"


def test_the_governance_node_at_work_is_shown_in_the_governance_cell(tmp_path):
    o = _order(_ws(tmp_path, governance=None))
    o["active"], o["governance"] = None, {"state": None, "uncovered": 0, "use_cases": 0, "open_points": 0}
    o["node"] = {"node": "swe1_governance", "phase": "SWE.1", "cell": F.node_cell("swe1_governance"),
                 "model": "m", "elapsed_s": 120, "tok_s": None}
    cells = F._cells("SWE.1", [o], time.time())
    g = next(c for c in cells if c["id"] == "governance")
    assert g["state"] == "working" and "governance package" in g["job"]
    assert next(c for c in cells if c["id"] == "router")["state"] == "waiting"
