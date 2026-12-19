"""C2a.5a: sealed historical authority at native binding, with ephemeral fixture keys only."""
import ast
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from forge_factory.afo import authz, line_orders, line_recovery_product, native_experiment_authority as A
from forge_factory.afo import native_experiment_manifest as native, policy
from forge_factory.afo.durable import Refused, digest, immutable_json
from forge_factory.afo.queue import Store, order_id_for
from forge_factory.common import REPO_ROOT, canonical_json, sha256_bytes, state_dir
from test_native_experiment_manifest import private_dir

WO = "WO-F014-SWE3-FIXTURE-20261218-01"
DC = "LL_FIXTURE"
AUTHOR, INSPECTOR = "author-model", "inspector-model"
G1, G2, G3 = "AUTH-CONTROL-FIXTURE", "AUTH-MANIFEST-FIXTURE", "AUTH-LINE-FIXTURE"


class Fixture:
    pass


@pytest.fixture
def fx(tmp_path, monkeypatch):
    f = Fixture()
    f.tmp = tmp_path
    f.root = tmp_path / "root"
    f.root.mkdir(mode=0o700)
    private_dir(f.root, "state/afo/qualification-manifests")
    monkeypatch.setenv("FORGE_DATA_ROOT", str(f.root))
    monkeypatch.setenv("FORGE_STATE_DIR", str(f.root / "state"))
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_RECORD", raising=False)
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_SHA256", raising=False)
    f.afo = tmp_path / "afo"
    f.line = tmp_path / "line"
    f.afo.mkdir(mode=0o700)
    f.line.mkdir(mode=0o700)
    f.key = tmp_path / "fixture-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(f.key)], check=True)
    public = b"fixture " + f.key.with_suffix(".pub").read_bytes()
    for base in (f.afo, f.line):
        (base / "allowed-signers").write_bytes(public)
    monkeypatch.setattr(authz, "AUTH_DIR", f.afo)
    monkeypatch.setattr(authz, "ALLOWED_SIGNERS", f.afo / "allowed-signers")
    monkeypatch.setattr(authz, "REVOKED", f.afo / "revoked.txt")
    f.now = datetime.now(timezone.utc).replace(microsecond=0)
    f.deadline = (f.now + timedelta(minutes=15)).timestamp()
    raw = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    raw.update(mode="PILOT", authorization_ref=G1)
    f.afo_policy = f.afo / "afo.yaml"
    f.afo_policy.write_text(yaml.safe_dump(raw))
    monkeypatch.setenv("FORGE_AFO_POLICY", str(f.afo_policy))
    f.afo_sha = sha256_bytes(canonical_json(raw))
    f.line_policy = f.line / "line.yaml"
    write_line_policy(f, 60)
    f.trials = {}
    for role in native.ROLES:
        trial = {"schema": "forge-c/product-role-trial/1", "authorization_ref": "AUTH-ROLE-" + role, "role": role}
        sha = digest(trial)
        immutable_json(private_dir(f.root, "state/afo/product-role-trials") / (sha + ".json"), trial)
        f.trials[role] = {"path": f"afo/product-role-trials/{sha}.json", "sha256": sha}
    f.arm = {"work_order": WO, "line_control_authorization_id": G1, "manifest_authorization_id": G2,
             "line_policy_authorization_id": G3, "policy_sha256": f.afo_sha, "role_trials": f.trials,
             "mission": {"limits": {"deadline": f.deadline}}}
    f.case = {"case_id": "case-fixture", "repeat": 1, "arms": {"baseline": f.arm}}
    f.document = {"roles": {"author": {"model": AUTHOR}, "inspector": {"model": INSPECTOR}}, "cases": [f.case]}
    f.control = {"authorization_ref": G1, "fixture": "control"}
    sha = digest(f.document)
    f.job = {"job_id": "afo-product-" + "a" * 24, "order_id": order_id_for("line-local", WO),
             "native_experiment_ref": {"path": f"{native.DIRECTORY}/{sha}.json", "sha256": sha}, "model": AUTHOR,
             "line_origin": {"campaign_path": str(tmp_path / "campaign.yaml"), "policy_path": str(f.line_policy),
                             "auth_base": str(f.line), "allowed_signers": str(f.line / "allowed-signers")}}
    f.order = {"request_id": WO, "policy_sha256": f.line_sha, "authorization_id": G3,
               "envelope": json.dumps({"request_id": WO, "driver_class": DC, "model_profile": "cpu"})}
    long = f.now + timedelta(minutes=45)
    f.sign = lambda *a, **k: sign(f, *a, **k)
    f.sign(G1, f.afo_sha, "line-recovery-014:" + digest(f.control), expiry=long)
    f.sign(G2, f.afo_sha, "sha256:" + digest(f.document), expiry=long)
    for role in native.ROLES:
        f.sign("AUTH-ROLE-" + role, f.afo_sha, "qualification-product-014:" + f.trials[role]["sha256"], expiry=long)
    f.sign(G3, f.line_sha, None, expiry=f.now + timedelta(minutes=20), base=f.line)
    f.eff = policy.load()
    assert f.eff.mode == "PILOT", f.eff.issues
    f.line_paths = {"policy_path": f.line_policy, "auth_base": f.line, "allowed_signers": f.line / "allowed-signers"}
    return f


