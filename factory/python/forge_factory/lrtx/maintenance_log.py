"""Display allowlisted maintenance activity from the local factory's existing receipts."""

import json
import re
import stat
import tomllib
from datetime import UTC, datetime
from pathlib import Path

WINDOW_STEPS = {
    "drain_requested": "Requested a maintenance window",
    "lane_idle": "Confirmed the production lane was idle",
    "lane_model_stopped": "Paused the production model",
    "gpu_free_verified": "Confirmed the GPU was free",
    "tier_started": "Started the maintenance model service",
    "identity_verified": "Checked model service identity",
    "qualification_ran": "Recorded the repair attempt result",
    "tier_stopped": "Stopped the maintenance model service",
    "gpu_free_after_tier": "Released the maintenance GPU",
    "lane_model_restarted": "Restarted the production model",
    "lane_resumed": "Returned the GPU to the production lane",
}
OPERATIONS = {
    "read_case": ("Opened the maintenance case", "ANALYZING"),
    "list_sources": ("Listed available source files", "ANALYZING"),
    "read_source": ("Read source", "ANALYZING"),
    "write_source": ("Edited candidate source", "REPAIRING"),
    "edit_source": ("Edited candidate source", "REPAIRING"),
    "run_candidate_tests": ("Ran candidate tests", "TESTING"),
    "submit_candidate": ("Submitted a patch for independent review", "SUBMITTED"),
}
OUTCOMES = {
    "NO_SUBMISSION": "Attempt ended without a patch",
    "ELIGIBLE_FOR_OFFLINE_REVIEW": "Candidate passed the maintenance checks and is ready for offline review",
    "VETO_REJECTED": "The candidate was rejected by the maintenance checks",
    "REJECTED": "The candidate was rejected by the maintenance checks",
}
STATUSES = {"PASS", "FAIL", "DENIED", "ERROR", "BLOCKED", "SKIP"}
SOURCE = re.compile(r"src:(factory/python/(?:forge_factory|tests)/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.py)")
MAX_JSON = 2 * 1024 * 1024
MAX_LOG = 1024 * 1024
MAX_EVENTS = 60


def _read(path: Path, limit: int, *, tail: bool = False) -> bytes:
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode):
        raise OSError("Not a regular receipt")
    with path.open("rb") as stream:
        if tail and metadata.st_size > limit:
            stream.seek(-limit, 2)
            return stream.read(limit).partition(b"\n")[2]
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Receipt exceeds read limit")
    return data


def _json(path: Path) -> dict | None:
    try:
        value = json.loads(_read(path, MAX_JSON))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _tail(path: Path):
    try:
        lines = _read(path, MAX_LOG, tail=True).splitlines()
    except (OSError, ValueError):
        return
    for line in lines:
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            yield value


def _timestamp(value, *, minute=False) -> str | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        if minute:
            if not re.fullmatch(r"\d{12}", value):
                return None
            when = datetime.strptime(value, "%Y%m%d%H%M").replace(tzinfo=UTC)
        else:
            when = datetime.fromisoformat(value)
            if when.tzinfo is None:
                return None
    except ValueError:
        return None
    return when.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _window(root: Path, stamp: str, window_id) -> dict:
    if isinstance(window_id, str) and re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}", window_id):
        return _json(root / f"{window_id}.json") or {}
    prefix = f"{stamp[:8]}T{stamp[8:]}"
    records = [row for path in root.glob(f"{prefix}??Z-*.json")
               if (row := _json(path)) and row.get("dry_run") is False]
    return records[0] if len(records) == 1 else {}


