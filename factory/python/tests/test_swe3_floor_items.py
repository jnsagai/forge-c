from forge_factory.common import sha256_file
from forge_factory.lrtx import swe3_floor
from forge_factory.lrtx import swe3_floor_items as floor
from forge_factory.lrtx.swe3_tasks import identity, save


def test_review_counts_distinct_complete_uspecs_including_findings_and_visible_partial_checks(tmp_path, monkeypatch):
    root = tmp_path
    order = {"order_sha256": "order", "criteria_sha256": "criteria", "input_receipt": "source", "roles": {"inspector": "qwen"}}
    ids = ["USPEC-HAL-10-01001", "USPEC-HAL-10-01002"]
    catalog = {"items": {spec: {} for spec in ids}}
    save(root / "catalog", catalog)
    manifest = {"files": {floor.CATALOG: sha256_file(root / "catalog")}, "criteria": "criteria", "source": "source"}
    baseline = identity(manifest)
    base = root / "baselines" / baseline
    save(base / floor.CATALOG, catalog)
    save(base / "baseline.json", {**manifest, "baseline": baseline})
    evidence = {"baseline": baseline}
    save(root / "stages/verification.json", {"stage": "verification", "order": "order", "evidence": evidence, "sha256": identity(evidence)})
    monkeypatch.setattr(floor, "item_checks", lambda _: {"IQ-01", "IQ-02"})

    def receipt(spec, checks, suffix="", role="swe3-inspector", folder="tasks"):
        task = f"inspect-{spec}-1{suffix}"
        rec = {"task": task, "role": role, "model": "qwen", "key": identity(task), "answer": {k: {"status": v} for k, v in checks.items()}}
        save(root / folder / task / (rec["key"] + ".json"), {**rec, "receipt_sha256": identity(rec)})

    receipt(ids[0], {"IQ-01": "PASS", "IQ-02": "FINDING"})
    receipt(ids[0], {"IQ-02": "FINDING"}, "-IQ-02")
    receipt(ids[1], {"IQ-01": "JUSTIFIED"}, "-retained")
    receipt(ids[1], {"IQ-02": "PASS"}, "-IQ-02", role="swe3-author")
    receipt(ids[1], {"IQ-02": "PASS"}, folder="unverified-tasks")
    receipt("USPEC-LL-88-00999", {"IQ-01": "PASS", "IQ-02": "PASS"})
    active = {"task": f"cite-inspect-{ids[1]}-1-IQ-02"}
    bar = floor.item_review_bar(root, order, True, active)
    assert (bar["done"], bar["total"], bar["unit"]) == (1, 2, "unit specifications reviewed")
    assert bar["sub"] == ids[1] + " · 1/2 checks judged"
    assert floor.current_item_checks(root, order, ids[1], active) == (1, 2)
    assert floor.current_item_checks(root, order, ids[0], active) is None
    assert floor.item_review_bar(root, order, True, {"task": f"cite-inspect-{ids[1]}-1-citations"}) == bar
    receipt(ids[1], {"IQ-02": "FINDING"}, "-IQ-02")
    assert floor.item_review_bar(root, order, True, {"task": "inspect-whole-1"}) == {
        "kind": "measured", "done": 2, "total": 2, "unit": "unit specifications reviewed",
        "running": True, "sub": "Inspecting whole",
    }
    # Rework shares the task store. Its new judgment belongs to a different baseline.
    initial = {spec: {key: {"scope": spec, "check": key, "status": "FINDING", "receipt": identity(spec + key)}
                      for key in ("IQ-01", "IQ-02")} for spec in ids}
    sealed = {"baseline": baseline, "verdicts": {"items": initial}}
    save(root / "stages/independent_review.json",
         {"stage": "independent_review", "order": "order", "evidence": sealed, "sha256": identity(sealed)})
    receipt(ids[0], {"IQ-02": "PASS"}, "-IQ-02")
    assert floor.item_review_bar(root, order, False, {}) == {
        "kind": "measured", "done": 2, "total": 2, "unit": "unit specifications reviewed", "running": False,
    }


