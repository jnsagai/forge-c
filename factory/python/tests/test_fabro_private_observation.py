import asyncio
import importlib.util
import json
import os
import socket
import time
from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import httpx
import pytest

from forge_factory.afo.durable import Refused, digest
from forge_factory.common import REPO_ROOT
from forge_factory.fabro import private_observation as private
from forge_factory.fabro.client import FabroClient


GRAPH = b"digraph marker { start -> exit }\n"
TOKEN = "probe-token"


def streamed(value, *, status=200, headers=None):
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    return httpx.Response(status, stream=httpx.ByteStream(raw), headers=headers)


class Catalog:
    def __init__(self, work):
        self.work = str(work)
        self.labels = {"forge": "order", "afo_attempt": "attempt", "afo_agent": "job", "afo_nonce": "nonce"}
        self.rows = [self.row()]
        self.detail = self.row(state="running")
        self.graph = GRAPH
        self.calls = []
        self.event_pages = {}
        self.event_cursors = []

    def row(self, run_id="run-1", *, state="submitted", work=None):
        return {"id": run_id, "labels": self.labels.copy(), "source_directory": work or self.work,
                "lifecycle": {"status": {"kind": state}}}

    async def request(self, request):
        path = request.url.path
        self.calls.append((request.method, path))
        assert request.method == "GET" and request.headers["authorization"] == "Bearer " + TOKEN
        if path == "/api/v1/system/info":
            return streamed({"version": "0.362.0-nightly.0", "storage_engine": "sqlite", "storage_dir": self.work})
        if path == "/api/v1/runs":
            return streamed({"data": self.rows, "meta": {"total": len(self.rows), "has_more": False}})
        if path == "/api/v1/runs/run-1":
            return streamed(self.detail)
        if path == "/api/v1/runs/run-1/graph/source":
            return streamed(self.graph)
        if path == "/api/v1/runs/run-1/events":
            assert request.url.params["order"] == "asc" and request.url.params["limit"] == "100"
            cursor = int(request.url.params["since_seq"])
            self.event_cursors.append(cursor)
            return streamed(self.event_pages[cursor])
        pytest.fail(f"Unexpected request: {path}")


@pytest.fixture
def observer(tmp_path, monkeypatch):
    catalog = Catalog(tmp_path)
    instance = private.PrivateFabroInstance("http://127.0.0.1:7777", "0.362.0-nightly.0", 10, "boot", "100", 1, "net",
                                           "/example/fabro", "binary-sha", (1, 2), str(tmp_path), (1, 3), (1, 4), "55")
    expected = private.ExpectedRun("order", "attempt", "job", "nonce", str(tmp_path), sha256(GRAPH).hexdigest())
    checks = []

    def pinned(base_url, *, token, trust_env):
        assert base_url == instance.base_url and trust_env is False
        return FabroClient(base_url, token=token, trust_env=trust_env, transport=httpx.MockTransport(catalog.request))

    monkeypatch.setattr(private, "FabroClient", pinned)
    monkeypatch.setattr(private, "_revalidate", checks.append)
    return catalog, instance, expected, checks


def test_observation_uses_exact_immutable_identity_and_current_lifecycle(observer):
    catalog, instance, expected, checks = observer
    result = private.observe_run(instance, expected, token=TOKEN, returned_id="run-1")
    assert result.instance == instance and result.run_id == "run-1" and result.native_state == "running"
    assert result.graph_sha256 == expected.graph_sha256 and dict(result.labels) == catalog.labels
    assert checks == [instance, instance]


