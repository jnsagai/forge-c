"""Reconcile frozen SWE.1 requirements across snapshots using independently judged successor coverage."""
from __future__ import annotations

import json

from ..common import canonical_json, sha256_bytes
from ..governance import vendor_recovery
from .engine import Store

ATTR = "workproducts/SWE.1/requirement_attributes.json"
DIR = ".forge-run/lrtx/SWE.1/lineage"


def freeze(ws, baseline):
    from ..afo.durable import immutable_bytes
    expected = baseline["files"][ATTR]
    raw = (ws / ATTR).read_bytes()
    if sha256_bytes(raw) != expected:
        raise ValueError("SWE1_LINEAGE_SNAPSHOT_CHANGED")
    immutable_bytes(ws / DIR / (expected + ".json"), raw)


def snapshot(ws, baseline, *, current=False):
    if current:
        freeze(ws, baseline)
    expected = baseline["files"][ATTR]
    raw = (ws / DIR / (expected + ".json")).read_bytes()
    if sha256_bytes(raw) != expected:
        raise ValueError("SWE1_LINEAGE_SNAPSHOT_CHANGED")
    rows = json.loads(raw)["requirements"]
    result = {r["task"] + "|" + r["key"]: {k: v for k, v in r.items() if k != "id"} for r in rows}
    if not rows or len(result) != len(rows):
        raise ValueError("SWE1_LINEAGE_DUPLICATE_OR_EMPTY")
    return result


def candidates(prior, current):
    ops = set(prior["operations"])
    if not ops:
        anchors = {(link["input_id"], link["locator"]) for link in prior["links"]}
        return {key: row for key, row in current.items() if row["task"] == prior["task"]
                and (row["key"] == prior["key"] or any((link["input_id"], link["locator"]) in anchors
                                                        for link in row["links"]))}
    matches = {k: r for k, r in current.items()
               if r["task"] == prior["task"] and ops.intersection(r["operations"])}
    covered = {op for r in matches.values() for op in r["operations"]}
    return matches if ops <= covered else {}


def review(ws, baseline, model, budget):
    from ..lrtx import structured as S, visit as V
    from ..lrtx.review import inspector_sampling
    from ..brownfield import manifest_of

    history = Store(ws).baselines("SWE.1")
    if not history or history[-1]["baseline_hash"] != baseline["baseline_hash"]:
        raise ValueError("SWE1_LINEAGE_STALE")
    current = snapshot(ws, baseline, current=True)
    by_source = {}
    judgments = {}
    evidence = vendor_recovery.load(ws, manifest_of(ws))
    sampling = inspector_sampling(ws, model)
    for old in history[:-1]:
        sha = old["baseline_hash"]
        if sha == baseline["baseline_hash"] or sha in by_source:
            continue
        predecessor = snapshot(ws, old)
        proofs = {}
        for key, before in predecessor.items():
            if before == current.get(key):
                proofs[key] = [key]
                continue
            proposed = candidates(before, current)
            if not proposed:
                proofs[key] = []
                continue
            # A matching method name nominates candidates. Only the inspector can establish semantic coverage.
            linked = {(link["input_id"], link["locator"]) for r in [before, *proposed.values()] for link in r["links"]}
            sources = vendor_recovery.sources([e for e in evidence if (e["input_id"], e["locator"]) in linked])
            pair = {"predecessor": before, "candidates": proposed}
            encoded = json.dumps(pair, sort_keys=True)
            record_id = "lineage:" + sha256_bytes(encoded.encode())
            if record_id in judgments:
                proofs[key] = judgments[record_id]
                continue
            schema = {"type": "object", "additionalProperties": False, "required": ["verdict", "successors", "evidence"],
                      "properties": {"verdict": {"enum": ["PRESERVED", "GAP"]}, "successors": {"type": "array",
                          "items": {"enum": sorted(proposed)}}, "evidence": {"type": "string", "minLength": 12}}}

            def check(doc):
                picked = doc["successors"]
                if doc["verdict"] == "GAP":
                    return [] if not picked else ["A gap cannot release any successor."]
                covered = {op for k in picked if k in proposed for op in proposed[k]["operations"]}
                return [] if picked and set(before["operations"]) <= covered else ["Every prior operation needs coverage."]

            def packet(findings, previous):
                return S.packet(phase="SWE.1", task=record_id, role="swe1-inspector", model=model,
                                instructions="Compare the frozen predecessor to the indicated successors. Confirm all "
                                "source-backed preconditions, observable effects, boundary and error behavior, links "
                                "and verification intent survive. Select only successors that establish coverage. "
                                "A source-refuted error may be corrected in a new revision. Cite the applicable source "
                                "and describe the correction. Return GAP for the loss of any supported obligation, "
                                "missing evidence or an unsupported new effect. "
                                "Explain the comparison with concrete source or requirement evidence.",
                                sources=sources, artifacts=[{"path": "lrtx:frozen-obligations", "text": encoded,
                                "sha256": sha256_bytes(encoded.encode())}], output_schema=schema,
                                criteria=["Evidence for every prior obligation"], findings=findings, previous=previous,
                                with_lessons=False, assessment_workspace=ws, sampling=sampling)
            judged = V.run_task(ws, "SWE.1", record_id, packet, check, budget)
            if judged["status"] != "VALID":
                raise ValueError("SWE1_LINEAGE_INSPECTION_INCOMPLETE:" + str(judged.get("errors", []))[:150])
            judgments[record_id] = judged["doc"]["successors"]
            proofs[key] = judgments[record_id]
        by_source[sha] = proofs
    ledger = {"baseline": baseline["baseline_hash"], "first": history[0]["baseline_hash"], "sources": by_source}
    from ..afo.durable import immutable_bytes
    immutable_bytes(ws / DIR / (baseline.get("baseline_id", baseline["baseline_hash"]) + ".review.json"), canonical_json(ledger))
    return ledger


def read(ws, baseline):
    ledger = json.loads((ws / DIR / (baseline.get("baseline_id", baseline["baseline_hash"]) + ".review.json")).read_bytes())
    if ledger["baseline"] != baseline["baseline_hash"]:
        raise ValueError("SWE1_LINEAGE_STALE")
    return ledger
