"""Reconcile immutable delivery, measure the target build and freeze the artifacts before independent inspection."""

import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from ..brownfield import delivery
from ..common import REPO_ROOT, load_yaml, sha256_file
from ..inspection import guideline, swtrace
from . import swe3_workproducts as products
from . import tools
from .swe2_acceptance import identity, read
from .swe3_tasks import save

UNIT_SPEC_BASELINES = "workproducts/SWE.3/verification/unit-specification-baselines.json"
VENDOR_CHECKS = "workproducts/SWE.3/verification/vendor-checks.json"


def prior_naming_dispositions(bundle, signals, operations, source_hashes, *, repo=REPO_ROOT):
    """Find previous human decisions for the same unmodified vendor operation and signal."""
    from ..assurance.policy import _authorized

    if not signals:
        return []
    policy_path = repo / "config/factory/verification-dispositions.yaml"
    if not policy_path.is_file():
        return []
    original = {row["path"]: row for row in bundle["delivery"]["files"] if row["role"] == "delivered_code"}
    candidates = {}
    for row in signals:
        name, _, _ = row["detail"].partition(":")
        path = row["file"]
        saved = original.get(path)
        if name in operations and saved and source_hashes.get(path) == saved["sha256"]:
            candidates[f"GUIDELINE:{row['rule']}:{path}:{row['line']}"] = (row, name, saved)
    matches = {}
    for approval in load_yaml(policy_path).get("dispositions", []):
        rule = approval.get("delivered_finding_regex")
        if approval.get("disposition") != "ACCEPTED_VENDOR_NAMING_STYLE" or not rule or not _authorized(approval):
            continue
        applicable = {key: evidence for key, evidence in candidates.items() if re.search(rule, key)}
        if not applicable:
            continue
        for example in approval.get("examples", []):
            example_dir = repo / "examples" / example
            manifest = example_dir / "workorder.json"
            reference = read(manifest).get("delivery", {}) if manifest.is_file() else {}
            if reference.get("code_mode") != "FROZEN":
                continue
            names = set(reference["scope"]["functions"])
            mapping = {row["to"]: row["from"] for row in reference["files"]}
            pending = {key: (row, saved) for key, (row, name, saved) in applicable.items()
                       if key not in matches and name in names and row["file"] in mapping
                       and reference["origin"] == saved["origin"]}
            if not pending:
                continue
            try:
                with TemporaryDirectory(prefix="forge-vendor-disposition-") as temp:
                    source = delivery._unpack(delivery._resolve_source(reference["source"], example_dir), Path(temp))
                    for key, (row, saved) in pending.items():
                        if sha256_file(delivery._pick(source, mapping[row["file"]])) == saved["sha256"]:
                            matches[key] = {
                                "signal": row, "finding_id": key, "reference_example": example,
                                "source_sha256": saved["sha256"], "delivery_origin": saved["origin"],
                                "policy_sha256": sha256_file(policy_path),
                                **{field: approval[field] for field in (
                                    "id", "disposition", "limitation", "approved_by", "approved_at", "reference",
                                )},
                            }
            except (OSError, delivery.DeliveryBlocked):
                continue
    return [matches[key] for key in sorted(matches)]


def measurement(ws, settings):
    """Object and GCC stack-use estimates for this build; no target latency or acceptance limit is inferred."""
    cc = shutil.which("arm-none-eabi-gcc")
    size = shutil.which("arm-none-eabi-size")
    if not cc or not size:
        raise ValueError("SWE3_TARGET_RESOURCE_TOOLS_MISSING")
    includes = [ws / "inputs/vendor/include", ws / "software/hal", ws / "software/ll"]
    flags = ["-mcpu=cortex-m55", "-mthumb", "-std=c11", "-Os", "-ffunction-sections", "-fdata-sections", "-fstack-usage"]
    if settings.get("secure"):
        flags.append("-mcmse")
    flags += ["-D" + s for s in settings["defines"]] + ["-I" + str(p) for p in includes]
    rows = []
    with TemporaryDirectory(prefix="forge-swe3-estimate-") as work:
        for path in sorted((ws / "software").glob("*/*.c")):
            obj = Path(work) / (path.stem + ".o")
            proc = subprocess.run([cc, *flags, "-c", str(path), "-o", str(obj)], capture_output=True, timeout=120)
            if proc.returncode:
                raise ValueError(f"SWE3_RESOURCE_BUILD_FAILED:{path.name}:" + proc.stderr.decode(errors="replace")[-200:])
            columns = subprocess.check_output([size, str(obj)], text=True, timeout=8).splitlines()[-1].split()
            functions = []
            for line in obj.with_suffix(".su").read_text().splitlines():
                parts = line.split("\t")
                if len(parts) == 3:
                    functions.append({"symbol": parts[0].rsplit(":", 1)[-1], "bytes": int(parts[1]), "basis": parts[2]})
            rows.append(
                {
                    "file": str(path.relative_to(ws)),
                    "source_sha256": sha256_file(path),
                    "text": int(columns[0]),
                    "data": int(columns[1]),
                    "bss": int(columns[2]),
                    "stack_usage": functions,
                }
            )
    return {
        "tool": subprocess.check_output([cc, "--version"], text=True).splitlines()[0],
        "build": "Cortex-M55 -Os, per-translation-unit objects before final linking",
        "units": rows,
        "limits": "Per-frame estimates exclude callee stack; header inline functions depend on their callers. "
        "Target execution time and linked-image footprint need integration evidence.",
    }


