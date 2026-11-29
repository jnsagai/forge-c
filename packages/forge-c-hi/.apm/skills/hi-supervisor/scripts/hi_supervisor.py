#!/usr/bin/env python3
"""hi-supervisor skill: the model-free supervisor of forge-c-hi conductor runs (owner 2026-11-29: "a supervisor with the
same features as the omniverse supervisor", "this must be a skill as well"). The Line Conductor of the Forge-C factory
(forge_factory.afo.line_conductor) carried to forge-c-hi projects.

Each cycle reads the line's records and writes the issues feed `forge-c/supervisor-issues/1` (the same contract, so the
plant floor's supervisor station shows it). Model-free: healthy cycles make no model call, and a socket guard blocks
every connection of this process except to the floor adapter's health port; blocked attempts are reported as
`supervisor.model_calls_healthy`. Summaries come from codes by fixed templates; no model or agent prose enters the feed.

Sources, read-only: each project's `.hi/runs/*/events.jsonl` and `summary.json`, `.hi/state.json`,
`.hi/active-role.json`, the stage work products (blocking open points), the pass output files next to the project, the
process table (a live conductor and its working folder), memory and disk, and the floor adapter's health.

Classes as in the factory: INFRA (usage limit, run killed, stall, stale role lock, host memory or disk, floor adapter),
FACTORY_DEFECT (conductor crash or error, write outside the scope), PRODUCT (a blocking open point only a person can
decide), MODEL_CONVERGENCE (findings or gate issues the model did not settle, returns used up), UNKNOWN (anything else,
never a guessed class).

Owner rule 2026-11-03, kept: retries are unlimited while each new run makes progress and every retry resumes from the
last good, accepted part (the conductor keeps accepted stages). An issue is one fingerprint on one lineage and stage;
the same stop again after a new pass without progress is a strike; more than 3 strikes stops the line (ESCALATED,
LINE_STOPPED, SAME_ISSUE_EXCEEDED_3). A product question is NEEDS_OWNER at once. Progress resolves an issue.

Modes: OBSERVE writes the feed and proposals only. ACT (supervisor mode PILOT) also executes rule proposals, and only
with a valid owner grant file (`grant.json` in the state folder: authorization_id, granted_by, decision, expires_at,
allowed_actions): restart the floor adapter, clear a stale role lock, and start the next pass after a usage limit has
reset (a probe of the role that hit it, at most every 15 minutes), after a killed run once memory is free, or after a
stop the next pass may settle. It never edits inputs, product decisions, answers or the package, never pushes, and
never acts on PRODUCT, FACTORY_DEFECT, UNKNOWN or an escalated issue.

The state folder (feed, journal, grant) lies outside the projects: the conductor's scope gate would count any file
the supervisor writes inside a project during a role call as a write outside the role's scope.

    python3 <skill>/scripts/hi_supervisor.py --project NAME=/path --state DIR [--interval 60] [--mode ACT] [--once]
        [--floor-port N] [--launch-env KEY=VALUE]
    python3 <skill>/scripts/hi_supervisor.py ack SUP-0123456789 --by owner --note "seen" --state DIR
"""
from __future__ import annotations

import argparse
import calendar
import fcntl
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

SCHEMA_ID = "forge-c/supervisor-issues/1"
SCHEMA_PATH = next((p for p in (Path(__file__).resolve().parents[1] / "references" / "supervisor-issues.schema.json",
                                 Path(__file__).with_name("supervisor-issues.schema.json")) if p.is_file()),
                   Path(__file__).with_name("supervisor-issues.schema.json"))
SKILL_ROOTS = (".claude", ".agents", ".github", ".cursor", ".kiro", ".gemini", ".opencode", ".windsurf")
LINE = "hi"
UNIT = os.environ.get("HI_SUPERVISOR_UNIT", "hi-supervisor")
STRIKE_LIMIT = 3
STRIKE_RULE = "same issue > 3 times stops the line"
RESOLVED_KEEP_S = 7 * 86400
PHASE = {"sw-req": "SWE.1", "sw-arch": "SWE.2", "sw-design": "SWE.3", "unit-verif": "SWE.4", "sw-integ": "SWE.5",
         "sw-qual": "SWE.6"}  # system stages have no SWE phase: "-"
USAGE_LIMIT = re.compile(r"(?:hit|reached|exceeded) (?:your|the) [^\n]{0,40}limit|usage limit|rate limit|quota exceeded",
                         re.I)
STALL_S = 5400 + 900          # a role call longer than the conductor's own timeout plus margin: the conductor hangs
LOCK_GRACE_S = 120
MEM_MIN_GB = 4.0              # below: HOST_MEMORY_LOW
MEM_LAUNCH_GB = 6.0           # a pass starts only with this much available
DISK_MIN_GB = 10.0
PROBE_EVERY_S = 900
LAUNCH_COOLDOWN_S = 600
BUDGETS = {"guard_infra_recoveries_per_hour_host": 6, "guard_infra_cooldown_s": LAUNCH_COOLDOWN_S,
           "guard_probe_interval_s": PROBE_EVERY_S}
