"""hi-supervisor skill (owner 2026-11-29): the factory's Line Conductor rules on forge-c-hi conductor runs."""
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

from conftest import SKILLS

sys.path.insert(0, str(SKILLS / "hi-supervisor" / "scripts"))
import hi_supervisor as hs  # noqa: E402

NOW = time.time()
STAGES = ["sys-req", "sw-req", "sw-arch"]


def iso(ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - ago))


def project(root: Path, accepted=("sys-req",)):
    (root / ".hi/runs").mkdir(parents=True)
    (root / "needs").mkdir()
    (root / "needs/stakeholder-needs.md").write_text("needs\n")
    os.utime(root / "needs/stakeholder-needs.md", (NOW - 20000, NOW - 20000))   # inputs older than every pass
    (root / ".hi/project.json").write_text(json.dumps({"stages": STAGES, "roles": {}}))
    (root / ".hi/state.json").write_text(json.dumps({"stages": {
        s: {"outcome": "ACCEPTED", "run_id": "r0", "utc": iso(9000)} for s in accepted}}))


def add_pass(root: Path, run_id: str, *, ago: int, stage="sw-req", reason="", status="BLOCKED", limit=False):
    d = root / ".hi/runs" / run_id
    d.mkdir()
    ev = [{"step": "stage-start", "stage": stage, "ts": iso(ago + 60)},
          {"step": "role", "stage": stage, "role": "author", "model": "gpt-6.2-sol", "ts": iso(ago + 30),
           **({"cause": "usage-limit", "status": "error"} if limit else {"status": "ok"})},
          {"step": "stage-end", "stage": stage, "outcome": "BLOCKED" if status == "BLOCKED" else "ACCEPTED",
           "ts": iso(ago)}]
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
    (d / "summary.json").write_text(json.dumps({"status": status, "stages": [
        {"stage": stage, "outcome": "BLOCKED" if status == "BLOCKED" else "ACCEPTED", "reason": reason}]}))
    time.sleep(0.01)


def sup(tmp, root, **kw):
    return hs.Supervisor([("FULLV", root)], tmp / "state", floor_port=None, **kw)


