"""Prospective vendor-recovery SWE.1 tailoring, scoped to out-of-context ASPICE engineering."""
from pathlib import Path

from ..afo.durable import digest
from ..common import sha256_file
from . import assessment_context as original

FIELD = original.FIELD
POLICY = "swe1_recovery_contract"
VERSION = "vendor-recovery/2"
SOURCE_RULE = (
    "Judge product obligations against the applicable sealed datasheet, reference manual and vendor code. "
    "Applicable documents govern documented behavior. Record a document conflict as an open engineering decision. "
    "The HAL guideline governs the design. Bench, simulation and development targets are verification context. "
    "Assess documented resource or timing obligations where supplied. Estimate unallocated static RAM in SWE.2."
)
LIFECYCLE = (
    "The author prepares a draft. The immutable baseline record identifies the snapshot submitted for "
    "independent inspection, its author and freeze time. The inspection record establishes the engineering "
    "verdict. Identify actual agreement, communication and any outstanding offline review separately. "
    "This out-of-context ASPICE engineering order has no assessed safety allocation."
)


def selected(m):
    if not m or POLICY not in m:
        return False
    if (m[POLICY] != VERSION or m.get("vendor_code_recovery") is not True
            or m.get("purpose") != "ASPICE_ONLY" or m.get("target", {}).get("safety_allocation", "").split(":")[0] != "NOT_ASSESSED"
            or (m.get("upstream") or {}).get("status") != "OUT_OF_CONTEXT"):
        raise ValueError("SWE1_RECOVERY_CONTRACT_SCOPE_CHANGED")
    return True


def binding(m):
    if not selected(m):
        return original.binding(m)
    # The ASPICE owner scope is checked by the original binder. Bench-only changes have no
    # bearing on the product checklist or a reusable requirement's engineering evidence.
    assessment = {k: v for k, v in m.items() if k not in {"budgets", "simulation_performance"}}
    return {"schema": "forge-c/inspection-assessment-context/vendor-2", "base": original.binding(assessment),
            "contract": VERSION, "renderer_sha256": sha256_file(Path(__file__)),
            "source_sha256": digest([x for x in m["inputs"] if x.get("role") == "vendor_recovery_evidence"])}


def view(m):
    if not selected(m):
        return original.view(m)
    if m.get(FIELD) != binding(m):
        raise ValueError("INSPECTION_ASSESSMENT_CONTEXT_CHANGED")
    assessment = {k: v for k, v in m.items() if k not in {"budgets", "simulation_performance"}}
    v = original.view({**assessment, FIELD: m[FIELD]["base"]})
    return {**v, "binding": m[FIELD], "required_engineering_evidence": [
        "source-backed functional behavior, observable state, fault paths, traceability and verification", SOURCE_RULE],
        "missing_required_constraint": "REQUIRE_DOCUMENTED_ALLOCATION_OR_RECORD_APPLICABILITY",
        "constraints_ref": "inputs/vendor-recovery-evidence.json", "simulation_performance": None,
        "effect_on_verdict": "Judge each applicable criterion against the sealed product sources.",
        "lifecycle": LIFECYCLE}


def checklist(m, resolved):
    if not selected(m):
        return original.checklist(m, resolved)
    context = view(m)
    checks = [dict(c) for c in resolved["checks"]]
    if resolved["phase"] == "SWE.1":
        for c in checks:
            if c["id"] == "SWE1-04":
                c["criterion"] = SOURCE_RULE
            elif c["id"] == "SWE1-01":
                c["criterion"] += " Verify the frozen HSI and applicable source baseline. " + LIFECYCLE
    return {**resolved, "checks": checks, "assessment_context": context,
            "sha256": digest([resolved["sha256"], checks, context])}
