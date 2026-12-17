"""Read-only validation of the signed private SWE.3 intake package."""

from __future__ import annotations

import errno
import hashlib
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tomllib
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from jsonschema import Draft202012Validator, FormatChecker

from ..common import REPO_ROOT, sha256_bytes, utc_now
from ..fabro.private_observation import PrivateFabroInstance, _directory
from ..fabro.runconfig import render_run_toml
from ..workflow.builder import binding_for
from . import authz, contracts, policy
from .durable import Refused, canonical, digest, strict_json
from .operations import Intent
from .queue import PRIVATE_INTAKE_OWNER, PRIVATE_INTAKE_SCOPE, QueueError, Store, order_id_for

SCHEMA = REPO_ROOT / "specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-prepared-launch.schema.json"
LIMIT = 64 * 1024
BAD_MANIFEST = "PRIVATE_PREPARED_MANIFEST_INVALID"
AUTHORITY_CHANGED = "PRIVATE_PREPARED_AUTHORITY_CHANGED"
INPUT_CHANGED = "PRIVATE_PREPARED_INPUT_CHANGED"
INSTANCE_CHANGED = "PRIVATE_PREPARED_INSTANCE_CHANGED"
EXPIRED = "PRIVATE_PREPARED_EXPIRED"
JOURNAL_UNVERIFIED = "PRIVATE_PREPARED_JOURNAL_UNVERIFIED"
CLAIM_HELD = "PRIVATE_PREPARED_CLAIM_HELD"
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
NATIVE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,120}")


@dataclass(frozen=True)
class _ClaimCustody:
    journal_directory_id: tuple[int, int]
    journal_id: tuple[int, int]


@dataclass(frozen=True)
class PreparedLaunch:
    manifest_sha256: str
    order_id: str
    work_order: str
    workspace: Path
    detail: Path
    graph: Path
    toml: Path
    hook_binding: Path
    workspace_manifest: Path
    file_hashes: tuple[tuple[str, str], ...]
    operations_lock_id: tuple[int, int]
    operations_epoch: int
    instance: PrivateFabroInstance
    deadline_epoch_ms: int
    worker_output: Path
    worker_manifest_sha256: str
    claim_custody: _ClaimCustody | None = None


def _require(condition, code):
    if not condition:
        raise Refused(code)


def _identity(info):
    return info.st_dev, info.st_ino


def _revision(info):
    return (*_identity(info), info.st_size, info.st_mode, info.st_uid, info.st_nlink, info.st_ctime_ns, info.st_mtime_ns)


def _object(raw, limit, code):
    try:
        result = strict_json(raw.decode("utf-8"), limit)
    except (UnicodeError, Refused) as exc:
        raise Refused(code) from exc
    _require(isinstance(result, dict), code)
    return result


def read_prepared_envelope(path):
    try:
        fd = os.open(path, FILE_FLAGS)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("envelope is not a regular file")
            envelope = strict_json(stream.read(LIMIT + 1), LIMIT)
            if not isinstance(envelope, dict):
                raise ValueError("envelope is not an object")
            return envelope
    except (OSError, ValueError) as exc:
        raise QueueError("PRIVATE_PREPARED_ENVELOPE_INVALID") from exc


class _Snapshot:
    """Record named private objects and compare them from fresh paths under the original lock."""

    def __init__(self, root):
        self.root = root
        self.directories = {}
        self.directory_codes = {}
        self.files = {}

    @contextmanager
    def directory(self, path, *, code=None):
        path = Path(path)
        parts = path.relative_to(self.root).parts
        _require(".." not in parts, INPUT_CHANGED)
        with _directory(self.root) as root_fd:
            fd = os.dup(root_fd)
            try:
                current = self.root
                self._accept_directory(current, fd, code)
                for name in parts:
                    current /= name
                    try:
                        child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
                    except OSError as exc:
                        raise Refused(self._directory_code(current, code)) from exc
                    os.close(fd)
                    fd = child
                    self._accept_directory(current, fd, code)
                yield fd
            finally:
                os.close(fd)

    def _directory_code(self, path, override):
        default = AUTHORITY_CHANGED if path.is_relative_to(self.root / "authority") else INPUT_CHANGED
        return self.directory_codes.setdefault(path, override or default)

    def _accept_directory(self, path, fd, override):
        info = os.fstat(fd)
        code = self._directory_code(path, override)
        _require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, code)
        identity = _identity(info)
        _require(self.directories.setdefault(path, identity) == identity, code)

    def read(self, path, *, limit=LIMIT, optional=False, mode=None, code=INPUT_CHANGED):
        try:
            with self.directory(path.parent) as parent:
                try:
                    fd = os.open(path.name, FILE_FLAGS, dir_fd=parent)
                except FileNotFoundError:
                    if not optional:
                        raise
                    observed = None
                    raw = None
                else:
                    with os.fdopen(fd, "rb") as handle:
                        info = os.fstat(fd)
                        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                                 and info.st_nlink == 1 and not info.st_mode & 0o077
                                 and (mode is None or stat.S_IMODE(info.st_mode) == mode), code)
                        observed = _revision(info)
                        _require(info.st_size <= limit, code)
                        raw = handle.read(limit + 1)
                        _require(len(raw) == info.st_size and _revision(os.fstat(fd)) == observed, code)
                        _require(_revision(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) == observed, code)
        except (OSError, ValueError) as exc:
            if isinstance(exc, Refused) and exc.code == code:
                raise
            raise Refused(code) from exc
        record = (observed, raw, limit, optional, mode, code)
        _require(self.files.setdefault(path, record) == record, code)
        return raw

    def recheck(self):
        for path in self.directories.copy():
            with self.directory(path):
                pass
        for path, (_, _, limit, optional, mode, code) in self.files.items():
            self.read(path, limit=limit, optional=optional, mode=mode, code=code)


