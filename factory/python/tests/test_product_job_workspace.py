"""A product job must bind the real work-order workspace, not the attempt's pending placeholder.

The private launch rehearsal found every durable product refusing at native admission with
SOURCE_WORKSPACE_MISMATCH, because attempts only become `workorder:<name>` after launch.
"""
from pathlib import Path

import pytest
from forge_factory.afo import product_job as P
from forge_factory.afo.durable import Refused
from forge_factory.common import state_dir
from test_afo_m3_reconcile import admitted  # noqa: F401


def attempt(ref):
    return {"attempt_id": "afo-1-a1", "record": {"workspace_ref": ref}}


def test_pending_attempt_uses_the_named_work_order():
    ws = P.product_workspace(attempt("pending:afo-1-a1"), "WO-F014-SWE6-X-L1")
    assert ws == state_dir() / "workorders/WO-F014-SWE6-X-L1/workspace"


def test_placeholder_never_reaches_a_path():
    assert "pending:" not in str(P.product_workspace(attempt("pending:afo-1-a1"), "WO-F014-SWE6-X-L1"))


def test_launched_attempt_keeps_its_recorded_workspace():
    ws = P.product_workspace(attempt("workorder:WO-F014-SWE6-X-L1"), None)
    assert ws == state_dir() / "workorders/WO-F014-SWE6-X-L1/workspace"


def test_named_work_order_cannot_disagree_with_a_launched_attempt():
    with pytest.raises(Refused, match="PRODUCT_WORKSPACE_REBOUND"):
        P.product_workspace(attempt("workorder:WO-F014-SWE6-X-L1"), "WO-F014-SWE6-X-L2")


@pytest.mark.parametrize("name", ["", "../escape", "a/b", ".", ".."])
def test_unsafe_work_order_name_refuses_before_a_path_exists(name):
    with pytest.raises(Refused, match="PRODUCT_WORKSPACE_NAME_INVALID"):
        P.product_workspace(attempt("pending:afo-1-a1"), name)


def test_pending_attempt_without_a_name_refuses_instead_of_binding_the_placeholder():
    with pytest.raises(Refused, match="PRODUCT_WORKSPACE_NAME_REQUIRED"):
        P.product_workspace(attempt("pending:afo-1-a1"), None)


def test_dispatch_passes_the_launch_name():
    source = (Path(P.__file__).parent / "dispatch.py").read_text()
    assert "work_order=name)" in source


@pytest.fixture
def ordinary_product(admitted):
    import time

    from forge_factory.afo import policy
    from forge_factory.afo.mission_ledger import MissionLedger

    store, oid, aid, _ = admitted
    ledger = MissionLedger(store)
    ledger.register("fixture", "fixture", {
        "max_attempts": 2, "max_jobs": 2, "max_requests": 2, "max_tokens": 1_000_000,
        "max_tools": 1, "max_corrections": 1, "deadline": time.time() + 300,
    }, "FIXTURE", authorize=lambda *_: True)
    ledger.link("fixture", oid)
    args = (store, store.order(oid), store.attempts(oid)[0], "a" * 32, {"model": "fixture"}, policy.load())
    return store, aid, ledger, args


@pytest.mark.parametrize("retained_owner", [True, False])
def test_ordinary_prepare_recovers_bookkeeping_after_an_interrupted_legacy_booking(ordinary_product, retained_owner):
    from forge_factory.afo.execution_lifecycle import Executions

    store, _, ledger, args = ordinary_product
    job = P.prepare(*args, work_order="WO-FIXTURE")
    before = ledger.snapshot("fixture")
    execution = Executions(store).get(job["job_id"])
    with store.tx() as c:
        c.execute("DELETE FROM afo_execution_liveness WHERE job_id=?", (job["job_id"],))
        if not retained_owner:
            c.execute("UPDATE afo_resource_ownership SET holder=NULL WHERE resource='inference'")
    assert P.prepare(*args, work_order="WO-FIXTURE") == job
    repaired = Executions(store).get(job["job_id"])
    assert repaired["admission_state"] == "RESERVED" and repaired["resource_lease"] == "HELD"
    assert repaired["lease_epoch"] == execution["lease_epoch"] + (not retained_owner)
    assert ledger.snapshot("fixture") == before


