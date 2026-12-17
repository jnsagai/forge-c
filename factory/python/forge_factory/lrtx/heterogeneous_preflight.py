"""Admission and process ownership for the optional deterministic evidence worker."""

from __future__ import annotations

import fcntl
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ..common import REPO_ROOT, canonical_json, sha256_bytes, sha256_file
from ..reliability.parallel import memory_available_mb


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


def checkpoint(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise CycleTimeout("PREFLIGHT_CYCLE_DEADLINE")


@contextmanager
def lease(path: Path):
    """Use the same kernel lock as the existing preflight service."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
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


def read_sealed(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError("Linked preflight evidence")
    record = json.loads(path.read_bytes())
    if not isinstance(record, dict) or record.get("sha256") != identity({k: v for k, v in record.items() if k != "sha256"}):
        raise ValueError("Invalid preflight evidence seal")
    return record


def inspection_evidence(order: str, specifications: dict, directory: Path | None = None) -> dict | None:
    """Return exact deterministic evidence references for the inspection progress record."""
    if directory is None:
        configured = os.environ.get("FORGE_SWE3_CPU_PREFLIGHT_DIR")
        if not configured:
            return None
        directory = Path(configured)
    if not specifications or not re.fullmatch(r"[0-9a-f]{64}", order):
        return None
    try:
        location = directory / order
        if location.is_symlink():
            return None
        pointer = read_sealed(location / "latest.json")
        key = pointer.get("input", "")
        if (pointer.get("schema") != "forge-c/swe3-cpu-preflight-pointer/1" or pointer.get("order") != order
                or not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key)):
            return None
        report = read_sealed(location / f"{key}.json")
        if (report.get("schema") != "forge-c/swe3-cpu-preflight/1" or report.get("input") != key
                or report.get("order") != order or report.get("sha256") != pointer.get("receipt")
                or report.get("model_calls") != 0 or report.get("result") not in {"PASS", "FINDINGS"}):
            return None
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
    except (OSError, KeyError, TypeError, ValueError):
        return None
