"""W0 (ADR-DA-028) on the native, private-launch and cohort paths: T19, T20, T22-T25.

A waived authority set is never sealed for a native product job (the control grant's job request names a role alias,
decision 13); a mixed signed/waived set is refused (decision 5); waived manifest selection, private product grants and
the #60 cohort het grant are accepted only inside the waiver limits.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from forge_factory.afo import authz, policy
from forge_factory.afo import native_experiment_authority as A
from forge_factory.afo import native_experiment_manifest as native
from forge_factory.afo.durable import Refused, canonical, digest, immutable_json
from forge_factory.common import REPO_ROOT
from test_afo_private_prepared_launch import native_package  # noqa: F401
from test_grouped_native_source import prepared  # noqa: F401
from test_native_experiment_job_authority import WAIVABLE_KEYS, build_fx, seal
from test_swe3_preflight_cohort import create_case  # noqa: F401

W = authz.OWNER_WAIVER["id"]


def _unsealed(f, detail):
    with pytest.raises(Refused) as exc:
        seal(f)
    assert (exc.value.code, exc.value.detail) == (A.UNSEALED, detail)
    assert not A.authority_directory(f.root, f.job).exists()


# ------------------------------------------------------------------------------------------------------ T19
def test_t19_an_all_waived_set_is_not_sealed(tmp_path, monkeypatch):
    wfx = build_fx(tmp_path, monkeypatch, waived=WAIVABLE_KEYS)
    assert {"cpu", *(wfx.doc["roles"][role]["model"] for role in native.ROLES)} <= authz.WAIVABLE_MODELS
    assert wfx.eff.auth_code == "AUTH_OK_OWNER_WAIVER"
    _unsealed(wfx, "AUTH:control:AUTH_WAIVER_REQUEST_UNSCOPED")


# ------------------------------------------------------------------------------------------------------ T20
@pytest.mark.parametrize(("waived", "detail"), [
    ({"manifest"}, "AUTH:manifest:APPROVER"),
    ({"role_trial"}, "AUTH:role_trial:author:APPROVER"),
    ({"line_policy"}, "AUTH:line_policy:APPROVER"),
    ({"control", "manifest"}, "AUTH:control:AUTH_WAIVER_REQUEST_UNSCOPED"),
])
def test_t20_mixed_sets_are_refused(tmp_path, monkeypatch, waived, detail):
    assert native.ROLES[0] == "author"
    f = build_fx(tmp_path, monkeypatch, waived=waived)
    _unsealed(f, detail)


def test_t20e_an_all_signed_set_seals_as_today(tmp_path, monkeypatch):
    f = build_fx(tmp_path, monkeypatch)
    receipt = seal(f)
    assert A.authority_directory(f.root, f.job).is_dir() and receipt["schema"]


# ------------------------------------------------------------------------------------------------------ T22
def test_t22_manifest_selection_with_waived_control_and_manifest(prepared, tmp_path, monkeypatch, request):  # noqa: F811
    from forge_factory.afo.private_prepared_launch import _Snapshot
    from forge_factory.lrtx.swe3_handoff import accepted_architecture
    from test_native_experiment_manifest import (
        consensus,
        fixture_document,
        prepare_candidate,
        private_dir,
        runtime,
        write_manifest,
    )

    cfg, spec, workspace, source_control = prepared
    root = cfg.stack_root
    doc = fixture_document(root)
    case = doc["cases"][0]
    arm = case["arms"]["baseline"]
    for field in ("line_control_authorization_id", "manifest_authorization_id"):
        arm[field] = authz.WAIVER_PREFIX + arm[field]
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
    prepare_candidate(cfg, spec, source_control, doc, monkeypatch, request)

    authority = tmp_path / "manifest-grants"
    authority.mkdir(mode=0o700)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (tmp_path,))
    monkeypatch.setattr(authz, "AUTH_DIR", authority)
    monkeypatch.setattr(authz, "ALLOWED_SIGNERS", authority / "allowed-signers")
    monkeypatch.setattr(authz, "REVOKED", authority / "revoked.txt")
    raw_policy = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    raw_policy.update(mode="PILOT", authorization_ref=arm["line_control_authorization_id"])
    raw_policy["engineering"]["enable_recovery_planner"] = False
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
    models = ["cpu", *(doc["roles"][role]["model"] for role in native.ROLES)]
    now = datetime.now(UTC)

    def waived(aid, runbook):
        grant = {"schema_version": "1.0", "authorization_id": aid, "approver": W,
                 "approval_evidence_ref": authz.OWNER_WAIVER["evidence_ref"],
                 "issued_utc": (now - timedelta(seconds=5)).isoformat(), "expires_utc": doc["expires_utc"],
                 "policy_sha256": arm["policy_sha256"], "mode": "PILOT",
                 "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
                 "scope": {"order_ids": [spec["wo"]], "driver_classes": [spec["driver_class"]], "models": models},
                 "signature_ref": aid + ".sig", "signed_runbook_ref": runbook}
        grant_path = authority / (aid + ".json")
        if grant_path.exists():
            grant_path.chmod(0o600)
            (authority / (aid + ".sig")).unlink(missing_ok=True)
        grant_path.write_bytes(canonical(grant))
        authz.waive(grant_path)

    waived(arm["line_control_authorization_id"], "line-recovery-014:" + digest(control))
    waived(arm["manifest_authorization_id"], "sha256:" + digest(doc))
    eff = policy.load()
    assert (eff.mode, eff.auth_code) == ("PILOT", "AUTH_OK_OWNER_WAIVER"), eff.issues
    assert native.select(doc, spec, control, eff, root) == {
        "case_id": case["case_id"], "repeat": case["repeat"], "arm": "baseline", "manifest_sha256": ref["sha256"]}
    waived(arm["line_control_authorization_id"], "line-recovery-014:" + "b" * 64)
    with pytest.raises(Refused) as exc:
        native.select(doc, spec, control, eff, root)
    assert exc.value.code == native.AUTHORITY and "LINE_RECOVERY_CONTROL_NOT_OWNER_SIGNED" in exc.value.detail


# ------------------------------------------------------------------------------------------------------ T23
def _rewaive(pkg, monkeypatch, ref="WAIVED-AUTH-PRIVATE-INTAKE-FIXTURE", model="cpu", *, approved_by=W, write=True):
    for name in (f"{pkg.grant['authorization_id']}.json", f"{pkg.grant['authorization_id']}.sig"):
        target = pkg.product / name
        if target.exists():
            target.chmod(0o600)
            target.unlink()
    for request in (pkg.request, pkg.signed["request"]):
        request.update(authorization_ref=ref, approved_by=approved_by, model_profile=model)
    pkg.policy["authorization_ref"] = ref
    pkg.policy["engineering"]["enable_recovery_planner"] = False
    pkg.grant.update(authorization_id=ref, signature_ref=f"{ref}.sig", approver=W,
                     approval_evidence_ref=authz.OWNER_WAIVER["evidence_ref"])
    pkg.grant["scope"]["models"] = [model]
    from forge_factory.common import sha256_bytes, sha256_file

    pkg.launch.write_bytes(canonical(pkg.signed))
    pkg.request["manifest_sha256"] = sha256_file(pkg.launch)
    pkg.grant["signed_runbook_ref"] = "private-fabro:" + pkg.request["manifest_sha256"]
    pkg.grant["policy_sha256"] = sha256_bytes(canonical(pkg.policy))
    (pkg.product / "afo.yaml").write_text(yaml.safe_dump(pkg.policy))
    grant_path = pkg.product / f"{ref}.json"
    grant_path.write_bytes(canonical(pkg.grant))
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (pkg.product,))
    if write:
        authz.waive(grant_path)
    return grant_path


def _files(pkg):
    ref = pkg.request["authorization_ref"]
    names = ("afo.yaml", "allowed-signers", f"{ref}.json", f"{ref}.sig", "revoked.txt")
    return {name: (pkg.product / name).read_bytes() if (pkg.product / name).exists() else None for name in names}


def _tree(root):
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else None) for p in sorted(root.rglob("*"))
            if not p.is_symlink()}


def test_t23_private_product_grant_cpu_only(native_package, monkeypatch):  # noqa: F811
    from forge_factory.afo import private_prepared_launch as ppl

    pkg = native_package
    ref = "WAIVED-AUTH-PRIVATE-INTAKE-FIXTURE"
    _rewaive(pkg, monkeypatch, ref)
    *window, packed = ppl._verify_product_grant(pkg.request, _files(pkg), capture=True, now=pkg.now)
    assert window[0] < window[1] and packed["ref"] == ref
    assert base64.b64decode(packed["files"]["signature"]["base64"]) == authz.waiver_body(pkg.grant)
    with pytest.raises(Refused) as exc:
        ppl._verify_product_grant({**pkg.request, "approved_by": "fixture"}, _files(pkg), capture=True,
                                       now=pkg.now)
    assert exc.value.code == ppl.AUTHORITY_CHANGED
    gpu = "local-rtx-v2-omniverse2-ornith-q38-mtp3"
    grant_path = _rewaive(pkg, monkeypatch, ref, gpu, write=False)
    with pytest.raises(authz.WaiverRefused) as refused:
        authz.waive(grant_path)
    assert refused.value.code == "AUTH_WAIVER_SCOPE_INVALID"
    (pkg.product / f"{ref}.sig").write_bytes(authz.waiver_body(pkg.grant))
    with pytest.raises(Refused) as exc:
        ppl._verify_product_grant(pkg.request, _files(pkg), capture=True, now=pkg.now)
    assert exc.value.code == ppl.AUTHORITY_CHANGED


def test_t23_root_outside_the_waiver_roots_parks_but_never_claims(native_package, monkeypatch):  # noqa: F811
    """Decision 12, at the authority layer (W0 rev 3.1 note, review option (a)).

    Parked intake: the staged product check that `validate_prepared_launch` runs (`_product_window` over a
    `_Snapshot` of the real root) allows the staged copy with `WAIVER_ROOTS = ()`. `validate_prepared_launch` itself
    cannot pass for a waived package of this fixture: its order is prepared for the GPU profile, and a waiver forces
    the envelope's model profile to "cpu".

    Claim and dispatch: `claim_prepared_launch` and `prepare_private_dispatch` both enter `_prepared_worker_authority`,
    which reloads the policy at the real root and requires `authorization_id == worker_grant`. Only the parked-intake
    verifier `_prepared_launch_authority` is stubbed (it is the part covered above); the cohort join right after the
    check is replaced by a sentinel. Outside the roots both calls refuse with exactly
    `PRIVATE_PREPARED_AUTHORITY_CHANGED`, before the sentinel; inside the roots (positive control) both pass the check
    and reach the sentinel with the waived PILOT policy."""
    from contextlib import contextmanager
    from types import SimpleNamespace

    from forge_factory.afo import private_prepared_launch as ppl
    from forge_factory.lrtx import swe3_preflight_cohort as cohort

    pkg = native_package
    _rewaive(pkg, monkeypatch)
    worker_grant = "WAIVED-AUTH-HET-WORKER-FIXTURE"
    authority = pkg.root / "authority"
    worker_policy = {**pkg.policy, "authorization_ref": worker_grant}
    (authority / "afo.yaml").write_text(yaml.safe_dump(worker_policy))
    (authority / "allowed-signers").write_bytes((pkg.product / "allowed-signers").read_bytes())
    now = datetime.now(UTC)
    het = {"schema_version": "1.0", "authorization_id": worker_grant, "approver": W,
           "approval_evidence_ref": authz.OWNER_WAIVER["evidence_ref"],
           "issued_utc": (now - timedelta(seconds=5)).isoformat(), "expires_utc": (now + timedelta(minutes=5)).isoformat(),
           "policy_sha256": digest(worker_policy), "mode": "PILOT", "allowed_actions": ["het_preflight_check"],
           "scope": {"order_ids": [pkg.order["work_order"]], "models": ["cpu"]}, "signature_ref": worker_grant + ".sig",
           "signed_runbook_ref": "het-preflight:" + digest(pkg.worker_manifest)}
    het_path = authority / f"{worker_grant}.json"
    het_path.write_bytes(canonical(het))
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (pkg.root,))
    authz.waive(het_path)
    inside = policy.load(authority / "afo.yaml", auth_base=authority, allowed_signers=authority / "allowed-signers")
    assert (inside.mode, inside.authorization_id) == ("PILOT", worker_grant), inside.issues
    monkeypatch.setattr(authz, "WAIVER_ROOTS", ())
    start, end, admission, packed = ppl._product_window(ppl._Snapshot(pkg.root), pkg.request, capture=True)
    assert start < end and admission.grant == pkg.request["authorization_ref"] == packed["ref"]  # staged copy: allowed
    outside = policy.load(authority / "afo.yaml", auth_base=authority, allowed_signers=authority / "allowed-signers")
    assert outside.mode == "OBSERVE_ONLY" and outside.authorization_id is None  # real root: refused
    assert outside.issues[0].startswith("MODE_PILOT_NOT_AUTHORIZED:AUTH_WAIVER_BASE_NOT_ALLOWED")

    class Reached(Exception):
        pass

    parked_calls, reached = [], []

    @contextmanager
    def parked(root, source, envelope, *, snapshot=None):
        parked_calls.append(Path(root))
        yield SimpleNamespace(witness_required=False), None, lambda: (0, 1), 1

    def cohort_authority(effective, directory, policy_path, grant):
        reached.append((effective.mode, effective.authorization_id, effective.auth_code, grant))
        raise Reached

    monkeypatch.setattr(ppl, "_prepared_launch_authority", parked)
    monkeypatch.setattr(cohort, "CohortAuthority", cohort_authority)
    monkeypatch.delenv("FORGE_DURABLE_AUTONOMY", raising=False)
    before = _tree(pkg.root)
    calls = (ppl.claim_prepared_launch, ppl.prepare_private_dispatch)
    for call in calls:
        with pytest.raises(Refused) as exc:
            call(pkg.root, REPO_ROOT, pkg.request, worker_grant)
        assert exc.value.code == "PRIVATE_PREPARED_AUTHORITY_CHANGED", (call.__name__, exc.value)
    assert reached == [] and parked_calls == [pkg.root, pkg.root]
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (pkg.root,))  # positive control
    for call in calls:
        with pytest.raises(Reached):
            call(pkg.root, REPO_ROOT, pkg.request, worker_grant)
    assert reached == [("PILOT", worker_grant, "AUTH_OK_OWNER_WAIVER", worker_grant)] * 2
    assert _tree(pkg.root) == before


# ------------------------------------------------------------------------------------------------------ T24
def test_t24_cohort_waived_het_grant_enrolls(create_case):  # noqa: F811
    from forge_factory.lrtx import swe3_preflight_cohort as cohort
    from forge_factory.lrtx.heterogeneous_preflight import identity

    case = create_case(waived=True)
    args = case.detail, case.output, case.authority
    assert case.authority.effective.auth_code == "AUTH_OK_OWNER_WAIVER"
    assert cohort.enroll_cohort(*args) == {"status": "ENROLLED", "cohort": identity(case.manifest)}


def test_t24_the_cohort_stage_prefix_is_needed(create_case, monkeypatch):  # noqa: F811
    from forge_factory.lrtx import swe3_preflight_cohort as cohort

    monkeypatch.setattr(authz, "WAIVER_STAGE_PREFIXES", authz.WAIVER_STAGE_PREFIXES[:2])
    case = create_case(waived=True)
    with pytest.raises(Refused) as exc:
        cohort.enroll_cohort(case.detail, case.output, case.authority)
    assert exc.value.code == "PREFLIGHT_COHORT_AFO_POLICY_CHANGED"


def _replace_sig(case):
    sig = case.authority.directory / f"{case.authority.grant_id}.sig"
    grant = json.loads((case.authority.directory / f"{case.authority.grant_id}.json").read_bytes())
    other = {**grant, "scope": {**grant["scope"], "order_ids": ["WO-OTHER"]}}
    sig.chmod(0o600)
    sig.write_bytes(authz.waiver_body(other))
    sig.chmod(0o600)
    assert sig.stat().st_nlink == 1


def test_t24_a_replaced_waiver_body_refuses_a_fresh_enrollment(create_case):  # noqa: F811
    from forge_factory.lrtx import swe3_preflight_cohort as cohort

    case = create_case(waived=True)
    _replace_sig(case)
    with pytest.raises(Refused) as exc:
        cohort.enroll_cohort(case.detail, case.output, case.authority)
    assert exc.value.code == "PREFLIGHT_COHORT_AFO_POLICY_CHANGED"


def test_t24_a_replaced_waiver_body_is_caught_inside_an_open_session(create_case):  # noqa: F811
    from forge_factory.lrtx import swe3_preflight_cohort as cohort
    from forge_factory.lrtx import swe3_preflight_progress as progress
    from forge_factory.lrtx.heterogeneous_preflight import identity

    case = create_case(waived=True, resources={"cpu_ids": [min(os.sched_getaffinity(0))], "memory_max_mib": 1024},
                       toolchain={"java": "/fixture/java", "jar": "/fixture/plantuml.jar",
                                  "java_sha256": "0" * 64, "jar_sha256": "1" * 64})
    args = case.detail, case.output, case.authority
    expected = identity(case.manifest)
    assert cohort.enroll_cohort(*args) == {"status": "ENROLLED", "cohort": expected}
    with progress._directory(case.authority.directory) as fd:
        lock_id, _ = cohort._read(fd, "operations.lock")
        with case.intent.lock(blocking=False, dir_fd=fd, lock_identity=lock_id):
            with cohort.inspect_enrolled(*args, operations_lock_id=lock_id,
                                         expected_manifest_sha256=expected) as (_, verify):
                verify()
                _replace_sig(case)
                with pytest.raises(Refused) as exc:
                    verify()
    assert exc.value.code == "PREFLIGHT_COHORT_AUTHORITY_CHANGED"


# ------------------------------------------------------------------------------------------------------ T25
def test_t25_historical_grant_files_keep_a_real_signer_line(tmp_path, monkeypatch):
    """Regression guard for Q12 (code unchanged): a waived set's historical files still need a real signer line."""
    from forge_factory.afo import private_prepared_launch as ppl

    wfx = build_fx(tmp_path, monkeypatch, waived=WAIVABLE_KEYS)
    ref = wfx.G1
    raw = {"policy": (wfx.afo / "afo.yaml").read_bytes(), "signers": wfx.public,
           "grant": (wfx.afo / f"{ref}.json").read_bytes(), "signature": (wfx.afo / f"{ref}.sig").read_bytes(),
           "revocations": None}
    assert json.loads(raw["signature"])["schema"] == authz.WAIVER_SCHEMA

    def role(files):
        return {"files": {slot: None if value is None else {"base64": base64.b64encode(value).decode()}
                          for slot, value in files.items()}}

    assert ppl._historical_grant_files(role(raw))["signature"] == raw["signature"]
    with pytest.raises(Refused) as exc:
        ppl._historical_grant_files(role({**raw, "signers": b"# waived\n"}))
    assert exc.value.code == ppl.LAUNCH_AUTHORITY_UNVERIFIED
