"""Owner 2026-11-11 ("most of the problems in the what happened section of the dashboard are unexpected or
unexplained"): each supervisor issue gets its recorded cause and outcome (lrtx/floor_why.py)."""
from __future__ import annotations

import json
import sqlite3
import subprocess

from forge_factory.lrtx import floor_why as F

WO = "WO-F014-SWE2-TIMH-20261109-L47"


def _state(tmp_path, gate_lines):
    st = tmp_path / "state"
    g = st / "workorders" / WO / "workspace/.forge-run/gates"
    g.mkdir(parents=True)
    (g / "gate-log.jsonl").write_text("".join(json.dumps(x) + "\n" for x in gate_lines))
    q = st / "supervisor/line-queue.sqlite3"
    q.parent.mkdir(parents=True)
    c = sqlite3.connect(q)
    c.execute("CREATE TABLE afo_work_orders (request_id TEXT, state TEXT, terminal_reason TEXT, created_epoch REAL, "
              "envelope TEXT)")
    c.execute("CREATE TABLE afo_product_jobs (job_id TEXT, record TEXT)")
    c.execute("CREATE TABLE afo_execution_evidence (job_id TEXT, kind TEXT, record TEXT, sha256 TEXT)")
    c.commit()
    return st, q, c


GATE = [
    {"phase": "SWE.2", "step": "author", "result": "REJECTED",
     "issues": ["CONTRACT_NOT_JSON:workproducts/SWE.2/api_calls.json:Expecting ',' delimiter"]},
    {"phase": "SWE.2", "step": "route", "gate": {"decision": "BLOCKED",
                                                  "reason": "STUCK: identical deterministic rejection twice (x)"}},
]


def test_gate_stop_is_worded_from_the_gate_log_and_refusals(tmp_path):
    st, q, c = _state(tmp_path, GATE)
    c.execute("INSERT INTO afo_product_jobs VALUES ('j1', ?)", (json.dumps({"job_id": "j1", "binding": f"/x/{WO}/ws"}),))
    c.execute("INSERT INTO afo_execution_evidence VALUES ('j1', 'REQUEST_REFUSAL:a', '{\"code\":\"CAPABILITY_LIMIT\"}', '')")
    c.commit()
    why = F.gate_why(st, WO, "SWE.2", c)
    assert why == ("the AI's conversation grew past the model's context limit (1 request refused), and the interface "
                   "contract file it wrote was not valid JSON; the same rejection came back twice, so the line stopped "
                   "retrying")


def test_unclassified_issue_gets_why_and_running_retry(tmp_path):
    st, q, c = _state(tmp_path, GATE)
    c.executemany("INSERT INTO afo_work_orders VALUES (?,?,?,?,?)", [
        (WO, "BLOCKED", "UNKNOWN_NOT_RECOVERABLE_BY_AFO", 100.0, "{}"),
        (WO + "B", "RUNNING", None, 200.0, "{}"),
        ("WO-F014-SWE2-TIML-20261107-L43", "BLOCKED", "PHASE_VERDICT:PASS:SWE.2", 300.0, "{}")])
    c.commit()
    issue = {"issue_id": "SUP-0000000001", "status": "OPEN", "error_code": "UNCLASSIFIED", "wo": WO, "phase": "SWE.2",
             "evidence": [{"kind": "gate_log", "ref": f"workorders/{WO}/workspace/.forge-run/gates/gate-log.jsonl#2"}]}
    log = [{"issue_id": "SUP-0000000001", "event": "OPENED"}, {"issue_id": "SUP-other", "event": "OPENED"}]
    F._CACHE.update(key=None)
    F.annotate([issue], [issue], log, st, q, None)
    assert issue["why"].startswith("the interface contract file it wrote was not valid JSON")
    assert issue["after"] == "try L47B is working on the architecture step now"
    assert log[0]["why"] == issue["why"] and "why" not in log[1]


def test_passed_retry_names_the_fixes_between_the_two_revisions(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    env = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]

    def commit(msg):
        subprocess.run(["git", *env, "-C", str(repo), "commit", "-q", "--allow-empty", "-m", msg], check=True)
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    a = commit("base")
    commit("fix(workflow): the HAL SWE.2 author reads the provided LL by an index (CAPA-243)")
    commit("window: restart the live tree after qualification window w1")
    b = commit("docs: unrelated")
    orders = [(WO, "BLOCKED", "UNKNOWN", 100.0, a), (WO + "C", "BLOCKED", "PHASE_VERDICT:PASS:SWE.2", 200.0, b)]
    out = F.after(WO, "SWE.2", orders, str(repo), None)
    assert out == ("try L47C passed the architecture step after the factory fix “the HAL SWE.2 author reads the "
                   "provided LL by an index” (CAPA-243) went in")


def test_replaced_try_and_codes_without_records(tmp_path):
    st, q, c = _state(tmp_path, [])
    abandoned = {"issue_id": "SUP-1", "error_code": "ABANDONED_NO_LIVE_RUN", "wo": WO, "phase": "SWE.2",
                 "evidence": [{"kind": "superseded_by", "ref": f"workorders/{WO}D"}]}
    x = F.explain(abandoned, st, c, [], None)
    assert x == {"why": "this try sat for 6 hours without a running job, so it was set aside",
                 "after": "the line replaced it with try L47D"}
    assert F.explain({"issue_id": "SUP-2", "error_code": "RUN_NOT_COMPLETED", "wo": WO}, st, c, [], None) == {}
    insp = F.explain({"issue_id": "SUP-3", "error_code": "INSPECTION_FAIL:SWE1-04", "wo": WO}, st, c, [], None)
    assert insp["why"] == "the reviewer kept failing checklist item SWE1-04"


def test_terminal_reason_of_the_order_words_an_issue_the_gate_log_cannot(tmp_path):
    """Owner 2026-11-11: RUN_NOT_COMPLETED / FABRO_RUN_CANCELLED issues had no cause; the line queue has one."""
    st = tmp_path
    orders = [("WO-F014-SWE2-TIMH-20261109-L47B", "BLOCKED", "CONTINUED_AS:WO-F014-SWE1-TIMH-20261109-L47B", 1.0, ""),
              ("WO-F014-SWE1-SPIL-20261107-L41C", "BLOCKED", "LINE_RECOVERY_OWNER_CHANGE_REQUIRED", 2.0, ""),
              ("WO-F014-SWE1-GPIOL-20261107-L40E", "BLOCKED", "PHASE_VERDICT:NO:SWE.1:INFRA:RUN_NOT_COMPLETED", 3.0, ""),
              ("WO-F014-SWE1-WWDGL-20261109-L44E", "BLOCKED", "FABRO_RUN_CANCELLED_BY_OWNER", 4.0, ""),
              ("WO-X-SWE1-A-1-L1", "BLOCKED", "SOMETHING_NEW", 5.0, "")]
    why = {o[0]: F.explain({"issue_id": o[0], "error_code": "RUN_NOT_COMPLETED", "wo": o[0]}, st, None, orders, None)
           .get("why") for o in orders}
    assert "sent the work back to the requirements step (try L47B)" in why["WO-F014-SWE2-TIMH-20261109-L47B"]
    assert "factory's own code" in why["WO-F014-SWE1-SPIL-20261107-L41C"]
    assert "infrastructure problem (run not completed)" in why["WO-F014-SWE1-GPIOL-20261107-L40E"]
    assert "cancelled by hand" in why["WO-F014-SWE1-WWDGL-20261109-L44E"]
    assert why["WO-X-SWE1-A-1-L1"] is None  # an unknown reason is left out, never guessed
