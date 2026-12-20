"""W0 (ADR-DA-028): the owner's signature waiver for EXP-001 grant records.

A waived record (approver OWNER_WAIVER_2026-12-19) is never a signature: it decides AUTH_OK_OWNER_WAIVER, is read only
below the allowlisted roots or from a private staged copy, and is confined to PILOT, exact order scope, the EXP-001
actions, the CPU model allowlist, the EXP-001 runbooks and at most 14 days. Every time is relative to the fixture's
NOW; no fixture uses a fixed date.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from forge_factory.afo import authz, policy
from forge_factory.common import REPO_ROOT, canonical_json

W = authz.OWNER_WAIVER["id"]
ORN, QW = sorted(authz.WAIVABLE_ROLE_MODELS)  # "hf.co/ornith-ai/..." sorts before "qwen3.8:..."
REQ = {"order_id": "WO-W0-1", "driver_class": "generic", "model": "cpu"}
UNSCOPED = "AUTH_WAIVER_REQUEST_UNSCOPED"
SHA_FIXTURE = "f" * 64  # the AFO policy digest the records of `check` are bound to


@pytest.fixture
def env(tmp_path, monkeypatch):
    now = datetime.now(UTC).replace(microsecond=0)
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_RECORD", raising=False)
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_SHA256", raising=False)
    key = tmp_path / "owner_ed25519"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "owner", "-f", str(key)], check=True)
    signers = tmp_path / "allowed_signers"
    signers.write_text(f'owner namespaces="{authz.NAMESPACE}" {key.with_suffix(".pub").read_text()}')
    root = tmp_path / "root"
    root.mkdir(mode=0o700)
    auth = root / "auth"
    auth.mkdir(mode=0o700)
    default_roots = authz.WAIVER_ROOTS
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (root,))
    monkeypatch.setattr(authz, "AUTH_DIR", auth)
    monkeypatch.setattr(authz, "ALLOWED_SIGNERS", signers)
    monkeypatch.setattr(authz, "REVOKED", auth / "revoked.txt")
    return SimpleNamespace(tmp=tmp_path, root=root, auth=auth, key=key, signers=signers, now=now,
                           default_roots=default_roots)


def _set(raw: dict, dotted: str, value) -> None:
    cur = raw
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value


def policy_file(env, ref, name="afo-policy.yaml", **flags):
    """The shipped AFO policy, PILOT, bound to `ref`, recovery planner off; `flags` maps dotted keys to values."""
    raw = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    raw.update(mode="PILOT", authorization_ref=ref)
    raw["engineering"]["enable_recovery_planner"] = False
    for dotted, value in flags.items():
        _set(raw, dotted, value)
    path = env.tmp / name
    path.write_text(yaml.safe_dump(raw))
    return path, policy.load(path).sha256


def record(env, sha, aid="WAIVED-EXP001-T1", **over):
    return {"schema_version": "1.0", "authorization_id": aid, "approver": W,
            "approval_evidence_ref": authz.OWNER_WAIVER["evidence_ref"],
            "issued_utc": (env.now - timedelta(minutes=5)).isoformat(),
            "expires_utc": (env.now + timedelta(days=7)).isoformat(),
            "policy_sha256": sha, "mode": "PILOT",
            "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
            "scope": {"order_ids": ["WO-W0-1"], "driver_classes": ["generic"], "models": ["cpu", ORN, QW],
                      "service_actions": ["line_stack_restart"]},
            "signature_ref": aid + ".sig", "signed_runbook_ref": None, **over}


def het_record(env, sha, aid="WAIVED-EXP001-HET"):
    return record(env, sha, aid, allowed_actions=["het_preflight_check"],
                  scope={"order_ids": ["WO-W0-1"], "models": ["cpu"]}, signed_runbook_ref="het-preflight:" + "a" * 64)


REPLAY = "EXP-001-REPLAY-1"
REPLAY_REQ = {"order_id": REPLAY, "model": "cpu"}


def replay_record(env, sha, aid="WAIVED-EXP001-REPLAY-1", models=("cpu",)):
    """W0 rev 4: the EXP-001 request-replay grant shape (EXP-001 contract rev 3, section 6)."""
    return record(env, sha, aid, allowed_actions=["cpu_request_replay"],
                  scope={"order_ids": [REPLAY], "models": list(models), "service_actions": []},
                  signed_runbook_ref="sha256:" + "c" * 64)


def _write_record(path: Path, rec: dict) -> None:
    if path.exists():
        path.chmod(0o600)
    path.write_bytes(canonical_json(rec))
    path.chmod(0o600)


def put(env, rec, *, waive=True, base=None):
    base = base or env.auth
    path = base / f"{rec['authorization_id']}.json"
    _write_record(path, rec)
    sig = base / rec["signature_ref"]
    if sig.is_symlink() or sig.exists():
        sig.unlink()
    if waive:
        authz.waive(path)
    else:
        sig.write_bytes(authz.waiver_body(rec))
    return path


def signed(env, sha, aid="OWNER-T1", **over):
    rec = record(env, sha, aid, approver="owner", approval_evidence_ref="fixture:w0", **over)
    path = env.auth / f"{aid}.json"
    _write_record(path, rec)
    (env.auth / f"{aid}.sig").unlink(missing_ok=True)
    authz.sign(path, env.key)
    return rec


def check(env, rec, action=None, request=None, mode="PILOT", now=None, base=None):
    return authz.verify(rec, policy_sha256=SHA_FIXTURE, mode=mode, action=action, request=request,
                        now=now or env.now, base=base or env.auth)


@pytest.fixture
def sig_spy(monkeypatch):
    calls = []
    real = authz.signature_valid

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(authz, "signature_valid", spy)
    return calls


# ------------------------------------------------------------------------------------------------------ T1
def test_t1_waived_record_is_accepted_in_scope_without_a_signature(env, sig_spy):
    rec = record(env, SHA_FIXTURE)
    put(env, rec)
    assert check(env, rec, "launch_workorder", REQ) == authz.AuthDecision(True, "AUTH_OK_OWNER_WAIVER", W,
                                                                           "WAIVED-EXP001-T1")
    assert check(env, rec).code == "AUTH_OK_OWNER_WAIVER"
    alias = check(env, rec, "recover_workorder", {**REQ, "model": QW})
    assert (alias.allow, alias.code) == (False, UNSCOPED)  # decision 13, although QW is in scope.models
    het = het_record(env, SHA_FIXTURE)
    put(env, het)
    assert check(env, het, "het_preflight_check", {"order_id": "WO-W0-1"}).code == "AUTH_OK_OWNER_WAIVER"
    replay = replay_record(env, SHA_FIXTURE)
    put(env, replay)
    assert check(env, replay, "cpu_request_replay", REPLAY_REQ) == authz.AuthDecision(
        True, "AUTH_OK_OWNER_WAIVER", W, "WAIVED-EXP001-REPLAY-1")  # W0 rev 4
    assert sig_spy == []


# ------------------------------------------------------------------------------------------------------ T2
def test_t2_waiver_body_is_published_once_and_never_overwritten(env, monkeypatch):
    rec = record(env, SHA_FIXTURE)
    path = put(env, rec, waive=False)
    (env.auth / rec["signature_ref"]).unlink()
    result = authz.waive(path)
    sig = env.auth / rec["signature_ref"]
    body = sig.read_bytes()
    assert body == authz.waiver_body(rec)
    parsed = json.loads(body)
    assert set(parsed) == {"schema", "waiver", "quote", "authorization_id", "record_sha256"}
    assert parsed["record_sha256"] == hashlib.sha256(authz.message(rec)).hexdigest()
    assert not body.startswith(b"-----BEGIN SSH SIGNATURE-----")
    info = sig.stat()
    assert info.st_mode & 0o777 == 0o400 and info.st_nlink == 1
    assert sorted(p.name for p in env.auth.iterdir()) == sorted([path.name, sig.name])
    assert result == {"waiver": str(sig), "authorization_id": rec["authorization_id"],
                      "record_sha256": hashlib.sha256(authz.message(rec)).hexdigest(),
                      "waiver_sha256": hashlib.sha256(body).hexdigest()}
    mtime = info.st_mtime_ns
    assert authz.waive(path) == result
    assert sig.read_bytes() == body and sig.stat().st_mtime_ns == mtime
    rec2 = {**rec, "scope": {**rec["scope"], "order_ids": ["WO-W0-1", "WO-W0-2"]}}
    _write_record(path, rec2)
    with pytest.raises(authz.WaiverRefused) as exc:
        authz.waive(path)
    assert exc.value.code == "WAIVE_TARGET_EXISTS" and sig.read_bytes() == body
    from forge_factory.afo import durable

    fresh = record(env, SHA_FIXTURE, "WAIVED-EXP001-T2B")
    fresh_path = env.auth / "WAIVED-EXP001-T2B.json"
    _write_record(fresh_path, fresh)

    def refuse(*_a, **_k):
        raise durable.Refused("IMMUTABLE_ARTIFACT_CHANGED", "fixture")

    monkeypatch.setattr(durable, "immutable_bytes", refuse)
    with pytest.raises(authz.WaiverRefused) as exc:
        authz.waive(fresh_path)
    assert exc.value.code == "WAIVE_TARGET_EXISTS"


# ------------------------------------------------------------------------------------------------------ T3
def _ids(n):
    return [f"WO-W0-{i}" for i in range(1, n + 1)]


T3_CASES = {
    "a": ({"mode": "ACTIVE"}, "mode"),
    "b": ({"scope": {"driver_classes": ["generic"], "models": ["cpu"]}}, "order_ids"),
    "c": ({"scope": {"order_ids": [], "models": ["cpu"]}}, "order_ids"),
    "d": ({"scope": {"order_ids": _ids(65), "models": ["cpu"]}}, "order_ids"),
    "e": ({"allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder", "operate_service"]},
          "allowed_actions"),
    "f": ({"allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder", "reconcile_run"]},
          "allowed_actions"),
    "g": ({"allowed_actions": []}, "allowed_actions"),
    "h": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu"], "service_actions": ["line_orphan_sweep"]}},
          "service_actions"),
    "i": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu"],
                     "service_actions": ["line_stack_restart", "service_restart"]}}, "service_actions"),
    "j": ({"scope": {"order_ids": ["WO-W0-1"]}}, "models"),
    "k": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu", "local-rtx-v2"]}}, "models"),
    "l": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cloud-bridge-claude-author-claude-inspector"]}}, "models"),
    "m": ("window+", "window"),
    "n": ("window0", "window"),
    "o": ("naive", "window"),
    "p": ({"approval_evidence_ref": "owner chat"}, "approval_evidence_ref"),
    "q": ({"signature_ref": "other.sig"}, "signature_ref"),
    "r": ("plain-id", "authorization_id"),
    "s": ({"signed_runbook_ref": "mission-capacity-amendment-014:" + "a" * 64}, "signed_runbook_ref"),
    "t": ({"signed_runbook_ref": "qualification-014:" + "a" * 64}, "signed_runbook_ref"),
    "u": ({"signed_runbook_ref": "factory-revision:" + "a" * 40}, "signed_runbook_ref"),
    "v": ({"signed_runbook_ref": "sha256:" + "A" * 64}, "signed_runbook_ref"),
    "w": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu", "codex-claude"]}}, "models"),
    "x": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu", "deepseek-flash"]}}, "models"),
    "y": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu", "made-up-model"]}}, "models"),
    "z": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu", "local-rtx-v9-not-in-catalogue"]}}, "models"),
    "aa": ({"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu"], "maintenance_window_ref": None}},
           "maintenance_window_ref"),
    "ab": ("long-id", "authorization_id"),
}


def _t3_record(env, case):
    change, _ = T3_CASES[case]
    issued = env.now - timedelta(minutes=5)
    if change == "window+":
        return record(env, SHA_FIXTURE, issued_utc=issued.isoformat(),
                      expires_utc=(issued + timedelta(days=14, seconds=1)).isoformat())
    if change == "window0":
        return record(env, SHA_FIXTURE, issued_utc=issued.isoformat(), expires_utc=issued.isoformat())
    if change == "naive":
        return record(env, SHA_FIXTURE, issued_utc=issued.replace(tzinfo=None).isoformat(),
                      expires_utc=(env.now + timedelta(days=7)).replace(tzinfo=None).isoformat())
    if change == "plain-id":
        return record(env, SHA_FIXTURE, "EXP001-T1")
    if change == "long-id":
        return record(env, SHA_FIXTURE, "WAIVED-" + "x" * 118)
    return record(env, SHA_FIXTURE, **change)


@pytest.mark.parametrize("case", sorted(T3_CASES))
def test_t3_record_limits_refuse_scope(env, case, capsys):
    rec = _t3_record(env, case)
    rule = T3_CASES[case][1]
    path = put(env, rec, waive=False)
    mode = "ACTIVE" if case == "a" else "PILOT"
    d = check(env, rec, mode=mode)
    if case == "o":
        assert authz._window_ok(rec) is False
        assert d.allow is False and d.code in {"AUTH_SCHEMA_INVALID", "AUTH_WAIVER_SCOPE_INVALID"}
        return
    assert (d.allow, d.code, d.reason) == (False, "AUTH_WAIVER_SCOPE_INVALID", rule)
    sig = env.auth / rec["signature_ref"]
    if sig.exists():
        sig.unlink()
    assert authz.main(["waive", str(path)]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["refused"] == "AUTH_WAIVER_SCOPE_INVALID" and out["reason"] == rule
    assert not sig.exists()


@pytest.mark.parametrize("over", [
    {"expires_utc": "14d"}, {"scope": {"order_ids": _ids(64), "models": ["cpu"]}}, {"aid": "WAIVED-" + "x" * 117},
    *({"signed_runbook_ref": form + ":" + "a" * 64}
      for form in ("line-recovery-014", "sha256", "qualification-product-014", "het-preflight", "private-fabro")),
    {"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu"]}},
    {"scope": {"order_ids": ["WO-W0-1"], "models": ["cpu", ORN, QW]}}])
def test_t3_boundaries_are_accepted(env, over):
    over = dict(over)
    aid = over.pop("aid", "WAIVED-EXP001-T1")
    if over.get("expires_utc") == "14d":
        issued = env.now - timedelta(minutes=5)
        over.update(issued_utc=issued.isoformat(), expires_utc=(issued + timedelta(days=14)).isoformat())
    rec = record(env, SHA_FIXTURE, aid, **over)
    assert len(aid) <= authz.WAIVER_ID_MAX
    assert authz.waiver_errors(rec) == []
    put(env, rec)
    assert check(env, rec).code == "AUTH_OK_OWNER_WAIVER"


def test_t3_rev4_the_replay_action_is_waivable_and_unknown_actions_are_not(env):
    replay = replay_record(env, SHA_FIXTURE)
    assert authz.waiver_errors(replay) == []
    both = record(env, SHA_FIXTURE, allowed_actions=["recover_workorder", "cpu_request_replay"])
    assert authz.waiver_errors(both) == []
    unknown = replay_record(env, SHA_FIXTURE)
    unknown["allowed_actions"] = ["cpu_request_replay", "cpu_request_replay_all"]
    assert authz.waiver_errors(unknown) == ["allowed_actions"]
    put(env, unknown, waive=False)
    assert (check(env, unknown).code, check(env, unknown).reason) == ("AUTH_WAIVER_SCOPE_INVALID", "allowed_actions")


def test_t3_combined_rules_are_listed_in_order(env):
    rec = record(env, SHA_FIXTURE, allowed_actions=["submit_workorder", "operate_service"],
                 scope={"driver_classes": ["generic"], "models": ["cpu"]})
    put(env, rec, waive=False)
    assert check(env, rec).reason == "allowed_actions,order_ids"


# ------------------------------------------------------------------------------------------------------ T4
def _real_ssh_signature(env, rec) -> bytes:
    msg = env.tmp / "msg"
    msg.write_bytes(authz.message(rec))
    subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(env.key), "-n", authz.NAMESPACE, str(msg)], check=True,
                   capture_output=True)
    return (env.tmp / "msg.sig").read_bytes()


@pytest.mark.parametrize("case", list("abcdefghij"))
def test_t4_forged_or_broken_waiver_body_is_invalid(env, case, monkeypatch):
    rec = record(env, SHA_FIXTURE)
    put(env, rec)
    sig = env.auth / rec["signature_ref"]
    sig.chmod(0o600)
    other = record(env, SHA_FIXTURE, scope={**rec["scope"], "order_ids": ["WO-W0-9"]})
    body = json.loads(authz.waiver_body(rec))
    if case == "a":
        sig.write_bytes(authz.waiver_body(other))
    elif case == "b":
        _write_record(env.auth / f"{rec['authorization_id']}.json", other)
        rec = other
    elif case == "c":
        sig.write_bytes(canonical_json({**body, "quote": "sign nothing"}))
    elif case == "d":
        sig.write_bytes(canonical_json({**body, "schema": "forge-c/afo-owner-waiver/2"}))
    elif case == "e":
        sig.unlink()
    elif case == "f":
        sig.write_bytes(b"x" * 4097)
    elif case == "g":
        sig.write_bytes(_real_ssh_signature(env, rec))
    elif case == "h":
        target = env.tmp / "elsewhere.sig"
        target.write_bytes(authz.waiver_body(rec))
        sig.unlink()
        sig.symlink_to(target)
    elif case == "i":
        sig.unlink()
        sig.mkdir()
    elif case == "j":
        sig.unlink()
        os.mkfifo(sig)
    closed, opened = [], []
    real_close, real_open = os.close, os.open

    def spy_open(path, *a, **k):
        fd = real_open(path, *a, **k)
        if str(path).endswith(".sig"):
            opened.append(fd)
        return fd

    def spy_close(fd):
        closed.append(fd)
        return real_close(fd)

    monkeypatch.setattr(authz.os, "open", spy_open)
    monkeypatch.setattr(authz.os, "close", spy_close)
    result = []
    worker = threading.Thread(target=lambda: result.append(check(env, rec)), daemon=True)
    worker.start()
    worker.join(5)
    assert result, "verify blocked"
    assert (result[0].allow, result[0].code) == (False, "AUTH_WAIVER_INVALID")
    if case in "ij":
        assert opened and set(opened) <= set(closed)
        path, sha = policy_file(env, rec["authorization_id"])
        assert authz.find("PILOT", sha, ref=rec["authorization_id"]).allow is False
        assert policy.load(path).mode == "OBSERVE_ONLY"


# ------------------------------------------------------------------------------------------------------ T5
def test_t5_only_the_waiver_principal_is_waived(env, sig_spy):
    cases = [("owner", "OWNER-1", "AUTH_SIGNATURE_INVALID"),
             ("OWNER_WAIVER_2026-11-11", "OWNER-2", "AUTH_SIGNATURE_INVALID"),
             (W + " ", "WAIVED-EXP001-T1", "AUTH_WAIVER_ID_RESERVED"),
             (W + " ", "OWNER-4", "AUTH_SIGNATURE_INVALID")]
    for approver, aid, code in cases:
        rec = record(env, SHA_FIXTURE, aid, approver=approver)
        put(env, rec, waive=False)
        assert check(env, rec).code == code, (approver, aid)
    sig_spy.clear()
    rec = record(env, SHA_FIXTURE, "WAIVED-X", approver="owner")
    _write_record(env.auth / "WAIVED-X.json", rec)
    (env.auth / "WAIVED-X.sig").write_bytes(_real_ssh_signature(env, rec))
    assert check(env, rec).code == "AUTH_WAIVER_ID_RESERVED" and sig_spy == []


# ------------------------------------------------------------------------------------------------------ T6
def test_t6_the_owner_signed_path_is_unchanged(env, sig_spy):
    rec = signed(env, SHA_FIXTURE)
    assert check(env, rec, "launch_workorder", REQ) == authz.AuthDecision(True, "AUTH_OK", "", "OWNER-T1")
    assert len(sig_spy) == 1


# ------------------------------------------------------------------------------------------------------ T7
def test_t7_every_non_signature_check_still_applies(env):
    rec = record(env, SHA_FIXTURE)
    put(env, rec)
    revoked = {**rec, "revoked_utc": env.now.isoformat()}
    assert check(env, revoked).code == "AUTH_REVOKED"
    (env.auth / "revoked.txt").write_text(rec["authorization_id"] + "\n")
    assert check(env, rec).code == "AUTH_REVOKED"
    (env.auth / "revoked.txt").unlink()
    issued, expires = datetime.fromisoformat(rec["issued_utc"]), datetime.fromisoformat(rec["expires_utc"])
    assert check(env, rec, now=issued - timedelta(seconds=1)).code == "AUTH_NOT_CURRENT"
    assert check(env, rec, now=expires).code == "AUTH_NOT_CURRENT"
    zero = record(env, "0" * 64, "WAIVED-EXP001-T7")
    put(env, zero)
    assert check(env, zero).code == "AUTH_POLICY_MISMATCH"
    assert check(env, {**rec, "extra": 1}).code == "AUTH_SCHEMA_INVALID"
    assert check(env, rec, "het_preflight_check", {"order_id": "WO-W0-1"}).code == "AUTH_ACTION_NOT_ALLOWED"
    assert check(env, rec, "operate_service", REQ).code == "AUTH_ACTION_NOT_ALLOWED"
    assert check(env, rec, "cpu_request_replay", REPLAY_REQ).code == "AUTH_ACTION_NOT_ALLOWED"  # W0 rev 4
    for change in ({"order_id": "WO-OTHER"}, {"model": "local-rtx-v2"}, {"driver_class": "other"}):
        assert check(env, rec, "launch_workorder", {**REQ, **change}).code == "AUTH_OUT_OF_SCOPE"


# ------------------------------------------------------------------------------------------------------ T8
def test_t8_rev4_replay_requests_need_the_replay_id_and_the_cpu_model(env):
    replay = replay_record(env, SHA_FIXTURE)
    put(env, replay)
    d = check(env, replay, "cpu_request_replay", {"model": "cpu"})
    assert (d.allow, d.code) == (False, UNSCOPED)  # row 13: the replay action is order-bound
    assert check(env, replay, "cpu_request_replay", {**REPLAY_REQ, "model": QW}).code == "AUTH_OUT_OF_SCOPE"
    aliased = replay_record(env, SHA_FIXTURE, "WAIVED-EXP001-REPLAY-ALIAS", models=("cpu", ORN, QW))
    put(env, aliased)
    for alias in (QW, ORN):  # row 15, although the alias is in scope.models
        d = check(env, aliased, "cpu_request_replay", {**REPLAY_REQ, "model": alias})
        assert (d.allow, d.code, d.reason) == (False, UNSCOPED, f"model={alias}")
    assert check(env, aliased, "cpu_request_replay", REPLAY_REQ).code == "AUTH_OK_OWNER_WAIVER"


def test_t8_request_rules_bind_orders_services_and_models(env):
    rec = record(env, SHA_FIXTURE)
    put(env, rec)
    het = het_record(env, SHA_FIXTURE)
    put(env, het)
    no_services = record(env, SHA_FIXTURE, "WAIVED-EXP001-T8",
                         scope={"order_ids": ["WO-W0-1"], "driver_classes": ["generic"], "models": ["cpu"]})
    put(env, no_services)
    restart = {**REQ, "service_action": "line_stack_restart"}
    no_model = {k: v for k, v in restart.items() if k != "model"}
    rows = [  # (record, action, request, waived code, signed code)
        (rec, "launch_workorder", {"driver_class": "generic", "model": "cpu"}, UNSCOPED, "AUTH_OK"),
        (rec, "submit_workorder", {"driver_class": "generic", "model": "cpu"}, UNSCOPED, "AUTH_OK"),
        (rec, "launch_workorder", {"model": "cpu"}, UNSCOPED, "AUTH_OK"),
        (rec, "recover_workorder", {}, "AUTH_OK_OWNER_WAIVER", "AUTH_OK"),
        (rec, "recover_workorder", {"service_action": "line_run_worktree_cleanup"}, "AUTH_OUT_OF_SCOPE",
         "AUTH_OUT_OF_SCOPE"),
        (rec, "launch_workorder", restart, "AUTH_OK_OWNER_WAIVER", "AUTH_OK"),
        (rec, "launch_workorder", no_model, UNSCOPED, "AUTH_OK"),
        (rec, "launch_workorder", {**REQ, "model": QW}, UNSCOPED, "AUTH_OK"),
        (rec, "submit_workorder", {**REQ, "model": ORN}, UNSCOPED, "AUTH_OK"),
        (rec, "recover_workorder", {**REQ, "model": QW}, UNSCOPED, "AUTH_OK"),
        (rec, None, {"model": ORN}, UNSCOPED, "AUTH_OK"),
        (rec, "recover_workorder", REQ, "AUTH_OK_OWNER_WAIVER", "AUTH_OK"),
        (het, "het_preflight_check", {}, UNSCOPED, None),
        (no_services, "launch_workorder", restart, UNSCOPED, None),
    ]
    owner = signed(env, SHA_FIXTURE)
    for waived_rec, action, request, waived_code, signed_code in rows:
        d = check(env, waived_rec, action, request)
        assert d.code == waived_code, (action, request, d)
        if waived_code == UNSCOPED and "model" in request and request["model"] != "cpu":
            assert d.reason == f"model={request['model']}"
        if signed_code is not None:
            assert check(env, owner, action, request).code == signed_code, (action, request)


# ------------------------------------------------------------------------------------------------------ T9
def test_t9_waived_records_are_read_only_below_the_allowlisted_bases(env, monkeypatch):
    assert env.default_roots == (Path("/mnt/data/forge-c-cpu-qualification"),
                                  Path("/mnt/data/forge-c-egm-qualification-20261218"))
    assert authz.WAIVER_STAGE_PREFIXES == ("forge-private-launch-verification-", "forge-private-worker-history-",
                                           "forge-preflight-authority-")
    outside = env.tmp / "outside"
    outside.mkdir(mode=0o700)
    rec = record(env, SHA_FIXTURE)
    path = put(env, rec, waive=False, base=outside)
    assert check(env, rec, base=outside).code == "AUTH_WAIVER_BASE_NOT_ALLOWED"
    (outside / rec["signature_ref"]).unlink()
    with pytest.raises(authz.WaiverRefused) as exc:
        authz.waive(path)
    assert exc.value.code == "AUTH_WAIVER_BASE_NOT_ALLOWED" and not (outside / rec["signature_ref"]).exists()
    production = REPO_ROOT / "config/factory/afo-authorizations"
    opened = []
    monkeypatch.setattr(authz, "_waiver_matches", lambda *a: opened.append(a) or True)
    assert check(env, rec, base=production).code == "AUTH_WAIVER_BASE_NOT_ALLOWED"
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (REPO_ROOT,))
    assert check(env, rec, base=production).code == "AUTH_WAIVER_BASE_NOT_ALLOWED" and opened == []
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (env.root,))
    (env.root / "link").symlink_to(outside)
    assert authz.waiver_base_allowed(env.root / "link") is False
    (env.tmp / "elsewhere").symlink_to(env.auth)
    assert authz.waiver_base_allowed(env.tmp / "elsewhere") is True
    assert authz.waiver_base_allowed(env.tmp / "missing") is False
    staged_tmp = env.tmp / "tmp"
    staged_tmp.mkdir(mode=0o700)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", ())
    monkeypatch.setattr(tempfile, "tempdir", str(staged_tmp))
    for prefix in authz.WAIVER_STAGE_PREFIXES:
        with tempfile.TemporaryDirectory(prefix=prefix) as staged:
            assert authz.waiver_base_allowed(staged) is True
            sub = Path(staged) / "sub"
            sub.mkdir(mode=0o700)
            assert authz.waiver_base_allowed(sub) is False
            os.chmod(staged, 0o755)
            assert authz.waiver_base_allowed(staged) is False
            os.chmod(staged, 0o700)
    with tempfile.TemporaryDirectory(prefix="forge-other-") as staged:
        assert authz.waiver_base_allowed(staged) is False
    (staged_tmp / "forge-private-launch-verification-x").symlink_to(outside)
    assert authz.waiver_base_allowed(staged_tmp / "forge-private-launch-verification-x") is False



def test_t9_a_root_counts_only_while_it_is_private_and_ours(env, monkeypatch):
    """W0 rev 3.1 (review item 2): the roots' parent is group-writable on the host, so a root must exist, resolve to
    a directory owned by this uid and carry no group/other bits; otherwise nothing below it is allowed."""
    rec = record(env, SHA_FIXTURE)
    put(env, rec)
    assert authz.waiver_root_private(env.root) == env.root.resolve()
    assert check(env, rec).code == "AUTH_OK_OWNER_WAIVER"
    for mode in (0o750, 0o705, 0o701, 0o770):  # loose mode: any group/other bit
        env.root.chmod(mode)
        assert authz.waiver_root_private(env.root) is None
        assert authz.waiver_base_allowed(env.auth) is False
        assert check(env, rec).code == "AUTH_WAIVER_BASE_NOT_ALLOWED"
    env.root.chmod(0o700)
    assert check(env, rec).code == "AUTH_OK_OWNER_WAIVER"
    real_getuid = os.getuid
    monkeypatch.setattr(authz.os, "getuid", lambda: real_getuid() + 1)  # wrong owner
    assert authz.waiver_root_private(env.root) is None and authz.waiver_base_allowed(env.auth) is False
    monkeypatch.setattr(authz.os, "getuid", real_getuid)
    missing = env.tmp / "absent-root"
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (missing, env.root))  # a missing root is skipped, not trusted
    assert authz.waiver_root_private(missing) is None and authz.waiver_base_allowed(env.auth) is True
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (missing,))
    assert authz.waiver_base_allowed(env.auth) is False
    plain = env.tmp / "plain-file"
    plain.write_text("x")
    plain.chmod(0o600)
    assert authz.waiver_root_private(plain) is None  # not a directory
    swapped = env.tmp / "swapped"
    swapped.symlink_to(env.root)  # a root that is a link is judged by its private target
    assert authz.waiver_root_private(swapped) == env.root.resolve()

# ------------------------------------------------------------------------------------------------------ T10
def test_t10_the_model_allowlist_depends_on_the_cpu_profile(env, monkeypatch):
    real = authz.CPU_PROFILE
    assert authz.cpu_profile_present() is True
    gpu = env.tmp / "gpu.yaml"
    raw = yaml.safe_load(real.read_bytes())
    gpu.write_text(yaml.safe_dump({**raw, "id": "gpu"}))
    cuda = env.tmp / "cuda.yaml"
    raw_cuda = yaml.safe_load(real.read_bytes())
    raw_cuda["managed_compute"]["workers"]["inspector"]["backend"] = "cuda"
    cuda.write_text(yaml.safe_dump(raw_cuda))
    link = env.tmp / "link.yaml"
    link.symlink_to(real)
    for candidate in (env.tmp / "missing.yaml", link, gpu, cuda):
        monkeypatch.setattr(authz, "CPU_PROFILE", candidate)
        for models in (["cpu", ORN, QW], ["cpu"]):
            rec = record(env, SHA_FIXTURE, scope={"order_ids": ["WO-W0-1"], "models": models})
            put(env, rec, waive=False)
            d = check(env, rec)
            assert (d.code, d.reason) == ("AUTH_WAIVER_SCOPE_INVALID", "models"), candidate
    monkeypatch.setattr(authz, "CPU_PROFILE", real)
    from forge_factory.lrtx import compute_profile, profile

    assert authz.WAIVABLE_ROLE_MODELS == set(compute_profile.REFERENCE_MODELS.values()) == \
        set(profile.role_models(profile.load("cpu")).values())
    rec = record(env, SHA_FIXTURE)
    put(env, rec)
    for alias in sorted(authz.WAIVABLE_ROLE_MODELS):
        assert check(env, rec, "recover_workorder", {**REQ, "model": alias}).code == UNSCOPED


# ------------------------------------------------------------------------------------------------------ T11
def test_t11_cli_round_trip(env, monkeypatch, capsys):
    pol, sha = policy_file(env, "WAIVED-EXP001-T1")
    monkeypatch.setenv("FORGE_AFO_POLICY", str(pol))
    rec = record(env, sha)
    path = put(env, rec, waive=False)
    (env.auth / rec["signature_ref"]).unlink()
    assert authz.main(["waive", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"waiver", "authorization_id", "basis", "record_sha256", "waiver_sha256"}
    assert out["basis"] == "OWNER_WAIVER" and out["authorization_id"] == "WAIVED-EXP001-T1"
    # Deviation from the W0 text (reported): `verify --action launch_workorder` carries no request, so row 13
    # (an order-bound action without order_id) refuses it. The order-less mode check and `recover_workorder` pass.
    assert authz.main(["verify", str(path), "--mode", "PILOT"]) == 0
    assert json.loads(capsys.readouterr().out)["code"] == "AUTH_OK_OWNER_WAIVER"
    assert authz.main(["verify", str(path), "--mode", "PILOT", "--action", "recover_workorder"]) == 0
    assert json.loads(capsys.readouterr().out)["code"] == "AUTH_OK_OWNER_WAIVER"
    assert authz.main(["verify", str(path), "--mode", "PILOT", "--action", "launch_workorder"]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == UNSCOPED
    owner = record(env, sha, "OWNER-T11", approver="owner", approval_evidence_ref="fixture:w0")
    owner_path = env.auth / "OWNER-T11.json"
    _write_record(owner_path, owner)
    assert authz.main(["waive", str(owner_path)]) == 1
    assert json.loads(capsys.readouterr().out)["refused"] == "WAIVE_APPROVER_NOT_WAIVER"
    assert not (env.auth / "OWNER-T11.sig").exists()


# ------------------------------------------------------------------------------------------------------ T12
def _last(kind):
    rows = [json.loads(x) for x in (Path(os.environ["FORGE_STATE_DIR"]) / "afo/decisions.jsonl").read_text()
            .splitlines()]
    return [r for r in rows if r["kind"] == kind][-1]


@pytest.fixture
def waived_eff(env):
    pol, sha = policy_file(env, "WAIVED-EXP001-T1")
    put(env, record(env, sha))
    eff = policy.load(pol)
    assert eff.mode == "PILOT", eff.issues
    return eff


def test_t12_policy_load_records_the_waiver_basis(env):
    pol, sha = policy_file(env, "WAIVED-EXP001-T1")
    rec = record(env, sha)
    put(env, rec)
    eff = policy.load(pol, log=True)
    assert (eff.mode, eff.authorization_id, eff.auth_code, eff.issues) == ("PILOT", "WAIVED-EXP001-T1",
                                                                          "AUTH_OK_OWNER_WAIVER", [])
    assert _last("policy_evaluation")["auth_code"] == "AUTH_OK_OWNER_WAIVER"
    _write_record(env.auth / "WAIVED-EXP001-T1.json", {**rec, "scope": {**rec["scope"], "order_ids": ["WO-W0-2"]}})
    eff = policy.load(pol)
    assert (eff.mode, eff.auth_code) == ("OBSERVE_ONLY", "AUTH_WAIVER_INVALID")
    assert eff.issues[0].startswith("MODE_PILOT_NOT_AUTHORIZED:AUTH_WAIVER_INVALID")
    spol, ssha = policy_file(env, "OWNER-T1", name="signed.yaml")
    signed(env, ssha)
    eff = policy.load(spol)
    assert (eff.mode, eff.auth_code) == ("PILOT", "AUTH_OK")


# ------------------------------------------------------------------------------------------------------ T13
@pytest.mark.parametrize("flag", policy.WAIVER_FALSE_FLAGS)
def test_t13_mode_only_gates_refuse_a_waived_pilot(env, flag):
    pol, sha = policy_file(env, "WAIVED-EXP001-T1", **{flag: True})
    put(env, record(env, sha))
    eff = policy.load(pol)
    assert (eff.mode, eff.authorization_id) == ("OBSERVE_ONLY", None)
    assert eff.issues == [f"MODE_PILOT_NOT_AUTHORIZED:OWNER_WAIVER_FORBIDS:{flag}"]
    spol, ssha = policy_file(env, "OWNER-T1", name="signed.yaml", **{flag: True})
    signed(env, ssha)
    assert policy.load(spol).mode == "PILOT"


def test_t13_all_flags_and_notification_adapters(env, waived_eff):
    pol, sha = policy_file(env, "WAIVED-EXP001-T13", name="all.yaml", **dict.fromkeys(policy.WAIVER_FALSE_FLAGS, True))
    put(env, record(env, sha, "WAIVED-EXP001-T13"))
    eff = policy.load(pol)
    assert eff.issues == ["MODE_PILOT_NOT_AUTHORIZED:OWNER_WAIVER_FORBIDS:" + ",".join(policy.WAIVER_FALSE_FLAGS)]
    assert policy.waiver_conflicts({**waived_eff.policy, "notifications": {**waived_eff.policy["notifications"],
                                                                          "slack": {}}}) == ["notifications.adapters"]
    raw = {**waived_eff.policy, "notifications": {**waived_eff.policy["notifications"], "slack": {}}}
    slack = env.tmp / "slack.yaml"
    slack.write_text(yaml.safe_dump(raw))
    assert policy.load(slack).mode == "DISABLED"
    from forge_factory.afo import local_agent, maintainer

    assert local_agent.enabled("afo-recovery-planner", waived_eff) is False
    assert local_agent.enabled("afo-factory-maintainer", waived_eff) is False
    assert maintainer.open_cases(None, waived_eff) == []
    assert local_agent.sweep_maintenance(None, waived_eff) == []
    stub = SimpleNamespace(proposal=lambda pid: {"status": "ELIGIBLE_FOR_OFFLINE_REVIEW"})
    with pytest.raises(maintainer.MaintainerDenied) as exc:
        maintainer.publish(stub, "p1", waived_eff)
    assert exc.value.code == "MAINTAINER_DISABLED_BY_POLICY"


# ------------------------------------------------------------------------------------------------------ T14
def test_t14_authority_decide_records_the_basis(env, waived_eff):
    from forge_factory.afo import authority

    d = authority.decide("launch_workorder", REQ, afo=waived_eff, cre=None, log=True)
    assert d == authority.Decision(True, "ALLOWED", "launch_workorder", "PILOT", None, "AUTH_OK_OWNER_WAIVER")
    last = _last("authority")
    assert (last["auth_code"], last["authorization_id"]) == ("AUTH_OK_OWNER_WAIVER", "WAIVED-EXP001-T1")
    assert authority.decide("launch_workorder", {**REQ, "order_id": "WO-OTHER"}, afo=waived_eff,
                            log=False).code == "AFO_AUTH_OUT_OF_SCOPE"
    assert authority.decide("service_restart", REQ, afo=waived_eff, log=False).code == "AFO_AUTH_ACTION_NOT_ALLOWED"
    spol, ssha = policy_file(env, "OWNER-T1", name="signed.yaml")
    signed(env, ssha)
    assert authority.decide("launch_workorder", REQ, afo=policy.load(spol), log=False).auth_code == "AUTH_OK"


# ------------------------------------------------------------------------------------------------------ T15
def test_t15_cli_approve(env, waived_eff):
    from forge_factory.afo import cli

    envelope = {"request_id": "WO-W0-1", "driver_class": "generic", "model_profile": "cpu",
                "authorization_ref": "WAIVED-EXP001-T1"}
    assert cli.approve(envelope, waived_eff) == (True, "AUTH_OK_OWNER_WAIVER")
    for model, code in (("local-rtx-v2", "AUTH_OUT_OF_SCOPE"), ("codex-claude", "AUTH_OUT_OF_SCOPE"),
                        (QW, UNSCOPED), (ORN, UNSCOPED)):
        assert cli.approve({**envelope, "model_profile": model}, waived_eff) == (False, code)


# ------------------------------------------------------------------------------------------------------ T16
def test_t16_line_grant_under_a_waiver(env):
    from forge_factory.afo import line_orders

    raw = yaml.safe_load((REPO_ROOT / "config/factory/line-policy.yaml").read_bytes())
    raw.update(mode="PILOT", authorization_ref="WAIVED-EXP001-T1")
    p = env.tmp / "line-policy.yaml"
    p.write_text(yaml.safe_dump(raw))
    lp = line_orders.load_policy(p)
    rec = record(env, lp.sha256)
    put(env, rec)
    g = line_orders.verify_grant(lp, now=env.now.timestamp(), base=env.auth)
    assert g.allow and g.code == g.view()["code"] == "AUTH_OK_OWNER_WAIVER"
    restart = {**REQ, "service_action": "line_stack_restart"}
    for action, request, code in (
            ("submit_workorder", REQ, "AUTH_OK_OWNER_WAIVER"),
            ("launch_workorder", restart, "AUTH_OK_OWNER_WAIVER"),
            ("recover_workorder", {}, "AUTH_OK_OWNER_WAIVER"),
            ("recover_workorder", {**REQ, "model": ORN}, UNSCOPED),
            ("launch_workorder", {**REQ, "model": QW}, UNSCOPED),
            ("recover_workorder", REQ, "AUTH_OK_OWNER_WAIVER"),
            ("launch_workorder", {**REQ, "model": "codex-claude"}, "AUTH_OUT_OF_SCOPE"),
            ("recover_workorder", {**REQ, "service_action": "line_orphan_sweep"}, "AUTH_OUT_OF_SCOPE"),
            ("recover_workorder", {"service_action": "line_run_worktree_cleanup"}, "AUTH_OUT_OF_SCOPE"),
            ("launch_workorder", {**REQ, "order_id": "WO-OTHER"}, "AUTH_OUT_OF_SCOPE"),
            ("launch_workorder", {"model": "cpu"}, UNSCOPED),
            ("launch_workorder", {k: v for k, v in restart.items() if k != "model"}, UNSCOPED),
            ("operate_service", REQ, "AUTH_ACTION_NOT_ALLOWED")):
        assert g.permit(action, request).code == code, (action, request)
    outside = env.tmp / "outside"
    outside.mkdir(mode=0o700)
    for name in (f"{rec['authorization_id']}.json", rec["signature_ref"]):
        shutil.copyfile(env.auth / name, outside / name)
    assert line_orders.verify_grant(lp, now=env.now.timestamp(), base=outside).code == "AUTH_WAIVER_BASE_NOT_ALLOWED"


# ------------------------------------------------------------------------------------------------------ T16b
@pytest.fixture
def line_env(tmp_path, monkeypatch):
    import test_line_conductor_m3 as m3

    e = _m3_env(m3, tmp_path, monkeypatch)  # the m3 `env` fixture's steps (a pytest fixture is not callable)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (e["tmp"],))
    return m3, e


def _m3_env(m3, tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FORGE_EVENTS_DIR", str(tmp_path / "events"))
    monkeypatch.delenv("FORGE_OPERATIONS_INTENT", raising=False)
    monkeypatch.delenv("FORGE_DURABLE_AUTONOMY", raising=False)
    (tmp_path / "state").mkdir()
    camp = tmp_path / "campaigns"
    camp.mkdir()
    m3._git(camp, "init", "-q")
    pol = yaml.safe_load((REPO_ROOT / "config/factory/line-policy.yaml").read_text())
    pol["authorization_ref"] = "AUTH-T"
    (tmp_path / "line-policy.yaml").write_text(yaml.safe_dump(pol))
    key = tmp_path / "owner_ed25519"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "owner", "-f", str(key)], check=True)
    signers = tmp_path / "allowed_signers"
    signers.write_text(f'jnsagai namespaces="{authz.NAMESPACE}" {(tmp_path / "owner_ed25519.pub").read_text()}')
    (tmp_path / "auth").mkdir()
    clock = m3.Clock()
    return {"tmp": tmp_path, "camp": camp, "key": key, "signers": signers, "clock": clock,
            "line": m3.FakeLine(tmp_path, clock)}


def waived_line_grant(m3, e, ref, orders):
    pol = yaml.safe_load((e["tmp"] / "line-policy.yaml").read_text())
    pol["authorization_ref"] = ref
    (e["tmp"] / "line-policy.yaml").write_text(yaml.safe_dump(pol))
    sha = m3.LO.load_policy(e["tmp"] / "line-policy.yaml").sha256
    now = e["clock"]()
    rec = {"schema_version": "1.0", "authorization_id": ref, "approver": W,
           "approval_evidence_ref": authz.OWNER_WAIVER["evidence_ref"],
           "issued_utc": datetime.fromtimestamp(now - 60, UTC).isoformat(),
           "expires_utc": datetime.fromtimestamp(now + 7 * 86400, UTC).isoformat(), "policy_sha256": sha,
           "mode": "PILOT", "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
           "scope": {"order_ids": sorted(set(orders))[:64], "models": ["cpu"], "service_actions": ["line_stack_restart"]},
           "signature_ref": ref + ".sig", "signed_runbook_ref": None}
    path = e["tmp"] / "auth" / f"{ref}.json"
    _write_record(path, rec)
    authz.waive(path)
    return rec


def _signed_line_policy(e):
    pol = yaml.safe_load((e["tmp"] / "line-policy.yaml").read_text())
    pol["authorization_ref"] = "AUTH-T"
    (e["tmp"] / "line-policy.yaml").write_text(yaml.safe_dump(pol))


def _placement_tail(m3):
    path = m3.LO.supervisor_dir() / "placement.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.is_file() else []


def test_t16b_a_escalated_plan_is_not_sent_under_a_waiver(line_env):
    m3, e = line_env
    m3.write_campaign(e, [m3.lineage("crc-ll", "CRCL", "20261103-L30", priority=60)])
    m3.grant(e)
    pl = m3.placer(e)
    sw2 = [f"WO-F014-SWE2-CRCL-20261103-L30{s}" for s in ("", "B", "C", "D")]
    outs = m3.drive(e, pl, {w: m3.X for w in sw2}, cycles=8,
                    until=lambda out: m3.lin(out, "crc-ll")["state"] == "ESCALATED")
    assert m3.lin(outs[-1], "crc-ll")["state"] == "ESCALATED"
    escalations = m3.LO.supervisor_dir() / "escalations.jsonl"
    escalations.unlink()
    e["line"].gh_calls.clear()
    waived_line_grant(m3, e, "WAIVED-LINE-T16", [x["wo"] for x in e["line"].launched])
    out = pl.cycle()
    assert out["authorization"]["code"] == "AUTH_OK_OWNER_WAIVER"
    assert e["line"].gh_calls == []
    esc = [a for a in out["actions"] if a.get("action") == "ESCALATE"]
    assert esc and esc[0]["lineage"].endswith("crc-ll") and esc[0]["status"] == "DRY_RUN"
    assert not escalations.exists()
    assert any(r.get("action") == "ESCALATE" and r.get("status") == "DRY_RUN" for r in _placement_tail(m3)[-5:])


def test_t16b_b_c_low_disk_is_not_sent_and_a_later_signed_grant_raises_it(line_env):
    m3, e = line_env
    m3.write_campaign(e, [m3.lineage("crc-ll", "CRCL", "20261103-L30")])
    m3.grant(e)  # the signed record AUTH-T exists for (c); the policy is switched to the waiver first
    waived_line_grant(m3, e, "WAIVED-LINE-T16B", ["WO-F014-SWE1-CRCL-20261103-L30"])
    e["line"].free = 20 * m3.GB
    pl = m3.placer(e)
    escalations = m3.LO.supervisor_dir() / "escalations.jsonl"
    for _ in range(2):
        out = pl.cycle()
        assert out["authorization"]["code"] == "AUTH_OK_OWNER_WAIVER"
        assert {"action": "ESCALATE", "reason": "DISK_BELOW_GUARD", "status": "DRY_RUN"}.items() <= \
            next(a for a in out["actions"] if a.get("reason") == "DISK_BELOW_GUARD").items()
        e["clock"].tick()
    assert e["line"].gh_calls == [] and not escalations.exists()
    _signed_line_policy(e)
    m3.grant(e)
    out = pl.cycle()
    assert out["authorization"]["code"] == "AUTH_OK"
    calls = [c for c in e["line"].gh_calls if "disk below" in c[c.index("--title") + 1]]
    assert len(calls) == 1 and len(e["line"].gh_calls) == 1
    assert [json.loads(x)["status"] for x in escalations.read_text().splitlines()] == ["CREATED"]


# ------------------------------------------------------------------------------------------------------ T17
def test_t17_readiness_never_counts_a_waiver_as_signed(env, monkeypatch):
    from forge_factory.afo import readiness

    tasks = {f"AFO-T{i:03d}": {"status": "PASS"} for i in range(1, 76)}
    tasks |= {"AFO-T015": {"status": "BLOCKED"}, "AFO-T034": {"status": "BLOCKED"}, "AFO-T066": {"status": "NOT_RUN"}}
    pol, sha = policy_file(env, "WAIVED-EXP001-T1")
    put(env, record(env, sha))
    monkeypatch.setenv("FORGE_AFO_POLICY", str(pol))
    assert policy.load().mode == "PILOT"
    missing = readiness.assess({"tasks": tasks}, soaks=[])["levels"]["PILOT_ELIGIBLE"]["missing"]
    assert "signed PILOT authorization valid" in missing
    spol, ssha = policy_file(env, "OWNER-T1", name="signed.yaml")
    signed(env, ssha)
    monkeypatch.setenv("FORGE_AFO_POLICY", str(spol))
    missing = readiness.assess({"tasks": tasks}, soaks=[])["levels"]["PILOT_ELIGIBLE"]["missing"]
    assert "signed PILOT authorization valid" not in missing
    from forge_factory.onboarding import approval

    assert approval.OWNER_WAIVER["decided_by"] == "OWNER_WAIVER_2026-11-11"


# ------------------------------------------------------------------------------------------------------ T18
def test_t18_owner_profile_bootstrap_refuses_waived_decisions(env, waived_eff):
    from forge_factory.afo import owner_profile_bootstrap as bootstrap
    from forge_factory.afo.durable import Refused

    request = {"order_id": "WO-W0-1", "driver_class": "generic", "model": "cpu",
               "service_action": "line_stack_restart"}
    with pytest.raises(Refused) as exc:
        bootstrap._launch_decision_allowed(request, waived_eff)
    assert exc.value.code == "OWNER_BOOTSTRAP_BCD_OWNER_WAIVER_REFUSED"
    with pytest.raises(Refused) as exc:
        bootstrap._launch_decision_allowed({**request, "model": "local-rtx-v2-omniverse2-ornith-q38-mtp3"}, waived_eff)
    assert exc.value.code == "OWNER_BOOTSTRAP_BCD_SERVICE_ACTION_REFUSED"
    spol, ssha = policy_file(env, "OWNER-T1", name="signed.yaml")
    signed(env, ssha)
    assert bootstrap._launch_decision_allowed(request, policy.load(spol)) is None
