"""Handle watchdog reports using the existing line ledger and fenced recovery recipe."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..common import state_dir
from . import alerts
from .dependency_wait import probe
from .durable import Refused, digest
from .execution_lifecycle import Executions
from .line_progress import observe
from .operations import Intent, operational_authorized
from .queue import Store

HANDOFF_UNITS = {
    "CRE_INTAKE": "forge-cre-observer.service",
    "VERIFY_CAPA": "forge-cre-observer.service",
    "MAINTENANCE": "forge-022-maint-defect.service",
    "DEPLOY_FIX": "forge-owner-autodeploy.service",
    "CHECK_OWNER_CONTROL": "forge-owner-autodeploy.service",
}


def _owner_dir():
    store = os.environ.get("FORGE_WATCHDOG_CAPA_STORE")
    return Path(store).parents[2] / "deployer" if store else None


def _window_frozen(owner):
    return any(os.path.lexists(owner / name) for name in ("WINDOW.json", "FAILED_LATCHED.json"))


@contextmanager
def _owner_write_guard(owner):
    """Share the deployer's lock so ledger writers cannot race a managed stop."""
    if owner is None:
        yield True
        return
    lock = owner / "deploy.lock"
    with NamedTemporaryFile(dir=owner, prefix=".watchdog-lock-", mode="w") as stream:
        # A visible deploy.lock must already contain a PID for the stale-lock check.
        stream.write(str(os.getpid()))
        stream.flush()
        try:
            os.link(stream.name, lock)
        except FileExistsError:
            yield False
            return
        try:
            yield not _window_frozen(owner)
        finally:
            lock.unlink()


def _holders(store):
    with store.tx() as c:
        rows = dict(c.execute("SELECT resource,holder FROM afo_resource_ownership"))
        request = c.execute(
            "SELECT record FROM afo_request_ledger WHERE request_id=? AND job_id=? AND state IN ('UNKNOWN','SENT')",
            (rows.get("generation"), rows.get("inference")),
        ).fetchone()
    return rows.get("inference"), rows.get("generation"), json.loads(request[0]) if request else None


def _recover_terminal(store, intent, epoch, expected_owner, expected_request):
    from ..lrtx import provider_process, stack
    from .provider_recovery import reconcile

    with intent.lock(blocking=False):
        current = intent.read()
        if current["mode"] != "RUNNING" or current["epoch"] != epoch:
            return {"ok": False, "code": "OPERATIONS_START_FENCED"}
        with store.tx() as c:
            controls = dict(c.execute("SELECT key,value FROM afo_control WHERE key IN ('paused','draining')"))
        if any(controls.get(key) == "1" for key in ("paused", "draining")):
            return {"ok": False, "code": "OPERATIONS_START_FENCED"}
        owner, generation, request = _holders(store)
        if owner != expected_owner or generation != expected_request:
            return {"ok": True, "code": "STALL_OWNERSHIP_CHANGED"}
        ex = Executions(store)
        observed = ex.observed_terminal(owner)
        if not observed or observed[0]["resource_lease"] != "HELD":
            return {"ok": False, "code": "NATIVE_TERMINAL_UNPROVEN"}
        if generation:
            instance = (request or {}).get("provider_instance")
            profile = os.environ.get("FORGE_OPERATIONS_PROFILE")
            if not instance or not profile or request.get("provider_instance_sha256") != digest(instance):
                return {"ok": False, "code": "REQUEST_PROVIDER_LIFETIME_UNPROVEN"}
            root = store.path.resolve().parents[2]
            if instance.get("root") != str(root) or instance.get("profile") != profile:
                return {"ok": False, "code": "REQUEST_PROVIDER_SCOPE_CHANGED"}
            # The serving lifetime can have ended since the request went unknown.
            # In that case recover the old ledger without touching its replacement.
            with stack.stack_lock(root):
                if _holders(store)[:2] != (owner, generation):
                    return {"ok": True, "code": "STALL_OWNERSHIP_CHANGED"}
                retire = not provider_process.quiet(instance)
                if retire:
                    if not operational_authorized("restart_local_stack"):
                        return {"ok": False, "code": "PROVIDER_RETIREMENT_NOT_PREAUTHORIZED"}
                    settings = stack.settings(profile)
                    if settings["root"].resolve() != root or stack.serving_instance(settings) != instance:
                        return {"ok": False, "code": "LIVE_PROVIDER_INSTANCE_CHANGED"}
                proof = reconcile(store, owner, instance, retire=retire, fenced_effect=lambda effect: effect())
                if not proof["ok"]:
                    return proof
        result = ex.settle_observed_terminal(owner)
        released = result["resource_lease"] == "RELEASED"
        return {"ok": released, "code": "LINE_CAPACITY_RESTORED" if released else "NATIVE_SETTLEMENT_PENDING",
                "job_id": owner}


