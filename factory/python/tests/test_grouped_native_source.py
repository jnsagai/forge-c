"""Private prepared source controls; no model, Fabro run or execution reservation."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from forge_factory.afo import grouped_native_source as grouped
from forge_factory.afo import line_launcher as LL
from forge_factory.afo.durable import Refused, canonical
from forge_factory.common import REPO_ROOT, sha256_bytes
from forge_factory.lrtx import profile


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    archive_env = os.environ.get("FORGE_HET_NATIVE_REVIEW_ARCHITECTURE")
    if not archive_env:
        pytest.skip("Set FORGE_HET_NATIVE_REVIEW_ARCHITECTURE to an isolated accepted SWE.2 archive")
    archive = Path(archive_env).resolve(strict=True)
    root = tmp_path / "private-stack"
    root.mkdir(mode=0o700)
    root.chmod(0o700)
    # Copy the already-private accepted source; the original receipts remain read-only.
    shutil.copytree(archive.parent.parent, root / "inputs")
    for directory in (root / "inputs", *(path for path in (root / "inputs").rglob("*") if path.is_dir())):
        directory.chmod(0o700)
    intent = root / "operations-intent.json"
    monkeypatch.setenv("FORGE_DATA_ROOT", str(root))
    monkeypatch.setenv("FORGE_STATE_DIR", str(root / "state"))
    wo = "WO-GROUPED-PROVENANCE"
    cfg = LL.LineConfig(launch_dir=REPO_ROOT.parent, repo=REPO_ROOT, stack_root=root,
                        runs_root=tmp_path / "runs", gpu_lock=root / "qualification.lock", python=Path(sys.executable),
                        fabro_host_port=38080, inputs_cache=None, references=(), guard=(), log=None)
    revision = LL.resolve_rev(REPO_ROOT, "HEAD")
    selected = profile.load("cpu")
    spec = {"wo": wo, "phase": "SWE.3", "stop_after": "SWE.3", "purpose": "ASPICE_ONLY", "profile": "cpu",
            "revision": revision, "example": "0013u-st-cube-tim-module", "driver_class": "FIXTURE",
            "run_model": profile.role_models(selected)["author"], "resume_from": archive.parent.name,
            "quality": None, "quality_via": None}
    order = LL.Order(wo, revision, spec["example"], "cpu", spec["run_model"], stop_after="SWE.3", resume_from=spec["resume_from"])
    previous_umask = os.umask(0o077)
    wt = None
    try:
        wt, _ = LL.ensure_worktree(cfg, order, revision)
        env = {**os.environ, "FORGE_REPO_ROOT": str(wt), "PYTHONPATH": str(wt / "factory/python"),
               "FORGE_LRTX_PROFILE": "cpu", "FORGE_LRTX_GATEWAY_URL": "http://127.0.0.1:18080/v1",
               "FORGE_AFO_QUEUE_SCOPE": "line-local", "FORGE_OPERATIONS_INTENT": str(intent), "PYTHONDONTWRITEBYTECODE": "1"}
        for key in ("FORGE_OWNER_DEVELOPMENT_RECORD", "FORGE_OWNER_DEVELOPMENT_SHA256", "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL"):
            env.pop(key, None)
        script = """
