"""Autonomous line M1 (owner 2026-11-03): the floor's supervisor station - read-only and model-free, from the Line
Conductor's issues feed forge-c/supervisor-issues/1; a missing, stale or malformed feed never hides the floor, the
line=local passthrough carries it, the payload has no reasoning/prompt/completion or free agent text, no new POST route."""
# ruff: noqa: F811 - the shared `line` fixture is imported from test_line_conductor_m1
from __future__ import annotations

import ast
import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from forge_factory.afo import line_conductor as LC
from forge_factory.lrtx import floor_api as F
from forge_factory.lrtx import progress_api as P
from test_line_conductor_m1 import IWDG, PROSE, T0, _iso, _serve, by_wo, conductor, line  # noqa: F401 - shared fixture

pytestmark = pytest.mark.skipif(not LC.SCHEMA_PATH.is_file(), reason="supervisor-issues contract not in this checkout")

# --------------------------------------------------------------------------------------- the floor station
def test_the_floor_survives_a_missing_stale_or_malformed_feed(line, monkeypatch):
    assert F.supervisor_station()["reason"] == "NO_SUPERVISOR_ON_THIS_LINE"
    feed_file = line["tmp"] / "feed/issues.json"
    monkeypatch.setenv("FORGE_FLOOR_SUPERVISOR_FEED", str(feed_file))
    assert F.supervisor_station() == {"available": False, "reason": "FEED_MISSING"}
    feed_file.parent.mkdir()
    feed_file.write_text("{not json")
    assert F.supervisor_station()["reason"] == "FEED_MALFORMED"
    good = conductor(line).cycle()
    feed_file.write_text(json.dumps({**good, "issues": [{**good["issues"][0], "summary": "<script>x</script>!"}]}))
    assert F.supervisor_station()["reason"] == "FEED_MALFORMED"  # schema-invalid is not shown
    feed_file.write_text(json.dumps({**good, "generated_at": "2026-01-01T00:00:00Z"}))
    st = F.supervisor_station()
    assert st["available"] is False and st["reason"] == "FEED_STALE" and "issues" not in st
    for body in ("{not json", json.dumps({**good, "generated_at": "2026-01-01T00:00:00Z"})):
        feed_file.write_text(body)
        fl = F.floor()
        assert fl["supervisor"]["available"] is False and "halls" in fl and fl["orders"]
    feed_file.write_text(json.dumps(good))
    shutil.copy(LC.journal_path(), feed_file.with_name("issues.jsonl"))
    st = F.supervisor_station()
    assert st["available"] is True and len(st["issues"]) == len(good["issues"]) and st["log"]
    # owner 2026-11-11: optional why/after are built by floor_why from fixed templates over recorded codes
    assert set(st["log"][0]) - {"why", "after"} == {"at", "event", "issue_id", "status", "class", "error_code",
                                                      "wo", "phase"}


def test_the_line_local_passthrough_carries_the_supervisor(line, monkeypatch):
    conductor(line).cycle()
    monkeypatch.setenv("FORGE_FLOOR_SUPERVISOR_FEED", str(LC.feed_path()))
    up, up_port = _serve(P.Handler)  # the Omniverse2 floor
    monkeypatch.setenv("FORGE_FLOOR_LINES", json.dumps([{"id": "local", "label": "Local", "url": f"http://127.0.0.1:{up_port}"},
                                                        {"id": "cloud", "label": "Cloud"}]))
    me, me_port = _serve(P.Handler)  # the loop10 two-line floor
    try:
        get = lambda p: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{me_port}{p}", timeout=20).read())  # noqa: E731
        local = get("/floor.json?line=local")["supervisor"]
        assert local["available"] is True and any(i["wo"] == IWDG.format(n=6, l=22) for i in local["issues"])
        assert get("/supervisor.json?line=local")["issues"] == local["issues"]
        assert get("/supervisor.json")["available"] is True
    finally:
        up.shutdown()
        me.shutdown()


def test_the_cloud_line_has_no_supervisor(line, monkeypatch):
    monkeypatch.delenv("FORGE_FLOOR_SUPERVISOR_FEED", raising=False)
    assert F.floor()["supervisor"] == {"available": False, "reason": "NO_SUPERVISOR_ON_THIS_LINE"}
    page = Path(P.FLOOR_PAGE).read_text()
    assert "NO_SUPERVISOR_ON_THIS_LINE" in page and "No supervisor on this line." in page


FORBIDDEN_KEYS = {"reasoning", "reasoning_content", "thinking", "prompt", "prompts", "completion", "completions", "messages",
                  "content", "response", "raw", "chain_of_thought", "detail", "excerpt", "redacted_summary"}


def _keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _keys(v)


