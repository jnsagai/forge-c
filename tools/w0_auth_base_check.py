#!/usr/bin/env python3
"""W0 P0 (ADR-DA-028 decision 4): read-only pre-deploy check of the authorization bases of Forge-C units.

W0 rev 3.1 (review item 3). The unit set is every `forge*` unit the user manager knows: loaded units
(`list-units --all`) and unit files (`list-unit-files`), so unloaded and template units are included (the W0 text
names `forge-c*`, which misses the production line units such as `forge-line-conductor-local`). For each unit the
tool reads `systemctl --user cat` (fragment and drop-ins) and, for loaded units, the resolved `Environment`.

Bases collected per unit:
- `FORGE_AFO_AUTH_DIR` (or its default under the unit's repo root);
- every absolute path a unit names: path-valued `FORGE_*` keys in `Environment=`/`EnvironmentFile=`, path words of
  `Exec*=` lines and `WorkingDirectory=` (this covers the private roots and soak intake files a unit passes);
- the explicit Line `auth_base` values in the unit's Line queue, read `mode=ro` from a private temp copy of the
  database and its `-wal` (so rows not yet checkpointed are seen; the production files are never opened by SQLite);
- `auth_base`/`line_origin` values inside JSON files the unit names (soak intake descriptors and campaign origins).
Only path values are kept: other environment values, which may hold credentials, are never copied into the report.

For each base the report gives `waiver_base_allowed` of the W0 `authz` in this checkout and, separately,
`would_be_allowed_once_created`: the path does not exist yet but lies lexically below a waiver root. Each waiver root
is reported with its existence, owner and mode, and whether `authz.waiver_root_private` accepts it; a warning (not a
failure) is raised when a root's parent is group/other-writable without the sticky bit (the rename/replace race of
ADR-DA-028 decision 4).

FAIL if: a waiver root is missing or not private; a base of a unit that is not named as a qualification unit is
allowed, or would be once created; such a unit's text names a waiver root; or a sealed native receipt mixes
approvers. Nothing is written except the JSON report (`--out`) and the private temp copies, removed after reading.
Usage: python3 tools/w0_auth_base_check.py [--out FILE] [--qualification-unit NAME]... [--redact-home]
"""
from __future__ import annotations

import argparse
import json
import os
import pwd
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "factory/python"))

from forge_factory.afo import authz  # noqa: E402

KEYS = ("FORGE_AFO_AUTH_DIR", "FORGE_AFO_ALLOWED_SIGNERS", "FORGE_AFO_POLICY", "FORGE_LINE_POLICY", "FORGE_DATA_ROOT",
        "FORGE_STATE_DIR", "FORGE_REPO_ROOT")
ORIGIN_KEYS = ("auth_base", "allowed_signers", "policy_path", "campaign_path")
GPU_LOCK = "/mnt/data/forge-c/line/gpu.lock"
MAX_FILE = 1 << 20
MAX_ROWS = 200_000
PATH_WORD = re.compile(r"(?<![\w.])(/(?:[\w.@%+,:=-]+/?)+)")


def _systemctl(*args: str) -> str:
    r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    return r.stdout


def units(pattern: str = "forge*") -> dict[str, dict]:
    """Every unit matching `pattern`: loaded units and unit files, with their load and file state."""
    found: dict[str, dict] = {}
    for line in _systemctl("list-units", pattern, "--all", "--plain", "--no-legend").splitlines():
        words = line.split()
        if words:
            found.setdefault(words[0], {})["load"] = words[1] if len(words) > 1 else ""
    for line in _systemctl("list-unit-files", pattern, "--plain", "--no-legend").splitlines():
        words = line.split()
        if words:
            found.setdefault(words[0], {})["file_state"] = words[1] if len(words) > 1 else ""
    return dict(sorted(found.items()))


