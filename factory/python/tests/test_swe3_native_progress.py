import json
import os
import runpy
import sqlite3
import stat
from pathlib import Path

import pytest
from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import swe3_tasks as tasks


def test_native_stage_continues_only_after_fresh_validated_work_and_reuses_it_on_reentry(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detail", None
    runner.roles, runner.intake = {"inspector": "local"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {**kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2}})
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    calls = []

    def answer(packet, **kw):
        calls.append(packet["task"])
        return {"errors": [], "doc": {"status": "FINDING"}}

    def inspect(name):
        return runner.perform("inspector", name, "Inspect a frozen item.", [], tasks.obj(status=tasks.TEXT), lambda _: [])

    monkeypatch.setattr(tasks.structured, "call", answer)
    with tasks.native_batch(0):
        first = inspect("item-first")
        with pytest.raises(tasks.ContinueStage) as signal:
            inspect("item-second")
    assert str(signal.value) == first["receipt_sha256"]
    with tasks.native_batch(0):
        assert inspect("item-first") == first
        assert inspect("item-second")["answer"]["status"] == "FINDING"
    assert calls == ["item-first", "item-second"]


@pytest.mark.parametrize("role,improves,expected", [
    ("author", True, 5), ("author", False, 3), ("inspector", True, 3),
])
def test_author_validation_retries_only_with_proven_fix_progress(tmp_path, monkeypatch, role, improves, expected):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detail", None
    runner.roles, runner.intake = {role: "local"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    calls = []
    failures = [
        ["INVALID_FIELD_A:replace A", "INVALID_FIELD_B:remove B"],
        ["INVALID_FIELD_B:remove B"] if improves else ["INVALID_FIELD_A:replace A", "INVALID_FIELD_C:remove C"],
        ["INVALID_FIELD_A:replace A", "INVALID_FIELD_B:remove B"],
        ["INVALID_FIELD_B:remove B"],
        [],
    ]

    def answer(packet, **kw):
        index = len(calls)
        calls.append(packet)
        return {"errors": [], "doc": {"value": str(index)}}

    def work():
        return runner.perform(role, "same-item", "Work on this item.", [], tasks.obj(value=tasks.TEXT),
                              lambda doc: failures[int(doc["value"])])

    monkeypatch.setattr(tasks.structured, "call", answer)
    if expected == 5:
        receipt = work()
        assert receipt["answer"] == {"value": "4"}
        assert work() == receipt
        assert calls[2]["keep_fixed"] == {"findings": ["INVALID_FIELD_A:replace A"]}
        assert calls[3]["keep_fixed"] == calls[2]["keep_fixed"]
        assert calls[3]["previous"] == {"value": "1"}
        assert calls[3]["findings"] == ["INVALID_FIELD_B:remove B"]
        assert "retained draft" in calls[3]["criteria"][-1]
        details = sorted((runner.run / "tasks" / "same-item").glob("*.visit-*.json"))
        assert [tasks.read(p)["verified_progress"] for p in details] == [False, True, False, False, False]
        assert tasks.read(details[2])["retained_verified_draft"]
    else:
        with pytest.raises(ValueError, match="SWE3_TASK_REQUIRES_MAINTENANCE:same-item"):
            work()
        if role == "author":
            assert calls[2]["previous"] == {"value": "0"}
            assert calls[2]["findings"] == failures[0]
            draft, = (runner.run / "unverified-tasks" / "same-item").glob("*.json")
            assert tasks.checked_receipt(draft, draft.stem, seal="proposal_sha256")["answer"] == {"value": "0"}
        else:
            assert calls[2]["previous"] == {"value": "1"}
    assert len(calls) == expected
    assert all(packet["task"] == "same-item" for packet in calls)
    assert not calls[0]["criteria"]
    assert calls[1]["criteria"] == (list(tasks.AUTHOR_CORRECTION_CHECKLIST) if role == "author" else [])
    if role == "author" and not improves:
        older = tmp_path / "earlier-order"
        body = tasks.checked_receipt(draft, draft.stem, seal="proposal_sha256")
        body = {**{k: v for k, v in body.items() if k != "proposal_sha256"}, "answer": {"value": "3"}}
        tasks.save(older / draft.relative_to(runner.run), {**body, "proposal_sha256": tasks.identity(body)})
        monkeypatch.setattr(tasks, "previous_orders", lambda *_: iter((runner.run, older)))

        def finish_from_verified_progress(packet, **kwargs):
            assert packet["previous"] == {"value": "3"}
            assert packet["findings"] == ["INVALID_FIELD_B:remove B"]
            return {"errors": [], "doc": {"value": "4"}}

        monkeypatch.setattr(tasks.structured, "call", finish_from_verified_progress)
        assert work()["answer"] == {"value": "4"}


@pytest.mark.parametrize("progress", [False, True])
def test_native_author_yields_at_the_batch_deadline_and_retains_its_retry_budget(tmp_path, monkeypatch, progress):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detail", None
    runner.roles, runner.intake = {"author": "local"}, {}
    runner.context, runner.gateway = 4096, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    monkeypatch.setattr(tasks.time, "sleep", lambda seconds: None)
    first_issues = ["FIELD_A:correct A", "FIELD_B:correct B"]
    improved_issues = ["FIELD_B:correct B"]
    outcomes = ["first", None, "improved", "first", "improved", "improved"] if progress else [
        "first", None, "first", "first",
    ]
    calls = []

    def answer(packet, **kwargs):
        selected = outcomes[len(calls)]
        calls.append(packet)
        if selected is None:
            return {"errors": ["CALL_REFUSED:admission_wait_timeout"]}
        return {"errors": [], "doc": {"variant": selected}}

    monkeypatch.setattr(tasks.structured, "call", answer)
    for index in range(len(outcomes)):
        expected = tasks.ContinueStage if index < len(outcomes) - 1 else ValueError
        with tasks.native_batch(0), pytest.raises(expected):
            runner.perform("author", "contract", "Repair the contract.", [], tasks.obj(variant=tasks.TEXT),
                           lambda row: improved_issues if row["variant"] == "improved" else first_issues, reserve=32)
        assert len(calls) == index + 1
    paths = sorted((runner.run / "tasks" / "contract").glob("*.visit-*.json"))
    visits = [tasks.read(path) for path in paths]
    assert [visit["native_retry"]["remaining"] for visit in visits[:-1]] == (
        [2, 2, 3, 2, 1] if progress else [2, 2, 1]
    )
    assert visits[1]["result"] == "WAITING_FOR_GATEWAY"
    assert not any(len(path.stem) == 64 for path in (runner.run / "tasks" / "contract").glob("*.json"))
    # C2a.3b: ordinary notes carry none of the experimental identity fields.
    assert not any(field in visit for visit in visits
                   for field in ("native_job_id", "protected_visit", "native_registration_sha256", "receipt_sha256"))
    if progress:
        assert calls[3]["previous"] == calls[4]["previous"] == {"variant": "improved"}
        assert calls[3]["keep_fixed"] == calls[4]["keep_fixed"] == {"findings": ["FIELD_A:correct A"]}


def test_repair_brief_plan_and_prior_results_are_structured_author_evidence(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detail", None
    runner.roles, runner.intake = {"author": "ornith", "inspector": "qwen"}, {}
    runner.context, runner.gateway = 4096, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    calls = []

    def answer(packet, **kwargs):
        calls.append(packet)
        return {"errors": [], "doc": {"status": "complete"}}

    monkeypatch.setattr(tasks.structured, "call", answer)
    brief = {"item": "USPEC-HAL-02-02001", "recheck": ["IQ-05"]}
    plan = {"target": brief["item"], "action": "SPLIT_USPEC"}
    comparisons = [{"previous": "verified-baseline", "outcome": "neighboring approval regressed"}]
    stamp = {"finding": {"duplicated": "raw inspector record"}, "baseline": "verified-baseline",
             "repair_brief": brief, "plan": plan, "previous_comparisons": comparisons}
    for role in ("author", "inspector"):
        runner.perform(role, "verify-item-change", "Check the assigned work.", [], tasks.obj(status=tasks.TEXT),
                       lambda _: [], repair=stamp, reserve=32)

    sources = {entry["path"]: json.loads(entry["text"]) for entry in calls[0]["sources"]}
    assert sources == {"assigned-repair-brief": brief, "assigned-repair-plan": plan, "prior-repair-results": comparisons}
    assert "raw inspector record" not in repr(calls[0])
    assert calls[1]["sources"] == calls[1]["criteria"] == []


def test_external_gap_binds_both_native_events_and_preserves_partial_counts(tmp_path):
    control = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))
    prior = tmp_path / "WO-TEST"
    root = prior / "detailed-design"
    tasks.save(root / "order.json", {"work_order": prior.name, "input_receipt": "sealed"})
    tasks.save(root / "status.json", {"work_order": prior.name, "state": "RUNNING", "stage": "independent_review", "completed": 2})
    timed = {"run_id": "R", "id": "timeout", "node_id": "independent_review", "actor": {"system_kind": "watchdog"}, "properties": {"idle_seconds": 10}}
    failed = {"run_id": "R", "ts": "2026-01-01T00:00:00Z", "properties": {"failure": {"detail": {"message": 'stall watchdog: node "independent_review" had no activity for 10s'}}}}
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE run_events (run_id TEXT,seq INTEGER,event_name TEXT,event_json TEXT)")
        db.execute("INSERT INTO run_events VALUES ('R',1,'watchdog.timeout',?)", (json.dumps(timed),))
        assert control["native_watchdog"](db, "R") is None
        db.execute("INSERT INTO run_events VALUES ('R',2,'run.failed',?)", (json.dumps(failed),))
        fault = control["native_watchdog"](db, "R")
    for _ in range(2):
        control["record_native_gap"](prior, fault)
    assert tasks.read(root / "status.json")["completed"] == 2 and tasks.read(root / "status.json")["state"] == "BLOCKED"
    gap = tasks.read(root / "offline_gap.json")
    change = {"native_event": fault, "step": "independent_review", "fabro_run_id": "R", "issue": "SWE3_NATIVE_WATCHDOG"}
    assert control["matches_failure"](root, change, gap["reason"], fault)
    assert not control["matches_failure"](root, change, gap["reason"], {**fault, "id": "other-run"})


