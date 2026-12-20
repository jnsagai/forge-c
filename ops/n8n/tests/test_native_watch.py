import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ops.n8n.native_watch import observe

try:
    from forge_factory.lrtx import continuous_improvement as ci
except ModuleNotFoundError:
    ci = None


@unittest.skipIf(ci is None, "Needs Forge-C environment and PYTHONPATH=factory/python")
class NativeWatchTest(unittest.TestCase):
    now = 1_800_000_000
    url = "http://127.0.0.1:32381/floor.json?line=local"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ci.Store(Path(temp.name) / "observer.sqlite3")
        self.config = Path(temp.name) / "config.json"
        self.config.write_text(json.dumps({
            "schema": "forge-c/continuous-improvement/1", "mcp_tools": ci.TOOLS,
            "poll_seconds": 30, "reviewers": {
                role: {"lines": ["line1"], "heartbeat": str(Path(temp.name) / role)}
                for role in ci.REVIEWERS
            },
            "database": str(self.store.path), "sources": {"line1": self.url},
        }))
        self.feed = {
            "schema": "forge-c/factory-floor/1",
            "monitor": {"connection": {"source_state": "CURRENT", "feed_at": self.now}},
            "orders": [{"state": "RUNNING", "wo": "order1", "at": "SWE.3"}],
            "supervisor": {"fabro_run_id": "run1", "current_cell": "cell1",
                           "requirements": {"approved": 5}},
        }

    def seed(self, *ages):
        self.store.initialize()
        facts = ci.project_feed(self.feed, "line1", self.now)
        for age in ages:
            self.store.watch("line1", facts, self.now - age, 30)

    def check(self, expected):
        with patch.object(ci, "request_json", return_value=self.feed) as request:
            self.assertEqual(observe(self.config, "line1", self.now), expected)
            request.assert_called_once_with(self.url, timeout=3)

    def test_native_progress_window_and_changed_evidence(self):
        self.seed(*range(600, -1, -30))
        before = self.store.path.read_bytes()
        self.check("unchanged_progress")
        self.feed["supervisor"]["requirements"]["approved"] += 1
        self.check("clear")  # previous brief still exists
        self.assertEqual(before, self.store.path.read_bytes())

    def test_maintenance_requires_three_observer_samples_and_full_window(self):
        self.feed["supervisor"].update(
            status="MAINTENANCE_DISPATCHED", fresh=True,
            maintainer={"status": "REPAIR_DIAGNOSIS_REQUIRED", "fresh": True},
        )
        self.seed(90, 60)
        self.check("clear")
        self.seed(31)
        self.check("clear")
        self.seed(30)
        self.check("maintenance_wait")
        self.feed["supervisor"]["fabro_run_id"] = "run2"
        self.check("clear")

    def test_old_watch_or_stale_feed_never_alerts(self):
        self.seed(*range(720, 119, -30))
        self.check("watch_unavailable")
        self.feed["monitor"]["connection"]["feed_at"] -= 151
        self.check("watch_unavailable")
        self.feed.pop("orders")
        self.check("watch_unavailable")

    def test_missing_database_is_never_created(self):
        self.check("watch_unavailable")
        self.assertFalse(self.store.path.exists())
        with patch.object(ci, "request_json", side_effect=TimeoutError):
            self.assertEqual(observe(self.config, "line1", self.now), "watch_unavailable")

    def test_idle_line_ignores_old_watch_and_bad_records_are_unavailable(self):
        self.seed(*range(600, -1, -30))
        with self.store.connect(write=True) as db:
            db.execute("UPDATE watches SET samples='corrupt'")
        self.check("watch_unavailable")
        self.feed["orders"] = []
        self.check("clear")
