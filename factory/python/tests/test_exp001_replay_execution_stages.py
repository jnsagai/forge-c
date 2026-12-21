"""Model-free qualification of the pre-registered Stage A selection and stop rules."""
import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused


def sample(reduced=False):
    a = [f"a{i}" for i in range(3 if reduced else 6)]
    b = [f"b{i}" for i in range(32)]
    return {"A6": a, "B24": b[:24], "B32": b, "stage_a_reduced": reduced, "simulation_seed": 91}


def pairs(manifest, values):
    return {item: {"control-1": {"state": "QUIESCENT", "finish_reason": "stop", "output_tokens": c},
                   "control-2": {"state": "QUIESCENT", "finish_reason": "stop", "output_tokens": v}}
            for item, (c, v) in zip(manifest["A6"], values)}


def test_reduced_stage_a_uses_b24_without_calls():
    manifest = sample(reduced=True)
    result = X.stage_a_summary(manifest, "a" * 64, {})
    assert result["status"] == "STAGE_A_REDUCED" and result["selected"] == manifest["B24"]
    assert result["simulation"] is None


def test_a_a_truncation_stops_before_stage_b():
    manifest = sample()
    outcomes = pairs(manifest, [(100, 100)] * 6)
    for item in manifest["A6"][:3]:
        outcomes[item]["control-1"]["finish_reason"] = "length"
    result = X.stage_a_summary(manifest, "a" * 64, outcomes)
    assert result["rule"] == "1b" and result["selected"] == []


def test_a_a_systematic_difference_stops_before_stage_b():
    manifest = sample()
    result = X.stage_a_summary(manifest, "a" * 64, pairs(manifest, [(110, 100)] * 6))
    assert result["rule"] == "1c" and result["selected"] == []


def test_a_a_variance_can_select_only_sealed_extended_sample():
    manifest = sample()
    values = [(200, 100), (100, 200)] * 3
    result = X.stage_a_summary(manifest, "a" * 64, pairs(manifest, values))
    assert result["status"] == "READY" and result["selected"] == manifest["B32"]
    assert result["simulation"]["seed"] == manifest["simulation_seed"]
    assert result["simulation"]["draws"] == 10000


def test_a_a_incomplete_replica_refuses():
    manifest = sample()
    outcomes = pairs(manifest, [(100, 100)] * 6)
    del outcomes[manifest["A6"][0]]
    with pytest.raises(Refused, match="STAGE_A_INCOMPLETE"):
        X.stage_a_summary(manifest, "a" * 64, outcomes)

