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
