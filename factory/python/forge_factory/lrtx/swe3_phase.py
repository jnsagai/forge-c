"""One idempotent Fabro stage in a grouped, design-first SWE.3 order."""

import argparse
import json
from contextlib import nullcontext
from pathlib import Path

from ..common import utc_now
from . import swe3_design as design
from . import swe3_order as orders
from .swe2_acceptance import identity, lock, read
from .swe3_handoff import review_profile
from .swe3_sources import open_sources
from .swe3_tasks import ContinueStage, TaskRunner, native_batch, save


def publish(root, name, state, completed=0, total=1, **fields):
    value = {
        "work_order": root.parent.name,
        "phase": "SWE.3",
        "stage": name,
        "state": state,
        "completed": completed,
        "total": total,
        "at": utc_now(),
        **fields,
    }
    save(root / "status.json", value)
    history = root / "floor-progress.json"
    counts = read(history) if history.is_file() else {}
    counts[name] = value
    save(history, counts)


def stage(root, name):
    root = Path(root).resolve()
    order = orders.load_order(root)
    idx = orders.STAGES.index(name)
    if idx > orders.STAGES.index(order["through"]):
        raise ValueError("SWE3_STEP_OUTSIDE_ORDER")
    ws = root.parent / "workspace"
    criteria = review_profile()
    if criteria["sha256"] != order["criteria_sha256"]:
        raise ValueError("SWE3_CHECKLIST_CHANGED")
    bundle = open_sources(Path(order["architecture"]), Path(order["source"]))
    if bundle["handoff"]["receipt_sha256"] != order["input_receipt"]:
        raise ValueError("SWE3_INPUT_RECEIPT_CHANGED")
    units = orders.selected_units(bundle["units"], order["pilot_operations"])
    if units != order["units"]:
        raise ValueError("SWE3_APPROVED_SCOPE_CHANGED")
    for previous in orders.STAGES[:idx]:
        prior = read(root / "stages" / (previous + ".json"))
        if prior["order"] != order["order_sha256"] or identity(prior["evidence"]) != prior["sha256"]:
            raise ValueError(f"SWE3_PRECEDING_STAGE_CHANGED:{previous}")
    publish(root, name, "RUNNING")
    if name == "intake":
        from .swe3_runtime import check_runtime

        evidence = {
            "runtime_preflight": check_runtime(),
            "swe2": order["input_receipt"],
            "source_files": bundle["files"],
            "assumptions": bundle["handoff"]["design"]["upstream_assumptions"],
            "swe2_open_findings": bundle["handoff"]["open_findings"],
            "source": bundle["handoff"]["source"]["order"],
            "requirements": sorted(bundle["requirements"]),
            "scope": units,
            "module_operations": len(bundle["functions"]),
            "deferred_for_qualification": sorted(
                set(bundle["functions"]) - {r["operation"] for u in units for r in u["operations"]}
            ),
        }
    else:
        runner = TaskRunner(
            ws, root, order["profile"], criteria["sha256"], Path(order["previous"]) if order["previous"] else None
        )
        if name == "decomposition":
            evidence = design.decomposition(runner, bundle, units)
        elif name == "detailed_design":
            selection = read(root / "stages/decomposition.json")["evidence"]["answer"]["units"]
            evidence = {"operations": {}, "views": {}}
            total = order["scope_count"]
            for unit in units:
                contracts = {}
                for row in unit["operations"]:
                    op = row["operation"]
                    publish(root, name, "RUNNING", len(evidence["operations"]), total, unit=unit["id"], operation=op)
                    receipt = design.design_operation(runner, bundle, unit, op)
                    evidence["operations"][op] = receipt
                    contracts[op] = receipt["answer"]
                definition = next(x for x in selection if x["id"] == unit["id"])
                kinds = ["static", "sequence"] + [k for k in ("activity", "state") if definition["needs_" + k]]
                for kind in kinds:
                    publish(root, name, "RUNNING", len(evidence["operations"]), total, unit=unit["id"], view=kind)
                    receipt = design.design_view(runner, unit, kind, contracts, bundle=bundle)
                    evidence["views"][unit["id"] + "-" + kind] = receipt
            for component in sorted({u["component"] for u in units}):
                members = [u for u in units if u["component"] == component]
                publish(root, name, "RUNNING", len(evidence["operations"]), total, component=component, view="static")
                comp = {"id": component, "responsibility": "Static component, unit and type relationships"}
                evidence["views"][component + "-static"] = design.design_view(
                    runner, comp, "static", members, architecture=bundle["handoff"]["design"]["interfaces"]
                )
        elif name == "specification":
            designs = read(root / "stages/detailed_design.json")["evidence"]["operations"]
            reused = design.inherited_reviewed_specs(root, order, bundle, designs, runner.previous)
            evidence = {}
            for unit in units:
                for row in unit["operations"]:
                    op = row["operation"]
                    publish(root, name, "RUNNING", len(evidence), order["scope_count"], unit=unit["id"], operation=op)
                    evidence[op] = reused.get(op) or design.spec_operation(runner, bundle, unit, op, designs[op])
        else:
            from . import swe3_verification

            evidence = swe3_verification.execute(name, ws, root, order, bundle, criteria, runner)
    save(
        root / "stages" / (name + ".json"),
        {"order": order["order_sha256"], "at": utc_now(), "stage": name, "evidence": evidence, "sha256": identity(evidence)},
    )
    if name == "handoff":
        state = evidence["phase_outcome"]
        publish(root, name, state, evidence["passed"], evidence["total"], package=evidence["package_status"])
        return {"phase": "SWE.3", "stage": name, "state": state, "package": evidence["package_status"]}
    complete = {
        "intake": len(bundle["files"]),
        "decomposition": len(units),
        "detailed_design": order["scope_count"],
        "specification": order["scope_count"],
    }.get(name, 1)
    publish(root, name, "STAGE_COMPLETE", complete, complete)
    return {"phase": "SWE.3", "stage": name, "state": "STAGE_COMPLETE"}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("order", type=Path)
    cli.add_argument("stage", choices=orders.STAGES)
    cli.add_argument("--native-batches", action="store_true")
    args = cli.parse_args(argv)
    try:
        with lock(args.order), native_batch() if args.native_batches else nullcontext():
            result = stage(args.order, args.stage)
    except ContinueStage as checkpoint:
        if not args.native_batches:
            raise
        print(json.dumps({"context_updates": {"swe3_pending": True, "swe3_receipt": str(checkpoint)}}), flush=True)
        return 0
    except Exception as exc:
        previous = read(args.order / "status.json") if (args.order / "status.json").exists() else {}
        publish(
            args.order,
            args.stage,
            "BLOCKED",
            previous.get("completed", 0),
            previous.get("total", 1),
            reason=str(exc)[:360],
            error_type=type(exc).__name__,
        )
        root = Path(args.order)
        source = root / "order.json"
        if source.is_file():
            known = orders.load_order(root)
            save(
                root / "offline_gap.json",
                {
                    "package_status": "BLOCKED",
                    "work_order": known["work_order"],
                    "phase": "SWE.3",
                    "step": args.stage,
                    "source_receipt": known["input_receipt"],
                    "reason": str(exc)[:360],
                    "completed_stage_receipts": {p.stem: read(p).get("sha256") for p in (root / "stages").glob("*.json")},
                    "frozen_baselines": sorted(p.name for p in (root / "baselines").glob("*") if (p / "baseline.json").is_file()),
                    "at": utc_now(),
                },
            )
        print(json.dumps({"phase": "SWE.3", "stage": args.stage, "state": "BLOCKED", "reason": str(exc)[:220]}), flush=True)
        return 2
    if args.native_batches and result.get("package") != "BLOCKED":
        print(json.dumps({"context_updates": {"swe3_pending": False}}), flush=True)
    else:
        print(json.dumps(result), flush=True)
    return 2 if result.get("package") == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
