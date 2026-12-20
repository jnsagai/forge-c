"""T016 — forge-evidence-mcp: baseline freeze, trace validation, inspection recording, packaging.

All writes go through deterministic engines (inspection engine, release finalizer); the calling role is
taken from the authorization ticket, so an author cannot record an inspection and an inspector cannot
freeze a baseline. Released archives are written once and never modified.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ...inspection.engine import InspectionError, Store
from ..sdk import Operation, ToolContext, ToolDenied, ToolInput, build_server, result

Phase = Literal["SWE.1", "SWE.2", "SWE.3", "SWE.4", "SWE.5", "SWE.6"]


class FreezeIn(ToolInput):
    phase: Phase


class TraceIn(ToolInput):
    pass


class ItemVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["PASS", "FAIL", "NOT_APPLICABLE"]
    evidence_refs: list[str] = Field(default_factory=list, max_length=10)
    findings: list[str] = Field(default_factory=list, max_length=10)


class InspectIn(ToolInput):
    phase: Phase
    baseline_id: str = Field(pattern=r"^BL-SWE\.[1-6]-\d{3}$")
    # Small models often send bare verdict strings; accepted and normalised (evidence = inspected baseline record).
    verdicts: (
        Annotated[dict[str, ItemVerdict | Literal["PASS", "FAIL", "NOT_APPLICABLE"]], Field(max_length=4000)]
        | Annotated[str, Field(max_length=65536)]
    )


# r56: DeepSeek wrote "SWE5-05=Rework finding: ..." - a failure in other words. Fail synonyms map to FAIL (the
# conservative direction); a pass is only ever the literal PASS.
_FAIL_WORDS = "FAIL|FAILED|REWORK|REJECT|REJECTED|NOK|NOT_OK"
_ITEM = re.compile(rf"\b([A-Z0-9]{{2,8}}-\d{{2}})\s*[=:]\s*(PASS|NOT_APPLICABLE|{_FAIL_WORDS})\b", re.I)


def parse_verdict_string(text: str) -> dict[str, dict]:
    """'SWE2-01=PASS; SWE2-02=FAIL:missing budget' -> verdict objects (flat form for small models).

    Items are located by their IDs, so any separator works ('; ', newline, '. ' - r33 used full stops)."""
    out: dict[str, dict] = {}
    hits = list(_ITEM.finditer(text))
    for k, m in enumerate(hits):
        end = hits[k + 1].start() if k + 1 < len(hits) else len(text)
        note = text[m.end():end].strip()
        refs: list[str] = []
        cited = re.match(r"\[([^\]]*)\]", note)  # CAPA-231: ID=PASS[<file>#<section>, ...] cites the evidence examined
        if cited:
            refs = [x.strip() for x in cited.group(1).split(",") if x.strip()]
            note = note[cited.end():].strip()
        note = note.lstrip(":").strip().rstrip(";.,").strip()
        word = m.group(2).upper()
        out[m.group(1).upper()] = {"verdict": word if word in ("PASS", "NOT_APPLICABLE") else "FAIL",
                                   "evidence_refs": refs, "findings": [note] if note else []}
    return out


class PackageIn(ToolInput):
    pass


def _list(v: list[str] | str) -> list[str]:
    """Small models send comma/space separated strings for lists; accepted and normalised."""
    items = v if isinstance(v, list) else re.split(r"[,\s]+", v)
    return [x.strip() for x in items if x and x.strip()]


class DefectIn(ToolInput):
    kind: Literal["CODE", "ARCHITECTURE", "REQUIREMENT", "TEST", "INPUT", "FACTORY"]
    summary: str = Field(min_length=10, max_length=400)
    requirement_ids: list[str] | str = Field(default_factory=list, max_length=400)
    test_files: list[str] | str = Field(default_factory=list, max_length=600)
    evidence_refs: list[str] | str = Field(default_factory=list, max_length=600)
    requirement_quote: str = Field(default="", max_length=300)


class RejectIn(ToolInput):
    defect_id: str = Field(pattern=r"^DEF-\d{3}$")
    reason: str = Field(min_length=10, max_length=400)


def freeze_baseline(ctx: ToolContext, a: FreezeIn) -> dict:
    if ctx.phase and ctx.phase != a.phase:
        raise ToolDenied("PHASE_MISMATCH", f"{ctx.phase}!={a.phase}")
    try:
        bl = Store(ctx.workspace).freeze(a.phase, ctx.role)
    except InspectionError as exc:
        return result(ctx, "BLOCKED", f"freeze refused: {exc}"[:160], issues=[str(exc)[:120]], tool="forge-baseline")
    return result(ctx, "PASS", f"{bl['baseline_id']} frozen ({len(bl['files'])} files)",
                  [f"configuration/baselines/{a.phase}/{bl['baseline_id']}.json"], [],
                  {"baseline_hash": bl["baseline_hash"], "files": len(bl["files"])}, "forge-baseline",
                  input_obj=a.model_dump())


def _allocation_map(ws) -> dict[str, list[str]]:
    """SWR -> concrete API functions allocated to it in the SWE.2 requirement allocation table (layer prefix)."""
    from ...inspection.architecture import ARCH, _rows, _sections, swr_ids
    from ...layer import api_prefix, layer_of

    p = ws / ARCH
    if not p.is_file():
        return {}
    pre = api_prefix(layer_of(ws), ws)  # CAPA-053 (h001): the work order's peripheral, not the RCC default
    body = next((b for h, b in _sections(p.read_text(errors="replace")).items() if re.search(r"allocation", h)), "")
    out: dict[str, list[str]] = {}
    for row in _rows(body):
        cells = " ".join(row)
        names = [n for n in re.findall(rf"\b{pre}\w+", cells) if n[len(pre):] != n[len(pre):].upper() and "<" not in n]
        for r in swr_ids(cells):
            out.setdefault(r, []).extend(x for x in names if x not in out.get(r, []))
    return out


def _check_function_bodies(code: str) -> dict[str, str]:
    """CHECK id -> body of the test function that contains it (comment-stripped C)."""
    out = {}
    heads = list(re.finditer(r"^[ \t]*(?:static\s+)?void\s+\w+\s*\(\s*void\s*\)\s*\{", code, re.M))
    for i, h in enumerate(heads):
        body = code[h.end():heads[i + 1].start() if i + 1 < len(heads) else len(code)]
        for cid in re.findall(r'\bCHECK\s*\(\s*"([A-Z]+-\d+)"', body):
            out.setdefault(cid, body)
    return out


def validate_trace(ctx: ToolContext, a: TraceIn) -> dict:
    req = ctx.workspace / "workproducts/SWE.1/software_requirements.md"
    tr = ctx.workspace / "traceability/requirements_to_tests.csv"
    issues = []
    reqs = sorted(set(re.findall(r"\*\*(SWR-[A-Z0-9_.-]+)\*\*", req.read_text()))) if req.is_file() else []
    if not reqs:
        issues.append("TRACE_NO_REQUIREMENTS")
    rows = []
    if tr.is_file():
        rows = list(csv.DictReader(io.StringIO(tr.read_text())))
    else:
        issues.append("TRACE_FILE_MISSING:traceability/requirements_to_tests.csv")
    traced = {r.get("requirement_id", "").strip() for r in rows}
    # Test files exist only from SWE.4 on: before a SWE.4 baseline, a missing file is a planned link, not a defect.
    # CAPA-017 (r83): SWE.4 authors call this BEFORE the SWE.4 baseline is frozen, so the phantom-id check never ran
    # and UT-019..021 (resource requirements without unit tests) reached the finalizer; SWE.4-6 always check
    tests_due = ctx.phase in ("SWE.4", "SWE.5", "SWE.6") or \
        any((ctx.workspace / "configuration/baselines/SWE.4").glob("BL-*.json"))
    suite_due = any((ctx.workspace / "configuration/baselines/SWE.6").glob("BL-*.json")) or ctx.phase == "SWE.6"
    planned = 0
    for r in reqs:
        if r not in traced:
            issues.append(f"UNTRACED:{r}")
    from ...inspection import uspec_plan
    from ...layer import uspec_gtest

    # owner 2026-11-03 (V-model): with unit_verification the unit tests trace to the USPEC items (SWE.4 plan); UT rows a
    # frozen older SWE.1 baseline still holds are SUPERSEDED - recorded, never checked as SWE.4 trace links
    uspec = uspec_gtest(ctx.workspace)
    superseded = {(r["requirement_id"], r["test_id"]) for r in uspec_plan.legacy_unit_rows(ctx.workspace)} \
        if uspec else set()
    for row in rows:
        rid, test = row.get("requirement_id", "").strip(), (row.get("test_id") or "").strip()
        if (rid, test) in superseded:
            if rid and rid not in reqs:
                issues.append(f"TRACE_UNKNOWN_REQ:{rid}")
            continue
        if rid and rid not in reqs:
            issues.append(f"TRACE_UNKNOWN_REQ:{rid}")
        if rid and not test:
            issues.append(f"NO_TEST_FOR:{rid}")
        tfile = (row.get("test_file") or "").strip()
        if tfile:
            try:
                tpath = ctx.path(tfile, must_exist=True, kind="file")
                # r41: the trace must not cite test ids the test file does not contain (false traceability)
                if tests_due and test and not re.search(rf"\b{re.escape(test)}\b", tpath.read_text(errors="replace")):
                    issues.append(f"TEST_ID_NOT_IN_FILE:{test}:{tfile[:50]}")
            except ToolDenied:
                if tfile.startswith("software/tests/software/") and not suite_due:
                    planned += 1  # Robot requirement suite: written in SWE.6 (size/stack/target-only requirements)
                elif tests_due:
                    issues.append(f"TEST_FILE_MISSING:{tfile[:60]}")
                else:
                    planned += 1
    # CAPA-024 (r86/r92/r93 SWE4-02): a unit/integration test traced to a requirement must exercise the API that SWE.2
    # allocated to that requirement (r93: a mapping shift tested different functions; r86: a requirement had none)
    alloc = _allocation_map(ctx.workspace) if tests_due else {}
    bodies: dict[str, dict[str, str]] = {}
    for row in rows:
        rid, test = row.get("requirement_id", "").strip(), (row.get("test_id") or "").strip()
        tfile = (row.get("test_file") or "").strip()
        if (rid, test) in superseded:
            continue
        names = alloc.get(rid) or []
        if not (names and test and tfile.startswith(("software/tests/unit/", "software/tests/integration/"))):
            continue
        if tfile not in bodies:
            f = ctx.workspace / tfile
            code = re.sub(r"/\*.*?\*/|//[^\n]*", "", f.read_text(errors="replace"), flags=re.S) if f.is_file() else ""
            bodies[tfile] = _check_function_bodies(code)
        body = bodies[tfile].get(test)
        if body is not None and not any(re.search(rf"\b{re.escape(n)}\s*\(", body) for n in names):
            issues.append(f"TEST_DOES_NOT_CALL_ALLOCATED_API:{test}:{rid}:{'|'.join(names)[:80]}")
    plan_tests = 0
    if uspec and tests_due:
        plan_issues, plan_tests = _plan_findings(ctx.workspace)
        issues += plan_issues
    covered = len([r for r in reqs if r in traced])
    return result(ctx, "PASS" if not issues else "FAIL", f"{covered}/{len(reqs)} requirements traced"
                  + (f"; {planned} test links planned (test files are due at SWE.4)" if planned else ""), [], issues,
                  {"requirements": len(reqs), "traced": covered, "rows": len(rows), "planned_test_links": planned,
                   "test_files_required": tests_due, "superseded_swe1_unit_rows": len(superseded),
                   "planned_unit_tests": plan_tests}, "forge-trace-gate", input_obj=a.model_dump())


def _plan_findings(ws) -> tuple[list[str], int]:
    """Owner 2026-11-03: every UT id of the SWE.4 plan is a test in the unit-test files that calls a function of its
    USPEC's unit (the per-USPEC form of CAPA-024)."""
    from ...inspection import uspec_plan
    from ...workflow import unit_target_carry, unit_target_observation, unit_target_timing, unit_target_wwdg_timing

    plan = uspec_plan.load(ws)
    if plan is None:
        return ["UNIT_TEST_PLAN_MISSING:" + uspec_plan.PLAN], 0
    bodies: dict[str, str] = {}
    for f in sorted((ws / "software/tests/unit").glob("test_*.c*")):
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", f.read_text(errors="replace"), flags=re.S)
        for k, v in {**_check_function_bodies(code), **_gtest_bodies(code)}.items():
            bodies.setdefault(k, v)
    target_tests, target_results, target_issues = [], {}, []
    for adapter in (unit_target_timing, unit_target_observation, unit_target_wwdg_timing):
        tagged, statuses, errors = unit_target_carry.trace(ws, adapter)
        duplicates = {t["test"] for t in target_tests} & {t["test"] for t in tagged}
        target_tests += tagged
        target_results.update(statuses)
        target_issues += errors + [f"DUPLICATE_TARGET_TEST:{t}" for t in sorted(duplicates)]
    target_by = {t["test"]: t for t in target_tests}
    out = list(target_issues)
    tasks = plan["tasks"] + plan.get("closure", [])
    for t in tasks:
        body = bodies.get(t["ut"])
        target = target_by.get(t["ut"])
        if target:
            if body is not None:
                out.append(f"DUPLICATE_TARGET_HOST_TEST:{t['ut']}")
            if target_results.get(t["ut"]) != "PASS" or target["verifies"] != [t["uspec"]]:
                timing_files = (unit_target_timing.DECLARATION, unit_target_wwdg_timing.DECLARATION)
                kind = "TIMING" if target["file"] in timing_files else "OBSERVATION"
                out.append(f"TARGET_{kind}_NOT_VERIFIED:{t['ut']}:{t['uspec']}")
            continue
        if body is None:
            out.append(f"PLANNED_TEST_MISSING:{t['ut']}:{t['uspec']}")
        elif t["functions"] and not any(re.search(rf"\b{re.escape(n)}\s*\(", body) for n in t["functions"]):
            out.append(f"TEST_DOES_NOT_CALL_UNIT_API:{t['ut']}:{t['uspec']}:{'|'.join(t['functions'])[:80]}")
    return out, len(tasks)