def unit_resource_measurement(metrics, files, header_operations):
    result = {
        "build": metrics["build"],
        "tool": metrics["tool"],
        "limits": metrics["limits"],
        "translation_units": [
            {key: value for key, value in row.items() if key != "stack_usage"}
            for row in metrics["units"] if row["file"] in files
        ],
        "header_defined_operations": header_operations,
        "header_measurement_scope": "Report executable size and stack in the compiled callers when available. "
        "Header syntax validation alone produces no standalone object, size or frame measurement.",
    }
    if header_operations:
        result["caller_follow_up"] = {
            "phase": "SWE.5",
            "status": "PLANNED",
            "operations": sorted(header_operations),
            "method": "Compile the integrated callers with the agreed target build and collect their object size, "
            "data and stack evidence against any accepted allocations.",
        }
    return result


def register_observation_evidence(native):
    report = native["report"]
    return {
        "artifact": VENDOR_CHECKS,
        "native_verdict": native["verdict"],
        "compiled_probe_status": report["build"],
        "compiled_probes": report["probes"],
        "recorded_observations": native["recorded_findings"],
        "blocking_findings": native["major_findings"],
    }


def unit_specification_baselines(ws, order, catalog):
    from .swe3_disposition import FINAL, recipients

    by_unit = {unit["id"]: {} for unit in order["units"]}
    for spec, row in catalog["items"].items():
        by_unit[row["unit"]][spec] = row
    sets = {}
    for uid, items in by_unit.items():
        document = f"{swtrace.UNITS_DIR}/{uid}.reqif"
        sets[uid] = {
            "document_id": f"{order['work_order']}/{uid}",
            "document_path": document,
            "document_sha256": sha256_file(ws / document),
            "source_specification_revision": identity(items),
            "work_order_created_at": order["created_at"],
            "author_model": order["roles"]["author"],
            "independent_inspector_model": order["roles"]["inspector"],
            "architecture_order": order["upstream_order"],
            "architecture_receipt": order["input_receipt"],
            "status_at_freeze": "CANDIDATE_PENDING_INDEPENDENT_DISPOSITION",
            "handoff_recipients": recipients(order),
            "disposition_and_open_issues": FINAL,
            "handoff_status_at_freeze": "PENDING_GATE_AND_RECEIVER_NOTICES",
        }
    return sets


def construction(ws, root, order, bundle):
    from . import swe3_vendor

    observed = swe3_vendor.check(ws, order, bundle)
    save(ws / swe3_vendor.REPORT, observed)
    published = products.publish(ws, root, order, bundle)
    from .swe4 import plan_cases

    cases = plan_cases(ws, write=False)
    if {c["uspec"] for c in cases} != set(read(ws / "workproducts/SWE.3/operation_interfaces.json")["items"]):
        raise ValueError("SWE3_NATIVE_SWE4_ORACLE_INCOMPLETE")
    return {
        **published,
        "hardware_case_open": bool(observed.get("open_divergence")),
        "hardware_cases": len(observed.get("cases", [])),
        "original_delivery_hashes": {r["path"]: r["sha256"] for r in bundle["delivery"]["files"]},
        "native_test_tasks": len(cases),
        "implementation": "independently reviewed against source in the following stage",
    }


