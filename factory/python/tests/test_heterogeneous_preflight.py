import json
import os
import runpy
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from forge_factory.common import REPO_ROOT, sha256_file
from forge_factory.lrtx import swe3_preflight_progress as progress, swe3_tasks as tasks
from forge_factory.lrtx.heterogeneous_preflight import (
    CycleTimeout, MANAGED_ROOT_PREFIX, ManagedOutput, Resources, WorkerBusy, lease, read_selection,
)

from test_swe3_preflight_selection import create_case, managed_selection
from test_swe3_preflight_execution import _settle


@pytest.fixture
def lane(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import swe3_cpu_preflight as worker

    units = [{"id": "SWU-LL-01", "component": "LL_Serial", "operations": [{"operation": op} for op in (
        "LL_Serial_Reset", "LL_Serial_Read", "LL_Serial_Start")]}]
    order = {"order_sha256": tasks.identity("serial"), "architecture": "/fixture/design", "source": "/fixture/source",
             "input_receipt": tasks.identity("upstream"), "units": units}
    detail = tmp_path / "detail"
    output = tmp_path / "worker" / "preflight"
    policy = tmp_path / "plan.yaml"
    bundle = {"handoff": {"receipt_sha256": order["input_receipt"]}}
    monkeypatch.setattr(worker, "load_order", lambda path: order)
    monkeypatch.setattr(worker.phase, "open_sources", lambda *_: bundle)
    monkeypatch.setattr(worker.design, "plantuml_jar", lambda: None)
    monkeypatch.setattr(worker.design, "operation_sources", lambda *_: {"code": {"path": "peripheral.h"}})
    monkeypatch.setattr(worker.Resources, "sample", lambda: Resources(8, 24, 32768, 3.0))
    monkeypatch.setattr(worker.design, "specification_authority_issues", lambda *_: [])
    monkeypatch.setattr(worker.design, "specification_behavior_issues", lambda *_: [])

    def settings(enabled=True, checks_per_cycle=1):
        policy.write_text(
            "schema: forge-c/heterogeneous-preflight-policy/1\n"
            f"enabled: {'true' if enabled else 'false'}\n"
            "workers: 1\nreserved_cores: 4\nminimum_available_mib: 16384\nmaximum_load_fraction: 0.75\n"
            f"checks_per_cycle: {checks_per_cycle}\n"
            "deadline_seconds: 30\n",
            encoding="utf-8",
        )

    def write(op, statement="Use the approved value."):
        binding = f"SWU-LL-01-{op}"
        stage = "operation-specifications"
        body = {"order": order["order_sha256"], "scope": binding, "step": stage,
                "evidence": {"answer": {"items": [{"statement": statement, "authority": "peripheral.h"}]}}}
        tasks.save(detail / "stages" / f"unit-{binding}-{stage}.json", {**body, "sha256": tasks.identity(body)})

    settings()
    write("LL_Serial_Reset")
    return worker, detail, output, policy, settings, write


def test_disabled_and_pressure_have_no_lane_side_effects(lane, monkeypatch):
    worker, detail, output, policy, settings, _ = lane
    reads = []
    monkeypatch.setattr(worker, "load_order", lambda *_: reads.append(True))
    settings(enabled=False)
    assert worker.run_lane(detail, output, policy)["status"] == "DISABLED"
    settings()
    monkeypatch.setattr(worker.Resources, "sample", lambda: Resources(8, 24, 8000, 3.0))
    assert worker.run_lane(detail, output, policy)["status"] == "MEMORY_HEADROOM"
    monkeypatch.setattr(worker.Resources, "sample", lambda: Resources(8, 24, 32768, 22.0))
    assert worker.run_lane(detail, output, policy)["status"] == "CPU_PRESSURE"
    assert not reads and not output.parent.exists()


def test_bounded_work_caches_evidence_and_does_not_change_native_work(lane, monkeypatch):
    worker, detail, output, policy, _, write = lane
    write("LL_Serial_Read")
    called = []

    def behavior(_bundle, op, *_):
        called.append(op)
        return ["READ:unsupported result"] if op.endswith("Read") else []

    monkeypatch.setattr(worker.design, "specification_behavior_issues", behavior)
    original = {p.name: p.read_bytes() for p in (detail / "stages").iterdir()}
    first = worker.run_lane(detail, output, policy)
    assert (first["status"], first["checked"], first["pending"], first["cached"]) == ("BACKLOG", 1, 1, 0)
    assert first["evidence_sha256"] is None
    second = worker.run_lane(detail, output, policy)
    assert (second["status"], second["checked"], second["pending"], second["cached"]) == ("FINDINGS", 2, 0, 1)
    third = worker.run_lane(detail, output, policy)
    assert third["evidence_sha256"] == second["evidence_sha256"]
    assert (third["model_calls"], third["cached"]) == (0, 2)
    assert called == ["LL_Serial_Reset", "LL_Serial_Read"]
    assert {p.name: p.read_bytes() for p in (detail / "stages").iterdir()} == original


def test_existing_worker_lease_prevents_duplicate_attempt(lane):
    worker, detail, output, policy, *_ = lane
    with lease(output.parent / "worker.lock") as owned:
        assert owned
        result = worker.run_lane(detail, output, policy)
        assert result["status"] == "LEASE_BUSY"
        assert not output.exists()
    assert worker.run_lane(detail, output, policy)["status"] == "PASS"


@pytest.mark.parametrize("outcome", ["CANCELLED", "TIMED_OUT", "FAILED", "VERSION_CONFLICT"])
def test_failure_never_publishes_a_complete_report_and_releases_the_lease(lane, monkeypatch, outcome):
    worker, detail, output, policy, settings, write = lane

    def behavior(_bundle, op, *_):
        if outcome == "CANCELLED":
            settings(enabled=False)
        elif outcome == "FAILED":
            raise RuntimeError("tool failed")
        elif outcome == "VERSION_CONFLICT":
            write(op, "Changed version.")
        return []

    monkeypatch.setattr(worker.design, "specification_behavior_issues", behavior)
    if outcome == "TIMED_OUT":
        def timeout(_):
            raise CycleTimeout("PREFLIGHT_CYCLE_DEADLINE")

        monkeypatch.setattr(worker, "checkpoint", timeout)

    record = worker.run_lane(detail, output, policy)
    assert record["status"] == outcome
    assert list((output / "attempts").glob("*.json"))
    assert all(path.parent.name == "attempts" for path in output.glob("*/*.json"))
    with lease(output.parent / "worker.lock") as owned:
        assert owned


def test_fences_a_repeat_failure_until_inputs_change(lane, monkeypatch):
    worker, detail, output, policy, _, write = lane

    def broken(*_):
        raise RuntimeError("tool failed")

    monkeypatch.setattr(worker.design, "specification_behavior_issues", broken)
    assert [worker.run_lane(detail, output, policy)["status"] for _ in range(4)] == [
        "FAILED", "FAILED", "FAILED", "QUARANTINED",
    ]
    write("LL_Serial_Reset", "Use revised evidence.")
    monkeypatch.setattr(worker.design, "specification_behavior_issues", lambda *_: [])
    assert worker.run_lane(detail, output, policy)["status"] == "PASS"


def test_inspection_consumes_only_matching_sealed_evidence(bound_reader):
    """The production reader attaches only the pinned report whose row matches the current checkpoint."""
    case = bound_reader
    approved = case.current()
    assert case.worker.main(case.attach) == 0
    assert case.projected(approved) == {"report_sha256": case.attach[-1], "operations": 1, "findings": 0}
    revised = case.revise("Use the revised source.")
    assert case.projected(revised) is None
    assert case.projected(approved) is None
    case.revise(approved)
    assert case.projected(approved)["report_sha256"] == case.attach[-1]
    case.marker.write_text("{}", encoding="utf-8")
    assert case.worker.main(case.attach) == 2
    assert case.projected(approved)["report_sha256"] == case.attach[-1]
    state = case.detail / progress.STATE
    pinned = tasks.read(state)
    tasks.save(state, {**pinned, "pointer": {**pinned["pointer"], "receipt": "0" * 64}})
    assert case.projected(approved) is None


def test_offline_comparison_reports_identical_evidence_and_no_delivery_rate(lane, tmp_path, monkeypatch):
    from benchmark_heterogeneous_preflight import compare

    _, detail, _, policy, _, write = lane
    write("LL_Serial_Read")
    monkeypatch.chdir(tmp_path)
    result = compare(detail, policy, Path("replay.json"), repeats=3, max_cycles=3)
    assert result["all_equivalent"]
    assert result["accepted_factory_artifacts_per_hour"] is None
    assert {row["lane"]["cycles"] for row in result["rows"]} == {2}
    assert result["matching_timings"].keys() == {"baseline", "lane"}


def test_ordinary_entry_points_refuse_reserved_namespace_before_work(lane, tmp_path, monkeypatch):
    from benchmark_heterogeneous_preflight import compare

    worker, detail, _, policy, *_ = lane
    managed = tmp_path / (MANAGED_ROOT_PREFIX + "a" * 32)
    alias = tmp_path / "ordinary-appearing"
    alias.symlink_to(managed, target_is_directory=True)

    def unexpected_check(*args, **kwargs):
        pytest.fail("An ordinary writer entered the checker for a managed destination")

    monkeypatch.setattr(worker, "_preflight", unexpected_check)
    for destination in (managed, managed / "preflight", managed / "other" / "nested", alias / "preflight"):
        with pytest.raises(ManagedOutput, match="PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION"):
            worker.preflight(detail, destination, 1)
        result = worker.run_lane(detail, destination, policy)
        assert (result["status"], result["reason"]) == ("FAILED", "PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION")
        with pytest.raises(ManagedOutput, match="PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION"):
            compare(detail, policy, destination / "comparison.json", 1, 1)
    assert not managed.exists()
    assert not (tmp_path / "worker.lock").exists()

    native_detail = tmp_path / "orders" / "REPLAY" / "detailed-design"
    native_detail.mkdir(parents=True)
    tasks.save(native_detail / "offline_review.json", {"state": "COMPLETE"})
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "factory/python")}
    for script, args in (
        ("swe3_cpu_preflight.py", [str(native_detail), str(alias / "preflight")]),
        ("swe3_cpu_preflight.py", [str(native_detail), str(alias / "preflight"), "--active-only"]),
        ("benchmark_heterogeneous_preflight.py", [str(native_detail), "--policy", str(policy), "--output", str(alias / "comparison.json")]),
    ):
        finished = subprocess.run([sys.executable, str(REPO_ROOT / "tools" / script), *args], env=env,
                                  capture_output=True, text=True, timeout=10)
        assert finished.returncode == 2 and "PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION" in finished.stderr
        assert not managed.exists()