def terminal_fixture(catalog):
    catalog.detail["lifecycle"]["status"] = {"kind": "succeeded", "reason": "completed"}
    catalog.detail["usage"] = {"tokens": {key: 0 for key in ("input", "output", "reasoning", "cache_read", "cache_write")}}
    events = [
        {"seq": sequence, "run_id": "run-1", "event": "stage.completed", "node_id": node,
         "stage_id": f"{node}@1", "properties": {"status": "succeeded"}}
        for sequence, node in enumerate(("start", "intake", "exit"), 1)
    ]
    events[1]["properties"]["context_updates"] = {private.PRIVATE_INTAKE_COMMITMENT: "a" * 64}
    events.append({"seq": 4, "run_id": "run-1", "event": "run.completed",
                   "properties": {"status": "succeeded", "reason": "completed"}})
    catalog.event_pages = {1: {"data": events[:2], "meta": {"has_more": True}},
                           3: {"data": events[2:], "meta": {"has_more": False}},
                           5: {"data": [], "meta": {"has_more": False}}}
    return events


def test_terminal_evidence_requires_the_exact_native_intake_commitment(observer):
    catalog, instance, expected, _ = observer
    events = terminal_fixture(catalog)
    legacy = private.observe_run(instance, expected, token=TOKEN, returned_id="run-1")
    assert legacy.native_state == "succeeded" and legacy.terminal is None and not catalog.event_cursors
    found = private.observe_run(instance, expected, token=TOKEN, returned_id="run-1", terminal_evidence=True)
    assert found.terminal == private.NativeTerminal(
        "completed", private.IntakeCompletion(2, digest(events[1]), "a" * 64), 4, digest(events[3]),
    )
    assert catalog.event_cursors == [1, 3, 5]


def test_scoped_authority_is_rechecked_before_the_first_fabro_request(observer):
    catalog, instance, expected, _ = observer

    def deny():
        raise Refused("FIXTURE_WINDOW_CLOSED")

    with pytest.raises(Refused, match="FIXTURE_WINDOW_CLOSED"):
        private.observe_run(instance, expected, token=TOKEN, returned_id="run-1", terminal_evidence=True, authorize_read=deny)
    assert not catalog.calls


def script_fixture(catalog):
    events = [{"seq": index, "run_id": "run-1", "event": kind,
               "properties": {"resume": False} if kind == "run.start_requested" else {}}
              for index, kind in enumerate(private.SCRIPT_STARTUP, 1)]
    events.extend([{"seq": 8, "run_id": "run-1", "event": "stage.started", "node_id": "marker", "stage_id": "marker@1",
                    "properties": {"attempt": 1, "graph_visit": 1, "max_attempts": 1}},
                   {"seq": 9, "run_id": "run-1", "event": "command.started", "node_id": "marker", "stage_id": "marker@1",
                    "properties": {"script": "fixture command"}}])
    catalog.event_pages = {1: {"data": events[:5], "meta": {"has_more": True}},
                           6: {"data": events[5:], "meta": {"has_more": False}},
                           10: {"data": [], "meta": {"has_more": False}}}
    return events


def active_stage(observer, **overrides):
    _, instance, expected, _ = observer
    return private.observe_active_script_stage(instance, expected, **({"token": TOKEN, "returned_id": "run-1",
                                                                      "node": "marker", "stage": "marker@1"} | overrides))


def test_active_stage_uses_original_inventory_and_two_full_prefixes(observer):
    catalog, instance, expected, checks = observer
    events = script_fixture(catalog)
    callbacks = []

    def authorize():
        callbacks.append(len(catalog.calls))

    result = active_stage(observer, authorize_read=authorize)
    assert isinstance(result, private.ObservedScriptStage)
    assert result.run.instance == instance and result.run.native_state == "running" and result.run.terminal is None
    assert result.run.graph_sha256 == expected.graph_sha256 and dict(result.run.labels) == catalog.labels
    assert result.projection == private.project_current_script_stage(events, run_id="run-1", node="marker", stage="marker@1")
    assert result.projection["stage_event_sha256"] == digest(events[-2])
    assert result.projection["command_event_sha256"] == digest(events[-1])
    assert catalog.event_cursors == [1, 6, 10, 1, 6, 10]
    paths = [path for _, path in catalog.calls]
    assert paths == (["/api/v1/system/info", "/api/v1/runs", "/api/v1/runs", "/api/v1/runs/run-1",
                      "/api/v1/runs/run-1/graph/source"] + ["/api/v1/runs/run-1/events"] * 6 + ["/api/v1/runs/run-1"])
    assert checks == [instance, instance] and callbacks == [0, len(paths)]


