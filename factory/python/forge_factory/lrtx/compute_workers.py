"""Pinned CPU workers inside one existing managed provider lifetime.

The worker launcher and file pins follow the CPU compute-lab implementation.
Only the existing durable gateway can use these workers for generation.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

from ..afo.durable import Refused, digest, immutable_json, strict_json
from ..afo.provider_recovery import current_instance
from ..common import sha256_file
from . import profile, provider_process
from .admission import _meminfo
from .compute_profile import REFERENCE_MODELS, ComputeSettings, LocalComputeRuntime, require_cpu_runtime, server_arguments


class WorkerUnavailable(Refused):
    pass


def _revision(path: Path) -> dict:
    info = path.stat()
    return {"path": str(path), "size": info.st_size, "device": info.st_dev, "inode": info.st_ino,
            "modified": info.st_mtime_ns, "changed": info.st_ctime_ns}


def _identity(pid: int) -> dict:
    identity = provider_process.identity(pid)
    if not identity or identity.get("state") == "Z" or identity.get("uid") != os.getuid():
        raise WorkerUnavailable("COMPUTE_WORKER_PROCESS_UNPROVEN")
    return {key: value for key, value in identity.items() if key != "state"}


def _argv_bytes(argv: list[str]) -> bytes:
    return b"\0".join(os.fsencode(arg) for arg in argv) + b"\0"


def _observe_worker(parent_pid: int, argv: list[str], executable: dict, instance: dict) -> dict:
    """Observe only descendants of the gateway-owned sandbox process."""
    parent = _identity(parent_pid)
    pending, visited, matches = [parent_pid], set(), []
    expected = _argv_bytes(argv)
    try:
        while pending:
            pid = pending.pop()
            if pid in visited:
                continue
            visited.add(pid)
            if len(visited) > 128:
                raise WorkerUnavailable("COMPUTE_WORKER_OBSERVATION_BOUND")
            child = _identity(pid)
            proc = Path(f"/proc/{pid}")
            children = (proc / "task" / str(pid) / "children").read_text().split()
            pending.extend(int(value) for value in children)
            for fd in (proc / "fd").iterdir():
                try:
                    destination = os.readlink(fd)
                except FileNotFoundError:
                    continue
                if destination.startswith(("/dev/nvidia", "/dev/dri/", "/dev/accel/")):
                    raise WorkerUnavailable("COMPUTE_ACCELERATOR_DEVICE_ACCESS_OBSERVED")
            if (proc / "cmdline").read_bytes() == expected:
                actual = (proc / "exe").stat()
                if (child["pid_namespace"] == instance["init"]["pid_namespace"]
                        or os.readlink(proc / "ns/net") != instance["outer_holder"]["net_namespace"]
                        or (actual.st_dev, actual.st_ino) != (executable["device"], executable["inode"])):
                    raise WorkerUnavailable("COMPUTE_WORKER_EXECUTABLE_OR_NAMESPACE_CHANGED")
                matches.append((pid, child))
    except (OSError, ValueError) as exc:
        if isinstance(exc, Refused):
            raise
        raise WorkerUnavailable("COMPUTE_WORKER_OBSERVATION_UNAVAILABLE") from exc
    if len(matches) != 1 or _identity(parent_pid) != parent:
        raise WorkerUnavailable("COMPUTE_WORKER_IDENTITY_UNPROVEN")
    pid, worker = matches[0]
    if _identity(pid) != worker:
        raise WorkerUnavailable("COMPUTE_WORKER_IDENTITY_CHANGED")
    return {"parent_pid": parent_pid, "parent": parent, "pid": pid, "identity": worker,
            "argv_sha256": hashlib.sha256(expected).hexdigest()}


class ComputeWorkers:
    def __init__(self, selected: dict, runtime: LocalComputeRuntime, root: Path, *, runtime_sha256: str):
        self.profile, self.runtime, self.root = selected, runtime, root.resolve()
        if not isinstance(runtime_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", runtime_sha256):
            raise WorkerUnavailable("COMPUTE_RUNTIME_REFERENCE_INVALID")
        self.runtime_sha256 = runtime_sha256
        self.runtime_ref = {"path": str(self.root / "run/compute-runtime.json"), "sha256": runtime_sha256}
        self.settings = ComputeSettings.model_validate(selected["managed_compute"])
        self.models = profile.role_models(selected)
        if (selected["id"] != "cpu" or self.models != REFERENCE_MODELS
                or self.settings.residency != "both"
                or any(worker.backend != "cpu" for worker in self.settings.workers.values())):
            raise WorkerUnavailable("COMPUTE_ROLE_IDENTITIES_MISMATCH")
        try:
            require_cpu_runtime(runtime)
        except ValueError as exc:
            raise WorkerUnavailable("COMPUTE_REFERENCE_GGUF_IDENTITY_MISMATCH") from exc
        self.roles = {alias: role for role, alias in self.models.items()}
        self.routes = {alias: f"http://127.0.0.1:{self.settings.workers[role].port}"
                       for role, alias in self.models.items()}
        self.processes: dict[str, asyncio.subprocess.Process] = {}
        self.parents: dict[str, dict] = {}
        self.records: dict[str, dict] = {}
        self.receipt_revisions: dict[str, dict] = {}
        self.commands: dict[str, list[str]] = {}
        self.input_pins: dict[str, dict] = {}
        self.started_roles: set[str] = set()
        self.instance: dict | None = None
        self.retirement_required = False
        self.bwrap = shutil.which("bwrap")
        self.reasoning = selected["gateway"]["reasoning"]

    def _require_instance(self) -> dict:
        instance = current_instance()
        if (not instance or instance.get("profile") != self.profile["id"]
                or instance.get("profile_sha256") != self.profile["_sha256"]
                or instance.get("root") != str(self.root)
                or instance.get("cpu_runtime_ref") != self.runtime_ref
                or instance.get("schema") != "forge-c/managed-provider-instance/2"
                or os.getuid() == 0 or os.geteuid() != os.getuid()
                or instance.get("init", {}).get("uid") != os.getuid()
                or instance.get("outer_holder", {}).get("owner_view", {}).get("uid_map")
                != [[os.getuid(), os.getuid(), 1]]
                or instance.get("init_owner_view", {}).get("uid_map") != [[os.getuid(), os.getuid(), 1]]
                or os.readlink("/proc/self/ns/user") != instance["init_owner_view"]["user_namespace"]
                or os.readlink("/proc/self/ns/net") != instance["outer_holder"]["net_namespace"]
                or {name for _, name in socket.if_nameindex()} != {"lo"}):
            raise WorkerUnavailable("COMPUTE_REQUIRES_MANAGED_PRIVATE_CPU_INSTANCE")
        if self.instance is not None and digest(instance) != digest(self.instance):
            raise WorkerUnavailable("COMPUTE_PROVIDER_INSTANCE_CHANGED")
        return instance

    def status(self) -> dict:
        return {role: {"model": alias, "backend": "cpu",
                       "ready": not self.retirement_required and role in self.records
                       and role in self.processes and self.processes[role].returncode is None}
                for role, alias in self.models.items()}

    def identities(self) -> list[dict]:
        tags = []
        for role, alias in self.models.items():
            self.verify_current(alias)
            pin = self.records[role]["model"]
            want = self.profile["models"]["allowed"][alias]
            tags.append({"name": alias, "model": alias, "size": pin["size"], "digest": want["digest"],
                         "details": {"quantization_level": want.get("reported_quantization", want["quantization"])},
                         "gguf_sha256": pin["sha256"]})
        return tags

    def prepare_body(self, body: dict) -> dict:
        if body.get("model") not in self.roles:
            raise WorkerUnavailable("COMPUTE_MODEL_NOT_PINNED")
        bounds = [body[key] for key in ("max_tokens", "max_completion_tokens") if key in body]
        if len(bounds) != 1 or type(bounds[0]) is not int or bounds[0] <= 0:
            raise WorkerUnavailable("COMPUTE_CONTEXT_OUTPUT_RESERVE_REQUIRED")
        if bounds[0] >= self.settings.context_tokens:
            raise WorkerUnavailable("COMPUTE_CONTEXT_DOES_NOT_FIT")
        if (budget := body.get("thinking_budget_tokens")) is not None:
            if type(budget) is not int or budget < 0:
                raise WorkerUnavailable("COMPUTE_CONTEXT_THINKING_BUDGET_INVALID")
            return {**body, "thinking_budget_tokens": min(budget, bounds[0] // 2)}
        return body

    def check_measurement(self, body: dict, measurement: dict) -> None:
        bounds = [body[key] for key in ("max_tokens", "max_completion_tokens") if key in body]
        if measurement["input_tokens"] + bounds[0] > self.settings.context_tokens:
            raise WorkerUnavailable("COMPUTE_CONTEXT_DOES_NOT_FIT")

    def _pinned(self, path: Path, expected: str) -> dict:
        source = path
        path = source.resolve(strict=True)
        if not path.is_file():
            raise WorkerUnavailable("COMPUTE_RUNTIME_FILE_INVALID")
        record = {**_revision(path), "sha256": expected, "source_path": str(source)}
        previous = self.input_pins.get(str(path))
        if previous is not None:
            if previous != record:
                raise WorkerUnavailable("COMPUTE_RUNTIME_FILE_PIN_CHANGED")
        elif (sha256_file(path) != expected or source.resolve(strict=True) != path
              or _revision(path) != {key: val for key, val in record.items() if key not in ("sha256", "source_path")}):
            raise WorkerUnavailable("COMPUTE_RUNTIME_FILE_PIN_MISMATCH")
        self.input_pins[str(path)] = record
        return record

    def _command(self, role: str) -> tuple[list[str], dict[str, str], dict]:
        selected = self.settings.workers[role]
        build = self.runtime.builds.get("cpu")
        if not build or not self.bwrap:
            raise WorkerUnavailable("COMPUTE_CPU_BUILD_UNAVAILABLE")
        weight = self.runtime.weights[role]
        binary_pin = self._pinned(build.server, build.sha256)
        model_pin = self._pinned(weight.path, weight.sha256)
        with Path(model_pin["path"]).open("rb") as raw:
            if raw.read(4) != b"GGUF":
                raise WorkerUnavailable("COMPUTE_GGUF_SIGNATURE_INVALID")
        auxiliary = []
        weight_paths = {"path": Path(model_pin["path"])}
        for key in ("chat_template", "mtp_head"):
            path, pin = getattr(weight, key), getattr(weight, key + "_sha256")
            if bool(path) != bool(pin):
                raise WorkerUnavailable("COMPUTE_AUXILIARY_FILE_PIN_MISSING")
            if path and pin:
                pinned = self._pinned(path, pin)
                auxiliary.append(pinned)
                weight_paths[key] = Path(pinned["path"])
        weight = weight.model_copy(update=weight_paths)
        build = build.model_copy(update={"server": Path(binary_pin["path"])})
        launch = [self.bwrap, "--die-with-parent", "--unshare-pid", "--ro-bind", "/", "/", "--dev", "/dev",
                  "--proc", "/proc", "--bind", str(self.root), str(self.root)]
        env = {"PATH": os.defpath, "HOME": str(self.root), "LC_ALL": "C.UTF-8", "OMP_NUM_THREADS": "1",
               "CUDA_VISIBLE_DEVICES": "-1", "NVIDIA_VISIBLE_DEVICES": "void"}
        if build.library_dirs:
            env["LD_LIBRARY_PATH"] = ":".join(str(p.resolve(strict=True)) for p in build.library_dirs)
        effort = self.profile["runtime"]["managed_inspector_reasoning_effort"] if role == "inspector" else None
        args = server_arguments(build, weight, self.models[role], selected, self.settings, inspector_reasoning_effort=effort)
        self.commands[role] = args
        return launch + ["--", *args], env, {"backend": "cpu", "revision": build.revision,
                                              "binary": binary_pin, "model": model_pin, "auxiliary": auxiliary}

    async def served(self, model: str) -> bool:
        proc = self.processes.get(self.roles[model])
        if not proc or proc.returncode is not None:
            return False
        try:
            async with httpx.AsyncClient(base_url=self.routes[model], timeout=3, trust_env=False) as client:
                result = await client.get("/v1/models")
                return result.is_success and [row["id"] for row in result.json()["data"]] == [model]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return False

    def _receipt_path(self, record: dict) -> Path:
        return self.root / "run/provider-workers" / (digest(record) + ".json")

    def _verify_one(self, model: str, instance: dict) -> dict:
        role = self.roles[model]
        proc = self.processes.get(role)
        record = self.records.get(role)
        if not proc or proc.returncode is not None or not record:
            raise WorkerUnavailable("COMPUTE_WORKER_NOT_WARM")
        if record.get("instance_sha256") != digest(instance) or record.get("runtime_sha256") != self.runtime_sha256:
            raise WorkerUnavailable("COMPUTE_WORKER_RECEIPT_CHANGED")
        path = self._receipt_path(record)
        info = path.stat()
        if (path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o777 != 0o400 or info.st_nlink != 1
                or _revision(path) != self.receipt_revisions.get(role) or info.st_size > 16384):
            raise WorkerUnavailable("COMPUTE_WORKER_RECEIPT_CHANGED")
        raw = path.read_bytes()
        if (hashlib.sha256(raw).hexdigest() != digest(record) or strict_json(raw, 16384) != record
                or _revision(path) != self.receipt_revisions[role]
                or _identity(os.getpid()) != record["gateway"]
                or _observe_worker(proc.pid, self.commands[role], record["binary"], instance) != record["worker"]):
            raise WorkerUnavailable("COMPUTE_WORKER_RECEIPT_CHANGED")
        for pin in (record["binary"], record["model"], *record["auxiliary"]):
            actual = Path(pin["path"])
            if (Path(pin["source_path"]).resolve(strict=True) != actual
                    or _revision(actual) != {key: value for key, value in pin.items() if key not in ("sha256", "source_path")}):
                raise WorkerUnavailable("COMPUTE_RUNTIME_FILE_PIN_CHANGED")
        return record

    def verify_current(self, model: str) -> dict:
        try:
            if self.retirement_required or self.instance is None or model not in self.roles:
                raise WorkerUnavailable("COMPUTE_LIFETIME_RETIRED_OR_UNQUALIFIED")
            instance = self._require_instance()
            records = {alias: self._verify_one(alias, instance) for alias in self.models.values()}
            return records[model]
        except (Refused, KeyError, OSError, ValueError) as exc:
            self.retirement_required = True
            if isinstance(exc, Refused):
                raise
            raise WorkerUnavailable("COMPUTE_WORKER_CUSTODY_UNVERIFIED") from exc

    async def require_current(self, model: str) -> dict:
        record = self.verify_current(model)
        for alias in self.models.values():
            if not await self.served(alias):
                self.retirement_required = True
                raise WorkerUnavailable("COMPUTE_SERVED_MODEL_CHANGED")
        if self.verify_current(model) != record:
            self.retirement_required = True
            raise WorkerUnavailable("COMPUTE_WORKER_RECEIPT_CHANGED")
        return record

    async def _start_worker(self, model: str) -> None:
        role = self.roles[model]
        if self.retirement_required or role in self.started_roles:
            raise WorkerUnavailable("COMPUTE_WORKER_REPLACEMENT_REFUSED")
        self.started_roles.add(role)
        instance = self._require_instance()
        available = _meminfo().get("mem_available_mib")
        if available is None or available < self.settings.available_memory_floor_mib:
            raise WorkerUnavailable("COMPUTE_MEMORY_MARGIN_UNAVAILABLE")
        command, env, evidence = await asyncio.to_thread(self._command, role)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.settings.workers[role].port))
        started = time.monotonic()
        from .profile import private_write_file

        log_path = self.root / "logs" / f"compute-{role}.log"
        if not private_write_file(self.root, log_path):
            raise WorkerUnavailable("COMPUTE_LOG_PATH_INVALID")
        with log_path.open("ab", buffering=0) as log:
            proc = await asyncio.create_subprocess_exec(*command, env=env, stdin=asyncio.subprocess.DEVNULL,
                                                       stdout=log, stderr=log, start_new_session=True)
        self.processes[role] = proc
        self.parents[role] = _identity(proc.pid)
        async with asyncio.timeout(self.settings.load_deadline_s):
            while not await self.served(model):
                if proc.returncode is not None:
                    raise WorkerUnavailable("COMPUTE_WORKER_START_FAILED")
                await asyncio.sleep(0.5)
        record = {"schema": "forge-c/managed-cpu-worker/1", "instance_sha256": digest(instance),
                  "runtime_sha256": self.runtime_sha256, "gateway": _identity(os.getpid()), "role": role, "alias": model, **evidence,
                  "worker": _observe_worker(proc.pid, self.commands[role], evidence["binary"], instance),
                  "load_ms": round((time.monotonic() - started) * 1000, 1)}
        self._require_instance()
        path = self._receipt_path(record)
        immutable_json(path, record)
        self.receipt_revisions[role] = _revision(path)
        self.records[role] = record
        self._verify_one(model, self._require_instance())

    async def stop(self, role: str) -> None:
        proc = self.processes.get(role)
        if proc and proc.returncode is None:
            # Never signal a reused process group. If custody is uncertain,
            # the original managed namespace remains the recovery boundary.
            if self.parents.get(role) != _identity(proc.pid):
                raise WorkerUnavailable("COMPUTE_WORKER_STOP_IDENTITY_CHANGED")
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), 8)
            except TimeoutError:
                if self.parents.get(role) != _identity(proc.pid):
                    raise WorkerUnavailable("COMPUTE_WORKER_STOP_IDENTITY_CHANGED")
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await proc.wait()
        self.processes.pop(role, None)

    def finished(self, complete: bool) -> None:
        if not complete:
            self.retirement_required = True

    async def stream_lines(self, response):
        stream = response.aiter_lines()
        deadline = time.monotonic() + self.settings.first_token_deadline_s
        while True:
            try:
                async with asyncio.timeout(max(0, deadline - time.monotonic())):
                    line = await anext(stream)
            except StopAsyncIteration:
                return
            if line.startswith("data: ") and line[6:] != "[DONE]":
                try:
                    event = json.loads(line[6:])
                    if any(choice.get("delta") or choice.get("finish_reason")
                           for choice in event.get("choices", [])):
                        deadline = time.monotonic() + self.settings.idle_deadline_s
                except (ValueError, AttributeError):
                    pass
            yield line

    @asynccontextmanager
    async def running(self):
        if self.instance is not None or self.started_roles:
            raise WorkerUnavailable("COMPUTE_WORKER_REPLACEMENT_REFUSED")
        self.instance = self._require_instance()
        if self.root.stat().st_uid != os.getuid() or self.root.stat().st_mode & 0o077:
            raise WorkerUnavailable("COMPUTE_ROOT_MUST_BE_PRIVATE")
        from .profile import private_write_file

        lock_path = self.root / "inference.lock"
        if not private_write_file(self.root, lock_path):
            raise WorkerUnavailable("COMPUTE_LOCK_PATH_INVALID")
        (self.root / "logs").mkdir(mode=0o700, exist_ok=True)
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                for alias in self.models.values():
                    await self._start_worker(alias)
                await self.require_current(self.models["author"])
                if (_meminfo().get("mem_available_mib") or 0) < self.settings.available_memory_floor_mib:
                    raise WorkerUnavailable("COMPUTE_DUAL_RESIDENCY_MEMORY_MARGIN_UNAVAILABLE")
                yield
            finally:
                self.retirement_required = True
                for role in list(self.processes):
                    await self.stop(role)
