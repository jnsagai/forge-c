"""Retrospective sample builder model-free qualification with exact frozen inputs."""
import asyncio
import base64
import hashlib
import json
import shutil
from datetime import datetime, timezone

import pytest

from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, digest, immutable_json
from forge_factory.lrtx.swe3_tasks import identity
from test_exp001_replay_population_freeze import retrospective_fixture, write


INSTRUCTION = "Specify {op} for the downstream unit-test author. Use typed clauses. Write requirements in EARS form."
VARIANT = "Specify {op} for its unit-test author. Use typed clauses for every obligation. Write EARS items."


def build_m0(tmp_path, n=36, *, preseal_failure=False, missing_item=False):
    root, state, registration = retrospective_fixture(tmp_path)
    orders = registration["orders"]
    records = {}
    measures = X.FakeSealMeasures()
    for j, order in enumerate(orders):
        detail = state / "workorders" / order / "detailed-design"
        captures = state / "model-exchanges/structured" / order / "SWE.3"
        shutil.rmtree(captures)
        shutil.rmtree(detail / "tasks")
        t0 = registration["cutoffs"][order]["at"]
        rows, items = [], []
        for i in range(j, n, 2):
            op = f"Op{i}"
            capture = X.synthetic_capture(op, INSTRUCTION.format(op=op))
            capture.update(work_order=order, phase="SWE.3", at=t0, input_hash=hashlib.sha256(op.encode()).hexdigest())
            capture["request"]["messages"][1]["content"] += "p" * (30 * i)
            capture["reply"]["text"] = json.dumps({"items": []})
            name = f"c{i:03d}.json"
            path = write(captures / name, capture)
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            key = hashlib.sha256(("note-" + op).encode()).hexdigest()
            note = {"task": capture["task"], "role": "swe3-author", "key": key, "attempt": 1,
                    "at": t0, "packet": capture["input_hash"], "result": "VALID", "issues": []}
            write(detail / "tasks" / capture["task"] / f"{key}.visit-1.json", note)
            spec = f"USPEC-LL-01-{i+1:02d}001"
            target_name = f"i{i:03d}.json"
            target_item = {"operation": op}
            target_content = f"SOURCE E01 (sha256 {'a' * 12}):" + chr(10) + spec + chr(10) + json.dumps(target_item)
            target = {"work_order": order, "phase": "SWE.3", "at": t0, "role": "swe3-inspector",
                      "task": f"inspect-{spec}-1",
                      "request": {"model": "qwen3.8:27b-q8_0", "messages":
                                  [{"role": "system", "content": "s"}, {"role": "user", "content": target_content}]},
                      "reply": {"text": "{}", "usage": {"completion_tokens": 100}}}
            target_path = write(captures / target_name, target)
            if i in (0, 1):
                task = f"inspect-{spec}-91"
                receipt = {"task": task, "role": "swe3-inspector", "key": key, "at": t0,
                           "answer": {"IQ-01": {"status": "FINDING"}}}
                write(detail / "tasks" / task / (key + ".json"), {**receipt, "receipt_sha256": identity(receipt)})
            control = json.dumps(capture["request"]).encode()
            span = X.instruction_span(control, op, INSTRUCTION.format(op=op))
            variant, span_v = X.variant_body(control, span, VARIANT.format(op=op))
            _, fit, _ = asyncio.run(measures.transform(control, X.C_A_MIN))
            _, fit_i, _ = asyncio.run(measures.transform(json.dumps(target["request"]).encode(), X.C_I))
            item = {"schema": X.M0_SCHEMA, "capture_sha256": sha, "file": name, "op": op, "code": "ELIGIBLE",
                    "measured_input": fit["input_tokens"],
                    "answer_only_tokens": asyncio.run(measures.answer_tokens(capture["reply"]["text"])),
                    "answer_only_text_sha256": hashlib.sha256(capture["reply"]["text"].encode()).hexdigest(),
                    "r1_verified": True, "r6_verified": True, "span_c": list(span), "span_v": list(span_v),
                    "note_sha256": digest(note), "variant_body_sha256": hashlib.sha256(variant).hexdigest(),
                    "variant_body_b64": base64.b64encode(variant).decode(),
                    "h9": {"spec": spec, "file": target_name, "at": t0,
                           "capture_sha256": hashlib.sha256(target_path.read_bytes()).hexdigest(),
                           "completion_tokens": 100, "rendered_shape_sha256": digest(target_item),
                           "measured_input": fit_i["input_tokens"]}}
            if not (missing_item and i == n-1):
                immutable_json(root / "m0" / order / f"{sha}.json", item)
            rows.append({"capture_sha256": sha, "file": name, "code": "ELIGIBLE"})
            items.append({"capture_sha256": sha, "code": "ELIGIBLE"})
        records[order] = {"order": order, "t0": t0, "chain": {"revision": registration["revisions"][order]["rp"]},
                          "rv": registration["revisions"][order]["rv"], "population": rows,
                          "codes": {"ELIGIBLE": len(rows)}, "items": items}
    frozen = X.freeze_population_inputs(root, orders, state, orders[0], registration["variant_record_sha256"],
                                       registration=registration, now=datetime(2026, 12, 20, 4, tzinfo=timezone.utc))
    for order, record in records.items():
        record.update(X.retrospective_provenance(registration), population_freeze_seal=frozen["seal"])
        if order == orders[0]:
            first = record["population"][0]["capture_sha256"]
            if preseal_failure:
                record["preseal"] = {"code": "R1_PRESEAL_FAILED", "capture_sha256": first}
            else:
                record["preseal_proof"] = {"capture_sha256": first, "r1_verified": True, "r6_verified": True}
        immutable_json(root / "m0" / f"{order}.json", record)
    shutil.rmtree(state)
    return root, registration


