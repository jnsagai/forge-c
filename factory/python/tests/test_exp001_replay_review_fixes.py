"""EXP-001 driver review (2026-12-20) A1-A12: each test is a reviewer probe inverted to assert the fixed behaviour.
Every test here fails on 14dbd65d and passes after the fix that names it."""
from __future__ import annotations

import json

from forge_factory.afo import exp001_replay as X


def _refusal(ledger, item, arm, role, n, code, reserved=False):
    ledger.write(item, arm, role, n, "REFUSED", X.refusal_record(item=item, arm=arm, role=role, n=n, code=code,
                                                                  reserved=reserved, retry_of=None, lifetime=1))


# A1 (probe p1): EXP-D24 scoring refusals are terminal, each with its contract outcome


def test_a1_scoring_refusals_are_terminal_and_never_resent(tmp_path):
    ledger = X.Ledger(tmp_path)
    expected = {"INSPECTOR_CONTEXT_DOES_NOT_FIT": "NOT_ACCEPTED", "RECONSTRUCTION_FAILED": "RECONSTRUCTION_FAILED"}
    for code, action in expected.items():
        item = code.lower()
        _refusal(ledger, item, "control", "inspector", 1, code)
        assert X.next_send(ledger, item, "control", "inspector", 1) == {"action": action, "code": code, "n": 1}
    # an ordinary pre-send refusal before a scoring refusal still ends at the scoring refusal
    _refusal(ledger, "mixed", "variant", "author", 1, "COMPUTE_WORKER_RECEIPT_CHANGED")
    assert X.next_send(ledger, "mixed", "variant", "author", 1)["action"] == "SEND"
    _refusal(ledger, "mixed", "variant", "author", 2, "RECONSTRUCTION_FAILED")
    assert X.next_send(ledger, "mixed", "variant", "author", 1)["action"] == "RECONSTRUCTION_FAILED"


def test_a1_scoring_codes_combine_as_the_contract_counts_them():
    assert X.combine("VALID", "FAIL", "INSPECTOR_CONTEXT_DOES_NOT_FIT") == {
        "accepted": False, "scored": True, "code": "INSPECTOR_CONTEXT_DOES_NOT_FIT"}
    assert X.combine("VALID", None, "INSPECTOR_CONTEXT_DOES_NOT_FIT")["scored"] is True
    failed = X.combine("VALID", None, "RECONSTRUCTION_FAILED")
    assert failed == {"accepted": None, "scored": False, "code": "RECONSTRUCTION_FAILED",
                      "reconstruction_failed": True}
    # rule 1(a): sampled = scored + UNSCORED + RECONSTRUCTION_FAILED, and the last is not UNSCORED
    assert X.combine("UNSCORED", None, "SECOND_UNKNOWN").get("reconstruction_failed") is None
