"""Shared acceptance for native SWE.2 through SWE.6 engineering routes."""
from __future__ import annotations

import fnmatch
import json
import os
import tempfile

from ..common import CONFIG_DIR, load_yaml, pretty_json, sha256_file, utc_now
from . import defects, item_binding, partial, process_acceptance
from .engine import CONTRACT_OUTPUTS, REQUIRED_OUTPUTS, REQUIRED_TOOL_PASS, TRACE_OUTPUTS, Store

MARKER = "native_process_acceptance"
PHASES = tuple(f"SWE.{index}" for index in range(2, 7))


def manifest(ws):
    from ..brownfield import manifest_of

    record = manifest_of(ws)
    return record if record.get("work_order") == ws.parent.name else {}


def eligible(m):
    return (m.get("purpose") == "ASPICE_ONLY" and bool(m.get("aspice_development"))
            and str((m.get("target") or {}).get("safety_allocation", "")).startswith("NOT_ASSESSED:")
            and m.get("safety_target") in (None, "QM")
            and not (m.get("owner_safety_documents") or m.get("acp_inspectors")
                     or (m.get("historical_safety_scope") or {}).get("scope", {}).get("target_asil") not in (None, "QM")))


def selected(ws, phase=None):
    try:
        m = manifest(ws)
        profiles = m.get(MARKER) or {}
        return bool(profiles and eligible(m) and (phase is None or phase in profiles))
    except (OSError, ValueError, AttributeError):
        return False


def doc_id(phase):
    return f"SWE{phase[-1]}-90"


def overlay(checklist, profile):
    phase, artifact = checklist["phase"], profile["documentation"]
    check = {
        "id": doc_id(phase), "required": True, "severity_if_failed": "minor",
        "criterion": (
            f"Review only presentation in {artifact}. Evaluate spelling and formatting of the existing content. "
            "Return PASS when presentation is clear or FAIL for concrete presentation issues. For each FAIL return "
            "one finding string containing a JSON object with exactly three string fields: excerpt, correction, and "
            "downstream_impact. The excerpt must be verbatim and the correction purely editorial. In downstream_impact "
            "explain how the result leaves behavior, requirements, interfaces, tool results and safety scope intact. "
            f"Cite exactly {artifact} in evidence_checked. Do not waive substantive issues from any other criterion."
        ),
    }
    return {**checklist, "checks": [*checklist["checks"], check],
            "sha256": partial.digest([checklist["sha256"], check])}


def _outputs(ws, phase):
    from ..layer import hal_standalone, layer_of, register_contract_enabled, swtrace_enabled

    patterns = list(REQUIRED_OUTPUTS[phase])
    if swtrace_enabled(ws):
        patterns += TRACE_OUTPUTS.get(phase, [])
    if register_contract_enabled(ws):
        patterns += CONTRACT_OUTPUTS.get(phase, [])
    if phase == "SWE.3" and layer_of(ws) == "LL":
        patterns = [p for p in patterns if not p.startswith("software/hal/")]
    if phase == "SWE.3" and hal_standalone(ws):
        patterns = [p for p in patterns if not p.startswith("software/ll/")]
    return patterns


def bind(store, m, phases):
    if not eligible(m):
        return {}
    from ..release import aspice

    aspice.selected(m)
    doc = load_yaml(CONFIG_DIR / "process-acceptance-policy.yaml")
    bindings = {}
    for phase in phases:
        if phase not in PHASES:
            continue
        profile = {"phase": phase, "version": doc["version"], "schema": doc["schema"], **doc["defaults"],
                   **doc["native_processes"][phase]}
        checklist = store.applicable(overlay(store.checklist(phase), profile))
        profile.update(checklist=checklist["sha256"], item_binding=item_binding.binding(store.workspace, checklist),
                       required_artifacts=_outputs(store.workspace, phase),
                       tool_checks=[list(check) for check in REQUIRED_TOOL_PASS.get(phase, [])])
        bindings[phase] = {**profile, "sha256": partial.digest(profile)}
    return bindings


def policy(ws, phase):
    m = manifest(ws)
    stored = m[MARKER][phase]
    if (not eligible(m) or stored["phase"] != phase or stored.get("version") != 1
            or stored.get("schema") != "forge-c/process-acceptance/1"
            or type(stored.get("threshold")) is not int or not partial.MINIMUM <= stored["threshold"] <= 100
            or type(stored.get("manual_rework")) is not bool
            or partial.digest({k: v for k, v in stored.items() if k != "sha256"}) != stored["sha256"]):
        raise ValueError("Invalid native process acceptance binding")
    return stored


