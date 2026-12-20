"""EXP-001 section 6 after W0 revision 4: the replay's per-send authority check (policy.load, PILOT and
AUTH_OK_OWNER_WAIVER, authz.verify of `cpu_request_replay`, the sealed runbook digest), every refusal happening
before any send, the per-send recheck stopping on revocation, and the deterministic dry run under a real waived
grant. Model-free."""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from forge_factory.afo import authz, policy
from forge_factory.afo import exp001_replay as X
from forge_factory.common import canonical_json

W = authz.OWNER_WAIVER["id"]
ORN, QW = sorted(authz.WAIVABLE_ROLE_MODELS)
SEALED = {"schema": X.SAMPLE_SCHEMA, "dry_run": True, "fixture": "authority"}  # B6: fixture seals are dry runs
MANIFEST_SHA = hashlib.sha256(X.canonical(SEALED)).hexdigest()


@pytest.fixture
def root(tmp_path, monkeypatch):
    root = tmp_path / "exp001-replay"
    base = root / "state/afo/authorizations"
    base.mkdir(parents=True, mode=0o700)
    for folder in (root, root / "state", root / "state/afo", base):
        folder.chmod(0o700)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (tmp_path,))
    monkeypatch.setattr(authz, "REVOKED", base / "revoked.txt")
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "logs"))
    assert X.seal(root, SEALED) == MANIFEST_SHA  # section 6 step 4 reads the sealed manifest on disk
    return root


def write_policy(root, **flags):
    raw = yaml.safe_load(policy.POLICY_PATH.read_bytes())
    raw.update(mode="PILOT", authorization_ref=X.GRANT_ID)
    for dotted in policy.WAIVER_FALSE_FLAGS:
        section, key = dotted.split(".")
        raw.setdefault(section, {})[key] = False
    for dotted, value in flags.items():
        section, key = dotted.split(".")
        raw[section][key] = value
    path = root / "state/afo/afo-policy.yaml"
    path.write_text(yaml.safe_dump(raw))
    return policy.load(path, auth_base=root / "state/afo/authorizations").sha256


def grant(root, manifest_sha=MANIFEST_SHA, *, now=None, **over):
    now = now or datetime.now(UTC).replace(microsecond=0)
    sha = write_policy(root)
    record = {"schema_version": "1.0", "authorization_id": X.GRANT_ID, "approver": W,
              "approval_evidence_ref": authz.OWNER_WAIVER["evidence_ref"],
              "issued_utc": (now - timedelta(minutes=5)).isoformat(), "expires_utc": (now + timedelta(days=7)).isoformat(),
              "policy_sha256": sha, "mode": "PILOT", "allowed_actions": [X.ACTION],
              "scope": {"order_ids": [X.REPLAY_ID], "models": ["cpu"], "service_actions": []},
              "signature_ref": X.GRANT_ID + ".sig", "signed_runbook_ref": "sha256:" + manifest_sha, **over}
    path = root / "state/afo/authorizations" / f"{X.GRANT_ID}.json"
    if path.exists():
        path.chmod(0o600)
    sig = path.with_name(X.GRANT_ID + ".sig")
    if sig.exists():
        sig.chmod(0o600)
        sig.unlink()
    path.write_bytes(canonical_json(record))
    path.chmod(0o600)
    authz.waive(path)
    return record


def test_the_waived_replay_record_authorizes_the_replay(root):
    grant(root)
    assert X.authority_check(root, MANIFEST_SHA) == {
        "policy_sha256": write_policy(root), "authorization_id": X.GRANT_ID, "code": "AUTH_OK_OWNER_WAIVER",
        "manifest_sha256": MANIFEST_SHA}


def test_the_replay_request_rules_of_w0_rev4(root):
    record = grant(root)
    sha = record["policy_sha256"]
    base = root / "state/afo/authorizations"

    def verify(action=X.ACTION, request=None):
        return authz.verify(record, policy_sha256=sha, mode="PILOT", action=action, request=request, base=base)

    assert verify(request=dict(X.REQUEST)).code == "AUTH_OK_OWNER_WAIVER"
    assert verify(request={"model": "cpu"}).code == "AUTH_WAIVER_REQUEST_UNSCOPED"
    for alias in (ORN, QW):
        d = verify(request={**X.REQUEST, "model": alias})
        assert (d.code, d.reason) in {("AUTH_WAIVER_REQUEST_UNSCOPED", f"model={alias}"),
                                      ("AUTH_OUT_OF_SCOPE", d.reason)}
        assert not d.allow
    assert verify(action="submit_workorder", request=dict(X.REQUEST)).code == "AUTH_ACTION_NOT_ALLOWED"


def _refused(root, now=None):
    with pytest.raises(X.StageStop) as exc:
        X.authority_check(root, MANIFEST_SHA, now=now)
    return exc.value.code


