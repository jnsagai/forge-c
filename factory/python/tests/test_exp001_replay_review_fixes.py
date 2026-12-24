"""EXP-001 driver review (2026-12-20) A1-A12: each test is a reviewer probe inverted to assert the fixed behaviour.
Every test here fails on 14dbd65d and passes after the fix that names it."""
from __future__ import annotations

import json

from forge_factory.afo import exp001_replay as X
from test_exp001_replay_authority import root  # noqa: F401 - the private waived-grant root fixture
from test_exp001_replay_launcher import stage_a_enabled  # noqa: F401 - autouse: the launcher tests launch stage-a
from test_exp001_replay_rebuild import rp  # noqa: F401 - the Rp harness fixture


def _refusal(ledger, item, arm, role, n, code, reserved=False):
    ledger.write(item, arm, role, n, "REFUSED", X.refusal_record(item=item, arm=arm, role=role, n=n, code=code,
                                                                  reserved=reserved, retry_of=None, lifetime=1))


# A1 (probe p1): EXP-D24 scoring refusals are terminal, each with its contract outcome


def test_a1_scoring_refusals_are_terminal_and_never_resent(tmp_path):
    ledger = X.Ledger(tmp_path)
    expected = {"INSPECTOR_CONTEXT_DOES_NOT_FIT": "NOT_ACCEPTED", "RECONSTRUCTION_FAILED": "RECONSTRUCTION_FAILED"}
    for code, action in expected.items():
        item = code.lower()
        _refusal(ledger, item, "control", "inspector", 1, code)
        assert X.next_send(ledger, item, "control", "inspector", 1) == {"action": action, "code": code, "n": 1}
    # an ordinary pre-send refusal before a scoring refusal still ends at the scoring refusal
    _refusal(ledger, "mixed", "variant", "author", 1, "COMPUTE_WORKER_RECEIPT_CHANGED")
    assert X.next_send(ledger, "mixed", "variant", "author", 1)["action"] == "SEND"
    _refusal(ledger, "mixed", "variant", "author", 2, "RECONSTRUCTION_FAILED")
    assert X.next_send(ledger, "mixed", "variant", "author", 1)["action"] == "RECONSTRUCTION_FAILED"


def test_a1_scoring_codes_combine_as_the_contract_counts_them():
    assert X.combine("VALID", "FAIL", "INSPECTOR_CONTEXT_DOES_NOT_FIT") == {
        "accepted": False, "scored": True, "code": "INSPECTOR_CONTEXT_DOES_NOT_FIT"}
    assert X.combine("VALID", None, "INSPECTOR_CONTEXT_DOES_NOT_FIT")["scored"] is True
    failed = X.combine("VALID", None, "RECONSTRUCTION_FAILED")
    assert failed == {"accepted": None, "scored": False, "code": "RECONSTRUCTION_FAILED",
                      "reconstruction_failed": True}
    # rule 1(a): sampled = scored + UNSCORED + RECONSTRUCTION_FAILED, and the last is not UNSCORED
    assert X.combine("UNSCORED", None, "SECOND_UNKNOWN").get("reconstruction_failed") is None


# A2 (probe p4): C2 checks every script node, not the set of values


def _graph(state):
    import test_exp001_replay_rebuild as RB

    return state / "workorders" / RB.ORDER / "workspace/.forge-run/workflow.fabro"


def _chain_detail(lane, state):
    import pytest
    import test_exp001_replay_rebuild as RB
    from forge_factory.afo.durable import Refused

    with pytest.raises(Refused) as exc:
        X.resolve_revision(RB.ORDER, lane=lane, state=state)
    assert exc.value.code == "BUNDLE_UNREBUILDABLE"
    return exc.value.detail


def test_a2_c2_breaks_on_a_script_node_without_the_source(tmp_path):
    import test_exp001_replay_rebuild as RB

    lane, state, source, revision, case = RB.lane_fixture(tmp_path)
    graph = _graph(state)
    good = graph.read_text()
    graph.write_text(good.replace("}\n", '  c [script="python -m forge_factory.lrtx.x"]\n}\n'))
    assert _chain_detail(lane, state) == "CHAIN_C2:3 script nodes, 2 paths, 2 roots"
    # a node carrying two values, one of them foreign, breaks although the counts of the other nodes agree
    node = f'  c [script="PYTHONPATH={lane / source}/factory/python FORGE_REPO_ROOT=/elsewhere python -m x"]\n'
    graph.write_text(good.replace("}\n", node + "}\n"))
    assert _chain_detail(lane, state) == "CHAIN_C2:node source"
    # no script node at all
    graph.write_text("digraph {\n  start [shape=Mdiamond]\n}\n")
    assert _chain_detail(lane, state) == "CHAIN_C2:0 script nodes, 0 paths, 0 roots"
    graph.write_text(good)
    assert X.resolve_revision(RB.ORDER, lane=lane, state=state)["revision"] == revision