def test_ordinary_entry_point_refuses_linked_result_directories(lane, tmp_path):
    worker, detail, output, _, *_ = lane
    managed = tmp_path / (MANAGED_ROOT_PREFIX + "0" * 32)
    managed.mkdir(mode=0o700)
    output.parent.mkdir(mode=0o700)
    output.mkdir()
    location = output / worker.load_order(detail)["order_sha256"]
    location.symlink_to(managed, target_is_directory=True)
    with pytest.raises(ManagedOutput, match="REQUIRES_ADMISSION"):
        worker.preflight(detail, output, 1)
    location.unlink()
    location.mkdir()
    (location / "checks").symlink_to(managed, target_is_directory=True)
    with pytest.raises(ManagedOutput, match="REQUIRES_ADMISSION"):
        worker.preflight(detail, output, 1)
    assert not list(managed.iterdir())


def test_benchmark_refuses_replaced_report_parent(lane, tmp_path, monkeypatch, capsys):
    import benchmark_heterogeneous_preflight as benchmark

    _, _, _, policy, *_ = lane
    managed = tmp_path / (MANAGED_ROOT_PREFIX + "0" * 32)
    managed.mkdir(mode=0o700)
    output_root = tmp_path / "ordinary-report"
    output_root.mkdir()
    native_detail = tmp_path / "orders" / "REPLAY" / "detailed-design"
    native_detail.mkdir(parents=True)
    load = benchmark.Policy.load

    def redirect(path):
        current = load(path)
        output_root.rmdir()
        output_root.symlink_to(managed, target_is_directory=True)
        return current

    monkeypatch.setattr(benchmark.Policy, "load", redirect)
    monkeypatch.setattr(sys, "argv", ["benchmark", str(native_detail), "--policy", str(policy), "--output", str(output_root / "result.json")])
    with pytest.raises(SystemExit) as exc:
        benchmark.main()
    assert exc.value.code == 2 and "PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION" in capsys.readouterr().err
    assert not list(managed.iterdir())


def test_benchmark_refuses_a_link_to_another_ordinary_report(lane, tmp_path, monkeypatch, capsys):
    import benchmark_heterogeneous_preflight as benchmark

    _, _, _, policy, *_ = lane
    native_detail = tmp_path / "orders" / "REPLAY" / "detailed-design"
    native_detail.mkdir(parents=True)
    expected_parent = tmp_path / "actual-report"
    expected_parent.mkdir()
    target = expected_parent / "other.json"
    alias = tmp_path / "alias.json"
    alias.symlink_to(target)
    monkeypatch.setattr(sys, "argv", ["benchmark", str(native_detail), "--policy", str(policy), "--output", str(alias)])
    with pytest.raises(SystemExit) as exc:
        benchmark.main()
    assert exc.value.code == 2 and "Linked preflight directory" in capsys.readouterr().err
    assert alias.is_symlink() and not target.exists() and not (tmp_path / target.name).exists()


def test_ordinary_entry_point_and_paired_unit_share_worker_lease(lane, tmp_path, monkeypatch):
    worker, detail, output, _, *_ = lane

    def unexpected_check(*args, **kwargs):
        pytest.fail("An ordinary writer entered the checker while another holder owned the root")

    monkeypatch.setattr(worker, "_preflight", unexpected_check)
    template = REPO_ROOT / "deploy/systemd/afo/forge-swe3-cpu-preflight.service.in"
    command = next(line.removeprefix("ExecStart=") for line in template.read_text().splitlines() if line.startswith("ExecStart="))
    native_detail = tmp_path / "orders" / "REPLAY" / "detailed-design"
    native_detail.mkdir(parents=True)
    rendered = command.replace("@PYTHON@", sys.executable).replace("@CPU_WORKER_ROOT@", str(output.parent))
    rendered = rendered.replace("@NATIVE_ORDER_DETAIL@", str(native_detail)).replace(
        str(output.parent / "swe3_cpu_preflight.py"), str(REPO_ROOT / "tools/swe3_cpu_preflight.py"),
    )
    assert shlex.split(rendered)[0] == sys.executable
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "factory/python")}
    with lease(output.parent / "worker.lock") as owned:
        assert owned
        with pytest.raises(WorkerBusy, match="PREFLIGHT_WORKER_LEASE_BUSY"):
            worker.preflight(detail, output, 1)
        finished = subprocess.run(shlex.split(rendered), env=env, capture_output=True, text=True, timeout=10)
        assert finished.returncode == 0 and not finished.stdout and not finished.stderr
    assert not output.exists()


@pytest.mark.parametrize("missing", ["forge_factory.lrtx.heterogeneous_preflight",
                                     "forge_factory.lrtx.swe3_preflight_progress"])
