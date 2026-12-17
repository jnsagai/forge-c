"""Publish aggregate model efficiency for one floor order without exposing its call records."""

import json
import os
from pathlib import Path

from . import improvement_efficiency as efficiency

COHORT_FIELDS = (
    "phase", "role", "model", "captured_calls", "exactly_matched_task_visits", "validated_tasks",
    "window_tokens_per_validated_task", "window_seconds_per_validated_task",
    "rejected_output_token_percent_of_matched_usage", "retry_token_denominator_calls",
)


def observation(order: str | None, now: float) -> dict | None:
    directory = os.environ.get("FORGE_FLOOR_EFFICIENCY_ROOT")
    if not directory or not efficiency.matches(efficiency.CODE, order) or "/" in order:
        return None
    root = Path(directory).resolve()
    path = root / order / "latest.json"
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            return None
        with path.open("rb") as stream:
            data = stream.read(efficiency.MAX_SNAPSHOT_BYTES + 1)
        if len(data) > efficiency.MAX_SNAPSHOT_BYTES:
            return None
        snapshot = json.loads(data)
        if not isinstance(snapshot, dict):
            return None
        recorded = snapshot.get("end_exclusive")
        proof = efficiency.project(snapshot, order, recorded)
        age = now - efficiency.timestamp(recorded).timestamp()
        if age < -90:
            return None
    except (OSError, ValueError, TypeError, OverflowError):
        return None
    return {
        "order": order,
        "start": proof["start"],
        "end": proof["end"],
        "age_s": max(0, round(age)),
        "stale": age >= 20 * 60,
        "calls": len(proof["calls"]),
        "invalid_captures": proof["invalid_captures"],
        "cohorts": [{key: cohort[key] for key in COHORT_FIELDS} for cohort in proof["cohorts"]],
    }
