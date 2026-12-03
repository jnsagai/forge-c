"""Owner SWE.2 review 2026-11-11: on the floor, SWE.2 runs as native agent nodes, so the cells showed only "node
swe2_author, 12 min", the defect triage sat in the rework router cell, and the first-pass yield KPI counted SWE.1 only.
Each SWE.2 step now says what it does in a plain sentence, the triage is the author cell's work, and the first-pass yield
is reported for every hall."""
from __future__ import annotations

import json

from forge_factory.lrtx import floor_api as F
from test_factory_floor import NOW, _iso, _order


def test_the_defect_triage_is_the_author_cells_work():
    assert F.node_cell("swe2_triage") == "author" and F.node_cell("swe2_triage_gate") == "freeze"
    assert F.node_cell("swe2_triage_serve") == "tool"


def test_each_swe2_step_has_a_plain_sentence():
    for node, words in (("swe2_author", "drafting the architecture"), ("swe2_triage", "triaging"),
                        ("swe2_author_gate", "diagrams render"), ("swe2_inspector", "checklist items"),
                        ("swe2_inspect_gate", "PASS"), ("swe2_route", "repair cycle")):
        assert words in F.step_sentence(node), node
    assert F.step_sentence("swe1_author") is None


def test_a_running_swe2_inspection_says_what_it_does(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    ws = _order(tmp_path, "WO-F014-SWE2-SPIH-20261109-L46X", [{"phase": "SWE.1", "step": "author", "result": "FROZEN"},
                                                             {"phase": "SWE.1", "step": "inspect",
                                                              "gate": {"decision": "PASS"}}],
                package=False, stop_after="SWE.2")
    (ws / ".forge-run/fabro_run_id").write_text("RUNX")
    monkeypatch.setattr(F, "fabro_stages", lambda rid, finished: {"swe2_inspector@1": {
        "state": "running", "started_at": _iso(NOW - 300), "model": {"model_id": "qwen3.8:27b-q8_0"}}})
    d = F.floor(now=NOW, since=NOW - 86400)
    h = {x["id"]: x for x in d["halls"]}
    cell = next(c for c in h["SWE.2"]["cells"] if c["id"] == "inspector")
    assert cell["state"] == "working" and "checklist items" in cell["job"]
    assert set(d["kpis"]["fpy_by_hall"]) >= {"SWE.1", "SWE.2"} and d["kpis"]["fpy_by_hall"]["SWE.1"] == [1, 1]
