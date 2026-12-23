"""EXP-001 stage B amendment (exp001-stage-b-amendment.md): nested Author-first phase, the futility rule, no route from
a futility stop to BETTER, resume, complete accounting, and the unchanged protocol without the amendment. Model-free."""
import asyncio
import base64
import hashlib
import json
import math
from contextlib import nullcontext

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo import exp001_replay_launcher as L
from forge_factory.afo.durable import Refused, canonical, digest, immutable_json
from forge_factory.lrtx.compute_profile import REFERENCE_MODELS
from test_exp001_replay_launcher import Fake, commit_empty, cpu_profile, prepared, private_root

SHA = "a" * 64
AUTHOR, INSPECTOR = REFERENCE_MODELS["author"], REFERENCE_MODELS["inspector"]


class TestPacer:
    __test__ = False
    work = staticmethod(nullcontext)


def population(counts):
    return [{"capture_sha256": hashlib.sha256(f"{name}/{n}".encode()).hexdigest(), "code": "ELIGIBLE", "stratum": name}
            for name, count in counts.items() for n in range(count)]


COUNTS = {"r24|T1|CLEAR": 14, "r24|T1|HOLD": 21, "r24|T2|CLEAR": 16, "r24|T2|HOLD": 17, "r24|T3|CLEAR": 8,
          "r24|T3|HOLD": 26, "r25|T2|CLEAR": 1, "r25|T3|HOLD": 1}


def sets(counts=COUNTS, seed="0" * 64):
    rows = population(counts)
    out = X.allocate([{**row, "rank": X.rank_key(bytes.fromhex(seed), row["capture_sha256"])} for row in rows])
    return {"population": rows, "nonce": seed, **{key: out[key] for key in ("A6", "B24", "B32")}}


# --- nested selection -------------------------------------------------------------------------------------------


def test_phase1_is_the_same_allocation_at_16_nested_in_b24_and_in_b24_order():
    for n in range(20):
        manifest = sets(seed=f"{n:064x}")
        phase1 = X.phase1_selection(manifest)
        assert len(phase1) == 16 and phase1 == [item for item in manifest["B24"] if item in phase1]
        assert not set(phase1) & set(manifest["A6"])
        stratum = {row["capture_sha256"]: row["stratum"] for row in manifest["population"]}
        assert {stratum[item] for item in phase1} == set(COUNTS)
        for name in COUNTS:  # within a stratum the best sealed ranks, as in B24
            b24 = [item for item in manifest["B24"] if stratum[item] == name]
            mine = [item for item in phase1 if stratum[item] == name]
            assert mine == b24[:len(mine)]


def test_phase1_refuses_a_non_nested_allocation():
    manifest = sets()
    manifest["B24"] = [item for item in manifest["B24"] if item != X.phase1_selection(manifest)[0]]
    with pytest.raises(Refused, match="STAGE_B_AMENDMENT_INVALID"):
        X.phase1_selection(manifest)


def test_default_allocation_is_unchanged():
    rows = [{**row, "rank": X.rank_key(bytes(32), row["capture_sha256"])} for row in population(COUNTS)]
    assert X.allocate(rows) == X.allocate(rows, 24) and len(X.allocate(rows)["B24"]) == 24
    with pytest.raises(Refused, match="NOT_FEASIBLE_ON_REPLAY"):
        X.allocate(rows[:23])


# --- the futility rule ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("upper,outcome", [
    (X.LN_BETTER, "FUTILITY_STOP"), (math.nextafter(X.LN_BETTER, 0), "FUTILITY_STOP"),
    (math.nextafter(X.LN_BETTER, -1), "CONTINUE"), (0.0, "FUTILITY_STOP"), (0.5, "FUTILITY_STOP"), (-0.5, "CONTINUE"),
    (float("nan"), "FUTILITY_STOP")])
def test_futility_rule_at_and_around_the_threshold(upper, outcome):
    assert X.phase1_decision({"upper": upper}) == outcome


def test_futility_rule_without_an_interval_stops():
    assert X.phase1_decision(None) == "FUTILITY_STOP"


# --- execution --------------------------------------------------------------------------------------------------


