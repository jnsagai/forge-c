"""Deterministic Fabro command-node gates for the SWE author/inspector loops (T009/T047).

Invoked by generated workflows with the agent's final response on stdin (`stdin_source`):

  gate --step author  --phase SWE.n : parse compact result; freeze baseline; exit 0 -> inspector
  gate --step inspect --phase SWE.n : parse compact result; require recorded inspection of the
                                       current baseline; exit 0 only on PASS
  gate --step route   --phase SWE.n : exit 0 -> rework (author), exit 1 -> BLOCKED finalizer
  gate --step verify  --phase SWE.3 --check hal_guideline : deterministic verification node

Exit codes map to Fabro outcomes (0 succeeded / non-zero failed) and conditional edges. Agents can
never route themselves (routing keys are rejected by the T008 parser).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..common import pretty_json, utc_now
from ..contracts.agent_output import parse
from ..events.emit import emit
from . import completeness, outage, partial, process_acceptance, swe1_progress
from . import native_process_acceptance as native
from .engine import InspectionError, Store


def fail_code(ws: Path, phase: str, step: str) -> int:
    """Distinct non-zero exit per failed attempt (Fabro 0.362 trips its cycle breaker on identical signatures;
    the deterministic route gate is the authoritative loop bound)."""
    log = ws / ".forge-run" / "gates" / "gate-log.jsonl"
    n = 0
    if log.is_file():
        n = sum(1 for x in log.read_text().splitlines() if f'"phase": "{phase}"' in x and f'"step": "{step}"' in x)
    return 10 + min(n, 200)


def _state(ws: Path, phase: str, payload: dict) -> None:
    gate = payload.get("gate") or {}
    if payload.get("step") == "route" and gate.get("decision") == "BLOCKED":
        reason = str(gate.get("reason") or "")
        code, _, detail = reason.partition(":")
        if code == completeness.RETRY_EXHAUSTED:
            gate = {**gate, "reason_code": code, "reason_refs": [detail.split(":", 1)[0].strip()]}
        elif reason.lower().startswith(("rework budget exhausted", "development repair exhausted")):
            gate = {**gate, "reason_code": "REWORK_BUDGET_EXHAUSTED"}
        elif reason.startswith("STUCK:"):
            gate = {**gate, "reason_code": "STUCK"}
        payload = {**payload, "gate": gate}
    d = ws / ".forge-run" / "gates"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "gate-log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": utc_now(), "phase": phase, **payload}, sort_keys=True) + "\n")


def _last_gate_ts(ws: Path, phase: str) -> str:
    log = ws / ".forge-run" / "gates" / "gate-log.jsonl"
    ts = ""
    if log.is_file():
        for x in log.read_text().splitlines():
            if f'"phase": "{phase}"' in x:
                ts = json.loads(x).get("ts", ts)
    return ts


# A prose reply that says it did not finish is honoured as a failure (never frozen on evidence alone).
FAILURE_SIGNAL = re.compile(r"\b(BLOCKED|REWORK|TURN_BUDGET\w*|turn budget|could ?n[o']t|cannot|unable to|incomplete|"
                            r"not (?:yet )?(?:done|complete|completed|finished|written))\b", re.I)


def _trailing_contract(text: str):
    """A prose reply that ENDS with a valid compact contract object (e.g. 'Done.\n{"status":"PASS",...}')."""
    i = text.rfind("\n{")
    i = i + 1 if i >= 0 else text.find("{")
    if i < 0:
        return None
    tail = parse(text[i:].strip())
    return tail if tail.ok else None


def _unaddressed_defects(store: Store, phase: str) -> list[str]:
    """r73: the SWE.3 fix author replied in prose without changing a file; the gate re-froze the SAME baseline, the
    unchanged inspection passed and DEF-002 became FIXED with nothing fixed. An IN_FIX defect of this phase needs a
    changed work product (fixed) or reject_defect with a reason (REJECTED) before the phase is frozen again."""
    from . import defects

    bl = store.latest_baseline(phase)
    if bl is None or store.current_hash(phase) != bl["baseline_hash"]:
        return []
    out = []
    for d in defects.all_defects(store.workspace):
        if d["status"] == "IN_FIX" and d["target_phase"] == phase:
            taken = next((h["ts"] for h in reversed(d["history"]) if h["status"] == "IN_FIX"), "")
            if bl["frozen_at"] <= taken:
                out.append(f"DEFECT_NOT_ADDRESSED:{d['id']}: no {phase} file changed since the defect was handed "
                           "to you; fix it, or reject_defect with the reason it is not a defect")
    return out


def _structured_task_issues(store: Store, res) -> list[str]:
    """Feature 010 (explicit local profile only): a structured author visit that failed before anything could be
    assembled reports its deterministic task validation issues; they join the rejection record so that the STUCK
    signature and the progress rule compare real progress instead of the same presence failure every time. Work
    orders without a local profile never reach this (their rejection records are unchanged)."""
    try:
        if not json.loads((store.workspace / ".forge-run/manifest.json").read_text()).get("local_profile"):
            return []
    except (OSError, ValueError):
        return []
    if not (res.ok and res.status == "FAILED"):
        return []
    return [f"LRTX_TASK_INVALID:{str(i)[:200]}" for i in res.issues]


UPSTREAM_CALLS_HINT = (" - the call contract workproducts/SWE.2/api_calls.json belongs to SWE.2: if its call is wrong, "
                       "record it with mcp__forge_evidence_mcp__report_defect kind ARCHITECTURE (target SWE.2) instead of "
                       "editing it; if your code is wrong, fix the code")  # CAPA-089


def step_author(store: Store, phase: str, text: str) -> int:
    res = parse(text)
    prose_violation = None
    if not res.ok:
        tail = _trailing_contract(text)
        if tail is not None:  # contract violation is recorded, the contract object itself is honoured
            prose_violation, res = res.errors, tail
    generated: list[str] = []
    if phase == "SWE.1" and (store.workspace / "workproducts/SWE.1/software_requirements.md").is_file():
        from .reqif_export import export as reqif_export  # deterministic ReqIF, part of the frozen baseline

        rq = reqif_export(store.workspace)
        generated += [f"REQIF:{i}" for i in rq["issues"]]
        from .test_mapping import startup_on_host  # CAPA-059: startup invariants are target-observed (Robot)

        generated += startup_on_host(store.workspace)
        from ..assurance.owner_obligations import coverage_findings  # owner 2026-10-31: any author path, opt-in input

        generated += coverage_findings(store.workspace)
        from ..governance.level import FUNCTIONAL, of_workspace

        if of_workspace(store.workspace) == FUNCTIONAL:  # feature 020 (FR-020/FR-021): functional-level SWE.1 checks;
            from ..assurance.swe1_functional_checks import findings as functional_findings  # no register contract

            generated += functional_findings(store.workspace)
    if phase == "SWE.2" and (store.workspace / "workproducts/SWE.2/architecture_static.puml").is_file():
        from .views import check_views  # PlantUML views: syntax/content checked and SVGs rendered before freeze

        generated += check_views(store.workspace, render=True)["major_findings"]
    if phase == "SWE.2":
        from ..brownfield import manifest_of

        if manifest_of(store.workspace).get("vendor_code_recovery"):
            from ..brownfield.recovery_conformance import check_plan

            generated += check_plan(store.workspace)
    from ..layer import swtrace_enabled

    if phase != "SWE.1" and swtrace_enabled(store.workspace):  # owner addendum 2026-10-17: trace relations of this phase
        from ..quality import accept_requirement_findings
        from .swtrace import check_phase

        kept, accepted = accept_requirement_findings(store.workspace, phase, check_phase(store.workspace, phase)[
            "major_findings"])  # owner rule 2026-11-03: requirement coverage at or above the order's minimum
        generated += kept
        if accepted:
            _state(store.workspace, phase, {"step": "quality", "result": "BELOW_TARGET_ACCEPTED", "shortfall": accepted})
    from ..layer import layer_of, register_contract_enabled

    if register_contract_enabled(store.workspace):  # owner decision 2026-10-19 (B): the oracle's register contract
        from ..assurance import register_contract as RC

        lay = layer_of(store.workspace)
        if phase == "SWE.1":
            generated += RC.check_effects(store.workspace, "LL" if lay == "LL" else "HAL")
        elif phase == "SWE.2":
            # instance mode: compiled against the declared API contract; CAPA-089 (run WO-F014-SWE3-CRCK-20261101-01):
            # a brownfield delivery's headers exist from the SWE.1 freeze on, so the contract is compiled where it is
            # made; CAPA-137 (WO-F014-SWE3-CRCHAL-20261103-L31B): any other work order (its interface header is written
            # at SWE.3) gets the identifier check - an argument nothing declares never compiles at SWE.3
            generated += RC.swe2_contract_findings(store.workspace, lay)
        elif phase == "SWE.3":
            from ..layer import hal_h, ll_header

            hdr = Path(ll_header(store.workspace) if lay == "LL" else hal_h(store.workspace)).name  # feature 009
            generated += [f + UPSTREAM_CALLS_HINT for f in RC.check_compiles(
                store.workspace, [store.workspace / "software/hal", store.workspace / "software/ll"], hdr)]
    if phase == "SWE.3":  # CAPA-121 + owner 2026-11-03: every SWE.3 path gets the factory-rendered static timing bound;
        from ..static_timing import gate as timing_gate  # an over-budget or unbounded result is a rework finding

        if not swtrace_enabled(store.workspace):  # traced orders already check all views through check_phase
            from .swtrace import unit_render_findings

            generated += unit_render_findings(store.workspace)
        generated += timing_gate(store.workspace)
    if phase == "SWE.3":  # owner 2026-11-03 (revised): provided-code changes only with a linked defect; diff report
        from .provided_changes import findings as provided_change_findings

        generated += provided_change_findings(store.workspace)
    if phase == "SWE.4":  # owner 2026-11-03 (C): structural coverage is a blocking gate by work-order purpose
        from .coverage_gate import findings as coverage_gate_findings

        generated += coverage_gate_findings(store.workspace)
    from ..assurance.scope import workspace_scope_findings  # CAPA-044: stated safety level = owner scope

    generated += workspace_scope_findings(store.workspace, phase)
    missing = store.missing_outputs(phase) if os.environ.get("FORGE_GATE_PRESENCE", "1") == "1" else []
    missing += generated
    task_issues = _structured_task_issues(store, res)
    missing += task_issues
    from . import defects  # ADR-0008: a fixed upstream defect is verified with the SAME, unchanged tests

    missing += defects.verify_on_freeze(store.workspace, phase)
    missing += _unaddressed_defects(store, phase)
    if phase in ("SWE.4", "SWE.5", "SWE.6"):  # L4 anti-bending: a test edited until it passes must be declared
        try:  # L13: adaptation to an upstream fix (test passed before the fix) is declared by the gate
            for d in defects.declare_post_fix_adaptations(store.workspace, phase):
                _state(store.workspace, phase, {"step": "test_declaration", "result": "GATE_DECLARED",
                                                "defect": d["id"], "fix": d["gate_declared"]["fix_defect"]})
        except defects.DefectError as exc:
            _state(store.workspace, phase, {"step": "test_declaration", "result": "REFUSED", "error": str(exc)[:200]})
        missing += [f"{i} (restore the test and report_defect the upstream fault, or declare the correction with "
                    "report_defect kind TEST)" for i in defects.bent_tests(store.workspace, phase)]
    if task_issues and outage.any_outage(task_issues):
        # CAPA-122 (run WO-F014-CMP-SWE1-CRCL-20261102-10): the visit's model calls were refused after its bounded
        # wait-and-retry. No author attempt happened: an infrastructure outcome, never a REJECTED attempt (rework
        # budget, STUCK and progress rules count REJECTED records only). The route ends the phase retryably.
        _state(store.workspace, phase, {"step": "author", "result": outage.INFRA, "status": outage.CODE,
                                        "issues": missing[:20]})
        print(json.dumps({"infra_unavailable": outage.CODE, "issues": [i for i in task_issues
                                                                        if outage.is_outage_issue(i)][:5]}))
        return fail_code(store.workspace, phase, "author")
    if missing:  # deterministic presence gate: nothing is frozen while required outputs/tool passes are missing
        evidence = (swe1_progress.author_evidence(i for i in missing if i not in task_issues)
                    if swe1_progress.selected(store, phase) else [])
        _state(store.workspace, phase, {"step": "author", "result": "REJECTED", "status": "INCOMPLETE",
                                        "issues": missing[:20]}
               | ({"swe1_author_evidence": evidence} if evidence else {}))
        print(json.dumps({"rejected": "MISSING_REQUIRED_OUTPUTS", "issues": missing[:10]}))
        return fail_code(store.workspace, phase, "author")
    if res.ok and res.status != "PASS":  # the author itself reports it could not complete: honour it (rework)
        _state(store.workspace, phase, {"step": "author", "result": "REJECTED", "status": res.status,
                                        "issues": res.issues})
        return fail_code(store.workspace, phase, "author")
    if not res.ok:
        # Agent messages are never evidence. An empty/prose reply is a recorded contract violation; progress then
        # depends ONLY on deterministic evidence: a baseline frozen during this stage that still matches the files.
        bl = store.latest_baseline(phase)
        fresh = bl is not None and bl["frozen_at"] > _last_gate_ts(store.workspace, phase) \
            and store.stale_reason(phase, bl) is None
        if not fresh and text.strip() and not FAILURE_SIGNAL.search(text):
            # ADR-0008 L10 (owner decision 2026-10-15): a non-empty reply in the wrong FORMAT does not cost a rework
            # cycle when the deterministic presence gate above already passed (all outputs present, required tools
            # PASS, no stale/bent tests). The baseline is frozen and the independent inspection decides; the
            # violation stays recorded. A reply that signals failure, or an empty reply (dead session), is rejected.
            try:
                bl = store.freeze(phase, f"swe{phase[-1]}-author")
            except InspectionError as exc:
                _state(store.workspace, phase, {"step": "author", "result": "FREEZE_FAILED", "error": str(exc)})
                return fail_code(store.workspace, phase, "author")
            _state(store.workspace, phase, {"step": "author", "result": "FROZEN_BY_EVIDENCE",
                                            "baseline_id": bl["baseline_id"],
                                            "finding": "AGENT_OUTPUT_CONTRACT_VIOLATION", "errors": res.errors})
            print(json.dumps({"baseline_id": bl["baseline_id"], "agent_output": "CONTRACT_VIOLATION_RECORDED"}))
            return 0
        if not fresh or bl is None:
            _state(store.workspace, phase, {"step": "author", "result": "REJECTED", "errors": res.errors,
                                            "status": res.status, "issues": res.issues})
            return fail_code(store.workspace, phase, "author")
        _state(store.workspace, phase, {"step": "author", "result": "FROZEN_BY_TOOL_EVIDENCE",
                                        "baseline_id": bl["baseline_id"],
                                        "finding": "AGENT_OUTPUT_CONTRACT_VIOLATION", "errors": res.errors})
        print(json.dumps({"baseline_id": bl["baseline_id"], "agent_output": "CONTRACT_VIOLATION_RECORDED"}))
        return 0
    try:
        bl = store.freeze(phase, f"swe{phase[-1]}-author")
    except InspectionError as exc:
        _state(store.workspace, phase, {"step": "author", "result": "FREEZE_FAILED", "error": str(exc)})
        return fail_code(store.workspace, phase, "author")
    _state(store.workspace, phase, {"step": "author", "result": "FROZEN", "baseline_id": bl["baseline_id"]}
           | ({"finding": "AGENT_OUTPUT_CONTRACT_VIOLATION", "errors": prose_violation} if prose_violation else {}))
    print(json.dumps({"baseline_id": bl["baseline_id"], "baseline_hash": bl["baseline_hash"]}))
    return 0


def _apply_inspection_coverage(store, phase, gate):
    if phase != partial.PHASE:
        return gate
    if process_acceptance.selected(store.workspace):
        if gate["decision"] != "PASS":
            return gate
        report = process_acceptance.assess(store)
        acceptable = {"PASS"}
    elif partial.enabled(store, phase):
        report = partial.assess(store)
        acceptable = {"PASS", "DISABLED"}
    else:
        return gate
    if gate["decision"] == "PASS" and report["status"] not in acceptable:
        return {**gate, "decision": "REWORK", "reason": "PARTIAL_INSPECTION_GAPS",
                "partial_status": report["status"]}
    return gate


def step_inspect(store: Store, phase: str, text: str) -> int:
    res = parse(text)
    if res.ok and res.status == "FAILED" and (phase == "SWE.1" or native.selected(store.workspace, phase)) and any(
            "CALL_REFUSED:CAPABILITY_LIMIT" in issue or "PACKET_TOO_LARGE:" in issue for issue in res.issues):
        _state(store.workspace, phase, {"step": "inspect", "result": outage.INFRA, "status": "INSPECTION_CAPACITY",
                                      "issues": list(res.issues)[:10]})
        print(json.dumps({"infra_unavailable": "INSPECTION_CAPACITY", "phase": phase}))
        return fail_code(store.workspace, phase, "inspect")
    if res.ok and res.status == "FAILED" and outage.any_outage(res.issues):
        # CAPA-122: the structured inspector's model calls were refused (bounded wait used up): nothing was judged or
        # recorded; an infrastructure outcome for the route, never a re-use of an earlier verdict
        _state(store.workspace, phase, {"step": "inspect", "result": outage.INFRA, "status": outage.CODE,
                                        "issues": list(res.issues)[:10]})
        print(json.dumps({"infra_unavailable": outage.CODE, "phase": phase}))
        return fail_code(store.workspace, phase, "inspect")
    # CAPA-123: a visit that recorded no inspection never re-uses the baseline's earlier verdict as a failed cycle
    g = completeness.not_performed(store, phase, store.gate(phase))
    g = _apply_inspection_coverage(store, phase, g)
    evidence = None
    if res.ok and swe1_progress.selected(store, phase) and (
            g["reason"].startswith("INS-SWE.1-") or g["reason"] == "PARTIAL_INSPECTION_GAPS"):
        evidence = swe1_progress.inspection_evidence(store)
    native_evidence = None
    if (res.ok and res.status in {"PASS", "REWORK"} and native.selected(store.workspace, phase)
            and g["reason"].startswith(f"INS-{phase}-")):
        proof = native.evidence(store, phase, native.policy(store.workspace, phase))
        if proof and not any(hold.startswith("UNJUDGED:") for hold in proof["holds"]):
            native_evidence = {key: proof[key] for key in ("baseline_hash", "inspection_id", "inspection_sha256",
                                                          "passed_ids", "inventory", "findings", "holds", "mandatory_findings")}
        if g["decision"] == "PASS" and (not proof or proof["holds"] or proof["findings"]
                                        or proof["passed"] != proof["total"]):
            g = {**g, "decision": "BLOCKED", "reason": "NATIVE_ACCEPTANCE_EVIDENCE_INCOMPLETE"}
    elif g["decision"] == "PASS" and native.selected(store.workspace, phase):
        g = {**g, "decision": "BLOCKED", "reason": "NATIVE_ACCEPTANCE_INSPECTION_NOT_CONFIRMED"}
    _state(store.workspace, phase, {"step": "inspect", "agent_status": res.status, "agent_ok": res.ok, "gate": g}
           | ({"swe1_loop_evidence": evidence} if evidence else {})
           | ({"process_evidence": native_evidence} if native_evidence else {}))
    print(json.dumps(g))
    from ..assurance import observe  # EASA-T022: observe-only assurance gate; never changes this decision

    observe.phase(store.workspace, phase, g)
    # The agent's own PASS is never sufficient: the recorded, deterministic gate decision rules.
    if g["decision"] == "PASS":
        from . import defects

        bl = store.latest_baseline(phase)
        fixed = defects.mark_fixed(store.workspace, phase, bl["baseline_id"] if bl else "")
        if fixed:
            _state(store.workspace, phase, {"step": "defects", "result": "FIXED", "defects": fixed})
    return 0 if g["decision"] == "PASS" else fail_code(store.workspace, phase, "inspect")




def _epoch_lines(ws: Path, phase: str, since: str) -> list[str]:
    log = ws / ".forge-run" / "gates" / "gate-log.jsonl"
    if not log.is_file():
        return []
    return [x for x in log.read_text().splitlines()
            if f'"phase": "{phase}"' in x and json.loads(x).get("ts", "") >= since]


def _count(ws: Path, phase: str, step: str, since: str = "") -> int:
    # CAPA-122: a route that ended on an infrastructure outcome was no failed production cycle
    # CAPA-123: nor did a re-inspection of an incomplete/not performed inspection
    return sum(1 for x in _epoch_lines(ws, phase, since) if f'"step": "{step}"' in x and '"infra_outcome"' not in x
               and '"inspection_outcome"' not in x)


def author_rejections(ws: Path, phase: str, since: str = "") -> int:
    return sum(1 for x in _epoch_lines(ws, phase, since) if '"step": "author"' in x and '"REJECTED"' in x)


def _rejection_signature(line: str) -> tuple | None:
    """Deterministic gate codes of an author rejection (None when it holds agent-output or free-text issues)."""
    d = json.loads(line)
    iss = [str(x) for x in (d.get("issues") or d.get("errors") or [])]
    codes = tuple(sorted(i for i in iss if re.match(r"^[A-Z][A-Z0-9_]+(:|$)", i) and not i.startswith("AGENT_OUTPUT")))
    return codes if codes and len(codes) == len(iss) else None


def stuck_signature(ws: Path, phase: str, since: str = "") -> tuple | None:
    """CAPA-014: the last two author attempts of this epoch were rejected with the identical deterministic codes.
    Over all recorded runs (r10-r82) this never recovered on the next cycle (0 of 14), so the remaining cycle is
    not spent: the phase stops early (the L11 safety net still runs) and the failure goes to the CAPA process."""
    rows = [x for x in _epoch_lines(ws, phase, since) if '"step": "author"' in x
            and f'"result": "{outage.INFRA}"' not in x]  # CAPA-122: an outage visit is no author attempt
    if len(rows) < 2 or '"REJECTED"' not in rows[-1] or '"REJECTED"' not in rows[-2]:
        return None
    a, b = _rejection_signature(rows[-2]), _rejection_signature(rows[-1])
    return b if a is not None and a == b else None


EXTENSION_POLICY = "config/factory/rework-policy.yaml"
_ITEM = re.compile(r"\b[A-Z][A-Z0-9]{1,7}(?:-[A-Z0-9]+)*-\d+\b")  # UT-007, SWR-006, USPEC-HAL-09-01, DEF-004


def extra_cycles() -> int:
    """Owner decision 2026-10-18 (rework-policy.yaml): extra failed cycles allowed while a phase progresses; 0 when
    the policy is absent or unreadable (fail closed to the authored checklist maximum)."""
    from ..common import REPO_ROOT, load_yaml

    try:
        return max(0, min(5, int(load_yaml(REPO_ROOT / EXTENSION_POLICY)["progress_extension"]["max_extra_cycles"])))
    except (OSError, KeyError, TypeError, ValueError):
        return 0


def _issue_key(s: str) -> str:
    """An author-gate issue without line/column numbers (a warning that only moved is the same issue)."""
    return re.sub(r":\d+(?=:|$)", "", s)


def failed_cycles(store: Store, phase: str, since: str) -> list[dict]:
    """The phase's failed cycles of this epoch in time order: author gate rejections (issues without line numbers)
    and failed inspections (check id with the item ids its finding names), as multisets."""
    from collections import Counter

    cyc = []
    for x in _epoch_lines(store.workspace, phase, since):
        d = json.loads(x)
        if d.get("step") == "author" and d.get("result") == "REJECTED":
            iss = [_issue_key(str(i)) for i in (d.get("issues") or d.get("errors") or [])]
            cyc.append({"ts": d.get("ts", ""), "kind": "author", "items": Counter(iss), "n": len(iss)})
    for i in store.inspections(phase):
        if i.get("verdict") != "PASS" and i.get("recorded_at", "") >= since:
            fs = [f for f in i.get("findings") or [] if isinstance(f, dict)]
            keys = [str(f.get("id") or f.get("check_id") or "?") + "@" + ",".join(
                sorted(set(_ITEM.findall(str(f.get("detail") or ""))))) for f in fs]
            cyc.append({"ts": i.get("recorded_at", ""), "kind": "inspect", "items": Counter(keys), "n": len(keys)})
    return sorted(cyc, key=lambda c: c["ts"])


def progressing(store: Store, phase: str, since: str) -> dict:
    """Owner progress rule (rework-policy.yaml): the last failed cycle improved on the one before it."""
    cyc = failed_cycles(store, phase, since)
    if len(cyc) < 2:
        return {"progress": False, "why": "fewer than two failed cycles"}
    a, b = cyc[-2], cyc[-1]
    if a["kind"] == "author" and b["kind"] == "inspect":
        return {"progress": True, "why": "deterministic gates passed; reached inspection"}
    if a["kind"] != b["kind"]:
        return {"progress": False, "why": "regressed from inspection to an author gate rejection"}
    gone = sorted((a["items"] - b["items"]).elements())
    if gone and b["n"] <= a["n"]:
        return {"progress": True, "why": f"{len(gone)} item(s) resolved, {a['n']} -> {b['n']} findings",
                "resolved": gone[:6]}
    return {"progress": False, "why": f"no item resolved or findings grew ({a['n']} -> {b['n']})"}


def advisory_enabled(ws: Path) -> bool:
    """Owner decision 2026-10-26 ("Advisory + calibrate"): with the local profile's structured.advisory_continue, a
    phase whose whole bounded ladder is exhausted continues with its unresolved findings registered for the end-of-run
    human review instead of stopping the run. Without the flag nothing changes."""
    from ..lrtx.swe2 import _structured_flag

    return _structured_flag(ws, "advisory_continue")


def recovery_state(ws: Path, phase: str) -> dict:
    """The diagnosis-repair rung (DA-FR-054). Under AFO (an attempt id or a durable binding in the run) a phase first
    BLOCKs, so AFO recovery diagnoses and repairs it; only an attempt AFO launched after recovery for this phase was
    exhausted may continue in advisory mode. A plain local run has no recovery path: UNAVAILABLE."""
    m = ws / ".forge-run" / "manifest.json"
    afo = (json.loads(m.read_text()) if m.is_file() else {}).get("afo") or {}
    if not afo and not (ws / ".forge-run" / "durable-binding.json").is_file():
        return {"state": "UNAVAILABLE"}
    done = (afo.get("recovery_exhausted") or {}).get(phase)
    return {"state": "EXHAUSTED", **done} if done else {"state": "PENDING"}


def advisory_record(store: Store, phase: str, since: str, g: dict, cycles: int, budget: int, extension, stuck,
                    partial_report: dict | None = None) -> Path:
    """The gap register entry: what stayed unresolved and every attempt the ladder made (a gap without its attempt
    record is not a gap). Appended per continuation to .forge-run/advisory/<phase>.jsonl."""
    last = next((i for i in reversed(store.inspections(phase)) if (partial_report or i.get("verdict") != "PASS")
                 and i.get("recorded_at", "") >= since), None)
    rejected = [json.loads(x) for x in _epoch_lines(store.workspace, phase, since)
                if '"step": "author"' in x and '"REJECTED"' in x]
    bl = store.latest_baseline(phase) or {}
    rec = {
        "schema": "forge-c/advisory-gap/1",
        "at": utc_now(),
        "phase": phase,
        "baseline_id": bl.get("baseline_id"),
        "baseline_hash": bl.get("baseline_hash"),
        "gate": {k: g.get(k) for k in ("decision", "reason", "failed_inspections", "max_rework_cycles")},
        "unresolved_findings": [{k: f.get(k) for k in ("id", "severity", "detail")}
                                for f in (last or {}).get("findings") or [] if isinstance(f, dict)][:50],
        "inspection_ref": (last or {}).get("inspection_id"),
        "author_issues": [str(i)[:300] for i in ((rejected[-1].get("issues") or rejected[-1].get("errors") or [])
                                                 if rejected else [])][:20],
        "attempts": {
            "failed_cycles": cycles,
            "budget": budget,
            "progress_extension": extension,
            "stuck_signature": list(stuck) if stuck else None,
            "history": [{"ts": c["ts"], "kind": c["kind"], "findings": c["n"]}
                        for c in failed_cycles(store, phase, since)],
        },
    }
    rec["attempts"]["ladder"] = _ladder(store, phase, cycles, budget, extension, stuck)
    if partial_report:
        rec["partial_inspection"] = partial_report
        rec["unresolved_findings"] = partial_report["evidence"]["findings"]
    out = store.workspace / ".forge-run" / "advisory" / f"{phase}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
    return out


def capa_rung(ws: Path, phase: str) -> dict:
    """The CAPA rung (DA-FR-054, KI-014-004): the CRE fingerprints of this phase's failures in this attempt and the CAPAs
    linked to them, so a gap names a CAPA that already describes (or fixes) its cause; an unreadable store says so."""
    try:
        from ..reliability.capa import CapaRegistry
        from ..reliability.observe import from_workspace
        from ..reliability.policy import load
        from ..reliability.store import CREStore

        fps = sorted({o["fingerprint"] for o in from_workspace(ws) if o.get("phase") == phase})
        reg = CapaRegistry(CREStore(), load())
        linked = [{"capa_id": c["capa_id"], "state": c["state"]} for c in reg.all()
                  if set(reg.links(c["capa_id"], "FINGERPRINT")) & set(fps)]
    except Exception as exc:  # noqa: BLE001 - the register records an unreadable store instead of failing the gate
        return {"rung": "capa_retrieval", "status": "UNKNOWN", "reason": type(exc).__name__}
    return {"rung": "capa_retrieval", "status": "MATCHED" if linked else "NONE_MATCHING", "capas": linked[:10],
            "fingerprints": fps[:10]}


def _ladder(store: Store, phase: str, cycles: int, budget: int, extension, stuck) -> list[dict]:
    """Every rung of the escalation ladder (owner 2026-10-26: gaps only after best effort) with what it did, so a gap
    never implies a rung that did not run. A rung that is not integrated yet says so."""
    m = store.workspace / ".forge-run" / "manifest.json"
    run_id = (json.loads(m.read_text()) if m.is_file() else {}).get("work_order")
    try:
        from ..knowledge.store import LessonStore

        lessons = LessonStore().exposures(run_id, phase) if run_id else []
        lesson_rung = {"rung": "validated_lessons", "status": "EXPOSED" if lessons else "NONE_QUALIFIED",
                       "lesson_ids": lessons[:20]}
    except Exception as exc:  # noqa: BLE001 - the register records an unreadable store instead of failing the gate
        lesson_rung = {"rung": "validated_lessons", "status": "UNKNOWN", "reason": type(exc).__name__}
    ext = (extension or {}) if isinstance(extension, dict) else {}
    return [
        {"rung": "rework_with_findings", "status": "RAN", "failed_cycles": cycles, "budget": budget},
        {"rung": "progress_extension", "status": ("GRANTED" if ext.get("progress") else "REFUSED") if ext
         else "NOT_EVALUATED"},
        lesson_rung,
        capa_rung(store.workspace, phase),
        {"rung": "diagnosis_repair", **{("status" if k == "state" else k): v
                                         for k, v in recovery_state(store.workspace, phase).items()}},
        {"rung": "stall_detection", "status": "STUCK" if stuck else "BUDGET_EXHAUSTED"},
    ]


SAME_ITEM_LIMIT = 3  # owner 2026-11-01 ("N can be 3")
# Hard cap (2026-11-02, with the same-finding rule): an item failing this many consecutive inspections stops the
# high-allowance route whatever its findings say (a moving target is progress, but loops stay bounded well below
# max_phase_repair_passes on the paid/slow cloud line). Twice the old item-only bound; a code constant, not config.
MOVING_TARGET_LIMIT = 2 * SAME_ITEM_LIMIT


ITEM_STUCK = ("SAME_ITEM", "ITEM_FAILED")  # stuck codes the route reason names verbatim


def _failed_items(rec: dict) -> set[str]:
    # CAPA-123: an item the inspector did not examine is no failed product item (same-item/moving-target rules)
    return {k for k, v in (rec.get("items") or {}).items() if (v or {}).get("verdict") not in ("PASS", None)
            and not (v or {}).get("not_examined")}


def repeated_failed_findings(store: Store, phase: str, n: int = SAME_ITEM_LIMIT) -> dict[str, str]:
    """Item -> the finding that persisted through the last `n` inspections of the phase in this budget epoch.

    CAPA-087 (run WO-F014-SWE2-IWDG-20261101-01) stopped an item failing in the last `n` inspections. Owner change
    2026-11-02 (cloud runs WO-F014-CMP-SWE1-RCC-20261102-06, -IWDG-20261102-05, -CRCL-20261102-06): an item counts as
    stuck only when the SAME finding repeats on it in all `n` rounds (finding_identity: near-verbatim, or the same
    cited requirements with the same defect wording); a different finding on the same item each round is progress.
    A round without finding text keeps the item-only rule for that round (fail closed)."""
    from . import finding_identity

    since = store.budget_start()
    rows = [r for r in store.inspections(phase) if str(r.get("recorded_at") or "") >= since]
    if len(rows) < n:
        return {}
    failed = [_failed_items(r) for r in rows[-n:]]
    common = set.intersection(*failed) if all(failed) else set()
    out = {}
    for item in sorted(common):
        alive = finding_identity.persisting([finding_identity.item_findings(r, item) for r in rows[-n:]])
        if alive:
            out[item] = alive[0]
    return out


def moving_target_items(store: Store, phase: str, n: int = MOVING_TARGET_LIMIT) -> dict[str, list[dict]]:
    """Item -> per-round summary, for each item that failed the last `n` inspections of the phase in this budget epoch,
    regardless of finding identity (the hard cap behind the same-finding rule)."""
    from . import finding_identity

    since = store.budget_start()
    rows = [r for r in store.inspections(phase) if str(r.get("recorded_at") or "") >= since]
    if len(rows) < n:
        return {}
    failed = [_failed_items(r) for r in rows[-n:]]
    common = set.intersection(*failed) if all(failed) else set()
    out = {}
    for item in sorted(common):
        out[item] = []
        for r in rows[-n:]:
            texts = finding_identity.item_findings(r, item)
            out[item].append({"inspection_id": r.get("inspection_id"), "findings": len(texts),
                              "first": (texts[0] if texts else "")[:200]})
    return out


def repeated_failed_item(store: Store, phase: str, n: int = SAME_ITEM_LIMIT) -> str | None:
    """The item id(s) whose same finding failed the last `n` inspections (repeated_failed_findings), else None."""
    return ",".join(repeated_failed_findings(store, phase, n)) or None


def unchanged_failed_inspection(store: Store, phase: str) -> bool:
    """A cached failed verdict on the same frozen baseline is not another engineering attempt."""
    rows = store.inspections(phase)
    if len(rows) < 2:
        return False
    a, b = rows[-2:]
    baseline = store.latest_baseline(phase) or {}
    if (a.get("verdict") != "FAIL" or b.get("verdict") != "FAIL"
            or not baseline.get("baseline_hash")
            or a.get("baseline_hash") != b.get("baseline_hash")
            or b.get("baseline_hash") != baseline["baseline_hash"]
            or store.current_hash(phase) != baseline["baseline_hash"]
            or a.get("checklist_sha256") != b.get("checklist_sha256")):
        return False
    # Deterministic evidence file names/inspection IDs change on each record;
    # compare the unresolved findings, not those administrative identities.
    return bool(b.get("findings")) and a.get("findings") == b["findings"]


def step_route(store: Store, phase: str) -> int:
    g = store.gate(phase)
    infra = outage.pending(store.workspace, phase, store.budget_start())
    if infra is not None:
        # CAPA-122: the last author/inspector visit ended on a model-call outage after its bounded wait-and-retry.
        # Explicit retryable infrastructure outcome: no rework cycle, no development reservation, no STUCK/same-item
        # rule, no auto-filed defect and no advisory gap record.
        g = outage.route_decision(g, infra)
        _state(store.workspace, phase, {"step": "route", "gate": g})
        emit("workflow", "WARN", f"{phase} {outage.INFRA}: {g['infra_outcome']['code']} -> BLOCKED (retryable)", phase=phase)
        print(json.dumps(g))
        return 1
    if phase == "SWE.1":
        from ..brownfield import manifest_of
        from .recovery_context import selected
        if selected(manifest_of(store.workspace)):
            prior = [json.loads(x) for x in _epoch_lines(store.workspace, phase, store.budget_start())]
            last = next((v for v in reversed(prior) if v.get("step") in {"author", "inspect"}), {})
            governance = next((i for i in last.get("issues", []) if "SWE1_GOVERNANCE_DECISION_REQUIRED" in i), None)
            if governance:
                g = {**g, "decision": "BLOCKED", "reason": governance, "responsible_role": "input-governance"}
                _state(store.workspace, phase, {"step": "route", "gate": g})
                return 1
    exhausted = g["decision"] == "BLOCKED" and g["reason"].startswith(completeness.RETRY_EXHAUSTED + ":")
    over = g if exhausted else completeness.route_outcome(store.workspace, phase)
    if over is not None:
        # Inspection outcomes never spend an author rework cycle or development reservation.
        _state(store.workspace, phase, {"step": "route", "gate": over, "inspection_outcome": over["reason"][:120]})
        emit("workflow", "WARN", f"{phase} {over['reason'][:120]} -> {over['decision']}", phase=phase)
        print(json.dumps(over))
        return 0 if over["decision"] == "REINSPECT" else 1
    from .. import development_execution as development

    partial_mode = partial.enabled(store, phase) or (phase == partial.PHASE
                                                       and process_acceptance.selected(store.workspace))
    if g["decision"] == "PASS":
        g = _apply_inspection_coverage(store, phase, g)
    native_mode = native.selected(store.workspace, phase)
    visits, latest_visit = [], {}
    if native_mode:
        visits = [json.loads(row) for row in _epoch_lines(store.workspace, phase, store.budget_start())]
        latest_visit = next((row for row in reversed(visits) if row.get("step") in {"author", "inspect"}), {})
        last_gate = latest_visit.get("gate") or {}
        if str(last_gate.get("reason", "")).startswith("NATIVE_ACCEPTANCE_"):
            _state(store.workspace, phase, {"step": "route", "gate": last_gate})
            print(json.dumps(last_gate))
            return 1
        if g["decision"] == "PASS" and latest_visit.get("step") == "author" and latest_visit.get("result") == "REJECTED":
            g = {**g, "decision": "REWORK", "reason": "AUTHOR_REWORK_REJECTED"}
    if development.selected(store.workspace) and not native_mode:
        if g["decision"] == "PASS":
            _state(store.workspace, phase, {"step": "route", "gate": g})
            return 0
        # Global phase checkpoint, deliberately independent of upstream budget epochs.
        allowed = g["decision"] != "PASS" and development.reserve_phase_rework(store.workspace, phase)
        high = development.selected(store.workspace)["name"] == development.HIGH
        stuck = stuck_signature(store.workspace, phase, store.budget_start()) if high else None
        if high and unchanged_failed_inspection(store, phase):
            stuck = ("UNCHANGED_FAILED_INSPECTION",)
        repeated = repeated_failed_findings(store, phase) if high and not stuck else {}
        if repeated:
            stuck = (f"SAME_ITEM_FAILED_{SAME_ITEM_LIMIT}X:{','.join(repeated)}",)
        moving = moving_target_items(store, phase) if high and not stuck else {}
        if moving:
            stuck = (f"ITEM_FAILED_{MOVING_TARGET_LIMIT}X_MOVING_TARGET:{','.join(moving)}",)
        refused = g["decision"] == "BLOCKED" and str(g.get("reason", "")).startswith("INSPECTOR_REFUSED_REPEATEDLY:")
        if stuck or refused:
            allowed = False  # Owner's stop-and-rethink direction: quota does not excuse a deterministic stall.
        result = {**g, "decision": "REWORK" if allowed else "BLOCKED",
                  "development_ladder": development.ladder(store.workspace, phase),
                  **({"repeated_finding": {k: v[:300] for k, v in repeated.items()}} if repeated else {}),
                  **({"moving_target_rounds": moving} if moving else {}),
                  "reason": ("high-allowance development repair" if high else "one bounded development repair")
                  if allowed else f"STUCK: {g['reason']}; external diagnosis required" if refused else
                  f"STUCK: {stuck[0]}; external diagnosis required" if stuck and str(stuck[0]).startswith(ITEM_STUCK)
                  else "STUCK: repeated rejection without changed evidence; external diagnosis required" if stuck else
                  "development repair exhausted; dependent continuation requires independently valid inputs"}
        if partial_mode and not allowed:
            result = partial_route(store, result, limit=development.selected(store.workspace)["max_phase_repair_passes"] + 1,
                                   stuck=stuck, refused=refused)
        _state(store.workspace, phase, {"step": "route", "gate": result})
        print(json.dumps(result))
        return 0 if allowed else 1
    # rework budget counts failed inspections AND rejected author attempts (both are failed production cycles)
    # The route node is reached ONLY after a failed author/verify/inspection stage (including agent-session failures
    # where no gate could run), so each route invocation is one failed cycle.
    since = store.budget_start()  # per-epoch budget: an upstream loop gives every phase its authored maximum again
    prior_routes = _count(store.workspace, phase, "route", since)
    cycles = max(g["failed_inspections"] + author_rejections(store.workspace, phase, since), prior_routes + 1)
    # The authored maximum applies; Fabro's identical-signature breaker no longer fires because every failed gate
    # execution prints a distinct cycle marker (ADR-0005 #5, verified with a model-free loop probe).
    budget = int(g["max_rework_cycles"])
    stuck = stuck_signature(store.workspace, phase, since) if g["decision"] != "PASS" else None
    evidence_policy = swe1_progress.selected(store, phase)
    extension = None
    exhausted = cycles >= budget or stuck is not None
    if evidence_policy and g["decision"] in {"REWORK", "BLOCKED"}:
        visits = [json.loads(x) for x in _epoch_lines(store.workspace, phase, since)]
        progress, repeated = swe1_progress.route_progress(visits)
        last_inspection = next((v.get("swe1_loop_evidence") for v in reversed(visits)
                                if v.get("step") == "inspect"), None)
        inspection_budget = (last_inspection and g["failed_inspections"] >= budget
                             and g["reason"] == last_inspection["inspection"])
        if g["decision"] == "REWORK" or inspection_budget:
            if progress["progress"]:
                stuck = None  # the compact rejection log may omit a verified change in the full evidence
            if not stuck and repeated:
                stuck = (swe1_progress.RECURRING, *repeated[:6])
            if not stuck and cycles > 1:
                extension = {"cycle": cycles - 1, **progress}
                if not progress["progress"]:
                    stuck = (swe1_progress.NO_PROGRESS, progress["why"])
            exhausted = stuck is not None
            g = {**g, "rework_policy": "VERIFIED_PROGRESS", "max_rework_cycles": None}
        else:
            exhausted = False  # preserve non-budget blocks and still allow the upstream path below
    native_stop = None
    if native_mode and g["decision"] != "PASS":
        if quality := latest_visit.get("process_evidence"):
            current = native.evidence(store, phase, native.policy(store.workspace, phase))
            if current.get("inspection_sha256") == quality["inspection_sha256"]:
                verified = [row["process_evidence"] for row in visits if row.get("process_evidence")]
                completed = completed_inspection_loops(visits, phase)
                if len({proof["inspection_id"] for proof in verified}) > 1:
                    progress = native.progress(verified[-2], quality)
                    extension = {"cycle": completed, **progress}
                    exhausted = not progress["progress"]
                    stuck = None if progress["progress"] else ("NO_VERIFIED_PROGRESS", progress["why"])
                    if exhausted and completed:
                        native_stop = {"completed": completed, "limit": completed,
                                       "inspection_sha256": quality["inspection_sha256"],
                                       "reason_code": "NO_VERIFIED_PROGRESS"}
                else:
                    exhausted, stuck = False, None
                if not exhausted:
                    g = {**g, "decision": "REWORK", "rework_policy": "VERIFIED_PROGRESS"}
        elif latest_visit.get("step") == "inspect" and (latest_visit.get("gate") or {}).get("decision") == "BLOCKED":
            g = latest_visit["gate"]
            exhausted = True
    elif not evidence_policy and exhausted and stuck is None and g["decision"] != "PASS":
        extra = extra_cycles()
        if cycles < budget + extra:
            # Owner decision 2026-10-18: one more cycle at a time, only while the phase measurably progresses.
            extension = {"cycle": cycles - budget + 1, "of": extra, **progressing(store, phase, since)}
            exhausted = not extension["progress"]
    from . import defects

    up = defects.open_from(store.workspace, phase)
    if not up and g["decision"] != "PASS" and exhausted:
        # ADR-0008 L11 safety net: about to BLOCK with nothing reported - file the CODE defect this phase's own
        # recorded test evidence proves (the author edited a correct failing check instead of reporting it, r67-r69)
        try:
            auto = defects.auto_code_defect(store.workspace, phase, store.run_started())
        except defects.DefectError as exc:
            _state(store.workspace, phase, {"step": "auto_defect", "result": "REFUSED", "error": str(exc)[:200]})
        else:
            if auto is not None:
                _state(store.workspace, phase, {"step": "auto_defect", "result": "FILED", "defect": auto["id"],
                                                "restored": auto.get("auto_filed", {}).get("restored_test_files", [])})
                emit("workflow", "WARN", f"{phase} route gate filed {auto['id']} (CODE, {', '.join(auto['requirement_ids'])}) "
                     "from recorded test evidence", phase=phase)
                up = defects.open_from(store.workspace, phase)
    if up:  # ADR-0008: the fault is upstream - do not burn this phase's rework cycles on code it cannot change
        g = {**g, "decision": "UPSTREAM", "reason": "open upstream defects: " + ", ".join(
            f"{d['id']}->{d['target_phase']}" for d in up)}
        _state(store.workspace, phase, {"step": "route", "gate": g})
        emit("workflow", "WARN", f"{phase} {g['reason']}", phase=phase)
        print(json.dumps(g))
        return 1
    if g["decision"] != "PASS" and exhausted:
        if stuck is None:
            reason = f"rework budget exhausted ({cycles} failed cycles)"
        elif stuck[0] in {swe1_progress.RECURRING, swe1_progress.NO_PROGRESS, "NO_VERIFIED_PROGRESS"}:
            reason = f"STUCK: {stuck[0]}: {', '.join(stuck[1:])[:120]}; targeted diagnosis required"
        else:
            reason = f"STUCK: identical deterministic rejection twice ({', '.join(stuck)[:120]}); stopped early"
        g = {**g, "decision": "BLOCKED", "reason": reason}
        if partial_mode:
            g = partial_route(store, g, limit=cycles, stuck=stuck)
        elif native_mode:
            if native_stop:
                g = {**g, "decision": "NATIVE_PROCESS_REVIEW", "process_stop": native_stop}
        elif not (stuck and stuck[0] in {swe1_progress.RECURRING, swe1_progress.NO_PROGRESS}) \
                and advisory_enabled(store.workspace) and store.latest_baseline(phase) and \
                recovery_state(store.workspace, phase)["state"] != "PENDING":
            # the ladder is exhausted (budget, progress extensions, stall detection) and nothing is upstream: register
            # the gap with its attempt record and continue; a phase without a frozen baseline cannot feed the next one
            ref = advisory_record(store, phase, since, g, cycles, budget, extension, stuck)
            g = {**g, "decision": "ADVISORY_CONTINUE", "reason": f"{g['reason']}; registered for human review",
                 "advisory_ref": str(ref.relative_to(store.workspace))}
    if extension is not None:
        g = {**g, "progress_extension": extension}
        if extension["progress"]:
            label = ("verified progress" if (evidence_policy or native_mode)
                     else f"progress extension {extension['cycle']}/{extension['of']}")
            if g["decision"] == "BLOCKED":
                g = {**g, "decision": "REWORK", "reason": f"{g['reason']} ({label})"}
            emit("workflow", "INFO", f"{phase} {label}: {extension['why']}", phase=phase)
    _state(store.workspace, phase, {"step": "route", "gate": g})
    if g["decision"] == "BLOCKED":
        emit("workflow", "WARN", f"{phase} rework budget exhausted -> BLOCKED", phase=phase)
        return 1
    if g["decision"] in {"ADVISORY_CONTINUE", "PARTIAL_INSPECTION_REVIEW", "NATIVE_PROCESS_REVIEW"}:
        emit("workflow", "WARN", f"{phase} ladder exhausted -> {g['decision']}", phase=phase)
        return 1  # the failure path's advisory node reviews the deviation
    return 0


def completed_inspection_loops(visits, phase="SWE.1"):
    """Count author/fix visits that actually produced a completed independent inspection."""
    frozen, completed = False, 0
    for visit in visits:
        step = visit.get("step")
        if step == "author":
            frozen = str(visit.get("result", "")).startswith("FROZEN")
        elif step == "inspect":
            reason = str((visit.get("gate") or {}).get("reason", ""))
            settled = reason.startswith(f"INS-{phase}-") or (phase == "SWE.1" and reason == "PARTIAL_INSPECTION_GAPS")
            if frozen and visit.get("agent_ok") and settled:
                completed += 1
                frozen = False
    return completed


def partial_route(store, gate, *, limit, stuck=None, refused=False):
    from . import defects

    ws = store.workspace
    visits = [json.loads(line) for line in _epoch_lines(ws, partial.PHASE, store.budget_start())]
    latest = next((visit for visit in reversed(visits) if visit.get("step") in ("author", "inspect")), {})
    completed = completed_inspection_loops(visits)
    if process_acceptance.selected(ws):
        return _process_acceptance_route(store, gate, latest, completed, limit, stuck, refused)
    terminal = partial.terminal_scope(partial.manifest_for(ws))
    from .recovery_context import selected
    editorial_stop = (selected(partial.manifest_for(ws)) and stuck and stuck[0] == swe1_progress.NO_PROGRESS
                      and latest.get("gate", {}).get("reason") == "PARTIAL_INSPECTION_GAPS")
    if (latest.get("step") != "inspect" or not latest.get("agent_ok") or latest.get("agent_status") != "PASS"
            or latest.get("gate", {}).get("reason") != "PARTIAL_INSPECTION_GAPS"
            or (stuck and not editorial_stop) or refused or completed < limit or defects.open_from(ws, partial.PHASE)
            or (not terminal and recovery_state(ws, partial.PHASE)["state"] == "PENDING")
            or store.gate(partial.PHASE)["decision"] != "PASS"):
        if selected(partial.manifest_for(ws)) and latest.get("step") == "inspect" and completed:
            last = store.inspections(partial.PHASE)
            if last:
                limit_receipt = {"completed": completed, "limit": completed,
                                 "inspection_sha256": partial.digest(last[-1]), "terminal_hold": gate["reason"]}
                report = partial.assess(store, loop_limit=limit_receipt)
                partial.report_hold(store, {**report, "route_reason": gate["reason"],
                                            "inspection_loops_completed": completed})
                return {**gate, "partial_loop_limit": limit_receipt, "partial_status": report["status"]}
        partial.report_hold(store, {**partial.assess(store, loop_limit={}), "route_reason": gate["reason"],
                                    "inspection_loops_completed": completed})
        return gate
    inspections = store.inspections(partial.PHASE)
    loop_limit = {"completed": completed, "limit": limit, "inspection_sha256": partial.digest(inspections[-1])}
    report = partial.assess(store, loop_limit=loop_limit)
    if report["status"] not in ("ELIGIBLE", "REVIEW_REQUIRED"):
        partial.report_hold(store, {**report, "route_reason": gate["reason"]})
        return {**gate, "partial_loop_limit": loop_limit, "partial_status": report["status"]}
    return {**gate, "decision": "PARTIAL_INSPECTION_REVIEW", "partial_status": report["status"],
            "partial_loop_limit": loop_limit}


def _process_acceptance_route(store, gate, latest, completed, limit, stuck, refused):
    from . import defects

    ws = store.workspace
    inspections = store.inspections(partial.PHASE)
    last = inspections[-1] if inspections else {}
    native = latest.get("gate") or {}
    quality_stall = stuck and stuck[0] in {swe1_progress.RECURRING, swe1_progress.NO_PROGRESS}
    stop = None
    if (last and latest.get("step") == "inspect" and latest.get("agent_ok")
            and latest.get("agent_status") in {"PASS", "REWORK"}
            and native.get("reason") in {last["inspection_id"], "PARTIAL_INSPECTION_GAPS"}
            and str(latest.get("ts", "")) >= last.get("recorded_at", "")
            and not refused and (not stuck or quality_stall) and completed > 0
            and (quality_stall or completed >= limit) and not defects.open_from(ws, partial.PHASE)):
        stop = {"completed": completed, "limit": completed if quality_stall else limit,
                "inspection_sha256": partial.digest(last), "reason": gate["reason"],
                "reason_code": "NO_VERIFIED_PROGRESS" if quality_stall else "QUALITY_REWORK_EXHAUSTED"}
    report = process_acceptance.assess(store, stop=stop)
    if report["status"] in {"ELIGIBLE", process_acceptance.MANUAL}:
        return {**gate, "decision": "PARTIAL_INSPECTION_REVIEW", "partial_status": report["status"],
                "partial_loop_limit": stop}
    if not stop:
        report = {**report, "status": "HOLD", "reason": "QUALITY_STOP_NOT_VERIFIED"}
    partial.report_hold(store, {**report, "route_reason": gate["reason"]})
    return {**gate, "partial_status": report["status"], **({"partial_loop_limit": stop} if stop else {})}


def _step_process_acceptance(store, phase, gate):
    ws = store.workspace
    report = process_acceptance.assess(store, stop=gate.get("partial_loop_limit"))
    with partial.database(create=True) as con:
        manifest = partial.manifest_for(ws)
        if report["status"] not in {"ELIGIBLE", process_acceptance.MANUAL}:
            partial.report_hold(store, report)
            return 1
        policy = manifest[process_acceptance.MARKER]
        if process_acceptance.settings(con, manifest, policy) != report["settings"]:
            # The operator may have changed the setting between routing and handoff.
            current = process_acceptance.settings(con, manifest, policy)
            report = process_acceptance.assess(store, stop=gate.get("partial_loop_limit"), policy=policy, opts=current)
        if report["status"] != "ELIGIBLE":
            partial.report_hold(store, report)
            if report["status"] == process_acceptance.MANUAL:
                _state(ws, phase, {"step": "partial", "decision": process_acceptance.MANUAL,
                                   "evidence_sha256": report["evidence_sha256"]})
            return 1
        if not partial.has_continuation(ws):
            since = store.budget_start()
            cycles = _count(ws, phase, "route", since)
            advisory_record(store, phase, since, gate, cycles, gate["max_rework_cycles"], None, None, report)
            _state(ws, phase, {"step": "partial", "decision": process_acceptance.WITH_FINDINGS,
                               "evidence_sha256": report["evidence_sha256"]})
    return 0


def _step_partial_advisory(store, phase, gate):
    from ..lrtx.structured import record
    from . import defects

    # Publish the request before opening a bounded operator review window. No model runs here.
    report = partial.assess(store)
    window_path = None
    if report["status"] == "REVIEW_REQUIRED":
        window_path = record(store.workspace, "SWE.1/partial-review-window.json",
                             {"expires_at": (datetime.now(UTC) + timedelta(seconds=300)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    deadline = time.monotonic() + 300
    try:
        while report["status"] == "REVIEW_REQUIRED" and time.monotonic() < deadline:
            time.sleep(2)
            report = partial.assess(store)
    finally:
        if window_path:
            window_path.unlink(missing_ok=True)
    if (report["status"] != "ELIGIBLE" or defects.open_from(store.workspace, phase)
            or (report.get("mode") != "SWE1_TERMINAL" and recovery_state(store.workspace, phase)["state"] == "PENDING")):
        partial.report_hold(store, report)
        return 1
    since = store.budget_start()
    cycles = _count(store.workspace, phase, "route", since)
    with partial.database(create=True) as con:
        if partial.config(con, partial.manifest_for(store.workspace)) != report["settings"]:
            partial.report_hold(store, {**report, "status": "HOLD", "reason": "SETTINGS_CHANGED_DURING_DISPATCH"})
            return 1
        advisory_record(store, phase, since, gate, cycles, gate["max_rework_cycles"], None, None, report)
        outcome = "PASS_WITH_OPEN_FINDINGS" if report.get("mode") == "SWE1_TERMINAL" else "CONTINUED_WITH_GAPS"
        _state(store.workspace, phase, {"step": "partial", "decision": outcome, "evidence_sha256": report["evidence_sha256"]})
    return 0


def step_advisory(store: Store, phase: str) -> int:
    """Advisory node on the route's failure path: exit 0 (continue to the next phase) only right after this phase's
    route recorded ADVISORY_CONTINUE; otherwise 1, the existing upstream/finalize chain."""
    routes = [json.loads(x) for x in _epoch_lines(store.workspace, phase, store.budget_start()) if '"step": "route"' in x]
    gate = routes[-1].get("gate", {}) if routes else {}
    if native.selected(store.workspace, phase) and gate.get("decision") == "NATIVE_PROCESS_REVIEW":
        report = native.verified(store.workspace, phase)
        if report.get("status") not in {process_acceptance.WITH_FINDINGS, process_acceptance.MANUAL}:
            report = native.settle(store, phase, gate["process_stop"])
        held = report["status"] not in {process_acceptance.WITH_FINDINGS, process_acceptance.MANUAL}
        _state(store.workspace, phase, {"step": "partial", "decision": report["status"],
                                       "evidence_sha256": report["evidence_sha256"],
                                       **({"gate": {"decision": "BLOCKED",
                                                    "reason": report["reason"] or report["status"]}} if held else {})})
        return 0 if report["status"] == process_acceptance.WITH_FINDINGS else 1
    if phase == partial.PHASE and gate.get("decision") == "PARTIAL_INSPECTION_REVIEW":
        if process_acceptance.selected(store.workspace):
            return _step_process_acceptance(store, phase, gate)
        return _step_partial_advisory(store, phase, gate)
    return 0 if gate.get("decision") == "ADVISORY_CONTINUE" else 1


def step_upstream(store: Store, target: str) -> int:
    """Shared chain node `upstream_sweN` (ADR-0008): exit 0 routes the run to the owner of `target` when an OPEN
    defect targets it and the run's upstream-loop budget remains; otherwise fall through (next target / finalize)."""
    from . import defects

    taken = defects.take_upstream(store.workspace, target)
    _state(store.workspace, target, {"step": "upstream", "result": "LOOP" if taken else "NONE",
                                     "defects": [d["id"] for d in taken], "loops_used": defects.loops_used(
                                         store.workspace), "loop_budget": defects.loop_budget(store.workspace)})
    if taken:
        emit("workflow", "WARN", f"upstream loop to {target}: {', '.join(d['id'] for d in taken)}", phase=target)
    print(json.dumps({"target": target, "defects": [d["id"] for d in taken]}))
    return 0 if taken else 1


