"""Read-only, human-friendly progress of the structured phases (owner 2026-11-01: "this is the kind of information that
i would like to see in the fabro dashboard").

Fabro 0.362 shows nothing while a command node runs, and a command node's output is only a blob reference. This module
derives progress from the files the structured runner already writes - the SWE.1 inventory, the task packets, the visit
state and the gate log - so the runner itself is unchanged and a run already in progress is covered:

    {"work_order", "fabro_run_id", "updated_at",
     "active": {"phase", "step" (author|inspect), "done", "total", "unit", "current", "invalid", "calls",
                "continuations", "elapsed_s", "eta_s", "eta_utc", "eta_at", "text"},
     "gates": [last gate decisions], "phases": {phase: last decision}}

`text` is the one-line summary for a human, e.g.
"SWE.1 author: 47/61 register groups + cross-cutting, now RCC_APB4LRSTR_2, 86 calls, ETA 10:28 UTC".

    python -m forge_factory.lrtx.progress_api --port 32398          # serve GET /progress[?run=<fabro id>|?wo=<id>],
                                                                     # the factory floor page / and /floor.json[?since=],
                                                                     # the supervisor station /supervisor.json
    python -m forge_factory.lrtx.progress_api --once [--wo ID]       # print the JSON once

It never writes, never calls a model, and binds loopback only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import tempfile
import sys
import subprocess
import re
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

RECENT_S = 24 * 3600  # work orders touched within this window are listed
STALE_S = 40 * 60  # the runner saves the visit state after every call (longest measured call 448 s, time box 1200 s);
# an open visit not updated for this long belongs to a node that was killed or cancelled


def _load(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _packets(ws: Path, phase: str) -> dict[str, dict]:
    out = {}
    for p in glob.glob(str(ws / ".forge-run/lrtx" / phase / "packets/*.json")):
        c = _load(Path(p))
        if isinstance(c, dict) and c.get("task"):
            out[c["task"]] = c
    return out


# Owner 2026-11-12 ("why the author cell has this running the tool checks and it is not a cell by itself?"): what the
# node does once every task of its visit is valid, per phase. SWE.1 and SWE.2 run no build or static analysis.
CHECK_TEXT = {"SWE.1": "assembling and checking the requirement set (validators, attributes, ReqIF)",
              "SWE.3": "running the tool checks (build, static analysis)",
              "SWE.4": "running the tool checks (unit tests, coverage)",
              "SWE.5": "running the tool checks (integration and target tests)",
              "SWE.6": "running the tool checks (target tests)"}
DEFAULT_CHECK = "running the deterministic checks"


def swe1_requirement_set(ws: Path, active: dict | None, gates: list[dict]) -> dict | None:
    """Read the current author's milestones from existing records, including older running revisions."""
    phase = ws / ".forge-run/lrtx/SWE.1"
    visit = _load(phase / "visit-state.json") or {}
    started = _ts(visit.get("started_at"))
    if started is None:
        return None
    active = active or {}
    checking = active.get("phase") == "SWE.1" and active.get("step") == "author" and bool(active.get("checking"))
    if visit.get("open") and not checking:
        return None
    assembly = _load(phase / "assembly.json") or {}
    assembled_at = _ts(assembly.get("at")) or 0
    assembled = assembled_at >= started
    if not assembled and not checking:
        return None

    def modified(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0

    reply_path = phase / "reply.json"
    reply = (_load(reply_path) or {}).get("status") if modified(reply_path) >= started else None
    products = ws / "workproducts/SWE.1"
    current_set = max(started, assembled_at, modified(products / "software_requirements.md"))
    reqif = assembled and modified(products / "software_requirements.reqif") >= current_set
    gate = next((g for g in reversed(gates) if g["phase"] == "SWE.1" and g["step"] == "author"
                 and (_ts(g["ts"]) or 0) >= current_set), {})
    result = gate.get("result")
    frozen = result in {"FROZEN", "FROZEN_BY_EVIDENCE", "FROZEN_BY_TOOL_EVIDENCE"}
    return {
        "assembling": checking,
        "steps": [
            {"label": "Assemble requirements", "status": "passed" if assembled else "pending"},
            {"label": "Author checks", "status": "passed" if reply == "PASS" else
             "failed" if reply == "FAILED" and not visit.get("open") else "pending"},
            {"label": "Write ReqIF", "status": "passed" if reqif else "pending"},
            {"label": "Freeze baseline", "status": "passed" if frozen else
             "failed" if result in {"REJECTED", "FREEZE_FAILED"} else "pending"},
        ],
    }


PLAN_RETRY_S = 300
_PLANS: dict = {}
_PLAN_CODE = ("import json, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
              "from forge_factory.lrtx import swe1_functional as F\n"
              "print(json.dumps([t['id'] for t in F.plan(Path(sys.argv[2]))]))\n")
_PHASE1_REFS: dict = {}
_PHASE1_CODE = ("import json, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
                "from forge_factory.lrtx import swe1_quality as Q\n"
                "print(json.dumps([[Q._tk(r), r['sha'], r['swr']] for r in Q.requirements(Path(sys.argv[2]))]))\n")


def _run_env(ws: Path) -> dict[str, str]:
    """PYTHONPATH (the run's own factory checkout) and the FORGE_* roots its nodes run with, from workflow.toml."""
    try:
        text = (Path(ws) / ".forge-run/workflow.toml").read_text()
    except OSError:
        return {}
    out = {}
    for k in ("PYTHONPATH", "FORGE_STATE_DIR", "FORGE_DATA_ROOT"):
        m = re.search(rf'^{k}\s*=\s*"([^"]+)"', text, re.M)
        if m:
            out[k] = m.group(1)
    return out


def _read_run_json(ws: Path, code: str):
    env_run = _run_env(ws)
    pp = env_run.pop("PYTHONPATH", None)
    if not pp or not Path(pp).is_dir():
        return None
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "FORGE_STATE_DIR", "FORGE_DATA_ROOT")}
    env.update(env_run, PYTHONDONTWRITEBYTECODE="1")
    try:
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, pp, str(ws)], capture_output=True, text=True,
                           timeout=60, check=False, cwd=tempfile.gettempdir(), env=env)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def functional_plan(ws: Path) -> list[str] | None:
    """Feature 020: the task ids of a functional-level SWE.1 author, from the run's own factory code
    (swe1_functional.plan over the coverage-passed governance package), read-only and cached per package version.
    None: not a functional order, no passed package yet, or the plan could not be read (the caller falls back to
    the packets seen so far)."""
    man = _load(Path(ws) / ".forge-run/manifest.json") or {}
    if man.get("swe1_level") != "functional":
        return None
    st = _load(Path(ws) / ".forge-run/lrtx/SWE.1/governance/status.json")
    if not isinstance(st, dict) or st.get("state") != "COVERAGE_PASS":
        return None
    key = (str(ws), st.get("package_version"))
    hit = _PLANS.get(key)
    if hit is not None and (hit[1] is not None or time.time() - hit[0] < PLAN_RETRY_S):
        return hit[1]
    ids = _read_run_json(ws, _PLAN_CODE)
    out = ids if isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids) else None
    _PLANS[key] = (time.time(), out)
    return out


