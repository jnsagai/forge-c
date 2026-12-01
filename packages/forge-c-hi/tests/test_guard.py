"""T008: the PreToolUse write-scope guard (Claude Code and Codex style inputs)."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import SCRIPTS

GUARD = SCRIPTS / "guard.py"


def run_guard(cwd, payload, raw=None):
    data = raw if raw is not None else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(GUARD)], input=data, capture_output=True, text=True, cwd=cwd, timeout=20
    )


def set_role(root, scope, role="author", stage="sys-req"):
    (root / ".hi").mkdir(exist_ok=True)
    (root / ".hi" / "active-role.json").write_text(
        json.dumps({"role": role, "stage": stage, "write_scope": scope, "run_id": "r-1"})
    )


def claude(tool, path, cwd):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {key: str(path)}, "cwd": str(cwd)}


def codex_patch(paths, cwd):
    body = "*** Begin Patch\n" + "".join(f"*** Update File: {p}\n@@\n-a\n+b\n" for p in paths) + "*** End Patch\n"
    return {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"input": body}, "cwd": str(cwd)}


@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit"])
def test_inside_scope_allowed(tmp_project, tool):
    set_role(tmp_project, ["hi/sys-req/**"])
    r = run_guard(tmp_project, claude(tool, tmp_project / "hi/sys-req/requirements.json", tmp_project))
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit", "NotebookEdit"])
def test_outside_scope_denied(tmp_project, tool):
    set_role(tmp_project, ["hi/sys-req/**"])
    r = run_guard(tmp_project, claude(tool, tmp_project / "hi/sw-req/requirements.json", tmp_project))
    assert r.returncode == 2
    assert "outside" in r.stderr.lower()


def test_relative_path_resolved_against_cwd(tmp_project):
    set_role(tmp_project, ["hi/sys-req/**"])
    r = run_guard(tmp_project, claude("Write", "hi/sys-req/x.json", tmp_project))
    assert r.returncode == 0, r.stderr


def test_path_escaping_project_denied(tmp_project):
    set_role(tmp_project, ["**"])
    r = run_guard(tmp_project, claude("Write", tmp_project.parent / "elsewhere.txt", tmp_project))
    assert r.returncode == 2


def test_hi_state_dir_is_never_writable_by_roles(tmp_project):
    set_role(tmp_project, ["**"])
    r = run_guard(tmp_project, claude("Write", tmp_project / ".hi/active-role.json", tmp_project))
    assert r.returncode == 2


def test_read_only_role_denies_everything(tmp_project):
    set_role(tmp_project, [], role="inspector")
    r = run_guard(tmp_project, claude("Write", tmp_project / "hi/sys-req/requirements.json", tmp_project))
    assert r.returncode == 2


def test_codex_apply_patch_all_paths_checked(tmp_project):
    set_role(tmp_project, ["hi/sys-req/**"])
    ok = run_guard(tmp_project, codex_patch(["hi/sys-req/a.json"], tmp_project))
    assert ok.returncode == 0, ok.stderr
    bad = run_guard(tmp_project, codex_patch(["hi/sys-req/a.json", "src/main.c"], tmp_project))
    assert bad.returncode == 2


def test_no_active_role_allows(tmp_project):
    r = run_guard(tmp_project, claude("Write", tmp_project / "anything.txt", tmp_project))
    assert r.returncode == 0


def test_malformed_input_fails_closed_when_role_active(tmp_project):
    set_role(tmp_project, ["hi/sys-req/**"])
    r = run_guard(tmp_project, None, raw="{not json")
    assert r.returncode == 2


def test_unknown_write_shape_fails_closed_when_role_active(tmp_project):
    set_role(tmp_project, ["hi/sys-req/**"])
    r = run_guard(tmp_project, {"tool_name": "Write", "tool_input": {"content": "x"}, "cwd": str(tmp_project)})
    assert r.returncode == 2


def test_role_file_found_from_subdirectory(tmp_project):
    set_role(tmp_project, ["hi/sys-req/**"])
    sub = tmp_project / "hi" / "sys-req"
    sub.mkdir(parents=True)
    r = run_guard(sub, claude("Write", sub / "requirements.json", sub))
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("rel", ["hi/sys-req/gates/quality.json", "hi/sys-req/inspection/findings.json",
                                 "hi/trace.json", "hi/trace-matrix.md"])
def test_gate_and_inspection_outputs_are_protected_even_inside_scope(tmp_project, rel):
    set_role(tmp_project, ["hi/sys-req/**", "hi/**"])
    r = run_guard(tmp_project, claude("Write", tmp_project / rel, tmp_project))
    assert r.returncode == 2
    assert "only by the forge-c-hi gates" in r.stderr


@pytest.mark.parametrize("tool", ["fs_write", "fs_append", "str_replace", "delete_file"])
def test_kiro_write_tools_are_checked(tmp_project, tool):
    # Kiro sends tool_name/tool_input with the file in `path`; any non-zero exit blocks the call
    set_role(tmp_project, ["hi/sys-req/**"])
    out = {"tool_name": tool, "cwd": str(tmp_project), "tool_input": {"path": str(tmp_project / "hi/sw-req/r.json")}}
    inside = {"tool_name": tool, "cwd": str(tmp_project), "tool_input": {"path": "hi/sys-req/requirements.json"}}
    assert run_guard(tmp_project, out).returncode == 2
    assert run_guard(tmp_project, inside).returncode == 0


def test_hook_matcher_covers_claude_codex_and_kiro_write_tools():
    import re
    from conftest import PKG
    hook = json.loads((PKG / ".apm" / "hooks" / "hi-write-scope.json").read_text())
    matcher = re.compile(hook["hooks"]["PreToolUse"][0]["matcher"])
    for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch", "fs_write", "fs_append", "str_replace",
                 "delete_file"):
        assert matcher.search(tool), tool


def test_without_a_role_no_agent_may_write_gate_evidence_or_state(tmp_project):
    (tmp_project / ".hi").mkdir(exist_ok=True)
    (tmp_project / ".hi" / "project.json").write_text("{}")
    for target in ("hi/sys-req/gates/quality.json", "hi/sys-req/inspection/findings.json", "hi/trace.json",
                   ".hi/state.json", "hi/packages/x/manifest.json"):
        r = run_guard(tmp_project, claude("Write", tmp_project / target, tmp_project))
        assert r.returncode == 2, target
    assert run_guard(tmp_project, claude("Write", tmp_project / "hi/sys-req/requirements.json", tmp_project)).returncode == 0


def test_hook_fails_closed_in_a_project_whose_guard_is_missing(tmp_path):
    import subprocess as sp
    from conftest import PKG
    cmd = json.loads((PKG / ".apm" / "hooks" / "hi-write-scope.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    (tmp_path / ".hi").mkdir()
    (tmp_path / ".hi" / "project.json").write_text("{}")
    r = sp.run(["sh", "-c", cmd], cwd=tmp_path, input="{}", capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
    assert r.returncode == 2 and "guard script not found" in r.stderr
    (tmp_path / ".hi" / "project.json").unlink()
    assert sp.run(["sh", "-c", cmd], cwd=tmp_path, input="{}", capture_output=True, text=True,
                  env={"PATH": "/usr/bin:/bin"}).returncode == 0
