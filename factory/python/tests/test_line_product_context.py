"""Actual node/model/serve provenance controls only; no model capability is claimed."""

import json

import pytest
from forge_factory.afo import line_product_context as C
from forge_factory.afo.durable import Refused


@pytest.fixture
def source(tmp_path, monkeypatch):
    from forge_factory.lrtx import profile as P

    run = tmp_path / ".forge-run"
    run.mkdir()
    graph = (
        "digraph g {\n"
        '  author [prompt="author", model="author-model"]\n'
        '  inspector [prompt="inspector", model="inspector-model"]\n'
        '  author_serve [script="python -m forge_factory.lrtx.stack serve --model author-model"]\n'
        '  inspector_serve [script="python -m forge_factory.lrtx.stack serve --model inspector-model"]\n'
        '  author_serve -> author [condition="outcome=succeeded"]\n'
        '  inspector_serve -> inspector [condition="outcome=succeeded"]\n}\n'
    )
    (run / "workflow.fabro").write_text(graph)
    (run / "binding.json").write_text(
        json.dumps(
            {"workspace": str(tmp_path), "nodes": {"author": {"role": "swe3-author"}, "inspector": {"role": "swe3-inspector"}}}
        )
    )
    (run / "model-profile.json").write_text(json.dumps({"default": "author-model"}))
    profile = {
        "_sha256": "a" * 64,
        "models": {
            "allowed": {
                "author-model": {"digest": "b" * 64, "quantization": "Q8_0"},
                "inspector-model": {"digest": "c" * 64, "quantization": "Q8_0"},
            }
        },
    }
    monkeypatch.setattr(P, "load", lambda _: profile)
    job = {
        "job_id": "afo-product-fixture",
        "nonce": "nonce",
        "workspace": str(tmp_path),
        "profile": "fixture",
        "model": "author-model",
        "factory_revision": {"commit": "d" * 40},
        "mission_id": "same-mission",
        "role_capabilities": {},
        "reserved_tokens": 120000,
    }
    return tmp_path, job, profile


def test_mixed_actual_roles_share_one_job_and_budget_without_capability_inference(source):
    ws, job, profile = source
    job["line_product_context"] = C.capture(ws, job, profile)
    author = C.request_job(job, "swe3-author", "author-model", None)
    inspector = C.request_job(job, "swe3-inspector", "inspector-model", None)
    assert author["model_digest"] == "b" * 64 and inspector["model_digest"] == "c" * 64
    for key in ("job_id", "nonce", "mission_id", "reserved_tokens"):
        assert author[key] == inspector[key] == job[key]
    assert inspector["role_capabilities"] == {}  # provenance does not manufacture competence


def test_undeclared_model_or_native_helper_cannot_borrow_a_qualified_role(source):
    ws, job, profile = source
    job["line_product_context"] = C.capture(ws, job, profile)
    for role, model in [("swe3-author", "inspector-model"), ("native-helper", "author-model")]:
        with pytest.raises(Refused, match="UNDECLARED"):
            C.request_job(job, role, model, None)


def test_immutable_graph_or_serve_context_change_refuses_before_provider(source):
    ws, job, profile = source
    job["line_product_context"] = C.capture(ws, job, profile)
    graph = ws / ".forge-run/workflow.fabro"
    graph.write_text(graph.read_text().replace("--model inspector-model", "--model author-model"))
    with pytest.raises(Refused, match="SOURCE_CHANGED"):
        C.request_job(job, "swe3-inspector", "inspector-model", None)
    with pytest.raises(Refused, match="SERVE_BINDING_MISMATCH"):
        C.capture(ws, job, profile)


def test_native_node_missing_registered_role_is_refused(source):
    ws, job, profile = source
    path = ws / ".forge-run/binding.json"
    value = json.loads(path.read_text())
    value["nodes"].pop("inspector")
    path.write_text(json.dumps(value))
    with pytest.raises(Refused, match="UNDECLARED_MODEL_NODE"):
        C.capture(ws, job, profile)


def test_native_routing_cannot_substitute_a_model_for_the_pinned_inspector(source):
    ws, job, profile = source
    profile["structured"] = {"role_models": {"author": "author-model", "inspector": "inspector-model"}}
    path = ws / ".forge-run/workflow.fabro"
    path.write_text(path.read_text().replace("inspector-model", "author-model"))
    with pytest.raises(Refused, match="PROFILE_ROLE_MODEL_MISMATCH"):
        C.capture(ws, job, profile)


