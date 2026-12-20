"""EXP-001 driver review B6 (2026-12-20): the I harness (section 3, plan F7) on the fixture Rp, the M0 workspace
stub (EXP-D19) and the seal builder's section 1 field check. Model-free; production is never read."""
from __future__ import annotations

import base64
import hashlib
import json

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, digest
from test_exp001_replay_rebuild import rp  # noqa: F401 - the Rp harness fixture

SPEC = "USPEC-X-1-1"
ITEM = {"op": "HAL_X_Op", "statement": "When called, the unit shall return HAL_OK."}
CHECKS = [f"IQ-{n:02d}" for n in range(1, 13)]

# --- the I harness --------------------------------------------------------------------------------------------


def inspector_job(rp, tmp_path, **over):  # noqa: F811
    operation = rp.data / "operation.json"
    operation.write_text(json.dumps({"op": "HAL_X_Op", "design_receipt": "d" * 64}))
    return {"kind": "rebuild_inspector", "operation": str(operation), "spec": SPEC, "item": dict(ITEM),
            "guided": False, **over}


def expected_inspector_request(operation):
    content = ("TASK SWE.3 / inspect-" + SPEC + "-1:\nInspect " + SPEC + " against " + ",".join(CHECKS)
               + ".\n\nSOURCE E01 (sha256 x):\n" + json.dumps(ITEM, sort_keys=True) + "\n"
               + json.dumps(operation, sort_keys=True))
    messages = [{"role": "system", "content": "sys"}, {"role": "user", "content": content}]
    p = {"messages": messages, "output_schema": {"type": "object", "required": CHECKS}}
    return {"input_hash": hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest(),
            "request": {"model": "m", "max_tokens": 6000, "messages": messages, "stream": False, "temperature": 0.2,
                        "response_format": {"type": "json_schema"}}}


@pytest.mark.parametrize("guided", [False, True])
def test_b6_i_harness_rebuilds_the_first_batch_packet(rp, tmp_path, guided):  # noqa: F811
    job = inspector_job(rp, tmp_path, guided=guided)
    out = rp.harness(1, job)
    assert out["task"] == f"inspect-{SPEC}-1"
    operation = json.loads((rp.data / "operation.json").read_text())
    assert X.r1_holds(out, expected_inspector_request(operation)), out  # H9: byte-equal to the target capture


def test_b6_i_harness_refuses_another_first_task(rp, tmp_path):  # noqa: F811
    with pytest.raises(Refused) as exc:
        rp.harness(1, inspector_job(rp, tmp_path, item={**ITEM, "targeted": True}))
    assert "INSPECTION_TASK_UNEXPECTED" in exc.value.detail


def _rows(status="PASS", drop=0, **row):
    return json.dumps({key: {"status": status, **row} for key in CHECKS[drop:]})


@pytest.mark.parametrize("reply,finish,verdict", [
    (_rows(), "stop", ("PASS", None)),
    (_rows("JUSTIFIED"), "stop", ("PASS", None)),
    (_rows("FINDING", action="fix it"), "stop", ("FAIL", "INSPECTOR_FINDING")),
    (_rows("FINDING"), "stop", ("FAIL", "INSPECTOR_VERIFY_FAILED")),  # verify: a finding without an action
    (_rows(drop=1), "stop", ("FAIL", "INSPECTOR_VERIFY_FAILED")),  # 11 rows
    ("not json", "stop", ("FAIL", "INSPECTOR_VERIFY_FAILED")),
    (_rows(), "length", ("UNSCORED", "INSPECTOR_TRUNCATED")),
])
def test_b6_i_scoring_through_rp_verify(rp, tmp_path, reply, finish, verdict):  # noqa: F811
    out = rp.harness(1, inspector_job(rp, tmp_path, reply_text=reply, finish_reason=finish))
    assert X.inspector_verdict(out["finish_reason"], out["parse_ok"], out["verify_errors"], out["rows"]) == verdict


# --- the M0 workspace stub (EXP-D19) --------------------------------------------------------------------------


def production_ws(tmp_path, **extra):
    ws = tmp_path / "production/workorders/WO-X/workspace"
    (ws / ".forge-run").mkdir(parents=True)
    manifest = {"work_order": "WO-X", "local_profile": {"id": "cpu"}, "recovery_plan": {"ref": "r"}, **extra}
    (ws / ".forge-run/manifest.json").write_text(json.dumps(manifest))
    return ws, manifest


