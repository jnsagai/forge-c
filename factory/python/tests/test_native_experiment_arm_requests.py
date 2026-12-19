"""C2a.6: read-only arm request accounting aggregation, with ephemeral fixture keys only."""
import hashlib
import json
import os
import sqlite3
import sys
import time
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest
import yaml

from forge_factory.afo import native_experiment_accounting as accounting
from forge_factory.afo import native_experiment_authority
from forge_factory.afo import native_experiment_manifest as native
from forge_factory.afo import native_experiment_visit as visit, native_request_provenance as provenance
from forge_factory.afo.durable import Refused, canonical, digest, validate
from forge_factory.afo.product_job import _job_id
from forge_factory.afo.queue import QueueError, ReadSnapshot, Store
from forge_factory.common import utc_now
from test_native_experiment_job_authority import _AUDIT, _rewrite, _stamp, _update, add_sends, fx, seal, sign  # noqa: F401
from test_native_experiment_accounting import (NONCE, RUN, _clear_proof, _event, _note, _observe,  # noqa: F401
                                               _registered, _request, _scope, _set_attempt, _set_command,
                                               _set_execution)
from test_native_experiment_manifest import private_dir

RESULT_KEYS = {"schema", "manifest_sha256", "case_id", "repeat", "arm", "work_order", "order_id", "mission_id",
               "order_state", "attempts", "binding_owner", "arm_reasons", "note_entries", "note_bytes", "jobs",
               "requests", "requests_sha256", "totals", "revoked", "publication", "reasons", "outcome"}
COMBINE_KEYS = {"jobs", "requests", "requests_sha256", "totals", "revoked", "publication", "reasons", "outcome"}
OTHER_JOB = "afo-product-" + "0" * 24
UNREGISTERED = "structured-request-" + "f" * 32


# Fixture helpers -----------------------------------------------------------------------------------------------

def settle(f, *, order="READY_FOR_OFFLINE_REVIEW", attempt="SUCCEEDED"):
    _update(f, "UPDATE afo_work_orders SET state=? WHERE order_id=?", order, f.job["order_id"])
    f.attempt_record = {**f.attempt_record, "state": attempt}
    _set_attempt(f, f.attempt_record)


def arm(f, *, work_order=None, manifest_ref=None, database_id=None, max_rows=200000):
    identity = accounting.database_identity(f.root)
    with ReadSnapshot(f.store.path, max_rows=max_rows, max_bytes=256 * 1024 * 1024) as reader:
        return accounting.observe_arm_requests(reader, f.root, manifest_ref or f.job["native_experiment_ref"],
                                               work_order or f.arm["work_order"],
                                               database_id=database_id or identity)


def refused(code, call):
    with pytest.raises(Refused) as exc:
        call()
    assert (exc.value.code, exc.value.detail) == (code, "")


def job_event(f, jid, kind, value):
    with f.store.tx() as c:
        c.execute("INSERT OR REPLACE INTO afo_execution_evidence VALUES (?,?,?,?)",
                  (jid, kind, canonical(value).decode(), digest(value)))


def not_started(f, record, *, quiescence=True, failure_type="WORKORDER_LAUNCH_FAILED"):
    proof = {"kind": "LOCAL_LAUNCH_NOT_STARTED", "job_id": record["job_id"], "launch_nonce": record["launch_nonce"],
             "lease_epoch": record["lease_epoch"], "failure_type": failure_type,
             "evidence_ref": "local-launch-not-started:" + digest([record["job_id"], record["launch_nonce"],
                                                                   record["lease_epoch"], failure_type])}
    for kind in ("LAUNCH_NOT_STARTED", "NATIVE_TERMINAL") + (("QUIESCENCE",) if quiescence else ()):
        job_event(f, record["job_id"], kind, proof)
    return proof


def add_attempt(f, *, seq=2, shape="not_started", quiescence=True, attempt_state=None, lease="RELEASED", submit=False,
                job=True):
    if attempt_state is None:
        attempt_state = "DISPATCH_PENDING" if shape == "not_dispatched" else "FAILED"
    attempt = f.job["order_id"] + f"-a{seq}"
    jid = _job_id(attempt)
    nonce = "d" * 32
    mission_id = f.job["mission_id"]
    record = {**f.job, "job_id": jid, "nonce": nonce, "attempt_id": attempt}
    record.pop("native_fabro_instance_ref", None)
    attempt_record = {**f.attempt_record, "attempt_id": attempt, "attempt_seq": seq, "state": attempt_state,
                      "factory_revision": "pending", "fabro_run_id": None, "evidence_refs": ["nonce:" + nonce]}
    key = "launch:" + attempt
    payload = {**f.payload, "attempt_id": attempt, "line_worker": {**f.payload["line_worker"], "attempt_id": attempt}}
    if shape == "recovery":
        attempt_record.update(recovery_plan_id="plan-fixture", checkpoint_refs=["resume_from:" + f.case["upstream_order"]])
        payload.update(resume_from=f.case["upstream_order"], recovery_plan_id="plan-fixture")
    with f.store.tx() as c:
        c.execute("INSERT INTO afo_attempts(attempt_id,order_id,seq,state,record,created_utc) VALUES (?,?,?,?,?,?)",
                  (attempt, f.job["order_id"], seq, attempt_state, json.dumps(attempt_record),
                   attempt_record["created_utc"]))
    if not job:
        return SimpleNamespace(job_id=None, attempt_id=attempt, job=None, execution=None, proof=None)
    execution = {**f.execution, "job_id": jid, "launch_nonce": nonce,
                 "execution_id": "execution-" + digest([mission_id, jid, nonce])[:24],
                 "admission_state": "RESERVED" if shape == "not_dispatched" else "DISPATCH_INTENT_RECORDED",
                 "identity_state": "NONE", "native_run_ids": [], "execution_liveness": "NOT_STARTED",
                 "resource_lease": lease, "quiescence_evidence_ref": None}
    validate("execution-lifecycle", execution)
    with f.store.tx() as c:
        command = dict(c.execute("SELECT * FROM afo_commands_outbox WHERE command_id=?", (f.command,)).fetchone())
        command.update(command_id=Store._command_id("FABRO_LAUNCH", key), idempotency_key=key, attempt_id=attempt,
                       ack_ref=None, state="UNKNOWN" if shape == "not_dispatched" else "QUARANTINED",
                       payload=canonical(payload).decode())
        c.execute(f"INSERT INTO afo_commands_outbox({','.join(command)}) VALUES ({','.join('?' * len(command))})",
                  tuple(command.values()))
        wrapper = json.loads(c.execute("SELECT record FROM afo_mission_executions WHERE identity=?",
                                       (f.job["job_id"],)).fetchone()["record"])
        c.execute("INSERT INTO afo_mission_executions VALUES (?,?,?,?)",
                  (jid, mission_id, "PRODUCT", canonical({**wrapper, "identity": jid}).decode()))
        c.execute("INSERT INTO afo_product_jobs VALUES (?,?)", (jid, canonical(record).decode()))
        c.execute("INSERT INTO afo_execution_liveness VALUES (?,?,?,?)",
                  (execution["execution_id"], jid, mission_id, canonical(execution).decode()))
    proof = None
    if shape in ("not_started", "recovery"):
        proof = not_started(f, execution, quiescence=quiescence)
        job_event(f, jid, "PRODUCT_NATIVE_ADMISSION_REFUSAL",
                  {"job_id": jid, "nonce": nonce, "failure_type": "PRIVATE_PRODUCT_BINDING_CUSTODY_CHANGED"})
    elif shape == "not_dispatched":
        proof = {"kind": "NOT_DISPATCHED", "evidence_ref": "execution-intent:" + execution["execution_id"]}
        for kind in ("NATIVE_TERMINAL", "QUIESCENCE"):
            job_event(f, jid, kind, proof)
    if submit:
        job_event(f, jid, "PRODUCT_NATIVE_SUBMIT_INTENT", {"job_id": jid, "nonce": nonce})
    return SimpleNamespace(job_id=jid, attempt_id=attempt, job=record, execution=execution, proof=proof,
                           attempt_record=attempt_record, command=command["command_id"])


