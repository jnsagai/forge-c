"""EXP-001 driver review B1-B4 (2026-12-20): the launcher refuses every stage the driver gate refuses (B1), a real
stage cannot inject the authority, post or measure hooks and must run the pre-send guards (B2), the driver's
first action is `_checkout(REPO_ROOT, R_code)` (B3), and the pre-send guards are wired into `send` (B4)."""
from __future__ import annotations

import json

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, immutable_json
from test_exp001_replay_rebuild import rp  # noqa: F401 - the Rp harness fixture

# --- B1 -------------------------------------------------------------------------------------------------------


def test_b1_disabled_stages_are_refused_before_anything_starts(tmp_path, monkeypatch):
    import test_exp001_replay_launcher as TL
    from forge_factory.afo import exp001_replay_launcher as L

    assert X.ENABLED_STAGES == frozenset(X.MODEL_STAGES)
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset())
    for stage in (*X.MODEL_STAGES, "dry-run", "chain"):
        _, root = TL.private_root(tmp_path / stage)
        fake = TL.Fake(root)
        with pytest.raises(Refused) as exc:
            L.launch(root, root.parent / "code", stage, TL.cpu_profile(root), prim=fake.prim(), python="/py",
                     **TL.prepared(root))
        assert (exc.value.code, exc.value.detail) == ("EXP001_STAGE_NOT_ENABLED", stage)
        assert fake.steps == [] and not (root / "run/code.json").exists()


# --- B2 -------------------------------------------------------------------------------------------------------


def _ctx(tmp_path, **kw):
    return X.SendContext(root=tmp_path, workers=None, client=None, manifest_sha256="0" * 64, lifetime=1,
                         current_instance=lambda: {}, **kw)


def test_b2_a_real_stage_cannot_inject_hooks_and_needs_the_guard(tmp_path, monkeypatch):
    _ctx(tmp_path, authority=lambda: None, post=object(), measure=object())  # tests and the dry run may
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    guard = X.PreSendGuard(root=tmp_path, pids=lambda: [], cgroup=tmp_path, monitor=lambda: ({}, {}))
    for hook in ("authority", "post", "measure"):
        with pytest.raises(Refused) as exc:
            _ctx(tmp_path, guard=guard, **{hook: object()})
        assert exc.value.code == "REPLAY_INJECTION_REFUSED"
    with pytest.raises(Refused) as exc:
        _ctx(tmp_path)
    assert exc.value.code == "REPLAY_GUARD_REQUIRED"
    assert _ctx(tmp_path, guard=guard).authority is None


def test_b2_the_stage_flag_is_set_while_a_model_stage_runs_and_cleared_after(tmp_path, monkeypatch):
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset())
    root = tmp_path / "m0"
    immutable_json(root / "run/code.json", {"commit": "b" * 40})
    seen = []
    with pytest.raises(SystemExit, match="EXP001_STAGE_NOT_ENABLED:m0"):
        X.main(["m0", "--root", str(root)], checkout=lambda source, commit: seen.append(X._STAGE_ACTIVE))
    assert seen == [True] and X._STAGE_ACTIVE is False


# --- B3 -------------------------------------------------------------------------------------------------------


def test_b3_the_checkout_runs_first_and_refuses_before_the_gate(tmp_path):
    from forge_factory.afo import private_prepared_launch as ppl

    root = tmp_path / "r"
    root.mkdir()
    with pytest.raises(SystemExit) as exc:  # no R_code record from the launcher
        X.main(["stage-a", "--root", str(root)])
    assert str(exc.value).startswith("PRODUCTION_READ_REFUSED") and "NOT_ENABLED" not in str(exc.value)
    immutable_json(root / "run/code.json", {"commit": "not-a-commit"})
    with pytest.raises(SystemExit, match="REPLAY_CODE_RECORD_INVALID:stage-a"):
        X.main(["stage-a", "--root", str(root)])
    other = tmp_path / "s"
    immutable_json(other / "run/code.json", {"commit": "c" * 40})
    calls = []
    with pytest.raises(SystemExit) as exc:  # the real `_checkout`: this test process is not a driver
        X.main(["stage-a", "--root", str(other)], checkout=lambda source, commit: calls.append(
            (source, commit)) or ppl._checkout(source, commit))
    assert calls == [(ppl.REPO_ROOT, "c" * 40)]
    assert str(exc.value) == "PRIVATE_PREPARED_INPUT_CHANGED:stage-a"


