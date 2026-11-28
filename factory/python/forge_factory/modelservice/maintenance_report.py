"""Read-only maintenance evidence projection over line and owner records."""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

ELIGIBLE = "ELIGIBLE_FOR_OFFLINE_REVIEW"
COMMIT = re.compile(r"[0-9a-f]{40}")


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{12}", value):
            return datetime.strptime(value, "%Y%m%d%H%M").replace(tzinfo=UTC)
        date = datetime.fromisoformat(value)
        return date.astimezone(UTC) if date.tzinfo is not None else None
    except ValueError:
        return None


def _rows(rows):
    return list({json.dumps(row, sort_keys=True): row for row in rows}.values())


def _records(path):
    if path is None:
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _owner_rows(path):
    if path is None or path.suffix == ".jsonl":
        return _records(path)
    document = json.loads(path.read_text())
    if not isinstance(document, dict):
        raise ValueError("OWNER_STATE_OBJECT_REQUIRED")
    imports = []
    for pid, row in (document.get("imported") or {}).items():
        refusal = row.get("reason_code") or str(row.get("rejected") or "").split(":", 1)[0]
        imports.append({"kind": "imported", "record_key": pid, "candidate": row.get("candidate"), "commit": row.get("commit"),
                        "at": row.get("at"), "origin": row.get("origin"),
                        "reason_code": refusal if re.fullmatch(r"[A-Z][A-Z0-9_]{1,80}", refusal) else None})
    deployed = [{"kind": "deploys", "commit": row.get("commit"), "at": row.get("at"),
                 "decision": row.get("decision"), "adopted": row.get("adopted")}
                for row in (document.get("deploys") or [])]
    return imports + deployed


def _elapsed(now, timestamps):
    known = [date for value in timestamps if (date := _timestamp(value)) is not None and date <= now]
    return (now - max(known)).total_seconds() if known else None


def handoffs(proposals, owner_rows, replays=(), *, evidence_scope):
    imports, deployments = {}, {}
    for row in _rows(owner_rows):
        if row.get("kind") == "imported":
            imports.setdefault(row.get("record_key"), []).append(row)
        if row.get("kind") == "deploys":
            deployments.setdefault(row.get("commit"), []).append(row)
    joined = []
    for pid, candidate in sorted({(p["proposal_id"], p["candidate_commit"]) for p in proposals}):
        volume = [p for p in proposals if p["proposal_id"] == pid and p["candidate_commit"] == candidate]
        eligible = any(p.get("outcome") == ELIGIBLE for p in volume)
        events = [e for e in imports.get(pid, []) if e.get("candidate") in (None, candidate)]
        successful = [e for e in events if e.get("candidate") == candidate and COMMIT.fullmatch(e.get("commit") or "")
                      and not e.get("reason_code")]
        mappings = {(e["commit"], e.get("origin")) for e in successful}
        conflicts = len(mappings) > 1 or any(e.get("candidate") not in (None, candidate) for e in imports.get(pid, []))
        imported, origin = next(iter(mappings)) if len(mappings) == 1 and not conflicts else (None, None)
        refused = sorted({e["reason_code"] for e in events if e.get("reason_code") and not e.get("commit")})
        imported_times = [t for e in successful if (t := _timestamp(e.get("at"))) is not None]
        deploys = [e for e in deployments.get(imported, []) if imported and e.get("decision") and imported_times
                   and (stamp := _timestamp(e.get("at"))) is not None and stamp >= min(imported_times)]
        deploy_times = [_timestamp(e["at"]) for e in deploys]
        scoped = [r for r in replays if deploy_times and r.get("proposal_id") == pid and r.get("candidate") == candidate
                  and r.get("fix_revision") == imported and r.get("revision") == imported and r.get("run_id")
                  and r.get("verdict") in ("SYMPTOM_ABSENT", "SYMPTOM_PRESENT")
                  and (stamp := _timestamp(r.get("at"))) is not None and stamp >= min(deploy_times)]
        joined.append({
            "proposal_id": pid, "candidate": candidate, "line_eligible": eligible,
            "owner_disposition": ("INTEGRITY_CONFLICT" if conflicts else "IMPORTED" if imported else
                                  "REFUSED" if refused else "UNKNOWN"),
            "owner_refusals": refused, "imported_commit": imported, "author_origin": origin,
            "deployment_evidence": _rows(deploys), "successor_replays": _rows(scoped),
            "evidence_scope": evidence_scope,
        })
    return joined


