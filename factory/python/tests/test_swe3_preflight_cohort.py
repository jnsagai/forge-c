import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
import yaml

from forge_factory.afo import authz, policy
from forge_factory.afo.durable import Refused
from forge_factory.afo.operations import Intent
from forge_factory.common import REPO_ROOT, canonical_json, sha256_bytes
from forge_factory.lrtx import swe3_order, swe3_phase, swe3_preflight_cohort as cohort, swe3_preflight_progress as progress
from forge_factory.lrtx import swe3_tasks as tasks
from forge_factory.lrtx.heterogeneous_preflight import MANAGED_ROOT_PREFIX, ManagedOutput, identity, lease


def _write(path, raw):
    path.write_bytes(raw)
    path.chmod(0o600)


@pytest.fixture
def create_case(tmp_path, monkeypatch):
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_RECORD", raising=False)
    monkeypatch.delenv("FORGE_OWNER_DEVELOPMENT_SHA256", raising=False)
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))

    def create(*, retained_bytes=20_000, native=False, grant_action="het_preflight_check", malformed_worker_policy=False,
               resources=None, elapsed_ms=5000, absolute=False, toolchain=None, attempts=1, checks=2,
               render_archive=None, cycle_checks=3, waived=False):
        replay = tmp_path / "private-replay"
        orders, auth_dir = replay / "orders", replay / "authority"
        root = replay / (MANAGED_ROOT_PREFIX + "1" * 32)
        output = root / "preflight"
        for directory in (replay, orders, auth_dir, root, output):
            directory.mkdir(mode=0o700)
        _write(root / "worker.lock", b"")
        if native:
            archive = os.environ.get("FORGE_HET_NATIVE_REVIEW_FIXTURE")
            if not archive:
                pytest.skip("Set FORGE_HET_NATIVE_REVIEW_FIXTURE for native order preparation")
            original = swe3_order.load_order(archive)
            architecture = os.environ.get("FORGE_HET_NATIVE_REVIEW_ARCHITECTURE", original["architecture"])
            monkeypatch.setenv("FORGE_STATE_DIR", str(replay / "factory-state"))
            workspace, _ = swe3_order.prepare("COHORT-REPLAY", architecture, "local-rtx-v2-omniverse2-ornith-q38-mtp3",
                                               state=orders, preflight_root=root)
            detail = workspace.parent / "detailed-design"
            order = swe3_order.load_order(detail)
            unit = order["units"][0]
            assert order["input_receipt"] == original["input_receipt"] and unit == original["units"][0]
            scope = f"{unit['id']}-{unit['operations'][0]['operation']}"
            receipt = swe3_phase.checkpoint(Path(archive), original, scope, "operation-specifications")
        else:
            detail = orders / "COHORT-REPLAY" / "detailed-design"
            detail.parent.mkdir(mode=0o700)
            detail.mkdir(mode=0o700)
            order = {"schema": "forge-c/swe3-grouped-order/1", "work_order": detail.parent.name,
                     "input_receipt": identity("accepted-fixture"), "preflight": progress.prepare_binding(detail, root),
                     "units": [{"id": "SWU-LL-01", "component": "LL_Serial", "operations": [{"operation": "LL_Serial_Reset"}]}]}
            order["order_sha256"] = identity(order)
            tasks.save(detail / "order.json", order)
            scope = "SWU-LL-01-LL_Serial_Reset"
            receipt = {"answer": {"items": [{"statement": "Use the approved value."}]}}
        swe3_phase.checkpoint(detail, order, scope, "operation-specifications", lambda: receipt)
        if render_archive:
            # Use exactly the five ready checkpoints from the isolated paired replay.
            (detail / "stages" / f"unit-{scope}-operation-specifications.json").unlink()
            archived = swe3_order.load_order(render_archive)
            assert order["input_receipt"] == archived["input_receipt"]
            for path in sorted((Path(render_archive) / "stages").glob("*.json")):
                record = tasks.read(path)
                historical = swe3_phase.checkpoint(Path(render_archive), archived, record["scope"], record["step"])
                swe3_phase.checkpoint(detail, order, record["scope"], record["step"], lambda: historical)
        intent = Intent(auth_dir / "operations.json")
        epoch = intent.set("RUNNING", actor="fixture-owner", reason="private cohort replay", initialize=True)["epoch"]
        worker_policy = auth_dir / "worker.yaml"
        _write(worker_policy, b"schema: forge-c/heterogeneous-preflight-policy/1\nenabled: true\nworkers: 1\n"
               b"reserved_cores: 4\nminimum_available_mib: 4096\nmaximum_load_fraction: 1.0\n"
               + f"checks_per_cycle: {cycle_checks}\ndeadline_seconds: 30\n".encode())
        if malformed_worker_policy:
            _write(worker_policy, b"workers: [\n")
        ref = "WAIVED-AUTH-HET-FIXTURE" if waived else "AUTH-HET-FIXTURE"
        pol = yaml.safe_load(policy.POLICY_PATH.read_bytes())
        pol.update(mode="PILOT", authorization_ref=ref)
        if waived:  # W0 (ADR-DA-028): a waived PILOT needs the mode-only gates off
            pol["engineering"]["enable_recovery_planner"] = False
        afo_path = auth_dir / "afo.yaml"
        _write(afo_path, yaml.safe_dump(pol).encode())
        now = datetime.now(UTC)
        expiry = now + timedelta(minutes=5)
        manifest = {"schema": cohort.MANIFEST_SCHEMA, "order_sha256": order["order_sha256"], "work_order": order["work_order"],
                    "input_receipt": order["input_receipt"], "detail": str(detail), "output": str(output),
                    "afo_policy_sha256": identity(pol), "worker_policy_sha256": sha256_bytes(worker_policy.read_bytes()),
                    "operations_epoch": epoch, "expires_epoch_ms": int(expiry.timestamp() * 1000), "stop_grace_ms": 1000,
                    "limits": {"attempts": attempts, "elapsed_ms": elapsed_ms, "checks": checks, "bytes": retained_bytes}}
        if resources is not None:
            schema = cohort.ABSOLUTE_MANIFEST_SCHEMA if absolute else cohort.MANAGED_MANIFEST_SCHEMA
            manifest.update(schema=schema, resources=resources)
        if toolchain:
            manifest.update(schema=cohort.EXECUTION_MANIFEST_SCHEMA, toolchain=toolchain)
        _write(auth_dir / "manifest.json", canonical_json(manifest))
        key = replay / "fixture-ed25519"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True, capture_output=True)
        signers = auth_dir / "allowed-signers"
        _write(signers, b"fixture-owner " + key.with_suffix(".pub").read_bytes())
        grant = {"schema_version": "1.0", "authorization_id": ref, "approver": "fixture-owner",
                 "approval_evidence_ref": "fixture:managed reservation", "issued_utc": (now - timedelta(seconds=1)).isoformat(),
                 "expires_utc": expiry.isoformat(), "policy_sha256": identity(pol), "mode": "PILOT", "allowed_actions": [grant_action],
                 "scope": {"order_ids": [order["work_order"]]}, "signature_ref": f"{ref}.sig",
                 "signed_runbook_ref": "het-preflight:" + identity(manifest)}
        if waived:
            assert expiry - (now - timedelta(seconds=1)) <= timedelta(days=authz.WAIVER_MAX_DAYS)
            grant.update(approver=authz.OWNER_WAIVER["id"], approval_evidence_ref=authz.OWNER_WAIVER["evidence_ref"],
                         scope={"order_ids": [order["work_order"]], "models": ["cpu"]})
            monkeypatch.setattr(authz, "WAIVER_ROOTS", (tmp_path,))
        grant_path = auth_dir / f"{ref}.json"
        _write(grant_path, canonical_json(grant))
        if waived:
            authz.waive(grant_path)
            (auth_dir / f"{ref}.sig").chmod(0o600)  # the cohort's custody mode, as for the signed grant
        else:
            authz.sign(grant_path, key).chmod(0o600)
        effective = policy.load(afo_path, auth_base=auth_dir, allowed_signers=signers)
        assert effective.mode == "PILOT" and effective.authorization_id == ref
        return SimpleNamespace(detail=detail, output=output, root=root, intent=intent, manifest=manifest,
                               authority=cohort.CohortAuthority(effective, auth_dir, afo_path, ref), worker_policy=worker_policy)

    return create


