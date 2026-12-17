"""Compare serial and continuous-batch SWE.3 reviews against sealed inspection evidence."""

import argparse
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from . import profile, swe3_review as review, swe3_tasks as tasks
from .swe3_handoff import review_profile
from .swe3_order import load_order
from .swe3_phase import checkpoint
from .swe3_sources import open_sources
from .swe3_workproducts import operation_items, operation_record


MIN_THROUGHPUT_GAIN = 1.15


def dispositions(rows):
    return {
        key: {field: row[field] for field in ("status", "classification", "work_product", "target")}
        for key, row in sorted(rows.items())
    }


def verified_inspection(root, spec, checks):
    expected = {key for key, _ in checks}
    for ending in ("-1-resolved", "-1"):
        task = f"inspect-{spec}{ending}"
        receipts = []
        for path in (root / "tasks" / task).glob("*.json"):
            if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
                continue
            row = tasks.checked_receipt(path, path.stem)
            if row and row.get("task") == task and row.get("role") == "swe3-inspector" and set(row["answer"]) == expected:
                receipts.append(row)
        if len(receipts) == 1:
            return receipts[0]
        if receipts:
            raise ValueError(f"SWE3_BATCH_AMBIGUOUS_INSPECTION:{spec}")
    raise ValueError(f"SWE3_BATCH_MISSING_INSPECTION:{spec}")


def freeze(root, unit_id, selected):
    """Freeze only inspected specifications with sealed unit inputs and independently bound verdicts."""
    root = Path(root)
    if len(set(selected)) != len(selected) or len(selected) < 4:
        raise ValueError("SWE3_BATCH_NEEDS_DISTINCT_CASES")
    order, criteria = load_order(root), review_profile()
    if order["criteria_sha256"] != criteria["sha256"]:
        raise ValueError("SWE3_BATCH_CHECKLIST_CHANGED")
    sealed_profile = profile.load(order["profile"])
    if sealed_profile["_sha256"] != order["profile_sha256"]:
        raise ValueError("SWE3_BATCH_PROFILE_CHANGED")
    bundle = open_sources(Path(order["architecture"]), Path(order["source"]))
    unit, = (row for row in order["units"] if row["id"] == unit_id)
    original, = (row for row in bundle["units"] if row["id"] == unit_id)
    contracts = checkpoint(root, order, unit_id, "contracts")
    specs = checkpoint(root, order, unit_id, "specifications")
    checks = [(row["id"], str(row)) for row in criteria["uspec_quality"]["individual"]]
    chosen = set(selected)
    cases = {}
    for row in unit["operations"]:
        op = row["operation"]
        items = operation_items(unit, row, specs[op], original)
        for spec in chosen & items.keys():
            item = items[spec]
            operation = operation_record(bundle, unit, row, contracts[op])
            receipt = verified_inspection(root, spec, checks)
            if receipt["model"] != profile.role_models(sealed_profile)["inspector"]:
                raise ValueError(f"SWE3_BATCH_INSPECTOR_CHANGED:{spec}")
            sources = [*review.op_material(bundle, unit, op), tasks.source("unit-design", operation)]
            cases[spec] = {
                "id": spec,
                "expected": dispositions(receipt["answer"]),
                "inspection_receipt": receipt["receipt_sha256"],
                "inputs": review.specification_item_sources(bundle, op, sources, spec, item),
                "digests": review.specification_digest_evidence(bundle, op, operation, item),
            }
    if cases.keys() != chosen:
        raise ValueError("SWE3_BATCH_CASE_OUTSIDE_UNIT")
    if not any(row["status"] == "FINDING" for case in cases.values() for row in case["expected"].values()):
        raise ValueError("SWE3_BATCH_NEEDS_KNOWN_FINDING")
    body = {"schema": "swe3-inspection-batch-cases/1", "order": order["order_sha256"],
            "profile": order["profile"], "profile_sha256": order["profile_sha256"],
            "criteria": criteria["sha256"], "checks": [list(check) for check in checks],
            "cases": [cases[spec] for spec in selected]}
    return {**body, "sha256": tasks.identity(body)}


def verified_body(document, schema):
    body = {key: value for key, value in document.items() if key != "sha256"}
    if body.get("schema") != schema or document.get("sha256") != tasks.identity(body):
        raise ValueError(f"SWE3_BATCH_EVIDENCE_CHANGED:{schema}")
    return body


def run_arm(plan, slots, effective_context, *, make_runner=tasks.TaskRunner):
    verified_body(plan, "swe3-inspection-batch-cases/1")
    if slots not in (1, 2):
        raise ValueError("SWE3_BATCH_INVALID_RUNTIME")
    current = profile.load(plan["profile"])
    if current["_sha256"] != plan["profile_sha256"] or review_profile()["sha256"] != plan["criteria"]:
        raise ValueError("SWE3_BATCH_CONTROLS_CHANGED")
    if not 1 <= effective_context <= int(current["runtime"]["context_limit_tokens"]):
        raise ValueError("SWE3_BATCH_INVALID_RUNTIME")

    with TemporaryDirectory(prefix="swe3-batch-inspection-") as scratch:
        work = Path(scratch)

        def inspect_case(case):
            root = work / case["id"]
            root.mkdir()
            runner = make_runner(root, root / "detail", plan["profile"], plan["criteria"])
            runner.context = effective_context
            t0 = time.monotonic()
            try:
                rows = review.inspect_specification(runner, case["id"], plan["checks"], case["inputs"],
                                                    guided=True, digests=case["digests"])
                verdicts = dispositions(rows)
                result = {"dispositions": verdicts, "matches_expected": verdicts == case["expected"]}
            except (OSError, ValueError, TimeoutError) as exc:
                result = {"error": type(exc).__name__, "matches_expected": False}
            return {"id": case["id"], "started": t0, "ended": time.monotonic(), **result}

        began = time.monotonic()
        with ThreadPoolExecutor(max_workers=slots) as pool:
            results = list(pool.map(inspect_case, plan["cases"]))
        elapsed = time.monotonic() - began
    body = {"schema": "swe3-inspection-batch-arm/1", "plan": plan["sha256"], "slots": slots,
            "request_context": effective_context, "elapsed_s": round(elapsed, 6), "results": results}
    return {**body, "sha256": tasks.identity(body)}