def write_line_policy(f, backoff):
    raw = yaml.safe_load((REPO_ROOT / "config/factory/line-policy.yaml").read_bytes())
    raw.update(mode="PILOT", authorization_ref=G3)
    raw.setdefault("pacing", {})["infra_backoff_base_s"] = backoff
    f.line_policy.write_text(yaml.safe_dump(raw))
    f.line_sha = line_orders.load_policy(f.line_policy).sha256


def sign(f, ref, policy_sha, runbook, *, expiry, base=None, models=None, approver="fixture", key=None,
         services=("line_stack_restart",)):
    base = base or f.afo
    value = {"schema_version": "1.0", "authorization_id": ref, "approver": approver,
             "approval_evidence_ref": "fixture:c2a5a", "issued_utc": (f.now - timedelta(seconds=5)).isoformat(),
             "expires_utc": expiry.isoformat(), "policy_sha256": policy_sha, "mode": "PILOT",
             "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
             "scope": {"order_ids": [WO], "driver_classes": [DC], "models": models or ["cpu", AUTHOR, INSPECTOR],
                       "service_actions": list(services)},
             "signature_ref": ref + ".sig", "signed_runbook_ref": runbook}
    path = base / (ref + ".json")
    if path.exists():
        path.chmod(0o600)
        (base / (ref + ".sig")).unlink(missing_ok=True)
    path.write_bytes(canonical_json(value))
    authz.sign(path, key or f.key)
    return path


def seal(f, **kw):
    args = dict(job=f.job, order=f.order, control=f.control, eff=f.eff, document=f.document, case=f.case,
                name="baseline", line_paths=f.line_paths, captured={"utc": f.now.isoformat(), "boot_id": "fixture"})
    args.update(kw)
    return A.seal(f.root, **args)


def final(f):
    return A.authority_directory(f.root, f.job)


def unsealed(f, detail, **kw):
    with pytest.raises(Refused) as exc:
        seal(f, **kw)
    assert (exc.value.code, exc.value.detail) == (A.UNSEALED, detail)
    parent = final(f).parent
    assert not final(f).exists()
    assert not parent.exists() or not [p for p in parent.iterdir() if p.name.startswith(".stage-")]