def _snapshot(case):
    return {path.name: path.read_bytes() for path in case.root.iterdir() if path.is_file()}


def _execution_case(create_case, *, native=False):
    return create_case(native=native, resources={"cpu_ids": [min(os.sched_getaffinity(0))], "memory_max_mib": 1024},
                       toolchain={"java": "/fixture/java", "jar": "/fixture/plantuml.jar",
                                  "java_sha256": "0" * 64, "jar_sha256": "1" * 64})


@pytest.mark.parametrize("native", [False, True])
def test_read_enrolled_cohort_under_its_original_operations_fence(create_case, native):
    case = _execution_case(create_case, native=native)
    args = case.detail, case.output, case.authority
    expected = identity(case.manifest)
    assert cohort.enroll_cohort(*args) == {"status": "ENROLLED", "cohort": expected}
    before = _snapshot(case)
    captured = []
    with progress._directory(case.authority.directory) as fd:
        lock_id, _ = cohort._read(fd, "operations.lock")
        with case.intent.lock(blocking=False, dir_fd=fd, lock_identity=lock_id):
            with cohort.inspect_enrolled(*args, operations_lock_id=lock_id, expected_manifest_sha256=expected,
                                         capture_authority=lambda *fields: captured.append(fields)) as (found, recheck):
                assert found == expected
                grant = json.loads((case.authority.directory / "AUTH-HET-FIXTURE.json").read_bytes())
                window, files, marker_sha, output_id = captured[0]
                assert window == (datetime.fromisoformat(grant["issued_utc"]), datetime.fromisoformat(grant["expires_utc"]))
                assert files["grant"] == (case.authority.directory / "AUTH-HET-FIXTURE.json").read_bytes()
                assert files["signature"] == (case.authority.directory / "AUTH-HET-FIXTURE.sig").read_bytes()
                assert marker_sha == cohort.sha256_bytes(before[cohort.MARKER])
                info = case.output.stat()
                assert output_id == (info.st_dev, info.st_ino)
                seconds, milliseconds = divmod(case.manifest["expires_epoch_ms"], 1000)
                assert recheck() == (datetime.fromisoformat(grant["issued_utc"]),
                                     datetime.fromtimestamp(seconds, UTC) + timedelta(milliseconds=milliseconds))
                with pytest.raises(Refused, match="OPERATIONS_INTENT_BUSY"):
                    cohort.reserve_attempt(*args, lifetime_ms=4000)
    assert _snapshot(case) == before


