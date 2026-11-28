#!/usr/bin/env python3
"""Verify the evidence and regenerate the offline analysis tables with the standard library."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
from datetime import datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
TIER_OK = {200, "200"}
SENSITIVE = re.compile(
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|"
    r"\b(?:gh[pousr]_[a-zA-Z0-9]{20,}|github_pat_[a-zA-Z0-9_]{20,}|"
    r"sk-[a-zA-Z0-9_-]{20,}|AKIA[A-Z0-9]{16}|eyJ[a-zA-Z0-9_-]{10,}\.eyJ[a-zA-Z0-9_-]+\.)|"
    r"(?:/home/|/mnt/data/|/media/|smb://|ssh://|https?://)|"
    r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2[0-9]|3[01])|100\.(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))"
    r"\.\d{1,3}\.\d{1,3}\b"
)
FORBIDDEN_KEYS = {"raw_prompt", "prompt", "response", "reasoning_content", "authorization", "api_key",
                  "password", "private_key", "launch_nonce", "provider_instance", "native_context",
                  "input_manifest_ref", "workspace_path", "argv", "message"}


def parsed_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def check_content(obj, name):
    if isinstance(obj, dict):
        if set(obj) & FORBIDDEN_KEYS:
            raise ValueError(f"{name}: prohibited field")
        for v in obj.values():
            check_content(v, name)
    elif isinstance(obj, list):
        for v in obj:
            check_content(v, name)
    elif isinstance(obj, str) and SENSITIVE.search(obj):
        raise ValueError(f"{name}: sensitive content pattern")


def read_data(data):
    catalog = json.loads((data / "catalog.json").read_text())
    start = parsed_time(catalog["window_start_inclusive"])
    end = parsed_time(catalog["window_end_exclusive"])
    if (end - start).total_seconds() != 30 * 24 * 3600:
        raise ValueError("catalog does not cover a 30-day window")
    datasets = catalog["datasets"]
    expected = {"catalog.json", *(item["file"] for item in datasets.values())}
    if {p.name for p in data.iterdir()} != expected:
        raise ValueError("catalog does not match data directory")
    records = {}
    for name, item in datasets.items():
        path = data / item["file"]
        raw = path.read_bytes()
        if len(raw) != item["bytes"] or hashlib.sha256(raw).hexdigest() != item["sha256"]:
            raise ValueError(f"{name}: evidence hash or size mismatch")
        opened = gzip.open if path.suffix == ".gz" else open
        rows = []
        previous = start
        with opened(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                stamp = parsed_time(row["at"])
                if not previous <= stamp < end or "time_basis" not in row:
                    raise ValueError(f"{name}: record time outside window or out of order")
                check_content(row, name)
                rows.append(row)
                previous = stamp
        if len(rows) != item["rows"]:
            raise ValueError(f"{name}: row count mismatch")
        if rows and (rows[0]["at"], rows[-1]["at"]) != (item["first"], item["last"]):
            raise ValueError(f"{name}: coverage boundaries mismatch")
        records[name] = rows
    return catalog, records


def counts(rows, field):
    return dict(Counter(row.get(field) or "UNRECORDED" for row in rows))


def maintenance_results(attempts):
    group = defaultdict(Counter)
    for row in attempts:
        outcome = row["result"].get("outcome")
        if row.get("ended_at"):
            status = outcome or row.get("window", {}).get("outcome") or "UNRECORDED"
        else:
            status = "IN_PROGRESS_AT_CUTOFF"
        group[row["mode"]][status] += 1
    return {k: dict(v) for k, v in group.items()}


def compose(c, d):
    orders = d["afo_work_orders"]
    workspaces = d["workspaces"]
    packages = [r for r in workspaces if r.get("terminal") and r["package"].get("package_status")]
    attempts = d["maintenance_attempts"]
    imports = [r for r in d["owner_deployer_state"] if r["kind"] == "imported"]
    deployed = [r for r in d["owner_deployer_state"] if r["kind"] == "deploys"]
    successes = [r for r in imports if r.get("commit")]
    maint_ids = {r["result"].get("proposal_id") for r in attempts if r["result"].get("proposal_id")}
    proposal_ids = {r.get("proposal_id") for r in d["afo_maintainer_proposals"] if r.get("proposal_id")}
    model_imports = [r for r in successes if r.get("record_key") in maint_ids | proposal_ids and r["origin"] != "operator_named"]
    observed_deployed = [r for r in model_imports if any(v.get("commit") == r["commit"] for v in deployed)]
    windows = d["model_windows"]
    executed = [r for r in windows if r.get("dry_run") is False]
    model_requests = [r for r in d["model_service_outcomes"] if "status" in r and "tenant_id" in r]
    result = {
        "window": [c["window_start_inclusive"], c["window_end_exclusive"]],
        "records": sum(item["rows"] for item in c["datasets"].values()),
        "datasets": len(c["datasets"]),
        "workspaces": len(workspaces),
        "terminal_workspace_packages": counts([r["package"] for r in packages], "package_status"),
        "work_order_rows_by_state": counts(orders, "state"),
        "work_order_rows_by_scope": counts(orders, "tenant_scope"),
        "native_attempt_rows": len(d["afo_attempts"]),
        "native_attempts_with_run_id": sum("fabro_run_id" in r for r in d["afo_attempts"]),
        "lifecycle_events": len(d["afo_lifecycle_events"]),
        "recovery_plans_by_status": counts(d["afo_recovery_plans"], "status"),
        "maintenance_attempts_by_mode": maintenance_results(attempts),
        "windows_by_dry_run": {"dry_run": sum(r.get("dry_run") is True for r in windows), "executed_mode": len(executed),
                               "mode_missing": sum("dry_run" not in r for r in windows)},
        "executed_window_rows_by_outcome": counts(executed, "outcome"),
        "deployer_state_deploy_rows": len(deployed),
        "import_rows": len(imports),
        "import_rows_with_commit": len(successes),
        "operator_named_import_rows_with_commit": sum(r["origin"] == "operator_named" for r in successes),
        "model_proposal_id_confirmed_import_and_deploy_rows": len(observed_deployed),
        "owner_failure_observations": len(d["owner_cre_failure_observations"]),
        "owner_capa_snapshot_by_state": counts(d["owner_cre_capa"], "state"),
        "owner_promotion_decisions_by_result": counts(d["owner_cre_promotion_decisions"], "decision"),
        "owner_intervention_rows_by_actor": counts(d["owner_interventions"], "actor_role"),
        "owner_auto_action_rows": len(d["owner_auto_actions"]),
        "job_experience_rows": len(d["job_experience"]),
        "learning_disposition_snapshot_by_state": counts(d["learning_dispositions"], "state"),
        "lesson_snapshot_by_state": counts(d["lessons"], "state"),
        "lesson_usage_rows": len(d.get("lesson_usage", [])),
        "validated_item_rows": len(d["validated_items"]),
        "model_service_request_rows": len(model_requests),
        "model_service_request_rows_by_status": {str(k): n for k, n in counts(model_requests, "status").items()},
        "model_service_success_rows_by_model": counts([r for r in model_requests if r["status"] in TIER_OK], "model"),
        "live_revision": next((r.get("commit") for r in reversed(d["owner_deployer_state"]) if r["kind"] == "live_snapshot"), None),
    }
    return result


def daily_rows(d):
    totals = defaultdict(Counter)
    groups = {
        "queue_orders_created": "afo_work_orders",
        "supervisor_lifecycle_events": "afo_lifecycle_events",
        "gate_events": "gate_events",
        "maintenance_attempts_started": "maintenance_attempts",
        "independent_observer_ticks": "observer_ticks",
        "operator_interventions_logged": "owner_interventions",
        "owner_capa_transition_rows": "owner_cre_capa_history",
    }
    for counter, dataset in groups.items():
        for row in d[dataset]:
            if row["time_basis"] == "source":
                totals[row["at"][:10]][counter] += 1
    for row in d["workspaces"]:
        if row.get("terminal"):
            status = row["package"].get("package_status")
            if status == "BLOCKED":
                totals[row["terminal"][:10]]["blocked_workspace_packages"] += 1
            elif status == "READY_FOR_OFFLINE_REVIEW":
                totals[row["terminal"][:10]]["ready_workspace_packages"] += 1
    fieldnames = ["day_utc", *groups, "blocked_workspace_packages", "ready_workspace_packages"]
    return table(fieldnames, ({"day_utc": day, **{key: tally[key] for key in fieldnames[1:]}}
                              for day, tally in sorted(totals.items())))


def tim_rows(d):
    cycles, decisions, partials, cases = defaultdict(list), {}, {}, defaultdict(set)
    for row in d["inspection_cycles"]:
        if row.get("phase") == "SWE.1":
            cycles[row["work_order"]].append(row)
    for row in d["gate_events"]:
        if row.get("phase") == "SWE.1" and row.get("step") == "route":
            decisions[row["work_order"]] = row["gate"]
    for row in d["swe1_attempt_evidence"]:
        if row["kind"] == "partial-review.json":
            partials[row["work_order"]] = row
    for row in d["owner_cre_capa_links"]:
        if row["kind"] == "WORK_ORDER" and row.get("ref"):
            cases[row["ref"]].add(row["capa_id"])
    rows = []
    for row in d["workspaces"]:
        order = row["work_order"]
        if not order.startswith("WO-F014-SWE1-TIMM-"):
            continue
        review = partials.get(order, {})
        gate = decisions.get(order, {})
        rows.append({
            "work_order": order, "launched_at": row.get("launch"), "terminal_at": row.get("terminal"),
            "revision": row["factory_revision"].get("commit"), "package": row["package"].get("package_status"),
            "swe1_inspection_records": len(cycles[order]), "final_route": gate.get("decision"),
            "failed_inspections": gate.get("failed_inspections"), "configured_loop_limit": gate.get("max_rework_cycles"),
            "threshold_receipt_status": review.get("status"), "passed": review.get("counts", {}).get("passed"),
            "total": review.get("counts", {}).get("total"), "percentage": review.get("percentage"),
            "threshold": review.get("settings", {}).get("threshold"), "blocking_holds": review.get("holds_count"),
            "capa_refs": "|".join(sorted(cases[order])),
        })
    return table(list(rows[0]) if rows else ["work_order"], rows)


def table(fieldnames, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true", help="verify saved summary and CSVs without changing them")
    opt = p.parse_args()
    catalog, datasets = read_data(HERE / "data")
    summary = compose(catalog, datasets)
    products = {
        "summary.json": json.dumps(summary, indent=2, sort_keys=True) + "\n",
        "daily.csv": daily_rows(datasets),
        "tim-history.csv": tim_rows(datasets),
    }
    for filename, expected in products.items():
        path = HERE / filename
        if opt.check:
            if path.read_text() != expected:
                raise ValueError(f"{filename}: summary does not match exported evidence")
        else:
            path.write_text(expected)
    print(f'Verified {summary["records"]} records in {summary["datasets"]} datasets')


if __name__ == "__main__":
    main()
