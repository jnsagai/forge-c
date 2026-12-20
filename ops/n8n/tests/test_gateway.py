"""Offline replay of the external observer including the real HTTP and SQLite boundaries."""

import json
import os
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from ops.n8n import gateway, native_watch
from ops.n8n.router import DAY, Policy, Router
from ops.n8n.telemetry import LIMIT

BASE = Path(__file__).resolve().parents[1]
ADVICE = {"category": "stalled_progress", "next_check": "stage_events"}


class GatewayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.health = self.root / "state/supervisor/health.json"
        self.health.parent.mkdir(parents=True)
        self.db = self.root / "control/observer.sqlite3"
        self.now = 1800000000
        self.policy = Policy.load(BASE / "policy.codex.example.json")
        self.provider = Mock(return_value=ADVICE)
        self.token = secrets.token_hex(32)
        self.router = self.start()
        self.client = TestClient(gateway.create_app(self.router, self.token))
        self.client.headers["Authorization"] = "Bearer " + self.token
        self.addCleanup(self.client.close)

    def start(self):
        return Router(self.health, self.db, self.policy, clock=lambda: self.now, provider=self.provider)

    def write(self, *faults, active=None, age=0, **extra):
        data = {
            "status": "DEGRADED" if faults else "HEALTHY",
            "last_poll": datetime.fromtimestamp(self.now - age, UTC).isoformat().replace("+00:00", "Z"),
            "components": [{"id": "fabro:fabro_readiness", "status": "HEALTHY"},
                           {"id": "dashboard:dashboard_health", "status": "UNKNOWN"}] + [
                {"id": "private-probe", "status": "DEGRADED", "fault_type": fault,
                 "metrics": {"private_metric": "private-source"}} for fault in faults
            ],
            "active_incidents": active or [], "dispatched": [{"path": "private-path"}], **extra,
        }
        self.health.write_text(json.dumps(data))

    def test_auth_binding_and_body_shape(self):
        self.write("QUEUE_STALL")
        with self.assertRaises(ValueError):
            gateway.create_app(self.router, "")
        for method, path in [("GET", "assessment"), ("GET", "summary"), ("POST", "diagnose")]:
            resp = self.client.request(method, "/v1/" + path, headers={"Authorization": "Bearer invalid"})
            self.assertEqual(resp.status_code, 401)
        self.assertEqual(self.client.get("/v1/assessment?model=x").status_code, 400)
        self.assertEqual(self.client.post("/v1/repair").status_code, 404)
        self.assertEqual(self.client.get("/docs").status_code, 404)
        self.assertEqual(self.client.post("/v1/diagnose", content="bad").status_code, 415)
        for raw in ['{"incident_id":3}', '[]', '{}', 'null', '!', '{"model":"manual","incident_id":"abc"}',
                    '{"incident_id":"x","incident_id":"aabbccddeeffaabbccddeeff"}', 'x' * 257]:
            response = self.client.post("/v1/diagnose", content=raw, headers={"Content-Type": "application/json"})
            self.assertIn(response.status_code, (400, 413))
            self.assertNotIn(raw, response.text)
        self.provider.assert_not_called()

    def test_live_contract_and_redaction(self):
        self.write("STAGE_STALL", active=["private-order-id"])
        raw = self.health.read_bytes()
        resp = self.client.get("/v1/assessment")
        self.assertEqual(resp.headers["cache-control"], "no-store")
        result = resp.json()
        self.assertEqual(result["decision"], "diagnose")
        request = {"incident_id": result["incident_id"]}
        answer = self.client.post("/v1/diagnose", json=request).json()
        self.assertEqual(answer, {**request, **ADVICE, "reason": "stage_stall", "status": "advisory", "notify": True})
        self.assertEqual(self.client.get("/v1/summary").json()["advisories_24h"], 1)
        self.assertEqual(self.provider.call_args.args[:2], ("codex", "gpt-6.1-terra"))
        self.assertNotIn("private", str([answer, result, self.provider.call_args]))
        self.assertNotIn(b"private", self.db.read_bytes())
        self.assertEqual(self.health.read_bytes(), raw)

    def test_health_and_optional_watch_are_model_free(self):
        self.write()
        for _ in range(10):
            self.assertEqual(self.router.assess()["decision"], "healthy")
        self.router.watch = (self.root / "config", "line")
        for reason in ("maintenance_wait", "unchanged_progress", "watch_unavailable"):
            with patch.object(native_watch, "observe", return_value=reason):
                alert = self.router.assess()
                self.assertEqual(alert["reason"], reason)
                self.assertEqual(alert["decision"], "alert")
                self.assertFalse(self.router.diagnose(alert["incident_id"])["notify"])
        self.assertEqual(self.router.summary()["healthy_24h"], 10)
        self.provider.assert_not_called()

    def test_unreliable_sources_never_request_models(self):
        self.assertEqual(self.router.assess()["reason"], "telemetry_missing")
        for raw in (b'{', b'null', b'{' * (LIMIT + 1), b'{}', b'[]', b'\xff'):
            self.health.write_bytes(raw)
            self.assertEqual(self.router.assess()["decision"], "alert")
        for change in ({"age": 181}, {"age": -31}, {"status": "UNKNOWN"}, {"active": ["open"]},
                       {"components": []}, {"last_poll": "2026-03-01"}, {"components": [1]}, {"status": "bad"}):
            self.write(**change)
            self.assertEqual(self.router.assess()["decision"], "alert")
        self.write("RAM_PRESSURE", status="HEALTHY")
        self.assertEqual(self.router.assess()["reason"], "telemetry_inconsistent")
        self.provider.assert_not_called()

    def test_read_only_default_and_no_implicit_route(self):
        self.router.policy = Policy.load(BASE / "policy.example.json")
        self.write("READINESS_FAILURE", status="UNAVAILABLE")
        first = self.router.assess()
        self.assertTrue(first["notify"])
        self.assertFalse(self.router.assess()["notify"])
        self.assertEqual(first["decision"], "alert")
        self.router.policy = replace(self.policy, routes={"investigate": self.policy.routes["investigate"]})
        self.now += self.policy.cooldown_seconds
        self.write("DISK_PRESSURE")
        self.assertEqual(self.router.assess()["status"], "disabled")
        self.provider.assert_not_called()

    def test_expired_or_changed_incident_is_stale(self):
        self.write("QUEUE_STALL")
        key = self.router.assess()["incident_id"]
        self.now += 121
        self.assertEqual(self.router.diagnose(key)["status"], "stale")
        key2 = self.router.assess()["incident_id"]
        self.assertNotEqual(key, key2)
        self.write("STAGE_STALL")
        self.assertEqual(self.router.diagnose(key2)["status"], "stale")
        self.write()
        self.assertEqual(self.router.diagnose(key2)["status"], "stale")
        self.provider.assert_not_called()

    def test_concurrent_requests_reserve_one_job_and_escalate_once_after_restart(self):
        self.write("RAM_PRESSURE")
        key = self.router.assess()["incident_id"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(self.router.diagnose, [key] * 8))
        self.assertEqual(sum(r["notify"] for r in outcomes), 1)
        self.assertEqual(self.provider.call_count, 1)
        self.assertEqual(self.provider.call_args.args[1], "gpt-6-luna")
        other = self.start()
        self.assertFalse(other.assess()["notify"])
        self.now += self.policy.cooldown_seconds
        self.write("RAM_PRESSURE")
        fresh = other.assess()["incident_id"]
        self.assertNotEqual(key, fresh)
        self.assertEqual(other.diagnose(key)["status"], "stale")
        self.assertEqual(other.diagnose(fresh)["status"], "advisory")
        self.assertEqual(self.provider.call_args.args[1], "gpt-6.2-sol")
        self.now += self.policy.cooldown_seconds
        self.write("RAM_PRESSURE")
        self.assertEqual(other.assess()["status"], "budget_exhausted")
        self.assertEqual(other.summary()["incidents_7d"], 1)
        self.assertEqual(self.provider.call_count, 2)

    def test_failed_calls_count_against_rolling_limit(self):
        self.router.policy = replace(self.policy, budget_24h=1)
        self.provider.side_effect = RuntimeError("private")
        self.write("DISK_PRESSURE", "MCP_HANDSHAKE_FAILURE")
        result = self.router.diagnose(self.router.assess()["incident_id"])
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn("private", str(result))
        self.assertEqual(self.provider.call_args.args[1], "gpt-6.2-sol")
        self.write("STAGE_STALL")
        self.assertEqual(self.router.assess()["status"], "budget_exhausted")
        self.assertEqual(self.router.summary()["unavailable_24h"], 1)
        self.now += DAY
        self.write("STAGE_STALL")
        self.assertEqual(self.router.assess()["decision"], "diagnose")
        self.assertEqual(self.router.summary()["attempts_24h"], 0)
        self.assertEqual(self.router.summary()["attempts_7d"], 1)
        self.now += 7 * DAY
        self.assertEqual(self.router.summary()["attempts_7d"], 0)

    def test_environment_uses_private_state_only(self):
        env = {"FORGE_SUPERVISOR_TOKEN": self.token, "FORGE_STATE_DIR": str(self.health.parents[1]),
               "FORGE_OBSERVER_HOME": str(self.db.parent)}
        self.now = datetime.now(UTC).timestamp()
        self.write()
        with patch.dict(os.environ, env, clear=True):
            with TestClient(gateway.from_environment()) as app:
                headers = {"Authorization": "Bearer " + self.token}
                self.assertEqual(app.get("/v1/assessment", headers=headers).json()["decision"], "healthy")
            os.environ["FORGE_OBSERVER_HOME"] = env["FORGE_STATE_DIR"]
            with self.assertRaises(ValueError):
                gateway.from_environment()

    def test_policy_rejects_bad_limits_unknown_keys_or_routes(self):
        cfg = self.root / "policy.json"
        for change in ({"cooldown_seconds": 0}, {"budget_24h": True}, {"extra": True}, {"routes": {"bad": {}}},
                       {"routes": {"triage": {"backend": "cmd", "model": "x"}}}):
            cfg.write_text(json.dumps({**vars(self.policy), **change}))
            with self.assertRaises((ValueError, TypeError)):
                Policy.load(cfg)

    def test_outage_and_partial_recovery_do_not_renew_a_native_episode(self):
        self.write("STAGE_STALL", active=["same"])
        incident = self.router.assess()["incident_id"]
        self.router.diagnose(incident)
        self.health.unlink()
        self.assertEqual(self.router.assess()["reason"], "telemetry_missing")
        self.write(active=["same"])
        self.assertEqual(self.router.assess()["reason"], "active_incidents")
        self.write("STAGE_STALL", active=["same"])
        self.assertFalse(self.router.assess()["notify"])
        self.assertEqual(self.router.diagnose(incident)["status"], "duplicate")
        self.assertEqual(self.provider.call_count, 1)
        self.now += self.policy.cooldown_seconds
        self.write("STAGE_STALL", active=["same"])
        self.router.diagnose(self.router.assess()["incident_id"])
        self.assertEqual(self.provider.call_args.args[1], "gpt-6.2-sol")

    def test_recovery_during_inference_drops_stale_advice(self):
        self.write("STAGE_STALL")
        key = self.router.assess()["incident_id"]

        def recover(*args):
            self.write()
            return ADVICE

        self.provider.side_effect = recover
        answer = self.router.diagnose(key)
        self.assertEqual(answer["status"], "stale")
        self.assertFalse(answer["notify"])
        self.assertNotIn("next_check", answer)
        self.assertEqual(self.router.summary()["attempts_24h"], 1)