def test_authoring_uses_known_item_count_and_only_sets_total_after_the_stage_is_sealed(tmp_path):
    order = {"order_sha256": "order", "roles": {"author": "ornith"}, "units": [{"operations": [{"operation": "Init"}, {"operation": "Stop"}]}]}
    rec = {"task": "spec-Init", "key": identity("Init"), "role": "swe3-author", "model": "ornith", "answer": {"items": [{}, {}, {}]}}
    save(tmp_path / "tasks/spec-Init" / (rec["key"] + ".json"), {**rec, "receipt_sha256": identity(rec)})
    live = floor.authored_bar(tmp_path, order, True, {})
    assert live["kind"] == "step" and live["activity"] == "3 unit specifications authored · 1/2 operations specified"
    evidence = {"Init": rec, "Stop": {"answer": {"items": [{}]}}}
    save(tmp_path / "stages/specification.json", {"stage": "specification", "order": "order", "evidence": evidence, "sha256": identity(evidence)})
    assert floor.authored_bar(tmp_path, order, False, {}) == {
        "kind": "measured", "done": 4, "total": 4, "unit": "unit specifications authored", "running": False,
    }


def test_staged_authoring_shows_current_proposal_entry_without_counting_it_as_reviewed(tmp_path):
    root = tmp_path / "WO-TIM" / "detailed-design"
    order = {"work_order": "WO-TIM", "phase": "SWE.3", "through": "specification", "staged_review_version": 1,
             "roles": {"author": "ornith", "inspector": "qwen"}, "units": [{"id": "SWU-HAL-10"}],
             "progress_steps": [{"id": "specification", "name": "Author and inspect USPECs", "unit": "USPEC"}]}
    save(root / "order.json", {**order, "order_sha256": identity(order)})
    status = {"work_order": "WO-TIM", "stage": "specification", "state": "RUNNING", "operation": "HAL_TIM_Base_DeInit",
              "authored": 7, "reviewed": 6, "approved": 5, "findings": 1, "at": "2026-12-12T10:00:00Z"}
    save(root / "status.json", status)
    task = "propose-uspec-HAL_TIM_Base_DeInit"
    proposal = {"task": task, "role": "swe3-author", "model": "ornith", "key": identity(task), "answer": {"items": [{}, {}, {}]}}
    save(root / "tasks" / task / (proposal["key"] + ".json"), {**proposal, "receipt_sha256": identity(proposal)})
    active = {"task": "amend-uspec-HAL_TIM_Base_DeInit-2", "role": "swe3-author", "model": "ornith",
              "at": "2026-12-12T10:00:01Z"}
    save(root / "activity.json", active)
    cell = swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"][0]
    assert cell["counters"] == [["Unit specification sets reviewed", "0/1"], ["Draft USPEC being corrected", "2 of 3"]]
    assert (cell["bar"]["done"], cell["bar"]["total"]) == (6, 7)
    assert not floor.current_draft_entry(root, order, "HAL_TIM_Base_Init", active)
    assert not floor.current_draft_entry(root, order, "HAL_TIM_Base_DeInit", {**active, "model": "qwen"})
    assert not floor.current_draft_entry(root, order, "HAL_TIM_Base_DeInit", {**active, "task": active["task"][:-1] + "4"})
    save(root / "activity.json", {**active, "task": "bind-uspec-form-HAL_TIM_Base_DeInit-2"})
    assert swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"][0]["counters"] == cell["counters"]
    save(root / "activity.json", {**active, "at": "2026-12-12T09:59:59Z"})
    assert swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"][0]["counters"] == [["Unit specification sets reviewed", "0/1"]]


