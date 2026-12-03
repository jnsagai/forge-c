"""Floor panel for the owner-supervised development lane and self-healing (owner 2026-11-07: "do it").

Read-only and model-free. It reads the line queue (SQLite, mode=ro), the guardian heartbeat files' public
status fields and (feature 019) the lineage plan codes of the guardian's last cycle row; it never opens a guardian
record, ticket, socket, intent body or control file, and never writes.
The CRE part reads the 004 CRE store named by FORGE_FLOOR_CRE_DB (the loop10 floor; the Omniverse2 floor has none).
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path

ACTIVE = ("RUNNING", "QUEUED", "ADMITTED", "WAITING_RECOVERY", "VALIDATING")
HEARTBEAT_FIELDS = ("mode", "acceptance", "cycle", "cycle_state", "liveness", "at", "last_cycle_completed_at")
COUNTERS = ("attempts", "jobs", "requests", "tools", "corrections", "charged_tokens")
LIMITS = {"attempts": "max_attempts", "jobs": "max_jobs", "requests": "max_requests", "tools": "max_tools",
          "corrections": "max_corrections", "charged_tokens": "max_tokens"}
GUARDIAN_STALE_S = 180  # the launch guard's own heartbeat limit
LADDER_FIELDS = ("lineage", "tag", "state", "reason", "phase", "wo")
LADDER_TAIL_BYTES = 262144


def _ro(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c


def _guardian(now: float) -> dict:
    intent = os.environ.get("FORGE_FLOOR_OPERATIONS_INTENT") or os.environ.get("FORGE_OPERATIONS_INTENT")
    if not intent:
        return {"available": False, "reason": "NO_OWNER_LANE_ON_THIS_LINE"}
    folder = Path(intent).parent / "owner-supervised-development"
    try:
        beats = sorted(folder.glob("*.heartbeat.json"), key=lambda p: p.stat().st_mtime)
    except OSError:
        beats = []
    if not beats:
        return {"available": False, "reason": "NO_GUARDIAN_HEARTBEAT"}
    try:
        beat = json.loads(beats[-1].read_text()[:4096])
    except (OSError, ValueError):
        return {"available": False, "reason": "HEARTBEAT_UNREADABLE"}
    if not isinstance(beat, dict):
        return {"available": False, "reason": "HEARTBEAT_UNREADABLE"}
    at = beat.get("at")
    age = round(now - float(at)) if isinstance(at, (int, float)) else None
    pid = beat.get("pid")
    alive = isinstance(pid, int) and pid > 0 and Path(f"/proc/{pid}").exists()
    return {"available": True, "record": beats[-1].name[:12], "pid_alive": alive, "age_s": age,
            "fresh": age is not None and 0 <= age < GUARDIAN_STALE_S and alive,
            **{k: beat.get(k) for k in HEARTBEAT_FIELDS if k in beat}}


def _owner_folder() -> Path | None:
    intent = os.environ.get("FORGE_FLOOR_OPERATIONS_INTENT") or os.environ.get("FORGE_OPERATIONS_INTENT")
    return Path(intent).parent / "owner-supervised-development" if intent else None


def _ladder(folder: Path | None) -> dict:
    """Feature 019 (owner 2026-11-09): the driver ladder the line walks by itself - each lineage's plan state from the
    guardian's last cycle row (a bounded tail read; codes and ids only)."""
    try:
        audits = sorted(folder.glob("*.audit.jsonl"), key=lambda p: p.stat().st_mtime) if folder else []
    except OSError:
        audits = []
    if not audits:
        return {"available": False, "reason": "NO_GUARDIAN_CYCLE"}
    try:
        with audits[-1].open("rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - LADDER_TAIL_BYTES))
            row = json.loads([x for x in fh.read().split(b"\n") if x.strip()][-1])
        lins = (row.get("placement") or {}).get("lineages") or []
    except (OSError, ValueError, IndexError, AttributeError):
        return {"available": False, "reason": "GUARDIAN_CYCLE_UNREADABLE"}
    steps = []
    for v in lins:
        if not isinstance(v, dict):
            continue
        x = {k: (str(v[k])[:120] if v.get(k) is not None else None) for k in LADDER_FIELDS}
        x["lineage"] = (x["lineage"] or "").split("/")[-1][:48]
        x["priority"] = v["priority"] if isinstance(v.get("priority"), int) else 0
        steps.append(x)
    steps.sort(key=lambda s: -s["priority"])
    return {"available": True, "cycle": row.get("cycle"), "at": row.get("at"), "steps": steps}


def _mission_lifetime(c: sqlite3.Connection, mission: str, deadline) -> dict:
    """Project the owner receipt from the ledger for display only."""
    from ..afo.durable import digest

    row = c.execute(
        "SELECT record,sha256,kind FROM afo_independent_decisions WHERE decision_id=?",
        ("owner-standing-" + digest(mission),),
    ).fetchone()
    if not row:
        return {"authorization_lifetime": "FINITE", "deadline": deadline}
    try:
        receipt = json.loads(row["record"])
        base = c.execute("SELECT record FROM afo_missions WHERE mission_id=?", (mission,)).fetchone()
        if (row["kind"] == "OWNER_STANDING_OPERATING_AUTHORITY"
                and isinstance(receipt, dict) and digest(receipt) == row["sha256"]
                and receipt.get("schema") == "forge-c/owner-standing-authority/1"
                and receipt.get("mission_id") == mission
                and receipt.get("initial_record_sha256") == digest(json.loads(base["record"]))
                and receipt.get("previous_deadline") == deadline
                and receipt.get("authorization_lifetime") == "UNTIL_OWNER_STOP"):
            return {"authorization_lifetime": "UNTIL_OWNER_STOP", "deadline": None}
    except (ValueError, TypeError):
        pass
    return {"authorization_lifetime": "UNKNOWN", "deadline": None}


def _mission(c: sqlite3.Connection) -> dict | None:
    rows = []
    for r in c.execute("SELECT mission_id, record FROM afo_missions"):
        try:
            rec = json.loads(r["record"])
        except ValueError:
            continue
        rows.append((str(rec.get("created_at") or ""), r["mission_id"], rec))
    if not rows:
        return None
    _, mission, record = max(rows, key=lambda row: row[:2])
    from ..afo.mission_capacity import effective as capacity_effective
    from ..afo.mission_deadline import effective as deadline_effective
    from ..afo.mission_ledger import MissionLedger

    # The dashboard projects the ledger receipt without reading private authority files.
    effective = capacity_effective(c, record, deadline_effective(c, record))
    limits = effective.get("limits") or {}
    usage = MissionLedger._usage(c, mission)
    return {"mission_id": mission, "lineage": record.get("lineage"),
            **_mission_lifetime(c, mission, limits.get("deadline")),
            "used": {k: usage.get(k) for k in COUNTERS},
            "limits": {k: limits.get(LIMITS[k]) for k in COUNTERS},
            "usage_unknown": usage.get("usage_unknown")}


def _planner(c: sqlite3.Connection, limit: int = 6) -> list[dict]:
    out = []
    rows = c.execute("SELECT j.record, o.request_id, o.state AS order_state, o.terminal_reason FROM afo_local_agent_jobs j "
                     "LEFT JOIN afo_work_orders o ON o.order_id = j.order_id WHERE j.role = ? ORDER BY j.rowid DESC LIMIT ?",
                     ("afo-recovery-planner", limit)).fetchall()
    for r in rows:
        try:
            job = json.loads(r["record"])
        except ValueError:
            continue
        decision = None
        rid = job.get("receipt_id")
        if rid:
            rec = c.execute("SELECT record FROM afo_completion_receipts WHERE receipt_id = ? ORDER BY revision DESC LIMIT 1",
                            (rid,)).fetchone()
            if rec:
                decision = json.loads(rec["record"]).get("decision")
        out.append({"order": r["request_id"], "job_state": job.get("state"), "decision": decision,
                    "created": job.get("created_epoch"), "order_state": r["order_state"],
                    "order_reason": (r["terminal_reason"] or "")[:120]})
    return out


def owner_lane(now: float | None = None, store: Path | None = None) -> dict:
    """The lane's allowance, guardian, line control and self-healing activity, or why it is unavailable."""
    now = now or time.time()
    guardian = _guardian(now)
    if store is None:
        from .progress_api import state_root

        store = state_root() / "supervisor/line-queue.sqlite3"
    if not store.is_file():
        return {"available": False, "reason": "NO_LINE_QUEUE", "guardian": guardian}
    try:
        c = _ro(store)
        try:
            c.execute("BEGIN")
            paused = c.execute("SELECT value FROM afo_control WHERE key = 'paused'").fetchone()
            active = [dict(wo=r["request_id"], state=r["state"]) for r in c.execute(
                f"SELECT request_id, state FROM afo_work_orders WHERE state IN ({','.join('?' * len(ACTIVE))})",  # noqa: S608
                ACTIVE)]
            proposals = {r["status"]: r["n"] for r in c.execute(
                "SELECT status, COUNT(*) AS n FROM afo_maintainer_proposals GROUP BY status")}
            body = {"available": True, "schema": "forge-c/floor-owner-lane/1", "guardian": guardian,
                    "paused": (paused["value"] == "1") if paused else None, "active_orders": active,
                    "mission": _mission(c), "planner": _planner(c), "maintainer_proposals": proposals,
                    "ladder": _ladder(_owner_folder())}
        finally:
            c.close()
    except (sqlite3.Error, OSError, ValueError, KeyError) as exc:
        return {"available": False, "reason": "LINE_QUEUE_UNREADABLE:" + type(exc).__name__, "guardian": guardian}
    return body


def cre(db: str | None = None, limit: int = 8) -> dict:
    """Recent CAPAs and promotion decisions of the 004 CRE store, when this floor has one."""
    db = db or os.environ.get("FORGE_FLOOR_CRE_DB")
    if not db:
        return {"available": False, "reason": "NO_CRE_STORE_ON_THIS_FLOOR"}
    path = Path(db)
    if not path.is_file():
        return {"available": False, "reason": "CRE_STORE_MISSING"}
    try:
        c = _ro(path)
        try:
            capas = [{"capa": r["capa_id"], "state": r["state"], "cause": r["root_cause_status"], "at": r["updated_at"]}
                     for r in c.execute("SELECT capa_id, state, root_cause_status, updated_at FROM cre_capa "
                                        "ORDER BY updated_at DESC LIMIT ?", (limit,))]
            decisions = [{"id": r["decision_id"], "decision": r["decision"], "candidate": (r["candidate"] or "")[:12],
                          "baseline": (r["baseline"] or "")[:12], "at": r["at"]}
                         for r in c.execute("SELECT decision_id, candidate, baseline, decision, at FROM "
                                            "cre_promotion_decisions ORDER BY at DESC LIMIT ?", (limit,))]
            history = _cre_history(c)
        finally:
            c.close()
    except (sqlite3.Error, OSError) as exc:
        return {"available": False, "reason": "CRE_STORE_UNREADABLE:" + type(exc).__name__}
    return {"available": True, "capas": capas, "decisions": decisions, "history": history}


# Owner 2026-11-10/11 (live, human-friendly supervisor updates): what the factory's own CRE observer did - a problem
# report it opened by rule, a fix confirmed by clean runs, a problem that came back - grouped per minute and state so a
# bulk evaluation is one sentence. CAPA ids, states and times only.
CRE_STORY_STATES = ("OPEN", "EFFECTIVENESS_OBSERVING", "EFFECTIVE", "REOPENED")


def _cre_history(c: sqlite3.Connection, limit: int = 20) -> list[dict]:
    try:
        rows = c.execute("SELECT capa_id, to_state, at, reason FROM cre_capa_history WHERE to_state IN (?,?,?,?) "
                         "ORDER BY at DESC LIMIT 400", CRE_STORY_STATES).fetchall()
    except sqlite3.Error:
        return []
    groups: dict[tuple, dict] = {}
    for r in rows:
        rule = r["to_state"] == "OPEN" and str(r["reason"] or "").startswith("rule-opened")
        key = (r["to_state"], str(r["at"])[:16], rule)
        g = groups.setdefault(key, {"at": r["at"], "to": r["to_state"], "rule": rule, "capas": []})
        if r["capa_id"] not in g["capas"]:
            g["capas"].append(r["capa_id"])
    return sorted(groups.values(), key=lambda g: g["at"], reverse=True)[:limit]


# Owner 2026-11-08 ("a log and trace about what is going on ... human readable, not so much technical"): the self-healing
# deployer's own actions (fix checked, installed, guardian recovered, rolled back) for the floor's plain-language story.
# Whitelisted events and fields only: never the raw `out`/`error` text, packages, tickets or unit identities.
DEPLOYER_EVENTS = ("gate", "prepared", "hold", "deferred", "deployed", "failed", "rollback_begin", "rolled_back",
                   "rollback_failed", "crash_recovery_begin", "recovered", "crash_recovery_failed",
                   "recovered_guardian_died", "aborted_line_restored", "imported", "import_rejected", "latch_retry",
                   "operator_latch_cleared")
# Owner 2026-11-10 ("when the supervisor is acting ... short sentences updating me what the supervisor is doing on a real
# time, human friendly"): the steps in between are told too, so an install, a guardian restart, a stack repair or a
# maintenance pause can be followed while it happens. Same rule: whitelisted fields only.
DEPLOYER_STEPS = ("close_unlaunched", "captured", "stop", "window_stop", "stop_busy_retry", "start",
                  "failed_candidate_cleared", "stack_wedge_observed", "stack_wedge_cleared", "stack_wedge_lease_held",
                  "stack_repair_start", "stack_repair_done", "stack_repair_refused", "stack_repair_limit",
                  "window_prepared", "window_released", "window_restored", "window_release_failed",
                  "window_restore_failed", "window_abandoned", "crash_settlement", "crash_retirement",
                  "recovery_started", "host_resource", "host_critical_skip")
DEPLOYER_EVENTS = DEPLOYER_EVENTS + DEPLOYER_STEPS
_GATE_RESULT = re.compile(r"\b(ELIGIBLE_FOR_OFFLINE_REVIEW|REJECTED|QUARANTINED|INCONCLUSIVE)\b")
_CODE = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b")
_SUBJECTS: dict[str, str | None] = {}


def _subject(sha: str, repo: str | None) -> str | None:
    """The commit's one-line subject from the deployer's repository (cached; None when unknown)."""
    if not repo or not re.fullmatch(r"[0-9a-f]{7,40}", sha or ""):
        return None
    if sha not in _SUBJECTS:
        try:
            r = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%s", sha], capture_output=True, text=True,
                               timeout=3, check=False)
            _SUBJECTS[sha] = r.stdout.strip()[:140] if r.returncode == 0 and r.stdout.strip() else None
        except (OSError, subprocess.SubprocessError):
            return None
    return _SUBJECTS[sha]