def compare(plan, baseline, candidate, runtime):
    verified_body(plan, "swe3-inspection-batch-cases/1")
    sequence = [case["id"] for case in plan["cases"]]
    for slots, arm in enumerate((baseline, candidate), 1):
        verified_body(arm, "swe3-inspection-batch-arm/1")
        if arm["plan"] != plan["sha256"] or arm["slots"] != slots or [r["id"] for r in arm["results"]] != sequence:
            raise ValueError("SWE3_BATCH_DENOMINATOR_CHANGED")
    if baseline["request_context"] != candidate["request_context"]:
        raise ValueError("SWE3_BATCH_CONTEXT_CHANGED")
    if min(baseline["elapsed_s"], candidate["elapsed_s"]) <= 0:
        raise ValueError("SWE3_BATCH_INVALID_TIMINGS")
    ratio = baseline["elapsed_s"] / candidate["elapsed_s"]
    expected = all(result.get("dispositions") == case["expected"]
                   for arm in (baseline, candidate) for case, result in zip(plan["cases"], arm["results"]))
    controlled = (
        runtime.get("source_profile_sha256") == plan["profile_sha256"]
        and runtime.get("verified_arms") == [baseline["sha256"], candidate["sha256"]]
        and runtime.get("observed_slots") == [1, 2]
        and runtime.get("same_model_precision_and_mtp") is True
        and runtime.get("entire_model_on_gpu") is True
        and runtime.get("gpu_headroom_ok") is True
        and runtime.get("independent_requests_overlapped_on_gpu") is True
    )
    return {"qualified": controlled and expected and ratio >= MIN_THROUGHPUT_GAIN,
            "controls_verified": controlled, "expected_verdicts_retained": expected,
            "cases": len(sequence), "throughput_ratio": round(ratio, 4), "minimum_ratio": MIN_THROUGHPUT_GAIN}


def author_smoke(plan):
    verified_body(plan, "swe3-inspection-batch-cases/1")
    current = profile.load(plan["profile"])
    role = profile.role_models(current)["author"]
    if current["_sha256"] != plan["profile_sha256"] or review_profile()["sha256"] != plan["criteria"]:
        raise ValueError("SWE3_BATCH_CONTROLS_CHANGED")
    fixture = {"status": "local-author-operational"}
    with TemporaryDirectory(prefix="swe3-batch-author-") as scratch:
        work = Path(scratch)
        runner = tasks.TaskRunner(work, work / "detail", plan["profile"], plan["criteria"])
        receipt = runner.perform(
            "author", "qualify-author-gateway",
            "Return the exact status in the qualification evidence as a JSON object with the requested field.",
            [tasks.source("qualification-evidence", fixture)], tasks.obj(status={"enum": [fixture["status"]]}),
            lambda answer: [] if answer == fixture else ["SWE3_BATCH_AUTHOR_FIXTURE_CHANGED"],
        )
    if receipt["model"] != role or receipt["answer"] != fixture:
        raise ValueError("SWE3_BATCH_AUTHOR_ROLE_UNVERIFIED")
    return {"model": role, "receipt": receipt["receipt_sha256"], "plan": plan["sha256"], "passed": True}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("freeze")
    setup.add_argument("detail", type=Path)
    setup.add_argument("unit")
    setup.add_argument("output", type=Path)
    setup.add_argument("items", nargs="+")
    arm = commands.add_parser("arm")
    arm.add_argument("plan", type=Path)
    arm.add_argument("slots", type=int, choices=(1, 2))
    arm.add_argument("effective_context", type=int)
    arm.add_argument("output", type=Path)
    author = commands.add_parser("author-smoke")
    author.add_argument("plan", type=Path)
    author.add_argument("output", type=Path)
    assess = commands.add_parser("compare")
    for name in ("plan", "baseline", "candidate", "runtime", "output"):
        assess.add_argument(name, type=Path)
    args = cli.parse_args(argv)
    if args.output.exists() or args.output.is_symlink():
        raise ValueError("SWE3_BATCH_OUTPUT_ALREADY_EXISTS")
    if args.command == "freeze":
        result = freeze(args.detail, args.unit, args.items)
    elif args.command == "arm":
        result = run_arm(tasks.read(args.plan), args.slots, args.effective_context)
    elif args.command == "author-smoke":
        result = author_smoke(tasks.read(args.plan))
    else:
        result = compare(*(tasks.read(path) for path in (args.plan, args.baseline, args.candidate, args.runtime)))
    tasks.save(args.output, result)


if __name__ == "__main__":
    main()
