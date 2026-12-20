"""EXP-001 section 5.2 (EXP-D2): the replay sender against the production gateway's `durable_admitted` with
`managed_compute`, on the same fake worker and the same bodies. The gateway's durable ledger calls (binding access,
reserve, start, reconcile) and the experiment receiver are stubbed; the CPU worker calls, the measurement, the
custody checks, the deadline and the completion classification are the real gateway code. Model-free."""
from __future__ import annotations

import asyncio
import contextlib
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from forge_factory import llm_gateway
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import digest
from forge_factory.lrtx.compute_profile import REFERENCE_MODELS
from forge_factory.lrtx.request_measurement import METHOD

AUTHOR = REFERENCE_MODELS["author"]
INSTANCE = {"instance": "fixture"}


class SpyWorkers(X.FakeWorkers):
    def __init__(self, calls, *, deadline_s=60.0, change_after=None):
        super().__init__(dict(REFERENCE_MODELS))
        self.calls, self.change_after = calls, change_after
        self.settings.job_deadline_s = deadline_s
        self.profile = {"_sha256": "a" * 64}
        self.runtime_ref = {"path": "/fixture/run/compute-runtime.json", "sha256": "b" * 64}
        self.verifies = 0

    @contextlib.asynccontextmanager
    async def running(self):
        yield self

    async def require_current(self, model):
        self.calls.append("require_current")
        return dict(self.receipt)

    def verify_current(self, model):
        self.calls.append("verify_current")
        self.verifies += 1
        if self.change_after is not None and self.verifies > self.change_after:
            return {"worker": "changed"}
        return dict(self.receipt)

    def check_measurement(self, body, measurement):
        self.calls.append("check_measurement")
        return super().check_measurement(body, measurement)

    def finished(self, complete):
        self.calls.append(f"finished:{complete}")
        super().finished(complete)


def body(**over):
    capture = X.synthetic_capture()
    return json.dumps({**capture["request"], **over}).encode()


def reply(kind):
    async def handler(request):
        if kind == "timeout":
            await asyncio.sleep(5)
        status = 500 if kind == "500" else 200
        choice = {"message": {"content": "{}"}}
        if kind in ("stop", "length"):
            choice["finish_reason"] = kind
        return httpx.Response(status, json={"choices": [choice], "usage": {"prompt_tokens": 9, "completion_tokens": 3}})
    return handler


def measurement(calls, seen, input_tokens=100):
    async def measure(client, body_):
        calls.append("measure")
        seen.append(digest(body_))
        return {"sha256": digest(body_), "input_tokens": input_tokens}
    return measure


def gateway(monkeypatch, tmp_path, kind="stop", *, input_tokens=100, change_after=None, deadline_s=60.0, raw=None):
    """Post one bound request through the real gateway; returns (status, json, calls, measured digests)."""
    from forge_factory.afo import native_experiment_adapter, provider_recovery, queue, request_admission
    from forge_factory.lrtx import admission, request_measurement

    calls, seen = [], []
    workers = SpyWorkers(calls, deadline_s=deadline_s, change_after=change_after)
    for key, value in {"FORGE_AFO_QUEUE_SCOPE": "line-local", "FORGE_DURABLE_AUTONOMY": "1",
                       "FORGE_OPERATIONS_PROFILE": "cpu", "FORGE_LRTX_PROFILE": "cpu",
                       "FORGE_GATEWAY_ROUTES": json.dumps(workers.routes), "FORGE_STATE_DIR": str(tmp_path / "state"),
                       "FORGE_GATEWAY_REQUEST_MEASUREMENT": json.dumps({m: METHOD for m in workers.routes})}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(queue, "Store", lambda *a, **k: object())
    monkeypatch.setattr(request_admission, "require_binding_access", lambda *a, **k: None)
    monkeypatch.setattr(request_admission, "reserve", lambda *a, **k: {"request_id": "r", "mission_id": "m"})
    monkeypatch.setattr(request_admission, "start", lambda *a, **k: calls.append("start"))
    monkeypatch.setattr(request_admission, "reconcile", lambda *a, **k: None)
    monkeypatch.setattr(native_experiment_adapter, "receive", lambda *a, **k: None)
    monkeypatch.setattr(provider_recovery, "current_instance", lambda: dict(INSTANCE))
    monkeypatch.setattr(request_measurement, "measure", measurement(calls, seen, input_tokens))
    handler = reply(kind)

    async def post(request):
        calls.append("post")
        return await handler(request)

    app = llm_gateway.create_app(upstream="http://127.0.0.1:9", meter_path=tmp_path / "usage.jsonl",
                                 transport=httpx.MockTransport(post), admission=admission.Admission(max_inflight=1),
                                 request_timeout_s=60, managed_compute=workers)
    payload = json.loads(raw or body())
    payload["forge_execution"] = {"job_id": "j", "nonce": "n", "request_id": "r", "role": "swe3-author"}
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json=payload)
    return response.status_code, response.json(), calls, seen


