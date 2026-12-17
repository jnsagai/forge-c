"""Admission and process ownership for the optional deterministic evidence worker."""

from __future__ import annotations

import fcntl
import os
import re
import stat
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ..afo.durable import strict_json
from ..common import REPO_ROOT, canonical_json, sha256_bytes, sha256_file
from ..reliability.parallel import memory_available_mb

REPORT_SCHEMA = "forge-c/swe3-cpu-preflight/1"
ATTEMPT_SCHEMA = "forge-c/heterogeneous-preflight-attempt/1"
POINTER_SCHEMA = "forge-c/swe3-cpu-preflight-pointer/2"
COMPLETE = ("PASS", "FINDINGS")
MANAGED_ROOT_PREFIX = "forge-het-managed-"


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["forge-c/heterogeneous-preflight-policy/1"] = Field(alias="schema")
    enabled: bool = False
    workers: Annotated[int, Field(ge=1, le=16)]
    reserved_cores: Annotated[int, Field(ge=0)]
    minimum_available_mib: Annotated[int, Field(gt=0)]
    maximum_load_fraction: Annotated[float, Field(gt=0, le=1)]
    checks_per_cycle: Annotated[int, Field(ge=1, le=256)]
    deadline_seconds: Annotated[int, Field(ge=1, le=3600)]
    maximum_failures: Annotated[int, Field(ge=1, le=10)] = 3

    @classmethod
    def load(cls, path: Path) -> Policy:
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class Resources:
    allowed_cores: int
    host_cores: int
    available_mib: int
    load: float

    @classmethod
    def sample(cls) -> Resources | None:
        try:
            allowed = len(os.sched_getaffinity(0))
            host = os.cpu_count()
            load = os.getloadavg()[0]
            memory = Path("/proc/meminfo").read_text().splitlines()
            available = next(int(row.split()[1]) // 1024 for row in memory if row.startswith("MemAvailable:"))
            return cls(allowed, host or allowed, min(available, memory_available_mb()), load)
        except (AttributeError, OSError, StopIteration, ValueError):
            return None


def admission(policy: Policy, resources: Resources | None) -> str | None:
    if not policy.enabled:
        return "DISABLED"
    if resources is None:
        return "RESOURCE_SAMPLE_UNAVAILABLE"
    if resources.available_mib < policy.minimum_available_mib:
        return "MEMORY_HEADROOM"
    if policy.workers > min(resources.allowed_cores, resources.host_cores - policy.reserved_cores):
        return "CPU_RESERVATION"
    if resources.load >= resources.host_cores * policy.maximum_load_fraction:
        return "CPU_PRESSURE"
    return None


class CycleTimeout(TimeoutError):
    """The worker may retain completed checks but may publish no completed cycle."""


class CycleCancelled(RuntimeError):
    """The lane was disabled while an isolated evidence job was active."""


class SnapshotChanged(ValueError):
    """An original artifact revision changed before evidence publication."""


class WorkerBusy(RuntimeError):
    """The evidence worker root already has a lease holder."""


class ManagedOutput(ValueError):
    """Ordinary evidence operations cannot use reserved managed destinations."""


def require_ordinary_namespace(path: Path) -> None:
    for candidate in (path, path.resolve()):
        if any(part.startswith(MANAGED_ROOT_PREFIX) for part in candidate.parts):
            raise ManagedOutput("PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION")


def require_ordinary_output(output: Path) -> None:
    require_ordinary_namespace(output)
    if output.absolute() != output.resolve():
        raise ValueError("Linked preflight directory")


def checkpoint(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise CycleTimeout("PREFLIGHT_CYCLE_DEADLINE")


def checkpoints(detail, order):
    from .swe3_phase import checkpoint as native_checkpoint

    seen = set()
    for unit in order["units"]:
        uid, component = unit["id"], unit["component"]
        for operation in (row["operation"] for row in unit["operations"]):
            scope = f"{uid}-{operation}"
            for kind in ("operation-contract", "operation-specifications"):
                if (detail / "stages" / f"unit-{scope}-{kind}.json").exists():
                    yield kind, unit, operation, native_checkpoint(detail, order, scope, kind)
        for scope, kind in ((uid, "static"), (uid, "dynamic"), (component, "static")):
            if (scope, kind) in seen or not (detail / "stages" / f"unit-{scope}-{kind}.json").exists():
                continue
            seen.add((scope, kind))
            receipt = native_checkpoint(detail, order, scope, kind)
            for view, body in ({f"{scope}-static": receipt} if "answer" in receipt else receipt).items():
                yield "diagram", unit, view, body


def worker_directory(path: Path, *, create=False) -> None:
    """Validate opt-in worker directories before opening their records."""
    if path.absolute() != path.resolve():
        raise ValueError("Linked preflight directory")
    try:
        info = path.lstat()
    except FileNotFoundError:
        if not create:
            return
        worker_directory(path.parent, create=True)
        path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise ValueError("Preflight directory is not private")


@contextmanager
def lease(path: Path, *, dir_fd=None):
    """Use the same kernel lock as the existing preflight service."""
    def require_lock_file(info):
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022
                or dir_fd is not None and (info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size != 0)):
            raise ValueError("Preflight worker lock is not a private regular file")

    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    if dir_fd is None:
        worker_directory(path.parent, create=True)
        try:
            require_lock_file(path.lstat())
        except FileNotFoundError:
            pass
        fd = os.open(path, os.O_CREAT | flags, 0o600)
    else:
        fd = os.open(path.name, flags, dir_fd=dir_fd)
    with os.fdopen(fd, "r+b") as handle:
        require_lock_file(os.fstat(handle.fileno()))
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def identity(body: dict) -> str:
    return sha256_bytes(canonical_json(body))


def runtime_fingerprints(script: Path | None = None) -> dict:
    root = REPO_ROOT / "factory/python/forge_factory/lrtx"
    runtime = {name: sha256_file(root / name) for name in
               ("heterogeneous_preflight.py", "swe3_design.py", "swe3_diagrams.py", "swe3_phase.py",
                "swe3_sources.py", "swe3_tasks.py", "structured.py")}
    runtime["preflight"] = sha256_file(script or REPO_ROOT / "tools/swe3_cpu_preflight.py")
    return runtime


def read_sealed(path: Path | str, *, sync=False, dir_fd=None) -> dict:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("Preflight evidence must be a regular file")
        raw = handle.read()
        if sync:
            os.fsync(handle.fileno())
    record = strict_json(raw, len(raw))
    if not isinstance(record, dict) or record.get("sha256") != identity({k: v for k, v in record.items() if k != "sha256"}):
        raise ValueError("Invalid preflight evidence seal")
    return record


def completion_matches(report: dict, attempt: dict) -> bool:
    rows = report.get("rows")
    return (
        report.get("schema") == REPORT_SCHEMA and attempt.get("schema") == ATTEMPT_SCHEMA
        and report.get("order") == attempt.get("order")
        and report.get("input") == attempt.get("input_sha256")
        and report.get("sha256") == attempt.get("evidence_sha256")
        and report.get("result") in COMPLETE and report["result"] == attempt.get("status")
        and isinstance(rows, list) and type(attempt.get("checked")) is int and attempt["checked"] == len(rows) > 0
        and all(isinstance(row, dict) and row.get("kind") in ("operation-contract", "operation-specifications", "diagram")
                and isinstance(row.get("name"), str) and isinstance(row.get("input"), str)
                and isinstance(row.get("issues"), list) for row in rows)
        and (report["result"] == "FINDINGS") == any(row["issues"] for row in rows)
        and type(attempt.get("pending")) is int and attempt["pending"] == 0
        and type(report.get("model_calls")) is int and report["model_calls"] == 0
        and type(attempt.get("model_calls")) is int and attempt["model_calls"] == 0
    )


def read_selection(directory: Path, order: str, *, pointer: dict | None = None, directory_fd=None) -> tuple[dict, dict]:
    """Return the selected pointer and report after verifying the completed attempt."""
    require_ordinary_namespace(directory)
    if not re.fullmatch(r"[0-9a-f]{64}", order):
        raise ValueError("Invalid preflight order digest")
    with ExitStack() as stack:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        if directory_fd is None:
            worker_directory(directory.parent)
            worker_directory(directory)
            directory_fd = os.open(directory, flags)
            stack.callback(os.close, directory_fd)
        location = os.open(order, flags, dir_fd=directory_fd)
        stack.callback(os.close, location)
        attempts = os.open("attempts", flags, dir_fd=directory_fd)
        stack.callback(os.close, attempts)
        for descriptor in (directory_fd, location, attempts):
            info = os.fstat(descriptor)
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
                raise ValueError("Preflight selection directory is not private")
        return _read_selection(location, attempts, order, pointer)


def _read_selection(location, attempts, order, pointer, *, include_attempt=False):
    if pointer is None:
        pointer = read_sealed("latest.json", dir_fd=location)
    elif pointer.get("sha256") != identity({key: value for key, value in pointer.items() if key != "sha256"}):
        raise ValueError("Invalid preflight pointer seal")
    key, receipt, witness = (pointer.get(field) for field in ("input", "receipt", "attempt_sha256"))
    attempt_id = pointer.get("attempt")
    if (pointer.get("schema") != POINTER_SCHEMA or pointer.get("order") != order
            or not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in (key, receipt, witness))
            or not isinstance(attempt_id, str) or not re.fullmatch(r"[0-9a-f]{32}", attempt_id)):
        raise ValueError("Invalid preflight pointer scope")
    attempt = read_sealed(f"{attempt_id}.json", dir_fd=attempts)
    if attempt.get("sha256") != witness or attempt.get("attempt") != attempt_id:
        raise ValueError("Preflight attempt does not match the pointer")
    report = read_sealed(f"{key}.json", dir_fd=location)
    if ((report.get("order"), report.get("input"), report.get("sha256")) != (order, key, receipt)
            or not completion_matches(report, attempt)):
        raise ValueError("Preflight report does not match the completed attempt")
    return (pointer, report, attempt) if include_attempt else (pointer, report)


def inspection_evidence(order: str, specifications: dict, directory: Path | None = None) -> dict | None:
    """Return exact deterministic evidence references for the inspection progress record."""
    if directory is None:
        configured = os.environ.get("FORGE_SWE3_CPU_PREFLIGHT_DIR")
        if not configured:
            return None
        directory = Path(configured)
    if not specifications:
        return None
    try:
        _, report = read_selection(directory, order)
        runtime = report.get("runtime")
        if not isinstance(runtime, dict) or any(runtime.get(name) != expected for name, expected in runtime_fingerprints().items()):
            return None
        inputs = {op: identity(receipt) for op, receipt in specifications.items()}
        matches = {row["name"]: row for row in report["rows"] if row["kind"] == "operation-specifications"
                   and inputs.get(row["name"]) == row["input"]}
        if not matches:
            return None
        return {"report_sha256": report["sha256"], "operations": len(matches),
                "findings": sum(len(row["issues"]) for row in matches.values())}
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        return None
