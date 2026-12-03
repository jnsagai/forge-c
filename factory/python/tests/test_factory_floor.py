"""Feature 007 addendum (owner 2026-11-01): the factory floor view - read-only, model-free, from recorded decisions."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
from forge_factory.lrtx import floor_api as F
from forge_factory.lrtx import progress_api as P

NOW = time.time()


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000000Z", time.gmtime(t))


def test_swe1_author_cell_tracks_current_requirements_package(tmp_path):
    ws = tmp_path / "workspace"
    phase = ws / ".forge-run/lrtx/SWE.1"
    products = ws / "workproducts/SWE.1"
    for path in (phase, products):
        path.mkdir(parents=True)
    start = int(NOW) - 100

    def write(path, value, seconds):
        path.write_text(value)
        os.utime(path, (start + seconds, start + seconds))

    write(phase / "visit-state.json", json.dumps({"open": True, "started_at": _iso(start)}), 0)
    write(phase / "assembly.json", json.dumps({"at": _iso(start - 5)}), -5)
    write(phase / "reply.json", '{"status":"PASS"}', -4)
    write(products / "software_requirements.reqif", "<old/>", -3)
    gates = [{"phase": "SWE.1", "step": "author", "result": "FROZEN", "ts": _iso(start - 2)}]
    active = {"phase": "SWE.1", "step": "author", "checking": True}

    def bar(cell):
        summary = P.swe1_requirement_set(ws, active, gates)
        b = F._bar("author", {"requirement_set": summary}, active, None, cell, "SWE.1", NOW)
        assert b["kind"] == "requirements"
        return [step["status"] for step in b["steps"]]

    assert bar("author") == ["running", "pending", "pending", "pending"]
    write(products / "software_requirements.md", "SWR-001", 5)
    write(phase / "assembly.json", json.dumps({"at": _iso(start + 6)}), 6)
    assert bar("author") == ["passed", "running", "pending", "pending"]
    write(phase / "reply.json", '{"status":"PASS"}', 10)
    write(phase / "visit-state.json", json.dumps({"open": False, "started_at": _iso(start)}), 11)
    rework = {"phase": "SWE.1", "step": "author", "stage": "per-requirement", "checking": False,
              "done": 2, "total": 5, "unit": "requirements handled in rework", "eta_utc": "10:00"}
    run = {"requirement_set": P.swe1_requirement_set(ws, rework, gates)}
    rework_bar = F._bar("author", run, rework, None, "author", "SWE.1", NOW)
    assert (rework_bar["kind"], rework_bar["done"], rework_bar["total"], rework_bar["eta"]) == ("measured", 2, 5, "10:00")
    assert F._bar("author", run, {**rework, "total": None}, None, "author", "SWE.1", NOW)["kind"] == "estimate"
    active = None
    assert bar("inspector") == ["passed", "passed", "pending", "pending"]
    assert bar("freeze") == ["passed", "passed", "running", "pending"]
    write(products / "software_requirements.reqif", "<current/>", 12)
    assert bar("freeze") == ["passed", "passed", "passed", "running"]
    gates.append({"phase": "SWE.1", "step": "author", "result": "REJECTED", "ts": _iso(start + 13)})
    assert bar("router") == ["passed", "passed", "passed", "failed"]
    gates.append({"phase": "SWE.1", "step": "author", "result": "FROZEN", "ts": _iso(start + 14)})
    assert bar("inspector") == ["passed"] * 4
    write(phase / "visit-state.json", json.dumps({"open": True, "started_at": _iso(start + 20)}), 20)
    assert P.swe1_requirement_set(ws, None, gates) is None


def _order(root, wo, gates, *, package=True, stop_after="SWE.1", visit=None, created=None, packets=(), age=0):
    ws = root / "workorders" / wo / "workspace"
    (ws / ".forge-run/gates").mkdir(parents=True)
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"work_order": wo, "driver": "STM32N6 IWDG LL driver",
                                                            "created_at": _iso(created or NOW - 3600 - age),
                                                            "phase_scope": {"stop_after": stop_after}}))
    t0 = NOW - 3000 - age
    (ws / ".forge-run/gates/gate-log.jsonl").write_text("".join(
        json.dumps({**g, "ts": _iso(t0 + 60 * i)}) + "\n" for i, g in enumerate(gates)))
    if package:
        (ws / ".forge-run/package.json").write_text(json.dumps({"finalized_at": _iso(t0 + 900)}))
    for phase, task, status, attempts in packets:
        d = ws / ".forge-run/lrtx" / phase / "packets"
        d.mkdir(parents=True, exist_ok=True)
        (d / (task.replace(":", "__") + ".json")).write_text(json.dumps(
            {"task": task, "status": status, "at": _iso(NOW - 60), "doc": None,
             "attempts": [{"n": i + 1, "usage": {"completion_tokens": 1400}, "wall_ms": 10000.0} for i in range(attempts)]}))
    if visit:
        p = ws / ".forge-run/lrtx" / visit / "visit-state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"open": True, "started_at": _iso(NOW - 600), "calls": 3, "continuations": 1}))
    if age:
        for f in ws.rglob("*"):
            if f.is_file():
                os.utime(f, (NOW - age, NOW - age))
    return ws


A, I, R = "author", "inspect", "route"


@pytest.fixture
def plant(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    _order(tmp_path, "WO-DONE", [{"phase": "SWE.1", "step": A, "result": "FROZEN"},
                                 {"phase": "SWE.1", "step": I, "gate": {"decision": "REWORK"}},
                                 {"phase": "SWE.1", "step": R, "gate": {"decision": "REWORK"}},
                                 {"phase": "SWE.1", "step": A, "result": "FROZEN"},
                                 {"phase": "SWE.1", "step": I, "gate": {"decision": "PASS"}}])
    _order(tmp_path, "WO-STOP", [{"phase": "SWE.1", "step": A, "result": "FROZEN"},
                                 {"phase": "SWE.1", "step": R, "gate": {"decision": "BLOCKED", "reason": "STUCK: SAME_ITEM_FAILED_3X:SWE1-04"}}])
    _order(tmp_path, "WO-RUN", [{"phase": "SWE.1", "step": A, "result": "FROZEN"},
                                {"phase": "SWE.1", "step": I, "gate": {"decision": "PASS"}}],
           package=False, stop_after="SWE.2", visit="SWE.2",
           packets=[("SWE.2", "interfaces", "VALID", 2), ("SWE.2", "design", "INVALID", 1)])
    _order(tmp_path, "WO-YESTERDAY", [{"phase": "SWE.1", "step": A, "result": "FROZEN"}], age=2 * 86400)
    return tmp_path


def test_orders_get_a_state_and_a_plain_note(plant):
    by = {o["wo"]: o for o in F.floor(now=NOW, since=NOW - 86400)["orders"]}
    assert set(by) == {"WO-DONE", "WO-STOP", "WO-RUN"}  # an earlier shift is not counted
    assert by["WO-DONE"]["state"] == "DONE" and by["WO-DONE"]["note"] == "1 rework cycle"
    assert by["WO-STOP"]["state"] == "STOPPED" and "SAME_ITEM_FAILED_3X" in by["WO-STOP"]["note"]
    assert by["WO-RUN"]["state"] == "RUNNING" and by["WO-RUN"]["at"] == "SWE.2"
    assert by["WO-RUN"]["route"] == {"SWE.1": "ok", "SWE.2": "run"}


def test_runtime_monitor_requires_fabro_evidence_beyond_an_open_visit(plant, monkeypatch):
    ws = plant / "workorders/WO-RUN/workspace"
    (ws / ".forge-run/fabro_run_id").write_text("RUN1")
    monkeypatch.setattr(F, "fabro_lifecycle", lambda rid: None)
    monitor = F.floor(now=NOW, since=NOW - 86400)["monitor"]["work"]
    assert monitor["driver_activity"] == "UNKNOWN"
    assert monitor["drivers"] == [] and monitor["unconfirmed_orders"] == 1

    monkeypatch.setattr(F, "fabro_lifecycle", lambda rid: "running" if rid == "RUN1" else None)
    monitor = F.floor(now=NOW, since=NOW - 86400)["monitor"]["work"]
    assert monitor["driver_activity"] == "OBSERVED" and monitor["unconfirmed_orders"] == 0
    assert [driver["work_order"] for driver in monitor["drivers"]] == ["WO-RUN"]


def test_halls_and_kpis_count_recorded_decisions_only(plant):
    d = F.floor(now=NOW, since=NOW - 86400)
    h = {x["id"]: x for x in d["halls"]}
    assert (h["SWE.1"]["entered"], h["SWE.1"]["passed"], h["SWE.1"]["first_pass"], h["SWE.1"]["inspected"]) == (3, 2, 1, 2)
    assert h["SWE.1"]["reworks"] == 1 and h["SWE.2"]["state"] == "working" and h["SWE.2"]["running"] == ["WO-RUN"]
    assert h["SWE.3"]["state"] == "idle" and h["SWE.3"]["cells"] == [] and h["SHIP"]["passed"] == 0
    k = d["kpis"]
    assert (k["on_floor"], k["completed"], k["orders"], k["stopped"], k["fpy_swe1"]) == (1, 1, 3, 1, [1, 2])
    assert k["line_tok_s"] == 140  # 3 x 1400 output tokens in 3 x 10 s


def test_hall_counts_only_files_on_the_current_passed_baseline(plant):
    from forge_factory.inspection.engine import Store

    phase = "SWE.1"
    ws = plant / "workorders/WO-DONE/workspace"
    product = ws / f"workproducts/{phase}/requirements.md"
    product.parent.mkdir(parents=True)
    product.write_text("original")
    pending = plant / f"workorders/WO-STOP/workspace/workproducts/{phase}/requirements.md"
    pending.parent.mkdir(parents=True)
    pending.write_text("pending")
    store = Store(ws)

    def tally(focus=None):
        return F.floor(now=NOW, since=NOW - 86400, focus=focus)["halls"][0]["artifacts"]

    assert tally() == {"approved": 0, "created": 2}
    baseline = store.freeze(phase, "swe1-author")
    inspection_id = "INS-SWE.1-001"
    directory = store.insp / phase
    directory.mkdir(parents=True)
    (directory / f"{inspection_id}.json").write_text(json.dumps({
        "verdict": "PASS", "inspection_id": inspection_id,
        "baseline_id": baseline["baseline_id"], "baseline_hash": baseline["baseline_hash"],
    }))
    gates = ws / ".forge-run/gates/gate-log.jsonl"
    with gates.open("a") as log:
        log.write(json.dumps({"phase": phase, "step": I, "gate": {"decision": "PASS", "reason": inspection_id}}) + "\n")
    assert tally() == {"approved": 1, "created": 2}
    assert tally("WO-DONE") == {"approved": 1, "created": 1}
    product.write_text("edited after inspection")
    assert tally("WO-DONE") == {"approved": 0, "created": 1}


def test_hall_counts_latest_individual_passes_for_current_requirement_versions(plant, monkeypatch):
    ws = plant / "workorders/WO-STOP/workspace"
    phase = ws / ".forge-run/lrtx/SWE.1"
    (phase / "phase1").mkdir(parents=True)
    (phase / "assembly.json").write_text(json.dumps({"swr": {f"SWR-{n:03d}": {} for n in range(1, 5)}}))
    monkeypatch.setattr(P, "_read_run_json", lambda *_: [
        ["a", "retained", "SWR-001"], ["b", "changed", "SWR-002"],
        ["c", "rejected", "SWR-003"], ["d", "pending", "SWR-004"],
    ])
    records = [
        {"tk": "a", "sha": "retained", "passed": True, "carried_from": {"source_work_order": "WO-OLD"}},
        {"tk": "b", "sha": "old-version", "passed": True},
        {"tk": "c", "sha": "rejected", "passed": True},
        {"tk": "c", "sha": "rejected", "passed": False},
    ]
    (phase / "phase1/verdicts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    hall = F.floor(now=NOW, since=NOW - 86400, focus="WO-STOP")["halls"][0]
    assert hall["passed"] == 0
    assert hall["requirements"] == {"approved": 1, "created": 4}


def test_shift_requirement_tally_uses_the_current_attempt_of_each_retry_chain(plant, monkeypatch):
    for wo, previous in (("WO-RETRY", "WO-STOP"), ("WO-CURRENT", "WO-RETRY")):
        ws = _order(plant, wo, [{"phase": "SWE.1", "step": A, "result": "FROZEN"}], package=False)
        path = ws / ".forge-run/manifest.json"
        manifest = json.loads(path.read_text())
        manifest["fresh_recovery_from"] = {"kind": "LINE_RETRY", "work_order": previous}
        path.write_text(json.dumps(manifest))

    tallies = {"WO-STOP": {"approved": 177, "created": 177}, "WO-RETRY": {"approved": 177, "created": 177},
               "WO-CURRENT": {"approved": 176, "created": 177}, "WO-DONE": {"approved": 3, "created": 3}}
    monkeypatch.setattr(F, "_requirement_tally", lambda ws: tallies.get(ws.parent.name))

    def snapshot(focus=None):
        return F.floor(now=NOW, since=NOW - 86400, focus=focus)

    shift = snapshot()
    assert shift["halls"][0]["requirements"] == {"approved": 179, "created": 180}
    assert {"WO-STOP", "WO-RETRY", "WO-CURRENT"} <= {o["wo"] for o in shift["orders"]}
    assert snapshot("WO-STOP")["halls"][0]["requirements"] == tallies["WO-STOP"]
    assert snapshot("WO-CURRENT")["halls"][0]["requirements"] == tallies["WO-CURRENT"]

    del tallies["WO-CURRENT"]
    assert snapshot()["halls"][0]["requirements"] == tallies["WO-DONE"]


def test_the_working_cell_shows_job_progress_and_speed(plant):
    cells = {c["id"]: c for c in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.2")["cells"]}
    a = cells["author"]
    assert a["state"] == "working" and a["progress"]["done"] == 1 and a["progress"]["total"] == 2
    assert a["speed"]["tok_s"] == 140 and "now design" in a["job"]
    assert cells["inspector"]["state"] == "waiting" and cells["freeze"]["state"] == "waiting"


def test_active_line_uses_recent_rate_before_node_statistics_arrive(plant, monkeypatch):
    for packet in (plant / "workorders/WO-RUN/workspace/.forge-run/lrtx/SWE.2/packets").glob("*.json"):
        packet.unlink()
    monkeypatch.setattr(F, "recent_speed", lambda *_: {"tok_s": 17, "model": "terra"})
    data = F.floor(now=NOW, since=NOW - 86400)
    assert data["kpis"]["on_floor"] == 1 and data["kpis"]["line_tok_s"] == 17


def test_the_server_serves_the_page_and_the_floor(plant):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), P.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        page = urllib.request.urlopen(base + "/").read().decode()
        assert "<title>Forge-C Plant Floor</title>" in page and "floor.json" in page
        d = json.loads(urllib.request.urlopen(base + "/floor.json?since=" + _iso(NOW - 86400)).read())
        assert d["schema"] == "forge-c/factory-floor/1" and len(d["orders"]) == 3
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_native_agent_node_shows_its_model_tokens_and_speed_from_fabro(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    ws = _order(tmp_path, "WO-NATIVE", [{"phase": "SWE.3", "step": A, "result": "REJECTED"},
                                       {"phase": "SWE.3", "step": R, "gate": {"decision": "REWORK"}}],
                package=False, stop_after="SWE.3")
    (ws / ".forge-run/fabro_run_id").write_text("RUN1")
    stages = {"swe3_author@1": {"state": "succeeded", "model": {"model_id": "qwen3.8:27b-q8_0"},
                                "usage": {"tokens": {"output": 20000}}, "timing": {"inference_time_ms": 400000}},
              "swe3_fix_author@1": {"state": "running", "model": {"model_id": "qwen3.8:27b-q8_0"}, "started_at": _iso(NOW - 900),
                                    "usage": {"tokens": {"output": 30000}}, "live_inference_ms": 600000},
              "swe3_author_gate@1": {"state": "failed", "usage": {"tokens": {"output": 0}}, "timing": {"inference_time_ms": 0}}}
    monkeypatch.setattr(F, "fabro_stages", lambda rid, finished: stages if rid == "RUN1" else None)
    d = F.floor(now=NOW, since=NOW - 86400)
    o = d["orders"][0]
    assert o["state"] == "RUNNING" and o["at"] == "SWE.3" and "swe3_fix_author" in o["note"]
    cells = {c["id"]: c for c in next(h for h in d["halls"] if h["id"] == "SWE.3")["cells"]}
    a = cells["author"]
    assert a["state"] == "working" and a["tag"] == "Qwen3.8, native agent" and "15 min" in a["job"]
    assert a["speed"]["tok_s"] == 50 and ["output tokens", 50000] in a["counters"] and ["calls", 2] in a["counters"]
    assert cells["freeze"]["state"] == "waiting" and d["kpis"]["line_tok_s"] == 50


def test_the_gpu_station_reads_the_latest_gateway_sample(tmp_path, monkeypatch):
    state = tmp_path / "state"
    (state / "llm-gateway").mkdir(parents=True)
    (tmp_path / "run").mkdir()
    sample = {"sample": {"ts": NOW - 5, "gpu": {"util_pct": 97.0, "power_w": 298.6, "temp_c": 84.0,
                                               "mem_used_mib": 46611.0, "mem_total_mib": 49140.0}}}
    (state / "llm-gateway/usage.jsonl").write_text(json.dumps({"model": "m", "tokens_output": 3}) + "\n" + json.dumps(sample) + "\n")
    (tmp_path / "run/model-swaps.jsonl").write_text(json.dumps({"to": "qwen3.8:27b-q8_0"}) + "\n")
    monkeypatch.setenv("FORGE_STATE_DIR", str(state))
    st = F.station(NOW)
    assert st["available"] is True and st["util_pct"] == 97.0 and st["model"] == "qwen3.8:27b-q8_0"
    assert F.station(NOW + 600)["available"] is False  # an old sample is not presented as live


def test_without_a_fabro_url_nothing_is_requested(monkeypatch):
    monkeypatch.delenv("FORGE_FLOOR_FABRO_URL", raising=False)
    assert F.fabro_stages("RUN1", False) is None and F.node_cell("swe2_author_more_serve@3") == "tool"
    assert [F.node_cell(n) for n in ("swe1_author_gate", "swe3_delivery_check", "swe1_inspector_more", "swe1_route")] == \
        ["freeze", "freeze", "inspector", "router"]


def test_every_cell_has_a_bar_that_says_whether_it_is_measured_or_an_estimate(plant):
    cells = {c["id"]: c for c in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.2")["cells"]}
    assert cells["author"]["bar"] == {"kind": "measured", "done": 1, "total": 2, "unit": "tasks", "eta": cells["author"]["bar"]["eta"],
                                      "eta_at": cells["author"]["bar"]["eta_at"], "sub": None}
    assert cells["inspector"]["bar"] == {"kind": "waiting", "for": "the freeze gate",  # 2026-11-15: its forecast
                                         "next_at": cells["author"]["bar"]["eta_at"], "next_after": "Author cell", "by_at": None}
    idle = {c["id"]: c for c in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.1")["cells"]}
    assert all(c["bar"] == {"kind": "idle"} for c in idle.values())  # no order in SWE.1 now


def test_a_native_node_gets_a_time_estimate_against_its_typical_duration(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    ws = _order(tmp_path, "WO-NATIVE", [{"phase": "SWE.3", "step": A, "result": "REJECTED"}], package=False, stop_after="SWE.3")
    (ws / ".forge-run/fabro_run_id").write_text("RUN1")
    stages = {"swe3_fix_author@1": {"state": "running", "model": {"model_id": "qwen3.8:27b-q8_0"}, "started_at": _iso(NOW - 900),
                                    "usage": {"tokens": {"output": 30000}}, "live_inference_ms": 600000}}
    monkeypatch.setattr(F, "fabro_stages", lambda rid, finished: stages if rid == "RUN1" else None)
    monkeypatch.setattr(F, "history", lambda now: {"typical": {"swe3_fix_author": {"s": 600, "n": 3}},
                                                    "refs": {("STM32N6 IWDG LL driver", "SWE.3"): 5}})
    cells = {c["id"]: c for c in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.3")["cells"]}
    b = cells["author"]["bar"]
    assert b["kind"] == "estimate" and b["pct"] == 95 and b["over"] is True and b["typical_s"] == 600 and b["n"] == 3
    assert b["work_products"] == {"have": 0, "expect": 5}
    assert cells["freeze"]["bar"] == {"kind": "step", "step": "rejected", "decision": "REJECTED"}  # its last decision
    monkeypatch.setattr(F, "history", lambda now: {"typical": {}, "refs": {}})
    b = {c["id"]: c for c in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.3")["cells"]}["author"]["bar"]
    assert b["kind"] == "estimate" and "pct" not in b and 899 <= b["elapsed_s"] <= 901  # no earlier run: no invented %


def test_typical_durations_are_medians_of_finished_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    for i, secs in enumerate((300, 600, 900)):
        ws = _order(tmp_path, f"WO-H{i}", [{"phase": "SWE.3", "step": I, "gate": {"decision": "PASS"}}], stop_after="SWE.3")
        (ws / ".forge-run/fabro_run_id").write_text(f"H{i}")
    runs = {f"H{i}": {"swe3_author@1": {"state": "succeeded", "timing": {"wall_time_ms": s * 1000}}}
            for i, s in enumerate((300, 600, 900))}
    monkeypatch.setattr(F, "fabro_stages", lambda rid, finished: runs.get(rid))
    monkeypatch.setitem(F._HISTORY, "at", 0.0)
    assert {k: x for k, x in F.history(NOW)["typical"]["swe3_author"].items() if k != "max"} == {"s": 600, "n": 3}


def test_a_cancelled_run_is_stopped_even_when_its_last_stage_still_reads_running(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    ws = _order(tmp_path, "WO-CANCEL", [{"phase": "SWE.3", "step": A, "result": "REJECTED"}], package=False, stop_after="SWE.3")
    (ws / ".forge-run/fabro_run_id").write_text("RUNX")
    stages = {"swe3_author@1": {"state": "running", "model": {"model_id": "qwen3.8:27b-q8_0"}, "started_at": _iso(NOW - 300),
                                "usage": {"tokens": {"output": 100}}, "live_inference_ms": 1000}}
    monkeypatch.setattr(F, "fabro_stages", lambda rid, finished: stages)
    monkeypatch.setattr(F, "fabro_lifecycle", lambda rid: "failed:cancelled")
    d = F.floor(now=NOW, since=NOW - 86400)
    o = d["orders"][0]
    assert o["state"] == "STOPPED" and "cancelled" in o["note"]
    h = next(h for h in d["halls"] if h["id"] == "SWE.3")
    assert h["running"] == [] and h["state"] == "history" and d["kpis"]["on_floor"] == 0  # no order in it now
    monkeypatch.setattr(F, "fabro_lifecycle", lambda rid: "running")
    assert F.floor(now=NOW, since=NOW - 86400)["orders"][0]["state"] == "RUNNING"



def test_the_shift_view_lights_a_hall_only_while_an_order_is_in_it(plant):
    h = {x["id"]: x for x in F.floor(now=NOW, since=NOW - 86400)["halls"]}
    assert h["SWE.1"]["state"] == "history" and h["SWE.1"]["passed"] == 2  # today's numbers, no light
    assert h["SWE.2"]["state"] == "working" and h["SWE.3"]["state"] == "idle"


def test_the_order_focus_shows_only_that_orders_route(plant):
    d = F.floor(now=NOW, since=NOW - 86400, focus="RUN")  # suffix of WO-RUN
    h = {x["id"]: x for x in d["halls"]}
    assert d["focus"]["wo"] == "WO-RUN" and d["focus"]["phases_in_route"] == 2 and d["focus"]["phases_passed"] == 1
    assert (h["SWE.1"]["state"], h["SWE.2"]["state"], h["SWE.3"]["state"], h["SHIP"]["state"]) == ("done", "working", "out", "out")
    assert h["SWE.3"]["cells"] == [] and h["SWE.1"]["entered"] == 1  # this order's numbers only
    assert len(d["orders"]) == 3  # the order list stays the whole shift
    stop = {x["id"]: x for x in F.floor(now=NOW, since=NOW - 86400, focus="WO-STOP")["halls"]}
    assert stop["SWE.1"]["state"] == "stopped" and stop["SWE.2"]["state"] == "out"
    assert F.floor(now=NOW, since=NOW - 86400, focus="WO-NOPE")["focus"] is None  # unknown order: the shift view



def test_a_visit_with_every_task_valid_says_the_tool_checks_are_running(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    _order(tmp_path, "WO-CHK", [{"phase": "SWE.2", "step": I, "gate": {"decision": "PASS"}}], package=False,
           stop_after="SWE.3", visit="SWE.3", packets=[("SWE.3", "code:SWU-LL-01", "VALID", 1), ("SWE.3", "code:SWU-LL-02", "VALID", 2)])
    d = F.floor(now=NOW, since=NOW - 86400)
    a = {c["id"]: c for c in next(h for h in d["halls"] if h["id"] == "SWE.3")["cells"]}["author"]
    assert a["bar"]["done"] == a["bar"]["total"] == 2 and "tool checks" in a["bar"]["sub"] and "tool checks" in a["job"]
    assert "running the tool checks" in d["orders"][0]["note"]


def _tools(ws, rows):
    (ws / "evidence").mkdir(exist_ok=True)
    (ws / "evidence/tool-results.jsonl").write_text("".join(json.dumps(
        {"ts_utc": _iso(t), "phase": "SWE.3", "role": "swe3-author", "server": srv, "op": op,
         "result": {"status": st, "metrics": m}}) + "\n" for t, srv, op, st, m in rows))


def test_the_tool_station_shows_the_last_round_of_tool_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    ws = _order(tmp_path, "WO-T3", [{"phase": "SWE.2", "step": I, "gate": {"decision": "PASS"}}], package=False,
                stop_after="SWE.3", visit="SWE.3", packets=[("SWE.3", "code:SWU-LL-01", "VALID", 1)])
    b, c = "forge-build-mcp", "compile"
    _tools(ws, [(NOW - 200, b, c, "PASS", {"relocatable_elf": True}), (NOW - 199, b, c, "PASS", {}),
                (NOW - 198, "forge-docs-mcp", "validate_artifact", "PASS", {}), (NOW - 197, "forge-analysis-mcp", "cppcheck", "FAIL", {}),
                (NOW - 30, b, c, "PASS", {"relocatable_elf": True})])  # a second round has started
    cells = {x["id"]: x for x in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.3")["cells"]}
    t = cells["tools"]
    assert [x["id"] for x in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.3")["cells"]][:3] == \
        ["tool", "author", "tools"]
    assert t["state"] == "working" and t["bar"]["round"] == 2
    assert [s["status"] for s in t["bar"]["steps"]] == ["passed", "pending", "pending", "pending"]
    assert ["tool runs", 5] in t["counters"] and ["failed", 1] in t["counters"]
    assert cells["freeze"]["bar"] == {"kind": "waiting", "for": "the tool station"}


def test_phases_without_tools_have_no_tool_station(plant):
    ids = [c["id"] for c in next(h for h in F.floor(now=NOW, since=NOW - 86400)["halls"] if h["id"] == "SWE.2")["cells"]]
    assert "tools" not in ids


def test_a_native_order_is_on_the_floor_from_its_launch_before_any_gate(tmp_path, monkeypatch):
    """Owner 2026-11-03 ("local is not in the floor monitor?"): a native-node HAL order writes no gate log and no
    structured visit state until its first gate; its Fabro launch and tool progress make it visible at once."""
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    ws = tmp_path / "workorders" / "WO-NATIVE-HAL" / "workspace"
    (ws / ".forge-run").mkdir(parents=True)
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"work_order": "WO-NATIVE-HAL", "driver": "STM32N6 IWDG HAL",
                                                            "created_at": _iso(NOW - 120),
                                                            "phase_scope": {"stop_after": "SWE.6"}}))
    (ws / ".forge-run/fabro_run_id").write_text("01TESTRUN\n")
    assert "WO-NATIVE-HAL" in [o["wo"] for o in F.floor(now=NOW, since=NOW - 3600)["orders"]]
    old = tmp_path / "workorders" / "WO-OLD-NATIVE" / "workspace"
    (old / ".forge-run").mkdir(parents=True)
    (old / ".forge-run/manifest.json").write_text(json.dumps({"work_order": "WO-OLD-NATIVE", "driver": "x",
                                                             "created_at": _iso(NOW - 90000)}))
    (old / ".forge-run/fabro_run_id").write_text("01OLD\n")
    os.utime(old / ".forge-run/fabro_run_id", (NOW - 90000, NOW - 90000))
    assert "WO-OLD-NATIVE" not in [o["wo"] for o in F.floor(now=NOW, since=NOW - 3600)["orders"]]