# A3 (probes p3, p3b): C4 breaks on a competing record it cannot read and on a contradicting base record


def test_a3_c4_breaks_on_an_unreadable_competing_record(tmp_path):
    import os

    import test_exp001_replay_rebuild as RB

    for kind in ("oversized", "not-json", "symlink", "not-object"):
        lane, state, source, revision, case = RB.lane_fixture(tmp_path / kind)
        other = lane / "other-case-cre-v1"
        other.mkdir()
        path = other / "unapplied-runtime-candidate.json"
        if kind == "oversized":
            path.write_text(json.dumps({"source": source, "revision": "f" * 40, "state": "CANDIDATE_VERIFIED",
                                        "pad": "x" * 70000}))
        elif kind == "not-json":
            path.write_text("{" + source)
        elif kind == "symlink":
            os.symlink(case / "unapplied-runtime-candidate.json", path)
        else:
            path.write_text(json.dumps([source]))
        assert _chain_detail(lane, state) == "CHAIN_C4:unreadable other-case-cre-v1", kind


def test_a3_c4_breaks_on_a_contradicting_base_record_and_lists_skipped_records(tmp_path):
    import test_exp001_replay_rebuild as RB
    from forge_factory.lrtx.swe2_acceptance import identity

    lane, state, source, revision, case = RB.lane_fixture(tmp_path / "a")
    other = lane / "other-base-cre-v1"
    other.mkdir()
    body = {"case": "P0_L_BASE_FROM_SEALED_SOURCE", "source": source, "revision": "e" * 40, "tree": "0" * 40,
            "overlay_sha256": "0" * 64}
    (other / "base.json").write_text(json.dumps({**body, "sha256": identity(body)}))
    assert _chain_detail(lane, state) == "CHAIN_C4:base record other-base-cre-v1"
    # a candidate record naming the source in a non-binding state is skipped, and listed
    lane, state, source, revision, case = RB.lane_fixture(tmp_path / "b")
    other = lane / "other-case-cre-v1"
    other.mkdir()
    body = {"source": source, "revision": "f" * 40, "state": "CANDIDATE_REJECTED"}
    (other / "unapplied-runtime-candidate.json").write_text(json.dumps({**body, "sha256": identity(body)}))
    out = X.resolve_revision(RB.ORDER, lane=lane, state=state)
    assert out["revision"] == revision
    assert out["skipped"] == [{"case": "other-case-cre-v1", "record": str(other / "unapplied-runtime-candidate.json"),
                               "reason": "STATE:CANDIDATE_REJECTED"}]


# A4: R1 step 1 checks the module-rules binding of the bundle Rp opens


def test_a4_harness_refuses_a_bundle_whose_module_rules_binding_differs(rp):  # noqa: F811
    import pytest
    import test_exp001_replay_rebuild as RB
    from forge_factory.afo.durable import Refused

    order = json.loads((rp.order_dir / "order.json").read_text())
    (rp.order_dir / "order.json").write_text(json.dumps({**order, "module_rules_sha256": "0" * 64}))
    with pytest.raises(Refused) as exc:
        rp.harness(1)
    assert "MODULE_RULES_CHANGED" in exc.value.detail
    (rp.order_dir / "order.json").write_text(json.dumps(order))
    assert X.r1_holds(rp.harness(2), RB.expected_request())


# A5 (probe p9): the runbook digest is the digest of ROOT/sample/manifest.json on disk, on every check


