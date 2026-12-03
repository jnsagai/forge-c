"""AFO-T009 (AFO-FR-009, AT-001/004/005/007) - render, verify, install, status and stop the AFO user units.

  python -m forge_factory.afo.services render  [--out DIR]     # dry run: rendered units to DIR (default: stdout)
  python -m forge_factory.afo.services render-line --intent PATH --launch-dir PATH --watchdog-code ZIP \\
      --watchdog-dependencies DIR --watchdog-python PYTHON [--mode OBSERVE] [--out DIR] # local LINE only, no install
  python -m forge_factory.afo.services verify                  # systemd-analyze --user verify on the rendered units
  python -m forge_factory.afo.services install [--enable U..]  # OPERATOR action: write ~/.config/systemd/user units
  python -m forge_factory.afo.services status | stop U..

Install writes the units and reloads systemd; it enables/starts only the units named with --enable (never all by
default) and never touches services of other projects. Stop uses systemctl on the named Forge-C units, never a
process-name pattern (other projects run their own Fabro/Ollama on this host). `scripts/forge_services.sh` keeps
working unchanged; once units are installed it can be replaced by `systemctl --user ... forge-*.service`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..common import REPO_ROOT, data_root, state_dir

TEMPLATES = REPO_ROOT / "deploy/systemd/afo"
UNIT_DIR = Path.home() / ".config/systemd/user"
UNITS = (
    "forge-ollama.service",
    "forge-llm-gateway.service",
    "forge-llm-gateway-cloud.service",
    "forge-fabro.service",
    "forge-fabro-cloud.service",
    "forge-dashboard.service",
    "forge-conductor.service",
    "forge-afo-watchdog.service",
    "forge-afo-watchdog.timer",
)


def llvm_bin() -> str | None:
    """The LLVM toolchain scripts/forge-env.sh puts first on PATH (MC/DC coverage needs clang >= 18; the host clang
    is 12). Feature 015: AFO runs inherit the conductor's PATH, which lacked it, so their SWE.4 coverage was BLOCKED."""
    b = os.environ.get("FORGE_LLVM_BIN") or str(data_root() / "toolchains/LLVM-19.1.7-Linux-X64/bin")
    return b if os.access(Path(b) / "clang", os.X_OK) else None


def values() -> dict[str, str]:
    venv = os.environ.get("FORGE_VENV") or str(data_root() / "venv")
    fabro = os.environ.get("FORGE_FABRO_BIN") or str(Path.home() / ".fabro/bin/fabro")
    llvm = llvm_bin()
    return {
        "@REPO@": str(REPO_ROOT),
        "@DATA@": str(data_root()),
        "@VENV@": venv,
        "@FABRO@": fabro,
        "@STATE@": str(state_dir()),
        "@PATH@": f"{venv}/bin:" + (f"{llvm}:" if llvm else "") + "/usr/local/bin:/usr/bin:/bin",
        "@CLOUD_CAP@": os.environ.get("FORGE_CLOUD_COST_CAP_USD", "2.00"),
    }


