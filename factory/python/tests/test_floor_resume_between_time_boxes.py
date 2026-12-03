"""Owner 2026-11-02 ("the current local run show author cell in running tool checks, but the tool station is saying no
SWE.4 tool run yet"): a phase's task list is known only from its packets, so "every known task valid" does not mean the
author runs its tool checks. When the visit's last record says where the next node execution resumes, that task is
the current one and no tool check is claimed."""
import json
import time

from forge_factory.lrtx import progress_api as P


def _ws(tmp_path, resume_issue, ut8_status=None):
    ws = tmp_path / "WO-T/workspace"
    d = ws / ".forge-run/lrtx/SWE.4"
    (d / "packets").mkdir(parents=True)
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"work_order": "WO-T"}))
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
    (d / "visit-state.json").write_text(json.dumps({"calls": 9, "continuations": 3, "open": True,
                                                   "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 600))}))
    for n in range(1, 8):
        (d / f"packets/test__UT-00{n}.json").write_text(json.dumps({"task": f"test:UT-00{n}", "status": "VALID", "at": now}))
    if ut8_status:
        (d / "packets/test__UT-008.json").write_text(json.dumps({"task": "test:UT-008", "status": ut8_status, "at": now}))
    (d / "visits.jsonl").write_text(json.dumps({"at": now, "status": "CONTINUE", "issues": [resume_issue]}) + "\n")
    return ws


def test_between_time_boxes_the_resume_task_is_current_not_tool_checks(tmp_path):
    a = P.progress(_ws(tmp_path, "time box used; the next node execution resumes at test:UT-008"))["active"]
    assert a["current"] == "UT-008" and a["checking"] is False and a["total"] is None
    assert "running the tool checks" not in a["text"] and "now UT-008" in a["text"]


def test_a_resume_task_with_a_packet_counts_in_the_total(tmp_path):
    a = P.progress(_ws(tmp_path, "time box used; the next node execution resumes at test:UT-008", "INVALID"))["active"]
    assert a["current"] == "UT-008" and a["total"] == 8 and a["checking"] is False


def test_all_tasks_valid_without_a_resume_point_is_still_the_check_step(tmp_path):
    a = P.progress(_ws(tmp_path, "nothing to resume"))["active"]
    assert a["checking"] is True and "running the tool checks" in a["text"]


def test_a_valid_checkpoint_older_than_the_resume_point_is_still_pending(tmp_path):
    ws = _ws(tmp_path, "time box used; the next node execution resumes at test:UT-008", "VALID")
    d = ws / ".forge-run/lrtx/SWE.4"
    checkpoint = d / "packets/test__UT-008.json"
    p = json.loads(checkpoint.read_text())
    recorded = p["at"]
    p["at"] = "2000-01-01T00:00:00Z"
    checkpoint.write_text(json.dumps(p))
    a = P.progress(ws)["active"]
    assert (a["current"], a["done"], a["total"], a["checking"]) == ("UT-008", 7, 8, False)
    checkpoint.write_text(json.dumps({**p, "at": recorded}))
    assert P.progress(ws)["active"]["checking"] is True


def test_swe1_counts_only_current_answers_for_tasks_routed_back_to_author(tmp_path):
    ws = _ws(tmp_path, "time box used; the next node execution resumes at test:UT-007")
    source = ws / ".forge-run/lrtx/SWE.4"
    d = source.with_name("SWE.1")
    source.rename(d)
    route = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "tasks": ["test:UT-006", "test:UT-007"]}
    (d / "rework-routing.json").write_text(json.dumps(route))
    visit = json.loads((d / "visit-state.json").read_text())["started_at"]
    for suffix, done, current in [("006", 5, "UT-007"), ("007", 6, "UT-007")]:
        a = P.progress(ws)
        assert (a["active"]["done"], a["active"]["current"], a["active"]["checking"]) == (done, current, False)
        assert "requirement_set" not in a
        checkpoint = d / f"packets/test__UT-{suffix}.json"
        rec = json.loads(checkpoint.read_text())
        checkpoint.write_text(json.dumps({**rec, "at": route["at"], "rework": {"visit": visit}}))
    a = P.progress(ws)
    assert a["active"]["checking"] is True and a["active"]["done"] == 7
    assert a["requirement_set"]["assembling"] is True
