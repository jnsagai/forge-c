"""Owner 2026-11-14 "add the whole-order eta too": a running SWE.1 order's ETA from the per-requirement time of each
stage (author, per-requirement inspection, set inspection with its loops) over the finished SWE.1 orders of the line,
scaled by the pace the order showed on its finished stages, never less than the step at work plus the set inspection
that must still follow a set-rework loop; a band from the faster and slower quarter of the earlier orders."""
import json
import os
import time

import pytest
from forge_factory.lrtx import order_eta as E

T0 = 1_800_000_000.0
iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000000Z", time.gmtime(t))  # noqa: E731


def _order(root, wo, created, v1, s1, decided, end, n, extra_verdicts=()):
    ws = root / "workorders" / wo / "workspace"
    b = ws / ".forge-run/lrtx/SWE.1"
    (b / "phase1").mkdir(parents=True)
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"work_order": wo, "created_at": iso(created)}))
    (b / "assembly.json").write_text(json.dumps({"swr": {f"SWR-{i:03d}": {} for i in range(n)}}))
    (b / "phase1/verdicts.jsonl").write_text("".join(json.dumps({"tk": f"t|{t}", "at": iso(t)}) + "\n"
                                                     for t in (v1, s1, *extra_verdicts) if t is not None))
    if decided:
        (b / "inspections.jsonl").write_text(json.dumps({"at": iso(s1 + 60), "status": "CONTINUE"}) + "\n"
                                             + json.dumps({"at": iso(decided), "status": "REWORK"}) + "\n")
    if end:
        p = ws / ".forge-run/package.json"
        p.write_text("{}")
        os.utime(p, (end, end))
    return ws


@pytest.fixture()
def line(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "state_root", lambda: tmp_path)
    monkeypatch.setattr(E, "_HIST", {"at": 0.0, "rates": {}, "set_inspect": [], "n": 0})
    # three finished orders of 100 requirements: author 1 min/req, per-requirement 2 min/req, set 3 min/req
    for k, wo in enumerate(("WO-F014-SWE1-AAA-1", "WO-F014-SWE1-AAA-2", "WO-F014-SWE1-AAA-3")):
        c = T0 - 86400 * (k + 1)
        _order(tmp_path, wo, c, c + 6000, c + 18000, c + 18000 + 3000, c + 36000, 100)
    return tmp_path


def test_stage_rates_come_from_the_finished_orders(line):
    h = E.history(T0)
    assert h["n"] == 3 and h["rates"]["author"][0.5] == 60 and h["rates"]["per-requirement"][0.5] == 120
    assert h["rates"]["set"][0.5] == 180 and h["set_inspect"] == [3000, 3000, 3000]


def test_an_order_in_its_author_stage(line):
    ws = _order(line, "WO-F014-SWE1-RUN-1", T0, None, None, None, None, 100)
    (ws / ".forge-run/lrtx/SWE.1/phase1/verdicts.jsonl").write_text("")
    e = E.order_eta(ws, {"phase": "SWE.1", "step": "author", "eta_s": 600}, now=T0 + 1200)
    assert e["stage"] == "author" and e["factor"] == 1.0
    assert e["at"] == round(T0 + 1200 + (6000 - 1200) + 12000 + 18000)  # rest of author + both later stages


def test_the_pace_of_the_finished_stages_scales_what_is_left(line):
    # author took 2 min/req (2x the earlier orders); now 1 h into the per-requirement stage
    ws = _order(line, "WO-F014-SWE1-RUN-2", T0, T0 + 12000, None, None, None, 100)
    (ws / ".forge-run/lrtx/SWE.1/phase1/verdicts.jsonl").write_text(json.dumps({"tk": "t|x", "at": iso(T0 + 12000)}) + "\n")
    now = T0 + 12000 + 3600
    e = E.order_eta(ws, {"phase": "SWE.1", "step": "inspect", "stage": "per-requirement", "eta_s": 300}, now=now)
    assert e["stage"] == "per-requirement" and e["factor"] == 2.0
    assert e["at"] == round(now + (2 * 12000 - 3600) + 2 * 18000) and e["low"] <= e["at"] <= e["high"]


