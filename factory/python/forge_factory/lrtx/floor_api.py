"""Factory floor view of the structured runs (owner 2026-11-01: "lets commit and push it and use it from now on for new
runs"; feature 007 addendum specs/007-kpi-control-room/addendum-factory-floor.md).

Model-free and read-only, like progress_api (whose per-run task progress it reuses). From the work-order records it
derives what a plant manager reads:
  * shift KPIs: orders on the floor, completed / total, first-pass yield, rework cycles, stopped orders, model work;
  * halls (one per SWE process, plus shipping) with an andon state and their KPIs;
  * the cells of each hall (tool changer, author, freeze gate, inspection cell, inspection gate, rework router) with a
    state (working / rework / stopped / waiting / idle), the job, a progress counter, ETA, speed and counters;
  * the orders of the shift with their route and a one-line note.
Every number comes from recorded gate decisions, task packets and visit states; nothing is guessed. Model reasoning is
never read (the packets do not hold it).
"""
from __future__ import annotations

import glob
import json
import math
import os
import re
import time
from pathlib import Path

from .progress_api import STALE_S, _current_phase1_refs, _jsonl, _load, _ts, progress, state_root

PHASES = ("SWE.1", "SWE.2", "SWE.3", "SWE.4", "SWE.5", "SWE.6")
HALL_NAMES = {"SWE.1": "Requirements", "SWE.2": "Architecture", "SWE.3": "Detailed design", "SWE.4": "Unit verification",
              "SWE.5": "Integration", "SWE.6": "Qualification", "SHIP": "Shipping"}


def shift_start(now: float, since: float | None = None) -> float:
    """The shift the KPIs count: from `since`, else from 00:00 UTC of the current day."""
    if since is not None:
        return since
    return now - (now % 86400)


def _gate_log(ws: Path) -> list[dict]:
    p = ws / ".forge-run/gates/gate-log.jsonl"
    out = []
    for x in (p.read_text().splitlines() if p.is_file() else []):
        try:
            out.append(json.loads(x))
        except ValueError:
            continue
    return out


def _result(e: dict) -> str | None:
    return e.get("result") or (e.get("gate") or {}).get("decision")


def _calls(ws: Path, phase: str) -> list[dict]:
    out = []
    for p in glob.glob(str(ws / ".forge-run/lrtx" / phase / "packets/*.json")):
        c = _load(Path(p))
        for a in (c or {}).get("attempts") or []:
            u = a.get("usage") or {}
            out.append({"at": c.get("at"), "out": u.get("completion_tokens") or 0, "s": (a.get("wall_ms") or 0) / 1000})
    return out


_FINISHED: dict[str, dict] = {}  # Fabro state of finished runs never changes


def _fabro_token() -> str | None:
    p = os.environ.get("FORGE_FLOOR_FABRO_ENV")  # the stack's server.env; the token never leaves this process
    try:
        for line in Path(p).read_text().splitlines() if p else []:
            if line.startswith("FABRO_DEV_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        return None
    return None


def fabro_stages(run_id: str | None, finished: bool) -> dict | None:
    """Read-only GET of the Fabro run state (stages with node, model, tokens, inference time). None when unavailable."""
    url = os.environ.get("FORGE_FLOOR_FABRO_URL")
    if not url or not run_id:
        return None
    if run_id in _FINISHED:
        return _FINISHED[run_id]
    import urllib.request

    req = urllib.request.Request(f"{url.rstrip('/')}/runs/{run_id}/state", headers={"Accept": "application/json"})
    tok = _fabro_token()
    if tok:
        req.add_header("Authorization", "Bearer " + tok)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=4) as r:
            stages = json.load(r).get("stages") or {}
    except Exception:  # noqa: BLE001 - the floor degrades to the recorded files
        return None
    if finished:
        _FINISHED[run_id] = stages
    return stages


_ENDED: dict[str, str] = {}  # a run Fabro reports as ended never runs again


def fabro_lifecycle(run_id: str | None) -> str | None:
    """Fabro's run status ('running', 'succeeded', 'failed:cancelled', ...); None when unavailable."""
    url = os.environ.get("FORGE_FLOOR_FABRO_URL")
    if not url or not run_id:
        return None
    if run_id in _ENDED:
        return _ENDED[run_id]
    import urllib.request

    req = urllib.request.Request(f"{url.rstrip('/')}/runs/{run_id}", headers={"Accept": "application/json"})
    tok = _fabro_token()
    if tok:
        req.add_header("Authorization", "Bearer " + tok)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=4) as r:
            st = (json.load(r).get("lifecycle") or {}).get("status") or {}
    except Exception:  # noqa: BLE001
        return None
    kind = st.get("kind") if isinstance(st, dict) else st
    status = f"{kind}:{st.get('reason')}" if isinstance(st, dict) and st.get("reason") else str(kind)
    if kind in ("succeeded", "failed", "cancelled", "canceled", "aborted"):
        _ENDED[run_id] = status
    return status


def node_cell(node: str) -> str:
    """The floor cell a workflow node belongs to."""
    n = node.split("@")[0]
    if n.endswith("_serve"):
        return "tool"
    if "_governance" in n:  # feature 020: the governance step (model), its time-box check and its coverage check
        return "governance"
    if n.endswith("_triage_gate"):  # owner SWE.2 review 2026-11-11: the triage gate checks the triage result
        return "freeze"
    if n.endswith("_triage"):  # the author model accepts or rejects defects routed to its phase (no edits)
        return "author"
    if "_iq_rework" in n:  # feature 018: SWE.1 phase 1 - the author reworks one flagged requirement alone
        return "author"
    if "_iq_inspect" in n or "_iq_check" in n:  # feature 018: SWE.1 phase 1 - each requirement inspected alone
        return "inspector"
    if "inspect_gate" in n:
        return "gate"
    if "author_gate" in n or "delivery_check" in n or "freeze" in n:
        return "freeze"
    if "inspector" in n:
        return "inspector"
    if "author" in n:
        return "author"
    return "router"


# Owner SWE.2 review 2026-11-11: SWE.2 runs as native agent nodes (no measured task progress), so each step says in a
# plain sentence what it does.
STEP_SENTENCES = {"SWE.1": {  # feature 020: the governance step of a functional-level SWE.1
    "governance": "the model writes the governance package: input register, actors, use cases, open points",
    "governance_more": "the model continues the governance package: input register, actors, use cases, open points",
    "governance_cont": "checking the governance step's time box",
    "governance_check": "checking coverage: every in-scope function and RM feature in a use case or an open point",
}, "SWE.2": {
    "author": "the author is drafting the architecture: document, static and dynamic diagrams, API call map",
    "triage": "the author is triaging the defects sent back to the architecture (accept or reject, no edits)",
    "author_gate": "tool checks: the diagrams render, every requirement is allocated, then the baseline is frozen",
    "triage_gate": "checking the triage result before the fix",
    "inspector": "the inspector is judging the SWE.2 checklist items against the frozen architecture",
    "inspect_gate": "recording the inspection: PASS, or the findings go back to the author",
    "route": "deciding: another repair cycle, or stop the order",
    "reinspect": "checking whether the frozen architecture can go straight back to the inspector",
}}


def step_sentence(node: str) -> str | None:
    """The plain sentence of a workflow node of a phase that has them (None otherwise)."""
    n = node.split("@")[0]
    if not (n.startswith("swe") and n[3:4].isdigit() and n[4:5] == "_") or n.endswith("_serve"):
        return None
    return STEP_SENTENCES.get(f"SWE.{n[3]}", {}).get(n[5:])


def recent_speed(now: float, window_s: float = 600, calls: int = 5) -> dict | None:
    """Owner 2026-11-02 ("the inspection cell is running with qwen and the line speed is around 130 tok/s, is that
    correct?"): the speed of the model at work NOW, from the gateway's own per-call measurements (output tokens / call
    latency of the latest calls of the latest model, prompt processing included). A Fabro node's cumulative average mixes
    every model the node called (a structured node authors with one model and inspects with another). The line speed
    KPI keeps that average (owner: "could be the average, no problem"); the cell at work shows this speed
    ("lets just have a local gauge in the cell")."""
    rows, basis = [], "gateway per-call output tokens / latency"
    for name in ("llm-gateway/usage.jsonl", "cloud-bridge/calls.jsonl"):
        meter = state_root() / name
        try:
            with meter.open("rb") as f:
                f.seek(max(0, meter.stat().st_size - 65536))
                lines = f.read().decode(errors="replace").splitlines()
        except OSError:
            continue
        cloud = name.startswith("cloud-bridge")
        for line in lines:
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    continue
                usage = record.get("usage") if cloud else record
                model = record.get("model")
                if not isinstance(usage, dict) or not isinstance(model, str) or not model:
                    continue
                latency = record.get("wall_ms" if cloud else "latency_ms")
                tokens = usage.get("completion_tokens" if cloud else "tokens_output")
                if (type(latency) not in (int, float) or not math.isfinite(latency) or latency <= 0
                        or type(tokens) not in (int, float) or not math.isfinite(tokens) or tokens < 0):
                    continue
                at = _ts(record.get("ts" if cloud else "ts_utc"))
            except (ValueError, OverflowError, OSError):
                continue
            if at is None:
                continue
            # Bridge timestamps mark request start. The measurement arrives after the call.
            if cloud:
                at += latency / 1000
            if 0 <= now - at <= window_s:
                rows.append({"model": model, "latency_ms": latency, "tokens_output": tokens, "at": at})
        if rows:  # avoid counting the same call in both gateway and bridge meters
            basis = "cloud bridge output tokens / wall time" if name.startswith("cloud-bridge") else basis
            break
    if not rows:
        return None
    rows.sort(key=lambda r: r["at"])
    model = rows[-1]["model"]
    mine = [r for r in rows if r["model"] == model][-calls:]
    lat = sum(float(r["latency_ms"]) for r in mine) / 1000
    try:
        rate = sum(int(r["tokens_output"]) for r in mine) / lat if 0 < lat < math.inf else None
    except OverflowError:
        rate = None
    return {"model": model, "tok_s": round(rate) if rate is not None and math.isfinite(rate) else None,
            "calls": len(mine), "basis": basis, "age_s": round(now - mine[-1]["at"])}


