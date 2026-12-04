"""Verified source receipts prevent retrying a pre-fix runtime after CAPA promotion."""
import copy
import hashlib
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace as S

import pytest
from forge_factory.afo import line_campaign as C
from forge_factory.afo import line_orders as O
from forge_factory.afo.line_verified_causes import FactoryRetryGate, Guard

BAD, FIX, BASE, GOOD, OTHER = (x * 40 for x in "abcde")
SOURCE = "WO-F014-CMP-SWE4-WWDGHAL-20261104-T1F"
PREVIOUS = "WO-F014-CMP-SWE3-WWDGHAL-20261104-T1E"
FP = "cfp1-verified-source-fixture"


def database(path):
    db = sqlite3.connect(path)
    db.executescript("""
      CREATE TABLE cre_capa(capa_id TEXT,record TEXT,state TEXT,root_cause_status TEXT);
      CREATE TABLE cre_capa_links(capa_id TEXT,kind TEXT,ref TEXT);
      CREATE TABLE cre_promotion_decisions(decision_id TEXT,candidate TEXT,baseline TEXT,record TEXT);
      CREATE TABLE cre_reproducer_runs(run_id TEXT,reproducer_id TEXT,revision TEXT,role TEXT,
                                     exit_code INTEGER,verdict TEXT);
    """)
    record = {"state": "EFFECTIVENESS_OBSERVING", "root_cause_status": "VERIFIED", "reproducer_id": "RPR-160",
              "incident_ids": ["cloud:" + SOURCE + ":DEF-001"]}
    db.execute("INSERT INTO cre_capa VALUES(?,?,?,?)",
               ("CAPA-160", json.dumps(record), record["state"], record["root_cause_status"]))
    db.executemany("INSERT INTO cre_capa_links VALUES(?,?,?)",
                   [("CAPA-160", "FIX_REVISION", FIX), ("CAPA-160", "FINGERPRINT", FP),
                    ("CAPA-160", "PROMOTION_DECISION", "pd-fix")])
    fix = {"decision": "ELIGIBLE_FOR_OFFLINE_REVIEW", "evaluator_kind": "INDEPENDENT_DETERMINISTIC_RUNNER",
           "hard_gates": [{"name": "reproducer", "result": "PASS",
                           "evidence_refs": ["reproducer-run:rr-base", "reproducer-run:rr-fix"]}]}
    good = {"decision": "ELIGIBLE_FOR_OFFLINE_REVIEW", "evaluator_kind": "INDEPENDENT_DETERMINISTIC_RUNNER",
            "hard_gates": [{"name": "prevention", "result": "PASS",
                            "evidence_refs": ["reproducer-run:rr-good"]}]}
    db.executemany("INSERT INTO cre_promotion_decisions VALUES(?,?,?,?)",
                   [("pd-fix", FIX, BASE, json.dumps(fix)), ("pd-good", GOOD, BAD, json.dumps(good))])
    db.executemany("INSERT INTO cre_reproducer_runs VALUES(?,?,?,?,?,?)", [
        ("rr-base", "RPR-160", BASE, "BASELINE", 1, "SYMPTOM_PRESENT"),
        ("rr-fix", "RPR-160", FIX, "CANDIDATE", 0, "SYMPTOM_ABSENT"),
        ("rr-actual-bad", "RPR-160", BAD, "BASELINE", 1, "SYMPTOM_PRESENT"),
        ("rr-good", "RPR-160", GOOD, "PREVENTION", 0, "SYMPTOM_ABSENT")])
    db.commit()
    return db


