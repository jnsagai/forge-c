"""Finite paired native SWE.3 experiment evidence and existing grant intersection.

The functions are read-only: no queue, lease, service, inference or owner approval
is created here. Native dispatch still uses the original Line product gates.
"""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import re
import subprocess
import tempfile

from jsonschema import Draft202012Validator, FormatChecker, validators

from ..common import REPO_ROOT, canonical_json, sha256_bytes
from .durable import Refused, canonical, digest, strict_json
from .private_prepared_launch import _Snapshot

SCHEMA = "forge-c/native-swe3-experiment/1"
SOURCE_SCHEMA = "forge-c/native-experiment-source-proof/1"
DIRECTORY = "afo/qualification-manifests"
CONTRACT = REPO_ROOT / "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-swe3-experiment.schema.json"
MAX_BYTES = 4 * 1024 * 1024
HEX = re.compile(r"[a-f0-9]{64}")
ROLES = ("author", "inspector")
ARMS = ("baseline", "candidate")
INVALID = "NATIVE_EXPERIMENT_INVALID"
AUTHORITY = "NATIVE_EXPERIMENT_AUTHORITY_REFUSED"
CONSENSUS = "NATIVE_EXPERIMENT_CONSENSUS_CHANGED"
SOURCE = "NATIVE_EXPERIMENT_SOURCE_CHANGED"
ARM = "NATIVE_EXPERIMENT_ARM_CHANGED"


def _require(condition, code=INVALID):
    if not condition:
        raise Refused(code)


_TYPES = Draft202012Validator.TYPE_CHECKER.redefine(
    "integer", lambda _, value: type(value) is int
).redefine("number", lambda _, value: type(value) is int or (type(value) is float and math.isfinite(value)))
_Validator = validators.extend(Draft202012Validator, type_checker=_TYPES)


def _time(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _require(stamp.utcoffset() is not None)
    return stamp.timestamp()


def _reference(ref):
    _require(type(ref) is dict and set(ref) == {"path", "sha256"} and type(ref["path"]) is str
             and type(ref["sha256"]) is str and HEX.fullmatch(ref["sha256"]))


def _decoded(raw, expected_sha, code):
    try:
        _require(sha256_bytes(raw) == expected_sha, code)
        value = strict_json(raw, MAX_BYTES)
        _require(type(value) is dict and canonical_json(value) == raw, code)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise Refused(code) from None


def _record(root, ref, expected, code):
    try:
        _reference(ref)
        _require(root.is_absolute() and root.resolve(strict=True) == root, code)
        _require(ref["path"] == str(expected), code)
        snapshot = _Snapshot(root)
        raw = snapshot.read(expected, limit=MAX_BYTES, mode=0o400, code=code)
        value = _decoded(raw, ref["sha256"], code)
        snapshot.recheck()
        return value
    except (ValueError, OSError, TypeError, KeyError):
        raise Refused(code) from None


def manifest_ref(document):
    sha = digest(document)
    return {"path": f"{DIRECTORY}/{sha}.json", "sha256": sha}


def paired_inputs(document):
    return digest([{
        **{key: case[key] for key in ("case_id", "repeat", "kind", "upstream_order", "input_receipt", "swe1_source_sha256")},
        "oracle_sha256": case["oracle_ref"]["sha256"],
    } for case in document["cases"]])


def _arms(document):
    return [case["arms"][name] for case in document["cases"] for name in ARMS]


def validate_manifest(document):
    """Shape, canonical finite cross-field constraints and matched inputs."""
    from .mission_ledger import validate_limits

    try:
        _require(type(document) is dict and _Validator(strict_json(CONTRACT.read_bytes(), MAX_BYTES),
                 format_checker=FormatChecker()).is_valid(document))
        start, end = _time(document["valid_from_utc"]), _time(document["expires_utc"])
        _require(math.isfinite(start) and math.isfinite(end) and start < end)
        cases, arms = document["cases"], _arms(document)
        _require(len({(case["case_id"], case["repeat"]) for case in cases}) == len(cases)
                 and {case["kind"] for case in cases} == {"positive", "seeded-negative", "holdout"}
                 and paired_inputs(document) == document["paired_inputs_sha256"])
        for field in ("work_order", "line_control_authorization_id", "manifest_authorization_id"):
            _require(len({arm[field] for arm in arms}) == len(arms))
        for field in ("mission_id", "lineage"):
            _require(len({arm["mission"][field] for arm in arms}) == len(arms))
        grant_ids = [arm[field] for arm in arms for field in ("line_control_authorization_id", "manifest_authorization_id")]
        _require(len(set(grant_ids)) == len(grant_ids)
                 and not set(grant_ids) & {arm["line_policy_authorization_id"] for arm in arms})
        for arm in arms:
            validate_limits(arm["mission"]["limits"])
            _require(start < arm["mission"]["limits"]["deadline"] <= end)
            for role in ROLES:
                trial = arm["role_trials"][role]
                _require(trial["path"] == f"afo/product-role-trials/{trial['sha256']}.json")
        for field in ("revision", "tree_sha256", "export_sha256"):
            pair = [cases[0]["arms"][name][field] for name in ARMS]
            _require(pair[0] != pair[1] and all([case["arms"][name][field] for name in ARMS] == pair for case in cases))
        roles = document["roles"]
        for field in ("model", "model_digest", "weight_sha256"):
            _require(roles["author"][field] != roles["inspector"][field])
        _require(all(arm["cpu_runtime_ref"] == arms[0]["cpu_runtime_ref"] for arm in arms)
                 and document["treatment"]["baseline_assignment_sha256"] != document["treatment"]["candidate_assignment_sha256"])
        canonical(document)
        return document
    except (ValueError, TypeError, KeyError, OSError, RecursionError, OverflowError):
        raise Refused(INVALID) from None


def validate_ref(ref):
    _reference(ref)
    _require(ref == {"path": f"{DIRECTORY}/{ref['sha256']}.json", "sha256": ref["sha256"]})
    return ref


def load(ref, root):
    root = Path(root)
    validate_ref(ref)
    path = root / "state" / ref["path"]
    return validate_manifest(_record(root, {**ref, "path": str(path)}, path, INVALID))


def verify_consensus(ref, proposal, evidence, root):
    from ..lrtx.continuous_improvement import validate_qualification_consensus

    root = Path(root)
    try:
        _reference(ref)
        path = root / "state" / DIRECTORY / f"{ref['sha256']}.consensus.json"
        value = _record(root, ref, path, CONSENSUS)
        return validate_qualification_consensus(value, proposal, evidence)
    except (ValueError, TypeError, KeyError, OSError):
        raise Refused(CONSENSUS) from None


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, timeout=60).stdout


