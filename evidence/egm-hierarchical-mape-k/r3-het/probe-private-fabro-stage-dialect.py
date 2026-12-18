"""Discover the pinned Fabro's running script-stage metadata in a disposable venue."""

import argparse
import hashlib
import importlib.util
import json
import os
import shlex
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import httpx

from forge_factory.afo.durable import Refused
from forge_factory.fabro.private_observation import (ExpectedRun, capture_instance, capture_stage_process, observe_active_script_stage,
                                                    observe_active_stage_process, observe_run, project_current_script_stage)
from forge_factory.lrtx import provider_process


STAGE_PROGRAM = '''
import json, os, time
from pathlib import Path

ready = Path("marker-ready.json")
temporary = ready.with_suffix(".pending")
temporary.write_text(json.dumps({"pid": os.getpid()}))
temporary.replace(ready)
deadline = time.monotonic() + 40
while not Path("marker-release").is_file():
    if time.monotonic() >= deadline:
        raise TimeoutError("Disposable stage marker was not released")
    time.sleep(0.05)
'''


def load_marker_probe():
    path = Path(__file__).with_name("probe-private-fabro-identity.py")
    spec = importlib.util.spec_from_file_location("marker_fixture", path)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    command = shlex.join(["/usr/bin/python3", "-c", STAGE_PROGRAM])
    probe.GRAPH = probe.GRAPH.replace(json.dumps(probe.SCRIPT), json.dumps(command)).replace('timeout="10s"', 'timeout="45s"')
    return probe


def lineage(pid):
    ancestors = []
    for _ in range(32):
        if pid <= 1:
            return ancestors
        start = provider_process.identity(pid)
        status = Path(f"/proc/{pid}/status").read_text().splitlines()
        parent = int(next(row.split()[1] for row in status if row.startswith("PPid:")))
        end = provider_process.identity(pid)
        assert start and end and start["start_ticks"] == end["start_ticks"] and start["state"] != "Z"
        ancestors.append({"pid": pid, "start_ticks": start["start_ticks"], "parent_pid": parent})
        pid = parent
    raise AssertionError("Disposable process ancestry exceeded its bound")


def stage_events(api, run_id):
    response = api.get(f"/api/v1/runs/{run_id}/events", params={"since_seq": 1, "order": "asc", "limit": 100})
    response.raise_for_status()
    result = response.json()
    events = result["data"]
    assert result["meta"]["has_more"] is False and len(events) < 100
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert all(event["run_id"] == run_id for event in events)
    return events


def event_metadata(events):
    return [{"seq": event["seq"], "event": event["event"], "node_id": event.get("node_id"),
             "stage_id": event.get("stage_id"),
             "property_keys": sorted(event["properties"]) if isinstance(event.get("properties"), dict) else None,
             "transition_values": {name: event["properties"][name] for name in ("resume", "attempt", "graph_visit", "max_attempts")
                                   if isinstance(event.get("properties"), dict) and name in event["properties"]
                                   and (event["properties"][name] is None or type(event["properties"][name]) in (bool, int))}}
            for event in events]


def must_refuse(events, run_id):
    try:
        project_current_script_stage(events, run_id=run_id, node="marker", stage="marker@1")
    except Refused as exc:
        assert exc.code == "PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN"
    else:
        raise AssertionError("An ineligible native event stream produced a current stage")


def must_refuse_observation(instance, expected, token, run_id, reason):
    try:
        observe_active_script_stage(instance, expected, token=token, returned_id=run_id, node="marker", stage="marker@1")
    except Refused as exc:
        assert exc.code == reason
    else:
        raise AssertionError("An ineligible authenticated observation produced a current stage")