def render() -> dict[str, str]:
    vals, out = values(), {}
    for u in UNITS:
        t = (TEMPLATES / f"{u}.in").read_text()
        for k, v in vals.items():
            t = t.replace(k, v)
        if "@" in "".join(x for x in t.splitlines() if not x.startswith("#")).replace("@.", ""):
            leftover = sorted({w for w in t.split() if w.startswith("@") and w.endswith("@")})
            if leftover:
                raise ValueError(f"UNRENDERED_PLACEHOLDER:{u}:{leftover}")
        out[u] = t
    intent = os.environ.get("FORGE_OPERATIONS_INTENT")
    if intent:
        # Explicit deployment render only; running this renderer does not install/enable any unit.
        profile = os.environ.get("FORGE_CONDUCTOR_FABRO_UNIT", "forge-fabro.service")
        if profile not in ("forge-fabro.service", "forge-fabro-cloud.service", "external-local-profile"):
            raise ValueError("INVALID_CONDUCTOR_DEPENDENCY_UNIT")
        for unit in ("forge-conductor.service", "forge-afo-watchdog.service"):
            text = out[unit]
            text = text.replace(
                "After=forge-fabro-cloud.service ", "After=" + (profile + " " if profile != "external-local-profile" else "")
            )
            text = text.replace("Restart=on-failure", "Restart=always")
            text = text.replace("[Service]", "[Service]\nEnvironment=FORGE_OPERATIONS_INTENT=" + intent)
            if os.environ.get("FORGE_DURABLE_AUTONOMY") == "1":
                text = text.replace("[Service]", "[Service]\nEnvironment=FORGE_DURABLE_AUTONOMY=1")
            if unit == "forge-conductor.service":
                text = text.replace(
                    "ExecStartPre=",
                    "ExecCondition=" + vals["@VENV@"] + "/bin/python -m forge_factory.afo.operations boot-check\nExecStartPre=",
                    1,
                )
                text = text.replace(
                    "UMask=0077",
                    "UMask=0077\nRestartPreventExitStatus=77\nCPUWeight=1000\nIOWeight=1000\nMemoryLow=256M\nTasksMax=128",
                )
            selected = os.environ.get("FORGE_OPERATIONS_PROFILE")
            if selected:
                from ..lrtx.profile import load

                load(selected)  # pinned existing profile; renderer performs no service/model action
                text = text.replace(
                    "[Service]",
                    "[Service]\nEnvironment=FORGE_OPERATIONS_PROFILE="
                    + selected
                    + "\nEnvironment=FORGE_LRTX_ROOT="
                    + str(Path(os.environ.get("FORGE_LRTX_ROOT") or load(selected)["deployment"]["default_root"])),
                )
                text = text.replace(
                    "Environment=FORGE_STATE_DIR=" + vals["@STATE@"],
                    "Environment=FORGE_STATE_DIR="
                    + str(Path(os.environ.get("FORGE_LRTX_ROOT") or load(selected)["deployment"]["default_root"]) / "state"),
                )
                if unit == "forge-conductor.service":
                    command = vals["@VENV@"] + "/bin/python -m forge_factory.afo.conductor --interval 15"
                    wrapped = (
                        vals["@VENV@"] + "/bin/python -m forge_factory.lrtx.stack exec --profile " + selected + " -- " + command
                    )
                    text = text.replace("ExecStart=" + command, "ExecStart=" + wrapped)
            out[unit] = text
        conductor = os.environ.get("FORGE_CONDUCTOR_UNIT", "forge-conductor.service")
        if conductor not in ("forge-conductor.service", "forge-conductor-local-omniverse2.service"):
            raise ValueError("UNAPPROVED_CONDUCTOR_UNIT")
        if conductor != "forge-conductor.service":
            out[conductor] = out.pop("forge-conductor.service")
        for unit in (conductor, "forge-afo-watchdog.service"):
            out[unit] = out[unit].replace("[Service]", "[Service]\nEnvironment=FORGE_CONDUCTOR_UNIT=" + conductor)
    return out


