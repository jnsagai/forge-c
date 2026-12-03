"""Plant Floor chat: direct access, durable requests, read-only observations and bounded commands.

No polling calls a model. Optional local AI is called only for an explicit owner question, through the existing
gateway (including its busy/admission refusal). It has no tools or command authority. Never start/swap an engine.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ..events.redact import redact_obj, redact_text

KINDS = {"question", "pause", "resume", "drain", "run", "fix", "improve"}
ID = re.compile(r"^[a-zA-Z0-9-]{8,80}$")
HERE = Path(__file__).resolve()
PAGE = HERE.parents[1] / "dashboard/static/operator-chat.html"
SKILL = HERE.parents[4] / "factory/skills/operator-chat/SKILL.md"
LIMIT = 32768


def bounded_json(url, *, data=None, timeout=12, headers=None, limit=2 * 1024 * 1024):
    if urlparse(url).hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("LOCAL_ENDPOINT_REQUIRED")
    req = Request(url, data=json.dumps(data).encode() if data is not None else None,
                  headers={"Content-Type": "application/json", **(headers or {})})
    with urlopen(req, timeout=timeout) as response:
        raw = response.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("REPLY_TOO_LARGE")
    return json.loads(raw)


def observation(floor_url):
    """Select public facts; never read workproducts, prompts, credentials or guardian authorities."""
    f = bounded_json(floor_url.rstrip("/") + "/floor.json")
    orders = f.get("orders") or []
    active = [o for o in orders if o.get("state") == "RUNNING"]
    halls = []
    for h in f.get("halls") or []:
        cells = [{k: c.get(k) for k in ("id", "state", "tag", "bar")} for c in h.get("cells", [])
                 if c.get("state") in ("working", "rework", "stopped")]
        if cells:
            halls.append({"phase": h.get("id"), "cells": cells})
    sup = f.get("supervisor") or {}
    owner = f.get("owner_lane") or {}
    value = {"observed_at": f.get("updated_at"), "orders": (active + [o for o in orders if o not in active])[:12],
             "active_cells": halls, "supervisor": {k: sup.get(k) for k in ("available", "state", "issues")},
             "owner_lane": {k: owner.get(k) for k in ("available", "control", "ladder", "guardian")},
             "station": (f.get("kpis") or {}).get("station"), "monitor": f.get("monitor")}
    return redact_obj(value)[0]


def answer_facts(text, facts):
    """Fast grounded answers remain available while all GPU slots belong to engineering work."""
    active = [o for o in facts["orders"] if o.get("state") == "RUNNING"]
    lines = ["Observation: " + str(facts.get("observed_at") or "timestamp unavailable")]
    if active:
        for o in active:
            e = o.get("eta") or {}
            lines.append(f"{o.get('wo')}: {o.get('note') or o.get('state')}.")
            if e:
                lines.append(f"Whole-order estimate ~{e.get('hhmm')} UTC on the factory clock; {e.get('basis')}. "
                             "Further reworks can move this estimate.")
    else:
        lines.append("The current observation reports no running order.")
    topic = text.casefold()
    if any(x in topic for x in ("model", "modelo", "gpu", "hardware")):
        station = facts.get("station") or {}
        lines.append("Reported model station: " + json.dumps(station, ensure_ascii=False)[:1200])
    if any(x in topic for x in ("issue", "problem", "fix", "erro", "blocked", "stopp", "parad")):
        lines.append("Recorded supervisor issues: " + json.dumps(facts.get("supervisor"), ensure_ascii=False)[:1200])
    if any(x in topic for x in ("queue", "fila", "next", "autonom", "supervisor")):
        lines.append("Queue / owner lane: " + json.dumps(facts.get("owner_lane"), ensure_ascii=False)[:1200])
    lines.append("For an order, select its action. Fixes need a verified maintainer case; driver runs need an approved template.")
    return "\n\n".join(lines)[:3500]


def answer_local_ai(text, facts, gateway, model, previous=()):
    skill = SKILL.read_text()
    if "version: 1.0.1" not in skill:
        raise ValueError("CHAT_SKILL_VERSION_INVALID")
    payload = {"model": model, "stream": False, "max_tokens": 700, "temperature": 0.2,
               "chat_template_kwargs": {"enable_thinking": False},
               "messages": [{"role": "system", "content": skill},
                            {"role": "user", "content": json.dumps({"observation": facts,
                              "previous_owner_messages": list(previous)[-4:], "question": text}, ensure_ascii=False)}]}
    if len(json.dumps(payload).encode()) > 32768:
        raise ValueError("CHAT_CONTEXT_TOO_LARGE")
    reply = bounded_json(gateway.rstrip("/") + "/v1/chat/completions", data=payload, timeout=90, limit=65536)
    raw = reply["choices"][0]["message"].get("content") or ""
    # Never display/persist raw model reasoning, invalid prose or tool calls.
    if "<think" in raw.lower() or reply["choices"][0]["message"].get("tool_calls"):
        raise ValueError("CHAT_REPLY_INVALID")
    value = json.loads(raw)
    if value.get("status") != "ANSWER" or not isinstance(value.get("answer"), str) or not 1 <= len(value["answer"]) <= 1600:
        raise ValueError("CHAT_REPLY_INVALID")
    return redact_text(value["answer"])[0]


class Store:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.folder / "chat.sqlite3"
        with self.db() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, digest TEXT NOT NULL, kind TEXT NOT NULL, "
                      "message TEXT NOT NULL, argument TEXT NOT NULL, use_ai INTEGER NOT NULL, state TEXT NOT NULL, "
                      "answer TEXT NOT NULL DEFAULT '', receipt TEXT NOT NULL DEFAULT '{}', created REAL, updated REAL)")
            # A crash during an external command is uncertain. Never blindly replay it.
            c.execute("UPDATE requests SET state='UNKNOWN', answer='Service restarted during processing; reconcile the "
                      "effect before issuing another order.' WHERE state='RUNNING'")
        self.path.chmod(0o600)

    def db(self):
        c = sqlite3.connect(self.path, timeout=5)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA synchronous=FULL")
        return c

    def submit(self, body):
        if not isinstance(body, dict) or set(body) - {"id", "kind", "message", "argument", "use_ai"}:
            raise ValueError("REQUEST_INVALID")
        rid, kind, msg, arg, ai = (body.get("id"), body.get("kind"), body.get("message"),
                                    body.get("argument", ""), body.get("use_ai", False))
        if (not isinstance(rid, str) or not ID.fullmatch(rid) or not isinstance(kind, str) or kind not in KINDS or not isinstance(msg, str)
                or not 1 <= len(msg.strip()) <= 2000 or not isinstance(arg, str) or len(arg) > 120 or type(ai) is not bool):
            raise ValueError("REQUEST_INVALID")
        msg, arg = redact_text(msg.strip())[0], redact_text(arg)[0]
        digest = hashlib.sha256(json.dumps([kind, msg, arg, ai]).encode()).hexdigest()
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
            if old:
                if old["digest"] != digest:
                    raise ValueError("IDEMPOTENCY_CONFLICT")
                return dict(old)
            if c.execute("SELECT count(*) FROM requests WHERE state IN ('QUEUED','RUNNING')").fetchone()[0] >= 20:
                raise ValueError("CHAT_BACKLOG_FULL")
            now = time.time()
            c.execute("INSERT INTO requests (id,digest,kind,message,argument,use_ai,state,created,updated) "
                      "VALUES (?,?,?,?,?,?,'QUEUED',?,?)", (rid, digest, kind, msg, arg, ai, now, now))
        return self.get(rid)

    def get(self, rid):
        with self.db() as c:
            row = c.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        return dict(row) if row else None

    def dispatched(self):
        with self.db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM requests WHERE state='DISPATCHED' ORDER BY updated LIMIT 50")]

    def history(self):
        with self.db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM requests ORDER BY created DESC LIMIT 40")][::-1]

    def finish(self, rid, state, answer, receipt=None):
        with self.db() as c:
            c.execute("UPDATE requests SET state=?,answer=?,receipt=?,updated=? WHERE id=?",
                      (state, redact_text(answer)[0][:4000], json.dumps(redact_obj(receipt or {})[0]), time.time(), rid))

    def claim(self):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT * FROM requests WHERE state='QUEUED' ORDER BY created LIMIT 1").fetchone()
            if row:
                c.execute("UPDATE requests SET state='RUNNING',updated=? WHERE id=?", (time.time(), row["id"]))
            return dict(row) if row else None


class Broker:
    def __init__(self, store, floor_url, runtime=None, gateway=None, model="qwen3.8:27b-q8_0"):
        self.store, self.floor_url, self.runtime = store, floor_url, runtime
        self.gateway, self.model = gateway, model

    def command(self, row):
        if not self.runtime:
            return {"state": "BLOCKED", "answer": "No operator runtime is configured for this line."}
        cfg = json.loads(Path(self.runtime).read_text())
        helper = HERE.with_name("operator_chat_runtime.py")
        # The helper imports the PINNED live runtime, never this observer checkout's factory implementation.
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
        env.update(cfg["environment"])
        request = {k: row[k] for k in ("id", "kind", "message", "argument")}
        request["templates"] = cfg.get("templates", {})
        if row["kind"] == "track":
            request["receipt"] = json.loads(row["receipt"])
        try:
            r = subprocess.run([cfg["python"], str(helper)], input=json.dumps(request), text=True,
                               capture_output=True, timeout=120, cwd=cfg["root"], env=env, check=False)
        except subprocess.TimeoutExpired:
            return {"state": "UNKNOWN", "answer": "Execution acknowledgement timed out. Reconcile before retrying."}
        if r.returncode:
            return {"state": "BLOCKED", "answer": "The operator runtime refused this request; no success receipt was returned."}
        return json.loads(r.stdout)

    def once(self):
        row = self.store.claim()
        if not row:
            return False
        try:
            if row["kind"] == "question":
                facts = observation(self.floor_url)
                answer, source = answer_facts(row["message"], facts), "factory-observation"
                if row["use_ai"]:
                    if not self.gateway:
                        answer += "\n\nLocal AI is not configured; this answer uses recorded facts."
                    else:
                        try:
                            previous = [r["message"] for r in self.store.history() if r["kind"] == "question" and r["id"] != row["id"]]
                            answer = answer_local_ai(row["message"], facts, self.gateway, self.model, previous)
                            source = "local-ai-grounded-in-observation"
                        except (OSError, ValueError, KeyError, TypeError, IndexError):
                            answer += "\n\nLocal AI is busy, unavailable or returned an invalid answer. These are the recorded facts; no bypass was used."
                self.store.finish(row["id"], "COMPLETED", answer,
                                  {"source": source, "observation": facts, "skill_sha256": hashlib.sha256(SKILL.read_bytes()).hexdigest()})
            else:
                result = self.command(row)
                if result.get("state") not in ("COMPLETED", "DISPATCHED", "BLOCKED", "UNKNOWN"):
                    raise ValueError("RUNTIME_RECEIPT_INVALID")
                self.store.finish(row["id"], result["state"], result["answer"], result.get("receipt"))
        except Exception as exc:  # do not expose exception text, prompt content or runtime stdout/stderr
            self.store.finish(row["id"], "BLOCKED" if row["kind"] == "question" else "UNKNOWN",
                              "Request could not be verified (" + type(exc).__name__ + "). No completion is claimed.")
        return True

    def work(self, stop):
        last_track = 0
        while not stop.is_set():
            if time.monotonic() - last_track > 15:
                for row in self.store.dispatched():
                    try:
                        result = self.command({**row, "kind": "track"})
                        if result.get("state") in ("COMPLETED", "DISPATCHED", "BLOCKED", "UNKNOWN", "CANDIDATE_READY"):
                            self.store.finish(row["id"], result["state"], result["answer"], result.get("receipt"))
                    except (OSError, ValueError, KeyError, TypeError):
                        pass  # preserve the last receipt; lack of a new observation is not success
                last_track = time.monotonic()
            if not self.once():
                stop.wait(1)


def handler(broker):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, code, obj):
            data = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            if self.path == "/health":
                return self.send_json(200, {"status": "ok", "models_called_by_polling": 0})
            if self.path == "/requests":
                rows = broker.store.history()
                public = []
                for r in rows:
                    item = {k: r[k] for k in ("id", "kind", "message", "state", "answer", "created", "updated")}
                    receipt = json.loads(r["receipt"])
                    item["references"] = {k: receipt[k] for k in ("order_id", "job_id", "case_id", "job_state") if k in receipt}
                    public.append(item)
                return self.send_json(200, {"requests": public})
            return self.send_json(404, {"error": "NOT_FOUND"})

        def do_POST(self):  # noqa: N802
            if self.path != "/requests":
                return self.send_json(404, {"error": "NOT_FOUND"})
            # No CORS grants; non-browser OS clients may omit Origin.
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return self.send_json(403, {"error": "ORIGIN_DENIED"})
            if self.headers.get("X-Forge-Control") != "operator-chat":
                return self.send_json(403, {"error": "CONTROL_HEADER_REQUIRED"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= LIMIT or self.headers.get_content_type() != "application/json":
                    raise ValueError("JSON_BODY_REQUIRED")
                row = broker.store.submit(json.loads(self.rfile.read(n)))
            except (ValueError, TypeError):
                return self.send_json(400, {"error": "INVALID_OR_CONFLICTING_REQUEST"})
            return self.send_json(202, {"id": row["id"], "state": row["state"]})

        def log_message(self, *_args):
            pass
    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state", required=True, type=Path)
    ap.add_argument("--runtime", type=Path)
    ap.add_argument("--floor-url", default="http://127.0.0.1:32398")
    ap.add_argument("--gateway", default="http://127.0.0.1:11461")
    ap.add_argument("--port", default=32412, type=int)
    a = ap.parse_args(argv)
    os.umask(0o077)
    broker = Broker(Store(a.state), a.floor_url, a.runtime, a.gateway)
    stop = threading.Event()
    threading.Thread(target=broker.work, args=(stop,), daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), handler(broker))
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
