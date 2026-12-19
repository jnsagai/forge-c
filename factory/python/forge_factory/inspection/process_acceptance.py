"""Engineering acceptance after quality rework ends, with per-process evidence adapters."""
from __future__ import annotations

import csv
import json
import sqlite3
import xml.etree.ElementTree as ET
from collections import Counter

from ..common import CONFIG_DIR, load_yaml, sha256_file, utc_now
from . import partial, recovery_findings, swe1_progress

MARKER = "process_acceptance"
MANUAL = "MANUAL_REWORK_REQUIRED"
WITH_FINDINGS = "PASS_WITH_OPEN_FINDINGS"
STOP_REASONS = {"NO_VERIFIED_PROGRESS", "QUALITY_REWORK_EXHAUSTED"}
REQ = partial.ARTIFACT
SWE1 = partial.PHASE
SET_REPORT = ".forge-run/lrtx/SWE.1/phase2/set-quality.json"


def binding(manifest):
    """Select the qualified profile at intake and freeze its content on the order."""
    from .recovery_context import selected

    if not (partial.in_scope(manifest) and partial.terminal_scope(manifest)
            and swe1_progress.enabled(manifest) and selected(manifest)):
        return None
    policy = load_yaml(CONFIG_DIR / "process-acceptance-policy.yaml")
    profile = policy["processes"][SWE1]
    if (manifest.get("purpose") != profile["purpose"] or manifest.get("swe1_level") != profile["level"]
            or manifest["phase_scope"]["stop_after"] != profile["stop_after"]):
        return None
    body = {"schema": policy["schema"], "version": policy["version"], "phase": SWE1,
            **policy["defaults"], **profile}
    if not _valid_policy(body):
        raise ValueError("Invalid process acceptance policy")
    return {**body, "sha256": partial.digest(body)}


def _valid_policy(body):
    return (body.get("schema") == "forge-c/process-acceptance/1" and body.get("version") == 1
            and body.get("phase") == SWE1 and body.get("stop_after") == SWE1
            and body.get("rework_policy") == "VERIFIED_PROGRESS"
            and body.get("purpose") == "ASPICE_ONLY" and body.get("level") == "functional"
            and type(body.get("threshold")) is int and partial.MINIMUM <= body["threshold"] <= 100
            and type(body.get("manual_rework")) is bool and bool(body.get("required_artifacts"))
            and bool(body.get("mandatory_checks")))


def selected(ws):
    return MARKER in partial.manifest_for(ws)


def _policy(manifest):
    from .recovery_context import selected as recovery

    stored = manifest[MARKER]
    body = {k: v for k, v in stored.items() if k != "sha256"}
    if (not _valid_policy(body) or partial.digest(body) != stored.get("sha256")
            or manifest.get("purpose") != body["purpose"] or not partial.terminal_scope(manifest)
            or not swe1_progress.enabled(manifest) or not recovery(manifest)):
        raise ValueError("Invalid process acceptance binding")
    return stored


def settings(con, manifest, policy):
    row = con.execute("SELECT config FROM policies WHERE wo = ?", (manifest["work_order"],)).fetchone() if con else None
    saved = json.loads(row[0]) if row else {}
    return {"threshold": policy["threshold"], "manual_rework": saved.get("manual_rework", policy["manual_rework"]),
            "enabled": saved.get("enabled", True), "revision": saved.get("revision", 0)}


def configure(ws, body, operator):
    manifest = partial.manifest_for(ws)
    policy = _policy(manifest)
    manual, enabled = body.get("manual_rework"), body.get("enabled")
    if type(manual) is not bool or type(enabled) is not bool or type(body.get("revision")) is not int:
        raise ValueError("Choose valid acceptance and manual rework settings.")
    with partial.database(create=True) as con:
        if is_manual_hold(ws) or partial.has_continuation(ws) or (ws / ".forge-run/package.json").exists():
            raise partial.Conflict("The order's acceptance decision is sealed. Apply changes to a new order.")
        old = settings(con, manifest, policy)
        if body["revision"] != old["revision"]:
            raise partial.Conflict("Settings changed. Reload and try again.")
        new = {**old, "manual_rework": manual, "enabled": enabled, "revision": old["revision"] + 1}
        wo = manifest["work_order"]
        con.execute("INSERT OR REPLACE INTO policies VALUES (?, ?)", (wo, json.dumps(new)))
        con.execute("INSERT INTO actions VALUES (?, ?, ?, ?, ?)",
                    (wo, new["revision"], utc_now(), operator, json.dumps(new)))
    return new