import json, sys
from pathlib import Path
from forge_factory.fabro.runconfig import run_render_context
from forge_factory.lrtx.swe3_order import prepare, graph_render_context
contexts = {'graph': graph_render_context('cpu'), 'toml': run_render_context()}
prepare(sys.argv[1], Path(sys.argv[2]), 'cpu', graph_context=contexts['graph'], toml_context=contexts['toml'])
print(json.dumps(contexts))
"""
        result = subprocess.run([str(cfg.python), "-B", "-c", script, wo,
                                 str(root / "inputs" / archive.parent.name / "architecture")],
                                cwd=wt, env=env, text=True, capture_output=True, check=True, timeout=90)
        contexts = json.loads(result.stdout)
        workspace = root / "state/workorders" / wo / "workspace"
        ref = grouped.freeze(cfg, spec, contexts["graph"], contexts["toml"], intent)
        control = {"grouped_source_ref": ref, "profile": "cpu", "profile_sha256": selected["_sha256"],
                   "source_revision": revision, "operations_intent": str(intent)}
        yield cfg, spec, workspace, control
    finally:
        os.umask(previous_umask)
        if wt is not None:
            LL._git(REPO_ROOT, "worktree", "remove", "--force", str(wt), check=True)


def test_grouped_private_preparation_and_exact_source_mutations(prepared):
    cfg, spec, workspace, control = prepared
    receipt_path = Path(control["grouped_source_ref"]["path"])
    value = grouped.verify(cfg, spec, control)
    assert value["work_order"] == spec["wo"] and value["workspace"] == str(workspace)
    assert value["author_model"] == spec["run_model"] and value["predecessor"] == spec["resume_from"]
    assert receipt_path.stat().st_mode & 0o777 == 0o400
    assert not (workspace / ".forge-run/durable-binding.json").exists()
    assert not (cfg.stack_root / "state/supervisor/line-queue.sqlite3").exists()

    for key, changed in (("resume_from", "WO-OTHER-PREDECESSOR"), ("quality", {"unapproved": True}),
                         ("example", "0013c-st-cube-tim"), ("run_model", "foreign"), ("retry_of", "WO-OTHER-ATTEMPT")):
        with pytest.raises(Refused, match=grouped.CODE):
            grouped.verify(cfg, {**spec, key: changed}, control)

    for name in ("workflow.fabro", "workflow.toml", "binding.json", "manifest.json"):
        path = workspace / ".forge-run" / name
        before = path.read_bytes()
        try:
            path.write_bytes(before + b"\n")
            if name in ("binding.json", "manifest.json"):
                # Preserve valid JSON but make the exact file identity differ.
                assert json.loads(before + b"\n") == json.loads(before)
            with pytest.raises(Refused, match=grouped.CODE):
                grouped.verify(cfg, spec, control)
        finally:
            path.write_bytes(before)

    changed = deepcopy(value)
    changed["order_sha256"] = "0" * 64
    receipt_path.chmod(0o600)
    original = receipt_path.read_bytes()
    try:
        raw = canonical(changed)
        receipt_path.write_bytes(raw)
        receipt_path.chmod(0o400)
        forged = {**control, "grouped_source_ref": {"path": str(receipt_path), "sha256": sha256_bytes(raw)}}
        with pytest.raises(Refused, match=grouped.CODE):
            grouped.verify(cfg, spec, forged)
    finally:
        receipt_path.chmod(0o600)
        receipt_path.write_bytes(original)
        receipt_path.chmod(0o400)

    path = workspace / ".forge-run/workflow.fabro"
    saved = path.with_suffix(".saved")
    path.rename(saved)
    try:
        path.symlink_to(saved)
        with pytest.raises(Refused, match=grouped.CODE):
            grouped.verify(cfg, spec, control)
    finally:
        path.unlink()
        saved.rename(path)
    ordinary = workspace / ".forge-run/model-profile.json"
    ordinary.write_text(json.dumps({"default": spec["run_model"], "token_budget": "unlimited"}))
    try:
        with pytest.raises(Refused, match=grouped.CODE):
            grouped.verify(cfg, spec, control)
    finally:
        ordinary.unlink()

    frozen = cfg.stack_root / "inputs" / spec["resume_from"] / "architecture/offline_review.json"
    raw = frozen.read_bytes()
    mode = frozen.stat().st_mode & 0o777
    frozen.chmod(0o600)
    try:
        frozen.write_bytes(raw + b"\n")
        # The predecessor's signed engineering content remains valid JSON but the accepted receipt bytes change.
        changed_review = json.loads(raw)
        changed_review["receipt_sha256"] = "0" * 64
        frozen.write_bytes(canonical(changed_review))
        with pytest.raises(Refused, match=grouped.CODE):
            grouped.verify(cfg, spec, control)
    finally:
        frozen.write_bytes(raw)
        frozen.chmod(mode)

    example = Path(value["source_worktree"]) / f"examples/{spec['example']}/workorder.json"
    raw = example.read_bytes()
    try:
        example.write_bytes(raw + b"\n")
        with pytest.raises(Refused, match=grouped.CODE):
            grouped.verify(cfg, spec, control)
    finally:
        example.write_bytes(raw)
    assert grouped.verify(cfg, spec, control) == value


def test_grouped_native_runtime_reopens_the_exact_prepared_worktree(prepared):
    cfg, spec, workspace, control = prepared
    value = grouped.verify(cfg, spec, control)
    wt = Path(value["source_worktree"])
    env = {**os.environ, **value["graph_render"]["variables"], **value["toml_render"]["variables"],
           "FORGE_LINE_LAUNCH_DIR": str(cfg.launch_dir), "FORGE_LINE_REPO": str(cfg.repo),
           "FORGE_LINE_STACK_ROOT": str(cfg.stack_root), "FORGE_LINE_RUNS_ROOT": str(cfg.runs_root),
           "FORGE_LINE_GPU_LOCK": str(cfg.gpu_lock), "FORGE_LINE_PYTHON": str(cfg.python),
           "FORGE_LINE_FABRO_PORT": str(cfg.fabro_host_port), "FORGE_LINE_INPUTS_CACHE": "",
           "FORGE_LINE_REFERENCES": "", "FORGE_LINE_GUARD": "", "PYTHONDONTWRITEBYTECODE": "1"}
    for key in ("FORGE_OWNER_DEVELOPMENT_RECORD", "FORGE_OWNER_DEVELOPMENT_SHA256", "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL"):
        env.pop(key, None)
    script = """