def _gtest_bodies(code: str) -> dict[str, str]:
    """UT id -> body of a GoogleTest TEST(<suite>, UT_nnn) (comment-stripped C++)."""
    heads = list(re.finditer(r"^[ \t]*TEST(?:_F)?\s*\(\s*\w+\s*,\s*(UT_\d{3,})\s*\)\s*\{", code, re.M))
    return {h.group(1).replace("_", "-"): code[h.end():heads[i + 1].start() if i + 1 < len(heads) else len(code)]
            for i, h in enumerate(heads)}


CITED_EVIDENCE_PHASES = ("SWE.2",)


def uncited_passes(ws, phase: str, baseline_id: str, checklist: dict, verdicts: dict) -> list[str]:
    """CAPA-231 (owner SWE.2 review 2026-11-11): at a phase of CITED_EVIDENCE_PHASES every PASS of an item no tool
    decides must cite at least one file of the inspected baseline (`<file>#<section>`); the baseline record alone, or a
    file outside the baseline, is no evidence that the inspector examined anything. Returns the uncited item ids."""
    if phase not in CITED_EVIDENCE_PHASES:
        return []
    import json

    try:
        files = set(json.loads((ws / f"configuration/baselines/{phase}/{baseline_id}.json").read_text())["files"])
    except (OSError, ValueError, KeyError, TypeError):
        files = set()
    return [c["id"] for c in checklist["checks"] if not c.get("deterministic_check")
            and (verdicts.get(c["id"]) or {}).get("verdict") == "PASS"
            and not any(str(r).split("#")[0].strip() in files for r in verdicts[c["id"]].get("evidence_refs") or [])]