class Records:
    def __init__(self, db):
        self.cre_db = db
        self.source = O.Att(SOURCE, "SWE.4", 6, created=20, status="ENDED", verdict="NO", ended_at=21,
                            rec={"revision": BAD, "tag": "WWDGHAL", "source": PREVIOUS},
                            core={"class": "UNKNOWN", "fingerprint": FP, "cre_fingerprint": FP,
                                  "error_code": "UNCLASSIFIED", "upstream": []})
        self.earlier = copy.deepcopy(self.source)
        self.earlier.wo, self.earlier.n, self.earlier.created, self.earlier.ended_at = SOURCE[:-1] + "E", 5, 10, 11
        self.previous = O.Att(PREVIOUS, "SWE.3", 0, created=1, status="ENDED", verdict="PASS",
                              rec={"passed": {"SWE.3"}})
        self.attempts = [self.earlier, self.source]

    def phase_attempts(self, lineage, phase):
        return self.attempts if phase == "SWE.4" else []

    def attempt(self, wo, phase, n):
        return self.previous if wo == PREVIOUS else next(a for a in self.attempts if a.wo == wo)


def plan(records, revision=BAD, *, retry_gate=None, now=100):
    lineage = C.Lineage("CMP-TEST-1", "wwdg-hal", "ACTIVE", "wwdg", "WWDGHAL", "20261104-T1",
                        "STM32N6_WWDG_HAL", revision, "test-profile", "test-model", "ASPICE_ONLY", ("SWE.4",), 50,
                        start={"at": "SWE.4", "resume_from": PREVIOUS}, wo_prefix="WO-F014-CMP", sha256="f" * 64)
    campaign = C.Campaign(Path("fixture"), "fixture", lineage.campaign_id, "cloud", "0" * 64, None,
                          lineages=[lineage])
    line = S(resolve=lambda r: r, quality_supported=lambda r: True, spec_quality=lambda *a: (True, None))
    policy = S(get=lambda key, default=None: default)
    return O.Planner([campaign], records, line, policy, now, factory_retry_gate=retry_gate).run()[0]


@pytest.fixture
def case(tmp_path):
    path = tmp_path / "registry.sqlite3"
    db = database(path)
    yield db, Records(path)
    db.close()


def test_old_source_waits_without_reclassification_or_history_reset(case):
    db, records = case
    before = hashlib.sha256(records.cre_db.read_bytes()).hexdigest()
    p = plan(records)
    assert (p.state, p.reason, p.action, p.order) == ("WAITING", "WAITING_EXTERNAL_CHANGE:CAPA-160", None, None)
    assert p.strikes == 2 and records.source.core["class"] == "UNKNOWN"
    assert hashlib.sha256(records.cre_db.read_bytes()).hexdigest() == before


def test_qualified_replacement_gets_one_retry_then_adopts_queued_running_and_pass(case):
    _, records = case
    p = plan(records, GOOD)
    assert p.action == "PLACE" and p.order["resume_from"] == PREVIOUS and p.strikes == 2
    queued = O.Att(p.order["wo"], "SWE.4", 7, created=30, status="QUEUED", spec=p.order)
    records.attempts.append(queued)
    p = plan(records, GOOD)
    assert p.action == "LAUNCH" and p.order["wo"] == queued.wo
    queued.status, queued.rid = "RUNNING", "native-fixture"
    assert plan(records, GOOD).state == "RUNNING"
    queued.status, queued.verdict = "ENDED", "PASS"
    queued.rec = {"revision": GOOD, "tag": "WWDGHAL", "passed": {"SWE.4"}, "ws": None}
    p = plan(records, GOOD)
    assert p.state == "DONE" and p.strikes == 0 and len(records.attempts) == 3


def test_merely_different_unqualified_hash_cannot_release_hold(case):
    assert plan(case[1], OTHER).state == "WAITING"


def test_already_queued_retry_of_known_bad_source_is_held(case):
    records = case[1]
    records.attempts.append(O.Att("WO-F014-CMP-SWE4-WWDGHAL-20261104-T1G", "SWE.4", 7,
                                created=30, status="QUEUED", spec={"revision": BAD}))
    p = plan(records)
    assert p.state == "WAITING" and p.order is None and p.strikes == 2


