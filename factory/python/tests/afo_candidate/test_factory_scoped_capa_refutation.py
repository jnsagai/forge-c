"""Reproduce the L52AH retry hold caused by an unrelated historical CAPA."""
import json
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

from forge_factory.afo.line_verified_causes import FactoryRetryGate


def replay():
    failed, target, old_fix = (digit * 40 for digit in "123")
    order_id = "WO-SWE1-TIM-FIXTURE"
    attempt = SimpleNamespace(wo=order_id, phase="SWE.1", revision=failed, status="ENDED", verdict="NO",
                              core={"class": "FACTORY_DEFECT"}, rec={"tag": "TIMM"}, queue={})
    old, correct = "AFO-lineage-inspector", "AFO-individual-verdict"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cre.sqlite3"
        with sqlite3.connect(path) as db:
            db.executescript("""
                CREATE TABLE cre_capa(capa_id TEXT,record TEXT,state TEXT,root_cause_status TEXT);
                CREATE TABLE cre_capa_links(capa_id TEXT,kind TEXT,ref TEXT);
                CREATE TABLE cre_promotion_decisions(decision_id TEXT,candidate TEXT,baseline TEXT,record TEXT);
                CREATE TABLE cre_prevention_tests(test_id TEXT,capa_id TEXT,reproducer_id TEXT,registered_revision TEXT);
                CREATE TABLE cre_reproducer_runs(run_id TEXT,reproducer_id TEXT,revision TEXT,role TEXT,
                                                 exit_code INTEGER,verdict TEXT);
            """)
            for cid, rpr, state, cause, receipt in (
                    ("CAPA-281", old, "REOPENED", "HYPOTHESIS", "historic-fix"),
                    ("CAPA-283", correct, "EFFECTIVENESS_OBSERVING", "VERIFIED", "new-fix")):
                record = {"state": state, "root_cause_status": cause, "reproducer_id": rpr,
                          "root_cause_evidence_refs": [f"reproducer-run:{receipt}"], "prevention_test_id": rpr}
                db.execute("INSERT INTO cre_capa VALUES (?,?,?,?)", (cid, json.dumps(record), state, cause))
                db.executemany("INSERT INTO cre_capa_links VALUES (?,?,?)", [
                    (cid, "WORK_ORDER", order_id),
                    (cid, "FAILURE_KEY", "WORK|TIMM|SWE.1|FACTORY_DEFECT|INSPECTION_FAIL"),
                    (cid, "FIX_REVISION", old_fix if rpr == old else target),
                ])
            diagnosis = {"order_id": order_id, "failed_revision": failed,
                         "diagnostic_receipt": "reproducer-run:diagnostic-source"}
            db.execute("INSERT INTO cre_capa_links VALUES (?,?,?)",
                       ("CAPA-281", "WORK_ORDER_CAUSE_REFUTATION", json.dumps(diagnosis)))
            db.executemany("INSERT INTO cre_reproducer_runs VALUES (?,?,?,?,?,?)", [
                ("historic-fix", old, old_fix, "CANDIDATE", 0, "SYMPTOM_ABSENT"),
                ("diagnostic-source", old, failed, "DIAGNOSTIC", 0, "SYMPTOM_ABSENT"),
                ("diagnostic-target", old, target, "DIAGNOSTIC", 0, "SYMPTOM_ABSENT"),
                ("real-failure", correct, failed, "BASELINE", 1, "SYMPTOM_PRESENT"),
                ("new-fix", correct, target, "CANDIDATE", 0, "SYMPTOM_ABSENT"),
            ])
            decision = {"decision": "ELIGIBLE_FOR_OFFLINE_REVIEW", "evaluator_kind": "INDEPENDENT_DETERMINISTIC_RUNNER",
                        "hard_gates": [{"name": "reproducer", "result": "PASS",
                                        "evidence_refs": ["reproducer-run:new-fix"]}]}
            db.execute("INSERT INTO cre_promotion_decisions VALUES (?,?,?,?)",
                       ("promotion", target, failed, json.dumps(decision)))
            db.execute("INSERT INTO cre_prevention_tests VALUES (?,?,?,?)", (correct, "CAPA-283", correct, target))
        gate = FactoryRetryGate(path, lambda fix, rev: fix == rev or (fix, rev) == (old_fix, failed))
        return gate.blocked(attempt, target)


def test_factory_retry_uses_the_cause_demonstrated_for_this_order():
    assert replay() is None


if __name__ == "__main__":
    reason = replay()
    if reason == "WAITING_CAPA_VERIFICATION:CAPA-281":
        print("SYMPTOM_PRESENT:UNRELATED_CAPA_BLOCKS_QUALIFIED_RETRY")
        raise SystemExit(1)
    assert reason is None, reason
    print("SYMPTOM_ABSENT")
