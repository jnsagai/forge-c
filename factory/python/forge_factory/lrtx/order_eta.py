"""Whole-order ETA of a running SWE.1 order (owner 2026-11-14: "add the whole-order eta too").

A two-phase SWE.1 order (feature 018) passes three stages: the author writes the set (order start -> first
per-requirement verdict), the per-requirement inspection with its reworks (-> start of the set inspection) and the set
inspection with every later loop (-> package). Finished SWE.1 orders on this line give each stage's minutes per
requirement; the running order's remaining time is its current stage's expectation less what it already spent there,
plus the later stages' expectations, all scaled by the pace (geometric mean of its ratios) this order showed against the earlier orders on its
finished stages. The current stage never counts less than the step at work (its measured ETA) plus the steps that must
still follow it inside the stage (a set inspection after a set-rework loop). The band comes from the faster and slower
quarter of the earlier orders. Read-only; recomputed at most every 10 minutes for the history, on every load for the
running order.

Live progress (owner 2026-11-14: "why the eta is still not updating in real time?"): while the step at work covers the
order's current stage (the author stage's units, the first per-requirement inspection's requirements) and has done at
least LIVE_MIN_FRACTION of them, the stage's remaining time blends the history (weight 1-f) with this order's own pace
(elapsed / f, weight f), and that live pace joins the finished stages' ratios in the factor for the later stages. The
order ETA so moves with every unit judged instead of holding still while the order is near the earlier orders' pace."""
from __future__ import annotations

import glob
import math
import os
import re
import time
from pathlib import Path

from .progress_api import _jsonl, _load, _ts, state_root

STAGES = ("author", "per-requirement", "set")
HISTORY_TTL_S = 600
FACTOR_BOUNDS = (0.5, 3.0)
LIVE_MIN_FRACTION = 0.1
_HIST: dict = {"at": 0.0, "rates": {}, "set_inspect": [], "n": 0}


def marks(ws: Path) -> dict:
    """Order start, first per-requirement verdict, set-inspection start and first set decision, end and set size."""
    b = Path(ws) / ".forge-run/lrtx/SWE.1"
    created = _ts((_load(Path(ws) / ".forge-run/manifest.json") or {}).get("created_at"))
    verdicts = sorted(t for t in (_ts(v.get("at")) for v in _jsonl(b / "phase1/verdicts.jsonl")) if t)
    ins = [(t, r.get("status")) for r in _jsonl(b / "inspections.jsonl") if (t := _ts(r.get("at")))]
    ins.sort()
    v1 = verdicts[0] if verdicts else None
    s1 = max((t for t in verdicts if t < ins[0][0]), default=None) if ins and verdicts else None
    decided = next((t for t, s in ins if s and s != "CONTINUE"), None)
    pkg = Path(ws) / ".forge-run/package.json"
    end = os.path.getmtime(pkg) if pkg.is_file() else None
    n = len((_load(b / "assembly.json") or {}).get("swr") or {}) or None
    return {"created": created, "v1": v1, "s1": s1, "decided": decided, "end": end, "n": n}


_ATTEMPT = re.compile(r"^(WO-[A-Z0-9-]+-L\d+)([A-Z]{0,2})$")


def earlier_size(wo: str) -> int | None:
    """A retry (L51B) still authoring has no set yet: the size of its series' newest earlier attempt that assembled one
    (the same work order, so the same scope) until its own assembly exists."""
    m = _ATTEMPT.match(wo or "")
    if not m or not m.group(2):
        return None
    best = None
    for w in glob.glob(str(state_root() / "workorders" / (m.group(1) + "*") / "workspace")):
        name = Path(w).parent.name
        if name == wo or not _ATTEMPT.match(name) or _ATTEMPT.match(name).group(1) != m.group(1):
            continue
        a = Path(w) / ".forge-run/lrtx/SWE.1/assembly.json"
        if a.is_file() and (best is None or a.stat().st_mtime > best[0]):
            n = len((_load(a) or {}).get("swr") or {})
            if n:
                best = (a.stat().st_mtime, n)
    return best[1] if best else None