def test_seal_publishes_receipt_and_private_copies(fx):
    receipt = seal(fx)
    assert set(receipt) == {"schema", "job_id", "order_id", "manifest_sha256", "case_id", "repeat", "arm",
                            "work_order", "afo_policy_sha256", "afo_mode", "line_policy_sha256",
                            "line_authorization_id", "control_sha256", "document_sha256", "request", "job_model",
                            "grants", "files", "revocation_absent", "captured"}
    assert receipt["schema"] == A.SCHEMA and receipt["arm"] == "baseline" and receipt["case_id"] == "case-fixture"
    assert receipt["afo_policy_sha256"] == fx.afo_sha and receipt["line_policy_sha256"] == fx.line_sha
    assert receipt["request"] == {"order_id": WO, "driver_class": DC, "model": "cpu"}
    assert receipt["job_model"] == AUTHOR and receipt["revocation_absent"] == ["afo", "line"]
    assert receipt["grants"]["control"] == {"authorization_id": G1, "domain": "afo", "record": f"afo/{G1}.json",
                                            "signature": f"afo/{G1}.sig"}
    assert receipt["grants"]["line_policy"]["domain"] == "line"
    sha = fx.job["native_experiment_ref"]["sha256"]
    assert (receipt["job_id"], receipt["order_id"], receipt["manifest_sha256"], receipt["repeat"],
            receipt["work_order"], receipt["afo_mode"], receipt["line_authorization_id"]) == (
        fx.job["job_id"], fx.job["order_id"], sha, 1, WO, "PILOT", G3)
    assert (receipt["control_sha256"], receipt["document_sha256"]) == (digest(fx.control), digest(fx.document))
    expected = {"control": (G1, "afo"), "manifest": (G2, "afo"), "line_policy": (G3, "line"),
                **{"role_trial:" + role: ("AUTH-ROLE-" + role, "afo") for role in native.ROLES}}
    assert receipt["grants"] == {key: {"authorization_id": aid, "domain": domain, "record": f"{domain}/{aid}.json",
                                       "signature": f"{domain}/{aid}.sig"} for key, (aid, domain) in expected.items()}
    assert set(receipt["files"]) == {"afo/policy.yaml", "afo/allowed-signers", "line/policy.yaml",
                                     "line/allowed-signers",
                                     *(value["record"] for value in receipt["grants"].values()),
                                     *(value["signature"] for value in receipt["grants"].values())}
    assert receipt["files"]["afo/policy.yaml"] == sha256_bytes(fx.afo_policy.read_bytes())
    assert receipt["captured"] == {"utc": fx.now.isoformat(), "boot_id": "fixture"}
    directory = final(fx)
    assert json.loads((directory / "authority.json").read_bytes()) == receipt
    for rel, sha in receipt["files"].items():
        info = (directory / rel).stat()
        assert sha256_bytes((directory / rel).read_bytes()) == sha
        assert info.st_mode & 0o777 == 0o400 and info.st_nlink == 1
    info = (directory / "authority.json").stat()
    assert info.st_mode & 0o777 == 0o400 and info.st_nlink == 1
    for d in (directory, directory / "afo", directory / "line", directory.parent):
        assert d.stat().st_mode & 0o777 == 0o700
    assert not [p for p in directory.parent.iterdir() if p.name.startswith(".stage-")]


def test_seal_copies_present_revocation_list(fx):
    (fx.afo / "revoked.txt").write_text("AUTH-UNRELATED\n")
    receipt = seal(fx)
    assert receipt["revocation_absent"] == ["line"]
    assert receipt["files"]["afo/revoked.txt"] == sha256_bytes(b"AUTH-UNRELATED\n")


def test_replay_returns_first_receipt_and_detects_changes(fx):
    first = seal(fx)
    directory = final(fx)
    def state():
        return ({p: p.stat().st_mtime_ns for p in directory.rglob("*")}, sorted(directory.parent.iterdir()),
                directory.parent.stat().st_mtime_ns, directory.stat().st_mtime_ns)

    before = state()
    again = seal(fx, captured={"utc": (fx.now + timedelta(minutes=1)).isoformat(), "boot_id": "other"})
    assert again == first and state() == before
    fx.sign(G2, fx.afo_sha, "sha256:" + digest(fx.document), expiry=fx.now + timedelta(minutes=45),
            services=("line_stack_restart", "fixture_extra"))  # the authority itself stays intact
    with pytest.raises(Refused) as exc:
        seal(fx)
    assert exc.value.code == A.CHANGED


def test_replay_detects_changed_line_policy(fx):
    seal(fx)
    write_line_policy(fx, 61)
    fx.sign(G3, fx.line_sha, None, expiry=fx.now + timedelta(minutes=20), base=fx.line)
    fx.order = {**fx.order, "policy_sha256": fx.line_sha}
    with pytest.raises(Refused) as exc:
        seal(fx)
    assert exc.value.code == A.CHANGED