def build(root, registration):
    def gpu(order, bodies):
        return {"profile": "fixture", "profile_sha256": "a" * 64,
                "items": {sha: {"gpu_max_tokens": 8192, "reasoning_effort": "medium",
                                "gpu_transformed_sha256": "f" * 64} for sha in bodies}}
    return asyncio.run(X.build_seal(root, registration["orders"], variant_record=X.registered_variant_record(registration),
                                    registration=registration, measures=X.FakeSealMeasures(), gpu=gpu))


def test_retrospective_sample_seals_and_counts_frozen_holds(tmp_path):
    root, registration = build_m0(tmp_path)
    manifest = build(root, registration)
    assert manifest["schema"] == X.RETROSPECTIVE_SAMPLE_SCHEMA
    assert manifest["historical_cutoffs"] == registration["cutoffs"]
    assert manifest["registration_sha256"] == digest(registration)
    assert manifest["population_digest"] == "c3e6a418870dccad72dce3b248274e1776485a31529451a1bc5a9a344d21fce9"
    assert manifest["nonce"] == "8d4299cedc9019e0893d8b4ceee78cc779f977212b668184675fd4bf3909112f"
    assert digest({k: manifest[k] for k in ("A6", "B24", "B32")}) == "77082978ab0c3b85b2b912802f841eb7610b61c5ddedf0aff88be045132791ba"
    assert len(manifest["B24"]) == 24 and len(manifest["A6"]) == 6 and len(manifest["B32"]) == 30
    assert len([row for row in manifest["m0"].values() if row["hold"]]) == 2
    assert set(manifest["items"]) == set(manifest["A6"]) | set(manifest["B32"])
    assert manifest == build(root, registration)
    sha = X.seal(root, manifest)
    assert X.read_seal(root, sha)[0] == manifest


def test_retrospective_shortage_keeps_provenance(tmp_path):
    root, registration = build_m0(tmp_path, n=22)
    with pytest.raises(X.NotFeasible, match="NOT_FEASIBLE_ON_REPLAY") as exc:
        build(root, registration)
    assert exc.value.summary["schema"] == X.RETROSPECTIVE_RESULT_SCHEMA
    assert exc.value.summary["historical_cutoffs"] == registration["cutoffs"]
    assert exc.value.summary["eligible"] == 22
    assert sum(exc.value.summary["per_stratum"].values()) == 22


def test_retrospective_preseal_failure_preserves_provenance(tmp_path):
    root, registration = build_m0(tmp_path, n=22, preseal_failure=True)
    with pytest.raises(X.NotFeasible, match="R1_PRESEAL_FAILED") as exc:
        build(root, registration)
    assert exc.value.summary["registration_sha256"] == digest(registration)
    assert not (root / "sample/manifest.json").exists()


