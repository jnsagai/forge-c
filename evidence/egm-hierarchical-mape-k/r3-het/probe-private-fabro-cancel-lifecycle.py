"""Observe how the pinned Fabro build reports a disposable targeted cancellation."""

import argparse
import hashlib
import importlib.util
import json
import os
import socket
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx

from forge_factory.afo.durable import Refused
from forge_factory.fabro.private_observation import ExpectedRun, capture_instance, observe_run


def load_probe():
    path = Path(__file__).with_name("probe-private-fabro-identity.py")
    spec = importlib.util.spec_from_file_location("fixture_private_fabro_identity", path)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    return fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    if {name for _, name in socket.if_nameindex()} != {"lo"} or len(Path("/proc/net/route").read_text().splitlines()) != 1:
        raise RuntimeError("Run the disposable cancellation fixture in a loopback-only network namespace")
    os.umask(0o077)
    fixture = load_probe()
    binary = args.binary.resolve(strict=True)
    graph = fixture.GRAPH.replace(json.dumps(fixture.SCRIPT), json.dumps("/usr/bin/sleep 30")).replace('timeout="10s"', 'timeout="45s"')
    with tempfile.TemporaryDirectory(prefix="forge-private-cancel-state-", dir="/dev/shm") as temp, ExitStack() as stack:
        root = Path(temp)
        denied = stack.enter_context(socket.socket())
        denied.bind(("127.0.0.1", 0))
        primary = stack.enter_context(fixture.instance(binary, root / "primary", denied.getsockname()[1]))
        peer = stack.enter_context(fixture.instance(binary, root / "peer", denied.getsockname()[1]))
        original = capture_instance(primary[0], primary[1], primary[3], binary, primary[5]["version"])

        def api(server):
            return stack.enter_context(httpx.Client(base_url=server[1], timeout=3, trust_env=False,
                                                     headers={"Authorization": f"Bearer {server[2]}"}))

        work = root / "long-work"
        original_api, peer_api = api(primary), api(peer)
        with patch.object(fixture, "GRAPH", graph):
            _, run_id = fixture.marker(original_api, work)
        peer_graph = graph.replace("/usr/bin/sleep 30", "/usr/bin/sleep 4")
        with patch.object(fixture, "GRAPH", peer_graph):
            _, peer_id = fixture.marker(peer_api, root / "peer-work")
        assert original_api.post(f"/api/v1/runs/{run_id}/start").is_success
        assert peer_api.post(f"/api/v1/runs/{peer_id}/start").is_success
        labels = fixture.LABELS
        expected = ExpectedRun(labels["forge"], labels["afo_attempt"], labels["afo_agent"], labels["afo_nonce"],
                               str(work), hashlib.sha256(graph.encode("utf-8")).hexdigest())

        def raw_status(server, native_id):
            return server[4].get_run(native_id)["lifecycle"]["status"]["kind"]

        fixture.wait_for(lambda: raw_status(primary, run_id) == "running", primary[0])
        before = observe_run(original, expected, token=primary[2], returned_id=run_id)
        assert before.native_state == "running"
        fixture.wait_for(lambda: raw_status(peer, peer_id) == "running", peer[0])
        response = primary[4].cancel(run_id)
        assert 200 <= response <= 299

        def terminal():
            found = raw_status(primary, run_id)
            return found if found in {"cancelled", "canceled", "failed", "dead", "succeeded"} else None

        final = fixture.wait_for(terminal, primary[0])
        survived = fixture.wait_for(lambda: raw_status(peer, peer_id) == "succeeded", peer[0])
        try:
            verified = observe_run(original, expected, token=primary[2], returned_id=run_id)
        except Refused as exc:
            private_observer = {"refusal": exc.code}
        else:
            private_observer = {"observed_kind": verified.native_state if verified is not None else None}
        tokens = primary[4].get_run(run_id)["usage"]["tokens"]
        assert not any(tokens.values()) and final != "succeeded" and survived
        result = {"schema": "forge-c/private-fabro-cancel-lifecycle-probe/1", "version": primary[5]["version"],
                  "binary_sha256": original.executable_sha256, "active_before": before.native_state,
                  "cancel_ack_http": response, "raw_terminal_kind": final, "phase_a_observer": private_observer,
                  "peer_running_before_cancel": True, "peer_succeeded": survived,
                  "raw_terminal_reason": primary[4].get_run(run_id)["lifecycle"]["status"].get("reason"), "tokens": tokens}
        with args.evidence.open("x", encoding="utf-8") as out:
            json.dump(result, out, sort_keys=True, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
