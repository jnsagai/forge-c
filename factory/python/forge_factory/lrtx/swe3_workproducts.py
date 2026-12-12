"""Publish PlantUML, USPECs and bidirectional refinement relations derived from author receipts."""

import csv
from collections import defaultdict

from ..common import sha256_file
from ..inspection import swtrace, uspec_plan
from .swe2_acceptance import identity, read
from .swe3_design import diagram_source, render_diagram
from .swe3_tasks import save


def operation_record(bundle, unit, row, receipt):
    op = row["operation"]
    entry = bundle["catalog"][op]
    return {
        "id": unit["id"], "function": bundle["functions"][op], "scenario": row["scenario"],
        "path": entry["path"], "locator": entry["locator"], "source_sha256": entry["sha256"],
        "detailed_design": receipt["answer"], "design_receipt": receipt["receipt_sha256"],
    }


def operation_items(unit, row, receipt, original_unit):
    uid, op = unit["id"], row["operation"]
    operation_index = [entry["operation"] for entry in original_unit["operations"]].index(op) + 1
    result = {}
    for number, item in enumerate(receipt["answer"]["items"], 1):
        # Reserve the operation's prefix so that edits to its siblings preserve its IDs.
        spec = f"{uid.replace('SWU', 'USPEC')}-{operation_index:02d}{number:03d}"
        relation = "SWR_REFINEMENT" if item["requirements"] else "ARCHITECTURE_REFINEMENT"
        result[spec] = {**item, "unit": uid, "operation": op, "scenario": row["scenario"], "relation": relation}
    return result


