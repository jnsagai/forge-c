"""Drain and resume a native SWE.3 qualification at the boundary of its approved GPU reservation."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from http.client import HTTPConnection
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from swe3_qualification_admission import (
    adjacent,
    checked_source,
    module_accepted,
    native_watchdog,
    read,
    record_native_gap,
    reviewed_handoff,
)


RETIREMENT_LOCK_ACQUIRE = "    with runtime.retirement_locks():\n"
BOUNDED_RETIREMENT_LOCK_ACQUIRE = """    from forge_factory.afo.durable import Refused

    with contextlib.ExitStack() as retirement:
        cutoff = min(runtime.deadline, time.clock_gettime(time.CLOCK_BOOTTIME) + 10)
        while True:
            try:
                retirement.enter_context(runtime.retirement_locks())
            except Refused as exc:
                remaining = cutoff - time.clock_gettime(time.CLOCK_BOOTTIME)
                if str(exc).partition(":")[0] != "OPERATIONS_INTENT_BUSY" or remaining <= 0:
                    raise
                time.sleep(min(0.25, remaining))
            else:
                break
"""


def retirement_lock_retry_tooling(source, guardian):
    """Prepare a distinct stop helper that retries only acquiring the final retirement locks."""
    source = Path(source).resolve()
    if not re.fullmatch(r"[1-9][0-9]*", str(guardian)):
        raise ValueError("SWE3_WINDOW_STOP_TOOL_GUARDIAN_INVALID")
    script = source / f"stop-current{guardian}.py"
    if script.is_symlink():
        raise ValueError("SWE3_WINDOW_STOP_TOOL_REBOUND")
    original = script.read_text()
    if BOUNDED_RETIREMENT_LOCK_ACQUIRE in original:
        return source
    if original.count(RETIREMENT_LOCK_ACQUIRE) != 1 or "def stop_sequence(runtime):" not in original:
        raise ValueError("SWE3_WINDOW_RETIREMENT_LOCK_SCOPE_CHANGED")
    revised = original.replace(RETIREMENT_LOCK_ACQUIRE, BOUNDED_RETIREMENT_LOCK_ACQUIRE)
    compile(revised, str(script), "exec")
    digest = hashlib.sha256(revised.encode()).hexdigest()
    destination = source.with_name(source.name + "-retirement-" + digest[:12])
    if not destination.exists():
        with TemporaryDirectory(prefix="window-retirement-", dir=source.parent) as scratch:
            candidate = Path(scratch) / destination.name
            shutil.copytree(source, candidate, symlinks=True)
            (candidate / script.name).write_text(revised)
            os.replace(candidate, destination)
    selected = destination / script.name
    if destination.is_symlink() or selected.is_symlink() or selected.read_text() != revised:
        raise ValueError("SWE3_WINDOW_STOP_TOOL_REBOUND")
    return destination


def recovered_stop_latch(api, window_id):
    """Archive a failed-stop hold only after the owner has proved retirement and a healthy replacement."""
    latch = getattr(api, "LATCH", None)
    if latch is None or not latch.is_file() or latch.is_symlink() or api.WINDOW.exists():
        return False
    raw = latch.read_bytes()
    failed = json.loads(raw)
    if failed.get("window") != window_id or failed.get("error") != "Refused: STOP_RESULT_MISSING":
        return False
    lock = os.open(api.LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(lock, "w") as hold:
        hold.write(str(os.getpid()))
    try:
        state = api.load_state()
        old, live = state["stop_identity"], state["live"]
        if state.get("window") or api.WINDOW.exists() or latch.read_bytes() != raw:
            return False
        recovered = state.get("recovered", {}).get(old["inv"], {})
        deploys = state.get("deploys", [])
        if not (recovered.get("started") is True and recovered.get("ok") is True
                and recovered.get("target") == live["commit"] and deploys):
            return False
        deployed = deploys[-1]
        if (deployed.get("recovery_of"), deployed.get("commit"), deployed.get("pid")) != (
            old["commit"], live["commit"], live["pid"]
        ):
            return False
        failure_at = datetime.strptime(failed["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        if not failure_at < recovered["at_epoch"] <= deployed["at_epoch"]:
            return False
        if not (re.fullmatch(r"[a-f0-9]{40}", old["commit"]) and re.fullmatch(r"[a-f0-9]{64}", old["ref"])):
            return False
        previous = Path(api.Q) / f"owner-allowance-{old['commit'][:8]}-main-20261107"
        proof = previous / f"owned-crashed-{old['ref'][:8]}-retirement-v1-r1" / "verified-result.json"
        if not proof.is_file() or proof.is_symlink():
            return False
        receipt = proof.read_bytes()
        report = json.loads(receipt)
        if (
            hashlib.sha256(receipt).hexdigest() != deployed.get("stop")
            or report.get("status") != "CRASHED_GUARDIAN_STACK_QUIET_HISTORY_CONSERVED_NO_START"
            or report.get("source") != old["commit"] or report.get("old_record_sha256") != old["ref"]
            or report.get("InvocationID") != old["inv"] or report.get("Intent_unchanged") is not True
            or report.get("new_guardian_or_work_authority") is not False
        ):
            return False
        prior = api.unit_show(old["commit"][:8])
        current = api.live_identity(live["commit"])
        if not (
            prior.get("ActiveState") in ("inactive", "failed") and prior.get("MainPID") == "0"
            and all(current.get(k) == live[k] for k in ("commit", "pid", "inv", "ref", "guard"))
            and api.owner_intent_mode() == "RUNNING" and api.observer_active()
            and api._window_tier_idle() and api.line()["paused"] == "0"
        ):
            return False
        history = latch.parent / "latch-history"
        history.mkdir(exist_ok=True)
        archive = history / f"verified-stop-recovery-{hashlib.sha256(raw).hexdigest()}.json"
        if archive.exists():
            if archive.is_symlink() or archive.read_bytes() != raw:
                raise ValueError("SWE3_WINDOW_STOP_RECOVERY_HISTORY_REBOUND")
        else:
            os.link(latch, archive, follow_symlinks=False)
        history_fd = os.open(history, os.O_DIRECTORY)
        try:
            os.fsync(history_fd)
        finally:
            os.close(history_fd)
        latch.unlink()
        api.log("window_failed_stop_reconciled", window=window_id, archived=str(archive),
                recovery_stop=deployed["stop"], replacement=live["commit"])
        return True
    finally:
        api.LOCK.unlink()


def persist(path, value):
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(value, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def verified_files(detail):
    revisions = sorted(
        (p for p in (detail / "revisions").iterdir() if re.fullmatch(r"[0-9]{5,}", p.name) and p.is_dir()),
        key=lambda p: int(p.name),
    ) if (detail / "revisions").is_dir() else []
    roots = [detail, *(p / "detailed-design" for p in revisions)]
    files = [p for root in roots for p in (root / "stages").glob("*.json")]
    files.extend((detail / "draft-recovery").glob("*/*.json"))
    manifests = {root: list((root / "baselines").glob("*/baseline.json")) for root in roots}
    files.extend(p for group in manifests.values() for p in group)
    files.extend(p for p in (detail / "tasks").glob("*/*.json") if re.fullmatch(r"[a-f0-9]{64}", p.stem))
    files.extend(
        p for root in roots[1:] for name in ("authored-candidate.json", "validated-candidate.json", "finding-closure.json")
        if (p := root / name).is_file()
    )
    files.extend(p for revision in revisions if (p := revision / "copy-complete.json").is_file())
    ledger = detail / "rework-progress.json"
    protected_roots = {detail, roots[-1]}
    if ledger.is_file():
        files.append(ledger)
        active = detail / read(ledger)["root"]
        if active not in manifests:
            raise ValueError("SWE3_WINDOW_REWORK_REVISION_UNBOUND")
        protected_roots.add(active)
    members = {}
    for root in protected_roots:
        for manifest in manifests[root]:
            for name, digest in read(manifest)["files"].items():
                member = manifest.parent / name
                if not member.resolve().is_relative_to(manifest.parent.resolve()):
                    raise ValueError("SWE3_WINDOW_CHECKPOINT_PATH_INVALID")
                members[member] = digest
    context = detail.resolve()
    result = {}
    for path in (*files, *members):
        if path.is_symlink() or not path.resolve().is_relative_to(context):
            raise ValueError("SWE3_WINDOW_CHECKPOINT_PATH_INVALID")
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if path in members and digest != members[path]:
            raise ValueError("SWE3_WINDOW_CHECKPOINT_CHANGED")
        result[str(path.relative_to(detail))] = digest
    return result


def verify_checkpoint(detail, snapshot):
    try:
        current = verified_files(detail)
    except FileNotFoundError as exc:
        raise ValueError("SWE3_WINDOW_CHECKPOINT_CHANGED") from exc
    if any(current.get(name) != sha for name, sha in snapshot.items()):
        raise ValueError("SWE3_WINDOW_CHECKPOINT_CHANGED")


def native_status(lane, rid):
    database = lane / "worker/fabro/storage/db/fabro.sqlite3"
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT status FROM runs WHERE id=?", (rid,)).fetchone()
    if row is None:
        raise ValueError("SWE3_WINDOW_RUN_MISSING")
    return row[0]


def failed_during_continuation(lane, work, rid, status):
    detail = work / "detailed-design"
    gap = detail / "offline_gap.json"
    if gap.is_file():
        return "offline_gap"
    if status != "failed":
        return None
    handoff = detail / "offline_review.json"
    stage = detail / "stages/handoff.json"
    if handoff.is_file() and stage.is_file():
        result = read(handoff)
        receipt = read(stage)
        if (
            result.get("work_order") == work.name
            and result.get("package_status") == "BLOCKED"
            and receipt.get("stage") == "handoff"
            and receipt.get("order") == read(detail / "order.json").get("order_sha256")
            and receipt.get("evidence") == result
        ):
            return "blocked_handoff"
    dbfile = lane / "worker/fabro/storage/db/fabro.sqlite3"
    with sqlite3.connect(dbfile.as_uri() + "?mode=ro", uri=True) as db:
        watchdog = native_watchdog(db, rid)
    if watchdog:
        record_native_gap(work, watchdog)
        if gap.is_file():
            return "native_watchdog"
    return None


def local_control(lane, config, action, rid):
    if not re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", rid):
        raise ValueError("SWE3_WINDOW_RUN_ID")
    if action == "resume":
        env = {**os.environ, "FABRO_HOME": str(lane / "worker/fabro/home/.fabro"), "FABRO_NO_UPGRADE_CHECK": "1"}
        subprocess.run([config["fabro"], "resume", rid, "--detach"], env=env, check=True, timeout=60, stdout=subprocess.DEVNULL)
        return
    if action not in ("pause", "unpause"):
        raise ValueError("SWE3_WINDOW_CONTROL_INVALID")
    from forge_factory.fabro.client import load_token

    token = load_token(str(lane / "worker/fabro/storage"))
    if not token:
        raise ValueError("SWE3_WINDOW_NATIVE_AUTH_MISSING")
    connection = HTTPConnection("127.0.0.1", 32431, timeout=10)
    endpoint = f"/api/v1/runs/{rid}"
    headers = {"Authorization": "Bearer " + token}

    def pause_pending():
        connection.request("GET", endpoint, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"SWE3_WINDOW_CONTROL_READ_REFUSED:{response.status}")
        run = json.loads(response.read())
        if run["id"] != rid:
            raise ValueError("SWE3_WINDOW_CONTROL_READ_WRONG_RUN")
        lifecycle = run["lifecycle"]
        return lifecycle.get("pending_control") == "pause" or lifecycle["status"]["kind"] == "paused"

    try:
        if action == "pause" and pause_pending():
            return
        connection.request("POST", f"{endpoint}/{action}", headers=headers)
        response = connection.getresponse()
        response.read()
        if response.status in (200, 202, 204) or (action == "pause" and response.status == 409 and pause_pending()):
            return
        raise ValueError(f"SWE3_WINDOW_CONTROL_REFUSED:{action}:{response.status}")
    finally:
        connection.close()


class Station:
    def __init__(self, config_file):
        self.file = config_file.resolve()
        self.cfg = read(self.file)
        self.lane = Path(self.cfg["lane"]).resolve()
        self.supervisor = Path(self.cfg["deployer"]).resolve()
        self.worker = self.lane / "worker"
        self.marker = self.lane / "window-continuation.json"

    def window(self):
        path = self.supervisor / "WINDOW.json"
        if not path.is_file():
            return None
        w = read(path)
        if (
            w != read(self.supervisor / "state.json").get("window")
            or not w.get("STOP")
            or not re.fullmatch(r"[a-f0-9]{40,64}", w.get("revision", ""))
        ):
            raise ValueError("SWE3_WINDOW_OWNER_STATE_UNBOUND")
        return w

    def native_pid(self):
        for unit in self.cfg["worker_units"]:
            check = subprocess.run(
                ["systemctl", "--user", "show", unit, "-p", "MainPID", "--value"], text=True, capture_output=True, timeout=8
            )
            if check.returncode and "not found" not in check.stderr.lower():
                raise RuntimeError("SWE3_WINDOW_SERVICE_STATUS_UNAVAILABLE")
            value = check.stdout.strip()
            if value.isdigit() and int(value):
                return value
        return None

    def control(self, action, rid):
        pid = self.native_pid()
        if not pid:
            raise ValueError("SWE3_WINDOW_NATIVE_SERVICE_MISSING")
        subprocess.run(
            [
                "nsenter",
                "--preserve-credentials",
                "--target",
                pid,
                "--user",
                "--net",
                sys.executable,
                "-B",
                __file__,
                str(self.file),
                action,
                rid,
            ],
            check=True,
            timeout=70,
        )

    def official(self, method):
        path = Path(self.cfg["owner_adapter"]).resolve()
        if hashlib.sha256(path.read_bytes()).hexdigest() != self.cfg["owner_adapter_sha256"]:
            raise ValueError("SWE3_WINDOW_OWNER_ADAPTER_CHANGED")
        spec = importlib.util.spec_from_file_location("approved_qualification_window", path)
        api = importlib.util.module_from_spec(spec)
        # Match invocation as a script. The owner adapter lazily imports its adjacent helper during a release.
        original_search_path = sys.path[:]
        sys.path.insert(0, str(path.parent))
        try:
            spec.loader.exec_module(api)
            if api.LOCK.is_file():
                return "OWNER_BUSY"
            if method == "restore":
                api.window_restore()
            else:
                recovered_stop_latch(api, self.cfg["window_id"])
                if hasattr(api, "bind_and_check"):
                    bind = api.bind_and_check

                    def bind_retirement(package, stop_dir, live, candidate, previous, target):
                        # The owner capture runs from its original directory. Bind only the new stop helper
                        # after capture, and let the existing owner procedure verify the final installation.
                        prepared = retirement_lock_retry_tooling(stop_dir, live["pid"])
                        return bind(package, prepared, live, candidate, previous, target)

                    api.bind_and_check = bind_retirement
                api.window_release(self.cfg["window_id"], str(int(time.time()) + self.cfg["window_seconds"]))
            return "REQUESTED"
        except FileExistsError as exc:
            if exc.filename and Path(exc.filename) == getattr(api, "LOCK", None):
                return "OWNER_BUSY"
            raise
        finally:
            sys.path[:] = original_search_path

    def tick(self):
        with (self.worker / ".admission.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return self.advance()

    def advance(self):
        w = self.window()
        state = read(self.marker) if self.marker.is_file() else {}
        phase = state.get("phase", "IDLE")
        if phase == "FINISHED":
            return phase
        command = max((self.worker / "commands").glob("*.json"), default=None)
        if not command or not (self.worker / "done" / command.name).is_file():
            return "AWAITING_NATIVE_ADMISSION"
        request = read(command)
        work = adjacent(self.lane.parent.parent / "lrtx/state/workorders", request["work_order"])
        admission = read(self.worker / "done" / command.name)
        rid = admission.get("fabro_run_id")
        if admission.get("exit") or not rid:
            return "NATIVE_ADMISSION_REQUIRES_MAINTENANCE"
        if admission["work_order"] != work.name or rid != (work / "workspace/.forge-run/fabro_run_id").read_text().strip():
            raise ValueError("SWE3_WINDOW_UNBOUND_NATIVE_RUN")
        detail = work / "detailed-design"
        status = native_status(self.lane, rid)
        if phase == "IDLE":
            if not w or w["id"] != self.cfg["window_id"]:
                return "OWNER_HAS_GPU"
            accepted = False
            if status == "succeeded" and not request.get("operations"):
                accepted = module_accepted(*reviewed_handoff(checked_source(self.lane, request["source"]), work))
            if not accepted and time.time() < w["deadline"] - self.cfg["drain_seconds"]:
                return "IN_APPROVED_WINDOW"
            if status not in ("running", "succeeded", "failed"):
                return "AWAITING_SAFE_NATIVE_CHECKPOINT"
            state = {
                "phase": "DRAIN",
                "previous_window": w,
                "order": work.name,
                "run": rid,
                "complete": accepted,
                "requested_pause": status == "running",
            }
            persist(self.marker, state)
            phase = "DRAIN"
        if (state["order"], state["run"]) != (work.name, rid):
            raise ValueError("SWE3_WINDOW_SELECTED_ORDER_CHANGED")
        previous = state["previous_window"]
        if phase == "DRAIN":
            if w != previous:
                raise ValueError("SWE3_WINDOW_CHANGED_DURING_DRAIN")
            if status == "running" and state["requested_pause"]:
                self.control("pause", rid)
                return "NATIVE_PAUSE_REQUESTED"
            if status not in ("paused", "failed", "succeeded"):
                return "AWAITING_NATIVE_PAUSE"
            state.update(
                phase="RELEASE", resume=status == "paused" and state["requested_pause"], checkpoint=verified_files(detail)
            )
            persist(self.marker, state)
            phase = "RELEASE"
        if phase == "RELEASE":
            if w and w != previous:
                raise ValueError("SWE3_WINDOW_REPLACED_BEFORE_RELEASE")
            if self.native_pid():
                persist(self.worker / "finish", {"window": previous["revision"], "run": rid})
                return "RELEASING_NATIVE_WORKER"
            if w:
                if self.official("restore") == "OWNER_BUSY":
                    return "OWNER_BUSY"
                return "RESTORING_OWNER"
            state["phase"] = "FINISHED" if state["complete"] else "RESERVE"
            persist(self.marker, state)
            return state["phase"]
        if phase == "RESERVE":
            if not w:
                if time.time() < state.get("next_request", 0):
                    return "AWAITING_OWNER_RESERVATION"
                state["next_request"] = time.time() + 300
                persist(self.marker, state)
                result = self.official("reserve")
                if result == "OWNER_BUSY":
                    state.pop("next_request")
                    persist(self.marker, state)
                return result
            if w["id"] != self.cfg["window_id"] or w["revision"] == previous["revision"]:
                return "AWAITING_NEW_APPROVED_WINDOW"
            state.update(phase="RESTORE", new_window=w)
            persist(self.marker, state)
            phase = "RESTORE"
        if phase == "RESTORE":
            if w != state["new_window"] or time.time() >= w["deadline"] - self.cfg["drain_seconds"]:
                raise ValueError("SWE3_WINDOW_CONTINUATION_LEASE_INVALID")
            continuing = state["resume"] and status in ("failed", "paused")
            failure = failed_during_continuation(self.lane, work, rid, status) if continuing else None
            native_has_control = state["resume"] and (
                state.get("resume_sent") or status in ("running", "succeeded") or failure
            )
            if not native_has_control:
                verify_checkpoint(detail, state["checkpoint"])
            finish = self.worker / "finish"
            if finish.exists():
                if read(finish) != {"window": previous["revision"], "run": rid}:
                    raise ValueError("SWE3_WINDOW_WORKER_TERMINATION_UNBOUND")
                finish.unlink()
            if not self.native_pid():
                subprocess.run(["systemctl", "--user", "start", self.cfg["worker_units"][-1]], check=True, timeout=20)
                return "STARTING_NATIVE_WORKER"
            if read(self.lane / "worker-status.json").get("state") != "READY":
                return "AWAITING_NATIVE_GPU"
            if continuing:
                if failure:
                    state["terminal_failure"] = failure
                    state["resume"] = False
                elif not state.get("resume_sent"):
                    self.control("resume" if status == "failed" else "unpause", rid)
                    state["resume_sent"] = time.time()
                    persist(self.marker, state)
                    return "RESUMING_CHECKPOINT"
                else:
                    return "AWAITING_NATIVE_CONTINUATION"
            if state["resume"] and status != "running" and status != "succeeded":
                return "AWAITING_NATIVE_CONTINUATION"
            state["phase"] = "IDLE"
            persist(self.lane / ("window-resumed-" + previous["revision"] + ".json"), state)
            persist(self.marker, {"phase": "IDLE"})
            if state.get("terminal_failure"):
                return "TERMINAL_FAILURE_FOR_ADMISSION"
            return "RESUMED"
        raise ValueError("SWE3_UNKNOWN_WINDOW_PHASE")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("config", type=Path)
    cli.add_argument("action", nargs="?", choices=("pause", "unpause", "resume"))
    cli.add_argument("run", nargs="?")
    args = cli.parse_args()
    station = Station(args.config)
    if args.action:
        local_control(station.lane, station.cfg, args.action, args.run)
    else:
        print(station.tick())
