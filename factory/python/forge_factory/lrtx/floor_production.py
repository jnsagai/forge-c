"""Read the independent factory performance snapshot for the Plant Floor."""

import os
from pathlib import Path

from ..kpi.floor_snapshot import SCHEMA, owns_seal, read
from ..kpi.floor_history import history
from .progress_api import _ts

METRIC_FIELDS = ("metric_id", "status", "value", "unit", "sample_count", "numerator", "denominator",
                 "filters", "explanation")
WINDOW_TTL = 15 * 60


def historical_observation(days: int) -> dict:
    source = os.environ.get("FORGE_FLOOR_FACTORY_KPI_FILE")
    if not source:
        return {"days": days, "timestamps": [], "series": []}
    return history(Path(source).parent / "history", days)


def observation(now: float) -> dict | None:
    source = os.environ.get("FORGE_FLOOR_FACTORY_KPI_FILE")
    if not source:
        return None
    try:
        doc = read(Path(source))
        if doc.get("schema") != SCHEMA or not owns_seal(doc, "sha256"):
            return None
        snapshot = doc["snapshot"]
        start, end = (_ts(snapshot[field]) for field in ("window_start", "window_end"))
        if start is None or end is None or start >= end or end > now + 90:
            return None
        return {
            "scope": doc["scope"], "days": doc["days"], "sha256": doc["sha256"],
            "start": snapshot["window_start"], "end": snapshot["window_end"], "stale": now - end >= WINDOW_TTL,
            "phase_output": doc["phase_output"], "names": doc["names"], "recovery_time": doc["recovery_time"],
            "open_orders_older_than_seven_days": doc.get("open_orders_older_than_seven_days"),
            "recovery_samples": doc["recovery_samples"], "skipped_inputs": doc["skipped_inputs"],
            "metrics": [{key: row.get(key) for key in METRIC_FIELDS} for row in doc["floor_metrics"]],
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return None
