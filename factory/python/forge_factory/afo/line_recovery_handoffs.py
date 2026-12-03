"""Read authoritative recovery waits for the current attempt of each line series."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

MAX_ROWS = 128
ORDER = re.compile(r"(WO-[A-Z0-9]+-SWE[1-6]-([A-Z0-9]+)-\d{8}-L\d+)[A-Z]{0,2}")
FAILURE = re.compile(r"PHASE_VERDICT:NO:(SWE\.[1-6]):([A-Z_]+):([A-Z_]+)(?::.*)?")
TERMINAL_RECOVERY = ("UNKNOWN_NOT_RECOVERABLE_BY_AFO", "MAINTENANCE_BLOCKED")
TYPED_HANDOFF = frozenset({"INSPECTOR_CHECK_RETRY_EXHAUSTED", "LRTX_REPAIR_STUCK",
                           "SWE1_NO_VERIFIED_PROGRESS", "PRODUCT_ROLE_TRIAL_CONFIGURATION_UNDECLARED"})
CASE_ACTIONS = {
    "OPEN": "MAINTENANCE", "TRIAGED": "MAINTENANCE", "REOPENED": "MAINTENANCE",
    "REPRODUCER_PENDING": "VERIFY_CAPA", "CAUSE_VERIFIED": "VERIFY_CAPA",
    "FIX_CANDIDATE": "DEPLOY_FIX", "PREVENTION_TESTED": "VERIFY_CAPA",
}


def readonly(path: Path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"RECOVERY_AUTHORITY_UNAVAILABLE:{path.name}")
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1))


def factory_failure_key(work_order: str, reason: str) -> str | None:
    """Only deterministic typed failures can bridge an unknown classification into factory triage."""
    order, failure = ORDER.fullmatch(work_order), FAILURE.fullmatch(reason or "")
    if not order or not failure:
        return None
    phase, classification, code = failure.groups()
    if work_order.split("-")[2] != phase.replace(".", ""):
        return None
    if classification == "FACTORY_DEFECT" or (classification == "UNKNOWN" and code in TYPED_HANDOFF):
        return f"WORK|{order[2]}|{phase}|FACTORY_DEFECT|{code}"
    return None


def terminal_orders(db, *, now: float, idle_seconds: float) -> list[dict]:
    """A later order in the same series supersedes the older blocked order, even while still queued."""
    rows = db.execute(
        "SELECT w.order_id,w.request_id,b.seq,b.occurred_utc,r.record,w.envelope,w.terminal_reason "
        "FROM afo_work_orders w JOIN afo_lifecycle_events b ON b.seq="
        " (SELECT max(e.seq) FROM afo_lifecycle_events e WHERE e.order_id=w.order_id AND e.type='afo.state_blocked') "
        "LEFT JOIN afo_lifecycle_events r ON r.seq="
        " (SELECT max(e.seq) FROM afo_lifecycle_events e WHERE e.order_id=w.order_id "
        " AND e.type='afo.state_waiting_recovery' AND e.seq<b.seq) "
        "WHERE w.tenant_scope='line-local' AND w.state='BLOCKED' AND w.terminal_reason IN (?,?) "
        "ORDER BY b.seq DESC LIMIT ?", (*TERMINAL_RECOVERY, MAX_ROWS),
    ).fetchall()
    results = []
    for oid, wo, seq, occurred, recovery, envelope, terminal in rows:
        family = ORDER.fullmatch(wo)
        if not family:
            continue
        newest = db.execute(
            "SELECT request_id FROM afo_work_orders WHERE tenant_scope='line-local' "
            "AND (request_id=? OR request_id GLOB ? OR request_id GLOB ?) "
            "ORDER BY created_epoch DESC,length(request_id) DESC,request_id DESC LIMIT 1",
            (family[1], family[1] + "[A-Z]", family[1] + "[A-Z][A-Z]"),
        ).fetchone()
        at = datetime.fromisoformat(occurred).timestamp()
        if not newest or newest[0] != wo or now - at < idle_seconds:
            continue
        raw = json.loads(recovery or "{}").get("payload", {}).get("reason") or ""
        key = factory_failure_key(wo, raw)
        results.append({"order_id": oid, "work_order": wo, "state": "BLOCKED", "event_seq": seq,
                        "last_progress": at, "age_s": int(now - at), "work_reason": raw,
                        "terminal": terminal, "failure_key": key,
                        "revision": json.loads(envelope or "{}").get("git_revision")})
    return results


def _case(db, work_order, failure_key):
    part = ORDER.fullmatch(work_order)[2]
    phase = work_order.split("-")[2].replace("SWE", "SWE.")
    fallback = f"WORK|{part}|{phase}|FACTORY_DEFECT|%" if not failure_key else failure_key
    found = db.execute(
        "SELECT c.capa_id,c.state FROM cre_capa_links w JOIN cre_capa c ON c.capa_id=w.capa_id "
        "JOIN cre_capa_links k ON k.capa_id=c.capa_id AND k.kind='FAILURE_KEY' "
        "WHERE w.kind='WORK_ORDER' AND w.ref=? "
        "AND ((? IS NOT NULL AND k.ref=?) OR (? IS NULL AND k.ref LIKE ?)) "
        "ORDER BY c.capa_id DESC LIMIT 1", (work_order, failure_key, failure_key, failure_key, fallback),
    ).fetchone()
    return found or (None, None)


def handoffs(db, owner_path: Path, *, now: float, idle_seconds: float, qualified) -> list[dict]:
    orders = terminal_orders(db, now=now, idle_seconds=idle_seconds)
    if not orders:
        return []
    with readonly(owner_path) as owner:
        results = []
        for order in orders:
            key = order["failure_key"]
            cid, state = _case(owner, order["work_order"], key)
            if state in ("EFFECTIVENESS_OBSERVING", "EFFECTIVE"):
                if qualified(owner, cid, order["revision"]):
                    continue
                action = "VERIFY_CAPA"
            else:
                action = CASE_ACTIONS.get(state) if cid else ("CRE_INTAKE" if key else None)
            results.append({**order, "capa_id": cid, "capa_state": state, "action": action,
                            "code": "CAPA_HANDOFF_PENDING" if action else "RECOVERY_NEEDS_DIAGNOSIS"})
        return results