def test_b6_workspace_stub_copies_with_exactly_two_edits(tmp_path):
    ws, manifest = production_ws(tmp_path)
    (ws / ".forge-run/safety_scope.json").write_text('{"scope": "QM"}')
    caps = tmp_path / "production/lrtx/capabilities"
    caps.mkdir(parents=True)
    (caps / "a.json").write_text('{"cap": 1}')
    before = {p: p.read_bytes() for p in (tmp_path / "production").rglob("*") if p.is_file()}
    root = tmp_path / "root"
    record = X.workspace_stub(root, "WO-X", ws, caps)
    stub = json.loads((root / "rp-ws/WO-X/.forge-run/manifest.json").read_bytes())
    expected = {k: v for k, v in manifest.items() if k != "recovery_plan"} | {"evaluation_holdout": True}
    assert stub == expected
    assert (root / "rp-ws/WO-X/.forge-run/safety_scope.json").read_bytes() == b'{"scope": "QM"}'
    assert (root / "rp-state/lrtx/capabilities/a.json").read_bytes() == b'{"cap": 1}'
    assert [s["path"] for s in record["sources"]] == [str(ws / ".forge-run/manifest.json"),
                                                      str(ws / ".forge-run/safety_scope.json"), str(caps / "a.json")]
    assert all(s["sha256"] == hashlib.sha256(before[type(ws)(s["path"])]).hexdigest() for s in record["sources"])
    assert record["edits"] == {"evaluation_holdout": True, "recovery_plan_removed": True}
    assert json.loads((root / "rp-ws/WO-X.stub.json").read_bytes()) == record
    assert {p: p.read_bytes() for p in (tmp_path / "production").rglob("*") if p.is_file()} == before
    assert all(p.stat().st_mode & 0o777 == 0o400 for p in root.rglob("*") if p.is_file())


def test_b6_workspace_stub_refusals(tmp_path):
    import os

    ws, _ = production_ws(tmp_path / "a", development_execution={"x": 1})
    with pytest.raises(Refused) as exc:
        X.workspace_stub(tmp_path / "a/root", "WO-X", ws)
    assert exc.value.code == "STUB_DEVELOPMENT_EXECUTION_UNSUPPORTED"
    ws, _ = production_ws(tmp_path / "b")
    (ws / ".forge-run/manifest.json").rename(ws / ".forge-run/real.json")
    os.symlink(ws / ".forge-run/real.json", ws / ".forge-run/manifest.json")
    with pytest.raises(Refused) as exc:
        X.workspace_stub(tmp_path / "b/root", "WO-X", ws)
    assert exc.value.code == "PRODUCTION_READ_REFUSED"
    ws, _ = production_ws(tmp_path / "c")
    (ws / ".forge-run/manifest.json").write_text('{"work_order": "WO-X"}')
    with pytest.raises(Refused) as exc:
        X.workspace_stub(tmp_path / "c/root", "WO-X", ws)
    assert exc.value.code == "STUB_MANIFEST_INVALID"


# --- the seal builder -----------------------------------------------------------------------------------------


def sealed_manifest(n_b=24, n_a=6):
    shas = [hashlib.sha256(f"capture-{i}".encode()).hexdigest() for i in range(n_b + n_a)]
    # review D3: the strata, cut points and allocation are those recomputed from the sealed M0 measures
    m0 = {sha: {"order": "r24", "measured_input": 6000 + 97 * i, "hold": i % 7 == 0} for i, sha in enumerate(shas)}
    cuts = X.terciles([row["measured_input"] for row in m0.values()])
    population = sorted(({"capture_sha256": sha, "code": "ELIGIBLE",
                          "stratum": X.stratum("r24", X.tercile(m0[sha]["measured_input"], cuts), m0[sha]["hold"])}
                         for sha in shas), key=lambda row: row["capture_sha256"])
    population_digest = digest(population)
    seed = X.nonce(population_digest)
    allocation = X.allocate([{"capture_sha256": row["capture_sha256"], "stratum": row["stratum"],
                              "rank": X.rank_key(seed, row["capture_sha256"])} for row in population])
    b24, a6 = allocation["B24"], allocation["A6"]

    def arm(text):
        body = json.dumps({"messages": [{"role": "user", "content": text}]}).encode()
        return {"body_b64": base64.b64encode(body).decode(), "body_sha256": hashlib.sha256(body).hexdigest(),
                "span": [10, 20], "measured_input": 8000, "max_tokens": 24000, "transformed_sha256": "e" * 64}

    items = {sha: {"Rp": "1" * 40, "Rv": "2" * 40, "capture_sha256": sha, "note_sha256": "3" * 64,
                   "control": arm("control wording"), "variant": arm("variant wording"),
                   "h9": {"capture_sha256": "4" * 64, "spec": "USPEC-X-1-1"}, "arm_first": X.arm_first(seed, sha)}
             for sha in shas}
    variant = {"text_sha256": "5" * 64}
    return {"schema": X.SAMPLE_SCHEMA, "t0": "2026-12-20T00:00:00Z", "population": population,
            "population_digest": population_digest, "nonce": seed.hex(), "nonce_derivation": X.NONCE_DERIVATION,
            "cut_points": {"measured_input": list(cuts)}, "A6": a6, "B24": b24, "B32": allocation["B32"],
            "stage_a_reduced": allocation["stage_a_reduced"], "extras": allocation["extras"], "m0": m0, "variant_record": variant, "variant_record_sha256": digest(variant), "items": items,
            "gpu_transform": {"r24": {}}, "C_A": X.C_A_MIN, "C_I": X.C_I, "constants": dict(X.SEAL_CONSTANTS),
            "simulation_seed": 7, "deadline": {"ok": True, "t_i_p90_s": 6620}}