def verification(ws, root, order, bundle):
    from ..brownfield import checks, cmsis, gates

    srcs = {r["path"]: (ws / r["path"]).read_bytes() for r in bundle["delivery"]["files"]}
    settings = bundle["manifest"]["delivery"]["build"]
    build = delivery.build_check(srcs, settings["style"], settings["defines"], bool(settings.get("secure")))
    if build["status"] != "PASS":
        raise ValueError("SWE3_COMPILATION_" + build["status"])
    p = ws / "workproducts/SWE.3"
    catalog = read(p / "operation_interfaces.json")
    for v in catalog["views"].values():
        file = ws / v["path"]
        if sha256_file(file) != v["sha256"] or sha256_file(file.with_suffix(".svg")) != v["svg_sha256"]:
            raise ValueError("SWE3_DIAGRAM_BYTES_CHANGED:" + v["path"])
        verified = tools.call(
            ws, "forge-docs-mcp", "validate_artifact", {"check": "unit_plantuml", "path": v["path"]}, "swe3-inspector", "SWE.3"
        )
        if verified["status"] != "PASS":
            raise ValueError("SWE3_FROZEN_PLANTUML_FAILED:" + v["path"])
    cfg = guideline.load_rules()
    if sha256_file(ws / "inputs/hal_driver_guideline.md") != cfg["guideline"]["sha256"]:
        raise ValueError("SWE3_ST_GUIDELINE_IDENTITY_CHANGED")
    # Use the sealed work-order copy of the exact ST guideline, independent of the installed examples tree.
    cfg["guideline_hash_ok"] = True
    report = guideline.Checker(ws, cfg).run()
    if not report["files_checked"]:
        raise ValueError("SWE3_GUIDELINE_NO_C_INPUTS")
    reviewed = gates.code_checks(ws)
    save(ws / checks.FINDINGS, {"code_checks": reviewed})
    native_checks = {name: checks.item(ws, name) for name in checks.CHECKS}
    rejected = {key: row["major_findings"] for key, row in native_checks.items() if row["verdict"] != "PASS"}
    save(ws / VENDOR_CHECKS, {"recorded": reviewed, "native": native_checks})
    if rejected:
        raise ValueError("SWE3_NATIVE_DELIVERY_GATE:" + str(rejected)[:330])
    metrics = measurement(ws, settings)
    if not cmsis.write_host_device(ws):
        raise ValueError("SWE3_DEFENSIVE_C_HOST_INPUTS_UNAVAILABLE")
    lint = {}
    for path in sorted(srcs):
        if path.startswith("software/") and path.endswith((".c", ".h")):
            result = tools.call(
                ws, "forge-docs-mcp", "validate_artifact", {"check": "defensive_c", "path": path}, "swe3-author", "SWE.3"
            )
            lint[path] = {
                key: result[key] for key in ("status", "summary", "issues", "metrics", "artifact_refs") if key in result
            }
            empty_contract = result["status"] == "UNSUPPORTED" and result.get("issues") == [
                "DEFENSIVE_C_NO_EXPLICIT_OUTPUT_CONTRACT"
            ]
            if result["status"] not in ("PASS", "FAIL") and not empty_contract:
                raise ValueError("SWE3_DEFENSIVE_C_TOOL_INCOMPLETE:" + path + ":" + str(result.get("issues", []))[:180])
    art = p / "verification"
    save(art / "target-compilation.json", build)
    save(art / "st-guideline.json", report)
    save(art / "defensive-c.json", lint)
    save(ws / UNIT_SPEC_BASELINES, unit_specification_baselines(ws, order, catalog))
    by_unit = {}
    all_requirements = set(bundle["requirements"])
    items = catalog["items"]
    traced = {r for item in items.values() for r in item["requirements"]}
    if not order["pilot_operations"] and traced != all_requirements:
        raise ValueError("SWE3_REQUIREMENT_TRACE_GAP:" + ",".join(sorted(all_requirements - traced)))
    for u in order["units"]:
        operations = {o["operation"] for o in u["operations"]}
        files = set()
        ranges = []
        headers = {}
        for op in sorted(operations):
            c = bundle["catalog"][op]
            location = re.search(r":L(\d+)-L(\d+)$", c["locator"])
            if not location:
                raise ValueError("SWE3_OPERATION_LOCATOR_UNSUPPORTED:" + op)
            files.add(c["path"])
            ranges.append((c["path"], int(location[1]), int(location[2])))
            if c["path"].endswith(".h"):
                headers[op] = c["path"]
        applicable = [v for v in report["violations"] if any(v["file"] == f and a <= v["line"] <= b for f, a, b in ranges)]
        source_hashes = {f: sha256_file(ws / f) for f in files}
        prior_naming = prior_naming_dispositions(bundle, applicable, operations, source_hashes)
        by_unit[u["id"]] = {
            "build": build,
            "defensive_c": {f: lint[f] for f in files},
            "coding_rule_signals": applicable,
            "coding_rules_applied": report["rules_applied"],
            "source_files": source_hashes,
            "frame_estimates": [f for t in metrics["units"] for f in t["stack_usage"] if f["symbol"] in operations],
            "resource_measurement": unit_resource_measurement(metrics, files, headers),
            **({"prior_naming_dispositions": prior_naming} if prior_naming else {}),
        }
    caller_follow_up = {
        unit: report["resource_measurement"]["caller_follow_up"] for unit, report in by_unit.items()
        if "caller_follow_up" in report["resource_measurement"]
    }
    save(art / "resource-estimates.json", {**metrics, "caller_follow_up": caller_follow_up})
    prior_naming = {unit: evidence["prior_naming_dispositions"] for unit, evidence in by_unit.items()
                    if "prior_naming_dispositions" in evidence}
    provenance = art / "prior-vendor-naming-dispositions.json"
    if prior_naming:
        save(provenance, prior_naming)
    else:
        provenance.unlink(missing_ok=True)
    summary = {
        "counts": read(root / "stages/construction.json")["evidence"],
        "full_scope": not order["pilot_operations"],
        "linked_requirements": sorted(traced),
        "module_requirements": len(all_requirements),
        "compile": build,
        "delivered_checks": {k: v["verdict"] for k, v in native_checks.items()},
        "recorded_vendor_observations": len(reviewed["findings"]),
        "register_map": reviewed["register_map"],
        "register_map_evidence": register_observation_evidence(native_checks["delivered_register_definitions"]),
        "ST_rule_counts": dict(Counter(v["rule"] for v in report["violations"])),
        "ST_rule_files": report["files_checked"],
        "defensive_C_status": {k: v["status"] for k, v in lint.items()},
        "resource_estimates": [{k: v for k, v in t.items() if k != "stack_usage"} for t in metrics["units"]],
        "measurement_scope": metrics["limits"],
        "findings_policy": "Unresolved technical lint must receive a source-cited independent disposition.",
    }
    return {"summary": summary, "by_unit": by_unit}


