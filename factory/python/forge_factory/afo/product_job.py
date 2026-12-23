"""Product executions share the mission ledger and native-liveness reconciler."""

from __future__ import annotations

import json
import os
import re
import stat
import time
from pathlib import Path

from ..common import state_dir
from .durable import Refused, canonical, digest, immutable_json
from .execution_lifecycle import Executions
from .mission_ledger import MissionLedger
from .mission_lifetime import end as mission_end
from .queue import PRIVATE_INTAKE_SCOPE


def product_workspace(attempt, work_order):
    """The workspace the launcher will create. Attempts stay `pending:` until after launch."""
    from .runtime import workspace_of

    ref = attempt["record"].get("workspace_ref", "")
    if ref.startswith("workorder:"):
        if work_order is not None and work_order != ref.removeprefix("workorder:"):
            raise Refused("PRODUCT_WORKSPACE_REBOUND")
        return workspace_of(attempt)
    if work_order is None:
        raise Refused("PRODUCT_WORKSPACE_NAME_REQUIRED")
    if not isinstance(work_order, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", work_order):
        raise Refused("PRODUCT_WORKSPACE_NAME_INVALID")
    return state_dir() / "workorders" / work_order / "workspace"


def _job_id(attempt_id):
    return "afo-product-" + digest(attempt_id)[:24]


def prepare(store, order, attempt, nonce, manifest, eff, *, work_order=None):
    mission = MissionLedger(store).for_order(order["order_id"])
    job_id = _job_id(attempt["attempt_id"])
    ws = product_workspace(attempt, work_order)
    binding = {
        "job_id": job_id,
        "nonce": nonce,
        "mission_id": mission,
        "order_id": order["order_id"],
        "attempt_id": attempt["attempt_id"],
    }
    from .operations import Intent, configured

    if configured():
        intent = Intent().read()
        if intent["mode"] != "RUNNING":
            raise Refused("OPERATIONS_ADMISSION_REFUSED")
        if manifest.get("operations_epoch") != intent["epoch"]:
            raise Refused("OPERATIONS_ADMISSION_FENCED")
        binding["operations_epoch"] = intent["epoch"]
    job = {
        **binding,
        "workspace": str(ws),
        "binding": str(ws / ".forge-run/durable-binding.json"),
        "model": manifest.get("model_profile") or manifest.get("model"),
        "policy_sha256": eff.sha256,
        "deadline_epoch": min(order["created_epoch"] + float(eff.get("budgets.max_order_wall_seconds")),
                              mission_end(MissionLedger(store).snapshot(mission)["limits"])),
        "reserved_tokens": int(eff.get("budgets.max_model_tokens_per_order")),
    }
    if eff.mode == "OWNER_SUPERVISED_DEVELOPMENT":
        job["execution_scope"] = "OWNER_SUPERVISED_DEVELOPMENT"
        job["qualification_only"] = True
        job["acceptance"] = "UNACCEPTED"
    allocations = manifest.get("product_attempt_token_reservations")
    if allocations is not None:
        if (not isinstance(allocations, list) or not allocations
                or any(type(n) is not int or not 0 < n <= job["reserved_tokens"] for n in allocations)
                or not 1 <= attempt["seq"] <= len(allocations)):
            raise Refused("PRODUCT_ATTEMPT_RESERVATION_INVALID")
        job["reserved_tokens"] = allocations[attempt["seq"] - 1]
    from ..workorder import factory_revision

    job["factory_revision"] = factory_revision()
    if "native_experiment_ref" in manifest and (not manifest.get("line_role_authority_ref")
            or not manifest.get("grouped_source_ref") or not manifest.get("line_origin")):
        raise Refused("LINE_NATIVE_EXPERIMENT_GROUPED_CPU_REQUIRED")
    if manifest.get("line_role_authority_ref") is not None:
        import os

        from .line_recovery_control import configuration
        from .local_agent import NATIVE_CONTEXT, request_for

        control = configuration(manifest["line_role_authority_ref"], eff, request=request_for(order))
        if (control["profile"] != manifest.get("profile")
                or control["source_revision"] != job["factory_revision"]["commit"]
                or job["factory_revision"].get("dirty") is not False
                or MissionLedger(store).for_order(order["order_id"]) != control["mission"]["mission_id"]):
            raise Refused("LINE_PRODUCT_CONTROL_BINDING_CHANGED")
        if manifest.get("grouped_source_ref") != control.get("grouped_source_ref"):
            raise Refused("LINE_GROUPED_SOURCE_CONTROL_CHANGED")
        if manifest.get("native_experiment_ref") != control.get("native_experiment_ref"):
            raise Refused("LINE_NATIVE_EXPERIMENT_CONTROL_CHANGED")
        if control.get("native_experiment_ref") is not None:
            job["native_experiment_ref"] = control["native_experiment_ref"]
        if control.get("grouped_source_ref") is not None:
            job["grouped_source_ref"] = control["grouped_source_ref"]
        elif control["profile"] == "cpu" and any(path.exists() or path.is_symlink() for path in (
                ws.parent / "detailed-design/order.json", ws.parent / "grouped-source.json")):
            raise Refused("LINE_GROUPED_SOURCE_REFERENCE_REQUIRED")
        job.update(line_role_authority_ref=manifest["line_role_authority_ref"],
                   line_origin=manifest["line_origin"], source_workspace=str(ws),
                   profile_sha256=control["profile_sha256"],
                   native_context={key: os.environ[key] for key in NATIVE_CONTEXT if os.environ.get(key)},
                   product_role_trials=control.get("product_role_trials") or {},
                   qualified_local_alternatives=control.get("qualified_local_alternatives") or {})
    selected = next(
        (a for a in manifest.get("qualified_local_alternatives") or [] if a.get("model_profile") == job["model"]), None
    )
    job["role_capabilities"] = (selected or manifest).get("role_capabilities") or {}
    if manifest.get("line_role_authority_ref") is not None:
        job["role_capabilities"] = control["role_capabilities"]
    job["work_class"] = "PRODUCT"  # per-phase semantic size is not measured yet: admission refuses, never guesses
    job["profile"] = manifest.get("profile")
    if job["profile"]:
        from ..lrtx.profile import load as load_profile

        model_identity = load_profile(job["profile"])["models"]["allowed"][job["model"]]
        job["model_digest"] = model_identity["digest"]
        job["precision"] = model_identity["quantization"]
    from .product_role_trial import bind as bind_trial

    bind_trial(control["product_role_trial"] if manifest.get("line_role_authority_ref") is not None
               else manifest.get("product_role_trial"), job, eff)
    if manifest.get("line_role_authority_ref") is not None:
        from .line_recovery_control import require_job_binding

        require_job_binding(job, control, store=store)
        if job.get("grouped_source_ref") is not None:
            from .line_recovery import grouped_context

            grouped_context(store, job, control)
    def check_existing(prior):
        if any(prior.get(key) != job[key] for key in ("nonce", "mission_id", "attempt_id")):
            raise Refused("PRODUCT_JOB_REBOUND")
        if manifest.get("line_role_authority_ref") is not None and any(prior.get(key) != job.get(key)
                for key in ("line_role_authority_ref", "line_origin", "factory_revision", "model", "profile",
                            "role_capabilities", "product_role_trials", "qualified_local_alternatives", "grouped_source_ref",
                            "native_experiment_ref")):
            raise Refused("LINE_PRODUCT_JOB_REBOUND")
        if eff.mode == "OWNER_SUPERVISED_DEVELOPMENT" and any(
                prior.get(key) != job.get(key)
                for key in ("native_context", "execution_scope", "qualification_only", "acceptance")):
            raise Refused("LINE_PRODUCT_JOB_REBOUND")

    with store.tx() as c:
        registered, _ = _reserve_job_in(store, c, job, check_existing=check_existing)
        return registered


def _reserve_job_in(store, c, job, *, check_existing, now=None):
    """Keep mission accounting, product job and inference ownership in the caller's transaction."""
    mission, job_id = job["mission_id"], job["job_id"]
    row = c.execute("SELECT record FROM afo_product_jobs WHERE job_id=?", (job_id,)).fetchone()
    stored = json.loads(row[0]) if row is not None else job
    if row is not None:
        if not isinstance(stored, dict) or (stored.get("job_id"), stored.get("order_id")) != (job_id, job["order_id"]):
            raise Refused("PRODUCT_JOB_REBOUND")
        check_existing(stored)
        if Executions._get_in(c, job_id) is None:
            _require_unstarted_product(c, stored)
    MissionLedger(store)._execution_in(c, mission, job_id, "PRODUCT", reserved_tokens=job["reserved_tokens"],
                                       now=now, created_at=job.get("reserved_utc"))
    if row is None:
        c.execute("INSERT INTO afo_product_jobs VALUES (?,?)", (job_id, canonical(job).decode()))
    execution = Executions(store)._reserve_in(c, job_id, mission, job["nonce"])
    return stored, execution


def _require_unstarted_product(c, job):
    attempt = c.execute("SELECT state,record FROM afo_attempts WHERE order_id=? AND attempt_id=?",
                        (job["order_id"], job["attempt_id"])).fetchone()
    advanced = c.execute(
        "SELECT EXISTS (SELECT 1 FROM afo_commands_outbox WHERE attempt_id=? AND kind='FABRO_LAUNCH'"
        " AND (state NOT IN ('PENDING','IN_FLIGHT') OR ack_ref IS NOT NULL))"
        " OR EXISTS (SELECT 1 FROM afo_request_ledger WHERE job_id=?)"
        " OR EXISTS (SELECT 1 FROM afo_execution_evidence WHERE job_id=?)",
        (job["attempt_id"], job["job_id"], job["job_id"]),
    ).fetchone()[0]
    if (attempt is None or attempt["state"] not in ("PREPARED", "DISPATCH_PENDING")
            or json.loads(attempt["record"]).get("fabro_run_id") is not None or advanced):
        raise Refused("PRODUCT_RESERVATION_HISTORY_UNPROVEN")
    row = c.execute("SELECT kind,mission_id,record FROM afo_mission_executions WHERE identity=?",
                    (job["job_id"],)).fetchone()
    if row is None or (row["kind"], row["mission_id"]) != ("PRODUCT", job["mission_id"]):
        raise Refused("PRODUCT_RESERVATION_HISTORY_UNPROVEN")
    record = json.loads(row["record"])
    if (record.get("identity") != job["job_id"] or record.get("kind") != "PRODUCT"
            or record.get("reserved_tokens") != job["reserved_tokens"] or record.get("charge") != job["reserved_tokens"]
            or record.get("reported_tokens") is not None or record.get("imported") is not False):
        raise Refused("PRODUCT_RESERVATION_HISTORY_UNPROVEN")


_PRODUCT_BINDING = "durable-binding.json"
_BINDING_STAGE = ".durable-binding.pending"
_BINDING_REFUSED = "PRIVATE_PRODUCT_BINDING_CUSTODY_CHANGED"
_STAGE_ADOPTION = "private-stage-adoption.json"
_STAGE_ADOPTION_PENDING = ".private-stage-adoption.pending"
_STAGE_ADOPTION_REFUSED = "PRIVATE_STAGE_ADOPTION_RECORD_UNVERIFIED"
_STAGE_ADOPTION_LIMIT = 16384


class _StageAdoptionAuthorityRefused(Refused):
    pass


def _binding_revision(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink, info.st_size,
            info.st_ctime_ns, info.st_mtime_ns)


def _check_binding_name(directory, name, info):
    try:
        named = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except OSError as exc:
        raise Refused(_BINDING_REFUSED) from exc
    if _binding_revision(info) != _binding_revision(named):
        raise Refused(_BINDING_REFUSED)


def _require_binding_absent(directory, name=_PRODUCT_BINDING):
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise Refused(_BINDING_REFUSED)


def _read_binding(directory, name, limit):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Refused(_BINDING_REFUSED) from exc
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink not in (1, 2)
                or stat.S_IMODE(info.st_mode) not in (0o400, 0o600) or info.st_size > limit):
            raise Refused(_BINDING_REFUSED)
        raw = stream.read(limit + 1)
        if len(raw) != info.st_size:
            raise Refused(_BINDING_REFUSED)
        _check_binding_name(directory, name, info)
        return info, raw


