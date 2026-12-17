"""Probe two disposable local Fabro instances and one model-free marker per instance."""

import argparse
import hashlib
import json
import os
import secrets
import shlex
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import httpx

from forge_factory.fabro.client import FabroClient
from forge_factory.lrtx.stack import fabro_config


STAGE_PROGRAM = '''
import json, os
from pathlib import Path

parents = []
pid = os.getppid()
while pid > 1 and len(parents) < 16:
    parents.append(pid)
    status = Path(f"/proc/{pid}/status").read_text().splitlines()
    pid = int(next(line.split()[1] for line in status if line.startswith("PPid:")))
values = {name: os.environ.get(name) for name in ("FABRO_RUN_ID", "FABRO_NODE_ID", "FABRO_STAGE_ID")}
Path("marker-receipt.json").write_text(json.dumps({"parents": parents, "ids": values}))
'''
SCRIPT = shlex.join(["/usr/bin/python3", "-c", STAGE_PROGRAM])
GRAPH = '''digraph marker {
  graph [goal="Private Fabro observation probe", max_visits="1"]
  start [shape=Mdiamond]
  marker [shape=parallelogram, script=SCRIPT_VALUE, timeout="10s"]
  exit [shape=Msquare]
  start -> marker -> exit
}
'''.replace("SCRIPT_VALUE", json.dumps(SCRIPT))
CONFIG = '''_version = 1
[workflow]
graph = "marker.fabro"
[run]
goal = "Private Fabro observation probe"
[run.model]
name = "fixture-only"
provider = "ollama"
[run.environment]
id = "local"
'''
LABELS = {"forge": "private-observation-probe", "afo_attempt": "probe-attempt",
          "afo_agent": "probe-job", "afo_nonce": "probe-fixed-marker"}


def unused_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


def wait_for(predicate, child):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("Private Fabro process exited")
        value = predicate()
        if value:
            return value
        time.sleep(0.10)
    raise TimeoutError("Private Fabro observation deadline")


def open_sqlite_identity(child, storage):
    databases = {}
    for descriptor in Path(f"/proc/{child.pid}/fd").iterdir():
        try:
            path = descriptor.readlink()
            if not path.is_relative_to(storage) or not path.is_file():
                continue
            with path.open("rb") as opened:
                if opened.read(16) == b"SQLite format 3\0":
                    info = os.fstat(opened.fileno())
                    held = descriptor.stat()
                    assert (info.st_dev, info.st_ino) == (held.st_dev, held.st_ino)
                    databases[str(path.relative_to(storage))] = (info.st_dev, info.st_ino)
        except FileNotFoundError:
            # Fabro can close transient transport descriptors during the census.
            continue
    assert len(databases) == 1, tuple(databases)
    return next(iter(databases.items()))


def owned_listener(child, endpoint):
    process = Path(f"/proc/{child.pid}")
    port = int(endpoint.rsplit(":", 1)[1])
    local = f"0100007F:{port:04X}"
    rows = (process / "net/tcp").read_text().splitlines()[1:]
    listeners = [row[9] for raw in rows if (row := raw.split())[1] == local and row[3] == "0A"]
    assert len(listeners) == 1, listeners
    target = f"socket:[{listeners[0]}]"
    for descriptor in (process / "fd").iterdir():
        try:
            if os.readlink(descriptor) == target:
                return listeners[0]
        except FileNotFoundError:
            continue
    raise ValueError("Private Fabro process did not own the registered listener")