@pytest.mark.parametrize("problem,reason", [("empty", "ACTIVE_STAGE_UNPROVEN"), ("extra", "ACTIVE_STAGE_UNPROVEN"),
                                            ("duplicate_match", "ACTIVE_STAGE_UNPROVEN"), ("unrelated", "ACTIVE_STAGE_UNPROVEN"),
                                            ("contradiction", "RUN_MISMATCH"), ("bad_labels", "LABELS_INVALID"),
                                            ("terminal", "ACTIVE_STAGE_UNPROVEN"), ("bad_state", "RUN_STATE_INVALID"),
                                            ("wrong_stage", "ACTIVE_STAGE_UNPROVEN"), ("wrong_version", "ACTIVE_STAGE_UNPROVEN"),
                                            ("unsafe_id", "ACTIVE_STAGE_UNPROVEN"), ("missing_id", "ACTIVE_STAGE_UNPROVEN")])
def test_active_stage_scope_inventory_and_state_refusals(observer, problem, reason):
    catalog, instance, expected, _ = observer
    script_fixture(catalog)
    changes = {}
    if problem == "empty":
        catalog.rows = []
    elif problem in ("extra", "duplicate_match"):
        extra = catalog.row("other")
        if problem == "extra":
            extra["labels"] = {"forge": "other"}
        catalog.rows.append(extra)
    elif problem in ("unrelated", "contradiction"):
        extra = catalog.row("other" if problem == "unrelated" else "run-1")
        extra["labels"] = {"forge": "other"}
        catalog.rows = [extra]
    elif problem == "bad_labels":
        catalog.rows[0]["labels"] = None
    elif problem in ("terminal", "bad_state"):
        catalog.detail["lifecycle"]["status"]["kind"] = "succeeded" if problem == "terminal" else "invalid"
    elif problem == "wrong_stage":
        changes.update(node="other", stage="other@1")
    elif problem == "wrong_version":
        instance = replace(instance, version="untested")
    elif problem == "unsafe_id":
        changes["returned_id"] = "../other"
    else:
        changes["returned_id"] = None
    with pytest.raises(Refused, match=reason):
        active_stage((catalog, instance, expected, []), **changes)
    if problem in ("wrong_version", "unsafe_id", "missing_id"):
        assert not catalog.calls


@pytest.mark.parametrize("problem,reason", [("changed_prefix", "ACTIVE_STAGE_UNPROVEN"), ("contradictory_end", "EVENT_STREAM_UNPROVEN"),
                                            ("gap", "EVENT_STREAM_UNPROVEN"), ("final_terminal", "ACTIVE_STAGE_UNPROVEN"),
                                            ("final_bad_state", "RUN_STATE_INVALID"), ("final_identity", "RUN_MISMATCH")])
def test_active_stage_revalidates_both_prefixes_and_final_detail(observer, monkeypatch, problem, reason):
    catalog, _, _, _ = observer
    events = script_fixture(catalog)
    original = catalog.request

    async def changed(request):
        path = request.url.path
        if path.endswith("/events") and len(catalog.event_cursors) >= 3:
            if problem == "changed_prefix":
                # The exact stage and command fields remain unchanged.
                events[0]["properties"]["ignored"] = "changed earlier event"
            elif problem == "contradictory_end":
                catalog.event_pages[10] = {"data": [], "meta": {"has_more": True}}
            elif problem == "gap":
                events[1]["seq"] = 42
        elif path == "/api/v1/runs/run-1" and len(catalog.event_cursors) >= 6:
            if problem == "final_terminal":
                catalog.detail["lifecycle"]["status"]["kind"] = "succeeded"
            elif problem == "final_bad_state":
                catalog.detail["lifecycle"]["status"]["kind"] = "invalid"
            elif problem == "final_identity":
                catalog.detail["source_directory"] = "/foreign"
        return await original(request)

    monkeypatch.setattr(catalog, "request", changed)
    with pytest.raises(Refused, match=reason):
        active_stage(observer)


