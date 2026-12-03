"""Owner 2026-11-11 ("most of the problems in the what happened section of the dashboard are unexpected or
unexplained"): the plain cause and outcome of each supervisor issue, read from the line's own records.

The Line Conductor's feed (pinned code, never touched) gives many issues a code the floor cannot word: UNCLASSIFIED for a
phase that stopped on a gate rule the classifier has no rule for (context-limit refusals, a contract that is not JSON),
ABANDONED_NO_LIVE_RUN for a try the line replaced, PHASE_WALL_GUARD_EXCEEDED. The facts are on disk: the gate-log entry
the issue cites, the earlier rejections of that gate log, the gateway's refused requests in the line queue, the later
tries of the same part and the factory fixes the deployer installed. This module turns those into:
  why:   what stopped the try ("the interface contract file it wrote was not valid JSON; the same rejection came back
         twice, so the line stopped retrying");
  after: what happened next ("try L46C passed the architecture step after the factory fix "..." (CAPA-243) went in").
Deterministic, read-only, model-free: only codes and identifiers are read, never agent or model prose. A fact that is
not on disk is left out; an issue with nothing to add keeps the floor's previous wording."""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import time
from pathlib import Path

PHASE_WORD = {"SWE.1": "requirements", "SWE.2": "architecture", "SWE.3": "detailed design", "SWE.4": "unit test",
              "SWE.5": "integration", "SWE.6": "qualification"}
# gate rejection issue codes -> plain words (first match wins; at most two distinct ones are shown)
ISSUE_WORDS = [
    (r"^CONTRACT_NOT_JSON", "the interface contract file it wrote was not valid JSON"),
    (r"^CONTRACT_CALL_DOES_NOT_COMPILE", "calls in its interface contract did not compile"),
    (r"^CONTRACT_FUNCTION_NOT_ALLOCATED", "functions in its interface contract were not tied to a requirement"),
    (r"^CONTRACT_MISSING", "it did not write the interface contract"),
    (r"^CONTRACT_", "its interface contract broke a contract rule"),
    (r"^ARCH:SWR_NOT_ALLOCATED", "some requirements were not allocated in the architecture"),
    (r"^ARCH:LAYER_NOT_SEPARATE", "the architecture did not keep the driver layers apart"),
    (r"^ARCH:", "the architecture broke a structure rule"),
    (r"^MISSING_REQUIRED_OUTPUT:(?P<f>[^\s:;]+)", "it did not deliver {f}"),
    (r"^REQUIRED_TOOL_NOT_PASS:(?P<op>\w+)", "the {op} check did not pass"),
    (r"^(?:UNIT|CODE|IT|UT|VT):", "the traceability checks found gaps"),
    (r"^AGENT_OUTPUT_", "its reply did not follow the required format"),
]
# the line queue's terminal reason of a stopped order -> plain words (used when the gate log has nothing to say)
TERMINAL_WORDS = [
    (r"^CONTINUED_AS:(?P<wo>\S+)", "a defect was traced to an earlier step's output, so the line sent the work back "
                                    "to the {step} step (try {wo}) to fix it there first"),
    (r"^LINE_RECOVERY_OWNER_CHANGE_REQUIRED", "automatic recovery could not fix it: the cause was in the factory's own "
                                              "code, which needed a fix"),
    (r"^PHASE_VERDICT:NO:[^:]+:INFRA:(?P<code>\w+)", "the run stopped on an infrastructure problem ({code}) before it "
                                                       "finished"),
    (r"^AUTHORITATIVE_DATABASE_SCHEMA_UNAVAILABLE", "the line could not read its run database, so it stopped this try"),
    (r"^FABRO_RUN_CANCELLED_BY_OWNER", "the run was cancelled by hand from the owner side, not by the line"),
    (r"^FABRO_RUN_CANCELLED", "the run was cancelled before it finished"),
]
_STEM = re.compile(r"^(WO-[A-Z0-9]+-SWE\d-[A-Z0-9]+-\d+-L\d+)[A-Z]*$")
_CACHE: dict = {"at": 0.0, "key": None, "val": {}}
CACHE_S = 60


def _words(code: str) -> str | None:
    for rx, text in ISSUE_WORDS:
        m = re.match(rx, code)
        if m:
            g = {k: v.replace("_", " ").rsplit(".", 1)[0] for k, v in m.groupdict().items() if v}
            return text.format(**g)
    return None