def test_retained_worker_grant_inputs_are_rechecked_before_send(create_case):
    case = _execution_case(create_case)
    args = case.detail, case.output, case.authority
    expected = identity(case.manifest)
    assert cohort.enroll_cohort(*args) == {"status": "ENROLLED", "cohort": expected}
    authority = case.authority.directory
    originals = [case.authority.policy_path, authority / "allowed-signers",
                 authority / f"{case.authority.grant_id}.json", authority / f"{case.authority.grant_id}.sig",
                 authority / "manifest.json", authority / "worker.yaml"]
    with progress._directory(authority) as fd:
        lock_id, _ = cohort._read(fd, "operations.lock")
        with case.intent.lock(blocking=False, dir_fd=fd, lock_identity=lock_id):
            for path in originals:
                with cohort.inspect_enrolled(*args, operations_lock_id=lock_id,
                                             expected_manifest_sha256=expected) as (_, verify):
                    raw = path.read_bytes()
                    displaced = path.with_suffix(path.suffix + ".displaced")
                    path.rename(displaced)
                    try:
                        with pytest.raises(Refused, match="PREFLIGHT_COHORT_CUSTODY_INVALID"):
                            verify()
                        _write(path, raw + b"\n")
                        with pytest.raises(Refused, match="PREFLIGHT_COHORT_AUTHORITY_CHANGED"):
                            verify()
                    finally:
                        displaced.replace(path)