def _assignments(text: str, *, any_forge_path: bool = False) -> dict[str, str]:
    """KEY=VALUE pairs of Environment= values or an EnvironmentFile: the W0 keys, and with `any_forge_path` every
    `FORGE_*` key whose value is an absolute path. Other values are never kept."""
    found = {}
    for line in text.splitlines():
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        for word in words:
            key, sep, value = word.partition("=")
            key = key.removeprefix("export ")
            if sep and (key in KEYS or (any_forge_path and key.startswith("FORGE_") and value.startswith("/"))):
                found[key] = value
    return found


def _read_small(path: str) -> str | None:
    try:
        p = Path(path)
        info = os.stat(p)
        if stat.S_ISREG(info.st_mode) and info.st_size <= MAX_FILE:
            return p.read_text(errors="replace")
    except (OSError, ValueError):
        return None
    return None


def unit_text(unit: str) -> dict:
    """The unit's own text (fragment and drop-ins), its environment (path values only) and the paths it names."""
    text = _systemctl("cat", unit)
    env, env_files, exec_paths, workdirs = {}, [], [], []
    for raw in text.splitlines():
        key, sep, value = raw.strip().partition("=")
        if not sep:
            continue
        if key == "Environment":
            env.update(_assignments(value, any_forge_path=True))
        elif key == "EnvironmentFile":
            path = value.strip().lstrip("-")
            env_files.append(path)
            content = _read_small(path)
            if content is not None:
                env.update(_assignments(content, any_forge_path=True))
        elif key.startswith("Exec"):
            exec_paths += [m.rstrip("/") or "/" for m in PATH_WORD.findall(value)]
        elif key == "WorkingDirectory":
            workdirs.append(value.strip().lstrip("-"))
    shown = {}
    for line in _systemctl("show", unit, "-p", "Environment", "-p", "WorkingDirectory", "-p", "LoadState").splitlines():
        key, _, value = line.partition("=")
        shown[key] = value
    if shown.get("LoadState") == "loaded":
        env.update(_assignments(shown.get("Environment", "").replace(" ", "\n"), any_forge_path=True))
        if shown.get("WorkingDirectory"):
            workdirs.append(shown["WorkingDirectory"])
    return {"text": text, "environment": env, "environment_files": env_files, "exec_paths": sorted(set(exec_paths)),
            "working_directories": sorted(set(workdirs)), "names_gpu_lock": GPU_LOCK in text,
            "names_cloud_line": any(s in text for s in ("codex-claude", "cloud-bridge", "llm_gateway --cloud"))}


def _walk(value, out: set[str], keys=ORIGIN_KEYS) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k in keys and isinstance(v, str):
                out.add(v)
            else:
                _walk(v, out, keys)
    elif isinstance(value, list):
        for v in value:
            _walk(v, out, keys)


QUEUES: dict[str, dict] = {}


def line_bases(state_dir: Path) -> list[str]:
    """Explicit Line `auth_base` values in a Line queue. The database and its `-wal` are copied byte for byte into a
    private temp dir and the copy is opened `mode=ro`, so un-checkpointed rows are read and SQLite never opens the
    production files (no lock, no `-shm`). The sizes are recorded in QUEUES."""
    db = state_dir / "supervisor/line-queue.sqlite3"
    if not db.is_file():
        return []
    wal = db.with_name(db.name + "-wal")
    QUEUES[str(db)] = {"db_bytes": db.stat().st_size, "wal_bytes": wal.stat().st_size if wal.is_file() else 0}
    with tempfile.TemporaryDirectory(prefix="w0-p0-queue-") as tmp:
        copy = Path(tmp) / db.name
        shutil.copyfile(db, copy)
        if wal.is_file():
            shutil.copyfile(wal, Path(tmp) / wal.name)
        return _queue_bases(copy)


def _queue_bases(db: Path) -> list[str]:
    out: set[str] = set()
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            for table in tables:
                quoted = '"' + table.replace('"', '""') + '"'  # a table name read from sqlite_master, read-only
                for row in conn.execute(f"SELECT * FROM {quoted} LIMIT {MAX_ROWS}"):  # noqa: S608
                    for cell in row:
                        if isinstance(cell, str) and '"auth_base"' in cell:
                            try:
                                _walk(json.loads(cell), out, ("auth_base",))
                            except ValueError:
                                continue
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return [f"<unreadable:{type(exc).__name__}>"]
    return sorted(out)


