import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from contextlib import ExitStack
from types import SimpleNamespace

import pytest

from forge_factory.afo import authz
from forge_factory.afo.durable import Refused
from forge_factory.common import canonical_json
from forge_factory.lrtx import pidfd, provider_process, swe3_preflight_cohort as cohort, swe3_preflight_service as service
from forge_factory.lrtx import swe3_tasks as tasks
from forge_factory.lrtx.heterogeneous_preflight import lease

from test_swe3_preflight_cohort import create_case


@pytest.fixture
def managed(create_case):
    try:
        service.manager.manager_identity()
    except (OSError, Refused, subprocess.SubprocessError):
        pytest.skip("Requires an isolated systemd user manager")
    cases = []

    def prepare(*, native=False, resource=True, cap=131072, cpus=None, absolute=False):
        cpus = cpus if cpus is not None else [min(os.sched_getaffinity(0))]
        options = {"cpu_ids": cpus, "memory_max_mib": 128} if resource else None
        case = create_case(native=native, resources=options, retained_bytes=cap, elapsed_ms=12000, absolute=absolute)
        cases.append(case)
        cohort.enroll_cohort(case.detail, case.output, case.authority)
        return case

    try:
        yield prepare
    finally:
        for case in cases:
            state = tasks.read(case.root / cohort.STATE)
            if intent := state["open_attempt"]:
                # The fixture allocated this unique transient unit. Dispose of its retained test record.
                subprocess.run(["systemctl", "--user", "stop", intent["unit"]], capture_output=True, timeout=5)
                subprocess.run(["systemctl", "--user", "reset-failed", intent["unit"]], capture_output=True, timeout=5)


def test_managed_invocation_recovers_lost_start_response(managed, monkeypatch):
    case = managed(native=True)
    launch = service.manager.start
    submissions = []

    def lose_response(*args):
        submissions.append(args[1])
        result = launch(*args)
        assert result.returncode == 0, result.stderr
        raise subprocess.TimeoutExpired("fixture suppressed the successful manager reply", 1)

    monkeypatch.setattr(service.manager, "start", lose_response)
    args = case.detail, case.output, case.authority
    first = service.start_gated(*args, lifetime_ms=10000)
    assert first["status"] == "BOUND"
    proof = first["invocation"]["process"]
    assert service.start_gated(*args, lifetime_ms=10000) == first
    assert submissions == [tasks.read(case.root / cohort.STATE)["open_attempt"]["unit"]]
    assert provider_process.identity(proof["pid"])["start_ticks"] == proof["start_ticks"]
    launch_record = tasks.read(case.root / service.LAUNCH)
    sample = service.manager.unit(launch_record["manager"], launch_record["intent"]["unit"])
    tasks.save(case.root.parent / "managed-start-observation.json",
               {"successful_submissions": len(submissions), "manager": sample, "process": proof})
    with lease(case.root / "worker.lock") as owned:
        assert not owned
    assert not list(case.output.iterdir())
    assert service.stop_gated(case.detail, case.output)["status"] == "STOPPED"


def test_managed_stop_proves_its_own_scope_after_revocation(managed):
    case = managed()
    first = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    assert first["status"] == "BOUND"
    revocations = case.authority.directory / "revoked.txt"
    revocations.write_text(case.authority.grant_id + "\n")
    revocations.chmod(0o600)
    with pytest.raises(Refused, match="AFO_POLICY_CHANGED"):
        service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    peer = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        stopped = service.stop_gated(case.detail, case.output)
        assert stopped["status"] == "STOPPED" and stopped["receipt"]["result"] == "signal"
        assert service.stop_gated(case.detail, case.output) == stopped
        assert peer.poll() is None
    finally:
        peer.terminate()
        peer.wait(timeout=3)
    assert (case.root / service.STOP).is_file() and not list(case.output.iterdir())


