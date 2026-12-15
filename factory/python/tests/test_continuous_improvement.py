import asyncio
import json
import sqlite3
import time
from pathlib import Path

import pytest
from forge_factory.common import REPO_ROOT, utc_now
from forge_factory.lrtx import continuous_improvement as improvement


def setup(tmp_path):
    config = improvement.read_config(REPO_ROOT / "config/factory/continuous-improvement.json")
    config["database"] = str(tmp_path / "evidence.sqlite3")
    for role, status in (("supervisor", "MAINTENANCE_DISPATCHED"), ("maintainer", "REPAIR_DIAGNOSIS_REQUIRED")):
        path = tmp_path / (role + ".json")
        path.write_text(json.dumps({"updated_at": utc_now(), "status": status, "order": "WO-001", "fabro_run_id": "RUN-001"}))
        config["reviewers"][role]["heartbeat"] = str(path)
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps(config))
    store = improvement.Store(Path(config["database"]))
    store.initialize()
    return store, config, cfg


def evidence(store, line="twin"):
    facts = {"line": line, "order": "WO-001", "run": "RUN-001", "phase": "SWE.3", "cell": "inspection",
             "state": "SUCCEEDED", "supervisor": "MAINTENANCE_DISPATCHED", "maintainer": "REPAIR_DIAGNOSIS_REQUIRED",
             "maintenance_current": True, "progress": {"judged": 36}, "latest_role": "maintainer"}
    now = time.time()
    assert store.watch(line, facts, now - 61, 30) is None
    assert store.watch(line, facts, now - 30, 30) is None
    key = store.watch(line, facts, now, 30)
    assert key
    return key


def test_real_mcp_proposal_requires_both_roles(tmp_path):
    store, cfg, cfg_path = setup(tmp_path)
    key = evidence(store)

    async def call(tool, **kwargs):
        return await improvement.call_mcp(cfg_path, tool, kwargs)

    listed = asyncio.run(call("list_improvement_briefs"))
    assert [row["evidence"] for row in listed["cases"]] == [key]
    brief = asyncio.run(call("get_improvement_brief", evidence_id=key))
    assert brief["facts"]["run"] == "RUN-001"
    result = asyncio.run(call("submit_improvement_proposal", evidence_id=key,
                              question="Why is the diagnosis waiting after dispatch?",
                              hypothesis="The maintenance intake may lack a bound diagnosis receipt."))
    assert result["status"] == "AWAITING_INDEPENDENT_REVIEWS"
    assert not asyncio.run(call("list_improvement_briefs"))["cases"]
    store.review("supervisor", cfg, time.time())
    store.review("supervisor", cfg, time.time())
    seen = asyncio.run(call("get_improvement_brief", evidence_id=key))["disposition"]
    assert seen["reviews"] == {"supervisor": "AGREE"}
    assert seen["status"] == "AWAITING_INDEPENDENT_REVIEWS"
    store.review("maintainer", cfg, time.time())
    seen = asyncio.run(call("get_improvement_brief", evidence_id=key))["disposition"]
    assert seen["reviews"] == {"supervisor": "AGREE", "maintainer": "AGREE"}
    assert seen["status"] == "APPROVED_FOR_QUALIFICATION"
    resumed = improvement.Store(store.path)
    assert resumed.status()["recent_proposals"][0]["id"] == result["proposal"]
    with resumed.connect(write=True) as db, pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE reviews SET decision='AGREE'")


def test_local_reviewers_cannot_approve_an_omniverse_case(tmp_path):
    store, cfg, _ = setup(tmp_path)
    key = evidence(store, line="omniverse2")
    answer = improvement.ModelProposal(question="Why is the diagnostic handoff stalled?",
                                       hypothesis="Repeated observations point to missing intake evidence.")
    store.propose(key, "gpt-subagent", "skill", answer)
    for role in improvement.REVIEWERS:
        store.review(role, cfg, time.time())
    proposal = store.status()["recent_proposals"][0]
    assert proposal["reviews"] == {} and proposal["approval"] is None


def test_stale_feed_never_counts_toward_progress_signal(tmp_path):
    store, _, _ = setup(tmp_path)
    now = time.time()
    feed = {"schema": "forge-c/factory-floor/1", "updated_at": utc_now(),
            "monitor": {"connection": {"source_state": "STALE"}}}
    with pytest.raises(improvement.ObservationUnavailable, match="FLOOR_FEED_STALE"):
        improvement.project_feed(feed, "twin", now)
    key = evidence(store)
    assert store.brief(key)["samples"] == 3
    store.watch("twin", None, now, 30)
    facts = {**store.brief(key)["facts"], "latest_role": "maintainer"}
    assert store.watch("twin", facts, now + 60, 30) is None


def test_review_defers_if_live_run_changed(tmp_path):
    store, cfg, _ = setup(tmp_path)
    key = evidence(store)
    answer = improvement.ModelProposal(question="What delays the maintainer after dispatch?",
                                       hypothesis="The current intake may not include reproducible evidence.")
    store.propose(key, "gpt-subagent", "skill", answer)
    file = Path(cfg["reviewers"]["maintainer"]["heartbeat"])
    current = json.loads(file.read_bytes())
    file.write_text(json.dumps({**current, "fabro_run_id": "RUN-002"}))
    for role in improvement.REVIEWERS:
        store.review(role, cfg, time.time())
    saved = store.status()["recent_proposals"][0]
    assert saved["reviews"] == {"supervisor": "AGREE"} and saved["approval"] is None