def _current_phase1_refs(ws: Path) -> dict[tuple[str, str], str] | None:
    """The work order's own inspector identities, refreshed whenever its assembled set changes."""
    try:
        version = (ws / ".forge-run/lrtx/SWE.1/assembly.json").stat().st_mtime_ns
    except OSError:
        return None
    hit = _PHASE1_REFS.get(ws)
    if hit is not None and hit[0] == version and (hit[2] is not None or time.time() - hit[1] < PLAN_RETRY_S):
        return hit[2]
    raw = _read_run_json(ws, _PHASE1_CODE)
    present = isinstance(raw, list) and raw and all(isinstance(r, list) and len(r) == 3
                                                   and all(isinstance(v, str) for v in r) for r in raw)
    refs = {(tk, sha): swr for tk, sha, swr in raw} if present else None
    _PHASE1_REFS[ws] = (version, time.time(), refs)
    return refs


def _author_tasks(ws: Path, phase: str) -> tuple[list[str], str]:
    """The ordered task list of a structured author visit, and the unit word for a human."""
    if phase == "SWE.1":
        fp = functional_plan(ws)
        if fp:
            return fp, "tasks"
        inv = _load(ws / ".forge-run/lrtx/SWE.1/inventory.json")
        if isinstance(inv, dict):
            try:
                from .swe1 import groups

                return [f"requirements:{g['id']}" for g in groups(inv)] + ["requirements:crosscutting"], \
                    "register groups"
            except Exception:  # noqa: BLE001 - progress is best effort; never fails the caller
                pass
    tasks = sorted(t for t in _packets(ws, phase) if not t.startswith("inspect:"))
    return tasks, "tasks"


def _inspect_items(ws: Path, phase: str) -> list[str]:
    try:
        from ..inspection.engine import Store

        st = Store(ws)
        return [c["id"] for c in st.applicable(st.checklist(phase))["checks"]
                if c.get("required") and not c.get("deterministic_check")]
    except Exception:  # noqa: BLE001
        return []


