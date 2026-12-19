"""Read-only evidence from the originally enrolled local Fabro process."""

import hashlib
import os
import re
import stat
import subprocess
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..afo.durable import Refused, canonical, digest, strict_json
from ..lrtx import provider_process
from .client import FabroClient, FabroUnavailable


RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
LOOPBACK = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})")
BEARER = re.compile(r"[A-Za-z0-9._~+/\-]+=*")
NATIVE_STATES = frozenset({"submitted", "pending", "runnable", "starting", "running", "blocked", "paused",
                           "removing", "succeeded", "failed", "dead"})
OBSERVATION_SECONDS = 6.0
SYSTEM_BYTES = 16 * 1024
DETAIL_BYTES = 256 * 1024
GRAPH_BYTES = 512 * 1024
EVENT_PAGE_BYTES = 128 * 1024
EVENT_PAGE_SIZE = 100
EVENT_PAGES = 4
SCRIPT_NODE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}")
SCRIPT_STARTUP = ("run.created", "run.submitted", "run.start_requested", "run.runnable", "run.starting",
                  "run.started", "run.running")
PRIVATE_TERMINAL_DIALECT = "0.362.0-nightly.0"
PRIVATE_INTAKE_COMMITMENT = "forge_swe3_intake_receipt_sha256"
_FAILURE_REASONS = frozenset({"workflow_error", "publish_failed", "cancelled", "approval_denied", "terminated",
                              "transient_infra", "budget_exhausted", "launch_failed", "bootstrap_failed",
                              "sandbox_init_failed"})
_TOKEN_FIELDS = frozenset({"input", "output", "reasoning", "cache_read", "cache_write"})


@dataclass(frozen=True)
class PrivateFabroInstance:
    base_url: str
    version: str
    pid: int
    boot_id: str
    start_ticks: str
    uid: int
    network_namespace: str
    executable: str
    executable_sha256: str
    executable_id: tuple[int, int]
    storage: str
    storage_id: tuple[int, int]
    sqlite_id: tuple[int, int]
    listener_inode: str


@dataclass(frozen=True)
class ExpectedRun:
    work_order: str
    attempt_id: str
    job_id: str
    nonce: str
    workspace: str
    graph_sha256: str


@dataclass(frozen=True)
class IntakeCompletion:
    sequence: int
    event_sha256: str
    receipt_sha256: str


@dataclass(frozen=True)
class NativeTerminal:
    reason: str
    intake: IntakeCompletion | None = None
    run_event_sequence: int | None = None
    run_event_sha256: str | None = None


@dataclass(frozen=True)
class ObservedRun:
    instance: PrivateFabroInstance
    run_id: str
    native_state: str
    workspace: str
    labels: tuple[tuple[str, str], ...]
    graph_sha256: str
    observed_monotonic: float
    observed_boottime: float
    terminal: NativeTerminal | None = None


@dataclass(frozen=True)
class ObservedScriptStage:
    run: ObservedRun
    projection: dict


@dataclass(frozen=True)
class StageProcess:
    pid: int
    boot_id: str
    start_ticks: str
    uid: int
    pid_namespace: str
    network_namespace: str
    executable_id: tuple[int, int]
    workspace_id: tuple[int, int]
    command_sha256: str


@dataclass(frozen=True)
class ObservedStageProcess:
    stage: ObservedScriptStage
    process: StageProcess
    ancestry_sha256: str


def _file_id(info):
    return info.st_dev, info.st_ino


def _file_revision(info):
    return _file_id(info), info.st_size, info.st_ctime_ns, info.st_mtime_ns