def _checkout(source, expected_commit):
    from ..workorder import factory_revision

    _require(source == REPO_ROOT and source.resolve(strict=True) == source, INPUT_CHANGED)
    _require(sys.dont_write_bytecode and sys.pycache_prefix and os.environ.get("GIT_OPTIONAL_LOCKS") == "0", INPUT_CHANGED)
    cache = Path(sys.pycache_prefix)
    _require(cache.is_absolute() and cache.resolve() == cache and not cache.is_relative_to(source)
             and (not cache.exists() or (cache.is_dir() and not any(cache.iterdir()))), INPUT_CHANGED)
    _require({key for key in os.environ if key.startswith("GIT_")} == {"GIT_OPTIONAL_LOCKS"}
             and not (set(os.environ) & {"PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"}), INPUT_CHANGED)
    _require(os.environ.get("PYTHONPATH") == str(source / "factory/python"), INPUT_CHANGED)
    fsmonitor = subprocess.run(["git", "config", "--type=bool", "--get", "core.fsmonitor"], cwd=source,
                               capture_output=True, timeout=20)
    _require(fsmonitor.returncode == 1 or (fsmonitor.returncode == 0 and fsmonitor.stdout.strip() == b"false"), INPUT_CHANGED)
    revision = factory_revision(require_observed=True)
    _require(revision["commit"] == expected_commit and revision["dirty"] is False, INPUT_CHANGED)
    status = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=source, timeout=20)
    tracked = subprocess.check_output(["git", "ls-files", "-v", "-z"], cwd=source, timeout=20)
    entries = tracked.split(b"\0")[:-1]
    _require(not status and all(entry.startswith(b"H ") for entry in entries), INPUT_CHANGED)
    tracked_paths = {os.fsdecode(entry[2:]) for entry in entries}
    for name, module in sys.modules.copy().items():
        if name == "forge_factory" or name.startswith("forge_factory."):
            path = Path(module.__file__).resolve(strict=True)
            _require(path.is_relative_to(source) and str(path.relative_to(source)) in tracked_paths, INPUT_CHANGED)


def _manifest(snapshot, envelope):
    path = snapshot.root / "intake/launch.json"
    raw = snapshot.read(path, mode=0o600, code=BAD_MANIFEST)
    manifest = _object(raw, LIMIT, BAD_MANIFEST)
    try:
        schema = strict_json(SCHEMA.read_bytes(), LIMIT)
        _require(Draft202012Validator(schema, format_checker=FormatChecker()).is_valid(manifest), BAD_MANIFEST)
        _require(raw == canonical(manifest), BAD_MANIFEST)
        manifest_sha = sha256_bytes(raw)
        request = dict(manifest["request"])
        order_id = request.pop("order_id")
        request["manifest_sha256"] = manifest_sha
        _require(request == envelope and not contracts.errors("work-order", request), BAD_MANIFEST)
        _require(order_id == order_id_for(request["tenant_scope"], request["request_id"]), BAD_MANIFEST)
        instance = manifest["fabro"]
        for pair in (manifest["operations"]["lock_id"], instance["executable_id"], instance["storage_id"], instance["sqlite_id"]):
            _require(all(type(value) is int for value in pair), BAD_MANIFEST)
        for pair in manifest.get("claim_custody", {}).values():
            _require(all(type(value) is int for value in pair), BAD_MANIFEST)
        _require(all(type(value) is int for value in (manifest["operations"]["epoch"], manifest["expires_epoch_ms"],
                                                      instance["uid"], instance["pid"])), BAD_MANIFEST)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        if isinstance(exc, Refused):
            raise
        raise Refused(BAD_MANIFEST) from exc
    return manifest


def _product_window(snapshot, envelope):
    directory = snapshot.root / "authority/product"
    ref = envelope["authorization_ref"]
    record_file, signature_file = f"{ref}.json", f"{ref}.sig"
    files = {name: snapshot.read(directory / name, optional=name == "revoked.txt", code=AUTHORITY_CHANGED)
             for name in ("afo.yaml", "allowed-signers", record_file, signature_file, "revoked.txt")}
    loaded = yaml.safe_load(files["afo.yaml"])
    _require(isinstance(loaded, dict) and loaded.get("mode") == "PILOT" and loaded.get("authorization_ref") == ref,
             AUTHORITY_CHANGED)
    grant = _object(files[record_file], LIMIT, AUTHORITY_CHANGED)
    _require(grant.get("authorization_id") == ref and grant.get("signature_ref") == signature_file
             and grant.get("approver") == envelope["approved_by"]
             and grant.get("signed_runbook_ref") == f"private-fabro:{envelope['manifest_sha256']}", AUTHORITY_CHANGED)
    scope = grant.get("scope")
    request = {"order_id": envelope["request_id"], "driver_class": envelope["driver_class"], "model": envelope["model_profile"]}
    _require(isinstance(scope, dict) and all(scope.get(plural) == [request[field]] for plural, field in
             (("order_ids", "order_id"), ("driver_classes", "driver_class"), ("models", "model"))), AUTHORITY_CHANGED)
    now = datetime.now(UTC)
    with TemporaryDirectory(prefix="forge-private-launch-verification-") as stage:
        stage = Path(stage)
        for name, data in files.items():
            if data is not None:
                (stage / name).write_bytes(data)
        signers = stage / "allowed-signers"
        effective = policy.load(stage / "afo.yaml", auth_base=stage, allowed_signers=signers, now=now, log=False)
        _require(effective.mode == "PILOT" and effective.authorization_id == ref
                 and effective.sha256 == sha256_bytes(canonical(loaded)), AUTHORITY_CHANGED)
        for action in ("submit_workorder", "launch_workorder"):
            decision = authz.verify(grant, policy_sha256=effective.sha256, mode=effective.mode, action=action,
                                    request=request, now=now, base=stage, allowed_signers=signers)
            _require(decision.allow, decision.code)
    return (datetime.fromisoformat(grant["issued_utc"]), datetime.fromisoformat(grant["expires_utc"]),
            effective.get("queue.max_queued_orders"))


