"""Shared constants, imports and helpers of the forge-c-hi conductor (see conduct.py)."""
from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
SKILLS = HERE.parents[2]
sys.dont_write_bytecode = True  # never write __pycache__ into the installed skills (scope gate)
sys.path.insert(0, str(SKILLS / "hi-gates" / "scripts"))

from forge_hi import __version__, answers, api, authorship, code_gates, gate_result, gates, governance, scope, trace  # noqa: E402
from forge_hi.api import compact  # noqa: E402
from forge_hi.config import REFS, ConfigError, effective_rigor, find_root, load_profile, load_project, schema, stage_order, stages  # noqa: E402,E501
from forge_hi.io import canonical, read_json, sha256_file, write_json, write_text  # noqa: E402
from forge_hi.jsonschema_lite import validate  # noqa: E402
from forge_hi.provenance import new_run_id, provenance, utc_now  # noqa: E402

REWORK_SEVERITIES = ("blocking", "major")
FIX_BATCH = 10   # gate issues per fix-gates call
PROGRAM_BATCH = 4   # the same when each issue asks for a test program
# A harness prints why the account refuses a call on standard output, which is not recorded (it may hold model text).
# Full-V attempt 3 pass 25 stopped on a limit with an empty `stderr_tail`. Only the cause is kept, never the text.
# Kiro CLI (kiro.dev/docs/cli/headless): a throttled run ends with errorType ThrottlingException / THROTTLING.
USAGE_LIMIT = re.compile(r"(?:hit|reached|exceeded) (?:your|the) [^\n]{0,40}limit|usage limit|rate limit|quota exceeded"
                         r"|ThrottlingException|\bTHROTTLING\b", re.I)
# Pass 67: with the inspector on the API, every call ended in 2 s: "Credit balance is too low" (HTTP 400).
# Pass 76: the OpenAI API answered Codex "Quota exceeded. Check your plan and billing details." - no credit, not a
# limit that resets.
NO_CREDIT = re.compile(r"credit balance is too low|insufficient[_ ]quota|billing (?:hard )?limit"
                       r"|quota exceeded\. check your plan and billing", re.I)
# Full-V attempt 3 pass 24: each set round fixed one statement of a limit and left its copies in other items
# contradicting it, so the next set inspection found the same defect elsewhere until the rework limit.
CONSISTENT = ("Before you change a limit, value, order or rule, search the whole workproduct for every other statement "
              "of it, in items, decisions and open points, and make all of them agree in this call; change nothing "
              "else. Replace the outdated text, do not add a correction next to it, and where you can, state a value "
              "in one item only and cite that item's id elsewhere. Item text says what holds now: no finding ids, "
              "no history of earlier versions.")
SUSPECT_BATCH = 3  # changed-upstream items per update call in a stage that writes code or tests
SAME_TEXT = 0.5  # word-sequence similarity above which two findings under one key are the same defect
# gate issues the author gets back as fix-gates rounds; the code gates belong to the stages that write code or tests
# (full-V run T068: sw-design ended with a build error and an out-of-bounds access the author was never shown)
DET_GATES = ("validate", "quality", "trace", "doc-sources", "governance", "build", "static-analysis", "unit-test",
             "coverage", "verification")
GOV_PHASES = ("governance", "fix-governance")


class Blocked(Exception):
    pass


def last_json_object(text: str):
    """The last top-level JSON object in a reply (models may add prose or code fences around it)."""
    dec, i, found = json.JSONDecoder(), 0, None
    while True:
        i = text.find("{", i)
        if i < 0:
            return found
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict):
            found = obj
        i = end


def rel(root: Path, p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(p)


def harness_cause(out: str) -> str:
    """Why a harness call failed, from the harness's own fields only (never the model's text): the `subtype` of a
    Claude Code result object, or the type of a Codex error event. Empty when the output gives none."""
    s = (out or "").strip()
    found = ""
    for ln in ([s] if s.startswith("{") and "\n" not in s else s.splitlines()):
        try:
            doc = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        if doc.get("type") == "result" and (doc.get("is_error") or doc.get("subtype", "success") != "success"):
            sub = str(doc.get("subtype") or "")
            status = doc.get("api_error_status")
            found = (f"api_error_{status}" if isinstance(status, int) else "") if sub in ("", "success") else sub
            found = found or "error"
        elif doc.get("type") in ("error", "turn.failed"):
            found = str(doc["type"])
    return found if re.fullmatch(r"[a-z_.\-]{1,40}", found) else ("error" if found else "")


def unwrap_reply(out: str) -> tuple[str, dict | None]:
    """The model's reply text and the call's usage when the harness wraps them (owner 2026-11-29: "show the cost on
    the floor"): Claude Code `--output-format json` (one result object with `usage` and `total_cost_usd`) and Codex
    `exec --json` (an event stream: agent messages and `turn.completed` usage). Anything else is the reply as it is."""
    s = (out or "").strip()
    try:
        doc = json.loads(s)
    except ValueError:
        doc = None
    if isinstance(doc, dict) and doc.get("type") == "result" and "result" in doc:
        u = doc.get("usage") or {}
        cached = int(u.get("cache_read_input_tokens") or 0)
        return str(doc.get("result") or ""), {
            "prompt_tokens": int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + cached,
            "cached_prompt_tokens": cached, "completion_tokens": int(u.get("output_tokens") or 0),
            "cost_usd": doc.get("total_cost_usd")}
    lines = [ln for ln in s.splitlines() if ln.startswith("{")]
    events = []
    for ln in lines:
        try:
            events.append(json.loads(ln))
        except ValueError:
            continue
    if events and any(e.get("type") == "turn.completed" or e.get("type") == "thread.started" for e in events
                      if isinstance(e, dict)):
        texts = [e["item"].get("text") or "" for e in events if isinstance(e, dict) and e.get("type") == "item.completed"
                 and isinstance(e.get("item"), dict) and e["item"].get("type") == "agent_message"]
        use = {"prompt_tokens": 0, "cached_prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0}
        seen = False
        for e in events:
            if isinstance(e, dict) and e.get("type") == "turn.completed" and isinstance(e.get("usage"), dict):
                seen, u = True, e["usage"]
                use["prompt_tokens"] += int(u.get("input_tokens") or 0)
                use["cached_prompt_tokens"] += int(u.get("cached_input_tokens") or 0)
                use["completion_tokens"] += int(u.get("output_tokens") or 0)
                use["reasoning_tokens"] += int(u.get("reasoning_output_tokens") or 0)
        return (texts[-1] if texts else ""), (dict(use, cost_usd=None) if seen else None)
    return out or "", None


def _terminate(signum, _frame):
    raise SystemExit(128 + signum)  # unwinds through run_role's finally, which clears .hi/active-role.json