def deployer(path: str | None = None, repo: str | None = None, limit: int = 80, tail_bytes: int = 262144) -> dict:
    """The newest self-healing deployer events (FORGE_FLOOR_DEPLOYER_LOG), reduced to plain public facts."""
    path = path or os.environ.get("FORGE_FLOOR_DEPLOYER_LOG")
    repo = repo or os.environ.get("FORGE_FLOOR_DEPLOYER_REPO")
    if not path:
        return {"available": False, "reason": "NO_DEPLOYER_ON_THIS_FLOOR"}
    p = Path(path)
    try:
        size = p.stat().st_size
        with p.open("rb") as f:
            f.seek(max(0, size - tail_bytes))
            lines = f.read().decode("utf-8", "replace").splitlines()
        if size > tail_bytes:
            lines = lines[1:]  # the first line of a tail read is partial
    except OSError:
        return {"available": False, "reason": "DEPLOYER_LOG_UNREADABLE"}
    events, pending = [], None
    for line in lines:
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if not isinstance(x, dict) or x.get("event") not in DEPLOYER_EVENTS:
            continue
        ev = x["event"]
        cand = x.get("candidate") or x.get("failed") or x.get("target") or x.get("live") or x.get("commit")
        if ev == "prepared":
            pending = cand
        if ev in ("hold", "deferred") and not cand:
            cand = pending
        text = " ".join(str(x.get(k) or "") for k in ("out", "error", "reason"))
        item = {"at": x.get("at"), "event": ev}
        if isinstance(cand, str) and re.fullmatch(r"[0-9a-f]{7,40}", cand):
            item["commit"] = cand[:8]
            item["subject"] = _subject(cand, repo)
        if ev == "gate":
            m = _GATE_RESULT.search(text)
            item["result"] = m.group(1) if m else ("RUN_FAILED" if x.get("rc") else None)
        elif ev in ("deferred", "failed", "crash_recovery_failed", "rollback_failed", "import_rejected",
                    "recovered_guardian_died", "aborted_line_restored", "stack_repair_refused",
                    "window_release_failed", "window_restore_failed", "window_abandoned"):
            m = _CODE.search(text)
            item["code"] = m.group(1)[:48] if m else None
        if ev in ("stop", "window_stop", "stop_busy_retry") and isinstance(x.get("attempt"), int):
            item["attempt"] = x["attempt"]
        if ev == "host_resource":
            item["status"] = x.get("status") if x.get("status") in ("OK", "WARN", "CRIT") else None
            item["low"] = [{"path": str(v.get("path"))[:40], "free_gb": v.get("free_gb")} for v in x.get("volumes") or []
                           if isinstance(v, dict) and v.get("status") in ("WARN", "CRIT")][:4]
        if ev == "recovered" and isinstance(x.get("crashed"), str):
            item["crashed"] = x["crashed"][:8]
        events.append(item)
    return {"available": True, "events": events[-limit:]}
