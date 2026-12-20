"""EXP-001 section 3 on the driver side: the Inspector verdict (EXP-D15), the fit rule (EXP-D24), the selected
row, the combination and the H9 item-block locator. The G gate and R1 run in the Rp harness
(`test_exp001_replay_rebuild.py`). Model-free."""
from __future__ import annotations

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused

ROWS = [{"id": f"IQ-{i:02d}", "status": "PASS"} for i in range(1, 13)]


@pytest.mark.parametrize("finish,parse,errors,rows,verdict", [
    ("stop", True, [], ROWS, ("PASS", None)),
    ("stop", True, [], ROWS[:11] + [{"id": "IQ-12", "status": "JUSTIFIED"}], ("PASS", None)),
    ("stop", True, [], ROWS[:11] + [{"id": "IQ-12", "status": "FINDING"}], ("FAIL", "INSPECTOR_FINDING")),
    ("stop", True, ["IQ-03:missing"], ROWS, ("FAIL", "INSPECTOR_VERIFY_FAILED")),
    ("stop", False, [], [], ("FAIL", "INSPECTOR_VERIFY_FAILED")),
    ("stop", True, [], ROWS[:11], ("FAIL", "INSPECTOR_VERIFY_FAILED")),
    ("length", True, [], ROWS, ("UNSCORED", "INSPECTOR_TRUNCATED")),
])
def test_inspector_verdicts(finish, parse, errors, rows, verdict):
    assert X.inspector_verdict(finish, parse, errors, rows) == verdict


def test_inspector_fit_boundary():
    assert X.inspector_fits(32768 - 16 - 6500)
    assert not X.inspector_fits(32768 - 16 - 6499)


def test_selected_row_and_combination():
    seed = b"n" * 32
    rows = [{"statement": "a"}, {"statement": "b"}, {"statement": "c"}]
    chosen = X.select_row(seed, rows)
    assert chosen == X.select_row(seed, list(reversed(rows))) and X.select_row(seed, []) is None
    assert X.combine("VALID", "PASS") == {"accepted": True, "scored": True, "code": None}
    assert X.combine("REVISE", None)["accepted"] is False
    assert X.combine("VALID", "FAIL", "NO_RENDERED_ROW")["accepted"] is False
    assert X.combine("VALID", "UNSCORED", "INSPECTOR_TRUNCATED")["scored"] is False


def test_h9_item_block_locator():
    sha = "0" * 12  # the packet label carries sha256[:12] (lrtx/structured.py:379)
    one = f"TASK\nSOURCE E01 (sha256 {sha}):\npath/a\ntext\nSOURCE E02 (sha256 {sha}):\nUSPEC-1\n{{\"x\": 1}}\n"
    assert X.item_block(one, "USPEC-1") == '{"x": 1}'
    for content, count in ((f"SOURCE E01 (sha256 {sha}):\nother\n", 0),
                           (one + f"SOURCE E03 (sha256 {sha}):\nUSPEC-1\n{{}}\n", 2)):
        with pytest.raises(Refused) as exc:
            X.item_block(content, "USPEC-1")
        assert exc.value.code == "INSPECTION_UNREBUILDABLE" and exc.value.detail == f"{count} blocks"
    menu = one + 'SOURCE exact-excerpt-menu-by-criterion (sha256 ' + sha + '):\n{"IQ-01": {}}\n'
    assert X.item_block(menu, "USPEC-1") == '{"x": 1}'  # a guided packet's menu source ends the item block
    with pytest.raises(Refused):  # a full 64-digit label is not the packet format
        X.item_block(one.replace(sha, "0" * 64), "USPEC-1")
