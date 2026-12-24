"""Observe live Forge-C evidence and route proposals through two independent reviews."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from pydantic import BaseModel, ConfigDict, Field

from ..common import REPO_ROOT, canonical_json, sha256_bytes, utc_now
from ..events.redact import redact_text
from . import improvement_efficiency as efficiency

ROLE = "continuous-improvement"
TOOLS = ("list_improvement_briefs", "get_improvement_brief", "submit_improvement_proposal", "submit_report_assessment")
REVIEWERS = ("supervisor", "maintainer")
REPORT_RULE = "ten-minute-report"
REVIEWS_PER_PASS = 20
FRESH_S = 150
MAX_FEED = 4 * 1024 * 1024
MAX_BRIEF = 2048
MAX_BRIEF_WIRE = 3 * MAX_BRIEF  # MCP's text fallback may pretty-print the same bounded JSON document.
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}")
SHA256 = re.compile(r"[a-f0-9]{64}")
MAINTENANCE = {"MAINTENANCE_DISPATCHED", "NEEDS_REPRODUCER_OR_FIX", "MAINTAINER_VERIFYING"}
DIAGNOSIS = {"REPAIR_DIAGNOSIS_REQUIRED", "MAINTENANCE_REQUIRED"}

RULES = {
    REPORT_RULE: {
        "category": "continuous-improvement",
        "question": "Does the report support a concrete improvement or show ordinary work in progress?",
        "experiment": "Compare the same scoped task and verified outcome in an isolated baseline and candidate replay.",
        "measure": "Separate input tokens, completion tokens, elapsed time, verified progress and quality regressions.",
        "guard": "Preserve the accepted evidence and require all pre-run role reviews for any proposed change.",
    },
    "maintenance-diagnosis-wait": {
        "category": "resilience", "seconds": 60,
        "question": "Why does dispatched maintenance still need a diagnosis?",
        "experiment": "Replay the dispatch and maintainer intake from the same run in isolation.",
        "measure": "Compare dispatch-to-diagnosis time and verify that the same repair intent is processed exactly once.",
        "guard": "Preserve the accepted work and require the existing reproducer and CAPA checks before any deployment.",
    },
    "unchanged-running-progress": {
        "category": "throughput", "seconds": 600,
        "question": "Which part of this active stage explains the unchanged progress?",
        "experiment": "Measure queue wait, inference, and validation separately on the same recorded stage.",
        "measure": "Compare time per verified item against the current baseline using the same evidence and checks.",
        "guard": "Use isolated replay. Keep the validation criteria and approved artifacts intact.",
    },
}


class ObservationUnavailable(ValueError):
    """A missing or stale feed cannot establish a factory finding."""


class ModelProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=12, max_length=160)
    hypothesis: str = Field(min_length=18, max_length=260)


class ProgressReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")
    order: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")
    run: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")
    reported_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00Z$")
    summary: str = Field(min_length=12, max_length=720)
    evidence: list[str] = Field(default_factory=list, max_length=3)


class ReportAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disposition: Literal["OPPORTUNITY", "NO_CHANGE", "INSUFFICIENT_EVIDENCE"]
    rationale: str = Field(min_length=12, max_length=300)
    efficiency: Literal["OPPORTUNITY", "NO_CHANGE", "INSUFFICIENT_EVIDENCE"] | None = None
    log_evidence: list[str] = Field(default_factory=list, max_length=3)


def digest(value: dict) -> str:
    return sha256_bytes(canonical_json(value))


def identifier(value) -> str | None:
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else None


def instant(value) -> float | None:
    if type(value) in (int, float) and 0 < value < 10_000_000_000:
        return float(value)
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.timestamp() if parsed.tzinfo else None
    except (ValueError, OverflowError):
        return None


def fresh(value, now: float) -> bool:
    stamp = instant(value)
    return stamp is not None and -90 <= now - stamp <= FRESH_S


def object_or_empty(value) -> dict:
    return value if isinstance(value, dict) else {}


def read_json(path: Path) -> dict:
    with path.open("rb") as stream:
        value = stream.read(MAX_FEED + 1)
    return decode_json(value)


def decode_json(value: bytes) -> dict:
    if len(value) > MAX_FEED:
        raise ObservationUnavailable("RESPONSE_TOO_LARGE")
    decoded = json.loads(value)
    if not isinstance(decoded, dict):
        raise ObservationUnavailable("INVALID_OBJECT")
    return decoded


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ObservationUnavailable("REDIRECT_REFUSED")


def request_json(url: str, *, timeout: int = 12) -> dict:
    address = urlsplit(url)
    if (address.scheme != "http" or address.hostname not in {"127.0.0.1", "::1"}
            or address.username or address.password or address.fragment):
        raise ObservationUnavailable("LOCAL_ENDPOINT_REQUIRED")
    with build_opener(ProxyHandler({}), NoRedirect()).open(url, timeout=timeout) as response:
        return decode_json(response.read(MAX_FEED + 1))


def reviewer_heartbeats(config: dict, role: str) -> dict[str, str]:
    """The validated heartbeat path of each line this reviewer genuinely observes."""
    reviewer, sources = config["reviewers"][role], config.get("sources")
    if type(sources) is not dict or type(reviewer) is not dict:
        raise ValueError("Invalid reviewer configuration")
    if set(reviewer) == {"heartbeats"}:
        if type(reviewer["heartbeats"]) is not dict or not reviewer["heartbeats"]:
            raise ValueError("Invalid reviewer heartbeats")
        mapping = dict(reviewer["heartbeats"])
    elif set(reviewer) == {"heartbeat", "lines"}:
        lines = reviewer["lines"]
        if type(lines) is not list or len(lines) != 1 or type(lines[0]) is not str:
            raise ValueError("A legacy reviewer heartbeat observes exactly one line")
        mapping = {lines[0]: reviewer["heartbeat"]}
    else:
        raise ValueError("Invalid reviewer heartbeat")
    for line, path in mapping.items():
        if identifier(line) != line or line not in sources or type(path) is not str or not path:
            raise ValueError("Invalid reviewer heartbeat line or path")
    return mapping


def validate_reviewers(config: dict) -> None:
    """Every heartbeat file backs exactly one role on exactly one line."""
    paths = [str(Path(path).expanduser().resolve(strict=False))
             for role in REVIEWERS for path in reviewer_heartbeats(config, role).values()]
    if len(set(paths)) != len(paths):
        raise ValueError("Reviewer heartbeat paths must be distinct across roles and lines")


def read_config(path: Path) -> dict:
    config = read_json(path)
    if (config.get("schema") != "forge-c/continuous-improvement/1" or config.get("mcp_tools") != list(TOOLS)
            or type(config.get("poll_seconds")) is not int or not 5 <= config["poll_seconds"] <= 120
            or set(config.get("reviewers", {})) != set(REVIEWERS)):
        raise ValueError("Invalid continuous improvement configuration or MCP allowlist")
    validate_reviewers(config)
    return config


def project_feed(feed: dict, line: str, now: float) -> dict | None:
    if feed.get("schema") != "forge-c/factory-floor/1":
        raise ObservationUnavailable("FLOOR_SCHEMA_CHANGED")
    connection = object_or_empty(object_or_empty(feed.get("monitor")).get("connection"))
    if connection.get("source_state") != "CURRENT" or not fresh(connection.get("feed_at") or feed.get("updated_at"), now):
        raise ObservationUnavailable("FLOOR_FEED_STALE")

    station = object_or_empty(feed.get("supervisor"))
    maintainer = object_or_empty(station.get("maintainer"))
    order = next((row for row in feed.get("orders", []) if isinstance(row, dict) and row.get("state") == "RUNNING"), {})
    work_order = identifier(order.get("wo") or station.get("current_order"))
    if not work_order:
        return None
    phase = identifier(order.get("at") or station.get("phase"))
    hall = next((h for h in feed.get("halls", []) if isinstance(h, dict) and h.get("id") == phase), {})
    cell = next((c for c in hall.get("cells", []) if isinstance(c, dict) and c.get("state") == "working"), {})
    bar = object_or_empty(cell.get("bar"))
    requirements = object_or_empty(station.get("requirements"))
    numbers = {key: value for key, value in {
        "done": bar.get("done"), "total": bar.get("total"), **{k: requirements.get(k) for k in ("created", "judged", "approved")},
    }.items() if type(value) is int and value >= 0}
    activity = station.get("activity")
    latest = activity[0] if isinstance(activity, list) and activity and isinstance(activity[0], dict) else {}
    return {
        "line": line, "order": work_order, "run": identifier(station.get("fabro_run_id")),
        "phase": phase, "cell": identifier(cell.get("id") or station.get("current_cell")),
        "state": identifier(order.get("state") or maintainer.get("native")),
        "supervisor": identifier(station.get("status")), "maintainer": identifier(maintainer.get("status")),
        "maintenance_current": station.get("fresh") is True and maintainer.get("fresh") is True,
        "latest_role": identifier(latest.get("role")), "progress": numbers,
    }


def matching_rule(facts: dict) -> str | None:
    if (facts["maintenance_current"] and facts["run"] and facts["supervisor"] in MAINTENANCE
            and facts["maintainer"] in DIAGNOSIS):
        return "maintenance-diagnosis-wait"
    if facts["state"] == "RUNNING" and facts["cell"] and facts["progress"]:
        return "unchanged-running-progress"
    return None


CONSENSUS_SCHEMA = "forge-c/native-experiment-consensus/1"
CONSENSUS_ROW_LIMIT = 65536


def validate_qualification_consensus(value, proposal_id, evidence_id):
    """Verify the original isolated proposal and its two append-only AGREE receipts."""
    if (type(value) is not dict or set(value) != {"schema", "proposal_sha256", "evidence_sha256",
            "brief", "proposal", "reviews", "approval"} or value["schema"] != CONSENSUS_SCHEMA
            or value["proposal_sha256"] != proposal_id or value["evidence_sha256"] != evidence_id
            or type(proposal_id) is not str or type(evidence_id) is not str
            or not SHA256.fullmatch(proposal_id) or not SHA256.fullmatch(evidence_id)):
        raise ValueError("Invalid qualification consensus identity")
    brief, proposal, reviews, approval = (value[key] for key in ("brief", "proposal", "reviews", "approval"))
    if (any(type(record) is not dict for record in (brief, proposal, reviews, approval))
            or any(len(canonical_json(record)) > CONSENSUS_ROW_LIMIT for record in (brief, proposal, approval))
            or digest(brief) != evidence_id or digest(proposal) != proposal_id
            or proposal.get("evidence") != evidence_id
            or brief.get("review_scope") != "ISOLATED_QUALIFICATION"
            or proposal.get("scope") != brief["review_scope"] or set(reviews) != set(REVIEWERS)):
        raise ValueError("Changed qualification proposal or evidence")
    pins = {}
    for role, review in reviews.items():
        if (type(review) is not dict or len(canonical_json(review)) > CONSENSUS_ROW_LIMIT or set(review) != {"proposal", "evidence", "role", "decision", "reason",
                "reviewer_state", "reviewer_heartbeat", "at", "sha256"} or review["proposal"] != proposal_id
                or review["evidence"] != evidence_id or review["role"] != role or review["decision"] != "AGREE"
                or review["sha256"] != digest({key: item for key, item in review.items() if key != "sha256"})):
            raise ValueError("Changed qualification review")
        pins[role] = review["sha256"]
    if (set(approval) != {"proposal", "status", "reviews", "at"} or approval["proposal"] != proposal_id
            or approval["status"] != "APPROVED_FOR_QUALIFICATION" or approval["reviews"] != pins):
        raise ValueError("Changed qualification approval")
    return value


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self, *, write: bool = False):
        mode = "rwc" if write else "ro"
        db = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect(write=True) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS watches (line TEXT PRIMARY KEY, key TEXT NOT NULL, first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL, samples INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS briefs (id TEXT PRIMARY KEY, identity TEXT UNIQUE NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS proposals (id TEXT PRIMARY KEY, identity TEXT UNIQUE NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reviews (proposal TEXT NOT NULL, role TEXT NOT NULL, decision TEXT NOT NULL,
                    body TEXT NOT NULL, PRIMARY KEY (proposal, role));
                CREATE TABLE IF NOT EXISTS approved (proposal TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS report_assessments (report TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS report_efficiency (report TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS heartbeats (role TEXT PRIMARY KEY, body TEXT NOT NULL);
            """)
            for table in ("briefs", "proposals", "reviews", "approved", "report_assessments", "report_efficiency"):
                for operation in ("UPDATE", "DELETE"):
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_no_{operation.lower()}
                        BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT, 'evidence is append-only'); END""")

    def watch(self, line: str, facts: dict | None, now: float, poll: int) -> str | None:
        rule = matching_rule(facts) if facts else None
        with self.connect(write=True) as db:
            if not rule or facts is None:
                db.execute("DELETE FROM watches WHERE line=?", (line,))
                return None
            state = {k: v for k, v in facts.items() if k != "latest_role"}
            watch_key = digest({"rule": rule, "facts": state})
            previous = db.execute("SELECT * FROM watches WHERE line=?", (line,)).fetchone()
            if previous and previous["key"] == watch_key and now - previous["last_seen"] <= max(poll * 3, 90):
                first, samples = previous["first_seen"], previous["samples"] + 1
            else:
                first, samples = now, 1
            db.execute("INSERT OR REPLACE INTO watches VALUES (?,?,?,?,?)", (line, watch_key, first, now, samples))
            if samples < 3 or now - first < RULES[rule]["seconds"]:
                return None
            identity = digest({k: facts[k] for k in ("line", "order", "phase", "cell")} | {"rule": rule})
            if db.execute("SELECT 1 FROM proposals WHERE identity=?", (identity,)).fetchone():
                return None
            if row := db.execute("SELECT id FROM briefs WHERE identity=?", (identity,)).fetchone():
                return row["id"]
            brief = {"identity": identity, "rule": rule, "first_seen": first, "last_seen": now,
                     "samples": samples, "facts": state, "review_scope": "ISOLATED_QUALIFICATION"}
            brief_id = digest(brief)
            db.execute("INSERT INTO briefs VALUES (?,?,?)", (brief_id, identity, canonical_json(brief).decode()))
            return brief_id

    def brief(self, key: str) -> dict:
        if not SHA256.fullmatch(key):
            raise ValueError("Invalid evidence identifier")
        with self.connect() as db:
            row = db.execute("SELECT body FROM briefs WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("Unknown evidence identifier")
        body = json.loads(row["body"])
        if digest(body) != key:
            raise ValueError("Sealed evidence changed")
        return body

    def pending(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""SELECT b.id, b.body FROM briefs b
                WHERE NOT EXISTS (SELECT 1 FROM proposals p WHERE p.identity=b.identity)
                AND NOT EXISTS (SELECT 1 FROM report_assessments a WHERE a.report=b.id
                                AND json_extract(a.body, '$.disposition') != 'OPPORTUNITY')
                ORDER BY CASE WHEN json_extract(b.body, '$.rule')=? THEN 0 ELSE 1 END, b.rowid DESC LIMIT 5""",
                (REPORT_RULE,)).fetchall()
        return [{"evidence": row["id"], "rule": body["rule"], "line": body["facts"]["line"], "order": body["facts"]["order"]}
                for row in rows if (body := json.loads(row["body"]))]

    def record_report(self, report: ProgressReport, snapshot: dict | None = None) -> str:
        if instant(report.reported_at) is None or any(not SHA256.fullmatch(ref) for ref in report.evidence):
            raise ValueError("Invalid report time or evidence digest")
        facts = {key: getattr(report, key) for key in ("line", "order", "run")}
        identity = digest({**facts, "reported_at": report.reported_at})
        body = {"identity": identity, "rule": REPORT_RULE, "facts": facts, "review_scope": "ISOLATED_QUALIFICATION",
                "reported_at": report.reported_at, "summary": redact_text(report.summary)[0], "evidence": report.evidence}
        measurements = efficiency.project(snapshot, report.order, report.reported_at) if snapshot is not None else None
        if measurements is not None:
            body["efficiency_sha256"] = digest(measurements)
        key = digest(body)
        with self.connect(write=True) as db:
            db.execute("INSERT OR IGNORE INTO briefs VALUES (?,?,?)", (key, identity, canonical_json(body).decode()))
            if db.execute("SELECT id FROM briefs WHERE identity=?", (identity,)).fetchone()["id"] != key:
                raise ValueError("A different report has already been recorded for this time and run")
            if measurements is not None:
                db.execute("INSERT OR IGNORE INTO report_efficiency VALUES (?,?)",
                           (key, canonical_json(measurements).decode()))
        return key

    def qualification_consensus(self, proposal_id: str, evidence_id: str) -> dict:
        """Export the exact original reviews from one read-only SQLite snapshot."""
        from ..afo.durable import strict_json

        if not SHA256.fullmatch(proposal_id) or not SHA256.fullmatch(evidence_id):
            raise ValueError("Invalid qualification consensus identifier")

        def body(row):
            if row is None or type(row["body"]) is not str:
                raise ValueError("Missing or oversized qualification evidence")
            result = strict_json(row["body"], CONSENSUS_ROW_LIMIT)
            if type(result) is not dict or canonical_json(result).decode("utf-8") != row["body"]:
                raise ValueError("Noncanonical qualification evidence")
            return result

        projection = "CASE WHEN length(CAST(body AS BLOB))<=? THEN body END AS body"
        with self.connect() as db:
            db.execute("BEGIN")
            brief = db.execute(f"SELECT id,identity,{projection} FROM briefs WHERE id=?",
                               (CONSENSUS_ROW_LIMIT, evidence_id)).fetchone()
            proposal = db.execute(f"SELECT id,identity,{projection} FROM proposals WHERE id=?",
                                  (CONSENSUS_ROW_LIMIT, proposal_id)).fetchone()
            review_rows = db.execute(f"SELECT role,decision,{projection} FROM reviews WHERE proposal=? LIMIT 3",
                                     (CONSENSUS_ROW_LIMIT, proposal_id)).fetchall()
            approval = db.execute(f"SELECT proposal,{projection} FROM approved WHERE proposal=?",
                                  (CONSENSUS_ROW_LIMIT, proposal_id)).fetchone()
            brief_value, proposal_value = body(brief), body(proposal)
            if (brief["identity"] != proposal["identity"] or brief_value.get("identity") != brief["identity"]
                    or len(review_rows) != len(REVIEWERS)):
                raise ValueError("Changed qualification relational binding")
            reviews = {}
            for row in review_rows:
                review = body(row)
                if review.get("role") != row["role"] or review.get("decision") != row["decision"]:
                    raise ValueError("Changed qualification relational review")
                reviews[row["role"]] = review
            value = {"schema": CONSENSUS_SCHEMA, "proposal_sha256": proposal_id, "evidence_sha256": evidence_id,
                     "brief": brief_value, "proposal": proposal_value, "reviews": reviews, "approval": body(approval)}
        return validate_qualification_consensus(value, proposal_id, evidence_id)

    def report_efficiency(self, key: str, brief: dict) -> dict | None:
        if "efficiency_sha256" not in brief:
            return None
        with self.connect() as db:
            row = db.execute("SELECT body FROM report_efficiency WHERE report=?", (key,)).fetchone()
        if row is None:
            raise ValueError("Sealed efficiency evidence is missing")
        body = json.loads(row["body"])
        if digest(body) != brief["efficiency_sha256"]:
            raise ValueError("Sealed efficiency evidence changed")
        return body

    def report_assessment(self, report: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT body FROM report_assessments WHERE report=?", (report,)).fetchone()
        if not row:
            return None
        record = json.loads(row["body"])
        if record["report"] != report or record["sha256"] != digest({k: v for k, v in record.items() if k != "sha256"}):
            raise ValueError("Sealed report assessment changed")
        return record

    def assess_report(self, report: str, model: str, skill: str, answer: ReportAssessment) -> dict:
        brief = self.brief(report)
        if brief["rule"] != REPORT_RULE:
            raise ValueError("Report assessments require a recorded progress report")
        body = {"report": report, "role": ROLE, "model": model, "skill_sha256": skill,
                "disposition": answer.disposition, "rationale": redact_text(answer.rationale)[0]}
        metrics = self.report_efficiency(report, brief)
        if metrics is not None:
            if answer.efficiency is None:
                raise ValueError("Assess the attached efficiency snapshot")
            if answer.efficiency == "OPPORTUNITY" and (answer.disposition != "OPPORTUNITY" or not answer.log_evidence):
                raise ValueError("An efficiency opportunity requires matching call evidence from this report")
            if answer.log_evidence:
                available = {efficiency.case(metrics, capture)["case_sha256"] for capture in metrics["calls"]}
                if len(set(answer.log_evidence)) != len(answer.log_evidence) or not set(answer.log_evidence) <= available:
                    raise ValueError("Call evidence does not belong to this efficiency snapshot")
            body.update(efficiency=answer.efficiency, log_evidence=answer.log_evidence)
        elif answer.efficiency is not None or answer.log_evidence:
            raise ValueError("This report has no efficiency snapshot")
        with self.connect(write=True) as db:
            document = {**body, "sha256": digest(body)}
            db.execute("INSERT OR IGNORE INTO report_assessments VALUES (?,?)", (report, canonical_json(document).decode()))
        recorded = self.report_assessment(report)
        if recorded != document:
            raise ValueError("A different assessment has already been recorded")
        return recorded

    def disposition(self, identity: str) -> dict | None:
        with self.connect() as db:
            proposal = db.execute("SELECT id FROM proposals WHERE identity=?", (identity,)).fetchone()
            if not proposal:
                return None
            key = proposal["id"]
            reviews = {row["role"]: row["decision"] for row in db.execute(
                "SELECT role,decision FROM reviews WHERE proposal=?", (key,))}
            approved = db.execute("SELECT 1 FROM approved WHERE proposal=?", (key,)).fetchone()
        return {"proposal": key, "reviews": reviews,
                "status": "APPROVED_FOR_QUALIFICATION" if approved else
                "REVIEW_DECLINED" if "DECLINE" in reviews.values() else "AWAITING_INDEPENDENT_REVIEWS"}

    def propose(self, evidence_id: str, model: str, skill: str, answer: ModelProposal) -> str:
        brief = self.brief(evidence_id)
        assessment = self.report_assessment(evidence_id) if brief["rule"] == REPORT_RULE else None
        if brief["rule"] == REPORT_RULE and (assessment or {}).get("disposition") != "OPPORTUNITY":
            raise ValueError("Record an opportunity in the report assessment before proposing a change")
        plan = RULES[brief["rule"]]
        proposal = {"evidence": evidence_id, "scope": brief["review_scope"], "line": brief["facts"]["line"],
                    "rule": brief["rule"], "category": plan["category"], "model": model, "skill_sha256": skill,
                    "question": redact_text(answer.question)[0], "hypothesis": redact_text(answer.hypothesis)[0],
                    **{k: plan[k] for k in ("experiment", "measure", "guard")}}
        if assessment and assessment.get("efficiency") == "OPPORTUNITY":
            proposal.update(efficiency_sha256=brief["efficiency_sha256"], log_evidence=assessment["log_evidence"])
        key = digest(proposal)
        with self.connect(write=True) as db:
            db.execute("INSERT OR IGNORE INTO proposals VALUES (?,?,?)",
                       (key, brief["identity"], canonical_json(proposal).decode()))
            return db.execute("SELECT id FROM proposals WHERE identity=?", (brief["identity"],)).fetchone()["id"]

    def review(self, role: str, config: dict, now: float) -> int:
        """Review the unreviewed proposals of each line whose own reviewer heartbeat is usable, oldest first.

        One pass writes at most REVIEWS_PER_PASS receipts. Proposals of other lines and deferred proposals do not count
        toward that limit, so neither can block a newer proposal. Returns the number of proposals on the reviewed
        lines that still have no receipt from this role."""
        if role not in REVIEWERS:
            raise ValueError("Unrecognized reviewer")
        heartbeats = {}
        for line, path in reviewer_heartbeats(config, role).items():
            try:
                heartbeat = read_json(Path(path).expanduser())
            except (OSError, ValueError):
                continue
            if fresh(heartbeat.get("updated_at"), now) and identifier(heartbeat.get("status")):
                heartbeats[line] = heartbeat
        if not heartbeats:
            raise ObservationUnavailable("REVIEWER_HEARTBEAT_STALE")
        waiting = written = 0
        with self.connect(write=True) as db:
            pending = db.execute("""SELECT id, body FROM proposals p WHERE NOT EXISTS
                (SELECT 1 FROM reviews r WHERE r.proposal=p.id AND r.role=?) ORDER BY rowid""", (role,)).fetchall()
            for row in pending:
                proposal = json.loads(row["body"])
                if digest(proposal) != row["id"]:
                    raise ValueError("Sealed proposal changed")
                heartbeat = heartbeats.get(proposal["line"])
                if heartbeat is None:
                    continue
                if written == REVIEWS_PER_PASS:
                    waiting += 1
                    continue
                evidence = self.brief(proposal["evidence"])
                decision, reason = review_proposal(role, proposal, evidence, heartbeat)
                if decision is None:
                    waiting += 1
                    continue
                receipt = {"proposal": row["id"], "evidence": proposal["evidence"], "role": role, "decision": decision,
                           "reason": reason, "reviewer_state": str(heartbeat["status"]),
                           "reviewer_heartbeat": heartbeat["updated_at"], "at": utc_now()}
                receipt["sha256"] = digest(receipt)
                db.execute("INSERT OR IGNORE INTO reviews VALUES (?,?,?,?)",
                           (row["id"], role, decision, canonical_json(receipt).decode()))
                self._resolve(db, row["id"])
                written += 1
        return waiting

    @staticmethod
    def _resolve(db: sqlite3.Connection, proposal: str) -> None:
        rows = db.execute("SELECT role, decision, body FROM reviews WHERE proposal=?", (proposal,)).fetchall()
        if {(row["role"], row["decision"]) for row in rows} != {(role, "AGREE") for role in REVIEWERS}:
            return
        reviews = {}
        for row in rows:
            receipt = json.loads(row["body"])
            expected = receipt.pop("sha256")
            if (digest(receipt) != expected or receipt["proposal"] != proposal
                    or receipt["decision"] != row["decision"] or receipt["role"] != row["role"]):
                raise ValueError("Sealed reviewer decision changed")
            reviews[row["role"]] = expected
        body = {"proposal": proposal, "status": "APPROVED_FOR_QUALIFICATION",
                "reviews": reviews, "at": utc_now()}
        db.execute("INSERT OR IGNORE INTO approved VALUES (?,?)", (proposal, canonical_json(body).decode()))

    def heartbeat(self, role: str, result: dict) -> None:
        with self.connect(write=True) as db:
            db.execute("INSERT OR REPLACE INTO heartbeats VALUES (?,?)",
                       (role, canonical_json({"at": utc_now(), **result}).decode()))

    def status(self) -> dict:
        with self.connect() as db:
            return {
                "heartbeats": {r["role"]: json.loads(r["body"]) for r in db.execute("SELECT * FROM heartbeats")},
                "recent_proposals": [{
                    "id": r["id"], **json.loads(r["body"]),
                    "reviews": {v["role"]: v["decision"] for v in db.execute(
                        "SELECT role,decision FROM reviews WHERE proposal=?", (r["id"],))},
                    "approval": json.loads(r["approval"]) if r["approval"] else None,
                } for r in db.execute("""SELECT p.id,p.body,a.body AS approval FROM proposals p
                    LEFT JOIN approved a ON a.proposal=p.id ORDER BY p.rowid DESC LIMIT 10""")],
            }


def review_proposal(role: str, proposal: dict, evidence: dict, heartbeat: dict) -> tuple[str | None, str]:
    rule = RULES.get(evidence["rule"], {})
    if (proposal["scope"] != "ISOLATED_QUALIFICATION" or proposal["rule"] != evidence["rule"]
            or any(proposal.get(k) != rule.get(k) for k in ("experiment", "measure", "guard"))
            or proposal["line"] != evidence["facts"]["line"]):
        return "DECLINE", "Proposal scope or verification plan differs from the sealed evidence."
    current_order = heartbeat.get("current_order") or heartbeat.get("order")
    if current_order != evidence["facts"]["order"]:
        return None, "A different work order is under review."
    attempts = heartbeat.get("attempts")
    latest = object_or_empty(attempts[-1]) if isinstance(attempts, list) and attempts else {}
    current_run = heartbeat.get("fabro_run_id") or latest.get("fabro_run_id")
    if evidence["facts"]["run"] and current_run != evidence["facts"]["run"]:
        return None, "The reviewer has a different native run."
    if evidence["rule"] == "maintenance-diagnosis-wait":
        unresolved = MAINTENANCE if role == "supervisor" else DIAGNOSIS
        if heartbeat.get("status") not in unresolved:
            return None, "The reviewer is observing a different maintenance state."
    if role == "supervisor":
        return "AGREE", "The experiment is isolated and preserves all live admission and acceptance controls."
    if evidence["rule"] == REPORT_RULE:
        if proposal.get("efficiency_sha256") == evidence.get("efficiency_sha256") and proposal.get("log_evidence"):
            return "AGREE", "The report binds the proposed experiment to exact model-call evidence."
        if evidence["evidence"]:
            return "AGREE", "The report links supporting evidence for the isolated comparison."
        return "DECLINE", "The progress report lacks supporting evidence for a reproducible maintenance experiment."
    if evidence["samples"] < 3 or evidence["last_seen"] - evidence["first_seen"] < rule["seconds"]:
        return "DECLINE", "The proposal lacks repeated observations over the required interval."
    return "AGREE", "The sealed observations and comparison measure support a reproducible maintenance experiment."


def serve_mcp(store: Store, config: dict) -> None:
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("forge-improvement-mcp", version="1.0.0")

    def skill_digest() -> str:
        path = (REPO_ROOT / config["skill"]).resolve()
        if not path.is_relative_to(REPO_ROOT) or path.name != "SKILL.md":
            raise ValueError("Invalid improvement skill path")
        skill = path.read_text(encoding="utf-8")
        if not skill.startswith(f"---\nname: {ROLE}\nversion: "):
            raise ValueError("Versioned improvement skill required")
        return sha256_bytes(skill.encode())

    @server.tool()
    def list_improvement_briefs() -> dict:
        """List up to five evidence-backed briefs awaiting an independent proposal."""
        return {"cases": store.pending()}

    @server.tool()
    def get_improvement_brief(evidence_id: str, efficiency_page: int | None = None,
                              capture_sha256: str | None = None) -> dict:
        """Read a brief, a numbered efficiency page, or one exact call from the report."""
        brief = store.brief(evidence_id)
        if efficiency_page is not None or capture_sha256 is not None:
            metrics = store.report_efficiency(evidence_id, brief)
            if metrics is None:
                raise ValueError("This report has no efficiency snapshot")
            return (efficiency.case(metrics, capture_sha256) if capture_sha256 is not None
                    else efficiency.page(metrics, efficiency_page))
        plan = RULES[brief["rule"]]
        result = {**brief, "starting_question": plan["question"], "experiment": plan["experiment"],
                  "measure": plan["measure"]}
        if disposition := store.disposition(brief["identity"]):
            result["disposition"] = disposition
        if brief["rule"] == REPORT_RULE and (assessment := store.report_assessment(evidence_id)):
            result["assessment"] = assessment
        if len(canonical_json(result)) > MAX_BRIEF:
            raise ObservationUnavailable("IMPROVEMENT_BRIEF_TOO_LARGE")
        return result

    @server.tool()
    def submit_improvement_proposal(evidence_id: str, question: str, hypothesis: str) -> dict:
        """Save an advisory proposal for supervisor and maintainer review."""
        answer = ModelProposal(question=question, hypothesis=hypothesis)
        proposal_id = store.propose(evidence_id, config["proposer"], skill_digest(), answer)
        return store.disposition(store.brief(evidence_id)["identity"]) or {"proposal": proposal_id}

    @server.tool()
    def submit_report_assessment(evidence_id: str, disposition: str, rationale: str, efficiency: str | None = None,
                                 log_evidence: list[str] | None = None) -> dict:
        """Record one evidence-based assessment for a delivered ten-minute progress report."""
        answer = ReportAssessment(disposition=disposition, rationale=rationale, efficiency=efficiency,
                                  log_evidence=log_evidence if log_evidence is not None else [])
        return store.assess_report(evidence_id, config["proposer"], skill_digest(), answer)

    server.run("stdio")


async def call_mcp(config_path: Path, tool: str, arguments: dict) -> dict:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    args = ["-m", __name__ if __name__ != "__main__" else "forge_factory.lrtx.continuous_improvement",
            "--config", str(config_path), "mcp"]
    env = {"PYTHONPATH": str(REPO_ROOT / "factory/python"), "PYTHONDONTWRITEBYTECODE": "1"}
    server = StdioServerParameters(command=sys.executable, args=args, env=env)
    async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        tools = await session.list_tools()
        if {item.name for item in tools.tools} != set(TOOLS) or tool not in TOOLS:
            raise ObservationUnavailable("IMPROVEMENT_MCP_TOOLSET_CHANGED")
        response = await session.call_tool(tool, arguments)
        data = response.structured_content
        if response.is_error:
            raise ObservationUnavailable("IMPROVEMENT_BRIEF_UNAVAILABLE")
        if data is None and len(response.content) == 1 and response.content[0].type == "text":
            payload = response.content[0].text.encode()
            if len(payload) > MAX_BRIEF_WIRE:
                raise ObservationUnavailable("IMPROVEMENT_BRIEF_TOO_LARGE")
            data = decode_json(payload)
        if not isinstance(data, dict):
            raise ObservationUnavailable("IMPROVEMENT_BRIEF_UNAVAILABLE")
        if len(canonical_json(data)) > MAX_BRIEF:
            raise ObservationUnavailable("IMPROVEMENT_BRIEF_TOO_LARGE")
        return data


def agent_cycle(config: dict, store: Store) -> dict:
    now = time.time()
    observations = {}
    briefs = []
    for line, url in config["sources"].items():
        try:
            facts = project_feed(request_json(url), line, now)
            observations[line] = {"status": "CURRENT", "facts": facts}
        except (URLError, OSError, ValueError, TimeoutError) as exc:
            facts = None
            observations[line] = {"status": "UNAVAILABLE", "reason": type(exc).__name__}
        if brief_id := store.watch(line, facts, now, config["poll_seconds"]):
            briefs.append(brief_id)
    return {"status": "OBSERVING", "sources": observations, "briefs_ready": briefs}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("command", choices=("run", "review", "status", "mcp", "cases", "brief", "submit", "assess",
                                           "record-report", "check-pre-run", "compare-runs"))
    parser.add_argument("target", nargs="?")
    parser.add_argument("--evaluations", type=Path)
    parser.add_argument("--efficiency", type=Path, help="Attach an operator-provided sealed model-log snapshot.")
    detail = parser.add_mutually_exclusive_group()
    detail.add_argument("--efficiency-page", type=int)
    detail.add_argument("--capture-sha256")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    config_path = args.config.resolve()
    config = read_config(config_path)
    store = Store(Path(config["database"]).expanduser().resolve())
    if args.command == "mcp":
        serve_mcp(store, config)
        return
    if args.command == "record-report":
        store.initialize()
        report = ProgressReport.model_validate_json(sys.stdin.buffer.read(MAX_BRIEF + 1))
        snapshot = None
        if args.efficiency:
            with args.efficiency.open("rb") as source:
                raw = source.read(efficiency.MAX_SNAPSHOT_BYTES + 1)
            if len(raw) > efficiency.MAX_SNAPSHOT_BYTES:
                parser.error("Efficiency snapshot exceeds the input limit")
            snapshot = decode_json(raw)
        print(json.dumps({"evidence": store.record_report(report, snapshot)}))
        return
    if args.command == "check-pre-run":
        if not args.target or args.evaluations is None:
            parser.error("check-pre-run requires the review request and --evaluations directory")
        from .improvement_pre_run import check

        result = check(Path(args.target), args.evaluations)
        print(json.dumps(result))
        raise SystemExit(0 if result["eligible"] else 2)
    if args.command == "compare-runs":
        if not args.target:
            parser.error("compare-runs requires a sealed comparison file")
        from .improvement_comparison import Comparison

        comparison = Comparison.model_validate(read_json(Path(args.target)))
        if comparison.scope != "matched-live-runs":
            parser.error("compare-runs requires matched live-run evidence")
        print(json.dumps(comparison.outcome()))
        return
    if args.command in {"cases", "brief", "submit", "assess"}:
        fields = {}
        tool = TOOLS[0]
        if args.command != "cases":
            if not args.target or not SHA256.fullmatch(args.target):
                parser.error("brief, submit and assess require an evidence ID")
            fields = {"evidence_id": args.target}
            tool = TOOLS[1]
        if args.command == "brief":
            if args.efficiency_page is not None:
                fields["efficiency_page"] = args.efficiency_page
            if args.capture_sha256 is not None:
                fields["capture_sha256"] = args.capture_sha256
        if args.command == "submit":
            answer = ModelProposal.model_validate_json(sys.stdin.buffer.read(MAX_BRIEF + 1))
            fields.update(answer.model_dump())
            tool = TOOLS[2]
        if args.command == "assess":
            answer = ReportAssessment.model_validate_json(sys.stdin.buffer.read(MAX_BRIEF + 1))
            fields.update(answer.model_dump())
            tool = TOOLS[3]
        result = asyncio.run(asyncio.wait_for(call_mcp(config_path, tool, fields), timeout=15))
        print(json.dumps(result, indent=2))
        return
    if args.command == "status":
        print(json.dumps(store.status(), indent=2))
        return
    if args.command == "review" and args.target not in REVIEWERS:
        parser.error("review requires supervisor or maintainer")
    store.initialize()
    role = args.target if args.command == "review" else ROLE
    previous = None
    while True:
        try:
            result = ({"status": "REVIEWING", "pending": store.review(role, config, time.time())}
                      if args.command == "review" else agent_cycle(config, store))
        except (URLError, OSError, ValueError, KeyError, TimeoutError, sqlite3.Error, ExceptionGroup) as exc:
            result = {"status": "RETRYING", "reason": type(exc).__name__}
        store.heartbeat(role, result)
        if result != previous:
            print(json.dumps({"role": role, **result}), flush=True)
            previous = result
        if args.once:
            return
        time.sleep(config["poll_seconds"])


if __name__ == "__main__":
    main()