@pytest.mark.parametrize("when", ["first", "last"])
@pytest.mark.parametrize("failure", ["return", "refused", "exception"])
def test_active_authority_refusal_at_both_boundaries(observer, when, failure):
    catalog, _, _, _ = observer
    script_fixture(catalog)
    calls = []

    def authorize():
        calls.append(len(catalog.calls))
        if len(calls) != (1 if when == "first" else 2):
            return None
        if failure == "return":
            return False
        if failure == "refused":
            raise Refused("FIXTURE_DENIAL", "fixture-private-detail")
        raise RuntimeError("fixture-private-detail")

    with pytest.raises(Refused, match="ACTIVE_STAGE_AUTHORITY_UNPROVEN") as exc:
        active_stage(observer, authorize_read=authorize)
    assert exc.value.detail == "" and exc.value.__suppress_context__
    assert len(calls) == (1 if when == "first" else 2)
    if when == "first":
        assert not catalog.calls
    else:
        assert catalog.event_cursors == [1, 6, 10, 1, 6, 10]


def test_noncallable_active_authority_refused_before_http(observer):
    catalog, _, _, _ = observer
    script_fixture(catalog)
    with pytest.raises(Refused, match="ACTIVE_STAGE_AUTHORITY_UNPROVEN"):
        active_stage(observer, authorize_read=False)
    assert not catalog.calls


def test_active_stage_uses_original_freshness_and_shared_deadline(observer, monkeypatch):
    catalog, _, _, _ = observer
    script_fixture(catalog)
    real_clock = time.clock_gettime
    boot = real_clock(time.CLOCK_BOOTTIME)

    def clock(clock_id):
        if clock_id == time.CLOCK_BOOTTIME:
            return boot + (6.1 if len(catalog.event_cursors) >= 3 else 0)
        return real_clock(clock_id)

    with monkeypatch.context() as patch:
        patch.setattr(time, "clock_gettime", clock)
        with pytest.raises(Refused, match="OBSERVATION_TIMEOUT"):
            active_stage(observer)
    assert catalog.event_cursors == [1, 6, 10]
    script_fixture(catalog)
    catalog.event_cursors.clear()

    def callback():
        if len(catalog.event_cursors) == 6:
            final_clock = time.monotonic()
            monkeypatch.setattr(time, "monotonic", lambda: final_clock + 1.1)

    with pytest.raises(Refused, match="INVENTORY_STALE"):
        active_stage(observer, authorize_read=callback)


def test_active_stage_final_kernel_revalidation_is_required(observer, monkeypatch):
    catalog, _, _, checks = observer
    script_fixture(catalog)

    def revalidate(instance):
        checks.append(instance)
        if len(checks) == 2:
            raise Refused("PRIVATE_FABRO_INSTANCE_CHANGED")

    monkeypatch.setattr(private, "_revalidate", revalidate)
    with pytest.raises(Refused, match="INSTANCE_CHANGED"):
        active_stage(observer)
    assert len(checks) == 2 and catalog.event_cursors == [1, 6, 10, 1, 6, 10]


@pytest.mark.parametrize("problem", ["commitment_missing", "extra_work_node", "duplicate_intake"])
def test_complete_native_stream_with_unproven_intake(observer, problem):
    catalog, instance, expected, _ = observer
    events = terminal_fixture(catalog)
    if problem == "commitment_missing":
        events[1]["properties"].pop("context_updates")
    elif problem == "extra_work_node":
        events[2]["node_id"] = "foreign"
    else:
        events[2].update(node_id="intake", stage_id="intake@2")
    found = private.observe_run(instance, expected, token=TOKEN, returned_id="run-1", terminal_evidence=True)
    assert found.terminal == private.NativeTerminal("completed", None, 4, digest(events[3]))
    assert catalog.event_cursors == [1, 3, 5]


