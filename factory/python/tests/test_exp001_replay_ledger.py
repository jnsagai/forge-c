"""EXP-001 section 4: one immutable file per state change, resume and resend rules, `_validate_ledger` on every
non-refusal record and the `.REFUSED` schema check (EXP-D25), the `_role_totals` mapping and INCOMPLETE leftovers."""
from __future__ import annotations

import json

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, digest

INSTANCE = {"instance": "fixture", "init": 7}


def reserved(n=1, retry_of=None, lifetime=1):
    body = {"model": "m", "max_tokens": 1000, "messages": []}
    return X.base_record(item="i", arm="control", role="author", n=n, retry_of=retry_of, lifetime=lifetime,
                         transformed=body, measured={"input_tokens": 500}, instance=INSTANCE)


def write_chain(ledger, n=1, terminal="QUIESCENT", usage=True, lifetime=1):
    record = reserved(n, lifetime=lifetime)
    ledger.write("i", "control", "author", n, "RESERVED", record)
    sent = {**record, "state": "SENT", "sent_at": "2026-12-20T00:00:00Z"}
    ledger.write("i", "control", "author", n, "SENT", sent)
    if terminal == "QUIESCENT":
        done = {**sent, "state": "QUIESCENT", "quiescence_ref": "replay-completion:" + "a" * 64 + ":stop"}
        if usage:
            done.update(reported_tokens=700, input_tokens=520, output_tokens=180, cached_tokens=0, charge=700)
        ledger.write("i", "control", "author", n, "QUIESCENT", done)
    elif terminal == "UNKNOWN":
        ledger.write("i", "control", "author", n, "UNKNOWN", {**sent, "state": "UNKNOWN", "transport_error": "X"})


def test_every_state_validates_and_files_are_immutable(tmp_path):
    ledger = X.Ledger(tmp_path)
    write_chain(ledger)
    files = ledger.files("i", "control", "author")[1]
    assert set(files) == {"RESERVED", "SENT", "QUIESCENT"}
    for state, path in files.items():
        assert path.stat().st_mode & 0o777 == 0o400
        X.validate_record(state, json.loads(path.read_bytes()), files)
    with pytest.raises(Refused):
        ledger.write("i", "control", "author", 1, "SENT", {"changed": True})


def test_a_swapped_charge_is_rejected():
    record = {**reserved(), "state": "QUIESCENT", "sent_at": "2026-12-20T00:00:00Z", "quiescence_ref": "q",
              "reported_tokens": 700, "input_tokens": 520, "output_tokens": 180, "cached_tokens": 0, "charge": 1500}
    with pytest.raises(Refused):
        X.validate_record("QUIESCENT", record, {})
    with pytest.raises(Refused):
        X.validate_record("RESERVED", {**reserved(), "charge": 10}, {})


def test_refusal_schema_is_checked_and_never_validated_as_a_ledger_record(tmp_path, monkeypatch):
    from forge_factory.afo import native_experiment_accounting as accounting

    called = []
    monkeypatch.setattr(accounting, "_validate_ledger", lambda record: called.append(record))
    good = X.refusal_record(item="i", arm="control", role="author", n=2, code="COMPUTE_CONTEXT_DOES_NOT_FIT",
                            reserved=False, retry_of=1, lifetime=1)
    X.validate_record("REFUSED", good, {})
    assert called == []
    for bad in ({**good, "extra": 1}, {**good, "refusal_code": "lower-case"}, {**good, "n": 0},
                {**good, "lifetime": 0}, {k: v for k, v in good.items() if k != "retry_of"}):
        with pytest.raises(Refused):
            X.validate_record("REFUSED", bad, {})
    with pytest.raises(Refused):  # reserved without a RESERVED file
        X.validate_record("REFUSED", {**good, "reserved": True}, {})
    ledger = X.Ledger(tmp_path)
    ledger.write("i", "control", "author", 2, "RESERVED", reserved(2))
    X.validate_record("REFUSED", {**good, "reserved": True}, ledger.files("i", "control", "author")[2])
    assert X.refusal_record(item="i", arm="a", role="author", n=1, code="bad code", reserved=False, retry_of=None,
                            lifetime=1)["refusal_code"] == "REFUSAL_CODE_INVALID"