def _request_handoff(store, intent, epoch, action, *, owner_locked=False):
    with intent.lock(blocking=False):
        current = intent.read()
        if current["mode"] != "RUNNING" or current["epoch"] != epoch:
            return {"ok": False, "code": "OPERATIONS_START_FENCED"}
        with store.tx() as c:
            controls = dict(c.execute("SELECT key,value FROM afo_control WHERE key IN ('paused','draining')"))
            if any(controls.get(key) == "1" for key in ("paused", "draining")):
                return {"ok": False, "code": "OPERATIONS_START_FENCED"}
            busy = c.execute(
                "SELECT 1 FROM afo_work_orders WHERE tenant_scope='line-local' "
                "AND state IN ('ADMITTED','RUNNING','VALIDATING','WAITING_RECOVERY') LIMIT 1"
            ).fetchone()
        if action in ("MAINTENANCE", "DEPLOY_FIX", "CHECK_OWNER_CONTROL"):
            owner = _owner_dir()
            if ((busy and action != "CHECK_OWNER_CONTROL")
                    or _window_frozen(owner) or (not owner_locked and os.path.lexists(owner / "deploy.lock"))):
                return {"ok": False, "code": "OWNER_LINE_BUSY"}
        unit = HANDOFF_UNITS[action]
        reply = subprocess.run(["systemctl", "--user", "start", "--no-block", unit],
                               capture_output=True, timeout=10)
        submitted = reply.returncode == 0
        # A queued service is a dispatch receipt. The next durable state change proves recovery progress.
        return {"ok": False, "submitted": submitted, "code": "HANDOFF_SUBMITTED" if submitted
                else "HANDOFF_SUBMISSION_FAILED", "unit": unit}


def _maintenance_handoff(row):
    """Use the maintainer's own budget and result ledger to advance the handoff."""
    from ..modelservice.maintenance import MAX_DEFECT_ATTEMPTS, defect_attempts

    owner = _owner_dir()
    path = owner / "maintenance-attempts.json"
    if not path.is_file():
        return row
    if path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("MAINTENANCE_ATTEMPTS_UNAVAILABLE")
    attempts = json.loads(path.read_bytes())
    cid, order = row["capa_id"], row["work_order"]
    tried = defect_attempts(attempts, cid, work_order=order)
    latest = max((record for name, record in attempts.items() if name.startswith("defect:")
                  and isinstance(record, dict) and record.get("work_order") == order),
                 key=lambda record: record.get("started") or "", default={})
    result = latest.get("result") or {}
    if tried["running"]:
        return {**row, "action": None, "code": "CAPA_MAINTENANCE_RUNNING", "started": latest.get("started")}
    if result.get("outcome") == "ELIGIBLE_FOR_OFFLINE_REVIEW" and result.get("proposal_id"):
        state = json.loads((owner / "state.json").read_bytes())
        imported = (state.get("imported") or {}).get(result["proposal_id"]) or {}
        if isinstance(imported, dict) and not imported.get("rejected"):
            return {**row, "action": "DEPLOY_FIX", "code": "CAPA_PROPOSAL_READY"}
    if tried["ran"] >= MAX_DEFECT_ATTEMPTS:
        return {**row, "action": None, "code": "CAPA_MAINTENANCE_ATTEMPTS_EXHAUSTED",
                "attempts": tried["ran"], "last_outcome": result.get("outcome")}
    return row


def _handle_handoffs(store, intent, progress, now, owner_locked):
    observations = []
    probes = {}
    for row in progress.get("handoffs", ()):
        if row["action"] == "MAINTENANCE":
            row = _maintenance_handoff(row)
        action = row["action"]
        if action and action not in probes:
            attempt = probe(store, "watchdog-recovery-handoff", action,
                            lambda: _request_handoff(store, intent, progress["intent_epoch"], action,
                                                     owner_locked=owner_locked),
                            now=now, minimum=120, maximum=900)
            probes[action] = {**(attempt.get("result") or {}), "next_probe": attempt.get("next_probe"),
                              "due": attempt.get("due", False)}
        outcome = {"handoff": probes.get(action), **row}
        if row["code"] == "CAPA_MAINTENANCE_RUNNING":
            observations.append(outcome)
            continue
        key = f"line-recovery-handoff:{row['order_id']}:{row['event_seq']}:{row['capa_state'] or action}:{row['code']}"
        with store.tx() as c:
            notice, delivery = alerts.enqueue(c, key, "ERROR", {"type": "LINE_RECOVERY_WAITING", **outcome}, now=now)
        if delivery in ("new", "rearmed"):
            alerts.deliver(store, adapters={}, notification_ids=(notice,), limit=1)
        observations.append(outcome)
    return observations


