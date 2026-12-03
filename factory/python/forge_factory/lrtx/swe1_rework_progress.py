"""Independent evidence for comparing consecutive repairs to one SWE.1 requirement."""
from __future__ import annotations

import json

from ..common import canonical_json, sha256_bytes

FIELD = "repair_comparison"
PRESERVATION_EVIDENCE_MAX_CHARS = 2000
INSTRUCTIONS = (
    "Compare this requirement with the supplied previous version. For every requested repair, report whether "
    "the exact defect is CLOSED or OPEN. For OPEN, give its current finding index, and for CLOSED use -1. "
    "Verify that every supported behavior, source obligation and verification "
    "intent survives, and that previously closed findings remain closed. Correcting a claim refuted by the source "
    "is allowed. Cite the source or concrete before-and-after evidence in preservation_evidence "
    f"within {PRESERVATION_EVIDENCE_MAX_CHARS} characters. "
    "For every applicable finding in your current verdict (use its zero-based index), classify it as EXISTING "
    "only if the defect is present in both versions, INTRODUCED if the edit caused it, or UNPROVEN if you cannot "
    "determine its origin. For EXISTING give the exact relevant excerpt visible in the same requirement field "
    "in both versions. Cite the entire relevant clause even for a missing condition. An unchanged excerpt is not "
    "sufficient if surrounding changes created the defect. Do not equate findings just because they share a criterion."
)


def context(target: dict | None) -> dict | None:
    if not target or "previous_requirement" not in target:  # an in-flight checkpoint from the earlier rule
        return None
    before = target["previous_requirement"]
    if sha256_bytes(canonical_json(before)) != target["compared_to"]:
        raise ValueError("SWE1_REWORK_PREDECESSOR_CHANGED")
    return {"previous": before, "requested": target["requested_findings"],
            "previously_closed": target.get("previously_closed", [])}


def artifact(comparison: dict) -> dict:
    content = json.dumps(comparison, indent=1, sort_keys=True)
    return {"path": "lrtx:previous-requirement-and-repairs", "text": content,
            "sha256": sha256_bytes(content.encode())}


def _object(props):
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def _enum(*values):
    return {"type": "string", "enum": list(values)}


def schema(base: dict, comparison: dict) -> dict:
    origins = _object({
        "index": {"type": "integer", "minimum": 0, "maximum": 23},
        "origin": _enum("EXISTING", "INTRODUCED", "UNPROVEN"),
        "field": _enum("", *sorted(comparison["previous"])),
        "excerpt": {"type": "string", "maxLength": 800},
    })
    proof = _object({
        "preservation": _enum("PRESERVED", "REGRESSION", "UNPROVEN"),
        "preservation_evidence": {"type": "string", "minLength": 12,
                                  "maxLength": PRESERVATION_EVIDENCE_MAX_CHARS, "pattern": r"\S"},
        "repairs": _object({label: _object({"status": _enum("CLOSED", "OPEN"),
                                          "finding_index": {"type": "integer", "minimum": -1, "maximum": 23}})
                            for label in comparison["requested"]}),
        "origins": {"type": "array", "maxItems": 24, "items": origins},
    })
    return _object({**base["properties"], FIELD: proof})


def applicable(findings: list[dict]) -> set[int]:
    return {i for i, f in enumerate(findings) if f["severity"] != "N/A" or f["input_uncertainty"]}


def _text(row: dict, field: str) -> str:
    value = row.get(field, "")
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def validate(doc: dict, current: dict, comparison: dict) -> list[str]:
    proof = doc[FIELD]
    relevant = applicable(doc["findings"])
    indexes = [row["index"] for row in proof["origins"]]
    errors = []
    if len(indexes) != len(relevant) or set(indexes) != relevant:
        errors.append("Classify every applicable finding exactly once by its index.")
    for label, repair in proof["repairs"].items():
        index = repair["finding_index"]
        if (repair["status"] == "OPEN" and index not in relevant) or (repair["status"] == "CLOSED" and index != -1):
            errors.append(f"{label} needs the current finding index if OPEN, or -1 if CLOSED.")
    for row in proof["origins"]:
        if row["origin"] != "EXISTING":
            continue
        field, excerpt = row["field"], row["excerpt"].strip()
        if not field or len(excerpt) < 12 or any(
                excerpt not in _text(obj, field) for obj in (comparison["previous"], current)):
            errors.append(f"Finding {row['index']} needs an exact excerpt from the same field of both versions.")
    return errors


def safe(proof: dict, findings: list[dict]) -> bool:
    return (proof["preservation"] == "PRESERVED"
            and all(row["origin"] == "EXISTING" for row in proof["origins"])
            and not any(f["input_uncertainty"] for f in findings))


def closed(proof: dict, comparison: dict) -> list[dict]:
    return [finding for label, finding in comparison["requested"].items()
            if proof["repairs"][label]["status"] == "CLOSED"]
