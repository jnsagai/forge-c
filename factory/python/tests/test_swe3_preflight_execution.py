import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

from forge_factory.afo.durable import Refused
from forge_factory.common import sha256_file
from forge_factory.lrtx import pidfd, provider_process, swe3_preflight_cohort as cohort, swe3_preflight_execution as execution
from forge_factory.lrtx import swe3_preflight_service as service, swe3_tasks as tasks

from test_swe3_preflight_cohort import create_case


@pytest.fixture
def executable(create_case, request):
    try:
        service.manager.manager_identity()
    except (OSError, Refused, subprocess.SubprocessError):
        pytest.skip("Requires an isolated systemd user manager")
    from swe3_cpu_preflight import design

    fixture = os.environ.get("FORGE_HET_NATIVE_FIXTURE")
    if not fixture:
        pytest.skip("Set FORGE_HET_NATIVE_FIXTURE to the prepared native five-check replay")
    jar = design.plantuml_jar()
    launcher = shutil.which("java")
    assert jar is not None and launcher is not None
    jar, java = Path(jar).resolve(strict=True), Path(launcher).resolve(strict=True)
    limits = {"retained_bytes": 290_000, "attempts": 2, "checks": 5, "elapsed_ms": 36000}
    limits.update(getattr(request, "param", {}))
    case = create_case(native=True, render_archive=fixture, resources={"cpu_ids": [min(os.sched_getaffinity(0))],
                       "memory_max_mib": 512}, toolchain={"java": str(java), "java_sha256": sha256_file(java),
                       "jar": str(jar), "jar_sha256": sha256_file(jar)}, **limits)
    cohort.enroll_cohort(case.detail, case.output, case.authority)
    try:
        yield case
    finally:
        state = tasks.read(case.root / cohort.STATE)
        intents = [item["intent"] for item in state["settled"]]
        if state["open_attempt"] is not None:
            intents.append(state["open_attempt"])
        for intent in intents:
            subprocess.run(["systemctl", "--user", "stop", intent["unit"]], capture_output=True, timeout=5)
            subprocess.run(["systemctl", "--user", "reset-failed", intent["unit"]], capture_output=True, timeout=5)


def _settle(case):
    until = time.monotonic() + 15
    while time.monotonic() < until:
        result = service.settle_gated(case.detail, case.output)
        if result["status"] == "SETTLED":
            return result
        time.sleep(.075)
    pytest.fail(f"private worker did not settle: {result}")


def test_real_managed_checker_resumes_same_order_and_matches_offline_report(executable):
    from swe3_cpu_preflight import checkpoints, load_order, preflight

    case = executable
    order = load_order(case.detail)
    entries = list(checkpoints(case.detail, order))
    assert len(entries) == 5 and sum(kind == "diagram" for kind, *_ in entries) == 1
    args = case.detail, case.output, case.authority
    assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
    first = _settle(case)
    assert first["settlement"]["status"] == "BACKLOG", first
    state = tasks.read(case.root / cohort.STATE)
    initial = state["settled"][0]["intent"]
    result_path = case.root / cohort.control_name(initial, cohort.RESULT)
    first_result = tasks.read(result_path)
    assert (first_result["checked"], first_result["cached"], first_result["pending"]) == (3, 0, 2)
    assert service.settle_gated(case.detail, case.output) == first
    assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
    second = _settle(case)
    assert second["settlement"]["status"] == "PASS", second
    state = tasks.read(case.root / cohort.STATE)
    latest = state["settled"][1]["intent"]
    result = tasks.read(case.root / cohort.control_name(latest, cohort.RESULT))
    assert (result["checked"], result["cached"], result["pending"]) == (5, 3, 0)
    assert initial["checks"] == 3 and latest["checks"] == 2 and initial["unit"] != latest["unit"]
    assert (state["attempts_reserved"], state["checks_reserved"], state["elapsed_reserved_ms"]) == (2, 5, 36000)
    assert state["open_attempt"] is None
    assert not (case.output / initial["order"] / "latest.json").exists()
    report = tasks.read(case.output / order["order_sha256"] / (result["input_sha256"] + ".json"))
    reference = case.root.parent / "ordinary-reference"
    reference.mkdir(mode=0o700)
    reference_output = reference / "preflight"
    reference_output.mkdir(mode=0o700)
    assert report == preflight(case.detail, reference_output, 1)
    with pytest.raises(Refused, match="LIFETIME_EXHAUSTED|ATTEMPT_OR_CHECK_LIMIT"):
        service.start_gated(*args, lifetime_ms=6000)
    assert report["model_calls"] == 0


