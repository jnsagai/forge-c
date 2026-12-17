"""Send one authenticated model-free intake through the existing private launch fence."""

import hashlib
import hmac
import json
import math
import os
import secrets
import select
import signal
import socket
import sqlite3
import stat
import subprocess
import time
import tomllib
from contextlib import ExitStack, suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from ..brownfield import resume
from ..fabro.private_observation import BEARER, _directory, observe_run
from .durable import Refused
from .private_prepared_launch import (
    CLAIM_HELD, CRE_COMMIT_UNKNOWN, EXPIRED, FILE_FLAGS, INSTANCE_CHANGED,
    _LaunchSettlementRequired, _identity, _object, _prepared_private_launch_effect, _require, _revision,
)
from .queue import QueueError

_VENUE = "PRIVATE_FABRO_VENUE_UNVERIFIED"
_CREDENTIAL = "PRIVATE_FABRO_CREDENTIAL_UNVERIFIED"
_PORT = "PRIVATE_FABRO_DENIED_PORT_UNAVAILABLE"
_NATIVE_BUDGET = "PRIVATE_FABRO_NATIVE_BUDGET_UNVERIFIED"
_IP = Path("/usr/bin/ip")
_MAX_SECONDS = 20
_OBSERVATION_RETRY = {
    "PRIVATE_FABRO_HTTP_OBSERVATION_UNAVAILABLE", "PRIVATE_FABRO_INVENTORY_STALE",
    "PRIVATE_FABRO_OBSERVATION_TIMEOUT",
}
_EXEC_GATE = """\
import os
import sys
import time

descriptor, monotonic, boottime, *arguments = sys.argv[1:]
if time.monotonic() >= float(monotonic) or time.clock_gettime(time.CLOCK_BOOTTIME) >= float(boottime):
    os._exit(124)
try:
    os.execv(f"/proc/self/fd/{int(descriptor)}", arguments)
except OSError:
    os._exit(125)
"""


def _ip_state(*args):
    observed = subprocess.run([str(_IP), "-j", *args], env={"LANG": "C"}, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=1)
    return json.loads(observed.stdout)


