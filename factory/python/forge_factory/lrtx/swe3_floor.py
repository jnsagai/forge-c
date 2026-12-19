"""Project one grouped SWE.3 order's recorded checkpoints into the existing floor cells."""

from functools import lru_cache

from ..common import REPO_ROOT, load_yaml
from .progress_api import _ts
from .swe2_acceptance import identity, read
from .swe3_task_recovery import summary as draft_recovery_summary

PHASE = "SWE.3"
PROFILE = REPO_ROOT / "specs/025-vendor-code-recovery/checklists/SWE.3.yaml"
MEASURES = {
    "intake": "sealed inputs",
    "decomposition": "software units",
    "detailed_design": "operation contracts",
}
STAGED_MEASURES = {
    "detailed_design": "operation contracts",
    "static_design": "static views checked",
    "dynamic_design": "dynamic views checked",
    "independent_review": "final checks judged",
}


@lru_cache(maxsize=1)
def steps():
    return load_yaml(PROFILE)["progress"]


def optional(path):
    return read(path) if path.is_file() else {}


def finding_label(count):
    return f"{count} finding" if count == 1 else f"{count} findings"


def carried_input_phases(root, order):
    """Project the upstream acceptance confirmed by this order's sealed intake."""
    intake_path = root / "stages/intake.json"
    if not order.get("input_receipt") or not intake_path.is_file():
        return {}
    from .swe3_floor_items import stage_evidence

    try:
        intake = stage_evidence(intake_path, order["order_sha256"])
        if intake["swe2"] != order["input_receipt"] or not intake["source"]:
            return {}
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    return {
        phase: {"carried": True, "passed": True, "last": None, "reworks": 0, "model_s": 0, "out_tokens": 0}
        for phase in ("SWE.1", "SWE.2")
    }