@contextmanager
def _directory(path):
    if path.anchor != "/" or ".." in path.parts:
        raise Refused("PRIVATE_FABRO_PATH_INVALID")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open("/", flags)
    try:
        for component in path.parts[1:]:
            child = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def _running_process(pid, process, network_namespace=None):
    identity = provider_process.identity(pid)
    if not identity or identity["state"] == "Z" or identity["uid"] != os.getuid():
        raise Refused("PRIVATE_FABRO_PROCESS_UNAVAILABLE")
    net = os.readlink(process / "ns/net")
    expected = os.readlink("/proc/self/ns/net") if network_namespace is None else network_namespace
    if net != expected:
        raise Refused("PRIVATE_FABRO_NETWORK_NAMESPACE_CHANGED")
    return identity["boot_id"], identity["start_ticks"], identity["uid"], net


def _executable_identity(process, executable):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with _directory(executable.parent) as parent, ExitStack() as stack:
        expected = os.open(executable.name, flags, dir_fd=parent)
        stack.callback(os.close, expected)
        # Linux publishes the actual executing file through this procfs link.
        image = stack.enter_context(os.fdopen(os.open(process / "exe", os.O_RDONLY | os.O_NONBLOCK), "rb"))
        pinned, actual = os.fstat(expected), os.fstat(image.fileno())
        if not stat.S_ISREG(actual.st_mode) or _file_id(pinned) != _file_id(actual):
            raise Refused("PRIVATE_FABRO_EXECUTABLE_CHANGED")
        digest = hashlib.file_digest(image, "sha256").hexdigest()
        current = os.stat(executable.name, dir_fd=parent, follow_symlinks=False)
        if (_file_revision(os.fstat(image.fileno())) != _file_revision(actual)
                or _file_revision(os.fstat(expected)) != _file_revision(pinned)
                or _file_id(current) != _file_id(actual) or _file_id((process / "exe").stat()) != _file_id(actual)):
            raise Refused("PRIVATE_FABRO_EXECUTABLE_CHANGED")
        return digest, _file_id(actual)


def _runtime_storage(process, storage, port):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with _directory(storage) as root, ExitStack() as stack:
        root_info = os.fstat(root)
        if root_info.st_uid != os.getuid() or root_info.st_mode & 0o077:
            raise Refused("PRIVATE_FABRO_STORAGE_UNAVAILABLE")
        db_dir = os.open("db", flags, dir_fd=root)
        stack.callback(os.close, db_dir)
        db = os.open("fabro.sqlite3", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=db_dir)
        stack.callback(os.close, db)
        db_info = os.fstat(db)
        if not stat.S_ISREG(db_info.st_mode) or db_info.st_uid != os.getuid() or os.pread(db, 16, 0) != b"SQLite format 3\0":
            raise Refused("PRIVATE_FABRO_DATABASE_UNAVAILABLE")

        local = f"0100007F:{port:04X}"
        rows = (process / "net/tcp").read_text().splitlines()[1:]
        listeners = [row[9] for line in rows if (row := line.split())[1] == local and row[3] == "0A"]
        if len(listeners) != 1:
            raise Refused("PRIVATE_FABRO_LISTENER_UNAVAILABLE")
        listener = listeners[0]
        database_held = listener_held = False
        for entry in (process / "fd").iterdir():
            try:
                target = os.readlink(entry)
                if target == f"socket:[{listener}]":
                    listener_held = True
                elif target == str(storage / "db/fabro.sqlite3") and _file_id(entry.stat()) == _file_id(db_info):
                    database_held = True
            except FileNotFoundError:
                continue  # Transient server descriptors can close during enumeration.
        if not listener_held or not database_held:
            raise Refused("PRIVATE_FABRO_RUNTIME_CUSTODY_CHANGED")
        with _directory(storage) as current:
            db_now = os.stat("fabro.sqlite3", dir_fd=db_dir, follow_symlinks=False)
            if (_file_id(os.fstat(current)) != _file_id(root_info)
                    or _file_id(os.stat("db", dir_fd=current, follow_symlinks=False)) != _file_id(os.fstat(db_dir))
                    or _file_id(db_now) != _file_id(db_info)):
                raise Refused("PRIVATE_FABRO_STORAGE_CHANGED")
        return _file_id(root_info), _file_id(db_info), listener