def _q(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    i = (len(xs) - 1) * q
    lo = int(i)
    return xs[lo] + (xs[min(lo + 1, len(xs) - 1)] - xs[lo]) * (i - lo)


def history(now: float, exclude: str | None = None) -> dict:
    """Per-requirement seconds of each stage over the finished SWE.1 orders of the line (cached 10 min)."""
    if now - _HIST["at"] < HISTORY_TTL_S and _HIST.get("exclude") == exclude:
        return _HIST
    per: dict[str, list[float]] = {s: [] for s in STAGES}
    set_inspect: list[float] = []
    set_inspect_per_req: list[float] = []
    orders = 0
    for w in glob.glob(str(state_root() / "workorders/*-SWE1-*/workspace")):
        if exclude and Path(w).parent.name == exclude:
            continue
        m = marks(Path(w))
        if not (m["end"] and m["created"] and m["v1"] and m["s1"] and m["n"]) or not m["created"] < m["v1"] <= m["s1"] < m["end"]:
            continue
        orders += 1
        per["author"].append((m["v1"] - m["created"]) / m["n"])
        per["per-requirement"].append((m["s1"] - m["v1"]) / m["n"])
        per["set"].append((m["end"] - m["s1"]) / m["n"])
        if m["decided"] and m["decided"] > m["s1"]:
            set_inspect.append(m["decided"] - m["s1"])
            set_inspect_per_req.append((m["decided"] - m["s1"]) / m["n"])
    _HIST.update(at=now, exclude=exclude, n=orders, set_inspect=set_inspect,
                 set_inspect_per_req=set_inspect_per_req,
                 rates={s: {q: _q(v, q) for q in (0.25, 0.5, 0.75)} for s, v in per.items() if v})
    return _HIST


def inspection_prior(ws: Path, total: int, started: float | None, now: float) -> float | None:
    """Seconds per criterion before live completions exist; use this order, then same-line history."""
    ws = Path(ws)
    if not total or started is None or ws.parent.parent.resolve() != (state_root() / "workorders").resolve():
        return None
    m = marks(ws)
    if m["s1"] and m["decided"] and m["s1"] < m["decided"] <= started:
        return (m["decided"] - m["s1"]) / total
    h = history(now, exclude=ws.parent.name)
    samples = h.get("set_inspect_per_req") or []
    if not m["n"] or len(samples) < 2:
        return None
    return _q(samples, 0.5) * m["n"] / total


def order_eta(ws: Path, active: dict | None, now: float | None = None) -> dict | None:
    """The running SWE.1 order's ETA: {at, hhmm, low, high, stage, basis}, or None without a basis."""
    now = time.time() if now is None else now
    if active and str(active.get("phase") or "").startswith("SWE.") and active.get("phase") != "SWE.1":
        return phase_order_eta(Path(ws), active, now)
    if not active or active.get("phase") != "SWE.1":
        return None
    ws = Path(ws)
    m = marks(ws)
    # The first set review has no inspections.jsonl record until it makes
    # progress. Its open visit already proves the transition out of phase 1.
    if not m["s1"] and m["v1"] and active.get("step") == "inspect" and active.get("stage") != "per-requirement":
        elapsed = active.get("elapsed_s")
        if type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0:
            start = now - elapsed
            if m["v1"] <= start <= now:
                m = {**m, "s1": start}
    n = m["n"] or ((active.get("requirements") or {}).get("forecast")) or earlier_size(ws.parent.name)
    h = history(now, exclude=ws.parent.name)
    if not n or not m["created"] or h["n"] < 2 or len(h["rates"]) < len(STAGES):
        return None
    stage = "author" if not m["v1"] else "per-requirement" if not m["s1"] else "set"
    k = STAGES.index(stage)
    bounds = [m["created"], m["v1"], m["s1"]]
    # the pace this order showed on its finished stages against the earlier orders' median
    ratios = [(bounds[i + 1] - bounds[i]) / (h["rates"][STAGES[i]][0.5] * n)
              for i in range(k) if h["rates"][STAGES[i]][0.5] > 0]
    f, elapsed = live_fraction(stage, active), now - bounds[k]
    review_live = stage == "set" and not m["decided"]
    if stage == "set" and (not review_live or not h.get("set_inspect_per_req")):
        f = None  # A later set-rework loop is not progress through the whole stage.
    own_total = elapsed / f if f and elapsed > 0 else None
    if own_total and review_live:
        # Reviewing the set is not the whole remaining order: retain the
        # historical allowance for subsequent repairs instead of predicting PASS.
        previous_factor = math.prod(ratios) ** (1 / len(ratios)) if ratios else 1.0
        previous_factor = min(max(previous_factor, FACTOR_BOUNDS[0]), FACTOR_BOUNDS[1])
        first_review = _q(h["set_inspect_per_req"], 0.5) * n
        own_total += max(h["rates"]["set"][0.5] * n - first_review, 0.0) * previous_factor
    if own_total and h["rates"][stage][0.5] > 0:
        ratios.append(own_total / (h["rates"][stage][0.5] * n))
    factor = math.prod(ratios) ** (1 / len(ratios)) if ratios else 1.0  # geometric mean: a 2x and a 0.5x cancel
    factor = min(max(factor, FACTOR_BOUNDS[0]), FACTOR_BOUNDS[1])
    step_left = active.get("eta_s") or 0
    # inside the set stage, a step that is not the set inspection itself (a set-rework loop) still has a set inspection
    # after it: this order's own first set inspection, else the earlier orders' median
    tail = 0.0
    if stage == "set" and not (active.get("step") == "inspect" and active.get("stage") != "per-requirement"):
        own = (m["decided"] - m["s1"]) if m["decided"] and m["s1"] and m["decided"] > m["s1"] else None
        tail = own or (_q(h["set_inspect"], 0.5) if h["set_inspect"] else 0.0)
    out = {}
    for q in (0.25, 0.5, 0.75):
        left = 0.0
        for i in range(k, len(STAGES)):
            exp = h["rates"][STAGES[i]][q] * n * factor
            if i == k:
                stage_left = exp - elapsed
                if own_total:
                    stage_left = (1 - f) * max(stage_left, 0.0) + f * (own_total - elapsed)
                left += max(stage_left, step_left + tail)
            else:
                left += exp
        out[q] = now + left
    at = out[0.5]
    return {"at": round(at), "hhmm": time.strftime("%H:%M", time.gmtime(at)), "low": round(out[0.25]),
            "high": round(out[0.75]), "stage": stage, "factor": round(factor, 2), "orders": h["n"], "n": n,
            "live": round(f, 2) if own_total else None,
            "basis": f"{h['n']} earlier SWE.1 orders, per requirement ({n} requirements); this order at "
                     f"{factor:.1f}x their pace; now in the {stage} stage"
                     + (f", live {round(100 * f)}% of the current review done; includes historical time for further rework"
                        if own_total and review_live else f", live {round(100 * f)}% of the stage done" if own_total else "")}


def live_fraction(stage: str, active: dict) -> float | None:
    """The share of the order's current stage the step at work has done, when that step covers the stage: the author
    step in the author stage, the per-requirement inspection, or a set review. The caller limits set progress to
    the first review and retains the rework allowance. None below LIVE_MIN_FRACTION or without counts."""
    covers = (stage == "author" and active.get("step") == "author") or \
             (stage == "per-requirement" and active.get("stage") == "per-requirement") or \
             (stage == "set" and active.get("step") == "inspect" and active.get("stage") != "per-requirement")
    try:
        done, total = float(active.get("done") or 0), float(active.get("total") or 0)
    except (TypeError, ValueError):
        return None
    if not covers or total <= 0 or done <= 0:
        return None
    f = min(done / total, 1.0)
    return f if f >= LIVE_MIN_FRACTION else None


_PHASE_HIST: dict = {}


def phase_durations(phase: str, now: float, exclude: str | None = None) -> list[float]:
    """Order start -> package seconds of the finished orders of one later phase on this line (cached 10 min)."""
    key = (phase, exclude)
    hit = _PHASE_HIST.get(key)
    if hit and now - hit[0] < HISTORY_TTL_S:
        return hit[1]
    out = []
    for w in glob.glob(str(state_root() / f"workorders/*-SWE{phase[-1]}-*/workspace")):
        if exclude and Path(w).parent.name == exclude:
            continue
        created = _ts((_load(Path(w) / ".forge-run/manifest.json") or {}).get("created_at"))
        pkg = Path(w) / ".forge-run/package.json"
        if created and pkg.is_file() and os.path.getmtime(pkg) > created and phase_passed(Path(w), phase):
            out.append(os.path.getmtime(pkg) - created)
    _PHASE_HIST[key] = (now, out)
    return out


def phase_passed(ws: Path, phase: str) -> bool:
    """The phase's inspection gate passed in this order (orders that ended on a launch, input or stack failure within
    minutes are not a duration of the phase's work)."""
    for r in _jsonl(Path(ws) / ".forge-run/gates/gate-log.jsonl"):
        if r.get("phase") == phase and r.get("step") == "inspect" and (r.get("gate") or {}).get("decision") == "PASS":
            return True
    return False


def phase_order_eta(ws: Path, active: dict, now: float) -> dict | None:
    """Owner 2026-11-14 ("add the whole-order eta too"), later phases (SWE.2..SWE.6): the order's start plus the median
    duration of the finished orders of the same phase on this line, never before the step at work ends; the band from
    the faster and slower quarter. No per-item model: those phases have no requirement count to scale by."""
    phase = active["phase"]
    durs = phase_durations(phase, now, exclude=Path(ws).parent.name)
    created = _ts((_load(Path(ws) / ".forge-run/manifest.json") or {}).get("created_at"))
    if len(durs) < 2 or not created:
        return None
    floor = now + (active.get("eta_s") or 0)
    out = {q: max(created + _q(durs, q), floor) for q in (0.25, 0.5, 0.75)}
    at = out[0.5]
    return {"at": round(at), "hhmm": time.strftime("%H:%M", time.gmtime(at)), "low": round(out[0.25]),
            "high": round(out[0.75]), "stage": phase, "factor": 1.0, "orders": len(durs), "n": None,
            "basis": f"{len(durs)} earlier {phase} orders on this line, start to package; now at the "
                     f"{active.get('step') or 'current'} step"}
