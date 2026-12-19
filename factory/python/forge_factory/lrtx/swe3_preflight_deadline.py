"""Absolute kernel timers for a signed private SWE.3 worker."""

import ctypes
import os
import platform
import re
import signal
import time
from contextlib import contextmanager
from pathlib import Path

from ..afo.durable import Refused

NANOSECONDS = 1_000_000_000
BRACKET_NS = 5_000_000
DRIFT_NS = 250_000_000
CLOCKS = {"realtime": (time.CLOCK_REALTIME, 0xF0240001), "boottime": (getattr(time, "CLOCK_BOOTTIME", -1), 0xF0240002)}


class _SigEvent(ctypes.Structure):
    _fields_ = [("value", ctypes.c_ulong), ("signo", ctypes.c_int), ("notify", ctypes.c_int),
                ("padding", ctypes.c_byte * 48)]


class _TimeSpec(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_long), ("nanoseconds", ctypes.c_long)]


class _TimerSpec(ctypes.Structure):
    _fields_ = [("interval", _TimeSpec), ("value", _TimeSpec)]


def _libc():
    if (platform.system(), platform.machine(), ctypes.sizeof(ctypes.c_long), ctypes.sizeof(ctypes.c_void_p)) != ("Linux", "x86_64", 8, 8):
        raise Refused("PREFLIGHT_DEADLINE_UNSUPPORTED_ABI")
    try:
        libc_version = os.confstr("CS_GNU_LIBC_VERSION") or ""
    except (OSError, ValueError) as exc:
        raise Refused("PREFLIGHT_DEADLINE_UNSUPPORTED_ABI") from exc
    if (not libc_version.startswith("glibc ") or CLOCKS["boottime"][0] != 7
            or not Path("/proc/self/timers").is_file()
            or (ctypes.sizeof(_SigEvent), _SigEvent.signo.offset, _SigEvent.notify.offset, _SigEvent.padding.offset,
                ctypes.sizeof(_TimeSpec), ctypes.sizeof(_TimerSpec)) != (64, 8, 12, 16, 16, 32)):
        raise Refused("PREFLIGHT_DEADLINE_UNSUPPORTED_ABI")
    lib = ctypes.CDLL(None, use_errno=True)
    timer = ctypes.c_void_p
    try:
        lib.timer_create.argtypes = [ctypes.c_int, ctypes.POINTER(_SigEvent), ctypes.POINTER(timer)]
        lib.timer_settime.argtypes = [timer, ctypes.c_int, ctypes.POINTER(_TimerSpec), ctypes.POINTER(_TimerSpec)]
        lib.timer_gettime.argtypes = [timer, ctypes.POINTER(_TimerSpec)]
        lib.timer_delete.argtypes = [timer]
    except AttributeError as exc:
        raise Refused("PREFLIGHT_DEADLINE_UNSUPPORTED_ABI") from exc
    return lib


def namespace(pid):
    """Return a checked time namespace with zero monotonic and boot offsets."""
    proc = Path(f"/proc/{pid}")
    try:
        current = (proc / "ns/time").stat()
        children = (proc / "ns/time_for_children").stat()
        offsets = [line.split() for line in (proc / "timens_offsets").read_text().splitlines()]
        final = (proc / "ns/time").stat()
        final_children = (proc / "ns/time_for_children").stat()
    except OSError as exc:
        raise Refused("PREFLIGHT_DEADLINE_NAMESPACE_UNAVAILABLE") from exc
    identities = {(entry.st_dev, entry.st_ino) for entry in (current, children, final, final_children)}
    if len(identities) != 1 or offsets != [["monotonic", "0", "0"], ["boottime", "0", "0"]]:
        raise Refused("PREFLIGHT_DEADLINE_NAMESPACE_CHANGED")
    return [current.st_dev, current.st_ino]


def clock_sample():
    boot = time.clock_gettime_ns(CLOCKS["boottime"][0])
    wall = time.time_ns()
    if time.clock_gettime_ns(CLOCKS["boottime"][0]) - boot > BRACKET_NS:
        raise Refused("PREFLIGHT_DEADLINE_CLOCK_SAMPLE_UNAVAILABLE")
    return wall, boot


