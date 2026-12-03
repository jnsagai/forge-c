"""Plant Floor chat: keyless access, questions cannot execute, commands retain existing scope.

All command effects here use temporary state or doubles. Never pause the live line to test its dashboard.
"""
import hashlib
import json
from pathlib import Path
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from forge_factory.lrtx import operator_chat as C, operator_chat_runtime as R, progress_api as P

FACTS = {"observed_at": "2026-11-17T00:00:00Z", "orders": [{"wo": "WO-TIM-L52B", "state": "RUNNING",
         "note": "SWE.1 inspect: 4/16 criteria", "eta": {"hhmm": "14:00", "basis": "live 25%"}}],
         "station": {"model": "qwen-local"}, "supervisor": {"issues": []}, "owner_lane": {"control": {"paused": "0"}}}


def request(kind="question", **extra):
    return {"id": "owner-chat-request-0001", "kind": kind, "message": "How is TIM doing?", **extra}


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:" + str(server.server_port)


def http(url, body=None, headers=None):
    req = Request(url, data=json.dumps(body).encode() if body is not None else None,
                  headers={"Content-Type": "application/json", **(headers or {})})
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        raw = response.read()
        return response.code, json.loads(raw) if response.headers.get_content_type() == "application/json" else raw


AUTH = {"X-Forge-Control": "operator-chat"}


def test_owner_message_is_durable_redacted_and_idempotent(tmp_path):
    store = C.Store(tmp_path)
    body = request(message="api_key=sk-123456789012345678901234 pause please")
    first = store.submit(body)
    assert "sk-123" not in first["message"]
    assert store.submit(body)["id"] == first["id"]
    with pytest.raises(ValueError, match="IDEMPOTENCY_CONFLICT"):
        store.submit(request(message="different order"))
    assert len(C.Store(tmp_path).history()) == 1


def test_crash_does_not_replay_a_possibly_executed_order(tmp_path):
    store = C.Store(tmp_path)
    store.submit(request("resume"))
    assert store.claim()["kind"] == "resume"
    restarted = C.Store(tmp_path)
    assert restarted.get(request()["id"])["state"] == "UNKNOWN"
    assert restarted.claim() is None
    assert restarted.submit(request("resume"))["state"] == "UNKNOWN"


def test_question_containing_an_order_cannot_dispatch_it(tmp_path, monkeypatch):
    broker = C.Broker(C.Store(tmp_path), "http://127.0.0.1:1")
    monkeypatch.setattr(C, "observation", lambda url: FACTS)
    monkeypatch.setattr(broker, "command", lambda row: pytest.fail("a question invoked command execution"))
    broker.store.submit(request(message="What happens if I pause or run a new driver?"))
    assert broker.once()
    value = broker.store.get(request()["id"])
    assert value["state"] == "COMPLETED" and "4/16" in value["answer"]
    assert json.loads(value["receipt"])["source"] == "factory-observation"


def test_ai_busy_falls_back_without_bypassing_gateway_or_claiming_ai_answer(tmp_path, monkeypatch):
    broker = C.Broker(C.Store(tmp_path), "http://127.0.0.1:1", gateway="http://127.0.0.1:11461")
    monkeypatch.setattr(C, "observation", lambda url: FACTS)
    calls = []
    def busy(url, **kw):
        calls.append((url, kw["data"]))
        raise HTTPError(url, 429, "durable_execution_busy_or_unbound", {}, None)
    monkeypatch.setattr(C, "bounded_json", busy)
    broker.store.submit(request(use_ai=True))
    broker.once()
    value = broker.store.get(request()["id"])
    assert "busy" in value["answer"] and "4/16" in value["answer"]
    assert len(calls) == 1 and calls[0][0] == "http://127.0.0.1:11461/v1/chat/completions"
    assert "tools" not in calls[0][1] and "version: 1.0.1" in calls[0][1]["messages"][0]["content"]
    assert json.loads(value["receipt"])["source"] == "factory-observation"


