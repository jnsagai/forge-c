"""Prepare a real sealed intake-only SWE.3 pilot without invoking Fabro or either model."""

import argparse
import json
import os
import shutil
import socket
import tempfile
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from forge_factory.common import sha256_file
from forge_factory.fabro.runconfig import render_run_toml
from forge_factory.lrtx import profile, swe3_order, swe3_phase
from forge_factory.lrtx.swe3_handoff import accepted_architecture
from forge_factory.lrtx.swe3_sources import open_sources
from forge_factory.workflow.builder import binding_for
from forge_factory.workorder import factory_revision


def pilot_pair(order):
    operations = {}
    for unit in order["units"]:
        layer = unit["component"].split("_", 1)[0]
        if unit["operations"]:
            operations.setdefault(layer, unit["operations"][0]["operation"])
    return tuple(sorted(operations[layer] for layer in ("HAL", "LL")))


def copy_input_snapshot(architecture, root):
    inputs = root / "inputs"
    inputs.mkdir(mode=0o700)
    accepted = accepted_architecture(architecture)
    upstream = architecture.parent.parent / accepted["source"]["order"]
    snapshot = inputs / architecture.parent.name / "architecture"
    shutil.copytree(architecture, snapshot, symlinks=True)
    for folder in ("workspace", "delivered"):
        shutil.copytree(upstream / folder, inputs / upstream.name / folder, symlinks=True)
    for path in (inputs, *inputs.rglob("*")):
        if path.is_symlink():
            raise RuntimeError("Archive rehearsal requires a link-free input snapshot")
        if path.is_dir():
            path.chmod(0o700)
    return snapshot