def _artifact_inventory(ws, baseline, required, requirement_ids):
    for name in required:
        path = ws / name
        if (path.resolve() != ws.resolve() / name or not path.is_file() or not path.stat().st_size
                or baseline["files"].get(name) != sha256_file(path)):
            return False
    root = ws / "workproducts/SWE.1"
    attributes = partial.read(root / "requirement_attributes.json")["requirements"]
    methods = {row["id"]: row["verification_method"] for row in attributes}
    expected = Counter(requirement_ids)
    from xmlschema import XMLResource

    reqif = XMLResource((root / "software_requirements.reqif").read_bytes(), allow="none", defuse="always").root
    types = {obj.get("IDENTIFIER") for obj in reqif.findall(".//{*}SPEC-OBJECT-TYPE")
             if obj.get("LONG-NAME") == "Software Requirement"}
    swrs = (obj.get("LONG-NAME") for obj in reqif.findall(".//{*}SPEC-OBJECT")
            if obj.findtext("{*}TYPE/{*}SPEC-OBJECT-TYPE-REF") in types)
    with (ws / "traceability/requirements_to_tests.csv").open(newline="", encoding="utf-8") as src:
        traces = list(csv.DictReader(src))
    return (Counter(row["id"] for row in attributes) == expected
            and len(types) == 1 and Counter(swrs) == expected
            and {row["requirement_id"] for row in traces} == set(expected)
            and all((row["test_id"] and row["test_file"]) if methods[row["requirement_id"]] in {"test", "demonstration"}
                    else not row["test_id"] and row["test_file"] == methods[row["requirement_id"]]
                    and row["test_file"] in {"analysis", "inspection"} for row in traces))


def _gap(criterion, severity, evidence, action, targets, closure, group=None, artifact=REQ):
    return {"finding_id": partial.digest([criterion, evidence, targets]), "criterion": criterion,
            "severity": severity, "evidence": evidence, "required_action": action, "artifact": artifact,
            "requirement_id": ", ".join(targets) or "SET", "owner": "swe1-author", "closure_inspector": "swe1-inspector",
            "revalidation": [closure],
            "downstream_impact": {"disposition": "INDEPENDENT_REVIEW_BEFORE_USE",
                                  "requirements": targets, "scope": group or ("requirements" if targets else "set")}}


def _phase_gaps(ws, latest, checks, mandatory, reqs, holds):
    findings = []
    items = latest["items"]
    if set(items) != set(checks) or not set(mandatory) <= set(checks):
        holds.add("INCOMPLETE_PHASE_INVENTORY")
    for key, check in checks.items():
        item = items.get(key, {})
        verdict, rows = item.get("verdict"), item.get("findings", [])
        if (verdict not in {"PASS", "FAIL"} or item.get("not_examined") or not item.get("evidence_refs")
                or (verdict == "FAIL" and not rows)):
            holds.add(f"UNJUDGED_PHASE_CHECK:{key}")
        if (key in mandatory or check.get("deterministic_check")) and (verdict != "PASS" or rows
                or (check.get("deterministic_check") and not partial._tool_evidence(ws, key, item))):
            holds.add(f"MANDATORY_CHECK_FAILED:{key}")
        for raw in rows:
            decoded = recovery_findings.decode(raw)
            if not decoded:
                holds.add(f"UNBOUND_PHASE_FINDING:{key}")
                continue
            repair, evidence = decoded
            targets = repair["targets"]
            if (not evidence or not repair["action"] or not repair["closure"] or not repair["group"]
                    or not set(targets) <= reqs or repair["category"] == "source_conflict"):
                holds.add(f"PHASE_FINDING_CANNOT_BE_DEFERRED:{key}")
            artifact = ("workproducts/SWE.1/governance/governance-package.json"
                        if key == "SWE1-05" and not targets else REQ)
            findings.append({**_gap(key, check["severity_if_failed"], evidence, repair["action"],
                                    targets, repair["closure"], repair["group"], artifact), "original": raw})
    if any(f.get("severity") == "critical" or f.get("id") not in checks
           or not items.get(f["id"], {}).get("findings") for f in latest["findings"]):
        holds.add("MANDATORY_OR_UNBOUND_INSPECTION_FINDING")
    return findings