def render_line(*, intent: Path, launch_dir: Path, watchdog_code: Path, watchdog_dependencies: Path,
                watchdog_python: Path, mode: str = "OBSERVE", fabro_url: str = "http://127.0.0.1:32397",
                fabro_storage: Path | None = None, progress_profile: str = "",
                progress_policy: Path | None = None, owner_deployer: Path | None = None) -> dict[str, str]:
    """Render the existing local LINE templates only. No install, authority or Intent initialization.

    Explicit host paths keep watchdog code/dependencies and durable Intent outside the application volume.
    This deliberately supports simple absolute deployment paths, not systemd quoting/specifier expansion.
    The generic renderer and manually rendered legacy templates retain their existing behavior.
    """
    def path(value, name):
        value = str(value)
        if not re.fullmatch(r"/[A-Za-z0-9_./+\-]+", value) or ".." in Path(value).parts:
            raise ValueError("LINE_DEPLOYMENT_PATH_INVALID:" + name)
        return value

    if mode not in ("OBSERVE", "ACT"):
        raise ValueError("LINE_DEPLOYMENT_MODE_INVALID")
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+:[0-9]{1,5}", fabro_url):
        raise ValueError("LINE_DEPLOYMENT_FABRO_URL_INVALID")
    if not re.fullmatch(r"[A-Za-z0-9_.\-]*", progress_profile):
        raise ValueError("LINE_DEPLOYMENT_PROGRESS_PROFILE_INVALID")
    vals = values()
    for key in ("@REPO@", "@DATA@", "@VENV@"):
        path(vals[key], key)
    for entry in vals["@PATH@"].split(":"):
        path(entry, "PATH")
    if not 0 < int(fabro_url.rsplit(":", 1)[1]) <= 65535:
        raise ValueError("LINE_DEPLOYMENT_FABRO_URL_INVALID")
    extra = {"@INTENT@": path(intent, "intent"), "@LAUNCH_DIR@": path(launch_dir, "launch_dir"),
             "@WATCHDOG_CODE@": path(watchdog_code, "watchdog_code"),
             "@WATCHDOG_DEPENDENCIES@": path(watchdog_dependencies, "watchdog_dependencies"),
             "@WATCHDOG_PYTHON@": path(watchdog_python, "watchdog_python"),
             "@FABRO_STORAGE@": path(fabro_storage or Path(launch_dir) / "lrtx/fabro/storage", "fabro_storage"),
             "@STACK_ROOT@": path(Path(launch_dir) / "lrtx", "stack_root"),
             "@PROFILE@": progress_profile,
             "@CRE_POLICY@": path(progress_policy, "progress_policy") if progress_policy else "",
             "@STATE@": path(Path(launch_dir) / "lrtx/state", "state"),
             "@MODE@": mode, "@LINE@": "local", "@FABRO_URL@": fabro_url}
    for key in ("@INTENT@", "@WATCHDOG_CODE@", "@WATCHDOG_DEPENDENCIES@", "@WATCHDOG_PYTHON@"):
        if Path(extra[key]).resolve().is_relative_to(Path(vals["@DATA@"]).resolve()):
            raise ValueError("LINE_HOST_PATH_ON_APPLICATION_VOLUME:" + key)
    vals.update(extra)
    out = {}
    templates = (
        ("forge-line-conductor-local.service", "forge-line-conductor.service.in"),
        ("forge-line-watchdog-local.service", "forge-line-watchdog-local.service.in"),
        ("forge-line-watchdog-local.timer", "forge-line-watchdog-local.timer.in"),
        ("forge-line-progress-supervisor-local.service", "forge-line-progress-supervisor-local.service.in"),
    )
    if owner_deployer:
        vals["@OWNER_DEPLOYER@"] = path(owner_deployer, "owner_deployer")
        name = "forge-line-provider-restore-local.service"
        templates += ((name, name + ".in"),)
    for unit, template in templates:
        text = (TEMPLATES / template).read_text()
        for key, value in vals.items():
            text = text.replace(key, value)
        text = text.replace("[Service]", "[Service]\nEnvironment=FORGE_OPERATIONS_INTENT=" + extra["@INTENT@"]
                            + "\nEnvironment=FORGE_CONDUCTOR_UNIT=forge-line-conductor-local.service")
        if unit == "forge-line-conductor-local.service":
            text = text.replace("ExecStart=", "ExecStartPre=" + vals["@VENV@"]
                                + "/bin/python -m forge_factory.afo.host preflight\nExecStart=", 1)
            text = text.replace("UMask=0077", "UMask=0077\nRestartPreventExitStatus=77\nCPUWeight=1000"
                                + "\nIOWeight=1000\nMemoryLow=256M\nTasksMax=128")
            # Keep the installed LLVM path selected by the normal renderer/environment.
            text = text.replace("Environment=PATH=" + vals["@VENV@"] + "/bin:/usr/bin:/bin",
                                "Environment=PATH=" + vals["@PATH@"])
        if unit == "forge-line-watchdog-local.service" and owner_deployer:
            text = text.replace("[Service]", "[Service]\nEnvironment=FORGE_LINE_PROGRESS_OWNER_RESTORE=1")
        if any("@" in line for line in text.splitlines() if not line.startswith("#")):
            raise ValueError("UNRENDERED_LINE_PLACEHOLDER:" + unit)
        out[unit] = text
    return out


