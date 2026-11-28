"""Check the feature's historical controls against an extracted Omniverse evidence bundle."""

import argparse
import hashlib
import json
import sys
from pathlib import Path


HISTORY = Path("evidence/omniverse-history/20261029-20261128/data")
OCTOBER = Path("evidence/014-durable-local-autonomy")
TIM = "WO-F014-SWE1-TIMM-20261114-"
LIVE = "5ee782fcabbf614776f38740f2c1ea2e6c9768ea"
ELIGIBLE = "ELIGIBLE_FOR_OFFLINE_REVIEW"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(data, name):
    with (data / (name + ".jsonl")).open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def one(records, description, **keys):
    matches = [r for r in records if all(r.get(k) == v for k, v in keys.items())]
    require(len(matches) == 1, f"{description}: expected one record, found {len(matches)}")
    return matches[0]


def check_gate_identity(data):
    blocked = [r for r in rows(data, "gate_events")
               if r["step"] == "route" and r["gate"]["decision"] == "BLOCKED"]
    observations = rows(data, "owner_cre_failure_observations")
    fixture_path = Path(__file__).parent / "fixtures" / "tim-gate-routes.json"
    fixture = json.loads(fixture_path.read_bytes())
    require(set(fixture) == {"gate_events", "owner_cre_failure_observations"},
            "Unexpected fixture datasets")
    gates = []
    observed = []
    for suffix, reason, revision in [
        ("L52S", "INSPECTOR_CHECK_RETRY_EXHAUSTED", "4f3d55ca4aa1778a25dbf9a0b186bf8e0e19673a"),
        ("L52T", "REWORK_BUDGET_EXHAUSTED", LIVE),
    ]:
        order = TIM + suffix
        route = one(blocked, f"{suffix} route", work_order=order, phase="SWE.1")
        require(route["gate"]["reason_code"] == reason and route["factory_revision"]["commit"] == revision,
                f"{suffix}: terminal reason or revision differs")
        obs = one(observations, f"{suffix} gate observation", order_id=order, phase="SWE.1",
                  error_code="REWORK_BUDGET_EXHAUSTED", component="gate", disposition="ACTIVE")
        require(obs["at"] == route["at"] and revision.startswith(obs["factory_version"]),
                f"{suffix}: observation does not bind to the recorded gate")
        gates.append(route)
        observed.append(obs)
    require(fixture["gate_events"] == gates and fixture["owner_cre_failure_observations"] == observed,
            "Branch-local CPU replay fixture differs from the archived source rows")
    left, right = observed
    require(left["fingerprint"] == right["fingerprint"] and left["obs_id"] != right["obs_id"]
            and left["evidence_sha256"] != right["evidence_sha256"], "Expected two observations with one fingerprint")
    print("PASS  L52S and L52T have different route reasons and share observation fingerprint", left["fingerprint"])


def check_maintenance(data):
    defects = [r for r in rows(data, "maintenance_attempts") if r["mode"] == "defect"]
    require(len({r["attempt_key"] for r in defects}) == len(defects), "Duplicate defect attempt key")
    missing = [r for r in defects if r["result"].get("outcome") == "NO_SUBMISSION"]
    seconds = sum(r["result"]["agent_wall_s"] for r in missing)
    require((len(missing), len(defects), seconds) == (9, 14, 18158), "Defect cohort or agent wall time differs")
    print(f"PASS  {len(missing)}/{len(defects)} defect attempts ended NO_SUBMISSION, {seconds} agent wall seconds")

    states = rows(data, "owner_deployer_state")
    decisions = rows(data, "line_cre_promotion_decisions")
    for cid in ("CAPA-265", "CAPA-275"):
        result = one(defects, cid, capa_id=cid)["result"]
        require(result["outcome"] == ELIGIBLE, f"{cid}: missing maintenance eligibility")
        one(decisions, f"{cid} line decision", decision_id=result["promotion"],
            candidate=result["candidate"], decision=ELIGIBLE)
        imports = [r for r in states if r["kind"] == "imported" and
                   (r.get("record_key") == result["proposal_id"] or r.get("candidate") == result["candidate"])]
        require(not any(r.get("commit") for r in imports), f"{cid}: found a successful owner import")
        if cid == "CAPA-265":
            one(imports, "CAPA-265 refusal", record_key=result["proposal_id"], reason_code="GUARDED_TOO_LARGE")
    print("PASS  CAPA-265 owner import refused, CAPA-275 line-eligible with no successful import in the export")

    proposal_id = "mnt-capa-278-operator-20261128-r2"
    proposal = one(rows(data, "afo_maintainer_proposals"), "CAPA-278 proposal",
                   proposal_id=proposal_id, outcome=ELIGIBLE)
    one(states, "CAPA-278 owner import", record_key=proposal_id, kind="imported", origin="operator_named",
        candidate=proposal["candidate_commit"], commit=LIVE)
    deployed = one(states, "CAPA-278 deployment", kind="deploys", commit=LIVE)
    gate = one(rows(data, "owner_cre_promotion_decisions"), "CAPA-278 owner decision",
               decision_id=deployed["decision"], candidate=LIVE, decision=ELIGIBLE)
    require(len(gate["hard_gates"]) == 7 and all(g["result"] == "PASS" for g in gate["hard_gates"]),
            "CAPA-278 owner gates differ")
    one(states, "live snapshot at cutoff", kind="live_snapshot", commit=LIVE)
    print("PASS  CAPA-278 operator candidate joins to seven passing owner gates and live revision", LIVE[:12])


def check_october(root):
    earlier = root / OCTOBER
    v4 = earlier / "afo-brownfield-repair-20261029/v4/native-tool-facts.json"
    facts = json.loads(v4.read_bytes())["tool_facts"]
    submit = [f for f in facts if f.get("tool", "").endswith("__submit_candidate") and "status" in f]
    require(len(submit) == len({f["seq"] for f in submit}) == 2 and
            all(f["status"] == "BLOCKED" and "INPUT_INVALID:summary" in f["issues"] for f in submit),
            "V4: expected two invalid submit outcomes")
    v7 = earlier / "afo-receipted-rework-20261029/terminal"
    receipt = (v7 / "submitted-artifacts/submission-receipt.json").read_bytes()
    check = json.loads((v7 / "afo-v7-independent-frozen.log").read_bytes())
    require(check["submission_receipt_sha256"] == hashlib.sha256(receipt).hexdigest()
            and check["candidate"] == json.loads(receipt)["candidate"], "V7: frozen check and receipt do not bind")
    require(check["status"] == "PASS_FROZEN_SCOPE_CHECK" and check["exit_code"] == 0
            and [int(check["tests"][k]) for k in ("tests", "failures", "errors", "skipped")] == [2, 0, 0, 0],
            "V7: expected two independent checks to pass")
    replay = json.loads((v7 / "afo-v7-original-swe3-phase.log").read_bytes())
    require(replay["candidate"] == check["candidate"] and replay["status"] == "FAIL_OR_INCOMPLETE",
            "V7: full stage replay differs")
    print("PASS  V4 blocked two invalid submissions, V7 passed both receipt-bound checks while SWE.3 remained incomplete")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bundle_root", type=Path, help="Extracted directory containing evidence/")
    args = cli.parse_args()
    try:
        check_gate_identity(args.bundle_root / HISTORY)
        check_maintenance(args.bundle_root / HISTORY)
        check_october(args.bundle_root)
    except (OSError, KeyError, TypeError, ValueError) as error:
        sys.exit(f"FAIL  {error}")