def _snapshot(pid, base_url, storage, executable, version, *, network_namespace=None):
    endpoint = LOOPBACK.fullmatch(base_url) if isinstance(base_url, str) else None
    if not endpoint or int(endpoint[1]) > 65535:
        raise Refused("PRIVATE_FABRO_ENDPOINT_INVALID")
    process = Path(f"/proc/{pid}")
    try:
        before = _running_process(pid, process, network_namespace)
        binary_sha, binary_id = _executable_identity(process, executable)
        storage_id, sqlite_id, listener = _runtime_storage(process, storage, int(endpoint[1]))
        if _running_process(pid, process, network_namespace) != before:
            raise Refused("PRIVATE_FABRO_PROCESS_CHANGED")
        return PrivateFabroInstance(base_url, version, pid, *before, str(executable), binary_sha, binary_id,
                                    str(storage), storage_id, sqlite_id, listener)
    except (OSError, IndexError, UnicodeError):
        raise Refused("PRIVATE_FABRO_RUNTIME_UNAVAILABLE") from None


def capture_instance(process, base_url, storage, executable, version, *, network_namespace=None):
    """Capture the original live child, optionally in the launcher's pinned network namespace."""
    if not isinstance(process, subprocess.Popen) or process.poll() is not None:
        raise Refused("PRIVATE_FABRO_ORIGINAL_CHILD_REQUIRED")
    snapshot = _snapshot(process.pid, base_url, Path(storage), Path(executable), version,
                         network_namespace=network_namespace)
    if process.poll() is not None:
        raise Refused("PRIVATE_FABRO_ORIGINAL_CHILD_REQUIRED")
    return snapshot


def _revalidate(instance):
    observed = _snapshot(instance.pid, instance.base_url, Path(instance.storage), Path(instance.executable), instance.version)
    if observed != instance:
        raise Refused("PRIVATE_FABRO_INSTANCE_CHANGED")


def _remaining(start, boot_start):
    elapsed = max(time.monotonic() - start, time.clock_gettime(time.CLOCK_BOOTTIME) - boot_start)
    if not 0 <= elapsed < OBSERVATION_SECONDS:
        raise Refused("PRIVATE_FABRO_OBSERVATION_TIMEOUT")
    return OBSERVATION_SECONDS - elapsed


def _labels(row):
    labels = row.get("labels")
    if not isinstance(labels, dict) or any(not isinstance(key, str) or not isinstance(value, str) for key, value in labels.items()):
        raise Refused("PRIVATE_FABRO_LABELS_INVALID")
    return labels


def _exact_run(row, expected_id, workspace, labels):
    observed_labels = _labels(row)
    if (row.get("id") != expected_id or row.get("source_directory") != workspace
            or any(observed_labels.get(key) != value for key, value in labels.items())):
        raise Refused("PRIVATE_FABRO_RUN_MISMATCH")
    lifecycle = row.get("lifecycle")
    status = lifecycle.get("status") if isinstance(lifecycle, dict) else None
    state = status.get("kind") if isinstance(status, dict) else None
    if not isinstance(state, str) or state not in NATIVE_STATES:
        raise Refused("PRIVATE_FABRO_RUN_STATE_INVALID")
    return state


def _read_object(observer, path, *, timeout_s, max_bytes):
    raw = observer.bounded_get(path, timeout_s=timeout_s, max_bytes=max_bytes)
    try:
        value = strict_json(raw.decode("utf-8"), max_bytes)
    except (Refused, UnicodeError):
        raise Refused("PRIVATE_FABRO_RESPONSE_INVALID") from None
    if not isinstance(value, dict):
        raise Refused("PRIVATE_FABRO_RESPONSE_INVALID")
    return value