class Scorer:
    def __init__(self, trace):
        self.trace, self.g = trace, {}
        self.body = X.synthetic_capture()["request"]
        self.body["model"] = INSPECTOR

    def author(self, item, arm, outcome):
        self.trace.append(("G", item, arm))
        if self.g.get((item, arm)) == "REVISE":
            return {"g": "REVISE", "g_issues": ["FIXTURE"], "render_rate": 0.0}
        return {"g": "VALID", "g_issues": [], "render_rate": 1.0, "row_sha256": SHA, "item": {"example": "same"}}

    def inspector(self, item, rendered, *, reply=None, finish_reason=None):
        out = {"input_hash": "b" * 64, "body": json.dumps(self.body)}
        if reply is not None:
            out.update(parse_ok=True, verify_errors=[], rows=[{"status": "PASS"} for _ in range(12)])
        return out


class Case:
    """A 24-case stage B whose variant Author uses `ratio(index)` times the control tokens."""

    def __init__(self, root, monkeypatch, ratio, *, finish=lambda item, arm: "stop"):
        self.root, self.trace, self.posted = root, [], 0
        manifest = sets()
        names = {}
        workers = X.FakeWorkers(dict(REFERENCE_MODELS))
        manifest["items"] = {}
        for index, item in enumerate(manifest["B24"]):
            arms = {}
            for arm in ("control", "variant"):
                request = X.synthetic_capture()["request"]
                request["messages"][1]["content"] += f"\n{item}|{arm}"
                body = json.dumps(request).encode()
                transformed, _, sha = asyncio.run(X.transform(workers, None, body, X.C_A_MIN, measure=X.fake_measure()))
                arms[arm] = {"body_b64": base64.b64encode(body).decode(), "transformed_sha256": sha,
                             "max_tokens": transformed["max_tokens"]}
                names[f"{item}|{arm}"] = (item, arm, 10000 if arm == "control" else round(10000 * ratio(index)))
            manifest["items"][item] = {**arms, "arm_first": "variant" if index % 2 else "control"}
        manifest.update(schema=X.SAMPLE_SCHEMA, t0="2026-01-01T00:00:00Z", gpu_transform={}, stage_a_reduced=True,  # no A6 ledger here
                        C_A=X.C_A_MIN, C_I=X.C_I, m0={row["capture_sha256"]: {} for row in manifest["population"]})
        self.manifest, self.names = manifest, names
        self.stage_a = {"status": "READY", "selected": manifest["B24"], "control_truncation": 0.0,
                        "aa_interval": {"lower": -0.1, "upper": 0.1}}
        self.scorer = Scorer(self.trace)
        self.phase1 = X.phase1_selection(manifest)
        self.amendment = {"manifest_sha256": SHA, "phase1": self.phase1, "receipt_sha256": "e" * 64,
                          "decision_sha256": "f" * 64, "protocol_sha256": "1" * 64, "prior_code": "b" * 40,
                          "r_code": "c" * 40, "futility": {"endpoint": "E-T", "continue_if_upper_below": X.LN_BETTER}}
        self.stop_after = None

        async def post(client, route, request, deadline):
            if self.stop_after is not None and self.posted >= self.stop_after:
                raise KeyboardInterrupt  # the process ends between SENT and a terminal record
            self.posted += 1
            tokens, reason = 50, "stop"
            if request["model"] == AUTHOR:
                item, arm, tokens = names[request["messages"][1]["content"].rpartition("\n")[2]]
                reason = finish(item, arm)
                self.trace.append(("AUTHOR", item, arm))
            else:
                self.trace.append(("INSPECTOR",))
            return 200, {"choices": [{"message": {"content": "fixture"}, "finish_reason": reason}],
                         "usage": {"prompt_tokens": 100, "completion_tokens": tokens}}

        self.post = post
        monkeypatch.setattr(X, "verify_stage_a_selection", lambda *_: self.stage_a)
        monkeypatch.setattr(X, "read_seal", lambda *_: (manifest, SHA))
        immutable_json(root / "sample/manifest.json", {"fixture": True})
        immutable_json(root / "result/stage-a.json", {"fixture": True})

    def context(self, lifetime=1):
        return X.SendContext(root=self.root, workers=X.FakeWorkers(dict(REFERENCE_MODELS)), client=None,
                             manifest_sha256=SHA, lifetime=lifetime, current_instance=lambda: {"instance": lifetime},
                             measure=X.fake_measure(), authority=lambda: None, post=self.post)

    def run(self, lifetime=1, amended=True):
        return asyncio.run(X.stage_b_execute(self.context(lifetime), TestPacer(), self.manifest, self.stage_a, self.scorer,
                                             self.amendment if amended else None))

    def result(self, monkeypatch, amended=True):
        monkeypatch.setattr(X, "approved_stage_b_amendment", lambda root: self.amendment if amended else None)
        for n, stage in enumerate(("m0", "seal", "stage-a", "stage-b"), 1):
            immutable_json(self.root / "run/stage-outcomes" / f"{n:06d}-{stage}.json", {
                "schema": "forge-c/exp001-stage-outcome/1", "stage": stage, "sequence": n, "code_commit": "b" * 40,
                "runtime_sha256": "c" * 64, "profile_sha256": "d" * 64, "outcome": {"state": "COMPLETE"}})
        X.result_stage(self.root, None)
        return json.loads((self.root / "result/result.json").read_bytes())

    def kinds(self):
        return [entry[0] for entry in self.trace]


