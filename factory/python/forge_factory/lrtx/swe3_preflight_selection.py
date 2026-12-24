"""Eligibility and advisory attachment for a settled private preflight result."""

import os
import re
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from ..afo import policy
from ..afo.durable import Refused, strict_json
from . import heterogeneous_preflight as evidence, swe3_preflight_cohort as cohort
from . import swe3_preflight_deadline as deadline, swe3_preflight_execution as execution
from . import swe3_preflight_progress as progress, swe3_preflight_service as service
from .swe3_sources import open_sources

SCHEMA = "forge-c/swe3-preflight-selected/1"
FIELDS = {"schema", "cohort", "order", "ordinal", "settlement_sha256", "launch_sha256",
          "authority_sha256", "reader_generation", "utc_ns", "boottime_ns", "pointer", "sha256"}


def managed(output):
    return output.parent.name.startswith(evidence.MANAGED_ROOT_PREFIX)


def _selection_record(records, intent):
    raw = records.get(cohort.control_name(intent, cohort.SELECTED))
    if raw is None:
        return None
    record = strict_json(raw, cohort.SERVICE_RECORD_LIMIT)
    if (not isinstance(record, dict) or record.keys() != FIELDS or record["schema"] != SCHEMA
            or raw != cohort._encode({k: v for k, v in record.items() if k != "sha256"})):
        raise Refused("PREFLIGHT_SELECTION_RECORD_INVALID")
    return record


def _settled_intent(state, ordinal):
    if type(ordinal) is not int or not 1 <= ordinal <= len(state["settled"]):
        raise Refused("PREFLIGHT_SELECTION_ORDINAL_INVALID")
    return state["settled"][ordinal - 1]


def _proof(native, worker_fd, output_fd, records, state, ordinal):
    row = _settled_intent(state, ordinal)
    intent = row["intent"]
    launch = service._record(records, service.LAUNCH, intent)
    hello = service._record(records, service.HELLO, intent)
    bound = service._record(records, service.BOUND, intent)
    settlement = service._record(records, service.SETTLEMENT, intent)
    result = service._record(records, service.RESULT, intent)
    if not all((launch, hello, bound, settlement, result)):
        raise Refused("PREFLIGHT_SELECTION_INCOMPLETE")
    proof = bound["process"]
    terminal = settlement["terminal"]
    if (launch["intent"] != intent or not service._worker_custody(worker_fd, launch)
            or bound["launch_sha256"] != launch["sha256"] or hello["launch_sha256"] != launch["sha256"]
            or bound["worker_sha256"] != hello["sha256"] or hello["process"] != proof
            or proof["boot_id"] != intent["reserved_boot_id"]
            or cohort.control_name(intent, service.STOP) in records
            or cohort.control_name(intent, service.STOPPED) in records
            or settlement["intent"] != intent["nonce"] or settlement["sha256"] != row["settlement_sha256"]
            or settlement["launch_sha256"] != launch["sha256"] or settlement["invocation_sha256"] != bound["sha256"]
            or settlement["managed_result_sha256"] != result["sha256"]
            or settlement["status"] not in evidence.COMPLETE or settlement["status"] != result["status"]
            or result["launch_sha256"] != launch["sha256"] or result["invocation_sha256"] != bound["sha256"]
            or result["order"] != intent["order"] or result["order"] != native.order["order_sha256"]
            or not isinstance(terminal, dict)
            or any(terminal.get(key) != proof[key] for key in ("invocation", "cgroup", "cgroup_id"))
            or terminal.get("result") != "success" or type(terminal.get("exit_code")) is not int
            or terminal["exit_code"] != os.CLD_EXITED
            or type(terminal.get("exit_status")) is not int or terminal["exit_status"] != 0
            or type(terminal.get("exit_us")) is not int or terminal["exit_us"] <= proof["exec_start_us"]):
        raise Refused("PREFLIGHT_SELECTION_PROOF_INVALID")
    cutoffs = service._guard_cutoffs(launch)
    deadline.verify_readback(hello.get("timers"), cutoffs)
    body = {"schema": evidence.POINTER_SCHEMA, "order": intent["order"], "input": result["input_sha256"],
            "receipt": result["evidence_sha256"], "attempt": intent["nonce"][:32], "attempt_sha256": result["attempt_sha256"]}
    pointer = {**body, "sha256": evidence.identity(body)}
    with execution._directory(output_fd, pointer["order"]) as reports, execution._directory(output_fd, "attempts") as attempts:
        # Reuse the native pointer verifier after imposing managed file custody.
        if not isinstance(pointer["input"], str) or not re.fullmatch(r"[a-f0-9]{64}", pointer["input"]):
            raise Refused("PREFLIGHT_SELECTION_PROOF_INVALID")
        for directory, name in ((reports, pointer["input"] + ".json"), (attempts, pointer["attempt"] + ".json")):
            os.close(progress._open_file(directory, name, single_link=True))
        _, report, attempt = evidence._read_selection(reports, attempts, pointer["order"], pointer, include_attempt=True)
    if (not execution.matches_result(report, attempt, result)
            or not 0 <= result["cached"] <= result["checked"]
            or result["checked"] - result["cached"] > intent["checks"]):
        raise Refused("PREFLIGHT_SELECTION_PROOF_INVALID")
    return launch, settlement, pointer, report