@pytest.mark.parametrize("executable", [{"attempts": 3, "checks": 10, "elapsed_ms": 54000}], indirect=True)
def test_live_native_stage_lock_settles_stage_busy_and_keeps_checks_for_retry(executable):
    from forge_factory.lrtx import swe3_preflight_progress as progress

    case = executable
    args = case.detail, case.output, case.authority
    assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
    assert _settle(case)["settlement"]["status"] == "BACKLOG"
    # The native stage scope holds acceptance.lock for the whole stage. Hold it the same way.
    with progress._native(case.detail) as native, native.lock("acceptance.lock", single_link=True):
        assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
        intent = tasks.read(case.root / cohort.STATE)["open_attempt"]
        result_path = case.root / cohort.control_name(intent, cohort.RESULT)
        until = time.monotonic() + 15
        while time.monotonic() < until and not result_path.is_file():
            time.sleep(.05)
        result = tasks.read(result_path)
        refused = None
        while time.monotonic() < until and refused is None:
            try:
                assert service.settle_gated(case.detail, case.output)["status"] == "UNRESOLVED"
            except progress.Busy as exc:
                refused = exc
            time.sleep(.05)
        assert refused is not None and refused.lock_name == "acceptance.lock"
    assert (result["status"], result["reason"]) == ("STAGE_BUSY", "PREFLIGHT_NATIVE_STAGE_BUSY:acceptance.lock")
    assert result["evidence_sha256"] is None and result["attempt_sha256"] is None
    busy = _settle(case)
    assert busy["settlement"]["status"] == "STAGE_BUSY" and busy["settlement"]["terminal"]["exit_status"] == 0
    state = tasks.read(case.root / cohort.STATE)
    assert (state["attempts_reserved"], state["open_attempt"]) == (2, None)
    assert not list((case.output / intent["order"]).glob("[0-9a-f]*.json"))
    assert len(list((case.output / intent["order"] / "checks").glob("*.json"))) == 5
    assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
    final = _settle(case)
    assert final["settlement"]["status"] == "PASS", final
    state = tasks.read(case.root / cohort.STATE)
    latest = tasks.read(case.root / cohort.control_name(state["settled"][2]["intent"], cohort.RESULT))
    assert (latest["checked"], latest["cached"], latest["pending"]) == (5, 5, 0)


@pytest.mark.parametrize(("status", "lock", "downgraded"), [
    ("PASS", "acceptance.lock", True), ("FINDINGS", "acceptance.lock", True),
    ("BACKLOG", "acceptance.lock", False), ("PASS", "cpu-preflight-progress.lock", False),
])
def test_completed_result_becomes_stage_busy_when_a_stage_starts_before_publication(monkeypatch, status, lock, downgraded):
    from forge_factory.lrtx import swe3_preflight_progress as progress

    published = []

    def publish(store, native, output_fd, worker_fd, launch, result, report):
        published.append((result, report))
        if len(published) == 1:
            raise progress.Busy(lock)

    monkeypatch.setattr(execution, "_publish_result", publish)
    result, report = {"status": status}, {"rows": []}
    if not downgraded:
        with pytest.raises(progress.Busy):
            execution._publish_settled(None, None, 3, 4, {}, result, report)
        assert published == [(result, report)]
        return
    execution._publish_settled(None, None, 3, 4, {}, result, report)
    assert published[0] == (result, report)
    busy, claimed = published[1]
    assert claimed is None and len(published) == 2
    assert (busy["status"], busy["reason"]) == ("STAGE_BUSY", "PREFLIGHT_NATIVE_STAGE_BUSY:acceptance.lock")
    assert busy["evidence_sha256"] is None and busy["attempt_sha256"] is None


