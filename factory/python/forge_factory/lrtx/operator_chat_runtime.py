"""Bounded non-AI operator adapter, executed with the live factory's pinned PYTHONPATH.

No shell, no arbitrary module/path from chat, no policy change, no new campaign authority. This file is an operator
entry point, never an AI tool. Repair agents retain their existing SKILL/MCP/isolation/independent gate path.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys


def execute(request):
    from forge_factory.afo import dashboard_api, operations

    kind, arg = request["kind"], request["argument"]
    if kind == "track":
        import sqlite3
        from forge_factory.afo.queue import default_path
        receipt = request["receipt"]
        with sqlite3.connect(default_path().resolve().as_uri() + "?mode=ro", uri=True, timeout=3) as c:
            if receipt.get("order_id"):
                row = c.execute("SELECT state,terminal_reason FROM afo_work_orders WHERE order_id=?", (receipt["order_id"],)).fetchone()
                if not row:
                    return {"state": "UNKNOWN", "answer": "Submitted order is missing from the authoritative queue.", "receipt": receipt}
                status = "COMPLETED" if row[0] == "READY_FOR_OFFLINE_REVIEW" else "BLOCKED" if row[0] in ("BLOCKED", "REJECTED_INTAKE") else "DISPATCHED"
                return {"state": status, "answer": "Factory queue reports " + row[0] + (": " + row[1] if row[1] else "") + ". Offline review remains separate from release.", "receipt": receipt}
            row = c.execute("SELECT record FROM afo_local_agent_jobs WHERE job_id=?", (receipt.get("job_id"),)).fetchone()
        if not row:
            return {"state": "UNKNOWN", "answer": "Maintainer job is missing from the authoritative queue.", "receipt": receipt}
        job = json.loads(row[0])
        state = job.get("state", "UNKNOWN")
        status = "CANDIDATE_READY" if state == "SUCCEEDED" else "BLOCKED" if state in ("FAILED", "CANCELLED", "BLOCKED") else "DISPATCHED"
        return {"state": status, "answer": "Maintainer job reports " + state + ". Candidate creation does not prove independent validation or deployment.", "receipt": {**receipt, "job_state": state}}
    reason = ("Owner chat " + request["id"] + ": " + request["message"])[:200]
    if kind in ("pause", "resume", "drain"):
        if not operations.configured():
            return {"state": "BLOCKED", "answer": "Durable operations intent is not configured; no legacy control bypass was used."}
        # Direct Plant Floor access is owner-authorized; the existing intent records the executing OS account.
        # Do not invent a bearer identity when the browser no longer supplies a credential.
        value = dashboard_api.control(kind, "owner-chat", reason)
        return {"state": "COMPLETED", "answer": {"pause": "New admissions are paused; in-flight work can finish.",
                "drain": "The queue is draining; in-flight work can reach a safe point.",
                "resume": "Admissions are enabled; each run still passes its normal preflight."}[kind],
                "receipt": {"control": value, "intent": operations.Intent().read()}}
    if kind == "run":
        templates = request.get("templates") or {}
        entry = templates.get(arg)
        if not re.fullmatch(r"[a-z0-9-]{1,60}", arg) or not isinstance(entry, dict):
            return {"state": "BLOCKED", "answer": "This driver request is recorded, but no approved run template matches it. "
                    "Available templates: " + (", ".join(sorted(templates)) or "none") + ". The running campaign is unchanged."}
        # Templates are OS-owned operator configuration, never paths or envelopes supplied by a model/chat message.
        from forge_factory.afo.cli import approve
        from forge_factory.afo.policy import load
        from forge_factory.afo.queue import Store
        from forge_factory.common import REPO_ROOT
        import hashlib
        raw = Path(entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError("APPROVED_TEMPLATE_CHANGED")
        eff = load()
        oid, created = Store().submit(json.loads(raw), repo=REPO_ROOT,
                                      max_queued=int(eff.get("queue.max_queued_orders", 0)),
                                      approve=lambda env: approve(env, eff))
        return {"state": "DISPATCHED", "answer": "Driver request accepted into the governed queue; this is not a started-run receipt.",
                "receipt": {"order_id": oid, "created": created}}
    if kind in ("fix", "improve"):
        # Only an already verified case can reach the existing maintenance dispatcher. Owner prose never becomes
        # a fabricated FACTORY_CODE_DEFECT or a trusted agent system prompt.
        if not re.fullmatch(r"mnt-[a-zA-Z0-9-]{1,80}", arg):
            return {"state": "BLOCKED", "answer": "Request saved. Execution needs a verified maintainer case ID in the reference field. "
                    "Free-text fixes and improvements are not automatically granted access to the live factory."}
        from forge_factory.afo import local_agent, maintainer, runtime
        from forge_factory.afo.policy import load
        from forge_factory.afo.queue import Store
        case_path = maintainer.case_dir(arg) / "case.json"
        if not case_path.is_file():
            return {"state": "BLOCKED", "answer": "No verified maintainer case exists with this ID; request retained."}
        case = json.loads(case_path.read_text())
        store, eff = Store(), load()
        order = store.order(case["incident"]["order_id"])
        if not order or order["state"] != "WAITING_EXTERNAL_CHANGE" or not local_agent.authorized(order, eff):
            return {"state": "BLOCKED", "answer": "The existing factory policy does not authorize maintenance for this case now."}
        attempts = store.attempts(order["order_id"])
        if not attempts:
            raise ValueError("CASE_HAS_NO_ATTEMPT")
        job = local_agent.prepare(store, order, attempts[-1]["attempt_id"], "afo-factory-maintainer", case_path,
                                  runtime.workspace_of(attempts[-1]), eff)
        job = local_agent.poll(store, order, job, eff)
        return {"state": "DISPATCHED", "answer": "The scoped maintainer job was handed to the factory. "
                "Its candidate still needs independent validation and the ordinary promotion gates.",
                "receipt": {"job_id": job["job_id"], "job_state": job["state"], "case_id": arg}}
    raise ValueError("ACTION_NOT_ALLOWED")


def main():
    try:
        request = json.loads(sys.stdin.read(32769))
        value = execute(request)
    except Exception as exc:
        # Policy codes are safe, bounded identifiers. Never return traceback, file contents, stdout or secrets.
        code = str(getattr(exc, "code", type(exc).__name__))
        code = code if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", code) else type(exc).__name__
        value = {"state": "UNKNOWN", "answer": "Factory returned " + code + ". Request retained; reconcile any effect before retrying."}
    print(json.dumps(value))


if __name__ == "__main__":
    main()
