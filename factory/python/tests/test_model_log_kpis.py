import json

from forge_factory.common import REPO_ROOT


def test_log_efficiency_keeps_unknown_usage_and_native_retries_distinct(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import model_log_kpis as kpi

    capture = tmp_path / "capture" / "SWE.3"
    visits = tmp_path / "tasks"
    captures = [
        ("one", "a" * 64, 1, "REVISE", {"prompt_tokens": 10, "completion_tokens": 5}),
        ("one", "b" * 64, 2, "VALID", {"prompt_tokens": 11, "completion_tokens": 6,
                                      "prompt_tokens_details": {"cached_tokens": 2}}),
        ("two", "c" * 64, 1, "VALID", {}),
    ]
    capture.mkdir(parents=True)
    for number, (task, packet, attempt, result, usage) in enumerate(captures, 1):
        body = {"schema": "forge-c/structured-exchange/1", "at": f"2026-12-16T11:00:0{number}Z",
                "work_order": "order", "phase": "SWE.3", "role": "inspector", "task": task,
                "input_hash": packet, "request": {"model": "model", "messages": [
                    {"role": "user", "content": f"Same prefix {number}"},
                ]}, "reply": {"usage": usage, "wall_ms": 1000 * number}}
        data = json.dumps(body)
        (capture / f"{number}.json").write_text(data)
        if number == 1:
            (capture / "copy.json").write_text(data)
        key = ("d" if task == "one" else "e") * 64
        folder = visits / task
        folder.mkdir(parents=True, exist_ok=True)
        visit = {"role": "inspector", "model": "model", "task": task, "packet": packet, "key": key,
                 "wall_ms": 1000 * number, "result": result, "attempt": attempt}
        (folder / f"{key}.visit-{attempt}.json").write_text(json.dumps(visit))
    start = kpi.timestamp("2026-12-16T11:00:00Z")
    end = kpi.timestamp("2026-12-16T11:10:00Z")
    report = kpi.snapshot(capture.parent, "order", start, end, visits)
    assert report == kpi.snapshot(capture.parent, "order", start, end, visits)
    cohort, = report["cohorts"]
    assert cohort["captured_calls"] == cohort["exactly_matched_task_visits"] == 3
    assert cohort["validated_tasks"] == 2 and cohort["window_tokens_per_validated_task"] is None
    assert cohort["first_attempt_valid_percent"] == 50
    assert cohort["retry_token_percent_of_matched_usage"] == 53.125
    assert cohort["rejected_output_token_percent_of_matched_usage"] == 46.875
    assert cohort["window_seconds_per_validated_task"] == 3
    assert cohort["provider_cache_measured_calls"] == 1 and cohort["provider_cache_percent"] == 18.182
    assert cohort["median_call_seconds"] == 2 and cohort["p95_call_seconds"] == 3
    assert cohort["prefix_pairs"] == 2 and cohort["shared_prefix_bytes"] > 0
    with_audit = kpi.snapshot(capture.parent, "order", start, end, visits, include_audit=True)
    assert len(with_audit["call_evidence"]) == 3
    failed, recovered, missing = with_audit["call_evidence"]
    assert (failed["result"], failed["prompt_tokens"], recovered["attempt"]) == ("REVISE", 10, 2)
    assert missing["prompt_tokens"] is None and missing["native_visit"]
    assert "Same prefix" not in json.dumps(with_audit)

    from forge_factory.lrtx.floor_efficiency import observation

    output = tmp_path / "metrics" / "order" / "latest.json"
    kpi.tasks.save(output, with_audit)
    monkeypatch.setenv("FORGE_FLOOR_EFFICIENCY_ROOT", str(output.parent.parent))
    displayed = observation("order", end.timestamp() + 15)
    assert displayed["calls"] == 3 and not displayed["stale"]
    assert displayed["cohorts"][0]["rejected_output_token_percent_of_matched_usage"] == 46.875
    assert "call_evidence" not in displayed and failed["capture"] not in json.dumps(displayed)
    assert observation("order", end.timestamp() + 1200)["stale"]
    assert observation("other-order", end.timestamp()) is None
    output.write_text(json.dumps({**with_audit, "work_order": "other"}))
    assert observation("order", end.timestamp()) is None