def test_copied_script_refuses_an_older_runtime(tmp_path, missing):
    """The unit runs a copied script against a separately deployed runtime without these modules."""
    older = (
        "import runpy, sys\n"
        "class Older:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        f"        if name == {missing!r}:\n"
        "            raise ModuleNotFoundError(f'No module named {name!r}', name=name)\n"
        "sys.meta_path.insert(0, Older())\n"
        "sys.argv = sys.argv[1:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    detail = tmp_path / "orders" / "REPLAY" / "detailed-design"
    detail.mkdir(parents=True)
    output = tmp_path / "worker" / "preflight"
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "factory/python")}
    finished = subprocess.run([sys.executable, "-B", "-c", older, str(REPO_ROOT / "tools/swe3_cpu_preflight.py"),
                               str(detail), str(output), "--jobs", "12", "--active-only"],
                              env=env, capture_output=True, text=True, timeout=30)
    assert finished.returncode == 2, finished.stderr
    assert finished.stderr.startswith("PREFLIGHT_RUNTIME_INCOMPATIBLE: ") and missing.rsplit(".", 1)[1] in finished.stderr
    assert "Traceback" not in finished.stderr and not finished.stdout
    assert not output.parent.exists()


def test_paired_kpi_unit_and_preflight_exclude_each_other_on_worker_lock(lane, tmp_path):
    """The KPI unit keeps its outer flock while the preflight script takes the same lock itself."""
    worker, detail, output, *_ = lane
    template = REPO_ROOT / "deploy/systemd/afo/forge-model-log-kpis.service.in"
    command = next(line.removeprefix("ExecStart=") for line in template.read_text().splitlines()
                   if line.startswith("ExecStart="))
    prefix = shlex.split(command)[:5]
    assert prefix == ["/usr/bin/flock", "--nonblock", "--conflict-exit-code", "0", "@CPU_WORKER_ROOT@/worker.lock"]
    assert "UMask=0077" in template.read_text().splitlines()
    if not os.access(prefix[0], os.X_OK):
        pytest.skip("Requires util-linux flock")
    output.parent.mkdir(mode=0o700)
    lock = str(output.parent / "worker.lock")
    marker = tmp_path / "kpi-ran"
    flock = [*prefix[:4], lock]
    kpi = subprocess.run([*flock, sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
                         capture_output=True, text=True, timeout=10, umask=0o077)
    assert kpi.returncode == 0 and marker.exists()
    marker.unlink()
    with lease(output.parent / "worker.lock") as owned:
        assert owned
        kpi = subprocess.run([*flock, sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
                             capture_output=True, text=True, timeout=10, umask=0o077)
        assert kpi.returncode == 0 and not marker.exists()
    holder = subprocess.Popen([*flock, sys.executable, "-c", "import sys; print('held', flush=True); sys.stdin.read()"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, umask=0o077)
    try:
        assert holder.stdout.readline().strip() == "held"
        with lease(output.parent / "worker.lock") as owned:
            assert not owned
        with pytest.raises(WorkerBusy):
            worker.preflight(detail, output, 1)
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)
    with lease(output.parent / "worker.lock") as owned:
        assert owned


def test_preflight_selection_requires_exact_completion_witness(bound_reader, tmp_path):
    """Exercise the completion witness through the production attach and progress publication path."""
    case = bound_reader
    worker, detail, output, policy, marker = case.worker, case.detail, case.output, case.policy, case.marker
    order_sha256 = case.order_sha256
    attach = case.attach
    original = case.current()

    def selected(receipt=None):
        attachment = case.projected(case.current() if receipt is None else receipt)
        return None if attachment is None else attachment["report_sha256"]

    baseline = worker.read_sealed(marker)
    assert baseline["schema"] == "forge-c/swe3-cpu-preflight-pointer/2"
    attempt_path = output / "attempts" / f"{baseline['attempt']}.json"
    attempt = worker.read_sealed(attempt_path)
    assert baseline["attempt_sha256"] == attempt["sha256"]
    assert worker.main(attach) == 0
    assert selected() == attach[-1] == baseline["receipt"]
    reader = (detail / progress.STATE).read_bytes()
    attempt_body = {key: value for key, value in attempt.items() if key != "sha256"}
    pointer_body = {key: value for key, value in baseline.items() if key != "sha256"}

    for fields in (
        {"attempt": "0" * 32}, {"order": "0" * 64}, {"input_sha256": "0" * 64}, {"evidence_sha256": "0" * 64},
        {"status": "FINDINGS"}, {"checked": 2}, {"checked": True}, {"pending": False}, {"model_calls": False},
    ):
        changed = {**attempt_body, **fields}
        changed_seal = tasks.identity(changed)
        tasks.save(attempt_path, {**changed, "sha256": changed_seal})
        pointer = {**pointer_body, "attempt_sha256": changed_seal}
        tasks.save(marker, {**pointer, "sha256": tasks.identity(pointer)})
        assert worker.main(attach) == 2, fields
        assert (detail / progress.STATE).read_bytes() == reader
        assert selected() is None, fields
    tasks.save(marker, baseline)
    attempt_path.unlink()
    assert worker.main(attach) == 2
    assert selected() is None
    outside = tmp_path / "other-attempts"
    (output / "attempts").rename(outside)
    tasks.save(outside / attempt_path.name, attempt)
    (output / "attempts").symlink_to(outside, target_is_directory=True)
    assert worker.main(attach) == 2
    assert selected() is None
    assert worker.run_lane(detail, output, policy)["status"] == "FAILED"
    assert len(list(outside.glob("*.json"))) == 1
    (output / "attempts").unlink()
    outside.rename(output / "attempts")
    assert selected() == baseline["receipt"]
    checks = marker.parent / "checks"
    checks.rename(tmp_path / "other-checks")
    checks.symlink_to(tmp_path / "other-checks", target_is_directory=True)
    assert worker.run_lane(detail, output, policy)["status"] == "FAILED"
    checks.unlink()
    (tmp_path / "other-checks").rename(checks)

    obsolete = {"schema": "forge-c/swe3-cpu-preflight-pointer/1", "order": order_sha256,
                "receipt": baseline["receipt"], "input": baseline["input"]}
    tasks.save(marker, {**obsolete, "sha256": tasks.identity(obsolete)})
    assert worker.main(attach) == 2
    assert (detail / progress.STATE).read_bytes() == reader
    tasks.save(marker, baseline)

    revised = case.revise("Use the revised source.")
    result = worker.run_lane(detail, output, policy)
    assert result["status"] == "PASS" and result["evidence_sha256"] != baseline["receipt"]
    assert selected() is None
    assert worker.main([*attach[:-1], result["evidence_sha256"]]) == 0
    assert selected(revised) == result["evidence_sha256"]
    assert worker.read_sealed(attempt_path) == attempt
    new_pointer = worker.read_sealed(marker)
    assert read_selection(output, order_sha256)[0] == new_pointer
    pinned, pinned_report = read_selection(output, order_sha256, pointer=baseline)
    assert pinned == baseline and pinned_report["sha256"] == baseline["receipt"]
    with pytest.raises(ValueError, match="Invalid preflight pointer seal"):
        read_selection(output, order_sha256, pointer={**baseline, "attempt": new_pointer["attempt"]})
    attempt_path.unlink()
    with pytest.raises(FileNotFoundError):
        read_selection(output, order_sha256, pointer=baseline)
    assert read_selection(output, order_sha256)[0] == new_pointer
    tasks.save(attempt_path, attempt)
    new_report_path = marker.parent / f"{new_pointer['input']}.json"
    recorded_report = worker.read_sealed(new_report_path)
    tasks.save(marker, baseline)
    body = {key: value for key, value in recorded_report.items() if key != "sha256"}
    row, = body["rows"]
    changed = {**{key: value for key, value in row.items() if key != "sha256"}, "input": "0" * 64}
    for rows in ([], [{**changed, "sha256": tasks.identity(changed)}]):
        incorrect = {**body, "rows": rows}
        tasks.save(new_report_path, {**incorrect, "sha256": tasks.identity(incorrect)})
        assert worker.run_lane(detail, output, policy)["status"] == "VERSION_CONFLICT"
        assert worker.read_sealed(marker) == baseline
        assert selected(revised) is None
    tasks.save(new_report_path, recorded_report)
    assert selected(revised) == result["evidence_sha256"]
    case.revise(original)
    assert worker.main(attach) == 0
    assert selected(original) == baseline["receipt"]


@pytest.fixture
def bound_lane(lane, tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_order

    worker, initial, output, policy, *_ = lane
    tmp_path.chmod(0o700)
    for path in (tmp_path / "orders", output.parent, output):
        path.mkdir(mode=0o700)
    detail = tmp_path / "orders" / "REPLAY" / "detailed-design"
    detail.mkdir(mode=0o700, parents=True)
    original = worker.load_order(initial)
    unit, operation = "SWU-LL-01", "LL_Serial_Reset"
    scope = f"{unit}-{operation}"
    stage = "operation-specifications"
    receipt = worker.phase.checkpoint(initial, original, scope, stage)
    order = {key: value for key, value in original.items() if key != "order_sha256"}
    order.update(schema="forge-c/swe3-grouped-order/1", work_order="REPLAY",
                 preflight=progress.prepare_binding(detail, output.parent))
    order["order_sha256"] = tasks.identity(order)
    tasks.save(detail / "order.json", order)
    worker.phase.checkpoint(detail, order, scope, stage, lambda: receipt)
    monkeypatch.setattr(worker, "load_order", swe3_order.load_order)
    attempt = worker.run_lane(detail, output, policy)
    assert attempt["status"] == "PASS"
    cli = [str(detail), str(output), "--reader"]
    attach = [*cli, "attach", "--report", attempt["evidence_sha256"]]
    detach = [*cli, "detach"]
    return worker, detail, output, unit, operation, receipt, attach, detach


@pytest.fixture
def bound_reader(lane, bound_lane):
    """A prepared order whose CPU evidence reaches progress only through the production reader."""
    worker, detail, output, unit, operation, receipt, attach, detach = bound_lane
    order = worker.load_order(detail)
    scope, stage = f"{unit}-{operation}", "operation-specifications"
    path = detail / "stages" / f"unit-{scope}-{stage}.json"

    def current():
        return worker.phase.checkpoint(detail, order, scope, stage)

    def revise(statement):
        evidence = statement if isinstance(statement, dict) else {
            "answer": {"items": [{"statement": statement, "authority": "peripheral.h"}]}}
        body = {"order": order["order_sha256"], "scope": scope, "step": stage, "evidence": evidence}
        tasks.save(path, {**body, "sha256": tasks.identity(body)})
        return current()

    def projected(specification):
        candidate = progress.candidate(detail, unit, operation, specification)
        worker.phase.publish(detail, "specification", "RUNNING", unit=unit, operation=operation, cpu_candidate=candidate)
        return tasks.read(detail / progress.STATUS).get("cpu_preflight")

    assert current() == receipt
    return SimpleNamespace(worker=worker, detail=detail, output=output, policy=lane[3], attach=attach, detach=detach,
                           order_sha256=order["order_sha256"], marker=output / order["order_sha256"] / "latest.json",
                           current=current, revise=revise, projected=projected)


def test_bound_native_detach_recovers_incomplete_projection(bound_lane, monkeypatch):
    worker, detail, output, unit, operation, receipt, attach, detach = bound_lane
    phase = worker.phase
    read_status = lambda: tasks.read(detail / progress.STATUS)
    read_history = lambda: tasks.read(detail / progress.HISTORY)
    assert worker.main(attach) == 0
    old = progress.candidate(detail, unit, operation, receipt)
    phase.publish(detail, "construction", "RUNNING", 2, 4)
    phase.publish(detail, "specification", "RUNNING", 7, 9, unit=unit, operation=operation, cpu_candidate=old)
    status = read_status()
    attachment = status["cpu_preflight"]
    history = read_history()
    history["construction"]["cpu_preflight"] = attachment
    tasks.save(detail / progress.HISTORY, history)
    expected_status = {key: value for key, value in status.items() if key != "cpu_preflight"}
    expected_history = {stage: {key: value for key, value in row.items() if key != "cpu_preflight"}
                        for stage, row in history.items()}
    write = progress._save

    def interrupt(fd, name, value):
        if name == progress.HISTORY:
            raise OSError("fixture interruption after disabled reader and status are durable")
        write(fd, name, value)

    with monkeypatch.context() as local:
        local.setattr(progress, "_save", interrupt)
        assert worker.main(detach) == 2
    disabled = tasks.read(detail / progress.STATE)
    assert disabled["enabled"] is False and disabled["generation"] == old.generation + 1
    assert read_status() == expected_status and read_history() == history
    assert worker.main(detach) == 0
    assert tasks.read(detail / progress.STATE) == disabled
    assert read_status() == expected_status and read_history() == expected_history

    def announce(candidate):
        phase.publish(detail, "specification", "RUNNING", 7, 9, unit=unit, operation=operation, cpu_candidate=candidate)

    announce(old)
    assert "cpu_preflight" not in read_status()
    assert worker.main(attach) == 0
    announce(old)
    assert "cpu_preflight" not in read_status()
    fresh = progress.candidate(detail, unit, operation, receipt)
    assert fresh.generation == old.generation + 2
    announce(fresh)
    control = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))
    fault = {"step": "detailed_design", "idle_seconds": 10, "at": "2026-01-01T00:00:00Z"}
    original = read_status()
    control["record_native_gap"](detail.parent, fault)
    assert read_status() == original
    control["record_native_gap"](detail.parent, {**fault, "step": "specification"})
    assert (read_status()["state"], read_status()["completed"]) == ("BLOCKED", 7)
    assert "cpu_preflight" not in read_status() and "cpu_preflight" not in read_history()["specification"]

    announce(fresh)
    assert read_status()["cpu_preflight"] == attachment

    def stage_error(*_):
        raise ValueError("fixture stage error")

    monkeypatch.setattr(phase, "stage", stage_error)
    assert phase.main([str(detail), "detailed_design", "--private-preflight"]) == 2
    assert (read_status()["stage"], read_status()["state"], read_status()["completed"]) == ("specification", "BLOCKED", 7)
    assert "cpu_preflight" not in read_status() and "cpu_preflight" not in read_history()["specification"]
    output.rename(output.with_name("unavailable"))
    announce(fresh)
    assert read_status()["completed"] == 7 and "cpu_preflight" not in read_status()
    assert worker.main(detach) == 0


@pytest.mark.parametrize("state", ["BLOCKED", "RECOVERING", "QUEUED", "RUNNING"])
def test_bound_watchdog_gap_matches_legacy_order(bound_lane, tmp_path, state):
    worker, detail, *_ = bound_lane
    control = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))
    fault = {"run": "R", "step": "specification", "idle_seconds": 10, "id": "timeout", "at": "2026-01-01T00:00:00Z"}
    legacy = tmp_path / "legacy" / "REPLAY" / "detailed-design"
    tasks.save(legacy / "order.json", {"work_order": "REPLAY", "input_receipt": worker.load_order(detail)["input_receipt"]})
    gaps = {}
    for root in (legacy, detail):
        worker.phase.publish(root, "specification", state, 7, 9)
        before = tasks.read(root / progress.STATUS)
        assert control["record_native_gap"](root.parent, fault) is None
        gap = tasks.read(root / "offline_gap.json")
        change = {"native_event": fault, "step": "specification", "fabro_run_id": "R", "issue": "SWE3_NATIVE_WATCHDOG"}
        assert control["matches_failure"](root, change, gap["reason"], fault)
        status = tasks.read(root / progress.STATUS)
        if state == "RUNNING":
            assert (status["state"], status["completed"], status["reason"]) == ("BLOCKED", 7, gap["reason"])
        else:
            assert status == before
        gaps[root] = {key: value for key, value in gap.items() if key != "completed_stage_receipts"}
    assert gaps[legacy] == gaps[detail]