@pytest.mark.parametrize("sql", [
    "UPDATE cre_capa SET root_cause_status='UNRESOLVED'",
    "DELETE FROM cre_capa_links WHERE kind='FIX_REVISION'",
    "DELETE FROM cre_capa_links WHERE kind='PROMOTION_DECISION'",
    "DELETE FROM cre_reproducer_runs WHERE run_id='rr-actual-bad'",
    "UPDATE cre_reproducer_runs SET role='CANDIDATE' WHERE run_id='rr-actual-bad'",
    "UPDATE cre_reproducer_runs SET exit_code=2 WHERE run_id='rr-actual-bad'",
    "DELETE FROM cre_reproducer_runs WHERE run_id='rr-fix'",
])
def test_unproved_closed_capa_never_becomes_active_cause(case, sql):
    db, records = case
    db.execute(sql); db.commit()
    assert plan(records).action == "PLACE"


@pytest.mark.parametrize("sql", [
    "DELETE FROM cre_reproducer_runs WHERE run_id='rr-good'",
    "UPDATE cre_reproducer_runs SET reproducer_id='RPR-999' WHERE run_id='rr-good'",
    "UPDATE cre_reproducer_runs SET revision='wrong' WHERE run_id='rr-good'",
    "UPDATE cre_reproducer_runs SET role='BASELINE' WHERE run_id='rr-good'",
    "UPDATE cre_promotion_decisions SET record='{}' WHERE decision_id='pd-good'",
    "UPDATE cre_promotion_decisions SET record='malformed' WHERE decision_id='pd-good'",
])
def test_replacement_needs_exact_eligible_prevention_receipt(case, sql):
    db, records = case
    db.execute(sql); db.commit()
    assert plan(records, GOOD).state == "WAITING"


def test_receipt_outside_eligible_decision_cannot_release(case):
    db, records = case
    raw = json.loads(db.execute("SELECT record FROM cre_promotion_decisions WHERE decision_id='pd-good'").fetchone()[0])
    raw["hard_gates"][0]["evidence_refs"] = []
    db.execute("UPDATE cre_promotion_decisions SET record=? WHERE decision_id='pd-good'", (json.dumps(raw),)); db.commit()
    assert plan(records, GOOD).state == "WAITING"


def test_unrelated_fingerprint_or_source_revision_is_not_reclassified(case):
    records = case[1]
    records.source.core["cre_fingerprint"] = "unrelated"
    assert plan(records).action == "PLACE"
    records.source.core["cre_fingerprint"] = FP
    records.source.rec["revision"] = GOOD
    assert plan(records, GOOD).action == "PLACE"


def test_more_than_three_strikes_still_escalates(case):
    records = case[1]
    for n in (7, 8):
        extra = copy.deepcopy(records.source)
        extra.wo, extra.n, extra.created, extra.ended_at = SOURCE + str(n), n, n * 10, n * 10 + 1
        records.attempts.append(extra)
    p = plan(records)
    assert p.state == "ESCALATED" and p.reason == "SAME_ISSUE_EXCEEDED_3" and p.strikes == 4


def test_absent_registry_is_read_only_and_leaves_legacy_behavior(case, tmp_path):
    records = case[1]
    records.cre_db = tmp_path / "not-created.sqlite3"
    assert plan(records).action == "PLACE" and not records.cre_db.exists()
    assert Guard(None).causes == []


def test_lost_registry_cannot_release_a_previously_proven_source_hold(case):
    _, records = case
    guard = Guard(records.cre_db)
    assert guard.causes
    records.cre_db.rename(records.cre_db.with_suffix(".unavailable"))
    assert guard.blocked(records.source, GOOD, records) == "WAITING_EXTERNAL_CHANGE:CAPA-160"