@pytest.mark.parametrize("problem", ["unpublished", "staging", "wrong_manifest", "wrong_lock", "stopped"])
def test_enrollment_inspection_refuses_unqualified_custody_without_repair(create_case, problem):
    case = _execution_case(create_case)
    args = case.detail, case.output, case.authority
    expected = identity(case.manifest)
    if problem != "unpublished":
        cohort.enroll_cohort(*args)
    if problem == "staging":
        _write(case.root / cohort.STATE_STAGE, b"staged")
    if problem == "stopped":
        case.intent.set("STOPPED", actor="fixture-owner", reason="signed fixture stopped")
    before = _snapshot(case)
    errors = {"unpublished": "NOT_ENROLLED", "staging": "ENROLLMENT_INCOMPLETE",
              "wrong_manifest": "MANIFEST_SCOPE_CHANGED", "wrong_lock": "OPERATIONS_FENCED",
              "stopped": "OPERATIONS_FENCED"}
    with progress._directory(case.authority.directory) as fd:
        lock_id, _ = cohort._read(fd, "operations.lock")
        with case.intent.lock(blocking=False, dir_fd=fd, lock_identity=lock_id):
            requested_lock = (lock_id[0], lock_id[1] + 1) if problem == "wrong_lock" else lock_id
            with pytest.raises(Refused, match=errors[problem]), cohort.inspect_enrolled(
                *args, operations_lock_id=requested_lock,
                expected_manifest_sha256="0" * 64 if problem == "wrong_manifest" else expected,
            ):
                pytest.fail("Unqualified worker must never produce an enrollment proof")
    assert _snapshot(case) == before


def test_enrollment_inspection_rechecks_the_exact_worker_state(create_case):
    case = _execution_case(create_case)
    args = case.detail, case.output, case.authority
    cohort.enroll_cohort(*args)
    with progress._directory(case.authority.directory) as fd:
        lock_id, _ = cohort._read(fd, "operations.lock")
        with case.intent.lock(blocking=False, dir_fd=fd, lock_identity=lock_id):
            with cohort.inspect_enrolled(*args, operations_lock_id=lock_id,
                                         expected_manifest_sha256=identity(case.manifest)) as (_, recheck):
                _write(case.root / cohort.STATE_STAGE, b"unexpected unfinished write")
                changed = _snapshot(case)
                with pytest.raises(Refused, match="ENROLLMENT_CHANGED"):
                    recheck()
                assert _snapshot(case) == changed


def test_signed_reservation_is_durable_and_fences_ordinary_worker(create_case, monkeypatch):
    import swe3_cpu_preflight as worker

    case = create_case(native=True)
    actual_entries = list(worker.checkpoints(case.detail, swe3_order.load_order(case.detail)))
    assert len(actual_entries) == 1 and actual_entries[0][0] == "operation-specifications"
    monkeypatch.setattr(worker, "_preflight", lambda *a, **k: pytest.fail("reservation reached checker"))
    args = case.detail, case.output, case.authority
    assert cohort.enroll_cohort(*args)["status"] == "ENROLLED"
    first = cohort.reserve_attempt(*args, lifetime_ms=5000)
    prior = first["intent"]
    assert first["status"] == "RESERVED" and prior["checks"] == 2 and prior["runtime_ms"] == 4000
    assert prior["nonce"] == identity([identity(case.manifest), 1])
    assert prior["unit"] == f"forge-swe3-preflight-{identity(case.manifest)}-1.service"
    snapshot = _snapshot(case)
    assert cohort.reserve_attempt(*args, lifetime_ms=5000) == {"status": "EXISTING", "intent": prior}
    with pytest.raises(ManagedOutput, match="REQUIRES_ADMISSION"):
        worker.preflight(case.detail, case.output, 1)
    assert worker.run_lane(case.detail, case.output, case.worker_policy)["reason"] == "PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION"
    assert not list(case.output.iterdir()) and _snapshot(case) == snapshot
    case.intent.set("STOPPED", actor="fixture-owner", reason="deliberate negative control")
    with pytest.raises(Refused, match="OPERATIONS_FENCED"):
        cohort.reserve_attempt(*args, lifetime_ms=5000)
    assert _snapshot(case) == snapshot