NOISE = (0.97, 1.0, 1.03)


def no_saving(index):
    return 0.98 * NOISE[index % 3]


def saving(index):
    return 0.75 * NOISE[index % 3]


def test_futility_stop_sends_no_inspector_and_settles_as_inconclusive(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, no_saving)
    out = case.run()
    assert out["status"] == "FUTILITY_STOP" and "INSPECTOR" not in case.kinds()
    assert [entry[1] for entry in case.trace if entry[0] == "AUTHOR"] == [item for item in case.phase1 for _ in "cv"]
    assert case.kinds().count("G") == 32
    for item in case.phase1:  # the registered seeded arm order
        arms = [entry[2] for entry in case.trace if entry[0] == "AUTHOR" and entry[1] == item]
        assert arms[0] == case.manifest["items"][item]["arm_first"]
    immutable_json(tmp_path / "result/stage-b.json", out)
    report = case.result(monkeypatch)
    assert (report["status"], report["decision"], report["rule"]) == ("COMPLETE", "INCONCLUSIVE", "F1")
    assert report["conclusion"] == "NO_DEMONSTRATED_EFFICIENCY_GAIN" and report["recommendation"] == "KEEP_CURRENT_INSTRUCTION"
    assert report["et"]["n"] == 16 and report["sampled"] == 16 and report["acceptance"] == "DESCRIPTIVE_ONLY"
    assert report["uninspected_pairs"] == 16 and "newcombe" not in report and "mcnemar_p" not in report
    assert report["role_totals"]["variant"]["author"]["sent_measured"] == 16
    assert report["efficiency"]["variant"]["charged_tokens_per_accepted_case"] is None
    assert report["stage_b_amendment"]["phase1"] == case.phase1 and "3-B2" in report["not_assessed"]
    assert any("not evidence that the two" in line for line in report["limitations"])


def test_a_shown_saving_continues_to_the_unchanged_registered_stage(tmp_path, monkeypatch):
    case = Case(tmp_path / "amended", monkeypatch, saving)
    out = case.run()
    first = case.kinds().index("INSPECTOR")
    assert case.kinds()[:first].count("AUTHOR") == 32
    assert out["status"] == "COMPLETE" and out["selected"] == case.manifest["B24"]
    assert case.kinds().count("AUTHOR") == 48 and case.kinds().count("INSPECTOR") == 48
    plain = Case(tmp_path / "plain", monkeypatch, saving)
    registered = plain.run(amended=False)
    strip = {"total_ms"}
    def same(result):
        return json.loads(json.dumps(result), object_hook=lambda row: {k: v for k, v in row.items() if k not in strip})
    assert same(registered) == same(out)
    assert not (plain.root / "result/stage-b-phase1.json").exists()
    monkeypatch.setattr(X, "verify_stage_a_selection", lambda *_: case.stage_a)
    immutable_json(case.root / "result/stage-b.json", out)
    report = case.result(monkeypatch)
    assert (report["decision"], report["rule"]) == ("BETTER", "3-B1") and report["et"]["n"] == 24
    immutable_json(plain.root / "result/stage-b.json", registered)
    original = plain.result(monkeypatch, amended=False)
    assert (original["decision"], original["rule"]) == ("BETTER", "3-B1") and "stage_b_amendment" not in original
    assert set(report) - set(original) == {"stage_b_amendment", "limitations"}
    assert report["stage_b_amendment"]["gate_differences"] == []