def _set_gaps(ws, baseline, plan, reqs, holds):
    sq = partial.read(ws / SET_REPORT)
    if (sq.get("baseline_id") != baseline["baseline_id"] or sq.get("guideline_sha256") != plan["guideline"]
            or sq.get("unjudged") != [] or set(sq["findings"]) != set(plan["set"])):
        holds.add("UNJUDGED_OR_STALE_SET_QUALITY")
    findings = []
    for key, rows in sq["findings"].items():
        if not isinstance(rows, list):
            holds.add(f"UNJUDGED_SET_CHECK:{key}")
            continue
        for row in rows:
            severity, swr = row["severity"], row["requirement_id"]
            if severity not in {"N/A", "EDITORIAL", "CORRECTABLE", "BLOCKING"} or (swr != "SET" and swr not in reqs):
                holds.add(f"UNBOUND_SET_FINDING:{key}")
            if row["input_uncertainty"] is not False or severity == "BLOCKING":
                holds.add(f"SET_FINDING_CANNOT_BE_DEFERRED:{key}")
            if not row["evidence"] or (severity != "N/A" and not row["required_action"]):
                holds.add(f"UNBOUND_SET_FINDING:{key}")
            if severity != "N/A" or row["input_uncertainty"]:
                findings.append({**_gap(key, severity, row["evidence"], row["required_action"],
                                         [] if swr == "SET" else [swr], f"Repeat independent {key} inspection"),
                                 "original": row})
    return findings


def swe1_evidence(store, policy):
    ws = store.workspace
    base, _ = partial.basis(store)
    if not base:
        return {}
    # Reclassify the legacy pilot's combined failed/unjudged flags only after validating their underlying evidence.
    holds = set(base["holds"]) - {"PHASE_CHECK_FAILED_OR_UNINSPECTED", "REQUIRED_PHASE_INSPECTION_OR_BASELINE_FAILED",
                                  "REQUIREMENT_FINDING_REQUIRES_REWORK", "SET_QUALITY_FAILED_OR_UNINSPECTED"}
    plan, pin, refs, checks, _ = partial._indexes(store, base["order"])
    baseline = store.latest_baseline(SWE1)
    last = store.inspections(SWE1)[-1]
    if (store.stale_reason(SWE1, baseline) or last.get("baseline_hash") != baseline["baseline_hash"]
            or last.get("baseline_id") != baseline["baseline_id"] or last.get("checklist_sha256") != pin["checklist"]
            or last.get("author_role") != "swe1-author" or baseline.get("author_role") != "swe1-author"
            or last.get("inspector_role") != "swe1-inspector" or last.get("stale_reason")
            or last.get("verdict") not in {"PASS", "FAIL"} or store.gate(SWE1)["reason"] != last["inspection_id"]):
        holds.add("STALE_OR_INVALID_INDEPENDENT_INSPECTION")
    ids = set(refs)
    if not _artifact_inventory(ws, baseline, policy["required_artifacts"], ids):
        holds.add("INCOMPLETE_OR_UNBOUND_REQUIRED_ARTIFACTS")
    findings = _phase_gaps(ws, last, checks, policy["mandatory_checks"], ids, holds)
    findings += _set_gaps(ws, baseline, plan, ids, holds)
    for gap in base["findings"]:
        if gap["input_uncertainty"] is not False or gap["severity"] not in {"CORRECTABLE", "EDITORIAL"}:
            holds.add(f"REQUIREMENT_FINDING_CANNOT_BE_DEFERRED:{gap['requirement_id']}")
        if not gap["evidence"] or not gap["required_action"]:
            holds.add(f"UNBOUND_REQUIREMENT_FINDING:{gap['requirement_id']}")
        findings.append({**gap, "downstream_impact": {"disposition": "INDEPENDENT_REVIEW_BEFORE_USE",
                                                        "requirements": [gap["requirement_id"]],
                                                        "scope": refs[gap["requirement_id"]]["task"]}})
    return {**base, "findings": findings, "holds": sorted(holds), "native_verdict": last["verdict"],
            "required_artifacts": {name: baseline["files"].get(name) for name in policy["required_artifacts"]},
            "set_quality_sha256": sha256_file(ws / SET_REPORT)}