def _assignment(raw):
    """Identify the one approved wording assignment and preserve its surrounding source."""
    tree = ast.parse(raw.decode("utf-8"))
    assignments = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)
                   and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                   and node.targets[0].id == "proposal_instructions"]
    _require(len(assignments) == 1, SOURCE)
    node = assignments[0]
    lines = raw.splitlines(keepends=True)
    start = sum(map(len, lines[:node.lineno - 1])) + node.col_offset
    end = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    def normalize_wording(expression):
        if isinstance(expression, ast.Constant) and type(expression.value) is str:
            expression.value = ""
        elif isinstance(expression, ast.JoinedStr):
            for segment in expression.values:
                if isinstance(segment, ast.Constant) and type(segment.value) is str:
                    segment.value = ""
        elif isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Add):
            normalize_wording(expression.left)
            normalize_wording(expression.right)

    normalize_wording(node.value)
    return raw[:start], raw[start:end], raw[end:], ast.dump(node, include_attributes=False)


def _export_sha(repo, revision):
    with tempfile.TemporaryFile() as output:
        subprocess.run(["git", "archive", "--format=tar", "--prefix=forge-c/", revision],
                       cwd=repo, stdout=output, stderr=subprocess.PIPE, check=True, timeout=180)
        output.seek(0)
        return hashlib.file_digest(output, "sha256").hexdigest()