def replay(tmp_path, kind="stop", *, input_tokens=100, change_after=None, deadline_s=60.0, raw=None, overrides=True):
    calls, seen = [], []
    workers = SpyWorkers(calls, deadline_s=deadline_s, change_after=change_after)
    handler = reply(kind)

    async def post_handler(request):
        calls.append("post")
        return await handler(request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(post_handler), trust_env=False) as client:
            ctx = X.SendContext(root=tmp_path / "replay", workers=workers, client=client, manifest_sha256="0" * 64,
                                lifetime=1, current_instance=lambda: dict(INSTANCE),
                                measure=measurement(calls, seen, input_tokens), authority=lambda: None,
                                deadline_s=deadline_s)
            return await X.send(ctx, item="i", arm="control", role="author", body=raw or body(), cap=X.C_A_MIN, n=1,
                                retry_of=None)

    return asyncio.run(run()), calls, seen


def test_same_transformed_body_without_the_replay_overrides(monkeypatch, tmp_path):
    status, _, _, seen = gateway(monkeypatch, tmp_path)
    workers = SpyWorkers([])
    _, prepared = X.replay_body(workers, body(), None, overrides=False)
    assert status == 200 and seen[0] == digest(prepared)
    # the overrides only add cache_prompt and set max_tokens
    _, overridden = X.replay_body(workers, body(), X.C_A_MIN)
    assert {k: v for k, v in overridden.items() if k not in ("cache_prompt", "max_tokens", "thinking_budget_tokens")} \
        == {k: v for k, v in prepared.items() if k not in ("max_tokens", "thinking_budget_tokens")}


@pytest.mark.parametrize("kind,completed", [("stop", True), ("length", True), ("none", False), ("500", False),
                                            ("timeout", False)])
def test_same_completion_classification(monkeypatch, tmp_path, kind, completed):
    deadline = 0.3 if kind == "timeout" else 60.0
    _, _, gw_calls, _ = gateway(monkeypatch, tmp_path, kind, deadline_s=deadline)
    out, rp_calls, _ = replay(tmp_path, kind, deadline_s=deadline)
    assert [c for c in gw_calls if c.startswith("finished")] == [f"finished:{completed}"]
    assert [c for c in rp_calls if c.startswith("finished")] == [f"finished:{completed}"]
    assert out["state"] == ("QUIESCENT" if completed else "UNKNOWN")


def test_same_call_order(monkeypatch, tmp_path):
    _, _, gw, _ = gateway(monkeypatch, tmp_path)
    _, rp, _ = replay(tmp_path)
    for calls in (gw, rp):
        # require_current before measure; check_measurement right after the same-worker check that follows the
        # last measure; a same-worker check right before the post; require_current right after it
        check = calls.index("check_measurement")
        assert calls[0] == "require_current" and calls.index("measure") == 1
        assert calls[check - 1] == "verify_current" and calls[check - 2] == "measure"
        post = calls.index("post")
        assert calls[post - 1] == "verify_current" and calls[post + 1] == "require_current"
        assert calls[-1].startswith("finished")
    assert gw == ["require_current", "measure", "verify_current", "check_measurement", "verify_current", "start",
                  "verify_current", "post", "require_current", "finished:True"]
    assert rp == ["require_current", "measure", "measure", "verify_current", "check_measurement", "verify_current",
                  "post", "require_current", "finished:True"]


def test_same_refusal_codes(monkeypatch, tmp_path):
    from forge_factory.lrtx.compute_workers import WorkerUnavailable

    workers = SpyWorkers([])
    # model not pinned, no output reserve: the shared step-2 transform (overrides disabled) and the gateway agree
    for raw, code in ((body(model="other"), "COMPUTE_MODEL_NOT_PINNED"),
                      (json.dumps({k: v for k, v in json.loads(body()).items() if k != "max_tokens"}).encode(),
                       "COMPUTE_CONTEXT_OUTPUT_RESERVE_REQUIRED")):
        status, payload, _, _ = gateway(monkeypatch, tmp_path, raw=raw)
        assert payload["error"]["type"] == code
        with pytest.raises(WorkerUnavailable) as exc:
            X.replay_body(workers, raw, None, overrides=False)
        assert exc.value.code == code
    # does not fit
    status, payload, _, _ = gateway(monkeypatch, tmp_path, input_tokens=32768)
    out, _, _ = replay(tmp_path / "a", input_tokens=32768)
    assert payload["error"]["type"] == out["code"] == "COMPUTE_CONTEXT_DOES_NOT_FIT"
    # custody change before the send
    status, payload, gw, _ = gateway(monkeypatch, tmp_path, change_after=0)
    out, rp, _ = replay(tmp_path / "b", change_after=0)
    assert payload["error"]["type"] == out["code"] == "COMPUTE_WORKER_RECEIPT_CHANGED"
    assert "finished:False" in gw and "finished:False" in rp and "post" not in gw + rp


def test_replay_client_timeout_shape():
    client = X.replay_client()
    try:
        assert client.timeout == httpx.Timeout(X.JOB_DEADLINE_S, connect=10)
        assert client.trust_env is False
    finally:
        asyncio.run(client.aclose())