def _current_inputs(native, launch, report):
    from .swe3_order import load_order

    order = native.order
    if load_order(native.detail) != order:
        raise Refused("PREFLIGHT_SELECTION_INPUT_CHANGED")
    bundle = open_sources(Path(order["architecture"]), Path(order["source"]))
    runtime = evidence.runtime_fingerprints()
    has_diagrams = any(row["kind"] == "diagram" for row in report["rows"])
    toolchain = launch["settings"]["execute_scope"]["toolchain"]
    execution.verify_toolchain(toolchain)
    runtime["plantuml"] = toolchain["jar_sha256"] if has_diagrams else None
    current = list(evidence.checkpoints(native.detail, order))
    if (bundle["handoff"]["receipt_sha256"] != order["input_receipt"] or runtime != report["runtime"]
            or report["input"] != evidence.identity({"order": order["order_sha256"], "runtime": runtime, "entries": current})):
        raise Refused("PREFLIGHT_SELECTION_INPUT_CHANGED")


def _record_body(launch, settlement, pointer, utc, boot):
    scope = launch["settings"]["execute_scope"]
    return {"schema": SCHEMA, "cohort": launch["intent"]["cohort"], "order": pointer["order"],
            "ordinal": launch["intent"]["ordinal"], "settlement_sha256": settlement["sha256"],
            "launch_sha256": launch["sha256"], "authority_sha256": scope["authority_sha256"],
            "reader_generation": scope["reader_generation"], "utc_ns": utc, "boottime_ns": boot, "pointer": pointer}


def _validate_record(record, launch, settlement, pointer):
    cutoffs = service._guard_cutoffs(launch)
    utc, boot = record["utc_ns"], record["boottime_ns"]
    if (type(utc) is not int or type(boot) is not int or not launch["claim_epoch_ns"] <= utc < cutoffs["realtime"]
            or not launch["claim_boot_ns"] <= boot < cutoffs["boottime"]
            or _record_body(launch, settlement, pointer, utc, boot) != {key: value for key, value in record.items() if key != "sha256"}):
        raise Refused("PREFLIGHT_SELECTION_RECORD_INVALID")


def _latest(records, state):
    for row in reversed(state["settled"]):
        selected = _selection_record(records, row["intent"])
        if selected is not None:
            return selected
    return None


def _resolve(native, worker_fd, output_fd, captured=None):
    records = cohort._inventory(worker_fd, service=True, recover=False)
    state, _ = execution._validated_state(records, native)
    selected = _latest(records, state) if captured is None else captured
    if selected is None:
        raise Refused("PREFLIGHT_SELECTION_UNAVAILABLE")
    return _validate_selection(native, worker_fd, output_fd, records, state, selected)


def _validate_selection(native, worker_fd, output_fd, records, state, selected):
    ordinal = selected["ordinal"]
    intent = _settled_intent(state, ordinal)["intent"]
    if _selection_record(records, intent) != selected:
        raise Refused("PREFLIGHT_SELECTION_RECORD_CHANGED")
    launch, settled, pointer, report = _proof(native, worker_fd, output_fd, records, state, ordinal)
    _validate_record(selected, launch, settled, pointer)
    return selected, launch, report


def _verify_session(session, launch):
    scope = launch["settings"]["execute_scope"]
    if (session.digest != launch["intent"]["cohort"]
            or execution._authority_identity(session.authority_fd, session.snapshot) != scope["authority_sha256"]):
        raise Refused("PREFLIGHT_SELECTION_AUTHORITY_CHANGED")
    if session.lock_identity != tuple(launch["operations_lock"]):
        raise Refused("PREFLIGHT_SELECTION_OPERATIONS_LOCK_CHANGED")
    _require_original_lock(session.authority_fd, launch)


