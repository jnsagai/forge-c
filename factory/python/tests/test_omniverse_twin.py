import json

from forge_factory.lrtx import profile, twin_replay


def test_twin_preserves_the_reference_workflow_limits():
    twin = profile.load(twin_replay.PROFILE)
    reference = profile.load(twin["twin"]["reference_profile"])
    assert twin["admission"] == reference["admission"]
    for key in ("context_limit_tokens", "fabro_context_tokens", "fabro_max_output_tokens", "timeout_scale"):
        assert twin["runtime"][key] == reference["runtime"][key]
    copied = dict(twin["structured"])
    original = dict(reference["structured"])
    for provider_specific in ("role_models", "inspector_sampling"):
        copied.pop(provider_specific)
        original.pop(provider_specific)
    assert copied == original
    assert twin["structured"]["role_models"] == {"author": "gpt-6.1-terra", "inspector": "gpt-6.2-sol"}
    assert twin["twin"]["incident_supervisor_model"] == "gpt-6.2-sol"
    assert all(v["backend"] == "codex" and v["ignore_user_config"]
               for v in twin["runtime"]["cloud_bridge"]["models"].values())
    assert twin["deployment"]["default_root"] != reference["deployment"]["default_root"]
    assert not set(twin["deployment"]["ports"].values()).intersection(reference["deployment"]["ports"].values())


def test_twin_reports_blocked_until_both_repairs_validate(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_LRTX_PROFILE", twin_replay.PROFILE)
    monkeypatch.setenv("FORGE_LRTX_ROOT", str(tmp_path))
    ws = tmp_path / "state"
    ws.mkdir()
    monkeypatch.setenv("FORGE_STATE_DIR", str(ws))
    assert twin_replay.report(ws)["status"] == "BLOCKED"
    for name in twin_replay.CASES:
        fixture = twin_replay.case(name)
        digest = twin_replay.sha256_bytes(twin_replay.canonical_json(fixture["doc"]))
        record = {"case": name, "retry_validated": True, "finding_verdict": "FAIL", "fixture_sha256": digest}
        (ws / f"{name}-result.json").write_text(json.dumps(record))
    assert twin_replay.report(ws) == {"status": "PASS", "completed": ["L52AG", "L52AJ"], "pending": []}
