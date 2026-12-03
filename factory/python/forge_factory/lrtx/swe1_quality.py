"""Feature 018: two-phase SWE.1 inspection, phase 1 - each requirement inspected and reworked on its own.

Owner 2026-11-09: "for the inspection, i want the inspector and rework be divided in 2 phases, one in which the
inspection and rework cycle will be done requirement per requirement without modifying others, and after that
inspector and rework phase for the complete set", following docs/SWE1-REQUIREMENTS-QUALITY-GUIDELINE.md.

Phase 1 runs between the SWE.1 author and its freeze gate (graph nodes swe1_iq_inspect -> swe1_iq_check ->
swe1_iq_rework -> swe1_iq_inspect ...):
  iq-inspect  the inspector judges every requirement whose current content has no verdict, alone, against IQ-01..12
  iq-check    exit 0 while a requirement needs rework (BLOCKING/CORRECTABLE, author-made, rounds left)
  iq-rework   the author rewrites only a flagged requirement; code splices it into its task answer, so every other
              requirement stays byte-identical (swe1.replace_requirement)
A requirement that still has findings when its rounds are used, whose rework makes no change or is invalid, or that
the factory generates (budgets) is carried to the set phase (owner decision 2026-11-09). Phase 1 never blocks SWE.1
and records no inspection: the route gate's rework cycles are untouched. No prompt or reasoning is stored.

Feature 020 (T023, research R6): for a functional-level order the packet wording, the sources, the rework schema and
validators and the splice come from `swe1_functional.py`; the criteria file is the same. Functional rework
requires a short author response for each finding and independent reinspection before the next repair.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from ..common import REPO_ROOT, canonical_json, sha256_bytes, sha256_file, utc_now
from . import structured as S
from . import swe1_rework_progress as RP
from . import visit as V

CHECKLIST = "config/factory/swe1-requirements-quality.yaml"  # not under the protected factory/checklists/** (CRE)
INSPECT = "SWE.1/phase1"  # visit state and verdict checkpoints of the inspector step
REWORK = "SWE.1/phase1-rework"  # visit state and answer checkpoints of the author step
STATE = "SWE.1/phase1/state.json"
SUMMARY = "SWE.1/phase1/summary.json"
VERDICTS = "SWE.1/phase1/verdicts.jsonl"
REWORKS = "SWE.1/phase1/reworks.jsonl"
MAX_CALLS = 1_000_000  # owner 2026-11-09: limits very high; rounds per requirement bound the phase
# The live trial profile's file is checksum-bound into guardian history, so it is switched on here (code-side pin).
PINNED_PROFILES = frozenset({"local-rtx-v2-omniverse2-ornith-think-afo-finite-review-20261104"})


def enabled(profile: dict | None) -> bool:
    """The two-phase inspection is on for a profile that asks for it, or for a pinned profile."""
    if not profile:
        return False
    return bool((profile.get("structured") or {}).get("two_phase_inspection")) or profile.get("id") in PINNED_PROFILES


def quality_checklist(root: Path | None = None) -> dict:
    """The versioned IQ/SQ criteria, refused when they no longer match the pinned guideline."""
    root = Path(root or REPO_ROOT)
    doc = yaml.safe_load((root / CHECKLIST).read_text())
    if doc.get("schema") != "forge-c/swe1-quality-checklist/1":
        raise ValueError("QUALITY_CHECKLIST_SCHEMA")
    if sha256_file(root / doc["guideline"]["path"]) != doc["guideline"]["sha256"]:
        raise ValueError("QUALITY_GUIDELINE_CHANGED")
    if [i["id"] for i in doc["individual"]] != [f"IQ-{n:02d}" for n in range(1, 13)] or \
            [i["id"] for i in doc["set"]] != [f"SQ-{n:02d}" for n in range(1, 11)]:
        raise ValueError("QUALITY_CHECKLIST_IDS")
    return doc


def verdict_schema(swr: str) -> dict:
    """contracts/individual-verdict.schema.json for one requirement."""
    return {"type": "object", "additionalProperties": False, "required": ["requirement_id", "findings"],
            "properties": {"requirement_id": {"type": "string", "enum": [swr]},
                           "findings": {"type": "array", "maxItems": 24, "items": {
                               "type": "object", "additionalProperties": False,
                               "required": ["quality_id", "severity", "evidence", "required_action",
                                            "input_uncertainty"],
                               "properties": {
                                   "quality_id": {"type": "string", "enum": [f"IQ-{n:02d}" for n in range(1, 13)]},
                                   "severity": {"type": "string", "enum": ["BLOCKING", "CORRECTABLE", "EDITORIAL", "N/A"]},
                                   "evidence": {"type": "string", "minLength": 1, "maxLength": 400},
                                   "required_action": {"type": "string", "maxLength": 300},
                                   "input_uncertainty": {"type": "boolean"}}}}}}


def needs_rework(finding: dict, cl: dict | None = None) -> bool:
    sev = (cl or {}).get("rework_severities") or ["BLOCKING", "CORRECTABLE"]
    return finding.get("severity") in sev and not finding.get("input_uncertainty")


def finding_text(f: dict) -> str:
    return f"{f['quality_id']} ({f['severity']}): {f['evidence']} -> {f.get('required_action') or 'resolve'}"


def _functional(ws: Path):
    """Feature 020: the functional author module for a functional-level order, None for every other order."""
    from ..governance.level import FUNCTIONAL, of_workspace

    if of_workspace(ws) != FUNCTIONAL:
        return None
    from . import swe1_functional

    return swe1_functional


# ---- the set under inspection ---------------------------------------------------------------------------------------
def requirements(ws: Path) -> list[dict]:
    """Every requirement of the assembled set: swr, task, key, obj, sha (canonical object), generated (budgets)."""
    from . import swe1

    ws = Path(ws)
    amap = json.loads((ws / ".forge-run/lrtx/SWE.1/assembly.json").read_text())
    docs: dict[str, dict] = {}
    budget = None
    out = []
    for swr, ref in amap["swr"].items():
        task, key = ref["task"], ref["key"]
        if task in V.NOT_AUTHORED:
            if budget is None:
                budget = {r["key"]: r for r in swe1.budget_requirements(ws, swe1.system_name(ws))}
            obj, generated = budget.get(key), True
        else:
            if task not in docs:
                docs[task] = json.loads(V._ckpt(ws, "SWE.1", task).read_text())["doc"]
            obj, generated = next((r for r in docs[task]["requirements"] if r["key"] == key), None), False
        if obj is None:
            raise ValueError(f"PHASE1_REQUIREMENT_MISSING:{swr}:{task}:{key}")
        out.append({"swr": swr, "task": task, "key": key, "obj": obj, "generated": generated,
                    "sha": sha256_bytes(canonical_json(obj)), "siblings": [r for r in (docs.get(task) or {}).get(
                        "requirements", []) if r["key"] != key]})
    return out


def _tk(ref: dict) -> str:
    return f"{ref['task']}|{ref['key']}"


def _author_passed(ws: Path) -> bool:
    p = Path(ws) / ".forge-run/lrtx/SWE.1/reply.json"
    return p.is_file() and json.loads(p.read_text()).get("status") == "PASS"


def _state(ws: Path) -> dict:
    """Per-requirement rounds of the current author result (epoch = the author's last finished visit): a new author
    visit (set rework) starts new rounds; verdicts stay keyed by requirement content and are never repeated."""
    p = Path(ws) / ".forge-run/lrtx" / STATE
    epoch = V.last_finished(ws, "SWE.1")
    st = json.loads(p.read_text()) if p.is_file() else None
    if not st or st.get("epoch") != epoch:
        st = {"schema": "forge-c/swe1-phase1-state/1", "epoch": epoch, "keys": {}}
    return st


def _save_state(ws: Path, st: dict) -> None:
    S.record(ws, STATE, st)


def _lines(ws: Path, rel: str) -> list[dict]:
    p = Path(ws) / ".forge-run/lrtx" / rel
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.is_file() else []


def _append(ws: Path, rel: str, rec: dict) -> None:
    p = Path(ws) / ".forge-run/lrtx" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


def verdicts(ws: Path) -> dict[tuple[str, str], dict]:
    """(task|key, content sha) -> the verdict of that requirement content (the latest recorded)."""
    return {(v["tk"], v["sha"]): v for v in _lines(ws, VERDICTS)}


def reply(ws: Path, step: str, status: str, issues: list[str]) -> dict:
    doc = {"status": status, "artifacts": [], "issues": [i[:V.ISSUE_MAX] for i in issues[:20]],
           "next_action": "next" if status != "CONTINUE" else "continue"}
    S.record(ws, f"SWE.1/{step}-reply.json", doc)
    return doc


# ---- packets -------------------------------------------------------------------------------------------------------
def _contexts(ws: Path) -> dict[str, list[dict]]:
    """task -> the reference-manual sources its requirements cite (register section; functional chapter)."""
    from . import swe1

    ws = Path(ws)
    if (F := _functional(ws)) is not None:  # feature 020: the bounded sources of the functional tasks
        return F.contexts(ws)
    out: dict[str, list[dict]] = {}
    try:
        for g in swe1.groups(swe1.inventory(ws)):
            out[f"requirements:{g['id']}"] = [S.source(ws, g["file"])]
    except (ValueError, OSError, KeyError):  # judged from its own text and the scope when no source loads
        out = {}
    secs = swe1._section_files(ws) if (ws / "inputs/index.md").is_file() else {}
    from ..layer import profile

    try:
        chapter = str(profile(ws)["rm"]["chapter"])
        func = [n for n, s in secs.items() if n.startswith(chapter + ".") and "functional" in s["title"].lower()]
        out["requirements:crosscutting"] = [S.source(ws, secs[n]["file"], max_chars=swe1.FUNCTIONAL_SOURCE_MAX_CHARS)
                                            for n in func[:1]]
    except Exception:  # noqa: BLE001
        out.setdefault("requirements:crosscutting", [])
    return out


def _scope_text(ws: Path) -> str:
    m = json.loads((Path(ws) / ".forge-run/manifest.json").read_text())
    return " | ".join(m.get("scope") or [])


# WO-F014-SWE1-WWDGL-20261109-L44E (SWR-017): the register-field convention made the inspector ask a cross-cutting
# requirement to name WWDG_SR.EWIF; the consistency rule then refused the rework (a cross-cutting requirement may not act
# on a register a register task covers), so the requirement could never converge.
CROSSCUT_CONVENTION = ("this is a cross-cutting requirement (reset/startup behaviour, failure handling, rules for all "
                       "functions): it states a rule over the driver and must NOT name a register field that a register "
                       "task covers - never ask it to name one.")


def iq_packet(ws: Path, ref: dict, model: str, sources: list[dict], findings=None, previous=None, *,
              comparison: dict | None = None) -> dict:
    from ..workflow import prompts
    from . import review as R
    from . import swe1

    cl = quality_checklist()
    if (F := _functional(ws)) is not None:  # feature 020: functional wording, same criteria and verdict schema
        instr, artifacts, schema = F.iq_instructions(ws, ref), _iq_artifacts(ref), verdict_schema(ref["swr"])
        if comparison is not None:
            instr += " " + RP.INSTRUCTIONS
            artifacts.append(RP.artifact(comparison))
            schema = RP.schema(schema, comparison)
        return S.packet(phase="SWE.1", task=f"iq:{ref['task']}:{ref['key']}", role="swe1-inspector",
                        instructions=instr, sources=sources, artifacts=artifacts,
                        criteria=[f"{i['id']} {i['property']}: {i['criterion']}" for i in cl["individual"]],
                        output_schema=schema, model=model, findings=findings, previous=previous,
                        output_reserve=4096, assessment_workspace=Path(ws), sampling=R.inspector_sampling(ws, model))
    sysname = swe1.system_name(ws)
    instr = (f"Judge ONE software requirement of the {sysname} on its own against the individual quality criteria "
             "IQ-01..IQ-12 (Forge-C SWE.1 requirements quality guideline). The requirement is the CURRENT ARTIFACT "
             f"'requirement' ({ref['swr']}); the CURRENT ARTIFACT 'task_requirements' lists the other requirements of "
             "the same author task as read-only context for IQ-09 consistency - never judge them. Judge the "
             "statement, its source_page citation, its verification and its effects against the provided reference-"
             "manual source and the work-order scope. Report a finding only for a real defect of this requirement: "
             "quality_id, severity (BLOCKING: unsupported or invented behaviour, contradiction, unverifiable mandatory "
             "behaviour, missing critical source; CORRECTABLE: resolvable from the provided inputs, e.g. imprecision, "
             "combined obligations, ambiguous term; EDITORIAL: no technical change; N/A: the property does not apply, "
             "give the reason), evidence quoting the requirement or the source, required_action, and "
             "input_uncertainty true when the defect is a missing or contradictory input rather than the author's. "
             "A requirement without defects has an empty findings list. Project conventions (not defects): EARS with "
             f"exactly one 'shall' and the subject 'the {sysname}'; source_page is the RM0486 page of the cited fact; "
             + (CROSSCUT_CONVENTION if ref["task"] == "requirements:crosscutting" else
                "requirements of a header-only LL driver name register fields as REGISTER.FIELD.")
             + " Work-order scope: " + _scope_text(ws))
    if R.out_of_context(ws):
        instr += " " + prompts.OUT_OF_CONTEXT_NOTE
    art = [{"path": "lrtx:requirement", "text": json.dumps(ref["obj"], indent=1, sort_keys=True)},
           {"path": "lrtx:task_requirements",
            "text": "\n".join(f"- [{r['key']}] {r['statement']}" for r in ref["siblings"]) or "(none)"}]
    for a in art:
        a["sha256"] = sha256_bytes(a["text"].encode())
    crit = [f"{i['id']} {i['property']}: {i['criterion']}" for i in cl["individual"]]
    return S.packet(phase="SWE.1", task=f"iq:{ref['task']}:{ref['key']}", role="swe1-inspector", instructions=instr,
                    sources=sources, artifacts=art, criteria=crit, output_schema=verdict_schema(ref["swr"]),
                    model=model, findings=findings, previous=previous, output_reserve=4096,
                    assessment_workspace=Path(ws), sampling=R.inspector_sampling(ws, model))


def _iq_artifacts(ref: dict) -> list[dict]:
    art = [{"path": "lrtx:requirement", "text": json.dumps(ref["obj"], indent=1, sort_keys=True)},
           {"path": "lrtx:task_requirements",
            "text": "\n".join(f"- [{r['key']}] {r['statement']}" for r in ref["siblings"]) or "(none)"}]
    for a in art:
        a["sha256"] = sha256_bytes(a["text"].encode())
    return art


def validate_iq(doc: dict, ref: dict) -> list[str]:
    out = []
    if doc.get("requirement_id") != ref["swr"]:
        out.append(f"requirement_id must be {ref['swr']}")
    for i, f in enumerate(doc.get("findings") or []):
        if f.get("severity") == "N/A" and not str(f.get("evidence") or "").strip():
            out.append(f"findings[{i}]: N/A needs the reason in evidence")
        if needs_rework(f) and not str(f.get("required_action") or "").strip():
            out.append(f"findings[{i}]: a {f['severity']} finding states the required_action")
    return out


def _rework_schema(schema: dict, labels: list[str]) -> dict:
    notes = dict.fromkeys(labels, {"type": "string", "minLength": 1, "maxLength": 120, "pattern": r"\S"})
    checks = {"type": "object", "additionalProperties": False, "required": labels, "properties": notes}
    return {**schema, "required": [*schema["required"], "finding_checks"],
            "properties": {**schema["properties"], "finding_checks": checks}}


def rework_packet(ws: Path, ref: dict, model: str, sources: list[dict], fixes: list[str], findings=None,
                  previous=None) -> dict:
    from . import swe1

    if (F := _functional(ws)) is not None:  # feature 020: the functional requirement schema and rules
        labels = [f"F{i}" for i in range(1, len(fixes) + 1)]
        numbered = [f"{label}: {fix}" for label, fix in zip(labels, fixes, strict=True)]
        checklist = (
            " Apply the finding repair checklist to each numbered finding. "
            "In finding_checks, give one short description per label of the concrete change in requirement "
            "and its source or verification evidence. Complete every entry before submitting this repair."
        )
        return S.packet(phase="SWE.1", task=f"iqfix:{ref['task']}:{ref['key']}", role="swe1-author",
                        instructions=F.rework_instructions(ws, ref, numbered) + checklist,
                        sources=[*sources, S.source(REPO_ROOT, F.FINDING_REPAIR_REFERENCE)],
                        artifacts=_iq_artifacts(ref),
                        criteria=["only this requirement, same key", "every finding resolved", "EARS, one 'shall'",
                                  "functional level: no register-level vocabulary"],
                        output_schema=_rework_schema(F.rework_schema(ws), labels), model=model,
                        findings=findings, previous=previous, with_lessons=False)
    sysname = swe1.system_name(ws)
    req = swe1._req_schema(ws)
    obl = swe1.owner_obligations(ws)
    if obl is not None:
        ids = [o["id"] for o in obl["obligations"]]
        req = {**req, "required": req["required"] + ["obligations"],
               "properties": {**req["properties"], "obligations": {"type": "array", "items": {"type": "string",
                                                                                               "enum": ids}}}}
    schema = {"type": "object", "additionalProperties": False, "required": ["requirement"],
              "properties": {"requirement": req}}
    instr = (f"Rework ONE software requirement of the {sysname}: the CURRENT ARTIFACT 'requirement' (key "
             f"'{ref['key']}', task {ref['task']}). Resolve exactly the inspection findings below and nothing else; "
             f"keep the key '{ref['key']}'. Answer only this requirement as `requirement`; the other requirements of "
             "the task (CURRENT ARTIFACT 'task_requirements', read-only) stay as they are and are not part of your "
             "answer, so never move their content into this one. Each statement uses EARS (The/When/While/Where/"
             f"If..then), exactly one 'shall', the subject 'the {sysname}', and ends with a period; name fields as "
             "REGISTER.FIELD; source_page is the RM0486 page of the cited fact; verification states the test and its "
             "pass criterion ('... passes when ...'); " + swe1.effect_rule(ws) + " Author rules: " + swe1.REGISTER_RULES
             + (" " + CROSSCUT_CONVENTION.replace("never ask it to name one", "do not add one")
                if ref["task"] == "requirements:crosscutting" else "")
             + " INSPECTION FINDINGS TO RESOLVE: " + " | ".join(fixes) + " Work-order scope: " + _scope_text(ws))
    art = [{"path": "lrtx:requirement", "text": json.dumps(ref["obj"], indent=1, sort_keys=True)},
           {"path": "lrtx:task_requirements",
            "text": "\n".join(f"- [{r['key']}] {r['statement']}" for r in ref["siblings"]) or "(none)"}]
    for a in art:
        a["sha256"] = sha256_bytes(a["text"].encode())
    return S.packet(phase="SWE.1", task=f"iqfix:{ref['task']}:{ref['key']}", role="swe1-author", instructions=instr,
                    sources=sources, artifacts=art,
                    criteria=["only this requirement, same key", "every finding resolved", "EARS, one 'shall'"],
                    output_schema=schema, model=model, findings=findings, previous=previous)


# ---- steps ---------------------------------------------------------------------------------------------------------
def _budget(ws: Path, phase: str, resume: bool, time_budget_s: float | None) -> dict:
    budget, _ = V.open_visit(ws, phase, resume, lambda: [], MAX_CALLS, time_budget_s)
    return budget


def _inherited_verdict(ws: Path, ref: dict, task: str, build, check) -> dict | None:
    """CAPA-209: a line retry (manifest fresh_recovery_from kind LINE_RETRY, bound to the source manifest) keeps the
    source's PASS verdict of a requirement only when the source checkpoint of the same task is VALID, answered the
    identical inspection packet (base_hash = this packet's hash: requirement, siblings, sources, criteria, model),
    still validates, and is the recorded passing verdict. Failed, missing or changed: judged again."""
    from ..brownfield.resume import source_workspace
    from ..common import state_dir

    try:
        man = json.loads((Path(ws) / ".forge-run/manifest.json").read_text())
        fresh = man.get("fresh_recovery_from") or {}
        if fresh.get("kind") != "LINE_RETRY" or fresh.get("revalidate_author_tasks") is not True:
            return None
        parent = source_workspace(fresh["work_order"])
        root = (state_dir() / "workorders").resolve()
        if (parent.resolve() == Path(ws).resolve() or not parent.resolve().is_relative_to(root)
                or sha256_file(parent / ".forge-run/manifest.json") != fresh.get("source_manifest_sha256")):
            return None
        old_v = verdicts(parent).get((_tk(ref), ref["sha"]))
        if not old_v or old_v.get("passed") is not True or old_v.get("inherited_from"):
            return None
        cand = V._ckpt(parent, INSPECT, task)
        if cand.is_symlink() or not cand.resolve().is_relative_to(parent.resolve()):
            return None
        raw = cand.read_bytes()
        old = json.loads(raw)
        base = build(None, None)
        if (old.get("task") != task or old.get("status") != "VALID" or old.get("base_hash") != base["input_hash"]
                or S.validate(old.get("doc"), base["output_schema"]) or check(old["doc"])
                or old["doc"].get("findings") != old_v.get("findings")):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {**old_v, "at": utc_now(), "inherited_from": {"source_work_order": fresh["work_order"],
                                                         "record_sha256": sha256_bytes(raw)}}


def iq_inspect(ws: Path, model: str, resume: bool = False, time_budget_s: float | None = None) -> dict:
    """Judge every requirement whose current content has no verdict yet (one structured call each)."""
    from .carry_store import CarryRefused

    ws = Path(ws)
    if not _author_passed(ws):
        return reply(ws, "iq-inspect", "PASS", ["PHASE1_SKIPPED: the SWE.1 author reply is not PASS"])
    from ..inspection.partial import Store, pin_scope

    pin_scope(Store(ws))
    st, refs, done = _state(ws), requirements(ws), verdicts(ws)
    srcs = _contexts(ws)
    target = st.get("rework_target")
    budget = _budget(ws, INSPECT, resume, time_budget_s)
    issues = []
    carry = None
    if _functional(ws):  # D36 owner rule: a requirement unchanged since the predecessor run keeps its PASS verdict
        from . import swe1_carry as C

        carry = C.verdict_carrier(ws) if C.wanted(ws) else None
    try:
        comparison = RP.context(target)
        for ref in refs:
            k = st["keys"].setdefault(_tk(ref), {"reworks": 0, "stopped": None})
            compare = comparison if target and (_tk(ref), ref["sha"]) == (target["key"], target["after"]) else None
            context_sha = sha256_bytes(canonical_json(compare)) if compare is not None else None
            accepted = done.get((_tk(ref), ref["sha"]))
            if k["stopped"] or (accepted and (compare is None
                    or (accepted.get(RP.FIELD) or {}).get("context_sha256") == context_sha)):
                continue
            sources = srcs.get(ref["task"], [])
            inherited = None
            if not target or _tk(ref) != target["key"]:
                inherited = _inherited_verdict(
                    ws, ref, f"iq:{ref['task']}:{ref['key']}:{ref['sha'][:12]}",
                    lambda fi, pr, ref=ref, sources=sources: iq_packet(ws, ref, model, sources, fi, pr),
                    lambda d, ref=ref: validate_iq(d, ref))
                if inherited is None and carry is not None and not ref["generated"]:
                    inherited = carry(ref)
            if inherited is not None:  # CAPA-209
                inherited["round"] = k["reworks"] + 1
                _append(ws, VERDICTS, inherited)
                done[(inherited["tk"], inherited["sha"])] = inherited
                continue
            packet_options = {"comparison": compare} if compare is not None else {}

            def validate(doc):
                errors = validate_iq(doc, ref)
                return errors + (RP.validate(doc, ref["obj"], compare) if compare is not None else [])

            rec = V.run_task(ws, INSPECT, f"iq:{ref['task']}:{ref['key']}:{ref['sha'][:12]}",
                             lambda fi, pr: iq_packet(ws, ref, model, sources, fi, pr, **packet_options),
                             validate, budget)
            if rec["status"] == "VALID":
                fs = rec["doc"]["findings"]
                v = {"tk": _tk(ref), "swr": ref["swr"], "task": ref["task"], "key": ref["key"], "sha": ref["sha"],
                     "round": k["reworks"] + 1, "findings": fs, "passed": not any(
                         needs_rework(f) or ("verification_criterion" in (ref.get("obj") or {}) and f.get("input_uncertainty"))
                         for f in fs),
                     "at": utc_now()}
                if compare is not None:
                    proof = rec["doc"][RP.FIELD]
                    v[RP.FIELD] = {**proof, "compared_to": target["compared_to"], "context_sha256": context_sha}
                    v["passed"] = (v["passed"] and RP.safe(proof, fs)
                                   and len(RP.closed(proof, compare)) == len(compare["requested"]))
                _append(ws, VERDICTS, v)
                done[(v["tk"], v["sha"])] = v
            elif budget.get("outage"):
                break
            else:
                k["stopped"] = "VERDICT_INVALID"
                issues.append(f"{ref['swr']}: PHASE1_VERDICT_INVALID: {(rec.get('errors') or ['?'])[0]}"[:300])
    except V.Continue as c:
        _save_state(ws, st)
        return reply(ws, "iq-inspect", "CONTINUE", [f"time box used; the next node execution resumes at {c}"])
    except CarryRefused as exc:
        _save_state(ws, st)
        return reply(ws, "iq-inspect", "FAILED", [str(exc)])
    if target and not budget.get("outage"):
        _settle_rework_target(ws, st, refs, done)
        if blocked := st.get("rework_blocked"):
            issues.append(f"PHASE1_REINSPECTION_BLOCKED:{blocked}")
    _save_state(ws, st)
    V.close_visit(budget)
    summary(ws)
    if budget.get("outage"):
        return reply(ws, "iq-inspect", "FAILED", [f"PHASE1_OUTAGE: {str(budget['outage'])[:200]}"])
    if _functional(ws):  # feature 021 FR-001: the validated requirements become findable by later runs
        from . import swe1_carry as C

        try:
            C.publish(ws)
        except Exception as exc:  # noqa: BLE001 - the store is an index; the inspection result stands without it
            issues.append(f"VALIDATED_ITEM_STORE_UNAVAILABLE: {type(exc).__name__}: {str(exc)[:120]}")
    return reply(ws, "iq-inspect", "PASS", issues)


def _latest(ws: Path, ref: dict, done: dict) -> dict | None:
    return done.get((_tk(ref), ref["sha"]))


def _repairable_findings(ref: dict, verdict: dict, partial_enabled: bool) -> tuple[list[dict], bool]:
    if "verification_criterion" in (ref.get("obj") or {}):
        rows = [f for f in verdict["findings"] if f["severity"] != "N/A" or f.get("input_uncertainty")]
        from ..inspection.partial import spacing_finding
        return rows, bool(rows) and all(spacing_finding(f, ref["obj"]["statement"]) for f in rows)
    if not verdict["passed"]:
        return [f for f in verdict["findings"] if needs_rework(f)], False
    from ..inspection.partial import spacing_finding

    if partial_enabled:
        editorial = [f for f in verdict["findings"] if spacing_finding(f, ref["obj"]["statement"])]
        return editorial, bool(editorial)
    return [], False


def _round_limit(ws: Path, checklist: dict) -> int | None:
    from ..inspection.swe1_progress import workspace_enabled

    return None if _functional(ws) and workspace_enabled(ws) else int(checklist["phase1"]["rounds"])


def _findings_by_criterion(verdict: dict, criteria: list[str], checklist: dict):
    from collections import Counter

    return Counter(f["quality_id"] for f in verdict["findings"]
                   if needs_rework(f, checklist) or (f["quality_id"] in criteria and f["severity"] != "N/A"))


def _settle_rework_target(ws: Path, state: dict, refs: list[dict], verdicts: dict) -> None:
    """Only an independent verdict for the saved replacement can release the next requirement."""
    target = state["rework_target"]
    ref = next((ref for ref in refs if _tk(ref) == target["key"] and ref["sha"] == target["after"]), None)
    verdict = _latest(ws, ref, verdicts) if ref else None
    if "previous_requirement" in target:
        _settle_comparative_rework(ws, state, target, ref, verdict)
        return
    remaining = [f for f in (verdict or {}).get("findings", [])
                 if f["quality_id"] in target["criteria"] and f["severity"] != "N/A"]
    if verdict and verdict["passed"] and not remaining:
        del state["rework_target"]
        return
    from ..inspection.partial import settings

    status = state["keys"][target["key"]]
    checklist = quality_checklist()
    limit = _round_limit(ws, checklist)
    if verdict and not status["stopped"] and _repairable_findings(ref, verdict, settings(ws)["enabled"])[0]:
        if limit is None:
            previous = verdicts.get((target["key"], target.get("compared_to", target["before"])))
            if previous:
                old = _findings_by_criterion(previous, target["criteria"], checklist)
                latest = _findings_by_criterion(verdict, target["criteria"], checklist)
                if latest < old:
                    target["resolved"] = sorted((old - latest).elements())
                    return
            status["stopped"] = "NO_VERIFIED_PROGRESS"
        elif status["reworks"] < limit:
            return
    state["rework_blocked"] = target["swr"]
    status["stopped"] = status["stopped"] or "REINSPECTION_NOT_PASSED"


def _settle_comparative_rework(ws, state, target, ref, verdict):
    """Keep the same target only after verified closure without an introduced or unproven defect."""
    from ..inspection.partial import settings

    status = state["keys"][target["key"]]
    proof = (verdict or {}).get(RP.FIELD) or {}
    comparison = RP.context(target)
    if proof.get("context_sha256") == sha256_bytes(canonical_json(comparison)) and not status["stopped"]:
        if RP.safe(proof, verdict["findings"]):
            closed = RP.closed(proof, comparison)
            pending = _repairable_findings(ref, verdict, settings(ws)["enabled"])[0]
            if closed and not pending and verdict["passed"] and len(closed) == len(comparison["requested"]):
                del state["rework_target"]
                return
            if closed and pending:
                history = target.setdefault("closed_findings", [])
                history.extend(f for f in closed if f not in history)
                return
            status["stopped"] = "NO_VERIFIED_PROGRESS"
        else:
            status["stopped"] = "REWORK_REGRESSION_OR_UNPROVEN"
    state["rework_blocked"] = target["swr"]
    status["stopped"] = status["stopped"] or "REINSPECTION_NOT_PASSED"


def pending_rework(ws: Path) -> list[dict]:
    """Return repairable requirements, restricted to the active functional repair until it is verified."""
    ws = Path(ws)
    if not _author_passed(ws) or not (ws / ".forge-run/lrtx/SWE.1/assembly.json").is_file():
        return []
    st, done = _state(ws), verdicts(ws)
    if st.get("rework_blocked"):
        return []
    from ..inspection.partial import settings

    target = st.get("rework_target")
    partial_enabled = settings(ws)["enabled"]
    rounds = _round_limit(ws, quality_checklist())
    out = []
    for ref in requirements(ws):
        key = _tk(ref)
        if target and (key != target["key"] or ref["sha"] != target["after"]):
            continue
        k = st["keys"].get(key) or {"reworks": 0, "stopped": None}
        v = _latest(ws, ref, done)
        if not v or k["stopped"] or ref["generated"] or (rounds is not None and k["reworks"] >= rounds):
            continue
        fixes, editorial = _repairable_findings(ref, v, partial_enabled)
        if fixes:
            out.append({**ref, "verdict": v, "fixes": fixes, "editorial": editorial})
    return out


def iq_rework(ws: Path, model: str, resume: bool = False, time_budget_s: float | None = None) -> dict:
    """Rework each flagged requirement alone; code splices the answer in (swe1.replace_requirement)."""
    from . import swe1

    ws = Path(ws)
    if not _author_passed(ws):
        return reply(ws, "iq-rework", "PASS", ["PHASE1_SKIPPED: the SWE.1 author reply is not PASS"])
    functional = _functional(ws)
    author = functional or swe1
    st = _state(ws)
    todo = pending_rework(ws)
    srcs = _contexts(ws)
    budget = _budget(ws, REWORK, resume, time_budget_s)
    compare_repairs = functional and _round_limit(ws, quality_checklist()) is None
    changed = 0
    try:
        for ref in todo:
            k = st["keys"].setdefault(_tk(ref), {"reworks": 0, "stopped": None})
            fixes = [finding_text(f) for f in ref["fixes"]]
            sources = srcs.get(ref["task"], [])

            def check(d, ref=ref):
                replacement = (d or {}).get("requirement")
                if compare_repairs:
                    history = (st.get("rework_target") or {}).get("repair_hashes") or []
                    if sha256_bytes(canonical_json(replacement)) in history:
                        return ["SWE1_REWORK_RETURNS_TO_PREVIOUS_VERSION"]
                if ref.get("editorial"):
                    original = ref["obj"]
                    expected = {**original, "statement": re.sub(r" {2,}", " ", original["statement"])}
                    if replacement != expected:
                        return ["EDITORIAL_REWORK_REQUIRES_EXACT_SPACING_ONLY_CHANGE"]
                errs, _state_ = author.splice(ws, ref["task"], ref["key"], replacement)
                return errs
            rec = V.run_task(ws, REWORK, f"iqfix:{ref['task']}:{ref['key']}:{ref['sha'][:12]}",
                             lambda fi, pr, ref=ref, fixes=fixes, sources=sources:
                             rework_packet(ws, ref, model, sources, fixes, fi, pr), check, budget)
            if rec["status"] != "VALID" and budget.get("outage"):
                break
            k["reworks"] += 1
            entry = {"tk": _tk(ref), "swr": ref["swr"], "round": k["reworks"], "before": ref["sha"], "at": utc_now()}
            if rec["status"] != "VALID":
                k["stopped"] = "REWORK_INVALID"
                _append(ws, REWORKS, {**entry, "status": "INVALID", "errors": (rec.get("errors") or [])[:5]})
                if functional:
                    st["rework_blocked"] = ref["swr"]
                    break
                continue
            new = rec["doc"]["requirement"]
            after = sha256_bytes(canonical_json(new))
            if after == ref["sha"]:
                k["stopped"] = "NO_CHANGE"
                _append(ws, REWORKS, {**entry, "status": "UNCHANGED", "after": after})
                if functional:
                    st["rework_blocked"] = ref["swr"]
                    break
                continue
            if functional:
                active = st.get("rework_target") or {}
                criteria = set(active.get("criteria", [])) | {f["quality_id"] for f in ref["fixes"]}
                st["rework_target"] = {"key": _tk(ref), "swr": ref["swr"], "after": after,
                                       "before": active.get("before", ref["sha"]), "compared_to": ref["sha"],
                                       "criteria": sorted(criteria)}
                if compare_repairs:
                    st["rework_target"].update(
                        previous_requirement=ref["obj"], repair_hashes=[*active.get("repair_hashes", []), ref["sha"]],
                        requested_findings={f"F{i}": f for i, f in enumerate(ref["fixes"], 1)},
                        previously_closed=active.get("closed_findings", []),
                        closed_findings=active.get("closed_findings", []))
                _save_state(ws, st)  # persist the required reinspection before publishing the replacement
            try:
                author.replace_requirement(ws, ref["task"], ref["key"], new)
            except ValueError as exc:
                k["stopped"] = str(exc).split(":", 1)[0]
                _append(ws, REWORKS, {**entry, "status": "REFUSED", "after": after, "errors": [str(exc)[:300]]})
                if functional:
                    st["rework_blocked"] = ref["swr"]
                    break
                continue
            changed += 1
            _append(ws, REWORKS, {**entry, "status": "CHANGED", "after": after})
            _save_state(ws, st)
            if functional:
                break  # inspect the saved replacement before the author receives another requirement
    except V.Continue as c:
        _save_state(ws, st)
        return reply(ws, "iq-rework", "CONTINUE", [f"time box used; the next node execution resumes at {c}"])
    _save_state(ws, st)
    V.close_visit(budget)
    summary(ws)
    if budget.get("outage"):
        return reply(ws, "iq-rework", "FAILED", [f"PHASE1_OUTAGE: {str(budget['outage'])[:200]}"])
    issues = [f"PHASE1_REWORKED:{changed}"]
    if blocked := st.get("rework_blocked"):
        return reply(ws, "iq-rework", "BLOCKED", [*issues, f"PHASE1_REWORK_BLOCKED:{blocked}"])
    return reply(ws, "iq-rework", "PASS", issues)


def iq_check(ws: Path) -> int:
    """0 = a requirement needs rework (the graph goes to iq-rework), 1 = phase 1 is done (the freeze gate)."""
    ws = Path(ws)
    p = ws / ".forge-run/lrtx/SWE.1/iq-inspect-reply.json"
    status = json.loads(p.read_text()).get("status") if p.is_file() else "MISSING"
    if status != "PASS":
        return 1  # skipped, outage or failed: phase 1 ends; its findings are what was recorded
    try:
        return 0 if pending_rework(ws) else 1
    except (ValueError, OSError, KeyError):
        return 1


def iq_complete(ws: Path) -> dict:
    """Require a current individual verdict before an Omniverse SWE.1 baseline can freeze."""
    from ..inspection.swe1_progress import workspace_enabled

    ws = Path(ws)
    if not workspace_enabled(ws):
        return reply(ws, "iq-complete", "PASS", [])
    refs = requirements(ws)
    if not refs:
        return reply(ws, "iq-complete", "BLOCKED", ["SWE1_INDIVIDUAL_REQUIREMENTS_MISSING"])
    done = verdicts(ws)
    target = _state(ws).get("rework_target") or {}
    comparison = RP.context(target)
    comparison_sha = sha256_bytes(canonical_json(comparison)) if comparison is not None else None
    if target and not any((_tk(ref), ref["sha"]) == (target["key"], target["after"]) for ref in refs):
        return reply(ws, "iq-complete", "BLOCKED", [f"SWE1_REPAIR_TARGET_STALE:{target['swr']}"])
    issues = []
    for ref in refs:
        verdict = done.get((_tk(ref), ref["sha"]))
        if verdict is None:
            issues.append(f"SWE1_INDIVIDUAL_VERDICT_MISSING:{ref['swr']}")
        elif comparison_sha and _tk(ref) == target.get("key"):
            proof = verdict.get(RP.FIELD) or {}
            if proof.get("context_sha256") != comparison_sha:
                issues.append(f"SWE1_REPAIR_COMPARISON_MISSING:{ref['swr']}")
    return reply(ws, "iq-complete", "BLOCKED" if issues else "PASS", issues)


def summary(ws: Path) -> dict:
    """phase1/summary.json: the input of the set phase (carried findings) and the owner's view (US3)."""
    ws = Path(ws)
    cl = quality_checklist()
    st, done = _state(ws), verdicts(ws)
    refs = requirements(ws)
    rows, carried = [], []
    target = st.get("rework_target")
    rounds = _round_limit(ws, cl)
    for ref in refs:
        k = st["keys"].get(_tk(ref)) or {"reworks": 0, "stopped": None}
        v = _latest(ws, ref, done)
        open_fs = [f for f in (v or {}).get("findings", []) if needs_rework(f, cl)
                   or ("verification_criterion" in (ref.get("obj") or {}) and (f["severity"] != "N/A" or f["input_uncertainty"]))]
        state = "PENDING" if v is None else ("PASSED" if v["passed"] else (
            "REWORK" if (not st.get("rework_blocked") and not k["stopped"] and not ref["generated"]
                         and (rounds is None or k["reworks"] < rounds))
            else "CARRIED"))
        if target and target["key"] == _tk(ref) and st.get("rework_blocked"):
            state = "CARRIED"
            evidence = v or done.get((target["key"], target["before"])) or {}
            open_fs = [f for f in evidence.get("findings", []) if needs_rework(f, cl)
                       or (f["quality_id"] in target["criteria"] and f["severity"] != "N/A")]
        rows.append({"swr": ref["swr"], "task": ref["task"], "key": ref["key"], "state": state,
                     "reworks": k["reworks"], "stopped": k["stopped"], "open": len(open_fs)})
        if state == "CARRIED":
            carried += [{"requirement_id": ref["swr"], **f} for f in open_fs]
    out = {"schema": "forge-c/swe1-phase1-summary/1", "at": utc_now(), "epoch": st["epoch"],
           "guideline_sha256": cl["guideline"]["sha256"], "rounds": rounds,
           "requirements": len(refs), "passed": sum(r["state"] == "PASSED" for r in rows),
           "carried": sum(r["state"] == "CARRIED" for r in rows), "pending": sum(r["state"] == "PENDING" for r in rows),
           "rework": sum(r["state"] == "REWORK" for r in rows), "rows": rows, "carried_findings": carried}
    S.record(ws, SUMMARY, out)
    report(ws)
    return out


REPORT = "SWE.1/quality-report.md"


def report(ws: Path) -> str:
    """Feature 018 US3: the owner's view of both phases - per requirement (phase 1) and per criterion (phase 2).
    Findings and counts only; no prompt or model reasoning."""
    ws = Path(ws)
    base = ws / ".forge-run/lrtx"
    p1 = json.loads((base / SUMMARY).read_text()) if (base / SUMMARY).is_file() else None
    p2p = base / "SWE.1/phase2/set-quality.json"
    p2 = json.loads(p2p.read_text()) if p2p.is_file() else None
    lines = ["# SWE.1 quality inspection (two phases)", ""]
    if p1 and "rows" in p1:
        rounds = ("rework continues while findings are closed" if p1["rounds"] is None
                  else f"rounds per requirement: {p1['rounds']}")
        lines += ["## Phase 1 - each requirement on its own (IQ-01..IQ-12)", "",
                  f"Requirements {p1['requirements']}: passed {p1['passed']}, carried {p1['carried']}, "
                  f"rework pending {p1['rework']}, not judged {p1['pending']} ({rounds}).",
                  "", "| SWR | Task | State | Reworks | Open findings | Stop |", "| --- | --- | --- | --- | --- | --- |"]
        lines += [f"| {r['swr']} | {r['task']} | {r['state']} | {r['reworks']} | {r['open']} | {r['stopped'] or ''} |"
                  for r in p1["rows"]]
        if p1["carried_findings"]:
            lines += ["", "Carried to the set phase:", ""]
            lines += [f"- {f['requirement_id']} {f['quality_id']} {f['severity']}: {f['evidence']}"
                      for f in p1["carried_findings"]]
        lines.append("")
    if p2:
        lines += ["## Phase 2 - the complete set (SQ-01..SQ-10; the gate is SWE1-01..08)", "",
                  f"Baseline {p2['baseline_id']}.", "", "| Criterion | Findings | To checklist item |",
                  "| --- | --- | --- |"]
        from .review import SQ_ITEMS

        for sq, fs in sorted(p2["findings"].items()):
            lines.append(f"| {sq} | {len(fs)} ({', '.join(sorted({f['severity'] for f in fs})) or 'none'}) | "
                         f"{SQ_ITEMS.get(sq, '')} |")
        lines += [f"- {u}" for u in p2.get("unjudged") or []]
        lines.append("")
    text = "\n".join(lines) + "\n"
    out = base / REPORT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    return text
