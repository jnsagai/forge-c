"""Shared engineering acceptance controls for the aligned SWE.2 pilot."""
from __future__ import annotations

import fcntl
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..common import CONFIG_DIR, canonical_json, load_yaml, sha256_bytes, sha256_file, utc_now
from ..inspection import partial, process_acceptance

PHASE = "SWE.2"
RECORD = "pilot-order.json"
FINAL = "offline_review.json"
SCHEMA = "forge-c/swe2-pilot-order/1"
VIEWS = {"static": "architecture_static.puml", "dynamic": "architecture_dynamic.puml",
         "state": "architecture_state.puml"}


def read(path):
    return json.loads(path.read_bytes())


def archive_bytes(path, *, read_bytes=None, optional=False):
    if read_bytes is not None:
        return read_bytes(path, optional=optional)
    if optional and not path.is_file():
        return None
    return path.read_bytes()


def archive_text(path, *, read_bytes=None, optional=False):
    if read_bytes is None:
        return path.read_text() if not optional or path.is_file() else None
    raw = read_bytes(path, optional=optional)
    return raw.decode("utf-8") if raw is not None else None


def identity(value):
    return sha256_bytes(canonical_json(value))


def record_bytes(value):
    return canonical_json(value) + b"\n"


def write(path, value):
    with NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        pending = Path(staged.name)
        try:
            staged.write(record_bytes(value))
            staged.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