@pytest.mark.parametrize("boundary", ["bootstrap-stage", "zero-state", "marker-commit", "reservation-commit"])
def test_cohort_bootstrap_and_reserve_recover_without_reset(create_case, boundary):
    case = create_case()
    authority = case.authority
    args = case.detail, case.output, authority
    if boundary == "reservation-commit":
        cohort.enroll_cohort(*args)
    source = '''\
import os, sys
from pathlib import Path
from forge_factory.afo import policy
from forge_factory.lrtx import swe3_preflight_cohort as c
detail, output, directory, afo_path = map(Path, sys.argv[1:5])
ref, boundary = sys.argv[5:]
effective = policy.load(afo_path, auth_base=directory, allowed_signers=directory / "allowed-signers")
authority = c.CohortAuthority(effective, directory, afo_path, ref)
replace = os.replace
def interrupt(*args, **kwargs):
    if boundary == "bootstrap-stage" and args[1] == c.BOOTSTRAP:
        os._exit(71)
    result = replace(*args, **kwargs)
    if boundary == "marker-commit" and args[1] == c.MARKER:
        os._exit(71)
    return result
os.replace = interrupt
write = c._write
def after_write(*args):
    write(*args)
    if args[2] == c.STATE and boundary in ("zero-state", "reservation-commit"):
        os._exit(71)
c._write = after_write
if boundary == "reservation-commit":
    c.reserve_attempt(detail, output, authority, lifetime_ms=5000)
else:
    c.enroll_cohort(detail, output, authority)
raise RuntimeError("crash hook did not fire")
'''
    environment = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "factory/python")}
    process = subprocess.run([sys.executable, "-B", "-c", source, str(case.detail), str(case.output), str(authority.directory),
                              str(authority.policy_path), authority.grant_id, boundary], env=environment,
                             capture_output=True, timeout=15)
    assert process.returncode == 71, process.stderr
    if boundary in ("bootstrap-stage", "zero-state"):
        assert cohort.enroll_cohort(*args)["status"] == "ENROLLED"
    else:
        assert cohort.enroll_cohort(*args)["status"] == "EXISTING"
    result = cohort.reserve_attempt(*args, lifetime_ms=5000)
    assert result["status"] == ("EXISTING" if boundary == "reservation-commit" else "RESERVED")
    assert tasks.read(case.root / cohort.STATE)["attempts_reserved"] == 1
    assert not list(case.output.iterdir())
    (case.root / cohort.STATE).unlink()
    with pytest.raises(Refused, match="STATE_INVALID"):
        cohort.enroll_cohort(*args)
    assert not (case.root / cohort.STATE).exists()


def test_reservation_refuses_insufficient_bytes_time_and_checks(create_case):
    case = create_case(retained_bytes=800)
    args = case.detail, case.output, case.authority
    with lease(case.root / "worker.lock") as owned:
        assert owned
        with pytest.raises(Refused, match="WORKER_BUSY"):
            cohort.enroll_cohort(*args)
    assert cohort.enroll_cohort(*args)["status"] == "ENROLLED"
    before = _snapshot(case)
    for denied in (1000, 5001, True):
        with pytest.raises(Refused, match="LIFETIME_EXHAUSTED"):
            cohort.reserve_attempt(*args, lifetime_ms=denied)
    with pytest.raises(Refused, match="STORAGE_EXHAUSTED"):
        cohort.reserve_attempt(*args, lifetime_ms=5000)
    assert _snapshot(case) == before