def _read_terminal_events(observer, run_id, start, boot):
    collected = []
    cursor, expected_empty = 1, False
    for page_index in range(EVENT_PAGES + 1):
        response = _read_object(observer, f"/api/v1/runs/{run_id}/events?since_seq={cursor}&order=asc&limit={EVENT_PAGE_SIZE}",
                                timeout_s=_remaining(start, boot), max_bytes=EVENT_PAGE_BYTES)
        rows, meta = response.get("data"), response.get("meta")
        has_more = meta.get("has_more") if isinstance(meta, dict) else None
        if not isinstance(rows, list) or type(has_more) is not bool or len(rows) > EVENT_PAGE_SIZE:
            break
        if not rows:
            if not has_more and expected_empty:
                return collected
            break
        if expected_empty or page_index == EVENT_PAGES:
            break
        for event in rows:
            if (not isinstance(event, dict) or type(event.get("seq")) is not int or event["seq"] != cursor
                    or event.get("run_id") != run_id or not isinstance(event.get("event"), str)):
                raise Refused("PRIVATE_FABRO_EVENT_STREAM_UNPROVEN")
            collected.append(event)
            cursor += 1
        expected_empty = not has_more
    raise Refused("PRIVATE_FABRO_EVENT_STREAM_UNPROVEN")


def project_current_script_stage(events: list, *, run_id: str, node: str, stage: str) -> dict:
    """Project a current serial script command from a trusted native event prefix."""
    try:
        if (type(run_id) is not str or not RUN_ID.fullmatch(run_id)
                or type(node) is not str or not SCRIPT_NODE.fullmatch(node)
                or type(stage) is not str or stage != f"{node}@1"
                or type(events) is not list or not 1 <= len(events) <= EVENT_PAGE_SIZE * EVENT_PAGES):
            raise ValueError("Invalid stage projection scope")
        started = command = None
        command_completed = False
        startup_index, total_bytes = 0, 0
        seen_nodes = set()
        for sequence, row in enumerate(events, start=1):
            if (type(row) is not dict or type(row.get("seq")) is not int or row["seq"] != sequence
                    or type(row.get("run_id")) is not str or row["run_id"] != run_id
                    or type(row.get("event")) is not str or not row["event"]
                    or any(row.get(key) is not None and type(row[key]) is not str for key in ("node_id", "stage_id"))):
                raise ValueError("Invalid event row")
            encoded = canonical(row)
            total_bytes += len(encoded)
            if (len(encoded) > EVENT_PAGE_BYTES or total_bytes > EVENT_PAGE_BYTES * EVENT_PAGES
                    or strict_json(encoded.decode("utf-8"), EVENT_PAGE_BYTES) != row):
                raise ValueError("Invalid bounded event encoding")
            kind = row["event"]
            properties = row.get("properties")
            if sequence == 1 and kind != SCRIPT_STARTUP[0]:
                raise ValueError("Invalid run start")
            if kind.startswith("run."):
                if startup_index >= len(SCRIPT_STARTUP) or kind != SCRIPT_STARTUP[startup_index]:
                    raise ValueError("Unexpected run lifecycle")
                if kind == "run.start_requested" and (type(properties) is not dict or properties.get("resume") is not False):
                    raise ValueError("Resumed run")
                startup_index += 1
                continue
            if not kind.startswith(("stage.", "command.")):
                continue
            current_node, current_stage = row.get("node_id"), row.get("stage_id")
            if (startup_index != len(SCRIPT_STARTUP) or type(current_node) is not str or not SCRIPT_NODE.fullmatch(current_node)
                    or current_stage != f"{current_node}@1" or type(properties) is not dict):
                raise ValueError("Invalid stage lifecycle")
            if kind == "stage.started":
                if (started is not None or current_node in seen_nodes
                        or any(type(properties.get(key)) is not int or properties[key] != 1 for key in ("attempt", "graph_visit"))
                        or type(properties.get("max_attempts")) is not int or properties["max_attempts"] <= 0):
                    raise ValueError("Repeated or simultaneous stage")
                seen_nodes.add(current_node)
                started = row
                continue
            if started is None or (current_node, current_stage) != (started["node_id"], started["stage_id"]):
                raise ValueError("Stage lifecycle does not match the open stage")
            if kind == "command.started" and command is None:
                command = row
            elif kind == "command.completed" and command is not None and not command_completed:
                command_completed = True
            elif kind == "stage.completed":
                if (command is not None and not command_completed or type(properties.get("attempt")) is not int
                        or properties["attempt"] != 1 or type(properties.get("max_attempts")) is not int
                        or properties["max_attempts"] != started["properties"]["max_attempts"]):
                    raise ValueError("Invalid stage completion")
                started = command = None
                command_completed = False
            else:
                raise ValueError("Unexpected script lifecycle")
        if (started is None or command is None or command_completed
                or (started["node_id"], started["stage_id"]) != (node, stage)):
            raise ValueError("Expected script command is not active")
        return {"run_id": run_id, "node_id": node, "stage_id": stage, "stage_sequence": started["seq"],
                "stage_event_sha256": digest(started), "command_sequence": command["seq"],
                "command_event_sha256": digest(command), "last_sequence": len(events)}
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN") from None