@pytest.mark.parametrize("failing_call", [3, 40])  # phase 1 runs G 32 times, then the registered loop runs it again
def test_one_transient_gate_failure_keeps_the_registered_outcome(tmp_path, monkeypatch, failing_call):
    case = Case(tmp_path, monkeypatch, saving)
    original, calls = case.scorer.author, []

    def flaky(item, arm, outcome):
        calls.append((item, arm))
        if len(calls) == failing_call:
            raise Refused("BUNDLE_UNREBUILDABLE", "harness")
        return original(item, arm, outcome)

    case.scorer.author = flaky
    immutable_json(tmp_path / "result/stage-b.json", case.run())
    report = case.result(monkeypatch)
    assert (report["status"], report["decision"], report["rule"]) == ("COMPLETE", "BETTER", "3-B1")
    assert report["reconstruction_failed_pairs"] == (failing_call > 32)
    assert report["stage_b_amendment"]["gate_differences"] == ["/".join(calls[failing_call - 1])]


def test_no_route_from_a_futility_stop_to_better(tmp_path, monkeypatch):
    """Even with a planted favourable `decide`, complete favourable scores, or a rewritten stage B record."""
    case = Case(tmp_path, monkeypatch, no_saving)
    case.run(amended=False)  # every one of the 24 cases inspected and accepted before the amendment
    full = json.loads((tmp_path / "scores" / case.phase1[0] / "control.json").read_bytes())
    assert full["score"]["accepted"] is True
    out = case.run(lifetime=2)
    assert out["status"] == "FUTILITY_STOP"
    monkeypatch.setattr(X, "decide", lambda **_: {"decision": "BETTER", "rule": "3-B1"})
    immutable_json(tmp_path / "result/stage-b.json", out)
    report = case.result(monkeypatch)
    assert (report["decision"], report["rule"]) == ("INCONCLUSIVE", "F1") and report["n_A"] == 16
    assert report["uninspected_pairs"] == 0
    assert report["role_totals"]["variant"]["inspector"]["sent_measured"] == 24  # all sent work is still charged


def test_a_futility_stop_cannot_be_replaced_by_a_complete_stage_b_record(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, no_saving)
    registered = case.run(amended=False)
    case.run(lifetime=2)
    immutable_json(tmp_path / "result/stage-b.json", registered)
    with pytest.raises(X.StageStop):
        case.result(monkeypatch)
    report = json.loads((tmp_path / "result/result.json").read_bytes())
    assert report["decision"] == "INCONCLUSIVE" and report["status"] == "INVALID"
    assert report["stage_b_amendment"]["phase1"] == case.phase1 and report["limitations"] == X.STAGE_B_AMENDMENT_LIMITATIONS


def test_a_cut_phase1_publication_is_finished_on_relaunch_and_incomplete_until_then(tmp_path, monkeypatch):
    import os

    case = Case(tmp_path, monkeypatch, no_saving)
    out = case.run()
    path = tmp_path / "result/stage-b-phase1.json"
    raw = path.read_bytes()
    os.link(path, path.parent / ".publish-cut")
    with pytest.raises(Refused, match="LEDGER_INCOMPLETE"):
        X.verify_phase1(tmp_path, case.manifest, SHA, case.stage_a, case.amendment)
    assert case.run(lifetime=2) == out and path.read_bytes() == raw and path.stat().st_nlink == 1
    immutable_json(tmp_path / "result/stage-b.json", out)
    assert case.result(monkeypatch)["rule"] == "F1"