def test_no_reasoning_prompt_completion_or_free_agent_text(line, monkeypatch):
    ws = line["state"] / "workorders" / IWDG.format(n=6, l=22) / "workspace"
    with (ws / ".forge-run/gates/gate-log.jsonl").open("a") as f:  # an agent-reported (non-deterministic) prose issue
        f.write(json.dumps({"phase": "SWE.6", "step": "author", "result": "REJECTED", "issues": [PROSE],
                            "ts": _iso(T0 + 4300)}) + "\n")
    feed = conductor(line).cycle()
    monkeypatch.setenv("FORGE_FLOOR_SUPERVISOR_FEED", str(LC.feed_path()))
    station = F.supervisor_station()
    for payload in (feed, station, F.floor()["supervisor"]):
        text = json.dumps(payload)
        assert "MARKER-PROSE" not in text and "flaky" not in text
        assert not FORBIDDEN_KEYS & set(_keys(payload))
    for i in feed["issues"]:  # every summary is a fixed template over codes
        assert i["summary"].split(" ", 1)[0] in ("SWE.1", "SWE.2", "SWE.3", "SWE.4", "SWE.5", "SWE.6", "-", "002", "AFO")


def test_no_supervisor_mutation_route(line):
    tree = ast.parse(Path(P.__file__).read_text())
    handler = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Handler")
    assert {f.name for f in handler.body if isinstance(f, ast.FunctionDef) and f.name.startswith("do_")} == {"do_GET", "do_POST"}
    post = next(f for f in handler.body if isinstance(f, ast.FunctionDef) and f.name == "do_POST")
    routes = {c.value for c in ast.walk(post) if isinstance(c, ast.Constant) and isinstance(c.value, str) and c.value[:1] == "/" and len(c.value) > 1}
    # The POST allowlist covers owner settings and the operator chat relay.
    # Supervisor projections remain read-only.
    assert routes == {"/claude-mode", "/inspector-mode", "/operator-chat/", "/partial-inspection.json"}
    srv, port = _serve(P.Handler)
    try:
        for path in ("/supervisor.json", "/supervisor/ack", "/floor.json"):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req, timeout=10)
            assert e.value.code == 404
    finally:
        srv.shutdown()


def test_the_page_ports_the_mockup_read_only():
    page = Path(P.FLOOR_PAGE).read_text()
    # owner 2026-11-08: the humanoid became a robotic eye; same five modes, its tools are a reticle, a gear ring and an alert ring
    for s in ('id="sup-bot"', 'class="sup-eye', "m-patrol", "m-diagnose", "m-repair", "m-owner", "t-reticle", "t-gear", "t-alert",
              "prefers-reduced-motion", "function supMode", "supStrike", "Last good part", "Same-issue strikes", "Supervisor log",
              "supervisor ack"):
        assert s in page, s
    assert "data-answer" not in page and "mode-pick" not in page  # no decision buttons (decision 10)
    assert page.count('method: "POST"') == 1  # only the existing cloud-mode control posts


def test_history_folds_away_and_tables_stack_on_phones():
    """Owner 2026-11-08: the floor was polluted by history lists. Open items stay visible; history, the log and the
    conductor's rules fold away (open state survives the 5 s refresh); tables become stacked rows at phone width."""
    page = Path(P.FLOOR_PAGE).read_text()
    assert 'class="b-head"' not in page and 'class="arm-r"' not in page and ".sup-bot" not in page  # the humanoid is gone
    for key in ("rt-jobs", "sup-resolved", "sup-rules", "sup-log"):
        assert f'data-more="{key}"' in page, key
    assert 'FLOOR_OPEN = {}' in page and '"toggle"' in page
    assert "@media (max-width: 640px)" in page and "table.rt thead { display: none; }" in page
    for tbody in ("sup-log", "ol-planner", "ol-capa", "orders"):
        head = page.split(f'id="{tbody}"')[0]
        assert head[head.rindex("<table"):].startswith('<table class="rt">'), tbody