def test_completed_role_cannot_be_resampled_and_unknown_retries_on_new_lifetime(tmp_path):
    import asyncio
    import json
    from contextlib import nullcontext
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    class Pacer:
        work = staticmethod(nullcontext)

    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    measure = X.fake_measure()
    body = json.dumps(X.synthetic_capture()["request"]).encode()
    calls = []

    async def post(client, route, request, deadline):
        calls.append(request["max_tokens"])
        return 200, {"choices": [{"message": {"content": "fixture reply"}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 100, "completion_tokens": 10}}

    async def unknown(*args):
        return 500, {}

    async def run():
        transformed, _, sha = await X.transform(workers, None, body, X.C_A_MIN, measure=measure)
        ctx = X.SendContext(root=tmp_path, workers=workers, client=None, manifest_sha256="a" * 64, lifetime=1,
                            current_instance=lambda: {"instance": "fake"}, measure=measure,
                            authority=lambda: None, post=post)
        kwargs = dict(item="a" * 64, arm="control-1", role="author", body=body, cap=X.C_A_MIN,
                      sealed_sha256=sha, max_tokens=transformed["max_tokens"])
        one = await X.execute_role(ctx, Pacer(), **kwargs)
        assert one["output_tokens"] == 10 and one["finish_reason"] == "stop"
        assert await X.execute_role(ctx, Pacer(), **kwargs) == one
        assert len(calls) == 1
        ctx.post = unknown
        kwargs["arm"] = "control-2"
        with pytest.raises(X.RetireLifetime):
            await X.execute_role(ctx, Pacer(), **kwargs)
        ctx = X.SendContext(root=tmp_path, workers=X.FakeWorkers(dict(REFERENCE_MODELS)), client=None, manifest_sha256="a" * 64, lifetime=2,
                            current_instance=lambda: {"instance": "fake2"}, measure=measure,
                            authority=lambda: None, post=post)
        two = await X.execute_role(ctx, Pacer(), **kwargs)
        assert two["n"] == 2 and len(calls) == 2
        ledger = X.Ledger(tmp_path)
        assert "UNKNOWN" in ledger.files("a" * 64, "control-2", "author")[1]
        assert "QUIESCENT" in ledger.files("a" * 64, "control-2", "author")[2]
    asyncio.run(run())

def test_stage_a_runs_each_control_twice_and_reuses_all_replies(tmp_path):
    import asyncio
    import base64
    import json
    from contextlib import nullcontext
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    class Pacer:
        work = staticmethod(nullcontext)

    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    measure = X.fake_measure()
    body = json.dumps(X.synthetic_capture()["request"]).encode()
    calls = []

    async def post(client, route, request, deadline):
        calls.append(request["max_tokens"])
        return 200, {"choices": [{"message": {"content": "fixture reply"}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 100, "completion_tokens": 10}}

    async def run():
        transformed, _, sha = await X.transform(workers, None, body, X.C_A_MIN, measure=measure)
        ctx = X.SendContext(root=tmp_path, workers=workers, client=None, manifest_sha256="a" * 64, lifetime=1,
                            current_instance=lambda: {"instance": "fake"}, measure=measure,
                            authority=lambda: None, post=post)
        manifest = sample()
        control = {"body_b64": base64.b64encode(body).decode(), "transformed_sha256": sha,
                   "max_tokens": transformed["max_tokens"]}
        manifest.update(C_A=X.C_A_MIN, items={case: {"control": control} for case in manifest["A6"]})
        result = await X.stage_a_execute(ctx, Pacer(), manifest)
        assert result["status"] == "READY" and result["selected"] == manifest["B24"]
        assert len(calls) == 12
        assert result["author_rate"]["output_tokens"] == 120
        again = await X.stage_a_execute(ctx, Pacer(), manifest)
        assert again == result and len(calls) == 12
    asyncio.run(run())


def test_stage_a_is_registered_but_disabled():
    assert X.STAGE_RUNNERS["stage-a"] is X.stage_a
    with pytest.raises(Refused, match="EXP001_STAGE_NOT_ENABLED"):
        X.stage_gate("stage-a")


def test_two_unknowns_retire_each_lifetime_before_another_case(tmp_path):
    import asyncio
    import json
    from contextlib import nullcontext
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    class Pacer:
        work = staticmethod(nullcontext)

    async def unknown(*_args):
        return 503, {}

    async def run():
        body = json.dumps(X.synthetic_capture()["request"]).encode()
        for k in (1, 2):
            workers = X.FakeWorkers(dict(REFERENCE_MODELS))
            ctx = X.SendContext(root=tmp_path, workers=workers, client=None, manifest_sha256="a" * 64,
                                lifetime=k, current_instance=lambda: {"instance": k}, measure=X.fake_measure(),
                                authority=lambda: None, post=unknown)
            with pytest.raises(X.RetireLifetime):
                await X.execute_role(ctx, Pacer(), item="i", arm="control-1", role="author", body=body,
                                     cap=X.C_A_MIN)
            assert workers.retirement_required
            with pytest.raises(X.RetireLifetime):
                await X.execute_role(ctx, Pacer(), item="i", arm="control-2", role="author", body=body,
                                     cap=X.C_A_MIN)
            assert not X.Ledger(tmp_path).files("i", "control-2", "author")
        ctx = X.SendContext(root=tmp_path, workers=X.FakeWorkers(dict(REFERENCE_MODELS)), client=None,
                            manifest_sha256="a" * 64, lifetime=3, current_instance=lambda: {"instance": 3},
                            measure=X.fake_measure(), authority=lambda: None, post=unknown)
        result = await X.execute_role(ctx, Pacer(), item="i", arm="control-1", role="author", body=body,
                                      cap=X.C_A_MIN)
        assert result == {"state": "UNSCORED", "code": "SECOND_UNKNOWN"}
        assert not ctx.workers.retirement_required
    asyncio.run(run())


def test_presend_custody_refusal_does_not_consume_retries_in_retired_worker(tmp_path):
    import asyncio
    import json
    from contextlib import nullcontext
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    class Pacer:
        work = staticmethod(nullcontext)

    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    old = workers.verify_current
    count = 0

    def verify(model):
        nonlocal count
        count += 1
        return {"worker": "changed"} if count == 1 else old(model)

    workers.verify_current = verify
    ctx = X.SendContext(root=tmp_path, workers=workers, client=None, manifest_sha256="a" * 64, lifetime=1,
                        current_instance=lambda: {}, measure=X.fake_measure(), authority=lambda: None)
    body = json.dumps(X.synthetic_capture()["request"]).encode()
    with pytest.raises(X.RetireLifetime):
        asyncio.run(X.execute_role(ctx, Pacer(), item="i", arm="control-1", role="author", body=body,
                                   cap=X.C_A_MIN))
    assert workers.retirement_required and count == 1
    assert list(X.Ledger(tmp_path).files("i", "control-1", "author")) == [1]


def test_send_guard_consumes_one_shot_event_only_with_pacing_latch(tmp_path):
    import asyncio
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    class Guard:
        reasons = [["MEMORY_HIGH_EVENTS"], []]
        def check(self):
            return self.reasons.pop(0) if self.reasons else []
        def _record(self, *_):
            pass

    guard = Guard()
    now = [0.0]
    pacer = X.Pacer(guard, clock=lambda: now[0])
    ctx = X.SendContext(root=tmp_path, workers=X.FakeWorkers(dict(REFERENCE_MODELS)), client=None,
                        manifest_sha256="a" * 64, lifetime=1, current_instance=lambda: {}, guard=guard)
    result = asyncio.run(X.send(ctx, item="i", arm="control-1", role="author", body=b"{}", cap=1,
                               n=1, retry_of=None, pacer=pacer))
    assert result["state"] == "PAUSED" and pacer.paused_since == 0
    assert not X.Ledger(tmp_path).files("i", "control-1", "author")
    now[0] = 1
    assert not pacer.ready()
    now[0] = 1800
    assert not pacer.ready()
    now[0] = 1801
    assert pacer.ready()


def test_failure_only_ledger_must_be_immutable_and_bound(tmp_path):
    from forge_factory.afo.durable import immutable_json
    ledger = X.Ledger(tmp_path)
    refusal = X.refusal_record(item="other", arm="control-1", role="author", n=1,
                                code="RECONSTRUCTION_FAILED", reserved=False, retry_of=None, lifetime=1)
    path = ledger.path("i", "control-1", "author", 1, "REFUSED")
    immutable_json(path, refusal)
    with pytest.raises(Refused, match="LEDGER_INVALID"):
        X.checked_role_attempts(ledger, "i", "control-1", "author")
    valid = X.refusal_record(item="valid", arm="control-1", role="author", n=1,
                             code="RECONSTRUCTION_FAILED", reserved=False, retry_of=None, lifetime=1)
    valid_path = ledger.path("valid", "control-1", "author", 1, "REFUSED")
    immutable_json(valid_path, valid)
    assert X.checked_role_attempts(ledger, "valid", "control-1", "author")
    valid_path.chmod(0o600)
    with pytest.raises(Refused):
        X.checked_role_attempts(ledger, "valid", "control-1", "author")


def test_global_lifetime_number_can_exceed_eight_while_stage_budget_is_unspent(tmp_path):
    import asyncio
    from forge_factory.afo import exp001_replay_launcher as L
    from forge_factory.afo.durable import immutable_json
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS
    inst = {"instance": "fixture"}
    for k in range(1, 9):
        immutable_json(tmp_path / "run/lifetimes" / f"{k}.json", {"k": k, "stage": "m0"})
    immutable_json(tmp_path / "run/lifetimes/9.json", {"k": 9, "stage": "stage-a", "provider_instance_sha256": L.digest(inst)})
    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    assert asyncio.run(X.record_lifetime(tmp_path, 9, workers, inst))["stage"] == "stage-a"
    for k in range(10, 18):
        immutable_json(tmp_path / "run/lifetimes" / f"{k}.json", {"k": k, "stage": "stage-a"})
    with pytest.raises(X.StageStop, match="LIFETIMES_EXHAUSTED"):
        asyncio.run(X.record_lifetime(tmp_path, 9, workers, inst))


def test_zero_variance_simulation_obeys_efficiency_threshold():
    results = X.simulate(1, 24, 0.0, [0.0] * 6, draws=5)
    assert results["rates"]["0"]["normal"]["NONE"] == 1
    assert results["rates"]["ln0.75"]["normal"]["BETTER"] == 1
    assert results["rates"]["ln0.75"]["bootstrap"]["BETTER"] == 1


def test_stage_a_does_not_publish_after_final_sample_failure(tmp_path):
    import asyncio

    class Pacer:
        sample_error = None
        def wait(self):
            raise AssertionError("must propagate the sampler failure first")

    async def run():
        pacer, done = Pacer(), asyncio.Event()
        async def sampler():
            await done.wait()
            pacer.sample_error = X.RetireLifetime("CPU_CONFINEMENT_VIOLATED")
        with pytest.raises(X.RetireLifetime, match="CPU_CONFINEMENT_VIOLATED"):
            await X.publish_stage_a_result(tmp_path, {"status": "READY"}, pacer, done, asyncio.create_task(sampler()))
        assert not (tmp_path / "result/stage-a.json").exists()
    asyncio.run(run())


def test_ledger_rejects_same_lifetime_unknown_retry_and_future_lifetime(tmp_path):
    import asyncio
    import json
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS
    from forge_factory.afo.durable import immutable_json

    async def unknown(*_args):
        return 503, {}

    async def add(n):
        workers = X.FakeWorkers(dict(REFERENCE_MODELS))
        ctx = X.SendContext(root=tmp_path, workers=workers, client=None, manifest_sha256="a" * 64, lifetime=1,
                            current_instance=lambda: {"instance": 1}, measure=X.fake_measure(),
                            authority=lambda: None, post=unknown)
        body = json.dumps(X.synthetic_capture()["request"]).encode()
        await X.send(ctx, item="i", arm="control-1", role="author", body=body, cap=X.C_A_MIN,
                     n=n, retry_of=n-1 if n>1 else None)
    asyncio.run(add(1))
    assert X.checked_role_attempts(X.Ledger(tmp_path), "i", "control-1", "author")
    asyncio.run(add(2))
    with pytest.raises(Refused, match="retry lifetime"):
        X.checked_role_attempts(X.Ledger(tmp_path), "i", "control-1", "author")
    row = X.refusal_record(item="j", arm="control-1", role="author", n=1, code="RECONSTRUCTION_FAILED",
                           reserved=False, retry_of=None, lifetime=3)
    immutable_json(X.Ledger(tmp_path).path("j", "control-1", "author", 1, "REFUSED"), row)
    with pytest.raises(Refused, match="future lifetime"):
        X.checked_role_attempts(X.Ledger(tmp_path), "j", "control-1", "author", current_lifetime=2)


def test_ledger_rejects_resend_after_terminal_refusal_and_three_refusals(tmp_path):
    from forge_factory.afo.durable import immutable_json
    ledger = X.Ledger(tmp_path)
    for n, code in enumerate(["RECONSTRUCTION_FAILED", "COMPUTE_CONTEXT_DOES_NOT_FIT"], 1):
        row = X.refusal_record(item="i", arm="control-1", role="author", n=n, code=code,
                               reserved=False, retry_of=n-1 if n>1 else None, lifetime=1)
        immutable_json(ledger.path("i", "control-1", "author", n, "REFUSED"), row)
    with pytest.raises(Refused, match="retry after terminal"):
        X.checked_role_attempts(ledger, "i", "control-1", "author")
    for n in range(1, 5):
        row = X.refusal_record(item="j", arm="control-1", role="author", n=n, code="REFUSED_TEST",
                               reserved=False, retry_of=n-1 if n>1 else None, lifetime=1)
        immutable_json(ledger.path("j", "control-1", "author", n, "REFUSED"), row)
    with pytest.raises(Refused, match="retry after terminal"):
        X.checked_role_attempts(ledger, "j", "control-1", "author")


def test_failure_only_record_must_bind_recorded_stage_lifetime(tmp_path, monkeypatch):
    from forge_factory.afo.durable import immutable_json
    ledger = X.Ledger(tmp_path)
    row = X.refusal_record(item="i", arm="control-1", role="author", n=1, code="RECONSTRUCTION_FAILED",
                           reserved=False, retry_of=None, lifetime=1)
    immutable_json(ledger.path("i", "control-1", "author", 1, "REFUSED"), row)
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    launch = {"k": 1, "stage": "m0"}
    immutable_json(tmp_path / "run/lifetimes/1.json", launch)
    immutable_json(tmp_path / "ledger/lifetimes/1.json", {**launch, "worker_receipts": {}})
    with pytest.raises(Refused, match="stage lifetime binding"):
        X.checked_role_attempts(ledger, "i", "control-1", "author")


def test_ledger_rejects_noncanonical_duplicate_attempt_filename(tmp_path):
    from forge_factory.afo.durable import immutable_json
    ledger = X.Ledger(tmp_path)
    row = X.refusal_record(item="i", arm="control-1", role="author", n=1, code="RECONSTRUCTION_FAILED",
                           reserved=False, retry_of=None, lifetime=1)
    path = ledger.path("i", "control-1", "author", 1, "REFUSED")
    immutable_json(path, row)
    assert X.checked_role_attempts(ledger, "i", "control-1", "author")
    immutable_json(path.with_name("author-01.REFUSED.json"), row)
    with pytest.raises(Refused, match="noncanonical attempt filename"):
        X.checked_role_attempts(ledger, "i", "control-1", "author")


def test_matching_stage_failure_only_lifetime_requires_both_model_receipts(tmp_path, monkeypatch):
    from forge_factory.afo.durable import immutable_json
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS
    ledger = X.Ledger(tmp_path)
    row = X.refusal_record(item="i", arm="control-1", role="author", n=1, code="RECONSTRUCTION_FAILED",
                           reserved=False, retry_of=None, lifetime=1)
    immutable_json(ledger.path("i", "control-1", "author", 1, "REFUSED"), row)
    launch = {"k": 1, "stage": "stage-a"}
    immutable_json(tmp_path / "run/lifetimes/1.json", launch)
    immutable_json(tmp_path / "ledger/lifetimes/1.json", {**launch, "worker_receipts": {REFERENCE_MODELS["inspector"]: "a"*64}})
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    with pytest.raises(Refused, match="stage lifetime binding"):
        X.checked_role_attempts(ledger, "i", "control-1", "author")