def test_signed_fixture_dry_placer_passes_configured_registry_without_placing(case, tmp_path, monkeypatch):
    """Real signature verification in a private synthetic fixture; no owner/runtime grant is changed."""
    import test_line_conductor_m3 as M3

    root = tmp_path / "signed-fixture"
    root.mkdir()
    env = M3.env.__wrapped__(root, monkeypatch)
    env["line"].revs[BAD] = BAD
    M3.write_campaign(env, [M3.lineage("wwdg-hal", "WWDGHAL", "20261104-T1", factory_revision=BAD,
                                      phases=["SWE.4"], start={"at": "SWE.4", "resume_from": PREVIOUS})])
    M3.grant(env)
    policy = O.load_policy(root / "line-policy.yaml")
    authorization = O.verify_grant(policy, now=env["clock"](), base=root / "auth", allowed_signers=env["signers"])
    assert authorization.allow
    registry, records = case[1].cre_db, case[1]
    records.cre_db = None  # the production cycle must supply its explicitly configured registry

    class ReplayPlacer(O.Placer):
        def _records(self, now, capa_of):
            return records

    placer = ReplayPlacer(env["line"], dry_run=True, campaigns_dir=env["camp"], policy_path=root / "line-policy.yaml",
                           auth_base=root / "auth", allowed_signers=env["signers"], clock=env["clock"],
                           capa_of={}, cre_db=registry)
    result = placer.cycle()
    assert result["mode"] == "DRY_RUN" and result["authorization"]["code"] == "AUTH_OK"
    assert result["lineages"][0]["reason"] == "WAITING_EXTERNAL_CHANGE:CAPA-160"
    assert result["lineages"][0]["strikes"]["count"] == 2 and not env["line"].launched


@pytest.fixture
def open_capa(case):
    db, records = case
    db.execute("DELETE FROM cre_capa_links")
    db.execute("DELETE FROM cre_capa")
    db.execute("CREATE TABLE cre_prevention_tests "
               "(test_id TEXT,capa_id TEXT,reproducer_id TEXT,registered_revision TEXT)")
    db.execute("INSERT INTO cre_capa VALUES(?,?,?,?)",
               ("CAPA-273", "{}", "TRIAGED", "HYPOTHESIS"))
    db.executemany("INSERT INTO cre_capa_links VALUES(?,?,?)", [
        ("CAPA-273", "WORK_ORDER", SOURCE),
        ("CAPA-273", "FAILURE_KEY", "WORK|WWDGHAL|SWE.4|FACTORY_DEFECT|INSPECTION_FAIL"),
    ])
    db.commit()
    gate = FactoryRetryGate(records.cre_db, lambda fix, target: fix == target or (fix, target) == (FIX, GOOD))
    return db, records, gate


def held(p):
    return (p.state, p.reason, p.action, p.order) == (
        "WAITING", "WAITING_CAPA_VERIFICATION:CAPA-273", None, None)


def test_open_capa_blocks_a_new_sha_and_the_expired_suspect_timer(open_capa):
    _, records, gate = open_capa
    records.source.core.update({"class": "FACTORY_DEFECT", "suspected": True})
    assert held(plan(records, OTHER, retry_gate=gate))
    assert held(plan(records, BAD, retry_gate=gate, now=O.SUSPECTED_WAIT_S + 50))


def test_open_capa_blocks_a_prequeued_retry_but_preserves_running_work(open_capa):
    _, records, gate = open_capa
    new = O.Att(SOURCE[:-1] + "G", "SWE.4", 7, created=30, status="QUEUED", spec={"revision": OTHER})
    records.attempts.append(new)
    assert held(plan(records, OTHER, retry_gate=gate))
    new.status = "RUNNING"
    assert plan(records, OTHER, retry_gate=gate).state == "RUNNING"


def verified(db):
    rpr = "AFO-tim-case"
    record = {"state": "EFFECTIVENESS_OBSERVING", "root_cause_status": "VERIFIED",
              "reproducer_id": rpr, "prevention_test_id": "prevention:" + rpr,
              "root_cause_evidence_refs": ["reproducer-run:rr-base", "reproducer-run:rr-fix"]}
    db.execute("UPDATE cre_capa SET record=?,state=?,root_cause_status=?",
               (json.dumps(record), record["state"], record["root_cause_status"]))
    db.execute("INSERT INTO cre_capa_links VALUES(?,?,?)", ("CAPA-273", "FIX_REVISION", FIX))
    db.execute("UPDATE cre_reproducer_runs SET reproducer_id=?", (rpr,))
    db.execute("INSERT INTO cre_prevention_tests VALUES(?,?,?,?)",
               (record["prevention_test_id"], "CAPA-273", rpr, FIX))
    db.commit()


