"""Private attachment control for the existing SWE.3 progress files."""

import fcntl
import os
import re
import stat
import time
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from ..afo.durable import strict_json
from ..common import canonical_json, sha256_file
from . import heterogeneous_preflight as evidence, swe3_tasks as tasks

BINDING = "forge-c/swe3-preflight-binding/1"
READER = "forge-c/swe3-preflight-reader/1"
STATE = "cpu-preflight-reader.json"
PROGRESS_LOCK = "cpu-preflight-progress.lock"
STATUS = "status.json"
HISTORY = "floor-progress.json"
_active = ContextVar("swe3_private_progress", default=None)
_BINDING_KEYS = {"schema", "output", "detail", "parent_id", "detail_id", "output_id"}


class Unavailable(ValueError):
    def __init__(self):
        super().__init__("SWE3_PRIVATE_PROGRESS_UNAVAILABLE")


class Busy(Unavailable):
    """The binding was verified, but another holder owns the named lock. Callers may retry later."""

    def __init__(self, name):
        super().__init__()
        self.lock_name = name


def _require_absolute(path):
    if not path.is_absolute() or ".." in path.parts or path.anchor != "/":
        raise Unavailable()


@contextmanager
def _directory(path):
    _require_absolute(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for component in path.parts[1:]:
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _directory_identity(fd):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Unavailable()
    return [info.st_dev, info.st_ino]


def _open_file(directory, name, flags=os.O_RDONLY, *, private=True, single_link=False):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & (0o077 if private else 0o022) or single_link and info.st_nlink != 1):
        os.close(fd)
        raise Unavailable()
    return fd


def _read(directory, name, *, optional=False, private=True):
    try:
        fd = _open_file(directory, name, private=private)
    except FileNotFoundError:
        if optional:
            return None
        raise
    with os.fdopen(fd, "rb") as handle:
        raw = handle.read()
    return strict_json(raw, len(raw))


