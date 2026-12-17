"""Read-only MAPE-K evidence crosswalk over the existing CRE and improvement mechanisms.

No new lifecycle, scoring algorithm, store, policy, promotion or admission decision.
The returned Change references can be included by the trusted qualification runner
in its native pre-run request, alongside all existing required changes.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from ..common import REPO_ROOT, canonical_json, sha256_bytes
from .continuous_improvement import REPORT_RULE, Store, identifier
from .improvement_pre_run import Change, ReviewRequest, check

SCHEMA = "forge-c/mapek-evidence-crosswalk/1"
CONTRACTS = REPO_ROOT / "specs/004-continuous-reliability-engineering/contracts"
REVISION = re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}")


def _id(value: Any) -> str:
    result = identifier(value)
    if result is None:
        raise ValueError("Invalid native record identifier")
    return result


def _digest(record: dict) -> str:
    return sha256_bytes(canonical_json(record))


def _validate_contract(name: str, record: dict) -> None:
    schema = json.loads((CONTRACTS / name).read_bytes())
    # Reuse the native CRE contracts; do not make a new CAPA or promotion policy.
    if not Draft202012Validator(schema).is_valid(record):
        raise ValueError("CRE record does not match its existing contract")


def _reference(name: str, sha: str) -> dict:
    # Preserve the exact existing PR #58 Change contract.
    return Change(id=name, evidence=sha).model_dump()


def _cre_snapshot(
    path: Path, capa_ids: list[str], promotion_id: str | None,
) -> tuple[list[dict], dict | None, list[dict]]:
    """Read the native ledger without CREStore construction (which migrates/writes)."""
    if len(set(capa_ids)) != len(capa_ids):
        raise ValueError("Duplicate CAPA reference")
    if not path.is_file():
        raise ValueError("Existing CRE database required")
    capas, references = [], []
    promotion = None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=8)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for capa_id in capa_ids:
            _id(capa_id)
            row = db.execute(
                "SELECT record,state,root_cause_status FROM cre_capa WHERE capa_id=?", (capa_id,),
            ).fetchone()
            if row is None:
                raise ValueError("CAPA record unavailable")
            record = json.loads(row["record"])
            _validate_contract("capa-record.schema.json", record)
            if (record["capa_id"], record["state"], record["root_cause_status"]) != (
                    capa_id, row["state"], row["root_cause_status"]):
                raise ValueError("CAPA ledger projection differs from its record")
            digest = _digest(record)
            capas.append({
                "id": capa_id, "state": record["state"], "root_cause_status": record["root_cause_status"],
                "record_sha256": digest,
                "reproducer_id": record.get("reproducer_id"),
                "prevention_test_id": record.get("prevention_test_id"),
            })
            references.append(_reference(f"CRE-CAPA:{capa_id}", digest))
        if promotion_id is not None:
            _id(promotion_id)
            row = db.execute(
                "SELECT record,candidate,baseline,decision FROM cre_promotion_decisions WHERE decision_id=?",
                (promotion_id,),
            ).fetchone()
            if row is None:
                raise ValueError("CRE promotion decision unavailable")
            record = json.loads(row["record"])
            _validate_contract("promotion-decision.schema.json", record)
            if (record["decision_id"], record["decision"]) != (promotion_id, row["decision"]):
                raise ValueError("CRE ledger decision differs from its record")
            if not all(REVISION.fullmatch(row[key]) for key in ("candidate", "baseline")):
                raise ValueError("CRE revision is not a full Git object ID")
            digest = _digest(record)
            promotion = {
                "id": promotion_id, "decision": record["decision"], "record_sha256": digest,
                "candidate_revision": row["candidate"], "baseline_revision": row["baseline"],
                "candidate_tree_sha256": record["candidate_sha256"],
                "baseline_tree_sha256": record["baseline_sha256"],
                "policy_sha256": record["policy_sha256"],
            }
            references.append(_reference(f"CRE-PROMOTION:{promotion_id}", digest))
    return capas, promotion, references


def trace(
    improvement_db: Path, evidence_id: str, *, kind: str, cre_db: Path | None = None,
    capa_ids: list[str] | None = None, promotion_id: str | None = None,
    review_directory: Path | None = None,
) -> dict:
    """Project native evidence; suggested references do not constitute an admission."""
    capa_ids = capa_ids or []
    if kind not in ("opportunity", "corrective"):
        raise ValueError("Specify opportunity or corrective")
    if kind == "corrective" and not capa_ids:
        raise ValueError("A corrective experiment must reference its existing CAPA")
    if (capa_ids or promotion_id) and cre_db is None:
        raise ValueError("Existing CRE database required for CAPA or promotion references")
    if not improvement_db.is_file():
        raise ValueError("Existing improvement database required")

    # Native read-only interface: no initialize(), proposal creation or reviewer dispatch.
    store = Store(improvement_db.resolve())
    brief = store.brief(evidence_id)
    disposition = store.disposition(brief["identity"])
    facts = brief["facts"]
    line, order = _id(facts["line"]), _id(facts["order"])
    assessment = store.report_assessment(evidence_id) if brief["rule"] == REPORT_RULE else None
    proposal_id = disposition["proposal"] if disposition else None
    references = [_reference("CI-PROPOSAL", proposal_id)] if proposal_id else []
    capas: list[dict] = []
    promotion = None
    if cre_db is not None:
        capas, promotion, cre_refs = _cre_snapshot(cre_db, capa_ids, promotion_id)
        references.extend(cre_refs)

    review = None
    if review_directory is not None:
        request_path = review_directory / "request.json"
        if review_directory.is_symlink() or request_path.is_symlink():
            raise ValueError("Review directory must contain explicit local evidence")
        request = ReviewRequest.model_validate_json(request_path.read_bytes())
        request_sha = request.verified_digest()
        # Delegate comparison, reviewer independence, and completeness to native PR #58.
        native = check(request_path, review_directory / "evaluations")
        if native["request"] != request_sha:
            raise ValueError("Native review changed while reading")
        existing = {item.id: item.evidence for item in request.changes}
        review = {
            "request": request_sha,
            "reported_eligible_by_native_review": native["eligible"],
            "pending_roles": native["pending_roles"],
            "objections": native["objections"],
            "comparison": native["comparison"],
            "line_matches_observation": request.line == line,
            "predecessor_matches_observation": request.predecessor == order,
            "runtime_manifest_sha256": request.candidate,
            "reference_matches": {
                ref["id"]: existing.get(ref["id"]) == ref["evidence"] for ref in references
            },
        }

    return {
        "schema": SCHEMA, "status": "TRACE_ONLY", "kind": kind,
        "monitor": {"evidence": evidence_id, "line": line, "order": order, "run": facts.get("run")},
        "analyze_plan": {
            "rule": brief["rule"], "assessment": assessment["disposition"] if assessment else None,
            "proposal": proposal_id, "native_disposition": disposition["status"] if disposition else None,
            "native_reviews": disposition["reviews"] if disposition else {},
        },
        "cre": {"capas": capas, "promotion": promotion},
        "execute": {"native_pre_run_review": review},
        "suggested_change_references": references,
        "production_authorized": False,
        "note": "Crosswalk only. Verify same candidate, evidence provenance and current CAPA state in the trusted runner.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--improvement-db", required=True, type=Path)
    parser.add_argument("--evidence-id", required=True)
    parser.add_argument("--kind", choices=("opportunity", "corrective"), required=True)
    parser.add_argument("--cre-db", type=Path)
    parser.add_argument("--capa-id", action="append", default=[])
    parser.add_argument("--promotion-id")
    parser.add_argument("--review-directory", type=Path)
    args = parser.parse_args(argv)
    try:
        result = trace(args.improvement_db, args.evidence_id, kind=args.kind, cre_db=args.cre_db,
                       capa_ids=args.capa_id, promotion_id=args.promotion_id, review_directory=args.review_directory)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        # No raw evidence, SQL, stack traces, or private paths in reports.
        result = {"schema": SCHEMA, "status": "UNAVAILABLE", "production_authorized": False}
    json.dump(result, sys.stdout, indent=2, allow_nan=False)
    print()
    # Success means only that the reference projection was readable, never that a change passed.
    return 0 if result["status"] == "TRACE_ONLY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