@pytest.mark.parametrize("change", ["outcome", "et", "author", "missing"])
def test_a_changed_phase1_record_is_refused(tmp_path, monkeypatch, change):
    case = Case(tmp_path, monkeypatch, no_saving)
    case.run()
    path = tmp_path / "result/stage-b-phase1.json"
    record = json.loads(path.read_bytes())
    path.unlink()
    if change == "missing":
        with pytest.raises((Refused, OSError)):
            X.verify_phase1(tmp_path, case.manifest, SHA, case.stage_a, case.amendment)
        return
    if change == "outcome":
        record["outcome"] = "CONTINUE"
    elif change == "et":
        record["et"]["upper"] = -0.5
    else:
        record["items"][case.phase1[3]]["variant"]["author"]["output_tokens"] = 10
    immutable_json(path, record)
    with pytest.raises(Refused, match="STAGE_B_PHASE1_CHANGED"):
        case.run(lifetime=2)


def test_resume_keeps_earlier_work_and_settles_an_interrupted_inspection(tmp_path, monkeypatch):
    """The live campaign: case 1 scored, case 2 with both Authors and an Inspector attempt left open."""
    case = Case(tmp_path, monkeypatch, no_saving)
    case.stop_after = 6 + 1  # case 1 complete (4), case 2 Authors (2), its first Inspector (1), then the second is cut
    with pytest.raises(KeyboardInterrupt):
        case.run(amended=False)
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    second = case.manifest["B24"][1]
    last = "control" if case.manifest["items"][second]["arm_first"] == "variant" else "variant"
    assert set(X.Ledger(tmp_path).files(second, last, "inspector")[1]) == {"RESERVED", "SENT"}
    case.stop_after = None
    case.trace.clear()
    out = case.run(lifetime=2)
    assert case.kinds().count("AUTHOR") == 28  # 14 new cases; nothing is resampled
    assert all(path.read_bytes() == raw for path, raw in before.items())
    assert "UNKNOWN" in X.Ledger(tmp_path).files(second, last, "inspector")[1]
    immutable_json(tmp_path / "result/stage-b.json", out)
    report = case.result(monkeypatch)
    assert report["rule"] == "F1" and report["status"] == "COMPLETE" and report["n_A"] == 1
    totals = report["role_totals"]
    assert totals["control"]["inspector"]["sent_measured"] + totals["variant"]["inspector"]["sent_measured"] == 3
    assert totals[last]["inspector"]["sent_unknown"] == 1 and totals[last]["inspector"]["pending_attempts"] == 0
    assert case.run(lifetime=3) == out and case.kinds().count("AUTHOR") == 28


def test_interrupted_phase1_resumes_without_resampling(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, no_saving)
    case.stop_after = 9
    with pytest.raises(KeyboardInterrupt):
        case.run()
    assert not (tmp_path / "result/stage-b-phase1.json").exists()
    case.stop_after = None
    assert case.run(lifetime=2)["status"] == "FUTILITY_STOP"
    assert case.kinds().count("AUTHOR") == 32
    assert X.verify_phase1(tmp_path, case.manifest, SHA, case.stage_a, case.amendment)["et"]["n"] == 16


def test_an_author_reply_outside_phase1_stays_in_the_accounting(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, no_saving)
    extra = next(item for item in case.manifest["B24"] if item not in case.phase1)
    asyncio.run(X.execute_role(case.context(), TestPacer(), item=extra, arm="control", role="author",
                               **X.author_bindings(case.manifest, extra, "control")))
    out = case.run(lifetime=2)
    immutable_json(tmp_path / "result/stage-b.json", out)
    report = case.result(monkeypatch)
    assert report["role_totals"]["control"]["author"]["sent_measured"] == 17
    assert report["et"]["n"] == 16 and extra not in report["items"]
    assert any(row["item"] == extra for row in report["attempt_census"])


def test_truncated_pair_and_gate_refusal_are_counted_as_registered(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, no_saving)
    cut, revised = case.phase1[0], case.phase1[1]
    case = Case(tmp_path / "x", monkeypatch, no_saving, finish=lambda item, arm: "length" if (item, arm) == (cut, "variant") else "stop")
    case.scorer.g = {(revised, "control"): "REVISE", (revised, "variant"): "REVISE"}
    out = case.run()
    immutable_json(case.root / "result/stage-b.json", out)
    report = case.result(monkeypatch)
    assert report["et"]["n"] == 15 and report["truncated_author_pairs"]["variant_only"] == 1
    assert report["g_valid_by_arm"] == {"control": 15, "variant": 15} and report["n_A"] == 1 and report["d"] == 1
    assert report["uninspected_pairs"] == 15 and report["rule"] == "F1"