def test_an_overrunning_set_loop_still_counts_its_step_and_the_set_inspection_after_it(line):
    # set stage already 10 h long (expected 5 h): the order is in a set-rework loop's per-requirement re-judge
    ws = _order(line, "WO-F014-SWE1-RUN-3", T0, T0 + 6000, T0 + 18000, T0 + 18000 + 2400, None, 100,
                extra_verdicts=(T0 + 18000 + 30000,))
    now = T0 + 18000 + 36000
    e = E.order_eta(ws, {"phase": "SWE.1", "step": "inspect", "stage": "per-requirement", "eta_s": 420}, now=now)
    assert e["stage"] == "set" and e["at"] == round(now + 420 + 2400)  # this order's own set inspection took 40 min
    e = E.order_eta(ws, {"phase": "SWE.1", "step": "inspect", "eta_s": 420}, now=now)  # the set inspection itself
    assert e["at"] == round(now + 420)


def test_no_estimate_without_history_or_outside_swe1(line, monkeypatch, tmp_path):
    ws = _order(line, "WO-F014-SWE1-RUN-4", T0, T0 + 6000, None, None, None, 100)
    assert E.order_eta(ws, {"phase": "SWE.2", "step": "author"}, now=T0 + 7000) is None
    assert E.order_eta(ws, None, now=T0 + 7000) is None
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(E, "state_root", lambda: empty)
    monkeypatch.setattr(E, "_HIST", {"at": 0.0, "rates": {}, "set_inspect": [], "n": 0})
    assert E.order_eta(ws, {"phase": "SWE.1", "step": "author"}, now=T0 + 7000) is None


def test_the_running_order_is_not_its_own_history(line):
    assert E.history(T0)["n"] == 3 and E.history(T0, exclude="WO-F014-SWE1-AAA-1")["n"] == 2


def test_a_retry_still_authoring_takes_the_size_of_its_earlier_attempt(line):
    """L51B at 15:13Z: no assembly yet, so no requirement count and no order ETA; L51 assembled 143."""
    _order(line, "WO-F014-SWE1-SPIM-20261113-L51", T0 - 9000, T0 - 8000, T0 - 7000, None, T0 - 100, 143)
    ws = line / "workorders" / "WO-F014-SWE1-SPIM-20261113-L51B" / "workspace"
    (ws / ".forge-run/lrtx/SWE.1/phase1").mkdir(parents=True)
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"created_at": iso(T0)}))
    assert E.earlier_size("WO-F014-SWE1-SPIM-20261113-L51B") == 143
    assert E.earlier_size("WO-F014-SWE1-SPIM-20261113-L51") is None  # a first attempt has no earlier one
    e = E.order_eta(ws, {"phase": "SWE.1", "step": "author", "eta_s": 600}, now=T0 + 600)
    assert e is not None and e["n"] == 143 and e["stage"] == "author"