def verify_treatment(repo, document):
    """Check the exact single wording treatment and both exported Git trees."""
    from ..reliability.promotion import tree_sha256

    repo = Path(repo)
    try:
        pair = document["cases"][0]["arms"]
        baseline, candidate = [pair[name]["revision"] for name in ARMS]
        _require(all(type(revision) is str and re.fullmatch(r"[0-9a-f]{40}", revision)
                     for revision in (baseline, candidate)), SOURCE)
        path = document["treatment"]["path"]
        _require(path == "factory/python/forge_factory/lrtx/swe3_design.py", SOURCE)
        modes = [_git(repo, "ls-tree", "-z", revision, "--", path).split(b" ", 1)[0]
                 for revision in (baseline, candidate)]
        _require(modes[0] == modes[1] and modes[0] in (b"100644", b"100755"), SOURCE)
        _require(_git(repo, "diff", "--name-only", "-z", baseline, candidate).split(b"\0") == [
            path.encode(), b""], SOURCE)
        patch = _git(repo, "diff", "--binary", "--full-index", "--no-renames", "--no-ext-diff",
                     "--no-color", "--no-prefix", baseline, candidate, "--", path)
        _require(sha256_bytes(patch) == document["treatment"]["patch_sha256"], SOURCE)
        original = _assignment(_git(repo, "show", f"{baseline}:{path}"))
        changed = _assignment(_git(repo, "show", f"{candidate}:{path}"))
        _require(original[0] == changed[0] and original[2:] == changed[2:]
                 and original[1] != changed[1], SOURCE)
        for name, assigned in zip(ARMS, (original[1], changed[1])):
            arm = pair[name]
            revision = arm["revision"]
            _require(_git(repo, "rev-parse", "--verify", revision + "^{commit}").decode().strip() == revision
                     and tree_sha256(revision, repo) == arm["tree_sha256"]
                     and _export_sha(repo, revision) == arm["export_sha256"]
                     and sha256_bytes(assigned) == document["treatment"][name + "_assignment_sha256"], SOURCE)
            for role in ROLES:
                skill = _git(repo, "show", f"{revision}:.fabro/skills/swe3-{role}/SKILL.md")
                _require(sha256_bytes(skill) == document["roles"][role]["skill_sha256"], SOURCE)
        return True
    except (ValueError, TypeError, KeyError, OSError, UnicodeError, SyntaxError, subprocess.SubprocessError):
        raise Refused(SOURCE) from None


def _source_record(root, arm):
    path = root / "state/workorders" / arm["work_order"] / "grouped-source.json"
    value = _record(root, arm["grouped_source_ref"], path, SOURCE)
    _require(value.get("work_order") == arm["work_order"] and value.get("factory_revision") == arm["revision"], SOURCE)
    return value


def _source_proof(root, arm, document):
    ref = arm["source_proof_ref"]
    _reference(ref)
    path = root / "state" / DIRECTORY / f"{ref['sha256']}.source.json"
    expected = {"schema": SOURCE_SCHEMA, **{key: arm[key] for key in ("revision", "tree_sha256",
                "export_sha256", "grouped_source_ref")}, "patch_sha256": document["treatment"]["patch_sha256"],
                "assignment_sha256": document["treatment"][_selected_name(document, arm) + "_assignment_sha256"],
                "profile_sha256": document["profile_sha256"],
                "role_skill_sha256": {role: document["roles"][role]["skill_sha256"] for role in ROLES}}
    _require(_record(root, ref, path, SOURCE) == expected, SOURCE)
    return expected


def _selected_name(document, arm):
    names = [name for case in document["cases"] for name in ARMS if case["arms"][name] == arm]
    _require(len(names) == 1, ARM)
    return names[0]


def verify_source_proof(arm, document, repo, root):
    """Verify the actual checked treatment and exact protected paired worktrees."""
    from ..reliability.protect import runtime_module_specializations
    from . import grouped_native_source as grouped
    from .line_launcher import LineConfig

    root, repo = Path(root), Path(repo)
    try:
        validate_manifest(document)
        expected = _source_proof(root, arm, document)
        verify_treatment(repo, document)
        cfg = LineConfig.from_env()
        _require(cfg.repo == repo and cfg.stack_root == root, SOURCE)
        case = next(case for case in document["cases"] if arm in case["arms"].values())
        worktrees = []
        for name in ARMS:
            item = case["arms"][name]
            source = _source_record(root, item)
            spec = {"wo": item["work_order"], "revision": item["revision"], "phase": "SWE.3",
                    "stop_after": "SWE.3", "profile": "cpu", "purpose": "ASPICE_ONLY",
                    "resume_from": case["upstream_order"], "example": source["example"],
                    "driver_class": source["driver_class"], "run_model": document["roles"]["author"]["model"],
                    "quality": source["quality"], "quality_via": "FLAG"}
            control = {"grouped_source_ref": item["grouped_source_ref"], "profile": "cpu",
                       "source_revision": item["revision"], "profile_sha256": document["profile_sha256"],
                       "operations_intent": source["toml_render"]["variables"]["FORGE_OPERATIONS_INTENT"]}
            checked = grouped.verify(cfg, spec, control)
            _require(checked == source and checked["input_receipt"] == case["input_receipt"]
                     and digest(checked["quality"]) == document["acceptance_policy_sha256"], SOURCE)
            _source_proof(root, item, document)
            worktrees.append(Path(checked["source_worktree"]))
        _require(not runtime_module_specializations(*worktrees, [document["treatment"]["path"]]), SOURCE)
        return expected
    except (ValueError, KeyError, StopIteration, TypeError, OSError, subprocess.SubprocessError, RuntimeError):
        raise Refused(SOURCE) from None