def test_authority_refuses_wrong_action_before_enrollment(create_case):
    case = create_case(grant_action="launch_workorder")
    before = _snapshot(case)
    with pytest.raises(Refused, match="AUTH_ACTION_NOT_ALLOWED"):
        cohort.enroll_cohort(case.detail, case.output, case.authority)
    assert _snapshot(case) == before


def test_authority_refuses_invalid_signed_worker_policy_and_grant_shape(create_case):
    case = create_case(malformed_worker_policy=True)
    args = case.detail, case.output, case.authority
    before = _snapshot(case)
    with pytest.raises(Refused, match="WORKER_POLICY_INVALID"):
        cohort.enroll_cohort(*args)
    grant_path = case.authority.directory / f"{case.authority.grant_id}.json"
    grant = tasks.read(grant_path)
    _write(grant_path, canonical_json({**grant, "scope": ["COHORT-REPLAY"]}))
    with pytest.raises(Refused, match="GRANT_SCOPE_CHANGED"):
        cohort.enroll_cohort(*args)
    assert _snapshot(case) == before


def test_authority_and_cohort_bindings_cannot_be_substituted(create_case, monkeypatch):
    case = create_case()
    args = case.detail, case.output, case.authority
    original = _snapshot(case)
    revocations = case.authority.directory / "revoked.txt"
    signers = case.authority.directory / "allowed-signers"
    original_signers = signers.read_bytes()
    _write(revocations, case.authority.grant_id.encode() + b"\n")
    with pytest.raises(Refused, match="AFO_POLICY_CHANGED"):
        cohort.enroll_cohort(*args)
    revocations.unlink()
    original_policy = case.worker_policy.read_bytes()
    _write(case.worker_policy, original_policy.replace(b"checks_per_cycle: 3", b"checks_per_cycle: 4"))
    with pytest.raises(Refused, match="MANIFEST_SCOPE_CHANGED"):
        cohort.enroll_cohort(*args)
    _write(case.worker_policy, original_policy)
    verify = authz.verify

    def replace_signers(*inner, **kwargs):
        result = verify(*inner, **kwargs)
        _write(signers, b"unexpected updated signer selection\n")
        return result

    with monkeypatch.context() as local:
        local.setattr(authz, "verify", replace_signers)
        with pytest.raises(Refused, match="AUTHORITY_CHANGED"):
            cohort.enroll_cohort(*args)
    _write(signers, original_signers)
    lock = case.authority.directory / "operations.lock"
    lock.unlink()
    with pytest.raises(Refused, match="CUSTODY_INVALID"):
        cohort.enroll_cohort(*args)
    assert _snapshot(case) == original and not lock.exists()
    _write(lock, b"")
    replacement_lock = lock.with_suffix(".replacement")
    _write(replacement_lock, b"")

    def replace_lock(*inner, **kwargs):
        result = verify(*inner, **kwargs)
        if replacement_lock.exists():
            replacement_lock.replace(lock)
        return result

    with monkeypatch.context() as local:
        local.setattr(authz, "verify", replace_lock)
        with pytest.raises(Refused, match="OPERATIONS_LOCK_IDENTITY_CHANGED"):
            cohort.enroll_cohort(*args)
    assert _snapshot(case) == original
    misplaced = case.output.with_name("other")
    misplaced.mkdir(mode=0o700)
    with pytest.raises(Refused, match="CUSTODY_INVALID"):
        cohort.enroll_cohort(case.detail, misplaced, case.authority)
    misplaced.rmdir()
    assert cohort.enroll_cohort(*args)["status"] == "ENROLLED"
    cohort.reserve_attempt(*args, lifetime_ms=5000)
    current = tasks.read(case.root / cohort.STATE)
    current.pop("sha256")
    current["attempts_reserved"] = 0
    _write(case.root / cohort.STATE, cohort._encode(current))
    tampered = _snapshot(case)
    with pytest.raises(Refused, match="STATE_INVALID"):
        cohort.reserve_attempt(*args, lifetime_ms=5000)
    assert _snapshot(case) == tampered