def test_refusal_missing_signature(fx):
    (fx.afo / "AUTH-ROLE-author.sig").unlink()
    unsealed(fx, "MISSING:afo/AUTH-ROLE-author.sig")


def test_refusal_foreign_signer(fx, tmp_path):
    other = tmp_path / "other-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other)], check=True)
    fx.sign(G2, fx.afo_sha, "sha256:" + digest(fx.document), expiry=fx.now + timedelta(minutes=45), key=other)
    unsealed(fx, "AUTH:manifest:AUTH_SIGNATURE_INVALID")


def test_refusal_revoked_control(fx):
    (fx.afo / "revoked.txt").write_text(G1 + "\n")
    unsealed(fx, "AUTH:control:AUTH_REVOKED")


def test_refusal_expired_line_grant_then_success(fx):
    late = {"utc": (fx.now + timedelta(minutes=21)).isoformat(), "boot_id": "fixture"}
    unsealed(fx, "AUTH:line_policy:AUTH_NOT_CURRENT", captured=late)
    fx.sign(G3, fx.line_sha, None, expiry=fx.now + timedelta(minutes=40), base=fx.line)
    assert seal(fx, captured=late)["captured"] == late


def test_refusal_control_scope_without_job_model(fx):
    fx.sign(G1, fx.afo_sha, "line-recovery-014:" + digest(fx.control), expiry=fx.now + timedelta(minutes=45),
            models=["cpu", INSPECTOR])
    unsealed(fx, "AUTH:control:AUTH_OUT_OF_SCOPE")


def test_refusal_record_for_another_id(fx):
    other = "AUTH-MANIFEST-OTHER"
    fx.sign(other, fx.afo_sha, "sha256:" + digest(fx.document), expiry=fx.now + timedelta(minutes=45))
    (fx.afo / (G2 + ".json")).chmod(0o600)
    record = json.loads((fx.afo / (other + ".json")).read_bytes())
    record["signature_ref"] = "other-manifest.sig"
    shutil.copyfile(fx.afo / (other + ".sig"), fx.afo / "other-manifest.sig")
    (fx.afo / (G2 + ".json")).write_bytes(canonical_json(record))
    unsealed(fx, "AUTH:manifest:AUTH_ID_MISMATCH")


def test_refusal_afo_policy_sha(fx):
    # The live AFO policy changes after policy.load(): same authorization_ref, another SHA than eff.sha256.
    raw = yaml.safe_load(fx.afo_policy.read_bytes())
    raw["fixture_note"] = "changed after use"
    fx.afo_policy.write_text(yaml.safe_dump(raw))
    unsealed(fx, "POLICY:afo")


def test_refusal_arm_policy_sha(fx):
    fx.arm["policy_sha256"] = "0" * 64
    unsealed(fx, "POLICY:afo")


def test_refusal_order_policy_sha(fx):
    fx.order = {**fx.order, "policy_sha256": "0" * 64}
    unsealed(fx, "POLICY:line")


def test_refusal_order_authorization(fx):
    fx.order = {**fx.order, "authorization_id": "AUTH-OTHER"}
    unsealed(fx, "ID:line_policy")


def test_refusal_control_runbook(fx):
    fx.control = {**fx.control, "fixture": "another control"}
    unsealed(fx, "AUTH:control:RUNBOOK")


def _resign_with_signature(fx, ref, signature_ref):
    record_path = fx.afo / (ref + ".json")
    record = json.loads(record_path.read_bytes())
    record["signature_ref"] = signature_ref
    target = fx.afo / signature_ref
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(fx.afo / (ref + ".sig"), target)
    record_path.chmod(0o600)
    record_path.write_bytes(canonical_json(record))


