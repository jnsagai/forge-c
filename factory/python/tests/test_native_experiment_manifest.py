"""Model-free matched-manifest, actual fixture signatures and Git treatment checks."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from forge_factory.afo import authz, native_experiment_manifest as native, policy
from forge_factory.afo.durable import Refused, canonical, digest, immutable_json
from forge_factory.afo.private_prepared_launch import _Snapshot
from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import continuous_improvement as cia, profile
from forge_factory.lrtx.compute_profile import REFERENCE_GGUF
from forge_factory.lrtx.swe3_handoff import accepted_architecture
from test_grouped_native_source import prepared  # noqa: F401
from test_swe3_cpu_qualification import runtime
from test_continuous_improvement import evidence, setup


def private_dir(root, relative):
    current = root
    for part in Path(relative).parts:
        current /= part
        if not current.exists():
            current.mkdir(mode=0o700)
            current.chmod(0o700)
    return current


def record(root, value, suffix):
    sha = digest(value)
    directory = private_dir(root, "state/afo/qualification-manifests")
    path = directory / (sha + suffix)
    assert immutable_json(path, value) == sha
    return {"path": str(path), "sha256": sha}


def write_manifest(root, doc):
    ref = native.manifest_ref(doc)
    path = root / "state" / ref["path"]
    private_dir(root, "state/afo/qualification-manifests")
    assert immutable_json(path, doc) == ref["sha256"]
    return ref


def fixture_document(root):
    selected = profile.load("cpu")
    aliases = profile.role_models(selected)
    roles = {
        role: {"model": alias, "model_digest": selected["models"]["allowed"][alias]["digest"].removeprefix("sha256:"),
               "weight_sha256": REFERENCE_GGUF[role], "precision": selected["models"]["allowed"][alias]["quantization"],
               "skill_sha256": digest(role), "context_tokens": selected["runtime"]["context_limit_tokens"]}
        for role, alias in aliases.items()
    }
    now = datetime.now(timezone.utc)
    expiry = now + timedelta(minutes=10)
    fake_ref = {"path": str(root / "placeholder.json"), "sha256": "1" * 64}
    native_runtime = {"path": str(root / "run/compute-runtime.json"), "sha256": "2" * 64}
    cases = []
    for index, kind in enumerate(("positive", "seeded-negative", "holdout"), 1):
        arms = {}
        for arm, digit in (("baseline", "a"), ("candidate", "b")):
            ident = f"{index}-{arm}"
            name = "WO-EXP-" + ident
            arms[arm] = {"work_order": name, "revision": digit * 40, "tree_sha256": digit * 64,
                         "export_sha256": digest("export-" + digit), "source_proof_ref": fake_ref.copy(),
                         "grouped_source_ref": {"path": str(root / "state/workorders" / name / "grouped-source.json"),
                                                "sha256": digest(name)},
                         "line_control_authorization_id": "AUTH-CONTROL-" + ident,
                         "line_policy_authorization_id": "AUTH-LINE-" + ident,
                         "manifest_authorization_id": "AUTH-MANIFEST-" + ident,
                         "policy_sha256": digest("policy-" + ident), "cpu_runtime_ref": native_runtime.copy(),
                         "role_trials": {role: {"path": f"afo/product-role-trials/{digest(ident + role)}.json",
                                                "sha256": digest(ident + role)} for role in native.ROLES},
                         "mission": {"mission_id": "mission-" + ident, "lineage": "lineage-" + ident,
                                     "limits": {"max_attempts": 2, "max_jobs": 2, "max_requests": 8, "max_tokens": 400000,
                                                "max_tools": 10, "max_corrections": 1,
                                                "deadline": (expiry - timedelta(seconds=30)).timestamp()}}}
        cases.append({"case_id": f"case-{index}", "repeat": 1, "kind": kind, "upstream_order": "WO-APPROVED",
                      "input_receipt": "3" * 64, "swe1_source_sha256": "4" * 64, "oracle_ref": fake_ref.copy(), "arms": arms})
    doc = {"schema": native.SCHEMA, "experiment_id": "EXP-001", "scope": "ISOLATED_CPU_NATIVE_SWE3",
           "proposal_sha256": "5" * 64, "evidence_sha256": "6" * 64, "consensus_ref": fake_ref.copy(),
           "valid_from_utc": (now - timedelta(seconds=10)).isoformat(), "expires_utc": expiry.isoformat(),
           "profile": "cpu", "profile_sha256": selected["_sha256"], "roles": roles,
           "acceptance_policy_sha256": "7" * 64, "treatment": {
               "path": "factory/python/forge_factory/lrtx/swe3_design.py", "assignment": "proposal_instructions",
               "baseline_assignment_sha256": "8" * 64, "candidate_assignment_sha256": "9" * 64, "patch_sha256": "0" * 64},
           "resource_bounds": {"cpu_ids": [20, 21], "max_memory_mib": 100000, "min_available_memory_mib": 16384,
                               "max_wall_seconds": 10000},
           "cache_policy": "fresh-private-serving-lifetime-per-arm", "thresholds": {
               "quality": "no-regression-and-zero-mandatory-holds",
               "min_author_token_reduction_ratio": 0.1, "min_wall_seconds_reduction_ratio": 0.05}, "cases": cases}
    doc["paired_inputs_sha256"] = native.paired_inputs(doc)
    return doc


@pytest.fixture
def document(tmp_path):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    root.chmod(0o700)
    return root, fixture_document(root)


def test_manifest_canonical_and_descriptor_scope(document):
    root, doc = document
    ref = write_manifest(root, doc)
    assert native.load(ref, root) == doc
    path = root / "state" / ref["path"]
    duplicate = path.with_suffix(".hardlink")
    os.link(path, duplicate)
    try:
        with pytest.raises(Refused, match=native.INVALID):
            native.load(ref, root)
    finally:
        duplicate.unlink()
    assert native.load(ref, root) == doc
    noncanonical = json.dumps(doc).encode()
    sha = hashlib.sha256(noncanonical).hexdigest()
    changed = {"path": f"{native.DIRECTORY}/{sha}.json", "sha256": sha}
    other = root / "state" / changed["path"]
    other.write_bytes(noncanonical)
    other.chmod(0o400)
    with pytest.raises(Refused, match=native.INVALID):
        native.load(changed, root)


@pytest.mark.parametrize("change", ["float-repeat", "duplicate-order", "duplicate-mission", "duplicate-grant",
                                    "model-swap", "same-revision", "same-tree", "wrong-inputs", "expired-interval",
                                    "unknown-field", "missing-holdout", "wrong-trial-path"])
def test_manifest_refuses_changed_finite_pair(document, change):
    root, doc = document
    first = doc["cases"][0]["arms"]["baseline"]
    second = doc["cases"][0]["arms"]["candidate"]
    if change == "float-repeat":
        doc["cases"][0]["repeat"] = 1.0
        doc["paired_inputs_sha256"] = native.paired_inputs(doc)
    elif change == "duplicate-order":
        second["work_order"] = first["work_order"]
    elif change == "duplicate-mission":
        second["mission"]["mission_id"] = first["mission"]["mission_id"]
    elif change == "duplicate-grant":
        second["manifest_authorization_id"] = first["line_control_authorization_id"]
    elif change == "model-swap":
        doc["roles"]["inspector"]["model"] = doc["roles"]["author"]["model"]
    elif change == "same-revision":
        second["revision"] = first["revision"]
    elif change == "same-tree":
        second["tree_sha256"] = first["tree_sha256"]
    elif change == "wrong-inputs":
        doc["cases"][0]["input_receipt"] = "0" * 64
    elif change == "expired-interval":
        doc["expires_utc"] = doc["valid_from_utc"]
    elif change == "unknown-field":
        doc["accepted"] = True
    elif change == "missing-holdout":
        doc["cases"][-1]["kind"] = "positive"
        doc["paired_inputs_sha256"] = native.paired_inputs(doc)
    elif change == "wrong-trial-path":
        first["role_trials"]["author"]["sha256"] = "0" * 64
    with pytest.raises(Refused, match=native.INVALID):
        native.load(write_manifest(root, doc), root)


def consensus(root, tmp_path):
    fixture = tmp_path / "cia"
    fixture.mkdir()
    store, cfg, _ = setup(fixture)
    brief = evidence(store)
    proposal = store.propose(brief, "fixture", "fixture-skill", cia.ModelProposal(
        question="Which isolated request costs should be measured?",
        hypothesis="A bounded instruction may reduce unnecessary output."))
    store.review("supervisor", cfg, datetime.now(timezone.utc).timestamp())
    with pytest.raises(ValueError):
        store.qualification_consensus(proposal, brief)
    store.review("maintainer", cfg, datetime.now(timezone.utc).timestamp())
    value = store.qualification_consensus(proposal, brief)
    return record(root, value, ".consensus.json"), proposal, brief, value


def test_consensus_requires_original_two_role_receipts(document, tmp_path):
    root, _ = document
    ref, proposal, brief, value = consensus(root, tmp_path)
    assert native.verify_consensus(ref, proposal, brief, root) == value
    changed = deepcopy(value)
    changed["reviews"]["maintainer"]["decision"] = "DECLINE"
    changed["reviews"]["maintainer"]["sha256"] = digest({
        key: item for key, item in changed["reviews"]["maintainer"].items() if key != "sha256"})
    with pytest.raises(Refused, match=native.CONSENSUS):
        native.verify_consensus(record(root, changed, ".consensus.json"), proposal, brief, root)
    changed = deepcopy(value)
    changed["approval"]["reviews"]["supervisor"] = "0" * 64
    with pytest.raises(Refused, match=native.CONSENSUS):
        native.verify_consensus(record(root, changed, ".consensus.json"), proposal, brief, root)
    changed = deepcopy(value)
    del changed["reviews"]["supervisor"]
    with pytest.raises(Refused, match=native.CONSENSUS):
        native.verify_consensus(record(root, changed, ".consensus.json"), proposal, brief, root)
    changed = deepcopy(value)
    review = changed["reviews"]["maintainer"]
    review["reason"] = "a" * (cia.CONSENSUS_ROW_LIMIT + 1)
    review["sha256"] = digest({key: item for key, item in review.items() if key != "sha256"})
    changed["approval"]["reviews"]["maintainer"] = review["sha256"]
    with pytest.raises(Refused, match=native.CONSENSUS):
        native.verify_consensus(record(root, changed, ".consensus.json"), proposal, brief, root)


def test_treatment_normalizes_only_literal_wording_not_formatted_expressions():
    def structure(expression):
        return native._assignment(b"proposal_instructions = " + expression)[-1]

    baseline = b'f"Specify {mapping[\'base\']!r:>10}" + EARS_FORMAT'
    assert structure(baseline) == structure(b'f"Describe {mapping[\'base\']!r:>10}" + EARS_FORMAT')
    assert structure(baseline) != structure(b'f"Specify {mapping[\'other\']!r:>10}" + EARS_FORMAT')
    assert structure(baseline) != structure(b'f"Specify {mapping[\'base\']!r:>20}" + EARS_FORMAT')
    assert structure(b'"Describe " + choose("base")') != structure(b'"Describe " + choose("other")')


def test_exact_treatment_only_changes_the_approved_assignment(document, tmp_path, monkeypatch):
    from forge_factory.reliability.promotion import tree_sha256

    root, doc = document
    repo = tmp_path / "treatment"
    repo.mkdir()
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", *args],
                              cwd=repo, check=True, capture_output=True).stdout
    git("init", "-q")
    path = doc["treatment"]["path"]
    source = repo / path
    source.parent.mkdir(parents=True)
    for role in native.ROLES:
        skill = repo / ".fabro/skills" / ("swe3-" + role) / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(role)
        doc["roles"][role]["skill_sha256"] = hashlib.sha256(role.encode()).hexdigest()
    prefix = b'EARS_FORMAT = " fixed"\ndef example(op):\n    '
    suffix = b"\n    return proposal_instructions\n"
    old = b'proposal_instructions = f"Specify {op} in detail." + EARS_FORMAT'
    new = b'proposal_instructions = f"Specify {op}." + EARS_FORMAT'
    source.write_bytes(prefix + old + suffix)
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD").decode().strip()
    doc["treatment"]["baseline_assignment_sha256"] = hashlib.sha256(old).hexdigest()

    def candidate(assignment, trailing=suffix):
        source.write_bytes(prefix + assignment + trailing)
        git("add", path)
        git("commit", "-qm", "candidate")
        changed = git("rev-parse", "HEAD").decode().strip()
        for case in doc["cases"]:
            for name, revision in (("baseline", base), ("candidate", changed)):
                arm = case["arms"][name]
                arm["revision"] = revision
                arm["tree_sha256"] = tree_sha256(revision, repo)
                arm["export_sha256"] = hashlib.sha256(git("archive", "--format=tar", "--prefix=forge-c/", revision)).hexdigest()
        doc["treatment"]["candidate_assignment_sha256"] = hashlib.sha256(assignment).hexdigest()
        doc["treatment"]["patch_sha256"] = hashlib.sha256(git("diff", "--binary", "--full-index", "--no-renames",
            "--no-ext-diff", "--no-color", "--no-prefix", base, changed, "--", path)).hexdigest()

    candidate(new)
    assert native.verify_treatment(repo, doc)

    from forge_factory.afo import line_launcher as LL, line_recovery_worker
    cfg = LL.LineConfig(launch_dir=tmp_path, repo=repo, stack_root=root, runs_root=tmp_path / "runs",
                        gpu_lock=root / "resource.lock", python=Path(sys.executable), fabro_host_port=38080,
                        inputs_cache=None, references=(), guard=(), log=None)
    monkeypatch.setenv("FORGE_DATA_ROOT", str(root))
    monkeypatch.setenv("FORGE_STATE_DIR", str(root / "state"))
    for name, value in line_recovery_worker.config_environment(cfg).items():
        monkeypatch.setenv(name, value)
    pair = doc["cases"][0]["arms"]
    old_umask = os.umask(0o077)
    try:
        for name, arm in pair.items():
            order = LL.Order(arm["work_order"], arm["revision"], "fixture", "cpu", doc["roles"]["author"]["model"])
            worktree, _ = LL.ensure_worktree(cfg, order, arm["revision"])
            # This small Git fixture exercises source-proof custody and export
            # identity, independently of the real grouped accepted-input tests.
            source_receipt = {"work_order": arm["work_order"], "factory_revision": arm["revision"],
                              "source_worktree": str(worktree), "example": "fixture"}
            group_path = private_dir(root, "state/workorders/" + arm["work_order"]) / "grouped-source.json"
            arm["grouped_source_ref"] = {"path": str(group_path), "sha256": immutable_json(group_path, source_receipt)}
            proof = {"schema": native.SOURCE_SCHEMA, **{key: arm[key] for key in
                     ("revision", "tree_sha256", "export_sha256", "grouped_source_ref")},
                     "patch_sha256": doc["treatment"]["patch_sha256"],
                     "assignment_sha256": doc["treatment"][name + "_assignment_sha256"],
                     "profile_sha256": doc["profile_sha256"],
                     "role_skill_sha256": {role: doc["roles"][role]["skill_sha256"] for role in native.ROLES}}
            arm["source_proof_ref"] = record(root, proof, ".source.json")
        # A self-consistent four-field receipt is not a prepared order.
        with pytest.raises(Refused, match=native.SOURCE):
            native.verify_source_proof(pair["baseline"], doc, repo, root)
        foreign = deepcopy(pair["baseline"])
        foreign["source_proof_ref"] = pair["candidate"]["source_proof_ref"]
        with pytest.raises(Refused, match=native.SOURCE):
            native.verify_source_proof(foreign, doc, repo, root)
    finally:
        os.umask(old_umask)

    candidate(b'proposal_instructions = f"Specify {op.upper()}." + EARS_FORMAT')
    with pytest.raises(Refused, match=native.SOURCE):
        native.verify_treatment(repo, doc)
    candidate(new, suffix + b"# outside\n")
    with pytest.raises(Refused, match=native.SOURCE):
        native.verify_treatment(repo, doc)
    source.chmod(0o755)
    candidate(new)
    with pytest.raises(Refused, match=native.SOURCE):
        native.verify_treatment(repo, doc)


def prepare_candidate(cfg, spec, control, document, monkeypatch, request):
    from forge_factory.afo import grouped_native_source as grouped, line_launcher as LL, line_recovery_worker
    from forge_factory.reliability.promotion import tree_sha256

    pair = document["cases"][0]["arms"]
    candidate = pair["candidate"]
    new_spec = {**spec, "wo": candidate["work_order"]}
    order = LL.Order(new_spec["wo"], spec["revision"], spec["example"], "cpu", spec["run_model"],
                     stop_after="SWE.3", resume_from=spec["resume_from"])
    worktree, _ = LL.ensure_worktree(cfg, order, spec["revision"])
    request.addfinalizer(lambda: LL._git(cfg.repo, "worktree", "remove", "--force", str(worktree), check=True))
    for name, value in line_recovery_worker.config_environment(cfg).items():
        monkeypatch.setenv(name, value)

    path = document["treatment"]["path"]
    source = worktree / path
    old = source.read_bytes()
    changed = old.replace(b"Specify {op} for the downstream unit-test author.",
                          b"Specify {op} for the unit-test author.", 1)
    assert changed != old
    source.write_bytes(changed)
    subprocess.run(["git", "add", path], cwd=worktree, check=True)
    subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "isolated wording treatment"], cwd=worktree, check=True)
    revision = LL.resolve_rev(worktree, "HEAD")
    new_spec["revision"] = revision
    for case in document["cases"]:
        for name, commit in (("baseline", spec["revision"]), ("candidate", revision)):
            arm = case["arms"][name]
            arm.update(revision=commit, tree_sha256=tree_sha256(commit, cfg.repo),
                       export_sha256=native._export_sha(cfg.repo, commit))
    document["treatment"]["baseline_assignment_sha256"] = native.sha256_bytes(native._assignment(old)[1])
    document["treatment"]["candidate_assignment_sha256"] = native.sha256_bytes(native._assignment(changed)[1])
    document["treatment"]["patch_sha256"] = native.sha256_bytes(native._git(
        cfg.repo, "diff", "--binary", "--full-index", "--no-renames", "--no-ext-diff",
        "--no-color", "--no-prefix", spec["revision"], revision, "--", path))

    baseline = grouped.verify(cfg, spec, control)
    graph = baseline["graph_render"]
    toml = baseline["toml_render"]
    env = {**os.environ, **graph["variables"], **toml["variables"],
           "FORGE_REPO_ROOT": str(worktree), "PYTHONPATH": str(worktree / "factory/python"),
           "PYTHONDONTWRITEBYTECODE": "1"}
    script = """