def test_verified_fix_requires_independent_evidence_on_the_exact_retry_revision(open_capa):
    db, records, gate = open_capa
    verified(db)
    assert plan(records, FIX, retry_gate=gate).action == "PLACE"
    assert plan(records, GOOD, retry_gate=gate).action == "PLACE"
    assert held(plan(records, OTHER, retry_gate=gate))
    db.execute("DELETE FROM cre_reproducer_runs WHERE run_id='rr-good'")
    db.commit()
    assert held(plan(records, GOOD, retry_gate=gate))


@pytest.mark.parametrize("mutation", [
    "DELETE FROM cre_reproducer_runs WHERE run_id='rr-actual-bad'",
    "UPDATE cre_reproducer_runs SET role='REGRESSION' WHERE run_id='rr-actual-bad'",
    "UPDATE cre_reproducer_runs SET exit_code=2 WHERE run_id='rr-fix'",
    "UPDATE cre_prevention_tests SET test_id='some-other-test'",
    "UPDATE cre_capa SET state='REOPENED'",
])
def test_incomplete_or_reopened_corrective_action_cannot_release(open_capa, mutation):
    db, records, gate = open_capa
    verified(db)
    db.execute(mutation)
    db.commit()
    assert held(plan(records, FIX, retry_gate=gate))


def test_staged_prevention_can_be_verified_by_the_owner_observer(open_capa):
    db, records, gate = open_capa
    verified(db)
    db.execute("UPDATE cre_promotion_decisions SET record=? WHERE decision_id='pd-fix'",
               (json.dumps({"decision": "ELIGIBLE_FOR_OFFLINE_REVIEW",
                            "evaluator_kind": "INDEPENDENT_DETERMINISTIC_RUNNER", "hard_gates": []}),))
    db.commit()
    assert held(plan(records, FIX, retry_gate=gate))
    db.execute("INSERT INTO cre_reproducer_runs VALUES(?,?,?,?,?,?)",
               ("rr-staged", "AFO-tim-case", FIX, "REGRESSION", 0, "SYMPTOM_ABSENT"))
    db.commit()
    assert plan(records, FIX, retry_gate=gate).action == "PLACE"


def test_unavailable_registry_blocks_factory_failures_and_leaves_unrelated_retries(open_capa, tmp_path):
    _, records, _ = open_capa
    missing = tmp_path / "no-registry"
    gate = FactoryRetryGate(missing, lambda fix, target: fix == target)
    source = records.source
    source.core["class"] = "FACTORY_DEFECT"
    assert plan(records, OTHER, retry_gate=gate).reason == "WAITING_CAPA_VERIFICATION:EVIDENCE_UNAVAILABLE"
    assert not missing.exists()
    source.core["class"] = "PRODUCT"
    assert plan(records, OTHER, retry_gate=gate).action == "PLACE"


def test_unclassified_failure_requires_diagnosis_before_retry(open_capa):
    db, records, gate = open_capa
    db.execute("DELETE FROM cre_capa_links WHERE kind='WORK_ORDER'")
    db.commit()
    assert records.source.core["class"] == "UNKNOWN"
    assert plan(records, OTHER, retry_gate=gate).reason == "WAITING_CAPA_VERIFICATION:CAPA_REQUIRED"


def test_inspector_diagnosis_requires_an_exact_capa_key(open_capa):
    db, records, gate = open_capa
    core = records.source.core
    core["error_code"] = "INSPECTOR_CHECK_RETRY_EXHAUSTED:SWE1-05:REPAIR_OWNER_REQUIRED"
    core["capa"] = "CAPA-273"
    core["class"] = "FACTORY_DEFECT"
    assert gate.blocked(records.source, FIX) == "WAITING_CAPA_VERIFICATION:CAPA_REQUIRED"
    db.execute("INSERT INTO cre_capa_links VALUES(?,?,?)", (
        "CAPA-273", "FAILURE_KEY", "WORK|WWDGHAL|SWE.4|FACTORY_DEFECT|" + core["error_code"]))
    db.commit()
    assert gate.blocked(records.source, FIX) == "WAITING_CAPA_VERIFICATION:CAPA-273"


