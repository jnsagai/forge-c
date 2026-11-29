"""Sealed requirement evidence for explicitly selected vendor recovery orders."""
from __future__ import annotations

import json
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
            entries.append({**_entry(row, "vendor_code", f"{operation}:L{start}-L{end}",
                                     applicability, excerpt, path, operation),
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
