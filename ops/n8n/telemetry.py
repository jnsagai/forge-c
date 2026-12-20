"""Read the native supervisor's bounded health export. Never forward raw probe data."""

import collections
import dataclasses
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

PROBES = {"HEALTHY", "UNKNOWN", "DEGRADED", "DOWN"}
FAULTS = {
    "READINESS_FAILURE", "STAGE_STALL", "QUEUE_STALL", "MCP_HANDSHAKE_FAILURE",
    "DISK_PRESSURE", "STORE_NOT_WRITABLE", "DB_NOT_WRITABLE", "RAM_PRESSURE", "DASHBOARD_DOWN",
}
LIMIT = 1024 * 1024


@dataclasses.dataclass(frozen=True)
class Snapshot:
    reason: str
    fingerprint: str = ""
    facts: dict | None = None

    @property
    def healthy(self) -> bool:
        return self.reason == "healthy"


def project(data: dict, now: float, max_age: int) -> Snapshot:
    stamp = datetime.fromisoformat(data["last_poll"])
    if stamp.tzinfo is None or not -30 <= now - stamp.timestamp() <= max_age:
        return Snapshot("telemetry_stale")
    status = data["status"]
    probes, active = data["components"], data["active_incidents"]
    if (not isinstance(probes, list) or not probes or not isinstance(active, list)
            or not all(isinstance(item, str) and item for item in active)):
        return Snapshot("telemetry_invalid")
    counts = collections.Counter()
    faults = set()
    for probe in probes:
        state = probe["status"]
        if state not in PROBES or not isinstance(probe.get("id"), str):
            return Snapshot("telemetry_invalid")
        counts[state] += 1
        if state in {"DOWN", "DEGRADED"}:
            fault = probe.get("fault_type")
            if fault in FAULTS:
                faults.add(fault.lower())
            elif probe["id"] == "gpu:gpu_memory_pressure_when_available":
                faults.add("gpu_pressure")
            else:
                faults.add("unknown")
    if status == "UNKNOWN" or counts["UNKNOWN"] == len(probes):
        return Snapshot("telemetry_unknown")
    if status == "HEALTHY":
        if faults:
            return Snapshot("telemetry_inconsistent")
        return Snapshot("active_incidents" if active else "healthy")
    if status not in {"DEGRADED", "UNAVAILABLE"} or not faults:
        return Snapshot("telemetry_invalid")

    reason = "multiple_faults" if len(faults) > 1 else next(iter(faults))
    facts = {
        "reason": reason, "status": status, "counts": {key: counts[key] for key in sorted(PROBES)},
        "active_count": len(active), "faults": sorted(faults),
    }
    # Correlate a new native incident without exposing its identifiers or a poll timestamp.
    key = json.dumps([status, sorted(faults), sorted(active)])
    return Snapshot(reason, hashlib.sha256(key.encode()).hexdigest(), facts)


def read_health(path: Path, now: float, max_age: int) -> Snapshot:
    # service.py writes in place. Retry a partial write once, then fail closed.
    for attempt in range(2):
        try:
            with path.open("rb") as stream:
                raw = stream.read(LIMIT + 1)
            if len(raw) > LIMIT:
                return Snapshot("telemetry_oversize")
            return project(json.loads(raw), now, max_age)
        except OSError:
            return Snapshot("telemetry_missing")
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            if attempt == 0:
                time.sleep(0.05)
    return Snapshot("telemetry_invalid")
