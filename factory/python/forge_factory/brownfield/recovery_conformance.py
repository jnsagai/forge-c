"""Document-backed verification cases allocated during vendor-recovery SWE.2."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..common import canonical_json, pretty_json, sha256_bytes, sha256_file
from ..governance import vendor_recovery as VR
from . import DELIVERY_DIR, code_mode, manifest_of
from . import scope as C

PLAN = "workproducts/SWE.2/vendor_conformance_cases.json"
SCHEMA = "forge-c/vendor-conformance-cases/1"
ATTRS = "workproducts/SWE.1/requirement_attributes.json"
REQUIREMENTS = "workproducts/SWE.1/software_requirements.md"
ARCHITECTURE = "workproducts/SWE.2/software_architecture.md"
IDENT = re.compile(r"[A-Za-z_]\w*")
DIRECT_WRITE = re.compile(r"\s*WRITE_REG\s*\(\s*\w+\s*->\s*\w+\s*,[\w\s()&|~^<>]+\);\s*")
TIM_COUNTER_RM = "a80a15ddb276841ee3818c8c31d5f3accde4fd7086b53aa6840005e6f55f5a57"
TIM_DATASHEET = "a22465623d28d7a9d8bbfacff436fb2be5995c7393a57a61273c65573bb375b4"
REPORT = f"{DELIVERY_DIR}/vendor_conformance.json"
DEFECT_FIELD = "vendor_recovery_case"


class Unverified(ValueError):
    """An evidence gap or a case beyond the qualified observer."""


def cases(ws: Path, manifest: dict) -> list[dict]:
    """Check the SWE.2 case against the exact requirement, operation, and quoted sealed document."""
    plan = json.loads((ws / PLAN).read_text())
    if plan.get("schema") != SCHEMA or not isinstance(plan.get("cases"), list) or not plan["cases"]:
        raise Unverified("VENDOR_CONFORMANCE_CASES_MISSING")
    requirements = {r["id"]: r for r in json.loads((ws / ATTRS).read_text())["requirements"]}
    entries = VR.load(ws, manifest)
    documents = {(e["input_id"], e["locator"]): e for e in entries if e["kind"] != "vendor_code"}
    operations = {e["operation"]: e for e in entries if e["kind"] == "vendor_code"}
    out, seen = [], set()
    for entry in plan["cases"]:
        ident = entry["id"]
        if ident in seen or ident.startswith("ORACLE_") or not IDENT.fullmatch(ident):
            raise Unverified(f"VENDOR_CONFORMANCE_CASE_ID:{ident}")
        seen.add(ident)
        requirement, operation = entry["requirement"], entry["operation"]
        req, code = requirements.get(requirement), operations.get(operation)
        origin = entry["source"]
        key = (origin["input_id"], origin["locator"])
        source = documents.get(key)
        quote = " ".join(origin["quote"].split())
        if (not req or not code or operation not in req["operations"] or not source
                or not any((link["input_id"], link["locator"]) == key for link in req["links"])
                or len(quote) < 20 or quote not in " ".join(source["text"].split())):
            raise Unverified(f"VENDOR_CONFORMANCE_CASE_UNBOUND:{ident}")
        args, reg, expected, mask = (entry[k] for k in ("args", "register", "expected", "mask"))
        if (not isinstance(args, list) or len(args) != 2 or not all(isinstance(a, str) for a in args)
                or not IDENT.fullmatch(args[0]) or not re.fullmatch(r"(?:0x[0-9a-fA-F]{1,8}|\d{1,10})U?", args[1])
                or not IDENT.fullmatch(reg) or type(expected) is not int or type(mask) is not int
                or not 0 < mask <= 0xFFFFFFFF or expected < 0 or expected & ~mask
                or not entry.get("configuration", "").strip()):
            raise Unverified(f"VENDOR_CONFORMANCE_CASE_UNSUPPORTED:{ident}")
        out.append({**entry, "source": {**origin, "path": source["path"], "sha256": source["sha256"],
                                        "revision": source["revision"]},
                    "delivery": {k: code[k] for k in ("path", "locator", "sha256", "revision")}})
    return out


def qualified(case: dict, manifest: dict) -> bool:
    """The first independent oracle covers the manual's 32-bit TIM2 counter case."""
    source = case["source"]
    arg = case["args"][1].rstrip("U")
    value = int(arg, 16 if arg.startswith("0x") else 10)
    return (source["sha256"] == TIM_COUNTER_RM and source["locator"] == "54.5.12"
            and any(i["role"] == "datasheet" and i["sha256"] == TIM_DATASHEET for i in manifest["inputs"])
            and "STM32N657" in manifest["target"]["part_number"]
            and case["operation"] == "LL_TIM_SetCounter" and case["register"] == "TIM_CNT"
            and case["args"][0] == "TIM2" and case["configuration"] == "TIM2 UIFREMAP=0 DITHEN=0"
            and case["mask"] == 0xFFFFFFFF and case["expected"] == value <= 0xFFFFFFFF)