def _verify_venue(instance):
    try:
        for pid in ("self", str(instance.pid)):
            path = Path("/proc") / pid
            _require(os.readlink(path / "ns/net") == instance.network_namespace, _VENUE)
            status = dict(line.split(":", 1) for line in (path / "status").read_text().splitlines() if ":" in line)
            _require(status["NoNewPrivs"].strip() == "1"
                     and all(int(status[key], 16) == 0 for key in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")),
                     _VENUE)
        _require(socket.if_nameindex() == [(1, "lo")], _VENUE)
        _require(_IP.resolve(strict=True) == _IP and all(
            info.st_uid == 0 and not info.st_mode & 0o022 for info in (path.stat() for path in (_IP, *_IP.parents))
        ), _VENUE)
        interface, = _ip_state("address", "show")
        addresses = {(entry["family"], entry["local"], entry["prefixlen"], entry["scope"])
                     for entry in interface["addr_info"]}
        _require(interface["ifname"] == "lo" and "LOOPBACK" in interface["flags"]
                 and ("inet", "127.0.0.1", 8, "host") in addresses
                 and addresses <= {("inet", "127.0.0.1", 8, "host"), ("inet6", "::1", 128, "host")}, _VENUE)
        for family, allowed in (
            ("-4", {("local", "127.0.0.0/8"), ("local", "127.0.0.1"), ("broadcast", "127.255.255.255")}),
            ("-6", {("local", "::1")}),
        ):
            for route in _ip_state(family, "route", "show", "table", "all"):
                _require(route["dev"] == "lo" and route["table"] == "local" and route["protocol"] == "kernel"
                         and (route["type"], route["dst"]) in allowed, _VENUE)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        raise Refused(_VENUE) from None


def _credentials(snapshot, instance):
    home = snapshot.root / "cli-home"
    config = home / ".fabro"
    try:
        server = snapshot.read(Path(instance.storage) / "server.env", mode=0o600, limit=4096, code=_CREDENTIAL)
        entries = [line.partition("=") for line in server.decode().splitlines() if line]
        token, = [value for key, separator, value in entries if key == "FABRO_DEV_TOKEN" and separator]
        _require(0 < len(token) <= 512 and BEARER.fullmatch(token), _CREDENTIAL)
        raw = snapshot.read(config / "auth.json", mode=0o600, limit=8192, code=_CREDENTIAL)
        auth = _object(raw, 8192, _CREDENTIAL)
        _require(auth.keys() == {"servers"} and auth["servers"].keys() == {instance.base_url}, _CREDENTIAL)
        login = auth["servers"][instance.base_url]
        _require(login.keys() == {"kind", "token", "logged_in_at"} and login["kind"] == "dev-token"
                 and isinstance(login["token"], str) and hmac.compare_digest(token, login["token"])
                 and datetime.fromisoformat(login["logged_in_at"]).utcoffset() is not None, _CREDENTIAL)
        target = instance.base_url + "/api/v1"
        settings = snapshot.read(config / "settings.toml", mode=0o600, limit=4096, code=_CREDENTIAL)
        _require(tomllib.loads(settings.decode()) == {
            "_version": 1, "cli": {"target": {"type": "http", "url": target}},
        }, _CREDENTIAL)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise Refused(_CREDENTIAL) from None
    environment = {"HOME": str(home), "FORGE_FABRO_HOME": str(home), "FABRO_SERVER": target,
                   "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
                   "FABRO_NO_UPGRADE_CHECK": "1", "FABRO_TELEMETRY": "off"}
    return token, environment


def _pin_cli(stack, instance):
    executable = Path(instance.executable)
    try:
        with _directory(executable.parent) as parent:
            fd = os.open(executable.name, FILE_FLAGS, dir_fd=parent)
            stream = stack.enter_context(os.fdopen(fd, "rb"))
            info = os.fstat(fd)
            revision = _revision(info)
            _require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022
                     and _identity(info) == instance.executable_id
                     and hashlib.file_digest(stream, "sha256").hexdigest() == instance.executable_sha256
                     and _revision(os.fstat(fd)) == revision
                     and _revision(os.stat(executable.name, dir_fd=parent, follow_symlinks=False)) == revision,
                     INSTANCE_CHANGED)
            return fd, revision
    except OSError:
        raise Refused(INSTANCE_CHANGED) from None


def _clock():
    return time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)


def _deadline(seconds, monotonic, boottime):
    return monotonic + seconds, boottime + seconds


def _remaining(deadline):
    monotonic, boottime = _clock()
    return min(deadline[0] - monotonic, deadline[1] - boottime)


def _native_budget(workspace, snapshot):
    sample = _clock()
    try:
        manifest = resume._read(workspace / ".forge-run/manifest.json")
        if manifest.get("resume_identity") or manifest.get("resume_lineage"):
            directory = snapshot.root / "resume"
            ledger = directory / "lineages.sqlite3"
            snapshot.read(ledger, mode=0o600, limit=4 * 1024 * 1024, code=_NATIVE_BUDGET)
            for suffix in ("-journal", "-wal", "-shm"):
                _require(snapshot.read(ledger.with_name(ledger.name + suffix), optional=True,
                                       code=_NATIVE_BUDGET) is None, _NATIVE_BUDGET)
        remaining = resume.remaining_seconds(workspace)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        raise Refused(_NATIVE_BUDGET) from None
    _require(remaining is None or remaining > 0, _NATIVE_BUDGET)
    return (_MAX_SECONDS if remaining is None else remaining), *sample


