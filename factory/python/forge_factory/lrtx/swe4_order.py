"""Admit a staged SWE.4 order from a verified, non-pilot SWE.3 handoff."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

from ..common import REPO_ROOT, sha256_bytes, sha256_file, state_dir, utc_now
from ..fabro.runconfig import create_workspace, write_run
from ..workflow.builder import binding_for
from ..workflow.scaffold import scaffold
from . import profile, swe4, swe4_staged
from .swe2_acceptance import identity, read
from .swe2_aligned import input_file
from .swe3_disposition import accepted_handoff
from .swe3_order import load_order
from .swe3_sources import manual_sections, open_sources
from .swe4_floor import STAGES

NAMES = (
    "Prepare verification",
    "Define verification strategy",
    "Specify unit tests",
    "Inspect test specifications",
    "Implement and compile tests",
    "Inspect test implementation",
    "Execute approved tests",
    "Static verification",
    "Close coverage and trace",
    "Verify units and module",
)


def graph(root, profile_id):
    edges = ["  start [shape=Mdiamond]", "  exit [shape=Msquare]"]
    nodes = {}
    env = {
        "PYTHONPATH": str(REPO_ROOT / "factory/python"),
        "FORGE_REPO_ROOT": str(REPO_ROOT),
        "FORGE_LRTX_PROFILE": profile_id,
    }
    for key in (
        "FORGE_STATE_DIR",
        "FORGE_DATA_ROOT",
        "FORGE_LRTX_GATEWAY_URL",
        "FORGE_LRTX_CONTEXT_TOKENS",
        "PATH",
        "FORGE_GTEST_ROOT",
    ):
        if os.environ.get(key):
            env[key] = os.environ[key]
    prefix = " ".join(f"{key}={shlex.quote(value)}" for key, value in env.items())
    for name in STAGES:
        cmd = prefix + " " + shlex.join([sys.executable, "-Bm", "forge_factory.lrtx.swe4_staged", str(root), name])
        escaped = cmd.replace("\\", "\\\\").replace('"', '\\"')
        edges.append(
            f'  {name} [shape=parallelogram, goal_gate=true, label="SWE.4 {name}",'
            f' timeout="72h", output_schema="routing", script="{escaped}"]'
        )
        edges.append(f'  {name} -> {name} [condition="outcome=succeeded && context.swe4_pending=true"]')
        index = STAGES.index(name)
        if index:
            edges.append(
                f'  {STAGES[index - 1]} -> {name} [condition="outcome=succeeded'
                ' && context.swe4_pending=false && context.swe4_retry=false"]'
            )
            edges.append(f"  {STAGES[index - 1]} -> exit")
        else:
            edges.append(f"  start -> {name}")
        if name in ("implementation", "implementation_review", "execution", "coverage_closure"):
            edges.append(f'  {name} -> specification_review [condition="outcome=succeeded && context.swe4_retry=true"]')
        nodes[name] = {
            "role": "swe4-inspector"
            if name in ("specification_review", "implementation_review", "final_verification")
            else "swe4-author",
            "phase": "SWE.4",
        }
    edges.append(f"  {STAGES[-1]} -> exit")
    return "\n".join(["digraph swe4_staged_verification {", *edges, "}"]), nodes


def prepare(work_order, source, profile_id, *, state=None, previous=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}", work_order):
        raise ValueError("SWE4_INVALID_ORDER")
    source = Path(source).resolve()
    accepted = accepted_handoff(source)
    if accepted["package_status"] != "REVIEW_CANDIDATE" or accepted["handoff_to"] != "SWE.4":
        raise ValueError("SWE4_PRODUCT_HANDOFF_REQUIRED")
    prof = profile.load(profile_id)
    roles = profile.role_models(prof)
    if (
        not prof.get("local_only")
        or not roles.get("author")
        or not roles.get("inspector")
        or roles["author"] == roles["inspector"]
    ):
        raise ValueError("SWE4_INDEPENDENT_LOCAL_ROLES_REQUIRED")
    parent = state or (state_dir() / "workorders")
    root = Path(parent) / work_order
    source_ws = source.parent / "workspace"
    upstream = read(source_ws / ".forge-run/manifest.json")
    # Copy only the sealed publication and its original input documents, never the native run's mutable checkpoints.
    native_order = load_order(source)
    bundle = open_sources(Path(native_order["architecture"]), Path(native_order["source"]))
    if bundle["handoff"]["receipt_sha256"] != accepted["input_receipt"]:
        raise ValueError("SWE4_UPSTREAM_AUTHORITY_CHANGED")
    inputs = {
        path: input_file(bundle["source"], path).read_bytes()
        for path in bundle["files"]
        if path != ".forge-run/manifest.json"
    }
    inputs.update(manual_sections(inputs))
    for relative, digest in accepted["files"].items():
        path = source_ws / relative
        if path.is_symlink() or not path.resolve().is_relative_to(source_ws) or sha256_file(path) != digest:
            raise ValueError("SWE4_SOURCE_PUBLICATION_CHANGED:" + relative)
        inputs[relative] = path.read_bytes()
    # The grouped SWE.3 baseline is published with the authority and source files required for verification.
    # Refuse absent inputs rather than substituting unbound bytes from another run.
    if "workproducts/SWE.3/operation_interfaces.json" not in inputs:
        raise ValueError("SWE4_GROUPED_ORACLE_REQUIRED")
    root.mkdir(parents=True, exist_ok=False)
    ws, output = root / "workspace", root / "unit-verification"
    output.mkdir()
    man = {
        **upstream,
        "work_order": work_order,
        "created_at": utc_now(),
        "purpose": "ASPICE_ONLY",
        "phase_scope": {"stop_after": "SWE.4", "predecessor": accepted["work_order"]},
        "local_profile": {"id": profile_id, "config_sha256": prof["_sha256"]},
        "unit_verification": "uspec-gtest-v1",
        "swe4_staged_verification": {"version": 1, "upstream": str(source)},
    }
    for key in ("swe3_design_first", "resume_lineage", "resume_identity"):
        man.pop(key, None)
    baseline_files = {
        relative: sha256_bytes(content)
        for relative, content in inputs.items()
        if not relative.startswith("software/tests/")
    }
    inputs[".forge-run/manifest.json"] = json.dumps(man, sort_keys=True)
    create_workspace(ws, inputs)
    from ..brownfield import DELIVERY_DIR, resume

    original_store = bundle["source"].parent / "delivered"
    delivery = {
        **bundle["delivery"],
        "work_order": work_order,
        "upstream_order": bundle["manifest"]["work_order"],
        "source_intake_sha256": sha256_file(original_store / "intake.json"),
    }
    scope = read(original_store / "scope.json")
    for directory in (root / "delivered", ws / DELIVERY_DIR):
        swe4_staged.save(directory / "scope.json", scope)
        swe4_staged.save(directory / "intake.json", delivery)
    for row in delivery["files"]:
        relative = row["path"]
        target = root / "delivered/files" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        original = original_store / "files" / relative
        if sha256_file(original) != row["sha256"]:
            raise ValueError("SWE4_DELIVERY_REFERENCE_CHANGED:" + relative)
        target.write_bytes(original.read_bytes())
        target.chmod(0o444)
    resume.initialize(ws, man, limits=upstream["resume_identity"]["limits"])
    swe4_staged.save(ws / ".forge-run/manifest.json", man)
    # Never carry previously authored test executables into the reviewed inventory.
    if list((ws / "software/tests/unit").glob("test_*.c")) or list((ws / "software/tests/unit").glob("test_*.cpp")):
        raise ValueError("SWE4_PREEXISTING_UNIT_TEST_HARNESS_REQUIRES_ISOLATED_ADAPTER")
    result = scaffold(ws)
    if result["status"] != "PASS":
        raise ValueError("SWE4_HARNESS_PREPARATION_FAILED:" + str(result.get("issues")))
    from ..mcp.servers.tests import check_ids, gtest_ids

    harness = swe4._harness(ws)
    if check_ids([harness]) or gtest_ids([harness]):
        raise ValueError("SWE4_UNREVIEWED_TESTS_IN_GENERATED_HARNESS")
    cases = swe4.plan_cases(ws, write=False)
    if not cases:
        raise ValueError("SWE4_NO_VERIFICATION_CASES")
    ids = [c["ut"] for c in cases]
    units = sorted({c["unit"]["id"] for c in cases})
    inventories = [["module"], ["module"], ids, ids, ids, ids, ids, ["module"], ["module"], [*units, "module"]]
    labels = [
        "Module",
        "Strategy",
        "Test specification",
        "Test specification",
        "Test case",
        "Test case",
        "Test case",
        "Module",
        "Module",
        "Verification scope",
    ]
    body = {
        "schema": "forge-c/swe4-staged-order/1",
        "work_order": work_order,
        "phase": "SWE.4",
        "module": bundle["module"],
        "upstream_receipt": accepted["receipt_sha256"],
        "upstream": str(source),
        "baseline": accepted["baseline"],
        "baseline_files": baseline_files,
        "roles": roles,
        "profile_sha256": prof["_sha256"],
        "created_at": utc_now(),
        "stages": [
            {"id": name, "name": title, "unit": label, "scope_ids": inventory}
            for name, title, label, inventory in zip(STAGES, NAMES, labels, inventories, strict=True)
        ],
    }
    baseline_files[str((ws / DELIVERY_DIR / "scope.json").relative_to(ws))] = sha256_file(
        ws / DELIVERY_DIR / "scope.json"
    )
    body["pristine_harness_sha256"] = sha256_bytes(swe4._pristine(ws).encode())
    body["policy"] = swe4_staged.policy_binding()
    body["role_identity"] = swe4_staged.role_binding(ws, roles)
    if any(not value or not value.get("model_digest") for value in body["role_identity"].values()):
        raise ValueError("SWE4_PINNED_MODEL_IDENTITY_REQUIRED")
    body["title"] = f"{str(body['module']).upper()} SWE.4 · {work_order} · Staged unit verification"
    order = {**body, "order_sha256": identity(body)}
    swe4_staged.save(output / "order.json", order)
    swe4._pristine(ws)
    if previous is not None:
        previous = Path(previous).resolve()
        if (
            previous.name != "unit-verification"
            or previous.parent.parent != Path(parent).resolve()
            or previous == output.resolve()
        ):
            raise ValueError("SWE4_PREVIOUS_ORDER_OUTSIDE_SERIES")
        swe4_staged.reuse_specs(ws, output, order, previous)
    dot, nodes = graph(output, profile_id)
    toml = write_run(ws, dot, body["title"], binding_for(work_order, str(ws), nodes), model=roles["author"])
    return ws, toml


def launch(work_order, source, profile_id, **kwargs):
    from ..workorder import launch_run

    ws, config = prepare(work_order, source, profile_id, **kwargs)
    fab = os.environ.get("FORGE_FABRO_BIN", str(Path.home() / ".fabro/bin/fabro"))
    return launch_run(ws, work_order, config, fab, {"process": "SWE.4", "profile": "staged-verification"})