def observe(selected: list[dict], files: dict[str, bytes], prefix: str) -> list[dict]:
    """Run the same bounded CMSIS observation over either the original or the local copy."""
    texts = {p: data.decode("utf-8", errors="replace") for p, data in files.items()}
    macros = C.constant_macros(list(texts.values()))
    out = []
    for case in selected:
        path, operation = case["delivery"]["path"], case["operation"]
        definitions = [d for d in C.index(texts[path], path) if d.name == operation and d.kind != "macro"]
        result = {"case": case["id"], "case_sha256": sha256_bytes(canonical_json(case)),
                  "requirement": case["requirement"], "operation": operation,
                  "source_sha256": sha256_bytes(files[path]), "status": "UNVERIFIED"}
        if len(definitions) == 1 and len(definitions[0].params) == len(case["args"]) \
                and DIRECT_WRITE.fullmatch(definitions[0].body):
            writes = C.register_effects(definitions[0], macros, "cmsis", case["args"], prefix=prefix)
            if (len(writes) == 1 and writes[0].op == "write" and not writes[0].via
                    and writes[0].register == case["register"] and writes[0].mask is not None):
                value = writes[0].mask & case["mask"]
                result.update(observed=value, expected=case["expected"],
                              status="MATCH" if value == case["expected"] else "DIVERGENCE")
        out.append(result)
    return out