def test_a5_authority_reads_the_sealed_manifest_on_disk(root):  # noqa: F811
    import pytest
    import test_exp001_replay_authority as TA

    TA.grant(root)
    assert X.authority_check(root, TA.MANIFEST_SHA)["manifest_sha256"] == TA.MANIFEST_SHA
    sealed = root / "sample/manifest.json"
    original = sealed.read_bytes()

    def refused():
        with pytest.raises(X.StageStop) as exc:
            X.authority_check(root, TA.MANIFEST_SHA)
        return exc.value.code

    # the manifest on disk replaced (record and caller still name the old digest)
    sealed.chmod(0o600)
    sealed.write_bytes(X.canonical({"schema": X.SAMPLE_SCHEMA, "fixture": "replaced"}))
    sealed.chmod(0o400)
    assert refused() == "AUTHORITY_RUNBOOK_MISMATCH"
    # the right bytes, but writable: not a seal
    sealed.chmod(0o600)
    sealed.write_bytes(original)
    assert refused() == "AUTHORITY_RUNBOOK_MISMATCH"
    # absent
    sealed.unlink()
    assert refused() == "AUTHORITY_RUNBOOK_MISMATCH"
    # restored: the check passes again; a caller holding another digest is refused although the record agrees
    sealed.write_bytes(original)
    sealed.chmod(0o400)
    assert X.authority_check(root, TA.MANIFEST_SHA)["code"] == "AUTH_OK_OWNER_WAIVER"
    with pytest.raises(X.StageStop) as exc:
        X.authority_check(root, "d" * 64)
    assert exc.value.code == "AUTHORITY_RUNBOOK_MISMATCH"


# A6 (probe p5): nothing is excluded silently; captures that cannot be placed get CAPTURE_UNREADABLE


def test_a6_unreadable_and_unparsable_captures_are_listed(tmp_path):
    import hashlib
    import os

    ok = X.synthetic_capture()
    no_at = {**X.synthetic_capture("HAL_NoAt_Op"), "at": None}
    other_role = {**X.synthetic_capture("HAL_Other_Op"), "role": "swe3-inspector"}
    folder = tmp_path / "captures"
    folder.mkdir()
    (folder / "ok.json").write_text(json.dumps(ok))
    (folder / "bad.json").write_bytes(b"{not json")
    (folder / "no-at.json").write_text(json.dumps(no_at))
    (folder / "inspector.json").write_text(json.dumps(other_role))
    (folder / "big.json").write_bytes(b" " * (X.MAX_CAPTURE + 1))
    os.symlink(folder / "ok.json", folder / "link.json")
    os.mkfifo(folder / "fifo.json")
    captures = X.read_captures(folder)
    assert [name for name, _ in captures] == ["bad.json", "big.json", "fifo.json", "inspector.json", "link.json",
                                              "no-at.json", "ok.json"]
    rows = X.population(captures, {ok["task"]: [{"packet": ok["input_hash"], "result": "VALID", "at": ok["at"]}]},
                        "2026-12-31T00:00:00Z")
    codes = {row["file"]: row["code"] for row in rows}
    assert codes == {"ok.json": "ELIGIBLE", "bad.json": "CAPTURE_UNREADABLE", "no-at.json": "CAPTURE_UNREADABLE",
                     "big.json": "CAPTURE_UNREADABLE", "link.json": "CAPTURE_UNREADABLE",
                     "fifo.json": "CAPTURE_UNREADABLE"}
    by = {row["file"]: row for row in rows}
    assert by["bad.json"]["capture_sha256"] == hashlib.sha256(b"{not json").hexdigest()
    assert by["link.json"]["capture_sha256"] is None
    frozen, population_digest, _ = X.freeze(rows)
    assert len(frozen) == 6 and {row.get("file") for row in frozen if row["capture_sha256"] is None} == {
        "big.json", "link.json", "fifo.json"}


# A7 (probe p8): every authority refusal is recorded under its own key, with visit None


