"""AFO-T006 (AFO-FR-003, AT-063/AT-064) - signed owner authorization for PILOT/ACTIVE.

An authorization is a JSON record (contracts/authorization.schema.json) plus a detached OpenSSH signature
(`ssh-keygen -Y sign -n forge-afo-authorization`) made by the owner with their own key; the factory holds only the
public key in an allowed-signers file. A record grants nothing unless ALL of these hold:
  schema valid; signature valid for the approver principal; issued <= now < expires; not revoked (revoked_utc or the
  revocation list); bound to the exact active AFO policy sha256; the requested mode; the action listed; the scope
  (order ids, driver classes, models, service actions) covering the request when the record restricts it.
The signed message is the canonical JSON of the record without `signature_ref` and `revoked_utc` (a revocation can
be added later without re-signing). An agent never holds the owner's private key: `sign` is an owner CLI.

ADR-DA-028: a record whose approver is `OWNER_WAIVER_2026-12-19` stands for the owner's recorded signature waiver, not
a signature. It is read only from the ADR-DA-028 roots or a private staged copy, and accepted only for PILOT, exact
order scope, the EXP-001 actions (work-order actions, the het preflight and the CPU request replay), the CPU model
allowlist, the EXP-001 runbooks and at most 14 days, with `<id>.sig` holding the waiver body bound to this record. It
decides `AUTH_OK_OWNER_WAIVER`. `sign` stays owner-only; `waive` is agent-runnable and writes no signature.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..common import REPO_ROOT, canonical_json

NAMESPACE = "forge-afo-authorization"
AUTH_DIR = Path(os.environ.get("FORGE_AFO_AUTH_DIR") or REPO_ROOT / "config/factory/afo-authorizations")
ALLOWED_SIGNERS = Path(os.environ.get("FORGE_AFO_ALLOWED_SIGNERS") or REPO_ROOT / "config/factory/afo-allowed-signers")
REVOKED = AUTH_DIR / "revoked.txt"
SCHEMA = REPO_ROOT / "specs/005-autonomous-factory-operations/contracts/authorization.schema.json"
UNSIGNED_FIELDS = ("signature_ref", "revoked_utc")
# ADR-DA-028. Owner 2026-12-19 ~09:55Z (verbatim, confirmed against the owner's own message): "Forget about signatures,
# I never requested that, move on from now on without it". Nobody signs for the owner: a waived record decides
# AUTH_OK_OWNER_WAIVER, never AUTH_OK, and is never presented as signed.
OWNER_WAIVER = {
    "id": "OWNER_WAIVER_2026-12-19",
    "since": "2026-12-19",
    "quote": "Forget about signatures, I never requested that, move on from now on without it",
    "evidence_ref": "docs/adr/ADR-DA-028-owner-signature-waiver.md",
}
WAIVER_OK = "AUTH_OK_OWNER_WAIVER"
WAIVER_SCHEMA = "forge-c/afo-owner-waiver/1"
WAIVER_PREFIX = "WAIVED-"
WAIVER_ID_MAX = 124  # "<id>.sig" stays inside the 128-character file NAME of the native receipts
WAIVER_LIMIT = 4096
WAIVER_MAX_DAYS = 14
WAIVER_MAX_ORDERS = 64
# W0 rev 4 (EXP-001 contract rev 3, section 6): cpu_request_replay is the EXP-001 request-replay driver's per-send
# check; it creates no order, and its order_id is the replay id.
WAIVABLE_ACTIONS = frozenset({"submit_workorder", "launch_workorder", "recover_workorder", "het_preflight_check",
                              "cpu_request_replay"})
ORDER_BOUND_ACTIONS = frozenset({"submit_workorder", "launch_workorder", "het_preflight_check", "cpu_request_replay"})
WAIVABLE_SERVICE_ACTIONS = frozenset({"line_stack_restart"})
# The CPU role-model aliases of config/factory/profiles/cpu.yaml (lrtx/compute_profile.py REFERENCE_MODELS; a test
# pins the equality). An allowlist: every other model string is refused under a waiver.
WAIVABLE_ROLE_MODELS = frozenset({"hf.co/ornith-ai/Ornith-1.5-35B-A3B-GGUF:Q8_0", "qwen3.8:27b-q8_0"})
WAIVABLE_MODELS = frozenset({"cpu"}) | WAIVABLE_ROLE_MODELS
CPU_PROFILE = REPO_ROOT / "config/factory/profiles/cpu.yaml"
WAIVABLE_RUNBOOK = re.compile(
    r"(?:line-recovery-014|sha256|qualification-product-014|het-preflight|private-fabro):[0-9a-f]{64}")
# Positive base rule: a waived record is read only below these roots, or from a private staged copy.
WAIVER_ROOTS = (Path("/mnt/data/forge-c-cpu-qualification"), Path("/mnt/data/forge-c-egm-qualification-20261218"))
WAIVER_STAGE_PREFIXES = ("forge-private-launch-verification-", "forge-private-worker-history-",
                         "forge-preflight-authority-")


class WaiverRefused(ValueError):
    def __init__(self, code: str, reason: str = ""):
        super().__init__(code, reason)
        self.code, self.reason = code, reason


@dataclass(frozen=True)
class AuthDecision:
    allow: bool
    code: str
    reason: str = ""
    authorization_id: str | None = None


def message(auth: dict) -> bytes:
    return canonical_json({k: v for k, v in auth.items() if k not in UNSIGNED_FIELDS})


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def schema_errors(auth: dict) -> list[str]:
    import jsonschema

    v = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text()), format_checker=jsonschema.FormatChecker())
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}"[:160] for e in v.iter_errors(auth)]


def signature_valid(auth: dict, sig: Path, allowed_signers: Path) -> bool:
    if not sig.is_file() or not allowed_signers.is_file():
        return False
    r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed_signers), "-I", str(auth["approver"]),
                        "-n", NAMESPACE, "-s", str(sig)], input=message(auth), capture_output=True, timeout=30)
    return r.returncode == 0


def is_waived(auth) -> bool:
    return isinstance(auth, dict) and auth.get("approver") == OWNER_WAIVER["id"]


def waiver_body(auth: dict) -> bytes:
    return canonical_json({"schema": WAIVER_SCHEMA, "waiver": OWNER_WAIVER["id"], "quote": OWNER_WAIVER["quote"],
                           "authorization_id": auth["authorization_id"],
                           "record_sha256": hashlib.sha256(message(auth)).hexdigest()})


def cpu_profile_present() -> bool:
    """The waiver's model allowlist depends on the CPU profile of this tree; absent or changed -> no model is waivable."""
    import yaml

    try:
        info = os.lstat(CPU_PROFILE)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            return False
        prof = yaml.safe_load(CPU_PROFILE.read_bytes())
        workers = prof["managed_compute"]["workers"]
        return (prof["id"] == "cpu" and set(workers) == {"author", "inspector"}
                and all(worker["backend"] == "cpu" for worker in workers.values()))
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        return False


