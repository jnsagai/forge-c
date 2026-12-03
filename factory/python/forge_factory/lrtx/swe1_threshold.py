"""Evidence-only threshold for functional, SWE.1-scoped development orders."""

import json
import re

from ..common import sha256_bytes
from ..inspection import partial

SQ_ITEMS = tuple(f"SQ-{i:02}" for i in range(1, 11))
TASK = re.compile(r"requirements:[A-Za-z0-9_:-]{1,150}")
SWR = re.compile(r"^- \*\*(SWR-[0-9]+)\*\* ([\s\S]*?)(?=\n  - Source:|\n- \*\*SWR-|\Z)", re.MULTILINE)
RUN_PATH = ".forge-run/lrtx/SWE.1"


def supported(ws):
    try:
        m = partial.read(ws / ".forge-run/manifest.json")
    except (OSError, ValueError):
        return False
    return (m.get("work_order") == ws.parent.name and m.get("swe1_level") == "functional"
            and (m.get("phase_scope") or {}).get("stop_after") == "SWE.1"
            and bool(m.get("local_profile")) and not m.get(partial.MARKER)
            and partial.in_scope({**m, "swe1_level": None, "phase_scope": {}}))


def _inventory(ws):
    assembly = partial.read(ws / RUN_PATH / "assembly.json")["swr"]
    st = partial.Store(ws)
    inspections = st.inspections("SWE.1")
    last = inspections[-1] if inspections else {}
    first = inspections[0] if inspections else {}
    base = st.latest_baseline("SWE.1") or {}
    # The recorded checklist is already filtered for this work order by the inspector.
    check_ids = sorted(first.get("items", {})) if first.get("inspector_role") == "swe1-inspector" else []
    return {"requirements": assembly, "phase_checks": check_ids, "checklist_sha256": first.get("checklist_sha256"),
            "set_checks": list(SQ_ITEMS)}, last, base


def _policy(con, wo):
    if con is None:
        return partial.DEFAULT["threshold"], 0, None
    table_exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='swe1_score_policies'").fetchone()
    row = con.execute("SELECT threshold, revision, scope FROM swe1_score_policies WHERE wo=?", (wo,)).fetchone() \
        if table_exists else None
    return (row[0], row[1], json.loads(row[2])) if row else (partial.DEFAULT["threshold"], 0, None)


def configure(ws, request, operator):
    threshold, revision = request.get("threshold"), request.get("revision")
    if type(threshold) is not int or not partial.MINIMUM <= threshold <= 100:
        raise ValueError("Threshold must be a whole number from 85 to 100.")
    if request.get("automatic") or not supported(ws):
        raise ValueError("A SWE.1-only order supports inspection scoring.")
    with partial.database(create=True) as con:
        con.execute("CREATE TABLE IF NOT EXISTS swe1_score_policies (wo TEXT PRIMARY KEY, threshold INTEGER, "
                    "revision INTEGER, scope TEXT, operator TEXT, at TEXT)")
        _, prev, pinned = _policy(con, ws.parent.name)
        if type(revision) is not int or revision != prev:
            raise partial.Conflict("Settings changed. Reload and try again.")
        if pinned is None:
            pinned, _, _ = _inventory(ws)
            if not pinned["requirements"] or not pinned["phase_checks"]:
                raise partial.Conflict("Wait for the first recorded SWE.1 inspection before saving the threshold.")
        con.execute("INSERT OR REPLACE INTO swe1_score_policies VALUES (?, ?, ?, ?, ?, ?)",
                    (ws.parent.name, threshold, prev + 1, json.dumps(pinned), operator, partial.utc_now()))


def _quality_entries(ws):
    path = ws / RUN_PATH / "phase1/verdicts.jsonl"
    entries = {}
    if path.is_file():
        for row in path.read_text().splitlines():
            try:
                record = json.loads(row)
            except ValueError:
                continue  # A concurrently appended row contributes only after it is readable.
            # Functional carry can retain the previous display ID. Native SWE.1 uses the stable task/key and content hash.
            entries[(record["tk"], record["sha"])] = record
    return entries