def test_bound_watchdog_defers_when_binding_is_unavailable(bound_lane, capsys):
    worker, detail, *_ = bound_lane
    control = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))
    fault = {"run": "R", "step": "specification", "idle_seconds": 10, "id": "timeout", "at": "2026-01-01T00:00:00Z"}
    worker.phase.publish(detail, "specification", "RUNNING", 7, 9)
    before = {name: (detail / name).read_bytes() for name in (progress.STATUS, progress.HISTORY)}
    lock = detail / progress.PROGRESS_LOCK
    lock.unlink()
    lock.symlink_to(detail / "acceptance.lock")
    for _ in range(2):
        note = control["record_native_gap"](detail.parent, fault)
        assert (note["status"], note["reason"], note["native_event"]) == (
            "NATIVE_GAP_DEFERRED", "SWE3_PRIVATE_PROGRESS_UNAVAILABLE", "timeout")
    assert capsys.readouterr().err.count("NATIVE_GAP_DEFERRED") == 2
    assert not (detail / "offline_gap.json").exists()
    assert {name: (detail / name).read_bytes() for name in before} == before
    lock.unlink()
    lock.touch(mode=0o600)
    assert control["record_native_gap"](detail.parent, fault) is None
    assert tasks.read(detail / "offline_gap.json")["native_event"] == fault
    assert tasks.read(detail / progress.STATUS)["state"] == "BLOCKED"