def owner_not_started(f):
    _clear_proof(f)
    f.attempt_record = {**f.attempt_record, "state": "FAILED", "factory_revision": "pending", "fabro_run_id": None}
    _set_attempt(f, f.attempt_record)
    _set_command(f, state="QUARANTINED", ack=None)
    record = {**f.execution, "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "NONE",
              "native_run_ids": [], "execution_liveness": "NOT_STARTED", "quiescence_evidence_ref": None}
    validate("execution-lifecycle", record)
    _set_execution(f, record)
    return not_started(f, record)


def spies(monkeypatch):
    calls = SimpleNamespace(requests=[], notes=[], not_started=[], authority=[])

    def wrap(module, name, bucket, key):
        original = getattr(module, name)

        def spy(*args, **kwargs):
            bucket.append(key(args, kwargs))
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, spy)

    wrap(accounting, "observe_job_requests", calls.requests, lambda a, k: a[2])
    wrap(accounting, "observe_job_notes", calls.notes, lambda a, k: a[2]["job_id"])
    wrap(accounting, "_not_started_job", calls.not_started, lambda a, k: a[4])
    wrap(native_experiment_authority, "observe_job_authority", calls.authority, lambda a, k: a[2])
    return calls


def baseline(f, *, inspector_kind="measured", inspector_note=True):
    seal(f)
    if inspector_kind == "measured":
        a, b = add_sends(f)
    else:
        a = _request(f, 1, sent_at=_stamp(f.t0 + timedelta(seconds=60)))[0]
        b = _request(f, 2, role="inspector", kind=inspector_kind, sent_at=_stamp(f.t0 + timedelta(seconds=300)))[0]
    paths = {a: _note(f, a, task="author-task")}
    if inspector_note:
        paths[b] = _note(f, b, task="inspector-task")
    settle(f)
    f.sends, f.note_paths = (a, b), paths
    return a, b


def eligible_baseline(f, **kw):
    """Build the baseline arm and show it is ELIGIBLE with no reasons before the test changes it."""
    a, b = baseline(f, **kw)
    result = arm(f)
    assert (result["outcome"], result["reasons"]) == ("ELIGIBLE", [])
    return a, b


def expected_requests(f):
    rows = []
    for row in _observe(f)["requests"]:
        path = f.note_paths[row["request_id"]]
        rows.append({**row, "job_id": f.job["job_id"], "attempt_id": f.job["attempt_id"], "note_outcome": "NOTED",
                     "note_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "note_result": "VALID",
                     "note_refusal_code": None, "note_transport_failure": None})
    return rows


def assert_reasons(result, reasons, outcome, jobs=None):
    assert (result["reasons"], result["outcome"]) == (reasons, outcome)
    if jobs is not None:
        assert [job["reasons"] for job in result["jobs"]] == jobs


def ledger_row(f, index, job_id, *, mission_id=None):
    request = "structured-request-" + format(index, "032x")
    ledger = {"request_id": request, "accounting": "settled-usage/1", "mission_id": mission_id or f.job["mission_id"],
              "job_id": job_id, "body_sha256": digest({"sanitized": request}), "input_tokens_reserved": 153,
              "output_cap": 128, "reserved_tokens": 281, "reported_tokens": None, "charge": 281, "state": "RESERVED",
              "created_at": utc_now(), "quiescence_ref": None, "provider_instance": f.provider,
              "provider_instance_sha256": f.provider_sha}
    with f.store.tx() as c:
        c.execute("INSERT INTO afo_request_ledger VALUES (?,?,?,?,?)",
                  (request, ledger["mission_id"], job_id, ledger["state"], canonical(ledger).decode()))
    return request


def evidence_dir(f, jid):
    return private_dir(f.root, "state/afo/qualification-manifests/" + f.job["native_experiment_ref"]["sha256"]
                       + "-evidence/" + jid)


TOTAL_KEYS = ("requests", "not_sent", "sent_measured", "sent_unknown", "effect_unproven", "input_tokens", "output_tokens",
              "reported_tokens", "cached_tokens", "cached_unreported", "unknown_usage", "unknown_charged_tokens",
              "unknown_unbounded", "reserved_tokens", "charged_tokens", "refusals", "refusal_codes",
              "pre_registration_refusals", "notes_absent", "note_refusals", "note_transport_failures")


def role_totals(**values):
    """A complete expected role total: every key not given is zero (or no refusal codes)."""
    assert set(values) <= set(TOTAL_KEYS)
    return {key: values.get(key, {} if key == "refusal_codes" else 0) for key in TOTAL_KEYS}


def all_totals(author, inspector):
    """The expected "all" totals, summed here independently of the implementation."""
    codes = dict(author["refusal_codes"])
    for code, number in inspector["refusal_codes"].items():
        codes[code] = codes.get(code, 0) + number
    return {key: dict(sorted(codes.items())) if key == "refusal_codes" else author[key] + inspector[key]
            for key in TOTAL_KEYS}


def authority_sha(f):
    raw = (native_experiment_authority.authority_directory(f.root, f.job) / "authority.json").read_bytes()
    return hashlib.sha256(raw).hexdigest()


# Tests -----------------------------------------------------------------------------------------------------------

def test_01_baseline_aggregation_is_exact(fx):
    f = fx
    baseline(f)
    result = arm(f)
    assert set(result) == RESULT_KEYS
    assert (result["outcome"], result["reasons"], result["arm_reasons"]) == ("ELIGIBLE", [], [])
    assert result["requests"] == expected_requests(f)
    assert result["requests_sha256"] == digest(result["requests"])
    for role in ("author", "inspector"):
        totals = result["totals"][role]
        assert (totals["input_tokens"], totals["output_tokens"], totals["cached_tokens"], totals["reported_tokens"],
                totals["charged_tokens"], totals["requests"], totals["sent_measured"]) == (12, 4, 3, 16, 16, 1, 1)
    assert result["totals"]["all"]["reported_tokens"] == 32 and result["totals"]["all"]["input_tokens"] == 24
    projection = _observe(f)
    job = result["jobs"][0]
    assert (job["authority"], job["binding_owner"], job["job_class"], job["closure"]) == (
        "VERIFIED", True, "OBSERVED", "CLOSED")
    assert (job["mission_reserved_tokens"], job["mission_charged_tokens"]) == (
        projection["mission_reserved_tokens"], projection["mission_charged_tokens"])
    assert job["projection_sha256"] == digest(projection)
    assert result["binding_owner"] == f.job["job_id"] and result["publication"] == "CURRENT"
    assert (result["schema"], result["manifest_sha256"], result["case_id"], result["repeat"], result["arm"],
            result["work_order"], result["order_state"]) == (
        accounting.ARM_SCHEMA, f.job["native_experiment_ref"]["sha256"], f.case["case_id"], f.case["repeat"],
        "baseline", f.arm["work_order"], "READY_FOR_OFFLINE_REVIEW")
    assert result["attempts"] == [{"attempt_id": f.job["attempt_id"], "seq": 1, "state": "SUCCEEDED",
                                   "recovery_plan_id": None, "job_id": f.job["job_id"], "job_class": "OBSERVED"}]
    # Every remaining output field, from values computed outside the aggregator.
    measured = role_totals(requests=1, sent_measured=1, input_tokens=12, output_tokens=4, reported_tokens=16,
                           cached_tokens=3, reserved_tokens=281, charged_tokens=16)
    assert result["totals"] == {"author": measured, "inspector": measured, "all": all_totals(measured, measured)}
    notes = accounting.observe_job_notes(f.root, f.arm["work_order"], projection)
    assert set(job) == {"job_id", "attempt_id", "job_class", "binding_owner", "closure", "accounting_complete",
                        "projection_sha256", "notes_sha256", "authority", "authority_sha256", "publication", "revoked",
                        "launch_failure_type", "execution_sha256", "not_started_proof_sha256",
                        "mission_reserved_tokens", "mission_charged_tokens", "reasons"}
    assert (job["accounting_complete"], job["execution_sha256"], job["notes_sha256"], job["authority_sha256"]) == (
        True, projection["execution_sha256"], digest(notes), authority_sha(f))
    assert (job["publication"], job["revoked"], job["launch_failure_type"], job["not_started_proof_sha256"],
            job["reasons"]) == ("CURRENT", [], None, None, [])
    assert (result["note_entries"], result["note_bytes"], result["revoked"]) == (notes["entries"], notes["note_bytes"], [])