@pytest.mark.parametrize("problem", ["missing", "reason", "state", "not_last", "wrong_visit_after_terminal"])
def test_succeeded_detail_with_unproven_terminal_event_holds(observer, problem):
    catalog, instance, expected, _ = observer
    events = terminal_fixture(catalog)
    if problem == "missing":
        events[3]["event"] = "checkpoint.completed"
    elif problem == "reason":
        events[3]["properties"]["reason"] = "partial_success"
    elif problem == "state":
        events[3]["properties"]["status"] = "failed"
    else:
        catalog.event_pages[3]["data"] = [{**events[3], "seq": 3}, {**events[2], "seq": 4}]
        if problem == "wrong_visit_after_terminal":
            catalog.event_pages[3]["data"][1]["node_id"] = "foreign"
    with pytest.raises(Refused, match="TERMINAL_EVENT_UNPROVEN"):
        private.observe_run(instance, expected, token=TOKEN, returned_id="run-1", terminal_evidence=True)


@pytest.mark.parametrize("problem", ["foreign_run", "cursor_repeat", "cursor_gap", "malformed_meta", "contradictory_end", "empty_start",
                                     "oversized", "too_many_pages"])
def test_unverified_native_event_transport_refuses_terminal_evidence(observer, monkeypatch, problem):
    catalog, instance, expected, _ = observer
    events = terminal_fixture(catalog)
    if problem == "foreign_run":
        events[0]["run_id"] = "peer-run"
    elif problem == "cursor_repeat":
        events[2]["seq"] = 2
    elif problem == "cursor_gap":
        events[2]["seq"] = 4
    elif problem == "malformed_meta":
        catalog.event_pages[1]["meta"]["has_more"] = 1
    elif problem == "contradictory_end":
        catalog.event_pages[1]["meta"]["has_more"] = False
    elif problem == "empty_start":
        catalog.event_pages[1] = {"data": [], "meta": {"has_more": False}}
    elif problem == "oversized":
        catalog.event_pages[1] = b" " * (private.EVENT_PAGE_BYTES + 1)
    else:
        monkeypatch.setattr(private, "EVENT_PAGES", 1)
    with pytest.raises(Refused, match="(EVENT_STREAM_UNPROVEN|HTTP_OBSERVATION_UNAVAILABLE)"):
        private.observe_run(instance, expected, token=TOKEN, returned_id="run-1", terminal_evidence=True)


@pytest.mark.parametrize("state, reason", [("failed", "cancelled"), ("failed", "workflow_error"),
                                            ("succeeded", "partial_success"), ("running", None), ("dead", None)])
def test_terminal_reason_and_live_hold_do_not_read_intake_events(observer, state, reason):
    catalog, instance, expected, _ = observer
    terminal_fixture(catalog)
    catalog.detail["lifecycle"]["status"] = {"kind": state, "reason": reason}
    found = private.observe_run(instance, expected, token=TOKEN, returned_id="run-1", terminal_evidence=True)
    assert found.native_state == state
    assert found.terminal == (private.NativeTerminal(reason) if reason else None)
    assert not catalog.event_cursors


@pytest.mark.parametrize("problem, reason", [("reason", "TERMINAL_REASON_UNPROVEN"), ("tokens", "NO_INFERENCE_UNPROVEN"),
                                             ("run", "TERMINAL_SCOPE_UNSUPPORTED"), ("version", "TERMINAL_SCOPE_UNSUPPORTED")])
def test_terminal_scope_refuses_missing_or_unsupported_proof(observer, problem, reason):
    catalog, instance, expected, _ = observer
    terminal_fixture(catalog)
    run_id = "run-1"
    if problem == "reason":
        catalog.detail["lifecycle"]["status"]["reason"] = "unknown"
    elif problem == "tokens":
        catalog.detail["usage"]["tokens"]["input"] = 1
    elif problem == "run":
        run_id = None
    else:
        instance = replace(instance, version="untested")
    with pytest.raises(Refused, match=reason):
        private.observe_run(instance, expected, token=TOKEN, returned_id=run_id, terminal_evidence=True)
    assert not catalog.event_cursors