def _require_original_lock(authority_fd, launch):
    identity, _ = cohort._read(authority_fd, "operations.lock")
    if identity != tuple(launch["operations_lock"]):
        raise Refused("PREFLIGHT_SELECTION_OPERATIONS_LOCK_CHANGED")


def _require_named_output(native, output, worker_fd, output_fd, launch):
    with native.worker_output(output) as (current_root, current_output):
        if (progress._directory_identity(current_root) != progress._directory_identity(worker_fd)
                or progress._directory_identity(current_output) != progress._directory_identity(output_fd)
                or not service._worker_custody(current_root, launch)):
            raise Refused("PREFLIGHT_SELECTION_OUTPUT_CHANGED")


def select_gated(detail, output, authority, ordinal, report_digest):
    """Make a completed private result eligible for explicit native attachment."""
    with cohort._authorized(detail, output, authority, enrolling=False) as session, ExitStack() as locks:
        try:
            locks.enter_context(session.native.lock("acceptance.lock", blocking=False, single_link=True))
            locks.enter_context(session.locked())
        except progress.Unavailable:
            return {"status": "UNRESOLVED", "reason": "PREFLIGHT_SELECTION_NATIVE_BUSY"}
        records = cohort._inventory(session.fd, service=True, recover=False)
        state, _ = execution._validated_state(records, session.native)
        intent = _settled_intent(state, ordinal)["intent"]
        launch, settlement, pointer, report = _proof(session.native, session.fd, session.output_fd, records, state, ordinal)
        _verify_session(session, launch)
        if pointer["receipt"] != report_digest:
            raise Refused("PREFLIGHT_SELECTION_REPORT_CHANGED")
        current = _latest(records, state)
        if current is not None:
            _validate_selection(session.native, session.fd, session.output_fd, records, state, current)
        recorded = _selection_record(records, intent)
        if recorded is not None:
            if current != recorded:
                raise Refused("PREFLIGHT_SELECTION_SUPERSEDED")
            _validate_record(recorded, launch, settlement, pointer)
            _require_named_output(session.native, output, session.fd, session.output_fd, launch)
            cohort._sync(session.fd)
            return {"status": "SELECTED", "selection": recorded}
        if state["open_attempt"] is not None or ordinal != len(state["settled"]):
            raise Refused("PREFLIGHT_SELECTION_SUPERSEDED")
        native = session.native
        generation = launch["settings"]["execute_scope"]["reader_generation"]
        if native.reader()["generation"] != generation:
            raise Refused("PREFLIGHT_SELECTION_GENERATION_CHANGED")
        _current_inputs(native, launch, report)
        cutoffs = service._guard_cutoffs(launch)
        service._future(launch)
        utc, boot = deadline.clock_sample()
        body = _record_body(launch, settlement, pointer, utc, boot)
        encoded = cohort._encode(body)
        selected = strict_json(encoded, cohort.SERVICE_RECORD_LIMIT)
        _validate_record(selected, launch, settlement, pointer)
        target = cohort.control_name(intent, cohort.SELECTED)
        stage = f".{target}.stage"
        if stage in records:
            os.unlink(stage, dir_fd=session.fd)
            cohort._sync(session.fd)
            records.pop(stage)
        if (sum(map(len, records.values())) + execution.evidence_bytes(session.output_fd, pointer["order"]) + len(encoded)
                > session.manifest["limits"]["bytes"]):
            raise Refused("PREFLIGHT_SELECTION_STORAGE_EXHAUSTED")
        fd = progress._open_file(session.fd, stage, os.O_CREAT | os.O_EXCL | os.O_WRONLY, single_link=True)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        session.verify_locked()
        _require_named_output(native, output, session.fd, session.output_fd, launch)
        if native.reader()["generation"] != generation:
            raise Refused("PREFLIGHT_SELECTION_GENERATION_CHANGED")
        service._future(launch)
        deadline.require_future(cutoffs)
        if deadline.namespace(os.getpid()) != intent["reserved_time_namespace"]:
            raise Refused("PREFLIGHT_DEADLINE_NAMESPACE_CHANGED")
        _require_original_lock(session.authority_fd, launch)
        os.replace(stage, target, src_dir_fd=session.fd, dst_dir_fd=session.fd)
        cohort._sync(session.fd)
        return {"status": "SELECTED", "selection": selected}


def _authority(detail, output, launch):
    scope = launch["settings"]["execute_scope"]
    directory = progress._common_parent(detail, output) / "authority"
    basename, grant = scope["policy"], scope["grant"]
    if not isinstance(basename, str) or Path(basename).name != basename or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", grant):
        raise Refused("PREFLIGHT_SELECTION_AUTHORITY_CHANGED")
    path = directory / basename
    effective = policy.load(path, auth_base=directory, allowed_signers=directory / "allowed-signers")
    return cohort.CohortAuthority(effective, directory, path, grant)