def terminal_words(reason: str | None) -> str | None:
    for rx, text in TERMINAL_WORDS:
        m = re.match(rx, reason or "")
        if m:
            g = {k: (_short(v) if k == "wo" else v.replace("_", " ").lower()) for k, v in m.groupdict().items() if v}
            if "wo" in g:
                ph = re.search(r"-SWE(\d)-", m.group("wo"))
                g["step"] = PHASE_WORD.get(f"SWE.{ph.group(1)}", "earlier") if ph else "earlier"
            return text.format(**g)
    return None


def _short(wo: str | None) -> str:
    return (wo or "").rsplit("-", 1)[-1]


def _gate_entries(state: Path, wo: str) -> list[dict]:
    p = state / "workorders" / wo / "workspace/.forge-run/gates/gate-log.jsonl"
    out = []
    try:
        for line in p.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return out


def _stop_reason(reason: str) -> str | None:
    r = reason or ""
    if r.startswith("STUCK"):
        return "the same rejection came back twice, so the line stopped retrying"
    if "rework budget exhausted" in r:
        return "it used all its rework rounds without passing"
    if r.startswith("INS-"):
        return "the reviewer did not accept it"
    return None


def _refusals(c: sqlite3.Connection | None, wo: str) -> int:
    if c is None:
        return 0
    try:
        jobs = [json.loads(r[0]).get("job_id") for r in
                c.execute("SELECT record FROM afo_product_jobs WHERE record LIKE ?", (f"%/{wo}/%",))]
        n = 0
        for j in jobs:
            if j:
                n += c.execute("SELECT count(*) FROM afo_execution_evidence WHERE job_id=? AND kind LIKE "
                               "'REQUEST_REFUSAL%' AND record LIKE '%CAPABILITY_LIMIT%'", (j,)).fetchone()[0]
        return n
    except (sqlite3.Error, ValueError, TypeError):
        return 0


def gate_why(state: Path, wo: str, phase: str | None, c: sqlite3.Connection | None) -> str | None:
    """The cause of a phase that stopped on its gate, from the order's gate log and refused requests."""
    entries = [e for e in _gate_entries(state, wo) if not phase or e.get("phase") in (phase, None)]
    if not entries:
        return None
    causes: list[str] = []
    n = _refusals(c, wo)
    if n:
        causes.append(f"the AI's conversation grew past the model's context limit ({n} request"
                      f"{'' if n == 1 else 's'} refused)")
    for e in reversed(entries):  # the newest rejection first
        if e.get("step") == "author" and e.get("result") == "REJECTED":
            for code in e.get("issues") or []:
                w = _words(str(code))
                if w and w not in causes:
                    causes.append(w)
            break
    if not n and any((e.get("gate") or {}).get("reason") == "NO_BASELINE" for e in entries) and not causes:
        causes.append("the AI stopped before it wrote a result")
    stop = next((_stop_reason((e.get("gate") or {}).get("reason")) for e in reversed(entries)
                 if (e.get("gate") or {}).get("decision") == "BLOCKED"), None)
    if not causes and not stop:
        return None
    return ", and ".join(causes[:2]) + ("; " + stop if stop and causes else stop or "")


def _orders(c: sqlite3.Connection | None) -> list[tuple]:
    if c is None:
        return []
    try:
        rows = c.execute("SELECT request_id, state, terminal_reason, created_epoch, envelope FROM afo_work_orders "
                         "ORDER BY created_epoch").fetchall()
    except sqlite3.Error:
        return []
    out = []
    for rid, state, reason, at, env in rows:
        try:
            rev = str((json.loads(env or "{}") or {}).get("git_revision") or "")
        except (ValueError, TypeError):
            rev = ""
        out.append((rid, state, reason, at, rev if re.fullmatch(r"[0-9a-f]{7,40}", rev) else ""))
    return out