def editorial(ws, phase, rows):
    """Use only the independent inspector's exact citations in the frozen document."""
    profile = policy(ws, phase)
    artifact = profile["documentation"]
    text = (ws / artifact).read_text()
    gaps = []
    for raw in rows:
        try:
            row = json.loads(raw)
            if not isinstance(row, dict) or set(row) != {"excerpt", "correction", "downstream_impact"}:
                return None
            if (not all(isinstance(value, str) and value.strip() for value in row.values())
                    or row["excerpt"] not in text):
                return None
        except (ValueError, TypeError):
            return None
        gaps.append({"finding_id": partial.digest([phase, artifact, row["excerpt"]]), "criterion": doc_id(phase),
                     "evidence": row["excerpt"], "severity": "EDITORIAL", "artifact": artifact,
                     "required_action": row["correction"], "downstream_impact": row["downstream_impact"],
                     "owner": f"swe{phase[-1]}-author", "closure_inspector": f"swe{phase[-1]}-inspector",
                     "revalidation": [profile["closure"]]})
    return gaps


def validate_editorial(ws, phase, doc):
    artifact = policy(ws, phase)["documentation"]
    checked = doc.get("evidence_checked") or []
    if checked != [artifact] or editorial(ws, phase, doc.get("findings", [])) is None:
        return ["Cite the frozen phase report and provide an exact excerpt, editorial correction and downstream impact."]
    return []


def evidence(store, phase, profile):
    ws = store.workspace
    base = store.latest_baseline(phase)
    inspections = store.inspections(phase)
    if not base or not inspections:
        return {}
    last = inspections[-1]
    cl = store.applicable(store.checklist(phase))
    checks = {row["id"]: row for row in cl["checks"]}
    refs = {f"ARTIFACT:{pattern}": pattern for pattern in profile["required_artifacts"]}
    tools = {f"TOOL:{server}/{op}" for server, op in profile["tool_checks"]}
    inventory = sorted([*checks, *refs, *tools])
    if (last.get("baseline_id") != base["baseline_id"] or last.get("baseline_hash") != base["baseline_hash"]
            or store.stale_reason(phase, base) or last.get("stale_reason")
            or base["author_role"] != f"swe{phase[-1]}-author" or last["author_role"] != base["author_role"]
            or last["inspector_role"] != f"swe{phase[-1]}-inspector"
            or cl["sha256"] != profile["checklist"] or last["checklist_sha256"] != profile["checklist"]
            or last.get("item_binding") != profile["item_binding"] or set(last["items"]) != set(checks)
            or not last.get("recorded_at", "") >= store.budget_start()
            or store.gate(phase).get("reason") != last["inspection_id"]):
        return {}
    passed, holds, gaps, proofs, mandatory_findings = set(), [], [], {}, set()
    for key, result in last["items"].items():
        details = result.get("findings") or []
        if (result.get("not_examined") or result.get("verdict") not in ("PASS", "FAIL")
                or not result.get("evidence_refs") or (result["verdict"] == "FAIL" and not details)):
            holds.append(f"UNJUDGED:{key}")
        elif result["verdict"] == "PASS" and not details:
            if checks[key].get("deterministic_check"):
                directory = store.insp / phase / "deterministic"
                report = ws / result["evidence_refs"][0]
                if (result.get("source") != "deterministic" or not report.is_file() or report.is_symlink()
                        or report.resolve().parent != directory.resolve() or not report.name.startswith(f"{key}-")
                        or partial.read(report).get("verdict") != "PASS"):
                    holds.append(f"INVALID_DETERMINISTIC_EVIDENCE:{key}")
                    continue
                proofs[key] = sha256_file(report)
            passed.add(key)
        elif key == doc_id(phase):
            reported = editorial(ws, phase, details)
            if not reported or not any(ref.split("#", 1)[0] == profile["documentation"]
                                       for ref in result["evidence_refs"]):
                holds.append(f"FINDING_EVIDENCE_MISSING:{key}")
            else:
                gaps.extend(reported)
        else:
            holds.append(f"MANDATORY_CHECK_FAILED:{key}")
            mandatory_findings.update(partial.digest([key, " ".join(str(detail).split())]) for detail in details)
    if any(row.get("id") != doc_id(phase) or row.get("severity") != "minor" for row in last["findings"]):
        holds.append("MANDATORY_OR_UNBOUND_INSPECTION_FINDING")
    for key, pattern in refs.items():
        paths = [name for name in base["files"] if fnmatch.fnmatchcase(name, pattern)]
        if any((ws / name).is_file() and (ws / name).stat().st_size
               and not (ws / name).is_symlink() and sha256_file(ws / name) == base["files"][name] for name in paths):
            passed.add(key)
        else:
            holds.append(key)
    missing = store.missing_outputs(phase, before=last["recorded_at"])
    if missing:
        holds.extend(missing)
    elif tools:
        from ..release.finalize import latest, tool_results

        results = [row for row in tool_results(ws) if row.get("ts_utc", "") <= last["recorded_at"]]
        for server, op in profile["tool_checks"]:
            key = f"TOOL:{server}/{op}"
            entry = latest(results, server, op)
            if entry and entry["result"]["status"] == "PASS":
                passed.add(key)
                proofs[key] = partial.digest(entry)
            else:
                holds.append(key)
    if defects.open_from(ws, phase):
        holds.append("OPEN_UPSTREAM_DEFECT")
    return {"phase": phase, "order": ws.parent.name, "baseline_id": base["baseline_id"], "baseline_hash": base["baseline_hash"],
            "inspection_id": last["inspection_id"], "inspection_sha256": partial.digest(last), "native_verdict": last["verdict"],
            "passed": len(passed), "total": len(inventory), "inventory": inventory, "passed_ids": sorted(passed),
            "findings": gaps, "holds": sorted(set(holds)), "deterministic_evidence": proofs,
            "mandatory_findings": sorted(mandatory_findings)}


