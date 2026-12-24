"""Prepared source provenance for the finite, ordinary CPU product launch.

This receipt identifies existing engineering inputs and renderers. Only the
signed Line control and the existing product lifecycle authorize execution.
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import re
import subprocess

from ..common import REPO_ROOT, sha256_bytes
from ..lrtx.profile import ProfileRefused
from .durable import Refused, canonical, immutable_json, strict_json
from .fault_observer import MAX_BYTES
from . import line_launcher as LL
from .private_prepared_launch import _Snapshot, _archive

SCHEMA = "forge-c/grouped-native-source/1"
CONTRACT = "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/grouped-native-source.schema.json"
CODE = "SOURCE_GROUPED_ORDER_BINDING_CHANGED"


def _require(condition, detail):
    if not condition:
        raise Refused(CODE, detail)


def _order_scope(spec):
    _require(spec.get("profile") == "cpu" and spec.get("purpose") == "ASPICE_ONLY"
             and spec.get("phase") == spec.get("stop_after") == "SWE.3", "phase/profile")
    _require(all(not spec.get(key) for key in ("provided_from", "resume_upto", "retry_of", "rework_context", "durable_recovery")),
             "unsupported continuation")
    for key in ("wo", "resume_from"):
        _require(isinstance(spec.get(key), str) and LL._WO_RX.fullmatch(spec[key]), key)
    _require(isinstance(spec.get("example"), str) and LL._EX_RX.fullmatch(spec["example"])
             and ".." not in spec["example"], "example")
    _require(isinstance(spec.get("revision"), str) and LL._REV_RX.fullmatch(spec["revision"]), "revision")


def _worktree(cfg, spec, *, runtime):
    _order_scope(spec)
    LL._require_cpu_line_scope(cfg, "cpu", spec["wo"], dry_run=True)
    root = cfg.stack_root
    wt = cfg.runs_root / spec["wo"]
    _require(root.resolve(strict=True) == root and wt.resolve(strict=True) == wt, "private paths")
    revision = LL.resolve_rev(cfg.repo, spec["revision"])
    top = LL._git(wt, "rev-parse", "--show-toplevel")
    observed = LL._git(wt, "rev-parse", "HEAD")
    tracked = LL._git(wt, "ls-files", "-v", "-z")
    fsmonitor = LL._git(wt, "config", "--type=bool", "--get", "core.fsmonitor")
    _require(top.returncode == observed.returncode == tracked.returncode == 0
             and Path(top.stdout.decode().strip()) == wt and observed.stdout.decode().strip() == revision
             and LL._common_dir(wt) == LL._common_dir(cfg.repo) and not LL.worktree_clean(wt)
             and all(entry.startswith(b"H ") for entry in tracked.stdout.split(b"\0")[:-1])
             and (fsmonitor.returncode == 1 or (fsmonitor.returncode == 0 and fsmonitor.stdout.strip() == b"false")),
             "factory revision")
    if runtime:
        from ..workorder import factory_revision

        actual = factory_revision(require_observed=True)
        _require(REPO_ROOT == wt and actual["commit"] == revision and actual["dirty"] is False, "executing revision")
    return root, wt, revision


def _source_files(snapshot, workspace):
    run = workspace / ".forge-run"
    paths = {"order": workspace.parent / "detailed-design/order.json", "workspace_manifest": run / "manifest.json",
             "graph": run / "workflow.fabro", "toml": run / "workflow.toml", "hook_binding": run / "binding.json"}
    files = {name: snapshot.read(path, limit=(512 if name == "graph" else 256) * 1024) for name, path in paths.items()}
    _require(snapshot.read(run / "model-profile.json", optional=True) is None, "ordinary model-profile record present")
    return paths, files


def _render_scope(cfg, wt, root, profile, graph, toml, intent):
    expected = {"PYTHONPATH": str(wt / "factory/python"), "FORGE_DATA_ROOT": str(root), "FORGE_STATE_DIR": str(root / "state")}
    graph_expected = {**expected, "FORGE_REPO_ROOT": str(wt), "FORGE_LRTX_PROFILE": "cpu",
                      "FORGE_LRTX_GATEWAY_URL": f"http://127.0.0.1:{profile['deployment']['ports']['gateway']}/v1"}
    env = graph["variables"]
    _require(all(env.get(key) == value for key, value in graph_expected.items()) and env.get("PATH") == toml["path"]
             and graph["python"] == toml["python"] == str(cfg.python)
             and "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL" not in env, "graph render scope")
    if env.get("FORGE_LRTX_CONTEXT_TOKENS") is not None:
        _require(env["FORGE_LRTX_CONTEXT_TOKENS"] == str(profile["runtime"]["context_limit_tokens"]), "context limit")
    path = Path(intent)
    _require(path.is_absolute() and path.resolve() == path and path.is_relative_to(root)
             and toml["variables"] == {**expected, "FORGE_AFO_QUEUE_SCOPE": "line-local", "FORGE_OPERATIONS_INTENT": intent},
             "TOML render scope")


def _example(snapshot, wt, revision, spec, inherited):
    from ..quality import resolve
    from ..release import aspice

    relative = f"examples/{spec['example']}/workorder.json"
    raw = snapshot.read(wt / relative, limit=MAX_BYTES, mode_mask=0)
    _require(LL.RevReader(wt, revision).read(relative) == raw, "example revision")
    example = strict_json(raw, MAX_BYTES)
    _require(all(example.get(key) == inherited.get(key) for key in ("driver", "peripheral", "layer", "scope")), "example scope")
    target = {**example["target"], "safety_allocation": "NOT_ASSESSED: " + aspice.STATEMENT}
    _require(inherited["target"] == target, "example target")
    quality, _ = resolve({**example, **({"quality": spec["quality"]} if spec.get("quality_via") == "FLAG" else {})}, "ASPICE_ONLY")
    _require(quality == inherited["quality"] and (spec.get("quality") is None or spec["quality"] == quality), "example quality")
    return sha256_bytes(raw)


def _prepared(cfg, spec, graph_context, toml_context, intent, *, runtime=False, native_environment=False, expected=None):
    from ..brownfield import resume
    from ..fabro.runconfig import render_run_toml, run_render_context
    from ..lrtx import profile, swe3_module, swe3_order
    from ..workflow.builder import binding_for
    from jsonschema import Draft202012Validator

    root, wt, revision = _worktree(cfg, spec, runtime=runtime)
    snapshot, checkout = _Snapshot(root, retain_archive=True), _Snapshot(wt)
    workspace = root / "state/workorders" / spec["wo"] / "workspace"
    receipt_path = workspace.parent / "grouped-source.json"
    if expected is not None:
        _require(isinstance(expected, dict) and set(expected) == {"path", "sha256"}
                 and expected["path"] == str(receipt_path) and isinstance(expected["sha256"], str)
                 and re.fullmatch(r"[0-9a-f]{64}", expected["sha256"]), "receipt reference")
        raw = snapshot.read(receipt_path, limit=MAX_BYTES, mode=0o400)
        _require(sha256_bytes(raw) == expected["sha256"], "receipt digest")
        saved = strict_json(raw, MAX_BYTES)
        graph_context, toml_context = saved["graph_render"], saved["toml_render"]
    else:
        saved = None
    paths, files = _source_files(snapshot, workspace)
    order = swe3_order.load_order(workspace.parent / "detailed-design", raw=files["order"])
    manifest = strict_json(files["workspace_manifest"], MAX_BYTES)
    _require(order["schema"] == "forge-c/swe3-grouped-order/1" and order["phase"] == "SWE.3"
             and order["work_order"] == spec["wo"] and order["profile"] == "cpu"
             and order["upstream_order"] == spec["resume_from"] and order["through"] == "handoff"
             and order["pilot_operations"] == [] and order["previous"] is None and "preflight" not in order
             and order["staged_review_version"] == swe3_order.STAGED_REVIEW_VERSION, "full grouped order")
    # The protected checkout is compared with tracked bytes for the selected profile as well as the example.
    profile_dir = wt / "config/factory/profiles"
    for name in ("cpu.yaml", f"{profile.MANAGED_REFERENCE_PROFILE}.yaml"):
        raw = checkout.read(profile_dir / name, limit=MAX_BYTES, mode_mask=0)
        _require(LL.RevReader(wt, revision).read(f"config/factory/profiles/{name}") == raw, "profile revision")
    approved = profile.load("cpu", directory=profile_dir)
    roles = profile.role_models(approved)
    _require(approved.get("local_only") is True and approved["provider"] == "ollama"
             and set(roles) == {"author", "inspector"} and len(set(roles.values())) == 2
             and order["roles"] == roles and roles["author"] == spec["run_model"]
             and order["profile_sha256"] == approved["_sha256"], "profile roles")
    archive = _archive(snapshot, order)
    module = swe3_module.module(archive)
    criteria = swe3_order.review_profile()
    title = swe3_order.display_title(spec["wo"], False, True, module=module)
    _require(order["module"] == module and order["module_rules_sha256"] == swe3_module.binding(archive)
             and order["criteria_sha256"] == criteria["sha256"] and order["units"] == archive["units"]
             and order["total_operations"] == len(archive["functions"])
             and order["scope_count"] == sum(len(unit["operations"]) for unit in archive["units"])
             and order["progress_steps"] == swe3_order.staged_progress(criteria["progress"])
             and order["display_title"] == title and order["communication_version"] == order["acceptance_evidence_version"] == 1,
             "approved engineering scope")
    inherited = {key: archive["manifest"][key] for key in swe3_order.WORKSPACE_INHERITED_FIELDS if key in archive["manifest"]}
    local = {"id": "cpu", "version": approved["version"], "config": "config/factory/profiles/cpu.yaml",
             "config_sha256": approved["_sha256"]}
    if ((approved.get("safec") or {}).get("engine") or {}).get("semantic_profile") == "register-io-0.2":
        local["semantic_profile"] = "register-io-0.2"
    fixed = {**inherited, "work_order": spec["wo"], "purpose": "ASPICE_ONLY",
             "phase_scope": {"stop_after": "SWE.3", "predecessor": order["upstream_order"]}, "local_profile": local,
             "swe3_design_first": {"input_receipt": order["input_receipt"], "qualification_only": False}}
    observed, resume_id = manifest["factory_revision"], manifest["resume_identity"]
    _require(manifest.keys() == fixed.keys() | {"created_at", "factory_revision", "resume_identity"}
             and all(canonical(manifest[key]) == canonical(value) for key, value in fixed.items())
             and observed["commit"] == revision and observed["dirty"] is False and observed["basis"] == "recorded_at_prepare"
             and resume_id["schema"] == resume.SCHEMA and resume_id["limits"] == archive["manifest"]["resume_identity"]["limits"]
             and resume_id["contract_sha256"] == sha256_bytes(canonical(resume.contract(manifest))), "prepared manifest")
    example_sha = _example(checkout, wt, revision, spec, inherited)
    _render_scope(cfg, wt, root, approved, graph_context, toml_context, intent)
    if native_environment:
        _require(runtime and graph_context == swe3_order.graph_render_context("cpu")
                 and toml_context == run_render_context(), "native environment")
    graph, nodes = swe3_order.graph(workspace.parent / "detailed-design", "cpu", render_context=graph_context)
    binding = binding_for(spec["wo"], str(workspace), nodes)
    toml = render_run_toml("workflow.fabro", title, paths["hook_binding"], model=roles["author"],
                           provider=approved["provider"], binding_id=binding.binding_id, render_context=toml_context)
    _require(files["graph"] == graph.encode() and files["toml"] == toml.encode()
             and strict_json(files["hook_binding"], MAX_BYTES) == asdict(binding), "rendered files")
    value = {"schema": SCHEMA, "work_order": spec["wo"], "phase": "SWE.3", "purpose": "ASPICE_ONLY",
             "factory_revision": revision, "profile": "cpu", "profile_sha256": approved["_sha256"], "author_model": roles["author"],
             "predecessor": order["upstream_order"], "input_receipt": order["input_receipt"], "order_sha256": order["order_sha256"],
             "example": spec["example"], "example_sha256": example_sha, "driver_class": spec["driver_class"], "driver": inherited["driver"],
             "target": inherited["target"], "quality": inherited["quality"], "source_worktree": str(wt), "workspace": str(workspace),
             "files": {name: sha256_bytes(raw) for name, raw in files.items()}, "graph_render": graph_context, "toml_render": toml_context}
    schema = strict_json(checkout.read(wt / CONTRACT, limit=MAX_BYTES, mode_mask=0), MAX_BYTES)
    _require(Draft202012Validator(schema).is_valid(value), "receipt schema")
    if saved is not None:
        _require(canonical(value) == canonical(saved), "receipt contents")
    snapshot.recheck()
    checkout.recheck()
    _worktree(cfg, spec, runtime=runtime)
    return receipt_path, value


def freeze(cfg, spec, graph_context, toml_context, intent):
    """Publish the exact private preparation receipt before owner authorization."""
    try:
        path, value = _prepared(cfg, spec, graph_context, toml_context, str(intent))
        _require(not path.exists() and not path.is_symlink(), "receipt already exists")
        ref = {"path": str(path), "sha256": immutable_json(path, value)}
        _prepared(cfg, spec, None, None, str(intent), expected=ref)
        return ref
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError, LL.LaunchError, ProfileRefused) as exc:
        if isinstance(exc, Refused) and exc.code == CODE:
            raise
        raise Refused(CODE, getattr(exc, "code", type(exc).__name__)) from exc


def verify(cfg, spec, control, *, runtime=False, native_environment=False):
    """Verify source against the caller's already authenticated existing control."""
    try:
        ref = control.get("grouped_source_ref")
        _require(ref is not None and control.get("profile") == "cpu", "signed grouped source required")
        _, value = _prepared(cfg, spec, None, None, control["operations_intent"], runtime=runtime,
                             native_environment=native_environment, expected=ref)
        _require(value["factory_revision"] == control["source_revision"] and value["profile_sha256"] == control["profile_sha256"],
                 "signed source identity")
        return value
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError, LL.LaunchError, ProfileRefused) as exc:
        if isinstance(exc, Refused) and exc.code == CODE:
            raise
        raise Refused(CODE, getattr(exc, "code", type(exc).__name__)) from exc