def _completed_run_event(events, stages, reason):
    terminal = [row for row in events if row["event"] == "run.completed"]
    properties = terminal[0].get("properties") if len(terminal) == 1 else None
    if (not isinstance(properties, dict) or properties.get("status") != "succeeded"
            or properties.get("reason") != reason or (stages and terminal[0]["seq"] <= stages[-1]["seq"])):
        raise Refused("PRIVATE_FABRO_TERMINAL_EVENT_UNPROVEN")
    return terminal[0]


def _intake_completion(stages):
    visits = [(node, f"{node}@1") for node in ("start", "intake", "exit")]
    if [(row.get("node_id"), row.get("stage_id")) for row in stages] != visits:
        return None
    if any(not isinstance(row.get("properties"), dict) or row["properties"].get("status") != "succeeded" for row in stages):
        return None
    intake = stages[1]
    updates = intake["properties"].get("context_updates")
    commitment = updates.get(PRIVATE_INTAKE_COMMITMENT) if isinstance(updates, dict) else None
    if not isinstance(commitment, str) or not re.fullmatch(r"[a-f0-9]{64}", commitment):
        return None
    return IntakeCompletion(intake["seq"], digest(intake), commitment)


def _terminal_evidence(observer, detail, run_id, state, start, boot):
    if state not in {"succeeded", "failed"}:
        return None
    reason = detail["lifecycle"]["status"].get("reason")
    reasons = {"completed", "partial_success"} if state == "succeeded" else _FAILURE_REASONS
    if not isinstance(reason, str) or reason not in reasons:
        raise Refused("PRIVATE_FABRO_TERMINAL_REASON_UNPROVEN")
    usage = detail.get("usage")
    tokens = usage.get("tokens") if isinstance(usage, dict) else None
    if (not isinstance(tokens, dict) or tokens.keys() != _TOKEN_FIELDS
            or any(type(count) is not int or count != 0 for count in tokens.values())):
        raise Refused("PRIVATE_FABRO_NO_INFERENCE_UNPROVEN")
    if state == "succeeded" and reason == "completed":
        events = _read_terminal_events(observer, run_id, start, boot)
        stages = [row for row in events if row["event"] == "stage.completed"]
        terminal = _completed_run_event(events, stages, reason)
        return NativeTerminal(reason, _intake_completion(stages), terminal["seq"], digest(terminal))
    return NativeTerminal(reason)


def observe_run(instance, expected, *, token, returned_id=None, terminal_evidence=False, authorize_read=None):
    """Return exact read-only evidence, or None for a fresh view with no candidate."""
    return _observe_run(instance, expected, token=token, returned_id=returned_id,
                        terminal_evidence=terminal_evidence, authorize_read=authorize_read)


