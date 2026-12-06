"""Read-only operator view of aligned SWE.2 work and its evidence checkpoints."""
from __future__ import annotations

from ..inspection import process_acceptance
from . import swe2_acceptance as storage


STEPS = {
    "intake": "SWE.1 handoff",
    "source_reconciliation": "Sources & assumptions",
    "architecture_authoring": "Architecture design",
    "freeze": "Validate & freeze",
    "independent_inspection": "Independent inspection",
    "rework": "Rework",
    "acceptance_and_handoff": "Acceptance & handoff",
}
ACTIVE = {
    "INTAKE": "intake", "RECONCILING": "source_reconciliation", "AUTHORING": "architecture_authoring",
    "VALIDATING": "freeze", "FROZEN": "freeze", "INSPECTING": "independent_inspection",
    "REWORK_ROUTE": "rework", "REWORKING": "rework", "INSPECTION_GATE": "acceptance_and_handoff",
}


def note(label, text):
    return {"label": label, "text": str(text)}


def quantity(count, singular, plural):
    return f"{count} {singular if count == 1 else plural}"


def checkpoint(rows, *, updated_at, summary, groups=()):
    return {"state": "complete", "updated_at": updated_at, "summary": summary,
            "details": list(rows), "groups": list(groups)}


def current_reviews(run, doc, activity, baseline):
    if not baseline or activity.get("state") == "VALIDATING":
        return {}
    try:
        saved = storage.read(run / "review-checkpoint.json")
        fingerprint = saved.pop("sha256")
        if (saved["baseline"] == baseline and saved["inputs"] == doc["inputs"]
                and saved["policy"] == doc["policy"]["sha256"] and storage.identity(saved) == fingerprint):
            return {scope: review for scope, review in saved["reviews"].items()
                    if review["verified_baseline"] == baseline}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def inspection_groups(assignments, reviews):
    groups = []
    for scope, assigned in assignments.items():
        review = reviews.get(scope, {})
        items = review.get("items", [])
        practices = review.get("asil_b", [])
        authority_findings = review.get("authority_findings", [])
        assumptions = review.get("upstream_assumptions") or review.get("pending_upstream_assumptions", [])
        failed = {r["parent_check"] for r in practices if r["verdict"] == "FAIL"} | {r["id"] for r in authority_findings}
        if any(r["verdict"] == "FAIL" for r in assumptions):
            failed.add("SWE2-10")
        reused = set(assigned if review.get("reused") else review.get("reused_checks", []))
        passed = {r["id"] for r in items if r["verdict"] == "PASS" and r["id"] not in failed}
        checked = {r["id"]: r for r in items}
        details = []
        for check in assigned:
            row = checked.get(check)
            result = "Pending" if row is None else "Passed · reused" if check in passed & reused else (
                "Passed" if check in passed else "Finding")
            origin = review.get("reused_check_sources", {}).get(check, {})
            source = origin.get("order") or (review.get("inspection_order") if check in reused else None)
            text = " · ".join(part for part in (result, source, row and row.get("evidence"), row and row.get("correction")) if part)
            details.append(note(check, text))
        for row in [*practices, *assumptions]:
            citations = [f"{ref['path']} · {ref['excerpt']}" for ref in row.get("citations", [])]
            text = " · ".join(part for part in (row["verdict"], row.get("approach_assessment"), row.get("evidence"),
                                                *citations, row.get("correction")) if part)
            details.append(note(row["id"], text))
        for row in authority_findings:
            details.append(note(row["id"], "Source evidence finding · " + row["evidence"] + " · " + row["correction"]))
        groups.append({"id": scope, "judged": len(items), "passed": len(passed), "reused": len(passed & reused),
                       "total": len(assigned), "details": details})
    return groups


def _rework(activity, baseline):
    current = activity.get("repair_target") or {}
    attempts = activity.get("repair_attempts", 0)
    closed = activity.get("closed_repairs", [])
    if not current and not closed:
        return {}
    details = [note("Finding", current.get("id", "")), note("Closure condition", current.get("closure", ""))] if current else []
    if current and current.get("verified_candidate") == baseline:
        details.extend(note(label, value) for label, value in current.get("checklist", {}).items())
    details.extend(note("Verified closure", row["id"]) for row in closed)
    return {"state": "working" if current else "complete",
            "summary": f"{quantity(len(closed), 'verified closure', 'verified closures')} · "
                       f"{quantity(attempts, 'author attempt', 'author attempts')}",
            "updated_at": activity.get("repair_updated_at"), "details": details}


