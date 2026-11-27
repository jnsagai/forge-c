"""Evidence for extending Omniverse SWE.1 rework beyond its default three cycles."""
from __future__ import annotations

import json

DEFAULT_CYCLES = 3
MAX_CYCLES = 5
RECURRING = "SWE1_RECURRING_FINDINGS"


def selected(store, phase):
    if phase != "SWE.1":
        return False
    from ..afo.owner_supervised_development import PROFILE

    try:
        manifest = json.loads((store.workspace / ".forge-run/manifest.json").read_text())
        return (manifest.get("local_profile") or {}).get("id") == PROFILE
    except (OSError, ValueError, AttributeError):
        return False


def inspection_evidence(store):
    """Bind stable finding/requirement identities to the latest independent inspection."""
    from ..lrtx import swe1_quality as quality

    baseline = store.latest_baseline("SWE.1")
    inspections = store.inspections("SWE.1")
    if not baseline or not inspections:
        return None
    inspection = inspections[-1]
    try:
        if (inspection["baseline_id"] != baseline["baseline_id"]
                or inspection["baseline_hash"] != baseline["baseline_hash"]
                or inspection.get("stale_reason") or store.stale_reason("SWE.1", baseline)
                or any(item.get("not_examined") for item in inspection["items"].values())):
            return None
        path = store.workspace / ".forge-run/lrtx/SWE.1/phase2/set-quality.json"
        record = json.loads(path.read_text())
        guideline = quality.quality_checklist()
        findings = record["findings"]
        if (record["baseline_id"] != baseline["baseline_id"]
                or record["guideline_sha256"] != guideline["guideline"]["sha256"]
                or record["unjudged"] or set(findings) != {row["id"] for row in guideline["set"]}):
            return None

        refs = quality.requirements(store.workspace)
        by_id = {ref["swr"]: quality._tk(ref) for ref in refs}
        if not refs or len(set(by_id.values())) != len(refs):
            return None
        verdicts = quality.verdicts(store.workspace)
        approved, material = set(), set()
        for ref in refs:
            key = by_id[ref["swr"]]
            verdict = verdicts.get((key, ref["sha"]))
            if verdict is None:
                return None
            if verdict["passed"]:
                approved.add(key)
            for finding in verdict["findings"]:
                if quality.needs_rework(finding, guideline):
                    material.add(f"requirement:{key}:{finding['quality_id']}")
        for criterion, rows in findings.items():
            for row in rows:
                if quality.needs_rework(row, guideline):
                    name = row["requirement_id"]
                    if name != "SET" and name not in by_id:
                        return None
                    material.add(f"set:{criterion}:{by_id.get(name, name)}")
        for item in inspection["findings"]:
            if item["severity"] in {"critical", "major"}:
                material.add(f"check:{item['id']}")
        return {"inspection": inspection["inspection_id"], "baseline": baseline["baseline_hash"],
                "checklist": inspection["checklist_sha256"], "guideline": record["guideline_sha256"],
                "approved": sorted(approved), "material": sorted(material)}
    except (KeyError, OSError, TypeError, ValueError, AttributeError):
        return None


def comparison(previous, latest):
    if (not previous or not latest
            or any(previous[k] != latest[k] for k in ("checklist", "guideline"))):
        return {"progress": False, "why": "comparable independent inspection evidence required"}
    if latest["baseline"] == previous["baseline"]:
        return {"progress": False, "why": "frozen requirements are unchanged"}
    if lost := set(previous["approved"]) - set(latest["approved"]):
        return {"progress": False, "why": "previously approved requirements lost approval", "regressed": sorted(lost)[:6]}
    old, new = set(previous["material"]), set(latest["material"])
    if not new < old:
        return {"progress": False, "why": "substantive findings did not shrink without new findings"}
    return {"progress": True, "why": "substantive findings closed and previous approvals retained",
            "resolved": sorted(old - new)[:6]}


def history(visits):
    """Consecutive evidence-bearing inspections from this budget epoch, newest last."""
    rows = []
    for visit in visits:
        if visit.get("step") != "inspect":
            continue
        evidence = visit.get("swe1_loop_evidence")
        if evidence:
            rows.append(evidence)
        else:
            rows.clear()
    return rows


def recurring(evidence):
    """A finding that persisted through the initial inspection and both rechecks, without progress."""
    if len(evidence) < DEFAULT_CYCLES:
        return ()
    first, second, last = evidence[-DEFAULT_CYCLES:]
    if len({first["inspection"], second["inspection"], last["inspection"]}) < DEFAULT_CYCLES:
        return ()
    if any(first[k] != second[k] or second[k] != last[k] for k in ("checklist", "guideline")):
        return ()
    if comparison(first, second)["progress"] or comparison(second, last)["progress"]:
        return ()
    return tuple(sorted(set(first["material"]) & set(second["material"]) & set(last["material"])))


def route_progress(visits):
    latest_visit = next((visit for visit in reversed(visits) if visit.get("step") in ("author", "inspect")), {})
    latest = latest_visit.get("swe1_loop_evidence")
    evidence = history(visits)
    if not latest or len(evidence) < 2 or evidence[-1] is not latest:
        return comparison(None, None), ()
    return comparison(evidence[-2], latest), recurring(evidence)