def native(stages: dict | None, now: float) -> dict:
    """Per phase: model work of the Fabro nodes (output tokens, inference seconds, model-node visits); the node at work."""
    out: dict = {"phases": {}, "node": None, "last_progress_at": None}
    for sid, st in (stages or {}).items():
        node = sid.split("@")[0]
        ph = f"SWE.{node[3]}" if node.startswith("swe") and node[3:4].isdigit() else None
        tokens = ((st.get("usage") or {}).get("tokens") or {}).get("output") or 0
        timestamps = [_ts(st.get(field)) for field in ("started_at", "finished_at", "completed_at")]
        observed = [at for at in timestamps if at is not None and 0 < at <= now]
        if observed:
            out["last_progress_at"] = max(*observed, out["last_progress_at"] or 0)
        inf_ms = (st.get("timing") or {}).get("inference_time_ms") or st.get("live_inference_ms") or 0
        if ph:
            p = out["phases"].setdefault(ph, {"calls": 0, "out_tokens": 0, "model_s": 0})
            if st.get("model") or st.get("agent"):
                p["calls"] += 1
            p["out_tokens"] += tokens
            p["model_s"] += round(inf_ms / 1000)
        if st.get("state") == "running" and not node.endswith("_cont"):
            started = _ts(st.get("started_at"))
            out["node"] = {"node": node, "phase": ph, "cell": node_cell(node),
                           "model": (st.get("model") or {}).get("model_id"),
                           "elapsed_s": round(now - started) if started else None,
                           "tok_s": round(tokens / (inf_ms / 1000)) if inf_ms else None}
    return out


def cloud_station(now: float) -> dict | None:
    """Owner 2026-11-02 ("instead of gpu monitor i want to have a tokens and api cost monitor for both claude and
    openai"): the cloud line's API station from the bridge's per-call meter (state/cloud-bridge/calls.jsonl; no prompt
    or answer is in it): per model, today (UTC) and the last hour - calls, tokens, cost when the profile prices it."""
    meter = state_root() / "cloud-bridge/calls.jsonl"
    if not meter.is_file():
        return None
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    hour_ago = now - 3600
    models: dict[str, dict] = {}
    # owner 2026-11-02 ("apply them"): display rates for a model the bridge does not price (gpt-6.1-sol, from public
    # pricing pages, unverified) - FORGE_FLOOR_API_PRICES {model: {input, cached, output, source}} USD per 1M tokens
    try:
        rates = json.loads(os.environ.get("FORGE_FLOOR_API_PRICES") or "{}")
    except ValueError:
        rates = {}
    for line in meter.read_text(errors="replace").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        t = _ts(r.get("ts")) or 0
        if not str(r.get("ts", "")).startswith(day) or not r.get("model"):
            continue
        m = models.setdefault(r["model"], {"model": r["model"], "backend": r.get("backend"), "last_ts": 0,
                                           "today": _api_zero(), "hour": _api_zero(), "priced": False})
        u = dict(r.get("usage") or {})
        rate = rates.get(r["model"])
        if u.get("cost_usd") is None and rate and u and u.get("billing") != "account":
            cached = int(u.get("cached_prompt_tokens") or 0)
            u["cost_usd"] = ((int(u.get("prompt_tokens") or 0) - cached) * rate.get("input", 0) + cached * rate.get("cached", 0)
                             + int(u.get("completion_tokens") or 0) * rate.get("output", 0)) / 1e6
            m["price_source"] = rate.get("source", "floor display rate")
        m["priced"] = m["priced"] or u.get("cost_usd") is not None or u.get("billing") == "account"
        m["last_ts"] = max(m["last_ts"], t)
        for k in (["today", "hour"] if t >= hour_ago else ["today"]):
            a = m[k]
            a["calls"] += 1
            a["failed"] += 0 if r.get("ok") else 1
            for f, key in (("prompt", "prompt_tokens"), ("completion", "completion_tokens"), ("reasoning", "reasoning_tokens"),
                           ("cached", "cached_prompt_tokens"), ("cached", "cache_read_tokens")):
                a[f] += int(u.get(key) or 0)
            a["cost_usd"] = round(a["cost_usd"] + float(u.get("cost_usd") or 0), 4)
            if u.get("billing") == "account":  # answered by the owner's Claude account: no API charge
                a["account_calls"] += 1
                a["list_cost_usd"] = round(a["list_cost_usd"] + float(u.get("list_cost_usd") or 0), 4)
    for m in models.values():
        m["last_s"] = round(now - m.pop("last_ts")) if m.get("last_ts") else None
    try:
        account_models = json.loads(os.environ.get("FORGE_FLOOR_ACCOUNT_MODELS") or "{}")
    except ValueError:
        account_models = {}
    account_models = {k: v for k, v in account_models.items() if k in ("author", "inspector") and isinstance(v, str)} \
        if isinstance(account_models, dict) else {}
    return {"kind": "cloud_api", "available": True, "models": sorted(models.values(), key=lambda x: x["model"]),
            "account_models": account_models,
            "cost_today_usd": round(sum(m["today"]["cost_usd"] for m in models.values()), 2), "claude_mode": claude_mode(),
            "inspector_mode": claude_mode("inspector")}


CELL_TAGS = {"author": "Ornith 35B, thinking on", "inspector": "Qwen3.8 27B", "tool": "loads Ornith or Qwen",
             "tool_what": "Loads the right model on the GPU before each cell (6-10 s per swap)."}


def cell_tags() -> dict:
    """The cell labels of this line's models. Owner 2026-11-02 ("the cells in cloud mode are showing qwen as model"):
    FORGE_FLOOR_CELL_TAGS {author, inspector, tool, tool_what} overrides the local line's labels; unset = unchanged."""
    try:
        over = json.loads(os.environ.get("FORGE_FLOOR_CELL_TAGS") or "{}")
    except ValueError:
        over = {}
    return {k: str(over[k]) if isinstance(over, dict) and isinstance(over.get(k), str) and over[k].strip() else v
            for k, v in CELL_TAGS.items()}


def _api_zero() -> dict:
    return {"calls": 0, "failed": 0, "prompt": 0, "completion": 0, "reasoning": 0, "cached": 0, "cost_usd": 0.0,
            "account_calls": 0, "list_cost_usd": 0.0}


CLAUDE_MODES = ("api", "account")
DEFAULT_MODE = "account"  # owner 2026-11-02: account is the cloud line's default for both models


MODE_TARGETS = {"claude": "claude-mode.json", "inspector": "inspector-mode.json"}  # author (Anthropic), inspector (OpenAI)


def claude_mode_file(target: str = "claude") -> Path:
    return state_root() / "cloud-bridge" / MODE_TARGETS[target]


def claude_mode(target: str = "claude") -> dict:
    """Owner 2026-11-02 ("Claude API/Account mode"): which way the cloud line's Claude calls go. The bridge reads the same
    file per call; missing or unreadable is the owner's default (account)."""
    try:
        d = json.loads(claude_mode_file(target).read_text())
    except (OSError, ValueError):
        return {"mode": DEFAULT_MODE, "since": None}
    mode = d.get("mode") if isinstance(d, dict) and d.get("mode") in CLAUDE_MODES else DEFAULT_MODE
    return {"mode": mode, "since": d.get("since") if isinstance(d, dict) else None}


def log_claude_mode_attempt(code: int, why: str, client: str, origin: str | None, host: str | None,
                            target: str = "claude") -> None:
    """A refused switch is logged too (no body, no cookies), so a control that does nothing can be diagnosed."""
    d = state_root() / "cloud-bridge"
    if not d.is_dir():
        return
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "refused": code, "why": why, "client": client[:64],
           "target": target,
           "origin": (origin or "")[:120], "host": (host or "")[:120]}
    with (d / "claude-mode-changes.jsonl").open("a") as log:
        log.write(json.dumps(rec, sort_keys=True) + "\n")


def set_claude_mode(mode: str, client: str, target: str = "claude") -> dict:
    """The floor's only write: the Claude mode, one of two values; every switch is logged (who, from, to, when)."""
    if mode not in CLAUDE_MODES:
        raise ValueError("CLAUDE_MODE_INVALID")
    if not (state_root() / "cloud-bridge").is_dir():
        raise FileNotFoundError("NO_CLOUD_LINE")
    before = claude_mode(target)["mode"]
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    f = claude_mode_file(target)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema": "forge-c/claude-mode/1", "mode": mode, "since": now}) + "\n")
    os.replace(tmp, f)
    with (f.parent / "claude-mode-changes.jsonl").open("a") as log:
        log.write(json.dumps({"ts": now, "from": before, "to": mode, "client": client[:64], "target": target},
                             sort_keys=True) + "\n")
    return claude_mode(target)


def station(now: float) -> dict:
    """The GPU station from the gateway's resource samples (every 10 s) and the model loaded by the last swap; on the
    cloud comparison line (a cloud-bridge meter exists) the API station instead."""
    cloud = cloud_station(now)
    if cloud is not None:
        return cloud
    meter = state_root() / "llm-gateway/usage.jsonl"
    sample = None
    try:
        with meter.open("rb") as f:
            f.seek(max(0, meter.stat().st_size - 16384))
            for line in reversed(f.read().decode(errors="replace").splitlines()):
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if "sample" in rec:
                    sample = rec
                    break
    except OSError:
        pass
    model, model_at, model_verified = None, None, False
    try:
        last = (state_root().parent / "run/model-swaps.jsonl").read_text().strip().splitlines()[-1]
        swap = json.loads(last)
        if swap.get("result") in ("ALREADY_SERVED", "SWAPPED"):
            model, model_at = swap.get("to"), swap.get("at")
            model_verified = True
        elif "result" not in swap:  # legacy report: retain its name without claiming a verified/current swap
            model, model_at = swap.get("to"), swap.get("at")
    except (OSError, IndexError, ValueError):
        pass
    if sample is None:
        return {"available": False, "model": model, "model_at": model_at, "model_verified": model_verified}
    g = (sample.get("sample") or {}).get("gpu") or {}
    age = round(now - (sample["sample"].get("ts") or 0))
    return {"available": 0 <= age < 120, "age_s": age, "model": model, "model_at": model_at,
            "model_verified": model_verified,
            "model_age_s": round(now - _ts(model_at)) if _ts(model_at) is not None else None,
            "util_pct": g.get("util_pct"), "power_w": g.get("power_w"),
            "temp_c": g.get("temp_c"), "mem_used_mib": g.get("mem_used_mib"), "mem_total_mib": g.get("mem_total_mib")}


