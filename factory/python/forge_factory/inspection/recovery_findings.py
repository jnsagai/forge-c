"""Structured repair ownership retained in the native inspection's string finding field."""
import json
import re

PREFIX = "REPAIR "
CATEGORIES = ("atomicity", "behavior", "state_transition", "precondition", "failure_path", "source_trace",
              "source_conflict", "scope", "verification", "resource", "lifecycle", "editorial", "other")


def schema(base, paths, rows):
    ids = sorted(rows)
    groups = sorted({r["task"] for r in rows.values()})
    swrs = {"type": "array", "items": {"type": "string", "enum": ids}}
    fields = {"targets": swrs, "examples": swrs, "group": {"enum": ["SET", *groups]},
              "category": {"enum": list(CATEGORIES)}, "action": {"type": "string", "minLength": 8},
              "closure": {"type": "string", "minLength": 8}}
    return {**base, "required": [*base["required"], "repairs"],
            "properties": {**base["properties"], "evidence_checked": {
                **base["properties"]["evidence_checked"], "items": {"type": "string", "enum": sorted(paths)}},
                "repairs": {"type": "array", "maxItems": 10, "items": {
                    "type": "object", "additionalProperties": False, "required": list(fields), "properties": fields}}}}


def validate(doc):
    repairs = doc.get("repairs", [])
    if len(repairs) != len(doc["findings"]):
        return ["Give exactly one repair per finding in the same order. PASS has no findings or repairs."]
    for r in repairs:
        if not r["targets"] and r["group"] == "SET" and r["category"] not in {"source_conflict", "lifecycle", "scope"}:
            return ["Name the affected author task for a missing requirement or supply target SWRs."]
        if set(r["targets"]) & set(r["examples"]):
            return ["A correct comparison example cannot be a repair target."]
    return []


def encode(repair, finding):
    return PREFIX + json.dumps(repair, separators=(",", ":"), ensure_ascii=False) + " " + finding


def decode(text):
    match = re.match(r"^(?:SWE1-\d+: )?REPAIR ", text)
    if not match:
        return None
    try:
        record, end = json.JSONDecoder().raw_decode(text[match.end():])
        return record, text[match.end()+end:].strip()
    except (ValueError, TypeError):
        return None


def target_keys(findings):
    keys = set()
    for f in findings:
        if f.startswith("TARGET_KEYS "):
            value, _ = json.JSONDecoder().raw_decode(f[len("TARGET_KEYS "):])
            keys.update(value)
    return keys
