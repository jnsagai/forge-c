"""Feature 020 T021 (FR-020, FR-021): the deterministic SWE.1 author-gate checks of a functional-level order.

Called by `inspection/gate.py` `step_author` for SWE.1 only when the manifest says `swe1_level: functional`; a
register-level order never reaches it (its register contract checks are unchanged). Reads
`workproducts/SWE.1/requirement_attributes.json` and `software_requirements.md` and checks, per requirement: the
template attributes (contracts/functional-requirement.schema.json via the template config) and the lane's fixed values,
the origin group and its link consistency, the input register (requirement_source inputs only, known locators, derive
rationale), no delivered code as a source, the level rule, EARS, design constraints by inspection and known use cases
(the validators of `lrtx/swe1_functional.py`); then that the markdown states every requirement as recorded. Every
finding is `SWE1_FUNCTIONAL:<SWR id> [<key>] <RULE>: <detail>`."""
from __future__ import annotations

import json
import re
from pathlib import Path

PREFIX = "SWE1_FUNCTIONAL:"


def findings(ws: Path) -> list[str]:
    from ..lrtx import swe1_functional as F

    ws = Path(ws)
    p = ws / F.ATTRS
    if not p.is_file():
        return [f"{PREFIX}ATTRIBUTES_MISSING:{F.ATTRS}"]
    try:
        doc = json.loads(p.read_text())
    except ValueError as exc:
        return [f"{PREFIX}ATTRIBUTES_NOT_JSON:{str(exc)[:120]}"]
    try:
        ctx = F.context(ws)
    except (OSError, ValueError) as exc:
        return [f"{PREFIX}SOURCE_EVIDENCE_INVALID:{str(exc)[:160]}"]
    tpl = ctx["template"]
    out = []
    if doc.get("schema") != F.ATTR_SCHEMA or doc.get("template") != tpl["template_id"]:
        out.append(f"{PREFIX}ATTRIBUTES_SCHEMA: expected schema {F.ATTR_SCHEMA} and template {tpl['template_id']}")
    try:
        tasks = {t["id"]: t for t in F.plan(ws)}
        origins = {id_: t["origins"] for id_, t in tasks.items()}
    except ValueError as exc:
        return out + [f"{PREFIX}{exc}"]
    fixed = dict(tpl["fixed"])
    v2 = "operations" in tpl["attributes"]  # template v2 (D32): the allocation is derived from the operations
    derived = ("allocated_interface", "allocated_operation") if v2 else ()
    md = (ws / F.REQS).read_text() if (ws / F.REQS).is_file() else ""
    stated = {m.group(1): m.group(2).strip() for m in re.finditer(r"^\s*-\s*\*\*(SWR-\d{3,})\*\*\s*(.+)$", md, re.M)}
    ids, per_task = [], {}
    by_key = (ctx.get("rules") or {}).get("references_by_key")
    idx = F.ref_index([{"key": r.get("key"), "task": r.get("task"), "swr": r.get("id")}
                       for r in doc.get("requirements") or []]) if by_key else {}
    for r in doc.get("requirements") or []:
        swr, key = r.get("id", "?"), r.get("key", "?")
        ids.append(swr)
        per_task[r.get("task")] = per_task.get(r.get("task"), 0) + 1
        own = {k: v for k, v in r.items() if k not in ("id", "task", *fixed, *derived)}
        if ctx.get("recovery") and (task := tasks.get(r.get("task"))) is not None:
            found = [("RECOVERY_REQUIREMENT", error)
                     for error in F.validate_task(ws, {"requirements": [own]}, task, ctx, complete=False)]
        else:
            found = F.requirement_findings(own, origins.get(r.get("task")), ctx)
        if by_key:  # round 3: a '<SWR id> [key]' reference names a key of this set and that key's current id
            texts = [str(r.get("statement") or ""), str(r.get("precondition") or ""),
                     *[str(ln.get("rationale") or "") for ln in r.get("links") or [] if isinstance(ln, dict)]]
            for m in (m for t in texts for m in F.REF.finditer(t) if m.group(0).startswith("SWR-")):
                written, want = m.group(0).split()[0].split("[")[0], idx.get(m.group(1))
                # the detail names no SWR id: finding routing reads ids, and the cited id belongs to another task
                if want is None:
                    found.append(("REFERENCE_UNKNOWN", f"the reference [{m.group(1)}] names no key of this set (cite an "
                                  "existing key, '[key]' or '[task/key]')"))
                elif written != want:
                    found.append(("REFERENCE_STALE", f"the id written before [{m.group(1)}] is not its id in this "
                                  "baseline"))
        found += [("FIXED_ATTRIBUTE", f"{k} is '{r.get(k)}', the lane fixes '{v}'") for k, v in fixed.items()
                  if str(r.get(k)) != str(v)]
        if v2 and "operations" in own:
            want = F.allocation(own, ctx)
            if (r.get("allocated_interface"), r.get("allocated_operation")) != want:
                found.append(("ALLOCATION_MISMATCH", f"allocation is '{r.get('allocated_interface')}' / "
                              f"'{r.get('allocated_operation')}', its operations give '{want[0]}' / '{want[1]}'"))
        if r.get("task") not in origins:
            found.append(("TASK_UNKNOWN", f"{r.get('task')} is no task of the functional author"))
        if stated.get(swr) != str(r.get("statement", "")).strip():
            found.append(("MARKDOWN_MISMATCH", f"{F.REQS} does not state {swr} as recorded in {F.ATTRS}"))
        out += [f"{PREFIX}{swr} [{key}] {rule}: {detail}" for rule, detail in found]
    if ctx.get("recovery"):
        out += _recovery_coverage(ws, tasks, doc.get("requirements") or [], md)
        if "verification_criterion" in tpl["attributes"]:
            from ..governance.vendor_recovery import missing_stop_effects
            for tid, task in tasks.items():
                rows = [r for r in doc["requirements"] if r.get("task") == tid and isinstance(r.get("statement"), str)]
                out.extend(f"{PREFIX}[{tid}] {message}" for message in
                           missing_stop_effects(rows, ctx["evidence"], set(task.get("functions", []))))
    kinds = {t["id"]: t.get("kind") for t in F.plan(ws)}
    for tid, n in per_task.items():  # template v2 (D31): the per-part cap of design constraints
        lim = F.design_limit(tid, n, ctx) if kinds.get(tid) == "design" else None
        if lim:
            out.append(f"{PREFIX}{tid} {lim}")
    if not ids:
        out.append(f"{PREFIX}NO_REQUIREMENTS")
    if ids != [f"SWR-{n:03d}" for n in range(1, len(ids) + 1)]:
        out.append(f"{PREFIX}SWR_NUMBERING: identifiers are SWR-001.. in order")
    out += [f"{PREFIX}{s} MARKDOWN_EXTRA: {s} is not in {F.ATTRS}" for s in stated if s not in ids]
    return out