def test_complete_fresh_inventory_without_candidate_keeps_returned_id_uncertain(observer):
    catalog, instance, expected, checks = observer
    catalog.rows = []
    assert private.observe_run(instance, expected, token=TOKEN, returned_id="missing") is None
    assert checks == [instance, instance]
    assert len(catalog.calls) == 3


@pytest.mark.parametrize("problem, reason", [
    ("missing_label_map", "LABELS_INVALID"), ("malformed_label_map", "LABELS_INVALID"),
    ("foreign_source", "RUN_MISMATCH"), ("foreign_detail", "RUN_MISMATCH"),
    ("graph", "GRAPH_MISMATCH"), ("returned_id", "RUN_MISMATCH"),
    ("known_foreign_returned_id", "RUN_MISMATCH"), ("duplicate", "RUN_AMBIGUOUS"),
    ("state", "RUN_STATE_INVALID"), ("run_path", "RUN_MISMATCH"),
    ("unsafe_returned_id", "EXPECTATION_INVALID"), ("empty_credential", "CREDENTIAL_REQUIRED"),
])
def test_invalid_observations_are_never_adoptable(observer, problem, reason):
    catalog, instance, expected, _ = observer
    returned_id, token = "run-1", TOKEN
    if problem == "missing_label_map":
        unrelated = catalog.row("unrelated")
        unrelated.pop("labels")
        catalog.rows.append(unrelated)
    elif problem == "malformed_label_map":
        unrelated = catalog.row("unrelated")
        unrelated["labels"] = {"unrelated": True}
        catalog.rows.append(unrelated)
    elif problem == "foreign_source":
        catalog.rows[0]["source_directory"] = "/foreign"
    elif problem == "foreign_detail":
        catalog.detail["labels"]["afo_agent"] = "foreign"
    elif problem == "graph":
        catalog.graph = GRAPH + b"changed"
    elif problem == "returned_id":
        returned_id = "run-2"
    elif problem == "known_foreign_returned_id":
        other = catalog.row("foreign")
        other["labels"] = {"forge": "foreign"}
        catalog.rows = [other]
        returned_id = "foreign"
    elif problem == "duplicate":
        catalog.rows.append(catalog.row("run-2"))
    elif problem == "state":
        catalog.detail["lifecycle"]["status"]["kind"] = "invalid"
    elif problem == "run_path":
        catalog.rows[0]["id"] = "../foreign"
        returned_id = None
    elif problem == "unsafe_returned_id":
        returned_id = "../foreign"
    else:
        token = ""
    with pytest.raises(Refused, match=reason):
        private.observe_run(instance, expected, token=token, returned_id=returned_id)
    if problem in ("unsafe_returned_id", "empty_credential"):
        assert catalog.calls == []


@pytest.mark.parametrize("problem", ["credentials", "incomplete", "oversized", "compressed", "malformed_json",
                                     "duplicate_inventory_field", "overflow_inventory_number"])
def test_http_errors_and_unbounded_or_ambiguous_responses_refuse(observer, monkeypatch, problem):
    catalog, instance, expected, _ = observer
    original = catalog.request

    async def refused(request):
        route = request.url.path
        if problem == "credentials":
            return streamed({"ignored": TOKEN}, status=401)
        if problem == "incomplete" and route == "/api/v1/runs":
            return streamed({"data": [], "meta": {"has_more": True}})
        if problem == "oversized" and route.endswith("/graph/source"):
            return streamed(b"x" * (private.GRAPH_BYTES + 1))
        if problem == "compressed" and route.endswith("/graph/source"):
            return streamed(GRAPH, headers={"Content-Encoding": "gzip"})
        if problem == "malformed_json" and route == "/api/v1/runs/run-1":
            return streamed(f'{{"{TOKEN}":1,"{TOKEN}":2}}'.encode())
        if route == "/api/v1/runs" and problem in ("duplicate_inventory_field", "overflow_inventory_number"):
            fields = b'{"hidden":false,"hidden":"unrelated"}' if problem == "duplicate_inventory_field" else b'{"hidden":1e9999}'
            return streamed(b'{"data":[{"id":"foreign","labels":' + fields
                            + b',"lifecycle":{"status":{"kind":"submitted"}}}],"meta":{"has_more":false}}')
        return await original(request)

    monkeypatch.setattr(catalog, "request", refused)
    reason = "RESPONSE_INVALID" if problem == "malformed_json" else "HTTP_OBSERVATION_UNAVAILABLE"
    with pytest.raises(Refused, match=reason) as exc:
        private.observe_run(instance, expected, token=TOKEN)
    assert TOKEN not in str(exc.value)