def test_legacy_watchdog_gap_and_blocked_status_are_synced(tmp_path, monkeypatch):
    control = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))
    prior = tmp_path / "WO-TEST"
    root = prior / "detailed-design"
    tasks.save(root / "order.json", {"work_order": prior.name, "input_receipt": "sealed"})
    tasks.save(root / "status.json", {"work_order": prior.name, "state": "RUNNING", "stage": "independent_review"})
    fault = {"run": "R", "step": "independent_review", "idle_seconds": 10, "id": "timeout", "at": "2026-01-01T00:00:00Z"}
    synced = []
    fsync = os.fsync

    def observe(fd):
        synced.append((os.fstat(fd).st_mode, os.readlink(f"/proc/self/fd/{fd}")))
        fsync(fd)

    monkeypatch.setattr(os, "fsync", observe)
    control["record_native_gap"](prior, fault)
    monkeypatch.setattr(os, "fsync", fsync)
    assert tasks.read(root / "status.json")["state"] == "BLOCKED"
    files = [path for mode, path in synced if stat.S_ISREG(mode) and Path(path).parent == root]
    assert len(files) == 2, synced
    assert any(stat.S_ISDIR(mode) and path == str(root) for mode, path in synced)


def test_native_stage_rejects_a_module_profile_substitution(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_module, swe3_order as orders, swe3_phase as phase

    tim = {"manifest": {"peripheral": "tim"}}
    spi = {"manifest": {"peripheral": "spi"}, "handoff": {"receipt_sha256": "sealed"}}
    body = {"through": "handoff", "criteria_sha256": "checklist", "source": str(tmp_path),
            "architecture": str(tmp_path), "input_receipt": "sealed", "module": "spi"}
    monkeypatch.setattr(phase, "open_sources", lambda *_: spi)
    monkeypatch.setattr(phase, "review_profile", lambda: {"sha256": "checklist"})

    for changed in (
        {**body, "module_rules_sha256": swe3_module.binding(tim)},
        {**body, "module": "tim", "module_rules_sha256": swe3_module.binding(spi)},
    ):
        monkeypatch.setattr(orders, "load_order", lambda _: changed)
        with pytest.raises(ValueError, match="SWE3_MODULE_RULES_CHANGED"):
            phase.stage(tmp_path, "intake")


@pytest.mark.parametrize("module", ["tim", "spi"])
def test_staged_order_preserves_unchanged_specification_ids_after_a_single_split(tmp_path, module):
    from forge_factory.lrtx import swe3_phase as phase
    from forge_factory.lrtx.swe3_workproducts import operation_items

    operation = f"HAL_{module.upper()}_Configure"
    unit = {"id": "SWU-HAL-01", "operations": [{"operation": operation, "scenario": "SC-CONFIGURE"}]}
    row, = unit["operations"]

    def receipt(labels):
        body = {"task": f"spec-{operation}", "key": tasks.identity(labels),
                "answer": {"items": [{"statement": label, "requirements": ["SWR-003"]} for label in labels]}}
        return {**body, "receipt_sha256": tasks.identity(body)}

    earlier = receipt(["clear fields during initialization", "select internal clock", "release the lock"])
    drafted = receipt(["clear selected fields", "clear the trigger selection", "select internal clock", "release the lock"])
    output = phase.preserve_specification_positions(tmp_path, drafted, earlier)
    old_items, new_items = (operation_items(unit, row, r, unit) for r in (earlier, output))
    assert new_items["USPEC-HAL-01-01002"] == old_items["USPEC-HAL-01-01002"]
    assert new_items["USPEC-HAL-01-01003"] == old_items["USPEC-HAL-01-01003"]
    assert new_items["USPEC-HAL-01-01004"]["statement"] == "clear the trigger selection"
    saved = tmp_path / "tasks" / output["task"] / (output["key"] + ".json")
    assert tasks.checked_receipt(saved, output["key"]) == output
    assert output["item_order_evidence"] == {
        "draft_receipt": drafted["receipt_sha256"],
        "previous_specification": earlier["receipt_sha256"],
    }

    for changed in (
        receipt(["clear selected fields", "clear the trigger selection", "select internal clock", "release the new lock"]),
        receipt(["clear selected fields", "clear the trigger selection", "release the lock", "select internal clock"]),
        receipt(["clear selected fields", "select internal clock", "clear the trigger selection", "release the lock"]),
    ):
        assert phase.preserve_specification_positions(tmp_path, changed, earlier) == changed


@pytest.mark.parametrize("module", ["tim", "spi"])
def test_staged_order_preserves_approved_only_when_clause_punctuation_is_the_only_change(tmp_path, monkeypatch, module):
    from forge_factory.lrtx import swe3_phase as phase

    operation = f"HAL_{module.upper()}_Configure"
    prefix = f"When the handle is valid, the {operation} function shall"
    fields = {"authority": "Verified source.", "oracle": "Observe the replacement value.", "requirements": ["SWR-003"]}
    earlier = {
        f"USPEC-HAL-01-0100{index}": {**fields, "statement": f"{prefix.replace('valid,', 'valid.,')} {action}."}
        for index, action in enumerate(("return HAL_OK", "update the handle", "release the lock"), 1)
    }
    checked = {
        "USPEC-HAL-01-01001": {"IQ-11": {"status": "PASS", "receipt": "independent-1"}},
        "USPEC-HAL-01-01002": {"IQ-11": {"status": "FINDING", "receipt": "independent-2"}},
        "USPEC-HAL-01-01003": {"IQ-11": {"status": "PASS", "receipt": "independent-3"}},
    }
    items = [
        {**original, "statement": original["statement"].replace(".,", ",")}
        for original in earlier.values()
    ]
    items[2]["oracle"] = "Read the replacement status."
    draft = {"answer": {"items": items}, "task": f"spec-{operation}", "receipt_sha256": "draft"}
    monkeypatch.setattr(phase.design, "operation_sources", lambda *_: {"code": None})

    result = phase.preserve_reviewed_specification_punctuation(tmp_path, {}, operation, draft, earlier, checked)
    assert result["answer"]["items"] == [earlier["USPEC-HAL-01-01001"], *items[1:]]
    assert result["retained_punctuation_evidence"] == {
        "draft_receipt": "draft", "approved_verdict_receipts": {"USPEC-HAL-01-01001": ["independent-1"]},
    }
    assert phase.preserve_reviewed_specification_punctuation(tmp_path, {}, operation, draft, earlier, {}) == draft
    monkeypatch.setattr(phase.design, "specification_behavior_issues", lambda *_: ["new deterministic issue"])
    assert phase.preserve_reviewed_specification_punctuation(tmp_path, {}, operation, draft, earlier, checked) == draft


@pytest.mark.parametrize("module", ["tim", "spi"])
def test_staged_order_checkpoints_each_units_work_and_publishes_separate_cells(tmp_path, monkeypatch, module):
    from types import SimpleNamespace

    from forge_factory.lrtx import swe3_floor as floor, swe3_order as orders, swe3_phase as phase, swe3_review as review
    from forge_factory.lrtx.swe3_handoff import review_profile

    work_order = f"WO-F014-SWE3-{module.upper()}M-QUAL-20261211-24"
    root = tmp_path / work_order / "detailed-design"
    units = [
        {"id": "SWU-HAL-10", "component": f"HAL_{module.upper()}", "operations": [
            {"operation": "Init", "scenario": "SC-INIT"}, {"operation": "DeInit", "scenario": "SC-DEINIT"},
        ]},
        {"id": "SWU-LL-13", "component": f"LL_{module.upper()}", "operations": [{"operation": "Enable", "scenario": "SC-ENABLE"}]},
    ]
    profile = review_profile()
    body = {
        "work_order": work_order, "phase": "SWE.3", "through": "handoff", "scope_count": 3,
        "staged_review_version": orders.STAGED_REVIEW_VERSION, "pilot_operations": ["Init", "DeInit", "Enable"],
        "units": units, "progress_steps": orders.staged_progress(profile["progress"]),
        "module": module, "display_title": orders.display_title(work_order, True, True, module=module),
    }
    order = {**body, "order_sha256": tasks.identity(body)}
    tasks.save(root / "order.json", order)
    tasks.save(root / "stages/decomposition.json", {"evidence": {"answer": {"units": [
        {"id": unit["id"], "needs_activity": index == 0, "needs_state": False} for index, unit in enumerate(units)
    ]}}})
    bundle = {
        "units": units, "functions": {op: {} for op in body["pilot_operations"]},
        "catalog": {op: {"path": f"{module}.c", "locator": op, "sha256": "source"} for op in body["pilot_operations"]},
        "handoff": {"design": {"interfaces": {}}},
    }
    calls = []
    interrupted_views = set()

    def author(operation, work):
        calls.append((work, operation))
        answer = {"items": [{"statement": operation, "requirements": [], "authority": "C", "oracle": "Observe."}]}
        return {"receipt_sha256": operation, "answer": answer}

    def view(_, unit, kind, contracts, **kwargs):
        calls.append((kind, unit["id"]))
        return {"answer": {"plantuml": "@startuml\n@enduml\n", "rationale": unit["id"]}}

    def item_review(_, unit, operation, record, items, *args, **kwargs):
        calls.append(("item review", operation))
        status = "FINDING" if operation == "DeInit" else "PASS"
        return {key: {"IQ-01": {"status": status}} for key in items}

    def set_review(_, unit, items, *args, **kwargs):
        calls.append(("set review", unit["id"]))
        return {"SQ-01": {"status": "PASS"}}

    def view_review(_, unit, allocation, data, *args, static):
        review_step = "static" if static else "dynamic"
        stage_name = review_step + "_design"
        if unit["id"] == "SWU-LL-13" and review_step not in interrupted_views:
            interrupted_views.add(review_step)
            raise tasks.ContinueStage(review_step)
        status = tasks.read(root / "status.json")
        assert status["stage"] == stage_name and status["unit"] == unit["id"]
        calls.append((review_step + " review", unit["id"]))
        return {"view": {"status": "PASS"}}

    monkeypatch.setattr(phase.design, "design_operation", lambda r, b, u, op: author(op, "contract"))
    monkeypatch.setattr(phase.design, "spec_operation", lambda r, b, u, op, receipt: author(op, "spec"))
    monkeypatch.setattr(phase.design, "inherited_reviewed_specs", lambda *a: {})
    monkeypatch.setattr(phase.design, "design_view", view)
    monkeypatch.setattr(review, "inspect_operation_items", item_review)
    monkeypatch.setattr(review, "inspect_specification_set", set_review)
    monkeypatch.setattr(review, "inspect_design_views", view_review)
    runner = SimpleNamespace(previous=None)

    for step, completed, total in (("static", 1, 4), ("dynamic", 2, 3)):
        with pytest.raises(tasks.ContinueStage, match=step):
            phase.staged_design(root, order, bundle, profile, runner)
        live = floor.view(root, 0, work_order)
        live_cells = {cell["id"]: cell for cell in live["swe3_cells"]}
        assert live_cells["swe3-specification"]["state"] == "done"
        active = live_cells[f"swe3-{step}_design"]
        assert active["state"] == "working"
        assert (active["bar"]["done"], active["bar"]["total"]) == (completed, total)

    result = phase.staged_design(root, order, bundle, profile, runner)
    assert calls.index(("item review", "DeInit")) < calls.index(("static", "SWU-HAL-10"))
    assert calls.index(("static review", "SWU-HAL-10")) < calls.index(("sequence", "SWU-HAL-10"))
    assert calls.index(("dynamic review", "SWU-HAL-10")) < calls.index(("contract", "Enable"))
    assert set(result["operations"]) == {"Init", "DeInit", "Enable"}
    assert len(result["views"]) == 7
    first_calls = calls.copy()
    assert phase.staged_design(root, order, bundle, profile, runner) == result
    assert calls == first_calls

    board = floor.view(root, 0, work_order)
    assert board["part"] == f"{module.upper()} SWE.3 · Qualification 24 · Staged unit review"
    cells = {cell["id"]: cell for cell in board["swe3_cells"]}
    assert cells["swe3-specification"]["bar"] == {
        "kind": "measured", "done": 3, "total": 3, "unit": "unit specifications reviewed",
        "running": False, "sub": "2 approved · 1 finding",
    }
    assert cells["swe3-specification"]["counters"] == [["Unit specification sets reviewed", "2/2"]]
    assert cells["swe3-static_design"]["bar"]["total"] == 4
    assert cells["swe3-dynamic_design"]["bar"]["total"] == 3
    assert cells["swe3-static_design"]["state"] == "done"
    seal = root / "stages/unit-SWU-HAL-10-specifications.json"
    tampered = tasks.read(seal)
    tampered["evidence"]["Init"]["answer"]["items"][0]["statement"] = "alien obligation"
    tasks.save(seal, tampered)
    with pytest.raises(ValueError, match="SWE3_UNIT_CHECKPOINT_CHANGED"):
        phase.staged_design(root, order, bundle, profile, runner)


@pytest.mark.parametrize("progress", [False, True])
def test_experimental_native_author_numbers_notes_order_locally_and_keeps_its_retry_budget(
        tmp_path, monkeypatch, progress):
    """C2a.3b: protected ordinal 1 on every call; notes stay order-local, immutable and resumable."""
    from forge_factory.afo import native_experiment_adapter, native_experiment_visit
    from forge_factory.afo.durable import digest

    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detail", None
    runner.roles, runner.intake = {"author": "local"}, {}
    runner.context, runner.gateway = 4096, "http://127.0.0.1"
    runner._native_entry = lambda: {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    monkeypatch.setattr(tasks.time, "sleep", lambda seconds: None)
    sent, saved = [], []

    def fake(ws, key, packet, request_id, **kw):
        sent.append({"job_id": "job-fixture", "visit": 1, "request_id": request_id, "task_key": key})
        return {"scope": sent[-1], "root": str(tmp_path)}

    monkeypatch.setattr(native_experiment_adapter, "prepare_sender", fake)
    save = tasks.save

    def recording(path, value):
        saved.append(str(path))
        return save(path, value)

    monkeypatch.setattr(tasks, "save", recording)
    first_issues = ["FIELD_A:correct A", "FIELD_B:correct B"]
    improved_issues = ["FIELD_B:correct B"]
    outcomes = ["first", None, "improved", "first", "improved", "improved"] if progress else [
        "first", None, "first", "first",
    ]
    calls = []

    def answer(packet, **kwargs):
        assert kwargs["native_visit"]["scope"] is sent[-1]
        selected = outcomes[len(calls)]
        calls.append(packet)
        if selected is None:
            return {"errors": ["CALL_REFUSED:admission_wait_timeout"]}
        return {"errors": [], "doc": {"variant": selected}}

    monkeypatch.setattr(tasks.structured, "call", answer)
    for index in range(len(outcomes)):
        expected = tasks.ContinueStage if index < len(outcomes) - 1 else ValueError
        with tasks.native_batch(0), pytest.raises(expected):
            runner.perform("author", "contract", "Repair the contract.", [], tasks.obj(variant=tasks.TEXT),
                           lambda row: improved_issues if row["variant"] == "improved" else first_issues, reserve=32)
        assert len(calls) == index + 1
    directory = runner.run / "tasks" / "contract"
    key = sent[0]["task_key"]
    paths = [directory / f"{key}.visit-{n}.json" for n in range(1, len(outcomes) + 1)]
    assert sorted(directory.glob("*.visit-*.json")) == sorted(paths)
    visits = [tasks.read(path) for path in paths]
    assert [visit["native_retry"]["remaining"] for visit in visits[:-1]] == (
        [2, 2, 3, 2, 1] if progress else [2, 2, 1]
    )
    for number, (visit, scope) in enumerate(zip(visits, sent), 1):
        assert visit["attempt"] == number and visit["protected_visit"] == 1
        assert visit.get("native_retry", {"attempt": number})["attempt"] == number
        assert visit["request_id"] == scope["request_id"] and visit["native_job_id"] == "job-fixture"
        assert visit["native_registration_sha256"] == digest({"schema": native_experiment_visit.VISIT, "scope": scope})
    assert visits[1]["result"] == "WAITING_FOR_GATEWAY"
    assert not any(".visit-" in path for path in saved)
    # Only a VALID experimental note binds a receipt; REVISE and WAITING notes never do.
    assert all(visit["result"] != "VALID" and "receipt_sha256" not in visit for visit in visits)