def test_busy_progress_lock_during_downgraded_publication_publishes_nothing_and_settles_interrupted(monkeypatch):
    from forge_factory.lrtx import swe3_preflight_progress as progress

    published = []

    def publish(store, native, output_fd, worker_fd, launch, result, report):
        published.append((result, report))
        # The stage holds acceptance.lock, then a native publication holds the commit lock past the handoff.
        raise progress.Busy("acceptance.lock" if len(published) == 1 else progress.PROGRESS_LOCK)

    monkeypatch.setattr(execution, "_publish_result", publish)
    result, report = {"status": "PASS"}, {"rows": []}
    with pytest.raises(progress.Busy) as refused:
        execution._publish_settled(None, None, 3, 4, {}, result, report)
    assert refused.value.lock_name == progress.PROGRESS_LOCK == "cpu-preflight-progress.lock"
    assert published[0] == (result, report) and len(published) == 2
    assert published[1][0]["status"] == "STAGE_BUSY" and published[1][1] is None
    # The worker exits with the exception and no RESULT record, so settlement classifies the attempt INTERRUPTED.
    terminal = {"result": "exit-code", "exit_code": os.CLD_EXITED, "exit_status": 1}
    assert execution._result_status(None, None, {}, None, terminal, False) == "INTERRUPTED"


def test_renderer_is_byte_equivalent_to_the_ordinary_renderer(executable):
    from forge_factory.lrtx.swe3_design import render_diagram

    text = "@startuml\nclass Qualification\nQualification --> Qualification\n@enduml\n"
    with execution._renderer(executable.manifest["toolchain"]) as renderer:
        assert render_diagram(text, pinned_tool=renderer) == render_diagram(text)


def test_durable_settlement_replays_after_state_failure_and_unit_unload(executable, monkeypatch):
    case = executable
    assert service.start_gated(case.detail, case.output, case.authority, lifetime_ms=18000)["status"] == "BOUND"
    original = cohort._write

    def interrupt_before_state(fd, stage, target, raw):
        if target == cohort.STATE and (case.root / "attempt-1-managed-settlement.json").is_file():
            raise Refused("FIXTURE_STATE_COMMIT_INTERRUPTED")
        original(fd, stage, target, raw)

    monkeypatch.setattr(cohort, "_write", interrupt_before_state)
    with pytest.raises(Refused, match="FIXTURE_STATE_COMMIT_INTERRUPTED"):
        _settle(case)
    receipt = tasks.read(case.root / "attempt-1-managed-settlement.json")
    open_intent = tasks.read(case.root / cohort.STATE)["open_attempt"]
    subprocess.run(["systemctl", "--user", "stop", open_intent["unit"]], check=True, capture_output=True, timeout=5)
    launch = tasks.read(case.root / "attempt-1-managed-launch.json")
    assert service.manager.unit(launch["manager"], open_intent["unit"]) is None
    monkeypatch.setattr(cohort, "_write", original)
    assert service.settle_gated(case.detail, case.output) == {"status": "SETTLED", "settlement": receipt}
    state = tasks.read(case.root / cohort.STATE)
    assert state["open_attempt"] is None and state["attempts_reserved"] == 1
    assert state["settled"][0]["settlement_sha256"] == receipt["sha256"]


def test_stopping_real_managed_checker_reaps_its_renderer_and_preserves_peer(executable):
    case = executable
    bound = service.start_gated(case.detail, case.output, case.authority, lifetime_ms=18000)
    proof = bound["invocation"]["process"]
    peer = subprocess.Popen(["/usr/bin/sleep", "20"])
    child = None
    try:
        until = time.monotonic() + 6
        while time.monotonic() < until and child is None:
            path = Path(f"/proc/{proof['pid']}/task/{proof['pid']}/children")
            for entry in path.read_text().split():
                candidate = int(entry)
                try:
                    command = Path(f"/proc/{candidate}/cmdline").read_bytes()
                except FileNotFoundError:
                    continue
                if b"-DPLANTUML_SECURITY_PROFILE=SECURE" in command:
                    child = candidate
                    break
            time.sleep(.005)
        assert child is not None
        descriptor = pidfd.open_pid(child)
        try:
            group = Path(f"/proc/{child}/cgroup").read_text().strip()
            assert group == f"0::{proof['cgroup']}"
            pidfd.send_signal(descriptor, signal.SIGSTOP)
            until = time.monotonic() + 1
            while time.monotonic() < until and provider_process.identity(child)["state"] != "T":
                time.sleep(.005)
            assert provider_process.identity(child)["state"] == "T"
        finally:
            os.close(descriptor)
        revoked = case.authority.directory / "revoked.txt"
        revoked.write_text(case.authority.grant_id + "\n")
        revoked.chmod(0o600)
        stopped = service.stop_gated(case.detail, case.output)
        assert stopped["status"] == "STOPPED" and stopped["receipt"]["invocation"] == proof["invocation"]
        renderer = provider_process.identity(child)
        assert renderer is None or renderer["state"] == "Z"
        assert peer.poll() is None
        assert service.settle_gated(case.detail, case.output)["settlement"]["status"] == "INTERRUPTED"
        state = tasks.read(case.root / cohort.STATE)
        assert state["open_attempt"] is None and state["checks_reserved"] == 3
        assert not list(case.output.rglob("latest.json"))
    finally:
        peer.terminate()
        peer.wait(timeout=3)