def test_a7_each_authority_refusal_is_recorded(tmp_path, monkeypatch):
    import asyncio

    import pytest

    ledger = X.Ledger(tmp_path)
    stamps = iter(["2026-12-20T00:00:00Z", "2026-12-20T00:00:01Z", "2026-12-20T00:00:02Z"])
    monkeypatch.setattr(X, "_utc", lambda: next(stamps))

    def stop():
        raise X.StageStop("AUTHORITY_UNAVAILABLE")

    ctx = X.SendContext(root=tmp_path, workers=None, client=None, manifest_sha256="0" * 64, lifetime=1,
                        current_instance=lambda: {}, authority=stop)
    for n in (1, 2, 3):
        with pytest.raises(X.StageStop) as exc:
            asyncio.run(X.send(ctx, item="i", arm="control", role="author", body=b"{}", cap=1, n=n, retry_of=None))
        assert exc.value.code == "AUTHORITY_UNAVAILABLE"
    names = sorted(path.name for path in tmp_path.rglob("*.REFUSED.json"))
    assert names == ["author-auth-1.REFUSED.json", "author-auth-2.REFUSED.json", "author-auth-3.REFUSED.json"]
    files = ledger.files("i", "control", "author")
    assert set(files) == {"auth-1", "auth-2", "auth-3"}
    for key, value in files.items():
        record = json.loads(value["REFUSED"].read_bytes())
        X.check_refusal(record, value)
        assert record["n"] is None and X.role_row(key, value)["visit"] is None
    totals = X.role_totals(ledger, ["i"], "control", "author")
    assert totals["pre_registration_refusals"] == 3
    # authority refusals neither count as pre-send resends nor block the first send
    assert X.next_send(ledger, "i", "control", "author", 1) == {"action": "SEND", "n": 1, "retry_of": None}
    assert X.resume(ledger, "i", "control", "author", 1) == []


# A8 (probe p7): launch() enforces its preconditions and the replay profile keys


def _launch(root, fake, **kw):  # noqa: F811
    import test_exp001_replay_launcher as TL
    from forge_factory.afo import exp001_replay_launcher as L

    return L.launch(root, root.parent / "code", "stage-a", kw.pop("profile", TL.cpu_profile(root)), prim=fake.prim(),
                    python="/py", **{**TL.prepared(root), **kw})


def test_a8_launch_runs_the_preconditions_and_derives_the_runtime_digest(tmp_path):
    import hashlib

    import pytest
    import test_exp001_replay_launcher as TL
    from forge_factory.afo.durable import Refused

    def refused(root, fake=None, **kw):
        fake = fake or TL.Fake(root)
        with pytest.raises(Refused) as exc:
            _launch(root, fake, **kw)
        assert fake.steps == []  # nothing started
        return exc.value.code

    _, root = TL.private_root(tmp_path / "a")  # noqa: F811
    assert refused(root, base=tmp_path / "elsewhere") == "REPLAY_ROOT_OUTSIDE_BASE"
    assert refused(root, production=root.parent) == "REPLAY_ROOT_PRODUCTION_OVERLAP"
    (root / "run/compute-runtime.json").chmod(0o600)
    (root / "run/compute-runtime.json").write_bytes(b"{}")
    assert refused(root) == "REPLAY_RUNTIME_COPY_MISSING"
    _, root = TL.private_root(tmp_path / "b")
    TL.prepared(root)
    (root.parent / "code/dirty").write_text("x")
    assert refused(root) == "REPLAY_CODE_NOT_CLEAN"
    _, root = TL.private_root(tmp_path / "c")
    for key, value in (("context_tokens", 65536), ("job_deadline_s", 3600)):
        profile = TL.cpu_profile(root)
        profile["managed_compute"][key] = value
        assert refused(root, profile=profile) == "REPLAY_PROFILE_KEYS_INVALID"
    fake = TL.Fake(root)
    seen = []
    original = fake.capture

    def capture(root_, **kw):
        seen.append(kw["cpu_runtime_ref"]["sha256"])
        return original(root_, **kw)

    fake.capture = capture
    assert _launch(root, fake)["state"] == "COMPLETE"
    assert seen == [hashlib.sha256(TL.RUNTIME).hexdigest()]


# A9 (probe p6): a stale holder pid is never used; the holder must be a private-netns `sleep infinity`


