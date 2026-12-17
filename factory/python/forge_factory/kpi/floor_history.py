"""Store small timestamped KPI samples and read bounded trend series."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..common import canonical_json, sha256_bytes

SERIES_FILTERS = ("phase", "measure", "status", "quantile")
BACKFILL_METRICS = {"K02", "K03", "K04", "K05", "K16", "K17", "K18"}
RANGES = {1: 15 * 60, 7: 3 * 3600, 30: 86400}


def atomic_write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        staged = Path(file.name)
        try:
            file.write(canonical_json(doc) + b"\n")
            file.close()
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def record(directory: Path, snapshot: dict, *, historical: bool = False) -> None:
    end = snapshot["snapshot"]["window_end"]
    stamp = datetime.fromisoformat(end)
    if not historical:
        stamp = stamp.replace(minute=stamp.minute // 5 * 5, second=0, microsecond=0)
    path = directory / stamp.strftime("%Y%m%dT%H%MZ.json")
    if path.exists():
        return
    names = snapshot["names"]
    points = {}
    for row in snapshot["floor_metrics"]:
        metric = row["metric_id"]
        if historical and metric not in BACKFILL_METRICS:
            continue
        qualifier = {key: row["filters"][key] for key in SERIES_FILTERS if key in row["filters"]}
        key = "|".join((metric, *(str(value) for value in qualifier.values())))
        note = [str(value).replace("READY_FOR_OFFLINE_REVIEW", "Review-ready").replace("BLOCKED", "Blocked")
                for value in qualifier.values()]
        points[key] = {"label": " · ".join([names[metric], *note]), "unit": row["unit"],
                       "value": row["value"], "sample": row["sample_count"], "status": row["status"]}
    points["phase-handoffs"] = {"label": "Accepted phase handoffs", "unit": "count",
                               "value": sum(snapshot["phase_output"].values()), "status": "MEASURED",
                               "sample": sum(snapshot["phase_output"].values())}
    for metric, value in snapshot["recovery_time"].items():
        points["recovery-" + metric] = {"label": "Autonomous recovery time · " + metric, "unit": "seconds",
                                      "value": value, "sample": snapshot["recovery_samples"],
                                      "status": "MEASURED" if value is not None else "NOT_APPLICABLE"}
    body = {"at": end, "scope": snapshot["scope"], "window_days": snapshot["days"],
            "historical": historical, "source": snapshot["sha256"], "points": points}
    atomic_write(path, {**body, "sha256": sha256_bytes(canonical_json(body))})


def history(directory: Path, days: int, now: datetime | None = None) -> dict:
    width = RANGES[days]
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    start_name, end_name = (stamp.strftime("%Y%m%dT%H%MZ.json") for stamp in (cutoff, now))
    selected = {}
    for file in sorted(directory.glob("????????T????Z.json"), reverse=True):
        if not start_name <= file.name <= end_name or file.is_symlink():
            continue
        try:
            file_time = datetime.strptime(file.name, "%Y%m%dT%H%MZ.json").replace(tzinfo=UTC)
            bucket = int(file_time.timestamp()) // width
            if bucket in selected:
                continue
            with file.open("rb") as stream:
                body = json.loads(stream.read(128 * 1024))
            expected = body.pop("sha256")
            stamp = datetime.fromisoformat(body["at"])
            if expected != sha256_bytes(canonical_json(body)) or not cutoff <= stamp <= now:
                continue
            if int(stamp.timestamp()) // width == bucket:
                selected[bucket] = body
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    rows = [selected[key] for key in sorted(selected)]
    if not rows:
        return {"days": days, "timestamps": [], "series": []}
    scope, window = rows[-1]["scope"], rows[-1]["window_days"]
    rows = [row for row in rows if row["scope"] == scope and row["window_days"] == window]
    headers = {metric: point for row in rows for metric, point in row["points"].items()}
    return {"days": days, "scope": scope, "window_days": window,
            "timestamps": [row["at"] for row in rows], "backfilled": sum(row["historical"] for row in rows),
            "series": [{"id": metric, "label": point["label"], "unit": point["unit"],
                        "points": [{field: row["points"][metric][field] for field in ("value", "sample", "status")}
                                   if metric in row["points"] else None for row in rows]}
                       for metric, point in sorted(headers.items())]}
