"""Compute deterministic efficiency diagnostics from captured model calls and native task visits."""

import argparse
import hashlib
import json
import math
import os
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from forge_factory.lrtx import swe3_tasks as tasks


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("A timezone is required")
    return parsed.astimezone(UTC)


def native_visits(root):
    indexed = defaultdict(list)
    if root is not None:
        for path in sorted(root.glob("*/*.visit-*.json")):
            if not path.is_symlink() and re.fullmatch(r"[a-f0-9]{64}\.visit-[0-9]+\.json", path.name):
                row = json.loads(path.read_bytes())
                if row.get("task") == path.parent.name and row.get("key") == path.name.partition(".")[0]:
                    key = (row["role"], row["model"], row["task"], row["packet"], row.get("wall_ms"))
                    indexed[key].append(row)
    return indexed


def measured(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def capture_rows(root, order, start, end, visits):
    seen = set()
    errors = 0
    rows = []
    for path in sorted(root.glob("*/*.json")):
        if path.is_symlink():
            continue
        stamp = re.match(r"^(\d{8}T\d{6})-", path.name)
        if stamp:
            name_time = datetime.strptime(stamp[1], "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
            if not start <= name_time < end:
                continue
        try:
            raw = path.read_bytes()
            row = json.loads(raw)
            at = timestamp(row["at"])
            if not start <= at < end or row.get("work_order") != order or row.get("schema") != "forge-c/structured-exchange/1":
                continue
            fingerprint = hashlib.sha256(raw).hexdigest()
            if fingerprint in seen:
                continue
            request, reply = row["request"], row["reply"]
            usage = reply.get("usage") or {}
            prompt = measured(usage.get("prompt_tokens"))
            output = measured(usage.get("completion_tokens"))
            cached = measured((usage.get("prompt_tokens_details") or {}).get("cached_tokens"))
            wall = measured(reply.get("wall_ms"))
            prefix = "\n".join(f"{message['role']}\n{message['content']}" for message in request["messages"]).encode()
            matches = visits.get((row["role"], request["model"], row["task"], row["input_hash"], wall), ())
            visit = matches[0] if len(matches) == 1 else {}
            rows.append({
                "at": at, "file": str(path.relative_to(root)), "capture": fingerprint, "task": row["task"],
                "cohort": (row["phase"], row["role"], request["model"]), "prompt": prompt, "output": output,
                "cached": cached if prompt is not None and cached is not None and cached <= prompt else None,
                "wall": wall, "message_bytes": prefix, "visit": visit, "finish_reason": reply.get("finish_reason"),
            })
            seen.add(fingerprint)
        except (OSError, KeyError, TypeError, ValueError):
            errors += 1
    return sorted(rows, key=lambda row: (row["at"], row["file"], row["capture"])), errors


def ratio(numerator, denominator):
    return round(numerator / denominator, 3) if denominator else None


def totals(rows, field):
    values = [row[field] for row in rows if row[field] is not None]
    return {"measured_sum": round(sum(values), 3) if values else None, "measured_calls": len(values)}


def cohort_kpis(rows):
    joined = [row for row in rows if row["visit"]]
    statuses = Counter(row["visit"]["result"] for row in joined)
    complete_usage = [row for row in rows if row["prompt"] is not None and row["output"] is not None]
    matched_usage = [row for row in complete_usage if row["visit"]]
    with_cache = [row for row in rows if row["cached"] is not None]
    validated = {row["visit"]["key"] for row in joined if row["visit"]["result"] == "VALID"}
    first = [row for row in joined if row["visit"]["attempt"] == 1]
    retries = [row for row in matched_usage if row["visit"]["attempt"] > 1]
    wall = sorted(row["wall"] / 1000 for row in rows if row["wall"] is not None)
    pairs = list(zip(rows[:-1], rows[1:], strict=True))
    repeated = sum(len(os.path.commonprefix((a["message_bytes"], b["message_bytes"]))) for a, b in pairs)
    message_bytes = sum(len(b["message_bytes"]) for _, b in pairs)
    token_sum = sum(row["prompt"] + row["output"] for row in complete_usage)
    known_retry_tokens = sum(row["prompt"] + row["output"] for row in retries)
    matched_tokens = sum(row["prompt"] + row["output"] for row in matched_usage)
    rejected_tokens = sum(row["prompt"] + row["output"] for row in matched_usage if row["visit"]["result"] == "REVISE")
    return {
        "captured_calls": len(rows), "exactly_matched_task_visits": len(joined),
        "validator_results": dict(statuses), "validated_tasks": len(validated),
        "first_attempts": len(first), "first_attempt_valid_percent": ratio(
            100 * sum(row["visit"]["result"] == "VALID" for row in first), len(first)),
        "prompt_tokens": totals(rows, "prompt"), "completion_tokens": totals(rows, "output"),
        "tokens_per_captured_call_with_complete_usage": ratio(token_sum, len(complete_usage)),
        "window_tokens_per_validated_task": ratio(token_sum, len(validated))
        if len(joined) == len(complete_usage) == len(rows) else None,
        "retry_token_percent_of_matched_usage": ratio(100 * known_retry_tokens, matched_tokens),
        "rejected_output_token_percent_of_matched_usage": ratio(100 * rejected_tokens, matched_tokens),
        "retry_token_denominator_calls": len(matched_usage),
        "provider_cache_percent": ratio(100 * sum(row["cached"] for row in with_cache),
                                        sum(row["prompt"] for row in with_cache)),
        "provider_cache_measured_calls": len(with_cache),
        "elapsed_model_call_ms": totals(rows, "wall"),
        "window_seconds_per_validated_task": ratio(sum(wall), len(validated))
        if len(joined) == len(wall) == len(rows) else None,
        "median_call_seconds": round((wall[(len(wall) - 1) // 2] + wall[len(wall) // 2]) / 2, 3) if wall else None,
        "p95_call_seconds": round(wall[math.ceil(0.95 * len(wall)) - 1], 3) if wall else None,
        "shared_prefix_percent_of_later_message_bytes": ratio(100 * repeated, message_bytes),
        "prefix_pairs": len(pairs), "shared_prefix_bytes": repeated,
        "truncated_replies": sum(row["finish_reason"] == "length" for row in rows),
    }


def snapshot(capture, order, start, end, visits=None, *, include_audit=False):
    rows, errors = capture_rows(capture, order, start, end, native_visits(visits))
    cohorts = defaultdict(list)
    evidence = []
    for row in rows:
        cohorts[row["cohort"]].append(row)
        evidence.append({"capture": row["capture"], "file": row["file"], "task": row["task"],
                         "native_visit": tasks.identity(row["visit"]) if row["visit"] else None})
    result = {
        "schema": "forge-c/model-log-efficiency/1", "work_order": order, "model_calls_made": 0,
        "start_inclusive": start.isoformat(), "end_exclusive": end.isoformat(), "invalid_captures": errors,
        "captured_calls": len(rows), "evidence_sha256": tasks.identity(evidence),
        "cohorts": [{"phase": phase, "role": role, "model": model, **cohort_kpis(group)}
                    for (phase, role, model), group in sorted(cohorts.items())],
    }
    if include_audit:
        result["call_evidence"] = [
            {"capture": row["capture"], "at": row["at"].isoformat(), "task": row["task"],
             "phase": row["cohort"][0], "role": row["cohort"][1], "model": row["cohort"][2],
             "prompt_tokens": row["prompt"], "completion_tokens": row["output"], "wall_ms": row["wall"],
             "native_visit": tasks.identity(row["visit"]) if row["visit"] else None,
             "attempt": row["visit"].get("attempt"), "result": row["visit"].get("result"),
             "issues": row["visit"].get("issues", [])}
            for row in rows
        ]
    return {**result, "sha256": tasks.identity(result)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("order")
    parser.add_argument("--visits", type=Path)
    parser.add_argument("--start", type=timestamp)
    parser.add_argument("--end", type=timestamp)
    parser.add_argument("--lookback-minutes", type=int, default=60)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--active-only", action="store_true")
    parser.add_argument("--include-audit", action="store_true",
                        help="Include call metadata for evidence review without prompts or replies.")
    args = parser.parse_args()
    os.umask(0o077)
    end = args.end or datetime.now(UTC).replace(second=0, microsecond=0)
    start = args.start or end - timedelta(minutes=args.lookback_minutes)
    if start >= end or not args.capture.is_dir():
        parser.error("Provide an existing capture directory and a nonempty measurement window")
    if args.visits is not None and not args.visits.is_dir():
        parser.error("Provide an existing native visit directory")
    if args.active_only:
        if args.visits is None:
            parser.error("--active-only requires the native visit directory")
        if any((args.visits.parent / marker).is_file() for marker in ("offline_review.json", "offline_gap.json")):
            return
    if args.output.resolve().is_relative_to(args.capture.resolve()) or (
        args.visits is not None and args.output.resolve().is_relative_to(args.visits.resolve())
    ):
        parser.error("Save derived data outside the input logs")
    result = snapshot(args.capture, args.order, start, end, args.visits, include_audit=args.include_audit)
    tasks.save(args.output, result)
    print(json.dumps({key: result[key] for key in ("sha256", "captured_calls", "cohorts")}, separators=(",", ":")))


if __name__ == "__main__":
    main()
