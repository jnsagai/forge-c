"""Bind a signed private SWE.3 reservation to one model-free wait invocation."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

from ..afo.durable import Refused, strict_json
from ..afo.line_launcher import flock_holders
from ..afo.operations import Intent
from ..common import REPO_ROOT, sha256_bytes
from . import heterogeneous_preflight as worker, pidfd, provider_process
from . import swe3_preflight_cohort as cohort, swe3_preflight_deadline as deadline
from . import swe3_preflight_progress as progress, swe3_preflight_systemd as manager

LAUNCH = "managed-launch.json"
HELLO = "managed-worker.json"
BOUND = "managed-invocation.json"
STOP = "managed-stop-request.json"
STOPPED = "managed-stopped.json"
RESULT = cohort.RESULT
SETTLEMENT = cohort.SETTLEMENT
RECORD_FIELDS = {
    LAUNCH: {"intent", "manager", "argv_sha256", "operations_lock", "worker_lock", "worker_root_id",
             "settings", "claim_mono_us", "activation_cutoff_mono_us", "claim_boot_ns", "claim_epoch_ns",
             "deadline_boot_ns", "storage_limit"},
    HELLO: {"launch_sha256", "process"},
    BOUND: {"launch_sha256", "worker_sha256", "process"},
    STOP: {"invocation_sha256"},
    STOPPED: {"stop_sha256", "invocation", "result", "exit_us", "cgroup", "cgroup_id"},
    RESULT: {"launch_sha256", "invocation_sha256", "order", "status", "checked", "cached", "pending",
             "input_sha256", "evidence_sha256", "attempt_sha256", "reason"},
    SETTLEMENT: {"intent", "launch_sha256", "invocation_sha256", "terminal", "managed_result_sha256", "bytes_retained", "status"},
}
ACTIVATION_US = 2_000_000
STARTUP_US = 1_000_000
TIMER_MARGIN_US = 750_000
CLOCK_DRIFT_NS = 250_000_000


def _boot_ns():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def _argv(detail, output, nonce):
    imports = [str(REPO_ROOT / "factory/python"), str(REPO_ROOT / "tools")]
    setup = f"import sys; sys.path[:0]={imports!r}; from swe3_cpu_preflight import main; raise SystemExit(main())"
    command = [sys.executable, "-I", "-B", "-c", setup, str(detail), str(output), "--managed-wait", nonce]
    if any(any(c in value for c in "$%\x00\n\r") for value in command):
        raise Refused("PREFLIGHT_SERVICE_UNSAFE_ARGUMENT")
    return command


def _template(argv):
    return ["/usr/bin/env", "-i", "INVOCATION_ID=${INVOCATION_ID}", "PATH=/usr/bin:/bin", *argv]


def _record_bytes(name, body):
    guarded_hello = name == HELLO and "timers" in body
    exit_status = name == STOPPED and "exit_code" in body
    fields = RECORD_FIELDS[name] | ({"timers"} if guarded_hello else set()) | ({"exit_code", "exit_status"} if exit_status else set())
    if set(body) != fields:
        raise Refused("PREFLIGHT_SERVICE_RECORD_INVALID", name)
    version = 2 if guarded_hello or exit_status else 1
    raw = cohort._encode({"schema": f"forge-c/swe3-preflight-{name.removeprefix('managed-').removesuffix('.json')}/{version}", **body})
    if len(raw) > cohort.SERVICE_RECORD_LIMIT:
        raise Refused("PREFLIGHT_SERVICE_RECORD_LIMIT")
    return raw


def _record(records, name, intent=None):
    raw = records.get(cohort.control_name(intent, name) if intent else name)
    if raw is None:
        return None
    body = strict_json(raw, cohort.SERVICE_RECORD_LIMIT)
    if not isinstance(body, dict) or raw != _record_bytes(name, {k: v for k, v in body.items() if k not in ("schema", "sha256")}):
        raise Refused("PREFLIGHT_SERVICE_RECORD_INVALID", name)
    return body


def _publish(fd, records, name, body, limit, intent=None):
    raw = _record_bytes(name, body)
    target = cohort.control_name(intent, name) if intent else name
    if target in records:
        if records[target] != raw:
            raise Refused("PREFLIGHT_SERVICE_RECORD_CHANGED", name)
        cohort._sync(fd)
    else:
        if sum(map(len, records.values())) + len(raw) > limit:
            raise Refused("PREFLIGHT_SERVICE_STORAGE_EXHAUSTED")
        cohort._write(fd, f".{target}.stage", target, raw)
    return strict_json(raw, cohort.SERVICE_RECORD_LIMIT)


def _lock_file(fd):
    identity, raw = cohort._read(fd, "worker.lock")
    if raw:
        raise Refused("PREFLIGHT_SERVICE_WORKER_LOCK_INVALID")
    return list(identity)


def _state_for_order(records, native):
    state = strict_json(records[cohort.STATE], cohort.MAX_RECORD)
    clean = {key: value for key, value in state.items() if key != "sha256"}
    if records[cohort.STATE] != cohort._encode(clean) or clean["order"] != native.order["order_sha256"]:
        raise Refused("PREFLIGHT_SERVICE_STATE_INVALID")
    marker = cohort._encode({"schema": cohort.MARKER_SCHEMA, "cohort": clean["cohort"], "order": clean["order"]})
    if clean["schema"] == cohort.EXECUTION_STATE_SCHEMA:
        cohort.historical_scope(records, clean["cohort"])
    elif records[cohort.MARKER] != marker:
        raise Refused("PREFLIGHT_SERVICE_RESERVATION_MISSING")
    return clean


def _scope_state(records, native):
    clean = _state_for_order(records, native)
    if not isinstance(clean["open_attempt"], dict):
        raise Refused("PREFLIGHT_SERVICE_RESERVATION_MISSING")
    launch = _record(records, LAUNCH, clean["open_attempt"])
    if launch is None or launch["intent"] != clean["open_attempt"] or launch["intent"]["order"] != clean["order"]:
        raise Refused("PREFLIGHT_SERVICE_LAUNCH_MISSING")
    return launch


def _worker_custody(fd, launch):
    return (progress._directory_identity(fd) == launch["worker_root_id"] and _lock_file(fd) == launch["worker_lock"])


def _future(launch):
    wall = time.time_ns()
    boot = _boot_ns()
    if (provider_process.boot_id() != launch["manager"]["boot_id"]
            or wall >= launch["intent"]["deadline_epoch_ms"] * 1_000_000 or boot >= launch["deadline_boot_ns"]):
        raise Refused("PREFLIGHT_SERVICE_WAIT_EXPIRED")
    if abs((wall - launch["claim_epoch_ns"]) - (boot - launch["claim_boot_ns"])) > CLOCK_DRIFT_NS:
        raise Refused("PREFLIGHT_SERVICE_CLOCK_CHANGED")


def _resource_settings(session, observed):
    limits = session.manifest["resources"]
    cpus = limits["cpu_ids"]
    available = os.sched_getaffinity(0)
    if not set(cpus) <= available or len(cpus) > session.settings.workers or len(available) - len(cpus) < session.settings.reserved_cores:
        raise Refused("PREFLIGHT_SERVICE_CPU_RESERVATION")
    if os.getloadavg()[0] >= (os.cpu_count() or len(available)) * session.settings.maximum_load_fraction:
        raise Refused("PREFLIGHT_SERVICE_CPU_PRESSURE")
    memory = limits["memory_max_mib"] * 1048576
    if manager.available_memory(observed) < memory + session.settings.minimum_available_mib * 1048576:
        raise Refused("PREFLIGHT_SERVICE_MEMORY_RESERVATION")
    return {"cpus": cpus, "memory_bytes": memory}


def _absolute_budget(reservation, observed, clock_wall, clock_boot):
    lifetime_ns = (reservation["runtime_ms"] + reservation["stop_grace_ms"]) * 1_000_000
    wall_end = reservation["deadline_epoch_ms"] * 1_000_000
    reserved_boot = reservation["reserved_boottime_ns"]
    boot_end = reserved_boot + lifetime_ns
    wall_elapsed = clock_wall - (wall_end - lifetime_ns)
    boot_elapsed = clock_boot - reserved_boot
    if (observed["boot_id"] != reservation["reserved_boot_id"] or min(wall_elapsed, boot_elapsed) < 0
            or abs(wall_elapsed - boot_elapsed) > deadline.DRIFT_NS):
        raise Refused("PREFLIGHT_DEADLINE_RESERVATION_CLOCK_CHANGED")
    reserved_namespace = reservation["reserved_time_namespace"]
    if deadline.namespace(os.getpid()) != reserved_namespace or deadline.namespace(observed["pid"]) != reserved_namespace:
        raise Refused("PREFLIGHT_DEADLINE_NAMESPACE_CHANGED")
    return min(wall_end - clock_wall, boot_end - clock_boot), boot_end


def _dispatch_body(session, reservation, observed, resources, argv):
    clock_boot = _boot_ns()
    clock_wall = time.time_ns()
    start = time.monotonic_ns() // 1000
    if _boot_ns() - clock_boot > CLOCK_DRIFT_NS:
        raise Refused("PREFLIGHT_SERVICE_CLOCK_CHANGED")
    remaining = reservation["deadline_epoch_ms"] * 1_000_000 - clock_wall
    boot_end = clock_boot + remaining
    absolute = reservation["schema"] in cohort.ABSOLUTE_INTENT_SCHEMAS
    if absolute:
        remaining, boot_end = _absolute_budget(reservation, observed, clock_wall, clock_boot)
    runtime = min(reservation["runtime_ms"] * 1000, remaining // 1000 - reservation["stop_grace_ms"] * 1000
                  - ACTIVATION_US - TIMER_MARGIN_US)
    if runtime <= 1_000:
        raise Refused("PREFLIGHT_SERVICE_ACTIVATION_BUDGET")
    settings = {**resources, "startup_us": STARTUP_US, "stop_us": reservation["stop_grace_ms"] * 1000, "runtime_us": runtime}
    if absolute:
        guard_lifetime = runtime * 1000 - deadline.DRIFT_NS
        if guard_lifetime <= deadline.BRACKET_NS:
            raise Refused("PREFLIGHT_SERVICE_ACTIVATION_BUDGET")
        # Runtime already reserves the activation margin and full stop grace.
        settings["guard_deadlines_ns"] = {"realtime": clock_wall + guard_lifetime, "boottime": clock_boot + guard_lifetime}
    if reservation["schema"] == cohort.EXECUTION_INTENT_SCHEMA:
        from .swe3_preflight_execution import scope

        settings["execute_scope"] = scope(session)
    return {"intent": reservation, "manager": observed, "argv_sha256": worker.identity(argv),
            "operations_lock": list(session.lock_identity), "worker_lock": _lock_file(session.fd),
            "worker_root_id": progress._directory_identity(session.fd),
            "settings": settings,
            "claim_mono_us": start, "activation_cutoff_mono_us": start + ACTIVATION_US,
            "claim_boot_ns": clock_boot, "claim_epoch_ns": clock_wall, "deadline_boot_ns": boot_end,
            "storage_limit": session.manifest["limits"]["bytes"]}


def _unchanged_manager(launch):
    if manager.manager_identity() != launch["manager"]:
        raise Refused("PREFLIGHT_SERVICE_MANAGER_CHANGED")
    if launch["intent"]["schema"] in cohort.ABSOLUTE_INTENT_SCHEMAS:
        if deadline.namespace(launch["manager"]["pid"]) != launch["intent"]["reserved_time_namespace"]:
            raise Refused("PREFLIGHT_DEADLINE_NAMESPACE_CHANGED")


def _unit_sample(launch, argv):
    _unchanged_manager(launch)
    unit = manager.unit(launch["manager"], launch["intent"]["unit"])
    _unchanged_manager(launch)
    if unit is None:
        return None
    settings = launch["settings"]
    expected = {"Id": launch["intent"]["unit"], "Transient": True, "Type": "exec", "KillMode": "control-group",
                "Restart": "no", "RemainAfterExit": True, "Slice": "app.slice", "RuntimeMaxUSec": settings["runtime_us"],
                "TimeoutStartUSec": settings["startup_us"], "TimeoutStopUSec": settings["stop_us"], "MemoryMax": settings["memory_bytes"],
                "ExecStart": [["/usr/bin/env", _template(argv), False]]}
    if any(unit.get(k) != v for k, v in expected.items()) or len(unit["InvocationID"]) != 32:
        raise Refused("PREFLIGHT_SERVICE_UNIT_CHANGED")
    return unit


def _observe(launch, argv):
    _future(launch)
    unit = _unit_sample(launch, argv)
    if unit is None or unit["ActiveState"] != "active" or unit["MainPID"] <= 0:
        raise Refused("PREFLIGHT_SERVICE_WORKER_NOT_ACTIVE")
    if not launch["claim_mono_us"] <= unit["ActiveEnterTimestampMonotonic"] <= launch["activation_cutoff_mono_us"]:
        raise Refused("PREFLIGHT_SERVICE_ACTIVATION_LATE")
    pid = unit["MainPID"]
    process = provider_process.identity(pid)
    if not process or process["state"] == "Z" or process["uid"] != os.getuid():
        raise Refused("PREFLIGHT_SERVICE_PROCESS_UNPROVEN")
    proc = Path(f"/proc/{pid}")
    real_uid = next(row for row in (proc / "status").read_text().splitlines() if row.startswith("Uid:"))
    cmdline = (proc / "cmdline").read_bytes()
    group = (proc / "cgroup").read_text().strip().removeprefix("0::")
    group_path = manager.group_path(group)
    with progress._directory(group_path) as cgroup:
        info = os.fstat(cgroup)
        mem_fd = os.open("memory.max", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=cgroup)
        with os.fdopen(mem_fd) as memory:
            memory_bytes = int(memory.read().strip())
    if (int(real_uid.split()[1]) != os.getuid() or cmdline != b"\x00".join(map(os.fsencode, argv)) + b"\x00"
            or group != unit["ControlGroup"] or Path(group).name != launch["intent"]["unit"]
            or sorted(os.sched_getaffinity(pid)) != launch["settings"]["cpus"] or memory_bytes != launch["settings"]["memory_bytes"]):
        raise Refused("PREFLIGHT_SERVICE_PROCESS_MISMATCH")
    final = provider_process.identity(pid)
    if not final or final["state"] == "Z" or final["start_ticks"] != process["start_ticks"] or _unit_sample(launch, argv) != unit:
        raise Refused("PREFLIGHT_SERVICE_PROCESS_CHANGED")
    return {"pid": pid, "start_ticks": process["start_ticks"], "boot_id": process["boot_id"], "uid": os.getuid(),
            "invocation": unit["InvocationID"], "cgroup": group, "cgroup_id": [info.st_dev, info.st_ino],
            "exec_start_us": unit["ExecMainStartTimestampMonotonic"], "activation_us": unit["ActiveEnterTimestampMonotonic"]}


def start_gated(detail, output, authority, *, lifetime_ms):
    with cohort._authorized(detail, output, authority, enrolling=False) as session, session.locked():
        if session.manifest["schema"] not in cohort.SERVICE_MANIFEST_SCHEMAS:
            raise Refused("PREFLIGHT_SERVICE_SIGNED_RESOURCES_REQUIRED")
        if session.manifest["schema"] in cohort.ABSOLUTE_MANIFEST_SCHEMAS:
            deadline._libc()
    reservation = cohort.reserve_attempt(detail, output, authority, lifetime_ms=lifetime_ms)["intent"]
    argv = _argv(detail, output, reservation["nonce"])
    with cohort._authorized(detail, output, authority, enrolling=False) as session:
        with session.locked() as (now, issued):
            records = cohort._inventory(session.fd, service=True)
            marker, initial = cohort._current_initial(session, issued)
            current = cohort._existing(records, marker, initial, session.manifest, session.settings, now=now, issued=issued)
            if current != reservation or cohort.control_name(reservation, STOP) in records:
                raise Refused("PREFLIGHT_SERVICE_RESERVATION_FENCED")
            if reservation["schema"] == cohort.EXECUTION_INTENT_SCHEMA and cohort.control_name(reservation, SETTLEMENT) in records:
                raise Refused("PREFLIGHT_COHORT_SETTLEMENT_PENDING")
            launch = _record(records, LAUNCH, reservation)
            if launch is None:
                if sum(map(len, records.values())) + 6 * cohort.SERVICE_RECORD_LIMIT > session.manifest["limits"]["bytes"]:
                    raise Refused("PREFLIGHT_SERVICE_CONTROL_BUDGET")
            elif launch["intent"] != reservation or launch["argv_sha256"] != worker.identity(argv):
                raise Refused("PREFLIGHT_SERVICE_LAUNCH_CHANGED")
        if launch is None:
            observed = manager.manager_identity()
            resources = _resource_settings(session, observed)
            with session.locked():
                records = cohort._inventory(session.fd, service=True)
                if reservation["schema"] == cohort.EXECUTION_INTENT_SCHEMA and cohort.control_name(reservation, SETTLEMENT) in records:
                    raise Refused("PREFLIGHT_COHORT_SETTLEMENT_PENDING")
                launch = _publish(session.fd, records, LAUNCH, _dispatch_body(session, reservation, observed, resources, argv),
                                  session.manifest["limits"]["bytes"], reservation)
            _future(launch)
            _unchanged_manager(launch)
            with session.locked():
                _future(launch)
                if cutoffs := _guard_cutoffs(launch):
                    deadline.require_future(cutoffs)
            if time.monotonic_ns() // 1000 >= launch["claim_mono_us"] + STARTUP_US:
                return {"status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_SUBMISSION_WINDOW"}
            try:
                manager.start(observed, reservation["unit"], _template(argv), launch["settings"])
            except (subprocess.TimeoutExpired, OSError):
                pass  # The durable claim permits only observation after an ambiguous reply.
    return _bind(detail, output, authority, argv, launch)


HELLO_WAIT_S = 1.5
LOCK_HANDOFF_S = 1.5
BIND_LIMIT_S = 8.0


def _bind(detail, output, authority, argv, launch):
    started = time.monotonic()
    until = started + HELLO_WAIT_S
    while time.monotonic() < until:
        # The worker publishes hello by atomic replacement. Observe without taking its commit lock.
        with progress._native(detail) as native, native.worker_output(output) as (fd, _):
            target = cohort.control_name(launch["intent"], HELLO) if launch else HELLO
            if cohort._read(fd, target, optional=True) is not None:
                break
        time.sleep(0.025)
    else:
        return {"status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_HELLO_UNAVAILABLE"}
    reservation = launch["intent"]
    if reservation["schema"] == cohort.EXECUTION_INTENT_SCHEMA:
        if historical := _observe_existing_binding(detail, output, argv, launch):
            return historical
    process = _observe(launch, argv)
    # HELLO is visible before the worker releases its short commit lock.
    # Finish the same bounded handshake while retaining the operations fence.
    # The handoff interval starts after the manager observation, within a fixed total bound.
    # All authority and process checks still run before BOUND is published.
    handoff = min(time.monotonic() + LOCK_HANDOFF_S, started + BIND_LIMIT_S)
    with (cohort._authorized(detail, output, authority, enrolling=False) as session,
          session.locked(wait_until=handoff) as (now, issued)):
        _future(launch)
        if session.manifest["schema"] not in cohort.SERVICE_MANIFEST_SCHEMAS or session.digest != launch["intent"]["cohort"]:
            raise Refused("PREFLIGHT_SERVICE_BINDING_CHANGED")
        records = cohort._inventory(session.fd, service=True)
        marker, initial = cohort._current_initial(session, issued)
        reservation = cohort._existing(records, marker, initial, session.manifest, session.settings, now=now, issued=issued)
        if (reservation != launch["intent"] or _scope_state(records, session.native) != launch
                or cohort.control_name(launch["intent"], STOP) in records
                or not _worker_custody(session.fd, launch) or list(session.lock_identity) != launch["operations_lock"]):
            raise Refused("PREFLIGHT_SERVICE_BINDING_CHANGED")
        hello = _record(records, HELLO, reservation)
        if hello is None or hello["launch_sha256"] != launch["sha256"] or hello["process"] != process:
            raise Refused("PREFLIGHT_SERVICE_WORKER_HELLO_CHANGED")
        cutoffs = _guard_cutoffs(launch)
        if cutoffs:
            _verify_guard(launch, process, hello, cutoffs)
        elif "timers" in hello:
            raise Refused("PREFLIGHT_DEADLINE_READBACK_INVALID")
        lock = progress._open_file(session.fd, "worker.lock", single_link=True)
        try:
            info = os.fstat(lock)
            if [info.st_dev, info.st_ino] != launch["worker_lock"] or flock_holders(Path(f"/proc/self/fd/{lock}")) != {process["pid"]}:
                raise Refused("PREFLIGHT_SERVICE_WORKER_LEASE_UNPROVEN")
        finally:
            os.close(lock)
        if reservation["schema"] == cohort.EXECUTION_INTENT_SCHEMA:
            from .swe3_preflight_execution import scope

            if scope(session) != launch["settings"]["execute_scope"]:
                raise Refused("PREFLIGHT_SERVICE_EXECUTION_SCOPE_CHANGED")
        bound = _publish(session.fd, records, BOUND, {"launch_sha256": launch["sha256"], "worker_sha256": hello["sha256"], "process": process},
                         launch["storage_limit"], reservation)
        if cutoffs:
            deadline.require_future(cutoffs)
        return {"status": "BOUND", "invocation": bound}


def _observe_existing_binding(detail, output, argv, launch):
    reservation = launch["intent"]
    with progress._native(detail) as native, native.worker_output(output) as (fd, _):
        if cohort._read(fd, cohort.control_name(reservation, BOUND), optional=True) is None:
            return None
        with _owner_fence(detail, output, launch), native.lock(blocking=False, single_link=True):
            records, bound = _stop_inputs(fd, native, launch)
            if cohort.control_name(reservation, STOP) in records:
                return {"status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_STOP_REQUESTED"}
            cohort._sync(fd)
    if outcome := _terminal(launch, argv, bound["process"]):
        return {"status": "TERMINAL", "invocation": bound, "terminal": outcome}
    if _unit_sample(launch, argv) is None:
        return {"status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_TERMINAL_UNPROVEN"}
    return None  # A still-active invocation must pass the normal live binding checks.


def _guard_cutoffs(launch):
    cutoffs = launch["settings"].get("guard_deadlines_ns")
    if launch["intent"]["schema"] in cohort.ABSOLUTE_INTENT_SCHEMAS:
        if (not isinstance(cutoffs, dict) or cutoffs.keys() != deadline.CLOCKS.keys()
                or any(not cohort._positive(value) for value in cutoffs.values())):
            raise Refused("PREFLIGHT_DEADLINE_GUARD_INVALID")
    elif cutoffs is not None:
        raise Refused("PREFLIGHT_DEADLINE_GUARD_INVALID")
    return cutoffs


def _verify_guard(launch, proof, hello, cutoffs):
    deadline.require_future(cutoffs)
    deadline.verify_readback(hello.get("timers"), cutoffs)
    pid = proof["pid"]
    if (deadline.namespace(os.getpid()) != launch["intent"]["reserved_time_namespace"]
            or deadline.namespace(pid) != launch["intent"]["reserved_time_namespace"]):
        raise Refused("PREFLIGHT_DEADLINE_NAMESPACE_CHANGED")
    try:
        timers = Path(f"/proc/{pid}/timers").read_text()
    except OSError as exc:
        raise Refused("PREFLIGHT_DEADLINE_PROCESS_TIMERS_INVALID") from exc
    deadline.verify_process_timers(pid, timers)
    current = provider_process.identity(pid)
    if not current or current["state"] == "Z" or any(current[key] != proof[key] for key in ("start_ticks", "boot_id", "uid")):
        raise Refused("PREFLIGHT_SERVICE_PROCESS_CHANGED")
    deadline.require_future(cutoffs)


def wait_entry(detail, output, nonce):
    with progress._native(detail) as native, native.worker_output(output) as (fd, out):
        with native.lock(blocking=False, single_link=True):
            records = cohort._inventory(fd, service=True)
            launch = _scope_state(records, native)
            intent = launch["intent"]
            execute = intent["schema"] == cohort.EXECUTION_INTENT_SCHEMA
            if (nonce != intent["nonce"] or cohort.control_name(intent, STOP) in records
                    or (not execute and os.listdir(out)) or not _worker_custody(fd, launch)):
                raise Refused("PREFLIGHT_SERVICE_WAIT_FENCED")
        argv = _argv(detail, output, nonce)
        proof = _observe(launch, argv)
        if (proof["pid"] != os.getpid() or proof["invocation"] != os.environ.get("INVOCATION_ID")
                or launch["argv_sha256"] != worker.identity(argv)):
            raise Refused("PREFLIGHT_SERVICE_WAIT_IDENTITY_MISMATCH")
        cutoffs = _guard_cutoffs(launch)
        if cutoffs and deadline.namespace(os.getpid()) != launch["intent"]["reserved_time_namespace"]:
            raise Refused("PREFLIGHT_DEADLINE_NAMESPACE_CHANGED")
        with deadline.arm(cutoffs) if cutoffs else nullcontext() as readback:
            if readback:
                readback()
            _future(launch)
            with worker.lease(output.parent / "worker.lock", dir_fd=fd) as owned:
                if not owned:
                    raise Refused("PREFLIGHT_SERVICE_WORKER_LEASE_BUSY")
                with native.lock(blocking=False, single_link=True):
                    records = cohort._inventory(fd, service=True)
                    _future(launch)
                    if _scope_state(records, native) != launch or cohort.control_name(intent, STOP) in records or not _worker_custody(fd, launch):
                        raise Refused("PREFLIGHT_SERVICE_WAIT_FENCED")
                    hello = {"launch_sha256": launch["sha256"], "process": proof}
                    if readback:
                        hello["timers"] = readback()
                    _publish(fd, records, HELLO, hello, launch["storage_limit"], intent)
                if execute:
                    from .swe3_preflight_execution import run

                    return run(native, output, fd, out, launch, proof)
                while True:
                    try:
                        _future(launch)
                    except Refused:
                        return 0
                    time.sleep(0.05)


def _drained(proof):
    group = manager.group_path(proof["cgroup"])
    with progress._directory(group.parent) as parent:
        try:
            fd = os.open(group.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        except FileNotFoundError:
            return True
        try:
            inode = os.fstat(fd)
            if [inode.st_dev, inode.st_ino] != proof["cgroup_id"]:
                return False
            events_fd = os.open("cgroup.events", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
            with os.fdopen(events_fd) as events:
                return "populated 0" in events.read().splitlines()
        finally:
            os.close(fd)


def _terminal(launch, argv, proof):
    unit = _unit_sample(launch, argv)
    if unit is None:
        return None
    if (unit["InvocationID"] != proof["invocation"] or unit["ExecMainPID"] != proof["pid"]
            or unit["ExecMainStartTimestampMonotonic"] != proof["exec_start_us"]):
        raise Refused("PREFLIGHT_SERVICE_STOP_INVOCATION_CHANGED")
    if (unit["MainPID"] or (unit["ActiveState"], unit["SubState"]) not in {("active", "exited"), ("failed", "failed")}
            or unit["ExecMainExitTimestampMonotonic"] <= proof["exec_start_us"]):
        return None
    current = provider_process.identity(proof["pid"])
    if current and current["start_ticks"] == proof["start_ticks"] and current["state"] != "Z":
        return None
    if not _drained(proof):
        return None
    terminal = {"invocation": proof["invocation"], "result": unit["Result"], "exit_us": unit["ExecMainExitTimestampMonotonic"],
                "cgroup": proof["cgroup"], "cgroup_id": proof["cgroup_id"]}
    if launch["intent"]["schema"] == cohort.EXECUTION_INTENT_SCHEMA:
        terminal.update(exit_code=unit["ExecMainCode"], exit_status=unit["ExecMainStatus"])
    return terminal


def _signal(launch, argv, proof):
    try:
        descriptor = pidfd.open_pid(proof["pid"])
    except ProcessLookupError:
        return
    try:
        actual = _observe_for_stop(launch, argv, proof)
        if actual:
            try:
                pidfd.send_signal(descriptor, signal.SIGKILL)
            except ProcessLookupError:
                pass
    finally:
        os.close(descriptor)


def _observe_for_stop(launch, argv, proof):
    unit = _unit_sample(launch, argv)
    if unit is None or unit["InvocationID"] != proof["invocation"] or unit["ExecMainPID"] != proof["pid"]:
        raise Refused("PREFLIGHT_SERVICE_STOP_INVOCATION_CHANGED")
    if not unit["MainPID"]:
        return False
    if (unit["MainPID"] != proof["pid"] or unit["ControlGroup"] != proof["cgroup"]
            or unit["ExecMainStartTimestampMonotonic"] != proof["exec_start_us"]):
        raise Refused("PREFLIGHT_SERVICE_STOP_INVOCATION_CHANGED")
    process = provider_process.identity(proof["pid"])
    if not process or process["state"] == "Z":
        return False
    if (process["start_ticks"], process["boot_id"], process["uid"]) != (proof["start_ticks"], proof["boot_id"], proof["uid"]):
        raise Refused("PREFLIGHT_SERVICE_STOP_PROCESS_CHANGED")
    try:
        current = Path(f"/proc/{proof['pid']}/cgroup").read_text().strip()
        with progress._directory(manager.group_path(proof["cgroup"])) as group:
            info = os.fstat(group)
    except FileNotFoundError:
        return False  # The retained invocation and original cgroup must still settle.
    if current != f"0::{proof['cgroup']}" or [info.st_dev, info.st_ino] != proof["cgroup_id"]:
        raise Refused("PREFLIGHT_SERVICE_STOP_CGROUP_CHANGED")
    return True


@contextmanager
def _owner_fence(detail, output, launch):
    authority = progress._common_parent(detail, output) / "authority"
    with progress._directory(authority) as authority_fd:
        progress._directory_identity(authority_fd)
        intent = Intent(authority / "operations.json")
        with intent.lock(blocking=False, dir_fd=authority_fd, lock_identity=tuple(launch["operations_lock"])):
            yield authority_fd, intent


def _stop_inputs(fd, native, launch):
    records = cohort._inventory(fd, service=True)
    if _scope_state(records, native) != launch or not _worker_custody(fd, launch):
        raise Refused("PREFLIGHT_SERVICE_STOP_SCOPE_UNPROVEN")
    bound = _record(records, BOUND, launch["intent"])
    hello = _record(records, HELLO, launch["intent"])
    if (not bound or not hello or bound["launch_sha256"] != launch["sha256"]
            or bound["worker_sha256"] != hello["sha256"] or hello["launch_sha256"] != launch["sha256"]
            or hello["process"] != bound["process"]):
        raise Refused("PREFLIGHT_SERVICE_STOP_SCOPE_UNPROVEN")
    return records, bound


def stop_gated(detail, output):
    if not output.parent.name.startswith(worker.MANAGED_ROOT_PREFIX):
        raise Refused("PREFLIGHT_SERVICE_STOP_SCOPE_INVALID")
    with progress._native(detail) as native, native.worker_output(output) as (fd, _):
        with native.lock(blocking=False, single_link=True):
            records = cohort._inventory(fd, service=True)
            launch = _scope_state(records, native)
            intent = launch["intent"]
        with _owner_fence(detail, output, launch):
            with native.lock(blocking=False, single_link=True):
                records, bound = _stop_inputs(fd, native, launch)
                proof = bound["process"]
                done = _record(records, STOPPED, intent)
                if done is not None:
                    request = _record(records, STOP, intent)
                    if (not request or request["invocation_sha256"] != bound["sha256"] or done["stop_sha256"] != request["sha256"]
                            or any(done[key] != proof[key] for key in ("invocation", "cgroup", "cgroup_id"))):
                        raise Refused("PREFLIGHT_SERVICE_STOP_RECEIPT_CHANGED")
                    cohort._sync(fd)
                    return {"status": "STOPPED", "receipt": done}
                request = _publish(fd, records, STOP, {"invocation_sha256": bound["sha256"]}, launch["storage_limit"], intent)
            argv = _argv(detail, output, launch["intent"]["nonce"])
            if worker.identity(argv) != launch["argv_sha256"]:
                raise Refused("PREFLIGHT_SERVICE_STOP_ARGV_CHANGED")
            _signal(launch, argv, proof)
    until = time.monotonic() + 2.0
    outcome = _terminal(launch, argv, proof)
    while outcome is None and time.monotonic() < until:
        time.sleep(0.05)
        outcome = _terminal(launch, argv, proof)
    if outcome is None:
        return {"status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_TERMINAL_UNPROVEN"}
    with (progress._native(detail) as native, native.worker_output(output) as (fd, _),
          _owner_fence(detail, output, launch), native.lock(blocking=False, single_link=True)):
        records, verified = _stop_inputs(fd, native, launch)
        if verified != bound or _record(records, STOP, intent) != request:
            raise Refused("PREFLIGHT_SERVICE_STOP_REQUEST_CHANGED")
        finished = _publish(fd, records, STOPPED, {"stop_sha256": request["sha256"], **outcome}, launch["storage_limit"], intent)
        return {"status": "STOPPED", "receipt": finished}


def settle_gated(detail, output):
    """Reconcile a managed execution without making its evidence selectable."""
    from .swe3_preflight_execution import settle
    from .swe3_preflight_selection import reconcile_reader

    settled = settle(detail, output)
    if settled["status"] == "SETTLED":
        try:
            advisory = reconcile_reader(detail, output)
        except progress.Busy:
            advisory = {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_NATIVE_BUSY"}
        except (OSError, KeyError, TypeError, ValueError, RuntimeError):
            advisory = {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_CLEANUP_UNPROVEN"}
        if advisory is not None:
            # Worker settlement is durable and independent of the optional reader cleanup.
            return {**settled, "advisory_cleanup": advisory}
    return settled
