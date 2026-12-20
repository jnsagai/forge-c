"""Read-only staged SWE.4 floor projection from the admitted inventory and sealed evidence."""

import re
from pathlib import Path

from ..common import sha256_file
from .progress_api import _ts
from .swe2_acceptance import identity, read

PHASE = "SWE.4"
ORDER_SCHEMA = "forge-c/swe4-staged-order/1"
STATUS_SCHEMA = "forge-c/swe4-staged-status/1"
RECEIPT_SCHEMA = "forge-c/swe4-stage-receipt/1"
STAGES = (
    "prepare", "strategy", "specification", "specification_review", "implementation",
    "implementation_review", "execution", "static_verification", "coverage_closure", "final_verification",
)
TERMINAL = {"PASS", "PASS_WITH_OPEN_FINDINGS"}
SAFE_SCOPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def sealed_path(root, relative):
    path = Path(relative)
    if root.is_symlink() or path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError("SWE4_FLOOR_UNBOUND_PATH")
    resolved = root
    for part in path.parts:
        resolved = resolved / part
        if resolved.is_symlink():
            raise ValueError("SWE4_FLOOR_UNBOUND_PATH")
    return resolved


def order_record(root):
    order = read(sealed_path(root, "order.json"))
    if (order["schema"] != ORDER_SCHEMA or order["work_order"] != root.parent.name
            or identity({k: v for k, v in order.items() if k != "order_sha256"}) != order["order_sha256"]
            or tuple(stage["id"] for stage in order["stages"]) != STAGES):
        raise ValueError("SWE4_FLOOR_UNBOUND_ORDER")
    for stage in order["stages"]:
        scopes = stage["scope_ids"]
        if (not isinstance(scopes, list) or not scopes or len(scopes) != len(set(scopes))
                or any(not isinstance(scope, str) or not SAFE_SCOPE.fullmatch(scope) for scope in scopes)
                or any(not isinstance(stage[key], str) or not stage[key] for key in ("name", "unit"))):
            raise ValueError("SWE4_FLOOR_INVALID_SCOPE")
    return order


def status_record(root, order):
    path = sealed_path(root, "status.json")
    if not path.is_file():
        return None
    status = read(path)
    if (status["schema"] != STATUS_SCHEMA or status["work_order"] != order["work_order"]
            or status["order"] != order["order_sha256"] or status["stage"] not in STAGES
            or status["state"] not in {"RUNNING", "BLOCKED", *TERMINAL} or not _ts(status["at"])
            or (status["state"] in TERMINAL and status["stage"] != STAGES[-1])):
        raise ValueError("SWE4_FLOOR_UNBOUND_STATUS")
    return status


def scope_receipt(root, order, stage, scope):
    """Return the verdict and whether expected evidence is unreadable."""
    relative = f"evidence/{stage}/{scope}.json"
    try:
        path = sealed_path(root, relative)
        if not path.is_file():
            return None, False
        receipt = read(path)
        if (receipt["schema"] != RECEIPT_SCHEMA or receipt["order"] != order["order_sha256"]
                or receipt["stage"] != stage or receipt["scope"] != scope
                or receipt["status"] not in {"PASS", "FAIL", "BLOCKED"}
                or identity({k: v for k, v in receipt.items() if k != "receipt_sha256"}) != receipt["receipt_sha256"]):
            raise ValueError("SWE4_FLOOR_UNBOUND_RECEIPT")
        evidence_path = sealed_path(root, receipt["evidence"])
        if evidence_path == path or not evidence_path.is_file() or sha256_file(evidence_path) != receipt["evidence_sha256"]:
            raise ValueError("SWE4_FLOOR_UNBOUND_EVIDENCE")
        return receipt["status"], False
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None, True


def count_field(record, key):
    value = record.get(key)
    return value if type(value) is int and value >= 0 else None


def final_handoff(root):
    from .swe4_staged import verified_handoff

    return verified_handoff(root.parent)