def publish(ws, root, order, bundle):
    p = ws / "workproducts/SWE.3"
    p.mkdir(parents=True, exist_ok=True)
    layout = read(root / "stages/decomposition.json")["evidence"]["answer"]["units"]
    designs = read(root / "stages/detailed_design.json")["evidence"]
    specifications = read(root / "stages/specification.json")["evidence"]
    views = {}
    for key, receipt in designs["views"].items():
        file = (key[:-7] if key.startswith("SWU-") and key.endswith("-static") else key) + ".puml"
        path = ws / swtrace.DESIGN_DIR / file
        path.parent.mkdir(parents=True, exist_ok=True)
        text = diagram_source(receipt["answer"]).strip() + "\n"
        view = render_diagram(text)
        path.write_text(text)
        path.with_suffix(".svg").write_bytes(view)
        views[key] = {
            "path": str(path.relative_to(ws)),
            "sha256": sha256_file(path),
            "svg_sha256": sha256_file(path.with_suffix(".svg")),
            "rationale": receipt["answer"]["rationale"],
        }
    module = bundle["module"].upper()
    markdown = [f"# {module} software unit specifications", ""]
    document = [
        f"# {module} detailed design decisions",
        "",
        f"Accepted architecture {order['upstream_order']} ({order['input_receipt']}).",
        "",
        "The detailed design is recorded in the accompanying PlantUML models. "
        "The decision record carries the unit boundaries, applicable variants, assumptions and sources.",
        "",
    ]
    trace, operations, items = [], {}, {}
    original_units = {u["id"]: u for u in bundle["units"]}
    for unit in order["units"]:
        uid = unit["id"]
        allocation = next(x for x in layout if x["id"] == uid)
        document += [
            f"## {uid} — {unit['responsibility']}",
            "",
            allocation["rationale"],
            "",
            allocation["private_collaborators"],
            "",
            allocation["view_selection"],
            "",
        ]
        ops = [r["operation"] for r in unit["operations"]]
        markdown += [
            f"## {uid}: {unit['responsibility']}",
            f"- SWC: {unit['component']}",
            "- Functions: " + ", ".join(ops),
            f"- Design: {swtrace.DESIGN_DIR}/{uid}.puml",
        ]
        for row in unit["operations"]:
            op = row["operation"]
            entry = bundle["catalog"][op]
            operations[op] = operation_record(bundle, unit, row, designs["operations"][op])
            specification = specifications[op]
            for exclusion in specification.get("excluded_proposals", []):
                document += [
                    "",
                    f"**Applicability for {op} and {exclusion['parent']}**",
                    "",
                    exclusion["decision"],
                    f"The verified precondition is that {exclusion['precondition']}.",
                    f"The draft proposed {exclusion['scenario']}.",
                    f"The delivered implementation is cited at `{exclusion['source']}`.",
                ]
            op_items = operation_items(unit, row, specification, original_units[uid])
            items.update(op_items)
            for spec, item in op_items.items():
                relation = item["relation"]
                refs = ", ".join(item["requirements"] or [row["scenario"]])
                markdown.append(f"- **{spec}** {item['statement']} Operation: {op} Traces: {refs}")
                markdown.append(f"  Verification oracle — {item['oracle']} Authority — {item['authority']}")
                for parent in item["requirements"] or [row["scenario"]]:
                    trace.append(
                        [
                            parent,
                            relation,
                            unit["component"],
                            row["scenario"],
                            uid,
                            spec,
                            op,
                            entry["path"],
                            entry["locator"],
                            entry["sha256"],
                        ]
                    )
        markdown.append("")
    for a in bundle["handoff"]["design"]["upstream_assumptions"]:
        document += [f"### Assumption {a['id']}", "", a["assumption"], "", a["downstream_impact"], "", a["revalidation"], ""]
    for d in bundle["handoff"]["design"]["deviations"]:
        document += [f"### Source decision for {d['requirement']}", "", d["observed"], "", d["disposition"], "", d["source"], ""]
    md = ws / swtrace.UNITS_MD
    md.write_text("\n".join(markdown) + "\n")
    decisions = "\n".join(document) + "\n"
    edits = p / "decision_edits.json"
    if edits.is_file():
        for patch in read(edits):
            if decisions.count(patch["before"]) != 1:
                raise ValueError("SWE3_STALE_NARRATIVE_CORRECTION")
            decisions = decisions.replace(patch["before"], patch["after"], 1)
    (p / "detailed_design.md").write_text(decisions)
    directory = ws / swtrace.UNITS_DIR
    directory.mkdir(exist_ok=True)
    swrs = {key: value["statement"] for key, value in bundle["requirements"].items()}
    from ..brownfield import trace as vendor_trace
    from ..inspection import reqif_export

    parsed = swtrace.parse_units(md.read_text())
    descriptions = {r["scenario"]: u["responsibility"] for u in order["units"] for r in u["operations"]}
    exports = {}
    for unit in parsed:
        out = directory / (unit["id"] + ".reqif")
        out.write_text(swtrace.unit_reqif(unit, swrs, descriptions))
        result = reqif_export.validate(out)
        if result["verdict"] != "PASS":
            raise ValueError(f"SWE3_REQIF_VALIDATION:{unit['id']}:{result['issues'][:2]}")
        exports[unit["id"]] = {**result, "file_sha256": sha256_file(out)}
    save(p / "verification/reqif.json", exports)
    map_rows = [
        {
            "function": op,
            "file": entry["path"],
            "sha256": entry["source_sha256"],
            "unit": entry["id"],
            "uspecs": [key for key, spec in items.items() if spec["operation"] == op],
        }
        for op, entry in operations.items()
    ]
    save(ws / vendor_trace.MAP, {"schema": vendor_trace.SCHEMA, "rows": map_rows})
    code_trace = vendor_trace.check_code(ws, parsed)
    save(p / "verification/code-trace.json", code_trace)
    if code_trace["verdict"] != "PASS":
        raise ValueError("SWE3_VENDOR_CODE_TRACE_FAILED:" + str(code_trace["major_findings"][:5]))
    columns = ["parent", "relation", "swc", "scenario", "unit", "uspec", "operation", "file", "locator", "source_sha256"]
    traces = p / "traceability"
    traces.mkdir(exist_ok=True)
    for name, key in [("forward", 0), ("reverse", 6)]:
        with (traces / (name + ".csv")).open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(columns)
            writer.writerows(sorted(trace, key=lambda row: (row[key], row)))
    catalog = {
        "schema": "forge-c/swe3-grouped-interfaces/1",
        "spec_sha256": sha256_file(md),
        "operations": operations,
        "items": items,
        "views": views,
    }
    save(p / "operation_interfaces.json", catalog)
    plan = uspec_plan.build(ws)
    if {t["uspec"] for t in plan["tasks"]} != set(items) or any(
        t["functions"] != [items[t["uspec"]]["operation"]] for t in plan["tasks"]
    ):
        raise ValueError("SWE3_DOWNSTREAM_PLAN_INCOMPLETE")
    return {
        "units": len(order["units"]),
        "operations": len(operations),
        "specifications": len(items),
        "view_count": len(views),
        "trace_rows": len(trace),
        "interface_sha256": identity(catalog),
        "handoff_plan_sha256": identity(plan),
    }


def unit_evidence(ws, unit):
    p = ws / "workproducts/SWE.3"
    data = read(p / "operation_interfaces.json")
    ops = {k: v for k, v in data["operations"].items() if v["id"] == unit["id"]}
    view_paths = {k: v for k, v in data["views"].items() if k.startswith(unit["id"] + "-")}
    items = defaultdict(dict)
    for key, row in data["items"].items():
        if row["unit"] == unit["id"]:
            items[row["operation"]][key] = row
    return {
        "operations": ops,
        "items": dict(items),
        "views": {k: {"rationale": v["rationale"], "plantuml": (ws / v["path"]).read_text()} for k, v in view_paths.items()},
    }