def test_02_unknown_usage_keeps_the_charged_upper_bound(fx):
    f = fx
    baseline(f, inspector_kind="unknown")
    result = arm(f)
    inspector = result["totals"]["inspector"]
    assert (inspector["sent_unknown"], inspector["unknown_usage"], inspector["unknown_charged_tokens"],
            inspector["reported_tokens"]) == (1, 1, 281, 0)
    assert_reasons(result, ["PROVIDER_USAGE_UNKNOWN"], "INCOMPLETE", [["PROVIDER_USAGE_UNKNOWN"]])


def test_03_reserved_but_never_sent(fx):
    f = fx
    baseline(f)
    request = _request(f, 3, kind="reserved")[0]
    _note(f, request, task="reserved-task", result="REVISE", drop=("receipt_sha256",), refusal_code="REQUEST_START_FENCED")
    result = arm(f)
    row = next(row for row in result["requests"] if row["request_id"] == request)
    assert (row["effect"], row["input_tokens"], row["output_tokens"], row["reported_tokens"], row["charged_tokens"]) == (
        "NOT_SENT", 0, 0, 0, 281)
    assert_reasons(result, [], "ELIGIBLE")
    assert result["totals"]["author"]["charged_tokens"] == 16 + 281


def test_04_second_attempt_refused_before_native_submission(fx, monkeypatch):
    f = fx
    baseline(f)
    second = add_attempt(f)
    expected = expected_requests(f)
    calls = spies(monkeypatch)
    result = arm(f)
    assert_reasons(result, [], "ELIGIBLE", [[], []])
    assert [attempt["attempt_id"] for attempt in result["attempts"]] == [f.job["attempt_id"], second.attempt_id]
    job = result["jobs"][1]
    assert (job["job_id"], job["job_class"], job["launch_failure_type"], job["binding_owner"],
            job["mission_reserved_tokens"]) == (second.job_id, "NOT_STARTED", "WORKORDER_LAUNCH_FAILED", False,
                                                f.job["reserved_tokens"])
    assert job["not_started_proof_sha256"] == digest(second.proof) and job["authority"] is None
    assert (job["execution_sha256"], job["mission_charged_tokens"], job["accounting_complete"], job["closure"],
            job["notes_sha256"], job["authority_sha256"], job["publication"], job["revoked"]) == (
        digest(second.execution), f.job["reserved_tokens"], None, None, None, None, None, [])
    assert result["requests"] == expected
    jid = f.job["job_id"]
    assert (calls.authority, calls.requests, calls.notes, calls.not_started) == ([jid], [jid], [jid], [second.job_id])


def _job2_dir(f, second):
    return evidence_dir(f, second.job_id)


def _set_second_attempt(f, record):
    with f.store.tx() as c:
        c.execute("UPDATE afo_attempts SET state=?, record=? WHERE attempt_id=?",
                  (record["state"], json.dumps(record), record["attempt_id"]))


def _other_terminal(f, second):
    """NATIVE_TERMINAL with another failure_type than LAUNCH_NOT_STARTED (and QUIESCENCE)."""
    other = {**second.proof, "failure_type": "OTHER_FAILURE"}
    other["evidence_ref"] = "local-launch-not-started:" + digest([other["job_id"], other["launch_nonce"],
                                                                  other["lease_epoch"], other["failure_type"]])
    job_event(f, second.job_id, "NATIVE_TERMINAL", other)


