"""A product job must bind the real work-order workspace, not the attempt's pending placeholder.

The private launch rehearsal found every durable product refusing at native admission with
SOURCE_WORKSPACE_MISMATCH, because attempts only become `workorder:<name>` after launch.
"""
from pathlib import Path
import os
import stat

import pytest
from forge_factory.afo import product_job as P
from forge_factory.afo.durable import Refused, canonical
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
def stage_receipt_directory(tmp_path):
    final = tmp_path / P._STAGE_ADOPTION
    stage = tmp_path / P._STAGE_ADOPTION_PENDING
    record = {"schema": "forge-c/private-stage-adoption/1", "fixture": "canonical model-free adoption"}
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield fd, final, stage, record
    finally:
        os.close(fd)


def stage_retain(fixture, authorize=lambda: None):
    fd, _, _, record = fixture
    return P.retain_private_stage_adoption(fd, record, authorize=authorize)


def stage_refuse(fixture, authorize=lambda: None, reason=P._STAGE_ADOPTION_REFUSED):
    with pytest.raises(Refused, match=reason) as exc:
        stage_retain(fixture, authorize)
    assert exc.value.detail == "" and exc.value.__suppress_context__


def test_stage_adoption_receipt_publication_and_exact_replay(stage_receipt_directory):
    fd, final, stage, record = stage_receipt_directory
    product = {"fixture": "original private product binding"}
    product_inode = P.install(final.parent, product, run_directory_fd=fd)
    (final.parent / "unrelated").write_text("preserved")
    inode = stage_retain(stage_receipt_directory)
    assert final.read_bytes() == canonical(record) and not stage.exists()
    assert stat.S_IMODE(final.stat().st_mode) == 0o400 and final.stat().st_uid == os.getuid() and final.stat().st_nlink == 1
    assert P.verify_private_stage_adoption(fd, record) == stage_retain(stage_receipt_directory) == inode
    assert P.verify_private_binding(fd, product) == product_inode and (final.parent / "unrelated").read_text() == "preserved"


@pytest.mark.parametrize("prefix", [0, 5, None])
def test_stage_adoption_recovers_only_exact_canonical_prefix(stage_receipt_directory, prefix):
    _, final, stage, record = stage_receipt_directory
    stage.write_bytes(canonical(record)[:prefix])
    stage.chmod(0o600)
    stage_retain(stage_receipt_directory)
    assert final.read_bytes() == canonical(record) and not stage.exists()


@pytest.mark.parametrize("kind", ["partial_conflict", "durable_conflict", "final_conflict", "wrong_mode", "symlink", "hardlink", "oversized"])
def test_stage_adoption_conflicting_or_unsafe_files_refuse(stage_receipt_directory, kind):
    _, final, stage, record = stage_receipt_directory
    target = final if kind in ("final_conflict", "wrong_mode", "symlink", "hardlink") else stage
    if kind == "symlink":
        other = final.parent / "other"
        other.write_bytes(canonical(record))
        target.symlink_to(other)
    else:
        target.write_bytes(b"corrupt" if kind.endswith("conflict") else b"x" * 16385 if kind == "oversized" else canonical(record))
        target.chmod(0o600 if kind in ("partial_conflict", "wrong_mode") else 0o400)
        if kind == "hardlink":
            os.link(target, target.with_name("other"))
    before = target.lstat().st_ino, target.read_bytes()
    stage_refuse(stage_receipt_directory)
    assert (target.lstat().st_ino, target.read_bytes()) == before


def test_stage_adoption_body_size_refused_before_writing(stage_receipt_directory):
    fd, final, stage, record = stage_receipt_directory
    with pytest.raises(Refused, match=P._STAGE_ADOPTION_REFUSED):
        P.retain_private_stage_adoption(fd, {**record, "large": "x" * 16384}, authorize=lambda: None)
    assert not final.exists() and not stage.exists()


@pytest.mark.parametrize("boundary", ["before_link", "after_link", "before_unlink_sync", "after_unlink_sync"])
def test_stage_adoption_recovers_exact_interrupted_publication(stage_receipt_directory, monkeypatch, boundary):
    _, final, stage, record = stage_receipt_directory
    real_link, real_fsync = os.link, os.fsync

    def interrupted_link(*args, **kwargs):
        if boundary == "before_link":
            raise OSError("fixture before link")
        real_link(*args, **kwargs)
        if boundary == "after_link":
            raise OSError("fixture after link")

    def interrupted_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode) and final.exists():
            if boundary == "before_unlink_sync" and stage.exists() or boundary == "after_unlink_sync" and not stage.exists():
                raise OSError("fixture directory sync")
        real_fsync(fd)

    with monkeypatch.context() as scoped:
        scoped.setattr(P.os, "link", interrupted_link)
        scoped.setattr(P.os, "fsync", interrupted_sync)
        stage_refuse(stage_receipt_directory)
    retained = final if final.exists() else stage
    before = retained.stat().st_dev, retained.stat().st_ino
    assert retained.read_bytes() == canonical(record)
    assert stage_retain(stage_receipt_directory) == before
    assert final.read_bytes() == canonical(record) and not stage.exists()


