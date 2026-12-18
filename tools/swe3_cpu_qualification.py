"""Prepare and seal a private, full-module CPU SWE.3 qualification order.

The returned source reference is input to the existing owner-signed Line control.
Preparation makes no request to a model and does not create admission authority.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess

from forge_factory.afo import grouped_native_source as grouped
from forge_factory.afo import line_launcher as LL
from forge_factory.afo.durable import Refused, strict_json
from forge_factory.afo.fault_observer import MAX_BYTES
from forge_factory.afo.operations import Intent
from forge_factory.afo.private_prepared_launch import _Snapshot
from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import profile

# Reuse the exact environment producer used by stack.exec. A fresh interpreter
# observes its PATH, private root and profile rather than ambient controller state.
_PREPARE = """
import json, sys
from pathlib import Path
from forge_factory.afo.private_prepared_launch import _Snapshot
from forge_factory.common import data_root
from forge_factory.fabro.runconfig import run_render_context
from forge_factory.lrtx.swe3_order import graph_render_context, prepare
graph = graph_render_context("cpu")
toml = run_render_context()
snapshot = _Snapshot(data_root(), retain_archive=True)
prepare(sys.argv[1], Path(sys.argv[2]), "cpu", graph_context=graph, toml_context=toml, source_snapshot=snapshot)
print(json.dumps({"graph": graph, "toml": toml}))
"""
_RENDER_ENV = """
import os, sys
from forge_factory.lrtx.stack import envmap, settings
environment = envmap(settings("cpu"))
environment["PYTHONDONTWRITEBYTECODE"] = "1"
os.execve(sys.executable, [sys.executable, "-B", "-c", sys.argv[1], *sys.argv[2:]], environment)
"""


def prepare_order(cfg, spec, intent_path):
    """Prepare an unadmitted order through the existing private Line worktree."""
    grouped._order_scope(spec)
    wo = spec["wo"]
    LL._require_cpu_line_scope(cfg, "cpu", wo, dry_run=True)
    root = cfg.stack_root
    if (root.resolve(strict=True) != root or cfg.repo.resolve(strict=True) != REPO_ROOT
            or cfg.runs_root.resolve() != cfg.runs_root or cfg.python != root / "venv/bin/python"
            or not cfg.python.is_file() or cfg.python.parent.parent.resolve() != root / "venv"):
        raise Refused("CPU_QUALIFICATION_PREPARATION_SCOPE_INVALID")
    revision = LL.resolve_rev(cfg.repo, spec["revision"])
    if LL.resolve_rev(cfg.repo, "HEAD") != revision or LL.worktree_clean(cfg.repo):
        raise Refused("CPU_QUALIFICATION_PREPARATION_REVISION_CHANGED")
    intent = Path(intent_path)
    if (not intent.is_absolute() or not intent.is_relative_to(root) or intent.resolve(strict=True) != intent
            or Intent(intent).read()["mode"] == "UNKNOWN"):
        raise Refused("CPU_QUALIFICATION_PREPARATION_INTENT_INVALID")
    arch = root / "inputs" / spec["resume_from"] / "architecture"
    order_dir = root / "state/workorders" / wo
    snapshot = _Snapshot(root)
    snapshot.read(intent, limit=65536)
    with snapshot.directory(arch):
        pass
    with snapshot.directory(order_dir.parent, optional=True):
        pass
    if order_dir.exists() or order_dir.is_symlink():
        raise Refused("CPU_QUALIFICATION_PREPARATION_ORDER_EXISTS")

    selected = profile.load("cpu")
    if spec["run_model"] != profile.role_models(selected)["author"]:
        raise Refused("CPU_QUALIFICATION_PREPARATION_AUTHOR_CHANGED")
    order = LL.Order(wo, revision, spec["example"], "cpu", spec["run_model"],
                     stop_after="SWE.3", resume_from=spec["resume_from"])
    order.validate()
    previous_umask = os.umask(0o077)
    try:
        # The launcher uses this same lock for this private line's resource.
        with LL.gpu_lock(cfg.gpu_lock):
            LL._require_cpu_line_scope(cfg, "cpu", wo, dry_run=True)
            live = LL.live_runs(cfg, LL.ShellHost(cfg), whole_server=True)
            if any(not entry["answered"] for entry in live["orphan_fabro"]):
                raise Refused("CPU_QUALIFICATION_PREPARATION_LIVENESS_UNKNOWN")
            if order_dir.exists() or order_dir.is_symlink():
                raise Refused("CPU_QUALIFICATION_PREPARATION_ORDER_EXISTS")
            snapshot.recheck()
            # A private directory created below an SGID data volume can inherit
            # that bit even with umask 077. Normalize only our new directory.
            if not cfg.runs_root.exists():
                cfg.runs_root.mkdir(mode=0o700, exist_ok=False)
                cfg.runs_root.chmod(0o700)
            with _Snapshot(cfg.runs_root).directory(cfg.runs_root):
                pass
            worktree, _ = LL.ensure_worktree(cfg, order, revision)
            with _Snapshot(worktree).directory(worktree):
                pass
            # The protected verifier checks more than Git's ordinary clean
            # status. Verify its exact revision and index flags before executing.
            _, verified_worktree, _ = grouped._worktree(cfg, spec, runtime=False)
            if verified_worktree != worktree:
                raise Refused("CPU_QUALIFICATION_PREPARATION_REVISION_CHANGED")
            env = LL.run_env(cfg, worktree, "cpu")
            for name in ("FORGE_OWNER_DEVELOPMENT_RECORD", "FORGE_OWNER_DEVELOPMENT_SHA256"):
                env.pop(name, None)
            env.update(FORGE_OPERATIONS_INTENT=str(intent), FORGE_AFO_QUEUE_SCOPE="line-local",
                       FORGE_OPERATIONS_PROFILE="cpu", CUDA_VISIBLE_DEVICES="")
            result = subprocess.run(
                [str(cfg.python), "-B", "-c", _RENDER_ENV, _PREPARE, wo, str(arch)],
                cwd=worktree, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                text=True, timeout=180,
            )
            if result.returncode:
                raise Refused("CPU_QUALIFICATION_PREPARATION_FAILED", f"exit {result.returncode}")
            contexts = strict_json(result.stdout, MAX_BYTES)
            return grouped.freeze(cfg, spec, contexts["graph"], contexts["toml"], intent)
    finally:
        os.umask(previous_umask)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True, help="ordinary Line phase-order proposal (JSON)")
    parser.add_argument("--intent", type=Path, required=True, help="existing private operations intent")
    args = parser.parse_args(argv)
    spec = strict_json(args.spec.read_bytes(), MAX_BYTES)
    reference = prepare_order(LL.LineConfig.from_env(), spec, args.intent)
    print(json.dumps({"status": "PREPARED_SOURCE_ONLY", "grouped_source_ref": reference}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
