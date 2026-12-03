"""Owner 2026-11-10: while the supervisor acts, the floor tells each step live in a short, human-friendly sentence."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from forge_factory.lrtx import owner_lane_panel as P

HTML = Path(P.__file__).resolve().parents[1] / "dashboard/static/factory-floor.html"


def _log(tmp_path, rows):
    p = tmp_path / "log.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return p


def test_install_steps_reach_the_floor_with_whitelisted_fields_only(tmp_path):
    c = "346ae35817893b02bb43b90bd688dcd7a465e34b"
    rows = [{"at": "2026-11-10T21:27:11Z", "event": "close_unlaunched", "out": "{\"requests\": []}", "round": 1},
            {"at": "2026-11-10T21:29:39Z", "event": "captured", "expected_sha": "e" * 64, "budget": {"attempts": 44}},
            {"at": "2026-11-10T21:30:40Z", "event": "stop", "out": "rc=1 ticket xyz", "attempt": 2},
            {"at": "2026-11-10T21:30:41Z", "event": "stop_busy_retry", "attempt": 2, "wait_s": 20},
            {"at": "2026-11-10T21:31:41Z", "event": "deferred", "candidate": c, "reason": "Refused: STOP_INTENT_BUSY"},
            {"at": "2026-11-10T21:32:00Z", "event": "host_resource", "status": "WARN",
             "volumes": [{"path": "/", "free_gb": 12.5, "status": "WARN", "issues": ["x"]}, {"path": "/mnt/data", "status": "OK"}]},
            {"at": "2026-11-10T21:33:00Z", "event": "guard_recheck", "out": "secret"}]
    ev = P.deployer(path=str(_log(tmp_path, rows)))["events"]
    assert [e["event"] for e in ev] == ["close_unlaunched", "captured", "stop", "stop_busy_retry", "deferred", "host_resource"]
    assert ev[2] == {"at": "2026-11-10T21:30:40Z", "event": "stop", "attempt": 2}
    assert ev[4]["code"] == "STOP_INTENT_BUSY" and ev[4]["commit"] == c[:8]
    assert ev[5]["status"] == "WARN" and ev[5]["low"] == [{"path": "/", "free_gb": 12.5}]
    blob = json.dumps(ev)
    assert "ticket" not in blob and "expected_sha" not in blob and "secret" not in blob and "budget" not in blob


def _story_js():
    s = HTML.read_text()
    return s[s.index("function stFix("):s.index("const stEpoch")]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_every_step_has_a_plain_sentence_without_codes():
    events = [{"event": e, "commit": "346ae358", "subject": "Merge CAPA-218 and CAPA-219: x", "attempt": 2, "status": "WARN",
               "low": [{"path": "/", "free_gb": 12.5}], "code": "STOP_INTENT_BUSY"} for e in P.DEPLOYER_EVENTS]
    js = _story_js() + f"\nconsole.log(JSON.stringify({json.dumps(events)}.map(stDeploy)));"
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    for e, s in zip(events, out):
        assert s and s[0] in ("good", "bad", "work", "wait", "info", "owner"), e["event"]
        assert len(s[1]) < 160 and not re.search(r"\b[A-Z]+_[A-Z_]+\b", s[1]), (e["event"], s[1])
    said = dict(zip(P.DEPLOYER_EVENTS, (s[1] for s in out)))
    assert said["stop_busy_retry"].startswith("Another part of the line was busy")
    assert "tries again in about 10 minutes" in said["aborted_line_restored"]
    assert said["failed"].startswith("Installing") and "the line stayed busy" in said["failed"]


def test_the_sentence_under_the_eye_follows_the_current_step():
    s = HTML.read_text()
    assert "...ST_ACTING].includes(ev.event)" in s and "const ev = stLastAct(d);" in s
    for e in ("captured", "stop", "start", "stack_repair_start"):
        assert f'"{e}"' in s[s.index("const ST_ACTING"):s.index("const stLastAct")]
