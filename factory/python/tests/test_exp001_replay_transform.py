"""EXP-001 section 2 R5/R7 and section 3 scoring on the driver side. Model-free: a fake worker and a fake native
measurement with the real `prepare_body`/`check_measurement` of `ComputeWorkers`."""
from __future__ import annotations

import asyncio
import json

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, digest
from forge_factory.lrtx.compute_profile import REFERENCE_MODELS
from forge_factory.lrtx.compute_workers import WorkerUnavailable

AUTHOR = REFERENCE_MODELS["author"]


def bodies(op="HAL_X_Op"):
    capture = X.synthetic_capture(op)
    control = json.dumps(capture["request"]).encode()
    instructions = X.user_content(capture["request"]).split("\n", 1)[1].split("\n\nSOURCE ")[0]
    span = X.instruction_span(control, op, instructions)
    variant, _ = X.variant_body(control, span, "Shorter wording. Write requirements in EARS form.")
    return control, variant


def run(coro):
    return asyncio.run(coro)


def test_r5_arms_differ_only_in_the_span_with_equal_max_tokens_and_cache_off():
    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    control, variant = bodies()
    measure = X.fake_measure()
    c = run(X.transform(workers, None, control, X.C_A_MIN, measure=measure))
    v = run(X.transform(workers, None, variant, X.C_A_MIN, measure=measure))
    assert c[0]["cache_prompt"] is False and v[0]["cache_prompt"] is False
    # the inputs differ, so max_tokens may differ; both arms then use the smaller value
    limit = min(c[0]["max_tokens"], v[0]["max_tokens"])
    c = run(X.transform(workers, None, control, X.C_A_MIN, measure=measure, max_tokens=limit))
    v = run(X.transform(workers, None, variant, X.C_A_MIN, measure=measure, max_tokens=limit))
    assert X.arms_differ_only_in_span(c[0], v[0])
    assert c[2] == digest(c[0]) == c[1]["sha256"]


def test_two_pass_max_tokens_and_thinking_cap():
    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    control, _ = bodies()
    seen = []

    async def measure(client, body):
        seen.append(dict(body))
        return {"sha256": digest(body), "input_tokens": 20000}

    out, measured, _ = run(X.transform(workers, None, control, X.C_A_MIN, measure=measure))
    assert seen[0]["max_tokens"] == X.C_A_MIN  # provisional
    assert out["max_tokens"] == 32768 - 20000 - 16 == seen[1]["max_tokens"]
    assert out["thinking_budget_tokens"] == out["max_tokens"] // 2  # captured 16384 capped at max_tokens // 2
    small = run(X.transform(workers, None, control, 4000, measure=measure))[0]
    assert small["max_tokens"] == 4000 and small["thinking_budget_tokens"] == 2000


@pytest.mark.parametrize("input_tokens,fits", [(32768 - 100, True), (32768 - 99, False)])
def test_check_measurement_boundary_uses_less_or_equal(input_tokens, fits):
    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    body = {"model": AUTHOR, "max_tokens": 100}
    if fits:
        workers.check_measurement(body, {"input_tokens": input_tokens})
    else:
        with pytest.raises(WorkerUnavailable):
            workers.check_measurement(body, {"input_tokens": input_tokens})


def test_does_not_fit_and_measure_digest_mismatch_are_refused():
    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    control, _ = bodies()

    async def full(client, body):
        return {"sha256": digest(body), "input_tokens": 32768}

    with pytest.raises(Refused) as exc:
        run(X.transform(workers, None, control, X.C_A_MIN, measure=full))
    assert exc.value.code == "COMPUTE_CONTEXT_DOES_NOT_FIT"

    async def wrong(client, body):
        return {"sha256": "0" * 64, "input_tokens": 100}

    with pytest.raises(Refused) as exc:
        run(X.transform(workers, None, control, X.C_A_MIN, measure=wrong))
    assert exc.value.code == "RECONSTRUCTION_FAILED"


def test_r7_gpu_transform_record_against_a_fixture_profile():
    control, _ = bodies()
    profile = {"gateway": {"reasoning": {AUTHOR: {"effort": "medium", "extra_output_tokens": 131072}}}}
    record = X.gpu_transform_record(control, profile)
    assert record["gpu_max_tokens"] == 6000 + 131072 and record["reasoning_effort"] == "medium"
    assert len(record["gpu_transformed_sha256"]) == 64


def test_role_does_not_change_the_cpu_transform_without_role_efforts():
    from forge_factory.llm_gateway import sanitize_request

    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    control, _ = bodies()
    base = sanitize_request(json.loads(control), role=None, policy=workers.reasoning)
    assert all(sanitize_request(json.loads(control), role=role, policy=workers.reasoning) == base
               for role in ("swe3-author", "swe3-inspector"))