NOT_STARTED_CASES = {
    "a-no-quiescence": ({"quiescence": False}, None, "UNOBSERVED", ["JOB_UNOBSERVED"], "INCOMPLETE"),
    "b-submit-intent": ({"submit": True}, None, "INVALID", ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "c-ledger-row": ({}, lambda f, s: ledger_row(f, 50, s.job_id), "INVALID", ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "d-lease-held": ({"lease": "HELD"}, None, "UNOBSERVED", ["JOB_UNOBSERVED"], "INCOMPLETE"),
    "e-native-run": ({}, lambda f, s: _set_second_attempt(f, {**s.attempt_record, "fabro_run_id": RUN}),
                     "INVALID", ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "f-dispatch-pending": ({"attempt_state": "DISPATCH_PENDING"}, None, "UNOBSERVED", ["JOB_UNOBSERVED"], "INCOMPLETE"),
    "g-registered-visit": ({}, lambda f, s: visit.register(_job2_dir(f, s), {**_scope(f, 9), "job_id": s.job_id,
                                                                               "attempt_id": s.attempt_id}),
                           "INVALID", ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "h-terminal-copy": ({}, lambda f, s: _other_terminal(f, s), "INVALID", ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "i-native-ack": ({}, lambda f, s: _update(f, "UPDATE afo_commands_outbox SET state=?,ack_ref=? WHERE command_id=?",
                                              "ACKED", "fabro_run:" + RUN, s.command),
                     "INVALID", ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "j-empty-directory": ({}, lambda f, s: _job2_dir(f, s), "NOT_STARTED", [], "ELIGIBLE"),
}


@pytest.mark.parametrize("case", sorted(NOT_STARTED_CASES))
def test_05_not_started_proof(fx, case):
    f = fx
    eligible_baseline(f)
    options, change, job_class, reasons, outcome = NOT_STARTED_CASES[case]
    second = add_attempt(f, **options)
    if change is not None:
        change(f, second)
    if case == "h-terminal-copy":
        assert _terminal(f, second.job_id)["failure_type"] == "OTHER_FAILURE"
    result = arm(f)
    assert (result["jobs"][1]["job_id"], result["jobs"][1]["job_class"]) == (second.job_id, job_class)
    expected = sorted(set(reasons) | ({"ATTEMPT_NOT_TERMINAL"} if case == "f-dispatch-pending" else set()))
    assert_reasons(result, expected, outcome, [[], reasons])


def _terminal(f, jid):
    with f.store.tx() as c:
        row = c.execute("SELECT record FROM afo_execution_evidence WHERE job_id=? AND kind='NATIVE_TERMINAL'",
                        (jid,)).fetchone()
    return json.loads(row["record"])


def _unsettled(f):
    second = add_attempt(f)
    _update(f, "DELETE FROM afo_execution_evidence WHERE job_id=? AND kind='LAUNCH_NOT_STARTED'", second.job_id)
    return second


def test_06_launch_unsettled(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    second = _unsettled(f)
    calls = spies(monkeypatch)
    result = arm(f)
    assert result["jobs"][1]["job_class"] == "UNOBSERVED"
    assert_reasons(result, ["JOB_LAUNCH_UNSETTLED"], "INCOMPLETE", [[], ["JOB_LAUNCH_UNSETTLED"]])
    assert second.job_id not in calls.authority + calls.requests + calls.notes + calls.not_started


def test_07_closure_unproven_keeps_usage_and_skips_notes(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    _clear_proof(f)
    rows = {reason for row in _observe(f)["requests"] for reason in row["reasons"]}
    calls = spies(monkeypatch)
    result = arm(f)
    job = result["jobs"][0]
    expected = sorted({"AUTHORITY_UNVERIFIED", "NATIVE_CLOSURE_UNPROVEN"} | rows)
    assert (job["authority"], job["closure"], job["job_class"]) == ("INCOMPLETE", "UNPROVEN", "OBSERVED")
    assert_reasons(result, expected, "INCOMPLETE", [expected])
    assert all(row["note_outcome"] == "UNOBSERVED" for row in result["requests"]) and result["requests"]
    assert result["totals"]["all"]["reported_tokens"] == 32
    assert (calls.requests, calls.notes) == ([f.job["job_id"]] * 2, [])


def test_08_authority_incomplete_with_a_closed_projection(fx):
    f = fx
    eligible_baseline(f)
    f.repo.rename(f.tmp / "campaign-moved")
    result = arm(f)
    job = result["jobs"][0]
    assert (job["authority"], job["closure"], job["publication"]) == ("INCOMPLETE", "CLOSED", None)
    assert all(row["note_outcome"] == "NOTED" for row in result["requests"])
    assert_reasons(result, ["AUTHORITY_UNVERIFIED"], "INCOMPLETE", [["AUTHORITY_UNVERIFIED"]])
    assert result["publication"] is None


def test_09_authority_invalid(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    _update(f, "UPDATE afo_work_orders SET policy_sha256=? WHERE order_id=?", digest("other"), f.job["order_id"])
    calls = spies(monkeypatch)
    result = arm(f)
    assert (result["jobs"][0]["job_class"], result["jobs"][0]["authority"]) == ("INVALID", "INVALID")
    assert_reasons(result, ["JOB_OBSERVATION_INVALID"], "INVALID", [["JOB_OBSERVATION_INVALID"]])
    assert (calls.requests, calls.notes, result["requests"]) == ([f.job["job_id"]], [], [])


def test_10_absent_note(fx):
    f = fx
    _, b = eligible_baseline(f)
    f.note_paths.pop(b).unlink()  # the baseline without the inspector note
    result = arm(f)
    assert_reasons(result, ["NOTE_ABSENT"], "INCOMPLETE", [["NOTE_ABSENT"]])
    assert result["totals"]["inspector"]["reported_tokens"] == 16 and result["totals"]["all"]["reported_tokens"] == 32
    assert result["totals"]["inspector"]["notes_absent"] == 1


def test_11_notes_invalid(fx):
    f = fx
    a, _ = eligible_baseline(f)
    _note(f, a, task="copy-task")
    result = arm(f)
    assert_reasons(result, ["NOTES_INVALID"], "INVALID", [["NOTES_INVALID"]])
    assert all(row["note_outcome"] == "UNOBSERVED" for row in result["requests"]) and len(result["requests"]) == 2


REVISE = {"result": "REVISE", "drop": ("receipt_sha256",)}
WAITING = {"result": "WAITING_FOR_GATEWAY", "drop": ("receipt_sha256",)}
CROSS_CHECK = {
    "X0a": ({"kind": "unmeasured", "pair": False}, {**REVISE, "refusal_code": 7}, ["NOTE_REFUSAL_CONFLICT"]),
    "X0b": ({"kind": "unmeasured", "pair": False}, {**REVISE, "transport_failure": "not a class"},
            ["NOTE_REFUSAL_CONFLICT"]),
    "X1a": ({}, {"refusal_code": "CAPABILITY_LIMIT"}, ["NOTE_REFUSAL_CONFLICT"]),
    "X1b": ({}, {**REVISE, "refusal_code": "CAPABILITY_LIMIT", "transport_failure": "TIMEOUT"},
            ["NOTE_REFUSAL_CONFLICT"]),
    "X2": ({"kind": "reserved"}, REVISE, ["NOTE_EFFECT_CONFLICT"]),
    "X3": ({}, {**REVISE, "refusal_code": "admission_queue_full"}, ["NOTE_EFFECT_CONFLICT"]),
    "X3-control": ({"kind": "unmeasured", "pair": False}, {**REVISE, "refusal_code": "admission_queue_full"}, []),
    "X4": ({"kind": "unmeasured", "pair": False}, {**WAITING, "refusal_code": "admission_queue_full"},
           ["NOTE_REFUSAL_CONFLICT"]),
    "X4-control": ({"kind": "unmeasured", "pair": False}, {**WAITING, "refusal_code": "admission_wait_timeout"}, []),
    "X5": ({"kind": "refused"}, {**REVISE, "refusal_code": "OTHER_CODE"}, ["NOTE_REFUSAL_CONFLICT"]),
    "X5-control-a": ({"kind": "refused"}, {**REVISE, "refusal_code": "CAPABILITY_LIMIT"}, []),
    "X5-control-b": ({"kind": "refused"}, {**REVISE, "transport_failure": "TIMEOUT"}, []),
    "X5-control-c": ({"kind": "refused"}, {**REVISE, "refusal_code": "HTTP_500"}, []),
    "X5-control-d": ({"kind": "refused"}, {**REVISE, "refusal_code": "HTTP_400"}, []),
    "X5-result": ({"kind": "refused", "fallback": "admission_wait_timeout"},
                  {**WAITING, "refusal_code": "admission_wait_timeout"},
                  ["NOTE_EFFECT_CONFLICT", "NOTE_REFUSAL_CONFLICT"]),
    "X5-status": ({"kind": "refused"}, {**REVISE, "refusal_code": "HTTP_429"}, ["NOTE_REFUSAL_CONFLICT"]),
    "X5-fallback": ({"kind": "refused", "fallback": "9LIMIT.X"}, {**REVISE, "refusal_code": "HTTP_429"}, []),
    "X5-fallback-code": ({"kind": "refused", "fallback": "9LIMIT.X"}, {**REVISE, "refusal_code": "9LIMIT.X"},
                         ["NOTE_REFUSAL_CONFLICT"]),
}


def _fallback_code(f, request, code):
    with f.store.tx() as c:
        row = c.execute("SELECT kind,record FROM afo_execution_evidence WHERE job_id=? AND kind LIKE ?",
                        (f.job["job_id"], accounting.REFUSAL + request + ":%")).fetchone()
    record = {**json.loads(row["record"]), "code": code}
    _update(f, "UPDATE afo_execution_evidence SET record=?, sha256=? WHERE job_id=? AND kind=?",
            canonical(record).decode(), digest(record), f.job["job_id"], row["kind"])


@pytest.mark.parametrize("case", sorted(CROSS_CHECK))
def test_12_typed_refusal_cross_check(fx, case):
    f = fx
    eligible_baseline(f)
    row, note, reasons = CROSS_CHECK[case]
    row = dict(row)
    fallback = row.pop("fallback", None)
    request = _request(f, 3, sent_at=_stamp(f.t0 + timedelta(seconds=120)), **row)[0]
    if fallback:
        _fallback_code(f, request, fallback)
    note = dict(note)
    _note(f, request, task="case-task", drop=note.pop("drop", ()), **note)
    result = arm(f)
    projected = next(item for item in result["requests"] if item["request_id"] == request)
    assert projected["note_outcome"] == "NOTED" and projected["reasons"] == []
    if fallback:
        assert projected["refusal_code"] == fallback
    assert_reasons(result, reasons, "INVALID" if reasons else "ELIGIBLE", [reasons])


def test_13_a_foreign_jobs_note(fx):
    f = fx
    a, _ = eligible_baseline(f)
    _note(f, a, task="foreign", request_id=UNREGISTERED, native_job_id=OTHER_JOB)
    result = arm(f)
    assert_reasons(result, ["OTHER_JOB_NOTE_CONFLICT"], "INVALID", [["OTHER_JOB_NOTE_CONFLICT"]])


def test_14_a_not_started_jobs_note(fx):
    f = fx
    a, _ = eligible_baseline(f)
    second = add_attempt(f)
    _note(f, a, task="foreign", request_id=UNREGISTERED, native_job_id=second.job_id)
    result = arm(f)
    assert_reasons(result, ["OTHER_JOB_NOTE_CONFLICT"], "INVALID", [["OTHER_JOB_NOTE_CONFLICT"], []])


def test_15_an_unverified_other_job_note(fx):
    f = fx
    a, _ = eligible_baseline(f)
    second = _unsettled(f)
    _note(f, a, task="foreign", request_id=UNREGISTERED, native_job_id=second.job_id)
    result = arm(f)
    assert_reasons(result, ["JOB_LAUNCH_UNSETTLED", "OTHER_JOB_NOTE_UNVERIFIED"], "INCOMPLETE",
                   [["OTHER_JOB_NOTE_UNVERIFIED"], ["JOB_LAUNCH_UNSETTLED"]])


def test_16_foreign_mission_ledger_row(fx):
    f = fx
    eligible_baseline(f)
    ledger_row(f, 60, "afo-product-" + "1" * 24)
    result = arm(f)
    assert result["arm_reasons"] == ["FOREIGN_REQUEST"]
    assert_reasons(result, ["FOREIGN_REQUEST"], "INVALID", [[]])


def _mission_execution(f, identity, kind):
    with f.store.tx() as c:
        wrapper = json.loads(c.execute("SELECT record FROM afo_mission_executions WHERE identity=?",
                                       (f.job["job_id"],)).fetchone()["record"])
        c.execute("INSERT INTO afo_mission_executions VALUES (?,?,?,?)",
                  (identity, f.job["mission_id"], kind, canonical({**wrapper, "identity": identity,
                                                                    "kind": kind}).decode()))


def test_17a_foreign_product_mission_execution(fx):
    f = fx
    eligible_baseline(f)
    _mission_execution(f, "afo-product-" + "2" * 24, "PRODUCT")
    result = arm(f)
    assert result["arm_reasons"] == ["FOREIGN_MISSION_EXECUTION"]
    assert_reasons(result, ["FOREIGN_MISSION_EXECUTION"], "INVALID", [[]])


@pytest.mark.parametrize("kind", ["DIAGNOSIS", "MAINTENANCE", "LEARNING"])
def test_17b_non_product_mission_execution(fx, kind):
    f = fx
    eligible_baseline(f)
    identity = "afo-local-" + kind.lower()
    _mission_execution(f, identity, kind)
    ledger_row(f, 61, identity)
    result = arm(f)
    assert result["arm_reasons"] == ["NON_PRODUCT_MISSION_EXECUTION"]
    assert_reasons(result, ["NON_PRODUCT_MISSION_EXECUTION"], "INCOMPLETE", [[]])


@pytest.mark.parametrize("change,reason", [({"order": "RUNNING"}, "ORDER_NOT_TERMINAL"),
                                           ({"attempt": "RUNNING"}, "ATTEMPT_NOT_TERMINAL")])
def test_18_terminality(fx, change, reason):
    f = fx
    eligible_baseline(f)
    settle(f, **change)
    result = arm(f)
    assert result["arm_reasons"] == [reason]
    assert_reasons(result, [reason], "INCOMPLETE", [[]])


def _entry(f, projection, notes, authority, reasons=()):
    return {"job_id": f.job["job_id"], "attempt_id": f.job["attempt_id"], "job_class": "OBSERVED",
            "binding_owner": True, "projection": projection, "notes": notes, "authority": authority,
            "authority_state": "VERIFIED", "not_started": None, "reasons": set(reasons)}


def test_19_combine(fx):
    f = fx
    baseline(f)
    identity = accounting.database_identity(f.root)
    with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader:
        authority = native_experiment_authority.observe_job_authority(reader, f.root, f.job["job_id"],
                                                                      database_id=identity)
    projection = authority["projection"]
    notes = accounting.observe_job_notes(f.root, f.arm["work_order"], projection)
    # (a) Two projections.
    second = {**_entry(f, projection, None, None), "job_id": "afo-product-" + "3" * 24}
    refused(accounting.INVALID, lambda: accounting._combine(set(), [_entry(f, projection, notes, authority), second]))
    # (b) Job and arm reasons recorded at their own level.
    result = accounting._combine({"ORDER_NOT_TERMINAL"}, [_entry(f, projection, notes, authority, {"NOTE_ABSENT"})])
    assert result["jobs"][0]["reasons"] == ["NOTE_ABSENT"]
    assert_reasons(result, ["NOTE_ABSENT", "ORDER_NOT_TERMINAL"], "INCOMPLETE")
    # (c) Exact keys.
    assert set(result) == COMBINE_KEYS
    assert len(result["requests"]) == 2 and result["publication"] == "CURRENT"
    # (d) Every reason is classified once.
    assert set(accounting.ARM_INVALID_REASONS).isdisjoint(accounting.ARM_INCOMPLETE_REASONS)
    assert set(accounting.ARM_LEVEL_REASONS) <= set(accounting.ARM_INVALID_REASONS) | set(accounting.ARM_INCOMPLETE_REASONS)
    # (e) No mutation of the arguments.
    other = {**notes, "other_job_notes": [{"native_job_id": OTHER_JOB, "request_ids": [UNREGISTERED]}]}
    arm_reasons, entries = set(), [_entry(f, projection, other, authority)]
    before = deepcopy((arm_reasons, entries))
    result = accounting._combine(arm_reasons, entries)
    assert (arm_reasons, entries) == before
    assert result["jobs"][0]["reasons"] == ["OTHER_JOB_NOTE_CONFLICT"] and entries[0]["reasons"] == set()


def test_20a_binding_names_a_job_outside_the_arm(fx):
    f = fx
    eligible_baseline(f)
    binding = Path(f.job["binding"])
    _rewrite(binding, canonical({**json.loads(binding.read_bytes()), "job_id": "afo-product-" + "4" * 24}))
    result = arm(f)
    assert result["binding_owner"] is None and result["arm_reasons"] == ["BINDING_FOREIGN"]
    assert_reasons(result, ["BINDING_FOREIGN", "JOB_LAUNCH_UNSETTLED"], "INVALID", [["JOB_LAUNCH_UNSETTLED"]])


def test_20b_binding_absent(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    Path(f.job["binding"]).unlink()
    calls = spies(monkeypatch)
    result = arm(f)
    assert result["binding_owner"] is None and result["arm_reasons"] == []
    assert_reasons(result, ["JOB_LAUNCH_UNSETTLED"], "INCOMPLETE", [["JOB_LAUNCH_UNSETTLED"]])
    assert calls.authority == calls.requests == calls.notes == []


def test_21_no_product_job(fx):
    f = fx
    settle(f)
    jid = f.job["job_id"]
    with f.store.tx() as c:
        for table, column in (("afo_product_jobs", "job_id"), ("afo_mission_executions", "identity"),
                              ("afo_execution_liveness", "job_id"), ("afo_execution_evidence", "job_id")):
            c.execute(f"DELETE FROM {table} WHERE {column}=?", (jid,))
    # (b) The binding left in place: step 6 is skipped, no BINDING_FOREIGN.
    kept = arm(f)
    # (a) The binding unlinked.
    Path(f.job["binding"]).unlink()
    result = arm(f)
    assert kept == result
    assert result["attempts"][0]["job_id"] is None and result["jobs"] == [] and result["binding_owner"] is None
    assert_reasons(result, ["NO_PRODUCT_JOB"], "INCOMPLETE")
    assert result["arm_reasons"] == ["NO_PRODUCT_JOB"] and result["requests"] == []


def test_22_bounds(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    identity = accounting.database_identity(f.root)

    def call(reader):
        return accounting.observe_arm_requests(reader, f.root, f.job["native_experiment_ref"], f.arm["work_order"],
                                               database_id=identity)

    # (a) An expired deadline before the call.
    with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader:
        reader.deadline = 0
        refused(accounting.BOUND, lambda: call(reader))
    # (c) Note limits are wired; then (b) the shared deadline passes inside the arm.
    original, real = accounting.observe_job_notes, time.monotonic
    seen, expire = [], []

    def spy(*args, **kwargs):
        result = original(*args, **kwargs)
        seen.append(kwargs)
        if expire:
            later = real() + 10000
            monkeypatch.setattr(accounting.time, "monotonic", lambda: later)
        return result

    monkeypatch.setattr(accounting, "observe_job_notes", spy)
    measured = arm(f)
    assert measured["outcome"] == "ELIGIBLE" and measured["note_entries"] > 0
    assert (seen[0]["max_entries"], seen[0]["max_bytes"]) == (accounting.NOTE_ENTRY_LIMIT, accounting.NOTE_BYTE_LIMIT)
    assert 0 < seen[0]["timeout_s"] <= 120
    expire.append(True)
    refused(accounting.BOUND, lambda: arm(f))
    assert len(seen) == 2
    monkeypatch.setattr(accounting.time, "monotonic", real)
    monkeypatch.setattr(accounting, "observe_job_notes", original)
    # (d) The note entry bound.
    monkeypatch.setattr(accounting, "NOTE_ENTRY_LIMIT", measured["note_entries"] - 1)
    refused(accounting.BOUND, lambda: arm(f))


def test_23_read_only(fx, monkeypatch):
    f = fx
    baseline(f)
    add_attempt(f)
    before = f.store.path.read_bytes()
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    _AUDIT.events.clear()
    _AUDIT.on = True
    try:
        result = arm(f)
    finally:
        _AUDIT.on = False
    assert result["outcome"] == "ELIGIBLE"
    assert f.store.path.read_bytes() == before
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
    for event, args in _AUDIT.events:
        if event == "open":
            if isinstance(args[0], int):
                continue  # an already open descriptor: the subprocess stdin pipe, not a file
            mode, flags = args[1], args[2]
            assert not (isinstance(mode, str) and set(mode) & set("wax+")), args
            assert not (isinstance(flags, int) and flags & writes), args
        else:
            assert event == "subprocess.Popen", (event, args)
    programs = [Path(args[1][0]).name for event, args in _AUDIT.events if event == "subprocess.Popen"]
    assert (programs.count("git"), programs.count("ssh-keygen"), len(programs)) == (4, 31, 35)


def test_24_inputs(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    ref = f.job["native_experiment_ref"]
    refused(accounting.INVALID, lambda: arm(f, work_order="WO-UNKNOWN"))
    refused(accounting.INVALID, lambda: arm(f, manifest_ref={**ref, "path": "other/" + ref["sha256"] + ".json"}))
    refused(accounting.INVALID, lambda: arm(f, database_id=(0, 0)))
    refused(accounting.INVALID, lambda: arm(f, max_rows=200001))
    refused(accounting.INCOMPLETE, lambda: arm(f, work_order=f.case["arms"]["candidate"]["work_order"]))
    monkeypatch.setenv("FORGE_STATE_DIR", str(f.tmp / "elsewhere"))
    refused(accounting.INVALID, lambda: arm(f))


def test_25_revocation_does_not_change_accounting(fx):
    f = fx
    baseline(f)
    (f.line / "revoked.txt").write_text(f.G3 + "\n")
    result = arm(f)
    assert (result["outcome"], result["reasons"], result["publication"], result["revoked"]) == (
        "ELIGIBLE", [], "REVOKED", [f.G3])
    assert (result["jobs"][0]["publication"], result["jobs"][0]["revoked"]) == ("REVOKED", [f.G3])


def test_26_pre_registration_refusal(fx):
    f = fx
    baseline(f)
    request = _request(f, 4, kind="pre")[0]
    result = arm(f)
    row = next(row for row in result["requests"] if row["request_id"] == request)
    assert row["note_outcome"] is None and row["visit"] is None
    author = result["totals"]["author"]
    assert (author["pre_registration_refusals"], author["refusals"], author["refusal_codes"]) == (
        1, 1, {"FIXTURE_REFUSAL": 1})
    assert result["totals"]["all"]["refusal_codes"] == {"FIXTURE_REFUSAL": 1}
    assert_reasons(result, [], "ELIGIBLE")


def test_27_not_started_owner_with_an_empty_evidence_directory(fx, monkeypatch):
    f = fx
    seal(f)
    proof = owner_not_started(f)
    with f.store.tx() as c:
        record = json.loads(c.execute("SELECT record FROM afo_execution_liveness WHERE job_id=?",
                                      (f.job["job_id"],)).fetchone()["record"])
    settle(f, attempt="FAILED")
    assert f.directory.is_dir() and not any(f.directory.iterdir())
    assert json.loads(Path(f.job["binding"]).read_bytes())["job_id"] == f.job["job_id"]
    calls = spies(monkeypatch)
    result = arm(f)
    assert_reasons(result, [], "ELIGIBLE", [[]])
    job = result["jobs"][0]
    assert (job["job_class"], job["binding_owner"], job["launch_failure_type"], job["authority"]) == (
        "NOT_STARTED", True, "WORKORDER_LAUNCH_FAILED", None)
    assert result["requests"] == [] and result["publication"] is None
    assert (job["execution_sha256"], job["not_started_proof_sha256"]) == (digest(record), digest(proof))
    empty = role_totals()
    assert result["totals"] == {"author": empty, "inspector": empty, "all": empty}
    assert (calls.authority, calls.requests, calls.notes, calls.not_started) == ([], [], [], [f.job["job_id"]])


@pytest.mark.parametrize("state,reasons", [("DISPATCH_PENDING", ["ATTEMPT_NOT_TERMINAL", "JOB_NOT_DISPATCHED"]),
                                           ("FAILED", ["JOB_NOT_DISPATCHED"])])
def test_28_not_dispatched(fx, monkeypatch, state, reasons):
    f = fx
    eligible_baseline(f)
    second = add_attempt(f, shape="not_dispatched", attempt_state=state)
    calls = spies(monkeypatch)
    result = arm(f)
    assert result["jobs"][1]["job_class"] == "UNOBSERVED"
    assert_reasons(result, reasons, "INCOMPLETE", [[], ["JOB_NOT_DISPATCHED"]])
    assert second.job_id not in calls.not_started and calls.not_started == []


def test_29a_recovery_attempt(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    add_attempt(f, shape="recovery")
    calls = spies(monkeypatch)
    result = arm(f)
    assert result["jobs"][1]["job_class"] == "UNOBSERVED"
    assert result["arm_reasons"] == ["RECOVERY_ATTEMPT"]
    assert_reasons(result, ["RECOVERY_ATTEMPT"], "INCOMPLETE", [[], []])
    assert (result["attempts"][1]["recovery_plan_id"], result["attempts"][0]["recovery_plan_id"]) == ("plan-fixture", None)
    assert calls.not_started == []


def test_29b_jobless_recovery_attempt(fx):
    f = fx
    eligible_baseline(f)
    add_attempt(f, shape="recovery", job=False)
    result = arm(f)
    assert result["attempts"][1]["job_id"] is None and result["attempts"][1]["job_class"] is None
    assert result["arm_reasons"] == ["RECOVERY_ATTEMPT"]
    assert_reasons(result, ["RECOVERY_ATTEMPT"], "INCOMPLETE", [[]])


def _sqlite(code):
    exc = sqlite3.OperationalError("fixture")
    exc.sqlite_errorcode = code
    return exc


LIVE = "live"
REFUSAL_CODES = [
    (QueueError("OBSERVATION_SNAPSHOT_BOUND_EXCEEDED"), LIVE, accounting.BOUND),
    (QueueError("OBSERVATION_SNAPSHOT_NOT_CURRENT"), LIVE, accounting.BOUND),
    (QueueError("OBSERVATION_DATABASE_UNAVAILABLE"), LIVE, accounting.INCOMPLETE),
    (QueueError("OTHER_QUEUE_ERROR"), LIVE, accounting.INVALID),
    (_sqlite(sqlite3.SQLITE_INTERRUPT), LIVE, accounting.BOUND),
    (_sqlite(sqlite3.SQLITE_TOOBIG), LIVE, accounting.BOUND),
    (_sqlite(sqlite3.SQLITE_IOERR), "expired", accounting.BOUND),
    (_sqlite(sqlite3.SQLITE_BUSY), LIVE, accounting.INCOMPLETE),
    (_sqlite(sqlite3.SQLITE_LOCKED), LIVE, accounting.INCOMPLETE),
    (_sqlite(sqlite3.SQLITE_CANTOPEN), LIVE, accounting.INCOMPLETE),
    (_sqlite(sqlite3.SQLITE_IOERR), LIVE, accounting.INVALID),
    (Refused(accounting.INVALID), LIVE, accounting.INVALID),
    (Refused(accounting.INCOMPLETE), LIVE, accounting.INCOMPLETE),
    (Refused(accounting.BOUND), LIVE, accounting.BOUND),
    (Refused(provenance.OBSERVATION_BUSY), LIVE, provenance.OBSERVATION_BUSY),
    (Refused(visit.OBSERVATION_BOUND), LIVE, visit.OBSERVATION_BOUND),
    (Refused(visit.INCOMPLETE), LIVE, accounting.INCOMPLETE),
    (Refused("SOME_OTHER_CODE"), LIVE, accounting.INVALID),
    (FileNotFoundError("fixture"), LIVE, accounting.INCOMPLETE),
    (PermissionError("fixture"), LIVE, accounting.INVALID),
    (OSError("fixture"), LIVE, accounting.INVALID),
    (ValueError("fixture"), LIVE, accounting.INVALID),
    (KeyError("fixture"), LIVE, accounting.INVALID),
    (TypeError("fixture"), LIVE, accounting.INVALID),
    (AttributeError("fixture"), LIVE, accounting.INVALID),
    (RecursionError("fixture"), LIVE, accounting.INVALID),
    (OverflowError("fixture"), LIVE, accounting.INVALID),
    (yaml.YAMLError("fixture"), LIVE, accounting.INVALID),
    (jsonschema.exceptions.ValidationError("fixture"), LIVE, accounting.INVALID),
    (jsonschema.exceptions.SchemaError("fixture"), LIVE, accounting.INVALID),
]


@pytest.mark.parametrize("exc,deadline,code", REFUSAL_CODES,
                         ids=[f"{type(e).__name__}-{getattr(e, 'code', getattr(e, 'sqlite_errorcode', ''))}-{d}"
                              for e, d, _ in REFUSAL_CODES])
def test_30_refusal_code(exc, deadline, code):
    reader = SimpleNamespace(deadline=time.monotonic() + 1000 if deadline == LIVE else 0)
    assert isinstance(exc, accounting.MAPPED)
    assert accounting._refusal_code(exc, reader) == code


def test_30_runtime_error_is_not_caught(fx, monkeypatch):
    assert not isinstance(RuntimeError(), accounting.MAPPED)
    with pytest.raises(RuntimeError):
        accounting._refusal_code(RuntimeError("fixture"), SimpleNamespace(deadline=0))

    def fail(*args, **kwargs):
        raise RuntimeError("fixture")

    monkeypatch.setattr(native, "load", fail)
    with pytest.raises(RuntimeError):
        arm(fx)


@pytest.mark.parametrize("present,code", [(False, accounting.INCOMPLETE), (True, accounting.INVALID)])
def test_31_evidence_directory_custody(fx, monkeypatch, present, code):
    f = fx
    baseline(f)
    second = add_attempt(f)
    directory = f.root / "state/afo/qualification-manifests" / (f.job["native_experiment_ref"]["sha256"] + "-evidence") \
        / second.job_id
    if present:
        evidence_dir(f, second.job_id)
    assert directory.is_dir() == present
    result = arm(f)
    assert result["outcome"] == "ELIGIBLE"
    original = accounting._not_started_job

    def spy(*args, **kwargs):
        value = original(*args, **kwargs)
        if args[4] == second.job_id:
            if present:
                (directory / "late").write_bytes(b"late")
            else:
                evidence_dir(f, second.job_id)
        return value

    monkeypatch.setattr(accounting, "_not_started_job", spy)
    refused(code, lambda: arm(f))


# Review follow-up (source review of 3f6c1dda): isolating tests and exact output fields ------------------------

def test_32_exact_totals_with_every_counter_used(fx):
    f = fx
    eligible_baseline(f)
    r3 = _request(f, 3, kind="refused")[0]
    _note(f, r3, task="r3-task", result="REVISE", drop=("receipt_sha256",), refusal_code="CAPABILITY_LIMIT")
    r4 = _request(f, 4, role="inspector", kind="refused")[0]
    _note(f, r4, task="r4-task", result="REVISE", drop=("receipt_sha256",), transport_failure="TIMEOUT")
    r5 = _request(f, 5, kind="reserved")[0]
    _note(f, r5, task="r5-task", result="REVISE", drop=("receipt_sha256",), refusal_code="REQUEST_START_FENCED")
    r6, ledger, _ = _request(f, 6, role="inspector", sent_at=_stamp(f.t0 + timedelta(seconds=120)))
    ledger = {key: value for key, value in ledger.items() if key != "cached_tokens"}  # usage without a cached count
    _update(f, "UPDATE afo_request_ledger SET record=? WHERE request_id=?", canonical(ledger).decode(), r6)
    _note(f, r6, task="r6-task")
    _request(f, 7, kind="pre")
    r8 = _request(f, 8, role="inspector", kind="unknown", sent_at=_stamp(f.t0 + timedelta(seconds=200)))[0]
    _note(f, r8, task="r8-task")
    result = arm(f)
    assert_reasons(result, ["PROVIDER_USAGE_UNKNOWN"], "INCOMPLETE", [["PROVIDER_USAGE_UNKNOWN"]])
    # author: r1 measured, r3 measured refusal, r5 reserved never sent, r7 pre-registration refusal
    author = role_totals(requests=4, not_sent=3, sent_measured=1, input_tokens=12, output_tokens=4, reported_tokens=16,
                         cached_tokens=3, reserved_tokens=281 + 281, charged_tokens=16 + 281, refusals=2,
                         refusal_codes={"CAPABILITY_LIMIT": 1, "FIXTURE_REFUSAL": 1}, pre_registration_refusals=1,
                         note_refusals=2)
    # inspector: r2 measured, r4 measured refusal (transport note), r6 measured without cached, r8 sent unknown
    inspector = role_totals(requests=4, not_sent=1, sent_measured=2, sent_unknown=1, input_tokens=24, output_tokens=8,
                            reported_tokens=32, cached_tokens=3, cached_unreported=1, unknown_usage=1,
                            unknown_charged_tokens=281, reserved_tokens=3 * 281, charged_tokens=16 + 16 + 281,
                            refusals=1, refusal_codes={"CAPABILITY_LIMIT": 1}, note_transport_failures=1)
    assert result["totals"] == {"author": author, "inspector": inspector, "all": all_totals(author, inspector)}
    job = result["jobs"][0]
    projection = _observe(f)
    assert (job["accounting_complete"], job["closure"], job["execution_sha256"]) == (
        False, "CLOSED", projection["execution_sha256"])
    assert job["notes_sha256"] == digest(accounting.observe_job_notes(f.root, f.arm["work_order"], projection))
    assert job["authority_sha256"] == authority_sha(f)


def test_33_exact_totals_with_closure_unproven(fx):
    f = fx
    eligible_baseline(f)
    r3 = _request(f, 3, kind="unmeasured", pair=False)[0]  # registered, no ledger: an unbounded unknown
    r4 = _request(f, 4, kind="reserved")[0]  # reserved, never sent: bounded by its charge
    _clear_proof(f)
    result = arm(f)
    rows = {row["request_id"]: row for row in result["requests"]}
    assert (rows[r3]["effect"], rows[r3]["charged_tokens"], rows[r4]["effect"], rows[r4]["charged_tokens"]) == (
        "EFFECT_UNPROVEN", None, "EFFECT_UNPROVEN", 281)
    author = role_totals(requests=3, sent_measured=1, effect_unproven=2, input_tokens=12, output_tokens=4,
                         reported_tokens=16, cached_tokens=3, unknown_usage=2, unknown_charged_tokens=281,
                         unknown_unbounded=1, reserved_tokens=281 + 281, charged_tokens=16 + 281)
    inspector = role_totals(requests=1, sent_measured=1, input_tokens=12, output_tokens=4, reported_tokens=16,
                            cached_tokens=3, reserved_tokens=281, charged_tokens=16)
    assert result["totals"] == {"author": author, "inspector": inspector, "all": all_totals(author, inspector)}
    job = result["jobs"][0]
    assert (job["accounting_complete"], job["closure"], job["notes_sha256"], job["authority_sha256"]) == (
        False, "UNPROVEN", None, None)
    assert job["execution_sha256"] == _observe(f)["execution_sha256"]
    expected = sorted({"AUTHORITY_UNVERIFIED", "NATIVE_CLOSURE_UNPROVEN", "PROVIDER_EFFECT_UNPROVEN"})
    assert_reasons(result, expected, "INCOMPLETE", [expected])


def _inference_holder(f, second):
    with f.store.tx() as c:
        c.execute("INSERT OR REPLACE INTO afo_resource_ownership VALUES (?,?,?,?)",
                  ("inference", second.job_id, 1, canonical({"resource": "inference", "holder": second.job_id}).decode()))


def _second_command(f, second, state, ack):
    _update(f, "UPDATE afo_commands_outbox SET state=?,ack_ref=? WHERE command_id=?", state, ack, second.command)


SUBCHECKS = {
    "control-eligible": ({}, None, "NOT_STARTED", [], "ELIGIBLE"),
    "check6-inference-holder": ({}, _inference_holder, "UNOBSERVED", ["JOB_UNOBSERVED"], "INCOMPLETE"),
    "check7-attempt-succeeded": ({"attempt_state": "SUCCEEDED"}, None, "INVALID", ["JOB_OBSERVATION_INVALID"],
                                 "INVALID"),
    "check7-outbox-acked-only": ({}, lambda f, s: _second_command(f, s, "ACKED", None), "INVALID",
                                 ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "check7-ack-ref-only": ({}, lambda f, s: _second_command(f, s, "QUARANTINED", "fabro_run:" + RUN), "INVALID",
                            ["JOB_OBSERVATION_INVALID"], "INVALID"),
    "check8-request-evidence": ({}, lambda f, s: job_event(f, s.job_id, accounting.METADATA + UNREGISTERED,
                                                           {"request_id": UNREGISTERED}),
                                "INVALID", ["JOB_OBSERVATION_INVALID"], "INVALID"),
}


@pytest.mark.parametrize("case", sorted(SUBCHECKS))
def test_34_not_started_subchecks(fx, case):
    f = fx
    eligible_baseline(f)
    options, change, job_class, reasons, outcome = SUBCHECKS[case]
    second = add_attempt(f, **options)
    if change is not None:
        change(f, second)
    result = arm(f)
    assert (result["jobs"][1]["job_id"], result["jobs"][1]["job_class"]) == (second.job_id, job_class)
    assert_reasons(result, reasons, outcome, [[], reasons])


def test_35_not_started_case_and_arm_are_compared(fx):
    f = fx
    baseline(f)
    second = add_attempt(f)
    identity = accounting.database_identity(f.root)
    with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader:
        connection = reader.connect()

        def call(case_id, arm_name):
            return accounting._not_started_job(reader, connection, accounting._Snapshot(f.root), f.root, second.job_id,
                                               is_owner=False, case_id=case_id, arm_name=arm_name,
                                               check=lambda: accounting._remaining(reader))

        assert call(f.case["case_id"], "baseline")["failure_type"] == "WORKORDER_LAUNCH_FAILED"
        refused(accounting.INVALID, lambda: call(f.doc["cases"][1]["case_id"], "baseline"))
        refused(accounting.INVALID, lambda: call(f.case["case_id"], "candidate"))
    assert accounting.database_identity(f.root) == identity


def test_36_x5_requires_a_revise_result():
    # The row's own code is admission_wait_timeout, so the note code is in X5's allowed set and X4 passes;
    # X3 sees no gateway capture on this synthetic row. Only X5's REVISE requirement can refuse the pair.
    measured_refusal = {"refusal_code": "admission_wait_timeout", "sender_receipt_sha256": "1" * 64,
                        "gateway_receipt_sha256": None, "ledger_sha256": None, "effect": "NOT_SENT"}
    note = {"result": "WAITING_FOR_GATEWAY", "refusal_code": "admission_wait_timeout", "transport_failure": None}
    assert accounting._cross_check(measured_refusal, note) == {"NOTE_REFUSAL_CONFLICT"}
    assert accounting._cross_check(measured_refusal, {**note, "result": "REVISE"}) == set()


def test_37_authority_result_must_be_verified(fx, monkeypatch):
    f = fx
    eligible_baseline(f)
    original = native_experiment_authority.observe_job_authority
    monkeypatch.setattr(native_experiment_authority, "observe_job_authority",
                        lambda *args, **kwargs: {**original(*args, **kwargs), "outcome": "UNVERIFIED"})
    result = arm(f)
    job = result["jobs"][0]
    assert (job["job_class"], job["authority"], job["authority_sha256"], job["projection_sha256"]) == (
        "INVALID", "INVALID", None, None)
    assert_reasons(result, ["JOB_OBSERVATION_INVALID"], "INVALID", [["JOB_OBSERVATION_INVALID"]])
    assert result["requests"] == [] and result["publication"] is None
