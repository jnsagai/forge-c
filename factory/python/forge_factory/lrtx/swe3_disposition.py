"""Verify the independently judged SWE.3 inventory, route rework, and seal the offline handoff."""

import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..common import sha256_file, utc_now
from ..inspection import native_process_acceptance as native
from ..inspection import process_acceptance as process
from .swe2_acceptance import identity, read, settings
from .swe3_tasks import checked_receipt, save

FINAL = "offline_review.json"
REPORT = "workproducts/SWE.3/detailed_design.md"
DECISION_EDITS = "workproducts/SWE.3/decision_edits.json"


def editorial_occurrence_replaced(previous, current, parent, trial):
    """Prove that a new editorial citation was already present outside the exact repaired occurrence."""
    if any(row.get("status") != "FINDING" or row.get("classification") != "PRESENTATION"
           or row.get("work_product") != "DECISION" or row.get("target") != REPORT for row in (previous, current)):
        return None
    old_quote, new_quote = previous["quotation"], current["quotation"]
    if old_quote == new_quote or previous["receipt"] == current["receipt"]:
        return None
    edit_file = trial / DECISION_EDITS
    if not edit_file.is_file():
        return None
    edit = read(edit_file)[-1]
    before, after = ((root / REPORT).read_text() for root in (parent, trial))
    if (edit["before"] not in old_quote or before.count(old_quote) != 1 or old_quote in after
            or before.count(edit["before"]) != 1 or before.replace(edit["before"], edit["after"], 1) != after
            or before.count(new_quote) != 1 or after.count(new_quote) != 1):
        return None
    start = before.index(edit["before"])
    retained = before.index(new_quote)
    if retained < start + len(edit["before"]) and start < retained + len(new_quote):
        return None
    return {"original_finding": previous["receipt"], "retained_finding": current["receipt"],
            "original_excerpt": old_quote, "retained_excerpt": new_quote, "edit": edit}


def editorial_repair_task(proof):
    change = {key: value for key, value in proof.items() if key != "closure_receipt"}
    return "inspect-presentation-closure-" + identity(change)[:16]


def editorial_occurrence_id(finding, proof):
    return finding + "#" + identity(proof["original_excerpt"])[:16]


def verify_editorial_rework(root, order, previous, current, parent, trial, decision):
    proof = decision["editorial_closure"]
    item = native.doc_id("SWE.3")
    for snapshot in (parent, trial):
        verify_baseline(snapshot, order)
    old = previous["verdicts"]["presentation"][item]
    new = current["verdicts"]["presentation"][item]
    evidence = editorial_occurrence_replaced(old, new, parent, trial)
    receipt = inspector_records(root, order).get(proof["closure_receipt"])
    quotation = receipt["answer"].get("excerpt", "").strip() if receipt else ""
    if (not evidence or proof != {**evidence, "closure_receipt": proof["closure_receipt"]}
            or not receipt or receipt["task"] != editorial_repair_task(evidence) or receipt["answer"]["status"] != "PASS"
            or not quotation or quotation not in evidence["edit"]["after"] or evidence["edit"]["finding"] != decision["finding"]
            or not decision["accepted"] or not decision["target_closed"] or decision["introduced"] or decision["lost_approvals"]
            or decision["closed"] != [editorial_occurrence_id(decision["finding"], evidence)]):
        raise ValueError("SWE3_EDITORIAL_REWORK_EVIDENCE_CHANGED")


def recipients(order):
    return ["release-manager"] if order["pilot_operations"] else ["release-manager", "swe4-author", "swe4-inspector"]


def rework_history(root, order):
    path = root / "rework-progress.json"
    if not path.is_file():
        return []
    ledger = read(path)
    initial = read(root / "stages/independent_review.json")
    if (
        ledger["order"] != order["order_sha256"]
        or ledger["initial"] != initial["sha256"]
        or initial["stage"] != "independent_review"
        or initial["order"] != order["order_sha256"]
        or identity(initial["evidence"]) != initial["sha256"]
        or identity({k: v for k, v in ledger.items() if k != "seal"}) != ledger["seal"]
    ):
        raise ValueError("SWE3_HANDOFF_REWORK_LEDGER_UNBOUND")
    return ledger["history"]


