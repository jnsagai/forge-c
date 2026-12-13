import threading

import pytest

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