def progress(previous, current):
    if (previous["baseline_hash"] == current["baseline_hash"] or previous["inventory"] != current["inventory"]
            or previous["inspection_id"] == current["inspection_id"]):
        return {"progress": False, "why": "No new frozen baseline with comparable independent inspection"}
    old_passed, new_passed = set(previous["passed_ids"]), set(current["passed_ids"])
    old_gaps = {row["finding_id"] for row in previous["findings"]} | set(previous["mandatory_findings"])
    new_gaps = {row["finding_id"] for row in current["findings"]} | set(current["mandatory_findings"])
    old_holds, new_holds = set(previous["holds"]), set(current["holds"])
    if old_passed <= new_passed and new_holds <= old_holds and new_gaps <= old_gaps:
        if old_passed < new_passed or new_gaps < old_gaps or new_holds < old_holds:
            return {"progress": True, "why": "Independently verified closure with prior approvals preserved"}
    return {"progress": False, "why": "No verified closure without regressions or newly introduced findings"}


def setting(con, ws, profile):
    row = con.execute("SELECT config FROM policies WHERE wo = ?", (ws.parent.name,)).fetchone() if con else None
    opts = json.loads(row[0]) if row else {}
    return {"enabled": opts.get("enabled", True), "manual_rework": opts.get("manual_rework", profile["manual_rework"]),
            "threshold": profile["threshold"], "revision": opts.get("revision", 0)}


def phase_for(ws):
    phases = manifest(ws)[MARKER]
    from ..afo.line_conductor import _gate_log

    rows = _gate_log(ws) if (ws / ".forge-run/gates/gate-log.jsonl").is_file() else []
    return next((row["phase"] for row in reversed(rows) if row.get("phase") in phases), next(iter(phases)))


def report_path(ws, phase):
    return ws / ".forge-run" / "process-acceptance" / f"{phase}.json"


def approved_item(source, destination, phase, task, doc):
    """Reuse only a published PASS bound to the exact baseline, checklist and packet."""
    prefix, _, item = task.rpartition(":")
    if doc.get("verdict") != "PASS" or not prefix.startswith("inspect:") or not selected(source, phase):
        return False
    old_store, new_store = Store(source), Store(destination)
    old_base, new_base = old_store.latest_baseline(phase), new_store.latest_baseline(phase)
    if (not old_base or not new_base or old_base["baseline_hash"] != new_base["baseline_hash"]
            or old_store.stale_reason(phase, old_base) or new_store.stale_reason(phase, new_base)
            or old_base["upstream"] != new_base["upstream"]
            or policy(source, phase)["sha256"] != policy(destination, phase)["sha256"]):
        return False
    current = evidence(old_store, phase, policy(source, phase))
    if not current or item not in current["passed_ids"]:
        return False
    result = old_store.inspections(phase)[-1]["items"][item]
    refs = set(doc.get("evidence_checked", []))
    return bool(refs and refs <= set(result["evidence_refs"]))


