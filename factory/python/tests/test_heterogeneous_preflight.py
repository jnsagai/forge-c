import pytest

from forge_factory.common import REPO_ROOT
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