def rework_handoff(root, order, active):
    """Bind the final package to each attempted correction and its independent reinspection."""
    history = rework_history(root, order)
    initial = read(root / "stages/independent_review.json")["evidence"]
    baseline = initial["baseline"]
    active_inspection = initial
    active_revision = ""
    attempts, closed = [], 0
    for number, decision in enumerate(history, 1):
        trial = root / "revisions" / f"{number:05d}" / "detailed-design"
        closure = trial / "finding-closure.json"
        proof = trial / "stages/independent_review.json"
        if any(path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) for path in (closure, proof)):
            raise ValueError("SWE3_HANDOFF_REWORK_PATH_INVALID:" + str(number))
        inspection = read(proof)
        if (
            decision != read(closure)
            or decision["parent"] != baseline
            or identity({k: v for k, v in decision.items() if k != "decision_sha256"}) != decision["decision_sha256"]
            or inspection["stage"] != "independent_review"
            or inspection["order"] != order["order_sha256"]
            or inspection["evidence"]["baseline"] != decision["trial"]
            or identity(inspection["evidence"]) != inspection["sha256"]
            or inspection["sha256"] != decision["inspected"]
        ):
            raise ValueError("SWE3_HANDOFF_REWORK_ATTEMPT_UNVERIFIED:" + str(number))
        if "editorial_closure" in decision:
            verify_editorial_rework(root, order, active_inspection, inspection["evidence"],
                                   (root / active_revision) / "baselines" / baseline,
                                   trial / "baselines" / decision["trial"], decision)
        attempts.append({"path": str(closure.relative_to(root)), "sha256": sha256_file(closure)})
        if decision["accepted"]:
            baseline = decision["trial"]
            active_inspection = inspection["evidence"]
            active_revision = str(trial.relative_to(root))
            closed += len(decision["closed"])
    if (len(attempts), closed, baseline, active_revision) != (
        active["attempts"], active["closed"], active["baseline"], active["root"]
    ):
        raise ValueError("SWE3_HANDOFF_REWORK_SUMMARY_CHANGED")
    return {"initial_inspection": identity(initial), "attempts": attempts}


def publish_communication(root, order, package, baseline, snapshot, *, verify_only=False):
    """Deliver versioned offline references to the receiving factory roles and verify each inbox copy."""
    messages = {}
    for role in recipients(order):
        relative = f"handoffs/{role}/{baseline}.json"
        path = root / relative
        expected = {
            "schema": "forge-c/swe3-offline-communication/1",
            "work_order": order["work_order"],
            "input_receipt": order["input_receipt"],
            "role": role,
            "baseline": baseline,
            "package_status": package,
            "design_and_code_inventory": str((snapshot / "baseline.json").relative_to(root)),
            "final_disposition": FINAL,
        }
        if not path.exists() and not verify_only:
            save(path, {**expected, "published_at": utc_now()})
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("SWE3_COMMUNICATION_MISSING:" + role)
        received = read(path)
        if {k: v for k, v in received.items() if k != "published_at"} != expected or not received.get("published_at"):
            raise ValueError("SWE3_COMMUNICATION_MISMATCH:" + role)
        messages[role] = {"path": relative, "sha256": sha256_file(path)}
    return messages