def configure(ws, body, operator):
    if (type(body.get("enabled")) is not bool or type(body.get("manual_rework")) is not bool
            or type(body.get("revision")) is not int):
        raise ValueError("Choose valid acceptance and manual rework settings.")
    with partial.database(create=True) as con:
        phase = phase_for(ws)
        sealed = (ws / ".forge-run/package.json").is_file()
        accepted = verified(ws, phase).get("status") == process_acceptance.WITH_FINDINGS
        manual = any(verified(ws, p).get("status") == process_acceptance.MANUAL for p in PHASES)
        if sealed or accepted or manual:
            raise partial.Conflict("The acceptance decision is sealed.")
        old = setting(con, ws, policy(ws, phase))
        if old["revision"] != body["revision"]:
            raise partial.Conflict("Settings changed. Reload and try again.")
        opts = {**old, "enabled": body["enabled"], "manual_rework": body["manual_rework"], "revision": old["revision"] + 1}
        con.execute("INSERT OR REPLACE INTO policies VALUES (?, ?)", (ws.parent.name, json.dumps(opts)))
        con.execute("INSERT INTO actions VALUES (?, ?, ?, ?, ?)",
                    (ws.parent.name, opts["revision"], utc_now(), operator, json.dumps(opts)))
    return opts


def assessment(store, phase, con=None, stop=None):
    ws = store.workspace
    profile = policy(ws, phase)
    opts = setting(con, ws, profile)
    proof = evidence(store, phase, profile)
    status, reason = process_acceptance.disposition(proof, opts, stop)
    if status == "ELIGIBLE":
        status = process_acceptance.WITH_FINDINGS
    result = {"phase": phase, "mode": "NATIVE_PROCESS_ACCEPTANCE", "process_policy": True, "supported": True,
              "policy_sha256": profile["sha256"], "settings": opts, "status": status, "reason": reason, "evidence": proof or None,
              "percentage": round(100 * proof["passed"] / proof["total"], 2) if proof else None, "stop": stop}
    return {**result, "evidence_sha256": partial.digest(result)}


def settle(store, phase, stop):
    path = report_path(store.workspace, phase)
    with partial.database(create=True) as con:
        result = assessment(store, phase, con, stop)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
            temp.write(pretty_json(result))
        try:
            os.replace(temp.name, path)
        finally:
            if os.path.exists(temp.name):
                os.unlink(temp.name)
    return result


def verified(ws, phase):
    try:
        path = report_path(ws, phase)
        if not path.is_file() or not selected(ws, phase):
            return {}
        result = partial.read(path)
        from ..afo.line_conductor import _gate_log

        route = next((row.get("gate", {}) for row in reversed(_gate_log(ws))
                      if row.get("phase") == phase and row.get("step") == "route"), {})
        if route.get("decision") != "NATIVE_PROCESS_REVIEW" or route.get("process_stop") != result["stop"]:
            return {}
        original = {key: value for key, value in result.items() if key != "evidence_sha256"}
        profile = policy(ws, phase)
        current = evidence(Store(ws), phase, profile)
        status, _ = process_acceptance.disposition(current, result["settings"], result["stop"])
        expected = process_acceptance.WITH_FINDINGS if status == "ELIGIBLE" else status
        if (result["policy_sha256"] != profile["sha256"] or result["settings"]["threshold"] != profile["threshold"]
                or result["status"] != expected or result["evidence"] != current
                or result["evidence_sha256"] != partial.digest(original)):
            return {}
        return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return {}


def snapshot(ws):
    from . import outage

    phase = phase_for(ws)
    store = Store(ws)
    with partial.database() as con:
        result = verified(ws, phase) or assessment(store, phase, con)
    if outage.pending(ws, phase, store.budget_start()):
        result = {**result, "status": "INFRASTRUCTURE_INTERRUPTED", "score_is_prior": bool(result["evidence"])}
    sealed = (ws / ".forge-run/package.json").is_file() or result["status"] in {
        process_acceptance.WITH_FINDINGS, process_acceptance.MANUAL}
    return {**result, "sealed": sealed}


def outcome(ws, phase):
    report = verified(ws, phase)
    if report.get("status") != process_acceptance.WITH_FINDINGS:
        return None
    return {"phase": phase, "decision": report["status"], "baseline_id": report["evidence"]["baseline_id"],
            "evidence_sha256": report["evidence_sha256"]}