def test_invalid_expected_workspace_is_refused_before_network_reads(observer, tmp_path):
    catalog, instance, expected, _ = observer
    alias = tmp_path / "workspace-link"
    alias.symlink_to(tmp_path, target_is_directory=True)
    for path in (str(alias), str(tmp_path / "bad\0path")):
        with pytest.raises(Refused, match="EXPECTATION_INVALID"):
            private.observe_run(instance, replace(expected, workspace=path), token=TOKEN)
    assert catalog.calls == []


@pytest.mark.parametrize("has_candidate", [False, True])
def test_freshness_is_rechecked_after_final_instance_validation(observer, monkeypatch, has_candidate):
    catalog, instance, expected, checks = observer
    if not has_candidate:
        catalog.rows = []
    clock = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: clock + (1.1 if len(checks) == 2 else 0))
    with pytest.raises(Refused, match="INVENTORY_STALE"):
        private.observe_run(instance, expected, token=TOKEN)


def test_observation_deadline_counts_time_spent_revalidating_the_runtime(observer, monkeypatch):
    catalog, instance, expected, checks = observer
    system_clock = time.clock_gettime
    boot = system_clock(time.CLOCK_BOOTTIME)

    def clock(clock_id):
        if clock_id == time.CLOCK_BOOTTIME:
            if len(checks) == 2:
                return boot + 6.1
            return boot + (5.5 if catalog.calls else 0)
        return system_clock(clock_id)

    monkeypatch.setattr(time, "clock_gettime", clock)
    with pytest.raises(Refused, match="OBSERVATION_TIMEOUT"):
        private.observe_run(instance, expected, token=TOKEN)


def test_final_namespace_read_cannot_hide_expired_freshness(observer, monkeypatch):
    catalog, instance, expected, checks = observer
    catalog.rows = []
    clock = time.monotonic()
    real_readlink = os.readlink
    delayed = False

    def readlink(path, *args, **kwargs):
        nonlocal delayed
        if path == "/proc/self/ns/net" and len(checks) == 2:
            delayed = True
        return real_readlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "readlink", readlink)
    monkeypatch.setattr(time, "monotonic", lambda: clock + (1.1 if delayed else 0))
    with pytest.raises(Refused, match="INVENTORY_STALE"):
        private.observe_run(instance, expected, token=TOKEN)


def test_slow_stream_has_a_cancellable_total_deadline():
    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(10):
                await asyncio.sleep(.03)
                yield b"part"

    with FabroClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Slow()))) as api:
        with pytest.raises(private.FabroUnavailable, match="BOUNDED_GET_TIMEOUT"):
            api.bounded_get("/api/v1/runs/run-1/graph/source", timeout_s=.08, max_bytes=1024)


@pytest.fixture
def lab():
    selected = os.environ.get("FORGE_PRIVATE_FABRO_BINARY")
    if not selected:
        pytest.skip("Set FORGE_PRIVATE_FABRO_BINARY for the disposable authenticated Fabro tests")
    spec = importlib.util.spec_from_file_location("fabro_identity_fixture", REPO_ROOT / "evidence/egm-hierarchical-mape-k"
                                                 / "r3-het/probe-private-fabro-identity.py")
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    return probe, Path(selected).resolve(strict=True)


