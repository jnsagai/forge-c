"""Owner 2026-11-15: "ETA is still not being calculated in runtime in all the cells". Only the cell at work had an
ETA; every waiting cell showed just its last step. Each waiting cell of the hall with the running order now gets a
forecast from the cell at work, recomputed on every load: the cells the order reaches next, up to and including the
next model cell (author or inspector) and the tool changer that loads its model, get "next ~" the working cell's ETA;
the cells after that next model cell get "by ~" the whole-order ETA (they wait on a model step whose length is not
known yet)."""
from forge_factory.lrtx import floor_api as F

T, ORDER = 1_800_003_600, 1_800_010_000


def _cells(working: str, eta_at=T):
    ids = ["tool", "governance", "author", "tools", "freeze", "inspector", "gate", "router"]
    out = []
    for i in ids:
        bar = {"kind": "waiting", "for": "x"}
        if i == working:
            bar = {"kind": "measured", "done": 3, "total": 9, "unit": "u", "eta": "x", "eta_at": eta_at}
        if i == "governance":
            bar = {"kind": "step", "step": "passed", "decision": "COVERAGE_PASS"}
        out.append({"id": i, "name": i.title(), "bar": bar, "state": "working" if i == working else "waiting"})
    return out


def _f(cells):
    return {c["id"]: {k: c["bar"].get(k) for k in ("next_at", "next_after", "by_at")} for c in cells}


def test_inspector_at_work_the_gate_router_and_the_author_rework_come_next():
    f = _f(F.cell_forecast(_cells("inspector"), "inspector", {"at": ORDER}))
    for c in ("gate", "router", "tool", "author"):
        assert f[c]["next_at"] == T and f[c]["next_after"] == "Inspector", c
    for c in ("tools", "freeze"):
        assert f[c]["next_at"] is None and f[c]["by_at"] == ORDER, c
    assert f["inspector"] == {"next_at": None, "next_after": None, "by_at": None}  # its own ETA is on its bar
    assert f["governance"] == {"next_at": None, "next_after": None, "by_at": None}  # outside the loop


def test_author_at_work_the_freeze_and_the_inspection_come_next():
    f = _f(F.cell_forecast(_cells("author"), "author", {"at": ORDER}))
    for c in ("tools", "freeze", "tool", "inspector"):
        assert f[c]["next_at"] == T, c
    for c in ("gate", "router"):
        assert f[c]["by_at"] == ORDER and f[c]["next_at"] is None, c


def test_without_an_eta_at_work_every_waiting_cell_gets_the_order_eta_only():
    f = _f(F.cell_forecast(_cells("author", eta_at=None), "author", {"at": ORDER}))
    assert all(v["next_at"] is None and v["by_at"] == ORDER for k, v in f.items() if k not in ("author", "governance"))


def test_no_running_order_no_forecast():
    cells = _cells("inspector")
    assert F.cell_forecast(cells, None, None) == cells
    assert all("next_at" not in c["bar"] for c in cells)
