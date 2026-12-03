import json

import pytest

from forge_factory.inspection import partial
from forge_factory.lrtx import swe1_threshold as threshold


def _write(ws, rel, body):
    path = ws / rel
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(body))
    return path


def test_live_threshold_counts_current_evidence_and_keeps_engineering_verdict(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    wo = "WO-F014-SWE1-PILOT"
    ws = tmp_path / "workorders" / wo / "workspace"
    _write(ws, ".forge-run/manifest.json", {"work_order": wo, "purpose": "ASPICE_ONLY", "aspice_development": True,
        "target": {"safety_allocation": "NOT_ASSESSED: Engineering only"}, "upstream": {"status": "OUT_OF_CONTEXT"},
        "phase_scope": {"stop_after": "SWE.1"}, "swe1_level": "functional", "local_profile": {"id": "local-model"}})
    req = {"key": "sample", "statement": "The module shall report\nan event."}
    plan = {"SWR-001": {"key": req["key"], "task": "requirements:sample"}}
    assembly = _write(ws, f"{threshold.RUN_PATH}/assembly.json", {"swr": plan})
    _write(ws, f"{threshold.RUN_PATH}/packets/requirements__sample.json", {"doc": {"requirements": [req]}})
    _write(ws, f"{threshold.RUN_PATH}/phase1/verdicts.jsonl", {
        "swr": "SWR-901", "tk": "requirements:sample|sample", "sha": partial.digest(req),
        "passed": True, "findings": []})
    artifact = ws / partial.ARTIFACT
    artifact.parent.mkdir(parents=True)
    artifact.write_text("- **SWR-001** " + req["statement"] + "\n")
    st = partial.Store(ws)
    base = {"baseline_id": "BL-SWE.1-001", "baseline_hash": st.current_hash("SWE.1"), "files": st.files_of("SWE.1")}
    _write(ws, "configuration/baselines/SWE.1/BL-SWE.1-001.json", base)
    _write(ws, "inspection/SWE.1/INS-SWE.1-001.json", {
        **base, "inspection_id": "INS-SWE.1-001", "checklist_sha256": "frozen", "inspector_role": "swe1-inspector",
        "verdict": "FAIL", "items": {"SWE1-01": {"verdict": "FAIL"}}})
    _write(ws, f"{threshold.RUN_PATH}/phase2/set-quality.json", {
        "baseline_id": "BL-SWE.1-001", "findings": {k: [] for k in threshold.SQ_ITEMS}})

    assert threshold.supported(ws)
    with pytest.raises(ValueError):
        threshold.configure(ws, {"threshold": 84, "revision": 0}, "operator")
    threshold.configure(ws, {"threshold": 85, "revision": 0}, "operator")
    snap = threshold.snapshot(ws)
    assert snap["settings"]["threshold"] == 85
    assert snap["evidence"]["total"] == 12
    assert snap["evidence"]["passed"] == 11
    assert snap["status"] == "WAITING_FOR_LOOP_LIMIT"
    assert not snap["provisional"]
    assert snap["evidence"]["native_verdict"] == "FAIL"
    with pytest.raises(partial.Conflict):
        threshold.configure(ws, {"threshold": 99, "revision": 0}, "operator")

    artifact.write_text("- **SWR-001** The module shall report a timeout.\n")
    snap = threshold.snapshot(ws)
    assert snap["evidence"]["passed"] == 0
    assert snap["evidence"]["native_verdict"] == "PENDING"
    assert snap["provisional"]
    assembly.write_text('{"swr": {}}')
    snap = threshold.snapshot(ws)
    assert snap["evidence"]["total"] == 12
    assert snap["evidence"]["scope_changed"]
    assert snap["status"] == "SCOPE_CHANGED"
    assert snap["percentage"] is None
    assert "threshold_met" not in snap