def test_grouped_prepare_records_existing_line_source_provenance(tmp_path, monkeypatch):
    import os
    import subprocess
    import tomllib
    from pathlib import Path
    from types import SimpleNamespace

    from forge_factory import workorder
    from forge_factory.afo import line_recovery
    from forge_factory.assurance.package import attestation
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import profile, swe3_order
    from forge_factory.lrtx.swe2_acceptance import FINAL
    from forge_factory.policy import governor

    upstream = os.environ.get("FORGE_HET_NATIVE_REVIEW_ARCHITECTURE")
    if not upstream:
        pytest.skip("Set FORGE_HET_NATIVE_REVIEW_ARCHITECTURE to an isolated accepted SWE.2 architecture")
    architecture = Path(upstream).resolve(strict=True)
    upstream_before = sha256_file(architecture / FINAL)
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    profile_id = "local-rtx-v2-omniverse2-ornith-q38-mtp3"
    selected = profile.load(profile_id)
    roles = profile.role_models(selected)
    actual_revision = workorder.factory_revision()
    fixture_revision = {**actual_revision, "dirty": False}
    revision_calls = []

    def factory_revision(*, require_observed=False):
        revision_calls.append(require_observed)
        return fixture_revision

    monkeypatch.setattr(workorder, "factory_revision", factory_revision)
    work_order = "EGM-NATIVE-PREPARE-PROVENANCE"
    workspace, config = swe3_order.prepare(work_order, architecture, profile_id)
    order_path = workspace.parent / "detailed-design/order.json"
    order_before = sha256_file(order_path)
    fixture_authority = {
        "row": {"request_id": work_order},
        "spec": {"stop_after": "SWE.3", "phase": "SWE.3"},
        "campaign": SimpleNamespace(sha256="fixture", commit="fixture"),
        "lineage": SimpleNamespace(factory_revision=actual_revision["commit"], profile=profile_id,
                                   run_model=roles["author"], sha256="fixture"),
        "grant": SimpleNamespace(view=lambda: {"fixture_only": True}),
        "order_digest": "fixture",
    }
    monkeypatch.setattr(line_recovery, "bind_order", lambda *args, **kwargs: fixture_authority)

    def bind():
        return line_recovery.bind(None, "fixture-order", "fixture-attempt", workspace=workspace,
                                  campaign_path=tmp_path / "fixture-campaign")

    assert revision_calls == [True]
    with pytest.raises(line_recovery.BindingRefused, match="SOURCE_MODEL_PROFILE_INVALID"):
        bind()
    assert not (workspace / ".forge-run/model-profile.json").exists()
    assert attestation(workspace)["decision"] == "UNKNOWN"
    run_model = tomllib.loads(config.read_text())["run"]["model"]
    assert run_model == {"provider": selected["provider"], "name": roles["author"]}
    client = SimpleNamespace(usage=lambda _run_id: {"stages": []})
    assert governor.check_run("fixture-run", {}, workspace, client=client, cancel=False)["status"] == "WITHIN_BUDGET"

    manifest_path = workspace / ".forge-run/manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    assert manifest["factory_revision"] == {**fixture_revision, "basis": "recorded_at_prepare"}
    assert manifest["local_profile"] == {
        "id": profile_id, "version": selected["version"], "config": selected["_path"],
        "config_sha256": selected["_sha256"],
        **({"semantic_profile": "register-io-0.2"}
           if selected.get("safec", {}).get("engine", {}).get("semantic_profile") == "register-io-0.2" else {}),
    }
    assert sha256_file(architecture / FINAL) == upstream_before
    assert sha256_file(order_path) == order_before

    def fail_workflow_write(*args, **kwargs):
        raise OSError("fixture workflow write failed")

    monkeypatch.setattr(swe3_order, "write_run", fail_workflow_write)
    failed_work_order = "EGM-NATIVE-PREPARE-WRITE-FAILURE"
    with pytest.raises(OSError, match="fixture workflow write failed"):
        swe3_order.prepare(failed_work_order, architecture, profile_id)
    failed_detail = tmp_path / "workorders" / failed_work_order / "detailed-design"
    assert not (failed_detail / "status.json").exists()
    assert not (failed_detail / "order.json").exists()

    def unobserved_revision(*, require_observed=False):
        assert require_observed
        raise subprocess.CalledProcessError(1, ["git", "status"])

    monkeypatch.setattr(workorder, "factory_revision", unobserved_revision)
    unknown_work_order = "EGM-NATIVE-PREPARE-UNOBSERVED-SOURCE"
    with pytest.raises(subprocess.CalledProcessError):
        swe3_order.prepare(unknown_work_order, architecture, profile_id)
    assert not (tmp_path / "workorders" / unknown_work_order).exists()


def test_factory_revision_requires_successful_git_observation_when_requested(monkeypatch):
    import subprocess

    from forge_factory import workorder

    def run(argv, *, check, **kwargs):
        if argv[1] == "status":
            if check:
                raise subprocess.CalledProcessError(1, argv)
            return subprocess.CompletedProcess(argv, 1, "", "git status failed")
        value = "a" * 40 if argv[-1] == "HEAD" and "--abbrev-ref" not in argv else "fixture"
        return subprocess.CompletedProcess(argv, 0, value, "")

    monkeypatch.setattr(workorder.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        workorder.factory_revision(require_observed=True)


def test_actual_factory_structured_continuation_keeps_declared_role_and_serve_map(source, monkeypatch):
    from forge_factory.workflow.builder import binding_for, build

    ws, job, profile = source
    monkeypatch.setenv("FORGE_LRTX_ROOT", str(ws / "runtime"))
    graph, nodes = build(
        "WO-FIXTURE",
        phases=["SWE.1"],
        stop_after="SWE.1",
        structured={
            "phases": ["SWE.1"],
            "inspect_phases": ["SWE.1"],
            "model": "author-model",
            "author_model": "author-model",
            "inspector_model": "inspector-model",
        },
    )
    (ws / ".forge-run/workflow.fabro").write_text(graph)
    binding_for("WO-FIXTURE", str(ws), nodes).dump(ws / ".forge-run/binding.json")
    ref = C.capture(ws, job, profile)
    context = json.loads(__import__("pathlib").Path(ref["path"]).read_text())
    assert context["nodes"]["swe1_author_more"]["role"] == "swe1-author"
    assert context["nodes"]["swe1_inspector_more"]["model"] == "inspector-model"
