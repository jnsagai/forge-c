#!/usr/bin/env python3
"""Summarize native Forge-C observation receipts without counting drafts as deliveries."""

import argparse
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


def summarize(samples, order, run):
    rows = sorted(
        (row for row in samples if row.get("connection") == "CURRENT" and row.get("order") == order
         and row.get("fabro_run_id") == run and row.get("qualification") is False),
        key=lambda row: datetime.fromisoformat(row["observed_at"]),
    )
    if len(rows) < 2:
        raise ValueError("Two current observations of the same production run are required")
    start, end = rows[0], rows[-1]
    hours = (datetime.fromisoformat(end["observed_at"]) - datetime.fromisoformat(start["observed_at"])).total_seconds() / 3600
    if hours <= 0:
        raise ValueError("Observation duration must be positive")
    accepted = {row["disposition"]["receipt_sha256"] for row in rows
                if row.get("verified_full_pass") is True and row.get("disposition", {}).get("receipt_sha256")}
    stage_samples = Counter(row.get("stage", {}).get("stage", "UNKNOWN") for row in rows)
    return {
        "schema": "forge-c/heterogeneous-baseline/1", "order": order, "run": run,
        "first_observed_at": start["observed_at"], "last_observed_at": end["observed_at"],
        "observations": len(rows), "window_hours": round(hours, 4), "latest_native_status": end.get("fabro"),
        "verified_handoffs_observed": len(accepted),
        "verified_handoffs_per_observed_hour": round(len(accepted) / hours, 4),
        "qualification_throughput": None, "stage_observation_counts": dict(sorted(stage_samples.items())),
        "first_stage": start.get("stage"), "last_stage": end.get("stage"),
        "first_receipt_counts": start.get("receipts"), "last_receipt_counts": end.get("receipts"),
        "latest_gpu_sample": end.get("gpu"), "review_queue_occupancy": None,
        "author_inspector_stage_durations": None,
    }


def summarize_visits(detail, baseline):
    order = baseline["order"]
    if detail.parent.name != order or not (detail / "tasks").is_dir():
        raise ValueError("Visit data must belong to the baseline order")
    start = datetime.fromisoformat(baseline["first_observed_at"])
    end = datetime.fromisoformat(baseline["last_observed_at"])
    by_role = defaultdict(list)
    evidence = []
    for path in sorted((detail / "tasks").glob("*/*.visit-*.json")):
        if path.is_symlink():
            continue
        data = path.read_bytes()
        visit = json.loads(data)
        if visit.get("task") != path.parent.name or visit.get("key") != path.name.partition(".")[0]:
            continue
        at = datetime.fromisoformat(visit["at"].replace("Z", "+00:00"))
        role = visit.get("role")
        if start <= at < end and role in {"swe3-author", "swe3-inspector"}:
            by_role[role].append(visit)
            evidence.append([str(path.relative_to(detail)), hashlib.sha256(data).hexdigest()])
    roles = {}
    for role, visits in sorted(by_role.items()):
        wall = sorted(visit["wall_ms"] / 1000 for visit in visits if type(visit.get("wall_ms")) in (int, float))
        first = [visit for visit in visits if visit["attempt"] == 1]
        roles[role] = {
            "visits": len(visits), "latency_samples": len(wall),
            "median_seconds": round(statistics.median(wall), 3) if wall else None,
            "p95_seconds": round(wall[math.ceil(0.95 * len(wall)) - 1], 3) if wall else None,
            "first_attempts": len(first), "first_attempt_valid": sum(visit["result"] == "VALID" for visit in first),
            "visit_status": dict(Counter(visit["result"] for visit in visits)),
        }
    digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"order": order, "start_inclusive": start.isoformat(), "end_exclusive": end.isoformat(),
            "visit_evidence_sha256": digest, "role_visits": roles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--order", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prefix-bytes", type=int, help="Reproduce a prior snapshot of an append-only observation file")
    parser.add_argument("--visits", type=Path, help="Attach role request latency from this native detailed-design directory")
    args = parser.parse_args()
    if args.prefix_bytes is not None and args.prefix_bytes < 1:
        parser.error("The observation prefix must be positive")
    with args.observations.open("rb") as source:
        data = source.read() if args.prefix_bytes is None else source.read(args.prefix_bytes)
    if args.prefix_bytes is not None and len(data) != args.prefix_bytes:
        parser.error("The observation file is shorter than the saved prefix")
    result = summarize((json.loads(line) for line in data.splitlines() if line.strip()), args.order, args.run)
    result["observation_input_sha256"] = hashlib.sha256(data).hexdigest()
    result["observation_input_bytes"] = len(data)
    if args.visits:
        result["native_task_visits"] = summarize_visits(args.visits, result)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()