def step_triage(store: Store, target: str) -> int:
    """`swe{k}_triage_gate` (ADR-0008 L12): exit 0 -> the owner's fix step (some defect accepted, or the triage left
    the owner's baseline changed); exit 1 -> return chain: every defect was rejected, nothing is re-frozen."""
    from . import defects

    overruled = []
    if target == "SWE.2":  # CAPA-137: the owner's own compile check decides before a rejection is accepted (the
        # contract structure checks already gate every SWE.2 freeze; the compile was the check SWE.2 did not apply)
        from ..assurance import register_contract as RC
        from ..layer import layer_of, register_contract_enabled

        if register_contract_enabled(store.workspace):
            overruled = defects.overrule_rejections(store.workspace, target, RC.swe2_compile_findings(
                store.workspace, layer_of(store.workspace)))
    back = defects.rejected_loop_return(store.workspace)
    bl = store.latest_baseline(target)
    intact = bl is not None and store.stale_reason(target, bl) is None
    decision = "RETURN" if back and intact else "FIX"
    _state(store.workspace, target, {"step": "triage", "result": decision, "return_to": back if decision == "RETURN"
                                     else None, "baseline_intact": intact}
           | ({"overruled": [d["id"] for d in overruled]} if overruled else {}))
    if decision == "RETURN":
        emit("workflow", "WARN", f"{target} rejected every routed defect: returning to {back} without a cascade",
             phase=target)
    print(json.dumps({"target": target, "decision": decision, "return_to": back}))
    return 1 if decision == "RETURN" else 0


