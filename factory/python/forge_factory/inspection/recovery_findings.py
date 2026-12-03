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


def previous_checks(store, baseline, ledger):
    """Bind the preceding inspector's requested closure tests to current obligation identities."""
    from ..afo.durable import digest
    from . import recovery_lineage

    records = [r for r in store.inspections("SWE.1") if r["baseline_hash"] != baseline["baseline_hash"]]
    if not records:
        return {}
    prior = records[-1]
    old = next(b for b in store.baselines("SWE.1") if b["baseline_hash"] == prior["baseline_hash"])
    # The sealed predecessor snapshot contains its own display mapping, even after a reorder.
    recovery_lineage.snapshot(store.workspace, old)
    raw = store.workspace / recovery_lineage.DIR / (old["files"][recovery_lineage.ATTR] + ".json")
    keys = {r["id"]: r["task"] + "|" + r["key"] for r in json.loads(raw.read_bytes())["requirements"]}
    links = ledger["sources"][prior["baseline_hash"]]
    current = json.loads((store.workspace / recovery_lineage.ATTR).read_bytes())["requirements"]
    by_key = {r["task"] + "|" + r["key"]: r["id"] for r in current}
    checks = {}
    for item, verdict in prior["items"].items():
        for finding in verdict.get("findings", []):
            parsed = decode(finding)
            if not parsed:
                continue
            repair, detail = parsed
            aims = [keys[t] for t in repair["targets"]]
            successors = {k: [by_key[s] for s in links[k]] for k in aims}
            identity = digest([prior["inspection_id"], item, finding])[:16]
            checks.setdefault(item, {})[identity] = {
                "finding": detail, "successors": successors, "group": repair["group"],
                "category": repair["category"], "action": repair["action"], "closure": repair["closure"]}
    return checks


def closure_schema(schema, checks, paths):
    fields = {"id": {"enum": list(checks)}, "result": {"enum": ["CLOSED", "OPEN"]},
              "evidence": {"type": "string", "minLength": 12, "maxLength": 400},
              "source": {"enum": sorted(paths)}}
    values = {"type": "array", "minItems": len(checks), "maxItems": len(checks), "items": {
        "type": "object", "additionalProperties": False, "required": list(fields), "properties": fields}}
    repairs = schema["properties"]["repairs"]
    repair = repairs["items"]
    ids = {"type": "array", "maxItems": len(checks), "items": {"enum": list(checks)}}
    return {**schema, "required": [*schema["required"], "closure_checks"],
            "properties": {**schema["properties"], "closure_checks": values, "repairs": {
                **repairs, "items": {**repair, "required": ["closure_ids", *repair["required"]],
                                    "properties": {"closure_ids": ids, **repair["properties"]}}}}}


def _closure_links(doc):
    links = {}
    for index, repair in enumerate(doc.get("repairs", ())):
        for finding in repair.get("closure_ids", ()):
            links.setdefault(finding, []).append(index)
    return links


def validate_closure(doc, checks):
    replies = doc.get("closure_checks", [])
    if set(checks) != {r["id"] for r in replies} or len(checks) != len(replies):
        return ["Independently resolve every prior closure test exactly once."]
    links = _closure_links(doc)
    errors = [f"Remove unknown closure ID {finding} from repairs." for finding in sorted(links.keys() - checks.keys())]
    for reply in replies:
        finding = reply["id"]
        indices = links.get(finding, [])
        if reply["source"] not in doc["evidence_checked"]:
            errors.append(f"Closure {finding}: include its source in evidence_checked.")
        if reply["result"] == "CLOSED":
            if indices:
                errors.append(f"Closure {finding}: remove this CLOSED closure ID from repairs.")
            continue
        old = checks[finding]
        targets = {swr for ids in old["successors"].values() for swr in ids}
        if not indices:
            scope = ", ".join(sorted(targets)) if targets else f"group {old['group']}"
            errors.append(f"Closure {finding}: link it to a repair for {scope} or add the missing repair.")
            continue
        if len(indices) != 1:
            errors.append(f"Closure {finding}: include this OPEN closure ID exactly once in the repairs.")
        for index in dict.fromkeys(indices):
            fix = doc["repairs"][index]
            if targets and not targets.intersection(fix["targets"]):
                errors.append(f"Closure {finding}: its repair must address one of {', '.join(sorted(targets))}.")
            elif not targets and old["group"] != fix["group"]:
                errors.append(f"Closure {finding}: its repair must use original group {old['group']}.")
    return errors


def audit_closures(doc):
    """Keep the original audit fields, deriving positions only after validation."""
    links = _closure_links(doc)
    return [{**reply, "repair_index": links[reply["id"]][0] if reply["result"] == "OPEN" else -1}
            for reply in doc.get("closure_checks", ())]