def test_uncertain_directory_sync_reuses_visible_intent(create_case, monkeypatch):
    case = create_case()
    args = case.detail, case.output, case.authority
    cohort.enroll_cohort(*args)
    fsync = os.fsync

    def interrupt(fd):
        if Path(os.readlink(f"/proc/self/fd/{fd}")) == case.root and tasks.read(case.root / cohort.STATE)["open_attempt"]:
            raise OSError("fixture directory sync failure after reservation rename")
        fsync(fd)

    with monkeypatch.context() as local:
        local.setattr(os, "fsync", interrupt)
        with pytest.raises(Refused, match="COMMIT_UNCERTAIN"):
            cohort.reserve_attempt(*args, lifetime_ms=5000)
    persisted = tasks.read(case.root / cohort.STATE)
    assert persisted["attempts_reserved"] == 1
    assert cohort.reserve_attempt(*args, lifetime_ms=5000) == {"status": "EXISTING", "intent": persisted["open_attempt"]}
    assert tasks.read(case.root / cohort.STATE) == persisted


def test_concurrent_reservations_consume_one_attempt_until_expiry(create_case, monkeypatch):
    case = create_case()
    args = case.detail, case.output, case.authority
    cohort.enroll_cohort(*args)
    ready = Barrier(2, timeout=5)

    def reserve():
        ready.wait()
        try:
            return cohort.reserve_attempt(*args, lifetime_ms=5000)
        except Refused as exc:
            return {"status": exc.code}

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(reserve) for _ in range(2)]
        observed = [job.result(timeout=10) for job in jobs]
    statuses = sorted(result["status"] for result in observed)
    assert statuses in (["EXISTING", "RESERVED"], ["OPERATIONS_INTENT_BUSY", "RESERVED"])
    state = tasks.read(case.root / cohort.STATE)
    assert (state["attempts_reserved"], state["elapsed_reserved_ms"], state["checks_reserved"]) == (1, 5000, 2)
    intent = state["open_attempt"]
    assert all(result.get("intent", intent) == intent for result in observed)

    class Deadline(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(intent["deadline_epoch_ms"] / 1000, tz)

    before = _snapshot(case)
    monkeypatch.setattr(cohort, "datetime", Deadline)
    with pytest.raises(Refused, match="OPEN_INTENT_EXPIRED"):
        cohort.reserve_attempt(*args, lifetime_ms=5000)
    assert _snapshot(case) == before


def test_self_sealed_reservation_start_must_be_inside_current_authority(create_case):
    case = create_case()
    args = case.detail, case.output, case.authority
    cohort.enroll_cohort(*args)
    cohort.reserve_attempt(*args, lifetime_ms=5000)
    grant_path = case.authority.directory / f"{case.authority.grant_id}.json"
    grant_start = datetime.fromisoformat(tasks.read(grant_path)["issued_utc"])
    start = int(grant_start.timestamp() * 1000) - 500
    initial = cohort._initial(case.manifest, identity(case.manifest))[1]
    for outside in (start, int(datetime.now(UTC).timestamp() * 1000) + 60_000):
        intent = cohort._launch(case.manifest, identity(case.manifest), 5000, 2, outside)
        _write(case.root / cohort.STATE, cohort._encode(cohort._reserved(initial, intent)))
        observed = _snapshot(case)
        with pytest.raises(Refused, match="STATE_INVALID"):
            cohort.reserve_attempt(*args, lifetime_ms=5000)
        assert _snapshot(case) == observed