def fixes_between(repo: str | None, rev_a: str, rev_b: str) -> list[str]:
    """The factory fixes (non-merge commits naming a CAPA) in rev_b that rev_a did not have, newest first."""
    if not (repo and rev_a and rev_b) or rev_a == rev_b:
        return []
    try:
        out = subprocess.run(["git", "-C", repo, "log", "--no-merges", "--format=%s", f"{rev_a}..{rev_b}"],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    names = []
    for subj in out.splitlines():
        capa = re.findall(r"CAPA-\d+", subj)
        if not capa or subj.startswith(("window:", "Merge")):
            continue
        name = re.sub(r"^\w+(\([^)]*\))?!?:\s*", "", subj)
        name = re.sub(r"\s*\((?:CAPA-\d+(?:\.\.\d+)?[, ]*)+\)\s*$", "", name)
        name = re.sub(r"^CAPA-\d+[:\s]+", "", name).strip()
        names.append(f"\u201c{name}\u201d ({capa[0]})" if name else capa[0])
    return names


def after(wo: str, phase: str | None, orders: list[tuple], repo: str | None,
          superseded: str | None) -> str | None:
    """What happened next to the part: the later try that passed this phase, and the factory fixes installed between."""
    m = _STEM.match(wo or "")
    mine = next((o for o in orders if o[0] == wo), None)
    if m and mine:
        later = [o for o in orders if o[0] != wo and _STEM.match(o[0] or "") and _STEM.match(o[0]).group(1) == m.group(1)
                 and (o[3] or 0) > (mine[3] or 0)]
        passed = next((o for o in later if str(o[2] or "") == f"PHASE_VERDICT:PASS:{phase}"), None)
        step = PHASE_WORD.get(phase or "", "this")
        if passed:
            fixes = fixes_between(repo, mine[4], passed[4])
            via = ""
            if fixes:
                more = f" and {len(fixes) - 2} more" if len(fixes) > 2 else ""
                via = f" after the factory fix{'es' if len(fixes) > 1 else ''} {' and '.join(fixes[:2])}{more} went in"
            return f"try {_short(passed[0])} passed the {step} step{via}"
        running = next((o for o in later if o[1] in ("RUNNING", "ADMITTED", "QUEUED", "VALIDATING")), None)
        if running:
            return f"try {_short(running[0])} is working on the {step} step now"
    if superseded:
        return f"the line replaced it with try {_short(superseded)}"
    return None


def explain(issue: dict, state: Path, c, orders, repo) -> dict:
    code, wo, phase = str(issue.get("error_code") or ""), issue.get("wo") or "", issue.get("phase")
    ev = issue.get("evidence") or []
    superseded = next((str(e.get("ref") or "").rsplit("/", 1)[-1] for e in ev if e.get("kind") == "superseded_by"), None)
    why = None
    if code == "ABANDONED_NO_LIVE_RUN":
        why = "this try sat for 6 hours without a running job, so it was set aside"
    elif code == "PHASE_WALL_GUARD_EXCEEDED":
        why = "the step ran past its 6-hour time limit"
    elif code == "RUN_NOT_COMPLETED":
        n = _refusals(c, wo) if wo else 0
        if n:
            why = (f"the AI's conversation grew past the model's context limit ({n} request{'' if n == 1 else 's'} "
                   "refused), so the run could not finish")
    elif any(e.get("kind") == "gate_log" for e in ev) or code in ("UNCLASSIFIED", "REWORK_BUDGET_EXHAUSTED"):
        why = gate_why(state, wo, phase, c) if wo else None
    if not why and wo:  # the order's own terminal reason in the line queue
        why = terminal_words(next((o[2] for o in orders if o[0] == wo), None))
    m = re.match(r"INSPECTION_FAIL:([A-Z0-9]+-\d+)", code)
    if m:
        item = f"the reviewer kept failing checklist item {m.group(1)}"
        why = f"{item}; {why}" if why else item
    out = {}
    if why:
        out["why"] = why
    nxt = after(wo, phase, orders, repo, superseded) if wo else None
    if nxt:
        out["after"] = nxt
    return out


def annotate(all_issues: list[dict], shown: list[dict], log: list[dict], state: Path, queue: Path,
             repo: str | None, now: float | None = None) -> None:
    """Adds `why` / `after` to the shown issues and to the supervisor log records (by issue_id). Cached for CACHE_S."""
    now = now or time.time()
    key = tuple(sorted((i.get("issue_id"), i.get("status"), i.get("updated_at")) for i in all_issues))
    if _CACHE["key"] == key and now - _CACHE["at"] < CACHE_S:
        val = _CACHE["val"]
    else:
        try:
            c = sqlite3.connect(f"file:{queue}?mode=ro", uri=True, timeout=2)
        except sqlite3.Error:
            c = None
        try:
            orders = _orders(c)
            val = {i.get("issue_id"): explain(i, state, c, orders, repo) for i in all_issues}
        finally:
            if c is not None:
                c.close()
        _CACHE.update(at=now, key=key, val=val)
    for rec in list(shown) + list(log):
        x = val.get(rec.get("issue_id")) or {}
        for k in ("why", "after"):
            if x.get(k):
                rec[k] = x[k]
