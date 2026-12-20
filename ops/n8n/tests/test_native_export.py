"""Generate real health.json exports with synthetic probe inputs and an isolated incident store."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ops.n8n.router import Policy, Router

try:
    from forge_factory.supervisor import service
    from forge_factory.supervisor.probes import Sample
except ModuleNotFoundError as exc:
    if exc.name != "forge_factory":
        raise
    service = None


@unittest.skipIf(service is None, "Needs Forge-C environment and PYTHONPATH=factory/python")
class NativeExportTest(unittest.TestCase):
    def test_native_poll_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"NOTIFY_SOCKET": ""}), \
                patch.object(service, "emit"), patch("forge_factory.supervisor.router.emit"):
            home = Path(tmp) / "native"
            os.environ["FORGE_STATE_DIR"] = str(home.parent / "state")
            probes = Mock()
            native = service.Supervisor(service.load_policy(), probes, home=home,
                                        dispatch_enabled=False, finalizer_enabled=False)
            native.cre_poll = lambda samples, eligible: eligible
            native.export_dashboard_queues = Mock()
            policy = Policy.load(Path(__file__).resolve().parents[1] / "policy.example.json")
            observer = Router(home / "health.json", Path(tmp) / "cache.sqlite3", policy, provider=Mock())
            ready = Sample("fabro", "fabro_readiness", "HEALTHY")
            probes.all.return_value = [ready, Sample("gpu", "gpu_memory_pressure_when_available", "UNKNOWN")]
            native.poll_once()
            self.assertEqual(observer.assess()["decision"], "healthy")
            probes.all.return_value = [ready, Sample("fabro-run", "fabro_run_progress", "DEGRADED",
                                                    fault_type="STAGE_STALL", run_id="run-a")]
            health = native.poll_once()
            self.assertEqual(len(health["active_incidents"]), 1)
            self.assertEqual(observer.assess()["reason"], "stage_stall")
            probes.all.return_value = [ready]
            native.poll_once()
            self.assertEqual(observer.assess()["reason"], "active_incidents")
            for _ in range(native.p["thresholds"]["stable_polls_for_recovery"] - 1):
                native.poll_once()
            self.assertEqual(observer.assess()["decision"], "healthy")
            probes.all.return_value = [Sample("fabro", "fabro_readiness", "DOWN", fault_type="READINESS_FAILURE")]
            self.assertEqual(native.poll_once()["status"], "UNAVAILABLE")
            self.assertEqual(observer.assess()["reason"], "readiness_failure")
            observer.provider.assert_not_called()
