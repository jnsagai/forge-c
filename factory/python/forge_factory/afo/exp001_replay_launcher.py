"""EXP-001 launcher (contract revision 3, section 5.1, EXP-D1/D20/D21): a private CPU managed instance at ROOT.

It reuses `stack._in_ns`, `stack._ns_identity`, `stack._save_services`, `provider_process.capture/stop` and
`durable.immutable_json`; `stack.py` stays byte-identical and Fabro, `compute_service`, the gateway and every
`forge-*` unit are never started or touched. The namespace and capture primitives are injectable so the tests run
the exact step order without namespaces.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .durable import Refused, digest, immutable_json

QUALIFICATION_BASE = Path("/mnt/data/forge-c-egm-qualification-20261218")
PRODUCTION_ROOT = Path("/mnt/data/forge-c")
RUNTIME_SOURCE = QUALIFICATION_BASE / "exp001-private/run/compute-runtime.json"
DRIVER_PY = str(QUALIFICATION_BASE / "scratch/toolchains/qualification-venv312/bin/python")
RP_PY = "/mnt/data/forge-c/swe1-fabro-20261031/lrtx/venv/bin/python"
PROFILE_KEYS = {"context_tokens": 32768, "job_deadline_s": 10800}
FORBIDDEN_ARGV = ("fabro", "compute_service", "llm_gateway", "ollama")
UNSAFE_ENV = ("PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE")
STACK_PATH = Path(__file__).resolve().parents[1] / "lrtx/stack.py"


def preconditions(root: Path, code: Path, *, base: Path = QUALIFICATION_BASE, production: Path = PRODUCTION_ROOT,
                  runtime_source: Path = RUNTIME_SOURCE) -> dict:
    """Step 1: a private root below the qualification base, no production overlap, a clean R_code clone and a byte
    copy of the private runtime record."""
    from ..lrtx.profile import _overlap

    root = Path(root)
    try:
        info = os.lstat(root)
    except OSError:
        raise Refused("REPLAY_ROOT_NOT_PRIVATE", "absent") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Refused("REPLAY_ROOT_NOT_PRIVATE")
    if root.resolve() != root or not root.is_relative_to(base) or root == base:
        raise Refused("REPLAY_ROOT_OUTSIDE_BASE")
    if _overlap(root, production.resolve()):
        raise Refused("REPLAY_ROOT_PRODUCTION_OVERLAP")
    status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=code,
                            env={"PATH": "/usr/bin:/bin", "GIT_OPTIONAL_LOCKS": "0"}, capture_output=True, timeout=60)
    if status.returncode != 0 or status.stdout:
        raise Refused("REPLAY_CODE_NOT_CLEAN")
    head = subprocess.run(["git", "rev-parse", "--verify", "HEAD^{commit}"], cwd=code,
                          env={"PATH": "/usr/bin:/bin", "GIT_OPTIONAL_LOCKS": "0"}, capture_output=True, timeout=60)
    commit = head.stdout.decode().strip()
    if head.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise Refused("REPLAY_CODE_NOT_CLEAN", "no commit")
    copy = root / "run/compute-runtime.json"
    try:
        copied, original = copy.read_bytes(), runtime_source.read_bytes()
    except OSError:
        raise Refused("REPLAY_RUNTIME_COPY_MISSING") from None
    if copied != original or stat.S_IMODE(os.lstat(copy).st_mode) != 0o400:
        raise Refused("REPLAY_RUNTIME_COPY_MISSING")
    return {"runtime_sha256": hashlib.sha256(copied).hexdigest(), "code_commit": commit}


def bind_code(root: Path, stage: str, commit: str) -> None:
    """B3: R_code for the driver's `_checkout`, the same commit for every lifetime of this root. The approved stage B
    amendment is the one exception: `run/code.json` keeps the original commit and the amendment receipt names the
    second one, which may run stage B and the result only."""
    from .exp001_replay import AMENDED_STAGES, approved_stage_b_amendment

    amendment = approved_stage_b_amendment(root)
    if amendment is None:
        immutable_json(root / "run/code.json", {"commit": commit})
    elif stage not in AMENDED_STAGES or commit != amendment["r_code"]:
        raise Refused("STAGE_B_AMENDMENT_VENUE_INVALID")


def environment(root: Path, code: Path, profile: dict) -> dict:
    """Step 2: the explicit environment; nothing else is inherited."""
    managed = profile.get("managed_compute") or {}
    root_env = (profile.get("deployment") or {}).get("root_env")
    if Path(managed.get("default_root", "")) != Path(root):
        raise Refused("REPLAY_PROFILE_ROOT_MISMATCH")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C.UTF-8", "FORGE_DURABLE_AUTONOMY": "1",
           "FORGE_OPERATIONS_INTENT": str(root / "state/afo/replay-intent"), "FORGE_OPERATIONS_PROFILE": "cpu",
           "FORGE_REPO_ROOT": str(code), "FORGE_STATE_DIR": str(root / "state"), "FORGE_DATA_ROOT": str(root),
           "CUDA_VISIBLE_DEVICES": "-1", "GIT_OPTIONAL_LOCKS": "0", "PYTHONPATH": str(code / "factory/python")}
    if root_env:
        env[root_env] = str(root)
    if set(env) & set(UNSAFE_ENV) or {key for key in env if key.startswith("GIT_")} != {"GIT_OPTIONAL_LOCKS"}:
        raise Refused("REPLAY_ENVIRONMENT_INVALID")
    return env


def outer_holder_argv(root: Path) -> list[str]:
    """Step 3: the CPU outer holder of `stack._start` (loopback-only network namespace)."""
    return ["setsid", "unshare", "--user", "--map-current-user", "--keep-caps", "--net", "--fork", "bash", "-c",
            f"ip link set lo up && echo $$ > {root}/run/holder.pid && exec sleep infinity"]


PROVIDER_HOLDER_ARGV = ["unshare", "--user", "--map-current-user", "--keep-caps", "--mount", "--pid", "--fork",
                        "--mount-proc", "--kill-child=SIGKILL", "sleep", "infinity"]


def driver_argv(root: Path, stage: str, lifetime: int, python: str = DRIVER_PY) -> list[str]:
    """Step 6 (EXP-D20): no `-I`; `-s -B` and an empty pycache prefix outside the code tree, per lifetime."""
    return [python, "-s", "-B", "-X", f"pycache_prefix={root}/pycache/driver-{lifetime}", "-m",
            "forge_factory.afo.exp001_replay", stage, "--root", str(root), "--lifetime", str(lifetime)]


def unit_argv(stage: str, env: dict, launcher: list[str]) -> list[str]:
    """Section 5.5 (EXP-D11, EXP-D21): memory only through the unit; CPU and I/O through inherited affinity."""
    out = ["systemd-run", "--user", f"--unit=forge-exp001-replay-{stage}", "--slice=forge-exp001-replay.slice",
           "-p", "MemoryHigh=84G", "-p", "MemoryMax=92G", "-p", "MemorySwapMax=0", "-p", "Nice=10"]
    for key, value in sorted(env.items()):
        out += ["-E", f"{key}={value}"]
    return [*out, "--", "taskset", "-c", "4-23", "ionice", "-c3", *launcher]


def profile_patch(text: str, root: Path) -> str:
    """Section 5.3: the replay profile copy differs from cpu.yaml in exactly three `managed_compute` keys."""
    import yaml

    data = yaml.safe_load(text)
    managed = data["managed_compute"]
    changed = {**PROFILE_KEYS, "default_root": str(root)}
    if not all(key in managed for key in changed):
        raise Refused("REPLAY_PROFILE_KEYS_MISSING")
    lines, done = [], set()
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        key = stripped.partition(":")[0]
        if line.startswith("  ") and not line.startswith("   ") and key in changed and key not in done:
            line = f"  {key}: {changed[key]}\n"
            done.add(key)
        lines.append(line)
    out = "".join(lines)
    after = yaml.safe_load(out)
    if done != set(changed) or {**data, "managed_compute": {**managed, **changed}} != after:
        raise Refused("REPLAY_PROFILE_PATCH_INVALID")
    return out


def stack_sha256() -> str:
    return hashlib.sha256(STACK_PATH.read_bytes()).hexdigest()


def lifetime_record(k: int, instance: dict, *, previous: dict | None = None, quiet: dict | None = None,
                    cause: str | None = None, stage: str | None = None) -> dict:
    """The launcher's half of a lifetime (`ROOT/run/lifetimes/<k>.json`). The workers start inside the driver, so
    the driver completes the contract record `ROOT/ledger/lifetimes/<k>.json` with the worker receipt digests
    (`exp001_replay.record_lifetime`)."""
    record = {"k": k, "provider_instance_sha256": digest(instance),
              "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if stage is not None:
        record["stage"] = stage  # review R3: the EXP-D16 budget of 8 lifetimes is counted per stage
    if k > 1:
        if previous is None or quiet is None or not cause:
            raise Refused("REPLAY_LIFETIME_PROOF_REQUIRED")
        record.update(previous_instance_sha256=digest(previous), quiet=quiet, retirement_cause=cause)
    return record


@dataclass
class Primitives:
    """The namespace and capture calls (real by default); tests replace them with recording fakes."""
    popen: object = subprocess.Popen
    in_ns: object = None
    ns_identity: object = None
    save_services: object = None
    capture: object = None
    stop: object = None
    process_identity: object = None
    serving_instance: object = None
    alive: object = None
    netns: object = None

    def __post_init__(self):
        from ..lrtx import provider_process, stack

        self.in_ns = self.in_ns or stack._in_ns
        self.ns_identity = self.ns_identity or stack._ns_identity
        self.save_services = self.save_services or stack._save_services
        self.capture = self.capture or provider_process.capture
        self.stop = self.stop or provider_process.stop
        self.process_identity = self.process_identity or stack.process_identity
        self.serving_instance = self.serving_instance or (lambda: stack.serving_instance(stack.settings("cpu")))
        self.alive = self.alive or stack._alive
        self.netns = self.netns or _netns


def _netns(pid) -> str | None:
    try:
        return os.readlink(f"/proc/{pid}/ns/net")
    except OSError:
        return None


HOLDER_WAIT_S = 5.0


def _wait_pid(path: Path, seconds: float | None = None) -> int:
    deadline = time.monotonic() + (HOLDER_WAIT_S if seconds is None else seconds)
    while time.monotonic() < deadline:
        try:
            return int(path.read_text().strip())
        except (OSError, ValueError):
            time.sleep(0.05)
    raise Refused("REPLAY_HOLDER_NOT_STARTED")


def private_holder(pid: int, prim: Primitives, seconds: float | None = None) -> int:
    """The outer holder is a live `sleep infinity` in a network namespace that is not ours. `stack._nsenter` adds no
    `-n` for a pid in our own netns, so without this check a stale or foreign pid would run the provider holder in
    the host network namespace without an error."""
    deadline = time.monotonic() + (HOLDER_WAIT_S if seconds is None else seconds)
    while not prim.alive(pid, "sleep infinity"):  # bash writes its pid, then execs sleep
        if time.monotonic() >= deadline:
            raise Refused("REPLAY_HOLDER_NOT_PRIVATE", "not a holder")
        time.sleep(0.05)
    theirs, ours = prim.netns(pid), prim.netns("self")
    if not theirs or not ours or theirs == ours:
        raise Refused("REPLAY_HOLDER_NOT_PRIVATE", "network namespace")
    return pid


def stage_lifetimes(root: Path, stage: str) -> int:
    """Review R3 (EXP-D16: at most 8 lifetimes per stage): the lifetimes this stage already used in this root.
    k stays unique across the root (pycache, ledger and quiet-proof records); only the budget is per stage."""
    folder = root / "run/lifetimes"
    if not folder.is_dir():
        return 0
    return sum(1 for path in folder.glob("*.json")
               if path.stem.isdigit() and json.loads(path.read_bytes()).get("stage") == stage)


def next_lifetime(root: Path) -> int:
    """Lifetimes are numbered across launcher invocations: the next k follows every launch and ledger record."""
    taken = [int(path.stem) for folder in (root / "run/lifetimes", root / "ledger/lifetimes")
             if folder.is_dir() for path in folder.glob("*.json") if path.stem.isdigit()]
    return 1 + max(taken, default=0)


def launch(root: Path, code: Path, stage: str, profile: dict, *, prim: Primitives | None = None,
           lifetimes: int = 8, python: str = DRIVER_PY, base: Path = QUALIFICATION_BASE,
           production: Path = PRODUCTION_ROOT, runtime_source: Path = RUNTIME_SOURCE) -> dict:
    """Steps 1-7 under an exclusive launcher lock: preconditions (step 1, which gives the runtime digest), the
    replay profile keys, holders, capture, driver lifetimes, retirement and restart. At most `lifetimes` lifetimes
    per stage, counted across relaunches."""
    from .exp001_replay import stage_gate

    stage_gate(stage)  # B1: the launcher refuses every stage the driver gate refuses, before anything starts
    for word in FORBIDDEN_ARGV:
        if any(word in part for part in [*driver_argv(root, stage, 1, python), *PROVIDER_HOLDER_ARGV]):
            raise Refused("REPLAY_FORBIDDEN_PROCESS")
    checked = preconditions(root, code, base=base, production=production,
                                   runtime_source=runtime_source)
    runtime_sha256 = checked["runtime_sha256"]
    bind_code(root, stage, checked["code_commit"])
    managed = profile.get("managed_compute") or {}
    if any(managed.get(key) != value for key, value in PROFILE_KEYS.items()):
        raise Refused("REPLAY_PROFILE_KEYS_INVALID")
    prim = prim or Primitives()
    env = environment(root, code, profile)
    (root / "run").mkdir(mode=0o700, exist_ok=True)
    (root / "logs").mkdir(mode=0o700, exist_ok=True)  # B7: `stack._in_ns` appends to ROOT/logs/*.log
    lock = os.open(root / "run/launcher.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    before = stack_sha256()
    try:
        services = root / "run/services.json"
        holder = None
        if services.is_file():
            prior = json.loads(services.read_bytes())
            pid = (prior.get("holder") or {}).get("pid")
            if pid and prior.get("holder_identity") and prim.process_identity(pid) == prior["holder_identity"]:
                holder = private_holder(pid, prim, seconds=0)
        if holder is None:
            stale = root / "run/holder.pid"
            stale.unlink(missing_ok=True)  # a leftover pid must never be read as the new holder's
            prim.popen(outer_holder_argv(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, env=env)
            holder = private_holder(_wait_pid(stale), prim)
        first = next_lifetime(root)
        budget = lifetimes - stage_lifetimes(root, stage)
        if budget <= 0:
            return {"state": "INCOMPLETE", "lifetimes": [], "reason": "LIFETIMES_EXHAUSTED"}
        history, previous, quiet, cause = [], None, None, None
        if first > 1:
            # A relaunch: the previous lifetime's instance must be proven quiet before a new one starts.
            prior = json.loads((root / "run/lifetimes" / f"{first - 1}.json").read_bytes())
            previous = json.loads((root / "run/provider-instances" /
                                   f"{prior['provider_instance_sha256']}.json").read_bytes())
            quiet, cause = prim.stop(previous, fenced_effect=lambda: None), "RELAUNCHED"
            if not quiet:
                return {"state": "INCOMPLETE", "lifetimes": history, "reason": "QUIET_PROOF_MISSING"}
        for k in range(first, first + budget):
            proc = prim.in_ns(holder, PROVIDER_HOLDER_ARGV, env, root / "logs/provider-holder.log", root)
            serving_holder = {"pid": proc.pid, "identity": prim.ns_identity(proc.pid, holder)}
            prim.save_services(root, {"holder": {"pid": holder}, "holder_identity": prim.process_identity(holder),
                                      "serving_holder": serving_holder, "processes": {}})
            deadline = time.monotonic() + 3
            while True:
                try:
                    instance = prim.capture(root, profile="cpu", profile_sha256=profile["_sha256"], parent_pid=proc.pid,
                                            outer_pid=holder, cpu_runtime_ref={
                                                "path": str(root / "run/compute-runtime.json"),
                                                "sha256": runtime_sha256})
                    break
                except Refused:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            immutable_json(root / "run/provider-instances" / f"{digest(instance)}.json", instance)
            prim.save_services(root, {"holder": {"pid": holder}, "holder_identity": prim.process_identity(holder),
                                      "serving_instance": instance, "serving_holder": serving_holder, "processes": {}})
            if prim.serving_instance() != instance:
                raise Refused("REPLAY_SERVING_INSTANCE_MISMATCH")
            record = lifetime_record(k, instance, previous=previous, quiet=quiet, cause=cause, stage=stage)
            immutable_json(root / "run/lifetimes" / f"{k}.json", record)
            history.append(record)
            pycache = root / f"pycache/driver-{k}"
            pycache.mkdir(parents=True, exist_ok=False)
            driver = prim.in_ns(holder, driver_argv(root, stage, k, python), env, root / "logs/replay-driver.log",
                                root, serving=instance)
            status = driver.wait()
            if status == 0:
                return {"state": "COMPLETE", "lifetimes": history}
            if status != 75:  # EX_TEMPFAIL: the driver retired the lifetime (finished(False) or custody)
                return {"state": "INCOMPLETE", "lifetimes": history, "driver_status": status}
            proof = prim.stop(instance, fenced_effect=lambda: None)
            if not proof:
                return {"state": "INCOMPLETE", "lifetimes": history, "reason": "QUIET_PROOF_MISSING"}
            previous, quiet, cause = instance, proof, "RETIRED"
        return {"state": "INCOMPLETE", "lifetimes": history, "reason": "LIFETIMES_EXHAUSTED"}
    finally:
        if stack_sha256() != before:
            raise Refused("REPLAY_STACK_CHANGED")
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


def launch_recorded(root: Path, code: Path, stage: str, profile: dict, **kwargs) -> dict:
    """Record each terminal launcher result in the private run, including failed admission after preconditions."""
    from .exp001_replay import stage_gate
    stage_gate(stage)
    # Never publish an outcome to an unverified root.
    checked = preconditions(root, code, base=kwargs.get("base", QUALIFICATION_BASE),
                            production=kwargs.get("production", PRODUCTION_ROOT),
                            runtime_source=kwargs.get("runtime_source", RUNTIME_SOURCE))
    from .exp001_replay import approved_stage_b_amendment
    if approved_stage_b_amendment(root) is not None:
        bind_code(root, stage, checked["code_commit"])  # nor an outcome of a commit the amendment does not name
    directory = root / "run/stage-outcomes"
    directory.mkdir(mode=0o700, exist_ok=True)
    lock = os.open(root / "run/stage-outcomes.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        names = [path.name for path in directory.iterdir()]
        if any(not re.fullmatch(r"[0-9]{6}-(m0|seal|stage-a|stage-b|result)\.json", name) for name in names):
            raise Refused("REPLAY_STAGE_OUTCOME_INCOMPLETE")
        sequence = 1 + max((int(name[:6]) for name in names), default=0)
        try:
            outcome = launch(root, code, stage, profile, **kwargs)
        except (Refused, OSError, subprocess.SubprocessError) as exc:
            outcome = {"state": "INCOMPLETE", "lifetimes": [], "reason": getattr(exc, "code", type(exc).__name__)}
        record = {"schema": "forge-c/exp001-stage-outcome/1", "sequence": sequence, "stage": stage,
                  "code_commit": checked["code_commit"], "runtime_sha256": checked["runtime_sha256"],
                  "profile_sha256": profile["_sha256"], "outcome": outcome,
                  "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        immutable_json(directory / f"{sequence:06d}-{stage}.json", record)
        return outcome
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


def probe(root: Path, code: Path, profile: dict, *, prim: Primitives | None = None, python: str = DRIVER_PY,
          base: Path = QUALIFICATION_BASE, production: Path = PRODUCTION_ROOT,
          runtime_source: Path = RUNTIME_SOURCE, worker: dict | None = None) -> dict:
    """B7 (section 8.8 host integration, model-free part): step 1 (preconditions and `run/code.json`), step 2 (the
    environment), step 3 (the outer holder in a private network namespace), then the driver's `probe` stage in that
    holder: `_checkout(REPO_ROOT, R_code)` and its own `Cpus_allowed_list`. No provider holder or capture starts, so
    `stage_gate` is not involved. With `worker` (a tiny pinned GGUF, never the reference weights) the driver also
    runs the section 8.8 worker part (`exp001_replay.probe_worker`); without it the worker part is NOT_RUN. The
    holder is stopped before returning. A probe root is used once."""
    for word in FORBIDDEN_ARGV:
        if any(word in part for part in driver_argv(root, "probe", 1, python)):
            raise Refused("REPLAY_FORBIDDEN_PROCESS")
    checked = preconditions(root, code, base=base, production=production, runtime_source=runtime_source)
    if (root / "run/lifetimes").exists() or (root / "run/probe").exists():
        raise Refused("REPLAY_PROBE_ROOT_USED")
    immutable_json(root / "run/code.json", {"commit": checked["code_commit"]})
    if worker is not None:  # the section 8.8 worker part: a tiny pinned GGUF, never the reference weights
        immutable_json(root / "run/probe-worker.json", {"gguf": str(worker["gguf"]), "sha256": worker["sha256"]})
    managed = profile.get("managed_compute") or {}
    if any(managed.get(key) != value for key, value in PROFILE_KEYS.items()):
        raise Refused("REPLAY_PROFILE_KEYS_INVALID")
    prim = prim or Primitives()
    env = environment(root, code, profile)
    (root / "logs").mkdir(mode=0o700, exist_ok=True)
    lock = os.open(root / "run/launcher.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    before = stack_sha256()
    outer = None
    try:
        stale = root / "run/holder.pid"
        stale.unlink(missing_ok=True)
        outer = prim.popen(outer_holder_argv(root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, env=env)
        holder = private_holder(_wait_pid(stale), prim)
        (root / "pycache/driver-1").mkdir(parents=True, exist_ok=False)
        driver = prim.in_ns(holder, driver_argv(root, "probe", 1, python), env, root / "logs/replay-driver.log", root)
        status = driver.wait()
        path = root / "run/probe/1.json"
        record = json.loads(path.read_bytes()) if status == 0 and path.is_file() else None
        return {"state": "COMPLETE" if record else "INCOMPLETE", "driver_status": status, "probe": record,
                "holder_netns": prim.netns(holder), "launcher_netns": prim.netns("self"),
                "code_commit": checked["code_commit"],
                "workers": (record or {}).get("workers", "NOT_RUN") if worker is not None else "NOT_RUN"}
    finally:
        if outer is not None and hasattr(outer, "pid"):
            import signal

            try:
                # `setsid`: the holder's own process group. SIGKILL: `unshare --fork` ignores SIGTERM in its parent
                # (the host run waited 10 s on SIGTERM); the group holds nothing but `sleep infinity`.
                os.killpg(outer.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            outer.wait(timeout=10)
        if stack_sha256() != before:
            raise Refused("REPLAY_STACK_CHANGED")
        fcntl.flock(lock, fcntl.LOCK_UN)
        os.close(lock)


def main(argv=None) -> int:
    """The B7 host probe or a qualified, explicitly selected private replay stage."""
    import argparse

    import yaml

    cli = argparse.ArgumentParser(prog="exp001_replay_launcher")
    cli.add_argument("command", choices=("probe", "run"))
    cli.add_argument("--stage", choices=("m0", "seal", "stage-a", "stage-b", "result"))
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--code", type=Path, required=True)
    cli.add_argument("--worker-gguf", type=Path, help="section 8.8 worker part: a tiny GGUF (never the reference)")
    cli.add_argument("--worker-sha256")
    args = cli.parse_args(argv)
    if bool(args.worker_gguf) != bool(args.worker_sha256):
        raise SystemExit("REPLAY_PROBE_WORKER_PIN_REQUIRED:probe")
    root, code = args.root.resolve(), args.code.resolve()
    if args.command == "run":
        if not args.stage or args.worker_gguf is not None:
            cli.error("run requires --stage; worker probe arguments are probe-only")
        from ..lrtx.profile import load as load_profile

        profile = load_profile("cpu", code / "config/factory/profiles")
        outcome = launch_recorded(root, code, args.stage, profile)
        print(json.dumps({"state": outcome["state"], "lifetimes": len(outcome.get("lifetimes", [])),
                          "reason": outcome.get("reason"), "driver_status": outcome.get("driver_status")}, sort_keys=True))
        return 0 if outcome["state"] == "COMPLETE" else 3
    if args.stage:
        cli.error("--stage requires run")
    try:
        # review R2: the root is checked before anything is written under it
        preconditions(root, code)
        if (root / "run/lifetimes").exists() or (root / "run/probe").exists():
            raise Refused("REPLAY_PROBE_ROOT_USED")
    except Refused as exc:
        raise SystemExit(f"{exc.code}:probe") from None
    text = profile_patch((code / "config/factory/profiles/cpu.yaml").read_text(), root)
    from .durable import immutable_bytes

    immutable_bytes(root / "run/profile.yaml", text.encode())
    profile = {**yaml.safe_load(text), "_sha256": hashlib.sha256(text.encode()).hexdigest()}
    try:
        out = probe(root, code, profile, worker=None if args.worker_gguf is None else
                    {"gguf": args.worker_gguf.resolve(), "sha256": args.worker_sha256})
    except Refused as exc:
        raise SystemExit(f"{exc.code}:probe") from None
    print(json.dumps(out, sort_keys=True))
    return 0 if out["state"] == "COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