class LineSupervisor(unittest.TestCase):
    def setUp(self):
        # The host checks read the real machine; with little free disk under /tmp a DISK_LOW issue opened in every
        # test (2026-11-29, 5 GB free). The tests fix the readings.
        for name, value in (("mem_available_gb", 16.0), ("disk_free_gb", 100.0)):
            orig = getattr(hs, name)
            setattr(hs, name, (lambda *a, v=value: v))
            self.addCleanup(setattr, hs, name, orig)
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "proj"
        self.root.mkdir()
        project(self.root)

    def issues(self, feed):
        return {i["error_code"]: i for i in feed["issues"]}

    def test_a_usage_limit_stop_is_infra_recovering_with_a_resume_proposal_and_the_feed_validates(self):
        add_pass(self.root, "r1", ago=600, limit=True,
                 reason="author harness failed (exit 1) in sw-req update: the account's usage limit is reached")
        feed = sup(self.tmp, self.root).run_cycle(NOW)          # raises when the feed breaks the contract
        i = self.issues(feed)["USAGE_LIMIT"]
        self.assertEqual((i["class"], i["status"], i["phase"]), ("INFRA", "RECOVERING", "SWE.1"))
        self.assertEqual(i["proposals"][0]["strategy"], "RESUME_AFTER_LIMIT_RESET")
        self.assertEqual(feed["supervisor"]["model_calls_healthy"], 0)
        self.assertEqual(feed["progress"], [])                  # only a system stage is accepted

    def test_an_api_without_credit_needs_the_owner_and_is_never_resumed(self):
        """Pass 67: the inspector's API credit ran out; only the owner adds credit or flips the access switch."""
        add_pass(self.root, "r1", ago=600,
                 reason="inspector harness failed (exit 1) in sys-req item: the API credit is used up; add credit or "
                        "switch the role to account access")
        feed = sup(self.tmp, self.root).run_cycle(NOW)
        i = self.issues(feed)["API_CREDIT_EXHAUSTED"]
        self.assertEqual((i["class"], i["status"], i["escalation"]["level"]), ("INFRA", "ESCALATED", "NEEDS_OWNER"))
        self.assertEqual(i["proposals"][0]["strategy"], "OWNER_ADD_CREDIT_OR_SWITCH_ACCESS")

    def test_the_same_stop_more_than_three_times_without_progress_stops_the_line(self):
        s = sup(self.tmp, self.root)
        for n in range(4):
            add_pass(self.root, f"r{n}", ago=4000 - n * 600, reason="open blocking findings ['F-sw-req-set-r1-001']")
            feed = s.run_cycle(NOW)
        i = self.issues(feed)["BLOCKED_FINDINGS"]
        self.assertEqual((i["status"], i["attempts"]["used"]), ("ESCALATED", 4))
        self.assertEqual((i["escalation"]["level"], i["escalation"]["reason"]), ("LINE_STOPPED", "SAME_ISSUE_EXCEEDED_3"))
        st = json.loads((self.root / ".hi/state.json").read_text())
        st["stages"]["sw-req"] = {"outcome": "ACCEPTED", "run_id": "r4", "utc": iso(100)}   # progress
        (self.root / ".hi/state.json").write_text(json.dumps(st))
        add_pass(self.root, "r4", ago=50, stage="sw-arch", reason="open blocking findings ['F-sw-arch-set-r1-001']")
        feed = s.run_cycle(NOW)
        by_phase = {i["phase"]: i for i in feed["issues"]}
        self.assertEqual(by_phase["SWE.1"]["status"], "RESOLVED")
        new = [i for i in feed["issues"] if i["status"] != "RESOLVED"]
        self.assertEqual([(i["phase"], i["attempts"]["used"]) for i in new], [("SWE.2", 1)])
        self.assertEqual(feed["progress"][0]["phase"], "SWE.1")

    def test_a_question_for_a_person_needs_the_owner_until_it_is_answered(self):
        (self.root / "hi/sw-req").mkdir(parents=True)
        (self.root / "hi/sw-req/requirements.json").write_text(json.dumps({"open_points": [
            {"id": "OP-SWR-001", "blocks": True, "returned_to": None, "text": "?"}]}))
        add_pass(self.root, "r1", ago=600, reason="blocking open points ['OP-SWR-001']")
        s = sup(self.tmp, self.root)
        i = self.issues(s.run_cycle(NOW))["OPEN_POINT_NEEDS_OWNER"]
        self.assertEqual((i["class"], i["status"], i["escalation"]["level"]), ("PRODUCT", "ESCALATED", "NEEDS_OWNER"))
        (self.root / ".hi/answers.json").write_text(json.dumps({"answers": [
            {"stage": "sw-req", "open_point": "OP-SWR-001", "answer": "x"}]}))
        feed = s.run_cycle(NOW)
        self.assertEqual(self.issues(feed)["OPEN_POINT_NEEDS_OWNER"]["status"], "RESOLVED")
        self.assertEqual(self.issues(feed)["DECIDED_RESUME"]["status"], "RECOVERING")

    def test_act_needs_an_owner_grant_and_never_acts_on_an_escalated_issue(self):
        add_pass(self.root, "r1", ago=600, reason="open blocking findings ['F-sw-req-set-r1-001']")
        feed = sup(self.tmp, self.root, mode="ACT", dry_run=True).run_cycle(NOW)
        self.assertEqual(feed["placement"]["authorization"]["code"], "NO_OWNER_GRANT")
        self.assertEqual((feed["supervisor"]["mode"], feed["placement"]["actions"]), ("OBSERVE", []))
        (self.tmp / "state/grant.json").write_text(json.dumps({
            "authorization_id": "GRANT-1", "granted_by": "owner", "decision": "test", "expires_at": iso(-3600)}))
        feed = sup(self.tmp, self.root, mode="ACT", dry_run=True).run_cycle(NOW)
        self.assertEqual(feed["supervisor"]["mode"], "PILOT")
        self.assertEqual([(a["action"], a["outcome"], a["detail"]) for a in feed["placement"]["actions"]],
                         [("START_NEXT_PASS", "DONE", "DRY_RUN_PASS_1")])
        (self.root / "hi/sw-req").mkdir(parents=True)
        (self.root / "hi/sw-req/requirements.json").write_text(json.dumps({"open_points": [
            {"id": "OP-SWR-002", "blocks": True, "returned_to": None}]}))
        add_pass(self.root, "r2", ago=100, reason="blocking open points ['OP-SWR-002']")
        feed = sup(self.tmp, self.root, mode="ACT", dry_run=True).run_cycle(NOW + 700)
        self.assertEqual([a["action"] for a in feed["placement"]["actions"]], [])

    def test_a_later_successful_pass_resolves_and_the_owner_can_acknowledge(self):
        add_pass(self.root, "r1", ago=900, limit=True, reason="usage limit is reached")
        s = sup(self.tmp, self.root)
        iid = self.issues(s.run_cycle(NOW))["USAGE_LIMIT"]["issue_id"]
        out = hs.acknowledge(self.tmp / "state", iid, "owner", "seen")
        self.assertTrue(out["acknowledged"])
        add_pass(self.root, "r2", ago=60, status="DONE")
        feed = s.run_cycle(NOW)
        self.assertEqual(self.issues(feed)["USAGE_LIMIT"]["status"], "RESOLVED")
        log = [json.loads(line)["event"] for line in (self.tmp / "state/issues.jsonl").read_text().splitlines()]
        self.assertEqual(log, ["OPENED", "ACKNOWLEDGED", "RESOLVED"])

    def test_the_guard_refuses_every_connection_but_the_floor_port(self):
        before = hs.GUARD["blocked"]
        hs.install_guard({1})
        try:
            with self.assertRaises(PermissionError):
                socket.create_connection(("api.anthropic.com", 443), timeout=1)
            self.assertGreaterEqual(hs.GUARD["blocked"], before + 1)   # one per address tried
        finally:
            socket.socket.connect = hs._REAL_CONNECT


if __name__ == "__main__":
    unittest.main()


def test_the_state_folder_must_lie_outside_the_project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    project(root)
    try:
        hs.Supervisor([("P", root)], root / ".hi" / "supervisor")
    except ValueError as exc:
        assert "outside" in str(exc)
    else:
        raise AssertionError("a state folder inside the project was accepted")


def test_a_pass_starts_the_installed_conductor_over_the_projects_stages(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    project(root)
    calls = []
    monkeypatch.setattr(hs.shutil, "which", lambda _n: None)
    monkeypatch.setattr(hs.subprocess, "Popen", lambda cmd, **kw: calls.append((cmd, kw)))
    monkeypatch.setattr(hs.subprocess, "run", lambda *a, **kw: type("R", (), {"stdout": "", "returncode": 0})())
    s = hs.Supervisor([("P", root)], tmp_path / "state")
    assert s.launch(root) == (False, "CONDUCTOR_NOT_INSTALLED")
    c = root / ".agents/skills/hi-conductor/scripts/conduct.py"
    c.parent.mkdir(parents=True)
    c.write_text("")
    ok, detail = s.launch(root)
    assert ok and detail == "PASS_1"
    inner = calls[0][0][-1]
    assert ".agents/skills/hi-conductor/scripts/conduct.py --stage sys-req --until sw-arch" in inner
    assert calls[0][1]["start_new_session"] is True
