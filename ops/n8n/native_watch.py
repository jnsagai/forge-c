"""Project one current Plant Floor observation without advancing the native watch."""

import math
import sqlite3
from http.client import HTTPException
from pathlib import Path


def observe(config: Path, line: str, now: float) -> str:
    """Return a fixed alert code only. Keep order, run and evidence data local."""
    try:
        from forge_factory.lrtx import continuous_improvement as ci

        settings = ci.read_config(config)
        feed = ci.request_json(settings["sources"][line], timeout=3)
        if not isinstance(feed.get("supervisor"), dict) or not isinstance(feed.get("orders"), list):
            return "watch_unavailable"
        facts = ci.project_feed(feed, line, now)
        rule = ci.matching_rule(facts) if facts else None
        if not rule:
            return "clear"

        # Match Store.watch's continuity check without calling its write path.
        store = ci.Store(Path(settings["database"]).expanduser().resolve())
        with store.connect(write=False) as db:
            row = db.execute(
                "SELECT key, first_seen, last_seen, samples FROM watches WHERE line=?", (line,)
            ).fetchone()
        if row is None:
            return "watch_unavailable"
        first, last, count = row["first_seen"], row["last_seen"], row["samples"]
        if not (math.isfinite(first) and math.isfinite(last) and 0 < first <= last <= now
                and now - last <= max(settings["poll_seconds"] * 3, 90)
                and type(count) is int and count > 0 and ci.SHA256.fullmatch(row["key"])):
            return "watch_unavailable"
        state = {k: v for k, v in facts.items() if k != "latest_role"}
        if ci.digest({"rule": rule, "facts": state}) != row["key"]:
            return "clear"
        # A gateway poll is not an observer sample. Never extend the interval to now.
        if count < 3 or last - first < ci.RULES[rule]["seconds"]:
            return "clear"
        return {"maintenance-diagnosis-wait": "maintenance_wait",
                "unchanged-running-progress": "unchanged_progress"}[rule]
    except (ImportError, OSError, HTTPException, sqlite3.Error, ValueError, TypeError,
            KeyError, AttributeError, OverflowError, RuntimeError):
        return "watch_unavailable"
