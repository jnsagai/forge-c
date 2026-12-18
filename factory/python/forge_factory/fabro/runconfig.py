"""Deterministic builder for Fabro run workspaces + run configs (T007/T009/T018).

A product run gets its own git workspace (Fabro discovers skills at the git root, ADR-0002) containing
only the role SKILLs and approved inputs. The run config wires: local model via gateway, the Forge
MCP servers for the roles used, and the blocking policy hook bound to the run binding.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from ..common import REPO_ROOT, data_root, state_dir
from ..policy.authz import Binding

GIT_ENV = {"GIT_AUTHOR_NAME": "forge-factory", "GIT_AUTHOR_EMAIL": "factory@forge-c.local",
           "GIT_COMMITTER_NAME": "forge-factory", "GIT_COMMITTER_EMAIL": "factory@forge-c.local"}


def _git(ws: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=ws, check=True, capture_output=True, text=True,
                          env={**os.environ, **GIT_ENV}).stdout.strip()


def create_workspace(ws: Path, inputs: Mapping[str, bytes | str] | None = None, *,
                     include_default_skills: bool = True) -> str:
    """Create a fresh product workspace git repo; returns the initial commit SHA."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    if include_default_skills:
        shutil.copytree(REPO_ROOT / ".fabro" / "skills", ws / ".fabro" / "skills")
    for rel, data in (inputs or {}).items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data.encode() if isinstance(data, str) else data)
    (ws / ".gitignore").write_text(".forge-run/\n")
    _git(ws, "init", "-q", "-b", "main")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "forge: approved input baseline")
    return _git(ws, "rev-parse", "HEAD")


def toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


RUN_REQUIRED_ENV = ("PYTHONPATH", "FORGE_DATA_ROOT", "FORGE_STATE_DIR")
RUN_OPTIONAL_ENV = ("FORGE_OWNER_DEVELOPMENT_RECORD", "FORGE_OWNER_DEVELOPMENT_SHA256", "FORGE_AFO_QUEUE_SCOPE",
                    "FORGE_OPERATIONS_INTENT")


def run_render_context() -> dict:
    context_env = {"PYTHONPATH": str(REPO_ROOT / "factory" / "python"),
                   "FORGE_DATA_ROOT": str(data_root()), "FORGE_STATE_DIR": str(state_dir())}
    # Tool accounting opens the queue by scope, and contained tools recheck the guardian through the Intent.
    context_env.update({key: os.environ[key] for key in RUN_OPTIONAL_ENV if os.environ.get(key)})
    return {"python": sys.executable, "variables": context_env, "path": os.environ.get("PATH", "/usr/bin:/bin")}


def render_run_toml(graph_file: str, goal: str, binding_path: Path, mcp_servers: dict[str, dict] | None = None,
                    model: str = "qwen3:8b", binding_id: str = "", provider: str = "ollama",
                    hook_env: dict[str, str] | None = None, *, render_context: dict | None = None) -> str:
    context = run_render_context() if render_context is None else render_context
    if render_context is not None and (not isinstance(context, dict) or set(context) != {"python", "variables", "path"}
            or not isinstance(context["python"], str) or not Path(context["python"]).is_absolute()
            or not isinstance(context["path"], str) or not isinstance(context["variables"], dict)):
        raise ValueError("FABRO_RUN_RENDER_CONTEXT_INVALID")
    py, context_env = context["python"], context["variables"]
    if render_context is not None and (not set(RUN_REQUIRED_ENV) <= set(context_env) <= set(RUN_REQUIRED_ENV + RUN_OPTIONAL_ENV)
            or any(not isinstance(value, str) or not value for value in context_env.values())):
        raise ValueError("FABRO_RUN_RENDER_CONTEXT_INVALID")
    lines = ["_version = 1", "[workflow]", f"graph = {toml_str(graph_file)}", "[run]", f"goal = {toml_str(goal)}",
             "[run.model]", f"name = {toml_str(model)}", f"provider = {toml_str(provider)}"]
    for name, spec in sorted((mcp_servers or {}).items()):
        key = name.replace("-", "_")
        lines += [f"[run.agent.mcps.{key}]", 'type = "stdio"',
                  "command = [" + ", ".join(toml_str(c) for c in [py, "-m", spec["module"]]) + "]",
                  f'startup_timeout = "{spec.get("startup_timeout", "20s")}"',
                  f'tool_timeout = "{spec.get("tool_timeout", "200s")}"',
                  f"[run.agent.mcps.{key}.env]"]
        env = {**context_env, "FORGE_BINDING_ID": binding_id,
               "PATH": context["path"], **spec.get("env", {})}
        for k, v in sorted(env.items()):
            lines.append(f"{k} = {toml_str(str(v))}")
    hook_context = {**context_env, **(hook_env or {})}
    hook = " ".join(f"{k}={shlex.quote(v)}" for k, v in sorted(hook_context.items()))
    hook += f" {shlex.quote(py)} -m forge_factory.policy.fabro_hook --binding {shlex.quote(str(binding_path))}"
    lines += ["[[run.hooks]]", 'id = "forge-policy-gate"', 'event = "pre_tool_use"', f"script = {toml_str(hook)}",
              "blocking = true", "sandbox = false", 'timeout = "20s"',
              "[[run.hooks]]", 'id = "forge-governor-stage-reset"', 'event = "stage_start"', f"script = {toml_str(hook)}",
              "blocking = true", "sandbox = false", 'timeout = "20s"']
    return "\n".join(lines) + "\n"


def write_run(ws: Path, graph_text: str, goal: str, binding: Binding,
              mcp_servers: dict[str, dict] | None = None, model: str = "qwen3:8b", provider: str = "ollama",
              hook_env: dict[str, str] | None = None, *, render_context: dict | None = None) -> Path:
    run_dir = ws / ".forge-run"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "workflow.fabro").write_text(graph_text, encoding="utf-8")
    bpath = run_dir / "binding.json"
    binding.dump(bpath)
    (run_dir / "workflow.toml").write_text(render_run_toml("workflow.fabro", goal, bpath, mcp_servers, model=model,
                                                           binding_id=binding.binding_id, provider=provider, hook_env=hook_env,
                                                           render_context=render_context))
    return run_dir / "workflow.toml"


def fabro_env() -> dict[str, str]:
    return {**os.environ, "HOME": os.environ.get("FORGE_FABRO_HOME", str(Path.home())),
            "FABRO_NO_UPGRADE_CHECK": "1"}


def fabro_run(ws: Path, toml_path: Path, label: str, timeout: int = 1800) -> str:
    fab = os.environ.get("FORGE_FABRO_BIN", str(Path.home() / ".fabro/bin/fabro"))
    out = subprocess.run([fab, "run", str(toml_path), "--detach", "--auto-approve", "--environment", "local",
                          "--label", f"forge={label}"], cwd=ws, env=fabro_env(), capture_output=True, text=True,
                         timeout=120)
    run_id = (out.stdout.strip().splitlines() or [""])[-1]
    if not run_id or " " in run_id:
        raise RuntimeError(f"fabro run failed: {out.stderr.strip()[-300:]}")
    subprocess.run([fab, "wait", run_id], env=fabro_env(), capture_output=True, timeout=timeout)
    return run_id


def default_state_workspace(name: str) -> Path:
    return state_dir() / "workspaces" / name