def check_inspection(ctx: ToolContext, a: InspectIn) -> dict:
    base_ref = f"configuration/baselines/{a.phase}/{a.baseline_id}.json"
    if isinstance(a.verdicts, str):
        verdicts = parse_verdict_string(a.verdicts)
    else:
        verdicts = {k: (v.model_dump() if isinstance(v, ItemVerdict) else
                        {"verdict": v, "evidence_refs": [base_ref], "findings": []}) for k, v in a.verdicts.items()}
    for v in verdicts.values():
        if not v["evidence_refs"]:
            v["evidence_refs"] = [base_ref]
    # r56: an item without a recognisable verdict used to be recorded as FAIL:MISSING_VERDICT, which lost the
    # inspector's finding and sent the author into a rework cycle with nothing to fix. Refuse instead (nothing is
    # recorded) so the inspector resubmits; the inspector node is bounded by max_visits and its turn cap.
    try:
        checklist = Store(ctx.workspace).checklist(a.phase)
    except Exception:  # noqa: BLE001 - the engine reports checklist problems itself
        checklist = {"checks": []}
    missing = [c["id"] for c in checklist["checks"]
               if c.get("required") and not c.get("deterministic_check") and c["id"] not in verdicts]
    if missing:
        return result(ctx, "FAIL", f"inspection not recorded: no PASS/FAIL/NOT_APPLICABLE verdict for "
                      f"{', '.join(missing)}; resubmit EVERY item as ID=PASS or ID=FAIL:<finding>"[:160],
                      issues=[f"INCOMPLETE_VERDICTS:{m}" for m in missing][:10], tool="forge-inspection")
    uncited = uncited_passes(ctx.workspace, a.phase, a.baseline_id, checklist, verdicts)
    if uncited:  # CAPA-231: nothing is recorded; the inspector resubmits (bounded by max_visits and its turn cap)
        return result(ctx, "FAIL", f"inspection not recorded: PASS without cited baseline evidence for "
                      f"{', '.join(uncited)}; resubmit each PASS as ID=PASS[<baseline file>#<section>] naming what you "
                      "examined"[:160], issues=[f"UNCITED_PASS:{u}" for u in uncited][:10], tool="forge-inspection")
    try:
        rec = Store(ctx.workspace).record_inspection(a.phase, ctx.role, a.baseline_id, verdicts)
    except InspectionError as exc:
        return result(ctx, "BLOCKED", f"inspection refused: {exc}"[:160], issues=[str(exc)[:120]],
                      tool="forge-inspection")
    if rec["verdict"] == "INCOMPLETE":  # CAPA-123: not examined evidence is no product finding
        return result(ctx, "FAIL", f"{rec['inspection_id']} INCOMPLETE: not examined {', '.join(sorted(rec['not_examined']))}"
                      "; no finding for the author, the baseline is re-inspected"[:160], [rec["record_ref"]],
                      [f"{i}:NOT_EXAMINED" for i in sorted(rec["not_examined"])][:10], {"stale": False},
                      "forge-inspection", input_obj=a.model_dump())
    return result(ctx, "PASS" if rec["verdict"] == "PASS" else "FAIL",
                  f"{rec['inspection_id']} {rec['verdict']} ({len(rec['findings'])} findings)",
                  [f"inspection/{a.phase}/{rec['inspection_id']}.json"],
                  [f"{f['id']}:{f['severity']}" for f in rec["findings"]], {"stale": bool(rec["stale_reason"])},
                  "forge-inspection", input_obj=a.model_dump())


