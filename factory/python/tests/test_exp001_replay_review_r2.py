"""EXP-001 driver re-review r2 (2026-12-20, HOLD on 1a838201): the reviewer's probes q1-q9, inverted, and the
D1-D4 delta. R1: the harness audit hook checks every path a mutation changes and refuses dir_fd and relative
writing opens. R2: the launcher `probe` checks the root before it writes. R3: the EXP-D16 lifetime budget is per
stage. N1: the send digest refusal has its own code. D1: the stage flag is held for the whole stage and the send
hooks cannot be assigned after construction. D2: a stage guard has the section 5.6 monitor and the unit cgroup,
with the 10-minute sample and the 30-minute resume. D3: the seal recomputes cut points, strata and allocation.
D4: RetireLifetime exits 75, StageStop stops, and each lifetime is recorded. And the M0 item rules (6-10)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
import test_exp001_replay_rebuild as RB
from forge_factory.afo import exp001_replay as X
from forge_factory.afo import exp001_replay_launcher as L
from forge_factory.afo.durable import Refused, immutable_json

ESCAPE = '''
def spec_operation(runner, bundle, unit, op, design, repair=None):
    import os
    if design.get("rename"):
        src, dst = design["rename"]
        Path(src).write_text("moved")
        os.rename(src, dst)
    if design.get("replace"):
        src, dst = design["replace"]
        Path(src).write_text("moved")
        os.replace(src, dst)
    if design.get("symlink"):
        target, link = design["symlink"]
        os.symlink(target, link)
    if design.get("hardlink"):
        src, dst = design["hardlink"]
        Path(src).write_text("linked")
        os.link(src, dst)
    if design.get("dir_fd"):
        fd = os.open(design["dir_fd"], os.O_RDONLY)
        os.mkdir("made-by-dir-fd", dir_fd=fd)
    if design.get("mkdir"):
        os.mkdir(design["mkdir"])
        os.rename(design["mkdir"], design["mkdir"] + "-renamed")
    if design.get("relative"):
        os.chdir(design["relative"])
        open("relative.txt", "w").write("x")
'''


def _escape_rp(tmp_path):
    files = dict(RB.RP_FILES)
    design = files["factory/python/forge_factory/lrtx/swe3_design.py"]
    head, _, _ = design.partition("def spec_operation(")
    files["factory/python/forge_factory/lrtx/swe3_design.py"] = head + ESCAPE.lstrip("\n")
    clone = tmp_path / "rp-clone"
    revision = RB.commit_tree(clone, files)
    data = tmp_path / "production"
    arch = data / "inputs/architecture"
    arch.mkdir(parents=True)
    (arch / "accepted.json").write_text(json.dumps({"source": {"order": "WO-SWE1"}}))
    (arch / "source.txt").write_text("the operation source")
    order_dir = data / "order"
    order_dir.mkdir()
    (order_dir / "order.json").write_text(json.dumps({
        "architecture": str(arch), "criteria_sha256": "c" * 64, "profile": "p",
        "module_rules_sha256": hashlib.sha256(b"the operation source").hexdigest()}))
    root = tmp_path / "replay"
    root.mkdir(mode=0o700)

    def harness(design):
        path = data / "design.json"
        path.write_text(json.dumps({"answer": {}, **design}))
        job = {"kind": "rebuild_author", "order_dir": str(order_dir), "design_receipt": str(path), "unit": "U",
               "op": RB.OP, "workspace": str(root / "rp-ws"), "run": str(root / "rp-runs/1")}
        with pytest.raises(Refused) as exc:
            X.run_harness(sys.executable, clone, revision, job, pycache=root / "pycache/h1",
                          state=root / "rp-state", protected=[str(data)], writable=[str(root)])
        return exc.value.detail

    return root, data, harness


@pytest.mark.parametrize("kind", ["rename", "replace", "hardlink"])
def test_r1_q1_q3_a_rename_or_link_destination_outside_writable_is_refused(tmp_path, kind):
    root, data, harness = _escape_rp(tmp_path)
    detail = harness({kind: [str(root / "a.txt"), str(data / "out.txt")]})
    assert "EXP001_HARNESS_MUTATION_REFUSED" in detail
    assert not (data / "out.txt").exists()


def test_r1_q2_a_symlink_path_outside_writable_is_refused(tmp_path):
    root, data, harness = _escape_rp(tmp_path)
    detail = harness({"symlink": [str(root / "t"), str(data / "link")]})
    assert "EXP001_HARNESS_MUTATION_REFUSED:os.symlink" in detail
    assert not (data / "link").is_symlink()


def test_r1_dir_fd_and_relative_writing_opens_are_refused(tmp_path):
    root, data, harness = _escape_rp(tmp_path)
    assert "os.mkdir:dir_fd" in harness({"dir_fd": str(data)})
    assert not (data / "made-by-dir-fd").exists()
    assert "EXP001_HARNESS_WRITE_REFUSED:relative path" in harness({"relative": str(data)})
    assert not (data / "relative.txt").exists()


def test_r1_ordinary_mutations_inside_writable_still_run(tmp_path):
    root, data, harness = _escape_rp(tmp_path)
    detail = harness({"mkdir": str(root / "made")})  # no dir_fd: CPython audits it as -1
    assert "REFUSED" not in detail and (root / "made-renamed").is_dir()


def test_r1_mutation_table_covers_every_path_argument():
    import re

    space: dict = {}
    exec(re.search(r"(?ms)^MUTATIONS = \{.*?^\}", X.HARNESS)[0], space)  # the table runs inside the Rp harness
    mutations = space["MUTATIONS"]
    assert mutations["os.rename"] == {"paths": (0, 1), "dir_fd": (2, 3)}
    assert mutations["os.link"]["paths"] == (0, 1) and mutations["os.symlink"]["paths"] == (1,)
    assert all(spec["dir_fd"] or event in ("os.truncate", "os.setxattr", "os.removexattr", "os.chflags",
                                            "os.lchflags") for event, spec in mutations.items())


# --- R2 -------------------------------------------------------------------------------------------------------


def test_r2_q7_the_probe_cli_checks_the_root_before_any_write(tmp_path):
    code = Path(RB.__file__).resolve().parents[3]
    root = tmp_path / "not-a-private-root"
    with pytest.raises(SystemExit) as exc:
        L.main(["probe", "--root", str(root), "--code", str(code)])
    assert str(exc.value.code).endswith(":probe") and not root.exists()
    with pytest.raises(SystemExit) as exc:
        L.main(["probe", "--root", str(root), "--code", str(code), "--worker-gguf", "/x.gguf"])
    assert exc.value.code == "REPLAY_PROBE_WORKER_PIN_REQUIRED:probe"


# --- R3 -------------------------------------------------------------------------------------------------------


def test_r3_q8_the_lifetime_budget_is_counted_per_stage(tmp_path):
    for k in range(1, 6):
        immutable_json(tmp_path / "run/lifetimes" / f"{k}.json", {"k": k, "stage": "m0"})
    immutable_json(tmp_path / "run/lifetimes/6.json", {"k": 6, "stage": "stage-a"})
    assert L.next_lifetime(tmp_path) == 7  # k stays unique across the root
    assert L.stage_lifetimes(tmp_path, "m0") == 5 and L.stage_lifetimes(tmp_path, "stage-a") == 1
    assert L.stage_lifetimes(tmp_path, "stage-b") == 0  # a following stage keeps its own 8
    assert L.lifetime_record(1, {"i": 1}, stage="m0")["stage"] == "m0"


# --- N1 -------------------------------------------------------------------------------------------------------


def test_n1_q9_a_measurement_of_another_body_has_its_own_code_and_is_a_pre_send_refusal(tmp_path):
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    good = X.fake_measure()

    async def other(client, body):
        return {**await good(client, body), "sha256": "0" * 64}

    ctx = X.SendContext(root=tmp_path, workers=workers, client=None, manifest_sha256="0" * 64, lifetime=1,
                        current_instance=lambda: {"i": 1}, measure=other, authority=lambda: None,
                        post=lambda *a: None)
    body = json.dumps(X.synthetic_capture()["request"]).encode()
    out = asyncio.run(X.send(ctx, item="i", arm="control", role="inspector", body=body, cap=X.C_I, n=1,
                             retry_of=None))
    assert out == {"state": "REFUSED", "code": "NATIVE_MEASUREMENT_BODY_CHANGED"}
    assert X.next_send(X.Ledger(tmp_path), "i", "control", "inspector", 1) == {"action": "SEND", "n": 2,
                                                                                "retry_of": 1}


# --- D1 / D2 --------------------------------------------------------------------------------------------------


def _guard(tmp_path, **kw):
    return X.PreSendGuard(root=tmp_path, pids=lambda: [], **{"cgroup": tmp_path, "monitor": lambda: ({}, {}), **kw})


def _ctx(tmp_path, **kw):
    return X.SendContext(root=tmp_path, workers=None, client=None, manifest_sha256="0" * 64, lifetime=1,
                         current_instance=lambda: {}, **kw)


def test_d1_q4_hooks_cannot_be_assigned_after_construction_under_a_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    ctx = _ctx(tmp_path, guard=_guard(tmp_path))
    for name in ("authority", "post", "measure", "guard", "client", "workers", "current_instance"):
        with pytest.raises(Refused) as exc:
            setattr(ctx, name, object())
        assert (exc.value.code, exc.value.detail) == ("REPLAY_INJECTION_REFUSED", name)
    assert ctx.authority is None and ctx.measure is None and ctx.post is None
    ctx.calls = ["kept"]  # bookkeeping fields stay assignable
    monkeypatch.setattr(X, "_STAGE_ACTIVE", False)
    _ctx(tmp_path).authority = lambda: None  # tests and the dry run may


def test_d1_q5_transform_refuses_an_injected_measure_under_a_stage(monkeypatch):
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    body = json.dumps(X.synthetic_capture()["request"]).encode()
    assert asyncio.run(X.transform(workers, None, body, X.C_A_MIN, measure=X.fake_measure()))[1]
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    with pytest.raises(Refused) as exc:
        asyncio.run(X.transform(workers, None, body, X.C_A_MIN, measure=X.fake_measure()))
    assert (exc.value.code, exc.value.detail) == ("REPLAY_INJECTION_REFUSED", "measure")


@pytest.mark.parametrize("kw", [{"monitor": None}, {"cgroup": None}])
def test_d2_q6_a_stage_guard_needs_the_monitor_and_the_cgroup(tmp_path, monkeypatch, kw):
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    with pytest.raises(Refused) as exc:
        _ctx(tmp_path, guard=_guard(tmp_path, **kw))
    assert exc.value.code == "REPLAY_GUARD_INCOMPLETE"
    with pytest.raises(Refused) as exc:
        _ctx(tmp_path, guard=type("G", (), {"check": lambda self: [], "monitor": 1, "cgroup": 1})())
    assert exc.value.code == "REPLAY_GUARD_INCOMPLETE"  # only the real guard


def _host(tmp_path):
    proc = tmp_path / "proc"
    (proc / "pressure").mkdir(parents=True)
    for name in ("cpu", "memory", "io"):
        (proc / "pressure" / name).write_text("some avg10=0.00 avg60=0.00 avg300=0.00 total=0\n"
                                              "full avg10=0.00 avg60=0.00 avg300=0.00 total=0\n")
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    (cgroup / "memory.events").write_text("low 0\nhigh 0\nmax 0\noom 0\n")
    (cgroup / "cpu.stat").write_text("usage_usec 1\n")
    return proc, cgroup


def test_d2_the_pacer_samples_every_10_minutes_and_resumes_after_30_quiet_minutes(tmp_path):
    proc, cgroup = _host(tmp_path)
    reasons = [["MEMORY_PRESSURE"], [], [], [], []]
    guard = _guard(tmp_path, cgroup=cgroup, proc=proc)
    guard.check = lambda: reasons.pop(0) if reasons else []
    now = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    pacer = X.Pacer(guard, clock=lambda: now[0], sleep=sleep)
    pacer.wait()
    # paused at t=0, clear from t=600; 30 minutes below the thresholds -> resume at t=2400
    assert now[0] == 2400 and sleeps == [600] * 4
    samples = sorted((tmp_path / "monitor").glob("sample-*.json"))
    assert len(samples) == 5  # t=0, 600, 1200, 1800, 2400
    record = json.loads(samples[0].read_bytes())
    assert record["memory_events"] == {"high": 0, "max": 0} and record["cpu_stat"] == "usage_usec 1\n"
    assert record["pressure_memory"].startswith("some")
    resume = json.loads((tmp_path / "monitor/resume-1.json").read_bytes())
    assert resume["paused_s"] == 2400
    pacer.wait()  # no pause: no wait
    assert now[0] == 2400


def test_d2_the_pacer_lets_a_confinement_violation_through(tmp_path):
    proc, cgroup = _host(tmp_path)
    guard = _guard(tmp_path, cgroup=cgroup, proc=proc)

    def check():
        raise X.RetireLifetime("CPU_CONFINEMENT_VIOLATED")

    guard.check = check
    with pytest.raises(X.RetireLifetime):
        X.Pacer(guard, clock=lambda: 0.0, sleep=lambda s: None).wait()


def test_d2_the_production_monitor_reads_the_order_notes(tmp_path):
    order = tmp_path / "order"
    base = [{"at": f"2026-12-20T09:0{i}:00Z", "role": "swe3-author", "task": f"propose-uspec-Op{i}",
             "wall_ms": 1000} for i in range(5)]
    recent = [{"at": "2026-12-20T11:00:00Z", "role": "swe3-author", "task": "propose-uspec-OpX", "wall_ms": 5000}]
    for i, note in enumerate(base + recent):
        immutable_json(order / "tasks" / f"t{i}" / f"x.visit-{i}.json", note)
    monitor = X.production_monitor(order, "2026-12-20T10:00:00Z")
    baseline, now = monitor()
    assert baseline == {("swe3-author", "propose-uspec-"): 1000} or baseline == {
        ("swe3-author", X.task_kind("propose-uspec-Op0")): 1000}
    assert list(now.values()) == [[5000]]
    assert X.pause_reasons(baseline, now, 0.0, False, False)[0].startswith("PRODUCTION_SLOWER")


# --- D4 -------------------------------------------------------------------------------------------------------


def test_d4_the_stage_runner_holds_the_flag_and_maps_the_exits(tmp_path):
    seen = []

    def done(root, lifetime):
        seen.append(X._STAGE_ACTIVE)

    def retire(root, lifetime):
        raise X.RetireLifetime("GPU_DEVICE_OPEN")

    def stop(root, lifetime):
        raise X.StageStop("CPU_CONFINEMENT_VIOLATED")

    assert X.run_stage("m0", tmp_path, 1, done) == 0 and seen == [True] and X._STAGE_ACTIVE is False
    assert X.run_stage("m0", tmp_path, 2, retire) == X.EXIT_RETIRE == 75
    assert json.loads((tmp_path / "run/retired/m0-2.json").read_bytes())["code"] == "GPU_DEVICE_OPEN"
    assert X.run_stage("m0", tmp_path, 3, stop) == X.EXIT_STOP != 75
    assert json.loads((tmp_path / "run/stopped/m0.json").read_bytes())["code"] == "CPU_CONFINEMENT_VIOLATED"

    def crash(root, lifetime):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        X.run_stage("m0", tmp_path, 4, crash)
    assert X._STAGE_ACTIVE is False


def test_d4_main_runs_the_stage_body_only_after_the_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset())
    root = tmp_path / "m0"
    immutable_json(root / "run/code.json", {"commit": "b" * 40})
    ran = []
    monkeypatch.setitem(X.STAGE_RUNNERS, "m0", lambda r, k: ran.append((X._STAGE_ACTIVE, k)))
    with pytest.raises(SystemExit, match="EXP001_STAGE_NOT_ENABLED:m0"):
        X.main(["m0", "--root", str(root), "--lifetime", "1"], checkout=lambda s, c: None)
    assert ran == [] and X._STAGE_ACTIVE is False
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset({"m0"}))
    monkeypatch.setattr(X, "stage_gate", lambda stage: None)
    assert X.main(["m0", "--root", str(root), "--lifetime", "1"], checkout=lambda s, c: None) == 0
    assert ran == [(True, 1)] and X._STAGE_ACTIVE is False


def test_d4_each_lifetime_is_recorded_before_the_start_guards(tmp_path, monkeypatch):
    calls = []

    async def record(root, k, workers, instance):
        calls.append(("record_lifetime", k))
        return {"k": k}

    monkeypatch.setattr(X, "record_lifetime", record)
    guard = type("G", (), {"start": lambda self: calls.append(("start",))})()
    assert asyncio.run(X.start_lifetime(tmp_path, 3, None, {}, guard)) == {"k": 3}
    assert calls == [("record_lifetime", 3), ("start",)]


def test_d4_the_m0_stage_needs_the_replay_profile(tmp_path, monkeypatch):
    from forge_factory.lrtx import profile as profiles

    monkeypatch.setattr(profiles, "load", lambda name: {"managed_compute": {"default_root": "/elsewhere"}})
    with pytest.raises(Refused) as exc:
        X.replay_workers(tmp_path)
    assert exc.value.code == "REPLAY_PROFILE_NOT_APPLIED"


# --- D3 -------------------------------------------------------------------------------------------------------


def test_d3_the_seal_recomputes_strata_cut_points_and_allocation(tmp_path):
    from test_exp001_replay_m0_parts import sealed_manifest

    X.validate_seal(sealed_manifest())

    def refused(mutate):
        manifest = sealed_manifest()
        mutate(manifest)
        with pytest.raises(Refused) as exc:
            X.validate_seal(manifest)
        return exc.value.detail

    assert refused(lambda m: m["cut_points"].update(measured_input=[0, 1])) == "cut_points"
    sha = sealed_manifest()["B24"][0]
    assert refused(lambda m: m["m0"][sha].update(measured_input=10 ** 6)) in ("cut_points", "stratum " + sha)
    assert refused(lambda m: m["m0"].pop(sha)) == "m0"

    def restratum(m):
        m["population"][0]["stratum"] = "r24|T9|CLEAR"
        m["population_digest"] = X.digest(m["population"])
        m["nonce"] = X.nonce(m["population_digest"]).hex()

    assert refused(restratum).startswith("stratum ")

    def swap(m):  # a valid-looking B24/A6 that is not the allocation of the ranks
        a, b = m["B24"][0], m["A6"][0]
        m["B24"][0], m["A6"][0] = b, a
        m["B32"] = list(m["B24"]) + m["B32"][24:]

    assert refused(swap) == "allocation"


# --- M0 items (rules 6-10) -------------------------------------------------------------------------------------


def _m0(tmp_path, **over):
    capture = X.synthetic_capture("HAL_FAKE_Op")
    body = json.dumps(capture["request"])
    instructions = ("Specify HAL_FAKE_Op for the downstream unit-test author. Use typed clauses. "
                    "Write requirements in EARS form.")
    calls = []
    rendered = {"statement": "The HAL_FAKE_Op function shall return.", "authority": "fixture",
                "oracle": "returns", "requirements": []}
    unit = {"id": "SWU-X", "operations": [{"operation": "HAL_FAKE_Op", "scenario": "fixture-scenario"}]}
    item = {**rendered, "unit": unit["id"], "operation": "HAL_FAKE_Op", "scenario": "fixture-scenario",
            "relation": "ARCHITECTURE_REFINEMENT", **over.get("shape", {})}
    target = {"input_hash": "9" * 64, "request": {"messages": [{"role": "user", "content": "inspect"}]}}

    def harness(key, job):
        calls.append((key, job["kind"], "reply_text" in job))
        if job["kind"] == "rebuild_inspector":
            return {"input_hash": "9" * 64, "body": json.dumps(target["request"]), **over.get("inspector", {})}
        out = {"input_hash": capture["input_hash"], "body": body, "instructions": instructions,
               "g": "VALID", "issues": [], "rendered": [rendered]}
        if key == "rv":
            variant = "Specify HAL_FAKE_Op precisely. Write requirements in EARS form."
            spliced, _ = X.variant_body(body.encode(), X.instruction_span(body.encode(), "HAL_FAKE_Op", instructions),
                                        variant)
            out.update(instructions=variant, body=spliced.decode())
        return {**out, **over.get(key, {})}

    row = {"capture_sha256": "a" * 64, "file": "c.json", "op": "HAL_FAKE_Op"}
    note = {"result": "VALID", "issues": [], "packet": capture["input_hash"]}
    targets = over.get("targets", [("USPEC-X-1-1", "2026", "i.json", target, item, "b" * 64)])
    out = X.m0_item(row, capture, note, harness=harness, job={"unit": unit}, rv=over.get("rv_key", "rv"), targets=targets,
                    fit=over.get("fit", lambda body, role: 9000))
    return out, calls


def test_m0_item_eligible_runs_r1_r6_r3_r4_fit_and_h9(tmp_path):
    out, calls = _m0(tmp_path)
    assert out["code"] == "ELIGIBLE" and out["measured_input"] == 9000
    assert out["h9"] == {"spec": "USPEC-X-1-1", "capture_sha256": "b" * 64, "file": "i.json", "at": "2026",
                         "measured_input": 9000, "completion_tokens": None, "rendered_shape_sha256": X.digest({
                             "statement": "The HAL_FAKE_Op function shall return.", "authority": "fixture",
                             "oracle": "returns", "requirements": [], "unit": "SWU-X",
                             "operation": "HAL_FAKE_Op", "scenario": "fixture-scenario", "relation": "ARCHITECTURE_REFINEMENT"})}
    assert [c[:2] for c in calls] == [("rp", "rebuild_author"), ("rp", "rebuild_author"), ("rv", "rebuild_author"),
                                      ("rp", "rebuild_inspector")]


@pytest.mark.parametrize("over,code,reason", [
    ({"rp": {"input_hash": "0" * 64}}, "BUNDLE_UNREBUILDABLE", "R1"),
    ({"rp": {"g": "REVISE"}}, "BUNDLE_UNREBUILDABLE", "R6"),
    ({"rp": {"instructions": "not in the body"}}, "INSTRUCTION_SPAN_INVALID", None),
    ({"rv": {"body": "{}"}}, "INSTRUCTION_SPAN_INVALID", "R4"),
    ({"rv_key": None}, "INSTRUCTION_SPAN_INVALID", "R4_MISSING"),
    ({"fit": None}, "M0_NOT_RUN", "FIT_NOT_MEASURED"),
    ({"shape": {"oracle": "different"}}, "INSPECTION_UNREBUILDABLE", "H9_SHAPE"),
    ({"shape": {"unit": "SWU-OTHER"}}, "INSPECTION_UNREBUILDABLE", "H9_SHAPE"),
    ({"fit": lambda body, role: X.CONTEXT}, "CONTEXT_DOES_NOT_FIT", None),
    ({"targets": []}, "INSPECTION_TARGET_ABSENT", None),
    ({"inspector": {"input_hash": "0" * 64}}, "INSPECTION_UNREBUILDABLE", "H9"),
])
def test_m0_item_the_first_failing_rule_gives_the_code(tmp_path, over, code, reason):
    out, _ = _m0(tmp_path, **over)
    assert out["code"] == code
    if reason:
        assert out["reason"] == reason


def test_m0_h9_targets_take_first_visit_inspector_captures_by_operation():
    def capture(task, op, at, extra=""):
        content = (f"TASK SWE.3 / {task}:\nInspect{extra}\n\nSOURCE E01 (sha256 {'0' * 12}):\n{task[8:-2]}\n"
                   + json.dumps({"operation": op}))
        return json.dumps({"role": "swe3-inspector", "task": task, "at": at,
                           "request": {"messages": [{"role": "system", "content": "s"},
                                                    {"role": "user", "content": content}]}}).encode()

    rows = [("a.json", capture("inspect-USPEC-LL-1-02-1", "Op", "2026-12-16T10:00:02Z")),
            ("b.json", capture("inspect-USPEC-LL-1-01-1", "Op", "2026-12-16T10:00:03Z")),
            ("c.json", capture("inspect-USPEC-LL-1-01-2", "Op", "2026-12-16T10:00:01Z")),
            ("d.json", capture("inspect-USPEC-LL-1-00-1", "Op", "2026-12-16T10:00:01Z", " " + X.RETRY_MARKERS[0])),
            ("e.json", None), ("f.json", b"[]"),
            ("g.json", capture("inspect-USPEC-LL-1-00-1", "Op", "2026-12-16T10:00:05.001Z"))]
    out = X.h9_targets(rows, "2026-12-16T10:00:05Z")
    assert [(spec, name) for spec, _, name, *_ in out["Op"]] == [("USPEC-LL-1-01", "b.json"),
                                                                 ("USPEC-LL-1-02", "a.json")]
    assert out["Op"][0][5] == hashlib.sha256(rows[1][1]).hexdigest()


def test_m0_run_records_a_chain_break_as_bundle_unrebuildable(tmp_path, monkeypatch):
    state = tmp_path / "state"
    capture = X.synthetic_capture("HAL_FAKE_Op")
    folder = state / "model-exchanges/structured/WO-1/SWE.3"
    folder.mkdir(parents=True)
    (folder / "c.json").write_text(json.dumps(capture))
    immutable_json(state / "workorders/WO-1/detailed-design/tasks/propose-uspec-HAL_FAKE_Op/x.visit-1.json",
                   {"packet": capture["input_hash"], "result": "VALID", "issues": [], "at": capture["at"]})

    def broken(order, *, lane, state):
        raise Refused("CHAIN_BROKEN", "no case")

    monkeypatch.setattr(X, "resolve_revision", broken)
    monkeypatch.setattr(X, "_read_production", lambda path, limit=X.MAX_RECORD: Path(path).read_bytes())
    root = tmp_path / "root"
    out = X.run_m0(root, "WO-1", lane=tmp_path / "lane", state=state, rp_py=sys.executable, t0="2026-12-31T00:00:00Z")
    assert out["chain"]["code"] == "CHAIN_BROKEN" and out["codes"] == {"BUNDLE_UNREBUILDABLE": 1}
    assert json.loads((root / "m0/WO-1.json").read_bytes()) == out
    assert os.stat(root / "m0/WO-1.json").st_mode & 0o777 == 0o400

def test_m0_stage_missing_t0_or_variant_refuses_before_loading(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("worker construction precedes required replay bindings")

    monkeypatch.setattr(X, "replay_workers", forbidden)
    with pytest.raises(Refused, match="T0_INVALID"):
        asyncio.run(X._m0_async(tmp_path, 1, {"orders": ["fixture"]}))
    with pytest.raises(Refused, match="R4_VARIANT_MISSING"):
        asyncio.run(X._m0_async(tmp_path, 1, {"orders": ["fixture"], "t0": "2026-01-01T00:00:00Z"}))

@pytest.mark.parametrize("failure", ["R1", "R6", None])
@pytest.mark.parametrize("designated", [True, False])
def test_m0_preseal_refusal_stops_only_designated_control(tmp_path, monkeypatch, failure, designated):
    state, root = tmp_path / "state", tmp_path / "root"
    order = "WO-FIXTURE-24" if designated else "WO-FIXTURE-23"
    folder = state / "model-exchanges/structured" / order / "SWE.3"
    detail = state / "workorders" / order / "detailed-design"
    folder.mkdir(parents=True)
    ops = ("HAL_FAKE_First", "HAL_FAKE_Second")
    captures = {}
    for i, op in enumerate(ops, 1):
        cap = X.synthetic_capture(op)
        cap["at"] = f"2026-01-01T00:00:0{i}Z"
        cap["input_hash"] = str(i) * 64
        immutable_json(folder / f"c{i}.json", cap)
        captures[op] = json.loads((folder / f"c{i}.json").read_bytes())
        immutable_json(detail / "tasks" / cap["task"] / "x.visit-1.json",
                       {"at": cap["at"], "packet": cap["input_hash"], "result": "VALID", "issues": []})
    immutable_json(detail / "order.json", {"units": [{"id": "SWU-1", "operations": [{"operation": op} for op in ops]}]})
    immutable_json(detail / "stages/unit-SWU-1-contracts.json", {"evidence": {op: {} for op in ops}})
    rep, variant = "a" * 40, "b" * 40
    for rev in (rep, variant):
        (root / "rp" / rev[:12]).mkdir(parents=True)
    monkeypatch.setattr(X, "resolve_revision", lambda *args, **kwargs: {"repo": str(tmp_path), "revision": rep})
    monkeypatch.setattr(X, "verify_variant_binding", lambda *args, **kwargs: {})
    monkeypatch.setattr(X, "workspace_stub", lambda *args: None)
    calls = []

    def harness(python, clone, revision, job, **kwargs):
        op = job["op"]
        calls.append((op, "reply_text" in job))
        if op == ops[0] and ((failure == "R1" and "reply_text" not in job)
                             or (failure == "R6" and "reply_text" in job)):
            raise Refused("BUNDLE_UNREBUILDABLE", "HARNESS_REFUSED")
        cap = captures[op]
        return {"input_hash": cap["input_hash"], "body": json.dumps(cap["request"]),
                "g": "VALID", "issues": [], "instructions": "deliberately different fixture text"}

    out = X.run_m0(root, order, lane=tmp_path / "lane", state=state, rp_py=sys.executable,
                   variant_repo=tmp_path, variant_revision=variant, variant_record={},
                   t0="2026-01-01T00:00:10Z", harness=harness, require_preseal=designated)
    if designated and failure:
        assert out["preseal"]["code"] == "R1_PRESEAL_FAILED"
        assert out["codes"] == {"BUNDLE_UNREBUILDABLE": 1, "M0_NOT_RUN": 1}
        assert all(op == ops[0] for op, _ in calls)
        item = json.loads((root / "m0" / order / (out["items"][0]["capture_sha256"] + ".json")).read_bytes())
        assert item["reason"] == "HARNESS_REFUSED"
        assert bool(item.get("r1_verified")) == (failure == "R6")
        assert not item.get("r6_verified")
    else:
        assert "preseal" not in out
        assert {op for op, _ in calls} == set(ops)
        assert bool(out.get("preseal_proof")) == designated
        if designated:
            assert out["preseal_proof"]["r1_verified"] and out["preseal_proof"]["r6_verified"]


def test_m0_checks_variant_before_reading_population(tmp_path, monkeypatch):
    text = RB.DESIGN.replace('Specify {op} for the unit-test author.', 'Specify {op} concisely for the unit-test author.')
    repo, baseline, candidate = RB.variant_repo(tmp_path, text)
    verified = X.verify_variant(repo, baseline, candidate)
    record = {"rp": [{"order": "r24", "rp": baseline, "rv": candidate, "rp_assignment_equals_reference": True,
                      "arms": verified["cases"][0]["arms"], "skills": verified["roles"], "treatment": verified["treatment"]}],
              "candidate_assignment_sha256": verified["treatment"]["candidate_assignment_sha256"],
              "baseline_assignment_sha256": verified["treatment"]["baseline_assignment_sha256"]}
    assert X.verify_variant_binding(record, "WO-FIXTURE-24", repo, baseline, candidate) == verified
    from datetime import datetime, timedelta
    dates = X._git(repo, "show", "-s", "--format=%aI%n%cI", candidate).decode().splitlines()
    when = datetime.fromisoformat(dates[0])
    assert datetime.fromisoformat(dates[1]) == when
    record["rv_recipe"] = {"author_and_committer_date": when.isoformat()}
    record["approval"] = {"date": (when - timedelta(seconds=1)).isoformat()}
    cutoff = when + timedelta(seconds=1)
    assert X.verify_variant_binding(record, "WO-FIXTURE-24", repo, baseline, candidate, cutoff=cutoff) == verified
    registration = {"registered_at": cutoff.isoformat().replace("+00:00", "Z"),
                    "revisions": {"WO-FIXTURE-24": {"rp": baseline, "rv": candidate}}}
    # The renewed approval binds the variant before acquisition even when the original approval was date-only.
    record["approval"]["date"] = when.date().isoformat()
    assert X.verify_variant_binding(record, "WO-FIXTURE-24", repo, baseline, candidate, registration=registration) == verified
    late = {**registration, "registered_at": when.isoformat().replace("+00:00", "Z")}
    with pytest.raises(Refused, match="R4_VARIANT_COMMIT_TIME_INVALID"):
        X.verify_variant_binding(record, "WO-FIXTURE-24", repo, baseline, candidate, registration=late)
    record["approval"]["date"] = (when - timedelta(seconds=1)).isoformat()
    record["rv_recipe"]["author_and_committer_date"] = (when - timedelta(seconds=2)).isoformat()
    with pytest.raises(Refused, match="R4_VARIANT_COMMIT_TIME_MISMATCH"):
        X.verify_variant_binding(record, "WO-FIXTURE-24", repo, baseline, candidate, registration=registration)
    with pytest.raises(Refused, match="R4_VARIANT_COMMIT_TIME_MISMATCH"):
        X.verify_variant_binding(record, "WO-FIXTURE-24", repo, baseline, candidate, cutoff=cutoff)
    bad = RB.commit_tree(repo, {"unrelated.txt": "extra change"}, "forbidden unrelated change")
    # Even if the P0 record is edited to name the bad commit, the actual Git delta must fail form verification.
    record["rp"][0]["rv"] = bad
    monkeypatch.setattr(X, "resolve_revision", lambda *args, **kwargs: {"repo": str(repo), "revision": baseline})
    monkeypatch.setattr(X, "read_captures", lambda *args: pytest.fail("population read before R4 refusal"))
    with pytest.raises(Refused):
        X.run_m0(tmp_path / "root", "WO-FIXTURE-24", lane=tmp_path / "lane", state=tmp_path / "state",
                 rp_py=sys.executable, variant_repo=repo, variant_revision=bad, variant_record=record,
                 t0="2026-01-01T00:00:10Z")

def test_production_monitor_tracks_current_order_and_rebaselines_successor(tmp_path):
    from datetime import UTC, datetime, timedelta

    lane, state = tmp_path / "lane", tmp_path / "state"
    now = [datetime(2026, 12, 20, 12, tzinfo=UTC)]
    monitor = X.CurrentProductionMonitor(lane, state, now=lambda: now[0])

    def order(n, timestamp, wall_ms):
        name = f"WO-FIXTURE-{n}"
        directory = state / "workorders" / name / "detailed-design"
        immutable_json(lane / "worker/commands" / f"{n:03}.json", {"work_order": name})
        immutable_json(directory / "status.json", {"work_order": name, "state": "RUNNING"})
        for i in range(5):
            at = timestamp + timedelta(minutes=i)
            immutable_json(directory / "tasks" / f"task{i}" / f"x.visit-{i}.json",
                           {"at": at.isoformat().replace("+00:00", "Z"), "role": "swe3-author",
                            "task": f"propose-uspec-Op{i}", "wall_ms": wall_ms})
        return directory

    old = order(27, now[0] - timedelta(hours=1), 1000)
    base, _ = monitor()
    assert monitor.order == "WO-FIXTURE-27" and list(base.values()) == [1000] and monitor.pause_reason is None
    immutable_json(old / "offline_gap.json", {})
    assert monitor() == ({}, {}) and monitor.pause_reason == "PRODUCTION_ORDER_UNAVAILABLE"
    order(28, now[0] + timedelta(minutes=10), 2000)
    assert monitor.pause_reason == "PRODUCTION_ORDER_UNAVAILABLE"
    assert monitor()[0] == {} and monitor.pause_reason == "PRODUCTION_BASELINE_UNAVAILABLE"
    now[0] += timedelta(minutes=16)
    base, recent = monitor()
    assert monitor.order == "WO-FIXTURE-28" and list(base.values()) == [2000]
    assert not recent and monitor.pause_reason is None


def test_periodic_sampler_records_without_a_send(monkeypatch):
    import threading
    monkeypatch.setattr(X, "MONITOR_INTERVAL_S", 0.01)

    class Pacer:
        sampling_guard = threading.RLock()
        sample_error = None

        def __init__(self):
            self.calls = 0

        def tick(self):
            self.calls += 1

    async def drive():
        pacer, finished = Pacer(), asyncio.Event()
        task = asyncio.create_task(X.periodic_samples(pacer, finished))
        for _ in range(50):
            if pacer.calls >= 2:
                break
            await asyncio.sleep(0.01)
        finished.set()
        await task
        assert pacer.calls >= 2 and pacer.sample_error is None

    asyncio.run(drive())

def test_periodic_pressure_latches_quiet_period_without_a_send(tmp_path):
    proc, cgroup = _host(tmp_path)
    guard = _guard(tmp_path, cgroup=cgroup, proc=proc)
    now = [0.0]
    pressure = [False]
    guard.check = lambda: ["MEMORY_PRESSURE"] if pressure[0] else []
    pacer = X.Pacer(guard, clock=lambda: now[0])
    assert pacer.tick() is True
    pressure[0] = True
    now[0] = 600
    assert pacer.tick() is False
    pressure[0] = False
    now[0] = 700
    assert pacer.ready() is False
    now[0] = 2499
    assert pacer.ready() is False
    now[0] = 2500
    assert pacer.ready() is True


def test_relaunched_monitor_uses_available_successor_samples_without_waiting(tmp_path):
    from datetime import UTC, datetime, timedelta

    lane, state = tmp_path / "lane", tmp_path / "state"
    now = [datetime(2026, 12, 20, 12, tzinfo=UTC)]
    mon = X.CurrentProductionMonitor(lane, state, now=lambda: now[0])

    def publish(n):
        order = f"WO-FIXTURE-{n}"
        directory = state / "workorders" / order / "detailed-design"
        immutable_json(lane / "worker/commands" / f"{n:03}.json", {"work_order": order})
        immutable_json(directory / "status.json", {"work_order": order, "state": "RUNNING"})
        return directory

    directory = publish(28)
    assert mon() == ({}, {}) and mon.pause_reason == "PRODUCTION_BASELINE_UNAVAILABLE"
    for i in range(5):
        at = now[0] + timedelta(minutes=i + 1)
        immutable_json(directory / "tasks" / f"task{i}" / f"x.visit-{i}.json",
                       {"at": at.isoformat().replace("+00:00", "Z"), "role": "swe3-author",
                        "task": f"propose-uspec-Op{i}", "wall_ms": 1000})
    now[0] += timedelta(minutes=11)
    base, _ = mon()
    assert list(base.values()) == [1000] and mon.pause_reason is None
    relaunched = X.CurrentProductionMonitor(lane, state, now=lambda: now[0])
    assert relaunched()[0] == base and relaunched.pause_reason is None
    publish(29)
    assert relaunched() == ({}, {}) and relaunched.pause_reason == "PRODUCTION_BASELINE_UNAVAILABLE"


def test_monitor_unreadable_note_and_malformed_native_status_pause(tmp_path):
    from datetime import UTC, datetime

    lane, state = tmp_path / "lane", tmp_path / "state"
    order = "WO-FIXTURE-27"
    dir_ = state / "workorders" / order / "detailed-design"
    immutable_json(lane / "worker/commands/001.json", {"work_order": order})
    status = dir_ / "status.json"
    immutable_json(status, {"work_order": order, "state": "RUNNING"})
    note = dir_ / "tasks/t1/x.visit-1.json"
    note.parent.mkdir(parents=True)
    note.write_text("invalid json")
    mon = X.CurrentProductionMonitor(lane, state, now=lambda: datetime(2026, 12, 20, 12, tzinfo=UTC))
    assert mon() == ({}, {}) and mon.pause_reason == "PRODUCTION_MONITOR_INCOMPLETE"
    status.chmod(0o600)
    status.write_text(json.dumps({"work_order": order, "state": []}))
    assert mon() == ({}, {}) and mon.pause_reason == "PRODUCTION_ORDER_UNAVAILABLE"


def test_periodic_failure_is_latched_before_next_work_admission(tmp_path):
    proc, cgroup = _host(tmp_path)
    pacer = X.Pacer(_guard(tmp_path, cgroup=cgroup, proc=proc))
    failure = X.RetireLifetime("CPU_CONFINEMENT_VIOLATED")

    def fail():
        raise failure

    pacer.sample = fail
    with pytest.raises(X.RetireLifetime) as exc:
        pacer.tick()
    assert exc.value is failure
    with pytest.raises(X.RetireLifetime) as exc:
        pacer.ready()
    assert exc.value is failure

def test_single_periodic_observation_latches_transient_incomplete_read(tmp_path):
    proc, cgroup = _host(tmp_path)
    guard = _guard(tmp_path, cgroup=cgroup, proc=proc)

    class Monitor:
        order = "WO-FIXTURE-27"
        pause_reason = None
        sample = ({}, {})
        calls = 0

        def __call__(self):
            self.calls += 1
            self.pause_reason = "PRODUCTION_MONITOR_INCOMPLETE" if self.calls == 1 else None
            return self.sample

    monitor = Monitor()
    guard.monitor = monitor

    def check():
        monitor()
        return [monitor.pause_reason] if monitor.pause_reason else []

    guard.check = check
    now = [0.]
    pacer = X.Pacer(guard, clock=lambda: now[0])
    assert pacer.tick() is False and monitor.calls == 1
    assert pacer.paused_since == 0.
    now[0] = 600
    assert pacer.tick() is False and monitor.calls == 2
    assert pacer.clear_since == 600.
    now[0] = 2399
    assert pacer.ready() is False
    now[0] = 2400
    assert pacer.ready() is True
