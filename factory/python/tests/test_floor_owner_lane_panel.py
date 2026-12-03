"""Owner lane & self-healing floor panel (owner 2026-11-07): read-only, never opens authority records."""
import json
import sqlite3
import time

from forge_factory.lrtx import owner_lane_panel as P


def test_floor_projects_standing_receipt_and_rejects_mismatched_history(tmp_path):
    from forge_factory.afo.durable import digest
    from forge_factory.afo.mission_ledger import MissionLedger
    from forge_factory.afo.queue import Store

    db = Store(tmp_path / "line.sqlite3")
    mission_id = "line-local-test"
    deadline = 1000
    base = MissionLedger(db).register(
        mission_id, "test", dict(deadline=deadline, max_attempts=1, max_jobs=1, max_requests=1,
                                 max_tokens=1, max_tools=1, max_corrections=1),
        "FIXTURE", authorize=lambda *_: True,
    )
    assert P.owner_lane(store=db.path)["mission"]["deadline"] == deadline
    receipt = dict(schema="forge-c/owner-standing-authority/1", mission_id=mission_id,
                   previous_deadline=deadline, initial_record_sha256=digest(base),
                   authorization_lifetime="UNTIL_OWNER_STOP", owner_record_ref={"path": "private-path"})
    with db.tx() as c:
        c.execute("INSERT INTO afo_independent_decisions VALUES (?,?,?,?)",
                  ("owner-standing-" + digest(mission_id), "OWNER_STANDING_OPERATING_AUTHORITY",
                   json.dumps(receipt), digest(receipt)))
    mission = P.owner_lane(store=db.path)["mission"]
    assert mission["deadline"] is None and mission["authorization_lifetime"] == "UNTIL_OWNER_STOP"
    assert mission["limits"]["attempts"] == 1 and "private-path" not in json.dumps(mission)
    with db.tx() as c:
        c.execute("UPDATE afo_independent_decisions SET sha256=?", ("0" * 64,))
    mission = P.owner_lane(store=db.path)["mission"]
    assert mission["deadline"] is None and mission["authorization_lifetime"] == "UNKNOWN"


def test_without_a_queue_or_lane_the_panel_says_why(tmp_path, monkeypatch):
    monkeypatch.delenv("FORGE_FLOOR_OPERATIONS_INTENT", raising=False)
    monkeypatch.delenv("FORGE_OPERATIONS_INTENT", raising=False)
    out = P.owner_lane(store=tmp_path / "missing.sqlite3")
    assert out == {"available": False, "reason": "NO_LINE_QUEUE",
                   "guardian": {"available": False, "reason": "NO_OWNER_LANE_ON_THIS_LINE"}}


def test_guardian_reads_only_public_heartbeat_fields(tmp_path, monkeypatch):
    lane = tmp_path / "owner-supervised-development"
    lane.mkdir()
    (lane / ("a" * 64 + ".json")).write_text('{"secret_ticket": "must not be read"}')
    now = time.time()
    (lane / ("a" * 64 + ".heartbeat.json")).write_text(json.dumps(
        {"mode": "OWNER_SUPERVISED_DEVELOPMENT", "pid": 1, "cycle": 7, "at": now - 10, "nonce": "x"}))
    monkeypatch.setenv("FORGE_FLOOR_OPERATIONS_INTENT", str(tmp_path / "operations-intent.json"))
    g = P._guardian(now)
    assert g["available"] and g["cycle"] == 7 and g["age_s"] == 10 and g["pid_alive"] is True and g["fresh"]
    assert "nonce" not in g and "secret_ticket" not in json.dumps(g)


def test_cre_lists_recent_capas_and_decisions(tmp_path):
    db = tmp_path / "incidents.sqlite3"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE cre_capa (capa_id, record, state, root_cause_status, updated_at)")
    c.execute("CREATE TABLE cre_promotion_decisions (decision_id, candidate, baseline, decision, record, at)")
    c.execute("INSERT INTO cre_capa VALUES ('CAPA-1', '{}', 'EFFECTIVENESS_OBSERVING', 'VERIFIED', '2026-11-07T10:00:00Z')")
    c.execute("INSERT INTO cre_promotion_decisions VALUES ('pd-1', 'a' * 40, 'b' * 40, 'ELIGIBLE_FOR_OFFLINE_REVIEW', '{}', "
              "'2026-11-07T10:01:00Z')".replace("'a' * 40", "'" + "a" * 40 + "'").replace("'b' * 40", "'" + "b" * 40 + "'"))
    c.commit()
    c.close()
    out = P.cre(str(db))
    assert out["available"] and out["capas"][0]["capa"] == "CAPA-1" and out["decisions"][0]["candidate"] == "a" * 12
    assert P.cre(None)["reason"] in ("NO_CRE_STORE_ON_THIS_FLOOR",) or P.cre(None)["available"]


def test_deployer_story_events_are_whitelisted_and_plain(tmp_path):
    """Owner 2026-11-08: the floor tells what the self-healing deployer did; only whitelisted events and public facts."""
    log = tmp_path / "log.jsonl"
    rows = [
        {"at": "2026-11-08T06:24:51Z", "event": "gate", "candidate": "383d5462" + "0" * 32, "baseline": "b" * 40, "rc": 0,
         "out": "ELIGIBLE_FOR_OFFLINE_REVIEW pd-74cc4d924cdca0975d54 /secret/path ticket=SECRET"},
        {"at": "2026-11-08T06:35:07Z", "event": "prepared", "candidate": "383d5462" + "0" * 32, "package": "/secret/pkg"},
        {"at": "2026-11-08T06:35:08Z", "event": "hold", "out": "{\"status\": \"ADMISSION_HELD\", \"secret\": \"SECRET\"}"},
        {"at": "2026-11-08T07:00:00Z", "event": "cgroup_census", "census": "SECRET", "processes": ["SECRET"]},
        {"at": "2026-11-08T07:10:00Z", "event": "crash_recovery_failed", "error": "REFUSED:FABRO_NOT_HEALTHY at /secret SECRET"},
        {"at": "2026-11-08T11:08:34Z", "event": "deployed", "candidate": "383d5462" + "0" * 32, "decision": "pd-1", "ref": "SECRET",
         "inv": "SECRET", "pid": "1"},
    ]
    log.write_text("not json\n" + "\n".join(json.dumps(r) for r in rows) + "\n")
    out = P.deployer(str(log))
    assert out["available"] and [e["event"] for e in out["events"]] == ["gate", "prepared", "hold", "crash_recovery_failed", "deployed"]
    assert "SECRET" not in json.dumps(out) and "/secret" not in json.dumps(out)
    gate, _, hold, crash, done = out["events"]
    assert gate["result"] == "ELIGIBLE_FOR_OFFLINE_REVIEW" and gate["commit"] == "383d5462"
    assert hold["commit"] == "383d5462"  # carried from the prepared candidate
    assert crash["code"] == "FABRO_NOT_HEALTHY" and done["commit"] == "383d5462"
    assert P.deployer(None)["reason"] in ("NO_DEPLOYER_ON_THIS_FLOOR",) or P.deployer(None)["available"]
    assert P.deployer(str(tmp_path / "missing.jsonl"))["reason"] == "DEPLOYER_LOG_UNREADABLE"
    # a tail read drops the partial first line instead of misreading it
    assert P.deployer(str(log), tail_bytes=len(json.dumps(rows[-1])) + 5)["events"][-1]["event"] == "deployed"