def require_future(cutoffs):
    if any(time.clock_gettime_ns(clock) >= cutoffs[name] for name, (clock, _) in CLOCKS.items()):
        raise Refused("PREFLIGHT_DEADLINE_GUARD_EXPIRED")


def verify_readback(evidence, cutoffs):
    if not isinstance(evidence, dict) or evidence.keys() != CLOCKS.keys():
        raise Refused("PREFLIGHT_DEADLINE_READBACK_INVALID")
    fields = {"cutoff_ns", "before_ns", "after_ns", "remaining_ns"}
    for name, row in evidence.items():
        if not isinstance(row, dict) or row.keys() != fields or any(type(value) is not int or value <= 0 for value in row.values()):
            raise Refused("PREFLIGHT_DEADLINE_READBACK_INVALID")
        before, after = row["before_ns"], row["after_ns"]
        sampled = cutoffs[name] - row["remaining_ns"]
        if (row["cutoff_ns"] != cutoffs[name] or not 0 <= after - before <= BRACKET_NS or after >= cutoffs[name]
                or not before - BRACKET_NS <= sampled <= after + BRACKET_NS):
            raise Refused("PREFLIGHT_DEADLINE_READBACK_INVALID")


@contextmanager
def arm(cutoffs):
    lib = _libc()
    timers = {}
    try:
        require_future(cutoffs)
        for name, (clock, tag) in CLOCKS.items():
            event = _SigEvent(tag, signal.SIGKILL, 0)
            timer = ctypes.c_void_p()
            if lib.timer_create(clock, ctypes.byref(event), ctypes.byref(timer)) != 0:
                raise Refused("PREFLIGHT_DEADLINE_TIMER_CREATE", str(ctypes.get_errno()))
            timers[name] = timer
            expiry = _TimerSpec(_TimeSpec(0, 0), _TimeSpec(*divmod(cutoffs[name], NANOSECONDS)))
            if lib.timer_settime(timer, 1, ctypes.byref(expiry), None) != 0:
                raise Refused("PREFLIGHT_DEADLINE_TIMER_ARM", str(ctypes.get_errno()))

        def readback():
            evidence = {}
            for name, (clock, _) in CLOCKS.items():
                remaining = _TimerSpec()
                before = time.clock_gettime_ns(clock)
                if lib.timer_gettime(timers[name], ctypes.byref(remaining)) != 0:
                    raise Refused("PREFLIGHT_DEADLINE_TIMER_READBACK", str(ctypes.get_errno()))
                after = time.clock_gettime_ns(clock)
                if remaining.interval.seconds or remaining.interval.nanoseconds:
                    raise Refused("PREFLIGHT_DEADLINE_READBACK_INVALID")
                evidence[name] = {"cutoff_ns": cutoffs[name], "before_ns": before, "after_ns": after,
                                  "remaining_ns": remaining.value.seconds * NANOSECONDS + remaining.value.nanoseconds}
            verify_readback(evidence, cutoffs)
            return evidence

        yield readback
    finally:
        for timer in timers.values():
            lib.timer_delete(timer)


def verify_process_timers(pid, sample):
    expected = {(clock, tag) for clock, tag in CLOCKS.values()}
    matched = set()
    tags = {tag for _, tag in expected}
    for stanza in re.split(r"(?m)(?=^ID: )", sample):
        timer = re.fullmatch(r"ID: [0-9]+\nsignal: ([0-9]+)/([0-9a-fA-F]+)\nnotify: ([^\n]+)\nClockID: (-?[0-9]+)\s*", stanza)
        if timer is None:
            continue
        sig, tag, notified, clock = timer.groups()
        key = (int(clock), int(tag, 16))
        if key[1] not in tags:
            continue
        if key not in expected or key in matched or int(sig) != signal.SIGKILL or notified != f"signal/pid.{pid}":
            raise Refused("PREFLIGHT_DEADLINE_PROCESS_TIMERS_INVALID")
        matched.add(key)
    if matched != expected:
        raise Refused("PREFLIGHT_DEADLINE_PROCESS_TIMERS_INVALID")