@pytest.mark.parametrize("failure", ["noncallable", "non_none", "exception", "refused"])
def test_stage_adoption_requires_owner_authorization(stage_receipt_directory, failure):
    _, final, stage, _ = stage_receipt_directory

    def authorize():
        if failure == "non_none":
            return False
        if failure == "exception":
            raise RuntimeError("fixture-secret")
        raise Refused("FIXTURE_AUTHORITY_EXPIRED", "fixture-private-detail")

    stage_refuse(stage_receipt_directory, False if failure == "noncallable" else authorize,
                 reason="FIXTURE_AUTHORITY_EXPIRED" if failure == "refused" else P._STAGE_ADOPTION_REFUSED)
    assert not stage.exists() and not final.exists()


@pytest.mark.parametrize("boundary", ["before_link", "after_publication"])
def test_stage_adoption_authority_refusal_never_acknowledges(stage_receipt_directory, boundary):
    _, final, stage, record = stage_receipt_directory

    def deny():
        if (boundary == "before_link" and stage.exists() and not final.exists() or
                boundary == "after_publication" and final.exists() and not stage.exists()):
            raise Refused("FIXTURE_AUTHORITY_EXPIRED")

    stage_refuse(stage_receipt_directory, deny, "FIXTURE_AUTHORITY_EXPIRED")
    retained = final if final.exists() else stage
    assert retained.read_bytes() == canonical(record)
    before = retained.stat().st_ino
    assert stage_retain(stage_receipt_directory)[1] == before


@pytest.mark.parametrize("target_name", ["stage", "final"])
def test_same_body_inode_substitution_across_callback_refused(stage_receipt_directory, target_name):
    _, final, stage, record = stage_receipt_directory
    if target_name == "final":
        stage_retain(stage_receipt_directory)
    calls = []

    def substitute():
        calls.append(True)
        target = stage if target_name == "stage" else final
        if (target.exists() and target_name == "stage" and not final.exists() or
                target_name == "final" and len(calls) == 2):
            target.rename(target.with_name("retained-original"))
            target.write_bytes(canonical(record))
            target.chmod(0o400)

    stage_refuse(stage_receipt_directory, substitute)
    original = final.parent / "retained-original"
    target = stage if target_name == "stage" else final
    assert original.read_bytes() == target.read_bytes() == canonical(record)
    assert original.stat().st_ino != target.stat().st_ino


@pytest.mark.parametrize("replay", [False, True])
def test_same_inode_revision_changed_during_final_authorization_refused(stage_receipt_directory, replay):
    _, final, stage, record = stage_receipt_directory
    if replay:
        stage_retain(stage_receipt_directory)
    callbacks = []
    changed = []

    def revise():
        callbacks.append(True)
        if final.exists() and not stage.exists() and (not replay or len(callbacks) == 2):
            before = final.stat()
            os.utime(final, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
            changed.append(before)

    stage_refuse(stage_receipt_directory, revise)
    assert len(changed) == 1
    after = final.stat()
    assert after.st_ino == changed[0].st_ino and after.st_mtime_ns != changed[0].st_mtime_ns
    assert final.read_bytes() == canonical(record)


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


def test_stage_adoption_current_revision_detects_same_bytes_substitution(stage_receipt_directory):
    fd, final, pending, record = stage_receipt_directory
    stage_retain(stage_receipt_directory)
    initial = P.private_stage_adoption_revision(fd, record)
    assert initial[:2] == P.verify_private_stage_adoption(fd, record)
    replacement = final.with_name("replacement")
    replacement.write_bytes(canonical(record))
    replacement.chmod(0o400)
    replacement.replace(final)
    assert P.private_stage_adoption_revision(fd, record) != initial
    current = P.private_stage_adoption_revision(fd, record)
    os.utime(final, ns=(final.stat().st_atime_ns, final.stat().st_mtime_ns + 1_000_000))
    assert P.private_stage_adoption_revision(fd, record) != current
    pending.write_bytes(canonical(record))
    pending.chmod(0o600)
    with pytest.raises(Refused, match=P._STAGE_ADOPTION_REFUSED):
        P.private_stage_adoption_revision(fd, record)
