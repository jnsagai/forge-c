"""Private deterministic checks and bounded evidence for an attested worker."""

import fcntl
import os
import re
import stat
import time
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path

from ..afo import policy
from ..afo.durable import Refused, strict_json
from ..common import canonical_json, sha256_bytes, sha256_file, utc_now
from . import heterogeneous_preflight as evidence, provider_process, swe3_design as design
from . import swe3_preflight_cohort as cohort, swe3_preflight_deadline as deadline
from . import swe3_preflight_progress as progress, swe3_preflight_service as service

MAX_JAR_BYTES = 64 * 1024 * 1024
# Linux UAPI file seals may be absent from the bundled Python module.
F_ADD_SEALS = getattr(fcntl, "F_ADD_SEALS", 1033)
F_GET_SEALS = getattr(fcntl, "F_GET_SEALS", 1034)
IMMUTABLE_SEALS = 0x0001 | 0x0002 | 0x0004 | 0x0008
# A live native stage holds acceptance.lock for its whole run. A worker that cannot take it for a final
# consistent snapshot settles STAGE_BUSY: no report is claimed, retained checks stay cached for a later attempt,
# and the reservation still charges the attempt against the signed limits.
STAGE_BUSY = "STAGE_BUSY"
# Native publications hold the progress commit lock only while they replace status and history.
PROGRESS_HANDOFF_S = 1.5


def _authority_identity(authority_fd, snapshot):
    files = {name: [list(value[0]), sha256_bytes(value[1])] if value else None for name, value in snapshot.items()}
    return evidence.identity({"directory": progress._directory_identity(authority_fd), "files": files})


def scope(session):
    return {"grant": session.intent_grant, "policy": session.policy_name, "toolchain": session.manifest["toolchain"],
            "reader_generation": session.native.reader()["generation"],
            "authority_sha256": _authority_identity(session.authority_fd, session.snapshot)}


@contextmanager
def _directory(parent, name, *, create=False):
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
            cohort._sync(parent)
        except FileExistsError:
            pass
    result = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        progress._directory_identity(result)
        yield result
    finally:
        os.close(result)


def _file_bytes(parent, pattern):
    total = 0
    for name in os.listdir(parent):
        candidate = name[1:-6] if name.startswith(".") and name.endswith(".stage") else name
        if not re.fullmatch(pattern, candidate):
            raise Refused("PREFLIGHT_EXECUTION_FOREIGN_EVIDENCE", name)
        fd = progress._open_file(parent, name, single_link=True)
        try:
            total += os.fstat(fd).st_size
        finally:
            os.close(fd)
    return total


def evidence_bytes(output_fd, order):
    total = 0
    for member in os.listdir(output_fd):
        if member not in {order, "attempts"}:
            raise Refused("PREFLIGHT_EXECUTION_FOREIGN_EVIDENCE", member)
        with _directory(output_fd, member) as folder:
            if member == "attempts":
                total += _file_bytes(folder, r"[a-f0-9]{32}\.json")
                continue
            for name in os.listdir(folder):
                if name == "checks":
                    with _directory(folder, name) as checks:
                        total += _file_bytes(checks, r"[a-f0-9]{64}\.json")
                else:
                    candidate = name[1:-6] if name.startswith(".") and name.endswith(".stage") else name
                    if not re.fullmatch(r"[a-f0-9]{64}\.json", candidate):
                        raise Refused("PREFLIGHT_EXECUTION_FOREIGN_EVIDENCE", name)
                    fd = progress._open_file(folder, name, single_link=True)
                    try:
                        total += os.fstat(fd).st_size
                    finally:
                        os.close(fd)
    return total