def must_refuse_process(instance, expected, token, run_id, process):
    try:
        observe_active_stage_process(instance, expected, process, token=token, returned_id=run_id, node="marker", stage="marker@1")
    except Refused as exc:
        assert exc.code == "PRIVATE_FABRO_ACTIVE_STAGE_AUTHORITY_UNPROVEN"
    else:
        raise AssertionError("An ineligible process produced an authenticated stage observation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    assert os.geteuid() and {name for _, name in socket.if_nameindex()} == {"lo"}
    assert len(Path("/proc/net/route").read_text().splitlines()) == 1
    probe = load_marker_probe()
    binary = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="forge-stage-dialect-", dir="/dev/shm") as temp, ExitStack() as stack:
        root = Path(temp)
        provider = stack.enter_context(socket.socket())
        provider.bind(("127.0.0.1", 0))
        provider.listen()
        provider.setblocking(False)
        servers = [stack.enter_context(probe.instance(binary, root / name, provider.getsockname()[1])) for name in ("one", "two")]
        apis = [stack.enter_context(httpx.Client(base_url=row[1], timeout=3, trust_env=False,
                                               headers={"Authorization": f"Bearer {row[2]}"})) for row in servers]
        workspaces = [root / name for name in ("workspace-one", "workspace-two")]
        run_ids = [probe.marker(api, work)[1] for api, work in zip(apis, workspaces, strict=True)]
        for api, run_id in zip(apis, run_ids, strict=True):
            api.post(f"/api/v1/runs/{run_id}/start").raise_for_status()
        ready = [probe.wait_for(lambda: (work / "marker-ready.json").is_file(), row[0])
                 for work, row in zip(workspaces, servers, strict=True)]
        assert all(ready)
        marker_pids = [json.loads((work / "marker-ready.json").read_text())["pid"] for work in workspaces]
        ancestry = [lineage(pid) for pid in marker_pids]
        process_pins = [capture_stage_process(pid, workspace) for pid, workspace in zip(marker_pids, workspaces, strict=True)]
        graph_sha = hashlib.sha256(probe.GRAPH.encode()).hexdigest()
        reports = []
        scopes = []
        for index, (server, api, work, run_id) in enumerate(zip(servers, apis, workspaces, run_ids, strict=True)):
            captured = capture_instance(server[0], server[1], server[3], binary, server[5]["version"])
            expected = ExpectedRun(probe.LABELS["forge"], probe.LABELS["afo_attempt"], probe.LABELS["afo_agent"],
                                   probe.LABELS["afo_nonce"], str(work), graph_sha)
            scopes.append((captured, expected))
            observed = observe_run(captured, expected, token=server[2], returned_id=run_id)
            assert observed is not None and observed.native_state == "running"
            raw_active = stage_events(api, run_id)
            projection = project_current_script_stage(raw_active, run_id=run_id, node="marker", stage="marker@1")
            must_refuse(raw_active, run_ids[1-index])
            authorized = []

            def authorize():
                authorized.append(True)

            active_observation = observe_active_script_stage(captured, expected, token=server[2], returned_id=run_id,
                                                             node="marker", stage="marker@1", authorize_read=authorize)
            assert active_observation.run.instance == captured and active_observation.run.run_id == run_id
            assert active_observation.run.native_state == "running" and active_observation.projection == projection
            assert authorized == [True, True]
            must_refuse_observation(captured, expected, server[2], run_ids[1-index], "PRIVATE_FABRO_RUN_MISMATCH")
            observed_process = observe_active_stage_process(captured, expected, process_pins[index], token=server[2], returned_id=run_id,
                                                            node="marker", stage="marker@1", authorize_read=authorize)
            assert observed_process.process == process_pins[index] and observed_process.stage.projection == projection
            assert observed_process.stage.run.instance == captured and authorized == [True] * 4
            must_refuse_process(captured, expected, server[2], run_id, process_pins[1-index])
            active = event_metadata(raw_active)
            assert any(row["event"] == "command.started" and row["stage_id"] == "marker@1" for row in active)
            assert not any(row["event"] == "command.completed" and row["stage_id"] == "marker@1" for row in active)
            pids = {row["pid"] for row in ancestry[index]}
            assert servers[index][0].pid in pids and servers[1-index][0].pid not in pids
            reports.append({"version": captured.version, "run_id": run_id, "state": observed.native_state,
                            "events_while_active": active, "active_event_projection": projection, "peer_projection_refused": True,
                            "authenticated_active_observation": True, "authority_checks": 2,
                            "authenticated_peer_refused": True,
                            "process_observation": {"ancestry_sha256": observed_process.ancestry_sha256,
                                                    "command_sha256": process_pins[index].command_sha256, "authority_checks": 2},
                            "peer_process_refused": True,
                            "original_server_in_marker_ancestry": True,
                            "peer_server_in_marker_ancestry": False})
        ordinary = subprocess.Popen(["/usr/bin/python3", "-c", "import time; time.sleep(15)"], cwd=workspaces[0])
        try:
            ordinary_pids = {row["pid"] for row in lineage(ordinary.pid)}
            assert all(server[0].pid not in ordinary_pids for server in servers)
            ordinary_pin = capture_stage_process(ordinary.pid, workspaces[0])
            must_refuse_process(scopes[0][0], scopes[0][1], servers[0][2], run_ids[0], ordinary_pin)
        finally:
            ordinary.terminate()
            ordinary.wait(timeout=5)
        for work in workspaces:
            (work / "marker-release").touch()
        for entry, api, run_id, report, scope, process_pin in zip(servers, apis, run_ids, reports, scopes, process_pins, strict=True):
            def finished():
                row = entry[4].get_run(run_id)
                return row if row["lifecycle"]["status"]["kind"] in ("succeeded", "failed") else None

            terminal = probe.wait_for(finished, entry[0])
            assert terminal["lifecycle"]["status"]["kind"] == "succeeded" and not any(terminal["usage"]["tokens"].values())
            raw_terminal = stage_events(api, run_id)
            must_refuse(raw_terminal, run_id)
            must_refuse_observation(scope[0], scope[1], entry[2], run_id, "PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")
            must_refuse_process(scope[0], scope[1], entry[2], run_id, process_pin)
            report["terminal_events"] = event_metadata(raw_terminal)
            report["terminal_projection_refused"] = True
            report["authenticated_terminal_refused"] = True
            report["exited_stage_process_refused"] = True
            report["tokens"] = terminal["usage"]["tokens"]
        try:
            connection, _ = provider.accept()
        except BlockingIOError:
            pass
        else:
            connection.close()
            raise AssertionError("Disposable markers connected to the denied provider")
        result = {"schema": "forge-c/private-fabro-stage-dialect/1", "source_revision": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], text=True).strip(), "graph_sha256": graph_sha,
                  "scope": "synthetic markers in two disposable local Fabro instances",
                  "ordinary_process_in_server_ancestry": False, "ordinary_workspace_process_refused": True,
                  "provider_connections": 0, "runs": reports}
        with args.evidence.open("x", encoding="utf-8") as output:
            json.dump(result, output, sort_keys=True, indent=2)
            output.write("\n")


if __name__ == "__main__":
    main()