SUPERVISOR_STALE_S = 180  # the Line Conductor writes its feed every 30 s
_LOG_FIELD = {"at": r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", "event": r"[A-Z_]{1,32}", "issue_id": r"SUP-[0-9a-f]{10}",
              "status": r"[A-Z_]{1,32}", "class": r"[A-Z_]{1,32}", "error_code": r"[A-Za-z0-9_.:/=-]{1,160}",
              "wo": r"[A-Za-z0-9][A-Za-z0-9_.:@/+-]{0,127}", "phase": r"SWE\.[1-6]|-"}


def _supervisor_log(journal: Path, limit: int = 40) -> list[dict]:
    """The supervisor log from the tail of issues.jsonl: codes and identifiers only, each field shape-checked."""
    import re

    try:
        size = journal.stat().st_size
        with journal.open("rb") as f:
            f.seek(max(0, size - 65536))
            lines = f.read().decode(errors="replace").splitlines()
    except OSError:
        return []
    if size > 65536:
        lines = lines[1:]  # the first line of a tail read may be partial
    out = []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        i = r.get("issue") if isinstance(r, dict) else None
        if not isinstance(i, dict):
            continue
        rec = {"at": r.get("at"), "event": r.get("event"), **{k: i.get(k) for k in ("issue_id", "status", "class",
                                                                                   "error_code", "wo", "phase")}}
        rec = {k: v if isinstance(v, str) and re.fullmatch(_LOG_FIELD[k], v) else None for k, v in rec.items()}
        if rec["at"] and rec["issue_id"] and rec["event"]:
            out.append(rec)
    return out[-limit:][::-1]


RECOVERY_LIVE_S = 6 * 3600  # same rule as line_conductor.RECOVERY_LIVE_S (a6f0cd5a)


def _live_recovery(issue: dict, now: float) -> dict:
    """Owner 2026-11-09 ("why Supervisor Station is still showing L42D"): the running Line Conductor (pinned code,
    never touched by the owner-lane deployer) reports an issue RECOVERING whenever a later order of the part exists
    without a package, even one that was never launched (USART L42D -> L42I, lineage ON_HOLD in the ladder). The floor
    shows RECOVERING only while that later order has a native run and activity within RECOVERY_LIVE_S; otherwise the
    issue is shown PARKED with a floor_note. The feed itself is never changed."""
    if issue.get("status") != "RECOVERING":
        return issue
    ref = next((e.get("ref") for e in issue.get("evidence") or []
                if e.get("kind") == "superseded_by" and str(e.get("ref") or "").startswith("workorders/")), None)
    if not ref:
        return issue
    from ..afo.line_conductor import order_rec

    later = ref.split("/", 1)[1]
    ws = state_root() / "workorders" / later / "workspace"
    try:
        rec = order_rec(ws, now=now) if ws.is_dir() else None
    except (OSError, ValueError):
        return issue
    if rec is not None and rec.get("rid") and rec.get("package") is None:
        idle = now - float(rec.get("activity") or 0)
        if idle < RECOVERY_LIVE_S:
            return {**issue, "floor_retry": later}  # owner 2026-11-09: name the try that is repairing it
        reason, since = "LATER_ORDER_IDLE", round(idle)
    elif rec is not None and rec.get("package") is not None:
        return issue  # the later order finished: the conductor decides RESOLVED or a new issue
    else:
        reason, since = "LATER_ORDER_NOT_LAUNCHED", None
    note = {"feed_status": "RECOVERING", "reason": reason, "later_wo": later}
    if since is not None:
        note["idle_s"] = since
    return {**issue, "status": "PARKED", "floor_note": note}


SET_ASIDE_RX = re.compile(r"^WO-[A-Z0-9]+-SWE\d-([A-Z0-9]+)-")


def _set_aside(issues: list[dict], ladder: dict) -> tuple[list[dict], list[dict]]:
    """Owner 2026-11-09 ("Why the supervisory station is still showing USART ???"): the production Line Conductor keeps
    an issue until a later order of the part passes, which never happens for a driver off the ladder. Open issues are
    set aside when their driver is ON_HOLD (OFF_LADDER), still waiting for the ladder to reach it (LADDER_NOT_REACHED)
    or not in the campaign at all (NOT_IN_CAMPAIGN). Resolved issues and issues of the active steps stay."""
    if not ladder.get("available"):
        return issues, []
    by_tag = {s.get("tag"): s for s in ladder.get("steps") or [] if s.get("tag")}
    keep, aside = [], []
    for i in issues:
        if i.get("status") == "RESOLVED":
            keep.append(i)
            continue
        m = SET_ASIDE_RX.match(i.get("wo") or "")
        s = by_tag.get(m.group(1)) if m else None
        if s is None:
            why = "NOT_IN_CAMPAIGN"
        elif s.get("state") == "ON_HOLD":
            why = "OFF_LADDER"
        elif s.get("state") == "WAITING" and str(s.get("reason") or "").startswith(("AFTER:", "DEPENDS_ON:", "INPUT_GAP:")):
            why = "LADDER_NOT_REACHED"
        else:
            keep.append(i)
            continue
        aside.append({**i, "set_aside": why, "ladder_lineage": s.get("lineage") if s else None})
    return keep, aside


# Owner 2026-11-11 ("if it is blocked why the supervisor all good?"): the Line Conductor (pinned, OBSERVE-only code) opens
# an issue only for a run that started. Two stalls it never reports are watched here, read-only and model-free:
# orders of one part refused again and again before they start, and a CRE-gated fix whose deploy keeps being deferred.
WATCH_WINDOW_S = 12 * 3600
WATCH_MIN_REFUSALS = 2
WATCH_PRE_RUN = ("PRODUCT_LAUNCH_NOT_STARTED",)
WATCH_DEFER_S = 15 * 60
_WATCH_PART = re.compile(r"^(WO-[A-Z0-9]+-SWE\d-[A-Z0-9]+)-")


def floor_watch(now: float, queue: Path | None = None, events: list | None = None) -> list[dict]:
    """Codes and identifiers only: PRE_RUN_REFUSED when the newest orders of a part (last 12 h) ended refused before they
    started at least twice in a row; DEPLOY_DEFERRED when a fix's deploy has been deferred for over 15 min and no deploy
    happened since. A later order that ran, or any deploy, ends the stall."""
    import sqlite3

    out: list[dict] = []
    q = queue or state_root() / "supervisor/line-queue.sqlite3"
    try:
        c = sqlite3.connect(f"file:{q}?mode=ro", uri=True, timeout=2)
        try:
            rows = c.execute("SELECT request_id, state, terminal_reason, created_epoch FROM afo_work_orders "
                             "WHERE created_epoch > ? ORDER BY created_epoch DESC", (now - WATCH_WINDOW_S,)).fetchall()
        finally:
            c.close()
    except (sqlite3.Error, OSError):
        rows = []
    parts: dict[str, dict] = {}
    for rid, state, reason, at in rows:  # newest first; the run of refusals ends at the first order that was not
        m = _WATCH_PART.match(rid or "")
        if not m:
            continue
        s = parts.setdefault(m.group(1), {"n": 0, "open": True})
        if not s["open"]:
            continue
        if state == "BLOCKED" and reason in WATCH_PRE_RUN:
            s["n"] += 1
            s.setdefault("last_wo", rid)
            s["code"], s["first_at"] = reason, float(at or now)
        else:
            s["open"] = False
    for part, s in parts.items():
        if s["n"] >= WATCH_MIN_REFUSALS:
            out.append({"kind": "PRE_RUN_REFUSED", "part": part, "count": s["n"], "last_wo": s["last_wo"],
                        "code": s["code"], "since_s": round(now - s["first_at"])})
    if events is None:
        from .owner_lane_panel import deployer

        try:
            events = deployer().get("events") or []
        except (OSError, ValueError):
            events = []
    deferred: dict[str, dict] = {}
    for e in events:  # oldest first
        if e.get("event") == "deployed":
            deferred.clear()
        elif e.get("event") == "deferred" and e.get("commit") and e.get("code") != "SUPERSEDED_BY_TIP":
            d = deferred.setdefault(e["commit"], {"n": 0, "first": e.get("at")})
            d["n"], d["code"] = d["n"] + 1, e.get("code")
    for commit, d in deferred.items():
        t = _ts(d["first"])
        if t and WATCH_DEFER_S < now - t < WATCH_WINDOW_S:
            out.append({"kind": "DEPLOY_DEFERRED", "commit": commit, "count": d["n"], "code": d["code"],
                        "since_s": round(now - t)})
    return out