@pytest.mark.parametrize("change", ["manifest", "phase1", "stage_a"])
def test_the_plan_must_match_the_sealed_sample_and_stage_a(tmp_path, monkeypatch, change):
    case = Case(tmp_path, monkeypatch, no_saving)
    if change == "manifest":
        case.amendment["manifest_sha256"] = "0" * 64
    elif change == "phase1":
        case.amendment["phase1"] = list(reversed(case.phase1))
    else:
        case.stage_a = {**case.stage_a, "selected": case.manifest["B32"]}
    with pytest.raises(Refused, match="STAGE_B_AMENDMENT_INVALID"):
        case.run()
    assert not case.trace


# --- the binding ------------------------------------------------------------------------------------------------


@pytest.fixture
def bound(tmp_path, monkeypatch):
    base, root = private_root(tmp_path)
    code = root / "code"
    decision = code / "evidence/egm-hierarchical-mape-k/exp001-replay/stage-b-amendment-20261223.json"
    protocol = code / X.STAGE_B_AMENDMENT_PROTOCOL
    for path in (decision, protocol):
        path.parent.mkdir(parents=True)
    protocol.write_text("amendment")
    monkeypatch.setattr(X, "STAGE_B_AMENDMENT_DECISION", decision)
    immutable_json(root / "run/retrospective-registration.json", {"fixture": True})
    immutable_json(root / "run/code.json", {"commit": "b" * 40})
    record = {"schema": X.STAGE_B_AMENDMENT_SCHEMA, "root": str(root), "owner_approval_ref": "fixture", "decision": "fixture",
              "prior_code": "b" * 40, "manifest_sha256": SHA, "protocol_sha256": X.sha256_file(protocol),
              "registration_sha256": X.sha256_file(root / "run/retrospective-registration.json"),
              "phase1": [f"{n:064x}" for n in range(16)],
              "futility": {"endpoint": "E-T", "continue_if_upper_below": X.LN_BETTER}, "scope": X.STAGE_B_AMENDMENT_SCOPE}

    def write(changes=None, receipt=None, r_code="c" * 40):
        decision.write_bytes(canonical({**record, **(changes or {})}))
        path = root / "run/stage-b-amendment.json"
        path.unlink(missing_ok=True)
        immutable_json(path, {"schema": X.STAGE_B_AMENDMENT_SCHEMA, "root": str(root), "prior_code": "b" * 40, "r_code": r_code,
                              "decision_sha256": hashlib.sha256(decision.read_bytes()).hexdigest(), **(receipt or {})})
    write()
    return root, decision, protocol, write


def test_binding_and_defaults(bound, tmp_path, monkeypatch):
    root, decision, _, _ = bound
    amendment = X.approved_stage_b_amendment(root)
    assert amendment["r_code"] == "c" * 40 and amendment["phase1"]
    assert X.approved_stage_b_amendment(tmp_path / "other") is None
    seen = []
    assert X.driver_checkout(root, lambda repo, commit: seen.append(commit)) == "c" * 40 and seen == ["c" * 40]
    monkeypatch.setattr(X, "STAGE_B_AMENDMENT_DECISION", tmp_path / "absent.json")
    with pytest.raises(Refused, match="STAGE_B_AMENDMENT_INVALID"):
        X.approved_stage_b_amendment(root)
    (root / "run/stage-b-amendment.json").unlink()
    assert X.approved_stage_b_amendment(root) is None
    assert X.driver_checkout(root, lambda repo, commit: None) == "b" * 40


@pytest.mark.parametrize("change", ["threshold", "phase1", "scope", "prior", "extra", "protocol", "registration", "receipt",
                                    "same-code", "receipt-mode", "receipt-missing", "decision-bytes"])
