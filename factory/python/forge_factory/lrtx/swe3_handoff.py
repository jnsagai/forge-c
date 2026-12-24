"""Read-only intake of a sealed aligned SWE.2 baseline for the grouped SWE.3 pilot."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from ..common import REPO_ROOT, load_yaml, sha256_file
from ..inspection import process_acceptance
from . import swe2_acceptance as swe2
from .swe2_aligned import retained_checks

SCOPES = REPO_ROOT / "specs/025-vendor-code-recovery/checklists/SWE.3.yaml"


def review_profile() -> dict:
    """Resolve the two review scopes and bind their versioned checklist inputs."""
    phase = load_yaml(SCOPES)
    units_path = SCOPES.parent / phase["unit_checklist"]
    units = load_yaml(units_path)
    quality_spec = units["uspec_quality"]
    quality_path = REPO_ROOT / quality_spec["source"]
    quality = load_yaml(quality_path)
    base_path = REPO_ROOT / phase["base_checklist"]
    base = load_yaml(base_path)
    ancestor = REPO_ROOT / base["extends"]["path"]
    policy_path = REPO_ROOT / phase["acceptance"]["policy"]
    policy = load_yaml(policy_path)
    scopes = phase["review_scopes"]
    unit_checks = [row for stage in units["stages"] for row in stage["checks"]]
    cross_checks = scopes["whole_detailed_design"]["cross_unit_checks"]
    expected = [check["id"] for check in unit_checks]
    individual = scopes["per_unit"]["unit_checklist_items"]
    whole = scopes["whole_detailed_design"]["unit_checklist_items"]
    assigned = individual + whole + [check["id"] for check in cross_checks]
    phase_checks = {row["id"] for row in load_yaml(ancestor)["checks"] + base["additional_checks"]}
    aspice = {row["id"]: row["checks"] for row in phase["automotive_spice"]["base_practices"]}
    asil_b = units["asil_b_design_practices"]
    if (sha256_file(ancestor) != base["extends"]["sha256"] or phase["phase"] != "SWE.3"
            or units["phase"] != phase["phase"] or units["phase_checklist"] != phase["base_checklist"]
            or phase["phase"] not in policy["native_processes"] or len(assigned) != len(set(assigned))
            or Counter(individual + whole) != Counter(expected)
            or set(aspice) != {f"SWE.3.BP{number}" for number in range(1, 6)}
            or any(not checks or not set(checks) <= set(assigned) for checks in aspice.values())
            or {key for row in unit_checks + cross_checks for key in row["phase_checks"]} != phase_checks):
        raise ValueError("SWE3_REVIEW_PROFILE_INVALID")
    profile_inputs = (SCOPES, units_path, base_path, ancestor, policy_path, quality_path)
    uspec_quality = {level: [{**row, **quality_spec["adaptations"].get(row["id"], {})} for row in quality[level]]
                     for level in ("individual", "set")}
    return {"sha256": swe2.identity([sha256_file(path) for path in profile_inputs]),
            "per_unit": individual, "whole_detailed_design": assigned[len(individual):],
            "settings": policy["defaults"], "progress": phase["progress"],
            "aspice_base_practices": aspice, "asil_b_design_practices": asil_b, "uspec_quality": uspec_quality}


def _inspection_matches(run: Path, baseline: str, summary: dict, reviews: dict, *, read_bytes=None) -> bool:
    """Bind the producer's sealed summary to the archived inspection and its scoped verdicts."""
    if "baseline" in summary:
        return summary["baseline"] == baseline  # Previously supported self-contained summary.
    expected = swe2.identity({**summary, "baseline": baseline, "by_scope": reviews})
    for path in sorted(run.glob("inspection-[0-9]*.json"), reverse=True):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            if swe2.identity(json.loads(swe2.archive_bytes(path, read_bytes=read_bytes))) == expected:
                return True
        except (OSError, ValueError):
            continue  # Another cycle may hold the exact sealed inspection.
    return False


