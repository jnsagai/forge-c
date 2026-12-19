"""Admission and Fabro stage graph for the design-first vendor-recovery SWE.3 route."""

import os
import re
import shlex
import sys
from pathlib import Path

from ..common import REPO_ROOT, state_dir, utc_now
from ..fabro.runconfig import create_workspace, write_run
from ..workflow.builder import binding_for
from . import profile, swe3_module, swe3_preflight_progress as preflight
from .swe2_acceptance import identity, read
from .swe3_handoff import accepted_architecture, review_profile
from .swe3_sources import open_sources
from .swe3_tasks import save

STAGES = (
    "intake",
    "decomposition",
    "detailed_design",
    "specification",
    "construction",
    "verification",
    "independent_review",
    "rework",
    "handoff",
)

STAGED_REVIEW_VERSION = 1


def display_title(work_order, pilot, staged, *, module):
    match = re.search(r"-[0-9]{8}-([0-9]+)$", work_order)
    serial = str(int(match[1])) if match else work_order
    scope = f"Qualification {serial}" if pilot else f"Module run {serial}"
    title = f"{module.upper()} SWE.3 · {scope}"
    return f"{title} · Staged unit review" if staged else title


def staged_progress(existing):
    by_id = {row["id"]: row for row in existing}
    return [
        by_id["intake"],
        by_id["decomposition"],
        {"id": "detailed_design", "name": "Design operation contracts", "unit": "Operation contract"},
        {"id": "specification", "name": "Author and inspect USPECs", "unit": "Unit specification"},
        {"id": "static_design", "name": "Verify static PlantUML", "unit": "Static view"},
        {"id": "dynamic_design", "name": "Verify dynamic PlantUML", "unit": "Dynamic view"},
        by_id["construction"],
        by_id["verification"],
        {"id": "independent_review", "name": "Inspect implementation and consistency", "unit": "Unit or whole-design verdict"},
        by_id["rework"],
        by_id["handoff"],
    ]


def selected_units(units, pilot):
    if not pilot:
        return units
    remaining = set(pilot)
    selected = []
    for u in units:
        ops = [o for o in u["operations"] if o["operation"] in remaining]
        if ops:
            selected.append({**u, "operations": ops})
            remaining -= {o["operation"] for o in ops}
    if remaining or {u["component"].split("_")[0] for u in selected} != {"HAL", "LL"}:
        raise ValueError("SWE3_QUALIFICATION_REQUIRES_DECLARED_HAL_AND_LL_OPERATIONS")
    return selected


NATIVE_BATCH_STAGES = {"decomposition", "detailed_design", "specification", "independent_review", "rework"}


def graph(order_dir, profile_id, through="handoff", *, private_preflight=False):
    nodes, edges = {}, ["  start [shape=Mdiamond]", "  exit [shape=Msquare]"]
    prior = "start"
    env = {"PYTHONPATH": str(REPO_ROOT / "factory/python"), "FORGE_REPO_ROOT": str(REPO_ROOT), "FORGE_LRTX_PROFILE": profile_id}
    for key in (
        "FORGE_STATE_DIR",
        "FORGE_DATA_ROOT",
        "FORGE_LRTX_GATEWAY_URL",
        "FORGE_LRTX_CONTEXT_TOKENS",
        "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL",
        "PATH",
    ):
        if os.environ.get(key):
            env[key] = os.environ[key]
    prefix = " ".join(f"{key}={shlex.quote(value)}" for key, value in env.items())
    for name in STAGES[: STAGES.index(through) + 1]:
        command = [sys.executable, "-Bm", "forge_factory.lrtx.swe3_phase", str(order_dir), name]
        routing = ""
        if name in NATIVE_BATCH_STAGES:
            command.append("--native-batches")
            routing = ', output_schema="routing"'
        if private_preflight:
            command.append("--private-preflight")
            if name == through == "intake":
                routing = ', output_schema="routing"'
        cmd = f"{prefix} {shlex.join(command)}"
        escaped = cmd.replace("\\", "\\\\").replace('"', '\\"')
        edges.append(f'  {name} [shape=parallelogram, goal_gate=true, label="SWE.3 {name}", timeout="72h"{routing}, script="{escaped}"]')
        if name in NATIVE_BATCH_STAGES:
            edges.append(f'  {name} -> {name} [condition="outcome=succeeded && context.swe3_pending=true"]')
        if prior == "start":
            edges.append(f"  start -> {name}")
        else:
            completed = "outcome=succeeded"
            if prior in NATIVE_BATCH_STAGES:
                completed += " && context.swe3_pending=false"
            edges.extend([f'  {prior} -> {name} [condition="{completed}"]', f"  {prior} -> exit"])
        nodes[name] = {"role": "swe3-inspector" if name == "independent_review" else "swe3-author", "phase": "SWE.3"}
        prior = name
    edges.append(f"  {prior} -> exit")
    return "\n".join(["digraph swe3_vendor_design {", *edges, "}"]), nodes


