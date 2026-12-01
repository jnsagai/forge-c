"""T026: the `hi` CLI contract (exit codes 0/1/2, one JSON object of at most 2 KB, documented output paths)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from conftest import PKG, SCRIPTS
from hi_helpers import SWR_ITEMS, SYS_ITEMS, make_project, reqset, req, write

HI = SCRIPTS / "hi.py"


def hi(root, *args, check_size=True):
    r = subprocess.run([sys.executable, str(HI), *args], cwd=root, capture_output=True, text=True, timeout=60)
    lines = r.stdout.strip().splitlines()
    assert len(lines) == 1, (r.stdout, r.stderr)
    if check_size:
        assert len(lines[0].encode()) <= 2048
    return r.returncode, json.loads(lines[0])


def test_init_reference_presets(tmp_project):
    make_project(tmp_project)
    (tmp_project / ".hi/project.json").unlink()
    code, out = hi(tmp_project, "init", "--level", "HI-2", "--class", "nl", "--input", "needs/stakeholder-needs.md:needs")
    assert code == 0, out
    assert out["level_name"] == "HI-2" and out["entry"] == "sys-req"
    proj = json.loads((tmp_project / ".hi/project.json").read_text())
    assert proj["roles"]["author"]["harness"] == "claude-code"
    assert proj["roles"]["inspector"]["harness"] == "codex"
    assert proj["roles"]["inspector"]["read_only"] is True
    assert proj["roles"]["inspector"]["command"][:5] == ["codex", "exec", "--json", "-s", "read-only"]
    # both reference harnesses report usage in their JSON output, so every call's tokens and cost are recorded
    assert "--output-format" in proj["roles"]["author"]["command"]
    lock = json.loads((tmp_project / ".hi/inputs.lock.json").read_text())
    assert list(lock["inputs"]) == ["needs/stakeholder-needs.md"]
    code, out = hi(tmp_project, "init", "--level", "HI-2")
    assert code == 2 and "exists" in out["error"]


def test_init_from_example_and_profiles(tmp_project):
    ex = PKG / "examples" / "safety-supervisor"
    shutil.copytree(ex / "needs", tmp_project / "needs")
    code, out = hi(tmp_project, "init", "--from", str(ex / "hi-project.example.json"))
    assert code == 0, out
    assert out["project"] == "safety-supervisor" and out["inputs"] == 3
    roles = json.loads((tmp_project / ".hi/project.json").read_text())["roles"]
    assert roles["author"]["command"][-2:] == ["--model", "sonnet"]  # reference test models (owner 2026-11-22)
    assert roles["inspector"]["command"][-2:] == ["-m", "gpt-6.1-terra"] and roles["inspector"]["read_only"]
    code, out = hi(tmp_project, "init", "--from", str(ex / "hi-project.example.json"), "--profile", "iso26262", "--force")
    assert code == 0 and out["level_name"] == "ASIL B"
    code, out = hi(tmp_project, "init", "--level", "HI-0", "--profile", "iec61508", "--input",
                   "needs/stakeholder-needs.md:needs", "--force")
    assert code == 2 and "not defined" in out["error"]
    code, out = hi(tmp_project, "init", "--level", "HI-1", "--profile", "nosuch", "--force",
                   "--input", "needs/stakeholder-needs.md:needs")
    assert code == 2


def test_init_local_model_preset_needs_family(tmp_project):
    make_project(tmp_project)
    code, out = hi(tmp_project, "init", "--level", "HI-1", "--force", "--input", "needs/stakeholder-needs.md:needs",
                   "--inspector", "codex-oss-ollama", "--inspector-model", "qwen3-coder:30b")
    assert code == 2 and "model family" in out["error"]
    code, out = hi(tmp_project, "init", "--level", "HI-1", "--force", "--input", "needs/stakeholder-needs.md:needs",
                   "--inspector", "codex-oss-ollama", "--inspector-model", "qwen3-coder:30b", "--inspector-family", "qwen")
    assert code == 0, out
    cmd = json.loads((tmp_project / ".hi/project.json").read_text())["roles"]["inspector"]["command"]
    assert cmd[-2:] == ["-m", "qwen3-coder:30b"] and "--oss" in cmd


def test_init_kiro_preset_runs_kiro_cli_headless_and_the_inspector_trusts_read_tools_only(tmp_project):
    make_project(tmp_project)
    code, out = hi(tmp_project, "init", "--level", "HI-3", "--force", "--input", "needs/stakeholder-needs.md:needs",
                   "--author", "kiro", "--author-model", "claude-sonnet-4.6")
    assert code == 2 and "model family" in out["error"]      # Kiro serves several model families
    code, out = hi(tmp_project, "init", "--level", "HI-3", "--force", "--input", "needs/stakeholder-needs.md:needs",
                   "--author", "kiro", "--author-model", "claude-sonnet-4.6", "--author-family", "claude",
                   "--inspector", "codex")
    assert code == 0, out
    roles = json.loads((tmp_project / ".hi/project.json").read_text())["roles"]
    assert roles["author"]["command"][:4] == ["kiro-cli", "chat", "--v3", "--no-interactive"]
    assert roles["author"]["command"][-2:] == ["--model", "claude-sonnet-4.6"]
    assert roles["author"]["harness"] == "kiro" and roles["author"]["model_family"] == "claude"
    from conftest import PKG
    presets = json.loads((PKG / ".apm/skills/hi-conductor/references/harness-presets.json").read_text())["presets"]
    insp = presets["kiro"]["inspector"]
    assert insp["read_only"] and "--trust-tools=read" in insp["command"]
    assert not any(a.startswith("--trust-all") or "write" in a for a in insp["command"])


def test_init_warns_about_personal_data(tmp_project):
    make_project(tmp_project)
    (tmp_project / "needs/stakeholder-needs.md").write_text("- **STK-SUP-001** contact jane@example.com\n")
    code, out = hi(tmp_project, "init", "--level", "HI-1", "--force", "--input", "needs/stakeholder-needs.md:needs")
    assert code == 0 and out["warnings"]


def test_validate(tmp_project):
    make_project(tmp_project, sys_items=SYS_ITEMS)
    code, out = hi(tmp_project, "validate", "hi/sys-req/requirements.json")
    assert code == 0 and out["verdict"] == "PASS"
    assert (tmp_project / "hi/sys-req/gates/validate.json").is_file()
    bad = reqset("sys-req", SYS_ITEMS)
    bad["items"][0]["id"] = "bad id"
    write(tmp_project / "hi/sys-req/requirements.json", bad)
    code, out = hi(tmp_project, "validate", "hi/sys-req/requirements.json")
    assert code == 1 and out["verdict"] == "FAIL" and out["top"][0]["code"] == "VAL-SCHEMA"
    write(tmp_project / "x.json", {"schema": "something/else@1"})
    code, out = hi(tmp_project, "validate", "x.json")
    assert code == 1 and out["top"][0]["code"] == "VAL-NO-CONTRACT"


def test_quality_trace_and_files(tmp_project):
    make_project(tmp_project, sys_items=SYS_ITEMS, swr_items=SWR_ITEMS)
    assert hi(tmp_project, "quality", "sys-req")[0] == 0
    code, out = hi(tmp_project, "trace", "--stage", "sw-req")
    assert code == 0 and out["written"] == "hi/trace-matrix.md"
    assert (tmp_project / "hi/trace.json").is_file() and (tmp_project / "hi/sw-req/gates/trace.json").is_file()


def test_scope_and_role(tmp_project):
    make_project(tmp_project)
    code, out = hi(tmp_project, "role", "set", "author", "sys-req", "--run-id", "r1")
    assert code == 0 and out["write_scope"] == ["hi/sys-req/**"]
    assert json.loads((tmp_project / ".hi/active-role.json").read_text())["role"] == "author"
    code, out = hi(tmp_project, "role", "clear")
    assert code == 0 and out["cleared"] is True and not (tmp_project / ".hi/active-role.json").exists()
    write(tmp_project / "src/a.c", "int a;\n")
    code, out = hi(tmp_project, "scope", "--role", "author", "--stage", "sys-req")
    assert code == 1 and out["verdict"] == "FAIL"


def test_gate_runs_required_gates_for_level(tmp_project):
    make_project(tmp_project, sys_items=SYS_ITEMS)
    code, out = hi(tmp_project, "gate", "sys-req")
    assert set(out["gates"]) == {"validate", "quality", "trace", "governance", "scope", "independence"}
    # needs/ and .hi/ are untracked in this fresh repo, so the git-mode scope backstop fails honestly
    assert out["gates"]["scope"] == "FAIL" and code == 1
    subprocess.run(["git", "add", "-A", "needs", ".hi"], cwd=tmp_project, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"],
                   cwd=tmp_project, check=True)
    code, out = hi(tmp_project, "gate", "sys-req")
    assert code == 0 and out["verdict"] == "PASS", out


def test_gate_level_changes_required_set_and_not_run_is_a_gap(tmp_project):
    make_project(tmp_project, sys_items=SYS_ITEMS, level="HI-0")
    code, out = hi(tmp_project, "gate", "sys-req")
    assert set(out["gates"]) == {"validate", "trace"} and code == 0
    make_project(tmp_project, sys_items=SYS_ITEMS, swr_items=SWR_ITEMS, level="HI-2")
    subprocess.run(["git", "add", "-A"], cwd=tmp_project, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"],
                   cwd=tmp_project, check=True)
    code, out = hi(tmp_project, "gate", "sw-design")
    assert out["gates"]["build"] == "FAIL" and code == 1  # no src/ yet: a gap, never a pass


def test_independence_same_family_fails_at_hi3(tmp_project):
    make_project(tmp_project, sys_items=SYS_ITEMS, level="HI-3")
    proj = json.loads((tmp_project / ".hi/project.json").read_text())
    proj["roles"]["inspector"].update(harness="codex", model_family="fake-a")
    write(tmp_project / ".hi/project.json", proj)
    code, out = hi(tmp_project, "gate", "sys-req")
    assert out["gates"]["independence"] == "FAIL" and code == 1
    proj["roles"]["inspector"]["harness"] = "manual"  # a human inspector is independent of any model family
    write(tmp_project / ".hi/project.json", proj)
    assert hi(tmp_project, "gate", "sys-req")[1]["gates"]["independence"] == "PASS"


def test_status(tmp_project):
    make_project(tmp_project, sys_items=SYS_ITEMS)
    hi(tmp_project, "gate", "sys-req")
    code, out = hi(tmp_project, "status")
    assert code == 0 and out["next"] == "sys-req"
    assert out["stages"][0]["stage"] == "sys-req" and out["stages"][0]["gates"]["validate"] == "PASS"
    assert out["stages"][1]["state"] == "not-started"


@pytest.mark.parametrize("args", [["quality", "nosuch"], ["gate"], ["frobnicate"], ["scope", "--role", "x",
                                                                                     "--stage", "sys-req"]])
def test_usage_errors_exit_2(tmp_project, args):
    make_project(tmp_project)
    code, out = hi(tmp_project, *args)
    assert code == 2 and out["status"] == "ERROR"


def test_no_project_is_config_error(tmp_project):
    code, out = hi(tmp_project, "status")
    assert code == 2 and "hi init" in out["error"]


def test_doc_index_missing_document_fails(tmp_project):
    make_project(tmp_project)
    code, out = hi(tmp_project, "doc-index", "x.pdf", "--doc-id", "RM1")
    assert code == 1 and out["verdict"] == "FAIL" and out["top"][0]["code"] == "DOC-MISSING"


def test_stdout_capped_at_2kb(tmp_project):
    many = [req(f"SYS-SUP-{n:03d}", "The supervisor reacts quickly and/or soon.", ["STK-SUP-404"]) for n in range(1, 200)]
    make_project(tmp_project, sys_items=many)
    code, out = hi(tmp_project, "quality", "sys-req")
    assert code == 1 and out["issues"] > 100


def test_runs_from_a_subdirectory(tmp_project):
    make_project(tmp_project, sys_items=SYS_ITEMS)
    (tmp_project / "deep/er").mkdir(parents=True)
    code, out = hi(tmp_project / "deep/er", "validate", str(tmp_project / "hi/sys-req/requirements.json"))
    assert code == 0, out


def test_init_requirement_style(tmp_project):
    make_project(tmp_project)
    (tmp_project / ".hi/project.json").unlink()
    code, out = hi(tmp_project, "init", "--level", "HI-1", "--class", "nl", "--input", "needs/stakeholder-needs.md:needs",
                   "--ears", "--driver-level", "functional", "--allowed-term", "IWDG_PRESCALER_32")
    assert code == 0, out
    proj = json.loads((tmp_project / ".hi/project.json").read_text())
    assert proj["requirement_style"] == {"ears": True, "driver_level": "functional",
                                         "allowed_terms": ["IWDG_PRESCALER_32"]}
    write(tmp_project / "hi/sys-req/requirements.json", __import__("hi_helpers").reqset("sys-req", SYS_ITEMS))
    code, out = hi(tmp_project, "quality", "sys-req")
    assert code == 1 and {t["code"] for t in out["top"]} == {"IQ-11.ears-missing"}


def test_init_links_a_driver_project(tmp_project):
    drv = tmp_project / "drv"
    make_project(drv, stages=("sw-req",))
    app = tmp_project / "app"
    make_project(app)
    (app / ".hi/project.json").unlink()
    args = ["init", "--level", "HI-2", "--input", "needs/stakeholder-needs.md:needs"]
    code, out = hi(app, *args, "--link", "../drv:driver_interface")
    assert code == 0, out
    assert json.loads((app / ".hi/project.json").read_text())["links"] == [
        {"project_path": "../drv", "level": "driver_interface"}]
    code, out = hi(app, *args, "--force", "--link", "../nowhere:driver_interface")
    assert code == 2 and "no forge-c-hi project" in out["error"]


def test_text_mode_prints_readable_lines_with_the_same_exit_code(tmp_project):
    make_project(tmp_project)
    hi(tmp_project, "init", "--level", "HI-1", "--force", "--input", "needs/stakeholder-needs.md:needs")
    r = subprocess.run([sys.executable, str(HI), "--human", "status"], cwd=tmp_project, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("status") and "sys-req" in r.stdout
    assert not r.stdout.lstrip().startswith("{")
    r = subprocess.run([sys.executable, str(HI), "--human", "seal"], cwd=tmp_project, capture_output=True, text=True)
    assert r.returncode == 1 and "BLOCKED" in r.stdout.splitlines()[0] and "STAGE-MISSING" in r.stdout