def supervisor_station(now: float | None = None) -> dict:
    """Autonomous line M1: the supervisor station from the Line Conductor's issues feed (FORGE_FLOOR_SUPERVISOR_FEED,
    contract forge-c/supervisor-issues/1). Read-only and model-free. A line without the variable has no supervisor
    (owner decision 11: the cloud line while on hold); a missing, stale or malformed feed gives available=false and
    never hides the floor."""
    now = now or time.time()
    p = os.environ.get("FORGE_FLOOR_SUPERVISOR_FEED")
    if not p:
        return {"available": False, "reason": "NO_SUPERVISOR_ON_THIS_LINE"}
    try:
        feed = json.loads(Path(p).read_bytes())
    except FileNotFoundError:
        return {"available": False, "reason": "FEED_MISSING"}
    except (OSError, ValueError):
        return {"available": False, "reason": "FEED_MALFORMED"}
    from ..afo.line_conductor import RESOLVED_KEEP_S, feed_errors

    errs = feed_errors(feed) if isinstance(feed, dict) else ["<root>: not an object"]
    if errs == ["SCHEMA_UNAVAILABLE"]:
        return {"available": False, "reason": "SCHEMA_UNAVAILABLE"}
    if errs:
        return {"available": False, "reason": "FEED_MALFORMED", "errors": len(errs)}
    gen = _ts(feed["generated_at"]) or 0
    age = round(now - gen)
    try:
        stale_s = float(os.environ.get("FORGE_FLOOR_SUPERVISOR_STALE_S") or SUPERVISOR_STALE_S)
    except ValueError:
        stale_s = SUPERVISOR_STALE_S
    if age > stale_s:
        return {"available": False, "reason": "FEED_STALE", "age_s": age, "generated_at": feed["generated_at"]}
    issues = [_live_recovery(i, now) for i in feed["issues"]
              if not (i["status"] == "RESOLVED" and now - (_ts(i.get("resolved_at")) or now) > RESOLVED_KEEP_S)]
    from .owner_lane_panel import _ladder, _owner_folder

    try:
        issues, aside = _set_aside(issues, _ladder(_owner_folder()))
    except (OSError, ValueError, TypeError, AttributeError):
        aside = []
    log = _supervisor_log(Path(p).with_name("issues.jsonl"))
    try:  # owner 2026-11-11 ("most of the problems ... are unexpected or unexplained"): cause and outcome per issue
        from .floor_why import annotate

        annotate(feed["issues"], list(issues) + list(aside), log, state_root(),
                 state_root() / "supervisor/line-queue.sqlite3", os.environ.get("FORGE_FLOOR_DEPLOYER_REPO"), now)
    except Exception:  # noqa: BLE001 - an explanation never hides the station
        pass
    return {"available": True, "schema": feed["schema"], "generated_at": feed["generated_at"], "age_s": age,
            "supervisor": feed["supervisor"], "budgets": feed["budgets"], "issues": issues, "set_aside": aside,
            "progress": feed.get("progress", []),  # the last good part per lineage (owner rule 2026-11-03)
            "placement": feed.get("placement"),  # autonomous line M3: acting / observing and each lineage's orders
            "log": log,
            "floor_watch": floor_watch(now)}


HISTORY_S = 7 * 86400
_HISTORY: dict = {"at": 0.0, "typical": {}, "refs": {}}


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2


def history(now: float) -> dict:
    """Typical durations of the workflow nodes and the work-product count of each phase, from the finished runs of the
    last 7 days (Fabro node visits, read-only; cached, recomputed at most every 10 minutes)."""
    if now - _HISTORY["at"] < 600:
        return _HISTORY
    durs: dict[str, list[float]] = {}
    refs: dict[tuple, tuple] = {}
    for w in glob.glob(str(state_root() / "workorders/*/workspace")):
        ws = Path(w)
        pkg, rid = ws / ".forge-run/package.json", ws / ".forge-run/fabro_run_id"
        try:
            if not pkg.is_file() or os.path.getmtime(pkg) < now - HISTORY_S:
                continue
        except OSError:
            continue
        for sid, st in (fabro_stages(rid.read_text().strip() if rid.is_file() else None, True) or {}).items():
            ms = (st.get("timing") or {}).get("wall_time_ms")
            if st.get("state") == "succeeded" and ms:
                durs.setdefault(sid.split("@")[0], []).append(ms / 1000)
        driver = (_load(ws / ".forge-run/manifest.json") or {}).get("driver")
        log = _gate_log(ws)
        for ph in PHASES:
            if not any(e.get("phase") == ph and e.get("step") == "inspect" and _result(e) == "PASS" for e in log):
                continue
            bls = sorted(glob.glob(str(ws / "configuration/baselines" / ph / "BL-*.json")))
            bl = _load(Path(bls[-1])) if bls else None
            if bl and bl.get("files"):
                t = os.path.getmtime(bls[-1])
                if t > refs.get((driver, ph), (0, 0))[0]:
                    refs[(driver, ph)] = (t, len(bl["files"]))
    _HISTORY.update(at=now, typical={n: {"s": round(_median(v)), "n": len(v), "max": round(max(v))}
                                     for n, v in durs.items()},
                    refs={k: v[1] for k, v in refs.items()})
    return _HISTORY


# The deterministic tool checks the structured author runs after its tasks, per phase (journaled tool calls,
# evidence/tool-results.jsonl). Owner 2026-11-01: "the tools phase should be a node and a cell right?" -> a cell now.
TOOLS = {"SWE.3": [("forge-build-mcp", "compile", "target build"), ("forge-build-mcp", "compile", "host build"),
                   ("forge-docs-mcp", "validate_artifact", "design and code rules"),
                   ("forge-analysis-mcp", "cppcheck", "static analysis")],
         "SWE.4": [("forge-tests-mcp", "run_unit", "unit tests"), ("forge-tests-mcp", "llvm_coverage", "coverage")],
         "SWE.5": [("forge-tests-mcp", "run_integration", "integration tests"), ("forge-sim-mcp", "run_renode", "target tests (Renode)")],
         "SWE.6": [("forge-tests-mcp", "run_robot", "target tests (Renode)")]}


OP_LABELS = {"compile": "build", "validate_artifact": "design and code rules", "cppcheck": "static analysis",
             "clang_analyze": "clang analyzer", "measure_elf": "size", "stack_usage": "stack usage",
             "validate_trace": "trace check", "run_unit": "unit tests", "llvm_coverage": "coverage",
             "run_integration": "integration tests", "run_renode": "target tests (Renode)",
             "run_robot": "target tests (Renode)", "run_mutation": "mutation tests"}