def _epoch_ms(text):
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


def _trusted_tool_path(path):
    def trusted(candidate):
        candidate = Path(candidate)
        return candidate.resolve(strict=True) == candidate and all(
            info.st_uid == 0 and not info.st_mode & 0o022 for info in
            (entry.stat() for entry in (candidate, *candidate.parents))
        )

    locations = path.split(os.pathsep)
    _require(all(Path(location).is_absolute() and trusted(location) for location in locations), INPUT_CHANGED)
    for tool in ("git", "ssh-keygen"):
        found = shutil.which(tool, path=path)
        _require(found is not None and trusted(found), INPUT_CHANGED)


def _environment(root, source, native):
    values = {"FORGE_STATE_DIR": str(root), "FORGE_DATA_ROOT": str(root / "data"),
              "FORGE_OPERATIONS_INTENT": str(root / "authority/operations.json"),
              "FORGE_LRTX_GATEWAY_URL": native["denied_provider_url"]}
    disabled = ("FORGE_OWNER_DEVELOPMENT_RECORD", "FORGE_OWNER_DEVELOPMENT_SHA256", "FORGE_AFO_QUEUE_SCOPE",
                "FORGE_LRTX_CONTEXT_TOKENS", "FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL")
    _require(all(os.environ.get(key) == value for key, value in values.items())
             and not any(os.environ.get(key) for key in disabled)
             and os.environ.get("FORGE_REPO_ROOT", str(source)) == str(source)
             and os.environ.get("FORGE_LRTX_PROFILE", native["profile"]) == native["profile"]
             and os.environ.get("PATH"), INPUT_CHANGED)
    path = os.environ["PATH"]
    _trusted_tool_path(path)
    interpreter = Path(sys.executable)
    image = interpreter.stat()
    _require(interpreter.is_absolute() and stat.S_ISREG(image.st_mode) and not image.st_mode & 0o002
             and image.st_uid in (0, os.getuid()) and _identity(image) == _identity(Path("/proc/self/exe").stat()), INPUT_CHANGED)
    return path, str(interpreter), _revision(image)


def _fabro(snapshot, record, denied_provider_url, expected_image=None):
    record = dict(record)
    for key in ("executable_id", "storage_id", "sqlite_id"):
        record[key] = tuple(record[key])
    instance = PrivateFabroInstance(**record)
    executable = Path(instance.executable)
    storage = Path(instance.storage)
    _require(instance.uid == os.getuid() and instance.base_url != denied_provider_url
             and storage.is_relative_to(snapshot.root) and storage != snapshot.root
             and str(storage) == instance.storage and str(executable) == instance.executable, INSTANCE_CHANGED)
    with _directory(executable.parent) as parent, os.fdopen(os.open(executable.name, FILE_FLAGS, dir_fd=parent), "rb") as image:
        initial = os.fstat(image.fileno())
        revision = _revision(initial)
        _require(stat.S_ISREG(initial.st_mode) and _identity(initial) == instance.executable_id, INSTANCE_CHANGED)
        if expected_image is None:
            _require(hashlib.file_digest(image, "sha256").hexdigest() == instance.executable_sha256, INSTANCE_CHANGED)
        else:
            _require(revision == expected_image, INSTANCE_CHANGED)
        _require(_revision(os.fstat(image.fileno())) == revision
                 and _revision(os.stat(executable.name, dir_fd=parent, follow_symlinks=False)) == revision, INSTANCE_CHANGED)
    with snapshot.directory(storage, code=INSTANCE_CHANGED) as root_fd, snapshot.directory(storage / "db", code=INSTANCE_CHANGED) as db_fd:
        _require(_identity(os.fstat(root_fd)) == instance.storage_id, INSTANCE_CHANGED)
        fd = os.open("fabro.sqlite3", FILE_FLAGS, dir_fd=db_fd)
        try:
            info = os.fstat(fd)
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                     and not info.st_mode & 0o077 and _identity(info) == instance.sqlite_id
                     and os.pread(fd, 16, 0) == b"SQLite format 3\0"
                     and _identity(os.stat("fabro.sqlite3", dir_fd=db_fd, follow_symlinks=False)) == instance.sqlite_id,
                     INSTANCE_CHANGED)
        finally:
            os.close(fd)
    return instance, revision


def _checked_fabro(snapshot, record, denied_provider_url, expected_image=None):
    try:
        return _fabro(snapshot, record, denied_provider_url, expected_image)
    except (OSError, ValueError, TypeError) as exc:
        if isinstance(exc, Refused) and exc.code == INSTANCE_CHANGED:
            raise
        raise Refused(INSTANCE_CHANGED) from exc


def _archive(snapshot, order):
    from ..lrtx.swe3_sources import open_sources

    def location(key, leaf):
        path = Path(order[key])
        _require(str(path) == order[key] and path.parent.parent == snapshot.root / "inputs"
                 and path.name == leaf and NATIVE_NAME.fullmatch(path.parent.name), INPUT_CHANGED)
        with snapshot.directory(path):
            pass
        return path

    architecture = location("architecture", "architecture")
    source = location("source", "workspace")
    with snapshot.directory(source.parent / "delivered"):
        pass
    try:
        bundle = open_sources(architecture, source)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise Refused(INPUT_CHANGED) from exc
    handoff = bundle["handoff"]
    _require(handoff["work_order"] == order["upstream_order"] == architecture.parent.name
             and handoff["source"]["order"] == source.parent.name
             and handoff["receipt_sha256"] == order["input_receipt"], INPUT_CHANGED)
    return bundle


