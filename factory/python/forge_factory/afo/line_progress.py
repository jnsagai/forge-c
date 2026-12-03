"""Model-free progress observations for the local line's authoritative queue."""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import datetime
from itertools import islice
from pathlib import Path

from ..common import state_dir

MAX_ORDERS = 32
ACTIVE = ("SUBMITTED", "QUEUED", "ADMITTED", "RUNNING", "VALIDATING", "WAITING_RECOVERY")
IN_FLIGHT = {"RUNNING", "VALIDATING"}


def _activity(workspace: Path, now: float) -> float:
    if not workspace.is_dir():
        return 0
    files = [
        workspace / name
        for name in ("manifest.json", "fabro_run_id", "gates/gate-log.jsonl", "package.json")
    ]
    for pattern in ("lrtx/*/visit-state.json", "lrtx/*/*/visit-state.json", "lrtx/*/phase1/verdicts.jsonl",
                    "lrtx/*/phase1/reworks.jsonl", "tool-progress/*"):
        files.extend(islice(workspace.glob(pattern), 512))
    latest = 0.0
    for path in files:
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            continue
        if path.is_file() and mtime <= now:
            latest = max(latest, mtime)
    return latest


def _recovery_handoffs(db, now, idle_seconds):
    owner_store = os.environ.get("FORGE_WATCHDOG_CAPA_STORE")
    if not owner_store:
        return []
    from .line_recovery_handoffs import handoffs
    from .line_verified_causes import FactoryRetryGate

    owner = Path(owner_store).parents[2]
    live = None

    def qualified(conn, cid, failed):
        nonlocal live
        if live is None:
            path = owner / "deployer/state.json"
            if path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
                raise ValueError("RECOVERY_DEPLOY_STATE_UNAVAILABLE")
            live = json.loads(path.read_bytes())["live"]["commit"]

        def includes(fix, target):
            result = subprocess.run(
                ["git", "-C", str(owner / "repo.git"), "merge-base", "--is-ancestor", fix, target],
                capture_output=True, timeout=5,
            )
            if result.returncode not in (0, 1):
                raise ValueError("RECOVERY_REVISION_UNAVAILABLE")
            return result.returncode == 0

        return FactoryRetryGate(Path(owner_store), includes)._qualified(conn, cid, failed, live)

    waits = handoffs(db, Path(owner_store), now=now, idle_seconds=idle_seconds, qualified=qualified)
    path = owner / "deployer/WINDOW.json"
    if path.is_file():
        if path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("RECOVERY_WINDOW_STATE_UNAVAILABLE")
        window = json.loads(path.read_bytes())
        deadline = float(window["deadline"])
        if now >= deadline:
            waits.append({"order_id": window["id"], "work_order": None, "state": "WINDOW",
                          "event_seq": window["id"], "last_progress": deadline, "age_s": int(now - deadline),
                          "capa_id": None, "capa_state": None, "code": "OWNER_WINDOW_OVERRUN",
                          "action": "CHECK_WINDOW_RESTORE"})
    return waits


def observe(intent, *, idle_seconds=600, active_seconds=1800, now=None) -> dict:
    """Assess work due now, ignoring deliberate stops, pauses and scheduled waits."""
    if not all(type(n) in (float, int) and math.isfinite(n) and n > 0 for n in (idle_seconds, active_seconds)):
        raise ValueError("LINE_PROGRESS_INTERVAL_INVALID")
    record = intent.read()
    if record["mode"] != "RUNNING":
        return {"code": "LINE_PROGRESS_SUSPENDED", "intent": record["mode"], "stalls": []}
    now = time.time() if now is None else now
    root = state_dir()
    path = root / "supervisor/line-queue.sqlite3"
    if path.is_symlink() or not path.is_file():
        return {"code": "LINE_PROGRESS_UNAVAILABLE", "stalls": []}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN")
        controls = dict(c.execute("SELECT key,value FROM afo_control WHERE key IN ('paused','draining')"))
        if any(controls.get(key) == "1" for key in ("paused", "draining")):
            return {"code": "LINE_PROGRESS_SUSPENDED", "intent": "QUEUE_PAUSED_OR_DRAINING", "stalls": []}
        marks = ",".join("?" for _ in ACTIVE)
        orders = c.execute(
            f"SELECT order_id,request_id,state,created_epoch,not_before_epoch FROM afo_work_orders"
            f" WHERE tenant_scope='line-local' AND state IN ({marks})"
            " AND not_before_epoch<=? ORDER BY"
            " CASE WHEN state IN ('RUNNING','VALIDATING','WAITING_RECOVERY') THEN 0 ELSE 1 END,"
            " created_epoch,order_id LIMIT ?",  # fixed predicates
            (*ACTIVE, now, MAX_ORDERS + 1),
        ).fetchall()
        work = []
        for order in orders[:MAX_ORDERS]:
            command = c.execute(
                "SELECT command_id,retry_not_before_epoch FROM afo_commands_outbox WHERE order_id=?"
                " AND kind IN ('REPLAN','FABRO_LAUNCH') AND state IN ('PENDING','DISPATCHED','UNKNOWN')"
                " ORDER BY created_utc DESC,command_id DESC LIMIT 1", (order["order_id"],),
            ).fetchone()
            retry_due = (command["retry_not_before_epoch"] or 0) if command else 0
            due = max(order["not_before_epoch"], retry_due)
            if due > now:
                continue
            event = c.execute(
                "SELECT occurred_utc FROM afo_lifecycle_events WHERE order_id=? AND type IN"
                " ('afo.state_submitted','afo.state_queued','afo.state_admitted','afo.state_running',"
                " 'afo.state_waiting_recovery','afo.state_validating','afo.attempt_running',"
                " 'afo.attempt_succeeded','afo.attempt_failed','afo.command_replan','afo.command_fabro_launch',"
                " 'afo.plan_validated')"
                " ORDER BY seq DESC LIMIT 1", (order["order_id"],),
            ).fetchone()
            latest = datetime.fromisoformat(event[0]).timestamp() if event else order["created_epoch"]
            work.append((dict(order), max(latest, due), command["command_id"] if command else None))
        handoffs = _recovery_handoffs(c, now, idle_seconds)
    stalls = []
    active_progress = False
    for order, latest, command in work:
        wo = order["request_id"]
        if order["state"] in IN_FLIGHT and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", wo):
            latest = max(latest, _activity(root / "workorders" / wo / "workspace/.forge-run", now))
        limit = active_seconds if order["state"] in IN_FLIGHT else idle_seconds
        if now - latest >= limit:
            stalls.append({"order_id": order["order_id"], "work_order": wo, "state": order["state"],
                           "command_id": command, "last_progress": latest, "age_s": int(now - latest)})
        elif order["state"] in IN_FLIGHT:
            active_progress = True
    if active_progress:
        stalls = [stall for stall in stalls if stall["state"] not in ("SUBMITTED", "QUEUED")]
    code = ("LINE_PROGRESS_STALLED" if stalls else "LINE_RECOVERY_WAITING" if handoffs
            else "LINE_PROGRESSING" if work else "LINE_IDLE")
    return {"code": code, "stalls": stalls, "handoffs": handoffs, "intent_epoch": record["epoch"], "sampled_orders": len(work),
            "active_work": any(order["state"] in IN_FLIGHT for order, _, _ in work),
            "sample_limited": len(orders) > MAX_ORDERS}