@pytest.fixture
def refuted_capa(open_capa):
    db, records, gate = open_capa
    verified(db)
    record = {"state": "REOPENED", "root_cause_status": "HYPOTHESIS", "reproducer_id": "AFO-older-fault",
              "root_cause_evidence_refs": ["reproducer-run:rr-older-fix"]}
    db.execute("INSERT INTO cre_capa VALUES(?,?,?,?)",
               ("CAPA-272", json.dumps(record), record["state"], record["root_cause_status"]))
    old_fix = "f" * 40
    scope = {"order_id": SOURCE, "failed_revision": BAD, "diagnostic_receipt": "reproducer-run:rr-ruled-out"}
    db.executemany("INSERT INTO cre_capa_links VALUES(?,?,?)", [
        ("CAPA-272", "WORK_ORDER", SOURCE),
        ("CAPA-272", "FAILURE_KEY", "WORK|WWDGHAL|SWE.4|FACTORY_DEFECT|INSPECTION_FAIL"),
        ("CAPA-272", "FIX_REVISION", old_fix),
        ("CAPA-272", "WORK_ORDER_CAUSE_REFUTATION", json.dumps(scope)),
    ])
    db.executemany("INSERT INTO cre_reproducer_runs VALUES(?,?,?,?,?,?)", [
        ("rr-older-fix", "AFO-older-fault", old_fix, "CANDIDATE", 0, "SYMPTOM_ABSENT"),
        ("rr-ruled-out", "AFO-older-fault", BAD, "DIAGNOSTIC", 0, "SYMPTOM_ABSENT"),
        ("rr-still-absent", "AFO-older-fault", GOOD, "DIAGNOSTIC", 0, "SYMPTOM_ABSENT"),
    ])
    db.commit()
    includes = gate.includes
    gate.includes = lambda fix, target: (fix, target) == (old_fix, BAD) or includes(fix, target)
    return db, records, gate


def test_scoped_diagnosis_preserves_history_and_allows_qualified_retry(refuted_capa):
    _, records, gate = refuted_capa
    before = records.cre_db.read_bytes()
    assert plan(records, GOOD, retry_gate=gate).action == "PLACE"
    assert records.cre_db.read_bytes() == before
    assert gate.blocked(records.source, FIX) == "WAITING_CAPA_VERIFICATION:CAPA-272"


@pytest.mark.parametrize("mutation", [
    "UPDATE cre_capa_links SET ref='{}' WHERE kind='WORK_ORDER_CAUSE_REFUTATION'",
    "UPDATE cre_capa_links SET ref=replace(ref,'T1F','T1E') WHERE kind='WORK_ORDER_CAUSE_REFUTATION'",
    "UPDATE cre_reproducer_runs SET role='CANDIDATE' WHERE run_id='rr-ruled-out'",
    "UPDATE cre_reproducer_runs SET reproducer_id='AFO-elsewhere' WHERE run_id='rr-ruled-out'",
    "UPDATE cre_reproducer_runs SET revision='elsewhere' WHERE run_id='rr-ruled-out'",
    "UPDATE cre_reproducer_runs SET verdict='SYMPTOM_PRESENT',exit_code=1 WHERE run_id='rr-still-absent'",
    "DELETE FROM cre_reproducer_runs WHERE run_id='rr-older-fix'",
])
def test_refutation_needs_exact_noncontradictory_proof(refuted_capa, mutation):
    db, records, gate = refuted_capa
    db.execute(mutation)
    db.commit()
    assert gate.blocked(records.source, GOOD) == "WAITING_CAPA_VERIFICATION:CAPA-272"


def test_refutation_alone_cannot_release_a_failed_order(refuted_capa):
    db, records, gate = refuted_capa
    db.execute("UPDATE cre_capa SET state='REOPENED' WHERE capa_id='CAPA-273'")
    db.commit()
    assert gate.blocked(records.source, GOOD) == "WAITING_CAPA_VERIFICATION:CAPA-273"
    db.execute("DELETE FROM cre_capa_links WHERE capa_id='CAPA-273'")
    db.commit()
    assert gate.blocked(records.source, GOOD) == "WAITING_CAPA_VERIFICATION:CAPA_REQUIRED"