def stage_summary(root, order, stage):
    counts = {"PASS": 0, "FAIL": 0, "BLOCKED": 0, "unavailable": 0}
    for scope in stage["scope_ids"]:
        verdict, unavailable = scope_receipt(root, order, stage["id"], scope)
        if unavailable:
            counts["unavailable"] += 1
        elif verdict:
            counts[verdict] += 1
    return counts


def view(root, shift_start, focus):
    root = Path(root)
    order = order_record(root)
    status = status_record(root, order)
    wo = order["work_order"]
    created = _ts(order.get("created_at"))
    touched = _ts(status["at"]) if status else created
    if (touched or 0) < shift_start and (not focus or not wo.endswith(focus)):
        return None
    summaries = [stage_summary(root, order, stage) for stage in order["stages"]]
    all_pass = all(counts["PASS"] == len(stage["scope_ids"])
                   for stage, counts in zip(order["stages"], summaries, strict=True))
    state = status["state"] if status else None
    terminal = state in TERMINAL
    final = final_handoff(root) if terminal and all_pass else None
    accepted = bool(final and final.get("status") == state)
    stopped = state == "BLOCKED" or (terminal and not accepted)
    production_state = "DONE" if accepted else "STOPPED" if stopped else "RUNNING" if status else "UNKNOWN"
    reworks = count_field(status or {}, "reworks")
    reason = (status or {}).get("reason")
    if terminal and not accepted:
        reason = "Final acceptance evidence unavailable or incomplete"
    current_stage = status["stage"] if status else None
    cells = []
    for stage, counts in zip(order["stages"], summaries, strict=True):
        key, total = stage["id"], len(stage["scope_ids"])
        passed, failed, blocked = counts["PASS"], counts["FAIL"], counts["BLOCKED"]
        judged = passed + failed + blocked
        current = key == current_stage
        working = current and production_state == "RUNNING"
        complete = passed == total and (key != STAGES[-1] or accepted)
        if current and stopped:
            cell_state = "stopped"
        elif working:
            cell_state = "rework" if reworks and (failed or blocked) else "working"
        elif complete:
            cell_state = "done"
        else:
            cell_state = "stopped" if failed or blocked else "waiting"
        counters = [["Judged", f"{judged}/{total}"], ["Passed", passed], ["Failed", failed], ["Blocked", blocked]]
        if counts["unavailable"]:
            counters.append(["Evidence unavailable", counts["unavailable"]])
        if current and reworks is not None:
            counters.append(["Reworks", reworks])
        if key == STAGES[-1] and accepted and state == "PASS_WITH_OPEN_FINDINGS":
            counters.append(["Disposition", state])
            findings = final.get("open_findings")
            if isinstance(findings, list):
                counters.append(["Open findings", len(findings)])
        scope = (status or {}).get("scope") if current else None
        cells.append({
            "id": "swe4-" + key,
            "name": stage["name"],
            "tag": "Staged unit verification",
            "state": cell_state,
            "current": working,
            "job": scope if isinstance(scope, str) and scope in stage["scope_ids"] else stage["name"] if working else None,
            "why": reason if current and stopped else None,
            "what": status["at"] if current else None,
            "bar": {"kind": "measured", "done": passed, "total": total, "unit": stage["unit"], "running": working},
            "counters": counters,
        })
    inspected = all(counts["PASS"] + counts["FAIL"] == len(stage["scope_ids"])
                    for stage, counts in zip(order["stages"], summaries, strict=True)
                    if stage["id"] in {"specification_review", "implementation_review"})
    phase = {"carried": False, "passed": accepted, "inspections": ["INSPECTED"] if inspected else [],
             "first_pass": accepted and reworks == 0, "last": touched, "reworks": reworks or 0,
             "calls": 0, "out_tokens": 0, "model_s": 0, "frozen": 0, "rejected": 0,
             "blocked": reason or state if stopped else None}
    return {"wo": wo, "part": order.get("title") or order.get("display_title") or "SWE.4 staged unit verification",
            "target": PHASE, "at": PHASE, "created": created, "newest": touched, "state": production_state,
            "note": reason or state or "Waiting for staged status", "active": None, "node": None,
            "phases": {PHASE: phase}, "swe4_cells": cells}