def prepare(wo, arch, profile_id, *, pilot=(), through="handoff", previous=None, state=None, preflight_root=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}", wo) or through not in STAGES:
        raise ValueError("SWE3_INVALID_ORDER")
    if not pilot and through != "handoff":
        raise ValueError("SWE3_PRODUCT_ORDER_REQUIRES_ALL_STAGES")
    parent = state or (state_dir() / "workorders")
    root, arch = parent / wo, Path(arch).resolve()
    upstream = accepted_architecture(arch)
    swe1 = arch.parent.parent / upstream["source"]["order"] / "workspace"
    bundle = open_sources(arch, swe1)
    prof = profile.load(profile_id)
    roles = profile.role_models(prof)
    if not prof.get("local_only") or not roles.get("author") or not roles.get("inspector") or len(set(roles.values())) != 2:
        raise ValueError("SWE3_INDEPENDENT_LOCAL_ROLES_REQUIRED")
    criteria = review_profile()
    units = selected_units(bundle["units"], pilot)
    staged = through == "handoff"
    module = swe3_module.module(bundle)
    title = display_title(wo, bool(pilot), staged, module=module)
    previous = Path(previous).resolve() if previous else None
    if previous:
        po = load_order(previous)
        if po["input_receipt"] != upstream["receipt_sha256"] or po["profile_sha256"] != prof["_sha256"]:
            raise ValueError("SWE3_PREVIOUS_ORDER_DIFFERENT_INPUT")
    root.mkdir(parents=True, exist_ok=False)
    ws, output = root / "workspace", root / "detailed-design"
    output.mkdir(mode=0o700 if preflight_root is not None else 0o777)
    preflight_binding = preflight.prepare_binding(output, preflight_root) if preflight_root is not None else None
    original = bundle["manifest"]
    product_fields = (
        "schema",
        "target",
        "driver",
        "peripheral",
        "layer",
        "inputs",
        "delivered",
        "delivery",
        "code_mode",
        "scope",
        "guideline",
        "quality",
        "quality_source",
        "rules",
        "budgets",
        "unit_verification",
        "trace_profile",
        "vendor_code_recovery",
        "historical_safety_scope",
        "aspice_development",
        "aspice_resume_contract_version",
    )
    man = {
        **{k: original[k] for k in product_fields if k in original},
        "work_order": wo,
        "created_at": utc_now(),
        "purpose": "ASPICE_ONLY",
        "phase_scope": {"stop_after": "SWE.3", "predecessor": upstream["work_order"]},
        "local_profile": {"id": profile_id, "config_sha256": prof["_sha256"]},
        "swe3_design_first": {"input_receipt": upstream["receipt_sha256"], "qualification_only": bool(pilot)},
    }
    # Reuse the exact sealed inputs. Each product workspace owns its own copy of the delivered implementation.
    from .swe2_aligned import input_file

    inputs = {path: input_file(swe1, path).read_bytes() for path in bundle["files"] if path != ".forge-run/manifest.json"}
    from .swe3_sources import manual_sections

    inputs.update(manual_sections(inputs))
    create_workspace(ws, inputs)
    from ..brownfield import DELIVERY_DIR
    from ..common import sha256_file

    original_store = swe1.parent / "delivered"
    sealed = read(original_store / "scope.json")
    scope_by_name = {r["name"]: r for r in sealed["functions"]}
    if (
        len(scope_by_name) != len(sealed["functions"])
        or set(scope_by_name) != set(bundle["functions"])
        or any(r["file"] != bundle["catalog"][op]["path"] for op, r in scope_by_name.items())
    ):
        raise ValueError("SWE3_VENDOR_SCOPE_MISMATCH")
    active = {r["operation"] for u in units for r in u["operations"]}
    scope = {
        **sealed,
        "functions": [row for row in sealed["functions"] if row["name"] in active],
        "source_scope_sha256": sha256_file(original_store / "scope.json"),
        "qualified_subset": bool(pilot),
    }
    local_store = root / "delivered"
    for row in bundle["delivery"]["files"]:
        target = local_store / "files" / row["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(inputs[row["path"]])
        target.chmod(0o444)
    intake = {
        **bundle["delivery"],
        "work_order": wo,
        "upstream_order": upstream["source"]["order"],
        "source_intake_sha256": sha256_file(original_store / "intake.json"),
    }
    for directory in (local_store, ws / DELIVERY_DIR):
        save(directory / "scope.json", scope)
        save(directory / "intake.json", intake)
    from ..brownfield import resume

    if previous:
        prior_manifest = read(previous.parent / "workspace/.forge-run/manifest.json")
        if bool(pilot) == bool(po["pilot_operations"]) and sorted(pilot) == po["pilot_operations"]:
            man["resume_lineage"] = resume._reserve(prior_manifest, man)
    resume.initialize(ws, man, limits=original["resume_identity"]["limits"])
    save(ws / ".forge-run/manifest.json", man)
    body = {
        "schema": "forge-c/swe3-grouped-order/1",
        "work_order": wo,
        "phase": "SWE.3",
        "module": module,
        "module_rules_sha256": swe3_module.binding(bundle),
        "created_at": utc_now(),
        "upstream_order": upstream["work_order"],
        "architecture": str(arch),
        "source": str(swe1),
        "input_receipt": upstream["receipt_sha256"],
        "criteria_sha256": criteria["sha256"],
        "profile": profile_id,
        "profile_sha256": prof["_sha256"],
        "roles": roles,
        "through": through,
        "communication_version": 1,
        "acceptance_evidence_version": 1,
        "progress_steps": staged_progress(criteria["progress"]) if staged else criteria["progress"],
        "display_title": title,
        "pilot_operations": sorted(pilot),
        "previous": str(previous) if previous else None,
        "units": units,
        "total_operations": len(bundle["functions"]),
        "scope_count": sum(len(u["operations"]) for u in units),
    }
    if staged:
        body["staged_review_version"] = STAGED_REVIEW_VERSION
    if preflight_binding is not None:
        body["preflight"] = preflight_binding
    queued = {"work_order": wo, "phase": "SWE.3", "stage": "intake", "state": "QUEUED", "at": utc_now()}
    sealed = {**body, "order_sha256": identity(body)}
    if preflight_binding is None:
        save(output / "order.json", sealed)
        save(output / "status.json", queued)
    dot, nodes = graph(output, profile_id, through, private_preflight=preflight_binding is not None)
    toml = write_run(
        ws,
        dot,
        title,
        binding_for(wo, str(ws), nodes),
        model=roles["author"],
    )
    if preflight_binding is not None:
        save(output / "status.json", queued)
        save(output / "order.json", sealed)
    return ws, toml


def load_order(root):
    d = read(Path(root) / "order.json")
    if (
        identity({k: v for k, v in d.items() if k != "order_sha256"}) != d["order_sha256"]
        or Path(root).parent.name != d["work_order"]
    ):
        raise ValueError("SWE3_ADMISSION_CHANGED")
    return d


def launch(wo, arch, profile_id, **kwargs):
    from ..workorder import launch_run

    if kwargs.get("preflight_root") is not None:
        raise preflight.Unavailable()
    ws, config = prepare(wo, arch, profile_id, **kwargs)
    fab = os.environ.get("FORGE_FABRO_BIN", str(Path.home() / ".fabro/bin/fabro"))
    try:
        return launch_run(ws, wo, config, fab, {"process": "SWE.3", "profile": "grouped-vendor"})
    except Exception as exc:
        with preflight.transaction(ws.parent / "detailed-design") as progress:
            progress.write_status({
                "work_order": wo,
                "phase": "SWE.3",
                "stage": "intake",
                "state": "ADMISSION_BLOCKED",
                "reason": str(exc)[:280],
                "at": utc_now(),
            })
        raise