@contextmanager
def _toolchain_files(toolchain):
    java = Path(toolchain["java"])
    jar = Path(toolchain["jar"])
    if java.resolve(strict=True) != java or jar.resolve(strict=True) != jar:
        raise Refused("PREFLIGHT_EXECUTION_TOOLCHAIN_CHANGED")
    with ExitStack() as stack:
        directory = stack.enter_context(progress._directory(java.parent))
        java_fd = os.open(java.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        stack.callback(os.close, java_fd)
        java_info = os.fstat(java_fd)
        if (not stat.S_ISREG(java_info.st_mode) or java_info.st_uid != 0 or java_info.st_mode & 0o022
                or not java_info.st_mode & stat.S_IXUSR or sha256_file(Path(f"/proc/self/fd/{java_fd}")) != toolchain["java_sha256"]):
            raise Refused("PREFLIGHT_EXECUTION_TOOLCHAIN_CHANGED")
        jar_dir = stack.enter_context(progress._directory(jar.parent))
        source_fd = os.open(jar.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=jar_dir)
        source = stack.enter_context(os.fdopen(source_fd, "rb"))
        source_info = os.fstat(source.fileno())
        if not stat.S_ISREG(source_info.st_mode) or source_info.st_size > MAX_JAR_BYTES:
            raise Refused("PREFLIGHT_EXECUTION_TOOLCHAIN_CHANGED")
        yield java_fd, source


def _jar_chunks(source):
    total = 0
    while chunk := source.read(64 * 1024):
        total += len(chunk)
        if total > MAX_JAR_BYTES:
            raise Refused("PREFLIGHT_EXECUTION_TOOLCHAIN_CHANGED")
        yield chunk


def verify_toolchain(toolchain):
    from hashlib import sha256

    with _toolchain_files(toolchain) as (_, source):
        digest = sha256()
        for chunk in _jar_chunks(source):
            digest.update(chunk)
        if digest.hexdigest() != toolchain["jar_sha256"]:
            raise Refused("PREFLIGHT_EXECUTION_TOOLCHAIN_CHANGED")


@contextmanager
def _renderer(toolchain):
    with _toolchain_files(toolchain) as (java_fd, source), ExitStack() as stack:
        jar_fd = os.memfd_create("forge-plantuml", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        stack.callback(os.close, jar_fd)
        with os.fdopen(os.dup(jar_fd), "wb") as target:
            for chunk in _jar_chunks(source):
                target.write(chunk)
        fcntl.fcntl(jar_fd, F_ADD_SEALS, IMMUTABLE_SEALS)
        if fcntl.fcntl(jar_fd, F_GET_SEALS) & IMMUTABLE_SEALS != IMMUTABLE_SEALS:
            raise Refused("PREFLIGHT_EXECUTION_TOOLCHAIN_CHANGED")
        jar_path = Path(f"/proc/self/fd/{jar_fd}")
        if sha256_file(jar_path) != toolchain["jar_sha256"]:
            raise Refused("PREFLIGHT_EXECUTION_TOOLCHAIN_CHANGED")
        command = [f"/proc/self/fd/{java_fd}", "-Djava.awt.headless=true", "-DPLANTUML_SECURITY_PROFILE=SECURE",
                   "-Xmx384m", "-jar", str(jar_path)]
        yield command, (java_fd, jar_fd)


class Store:
    def __init__(self, native, output, worker_fd, output_fd, launch, proof, renderer, snapshot):
        self.native = native
        self.output = output
        self.worker_fd = worker_fd
        self.output_fd = output_fd
        self.launch = launch
        self.intent = launch["intent"]
        self.proof = proof
        self.snapshot = snapshot
        self.renderer = renderer
        self.jar_digest = launch["settings"]["execute_scope"]["toolchain"]["jar_sha256"]

    @contextmanager
    def fence(self, *, consistent=False):
        launch = self.launch
        native = self.native
        scope_record = launch["settings"]["execute_scope"]
        acceptance = native.lock("acceptance.lock", blocking=False, single_link=True) if consistent else nullcontext()
        with service._owner_fence(native.detail, self.output, launch) as (authority_fd, operations), acceptance, \
                native.lock(blocking=False, single_link=True, wait_until=time.monotonic() + PROGRESS_HANDOFF_S):
            for name, value in self.snapshot.items():
                if cohort._read(authority_fd, name, optional=name == "revoked.txt") != value:
                    raise Refused("PREFLIGHT_EXECUTION_AUTHORITY_CHANGED")
            if _authority_identity(authority_fd, self.snapshot) != scope_record["authority_sha256"]:
                raise Refused("PREFLIGHT_EXECUTION_AUTHORITY_CHANGED")
            epoch = operations.read(dir_fd=authority_fd)
            if ((epoch["mode"], epoch["epoch"]) != ("RUNNING", self.intent["operations_epoch"])
                    or native.reader()["generation"] != scope_record["reader_generation"]):
                raise Refused("PREFLIGHT_EXECUTION_AUTHORITY_CHANGED")
            with native.worker_output(self.output) as (current_root, current_output):
                if (progress._directory_identity(current_root) != progress._directory_identity(self.worker_fd)
                        or progress._directory_identity(current_output) != progress._directory_identity(self.output_fd)):
                    raise Refused("PREFLIGHT_EXECUTION_OUTPUT_CHANGED")
            records, bound = service._stop_inputs(self.worker_fd, native, launch)
            if (bound["process"] != self.proof or cohort.control_name(self.intent, service.STOP) in records
                    or any(native.read(name) is not None for name in ("offline_review.json", "offline_gap.json"))):
                raise Refused("PREFLIGHT_EXECUTION_FENCED")
            service._future(launch)
            deadline.require_future(service._guard_cutoffs(launch))
            yield records, bound

    def boundary(self):
        with self.fence():
            pass

    def render(self, text):
        return design.render_diagram(text, pinned_tool=self.renderer)

    @contextmanager
    def _folder(self, path, *, create=False):
        relative = path.relative_to(self.output).parts
        if relative not in ((), ("attempts",), (self.intent["order"],), (self.intent["order"], "checks")):
            raise Refused("PREFLIGHT_EXECUTION_PATH_INVALID")
        with ExitStack() as stack:
            parent = self.output_fd
            for part in relative:
                parent = stack.enter_context(_directory(parent, part, create=create))
            yield parent

    def mkdir(self, path):
        with self.fence(), self._folder(path, create=True):
            pass

    def read(self, path):
        with self._folder(path.parent) as parent:
            try:
                file_fd = progress._open_file(parent, path.name, single_link=True)
            except FileNotFoundError:
                return None
            with os.fdopen(file_fd, "rb") as handle:
                raw = handle.read(self.launch["storage_limit"] + 1)
            if len(raw) > self.launch["storage_limit"]:
                raise Refused("PREFLIGHT_EXECUTION_STORAGE_EXHAUSTED")
            record = strict_json(raw, len(raw))
            if (not isinstance(record, dict)
                    or record.get("sha256") != evidence.identity({key: value for key, value in record.items() if key != "sha256"})):
                raise Refused("PREFLIGHT_EXECUTION_EVIDENCE_CHANGED")
            cohort._sync(parent)
            return record

    def check_snapshot(self, entries, order):
        from swe3_cpu_preflight import checkpoints, load_order

        with self.fence(consistent=True):
            if load_order(self.native.detail) != order or list(checkpoints(self.native.detail, order)) != entries:
                raise evidence.SnapshotChanged("PREFLIGHT_ARTIFACT_VERSION_CHANGED")

    def _write(self, records, parent, target, record):
        raw = canonical_json(record) + b"\n"
        stage = f".{target}.stage"
        try:
            existing = progress._open_file(parent, target, single_link=True)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            with os.fdopen(existing, "rb") as handle:
                if handle.read(len(raw) + 1) != raw:
                    raise Refused("PREFLIGHT_EXECUTION_EVIDENCE_CHANGED")
            cohort._sync(parent)
        try:
            staged = progress._open_file(parent, stage, single_link=True)
        except FileNotFoundError:
            pass
        else:
            os.close(staged)
            os.unlink(stage, dir_fd=parent)
            cohort._sync(parent)
        if existing is not None:
            return
        needed = cohort.execution_room(records, self.output_fd, self.intent, self.intent["order"], len(raw))
        if needed > self.launch["storage_limit"]:
            raise Refused("PREFLIGHT_EXECUTION_STORAGE_EXHAUSTED")
        cohort._write(parent, stage, target, raw)

    def write(self, path, record, *, entries=None, order=None):
        from swe3_cpu_preflight import checkpoints, load_order

        with self.fence(consistent=entries is not None) as (records, _), self._folder(path.parent) as parent:
            if entries is not None and (load_order(self.native.detail) != order or list(checkpoints(self.native.detail, order)) != entries):
                raise evidence.SnapshotChanged("PREFLIGHT_ARTIFACT_VERSION_CHANGED")
            self._write(records, parent, path.name, record)


def run(native, output, worker_fd, output_fd, launch, proof):
    from swe3_cpu_preflight import _preflight

    intent = launch["intent"]
    target = cohort.control_name(intent, service.BOUND)
    while cohort._read(worker_fd, target, optional=True) is None:
        service._future(launch)
        deadline.require_future(service._guard_cutoffs(launch))
        time.sleep(.025)
    execute_scope = launch["settings"]["execute_scope"]
    directory = progress._common_parent(native.detail, output) / "authority"
    policy_path = directory / execute_scope["policy"]
    effective = policy.load(policy_path, auth_base=directory, allowed_signers=directory / "allowed-signers")
    authority = cohort.CohortAuthority(effective, directory, policy_path, execute_scope["grant"])
    while True:
        deadline.require_future(service._guard_cutoffs(launch))
        try:
            with cohort._authorized(native.detail, output, authority, enrolling=False) as session, session.locked():
                if scope(session) != execute_scope or session.digest != intent["cohort"]:
                    raise Refused("PREFLIGHT_EXECUTION_AUTHORITY_CHANGED")
                snapshot = session.snapshot
                cohort._sync(worker_fd)
            break
        except Refused as exc:
            if exc.code != "OPERATIONS_INTENT_BUSY":
                raise
            time.sleep(.025)
    with _renderer(execute_scope["toolchain"]) as renderer:
        store = Store(native, output, worker_fd, output_fd, launch, proof, renderer, snapshot)
        started = time.monotonic()
        report = None
        try:
            report = _preflight(native.detail, output, 1, checks_per_cycle=intent["checks"], boundary=store.boundary, store=store)
            result = {"status": report["result"], "reason": None, "checked": len(report["rows"]), "cached": report.get("cached_checks", 0),
                      "pending": report["pending_checks"], "evidence_sha256": report.get("sha256"),
                      "input_sha256": report.get("input"), "attempt_sha256": None}
        except progress.Busy as exc:
            result = _stage_busy(exc)
        except (evidence.SnapshotChanged, Refused, OSError, RuntimeError, ValueError) as exc:
            status = "VERSION_CONFLICT" if isinstance(exc, evidence.SnapshotChanged) else "FAILED"
            reason = exc.code if isinstance(exc, Refused) else type(exc).__name__
            result = {"status": status, "reason": reason, "checked": 0, "cached": 0, "pending": 0,
                      "evidence_sha256": None, "input_sha256": None, "attempt_sha256": None}
        if result["status"] in evidence.COMPLETE:
            attempt_id = intent["nonce"][:32]
            body = {**result, "schema": evidence.ATTEMPT_SCHEMA, "attempt": attempt_id, "backend": "cpu",
                    "model_calls": 0, "order": intent["order"], "resources": launch["settings"],
                    "finished_at": utc_now(), "elapsed_seconds": round(time.monotonic() - started, 6)}
            body.pop("attempt_sha256")
            body.pop("reason")
            witness = evidence.identity(body)
            store.mkdir(output / "attempts")
            store.write(output / "attempts" / f"{attempt_id}.json", {**body, "sha256": witness})
            result["attempt_sha256"] = witness
        _publish_settled(store, native, output_fd, worker_fd, launch, result, report)
    return 0


def _publish_settled(store, native, output_fd, worker_fd, launch, result, report):
    try:
        _publish_result(store, native, output_fd, worker_fd, launch, result, report)
    except progress.Busy as exc:
        # A native stage holds acceptance.lock. Only a completed report needs the consistent snapshot,
        # so claim nothing and record the busy stage instead.
        if result["status"] not in evidence.COMPLETE or exc.lock_name != "acceptance.lock":
            raise
        _publish_result(store, native, output_fd, worker_fd, launch, _stage_busy(exc), None)


def _stage_busy(exc):
    return {"status": STAGE_BUSY, "reason": f"PREFLIGHT_NATIVE_STAGE_BUSY:{exc.lock_name}", "checked": 0, "cached": 0,
            "pending": 0, "evidence_sha256": None, "input_sha256": None, "attempt_sha256": None}


def _publish_result(store, native, output_fd, worker_fd, launch, result, report):
    intent = launch["intent"]
    complete = result["status"] in evidence.COMPLETE
    with store.fence(consistent=complete) as (records, bound):
        if complete:
            from swe3_cpu_preflight import checkpoints

            current = [(kind, name, evidence.identity(receipt))
                       for kind, _, name, receipt in checkpoints(native.detail, native.order)]
            measured = [(row["kind"], row["name"], row["input"]) for row in report["rows"]]
            if current != measured:
                raise evidence.SnapshotChanged("PREFLIGHT_ARTIFACT_VERSION_CHANGED")
        body = {**result, "launch_sha256": launch["sha256"], "invocation_sha256": bound["sha256"], "order": intent["order"]}
        control_bytes = len(service._record_bytes(service.RESULT, body))
        if cohort.execution_room(records, output_fd, intent, intent["order"], control_bytes,
                                 committing=service.RESULT) > launch["storage_limit"]:
            raise Refused("PREFLIGHT_EXECUTION_STORAGE_EXHAUSTED")
        service._publish(worker_fd, records, service.RESULT, body, launch["storage_limit"], intent)


def _validated_state(records, native):
    observed = service._state_for_order(records, native)
    if observed["schema"] != cohort.EXECUTION_STATE_SCHEMA:
        raise Refused("PREFLIGHT_EXECUTION_COHORT_REQUIRED")
    manifest, worker_policy, issued, initial = cohort.historical_scope(records, observed["cohort"])
    return cohort._execution_state(records, records[cohort.MARKER], initial, manifest, worker_policy,
                                   now=manifest["expires_epoch_ms"], issued=issued), manifest


def _unsent_expired(intent):
    if time.time_ns() // 1_000_000 >= intent["deadline_epoch_ms"]:
        return True
    if (provider_process.boot_id() != intent["reserved_boot_id"]
            or deadline.namespace(os.getpid()) != intent["reserved_time_namespace"]):
        return False
    lifetime = intent["runtime_ms"] + intent["stop_grace_ms"]
    cutoff = intent["reserved_boottime_ns"] + lifetime * 1_000_000
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME) >= cutoff


def _terminal(detail, output, launch, bound, records):
    intent = launch["intent"]
    stopped = service._record(records, service.STOPPED, intent)
    request = service._record(records, service.STOP, intent)
    if stopped:
        if (not request or request["invocation_sha256"] != bound["sha256"]
                or stopped["stop_sha256"] != request["sha256"]
                or any(stopped[key] != bound["process"][key] for key in ("invocation", "cgroup", "cgroup_id"))):
            raise Refused("PREFLIGHT_EXECUTION_TERMINAL_CHANGED")
        return {key: value for key, value in stopped.items() if key not in {"stop_sha256", "schema", "sha256"}}
    argv = service._argv(detail, output, intent["nonce"])
    if evidence.identity(argv) != launch["argv_sha256"]:
        raise Refused("PREFLIGHT_EXECUTION_TERMINAL_CHANGED")
    return service._terminal(launch, argv, bound["process"])


def _result_status(native, output_fd, intent, result, terminal, requested):
    if (not result or requested or terminal.get("result") != "success"
            or terminal.get("exit_code") != os.CLD_EXITED or terminal.get("exit_status") != 0):
        return "INTERRUPTED"
    if result["status"] not in evidence.COMPLETE:
        if result["status"] not in {"NO_READY_CHECKPOINTS", "BACKLOG", "FAILED", "VERSION_CONFLICT", STAGE_BUSY}:
            raise Refused("PREFLIGHT_EXECUTION_RESULT_INVALID")
        return result["status"]
    if any(not isinstance(result[key], str) or not re.fullmatch(r"[a-f0-9]{64}", result[key])
           for key in ("input_sha256", "evidence_sha256", "attempt_sha256")):
        raise Refused("PREFLIGHT_EXECUTION_RESULT_INVALID")
    with _directory(output_fd, intent["order"]) as reports, _directory(output_fd, "attempts") as attempts:
        report = evidence.read_sealed(result["input_sha256"] + ".json", dir_fd=reports)
        attempt = evidence.read_sealed(intent["nonce"][:32] + ".json", dir_fd=attempts)
    if not matches_result(report, attempt, result):
        raise Refused("PREFLIGHT_EXECUTION_RESULT_INVALID")
    current = list(evidence.checkpoints(native.detail, native.order))
    expected = evidence.identity({"order": intent["order"], "runtime": report["runtime"], "entries": current})
    return result["status"] if report["input"] == expected else "VERSION_CONFLICT"


def matches_result(report, attempt, result):
    counters = ("checked", "cached", "pending")
    return (evidence.completion_matches(report, attempt) and result["attempt_sha256"] == attempt["sha256"]
            and result["evidence_sha256"] == report["sha256"]
            and all(type(result[key]) is int and type(attempt[key]) is int for key in counters)
            and all(result[key] == attempt[key] for key in (*counters, "order", "status")))


def _settlement_body(native, output_fd, records, intent, launch, bound, terminal):
    result = service._record(records, service.RESULT, intent)
    if result and (result["launch_sha256"] != launch["sha256"] or result["invocation_sha256"] != bound["sha256"]
                   or result["order"] != intent["order"] or any(type(result[key]) is not int or result[key] < 0
                                                               for key in ("checked", "cached", "pending"))
                   or not 0 <= result["checked"] - result["cached"] <= intent["checks"]):
        raise Refused("PREFLIGHT_EXECUTION_RESULT_INVALID")
    status = _result_status(native, output_fd, intent, result, terminal, cohort.control_name(intent, service.STOP) in records)
    return {"intent": intent["nonce"], "launch_sha256": launch["sha256"], "invocation_sha256": bound["sha256"],
            "terminal": terminal, "managed_result_sha256": result["sha256"] if result else None,
            "bytes_retained": evidence_bytes(output_fd, intent["order"]), "status": status}


def settle(detail, output):
    with progress._native(detail) as native, native.worker_output(output) as (worker_fd, output_fd):
        # A status poll must not take the locks a live worker needs to commit evidence.
        snapshot = {name: cohort._read(worker_fd, name)[1] for name in (cohort.MARKER, cohort.STATE)}
        sampled = service._state_for_order(snapshot, native)
        if sampled["schema"] != cohort.EXECUTION_STATE_SCHEMA:
            raise Refused("PREFLIGHT_EXECUTION_COHORT_REQUIRED")
        intent = sampled["open_attempt"] or (sampled["settled"][-1]["intent"] if sampled["settled"] else None)
        if not intent:
            raise Refused("PREFLIGHT_EXECUTION_RESERVATION_MISSING")
        for name in (service.LAUNCH, service.SETTLEMENT, service.STOPPED):
            target = cohort.control_name(intent, name)
            if read := cohort._read(worker_fd, target, optional=True):
                snapshot[target] = read[1]
        launch = service._record(snapshot, service.LAUNCH, intent)
        if launch is None:
            history = strict_json(snapshot[cohort.MARKER], cohort.MAX_RECORD)["historical"]
            if history["worker_root_id"] != progress._directory_identity(worker_fd):
                raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
            owner = {"operations_lock": history["operations_lock"]}
        else:
            owner = launch
            if (sampled["open_attempt"] and not service._record(snapshot, service.SETTLEMENT, intent)
                    and not service._record(snapshot, service.STOPPED, intent)):
                unit = service._unit_sample(launch, service._argv(detail, output, intent["nonce"]))
                if unit is None or unit["MainPID"]:
                    return {"status": "UNRESOLVED", "reason": "PREFLIGHT_EXECUTION_TERMINAL_UNPROVEN"}
        with (service._owner_fence(detail, output, owner), native.lock("acceptance.lock", blocking=False, single_link=True),
              native.lock(blocking=False, single_link=True)):
            records = cohort._inventory(worker_fd, service=True)
            state, manifest = _validated_state(records, native)
            if records[cohort.STATE] != snapshot[cohort.STATE]:
                raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
            applied = service._record(records, service.SETTLEMENT, intent)
            if state["open_attempt"] is None:
                if not applied or state["settled"][-1]["settlement_sha256"] != applied["sha256"]:
                    raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
                cohort._sync(worker_fd)
                return {"status": "SETTLED", "settlement": applied}
            if launch is None:
                if any(cohort.control_name(intent, name) in records for name in cohort.EXECUTION_RECORDS - {cohort.SETTLEMENT}):
                    raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
                body = {"intent": intent["nonce"], "launch_sha256": None, "invocation_sha256": None,
                        "terminal": None, "managed_result_sha256": None, "status": "UNSENT_EXPIRED"}
                if applied:
                    if any(applied[key] != value for key, value in body.items()):
                        raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
                    body["bytes_retained"] = applied["bytes_retained"]
                else:
                    if not _unsent_expired(intent):
                        return {"status": "UNRESOLVED", "reason": "PREFLIGHT_EXECUTION_RESERVATION_CURRENT"}
                    body["bytes_retained"] = evidence_bytes(output_fd, intent["order"])
            else:
                if service._record(records, service.LAUNCH, intent) != launch:
                    raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
                _, bound = service._stop_inputs(worker_fd, native, launch)
                if applied:
                    if (applied["intent"] != intent["nonce"] or applied["launch_sha256"] != launch["sha256"]
                            or applied["invocation_sha256"] != bound["sha256"]):
                        raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
                    terminal = applied.get("terminal")
                    result = service._record(records, service.RESULT, intent)
                    if (not isinstance(terminal, dict) or any(
                            terminal.get(key) != bound["process"][key] for key in ("invocation", "cgroup", "cgroup_id"))
                            or applied["managed_result_sha256"] != (result["sha256"] if result else None)):
                        raise Refused("PREFLIGHT_EXECUTION_SETTLEMENT_CHANGED")
                    body = {key: value for key, value in applied.items() if key not in {"schema", "sha256"}}
                else:
                    terminal = _terminal(detail, output, launch, bound, records)
                    if not terminal:
                        return {"status": "UNRESOLVED", "reason": "PREFLIGHT_EXECUTION_TERMINAL_UNPROVEN"}
                    body = _settlement_body(native, output_fd, records, intent, launch, bound, terminal)
            if applied is None:
                incoming = len(service._record_bytes(service.SETTLEMENT, body))
                if cohort.execution_room(records, output_fd, intent, intent["order"], incoming, committing=service.SETTLEMENT) > manifest["limits"]["bytes"]:
                    raise Refused("PREFLIGHT_EXECUTION_STORAGE_EXHAUSTED")
            settlement = service._publish(worker_fd, records, service.SETTLEMENT, body, manifest["limits"]["bytes"], intent)
            records = cohort._inventory(worker_fd, service=True)
            state["open_attempt"] = None
            state["bytes_retained"] = settlement["bytes_retained"]
            state["settled"] = [*state["settled"], {"intent": intent, "settlement_sha256": settlement["sha256"]}]
            raw = cohort._encode(state)
            if len(raw) > cohort.MAX_RECORD:
                raise Refused("PREFLIGHT_COHORT_STATE_LIMIT")
            total = sum(map(len, records.values())) + evidence_bytes(output_fd, intent["order"]) + len(raw)
            if total > manifest["limits"]["bytes"]:
                raise Refused("PREFLIGHT_EXECUTION_STORAGE_EXHAUSTED")
            cohort._write(worker_fd, cohort.STATE_STAGE, cohort.STATE, raw)
            return {"status": "SETTLED", "settlement": settlement}