def disposition(evidence, opts, stop):
    """Use exact counts and the existing process rework policy's recorded stopping decision."""
    if not evidence or not 0 <= evidence["passed"] <= evidence["total"] or not evidence["total"]:
        return "WAITING_FOR_EVIDENCE", "COMPLETE_INSPECTION_REQUIRED"
    if evidence["passed"] == evidence["total"] and not evidence["findings"] and not evidence["holds"]:
        return "PASS", None
    if not opts["enabled"]:
        return "DISABLED", None
    if not (stop and stop.get("reason_code") in STOP_REASONS
            and stop.get("inspection_sha256") == evidence["inspection_sha256"]
            and type(stop.get("limit")) is int and type(stop.get("completed")) is int
            and stop["completed"] >= stop["limit"] >= 1):
        return "WAITING_FOR_LOOP_LIMIT", None
    if evidence["holds"] or not evidence["findings"]:
        return "HOLD", "MANDATORY_CHECK_OR_EVIDENCE"
    if 100 * evidence["passed"] <= opts["threshold"] * evidence["total"]:
        return "HOLD", "SCORE_MUST_EXCEED_THRESHOLD"
    return (MANUAL, MANUAL) if opts["manual_rework"] else ("ELIGIBLE", None)


def assess(store, *, stop=None, policy=None, opts=None):
    """Also used for read-only qualification on an unchanged historical workspace."""
    ws = store.workspace
    report = {**partial.CLEAN, "mode": "SWE1_TERMINAL", "next_phase": None, "supported": True,
              "process_policy": True, "status": "HOLD"}
    try:
        manifest = partial.manifest_for(ws)
        policy = policy or _policy(manifest)
        if opts is None:
            with partial.database() as con:
                opts = settings(con, manifest, policy)
        report.update(settings=opts, policy_version=policy["version"], policy_sha256=policy["sha256"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error):
        return {**report, "reason": "INVALID_ACCEPTANCE_POLICY", "sealed": True}

    try:
        evidence = swe1_evidence(store, policy)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ET.ParseError, sqlite3.Error):
        evidence = {}
    status, reason = disposition(evidence, opts, stop)
    report.update(status=status, reason=reason)
    if evidence:
        report.update(evidence=evidence, evidence_sha256=partial.digest([policy["sha256"], evidence, opts, stop]),
                      percentage=round(100 * evidence["passed"] / evidence["total"], 2) if evidence["total"] else 0)
    if stop:
        report.update(inspection_loop_limit=stop, route_reason=stop.get("reason"))
    return report


def is_manual_hold(ws):
    try:
        report = partial.terminal_review(ws) if selected(ws) else {}
        return report.get("status") == MANUAL and valid_receipt(ws, report)
    except (OSError, ValueError, AttributeError):
        return False


def snapshot(ws):
    if partial.terminal_outcome(ws):
        report = partial.records(ws)[-1]
        return {**report, "status": WITH_FINDINGS, "sealed": True,
                "continued": {"evidence_sha256": report["evidence_sha256"],
                              "baseline_hash": report["evidence"]["baseline_hash"]}}
    saved = partial.terminal_review(ws)
    sealed = saved.get("status") == MANUAL or (ws / ".forge-run/package.json").is_file()
    if saved.get("process_policy") and sealed:
        return {**saved, "sealed": True}
    return {**assess(partial.Store(ws), stop=partial.latest_route_limit(ws)), "sealed": sealed}


def valid_receipt(ws, report):
    """Recognize only the current, sealed versioned decision."""
    try:
        manifest = partial.manifest_for(ws)
        policy = _policy(manifest)
        evidence, opts, stop = (report[key] for key in ("evidence", "settings", "inspection_loop_limit"))
        store = partial.Store(ws)
        last = store.inspections(SWE1)[-1]
        baseline = store.latest_baseline(SWE1)
        status, _ = disposition(evidence, opts, stop)
        return (report.get("process_policy") is True
                and report.get("policy_sha256") == policy["sha256"]
                and opts["threshold"] == policy["threshold"] and report["status"] == status
                and evidence["order"] == manifest["work_order"] and evidence["manifest_sha256"] == partial.digest(manifest)
                and baseline["baseline_hash"] == evidence["baseline_hash"] and baseline["baseline_id"] == evidence["baseline_id"]
                and partial.digest(last) == evidence["inspection_sha256"]
                and sha256_file(ws / SET_REPORT) == evidence["set_quality_sha256"]
                and report["evidence_sha256"] == partial.digest([policy["sha256"], evidence, opts, stop]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return False