def json_origin_bases(path: str) -> list[str]:
    """`auth_base`/`line_origin` paths inside a JSON file a unit names (soak intake descriptors, campaign origins)."""
    if not path.endswith(".json"):
        return []
    content = _read_small(path)
    if content is None:
        return []
    out: set[str] = set()
    try:
        _walk(json.loads(content), out)
    except ValueError:
        return []
    return sorted(p for p in out if p.startswith("/"))


def root_state(root: Path) -> dict:
    row = {"root": str(root), "exists": False, "owner": None, "mode": None, "private": False}
    try:
        info = os.lstat(root)
    except OSError:
        return row
    try:
        owner = pwd.getpwuid(info.st_uid).pw_name
    except KeyError:
        owner = str(info.st_uid)
    row.update(exists=True, owner=owner, owner_is_self=info.st_uid == os.getuid(), mode=oct(stat.S_IMODE(info.st_mode)),
               setgid=bool(info.st_mode & stat.S_ISGID), is_dir=stat.S_ISDIR(info.st_mode),
               private=authz.waiver_root_private(root) is not None)
    try:
        parent = os.stat(root.parent)
        row.update(parent_sticky=bool(parent.st_mode & stat.S_ISVTX),
                   parent_shared_writable=bool(parent.st_mode & 0o022))
    except OSError:
        pass
    return row


def under_root_lexically(path: str) -> bool:
    """The path, normalized without touching the filesystem, lies below a waiver root (by text)."""
    if not path.startswith("/"):
        return False
    norm = Path(os.path.normpath(path))
    return any(norm == Path(r) or norm.is_relative_to(Path(r)) for r in authz.WAIVER_ROOTS)


def judge(path: str) -> dict:
    exists = os.path.lexists(path)
    allowed = authz.waiver_base_allowed(path)
    return {"path": path, "exists": exists, "realpath": os.path.realpath(path), "waiver_base_allowed": allowed,
            "would_be_allowed_once_created": (not exists) and under_root_lexically(path)}