def test_live_private_observer_pins_process_listener_database_and_graph(tmp_path, lab):
    probe, binary = lab
    with ExitStack() as stack:
        provider = stack.enter_context(socket.socket())
        provider.bind(("127.0.0.1", 0))
        provider.listen()
        one = stack.enter_context(probe.instance(binary, tmp_path / "one", provider.getsockname()[1]))
        two = stack.enter_context(probe.instance(binary, tmp_path / "two", provider.getsockname()[1]))
        seeded = []
        for item, name in ((one, "work-a"), (two, "work-b")):
            process, base, token, storage, _, info = item
            storage.chmod(0o700)
            with httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, trust_env=False) as api:
                _, run_id = probe.marker(api, tmp_path / name)
            capture = private.capture_instance(process, base, storage, binary, info["version"])
            seeded.append((capture, run_id, token))

        instance, run_id, token = seeded[0]
        peer, peer_run, wrong_token = seeded[1]
        labels = probe.LABELS
        expected = private.ExpectedRun(labels["forge"], labels["afo_attempt"], labels["afo_agent"], labels["afo_nonce"],
                                      str(tmp_path / "work-a"), sha256(probe.GRAPH.encode()).hexdigest())
        observed = private.observe_run(instance, expected, token=token, returned_id=run_id)
        assert observed.run_id == run_id and observed.native_state == "submitted"
        assert instance.sqlite_id != peer.sqlite_id and instance.listener_inode != peer.listener_inode

        with pytest.raises(Refused, match="RUN_MISMATCH"):
            private.observe_run(peer, expected, token=wrong_token, returned_id=peer_run)
        with pytest.raises(Refused, match="HTTP_OBSERVATION_UNAVAILABLE"):
            private.observe_run(instance, expected, token=wrong_token)
        with pytest.raises(Refused, match="RUNTIME_CUSTODY_CHANGED"):
            private.observe_run(replace(instance, base_url=peer.base_url), expected, token=wrong_token)
        with pytest.raises(Refused, match="INSTANCE_CHANGED"):
            private.observe_run(replace(instance, sqlite_id=peer.sqlite_id), expected, token=token)
        with pytest.raises(Refused, match="EXECUTABLE_CHANGED"):
            private.capture_instance(one[0], one[1], one[3], Path("/usr/bin/true").resolve(), one[5]["version"])

        db_dir = one[3] / "db"
        moved = one[3] / "real-db"
        db_dir.rename(moved)
        db_dir.symlink_to(moved, target_is_directory=True)
        try:
            with pytest.raises(Refused, match="RUNTIME_UNAVAILABLE"):
                private.observe_run(instance, expected, token=token)
        finally:
            db_dir.unlink()
            moved.rename(db_dir)
        assert [row["id"] for row in one[4].run_inventory().rows] == [run_id]
        assert [row["id"] for row in two[4].run_inventory().rows] == [peer_run]


def test_live_replacement_on_original_port_cannot_prove_the_old_instance(tmp_path, lab, monkeypatch):
    probe, binary = lab
    with probe.instance(binary, tmp_path / "before", 1) as first:
        first[3].chmod(0o700)
        original = private.capture_instance(first[0], first[1], first[3], binary, first[5]["version"])
    port = int(original.base_url.rsplit(":", 1)[1])
    monkeypatch.setattr(probe, "unused_port", lambda: port)
    with probe.instance(binary, tmp_path / "replacement", 1) as replacement:
        assert replacement[1] == original.base_url
        expected = private.ExpectedRun("order", "attempt", "job", "nonce", str(tmp_path), sha256(GRAPH).hexdigest())
        with pytest.raises(Refused, match="PROCESS_UNAVAILABLE|INSTANCE_CHANGED|RUNTIME_CUSTODY_CHANGED"):
            private.observe_run(original, expected, token=replacement[2])
        assert replacement[4].run_inventory().rows == ()