def test_a_later_phase_order_takes_the_duration_of_the_earlier_orders_of_its_phase(line, monkeypatch):
    monkeypatch.setattr(E, "_PHASE_HIST", {})
    for k, hours in enumerate((4, 6, 8)):  # three finished SWE.3 orders: 4, 6 and 8 hours
        ws = line / "workorders" / f"WO-F014-SWE3-AAA-{k}" / "workspace"
        (ws / ".forge-run").mkdir(parents=True)
        c = T0 - 86400 * (k + 1)
        (ws / ".forge-run/manifest.json").write_text(json.dumps({"created_at": iso(c)}))
        (ws / ".forge-run/package.json").write_text("{}")
        os.utime(ws / ".forge-run/package.json", (c + hours * 3600, c + hours * 3600))
        (ws / ".forge-run/gates").mkdir()
        (ws / ".forge-run/gates/gate-log.jsonl").write_text(json.dumps({"phase": "SWE.3", "step": "inspect",
                                                                       "gate": {"decision": "PASS"}}) + "\n")
    quick = line / "workorders" / "WO-F014-SWE3-AAA-9" / "workspace"  # ended in minutes before the phase ran
    (quick / ".forge-run").mkdir(parents=True)
    (quick / ".forge-run/manifest.json").write_text(json.dumps({"created_at": iso(T0 - 7200)}))
    (quick / ".forge-run/package.json").write_text("{}")
    os.utime(quick / ".forge-run/package.json", (T0 - 7000, T0 - 7000))
    run = line / "workorders" / "WO-F014-SWE3-RUN-1" / "workspace"
    (run / ".forge-run").mkdir(parents=True)
    (run / ".forge-run/manifest.json").write_text(json.dumps({"created_at": iso(T0)}))
    e = E.order_eta(run, {"phase": "SWE.3", "step": "author", "eta_s": 300}, now=T0 + 3600)
    assert e["stage"] == "SWE.3" and e["orders"] == 3 and e["at"] == round(T0 + 6 * 3600)
    assert e["low"] == round(T0 + 5 * 3600) and e["high"] == round(T0 + 7 * 3600)
    late = E.order_eta(run, {"phase": "SWE.3", "step": "author", "eta_s": 300}, now=T0 + 9 * 3600)
    assert late["at"] == round(T0 + 9 * 3600 + 300)  # past every earlier order: the step at work still counts
    assert E.order_eta(run, {"phase": "SWE.5", "step": "author"}, now=T0) is None  # no SWE.5 history


# ---- live progress (owner 2026-11-14: "why the eta is still not updating in real time?") ----------------------------
def _per_req_order(line, wo):
    ws = _order(line, wo, T0, T0 + 6000, None, None, None, 100)  # author at the earlier orders' pace (1.0x)
    (ws / ".forge-run/lrtx/SWE.1/phase1/verdicts.jsonl").write_text(json.dumps({"tk": "t|x", "at": iso(T0 + 6000)}) + "\n")
    return ws


def _expected(elapsed, f, step_left=300):
    """The model the floor states: the stage's history share (1-f) plus this order's own pace share f; the live pace
    joins the finished stages in the factor that scales every later stage."""
    own_total = elapsed / f
    factor = (1.0 * (own_total / 12000)) ** 0.5
    hist_left = max(12000 * factor - elapsed, 0.0)
    stage_left = (1 - f) * hist_left + f * (own_total - elapsed)
    return max(stage_left, step_left) + 18000 * factor


def test_the_order_eta_follows_the_live_progress_of_its_stage(line):
    ws = _per_req_order(line, "WO-F014-SWE1-RUN-5")
    now = T0 + 6000 + 6000  # 6000 s into the per-requirement stage (history expects 12000 s)
    act = lambda done: {"phase": "SWE.1", "step": "inspect", "stage": "per-requirement", "eta_s": 300,  # noqa: E731
                        "done": done, "total": 100}
    ahead, behind = E.order_eta(ws, act(75), now=now), E.order_eta(ws, act(30), now=now)
    assert ahead["at"] == round(now + _expected(6000, 0.75))
    assert behind["at"] == round(now + _expected(6000, 0.30))
    assert ahead["at"] < behind["at"]  # more requirements judged at the same moment: an earlier order ETA
    assert "live" in ahead["basis"]


def test_the_author_stage_uses_its_own_unit_progress(line):
    ws = _order(line, "WO-F014-SWE1-RUN-6", T0, None, None, None, None, 100)
    (ws / ".forge-run/lrtx/SWE.1/phase1/verdicts.jsonl").write_text("")
    now = T0 + 3000  # history: author 6000 s
    slow = E.order_eta(ws, {"phase": "SWE.1", "step": "author", "eta_s": 60, "done": 2, "total": 10}, now=now)
    still = E.order_eta(ws, {"phase": "SWE.1", "step": "author", "eta_s": 60}, now=now)
    assert slow["at"] > still["at"]  # 20 % of the groups in half the expected author time: behind