def _read_prepared_files(snapshot, native, detail, workspace):
    run = workspace / ".forge-run"
    paths = {"order": detail / "order.json", "graph": run / "workflow.fabro", "toml": run / "workflow.toml",
             "hook_binding": run / "binding.json", "workspace_manifest": run / "manifest.json"}
    files = {name: snapshot.read(path, limit=(512 if name == "graph" else 256) * 1024) for name, path in paths.items()}
    _require({name: sha256_bytes(raw) for name, raw in files.items()} == native["files"], INPUT_CHANGED)
    return paths, files


def _prepared_files(snapshot, native, workspace, profile_id, paths, files, nodes):
    from ..brownfield import resume
    from ..lrtx import profile, swe3_module, swe3_order

    order = _object(files["order"], 256 * 1024, INPUT_CHANGED)
    computed_seal = swe3_order.identity({key: value for key, value in order.items() if key != "order_sha256"})
    _require(order["previous"] is None
             and order["schema"] == "forge-c/swe3-grouped-order/1" and order["phase"] == "SWE.3"
             and order["through"] == "intake" and order["profile"] == profile_id == native["profile"]
             and order["order_sha256"] == native["order_sha256"] == computed_seal
             and all(order[key] == native[key] for key in ("work_order", "input_receipt", "profile_sha256", "pilot_operations")),
             INPUT_CHANGED)
    approved = profile.load(profile_id)
    roles = profile.role_models(approved)
    _require(approved.get("local_only") is True and set(roles) == {"author", "inspector"}
             and all(isinstance(role, str) and role for role in roles.values()) and len(set(roles.values())) == 2
             and order["roles"] == roles and roles["author"] == native["model"]
             and approved["_sha256"] == native["profile_sha256"], INPUT_CHANGED)
    archive = _archive(snapshot, order)
    module = swe3_module.module(archive)
    criteria = swe3_order.review_profile()
    pilot = native["pilot_operations"]
    _require(pilot == sorted(pilot) and order["module"] == module and "staged_review_version" not in order
             and order["module_rules_sha256"] == swe3_module.binding(archive)
             and order["criteria_sha256"] == criteria["sha256"]
             and order["units"] == swe3_order.selected_units(archive["units"], pilot)
             and order["scope_count"] == len(pilot) and order["total_operations"] == len(archive["functions"]), INPUT_CHANGED)
    manifest = _object(files["workspace_manifest"], 256 * 1024, INPUT_CHANGED)
    inherited = {key: archive["manifest"][key] for key in swe3_order.WORKSPACE_INHERITED_FIELDS if key in archive["manifest"]}
    workspace_profile = {"id": profile_id, "version": approved["version"], "config": approved["_path"],
                         "config_sha256": approved["_sha256"]}
    semantic = ((approved.get("safec") or {}).get("engine") or {}).get("semantic_profile")
    if semantic == "register-io-0.2":
        workspace_profile["semantic_profile"] = semantic
    fixed = {**inherited, "work_order": native["work_order"], "purpose": "ASPICE_ONLY",
             "phase_scope": {"stop_after": "SWE.3", "predecessor": order["upstream_order"]},
             "local_profile": workspace_profile,
             "swe3_design_first": {"input_receipt": order["input_receipt"], "qualification_only": True}}
    revision = manifest["factory_revision"]
    resume_id = manifest["resume_identity"]
    _require(isinstance(revision, dict) and isinstance(resume_id, dict)
             and manifest.keys() == (fixed.keys() | {"created_at", "factory_revision", "resume_identity"})
             and all(canonical(manifest[key]) == canonical(value) for key, value in fixed.items())
             and revision.get("commit") == native["factory_revision"] and revision.get("dirty") is False
             and revision.get("basis") == "recorded_at_prepare"
             and resume_id["schema"] == resume.SCHEMA and resume_id["limits"] == archive["manifest"]["resume_identity"]["limits"]
             and resume_id["contract_sha256"] == sha256_bytes(canonical(resume.contract(manifest))), INPUT_CHANGED)
    _epoch_ms(manifest["created_at"])
    title = swe3_order.display_title(native["work_order"], True, False, module=module)
    expected = binding_for(native["work_order"], str(workspace), nodes)
    toml = render_run_toml("workflow.fabro", title, paths["hook_binding"], model=roles["author"],
                           provider=approved["provider"], binding_id=expected.binding_id)
    _require(order["display_title"] == title
             and _object(files["hook_binding"], 256 * 1024, INPUT_CHANGED) == asdict(expected)
             and files["toml"] == toml.encode("utf-8"), INPUT_CHANGED)
    tomllib.loads(toml)
    return order