def test_refusal_reserved_name(fx):
    (fx.afo / "revoked.txt").write_text("AUTH-UNRELATED\n")
    record_path = fx.afo / "AUTH-ROLE-author.json"
    record = json.loads(record_path.read_bytes())
    record["signature_ref"] = "revoked.txt"
    record_path.chmod(0o600)
    record_path.write_bytes(canonical_json(record))
    unsealed(fx, "NAME_RESERVED")


def test_refusal_nested_name(fx):
    _resign_with_signature(fx, "AUTH-ROLE-author", "x/y.sig")
    unsealed(fx, "NAME_INVALID")


def test_refusal_name_collision(fx):
    _resign_with_signature(fx, "AUTH-ROLE-author", G2 + ".sig")
    unsealed(fx, "NAME_COLLISION")


def test_copies_alone_suffice(fx):
    receipt = seal(fx)
    directory = final(fx)
    shutil.rmtree(fx.afo)
    shutil.rmtree(fx.line)
    inputs = {"request": receipt["request"], "job_request": {**receipt["request"], "model": AUTHOR},
              "afo_sha256": fx.afo_sha, "afo_mode": "PILOT", "control_sha256": digest(fx.control),
              "document_sha256": digest(fx.document), "control_id": G1, "manifest_id": G2, "line_id": G3,
              "role_trial_ids": {role: "AUTH-ROLE-" + role for role in native.ROLES},
              "role_trial_sha256": {role: fx.trials[role]["sha256"] for role in native.ROLES},
              "deadline": fx.deadline, "work_order": WO, "driver_class": DC,
              "models": sorted(["cpu", AUTHOR, INSPECTOR]), "order_policy_sha256": fx.line_sha,
              "order_authorization_id": G3, "captured_utc": receipt["captured"]["utc"]}
    A.verify_staged(directory, inputs)
    signature = directory / "afo" / (G2 + ".sig")
    signature.chmod(0o600)
    raw = bytearray(signature.read_bytes())
    raw[len(raw) // 2] ^= 1
    signature.write_bytes(bytes(raw))
    with pytest.raises(Refused) as exc:
        A.verify_staged(directory, inputs)
    assert (exc.value.code, exc.value.detail) == (A.UNSEALED, "AUTH:manifest:AUTH_SIGNATURE_INVALID")


def test_seal_job_selects_arm_and_refuses_unmatched(fx, monkeypatch):
    private_dir(fx.root, "state/supervisor")
    store = Store(state_dir() / "supervisor/line-queue.sqlite3")
    monkeypatch.setattr(native, "load", lambda ref, root: fx.document)
    receipt = A.seal_job(store, fx.job, fx.order, fx.control, fx.eff)
    from forge_factory.lrtx.provider_process import boot_id

    assert receipt["arm"] == "baseline" and receipt["captured"]["boot_id"] == boot_id()
    other = {**fx.job, "job_id": "afo-product-" + "b" * 24, "order_id": order_id_for("line-local", "WO-OTHER-1")}
    with pytest.raises(Refused) as exc:
        A.seal_job(store, other, fx.order, fx.control, fx.eff)
    assert (exc.value.code, exc.value.detail) == (A.UNSEALED, "ERROR:ValueError")


def test_bind_native_seals_before_submit_intent():
    tree = ast.parse(Path(line_recovery_product.__file__).read_text())
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "bind_native")
    parents = {}
    for node in ast.walk(function):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    calls = [n for n in ast.walk(function) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "seal_job"]
    assert len(calls) == 1
    call = calls[0]
    chain, node = [], call
    while node in parents:
        node = parents[node]
        chain.append(node)
    assert not any(isinstance(n, ast.Try) for n in chain)
    branch = next(n for n in chain if isinstance(n, ast.If))
    assert ast.unparse(branch.test) == "job.get('native_experiment_ref') is not None"
    header = next(n for n in ast.walk(function) if isinstance(n, ast.If) and "durable_native_header" in ast.unparse(n.test))
    submits = [n for n in ast.walk(function) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "_save_evidence" and any(isinstance(a, ast.Constant)
               and a.value == "PRODUCT_NATIVE_SUBMIT_INTENT" for a in n.args)]
    assert len(submits) == 1
    assert header.lineno < call.lineno < submits[0].lineno
