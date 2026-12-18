"""Trusted SWE.3 adapter between original product authority and visit evidence."""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from ..common import data_root, state_dir
from . import native_experiment_manifest as manifest, native_experiment_runtime as runtime
from . import native_experiment_visit as visit, native_request_provenance as provenance
from .durable import Refused, canonical, digest, strict_json

CODE = "NATIVE_EXPERIMENT_REQUEST_SCOPE_CHANGED"
BINDING = ".forge-run/durable-binding.json"
BINDING_LIMIT = 16384
REVISION = re.compile(r"[0-9]+")


def _require(condition, code=CODE):
    if not condition:
        raise Refused(code)


def evidence_directory(root, job):
    ref = manifest.validate_ref(job["native_experiment_ref"])
    return root / "state/afo/qualification-manifests" / (ref["sha256"] + "-evidence") / job["job_id"]


def prepare_evidence(job):
    root = data_root()
    path = evidence_directory(root, job)
    parent = runtime.private_subdirectory(root, path.parent.parent, path.parent.name)
    _require(runtime.private_subdirectory(root, parent, path.name) == path)
    return path


def _experimental_job(store, job_id):
    from . import line_recovery_control as control, line_recovery_product, product_job

    if not isinstance(job_id, str) or not job_id.startswith("afo-product-"):
        return None
    # Ordinary product jobs retain their existing gateway and workspace path.
    # Establish experimental selection from the original registered control
    # before applying the extra private visit/receipt custody requirements.
    job = line_recovery_product.registered(store, job_id)
    ref = job.get("native_experiment_ref")
    if job.get("line_role_authority_ref"):
        signed = control.read(job["line_role_authority_ref"])
        _require(signed.get("native_experiment_ref") == ref)
    else:
        _require(ref is None)
    if ref is None:
        return None
    _require(job["profile"] == "cpu" and job.get("grouped_source_ref") and job.get("native_fabro_instance_ref"))
    _require(product_job.resolve(store, job_id) == job)
    return job


def _workspace_job(ws):
    from .queue import Store

    from .fault_observer import read_bytes
    from .private_prepared_launch import _Snapshot

    root = data_root()
    path = Path(ws) / ".forge-run/durable-binding.json"
    try:
        # The existing durable workspace binding identifies the registered job.
        # Only an authenticated experimental job requires the stronger snapshot.
        raw = read_bytes(path, 16384)
        binding = strict_json(raw, 16384)
        _require(type(binding) is dict and type(binding.get("job_id")) is str)
        if not binding["job_id"].startswith("afo-product-"):
            return None, None, binding
        store = Store(state_dir() / "supervisor/line-queue.sqlite3", must_exist=True)
        job = _experimental_job(store, binding["job_id"])
        if job is not None:
            snapshot = _Snapshot(root)
            verified = snapshot.read(path, limit=16384, mode=0o400, code=CODE)
            _require(verified == raw and job["workspace"] == str(ws) and job["nonce"] == binding.get("nonce"))
            snapshot.recheck()
        return store, job, binding
    except Refused:
        raise
    except (OSError, ValueError, TypeError, KeyError):
        raise Refused(CODE) from None


def _rework_read(path, limit):
    """Bounded owner-controlled single-link regular file, parsed with the same bound; returns (value, raw, revision)."""
    from .fault_observer import read_bytes
    from .private_prepared_launch import _revision

    before = os.lstat(path)
    _require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_uid == os.getuid()
             and before.st_mode & 0o022 == 0)
    raw = read_bytes(path, limit)
    value = strict_json(raw, limit)
    _require(_revision(os.lstat(path)) == _revision(before))
    return value, raw, _revision(before)


def _rework_dir(path):
    from .private_prepared_launch import _revision

    info = os.lstat(path)
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o022 == 0)
    return _revision(info)


def _revision_name(name):
    return type(name) is str and REVISION.fullmatch(name) is not None and int(name) >= 1 \
        and name == f"{int(name):05d}"