def _resume_task(ws: Path, visit: str, started: float | None) -> tuple[str, float] | None:
    """The task the visit's last time-boxed node execution named as its resume point ("time box used; the next node
    execution resumes at test:UT-008"), from .forge-run/lrtx/<visit>/visits.jsonl of the current visit; else None."""
    p = Path(ws) / ".forge-run/lrtx" / visit / "visits.jsonl"
    try:
        lines = p.read_text().splitlines()
    except OSError:
        return None
    for line in reversed(lines[-5:]):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        recorded = _ts(rec.get("at")) or 0
        if started and recorded < started:
            return None
        if rec.get("status") != "CONTINUE":
            return None
        for issue in rec.get("issues") or []:
            m = re.search(r"resumes at (\S+)", str(issue))
            if m:
                return m.group(1).rstrip(".,;"), recorded
        return None
    return None


def _jsonl(p: Path) -> list[dict]:
    try:
        lines = p.read_text().splitlines()
    except OSError:
        return []
    out = []
    for x in lines:
        try:
            out.append(json.loads(x))
        except ValueError:
            continue
    return out


CROSSCUT_GUESS = 2  # reset/startup and failure handling: the cross-cutting task writes about two before it is done
START_RATE = 1.8  # requirements per register field before any task finishes (90 SWE.1 runs on Omniverse2: 1.81)


def swe1_forecast(ws: Path, packs: dict[str, dict]) -> dict | None:
    """Owner 2026-11-09 ("keep the bar on tasks, add the forecast as text"): how many SWE.1 requirements the author will
    write, while it writes them. Requirements of finished register tasks are counted; the remaining register tasks are
    forecast by the requirements per field of the finished ones (before any finishes: one per field); the cross-cutting
    task and the work-order budget requirements the factory adds itself complete the set."""
    inv = _load(Path(ws) / ".forge-run/lrtx/SWE.1/inventory.json")
    if not isinstance(inv, dict):
        return None
    try:
        from .swe1 import groups

        gs = groups(inv)
    except Exception:  # noqa: BLE001 - progress is best effort
        return None
    written = done_fields = rest_fields = 0
    for g in gs:
        rec = packs.get(f"requirements:{g['id']}") or {}
        if rec.get("status") == "VALID" and isinstance(rec.get("doc"), dict):
            written += len(rec["doc"].get("requirements") or [])
            done_fields += len(g["fields"])
        else:
            rest_fields += len(g["fields"])
    rate = written / done_fields if done_fields else START_RATE
    cross = packs.get("requirements:crosscutting") or {}
    cross_n = len((cross.get("doc") or {}).get("requirements") or []) if cross.get("status") == "VALID" else None
    try:  # the work-order budget requirements the factory adds itself (exact)
        from .swe1 import budget_requirements, system_name

        budgets = len(budget_requirements(Path(ws), system_name(Path(ws))))
    except Exception:  # noqa: BLE001
        budgets = 3
    written_all = written + (cross_n or 0) + (budgets if rest_fields == 0 and cross_n is not None else 0)
    forecast = round(written + rate * rest_fields + (cross_n if cross_n is not None else CROSSCUT_GUESS) + budgets)
    return {"written": written_all, "forecast": forecast, "exact": rest_fields == 0 and cross_n is not None}