def test_retrospective_missing_m0_item_refuses_seal(tmp_path):
    root, registration = build_m0(tmp_path, missing_item=True)
    with pytest.raises(Refused):
        build(root, registration)
    assert not (root / "sample/manifest.json").exists()

def test_seal_stage_is_registered_but_disabled():
    assert X.STAGE_RUNNERS["seal"] is X.seal_stage
    with pytest.raises(Refused, match="EXP001_STAGE_NOT_ENABLED"):
        X.stage_gate("seal")


def test_active_seal_checks_guard_before_loading_and_publishes(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager

    root, registration = build_m0(tmp_path)
    events = []
    variant_record = X.registered_variant_record(registration)
    fake = X.FakeSealMeasures()

    class Client:
        async def post(self, url, json):
            assert url == "/tokenize"
            return self

        def raise_for_status(self):
            pass

        def json(self):
            return {"tokens": [1, 2, 3]}

    class Workers:
        processes = {}
        instance = {}
        models = {"author": "author"}

        @asynccontextmanager
        async def running(self):
            assert "preflight" in events and "check" in events
            events.append("load")
            yield
            events.append("teardown")

    class Guard:
        def __init__(self, *args, **kwargs):
            self.monitor = None
            self.proc = tmp_path
            self.cgroup = None

        def pre_start(self):
            events.append("preflight")

        def check(self, **kwargs):
            assert "teardown" not in events
            events.append("check")
            return []

        def memory_events(self):
            return {}

        def _record(self, *args):
            pass

    async def lifetime(*args):
        events.append("lifetime")

    # The fake transform is used only in this stage fixture, not a production injection path.
    real_transform = X.transform
    async def transform(workers, clients, body, cap, *, max_tokens=None):
        assert "lifetime" in events
        original = X._STAGE_ACTIVE
        try:
            X._STAGE_ACTIVE = False
            return await real_transform(fake.workers, None, body, cap, measure=fake.measure, max_tokens=max_tokens)
        finally:
            X._STAGE_ACTIVE = original

    def gpu(*args, **kwargs):
        def run(order, bodies):
            return {"profile": "fixture", "profile_sha256": "a" * 64, "scoring_inputs_sha256": "c" * 64, "reasoning_policy": {},
                    "items": {sha: {"gpu_max_tokens": 8192, "reasoning_effort": "medium",
                                    "gpu_transformed_sha256": "f" * 64} for sha in bodies}}
        return run

    # This fixture isolates seal pacing. The separate scoring tests exercise real source mirrors.
    for order in registration["orders"]:
        path = root / "m0" / f"{order}.json"
        record = json.loads(path.read_bytes())
        record["scoring_inputs_sha256"] = "c" * 64
        path.unlink()
        immutable_json(path, record)
    monkeypatch.setattr(X, "read_scoring_inputs", lambda root, order, sha: {"source": {
        "revision": registration["revisions"][order]["rp"], "profile_sha256": "a" * 64, "scoring_inputs_sha256": "c" * 64, "reasoning_policy": {}, "reasoning_policy": {}}})

    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    monkeypatch.setattr(X, "approved_variant_record", lambda *args: variant_record)
    monkeypatch.setattr(X, "bind_replay_interpreters", lambda *args, **kwargs: {})
    monkeypatch.setattr(X, "replay_workers", lambda root: Workers())
    monkeypatch.setattr(X, "replay_clients", lambda workers: {"author": Client()})
    monkeypatch.setattr(X, "unit_cgroup", lambda: tmp_path)
    monkeypatch.setattr(X, "PreSendGuard", Guard)
    monkeypatch.setattr(X, "start_lifetime", lifetime)
    monkeypatch.setattr(X, "transform", transform)
    monkeypatch.setattr(X, "gpu_records", gpu)
    config = {"variant_record": "/fixture/record.json", "variant_record_sha256": registration["variant_record_sha256"],
              "variant_appendix": "/fixture/appendix.md", "mode": "RETROSPECTIVE",
              "retrospective_registration_sha256": digest(registration), "orders": registration["orders"],
              "rp_py": "/fixture/python", "state": str(tmp_path), "lane": str(tmp_path)}
    asyncio.run(X._seal_async(root, 1, config))
    manifest, _ = X.read_seal(root)
    assert manifest["registration_sha256"] == digest(registration)
    assert events.index("preflight") < events.index("load") < events.index("lifetime") < events.index("teardown")

def test_retrospective_m0_cannot_omit_a_frozen_case(tmp_path):
    root, registration = build_m0(tmp_path)
    order = registration["orders"][0]
    path = root / "m0" / f"{order}.json"
    value = json.loads(path.read_bytes())
    value["population"].pop()
    value["codes"]["ELIGIBLE"] -= 1
    path.unlink()
    immutable_json(path, value)
    with pytest.raises(Refused, match="SEAL_M0_POPULATION_CHANGED"):
        build(root, registration)


def test_retrospective_seal_rejects_provenance_disagreement(tmp_path):
    root, registration = build_m0(tmp_path)
    manifest = build(root, registration)
    manifest["registration_sha256"] = "b" * 64
    with pytest.raises(Refused, match="SAMPLE_SEAL_CHANGED"):
        X.seal(root, manifest)
    assert not (root / "sample/manifest.json").exists()

@pytest.mark.parametrize("field", ["measurement", "variant", "cap", "deadline", "pair"])
def test_retrospective_refuses_inconsistent_measure_or_sample(tmp_path, field):
    root, registration = build_m0(tmp_path)
    if field == "measurement":
        order = registration["orders"][0]
        record = json.loads((root / "m0" / f"{order}.json").read_bytes())
        path = root / "m0" / order / (record["population"][0]["capture_sha256"] + ".json")
        item = json.loads(path.read_bytes())
        item["measured_input"] += 1
        path.unlink()
        immutable_json(path, item)
        with pytest.raises(Refused, match="SEAL_M0_MEASUREMENT_CHANGED"):
            build(root, registration)
        return
    manifest = build(root, registration)
    if field == "variant":
        manifest["variant_record"] = {"unapproved": True}
        manifest["variant_record_sha256"] = digest(manifest["variant_record"])
    elif field == "cap":
        manifest["C_A"] += 1
    elif field == "deadline":
        manifest["deadline"]["t_inspector_p90_s"] += 1
    elif field == "pair":
        manifest["items"][manifest["B24"][0]]["Rv"] = "b" * 40
    with pytest.raises(Refused):
        X.seal(root, manifest)
    assert not (root / "sample/manifest.json").exists()


def test_seal_refusal_publishes_retrospective_provenance(tmp_path, monkeypatch):
    root, registration = build_m0(tmp_path)
    immutable_json(root / "run/seal.json", {"mode": "RETROSPECTIVE"})

    async def refused(*args):
        raise Refused("SEAL_M0_MEASUREMENT_CHANGED")

    monkeypatch.setattr(X, "_seal_async", refused)
    with pytest.raises(Refused, match="SEAL_M0_MEASUREMENT_CHANGED"):
        X.seal_stage(root, 1)
    result = json.loads((root / "result/seal-refusal-1.json").read_bytes())
    assert result["schema"] == X.RETROSPECTIVE_RESULT_SCHEMA
    assert result["registration_sha256"] == digest(registration)
    assert result["status"] == "INCOMPLETE"

def test_relabeling_an_eligible_m0_case_cannot_change_sample(tmp_path):
    root, registration = build_m0(tmp_path)
    order = registration["orders"][0]
    path = root / "m0" / f"{order}.json"
    value = json.loads(path.read_bytes())
    value["population"][-1]["code"] = "BUNDLE_UNREBUILDABLE"
    value["items"][-1]["code"] = "BUNDLE_UNREBUILDABLE"
    value["codes"]["ELIGIBLE"] -= 1
    value["codes"]["BUNDLE_UNREBUILDABLE"] = 1
    path.unlink()
    immutable_json(path, value)
    with pytest.raises(Refused, match="SEAL_M0_ITEM_CHANGED"):
        build(root, registration)


def test_seal_allows_final_control_measurement_variation_within_context(tmp_path):
    root, registration = build_m0(tmp_path)
    manifest = build(root, registration)
    sha = manifest["B24"][0]
    manifest["items"][sha]["control"]["measured_input"] += 1
    # The final native input measure may differ from the M0 provisional cap measure.
    X.validate_seal(manifest)


def test_seal_refusal_retains_pre_freeze_registration(tmp_path):
    root, _, registration = retrospective_fixture(tmp_path)
    with pytest.raises(Refused):
        X.seal_stage(root, 1)
    result = json.loads((root / "result/seal-refusal-1.json").read_bytes())
    assert result["registration_sha256"] == digest(registration)
    assert result["missing_prerequisite"] == "VALID_FROZEN_POPULATION"

def test_complete_sample_census_rejects_unselected_row_removal(tmp_path):
    root, registration = build_m0(tmp_path, n=42)
    manifest = build(root, registration)
    sha = next(row["capture_sha256"] for row in manifest["population"]
               if row["capture_sha256"] not in manifest["items"])
    manifest["population"] = [row for row in manifest["population"] if row["capture_sha256"] != sha]
    manifest["population_digest"] = digest(manifest["population"])
    manifest["nonce"] = X.nonce(manifest["population_digest"]).hex()
    del manifest["m0"][sha]
    with pytest.raises(Refused, match="SAMPLE_SEAL_CHANGED"):
        X.verify_sample_provenance(root, manifest)


def test_complete_sample_census_rejects_unselected_measurement_change(tmp_path):
    root, registration = build_m0(tmp_path, n=42)
    manifest = build(root, registration)
    sha = next(sha for sha in manifest["m0"] if sha not in manifest["items"])
    manifest["m0"][sha]["answer_only_tokens"] += 1
    # The minimum cap and allocation are unchanged, so internal sample validation alone would pass.
    X.validate_seal(manifest)
    with pytest.raises(Refused, match="M0 census measurement"):
        X.seal(root, manifest)


def test_failed_aggregate_chain_cannot_hide_completed_items(tmp_path):
    root, registration = build_m0(tmp_path)
    order = registration["orders"][1]
    path = root / "m0" / f"{order}.json"
    value = json.loads(path.read_bytes())
    value["chain"]["code"] = "BUNDLE_UNREBUILDABLE"
    for row in value["population"]:
        row["code"] = "BUNDLE_UNREBUILDABLE"
    value["codes"] = {"BUNDLE_UNREBUILDABLE": len(value["population"])}
    value["items"] = []
    path.unlink()
    immutable_json(path, value)
    with pytest.raises(Refused, match="SEAL_M0_POPULATION_CHANGED"):
        build(root, registration)


def test_final_arm_context_fit_does_not_repeat_provisional_floor(tmp_path):
    root, registration = build_m0(tmp_path)
    manifest = build(root, registration)
    item = manifest["items"][manifest["B24"][0]]
    item["control"]["measured_input"] = X.CONTEXT - X.C_FLOOR + 1
    for arm in ("control", "variant"):
        item[arm]["max_tokens"] = 1000
    X.validate_seal(manifest)


def test_seal_refusal_uses_surviving_frozen_provenance_when_registration_missing(tmp_path):
    root, registration = build_m0(tmp_path)
    (root / "run/retrospective-registration.json").unlink()
    with pytest.raises(Refused):
        X.seal_stage(root, 1)
    result = json.loads((root / "result/seal-refusal-1.json").read_bytes())
    assert result["schema"] == X.RETROSPECTIVE_RESULT_SCHEMA
    assert result["registration_sha256"] == digest(registration)
    assert result["missing_prerequisite"] == "VALID_REGISTRATION"

@pytest.mark.parametrize("defect", ["preseal_proof", "terminal_object"])
def test_sample_publication_and_read_reject_missing_mandatory_evidence(tmp_path, defect):
    root, registration = build_m0(tmp_path)
    manifest = build(root, registration)
    sha = X.seal(root, manifest)
    if defect == "preseal_proof":
        path = root / "m0" / f"{registration['orders'][0]}.json"
        value = json.loads(path.read_bytes())
        del value["preseal_proof"]
        path.unlink()
        immutable_json(path, value)
    else:
        frozen = X.read_frozen_manifest(root)
        (root / "frozen-inputs/objects" / frozen["status_sha256_by_order"][registration["orders"][0]]).unlink()
    with pytest.raises(Refused):
        X.read_seal(root, sha)
    (root / "sample/manifest.json").unlink()
    with pytest.raises(Refused):
        X.seal(root, manifest)
    assert not (root / "sample/manifest.json").exists()