def freeze(ws, root, order):
    rels = {str(p.relative_to(ws)) for p in (ws / "workproducts/SWE.3").rglob("*") if p.is_file()}
    rels.update(read(root / "stages/construction.json")["evidence"]["original_delivery_hashes"])
    files = {rel: sha256_file(ws / rel) for rel in sorted(rels)}
    key = identity({"files": files, "source": order["input_receipt"], "criteria": order["criteria_sha256"]})
    path = root / "baselines" / key
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix="freeze-", dir=path.parent) as temp:
            payload = Path(temp) / "payload"
            payload.mkdir()
            for rel, sealed in files.items():
                target = payload / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ws / rel, target)
                if sha256_file(target) != sealed:
                    raise ValueError("SWE3_FREEZE_INPUT_CHANGED:" + rel)
            save(
                payload / "baseline.json",
                {"baseline": key, "files": files, "source": order["input_receipt"], "criteria": order["criteria_sha256"]},
            )
            payload.rename(path)
    for rel, sealed in files.items():
        target = path / rel
        if target.is_symlink() or sha256_file(target) != sealed:
            raise ValueError("SWE3_FROZEN_BYTES_CHANGED:" + rel)
    return key


def execute(stage, ws, root, order, bundle, criteria, runner):
    from . import swe3_review
    from .swe3_phase import publish

    if stage == "construction":
        return construction(ws, root, order, bundle)
    if stage == "verification":
        evidence = verification(ws, root, order, bundle)
        evidence["baseline"] = freeze(ws, root, order)
        return evidence
    tools_receipt = read(root / "stages/verification.json")["evidence"]
    if stage == "handoff":
        from . import swe3_disposition

        # A retry may resume midway through publishing an independently reviewed revision.
        # Its original and selected frozen snapshots are both immutable.
        swe3_disposition.verify_baseline(root / "baselines" / tools_receipt["baseline"], order)
        return swe3_disposition.execute(stage, ws, root, order, bundle, criteria, runner)
    if freeze(ws, root, order) != tools_receipt["baseline"]:
        raise ValueError("SWE3_REVIEW_BASELINE_CHANGED")
    if stage == "independent_review":

        def progress(name, status, done, total, **metadata):
            publish(root, name, status, done, total, **metadata)

        verdicts = swe3_review.review_all(ws, root, order, bundle, criteria, runner, tools_receipt, progress)
        if freeze(ws, root, order) != tools_receipt["baseline"]:
            raise ValueError("SWE3_INSPECTED_BYTES_CHANGED")
        return {"baseline": tools_receipt["baseline"], "verdicts": verdicts}
    from . import swe3_disposition

    return swe3_disposition.execute(stage, ws, root, order, bundle, criteria, runner)