def test_bound_stage_records_blocked_when_binding_fails_after_entry(bound_lane, monkeypatch, capsys):
    worker, detail, *_ = bound_lane
    phase = worker.phase
    phase.publish(detail, "specification", "RUNNING", 7, 9, unit="SWU-LL-01", operation="LL_Serial_Reset")

    def lost_binding(*_args, **_kwargs):
        raise progress.Unavailable()

    monkeypatch.setattr(phase, "stage", lost_binding)
    assert phase.main([str(detail), "detailed_design", "--private-preflight"]) == 2
    assert "SWE3_PRIVATE_PROGRESS_UNAVAILABLE" in capsys.readouterr().err
    status = tasks.read(detail / progress.STATUS)
    assert (status["stage"], status["state"], status["completed"], status["error_type"]) == (
        "specification", "BLOCKED", 7, "Unavailable")
    assert tasks.read(detail / progress.HISTORY)["specification"]["state"] == "BLOCKED"
    assert not (detail / "offline_gap.json").exists()


def test_bound_native_reader_refuses_invalid_binding(bound_lane, tmp_path, monkeypatch, capsys):
    from forge_factory.lrtx import heterogeneous_preflight

    worker, detail, output, unit, operation, receipt, attach, detach = bound_lane
    phase = worker.phase
    assert worker.main(attach) == 0
    state = (detail / progress.STATE).read_bytes()
    assert worker.main([*attach[:-1], "0" * 64]) == 2
    assert worker.main([str(detail), f"{output.parent}/./preflight", *detach[2:]]) == 2
    assert (detail / progress.STATE).read_bytes() == state
    candidate = progress.candidate(detail, unit, operation, receipt)
    status = lambda: tasks.read(detail / progress.STATUS)
    phase.publish(detail, "specification", "RUNNING", unit=unit, operation=operation, cpu_candidate=candidate)
    assert status()["cpu_preflight"]["report_sha256"] == attach[-1]
    with monkeypatch.context() as local:
        local.setattr(heterogeneous_preflight, "runtime_fingerprints", lambda: {"preflight": "0" * 64})
        phase.publish(detail, "specification", "RUNNING", unit=unit, operation=operation, cpu_candidate=candidate)
    assert "cpu_preflight" not in status()
    replacement = output.with_name("replacement")
    displaced = output.with_name("displaced")
    shutil.copytree(output, replacement)
    witness, = (output / "attempts").glob("*.json")
    witness_payload = witness.read_bytes()
    read_selected = heterogeneous_preflight.read_selection

    def replace_before_read(*args, **kwargs):
        output.rename(displaced)
        replacement.rename(output)
        (displaced / "attempts" / witness.name).unlink()
        return read_selected(*args, **kwargs)

    with monkeypatch.context() as local:
        local.setattr(heterogeneous_preflight, "read_selection", replace_before_read)
        phase.publish(detail, "specification", "RUNNING", unit=unit, operation=operation, cpu_candidate=candidate)
    assert "cpu_preflight" not in status()
    output.rename(replacement)
    displaced.rename(output)
    witness.write_bytes(witness_payload)
    regular = tmp_path / "ordinary" / "detailed-design"
    regular.mkdir(parents=True)
    phase.publish(regular, "specification", "RUNNING", unit=unit, operation=operation, cpu_candidate=candidate)
    assert "cpu_preflight" not in tasks.read(regular / progress.STATUS)

    before = {name: (detail / name).read_bytes() for name in (progress.STATUS, progress.HISTORY, "acceptance.lock", progress.STATE)}
    alias = tmp_path / "alias"
    alias.symlink_to(detail, target_is_directory=True)
    assert phase.main([str(alias), "intake", "--private-preflight"]) == 2
    assert worker.main([str(alias), *detach[1:]]) == 2
    assert phase.main([str(detail), "intake"]) == 2
    assert phase.main([f"{detail.parent}/./detailed-design", "intake", "--private-preflight"]) == 2
    with pytest.raises(progress.Unavailable):
        phase.stage(detail, "intake")
    lock = detail / progress.PROGRESS_LOCK
    lock.unlink()
    lock.symlink_to(detail / "acceptance.lock")
    assert worker.main(detach) == 2
    lock.unlink()
    lock.touch(mode=0o600)
    order_file = detail / "order.json"
    order = tasks.read(order_file)
    body = {key: value for key, value in order.items() if key != "order_sha256"}
    bindings = (
        {**body["preflight"], "detail_id": [0, 0]},
        {key: value for key, value in body["preflight"].items() if key != "output_id"},
        {**body["preflight"], "output": f"{tmp_path}/../preflight"},
    )
    for binding in bindings:
        invalid = {**body, "preflight": binding}
        tasks.save(order_file, {**invalid, "order_sha256": tasks.identity(invalid)})
        assert phase.main([str(detail), "intake", "--private-preflight"]) == 2
        assert worker.main([str(detail), binding["output"], *detach[2:]]) == 2
    assert capsys.readouterr().err.count("SWE3_PRIVATE_PROGRESS_UNAVAILABLE") == 12
    assert {name: (detail / name).read_bytes() for name in before} == before


@pytest.mark.parametrize("boundary", ["attempt-before-link", "attempt-after-link", "pointer-before-replace",
                                     "pointer-after-replace", "failure-marker-before-replace",
                                     "failure-marker-after-replace"])
def test_preflight_selection_requires_exact_completion_failure_order(lane, monkeypatch, boundary):
    worker, detail, output, policy, _, write = lane
    assert worker.run_lane(detail, output, policy)["status"] == "PASS"
    order = worker.load_order(detail)["order_sha256"]
    marker = output / order / "latest.json"
    previous = marker.read_bytes()
    write("LL_Serial_Reset", "Use the revised source.")
    failure_marker = output / "last-failure.json"
    if boundary.startswith("failure-marker-"):
        # A previous observed failure of this same input makes clearing the marker necessary.
        with monkeypatch.context() as inject:
            def fail_check(*args):
                raise RuntimeError("fixture check failure")

            inject.setattr(worker.design, "specification_behavior_issues", fail_check)
            assert worker.run_lane(detail, output, policy)["status"] == "FAILED"
    attempts = set((output / "attempts").glob("*.json"))
    immutable = worker._save_attempt
    save = worker._save_result

    def interrupt_attempt(path, value):
        if boundary == "attempt-before-link":
            raise OSError("fixture failure before the attempt name is linked")
        result = immutable(path, value)
        if boundary == "attempt-after-link":
            raise OSError("fixture failure after the attempt name is linked")
        return result

    def interrupt_projection(path, value):
        if path == marker and boundary == "pointer-before-replace":
            raise OSError("fixture failure before the pointer replaces the selection")
        if path == failure_marker and boundary == "failure-marker-before-replace":
            raise OSError("fixture failure writing the existing failure marker")
        save(path, value)
        if path == marker and boundary == "pointer-after-replace":
            raise OSError("fixture failure after the pointer replaces the selection")
        if path == failure_marker and boundary == "failure-marker-after-replace":
            raise OSError("fixture failure after the failure marker replaces the prior record")

    monkeypatch.setattr(worker, "_save_attempt", interrupt_attempt)
    monkeypatch.setattr(worker, "_save_result", interrupt_projection)
    result = worker.run_lane(detail, output, policy)
    reason = {
        "attempt": "PREFLIGHT_ATTEMPT_WRITE_FAILED",
        "pointer": "PREFLIGHT_POINTER_WRITE_FAILED",
        "failure": "PREFLIGHT_FAILURE_LEDGER_WRITE_FAILED",
    }[boundary.split("-", 1)[0]]
    assert result["status"] == "FAILED" and result["reason"] == reason
    assert worker.read_sealed(failure_marker)["failures"] == (0 if boundary == "failure-marker-after-replace" else 1)
    new_attempts = set((output / "attempts").glob("*.json")) - attempts
    if boundary == "attempt-before-link":
        assert not new_attempts
    else:
        committed, = new_attempts
        assert worker.read_sealed(committed)["status"] == "PASS"
    if boundary == "pointer-after-replace" or boundary.startswith("failure-marker-"):
        assert marker.read_bytes() != previous
        pointer = worker.read_sealed(marker)
        assert pointer["attempt"] == committed.stem
        assert pointer["attempt_sha256"] == worker.read_sealed(committed)["sha256"]
    else:
        assert marker.read_bytes() == previous