def test_a_changed_binding_is_refused(bound, change):
    root, decision, protocol, write = bound
    if change == "threshold":
        write({"futility": {"endpoint": "E-T", "continue_if_upper_below": 0.0}})
    elif change == "phase1":
        write({"phase1": ["0" * 64] * 16})
    elif change == "scope":
        write({"scope": "ANY"})
    elif change == "prior":
        write({"prior_code": "d" * 40}, {"prior_code": "d" * 40})
    elif change == "extra":
        write({"margin": 0.2})
    elif change == "protocol":
        protocol.write_text("changed")
    elif change == "registration":
        write({"registration_sha256": "0" * 64})
    elif change == "receipt":
        write(None, {"decision_sha256": "0" * 64})
    elif change == "same-code":
        write(r_code="b" * 40)
    elif change == "receipt-mode":
        (root / "run/stage-b-amendment.json").chmod(0o600)
    elif change == "receipt-missing":
        (root / "run/stage-b-amendment.json").unlink()
    else:
        decision.write_bytes(decision.read_bytes() + b" ")
    with pytest.raises(Refused, match="POPULATION_OBJECT_CHANGED|PRODUCTION_READ_REFUSED|STAGE_B_AMENDMENT_INVALID"):
        X.approved_stage_b_amendment(root)


def outcome(root, n, stage, commit, profile="d"):
    immutable_json(root / "run/stage-outcomes" / f"{n:06d}-{stage}.json", {
        "schema": "forge-c/exp001-stage-outcome/1", "stage": stage, "sequence": n, "code_commit": commit,
        "runtime_sha256": "c" * 64, "profile_sha256": profile * 64, "outcome": {"state": "INCOMPLETE" if n == 4 else "COMPLETE"}})


def test_only_the_amended_commit_continues_the_outcome_history(bound):
    root, _, _, _ = bound
    for n, stage in enumerate(("m0", "seal", "stage-a", "stage-b"), 1):
        outcome(root, n, stage, "b" * 40)
    outcome(root, 5, "stage-b", "c" * 40)
    rows = X.terminal_launch_outcomes(root)
    assert [row["outcome"]["state"] for row in rows][-2:] == ["INCOMPLETE", "COMPLETE"]
    X.require_completed_stages(root, ("m0", "seal", "stage-a", "stage-b"))
    outcome(root, 6, "stage-b", "b" * 40)  # back to the old code
    with pytest.raises(Refused, match="REPLAY_STAGE_OUTCOME_CHANGED"):
        X.terminal_launch_outcomes(root)


@pytest.mark.parametrize("stage,commit,profile", [("stage-a", "c", "d"), ("stage-b", "e", "d"), ("stage-b", "c", "e")])
def test_other_history_changes_stay_refused(bound, stage, commit, profile):
    root, _, _, _ = bound
    outcome(root, 1, "m0", "b" * 40)
    outcome(root, 2, stage, commit * 40, profile)
    with pytest.raises(Refused, match="REPLAY_STAGE_OUTCOME_CHANGED"):
        X.terminal_launch_outcomes(root)


def test_launcher_runs_only_stage_b_or_result_on_the_named_commit(bound, monkeypatch):
    import subprocess

    root, _, _, write = bound
    kw = prepared(root)
    clone = root.parent / "code"
    head = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    monkeypatch.setattr(X, "ENABLED_STAGES", frozenset(X.MODEL_STAGES))
    profile = {**cpu_profile(root), "_sha256": SHA}
    write(r_code=head)
    fake = Fake(root)
    out = L.launch_recorded(root, clone, "stage-b", profile, prim=fake.prim(), python="/py", **kw)
    assert out["state"] == "COMPLETE" and json.loads((root / "run/code.json").read_bytes()) == {"commit": "b" * 40}
    with pytest.raises(Refused, match="STAGE_B_AMENDMENT_VENUE_INVALID"):
        L.launch_recorded(root, clone, "stage-a", profile, prim=fake.prim(), python="/py", **kw)
    commit_empty(clone)
    with pytest.raises(Refused, match="STAGE_B_AMENDMENT_VENUE_INVALID"):
        L.launch_recorded(root, clone, "stage-b", profile, prim=fake.prim(), python="/py", **kw)
    assert len(list((root / "run/stage-outcomes").glob("*.json"))) == 1


def test_digest_of_the_phase1_record_is_the_file_digest(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, no_saving)
    out = case.run()
    path = tmp_path / "result/stage-b-phase1.json"
    assert out["phase1_sha256"] == X.sha256_file(path) == digest(json.loads(path.read_bytes()))