def _requirement_results(ws, scope, assembly, document):
    rows = SWR.findall(document)
    statements = {swr: text.strip() for swr, text in rows}
    if len(statements) != len(rows):
        raise ValueError("Duplicate published requirement IDs")
    records = _quality_entries(ws)
    author_tasks = {}
    passed, judged, findings = 0, 0, []
    for swr, ref in scope["requirements"].items():
        task, key = ref.get("task"), ref.get("key")
        if assembly.get(swr) != ref or not isinstance(task, str) or not TASK.fullmatch(task):
            continue
        if task not in author_tasks:
            name = task.replace(":", "__") + ".json"
            packet = partial.read(ws / RUN_PATH / "packets" / name)["doc"]
            author_tasks[task] = {r["key"]: r for r in packet["requirements"]}
        obj = author_tasks[task].get(key)
        if not obj or statements.get(swr) != obj["statement"].strip():
            continue
        record = records.get((f"{task}|{key}", partial.digest(obj)))
        if record is None:
            continue
        judged += 1
        issues = [f for f in record["findings"] if f.get("severity") != "N/A" or f.get("input_uncertainty")]
        if record["passed"] and not issues:
            passed += 1
        findings.extend({"requirement_id": swr, "criterion": f.get("quality_id"), "severity": f.get("severity"),
                         "evidence": f.get("evidence"), "required_action": f.get("required_action")} for f in issues)
    return passed, judged, findings


def _score(ws, pinned):
    current, inspection, baseline = _inventory(ws)
    scope = pinned or current
    if not scope["requirements"] or not scope["phase_checks"]:
        return {}
    artifact = ws / partial.ARTIFACT
    raw = artifact.read_bytes()
    passed, judged, findings = _requirement_results(ws, scope, current["requirements"], raw.decode())
    groups = {"requirements": {"passed": passed, "judged": judged, "total": len(scope["requirements"])}}
    native = "PENDING"
    baseline_current = (baseline and baseline.get("baseline_hash") == partial.Store(ws).current_hash("SWE.1")
                        and baseline.get("files", {}).get(partial.ARTIFACT) == sha256_bytes(raw))
    same_inspection = (baseline_current and inspection.get("baseline_id") == baseline["baseline_id"]
                       and inspection.get("baseline_hash") == baseline["baseline_hash"]
                       and inspection.get("inspector_role") == "swe1-inspector" and not inspection.get("stale_reason")
                       and inspection.get("checklist_sha256") == scope["checklist_sha256"])
    items = inspection.get("items", {}) if same_inspection else {}
    if same_inspection:
        native = inspection.get("verdict", "PENDING")
    phase = [items.get(key, {}) for key in scope["phase_checks"]]
    groups["checklist"] = {"passed": sum(x.get("verdict") == "PASS" and bool(x.get("evidence_refs"))
                                         and not x.get("findings") and not x.get("not_examined") for x in phase),
                           "judged": sum(bool(x) and not x.get("not_examined") for x in phase), "total": len(phase)}
    path = ws / RUN_PATH / "phase2/set-quality.json"
    sq = partial.read(path) if baseline_current and path.is_file() else {}
    checked = sq.get("findings", {}) if baseline_current and sq.get("baseline_id") == baseline["baseline_id"] else {}
    groups["set_quality"] = {"passed": sum(key in checked and all(
        f.get("severity") == "N/A" and f.get("evidence") and not f.get("input_uncertainty") for f in checked[key])
        for key in scope["set_checks"]), "judged": sum(key in checked for key in scope["set_checks"]),
        "total": len(scope["set_checks"])}
    if same_inspection:
        findings.extend({"criterion": f.get("id"), "severity": f.get("severity"), "evidence": f.get("detail")}
                        for f in inspection.get("findings", []))
    if _inventory(ws) != (current, inspection, baseline) or artifact.read_bytes() != raw:
        return {}  # The author and inspector can publish a new assembly while this request is reading.
    return {"passed": sum(g["passed"] for g in groups.values()), "total": sum(g["total"] for g in groups.values()),
            "judged": sum(g["judged"] for g in groups.values()), "groups": groups, "native_verdict": native,
            "findings": findings[:50], "scope_changed": pinned is not None and pinned != current,
            "baseline_id": baseline.get("baseline_id") if baseline_current else None}


def snapshot(ws):
    with partial.database() as con:
        threshold, revision, pinned = _policy(con, ws.parent.name)
    result = {"schema": "forge-c/partial-inspection/1", "phase": "SWE.1", "supported": True,
              "mode": "SWE1_SCORE", "settings": {"enabled": True, "automatic": False,
                                                  "threshold": threshold, "revision": revision}}
    try:
        evidence = _score(ws, pinned)
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        evidence = {}  # Transitional writes are not passes.
    if not evidence:
        return {**result, "status": "WAITING_FOR_EVIDENCE"}
    if evidence["scope_changed"]:
        return {**result, "status": "SCOPE_CHANGED", "evidence": evidence, "percentage": None, "provisional": True}
    return {**result, "status": "WAITING_FOR_LOOP_LIMIT", "evidence": evidence,
            "percentage": round(100 * evidence["passed"] / evidence["total"], 2),
            "provisional": evidence["judged"] != evidence["total"] or not evidence["baseline_id"]}