@pytest.mark.parametrize(("executable", "reason"), [
    ({"attempts": 1}, "ATTEMPT_OR_CHECK_LIMIT"),
    ({"checks": 3}, "ATTEMPT_OR_CHECK_LIMIT"),
    ({"elapsed_ms": 18000}, "LIFETIME_EXHAUSTED"),
], indirect=["executable"])
def test_each_signed_cumulative_budget_denies_an_additional_service(executable, reason, monkeypatch):
    case = executable
    args = case.detail, case.output, case.authority
    assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
    assert _settle(case)["settlement"]["status"] == "BACKLOG"
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("cumulative exhaustion reached the manager"))
    with pytest.raises(Refused, match=reason):
        service.start_gated(*args, lifetime_ms=6500)
    state = tasks.read(case.root / cohort.STATE)
    assert state["open_attempt"] is None and state["attempts_reserved"] == 1


@pytest.mark.parametrize("clock", ["utc", "boottime"])
def test_provably_unsent_attempt_settles_with_retained_storage_at_reservation_limit(executable, monkeypatch, clock):
    case = executable
    args = case.detail, case.output, case.authority
    intent = cohort.reserve_attempt(*args, lifetime_ms=1200)["intent"]
    with service.progress._native(case.detail) as native, native.worker_output(case.output) as (worker_fd, output_fd):
        records = cohort._inventory(worker_fd, service=True)
        used = cohort.execution_room(records, output_fd, intent, intent["order"])
        artifact_directory = case.output / intent["order"] / "checks"
        artifact_directory.parent.mkdir(mode=0o700)
        artifact_directory.mkdir(mode=0o700)
        stage = artifact_directory / ("." + "a" * 64 + ".json.stage")
        # Represent a private interrupted staging write that occupies the remaining evidence allowance.
        stage.touch(mode=0o600)
        with stage.open("wb") as handle:
            handle.truncate(case.manifest["limits"]["bytes"] - used)
        assert cohort.execution_room(records, output_fd, intent, intent["order"]) == case.manifest["limits"]["bytes"]
    if clock == "utc":
        monkeypatch.setattr(execution.time, "time_ns", lambda: intent["deadline_epoch_ms"] * 1_000_000 + 1)
    else:
        real_read = execution.time.clock_gettime_ns
        lifetime = intent["runtime_ms"] + intent["stop_grace_ms"]
        monkeypatch.setattr(execution.time, "time_ns", lambda: (intent["deadline_epoch_ms"] - lifetime - 100) * 1_000_000)
        monkeypatch.setattr(execution.time, "clock_gettime_ns",
                            lambda mode: intent["reserved_boottime_ns"] + lifetime * 1_000_000
                            if mode == time.CLOCK_BOOTTIME else real_read(mode))
    settled = service.settle_gated(case.detail, case.output)
    assert settled["settlement"]["status"] == "UNSENT_EXPIRED"
    assert settled["settlement"]["bytes_retained"] == stage.stat().st_size
    assert stage.is_file() and tasks.read(case.root / cohort.STATE)["open_attempt"] is None