@contextmanager
def attach_scope(detail, output, report_digest):
    with progress._native(detail) as native, native.worker_output(output) as (worker_fd, output_fd):
        proposed, launch, _ = _resolve(native, worker_fd, output_fd)
    authority = _authority(detail, output, launch)
    with (cohort._authorized(detail, output, authority, enrolling=False) as session,
          session.native.lock("acceptance.lock", blocking=False, single_link=True), session.locked()):
        selected, launch, report = _resolve(session.native, session.fd, session.output_fd)
        _require_named_output(session.native, output, session.fd, session.output_fd, launch)
        if proposed != selected or report["sha256"] != report_digest:
            raise Refused("PREFLIGHT_SELECTION_REPORT_CHANGED")
        _verify_session(session, launch)
        _current_inputs(session.native, launch, report)
        cohort._sync(session.fd)
        session.verify_locked()
        _require_named_output(session.native, output, session.fd, session.output_fd, launch)
        _require_original_lock(session.authority_fd, launch)
        yield session.native, selected


@contextmanager
def presenting(native, captured):
    output = Path(native.order["preflight"]["output"])
    with native.worker_output(output) as (worker_fd, output_fd):
        _, launch, report = _resolve(native, worker_fd, output_fd, captured)
        with service._owner_fence(native.detail, output, launch) as (authority_fd, intent):
            scope = launch["settings"]["execute_scope"]
            grant_name = scope["grant"] + ".json"
            files = ("manifest.json", "worker.yaml", grant_name, scope["grant"] + ".sig", "allowed-signers", scope["policy"])
            snapshot = {name: cohort._read(authority_fd, name) for name in files}
            snapshot["revoked.txt"] = cohort._read(authority_fd, "revoked.txt", optional=True)
            if execution._authority_identity(authority_fd, snapshot) != captured["authority_sha256"]:
                raise Refused("PREFLIGHT_SELECTION_AUTHORITY_CHANGED")
            grant = strict_json(snapshot[grant_name][1], cohort.MAX_RECORD)
            manifest = strict_json(snapshot["manifest.json"][1], cohort.MAX_RECORD)
            _current_inputs(native, launch, report)
            if any(cohort._read(authority_fd, name, optional=name == "revoked.txt") != value for name, value in snapshot.items()):
                raise Refused("PREFLIGHT_SELECTION_AUTHORITY_CHANGED")
            epoch = intent.read(dir_fd=authority_fd)
            now = datetime.now(UTC)
            issued, expires = cohort._grant_times(grant)
            if ((epoch["mode"], epoch["epoch"]) != ("RUNNING", manifest["operations_epoch"])
                    or not issued <= now < expires or int(now.timestamp() * 1000) >= manifest["expires_epoch_ms"]):
                raise Refused("PREFLIGHT_SELECTION_AUTHORITY_CHANGED")
            _require_named_output(native, output, worker_fd, output_fd, launch)
            _require_original_lock(authority_fd, launch)
            yield report


def reconcile_reader(detail, output):
    if not managed(output):
        return
    with (progress._native(detail) as native, native.lock("acceptance.lock", blocking=False, single_link=True),
          native.lock(blocking=False, single_link=True)):
        if str(output) != native.order["preflight"]["output"]:
            return {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_OUTPUT_CHANGED"}
        try:
            reader = native.reader()
        except (OSError, KeyError, TypeError, ValueError):
            # Advisory state is unusable, and its generation cannot be advanced safely.
            return {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_READER_INVALID"}
        if reader["enabled"]:
            try:
                with presenting(native, reader["pointer"]):
                    return None
            except Refused as exc:
                if exc.code == "OPERATIONS_INTENT_BUSY":
                    return {"status": "UNRESOLVED", "reason": "OPERATIONS_INTENT_BUSY"}
            except (OSError, KeyError, TypeError, ValueError, RuntimeError):
                pass
            detached = progress.detach_locked(native, output, reader)
            return {"status": "CLEARED", "generation": detached["generation"]}
        if reader["generation"] == 0:
            if progress.advisory_present(native):
                return {"status": "UNRESOLVED", "reason": "PREFLIGHT_ADVISORY_FENCE_UNPROVEN"}
            return None
        # A previous detach may have made both renames visible but failed their directory sync.
        # Recheck and durably finish the same generation, even when both files already look clear.
        progress.clear_advisory_locked(native)
        return {"status": "CLEARED", "generation": reader["generation"]}