def test_b3_the_launcher_records_r_code_for_the_driver(tmp_path):
    import subprocess

    import test_exp001_replay_launcher as TL

    _, root = TL.private_root(tmp_path)
    assert TL.launch(root, TL.Fake(root))["state"] == "COMPLETE"
    head = subprocess.run(["git", "-C", str(root.parent / "code"), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    assert json.loads((root / "run/code.json").read_bytes()) == {"commit": head}
    assert (root / "run/code.json").stat().st_mode & 0o777 == 0o400


@pytest.fixture
def stage_a_enabled(monkeypatch):
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset({"stage-a"}))


test_b3_the_launcher_records_r_code_for_the_driver = pytest.mark.usefixtures("stage_a_enabled")(
    test_b3_the_launcher_records_r_code_for_the_driver)


# --- B4 -------------------------------------------------------------------------------------------------------


class Services:
    def __init__(self, states=("inactive", "inactive")):
        self.states = states

    def __call__(self, argv, **kw):
        return type("R", (), {"stdout": "\n".join(self.states) + "\n", "returncode": 3})()


def guard_fixture(tmp_path, *, cpus="4-23", fds=None, services=("inactive", "inactive"), full60="0.00",
                  mem_kib=100 * 1024 * 1024, monitor=None):
    from test_exp001_replay_isolation import fake_proc

    proc = fake_proc(tmp_path / "proc-tree", {10: "4-23", 11: cpus}, {10: [11]}, fds)
    (proc / "pressure").mkdir()
    (proc / "pressure/memory").write_text(f"some avg10=0.00 avg60=0.00 avg300=0.00 total=1\n"
                                          f"full avg10=0.00 avg60={full60} avg300=0.00 total=1\n")
    (proc / "meminfo").write_text(f"MemTotal:       131072000 kB\nMemAvailable:   {mem_kib} kB\n")
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    (cgroup / "memory.events").write_text("low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\n")
    root = tmp_path / "root"
    return X.PreSendGuard(root=root, pids=lambda: [10], cgroup=cgroup, proc=proc, run=Services(services),
                          monitor=monitor)


def test_b4_start_guards_refuse(tmp_path):
    guard = guard_fixture(tmp_path / "ok")
    guard.pre_start()
    guard.start()
    for kw, reason in (({"services": ("active", "inactive")}, "GUARD_SERVICE_ACTIVE"),
                       ({"mem_kib": 90 * 1024 * 1024}, "MEMORY_AVAILABLE_LOW")):
        with pytest.raises(Refused) as exc:
            guard_fixture(tmp_path / reason, **kw).pre_start()
        assert (exc.value.code, exc.value.detail) == ("START_GUARD_REFUSED", reason)


def test_b4_confinement_violation_retires_then_stops_across_lifetimes(tmp_path):
    for case, kw, code in (("cpu", {"cpus": "0-23"}, "CPU_CONFINEMENT_VIOLATED"),
                           ("gpu", {"fds": {11: ["/dev/nvidia0"]}}, "GPU_DEVICE_OPEN")):
        guard = guard_fixture(tmp_path / case, **kw)
        with pytest.raises(X.RetireLifetime) as first:
            guard.check()
        assert first.value.code == code and guard.violations() == 1
        relaunched = X.PreSendGuard(root=guard.root, pids=guard.pids, cgroup=guard.cgroup, proc=guard.proc,
                                    run=guard.run)  # a new lifetime: the count comes from the records
        with pytest.raises(X.StageStop) as second:
            relaunched.check()
        assert second.value.code == code and relaunched.violations() == 2
        assert json.loads((guard.root / "monitor/violation-1.json").read_bytes())["code"] == code


def test_b4_pause_reasons(tmp_path):
    guard = guard_fixture(tmp_path / "a")
    guard.start()
    assert guard.check() == []
    (guard.cgroup / "memory.events").write_text("low 0\nhigh 3\nmax 1\noom 0\noom_kill 0\n")
    assert guard.check() == ["MEMORY_HIGH_EVENTS", "MEMORY_MAX_EVENTS"]
    assert guard.check() == []  # compared with the previous check
    assert guard_fixture(tmp_path / "b", full60="5.01").check() == ["MEMORY_PRESSURE"]
    assert guard_fixture(tmp_path / "c", services=("inactive", "active")).check() == ["GUARD_SERVICE_ACTIVE"]
    slow = guard_fixture(tmp_path / "d", monitor=lambda: ({("swe3-author", "propose-uspec"): 100.0},
                                                         {("swe3-author", "propose-uspec"): [120.0] * 10}))
    assert slow.check() == ["PRODUCTION_SLOWER:swe3-author|propose-uspec"]
    assert len(list((guard.root / "monitor").glob("pause-*.json"))) == 1


def test_b4_send_runs_the_guard_first(tmp_path):
    import asyncio

    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    body = json.dumps(X.synthetic_capture()["request"]).encode()
    authority = []

    def send(guard, root, n=1):
        workers = X.FakeWorkers(dict(REFERENCE_MODELS))

        async def post(client, route, body_, deadline):
            return 200, {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}

        ctx = X.SendContext(root=root, workers=workers, client=None, manifest_sha256="0" * 64, lifetime=1,
                            current_instance=lambda: {"i": 1}, measure=X.fake_measure(),
                            authority=lambda: authority.append(n), post=post, guard=guard)
        return asyncio.run(X.send(ctx, item="i", arm="control", role="author", body=body, cap=X.C_A_MIN, n=n,
                                  retry_of=None))

    paused = guard_fixture(tmp_path / "p", services=("active", "inactive"))
    assert send(paused, tmp_path / "p/root") == {"state": "PAUSED", "reasons": ["GUARD_SERVICE_ACTIVE"]}
    assert authority == [] and not (tmp_path / "p/root/ledger").exists()
    bad = guard_fixture(tmp_path / "v", cpus="0-3")
    with pytest.raises(X.RetireLifetime):
        send(bad, tmp_path / "v/root")
    assert authority == [] and not (tmp_path / "v/root/ledger").exists()
    good = guard_fixture(tmp_path / "g")
    assert send(good, tmp_path / "g/root")["state"] == "QUIESCENT" and authority == [1]


def test_send_refuses_a_final_measurement_of_another_body(tmp_path):
    """Review extra: `send` checks `measured["sha256"] == digest(transformed)` as `transform` does."""
    import asyncio

    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    body = json.dumps(X.synthetic_capture()["request"]).encode()
    posts = []

    def send(root, measure):
        async def post(client, route, body_, deadline):
            posts.append(body_)
            return 200, {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}

        ctx = X.SendContext(root=root, workers=X.FakeWorkers(dict(REFERENCE_MODELS)), client=None,
                            manifest_sha256="0" * 64, lifetime=1, current_instance=lambda: {"i": 1},
                            measure=measure, authority=lambda: None, post=post)
        return asyncio.run(X.send(ctx, item="i", arm="control", role="author", body=body, cap=X.C_A_MIN, n=1,
                                  retry_of=None))

    honest = X.fake_measure()
    calls = []

    async def stale(client, body_):
        calls.append(body_)
        out = await honest(client, body_)
        return {**out, "sha256": "0" * 64} if len(calls) == 2 else out

    # review N1: its own code; RECONSTRUCTION_FAILED stays the Author sealed-digest outcome
    assert send(tmp_path / "a", stale) == {"state": "REFUSED", "code": "NATIVE_MEASUREMENT_BODY_CHANGED"}
    assert posts == [] and not list((tmp_path / "a/ledger").rglob("*RESERVED*"))
    assert send(tmp_path / "b", honest)["state"] == "QUIESCENT" and len(posts) == 1


# --- B5 -------------------------------------------------------------------------------------------------------


def test_b5_harness_refuses_network_processes_and_foreign_databases(rp, tmp_path):  # noqa: F811
    import test_exp001_replay_rebuild as RB

    for n, (actions, extra, code) in enumerate((
            (["connect"], {}, "EXP001_HARNESS_NETWORK_REFUSED:socket.connect"),
            (["process"], {}, "EXP001_HARNESS_PROCESS_REFUSED:true"),
            (["sqlite"], {"database": str(rp.data / "production.db")}, "EXP001_HARNESS_DATABASE_REFUSED")), start=1):
        design = RB._design(rp.data, actions=actions, **extra)
        with pytest.raises(Refused) as exc:
            rp.harness(n, {"design_receipt": str(design)})
        assert code in exc.value.detail, exc.value.detail
    assert not (rp.data / "production.db").exists()
    # a database inside the writable root is allowed; the rebuild then goes on to R1
    design = RB._design(rp.data, actions=["sqlite"], database=str(tmp_path / "replay/x.db"))
    assert X.r1_holds(rp.harness(9, {"design_receipt": str(design)}), RB.expected_request())


def test_b5_harness_environment_and_tracked_modules_after_scoring(rp):  # noqa: F811
    import test_exp001_replay_rebuild as RB

    (rp.clone / "factory/python/forge_factory/lrtx/extra.py").write_text("")
    (rp.clone / ".git/info/exclude").write_text("extra.py\n")
    reply = json.dumps({"items": [{"statement": "a"}], "import": "forge_factory.lrtx.extra"})
    with pytest.raises(Refused) as exc:  # imported only by the scoring `verify`
        rp.harness(1, {"reply_text": reply, "finish_reason": "stop"})
    assert "RP_MODULE_UNTRACKED:forge_factory.lrtx.extra" in exc.value.detail
    (rp.clone / "factory/python/forge_factory/lrtx/extra.py").unlink()
    captured = []
    original = X.subprocess.run

    def run(argv, **kw):
        captured.append(kw.get("env"))
        return original(argv, **kw)

    X.subprocess.run, saved = run, X.subprocess.run
    try:
        assert X.r1_holds(rp.harness(2), RB.expected_request())
    finally:
        X.subprocess.run = saved
    assert captured[-1]["CUDA_VISIBLE_DEVICES"] == "-1"

def test_m0_start_guard_precedes_worker_load(tmp_path, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager

    events = []

    class Workers:
        processes = {}
        instance = {}

        @asynccontextmanager
        async def running(self):
            events.append("load")
            yield

    class Guard:
        def __init__(self, *args, **kwargs):
            pass

        def pre_start(self):
            events.append("preflight")
            raise Refused("START_GUARD_REFUSED", "MEMORY_AVAILABLE_LOW")

    monkeypatch.setattr(X, "replay_workers", lambda root: Workers())
    monkeypatch.setattr(X, "replay_clients", lambda workers: None)
    monkeypatch.setattr(X, "production_monitor", lambda *args: None)
    monkeypatch.setattr(X, "approved_variant_record", lambda *args: {})
    monkeypatch.setattr(X, "bind_replay_interpreters", lambda *args, **kwargs: {})
    monkeypatch.setattr(X, "unit_cgroup", lambda: tmp_path)
    monkeypatch.setattr(X, "PreSendGuard", Guard)
    with pytest.raises(Refused, match="START_GUARD_REFUSED"):
        asyncio.run(X._m0_async(tmp_path, 1, {"state": str(tmp_path), "lane": str(tmp_path), "orders": ["fixture-24"], "preseal_order": "fixture-24",
            "t0": "2026-01-01T00:00:00Z", "variants": {"fixture-24": ["/fixture", "a" * 40]},
            "variant_record": "/fixture/record.json", "variant_record_sha256": "b" * 64,
            "variant_appendix": "/fixture/appendix.md", "rp_py": "/fixture/python"}))
    assert events == ["preflight"]


def test_post_load_guard_does_not_require_memory_for_a_second_load(tmp_path):
    guard = guard_fixture(tmp_path, mem_kib=100 * 1024 * 1024)
    guard.pre_start()
    (guard.proc / "meminfo").write_text("MemAvailable: 36000000 kB\n")
    (guard.cgroup / "memory.events").write_text("low 0\nhigh 1\nmax 0\noom 0\noom_kill 0\n")
    guard.start()
    assert guard.check() == ["MEMORY_HIGH_EVENTS"]

def test_m0_samples_while_workers_load_and_checks_before_rebuild(tmp_path, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager

    events = []

    class Workers:
        processes = {}
        instance = {}

        @asynccontextmanager
        async def running(self):
            events.append("load-start")
            for _ in range(50):
                if "sample-loading" in events:
                    break
                await asyncio.sleep(.01)
            assert "sample-loading" in events
            events.append("load-end")
            yield
            events.append("teardown-start")
            await asyncio.sleep(.05)
            events.append("teardown-end")

    class Guard:
        def __init__(self, root, **kwargs):
            self.monitor = None
            self.proc = tmp_path
            self.cgroup = None

        def pre_start(self):
            events.append("preflight")

        def memory_events(self):
            return {"high": 0, "max": 0}

        def _record(self, kind, value):
            pass

        def check(self, *, confinement=True):
            assert "teardown-start" not in events, "sampler checked a shutting-down worker"
            events.append("check-idle" if confinement else "sample-loading")
            return []

    async def lifetime(*args):
        events.append("post-load")

    def rebuild(*args, **kwargs):
        assert events.index("sample-loading") < events.index("load-end") < events.index("post-load")
        assert "check-idle" in events[events.index("post-load"):]
        events.append("rebuild")

    monkeypatch.setattr(X, "MONITOR_INTERVAL_S", .01)
    monkeypatch.setattr(X, "replay_workers", lambda root: Workers())
    monkeypatch.setattr(X, "replay_clients", lambda workers: None)
    monkeypatch.setattr(X, "approved_variant_record", lambda *args: {})
    monkeypatch.setattr(X, "bind_replay_interpreters", lambda *args, **kwargs: {})
    monkeypatch.setattr(X, "unit_cgroup", lambda: tmp_path)
    monkeypatch.setattr(X, "PreSendGuard", Guard)
    monkeypatch.setattr(X, "start_lifetime", lifetime)
    monkeypatch.setattr(X, "run_m0", rebuild)
    asyncio.run(X._m0_async(tmp_path, 1, {"state": str(tmp_path), "lane": str(tmp_path),
        "orders": ["fixture-24"], "preseal_order": "fixture-24", "t0": "2026-01-01T00:00:00Z",
        "variants": {"fixture-24": ["/fixture", "a" * 40]}, "variant_record": "/fixture/record.json",
        "variant_record_sha256": "b" * 64, "variant_appendix": "/fixture/appendix.md", "rp_py": "/fixture/python"}))
    assert events.index("rebuild") < events.index("teardown-start")
    assert events[-1] == "teardown-end"


def test_enabled_driver_refuses_a_nonprivate_checkout_before_entering_stage(tmp_path, monkeypatch):
    body_calls = []
    monkeypatch.setattr(X, "driver_checkout", lambda root, checkout: "a" * 40)
    monkeypatch.setitem(X.STAGE_RUNNERS, "m0", lambda *args: body_calls.append(args))
    with pytest.raises(SystemExit, match="REPLAY_DRIVER_VENUE_CHANGED:m0"):
        X.main(["m0", "--root", str(tmp_path)])
    assert body_calls == [] and X._STAGE_ACTIVE is False