def test_a9_stale_holder_pid_is_removed_and_a_host_netns_holder_is_refused(tmp_path, monkeypatch):
    import pytest
    import test_exp001_replay_launcher as TL
    from forge_factory.afo import exp001_replay_launcher as L
    from forge_factory.afo.durable import Refused

    monkeypatch.setattr(L, "HOLDER_WAIT_S", 0.3)
    _, root = TL.private_root(tmp_path / "a")  # noqa: F811
    TL.prepared(root)
    (root / "run/holder.pid").write_text("1\n")
    fake = TL.Fake(root)
    fake.popen = lambda argv, **kw: fake.steps.append("outer_holder")  # the new holder never writes its pid
    with pytest.raises(Refused) as exc:
        _launch(root, fake)
    assert exc.value.code == "REPLAY_HOLDER_NOT_STARTED" and not (root / "run/holder.pid").exists()
    assert "provider_holder" not in fake.steps
    # a holder that shares our network namespace (or is not a holder) is refused before anything enters it
    for netns, alive, detail in (("net:[1]", True, "network namespace"), ("net:[2]", False, "not a holder")):
        _, root = TL.private_root(tmp_path / detail.replace(" ", "-"))
        fake = TL.Fake(root)
        fake.netns = lambda pid, netns=netns: "net:[1]" if pid == "self" else netns
        fake.alive = lambda pid, marker, alive=alive: alive
        with pytest.raises(Refused) as exc:
            _launch(root, fake)
        assert (exc.value.code, exc.value.detail) == ("REPLAY_HOLDER_NOT_PRIVATE", detail)
        assert fake.steps == ["outer_holder"]
    # a reused holder (identity match) in our own netns is refused too
    _, root = TL.private_root(tmp_path / "reuse")
    (root / "run").mkdir()
    (root / "run/services.json").write_text(json.dumps({"holder": {"pid": 4242}, "holder_identity": {"pid": 4242,
                                                                                                   "start": 1}}))
    fake = TL.Fake(root)
    fake.netns = lambda pid: "net:[1]"
    with pytest.raises(Refused) as exc:
        _launch(root, fake)
    assert exc.value.code == "REPLAY_HOLDER_NOT_PRIVATE" and fake.steps == []


# A10: lifetimes continue from earlier launches; the driver's lifetime record carries the worker receipt digests


def test_a10_lifetimes_are_numbered_across_relaunches(tmp_path):
    import test_exp001_replay_launcher as TL
    from forge_factory.afo.durable import digest

    _, root = TL.private_root(tmp_path)  # noqa: F811
    first = TL.Fake(root, driver_status=(1,))
    assert _launch(root, first)["driver_status"] == 1
    relaunch = TL.Fake(root, driver_status=(0,))
    relaunch.instances = 1
    out = _launch(root, relaunch)
    assert out["state"] == "COMPLETE" and [record["k"] for record in out["lifetimes"]] == [2]
    second = json.loads((root / "run/lifetimes/2.json").read_bytes())
    assert second["retirement_cause"] == "RELAUNCHED" and second["quiet"] == {"quiet": True}
    assert second["previous_instance_sha256"] == json.loads((root / "run/lifetimes/1.json").read_bytes())[
        "provider_instance_sha256"]
    assert relaunch.steps.index("stop") < relaunch.steps.index("provider_holder")
    assert digest(relaunch.current) == second["provider_instance_sha256"]
    # no quiet proof for the previous instance: no new lifetime
    blocked = TL.Fake(root, quiet=False)
    assert _launch(root, blocked)["reason"] == "QUIET_PROOF_MISSING" and "provider_holder" not in blocked.steps
    # the stage's lifetime budget counts every launch
    _, root2 = TL.private_root(tmp_path / "b")
    assert _launch(root2, TL.Fake(root2, driver_status=(75, 75)), lifetimes=2)["reason"] == "LIFETIMES_EXHAUSTED"
    assert _launch(root2, TL.Fake(root2), lifetimes=2) == {"state": "INCOMPLETE", "lifetimes": [],
                                                            "reason": "LIFETIMES_EXHAUSTED"}


def test_a10_driver_completes_the_lifetime_with_worker_receipt_digests(tmp_path):
    import asyncio

    import pytest
    from forge_factory.afo import exp001_replay_launcher as L
    from forge_factory.afo.durable import Refused, digest, immutable_json
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    instance = {"instance": "fixture"}
    immutable_json(tmp_path / "run/lifetimes/1.json", L.lifetime_record(1, instance))
    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    record = asyncio.run(X.record_lifetime(tmp_path, 1, workers, instance))
    assert record["worker_receipts"] == {model: digest(workers.receipt) for model in sorted(workers.routes)}
    assert record["worker_receipts"] and json.loads((tmp_path / "ledger/lifetimes/1.json").read_bytes()) == record
    with pytest.raises(Refused) as exc:
        asyncio.run(X.record_lifetime(tmp_path, 1, workers, {"instance": "other"}))
    assert exc.value.code == "LIFETIME_INSTANCE_CHANGED"
    with pytest.raises(X.StageStop) as stop:
        asyncio.run(X.record_lifetime(tmp_path, X.MAX_LIFETIMES + 1, workers, instance))
    assert stop.value.code == "LIFETIMES_EXHAUSTED"