def test_resume_rules(tmp_path):
    ledger = X.Ledger(tmp_path)
    ledger.write("i", "control", "author", 1, "RESERVED", reserved(1))
    record = reserved(2)
    ledger.write("i", "control", "author", 2, "RESERVED", record)
    ledger.write("i", "control", "author", 2, "SENT", {**record, "state": "SENT", "sent_at": "2026-12-20T00:00:00Z"})
    assert sorted(X.resume(ledger, "i", "control", "author", lifetime=2)) == ["REFUSED", "UNKNOWN"]
    files = ledger.files("i", "control", "author")
    refusal = json.loads(files[1]["REFUSED"].read_bytes())
    assert refusal["refusal_code"] == "RESUMED_BEFORE_SEND" and refusal["reserved"] is True
    unknown = json.loads(files[2]["UNKNOWN"].read_bytes())
    assert unknown["transport_error"] == "RESUMED_AFTER_SEND"
    X.validate_record("UNKNOWN", unknown, files[2])
    assert X.resume(ledger, "i", "control", "author", lifetime=2) == []  # idempotent


def test_resend_limits(tmp_path):
    ledger = X.Ledger(tmp_path)
    assert X.next_send(ledger, "i", "control", "author", 1) == {"action": "SEND", "n": 1, "retry_of": None}
    for n in (1, 2, 3):
        ledger.write("i", "control", "author", n, "REFUSED", X.refusal_record(
            item="i", arm="control", role="author", n=n, code="X", reserved=False, retry_of=None, lifetime=1))
        if n < 3:
            assert X.next_send(ledger, "i", "control", "author", 1)["n"] == n + 1
    assert X.next_send(ledger, "i", "control", "author", 1) == {"action": "UNSCORED", "code": "PRE_SEND_REFUSED"}
    other = X.Ledger(tmp_path / "u")
    write_chain(other, 1, "UNKNOWN", lifetime=1)
    assert X.next_send(other, "i", "control", "author", 1) == {"action": "WAIT_NEW_LIFETIME"}
    assert X.next_send(other, "i", "control", "author", 2) == {"action": "SEND", "n": 2, "retry_of": 1}
    write_chain(other, 2, "UNKNOWN", lifetime=2)
    assert X.next_send(other, "i", "control", "author", 3) == {"action": "UNSCORED", "code": "SECOND_UNKNOWN"}
    done = X.Ledger(tmp_path / "d")
    write_chain(done, 1, "QUIESCENT")
    assert X.next_send(done, "i", "control", "author", 1) == {"action": "DONE"}  # never resampled


def test_role_totals_mapping_golden(tmp_path):
    ledger = X.Ledger(tmp_path)
    write_chain(ledger, 1, "QUIESCENT")
    write_chain(ledger, 2, "UNKNOWN")
    write_chain(ledger, 3, "QUIESCENT", usage=False)
    ledger.write("i", "control", "author", 4, "REFUSED", X.refusal_record(
        item="i", arm="control", role="author", n=4, code="COMPUTE_CONTEXT_DOES_NOT_FIT", reserved=False, retry_of=3,
        lifetime=1))
    ledger.write("i", "control", "author", None, "REFUSED", X.refusal_record(
        item="i", arm="control", role="author", n=None, code="AUTHORITY_UNAVAILABLE", reserved=False, retry_of=None,
        lifetime=1))
    totals = X.role_totals(ledger, ["i"], "control", "author")
    assert totals == {
        "requests": 5, "not_sent": 2, "sent_measured": 1, "sent_unknown": 1, "effect_unproven": 1,
        "input_tokens": 520, "output_tokens": 180, "reported_tokens": 700, "cached_tokens": 0, "cached_unreported": 0,
        "unknown_usage": 2, "unknown_charged_tokens": 3000, "unknown_unbounded": 0, "reserved_tokens": 4500,
        "charged_tokens": 700 + 1500 + 1500, "refusals": 2,
        "refusal_codes": {"AUTHORITY_UNAVAILABLE": 1, "COMPUTE_CONTEXT_DOES_NOT_FIT": 1},
        "pre_registration_refusals": 1, "notes_absent": 0, "note_refusals": 0, "note_transport_failures": 0}
    rows = [X.role_row(n, files) for n, files in ledger.files("i", "control", "author").items()]
    assert all(row["note_transport_failure"] is None and row["note_outcome"] == "NOT_APPLICABLE" for row in rows)
    assert [row["visit"] for row in rows if row["effect"] == "NOT_SENT"] == [4, None]


def test_publish_leftover_makes_the_ledger_incomplete(tmp_path):
    ledger = X.Ledger(tmp_path)
    write_chain(ledger)
    (tmp_path / "ledger/i/control/.publish-abc").write_bytes(b"")
    with pytest.raises(Refused) as exc:
        ledger.files("i", "control", "author")
    assert exc.value.code == "LEDGER_INCOMPLETE"


def test_body_digest_is_the_transformed_digest():
    record = reserved()
    assert record["body_sha256"] == digest({"model": "m", "max_tokens": 1000, "messages": []})
    assert record["reserved_tokens"] == 1500 and record["provider_instance_sha256"] == digest(INSTANCE)