def test_managed_wait_manager_times_out_a_suspended_worker(managed):
    case = managed()
    first = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=6000)
    assert first["status"] == "BOUND"
    proof = first["invocation"]["process"]
    state = tasks.read(case.root / cohort.STATE)
    launch = tasks.read(case.root / service.LAUNCH)
    descriptor = pidfd.open_pid(proof["pid"])
    try:
        assert provider_process.identity(proof["pid"])["start_ticks"] == proof["start_ticks"]
        pidfd.send_signal(descriptor, signal.SIGSTOP)
        until = time.monotonic() + 1
        while time.monotonic() < until and provider_process.identity(proof["pid"])["state"] != "T":
            time.sleep(.025)
        assert provider_process.identity(proof["pid"])["state"] == "T"
    finally:
        os.close(descriptor)
    until = time.monotonic() + 6
    while time.monotonic() < until:
        unit = service.manager.unit(launch["manager"], state["open_attempt"]["unit"])
        if unit and unit["ActiveState"] == "failed":
            break
        time.sleep(.1)
    assert unit["InvocationID"] == proof["invocation"] and unit["Result"] == "timeout"
    runtime = unit["ExecMainExitTimestampMonotonic"] - proof["activation_us"]
    assert 0 < runtime <= launch["settings"]["runtime_us"] + launch["settings"]["stop_us"] + service.TIMER_MARGIN_US
    latest = launch["claim_mono_us"] + service.ACTIVATION_US + launch["settings"]["runtime_us"]
    latest += launch["settings"]["stop_us"] + service.TIMER_MARGIN_US
    assert unit["ExecMainExitTimestampMonotonic"] <= latest
    tasks.save(case.root.parent / "managed-timeout-observation.json",
               {"manager": unit, "process": proof, "observed_runtime_us": runtime, "latest_exit_mono_us": latest})
    assert service.stop_gated(case.detail, case.output)["receipt"]["result"] == "timeout"
    assert not list(case.output.iterdir())


def test_absolute_managed_wait_kills_stopped_worker_before_manager_runtime(managed):
    case = managed(native=True, absolute=True)
    bound = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=8500)
    assert bound["status"] == "BOUND"
    proof = bound["invocation"]["process"]
    launch = tasks.read(case.root / service.LAUNCH)
    hello = tasks.read(case.root / service.HELLO)
    cutoffs = launch["settings"]["guard_deadlines_ns"]
    assert hello["schema"] == "forge-c/swe3-preflight-worker/2"
    service.deadline.verify_readback(hello["timers"], cutoffs)
    descriptor = pidfd.open_pid(proof["pid"])
    try:
        pidfd.send_signal(descriptor, signal.SIGSTOP)
        until = time.monotonic() + 1
        while time.monotonic() < until and provider_process.identity(proof["pid"])["state"] != "T":
            time.sleep(.025)
        assert provider_process.identity(proof["pid"])["state"] == "T"
    finally:
        os.close(descriptor)
    until = time.monotonic() + 8
    while time.monotonic() < until:
        unit = service.manager.unit(launch["manager"], launch["intent"]["unit"])
        if unit and unit["ActiveState"] == "failed":
            break
        time.sleep(.025)
    assert unit["InvocationID"] == proof["invocation"] and unit["Result"] == "signal"
    assert unit["ExecMainCode"] == os.CLD_KILLED and unit["ExecMainStatus"] == signal.SIGKILL
    earliest_relative_expiry = proof["activation_us"] + launch["settings"]["runtime_us"]
    assert unit["ExecMainExitTimestampMonotonic"] < earliest_relative_expiry
    assert service.stop_gated(case.detail, case.output)["receipt"]["invocation"] == proof["invocation"]
    tasks.save(case.root.parent / "managed-absolute-observation.json",
               {"manager": unit, "earliest_relative_expiry_us": earliest_relative_expiry, "proof": proof, "hello": hello})
    assert not list(case.output.iterdir())