# A11 (probe p2): the sender's clients carry the worker route, so the real native measurement works


def test_a11_replay_clients_feed_the_real_measure_and_post():
    import asyncio

    from exp001_fake_llama import FakeLlama
    from forge_factory.afo.durable import digest
    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS
    from forge_factory.lrtx.request_measurement import measure

    calls = []
    with FakeLlama(calls) as worker:
        workers = X.FakeWorkers(dict(REFERENCE_MODELS))
        workers.routes = {model: worker.url for model in workers.routes}
        body = json.loads(json.dumps(X.synthetic_capture()["request"]))

        async def run():
            clients = X.replay_clients(workers)
            try:
                measured = await measure(clients[body["model"]], body)
                transformed = await X.transform(workers, clients, json.dumps(body).encode(), X.C_A_MIN)
                return measured, transformed
            finally:
                for client in clients.values():
                    await client.aclose()

        measured, (b3, final, sealed) = asyncio.run(run())
    assert measured["native_measured"] is True and measured["input_tokens"] > 128
    assert final["sha256"] == sealed == digest(b3) and worker.measured[-1] == sealed
    assert calls == ["measure"] * 3


def test_a11_a_client_for_another_route_or_deadline_is_refused_before_any_send(tmp_path):
    import asyncio

    from forge_factory.lrtx.compute_profile import REFERENCE_MODELS

    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    body = json.dumps(X.synthetic_capture()["request"]).encode()

    def send(clients, deadline_s=X.JOB_DEADLINE_S, n=1):
        ctx = X.SendContext(root=tmp_path, workers=workers, client=clients, manifest_sha256="0" * 64, lifetime=1,
                            current_instance=lambda: {"i": 1}, measure=X.fake_measure(), authority=lambda: None,
                            deadline_s=deadline_s)
        return asyncio.run(X.send(ctx, item="i", arm="control", role="author", body=body, cap=X.C_A_MIN, n=n,
                                  retry_of=None))

    wrong = {model: X.replay_client("http://127.0.0.1:9") for model in workers.routes}
    assert send(wrong) == {"state": "REFUSED", "code": "REPLAY_CLIENT_ROUTE_MISMATCH"}
    assert send(X.replay_clients(workers), deadline_s=60, n=2) == {"state": "REFUSED",
                                                                  "code": "REPLAY_DEADLINE_MISMATCH"}


# A12: `dry-run --root` only below a private W0 waiver root, never in or around the production tree


def test_a12_dry_run_root_is_confined(tmp_path, monkeypatch):
    import os

    import pytest
    from forge_factory.afo import authz

    waiver = tmp_path / "waiver"
    waiver.mkdir(mode=0o700)
    production = tmp_path / "production"
    (production / "lrtx/state").mkdir(parents=True)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (waiver, tmp_path / "missing"))
    monkeypatch.setattr(X, "PRODUCTION_ROOT", production)

    def refused(path):
        with pytest.raises(SystemExit) as exc:
            X.main(["dry-run", "--root", str(path)])
        return str(exc.value)

    assert refused(production / "lrtx/state/dry") == "DRY_RUN_ROOT_OUTSIDE_WAIVER_ROOTS"
    assert not (production / "lrtx/state/dry").exists()
    assert refused(tmp_path / "elsewhere") == "DRY_RUN_ROOT_OUTSIDE_WAIVER_ROOTS"
    assert refused(waiver) == "DRY_RUN_ROOT_OUTSIDE_WAIVER_ROOTS"  # the waiver root itself
    assert refused(tmp_path / "missing/dry") == "DRY_RUN_ROOT_NOT_PRIVATE"
    os.symlink(production / "lrtx/state", waiver / "link")
    assert refused(waiver / "link/dry") == "DRY_RUN_ROOT_OUTSIDE_WAIVER_ROOTS"  # escapes through a symlink
    assert not (production / "lrtx/state/dry").exists()
    with pytest.raises(X.Refused) as exc:
        X.dry_run_root(waiver / "dry", production=waiver)
    assert exc.value.code == "DRY_RUN_ROOT_PRODUCTION_OVERLAP"
    waiver.chmod(0o750)
    assert refused(waiver / "dry") == "DRY_RUN_ROOT_NOT_PRIVATE"
    waiver.chmod(0o700)
    assert X.main(["dry-run", "--root", str(waiver / "dry")]) == 0