@pytest.mark.parametrize("content", ['<think>private reasoning</think>{"status":"ANSWER","answer":"ok"}',
                                     'I already fixed the factory.', '{"status":"EXECUTED","answer":"done"}'])
def test_invalid_model_output_is_not_displayed_or_persisted(tmp_path, monkeypatch, content):
    monkeypatch.setattr(C, "bounded_json", lambda *a, **k: {"choices": [{"message": {"content": content}}]})
    with pytest.raises(ValueError):
        C.answer_local_ai("hello", FACTS, "http://127.0.0.1:11461", "qwen")


def test_valid_ai_output_uses_only_the_compact_answer_and_redacts_it(monkeypatch):
    monkeypatch.setattr(C, "bounded_json", lambda *a, **k: {"choices": [{"message": {
        "content": json.dumps({"status": "ANSWER", "answer": "4/16 checks; token=abcdefgh123456", "issues": []}),
        "reasoning_content": "private reasoning must never be recorded"}}]})
    answer = C.answer_local_ai("hello", FACTS, "http://127.0.0.1:11461", "qwen")
    assert "4/16" in answer and "abcdefgh" not in answer and "reasoning" not in answer


@pytest.mark.parametrize("kind", ["fix", "improve"])
def test_free_text_change_is_recorded_but_not_turned_into_an_authorized_defect(kind):
    value = R.execute({**request(kind), "argument": ""})
    assert value["state"] == "BLOCKED" and "verified maintainer case" in value["answer"]


def test_driver_template_cannot_be_a_chat_supplied_file_or_shell_path():
    value = R.execute({**request("run"), "argument": "../../policy; rm -rf /", "templates": {}})
    assert value["state"] == "BLOCKED"


