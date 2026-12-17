"""Exercise the normal Fabro CLI config and rediscover a model-free marker without its stdout receipt."""

import argparse
import hashlib
import importlib.util
import json
import os
import shlex
import socket
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from forge_factory.fabro.private_observation import ExpectedRun, capture_instance, observe_run
from forge_factory.fabro.runconfig import create_workspace, fabro_env, toml_str


def load_probe():
    path = Path(__file__).with_name("probe-private-fabro-identity.py")
    spec = importlib.util.spec_from_file_location("fabro_identity_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def configure_cli(root, primary, peer):
    home = root / "cli-home"
    settings = home / ".fabro"
    settings.mkdir(parents=True, mode=0o700)
    (settings / "settings.toml").write_text(
        '_version = 1\n[cli.target]\ntype = "http"\nurl = ' + toml_str(peer[1] + "/api/v1") + "\n"
    )
    (settings / "auth.json").write_text(json.dumps({"servers": {
        entry[1]: {"kind": "dev-token", "token": entry[2], "logged_in_at": "2026-01-01T00:00:00Z"}
        for entry in (primary, peer)
    }}))
    return home


def prepare_workspace(work, hook_marker, probe):
    hook = f"printf 'CLI_CONFIG_CONSUMED\\n' >> {shlex.quote(str(hook_marker))}"
    toml = probe.CONFIG + '\n[[run.hooks]]\nid = "cli-custody-probe"\nevent = "stage_start"\nscript = '
    toml += toml_str(hook) + '\nblocking = true\nsandbox = false\ntimeout = "5s"\n'
    create_workspace(work, {".forge-run/workflow.toml": toml, ".forge-run/marker.fabro": probe.GRAPH},
                     include_default_skills=False)
    return toml


def invoke_cli(binary, home, original, peer, work, labels, diagnostics_path):
    args = [str(binary), "run", str(work / ".forge-run/workflow.toml"), "--detach",
            "--auto-approve", "--environment", "local"]
    args.extend(arg for k, v in sorted(labels.items()) for arg in ("--label", f"{k}={v}"))
    with patch.dict(os.environ, {"PATH": "/usr/bin:/bin", "FORGE_FABRO_HOME": str(home), "FABRO_TELEMETRY": "off",
                                 "FABRO_SERVER": original[1] + "/api/v1", "LANG": "C.UTF-8"}, clear=True):
        with diagnostics_path.open("wb") as diagnostics:
            # Discard stdout. Only the authenticated observer can identify the marker afterward.
            launched = subprocess.run(args, cwd=work, env=fabro_env(), check=False, timeout=20,
                                      stdout=subprocess.DEVNULL, stderr=diagnostics)
    if launched.returncode:
        message = diagnostics_path.read_text(errors="replace")
        for entry in (original, peer):
            message = message.replace(entry[2], "[redacted]")
        raise RuntimeError(f"Disposable Fabro CLI launch refused ({launched.returncode}): {message[-500:]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    binary = args.binary.resolve(strict=True)
    probe = load_probe()
    with tempfile.TemporaryDirectory(prefix="forge-private-fabro-cli-", dir="/dev/shm") as temp, ExitStack() as stack:
        root = Path(temp)
        provider = stack.enter_context(socket.socket())
        provider.bind(("127.0.0.1", 0))
        provider.listen()
        provider.setblocking(False)
        port = provider.getsockname()[1]
        primary = stack.enter_context(probe.instance(binary, root / "primary", port))
        peer = stack.enter_context(probe.instance(binary, root / "peer", port))
        primary[3].chmod(0o700)
        private_instance = capture_instance(primary[0], primary[1], primary[3], binary, primary[5]["version"])
        home = configure_cli(root, primary, peer)
        work = root / "workspace"
        hook_marker = root / "run-config-hook.log"
        with patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}, clear=True):
            toml = prepare_workspace(work, hook_marker, probe)
        invoke_cli(binary, home, primary, peer, work, probe.LABELS, root / "cli.stderr")

        label = probe.LABELS
        expected = ExpectedRun(label["forge"], label["afo_attempt"], label["afo_agent"], label["afo_nonce"],
                               str(work), hashlib.sha256(probe.GRAPH.encode()).hexdigest())
        observed = probe.wait_for(lambda: observe_run(private_instance, expected, token=primary[2]), primary[0])

        def terminal():
            row = primary[4].get_run(observed.run_id)
            outcome = row["lifecycle"]["status"]["kind"]
            return row if outcome in {"succeeded", "failed", "dead"} else None

        finished = probe.wait_for(terminal, primary[0])
        assert finished["lifecycle"]["status"]["kind"] == "succeeded"
        calls = hook_marker.read_text().splitlines()
        assert calls and all(line == "CLI_CONFIG_CONSUMED" for line in calls)
        assert not any(finished["usage"]["tokens"].values())
        try:
            connection, _ = provider.accept()
        except BlockingIOError:
            pass
        else:
            connection.close()
            raise RuntimeError("Private CLI marker contacted the denied provider")
        own, other = primary[4].run_inventory(), peer[4].run_inventory()
        assert own.fresh() and other.fresh()
        assert [row["id"] for row in own.rows] == [observed.run_id] and not other.rows
        result = {"schema": "forge-c/private-fabro-cli-probe/1", "observed_run_id": observed.run_id,
                  "observer_used_returned_id": False, "workspace_and_graph_match": True,
                  "configured_target_is_peer": True, "explicit_target_is_original": True,
                  "original_native_runs": len(own.rows), "peer_native_runs": len(other.rows),
                  "terminal_state": "succeeded", "stage_start_hook_calls": len(calls), "provider_connections": 0,
                  "tokens": finished["usage"]["tokens"],
                  "workflow_toml_sha256": hashlib.sha256(toml.encode()).hexdigest(),
                  "workflow_graph_sha256": expected.graph_sha256,
                  "source_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()}
        with args.evidence.open("x", encoding="utf-8") as out:
            json.dump(result, out, sort_keys=True, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
