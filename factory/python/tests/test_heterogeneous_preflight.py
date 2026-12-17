import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

from forge_factory.common import REPO_ROOT, sha256_file
from forge_factory.lrtx import swe3_tasks as tasks
from forge_factory.lrtx.heterogeneous_preflight import CycleTimeout, Resources, inspection_evidence, lease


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


def test_inspection_consumes_only_matching_sealed_evidence(lane):
    worker, detail, output, policy, _, write = lane
    result = worker.run_lane(detail, output, policy)
    order = worker.load_order(detail)
    operation = "LL_Serial_Reset"

    def current():
        return worker.phase.checkpoint(detail, order, f"SWU-LL-01-{operation}", "operation-specifications")

    assert inspection_evidence(order["order_sha256"], {operation: current()}, output) == {
        "report_sha256": result["evidence_sha256"], "operations": 1, "findings": 0,
    }
    approved_before = current()
    write(operation, "Use the revised source.")
    assert inspection_evidence(order["order_sha256"], {operation: current()}, output) is None
    marker = output / order["order_sha256"] / "latest.json"
    marker.write_text('{}', encoding="utf-8")
    assert inspection_evidence(order["order_sha256"], {operation: approved_before}, output) is None


def test_offline_comparison_reports_identical_evidence_and_no_delivery_rate(lane, tmp_path):
    from benchmark_heterogeneous_preflight import compare

    _, detail, _, policy, _, write = lane
    write("LL_Serial_Read")
    result = compare(detail, policy, tmp_path / "replay.json", repeats=3, max_cycles=3)
    assert result["all_equivalent"]
    assert result["accepted_factory_artifacts_per_hour"] is None
    assert {row["lane"]["cycles"] for row in result["rows"]} == {2}
    assert result["matching_timings"].keys() == {"baseline", "lane"}


def test_native_staged_inspector_fixture_replays_same_packets(tmp_path, monkeypatch):
    """Establish a repeatable native Inspector baseline before changing its progress reader."""
    from forge_factory.lrtx import structured, swe3_order, swe3_phase

    supplied = os.environ.get("FORGE_HET_NATIVE_REVIEW_FIXTURE")
    if not supplied:
        pytest.skip("Set FORGE_HET_NATIVE_REVIEW_FIXTURE to a sealed native order with a complete first unit")
    archive = Path(supplied).resolve(strict=True)
    archived = swe3_order.load_order(archive)
    architecture = os.environ.get("FORGE_HET_NATIVE_REVIEW_ARCHITECTURE", archived["architecture"])
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "factory-state"))
    monkeypatch.setenv("FORGE_LRTX_GATEWAY_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("FORGE_SWE3_INSPECTION_ACTIVATION", raising=False)
    workspace, config = swe3_order.prepare(
        "HET-NATIVE-INSPECTOR-REPLAY", architecture,
        "local-rtx-v2-omniverse2-ornith-q38-mtp3", state=tmp_path / "orders",
    )
    detail = workspace.parent / "detailed-design"
    order = swe3_order.load_order(detail)
    for key in ("input_receipt", "criteria_sha256", "units"):
        assert order[key] == archived[key], key

    def unexpected_connection(*args, **kwargs):
        pytest.fail("The isolated Inspector replay attempted a network connection")

    monkeypatch.setattr("socket.create_connection", unexpected_connection)
    monkeypatch.setattr(structured, "call", unexpected_connection)
    assert swe3_phase.main([str(detail), "intake", "--native-batches"]) == 0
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

    packets = []

    def replay(packet, **options):
        assert packet["role"] == "swe3-inspector"
        task = packet["task"]
        assert task.startswith("inspect-")
        scope = task.removeprefix("inspect-").rsplit("-", 1)[0]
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
    bound_files = detail / "order.json", workspace / ".forge-run/workflow.fabro", config
    binding_before = tuple(map(sha256_file, bound_files))
    arms = []
    for index in range(2):
        packets.clear()
        assert swe3_phase.main([str(detail), "detailed_design", "--native-batches"]) == 0
        assert any(task.startswith(f"inspect-{unit_id}-set-") for task, _ in packets)
        assert any(task.startswith("inspect-USPEC-") for task, _ in packets)
        review = swe3_phase.checkpoint(detail, order, unit_id, "specification-review")
        assert review["items"] and review["set"]
        assert all(row["status"] == "FINDING" for checks in review["items"].values() for row in checks.values())
        assert all(row["status"] == "FINDING" for row in review["set"].values())
        assert tuple(map(sha256_file, bound_files)) == binding_before
        arms.append((list(packets), sha256_file(review_path)))
        if index == 0:
            used = tmp_path / "first-review"
            used.mkdir()
            for entry in detail.iterdir():
                entry.rename(used / entry.name)
            shutil.copytree(snapshot, detail, dirs_exist_ok=True)
    assert arms[0] == arms[1]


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
