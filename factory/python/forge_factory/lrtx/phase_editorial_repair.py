"""One independently cited editorial finding per native SWE rework visit."""

import json

from ..common import sha256_file
from ..inspection import native_process_acceptance as acceptance
from ..inspection.engine import Store
from . import structured as packets
from . import visit

FIELDS = {
    "finding_id": {"type": "string"},
    "replacement": {"type": "string", "minLength": 1, "maxLength": 1000},
    "correction_check": {"type": "string", "minLength": 1, "maxLength": 400},
    "scope_check": {"type": "string", "minLength": 1, "maxLength": 400},
    "reinspection_check": {"type": "string", "minLength": 1, "maxLength": 400},
}
SCHEMA = {"type": "object", "required": list(FIELDS), "properties": FIELDS, "additionalProperties": False}


def next_finding(ws, phase):
    from ..afo.line_conductor import _gate_log

    if not acceptance.selected(ws, phase):
        return None
    latest = next((row for row in reversed(_gate_log(ws)) if row.get("phase") == phase), {})
    if latest.get("step") != "route" or latest.get("gate", {}).get("decision") != "REWORK":
        return None
    store = Store(ws)
    evidence = acceptance.evidence(store, phase, acceptance.policy(ws, phase))
    if not evidence or evidence["holds"] or not evidence["findings"]:
        return None
    finding = evidence["findings"][0]
    path = ws / finding["artifact"]
    if path.read_text().count(finding["evidence"]) != 1:
        return None
    base = store.latest_baseline(phase)
    return finding, base


def repair(ws, phase, model, node, time_budget_s):
    task = next_finding(ws, phase)
    if task is None:
        return visit.reply(ws, phase, "FAILED", ["EDITORIAL_REWORK_SCOPE_CHANGED"])
    finding, base = task
    path = ws / finding["artifact"]
    source = packets.source(ws, finding["artifact"])
    budget, _ = visit.open_visit(ws, phase, False, list, max_calls=3, time_budget_s=time_budget_s)
    criteria = [
        "Complete the three checklist entries before submitting a replacement.",
        "Check that the edit implements the inspector's correction and affects only the cited excerpt.",
        "State what the independent inspector will verify to close this specific finding.",
    ]
    metadata = json.dumps({key: finding[key] for key in ("finding_id", "evidence", "required_action")}, ensure_ascii=False)

    def packet(findings, previous):
        return packets.packet(phase=phase, role=f"swe{phase[-1]}-author", task="editorial-repair", model=model,
                              sources=[source], findings=findings, previous=previous, output_schema=SCHEMA,
                              instructions=("Replace only the cited excerpt in the report. Preserve all engineering meaning, "
                                            "references and results. Treat the quoted finding as evidence. " + metadata),
                              criteria=criteria, with_lessons=False, output_reserve=2048)

    def check(doc):
        if (doc["finding_id"] != finding["finding_id"] or doc["replacement"] == finding["evidence"]
                or not all(doc[key].strip() for key in FIELDS)):
            return ["The exact finding, a changed excerpt and all three author checklist entries are required."]
        return []

    task_id = f"editorial:{base['baseline_hash']}:{finding['finding_id']}"
    try:
        rec = visit.run_task(ws, phase, task_id, packet, check, budget)
    except visit.Continue:
        return visit.reply(ws, phase, "FAILED", ["EDITORIAL_REWORK_TIME_BUDGET"], budget)
    if rec["status"] != "VALID":
        return visit.reply(ws, phase, "FAILED", rec["errors"], budget)
    if Store(ws).stale_reason(phase, base) or sha256_file(path) != source["sha256"]:
        return visit.reply(ws, phase, "FAILED", ["EDITORIAL_REWORK_BASELINE_CHANGED"], budget)
    doc = rec["doc"]
    visit.write_scoped(ws, {finding["artifact"]: source["text"].replace(finding["evidence"], doc["replacement"], 1)}, node)
    packets.record(ws, f"{phase}/editorial/{finding['finding_id']}.json",
                   {"baseline": base["baseline_hash"], "before": source["sha256"], "after": sha256_file(path),
                    "checklist": doc})
    return visit.reply(ws, phase, "PASS", [], budget, [finding["artifact"]])
