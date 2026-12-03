"""Owner 2026-11-09: "I dont see the cells" - the page follows the running order (?order=), and a hall drew cells only
when an order in view already had a gate-log entry for the phase; a just-launched order (SPI LL L41N, author still on
its first register group) showed the SWE.1 hall working but empty. A running order in the hall gets its cells."""
from __future__ import annotations

from forge_factory.lrtx import floor_api as F
from test_factory_floor import NOW, _order


def test_a_running_order_without_a_gate_entry_shows_its_cells(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    _order(tmp_path, "WO-F014-SWE1-SPIL-20261107-L41N", [], package=False, stop_after="SWE.1", visit="SWE.1")
    d = F.floor(now=NOW, since=NOW - 86400, focus="L41N")
    h = {x["id"]: x for x in d["halls"]}
    assert d["focus"]["wo"].endswith("L41N") and h["SWE.1"]["state"] == "working"
    assert [c["id"] for c in h["SWE.1"]["cells"]][:2] == ["tool", "author"] and h["SWE.2"]["cells"] == []
    shift = {x["id"]: x for x in F.floor(now=NOW, since=NOW - 86400)["halls"]}
    assert shift["SWE.1"]["state"] == "working" and shift["SWE.1"]["cells"]