import json, sys
from pathlib import Path
from forge_factory.fabro.runconfig import run_render_context
from forge_factory.lrtx.swe3_order import prepare, graph_render_context
contexts = {'graph': graph_render_context('cpu'), 'toml': run_render_context()}
prepare(sys.argv[1], Path(sys.argv[2]), 'cpu', graph_context=contexts['graph'], toml_context=contexts['toml'])
print(json.dumps(contexts))
"""
    archive = cfg.stack_root / "inputs" / spec["resume_from"] / "architecture"
    result = subprocess.run([str(cfg.python), "-B", "-c", script, new_spec["wo"], str(archive)],
                            cwd=worktree, env=env, text=True, capture_output=True, check=True, timeout=90)
    contexts = json.loads(result.stdout)
    candidate["grouped_source_ref"] = grouped.freeze(cfg, new_spec, contexts["graph"], contexts["toml"],
                                                     control["operations_intent"])
    for name, arm in pair.items():
        proof = {"schema": native.SOURCE_SCHEMA, **{key: arm[key] for key in ("revision", "tree_sha256",
                 "export_sha256", "grouped_source_ref")}, "patch_sha256": document["treatment"]["patch_sha256"],
                 "assignment_sha256": document["treatment"][name + "_assignment_sha256"],
                 "profile_sha256": document["profile_sha256"],
                 "role_skill_sha256": {role: document["roles"][role]["skill_sha256"] for role in native.ROLES}}
        arm["source_proof_ref"] = record(cfg.stack_root, proof, ".source.json")
    assert native.verify_source_proof(pair["baseline"], document, cfg.repo, cfg.stack_root)["revision"] == spec["revision"]
    return new_spec


def test_selected_manifest_intersects_real_fixture_grants_and_prepared_source(prepared, tmp_path, monkeypatch, request):
    cfg, spec, workspace, source_control = prepared
    root = cfg.stack_root
    doc = fixture_document(root)
    case = doc["cases"][0]
    arm = case["arms"]["baseline"]
    for row in doc["cases"]:
        row["arms"]["baseline"]["revision"] = spec["revision"]
    arm["work_order"] = spec["wo"]
    arm["grouped_source_ref"] = source_control["grouped_source_ref"]
    doc["acceptance_policy_sha256"] = digest(json.loads((workspace / ".forge-run/manifest.json").read_bytes())["quality"])
    case["upstream_order"] = spec["resume_from"]
    snapshot = _Snapshot(root)
    handoff = accepted_architecture(root / "inputs" / spec["resume_from"] / "architecture", read_bytes=snapshot.read_archive)
    case["input_receipt"] = handoff["receipt_sha256"]
    case["swe1_source_sha256"] = digest(handoff["source"])
    snapshot.recheck()
    oracle = private_dir(root, "state/lrtx/qualification-audits") / "fixture-oracle.json"
    case["oracle_ref"] = {"path": str(oracle), "sha256": immutable_json(oracle, {"fixture": "independent input"})}
    doc["paired_inputs_sha256"] = native.paired_inputs(doc)
    for role in native.ROLES:
        doc["roles"][role]["skill_sha256"] = hashlib.sha256(
            (REPO_ROOT / ".fabro/skills" / ("swe3-" + role) / "SKILL.md").read_bytes()).hexdigest()
    doc["consensus_ref"], doc["proposal_sha256"], doc["evidence_sha256"], _ = consensus(root, tmp_path)

    runtime_path = private_dir(root, "run") / "compute-runtime.json"
    runtime_ref = {"path": str(runtime_path), "sha256": immutable_json(runtime_path, runtime(root).model_dump(mode="json"))}
    for row in doc["cases"]:
        for item in row["arms"].values():
            item["cpu_runtime_ref"] = runtime_ref
    candidate_spec = prepare_candidate(cfg, spec, source_control, doc, monkeypatch, request)

    authority = tmp_path / "manifest-grants"
    authority.mkdir()
    key = authority / "fixture-signing-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    signers = authority / "allowed-signers"
    signers.write_bytes(b"fixture " + key.with_suffix(".pub").read_bytes())
    monkeypatch.setattr(authz, "AUTH_DIR", authority)
    monkeypatch.setattr(authz, "ALLOWED_SIGNERS", signers)
    monkeypatch.setattr(authz, "REVOKED", authority / "revoked.txt")
    raw_policy = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    raw_policy.update(mode="PILOT", authorization_ref=arm["line_control_authorization_id"])
    path = authority / "policy.yaml"
    path.write_text(yaml.safe_dump(raw_policy))
    monkeypatch.setenv("FORGE_AFO_POLICY", str(path))
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_RECORD", raising=False)
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_SHA256", raising=False)
    arm["policy_sha256"] = digest(raw_policy)
    ref = write_manifest(root, doc)
    control = {**source_control, "native_experiment_ref": ref, "authorization_ref": arm["line_control_authorization_id"],
               "policy_sha256": arm["policy_sha256"], "cpu_runtime_ref": runtime_ref, "mission": arm["mission"],
               "product_role_trials": {doc["roles"][role]["model"]: arm["role_trials"][role] for role in native.ROLES},
               "product_role_trial": None, "role_capabilities": {"fixture": "original"}}
    spec = {**spec, "authorization_id": arm["line_policy_authorization_id"]}
    aliases = [doc["roles"][role]["model"] for role in native.ROLES]
    now = datetime.now(timezone.utc)

    def signed(aid, runbook, models, *, signer=key, approver="fixture", expiry=None):
        grant = {"schema_version": "1.0", "authorization_id": aid, "approver": approver,
                 "approval_evidence_ref": "fixture:experiment-authority",
                 "issued_utc": (now - timedelta(seconds=5)).isoformat(),
                 "expires_utc": expiry or doc["expires_utc"], "policy_sha256": arm["policy_sha256"], "mode": "PILOT",
                 "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
                 "scope": {"order_ids": [spec["wo"]], "driver_classes": [spec["driver_class"]], "models": models},
                 "signature_ref": aid + ".sig", "signed_runbook_ref": runbook}
        grant_path = authority / (aid + ".json")
        grant_path.write_bytes(canonical(grant))
        authz.sign(grant_path, signer)

    models = ["cpu", *aliases]
    signed(arm["line_control_authorization_id"], "line-recovery-014:" + digest(control), models)
    signed(arm["manifest_authorization_id"], "sha256:" + digest(doc), models)
    eff = policy.load()
    assert eff.mode == "PILOT", eff.issues
    assert native.select(doc, spec, control, eff, root) == {
        "case_id": case["case_id"], "repeat": case["repeat"], "arm": "baseline", "manifest_sha256": ref["sha256"]}
    original = control["authorization_ref"]
    with pytest.raises(Refused, match="LINE_RECOVERY_CONTROL_NOT_OWNER_SIGNED"):
        native.select(doc, spec, {**control, "role_capabilities": {}}, eff, root)
    signed(original, "line-recovery-014:" + digest(control), models,
           expiry=(now - timedelta(seconds=1)).isoformat())
    with pytest.raises(Refused, match="AUTH_NOT_CURRENT"):
        native.select(doc, spec, control, eff, root)
    signed(original, "line-recovery-014:" + digest(control), models)
    signature = authority / (original + ".sig")
    raw_signature = signature.read_bytes()
    signature.unlink()
    with pytest.raises(Refused, match="AUTH_SIGNATURE_INVALID"):
        native.select(doc, spec, control, eff, root)
    signature.write_bytes(raw_signature)
    alternate = authority / "second-fixture-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(alternate)], check=True)
    with signers.open("ab") as stream:
        stream.write(b"other-fixture " + alternate.with_suffix(".pub").read_bytes())
    signed(arm["manifest_authorization_id"], "sha256:" + digest(doc), models, signer=alternate, approver="other-fixture")
    with pytest.raises(Refused, match=native.AUTHORITY):
        native.select(doc, spec, control, eff, root)
    signed(arm["manifest_authorization_id"], "sha256:" + digest(doc), models)
    graph = workspace / ".forge-run/workflow.fabro"
    saved = graph.read_bytes()
    try:
        graph.write_bytes(saved + b"\n")
        with pytest.raises(Refused, match=native.SOURCE):
            native.select(doc, spec, control, eff, root)
    finally:
        graph.write_bytes(saved)
    candidate_graph = root / "state/workorders" / candidate_spec["wo"] / "workspace/.forge-run/workflow.fabro"
    saved = candidate_graph.read_bytes()
    try:
        candidate_graph.write_bytes(saved + b"\n")
        with pytest.raises(Refused, match=native.SOURCE):
            native.verify_source_proof(arm, doc, cfg.repo, root)
    finally:
        candidate_graph.write_bytes(saved)
    with pytest.raises(Refused, match=native.ARM):
        native.select(doc, {**spec, "authorization_id": "AUTH-FOREIGN-LINE"}, control, eff, root)
    with pytest.raises(Refused, match=native.ARM + ":REV_UNKNOWN"):
        native.select(doc, {**spec, "revision": "f" * 40}, control, eff, root)
    with pytest.raises(Refused, match=native.ARM):
        native.select(doc, spec, {**control, "product_role_trials": {aliases[0]: arm["role_trials"]["inspector"]}}, eff, root)
    signed(arm["manifest_authorization_id"], "sha256:" + digest(doc), ["cpu", aliases[0]])
    with pytest.raises(Refused, match=native.AUTHORITY):
        native.select(doc, spec, control, eff, root)
    signed(arm["manifest_authorization_id"], "sha256:" + digest(doc), models)
    (authority / "revoked.txt").write_text(arm["manifest_authorization_id"] + "\n")
    with pytest.raises(Refused, match=native.AUTHORITY):
        native.select(doc, spec, control, eff, root)