def verify(units: dict[str, str] | None = None) -> dict:
    units = units or render()
    with tempfile.TemporaryDirectory() as td:
        for u, t in units.items():
            (Path(td) / u).write_text(t)
        r = subprocess.run(
            ["systemd-analyze", "--user", "verify", *[str(Path(td) / u) for u in units]],
            capture_output=True,
            text=True,
            timeout=60,
        )
    msgs = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()]
    # missing ExecStart binaries on a host that does not run that service are reported, not hidden
    return {"ok": r.returncode == 0, "messages": msgs[:40]}


def install(enable: list[str]) -> dict:
    units = render()
    v = verify(units)
    if not v["ok"]:
        return {"installed": [], "verify": v}
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    for u, t in units.items():
        (UNIT_DIR / u).write_text(t)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    for u in enable:
        if u not in units:
            raise SystemExit(f"NOT_AN_AFO_UNIT:{u}")
        subprocess.run(["systemctl", "--user", "enable", "--now", u], check=True)
    return {"installed": list(units), "enabled": enable, "verify": v}


def status() -> dict:
    out = {}
    for u in render():
        r = subprocess.run(
            ["systemctl", "--user", "show", u, "--property=LoadState,ActiveState,SubState,NRestarts,UnitFileState"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        out[u] = dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge_factory.afo.services")
    ap.add_argument("cmd", choices=["render", "render-line", "verify", "install", "status", "stop"])
    ap.add_argument("units", nargs="*")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--enable", nargs="*", default=[])
    ap.add_argument("--intent", type=Path)
    ap.add_argument("--launch-dir", type=Path)
    ap.add_argument("--watchdog-code", type=Path)
    ap.add_argument("--watchdog-dependencies", type=Path)
    ap.add_argument("--watchdog-python", type=Path)
    ap.add_argument("--mode", choices=["OBSERVE", "ACT"], default="OBSERVE")
    ap.add_argument("--fabro-url", default="http://127.0.0.1:32397")
    ap.add_argument("--fabro-storage", type=Path)
    ap.add_argument("--progress-profile", default="")
    ap.add_argument("--progress-policy", type=Path)
    ap.add_argument("--owner-deployer", type=Path)
    a = ap.parse_args(argv)
    if a.cmd in ("render", "render-line"):
        if a.cmd == "render-line":
            keys = ("intent", "launch_dir", "watchdog_code", "watchdog_dependencies", "watchdog_python")
            if any(getattr(a, key) is None for key in keys) or a.enable or a.units:
                ap.error("render-line requires explicit intent, launch-dir and three watchdog host paths; render only")
            units = render_line(**{key: getattr(a, key) for key in keys}, mode=a.mode,
                                fabro_url=a.fabro_url, fabro_storage=a.fabro_storage,
                                progress_profile=a.progress_profile, progress_policy=a.progress_policy,
                                owner_deployer=a.owner_deployer)
        else:
            units = render()
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            for u, t in units.items():
                (a.out / u).write_text(t)
            print(json.dumps(sorted(units)))
        else:
            print("\n".join(f"### {u}\n{t}" for u, t in units.items()))
        return 0
    if a.cmd == "verify":
        r = verify()
        print(json.dumps(r, indent=1))
        return 0 if r["ok"] else 1
    if a.cmd == "install":
        print(json.dumps(install(a.enable), indent=1))
        return 0
    if a.cmd == "status":
        print(json.dumps(status(), indent=1))
        return 0
    bad = [u for u in a.units if u not in render()]
    if bad or not a.units:
        raise SystemExit(f"stop needs Forge-C unit names {UNITS}; refused {bad}")
    subprocess.run(["systemctl", "--user", "stop", *a.units], check=False)
    return 0


if __name__ == "__main__":
    if shutil.which("systemctl") is None:
        sys.exit("systemctl not available")
    sys.exit(main())