def report(attempts, proposals, owner_rows=(), replays=(), *, now, evidence_scope, line_decisions=()):
    groups = {}
    for row in _rows(attempts):
        if row.get("mode", "defect") == "defect":
            groups.setdefault(row["attempt_key"], []).append(row)
    dispositions, refusals, no_submission = Counter(), Counter(), Counter()
    line_keys = {(d.get("decision_id"), d.get("candidate"), d.get("decision")) for d in line_decisions}
    proposal_rows = list(proposals)
    attempt_proposals = set()
    orders = set()
    progress = []
    measured_gpu_s = []
    receipt_count = active = unknown_orders = 0
    for events in groups.values():
        # A late terminal event supersedes an open snapshot of the same attempt.
        row = max(events, key=lambda r: (bool(r.get("ended_at")), r.get("ended_at") or r.get("at") or "",
                                         json.dumps(r, sort_keys=True)))
        if order := row.get("work_order"):
            orders.add(order)
        else:
            unknown_orders += 1
        result = row.get("result") or {}
        pid, candidate = result.get("proposal_id"), result.get("candidate")
        if pid and COMMIT.fullmatch(candidate or ""):
            attempt_proposals.add((pid, candidate))
            outcome = result.get("outcome")
            if (result.get("promotion"), candidate, outcome) in line_keys:
                proposal_rows.append({"proposal_id": pid, "candidate_commit": candidate, "outcome": outcome})
        submission = result.get("submission") or {}
        active += int(not row.get("ended_at"))
        disposition = submission.get("disposition") or ("IN_PROGRESS" if not row.get("ended_at") else "UNKNOWN")
        dispositions[disposition] += 1
        if result.get("outcome") in ("NO_SUBMISSION", "SUBMISSION_REJECTED", "SUBMISSION_INTEGRITY_FAILURE",
                                     "SUBMISSION_PENDING"):
            no_submission[submission.get("reason") or disposition] += 1
        if disposition == "REQUEST_REJECTED":
            refusals[submission.get("reason", "UNKNOWN")] += 1
        if disposition == "VERIFIED_RECEIPT":
            receipt_count += 1
            progress.append(submission.get("at"))
        gpu_s = row.get("gpu_seconds")
        if isinstance(gpu_s, int | float) and not isinstance(gpu_s, bool) and math.isfinite(gpu_s) and gpu_s >= 0:
            measured_gpu_s.append(gpu_s)
    joined = handoffs(_rows(proposal_rows), owner_rows, replays, evidence_scope=evidence_scope)
    deployed = [p for p in joined if p["deployment_evidence"]]
    cleared = [p for p in deployed if any(r["verdict"] == "SYMPTOM_ABSENT" for r in p["successor_replays"])]
    local = [p for p in cleared if p["author_origin"] == "local_model" and p["line_eligible"]]
    comparable = [p for p in local if (p["proposal_id"], p["candidate"]) in attempt_proposals]
    progress.extend(e["at"] for p in deployed for e in p["deployment_evidence"])
    progress.extend(r["at"] for p in cleared for r in p["successor_replays"])
    gpu_complete = len(groups) == len(measured_gpu_s) and active == 0
    gpu_hours = sum(measured_gpu_s) / 3600 if gpu_complete else None
    return {
        "schema_version": "1.0", "evidence_scope": evidence_scope,
        "distinct_known_work_orders": len(orders), "attempts_without_order": unknown_orders,
        "defect_attempts": len(groups), "in_progress": active, "valid_receipts": receipt_count,
        "submission_dispositions": dict(dispositions), "broker_refusals": dict(refusals),
        "no_submission_reasons": dict(no_submission),
        "proposals": len({p["proposal_id"] for p in joined}), "candidates": len(joined),
        "line_eligible": sum(p["line_eligible"] for p in joined),
        "owner_refused": sum(p["owner_disposition"] == "REFUSED" for p in joined),
        "owner_unknown": sum(p["owner_disposition"] == "UNKNOWN" for p in joined),
        "owner_imported": sum(p["owner_disposition"] == "IMPORTED" for p in joined), "recorded_deployments": len(deployed),
        "recorded_deployments_by_origin": dict(Counter(p["author_origin"] or "unknown" for p in deployed)),
        "verified_scoped_fixes": len(cleared), "verified_local_model_fixes": len(local),
        "seconds_since_verified_progress": _elapsed(now, progress), "attempts_with_measured_gpu_time": len(measured_gpu_s),
        "measured_gpu_hours": gpu_hours, "verified_local_fixes_per_gpu_hour": len(comparable) / gpu_hours if gpu_hours else None,
        "handoffs": joined,
    }


def load_report(*, attempts: Path, owner_state: Path | None, proposals: Path | None, line_db: Path | None,
                replay_records: Path | None, line_decisions: Path | None, now, evidence_scope,
                line_cre_db: Path | None = None):
    from ..afo.queue import Store, default_path

    if attempts.suffix == ".jsonl":
        ledger = _records(attempts)
    else:
        raw = json.loads(attempts.read_text())
        ledger = [{"attempt_key": key, "mode": "defect", "at": row.get("started"), "ended_at": row.get("ended"),
                   **row} for key, row in raw.items() if key.startswith("defect:") and isinstance(row, dict)]
    proposal_rows = _records(proposals) if proposals else Store.maintenance_proposals(line_db or default_path())
    decisions = _records(line_decisions)
    if line_cre_db is not None:
        ids = sorted({pid for row in ledger if (pid := (row.get("result") or {}).get("promotion"))
                      and re.fullmatch(r"pd-[a-f0-9]{20}", str(pid))})
        if ids:
            uri = f"{line_cre_db.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as conn:
                decisions.extend({"decision_id": pid, "candidate": candidate, "decision": decision}
                                 for pid, candidate, decision in conn.execute(
                                     "SELECT decision_id,candidate,decision FROM cre_promotion_decisions WHERE "
                                     f"decision_id IN ({','.join('?' for _ in ids)})", ids))
    return report(ledger, proposal_rows, _owner_rows(owner_state), _records(replay_records),
                  now=now, evidence_scope=evidence_scope, line_decisions=decisions)
