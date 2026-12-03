"""Allowlisted, read-only summary of the configured maintenance dispatch receipt."""
import json
import re
from pathlib import Path

STATES = {"QUEUED", "WAITING", "DISPATCHED", "RECONCILIATION_REQUIRED", "BLOCKED", "FINISHED"}
NEXT = {
    "QUEUED": "Check for a safe maintenance window.",
    "DISPATCHED": "Monitor the maintenance window and the independent repair check.",
    "BLOCKED": "Review the bound case and its current factory revision.",
    "RECONCILIATION_REQUIRED": "Reconcile the recorded window before dispatching again.",
}
OUTCOMES = {
    "ELIGIBLE_FOR_OFFLINE_REVIEW": "Check the independent promotion and the targeted TIM checks.",
    "NO_SUBMISSION": "Review the maintainer run for the missing repair receipt.",
    "REJECTED": "Review the independent reproducer result.",
}


def token(value):
    if isinstance(value, str) and len(value) <= 140 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:=+\-]*", value):
        return value
    return None


def observe(path):
    if not path:
        return None
    try:
        target = Path(path)
        if target.is_symlink() or target.stat().st_size > 4096:
            return None
        row = json.loads(target.read_bytes())
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(row, dict):
        return None
    state = token(row.get("state"))
    if state not in STATES:
        return None
    names = ("order", "capa", "proposal_id", "model", "state", "window_outcome", "maintenance_outcome")
    result = {name: token(row.get(name)) for name in names}
    raw_reason = row.get("reason")
    reason = token(raw_reason) or (token(raw_reason.partition(":")[0]) if isinstance(raw_reason, str) else None)
    if state == "WAITING":
        next_action = ("Wait for the active order to release the GPU." if (reason or "").startswith("ORDERS_ACTIVE:")
                       else "Wait for Omniverse to report a safe maintenance window.")
    elif state == "FINISHED":
        next_action = OUTCOMES.get(result["maintenance_outcome"], "Review the recorded maintenance window result.")
    else:
        next_action = NEXT[state]
    return {**result, "reason": reason, "next_action": next_action}