def _phase1(ws: Path, name: str, st: dict, started: float | None) -> dict:
    """Feature 018 (owner 2026-11-09): the SWE.1 per-requirement phase on the floor - the inspector judges every
    requirement alone, the author reworks each flagged one alone. Read from phase1/verdicts.jsonl, phase1/reworks.jsonl,
    phase1/state.json and the assembled set. The bar counts what this step has to do: requirements to judge (round 1),
    requirements to fix (rework, owner: "how many requirements needs to be fixed and the progress") and rewritten
    requirements to re-judge."""
    base = Path(ws) / ".forge-run/lrtx/SWE.1"
    total_reqs = len((_load(base / "assembly.json") or {}).get("swr") or {}) or None
    verdicts = _jsonl(base / "phase1/verdicts.jsonl")
    last: dict[str, dict] = {}
    for v in verdicts:
        if v.get("tk"):
            last[v["tk"]] = v
    stopped = {k for k, x in ((_load(base / "phase1/state.json") or {}).get("keys") or {}).items() if x.get("stopped")}
    to_fix = sorted((v for v in last.values() if not v.get("passed") and v.get("task") != "budgets"
                     and v.get("tk") not in stopped), key=lambda v: v.get("swr", ""))
    reworks = _jsonl(base / "phase1/reworks.jsonl")
    calls = st.get("calls", 0)
    if name.endswith("phase1-rework"):
        mine = [r for r in reworks if (_ts(r.get("at")) or 0) >= (started or 0)]
        fixed = [r.get("swr", "?") for r in mine if r.get("status") == "CHANGED"]
        kept = [f"{r.get('swr', '?')} {str(r.get('status', '')).lower()}" for r in mine if r.get("status") != "CHANGED"]
        handled = {r.get("tk") for r in mine}
        stamps = [_ts(r.get("at")) for r in mine]
        prior = round_pace([_ts(v.get("at")) for v in verdicts], [_ts(r.get("at")) for r in reworks], started or time.time())
        # the requirements this rework step has to fix: the flagged ones it already handled plus those still waiting
        todo = [v for v in to_fix if v.get("tk") not in handled]
        done, total, step = len(mine), len(mine) + len(todo), "author"
        unit = "requirements handled in rework"
        current = todo[0].get("swr") if todo else None
        text = f"SWE.1 per-requirement rework: {done}/{total} requirements handled"
        if fixed:
            text += f" ({', '.join(fixed[:6])})"
        if current:
            text += f", now {current}"
        if kept:
            text += f"; {', '.join(kept[:4])}"
    else:
        # Reused verdicts count as completed work, but their import times do
        # not measure how long a fresh model judgment takes.
        measured = [v for v in verdicts if not v.get("carried_from") and not v.get("inherited_from")]
        refs = _current_phase1_refs(ws)
        items = refs
        if refs is None and len(last) >= (total_reqs or 0):
            latest_rewrite = {r["tk"]: r for r in reworks if r.get("status") == "CHANGED"
                              and r.get("tk") and r.get("after")}
            if latest_rewrite:
                items = {(r["tk"], r["after"]): r.get("swr", "?") for r in latest_rewrite.values()}
        if items is not None:
            first = {}
            for v in verdicts:
                first.setdefault((v.get("tk"), v.get("sha")), _ts(v.get("at")))
            # The inspector visits current content without a prior verdict, including full-set author changes.
            todo = {k: swr for k, swr in items.items() if k[0] not in stopped
                    and (started is None or first.get(k) is None or first[k] >= started)}
            done = sum(k in first for k in todo)
            total = len(todo) if refs is not None or todo else None
            reinspection = refs is None or any(t is not None and started and t < started for t in first.values())
            unit = ("rewritten requirements re-judged" if refs is None else
                    "new or changed requirements judged" if reinspection else "requirements judged one by one")
            text = f"SWE.1 per-requirement {'re-inspection' if reinspection else 'inspection'}"
            text += f": {done}/{total} {unit}" if total else ": checking the current requirement set"
            current = next((swr for k, swr in todo.items() if k not in first), None)
            stamps = [_ts(v.get("at")) for v in measured if (v.get("tk"), v.get("sha")) in todo]
            past = [(v.get("round"), _ts(v.get("at"))) for v in measured]
            past = [(rnd, at) for rnd, at in past if at is not None and (started is None or at < started)]
            prior = pace(at for rnd, at in past if type(rnd) is int and rnd > 1) or pace(at for _, at in past)
        else:
            done, total, unit = len(last), total_reqs, "requirements judged one by one"
            text = f"SWE.1 per-requirement inspection: {done}/{total} requirements judged one by one"
            current = None
            first = {}
            for v in verdicts:
                if v.get("tk") and v["tk"] not in first:
                    first[v["tk"]] = v
            stamps = [_ts(v.get("at")) for v in first.values()
                      if not v.get("carried_from") and not v.get("inherited_from")]
            prior = pace(_ts(v.get("at")) for v in measured)
        step = "inspect"
        if to_fix:
            text += f", {len(to_fix)} need rework ({', '.join(v.get('swr', '?') for v in to_fix[:6])})"
        if current:
            text += f", now {current}"
    text += f", {calls} calls"
    if st.get("continuations"):
        text += f", {st['continuations']} continuations"
    now = time.time()
    elapsed = round(now - started) if started else None
    eta_s, eta_utc, eta_at = eta(stamps, done, total, started, now, prior)
    if eta_utc:
        text += f", ETA {eta_utc} UTC"
    return {"phase": "SWE.1", "step": step, "stage": "per-requirement", "done": done, "total": total, "unit": unit,
            "current": current, "invalid": [], "to_fix": [v.get("swr") for v in to_fix], "calls": calls,
            "continuations": st.get("continuations", 0), "elapsed_s": elapsed, "eta_s": eta_s, "eta_utc": eta_utc,
            "eta_at": eta_at, "checking": False, "text": text}


ETA_WINDOW = 10  # the rate is measured over the last N completions of the step (recent pace, not the whole history)


