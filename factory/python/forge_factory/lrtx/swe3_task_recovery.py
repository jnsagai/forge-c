"""Durable, work-order-local repair requests and model-free dispatch for SWE.3 drafts."""

import re
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from ..common import utc_now
from .swe2_acceptance import identity, read, write


class DeferredDraft(Exception):
    """The assigned draft needs a scoped maintainer decision before further work."""


def _read(path, order, key):
    if not path.exists():
        return None
    document = read(path)
    body = {name: value for name, value in document.items() if name != "sha256"}
    if path.is_symlink() or document.get("sha256") != identity(body) or body.get("order") != order or body.get("key") != key:
        raise ValueError(f"SWE3_DRAFT_RECOVERY_EVIDENCE_CHANGED:{path.name}")
    return document


def _save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    write(path, {**value, "sha256": identity(value)})


def _directory(root, key):
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("SWE3_DRAFT_RECOVERY_KEY_INVALID")
    return root / "draft-recovery" / key


def _prepared_draft(root, task, key, fingerprint):
    from .swe3_tasks import checked_receipt

    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,180}", task):
        raise ValueError("SWE3_DRAFT_RECOVERY_TASK_INVALID")
    path = root / "unverified-tasks" / task / (key + ".json")
    receipt = checked_receipt(path, key, seal="proposal_sha256")
    if not receipt or receipt.get("proposal_sha256") != fingerprint or receipt.get("role") != "swe3-author":
        raise ValueError("SWE3_DRAFT_RECOVERY_PROPOSAL_UNBOUND")
    return receipt


def _archived_draft(directory, request):
    from .swe3_tasks import checked_receipt

    fingerprint = request["proposal"]
    if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
        raise ValueError("SWE3_DRAFT_RECOVERY_PROPOSAL_UNBOUND")
    receipt = checked_receipt(directory / ("proposal-" + fingerprint + ".json"), request["key"],
                              seal="proposal_sha256")
    if (not receipt or receipt["proposal_sha256"] != request["proposal"]
            or receipt["role"] != "swe3-author" or receipt["task"] != request["task"]):
        raise ValueError("SWE3_DRAFT_RECOVERY_PROPOSAL_UNBOUND")


class DraftRecovery:
    def __init__(self, root, order):
        self.root, self.order = Path(root), order["order_sha256"]
        self.work_order = order["work_order"]
        self.scope = None

    @contextmanager
    def scoped(self, stage, unit, operation=None):
        previous = self.scope
        self.scope = {"stage": stage, "unit": unit, "operation": operation}
        try:
            yield
        finally:
            self.scope = previous

    def permission(self, key):
        if self.scope is None:
            return None
        directory = _directory(self.root, key)
        request = _read(directory / "request.json", self.order, key)
        if not request:
            return None
        if request["scope"] != self.scope:
            raise ValueError("SWE3_DRAFT_RECOVERY_SCOPE_CHANGED")
        grant = _read(directory / "grant.json", self.order, key)
        if not grant or grant["request"] != request["sha256"]:
            raise DeferredDraft(directory / "request.json")
        native_id = self.root.parent / "workspace/.forge-run/fabro_run_id"
        if native_id.is_file() and grant.get("run") != native_id.read_text().strip():
            raise ValueError("SWE3_DRAFT_RECOVERY_RUN_CHANGED")
        _archived_draft(directory, request)
        if grant["strategy"] == "VERIFIED_MAINTAINER_CORRECTION":
            correction = _read(directory / "maintainer-correction.json", self.order, key)
            if not correction or correction["sha256"] != grant["correction"]:
                raise ValueError("SWE3_DRAFT_RECOVERY_CORRECTION_CHANGED")
            grant = {**grant, "answer": correction["answer"]}
        return grant

    def ready_verified_correction(self, deferred, unit):
        """Find a verified grant for work deferred earlier in this unit's current pass."""
        for path in dict.fromkeys(deferred):
            path = Path(path)
            key = path.parent.name
            request = _read(path, self.order, key)
            if (not request or request["state"] != "NEEDS_VERIFIED_REPAIR" or request["scope"]["unit"] != unit
                    or _read(path.parent / "completed.json", self.order, key)):
                continue
            with self.scoped(**request["scope"]):
                try:
                    grant = self.permission(key)
                except DeferredDraft:
                    continue
            if grant and grant["strategy"] == "VERIFIED_MAINTAINER_CORRECTION":
                return request["sha256"]
        return None

    def defer(self, task, key, proposal, issues, grant):
        if not self.scope or not proposal or not issues:
            return False
        directory = _directory(self.root, key)
        existing = _read(directory / "request.json", self.order, key)
        if existing and (not grant or grant["request"] != existing["sha256"]):
            raise ValueError("SWE3_DRAFT_RECOVERY_UNBOUND_ATTEMPT")
        previous = existing["issues"] if existing else []
        progressed = existing is not None and Counter(issues) < Counter(previous)
        state = "REQUESTED" if not existing or progressed else "NEEDS_VERIFIED_REPAIR"
        draft = _prepared_draft(self.root, task, key, proposal)
        directory.mkdir(parents=True, exist_ok=True)
        write(directory / ("proposal-" + proposal + ".json"), draft)
        body = {"schema": "forge-c/swe3-draft-recovery/1", "order": self.order, "work_order": self.work_order,
                "key": key, "scope": self.scope, "task": task, "proposal": proposal, "issues": list(issues),
                "generation": existing["generation"] + 1 if existing else 1, "state": state,
                "started_epoch": existing["started_epoch"] if existing else time.time(), "at": utc_now()}
        _save(directory / f"request-{body['generation']}.json", body)
        _save(directory / "request.json", body)
        raise DeferredDraft(directory / "request.json")

    def completed(self, key, receipt):
        directory = _directory(self.root, key)
        request = _read(directory / "request.json", self.order, key)
        if not request or _read(directory / "completed.json", self.order, key):
            return
        _save(directory / "completed.json", {"order": self.order, "key": key, "request": request["sha256"],
                                             "receipt": receipt, "at": utc_now(),
                                             "seconds": max(0, round(time.time() - request["started_epoch"]))})