@contextmanager
def instance(binary, root, denied_provider_port):
    root.mkdir(mode=0o700)
    storage = root / "fabro/storage"
    (storage / "objects").mkdir(parents=True)
    temp = root / "tmp"
    temp.mkdir()
    config = root / "fabro/settings.toml"
    port = unused_port()
    base = f"http://127.0.0.1:{port}"
    config.write_text(fabro_config({"root": root, "ports": {"fabro": port, "gateway": denied_provider_port},
                                   "profile": {"id": "model-free-probe", "models": {
                                       "allowed": ["fixture-only"], "default": "fixture-only"}}}))
    token = "fabro_dev_" + secrets.token_hex(32)
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": str(temp),
           "FABRO_NO_UPGRADE_CHECK": "1", "FABRO_TELEMETRY": "off",
           "SESSION_SECRET": secrets.token_hex(32), "FABRO_DEV_TOKEN": token}
    (storage / "server.env").write_text(f'SESSION_SECRET={env["SESSION_SECRET"]}\nFABRO_DEV_TOKEN={token}\n')
    with (root / "server.log").open("wb") as log:
        child = subprocess.Popen([str(binary), "server", "start", "--foreground", "--no-web",
                                  "--no-upgrade-check", "--config", str(config), "--storage-dir", str(storage),
                                  "--bind", f"127.0.0.1:{port}", "--max-concurrent-runs", "1"],
                                 cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            with FabroClient(base, token=token, timeout=1) as observer:
                wait_for(observer.health, child)
                info = observer.system_info()
                if Path(info["storage_dir"]).resolve() != storage.resolve():
                    raise ValueError("Fabro reported a foreign storage root")
                yield child, base, token, storage, observer, info
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


def marker(api, work):
    work.mkdir(mode=0o700)
    version = api.post("/api/v1/workflow-versions", json={"entrypoint": "marker.fabro", "files": {
        "marker.toml": CONFIG, "marker.fabro": GRAPH}, "workflow_dependencies": {}})
    if version.is_error:
        raise ValueError(f"Marker registration refused ({version.status_code}): {version.text[:600]}")
    version_id = version.json()["workflow_version_id"]
    run = api.post("/api/v1/runs", json={"workflow_version_id": version_id,
                   "target": {"kind": "folder", "path": str(work)},
                   "args": {"labels": LABELS, "auto_approve": True}, "environment_id": "local"})
    if run.is_error:
        raise ValueError(f"Marker submission refused ({run.status_code}): {run.text[:600]}")
    return version_id, run.json()["id"]


def inspect(observer, run_id, work, version_id):
    row = observer.get_run(run_id)
    inventory = observer.run_inventory(include_archived=True)
    matches = [item for item in inventory.rows if item["labels"] == LABELS]
    assert inventory.fresh() and len(matches) == 1 and matches[0]["id"] == run_id
    assert row["source_directory"] == str(work) and row["labels"] == LABELS
    return {"run_id": run_id, "workflow_version_requested": version_id,
            "observed_workflow": row["workflow"], "source_directory_matches": True,
            "labels_match": True, "inventory_complete": inventory.complete,
            "inventory_matches": len(matches), "lifecycle": row["lifecycle"]["status"]["kind"],
            "usage": row["usage"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    binary = args.binary.resolve(strict=True)
    with binary.open("rb") as executable:
        binary_sha256 = hashlib.file_digest(executable, "sha256").hexdigest()
    with tempfile.TemporaryDirectory(prefix="forge-private-fabro-identity-", dir="/dev/shm") as temp, ExitStack() as stack:
        root = Path(temp)
        provider = stack.enter_context(socket.socket())
        provider.bind(("127.0.0.1", 0))
        provider.listen()
        provider.setblocking(False)
        provider_port = provider.getsockname()[1]
        one = stack.enter_context(instance(binary, root / "one", provider_port))
        two = stack.enter_context(instance(binary, root / "two", provider_port))
        for endpoint, foreign_token in ((one[1], two[2]), (two[1], one[2])):
            with httpx.Client(base_url=endpoint, timeout=2, trust_env=False) as wrong:
                assert wrong.get("/api/v1/runs", headers={"Authorization": f"Bearer {foreign_token}"}).status_code == 401
        apis = [stack.enter_context(httpx.Client(base_url=item[1], timeout=3, trust_env=False,
                                                headers={"Authorization": f"Bearer {item[2]}"})) for item in (one, two)]
        versions_and_runs = [marker(api, root / name) for api, name in zip(apis, ("workspace-one", "workspace-two"), strict=True)]
        first_version, first_run = versions_and_runs[0]
        second_version, second_run = versions_and_runs[1]
        assert first_run != second_run and first_version == second_version
        assert apis[0].get(f"/api/v1/runs/{second_run}").status_code == 404
        assert apis[1].get(f"/api/v1/runs/{first_run}").status_code == 404
        graphs = [api.get(f"/api/v1/runs/{run_id}/graph/source")
                  for api, (_, run_id) in zip(apis, versions_and_runs, strict=True)]
        assert all(result.status_code == 200 and result.text == GRAPH for result in graphs), [
            (result.status_code, result.text[:300]) for result in graphs]
        databases = [open_sqlite_identity(item[0], item[3]) for item in (one, two)]
        assert databases[0][1] != databases[1][1]
        listeners = [owned_listener(*item[:2]) for item in (one, two)]
        assert listeners[0] != listeners[1]
        report = {"schema": "forge-c/private-fabro-observation-probe/1",
                  "scope": "disposable script marker and inventory, no product order or inference",
                  "binary_sha256": binary_sha256, "graph_source_sha256": hashlib.sha256(GRAPH.encode()).hexdigest(),
                  "git_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                  "wrong_credentials_http": 401, "foreign_run_on_correctly_authenticated_peer_http": 404,
                  "same_labels_on_both_servers": True, "same_workflow_version_on_both_servers": True,
                  "distinct_private_storage_roots": one[3] != two[3], "distinct_server_processes": one[0].pid != two[0].pid,
                  "sqlite_relative_names": [item[0] for item in databases], "distinct_open_sqlite_inodes": True,
                  "distinct_owned_listeners": True,
                  "instances": []}
        for entry, (version_id, run_id), name in zip((one, two), versions_and_runs, ("workspace-one", "workspace-two"), strict=True):
            row = inspect(entry[4], run_id, root / name, version_id)
            row.update({"server_version": entry[5]["version"], "storage_engine": entry[5]["storage_engine"]})
            report["instances"].append(row)
        assert all(row["lifecycle"] == "submitted" for row in report["instances"]), report["instances"]
        start = apis[0].post(f"/api/v1/runs/{first_run}/start")
        if start.is_error:
            raise ValueError(f"Marker start refused ({start.status_code}): {start.text[:600]}")

        def terminal():
            row = one[4].get_run(first_run)
            status = row["lifecycle"]["status"]["kind"]
            return row if status in {"succeeded", "failed", "cancelled", "denied"} else None

        finished = wait_for(terminal, one[0])
        other = two[4].get_run(second_run)
        status = finished["lifecycle"]["status"]["kind"]
        events = one[4].events(first_run)
        event_kinds = sorted({event["event"] for event in events})
        stages = sorted({event["stage_id"] for event in events if event.get("stage_id")})
        assert status == "succeeded", (status, event_kinds)
        assert other["lifecycle"]["status"]["kind"] == "submitted"
        assert not any(finished["usage"]["tokens"].values())
        assert [open_sqlite_identity(item[0], item[3]) for item in (one, two)] == databases
        assert [owned_listener(*item[:2]) for item in (one, two)] == listeners
        try:
            connection, _ = provider.accept()
        except BlockingIOError:
            pass
        else:
            connection.close()
            raise RuntimeError("Private marker connected to the denied provider")
        stage = json.loads((root / "workspace-one/marker-receipt.json").read_text())
        report["marker_execution"] = {"native_terminal": status, "event_kinds": event_kinds,
                                      "other_instance_lifecycle": other["lifecycle"]["status"]["kind"],
                                      "tokens": finished["usage"]["tokens"], "provider_connections": 0,
                                      "observed_stage_ids": stages,
                                      "stage_run_id_present": stage["ids"]["FABRO_RUN_ID"] is not None,
                                      "stage_run_id_matches": stage["ids"]["FABRO_RUN_ID"] == first_run,
                                      "stage_node_id": stage["ids"]["FABRO_NODE_ID"],
                                      "stage_environment_id": stage["ids"]["FABRO_STAGE_ID"],
                                      "server_is_stage_ancestor": one[0].pid in stage["parents"],
                                      "peer_is_stage_ancestor": two[0].pid in stage["parents"]}
        with args.evidence.open("x", encoding="utf-8") as out:
            json.dump(report, out, sort_keys=True, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
