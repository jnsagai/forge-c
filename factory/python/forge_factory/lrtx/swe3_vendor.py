"""Use qualified hardware expectations to distinguish a vendor code defect from a documentation issue."""

from ..brownfield import delivery
from ..brownfield import recovery_conformance as conformance
from ..brownfield import verify as delivered
from ..common import sha256_bytes
from ..layer import register_prefix
from . import swe3_module, swe3_tasks as tasks
from .swe3_sources import operation_sources

REPORT = "workproducts/SWE.3/verification/hardware-conformance.json"


def probe_cases(bundle, operation, rule):
    info = operation_sources(bundle, operation)
    source = next((x for x in info["hardware"] if x.get("locator") == rule["source_section"]), None)
    requirement = next(
        (
            r
            for r in info["direct"]
            if source and any(x["input_id"] == source["input_id"] and x["locator"] == source["locator"] for x in r["links"])
        ),
        None,
    )
    quote = rule["required_excerpt"]
    if (
        not requirement
        or not source
        or quote not in source["text"]
        or not all(value in source["text"] for value in rule["required_conditions"])
    ):
        raise ValueError("SWE3_CONFORMANCE_AUTHORITY_UNAVAILABLE:" + operation)
    code = info["code"]
    cases = []
    for val in rule["values"]:
        row = {
            "id": f"{rule['case_prefix']}_{val:08X}",
            "requirement": requirement["id"],
            "operation": operation,
            "source": {**{k: source[k] for k in ("path", "locator", "sha256", "input_id", "revision")}, "quote": quote},
            "delivery": {k: code[k] for k in ("path", "locator", "sha256", "revision")},
            "register": rule["register"],
            "configuration": rule["configuration"],
            "mask": rule["mask"],
            "args": [rule["instance"], f"0x{val:08X}U"],
            "expected": val,
        }
        if not conformance.qualified(row, bundle["manifest"]):
            raise ValueError("SWE3_CONFORMANCE_CASE_UNQUALIFIED:" + operation)
        cases.append(row)
    return cases


def original_files(bundle):
    root = bundle["source"].parent / "delivered/files"
    files = {r["path"]: (root / r["path"]).read_bytes() for r in bundle["delivery"]["files"]}
    if any(sha256_bytes(files[r["path"]]) != r["sha256"] for r in bundle["delivery"]["files"]):
        raise ValueError("SWE3_VENDOR_ORIGINAL_CHANGED")
    return files


def check(ws, order, bundle):
    before = original_files(bundle)
    current = {rel: (ws / rel).read_bytes() for rel in before}
    changed = [rel for rel in before if before[rel] != current[rel]]
    applied = {r["operation"] for u in order["units"] for r in u["operations"]}
    probes = swe3_module.rules(bundle).get("conformance", {})
    cases = [case for operation, rule in probes.items() if operation in applied for case in probe_cases(bundle, operation, rule)]
    if not cases:
        if changed:
            raise ValueError("SWE3_LOCAL_CHANGE_WITHOUT_QUALIFIED_CASE")
        return {"applicable": False, "reason": "No qualified hardware observation case covers the selected operations."}
    old = conformance.observe(cases, before, register_prefix(ws))
    new = conformance.observe(cases, current, register_prefix(ws))
    if any(r["status"] == "UNVERIFIED" for r in old + new):
        raise ValueError("SWE3_REGISTER_OBSERVATION_UNVERIFIED")
    defects = [(case, result) for case, result in zip(cases, old, strict=True) if result["status"] == "DIVERGENCE"]
    report = {
        "applicable": True,
        "cases": cases,
        "original": old,
        "current": new,
        "source_receipt": order["input_receipt"],
        "open_divergence": any(r["status"] != "MATCH" for r in new),
    }
    if changed:
        defect_paths = {case["delivery"]["path"] for case, _ in defects}
        if (
            not defects
            or len(changed) != 1
            or changed[0] not in defect_paths
            or report["open_divergence"]
            or delivered.verify(ws, "swe3_scoped_correction")["status"] != "CHANGED_BY_FIX"
        ):
            raise ValueError("SWE3_LOCAL_CHANGE_REQUIRES_VERIFIED_VENDOR_DEFECT")
        mode = bundle["manifest"]["delivery"]["build"]
        build = delivery.build_check(current, mode["style"], mode["defines"], bool(mode.get("secure")))
        if build["status"] != "PASS":
            raise ValueError("SWE3_VENDOR_CORRECTION_BUILD_FAILED")
        report["regression"] = {k: build.get(k) for k in ("status", "exit_code", "log_sha256")}
    return report


def repair(ws, root, order, bundle, runner, operation, checklist):
    from ..inspection import defects

    rule = swe3_module.rules(bundle).get("conformance", {}).get(operation)
    if not rule or bundle["manifest"].get("code_mode") != "FIX_ALLOWED":
        raise ValueError("SWE3_NEEDS_QUALIFIED_DOCUMENT_DERIVED_CODE_CASE:" + operation)
    before = original_files(bundle)
    cases = probe_cases(bundle, operation, rule)
    results = conformance.observe(cases, before, register_prefix(ws))
    failing = next(((c, r) for c, r in zip(cases, results, strict=True) if r["status"] == "DIVERGENCE"), None)
    if not failing or any(r["status"] == "UNVERIFIED" for r in results):
        raise ValueError("SWE3_NO_PROVEN_VENDOR_DIVERGENCE:" + operation)
    case, result = failing
    ident = conformance._file_one_defect(ws, case, result)
    defects.claim_delivered_fixes(ws)
    target = case["delivery"]["path"]
    original = before[target].decode()
    edges = delivered._function_surroundings(original, operation)
    if not edges:
        raise ValueError("SWE3_SCOPED_FUNCTION_NOT_UNIQUE")

    def candidate(doc):
        return (edges[0] + "\n  " + doc["write_statement"].strip() + "\n" + edges[1]).encode()

    def exact(doc):
        if not conformance.DIRECT_WRITE.fullmatch(doc["write_statement"]):
            return ["SWE3_ONE_DOCUMENTED_REGISTER_WRITE_REQUIRED"]
        data = {**before, target: candidate(doc)}
        if not all(row["status"] == "MATCH" for row in conformance.observe(cases, data, register_prefix(ws))):
            return ["SWE3_SCOPED_WRITE_FAILED_THE_QUALIFIED_REFERENCE_CASES"]
        return []

    fresh = runner.perform(
        "author",
        "repair-code-" + operation,
        "Implement the one verified register write correction. Return only the C register write statement for the "
        "named function. Use its original arguments, types and addressed field exactly as documented.",
        [
            tasks.source("finding-and-case", case),
            tasks.source("failed-observation", result),
            tasks.source("original-definition", bundle["catalog"][operation]["text"]),
        ],
        tasks.obj(write_statement=tasks.TEXT),
        exact,
        repair=checklist,
    )
    (ws / target).write_bytes(candidate(fresh["answer"]))
    report = check(ws, order, bundle)
    tasks.save(ws / REPORT, {**report, "defect": ident, "author_receipt": fresh["receipt_sha256"]})