def tool_detail(ws: Path, phase: str) -> list[dict]:
    """Owner 2026-11-02 ("I would like to see how many tasks ran, like unit test, coverage etc"): every tool the phase
    author ran, in first-run order - runs, failed runs, the last status and its one-line summary (the tool's own text,
    e.g. "unit: 1 passed, 0 failed (HOST)", "line 97.96% branch 100.0%"). Display only."""
    out: dict[str, dict] = {}
    p = ws / "evidence/tool-results.jsonl"
    for line in (p.read_text().splitlines() if p.is_file() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("phase") != phase or not str(r.get("role") or "").endswith("-author") or not r.get("op"):
            continue
        res = r.get("result") or {}
        op = r["op"]
        if op == "compile":
            op = "compile:target" if "relocatable_elf" in (res.get("metrics") or {}) else "compile:host"
        d = out.setdefault(op, {"op": r["op"], "tool": OP_LABELS.get(r["op"], r["op"].replace("_", " ")), "runs": 0,
                                "failed": 0})
        if op.startswith("compile:"):
            d["tool"] = "target build" if op.endswith("target") else "host build"
        d["runs"] += 1
        d["failed"] += 0 if res.get("status") == "PASS" else 1
        d.update(status=res.get("status"), summary=str(res.get("summary") or "")[:90], at=_ts(r.get("ts_utc")))
    prog = tool_progress(ws, phase)
    for d in out.values():
        pr = prog.get(d["op"])
        if pr and pr.get("total") is not None:
            d["tests"] = {k: pr.get(k) for k in ("done", "total", "passed", "failed", "unit")}
    return list(out.values())


def tool_progress(ws: Path, phase: str) -> dict[str, dict]:
    """Owner 2026-11-01: how many tests the phase's test tools have to run and how many already ran (written by the
    tools while they run: .forge-run/tool-progress/<phase>-<op>.json). Display only."""
    out = {}
    for f in glob.glob(str(ws / ".forge-run/tool-progress" / f"{phase}-*.json")):
        rec = _load(Path(f)) or {}
        if rec.get("op"):
            out[rec["op"]] = {k: rec.get(k) for k in ("unit", "total", "done", "passed", "failed", "running", "updated")}
    return out


def tool_rounds(ws: Path, phase: str) -> list[list[dict]]:
    """The phase author's tool runs, grouped into rounds (a round starts at the phase's first tool)."""
    want = TOOLS.get(phase) or []
    if not want:
        return []
    keys = {(s_, o) for s_, o, _l in want}
    rounds: list[list[dict]] = []
    p = ws / "evidence/tool-results.jsonl"
    for line in (p.read_text().splitlines() if p.is_file() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("phase") != phase or not str(r.get("role") or "").endswith("-author") or \
                (r.get("server"), r.get("op")) not in keys:
            continue
        res = r.get("result") or {}
        label = next(lab for s_, o, lab in want if (s_, o) == (r["server"], r["op"]))
        if r["op"] == "compile":
            label = "target build" if "relocatable_elf" in (res.get("metrics") or {}) else "host build"
        if label == want[0][2] or not rounds:
            rounds.append([])
        rounds[-1].append({"tool": label, "status": res.get("status"), "at": _ts(r.get("ts_utc"))})
    return rounds


def _artifact_tally(ws: Path, phase: str, log: list[dict]) -> dict:
    """Count current work-product files. Approval requires a PASS on their current baseline."""
    from ..inspection.engine import Store

    store = Store(ws)
    try:
        created = len(store.files_of(phase))
    except OSError:
        return {"approved": None, "created": None}
    gate = next((e.get("gate") or {} for e in reversed(log)
                 if e.get("phase") == phase and e.get("step") == "inspect"), {})
    approved = 0
    if created and gate.get("decision") == "PASS":
        try:
            baseline = store.latest_baseline(phase)
            inspections = store.inspections(phase)
            inspection = inspections[-1] if inspections else {}
            if (baseline and inspection.get("verdict") == "PASS"
                    and inspection.get("inspection_id") == gate.get("reason")
                    and inspection.get("baseline_id") == baseline["baseline_id"]
                    and inspection.get("baseline_hash") == baseline["baseline_hash"]
                    and not store.stale_reason(phase, baseline)):
                approved = created
        except (OSError, ValueError, KeyError, TypeError):
            pass  # Unreadable evidence cannot establish a PASS.
    return {"approved": approved, "created": created}


def _requirement_tally(ws: Path) -> dict | None:
    """Use the latest individual verdict for each current requirement version."""
    base = ws / ".forge-run/lrtx/SWE.1"
    assembly = _load(base / "assembly.json")
    ids = assembly.get("swr") if isinstance(assembly, dict) else None
    if not isinstance(ids, dict) or not ids:
        return None
    refs = _current_phase1_refs(ws)
    if refs is None:
        return {"approved": None, "created": len(ids)}
    verdicts = {(row.get("tk"), row.get("sha")): row.get("passed") is True
                for row in _jsonl(base / "phase1/verdicts.jsonl") if isinstance(row, dict)}
    return {"approved": sum(verdicts.get(ref, False) for ref in refs), "created": len(refs)}


def _total_tallies(tallies: list[dict]) -> dict:
    totals = {}
    for key in ("approved", "created"):
        values = [tally[key] for tally in tallies]
        totals[key] = None if None in values else sum(values)
    return totals


def governance(ws: Path) -> dict | None:
    """Feature 020: the governance package of a functional-level SWE.1 (state, uncovered count, use cases, open
    points); None for an order without one."""
    man = _load(ws / ".forge-run/manifest.json") or {}
    st = _load(ws / ".forge-run/lrtx/SWE.1/governance/status.json")
    if man.get("swe1_level") != "functional" and not isinstance(st, dict):
        return None
    st = st if isinstance(st, dict) else {}
    pkg = _load(ws / "workproducts/SWE.1/governance/governance-package.json")
    pkg = pkg if isinstance(pkg, dict) else {}
    return {"state": st.get("state"), "uncovered": len(st.get("uncovered") or []),
            "use_cases": len(pkg.get("use_cases") or []), "open_points": len(pkg.get("open_points") or [])}


def order(ws: Path, now: float | None = None) -> dict:
    """One work order as the floor sees it."""
    now = now or time.time()
    man = _load(ws / ".forge-run/manifest.json") or {}
    recovery = man.get("fresh_recovery_from")
    retry_of = recovery.get("work_order") if isinstance(recovery, dict) and recovery.get("kind") == "LINE_RETRY" else None
    target = (man.get("phase_scope") or {}).get("stop_after") or "SWE.6"
    log = _gate_log(ws)
    pkg = _load(ws / ".forge-run/package.json")
    prog = progress(ws)
    phases = {}
    for ph in PHASES:
        L = [e for e in log if e.get("phase") == ph]
        calls = _calls(ws, ph)
        if not L and not calls:
            continue
        ins = [_result(e) for e in L if e.get("step") == "inspect" and _result(e) not in ("REINSPECT", None)]
        t = [x for x in (_ts(e.get("ts")) for e in L) if x]
        phases[ph] = {
            "inspections": ins, "passed": "PASS" in ins, "first_pass": bool(ins) and ins[0] == "PASS",
            "reworks": sum(1 for r in ins if r != "PASS"),  # failed inspections, each sent back for rework
            "frozen": sum(1 for e in L if e.get("step") == "author" and _result(e) == "FROZEN"),
            "rejected": sum(1 for e in L if e.get("step") == "author" and _result(e) == "REJECTED"),
            "blocked": next((str((e.get("gate") or {}).get("reason") or e.get("reason") or "")[:160]
                             for e in reversed(L) if _result(e) == "BLOCKED" and e.get("step") == "route"),
                            next((f"inspection failed ({(e.get('gate') or {}).get('reason')})" for e in reversed(L)
                                  if _result(e) == "BLOCKED"), None)),
            "last": max(t) if t else None,
            "calls": len(calls), "out_tokens": sum(c["out"] for c in calls), "model_s": round(sum(c["s"] for c in calls)),
            "carried": False,
            "last_author": next((_result(e) for e in reversed(L) if e.get("step") == "author"), None),
            "last_inspect": next((_result(e) for e in reversed(L) if e.get("step") == "inspect"
                                  and _result(e) != "REINSPECT"), None),
            "last_route": next((_result(e) for e in reversed(L) if e.get("step") == "route"), None),
        }
    created = _ts(man.get("created_at"))
    active = prog.get("active")
    rid = prog.get("fabro_run_id")
    life = fabro_lifecycle(rid) if pkg is None and rid else None
    ended = bool(life) and life.split(":")[0] in ("succeeded", "failed", "cancelled", "canceled", "aborted")
    nat = native(fabro_stages(rid, pkg is not None or ended), now) if rid else {"phases": {}, "node": None}
    for ph, n in nat["phases"].items():  # native agent phases write no task packets: Fabro has their model work
        if ph in phases and phases[ph]["calls"] == 0:
            phases[ph].update(n)
        elif ph not in phases and n["calls"]:
            phases[ph] = {"inspections": [], "passed": False, "first_pass": False, "reworks": 0, "frozen": 0,
                          "rejected": 0, "blocked": None, "last": None, "carried": False, "last_author": None,
                          "last_inspect": None, "last_route": None, **n}
    phases = {ph: phases[ph] for ph in PHASES if ph in phases}
    # structured progress stays primary; the node says where the order is. A run Fabro reports as ended has no node
    # at work, even when its last stage was left 'running' (a cancelled node)
    node = nat["node"] if pkg is None and not ended else None
    if ended:
        active = None
    worked = [ph for ph in PHASES if ph in phases and [e for e in log if e.get("phase") == ph]]
    at = active["phase"] if active else (node["phase"] if node and node["phase"] else
                                         worked[-1] if worked else list(phases)[-1] if phases else "SWE.1")
    resumed = (man.get("resumed_from") or {}).get("source_work_order")
    if resumed:  # phases carried over by --resume-from passed in the source order; not this order's work
        for ph in PHASES[:PHASES.index(at)]:
            if not [e for e in log if e.get("phase") == ph]:
                phases[ph] = {"inspections": [], "passed": True, "first_pass": False, "reworks": 0, "frozen": 0,
                              "rejected": 0, "blocked": None, "last": None, "calls": 0, "out_tokens": 0, "model_s": 0,
                              "carried": True, "last_author": None, "last_inspect": None, "last_route": None}
        phases = {ph: phases[ph] for ph in PHASES if ph in phases}
    from ..inspection import native_process_acceptance, process_acceptance

    for ph, row in phases.items():
        if acceptance := native_process_acceptance.verified(ws, ph):
            row["acceptance"] = acceptance["status"]
            row["score"] = {key: acceptance["evidence"][key] for key in ("passed", "total")}
    manual = next((ph for ph, row in phases.items() if row.get("acceptance") == process_acceptance.MANUAL), None)
    with_findings = (phases.get(target) or {}).get("acceptance") == process_acceptance.WITH_FINDINGS
    if pkg is not None:
        state = "DONE" if (phases.get(target) or {}).get("passed") or with_findings else "STOPPED"
    elif ended:
        state = "STOPPED"
    elif active or node:
        state = "RUNNING"
    else:
        newest = max([p["last"] or 0 for p in phases.values()] + [created or 0])
        state = "STOPPED" if now - newest > STALE_S else "RUNNING"
    note = None
    if state == "STOPPED" and manual:
        note = f"{manual} is waiting for human rework"
    elif state == "STOPPED":
        note = next((p["blocked"] for p in reversed(list(phases.values())) if p["blocked"]), None) or \
            (f"Fabro run ended ({life.replace(':', ', ')}) before its target phase" if ended else
             "the node stopped before the phase finished" if prog.get("stopped_visit") else "ended before its target phase")
    elif state == "RUNNING" and active:
        note = active["text"]
    elif state == "RUNNING" and node:
        note = f"{at} {node['cell']} cell: node {node['node']} ({node['model'] or 'deterministic'})" + \
            (f", {node['elapsed_s'] // 60} min in this node" if node.get("elapsed_s") else "")
    elif state == "DONE" and with_findings:
        score = phases[target]["score"]
        note = f"{target} passed with findings · {score['passed']}/{score['total']} checks passed"
    elif state == "DONE":
        rw = sum(p["reworks"] for p in phases.values())
        note = "every phase at first inspection" if all(p["first_pass"] for p in phases.values() if p["inspections"]) \
            else f"{rw} rework cycle{'s' if rw != 1 else ''}"
    artifact_phases = set(phases)
    if state == "RUNNING" and at in PHASES:
        artifact_phases.add(at)
    artifacts = {ph: _artifact_tally(ws, ph, log) for ph in artifact_phases}
    wp = {"have": artifacts[at]["created"] or 0, "phase": at} if state == "RUNNING" and at in artifacts else None
    eta = None
    if state == "RUNNING":  # owner 2026-11-14 "add the whole-order eta too"
        from .order_eta import order_eta
        try:
            eta = order_eta(ws, active, now)
        except Exception:  # noqa: BLE001 - an estimate never hides the order
            eta = None
    tools = {ph: tool_rounds(ws, ph) for ph in TOOLS if ph in phases}
    tool_prog = {ph: tool_progress(ws, ph) for ph in TOOLS if ph in phases}
    detail = {ph: tool_detail(ws, ph) for ph in TOOLS if ph in phases}
    newest_task = max([_ts((_load(Path(f)) or {}).get("at")) or 0
                       for f in glob.glob(str(ws / ".forge-run/lrtx" / at / "packets/*.json"))] + [0])
    last_progress = max([p["last"] or 0 for p in phases.values()]
                        + [newest_task, nat.get("last_progress_at") or 0])
    return {"wo": man.get("work_order") or ws.parent.name, "part": man.get("driver"), "target": target, "at": at,
            "state": state, "note": note, "created": created, "phases": phases, "active": active, "node": node, "wp": wp,
            "requirement_set": prog.get("requirement_set"), "artifacts": artifacts, "requirements": _requirement_tally(ws),
            "eta": eta, "native_running_observed": life == "running",
            "tools": tools, "progress": tool_prog, "tool_detail": detail, "newest_task": newest_task,
            "last_progress_at": last_progress or None,
            "resumed_from": resumed, "retry_of": retry_of if isinstance(retry_of, str) else None,
            "newest": max([p["last"] or 0 for p in phases.values()] + [created or 0]),
            "governance": governance(ws), "swe1_level": man.get("swe1_level")}


STEP = {"FROZEN": "passed", "PASS": "passed", "INJECTED": "passed", "UNCHANGED": "passed", "REJECTED": "rejected",
        "REWORK": "rejected", "BLOCKED": "stopped"}
WAIT_FOR = {"tool": None, "governance": "the tool changer", "author": "the tool changer", "freeze": "the author cell", "inspector": "the freeze gate",
            "gate": "the inspection cell", "router": "the inspection gate"}


def _tool_cell(phase: str, run: dict | None, here: list[dict], a: dict) -> dict | None:
    """The tool station: the phase's deterministic tool runs (last round per tool: passed / failed / pending)."""
    want = TOOLS.get(phase)
    if not want:
        return None
    rounds = (run or {}).get("tools", {}).get(phase) or []
    last = rounds[-1] if rounds else []
    labels = [lab for _s, _o, lab in want]
    state, why = "idle", None
    if run is not None:
        failed = [t for t in last if t["status"] not in ("PASS", None)]
        tools_newer = bool(last) and max(t["at"] or 0 for t in last) >= (run.get("newest_task") or 0)
        if a.get("checking") and (not last or tools_newer or not failed):
            state = "working"
        elif failed:
            state = "rework"
            why = "found " + ", ".join(t["tool"] for t in failed) + " issues; the author repairs them"
        else:
            state = "waiting"
    seen = {t["tool"]: t["status"] for t in last}
    steps = [{"label": lab, "status": "passed" if seen.get(lab) == "PASS" else "failed" if lab in seen else "pending"}
             for lab in labels]
    prog = (run or {}).get("progress", {}).get(phase) or {}
    tests = None
    for (_s, op, lab), st in zip(want, steps):
        pr = prog.get(op)
        if pr and pr.get("total") is not None:
            st["tests"] = {k: pr.get(k) for k in ("done", "total", "passed", "failed", "unit")}
            if pr.get("running") or tests is None or (pr.get("updated") or 0) > (tests.get("updated") or 0):
                tests = {"label": lab, **st["tests"], "running": bool(pr.get("running")), "updated": pr.get("updated")}
                if pr.get("running"):
                    break
        elif pr and pr.get("running"):
            tests = {"label": lab, "done": 0, "total": None, "unit": pr.get("unit"), "running": True}
            break
    detail = ((run or {}).get("tool_detail") or {}).get(phase) or []
    if run is not None and not detail and why is None:
        why = f"no {phase} tool run yet in this order: the author writes the work products first" + \
            (f" ({a['done']} of {a['total']} {a.get('unit') or 'tasks'} done)" if a.get("total") else "")
    allr = [d for o in here for d in ((o.get("tool_detail") or {}).get(phase) or [])]
    return {"id": "tools", "name": "Tool station", "tag": "qualified tools, deterministic", "state": state,
            "detail": detail,
            "bar": {"kind": "tools", "steps": steps, "round": len(rounds), "tests": tests} if run is not None
            else {"kind": "idle"},
            "why": why, "what": "Builds and checks the work products: " + ", ".join(labels) + ".",
            "counters": [["tool runs", sum(d["runs"] for d in allr)], ["failed", sum(d["failed"] for d in allr)],
                         ["tools", len({d["tool"] for d in allr})]]}


def _bar(cell: str, run: dict | None, a: dict, nd: dict | None, at_cell: str | None, phase: str, now: float) -> dict:
    """The cell's bar: measured task progress, a time estimate against the node's typical duration, a step of a
    deterministic check, or waiting/idle. Every bar says which kind it is."""
    if run is None:
        return {"kind": "idle"}
    if (cell == "author" and phase == "SWE.1" and (requirement_set := run.get("requirement_set"))
            and (at_cell != "author" or requirement_set["assembling"])):
        steps = [step.copy() for step in requirement_set["steps"]]
        if requirement_set["assembling"]:
            current = next((step for step in steps[:2] if step["status"] == "pending"), None)
        elif at_cell == "freeze":
            current = next((step for step in steps[2:] if step["status"] == "pending"), None)
        else:
            current = None
        if current is not None:
            current["status"] = "running"
        return {"kind": "requirements", "steps": steps}
    if a and cell == at_cell and a.get("total"):
        return {"kind": "measured", "done": a.get("done"), "total": a.get("total"), "unit": a.get("unit"),
                "eta": a.get("eta_utc"), "eta_at": a.get("eta_at"),
                "sub": (a.get("check_text") or "running the tool checks (build, static analysis)") if a.get("checking") else None}
    if a and cell == at_cell:  # the structured author/inspector at work, its total not known yet: time, never "waiting"
        return {"kind": "estimate", "elapsed_s": a.get("elapsed_s") or 0, "node": f"{phase} {a.get('step')}"}
    if nd and cell == at_cell:
        if cell in ("freeze", "gate", "router"):
            return {"kind": "step", "step": "checking", "node": nd["node"]}
        typ = history(now)["typical"].get(nd["node"])
        el = nd.get("elapsed_s") or 0
        bar = {"kind": "estimate", "elapsed_s": el, "node": nd["node"]}
        if typ and typ["s"]:
            bar.update(pct=min(95, round(el / typ["s"] * 100)), typical_s=typ["s"], n=typ["n"], over=el > typ["s"])
            bar.update(node_eta(el, typ, now))
        if cell == "author" and run.get("wp"):
            ref = history(now)["refs"].get((run.get("part"), phase))
            bar["work_products"] = {"have": run["wp"]["have"], "expect": ref}
        return bar
    p = run["phases"].get(phase) or {}
    last = {"freeze": p.get("last_author"), "gate": p.get("last_inspect"), "router": p.get("last_route")}.get(cell)
    if last in STEP:  # the router's REWORK is a repair it granted, not a rejection
        return {"kind": "step", "step": "rework" if cell == "router" and last == "REWORK" else STEP[last], "decision": last}
    return {"kind": "waiting", "for": "the tool station" if cell == "freeze" and phase in TOOLS else WAIT_FOR.get(cell)}


def node_eta(elapsed: float, typ: dict, now: float) -> dict:
    """Owner 2026-11-14 "review the eta for all the cells": the ETA of a node timed against its earlier runs - its
    start plus the typical (median) duration while it is within it, then its start plus the longest earlier run
    (basis "longest"); past every earlier run there is no honest end time and the bar says so (basis "past_longest")."""
    start = now - elapsed
    if elapsed < typ["s"]:
        at, basis = start + typ["s"], "typical"
    elif typ.get("max") and elapsed < typ["max"]:
        at, basis = start + typ["max"], "longest"
    else:
        return {"eta": None, "eta_at": None, "eta_basis": "past_longest"}
    return {"eta": time.strftime("%H:%M", time.gmtime(at)), "eta_at": round(at), "eta_basis": basis}


def _cells(phase: str, orders: list[dict], now: float | None = None) -> list[dict]:
    """The hall's cells, their state now, and today's counters."""
    here = [o for o in orders if phase in o["phases"] and not o["phases"][phase]["carried"]]
    run = next((o for o in orders if o["state"] == "RUNNING" and o["at"] == phase), None)
    a = (run or {}).get("active") or {}
    stopped_recent = next((o for o in sorted(orders, key=lambda o: -(o["phases"].get(phase, {}).get("last") or 0))
                           if o["state"] == "STOPPED" and o["at"] == phase), None) if run is None else None
    agg = lambda k: sum(o["phases"][phase][k] for o in here)  # noqa: E731
    reworking = run is not None and any(o is run and o["phases"].get(phase, {}).get("reworks") for o in here)
    step = a.get("step")
    nd = (run or {}).get("node") if not a else None  # a native agent node at work (Fabro run state)
    at_cell = {"author": "author", "inspect": "inspector"}.get(step) if a else (nd or {}).get("cell")

    def state(cell: str) -> str:
        if run is None:
            return "stopped" if stopped_recent is not None and cell == "router" else "idle"
        if cell == at_cell:
            return "rework" if cell == "author" and reworking else "working"
        return "ready" if cell == "tool" else "waiting"
    job = None
    if run is not None:
        wo = run["wo"].replace("WO-F014-", "")
        if a.get("current"):
            job = f"{wo} · now {a['current']}"
        elif a.get("checking"):
            job = f"{wo} · all {a.get('total')} tasks valid, " + ("assembly and checks" if phase == "SWE.1" else "tool checks")
        elif nd and step_sentence(nd["node"]):
            job = f"{wo} · {step_sentence(nd['node'])}" + (f" ({nd['elapsed_s'] // 60} min)" if nd.get("elapsed_s") else "")
        elif nd:
            job = f"{wo} · node {nd['node']}" + (f", {nd['elapsed_s'] // 60} min" if nd.get("elapsed_s") else "")
        else:
            job = wo
    prog = {"done": a.get("done"), "total": a.get("total"), "unit": a.get("unit"), "eta": a.get("eta_utc"), "eta_at": a.get("eta_at")} if a else None
    speed = None
    rs = recent_speed(now or time.time()) if run is not None and run.get("state") == "RUNNING" else None
    if rs and rs.get("tok_s"):
        speed = rs["tok_s"]
    elif nd and nd.get("tok_s"):
        speed = nd["tok_s"]
    elif run is not None:
        out = run["phases"].get(phase, {})
        if out.get("model_s"):
            speed = round(out["out_tokens"] / out["model_s"])
    short = lambda m: "Ornith 35B" if m and "ornith" in m.lower() else (m or "").split(":")[0].replace("qwen", "Qwen")  # noqa: E731
    tags = cell_tags()
    author_tag = f"{short(nd['model'])}, native agent" if nd and nd["cell"] == "author" and nd.get("model") else tags["author"]
    insp_tag = f"{short(nd['model'])}, native agent" if nd and nd["cell"] == "inspector" and nd.get("model") else tags["inspector"]
    per_h = None
    if a.get("done") and a.get("elapsed_s"):
        per_h = round(a["done"] / (a["elapsed_s"] / 3600), 1)
    insp = [o for o in here if o["phases"][phase]["inspections"]]
    now = now or time.time()
    bar = lambda cell: _bar(cell, run, a, nd, at_cell, phase, now)  # noqa: E731
    cells = [
        {"id": "tool", "bar": bar("tool"), "name": "Tool changer", "tag": tags["tool"], "state": state("tool"),
         "what": tags["tool_what"], "counters": []},
        {"id": "author", "bar": bar("author"), "name": "Author cell", "tag": author_tag, "state": state("author"),
         "job": job if at_cell == "author" else None, "progress": prog if step == "author" else None,
         "speed": {"tok_s": speed, "per_h": per_h, "unit": a.get("unit"), "model": (rs or {}).get("model")}
         if at_cell == "author" else None,
         "what": "Writes the work products, one task at a time.",
         "counters": [["calls", agg("calls")], ["output tokens", agg("out_tokens")], ["model hours", round(agg("model_s") / 3600, 1)]]},
        {"id": "freeze", "bar": bar("freeze"), "name": "Freeze gate", "tag": "deterministic check", "state": state("freeze"),
         "job": job if at_cell == "freeze" and nd else None,
         "what": "Checks format, coverage and obligations, then freezes the baseline.",
         "counters": [["frozen", agg("frozen")], ["rejected", agg("rejected")]]},
        {"id": "inspector", "bar": bar("inspector"), "name": "Inspection cell", "tag": insp_tag, "state": state("inspector"),
         "job": job if at_cell == "inspector" else None, "progress": prog if step == "inspect" else None,
         "speed": {"tok_s": speed, "per_h": None, "unit": None, "model": (rs or {}).get("model")}
         if at_cell == "inspector" and (nd or rs) else None,
         "what": "Independent review of every checklist item against the frozen baseline.",
         "counters": [["orders inspected", len(insp)]]},
        {"id": "gate", "bar": bar("gate"), "name": "Inspection gate", "tag": "deterministic check", "state": state("gate"),
         "job": job if at_cell == "gate" and nd else None,
         "what": "Records PASS or sends the findings back for rework.",
         "counters": [["first pass", f"{sum(1 for o in insp if o['phases'][phase]['first_pass'])}/{len(insp)}"],
                      ["reworks", agg("reworks")]]},
        {"id": "router", "bar": bar("router"), "name": "Rework router", "tag": "deterministic", "state": state("router"),
         "job": job if at_cell == "router" and nd else None,
         "why": stopped_recent["note"] if stopped_recent is not None else None,
         "what": "Grants another repair cycle, or stops an order that is stuck.",
         "counters": [["repairs granted", agg("reworks")], ["stopped", sum(1 for o in here if o["state"] == "STOPPED"
                                                                             and o["at"] == phase)]]},
    ]
    tc = _tool_cell(phase, run, here, a)
    if tc is not None:
        cells.insert(2, tc)  # between the author cell and the freeze gate
    gc = _governance_cell(phase, run, here, nd, at_cell, job, now)
    if gc is not None:
        cells.insert([c["id"] for c in cells].index("author"), gc)  # feature 020: before the author cell
    return cell_forecast(cells, at_cell if run is not None else None, (run or {}).get("eta"))


FLOW = ("author", "tools", "freeze", "inspector", "gate", "router")  # the loop an order walks in a hall
MODEL_CELLS = ("author", "inspector")


def cell_forecast(cells: list[dict], at_cell: str | None, order_eta: dict | None) -> list[dict]:
    """Owner 2026-11-15 ("ETA is still not being calculated in runtime in all the cells"): a forecast on every waiting
    cell of the hall with the running order, from the cell at work (recomputed on every load). Walking the loop from
    the cell at work, the cells up to and including the next model cell - and the tool changer that loads its model -
    are reached when the cell at work ends: next_at = its ETA (deterministic checks take seconds). Cells after that
    model cell wait on a step whose length is not known yet: by_at = the whole-order ETA, the latest they are needed."""
    if at_cell is None:
        return cells
    by = {c["id"]: c for c in cells}
    work = by.get(at_cell)
    t = (work or {}).get("bar", {}).get("eta_at") if work else None
    order_at = (order_eta or {}).get("at")
    present = [i for i in FLOW if i in by]
    if at_cell not in present:
        return cells
    k = present.index(at_cell)
    loop = present[k + 1:] + present[:k]
    soon, after = [], []
    for i in loop:  # everything after the first model cell reached waits on that model step
        (after if after or (soon and soon[-1] in MODEL_CELLS) else soon).append(i)
    if "tool" in by and any(i in MODEL_CELLS for i in soon):
        soon.append("tool")
    for i in soon + after:
        bar = by[i].setdefault("bar", {})
        if i in soon and t:
            bar.update(next_at=t, next_after=work.get("name"), by_at=None)
        elif order_at:
            bar.update(next_at=None, next_after=None, by_at=order_at)
    return cells


def _governance_cell(phase: str, run: dict | None, here: list[dict], nd: dict | None, at_cell: str | None,
                     job: str | None, now: float) -> dict | None:
    """Feature 020 (owner 2026-11-12): the governance step of a functional-level SWE.1 as a cell of its own - the
    model writes the package, a deterministic check proves its coverage; shown only in the SWE.1 hall and only when
    the running order or an order of the hall is functional."""
    if phase != "SWE.1":
        return None
    mine = [o for o in ([run] if run is not None else []) + here if o.get("swe1_level") == "functional"
            or o.get("governance")]
    if not mine:
        return None
    subject = run if run is not None and (run.get("swe1_level") == "functional" or run.get("governance")) else None
    g = (subject or {}).get("governance") or {}
    working = subject is not None and at_cell == "governance"
    why = None
    if working:
        bar, state = _bar("governance", subject, {}, nd, at_cell, phase, now), "working"
    elif g.get("state") == "COVERAGE_PASS":
        bar, state = {"kind": "step", "step": "passed", "decision": "COVERAGE_PASS"}, "done"
    elif g.get("state") == "COVERAGE_FAIL":
        n = g.get("uncovered") or 0
        bar, state = {"kind": "step", "step": "rejected", "decision": "COVERAGE_FAIL"}, "stopped"
        why = f"{n} in-scope item{'s' if n != 1 else ''} uncovered: the SWE.1 author did not start"
    elif subject is not None:
        bar, state = {"kind": "waiting", "for": WAIT_FOR["governance"]}, "waiting"
    else:
        bar, state = {"kind": "idle"}, "idle"
    passed = sum(1 for o in here if (o.get("governance") or {}).get("state") == "COVERAGE_PASS")
    return {"id": "governance", "bar": bar, "name": "Governance cell", "tag": "model step + coverage check",
            "state": state, "job": job if working else None, "why": why,
            "what": "Writes the module's governance package (input register, actors, use cases, open points), then "
                    "checks that every in-scope function and RM feature is in a use case or an open point.",
            "counters": [["packages passed", passed], ["use cases", g.get("use_cases") or 0],
                         ["open points", g.get("open_points") or 0]]}


def _focus_state(o: dict, ph: str) -> str:
    """A hall's state for one order: out of its route, carried over, working, done, stopped or pending."""
    route = PHASES[:PHASES.index(o["target"]) + 1] if o.get("target") in PHASES else list(PHASES)
    if ph not in route:
        return "out"
    p = o["phases"].get(ph)
    if p and p.get("carried"):
        return "carried"
    if o["state"] == "RUNNING" and o["at"] == ph:
        return "working"
    if p and p.get("passed"):
        return "done"
    if o["state"] == "STOPPED" and o["at"] == ph:
        return "stopped"
    return "pending"


def floor(now: float | None = None, since: float | None = None, focus: str | None = None) -> dict:
    """The shift (every order since `since`, default 00:00 UTC), or with `focus` (a work order id or its suffix) the
    halls and cells of that one order; shift KPIs and the order list are always the whole shift."""
    now = now or time.time()
    start = shift_start(now, since)
    orders = []
    from ..inspection.swe1_reassessment import floor_summary

    for w in glob.glob(str(state_root() / "workorders/*/workspace")):
        ws = Path(w)
        staged = ws.parent / "unit-verification"
        if (staged / "order.json").is_file():
            from . import swe4_floor

            try:
                row = swe4_floor.view(staged, start, focus)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                row = {"wo": ws.parent.name, "state": "UNKNOWN", "note": "SWE.4 checkpoint unavailable",
                       "phases": {}, "at": "SWE.4", "target": "SWE.4"}
            if row:
                orders.append(row)
            continue
        grouped = ws.parent / "detailed-design"
        if (grouped / "order.json").is_file():
            from . import swe3_floor

            try:
                row = swe3_floor.view(grouped, start, focus)
            except (OSError, ValueError, TypeError, KeyError):
                row = {"wo": ws.parent.name, "state": "UNKNOWN", "note": "SWE.3 checkpoint unavailable",
                       "phases": {}, "at": "SWE.3", "target": "SWE.3"}
            if row:
                orders.append(row)
            continue
        # owner 2026-11-03 ("local is not in the floor monitor?"): a native-node order (HAL) writes no gate log and no
        # structured visit state until its first gate, so its launch (fabro_run_id) and tool progress count as activity
        marks = [ws / ".forge-run/gates/gate-log.jsonl", ws / ".forge-run/fabro_run_id",
                 *map(Path, glob.glob(str(ws / ".forge-run/lrtx/*/visit-state.json"))),
                 *map(Path, glob.glob(str(ws / ".forge-run/tool-progress/*")))]
        newest = max((os.path.getmtime(p) for p in marks if p.is_file()), default=0)
        if newest < start:
            continue
        try:
            row = order(ws, now)
            if row["state"] == "STOPPED" and row["target"] == "SWE.1" and (summary := floor_summary(ws)):
                row.update(state="DONE", note=summary)
                row["phases"]["SWE.1"].update(passed=True, blocked=None)
            orders.append(row)
        except Exception as exc:  # noqa: BLE001 - one unreadable order never hides the floor
            orders.append({"wo": ws.parent.name, "state": "UNKNOWN", "note": f"{type(exc).__name__}", "phases": {},
                           "at": "SWE.1", "target": "SWE.1"})
    from . import swe2_acceptance

    for run in (state_root() / "workorders").glob("*/architecture"):
        if (run / swe2_acceptance.RECORD).is_file():
            observed = swe2_acceptance.floor_order(run, start, focus)
            if observed:
                orders.append(observed)
    orders.sort(key=lambda o: o.get("created") or 0)
    sel = next((o for o in orders if focus and (o["wo"] == focus or o["wo"].endswith(focus))), None)
    scope = [sel] if sel else orders
    halls = []
    for ph in PHASES:
        here = [o for o in scope if ph in o["phases"] and not o["phases"][ph]["carried"]]
        insp = [o for o in here if o["phases"][ph]["inspections"]]
        passed = [o for o in here if o["phases"][ph]["passed"]]
        running = [o for o in scope if o["state"] == "RUNNING" and o["at"] == ph]
        stopped = [o for o in here if o["state"] == "STOPPED" and o["at"] == ph]
        cyc = []
        for o in passed:
            prev = [o["phases"][p]["last"] for p in PHASES[:PHASES.index(ph)] if p in o["phases"] and o["phases"][p]["last"]]
            entry = max(prev) if prev else o.get("created")
            if entry and o["phases"][ph]["last"]:
                cyc.append((o["phases"][ph]["last"] - entry) / 60)
        # owner 2026-11-01 ("Shift view + order focus"): in the shift view a hall lights up only while an order is in it;
        # what happened earlier is history, not a light. In the order focus, the hall shows that order's state in it.
        if sel:
            state = _focus_state(sel, ph)
        else:
            state = "working" if running else "history" if passed or stopped else "idle"
        counted = [o for o in scope if sel or not o["phases"].get(ph, {}).get("carried")]
        artifacts = [o["artifacts"][ph] for o in counted if ph in o.get("artifacts", {})]
        requirements = []
        if ph == "SWE.1":
            # A fresh line retry replaces its predecessor's tally as soon as the retry enters the view.
            replaced = {o["retry_of"] for o in counted if o.get("retry_of") and o["retry_of"] != o["wo"]}
            requirements = [o["requirements"] for o in counted if o["wo"] not in replaced and o.get("requirements")]
        staged = next(iter(reversed(running or here)), None) if ph == "SWE.4" and state != "out" else None
        staged_cells = staged.get("swe4_cells") if staged else None
        generic_scope = [o for o in scope if not o.get("swe4_cells")] if ph == "SWE.4" else scope
        halls.append({"id": ph, "name": HALL_NAMES[ph], "state": state, "entered": len(here), "passed": len(passed),
                      "artifacts": _total_tallies(artifacts),
                      "requirements": _total_tallies(requirements) if requirements else None,
                      "inspected": len(insp), "first_pass": sum(1 for o in insp if o["phases"][ph]["first_pass"]),
                      "reworks": sum(o["phases"][ph]["reworks"] for o in here), "stopped": len(stopped),
                      "cycle_min": round(sum(cyc) / len(cyc)) if cyc else None,
                      "running": [o["wo"].replace("WO-F014-", "") for o in running],
                      # owner 2026-11-09 ("I dont see the cells"): a just-launched order has no gate entry yet
                      "cells": staged_cells or (_cells(ph, generic_scope, now) if (here or running) and state != "out" else [])})
        if ph == "SWE.2" and state != "out":
            # Show one order's actual SWE.2 steps, even when the shift has several orders.
            aligned = next((row for row in reversed(running or here) if row.get("swe2_progress")), None)
            if aligned:
                halls[-1]["swe2_progress"] = aligned["swe2_progress"]
        if ph == "SWE.3" and state != "out":
            latest = next(iter(reversed(running or here)), None)
            if latest and latest.get("swe3_cells"):
                halls[-1]["cells"] = latest["swe3_cells"]
    done = [o for o in orders if o["state"] == "DONE"]
    model_s = sum(p["model_s"] for o in orders for p in o["phases"].values())
    out_tokens = sum(p["out_tokens"] for o in orders for p in o["phases"].values())
    h1 = next(h for h in halls if h["id"] == "SWE.1")
    line = None
    for o in orders:
        if o["state"] == "RUNNING" and (o.get("node") or {}).get("tok_s"):
            line = o["node"]["tok_s"]
        elif o["state"] == "RUNNING" and o["phases"].get(o["at"], {}).get("model_s"):
            p = o["phases"][o["at"]]
            line = round(p["out_tokens"] / p["model_s"])
    if line is None and any(o["state"] == "RUNNING" for o in orders):
        line = (recent_speed(now) or {}).get("tok_s")
    ship = ("pending" if sel.get("target") == "SWE.6" else "out") if sel else "idle"
    halls.append({"id": "SHIP", "name": HALL_NAMES["SHIP"], "state": ship, "entered": 0, "passed": 0, "inspected": 0,
                  "first_pass": 0, "reworks": 0, "stopped": 0, "cycle_min": None, "running": [], "cells": [],
                  "note": "Offline review candidates only; nothing is released."})
    try:
        sup = supervisor_station(now)
    except Exception as exc:  # noqa: BLE001 - the supervisor station never hides the floor
        sup = {"available": False, "reason": f"STATION_ERROR:{type(exc).__name__}"}
    from .factory_monitor import snapshot

    resource_station = station(now)
    try:
        monitor = snapshot(sup, orders, resource_station, recent_speed(now), now=now)
    except (OSError, ValueError, TypeError, KeyError):
        monitor = {"available": False, "reason": "RUNTIME_OBSERVATION_UNKNOWN"}
    from .owner_lane_panel import cre, deployer, owner_lane

    def _safe_deployer(fn):  # owner 2026-11-08: the self-healing story never hides the floor
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "reason": f"DEPLOYER_ERROR:{type(exc).__name__}"}

    try:  # owner 2026-11-07: the owner lane and self-healing panel never hides the floor either
        lane = owner_lane(now)
    except Exception as exc:  # noqa: BLE001
        lane = {"available": False, "reason": f"OWNER_LANE_ERROR:{type(exc).__name__}"}
    from .maintenance_status import observe
    from .floor_efficiency import observation
    from .floor_production import observation as production_observation

    recovery = observe(os.environ.get("FORGE_FLOOR_MAINTENANCE_RECEIPT"))
    active_orders = [row for row in orders if row["state"] == "RUNNING"]
    kpi_order = sel or (active_orders[0] if len(active_orders) == 1 else None)
    review_kpi = kpi_order.get("review_kpi") if kpi_order else None
    if kpi_order and not review_kpi:
        counts = kpi_order.get("requirements") or {}
        if type(counts.get("created")) is int and type(counts.get("approved")) is int:
            review_kpi = {"unit": "Requirements", "total": counts["created"], "approved": counts["approved"]}
        else:
            steps = (kpi_order.get("swe2_progress") or {}).get("cells", [])
            totals = next((step.get("totals") for step in steps if step.get("id") == "independent_inspection"), None)
            if totals and totals["total"]:
                review_kpi = {"unit": "Architecture checks", "total": totals["total"], "reviewed": totals["judged"],
                              "approved": totals["passed"]}
    return {"schema": "forge-c/factory-floor/1", "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            "supervisor": sup,
            "monitor": monitor,
            "maintenance_recovery": recovery,
            "factory_performance": production_observation(now),
            "owner_lane": lane,
            "cre": cre(),
            "deployer": _safe_deployer(deployer),
            "shift_start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start)),
            "kpis": {"on_floor": sum(1 for o in orders if o["state"] == "RUNNING"), "completed": len(done),
                     "orders": len(orders), "fpy_swe1": [h1["first_pass"], h1["inspected"]],
                     # owner SWE.2 review 2026-11-11: the first-pass yield of every hall, not only SWE.1
                     "fpy_by_hall": {h["id"]: [h["first_pass"], h["inspected"]] for h in halls if h["id"] in PHASES},
                     "reworks": sum(h["reworks"] for h in halls), "stopped": sum(1 for o in orders if o["state"] == "STOPPED"),
                     "model_hours": round(model_s / 3600, 1), "out_tokens": out_tokens, "line_tok_s": line,
                     "station": resource_station,
                     "review": review_kpi,
                     "efficiency": observation(kpi_order["wo"] if kpi_order else None, now)},
            "halls": halls,
            "focus": None if sel is None else {
                "wo": sel["wo"], "part": sel.get("part"), "target": sel.get("target"), "state": sel["state"],
                "at": sel["at"], "note": sel.get("note"), "resumed_from": sel.get("resumed_from"), "eta": sel.get("eta"),
                "phases_passed": sum(1 for p in sel["phases"].values() if p["passed"]),
                "phases_in_route": len(PHASES[:PHASES.index(sel["target"]) + 1]) if sel.get("target") in PHASES else 6,
                "reworks": sum(p["reworks"] for p in sel["phases"].values()),
                "model_hours": round(sum(p["model_s"] for p in sel["phases"].values()) / 3600, 1),
                "out_tokens": sum(p["out_tokens"] for p in sel["phases"].values()),
                "elapsed_min": round((now - sel["created"]) / 60) if sel.get("created") and sel["state"] == "RUNNING" else None},
            "orders": [{k: o.get(k) for k in ("wo", "part", "target", "at", "state", "note", "resumed_from", "eta")} |
                       {"route": {ph: ("carried" if v["carried"] else "ok" if v["passed"]
                                       else "run" if o["state"] == "RUNNING" and o["at"] == ph
                                       else "no" if o["state"] == "STOPPED" and o["at"] == ph else "—")
                                  for ph, v in o["phases"].items()}} for o in orders]}