@pytest.mark.parametrize("clock_step", [-700_000_000, 700_000_000])
def test_absolute_intent_refuses_a_utc_step_between_reserve_and_claim(managed, monkeypatch, clock_step):
    case = managed(absolute=True)
    args = case.detail, case.output, case.authority
    intent = cohort.reserve_attempt(*args, lifetime_ms=10000)["intent"]
    assert intent["schema"] == cohort.ABSOLUTE_INTENT_SCHEMA
    clock = time.time_ns
    monkeypatch.setattr(service.time, "time_ns", lambda: clock() + clock_step)
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("mismatched clock reached dispatch"))
    with pytest.raises(Refused, match="RESERVATION_CLOCK_CHANGED"):
        service.start_gated(*args, lifetime_ms=10000)
    assert tasks.read(case.root / cohort.STATE)["open_attempt"] == intent
    assert not (case.root / service.LAUNCH).exists() and not list(case.output.iterdir())


def test_absolute_intent_refuses_a_replacement_manager_time_namespace(managed, monkeypatch):
    case = managed(absolute=True)
    args = case.detail, case.output, case.authority
    intent = cohort.reserve_attempt(*args, lifetime_ms=10000)["intent"]
    manager_pid = service.manager.manager_identity()["pid"]
    ns = service.deadline.namespace
    monkeypatch.setattr(service.deadline, "namespace", lambda pid: [123, 123] if pid == manager_pid else ns(pid))
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("mismatched namespace reached dispatch"))
    with pytest.raises(Refused, match="NAMESPACE_CHANGED"):
        service.start_gated(*args, lifetime_ms=10000)
    assert tasks.read(case.root / cohort.STATE)["open_attempt"] == intent
    assert not (case.root / service.LAUNCH).exists()


def test_absolute_worker_without_observable_timers_cannot_bind_or_resubmit(managed, monkeypatch):
    case = managed(absolute=True)
    original = service.manager.start
    submitted = []

    def observe_send(*args):
        submitted.append(args[1])
        return original(*args)

    def missing_timers(pid, sample):
        raise Refused("PREFLIGHT_DEADLINE_PROCESS_TIMERS_INVALID")

    monkeypatch.setattr(service.manager, "start", observe_send)
    monkeypatch.setattr(service.deadline, "verify_process_timers", missing_timers)
    for _ in range(2):
        with pytest.raises(Refused, match="PROCESS_TIMERS_INVALID"):
            service.start_gated(case.detail, case.output, case.authority, lifetime_ms=11000)
    state = tasks.read(case.root / cohort.STATE)
    assert submitted == [state["open_attempt"]["unit"]] and state["attempts_reserved"] == 1
    assert (case.root / service.HELLO).is_file() and not (case.root / service.BOUND).exists()
    assert not list(case.output.iterdir())


def test_managed_worker_refuses_late_activation(managed, monkeypatch):
    case = managed()
    launch = service.manager.start

    def deliver_late(*args):
        time.sleep(service.ACTIVATION_US / 1_000_000 + .1)
        result = launch(*args)
        assert result.returncode == 0, result.stderr
        return result

    monkeypatch.setattr(service.manager, "start", deliver_late)
    outcome = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    assert outcome == {"status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_HELLO_UNAVAILABLE"}
    launch_record = tasks.read(case.root / service.LAUNCH)
    unit = service.manager.unit(launch_record["manager"], launch_record["intent"]["unit"])
    assert unit["ActiveEnterTimestampMonotonic"] > launch_record["activation_cutoff_mono_us"]
    assert unit["Result"] == "exit-code"
    assert not (case.root / service.HELLO).exists() and not (case.root / service.BOUND).exists()
    with lease(case.root / "worker.lock") as owned:
        assert owned
    assert not list(case.output.iterdir())