def view(root, shift_start, focus):
    order, latest = read(root / "order.json"), read(root / "status.json")
    wo = order["work_order"]
    if (
        wo != root.parent.name
        or latest.get("work_order") != wo
        or order.get("phase") != PHASE
        or identity({k: v for k, v in order.items() if k != "order_sha256"}) != order["order_sha256"]
    ):
        raise ValueError("SWE3_FLOOR_UNBOUND_ORDER")
    active = optional(root / "activity.json")
    touched = max(_ts(latest.get("at")) or 0, _ts(active.get("at")) or 0)
    if touched < shift_start and (not focus or not wo.endswith(focus)):
        return None
    final = optional(root / "offline_review.json")
    if final and (
        final.get("work_order") != wo
        or identity({k: v for k, v in final.items() if k != "receipt_sha256"}) != final.get("receipt_sha256")
    ):
        raise ValueError("SWE3_FLOOR_UNBOUND_HANDOFF")
    pilot = bool(order.get("pilot_operations"))
    display_title = order.get("display_title", "")
    legacy_module, _, _ = display_title.partition(" SWE.3")
    module = order.get("module", legacy_module if " SWE.3" in display_title else "SWE.3").upper()
    staged = order.get("staged_review_version") == 1
    stages = {p.stem for p in (root / "stages").glob("*.json")}
    units = order.get("units", [])
    checked_sets = sum(f"unit-{unit['id']}-specification-review" in stages for unit in units) if staged else 0
    timeline = optional(root / "floor-progress.json")
    timeline[latest["stage"]] = latest
    state = latest["state"]
    recovery = draft_recovery_summary(root, order)
    accepted = bool(
        final
        and not pilot
        and final["package_status"] == "REVIEW_CANDIDATE"
        and final["phase_outcome"] in ("PASS", "PASS_WITH_OPEN_FINDINGS")
    )
    finished = accepted or (
        pilot
        and (
            final.get("package_status") == "QUALIFICATION_EVIDENCE"
            or (order["through"] != "handoff" and order["through"] in stages)
        )
    )
    stopped = not finished and (state in ("BLOCKED", "ADMISSION_BLOCKED") or final.get("package_status") == "BLOCKED")
    production_state = "DONE" if finished else "STOPPED" if stopped else "RUNNING"
    cells = []
    outline = order.get("progress_steps") or steps()
    for pos, entry in enumerate(outline):
        key = entry["id"]
        row = timeline.get(key, {})
        current = key == latest["stage"]
        working = current and production_state == "RUNNING" and state != "STAGE_COMPLETE"
        scoped_design_complete = (
            staged and key in ("detailed_design", "static_design", "dynamic_design")
            and row.get("total", 0) > 0 and row.get("completed") == row["total"]
        )
        scoped_specification_complete = staged and key == "specification" and bool(units) and checked_sets == len(units)
        completed = (
            key in stages or (staged and row.get("state") == "STAGE_COMPLETE")
            or scoped_design_complete or scoped_specification_complete
        )
        out_of_scope = pos > next(i for i, s in enumerate(outline) if s["id"] == order["through"])
        cell_state = (
            "stopped"
            if current and stopped
            else "working"
            if working
            else "done"
            if completed
            else "idle"
            if out_of_scope or finished
            else "waiting"
        )
        context = [str(row[k]) for k in ("component", "unit", "operation", "specification", "view", "review_scope", "finding")
                   if row.get(k)]
        live_activity = working and active.get("role") and (_ts(active.get("at")) or 0) >= (_ts(row.get("at")) or 0)
        if live_activity:
            task = active.get("task", "")
            if key == "detailed_design" and task in {
                prefix + component + "-static"
                for prefix in ("declare-", "view-")
                for component in {u["component"] for u in order.get("units", [])}
            }:
                context = [task.partition("-")[2].removesuffix("-static"), "static diagram"]
            if staged and key in ("static_design", "dynamic_design") and active["role"] == "swe3-inspector" and row.get("unit"):
                context = [row["unit"], f"Independent view review · attempt {active.get('attempt', 1)}"]
            elif key != "rework":
                context.append(f"{active['role']} · attempt {active.get('attempt', 1)}")
        measured = (
            key in MEASURES
            and row.get("total", 0) > 0
            and (
                row.get("state") == "STAGE_COMPLETE"
                or key in ("detailed_design", "specification", "independent_review")
                and ("operation" in row or "view" in row)
            )
        )
        if staged and key in STAGED_MEASURES and row.get("total", 0) > 0 and (
            key != "independent_review" or row.get("final_checks")
        ):
            bar = {"kind": "measured", "done": row["completed"], "total": row["total"], "unit": STAGED_MEASURES[key],
                   "running": working}
            if "approved" in row:
                approval = "unit views approved" if key == "static_design" else "approved"
                bar["sub"] = f"{row['approved']} {approval} · {finding_label(row.get('findings', 0))}"
        elif staged and key == "specification" and "authored" in row:
            authored, reviewed = row["authored"], row["reviewed"]
            detail = f"{row['approved']} approved · {finding_label(row['findings'])}"
            if authored:
                label = "unit specifications reviewed" if completed else "authored specifications reviewed"
                bar = {"kind": "measured", "done": reviewed, "total": authored, "unit": label,
                       "running": working, "sub": detail}
            else:
                bar = {"kind": "step", "step": "checking" if working else "stopped" if stopped else "complete",
                       "action": "Author unit specifications", "activity": "Authoring the first operation"}
        elif measured:
            bar = {"kind": "measured", "done": row["completed"], "total": row["total"], "unit": MEASURES[key], "running": working}
        elif cell_state in ("done", "working", "stopped"):
            bar = {
                "kind": "step",
                "step": "checking" if working else "stopped" if cell_state == "stopped" else "complete",
                "action": entry["name"],
                "activity": entry["unit"],
            }
        else:
            bar = {"kind": "waiting" if cell_state == "waiting" else "idle"}
        if (key == "rework" or (not staged and key in ("specification", "independent_review"))) and cell_state in ("working", "done", "stopped"):
            from . import swe3_floor_items as items

            try:
                if key == "specification":
                    bar = items.authored_bar(root, order, working, row)
                elif key == "independent_review":
                    bar = items.item_review_bar(root, order, working, active if current else {}) or bar
                else:
                    bar = items.rework_bar(root, order, working, row, active if live_activity else {}) or bar
            except (OSError, ValueError, TypeError, KeyError):
                bar = {"kind": "step", "step": "checking" if working else "stopped" if stopped else "complete",
                       "action": entry["name"],
                       "activity": "Finding count unavailable" if key == "rework" else "Unit specification count unavailable"}
        note = (
            "Outside this qualification"
            if out_of_scope
            else " · ".join(context) or ("Receipt recorded" if completed else entry["unit"] if working else None)
        )
        if key == "handoff" and final:
            note = f"{final['phase_outcome']} · {final['passed']}/{final['total']} checks"
        counters = []
        recent_recovery = [item for item in recovery if item["stage"] == key]
        recovered = [item for item in recent_recovery if item["state"] == "RECOVERED"]
        ready = [item for item in recent_recovery if item["state"] == "REPAIR_READY"]
        pending_recovery = [item for item in recent_recovery if item["state"] not in {"RECOVERED", "REPAIR_READY"}]
        if ready:
            counters.extend([["Verified drafts ready", str(len(ready))],
                             ["Ready for the active run", ready[0]["operation"] or ready[0]["unit"]]])
        if pending_recovery:
            item = pending_recovery[0]
            action = {
                "REQUESTED": "Supervisor reviewing the scoped repair",
                "REPAIR_ASSIGNED": "Supervisor assigned the scoped repair",
                "NEEDS_VERIFIED_REPAIR": "Waiting for a verified maintainer correction",
            }[item["state"]]
            impact = "Unit review pending" if item["operation"] else "Dependent design review pending"
            counters.extend([["Drafts awaiting recovery", str(len(pending_recovery))],
                             ["Stalled task", item["task"]], ["Dependency impact", impact],
                             ["Supervisor", action], ["Elapsed recovery", f"{item['seconds']} s"]])
        if recovered:
            counters.extend([["Drafts recovered in this order", str(len(recovered))],
                             ["Longest recovery", f"{max(item['seconds'] for item in recovered)} s"]])
        if staged and key == "specification":
            counters.append(["Unit specification sets reviewed", f"{checked_sets}/{len(units)}"])
            if live_activity:
                from .swe3_floor_items import current_draft_entry, current_item_checks, current_set_checks

                try:
                    checked = current_item_checks(root, order, row.get("specification"), active)
                    if checked:
                        counters.append(["Current USPEC checks judged", f"{checked[0]}/{checked[1]}"])
                    if row.get("review_scope") == "Specification set":
                        set_checks = current_set_checks(root, order, row.get("unit"), active)
                        if set_checks:
                            counters.append(["Current USPEC set checks judged", f"{set_checks[0]}/{set_checks[1]}"])
                    draft = current_draft_entry(root, order, row.get("operation"), active)
                    if draft:
                        counters.append(["Draft USPEC being corrected", f"{draft[0]} of {draft[1]}"])
                except (OSError, ValueError, TypeError, KeyError):
                    pass
        if staged and working and key in ("static_design", "dynamic_design") and row.get("unit"):
            from .swe3_floor_items import rendered_unit_views

            try:
                rendered = rendered_unit_views(root, order, row["unit"], key)
                if rendered:
                    counters.append(["Current unit views rendered", f"{rendered[0]}/{rendered[1]}"])
            except (OSError, ValueError, TypeError, KeyError):
                pass
        if staged and live_activity and key == "independent_review" and row.get("review_scope") == "ASIL B methods":
            from .swe3_floor_items import current_method_checks

            try:
                methods = current_method_checks(root, order, row.get("unit"), active)
                if methods:
                    counters.append(["Current unit ASIL B checks judged", f"{methods[0]}/{methods[1]}"])
            except (OSError, ValueError, TypeError, KeyError):
                pass
        cells.append(
            {
                "id": "swe3-" + key,
                "name": entry["name"],
                "state": cell_state,
                "current": working,
                "bar": bar,
                "job": note,
                "tag": "Qualification" if pilot else module,
                "why": latest.get("reason") if current and stopped else None,
                "what": row.get("at"),
                "counters": counters,
            }
        )
    phase = {
        "carried": False,
        "passed": accepted,
        "inspections": ["INSPECTED"] if "independent_review" in stages else [],
        "first_pass": accepted and not (root / "rework-progress.json").is_file(),
        "last": touched,
        "reworks": len(optional(root / "rework-progress.json").get("history", [])),
        "calls": 0,
        "out_tokens": 0,
        "model_s": 0,
        "frozen": int("verification" in stages),
        "rejected": 0,
        "blocked": latest.get("reason") or state if stopped else None,
    }
    specification = timeline.get("specification", {})
    counts = ("authored", "reviewed", "approved", "findings")
    review_kpi = None
    if staged and all(type(specification.get(key)) is int and specification[key] >= 0 for key in counts):
        review_kpi = {"unit": "Specifications", "total": specification["authored"],
                      **{key: specification[key] for key in ("reviewed", "approved", "findings")}}
    return {
        "wo": wo,
        "part": display_title or (f"{module} HAL + LL " + ("GPU qualification" if pilot else "detailed design")),
        "target": PHASE,
        "at": PHASE,
        "created": _ts(order.get("created_at")),
        "newest": touched,
        "state": production_state,
        "note": final.get("phase_outcome") or latest.get("reason") or next((c["name"] for c in cells if c["current"]), state),
        "active": None,
        "node": None,
        "phases": {**carried_input_phases(root, order), PHASE: phase},
        "swe3_cells": cells,
        "review_kpi": review_kpi,
        "draft_recovery": recovery,
    }