def verified_handoff(root):
    """Recheck the sealed terminal disposition and the independent review it was based on."""
    from .swe3_handoff import review_profile
    from .swe3_order import STAGES, load_order

    root = Path(root).resolve()
    order = load_order(root)
    receipts = {}
    for name in STAGES:
        rec = read(root / "stages" / (name + ".json"))
        if rec["stage"] != name or rec["order"] != order["order_sha256"] or identity(rec["evidence"]) != rec["sha256"]:
            raise ValueError("SWE3_HANDOFF_STAGE_UNBOUND:" + name)
        if name in ("handoff", "rework"):
            receipts[name] = rec["evidence"]
    result = read(root / FINAL)
    if (
        receipts["handoff"] != result
        or identity({k: v for k, v in result.items() if k != "receipt_sha256"}) != result.get("receipt_sha256")
        or result["work_order"] != order["work_order"]
        or result["input_receipt"] != order["input_receipt"]
        or result["profile_sha256"] != order["profile_sha256"]
    ):
        raise ValueError("SWE3_HANDOFF_RECEIPT_MISMATCH")
    criteria = review_profile()
    trial = receipts["rework"]
    active = (root / trial["root"]).resolve()
    if (
        not active.is_relative_to(root)
        or criteria["sha256"] != order["criteria_sha256"]
        or result["policy_sha256"] != criteria["sha256"]
        or result["roles"] != order["roles"]
    ):
        raise ValueError("SWE3_HANDOFF_SCOPE_CHANGED")
    snapshot = active / "baselines" / trial["baseline"]
    if (
        not snapshot.resolve().is_relative_to(root)
        or result["baseline"] != trial["baseline"]
        or (root / result["baseline_path"]).resolve() != snapshot.resolve()
    ):
        raise ValueError("SWE3_HANDOFF_BASELINE_CHANGED")
    if verify_baseline(snapshot, order)["files"] != result["files"]:
        raise ValueError("SWE3_HANDOFF_FILE_INVENTORY_CHANGED")
    if order.get("acceptance_evidence_version") == 1 and rework_handoff(root, order, trial) != result.get("rework_evidence"):
        raise ValueError("SWE3_HANDOFF_REWORK_EVIDENCE_CHANGED")
    inspection = read(active / "stages/independent_review.json")
    if (
        inspection["order"] != order["order_sha256"]
        or identity(inspection["evidence"]) != inspection["sha256"]
        or inspection["evidence"]["baseline"] != trial["baseline"]
    ):
        raise ValueError("SWE3_HANDOFF_INSPECTION_CHANGED")
    assessed = assessment(snapshot, root, order, criteria, inspection["evidence"])
    outcome, package, opts, reason = disposition(root, order, criteria, assessed, trial["stop"])
    if (
        (outcome, package, opts, reason) != (result["phase_outcome"], result["package_status"], result["settings"], result["reason"])
        or (assessed["passed"], assessed["total"], assessed["inspection_sha256"])
        != (result["passed"], result["total"], result["inspection_sha256"])
        or assessed["inspection_sha256"] != trial["assessment"]
        or assessed["findings"] != result["open_findings"]
        or assessed["holds"] != result["holds"]
        or result["handoff_to"] != ("SWE.4" if package == "REVIEW_CANDIDATE" else None)
    ):
        raise ValueError("SWE3_HANDOFF_ACCEPTANCE_NOT_VERIFIED")
    if package == "BLOCKED":
        if "communication" in result:
            raise ValueError("SWE3_BLOCKED_HANDOFF_HAS_COMMUNICATION")
        return result
    if order.get("communication_version") == 1 and publish_communication(
        root, order, package, result["baseline"], snapshot, verify_only=True
    ) != result.get("communication"):
        raise ValueError("SWE3_HANDOFF_COMMUNICATION_RECORD_CHANGED")
    workspace = root.parent / "workspace"
    for relative, checksum in result["files"].items():
        published = workspace / relative
        if (
            published.is_symlink()
            or not published.resolve().is_relative_to(workspace.resolve())
            or not published.is_file()
            or sha256_file(published) != checksum
        ):
            raise ValueError("SWE3_HANDOFF_PUBLISHED_FILE_CHANGED:" + relative)
    return result


def accepted_handoff(root):
    """Consume only a verified accepted package."""
    result = verified_handoff(root)
    if result["package_status"] not in ("QUALIFICATION_EVIDENCE", "REVIEW_CANDIDATE") or result["holds"]:
        raise ValueError("SWE3_HANDOFF_ACCEPTANCE_NOT_VERIFIED")
    return result


def expected_checks(order, criteria, items):
    units = [u["id"] for u in order["units"]]
    methods = criteria["asil_b_design_practices"]
    method_ids = [
        r["id"]
        for group in ("design_properties", "notations", "implementation", "implementation_properties")
        for r in methods[group]
    ]
    quality = criteria["uspec_quality"]
    return {
        "items": {spec: [r["id"] for r in quality["individual"]] for spec in items},
        "sets": {unit: [r["id"] for r in quality["set"]] for unit in units},
        "methods": {unit: method_ids for unit in units},
        "units": {unit: criteria["per_unit"] for unit in units},
        "whole": {"whole": criteria["whole_detailed_design"]},
        "presentation": {"presentation": [native.doc_id("SWE.3")]},
    }