def test_preflight_selection_requires_exact_completion_and_current_boundary(lane, monkeypatch):
    worker, detail, output, policy, _, write = lane
    assert worker.run_lane(detail, output, policy, active_only=True)["status"] == "PASS"
    order = worker.load_order(detail)["order_sha256"]
    marker = output / order / "latest.json"
    previous = marker.read_bytes()
    attempts = set((output / "attempts").glob("*.json"))
    write("LL_Serial_Reset", "Use the revised source.")
    persist = worker._save_attempt

    def finish_order_after_attempt(path, value):
        result = persist(path, value)
        tasks.save(detail / "offline_gap.json", {"fixture": "order closed after check completion"})
        return result

    monkeypatch.setattr(worker, "_save_attempt", finish_order_after_attempt)
    stopped = worker.run_lane(detail, output, policy, active_only=True)
    assert stopped["status"] == "CANCELLED"
    assert stopped["reason"] == "NATIVE_WORK_ORDER_FINISHED"
    recorded, = set((output / "attempts").glob("*.json")) - attempts
    assert worker.read_sealed(recorded)["status"] == "PASS"
    assert marker.read_bytes() == previous


def test_optional_lane_refuses_output_substitution_at_pointer_publication(lane, tmp_path, monkeypatch):
    worker, detail, output, policy, *_ = lane
    managed = tmp_path / (MANAGED_ROOT_PREFIX + "0" * 32)
    managed.mkdir(mode=0o700)
    save = worker._save_result

    def redirect(path, record):
        if path.name == "latest.json":
            path.parent.rename(path.parent.with_name("selected-report"))
            path.parent.symlink_to(managed, target_is_directory=True)
        return save(path, record)

    monkeypatch.setattr(worker, "_save_result", redirect)
    outcome = worker.run_lane(detail, output, policy)
    assert (outcome["status"], outcome["reason"]) == ("FAILED", "PREFLIGHT_POINTER_WRITE_FAILED")
    assert len(list((output / "attempts").glob("*.json"))) == 1
    assert not list(managed.iterdir())