PROPOSAL = {  # code -> strategy (RULE proposals)
    "USAGE_LIMIT": "RESUME_AFTER_LIMIT_RESET", "API_CREDIT_EXHAUSTED": "OWNER_ADD_CREDIT_OR_SWITCH_ACCESS", "RUN_KILLED": "RESUME_WHEN_MEMORY_FREE",
    "RUN_STALLED": "STOP_AND_RESUME", "STALE_ROLE_LOCK": "CLEAR_ROLE_LOCK", "FLOOR_ADAPTER_DOWN": "RESTART_FLOOR_ADAPTER",
    "HOST_MEMORY_LOW": "WAIT_FOR_MEMORY", "DISK_LOW": "FREE_DISK", "HARNESS_FAILED": "RESUME_NEXT_PASS",
    "BLOCKED_FINDINGS": "RESUME_NEXT_PASS", "GATE_ISSUES_REMAIN": "RESUME_NEXT_PASS", "RETURNS_USED_UP": "RESUME_NEXT_PASS",
    "OPEN_POINT_NEEDS_OWNER": "OWNER_PRODUCT_DECISION", "SCOPE_VIOLATION": "FIX_PACKAGE", "CONDUCTOR_CRASH": "FIX_PACKAGE",
    "CONDUCTOR_ERROR": "FIX_PACKAGE", "BLOCKED_UNCLASSIFIED": "OWNER_REVIEW", "DECIDED_RESUME": "RESUME_NEXT_PASS"}
SUMMARY = {
    "USAGE_LIMIT": "{stage}: the {role} account reached its usage limit ({model}); the next pass resumes after the reset",
    "API_CREDIT_EXHAUSTED": "{stage}: the API credit of the {role} binding is used up ({model}); add credit or switch the role to account access",
    "RUN_KILLED": "{stage}: the pass ended without a result (killed); resume when memory is free",
    "RUN_STALLED": "{stage}: no conductor event for {mins} min while {role} runs",
    "STALE_ROLE_LOCK": "role lock {role} in {stage} left with no conductor running",
    "FLOOR_ADAPTER_DOWN": "the floor adapter does not answer its health check",
    "HOST_MEMORY_LOW": "host memory available {gb} GB, below {min} GB",
    "DISK_LOW": "data disk free {gb} GB, below {min} GB",
    "HARNESS_FAILED": "{stage}: the {role} harness failed ({model})",
    "BLOCKED_FINDINGS": "{stage}: BLOCKED with open blocking findings {detail}",
    "GATE_ISSUES_REMAIN": "{stage}: BLOCKED, deterministic gate issues remain after the fix rounds",
    "RETURNS_USED_UP": "{stage}: BLOCKED, points returned to {detail}; the next pass resumes there",
    "OPEN_POINT_NEEDS_OWNER": "{stage}: needs a decision by a person on {detail}",
    "DECIDED_RESUME": "{stage}: {detail} answered or inputs changed after the pass; the next pass takes them up",
    "SCOPE_VIOLATION": "{stage}: a role wrote outside its write scope",
    "CONDUCTOR_CRASH": "{stage}: the conductor stopped with a Python exception",
    "CONDUCTOR_ERROR": "the conductor refused to start (configuration error)",
    "BLOCKED_UNCLASSIFIED": "{stage}: BLOCKED for a reason no rule classifies"}
CLASS = {"USAGE_LIMIT": "INFRA", "API_CREDIT_EXHAUSTED": "INFRA", "RUN_KILLED": "INFRA", "RUN_STALLED": "INFRA", "STALE_ROLE_LOCK": "INFRA",
         "FLOOR_ADAPTER_DOWN": "INFRA", "HOST_MEMORY_LOW": "INFRA", "DISK_LOW": "INFRA", "HARNESS_FAILED": "INFRA",
         "BLOCKED_FINDINGS": "MODEL_CONVERGENCE", "GATE_ISSUES_REMAIN": "MODEL_CONVERGENCE",
         "RETURNS_USED_UP": "MODEL_CONVERGENCE", "OPEN_POINT_NEEDS_OWNER": "PRODUCT", "DECIDED_RESUME": "PRODUCT", "SCOPE_VIOLATION": "FACTORY_DEFECT",
         "CONDUCTOR_CRASH": "FACTORY_DEFECT", "CONDUCTOR_ERROR": "FACTORY_DEFECT", "BLOCKED_UNCLASSIFIED": "UNKNOWN"}
ACTABLE = {"RESUME_AFTER_LIMIT_RESET", "RESUME_WHEN_MEMORY_FREE", "RESUME_NEXT_PASS", "CLEAR_ROLE_LOCK",
           "RESTART_FLOOR_ADAPTER"}
_SAFE = re.compile(r"[^A-Za-z0-9 _.:;,/()+=#@<>-]+")


