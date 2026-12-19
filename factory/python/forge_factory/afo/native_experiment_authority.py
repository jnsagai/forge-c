"""C2a.5a: seal the exact signed authority verified at native binding (native-experiment-accounting.md, rev 3).

At use, bind_native verifies the AFO and Line policies and grants G1-G4 against mutable live config at the
current time. This module copies those exact bytes once, re-verifies the private copies alone at the captured
instant, and publishes them with an immutable receipt, so that a later read-only observer can verify the
historical authority without live config. It grants no authority and contacts no service.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import stat
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import yaml

from . import native_experiment_manifest
from .durable import Refused, digest, strict_json

SCHEMA = "forge-c/native-experiment-authority/1"
NAME = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
RESERVED = ("policy.yaml", "allowed-signers", "revoked.txt")
MAX_BYTES = native_experiment_manifest.MAX_BYTES
CHANGED = "NATIVE_EXPERIMENT_AUTHORITY_CHANGED"
UNSEALED = "NATIVE_EXPERIMENT_AUTHORITY_UNSEALED"
ACTION = "recover_workorder"
_GRANT_ACTIONS = {"submit_workorder", "launch_workorder", "recover_workorder"}


def _fail(detail: str):
    raise Refused(UNSEALED, detail)


def _check(condition, detail: str):
    if not condition:
        _fail(detail)


def authority_directory(root: Path, job: dict) -> Path:
    ref = native_experiment_manifest.validate_ref(job["native_experiment_ref"])
    return root / "state/afo/qualification-manifests" / (ref["sha256"] + "-authority") / job["job_id"]


def _read(path: Path, label: str) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        _fail(f"MISSING:{label}")
    except OSError:
        _fail(f"UNREADABLE:{label}")
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        _check(stat.S_ISREG(info.st_mode) and info.st_size <= MAX_BYTES, f"UNREADABLE:{label}")
        raw = handle.read(MAX_BYTES + 1)
    _check(len(raw) <= MAX_BYTES, f"UNREADABLE:{label}")
    return raw


def _grant_record(raw: bytes, label: str) -> dict:
    try:
        value = strict_json(raw, MAX_BYTES)
    except Refused:
        _fail(f"UNREADABLE:{label}")
    _check(isinstance(value, dict), f"UNREADABLE:{label}")
    return value


def _name(value) -> str:
    _check(isinstance(value, str) and NAME.fullmatch(value) is not None and value not in (".", ".."),
           "NAME_INVALID")
    _check(value not in RESERVED, "NAME_RESERVED")
    return value


def _yaml(raw: bytes, label: str):
    try:
        return yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError):
        _fail(f"UNREADABLE:{label}")


def _collect(*, job, order, control, eff, document, case, name, line_paths):
    """Step 1: read every live authority byte once; return (files, grants, inputs) without writing."""
    from . import authz, local_agent, product_role_trial

    arm = case["arms"][name]
    request = local_agent.request_for(order)
    files: dict[str, dict[str, bytes]] = {"afo": {}, "line": {}}
    absent = []

    afo_policy_path = Path(os.environ.get("FORGE_AFO_POLICY") or _afo_policy_default())
    afo_raw = _read(afo_policy_path, "afo/policy.yaml")
    afo_policy = _yaml(afo_raw, "afo/policy.yaml")
    _check(isinstance(afo_policy, dict) and afo_policy.get("authorization_ref") == control.get("authorization_ref")
           == arm["line_control_authorization_id"], "ID:control")
    files["afo"]["policy.yaml"] = afo_raw

    line_raw = _read(Path(line_paths["policy_path"]), "line/policy.yaml")
    line_policy = _yaml(line_raw, "line/policy.yaml")
    _check(isinstance(line_policy, dict) and line_policy.get("authorization_ref")
           == arm["line_policy_authorization_id"] == order["authorization_id"], "ID:line_policy")
    files["line"]["policy.yaml"] = line_raw

    trial_ids = {role: product_role_trial.resolve(arm["role_trials"][role])["authorization_ref"]
                 for role in native_experiment_manifest.ROLES}
    plan = [("control", "afo", arm["line_control_authorization_id"]),
            ("manifest", "afo", arm["manifest_authorization_id"]),
            *((f"role_trial:{role}", "afo", trial_ids[role]) for role in native_experiment_manifest.ROLES),
            ("line_policy", "line", arm["line_policy_authorization_id"])]
    bases = {"afo": Path(authz.AUTH_DIR), "line": Path(line_paths["auth_base"])}
    signers = {"afo": Path(authz.ALLOWED_SIGNERS), "line": Path(line_paths["allowed_signers"])}
    grants = {}
    for key, domain, aid in plan:
        aid = _name(aid)
        record_name = aid + ".json"
        _check(record_name not in files[domain], "NAME_COLLISION")
        raw = _read(bases[domain] / record_name, f"{domain}/{record_name}")
        record = _grant_record(raw, f"{domain}/{record_name}")
        files[domain][record_name] = raw
        signature = _name(record.get("signature_ref"))
        _check(signature not in files[domain], "NAME_COLLISION")
        files[domain][signature] = _read(bases[domain] / signature, f"{domain}/{signature}")
        grants[key] = {"authorization_id": aid, "domain": domain, "record": f"{domain}/{record_name}",
                       "signature": f"{domain}/{signature}"}
    for domain in ("afo", "line"):
        files[domain]["allowed-signers"] = _read(signers[domain], f"{domain}/allowed-signers")
        revoked = bases[domain] / "revoked.txt"
        if revoked.is_file():
            files[domain]["revoked.txt"] = _read(revoked, f"{domain}/revoked.txt")
        else:
            absent.append(domain)
    inputs = _inputs(request=request, job=job, order=order, eff_sha256=eff.sha256, eff_mode=eff.mode,
                     control=control, document=document, arm=arm, trial_ids=trial_ids)
    receipt = {"schema": SCHEMA, "job_id": job["job_id"], "order_id": job["order_id"],
               "manifest_sha256": job["native_experiment_ref"]["sha256"], "case_id": case["case_id"],
               "repeat": case["repeat"], "arm": name, "work_order": arm["work_order"],
               "afo_policy_sha256": eff.sha256, "afo_mode": eff.mode, "line_policy_sha256": order["policy_sha256"],
               "line_authorization_id": order["authorization_id"], "control_sha256": digest(control),
               "document_sha256": digest(document), "request": request, "job_model": job["model"],
               "grants": grants,
               "files": {f"{domain}/{fname}": hashlib.sha256(raw).hexdigest()
                         for domain in ("afo", "line") for fname, raw in sorted(files[domain].items())},
               "revocation_absent": sorted(absent)}
    return files, receipt, inputs


def _inputs(*, request, job, order, eff_sha256, eff_mode, control, document, arm, trial_ids) -> dict:
    """The 17 verify_staged inputs other than captured_utc (shared by seal and the C2a.5b observer)."""
    scope_models = {"cpu", *(document["roles"][role]["model"] for role in native_experiment_manifest.ROLES)}
    return {"request": request, "job_request": {**request, "model": job["model"]}, "afo_sha256": eff_sha256,
            "afo_mode": eff_mode, "control_sha256": digest(control), "document_sha256": digest(document),
            "control_id": arm["line_control_authorization_id"], "manifest_id": arm["manifest_authorization_id"],
            "line_id": arm["line_policy_authorization_id"], "role_trial_ids": trial_ids,
            "role_trial_sha256": {role: arm["role_trials"][role]["sha256"]
                                  for role in native_experiment_manifest.ROLES},
            "deadline": arm["mission"]["limits"]["deadline"], "work_order": arm["work_order"],
            "driver_class": request["driver_class"], "models": sorted(scope_models),
            "order_policy_sha256": order["policy_sha256"], "order_authorization_id": order["authorization_id"]}


def _afo_policy_default() -> Path:
    from . import policy

    return Path(policy.POLICY_PATH)


def _time(value) -> float:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()


def verify_staged(directory: Path, inputs: dict, *, roles=native_experiment_manifest.ROLES) -> None:
    """Re-verify every rule of section 1 from directory/afo and directory/line only (first failure wins)."""
    from . import authz, line_orders
    from ..common import canonical_json, load_yaml, sha256_bytes

    afo, line = Path(directory) / "afo", Path(directory) / "line"
    now = datetime.fromisoformat(str(inputs["captured_utc"]).replace("Z", "+00:00"))
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    afo_policy = load_yaml(afo / "policy.yaml")
    _check(isinstance(afo_policy, dict) and sha256_bytes(canonical_json(afo_policy)) == inputs["afo_sha256"]
           and inputs["afo_mode"] in ("PILOT", "ACTIVE"), "POLICY:afo")
    line_policy = line_orders.load_policy(line / "policy.yaml")
    _check(not line_policy.issues and line_policy.get("mode") == "PILOT" and line_policy.get("line") == "local"
           and line_policy.sha256 == inputs["order_policy_sha256"], "POLICY:line")

    def find(key, aid, request):
        decision = authz.find(inputs["afo_mode"], inputs["afo_sha256"], base=afo, ref=aid, action=ACTION,
                              request=request, now=now, allowed_signers=afo / "allowed-signers")
        _check(decision.allow, f"AUTH:{key}:{decision.code}")
        return strict_json((afo / f"{aid}.json").read_bytes(), MAX_BYTES)

    control = find("control", inputs["control_id"], inputs["request"])
    find("control", inputs["control_id"], inputs["job_request"])
    _check(control.get("signed_runbook_ref") == "line-recovery-014:" + inputs["control_sha256"], "AUTH:control:RUNBOOK")
    _check(inputs["deadline"] <= _time(control["expires_utc"]), "AUTH:control:DEADLINE")

    manifest = find("manifest", inputs["manifest_id"], inputs["request"])
    scope = manifest.get("scope") or {}
    _check(manifest.get("approver") == control.get("approver"), "AUTH:manifest:APPROVER")
    _check(manifest.get("signed_runbook_ref") == "sha256:" + inputs["document_sha256"], "AUTH:manifest:RUNBOOK")
    _check(_GRANT_ACTIONS <= set(manifest.get("allowed_actions") or ()), "AUTH:manifest:ACTIONS")
    _check(set(scope.get("order_ids") or ()) == {inputs["work_order"]}
           and set(scope.get("driver_classes") or ()) == {inputs["driver_class"]}
           and set(scope.get("models") or ()) == set(inputs["models"]), "AUTH:manifest:SCOPE")
    _check(inputs["deadline"] <= _time(manifest["expires_utc"]), "AUTH:manifest:DEADLINE")

    for role in roles:
        trial = find(f"role_trial:{role}", inputs["role_trial_ids"][role], inputs["request"])
        _check(trial.get("signed_runbook_ref") == "qualification-product-014:" + inputs["role_trial_sha256"][role],
               f"AUTH:role_trial:{role}:RUNBOOK")
        _check(trial.get("approver") == control.get("approver"), f"AUTH:role_trial:{role}:APPROVER")

    grant = line_orders.verify_grant(line_policy, now=now.timestamp(), base=line,
                                     allowed_signers=line / "allowed-signers")
    _check(grant.allow, f"AUTH:line_policy:{grant.code}")
    _check(grant.authorization_id == inputs["line_id"] == inputs["order_authorization_id"],
           "AUTH:line_policy:LINE_ID_MISMATCH")
    line_record = strict_json((line / f"{inputs['line_id']}.json").read_bytes(), MAX_BYTES)
    _check(line_record.get("approver") == control.get("approver"), "AUTH:line_policy:APPROVER")
    permission = grant.permit(ACTION, inputs["request"])
    _check(permission.allow, f"AUTH:line_policy:{permission.code}")


def _stage_write(path: Path, raw: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
    with os.fdopen(fd, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def seal(root: Path, *, job: dict, order: dict, control: dict, eff, document: dict, case: dict, name: str,
         line_paths: dict, captured: dict) -> dict:
    """Read the live authority bytes, verify private staged copies, publish them and the receipt."""
    from .durable import immutable_bytes, immutable_json
    from .native_experiment_runtime import private_subdirectory

    try:
        files, candidate, inputs = _collect(job=job, order=order, control=control, eff=eff, document=document,
                                            case=case, name=name, line_paths=line_paths)
        final = authority_directory(root, job)
        receipt_path = final / "authority.json"
        if os.path.lexists(receipt_path):
            stored = strict_json(receipt_path.read_bytes(), MAX_BYTES)
            if {k: v for k, v in stored.items() if k != "captured"} != candidate:
                raise Refused(CHANGED)
            return stored
        arm = case["arms"][name]
        _check(eff.sha256 == arm["policy_sha256"] and eff.mode in ("PILOT", "ACTIVE"), "POLICY:afo")
        receipt = {**candidate, "captured": captured}
        manifests = root / "state/afo/qualification-manifests"
        parent = private_subdirectory(root, manifests, final.parent.name)
        staging = private_subdirectory(root, parent, f".stage-{job['job_id']}-{secrets.token_hex(8)}")
        try:
            for domain in ("afo", "line"):
                directory = private_subdirectory(root, staging, domain)
                for fname, raw in files[domain].items():
                    _stage_write(directory / fname, raw)
            verify_staged(staging, {**inputs, "captured_utc": captured["utc"]})
            target = private_subdirectory(root, parent, job["job_id"])
            for domain in ("afo", "line"):
                directory = private_subdirectory(root, target, domain)
                for fname, raw in files[domain].items():
                    try:
                        immutable_bytes(directory / fname, raw, 0o400)
                    except Refused as exc:
                        if exc.code == "IMMUTABLE_ARTIFACT_CHANGED":
                            raise Refused(CHANGED) from None
                        raise
            immutable_json(receipt_path, receipt)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return receipt
    except Refused as exc:
        if exc.code == CHANGED:
            raise Refused(CHANGED) from None
        if exc.code == UNSEALED:
            raise
        raise Refused(UNSEALED, "ERROR:Refused") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError,
            yaml.YAMLError) as exc:
        raise Refused(UNSEALED, f"ERROR:{type(exc).__name__}") from None


def seal_job(store, job: dict, order: dict, control: dict, eff) -> dict:
    """bind_native entry: resolve the manifest arm, Line paths and clock, then call seal."""
    from ..common import data_root
    from ..lrtx.provider_process import boot_id
    from . import authz, line_orders, line_recovery
    from .queue import order_id_for

    try:
        root = data_root()
        document = native_experiment_manifest.load(job["native_experiment_ref"], root)
        matches = [(case, name) for case in document["cases"] for name, arm in case["arms"].items()
                   if order_id_for("line-local", arm["work_order"]) == job["order_id"]]
        if len(matches) != 1:
            raise ValueError("no single arm for the order")
        paths = line_recovery._origin_paths(store, job["line_origin"])
        line_paths = {"policy_path": paths.get("policy_path") or Path(os.environ.get("FORGE_LINE_POLICY")
                                                                       or line_orders.POLICY_PATH),
                      "auth_base": paths.get("auth_base") or Path(authz.AUTH_DIR),
                      "allowed_signers": paths.get("allowed_signers") or Path(authz.ALLOWED_SIGNERS)}
        captured = {"utc": datetime.now(UTC).isoformat(), "boot_id": boot_id()}
    except Refused as exc:
        if exc.code == UNSEALED:
            raise
        raise Refused(UNSEALED, "ERROR:Refused") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError,
            yaml.YAMLError) as exc:
        raise Refused(UNSEALED, f"ERROR:{type(exc).__name__}") from None
    case, name = matches[0]
    return seal(root, job=job, order=order, control=control, eff=eff, document=document, case=case, name=name,
                line_paths=line_paths, captured=captured)


# C2a.5b: read-only historical authority observation (native-experiment-accounting.md, contract revision 3).
OBSERVATION_SCHEMA = "forge-c/native-experiment-job-authority/1"
RECEIPT_FIELDS = frozenset({"schema", "job_id", "order_id", "manifest_sha256", "case_id", "repeat", "arm", "work_order",
                            "afo_policy_sha256", "afo_mode", "line_policy_sha256", "line_authorization_id",
                            "control_sha256", "document_sha256", "request", "job_model", "grants", "files",
                            "revocation_absent", "captured"})
SIGNER_LINE = re.compile(r'(\S+)\s+(?:namespaces="[^"]*"\s+)?((?:ssh-|ecdsa-|sk-)\S+)\s+\S+(?:\s.*)?')
SIGNER_TIME_OPTIONS = ("valid-after", "valid-before", "cert-authority")
SENT_ROLE = re.compile("swe3-(" + "|".join(map(re.escape, native_experiment_manifest.ROLES)) + ")")


def _instant(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("naive timestamp")
    return stamp


def observe_job_authority(reader, root: Path, job_id: str, *, database_id: tuple[int, int]) -> dict:
    """Verify the sealed authority of one CLOSED experimental job offline; classify current revocation."""
    import sqlite3
    import time

    import jsonschema

    from . import native_experiment_accounting as acc
    from . import native_experiment_visit as visit
    from . import native_request_provenance as provenance
    from .queue import QueueError

    try:
        return _observe_authority(reader, Path(root), job_id, database_id, acc)
    except QueueError as exc:
        if exc.code in ("OBSERVATION_SNAPSHOT_BOUND_EXCEEDED", "OBSERVATION_SNAPSHOT_NOT_CURRENT"):
            code = acc.BOUND
        elif exc.code == "OBSERVATION_DATABASE_UNAVAILABLE":
            code = acc.INCOMPLETE
        else:
            code = acc.INVALID
        raise Refused(code) from None
    except sqlite3.Error as exc:
        error = getattr(exc, "sqlite_errorcode", None)
        if error in (sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_TOOBIG) or time.monotonic() > reader.deadline:
            code = acc.BOUND
        elif error in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_CANTOPEN):
            code = acc.INCOMPLETE
        else:
            code = acc.INVALID
        raise Refused(code) from None
    except subprocess.TimeoutExpired:
        raise Refused(acc.BOUND) from None
    except Refused as exc:
        if exc.code in (acc.INVALID, acc.INCOMPLETE, acc.BOUND, provenance.OBSERVATION_BUSY, visit.OBSERVATION_BOUND):
            raise Refused(exc.code) from None
        raise Refused(acc.INVALID) from None
    except FileNotFoundError:
        raise Refused(acc.INCOMPLETE) from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError, yaml.YAMLError,
            jsonschema.exceptions.ValidationError, jsonschema.exceptions.SchemaError):
        raise Refused(acc.INVALID) from None


def _observe_authority(reader, root, job_id, database_id, acc):
    from ..common import state_dir
    from . import authz, local_agent, product_role_trial
    from .fault_observer import bound_json
    from .private_prepared_launch import _Snapshot
    from .queue import order_id_for

    require = acc._require
    INVALID, INCOMPLETE = acc.INVALID, acc.INCOMPLETE

    def check():
        acc._remaining(reader)

    # 0. Roots.
    require(state_dir().resolve() == (root / "state").resolve(), INVALID)
    # 1. Projection, from the same reader.
    projection = acc.observe_job_requests(reader, root, job_id, database_id=database_id)
    require(projection["closure"] == "CLOSED", INCOMPLETE)
    # 2. Original rows.
    connection = reader.connect()
    job = acc._decode(acc._row(connection, "SELECT record FROM afo_product_jobs WHERE job_id=?", (job_id,), check)["record"])
    require(digest(job) == projection["job_sha256"])
    order = acc._row(connection, "SELECT * FROM afo_work_orders WHERE order_id=?", (job["order_id"],), check)
    envelope = acc._decode(order["envelope"], sealed=False)
    ledger = acc._ledger(connection, job, check)
    rows = {row["request_id"]: row for row in projection["requests"]}
    require(set(ledger) == {request for request, row in rows.items() if row["ledger_sha256"] is not None})
    require(all(digest(record) == rows[request]["ledger_sha256"] for request, record in ledger.items()))
    require((order["manifest_sha256"], order["input_manifest_ref"]) == (envelope["manifest_sha256"],
                                                                        envelope["input_manifest_ref"])
            and order["authorization_id"] == envelope["authorization_ref"])
    sends = []
    for request in sorted(ledger):
        value = ledger[request].get("sent_at")
        if value is not None:
            require(acc._timestamp(value))
            sends.append((_instant(value), request, value))
    sends.sort()
    # Ties keep the lowest request id for both ends (sorted ascending by instant, then request id).
    def last_of(items):
        return min((item for item in items if item[0] == items[-1][0]), key=lambda item: item[1])
    # 3. Custody of D.
    directory = authority_directory(root, job)
    snapshot = _Snapshot(root)
    listings = {}
    for path in (directory, directory / "afo", directory / "line"):
        with snapshot.directory(path, code=INVALID) as fd:
            listings[path] = tuple(sorted(os.listdir(fd)))
        snapshot.directory_listings[path] = listings[path]
    require(not any(name.startswith(".publish-") for listing in listings.values() for name in listing), INCOMPLETE)
    raw = snapshot.read(directory / "authority.json", limit=MAX_BYTES, mode=0o400, code=INVALID)
    receipt = acc._decode(raw)
    require(listings[directory] == ("afo", "authority.json", "line"))
    files = receipt["files"]
    require(isinstance(files, dict) and all(isinstance(rel, str) and rel.count("/") == 1 for rel in files))
    for domain in ("afo", "line"):
        require(listings[directory / domain] == tuple(sorted(rel.split("/", 1)[1] for rel in files
                                                             if rel.split("/", 1)[0] == domain)))
    require(all(rel.split("/", 1)[0] in ("afo", "line") for rel in files))
    contents = {}
    for rel, sha in files.items():
        contents[rel] = snapshot.read(directory / rel, limit=MAX_BYTES, mode=0o400, code=INVALID)
        require(hashlib.sha256(contents[rel]).hexdigest() == sha)
    # 4. Receipt shape.
    captured = receipt["captured"]
    require(set(receipt) == RECEIPT_FIELDS and receipt["schema"] == SCHEMA and isinstance(captured, dict)
            and set(captured) == {"utc", "boot_id"} and acc._timestamp(captured["utc"]))
    absent = receipt["revocation_absent"]
    require(isinstance(absent, list) and all((domain in absent) == (f"{domain}/revoked.txt" not in files)
                                             for domain in ("afo", "line")))
    # 5. Receipt binding.
    document = native_experiment_manifest.load(job["native_experiment_ref"], root)
    matches = [(case, name, arm) for case in document["cases"] for name, arm in case["arms"].items()
               if order_id_for("line-local", arm["work_order"]) == job["order_id"]]
    require(len(matches) == 1)
    case, name, arm = matches[0]
    control = bound_json(job["line_role_authority_ref"])
    trial_ids = {role: product_role_trial.resolve(arm["role_trials"][role])["authorization_ref"]
                 for role in native_experiment_manifest.ROLES}
    request = local_agent.request_for(order)
    require((receipt["job_id"], receipt["order_id"], receipt["manifest_sha256"], receipt["case_id"], receipt["repeat"],
             receipt["arm"], receipt["work_order"])
            == (job_id, projection["order_id"], projection["manifest_sha256"], projection["case_id"], case["repeat"],
                projection["arm"], arm["work_order"])
            and (case["case_id"], name) == (projection["case_id"], projection["arm"]))
    require(receipt["afo_policy_sha256"] == arm["policy_sha256"] and receipt["afo_mode"] in ("PILOT", "ACTIVE"))
    require(receipt["line_policy_sha256"] == order["policy_sha256"])
    require(receipt["line_authorization_id"] == order["authorization_id"] == arm["line_policy_authorization_id"])
    require(receipt["control_sha256"] == digest(control) and receipt["document_sha256"] == digest(document))
    require(receipt["request"] == request and receipt["job_model"] == job["model"])
    plan = [("control", "afo", arm["line_control_authorization_id"]),
            ("manifest", "afo", arm["manifest_authorization_id"]),
            *((f"role_trial:{role}", "afo", trial_ids[role]) for role in native_experiment_manifest.ROLES),
            ("line_policy", "line", arm["line_policy_authorization_id"])]
    records = {}
    expected = {}
    for key, domain, aid in plan:
        record_rel = f"{domain}/{aid}.json"
        require(record_rel in contents)
        records[key] = strict_json(contents[record_rel], MAX_BYTES)
        require(isinstance(records[key], dict))
        expected[key] = {"authorization_id": aid, "domain": domain, "record": record_rel,
                         "signature": f"{domain}/{records[key]['signature_ref']}"}
    require(receipt["grants"] == expected)
    for domain in ("afo", "line"):
        for line in contents[f"{domain}/allowed-signers"].decode("utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or SIGNER_LINE.fullmatch(line):
                continue
            require(not any(option in line for option in SIGNER_TIME_OPTIONS), INCOMPLETE)
            require(False)
    # 6. Historical verification at the seal instant and at each role's first and last sends.
    inputs = _inputs(request=request, job=job, order=order, eff_sha256=receipt["afo_policy_sha256"],
                     eff_mode=receipt["afo_mode"], control=control, document=document, arm=arm, trial_ids=trial_ids)
    t0 = _instant(captured["utc"])
    require(not sends or t0 <= sends[0][0])
    by_role = {role: [] for role in native_experiment_manifest.ROLES}
    for instant, request_id, value in sends:
        row = rows[request_id]
        match = SENT_ROLE.fullmatch(str(row["role"]))
        require(match is not None and row["model"] == document["roles"][match.group(1)]["model"])
        by_role[match.group(1)].append((instant, request_id, value))
    calls = [(t0, None, captured["utc"], None)]
    for role in native_experiment_manifest.ROLES:
        if by_role[role]:
            calls += [(*by_role[role][0], role), (*last_of(by_role[role]), role)]
    valid_from = native_experiment_manifest._time(document["valid_from_utc"])
    for instant, _request_id, value, role in calls:
        acc._remaining(reader)
        require(valid_from <= instant.timestamp() < arm["mission"]["limits"]["deadline"])
        if role is None:
            verify_staged(directory, {**inputs, "captured_utc": value})
        else:
            verify_staged(directory, {**inputs, "captured_utc": value,
                                      "job_request": {**inputs["request"], "model": document["roles"][role]["model"]}},
                          roles=(role,))
    # 7. Campaign commit.
    approved = envelope["approved_by"]
    prefix = "campaign-commit:"
    require(isinstance(approved, str) and approved.startswith(prefix)
            and re.fullmatch(r"[0-9a-f]{40}", approved[len(prefix):]) is not None)
    commit = approved[len(prefix):]
    campaign = Path(job["line_origin"]["campaign_path"])

    def git(cwd, *args):
        try:
            return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                                  timeout=min(30, acc._remaining(reader)))
        except FileNotFoundError:
            raise Refused(INCOMPLETE) from None

    result = git(campaign.parent, "rev-parse", "--show-toplevel")
    require(result.returncode == 0, INCOMPLETE)
    top = Path(result.stdout.decode("utf-8").strip())
    rel = campaign.resolve().relative_to(top.resolve()).as_posix()
    require(rel == envelope["input_manifest_ref"])
    require(git(top, "cat-file", "-e", commit + "^{commit}").returncode == 0, INCOMPLETE)
    result = git(top, "cat-file", "--filters", f"{commit}:{rel}")
    require(result.returncode == 0 and len(result.stdout) <= MAX_BYTES)
    require(hashlib.sha256(result.stdout).hexdigest() == envelope["manifest_sha256"])
    result = git(top, "log", "-1", "--format=%H", commit, "--", rel)
    require(result.returncode == 0 and result.stdout.decode("utf-8").strip() == commit)
    # 8. Current revocation: classification only.
    current = {"afo": authz.revoked_ids(Path(authz.AUTH_DIR) / "revoked.txt"),
               "line": authz.revoked_ids(Path(job["line_origin"].get("auth_base") or authz.AUTH_DIR) / "revoked.txt")}
    revoked = sorted({grant["authorization_id"] for grant in expected.values()
                      if grant["authorization_id"] in current[grant["domain"]]})
    # 9. Re-observation.
    snapshot.recheck()
    require(acc.database_identity(root) == database_id)
    acc._remaining(reader)
    return {"schema": OBSERVATION_SCHEMA, "job_id": job_id, "outcome": "VERIFIED", "projection": projection,
            "authority_sha256": hashlib.sha256(raw).hexdigest(), "captured": captured,
            "sends": {"count": len(sends), "first": sends[0][2] if sends else None,
                      "last": last_of(sends)[2] if sends else None},
            "campaign": {"commit": commit, "rel": rel, "sha256": envelope["manifest_sha256"]},
            "grants": {key: {"authorization_id": expected[key]["authorization_id"],
                             "issued_utc": records[key]["issued_utc"], "expires_utc": records[key]["expires_utc"]}
                       for key in expected},
            "revoked": revoked, "publication": "REVOKED" if revoked else "CURRENT"}
