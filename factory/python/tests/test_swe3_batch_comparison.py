import importlib.util
import threading

import pytest

from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import swe3_batch_comparison as comparison
from forge_factory.lrtx import swe3_tasks as tasks


def sealed(body):
    return {**body, "sha256": tasks.identity(body)}


def case(module, serial, *, finding=False):
    return {
        "id": f"{module}-{serial}",
        "digests": None,
        "inputs": [],
        "expected": {"IQ-02": {
            "status": "FINDING" if finding else "PASS",
            "classification": "TECHNICAL" if finding else "NONE",
            "work_product": "SPECIFICATION" if finding else "NONE",
            "target": f"{module}-{serial}" if finding else "",
        }},
    }


@pytest.fixture
def plan():
    return sealed({
        "schema": "swe3-inspection-batch-cases/1",
        "profile": "local-pinned",
        "profile_sha256": "profile",
        "criteria": "criteria",
        "checks": [["IQ-02", "source-faithful"]],
        "cases": [case("TIM", "01"), case("SPI", "01", finding=True), case("TIM", "02"), case("SPI", "02")],
    })


@pytest.mark.parametrize("difference", ["none", "quality", "slow", "no_gpu_overlap"])
def test_batch_qualification_requires_faster_verified_results_on_the_same_cases(plan, difference):
    def arm(slots, elapsed, change=False):
        assessments = [{"id": row["id"], "dispositions": row["expected"]} for row in plan["cases"]]
        if change:
            assessments[1]["dispositions"] = case("SPI", "01")["expected"]
        return sealed({"schema": "swe3-inspection-batch-arm/1", "plan": plan["sha256"],
                       "slots": slots, "request_context": 65536, "elapsed_s": elapsed, "results": assessments})

    baseline = arm(1, 200)
    candidate = arm(2, 190 if difference == "slow" else 140, difference == "quality")
    runtime = {"source_profile_sha256": plan["profile_sha256"],
               "verified_arms": [baseline["sha256"], candidate["sha256"]], "observed_slots": [1, 2],
               "same_model_precision_and_mtp": True, "entire_model_on_gpu": True, "gpu_headroom_ok": True,
               "independent_requests_overlapped_on_gpu": difference != "no_gpu_overlap"}
    result = comparison.compare(plan, baseline, candidate, runtime)
    assert result["qualified"] == (difference == "none")
    assert result["cases"] == 4
    with pytest.raises(ValueError, match="EVIDENCE_CHANGED"):
        comparison.compare(plan, baseline, {**candidate, "elapsed_s": 1}, runtime)


def test_two_slot_arm_checks_distinct_specifications_with_distinct_runners(plan, monkeypatch):
    barrier = threading.Barrier(2)
    seen = set()
    expected = {row["id"]: row["expected"] for row in plan["cases"]}

    class Runner:
        def __init__(self, path, detail, profile, checklist):
            self.path = path
            assert profile == plan["profile"]

    def inspect(runner, scope, *_args, **_kwargs):
        assert runner.path.name == scope and runner.context == 65536
        seen.add(scope)
        barrier.wait(timeout=5)
        return expected[scope]

    monkeypatch.setattr(comparison.profile, "load", lambda _: {
        "_sha256": plan["profile_sha256"], "runtime": {"context_limit_tokens": 262144},
    })
    monkeypatch.setattr(comparison, "review_profile", lambda: {"sha256": plan["criteria"]})
    monkeypatch.setattr(comparison.review, "inspect_specification", inspect)
    report = comparison.run_arm(plan, 2, 65536, make_runner=Runner)
    assert seen == expected.keys()
    assert all(result["matches_expected"] for result in report["results"])
    first, second, *_ = report["results"]
    assert max(first["started"], second["started"]) < min(first["ended"], second["ended"])


@pytest.fixture
def trial():
    location = REPO_ROOT / "tools/swe3_native_batch_trial.py"
    spec = importlib.util.spec_from_file_location("native_batch_trial", location)
    trial = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trial)
    return trial


@pytest.mark.parametrize("concurrent", [False, True])
def test_native_batch_observes_distinct_tasks_in_gpu_slots(trial, concurrent):
    log = ["launch_slot_: id 0 | task -1", "launch_slot_: id 0 | task 100"]
    if not concurrent:
        log.append("release: id 0 | task 100")
    log.extend(["launch_slot_: id 1 | task -1", "launch_slot_: id 1 | task 101"])
    metrics = {"max_active": 0}
    trial.observe_slots(log, metrics)
    assert metrics["max_active"] == (2 if concurrent else 1)


