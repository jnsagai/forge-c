"""Admission and Fabro stage graph for the design-first vendor-recovery SWE.3 route."""

import json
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
WORKSPACE_INHERITED_FIELDS = (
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


GRAPH_REQUIRED_ENV = ("PYTHONPATH", "FORGE_REPO_ROOT", "FORGE_LRTX_PROFILE")
GRAPH_OPTIONAL_ENV = (
    "FORGE_STATE_DIR",
    "FORGE_DATA_ROOT",
    "FORGE_LRTX_GATEWAY_URL",
    "FORGE_LRTX_CONTEXT_TOKENS",
    "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL",
    "PATH",
)


def graph_render_context(profile_id):
    variables = {"PYTHONPATH": str(REPO_ROOT / "factory/python"), "FORGE_REPO_ROOT": str(REPO_ROOT),
                 "FORGE_LRTX_PROFILE": profile_id}
    variables.update({key: os.environ[key] for key in GRAPH_OPTIONAL_ENV if os.environ.get(key)})
    return {"python": sys.executable, "variables": variables}


def stage_argv(order_dir, stage, *, render_context, private_preflight=False):
    """Return the exact executable argv shared by the graph and owner observation."""
    command = [render_context["python"], "-Bm", "forge_factory.lrtx.swe3_phase", str(order_dir), stage]
    if stage in NATIVE_BATCH_STAGES:
        command.append("--native-batches")
    if private_preflight:
        command.append("--private-preflight")
    return command


def graph(order_dir, profile_id, through="handoff", *, render_context=None, private_preflight=False):
    nodes, edges = {}, ["  start [shape=Mdiamond]", "  exit [shape=Msquare]"]
    prior = "start"
    context = graph_render_context(profile_id) if render_context is None else render_context
    if render_context is not None and (not isinstance(context, dict) or set(context) != {"python", "variables"}
            or not isinstance(context["python"], str) or not Path(context["python"]).is_absolute()
            or not isinstance(context["variables"], dict)):
        raise ValueError("SWE3_GRAPH_RENDER_CONTEXT_INVALID")
    variables = context["variables"]
    keys = GRAPH_REQUIRED_ENV + GRAPH_OPTIONAL_ENV
    if render_context is not None and (not set(GRAPH_REQUIRED_ENV) <= set(variables) <= set(keys)
            or any(not isinstance(value, str) or not value for value in variables.values())
            or variables["FORGE_LRTX_PROFILE"] != profile_id
            or not Path(variables["FORGE_REPO_ROOT"]).is_absolute()
            or variables["PYTHONPATH"] != str(Path(variables["FORGE_REPO_ROOT"]) / "factory/python")):
        raise ValueError("SWE3_GRAPH_RENDER_CONTEXT_INVALID")
    # The canonical receipt serialization sorts keys; preserve the renderer's original ordering.
    env = {key: variables[key] for key in keys if key in variables}
    prefix = " ".join(f"{key}={shlex.quote(value)}" for key, value in env.items())
    for name in STAGES[: STAGES.index(through) + 1]:
        command = stage_argv(order_dir, name, render_context=context, private_preflight=private_preflight)
        routing = ""
        if name in NATIVE_BATCH_STAGES or (private_preflight and name == through == "intake"):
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


def prepare(wo, arch, profile_id, *, pilot=(), through="handoff", previous=None, state=None,
            graph_context=None, toml_context=None, source_snapshot=None, preflight_root=None):
    from ..workorder import factory_revision

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}", wo) or through not in STAGES:
        raise ValueError("SWE3_INVALID_ORDER")
    if not pilot and through != "handoff":
        raise ValueError("SWE3_PRODUCT_ORDER_REQUIRES_ALL_STAGES")
    parent = state or (state_dir() / "workorders")
    root, arch = parent / wo, Path(arch)
    read_bytes = source_snapshot.read_archive if source_snapshot is not None else None
    if source_snapshot is not None:
        from ..common import data_root

        if (profile_id != "cpu" or pilot or previous or through != "handoff"
                or source_snapshot.root != data_root() or arch.parent.parent != data_root() / "inputs"
                or arch.name != "architecture" or arch.resolve(strict=True) != arch):
            raise ValueError("SWE3_PRIVATE_PREPARATION_SOURCE_INVALID")
        with source_snapshot.directory(arch):
            pass
    else:
        arch = arch.resolve()
    upstream = accepted_architecture(arch, read_bytes=read_bytes) if source_snapshot is not None else accepted_architecture(arch)
    source_order = upstream["source"]["order"]
    if source_snapshot is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}", source_order):
        raise ValueError("SWE3_PRIVATE_PREPARATION_SOURCE_INVALID")
    swe1 = arch.parent.parent / source_order / "workspace"
    original_store = swe1.parent / "delivered"
    if source_snapshot is not None:
        with source_snapshot.directory(swe1), source_snapshot.directory(original_store):
            pass
        bundle = open_sources(arch, swe1, read_bytes=read_bytes, archive_files=source_snapshot.archive_files)
    else:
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
    revision = {**factory_revision(require_observed=True), "basis": "recorded_at_prepare"}
    original = bundle["manifest"]
    local_profile = {"id": profile_id, "version": prof["version"], "config": prof["_path"],
                     "config_sha256": prof["_sha256"]}
    semantic = ((prof.get("safec") or {}).get("engine") or {}).get("semantic_profile")
    if semantic == "register-io-0.2":
        local_profile["semantic_profile"] = semantic
    man = {
        **{k: original[k] for k in WORKSPACE_INHERITED_FIELDS if k in original},
        "work_order": wo,
        "created_at": utc_now(),
        "factory_revision": revision,
        "purpose": "ASPICE_ONLY",
        "phase_scope": {"stop_after": "SWE.3", "predecessor": upstream["work_order"]},
        "local_profile": local_profile,
        "swe3_design_first": {"input_receipt": upstream["receipt_sha256"], "qualification_only": bool(pilot)},
    }
    # Reuse the exact sealed inputs. Each product workspace owns its own copy of the delivered implementation.
    from .swe2_aligned import input_file
    from .swe3_sources import manual_sections
    from ..brownfield import DELIVERY_DIR
    from ..common import sha256_bytes

    def input_bytes(path):
        if source_snapshot is None:
            return input_file(swe1, path).read_bytes()
        raw = read_bytes(swe1 / path, optional=True)
        return raw if raw is not None else read_bytes(original_store / "files" / path)

    inputs = {path: input_bytes(path) for path in bundle["files"] if path != ".forge-run/manifest.json"}
    if source_snapshot is not None and any(sha256_bytes(raw) != bundle["files"][path] for path, raw in inputs.items()):
        raise ValueError("SWE3_PRIVATE_PREPARATION_SOURCE_CHANGED")
    inputs.update(manual_sections(inputs))

    def delivery_bytes(name):
        path = original_store / name
        return path.read_bytes() if source_snapshot is None else read_bytes(path)

    scope_raw = delivery_bytes("scope.json")
    intake_raw = delivery_bytes("intake.json")
    sealed = json.loads(scope_raw)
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
        "source_scope_sha256": sha256_bytes(scope_raw),
        "qualified_subset": bool(pilot),
    }
    if source_snapshot is not None:
        source_snapshot.recheck()
    root.mkdir(parents=True, exist_ok=False)
    ws, output = root / "workspace", root / "detailed-design"
    output.mkdir(mode=0o700 if preflight_root is not None else 0o777)
    preflight_binding = preflight.prepare_binding(output, preflight_root) if preflight_root is not None else None
    create_workspace(ws, inputs)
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
        "source_intake_sha256": sha256_bytes(intake_raw),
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
    dot, nodes = graph(output, profile_id, through, private_preflight=preflight_binding is not None,
                       **({"render_context": graph_context} if graph_context is not None else {}))
    toml = write_run(
        ws,
        dot,
        title,
        binding_for(wo, str(ws), nodes),
        model=roles["author"],
        provider=prof["provider"],
        **({"render_context": toml_context} if toml_context is not None else {}),
    )
    if source_snapshot is not None:
        source_snapshot.recheck()
    queued = {"work_order": wo, "phase": "SWE.3", "stage": "intake", "state": "QUEUED", "at": utc_now()}
    sealed_order = {**body, "order_sha256": identity(body)}
    if preflight_binding is not None:
        save(output / "status.json", queued)
        save(output / "order.json", sealed_order)
    else:
        save(output / "order.json", sealed_order)
        save(output / "status.json", queued)
    return ws, toml


def load_order(root, *, raw=None):
    if raw is None:
        d = read(Path(root) / "order.json")
    else:
        from ..afo.durable import strict_json
        from ..afo.fault_observer import MAX_BYTES

        d = strict_json(raw, MAX_BYTES)
        if not isinstance(d, dict) or not {"work_order", "order_sha256"} <= set(d):
            raise ValueError("SWE3_ADMISSION_CHANGED")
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