def test_native_worker_exit_before_attempt_keeps_report_unselected(tmp_path, monkeypatch):
    supplied = os.environ.get("FORGE_HET_NATIVE_FIXTURE")
    if not supplied:
        pytest.skip("Set FORGE_HET_NATIVE_FIXTURE to an isolated sealed detailed-design directory")
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import swe3_cpu_preflight as worker

    source = Path(supplied).resolve(strict=True)
    detail = tmp_path / "orders" / source.parent.name / "detailed-design"
    shutil.copytree(source, detail)
    original = {path: sha256_file(path) for path in [detail / "order.json", *detail.glob("stages/*.json")]}
    order = worker.load_order(detail)
    order_sha256 = order["order_sha256"]
    entries = list(worker.checkpoints(detail, order))
    specs = {name: receipt for kind, _, name, receipt in entries if kind == "operation-specifications"}
    assert 2 <= len(entries) <= 256 and specs and any(kind == "diagram" for kind, *_ in entries)
    assert worker.design.plantuml_jar(), "FORGE_DATA_ROOT must name the pinned PlantUML toolchain"

    output = tmp_path / "worker/preflight"
    policy_path = tmp_path / "policy.yaml"
    policy_path.write_text(
        "schema: forge-c/heterogeneous-preflight-policy/1\nenabled: true\nworkers: 1\n"
        "reserved_cores: 4\nminimum_available_mib: 4096\nmaximum_load_fraction: 1.0\n"
        f"checks_per_cycle: {len(entries)}\ndeadline_seconds: 90\n"
    )
    env = {
        **os.environ,
        "FORGE_REPO_ROOT": str(REPO_ROOT),
        "PYTHONPATH": os.pathsep.join(map(str, (REPO_ROOT / "factory/python", REPO_ROOT / "tools"))),
    }
    injected_exit = """
import os
import sys
from pathlib import Path
import swe3_cpu_preflight as worker

detail, output, policy = map(Path, sys.argv[1:])

def interrupt_attempt(writer):
    def write(path, value):
        if path.parent == output / 'attempts' and 'attempt' in value:
            os._exit(73)
        return writer(path, value)
    return write

worker._save_attempt = interrupt_attempt(worker._save_attempt)
worker.run_lane(detail, output, policy)
"""
    args = list(map(str, (detail, output, policy_path)))
    stopped = subprocess.run([sys.executable, "-B", "-c", injected_exit, *args], env=env,
                             capture_output=True, text=True, timeout=30)
    assert stopped.returncode == 73, stopped.stderr
    location = output / order_sha256
    report_path, = location.glob("[0-9a-f]*.json")
    report = worker.read_sealed(report_path)
    assert report["result"] in {"PASS", "FINDINGS"} and len(report["rows"]) == len(entries)
    assert not list((output / "attempts").glob("*.json"))
    assert not (location / "latest.json").exists()
    with pytest.raises(FileNotFoundError):
        read_selection(output, order_sha256)

    result = subprocess.run(
        [sys.executable, "-B", str(REPO_ROOT / "tools/swe3_cpu_preflight.py"), *args[:2], "--lane-policy", args[2]],
        env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    resumed = json.loads(result.stdout)
    assert resumed["status"] == report["result"] and resumed["cached"] == len(entries)
    assert resumed["model_calls"] == 0
    pointer, selected = read_selection(output, order_sha256)
    assert pointer["receipt"] == selected["sha256"] == report["sha256"]
    rows = [row for row in selected["rows"] if row["kind"] == "operation-specifications"]
    assert {row["name"]: row["input"] for row in rows} == {name: tasks.identity(receipt) for name, receipt in specs.items()}
    assert {path: sha256_file(path) for path in original} == original


@pytest.mark.parametrize("variant", ["baseline", "bound", "managed"])
def test_native_staged_inspector_fixture_replays_same_packets(tmp_path, monkeypatch, variant, record_property, request):
    """Compare actual native Inspector packets and verdicts under each reader state."""
    from forge_factory.lrtx import structured, swe2_acceptance, swe3_order, swe3_phase, swe3_sources

    supplied = os.environ.get("FORGE_HET_NATIVE_REVIEW_FIXTURE")
    if not supplied:
        pytest.skip("Set FORGE_HET_NATIVE_REVIEW_FIXTURE to a sealed native order with a complete first unit")
    archive = Path(supplied).resolve(strict=True)
    archived = swe3_order.load_order(archive)
    architecture = os.environ.get("FORGE_HET_NATIVE_REVIEW_ARCHITECTURE", archived["architecture"])
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "factory-state"))
    monkeypatch.setenv("FORGE_LRTX_GATEWAY_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("FORGE_SWE3_INSPECTION_ACTIVATION", raising=False)
    orders = tmp_path / "orders"
    worker_root = tmp_path / "cpu-worker"
    output = worker_root / "preflight"
    flags = ["--native-batches"]
    private = variant != "baseline"
    if private:
        flags.append("--private-preflight")
    if variant == "managed":
        from forge_factory.lrtx import swe3_preflight_cohort as cohort, swe3_preflight_selection as selection
        from forge_factory.lrtx import swe3_preflight_service as service

        case = request.getfixturevalue("managed_selection")(checks=24, attempts=2, cycle=16)
        detail, output = case.detail, case.output
        workspace = detail.parent / "workspace"
        config = workspace / ".forge-run/workflow.toml"
    else:
        if private:
            tmp_path.chmod(0o700)
            for directory in (orders, worker_root, output):
                directory.mkdir(mode=0o700)
        workspace, config = swe3_order.prepare(
            "HET-NATIVE-INSPECTOR-REPLAY", architecture,
            "local-rtx-v2-omniverse2-ornith-q38-mtp3", state=orders,
            preflight_root=worker_root if private else None,
        )
        detail = workspace.parent / "detailed-design"
    order = swe3_order.load_order(detail)
    for key in ("input_receipt", "criteria_sha256", "units"):
        assert order[key] == archived[key], key

    def unexpected_connection(*args, **kwargs):
        pytest.fail("The isolated Inspector replay attempted a network connection")

    monkeypatch.setattr("socket.create_connection", unexpected_connection)
    monkeypatch.setattr(structured, "call", unexpected_connection)
    assert swe3_phase.main([str(detail), "intake", *flags]) == 0
    unit = order["units"][0]
    unit_id = unit["id"]
    for row in unit["operations"]:
        scope = f"{unit_id}-{row['operation']}"
        for step in ("operation-contract", "operation-specifications"):
            receipt = swe3_phase.checkpoint(archive, archived, scope, step)
            swe3_phase.checkpoint(detail, order, scope, step, lambda receipt=receipt: receipt)
    decomposition = tasks.read(archive / "stages/decomposition.json")
    assert decomposition["order"] == archived["order_sha256"]
    assert decomposition["sha256"] == tasks.identity(decomposition["evidence"])
    tasks.save(detail / "stages/decomposition.json", {**decomposition, "order": order["order_sha256"]})

    if private:
        monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
        import swe3_cpu_preflight as worker

        assert len(list(worker.checkpoints(detail, order))) == 24
        marker = output / order["order_sha256"] / "latest.json"
        if variant == "managed":
            for ordinal, expected in ((1, "BACKLOG"), (2, "PASS")):
                assert service.start_gated(detail, output, case.authority, lifetime_ms=18000)["status"] == "BOUND"
                settled = _settle(case)["settlement"]
                assert settled["status"] == expected, settled
                intent = tasks.read(case.root / cohort.STATE)["settled"][ordinal - 1]["intent"]
                result = tasks.read(case.root / cohort.control_name(intent, cohort.RESULT))
                if ordinal == 1:
                    assert (result["checked"], result["pending"], marker.exists()) == (16, 8, False)
            second = result
            chosen = selection.select_gated(detail, output, case.authority, 2, second["evidence_sha256"])
            assert chosen["status"] == "SELECTED" and not marker.exists()
            report = tasks.read(output / order["order_sha256"] / (result["input_sha256"] + ".json"))
            assert report["model_calls"] == 0
            record_property("selected_eligibility_sha256", chosen["selection"]["sha256"])
        else:
            policy = tmp_path / "policy.yaml"
            policy.write_text(
                "schema: forge-c/heterogeneous-preflight-policy/1\nenabled: true\nworkers: 1\nreserved_cores: 4\n"
                "minimum_available_mib: 4096\nmaximum_load_fraction: 1.0\nchecks_per_cycle: 16\ndeadline_seconds: 30\n",
                encoding="utf-8",
            )
            first = worker.run_lane(detail, output, policy)
            assert (first["status"], first["pending"], marker.exists()) == ("BACKLOG", 8, False)
            second = worker.run_lane(detail, output, policy)
            assert second["model_calls"] == 0
        assert (second["status"], second["checked"], second["cached"]) == ("PASS", 24, 16)
        digest = second["evidence_sha256"]
        reader_cli = [str(detail), str(output), "--reader"]
        assert worker.main([*reader_cli, "detach"]) == 0
        assert "--private-preflight" in (workspace / ".forge-run/workflow.fabro").read_text()

    packets = []

    def replay(packet, **options):
        assert packet["role"] == "swe3-inspector"
        task = packet["task"]
        assert task.startswith("inspect-")
        scope = task.removeprefix("inspect-").rsplit("-", 1)[0]
        if private and not packets:
            attached = {"report_sha256": digest, "operations": 1, "findings": 0} if arm == "attached" else None
            assert tasks.read(detail / progress.STATUS).get("cpu_preflight") == attached
            assert tasks.read(detail / progress.HISTORY)["specification"].get("cpu_preflight") == attached
        packets.append((task, tasks.identity(packet)))
        contents = packet["_messages"][1]["content"]
        excerpt_menu = contents.split("SOURCE exact-excerpt-menu-by-criterion ", 1)[1].split("\n", 1)[1]
        menus, _ = json.JSONDecoder().raw_decode(excerpt_menu)
        answer = {
            check: {
                **next(iter(menus[check].values())),
                "status": "FINDING",
                "evaluation": "Deterministic negative protocol fixture.",
                "action": "Review the scoped fixture evidence.",
                "target": scope.removesuffix("-set"),
                "work_product": "UNIT" if scope.endswith("-set") else "USPEC",
                "classification": "MISSING_EVIDENCE" if check == "IQ-12" else "TECHNICAL",
            }
            for check in packet["output_schema"]["properties"]
        }
        assert not structured.validate(answer, packet["output_schema"])
        return {"doc": answer, "errors": [], "wall_ms": 0, "usage": {}}

    review_path = detail / "stages" / f"unit-{unit_id}-specification-review.json"
    native_publish = swe3_phase.publish

    def publish_through_unit(root, stage, status, *args, **fields):
        native_publish(root, stage, status, *args, **fields)
        if stage == "specification" and review_path.is_file():
            raise tasks.ContinueStage("FIXTURE_UNIT_REVIEW_COMPLETE")

    monkeypatch.setattr(structured, "call", replay)
    monkeypatch.setattr(swe3_phase, "publish", publish_through_unit)
    monkeypatch.setattr(swe3_phase, "utc_now", lambda: order["created_at"])
    monkeypatch.setattr(tasks, "utc_now", lambda: order["created_at"])
    snapshot = tmp_path / "pre-review-snapshot"
    shutil.copytree(detail, snapshot)
    immutable_stages = tuple(sorted((detail / "stages").glob("*.json")))
    source, architecture = Path(order["source"]), Path(order["architecture"])
    upstream = swe3_sources.open_sources(architecture, source)
    delivery = source.parent / "delivered"
    baseline = architecture / "baselines" / upstream["handoff"]["baseline"]
    bound_files = (detail / "order.json", workspace / ".forge-run/workflow.fabro", config, *immutable_stages,
                   *(swe3_sources.input_file(source, path) for path in sorted(upstream["files"])), delivery / "intake.json",
                   *(delivery / "files" / row["path"] for row in upstream["delivery"]["files"]),
                   architecture / swe2_acceptance.FINAL, architecture / "review-checkpoint.json",
                   *sorted(architecture.glob("inspection-[0-9]*.json")),
                   *sorted(path for path in baseline.rglob("*") if path.is_file()))
    binding_before = tuple(map(sha256_file, bound_files))
    arms = []
    trial_arms = ["disabled", "attached", "detached"] if private else ["baseline-1", "baseline-2"]
    preserved = {"order.json", "acceptance.lock", progress.PROGRESS_LOCK, progress.STATE}
    for arm in trial_arms:
        if arm == "attached":
            assert worker.main([*reader_cli, "attach", "--report", digest]) == 0
        if arm == "detached":
            assert worker.main([*reader_cli, "detach"]) == 0
        packets.clear()
        assert swe3_phase.main([str(detail), "detailed_design", *flags]) == 0
        assert any(task.startswith(f"inspect-{unit_id}-set-") for task, _ in packets)
        assert any(task.startswith("inspect-USPEC-") for task, _ in packets)
        review = swe3_phase.checkpoint(detail, order, unit_id, "specification-review")
        assert review["items"] and review["set"]
        assert all(row["status"] == "FINDING" for checks in review["items"].values() for row in checks.values())
        assert all(row["status"] == "FINDING" for row in review["set"].values())
        assert tuple(map(sha256_file, bound_files)) == binding_before
        arms.append((list(packets), sha256_file(review_path)))
        if arm != trial_arms[-1]:
            used = tmp_path / arm
            used.mkdir()
            for entry in detail.iterdir():
                if entry.name not in preserved:
                    entry.rename(used / entry.name)
            shutil.copytree(snapshot, detail, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*preserved))
    assert all(arm == arms[0] for arm in arms)
    if private:
        packets, verdict = arms[0]
        record_property("ordered_packet_sha256", tasks.identity(packets))
        record_property("sealed_verdict_sha256", verdict)
        record_property("item_packets_per_arm", sum(task.startswith("inspect-USPEC-") for task, _ in packets))
        record_property("set_packets_per_arm", sum(task.startswith(f"inspect-{unit_id}-set-") for task, _ in packets))
        record_property("replay_order_sha256", order["order_sha256"])
        record_property("worker_report_sha256", digest)


