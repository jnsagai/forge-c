"""Check the established Plant Floor controls against an aligned SWE.2 order."""
import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread

from forge_factory.lrtx import floor_api, progress_api, swe2_acceptance
from forge_factory.lrtx import swe2_aligned as pilot


def test_managed_swe2_order_uses_floor_control_and_verified_counts(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("FORGE_FLOOR_LINES", raising=False)
    wo = "WO-F014-SWE2-SPI-TEST"
    run = tmp_path / "workorders" / wo / "architecture"
    checks, scopes, _, _ = pilot.checklist()
    policy = swe2_acceptance.profile(checks, scopes)
    swe2_acceptance.register(run, policy, {"order": "WO-SWE1"}, "sealed-inputs")
    pilot.status(run, state="INSPECTING", scope="HAL_SPI", progress={"judged": 11, "passed": 10, "total": 73})
    floor = floor_api.floor(focus=wo)
    assert floor["focus"]["wo"] == wo
    hall = next(row for row in floor["halls"] if row["id"] == "SWE.2")
    cell = next(row for row in hall["cells"] if row["id"] == "inspector")
    assert cell["bar"]["done"] == 11 and cell["bar"]["total"] == 73
    with ThreadingHTTPServer(("127.0.0.1", 0), progress_api.Handler) as http:
        server = Thread(target=http.serve_forever, daemon=True)
        server.start()
        conn = HTTPConnection("127.0.0.1", http.server_port, timeout=5)
        path = f"/partial-inspection.json?line=local&order={wo}"
        try:
            conn.request("GET", path)
            reply = conn.getresponse()
            assert reply.status == 200
            assert json.loads(reply.read())["settings"]["manual_rework"] is False
            headers = {"Content-Type": "application/json", "X-Forge-Control": "partial-inspection",
                       "Origin": f"http://127.0.0.1:{http.server_port}"}
            conn.request("POST", path, json.dumps({"action": "configure", "revision": 0, "enabled": True,
                                                  "manual_rework": True}), headers)
            reply = conn.getresponse()
            assert reply.status == 200
            assert json.loads(reply.read())["settings"]["manual_rework"] is True
        finally:
            conn.close()
            http.shutdown()
            server.join(timeout=5)


def test_watchdog_waits_for_worker_loss_and_refuses_unverified_checkpoint(tmp_path, monkeypatch):
    run = tmp_path / "architecture"
    checks, scopes, _, _ = pilot.checklist()
    swe2_acceptance.register(run, swe2_acceptance.profile(checks, scopes), {"order": "WO-SWE1"}, "inputs")
    assert swe2_acceptance.watchdog(run)["state"] == "WORKER_ACTIVE"
    assert not (run / swe2_acceptance.FINAL).exists()
    monkeypatch.setattr(swe2_acceptance, "worker_identity", lambda *_: None)
    (run / "review-checkpoint.json").write_text("{}")
    assert swe2_acceptance.watchdog(run)["state"] == "RECOVERY_REQUIRED"
    report = swe2_acceptance.read(run / swe2_acceptance.FINAL)
    assert report["recovery"]["action"] == "RETRY_FROM_FROZEN_SWE1"
    assert report["phase_outcome"] == "INFRASTRUCTURE_INTERRUPTED"
    assert swe2_acceptance.watchdog(run)["state"] == "SETTLED"


def test_swe2_shift_keeps_workflow_cells_when_several_orders_enter(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    checks, scopes, _, _ = pilot.checklist()
    policy = swe2_acceptance.profile(checks, scopes)
    first, second = [tmp_path / "workorders" / f"WO-F014-SWE2-SPI-{n}" / "architecture" for n in (1, 2)]
    for run in (first, second):
        swe2_acceptance.register(run, policy, {"order": "WO-SWE1"}, "sealed-inputs")
        pilot.status(run, state="AUTHORING")

    def selected_order(focus=None):
        hall = next(row for row in floor_api.floor(focus=focus)["halls"] if row["id"] == "SWE.2")
        progress = hall["swe2_progress"]
        assert [cell["id"] for cell in progress["cells"]] == list(pilot.swe2_progress.STEPS)
        return progress["order"]

    assert selected_order() == second.parent.name
    swe2_acceptance.write(second / swe2_acceptance.FINAL, {"phase_outcome": "BLOCKED"})
    assert selected_order() == first.parent.name
    swe2_acceptance.write(first / swe2_acceptance.FINAL, {"phase_outcome": "BLOCKED"})
    assert selected_order() == second.parent.name
    assert selected_order(first.parent.name) == first.parent.name
