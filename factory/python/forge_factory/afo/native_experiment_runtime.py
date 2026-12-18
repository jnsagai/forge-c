"""Original Fabro and CPU serving lifetime evidence for an admitted experiment."""
from __future__ import annotations

from dataclasses import asdict, fields
import os
from pathlib import Path
import re
import stat

from ..common import data_root, sha256_bytes
from ..fabro import private_observation as fabro
from .durable import Refused, canonical, digest, immutable_json, strict_json
from .private_prepared_launch import _Snapshot

CODE = "NATIVE_EXPERIMENT_INSTANCE_CHANGED"
RUN_INVALID = "NATIVE_EXPERIMENT_RUN_UNCONFIRMED"
LIMIT = 65536
HASH = re.compile(r"[0-9a-f]{64}")
NET = re.compile(r"net:\[[0-9]+\]")


def _require(condition, code=CODE):
    if not condition:
        raise Refused(code)


def _record(snapshot, path, *, mode=None):
    raw = snapshot.read(path, limit=LIMIT, mode=mode, code=CODE)
    value = strict_json(raw, LIMIT)
    _require(type(value) is dict and canonical(value) == raw)
    return value, sha256_bytes(raw)


def private_subdirectory(root, parent, name):
    """Create one owner-only child under the existing protected descriptor."""
    _require(root.is_absolute() and root.resolve(strict=True) == root
             and isinstance(name, str) and name not in ("", ".", "..") and "/" not in name)
    snapshot = _Snapshot(root)
    with snapshot.directory(parent, code=CODE) as fd:
        try:
            os.mkdir(name, 0o700, dir_fd=fd)
            created = True
        except FileExistsError:
            created = False
        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        try:
            if created:
                # The data volume can inherit SGID even for a private directory.
                os.fchmod(child, 0o700)
            info = os.fstat(child)
            _require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)
            if created:
                os.fsync(child)
                os.fsync(fd)
        finally:
            os.close(child)
    directory = parent / name
    with snapshot.directory(directory, code=CODE):
        snapshot.recheck()
    return directory


def _instance_record(value):
    expected = {field.name for field in fields(fabro.PrivateFabroInstance)}
    _require(value.keys() == expected and value["version"] == fabro.PRIVATE_TERMINAL_DIALECT
             and type(value["pid"]) is int and value["pid"] > 0
             and type(value["uid"]) is int and value["uid"] >= 0
             and type(value["network_namespace"]) is str and NET.fullmatch(value["network_namespace"])
             and type(value["executable_sha256"]) is str and HASH.fullmatch(value["executable_sha256"]))
    value = dict(value)
    for name in ("executable_id", "storage_id", "sqlite_id"):
        pair = value[name]
        _require(type(pair) is list and len(pair) == 2 and all(type(item) is int and item >= 0 for item in pair))
        value[name] = tuple(pair)
    _require(all(type(value[name]) is str and value[name] for name in
                 ("base_url", "boot_id", "start_ticks", "executable", "storage", "listener_inode"))
             and fabro.LOOPBACK.fullmatch(value["base_url"])
             and value["start_ticks"].isdigit() and value["listener_inode"].isdigit()
             and all(Path(value[name]).is_absolute() for name in ("executable", "storage")))
    return fabro.PrivateFabroInstance(**value)


def enroll(root, process, base_url, storage, executable, version, *, network_namespace):
    """Bind the original live Fabro child after successful private startup."""
    try:
        root = Path(root)
        _require(version == fabro.PRIVATE_TERMINAL_DIALECT and NET.fullmatch(network_namespace)
                 and Path(storage) == root / "fabro/storage")
        instance = fabro.capture_instance(process, base_url, storage, executable, version,
                                          network_namespace=network_namespace)
        record = strict_json(canonical(asdict(instance)), LIMIT)
        _instance_record(record)
        directory = private_subdirectory(root, root / "run", "fabro-instances")
        snapshot = _Snapshot(root)
        sha = digest(record)
        path = directory / (sha + ".json")
        # Never pass an unverified existing leaf into immutable_json's replay
        # path. The protected stack lock owns creation of a new receipt.
        prior = snapshot.read(path, limit=LIMIT, optional=True, mode=0o400, code=CODE)
        if prior is not None:
            _require(prior == canonical(record))
            snapshot.recheck()
        else:
            with snapshot.directory(directory, code=CODE) as fd:
                _require(immutable_json(Path(f"/proc/self/fd/{fd}") / path.name, record) == sha)
        published = _Snapshot(root)
        checked, observed = _record(published, path, mode=0o400)
        _require(checked == record and observed == sha)
        published.recheck()
        return {"path": str(path), "sha256": sha}
    except Refused:
        raise
    except (OSError, ValueError, TypeError, KeyError):
        raise Refused(CODE) from None