def test_approved_driver_template_still_passes_existing_intake_authority(tmp_path, monkeypatch):
    from forge_factory.afo import cli, policy, queue
    path = tmp_path / "approved.json"
    path.write_text(json.dumps({"request_id": "APPROVED-WO"}))
    calls = []
    monkeypatch.setattr(policy, "load", lambda: type("Policy", (), {"get": lambda self, k, d: 3})())
    monkeypatch.setattr(cli, "approve", lambda env, eff: calls.append(env) or (True, "EXISTING_AUTHORITY"))
    class Intake:
        def submit(self, env, **kw):
            assert kw["approve"](env) == (True, "EXISTING_AUTHORITY")
            return "afo-fixture", True
    monkeypatch.setattr(queue, "Store", Intake)
    q = {**request("run"), "argument": "approved-driver", "templates": {"approved-driver": {
        "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}}
    value = R.execute(q)
    assert value["state"] == "DISPATCHED" and value["receipt"]["order_id"] == "afo-fixture"
    assert len(calls) == 1
    path.write_text('{}')
    with pytest.raises(ValueError, match="APPROVED_TEMPLATE_CHANGED"):
        R.execute(q)


def test_verified_maintenance_case_dispatches_only_its_bound_job(tmp_path, monkeypatch):
    from forge_factory.afo import local_agent, maintainer, policy, queue, runtime
    path = tmp_path / "case.json"
    path.write_text(json.dumps({"incident": {"order_id": "afo-fixture"}}))
    monkeypatch.setattr(maintainer, "case_dir", lambda case: tmp_path)
    monkeypatch.setattr(policy, "load", lambda: object())
    monkeypatch.setattr(local_agent, "authorized", lambda order, eff: True)
    class Queue:
        def order(self, oid):
            assert oid == "afo-fixture"
            return {"order_id": oid, "state": "WAITING_EXTERNAL_CHANGE"}
        def attempts(self, oid):
            return [{"attempt_id": "attempt-fixture"}]
    monkeypatch.setattr(queue, "Store", Queue)
    monkeypatch.setattr(runtime, "workspace_of", lambda attempt: tmp_path / "workspace")
    calls = []
    def prepare(store, order, attempt, role, case, ws, eff):
        calls.append((attempt, role, case, ws))
        return {"job_id": "job-fixture", "state": "PREPARED"}
    monkeypatch.setattr(local_agent, "prepare", prepare)
    monkeypatch.setattr(local_agent, "poll", lambda store, order, job, eff: {**job, "state": "RUNNING"})
    value = R.execute({**request("fix"), "argument": "mnt-fixture"})
    assert value["state"] == "DISPATCHED" and value["receipt"]["job_id"] == "job-fixture"
    assert calls == [("attempt-fixture", "afo-factory-maintainer", path, tmp_path / "workspace")]


def test_control_uses_existing_durable_boundary_and_attributed_receipt(monkeypatch):
    from forge_factory.afo import dashboard_api as D, operations as O
    calls = []
    monkeypatch.setattr(O, "configured", lambda: True)
    monkeypatch.setenv("FORGE_OPERATIONS_INTENT", "/not-opened/mock-intent.json")
    monkeypatch.setattr(D, "control", lambda *args, **kw: calls.append((args, kw)) or {"paused": "1"})
    monkeypatch.setattr(O.Intent, "read", lambda self: {"mode": "PAUSED", "epoch": 7})
    value = R.execute({**request("pause"), "argument": ""})
    assert value["state"] == "COMPLETED" and value["receipt"]["intent"]["epoch"] == 7
    assert calls[0][0][:2] == ("pause", "owner-chat")
    assert "authentication" not in calls[0][1]  # OS-owned intent context, never a fictitious bearer identity


def test_command_without_durable_intent_is_refused(monkeypatch):
    from forge_factory.afo import operations as O
    monkeypatch.setattr(O, "configured", lambda: False)
    assert R.execute({**request("resume"), "argument": ""})["state"] == "BLOCKED"


def test_real_pause_resume_receipts_use_temporary_intent_and_queue_only(tmp_path, monkeypatch):
    from forge_factory.afo import operations as O
    from forge_factory.afo.queue import Store
    intent_dir = tmp_path / "owner"
    intent_dir.mkdir(mode=0o700)
    intent_path = intent_dir / "intent.json"
    monkeypatch.setenv("FORGE_OPERATIONS_INTENT", str(intent_path))
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("FORGE_AFO_QUEUE_SCOPE", raising=False)
    O.Intent().set("RUNNING", actor="fixture-owner", reason="isolated test", initialize=True)
    a = {**request("pause"), "argument": ""}
    paused = R.execute(a)
    assert paused["state"] == "COMPLETED" and O.Intent().read()["mode"] == "PAUSED"
    assert Store().control()["paused"] == "1"
    resumed = R.execute({**a, "kind": "resume"})
    assert resumed["state"] == "COMPLETED" and O.Intent().read()["mode"] == "RUNNING"
    assert Store().control()["paused"] == "0"
    auth = O.Intent().read()["control_context"]["authentication"]
    assert auth["method"] == "PRIVATE_INTENT_DIRECTORY_OWNER" and "credential_sha256" not in auth
    with Store().tx() as c:
        actions = c.execute("SELECT actor FROM afo_operator_actions").fetchall()
    assert actions and all(row[0] == "owner-chat" for row in actions)


def test_run_tracking_reads_queue_without_creating_store_or_claiming_a_launch(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("FORGE_AFO_QUEUE_SCOPE", "line-local")
    from forge_factory.afo.queue import default_path
    p = default_path(); p.parent.mkdir()
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE afo_work_orders (order_id TEXT,state TEXT,terminal_reason TEXT)")
        c.execute("INSERT INTO afo_work_orders VALUES ('afo-fixture','QUEUED',NULL)")
    q = {**request("track"), "argument": "", "receipt": {"order_id": "afo-fixture"}}
    value = R.execute(q)
    assert value["state"] == "DISPATCHED" and "QUEUED" in value["answer"]
    with sqlite3.connect(p) as c:
        c.execute("UPDATE afo_work_orders SET state='READY_FOR_OFFLINE_REVIEW'")
    assert R.execute(q)["state"] == "COMPLETED"


def test_a_finished_repair_job_is_only_a_candidate_not_a_deployed_fix(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("FORGE_AFO_QUEUE_SCOPE", "line-local")
    from forge_factory.afo.queue import default_path
    p = default_path(); p.parent.mkdir()
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE afo_local_agent_jobs (job_id TEXT, record TEXT)")
        c.execute("INSERT INTO afo_local_agent_jobs VALUES (?,?)", ("job-fixture", json.dumps({"state": "SUCCEEDED"})))
    value = R.execute({**request("track"), "argument": "", "receipt": {"job_id": "job-fixture"}})
    assert value["state"] == "CANDIDATE_READY" and "does not prove" in value["answer"]


def test_keyless_http_access_retains_origin_validation_and_no_arbitrary_routes(tmp_path):
    broker = C.Broker(C.Store(tmp_path), "http://127.0.0.1:1")
    server, url = serve(C.handler(broker))
    try:
        assert http(url + "/requests")[0] == 200
        assert http(url + "/requests", request())[0] == 403  # control header, no key
        assert http(url + "/requests", request(), {**AUTH, "Origin": "https://attacker.example"})[0] == 403
        assert http(url + "/requests", {**request(), "shell": "whoami"}, AUTH)[0] == 400
        assert http(url + "/requests", request(), AUTH)[0] == 202
        assert http(url + "/requests", request(), AUTH)[0] == 202
        assert len(http(url + "/requests", headers=AUTH)[1]["requests"]) == 1
        assert http(url + "/shell", request(), AUTH)[0] == 404
    finally:
        server.shutdown()


def test_two_floor_hops_need_no_credentials_and_never_route_cloud_to_local(tmp_path, monkeypatch):
    broker = C.Broker(C.Store(tmp_path), "http://127.0.0.1:1")
    up, upstream = serve(C.handler(broker))
    monkeypatch.setenv("FORGE_OPERATOR_CHAT_URL", upstream)
    monkeypatch.delenv("FORGE_FLOOR_LINES", raising=False)
    middle, middle_url = serve(P.Handler)
    # Handler reads env per call, so use a stand-in line mapping only on this outer handler.
    class Outer(P.Handler):
        def do_GET(self):
            from urllib.parse import urlparse, parse_qs
            from forge_factory.lrtx.operator_chat_proxy import relay
            u = urlparse(self.path)
            return relay(self, u, parse_qs(u.query), [{"id": "local", "url": middle_url}, {"id": "cloud"}])
        def do_POST(self):
            return self.do_GET()
    outer, outer_url = serve(Outer)
    try:
        assert http(outer_url + "/operator-chat/requests?line=local", request(), AUTH)[0] == 202
        assert http(outer_url + "/operator-chat/requests?line=local", headers=AUTH)[1]["requests"][0]["id"] == request()["id"]
        assert http(outer_url + "/operator-chat/requests?line=local", request(), {**AUTH, "Origin": "http://attacker"})[0] == 403
        assert http(middle_url + "/operator-chat/requests?line=local", headers=AUTH)[0] == 200
        assert http(outer_url + "/operator-chat/requests?line=nope", headers=AUTH)[0] == 404
        # Local line never takes precedence over an explicitly selected unknown/cloud line.
        monkeypatch.delenv("FORGE_OPERATOR_CHAT_URL")
        assert http(outer_url + "/operator-chat/requests?line=cloud", request(), AUTH)[0] == 503
    finally:
        outer.shutdown(); middle.shutdown(); up.shutdown()


def test_user_content_is_rendered_as_text_instead_of_html():
    html = C.PAGE.read_text()
    assert "el.textContent=text" in html and "innerHTML" not in html
    assert 'id="connection"' not in html and 'id="key"' not in html
    assert "Authorization" not in html and "Bearer " not in html
    assert "setInterval(load,2000)" in html
    assert C.SKILL.is_file()