def view(run, doc, activity, acceptance):
    records = activity.get("step_evidence", {})
    stage = activity.get("state")
    baseline = acceptance.get("baseline") or activity.get("baseline")
    active = ACTIVE.get(stage)
    result = acceptance["status"]
    sealed = acceptance["sealed"]
    interrupted = result == "INFRASTRUCTURE_INTERRUPTED"
    settled = sealed and result in {"PASS", process_acceptance.WITH_FINDINGS}
    reviews = current_reviews(run, doc, activity, baseline)
    groups = inspection_groups(doc["policy"]["checks"], reviews)
    totals = {key: sum(group[key] for group in groups) for key in ("judged", "passed", "reused", "total")}
    if (not reviews and activity.get("progress") and stage == "INSPECTING"
            and not activity.get("inspection_updated_at") and not (run / "review-checkpoint.json").exists()):
        # Older orders published validated aggregate counts without unit details.
        totals.update({k: activity["progress"][k] for k in ("judged", "passed", "total") if k in activity["progress"]})
        groups = []
    observed = totals["judged"]
    inspections = {"state": "complete" if observed and observed == totals["total"] else "pending",
                   "summary": f"{observed}/{totals['total']} judged · {totals['passed']} passed · {totals['reused']} reused",
                   "updated_at": activity.get("inspection_updated_at") or (activity.get("verified_at") if observed else None),
                   "groups": groups, "totals": totals,
                   "current_scope": activity.get("scope") if stage == "INSPECTING" and observed < totals["total"] else None}
    prior = acceptance.get("evidence") if acceptance.get("score_is_prior") else None
    if prior and prior.get("total"):
        inspections["previous_baseline_score"] = {key: prior[key] for key in ("passed", "total")}
    pending_assumptions = reviews.get("whole_architecture", {}).get("pending_upstream_assumptions", [])
    if pending_assumptions:
        expected = doc["source"].get("assumption_sources", {})
        verified_ids = {row["id"] for row in pending_assumptions}
        if verified_ids <= expected.keys():
            inspections["assumption_progress"] = {"judged": len(verified_ids), "total": len(expected)}
    if not observed and activity.get("inspection_updated_at"):
        inspections["summary"] = "Current inspection checkpoint unavailable"
    if sealed or interrupted:
        if interrupted or stage == "BLOCKED":
            active = active or activity.get("failed_step")
        active = active or "acceptance_and_handoff"
    current_score = acceptance.get("evidence") if not acceptance.get("score_is_prior") and stage != "VALIDATING" else None
    score = f"{current_score['passed']}/{current_score['total']} passed" if current_score and current_score.get("total") else ""
    threshold = acceptance["settings"]["threshold"]
    disposition = {"PASS": "Passed", process_acceptance.WITH_FINDINGS: "Passed with findings",
                   process_acceptance.MANUAL: "Manual rework required", "BLOCKED": "Blocked"}.get(result, "Pending")
    accept = {"state": "complete" if settled else "pending",
              "summary": " · ".join(filter(None, (disposition if sealed else None, score, f"With-findings threshold > {threshold}%"))),
              "updated_at": activity.get("updated_at") if sealed or stage == "INSPECTION_GATE" else None,
              "details": [note("Gate decision", disposition), note("Manual rework", "Enabled" if acceptance["settings"]["manual_rework"] else "Off"),
                          note("Open findings", len(current_score.get("findings", [])) if current_score else "Pending"),
                          note("Mandatory holds", ", ".join(current_score.get("holds", [])) or "None recorded") if current_score else note("Mandatory holds", "Pending"),
                          note("SWE.3", "Handoff evidence ready" if settled else "Waiting for accepted architecture")]}
    rework = _rework(activity, baseline)
    if settled and not rework:
        rework = {"state": "skipped", "summary": "No rework needed"}
    elif rework.get("state") == "working":
        if settled:
            rework = {**rework, "state": "complete", "summary": rework["summary"] + " · Remaining findings carried forward"}
        elif sealed or interrupted:
            rework["state"] = "blocked"
        elif active != "rework":
            rework["state"] = "waiting"
    records = {**records, "independent_inspection": inspections, "rework": rework,
               "acceptance_and_handoff": accept}
    if not records.get("intake") and doc["source"].get("baseline"):
        records["intake"] = checkpoint([note("SWE.1 baseline", doc["source"]["baseline"])],
                                       updated_at=doc["created_at"], summary="SWE.1 baseline bound to order")
    cells = []
    for key, title in STEPS.items():
        recorded = records.get(key, {})
        state = recorded.get("state", "pending")
        if key == "source_reconciliation" and state == "pending" and stage == "AUTHORING":
            state = "working"
            recorded = {"summary": "Checking sources during architecture authoring"}
        if key == active and not settled and stage != "FROZEN":
            state = "blocked" if sealed or interrupted else "working"
            if not recorded.get("summary"):
                summary = {"AUTHORING": "Drafting the HAL and LL architecture", "VALIDATING": "Checking the PlantUML and trace evidence"}
                recorded = {**recorded, "summary": summary.get(stage)}
        if key == "independent_inspection" and observed and observed == totals["total"] and state != "blocked":
            state = "complete"
        if key == active and activity.get("author_validation_findings"):
            recorded = {**recorded, "details": [*recorded.get("details", []),
                        *[note("Validation finding", row) for row in activity["author_validation_findings"]]]}
        cells.append({**recorded, "id": key, "title": title, "state": state})
    return {"order": doc["work_order"], "baseline": baseline, "cells": cells, "active": active,
            "updated_at": activity.get("updated_at"), "last_verified_at": activity.get("verified_at"),
            "reason": acceptance.get("reason"), "interrupted": interrupted}