def _grant(arm, spec, document, control, eff, now):
    from . import authz
    from .fault_observer import read_bytes
    from .line_recovery_control import signed_control_grant

    try:
        aid = arm["manifest_authorization_id"]
        grant = strict_json(read_bytes(authz.AUTH_DIR / f"{aid}.json", limit=MAX_BYTES), MAX_BYTES)
        roles = document["roles"]
        expected_models = {"cpu", *(roles[role]["model"] for role in ROLES)}
        actions = {"submit_workorder", "launch_workorder", "recover_workorder"}
        request = {"order_id": spec["wo"], "driver_class": spec["driver_class"], "model": "cpu"}
        original = signed_control_grant(control, eff, request)
        scope = grant["scope"]
        _require(grant["authorization_id"] == aid and grant["approver"] == original["approver"]
                 and grant["signed_runbook_ref"] == "sha256:" + digest(document)
                 and actions <= set(grant["allowed_actions"])
                 and set(scope["order_ids"]) == {spec["wo"]}
                 and set(scope["driver_classes"]) == {spec["driver_class"]}
                 and set(scope["models"]) == expected_models
                 and arm["mission"]["limits"]["deadline"] <= _time(grant["expires_utc"]), AUTHORITY)
        decision = authz.verify(grant, policy_sha256=eff.sha256, mode=eff.mode, base=authz.AUTH_DIR,
                                action="recover_workorder", request=request, now=now)
        if not decision.allow:
            raise Refused(AUTHORITY, decision.code)
        return grant
    except Refused as exc:
        if exc.code == AUTHORITY:
            raise
        raise Refused(AUTHORITY, exc.code) from None
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        raise Refused(AUTHORITY) from None


def _arm_inputs(root, case, arm, document, source):
    from ..lrtx.swe3_handoff import accepted_architecture
    from ..lrtx.compute_profile import LocalComputeRuntime, require_cpu_runtime

    snapshot = _Snapshot(root)
    arch = root / "inputs" / case["upstream_order"] / "architecture"
    upstream = accepted_architecture(arch, read_bytes=snapshot.read_archive)
    _require(upstream["receipt_sha256"] == case["input_receipt"] == source["input_receipt"]
             and digest(upstream["source"]) == case["swe1_source_sha256"], SOURCE)
    oracle = case["oracle_ref"]
    _reference(oracle)
    path = Path(oracle["path"])
    _require(path.is_relative_to(root / "state/lrtx/qualification-audits"), SOURCE)
    _require(sha256_bytes(snapshot.read(path, limit=MAX_BYTES, mode=0o400, code=SOURCE)) == oracle["sha256"], SOURCE)
    runtime = _record(root, arm["cpu_runtime_ref"], root / "run/compute-runtime.json", SOURCE)
    parsed = LocalComputeRuntime.model_validate(runtime)
    require_cpu_runtime(parsed)
    _require(all(parsed.weights[role].sha256 == document["roles"][role]["weight_sha256"] for role in ROLES), SOURCE)
    snapshot.recheck()