def test_each_authority_failure_stops_before_any_send(root, monkeypatch):
    now = datetime.now(UTC).replace(microsecond=0)
    grant(root, scope={"order_ids": ["EXP-001-REPLAY-2"], "models": ["cpu"], "service_actions": []})
    assert _refused(root) == "AUTHORITY_UNAVAILABLE"  # another replay id
    grant(root, allowed_actions=["submit_workorder"], scope={"order_ids": [X.REPLAY_ID], "models": ["cpu"],
                                                             "service_actions": []})
    assert _refused(root) == "AUTHORITY_UNAVAILABLE"  # another action only
    grant(root, manifest_sha="d" * 64)
    assert _refused(root) == "AUTHORITY_RUNBOOK_MISMATCH"
    grant(root)
    assert _refused(root, now=now + timedelta(days=8)) == "AUTHORITY_UNAVAILABLE"  # expired
    write_policy(root, **{"engineering.enable_recovery_planner": True})
    assert _refused(root) == "AUTHORITY_UNAVAILABLE"  # a WAIVER_FALSE_FLAGS flag on (and the policy digest changed)
    grant(root)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", ())
    assert _refused(root) == "AUTHORITY_UNAVAILABLE"  # base outside the roots
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (root.parent,))
    (root / "state/afo/authorizations/revoked.txt").write_text(X.GRANT_ID + "\n")
    assert _refused(root) == "AUTHORITY_UNAVAILABLE"  # revoked


def test_dry_run_under_a_real_waived_grant_and_the_per_send_recheck(root, monkeypatch):
    """The deterministic qualification: one synthetic capture end to end; then a revocation before the second
    arm's send stops the stage with an authority refusal and no reservation."""
    (root / "sample/manifest.json").unlink()  # the dry run seals its own manifest here
    out = asyncio.run(X.dry_run(root, authority=lambda: None))
    manifest_sha = out["manifest_sha256"]
    assert set(out["outcomes"]) == {"control", "variant"}
    assert all(value["state"] == "QUIESCENT" for value in out["outcomes"].values())
    assert out["finished"] == [True, True]
    assert out["calls"] == ["require_current", "measure", "measure", "verify_current", "check_measurement",
                            "verify_current", "post"] * 2
    assert out["totals"]["control"]["sent_measured"] == 1 and out["totals"]["variant"]["output_tokens"] == 7
    manifest, sealed = X.read_seal(root, manifest_sha)
    assert sealed == hashlib.sha256((root / "sample/manifest.json").read_bytes()).hexdigest()
    item = next(iter(manifest["items"]))
    for arm in ("control", "variant"):
        quiet = json.loads((root / f"ledger/{item}/{arm}/author-1.QUIESCENT.json").read_bytes())
        assert quiet["body_sha256"] == manifest["items"][item][arm]["transformed_sha256"]
        assert quiet["stripped"] is True and (root / f"replies/{item}/{arm}/author-1.txt").read_bytes() == b'{"items": []}'

    # A second, independent root under a real grant: the first send passes authority, then the grant is revoked.
    other = root.parent / "second"
    (other / "state/afo/authorizations").mkdir(parents=True, mode=0o700)
    for folder in (other, other / "state", other / "state/afo"):
        folder.chmod(0o700)
    grant(other, manifest_sha=manifest_sha)
    (other / "sample").mkdir(mode=0o700)
    (other / "sample/manifest.json").write_bytes((root / "sample/manifest.json").read_bytes())
    (other / "sample/manifest.json").chmod(0o400)
    calls = []

    def authority():
        calls.append("authority")
        X.authority_check(other, manifest_sha)
        (other / "state/afo/authorizations/revoked.txt").write_text(X.GRANT_ID + "\n")

    monkeypatch.setattr(X, "seal", lambda root_, manifest: manifest_sha)
    with pytest.raises(X.StageStop) as exc:
        asyncio.run(X.dry_run(other, authority=authority))
    assert exc.value.code == "AUTHORITY_UNAVAILABLE" and calls == ["authority", "authority"]
    ledger = other / "ledger"
    states = sorted(path.name.split(".")[1] for path in ledger.rglob("*.json"))
    assert states == ["QUIESCENT", "REFUSED", "RESERVED", "SENT"]
    refusal = json.loads(next(ledger.rglob("*.REFUSED.json")).read_bytes())
    assert refusal["n"] is None and refusal["refusal_code"] == "AUTHORITY_UNAVAILABLE" and refusal["reserved"] is False

def test_cross_mode_sample_with_matching_grant_is_refused(root):
    grant(root)
    X.immutable_json(root / "run/retrospective-registration.json", {"mode": "RETROSPECTIVE"})
    assert _refused(root) == "AUTHORITY_RUNBOOK_MISMATCH"