def run_probe(archive, architecture, profile_id, root, port, tool_path, plantuml=None):
    archived = swe3_order.load_order(archive)
    pilot = pilot_pair(archived)
    work_order = "PRIVATE-INTAKE-SEAL-PROBE"
    worker = root / ("forge-het-managed-" + "1" * 32)
    for folder in (root / "workorders", root / "authority", worker, worker / "preflight"):
        folder.mkdir(mode=0o700)
    architecture = copy_input_snapshot(architecture, root)
    if plantuml is not None:
        toolchain = root / "data/toolchains/plantuml"
        toolchain.mkdir(mode=0o700, parents=True)
        shutil.copyfile(plantuml, toolchain / plantuml.name)
    environment = {"PATH": tool_path, "FORGE_STATE_DIR": str(root), "FORGE_DATA_ROOT": str(root / "data"),
                   "FORGE_LRTX_GATEWAY_URL": f"http://127.0.0.1:{port}",
                   "FORGE_OPERATIONS_INTENT": str(root / "authority/operations.json")}
    with patch.dict(os.environ, environment, clear=True):
        source = factory_revision(require_observed=True)
        assert not source["dirty"]
        approved_profile = profile.load(profile_id)
        workspace, toml = swe3_order.prepare(work_order, architecture, profile_id,
                                             pilot=pilot, through="intake", preflight_root=worker)
        detail = workspace.parent / "detailed-design"
        order = swe3_order.load_order(detail)
        assert order["architecture"] == str(architecture)
        bundle = open_sources(architecture, Path(order["source"]))
        assert bundle["handoff"]["receipt_sha256"] == order["input_receipt"]
        assert swe3_order.selected_units(bundle["units"], pilot) == order["units"]
        assert order["pilot_operations"] == list(pilot) and order["through"] == "intake"
        assert order["input_receipt"] == archived["input_receipt"] and order["profile_sha256"] == approved_profile["_sha256"]
        assert order["preflight"]["output"] == str(worker / "preflight")
        graph, nodes = swe3_order.graph(detail, profile_id, through="intake", private_preflight=True)
        graph_path = workspace / ".forge-run/workflow.fabro"
        binding_path = workspace / ".forge-run/binding.json"
        manifest_path = workspace / ".forge-run/manifest.json"
        binding = binding_for(work_order, str(workspace), nodes)
        expected_toml = render_run_toml("workflow.fabro", order["display_title"], binding_path,
                                       model=order["roles"]["author"], provider=approved_profile["provider"],
                                       binding_id=binding.binding_id)
        assert list(nodes) == ["intake"] and graph_path.read_bytes() == graph.encode()
        assert toml.read_bytes() == expected_toml.encode()
        assert json.loads(binding_path.read_bytes()) == asdict(binding)
        manifest = json.loads(manifest_path.read_bytes())
        assert manifest["swe3_design_first"] == {"input_receipt": order["input_receipt"], "qualification_only": True}
        assert manifest["factory_revision"]["commit"] == source["commit"] and not manifest["factory_revision"]["dirty"]
        with patch.dict(os.environ, {"FORGE_LRTX_GATEWAY_URL": "http://127.0.0.1:1"}):
            changed, _ = swe3_order.graph(detail, profile_id, through="intake", private_preflight=True)
            assert graph.encode() != changed.encode()
        report = {"schema": "forge-c/private-prepared-intake-probe/1", "source_revision": source["commit"],
                "scope": "prepared sealed pilot through intake", "pilot_operations": list(pilot),
                "work_order": order["work_order"], "order_sha256": order["order_sha256"],
                "input_receipt": order["input_receipt"], "profile": profile_id, "profile_sha256": order["profile_sha256"],
                "generated_nodes": list(nodes), "qualification_only": True, "graph_changes_on_gateway_override": True,
                "accepted_input_snapshot_reopened": True,
                "files": {name: sha256_file(path) for name, path in {
                    "order": detail / "order.json", "graph": graph_path, "toml": toml,
                    "hook_binding": binding_path, "workspace_manifest": manifest_path}.items()},
                "fabro_calls": 0}
        if plantuml is not None:
            assert swe3_phase.main([str(detail), "intake", "--private-preflight"]) == 0
            receipt = json.loads((detail / "stages/intake.json").read_bytes())
            status = json.loads((detail / "status.json").read_bytes())
            history = json.loads((detail / "floor-progress.json").read_bytes())
            assert receipt["order"] == order["order_sha256"] and receipt["evidence"]["swe2"] == order["input_receipt"]
            assert receipt["sha256"] == swe3_order.identity(receipt["evidence"])
            assert status["state"] == history["intake"]["state"] == "STAGE_COMPLETE"
            assert not (detail / "stages/handoff.json").exists()
            preflight = receipt["evidence"]["runtime_preflight"]
            assert sorted(preflight["checks"]) == [
                f"{role}/{check}" for role in ("swe3-author", "swe3-inspector") for check in ("defensive_c", "unit_plantuml")
            ]
            report["direct_intake"] = {"stage_receipt": receipt["sha256"], "state": status["state"],
                                       "checks": preflight["checks"], "plantuml_sha256": sha256_file(plantuml),
                                       "clang_sha256": sha256_file(Path(shutil.which("clang")))}
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--architecture", type=Path, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--plantuml", type=Path, help="Run the native intake stage directly with this local jar")
    parser.add_argument("--tool-path", default=os.defpath, help="Explicit PATH used by the private order")
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="forge-private-prepared-intake-", dir="/dev/shm") as temp, socket.socket() as denied:
        denied.bind(("127.0.0.1", 0))
        denied.listen()
        denied.setblocking(False)
        report = run_probe(args.archive.resolve(strict=True), args.architecture.resolve(strict=True), args.profile, Path(temp),
                           denied.getsockname()[1], args.tool_path,
                           args.plantuml.resolve(strict=True) if args.plantuml else None)
        try:
            connection, _ = denied.accept()
        except BlockingIOError:
            pass
        else:
            connection.close()
            raise RuntimeError("Private preparation contacted the denied provider")
        report["provider_connections"] = 0
        with args.evidence.open("x", encoding="utf-8") as out:
            json.dump(report, out, sort_keys=True, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
