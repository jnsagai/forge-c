#!/usr/bin/env python3
"""W0 P0 (ADR-DA-028 decision 4): read-only pre-deploy check of the authorization bases of Forge-C units.

Lists the Forge-C systemd user units (`forge-*`: the W0 text names `forge-c*`, which misses the production line
units such as `forge-line-conductor-local` and `forge-tim-swe3-qualified-worker-*`). Collects the FORGE_* paths that
name authorization bases (only those keys: other environment values, which may hold credentials, are never read into
the output), the explicit Line `auth_base` values in each unit's Line queue, and every sealed native authority receipt
under each data root. For every base it prints `waiver_base_allowed` of the W0 `authz` in this checkout. Nothing is
written except the JSON report.

Pass: no base of a production unit is allowlisted (unless the unit is named as an EXP-001/qualification unit), and no
sealed receipt mixes approvers. Usage: python3 tools/w0_auth_base_check.py [--out FILE] [--qualification-unit NAME]...
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "factory/python"))

from forge_factory.afo import authz  # noqa: E402

KEYS = ("FORGE_AFO_AUTH_DIR", "FORGE_AFO_ALLOWED_SIGNERS", "FORGE_AFO_POLICY", "FORGE_LINE_POLICY", "FORGE_DATA_ROOT",
        "FORGE_STATE_DIR", "FORGE_REPO_ROOT")
GPU_LOCK = "/mnt/data/forge-c/line/gpu.lock"
MAX_FILE = 1 << 20
MAX_ROWS = 200_000


def _systemctl(*args: str) -> str:
    r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    return r.stdout


def units(pattern: str = "forge-*") -> list[str]:
    out = _systemctl("list-units", pattern, "--all", "--plain", "--no-legend")
    return sorted({line.split()[0] for line in out.splitlines() if line.strip()})


def _assignments(text: str) -> dict[str, str]:
    """KEY=VALUE pairs of a systemd Environment= value or an EnvironmentFile; only the W0 keys are kept."""
    import shlex

    found = {}
    for line in text.splitlines():
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        for word in words:
            key, sep, value = word.partition("=")
            if sep and key.removeprefix("export ") in KEYS:
                found[key.removeprefix("export ")] = value
    return found


def unit_environment(unit: str) -> dict:
    props = {}
    for line in _systemctl("show", unit, "-p", "Environment", "-p", "EnvironmentFiles", "-p", "DropInPaths",
                           "-p", "WorkingDirectory", "-p", "FragmentPath").splitlines():
        key, _, value = line.partition("=")
        props[key] = value
    env = _assignments(props.get("Environment", "").replace(" ", "\n"))
    files = []
    for item in props.get("EnvironmentFiles", "").split(" ; ") if props.get("EnvironmentFiles") else []:
        path = item.split(" (ignore_errors")[0].strip().lstrip("-")
        files.append(path)
        try:
            p = Path(path)
            if p.is_file() and p.stat().st_size <= MAX_FILE:
                env.update(_assignments(p.read_text(errors="replace")))
        except OSError:
            continue
    text = ""
    for path in [props.get("FragmentPath", ""), *props.get("DropInPaths", "").split()]:
        try:
            if path and Path(path).is_file() and Path(path).stat().st_size <= MAX_FILE:
                text += Path(path).read_text(errors="replace") + "\n"
        except OSError:
            continue
    return {"environment": env, "environment_files": files, "drop_ins": props.get("DropInPaths", "").split(),
            "working_directory": props.get("WorkingDirectory", ""), "names_gpu_lock": GPU_LOCK in text,
            "names_cloud_line": any(s in text for s in ("codex-claude", "cloud-bridge", "llm_gateway --cloud"))}


def _walk_auth_bases(value, out: set[str]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "auth_base" and isinstance(v, str):
                out.add(v)
            else:
                _walk_auth_bases(v, out)
    elif isinstance(value, list):
        for v in value:
            _walk_auth_bases(v, out)


def line_bases(state_dir: Path) -> list[str]:
    db = state_dir / "supervisor/line-queue.sqlite3"
    if not db.is_file():
        return []
    out: set[str] = set()
    try:
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            for table in tables:
                quoted = '"' + table.replace('"', '""') + '"'  # a table name read from sqlite_master, read-only
                for row in conn.execute(f"SELECT * FROM {quoted} LIMIT {MAX_ROWS}"):  # noqa: S608
                    for cell in row:
                        if isinstance(cell, str) and '"auth_base"' in cell:
                            try:
                                _walk_auth_bases(json.loads(cell), out)
                            except ValueError:
                                continue
    except sqlite3.Error as exc:
        return [f"<unreadable:{type(exc).__name__}>"]
    return sorted(out)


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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    ap.add_argument("--qualification-unit", action="append", default=[])
    ap.add_argument("--pattern", default="forge-*")
    a = ap.parse_args(argv)
    report = {"schema": "forge-c/w0-auth-base-check/1", "authz": str(Path(authz.__file__).resolve()),
              "waiver_roots": [str(r) for r in authz.WAIVER_ROOTS], "units": [], "receipts": [], "failures": []}
    data_roots: set[str] = set()
    for unit in units(a.pattern):
        info = unit_environment(unit)
        env = info["environment"]
        repo = Path(env.get("FORGE_REPO_ROOT") or info["working_directory"] or ".")
        bases = {"FORGE_AFO_AUTH_DIR": env.get("FORGE_AFO_AUTH_DIR") or str(repo / "config/factory/afo-authorizations")}
        state = Path(env.get("FORGE_STATE_DIR") or Path(env.get("FORGE_DATA_ROOT") or "/mnt/data/forge-c") / "state")
        rows = [{"source": "FORGE_AFO_AUTH_DIR", "path": bases["FORGE_AFO_AUTH_DIR"]}]
        rows += [{"source": "line_origin", "path": p} for p in line_bases(state)]
        production = info["names_gpu_lock"] or info["names_cloud_line"]
        for row in rows:
            row["realpath"] = os.path.realpath(row["path"])
            row["waiver_base_allowed"] = authz.waiver_base_allowed(row["path"])
            if row["waiver_base_allowed"] and unit not in a.qualification_unit:
                report["failures"].append({"unit": unit, **row, "production": production})
        if env.get("FORGE_DATA_ROOT"):
            data_roots.add(env["FORGE_DATA_ROOT"])
        report["units"].append({"unit": unit, "keys": env, "production": production, "bases": rows,
                                "environment_files": info["environment_files"], "drop_ins": info["drop_ins"]})
    for root in sorted(data_roots):
        for row in sealed_receipts(Path(root)):
            report["receipts"].append(row)
            if row["mixed"]:
                report["failures"].append({"receipt": row["receipt"], "mixed_approvers": row["approvers"]})
    report["result"] = "PASS" if not report["failures"] else "FAIL"
    text = json.dumps(report, indent=2, sort_keys=True)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n")
    print(json.dumps({"result": report["result"], "units": len(report["units"]), "failures": len(report["failures"]),
                      "receipts": len(report["receipts"])}))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