def check_plan(ws: Path) -> list[str]:
    """The SWE.2 freeze rejects structurally invalid or unbound cases."""
    try:
        manifest = manifest_of(ws)
        checked = cases(ws, manifest)
        if not all(qualified(case, manifest) for case in checked):
            return ["VENDOR_CONFORMANCE_CASE_UNQUALIFIED"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return [f"VENDOR_CONFORMANCE_CASES_INVALID:{exc}"]
    return []


def baseline_cases(ws: Path, manifest: dict) -> list[dict]:
    from ..inspection.engine import Store

    store = Store(ws)
    for phase, path in (("SWE.1", ATTRS), ("SWE.1", REQUIREMENTS), ("SWE.2", PLAN), ("SWE.2", ARCHITECTURE)):
        baseline = store.latest_baseline(phase)
        if (store.gate(phase).get("decision") != "PASS" or not baseline
                or baseline["files"].get(path) != sha256_bytes((ws / path).read_bytes())):
            raise Unverified(f"VENDOR_CONFORMANCE_BASELINE_UNBOUND:{phase}:{path}")
    for path in (REQUIREMENTS, ARCHITECTURE):
        if re.search(r"\b(?:DOCUMENT_CONFLICT|SOURCE_UNCERTAIN)\b", (ws / path).read_text()):
            raise Unverified(f"VENDOR_CONFORMANCE_ENGINEERING_DECISION_PENDING:{path}")
    selected = cases(ws, manifest)
    if not all(qualified(case, manifest) for case in selected):
        raise Unverified("VENDOR_CONFORMANCE_CASE_UNQUALIFIED")
    # Vary the scalar argument independently to catch a one-case patch or a change that loses lower bits.
    first = selected[0]
    for value in (0, 1, 0x55555555, 0xAAAAAAAA, 0xFFFFFFFF):
        selected.append({**first, "id": f"ORACLE_TIM_COUNTER_{value:08X}", "args": ["TIM2", f"0x{value:08x}U"],
                         "expected": value})
    return selected


def _files(ws: Path, manifest: dict) -> tuple[dict[str, bytes], dict[str, bytes]]:
    from .delivery import stored

    originals = stored(manifest["work_order"])
    fingerprints = {d["path"]: d["sha256"] for d in manifest["delivered"]}
    if {p: sha256_bytes(content) for p, content in originals.items()} != fingerprints:
        raise Unverified("VENDOR_CONFORMANCE_ORIGINAL_CHANGED")
    current = {}
    for rel in originals:
        p = ws / rel
        if p.is_symlink() or not p.resolve().is_relative_to(ws.resolve()):
            raise Unverified(f"VENDOR_CONFORMANCE_PATH_UNSAFE:{rel}")
        current[rel] = p.read_bytes()
    return originals, current


def _file_one_defect(ws: Path, case: dict, observation: dict) -> str:
    from ..inspection import defects
    from ..inspection.swtrace import swr_texts

    delivery = case["delivery"]
    line = delivery["locator"].split(":L", 1)[1].split("-", 1)[0]
    proof = {"case_sha256": observation["case_sha256"], "path": delivery["path"],
             "operation": case["operation"], "original_sha256": delivery["sha256"],
             "expected": observation["expected"], "observed": observation["observed"],
             "source": case["source"], "configuration": case["configuration"]}
    previous = [d for d in defects.all_defects(ws) if d.get(DEFECT_FIELD) == proof]
    if previous:
        return previous[0]["id"]
    requirement = case["requirement"]
    entry = defects.report(ws, detected_phase="SWE.3", reported_by="vendor-conformance", kind="CODE",
                           summary=f"{case['operation']} writes {proof['observed']:#x}; "
                                   f"documented case requires {proof['expected']:#x}",
                           requirement_ids=[requirement], test_files=[],
                           evidence_refs=[f"{delivery['path']}:{line}",
                                          f"{case['source']['path']}#{case['source']['locator']}"],
                           requirement_quote=swr_texts(ws)[requirement][:250], recovery_case=proof)
    if entry.get(DEFECT_FIELD) != proof:
        raise Unverified(f"VENDOR_CONFORMANCE_DEFECT_UNBOUND:{entry['id']}")
    return entry["id"]


def verify(ws: Path, delivery_status: str, *, file_defect: bool = False) -> dict:
    """Retest sealed original and candidate against the same qualified cases and build dependencies."""
    from .delivery import build_check
    from ..layer import register_prefix
    from ..inspection.defects import DefectError

    ws = Path(ws)
    manifest = manifest_of(ws)
    report = {"schema": "forge-c/vendor-conformance-proof/1", "status": "BLOCKED",
              "scope": "LL_TIM_SetCounter: TIM2, UIFREMAP=0, DITHEN=0, direct register write"}
    try:
        selected = baseline_cases(ws, manifest)
        originals, current = _files(ws, manifest)
        prefix = register_prefix(ws)
        before, after = observe(selected, originals, prefix), observe(selected, current, prefix)
        report.update(original=before, corrected=after, case_plan_sha256=sha256_file(ws / PLAN))
        divergences = [i for i, row in enumerate(before) if row["status"] == "DIVERGENCE"]
        if any(row["status"] == "UNVERIFIED" for row in before + after):
            raise Unverified("VENDOR_CONFORMANCE_OBSERVATION_INCONCLUSIVE")
        if divergences:
            i = divergences[0]
            if file_defect:
                report["defect"] = _file_one_defect(ws, selected[i], before[i])
            else:
                from ..inspection import defects

                matched = [d for d in defects.all_defects(ws) if
                           (d.get(DEFECT_FIELD) or {}).get("case_sha256") == before[i]["case_sha256"]]
                if len(matched) != 1:
                    raise Unverified("VENDOR_CONFORMANCE_DEFECT_UNBOUND")
                report["defect"] = matched[0]["id"]
        if delivery_status == "MISMATCH" or any(row["status"] != "MATCH" for row in after):
            raise Unverified("VENDOR_CONFORMANCE_CORRECTION_UNVERIFIED")
        if divergences:
            if code_mode(manifest) != "FIX_ALLOWED" or delivery_status != "CHANGED_BY_FIX":
                raise Unverified("VENDOR_CONFORMANCE_REPAIR_UNAUTHORIZED")
            build = manifest["delivery"]["build"]
            rec = build_check(current, build["style"], build.get("defines") or [], bool(build.get("secure")))
            report["build_regression"] = {k: rec.get(k) for k in ("status", "exit_code", "log_sha256")}
            if rec["status"] != "PASS":
                raise Unverified("VENDOR_CONFORMANCE_REGRESSION_FAILED")
        report["status"] = "PASS"
        report["fingerprints"] = {p: sha256_bytes(data) for p, data in current.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, DefectError) as exc:
        report["issue"] = str(exc)[:220]
    p = ws / REPORT
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(pretty_json(report))
    return report


def repair_receipt(ws: Path, defect: dict) -> str | None:
    """Accept a receipt only when it matches the inspected delivery and frozen case plan."""
    try:
        p = ws / REPORT
        data = p.read_bytes()
        report = json.loads(data)
        case = defect[DEFECT_FIELD]
        if (report["status"] != "PASS" or report["defect"] != defect["id"]
                or report["case_plan_sha256"] != sha256_file(ws / PLAN)
                or report["build_regression"]["status"] != "PASS"
                or not any(r["case_sha256"] == case["case_sha256"]
                           and r["source_sha256"] == case["original_sha256"] and r["status"] == "DIVERGENCE"
                           for r in report["original"])
                or not all(r["status"] == "MATCH" for r in report["corrected"])):
            return None
        _, current = _files(ws, manifest_of(ws))
        if report["fingerprints"] == {name: sha256_bytes(content) for name, content in current.items()}:
            return sha256_bytes(data)
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return None
