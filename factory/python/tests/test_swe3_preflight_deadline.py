import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from forge_factory.afo.durable import Refused
from forge_factory.lrtx import swe3_preflight_deadline as deadline


def test_real_oneshot_timers_have_readback_and_process_identity():
    deadline._libc()
    cutoffs = {name: time.clock_gettime_ns(clock) + 60_000_000_000 for name, (clock, _) in deadline.CLOCKS.items()}
    timers = Path("/proc/self/timers")
    assert timers.read_text() == ""
    with deadline.arm(cutoffs) as readback:
        deadline.verify_readback(readback(), cutoffs)
        sample = timers.read_text()
        deadline.verify_process_timers(os.getpid(), sample)
        with pytest.raises(Refused, match="PROCESS_TIMERS_INVALID"):
            deadline.verify_process_timers(os.getpid() + 1, sample)
        with pytest.raises(Refused, match="PROCESS_TIMERS_INVALID"):
            deadline.verify_process_timers(os.getpid(), sample + sample)
    assert timers.read_text() == ""


def test_partial_arm_releases_created_timers_even_when_first_handle_is_zero(monkeypatch):
    class Libc:
        def __init__(self):
            self.created = 0
            self.removed = []

        def timer_create(self, _clock, _event, timer):
            timer._obj.value = self.created
            self.created += 1
            return 0

        def timer_settime(self, timer, *_):
            return -1 if timer.value else 0

        def timer_delete(self, timer):
            self.removed.append(timer.value)

    lib = Libc()
    monkeypatch.setattr(deadline, "_libc", lambda: lib)
    cutoffs = {name: time.clock_gettime_ns(clock) + 60_000_000_000 for name, (clock, _) in deadline.CLOCKS.items()}
    with pytest.raises(Refused, match="TIMER_ARM"), deadline.arm(cutoffs):
        pytest.fail("partial timer setup crossed the admission gate")
    assert lib.removed == [None, 1]


def test_readback_refuses_disarmed_early_and_late_clock_samples():
    valid = {"cutoff_ns": 10_000_000_000, "before_ns": 1_000_000_000, "after_ns": 1_000_001_000,
             "remaining_ns": 9_000_000_000}
    cutoffs = dict.fromkeys(deadline.CLOCKS, valid["cutoff_ns"])
    deadline.verify_readback(dict.fromkeys(deadline.CLOCKS, valid), cutoffs)
    for changed in (0, 8_000_000_000, 9_500_000_000):
        evidence = {"realtime": valid, "boottime": {**valid, "remaining_ns": changed}}
        with pytest.raises(Refused, match="READBACK_INVALID"):
            deadline.verify_readback(evidence, cutoffs)


@pytest.mark.parametrize("child_inode,offset", [(20, 0), (10, -5)])
def test_namespace_refuses_child_namespace_mismatch_or_shifted_clock(monkeypatch, child_inode, offset):
    entries = {
        "ns/time": SimpleNamespace(stat=lambda: SimpleNamespace(st_dev=4, st_ino=10)),
        "ns/time_for_children": SimpleNamespace(stat=lambda: SimpleNamespace(st_dev=4, st_ino=child_inode)),
        "timens_offsets": SimpleNamespace(read_text=lambda: f"monotonic 0 0\nboottime {offset} 0\n"),
    }

    class Process:
        def __truediv__(self, path):
            return entries[path]

    monkeypatch.setattr(deadline, "Path", lambda _: Process())
    with pytest.raises(Refused, match="NAMESPACE_CHANGED"):
        deadline.namespace(37)