def test_managed_bind_refuses_a_replacement_signed_cohort(managed, monkeypatch):
    case = managed()
    observe = service._observe
    ref = case.authority.grant_id
    grant_path = case.authority.directory / (ref + ".json")
    grant = tasks.read(grant_path)

    def replace_authority_after_observation(*args):
        process = observe(*args)
        case.manifest["resources"]["memory_max_mib"] += 1
        (case.authority.directory / "manifest.json").write_bytes(canonical_json(case.manifest))
        grant["signed_runbook_ref"] = "het-preflight:" + service.worker.identity(case.manifest)
        grant_path.write_bytes(canonical_json(grant))
        authz.sign(grant_path, case.root.parent / "fixture-ed25519").chmod(0o600)
        return process

    monkeypatch.setattr(service, "_observe", replace_authority_after_observation)
    with pytest.raises(Refused, match="PREFLIGHT_SERVICE_BINDING_CHANGED"):
        service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    assert (case.root / service.HELLO).is_file() and not (case.root / service.BOUND).exists()
    assert not list(case.output.iterdir())


def test_managed_stop_of_a_proven_invocation_survives_expired_authority(managed, monkeypatch):
    case = managed()
    args = case.detail, case.output, case.authority
    assert service.start_gated(*args, lifetime_ms=10000)["status"] == "BOUND"

    class PastGrantExpiry(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(case.manifest["expires_epoch_ms"] / 1000 + 1, tz)

    monkeypatch.setattr(cohort, "datetime", PastGrantExpiry)
    with pytest.raises(Refused, match="AFO_POLICY_CHANGED"):
        service.start_gated(*args, lifetime_ms=10000)
    assert service.stop_gated(case.detail, case.output)["status"] == "STOPPED"


def test_manager_unloads_unit_without_retained_terminal_identity(managed):
    case = managed()
    assert service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)["status"] == "BOUND"
    launch = tasks.read(case.root / service.LAUNCH)
    subprocess.run(["systemctl", "--user", "stop", launch["intent"]["unit"]], check=True, capture_output=True, timeout=5)
    assert service.manager.unit(launch["manager"], launch["intent"]["unit"]) is None
    assert service.stop_gated(case.detail, case.output) == {
        "status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_TERMINAL_UNPROVEN"}
    assert (case.root / service.STOP).is_file() and not (case.root / service.STOPPED).exists()


def test_managed_stop_with_open_pidfd_leaves_same_name_replacement_running(managed, monkeypatch):
    case = managed()
    first = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=11000)
    original = first["invocation"]["process"]
    check_target = service._observe_for_stop
    replacement_pid = None

    def replace_after_check(launch, argv, proof):
        nonlocal replacement_pid
        assert check_target(launch, argv, proof)
        name = launch["intent"]["unit"]
        subprocess.run(["systemctl", "--user", "stop", name], check=True, capture_output=True, timeout=5)
        subprocess.run(["systemd-run", "--user", "--quiet", "--unit", name, "--property=Type=exec",
                        "/usr/bin/sleep", "20"], check=True, capture_output=True, timeout=5)
        replacement = service.manager.unit(launch["manager"], name)
        assert replacement["InvocationID"] != original["invocation"] and replacement["MainPID"] > 0
        replacement_pid = replacement["MainPID"]
        return True

    monkeypatch.setattr(service, "_observe_for_stop", replace_after_check)
    with pytest.raises(Refused, match="PREFLIGHT_SERVICE_UNIT_CHANGED"):
        service.stop_gated(case.detail, case.output)
    assert replacement_pid is not None and provider_process.identity(replacement_pid)["state"] != "Z"
    assert (case.root / service.STOP).is_file() and not (case.root / service.STOPPED).exists()
    assert not list(case.output.iterdir())


def test_visible_launch_claim_with_uncertain_sync_cannot_send_on_retry(managed, monkeypatch):
    case = managed()
    args = case.detail, case.output, case.authority
    cohort.reserve_attempt(*args, lifetime_ms=10000)
    sync = cohort._sync
    interrupted = False

    def uncertain_once(fd):
        nonlocal interrupted
        if not interrupted and (case.root / service.LAUNCH).exists():
            interrupted = True
            raise Refused("PREFLIGHT_COHORT_COMMIT_UNCERTAIN")
        return sync(fd)

    monkeypatch.setattr(cohort, "_sync", uncertain_once)
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("uncertain claim was submitted"))
    with pytest.raises(Refused, match="COMMIT_UNCERTAIN"):
        service.start_gated(*args, lifetime_ms=10000)
    assert interrupted and (case.root / service.LAUNCH).is_file()
    assert service.start_gated(*args, lifetime_ms=10000) == {
        "status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_HELLO_UNAVAILABLE"}
    assert not list(case.output.iterdir())


