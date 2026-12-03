"""Model-free external Line Conductor health and existing Intent-fenced recovery.

No automatic policy activation or intent initialization. A restart requires the existing CRE preauthorization,
an authenticated RUNNING/PAUSED/DRAINING intent, healthy authoritative data volume and enabled failed unit.
The existing persistent cooldown and effect/intent serialization own every start. Explicit stop is respected.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import subprocess
import time
from pathlib import Path

from .operations import Intent

UNIT = "forge-line-conductor-local.service"
PROGRESS_SUPERVISOR_UNIT = "forge-line-progress-supervisor-local.service"
OWNER_RESTORE_UNIT = "forge-owner-autodeploy.service"
PROVIDER_RESTORE_UNIT = "forge-line-provider-restore-local.service"


def unit_state():
    result = subprocess.run(["systemctl", "--user", "show", UNIT,
        "--property=ActiveState,SubState,MainPID,Result,UnitFileState,Job"],
        capture_output=True, text=True, timeout=10)
    if result.returncode:
        return {}
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def check(max_age=180, *, now=None, heartbeat=None, probe=None):
    from .line_conductor import heartbeat_path

    if type(max_age) not in (int, float) or not math.isfinite(max_age) or max_age <= 0:
        raise ValueError("LINE_WATCHDOG_MAX_AGE_INVALID")
    now = time.time() if now is None else now
    state = (probe or unit_state)()
    try:
        h = json.loads(Path(heartbeat or heartbeat_path()).read_text())
    except (OSError, ValueError):
        return {"ok": False, "code": "HEARTBEAT_MISSING", "unit": UNIT}
    if not isinstance(h, dict):
        return {"ok": False, "code": "HEARTBEAT_INVALID", "unit": UNIT}
    if state.get("ActiveState") != "active":
        return {"ok": False, "code": "LINE_UNIT_NOT_ACTIVE", "unit": UNIT}
    pid = h.get("pid")
    if type(pid) is not int or pid <= 0 or str(pid) != state.get("MainPID"):
        return {"ok": False, "code": "HEARTBEAT_PID_MISMATCH", "unit": UNIT}
    epoch = h.get("epoch")
    if type(epoch) not in (int, float) or not math.isfinite(epoch) or not 0 <= now - epoch <= max_age:
        return {"ok": False, "code": "HEARTBEAT_STALE", "unit": UNIT}
    if h.get("ok") is not True:
        return {"ok": False, "code": "CYCLE_FAILED", "unit": UNIT}
    if h.get("mode") not in ("PILOT", "OBSERVE"):
        return {"ok": False, "code": "HEARTBEAT_MODE_INVALID", "unit": UNIT}
    return {"ok": True, "code": "HEALTHY", "unit": UNIT, "pid": pid, "mode": h.get("mode"),
            "age_s": round(now - epoch, 1)}


def recover(intent_path, *, now=None, probe=None, runner=None, authorize=None, ready=None):
    from .host import preflight

    intent = Intent(intent_path)
    record = intent.read()
    if record["mode"] not in ("RUNNING", "PAUSED", "DRAINING"):
        return {"action": "WAITING_FOR_AUTHENTICATED_OPERATIONS_INTENT", "intent": record["mode"]}
    if not (ready or preflight)()["ok"]:
        return {"action": "WAITING_FOR_AUTHORITATIVE_VOLUME"}
    from .line_watchdog_package import verify_runtime_dependencies

    verify_runtime_dependencies()
    # Intent.start keeps its default CRE authorization check unless an independent test supplies a fixture.
    return intent.start(record["epoch"], probe=probe or unit_state, runner=runner, now=now,
                        authorize=authorize, unit=UNIT)


def boot_allowed(intent_path):
    return Intent(intent_path).read()["mode"] in ("RUNNING", "PAUSED", "DRAINING")


def _request_unit(unit):
    try:
        started = subprocess.run(
            ["systemctl", "--user", "start", "--no-block", unit],
            capture_output=True, timeout=10,
        )
        return "SUBMITTED" if started.returncode == 0 else "FAILED"
    except (OSError, subprocess.SubprocessError):
        return "FAILED"


def check_progress(intent_path, *, idle_seconds=600, active_seconds=1800, request=False):
    from .host import preflight
    from .line_progress import observe

    if not preflight()["ok"]:
        return {"code": "LINE_PROGRESS_UNAVAILABLE", "reason": "AUTHORITATIVE_VOLUME_UNAVAILABLE", "stalls": []}
    try:
        result = observe(Intent(intent_path), idle_seconds=idle_seconds, active_seconds=active_seconds)
    except (OSError, sqlite3.Error, ValueError, KeyError, subprocess.SubprocessError) as exc:
        return {"code": "LINE_PROGRESS_UNAVAILABLE", "reason": type(exc).__name__, "stalls": []}
    handoffs = result.get("handoffs", ())
    if request and any(row["action"] == "CHECK_WINDOW_RESTORE" for row in handoffs):
        result["owner_restore_request"] = _request_unit(OWNER_RESTORE_UNIT)
    elif request and (result["stalls"] or handoffs):
        result["supervisor_request"] = _request_unit(PROGRESS_SUPERVISOR_UNIT)
    if result.get("intent_epoch") and os.environ.get("FORGE_LINE_PROGRESS_OWNER_RESTORE") == "1":
        from ..common import state_dir
        from .owner_progress_restore import retired_provider

        try:
            instance = retired_provider(state_dir().parent)
        except (OSError, sqlite3.Error, ValueError) as exc:
            result["provider_restore"] = {"code": "PROVIDER_OBSERVATION_UNAVAILABLE", "reason": type(exc).__name__}
        else:
            if instance:
                result["provider_restore"] = {"code": "PROVIDER_RESTORE_PENDING", "instance_sha256": instance}
                if request:
                    result["provider_restore"]["supervisor_request"] = _request_unit(PROVIDER_RESTORE_UNIT)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["check", "recover", "boot-check", "status"])
    ap.add_argument("--intent", required=True, type=Path)
    ap.add_argument("--max-age", type=float, default=180)
    ap.add_argument("--idle-progress-age", type=float, default=600)
    ap.add_argument("--active-progress-age", type=float, default=1800)
    args = ap.parse_args(argv)
    if not args.intent.is_absolute():
        raise SystemExit("LINE_OPERATIONS_INTENT_MUST_BE_ABSOLUTE")
    if args.command == "boot-check":
        return 0 if boot_allowed(args.intent) else 1
    if args.command == "status":
        print(json.dumps(Intent(args.intent).read()))
        return 0
    status = check(args.max_age)
    if args.command == "recover":
        # A fresh heartbeat cannot hide a failed/replaced unit; recovery probes the current enabled/failed state.
        status["recovery"] = recover(args.intent)
    status["progress"] = check_progress(
        args.intent, idle_seconds=args.idle_progress_age, active_seconds=args.active_progress_age,
        request=args.command == "recover",
    )
    progress = status["progress"]
    status["factory_ok"] = (status["ok"] and not progress["stalls"] and not progress.get("handoffs")
                            and not progress.get("provider_restore")
                            and progress["code"] != "LINE_PROGRESS_UNAVAILABLE")
    print(json.dumps(status))
    return int(not status["factory_ok"])


if __name__ == "__main__":
    raise SystemExit(main())