def build_package(ctx: ToolContext, a: PackageIn) -> dict:
    from ...delivery_first import selected
    from ...release.finalize import finalize

    cfg, _ = selected(ctx.workspace)
    if cfg:
        import json

        final = ctx.workspace / ".forge-run/delivery-first/attempt-final/result.json"
        try:
            receipt = json.loads(final.read_text()) if not final.is_symlink() else {}
        except (OSError, ValueError):
            receipt = {}
        if (not isinstance(receipt, dict) or receipt.get("attempt") != "final"
                or receipt.get("verification_round") != "FINAL_RECHECK_NO_NEW_AUTHOR"
                or receipt.get("status") not in ("PASS", "FAIL")):
            return result(ctx, "BLOCKED", "Packaging deferred to the graph after final verification; no archive sealed",
                          issues=["DELIVERY_FIRST_FINAL_VERIFICATION_PENDING"],
                          metrics={"package_status": "NOT_BUILT"}, tool="forge-packager-v0.4")
    out = finalize(ctx.workspace, ctx.run_id)
    return result(ctx, "PASS" if out["package_status"] in ("READY_FOR_OFFLINE_REVIEW", "BLOCKED") else "FAIL",
                  f"package {out['package_status']} gaps={out['gap_count']}", [out["archive_ref"]],
                  [f"GAP:{g}"[:120] for g in out.get("gaps", [])[:10]],
                  {"package_status": out["package_status"], "gap_count": out["gap_count"]}, "forge-packager-v0.4")