def inspector_records(root, order):
    from .swe3_review import verify_independent_source

    records = {}
    for path in (root / "tasks").glob("inspect-*/*.json"):
        if ".visit-" in path.name:
            continue
        row = checked_receipt(path, path.stem)
        if (
            row is None
            or row["task"] != path.parent.name
            or row["role"] != "swe3-inspector"
            or row["model"] != order["roles"]["inspector"]
        ):
            raise ValueError("SWE3_INVALID_INDEPENDENT_RECEIPT:" + str(path.name))
        verify_independent_source(root, row)
        records[row["receipt_sha256"]] = row
    return records


def assessment(ws, root, order, criteria, inspection):
    interface = read(ws / "workproducts/SWE.3/operation_interfaces.json")
    expected = expected_checks(order, criteria, interface["items"])
    if not interface["items"] or set(inspection["verdicts"]) != set(expected):
        raise ValueError("SWE3_INSPECTION_INVENTORY_MISMATCH")
    records = inspector_records(root, order)
    findings, approved, holds, score_inventory, passed = {}, [], [], [], []
    narrative = (ws / REPORT).read_text()
    for group, scopes in expected.items():
        rows = inspection["verdicts"][group]
        if group in ("whole", "presentation"):
            rows = {group: rows}
        if set(rows) != set(scopes):
            raise ValueError("SWE3_INCOMPLETE_INSPECTION_GROUP:" + group)
        for scope, checks in scopes.items():
            results = rows[scope]
            if len(checks) != len(set(checks)) or set(results) != set(checks):
                raise ValueError("SWE3_INCOMPLETE_INSPECTION_SCOPE:" + scope)
            identity_scope = scope + {"sets": "-set", "methods": "-methods"}.get(group, "")
            for check, row in results.items():
                key = "/".join((group, scope, check))
                receipt = records.get(row["receipt"])
                if (
                    not receipt
                    or row["check"] != check
                    or row["scope"] != identity_scope
                    or not receipt["task"].startswith("inspect-" + identity_scope + "-")
                    or receipt["answer"].get(check)
                    != {k: v for k, v in row.items() if k not in ("scope", "check", "receipt", "evidence_sha256")}
                ):
                    raise ValueError("SWE3_INSPECTION_RECEIPT_UNBOUND:" + key)
                scored = group in ("units", "whole", "presentation")
                if scored:
                    score_inventory.append(key)
                if row["status"] in ("PASS", "JUSTIFIED"):
                    approved.append(key)
                    if scored:
                        passed.append(key)
                    continue
                if row["status"] != "FINDING":
                    raise ValueError("SWE3_UNRECOGNIZED_INSPECTOR_DISPOSITION:" + key)
                gap = {
                    **row,
                    "finding_id": key,
                    "group": group,
                    "scope_id": scope,
                    "required_action": row["action"],
                    "owner": "swe3-author",
                    "closure_inspector": "swe3-inspector",
                    "downstream_impact": row["evaluation"],
                    "revalidation": [check],
                }
                findings[key] = gap
                if (
                    group != "presentation"
                    or row["classification"] != "PRESENTATION"
                    or row["work_product"] != "DECISION"
                    or row["target"] != REPORT
                    or row["quotation"] not in narrative
                    or not row["evaluation"].strip()
                    or not row["action"].strip()
                ):
                    holds.append(key)
    from .swe3_vendor import REPORT as case_path

    hardware = read(ws / case_path)
    if hardware.get("open_divergence"):
        holds.append("QUALIFIED_HARDWARE_DIVERGENCE")
    return {
        "baseline_hash": inspection["baseline"],
        "inspection_id": identity(inspection),
        "inspection_sha256": identity(inspection),
        "approved": sorted(approved),
        "passed_ids": sorted(passed),
        "inventory": sorted(score_inventory),
        "passed": len(passed),
        "total": len(score_inventory),
        "findings": list(findings.values()),
        "holds": sorted(holds),
        "mandatory_findings": sorted(holds),
    }


