"""Verify and project the deterministic log measurements attached to a progress report."""

import re
from datetime import datetime
from math import isfinite

from ..common import canonical_json, sha256_bytes

MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
SCHEMA = "forge-c/model-log-efficiency/1"
HASH = re.compile(r"[a-f0-9]{64}")
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}")
GROUP = ("phase", "role", "model")
CASE_METRICS = ("prompt_tokens", "completion_tokens", "wall_ms")
METRICS = (
    "captured_calls", "exactly_matched_task_visits", "validated_tasks", "first_attempts",
    "first_attempt_valid_percent", "window_tokens_per_validated_task", "window_seconds_per_validated_task",
    "retry_token_denominator_calls", "retry_token_percent_of_matched_usage",
    "rejected_output_token_percent_of_matched_usage", "provider_cache_percent", "provider_cache_measured_calls",
    "median_call_seconds", "p95_call_seconds", "shared_prefix_percent_of_later_message_bytes", "prefix_pairs",
    "truncated_replies",
)


def digest(value: dict) -> str:
    return sha256_bytes(canonical_json(value))


def matches(pattern, value) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def measurement(value) -> bool:
    return (value is None or (type(value) is int and value >= 0)
            or (type(value) is float and isfinite(value) and value >= 0))


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Invalid efficiency timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Efficiency timestamps require offsets")
    return parsed


def project(snapshot: dict, order: str, reported_at: str) -> dict:
    source = snapshot.get("sha256")
    body = {key: value for key, value in snapshot.items() if key != "sha256"}
    if (snapshot.get("schema") != SCHEMA or snapshot.get("work_order") != order
            or type(snapshot.get("model_calls_made")) is not int or snapshot["model_calls_made"] != 0
            or not matches(HASH, source) or digest(body) != source
            or not matches(HASH, snapshot.get("evidence_sha256"))):
        raise ValueError("Invalid efficiency snapshot or work-order binding")
    start, end = (timestamp(snapshot.get(key)) for key in ("start_inclusive", "end_exclusive"))
    age = (timestamp(reported_at) - end).total_seconds()
    if not start < end or not 0 <= age < 20 * 60:
        raise ValueError("Efficiency window must end within twenty minutes of this report")

    calls = snapshot.get("call_evidence")
    cohorts = snapshot.get("cohorts")
    count, errors = (snapshot.get(key) for key in ("captured_calls", "invalid_captures"))
    if (not isinstance(calls, list) or not isinstance(cohorts, list)
            or type(count) is not int or count != len(calls) or type(errors) is not int or errors < 0):
        raise ValueError("Efficiency snapshot requires the matching call evidence")
    grouped = {}
    for row in cohorts:
        if not isinstance(row, dict) or not all(matches(CODE, row.get(key)) for key in GROUP):
            raise ValueError("Invalid efficiency cohort")
        key = tuple(row[name] for name in GROUP)
        if key in grouped or not all(name in row and measurement(row[name]) for name in METRICS):
            raise ValueError("Invalid efficiency cohort measurements")
        statuses = row.get("validator_results")
        if (not isinstance(statuses, dict)
                or not all(matches(CODE, name) and type(n) is int and n >= 0 for name, n in statuses.items())):
            raise ValueError("Invalid model validation counts")
        usage = {name: row.get(name) for name in ("prompt_tokens", "completion_tokens")}
        if not all(isinstance(item, dict) and set(item) == {"measured_sum", "measured_calls"}
                   and measurement(item["measured_sum"]) and type(item["measured_calls"]) is int
                   and item["measured_calls"] >= 0 for item in usage.values()):
            raise ValueError("Invalid token usage measurements")
        grouped[key] = {name: row[name] for name in (*GROUP, *METRICS)} | {"validator_results": statuses} | usage

    evidence = {}
    counts = dict.fromkeys(grouped, 0)
    for row in calls:
        if not isinstance(row, dict) or not all(matches(CODE, row.get(key)) for key in (*GROUP, "task")):
            raise ValueError("Invalid model call identity")
        key = tuple(row[name] for name in GROUP)
        capture, visit = row.get("capture"), row.get("native_visit")
        attempt, result, issues = (row.get(name) for name in ("attempt", "result", "issues"))
        matched = matches(HASH, visit) and type(attempt) is int and attempt > 0 and matches(CODE, result)
        unmatched = visit is None and attempt is None and result is None and issues == []
        if (key not in grouped or not matches(HASH, capture) or capture in evidence
                or not start <= timestamp(row.get("at")) < end or not (matched or unmatched)
                or not isinstance(issues, list) or len(issues) > 8 or not all(matches(CODE, issue) for issue in issues)
                or not all(name in row and measurement(row[name]) for name in CASE_METRICS)):
            raise ValueError("Invalid model call evidence")
        counts[key] += 1
        evidence[capture] = {name: row[name] for name in (
            "capture", "at", "task", *GROUP, *CASE_METRICS, "native_visit", "attempt", "result", "issues")}
    if any(counts[key] != row["captured_calls"] for key, row in grouped.items()):
        raise ValueError("Efficiency cohort counts do not match the call evidence")

    return {"snapshot": source, "start": start.isoformat(), "end": end.isoformat(), "invalid_captures": errors,
            "source_evidence": snapshot["evidence_sha256"], "cohorts": list(grouped.values()), "calls": evidence}


def case(snapshot: dict, capture: str) -> dict:
    if not matches(HASH, capture) or capture not in snapshot["calls"]:
        raise ValueError("Call capture is outside this report")
    body = {"snapshot": snapshot["snapshot"], **snapshot["calls"][capture]}
    return {**body, "case_sha256": digest(body)}


def page(snapshot: dict, number: int) -> dict:
    cohorts = snapshot["cohorts"]
    calls = sorted(snapshot["calls"].values(), key=lambda row: (
        row["result"] != "REVISE", -(row["wall_ms"] or 0), row["capture"]))
    pages = max(1, len(cohorts) + (len(calls) + 7) // 8)
    if not 0 <= number < pages:
        raise ValueError("Efficiency page is outside this report")
    meta = {key: snapshot[key] for key in ("snapshot", "start", "end", "invalid_captures", "source_evidence")}
    document = {**meta, "page": number, "pages": pages, "cohort_pages": len(cohorts), "calls": len(calls)}
    if number < len(cohorts):
        document["cohort"] = cohorts[number]
    elif calls:
        start = (number - len(cohorts)) * 8
        document["captures"] = [
            {key: row[key] for key in ("capture", "result", "wall_ms")}
            for row in calls[start:start + 8]
        ]
    return document
