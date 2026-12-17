"""Verify role-attributed evaluations before admitting an improved factory runtime."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..common import canonical_json, sha256_bytes
from .improvement_comparison import Comparison

ROLES = ("continuous-improvement", "author", "inspector", "supervisor", "maintainer")
HEX = r"^[a-f0-9]{64}$"
IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"


class BoundRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str = Field(pattern=HEX)

    def verified_digest(self) -> str:
        canonical = canonical_json(self.model_dump(by_alias=True, exclude={"sha256"}, exclude_unset=True))
        if sha256_bytes(canonical) != self.sha256:
            raise ValueError("Improvement review evidence changed")
        return self.sha256


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=IDENTIFIER)
    evidence: str = Field(pattern=HEX)


class ReviewRequest(BoundRecord):
    schema_id: Literal["forge-c/improvement-pre-run-request/1"] = Field(alias="schema")
    line: str = Field(pattern=IDENTIFIER)
    predecessor: str = Field(pattern=IDENTIFIER)
    successor: str = Field(pattern=IDENTIFIER)
    candidate: str = Field(pattern=HEX)
    qualification: str = Field(pattern=HEX)
    changes: list[Change] = Field(min_length=1)
    comparison: str | None = Field(default=None, pattern=HEX)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disposition: Literal["APPROVE", "REVISE", "DECLINE"]
    rationale: str = Field(min_length=12, max_length=400)


class RoleEvaluation(BoundRecord):
    schema_id: Literal["forge-c/improvement-pre-run-evaluation/1"] = Field(alias="schema")
    role: Literal["continuous-improvement", "author", "inspector", "supervisor", "maintainer"]
    actor: str = Field(pattern=IDENTIFIER)
    request: str = Field(pattern=HEX)
    role_receipt: str = Field(pattern=HEX)
    changes: dict[str, Decision]


def project(request: ReviewRequest, evaluations: list[RoleEvaluation]) -> dict:
    request_sha = request.verified_digest()
    if request.predecessor == request.successor:
        raise ValueError("A pre-run review is bound to a distinct successor")
    changes = {change.id for change in request.changes}
    if len(changes) != len(request.changes):
        raise ValueError("A change is listed more than once in the review request")
    seen_roles = set()
    seen_actors = set()
    seen_receipts = set()
    decisions = {}
    for evaluation in evaluations:
        evaluation.verified_digest()
        if (evaluation.request != request_sha or set(evaluation.changes) != changes
                or evaluation.role in seen_roles or evaluation.actor in seen_actors
                or evaluation.role_receipt in seen_receipts):
            raise ValueError("Role evaluation does not independently cover this exact candidate and all changes")
        seen_roles.add(evaluation.role)
        seen_actors.add(evaluation.actor)
        seen_receipts.add(evaluation.role_receipt)
        decisions[evaluation.role] = evaluation
    pending = [role for role in ROLES if role not in seen_roles]
    objections = {role: {change: decision.disposition for change, decision in evaluation.changes.items()
                         if decision.disposition != "APPROVE"}
                  for role, evaluation in decisions.items()
                  if any(decision.disposition != "APPROVE" for decision in evaluation.changes.values())}
    return {"request": request_sha, "candidate": request.candidate, "qualification": request.qualification,
            "predecessor": request.predecessor, "successor": request.successor, "pending_roles": pending,
            "objections": objections, "evaluation_digests": {role: item.sha256 for role, item in decisions.items()},
            "eligible": not pending and not objections}


def check(request_path: Path, evaluation_directory: Path) -> dict:
    """Consume only role-adapter output from the configured evaluation directory."""
    if not request_path.is_file() or request_path.is_symlink():
        raise ValueError("Pre-run review request is unavailable")
    request = ReviewRequest.model_validate_json(request_path.read_bytes())
    if evaluation_directory.is_symlink():
        raise ValueError("Role review directory must be local and explicit")
    evaluations = []
    for role in ROLES:
        path = evaluation_directory / f"{role}.json"
        if path.is_symlink():
            raise ValueError("Role review must be a sealed local artifact")
        if path.is_file():
            evaluation = RoleEvaluation.model_validate_json(path.read_bytes())
            if evaluation.role != role:
                raise ValueError("Role review path and declared role differ")
            evaluations.append(evaluation)
    result = project(request, evaluations)
    comparison_path = request_path.with_name("comparison.json")
    if request.comparison is None or not comparison_path.is_file():
        return {**result, "eligible": False, "comparison": {"issue": "COMPARISON_EVIDENCE_REQUIRED"}}
    if comparison_path.is_symlink():
        raise ValueError("Comparison evidence must be a sealed local artifact")
    comparison = Comparison.model_validate_json(comparison_path.read_bytes())
    if (comparison.sha256, comparison.baseline_order, comparison.candidate_order, comparison.candidate_runtime,
            comparison.scope) != (request.comparison, request.predecessor, request.successor, request.candidate,
                                  "paired-replay"):
        raise ValueError("Comparison does not bind this qualified candidate and predecessor")
    outcome = comparison.outcome()
    return {**result, "comparison": outcome, "eligible": result["eligible"] and outcome["demonstrated"]}


def check_successor(lane: Path, line: str, predecessor: str, successor: str, source: str, capa: str) -> dict:
    """Require role agreement only when the supervisor admits a different runtime in a successor."""
    if not re.fullmatch(IDENTIFIER, successor) or not re.fullmatch(r"source-[a-f0-9]{16}", source):
        raise ValueError("Invalid candidate or work-order identity")
    review_directory = lane / "pre-run-reviews" / successor
    request_path = review_directory / "request.json"
    if review_directory.is_symlink() or request_path.is_symlink():
        raise ValueError("Pre-run review path changed")
    if not request_path.is_file():
        return {"eligible": False, "pending_roles": list(ROLES), "objections": {}}
    request = ReviewRequest.model_validate_json(request_path.read_bytes())
    overlay = lane / f"overlay-{source.removeprefix('source-')}.sha256"
    qualification_path = review_directory / "qualification.json"
    if not qualification_path.is_file() or qualification_path.is_symlink() or not overlay.is_file() or overlay.is_symlink():
        raise ValueError("Candidate or qualification evidence is unavailable")
    candidate = sha256_bytes(overlay.read_bytes())
    qualification = json.loads(qualification_path.read_bytes())
    qualification_digest = qualification.pop("sha256")
    changes = [change.model_dump() for change in request.changes]
    by_id = {change.id: change.evidence for change in request.changes}
    if ((request.line, request.predecessor, request.successor, request.candidate, request.qualification)
            != (line, predecessor, successor, candidate, qualification_digest)
            or sha256_bytes(canonical_json(qualification)) != qualification_digest
            or qualification["source"] != source or qualification["candidate"] != candidate
            or qualification.get("comparison") != request.comparison
            or qualification["changes"] != changes or by_id.get("FACTORY_RUNTIME_DIFF") != candidate or capa not in by_id):
        raise ValueError("Role evaluations do not bind this qualified runtime and all its changes")
    return check(request_path, review_directory / "evaluations")