def _checked_worker(snapshot, manifest, order, detail):
    from ..lrtx import heterogeneous_preflight, swe3_preflight_cohort, swe3_preflight_progress

    pinned = manifest["worker"]
    output = snapshot.root / pinned["root_name"] / "preflight"
    path = snapshot.root / "authority/manifest.json"
    worker = _object(snapshot.read(path, code=AUTHORITY_CHANGED), LIMIT, AUTHORITY_CHANGED)
    epoch = manifest["operations"]["epoch"]
    values = {"schema": swe3_preflight_cohort.EXECUTION_MANIFEST_SCHEMA, "detail": str(detail), "output": str(output),
              "operations_epoch": epoch, **{key: order[key] for key in ("work_order", "order_sha256", "input_receipt")}}
    _require(worker.keys() == (swe3_preflight_cohort.MANIFEST_FIELDS | {"resources", "toolchain"})
             and all(worker.get(key) == value for key, value in values.items())
             and type(worker["operations_epoch"]) is int and type(worker["expires_epoch_ms"]) is int
             and heterogeneous_preflight.identity(worker) == pinned["cohort_manifest_sha256"], AUTHORITY_CHANGED)
    with snapshot.directory(output), snapshot.directory(detail):
        binding = {"schema": swe3_preflight_progress.BINDING, "detail": str(detail), "output": str(output),
                   "parent_id": list(snapshot.directories[snapshot.root]), "detail_id": list(snapshot.directories[detail]),
                   "output_id": list(snapshot.directories[output])}
    _require(canonical(order["preflight"]) == canonical(binding), INPUT_CHANGED)
    return worker["expires_epoch_ms"], output, pinned["cohort_manifest_sha256"]


def _check_intent(snapshot, intent, authority_fd, epoch, lock_id):
    lock = intent.path.with_suffix(".lock")
    snapshot.read(lock, mode=0o600, code=AUTHORITY_CHANGED)
    _require(_identity(os.stat(lock.name, dir_fd=authority_fd, follow_symlinks=False)) == lock_id, AUTHORITY_CHANGED)
    snapshot.read(intent.path, code=AUTHORITY_CHANGED)
    record = intent.read(dir_fd=authority_fd)
    _require(record["mode"] == "RUNNING" and record["epoch"] == epoch, AUTHORITY_CHANGED)


def _verify_locked(snapshot, source, envelope, manifest, intent, authority_fd):
    from ..lrtx import swe3_order

    epoch = manifest["operations"]["epoch"]
    lock_id = tuple(manifest["operations"]["lock_id"])
    _check_intent(snapshot, intent, authority_fd, epoch, lock_id)
    native = manifest["native"]
    environment = _environment(snapshot.root, source, native)
    root = snapshot.root / "workorders" / native["work_order"]
    workspace, detail = root / "workspace", root / "detailed-design"
    paths, files = _read_prepared_files(snapshot, native, detail, workspace)
    graph, nodes = swe3_order.graph(detail, envelope["model_profile"], through="intake", private_preflight=True)
    _require(list(nodes) == ["intake"] and files["graph"] == graph.encode("utf-8"), INPUT_CHANGED)
    _checkout(source, native["factory_revision"])
    try:
        product_start, product_expiry, max_queued = _product_window(snapshot, envelope)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, yaml.YAMLError) as exc:
        if isinstance(exc, Refused):
            raise
        raise Refused(AUTHORITY_CHANGED) from exc
    instance, image_revision = _checked_fabro(snapshot, manifest["fabro"], native["denied_provider_url"])
    order = _prepared_files(snapshot, native, workspace, envelope["model_profile"], paths, files, nodes)
    worker_expiry, worker_output, worker_manifest_sha256 = _checked_worker(snapshot, manifest, order, detail)
    cutoff = manifest["expires_epoch_ms"]
    seconds, milliseconds = divmod(cutoff, 1000)
    cutoff_at = datetime.fromtimestamp(seconds, UTC) + timedelta(milliseconds=milliseconds)
    request_expiry = datetime.fromisoformat(envelope["deadline_utc"]) if "deadline_utc" in envelope else cutoff_at
    _require(cutoff <= worker_expiry and cutoff_at <= min(product_expiry, request_expiry), EXPIRED)
    custody = manifest.get("claim_custody")
    claim_custody = _ClaimCustody(tuple(custody["journal_directory_id"]), tuple(custody["journal_id"])) if custody else None
    evidence = PreparedLaunch(envelope["manifest_sha256"], manifest["request"]["order_id"], native["work_order"],
                              workspace, detail, paths["graph"], paths["toml"], paths["hook_binding"], paths["workspace_manifest"],
                              tuple(sorted(native["files"].items())), lock_id, epoch, instance, cutoff,
                              worker_output, worker_manifest_sha256, claim_custody)
    _checkout(source, native["factory_revision"])
    _archive(snapshot, order)
    _require(_environment(snapshot.root, source, native) == environment, INPUT_CHANGED)
    _checked_fabro(snapshot, manifest["fabro"], native["denied_provider_url"], expected_image=image_revision)
    def recheck():
        snapshot.recheck()
        with snapshot.directory(intent.path.parent) as current:
            _require(_identity(os.fstat(current)) == _identity(os.fstat(authority_fd)), AUTHORITY_CHANGED)
            _check_intent(snapshot, intent, current, epoch, lock_id)
        _require(product_start <= datetime.now(UTC) < cutoff_at, EXPIRED)
        return product_start, cutoff_at

    recheck()
    return evidence, recheck, max_queued