def pace(stamps) -> float | None:
    """The median gap between consecutive completions (gaps over an hour are pauses, not work), or None."""
    pts = sorted(t for t in stamps if t is not None)
    gaps = sorted(b - a for a, b in zip(pts, pts[1:]) if 0 < b - a <= 3600)
    return gaps[len(gaps) // 2] if gaps else None


def round_pace(verdict_stamps, rework_stamps, before: float) -> float | None:
    """Owner 2026-11-15 ("the current author cell eta is wrong"): the time per fix of the last finished rework round -
    from its start (the last verdict before its first fix) to its last fix, over its fixes. The median gap between
    consecutive fixes left out the slow first fix of a round (model load, first call) and ran ~2x fast. Fixes at or
    after `before` belong to the round in progress. Without a usable start (none, or over an hour before the first
    fix: a pause) the median gap of that round's fixes."""
    vs = sorted(t for t in verdict_stamps if t is not None and t < before)
    rs = sorted(t for t in rework_stamps if t is not None and t < before)
    if not rs:
        return None
    last_v = max((v for v in vs if v < rs[-1]), default=None)
    rnd = [r for r in rs if last_v is None or r > last_v]
    start = max((v for v in vs if v < rnd[0]), default=None)
    if start is None or rnd[0] - start > 3600:
        return pace(rnd) if len(rnd) > 1 else None
    return (rnd[-1] - start) / len(rnd)


def eta(stamps, done: int, total: int | None, started: float | None, now: float | None = None,
        prior: float | None = None) -> tuple[int | None, str | None, int | None]:
    """(seconds left, HH:MM UTC, epoch) of a step with `done` of `total` items, from the measured completion times.

    Owner 2026-11-14 "eta should be dynamically updated": the time per item is the mean gap over the last ETA_WINDOW
    completions of this step (the step start counts as the first point; earlier rounds and pauses over an hour are not
    pace), so the estimate follows the current pace across time boxes;
    the item at work is charged what is left of one item, and once it runs over the measured pace the ETA moves forward
    with the clock (never a time already past) - one more item's time from now for every item still waiting. Before the
    step has a pace of its own (no item done yet) the `prior` pace of the same kind of work earlier in the run is used,
    from the step start."""
    now = time.time() if now is None else now
    if not total or done >= total:
        return None, None, None
    # only this step's own completions count (an earlier round's are history, not pace) and a gap over an hour is a
    # pause (the line waited, a rework ran), not the time of one item
    pts = sorted(t for t in stamps if t is not None and t <= now and (started is None or t >= started))
    if started is not None:
        pts.insert(0, started)
    gaps = [g for g in (y - x for x, y in zip(pts, pts[1:])) if g <= 3600][-ETA_WINDOW:]
    if done and gaps:
        per = sum(gaps) / len(gaps)
    elif prior and pts:
        per = prior
    else:
        return None, None, None
    since = now - pts[-1]
    left = max(per - since, 0.0) + per * (total - done - 1)
    left = max(left, min(per, 60.0)) if since > per else left  # overrunning: at least one more short slice ahead
    at = now + left
    return round(left), time.strftime("%H:%M", time.gmtime(at)), round(at)


def progress(ws: Path) -> dict:
    ws = Path(ws)
    man = _load(ws / ".forge-run/manifest.json") or {}
    rid = (ws / ".forge-run/fabro_run_id")
    log = ws / ".forge-run/gates/gate-log.jsonl"
    gates = []
    if log.is_file():
        for x in log.read_text().splitlines()[-200:]:
            try:
                e = json.loads(x)
            except ValueError:
                continue
            if e.get("step") in ("reinspect_direct",):
                continue
            g = e.get("gate") or {}
            gates.append({"ts": e.get("ts"), "phase": e.get("phase"), "step": e.get("step"),
                          "result": e.get("result") or g.get("decision"),
                          "reason": str(g.get("reason") or e.get("reason") or "")[:160]})
    phases = {}
    for g in gates:
        if g["step"] in ("author", "inspect", "route"):
            phases[g["phase"]] = f"{g['step']} {g['result']}"
    # the open visit with the newest state file is the node at work now
    visits = []
    for vs in [*glob.glob(str(ws / ".forge-run/lrtx/*/visit-state.json")),
               *glob.glob(str(ws / ".forge-run/lrtx/SWE.1/phase1*/visit-state.json"))]:  # feature 018 phase 1
        st = _load(Path(vs))
        if isinstance(st, dict) and st.get("open"):
            name = Path(vs).parent.name
            visits.append((os.path.getmtime(vs), f"SWE.1/{name}" if name.startswith("phase1") else name, st))
    active = None
    stopped = None
    if visits and time.time() - max(v[0] for v in visits) > STALE_S:
        stopped = max(visits, key=lambda v: v[0])[1]
        visits = []
    if visits and max(visits, key=lambda v: v[0])[1].startswith("SWE.1/phase1"):
        _m, name, st = max(visits, key=lambda v: v[0])
        active = _phase1(ws, name, st, _ts(st.get("started_at")))
        visits = []
    if visits:
        _m, name, st = max(visits, key=lambda v: v[0])
        inspect = name.endswith("-inspect")
        phase = name.removesuffix("-inspect")
        started = _ts(st.get("started_at"))
        elapsed = round(time.time() - started) if started else None
        packs = _packets(ws, phase)
        if inspect:
            items = _inspect_items(ws, phase)
            # feature 018 phase 2 (owner 2026-11-09: "Why the current inspection cell has 6 checklist items?"): with the
            # two-phase inspection the set-quality criteria SQ-01..10 are judged first, then the checklist items
            if phase == "SWE.1" and (ws / ".forge-run/lrtx/SWE.1/phase1").is_dir():
                items = [f"SQ-{n:02d}" for n in range(1, 11)] + items
            mine = {t.rsplit(":", 1)[-1]: c for t, c in packs.items() if t.startswith("inspect:")
                    and (_ts(c.get("at")) or 0) >= (started or 0)}
            done = sum(1 for i in items if (mine.get(i) or {}).get("status") == "VALID")
            total = len(items)
            unit = ("set-quality criteria + checklist items" if items and items[0].startswith("SQ-")
                    else "checklist items")
            current = next((i for i in items if (mine.get(i) or {}).get("status") != "VALID"), None)
            invalid = [i for i in items if (mine.get(i) or {}).get("status") in ("INVALID", "FAILED")]
        else:
            tasks, unit = _author_tasks(ws, phase)
            route = (_load(ws / ".forge-run/lrtx/SWE.1/rework-routing.json") or {}) if phase == "SWE.1" else {}
            repairs = set(route.get("tasks") or []) if started and (_ts(route.get("at")) or 0) >= started else set()
            valid = {t for t in tasks if (packs.get(t) or {}).get("status") == "VALID"
                     and (t not in repairs or (packs[t].get("rework") or {}).get("visit") == st.get("started_at"))}
            # A continuation can name a task whose old checkpoint is still VALID. It remains pending until the
            # runner writes an answer for this repair, even when the task list was inferred from existing packets.
            resume = _resume_task(ws, name, started)
            current = None
            if resume:
                task, recorded = resume
                if task not in valid or (_ts(packs[task].get("at")) or 0) < recorded:
                    valid.discard(task)
                    current = task
            done = len(valid)
            total = len(tasks) or None
            if current and current not in tasks:
                total = None
            current = current or next((t for t in tasks if t not in valid), None)
            invalid = [t for t in tasks if (packs.get(t) or {}).get("status") in ("INVALID", "FAILED")]
            if unit == "register groups":  # "61 register groups + cross-cutting" reads better than 62
                cross = "requirements:crosscutting" in valid
                done, total = done - cross, total - 1 if total is not None else None
                unit = "register groups" + (" + cross-cutting done" if cross else "")
        if inspect:
            stamps = [_ts(c.get("at")) for i, c in mine.items() if c.get("status") == "VALID"]
        else:
            stamps = [_ts(packs[t].get("at")) for t in valid if (_ts(packs[t].get("at")) or 0) >= (started or 0)]
        prior = None
        if inspect and phase == "SWE.1":
            from .order_eta import inspection_prior

            prior = inspection_prior(ws, total, started, time.time())
        eta_s, eta_utc, eta_at = eta(stamps, done, total, started, prior=prior)
        cur = (current or "").split(":")[-1] or None
        step = "inspect" if inspect else "author"
        text = f"{phase} {step}: {done}/{total} {unit}"
        fc = swe1_forecast(ws, packs) if phase == "SWE.1" and not inspect else None
        if fc:  # the bar stays on tasks (an exact total); the requirement count is a forecast in the text
            text += (f", {fc['written']} requirements written, {fc['forecast']} in total" if fc["exact"]
                     else f", {fc['written']} requirements written, ≈{fc['forecast']} forecast")
        checking = bool(total) and done >= total and not invalid and not current
        check_text = CHECK_TEXT.get(phase, DEFAULT_CHECK)
        if cur:
            text += f", now {cur}"
        elif checking:  # every task of the visit is valid; the node runs its deterministic checks or assembly
            text += f", all valid, {check_text}"
        text += f", {st.get('calls', 0)} calls"
        if st.get("continuations"):
            text += f", {st['continuations']} continuations"
        if invalid:
            text += f", {len(invalid)} invalid"
        if eta_utc:
            text += f", ETA {eta_utc} UTC"
        active = {"phase": phase, "step": step, "done": done, "total": total, "unit": unit, "current": cur,
                  "invalid": [x.split(":")[-1] for x in invalid], "calls": st.get("calls", 0),
                  "continuations": st.get("continuations", 0), "elapsed_s": elapsed, "eta_s": eta_s,
                  "eta_utc": eta_utc, "eta_at": eta_at, "checking": checking, "check_text": check_text, "text": text,
                  "eta_basis": "measured" if done and stamps and eta_at else "history" if prior and eta_at else None,
                  **({"requirements": fc} if fc else {})}
    requirement_set = swe1_requirement_set(ws, active, gates)
    return {"work_order": man.get("work_order") or ws.parent.name,
            "fabro_run_id": rid.read_text().strip() if rid.is_file() else None,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "active": active, "stopped_visit": stopped, "phases": phases, "gates": gates[-8:],
            **({"requirement_set": requirement_set} if requirement_set else {})}


def state_root() -> Path:
    return Path(os.environ.get("FORGE_STATE_DIR") or "state")


def collect(run: str | None = None, wo: str | None = None) -> list[dict]:
    out = []
    now = time.time()
    for w in glob.glob(str(state_root() / "workorders/*/workspace")):
        ws = Path(w)
        if wo and ws.parent.name != wo:
            continue
        rid = ws / ".forge-run/fabro_run_id"
        if run and not (rid.is_file() and rid.read_text().strip() == run):
            continue
        marks = [ws / ".forge-run/gates/gate-log.jsonl", *map(Path, glob.glob(str(ws / ".forge-run/lrtx/*/visit-state.json"))),
                 *map(Path, glob.glob(str(ws / ".forge-run/lrtx/SWE.1/phase1*/visit-state.json")))]
        newest = max((os.path.getmtime(p) for p in marks if p.is_file()), default=0)
        if not (run or wo) and now - newest > RECENT_S:
            continue
        try:
            out.append(progress(ws))
        except Exception as exc:  # noqa: BLE001 - one unreadable workspace never hides the others
            out.append({"work_order": ws.parent.name, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
    return sorted(out, key=lambda r: r.get("updated_at") or "", reverse=True)


FLOOR_PAGE = Path(__file__).resolve().parents[1] / "dashboard/static/factory-floor.html"


def floor_lines() -> list[dict]:
    """Owner 2026-11-02 ("why not in the very same port?"): one floor page for several production lines.
    FORGE_FLOOR_LINES = [{"id", "label", "sub", "url"?}]: a line with `url` is another floor server (its floor.json is
    passed through, read-only); a line without `url` is this process's own state. Unset: one line, unchanged."""
    raw = os.environ.get("FORGE_FLOOR_LINES")
    if not raw:
        return []
    lines = json.loads(raw)
    if not isinstance(lines, list) or not all(isinstance(x, dict) and re.fullmatch(r"[a-z0-9-]{1,32}", str(x.get("id")))
                                              for x in lines):
        raise ValueError("FORGE_FLOOR_LINES_INVALID")
    return lines


def _line_floor(line: dict, query: dict, path: str = "/floor.json") -> bytes:
    import urllib.parse
    import urllib.request

    qs = urllib.parse.urlencode({k: v[0] for k, v in query.items() if k != "line" and v})
    url = line["url"].rstrip("/") + path + ("?" + qs if qs else "")
    started = time.monotonic()
    with urllib.request.urlopen(url, timeout=4 if path == "/maintenance-log.json" else 15) as r:  # noqa: S310
        data = r.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError("LINE_FLOOR_REPLY_TOO_LARGE")
    value = json.loads(data)  # only a JSON floor is passed on
    if path == "/floor.json":
        if not isinstance(value, dict):
            raise ValueError("LINE_FLOOR_SHAPE_INVALID")
        monitor = value.setdefault("monitor", {"available": False, "reason": "SOURCE_MONITOR_NOT_REPORTED"})
        if not isinstance(monitor, dict):
            raise ValueError("LINE_MONITOR_SHAPE_INVALID")
        # Relay reachability is its own observation, never proof that the source
        # feed, model or job is current. Keep the source's original timestamp.
        monitor["connection"] = {**(monitor.get("connection") or {}), "reachable": True,
                                 "received_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                 "request_ms": round((time.monotonic() - started) * 1000)}
        # The relaying floor's CRE store covers a relayed line that has none of its own (owner 2026-11-08: Omniverse2's
        # own store is the store of record since the cutover, so its CRE view is kept).
        if os.environ.get("FORGE_FLOOR_CRE_DB") and not (value.get("cre") or {}).get("available"):
            from .owner_lane_panel import cre

            value["cre"] = cre()
        return json.dumps(value, ensure_ascii=False).encode()
    return data


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/chat":
            return self._send(FLOOR_PAGE.with_name("operator-chat.html").read_bytes(), "text/html; charset=utf-8")
        if u.path.startswith("/operator-chat/"):
            from .operator_chat_proxy import relay

            return relay(self, u, q, floor_lines())
        if u.path == "/partial-inspection.js":
            return self._send(FLOOR_PAGE.with_name("partial-inspection.js").read_bytes(), "text/javascript; charset=utf-8")
        if u.path == "/partial-inspection.json":
            from .partial_inspection_api import serve

            return serve(self, q, floor_lines())
        if u.path in ("/", "/floor"):  # the factory floor page (feature 007 addendum), read-only
            return self._send(FLOOR_PAGE.read_bytes(), "text/html; charset=utf-8")
        if u.path == "/lines.json":
            body = {"lines": [{k: x.get(k) for k in ("id", "label", "sub")} for x in floor_lines()]}
            return self._send(json.dumps(body, ensure_ascii=False).encode(), "application/json")
        if u.path in ("/factory-performance.json", "/factory-performance-history.json"):
            days = (q.get("days") or ["7"])[0]
            if days not in {"1", "7", "30"}:
                self.send_error(400, "unsupported factory history window")
                return
            production = os.environ.get("FORGE_FLOOR_FACTORY_KPI_LINE")
            source = next((line for line in floor_lines() if line["id"] == production and line.get("url")), None)
            if source:
                try:
                    return self._send(_line_floor(source, {"days": [days]}, u.path), "application/json")
                except (OSError, ValueError):
                    self.send_error(502, "factory performance unavailable")
                    return
            from .floor_production import historical_observation, observation

            body = historical_observation(int(days)) if u.path.endswith("-history.json") else observation(time.time())
            return self._send(json.dumps(body, ensure_ascii=False).encode(), "application/json")
        if u.path in ("/floor.json", "/supervisor.json", "/maintenance-log.json") and (q.get("line") or [None])[0]:
            line = next((x for x in floor_lines() if x["id"] == q["line"][0]), None)
            if line is None:
                self.send_error(404)
                return
            if line.get("url"):
                try:
                    return self._send(_line_floor(line, q, u.path), "application/json")
                except (OSError, ValueError):
                    self.send_error(502, "line floor unavailable")
                    return
        if u.path == "/floor.json":
            from .floor_api import floor

            since = (q.get("since") or [None])[0]
            body = floor(since=_ts(since) if since else None, focus=(q.get("order") or [None])[0])
        elif u.path == "/maintenance-log.json":
            from .maintenance_log import observe

            attempts = os.environ.get("FORGE_FLOOR_MAINTENANCE_ATTEMPTS")
            service = os.environ.get("FORGE_FLOOR_MODEL_SERVICE_ROOT")
            body = (observe(Path(attempts), Path(service), state_root()) if attempts and service
                    else {"available": False, "reason": "LINE_HAS_NO_MAINTENANCE_FEED"})
        elif u.path == "/supervisor.json":  # autonomous line M1: the supervisor station alone (read-only, GET only)
            from .floor_api import supervisor_station

            body = supervisor_station()
        elif u.path == "/progress":
            body = {"schema": "forge-c/lrtx-progress/1",
                    "work_orders": collect((q.get("run") or [None])[0], (q.get("wo") or [None])[0])}
        elif u.path == "/health":
            body = {"status": "ok"}
        else:
            self.send_error(404)
            return
        self._send(json.dumps(body, ensure_ascii=False).encode(), "application/json")

    def do_POST(self):  # noqa: N802 - http.server API
        """Owner controls: Omniverse chat relay, plus existing cloud model mode switches."""
        u = urlparse(self.path)
        if u.path.startswith("/operator-chat/"):
            from .operator_chat_proxy import relay

            return relay(self, u, parse_qs(u.query), floor_lines())
        if u.path == "/partial-inspection.json":
            from .partial_inspection_api import serve

            return serve(self, parse_qs(u.query), floor_lines())
        target = {"/claude-mode": "claude", "/inspector-mode": "inspector"}.get(u.path)
        if target is None:
            self.send_error(404)
            return
        from .floor_api import log_claude_mode_attempt, set_claude_mode

        def refuse(code: int, why: str) -> None:
            log_claude_mode_attempt(code, why, self.client_address[0], self.headers.get("Origin"), self.headers.get("Host"),
                                    target)
            self.send_error(code, why)

        # the custom header makes a cross-site request need a CORS preflight, which this server never grants
        if self.headers.get("X-Forge-Control") != u.path.lstrip("/"):
            return refuse(403, "control header missing")
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= 200 or "application/json" not in (self.headers.get("Content-Type") or ""):
            return refuse(400, "JSON body required")
        try:
            body = set_claude_mode(str(json.loads(self.rfile.read(n)).get("mode")), self.client_address[0], target)
        except (ValueError, AttributeError):
            return refuse(400, "mode must be api or account")
        except FileNotFoundError:
            return refuse(409, "no cloud line on this floor")
        self._send(json.dumps(body).encode(), "application/json")

    def _send(self, data: bytes, ctype: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_a):  # quiet
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=32398)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--wo")
    a = ap.parse_args(argv)
    if a.once:
        print(json.dumps(collect(wo=a.wo), indent=1, ensure_ascii=False))
        return 0
    if a.host not in ("127.0.0.1", "::1", "localhost"):
        raise SystemExit("progress_api binds loopback only")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