def _recovery_coverage(ws: Path, tasks: dict, requirements: list, markdown: str) -> list[str]:
    """Compare the delivered operation inventory to the assembled requirements and published source gaps."""
    path = ws / ".forge-run/lrtx/SWE.1/assembly.json"
    try:
        assembly = json.loads(path.read_text())
        points = assembly["open_points"]
        if not isinstance(points, dict):
            raise ValueError("open_points must be an object")
    except (OSError, ValueError, KeyError, TypeError):
        return [f"{PREFIX}RECOVERY_SCOPE_RECORD_INVALID:{path.name}"]
    published = {m.group(1): m.group(2) for m in re.finditer(
        r"^- \*\*(OP-[0-9a-f]{16})\*\* [^\n]*?: (.+)$", markdown, re.M)}
    covered: dict[str, set[str]] = {}
    for row in requirements:
        covered.setdefault(row.get("task"), set()).update(row.get("operations") or [])
    for point_id, point in points.items():
        if point_id in published and isinstance(point, dict) and isinstance(point.get("task"), str):
            covered.setdefault(point["task"], set()).update(re.findall(r"\b\w+\b", published[point_id]))
    out = []
    for task_id, task in sorted(tasks.items()):
        if task["kind"] == "group":
            missing = set(task["functions"]) - covered.get(task_id, set())
            if missing:
                out.append(f"{PREFIX}[{task_id}] RECOVERY_OPERATIONS_UNACCOUNTED: " + ", ".join(sorted(missing))
                           + " — add traceable requirements or record the unresolved authoritative source for each operation")
    return out