@contextmanager
def _prepared_launch_authority(root, source, envelope):
    root, source = Path(root), Path(source)
    _require(root.anchor == "/" and root != Path("/") and ".." not in root.parts and not root.is_relative_to(source),
             BAD_MANIFEST)
    snapshot = _Snapshot(root)
    manifest = _manifest(snapshot, envelope)
    intent = Intent(root / "authority/operations.json")
    lock_id = tuple(manifest["operations"]["lock_id"])
    with ExitStack() as stack:
        try:
            root_fd = stack.enter_context(snapshot.directory(root))
            authority_fd = stack.enter_context(snapshot.directory(intent.path.parent))
            try:
                stack.enter_context(intent.lock(blocking=False, dir_fd=authority_fd, lock_identity=lock_id))
            except OSError as exc:
                raise Refused(AUTHORITY_CHANGED) from exc
            evidence, recheck, max_queued = _verify_locked(snapshot, source, envelope, manifest, intent, authority_fd)
        except (OSError, TypeError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
            if isinstance(exc, Refused):
                raise
            raise Refused(INPUT_CHANGED) from exc
        yield evidence, root_fd, recheck, max_queued


def validate_prepared_launch(root, source, envelope):
    """Verify one sealed intake package before any queue or Fabro operation."""
    with _prepared_launch_authority(root, source, envelope) as (evidence, _, _, _):
        return evidence


@contextmanager
def _prepared_worker_authority(root, source, envelope, worker_grant):
    """Join the signed prepared order to its current enrolled preflight worker."""
    from ..fabro.private_observation import _revalidate
    from ..lrtx.swe3_preflight_cohort import CohortAuthority, inspect_enrolled

    with _prepared_launch_authority(root, source, envelope) as (evidence, root_fd, recheck, max_queued):
        authority = Path(root) / "authority"
        policy_path = authority / "afo.yaml"
        effective = policy.load(policy_path, auth_base=authority, allowed_signers=authority / "allowed-signers", log=False)
        _require(effective.authorization_id == worker_grant, AUTHORITY_CHANGED)
        worker = CohortAuthority(effective, authority, policy_path, worker_grant)
        with inspect_enrolled(evidence.detail, evidence.worker_output, worker,
                              operations_lock_id=evidence.operations_lock_id,
                              expected_manifest_sha256=evidence.worker_manifest_sha256) as (_, verify_worker):
            def verify():
                product_start, product_end = recheck()
                worker_start, worker_end = verify_worker()
                _revalidate(evidence.instance)
                return max(product_start, worker_start), min(product_end, worker_end)

            verify()
            yield evidence, root_fd, verify, max_queued


_PARKED_QUEUE_VERSION = 10
_QUEUE_NAME = "private-prepared.sqlite3"
_QUEUE_PENDING = ".private-prepared.sqlite3.pending"
_QUEUE_ATTR = "user.forge.private_prepared_queue"
_QUEUE_CUSTODY = "PRIVATE_QUEUE_CUSTODY_CHANGED"
_QUEUE_UNAVAILABLE = "PRIVATE_QUEUE_UNAVAILABLE"


def _private_entry(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _private_file(info, links=1, *, code=_QUEUE_CUSTODY):
    _require(info is not None and stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
             and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == links, code)


def _queue_xattr(descriptor):
    try:
        return os.getxattr(descriptor, _QUEUE_ATTR)
    except OSError as exc:
        if exc.errno == errno.ENODATA:
            return None
        raise


def _open_descriptors():
    found = {}
    for value in os.listdir("/proc/self/fd"):
        fd = int(value)
        try:
            found[fd] = _identity(os.fstat(fd))
        except OSError as exc:
            if exc.errno != errno.EBADF:
                raise
    return found


@contextmanager
def _private_connection(path, expected, *, readonly=False):
    mode = "ro" if readonly else "rw"
    previous = _open_descriptors()
    with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=1, isolation_level=None)) as connection:
        _require(any(identity == expected and previous.get(fd) != identity
                     for fd, identity in _open_descriptors().items()), _QUEUE_CUSTODY)
        connection.row_factory = sqlite3.Row
        yield connection


def _cre_effect_schema(connection):
    return [tuple(row) for row in connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE tbl_name='cre_side_effects' ORDER BY type,name"
    )]


@cache
def _cre_reference_schema():
    from ..reliability.store import MIGRATIONS as CRE_MIGRATIONS

    with closing(sqlite3.connect(":memory:")) as connection:
        for _, _, sql in CRE_MIGRATIONS:
            connection.executescript(sql)
        return tuple(version for version, _, _ in CRE_MIGRATIONS), _cre_effect_schema(connection)


@contextmanager
def _claim_journal(root_fd, custody, attempt_id):
    """Check current journal history on the inode authorized by the signed product manifest."""
    from ..reliability.recovery import _PRIVATE_LAUNCH_PREFIX

    name = "incidents.sqlite3"
    _require(custody is not None, JOURNAL_UNVERIFIED)
    with ExitStack() as stack:
        try:
            directory = os.open("supervisor", DIRECTORY_FLAGS, dir_fd=root_fd)
            stack.callback(os.close, directory)
            fd = os.open(name, FILE_FLAGS, dir_fd=directory)
            stack.callback(os.close, fd)

            def verify_names():
                folder = _private_entry(root_fd, "supervisor")
                _require(folder is not None and stat.S_ISDIR(folder.st_mode) and folder.st_uid == os.getuid()
                         and stat.S_IMODE(folder.st_mode) == 0o700
                         and _identity(folder) == _identity(os.fstat(directory)) == custody.journal_directory_id,
                         JOURNAL_UNVERIFIED)
                info = _private_entry(directory, name)
                _private_file(info, code=JOURNAL_UNVERIFIED)
                _private_file(os.fstat(fd), code=JOURNAL_UNVERIFIED)
                header = os.pread(fd, 20, 0)
                _require(_identity(info) == _identity(os.fstat(fd)) == custody.journal_id
                         and header.startswith(b"SQLite format 3\x00") and header[18:20] == b"\x01\x01"
                         and all(_private_entry(directory, name + suffix) is None
                                 for suffix in ("-wal", "-shm", "-journal")), JOURNAL_UNVERIFIED)

            verify_names()
            target = Path(f"/proc/self/fd/{directory}") / name
            connection = stack.enter_context(_private_connection(target, custody.journal_id, readonly=True))
            versions, schema = _cre_reference_schema()
        except (OSError, sqlite3.Error, Refused) as exc:
            raise Refused(JOURNAL_UNVERIFIED) from exc

        def verify():
            try:
                verify_names()
                found = tuple(row[0] for row in connection.execute(
                    "SELECT version FROM cre_schema_version ORDER BY version LIMIT ?", (len(versions) + 1,)
                ))
                _require(found == versions and _cre_effect_schema(connection) == schema, JOURNAL_UNVERIFIED)
                history = connection.execute(
                    "SELECT 1 FROM cre_side_effects WHERE idem_key GLOB ? LIMIT 1",
                    (f"{_PRIVATE_LAUNCH_PREFIX}{attempt_id}:*",),
                ).fetchone()
                verify_names()
            except (OSError, sqlite3.Error) as exc:
                raise Refused(JOURNAL_UNVERIFIED) from exc
            _require(history is None, CLAIM_HELD)

        verify()
        yield verify