def report_defect(ctx: ToolContext, a: DefectIn) -> dict:
    """ADR-0008: a defect this role may not fix (CODE->SWE.3, ARCHITECTURE->SWE.2, REQUIREMENT->SWE.1), a declared
    correction of a test in the own phase (TEST), or an escalation (INPUT, FACTORY). Validated deterministically."""
    from ...inspection import defects

    if not ctx.phase:
        raise ToolDenied("NO_PHASE", "report_defect needs the node's phase")
    try:
        rec = defects.report(ctx.workspace, detected_phase=ctx.phase, reported_by=ctx.role, kind=a.kind,
                             summary=a.summary, requirement_ids=_list(a.requirement_ids),
                             test_files=_list(a.test_files), evidence_refs=_list(a.evidence_refs),
                             requirement_quote=a.requirement_quote)
    except defects.DefectError as exc:
        return result(ctx, "FAIL", f"defect not recorded: {exc}"[:160], issues=[str(exc)[:120]], tool="forge-defects")
    return result(ctx, "PASS", f"{rec['id']} {rec['kind']} -> {rec['target_phase'] or 'human'} {rec['status']}",
                  [f"{defects.DIR}/{rec['id']}.json"], [], {"target_phase": rec["target_phase"]}, "forge-defects",
                  input_obj=a.model_dump())