def test_hello_poll_does_not_compete_for_the_worker_commit_lock(managed):
    case = managed()
    with service.progress._native(case.detail) as native, native.lock(blocking=False, single_link=True):
        outcome = service._bind(case.detail, case.output, case.authority, [], {})
    assert outcome == {"status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_HELLO_UNAVAILABLE"}


@pytest.mark.parametrize("observation_s", [0, service.HELLO_WAIT_S + .2])
def test_binding_waits_for_the_short_hello_commit_lock(managed, monkeypatch, observation_s):
    case = managed(absolute=True)
    observed = service._observe
    locked = threading.Event()
    release = threading.Event()
    contended = threading.Event()
    threads = []
    actual_flock = service.progress.fcntl.flock
    target = (case.detail / service.progress.PROGRESS_LOCK).stat()

    def competing_commit():
        with service.progress._native(case.detail) as native, native.lock(single_link=True):
            locked.set()
            release.wait(2)

    def signal_actual_collision(handle, flags):
        try:
            return actual_flock(handle, flags)
        except BlockingIOError:
            info = os.fstat(handle.fileno() if hasattr(handle, "fileno") else handle)
            if locked.is_set() and (info.st_dev, info.st_ino) == (target.st_dev, target.st_ino):
                contended.set()
                release.set()
            raise

    def hello_then_contended(launch, argv):
        proof = observed(launch, argv)
        # A slow manager observation must not consume the separate lock handoff interval.
        time.sleep(observation_s)
        thread = threading.Thread(target=competing_commit)
        threads.append(thread)
        thread.start()
        assert locked.wait(1)
        return proof

    monkeypatch.setattr(service, "_observe", hello_then_contended)
    monkeypatch.setattr(service.progress.fcntl, "flock", signal_actual_collision)
    try:
        result = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
        assert result["status"] == "BOUND" and contended.is_set()
    finally:
        release.set()
        for thread in threads:
            thread.join(2)
            assert not thread.is_alive()


def test_bounded_binding_lock_still_refuses_persistent_contention(managed):
    case = managed()
    with service.progress._native(case.detail) as owner, owner.lock(single_link=True):
        with service.progress._native(case.detail) as contender:
            with pytest.raises(service.progress.Unavailable):
                with contender.lock(blocking=False, single_link=True, wait_until=time.monotonic() + .05):
                    pytest.fail("contended commit lock was not held")


def test_binding_does_not_acquire_after_retry_cutoff(managed, monkeypatch):
    case = managed()
    clock = [1.0]
    with ExitStack() as held:
        owner = held.enter_context(service.progress._native(case.detail))
        held.enter_context(owner.lock(single_link=True))

        def release_after_cutoff(_):
            clock[0] = 2.0
            held.close()

        monkeypatch.setattr(service.progress, "time", SimpleNamespace(
            monotonic=lambda: clock[0], sleep=release_after_cutoff))
        with service.progress._native(case.detail) as contender:
            with pytest.raises(service.progress.Unavailable):
                with contender.lock(blocking=False, single_link=True, wait_until=1.1):
                    pytest.fail("post-cutoff lock acquisition was not refused")


def test_dispatch_refuses_revocation_after_claim_before_manager_send(managed, monkeypatch):
    case = managed()
    observe_manager = service._unchanged_manager

    def revoke_during_manager_observation(launch):
        observe_manager(launch)
        revoked = case.authority.directory / "revoked.txt"
        revoked.write_text(case.authority.grant_id + "\n")
        revoked.chmod(0o600)

    monkeypatch.setattr(service, "_unchanged_manager", revoke_during_manager_observation)
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("revoked reservation was submitted"))
    with pytest.raises(Refused, match="PREFLIGHT_COHORT_AUTHORITY_CHANGED"):
        service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    claim = tasks.read(case.root / service.LAUNCH)
    assert service.manager.unit(claim["manager"], claim["intent"]["unit"]) is None
    with pytest.raises(Refused, match="AFO_POLICY_CHANGED"):
        service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    assert not list(case.output.iterdir())