@contextmanager
def _prepared_claim_authority(root, source, envelope, worker_grant):
    """Join original Fabro, worker and CRE journal custody under one operations fence."""
    with _prepared_worker_authority(root, source, envelope, worker_grant) as (evidence, root_fd, verify_worker, max_queued):
        with _claim_journal(root_fd, evidence.claim_custody, f"{evidence.order_id}-a1") as verify_journal:
            def verify():
                start, end = verify_worker()
                verify_journal()
                checked_at = datetime.now(UTC)
                _require(start <= checked_at < end, EXPIRED)
                return checked_at, (start, end)

            verify()
            yield evidence, root_fd, verify, max_queued


def _queue_schema(connection):
    return [tuple(row) for row in connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
    )]


@cache
def _prepared_queue_schema(version):
    with closing(sqlite3.connect(":memory:")) as connection:
        Store._migrate(connection, through=version)
        return _queue_schema(connection)


class _ParkedIntake:
    """One verified writer using the AFO schema under the original operations fence."""

    def __init__(self, root, root_fd, directory, evidence, envelope, max_queued, recheck):
        self.root, self.root_fd, self.directory = root, root_fd, directory
        self.evidence, self.envelope, self.max_queued = evidence, envelope, max_queued
        self.recheck = recheck
        self.path = root / "conductor" / _QUEUE_NAME
        self.request_digest = digest(envelope)

    def _anchor(self, fd):
        return {
            "schema": "forge-c/private-prepared-queue/1",
            "scope": PRIVATE_INTAKE_SCOPE,
            "root": list(_identity(os.fstat(self.root_fd))),
            "directory": list(_identity(os.fstat(self.directory))),
            "database": list(_identity(os.fstat(fd))),
            "lock": list(self.evidence.operations_lock_id),
        }

    def _current(self):
        self.recheck()
        info = _private_entry(self.root_fd, "conductor")
        _require(info is not None and (info.st_uid, stat.S_IMODE(info.st_mode)) == (os.getuid(), 0o700)
                 and _identity(info) == _identity(os.fstat(self.directory)), _QUEUE_CUSTODY)

    def _sidecars(self, name, *, allow_journal=False):
        for suffix in ("-wal", "-shm", "-journal"):
            info = _private_entry(self.directory, name + suffix)
            if info is not None:
                _require(allow_journal and suffix == "-journal", _QUEUE_CUSTODY)
                _private_file(info)

    def _authentic(self, name, fd, marker, *, links=1):
        info = os.fstat(fd)
        _private_file(info, links)
        named = _private_entry(self.directory, name)
        expected = _object(marker, LIMIT, _QUEUE_CUSTODY)
        actual = self._anchor(fd)
        header = os.pread(fd, 20, 0)
        _require(all(expected.get(key) == value for key, value in actual.items())
                 and set(expected) == set(actual) | {"order_id", "envelope_sha256"}
                 and canonical(expected) == marker and _queue_xattr(fd) == marker, _QUEUE_CUSTODY)
        _require(named is not None and _identity(named) == _identity(info)
                 and header.startswith(b"SQLite format 3\x00") and header[18:20] == b"\x01\x01", _QUEUE_CUSTODY)
        return expected

    @staticmethod
    def _check_queue(connection, marker):
        _require(_queue_schema(connection) == _prepared_queue_schema(_PARKED_QUEUE_VERSION), _QUEUE_CUSTODY)
        versions = [row[0] for row in connection.execute(
            "SELECT version FROM afo_schema_version ORDER BY version LIMIT ?", (_PARKED_QUEUE_VERSION + 1,)
        )]
        record = connection.execute("SELECT value FROM afo_control WHERE key=?", (PRIVATE_INTAKE_OWNER,)).fetchone()
        _require(versions == list(range(1, _PARKED_QUEUE_VERSION + 1))
                 and record is not None and record["value"].encode() == marker, _QUEUE_CUSTODY)

    def _write_first_image(self):
        self._current()
        self._sidecars(_QUEUE_NAME)
        self._sidecars(_QUEUE_PENDING)
        fd = os.open(_QUEUE_PENDING, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=self.directory)
        with os.fdopen(fd, "wb") as stream, closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
            marker = canonical({**self._anchor(fd), "order_id": self.evidence.order_id,
                                "envelope_sha256": self.request_digest})
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE")
            store = Store(self.path, _prepared_connection=connection)
            store._migrate(connection, through=_PARKED_QUEUE_VERSION)
            connection.execute("INSERT INTO afo_control VALUES (?,?,?,?)",
                               (PRIVATE_INTAKE_OWNER, marker.decode(), utc_now(), store.producer))
            store._submit_in(connection, self.envelope, self.evidence.order_id, self.max_queued, private=True)
            connection.execute("COMMIT")
            stream.write(connection.serialize())
            stream.flush()
            os.setxattr(fd, _QUEUE_ATTR, marker, os.XATTR_CREATE)
            os.fsync(fd)
        os.fsync(self.directory)
        self._current()
        os.setxattr(self.root_fd, _QUEUE_ATTR, marker, os.XATTR_CREATE)
        os.fsync(self.root_fd)
        return marker

    def _publish(self, marker):
        name = _QUEUE_PENDING
        self._sidecars(_QUEUE_NAME)
        self._sidecars(name)
        fd = os.open(name, FILE_FLAGS, dir_fd=self.directory)
        with os.fdopen(fd, "rb"):
            proof = self._authentic(name, fd, marker)
            if proof["order_id"] != self.evidence.order_id or proof["envelope_sha256"] != self.request_digest:
                raise QueueError("CONFLICT", self.evidence.order_id)
            anchor = Path(f"/proc/self/fd/{self.directory}") / name
            with _private_connection(anchor, _identity(os.fstat(fd)), readonly=True) as connection:
                self._check_queue(connection, marker)
                row = connection.execute("SELECT launch_scope, launch_envelope_sha256, manifest_sha256 "
                                         "FROM afo_work_orders WHERE order_id=?", (self.evidence.order_id,)).fetchone()
                _require(row is not None and tuple(row) == (PRIVATE_INTAKE_SCOPE, self.request_digest,
                                                           self.evidence.manifest_sha256), _QUEUE_CUSTODY)
            os.fsync(self.root_fd)
            self._current()
            _require(_queue_xattr(self.root_fd) == marker, _QUEUE_CUSTODY)
            self._authentic(name, fd, marker)
            self._sidecars(_QUEUE_NAME)
            os.link(name, _QUEUE_NAME, src_dir_fd=self.directory, dst_dir_fd=self.directory, follow_symlinks=False)
            os.fsync(self.directory)
            os.unlink(name, dir_fd=self.directory)
            os.fsync(self.directory)
        return self.evidence.order_id, True

    @contextmanager
    def _existing_transaction(self, fd, marker, *, links=1):
        self._check_existing(fd, marker, links)
        anchor = Path(f"/proc/self/fd/{self.directory}") / _QUEUE_NAME
        with _private_connection(anchor, _identity(os.fstat(fd))) as connection:
            self._check_existing(fd, marker, links)
            connection.execute("PRAGMA synchronous=EXTRA")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE")
            self._current()
            self._check_queue(connection, marker)
            yield Store(self.path, _prepared_connection=connection), connection
            self._check_existing(fd, marker, links)
            connection.execute("COMMIT")
        os.fsync(self.directory)

    def _check_existing(self, fd, marker, links):
        self._current()
        self._authentic(_QUEUE_NAME, fd, marker, links=links)
        _require(_queue_xattr(self.root_fd) == marker, _QUEUE_CUSTODY)
        self._sidecars(_QUEUE_NAME, allow_journal=True)

    def _submit_existing(self, marker, pending):
        fd = os.open(_QUEUE_NAME, FILE_FLAGS, dir_fd=self.directory)
        with os.fdopen(fd, "rb"):
            links = 2 if pending is not None else 1
            proof = self._authentic(_QUEUE_NAME, fd, marker, links=links)
            if pending is not None:
                _private_file(pending, 2)
                _require(_identity(pending) == _identity(os.fstat(fd)), _QUEUE_CUSTODY)
            if proof["order_id"] != self.evidence.order_id or proof["envelope_sha256"] != self.request_digest:
                raise QueueError("CONFLICT", self.evidence.order_id)
            with self._existing_transaction(fd, marker, links=links) as (store, connection):
                result = store._submit_in(connection, self.envelope, self.evidence.order_id, self.max_queued, private=True)
            if pending is not None:
                self._current()
                self._authentic(_QUEUE_NAME, fd, marker, links=links)
                current = _private_entry(self.directory, _QUEUE_PENDING)
                _private_file(current, links)
                _require(_identity(current) == _identity(os.fstat(fd)), _QUEUE_CUSTODY)
                os.unlink(_QUEUE_PENDING, dir_fd=self.directory)
                os.fsync(self.directory)
            os.fsync(self.root_fd)
        return result

    def submit(self):
        self._current()
        marker = _queue_xattr(self.root_fd)
        pending = _private_entry(self.directory, _QUEUE_PENDING)
        if _private_entry(self.directory, _QUEUE_NAME) is not None:
            _require(marker is not None, _QUEUE_CUSTODY)
            return self._submit_existing(marker, pending)
        self._sidecars(_QUEUE_NAME)
        if marker is not None:
            _require(pending is not None, _QUEUE_CUSTODY)
        else:
            if pending is not None:
                _private_file(pending)
                self._sidecars(_QUEUE_PENDING)
                os.unlink(_QUEUE_PENDING, dir_fd=self.directory)
            marker = self._write_first_image()
        return self._publish(marker)


def submit_prepared_launch(root, source, envelope):
    """Park an authenticated private intake without creating an attempt or launching Fabro."""
    if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
        raise QueueError(_QUEUE_UNAVAILABLE)
    with _prepared_launch_authority(root, source, envelope) as (evidence, root_fd, recheck, max_queued):
        try:
            try:
                os.mkdir("conductor", 0o700, dir_fd=root_fd)
                os.fsync(root_fd)
            except FileExistsError:
                pass
            fd = os.open("conductor", DIRECTORY_FLAGS, dir_fd=root_fd)
            try:
                return _ParkedIntake(Path(root), root_fd, fd, evidence, envelope, max_queued, recheck).submit()
            finally:
                os.close(fd)
        except sqlite3.Error as exc:
            code = getattr(exc, "sqlite_errorcode", 0) & 255
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise QueueError("PRIVATE_QUEUE_BUSY") from exc
            raise QueueError(_QUEUE_UNAVAILABLE) from exc
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT, errno.EEXIST):
                raise QueueError(_QUEUE_CUSTODY) from exc
            raise QueueError(_QUEUE_UNAVAILABLE) from exc