def test_foreign_holder_does_not_leave_an_ordinary_product_reservation(ordinary_product):
    store, aid, ledger, args = ordinary_product
    ledger.execution("fixture", "fixture-foreign-job", "DIAGNOSIS", reserved_tokens=1)
    ledger.acquire_inference("fixture-foreign-job", "fixture")
    before = ledger.snapshot("fixture")
    with pytest.raises(Refused, match="INFERENCE_EXECUTION_BUSY"):
        P.prepare(*args, work_order="WO-FIXTURE")
    assert ledger.snapshot("fixture") == before
    with store.tx() as c:
        assert c.execute("SELECT 1 FROM afo_product_jobs WHERE job_id=?", (P._job_id(aid),)).fetchone() is None


@pytest.mark.parametrize("command_state", ["ACKED", "UNKNOWN", "QUARANTINED"])
def test_ordinary_prepare_does_not_repair_a_job_with_dispatch_evidence(ordinary_product, command_state):
    store, aid, ledger, args = ordinary_product
    job = P.prepare(*args, work_order="WO-FIXTURE")
    before = ledger.snapshot("fixture")
    with store.tx() as c:
        c.execute("DELETE FROM afo_execution_liveness WHERE job_id=?", (job["job_id"],))
        c.execute("UPDATE afo_commands_outbox SET state=? WHERE attempt_id=?", (command_state, aid))
    with pytest.raises(Refused, match="PRODUCT_RESERVATION_HISTORY_UNPROVEN"):
        P.prepare(*args, work_order="WO-FIXTURE")
    assert ledger.snapshot("fixture") == before


def test_ordinary_prepare_does_not_create_new_accounting_for_an_existing_job(ordinary_product):
    store, _, ledger, args = ordinary_product
    job = P.prepare(*args, work_order="WO-FIXTURE")
    with store.tx() as c:
        c.execute("DELETE FROM afo_execution_liveness WHERE job_id=?", (job["job_id"],))
        c.execute("DELETE FROM afo_mission_executions WHERE identity=?", (job["job_id"],))
    before = ledger.snapshot("fixture")
    with pytest.raises(Refused, match="PRODUCT_RESERVATION_HISTORY_UNPROVEN"):
        P.prepare(*args, work_order="WO-FIXTURE")
    assert ledger.snapshot("fixture") == before


def test_ordinary_prepare_refuses_a_job_with_a_different_serialized_id(ordinary_product):
    from forge_factory.afo.durable import canonical

    store, _, ledger, args = ordinary_product
    job = P.prepare(*args, work_order="WO-FIXTURE")
    before = ledger.snapshot("fixture")
    with store.tx() as c:
        c.execute("DELETE FROM afo_execution_liveness WHERE job_id=?", (job["job_id"],))
        c.execute("UPDATE afo_product_jobs SET record=? WHERE job_id=?",
                  (canonical({**job, "job_id": "unrelated-fixture-job"}).decode(), job["job_id"]))
    with pytest.raises(Refused, match="PRODUCT_JOB_REBOUND"):
        P.prepare(*args, work_order="WO-FIXTURE")
    assert ledger.snapshot("fixture") == before


def test_ordinary_prepare_preserves_a_released_execution(ordinary_product):
    from forge_factory.afo.execution_lifecycle import Executions

    store, _, ledger, args = ordinary_product
    job = P.prepare(*args, work_order="WO-FIXTURE")
    executions = Executions(store)
    executions.dispatch_intent(job["job_id"])
    before = executions.not_dispatched(job["job_id"], failure_type="FIXTURE_NO_NATIVE_EFFECT")
    assert before["resource_lease"] == "RELEASED"
    charge = ledger.snapshot("fixture")
    assert P.prepare(*args, work_order="WO-FIXTURE") == job
    assert executions.get(job["job_id"]) == before
    assert ledger.snapshot("fixture") == charge