def utc(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def ts(s) -> float | None:
    try:
        return calendar.timegm(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")) if s else None
    except ValueError:
        return None


def load(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def atomic_write(p: Path, data: dict) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def append_jsonl(p: Path, rec: dict) -> None:
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")


def h(*parts, n: int = 24) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:n]


def text(template: str, **kw) -> str:
    return _SAFE.sub(" ", template.format(**{k: ("-" if v is None else v) for k, v in kw.items()}))[:240].strip() or "-"


def token(s, default="-") -> str:
    s = re.sub(r"[^A-Za-z0-9_.:@/+-]", "-", str(s or ""))[:128].lstrip("_.:@/+-")
    return s or default


# ------------------------------------------------------------------ zero model calls on healthy cycles
GUARD = {"blocked": 0, "allowed": set()}
_REAL_CONNECT = socket.socket.connect


def install_guard(allowed_ports: set[int]) -> None:
    """Every connection of this process is refused except to loopback on the allowed ports (the floor adapter)."""
    GUARD["allowed"] = set(allowed_ports)

    def connect(self, address):
        host, port = (address[0], address[1]) if isinstance(address, tuple) and len(address) >= 2 else (None, None)
        if host in ("127.0.0.1", "::1", "localhost") and port in GUARD["allowed"]:
            return _REAL_CONNECT(self, address)
        GUARD["blocked"] += 1
        raise PermissionError("hi_supervisor: model-free supervisor, connection refused by its guard")

    socket.socket.connect = connect


# ------------------------------------------------------------------ observation
def conductor_pids(root: Path) -> list[int]:
    """Live conductor processes whose working folder is the project (not the shell that started them)."""
    out = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().split(b"\0")
            if not any(c.endswith(b"conduct.py") for c in cmd) or not cmd[0].split(b"/")[-1].startswith(b"python"):
                continue
            if Path(os.readlink(d / "cwd")).resolve() == root.resolve():
                out.append(int(d.name))
        except (OSError, ValueError):
            continue
    return sorted(out)


def mem_available_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return round(int(line.split()[1]) / 1048576, 1)
    except OSError:
        pass
    return 0.0


def disk_free_gb(p: Path) -> float:
    try:
        return round(shutil.disk_usage(p).free / 1e9, 1)
    except OSError:
        return 0.0


def health_ok(port: int | None) -> bool:
    if not port:
        return True
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"GET /health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
            return b" 200 " in s.recv(64)
    except OSError:
        return False


def events(run_dir: Path) -> list[dict]:
    out = []
    try:
        for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return out


def blocking_people_points(root: Path, stage: str) -> list[str]:
    """Blocking open points of a stage that no earlier stage can settle (returned_to empty): a person decides."""
    from_files = []
    for wp in sorted((root / "hi" / stage).glob("*.json")):
        doc = load(wp, {})
        if isinstance(doc, dict) and isinstance(doc.get("open_points"), list):
            from_files += [o.get("id") for o in doc["open_points"]
                           if isinstance(o, dict) and o.get("blocks") and not o.get("returned_to") and o.get("id")]
    return sorted(set(from_files))


def observe_run(tag: str, root: Path, run_dir: Path, alive: bool, now: float) -> dict:
    """One run (pass): its state and, when it stopped, the classified stop."""
    ev = events(run_dir)
    summ = load(run_dir / "summary.json")
    started = ts(ev[0].get("ts")) if ev else None
    last = ts(ev[-1].get("ts")) if ev else None
    stage = next((e.get("stage") for e in reversed(ev) if e.get("stage")), "-")
    rec = {"lineage": tag, "wo": run_dir.name, "stage": stage, "started": started, "last": last, "stop": None}
    if alive:
        rec["state"] = "RUNNING"
        lock = load(root / ".hi" / "active-role.json", {}) or {}
        since = ts(lock.get("set_utc")) or last or now
        if now - max(since, last or 0) > STALL_S:
            rec["stop"] = {"code": "RUN_STALLED", "stage": lock.get("stage") or stage, "role": lock.get("role"),
                           "detail": lock.get("role"), "mins": round((now - since) / 60)}
        return rec
    rec["state"] = "ENDED" if summ else "KILLED"
    if summ and summ.get("status") in ("DONE", "DONE_WITH_GAPS"):
        rec["done"] = summ.get("status")
        return rec
    if summ and summ.get("status") == "ERROR":
        rec["stop"] = {"code": "CONDUCTOR_ERROR", "stage": "-", "detail": None}
        return rec
    if not summ:
        err = (root.parent / f"{root.name}.{pass_name(root, run_dir)}.err") if pass_name(root, run_dir) else None
        tb = err is not None and err.is_file() and "Traceback" in err.read_text(errors="replace")[-20000:]
        rec["stop"] = {"code": "CONDUCTOR_CRASH" if tb else "RUN_KILLED", "stage": stage, "detail": None}
        return rec
    end = next((e for e in reversed(ev) if e.get("step") == "stage-end" and e.get("outcome") == "BLOCKED"), {})
    stage = end.get("stage") or stage
    reason = next((s.get("reason") or "" for s in summ.get("stages", []) if s.get("outcome") == "BLOCKED"), "")
    role_ev = next((e for e in reversed(ev) if e.get("step") == "role"), {})
    lim = next((e for e in reversed(ev) if e.get("step") == "role" and e.get("cause") == "usage-limit"), None)
    credit = next((e for e in reversed(ev) if e.get("step") == "role" and e.get("cause") == "api-credit-exhausted"), None)
    if credit or "API credit is used up" in reason:
        e = credit or role_ev
        rec["stop"] = {"code": "API_CREDIT_EXHAUSTED", "stage": e.get("stage") or stage, "role": e.get("role"),
                       "model": e.get("model"), "detail": f"{e.get('role')}:{e.get('model')}"}
    elif lim or USAGE_LIMIT.search(reason):
        e = lim or role_ev
        rec["stop"] = {"code": "USAGE_LIMIT", "stage": e.get("stage") or stage, "role": e.get("role"),
                       "model": e.get("model"), "detail": f"{e.get('role')}:{e.get('model')}"}
    elif "harness failed" in reason:
        rec["stop"] = {"code": "HARNESS_FAILED", "stage": stage, "role": role_ev.get("role"),
                       "model": role_ev.get("model"), "detail": role_ev.get("role")}
    elif "outside its write scope" in reason:
        rec["stop"] = {"code": "SCOPE_VIOLATION", "stage": stage, "detail": None}
    else:
        people = blocking_people_points(root, stage) if "open points" in reason else []
        answered = {a.get("open_point") for a in (load(root / ".hi" / "answers.json", {}) or {}).get("answers", [])
                    if a.get("stage") == stage}
        inputs_newer = any(f.stat().st_mtime > (last or 0) for f in (root / "needs").glob("*") if f.is_file())
        if people and (inputs_newer or set(people) <= answered):
            rec["stop"] = {"code": "DECIDED_RESUME", "stage": stage, "detail": ",".join(people[:6])}
            return rec
        returned = [e for e in ev if e.get("step") == "returned" and e.get("stage") == stage]
        if people:
            rec["stop"] = {"code": "OPEN_POINT_NEEDS_OWNER", "stage": stage, "detail": ",".join(people[:6])}
        elif "returned as" in reason or (returned and returned[-1] is ev[-1]):
            to = re.search(r"to ([a-z-]+)", reason)
            rec["stop"] = {"code": "RETURNS_USED_UP", "stage": stage, "detail": to.group(1) if to else "-"}
        elif "returned" in reason or "open points" in reason:
            rec["stop"] = {"code": "RETURNS_USED_UP", "stage": stage, "detail": "an earlier stage"}
        elif "deterministic gate issues remain" in reason:
            rec["stop"] = {"code": "GATE_ISSUES_REMAIN", "stage": stage, "detail": None}
        elif "findings" in reason:
            ids = re.findall(r"F-[A-Za-z0-9-]+", reason)
            rec["stop"] = {"code": "BLOCKED_FINDINGS", "stage": stage, "detail": ",".join(ids[:4]) or "-"}
        else:
            rec["stop"] = {"code": "BLOCKED_UNCLASSIFIED", "stage": stage, "detail": None}
    return rec


def pass_name(root: Path, run_dir: Path) -> str | None:
    """The pass output file (`<project>.passN.out`) whose summary names this run, else None."""
    for out in sorted(root.parent.glob(f"{root.name}.pass*.out")):
        try:
            if run_dir.name in out.read_text(errors="replace")[-4000:]:
                return out.name[len(root.name) + 1:-4]
        except OSError:
            continue
    return None


def furthest(root: Path, stages: list[str]) -> tuple[int, dict]:
    st = (load(root / ".hi" / "state.json", {}) or {}).get("stages", {})
    n, best = -1, {}
    for i, s in enumerate(stages):
        o = (st.get(s) or {}).get("outcome") or ""
        if o.startswith("ACCEPTED"):
            n, best = i, {"stage": s, "run_id": (st.get(s) or {}).get("run_id"), "utc": (st.get(s) or {}).get("utc")}
        else:
            break
    return n, best


# ------------------------------------------------------------------ the supervisor
class Supervisor:
    def __init__(self, projects: list[tuple[str, Path]], state: Path, *, mode: str = "OBSERVE",
                 floor_port: int | None = None, launch_env: dict | None = None, dry_run: bool = False,
                 floor_unit: str | None = None):
        self.projects = projects
        self.state = state
        self.state.mkdir(parents=True, exist_ok=True)
        self.mode = mode
        self.floor_port = floor_port
        self.launch_env = launch_env or {}
        self.dry_run = dry_run
        self.floor_unit = floor_unit
        for _, root in projects:
            if self.state.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"the state folder {state} lies inside the project {root}; keep it outside")
        self.cycle = 0
        self.mem = load(self.state / "memory.json", {}) or {}  # strikes, probes, launches (persisted)
        self.validator = None
        try:
            import jsonschema  # noqa: PLC0415
            self.validator = jsonschema.Draft202012Validator(json.loads(SCHEMA_PATH.read_text()))
        except Exception:  # noqa: BLE001 - without a validator the feed is still written; the floor validates it
            self.validator = None

    # .................................................................. grant
    def grant(self, now: float) -> dict:
        g = load(self.state / "grant.json")
        if self.mode != "ACT":
            return {"ok": False, "code": "OBSERVE_MODE", "g": None}
        if not isinstance(g, dict) or g.get("granted_by") != "owner" or not g.get("authorization_id"):
            return {"ok": False, "code": "NO_OWNER_GRANT", "g": None}
        if (ts(g.get("expires_at")) or 0) < now:
            return {"ok": False, "code": "GRANT_EXPIRED", "g": g}
        return {"ok": True, "code": "GRANT_VALID", "g": g}

    # .................................................................. one cycle
    def run_cycle(self, now: float | None = None) -> dict:
        now = now or time.time()
        blocked_before = GUARD["blocked"]
        obs, lineages, progress, actions = [], [], [], []
        stages_all = ["sys-req", "sys-arch", "sw-req", "sw-arch", "sw-design", "unit-verif", "sw-integ", "sw-qual",
                      "sys-integ", "sys-qual"]
        for tag, root in self.projects:
            stages = (load(root / ".hi" / "project.json", {}) or {}).get("stages") or stages_all
            runs = sorted((root / ".hi" / "runs").glob("*/events.jsonl"), key=lambda p: p.parent.name)
            alive = bool(conductor_pids(root))
            recs = [observe_run(tag, root, r.parent, alive and r == runs[-1], now) for r in runs[-12:]]
            n, best = furthest(root, stages)
            self.track(tag, recs, n, now)
            lock = load(root / ".hi" / "active-role.json")
            if lock and not alive and now - (ts(lock.get("set_utc")) or now) > LOCK_GRACE_S:
                obs.append({"lineage": tag, "wo": recs[-1]["wo"] if recs else None, "now": True,
                            "stop": {"code": "STALE_ROLE_LOCK", "stage": lock.get("stage") or "-",
                                     "role": lock.get("role"), "detail": lock.get("stage")}})
            if recs and recs[-1].get("stop"):
                obs.append(recs[-1])
            last_soft = next((s for s in reversed(stages) if s in PHASE and stages.index(s) <= n), None)
            if last_soft:
                st = ((load(root / ".hi" / "state.json", {}) or {}).get("stages") or {}).get(last_soft) or {}
                progress.append({"lineage": tag, "phase": PHASE[last_soft], "wo": token(st.get("run_id")),
                                 "at": st.get("utc") if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", str(st.get("utc")))
                                 else None, "ref": f"hi/{last_soft}"})
            lineages.append({"tag": tag, "root": root, "alive": alive, "recs": recs, "n": n, "stages": stages,
                             "best": best})
        mem, disk = mem_available_gb(), disk_free_gb(self.projects[0][1] if self.projects else Path("/"))
        if mem < MEM_MIN_GB:
            obs.append({"lineage": "host", "wo": None, "now": True,
                        "stop": {"code": "HOST_MEMORY_LOW", "stage": "-", "gb": mem, "min": MEM_MIN_GB, "detail": None}})
        if disk < DISK_MIN_GB:
            obs.append({"lineage": "host", "wo": None, "now": True,
                        "stop": {"code": "DISK_LOW", "stage": "-", "gb": disk, "min": DISK_MIN_GB, "detail": None}})
        if not health_ok(self.floor_port):
            obs.append({"lineage": "floor", "wo": None, "now": True,
                        "stop": {"code": "FLOOR_ADAPTER_DOWN", "stage": "-", "detail": None}})
        prev = load(self.state / "issues.json", {}) or {}
        issues, journal = self.merge(prev.get("issues", []), obs, lineages, now)
        gr = self.grant(now)
        if gr["ok"]:
            actions = self.act(issues, lineages, mem, now)
        feed = {
            "schema": SCHEMA_ID, "generated_at": utc(now),
            "supervisor": {"unit": UNIT, "pid": os.getpid(), "mode": "PILOT" if gr["ok"] else "OBSERVE",
                           "cycle": self.cycle, "heartbeat_age_s": 0,
                           "model_calls_healthy": GUARD["blocked"] - blocked_before},
            "budgets": {"guard_infra_recoveries_per_hour_host": {
                            "used": len([a for a in self.mem.get("launch_log", []) if now - a < 3600]),
                            "limit": BUDGETS["guard_infra_recoveries_per_hour_host"]},
                        "guard_infra_cooldown_s": {"used": min(LAUNCH_COOLDOWN_S, round(now - max(
                            self.mem.get("launch_log", [0]) or [0]))), "limit": LAUNCH_COOLDOWN_S},
                        "guard_probe_interval_s": {"used": min(PROBE_EVERY_S, round(now - self.mem.get("probe_at", 0))),
                                                   "limit": PROBE_EVERY_S}},
            "issues": issues, "progress": progress,
            "placement": self.placement(gr, lineages, issues, actions, disk),
        }
        errs = sorted(e.message[:120] for e in self.validator.iter_errors(feed)) if self.validator else []
        if errs:
            raise ValueError("SUPERVISOR_FEED_INVALID: " + "; ".join(errs[:3]))
        with self.locked():
            atomic_write(self.state / "issues.json", feed)
            for ev, i in journal:
                append_jsonl(self.state / "issues.jsonl", {"at": utc(now), "event": ev, "issue": i})
            for a in actions:
                append_jsonl(self.state / "actions.jsonl", dict(a, at=utc(now)))
            atomic_write(self.state / "memory.json", self.mem)
        self.cycle += 1
        atomic_write(self.state / "heartbeat.json", {"ts": utc(now), "epoch": now, "pid": os.getpid(), "ok": True})
        return feed

    def locked(self):
        class _L:
            def __init__(s, p):
                s.p = p

            def __enter__(s):
                s.f = open(s.p, "w")
                fcntl.flock(s.f, fcntl.LOCK_EX)

            def __exit__(s, *a):
                fcntl.flock(s.f, fcntl.LOCK_UN)
                s.f.close()
        return _L(self.state / "feed.lock")

    # .................................................................. strikes and progress
    def track(self, tag: str, recs: list[dict], n: int, now: float) -> None:
        """Strikes per fingerprint: each ended pass whose stop has the fingerprint of the previous ended pass, with no
        further accepted stage in between, adds one; anything else is progress."""
        t = self.mem.setdefault("lineages", {}).setdefault(tag, {"seen": [], "chain": None, "count": 0, "n": -1})
        for r in recs:
            if r["state"] == "RUNNING" or r["wo"] in t["seen"]:
                continue
            t["seen"] = (t["seen"] + [r["wo"]])[-50:]
            fp = self.fingerprint(tag, r["stop"]) if r.get("stop") else None
            if fp and fp == t["chain"] and n <= t["n"]:
                t["count"] += 1
            else:
                t["chain"], t["count"] = fp, 1 if fp else 0
            t["n"] = max(t["n"], n)

    def fingerprint(self, lineage: str, stop: dict) -> str:
        return "sup1-" + h(LINE, lineage, CLASS[stop["code"]], stop["code"], stop.get("stage"), stop.get("detail"))

    # .................................................................. issues
    def merge(self, prev: list[dict], obs: list[dict], lineages: list[dict], now: float) -> tuple[list[dict], list]:
        by_fp = {i["fingerprint"]: i for i in prev}
        acks = {}
        if (self.state / "acks.jsonl").is_file():
            for line in (self.state / "acks.jsonl").read_text().splitlines():
                try:
                    a = json.loads(line)
                    acks[a["issue_id"]] = a
                except (ValueError, KeyError):
                    continue
        live, journal = set(), []
        for o in obs:
            stop, lineage = o["stop"], o["lineage"]
            fp = self.fingerprint(lineage, stop)
            live.add(fp)
            code, cls = stop["code"], CLASS[stop["code"]]
            t = (self.mem.get("lineages") or {}).get(lineage, {})
            used = t.get("count", 1) if t.get("chain") == fp else 1
            phase = PHASE.get(stop.get("stage"), "-")
            issue_id = "SUP-" + h(fp, n=10)
            i = by_fp.get(fp) or {"issue_id": issue_id, "line": LINE, "lineage": token(lineage), "class": cls,
                                  "fingerprint": fp, "error_code": code, "opened_at": utc(now), "resolved_at": None,
                                  "escalation": {"level": "FLOOR", "at": None, "acknowledged": False}}
            before = json.dumps({k: i.get(k) for k in ("status", "attempts", "escalation", "wo")}, sort_keys=True)
            i.update(wo=token(o.get("wo")) if o.get("wo") else None, phase=phase, fabro_run_id=None,
                     summary=text(SUMMARY[code], stage=stop.get("stage"), role=stop.get("role"),
                                  model=stop.get("model"), detail=stop.get("detail"), mins=stop.get("mins"),
                                  gb=stop.get("gb"), min=stop.get("min")),
                     evidence=[{"kind": "launch_log", "ref": f".hi/runs/{o['wo']}/events.jsonl"}] if o.get("wo") else [],
                     attempts={"used": used, "limit": STRIKE_LIMIT, "rule": STRIKE_RULE}, updated_at=utc(now),
                     resolved_at=None)
            strategy = PROPOSAL[code]
            i["proposals"] = [{"proposal_id": "SUPP-" + h(fp, strategy, n=12), "source": "RULE", "strategy": strategy,
                               "status": "PROPOSED", "rank": 1, "reason_codes": [code],
                               "cre_decision_ref": None, **({"args": {"phase": phase}} if phase != "-" else {})}]
            if code == "OPEN_POINT_NEEDS_OWNER":
                i["status"], esc = "ESCALATED", ("NEEDS_OWNER", "OWNER_DECISION_REQUIRED")
            elif code == "API_CREDIT_EXHAUSTED":   # only the owner pays or flips the access switch
                i["status"], esc = "ESCALATED", ("NEEDS_OWNER", "OWNER_DECISION_REQUIRED")
            elif used > STRIKE_LIMIT:
                i["status"], esc = "ESCALATED", ("LINE_STOPPED", "SAME_ISSUE_EXCEEDED_3")
            elif cls in ("FACTORY_DEFECT", "UNKNOWN"):
                i["status"], esc = "ESCALATED", ("NEEDS_OWNER", f"{cls}_NEEDS_A_FIX")
            else:
                i["status"], esc = ("RECOVERING" if strategy in ACTABLE else "OPEN"), ("FLOOR", None)
            e = i["escalation"]
            if e.get("level") != esc[0]:
                e.update(level=esc[0], at=utc(now) if esc[0] != "FLOOR" else None, reason=esc[1])
            if i["issue_id"] in acks:
                a = acks[i["issue_id"]]
                e.update(acknowledged=True, acknowledged_at=a.get("at"), acknowledged_by=token(a.get("by")),
                         ack_ref=token(a.get("event_id")))
            by_fp[fp] = i
            after = json.dumps({k: i.get(k) for k in ("status", "attempts", "escalation", "wo")}, sort_keys=True)
            if fp not in {p["fingerprint"] for p in prev}:
                journal.append(("OPENED", i))
            elif after != before:
                journal.append(("ESCALATED" if i["status"] == "ESCALATED" else "UPDATED", i))
        out = []
        for fp, i in by_fp.items():
            if fp not in live and i["status"] != "RESOLVED":
                i.update(status="RESOLVED", resolved_at=utc(now), updated_at=utc(now))
                for p in i["proposals"]:
                    p["status"] = "SUPERSEDED"
                journal.append(("RESOLVED", i))
            if i["status"] == "RESOLVED" and now - (ts(i.get("resolved_at")) or now) > RESOLVED_KEEP_S:
                continue
            out.append(i)
        return sorted(out, key=lambda i: i["opened_at"]), journal

    # .................................................................. acting (owner grant only)
    def act(self, issues: list[dict], lineages: list[dict], mem: float, now: float) -> list[dict]:
        acts = []
        open_ = [i for i in issues if i["status"] in ("RECOVERING", "OPEN")]
        for i in open_:
            if (i["error_code"] == "FLOOR_ADAPTER_DOWN" and self.floor_unit
                    and now - self.mem.get("floor_restart_at", 0) > LAUNCH_COOLDOWN_S):
                self.mem["floor_restart_at"] = now
                ok = self.dry_run or subprocess.run(["systemctl", "--user", "restart", self.floor_unit],
                                                    capture_output=True).returncode == 0
                acts.append(self.action("RESTART_FLOOR_ADAPTER", None, "floor", None, ok, i["error_code"]))
        for ln in lineages:
            tag, root = ln["tag"], ln["root"]
            mine = [i for i in issues if i["lineage"] == token(tag) and i["status"] != "RESOLVED"]
            if any(i["status"] == "ESCALATED" for i in mine) or ln["alive"]:
                continue
            lock = root / ".hi" / "active-role.json"
            if any(i["error_code"] == "STALE_ROLE_LOCK" for i in mine) and lock.is_file():
                if not self.dry_run:
                    lock.unlink(missing_ok=True)
                acts.append(self.action("CLEAR_ROLE_LOCK", None, tag, None, True, "STALE_ROLE_LOCK"))
            stop = next((i for i in mine if i["proposals"][0]["strategy"] in
                         ("RESUME_AFTER_LIMIT_RESET", "RESUME_WHEN_MEMORY_FREE", "RESUME_NEXT_PASS")), None)
            done = ln["recs"] and ln["recs"][-1].get("done")
            if not stop or done:
                continue
            log = [a for a in self.mem.get("launch_log", []) if now - a < 3600]
            if log and now - max(log) < LAUNCH_COOLDOWN_S:
                continue
            if len(log) >= BUDGETS["guard_infra_recoveries_per_hour_host"]:
                continue
            if mem < MEM_LAUNCH_GB:
                acts.append(self.action("WAIT_FOR_MEMORY", None, tag, stop["wo"], False, f"MEM_{mem}GB"))
                continue
            if stop["error_code"] == "USAGE_LIMIT":
                if now - self.mem.get("probe_at", 0) < PROBE_EVERY_S:
                    continue
                self.mem["probe_at"] = now
                role = (ln["recs"][-1].get("stop") or {}).get("role") or "author"
                ok, code = self.probe(root, role)
                acts.append(self.action("PROBE_LIMIT", None, tag, stop["wo"], ok, code))
                if not ok:
                    continue
            ok, detail = self.launch(root)
            if ok:
                self.mem["launch_log"] = log + [now]
            acts.append(self.action("START_NEXT_PASS", "RETRY_INFRA" if stop["class"] == "INFRA" else "RETRY",
                                    tag, stop["wo"], ok, detail))
        return acts

    def action(self, action, kind, lineage, wo, ok, detail) -> dict:
        return {"action": action, "kind": kind, "lineage": token(lineage) if lineage else None,
                "wo": token(wo) if wo else None, "outcome": "DONE" if ok else "NOT_DONE",
                "detail": re.sub(r"[^A-Za-z0-9_.:/=-]", "_", str(detail))[:160] if detail else None}

    def probe(self, root: Path, role: str) -> tuple[bool, str]:
        """One short call through the role's binding as the conductor would make it (an unhealthy cycle only)."""
        if self.dry_run:
            return True, "DRY_RUN"
        sys.path.insert(0, str(root / ".claude/skills/hi-conductor/scripts"))
        try:
            import importlib  # noqa: PLC0415
            conduct = importlib.import_module("conduct")
            c = conduct.Conductor(root, dry_run=True)
            binding, add, drop, _ = c.binding_for(role)
        except Exception as exc:  # noqa: BLE001
            return False, f"PROBE_SETUP_{exc.__class__.__name__}"
        finally:
            sys.path.pop(0)
        env = dict(os.environ, **add)
        for k in drop:
            env.pop(k, None)
        try:
            p = subprocess.run(binding["command"], input="Reply with the single word OK.", text=True,
                               capture_output=True, timeout=300, env=env, cwd=str(self.state))
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"PROBE_{exc.__class__.__name__}"
        tail = (p.stdout or "")[-400:] + (p.stderr or "")[-400:]
        if p.returncode == 0 and not USAGE_LIMIT.search(tail):
            return True, "LIMIT_RESET"
        return False, "STILL_LIMITED" if USAGE_LIMIT.search(tail) else f"PROBE_EXIT_{p.returncode}"

    def launch(self, root: Path) -> tuple[bool, str]:
        """The next pass, as the owner's runs start it: a clean project (an interrupted pass's files are committed
        first, as found), the conductor from the first stage, output in `<project>.passN.out/.err`. Detached through a
        transient user unit so that it outlives the supervisor."""
        n = 1 + max([int(m.group(1)) for p in root.parent.glob(f"{root.name}.pass*.out")
                     if (m := re.search(r"\.pass(\d+)\.out$", p.name))] or [0])
        if self.dry_run:
            return True, f"DRY_RUN_PASS_{n}"
        g = ["git", "-C", str(root), "-c", "user.name=forge-c-hi", "-c", "user.email=demo@example.invalid"]
        if subprocess.run(["git", "-C", str(root), "status", "--short"], capture_output=True, text=True).stdout.strip():
            subprocess.run(g[:3] + ["add", "-A"], capture_output=True)
            r = subprocess.run(g + ["commit", "-qm", f"state before pass {n}, committed as found by the hi supervisor "
                                    "(an interrupted pass, not a verdict)"], capture_output=True)
            if r.returncode:
                return False, "COMMIT_FAILED"
        out, err = root.parent / f"{root.name}.pass{n}.out", root.parent / f"{root.name}.pass{n}.err"
        conduct = next((f"{d}/skills/hi-conductor/scripts/conduct.py" for d in SKILL_ROOTS
                        if (root / d / "skills/hi-conductor/scripts/conduct.py").is_file()), None)
        if not conduct:
            return False, "CONDUCTOR_NOT_INSTALLED"
        stages = (load(root / ".hi" / "project.json", {}) or {}).get("stages") or ["sys-req"]
        inner = (f"exec python3 {conduct} --stage {stages[0]} --until {stages[-1]} --timeout 5400 "
                 f"> '{out}' 2> '{err}'")
        if shutil.which("systemd-run"):   # detached in a transient user unit: it outlives the supervisor
            cmd = ["systemd-run", "--user", "--unit", f"hi-pass-{root.name}-{n}", "--collect",
                   f"--working-directory={root}", *[f"--setenv={k}={v}" for k, v in self.launch_env.items()],
                   "/bin/sh", "-c", inner]
            r = subprocess.run(cmd, capture_output=True, text=True)
            return r.returncode == 0, f"PASS_{n}" if r.returncode == 0 else "SYSTEMD_RUN_FAILED"
        try:
            subprocess.Popen(["/bin/sh", "-c", inner], cwd=root, env=dict(os.environ, **self.launch_env),
                             start_new_session=True, stdin=subprocess.DEVNULL)
        except OSError:
            return False, "LAUNCH_FAILED"
        return True, f"PASS_{n}"

    # .................................................................. placement block
    def placement(self, gr: dict, lineages: list[dict], issues: list[dict], actions: list[dict], disk: float) -> dict:
        g = gr.get("g") or {}
        lin = []
        for ln in lineages:
            tag = token(ln["tag"])
            t = (self.mem.get("lineages") or {}).get(ln["tag"], {})
            esc = next((i for i in issues if i["lineage"] == tag and i["status"] == "ESCALATED"), None)
            cur = next((i for i in issues if i["lineage"] == tag and i["status"] in ("RECOVERING", "OPEN")), None)
            last = ln["recs"][-1] if ln["recs"] else {}
            state = ("RUNNING" if ln["alive"] else "ESCALATED" if esc else "DONE" if last.get("done")
                     else "WAITING" if cur else "PARKED")
            best_stage = ln["best"].get("stage")
            lin.append({"lineage": tag, "tag": tag, "example": token(ln["root"].name), "state": state,
                        "reason": (esc or cur or {}).get("error_code"),
                        "phase": PHASE.get(last.get("stage")), "priority": 50, "revision": None,
                        "wo": token(last.get("wo")) if last.get("wo") else None, "fabro_run_id": None,
                        "last_good": ({"phase": PHASE.get(best_stage), "wo": token(ln["best"].get("run_id"))}
                                      if best_stage in PHASE else None),
                        "strikes": {"count": t.get("count", 0), "limit": STRIKE_LIMIT,
                                    "fingerprint": t.get("chain"), "class": (esc or cur or {}).get("class"),
                                    "code": (esc or cur or {}).get("error_code")},
                        "provided_from": None, "next": None})
        return {"mode": "ACTING" if gr["ok"] and not self.dry_run else "DRY_RUN" if gr["ok"] else "OBSERVING",
                "authorization": {"authorization_id": token(g.get("authorization_id")) if g.get("authorization_id")
                                  else None, "code": gr["code"],
                                  "expires_at": g.get("expires_at") if g.get("expires_at") else None,
                                  "policy_sha256": hashlib.sha256(json.dumps(g, sort_keys=True).encode()).hexdigest()
                                  if g else None},
                "campaigns": [], "rejected": [], "gpu": {"busy": False, "reason": None, "wo": None},
                "disk": {"free_gb": disk, "min_gb": DISK_MIN_GB, "placing": False},
                "lineages": lin, "actions": actions[-20:], "quality_gaps": []}


# ------------------------------------------------------------------ owner acknowledgement
def acknowledge(state: Path, issue_id: str, by: str, note: str) -> dict:
    feed = load(state / "issues.json", {}) or {}
    issue = next((i for i in feed.get("issues", []) if i["issue_id"] == issue_id), None)
    if issue is None:
        raise SystemExit(f"no issue {issue_id} in the feed")
    at = utc(time.time())
    ev = {"issue_id": issue_id, "by": by, "at": at, "event_id": "ACK-" + h(issue_id, at, n=12),
          "note_sha256": hashlib.sha256(note.strip().encode()).hexdigest()}
    append_jsonl(state / "acks.jsonl", ev)
    issue["escalation"].update(acknowledged=True, acknowledged_at=at, acknowledged_by=token(by), ack_ref=ev["event_id"])
    atomic_write(state / "issues.json", feed)
    append_jsonl(state / "issues.jsonl", {"at": at, "event": "ACKNOWLEDGED", "issue": issue})
    return {"issue_id": issue_id, "acknowledged": True, "acknowledged_by": by, "acknowledged_at": at}


def parse_projects(values: list[str]) -> list[tuple[str, Path]]:
    out = []
    for v in values:
        tag, _, path = v.partition("=")
        out.append((tag, Path(path).resolve()))
    return out


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    state_default = os.environ.get("HI_SUPERVISOR_STATE")
    if argv[:1] == ["ack"]:
        ap = argparse.ArgumentParser(prog="hi_supervisor ack")
        ap.add_argument("issue_id")
        ap.add_argument("--by", required=True)
        ap.add_argument("--note", required=True)
        ap.add_argument("--state", default=state_default, required=state_default is None)
        a = ap.parse_args(argv[1:])
        print(json.dumps(acknowledge(Path(a.state), a.issue_id, a.by, a.note)))
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", action="append", required=True, help="TAG=PATH of a forge-c-hi project")
    ap.add_argument("--state", default=state_default, required=state_default is None,
                    help="state folder outside the projects (feed, journal, grant); or HI_SUPERVISOR_STATE")
    ap.add_argument("--interval", type=float, default=60)
    ap.add_argument("--mode", choices=("OBSERVE", "ACT"), default="OBSERVE")
    ap.add_argument("--dry-run", action="store_true", help="ACT plans and records but executes nothing")
    ap.add_argument("--floor-port", type=int, help="health port of a floor adapter to watch (optional)")
    ap.add_argument("--floor-unit", help="systemd user unit of that adapter, restarted when it is down (optional)")
    ap.add_argument("--launch-env", action="append", default=[], help="KEY=VALUE for started passes (RENODE, PATH)")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    install_guard({a.floor_port} if a.floor_port else set())
    env = dict(kv.split("=", 1) for kv in a.launch_env if "=" in kv)
    sup = Supervisor(parse_projects(a.project), Path(a.state), mode=a.mode, floor_port=a.floor_port, launch_env=env,
                     dry_run=a.dry_run, floor_unit=a.floor_unit)
    while True:
        try:
            feed = sup.run_cycle()
            if a.once:
                print(json.dumps({"issues": len(feed["issues"]), "mode": feed["supervisor"]["mode"]}))
                return 0
        except Exception as exc:  # noqa: BLE001 - a failed cycle is logged; the next cycle tries again
            append_jsonl(Path(a.state) / "errors.jsonl", {"at": utc(time.time()), "error": repr(exc)[:400]})
            if a.once:
                raise
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