def test_lost_bound_reply_returns_terminal_only_with_retained_manager_identity(executable, monkeypatch):
    case = executable
    args = case.detail, case.output, case.authority
    bound = service.start_gated(*args, lifetime_ms=18000)
    assert bound["status"] == "BOUND"
    launch = tasks.read(case.root / "attempt-1-managed-launch.json")
    argv = service._argv(case.detail, case.output, launch["intent"]["nonce"])
    until = time.monotonic() + 10
    while time.monotonic() < until:
        if observed := service._terminal(launch, argv, bound["invocation"]["process"]):
            break
        time.sleep(.025)
    assert observed["result"] == "success"
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("lost reply started a duplicate"))
    assert service.start_gated(*args, lifetime_ms=18000) == {
        "status": "TERMINAL", "invocation": bound["invocation"], "terminal": observed}
    subprocess.run(["systemctl", "--user", "stop", launch["intent"]["unit"]], check=True, capture_output=True, timeout=5)
    assert service.manager.unit(launch["manager"], launch["intent"]["unit"]) is None
    assert service.start_gated(*args, lifetime_ms=18000) == {
        "status": "UNRESOLVED", "reason": "PREFLIGHT_SERVICE_TERMINAL_UNPROVEN"}
    assert service.settle_gated(case.detail, case.output)["status"] == "UNRESOLVED"
    assert tasks.read(case.root / cohort.STATE)["attempts_reserved"] == 1


def test_durable_unsent_settlement_fences_start_after_utc_reversal(executable, monkeypatch):
    case = executable
    args = case.detail, case.output, case.authority
    intent = cohort.reserve_attempt(*args, lifetime_ms=18000)["intent"]
    original = cohort._write

    def interrupt_before_state(fd, stage, target, raw):
        if target == cohort.STATE:
            raise Refused("FIXTURE_STATE_COMMIT_INTERRUPTED")
        original(fd, stage, target, raw)

    with monkeypatch.context() as hooks:
        hooks.setattr(execution.time, "time_ns", lambda: intent["deadline_epoch_ms"] * 1_000_000 + 1)
        hooks.setattr(cohort, "_write", interrupt_before_state)
        with pytest.raises(Refused, match="FIXTURE_STATE_COMMIT_INTERRUPTED"):
            service.settle_gated(case.detail, case.output)
    settlement = tasks.read(case.root / "attempt-1-managed-settlement.json")
    assert not execution._unsent_expired(intent)
    monkeypatch.setattr(service.manager, "start", lambda *_: pytest.fail("durably closed attempt reached the manager"))
    with pytest.raises(Refused, match="SETTLEMENT_PENDING"):
        service.start_gated(*args, lifetime_ms=18000)
    assert service.settle_gated(case.detail, case.output) == {"status": "SETTLED", "settlement": settlement}
    assert not (case.root / "attempt-1-managed-launch.json").exists()
    assert tasks.read(case.root / cohort.STATE)["attempts_reserved"] == 1


def test_added_native_checkpoint_makes_completed_private_result_stale(executable):
    from forge_factory.lrtx import swe3_phase, swe3_preflight_progress, swe3_order

    case = executable
    args = case.detail, case.output, case.authority
    assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
    assert _settle(case)["settlement"]["status"] == "BACKLOG"
    assert service.start_gated(*args, lifetime_ms=18000)["status"] == "BOUND"
    raw_result = case.root / "attempt-2-managed-result.json"
    until = time.monotonic() + 10
    while not raw_result.exists() and time.monotonic() < until:
        time.sleep(.025)
    assert tasks.read(raw_result)["status"] == "PASS"
    archived_detail = Path(os.environ["FORGE_HET_NATIVE_REVIEW_FIXTURE"])
    archived = swe3_order.load_order(archived_detail)
    order = swe3_order.load_order(case.detail)
    unit = archived["units"][0]
    scope = f"{unit['id']}-{unit['operations'][0]['operation']}"
    step = "operation-specifications"
    archived_receipt = swe3_phase.checkpoint(archived_detail, archived, scope, step)
    assert not (case.detail / "stages" / f"unit-{scope}-{step}.json").exists()
    with swe3_preflight_progress.stage_scope(case.detail, True, None):
        swe3_phase.checkpoint(case.detail, order, scope, step, lambda: archived_receipt)
    assert _settle(case)["settlement"]["status"] == "VERSION_CONFLICT"
    assert not list(case.output.rglob("latest.json"))
