"""Model-free qualification of frozen scoring inputs, paired execution and result accounting."""
import asyncio
import base64
import hashlib
import json
from contextlib import nullcontext

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, immutable_bytes, immutable_json
from forge_factory.lrtx.compute_profile import REFERENCE_MODELS


class TestPacer:
    work = staticmethod(nullcontext)


class Scorer:
    def __init__(self, trace):
        self.trace = trace
        self.inspector_body = X.synthetic_capture()["request"]
        self.inspector_body["model"] = REFERENCE_MODELS["inspector"]

    def author(self, item, arm, outcome):
        self.trace.append(("G", item, arm))
        if item == "item2" and arm == "variant":
            return {"g": "REVISE", "g_issues": ["FIXTURE_FINDING"], "render_rate": 0.0}
        return {"g": "VALID", "g_issues": [], "render_rate": 1.0, "row_sha256": "a" * 64, "item": {"example": "same"}}

    def inspector(self, item, rendered, *, reply=None, finish_reason=None):
        out = {"input_hash": "b" * 64, "body": json.dumps(self.inspector_body)}
        if reply is not None:
            out.update(parse_ok=True, verify_errors=[], rows=[{"status": "JUSTIFIED" if n==0 else "PASS"} for n in range(12)])
        return out


async def fixture(tmp_path):
    workers = X.FakeWorkers(dict(REFERENCE_MODELS))
    body = json.dumps(X.synthetic_capture()["request"]).encode()
    transformed, _, sha = await X.transform(workers, None, body, X.C_A_MIN, measure=X.fake_measure())
    binding = {"body_b64": base64.b64encode(body).decode(), "transformed_sha256": sha, "max_tokens": transformed["max_tokens"]}
    items = {name: {"control": binding, "variant": binding, "arm_first": "variant" if name=="item1" else "control"}
             for name in ("item1", "item2")}
    manifest = {"items": items, "stage_a_reduced": True, "A6": [], "B24": list(items), "B32": list(items),
                "C_A": X.C_A_MIN, "C_I": X.C_I, "simulation_seed": 9, "nonce": "0" * 64}
    stage_a = X.stage_a_summary(manifest, "a" * 64, {})
    trace = []

    async def post(client, route, request, deadline):
        trace.append(("SEND", request["model"]))
        return 200, {"choices": [{"message": {"content": "fixture"}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 100, "completion_tokens": 7}}

    ctx = X.SendContext(root=tmp_path, workers=workers, client=None, manifest_sha256="a" * 64,
                        lifetime=1, current_instance=lambda: {"instance": "fake"}, measure=X.fake_measure(),
                        authority=lambda: None, post=post)
    return ctx, manifest, stage_a, trace, Scorer(trace)


def test_stage_b_paired_order_independent_inspection_and_resume(tmp_path):
    async def run():
        ctx, manifest, stage_a, trace, scorer = await fixture(tmp_path)
        immutable_json(tmp_path / "result/stage-a.json", stage_a)
        result = await X.stage_b_execute(ctx, TestPacer(), manifest, stage_a, scorer)
        author, inspector = REFERENCE_MODELS["author"], REFERENCE_MODELS["inspector"]
        assert trace[:6] == [("SEND", author), ("SEND", author), ("G", "item1", "variant"),
                             ("SEND", inspector), ("G", "item1", "control"), ("SEND", inspector)]
        assert result["items"]["item2"]["variant"]["accepted"] is False
        assert not X.Ledger(tmp_path).files("item2", "variant", "inspector")
        assert sum(entry[0] == "SEND" for entry in trace) == 7
        assert await X.stage_b_execute(ctx, TestPacer(), manifest, stage_a, scorer) == result
        assert sum(entry[0] == "SEND" for entry in trace) == 7
        immutable_json(tmp_path / "result/stage-b.json", result)
        assert X.verify_stage_b_result(tmp_path, manifest, "a" * 64, stage_a) == result
        X.check_replay_census(tmp_path, manifest, stage_a["selected"])
        accounting = X.replay_accounting(tmp_path, manifest, stage_a["selected"])
        assert accounting["control"]["inspector"]["sent_measured"] == 2
        assert accounting["variant"]["inspector"]["sent_measured"] == 1
        summary = X.summarize_experiment(manifest, stage_a, result["selected"], result["items"], ledger_complete=True)
        assert summary["decision"] == "INCONCLUSIVE" and summary["rule"] == "1d"
        assert summary["n_A"] == 2 and summary["b"] == 1 and summary["et"]["n"] == 2
        assert summary["et"]["mean"] == 0.0 and summary["newcombe"] is not None
    asyncio.run(run())


def test_stage_a_stop_prevents_stage_b_requests(tmp_path):
    async def run():
        ctx, manifest, stage_a, trace, scorer = await fixture(tmp_path)
        result = await X.stage_b_execute(ctx, TestPacer(), manifest, {**stage_a, "selected": [], "status": "INCONCLUSIVE"}, scorer)
        assert result["status"] == "NOT_RUN" and not trace
    asyncio.run(run())


def test_eta_includes_complete_author_pair_when_inspector_is_unscored():
    good = {"author": {"state": "QUIESCENT", "finish_reason": "stop", "output_tokens": 10, "total_ms": 100}, "accepted": True}
    unknown = {**good, "accepted": None, "code": "INSPECTOR_TRUNCATED"}
    records = {"one": {"control": good, "variant": unknown}, "two": {"control": good, "variant": good}}
    result = X.summarize_experiment({}, {}, list(records), records, ledger_complete=True)
    assert result["unscored_pairs"] == 1 and result["n_A"] == 1
    assert result["et"]["n"] == 2 and result["rule"] == "1a"


def test_row_selection_ranks_raw_row_not_rendered():
    seed = bytes(32)
    unit = {"id":"unit", "operations":[{"operation":"op", "scenario":"scenario"}]}
    pairs = [{"raw": {"raw":n}, "rendered":{"statement":str(20-n), "requirements":[]}} for n in range(20)]
    expected = min(pairs, key=lambda row: hashlib.sha256(seed+X.canonical(row["raw"])).hexdigest())
    assert expected != min(pairs, key=lambda row: hashlib.sha256(seed+X.canonical(row["rendered"])).hexdigest())
    sha, row = X.select_inspector_item(seed, pairs, unit, "op")
    assert sha == X.digest(expected["raw"]) and row["statement"] == expected["rendered"]["statement"]


def test_frozen_source_inventory_reuses_copy_and_rejects_tampering(tmp_path):
    order = "WO-FIXTURE-01"
    state, root = tmp_path / "state", tmp_path / "private"
    source = state / "workorders" / order / "detailed-design/order.json"
    source.parent.mkdir(parents=True)
    source.write_text("original")
    relative = f"{order}/detailed-design/order.json"
    expected = hashlib.sha256(source.read_bytes()).hexdigest()
    inventory = {"order":order,"order_dir":f"{order}/detailed-design", "architecture":"WO-ARCH/architecture",
                 "files":{relative:{"source":str(source),"sha256":expected}}, "profile":"fixture",
                 "profile_sha256":"a"*64,"guided":True,"reasoning_policy":{}}
    root.mkdir()
    frozen = X.snapshot_scoring_sources(root, order, "b"*40, state, lambda: inventory)
    source.write_text("changed live source")
    assert X.snapshot_scoring_sources(root, order, "b"*40, state, lambda: pytest.fail("must reuse inventory")) == frozen
    workspace = state / "workorders" / order / "workspace/.forge-run"
    workspace.mkdir(parents=True)
    (workspace/"manifest.json").write_text(json.dumps({"local_profile":{"id":"fixture"}}))
    stub = X.workspace_stub(root, order, workspace.parent)
    design = root / "m0/inputs" / order / "design-op.json"
    immutable_bytes(design, b"contract")
    sha = X.bind_scoring_inputs(root, order, frozen, stub, {"op":design})
    binding = X.read_scoring_inputs(root, order, sha)
    assert (binding["order_dir"]/"order.json").read_text()=="original"
    unexpected = root / "rp-state/lrtx/capabilities/extra.json"
    immutable_bytes(unexpected, b"extra")
    with pytest.raises(Refused, match="auxiliary inventory"):
        X.read_scoring_inputs(root, order, sha)
    unexpected.unlink()
    mirror = binding["order_dir"] / "unexpected.json"
    immutable_bytes(mirror, b"extra")
    with pytest.raises(Refused, match="mirror inventory"):
        X.read_scoring_inputs(root, order, sha)


def launcher_history(root, *, b_state="COMPLETE"):
    for n, stage in enumerate(("m0", "seal", "stage-a", "stage-b"), 1):
        immutable_json(root / "run/stage-outcomes" / f"{n:06d}-{stage}.json", {
            "schema": "forge-c/exp001-stage-outcome/1", "stage": stage, "sequence": n, "code_commit": "b"*40,
            "runtime_sha256": "c"*64, "profile_sha256": "d"*64,
            "outcome": {"state": b_state if stage == "stage-b" else "COMPLETE"}})


@pytest.mark.parametrize("b_state", ["COMPLETE", "INCOMPLETE"])
def test_worker_free_result_retains_endpoints_when_early_inconclusive(tmp_path, monkeypatch, b_state):
    async def run():
        ctx, manifest, stage_a, _, scorer = await fixture(tmp_path)
        manifest.update(schema=X.SAMPLE_SCHEMA, t0="2026-01-01T00:00:00Z", gpu_transform={},
                        population=[{"capture_sha256":item,"code":"ELIGIBLE"} for item in manifest["items"]],
                        m0={item:{"order":"fixture"} for item in manifest["items"]})
        immutable_json(tmp_path / "result/stage-a.json", stage_a)
        result = await X.stage_b_execute(ctx, TestPacer(), manifest, stage_a, scorer)
        immutable_json(tmp_path / "result/stage-b.json", result)
        immutable_json(tmp_path / "sample/manifest.json", manifest)
        monkeypatch.setattr(X, "read_seal", lambda *_: (manifest,"a"*64))
        launcher_history(tmp_path, b_state=b_state)
        X.result_stage(tmp_path, None)
        report = json.loads((tmp_path / "result/result.json").read_bytes())
        assert report["status"] == b_state and report["decision"] == "INCONCLUSIVE"
        assert report["et"]["n"] == 2 and report["n_A"] == 2
        assert report["efficiency"]["control"]["accepted_cases"] == 2
    asyncio.run(run())


def test_terminal_partial_stage_reports_measured_author_attempts(tmp_path, monkeypatch):
    async def run():
        ctx, manifest, stage_a, _, scorer = await fixture(tmp_path)
        manifest.update(schema=X.SAMPLE_SCHEMA, t0="2026-01-01T00:00:00Z", gpu_transform={},
                        population=[{"capture_sha256":item,"code":"ELIGIBLE"} for item in manifest["items"]],
                        m0={item:{"order":"fixture"} for item in manifest["items"]})
        immutable_json(tmp_path / "result/stage-a.json", stage_a)
        await X.execute_role(ctx, TestPacer(), item="item1", arm="control", role="author", **X.author_bindings(manifest,"item1","control"))
        immutable_json(tmp_path / "sample/manifest.json", manifest)
        monkeypatch.setattr(X, "read_seal", lambda *_: (manifest,"a"*64))
        with pytest.raises(Refused, match="RESULT_STAGE_NOT_TERMINAL"):
            X.result_stage(tmp_path, None)
        launcher_history(tmp_path, b_state="INCOMPLETE")
        X.result_stage(tmp_path, None)
        report = json.loads((tmp_path / "result/result.json").read_bytes())
        assert report["status"] == "INCOMPLETE" and report["decision"] == "INCONCLUSIVE"
        assert report["role_totals"]["control"]["author"]["reported_tokens"] == 107
        assert report["missing_prerequisites"] == ["STAGE_B_RESULT", "LAUNCH_STAGE_B"]
    asyncio.run(run())


def test_terminal_pending_send_charges_reservation_and_retains_prior_results(tmp_path):
    async def run():
        ctx, manifest, stage_a, _, _ = await fixture(tmp_path)
        for item in ("item1", "item2"):
            await X.execute_role(ctx, TestPacer(), item=item, arm="control", role="author", **X.author_bindings(manifest,item,"control"))
        ledger = X.Ledger(tmp_path)
        attempt = ledger.files("item2", "control", "author")[1]
        reserved = json.loads(attempt["RESERVED"].read_bytes())["reserved_tokens"]
        import os
        os.link(attempt["QUIESCENT"], attempt["SENT"].parent / ".publish-incomplete")
        with pytest.raises(Refused, match="LEDGER_INCOMPLETE"):
            X.check_replay_census(tmp_path, manifest, stage_a["selected"])
        unexpected = tmp_path / "ledger/zz-unregistered-case"
        unexpected.mkdir()
        with pytest.raises(Refused, match="LEDGER_INVALID"):
            X.check_replay_census(tmp_path, manifest, stage_a["selected"])
        unexpected.rmdir()
        census = []
        row = X.replay_accounting(tmp_path, manifest, stage_a["selected"], census=census)["control"]["author"]
        assert row["reported_tokens"] == 107 and row["pending_attempts"] == 1
        assert row["sent_unknown"] == 1 and row["unknown_charged_tokens"] == reserved
        assert row["unmeasured_elapsed_attempts"] == 1 and {r["state"] for r in census} == {"QUIESCENT", "SENT"}
    asyncio.run(run())


def test_terminal_partial_report_retains_inspector_truncation_and_prior_observations(tmp_path, monkeypatch):
    async def run():
        import os
        ctx, manifest, stage_a, _, scorer = await fixture(tmp_path)
        manifest.update(schema=X.SAMPLE_SCHEMA, t0="2026-01-01T00:00:00Z", gpu_transform={},
                        population=[{"capture_sha256":item,"code":"ELIGIBLE"} for item in manifest["items"]],
                        m0={item:{"order":"fixture"} for item in manifest["items"]})
        original = ctx.post
        async def post(client, route, request, deadline):
            status, reply = await original(client, route, request, deadline)
            if request["model"] == REFERENCE_MODELS["inspector"]:
                reply["choices"][0]["finish_reason"] = "length"
            return status, reply
        ctx.post = post
        immutable_json(tmp_path / "result/stage-a.json", stage_a)
        await X.stage_b_execute(ctx, TestPacer(), manifest, stage_a, scorer)
        # Model reply was fully recorded but the score publication did not finish.
        score = tmp_path / "scores/item1/control.json"
        os.link(score, score.parent / ".publish-score")
        # A later lifetime receipt was interrupted before any send in that lifetime.
        lifetime = tmp_path / "ledger/lifetimes/2.json"
        immutable_json(lifetime, {"k":2})
        os.link(lifetime, lifetime.parent / ".publish-lifetime")
        immutable_json(tmp_path / "sample/manifest.json", manifest)
        monkeypatch.setattr(X, "read_seal", lambda *_: (manifest,"a"*64))
        launcher_history(tmp_path, b_state="INCOMPLETE")
        X.result_stage(tmp_path, None)
        report = json.loads((tmp_path / "result/result.json").read_bytes())
        assert report["status"] == "INCOMPLETE" and report["items"]["item1"]["control"]["accepted"] is None
        assert report["items"]["item1"]["control"]["inspector"]["finish_reason"] == "length"
        assert report["truncation"]["control"]["inspector"] == 2 and report["lifetimes"] == []
    asyncio.run(run())