def test_native_trial_inherits_the_pinned_profile_without_the_live_state_or_raw_tap(tmp_path, trial, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", "/live-state")
    monkeypatch.setenv("FORGE_GATEWAY_LIVE_TAP", "/live-tap")
    config = trial.trial_environment(tmp_path, {"profile": "pinned-profile"}, "candidate-2", 131072)
    assert config["FORGE_STATE_DIR"] == config["FORGE_DATA_ROOT"] == str(tmp_path / "arm-state-candidate-2")
    assert config["FORGE_LRTX_PROFILE"] == "pinned-profile"
    assert config["FORGE_LRTX_CONTEXT_TOKENS"] == "131072"
    assert config["FORGE_GATEWAY_LIVE_TAP"] == ""
    assert config["FORGE_GATEWAY_ROUTES"] == "{}"


def test_native_trial_can_be_staged_during_a_shorter_current_reservation(tmp_path, trial, plan, monkeypatch):
    profile = {"local_only": True, "_sha256": plan["profile_sha256"], "runtime": {"context_limit_tokens": 262144}}
    monkeypatch.setattr(trial.profile, "load", lambda _: profile)
    monkeypatch.setattr(trial.time, "time", lambda: 100)
    monkeypatch.setattr(trial.socket, "if_nameindex", lambda: [(1, "lo")])
    frozen = tmp_path / "cases.json"
    tasks.save(frozen, plan)
    cfg = {"plan": str(frozen), "request_context": 131072}
    for key in ("fabro_db", "line_db", "gpu_lock", "models", "ollama"):
        path = tmp_path / key
        path.touch()
        cfg[key] = str(path)
    config = tmp_path / "trial.json"
    tasks.save(config, cfg)

    def available(_, *, until):
        if until > 200:
            raise ValueError("SWE3_BATCH_GPU_LEASE_UNVERIFIED")
        return {"deadline": 200}

    def forbidden(*_args):
        pytest.fail("Preflight should not query or take the GPU")

    monkeypatch.setattr(trial, "checked_lease", available)
    monkeypatch.setattr(trial, "gpu", forbidden)
    trial.main(["--preflight", str(config)])
    with pytest.raises(ValueError, match="GPU_LEASE_UNVERIFIED"):
        trial.main([str(config)])


def test_native_batch_requires_the_existing_owner_release_proof(tmp_path, trial):
    import json

    lease = {"id": "test-reservation", "revision": "b" * 40, "STOP": "a" * 64, "deadline": 100}
    tasks.save(tmp_path / "WINDOW.json", lease)
    tasks.save(tmp_path / "state.json", {"window": lease})
    log = tmp_path / "log.jsonl"
    log.write_text(json.dumps({"event": "window_released", "window": lease["id"],
                               "revision": lease["revision"], "stop": "c" * 64}) + "\n")
    cfg = {"deployer": tmp_path, "window_id": lease["id"]}
    with pytest.raises(ValueError, match="OWNER_RELEASE_UNVERIFIED"):
        trial.checked_lease(cfg, until=99)
    log.write_text(json.dumps({"event": "window_released", "window": lease["id"],
                               "revision": lease["revision"], "stop": lease["STOP"]}) + "\n")
    assert trial.checked_lease(cfg, until=99) == lease
    with pytest.raises(ValueError, match="GPU_LEASE_UNVERIFIED"):
        trial.checked_lease(cfg, until=101)
    with log.open("a") as stream:
        stream.write(json.dumps({"event": "window_revoked", "window": lease["id"],
                                 "revision": lease["revision"]}) + "\n")
    with pytest.raises(ValueError, match="OWNER_RELEASE_UNVERIFIED"):
        trial.checked_lease(cfg, until=99)


@pytest.mark.parametrize("concurrency,production", [(False, False), (True, False), (True, True)])
def test_faster_short_requests_alone_do_not_qualify_the_production_runtime(
    tmp_path, trial, monkeypatch, concurrency, production,
):
    cfg = {"ollama": "candidate", "legacy_ollama": "installed", "candidate_cache": "q8_0"}
    control = {"runtime": {"ollama": {"OLLAMA_KV_CACHE_TYPE": "f16"}, "context_limit_tokens": 262144}}
    visits = []

    def run(root, config, plan, profile, gpu, name, slots, context, *, ollama, cache):
        visits.append((name, slots, context, ollama, cache))
        return name

    monkeypatch.setattr(trial, "run_arm", run)
    monkeypatch.setattr(trial, "compare_observed", lambda plan, control, arms, context, cache:
                        {"qualified": concurrency if context == 131072 else production})
    outcome = trial.qualify(tmp_path, cfg, {}, control, "GPU", 131072)
    assert outcome["qualified"] is production
    assert visits[:2] == [("same-1", 1, 131072, "candidate", "f16"), ("same-2", 2, 131072, "candidate", "f16")]
    assert visits[2:] == ([
        ("installed-1", 1, 262144, "installed", "f16"),
        ("candidate-2", 2, 262144, "candidate", "q8_0"),
    ] if concurrency else [])


def test_optional_trial_drift_keeps_the_verified_worker_bootable(tmp_path, monkeypatch):
    import runpy

    from forge_factory.common import sha256_file

    main = runpy.run_path(str(REPO_ROOT / "tools/swe3_batch_worker_start.py"))["main"]
    worker, config = tmp_path / "worker.py", tmp_path / "config.json"
    worker.write_text("# existing approved worker")
    tasks.save(config, {"worker": str(worker), "worker_sha256": sha256_file(worker),
                        "trial": str(tmp_path / "missing.py"), "trial_sha256": "a" * 64})
    os = main.__globals__["os"]
    started = []
    monkeypatch.setattr(os, "execv", lambda exe, argv: started.append(argv[-1]))
    main([str(config)])
    assert started == [str(worker)]
    with pytest.raises(ValueError, match="SWE3_BATCH_TRIAL_CHANGED"):
        main(["--preflight", str(config)])
    worker.write_text("# unexpected worker change")
    with pytest.raises(ValueError, match="SWE3_BATCH_WORKER_CHANGED"):
        main([str(config)])
    assert started == [str(worker)]


def test_staged_review_refills_the_free_slot_and_preserves_receipt_order():
    from contextvars import ContextVar
    from threading import Barrier, Event

    from forge_factory.lrtx.swe3_phase import independent_item_reviews

    first_pair = Barrier(2, timeout=4)
    third_started = Event()
    binding = ContextVar("test_inspection_binding", default=None)
    binding.set("sealed-worker-scope")
    entries = [(op, name, data) for op, name, data in
               (("HAL_A", "a", "first"), ("HAL_B", "b", "second"), ("LL_C", "c", "third"))]
    announced = []

    def inspect(job):
        _, spec, payload = job
        assert binding.get() == "sealed-worker-scope"
        if spec in {"a", "b"}:
            first_pair.wait()
        if spec == "a":
            assert third_started.wait(timeout=4)
        if spec == "c":
            third_started.set()
        return {spec: payload}

    def announce(job, checked):
        announced.append((job[1], list(checked)))

    report = independent_item_reviews(entries, 2, inspect, announce)
    assert list(report.items()) == [("a", "first"), ("b", "second"), ("c", "third")]
    assert announced == [("a", []), ("b", []), ("c", ["b"])]


def test_staged_batching_requires_the_full_context_and_gateway_bound_result(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from forge_factory.lrtx.swe3_phase import inspection_slots

    runner = SimpleNamespace(profile={"_sha256": "profile"}, context=262144, gateway="http://127.0.0.1:8080/v1")
    monkeypatch.delenv("FORGE_SWE3_INSPECTION_ACTIVATION", raising=False)
    assert inspection_slots(runner) == 1
    activation = tmp_path / "verified-activation.json"
    monkeypatch.setenv("FORGE_SWE3_INSPECTION_ACTIVATION", str(activation))
    production = {"qualified": True, "context_per_request": runner.context,
                  "runtime": {"source_profile_sha256": runner.profile["_sha256"]}}
    report = {"qualified": True, "production_configuration": production}
    sealed = {"schema": "swe3-inspection-batch-activation/1", "slots": 2, "profile": runner.profile["_sha256"],
              "gateway": runner.gateway, "context_per_request": runner.context, "benchmark": tasks.identity(report)}
    tasks.save(tmp_path / "benchmark-result.json", {**report, "sha256": tasks.identity(report)})
    tasks.save(activation, {**sealed, "sha256": tasks.identity(sealed)})
    assert inspection_slots(runner) == 2
    runner.context = 131072
    with pytest.raises(ValueError, match="ACTIVATION_UNBOUND"):
        inspection_slots(runner)
    runner.context = 262144
    report["qualified"] = False
    tasks.save(tmp_path / "benchmark-result.json", {**report, "sha256": tasks.identity(report)})
    with pytest.raises(ValueError, match="QUALIFICATION_UNBOUND"):
        inspection_slots(runner)


def test_author_rotation_smoke_checks_the_pinned_role_and_structured_answer(plan, monkeypatch):
    profile = {"_sha256": plan["profile_sha256"]}
    monkeypatch.setattr(comparison.profile, "load", lambda _: profile)
    monkeypatch.setattr(comparison.profile, "role_models", lambda _: {"author": "local-author"})
    monkeypatch.setattr(comparison, "review_profile", lambda: {"sha256": plan["criteria"]})
    bindings = []

    class Runner:
        def __init__(self, _workspace, _detail, profile_id, criteria):
            bindings.append((profile_id, criteria))

        def perform(self, role, task, instructions, sources, schema, verify):
            assert role == "author" and task == "qualify-author-gateway"
            assert isinstance(instructions, str)
            status, = schema["properties"]["status"]["enum"]
            answer = {"status": status}
            assert not verify(answer)
            assert verify({"status": "different"})
            assert sources == [tasks.source("qualification-evidence", answer)]
            return {"model": "local-author", "answer": answer, "receipt_sha256": "sealed-author-receipt"}

    monkeypatch.setattr(comparison.tasks, "TaskRunner", Runner)
    assert comparison.author_smoke(plan) == {"model": "local-author", "receipt": "sealed-author-receipt",
                                             "plan": plan["sha256"], "passed": True}
    assert bindings == [(plan["profile"], plan["criteria"])]