def dispatch(root, order, run_id, registry=None):
    """Authorize one in-place repair per distinct checkpoint, without invoking a model."""
    count = 0
    for path in sorted((root / "draft-recovery").glob("*/request.json")):
        key = path.parent.name
        request = _read(path, order["order_sha256"], key)
        if not request or _read(path.parent / "completed.json", order["order_sha256"], key):
            continue
        grant_path = path.parent / "grant.json"
        grant = _read(grant_path, order["order_sha256"], key)
        if grant and grant["request"] == request["sha256"]:
            continue
        _archived_draft(path.parent, request)
        authorization = {"order": order["order_sha256"], "key": key, "request": request["sha256"],
                         "run": run_id, "at": utc_now(), "strategy": "SCOPED_DRAFT_REPAIR"}
        if request["state"] == "NEEDS_VERIFIED_REPAIR":
            correction = _read(path.parent / "maintainer-correction.json", order["order_sha256"], key)
            if not correction or correction["request"] != request["sha256"] or registry is None:
                continue
            capa = registry.get(correction["capa"])
            if (not capa or capa["root_cause_status"] != "VERIFIED" or capa["state"] not in {"EFFECTIVENESS_OBSERVING", "EFFECTIVE"}
                    or order["work_order"] not in registry.links(correction["capa"], "WORK_ORDER")
                    or "sha256:" + correction["sha256"] not in registry.links(correction["capa"], "EVIDENCE")):
                continue
            authorization.update(strategy="VERIFIED_MAINTAINER_CORRECTION", correction=correction["sha256"],
                                 capa=correction["capa"])
        _save(grant_path, authorization)
        count += 1
    return count


def summary(root, order):
    """Project only verified recovery records for the selected work order."""
    rows = []
    for path in sorted((root / "draft-recovery").glob("*/request.json")):
        key = path.parent.name
        request = _read(path, order["order_sha256"], key)
        if not request:
            continue
        grant = _read(path.parent / "grant.json", order["order_sha256"], key)
        completed = _read(path.parent / "completed.json", order["order_sha256"], key)
        ready = False
        consumed_at = None
        qualified = path.parent / "qualified-operation.json"
        if not completed and qualified.is_file():
            proof = read(qualified)
            body = {name: value for name, value in proof.items() if name != "sha256"}
            scope = request["scope"]
            stage = root / "stages" / f"unit-{scope['unit']}-{scope['operation']}-operation-specifications.json"
            if (not qualified.is_symlink() and proof.get("sha256") == identity(body) and proof["scope"] == scope
                    and proof["order"] == order["order_sha256"] and proof["request"] == request["sha256"]
                    and stage.is_file() and not stage.is_symlink()):
                checkpoint = read(stage)
                ready = (checkpoint.get("sha256") == identity({name: value for name, value in checkpoint.items() if name != "sha256"})
                         and checkpoint["order"] == order["order_sha256"] and checkpoint["evidence"]["receipt_sha256"] == proof["receipt"])
                if ready:
                    from .swe3_phase import checkpoint as read_checkpoint

                    aggregate = root / "stages" / f"unit-{scope['unit']}-specifications.json"
                    try:
                        receipts = read_checkpoint(root, order, scope["unit"], "specifications")
                        if receipts[scope["operation"]]["receipt_sha256"] == proof["receipt"]:
                            consumed_at = aggregate.stat().st_mtime
                    except (OSError, ValueError, TypeError, KeyError):
                        pass
        state = ("RECOVERED" if completed or consumed_at is not None else "REPAIR_READY" if ready else "REPAIR_ASSIGNED"
                 if grant and grant["request"] == request["sha256"] else request["state"])
        elapsed = completed["seconds"] if completed else max(0, round((consumed_at or time.time()) - request["started_epoch"]))
        rows.append({**request["scope"], "task": request["task"], "state": state,
                     "checks": list(dict.fromkeys(issue.partition(":")[0] for issue in request["issues"])),
                     "seconds": elapsed})
    return rows