def verify_private_binding(directory, binding):
    """Return the immutable canonical binding's named inode under the held run directory."""
    return _verify_private_record(directory, binding, _PRODUCT_BINDING, _BINDING_STAGE)


def _verify_private_record(directory, binding, final_name, stage_name):
    info = _verified_private_record_info(directory, binding, final_name, stage_name)
    return info.st_dev, info.st_ino


def _verified_private_record_info(directory, binding, final_name, stage_name):
    raw = canonical(binding)
    found = _read_binding(directory, final_name, len(raw))
    if (found is None or found[1] != raw or found[0].st_nlink != 1 or stat.S_IMODE(found[0].st_mode) != 0o400
            or _read_binding(directory, stage_name, len(raw)) is not None):
        raise Refused(_BINDING_REFUSED)
    return found[0]


def _install_private_binding(directory, binding):
    return _install_private_record(directory, binding, _PRODUCT_BINDING, _BINDING_STAGE)


def _install_private_record(directory, binding, final_name, stage_name, *, authorize=None):
    raw = canonical(binding)
    strict_stage = authorize is not None
    if strict_stage:
        authorize()
    final = _read_binding(directory, final_name, len(raw))
    stage = _read_binding(directory, stage_name, len(raw))
    retained_inode = (final[0].st_dev, final[0].st_ino) if final is not None else None
    replay_revision = _binding_revision(final[0]) if strict_stage and final is not None and stage is None else None
    if final is None:
        if stage is not None and stat.S_IMODE(stage[0].st_mode) == 0o600 and stage[0].st_nlink == 1:
            if strict_stage:
                if not raw.startswith(stage[1]):
                    raise Refused(_BINDING_REFUSED)
                authorize()
            _check_binding_name(directory, stage_name, stage[0])
            _require_binding_absent(directory, final_name)
            os.unlink(stage_name, dir_fd=directory)
            stage = None
        if stage is None:
            if strict_stage:
                authorize()
                _require_binding_absent(directory, final_name)
            fd = os.open(stage_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            with os.fdopen(fd, "wb") as stream:
                if strict_stage:
                    created = os.fstat(fd)
                    retained_inode = (created.st_dev, created.st_ino)
                stream.write(raw)
                stream.flush()
                os.fsync(fd)
                os.fchmod(fd, 0o400)
                os.fsync(fd)
            stage = _read_binding(directory, stage_name, len(raw))
        if stage is None or stage[1] != raw or stage[0].st_nlink != 1 or stat.S_IMODE(stage[0].st_mode) != 0o400:
            raise Refused(_BINDING_REFUSED)
        if strict_stage:
            if retained_inode is not None and (stage[0].st_dev, stage[0].st_ino) != retained_inode:
                raise Refused(_BINDING_REFUSED)
            retained_inode = stage[0].st_dev, stage[0].st_ino
            authorize()
        _check_binding_name(directory, stage_name, stage[0])
        _require_binding_absent(directory, final_name)
        os.link(stage_name, final_name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        stage = _read_binding(directory, stage_name, len(raw))
        final = _read_binding(directory, final_name, len(raw))
        if stage is None or final is None:
            raise Refused(_BINDING_REFUSED)
    if stage is not None:
        if (final[1] != raw or stage[1] != raw or _binding_revision(final[0]) != _binding_revision(stage[0])
                or final[0].st_nlink != 2 or stat.S_IMODE(final[0].st_mode) != 0o400):
            raise Refused(_BINDING_REFUSED)
        if strict_stage and (final[0].st_dev, final[0].st_ino) != retained_inode:
            raise Refused(_BINDING_REFUSED)
        _check_binding_name(directory, final_name, final[0])
        _check_binding_name(directory, stage_name, stage[0])
        os.fsync(directory)
        if strict_stage:
            authorize()
        _check_binding_name(directory, final_name, final[0])
        _check_binding_name(directory, stage_name, stage[0])
        os.unlink(stage_name, dir_fd=directory)
    os.fsync(directory)
    if strict_stage:
        verified = _verified_private_record_info(directory, binding, final_name, stage_name)
        if (verified.st_dev, verified.st_ino) != retained_inode:
            raise Refused(_BINDING_REFUSED)
        if replay_revision is not None and replay_revision != _binding_revision(verified):
            raise Refused(_BINDING_REFUSED)
        authorize()
        acknowledged = _verified_private_record_info(directory, binding, final_name, stage_name)
        if _binding_revision(acknowledged) != _binding_revision(verified):
            raise Refused(_BINDING_REFUSED)
        _check_binding_name(directory, final_name, acknowledged)
        return acknowledged.st_dev, acknowledged.st_ino
    return verify_private_binding(directory, binding)


def _stage_adoption_body(record):
    if (type(record) is not dict or record.get("schema") != "forge-c/private-stage-adoption/1"
            or not 1 <= len(canonical(record)) <= _STAGE_ADOPTION_LIMIT):
        raise Refused(_STAGE_ADOPTION_REFUSED)


def verify_private_stage_adoption(directory, record):
    """Verify the fixed private evidence leaf without granting stage authority."""
    try:
        _stage_adoption_body(record)
        return _verify_private_record(directory, record, _STAGE_ADOPTION, _STAGE_ADOPTION_PENDING)
    except (OSError, ValueError, TypeError, RecursionError):
        raise Refused(_STAGE_ADOPTION_REFUSED) from None


def private_stage_adoption_revision(directory, record):
    """Return the complete currently verified immutable C4 leaf revision."""
    try:
        _stage_adoption_body(record)
        return _binding_revision(_verified_private_record_info(directory, record, _STAGE_ADOPTION, _STAGE_ADOPTION_PENDING))
    except (OSError, ValueError, TypeError, RecursionError):
        raise Refused(_STAGE_ADOPTION_REFUSED) from None


def retain_private_stage_adoption(directory, record, *, authorize):
    """Publish the exact owner-verified record under its retained private run directory."""
    def checked_authority():
        try:
            if authorize() is not None:
                raise ValueError("Invalid stage adoption authority result")
        except Refused as exc:
            raise _StageAdoptionAuthorityRefused(exc.code) from None
        except Exception:
            raise Refused(_STAGE_ADOPTION_REFUSED) from None

    try:
        _stage_adoption_body(record)
        if not callable(authorize):
            raise Refused(_STAGE_ADOPTION_REFUSED)
        return _install_private_record(directory, record, _STAGE_ADOPTION, _STAGE_ADOPTION_PENDING, authorize=checked_authority)
    except _StageAdoptionAuthorityRefused as exc:
        raise Refused(exc.code) from None
    except (OSError, ValueError, TypeError, RecursionError):
        raise Refused(_STAGE_ADOPTION_REFUSED) from None


def install(ws, binding, *, run_directory_fd=None):
    if run_directory_fd is None:
        immutable_json(Path(ws) / ".forge-run" / _PRODUCT_BINDING, binding)
        return None
    return _install_private_binding(run_directory_fd, binding)


def resolve(store, job_id):
    with store.tx() as c:
        row = c.execute("SELECT record FROM afo_product_jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        raise Refused("PRODUCT_JOB_UNBOUND")
    job = json.loads(row[0])
    p = Path(job["binding"])
    if p.is_symlink() or not p.is_file():
        raise Refused("PRODUCT_BINDING_UNAVAILABLE")
    binding = json.loads(p.read_text())
    if binding != {
        k: job[k] for k in ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch") if k in job
    }:
        raise Refused("PRODUCT_BINDING_CHANGED")
    return job


def require_model_access(store, job_id):
    if isinstance(job_id, str) and job_id.startswith("afo-product-"):
        with store.tx() as c:
            _require_model_access_in(c, job_id, required=True)


def _require_model_access_in(c, job_id, *, required=False):
    if _private_intake_job_in(c, job_id, required=required):
        raise Refused("PRIVATE_PREPARED_INFERENCE_REFUSED")


def _private_intake_job_in(c, job_id, *, required=False):
    if not isinstance(job_id, str) or not job_id.startswith("afo-product-"):
        return False
    row = c.execute("SELECT record FROM afo_product_jobs WHERE job_id=?", (job_id,)).fetchone()
    if row is None:
        if required:
            raise Refused("PRODUCT_JOB_UNBOUND")
        return False
    try:
        job = json.loads(row[0])
    except (ValueError, TypeError) as exc:
        raise Refused("PRODUCT_JOB_UNBOUND") from exc
    if not isinstance(job, dict) or job.get("job_id") != job_id or not isinstance(job.get("order_id"), str):
        raise Refused("PRODUCT_JOB_UNBOUND")
    order = c.execute("SELECT launch_scope FROM afo_work_orders WHERE order_id=?", (job.get("order_id"),)).fetchone()
    return _no_inference_scope(job, order[0] if order is not None else None)


def _require_ordinary_reconcile_in(c, job_id):
    if _private_intake_job_in(c, job_id):
        raise Refused("PRIVATE_PREPARED_SETTLEMENT_REQUIRED")


def _no_inference_scope(job, launch_scope):
    return PRIVATE_INTAKE_SCOPE in (job.get("execution_scope"), launch_scope)


def from_native(store, native_id, *, client=None):
    with store.tx() as c:
        rows = c.execute("SELECT job_id,record FROM afo_execution_liveness").fetchall()
    matches = []
    for row in rows:
        rec = json.loads(row["record"])
        if native_id in rec["native_run_ids"]:
            if rec["job_id"] != row["job_id"]:
                raise Refused("NATIVE_REQUEST_IDENTITY_UNCONFIRMED")
            matches.append(rec)
    if not matches:
        import re

        from ..fabro.client import FabroClient, FabroUnavailable, load_token

        if not isinstance(native_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", native_id):
            raise Refused("NATIVE_REQUEST_IDENTITY_INVALID")
        owned = client is None
        client = client or FabroClient(token=load_token(), timeout=3)
        try:
            native = client.get_run(native_id)
        except (OSError, ValueError, FabroUnavailable) as exc:
            raise Refused("NATIVE_REQUEST_IDENTITY_UNCONFIRMED") from exc
        finally:
            if owned:
                client.close()
        labels = native.get("labels") or {}
        job_id = labels.get("afo_agent")
        require_model_access(store, job_id)
        execution = Executions(store).get(job_id) if job_id else None
        if (
            not execution
            or execution["job_id"] != job_id
            or execution["admission_state"] != "DISPATCH_INTENT_RECORDED"
            or execution["launch_nonce"] != labels.get("afo_nonce")
            or execution["authorization_state"] != "VALID"
            or execution["task_outcome"] != "ACTIVE"
            or execution["resource_lease"] != "HELD"
        ):
            raise Refused("NATIVE_REQUEST_IDENTITY_UNCONFIRMED")
        # Fabro can reach the gateway before detach's acknowledgement reaches the
        # controller. Adopt the authoritative native nonce, never launch a second run.
        matches = [Executions(store).adopt(job_id, [native_id])]
    if len(matches) != 1 or matches[0]["identity_state"] != "CONFIRMED":
        raise Refused("NATIVE_REQUEST_IDENTITY_UNCONFIRMED")
    rec = matches[0]
    require_model_access(store, rec["job_id"])
    return {"job_id": rec["job_id"], "nonce": rec["launch_nonce"]}


def reconcile(store, eff, client, *, job_ids=None):
    from .local_agent import authorized, authorized_job

    ex = Executions(store)
    out = []
    with store.tx() as c:
        if job_ids is None:
            jobs = [json.loads(r[0]) for r in c.execute("SELECT record FROM afo_product_jobs")]
        else:
            jobs = [json.loads(r[0]) for jid in job_ids if
                    (r := c.execute("SELECT record FROM afo_product_jobs WHERE job_id=?", (jid,)).fetchone())]
    for job in jobs:
        order = store.order(job["order_id"])
        if _no_inference_scope(job, order.get("launch_scope") if order else None):
            continue
        rec = ex.get(job["job_id"])
        if not rec:
            continue
        rec = _failed_outcome(ex, job, rec, order)
        if rec["resource_lease"] == "RELEASED":
            continue
        valid = (
            order is not None
            and order["state"] in ("ADMITTED", "RUNNING", "WAITING_RECOVERY", "VALIDATING")
            and eff.sha256 == job["policy_sha256"]
            and (authorized_job(order, eff, job) if job.get("line_role_authority_ref") else authorized(order, eff, job["model"]))
            and time.time() < job["deadline_epoch"]
        )
        if not valid and rec["authorization_state"] == "VALID":
            ex.revoke(job["job_id"])
            ex.outcome(job["job_id"], "BLOCKED", "PRODUCT_AUTHORITY_OR_OUTCOME_TERMINAL")
        reconciled = ex.reconcile(job["job_id"], client, cancel=not valid)
        out.append(_failed_outcome(ex, job, reconciled, order))
    return out


def _failed_outcome(ex, job, rec, order):
    """Project factual product failure even after native capacity was settled.

    A successful transport never proves product success. Independent recovery
    verification remains the only path to RECOVERED. This projection changes no
    physical-liveness proof, request accounting or resource ownership.
    """
    if rec["task_outcome"] != "ACTIVE":
        return rec
    if order and order["state"] in ("BLOCKED", "FAILED", "CANCELLED"):
        return ex.outcome(job["job_id"], "BLOCKED", "PRODUCT_ORDER_TERMINAL:" + order["state"])
    if not ex._evidence(job["job_id"], "NATIVE_TERMINAL"):
        return rec
    from .dispatch import package_verdict

    path = Path(job["workspace"]) / ".forge-run/package.json"
    try:
        raw = path.read_bytes()
        verdict = package_verdict(path)
        if verdict["verdict"] != "BLOCKED" or path.read_bytes() != raw:
            return rec
    except OSError:
        return rec  # unavailable package evidence does not establish a result
    import hashlib

    evidence = {
        "job_id": job["job_id"], "attempt_id": job["attempt_id"],
        "package_record_sha256": hashlib.sha256(raw).hexdigest(), "verdict": verdict,
    }
    ex._save_evidence(job["job_id"], "PRODUCT_FAILURE", evidence)
    return ex.outcome(job["job_id"], "BLOCKED", ("PRODUCT_PACKAGE_BLOCKED:" + verdict["reason"])[:200],
                      "product-failure:" + digest(evidence))
