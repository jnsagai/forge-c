"""One external observer per factory line. Only the observer's private cache is writable."""

import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import advisory, native_watch
from .telemetry import Snapshot, read_health

DAY = 86400
TIERS = ("triage", "investigate", "complex")


@dataclass(frozen=True)
class Policy:
    max_age_seconds: int
    cooldown_seconds: int
    budget_24h: int
    routes: dict

    @classmethod
    def load(cls, path: Path):
        def unique(items):
            if len(items) != len(dict(items)):
                raise ValueError("duplicate policy key")
            return dict(items)

        policy = cls(**json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique))
        for value, low, high in ((policy.max_age_seconds, 30, 1800), (policy.cooldown_seconds, 300, DAY),
                                 (policy.budget_24h, 0, 100)):
            if type(value) is not int or not low <= value <= high:
                raise ValueError("invalid supervision limit")
        if not isinstance(policy.routes, dict) or not policy.routes.keys() <= set(TIERS):
            raise ValueError("invalid route tier")
        for route in policy.routes.values():
            if (not isinstance(route, dict) or set(route) != {"backend", "model"}
                    or route["backend"] not in ("codex", "local", "openai")
                    or not isinstance(route["model"], str)
                    or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}", route["model"])):
                raise ValueError("invalid advisory route")
        return policy


def tier_for(sample: Snapshot, attempts: int) -> str:
    if attempts or sample.reason == "multiple_faults":
        return "complex"
    if sample.reason in {"stage_stall", "queue_stall", "unknown", "mcp_handshake_failure"}:
        return "investigate"
    return "triage"


