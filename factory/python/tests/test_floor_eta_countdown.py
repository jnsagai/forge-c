"""The ETA counts down between telemetry polls and stops when telemetry is stale."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from forge_factory.lrtx import floor_api as F


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_countdown_ticks_without_fetch_and_preserves_clock_compensation():
    page = (Path(F.__file__).parents[1] / "dashboard/static/factory-floor.html").read_text()
    script = page.split("let SKEW_MS = 0;", 1)[1].split("const $ =", 1)[0]
    js = """
let now = 1000000, stale = false;
Date.now = () => now;
const cell = {dataset: {etaAt: '1100'}, textContent: ''};
const document = {body: {classList: {contains: () => stale}},
                  querySelectorAll: () => [cell]};
let SKEW_MS = 10000;
""" + script + """
tickEtas(); const first = cell.textContent;
now += 1000; tickEtas(); const second = cell.textContent;
stale = true; now += 1000; tickEtas(); const frozen = cell.textContent;
stale = false; now = 1110001; tickEtas();
console.log(JSON.stringify({first, second, frozen, overdue: cell.textContent,
  markup: etaIn(1100), clock: clk(1100)}));
"""
    result = json.loads(subprocess.run(["node", "-e", js], check=True,
                                      capture_output=True, text=True, timeout=5).stdout)
    assert result["first"] == "(1 min 50 s)"
    assert result["second"] == "(1 min 49 s)"
    assert result["frozen"] == result["second"]
    assert result["overdue"] == "(overdue)"
    assert 'data-eta-at="1100"' in result["markup"]
    assert result["clock"] == "00:18"
    assert "setInterval(tickEtas, 1000)" in page
