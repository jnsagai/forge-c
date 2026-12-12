"""Project one grouped SWE.3 order's recorded checkpoints into the existing floor cells."""

from functools import lru_cache

from ..common import REPO_ROOT, load_yaml
from .progress_api import _ts
from .swe2_acceptance import identity, read

PHASE = "SWE.3"
PROFILE = REPO_ROOT / "specs/025-vendor-code-recovery/checklists/SWE.3.yaml"
MEASURES = {
    "intake": "sealed inputs",
    "decomposition": "software units",
    "detailed_design": "operation contracts",
}


@lru_cache(maxsize=1)
def steps():
    return load_yaml(PROFILE)["progress"]


def optional(path):
    return read(path) if path.is_file() else {}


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
    stages = {p.stem for p in (root / "stages").glob("*.json")}
    timeline = optional(root / "floor-progress.json")
    timeline[latest["stage"]] = latest
    state = latest["state"]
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
        completed = key in stages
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
        context = [str(row[k]) for k in ("component", "unit", "operation", "view", "finding") if row.get(k)]
        if current and working and active.get("role") and (_ts(active.get("at")) or 0) >= (_ts(row.get("at")) or 0):
            task = active.get("task", "")
            if key == "detailed_design" and task in {
                prefix + component + "-static"
                for prefix in ("declare-", "view-")
                for component in {u["component"] for u in order.get("units", [])}
            }:
                context = [task.partition("-")[2].removesuffix("-static"), "static diagram"]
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
        if measured:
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
        if key in ("specification", "independent_review", "rework") and cell_state in ("working", "done", "stopped"):
            from . import swe3_floor_items as items

            try:
                if key == "specification":
                    bar = items.authored_bar(root, order, working, row)
                elif key == "independent_review":
                    bar = items.item_review_bar(root, order, working, active if current else {}) or bar
                else:
                    bar = items.rework_bar(root, order, working, row, active if current else {}) or bar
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
        cells.append(
            {
                "id": "swe3-" + key,
                "name": entry["name"],
                "state": cell_state,
                "current": working,
                "bar": bar,
                "job": note,
                "tag": "Qualification" if pilot else "TIM",
                "why": latest.get("reason") if current and stopped else None,
                "what": row.get("at"),
                "counters": [],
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
    return {
        "wo": wo,
        "part": "TIM HAL + LL " + ("GPU qualification" if pilot else "detailed design"),
        "target": PHASE,
        "at": PHASE,
        "created": _ts(order.get("created_at")),
        "newest": touched,
        "state": production_state,
        "note": final.get("phase_outcome") or latest.get("reason") or next((c["name"] for c in cells if c["current"]), state),
        "active": None,
        "node": None,
        "phases": {PHASE: phase},
        "swe3_cells": cells,
    }