def handle(store, intent, progress, *, now=None, owner_locked=False):
    handoffs = _handle_handoffs(store, intent, progress, now, owner_locked)
    if not progress["stalls"]:
        return {"code": progress["code"], **({"handoffs": handoffs} if handoffs else {})}
    owner, generation, _ = _holders(store)
    if owner and Executions(store).observed_terminal(owner):
        attempt = probe(
            store, "line-progress", owner + ":" + (generation or "native"),
            lambda: _recover_terminal(store, intent, progress["intent_epoch"], owner, generation),
            now=now, minimum=120, maximum=900,
        )
        result = attempt.get("result") or {}
        if attempt.get("due") and result.get("ok"):
            return {"code": "RECOVERY_ATTEMPTED", "recovery": result, "handoffs": handoffs}
        recovery = {"code": "RECOVERY_PENDING" if attempt.get("due") else "RECOVERY_COOLDOWN",
                    "recovery": result, "next_probe": attempt.get("next_probe")}
    elif (not owner and os.environ.get("FORGE_WATCHDOG_CAPA_STORE") and not progress.get("active_work")
          and all(stall["state"] in ("SUBMITTED", "QUEUED", "ADMITTED", "WAITING_RECOVERY")
                  for stall in progress["stalls"])):
        attempt = probe(store, "watchdog-recovery-handoff", "CHECK_OWNER_CONTROL",
                        lambda: _request_handoff(store, intent, progress["intent_epoch"], "CHECK_OWNER_CONTROL",
                                                 owner_locked=owner_locked),
                        now=now, minimum=120, maximum=900)
        recovery = {"code": "OWNER_CONTROL_CHECK_PENDING", "recovery": attempt.get("result"),
                    "next_probe": attempt.get("next_probe")}
    else:
        recovery = {"code": "NO_VERIFIED_PROGRESS_RECOVERY", "inference_owner": owner}
    for stall in progress["stalls"]:
        key = "line-progress:" + stall["order_id"] + ":" + str(stall["last_progress"])
        payload = {"type": "LINE_PROGRESS_STALLED", **stall, **recovery}
        with store.tx() as c:
            notice, delivery = alerts.enqueue(c, key, "ERROR", payload, now=now)
        if delivery in ("new", "rearmed"):
            alerts.deliver(store, adapters={}, notification_ids=(notice,), limit=1)
    return {**recovery, **({"handoffs": handoffs} if handoffs else {})}


def supervise(intent, *, idle_seconds, active_seconds):
    owner = _owner_dir()
    progress = observe(intent, idle_seconds=idle_seconds, active_seconds=active_seconds)
    if not progress["stalls"] and not progress.get("handoffs"):
        return {"code": progress["code"]}
    with _owner_write_guard(owner) as writable:
        if not writable:
            return {"code": "OWNER_LEDGER_WRITE_FENCED"}
        if owner is not None:
            progress = observe(intent, idle_seconds=idle_seconds, active_seconds=active_seconds)
        if not progress["stalls"] and not progress.get("handoffs"):
            return {"code": progress["code"]}
        store = Store(state_dir() / "supervisor/line-queue.sqlite3", must_exist=True)
        return handle(store, intent, progress, owner_locked=owner is not None)


def main(argv=None):
    from .host import preflight

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intent", required=True, type=Path)
    parser.add_argument("--idle-progress-age", type=float, default=600)
    parser.add_argument("--active-progress-age", type=float, default=1800)
    args = parser.parse_args(argv)
    if not args.intent.is_absolute() or not preflight()["ok"]:
        print(json.dumps({"code": "RECOVERY_AUTHORITATIVE_VOLUME_OR_INTENT_UNAVAILABLE"}), flush=True)
        return 1
    intent = Intent(args.intent)
    try:
        result = supervise(intent, idle_seconds=args.idle_progress_age, active_seconds=args.active_progress_age)
    except (OSError, sqlite3.Error, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(json.dumps({"code": "RECOVERY_DEFERRED", "reason": getattr(exc, "code", type(exc).__name__)}), flush=True)
        return 1
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
