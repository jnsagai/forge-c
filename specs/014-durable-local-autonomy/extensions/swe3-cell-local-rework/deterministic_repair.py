"""CPU-only Stage 2 reference. Produces a provisional patch or a routing decision.

Inputs are normalized, independently pinned snapshots. No file writes, model calls,
native approvals, or dynamic code loading. Digests bind bytes, not authorization.
"""
import argparse
import copy
import hashlib
import json
import re
from pathlib import Path

import cell_scope


class Refuse(ValueError):
    """Evidence or scope conflict. A model must not override this result."""


def require(ok, reason):
    if not ok:
        raise Refuse(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def fingerprint(obj):
    return sha(canonical(obj))


def load_bytes(raw):
    def pairs(fields):
        obj = {}
        for key, value in fields:
            require(key not in obj, "DUPLICATE_JSON_FIELD")
            obj[key] = value
        return obj

    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def source_for(case, item):
    binding = item["source"]
    keys = ("operation", "variant", "path")
    require(all(text(binding[k]) for k in keys) and binding["operation"] == item["operation"],
            "SOURCE_BINDING_INVALID")
    require(isinstance(case["catalog"], list), "CATALOG_INVALID")
    rows = [r for r in case["catalog"] if all(r[k] == binding[k] for k in keys)]
    require(len(rows) == 1, "SOURCE_MISSING_OR_AMBIGUOUS")
    row = rows[0]
    content = row["file_utf8"]
    require(text(content) and sha(content.encode("utf-8")) == binding["file_sha256"],
            "SOURCE_BYTES_CHANGED")
    return row, binding


def repeated_word(case, item, old):
    m = re.fullmatch(r"([a-z]+) \1", old)
    require(m is not None, "NOT_AN_EXACT_REPETITION")
    matches = re.findall(r"\b([a-z]+)(?:[ \t]+\1)+\b", item["oracle"])
    require(matches == [m[1]] and f"{old} {m[1]}" not in item["oracle"],
            "MULTIPLE_OR_LONG_REPETITIONS")
    require(re.search(r"(?<!\w)" + re.escape(old) + r"(?!\w)", item["oracle"]),
            "WORD_BOUNDARY_REQUIRED")
    return m[1]


def locator(case, item, old):
    row, binding = source_for(case, item)
    prefix = binding["path"] + "#" + item["operation"] + ":L"
    pattern = re.escape(prefix) + r"([1-9][0-9]*)-L([1-9][0-9]*)"
    m = re.fullmatch(pattern, row["locator"])
    require(m and re.fullmatch(pattern, old), "LOCATOR_SCOPE_MISMATCH")
    require(1 <= int(m[1]) <= int(m[2]) <= len(row["file_utf8"].splitlines()),
            "INVALID_SOURCE_RANGE")
    require(item["authority"].count(prefix) == 1, "MULTIPLE_LOCATORS")
    require(re.search(r"(?<![\w/.-])" + re.escape(old) + r"(?![\w-])", item["authority"]),
            "PARTIAL_LOCATOR")
    return row["locator"]


def file_digest(case, item, old):
    _, binding = source_for(case, item)
    tag = "delivered file SHA-256 "
    require(digest(old) and item["authority"].count(tag) == 1 and
            re.search(re.escape(tag + old) + r"(?![A-Za-z0-9_])", item["authority"]),
            "EXPLICIT_FILE_DIGEST_REQUIRED")
    return binding["file_sha256"]


# Only reviewed operators may write. The registry cannot supply executable expressions.
SOURCE_CHECKS = ["assigned_exact_span", "unique_bound_source", "verified_file_bytes"]
OPERATORS = {
    "delete_repeated_word": (
        repeated_word, "IQ-11", "PRESENTATION", "DUPLICATE_ORACLE_WORD", "oracle",
        ["assigned_exact_span", "single_repetition"]),
    "restore_source_locator": (
        locator, "IQ-12", "TECHNICAL", "STALE_SOURCE_LOCATOR", "authority", SOURCE_CHECKS),
    "restore_file_digest": (
        file_digest, "IQ-12", "TECHNICAL", "WRONG_FULL_FILE_DIGEST", "authority",
        SOURCE_CHECKS + ["full_file_label"]),
}


def registry_rules(reg):
    require(reg["schema"] == "forge-c/repair-registry-example/1"
            and type(reg["revision"]) is int and reg["revision"] > 0
            and isinstance(reg["rules"], list), "REGISTRY_INVALID")
    ids = set()
    require(set(reg) == {"schema", "revision", "rules"}, "UNKNOWN_REGISTRY_KEY")
    for r in reg["rules"]:
        require(set(r) == {"id", "version", "state", "match", "operator", "requires",
                           "writes", "protect", "postchecks", "qualification"},
                "UNKNOWN_RULE_KEY")
        require(text(r["id"]) and r["id"] not in ids, "RULE_ID_CONFLICT")
        ids.add(r["id"])
        require(type(r["version"]) is int and r["version"] > 0 and
                r["state"] in ("OFFLINE_ONLY", "DISABLED") and r["operator"] in OPERATORS,
                "RULE_STATE_OR_OPERATOR_INVALID")
        _, check, classification, cause, field, requirements = OPERATORS[r["operator"]]
        match = dict(group="items", work_product="USPEC", check=check,
                     classification=classification, cause=cause, field=field)
        require(r["match"] == match and r["requires"] == requirements and
                r["writes"] == [field] and r["protect"] == "ALL_OTHER_FIELDS" and
                r["postchecks"] == ["exact_delta", "no_second_edit", "native_review_required"],
                "RULE_CONTRACT_MISMATCH")
        require(r["qualification"] == dict(capa=None, cre=None, approval=None,
                                           rollback="DISABLE_RULE"), "OFFLINE_ONLY")
    return reg["rules"]


def result(route, reason, **data):
    body = dict(schema="forge-c/repair-proposal-example/1", route=route, reason=reason,
                approval_credit=False, model_calls=0, **data)
    return dict(body, receipt_sha256=fingerprint(body))


def evaluate(case, reg, context):
    rules = registry_rules(reg)
    require(case["schema"] == "forge-c/repair-case-example/1", "CASE_SCHEMA")
    require(all(text(case[k]) for k in ("order", "request", "policy", "profile")),
            "CONTEXT_INCOMPLETE")
    require(digest(case["parent"]) and digest(case["inspection"]), "UNBOUND_BASELINE")
    require(type(case["attempt"]) is int and case["attempt"] >= 1, "INVALID_ATTEMPT")
    require(case["active"] is True and case["budget_remaining"] is True, "NATIVE_STOP")
    require(isinstance(case["previous_patches"], list) and
            all(digest(x) for x in case["previous_patches"]), "INVALID_HISTORY")
    finding = case["finding"]
    keys = ("group", "work_product", "check", "classification", "cause", "field")
    require(all(text(finding[k]) for k in (*keys, "scope_id", "finding_id")), "FINDING_INCOMPLETE")
    target = finding["scope_id"]
    require(finding["status"] == "FINDING" and
            finding["finding_id"] == "/".join([finding["group"], target, finding["check"]]),
            "FINDING_ID_MISMATCH")
    context.update(order=case["order"], request=case["request"], parent=case["parent"],
                   inspection=case["inspection"], attempt=case["attempt"],
                   finding_id=finding["finding_id"], obligation_sha256=fingerprint(finding))
    scope = case.get("cell")
    destination, reason = cell_scope.route_cell(scope, case["parent"], target)
    if isinstance(scope, dict):
        context.update(cell_owner=scope.get("owner"), cell_scope_sha256=fingerprint(scope))
    if destination != "LOCAL":
        return result(destination, reason, **context)
    if finding["classification"] == "SAFETY" or finding["cause"] == "AMBIGUOUS":
        return result("HOLD", "INDEPENDENT_REVIEW_REQUIRED", **context)
    matches = [r for r in rules if r["state"] == "OFFLINE_ONLY" and
               all(finding[k] == v for k, v in r["match"].items())]
    require(len(matches) <= 1, "MULTIPLE_RULES")
    if not matches:
        return result("FALLBACK", "NO_APPLICABLE_RULE", **context)
    rule = matches[0]
    context.update(rule_id=rule["id"], rule_version=rule["version"],
                   rule_sha256=fingerprint(rule))
    field = finding["field"]
    require(case["allowed"] == {"target": target, "fields": [field]}, "FIELD_NOT_AUTHORIZED")
    items = case["items"]
    item = items[target]
    require(isinstance(items, dict) and text(item["operation"]) and text(item["unit"]),
            "ITEM_UNBOUND")
    before = item[field]
    old = finding["quote"]
    require(text(old) and text(before) and before.count(old) == 1, "SPAN_MISSING_OR_AMBIGUOUS")
    operator = OPERATORS[rule["operator"]][0]
    replacement = operator(case, item, old)
    require(replacement != old, "NO_CHANGE")
    after = before.replace(old, replacement, 1)
    require(text(after), "EMPTY_RESULT")
    if old in after:
        # A longer range may legitimately share the original locator prefix.
        try:
            again = operator(case, {**item, field: after}, old)
        except Refuse:
            pass
        else:
            require(again == old, "NON_IDEMPOTENT")
    candidate = copy.deepcopy(items)
    candidate[target][field] = after
    protected = copy.deepcopy(candidate)
    protected[target][field] = before
    require(canonical(protected) == canonical(items), "PROTECTED_DELTA")
    patch = dict(target=target, field=field, expected_before_sha256=fingerprint(before), value=after)
    patch_key = fingerprint([case["order"], case["parent"], patch])
    require(patch_key not in case["previous_patches"], "PREVIOUSLY_TRIED_PATCH")
    return result("PROPOSED", "NATIVE_VERIFICATION_REQUIRED", **context,
                  patch=patch, patch_key=patch_key, candidate_items_sha256=fingerprint(candidate))


def execute(case_bytes, registry_bytes, *, case_sha256, registry_sha256):
    """Caller supplies trusted pins for this offline invocation. No native writes."""
    context = {"case_sha256": sha(case_bytes), "registry_sha256": sha(registry_bytes),
               "executor_sha256": sha(Path(__file__).read_bytes()),
               "router_sha256": sha(Path(cell_scope.__file__).read_bytes())}
    try:
        require(context["registry_sha256"] == registry_sha256, "REGISTRY_PIN_MISMATCH")
        require(context["case_sha256"] == case_sha256, "CASE_PIN_MISMATCH")
        return evaluate(load_bytes(case_bytes), load_bytes(registry_bytes), context)
    except Refuse as err:
        return result("HOLD", str(err), **context)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError):
        return result("HOLD", "MALFORMED_INPUT", **context)


def replay(receipt, case_bytes, registry_bytes, **pins):
    """Compare the complete recomputed output, including the proposed field value."""
    computed = execute(case_bytes, registry_bytes, **pins)
    return canonical(receipt) == canonical(computed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--case-sha256", required=True)
    parser.add_argument("--registry-sha256", required=True)
    args = parser.parse_args()
    response = execute(args.case.read_bytes(), args.registry.read_bytes(),
                       case_sha256=args.case_sha256, registry_sha256=args.registry_sha256)
    print(json.dumps(response, sort_keys=True, indent=2))
    return {"PROPOSED": 0, "FALLBACK": 1, "HOLD": 2, "RETURN_TO_OWNER": 3,
            "COORDINATE": 4, "CROSS_DOMAIN": 5}[response["route"]]


if __name__ == "__main__":
    raise SystemExit(main())