@pytest.mark.parametrize("wall,boot,reason", [
    (11_000_000_000, 1_500_000_000, "WAIT_EXPIRED"),
    (10_500_000_000, 2_000_000_000, "WAIT_EXPIRED"),
    (10_500_000_000, 1_100_000_000, "CLOCK_CHANGED"),
    (10_100_000_000, 1_500_000_000, "CLOCK_CHANGED"),
])
def test_wait_cutoffs_and_disagreeing_clocks_refuse(wall, boot, reason, monkeypatch):
    launch = {
        "intent": {"deadline_epoch_ms": 11000}, "manager": {"boot_id": "fixture"},
        "claim_epoch_ns": 10_000_000_000, "claim_boot_ns": 1_000_000_000, "deadline_boot_ns": 2_000_000_000,
    }
    monkeypatch.setattr(service.provider_process, "boot_id", lambda: "fixture")
    monkeypatch.setattr(service.time, "time_ns", lambda: wall)
    monkeypatch.setattr(service, "_boot_ns", lambda: boot)
    with pytest.raises(Refused, match=reason):
        service._future(launch)


@pytest.mark.parametrize("final_publication", [False, True])
def test_managed_stop_requires_original_worker_lock_at_each_commit(managed, monkeypatch, final_publication):
    case = managed()
    bound = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    original_lock = case.root / "worker.lock"
    moved = case.root.parent / "original-worker.lock"
    observe_terminal = service._terminal

    def replace_lock():
        original_lock.rename(moved)
        original_lock.touch(mode=0o600)

    def replace_after_terminal(*args):
        terminal = observe_terminal(*args)
        if terminal is not None:
            replace_lock()
        return terminal

    if final_publication:
        monkeypatch.setattr(service, "_terminal", replace_after_terminal)
    else:
        replace_lock()
    try:
        with pytest.raises(Refused, match="PREFLIGHT_SERVICE_STOP_SCOPE_UNPROVEN"):
            service.stop_gated(case.detail, case.output)
        assert not (case.root / service.STOPPED).exists()
        assert (case.root / service.STOP).exists() == final_publication
        if not final_publication:
            assert provider_process.identity(bound["invocation"]["process"]["pid"])["state"] != "Z"
    finally:
        if moved.exists():
            moved.replace(original_lock)
    monkeypatch.setattr(service, "_terminal", observe_terminal)
    assert service.stop_gated(case.detail, case.output)["status"] == "STOPPED"


@pytest.mark.parametrize("mode,reason", [
    ("v1", "SIGNED_RESOURCES_REQUIRED"), ("cpu", "CPU_RESERVATION"), ("storage", "CONTROL_BUDGET"),
    ("policy", "MANIFEST_SCOPE_CHANGED"), ("epoch", "OPERATIONS_FENCED"), ("resources", "GRANT_SCOPE"),
])
def test_managed_invocation_refuses_changed_authority_or_resources(managed, monkeypatch, mode, reason):
    case = managed(resource=mode != "v1", cap=20000 if mode == "storage" else 131072,
                   cpus=[max(os.sched_getaffinity(0)) + 1] if mode == "cpu" else None)
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("refused reservation was submitted"))
    if mode == "policy":
        with case.worker_policy.open("ab") as policy:
            policy.write(b"\n")
    elif mode == "epoch":
        case.intent.set("STOPPED", actor="fixture-owner", reason="stale managed launch epoch")
    elif mode == "resources":
        case.manifest["resources"]["memory_max_mib"] += 1
        (case.authority.directory / "manifest.json").write_bytes(canonical_json(case.manifest))
    with pytest.raises(Refused, match=reason):
        service.start_gated(case.detail, case.output, case.authority, lifetime_ms=10000)
    assert not (case.root / service.LAUNCH).exists()