def service_instance(root, job, execution, *, live):
    """Reopen the original service receipt; only the outer caller can inspect its host PID."""
    try:
        root = Path(root)
        _require(root.is_absolute() and root.resolve(strict=True) == root and job["profile"] == "cpu"
                 and job.get("native_experiment_ref") is not None)
        snapshot = _Snapshot(root)
        services, _ = _record(snapshot, root / "run/services.json", mode=0o600)
        startup = {key: job[key] for key in ("job_id", "nonce", "mission_id", "operations_epoch")}
        startup["lease_epoch"] = execution["lease_epoch"]
        ref = services.get("fabro_instance_ref")
        _require(type(ref) is dict and ref.keys() == {"path", "sha256"}
                 and type(ref["sha256"]) is str and HASH.fullmatch(ref["sha256"]))
        path = root / "run/fabro-instances" / (ref["sha256"] + ".json")
        _require(ref["path"] == str(path) and job.get("native_fabro_instance_ref", ref) == ref
                 and services["schema"] == "forge-c/lrtx-services/1" and services["root"] == str(root)
                 and services["profile"] == job["profile"] and services["profile_sha256"] == job["profile_sha256"]
                 and services["native_experiment_ref"] == job["native_experiment_ref"]
                 and services["startup_binding"] == startup and services["health"]["fabro"] is True)
        record, observed = _record(snapshot, path, mode=0o400)
        _require(observed == ref["sha256"])
        instance = _instance_record(record)
        current_network = os.readlink("/proc/self/ns/net")
        _require(instance.network_namespace == services["netns"] == current_network
                 and instance.storage == str(root / "fabro/storage")
                 and instance.base_url == f"http://127.0.0.1:{services['ports']['fabro']}"
                 and instance.uid == os.getuid())
        process = services["processes"]["fabro"]
        _require(process["pid"] == instance.pid and process["identity"] == {
            "boot_id": instance.boot_id, "start_ticks": instance.start_ticks,
            "uid": instance.uid, "netns": instance.network_namespace})
        if live:
            fabro._revalidate(instance)
        snapshot.recheck()
        return instance, services, ref
    except Refused:
        raise
    except (OSError, ValueError, TypeError, KeyError):
        raise Refused(CODE) from None


def bind_submission(job, execution):
    _, _, ref = service_instance(data_root(), job, execution, live=True)
    return ref


def _active_execution(store, job):
    from .execution_lifecycle import Executions

    execution = Executions(store).get(job["job_id"])
    _require(execution is not None and execution["job_id"] == job["job_id"]
             and execution["launch_nonce"] == job["nonce"] and execution["mission_id"] == job["mission_id"]
             and execution["admission_state"] == "NATIVE_ACCEPTED" and execution["identity_state"] == "CONFIRMED"
             and execution["authorization_state"] == "VALID" and execution["resource_lease"] == "HELD"
             and execution["task_outcome"] == "ACTIVE" and len(execution["native_run_ids"]) == 1
             and fabro.RUN_ID.fullmatch(execution["native_run_ids"][0]), RUN_INVALID)
    return execution


def _serving(root, services, observer):
    from ..lrtx import stack
    from . import native_request_provenance as provenance
    from .provider_recovery import current_instance

    if observer == provenance.SENDER:
        settings = stack.settings("cpu")
        _require(settings["root"].resolve() == root)
        instance = stack.serving_instance(settings)
    else:
        _require(observer == provenance.GATEWAY)
        instance = current_instance()
    _require(type(instance) is dict and instance == services["serving_instance"]
             and instance["profile"] == "cpu" and instance["profile_sha256"] == services["profile_sha256"])
    return instance


def _private_token(root, instance):
    snapshot = _Snapshot(root)
    raw = snapshot.read(Path(instance.storage) / "server.env", limit=16384, mode=0o600, code=RUN_INVALID)
    tokens = [line.split("=", 1)[1].strip() for line in raw.decode("utf-8").splitlines()
              if line.startswith("FABRO_DEV_TOKEN=")]
    _require(len(tokens) == 1 and fabro.BEARER.fullmatch(tokens[0]), RUN_INVALID)
    snapshot.recheck()
    return tokens[0]


def observe_identity(store, job, root, observer):
    """Join original native run, Fabro process receipt and current CPU lifetime."""
    from ..fabro.client import FabroClient, FabroUnavailable
    from . import native_request_provenance as provenance

    try:
        root = Path(root)
        _require(job.get("native_fabro_instance_ref") is not None)
        execution = _active_execution(store, job)
        native_id = execution["native_run_ids"][0]
        instance, services, ref = service_instance(root, job, execution, live=observer == provenance.SENDER)
        serving = _serving(root, services, observer)
        # Reuse the existing private API; no port relay or host API identity may
        # substitute for the common native namespace observation subject.
        token = _private_token(root, instance)
        labels = {"afo_agent": job["job_id"], "afo_attempt": job["attempt_id"], "afo_nonce": job["nonce"]}
        with FabroClient(base_url=instance.base_url, token=token, timeout=3, trust_env=False) as client:
            info = fabro._read_object(client, "/api/v1/system/info", timeout_s=3, max_bytes=fabro.SYSTEM_BYTES)
            _require(info.get("version") == instance.version and info.get("storage_dir") == instance.storage
                     and info.get("storage_engine") == "sqlite", RUN_INVALID)
            row = fabro._read_object(client, f"/api/v1/runs/{native_id}", timeout_s=3, max_bytes=fabro.DETAIL_BYTES)
            state = fabro._exact_run(row, native_id, job["workspace"], labels)
            _require(state in {"submitted", "pending", "runnable", "starting", "running", "blocked"}, RUN_INVALID)
            observation = client.observation_identity
        confirmed = _active_execution(store, job)
        final, after, final_ref = service_instance(root, job, confirmed, live=observer == provenance.SENDER)
        _require(confirmed["native_run_ids"] == [native_id] and final == instance and final_ref == ref
                 and _serving(root, after, observer) == serving, RUN_INVALID)
        return {"native_run_id": native_id, "native_instance_sha256": digest({
            "fabro_instance": ref["sha256"], "serving_instance": digest(serving), "observation_identity": observation})}
    except Refused:
        raise
    except (OSError, ValueError, TypeError, KeyError, FabroUnavailable):
        raise Refused(RUN_INVALID) from None
