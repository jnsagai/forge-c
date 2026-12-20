"""The floor map reports hall completion from the order's workflow evidence."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from forge_factory.lrtx import floor_api


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_hall_progress_uses_fixed_scope_and_reserves_completion_for_acceptance():
    page = Path(floor_api.__file__).parents[1].joinpath("dashboard/static/factory-floor.html").read_text()
    script = "function completedFraction" + page.split("function completedFraction", 1)[1].split("function swe2Cells", 1)[0]
    script += """
const esc = (x) => String(x);
const stack = () => "";
const selected = "SWE.3";
const element = {style: {setProperty() {}}, classList: {toggle() {}}};
const $ = () => element;
const renderChanged = (target, html) => { target.html = html; };
const bar = (done, total) => ({kind: "measured", done, total});
const hall = {id: "SWE.3", name: "Detailed design", state: "working", running: [], cells: [
  {id: "swe3-intake", state: "done"},
  {id: "swe3-detailed_design", state: "working", bar: bar(2, 8)},
  {id: "swe3-specification", state: "waiting", bar: bar(40, 40), counters: [["Unit specification sets reviewed", "2/8"]]},
  {id: "swe3-handoff", state: "waiting"},
  {id: "swe3-rework", state: "waiting"}
]};
const outOfRoute = ["SWE.4", "SWE.5", "SWE.6", "SHIP"].map((id) =>
  ({...hall, id, state: "out", cells: []}));
renderHalls({focus: {}, halls: [hall, ...outOfRoute]});
const card = element.html;
hall.cells[2].bar = bar(40, 100);
const grows = hallProgress(hall, true);
const aligned = hallProgress({...hall, id: "SWE.2", swe2_progress: {cells: [
  {id: "intake", state: "complete"},
  {id: "independent_inspection", state: "working", totals: {judged: 30, total: 60}},
  {id: "rework", state: "working"},
  {id: "acceptance_and_handoff", state: "pending"}
]}}, true);
const generic = hallProgress({...hall, id: "SWE.1", cells: [
  {id: "author", bar: bar(5, 10)},
  {id: "freeze"}, {id: "inspector", bar: {kind: "estimate", pct: 90}}, {id: "gate"}
]}, true);
const justBeforeGate = hallProgress({...hall, cells: hall.cells.map((c) => ({...c, state: "done"}))}, true);
const accepted = hallProgress({...hall, state: "done"}, true);
const carried = hallProgress({...hall, state: "carried"}, true);
const pending = hallProgress({...hall, state: "pending", cells: []}, true);
const shift = hallProgress({...hall, running: ["A", "B"], entered: 5, passed: 3}, false);
const idle = hallProgress({...hall, state: "idle", entered: 0}, false);
console.log(JSON.stringify({card, grows, aligned, generic, justBeforeGate, accepted, carried, pending, shift, idle}));
"""
    result = json.loads(subprocess.run(["node", "-e", script], capture_output=True, check=True, text=True, timeout=5).stdout)
    assert 'class="hall-progress"' in result["card"] and ">37.5%</strong>" in result["card"]
    assert all(f'data-hall="{hall}"' in result["card"] for hall in ("SWE.4", "SWE.5", "SWE.6", "SHIP"))
    assert result["card"].count("not in this order") == 4
    assert ">37.5%</strong>" in result["grows"]
    assert ">50.0%</strong>" in result["aligned"]
    assert ">12.5%</strong>" in result["generic"]
    assert ">99.9%</strong>" in result["justBeforeGate"]
    assert all(">100.0%</strong>" in result[state] for state in ("accepted", "carried"))
    assert ">0.0%</strong>" in result["pending"]
    assert ">60.0%</strong>" in result["shift"] and "Orders passed" in result["shift"]
    assert ">—</strong>" in result["idle"]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_staged_swe4_hall_has_ten_fixed_receipted_milestones():
    page = Path(floor_api.__file__).parents[1].joinpath("dashboard/static/factory-floor.html").read_text()
    script = "function completedFraction" + page.split("function completedFraction", 1)[1].split("function swe2Cells", 1)[0]
    script += """
const esc = (x) => String(x);
const stages = ["prepare", "strategy", "specification", "specification_review", "implementation",
  "implementation_review", "execution", "static_verification", "coverage_closure", "final_verification"];
const cells = stages.map((id) => ({id: `swe4-${id}`, state: "waiting"}));
const hall = {id: "SWE.4", state: "working", running: ["A"], cells};
cells[0].state = "done";
cells[1].state = "done";
cells[2].bar = {kind: "measured", done: 1, total: 4};
cells[3].bar = {kind: "estimate", pct: 90};
const partial = hallProgress(hall, true);
const blocked = hallProgress({...hall, state: "stopped"}, true);
cells[2].bar.done = 0;
const rework = hallProgress(hall, true);
const legacy = hallProgress({...hall, cells: [{id: "author", bar: {kind: "measured", done: 2, total: 4}},
  {id: "freeze"}, {id: "inspector"}, {id: "gate"}, {id: "tools"}]}, true);
cells.forEach((cell) => { cell.state = "done"; });
const beforeAccept = hallProgress(hall, true);
const accepted = hallProgress({...hall, state: "done"}, true);
const shift = hallProgress({...hall, running: ["A", "B"], entered: 3, passed: 1}, false);
console.log(JSON.stringify({partial, blocked, rework, legacy, beforeAccept, accepted, shift}));
"""
    result = json.loads(subprocess.run(["node", "-e", script], capture_output=True, check=True, text=True, timeout=5).stdout)
    assert ">22.5%</strong>" in result["partial"] and ">22.5%</strong>" in result["blocked"]
    assert ">20.0%</strong>" in result["rework"]
    assert ">10.0%</strong>" in result["legacy"]
    assert ">99.9%</strong>" in result["beforeAccept"] and ">100.0%</strong>" in result["accepted"]
    assert ">33.3%</strong>" in result["shift"] and "Orders passed" in result["shift"]