class Router:
    def __init__(self, health: Path, database: Path, policy: Policy, watch: tuple[Path, str] | None = None,
                 *, clock=time.time, provider=advisory.diagnose):
        self.health, self.database, self.policy = health, database, policy
        self.watch, self.clock, self.provider = watch, clock, provider
        if database.resolve() == health.resolve():
            raise ValueError("observer database must be separate")
        database.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS episodes (
                    fingerprint TEXT PRIMARY KEY, episode TEXT, incident TEXT, last_notice REAL,
                    issued REAL, current INTEGER, seen REAL);
                CREATE TABLE IF NOT EXISTS polls (
                    at REAL, episode TEXT, incident TEXT, decision TEXT, reason TEXT, notify INTEGER);
                CREATE TABLE IF NOT EXISTS jobs (
                    at REAL, episode TEXT, incident TEXT UNIQUE, tier TEXT, backend TEXT, model TEXT,
                    status TEXT, category TEXT, next_check TEXT);
                CREATE INDEX IF NOT EXISTS polls_at ON polls(at);
                CREATE INDEX IF NOT EXISTS jobs_at ON jobs(at);
            """)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.database, timeout=4)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def sample(self) -> Snapshot:
        result = read_health(self.health, self.clock(), self.policy.max_age_seconds)
        if result.healthy and self.watch:
            signal = native_watch.observe(*self.watch, self.clock())
            if signal != "clear":
                return Snapshot(signal)
        return result

    def eligible(self, db, sample, episode, now):
        if not sample.facts or not self.policy.routes or not self.policy.budget_24h:
            return None, "disabled"
        attempts = db.execute("SELECT COUNT(*) FROM jobs WHERE episode=?", (episode,)).fetchone()[0]
        if attempts >= 2:
            return None, "budget_exhausted"
        tier = tier_for(sample, attempts)
        if tier not in self.policy.routes:
            return None, "disabled"
        used = db.execute("SELECT COUNT(*) FROM jobs WHERE at>?", (now - DAY,)).fetchone()[0]
        if used >= self.policy.budget_24h:
            return None, "budget_exhausted"
        return tier, "ready"

    def assess(self) -> dict:
        sample = self.sample()
        now = self.clock()
        with self.transaction() as db:
            db.execute("DELETE FROM polls WHERE at<=?", (now - 7 * DAY,))
            db.execute("DELETE FROM episodes WHERE seen<=?", (now - 7 * DAY,))
            db.execute("DELETE FROM jobs WHERE at<=? AND episode NOT IN (SELECT episode FROM episodes)", (now - 7 * DAY,))
            decision, episode, incident, notify, status = "healthy", None, None, False, "clear"
            if sample.healthy:
                db.execute("DELETE FROM episodes")
            else:
                # Preserve the last known fault's limits through gaps or changes of telemetry.
                key = sample.fingerprint or sample.reason
                current = db.execute("SELECT * FROM episodes WHERE fingerprint=?", (key,)).fetchone()
                db.execute("UPDATE episodes SET current=0 WHERE current=1")
                if current is None:
                    episode = incident = secrets.token_hex(12)
                    last_notice, issued = None, now
                else:
                    episode, incident = current["episode"], current["incident"]
                    last_notice, issued = current["last_notice"], current["issued"]
                due = last_notice is None or now - last_notice >= self.policy.cooldown_seconds
                tier, status = self.eligible(db, sample, episode, now)
                decision = "diagnose" if due and tier else "alert"
                notify = due and tier is None
                if due:
                    # An escalation gets a new single-use ID. A delayed POST cannot spend another slot.
                    if last_notice is not None or (current and not current["current"]) or not 0 <= now - issued <= 120:
                        incident = secrets.token_hex(12)
                        issued = now
                    last_notice = now if notify else None
                db.execute("INSERT OR REPLACE INTO episodes VALUES(?,?,?,?,?,1,?)",
                           (key, episode, incident, last_notice, issued, now))
            db.execute("INSERT INTO polls VALUES (?,?,?,?,?,?)", (now, episode, incident, decision, sample.reason, notify))
        return {"decision": decision, "incident_id": incident, "reason": sample.reason, "notify": bool(notify), "status": status}

    def diagnose(self, incident: str) -> dict:
        # Re-read native evidence. The client cannot supply a model, facts, prompt, command or path.
        sample = read_health(self.health, self.clock(), self.policy.max_age_seconds)
        now = self.clock()
        result = {"incident_id": incident, "reason": sample.reason, "notify": False}
        with self.transaction() as db:
            row = db.execute("SELECT * FROM episodes WHERE current=1 AND incident=?", (incident,)).fetchone()
            if not row or not sample.facts or sample.fingerprint != row["fingerprint"]:
                return {**result, "status": "stale"}
            if row["last_notice"] is not None:
                return {**result, "status": "duplicate"}
            if not 0 <= now - row["issued"] <= 120:
                return {**result, "status": "stale"}
            tier, status = self.eligible(db, sample, row["episode"], now)
            if not tier:
                return {**result, "status": status, "notify": True}
            # Commit the reservation before any provider I/O. Failed/abandoned calls consume a slot.
            route = self.policy.routes[tier]
            db.execute("UPDATE episodes SET last_notice=? WHERE current=1", (now,))
            job = db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,'reserved',NULL,NULL)",
                             (now, row["episode"], incident, tier, route["backend"], route["model"])).lastrowid

        try:
            advice = self.provider(route["backend"], route["model"], sample.facts)
            status = "advisory"
        except (RuntimeError, ValueError):
            status, advice = "unavailable", {}
        after = read_health(self.health, self.clock(), self.policy.max_age_seconds)
        with self.transaction() as db:
            still_current = db.execute("SELECT 1 FROM episodes WHERE current=1 AND incident=?", (incident,)).fetchone()
            if not still_current or after.fingerprint != sample.fingerprint:
                status, advice = "stale", {}
            db.execute("UPDATE jobs SET status=?, category=?, next_check=? WHERE rowid=?",
                       (status, advice.get("category"), advice.get("next_check"), job))
        return {**result, "status": status, "notify": status != "stale", **advice}

    def summary(self) -> dict:
        now = self.clock()
        with self.transaction() as db:
            daily = db.execute("""
                SELECT COUNT(*) AS assessments_24h, COUNT(*) FILTER(WHERE decision='healthy') AS healthy_24h,
                       COUNT(*) FILTER(WHERE notify=1) AS alerts_24h FROM polls WHERE at>?
            """, (now - DAY,)).fetchone()
            jobs = db.execute("""
                SELECT COUNT(*) AS attempts_7d, COUNT(*) FILTER(WHERE at>:day) AS attempts_24h,
                       COUNT(*) FILTER(WHERE at>:day AND status='advisory') AS advisories_24h,
                       COUNT(*) FILTER(WHERE at>:day AND status='unavailable') AS unavailable_24h
                FROM jobs WHERE at>:week
            """, {"day": now - DAY, "week": now - 7 * DAY}).fetchone()
            incidents = db.execute("SELECT COUNT(DISTINCT episode) FROM polls WHERE at>?", (now - 7 * DAY,)).fetchone()[0]
        return {**daily, **jobs, "incidents_7d": incidents, "budget_24h": self.policy.budget_24h}