def _redact(value, home: str | None):
    if home is None:
        return value
    if isinstance(value, str):
        return value.replace(home, "~")
    if isinstance(value, list):
        return [_redact(v, home) for v in value]
    if isinstance(value, dict):
        return {k: _redact(v, home) for k, v in value.items()}
    return value


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    ap.add_argument("--qualification-unit", action="append", default=[])
    ap.add_argument("--pattern", default="forge*")
    ap.add_argument("--redact-home", action="store_true", help="replace the user's home path with ~ in the report")
    a = ap.parse_args(argv)
    report = {"schema": "forge-c/w0-auth-base-check/2", "authz": str(Path(authz.__file__).resolve()),
              "waiver_roots": [root_state(Path(r)) for r in authz.WAIVER_ROOTS], "units": [], "receipts": [],
              "failures": [], "warnings": []}
    for root in report["waiver_roots"]:
        if root.get("parent_shared_writable") and not root.get("parent_sticky"):
            report["warnings"].append({"waiver_root": root["root"], "warning": "PARENT_NOT_STICKY",
                                       "detail": "another account can rename or swap this root (ADR-DA-028 dec. 4)"})
        if not root["exists"]:
            report["failures"].append({"waiver_root": root["root"], "reason": "MISSING"})
        elif not root["private"]:
            report["failures"].append({"waiver_root": root["root"], "reason": "NOT_PRIVATE", "owner": root["owner"],
                                       "mode": root["mode"]})
    data_roots: set[str] = set()
    found = units(a.pattern)
    for unit, states in found.items():
        info = unit_text(unit)
        env = info["environment"]
        qualification = unit in a.qualification_unit
        repo = Path(env.get("FORGE_REPO_ROOT") or (info["working_directories"] or ["."])[0])
        rows = [{"source": "FORGE_AFO_AUTH_DIR",
                 **judge(env.get("FORGE_AFO_AUTH_DIR") or str(repo / "config/factory/afo-authorizations"))}]
        named = {("env:" + key): value for key, value in env.items() if value.startswith("/")}
        named.update({f"exec:{n}": p for n, p in enumerate(info["exec_paths"])})
        named.update({f"workdir:{n}": p for n, p in enumerate(info["working_directories"]) if p.startswith("/")})
        for source, path in sorted(named.items()):
            rows.append({"source": source, **judge(path)})
            for origin in json_origin_bases(path):
                rows.append({"source": f"json_origin:{source}", **judge(origin)})
        state = Path(env.get("FORGE_STATE_DIR") or Path(env.get("FORGE_DATA_ROOT") or "/mnt/data/forge-c") / "state")
        rows += [{"source": "line_origin", **judge(p)} for p in line_bases(state)]
        mentions = sorted(str(r) for r in authz.WAIVER_ROOTS if str(r) in info["text"])
        production = info["names_gpu_lock"] or info["names_cloud_line"]
        if not qualification:
            for row in rows:
                if row["waiver_base_allowed"] or row["would_be_allowed_once_created"]:
                    report["failures"].append({"unit": unit, "production": production, **row})
            if mentions:
                report["failures"].append({"unit": unit, "names_waiver_root": mentions})
        if env.get("FORGE_DATA_ROOT"):
            data_roots.add(env["FORGE_DATA_ROOT"])
        report["units"].append({"unit": unit, **states, "qualification_unit": qualification, "production": production,
                                "path_keys": sorted(env), "names_waiver_root": mentions, "bases": rows,
                                "environment_files": info["environment_files"]})
    for root in sorted(data_roots):
        for row in sealed_receipts(Path(root)):
            report["receipts"].append(row)
            if row["mixed"]:
                report["failures"].append({"receipt": row["receipt"], "mixed_approvers": row["approvers"]})
    report["line_queues"] = dict(sorted(QUEUES.items()))
    report["counts"] = {"units": len(found), "loaded": sum("load" in s for s in found.values()),
                        "unit_files": sum("file_state" in s for s in found.values()),
                        "bases": sum(len(u["bases"]) for u in report["units"]),
                        "allowed": sum(b["waiver_base_allowed"] for u in report["units"] for b in u["bases"]),
                        "would_be_allowed_once_created": sum(b["would_be_allowed_once_created"]
                                                             for u in report["units"] for b in u["bases"])}
    report["result"] = "PASS" if not report["failures"] else "FAIL"
    if a.redact_home:
        report = _redact(report, os.path.expanduser("~"))
    text = json.dumps(report, indent=2, sort_keys=True)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n")
    print(json.dumps({"result": report["result"], **report["counts"], "failures": len(report["failures"]),
                      "warnings": len(report["warnings"]),
                      "receipts": len(report["receipts"])}, sort_keys=True))
    return 0 if report["result"] == "PASS" else 1


def sealed_receipts(data_root: Path) -> list[dict]:
    rows = []
    base = data_root / "state/afo/qualification-manifests"
    if not base.is_dir():
        return rows
    for receipt in sorted(base.glob("**/authority.json")):
        approvers = set()
        try:
            for record in receipt.parent.glob("**/*.json"):
                if record.name == "authority.json" or record.stat().st_size > MAX_FILE:
                    continue
                doc = json.loads(record.read_text())
                if isinstance(doc, dict) and "approver" in doc and "authorization_id" in doc:
                    approvers.add(doc["approver"])
        except (OSError, ValueError):
            approvers.add("<unreadable>")
        rows.append({"receipt": str(receipt), "approvers": sorted(approvers), "mixed": len(approvers) > 1})
    return rows


if __name__ == "__main__":
    sys.exit(main())