def test_too_little_progress_or_a_set_loop_keeps_the_history_estimate(line):
    ws = _per_req_order(line, "WO-F014-SWE1-RUN-7")
    now = T0 + 6000 + 600
    base = {"phase": "SWE.1", "step": "inspect", "stage": "per-requirement", "eta_s": 300}
    assert E.order_eta(ws, {**base, "done": 5, "total": 100}, now=now)["at"] == E.order_eta(ws, base, now=now)["at"]
    # a set-rework loop re-judges requirements (active stage per-requirement) inside the set stage: no live scaling
    ws = _order(line, "WO-F014-SWE1-RUN-8", T0, T0 + 6000, T0 + 18000, T0 + 18000 + 2400, None, 100,
                extra_verdicts=(T0 + 18000 + 30000,))
    now = T0 + 18000 + 36000
    assert E.order_eta(ws, {**base, "eta_s": 420, "done": 90, "total": 100}, now=now)["at"] == round(now + 420 + 2400)


def test_first_set_inspection_is_not_still_classified_as_per_requirement(line):
    ws = _per_req_order(line, "WO-F014-SWE1-TIMM-L52B")
    now = T0 + 18300
    active = {"phase": "SWE.1", "step": "inspect", "done": 0, "total": 16,
              "elapsed_s": 300, "eta_s": 2700}
    assert E.marks(ws)["s1"] is None  # No completed set-inspection record exists yet.
    result = E.order_eta(ws, active, now=now)
    assert result["stage"] == "set"
    assert result["at"] == round(T0 + 18000 + 18000)


def test_first_set_inspection_order_eta_follows_criteria_progress_and_keeps_rework_allowance(line):
    ws = _per_req_order(line, "WO-F014-SWE1-TIMM-L52C")
    now = T0 + 19200
    active = {"phase": "SWE.1", "step": "inspect", "total": 16, "elapsed_s": 1200, "eta_s": 600}
    faster = E.order_eta(ws, {**active, "done": 12}, now=now)
    slower = E.order_eta(ws, {**active, "done": 4}, now=now)
    assert faster["stage"] == slower["stage"] == "set"
    assert faster["at"] < slower["at"]
    assert faster["at"] > now + 600  # Whole-order ETA includes possible later rework.
    assert faster["live"] == 0.75 and "review" in faster["basis"]


def test_set_cell_has_a_history_estimate_before_its_first_criterion_then_uses_live_pace(line, monkeypatch):
    from forge_factory.lrtx import progress_api as P

    ws = _per_req_order(line, "WO-F014-SWE1-TIMM-L52D")
    now = T0 + 18300
    monkeypatch.setattr(P.time, "time", lambda: now)
    b = ws / ".forge-run/lrtx/SWE.1"
    visit = b.parent / "SWE.1-inspect/visit-state.json"
    visit.parent.mkdir()
    visit.write_text(json.dumps({"open": True, "calls": 0, "started_at": iso(T0 + 18000)}))
    os.utime(visit, (now, now))
    (b / "packets").mkdir()
    first = P.progress(ws)["active"]
    assert first["done"] == 0 and first["total"] == 16
    # The first item is already past the prior's 187.5 s/item: 15 more items remain.
    assert first["eta_s"] == round(15 * 187.5) and first["eta_at"] == round(now + 15 * 187.5)
    assert first["eta_basis"] == "history"
    (b / "packets/inspect__SQ-01.json").write_text(json.dumps({
        "task": "inspect:SQ-01", "status": "VALID", "at": iso(now - 60)}))
    live = P.progress(ws)["active"]
    assert live["done"] == 1 and live["eta_basis"] == "measured"
    assert live["eta_s"] == 3540  # Actual first criterion took 240 s; 60 s into the next.
