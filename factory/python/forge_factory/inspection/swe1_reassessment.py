"""Reassess a sealed legacy SWE.1 quality stop under the shared acceptance policy."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..afo.durable import immutable_json
from ..common import CONFIG_DIR, load_yaml, sha256_file, state_dir
from . import partial


SCHEMA = "forge-c/swe1-reassessment/1"


def path(ws):
    return state_dir() / "supervisor/swe1-reassessments" / f"{ws.parent.name}.json"


def reassess(ws):
    from . import process_acceptance

    manifest = partial.manifest_for(ws)
    if not manifest or not partial.terminal_scope(manifest) or process_acceptance.selected(ws):
        raise ValueError("LEGACY_SWE1_ACCEPTANCE_REQUIRED")
    recorded = partial.terminal_review(ws)
    gates = ws / ".forge-run/gates/gate-log.jsonl"
    routes = [row["gate"] for line in gates.read_text().splitlines() if line.strip()
              and (row := json.loads(line)).get("phase") == "SWE.1" and row.get("step") == "route"]
    route = routes[-1] if routes else {}
    limit = partial.latest_route_limit(ws)
    if (route.get("rework_policy") != "VERIFIED_PROGRESS" or route.get("decision") != "BLOCKED"
            or route.get("reason_code") != "STUCK" or route.get("progress_extension", {}).get("progress") is not False
            or route.get("partial_loop_limit") != limit or recorded.get("inspection_loop_limit") != limit
            or not route.get("reason", "").startswith("STUCK: SWE1_NO_VERIFIED_PROGRESS: substantive findings did not shrink")
            or limit.get("terminal_hold") != route["reason"] or recorded.get("status") != "HOLD"):
        raise ValueError("LEGACY_QUALITY_STOP_UNVERIFIED")

    config = load_yaml(CONFIG_DIR / "process-acceptance-policy.yaml")
    policy = {"schema": config["schema"], "version": config["version"], "phase": "SWE.1",
              **config["defaults"], **config["processes"]["SWE.1"]}
    if not process_acceptance._valid_policy(policy):
        raise ValueError("SWE1_ACCEPTANCE_POLICY_INVALID")
    policy["sha256"] = partial.digest(policy)
    stop = {"reason_code": "NO_VERIFIED_PROGRESS", **{key: limit[key] for key in ("inspection_sha256", "completed", "limit")}}
    opts = process_acceptance.settings(None, manifest, policy)
    assessment = process_acceptance.assess(partial.Store(ws), policy=policy, opts=opts, stop=stop)
    if assessment["status"] != "ELIGIBLE":
        raise ValueError(f"SWE1_REASSESSMENT_{assessment['status']}:{assessment.get('reason')}")
    evidence = assessment["evidence"]
    legacy = recorded["evidence"]
    if any(legacy.get(key) != evidence[key] for key in ("passed", "total", "baseline_id", "baseline_hash", "inspection_sha256")):
        raise ValueError("SWE1_REASSESSMENT_EVIDENCE_CHANGED")

    body = {"schema": SCHEMA, "order": manifest["work_order"], "decision": process_acceptance.WITH_FINDINGS,
            "baseline_id": evidence["baseline_id"], "baseline_sha256": evidence["baseline_hash"],
            "legacy_decision": recorded["status"], "legacy_gate_log_sha256": sha256_file(gates),
            "legacy_review_sha256": partial.digest(recorded), "assessment": assessment}
    return {**body, "sha256": partial.digest(body)}


def accepted(ws):
    receipt = path(ws)
    if not receipt.is_file():
        return None
    stored = partial.read(receipt)
    if stored != reassess(ws):
        raise ValueError("SWE1_REASSESSMENT_RECEIPT_CHANGED")
    return stored


def floor_summary(ws):
    """Verify the issued disposition against the archived inputs visible to the monitor."""
    file = path(ws)
    if not file.is_file():
        return None
    try:
        receipt = partial.read(file)
        evidence = receipt["assessment"]["evidence"]
        store = partial.Store(ws)
        baseline = store.latest_baseline("SWE.1")
        if (receipt["schema"] != SCHEMA or receipt["decision"] != "PASS_WITH_OPEN_FINDINGS"
                or receipt["order"] != ws.parent.name or receipt["assessment"]["status"] != "ELIGIBLE"
                or partial.digest({k: v for k, v in receipt.items() if k != "sha256"}) != receipt["sha256"]
                or sha256_file(ws / ".forge-run/gates/gate-log.jsonl") != receipt["legacy_gate_log_sha256"]
                or partial.digest(partial.terminal_review(ws)) != receipt["legacy_review_sha256"]
                or partial.digest(partial.manifest_for(ws)) != evidence["manifest_sha256"]
                or baseline["baseline_id"] != receipt["baseline_id"] or baseline["baseline_hash"] != receipt["baseline_sha256"]
                or store.stale_reason("SWE.1", baseline)):
            return None
        return f"Passed with findings · {evidence['passed']} of {evidence['total']} checks"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--record", action="store_true", help="Store the acceptance receipt outside the source workspace")
    args = parser.parse_args(argv)
    ws = args.source.resolve()
    if ws.parent.parent != (state_dir() / "workorders").resolve():
        parser.error("The source must belong to this factory state")
    try:
        receipt = reassess(ws)
        if args.record:
            immutable_json(path(ws), receipt)
        print(json.dumps({"order": receipt["order"], "decision": receipt["decision"], "baseline": receipt["baseline_id"],
                          "score": receipt["assessment"]["percentage"], "sha256": receipt["sha256"],
                          "receipt": str(path(ws)) if args.record else None}))
    except (OSError, ValueError, KeyError) as exc:
        print(f"BLOCKED: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