def verify_baseline(base, order):
    manifest = read(base / "baseline.json")
    digest = identity({"files": manifest["files"], "source": order["input_receipt"], "criteria": order["criteria_sha256"]})
    if (
        digest != base.name
        or digest != manifest["baseline"]
        or not manifest["files"]
        or manifest.get("source") != order["input_receipt"]
        or manifest.get("criteria") != order["criteria_sha256"]
    ):
        raise ValueError("SWE3_SEALED_BASELINE_MISMATCH")
    for rel, expected in manifest["files"].items():
        target = base / rel
        if not target.resolve().is_relative_to(base.resolve()) or target.is_symlink() or sha256_file(target) != expected:
            raise ValueError("SWE3_SEALED_FILE_CHANGED:" + rel)
    return manifest


def verified_interrupted_rework(root, order):
    """Prove the last accepted correction in a blocked run without publishing a phase handoff."""
    from .swe3_handoff import review_profile

    gap_path = root / "offline_gap.json"
    if not gap_path.is_file() or gap_path.is_symlink() or order.get("acceptance_evidence_version") != 1:
        return None
    gap = read(gap_path)
    if (gap.get("work_order") != order["work_order"] or gap.get("phase") != "SWE.3"
            or gap.get("package_status") != "BLOCKED" or gap.get("source_receipt") != order["input_receipt"]
            or gap.get("step") not in {"rework", "handoff"}):
        return None
    history = rework_history(root, order)
    accepted = [(number, row) for number, row in enumerate(history, 1) if row["accepted"]]
    if not accepted:
        return None
    number, latest = accepted[-1]
    relative = f"revisions/{number:05d}/detailed-design"
    ledger = read(root / "rework-progress.json")
    if ledger["root"] != relative or ledger["baseline"] != latest["trial"]:
        raise ValueError("SWE3_INTERRUPTED_REWORK_CHECKPOINT_CHANGED")
    proof = rework_handoff(root, order, {
        "root": relative, "baseline": latest["trial"], "attempts": len(history),
        "closed": sum(len(row["closed"]) for _, row in accepted),
    })
    if gap.get("completed_stage_receipts", {}).get("independent_review") != proof["initial_inspection"]:
        raise ValueError("SWE3_INTERRUPTED_REWORK_GAP_MISMATCH")
    active = root / relative
    snapshot = active / "baselines" / latest["trial"]
    if snapshot.is_symlink() or not snapshot.resolve().is_relative_to(root.resolve()):
        raise ValueError("SWE3_INTERRUPTED_REWORK_BASELINE_PATH")
    files = verify_baseline(snapshot, order)["files"]
    inspection = read(active / "stages/independent_review.json")
    criteria = review_profile()
    if criteria["sha256"] != order["criteria_sha256"]:
        raise ValueError("SWE3_INTERRUPTED_REWORK_CHECKLIST_CHANGED")
    reviewed = assessment(snapshot, root, order, criteria, inspection["evidence"])
    if reviewed["inspection_sha256"] != latest["inspected"]:
        raise ValueError("SWE3_INTERRUPTED_REINSPECTION_CHANGED")
    return {
        "baseline": latest["trial"], "baseline_path": str(snapshot.relative_to(root)), "files": files,
        "inspection_sha256": reviewed["inspection_sha256"], "rework_checkpoint": latest["decision_sha256"],
    }


def disposition(root, order, criteria, assessed, stop):
    opts = settings(root, criteria["settings"])
    outcome, reason = process.disposition(assessed, opts, stop)
    if outcome == "ELIGIBLE":
        outcome = process.WITH_FINDINGS
    accepted = outcome in ("PASS", process.WITH_FINDINGS)
    full = not order["pilot_operations"] and order["scope_count"] == order["total_operations"] and order["through"] == "handoff"
    if accepted and not full:
        return "QUALIFICATION_COMPLETE", "QUALIFICATION_EVIDENCE", opts, None
    package = "REVIEW_CANDIDATE" if accepted else "BLOCKED"
    return outcome, package, opts, reason


