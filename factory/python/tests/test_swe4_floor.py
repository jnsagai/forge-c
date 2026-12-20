"""The staged SWE.4 floor only credits current, content-addressed evidence."""

import pytest
from forge_factory.common import sha256_file
from forge_factory.lrtx import floor_api, swe4_floor
from forge_factory.lrtx.swe2_acceptance import identity, write
from test_factory_floor import NOW, _iso, _order

NAMES = (
    "Prepare verification", "Verification strategy", "Design test specifications", "Inspect test specifications",
    "Implement unit tests", "Inspect unit tests", "Execute unit tests", "Static verification", "Coverage closure",
    "Final unit verification",
)


def save(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    write(path, doc)
    return path


def staged_order(root, wo="WO-STAGED-SWE4"):
    directory = root / "workorders" / wo / "unit-verification"
    (directory.parent / "workspace").mkdir(parents=True)
    scope = ["UT-001", "UT-002", "UT-003"]
    stages = [{"id": stage, "name": name, "unit": "test cases", "scope_ids": scope if 2 <= i <= 6 else ["module"]}
              for i, (stage, name) in enumerate(zip(swe4_floor.STAGES, NAMES, strict=True))]
    stages[-1].update(unit="unit verification scopes", scope_ids=["SWU-HAL-01", "SWU-LL-01", "module"])
    body = {"schema": swe4_floor.ORDER_SCHEMA, "work_order": wo, "created_at": _iso(NOW - 60),
            "title": "SPI staged SWE.4", "stages": stages}
    order = {**body, "order_sha256": identity(body)}
    save(directory / "order.json", order)
    return directory, order


def status(directory, admitted, stage, state="RUNNING", **fields):
    save(directory / "status.json", {"schema": swe4_floor.STATUS_SCHEMA, "work_order": admitted["work_order"],
                                    "stage": stage, "state": state, "order": admitted["order_sha256"],
                                    "at": _iso(NOW), **fields})


def receipt(directory, order, stage, scope, verdict="PASS", **fields):
    evidence = save(directory / "artifacts" / stage / (scope + ".json"), {"result": verdict, **fields})
    body = {"schema": swe4_floor.RECEIPT_SCHEMA, "order": order["order_sha256"], "stage": stage, "scope": scope,
            "status": verdict, "evidence": str(evidence.relative_to(directory)), "evidence_sha256": sha256_file(evidence)}
    path = save(directory / "evidence" / stage / (scope + ".json"), {**body, "receipt_sha256": identity(body)})
    return path, evidence


def fill(directory, order):
    for stage in order["stages"]:
        for scope in stage["scope_ids"]:
            receipt(directory, order, stage["id"], scope)


def cells(directory, order):
    return {cell["id"]: cell for cell in swe4_floor.view(directory, 0, order["work_order"])["swe4_cells"]}


def test_stage_counts_are_fixed_and_independent_of_attempts_and_missing_evidence(tmp_path):
    directory, order = staged_order(tmp_path)
    status(directory, order, "specification_review", reworks=1, scope="UT-003")
    receipt(directory, order, "prepare", "module")
    receipt(directory, order, "specification_review", "UT-001")
    receipt(directory, order, "specification_review", "UT-002", "FAIL")
    receipt(directory, order, "specification_review", "UT-004")  # unrelated scope is ignored
    board = cells(directory, order)
    assert [cell["name"] for cell in board.values()] == list(NAMES)
    assert board["swe4-prepare"]["state"] == "done"
    review = board["swe4-specification_review"]
    assert review["state"] == "rework" and review["current"] and review["job"] == "UT-003"
    assert review["bar"] == {"kind": "measured", "done": 1, "total": 3, "unit": "test cases", "running": True}
    assert dict(review["counters"]) == {"Judged": "2/3", "Passed": 1, "Failed": 1, "Blocked": 0, "Reworks": 1}
    assert board["swe4-implementation"]["bar"]["done"] == 0
    receipt(directory, order, "specification_review", "UT-002")
    assert cells(directory, order)["swe4-specification_review"]["bar"]["done"] == 2


@pytest.mark.parametrize("corruption", ["receipt", "evidence", "missing", "wrong_order", "wrong_scope", "escape", "symlink"])
def test_only_valid_current_receipts_receive_credit(tmp_path, corruption):
    directory, order = staged_order(tmp_path)
    status(directory, order, "execution")
    path, artifact = receipt(directory, order, "execution", "UT-001")
    if corruption == "receipt":
        doc = swe4_floor.read(path)
        save(path, {**doc, "status": "FAIL"})
    elif corruption == "evidence":
        save(artifact, {"result": "changed"})
    elif corruption == "missing":
        artifact.unlink()
    else:
        doc = swe4_floor.read(path)
        body = {k: v for k, v in doc.items() if k != "receipt_sha256"}
        if corruption == "wrong_order":
            body["order"] = "foreign"
        elif corruption == "wrong_scope":
            body["scope"] = "UT-999"
        elif corruption == "escape":
            outside = save(directory.parent / "foreign.json", {"result": "PASS"})
            body.update(evidence="../foreign.json", evidence_sha256=sha256_file(outside))
        elif corruption == "symlink":
            artifact.rename(artifact.with_suffix(".old"))
            artifact.symlink_to(artifact.with_suffix(".old"))
        save(path, {**body, "receipt_sha256": identity(body)})
    cell = cells(directory, order)["swe4-execution"]
    assert cell["bar"]["done"] == 0 and dict(cell["counters"])["Evidence unavailable"] == 1
    assert dict(cell["counters"])["Judged"] == "0/3"


def test_terminal_state_requires_all_current_receipts(tmp_path, monkeypatch):
    approved = None
    monkeypatch.setattr(swe4_floor, "final_handoff", lambda _: approved)
    directory, order = staged_order(tmp_path)
    status(directory, order, "final_verification")
    fill(directory, order)
    row = swe4_floor.view(directory, 0, None)
    assert row["state"] == "RUNNING" and not row["phases"]["SWE.4"]["passed"]
    assert row["swe4_cells"][-1]["state"] == "working"
    status(directory, order, "final_verification", "PASS", reworks=0)
    assert swe4_floor.view(directory, 0, None)["state"] == "STOPPED"
    approved = {"status": "PASS"}
    row = swe4_floor.view(directory, 0, None)
    assert row["state"] == "DONE" and row["phases"]["SWE.4"]["passed"]
    assert all(c["state"] == "done" for c in row["swe4_cells"])
    (directory / "artifacts/execution/UT-002.json").unlink()
    row = swe4_floor.view(directory, 0, None)
    assert row["state"] == "STOPPED" and not row["phases"]["SWE.4"]["passed"]
    assert row["swe4_cells"][-1]["why"] == "Final acceptance evidence unavailable or incomplete"


def test_open_findings_requires_explicit_passing_disposition(tmp_path, monkeypatch):
    approved = {"status": "PASS"}
    monkeypatch.setattr(swe4_floor, "final_handoff", lambda _: approved)
    directory, order = staged_order(tmp_path)
    fill(directory, order)
    status(directory, order, "final_verification", "PASS_WITH_OPEN_FINDINGS")
    assert swe4_floor.view(directory, 0, None)["state"] == "STOPPED"
    approved = {"status": "PASS_WITH_OPEN_FINDINGS", "open_findings": ["FINDING-001"]}
    row = swe4_floor.view(directory, 0, None)
    assert row["state"] == "DONE"
    assert dict(row["swe4_cells"][-1]["counters"])["Open findings"] == 1
    receipt(directory, order, "static_verification", "module", "FAIL")
    assert swe4_floor.view(directory, 0, None)["state"] == "STOPPED"


def test_bad_order_or_status_never_produces_credited_cells(tmp_path):
    directory, order = staged_order(tmp_path)
    status(directory, order, "prepare", order="foreign")
    with pytest.raises(ValueError, match="SWE4_FLOOR_UNBOUND_STATUS"):
        swe4_floor.view(directory, 0, None)
    save(directory / "order.json", {**order, "title": "Changed"})
    with pytest.raises(ValueError, match="SWE4_FLOOR_UNBOUND_ORDER"):
        swe4_floor.view(directory, 0, None)


def test_floor_routes_staged_and_legacy_orders_separately_and_supports_old_focus(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    directory, order = staged_order(tmp_path)
    status(directory, order, "prepare")
    receipt(directory, order, "prepare", "module")
    # The workspace can also have historical legacy marks, without creating a duplicate row.
    legacy = _order(tmp_path, "WO-LEGACY-SWE4", [], package=False, stop_after="SWE.4", visit="SWE.4")
    manifest = legacy / ".forge-run/manifest.json"
    save(directory.parent / "workspace/.forge-run/manifest.json", swe4_floor.read(manifest))
    feed = floor_api.floor(now=NOW, since=NOW - 86400, focus=order["work_order"])
    hall = next(h for h in feed["halls"] if h["id"] == "SWE.4")
    assert hall["state"] == "working" and len(hall["cells"]) == 10
    assert feed["focus"]["wo"] == order["work_order"]
    assert [x["wo"] for x in feed["orders"]].count(order["work_order"]) == 1
    feed = floor_api.floor(now=NOW, since=NOW - 86400, focus="WO-LEGACY-SWE4")
    hall = next(h for h in feed["halls"] if h["id"] == "SWE.4")
    assert any(c["id"] == "author" for c in hall["cells"])
    old = floor_api.floor(now=NOW + 86400, since=NOW + 1, focus=order["work_order"])
    assert old["focus"]["wo"] == order["work_order"]
