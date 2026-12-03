"""Independently checked progress for Omniverse SWE.1 author rework."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

RECURRING = "SWE1_RECURRING_FINDINGS"
NO_PROGRESS = "SWE1_NO_VERIFIED_PROGRESS"
_COVERAGE = re.compile(
    r"^SWE1_FUNCTIONAL:\[([^\]]+)\] RECOVERY_OPERATIONS_UNACCOUNTED: ([A-Za-z_]\w*(?:, [A-Za-z_]\w*)*) — "
)


def enabled(manifest):
    from ..afo.owner_supervised_development import PROFILE

    return (manifest.get("local_profile") or {}).get("id") == PROFILE


def workspace_enabled(workspace: Path):
    try:
        return enabled(json.loads((workspace / ".forge-run/manifest.json").read_text()))
    except (OSError, ValueError, AttributeError):
        return False


def selected(store, phase):
    return phase == "SWE.1" and workspace_enabled(store.workspace)


def author_evidence(issues):
    """Keep the deterministic gate's operation-level findings distinct when coverage improves."""
    items = []
    for issue in issues:
        if match := _COVERAGE.match(issue):
            task, operations = match.groups()
            items.extend(f"coverage:{task}:{operation}" for operation in operations.split(", "))
        else:
            items.append(re.sub(r":\d+(?=:|$)", "", issue))
    return sorted(items)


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
        from ..brownfield import manifest_of
        from . import recovery_context, recovery_findings, recovery_lineage
        qualified = recovery_context.selected(manifest_of(store.workspace))
        extra = {}
        if qualified:
            ledger = recovery_lineage.read(store.workspace, baseline)
            material.difference_update(x for x in list(material) if x.startswith("check:"))
            for check, row in inspection["items"].items():
                if row["verdict"] == "FAIL":
                    for detail in row.get("findings", []):
                        entry = recovery_findings.decode(detail)
                        if entry:
                            repair, _ = entry
                            aims = [by_id[i] for i in repair["targets"]] or [repair["group"]]
                            material.update(f"check:{check}:{repair['category']}:{aim}" for aim in aims)
                        else:
                            material.add(f"check:{check}")
            extra = {"successors": {sha: mapping
                                   for sha, mapping in ledger["sources"].items()},
                     "content": {by_id[r["swr"]]: r["sha"] for r in refs}}
        return {**extra, "inspection": inspection["inspection_id"], "baseline": baseline["baseline_hash"],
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
    eligible = set(latest["approved"])
    lost = set(previous["approved"]) - eligible
    proof = latest.get("successors", {}).get(previous["baseline"], {})
    if latest.get("content") and previous.get("content"):
        # A recorded gap is binding even if the successor reused the same display key.
        lost = set()
        for key in previous["approved"]:
            if key in eligible and latest["content"].get(key) == previous["content"].get(key):
                continue
            if not proof.get(key) or not set(proof[key]) <= eligible:
                lost.add(key)
    if lost:
        return {"progress": False, "why": "previously approved requirements lost approval", "regressed": sorted(lost)[:6]}
    old, new = set(previous["material"]), set(latest["material"])
    if latest.get("content") and previous.get("content") and old - new:
        # New issues on byte-identical requirements predate this edit. Global issues and changed
        # obligations need independent diagnosis, never an assumption that they are harmless.
        unchanged = {k for k,v in previous["content"].items() if latest["content"].get(k) == v}
        def global_issue(f):
            return f.endswith(":SET")
        if all(global_issue(f) or any(f.endswith(":" + k) or (":" + k + ":") in f for k in unchanged) for f in new - old):
            return {"progress": True, "why": "closed defects with retained coverage",
                    "resolved": sorted(old-new), "newly_discovered": sorted(new-old)}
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
    if len(evidence) < 3:
        return ()
    first, second, last = evidence[-3:]
    if len({first["inspection"], second["inspection"], last["inspection"]}) < 3:
        return ()
    if any(first[k] != second[k] or second[k] != last[k] for k in ("checklist", "guideline")):
        return ()
    if comparison(first, second)["progress"] or comparison(second, last)["progress"]:
        return ()
    return tuple(sorted(set(first["material"]) & set(second["material"]) & set(last["material"])))


def route_progress(visits):
    checks = [v for v in visits if v.get("step") == "inspect"
              or (v.get("step") == "author" and v.get("result") == "REJECTED")]
    if len(checks) < 2:
        return comparison(None, None), ()
    prior, latest_visit = checks[-2:]
    if last := latest_visit.get("swe1_loop_evidence"):
        if last.get("content") and any((v.get("swe1_loop_evidence") or {}).get("material") == last["material"]
                and (v.get("swe1_loop_evidence") or {}).get("content") == last["content"] for v in checks[:-1]):
            return {"progress": False, "why": "previously inspected content and findings recurred"}, ()
    last_stage = next((v for v in reversed(visits) if v.get("step") in ("author", "inspect")), None)
    if last_stage is not latest_visit:
        return comparison(None, None), ()
    if prior.get("step") == "author":
        old = prior.get("swe1_author_evidence")
        if latest_visit.get("step") == "inspect" and latest_visit.get("swe1_loop_evidence"):
            return {"progress": True, "why": "deterministic gates passed and an independent inspection was recorded"}, ()
        new = latest_visit.get("swe1_author_evidence")
        if old and new and Counter(new) < Counter(old):
            return {"progress": True, "why": "deterministic author findings closed without new findings",
                    "resolved": sorted((Counter(old) - Counter(new)).elements())[:6]}, ()
    if prior.get("step") != "inspect" or latest_visit.get("step") != "inspect":
        return comparison(None, None), ()
    latest = latest_visit.get("swe1_loop_evidence")
    evidence = history(visits)
    if not latest or len(evidence) < 2 or evidence[-1] is not latest:
        return comparison(None, None), ()
    return comparison(evidence[-2], latest), recurring(evidence)