def _verify_rework_workspace(ws: Path, origin: Path, binding: dict, order_sha256: str) -> None:
    """C2a.3a checks 1-7: a native rework candidate copied from the original registered workspace.

    Authority is the original binding already verified by `_workspace_job(origin)`; the copy is only compared."""
    try:
        from .fault_observer import MAX_BYTES
        from ..lrtx.swe2_acceptance import identity

        # 1. Literal canonical paths.
        _require(origin.is_absolute() and os.path.realpath(origin) == str(origin))
        detail = origin.parent / "detailed-design"
        _require(os.path.realpath(detail) == str(detail))
        _require(str(ws.parent.parent) == str(detail / "revisions") and ws.name == "workspace"
                 and _revision_name(ws.parent.name) and os.path.realpath(ws) == str(ws))
        number = int(ws.parent.name)
        # 2. Owner-controlled directories without symlinks.
        directories = [detail, detail / "stages", detail / "revisions", ws.parent, ws, ws / ".forge-run"]
        seen = {str(path): _rework_dir(path) for path in directories}
        files = {}

        def read(path, limit):
            value, raw, revision = _rework_read(path, limit)
            files[str(path)] = revision
            return value, raw

        # 3. The original binding bytes.
        _, raw = read(origin / BINDING, BINDING_LIMIT)
        _require(raw == canonical(binding))
        # 4. The selected candidate in the sealed rework state, or the first candidate from the reviewed stage.
        progress = detail / "rework-progress.json"
        if os.path.lexists(progress):
            state, _ = read(progress, MAX_BYTES)
            _require(type(state) is dict and "seal" in state
                     and identity({k: v for k, v in state.items() if k != "seal"}) == state["seal"]
                     and state["order"] == order_sha256 and type(state["history"]) is list
                     and number == len(state["history"]) + 1)
            root, baseline = state["root"], state["baseline"]
            if root != "":
                parts = root.split("/") if type(root) is str else []
                _require(len(parts) == 3 and parts[0] == "revisions" and parts[2] == "detailed-design"
                         and _revision_name(parts[1]) and int(parts[1]) < number)
            _require(type(baseline) is str and baseline != "")
        else:
            _require(number == 1)
            wrapper, _ = read(detail / "stages/independent_review.json", MAX_BYTES)
            _require(type(wrapper) is dict and wrapper["order"] == order_sha256
                     and wrapper["sha256"] == identity(wrapper["evidence"])
                     and type(wrapper["evidence"]["baseline"]) is str)
            root, baseline = "", wrapper["evidence"]["baseline"]
        # 5. The copy marker names the exact parent workspace and baseline.
        parent = str(origin) if root == "" else str(detail / root).removesuffix("/detailed-design") + "/workspace"
        marker, _ = read(ws.parent / "copy-complete.json", MAX_BYTES)
        _require(marker == {"source": parent, "baseline": baseline})
        # 6. The copied binding is byte-identical to the original and keeps its 0400 mode.
        _, copied = read(ws / BINDING, BINDING_LIMIT)
        _require(copied == canonical(binding) and os.lstat(ws / BINDING).st_mode & 0o777 == 0o400)
        # 7. Nothing used changed while it was checked.
        from .private_prepared_launch import _revision

        _require(all(_revision(os.lstat(path)) == revision for path, revision in seen.items()))
        _require(all(_revision(os.lstat(path)) == revision for path, revision in files.items()))
        _require(os.path.lexists(progress) == (str(progress) in files))
    except Refused:
        raise Refused(CODE) from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise Refused(CODE) from None


def _static_scope(store, job, role, model, observer):
    try:
        return _derive_scope(store, job, role, model, observer)
    except Refused:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration):
        raise Refused(CODE) from None


def _derive_scope(store, job, role, model, observer):
    from ..lrtx.structured import skill
    from . import line_product_context, line_recovery, line_recovery_control, local_agent, policy

    _require(role in ("swe3-author", "swe3-inspector") and type(model) is str)
    root = data_root()
    eff = policy.load()
    row = store.order(job["order_id"])
    _require(row is not None)
    role_job = line_product_context.request_job(job, role, model, eff)
    _require(local_agent.authorized_job(row, eff, role_job, runtime=True))
    control = line_recovery_control.configuration(job["line_role_authority_ref"], eff,
                                                  request=local_agent.request_for(row))
    context, source = line_recovery.grouped_context(store, job, control, runtime=True)
    document = manifest.load(job["native_experiment_ref"], root)
    selected = context["native_experiment_arm"]
    case = next(case for case in document["cases"] if case["case_id"] == selected["case_id"]
                and case["repeat"] == selected["repeat"])
    arm = case["arms"][selected["arm"]]
    role_pin = document["roles"][role.removeprefix("swe3-")]
    actual_skill = skill(role)["sha256"]
    _require(role_pin["model"] == model and role_pin["skill_sha256"] == actual_skill
             and arm["work_order"] == source["work_order"] and arm["revision"] == job["factory_revision"]["commit"])
    native = runtime.observe_identity(store, job, root, observer)
    return {"manifest_sha256": job["native_experiment_ref"]["sha256"], "case_id": case["case_id"],
            "arm": selected["arm"], "order_id": job["order_id"], "attempt_id": job["attempt_id"], "job_id": job["job_id"],
            "native_order_id": source["work_order"], "order_sha256": source["order_sha256"], **native,
            "source_revision": arm["revision"], "source_tree_sha256": arm["tree_sha256"],
            "export_sha256": arm["export_sha256"], "graph_sha256": source["files"]["graph"],
            "role": role, "skill_sha256": actual_skill, "model_id": model, "model_sha256": role_pin["weight_sha256"]}


def _packet_fields(packet, task_key, request_id):
    _require(packet.get("phase") == "SWE.3" and provenance._matches(provenance.HASH, task_key)
             and provenance._matches(provenance.HASH, packet.get("input_hash"))
             and provenance._matches(provenance.ID_PATTERNS["request_id"], request_id))
    return {"task_key": task_key, "packet_sha256": packet["input_hash"], "request_id": request_id}