def select_control(document, control, eff, root, request):
    """Validate the signed selection using the existing authenticated queue request."""
    try:
        _require(load(control["native_experiment_ref"], root) == document, ARM)
        _require(isinstance(request, dict) and request.get("model") == "cpu"
                 and type(request.get("order_id")) is str and type(request.get("driver_class")) is str, AUTHORITY)
        matches = [(case, name, case["arms"][name]) for case in document["cases"] for name in ARMS
                   if case["arms"][name]["work_order"] == request["order_id"]]
        _require(len(matches) == 1, ARM)
        case, name, arm = matches[0]
        now = datetime.now(timezone.utc)
        _require(_time(document["valid_from_utc"]) <= now.timestamp() < arm["mission"]["limits"]["deadline"]
                 <= _time(document["expires_utc"]) and eff.mode in ("PILOT", "ACTIVE"), AUTHORITY)
        roles = document["roles"]
        expected_trials = {roles[role]["model"]: arm["role_trials"][role] for role in ROLES}
        _require(control["profile"] == "cpu" and control["profile_sha256"] == document["profile_sha256"]
                 and control["source_revision"] == arm["revision"]
                 and control["authorization_ref"] == eff.get("authorization_ref") == arm["line_control_authorization_id"]
                 and control["policy_sha256"] == eff.sha256 == arm["policy_sha256"]
                 and control["mission"] == arm["mission"] and control["cpu_runtime_ref"] == arm["cpu_runtime_ref"]
                 and control["grouped_source_ref"] == arm["grouped_source_ref"]
                 and control.get("product_role_trials") == expected_trials and control.get("product_role_trial") is None, ARM)
        verify_consensus(document["consensus_ref"], document["proposal_sha256"], document["evidence_sha256"], root)
        _grant(arm, {"wo": request["order_id"], "driver_class": request["driver_class"]}, document, control, eff, now)
        return case, name, arm
    except Refused:
        raise
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        raise Refused(ARM) from None


def select(document, spec, control, eff, root):
    """Intersect the selected arm with the actual protected source and signed authority."""
    selected, _ = select_source(document, spec, control, eff, root)
    return selected


def select_source(document, spec, control, eff, root, *, cfg=None, runtime=False, native_environment=False):
    from ..lrtx.profile import load as load_profile, role_models
    from .line_launcher import LaunchError, LineConfig, resolve_rev
    from . import grouped_native_source as grouped

    root = Path(root)
    try:
        case, name, arm = select_control(document, control, eff, root,
                                         {"order_id": spec["wo"], "driver_class": spec["driver_class"], "model": spec["profile"]})
        roles = document["roles"]
        _require(arm["revision"] == resolve_rev(REPO_ROOT, spec["revision"])
                 and spec["authorization_id"] == arm["line_policy_authorization_id"]
                 and spec.get("phase") == spec.get("stop_after") == "SWE.3" and spec.get("purpose") == "ASPICE_ONLY"
                 and spec["resume_from"] == case["upstream_order"] and spec["run_model"] == roles["author"]["model"], ARM)
        selected = load_profile("cpu")
        _require(selected["_sha256"] == document["profile_sha256"]
                 and role_models(selected) == {role: roles[role]["model"] for role in ROLES}, ARM)
        for role in ROLES:
            identity = selected["models"]["allowed"][roles[role]["model"]]
            _require(identity["digest"].removeprefix("sha256:") == roles[role]["model_digest"]
                     and identity["quantization"] == roles[role]["precision"]
                     and selected["runtime"]["context_limit_tokens"] == roles[role]["context_tokens"], ARM)
        cfg = cfg or LineConfig.from_env(log=False)
        _require(cfg.stack_root == root, SOURCE)
        try:
            source = grouped.verify(cfg, spec, control, runtime=runtime, native_environment=native_environment)
        except Refused as exc:
            raise Refused(SOURCE, exc.code) from None
        _require(source == _source_record(root, arm), SOURCE)
        _require(source["profile"] == "cpu" and source["profile_sha256"] == document["profile_sha256"]
                 and source["example"] == spec["example"] and source["driver_class"] == spec["driver_class"]
                 and source["predecessor"] == case["upstream_order"]
                 and source["author_model"] == spec["run_model"]
                 and digest(source["quality"]) == document["acceptance_policy_sha256"], ARM)
        _arm_inputs(root, case, arm, document, source)
        _source_proof(root, arm, document)
        return {"case_id": case["case_id"], "repeat": case["repeat"], "arm": name, "manifest_sha256": digest(document)}, source
    except Refused:
        raise
    except LaunchError as exc:
        raise Refused(ARM, exc.code) from None
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        raise Refused(ARM) from None