def reject_defect(ctx: ToolContext, a: RejectIn) -> dict:
    """The target phase's author rejects a reported defect (the downstream test is wrong), with a recorded reason."""
    from ...inspection import defects

    try:
        rec = defects.reject(ctx.workspace, a.defect_id, ctx.role, a.reason)
    except defects.DefectError as exc:
        return result(ctx, "FAIL", f"not rejected: {exc}"[:160], issues=[str(exc)[:120]], tool="forge-defects")
    return result(ctx, "PASS", f"{rec['id']} REJECTED", [f"{defects.DIR}/{rec['id']}.json"], [], {}, "forge-defects",
                  input_obj=a.model_dump())


OPERATIONS = [
    Operation("freeze_baseline", FreezeIn, freeze_baseline, "Freeze your phase outputs to a content-hash baseline."),
    Operation("validate_trace", TraceIn, validate_trace, "Check SWR requirement <-> test traceability."),
    Operation("check_inspection", InspectIn, check_inspection, "Record an inspection of a frozen baseline (inspectors)."),
    Operation("build_package", PackageIn, build_package, "Build the offline review package (READY or BLOCKED)."),
    Operation("report_defect", DefectIn, report_defect, "Report a defect you may not fix: CODE (SWE.3), ARCHITECTURE "
              "(SWE.2), REQUIREMENT (SWE.1); declare a TEST correction in your phase; escalate INPUT/FACTORY."),
    Operation("reject_defect", RejectIn, reject_defect, "Target-phase author: reject a reported defect with a reason."),
]

if __name__ == "__main__":
    build_server("forge-evidence-mcp", OPERATIONS).run("stdio")