def _record_pre_registration_refusal(store, job, packet, task_key, request_id, exc):
    value = {"request_id": request_id, "task_key": task_key, "packet_sha256": packet.get("input_hash"),
             "role": packet.get("role"), "model": packet.get("model"), "code": exc.code,
             "state": "REFUSED_BEFORE_REGISTRATION", "provider_called": False}
    kind = "NATIVE_EXPERIMENT_PRE_REGISTRATION_REFUSAL:" + request_id
    with store.tx() as c:
        c.execute("INSERT OR IGNORE INTO afo_execution_evidence VALUES (?,?,?,?)",
                  (job["job_id"], kind, canonical(value).decode(), digest(value)))
        row = c.execute("SELECT sha256 FROM afo_execution_evidence WHERE job_id=? AND kind=?",
                        (job["job_id"], kind)).fetchone()
        _require(row is not None and row[0] == digest(value))


def prepare_sender(ws, task_key, packet, request_id, *, origin_ws=None):
    """Allocate the visit before the native task writes its in-flight note.

    `origin_ws` (C2a.3a) names the original registered workspace of a native rework candidate `ws`; execution
    authority is always read from the original binding."""
    rework = (isinstance(origin_ws, (str, Path)) and str(origin_ws) != str(ws)
              and (Path(origin_ws) / BINDING).is_file())
    store, job, binding = _workspace_job(Path(origin_ws) if rework else ws)
    if job is None:
        return None
    try:
        dynamic = _packet_fields(packet, task_key, request_id)
        static = _static_scope(store, job, packet["role"], packet["model"], provenance.SENDER)
        _require((packet.get("skill") or {}).get("sha256") == static["skill_sha256"])
        if rework:
            _verify_rework_workspace(Path(ws), Path(origin_ws), binding, static["order_sha256"])
        path = evidence_directory(data_root(), job)
        scope = visit.register(path, {**static, **dynamic})
        result = {"scope": scope, "root": str(path)}
        if rework:
            result.update(origin_workspace=str(origin_ws), request_workspace=str(ws))
        return result
    except Refused as exc:
        _record_pre_registration_refusal(store, job, packet, task_key, request_id, exc)
        raise


def capture_sender(ws, packet, registration, raw, *, nonce):
    """Capture the exact bytes that urllib will send, against the original visit."""
    keys = set(registration) if type(registration) is dict else set()
    if keys == {"scope", "root"}:
        origin = None
    elif (keys == {"scope", "root", "origin_workspace", "request_workspace"}
          and type(registration["origin_workspace"]) is str and type(registration["request_workspace"]) is str
          and registration["request_workspace"] == str(ws)):
        origin = Path(registration["origin_workspace"])
    else:
        raise Refused(CODE)
    store, job, binding = _workspace_job(origin if origin is not None else ws)
    _require(job is not None and binding["nonce"] == nonce)
    scope = provenance._validate_scope(registration["scope"])
    path = evidence_directory(data_root(), job)
    _require(registration["root"] == str(path))
    static = _static_scope(store, job, packet["role"], packet["model"], provenance.SENDER)
    dynamic = _packet_fields(packet, scope["task_key"], scope["request_id"])
    _require(scope == {**static, **dynamic, "visit": scope["visit"]}
             and (packet.get("skill") or {}).get("sha256") == scope["skill_sha256"])
    if origin is not None:
        _verify_rework_workspace(Path(ws), origin, binding, static["order_sha256"])
    return visit.capture(path, scope, provenance.SENDER, raw, nonce=nonce)


def receive(store, binding, body, raw):
    """Authenticate and independently derive the original gateway receipt before provider selection."""
    job = _experimental_job(store, binding.get("job_id") if isinstance(binding, dict) else None)
    if job is None:
        return None
    _require(binding.get("nonce") == job["nonce"] and type(raw) is bytes)
    path = evidence_directory(data_root(), job)
    scope = visit.lookup(path, binding.get("request_id"))
    static = _static_scope(store, job, binding.get("role"), body.get("model"), provenance.GATEWAY)
    expected = {**static, "task_key": scope["task_key"], "packet_sha256": scope["packet_sha256"],
                "visit": scope["visit"], "request_id": binding["request_id"]}
    _require(scope == expected)
    visit.capture(path, scope, provenance.GATEWAY, raw, nonce=job["nonce"])
    visit.join(path, scope)
    return scope


def recheck_receiver(store, binding, body, scope):
    """Recheck the original run/lifetime and pinned pair immediately before the existing send fence."""
    job = _experimental_job(store, binding["job_id"])
    _require(job is not None and job["nonce"] == binding["nonce"] and scope["job_id"] == job["job_id"]
             and scope["role"] == binding.get("role") and scope["model_id"] == body.get("model"))
    path = evidence_directory(data_root(), job)
    current = runtime.observe_identity(store, job, data_root(), provenance.GATEWAY)
    _require(scope["manifest_sha256"] == job["native_experiment_ref"]["sha256"]
             and all(scope[key] == value for key, value in current.items())
             and visit.lookup(path, binding["request_id"]) == scope)
    return visit.join(path, scope)
