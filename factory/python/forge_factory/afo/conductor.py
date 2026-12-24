"""AFO-T012 (AFO-FR-010/014, AT-003/AT-009) - the Conductor service process: heartbeat and systemd watchdog.

`python -m forge_factory.afo.conductor` runs as the forge-conductor user unit (Type=notify, WatchdogSec). Each poll
it (1) re-evaluates the AFO policy (fail closed, recorded), (2) runs the cycle the effective mode allows - in
DISABLED nothing, in OBSERVE_ONLY only reads (the queue cycle arrives with M2) - and (3) ONLY after a completed cycle
writes the heartbeat file and sends WATCHDOG=1. A hung or crashing cycle therefore stops the watchdog pings and
systemd restarts the unit; the external afo-watchdog timer alerts on a stale heartbeat. The process makes no model
call itself (the 002 supervisor's socket guard is installed): any agent work happens inside Fabro runs.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path

from ..common import state_dir, utc_now

HEARTBEAT = "afo/conductor.heartbeat"


def heartbeat_path() -> Path:
    return state_dir() / HEARTBEAT


def write_heartbeat(cycle: int, mode: str, ok: bool, detail: str = "") -> None:
    p = heartbeat_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {
                "ts": utc_now(),
                "epoch": time.time(),
                "pid": os.getpid(),
                "cycle": cycle,
                "mode": mode,
                "ok": ok,
                "detail": detail[:200],
            }
        )
    )
    os.replace(tmp, p)  # atomic: a reader never sees a half-written heartbeat


def cycle(n: int) -> tuple[str, bool, str]:
    """One Conductor cycle: policy evaluation (fail closed), then the scheduler cycle the mode allows (M2)."""
    if os.environ.get("FORGE_DURABLE_AUTONOMY") != "1":
        return _cycle(n)
    from .policy import load
    from .queue import Store, default_path

    eff = load(log=(n % 60 == 0))
    if eff.mode == "DISABLED" and not default_path().is_file():
        return _cycle(n, eff=eff)
    store = Store()
    # One idle connection for this cycle, not one long transaction. Every
    # existing state transition keeps its independent FULL durable commit.
    with store.wal_session():
        return _cycle(n, store=store, eff=eff)


def _cycle(n: int, *, store=None, eff=None) -> tuple[str, bool, str]:
    from . import scheduler
    from .policy import load
    from .queue import Store

    eff = eff if eff is not None else load(log=(n % 60 == 0))
    if eff.mode == "DISABLED":
        from . import local_agent
        from .queue import default_path

        if default_path().is_file():
            from . import dispatch

            store = store if store is not None else Store()
            local_agent.supervise(store, eff)
            from ..fabro.client import FabroClient, load_token
            from . import product_job

            with FabroClient(token=load_token(), timeout=5) as client:
                product_job.reconcile(store, eff, client)
            dispatch.enforce_deadlines(store, eff)
            if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
                learning_cycle(store)
        return eff.mode, True, ("; ".join(eff.issues))[:200]
    store = store if store is not None else Store()
    from . import local_agent

    local_agent.supervise(store, eff)
    from ..fabro.client import FabroClient, load_token
    from . import product_job

    with FabroClient(token=load_token(), timeout=5) as client:
        product_job.reconcile(store, eff, client)
    from . import dispatch

    dispatch.enforce_deadlines(store, eff)
    r = scheduler.cycle(store, f"conductor-{os.getpid()}", eff=eff)
    if eff.mode in ("PILOT", "ACTIVE"):  # M3: launch, reconcile, validate; OBSERVE_ONLY never touches Fabro
        from . import checkpoints, dispatch, runtime

        dispatch.dispatch_pending(store, runtime.launcher)
        dispatch.reconcile_inflight(store, runtime.fabro_view)
        from . import recovery

        planner = None
        if eff.get("engineering.enable_recovery_planner"):  # owner-signed policy, as in both features
            from . import planner as afo_planner
            from . import planner_run

            local, fabro = local_agent.make_planner(store, eff), afo_planner.make(planner_run.invoke)

            def planner(bundle, budget, workspace=None):
                # the order's own engine diagnoses it: a local-profile work order (Feature 014) uses the local agent,
                # any other (the codex-claude production line, Feature 015) the Fabro planner run on the Claude login
                return (local if local_agent.local_order(workspace) else fabro)(bundle, budget, workspace)

        recover = recovery.make_recover(store, eff, f"conductor-{os.getpid()}", runtime.workspace_of, planner=planner)
        dispatch.reconcile_running(store, runtime.fabro_view, recover=recover)
        recovery.poll_waiting(store, recover)
        for o in store.orders(("RUNNING", "VALIDATING")):
            try:
                att = store.attempts(o["order_id"])[-1]
                ws = runtime.workspace_of(att)
                if ws.is_dir():
                    checkpoints.capture(store, o["order_id"], att["attempt_id"], ws)
            except (KeyError, ValueError, TypeError, FileNotFoundError) as exc:
                dispatch.item_failure(store, o["order_id"], exc, "checkpoint")
        dispatch.validate(store, runtime.workspace_of)
        from . import maintainer

        maintainer.open_cases(store, eff)  # AFO M5: no-op unless maintenance.enable_factory_maintainer
        local_agent.sweep_maintenance(store, eff)
        from . import alerts, deadletter

        window = float(eff.get("notifications.dedupe_window_seconds", 900))
        deadletter.sweep(store, runtime.workspace_of, window_s=window)  # AFO M6: one case + one alert per BLOCKED
        alerts.deliver(store)  # local fallback always; adapters optional
        store.forward_events()
        from ..common import state_dir
        from .housekeeping import clean

        scratch = state_dir() / "afo/tmp"
        if n % 60 == 0 and (scratch / ".forge-disposable").is_file():
            clean(scratch, max_files=32, max_bytes=10 * 1024 * 1024)
            connection = store.connect()
            try:
                connection.execute("PRAGMA wal_checkpoint(PASSIVE)")
            finally:
                connection.close()
        learning_cycle(store)
    return eff.mode, True, f"{r.get('action')} {r.get('order_id', '')}".strip()


def learning_cycle(store):
    from ..fabro.client import FabroClient, load_token
    from ..knowledge.experience import capture_afo, capture_workorders, consolidate
    from ..knowledge.improvement import route
    from ..knowledge.store import LessonStore
    from .runtime import workspace_of

    lessons = LessonStore()
    from ..offline.feedback import reconcile, registry

    reviewed_capas = registry()
    capture_afo(store, lessons, workspace_of, limit=32)
    with FabroClient(token=load_token(), timeout=3) as client:
        capture_workorders(store, lessons, client=client, limit=8,
                           on_workspace=lambda ws: reconcile(reviewed_capas, [ws], lessons=lessons, cursor_store=store))
    consolidate(lessons, limit=32)
    from ..reliability.capa import CapaRegistry
    from ..reliability.policy import load as cre_policy
    from ..reliability.store import CREStore

    route(lessons, capa_registry=CapaRegistry(CREStore(), cre_policy(), lessons=lessons), limit=32)


class Conductor:
    def __init__(self, interval: float, max_cycles: int | None = None):
        self.interval, self.max_cycles, self.stop = interval, max_cycles, False

    def run(self) -> int:
        from ..supervisor.service import install_model_guard, sd_notify
        from .operations import Intent, configured

        if configured() and self.max_cycles is not None:
            raise ValueError("CONTINUOUS_SERVICE_CANNOT_HAVE_FINITE_CYCLE_LIMIT")
        install_model_guard()
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stop", True))
        signal.signal(signal.SIGINT, lambda *_: setattr(self, "stop", True))
        n = 0
        ready = False
        operator_stop = False
        while not self.stop and (self.max_cycles is None or n < self.max_cycles):
            try:
                if configured() and Intent().read()["mode"] == "STOPPED":
                    from .operations import settle_shutdown
                    from .queue import Store

                    settled = settle_shutdown(Store())
                    if settled["settled"]:
                        operator_stop = True
                        break
                    write_heartbeat(n, "OPERATOR_STOP_PENDING", True, "native cancellation unresolved")
                    time.sleep(min(self.interval, 15))
                    n += 1
                    continue
                mode, ok, detail = cycle(n)
            except Exception as exc:  # noqa: BLE001 - a failed cycle sends no watchdog ping; systemd decides
                write_heartbeat(n, "UNKNOWN", False, f"{type(exc).__name__}: {exc}")
                time.sleep(self.interval)
                n += 1
                continue
            write_heartbeat(n, mode, ok, detail)
            if not ready:
                sd_notify(f"READY=1\nSTATUS=AFO conductor mode={mode}")
                ready = True
            sd_notify(f"WATCHDOG=1\nSTATUS=cycle {n} mode={mode}")
            n += 1
            for _ in range(int(self.interval * 10)):
                if self.stop:
                    break
                time.sleep(0.1)
        sd_notify("STOPPING=1")
        return 77 if operator_stop else 0


def heartbeat_age(now: float | None = None) -> float | None:
    try:
        return (now or time.time()) - json.loads(heartbeat_path().read_text())["epoch"]
    except (OSError, ValueError, KeyError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge_factory.afo.conductor")
    ap.add_argument("--interval", type=float, default=15.0)
    ap.add_argument("--max-cycles", type=int)
    ap.add_argument("--private-prepared-root", type=Path)
    ap.add_argument("--private-envelope", type=Path)
    ap.add_argument("--private-worker-grant")
    private_actions = ap.add_mutually_exclusive_group()
    private_actions.add_argument("--reserve-private-product", action="store_true")
    private_actions.add_argument("--prepare-private-dispatch", action="store_true")
    private_actions.add_argument("--dispatch-private-native", action="store_true")
    private_actions.add_argument("--confirm-private-native", action="store_true")
    private_actions.add_argument("--adopt-private-native", action="store_true")
    private_actions.add_argument("--settle-private-native", action="store_true")
    private_actions.add_argument("--settle-ended-private-native", action="store_true")
    private_actions.add_argument("--finalize-ended-private-native", action="store_true")
    private_actions.add_argument("--cancel-ended-private-native", action="store_true")
    private_actions.add_argument("--close-ended-private-before-send", action="store_true")
    private_actions.add_argument("--reconcile-private-stop", action="store_true")
    a = ap.parse_args(argv)
    private = (a.private_prepared_root, a.private_envelope, a.private_worker_grant)
    if (a.reserve_private_product or a.prepare_private_dispatch or a.dispatch_private_native or a.confirm_private_native
            or a.adopt_private_native or a.settle_private_native or a.settle_ended_private_native or a.finalize_ended_private_native
            or a.close_ended_private_before_send or a.cancel_ended_private_native or a.reconcile_private_stop
            or any(value is not None for value in private)):
        if not all(private) or a.max_cycles != 1:
            ap.error("Private claim requires the root, envelope, worker grant and --max-cycles 1")
        from ..common import REPO_ROOT
        if a.reconcile_private_stop:
            from .private_stop import exit_code, reconcile_envelope

            result = reconcile_envelope(a.private_prepared_root, REPO_ROOT, a.private_envelope, a.private_worker_grant)
            print(json.dumps(result, sort_keys=True))
            return exit_code(result)
        from .durable import Refused
        from .private_prepared_launch import (_confirm_prepared_native, claim_prepared_launch, prepare_private_dispatch,
                                              read_prepared_envelope, reserve_prepared_product)
        from .queue import QueueError

        try:
            envelope = read_prepared_envelope(a.private_envelope)
            action = claim_prepared_launch
            if a.reserve_private_product:
                action = reserve_prepared_product
            elif a.prepare_private_dispatch:
                action = prepare_private_dispatch
            elif a.dispatch_private_native:
                from .private_native_dispatch import dispatch_private_native

                action = dispatch_private_native
            elif a.confirm_private_native:
                action = _confirm_prepared_native
            elif a.settle_private_native:
                from .private_terminal_settlement import settle_private_native

                action = settle_private_native
            elif a.settle_ended_private_native:
                from .private_terminal_settlement import replay_ended_private_native

                action = replay_ended_private_native
            elif a.finalize_ended_private_native:
                from .private_terminal_settlement import finalize_ended_private_native

                action = finalize_ended_private_native
            elif a.cancel_ended_private_native:
                from .private_native_cancellation import request_ended_private_cancel

                action = request_ended_private_cancel
            elif a.close_ended_private_before_send:
                from .private_pre_send_closure import close_ended_private_before_send

                action = close_ended_private_before_send
            if a.adopt_private_native:
                result = _confirm_prepared_native(a.private_prepared_root, REPO_ROOT, envelope,
                                                  a.private_worker_grant, adopt=True)
            else:
                result = action(a.private_prepared_root, REPO_ROOT, envelope, a.private_worker_grant)
        except (Refused, QueueError) as exc:
            print(json.dumps({"rejected": exc.code}))
            return 1
        print(json.dumps(result, sort_keys=True))
        return 2 if result.get("status") == "SETTLEMENT_REQUIRED" or (
            a.cancel_ended_private_native and result.get("status") == "CANCEL_ATTENTION") else 0
    return Conductor(a.interval, a.max_cycles).run()


if __name__ == "__main__":
    sys.exit(main())