def observe_active_script_stage(instance, expected, *, token, returned_id, node, stage, authorize_read=None):
    """Observe an active first-visit script on the original authenticated single-run server."""
    if (instance.version != PRIVATE_TERMINAL_DIALECT or type(returned_id) is not str or not RUN_ID.fullmatch(returned_id)
            or type(node) is not str or not SCRIPT_NODE.fullmatch(node) or type(stage) is not str or stage != f"{node}@1"):
        raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")
    return _observe_run(instance, expected, token=token, returned_id=returned_id, stage_scope=(node, stage),
                        authorize_read=authorize_read)


def _authorize_active_stage_read(authorize_read):
    if authorize_read is None:
        return
    try:
        if authorize_read() is not None:
            raise ValueError("Invalid active stage authorization result")
    except Exception:
        raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_AUTHORITY_UNPROVEN") from None


def _stage_live_identity(pid):
    record = provider_process.identity(pid)
    if (os.getuid() != os.geteuid() or not record or record["state"] in ("Z", "X", "x")
            or record["uid"] != os.getuid()):
        raise ValueError("Stage process unavailable")
    net = os.readlink(f"/proc/{pid}/ns/net")
    if net != os.readlink("/proc/self/ns/net"):
        raise ValueError("Stage process network namespace differs")
    return record["boot_id"], record["start_ticks"], record["uid"], record["pid_namespace"], net