def step_return(store: Store, phase: str) -> int:
    """Return chain node `return_sweN`: exit 0 routes back to phase N's rework entry when the latest loop was
    rejected in full and N reported it; otherwise fall through (next phase / finalize)."""
    from . import defects

    back = defects.rejected_loop_return(store.workspace)
    if back == phase:
        _state(store.workspace, phase, {"step": "return", "result": "RESUME"})
    print(json.dumps({"phase": phase, "resume": back == phase}))
    return 0 if back == phase else 1


def step_verify(store: Store, phase: str, check: str) -> int:
    if check == "provided_code_claim":
        from .provided_early_code import claim

        if phase != "SWE.3":
            raise ValueError("EARLY_PROVIDED_CODE_OWNER_INVALID")
        ids = claim(store.workspace)
        _state(store.workspace, phase, {"step": "verify", "check": check, "claimed": ids})
        print(json.dumps({"claimed": ids, "owner": phase, "inherited_verdict": False}))
        return 0
    if check in ("delivery_inject", "delivery_check", "delivery"):  # feature 008 brownfield nodes
        from ..brownfield import gates as BG

        return BG.run(store, phase, check, _state, fail_code)
    if check == "hal_guideline":
        from .guideline import check_workspace
        from .implementation import check_implementation
        from .regmap import check_regmap

        rep = check_workspace(store.workspace)
        reg = check_regmap(store.workspace)  # register definitions vs RM0486 inputs (SWE3-08)
        imp = check_implementation(store.workspace)  # allocated design really implemented (SWE3-09)
        out = store.workspace / "verification" / "static" / "hal_guideline_conformance.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(pretty_json(rep))
        (out.parent / "register_map_conformance.json").write_text(pretty_json(reg))
        (out.parent / "implementation_completeness.json").write_text(pretty_json(imp))
        from .misra_matrix import build as misra_matrix

        misra_matrix(store.workspace)  # coverage record (not compliance) for the release policy
        verdict = "PASS" if rep["verdict"] == reg["verdict"] == imp["verdict"] == "PASS" else "FAIL"
        _state(store.workspace, phase, {"step": "verify", "check": check, "verdict": verdict,
                                        "violations": len(rep["violations"]),
                                        "register_map_findings": len(reg["major_findings"]),
                                        "implementation_findings": len(imp["major_findings"])})
        emit("workflow", "INFO" if verdict == "PASS" else "WARN",
             f"{phase} HAL guideline verification {rep['verdict']} violations={len(rep['violations'])}; "
             f"register map {reg['verdict']}; implementation {imp['verdict']}", phase=phase)
        print(json.dumps({"verdict": verdict, "violations": len(rep["violations"]),
                          "register_map_findings": reg["major_findings"][:10],
                          "implementation_findings": imp["major_findings"][:10],
                          "report": "verification/static/hal_guideline_conformance.json"}))
        return 0 if verdict == "PASS" else fail_code(store.workspace, phase, "verify")
    print(json.dumps({"error": f"unknown check {check}"}))
    return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", type=Path, default=Path("."))
    ap.add_argument("--phase", required=True, choices=[f"SWE.{i}" for i in range(1, 7)])
    ap.add_argument("--step", required=True,
                    choices=["author", "inspect", "route", "verify", "upstream", "triage", "return", "advisory",
                             "partial-pilot-boundary", "demo-snapshot", "demo-repair", "editorial-check", "editorial-freeze"])
    ap.add_argument("--check", default="")
    a = ap.parse_args(argv)
    store = Store(a.workspace.resolve())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _run_step(store, a)
    # r56: Fabro keeps only the first ~200 characters of the output in its failure signature, so the marker that
    # makes each failed execution distinct must come FIRST (a trailing marker was cut off on long outputs).
    if rc != 0:
        print(cycle_marker(store.workspace))
    sys.stdout.write(buf.getvalue())
    return rc


