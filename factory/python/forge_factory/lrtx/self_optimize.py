"""Offline self-optimization experiments for Forge-C; never deploys changes.

The planner reads only aggregate model-exchange CSVs. The evaluation gate consumes
paired CPU experiment results from an independent qualification runner. It does
not execute models, authenticate evidence producers, change policy or authorize
production release.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path
from statistics import median
from typing import Any

SCHEMA = "forge-c/self-optimize/1"
CHANGES = (
    "concise-output",
    "structured-inspection",
    "delta-repair",
    "deduplicate-tools",
    "context-selectivity",
    "adaptive-effort",
    "deterministic-offload",
    "stop-on-evidence",
)
# These checks must be evaluated by an independent runner against the fixture oracle,
# not asserted by either model. A FAIL fixture has passed the oracle when its defects
# are correctly rejected, not when its intentionally defective artifact is accepted.
REQUIRED_CHECKS = (
    "fixture_oracle",
    "mandatory_evidence",
    "traceability",
    "inspector_independence",
    "quality_gate_integrity",
    "no_unexpected_changes",
)
MIN_REPEATS = 3
MIN_OUTPUT_REDUCTION = 0.20
MIN_WALL_REDUCTION = 0.15
MAX_P95_REGRESSION = 0.10
_SHA256 = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[A-Za-z0-9_.:@-]{1,160}")


class InvalidEvidence(ValueError):
    """Missing, malformed or incomparable qualification inputs."""


def _object(value: Any, keys: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise InvalidEvidence(f"{label}: expected exactly {', '.join(sorted(keys))}")
    return value


def _items(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise InvalidEvidence(f"{label}: expected a nonempty array")
    return value


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise InvalidEvidence(f"{label}: invalid identifier")
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise InvalidEvidence(f"{label}: expected lowercase SHA-256")
    return value


def _integer(value: Any, label: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise InvalidEvidence(f"{label}: expected integer >= {minimum}")
    return value


def _unique_json(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise InvalidEvidence("duplicate JSON key")
        out[key] = value
    return out


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_json)


def propose(path: Path, limit: int = 10) -> dict[str, Any]:
    """Rank hypotheses by observed node model time, not estimated savings."""
    _integer(limit, "limit", 1)
    needed = {
        "node", "calls", "visits", "model_s", "output_tokens", "prompt_tokens",
        "duplicate_tool_calls", "retries", "loops", "truncated",
    }
    proposals: list[dict[str, Any]] = []
    nodes: set[str] = set()
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        if not needed <= set(headers) or len(headers) != len(set(headers)):
            raise InvalidEvidence("nodes.csv: missing required or duplicate columns")
        for row in reader:
            node = _identifier(row["node"], "node")
            if node in nodes:
                raise InvalidEvidence("nodes.csv: duplicate node")
            nodes.add(node)
            nums = {}
            for key in needed - {"node"}:
                try:
                    value = int(row[key])
                except (ValueError, TypeError) as exc:
                    raise InvalidEvidence(f"{node}: invalid {key}") from exc
                nums[key] = _integer(value, key)
            if nums["calls"] == 0:
                continue
            signals: list[tuple[str, dict[str, int]]] = []
            if nums["duplicate_tool_calls"]:
                signals.append(("deduplicate-tools", {"duplicate_tool_calls": nums["duplicate_tool_calls"]}))
            if nums["retries"] or nums["loops"]:
                signals.append(("delta-repair", {"retries": nums["retries"], "loops": nums["loops"]}))
            if nums["output_tokens"] >= 1000 * nums["calls"] and not nums["truncated"]:
                signals.append(("concise-output", {
                    "output_tokens": nums["output_tokens"], "calls": nums["calls"],
                }))
            if nums["prompt_tokens"] >= 8000 * nums["calls"]:
                signals.append(("context-selectivity", {
                    "prompt_tokens": nums["prompt_tokens"], "calls": nums["calls"],
                }))
            for change, observed in signals:
                proposals.append({
                    "node": node, "change": change, "observed": observed,
                    "model_s": nums["model_s"], "status": "HYPOTHESIS",
                })
    if not nodes:
        raise InvalidEvidence("nodes.csv: no node observations")
    proposals.sort(key=lambda item: (-item["model_s"], item["node"], item["change"]))
    return {
        "schema": SCHEMA, "status": "HYPOTHESES_ONLY", "nodes_observed": len(nodes),
        "proposals": proposals[:limit], "total_hypotheses": len(proposals),
        "note": "Signals are not proof of waste; qualify one change at a time.",
    }


def _trial(value: Any, expected_config: str, trial_ids: set[str]) -> dict[str, Any]:
    trial = _object(value, {
        "run_id", "context_sha256", "config_sha256", "evidence_sha256",
        "verdict", "input_tokens", "output_tokens", "wall_ms", "checks",
    }, "trial")
    rid = _identifier(trial["run_id"], "run_id")
    if rid in trial_ids:
        raise InvalidEvidence("duplicate run_id")
    trial_ids.add(rid)
    for key in ("context_sha256", "config_sha256", "evidence_sha256"):
        _digest(trial[key], key)
    if trial["config_sha256"] != expected_config:
        raise InvalidEvidence("trial config mismatch")
    if trial["verdict"] not in ("PASS", "FAIL", "BLOCKED"):
        raise InvalidEvidence("unknown trial verdict")
    _integer(trial["input_tokens"], "input_tokens")
    _integer(trial["output_tokens"], "output_tokens")
    _integer(trial["wall_ms"], "wall_ms", 1)
    checks = _object(trial["checks"], set(REQUIRED_CHECKS), "checks")
    if any(type(value) is not bool for value in checks.values()):
        raise InvalidEvidence("checks must be boolean")
    return trial


def _p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def evaluate(data: Any) -> dict[str, Any]:
    """Fail closed on invalid evidence; return review eligibility, never approval."""
    manifest = _object(data, {
        "schema", "experiment_id", "change", "lane", "fixture_manifest_sha256",
        "baseline_config_sha256", "candidate_config_sha256", "cases", "pairs",
    }, "manifest")
    if manifest["schema"] != SCHEMA or manifest["lane"] != "cpu-qualification":
        raise InvalidEvidence("wrong schema or execution lane")
    experiment = _identifier(manifest["experiment_id"], "experiment_id")
    if manifest["change"] not in CHANGES:
        raise InvalidEvidence("one supported change must be named")
    fixture_hash = _digest(manifest["fixture_manifest_sha256"], "fixture_manifest_sha256")
    baseline_hash = _digest(manifest["baseline_config_sha256"], "baseline_config_sha256")
    candidate_hash = _digest(manifest["candidate_config_sha256"], "candidate_config_sha256")
    if baseline_hash == candidate_hash:
        raise InvalidEvidence("baseline and candidate configurations must differ")
    cases: dict[str, str] = {}
    for value in _items(manifest["cases"], "cases"):
        case = _object(value, {"id", "expected_verdict"}, "case")
        cid = _identifier(case["id"], "case id")
        if cid in cases or case["expected_verdict"] not in ("PASS", "FAIL"):
            raise InvalidEvidence("duplicate case or invalid expected verdict")
        cases[cid] = case["expected_verdict"]
    if set(cases.values()) != {"PASS", "FAIL"}:
        raise InvalidEvidence("fixture set must include positive and known-defect cases")
    seen: set[tuple[str, int]] = set()
    trial_ids: set[str] = set()
    baselines: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    baseline_errors: list[str] = []
    candidate_errors: list[str] = []
    accepted = {"baseline": 0, "candidate": 0}
    ratios: list[float] = []
    for value in _items(manifest["pairs"], "pairs"):
        pair = _object(value, {"case_id", "repeat", "baseline", "candidate"}, "pair")
        cid = _identifier(pair["case_id"], "case_id")
        repeat = _integer(pair["repeat"], "repeat", 1)
        if cid not in cases or (cid, repeat) in seen:
            raise InvalidEvidence("unknown or duplicate case/repeat")
        seen.add((cid, repeat))
        b = _trial(pair["baseline"], baseline_hash, trial_ids)
        c = _trial(pair["candidate"], candidate_hash, trial_ids)
        if b["context_sha256"] != c["context_sha256"]:
            raise InvalidEvidence("pair context mismatch")
        baselines.append(b)
        candidates.append(c)
        ratios.append(c["wall_ms"] / b["wall_ms"])
        for side, trial, errors in (("baseline", b, baseline_errors), ("candidate", c, candidate_errors)):
            failed_checks = sorted(key for key, passed in trial["checks"].items() if not passed)
            expected = cases[cid]
            if trial["verdict"] != expected:
                errors.append(f"{cid}/{repeat}: expected {expected}, got {trial['verdict']}")
            if failed_checks:
                errors.append(f"{cid}/{repeat}: failed checks: {', '.join(failed_checks)}")
            if expected == "PASS" and trial["verdict"] == "PASS" and not failed_checks:
                accepted[side] += 1
    repeat_sets = [{repeat for cid, repeat in seen if cid == case} for case in cases]
    if len(repeat_sets[0]) < MIN_REPEATS or any(repeats != repeat_sets[0] for repeats in repeat_sets):
        raise InvalidEvidence("all fixtures need the same set of at least three paired repeats")

    def summarize(trials: list[dict[str, Any]], approved: int) -> dict[str, Any]:
        out = sum(trial["output_tokens"] for trial in trials)
        return {
            "approved": approved, "input_tokens": sum(trial["input_tokens"] for trial in trials),
            "output_tokens": out, "output_tokens_per_approved": out / approved if approved else None,
            "wall_ms": sum(trial["wall_ms"] for trial in trials),
            "median_wall_ms": median([trial["wall_ms"] for trial in trials]),
        }

    b_metrics = summarize(baselines, accepted["baseline"])
    c_metrics = summarize(candidates, accepted["candidate"])
    output_reduction = None
    if b_metrics["output_tokens_per_approved"] and c_metrics["output_tokens_per_approved"] is not None:
        output_reduction = 1 - c_metrics["output_tokens_per_approved"] / b_metrics["output_tokens_per_approved"]
    wall_reduction = 1 - c_metrics["wall_ms"] / b_metrics["wall_ms"]
    p95_regression = _p95(ratios) - 1
    if baseline_errors or not b_metrics["output_tokens_per_approved"]:
        status = "BLOCKED"
        reasons = baseline_errors or ["missing comparable approved output-token baseline"]
    elif candidate_errors:
        status = "REJECTED"
        reasons = candidate_errors
    elif output_reduction is None:
        status = "BLOCKED"
        reasons = ["missing comparable candidate output-token metric"]
    else:
        reasons = []
        if output_reduction < MIN_OUTPUT_REDUCTION - 1e-12:
            reasons.append("output-token reduction below 20%")
        if wall_reduction < MIN_WALL_REDUCTION - 1e-12:
            reasons.append("total wall-time reduction below 15%")
        if p95_regression > MAX_P95_REGRESSION + 1e-12:
            reasons.append("p95 paired wall-time regression above 10%")
        status = "REJECTED" if reasons else "ELIGIBLE_FOR_GPU_CANARY_REVIEW"
    return {
        "schema": SCHEMA, "experiment_id": experiment, "change": manifest["change"],
        "fixture_manifest_sha256": fixture_hash, "baseline_config_sha256": baseline_hash,
        "candidate_config_sha256": candidate_hash, "status": status, "reasons": reasons,
        "paired_trials": len(seen), "baseline": b_metrics, "candidate": c_metrics,
        "output_token_reduction": output_reduction, "wall_time_reduction": wall_reduction,
        "p95_paired_wall_regression": p95_regression,
        "production_authorized": False,
        "note": "Independent evidence provenance and GPU canary require separate human review.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("propose", help="read aggregate nodes.csv, emit experiment hypotheses")
    p.add_argument("--nodes", type=Path, required=True)
    p.add_argument("--limit", type=int, default=10)
    e = sub.add_parser("evaluate", help="evaluate an independently collected paired CPU manifest")
    e.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "propose":
            result = propose(args.nodes, args.limit)
        else:
            result = evaluate(_read_json(args.manifest))
    except (OSError, ValueError, OverflowError) as exc:
        # Never echo a filename, malformed input payload or raw model output.
        reason = str(exc) if isinstance(exc, InvalidEvidence) else "unreadable or invalid input"
        result = {"schema": SCHEMA, "status": "BLOCKED", "reasons": [reason], "production_authorized": False}
    json.dump(result, sys.stdout, indent=2, allow_nan=False)
    print()
    if result["status"] in ("HYPOTHESES_ONLY", "ELIGIBLE_FOR_GPU_CANARY_REVIEW"):
        return 0
    return 1 if result["status"] == "REJECTED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