def _configured_model(workspace: Path) -> str | None:
    try:
        doc = tomllib.loads(_read(workspace / ".forge-run/workflow.toml", MAX_JSON).decode())
        model = doc["run"]["model"]["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return model if isinstance(model, str) and re.fullmatch(r"[\w.:-]{1,100}", model, re.ASCII) else None


def _tool_event(row: dict, case: str, since: str):
    op, at = row.get("op"), _timestamp(row.get("ts_utc"))
    if (not isinstance(op, str) or op not in OPERATIONS or not at or at < since
            or row.get("role") != "afo-factory-maintainer" or row.get("run_id") != case):
        return None
    result = row.get("result")
    if not isinstance(result, dict):
        return None
    status = result.get("status")
    status = status if isinstance(status, str) and status in STATUSES else None
    label, stage = OPERATIONS[op]
    refs = result.get("artifact_refs")
    if op in {"read_source", "write_source", "edit_source"} and isinstance(refs, list):
        for ref in refs[:4]:
            if isinstance(ref, str) and (source := SOURCE.fullmatch(ref[:250])):
                label += f" · {Path(source[1]).name}"
                break
    if status != "PASS" and stage in {"REPAIRING", "SUBMITTED"}:
        label = "Candidate source edit" if stage == "REPAIRING" else "Candidate submission"
    return {"at": at, "kind": "tool", "label": label, "status": status}, stage


def observe(attempts: Path, service: Path, state: Path) -> dict:
    """Report the latest case from original timestamps and fixed event labels."""
    data = _json(attempts)
    if data is None:
        return {"available": False, "reason": "RECEIPTS_UNAVAILABLE"}
    rows = []
    for row in data.values():
        if not isinstance(row, dict):
            continue
        started = _timestamp(row.get("started"), minute=True)
        capa = row.get("capa_id")
        if started and isinstance(capa, str) and re.fullmatch(r"CAPA-[0-9]{1,8}", capa):
            rows.append((started, row))
    if not rows:
        return {"available": True, "case": None}

    started, row = max(rows, key=lambda item: item[0])
    stamp = row["started"]
    case = f"mnt-{row['capa_id'].lower()}-{stamp}"
    workspace = state / "maintenance-runs" / case
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    window_result = result.get("window") if isinstance(result.get("window"), dict) else {}
    window = _window(service / "windows-state/windows", stamp, window_result.get("window_id"))
    end = _timestamp(row.get("ended"), minute=True)
    now = datetime.now(UTC)
    outcome = window.get("outcome") or window_result.get("outcome")
    active = not end and not outcome and (now - datetime.fromisoformat(started)).total_seconds() < 3 * 3600
    stage = "PREPARING" if active else ("FINISHED" if end or outcome else "UNKNOWN")
    events = [{"at": started, "kind": "window", "label": "Maintenance attempt recorded"}]
    tier_at = tier_stopped_at = None
    for step in window.get("steps") or []:
        if not isinstance(step, dict) or not isinstance(step.get("step"), str):
            continue
        key, at = step["step"], _timestamp(step.get("at"))
        if key in WINDOW_STEPS and at:
            events.append({"at": at, "kind": "window", "label": WINDOW_STEPS[key]})
            if key == "tier_started":
                tier_at = at
            elif key == "tier_stopped":
                tier_stopped_at = at
    if active and tier_at:
        stage = "STARTING"

    for run in (workspace, workspace.with_name(case + "-resume")):
        for row_event in _tail(run / "evidence/tool-results.jsonl"):
            if observed := _tool_event(row_event, run.name, started):
                event, tool_stage = observed
                events.append(event)
                can_advance = tool_stage != "ANALYZING" or stage in {"PREPARING", "STARTING", "ANALYZING"}
                if active and can_advance and (tool_stage == "TESTING" or event["status"] == "PASS"):
                    stage = tool_stage

    model = _configured_model(workspace)
    if tier_at and model:
        for item in _tail(service / "tier-state/outcomes.jsonl"):
            at = _timestamp(item.get("ts"))
            status = item.get("status")
            if (item.get("tenant_id") == "forge-qual" and item.get("model") == model
                    and at and tier_at <= at and (not tier_stopped_at or at <= tier_stopped_at)
                    and (not end or at[:16] <= end[:16]) and type(status) is int and 100 <= status <= 599):
                label = "Model request completed" if status == 200 else f"Model request returned HTTP {status}"
                events.append({"at": at, "kind": "model", "label": label})

    if end:
        code = result.get("outcome")
        label = OUTCOMES.get(code, "Maintenance attempt ended") if isinstance(code, str) else "Maintenance attempt ended"
        events.append({"at": end, "kind": "window", "label": label, "precision": "minute"})

    gpu = None
    if active and tier_at and not tier_stopped_at:
        for sample in _tail(service / "qual-lane/state/llm-gateway/usage.jsonl"):
            at = _timestamp(sample.get("ts_utc"))
            value = sample.get("sample")
            reading = value.get("gpu") if isinstance(value, dict) else None
            utilization = reading.get("util_pct") if isinstance(reading, dict) else None
            if at and at >= tier_at and type(utilization) in (int, float) and 0 <= utilization <= 100:
                if 0 <= (now - datetime.fromisoformat(at)).total_seconds() <= 30:
                    gpu = {"at": at, "utilization": round(utilization)}

    wo = row.get("work_order")
    return {"available": True, "case": case, "capa": row["capa_id"], "stage": stage,
            "order": wo if isinstance(wo, str) and re.fullmatch(r"WO-[A-Za-z0-9_-]{1,120}", wo) else None,
            "model": model, "gpu": gpu, "events": sorted(events, key=lambda item: item["at"], reverse=True)[:MAX_EVENTS]}