def _bounded_proc_read(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 1 <= len(data) <= limit:
        raise ValueError("Procfs observation size invalid")
    return data


def _sample_stage_process(pid, workspace, workspace_fd):
    identity = _stage_live_identity(pid)
    proc = Path(f"/proc/{pid}")
    expected_workspace = _file_id(os.fstat(workspace_fd))
    if os.readlink(proc / "cwd") != str(workspace) or _file_id((proc / "cwd").stat()) != expected_workspace:
        raise ValueError("Stage process workspace differs")
    with os.fdopen(os.open(proc / "exe", os.O_RDONLY | os.O_NONBLOCK), "rb") as executable:
        info = os.fstat(executable.fileno())
        if not stat.S_ISREG(info.st_mode) or _file_id((proc / "exe").stat()) != _file_id(info):
            raise ValueError("Stage process executable differs")
    command = _bounded_proc_read(proc / "cmdline", 65536)
    if not command.endswith(b"\0") or _stage_live_identity(pid) != identity:
        raise ValueError("Stage process command or identity differs")
    return StageProcess(pid, *identity, _file_id(info), expected_workspace, hashlib.sha256(command).hexdigest())


def capture_stage_process(pid: int, workspace: Path) -> StageProcess:
    """Pin a caller-selected live local process without making a stage-ownership decision."""
    try:
        if type(pid) is not int or pid <= 1 or not isinstance(workspace, Path) or not workspace.is_absolute():
            raise ValueError("Stage process scope invalid")
        with _directory(workspace) as retained:
            initial = _sample_stage_process(pid, workspace, retained)
            final = _sample_stage_process(pid, workspace, retained)
            with _directory(workspace) as named:
                if initial != final or _file_id(os.fstat(named)) != _file_id(os.fstat(retained)):
                    raise ValueError("Stage process or named workspace changed")
        return initial
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        raise Refused("PRIVATE_FABRO_STAGE_PROCESS_UNPROVEN") from None


def _stage_parent_sample(pid):
    raw = _bounded_proc_read(Path(f"/proc/{pid}/stat"), 4096)
    close = raw.rfind(b")")
    if close <= 0 or int(raw.split(b" ", 1)[0]) != pid:
        raise ValueError("Invalid process stat identity")
    fields = raw[close + 2:].split()
    return int(fields[1]), fields[19].decode("ascii")


def _stage_ancestor_record(pid):
    before = _stage_live_identity(pid)
    parent, ticks = _stage_parent_sample(pid)
    after = _stage_live_identity(pid)
    if before != after or before[1] != ticks or _stage_parent_sample(pid) != (parent, ticks):
        raise ValueError("Stage process ancestry changed")
    return (pid, parent, *before)


def _stage_ancestry(instance, process):
    records, seen = [], set()
    pid = process.pid
    if pid == instance.pid:
        raise ValueError("Fabro server is not a stage process")
    for _ in range(32):
        if pid <= 1 or pid in seen:
            raise ValueError("Original Fabro server is not a stage ancestor")
        seen.add(pid)
        record = _stage_ancestor_record(pid)
        records.append(record)
        if len(records) == 1 and record[0:1] + record[2:] != (process.pid, process.boot_id, process.start_ticks,
                                                               process.uid, process.pid_namespace, process.network_namespace):
            raise ValueError("Target ancestry differs from stage process pin")
        if pid == instance.pid:
            if (record[2], record[3], record[4], record[6]) != (instance.boot_id, instance.start_ticks, instance.uid,
                                                               instance.network_namespace):
                raise ValueError("Original Fabro server identity differs")
            return records
        pid = record[1]
    raise ValueError("Stage process ancestry exceeded its bound")


def _valid_stage_process_pin(process):
    return (type(process) is StageProcess and type(process.pid) is int and process.pid > 1 and type(process.uid) is int
            and all(type(value) is str for value in (process.boot_id, process.start_ticks, process.pid_namespace,
                                                     process.network_namespace, process.command_sha256))
            and re.fullmatch(r"[a-f0-9]{64}", process.command_sha256) is not None
            and all(type(value) is tuple and len(value) == 2 and all(type(part) is int for part in value)
                    for value in (process.executable_id, process.workspace_id)))


def observe_active_stage_process(instance, expected, process: StageProcess, *, token, returned_id, node, stage, authorize_read=None):
    """Observe an owner-pinned local process and original native active stage at both read boundaries."""
    samples = []

    def authorize_and_sample():
        _authorize_active_stage_read(authorize_read)
        if not _valid_stage_process_pin(process) or capture_stage_process(process.pid, Path(expected.workspace)) != process:
            raise ValueError("Stage process pin differs")
        ancestry = _stage_ancestry(instance, process)
        if samples and samples[0] != ancestry:
            raise ValueError("Stage process ancestry changed during observation")
        samples.append(ancestry)

    observed = observe_active_script_stage(instance, expected, token=token, returned_id=returned_id, node=node, stage=stage,
                                           authorize_read=authorize_and_sample)
    return ObservedStageProcess(observed, process, digest(samples[0]))


def _observe_run(instance, expected, *, token, returned_id, terminal_evidence=False, authorize_read=None, stage_scope=None):
    if not isinstance(token, str) or not BEARER.fullmatch(token):
        raise Refused("PRIVATE_FABRO_CREDENTIAL_REQUIRED")
    if terminal_evidence and (instance.version != PRIVATE_TERMINAL_DIALECT or returned_id is None):
        raise Refused("PRIVATE_FABRO_TERMINAL_SCOPE_UNSUPPORTED")
    labels = {"forge": expected.work_order, "afo_attempt": expected.attempt_id,
              "afo_agent": expected.job_id, "afo_nonce": expected.nonce}
    if not isinstance(expected.workspace, str):
        raise Refused("PRIVATE_FABRO_EXPECTATION_INVALID")
    workspace = Path(expected.workspace)
    if (any(not isinstance(value, str) or not value for value in labels.values())
            or not isinstance(expected.graph_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected.graph_sha256)
            or str(workspace) != expected.workspace or not workspace.is_absolute()
            or returned_id is not None
            and (not isinstance(returned_id, str) or not RUN_ID.fullmatch(returned_id))):
        raise Refused("PRIVATE_FABRO_EXPECTATION_INVALID")
    try:
        with _directory(workspace):
            pass
    except (OSError, ValueError):
        raise Refused("PRIVATE_FABRO_EXPECTATION_INVALID") from None

    start, boot = time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)
    _revalidate(instance)
    result = None
    try:
        with FabroClient(instance.base_url, token=token, trust_env=False) as observer:
            if stage_scope is not None:
                _authorize_active_stage_read(authorize_read)
            elif authorize_read is not None:
                authorize_read()
            info = _read_object(observer, "/api/v1/system/info", timeout_s=_remaining(start, boot), max_bytes=SYSTEM_BYTES)
            if (info.get("version") != instance.version or info.get("storage_engine") != "sqlite"
                    or info.get("storage_dir") != instance.storage):
                raise Refused("PRIVATE_FABRO_SERVER_INFO_MISMATCH")
            inventory = observer.run_inventory(include_archived=True, timeout_s=_remaining(start, boot),
                                               require_unique_fields=True)
            if stage_scope is not None and len(inventory.rows) != 1:
                raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")
            candidates = []
            for row in inventory.rows:
                row_labels = _labels(row)
                if any(row_labels.get(key) == labels[key] for key in ("afo_attempt", "afo_agent", "afo_nonce")):
                    candidates.append(row)
                elif returned_id is not None and row["id"] == returned_id:
                    raise Refused("PRIVATE_FABRO_RUN_MISMATCH")
            if len(candidates) > 1:
                raise Refused("PRIVATE_FABRO_RUN_AMBIGUOUS")
            if stage_scope is not None and not candidates:
                raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")
            if candidates:
                row, = candidates
                run_id = row["id"]
                if not RUN_ID.fullmatch(run_id) or returned_id is not None and returned_id != run_id:
                    raise Refused("PRIVATE_FABRO_RUN_MISMATCH")
                _exact_run(row, run_id, expected.workspace, labels)
                detail = _read_object(observer, f"/api/v1/runs/{run_id}", timeout_s=_remaining(start, boot), max_bytes=DETAIL_BYTES)
                state = _exact_run(detail, run_id, expected.workspace, labels)
                if stage_scope is not None and state != "running":
                    raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")
                graph = observer.bounded_get(f"/api/v1/runs/{run_id}/graph/source",
                                             timeout_s=_remaining(start, boot), max_bytes=GRAPH_BYTES)
                graph_sha = hashlib.sha256(graph).hexdigest()
                if graph_sha != expected.graph_sha256:
                    raise Refused("PRIVATE_FABRO_GRAPH_MISMATCH")
                terminal = _terminal_evidence(observer, detail, run_id, state, start, boot) if terminal_evidence else None
                result = ObservedRun(instance, run_id, state, expected.workspace, tuple(labels.items()), graph_sha,
                                     inventory.observed_monotonic, inventory.observed_boottime, terminal)
                if stage_scope is not None:
                    node, stage = stage_scope
                    first = _read_terminal_events(observer, run_id, start, boot)
                    projection = project_current_script_stage(first, run_id=run_id, node=node, stage=stage)
                    second = _read_terminal_events(observer, run_id, start, boot)
                    project_current_script_stage(second, run_id=run_id, node=node, stage=stage)
                    if canonical(first) != canonical(second):
                        raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")
                    final = _read_object(observer, f"/api/v1/runs/{run_id}", timeout_s=_remaining(start, boot), max_bytes=DETAIL_BYTES)
                    if _exact_run(final, run_id, expected.workspace, labels) != "running":
                        raise Refused("PRIVATE_FABRO_ACTIVE_STAGE_UNPROVEN")
                    result = ObservedScriptStage(result, projection)
    except Refused:
        raise
    except (FabroUnavailable, httpx.HTTPError, OSError, TypeError, ValueError, KeyError):
        raise Refused("PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE") from None

    if stage_scope is not None:
        _authorize_active_stage_read(authorize_read)
    _revalidate(instance)
    if not inventory.include_archived or not inventory.fresh():
        raise Refused("PRIVATE_FABRO_INVENTORY_STALE")
    _remaining(start, boot)
    return result