def test_staged_specification_set_counts_independent_criteria_and_defers_configuration(tmp_path, monkeypatch):
    root = tmp_path / "WO-TIM" / "detailed-design"
    order = {"work_order": "WO-TIM", "phase": "SWE.3", "through": "specification", "staged_review_version": 1,
             "criteria_sha256": "profile", "roles": {"author": "ornith", "inspector": "qwen"},
             "units": [{"id": "SWU-HAL-10"}],
             "progress_steps": [{"id": "specification", "name": "Author and inspect USPECs", "unit": "USPEC"}]}
    save(root / "order.json", {**order, "order_sha256": identity(order)})
    status = {"work_order": "WO-TIM", "stage": "specification", "state": "RUNNING", "unit": "SWU-HAL-10",
              "review_scope": "Specification set", "authored": 7, "reviewed": 7, "approved": 7, "findings": 0,
              "at": "2026-12-12T10:00:00Z"}
    save(root / "status.json", status)
    monkeypatch.setattr(floor, "item_checks", lambda key, level: {"SQ-01", "SQ-05", floor.STAGED_SET_DEFERRED_CHECK})
    for suffix, key, role in (("-21-retained", "SQ-01", "swe3-inspector"),
                              ("-21-SQ-05", "SQ-05", "swe3-author"),
                              ("-30", floor.STAGED_SET_DEFERRED_CHECK, "swe3-inspector")):
        task = f"inspect-SWU-HAL-10-set{suffix}"
        rec = {"task": task, "role": role, "model": "qwen", "key": identity(task), "answer": {key: {"status": "FINDING"}}}
        save(root / "tasks" / task / (rec["key"] + ".json"), {**rec, "receipt_sha256": identity(rec)})
    save(root / "activity.json", {"task": "cite-inspect-SWU-HAL-10-set-21-citations", "role": "swe3-inspector", "model": "qwen",
                                  "at": "2026-12-12T10:00:01Z"})
    assert swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"][0]["counters"] == [
        ["Unit specification sets reviewed", "0/1"], ["Current USPEC set checks judged", "1/2"],
    ]


def test_staged_diagram_progress_counts_rendered_views_separately_from_independent_review(tmp_path):
    root = tmp_path / "WO-TIM" / "detailed-design"
    unit = "SWU-HAL-10"
    order = {"work_order": "WO-TIM", "phase": "SWE.3", "through": "dynamic_design", "staged_review_version": 1,
             "roles": {"author": "ornith", "inspector": "qwen"}, "units": [{"id": unit}],
             "progress_steps": [{"id": "detailed_design", "name": "Design operation contracts", "unit": "contract"},
                                {"id": "specification", "name": "Author and inspect USPECs", "unit": "USPEC"},
                                {"id": "dynamic_design", "name": "Verify dynamic PlantUML", "unit": "view"}]}
    order_id = identity(order)
    save(root / "order.json", {**order, "order_sha256": order_id})
    allocation = {"answer": {"units": [{"id": unit, "needs_activity": True, "needs_state": True}]}}
    save(root / "stages/decomposition.json", {"stage": "decomposition", "order": order_id,
                                             "evidence": allocation, "sha256": identity(allocation)})
    save(root / "status.json", {"work_order": "WO-TIM", "stage": "dynamic_design", "state": "RUNNING",
                                "unit": unit, "view": "activity", "completed": 0, "total": 4})
    save(root / "floor-progress.json", {"detailed_design": {"completed": 4, "total": 4, "state": "RUNNING"}})
    save(root / "stages" / f"unit-{unit}-specification-review.json", {"scope": unit})
    for kind, actor, model in (("sequence", "swe3-author", "ornith"), ("activity", "swe3-inspector", "qwen")):
        task = f"view-{unit}-{kind}"
        rec = {"task": task, "role": actor, "model": model, "key": identity(task), "answer": {}}
        save(root / "tasks" / task / (rec["key"] + ".json"), {**rec, "receipt_sha256": identity(rec)})
    contracts, specifications, cell = swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"]
    assert contracts["state"] == "done"
    assert specifications["state"] == "done"
    assert (cell["bar"]["done"], cell["bar"]["total"]) == (0, 4)
    assert cell["counters"] == [["Current unit views rendered", "1/3"]]
    save(root / "activity.json", {"task": f"inspect-{unit}-51", "role": "swe3-inspector", "attempt": 1})
    assert swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"][2]["job"] == f"{unit} · Independent view review · attempt 1"
    save(root / "status.json", {"work_order": "WO-TIM", "stage": "detailed_design", "state": "STAGE_COMPLETE",
                                "completed": 4, "total": 4})
    save(root / "floor-progress.json", {"dynamic_design": {"completed": 4, "total": 4, "state": "RUNNING"}})
    assert swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"][2]["state"] == "done"