import json, sys
from forge_factory.afo.grouped_native_source import verify
from forge_factory.afo.line_launcher import LineConfig
result = verify(LineConfig.from_env(log=False), json.loads(sys.argv[1]), json.loads(sys.argv[2]), runtime=True, native_environment=True)
print(json.dumps({'workspace': result['workspace'], 'author': result['author_model']}))
"""
    args = [str(cfg.python), "-B", "-c", script, json.dumps(spec), json.dumps(control)]
    observed = subprocess.run(args, cwd=wt, env=env, text=True, capture_output=True, check=True, timeout=60)
    assert json.loads(observed.stdout) == {"workspace": str(workspace), "author": spec["run_model"]}
    changed = {**env, "FORGE_LRTX_GATEWAY_URL": "http://127.0.0.1:18099/v1"}
    refused = subprocess.run(args, cwd=wt, env=changed, text=True, capture_output=True, timeout=60)
    assert refused.returncode != 0 and grouped.CODE in refused.stderr and "native environment" in refused.stderr


def test_grouped_role_context_rejects_changed_protected_source(prepared):
    from forge_factory.afo import line_product_context as context
    from forge_factory.afo.queue import order_id_for

    cfg, spec, workspace, control = prepared
    source = grouped.verify(cfg, spec, control)
    selected = profile.load("cpu")
    job = {"job_id": "afo-product-fixture", "nonce": "fixture", "order_id": order_id_for("line-local", spec["wo"]),
           "workspace": str(workspace), "factory_revision": {"commit": spec["revision"]},
           "profile": "cpu", "model": spec["run_model"], "grouped_source_ref": control["grouped_source_ref"]}
    job["line_product_context"] = context.capture_grouped(
        workspace, job, selected, source=source, phase="SWE.3")
    result, _ = context.resolve(job)
    roles = profile.role_models(selected)
    assert result["role_models"] == {"swe3-author": [roles["author"]], "swe3-inspector": [roles["inspector"]]}
    assert context.request_job(job, "swe3-inspector", roles["inspector"], None)["model"] == roles["inspector"]
    with pytest.raises(Refused, match="REQUEST_MODEL_OR_ROLE_UNDECLARED"):
        context.request_job(job, "swe3-author", roles["inspector"], None)
    for path in (Path(job["line_product_context"]["path"]), Path(control["grouped_source_ref"]["path"]),
                 workspace / ".forge-run/workflow.fabro"):
        duplicate = path.with_name(path.name + ".link")
        os.link(path, duplicate)
        try:
            with pytest.raises(Refused, match="LINE_PRODUCT_ROLE_SOURCE_CHANGED"):
                context.resolve(job)
        finally:
            duplicate.unlink()
    parent = workspace / ".forge-run"
    renamed = workspace / ".forge-run-original"
    parent.rename(renamed)
    parent.symlink_to(renamed, target_is_directory=True)
    try:
        with pytest.raises(Refused):
            context.resolve(job)
    finally:
        parent.unlink()
        renamed.rename(parent)
    assert context.resolve(job)[0] == result


def test_grouped_launch_requires_canonical_order_and_origin(monkeypatch):
    from forge_factory.afo import line_recovery, line_recovery_product, local_agent

    spec = {"wo": "WO-GROUPED", "revision": "a" * 40, "run_model": "author", "profile": "cpu",
            "purpose": "ASPICE_ONLY", "stop_after": "SWE.3", "resume_from": "WO-APPROVED",
            "provided_from": None, "resume_upto": None, "quality": None, "quality_via": None}
    order = line_recovery_product._order_for_spec(spec)
    payload = {"order": order, "source_revision": spec["revision"]}
    line_recovery_product._require_grouped_order(payload, spec, spec["revision"])
    line_recovery_product._require_grouped_order(payload, {**spec, "revision": "a" * 7}, spec["revision"])
    for key in order:
        changed = {**payload, "order": {**order, key: "changed"}}
        with pytest.raises(Refused, match="LINE_GROUPED_SOURCE_LAUNCH_ARGUMENTS_CHANGED"):
            line_recovery_product._require_grouped_order(changed, spec, spec["revision"])
    with pytest.raises(Refused, match="LINE_GROUPED_SOURCE_LAUNCH_ARGUMENTS_CHANGED"):
        line_recovery_product._require_grouped_order({**payload, "source_revision": "b" * 40}, spec, spec["revision"])
    job = {"model": "author", "grouped_source_ref": {"path": "/private/source.json", "sha256": "a" * 64}}
    assert not line_recovery.valid_job(job)
    monkeypatch.setattr(local_agent, "authorized", lambda *args: True)
    assert not local_agent.authorized_job({}, None, job)


def test_private_preparation_entry_uses_actual_stack_render_environment(prepared, tmp_path, monkeypatch):
    """The actual operator tool prepares one source receipt without admission or serving."""
    from dataclasses import replace
    import importlib.util
    import socket
    import sysconfig

    from forge_factory.afo import line_recovery_worker, operations

    cfg, spec, workspace, control = prepared
    wo = "WO-GROUPED-PREPARATION-ENTRY"
    spec = {**spec, "wo": wo}
    # Reuse the installed test environment read-only, with a private interpreter
    # pathname matching the executable selected by the real stack environment.
    venv = cfg.stack_root / "venv"
    (venv / "bin").mkdir(parents=True)
    python = venv / "bin/python"
    python.symlink_to(sys.executable)
    config = Path(sys.prefix) / "pyvenv.cfg"
    assert config.is_file()
    shutil.copyfile(config, venv / "pyvenv.cfg")
    purelib = Path(sysconfig.get_paths()["purelib"])
    target = venv / purelib.relative_to(sys.prefix)
    target.parent.mkdir(parents=True)
    target.symlink_to(purelib, target_is_directory=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    inherited_group = tmp_path / "inherited-group"
    inherited_group.mkdir(mode=0o700)
    inherited_group.chmod(0o2700)
    cfg = replace(cfg, python=python, fabro_host_port=port, runs_root=inherited_group / "runs")
    intent = Path(control["operations_intent"])
    operations.Intent(intent).set("STOPPED", actor="fixture", reason="source preparation only", initialize=True)
    env = {**os.environ, **line_recovery_worker.config_environment(cfg),
           "FORGE_OPERATIONS_INTENT": str(intent), "PYTHONDONTWRITEBYTECODE": "1"}
    spec_path = tmp_path / "proposal.json"
    spec_path.write_bytes(canonical(spec))
    args = [sys.executable, "-B", str(REPO_ROOT / "tools/swe3_cpu_qualification.py"),
            "--spec", str(spec_path), "--intent", str(intent)]
    wt = cfg.runs_root / wo
    changed_wo = "WO-GROUPED-PREPARATION-CHANGED-SOURCE"
    changed_wt = cfg.runs_root / changed_wo
    redirected_wo = "WO-GROUPED-PREPARATION-REDIRECTED-INPUT"
    redirected_wt = cfg.runs_root / redirected_wo
    try:
        # A private unreachable orphan cannot prove absence. Exercise the
        # preparation guard without invoking an actual server or cleanup.
        module_spec = importlib.util.spec_from_file_location(
            "cpu_preparation_fixture", REPO_ROOT / "tools/swe3_cpu_qualification.py")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        with monkeypatch.context() as patch:
            patch.setattr(LL, "live_runs", lambda *args, **kwargs: {"orphan_fabro": [{"answered": False}]})
            with pytest.raises(Refused, match="CPU_QUALIFICATION_PREPARATION_LIVENESS_UNKNOWN"):
                module.prepare_order(cfg, spec, intent)
        assert not wt.exists()
        assert not (cfg.stack_root / "state/workorders" / wo).exists()
        result = subprocess.run(args, cwd=REPO_ROOT, env=env, text=True, capture_output=True, timeout=220)
        assert result.returncode == 0, result.stderr[-4000:]
        receipt = json.loads(result.stdout)
        assert receipt["status"] == "PREPARED_SOURCE_ONLY"
        source = grouped.verify(cfg, spec, {**control, "grouped_source_ref": receipt["grouped_source_ref"]})
        assert source["graph_render"]["python"] == str(python)
        assert cfg.runs_root.stat().st_mode & 0o7777 == 0o700
        assert wt.stat().st_mode & 0o7777 == 0o700
        assert inherited_group.stat().st_mode & 0o7777 == 0o2700
        assert source["graph_render"]["variables"]["PATH"] == source["toml_render"]["path"]
        assert source["graph_render"]["variables"]["FORGE_LRTX_CONTEXT_TOKENS"] == str(
            profile.load("cpu")["runtime"]["context_limit_tokens"])
        assert not (cfg.stack_root / "state/supervisor/line-queue.sqlite3").exists()
        assert not (Path(source["workspace"]) / ".forge-run/durable-binding.json").exists()
        assert not (cfg.stack_root / "run/services.json").exists()
        repeated = subprocess.run(args, cwd=REPO_ROOT, env=env, text=True, capture_output=True, timeout=30)
        assert repeated.returncode != 0 and "CPU_QUALIFICATION_PREPARATION_ORDER_EXISTS" in repeated.stderr
        assert grouped.verify(cfg, spec, {**control, "grouped_source_ref": receipt["grouped_source_ref"]}) == source

        changed_spec = {**spec, "wo": changed_wo}
        changed_order = LL.Order(changed_wo, spec["revision"], spec["example"], "cpu", spec["run_model"],
                                 stop_after="SWE.3", resume_from=spec["resume_from"])
        previous_umask = os.umask(0o077)
        try:
            LL.ensure_worktree(cfg, changed_order, spec["revision"])
        finally:
            os.umask(previous_umask)
        LL._git(changed_wt, "update-index", "--assume-unchanged", "README.md", check=True)
        changed_path = tmp_path / "changed.json"
        changed_path.write_bytes(canonical(changed_spec))
        changed_args = [*args]
        changed_args[changed_args.index(str(spec_path))] = str(changed_path)
        refused = subprocess.run(changed_args, cwd=REPO_ROOT, env=env, text=True, capture_output=True, timeout=30)
        assert refused.returncode != 0 and grouped.CODE in refused.stderr
        assert not (cfg.stack_root / "state/workorders" / changed_wo).exists()

        native_order = json.loads((Path(source["workspace"]).parent / "detailed-design/order.json").read_bytes())
        predecessor = Path(native_order["source"])
        original = predecessor.with_name("workspace-retained")
        redirected_path = tmp_path / "redirected.json"
        redirected_path.write_bytes(canonical({**spec, "wo": redirected_wo}))
        redirected_args = [*args]
        redirected_args[redirected_args.index(str(spec_path))] = str(redirected_path)
        predecessor.rename(original)
        predecessor.symlink_to(original, target_is_directory=True)
        try:
            refused = subprocess.run(redirected_args, cwd=REPO_ROOT, env=env, text=True, capture_output=True, timeout=60)
            assert refused.returncode != 0 and "CPU_QUALIFICATION_PREPARATION_FAILED" in refused.stderr
            assert not (cfg.stack_root / "state/workorders" / redirected_wo).exists()
        finally:
            predecessor.unlink()
            original.rename(predecessor)
    finally:
        for directory in (wt, changed_wt, redirected_wt):
            if directory.is_dir():
                LL._git(REPO_ROOT, "worktree", "remove", "--force", str(directory), check=True)