def test_story_is_plain_language_and_the_ring_follows_the_situation():
    """Owner 2026-11-08: ring colour per situation; a human-readable 'What's happening' story, not technical codes."""
    import shutil
    import subprocess

    import pytest

    page = Path(P.FLOOR_PAGE).read_text()
    for s in ('class="halo"', "--ring-c: var(--go)", "--ring-c: var(--warn)", "--ring-c: var(--stop)", 'id="eye-key"',
              'id="story"', "What's happening", 'data-more="story-earlier"'):
        assert s in page, s
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed: frontend execution NOT_RUN")
    js = page[page.index("// Owner 2026-11-08: \"a log and trace"):page.index("function renderSupervisor(d) {")]
    esc = next(line for line in page.splitlines() if line.startswith("const esc ="))
    modes = page[page.index("const SUP_MODES"):page.index("const SUP_OFF")]
    mode_fn = page[page.index("const supNeedsYou"):page.index("function supPose")]
    fixture = "\n".join((esc, modes, mode_fn, js)) + """
const d = {supervisor: {available: true, issues: [{status: 'RECOVERING', wo: 'WO-F014-SWE1-GPIOL-20261107-L40F', phase: 'SWE.1',
   error_code: 'MISSING_REQUIRED_OUTPUT:software_requirements.md', class: 'MODEL_CONVERGENCE', updated_at: '2026-11-08T11:00:29Z'}],
  log: [{at: '2026-11-08T11:00:29Z', event: 'CHANGED', issue_id: 'SUP-1', status: 'RECOVERING', class: 'MODEL_CONVERGENCE',
         error_code: 'MISSING_REQUIRED_OUTPUT:software_requirements.md', wo: 'WO-F014-SWE1-GPIOL-20261107-L40F', phase: 'SWE.1'},
        {at: '2026-11-08T10:43:41Z', event: 'RESOLVED', issue_id: 'SUP-2', status: 'RESOLVED', class: 'INFRA', error_code: 'RUN_NOT_COMPLETED',
         wo: 'WO-F014-SWE1-GPIOL-20261107-L40E', phase: 'SWE.1'},
        {at: '2026-11-07T10:43:41Z', event: 'OPENED', issue_id: 'SUP-3', status: 'OPEN', class: 'MODEL_CONVERGENCE',
         error_code: 'MISSING_REQUIRED_OUTPUT:software_verification_report.md, REQUIRED_TOOL_NOT_PASS:run_robot, VT:SWR_NOT_VERIFIED',
         wo: 'WO-F014-SWE6-AFOQUAL-20261104-L90R', phase: 'SWE.6'}]},
 owner_lane: {available: true, planner: [{order: 'WO-F014-SWE1-GPIOL-20261107-L40F', job_state: 'SUCCEEDED', decision: 'NEEDS_EVIDENCE',
   created: 1794134660.8, order_reason: 'LOCAL_DIAGNOSIS_FAILED:MISSING_EVIDENCE:afo-agent-x'}]},
 deployer: {available: true, events: [
  {at: '2026-11-08T05:00:00Z', event: 'crash_recovery_failed', code: 'FABRO_NOT_HEALTHY'},
  {at: '2026-11-08T05:10:00Z', event: 'crash_recovery_failed', code: 'FABRO_NOT_HEALTHY'},
  {at: '2026-11-08T06:24:51Z', event: 'gate', commit: '383d5462', subject: 'fix(afo): the model swap no longer holds the line queue lock (CAPA-193)', result: 'ELIGIBLE_FOR_OFFLINE_REVIEW'},
  {at: '2026-11-08T11:08:34Z', event: 'deployed', commit: '383d5462', subject: 'fix(afo): the model swap no longer holds the line queue lock (CAPA-193)'}]}};
const items = storyItems(d), texts = items.map((i) => i.text).join('\\n');
for (const bad of ['MISSING_REQUIRED_OUTPUT', 'RUN_NOT_COMPLETED', 'NEEDS_EVIDENCE', 'FABRO_NOT_HEALTHY', 'SUP-', 'WO-F014', '.md', 'fix(afo)', 'ELIGIBLE'])
  if (texts.includes(bad)) throw Error('technical text in story: ' + bad + '\\n' + texts);
for (const good of ['GPIO driver order L40F', 'the software requirements', 'Installed', 'CAPA-193', 'Safety check passed', 'repair planner', 'Solved'])
  if (!texts.includes(good)) throw Error('missing: ' + good + '\\n' + texts);
if (items[0].text.indexOf('Installed') !== 0) throw Error('not newest first: ' + items[0].text);
if (!items.some((i) => i.n === 2)) throw Error('repeated events not folded');
if (!items.some((i) => i.issue === 'SUP-1')) throw Error('no trace link to the issue');
const station = () => storyNow(d, supMode(d.supervisor));
const now = station();
if (supMode(d.supervisor) !== 'diagnose' || !now.includes('running retry has yet to be confirmed'))
  throw Error('unlinked recovery: ' + now);
const [issue] = d.supervisor.issues;
issue.floor_retry = 'WO-F014-SWE1-GPIOL-20261107-L40G';
d.monitor = {work: {drivers: [{work_order: 'WO-F014-SWE1-GPIOL-20261107-L40H'}]}};
const unconfirmed = station();
if (!unconfirmed.includes('order L40G') || !unconfirmed.includes('Current execution is unconfirmed') || unconfirmed.includes('L40H'))
  throw Error('unrelated live run: ' + unconfirmed);
d.monitor.work.drivers.push({work_order: issue.floor_retry});
const now2 = station();
if (SUP_MODES.repair[0] !== 'Recovery watch' || !now2.includes('monitoring GPIO driver order L40G')
    || !now2.includes('retry for GPIO driver order L40F') || now2.includes('Repairing'))
  throw Error('running retry: ' + now2);
issue.escalation = {level: 'NEEDS_OWNER', acknowledged: false};
if (supMode(d.supervisor) !== 'owner' || !station().includes('Waiting for your decision on the GPIO driver order L40F'))
  throw Error('owner decision: ' + station());
"""
    r = subprocess.run([node, "-e", fixture], check=False, capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr[-1500:]
