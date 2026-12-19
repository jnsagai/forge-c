"""Recheck immutable SWE.3 operation and diagram checkpoints without calling either model."""

import argparse
import os
from pathlib import Path

from cre_qualification_batch import sealed
from forge_factory.common import REPO_ROOT, sha256_bytes, sha256_file
from forge_factory.lrtx import structured, swe3_design as design, swe3_phase as phase, swe3_tasks as tasks
from forge_factory.lrtx.swe3_order import load_order
from forge_factory.reliability.parallel import ordered_map


class ContractCheck:
    def __init__(self, answer):
        self.answer = answer
        self.issues = []

    def perform(self, role, task, instructions, sources, schema, verify, **kwargs):
        self.issues = structured.validate(self.answer, schema) or verify(self.answer)
        return {"answer": self.answer}


def checkpoints(detail, order):
    seen = set()
    for unit in order["units"]:
        uid, component = unit["id"], unit["component"]
        for operation in (row["operation"] for row in unit["operations"]):
            scope = f"{uid}-{operation}"
            for kind in ("operation-contract", "operation-specifications"):
                if (detail / "stages" / f"unit-{scope}-{kind}.json").exists():
                    yield kind, unit, operation, phase.checkpoint(detail, order, scope, kind)
        for scope, kind in ((uid, "static"), (uid, "dynamic"), (component, "static")):
            if (scope, kind) in seen or not (detail / "stages" / f"unit-{scope}-{kind}.json").exists():
                continue
            seen.add((scope, kind))
            receipt = phase.checkpoint(detail, order, scope, kind)
            for view, body in ({f"{scope}-static": receipt} if "answer" in receipt else receipt).items():
                yield "diagram", unit, view, body


def preflight(detail, output, jobs):
    order = load_order(detail)
    entries = list(checkpoints(detail, order))
    bundle = phase.open_sources(Path(order["architecture"]), Path(order["source"]))
    if bundle["handoff"]["receipt_sha256"] != order["input_receipt"]:
        raise ValueError("SWE.3 preflight admission evidence changed")
    jar = design.plantuml_jar()
    runtime = {name: sha256_file(REPO_ROOT / "factory/python/forge_factory/lrtx" / name) for name in
               ("swe3_design.py", "swe3_phase.py", "swe3_sources.py", "structured.py")}
    runtime["preflight"] = sha256_file(Path(__file__))
    runtime["plantuml"] = sha256_file(jar) if jar and any(kind == "diagram" for kind, *_ in entries) else None
    identity = tasks.identity({"order": order["order_sha256"], "runtime": runtime, "entries": entries})
    report_path = output / order["order_sha256"] / f"{identity}.json"
    if report_path.exists():
        return sealed(report_path)

    def check(entry):
        kind, unit, name, receipt = entry
        receipt_hash = tasks.identity(receipt)
        key = tasks.identity({"runtime": runtime, "order": order["order_sha256"], "kind": kind,
                              "unit": unit["id"], "name": name, "input": receipt_hash})
        cache = output / order["order_sha256"] / "checks" / f"{key}.json"
        if cache.exists():
            return sealed(cache)
        answer = receipt["answer"]
        issues, item_count, svg_digest = [], 0, None
        if kind == "operation-contract":
            audit = ContractCheck(answer)
            design.design_operation(audit, bundle, unit, name)
            issues = audit.issues
        elif kind == "operation-specifications":
            code = design.operation_sources(bundle, name)["code"]
            for position, item in enumerate(answer["items"], 1):
                item_count += 1
                for issue in (*design.specification_authority_issues(bundle, name, item, code),
                              *design.specification_behavior_issues(bundle, name, item, code)):
                    issues.append(f"{position}:{issue}")
        else:
            try:
                svg_digest = sha256_bytes(design.render_diagram(design.diagram_source(answer)))
            except (OSError, RuntimeError, ValueError) as exc:
                issues.append(str(exc))
        row = {"kind": kind, "name": name, "input": receipt_hash, "items": item_count,
               "svg_sha256": svg_digest, "issues": issues}
        sealed_row = {**row, "sha256": tasks.identity(row)}
        tasks.save(cache, sealed_row)
        return sealed_row

    results = ordered_map(check, entries, jobs=jobs)
    body = {"schema": "forge-c/swe3-cpu-preflight/1", "order": order["order_sha256"], "input": identity,
            "runtime": runtime, "model_calls": 0, "rows": results,
            "result": "FINDINGS" if any(row["issues"] for row in results) else "PASS"}
    report = {**body, "sha256": tasks.identity(body)}
    tasks.save(report_path, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detail", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--active-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    detail, output = args.detail.resolve(strict=True), args.output.resolve()
    if output == detail.parent or output.is_relative_to(detail.parent):
        parser.error("Preflight evidence must be stored outside the native work order")
    if args.active_only and any((detail / terminal).is_file() for terminal in ("offline_review.json", "offline_gap.json")):
        return
    report = preflight(detail, output, args.jobs)
    print(report["result"], len(report["rows"]), report["sha256"], flush=True)


if __name__ == "__main__":
    main()