def _run_step(store: Store, a: argparse.Namespace) -> int:
    try:
        if a.step == "demo-repair":
            from ..development_demonstration import repair_route

            return repair_route(store, a.phase)
        if a.step == "demo-snapshot":
            from ..development_demonstration import snapshot

            print(json.dumps(snapshot(store, a.phase)))
            return 0
        if a.step == "editorial-check":
            from ..lrtx.phase_editorial_repair import next_finding

            return 0 if next_finding(store.workspace, a.phase) else 1
        if a.step == "editorial-freeze":
            reply = store.workspace / ".forge-run" / "lrtx" / a.phase / "reply.json"
            return step_author(store, a.phase, reply.read_text() if reply.is_file() else "")
        if a.step == "author":
            rc = step_author(store, a.phase, sys.stdin.read())
        elif a.step == "inspect":
            rc = step_inspect(store, a.phase, sys.stdin.read())
        elif a.step == "route":
            rc = step_route(store, a.phase)
        elif a.step == "upstream":
            rc = step_upstream(store, a.phase)
        elif a.step == "advisory":
            rc = step_advisory(store, a.phase)
        elif a.step == "partial-pilot-boundary":
            rc = int(partial.has_continuation(store.workspace))
        elif a.step == "triage":
            rc = step_triage(store, a.phase)
        elif a.step == "return":
            rc = step_return(store, a.phase)
        else:
            rc = step_verify(store, a.phase, a.check)
    except Exception as exc:  # noqa: BLE001 - any gate error is a failed (never passed) gate
        print(json.dumps({"gate_error": type(exc).__name__, "detail": str(exc)[:200]}))
        rc = 3
    return rc


def cycle_marker(ws: Path) -> str:
    """Distinct, digit-free text per failed gate execution. Fabro 0.362's deterministic failure-cycle breaker
    hashes node|category|output with digits normalised and kills the run at the 3rd identical signature; our
    rework loop is bounded by the route gate (authored maximum), so each cycle must not look identical."""
    log = ws / ".forge-run" / "gates" / "gate-log.jsonl"
    n = len(log.read_text().splitlines()) if log.is_file() else 0
    return "gate execution " + "".join(chr(ord("a") + int(d)) for d in str(n))


if __name__ == "__main__":
    raise SystemExit(main())
