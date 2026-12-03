"""Sealed requirement evidence for explicitly selected vendor recovery orders."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from ..brownfield.api_index import _range
from ..brownfield.scope import index, strip_comments
from ..common import sha256_bytes
from . import inventory as GI

PATH = "inputs/vendor-recovery-evidence.json"
ROLE = "vendor_recovery_evidence"
SCHEMA = "forge-c/vendor-recovery-evidence/1"
MAX_FUNCTION_CHARS = 16_000
MAX_DATASHEET_CHARS = 24_000


def _gap(code: str, name: str) -> GI.InputGap:
    return GI.InputGap(f"INPUT_GAP:VENDOR_RECOVERY_{code}:{name}")


def build(spec: dict, inv: dict, listed: list[dict], inputs: dict[str, bytes],
          delivery: dict[str, bytes]) -> bytes:
    from ..workorder import split_sections

    entries = []
    rows = {row["name"]: row for row in inv["inputs"]}
    target = spec["target"]
    applicability = f"{target['part_number']} / silicon revision {target['silicon_revision']}"
    for item in listed:
        kind = GI.document_kind(item["role"])
        if not kind:
            continue
        path = item["path"]
        name = Path(path).name
        row = rows[name]
        if not row.get("revision") or sha256_bytes(inputs[path]) != row["sha256"]:
            raise _gap("DOCUMENT_IDENTITY", name)
        text = inputs[path].decode("utf-8")
        parts, locators = split_sections(text, Path(path).stem.split("-")[0])
        declared = next((i.get("recovery_sections") for i in spec["inputs"]
                         if Path(i["path"]).name == name), None)
        if declared is not None and (not isinstance(declared, list) or not declared
                                     or any(not isinstance(s, str) for s in declared)):
            raise _gap("DOCUMENT_SECTIONS", name)
        selected = defaultdict(list)
        for record in locators:
            section, _, _, fragment = record.split(" | ", 3)
            if declared is None or section in declared:
                selected[section].append(parts[fragment])
        if declared is not None and set(declared) != selected.keys():
            raise _gap("DOCUMENT_SECTIONS", name)
        if not selected:
            selected["document"].append(text)
        if kind == "datasheet" and sum(len(p) for group in selected.values() for p in group) > MAX_DATASHEET_CHARS:
            raise _gap("DATASHEET_NEEDS_BOUNDED_SECTIONS", name)
        for locator, fragments in selected.items():
            groups = [g["group"] for g in spec["scope_rule"]["in"]
                      if any(locator == f or locator.startswith(f + ".") for f in g.get("rm_features", []))]
            entries.append({**_entry(row, kind, locator, applicability, "".join(fragments), path),
                            "groups": groups, "general": kind == "datasheet" or not item["role"].endswith("_chapter")})
    if {e["kind"] for e in entries} != {"datasheet", "reference_manual"}:
        raise _gap("DATASHEET_AND_REFERENCE_MANUAL_REQUIRED", inv["module"])

    functions = defaultdict(list)
    for api in inv["api"]:
        if api["scope_class"] == "in":
            functions[api["file"]].append(api)
    supporting = supporting_definitions(rows, delivery, functions)
    for path, apis in functions.items():
        row = rows[path]
        data = delivery[path]
        if sha256_bytes(data) != row["sha256"]:
            raise _gap("DELIVERY_IDENTITY", path)
        text = data.decode("utf-8")
        lines, code = text.splitlines(), strip_comments(text).splitlines()
        definitions = defaultdict(list)
        for definition in index(text, path):
            definitions[definition.name].append(definition)
        for api in apis:
            operation = api["function"]
            matches = definitions[operation]
            if len(matches) != 1:
                raise _gap("FUNCTION_DEFINITION", operation)
            start, end, _ = _range(lines, code, matches[0].line)
            excerpt = "\n".join(lines[start - 1:end]) + "\n"
            if len(excerpt) > MAX_FUNCTION_CHARS or end < matches[0].line:
                raise _gap("FUNCTION_NEEDS_BOUNDED_EVIDENCE", operation)
            names = support_references(strip_comments(excerpt))
            support = [item for name in sorted(names) for item in supporting.get(name, [])]
            entries.append({**_entry(row, "vendor_code", f"{operation}:L{start}-L{end}",
                                     applicability, excerpt, path, operation),
                            **({"support": support} if support else {}),
                            "definition": {"name": operation, "file": path, "line": matches[0].line,
                                           "kind": matches[0].kind}})
    return GI.render({"schema": SCHEMA, "entries": entries})


def _entry(row: dict, kind: str, locator: str, applicability: str, text: str, path: str,
           operation: str | None = None) -> dict:
    return {"input_id": row["input_id"], "kind": kind, "revision": row["revision"], "sha256": row["sha256"],
            "locator": locator, "applicability": applicability, "text": text, "path": path,
            **({"operation": operation} if operation else {})}


def load(ws: Path, manifest: dict) -> list[dict]:
    bound = [i for i in manifest["inputs"] if i.get("role") == ROLE and i.get("path") == PATH]
    data = (ws / PATH).read_bytes()
    if len(bound) != 1 or sha256_bytes(data) != bound[0]["sha256"]:
        raise _gap("EVIDENCE_CHANGED", PATH)
    return json.loads(data)["entries"]


def sources(entries: list[dict]) -> list[dict]:
    out = []
    for entry in entries:
        text = json.dumps(entry, ensure_ascii=False, sort_keys=True)
        out.append({"path": f"{entry['path']}#{entry['locator']}", "text": text,
                    "sha256": sha256_bytes(text.encode())})
    return out


def for_task(entries: list[dict], task: dict) -> list[dict]:
    return [e for e in entries if e.get("operation") in task.get("functions", [])
            or e.get("general") or task.get("group") in e.get("groups", [])
            or (e["kind"] == "reference_manual" and e["locator"] in task.get("features", []))]


def configure_delivery(wo: str, spec: dict, inventory: dict, evidence: bytes) -> dict:
    """Use the same explicit API scope for requirement recovery and later delivery checks."""
    from ..brownfield.delivery import store_dir

    in_scope = [e["definition"] for e in json.loads(evidence)["entries"] if e["kind"] == "vendor_code"]
    excluded = sorted(a["function"] for a in inventory["api"] if a["scope_class"] == "out")
    scope = {"schema": "forge-c/delivery-scope/0.1", "functions": in_scope,
             "excluded": excluded, "excluded_count": len(excluded)}
    (store_dir(wo) / "scope.json").write_bytes(GI.render(scope))
    return {**spec, "delivery": {**spec["delivery"], "scope": {"functions": [f["name"] for f in in_scope]}}}


def support_references(code: str) -> set[str]:
    """Installed DMA callbacks and conditional HAL disable macros belonging to a public operation."""
    callbacks = re.findall(r"->Xfer\w*Callback\s*=\s*(\w+)\s*;", code)
    macros = re.findall(r"\b(__HAL_\w+_DISABLE)\s*\(", code)
    return set(callbacks + macros)


def supporting_definitions(rows, delivery, functions):
    wanted = set()
    for path in functions:
        wanted.update(support_references(strip_comments(delivery[path].decode())))
    out = defaultdict(list)
    for path, data in delivery.items():
        if not wanted or path not in rows or not path.endswith((".h", ".c")):
            continue
        text = data.decode()
        if not any(name in text for name in wanted):
            continue
        row = rows[path]
        if sha256_bytes(data) != row["sha256"]:
            raise _gap("DELIVERY_IDENTITY", path)
        lines, code = text.splitlines(), strip_comments(text).splitlines()
        for d in index(text, path):
            if d.name not in wanted:
                continue
            start = end = d.line
            if d.kind == "macro":
                while end < len(lines) and lines[end - 1].rstrip().endswith(chr(92)):
                    end += 1
            else:
                start, end, _ = _range(lines, code, d.line)
            excerpt = "\n".join(lines[start - 1:end])
            if len(excerpt) > MAX_FUNCTION_CHARS:
                raise _gap("SUPPORT_NEEDS_BOUNDED_EVIDENCE", d.name)
            out[d.name].append({"name": d.name, "input_id": row["input_id"], "path": path, "sha256": row["sha256"],
                                "locator": f"{d.name}:L{start}-L{end}", "text": excerpt})
    return out


# Restrict this precheck to resource budgets and deadlines. A data transfer width is a different obligation.
RESOURCE_LIMIT = re.compile(r"\b(?:budget|footprint|deadline|latency|static RAM|flash memory|stack usage|"
                            r"CPU cycles|execution time)\b|\bwithin\s+\d", re.I)
QUANTITY = re.compile(r"\b(\d+(?:[,.]\d+)*)\s*(bytes?|[km]i?b|b|microseconds?|µs|μs|us|milliseconds?|ms|"
                      r"cycles?|instructions?)\b", re.I)


def resource_quantities(text):
    from decimal import Decimal
    units = {"byte": ("byte", 1), "bytes": ("byte", 1), "b": ("byte", 1), "kb": ("byte", 1000),
             "kib": ("byte", 1024), "mb": ("byte", 1000000), "mib": ("byte", 1048576),
             **{u: ("us", 1) for u in ("µs", "μs", "us", "microsecond", "microseconds")},
             **{u: ("us", 1000) for u in ("ms", "millisecond", "milliseconds")}}
    values = set()
    for amount, unit in QUANTITY.findall(text):
        unit = unit.lower()
        kind, factor = units.get(unit, (unit.rstrip("s"), 1))
        values.add((kind, Decimal(amount.replace(",", "")) * factor))
    return values


def resource_findings(row, entries):
    statement = row["statement"]
    quantities = resource_quantities(statement) if RESOURCE_LIMIT.search(statement) else set()
    if not quantities:
        return []
    cited = {(link["input_id"], link["locator"]) for link in row["links"]}
    allowed = set()
    for source in entries:
        if (source["input_id"], source["locator"]) in cited:
            allowed.update(resource_quantities(source["text"]))
    if not quantities <= allowed:
        return [("RECOVERY_RESOURCE_EVIDENCE", "Supply the applicable resource limit in its sealed source "
                 "or record the unallocated target as an open decision.")]
    return []


def behavior_findings(r, entries):
    """Check observable claims for vendor stateful interfaces against the sealed, applicable implementation."""
    out = resource_findings(r, entries)
    criterion = r.get("verification_criterion", "").lower()
    if not criterion or re.search(r"(?:observes?|confirms?|shows?|verifies?) (?:the )?(?:behaviou?r|statement|requirement)"
                                  r"(?: (?:the statement specifies|is met|under its precondition))?[.]?$", criterion):
        out.append(("RECOVERY_VERIFICATION_INTENT", "Specify the stimulus and an independently observable result."))
    cited = {(link["input_id"], link["locator"]) for link in r["links"] if link["kind"] == "derive"}
    ops = set(r["operations"])
    if len(ops) > 1 and all(op.startswith("LL_") for op in ops):
        actions = {re.split(r"_(?=[A-Z][a-z])", op)[-1] for op in ops}
        verbs = {x.group() for a in actions if (x := re.match(r"Get|Set|Enable|Disable|IsEnabled", a))}
        if len(verbs) > 1:
            out.append(("RECOVERY_DISTINCT_OBLIGATIONS", "Separate independently callable setters, getters and commands."))
    for entry in entries:
        op = entry.get("operation")
        if op not in ops or not op.startswith("HAL_"):
            continue
        if (entry["input_id"], entry["locator"]) not in cited:
            out.append(("RECOVERY_API_TRACE", f"Trace the software interface {op} to {entry['input_id']} {entry['locator']}."))
        statement = r["statement"].lower()
        if op == "HAL_TIM_IC_Start_DMA" and "complet" in statement:
            effect = statement.partition(" shall ")[2]
            ready = re.search(r"\b(?:put|set|return|transition|restore|mark|place|become)\b[^.;]{0,100}"
                              r"\b(?:to |as |is |into (?:the )?)?ready\b", effect)
            if ready and not re.search(r"\b(?:not|never)\b", effect[:ready.start()]):
                callbacks = [s for s in entry.get("support", []) if s["name"] == "TIM_DMACaptureCplt"]
                if not callbacks:
                    out.append(("RECOVERY_CALLBACK_SOURCE_MISSING", "Retrieve the completion callback definition "
                                "before claiming a READY transition."))
                elif not any(re.search(r"CHANNEL_(?:N_)?STATE_SET|->State\s*=", strip_comments(s["text"]))
                             for s in callbacks):
                    out.append(("RECOVERY_CALLBACK_EFFECT", "The sealed TIM_DMACaptureCplt selects and clears the "
                                "active channel. Distinguish that action from restoring the channel or handle state."))
    return out


def missing_stop_effects(requirements, entries, operations):
    issues = []
    for entry in entries:
        op = entry.get("operation")
        if op not in operations or not re.match(r"HAL_TIM_.*_Stop(?:_IT|_DMA)?$", op):
            continue
        if not re.search(r"TIM_CHANNEL_STATE_SET\([^;]*HAL_TIM_CHANNEL_STATE_READY", strip_comments(entry["text"])):
            continue
        rows = [r for r in requirements if op in r.get("operations", [])]
        if rows and not any(re.search(r"\bready\b", r["statement"].split(" shall ")[-1], re.I) for r in rows):
            issues.append(f"[{rows[0]['key']}] RECOVERY_STOP_STATE: {op} sets the selected channel READY on "
                          f"successful stop ({entry['input_id']} {entry['locator']}). Cover the observable transition.")
    return issues