def test_staged_final_review_shows_active_method_checks_before_unit_review_completes(tmp_path, monkeypatch):
    root = tmp_path / "WO-TIM" / "detailed-design"
    unit = "SWU-HAL-10"
    order = {"work_order": "WO-TIM", "phase": "SWE.3", "through": "independent_review", "staged_review_version": 1,
             "criteria_sha256": "profile", "roles": {"author": "ornith", "inspector": "qwen"},
             "progress_steps": [{"id": "independent_review", "name": "Inspect implementation and consistency", "unit": "check"}]}
    save(root / "order.json", {**order, "order_sha256": identity(order)})
    save(root / "status.json", {"work_order": "WO-TIM", "stage": "independent_review", "state": "RUNNING",
                                "unit": unit, "review_scope": "ASIL B methods", "final_checks": True, "completed": 0, "total": 81})
    monkeypatch.setattr(floor, "method_checks", lambda digest: {"ISO6-T05-1A", "ISO6-8.4.5-F"})
    task = f"inspect-{unit}-methods-1-retained"
    rec = {"task": task, "role": "swe3-inspector", "model": "qwen", "key": identity(task),
           "answer": {"ISO6-T05-1A": {"status": "JUSTIFIED"}}}
    save(root / "tasks" / task / (rec["key"] + ".json"), {**rec, "receipt_sha256": identity(rec)})
    save(root / "activity.json", {"task": f"cite-inspect-{unit}-methods-16-ISO6-8.4.5-F", "role": "swe3-inspector"})
    cell = swe3_floor.view(root, 0, "WO-TIM")["swe3_cells"][0]
    assert (cell["bar"]["done"], cell["bar"]["total"]) == (0, 81)
    assert cell["counters"] == [["Current unit ASIL B checks judged", "1/2"]]


def test_rework_bar_tracks_only_independently_accepted_finding_closures(tmp_path):
    root = tmp_path / "WO-SPI" / "detailed-design"
    order = {"work_order": "WO-SPI", "module": "spi", "roles": {"inspector": "qwen"},
             "phase": "SWE.3", "through": "rework", "progress_steps": [
        {"id": "rework", "name": "Rework individual findings", "unit": "Finding with independent closure evidence"},
    ]}
    order_id = identity(order)
    save(root / "order.json", {**order, "order_sha256": order_id})
    a, b = "items/USPEC-LL-13-02001/IQ-02", "whole/whole/S3-WH-01"
    verdicts = {
        "items": {"USPEC-LL-13-02001": {"IQ-02": {"status": "FINDING"}, "IQ-01": {"status": "PASS"}}},
        "whole": {"S3-WH-01": {"status": "FINDING"}},
    }
    initial = {"baseline": "frozen-baseline", "verdicts": verdicts}
    initial_id = identity(initial)
    save(root / "stages/independent_review.json", {"stage": "independent_review", "order": order_id,
                                                 "sha256": initial_id, "evidence": initial})
    # While an attempt is inspected, the stage publishes operation progress in these fields.
    save(root / "status.json", {"work_order": "WO-SPI", "stage": "rework", "state": "RUNNING",
                                "completed": 3, "total": 4, "attempt": 1, "activity": "independent_review",
                                "finding": a, "at": "2026-12-12T10:00:00Z"})

    def bar():
        return swe3_floor.view(root, 0, "WO-SPI")["swe3_cells"][0]["bar"]

    assert bar() == {"kind": "measured", "done": 0, "total": 2, "unit": "findings closed",
                     "running": True, "sub": "Independent reinspection · attempt 1"}
    activity = {"task": "cite-inspect-SWU-LL-13-1-S3-DD-04", "role": "swe3-inspector", "model": "qwen"}
    save(root / "activity.json", {**activity, "at": "2026-12-12T09:59:59Z"})
    assert bar()["sub"] == "Independent reinspection · attempt 1"
    save(root / "activity.json", {**activity, "at": "2026-12-12T10:00:01Z"})
    assert bar()["sub"] == "Inspector verifying evidence citations · attempt 1"
    assert swe3_floor.view(root, 0, "WO-SPI")["swe3_cells"][0]["job"] == a
    assert (bar()["done"], bar()["total"]) == (0, 2)
    ledger = {"order": order_id, "initial": initial_id, "history": [
        {"closed": [a], "accepted": True, "introduced": []},
        {"closed": [b], "accepted": False, "introduced": []},
    ]}
    save(root / "rework-progress.json", {**ledger, "seal": identity(ledger)})
    assert (bar()["done"], bar()["total"]) == (1, 2)
    save(root / "rework-progress.json", {**ledger, "seal": "unverified"})
    assert bar()["activity"] == "Finding count unavailable"
