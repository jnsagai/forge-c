#!/usr/bin/env python3
"""Offline SWE.3 inventory profiler. Reads supplied JSON files and prints JSON.

Requires Python 3.9+. No imports from Forge-C, model calls, filesystem discovery,
writes, or admission decisions. Use a trusted summary from a pinned review commit.
This tool checks artifact consistency only. Native verification remains authoritative.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

CATALOG = "workproducts/SWE.3/operation_interfaces.json"


def require(condition, label):
    if not condition:
        raise ValueError(label)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON field")
        result[key] = value
    return result


def read_json(path, expected=None):
    raw = Path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None:
        require(expected == digest, "file SHA-256 mismatch for " + Path(path).name)
    doc = json.loads(raw, object_pairs_hook=unique_pairs)
    require(isinstance(doc, dict), "expected a JSON object")
    return doc, digest


def label(value):
    require(isinstance(value, str) and value.strip(), "empty or invalid label")
    return value


def trial_summary(p):
    rows = p["trials"]
    require(isinstance(rows, list) and rows, "missing trial records")
    targets = defaultdict(list)
    accepted = []
    committed = set()
    active = rows[0]["parent"]
    for index, row in enumerate(rows, 1):
        require(row["attempt"] == index and type(row["accepted"]) is bool,
                "incomplete trial sequence or outcome")
        require(row["parent"] == active, "inconsistent trial parent")
        targets[label(row["finding"])].append(index)
        if row["accepted"]:
            active = row["trial"]
            accepted.append(index)
            committed.update(row["closed"])
    require(active == p["accepted_baseline"], "accepted baseline mismatch")
    return {"attempts": len(rows), "assigned_targets": len(targets),
            "attempt_numbers_by_target": dict(targets), "accepted_attempts": accepted,
            "distinct_closure_ids_in_accepted_trials": sorted(committed),
            "terminal_reason": (p.get("stop") or {}).get("reason_code")}


def inventory(p, handoff, catalog):
    require(handoff["work_order"] == p["work_order"] and
            handoff["baseline"] == p["accepted_baseline"], "wrong order or baseline")
    require(handoff["receipt_sha256"] == p["native_handoff_receipt"],
            "handoff receipt mismatch")
    require(handoff["phase"] == "SWE.3", "wrong phase")
    rows, holds = handoff["open_findings"], handoff["holds"]
    require(isinstance(rows, list) and isinstance(holds, list), "missing row inventory")
    require(len(rows) == p["open_findings"] and len(holds) == p["mandatory_holds"],
            "inventory counts differ from summary")
    held = {label(k) for k in holds}
    require(len(held) == len(holds), "duplicate hold ID")
    groups, ids = defaultdict(list), set()
    for row in rows:
        key = label(row["finding_id"])
        group, scope, check = [label(row[k]) for k in ("group", "scope_id", "check")]
        require(key == "/".join([group, scope, check]) and key not in ids,
                "duplicate or inconsistent finding ID")
        require(row["status"] == "FINDING", "unexpected finding status")
        ids.add(key)
        unit = operation = None
        if group == "items" and catalog is not None:
            item = catalog["items"][scope]
            unit, operation = label(item["unit"]), label(item["operation"])
        elif group in {"units", "methods", "sets"}:
            unit = scope
        signature = (group, check, label(row["classification"]), label(row["work_product"]))
        action = label(row.get("required_action") or row.get("action"))
        groups[signature].append((key, unit, operation, action))
    buckets = []
    for signature, entries in sorted(groups.items()):
        by_unit = defaultdict(list)
        for key, unit, operation, _ in entries:
            if unit is not None:
                by_unit[unit].append((key, operation))
        scopes = [{"unit": unit, "count": len(members),
                   "held": sum(k in held for k, _ in members),
                   "distinct_held_operations": len({op for k, op in members if k in held and op})}
                  for unit, members in sorted(by_unit.items())]
        actions = Counter(action for _, _, _, action in entries)
        buckets.append({"scope": signature[0], "criterion": signature[1],
                        "classification": signature[2], "work_product": signature[3],
                        "count": len(entries), "held": sum(k in held for k, *_ in entries),
                        "distinct_action_texts": len(actions),
                        "largest_exact_action_count": max(actions.values()),
                        "without_unit_mapping": sum(unit is None for _, unit, *_ in entries),
                        "unit_breakdown": scopes})
    buckets.sort(key=lambda r: (-r["held"], -r["count"]))
    return {"open_findings": len(ids), "hold_ids": len(held),
            "held_finding_ids": len(held & ids), "other_hold_ids": sorted(held - ids),
            "finding_ids_outside_holds": len(ids - held),
            "catalog_supplied": catalog is not None,
            "grouping": "Descriptive buckets only. Shared cause and independence remain unverified.",
            "buckets": buckets}


def run(summary, handoff=None, catalog=None, summary_sha256=None):
    require(not catalog or handoff, "catalog requires a handoff")
    doc, sha = read_json(summary, summary_sha256)
    require(doc["schema"] == "forge-c/external-swe3-rework-review-evidence/1",
            "unsupported summary schema")
    p = doc["predecessor"]
    result = {"mode": "OFFLINE_DESCRIPTIVE_ONLY", "summary_sha256": sha,
              "order": p["work_order"], "baseline": p["accepted_baseline"],
              "reported_findings": p["open_findings"], "reported_holds": p["mandatory_holds"],
              "trial_history": trial_summary(p), "inventory": None,
              "inventory_status": "NO_HANDOFF_ROWS"}
    if handoff:
        h, handoff_sha = read_json(handoff, label(p["files"]["offline_review.json"]))
        result["handoff_sha256"] = handoff_sha
        data = None
        if catalog:
            data, cat_sha = read_json(catalog, label(h["files"][CATALOG]))
            result["catalog_sha256"] = cat_sha
        result["inventory"] = inventory(p, h, data)
        result["inventory_status"] = "HANDOFF_MATCHED"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", required=True, help="Pinned ASTRA evidence-summary.json")
    parser.add_argument("--summary-sha256", help="Expected digest of the summary")
    parser.add_argument("--handoff", help="Original sealed offline_review.json")
    parser.add_argument("--catalog", help="Frozen operation_interfaces.json from that handoff")
    try:
        result = run(**vars(parser.parse_args()))
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        print("Profile refused. Check the original files and schema. " + str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