def accepted_architecture(run: Path, *, read_bytes=None) -> dict:
    """Verify the upstream receipt and frozen inspection before exposing architecture evidence."""
    run = Path(run)
    final = run / swe2.FINAL
    if read_bytes is None and not final.is_file():
        raise ValueError("SWE3_NEEDS_SEALED_SWE2_ACCEPTANCE")
    if final.is_symlink():
        raise ValueError("SWE3_SWE2_RECEIPT_CHANGED")
    raw = swe2.archive_bytes(final, read_bytes=read_bytes, optional=True)
    if raw is None:
        raise ValueError("SWE3_NEEDS_SEALED_SWE2_ACCEPTANCE")
    order, receipt = swe2.order(run, read_bytes=read_bytes), json.loads(raw)
    if receipt.get("package_status") != "REVIEW_CANDIDATE" or receipt.get("phase_outcome") not in {
        "PASS", process_acceptance.WITH_FINDINGS,
    }:
        raise ValueError("SWE3_NEEDS_ACCEPTED_SWE2_BASELINE")
    body = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
    policy = order["policy"]
    if (swe2.identity(body) != receipt.get("receipt_sha256") or receipt.get("work_order") != order["work_order"]
            or receipt.get("policy_sha256") != policy["sha256"] or receipt.get("source") != order["source"]
            or receipt.get("settings") != swe2.settings(run, policy, read_bytes=read_bytes)):
        raise ValueError("SWE3_SWE2_RECEIPT_CHANGED")

    inspection = receipt["inspection"]
    baseline = receipt["baseline"]
    checkpoint = json.loads(swe2.archive_bytes(run / "review-checkpoint.json", read_bytes=read_bytes))
    if (baseline != checkpoint["baseline"] or swe2.identity(inspection) != receipt["inspection_sha256"]
            or not _inspection_matches(run, baseline, inspection, checkpoint["reviews"], read_bytes=read_bytes)):
        raise ValueError("SWE3_SWE2_INSPECTION_CHANGED")
    design, _ = swe2.restore_checkpoint(run, order["inputs"], checkpoint["checklist"], policy, read_bytes=read_bytes)
    scopes, reviews = policy["checks"], checkpoint["reviews"]
    if set(scopes) != set(reviews) or any(
        reviews[scope]["verified_baseline"] != baseline
        or Counter(row["id"] for row in reviews[scope]["items"]) != Counter(scopes[scope])
        for scope in scopes
    ):
        raise ValueError("SWE3_SWE2_INSPECTION_INCOMPLETE")

    evidence = {key: inspection[key] for key in ("passed", "total", "findings")}
    evidence.update(holds=receipt["holds"], inspection_sha256=receipt["inspection_sha256"])
    failed = {(scope, check) for scope, review in reviews.items()
              for check in set(scopes[scope]) - retained_checks(review)}
    reported = {(row["scope"], row["id"]) for row in evidence["findings"]}
    carried = {(row["scope"], row["id"]) for row in receipt["open_findings"]}
    required = [run / "baselines" / baseline / name for name in policy["required_artifacts"]]
    absent = any(not path.is_file() for path in required) if read_bytes is None else any(
        read_bytes(path, optional=True) is None for path in required
    )
    if (absent or evidence["total"] != sum(map(len, scopes.values()))
            or evidence["passed"] != evidence["total"] - len(failed) or reported != failed or carried != failed
            or any(check not in policy["deferrable_checks"] for _, check in failed)
            or evidence["holds"]):
        raise ValueError("SWE3_SWE2_MANDATORY_EVIDENCE_INCOMPLETE")
    outcome, _ = process_acceptance.disposition(evidence, receipt["settings"], receipt["stop"])
    if outcome == "ELIGIBLE":
        outcome = process_acceptance.WITH_FINDINGS
    if outcome != receipt["phase_outcome"]:
        raise ValueError("SWE3_SWE2_ACCEPTANCE_MISMATCH")
    return {"work_order": order["work_order"], "baseline": baseline, "outcome": outcome,
            "receipt_sha256": receipt["receipt_sha256"], "inputs": order["inputs"], "source": order["source"],
            "open_findings": receipt["open_findings"], "upstream_assumptions": receipt["upstream_assumptions"],
            "design": design}


def unit_inventory(design: dict, groups: list[dict]) -> list[dict]:
    """Check author-selected operation groups against accepted component ownership."""
    scenarios = {(row["component"], row["operation"]): row["element"] for row in design["scenarios"]}
    if not scenarios or len(scenarios) != len(design["scenarios"]):
        raise ValueError("SWE3_AMBIGUOUS_SWE2_OPERATION_INVENTORY")
    assigned, result, unit_ids = set(), [], set()
    for group in groups:
        unit_id, component, responsibility = (group[key] for key in ("id", "component", "responsibility"))
        if (unit_id in unit_ids or not re.fullmatch(r"SWU-(?:HAL|LL)-[0-9]{2,}", unit_id)
                or not isinstance(component, str) or unit_id.split("-")[1] not in component.split("_")
                or not isinstance(responsibility, str) or not responsibility.strip()
                or not isinstance(group["operations"], list) or not group["operations"]):
            raise ValueError(f"SWE3_INVALID_UNIT:{unit_id}")
        operations = []
        for operation in group["operations"]:
            key = component, operation
            if key not in scenarios or key in assigned:
                raise ValueError(f"SWE3_INVALID_OPERATION_OWNER:{component}:{operation}")
            assigned.add(key)
            operations.append({"operation": operation, "scenario": scenarios[key]})
        unit_ids.add(unit_id)
        result.append({"id": unit_id, "component": component, "responsibility": responsibility,
                       "operations": sorted(operations, key=lambda row: row["operation"])})
    if assigned != scenarios.keys():
        raise ValueError(f"SWE3_UNALLOCATED_OPERATIONS:{len(scenarios.keys() - assigned)}")
    return sorted(result, key=lambda row: row["id"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("architecture", type=Path, help="Path to the aligned SWE.2 order's architecture directory")
    parser.add_argument("--unit-map", type=Path, help="JSON with the author-selected units and their operations")
    args = parser.parse_args(argv)
    try:
        profile = review_profile()
        handoff = accepted_architecture(args.architecture)
        units = unit_inventory(handoff["design"], swe2.read(args.unit_map)["units"]) if args.unit_map else []
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)[:180]}))
        return 2
    print(json.dumps({"status": "ACCEPTED_INPUT", **{key: handoff[key] for key in (
        "work_order", "baseline", "receipt_sha256", "outcome",
    )}, "profile_sha256": profile["sha256"], "open_findings": len(handoff["open_findings"]),
        "assumptions": len(handoff["upstream_assumptions"]),
        "units": units}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
