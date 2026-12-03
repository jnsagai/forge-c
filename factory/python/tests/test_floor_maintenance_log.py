import json
from datetime import UTC, datetime, timedelta

from forge_factory.lrtx.maintenance_log import observe


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)


def _json(path, data):
    _write(path, json.dumps(data))


def _log(path, rows):
    _write(path, "\n".join(json.dumps(row) for row in rows) + "\n{")


def _attempt(tmp_path):
    now = datetime.now(UTC)
    started = (now - timedelta(minutes=2)).replace(second=0, microsecond=0)
    stamp = started.strftime("%Y%m%d%H%M")
    case = f"mnt-capa-278-{stamp}"
    window = started.strftime("%Y%m%dT%H%M%SZ") + "-abcdef"
    model = "qwen3.8:27b-q8_0"
    service, state = tmp_path / "tier", tmp_path / "factory"
    path = tmp_path / "maintenance-attempts.json"
    _json(path, {"defect:CAPA-278": {"started": stamp, "capa_id": "CAPA-278", "work_order": "WO-TIMM-L52S"}})
    _json(service / f"windows-state/windows/{window}.json",
          {"dry_run": False, "steps": [{"step": "tier_started", "at": started.isoformat()}]})
    workspace = state / "maintenance-runs" / case
    _write(workspace / ".forge-run/workflow.toml", f'[run.model]\nname = "{model}"\n')
    return now, started, path, service, state, case, workspace, model


def test_observes_the_bound_case_without_exposing_record_contents(tmp_path):
    now, started, path, service, state, case, workspace, model = _attempt(tmp_path)
    secret = "example prompt or credential"

    def tool(op, case=case, status="PASS"):
        return {"ts_utc": (now - timedelta(seconds=7)).isoformat(), "op": op,
                "run_id": case, "role": "afo-factory-maintainer",
                "result": {"status": status, "metrics": {"data": secret}, "summary": secret,
                           "artifact_refs": ["src:factory/python/forge_factory/lrtx/review.py"]}}

    _log(workspace / "evidence/tool-results.jsonl",
         [tool("read_source"), tool("write_source", status="DENIED"), tool("submit_candidate", case="other"),
          tool("edit_source"), tool("run_candidate_tests", status="FAIL")])
    _log(service / "tier-state/outcomes.jsonl",
         [{"ts": (started - timedelta(seconds=1)).isoformat(), "model": model, "tenant_id": "forge-qual", "status": 500},
          {"ts": now.isoformat(), "model": model, "tenant_id": "forge-qual", "status": 200, "reasoning": secret},
          {"ts": now.isoformat(), "model": model, "tenant_id": "other", "status": 503}])
    _log(service / "qual-lane/state/llm-gateway/usage.jsonl",
         [{"ts_utc": now.isoformat(), "sample": {"gpu": {"util_pct": 97.0, "ignored": secret}}}])

    snapshot = observe(path, service, state)
    assert snapshot["case"] == case and snapshot["stage"] == "TESTING" and snapshot["model"] == model
    assert snapshot["gpu"]["utilization"] == 97
    labels = {event["label"] for event in snapshot["events"]}
    assert {"Started the maintenance model service", "Read source · review.py", "Edited candidate source · review.py",
            "Candidate source edit", "Ran candidate tests", "Model request completed"} <= labels
    assert all("submitted" not in label.lower() and "HTTP" not in label for label in labels)
    assert secret not in json.dumps(snapshot)

    _log(workspace.with_name(case + "-resume") / "evidence/tool-results.jsonl",
         [tool("submit_candidate", case=case + "-resume")])
    resumed = observe(path, service, state)
    assert resumed["stage"] == "SUBMITTED"
    assert any(event["label"] == "Submitted a patch for independent review" for event in resumed["events"])


def test_reports_finished_and_unavailable_states(tmp_path):
    now, started, path, service, state, _, _, _ = _attempt(tmp_path)
    _json(path, {"defect:CAPA-278": {"capa_id": "CAPA-278", "started": started.strftime("%Y%m%d%H%M"),
                                   "ended": now.strftime("%Y%m%d%H%M"), "result": {"outcome": "NO_SUBMISSION"}}})
    snapshot = observe(path, service, state)
    assert snapshot["stage"] == "FINISHED"
    assert snapshot["gpu"] is None
    assert snapshot["events"][0]["label"] == "Attempt ended without a patch"
    path.unlink()
    assert observe(path, service, state) == {"available": False, "reason": "RECEIPTS_UNAVAILABLE"}
