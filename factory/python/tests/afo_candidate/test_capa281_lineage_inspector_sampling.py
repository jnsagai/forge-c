"""Replay the second-baseline inspector request that stopped L52AF."""
import json

from forge_factory.afo import product_role_trial
from forge_factory.afo.durable import Refused
from forge_factory.common import sha256_bytes
from forge_factory.inspection import recovery_lineage
from forge_factory.lrtx import structured


MODEL = "qwen3.8:27b-q8_0"
PROFILE = "local-rtx-v2-omniverse2-ornith-think-afo-finite-review-20261104"
ROLE = "swe1-inspector"
TRIAL = {"roles": {ROLE: [
    {"schema_mode": "json_schema", "reasoning": "medium", "sampling": {"temperature": 0, "seed": 1}}
]}}


def test_second_baseline_uses_the_approved_inspector_request(tmp_path, monkeypatch):
    artifact = tmp_path / recovery_lineage.ATTR
    artifact.parent.mkdir(parents=True)
    manifest = tmp_path / ".forge-run/manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(json.dumps({"local_profile": {"id": PROFILE}}))
    changed = {"id": "SWR-147", "task": "ll_clock", "key": "encoder_exclusion",
               "operations": ["LL_TIM_SetEncoderMode"], "links": [], "statement": "Configure encoder mode."}
    sibling = {"id": "SWR-146", "task": "ll_clock", "key": "encoder_mode",
               "operations": ["LL_TIM_SetEncoderMode"], "links": [], "statement": "Count valid encoder transitions."}

    def freeze(number, requirement):
        raw = json.dumps({"requirements": [sibling, requirement]}).encode()
        artifact.write_bytes(raw)
        baseline = {"baseline_id": f"BL-SWE.1-{number}", "baseline_hash": sha256_bytes(raw),
                    "files": {recovery_lineage.ATTR: sha256_bytes(raw)}}
        recovery_lineage.freeze(tmp_path, baseline)
        return baseline

    prior = freeze(1, changed)
    current = freeze(2, {**changed, "statement": "Keep encoder mode and external clock mode mutually exclusive."})
    monkeypatch.setattr(recovery_lineage.Store, "baselines", lambda *_: [prior, current])
    monkeypatch.setattr(recovery_lineage.vendor_recovery, "load", lambda *_: [])
    monkeypatch.setattr(product_role_trial, "authorized", lambda *_: TRIAL)
    admitted = []

    def gateway(packet, *, schema_mode, **_):
        body = structured.request_body(packet, schema_mode=schema_mode)
        body["reasoning_effort"] = "medium"  # applied by the active gateway profile before trial matching
        try:
            identity = product_role_trial.identity({"product_role_trial": {}}, ROLE, body, None)
        except Refused as exc:
            return {"doc": None, "errors": [f"CALL_REFUSED:{exc}"], "usage": None, "wall_ms": 1,
                    "finish_reason": None}
        admitted.append(identity["sampling"])
        return {"doc": {"verdict": "PRESERVED", "successors": ["ll_clock|encoder_exclusion"],
                        "evidence": "The successor keeps the same supported clock selection constraint."},
                "errors": [], "usage": None, "wall_ms": 1, "finish_reason": "stop"}

    monkeypatch.setattr(structured, "call", gateway)
    budget = {"calls": 0, "max_calls": 2, "schema_mode": "json_schema", "schema_mode_basis": "fixture"}
    ledger = recovery_lineage.review(tmp_path, current, MODEL, budget)
    assert admitted == [{"temperature": 0, "seed": 1}]
    assert ledger["sources"][prior["baseline_hash"]] == {
        "ll_clock|encoder_mode": ["ll_clock|encoder_mode"],
        "ll_clock|encoder_exclusion": ["ll_clock|encoder_exclusion"],
    }
    assert recovery_lineage.read(tmp_path, current) == ledger