@pytest.mark.parametrize("termination", ["deadline", "explicit-stop"])
def test_native_worker_termination_and_checkpoint_reuse(tmp_path, monkeypatch, termination):
    """Use a sealed caller-supplied native replay and the real preflight worker in its own cgroup."""
    supplied = os.environ.get("FORGE_HET_NATIVE_FIXTURE")
    if not supplied:
        pytest.skip("Set FORGE_HET_NATIVE_FIXTURE to an isolated sealed detailed-design directory")
    if not shutil.which("systemd-run") or subprocess.run(
        ["systemctl", "--user", "show-environment"], capture_output=True, timeout=5,
    ).returncode:
        pytest.skip("The native cancellation rehearsal requires a local systemd user manager")
    assert shutil.which("java"), "Install the pinned offline PlantUML toolchain before qualifying this fixture"
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import swe3_cpu_preflight as worker

    detail = Path(supplied).resolve(strict=True)
    order = worker.load_order(detail)
    entries = list(worker.checkpoints(detail, order))
    assert 2 <= len(entries) <= 256 and [i for i, entry in enumerate(entries) if entry[0] == "diagram"] == [len(entries) - 1], (
        "Use a native fixture with at least one sealed operation checkpoint followed by a single diagram"
    )
    jar = worker.design.plantuml_jar()
    assert jar, "FORGE_DATA_ROOT must name the pinned PlantUML toolchain"
    original = {path: sha256_file(path) for path in [detail / "order.json", *detail.glob("stages/*.json")]}
    policy_path = tmp_path / "policy.yaml"
    policy_path.write_text(
        "schema: forge-c/heterogeneous-preflight-policy/1\nenabled: true\nworkers: 1\n"
        "reserved_cores: 4\nminimum_available_mib: 4096\nmaximum_load_fraction: 1.0\n"
        f"checks_per_cycle: {len(entries)}\ndeadline_seconds: 90\n"
    )
    output = tmp_path / "worker/preflight"
    java = tmp_path / "java"
    child_record = tmp_path / "blocked-child.json"
    java.write_text(
        f"#!{sys.executable}\n"
        "import json, os, signal, time\nfrom pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"target = Path({str(child_record)!r})\n"
        "pending = target.with_suffix('.tmp')\n"
        "pending.write_text(json.dumps({'pid': os.getpid(), 'ppid': os.getppid(), "
        "'cgroup': Path('/proc/self/cgroup').read_text()}))\n"
        "pending.replace(target)\n"
        "time.sleep(120)\n"
    )
    java.chmod(0o700)
    worker_cmd = [sys.executable, "-B", str(REPO_ROOT / "tools/swe3_cpu_preflight.py"), str(detail), str(output),
                  "--lane-policy", str(policy_path), "--active-only"]
    environment = {**os.environ, "FORGE_REPO_ROOT": str(REPO_ROOT), "PYTHONPATH": str(REPO_ROOT / "factory/python"),
                   "FORGE_STATE_DIR": str(tmp_path / "state"), "FORGE_DATA_ROOT": str(jar.parents[2])}
    unit = f"forge-het-replay-{uuid4().hex}.service"
    runtime = "12s" if termination == "deadline" else "45s"
    unit_env = {key: environment[key] for key in ("FORGE_REPO_ROOT", "PYTHONPATH", "FORGE_STATE_DIR", "FORGE_DATA_ROOT")
                if key in environment}
    unit_env["PATH"] = str(tmp_path) + os.pathsep + os.environ.get("PATH", os.defpath)
    launch = ["systemd-run", "--user", "--wait", "--pipe", "--collect", "--quiet", f"--unit={unit}",
              "--property=Type=exec", f"--property=RuntimeMaxSec={runtime}", "--property=TimeoutStopSec=1s",
              "--property=KillMode=control-group", *(f"--setenv={key}={value}" for key, value in unit_env.items()),
              *worker_cmd]
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) as peer:
        try:
            with subprocess.Popen(launch, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as manager:
                try:
                    cutoff = time.monotonic() + 10
                    while not child_record.exists() and manager.poll() is None and time.monotonic() < cutoff:
                        time.sleep(0.05)
                    assert child_record.exists(), "The real worker never entered the blocked diagram tool"
                    child = json.loads(child_record.read_text())
                    instance = subprocess.run(
                        ["systemctl", "--user", "show", unit, "-p", "InvocationID", "-p", "ControlGroup", "-p", "MainPID"],
                        check=True, capture_output=True, text=True, timeout=5,
                    )
                    properties = dict(line.split("=", 1) for line in instance.stdout.splitlines())
                    assert properties["InvocationID"] and properties["ControlGroup"] in child["cgroup"]
                    assert child["ppid"] == int(properties["MainPID"])
                    assert Path(f"/proc/{child['pid']}/cgroup").read_text() == child["cgroup"]
                    if termination == "explicit-stop":
                        subprocess.run(["systemctl", "--user", "stop", unit], check=True, timeout=5)
                    stdout, stderr = manager.communicate(timeout=18)
                    assert manager.returncode != 0, (stdout, stderr)
                finally:
                    if manager.poll() is None:
                        subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True, timeout=5)
            for pid in (child["pid"], child["ppid"]):
                try:
                    state = Path(f"/proc/{pid}/stat").read_text()
                except FileNotFoundError:
                    continue
                assert state.rsplit(")", 1)[1].split()[0] == "Z"
            assert peer.poll() is None
        finally:
            peer.terminate()

    assert not list(output.glob("*/latest.json"))
    cache = {file: sha256_file(file) for file in output.glob("*/checks/*.json")}
    assert len(cache) == len(entries) - 1
    with lease(output.parent / "worker.lock") as owned:
        assert owned
    resumed = subprocess.run(worker_cmd, env=environment, check=True, capture_output=True, text=True, timeout=120)
    continued = json.loads(resumed.stdout)
    assert continued["status"] == "PASS"
    assert (continued["cached"], continued["checked"], continued["model_calls"]) == (len(cache), len(entries), 0)
    reference = worker.preflight(detail, tmp_path / "reference", 1)
    assert continued["evidence_sha256"] == reference["sha256"]
    assert {file: sha256_file(file) for file in cache} == cache
    assert {file: sha256_file(file) for file in original} == original