def test_b6_seal_accepts_a_complete_manifest_and_publishes_it(tmp_path):
    manifest = sealed_manifest()
    X.validate_seal(manifest)
    sha = X.seal(tmp_path, manifest)
    assert X.read_seal(tmp_path, sha)[0] == manifest


def _mutate(manifest, path, value):
    target = manifest
    for key in path[:-1]:
        target = target[key]
    if value is KeyError:
        del target[path[-1]]
    else:
        target[path[-1]] = value


@pytest.mark.parametrize("path,value,detail", [
    (("deadline",), KeyError, "keys"),
    (("extra_field",), 1, "keys"),
    (("t0",), "yesterday", "t0"),
    (("population_digest",), "0" * 64, "population_digest"),
    (("nonce",), "0" * 64, "nonce"),
    (("B32",), [], "B24/B32/A6"),
    (("extras",), 3, "extras"),
    (("stage_a_reduced",), True, "stage_a_reduced"),
    (("variant_record_sha256",), "0" * 64, "variant_record"),
    (("C_I",), 8192, "caps"),
    (("constants", "delta_ni"), 0.2, "constants"),
    (("deadline", "ok"), False, "deadline"),
    (("simulation_seed",), "7", "simulation_seed"),
])
def test_b6_seal_refuses_a_missing_or_inconsistent_field(tmp_path, path, value, detail):
    manifest = sealed_manifest()
    _mutate(manifest, path, value)
    with pytest.raises(Refused) as exc:
        X.seal(tmp_path, manifest)
    assert (exc.value.code, exc.value.detail) == ("SAMPLE_SEAL_INVALID", detail)
    assert not (tmp_path / "sample/manifest.json").exists()


@pytest.mark.parametrize("field,value,detail", [
    ("arm_first", "flip", "arm_first"),
    ("Rv", "1" * 40, "Rp/Rv"),
    ("h9", {"capture_sha256": "4" * 64}, "h9"),
    ("note_sha256", None, "capture"),
])
def test_b6_seal_refuses_a_bad_item(tmp_path, field, value, detail):
    manifest = sealed_manifest()
    key = manifest["B24"][0]
    item = manifest["items"][key]
    item[field] = ("variant" if item["arm_first"] == "control" else "control") if value == "flip" else value
    with pytest.raises(Refused) as exc:
        X.validate_seal(manifest)
    assert exc.value.detail == f"{detail} {key}"
    manifest = sealed_manifest()
    manifest["items"][key]["variant"]["body_sha256"] = "0" * 64
    with pytest.raises(Refused) as exc:
        X.validate_seal(manifest)
    assert exc.value.detail == f"variant body {key}"


def test_b6_a_dry_run_seal_is_refused_while_a_real_stage_runs(tmp_path, monkeypatch):
    sha = X.seal(tmp_path, {"schema": X.SAMPLE_SCHEMA, "dry_run": True, "fixture": 1})
    assert X.read_seal(tmp_path, sha)[1] == sha
    monkeypatch.setattr(X, "_STAGE_ACTIVE", True)
    with pytest.raises(Refused) as exc:
        X.read_seal(tmp_path, sha)
    assert (exc.value.code, exc.value.detail) == ("SAMPLE_SEAL_CHANGED", "dry run")