@contextmanager
def lock(run):
    with (run / "acceptance.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        yield


def profile(checks, scopes):
    doc = load_yaml(CONFIG_DIR / "process-acceptance-policy.yaml")
    body = {"schema": doc["schema"], "version": doc["version"], "phase": PHASE,
            **doc["defaults"], **doc["processes"][PHASE], "checks": scopes}
    deferred = set(body["deferrable_checks"])
    if (body["profile"] != "vendor-recovery-spi" or body["purpose"] != "ASPICE_ONLY" or body["stop_after"] != PHASE
            or body["rework_policy"] != "VERIFIED_PROGRESS" or type(body["manual_rework"]) is not bool
            or type(body["threshold"]) is not int or not partial.MINIMUM <= body["threshold"] <= 100
            or not deferred <= set(checks) or not body["required_artifacts"]):
        raise ValueError("SWE2_ACCEPTANCE_PROFILE_INVALID")
    body["mandatory_checks"] = sorted(set(checks) - deferred)
    return {**body, "sha256": identity(body)}


def worker_identity(pid=None):
    pid = pid or os.getpid()
    try:
        # The second section begins with field 3. Field 22 is the process start time.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] == "Z":
            return None
        return {"pid": pid, "started": fields[19],
                "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
    except (FileNotFoundError, ProcessLookupError):
        return None


def register(run, policy, source, inputs, previous=None):
    run.mkdir(parents=True, exist_ok=True)
    with lock(run):
        if (run / RECORD).exists() or (run / FINAL).exists():
            raise partial.Conflict("SWE.2 order is already registered. Use a new order and --previous.")
        write(run / RECORD, {"schema": SCHEMA, "work_order": run.parent.name, "created_at": utc_now(),
                             "source": source, "inputs": inputs, "policy": policy, "worker": worker_identity(),
                             "resumed_from": previous.parent.name if previous else None})


def order(run, *, read_bytes=None):
    doc = json.loads(archive_bytes(run / RECORD, read_bytes=read_bytes))
    policy = doc["policy"]
    if (doc["schema"] != SCHEMA or doc["work_order"] != run.parent.name
            or policy["phase"] != PHASE or identity({k: v for k, v in policy.items() if k != "sha256"}) != policy["sha256"]):
        raise ValueError("SWE2_ACCEPTANCE_ORDER_INVALID")
    return doc


def settings(run, policy, *, read_bytes=None):
    path = run / "handoff-settings.json"
    raw = archive_bytes(path, read_bytes=read_bytes, optional=True)
    saved = json.loads(raw) if raw is not None else {}
    return {"enabled": saved.get("enabled", True), "manual_rework": saved.get("manual_rework", policy["manual_rework"]),
            "threshold": policy["threshold"], "revision": saved.get("revision", 0)}


def configure(run, body, operator):
    enabled, manual, revision = (body.get(k) for k in ("enabled", "manual_rework", "revision"))
    if type(enabled) is not bool or type(manual) is not bool or type(revision) is not int:
        raise ValueError("Choose valid acceptance and manual rework settings.")
    with lock(run):
        if (run / FINAL).is_file():
            raise partial.Conflict("The acceptance decision is sealed. Apply changes to a new order.")
        old = settings(run, order(run)["policy"])
        if revision != old["revision"]:
            raise partial.Conflict("Settings changed. Reload and try again.")
        new = {**old, "enabled": enabled, "manual_rework": manual, "revision": revision + 1}
        write(run / "handoff-settings.json", {**new, "operator": operator, "updated_at": utc_now()})
    return new


def snapshot(run, *, doc=None, activity=None):
    doc = order(run) if doc is None else doc
    controls = doc["policy"]
    final = run / FINAL
    package = read(final) if final.is_file() else {}
    current = run / "status.json"
    if activity is None:
        activity = read(current) if current.is_file() else {}
    report = package.get("inspection") or activity.get("score")
    observation = watch(run, doc, activity, bool(package))
    stage = activity.get("state")
    evidence = None
    percentage = None
    if report:
        evidence = {k: report[k] for k in ("passed", "total", "findings") if k in report}
        evidence["native_verdict"] = "FAIL" if report.get("findings") else "PASS"
        evidence["holds"] = package.get("holds") or list(report.get("upstream_holds", {}))
        evidence["findings"] = [{**row, "criterion": row.get("asil_b_id") or row["id"],
                                 "required_action": row["correction"], "owner": "swe2-author"}
                                for row in report.get("findings", [])]
        percentage = report.get("percentage")
    return {"phase": PHASE, "supported": True, "process_policy": True, "mode": "SWE2_TERMINAL",
            "policy_version": controls["version"], "policy_sha256": controls["sha256"],
            "settings": package.get("settings") or settings(run, controls), "sealed": bool(package),
            "status": package.get("phase_outcome") or observation.get("status")
            or ("WAITING_FOR_LOOP_LIMIT" if report else "WAITING_FOR_EVIDENCE"),
            "reason": package.get("reason") or observation.get("reason"), "evidence": evidence,
            "percentage": percentage, "stage": stage, "scope": activity.get("scope"),
            "baseline": package.get("baseline") or activity.get("baseline"),
            "focus": activity.get("focus"), "observation": observation,
            "upstream_assumptions": package.get("upstream_assumptions", []),
            "scopes": activity.get("scope_progress", {}),
            "score_is_prior": bool(not package and report and activity.get("baseline") != activity.get("score_baseline"))}


def watch(run, doc, activity, sealed):
    """Distinguish a lost local worker from unchanged engineering evidence."""
    checked = activity.get("verified_at")
    worker = doc.get("worker")
    if sealed:
        return {"state": "SETTLED", "last_verified_at": checked}
    if worker and worker_identity(worker["pid"]) != worker:
        return {"state": "RECOVERY_REQUIRED", "status": "INFRASTRUCTURE_INTERRUPTED",
                "reason": "SWE2_WORKER_EXITED", "last_verified_at": checked,
                "checkpoint_available": checkpoint_available(run, doc)}
    return {"state": "WORKER_ACTIVE" if worker else "WORKER_UNOBSERVED", "last_verified_at": checked}


def verify_frozen(run, baseline, design, inputs, checklist_seal, *, read_bytes=None):
    root = run / "baselines" / baseline
    receipt = root / "baseline.json"
    if root.is_symlink() or receipt.is_symlink():
        raise ValueError("FROZEN_ARCHITECTURE_BINDING_CHANGED")
    record = json.loads(archive_bytes(receipt, read_bytes=read_bytes))
    files = record["files"]
    expected = identity({"design": design, "inputs": inputs, "checklist": checklist_seal})
    if (expected != baseline or record["baseline"] != baseline or record["inputs"] != inputs
            or record["checklist"] != checklist_seal):
        raise ValueError("FROZEN_ARCHITECTURE_BINDING_CHANGED")
    required = {name for field, name in VIEWS.items() if design[field].strip()}
    required |= {Path(name).with_suffix(".svg").name for name in required}
    required |= {"architecture_evidence.json", "software_architecture.md"}
    if set(files) != required:
        raise ValueError("FROZEN_ARCHITECTURE_FILES_CHANGED")
    for name in required:
        artifact = root / name
        if artifact.is_symlink() or (
            sha256_file(artifact) if read_bytes is None else sha256_bytes(archive_bytes(artifact, read_bytes=read_bytes))
        ) != files[name]:
            raise ValueError(f"FROZEN_ARCHITECTURE_CHANGED:{name}")
    texts = {name: design[field] for field, name in VIEWS.items() if design[field].strip()}
    texts["software_architecture.md"] = design["decisions"]
    if any(archive_text(root / name, read_bytes=read_bytes) != value.strip() + "\n" for name, value in texts.items()):
        raise ValueError("FROZEN_ARCHITECTURE_MODEL_CHANGED")
    metadata = {k: v for k, v in design.items() if k not in (*VIEWS, "decisions")}
    if json.loads(archive_bytes(root / "architecture_evidence.json", read_bytes=read_bytes)) != metadata:
        raise ValueError("FROZEN_ARCHITECTURE_EVIDENCE_CHANGED")


def restore_checkpoint(previous, inputs, checklist_seal, controls, *, read_bytes=None):
    if previous is None:
        return None, {}
    saved = json.loads(archive_bytes(previous / "review-checkpoint.json", read_bytes=read_bytes))
    registered = order(previous, read_bytes=read_bytes)
    review_scopes = set(saved["reviews"]) | set(saved.get("reuse_candidates", {}))
    body = {key: value for key, value in saved.items() if key != "sha256"}
    if (identity(body) != saved["sha256"] or saved["inputs"] != inputs or saved["checklist"] != checklist_seal
            or registered["inputs"] != inputs or saved["policy"] != controls["sha256"]
            or saved["policy"] != registered["policy"]["sha256"]
            or not re.fullmatch(r"[a-f0-9]{64}", saved["baseline"])
            or not review_scopes <= registered["policy"]["checks"].keys()):
        raise ValueError("SWE2_PREVIOUS_REVIEW_BINDING_CHANGED")
    root = previous / "baselines" / saved["baseline"]
    current = json.loads(archive_bytes(root / "architecture_evidence.json", read_bytes=read_bytes))
    for field, name in VIEWS.items():
        current[field] = (archive_text(root / name, read_bytes=read_bytes, optional=True) or "").strip()
    current["decisions"] = archive_text(root / "software_architecture.md", read_bytes=read_bytes).strip()
    verify_frozen(previous, saved["baseline"], current, inputs, checklist_seal, read_bytes=read_bytes)
    return current, {**saved.get("reuse_candidates", {}), **saved["reviews"]}


def checkpoint_available(run, doc):
    try:
        checkpoint = read(run / "review-checkpoint.json")
        restore_checkpoint(run, doc["inputs"], checkpoint["checklist"], doc["policy"])
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def floor_order(run, shift_start, focus):
    from .progress_api import _ts
    from . import swe2_progress

    try:
        doc = order(run)
        current = read(run / "status.json")
        acceptance = snapshot(run, doc=doc, activity=current)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    wo = doc["work_order"]
    touched = _ts(current["updated_at"])
    if touched is None or (touched < shift_start and (not focus or not wo.endswith(focus))):
        return None
    stage = current.get("state")
    scope = current.get("scope")
    result = acceptance["status"]
    passed = result in {"PASS", process_acceptance.WITH_FINDINGS}
    stopped = (acceptance["sealed"] and not passed) or result == "INFRASTRUCTURE_INTERRUPTED"
    state = "DONE" if passed else "STOPPED" if stopped else "RUNNING"
    cell = {"AUTHORING": "author", "REWORKING": "author", "VALIDATING": "freeze", "FROZEN": "freeze",
            "INSPECTING": "inspector", "INSPECTION_GATE": "gate", "REWORK_ROUTE": "router"}.get(stage)
    check_count = current.get("progress") or {}
    stage_text = {"AUTHORING": "Drafting architecture", "REWORKING": "Repairing a finding", "VALIDATING": "Validating PlantUML",
                  "FROZEN": "Architecture frozen", "INSPECTING": "Inspecting architecture",
                  "INSPECTION_GATE": "Checking inspection evidence", "REWORK_ROUTE": "Rework routed"}.get(stage, stage)
    target = current.get("focus")
    if isinstance(target, (list, tuple)):
        target = " / ".join(str(part) for part in target if part and part != scope)
    route = [current.get("route_reason"), current.get("next_action")] if stage == "REWORK_ROUTE" else []
    text = " · ".join(str(piece) for piece in (stage_text, scope, target, *route) if piece)
    inspections = current.get("inspections", [])
    note = (acceptance.get("reason") or result) if state != "RUNNING" else text
    active = None
    if state == "RUNNING" and cell == "inspector":
        active = {"phase": PHASE, "step": "inspect", "current": scope, "text": text,
                  "done": check_count.get("judged"), "total": check_count.get("total"), "unit": "checks"}
    phase = {"carried": False, "inspections": inspections, "passed": passed,
             "first_pass": bool(inspections) and inspections[0] == "PASS", "reworks": current.get("reworks", 0),
             "last": touched, "calls": 0, "out_tokens": 0, "model_s": 0, "frozen": current.get("frozen", 0),
             "rejected": current.get("rejected", 0), "blocked": note if stopped else None}
    part = f"{doc['source'].get('module', 'SPI')} HAL + LL architecture"
    if doc["source"].get("execution_mode") == "cpu":
        part += " (CPU pilot)"
    elif doc["source"].get("execution_mode") == "gpu":
        part += " (GPU)"
    return {"wo": wo, "part": part, "at": PHASE, "target": PHASE, "state": state,
            "note": note, "created": _ts(doc["created_at"]), "last_progress_at": _ts(current.get("verified_at")),
            "newest": touched, "phases": {PHASE: phase}, "active": active, "resumed_from": doc.get("resumed_from"),
            "swe2_progress": swe2_progress.view(run, doc, current, acceptance),
            "node": {"phase": PHASE, "cell": cell, "node": stage,
                     "model": current["author"] if cell == "author" else current["inspector"] if cell == "inspector" else None}
            if cell and state == "RUNNING" else None}


def watchdog(run):
    """Seal a retryable interruption once the registered worker is proven gone."""
    with lock(run):
        doc = order(run)
        path = run / "status.json"
        active = read(path) if path.is_file() else {}
        observation = watch(run, doc, active, (run / FINAL).is_file())
        if observation.get("status") != "INFRASTRUCTURE_INTERRUPTED":
            return observation
        write(run / FINAL, {"phase_outcome": "INFRASTRUCTURE_INTERRUPTED", "package_status": "BLOCKED",
                            "settings": settings(run, doc["policy"]), "reason": observation["reason"],
                            "inspection": active.get("score"), "safety_approval": None, "release_approval": None,
                            "recovery": {"action": "RETRY_FROM_VERIFIED_CHECKPOINT" if observation["checkpoint_available"]
                                         else "RETRY_FROM_FROZEN_SWE1", "order": doc["work_order"]}})
        return observation