def waiver_root_private(root) -> Path | None:
    """A waiver root counts only while it exists and resolves to a directory owned by this uid with no group or other
    permission bits (W0 rev 3.1: the parent `/mnt/data` is group-writable, so another account could create or swap
    in a root of its own). Returns the resolved root, or None."""
    try:
        real = Path(root).resolve(strict=True)
        info = os.stat(real)
    except (OSError, RuntimeError, ValueError):
        return None
    if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
        return real
    return None


def waiver_base_allowed(base) -> bool:
    """ADR-DA-028 positive rule: below a private WAIVER_ROOTS entry, or a private staged copy directly in the temp
    dir; the base is resolved first, so a symlink that escapes is judged by its target. Never inside the checkout's
    config/."""
    try:
        real = Path(base).resolve(strict=True)
        if real.is_relative_to((REPO_ROOT / "config").resolve()):
            return False
        roots = [root for root in map(waiver_root_private, WAIVER_ROOTS) if root is not None]
        if any(real.is_relative_to(root) for root in roots):
            return True
        info = os.stat(real)
        return (real.parent == Path(tempfile.gettempdir()).resolve() and real.name.startswith(WAIVER_STAGE_PREFIXES)
                and stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    except (OSError, RuntimeError, ValueError):
        return False


def _window_ok(auth: dict) -> bool:
    try:
        start, end = _ts(auth["issued_utc"]), _ts(auth["expires_utc"])
        return (start.tzinfo is not None and end.tzinfo is not None
                and timedelta(0) < end - start <= timedelta(days=WAIVER_MAX_DAYS))
    except (TypeError, ValueError):
        return False


def waiver_errors(auth: dict) -> list[str]:
    """The record-level limits a waived record must meet, as the names of the failed rules, in this order."""
    scope, aid, runbook = auth.get("scope") or {}, str(auth["authorization_id"]), auth.get("signed_runbook_ref")
    rules = (
        ("authorization_id", aid.startswith(WAIVER_PREFIX) and len(aid) <= WAIVER_ID_MAX),
        ("approval_evidence_ref", auth["approval_evidence_ref"] == OWNER_WAIVER["evidence_ref"]),
        ("signature_ref", auth["signature_ref"] == f"{aid}.sig"),
        ("mode", auth["mode"] == "PILOT"),
        ("window", _window_ok(auth)),
        ("allowed_actions", bool(auth["allowed_actions"]) and set(auth["allowed_actions"]) <= WAIVABLE_ACTIONS),
        ("order_ids", 1 <= len(scope.get("order_ids") or ()) <= WAIVER_MAX_ORDERS),
        ("service_actions", set(scope.get("service_actions") or ()) <= WAIVABLE_SERVICE_ACTIONS),
        ("models", bool(scope.get("models")) and set(scope["models"]) <= WAIVABLE_MODELS and cpu_profile_present()),
        ("maintenance_window_ref", "maintenance_window_ref" not in scope),
        ("signed_runbook_ref", runbook is None or WAIVABLE_RUNBOOK.fullmatch(str(runbook)) is not None),
    )
    return [name for name, ok in rules if not ok]


def _waiver_matches(auth: dict, base: Path) -> bool:
    """<base>/<signature_ref> is a regular file holding exactly waiver_body(auth); never blocks, never raises."""
    fd = None
    try:
        fd = os.open(Path(base) / auth["signature_ref"],
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > WAIVER_LIMIT:
            return False
        raw = b""
        while len(raw) <= WAIVER_LIMIT and (chunk := os.read(fd, WAIVER_LIMIT + 1 - len(raw))):
            raw += chunk
    except OSError:
        return False
    finally:
        if fd is not None:
            os.close(fd)
    return raw == waiver_body(auth)


def revoked_ids(path: Path | None = None) -> set[str]:
    """Revocation list: one authorization id per line, next to the records (<base>/revoked.txt)."""
    path = path or REVOKED
    if not path.is_file():
        return set()
    return {ln.split("#", 1)[0].strip() for ln in path.read_text().splitlines() if ln.split("#", 1)[0].strip()}


def verify(auth: dict, *, policy_sha256: str, mode: str, action: str | None = None, request: dict | None = None,
           now: datetime | None = None, base: Path | None = None, allowed_signers: Path | None = None,
           revoked: set[str] | None = None) -> AuthDecision:
    base, allowed_signers = base or AUTH_DIR, allowed_signers or ALLOWED_SIGNERS  # resolved at call time
    aid = auth.get("authorization_id") if isinstance(auth, dict) else None
    errs = schema_errors(auth) if isinstance(auth, dict) else ["<root>: not an object"]
    if errs:
        return AuthDecision(False, "AUTH_SCHEMA_INVALID", errs[0], aid)
    now = now or datetime.now(UTC)
    waived = is_waived(auth)
    if waived:
        if not waiver_base_allowed(base):
            return AuthDecision(False, "AUTH_WAIVER_BASE_NOT_ALLOWED", "base outside the ADR-DA-028 roots", aid)
        failed = waiver_errors(auth)
        if failed:
            return AuthDecision(False, "AUTH_WAIVER_SCOPE_INVALID", ",".join(failed), aid)
        if not _waiver_matches(auth, base):
            return AuthDecision(False, "AUTH_WAIVER_INVALID", f"no {WAIVER_SCHEMA} body bound to this record", aid)
    elif str(aid).startswith(WAIVER_PREFIX):
        return AuthDecision(False, "AUTH_WAIVER_ID_RESERVED", "WAIVED- ids are for waived records only", aid)
    elif not signature_valid(auth, (base / auth["signature_ref"]).resolve(), allowed_signers):
        return AuthDecision(False, "AUTH_SIGNATURE_INVALID", f"no valid {NAMESPACE} signature by {auth['approver']}", aid)
    if auth.get("revoked_utc") or aid in (revoked if revoked is not None else revoked_ids(base / "revoked.txt")):
        return AuthDecision(False, "AUTH_REVOKED", str(auth.get("revoked_utc") or "revocation list"), aid)
    if not _ts(auth["issued_utc"]) <= now < _ts(auth["expires_utc"]):
        return AuthDecision(False, "AUTH_NOT_CURRENT", f"valid {auth['issued_utc']} .. {auth['expires_utc']}", aid)
    if auth["policy_sha256"] != policy_sha256:
        return AuthDecision(False, "AUTH_POLICY_MISMATCH", "authorization is bound to another AFO policy", aid)
    if auth["mode"] != mode:
        return AuthDecision(False, "AUTH_MODE_MISMATCH", f"authorizes {auth['mode']}, requested {mode}", aid)
    if action is not None and action not in auth["allowed_actions"]:
        return AuthDecision(False, "AUTH_ACTION_NOT_ALLOWED", action, aid)
    scope, req = auth.get("scope") or {}, request or {}
    for key, field in (("order_ids", "order_id"), ("driver_classes", "driver_class"), ("models", "model"),
                       ("service_actions", "service_action")):
        if scope.get(key) and field in req and req[field] not in scope[key]:
            return AuthDecision(False, "AUTH_OUT_OF_SCOPE", f"{field}={req[field]}", aid)
    if waived:
        if action in ORDER_BOUND_ACTIONS and not req.get("order_id"):
            return AuthDecision(False, "AUTH_WAIVER_REQUEST_UNSCOPED", f"{action} without order_id", aid)
        if "service_action" in req and (req["service_action"] not in (scope.get("service_actions") or ())
                                        or not req.get("order_id") or not req.get("model")):
            return AuthDecision(False, "AUTH_WAIVER_REQUEST_UNSCOPED", f"service_action={req['service_action']}"[:160], aid)
        if "model" in req and req["model"] != "cpu":
            return AuthDecision(False, "AUTH_WAIVER_REQUEST_UNSCOPED", f"model={req['model']}"[:160], aid)
        return AuthDecision(True, WAIVER_OK, OWNER_WAIVER["id"], aid)
    return AuthDecision(True, "AUTH_OK", "", aid)


def find(mode: str, policy_sha256: str, base: Path | None = None, ref: str | None = None, **kw) -> AuthDecision:
    """Verify the authorization record the policy names (`ref`, required for PILOT/ACTIVE by the policy schema);
    the decision carries the exact reason a record does not authorize."""
    base = base or AUTH_DIR
    if not ref:
        return AuthDecision(False, "AUTH_NOT_REFERENCED", "the policy names no authorization_ref")
    p = base / f"{ref}.json"
    if not p.is_file():
        return AuthDecision(False, "AUTH_RECORD_MISSING", p.name, ref)
    try:
        auth = json.loads(p.read_text())
    except ValueError:
        return AuthDecision(False, "AUTH_NOT_JSON", p.name, ref)
    if auth.get("authorization_id") != ref:
        return AuthDecision(False, "AUTH_ID_MISMATCH", f"{p.name} holds {auth.get('authorization_id')}", ref)
    return verify(auth, policy_sha256=policy_sha256, mode=mode, base=base, **kw)


def sign(auth_path: Path, key: Path) -> Path:
    """Owner CLI: write <auth>.sig with the owner's own private key (never run by an agent)."""
    auth = json.loads(auth_path.read_text())
    with tempfile.TemporaryDirectory() as td:
        m = Path(td) / "msg"
        m.write_bytes(message(auth))
        subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", NAMESPACE, str(m)], check=True,
                       capture_output=True)
        out = auth_path.with_suffix(".sig")
        out.write_bytes((Path(td) / "msg.sig").read_bytes())
    return out


def waive(auth_path: Path) -> dict:
    """Agent CLI (ADR-DA-028): publish <id>.sig as the owner's recorded waiver for a record inside the waiver limits.
    Writes no signature and reads no key; refuses what verify would refuse on the record alone. Returns the waiver
    path, the record id, the record digest and the waiver-body digest."""
    from .durable import Refused, immutable_bytes

    auth_path = Path(auth_path)
    try:
        auth = json.loads(auth_path.read_text())
    except (OSError, ValueError) as exc:
        raise WaiverRefused("WAIVE_RECORD_UNREADABLE", type(exc).__name__) from None
    errors = schema_errors(auth) if isinstance(auth, dict) else ["<root>: not an object"]
    if errors:
        raise WaiverRefused("AUTH_SCHEMA_INVALID", errors[0])
    if not is_waived(auth):
        raise WaiverRefused("WAIVE_APPROVER_NOT_WAIVER", str(auth["approver"])[:80])
    if auth_path.name != f"{auth['authorization_id']}.json":
        raise WaiverRefused("WAIVE_RECORD_NAME", auth_path.name)
    if not waiver_base_allowed(auth_path.parent):
        raise WaiverRefused("AUTH_WAIVER_BASE_NOT_ALLOWED", str(auth_path.parent)[:160])
    failed = waiver_errors(auth)
    if failed:
        raise WaiverRefused("AUTH_WAIVER_SCOPE_INVALID", ",".join(failed))
    out, body = auth_path.parent / auth["signature_ref"], waiver_body(auth)
    result = {"waiver": str(out), "authorization_id": auth["authorization_id"],
              "record_sha256": hashlib.sha256(message(auth)).hexdigest(), "waiver_sha256": hashlib.sha256(body).hexdigest()}
    if os.path.lexists(out):
        if _waiver_matches(auth, auth_path.parent):
            return result  # replay: the same body is already there
        raise WaiverRefused("WAIVE_TARGET_EXISTS", out.name)
    try:
        immutable_bytes(out, body)  # temp + fsync + link: never a partial or overwritten body
    except Refused:
        raise WaiverRefused("WAIVE_TARGET_EXISTS", out.name) from None
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge_factory.afo.authz")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sign", help="owner only: sign an authorization record with your own SSH key")
    s.add_argument("auth", type=Path)
    s.add_argument("--key", type=Path, required=True)
    w = sub.add_parser("waive", help="agent-runnable: record the owner's signature waiver (ADR-DA-028) for an EXP-001 record")
    w.add_argument("auth", type=Path)
    v = sub.add_parser("verify")
    v.add_argument("auth", type=Path)
    v.add_argument("--mode", required=True)
    v.add_argument("--action")
    a = ap.parse_args(argv)
    if a.cmd == "sign":
        print(sign(a.auth, a.key))
        return 0
    if a.cmd == "waive":
        try:
            result = waive(a.auth)
        except WaiverRefused as exc:
            print(json.dumps({"refused": exc.code, "reason": exc.reason}))
            return 1
        print(json.dumps({**result, "basis": "OWNER_WAIVER"}))  # waive's own digests; the record is not re-read
        return 0
    from .policy import load

    d = verify(json.loads(a.auth.read_text()), policy_sha256=load().sha256 or "", mode=a.mode, action=a.action,
               base=a.auth.parent)
    print(json.dumps(d.__dict__))
    return 0 if d.allow else 1


if __name__ == "__main__":
    sys.exit(main())