def _run_cli(arguments, fd, workspace, environment, deadline):
    if _remaining(deadline) <= 0:
        return EXPIRED
    try:
        command = ["/proc/self/exe", "-I", "-S", "-B", "-c", _EXEC_GATE, str(fd),
                   str(deadline[0]), str(deadline[1]), *arguments]
        process = subprocess.Popen(command, executable="/proc/self/exe", pass_fds=(fd,), cwd=workspace,
                                   env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return "PRIVATE_FABRO_SPAWN_FAILED"
    status = "PRIVATE_FABRO_CLI_TIMEOUT"
    try:
        pidfd = os.pidfd_open(process.pid)
        try:
            watch = select.poll()
            watch.register(pidfd, select.POLLIN)
            while (remaining := _remaining(deadline)) > 0:
                if watch.poll(math.ceil(1000 * min(remaining, 0.25))):
                    if _remaining(deadline) > 0:
                        result = process.wait()
                        if result == 125:
                            return "PRIVATE_FABRO_SPAWN_FAILED"
                        return "PRIVATE_FABRO_CLI_EXIT" if result else None
                    break
        finally:
            os.close(pidfd)
    except OSError:
        status = "PRIVATE_FABRO_CLI_WAIT_FAILED"
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    # Keep launch authority until the kernel reaps the direct child.
    process.wait()
    return status


def _observe_after_send(instance, expected, token, launch_status):
    reason = launch_status or "PRIVATE_FABRO_RUN_UNOBSERVED"
    for attempt in range(3):
        if attempt:
            time.sleep(0.15)
        try:
            observed = observe_run(instance, expected, token=token)
        except Refused as exc:
            if exc.code not in _OBSERVATION_RETRY:
                return None, exc.code
            reason = exc.code
        else:
            if observed is not None:
                return observed, None
            reason = launch_status or "PRIVATE_FABRO_RUN_UNOBSERVED"
    return None, reason


def dispatch_private_native(root, source, envelope, worker_grant):
    """Keep ambiguous launches reserved for the original settlement owner."""
    def settlement(reason):
        return {"status": "SETTLEMENT_REQUIRED", "reason": reason}

    with ExitStack() as stack:
        def preflight(checked, binding, custody):
            nonlocal evidence, credential, environment, cli, revision, snapshot
            evidence = checked
            snapshot = custody
            _verify_venue(evidence.instance)
            _native_budget(evidence.workspace, snapshot)
            credential, environment = _credentials(snapshot, evidence.instance)
            cli, revision = _pin_cli(stack, evidence.instance)
            denied = stack.enter_context(socket.socket())
            try:
                denied.bind(("127.0.0.1", urlsplit(evidence.denied_provider_url).port))
            except (OSError, TypeError, ValueError):
                raise Refused(_PORT) from None
            _require(observe_run(evidence.instance, binding.expected, token=credential) is None,
                     "PRIVATE_FABRO_RUN_ALREADY_PRESENT")

        evidence = credential = environment = cli = revision = snapshot = None
        try:
            with _prepared_private_launch_effect(root, source, envelope, worker_grant,
                                                 "private-sender-" + secrets.token_hex(16),
                                                 before_pending=preflight) as (binding, handoff):
                expected = binding.expected
                labels = {"forge": expected.work_order, "afo_attempt": expected.attempt_id,
                          "afo_agent": expected.job_id, "afo_nonce": expected.nonce}
                arguments = [evidence.instance.executable, "run", str(evidence.toml), "--detach",
                             "--auto-approve", "--environment", "local"]
                for key, value in sorted(labels.items()):
                    arguments.extend(("--label", f"{key}={value}"))
                try:
                    _verify_venue(evidence.instance)
                    native = _native_budget(evidence.workspace, snapshot)
                    verified = handoff()
                    _require(_revision(os.fstat(cli)) == revision, INSTANCE_CHANGED)
                    limits = (_deadline(_MAX_SECONDS, *_clock()), _deadline(*verified), _deadline(*native))
                    deadline = tuple(min(samples) for samples in zip(*limits, strict=True))
                except (Refused, QueueError) as exc:
                    return settlement(exc.code)
                except OSError:
                    return settlement(INSTANCE_CHANGED)
                status = _run_cli(arguments, cli, evidence.workspace, environment, deadline)
                if status in (EXPIRED, "PRIVATE_FABRO_SPAWN_FAILED"):
                    return settlement(status)
                observed, reason = _observe_after_send(evidence.instance, expected, credential, status)
                if observed is None:
                    return settlement(reason)
                return {"status": "NATIVE_OBSERVED", "run_id": observed.run_id,
                        "native_state": observed.native_state, "binding_sha256": binding.sha256()}
        except (Refused, QueueError) as exc:
            if isinstance(exc, _LaunchSettlementRequired) or exc.code in (CLAIM_HELD, CRE_COMMIT_UNKNOWN):
                return settlement(exc.code)
            raise
