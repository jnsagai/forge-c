"""Build a sealed, model-free snapshot of the factory's production evidence."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..common import canonical_json, sha256_bytes, state_dir
from ..inspection.swe1_reassessment import floor_summary
from . import engine, service, sources
from .floor_history import atomic_write, record

SCHEMA = "forge-c/floor-factory-kpis/1"
MAX_BYTES = 2 * 1024 * 1024
ACCEPTED = {"PASS", "PASS_WITH_OPEN_FINDINGS"}
NATIVE = {"SWE.2": "architecture", "SWE.3": "detailed-design"}


def read(path: Path) -> dict:
    if not path.is_file() or path.is_symlink():
        return {}
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("KPI input exceeds the record limit")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("KPI input is not a record")
    return value


def owns_seal(data: dict, key: str) -> bool:
    return data.get(key) == sha256_bytes(canonical_json({k: v for k, v in data.items() if k != key}))


def lineage(order: str, manifests: dict) -> str:
    seen = set()
    current = order
    while current not in seen:
        seen.add(current)
        manifest = manifests[current]
        declared = (manifest.get("resume_lineage") or {}).get("root_work_order")
        previous = (manifest.get("resumed_from") or {}).get("source_work_order")
        parent = declared if declared != current else None
        if not parent:
            scope = (manifest.get("phase_scope") or {}).get("stop_after")
            source_scope = (manifests.get(previous, {}).get("phase_scope") or {}).get("stop_after")
            parent = previous if source_scope == scope else None
        if parent not in manifests:
            return sources.order_of(current, manifest)
        current = parent
    raise ValueError("Circular production order lineage")


def native_admission(folder: Path) -> dict:
    architecture = read(folder / "architecture/pilot-order.json")
    if (architecture.get("work_order") == folder.name
            and architecture.get("schema") == "forge-c/swe2-pilot-order/1"
            and owns_seal(architecture.get("policy") or {}, "sha256")
            and architecture.get("source", {}).get("execution_mode") == "gpu"):
        return {"created_at": architecture["created_at"], "phase_scope": {"stop_after": "SWE.2"},
                "resumed_from": {"source_work_order": architecture.get("resumed_from")}}
    detailed = read(folder / "detailed-design/order.json")
    if (detailed.get("work_order") == folder.name and detailed.get("phase") == "SWE.3"
            and detailed.get("through") == "handoff" and detailed.get("pilot_operations") == []
            and owns_seal(detailed, "order_sha256")):
        previous = Path(detailed.get("previous") or ".")
        return {"created_at": detailed["created_at"], "phase_scope": {"stop_after": "SWE.3"},
                "resumed_from": {"source_work_order": previous.parent.name}}
    return {}


def native_handoff(folder: Path, phase: str, order: str) -> str | None:
    native = folder / NATIVE[phase]
    receipt = read(native / "offline_review.json")
    if (receipt.get("work_order") != order or receipt.get("package_status") != "REVIEW_CANDIDATE"
            or receipt.get("phase_outcome") not in ACCEPTED or receipt.get("holds")
            or not owns_seal(receipt, "receipt_sha256")):
        return None
    if phase == "SWE.3":
        operations = receipt.get("full_operation_count")
        if (receipt.get("phase") != phase or receipt.get("handoff_to") != "SWE.4"
                or type(operations) is not int or operations < 1 or receipt.get("scope_count") != operations):
            return None
    status = read(native / "status.json")
    return status.get("verified_at") or status.get("updated_at") or status.get("at")


def collect():
    root = state_dir() / "workorders"
    if not root.is_dir():
        raise ValueError("No production work-order ledger configured")
    manifests, skipped = {}, 0
    for folder in sorted(root.iterdir()):
        workspace = folder / "workspace"
        try:
            manifest = read(workspace / ".forge-run/manifest.json") or native_admission(folder)
            if not manifest or not manifest.get("created_at"):
                continue
            profile = read(workspace / ".forge-run/model-profile.json")
            native = read(folder / "detailed-design/order.json")
            if profile.get("local_only") is False or native.get("pilot_operations"):
                continue
            if manifest.get("purpose") in {"QUALIFICATION", "DEMO", "BENCHMARK"}:
                continue
            manifests[folder.name] = manifest
        except (OSError, ValueError, TypeError):
            skipped += 1
    events, handoffs, closures = [], {}, {}
    for wo, manifest in manifests.items():
        try:
            logical = lineage(wo, manifests)
            ws = root / wo / "workspace"
            target = (manifest.get("phase_scope") or {}).get("stop_after")
            rows = sources.from_workspace(ws)
            if not rows:
                rows = [sources.ev("work_order.admitted", wo, sources._norm_ts(manifest["created_at"]), logical, wo,
                                   {"class": {}, "budgets": {}}, source_kind="native_order", source_ref=wo)]
            terminal = next((row for row in rows if row["type"] == "work_order.closed"), None)
            for row in rows:
                if target not in {None, "SWE.6"} and row["type"] in {"package.sealed", "work_order.closed"}:
                    continue
                events.append({**row, "order_id": logical})
            if terminal:
                closures.setdefault(logical, []).append(terminal["ts_utc"])
            if target == "SWE.1" and terminal and (
                floor_summary(ws) or any(row["type"] == "quality_gate.evaluated" and row.get("phase") == target
                                         and row["payload"].get("step") == "inspect"
                                         and row["payload"].get("result") in ACCEPTED for row in rows)
            ):
                handoffs.setdefault((logical, target), []).append(terminal["ts_utc"])
            for phase in NATIVE:
                at = native_handoff(root / wo, phase, wo)
                if at:
                    stamp = sources._norm_ts(at)
                    handoffs.setdefault((logical, phase), []).append(stamp)
                    closures.setdefault(logical, []).append(stamp)
            if target == "SWE.2":
                status = read(root / wo / "architecture/status.json")
                if status.get("state") in {"PASS", "PASS_WITH_OPEN_FINDINGS", "BLOCKED"} and status.get("updated_at"):
                    closures.setdefault(logical, []).append(sources._norm_ts(status["updated_at"]))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            skipped += 1
    for collector in (sources.from_supervisor_events, lambda: sources.from_incidents(read_only=True)):
        try:
            events.extend(collector())
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            skipped += 1
    return sources.dedup_sort(events), handoffs, closures, skipped


def build(scope: str, days: int, records=None, stamp: datetime | None = None) -> dict:
    events, handoffs, closures, skipped = records if records is not None else collect()
    start, end = service.window(days, stamp)
    events = [row for row in events if row["ts_utc"] <= end]
    snapshot = engine.snapshot(events, start, end, baselines=service.load_baselines())
    observed = engine.Engine(events, start, end)
    order_records = observed.orders()
    active = {order: item["latest_admitted"] for order, item in order_records.items()
              if item["latest_admitted"] <= end
              and not any(item["latest_admitted"] <= closed <= end for closed in closures.get(order, []))}
    end_epoch = engine.ts(end)
    older_orders = sum(end_epoch - engine.ts(admitted) >= 7 * 86400 for admitted in active.values())
    phase_output = Counter(phase for (_, phase), stamps in handoffs.items() if start <= min(stamps) <= end)
    floor_metrics = []
    for metric in snapshot["metric_values"]:
        row = dict(metric)
        if row["metric_id"] == "K18":
            row.update(value=len(active), numerator=len(active), sample_count=len(active), source_event_refs=[
                ref for order in sorted(active) for ref in order_records[order]["refs"]
            ][:200], explanation="Unique admitted lineages without a recorded terminal outcome.")
        if row["metric_id"] == "K20" and not row["sample_count"]:
            row.update(value=None, numerator=None, status="NOT_APPLICABLE",
                       explanation="No full package was available for this protection audit.")
        floor_metrics.append(row)
    restarts = [row for row in observed.of("incident.resolved") if row["payload"]["auto_restored"]]
    recovery_seconds = [engine.ts(row["ts_utc"]) - engine.ts(row["payload"]["detected_at"]) for row in restarts]
    body = {"schema": SCHEMA, "scope": scope, "days": days, "snapshot": snapshot,
            "floor_metrics": floor_metrics,
            "open_orders_older_than_seven_days": older_orders,
            "phase_output": {phase: phase_output[phase] for phase in ("SWE.1", *NATIVE)},
            "recovery_time": {name: engine.quantile(recovery_seconds, q) for name, q in (("p50", .5), ("p95", .95))},
            "recovery_samples": len(recovery_seconds),
            "source_counts": dict(Counter(row["type"] for row in observed.ev)),
            "skipped_inputs": skipped, "names": {item["id"]: item["name"] for item in engine.catalog()["metrics"]}}
    return {**body, "sha256": sha256_bytes(canonical_json(body))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--days", type=int, default=7, choices=(1, 7, 30))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backfill-days", type=int, choices=range(31), default=0, metavar="0–30")
    args = parser.parse_args()
    os.umask(0o077)
    records = collect()
    report = build(args.scope, args.days, records)
    atomic_write(args.output, report)
    history = args.output.parent / "history"
    record(history, report)
    if args.backfill_days:
        midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        for days_ago in reversed(range(args.backfill_days)):
            historical = build(args.scope, args.days, records, midnight - timedelta(days=days_ago))
            record(history, historical, historical=True)
    print(json.dumps({key: report[key] for key in ("sha256", "source_counts", "skipped_inputs", "phase_output")}))


if __name__ == "__main__":
    main()