def _save(directory, name, value):
    temp = f".progress-{uuid4().hex}"
    fd = _open_file(directory, temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(canonical_json(value) + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temp, dir_fd=directory)
        except FileNotFoundError:
            pass


def _common_parent(detail, output):
    _require_absolute(detail)
    _require_absolute(output)
    parent = detail.parent.parent.parent
    if (detail.name != "detailed-design" or output.name != "preflight" or output.parent.parent != parent
            or output.parent == detail.parent.parent):
        raise Unavailable()
    return parent


def prepare_binding(detail, worker_root):
    output = Path(worker_root) / "preflight"
    parent = _common_parent(detail, output)
    with _directory(parent) as parent_fd, _directory(detail.parent.parent) as orders_fd, \
            _directory(detail) as detail_fd, _directory(output.parent) as worker_fd, _directory(output) as output_fd:
        _directory_identity(orders_fd)
        _directory_identity(worker_fd)
        binding = {"schema": BINDING, "detail": str(detail), "output": str(output),
                   "parent_id": _directory_identity(parent_fd), "detail_id": _directory_identity(detail_fd),
                   "output_id": _directory_identity(output_fd)}
        for name in ("acceptance.lock", PROGRESS_LOCK):
            os.close(_open_file(detail_fd, name, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return binding


@contextmanager
def _native(detail):
    with ExitStack() as stack:
        try:
            fd = stack.enter_context(_directory(detail))
            order = _read(fd, "order.json", private=False)
            binding = order["preflight"]
            output = Path(binding["output"])
            if binding.keys() != _BINDING_KEYS or str(output) != binding["output"]:
                raise Unavailable()
            for key in ("parent_id", "detail_id", "output_id"):
                ident = binding[key]
                if (not isinstance(ident, list) or len(ident) != 2
                        or any(type(value) is not int or value < 0 for value in ident) or ident[1] == 0):
                    raise Unavailable()
            parent = _common_parent(detail, output)
            parent_fd = stack.enter_context(_directory(parent))
            orders_fd = stack.enter_context(_directory(detail.parent.parent))
            _directory_identity(orders_fd)
            seal = evidence.identity({key: value for key, value in order.items() if key != "order_sha256"})
            if (order["schema"] != "forge-c/swe3-grouped-order/1" or seal != order["order_sha256"]
                    or order["work_order"] != detail.parent.name or binding["schema"] != BINDING
                    or binding["detail"] != str(detail) or binding["parent_id"] != _directory_identity(parent_fd)
                    or binding["detail_id"] != _directory_identity(fd)):
                raise Unavailable()
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            raise Unavailable() from exc
        yield Progress(detail, fd, order)


def _has_binding(detail):
    order_file = detail / "order.json"
    if (detail / PROGRESS_LOCK).is_symlink() or (detail / PROGRESS_LOCK).exists():
        return True
    try:
        return order_file.is_file() and "preflight" in tasks.read(order_file)
    except (OSError, TypeError, ValueError):
        return False


@contextmanager
def stage_scope(detail, private, legacy_lock):
    if private:
        with _native(detail) as progress, progress.lock("acceptance.lock"):
            with progress.lock():
                pass
            token = _active.set(progress)
            try:
                yield
            finally:
                _active.reset(token)
        return
    if _has_binding(detail):
        raise Unavailable()
    token = _active.set(Progress(detail.resolve()))
    try:
        with legacy_lock(detail):
            yield
    finally:
        _active.reset(token)


def check_stage(detail, order):
    active = _active.get()
    if "preflight" in order and (active is None or active.detail != detail or active.order != order):
        raise Unavailable()


@contextmanager
def transaction(detail):
    active = _active.get()
    if active is not None and active.detail == detail:
        with active.lock():
            yield active
    elif _has_binding(detail):
        with _native(detail) as progress, progress.lock():
            yield progress
    else:
        yield Progress(detail)


@dataclass(frozen=True)
class Candidate:
    generation: int
    unit: str
    operation: str
    receipt: str


@dataclass(frozen=True)
class Progress:
    detail: Path
    fd: int | None = None
    order: dict | None = None

    @contextmanager
    def lock(self, name=PROGRESS_LOCK, *, blocking=True, single_link=False, wait_until=None):
        if self.fd is None:
            yield
            return
        try:
            guard = _open_file(self.fd, name, os.O_RDWR, single_link=single_link)
        except (OSError, Unavailable) as exc:
            raise Unavailable() from exc
        with os.fdopen(guard, "rb+") as handle:
            flags = 0 if blocking and wait_until is None else fcntl.LOCK_NB
            retry = False
            while True:
                if retry and time.monotonic() >= wait_until:
                    raise Busy(name)
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | flags)
                except BlockingIOError as exc:
                    if wait_until is None or time.monotonic() >= wait_until:
                        raise Busy(name) from exc
                    retry = True
                    time.sleep(min(.025, max(0, wait_until - time.monotonic())))
                    continue
                if retry and time.monotonic() >= wait_until:
                    raise Busy(name)
                break
            yield

    def read(self, name):
        if self.fd is not None:
            return _read(self.fd, name, optional=True, private=False)
        path = self.detail / name
        return tasks.read(path) if path.is_file() else None

    def read_object(self, name):
        """An absent optional file differs from an existing malformed or JSON-null object."""
        try:
            value = _read(self.fd, name, private=False) if self.fd is not None else tasks.read(self.detail / name)
        except FileNotFoundError:
            return None
        if not isinstance(value, dict):
            raise ValueError("Invalid preflight progress object")
        return value

    def save(self, name, value):
        if self.fd is not None:
            _save(self.fd, name, value)
        else:
            tasks.save(self.detail / name, value)

    def reader(self):
        order = self.order["order_sha256"]
        state = self.read_object(STATE)
        if state is None:
            return {"schema": READER, "order": order, "generation": 0, "enabled": False, "pointer": None}
        if (state["schema"] != READER or state["order"] != order or type(state["generation"]) is not int
                or state["generation"] < 1 or type(state["enabled"]) is not bool
                or (not isinstance(state["pointer"], dict) if state["enabled"] else state["pointer"] is not None)
                or state["sha256"] != evidence.identity({key: value for key, value in state.items() if key != "sha256"})):
            raise ValueError("Invalid preflight reader state")
        return state

    @contextmanager
    def worker_output(self, output):
        binding = self.order["preflight"]
        if str(output) != binding["output"]:
            raise Unavailable()
        with _directory(output.parent) as worker_fd:
            _directory_identity(worker_fd)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            output_fd = os.open(output.name, flags, dir_fd=worker_fd)
            try:
                if _directory_identity(output_fd) != binding["output_id"]:
                    raise Unavailable()
                yield worker_fd, output_fd
            finally:
                os.close(output_fd)

    def selection(self, pointer=None):
        output = Path(self.order["preflight"]["output"])
        with self.worker_output(output) as (_, output_fd):
            return evidence.read_selection(output, self.order["order_sha256"], pointer=pointer, directory_fd=output_fd)

    def project(self, candidate, status, *, managed_report=None):
        if self.fd is None or candidate is None or (status["stage"], status["state"]) != ("specification", "RUNNING"):
            return None
        if (status.get("unit"), status.get("operation")) != (candidate.unit, candidate.operation):
            return None
        try:
            state = self.reader()
            if not state["enabled"] or state["generation"] != candidate.generation:
                return None
            if managed_report is None:
                _, report = self.selection(state["pointer"])
            else:
                report = managed_report
            owners = [unit["id"] for unit in self.order["units"] for op in unit["operations"]
                      if op["operation"] == candidate.operation]
            rows = [row for row in report["rows"] if row["kind"] == "operation-specifications"
                    and row["name"] == candidate.operation]
            if owners != [candidate.unit] or len(rows) != 1 or rows[0]["input"] != candidate.receipt:
                return None
            from .swe3_phase import checkpoint

            receipt = checkpoint(self.detail, self.order, f"{candidate.unit}-{candidate.operation}", "operation-specifications")
            if evidence.identity(receipt) != candidate.receipt:
                return None
            if managed_report is None:
                runtime = report["runtime"]
                if any(runtime.get(name) != expected for name, expected in evidence.runtime_fingerprints().items()):
                    return None
                from .swe3_design import plantuml_jar

                diagrams = any(row["kind"] == "diagram" for row in report["rows"])
                jar = plantuml_jar() if diagrams else None
                if diagrams and jar is None:
                    return None
                if "plantuml" not in runtime or runtime["plantuml"] != (sha256_file(jar) if jar is not None else None):
                    return None
            return {"report_sha256": report["sha256"], "operations": 1, "findings": len(rows[0]["issues"])}
        except (OSError, AttributeError, KeyError, TypeError, ValueError, RuntimeError):
            return None

    @contextmanager
    def publication_attachment(self, candidate, status):
        if self.fd is None or candidate is None or (status["stage"], status["state"]) != ("specification", "RUNNING"):
            yield None
            return
        from . import swe3_preflight_selection as selection

        output = Path(self.order["preflight"]["output"])
        if not selection.managed(output):
            yield self.project(candidate, status)
            return
        with ExitStack() as stack:
            attachment = None
            try:
                reader = self.reader()
                if reader["enabled"] and reader["generation"] == candidate.generation:
                    report = stack.enter_context(selection.presenting(self, reader["pointer"]))
                    attachment = self.project(candidate, status, managed_report=report)
            except (OSError, AttributeError, KeyError, TypeError, ValueError, RuntimeError):
                pass
            yield attachment

    def history(self):
        history = self.read(HISTORY)
        if history is not None and self.fd is not None:
            for row in history.values():
                row.pop("cpu_preflight", None)
        return history

    def write_status(self, status):
        if self.fd is not None:
            status.pop("cpu_preflight", None)
        self.save(STATUS, status)
        if self.fd is not None and (history := self.history()) is not None:
            self.save(HISTORY, history)


def candidate(detail, unit, operation, receipt):
    if receipt is None:
        return None
    with transaction(detail) as progress:
        if progress.fd is not None:
            try:
                state = progress.reader()
                if state["enabled"]:
                    return Candidate(state["generation"], unit, operation, evidence.identity(receipt))
            except (OSError, KeyError, TypeError, ValueError, RuntimeError):
                pass
    return None


def _save_reader(progress, state, pointer):
    body = {"schema": READER, "order": progress.order["order_sha256"], "generation": state["generation"] + 1,
            "enabled": pointer is not None, "pointer": pointer}
    progress.save(STATE, {**body, "sha256": evidence.identity(body)})
    return {"order_sha256": body["order"], "generation": body["generation"], "enabled": body["enabled"]}


def detach_locked(progress, output, state):
    if str(output) != progress.order["preflight"]["output"]:
        raise Unavailable()
    if output.parent.name.startswith(evidence.MANAGED_ROOT_PREFIX) or state["enabled"] or not state["generation"]:
        result = _save_reader(progress, state, None)
    else:
        result = {"order_sha256": progress.order["order_sha256"], "generation": state["generation"], "enabled": False}
    clear_advisory_locked(progress)
    return result


def advisory_present(progress):
    """Check both persisted surfaces without filtering away an interrupted cleanup."""
    status = progress.read_object(STATUS)
    history = progress.read_object(HISTORY)
    if history is not None and any(not isinstance(row, dict) for row in history.values()):
        raise ValueError("Invalid preflight progress surfaces")
    return "cpu_preflight" in (status or {}) or any("cpu_preflight" in row for row in (history or {}).values())


def clear_advisory_locked(progress):
    """Clear and read back both native progress files while holding the existing progress lock."""
    if advisory_present(progress):
        status = progress.read(STATUS)
        if status is not None:
            progress.write_status(status)
        elif (history := progress.history()) is not None:
            progress.save(HISTORY, history)
    # A previous rename may have completed with an uncertain directory sync.
    if progress.fd is not None:
        os.fsync(progress.fd)
    if advisory_present(progress):
        raise ValueError("Preflight progress cleanup is incomplete")


def change_reader(detail, output, action, report_digest=None):
    if action not in {"attach", "detach"}:
        raise ValueError("Invalid preflight reader command")
    if action == "attach" and output.parent.name.startswith(evidence.MANAGED_ROOT_PREFIX):
        from . import swe3_preflight_selection as selection

        with selection.attach_scope(detail, output, report_digest) as (progress, pointer):
            return _save_reader(progress, progress.reader(), pointer)
    with _native(detail) as progress, progress.lock():
        order = progress.order
        if str(output) != order["preflight"]["output"]:
            raise Unavailable()
        state = progress.reader()
        if action == "detach":
            return detach_locked(progress, output, state)
        pointer, _ = progress.selection()
        if not isinstance(report_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", report_digest) or pointer["receipt"] != report_digest:
            raise ValueError("Preflight report does not match the requested digest")
        return _save_reader(progress, state, pointer)
