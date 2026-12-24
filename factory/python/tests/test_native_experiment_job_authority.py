"""C2a.5b: read-only historical authority observation, with ephemeral fixture keys only."""
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from forge_factory.afo import authz, line_orders, policy
from forge_factory.afo import native_experiment_accounting as accounting
from forge_factory.afo import native_experiment_authority as A
from forge_factory.afo import native_experiment_manifest as native
from forge_factory.afo.durable import Refused, canonical, digest, immutable_json
from forge_factory.afo.queue import ReadSnapshot
from forge_factory.common import REPO_ROOT, canonical_json, sha256_bytes
from test_native_experiment_accounting import _clear_proof, _observe, _request, build_job
from test_native_experiment_manifest import private_dir

ACTIONS = ["submit_workorder", "launch_workorder", "recover_workorder"]
_AUDIT = SimpleNamespace(on=False, events=[])
_WATCHED = {"open", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.chmod", "os.link", "subprocess.Popen"}


def _hook(event, args):
    if _AUDIT.on and event in _WATCHED:
        _AUDIT.events.append((event, args))


sys.addaudithook(_hook)


def _stamp(value):
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=fixture", "-c", "user.email=fixture", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


WAIVABLE_KEYS = frozenset({"control", "manifest", "role_trial", "line_policy"})


@pytest.fixture
def fx(tmp_path, monkeypatch):
    return build_fx(tmp_path, monkeypatch)


def build_fx(tmp_path, monkeypatch, *, waived=frozenset()):
    """The C2a.5b fixture. `waived` (a subset of WAIVABLE_KEYS) records those grants under the owner's signature
    waiver (W0, ADR-DA-028) instead of signing them; with the empty set the fixture is unchanged."""
    waived = frozenset(waived)
    assert waived <= WAIVABLE_KEYS
    if waived:
        monkeypatch.setattr(authz, "WAIVER_ROOTS", (tmp_path,))
    t0 = datetime.now(timezone.utc).replace(microsecond=0)
    key = tmp_path / "fixture-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    public = b"fixture " + key.with_suffix(".pub").read_bytes()
    afo, line = tmp_path / "afo", tmp_path / "line"
    for base in (afo, line):
        base.mkdir(mode=0o700)
        (base / "allowed-signers").write_bytes(public)
    monkeypatch.setattr(authz, "AUTH_DIR", afo)
    monkeypatch.setattr(authz, "ALLOWED_SIGNERS", afo / "allowed-signers")
    monkeypatch.setattr(authz, "REVOKED", afo / "revoked.txt")
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_RECORD", raising=False)
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_SHA256", raising=False)
    saved = {}

    def prepare(root, doc, case, arm):
        monkeypatch.setenv("FORGE_DATA_ROOT", str(root))
        monkeypatch.setenv("FORGE_STATE_DIR", str(root / "state"))
        for key, field in (("control", "line_control_authorization_id"), ("manifest", "manifest_authorization_id"),
                           ("line_policy", "line_policy_authorization_id")):
            if key in waived:
                arm[field] = authz.WAIVER_PREFIX + arm[field]
        raw = yaml.safe_load(policy.POLICY_PATH.read_bytes())
        if "control" in waived:
            raw["engineering"]["enable_recovery_planner"] = False  # the control grant is the AFO policy's grant
        raw.update(mode="PILOT", authorization_ref=arm["line_control_authorization_id"])
        afo_policy = afo / "afo.yaml"
        afo_policy.write_text(yaml.safe_dump(raw))
        monkeypatch.setenv("FORGE_AFO_POLICY", str(afo_policy))
        arm["policy_sha256"] = sha256_bytes(canonical_json(raw))
        line_raw = yaml.safe_load((REPO_ROOT / "config/factory/line-policy.yaml").read_bytes())
        line_raw.update(mode="PILOT", authorization_ref=arm["line_policy_authorization_id"])
        line_policy = line / "line.yaml"
        line_policy.write_text(yaml.safe_dump(line_raw))
        for role in native.ROLES:
            trial = {"schema": "forge-c/product-role-trial/1", "authorization_ref": trial_ref(role, waived), "role": role}
            sha = digest(trial)
            immutable_json(private_dir(root, "state/afo/product-role-trials") / (sha + ".json"), trial)
            arm["role_trials"][role] = {"path": f"afo/product-role-trials/{sha}.json", "sha256": sha}
        arm["mission"]["limits"]["deadline"] = (t0 + timedelta(minutes=15)).timestamp()
        doc["expires_utc"] = (t0 + timedelta(minutes=30)).isoformat()
        doc["valid_from_utc"] = (t0 - timedelta(minutes=1)).isoformat()  # independent of fixture build time
        control = {"authorization_ref": arm["line_control_authorization_id"], "fixture": "job-authority"}
        control_ref = {"path": str(root / "control.json"), "sha256": immutable_json(root / "control.json", control)}
        repo = tmp_path / "campaign"
        repo.mkdir()
        _git(repo, "init", "-q")
        (repo / "campaign.yaml").write_text("campaign_id: fixture\n")
        _git(repo, "add", "campaign.yaml")
        _git(repo, "commit", "-qm", "campaign")
        c1 = _git(repo, "rev-parse", "HEAD")
        (repo / "other.yaml").write_text("other: 1\n")
        _git(repo, "add", "other.yaml")
        _git(repo, "commit", "-qm", "other")
        saved.update(control=control, repo=repo, c1=c1, c2=_git(repo, "rev-parse", "HEAD"), line_policy=line_policy,
                     campaign_sha=hashlib.sha256((repo / "campaign.yaml").read_bytes()).hexdigest())
        return {"origin": {"campaign_path": str(repo / "campaign.yaml"), "policy_path": str(line_policy),
                           "auth_base": str(line), "allowed_signers": str(line / "allowed-signers")},
                "control_ref": control_ref, "job": {"model": doc["roles"]["author"]["model"]},
                "envelope": {"manifest_sha256": saved["campaign_sha"], "input_manifest_ref": "campaign.yaml",
                             "approved_by": "campaign-commit:" + c1, "driver_class": "generic"},
                "order_policy_sha256": line_orders.load_policy(line_policy).sha256}

    f = build_job(tmp_path, prepare=prepare)
    f.__dict__.update(saved)
    f.tmp, f.t0, f.afo, f.line, f.key, f.public = tmp_path, t0, afo, line, key, public
    f.line_sha = line_orders.load_policy(f.line_policy).sha256
    f.document = native.load(f.job["native_experiment_ref"], f.root)
    f.G1, f.G2, f.G3 = (f.arm["line_control_authorization_id"], f.arm["manifest_authorization_id"],
                        f.arm["line_policy_authorization_id"])
    f.waived = waived

    def grant(key):
        return waive if key in waived else sign

    grant("control")(f, f.G1, f.arm["policy_sha256"], "line-recovery-014:" + digest(f.control))
    grant("manifest")(f, f.G2, f.arm["policy_sha256"], "sha256:" + digest(f.document))
    for role in native.ROLES:
        grant("role_trial")(f, trial_ref(role, waived), f.arm["policy_sha256"],
                            "qualification-product-014:" + f.arm["role_trials"][role]["sha256"])
    grant("line_policy")(f, f.G3, f.line_sha, None, expiry=t0 + timedelta(minutes=12), base=line)
    f.eff = policy.load()
    assert f.eff.mode == "PILOT" and f.eff.sha256 == f.arm["policy_sha256"], f.eff.issues
    return f


def trial_ref(role, waived=frozenset()):
    return ("WAIVED-AUTH-JOB-ROLE-" if "role_trial" in waived else "AUTH-JOB-ROLE-") + role


def sign(f, ref, policy_sha, runbook, *, expiry=None, base=None, models=None):
    base = base or f.afo
    models = models or sorted({"cpu", *(f.doc["roles"][role]["model"] for role in native.ROLES)})
    value = {"schema_version": "1.0", "authorization_id": ref, "approver": "fixture",
             "approval_evidence_ref": "fixture:c2a5b", "issued_utc": (f.t0 - timedelta(seconds=5)).isoformat(),
             "expires_utc": (expiry or f.t0 + timedelta(minutes=45)).isoformat(), "policy_sha256": policy_sha,
             "mode": "PILOT", "allowed_actions": ACTIONS,
             "scope": {"order_ids": [f.arm["work_order"]], "driver_classes": ["generic"], "models": models,
                       "service_actions": ["line_stack_restart"]},
             "signature_ref": ref + ".sig", "signed_runbook_ref": runbook}
    path = base / (ref + ".json")
    if path.exists():
        path.chmod(0o600)
        (base / (ref + ".sig")).unlink(missing_ok=True)
    path.write_bytes(canonical_json(value))
    authz.sign(path, f.key)


def waive(f, ref, policy_sha, runbook, *, expiry=None, base=None, models=None):
    """`sign`'s record under the owner's signature waiver (W0): waiver principal and evidence, `authz.waive`."""
    base = base or f.afo
    models = models or sorted({"cpu", *(f.doc["roles"][role]["model"] for role in native.ROLES)})
    value = {"schema_version": "1.0", "authorization_id": ref, "approver": authz.OWNER_WAIVER["id"],
             "approval_evidence_ref": authz.OWNER_WAIVER["evidence_ref"],
             "issued_utc": (f.t0 - timedelta(seconds=5)).isoformat(),
             "expires_utc": (expiry or f.t0 + timedelta(minutes=45)).isoformat(), "policy_sha256": policy_sha,
             "mode": "PILOT", "allowed_actions": ACTIONS,
             "scope": {"order_ids": [f.arm["work_order"]], "driver_classes": ["generic"], "models": models,
                       "service_actions": ["line_stack_restart"]},
             "signature_ref": ref + ".sig", "signed_runbook_ref": runbook}
    path = base / (ref + ".json")
    if path.exists():
        path.chmod(0o600)
        (base / (ref + ".sig")).unlink(missing_ok=True)
    path.write_bytes(canonical_json(value))
    authz.waive(path)


def seal(f, control=None):
    case = f.document["cases"][0]
    return A.seal(f.root, job=f.job, order=f.store.order(f.job["order_id"]), control=control or f.control, eff=f.eff,
                  document=f.document, case=case, name="baseline",
                  line_paths={"policy_path": f.line_policy, "auth_base": f.line,
                              "allowed_signers": f.line / "allowed-signers"},
                  captured={"utc": f.t0.isoformat(), "boot_id": "fixture"})


def add_sends(f, author=60, inspector=300):
    a = _request(f, 1, sent_at=_stamp(f.t0 + timedelta(seconds=author)))[0]
    b = _request(f, 2, role="inspector", sent_at=_stamp(f.t0 + timedelta(seconds=inspector)))[0]
    return a, b


def observe(f):
    identity = accounting.database_identity(f.root)
    with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader:
        return A.observe_job_authority(reader, f.root, f.job["job_id"], database_id=identity)


def refused(f, code):
    with pytest.raises(Refused) as exc:
        observe(f)
    assert (exc.value.code, exc.value.detail) == (code, "")


def directory(f):
    return A.authority_directory(f.root, f.job)


def _rewrite(path, raw):
    path.chmod(0o600)
    path.write_bytes(raw)
    path.chmod(0o400)


def _rewrite_sealed(f, rel, raw):
    """Change a sealed copy and its receipt entry consistently (the owner-uid writer outside the threat model)."""
    d = directory(f)
    _rewrite(d / rel, raw)
    receipt = json.loads((d / "authority.json").read_bytes())
    receipt["files"][rel] = hashlib.sha256(raw).hexdigest()
    _rewrite(d / "authority.json", canonical(receipt))


def _update(f, sql, *params):
    with f.store.tx() as c:
        c.execute(sql, params)


def _envelope(f, **changes):
    row = f.store.order(f.job["order_id"])
    envelope = {**json.loads(row["envelope"]), **changes}
    _update(f, "UPDATE afo_work_orders SET envelope=? WHERE order_id=?", json.dumps(envelope), f.job["order_id"])


def test_verified_projects_exact_result_and_is_read_only(fx):
    f = fx
    seal(f)
    add_sends(f)
    before = f.store.path.read_bytes()
    result = observe(f)
    assert f.store.path.read_bytes() == before
    assert set(result) == {"schema", "job_id", "outcome", "projection", "authority_sha256", "captured", "sends",
                           "campaign", "grants", "revoked", "publication"}
    assert (result["schema"], result["job_id"], result["outcome"]) == (A.OBSERVATION_SCHEMA, f.job["job_id"], "VERIFIED")
    assert result["projection"] == _observe(f)
    assert result["authority_sha256"] == hashlib.sha256((directory(f) / "authority.json").read_bytes()).hexdigest()
    assert result["captured"] == {"utc": f.t0.isoformat(), "boot_id": "fixture"}
    assert result["sends"] == {"count": 2, "first": _stamp(f.t0 + timedelta(minutes=1)),
                               "last": _stamp(f.t0 + timedelta(minutes=5))}
    assert result["campaign"] == {"commit": f.c1, "rel": "campaign.yaml", "sha256": f.campaign_sha}
    assert {key: value["authorization_id"] for key, value in result["grants"].items()} == {
        "control": f.G1, "manifest": f.G2, "line_policy": f.G3,
        **{"role_trial:" + role: "AUTH-JOB-ROLE-" + role for role in native.ROLES}}
    issued = (f.t0 - timedelta(seconds=5)).isoformat()
    long = (f.t0 + timedelta(minutes=45)).isoformat()
    assert result["grants"] == {
        "control": {"authorization_id": f.G1, "issued_utc": issued, "expires_utc": long},
        "manifest": {"authorization_id": f.G2, "issued_utc": issued, "expires_utc": long},
        **{"role_trial:" + role: {"authorization_id": "AUTH-JOB-ROLE-" + role, "issued_utc": issued,
                                  "expires_utc": long} for role in native.ROLES},
        "line_policy": {"authorization_id": f.G3, "issued_utc": issued,
                        "expires_utc": (f.t0 + timedelta(minutes=12)).isoformat()}}
    assert (result["revoked"], result["publication"]) == ([], "CURRENT")


def test_verified_without_sends(fx):
    seal(fx)
    assert observe(fx)["sends"] == {"count": 0, "first": None, "last": None}


def test_unclosed_projection_is_incomplete(fx):
    seal(fx)
    add_sends(fx)
    _clear_proof(fx)
    refused(fx, accounting.INCOMPLETE)


def _extra(path, mode=0o400):
    path.write_bytes(b"extra")
    path.chmod(mode)


CUSTODY = {
    "mode": (lambda f, d: (d / "afo" / (f.G2 + ".json")).chmod(0o444), accounting.INVALID),
    "hard-link": (lambda f, d: os.link(d / "line" / "policy.yaml", f.tmp / "outside"), accounting.INVALID),
    "extra-file": (lambda f, d: _extra(d / "afo" / "extra"), accounting.INVALID),
    "missing-file": (lambda f, d: (d / "afo" / (f.G2 + ".sig")).unlink(), accounting.INVALID),
    "symlinked-directory": (lambda f, d: ((d / "line").rename(d.parent / "line-moved"),
                                          (d / "line").symlink_to(d.parent / "line-moved")), accounting.INVALID),
    "publish-leftover": (lambda f, d: _extra(d / "afo" / ".publish-x", 0o600), accounting.INCOMPLETE),
    "changed-byte": (lambda f, d: _rewrite(d / "afo" / "policy.yaml",
                                           bytes([(d / "afo" / "policy.yaml").read_bytes()[0] ^ 1])
                                           + (d / "afo" / "policy.yaml").read_bytes()[1:]), accounting.INVALID),
    "missing-receipt": (lambda f, d: (d / "authority.json").unlink(), accounting.INVALID),
}


@pytest.mark.parametrize("case", sorted(CUSTODY))
def test_custody(fx, case):
    seal(fx)
    add_sends(fx)
    mutate, code = CUSTODY[case]
    mutate(fx, directory(fx))
    refused(fx, code)


def test_order_policy_sha_is_bound_to_the_sealed_line_policy(fx):
    seal(fx)
    _update(fx, "UPDATE afo_work_orders SET policy_sha256=? WHERE order_id=?", "d" * 64, fx.job["order_id"])
    refused(fx, accounting.INVALID)


def test_sealed_control_must_be_the_job_control(fx):
    other = {**fx.control, "fixture": "another control"}
    sign(fx, fx.G1, fx.arm["policy_sha256"], "line-recovery-014:" + digest(other))
    seal(fx, control=other)
    refused(fx, accounting.INVALID)


def test_sealed_job_model_must_be_the_job_model(fx):
    seal(fx)
    job = {**fx.job, "model": fx.doc["roles"]["inspector"]["model"]}
    _update(fx, "UPDATE afo_product_jobs SET record=? WHERE job_id=?", canonical(job).decode(), fx.job["job_id"])
    refused(fx, accounting.INVALID)


def test_order_columns_must_match_the_envelope(fx):
    seal(fx)
    _update(fx, "UPDATE afo_work_orders SET input_manifest_ref=? WHERE order_id=?", "other.yaml", fx.job["order_id"])
    refused(fx, accounting.INVALID)


@pytest.mark.parametrize("inspector,outcome", [(12 * 60, "INVALID"), (12 * 60 - 1, "VERIFIED")])
def test_send_at_line_grant_expiry_boundary(fx, inspector, outcome):
    seal(fx)
    add_sends(fx, inspector=inspector)
    if outcome == "VERIFIED":
        assert observe(fx)["outcome"] == "VERIFIED"
    else:
        refused(fx, accounting.INVALID)


def test_send_before_the_seal_is_invalid(fx):
    seal(fx)
    add_sends(fx, author=-1)
    refused(fx, accounting.INVALID)


def test_revocation_in_the_sealed_copy_is_refused_by_historical_verification(fx):
    (fx.afo / "revoked.txt").write_text("AUTH-UNRELATED\n")
    seal(fx)
    add_sends(fx)
    _rewrite_sealed(fx, "afo/revoked.txt", b"AUTH-UNRELATED\n" + fx.G2.encode() + b"\n")
    refused(fx, accounting.INVALID)


@pytest.mark.parametrize("inspector,outcome", [(120, "VERIFIED"), (240, "INVALID")])
def test_each_role_is_checked_against_its_own_role_trial(fx, inspector, outcome):
    sign(fx, "AUTH-JOB-ROLE-inspector", fx.arm["policy_sha256"],
         "qualification-product-014:" + fx.arm["role_trials"]["inspector"]["sha256"],
         expiry=fx.t0 + timedelta(minutes=3))
    seal(fx)
    add_sends(fx, author=240, inspector=inspector)
    if outcome == "VERIFIED":
        assert observe(fx)["outcome"] == "VERIFIED"
    else:
        refused(fx, accounting.INVALID)


def test_time_bounded_signer_options_make_history_unverifiable(fx):
    seal(fx)
    _rewrite_sealed(fx, "afo/allowed-signers", b'fixture valid-after="20260101" ' + fx.public[len(b"fixture "):])
    refused(fx, accounting.INCOMPLETE)


def test_campaign_commit_must_be_the_last_change_of_the_file(fx):
    seal(fx)
    _envelope(fx, approved_by="campaign-commit:" + fx.c2)
    refused(fx, accounting.INVALID)


def test_unknown_campaign_commit_is_incomplete(fx):
    seal(fx)
    _envelope(fx, approved_by="campaign-commit:" + "1" * 40)
    refused(fx, accounting.INCOMPLETE)


def test_campaign_bytes_must_match_the_order(fx):
    seal(fx)
    _envelope(fx, manifest_sha256="e" * 64)
    _update(fx, "UPDATE afo_work_orders SET manifest_sha256=? WHERE order_id=?", "e" * 64, fx.job["order_id"])
    refused(fx, accounting.INVALID)


def test_missing_campaign_repository_is_incomplete(fx):
    seal(fx)
    fx.repo.rename(fx.tmp / "campaign-moved")
    refused(fx, accounting.INCOMPLETE)


def test_current_revocation_classifies_without_refusing(fx):
    seal(fx)
    add_sends(fx)
    (fx.line / "revoked.txt").write_text(fx.G3 + "\n")
    result = observe(fx)
    assert (result["outcome"], result["revoked"], result["publication"]) == ("VERIFIED", [fx.G3], "REVOKED")


def test_observation_writes_nothing_and_runs_only_git_and_ssh_keygen(fx, monkeypatch):
    seal(fx)
    add_sends(fx)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    _AUDIT.events.clear()
    _AUDIT.on = True
    try:
        assert observe(fx)["outcome"] == "VERIFIED"
    finally:
        _AUDIT.on = False
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
    for event, args in _AUDIT.events:
        if event == "open":
            if isinstance(args[0], int):
                continue  # an already open descriptor: the subprocess stdin pipe, not a file
            mode, flags = args[1], args[2]
            assert not (isinstance(mode, str) and set(mode) & set("wax+")), args
            assert not (isinstance(flags, int) and flags & writes), args
        else:
            assert event == "subprocess.Popen", (event, args)
    programs = [Path(args[1][0]).name for event, args in _AUDIT.events if event == "subprocess.Popen"]
    assert (programs.count("git"), programs.count("ssh-keygen"), len(programs)) == (4, 31, 35)


def test_state_directory_must_be_under_the_root(fx, monkeypatch):
    seal(fx)
    monkeypatch.setenv("FORGE_STATE_DIR", str(fx.tmp / "elsewhere"))
    refused(fx, accounting.INVALID)


@pytest.mark.parametrize("inspector_sends,outcome", [(False, "VERIFIED"), (True, "INVALID")])
def test_control_grant_is_checked_under_the_sending_role_model(fx, inspector_sends, outcome):
    # G1 covers the CPU request and the author only: valid at the seal, refused for an inspector send.
    sign(fx, fx.G1, fx.arm["policy_sha256"], "line-recovery-014:" + digest(fx.control),
         models=sorted({"cpu", fx.doc["roles"]["author"]["model"]}))
    seal(fx)
    _request(fx, 1, sent_at=_stamp(fx.t0 + timedelta(minutes=1)))
    if inspector_sends:
        _request(fx, 2, role="inspector", sent_at=_stamp(fx.t0 + timedelta(minutes=2)))
        refused(fx, accounting.INVALID)
    else:
        assert observe(fx)["outcome"] == "VERIFIED"


def test_tied_last_send_reports_the_lowest_request_id(fx):
    seal(fx)
    # The same instant written two ways: only the lowest-request-id rule reports request 2's string.
    instant = fx.t0 + timedelta(minutes=3)
    first = _request(fx, 1, sent_at=_stamp(fx.t0 + timedelta(minutes=1)))[0]
    low = _request(fx, 2, role="inspector", sent_at=_stamp(instant))[0]
    high = _request(fx, 3, sent_at=instant.isoformat())[0]
    assert first < low < high and _stamp(instant) != instant.isoformat()
    assert observe(fx)["sends"] == {"count": 3, "first": _stamp(fx.t0 + timedelta(minutes=1)), "last": _stamp(instant)}