def finish(root, order, criteria, active):
    checkpoint = root / active["root"] if active["root"] else root
    ws = checkpoint.parent / "workspace"
    inspection = read(checkpoint / "stages/independent_review.json")["evidence"]
    if inspection["baseline"] != active["baseline"]:
        raise ValueError("SWE3_HANDOFF_CHANGED_AFTER_INSPECTION")
    frozen = checkpoint / "baselines" / inspection["baseline"]
    files = verify_baseline(frozen, order)["files"]
    if any(sha256_file(ws / rel) != expected for rel, expected in files.items()):
        raise ValueError("SWE3_CURRENT_ARTIFACTS_DIFFER_FROM_INSPECTION")
    assessed = assessment(ws, root, order, criteria, inspection)
    if active["assessment"] != assessed["inspection_sha256"]:
        raise ValueError("SWE3_REWORK_AND_HANDOFF_VERDICTS_DIFFER")
    outcome, package, opts, reason = disposition(root, order, criteria, assessed, active["stop"])
    decision = {
        "schema": "forge-c/swe3-grouped-handoff/1",
        "phase": "SWE.3",
        "work_order": order["work_order"],
        "package_status": package,
        "phase_outcome": outcome,
        "reason": reason,
        "baseline": inspection["baseline"],
        "baseline_path": str(frozen.relative_to(root)),
        "source": order["upstream_order"],
        "input_receipt": order["input_receipt"],
        "policy_sha256": criteria["sha256"],
        "profile_sha256": order["profile_sha256"],
        "roles": order["roles"],
        "settings": opts,
        "stop": active["stop"],
        "inspection_sha256": assessed["inspection_sha256"],
        "passed": assessed["passed"],
        "total": assessed["total"],
        "open_findings": assessed["findings"],
        "holds": assessed["holds"],
        "scope_count": order["scope_count"],
        "full_operation_count": order["total_operations"],
        "files": files,
        "handoff_to": "SWE.4" if package == "REVIEW_CANDIDATE" else None,
        "unit_test_plan_sha256": read(checkpoint / "stages/construction.json")["evidence"]["handoff_plan_sha256"],
        "package_purpose": "offline engineering review",
    }
    if order.get("acceptance_evidence_version") == 1:
        decision["rework_evidence"] = rework_handoff(root, order, active)
    # Install into the conventional handoff workspace only after the isolated revision passes every gate.
    # Consumers require the sealed receipt, which is published after all copies and hashes are complete.
    acceptance_ws = root.parent / "workspace"
    if package in ("REVIEW_CANDIDATE", "QUALIFICATION_EVIDENCE") and ws != acceptance_ws:
        for rel, expected in files.items():
            dest = acceptance_ws / rel
            if dest.is_symlink() or not dest.resolve().is_relative_to(acceptance_ws.resolve()):
                raise ValueError("SWE3_HANDOFF_PATH_INVALID:" + rel)
            if dest.is_file() and sha256_file(dest) == expected:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=dest.parent, delete=False) as copy:
                temp = Path(copy.name)
                try:
                    with (frozen / rel).open("rb") as src:
                        shutil.copyfileobj(src, copy)
                    copy.flush()
                    if sha256_file(temp) != expected:
                        raise ValueError("SWE3_HANDOFF_COPY_CHANGED:" + rel)
                    temp.replace(dest)
                finally:
                    temp.unlink(missing_ok=True)
        if any(sha256_file(acceptance_ws / rel) != expected for rel, expected in files.items()):
            raise ValueError("SWE3_PUBLISHED_BASELINE_MISMATCH")
    if order.get("communication_version") == 1 and package in ("REVIEW_CANDIDATE", "QUALIFICATION_EVIDENCE"):
        decision["communication"] = publish_communication(root, order, package, inspection["baseline"], frozen)
    bundle = {**decision, "receipt_sha256": identity(decision)}
    path = root / FINAL
    if path.exists() and read(path) != bundle:
        raise ValueError("SWE3_HANDOFF_ALREADY_SEALED")
    if not path.exists():
        save(path, bundle)
    return bundle


def execute(stage, ws, root, order, bundle, criteria, runner):
    if stage == "rework":
        from . import swe3_rework

        return swe3_rework.run(ws, root, order, bundle, criteria, runner)
    if stage == "handoff":
        return finish(root, order, criteria, read(root / "stages/rework.json")["evidence"])
    raise ValueError("SWE3_UNKNOWN_REVIEW_STAGE:" + stage)
