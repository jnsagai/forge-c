"""Typed observations and bounded effects on the private user manager."""

import json
import os
import re
import stat
from pathlib import Path

from ..afo.durable import Refused
from ..afo.systemd_qualification import call
from . import provider_process

BUS = "org.freedesktop.DBus"
SYSTEMD = "org.freedesktop.systemd1"
MANAGER = "/org/freedesktop/systemd1"
CGROUP_ROOT = Path("/sys/fs/cgroup")
UNIT_KEYS = ("Id", "ActiveState", "SubState", "InvocationID", "ActiveEnterTimestampMonotonic", "Transient")
SERVICE_KEYS = ("MainPID", "ExecMainPID", "ControlGroup", "Type", "KillMode", "Restart", "RemainAfterExit",
                "RuntimeMaxUSec", "TimeoutStartUSec", "TimeoutStopUSec", "MemoryMax", "ExecMainStartTimestampMonotonic",
                "ExecMainExitTimestampMonotonic", "ExecMainCode", "ExecMainStatus", "Result", "Slice", "ExecStart")


def _bus(*args, timeout=1):
    endpoint = Path(f"/run/user/{os.getuid()}/bus")
    info = endpoint.lstat()
    parent = endpoint.parent.lstat()
    if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or not stat.S_ISDIR(parent.st_mode)
            or parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) != 0o700):
        raise Refused("PREFLIGHT_MANAGER_ENDPOINT_INVALID")
    result = call(["/usr/bin/busctl", f"--address=unix:path={endpoint}", "--json=short", "--", *args],
                  timeout=timeout, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
    return result


def _data(result, expected):
    if result.returncode:
        raise Refused("PREFLIGHT_MANAGER_SAMPLE_UNAVAILABLE")
    payload = json.loads(result.stdout)
    if payload["type"] != expected:
        raise Refused("PREFLIGHT_MANAGER_RESPONSE_INVALID")
    return payload["data"]


def manager_identity():
    owner, = _data(_bus("call", BUS, "/org/freedesktop/DBus", BUS, "GetNameOwner", "s", SYSTEMD), "s")
    uid, = _data(_bus("call", BUS, "/org/freedesktop/DBus", BUS, "GetConnectionUnixUser", "s", owner), "u")
    pid, = _data(_bus("call", BUS, "/org/freedesktop/DBus", BUS, "GetConnectionUnixProcessID", "s", owner), "u")
    process = provider_process.identity(pid)
    if uid != os.getuid() or not process or process["state"] == "Z" or process["uid"] != uid:
        raise Refused("PREFLIGHT_MANAGER_IDENTITY_INVALID")
    return {"owner": owner, "uid": uid, "pid": pid, "boot_id": process["boot_id"], "start_ticks": process["start_ticks"]}


def _properties(owner, path, interface, keys):
    reply = _bus("get-property", owner, path, f"{SYSTEMD}.{interface}", *keys)
    if reply.returncode:
        raise Refused("PREFLIGHT_MANAGER_SAMPLE_UNAVAILABLE")
    values = [json.loads(line)["data"] for line in reply.stdout.splitlines()]
    return dict(zip(keys, values, strict=True))


def unit(manager, name):
    owner = manager["owner"]
    reply = _bus("call", owner, MANAGER, f"{SYSTEMD}.Manager", "GetUnit", "s", name)
    if reply.returncode:
        if "not loaded" in reply.stderr:
            return None
        raise Refused("PREFLIGHT_MANAGER_SAMPLE_UNAVAILABLE")
    path, = _data(reply, "o")
    state = _properties(owner, path, "Unit", UNIT_KEYS)
    state.update(_properties(owner, path, "Service", SERVICE_KEYS))
    state["InvocationID"] = bytes(state["InvocationID"]).hex()
    state["ExecStart"] = [row[:3] for row in state["ExecStart"]]
    return state


def start(manager, name, template, settings):
    mask = bytearray(max(settings["cpus"]) // 8 + 1)
    for cpu in settings["cpus"]:
        mask[cpu // 8] |= 1 << (cpu % 8)
    properties = [
        ("Type", "s", "exec"), ("Restart", "s", "no"), ("RemainAfterExit", "b", "true"),
        ("KillMode", "s", "control-group"), ("SendSIGKILL", "b", "true"),
        ("TimeoutStartUSec", "t", str(settings["startup_us"])), ("TimeoutStopUSec", "t", str(settings["stop_us"])),
        ("RuntimeMaxUSec", "t", str(settings["runtime_us"])), ("MemoryMax", "t", str(settings["memory_bytes"])),
        ("CPUAffinity", "ay", str(len(mask)), *map(str, mask)), ("UMask", "u", "63"), ("Slice", "s", "app.slice"),
        ("UnsetEnvironment", "as", "3", "LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT"),
        ("ExecStart", "a(sasb)", "1", template[0], str(len(template)), *template, "false"),
    ]
    return _bus("call", manager["owner"], MANAGER, f"{SYSTEMD}.Manager", "StartTransientUnit", "ssa(sv)a(sa(sv))",
                name, "fail", str(len(properties)), *(word for prop in properties for word in prop), "0")


def group_path(group):
    prefix = f"/user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service/app.slice"
    if group != prefix and not re.fullmatch(re.escape(prefix) + r"/forge-swe3-preflight-[0-9a-f]{64}-[1-9][0-9]*\.service", group):
        raise Refused("PREFLIGHT_MANAGER_CGROUP_INVALID")
    return CGROUP_ROOT / group.removeprefix("/")


def available_memory(manager):
    owner = manager["owner"]
    reply = _bus("call", owner, MANAGER, f"{SYSTEMD}.Manager", "GetUnit", "s", "app.slice")
    path, = _data(reply, "o")
    group = group_path(_properties(owner, path, "Slice", ("ControlGroup",))["ControlGroup"])
    memory = Path("/proc/meminfo").read_text().splitlines()
    available = int(next(row.split()[1] for row in memory if row.startswith("MemAvailable:"))) * 1024
    while group != CGROUP_ROOT:
        limit = (group / "memory.max").read_text().strip()
        used = int((group / "memory.current").read_text())
        if limit != "max":
            available = min(available, max(0, int(limit) - used))
        group = group.parent
    return available
