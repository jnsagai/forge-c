"""Exercise same-order draft recovery at the staged SWE.3 entry point."""

import json
import runpy
import subprocess
import time
from pathlib import Path

import pytest

from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import swe3_design, swe3_floor, swe3_order, swe3_phase, swe3_review, swe3_tasks as tasks
from forge_factory.lrtx.swe3_checkpoint_import import import_checkpoints
from forge_factory.lrtx.swe3_handoff import review_profile
from forge_factory.lrtx.swe3_task_recovery import DeferredDraft, DraftRecovery, dispatch, summary


def test_swe3_checkpoint_import_cannot_submit_a_missing_model_task(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kwargs: {**kwargs, "input_hash": tasks.identity(kwargs)})
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])

    def forbid_call(*args, **kwargs):
        pytest.fail("Checkpoint import called a model.")

    monkeypatch.setattr(tasks.structured, "call", forbid_call)
    with tasks.importing_checkpoints(), pytest.raises(tasks.CheckpointImportMiss, match="missing-author"):
        runner.perform("author", "missing-author", "Author new material.", [], tasks.obj(text=tasks.TEXT), lambda _: [])
    assert not (tmp_path / "activity.json").exists()


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
@pytest.mark.parametrize("assigned_during", ["authoring", "inspection"])
def test_swe3_ready_verified_correction_interrupts_only_at_a_saved_checkpoint(tmp_path, monkeypatch, family, assigned_during):
    unit, operation = "SWU-HAL-01", f"{family}_Stop"
    operations = (operation, f"{family}_Start", f"{family}_ReadState")
    units = [{"id": unit, "component": f"HAL_{family}", "operations": [
        {"operation": op, "scenario": f"SC-{index}"} for index, op in enumerate(operations, 1)
    ]}]
    order = {"order_sha256": tasks.identity(f"{family}-order"), "work_order": f"{family}-order", "units": units,
             "scope_count": len(operations)}
    bundle = {"units": units, "functions": {op: {} for op in operations}, "handoff": {"design": {"interfaces": {}}},
              "catalog": {op: {"path": "driver.c", "sha256": "seal", "locator": op} for op in operations}}
    criteria = {"uspec_quality": {"individual": [{"id": "IQ-01"}]}}
    tasks.save(tmp_path / "stages/decomposition.json", {"evidence": {"answer": {"units": [
        {"id": unit, "needs_activity": False, "needs_state": False},
    ]}}})
    runner = object.__new__(tasks.TaskRunner)
    runner.previous = None
    key = tasks.identity(f"{family}-repair")
    task = f"amend-{operation}"
    directory = tmp_path / "draft-recovery" / key
    draft = {"key": key, "task": task, "role": "swe3-author", "answer": {"authority": "old locator"}}
    fingerprint = tasks.identity(draft)
    tasks.save(directory / f"proposal-{fingerprint}.json", {**draft, "proposal_sha256": fingerprint})
    request = {"order": order["order_sha256"], "key": key, "state": "NEEDS_VERIFIED_REPAIR", "task": task,
               "scope": {"stage": "specification", "unit": unit, "operation": operation}, "proposal": fingerprint}
    request_path = directory / "request.json"
    request_sha = tasks.identity(request)
    tasks.save(request_path, {**request, "sha256": request_sha})
    correction = {"order": order["order_sha256"], "key": key, "request": request_sha, "capa": "CAPA-TEST",
                  "answer": {"authority": "sealed locator"}}
    proof = tasks.identity(correction)
    tasks.save(directory / "maintainer-correction.json", {**correction, "sha256": proof})
    recovery = DraftRecovery(tmp_path, order)

    class Registry:
        def get(self, capa):
            return {"root_cause_status": "VERIFIED", "state": "EFFECTIVENESS_OBSERVING"}

        def links(self, capa, kind):
            return [order["work_order"]] if kind == "WORK_ORDER" else ["sha256:" + proof]

    assert recovery.ready_verified_correction([request_path], unit) is None
    scanned = []
    drafted = []

    def author(local_runner, _bundle, _unit, selected, _contract):
        if selected == operation:
            local_runner.draft_recovery.permission(key)
        drafted.append(selected)
        if assigned_during == "authoring" and len(drafted) == 1:
            assert dispatch(tmp_path, order, "same-run", Registry()) == 1
        return {"answer": {"items": [{"statement": selected, "requirements": []}]}}

    def inspect(_runner, _unit, selected, _contract, items, *args, **kwargs):
        scanned.append(selected)
        if assigned_during == "inspection" and len(scanned) == 1:
            assert dispatch(tmp_path, order, "same-run", Registry()) == 1
        return {item: {"IQ-01": {"status": "PASS"}} for item in items}

    monkeypatch.setattr(swe3_design, "design_operation", lambda *args: {"answer": {}, "receipt_sha256": "contract"})
    monkeypatch.setattr(swe3_design, "inherited_reviewed_specs", lambda *args: {})
    monkeypatch.setattr(swe3_design, "spec_operation", author)
    monkeypatch.setattr(swe3_review, "inspect_operation_items", inspect)
    with tasks.native_batch(), pytest.raises(tasks.ContinueStage, match=request_sha):
        swe3_phase.staged_design(tmp_path, order, bundle, criteria, runner)
    saved = swe3_phase.checkpoint(tmp_path, order, f"{unit}-{operations[1]}", "operation-specifications")
    assert saved["answer"]["items"][0]["statement"] == operations[1]
    if assigned_during == "authoring":
        assert drafted == [operations[1]]
        assert not scanned
    else:
        assert drafted == list(operations[1:])
        assert scanned == [operations[1]]
        reviewed = swe3_phase.checkpoint(tmp_path, order, f"{unit}-{operations[1]}", "independent-specification-review")
        assert all(row["IQ-01"]["status"] == "PASS" for row in reviewed.values())
    assert recovery.ready_verified_correction([request_path], "SWU-HAL-02") is None
    assert recovery.ready_verified_correction([], unit) is None
    completed = {"order": order["order_sha256"], "key": key, "request": request_sha, "receipt": "author-confirmed"}
    tasks.save(directory / "completed.json", {**completed, "sha256": tasks.identity(completed)})
    assert recovery.ready_verified_correction([request_path], unit) is None


def test_swe3_bounded_confirmation_retries_a_timeout_without_loosening_the_verifier(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    expected = {"form": "where", "symbols": {"symbol_1": "SERIAL_EVENT_CALLBACK"}}
    schema = tasks.obj(form={"enum": ["where"]}, symbols=tasks.obj(symbol_1={"enum": ["SERIAL_EVENT_CALLBACK"]}))
    replies = iter(({"errors": ["CALL_FAILED:timed out"], "doc": None},
                    {"errors": [], "doc": {"form": "when", "symbols": expected["symbols"]}},
                    {"errors": [], "doc": expected}))
    timeouts = []

    def call(packet, *, timeout, **kwargs):
        assert packet["output_schema"] == schema
        timeouts.append(timeout)
        return next(replies)

    monkeypatch.setattr(tasks.structured, "call", call)
    task = "bind-uspec-callbacks-Hal_Serial_Dispatch-1"
    receipt = runner.perform("author", task, "Confirm the exact vendor symbol and valid form.", [], schema,
                             lambda answer: [] if answer == expected else ["SWE3_USPEC_IDENTIFIER_BINDING"],
                             reserve=1500, request_timeout=120)
    assert receipt["answer"] == expected
    assert timeouts == [120, 120, 120]
    visits = sorted((tmp_path / "tasks" / task).glob("*.visit-*.json"))
    assert [tasks.read(path)["result"] for path in visits] == ["REVISE", "REVISE", "VALID"]


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_contract_identifier_retry_cannot_rewrite_unaffected_fields(tmp_path, monkeypatch, family):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    alias, op = f"__BA_{family}_DISABLE", f"HAL_{family}_Stop"
    patch = {"ordered_behavior": [f"Call __HAL_{family}_DISABLE."], "verification_observations": "Observe the disable latch."}
    draft = {"purpose": "Stop the selected channel.", "concurrency": "The caller owns serialization.",
             "ordered_behavior": [f"Call {alias}."], "verification_observations": f"Check {alias}."}
    accepted = {**draft, **patch}
    schema = tasks.obj(purpose=tasks.TEXT, concurrency=tasks.TEXT,
                       ordered_behavior=tasks.array(tasks.TEXT), verification_observations=tasks.TEXT)
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact sealed identifier"
    assert not swe3_design.contract_identifier_fields(draft, [issue, "SWE3_RESPONSE_SCOPE:review the contract"])
    assert not swe3_design.contract_identifier_fields(draft, [f"SWE3_VENDOR_IDENTIFIER:{op}:check source"])
    replies = iter((draft, {**patch, "concurrency": "Discard the protected field."}, patch))
    responses = []

    def call(packet, **kwargs):
        responses.append(packet["output_schema"])
        return {"errors": [], "doc": next(replies)}

    def verify(answer):
        assert answer["concurrency"] == draft["concurrency"] and answer["purpose"] == draft["purpose"]
        return [] if answer == accepted else [issue]

    monkeypatch.setattr(tasks.structured, "call", call)
    params = ("author", f"design-{op}", "Describe the delivered contract.", [], schema, verify)
    receipt = runner.perform(*params, retry_fields=swe3_design.contract_identifier_fields)
    assert receipt["answer"] == accepted
    assert responses[0] == schema
    assert responses[1:] == [tasks.obj(ordered_behavior=tasks.array(tasks.TEXT), verification_observations=tasks.TEXT)] * 2
    assert runner.perform(*params) == receipt
    assert len(responses) == 3


@pytest.mark.parametrize("family", ["TIMER", "SERIAL", "ANALOG"])
def test_swe3_paired_operation_casing_requires_exact_locator_and_unique_call(family, monkeypatch):
    operation = f"HAL_{family}_Start"
    alias = f"Hal_{family}_Start"
    typo, exact = f"__HA_{family}_ENABLE", f"__HAL_{family}_ENABLE"
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14",
            "text": f"void {operation}(void) {{ {exact}(); }}"}
    draft = {"authority": f"Manual section 8 and software/driver.c#{alias}:L10-L14",
             "oracle": f"Trace software/driver.c#{alias} and observe {typo}."}
    expected = {"authority": draft["authority"].replace(alias, operation),
                "oracle": draft["oracle"].replace(alias, operation).replace(typo, exact)}
    issues = (
        swe3_design.authority_issues(draft, code)
        + swe3_design.c_symbol_reference_issues(draft["oracle"], code, "SWE3_USPEC_ORACLE_REFERENCE")
        + swe3_design.source_identifier_case_issues(draft["oracle"], {operation}, {operation}, "SWE3_USPEC_ORACLE_SYMBOL_CASE")
    )
    assert len(issues) == 3
    monkeypatch.setattr(swe3_design, "vendor_identifier_issues", lambda bundle, op, text: [
        f"SWE3_VENDOR_IDENTIFIER:{typo}:use the exact sealed C or architecture identifier",
    ] if typo in text else [])
    assert swe3_design.bound_paired_operation_case({}, operation, code, draft, issues) == expected
    ambiguous = {**code, "text": code["text"].replace(f"{exact}();", f"{exact}(); __HAX_{family}_ENABLE();")}
    assert not swe3_design.bound_paired_operation_case({}, operation, ambiguous, draft, issues)
    wrong_range = {**draft, "authority": draft["authority"].replace("L14", "L13")}
    assert not swe3_design.bound_paired_operation_case({}, operation, code, wrong_range, issues)


@pytest.mark.parametrize("family", ["TIMER", "SERIAL", "ANALOG"])
def test_swe3_register_oracle_retry_keeps_observation_and_scope(family):
    operation = f"HAL_{family}_PlatformDeInit"
    caller = f"HAL_{family}_DeInit"
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14",
            "text": f"void {operation}(void) {{}}"}
    bundle = {"functions": {caller: {}}}
    oracle = f"Observe software/driver.c#{operation.lower()} with no register access during {caller.lower()}."
    draft = {"oracle": oracle, "response": "leave the register unchanged"}
    error = "SWE3_USPEC_ORACLE_SYMBOL_CASE"
    issues = (
        swe3_design.source_identifier_case_issues(oracle, {operation}, {operation}, error)
        + swe3_design.c_symbol_reference_issues(oracle, code, "SWE3_USPEC_ORACLE_REFERENCE")
    )
    expected = {**draft, "oracle": oracle.replace(operation.lower(), operation).replace(caller.lower(), caller)}
    assert len(issues) == 2
    assert swe3_design.bound_register_oracle_operation_case(bundle, operation, code, draft, issues) == expected
    assert not swe3_design.bound_register_oracle_operation_case(bundle, operation, code, draft, issues[:1])
    assert not swe3_design.bound_register_oracle_operation_case(
        bundle, operation, code, draft, [issues[0], "SWE3_USPEC_ORACLE_REFERENCE:another.c"],
    )


@pytest.mark.parametrize("family", ["TIMER", "SERIAL", "ANALOG"])
def test_swe3_bound_operation_locator_requires_matching_source_digest(family):
    from hashlib import sha256

    op = f"HAL_{family}_PlatformDeInit"
    code = {"path": "software/hal/driver.c", "locator": f"{op}:L18-L23", "text": f"void {op}(void) {{}}"}
    digest = sha256(code["text"].encode()).hexdigest()[:12]
    original = f"Approved callback E02; software/driver.c#{op} sha256 {digest}"
    issue = f"SWE3_USPEC_AUTHORITY_UNRESOLVED:software/driver.c#{op}"
    correct = f"{code['path']}#{code['locator']}"
    assert swe3_design.bound_digest_authority_locator(original, code, [issue]) == (
        correct, f"Approved callback E02; {correct} sha256 {digest}",
    )
    assert not swe3_design.bound_digest_authority_locator(original.replace(digest, "a" * 12), code, [issue])
    assert not swe3_design.bound_digest_authority_locator(original.replace("#" + op, "#Other"), code, [issue])
    assert not swe3_design.bound_digest_authority_locator(original, code, [issue, "SWE3_USPEC_FORM"])


@pytest.mark.parametrize("family", ["TIMER", "SERIAL", "ANALOG"])
def test_swe3_flags_only_unambiguous_delivered_constant_casing(family):
    op = f"HAL_{family}_Start"
    state, misspelled_state = f"HAL_{family}_STATE_RESET", f"Hal_{family}_STATE_RESET"
    code = {"path": "driver.c", "locator": f"{op}:L1-L5",
            "text": f"void {op}(void) {{ if (h->State == {state}) {{ h->Lock = HAL_UNLOCKED; }} }}",
            "support": [{"text": "/* HAL_COMMENT_ONLY is not an implemented identifier. */"}]}
    item = {
        "statement": f"When the handle state is {misspelled_state}, the {op} function shall initialize the lock.",
        "oracle": f"Set the state to {state} and observe Hal_UNLOCKED after the call.",
        "authority": f"driver.c#{op}:L1-L5", "requirements": [],
    }
    detected = swe3_design.specification_behavior_issues({}, op, item, code)
    assert detected == [
        f"SWE3_VENDOR_IDENTIFIER:{misspelled_state}:use the exact delivered identifier {state}",
        "SWE3_VENDOR_IDENTIFIER:Hal_UNLOCKED:use the exact delivered identifier HAL_UNLOCKED",
    ]
    assert not swe3_design.source_constant_case_issues(code, f"{state} HAL_UNLOCKED Hal_COMMENT_ONLY")
    ambiguous = {**code, "support": [{"text": f"#define {misspelled_state} 0"}]}
    assert not swe3_design.source_constant_case_issues(ambiguous, f"{misspelled_state.lower()} Hal_UNKNOWN")


@pytest.mark.parametrize("family", ["TIMER", "SERIAL", "ANALOG"])
def test_swe3_source_case_amendment_preserves_other_scope(family):
    callback = f"{family}_DispatchCallback"
    alias = callback.lower()
    code = {"text": f"void Dispatch(void) {{ {callback}(); }}"}
    item = {"form": "when", "condition": "the dispatch request is pending",
            "response": f"call {alias}", "oracle": f"Observe {alias} once.",
            "authority": f"Recorded alias {alias}", "requirements": ["SWR-002"]}
    draft = {"items": [item, {**item, "response": "preserve the completion status", "oracle": "Read the status."}]}
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {callback}"
    expected = {"items": [{**item, "response": f"call {callback}", "oracle": f"Observe {callback} once."}, draft["items"][1]]}
    assert swe3_design.bound_amendment_identifier_case(code, draft, [issue]) == expected
    assert swe3_design.bound_amendment_identifier_case(code, draft, [issue, "SWE3_USPEC_FORM"]) is None
    ambiguous = {"text": code["text"] + f"\nvoid {alias}(void) {{}}"}
    assert swe3_design.bound_amendment_identifier_case(ambiguous, draft, [issue]) is None
    missing = {"text": "void Dispatch(void) { Report(); }"}
    assert swe3_design.bound_amendment_identifier_case(missing, draft, [issue]) is None


@pytest.mark.parametrize("family", ["TIMER", "SERIAL", "ANALOG"])
@pytest.mark.parametrize("accept", [True, False, None, "wrong-correction"])
def test_swe3_variant_retry_confirms_exact_source_bindings(tmp_path, monkeypatch, family, accept):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    op = f"HAL_{family}_Dispatch"
    selector, alias = f"USE_HAL_{family}_REGISTER_CALLBACKS", f"USE_WRONG_{family}_REGISTER_CALLBACKS"
    callback, misspelled = f"HAL_{family}_Callback", f"Hal_{family}_Callback"
    original = {"statement": f"If the build defines {selector}, then the {op} function shall "
                             f"use the installed callback in {selector} variant 1, or call {callback} in variant 0."}
    code = {"text": f"#if ({selector} == 1)\nDispatchCallback();\n#else\n{callback}();\n#endif"}
    fields = {"form": "where", "response": f"Call {misspelled}.", "oracle": f"Observe {misspelled} once.",
              "authority": "Keep the verified locator.", "requirements": ["SWR-002"]}
    draft = {"items": [{**fields, "condition": f"the build defines {alias} as {value}"} for value in (1, 0)]}
    expected = {"items": [{**row, "condition": row["condition"].replace(alias, selector),
                           "response": row["response"].replace(misspelled, callback),
                           "oracle": row["oracle"].replace(misspelled, callback)} for row in draft["items"]]}
    issues = [f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact sealed C or architecture identifier",
              f"SWE3_VENDOR_IDENTIFIER:{misspelled}:use the exact delivered identifier {callback}"]
    bind = lambda answer, pending: swe3_design.bound_variant_retry(original, code, answer, pending)
    assert bind(draft, issues) == expected
    assert bind(draft, [*issues, "SWE3_USPEC_FORM"]) is None
    assert swe3_design.bound_variant_retry(original, {"text": (code["text"] + "\n") * 2}, draft, issues) is None
    schema = tasks.obj(items=tasks.array(swe3_design.spec_item_schema({"SWR-002"}), 1))
    packets = []
    full_evidence = [tasks.source("full-authoring-evidence", "requirement detail " * 400)]
    exact_evidence = [tasks.source("verified-c-excerpt", code["text"])]

    class Recovery:
        scope = {"operation": op}

        def permission(self, key):
            return None

        def defer(self, task, key, fingerprint, pending, grant):
            path = tmp_path / "unverified-tasks" / task / (key + ".json")
            retained = tasks.checked_receipt(path, key, seal="proposal_sha256")
            assert retained["answer"] == draft and retained["proposal_sha256"] == fingerprint
            assert pending == issues and grant is None
            raise RuntimeError("verified draft preserved for recovery")

    def call(packet, *, timeout=None, **kw):
        packets.append(packet)
        if len(packets) == 1:
            assert "full-authoring-evidence" in {source["path"] for source in packet["sources"]}
            return {"errors": [], "doc": draft}
        if len(packets) == 2:
            assert packet["previous"] is None and packet["output_reserve"] == 1500 and timeout == 180
            names = {source["path"] for source in packet["sources"]}
            assert "verified-c-excerpt" in names and "full-authoring-evidence" not in names
            focused_bytes = sum(len(source["text"].encode()) for source in packet["sources"])
            original_bytes = sum(len(source["text"].encode()) for source in packets[0]["sources"])
            assert focused_bytes < original_bytes
            correction, = packet["output_schema"]["properties"]["correction"]["enum"]
            evidence = json.loads(packet["sources"][-1]["text"])
            assert evidence == {"correction": correction, "fields": expected}
            if accept is None:
                return {"errors": ["CALL_FAILED:timed out"], "doc": None, "timed_out": True}
            if accept == "wrong-correction":
                return {"errors": [], "doc": {"correction": "different-correction", "accepted": True}}
            return {"errors": [], "doc": {"correction": correction, "accepted": accept}}
        assert packet["output_schema"] == schema
        assert "full-authoring-evidence" in {source["path"] for source in packet["sources"]}
        return {"errors": [], "doc": expected}

    monkeypatch.setattr(tasks.structured, "call", call)
    def perform():
        return runner.perform("author", f"split-{op}", "Separate the build variants.", full_evidence, schema,
                              lambda answer: [] if answer == expected else issues, verified_retry=bind,
                              verified_retry_sources=exact_evidence)

    if accept is None:
        runner.draft_recovery = Recovery()
        with pytest.raises(RuntimeError, match="verified draft preserved for recovery"):
            perform()
        assert len(packets) == 2
        return
    receipt = perform()
    assert receipt["answer"] == expected
    assert ("confirmed_correction" in receipt) == (accept is True)
    assert len(packets) == (2 if accept is True else 3)
    if accept is not True:
        visit = next((tmp_path / "tasks" / f"split-{op}").glob("*.visit-2.json"))
        record = tasks.read(visit)
        assert record["issues"] == ["SWE3_DRAFT_RECOVERY_CORRECTION_SCOPE"]
        correction, = packets[1]["output_schema"]["properties"]["correction"]["enum"]
        assert record.get("declined_verified_correction") == (correction if accept is False else None)


@pytest.mark.parametrize("interruption", [
    {"errors": ["CALL_FAILED:timed out"], "doc": None, "timed_out": True},
    {"errors": ["NOT_JSON", "OUTPUT_TRUNCATED_AT_RESERVE (repartition the task or raise the reserve)"],
     "doc": None, "finish_reason": "length"},
])
def test_swe3_interrupted_scoped_retry_defers_the_same_verified_draft(tmp_path, monkeypatch, interruption):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    alias = "__BA_TRANSFER_DISABLE"
    draft = {"purpose": "Stop the channel.", "ordered_behavior": [f"Call {alias}."]}
    failures = [f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact sealed identifier"]
    timeouts, deferred = [], []

    class Recovery:
        scope = {"operation": "Transfer_Stop"}

        def permission(self, key):
            return None

        def defer(self, task, key, fingerprint, issues, grant):
            proposal = tasks.checked_receipt(runner.run / "unverified-tasks" / task / (key + ".json"),
                                             key, seal="proposal_sha256")
            assert proposal["answer"] == draft and proposal["proposal_sha256"] == fingerprint
            deferred.append(issues)
            raise RuntimeError("recovery scheduled")

    def call(packet, *, timeout=None, **kw):
        timeouts.append(timeout)
        if timeout is None:
            return {"errors": [], "doc": draft}
        assert packet["output_schema"] == tasks.obj(ordered_behavior=tasks.array(tasks.TEXT))
        return interruption

    runner.draft_recovery = Recovery()
    monkeypatch.setattr(tasks.structured, "call", call)
    schema = tasks.obj(purpose=tasks.TEXT, ordered_behavior=tasks.array(tasks.TEXT))
    with pytest.raises(RuntimeError, match="recovery scheduled"):
        runner.perform("author", "design-Transfer_Stop", "Describe the delivered contract.", [], schema,
                       lambda _: failures, retry_fields=swe3_design.contract_identifier_fields)
    assert timeouts == [None, 180, 180]
    assert deferred == [failures]
    assert len(list((tmp_path / "tasks/design-Transfer_Stop").glob("*.json"))) == 3


@pytest.mark.parametrize("family", ["Counter", "Serial", "Converter"])
@pytest.mark.parametrize(("errors", "finish", "deferred"), [
    (["NOT_JSON:Expecting value"], "stop", True),
    (["NOT_JSON:Expecting value", "OUTPUT_TRUNCATED_AT_RESERVE"], "length", True),
    (["CALL_REFUSED:WORKER_NOT_READY"], None, False),
])
def test_swe3_reopens_only_artifact_repair_after_invalid_provider_output(tmp_path, monkeypatch, family, errors, finish,
                                                                      deferred):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    task = f"declare-{family}-static"
    order = {"order_sha256": "a" * 64, "work_order": "WO-TEST"}
    recovery = runner.draft_recovery = DraftRecovery(tmp_path, order)
    schema = tasks.obj(items=tasks.array(tasks.TEXT, 1))
    issue = "SWE3_VENDOR_IDENTIFIER:UnknownHelper:use the exact sealed identifier"
    draft = {"items": ["UnknownHelper"]}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    monkeypatch.setattr(tasks.structured, "call", lambda *a, **k: {"errors": [], "doc": draft})

    def run():
        with recovery.scoped("static_design", "SWU-HAL-01"):
            return runner.perform("author", task, "Check the optional declarations.", [], schema, lambda _: [issue])

    with pytest.raises(DeferredDraft):
        run()
    request_path = next((tmp_path / "draft-recovery").glob("*/request.json"))
    initial = tasks.read(request_path)
    monkeypatch.setattr(recovery, "permission", lambda _: {"request": initial["sha256"]})
    monkeypatch.setattr(tasks.structured, "call", lambda *a, **k: {"errors": errors, "finish_reason": finish, "doc": None})
    with pytest.raises(DeferredDraft if deferred else ValueError):
        run()
    result = tasks.read(request_path)
    assert result["state"] == ("NEEDS_VERIFIED_REPAIR" if deferred else "REQUESTED")
    assert result["generation"] == (2 if deferred else 1)
    assert result["proposal"] == initial["proposal"] and result["issues"] == initial["issues"]
    assert not list((tmp_path / "tasks" / task).glob("[a-f0-9]" * 64 + ".json"))


@pytest.mark.parametrize("family", ["Counter", "Serial", "Converter"])
def test_swe3_truncated_assigned_repair_yields_after_sealing_its_progress(tmp_path, monkeypatch, family):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    task = f"declare-{family}-static"
    order = {"order_sha256": "a" * 64, "work_order": "WO-TEST"}
    recovery = runner.draft_recovery = DraftRecovery(tmp_path, order)
    initial = ["UnsupportedOne", "UnsupportedTwo"]
    remaining = initial[1:]
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    monkeypatch.setattr(tasks.structured, "call", lambda *a, **k: {"errors": [], "doc": {"items": initial}})

    def run():
        with recovery.scoped("static_design", "SWU-HAL-01"):
            return runner.perform("author", task, "Check the optional declarations.", [],
                                  tasks.obj(items=tasks.array(tasks.TEXT, 1)), lambda answer: answer["items"])

    with pytest.raises(DeferredDraft):
        run()
    request_path = next((tmp_path / "draft-recovery").glob("*/request.json"))
    before = tasks.read(request_path)
    monkeypatch.setattr(recovery, "permission", lambda _: {"request": before["sha256"]})
    replies = iter(({"errors": [], "doc": {"items": remaining}},
                    {"errors": ["NOT_JSON:Expecting value"], "finish_reason": "length", "doc": None}))

    def author_response(*_args, **_kwargs):
        return next(replies, None) or pytest.fail("The same assigned repair was sent again after hitting its output limit")

    monkeypatch.setattr(tasks.structured, "call", author_response)
    with pytest.raises(DeferredDraft):
        run()
    renewed = tasks.read(request_path)
    assert renewed["state"] == "REQUESTED" and renewed["generation"] == 2
    assert renewed["proposal"] != before["proposal"] and renewed["issues"] == remaining
    proposal = tasks.checked_receipt(request_path.parent / f"proposal-{renewed['proposal']}.json", before["key"],
                                     seal="proposal_sha256")
    assert proposal["answer"] == {"items": remaining}


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
@pytest.mark.parametrize("suffix", ["references", "citation-fields"])
def test_swe3_reference_repair_timeout_preserves_its_draft(tmp_path, monkeypatch, family, suffix):
    operation = f"HAL_{family}_Reset"
    task = f"correct-uspec-{suffix}-{operation}-2"
    order = {"order_sha256": "1" * 64, "work_order": "WO-scoped-reference"}
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    recovery = runner.draft_recovery = DraftRecovery(tmp_path, order)
    draft = {"authority": f"{operation} at a mistyped locator"}
    if suffix == "citation-fields":
        draft["oracle"] = "Observe the reset result using the authoritative locator."
    schema = tasks.obj(**dict.fromkeys(draft, tasks.TEXT))
    issues = ["SWE3_USPEC_AUTHORITY_UNRESOLVED:use the exact sealed locator"]
    replies = iter(({"errors": [], "doc": draft},
                    {"errors": ["CALL_FAILED:timed out"], "doc": None, "timed_out": True}))
    timeouts = []

    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])

    def call(packet, *, timeout=None, **_):
        assert packet["output_schema"] == schema
        timeouts.append(timeout)
        return next(replies)

    monkeypatch.setattr(tasks.structured, "call", call)
    with recovery.scoped("specification", f"{family}-UNIT", operation), pytest.raises(DeferredDraft) as stopped:
        runner.perform("author", task, "Correct the supplied authority reference.", [], schema,
                       lambda _: issues, reserve=1500, request_timeout=180)

    request_path = stopped.value.args[0]
    request = tasks.read(request_path)
    assert timeouts == [180, 180]
    assert request["state"] == "REQUESTED" and request["issues"] == issues
    proposal = request_path.parent / f"proposal-{request['proposal']}.json"
    assert tasks.checked_receipt(proposal, request["key"], seal="proposal_sha256")["answer"] == draft


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_checkpoint_rebinds_only_the_archived_owning_invocation(tmp_path, monkeypatch, family):
    from forge_factory.lrtx.swe3_checkpoint_import import replay_authored_specifications

    operation = f"HAL_{family}_Configure"
    unit = {"id": f"{family}-UNIT"}
    scope = f"{unit['id']}-{operation}"
    locator = f"{operation}:L10-L14"
    code = {"path": "driver.c", "locator": locator, "sha256": "a" * 64, "text": f"int {operation}(void) {{}}"}
    row = {"form": "if", "condition": "@argop@ is called with an enabled handle",
           "response": "return HAL_OK", "requirements": [], "authority": f"Delivered C driver.c#{locator}.",
           "oracle": "Capture and observe HAL_OK on return."}
    archived = swe3_design.spec_item(operation, row, code)
    unaffected = swe3_design.spec_item(operation, {**row, "form": "unconditional", "condition": "",
                                                   "response": "leave the register value unchanged"}, code)
    assert "@argop@" in archived["statement"]
    rebound = swe3_design.bind_operation_template(archived, operation, code)
    wrong_source = swe3_design.bind_operation_template({**archived, "authority": "Delivered C driver.c#Other:L10-L14."},
                                                      operation, code)
    assert rebound == {**archived, "statement": archived["statement"].replace("@argop@", operation, 1)}
    assert "@argop@" in wrong_source["statement"]
    repeated = {**archived, "statement": f"When @argop@ sees the flag asserted at the @argop@ entry, "
                f"the {operation} function shall preserve the recorded state."}
    assert swe3_design.bind_operation_template(repeated, operation, code)["statement"] == (
        repeated["statement"].replace("@argop@", operation)
    )

    def receipt(rows):
        answer = {"items": rows}
        body = {"answer": answer, "key": tasks.identity(answer), "task": f"spec-{operation}", "role": "swe3-author", "model": "author",
                "authored_receipt": "sealed-proposal", "correction_receipts": []}
        return {**body, "receipt_sha256": tasks.identity(body)}

    prior = receipt([archived, unaffected])
    rebuilt = receipt([rebound, unaffected])
    earlier = {"order_sha256": "1" * 64, "units": [unit], "roles": {"author": "author"}}
    old_root = tmp_path / "old"
    contract = {"answer": {"purpose": "Own the delivered operation."}}
    swe3_phase.checkpoint(old_root, earlier, scope, "operation-contract", lambda: contract)
    swe3_phase.checkpoint(old_root, earlier, scope, "operation-specifications", lambda: prior)
    author_path = old_root / "tasks" / prior["task"] / (prior["key"] + ".json")
    tasks.save(author_path, prior)
    runner = type("Replay", (), {"run": tmp_path / "new"})()
    monkeypatch.setattr(swe3_design, "operation_sources", lambda *_: {"code": code, "direct": []})
    monkeypatch.setattr(swe3_design, "spec_operation", lambda *_: rebuilt)
    result = replay_authored_specifications(earlier, {}, runner, unit, operation, contract, [(old_root, earlier)])
    assert result["answer"]["items"] == [rebound, unaffected]
    assert result["bound_invocation_items"] == [1] and result["prior_authored_specification"] == prior["receipt_sha256"]
    assert result["bound_source"] == f"driver.c#{locator}"
    assert swe3_phase.checkpoint(old_root, earlier, scope, "operation-specifications") == prior
    rebuilt = receipt([rebound, {**unaffected, "oracle": "A different test procedure."}])
    assert replay_authored_specifications(earlier, {}, runner, unit, operation, contract, [(old_root, earlier)]) is None
    def miss(*_):
        raise tasks.CheckpointImportMiss("new correction route")

    monkeypatch.setattr(swe3_design, "spec_operation", miss)
    assert replay_authored_specifications(earlier, {}, runner, unit, operation, contract, [(old_root, earlier)]) == result
    author_path.unlink()
    assert replay_authored_specifications(earlier, {}, runner, unit, operation, contract, [(old_root, earlier)]) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
@pytest.mark.parametrize("abbreviated_trigger", [False, True])
@pytest.mark.parametrize("older_receipts", [False, True])
def test_swe3_reuses_sealed_authoring_when_a_task_prompt_changes(
    tmp_path, monkeypatch, family, abbreviated_trigger, older_receipts,
):
    from forge_factory.lrtx.swe3_checkpoint_import import replay_authored_specifications

    root, ancestor = tmp_path / "new", tmp_path / "old"
    operation = f"HAL_{family}_Interface_Enable"
    alias = f"HAL_{family}_Enable"
    unit = {"id": "SWU-HAL-01"}
    scope = f"{unit['id']}-{operation}"
    order = {"order_sha256": tasks.identity("old"), "units": [unit], "roles": {"author": "author"}}
    contract = {"answer": {"purpose": "Enable the selected interface."}}
    source = f"int {operation}(void) {{}}"
    (tmp_path / "driver.c").write_text(source)
    code = {"path": "driver.c", "locator": f"{operation}:L1-L1", "text": source,
            "sha256": swe3_design.sha256_bytes(source.encode())}
    bundle = {"source": tmp_path, "functions": {operation: {}}, "delivery": {"files": [code]},
              "handoff": {"design": {"note": f"{alias} is the architecture label."}}}
    item = {"statement": f"The {operation} function shall return HAL_OK.", "requirements": [],
            "authority": f"Delivered source driver.c#{code['locator']}.", "oracle": "Observe HAL_OK on return."}
    if abbreviated_trigger:
        item["statement"] = f"When the caller invokes the notification via {alias}, the {operation} function shall return HAL_OK."
    role = {"role": "swe3-author", "model": "author", "skill": "versioned-author-skill"}
    proposal = {**role, "task": f"propose-uspec-{operation}", "answer": {"items": [item]}, "key": tasks.identity("proposal")}
    proposal["receipt_sha256"] = tasks.identity(proposal)
    correction = {**role, "task": f"correct-uspec-references-{operation}-1-qualified-repair",
                  "answer": {"authority": item["authority"]}, "key": tasks.identity("correction")}
    correction["receipt_sha256"] = tasks.identity(correction)
    spec_key = {"proposal": proposal["receipt_sha256"], "corrections": [correction["receipt_sha256"]], "items": [item]}
    specification = {**role, "task": f"spec-{operation}", "answer": {"items": [item]}, "key": tasks.identity(spec_key),
                     "authored_receipt": spec_key["proposal"], "correction_receipts": spec_key["corrections"]}
    specification["receipt_sha256"] = tasks.identity(specification)
    swe3_phase.checkpoint(ancestor, order, scope, "operation-contract", lambda: contract)
    swe3_phase.checkpoint(ancestor, order, scope, "operation-specifications", lambda: specification)
    evidence_root = tmp_path / "earlier" if older_receipts else ancestor
    for location, receipt in ((evidence_root, proposal), (evidence_root, correction), (ancestor, specification)):
        tasks.save(location / "tasks" / receipt["task"] / f"{receipt['key']}.json", receipt)

    def replay(*_):
        raise tasks.CheckpointImportMiss("new prompt")

    monkeypatch.setattr(swe3_design, "spec_operation", replay)
    monkeypatch.setattr(swe3_design, "operation_sources", lambda *_: {"code": code, "direct": []})
    runner = type("Replay", (), {"run": root})()
    ancestors = [(ancestor, order)]
    if older_receipts:
        ancestors.append((evidence_root, {**order, "order_sha256": tasks.identity("older")}))
        unrelated = (evidence_root, {**order, "criteria_sha256": "different"})
        assert replay_authored_specifications(order, bundle, runner, unit, operation, contract, [ancestors[0], unrelated]) is None
    result = replay_authored_specifications(order, bundle, runner, unit, operation, contract, ancestors)
    if abbreviated_trigger:
        expected = {**item, "statement": item["statement"].replace(alias, operation)}
        assert result["answer"]["items"] == [expected]
        assert result["bound_trigger_invocation_items"] == [1]
        assert result["prior_authored_specification"] == specification["receipt_sha256"]
    else:
        assert result == specification
    corrections_path = Path("tasks") / correction["task"] / f"{correction['key']}.json"
    if not abbreviated_trigger:
        assert tasks.read(root / corrections_path) == correction

    def changed_behavior(*_):
        return ["SWE3_USPEC_REGISTER_MAP_ACCESS:an invalid hardware access requires rework"]

    with monkeypatch.context() as changes:
        changes.setattr(swe3_design, "specification_behavior_issues", changed_behavior)
        assert replay_authored_specifications(order, bundle, runner, unit, operation, contract, ancestors) is None
    (evidence_root / corrections_path).unlink()
    assert replay_authored_specifications(order, bundle, runner, unit, operation, contract, ancestors) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_retains_authoring_after_a_confirmed_contract_case_edit(tmp_path, monkeypatch, family):
    from forge_factory.lrtx.swe3_checkpoint_import import replay_authored_specifications

    root, ancestor = tmp_path / "successor", tmp_path / "previous"
    op = f"HAL_{family}_Start"
    canonical = f"IS_{family}_INSTANCE"
    alias = canonical.replace("IS_", "Is_")
    unit = {"id": "SWU-HAL-01"}
    order = {"order_sha256": tasks.identity("older"), "units": [unit], "roles": {"author": "author"}}
    old_contract = {"purpose": f"Check {alias} before changing state."}
    code = {"path": "driver.c", "locator": f"{op}:L1-L1", "text": f"int {op}(void) {{return HAL_OK;}}"}
    item = {"statement": f"The {op} function shall return HAL_OK.", "requirements": [],
            "authority": f"Delivered source driver.c#{code['locator']}.", "oracle": "Observe HAL_OK on return."}

    def seal(where, task, answer, key=None, **extra):
        body = {"task": task, "answer": answer, "key": key or tasks.identity(task),
                "role": "swe3-author", "model": "author", **extra}
        receipt = {**body, "receipt_sha256": tasks.identity(body)}
        tasks.save(where / "tasks" / task / (body["key"] + ".json"), receipt)
        return receipt

    draft = seal(ancestor, f"design-{op}", old_contract)
    confirmation_task = f"bind-contract-identifiers-{op}"
    confirmation = seal(root, confirmation_task, {"symbols": {alias: canonical}})
    corrected = {"purpose": old_contract["purpose"].replace(alias, canonical)}
    new_contract = seal(root, f"design-{op}", corrected, key=draft["key"],
                        prior_contract_receipt=draft["receipt_sha256"], identifier_receipt=confirmation["receipt_sha256"])
    proposal = seal(ancestor, f"propose-uspec-{op}", {"items": [item]})
    spec_identity = tasks.identity({"proposal": proposal["receipt_sha256"], "corrections": [], "items": [item]})
    specification = seal(ancestor, f"spec-{op}", {"items": [item]}, key=spec_identity,
                         authored_receipt=proposal["receipt_sha256"], correction_receipts=[])
    scope = f"{unit['id']}-{op}"
    swe3_phase.checkpoint(ancestor, order, scope, "operation-contract", lambda: draft)
    swe3_phase.checkpoint(ancestor, order, scope, "operation-specifications", lambda: specification)
    swe3_phase.checkpoint(ancestor, order, unit["id"], "specification-review", lambda: {"items": {}})
    monkeypatch.setattr(swe3_design, "operation_sources", lambda *_: {"code": code, "direct": []})

    def no_exact_prompt(*_):
        raise tasks.CheckpointImportMiss("retain previous authoring if verified")

    monkeypatch.setattr(swe3_design, "spec_operation", no_exact_prompt)
    runner = type("Replay", (), {"run": root})()

    def replay(contract):
        return replay_authored_specifications(order, {}, runner, unit, op, contract, [(ancestor, order)])

    assert replay(new_contract) == specification
    assert not list((root / "tasks").glob("inspect-*"))
    changed = seal(root, f"design-{op}", {"purpose": corrected["purpose"] + " Clear its state."}, key=draft["key"],
                   prior_contract_receipt=draft["receipt_sha256"], identifier_receipt=confirmation["receipt_sha256"])
    assert replay(changed) is None
    tasks.save(root / "tasks" / f"design-{op}" / (draft["key"] + ".json"), new_contract)
    (root / "tasks" / confirmation_task / (confirmation["key"] + ".json")).unlink()
    assert replay(new_contract) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
@pytest.mark.parametrize("unsafe_response", [False, True])
def test_swe3_import_preserves_exact_siblings_of_scoped_specification_repair(tmp_path, monkeypatch, family, unsafe_response):
    from forge_factory.lrtx.swe3_checkpoint_import import REGISTER_REPAIR_FRONTIER, import_unit

    root, previous = tmp_path / "new" / "detailed-design", tmp_path / "old" / "detailed-design"
    op = f"HAL_{family}_Stop"
    uid = "SWU-HAL-01"
    scope = f"{uid}-{op}"
    unit = {"id": uid, "operations": [{"operation": op, "scenario": "SC_01"}]}
    order = {"order_sha256": tasks.identity("new"), "units": [unit], "roles": {"author": "author"},
             "previous": str(previous), "input_receipt": "architecture", "profile_sha256": "profile",
             "criteria_sha256": "criteria"}
    earlier = {**order, "order_sha256": tasks.identity("old"), "previous": None}
    monkeypatch.setattr(swe3_order, "load_order", {root: order, previous: earlier}.__getitem__)
    code = {"path": "driver.c", "locator": f"{op}:L10-L14", "sha256": "a" * 64}
    bundle = {"catalog": {op: code}, "functions": {op: op}}
    criteria = {"uspec_quality": {"individual": [{"id": "IQ-01"}]}}
    contract = {"answer": {}, "receipt_sha256": "c" * 64}
    rows = [{"statement": f"The {op} function shall {response}.", "requirements": [],
             "authority": f"Delivered C driver.c#{code['locator']}.", "oracle": oracle}
            for response, oracle in [("disable the channel", "Observe the channel state."),
                                     ("preserve the optional bit", "Read OPTION."),
                                     ("return HAL_OK", "Observe the returned status.")]]
    if unsafe_response:
        rows[1] = {
            **rows[1],
            "statement": f"If handle is NULL, then the {op} function shall perform an unchecked "
                         "dereference without returning a defined value}]}```<tool_call>{.",
            "oracle": "Passing a NULL handle dereferences invalid memory.",
        }
    receipt = {"task": f"spec-{op}", "role": "swe3-author", "model": "author", "key": tasks.identity(rows),
               "answer": {"items": rows}}
    receipt["receipt_sha256"] = tasks.identity(receipt)
    receipt_file = previous / "tasks" / receipt["task"] / f"{receipt['key']}.json"
    tasks.save(receipt_file, receipt)
    swe3_phase.checkpoint(previous, earlier, scope, "operation-contract", lambda: contract)
    swe3_phase.checkpoint(previous, earlier, scope, "operation-specifications", lambda: receipt)
    runner = type("Replay", (), {"run": root, "previous": previous})()
    monkeypatch.setattr(swe3_design, "design_operation", lambda *_: contract)
    monkeypatch.setattr(swe3_design, "inherited_reviewed_specs", lambda *_: {})
    monkeypatch.setattr(swe3_design, "operation_sources", lambda *_: {"code": code, "direct": []})
    monkeypatch.setattr(swe3_design, "specification_authority_issues", lambda *_: [])
    failure = "SWE3_USPEC_REGISTER_MAP_ACCESS:OPTION:read is out of approved scope"

    def register_issues(bundle, operation, item, source):
        return [failure] if item["oracle"] == "Read OPTION." else []

    monkeypatch.setattr(swe3_design, "register_map_access_issues", register_issues)
    monkeypatch.setattr(swe3_design, "specification_behavior_issues", register_issues)

    def replay(*_):
        raise tasks.CheckpointImportMiss("new author correction is required")

    monkeypatch.setattr(swe3_design, "spec_operation", replay)
    ids = {"USPEC-HAL-01-01001", "USPEC-HAL-01-01003"}

    def cached(_, __, ___, ____, items, *args, reuse_only=False, **kwargs):
        assert reuse_only and items.keys() == ids
        return {key: {"IQ-01": {"status": "PASS"}} for key in items}

    monkeypatch.setattr(swe3_review, "inspect_operation_items", cached)
    with tasks.importing_checkpoints():
        counts = import_unit(root, order, bundle, criteria, runner, unit, unit, [(previous, earlier)])
    assert counts == {"contracts": 1, "authored": 2, "reviewed": 2, "approved": 2, "findings": 0}
    frontier = swe3_phase.checkpoint(root, order, scope, REGISTER_REPAIR_FRONTIER)
    assert frontier["items"].keys() == ids and frontier["verdicts"].keys() == ids
    failed = dict(frontier["failures"])
    if unsafe_response:
        assert failed.keys() == {1}
        assert {issue.split(":", 1)[0] for issue in failed[1]} == {
            "SWE3_USPEC_UNDEFINED_POINTER_OBLIGATION", "SWE3_USPEC_RESPONSE_DELIMITER",
        }
    else:
        assert failed == {1: [failure]}
    assert frontier["previous"] == receipt and tasks.read(receipt_file) == receipt
    assert not (root / "stages" / f"unit-{scope}-operation-specifications.json").exists()
    assert not (root / "stages" / f"unit-{uid}-specification-review.json").exists()


@pytest.mark.parametrize("error_type", [TimeoutError, ConnectionRefusedError])
def test_swe3_structured_call_only_tags_an_actual_timeout(monkeypatch, error_type):
    import urllib.error

    def failed(*args, **kwargs):
        raise urllib.error.URLError(error_type("fixture transport error"))

    monkeypatch.setattr(tasks.structured.urllib.request, "urlopen", failed)
    packet = {"model": "local", "_messages": [], "output_reserve": 40, "output_schema": tasks.obj(value=tasks.TEXT)}
    reply = tasks.structured.call(packet, stream=False, url="http://127.0.0.1:8000/v1")
    assert reply["errors"][0].startswith("CALL_FAILED:")
    assert reply.get("timed_out", False) is (error_type is TimeoutError)


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
def test_swe3_guarded_clear_oracle_preserves_the_authored_effect_and_source_guards(family):
    operation = f"HAL_{family}_Stop"
    macro = f"__{family}_DISABLE"
    result = f"{family}_CONTROL_ENABLE"
    first, second = f"{family}_OUTPUT_FIRST_MASK", f"{family}_OUTPUT_SECOND_MASK"
    helper = {"path": "software/driver.h", "locator": f"{macro}:L20-L28", "text": (
        f"#define {macro}(DEVICE) do {{ \\\n"
        f"  if (((DEVICE)->Instance->OUTPUT & {first}) == 0UL) {{ \\\n"
        f"    if (((DEVICE)->Instance->OUTPUT & {second}) == 0UL) {{ \\\n"
        f"      (DEVICE)->Instance->CONTROL &= ~({result}); \\\n"
        "    } \\\n  } \\\n} while (0)"
    )}
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14",
            "text": f"void {operation}(Handle *instance) {{ {macro}(instance); }}", "support": [helper]}
    original = {"response": f"clear CONTROL ENABLE via {macro}(instance)"}
    draft = {"oracle": f"Observe {result} is 0 at the unknown locator driver.h#__DISABLEOLD."}
    issues = ["SWE3_USPEC_ORACLE_REFERENCE:use the exact supplied macro reference"]
    bound = swe3_design.bound_guarded_clear_oracle(operation, code, original, draft, issues)
    assert bound == {"oracle": f"Under the specification's call condition, reach {macro} with {first} and {second} clear. "
                               f"Observe that {result} is 0 after the helper call. Locator: delivered "
                               f"software/driver.c#{operation}:L10-L14 and delivered software/driver.h#{macro}:L20-L28."}
    different = {"response": original["response"].replace("ENABLE", "ACTIVE")}
    assert swe3_design.bound_guarded_clear_oracle(operation, code, different, draft, issues) is None
    wrong_guard = {**helper, "text": helper["text"].replace("== 0UL", "!= 0UL", 1)}
    assert swe3_design.bound_guarded_clear_oracle(operation, {**code, "support": [wrong_guard]}, original, draft, issues) is None
    assert swe3_design.bound_guarded_clear_oracle(operation, code, original, draft, [*issues, "OTHER"]) is None


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
def test_swe3_oracle_locators_restore_the_exact_owning_c_operation(family):
    operation = f"HAL_{family}_Stop_IT"
    partial = f"HAL_{family}"
    alias = f"{partial}.Stop_IT"
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14"}
    broken = {"oracle": f"Observe the selected channel return. Locator: C source driver.c, {alias}."}
    issues = [f"SWE3_VENDOR_IDENTIFIER:{partial}:use the exact sealed C or architecture identifier"]
    bound = swe3_design.bound_oracle_operation_separator(operation, code, broken, issues)
    assert bound == {"oracle": broken["oracle"].replace(alias, operation)}
    wrong_file = {"oracle": broken["oracle"].replace("driver.c", "other.c")}
    assert swe3_design.bound_oracle_operation_separator(operation, code, wrong_file, issues) is None
    wrong_operation = {"oracle": broken["oracle"].replace("Stop_IT", "Start_IT")}
    assert swe3_design.bound_oracle_operation_separator(operation, code, wrong_operation, issues) is None
    assert swe3_design.bound_oracle_operation_separator(operation, code, broken, [*issues, "OTHER"]) is None


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
def test_swe3_amendment_preserves_a_call_event_and_recovers_a_digest_bound_authority(family):
    operation = f"HAL_{family}_Stop"
    path = "software/driver.c"
    locator = f"{operation}:L10-L14"
    code = {"path": path, "locator": locator, "text": f"void {operation}(void) {{}}", "sha256": "a" * 64}
    excerpt_digest = swe3_design.sha256_bytes(code["text"].encode())
    alias = f"HAL_{family}_On Stop"
    draft = {"form": "unconditional", "condition": "the operation runs on the selected port",
             "response": "report the inactive state", "requirements": [],
             "authority": f"{path}#{alias}:L10-L14 (SHA-256 {excerpt_digest[:12]})",
             "oracle": f"Observe the inactive-state return at {path}#{operation}."}
    with pytest.raises(ValueError, match="SWE3_USPEC_CONDITION:") as diagnostic:
        swe3_design.spec_item(operation, draft, code)
    issues = [str(diagnostic.value)]
    revised = swe3_design.bound_amendment_invocation_event(operation, code, {"items": [draft]}, issues)["items"][0]
    assert revised == {**draft, "form": "when", "authority": draft["authority"].replace(alias, operation)}
    assert "source excerpt SHA-256 " + excerpt_digest in swe3_design.spec_item(operation, revised, code)["authority"]
    feature = {**draft, "condition": "the hardware includes a selectable channel"}
    assert swe3_design.bound_amendment_invocation_event(operation, code, {"items": [feature]}, issues) is None
    stale = {**draft, "authority": draft["authority"].replace(excerpt_digest[:12], "b" * 12)}
    assert swe3_design.bound_amendment_invocation_event(operation, code, {"items": [stale]}, issues)["items"][0] == {
        **stale, "form": "when",
    }


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
def test_swe3_amendment_repairs_an_ears_join_and_exact_paired_source_path(family):
    operation = f"HAL_{family}_Start"
    path = "software/driver.c"
    locator = f"{operation}:L10-L14"
    code = {"path": path, "locator": locator, "text": f"void {operation}(void) {{}}", "sha256": "a" * 64}
    broken = {"form": "complex", "condition": "where the device has a trigger, and if the port is enabled",
              "response": "report the active state", "requirements": [],
              "authority": f"inputs/{path}#{locator} (SHA-256 {code['sha256']})",
              "oracle": f"Observe the active-state return at inputs/{path}#{operation}."}
    with pytest.raises(ValueError, match="SWE3_USPEC_FORM:complex:") as diagnostic:
        swe3_design.spec_item(operation, broken, code)
    issues = [str(diagnostic.value)]
    revised = swe3_design.bound_amendment_clause_join(operation, code, {"items": [broken]}, issues)["items"][0]
    assert revised == {**broken, "condition": "where the device has a trigger, if the port is enabled",
                       "authority": broken["authority"].removeprefix("inputs/"),
                       "oracle": broken["oracle"].replace("inputs/", "", 1)}
    assert "delivered file SHA-256 " + code["sha256"] in swe3_design.spec_item(operation, revised, code)["authority"]
    assert swe3_design.bound_amendment_clause_join(operation, code, {"items": [broken]}, ["OTHER_ISSUE"]) is None
    partial_citation = {**broken, "authority": broken["authority"].replace("L10-L14", "L10-L12")}
    retained = swe3_design.bound_amendment_clause_join(operation, code, {"items": [partial_citation]}, issues)["items"][0]
    assert retained["authority"] == partial_citation["authority"] and retained["oracle"] == partial_citation["oracle"]


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
def test_swe3_successor_replays_authored_specs_without_awarding_inspection_credit(tmp_path, monkeypatch, family):
    root = tmp_path / "current" / "detailed-design"
    previous = tmp_path / "prior" / "detailed-design"
    exact, missing, changed, future = (f"{family}_{operation}" for operation in ("Start", "Stop", "Reset", "Query"))
    operations = (exact, missing, changed, future)
    uid = "SWU-HAL-01"
    unit = {"id": uid, "component": f"HAL_{family}", "operations": [
        {"operation": operation, "scenario": f"SC_{index}"} for index, operation in enumerate(operations, 1)
    ]}
    order = {"order_sha256": tasks.identity("new"), "work_order": "new", "scope_count": len(operations), "units": [unit],
             "previous": str(previous),
             "input_receipt": "architecture", "profile_sha256": "profile", "criteria_sha256": "criteria",
             "roles": {"author": "author", "inspector": "inspector"}}
    earlier = {**order, "order_sha256": tasks.identity("earlier"), "work_order": "earlier", "previous": None}
    bundle = {"units": [unit], "functions": {op: op for op in operations}, "handoff": {"design": {"interfaces": {}}},
              "catalog": {op: {"path": "driver.c", "sha256": "c" * 64, "locator": op} for op in operations}}
    criteria = {"uspec_quality": {"individual": [{"id": "IQ-01"}]}}
    runner = object.__new__(tasks.TaskRunner)
    runner.previous = previous
    contract = {"answer": {}, "receipt_sha256": "a" * 64}
    author = {"answer": {"items": [{"statement": "Device behavior", "requirements": []}]}, "receipt_sha256": "b" * 64}
    for op in operations:
        scope = f"{uid}-{op}"
        swe3_phase.checkpoint(previous, earlier, scope, "operation-contract", lambda: contract)
        if op != future:
            swe3_phase.checkpoint(previous, earlier, scope, "operation-specifications", lambda: author)

    replayed, inspected = [], []

    def replay(_, __, ___, op, current):
        assert tasks.CHECKPOINT_IMPORT.get() and current == contract
        replayed.append(op)
        if op == missing:
            raise tasks.CheckpointImportMiss(op)
        return author if op == exact else {**author, "receipt_sha256": "d" * 64}

    def inspection(_, __, op, *args, reuse_only=False, **kwargs):
        assert reuse_only
        inspected.append(op)
        return {}

    monkeypatch.setattr(swe3_order, "load_order", {root: order, previous: earlier}.__getitem__)
    monkeypatch.setattr(swe3_design, "design_operation", lambda *args: contract)
    monkeypatch.setattr(swe3_design, "inherited_reviewed_specs", lambda *args: {})
    monkeypatch.setattr(swe3_design, "spec_operation", replay)
    monkeypatch.setattr(swe3_review, "inspect_operation_items", inspection)
    with tasks.native_batch():
        imported = import_checkpoints(root, order, bundle, criteria, runner)

    assert replayed == [exact, missing, changed]
    assert inspected == [exact]
    assert imported[uid] == {"contracts": 4, "authored": 1, "reviewed": 0, "approved": 0, "findings": 0}
    assert swe3_phase.checkpoint(root, order, f"{uid}-{exact}", "operation-specifications") == author
    assert {path.name for path in (root / "stages").glob("*-operation-specifications.json")} == {
        f"unit-{uid}-{exact}-operation-specifications.json",
    }
    assert not list((root / "stages").glob("*review.json"))


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
@pytest.mark.parametrize("partial", [False, True])
def test_swe3_successor_imports_a_later_unit_before_an_earlier_repair(tmp_path, monkeypatch, family, partial):
    root = tmp_path / "current" / "detailed-design"
    previous = tmp_path / "prior" / "detailed-design"
    first, later = f"{family}_Init", f"{family}_Stop"
    units = [
        {"id": f"SWU-HAL-{index:02}", "component": f"HAL_{family}",
         "operations": [{"operation": op, "scenario": f"SC_{index}"}]}
        for index, op in enumerate((first, later), 1)
    ]
    order = {"order_sha256": tasks.identity("new"), "work_order": "new", "scope_count": 2, "units": units,
             "previous": str(previous), "input_receipt": "architecture", "profile_sha256": "profile",
             "criteria_sha256": "criteria", "roles": {"author": "author", "inspector": "inspector"}}
    old = {**order, "order_sha256": tasks.identity("old"), "work_order": "old", "previous": None}
    bundle = {"units": units, "functions": {op: op for op in (first, later)}, "handoff": {"design": {"interfaces": {}}},
              "catalog": {op: {"path": "driver.c", "sha256": "c" * 64, "locator": op} for op in (first, later)}}
    criteria = {"uspec_quality": {"individual": [{"id": "IQ-01"}], "set": [{"id": "SQ-01"}]}}
    runner = object.__new__(tasks.TaskRunner)
    runner.previous = previous
    monkeypatch.setattr(swe3_order, "load_order", {root: order, previous: old}.__getitem__)
    contract = {"answer": {}, "receipt_sha256": "a" * 64}
    for unit in units:
        op = unit["operations"][0]["operation"]
        swe3_phase.checkpoint(previous, old, f"{unit['id']}-{op}", "operation-contract", lambda: contract)

    def verify_contract(_, __, unit, op):
        if op == first and tasks.CHECKPOINT_IMPORT.get():
            raise tasks.CheckpointImportMiss(op)
        return contract

    def specification(count):
        return {"answer": {"items": [{"statement": f"Device behavior {index}", "requirements": []}
                                     for index in range(count)]}, "receipt_sha256": "b" * 64}

    reusable = specification(3)
    monkeypatch.setattr(swe3_design, "design_operation", verify_contract)
    monkeypatch.setattr(swe3_design, "inherited_reviewed_specs", lambda *args: {later: reusable})
    def review_cached(runner, unit, operation, contract, items, *args, reuse_only=False, **kwargs):
        found = {spec: {"IQ-01": {"status": "PASS"}} for spec in items if not partial or not spec.endswith("003")}
        if found.keys() != items.keys() and not reuse_only:
            raise tasks.CheckpointImportMiss(operation)
        return found

    monkeypatch.setattr(swe3_review, "inspect_operation_items", review_cached)
    monkeypatch.setattr(swe3_review, "inspect_specification_set", lambda *args, **kwargs: {"SQ-01": {"status": "PASS"}})
    with tasks.native_batch(0), pytest.raises(tasks.ContinueStage):
        import_checkpoints(root, order, bundle, criteria, runner)
    assert not (root / "stages/unit-series-successor-import.json").exists()
    with tasks.native_batch():
        imported = import_checkpoints(root, order, bundle, criteria, runner)

    assert not (root / "stages" / f"unit-SWU-HAL-01-{first}-operation-contract.json").exists()
    if partial:
        scope, name = f"SWU-HAL-02-{later}", "imported-item-verdicts"
        assert not (root / "stages/unit-SWU-HAL-02-specification-review.json").exists()
        assert not (root / "stages" / f"unit-{scope}-independent-specification-review.json").exists()
        assert swe3_phase.checkpoint(root, order, scope, name) == {
            "specification": reusable["receipt_sha256"],
            "items": {f"USPEC-HAL-02-0100{index}": {"IQ-01": {"status": "PASS"}} for index in range(1, 3)},
        }
    else:
        scope, name = "SWU-HAL-02", "specification-review"
        assert swe3_phase.checkpoint(root, order, scope, name) == {
            "items": {f"USPEC-HAL-02-0100{index}": {"IQ-01": {"status": "PASS"}} for index in range(1, 4)},
            "set": {"SQ-01": {"status": "PASS"}},
        }
    counts = swe3_phase.checkpoint(root, order, "series", "successor-import")
    carried = 2 if partial else 3
    assert counts == {"contracts": 1, "authored": 3, "reviewed": carried, "approved": carried, "findings": 0}
    assert imported == {"SWU-HAL-01": dict.fromkeys(counts, 0), "SWU-HAL-02": counts}
    assert tasks.read(root / "floor-progress.json")["specification"]["reviewed"] == carried
    protected = root / "stages" / f"unit-{scope}-{name}.json"
    before = protected.read_bytes()
    with tasks.native_batch(0):
        assert import_checkpoints(root, order, bundle, criteria, runner) == imported

    tasks.save(root / "stages/decomposition.json", {"evidence": {"answer": {"units": [
        {"id": unit["id"], "needs_activity": False, "needs_state": False} for unit in units
    ]}}})
    status_samples = []

    def inspect_early(_, unit, operation, contract, items, *args, **kwargs):
        if operation != first:
            assert partial and operation == later and set(items) == {"USPEC-HAL-02-01003"}
        status = tasks.read(root / "status.json")
        status_samples.append(tuple(status[key] for key in ("authored", "reviewed", "approved", "findings")))
        return {item: {"IQ-01": {"status": "FINDING" if item.endswith("001") else "PASS"}} for item in items}

    monkeypatch.setattr(swe3_design, "spec_operation", lambda *args: specification(2))
    monkeypatch.setattr(swe3_design, "design_view", lambda *args, **kwargs: {
        "answer": {"plantuml": "@startuml\n@enduml\n", "rationale": "Fixture evidence"},
    })
    monkeypatch.setattr(swe3_review, "inspect_operation_items", inspect_early)
    monkeypatch.setattr(swe3_review, "inspect_design_views", lambda *args, **kwargs: {})
    with tasks.native_batch():
        swe3_phase.staged_design(root, order, bundle, criteria, runner)
    expected_samples = [(5, carried, carried, 0), (5, carried + 1, carried, 1)]
    if partial:
        expected_samples.append((5, 4, 3, 1))
    assert status_samples == expected_samples
    status = tasks.read(root / "floor-progress.json")["specification"]
    assert tuple(status[key] for key in ("authored", "reviewed", "approved", "findings")) == (5, 5, 4, 1)
    assert protected.read_bytes() == before


@pytest.mark.parametrize("response", [
    {"correction": "f" * 64, "accepted": True},
    {"correction": "f" * 64, "accepted": False},
    {"correction": "f" * 64, "accepted": 1},
    {"correction": "0" * 64, "accepted": True},
    {"correction": "f" * 64, "accepted": True, "authority": "different"},
])
def test_swe3_verified_correction_requires_an_exact_author_confirmation(tmp_path, monkeypatch, response):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    fields = {"items": ["sealed source"]}
    completed = []

    class Recovery:
        scope = {"operation": "Unit_Reset"}

        def permission(self, key):
            return {"correction": "f" * 64, "answer": fields}

        def completed(self, key, receipt):
            completed.append(receipt)

    runner.draft_recovery = Recovery()
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    def call(packet, *, timeout=None, **_):
        assert timeout == 180 and packet["output_reserve"] == 1500
        return {"errors": [], "doc": response}

    monkeypatch.setattr(tasks.structured, "call", call)
    def run():
        return runner.perform("author", "attribute-init", "Correct one authority.", [],
                              tasks.obj(items=tasks.array(tasks.TEXT, 1)), lambda answer: [])

    if response == {"correction": "f" * 64, "accepted": True} and response["accepted"] is True:
        receipt = run()
        assert receipt["answer"] == fields and receipt["confirmed_correction"] == "f" * 64
        assert completed == [receipt["receipt_sha256"]]
    else:
        with pytest.raises(ValueError, match="SWE3_DRAFT_RECOVERY_CORRECTION_SCOPE"):
            run()
        assert not completed and not list((tmp_path / "tasks/attribute-init").glob("[a-f0-9]" * 64 + ".json"))
        visit = next((tmp_path / "tasks" / "attribute-init").glob("*.visit-1.json"))
        expected = "f" * 64 if response == {"correction": "f" * 64, "accepted": False} else None
        assert tasks.read(visit).get("declined_verified_correction") == expected


@pytest.mark.parametrize("family", ["Counter", "Serial", "Converter"])
def test_swe3_invalid_maintainer_correction_reopens_the_retained_draft(tmp_path, monkeypatch, family):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    task = f"declare-{family}-static"
    order = {"order_sha256": "a" * 64, "work_order": "WO-TEST"}
    recovery = DraftRecovery(tmp_path, order)
    runner.draft_recovery = recovery
    issue = "SWE3_VENDOR_IDENTIFIER:UnknownHelper:use the exact sealed C or architecture identifier"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    monkeypatch.setattr(tasks.structured, "call", lambda *a, **k: {
        "errors": [], "doc": {"items": ["UnknownHelper"]},
    })

    def run():
        with recovery.scoped("static_design", "SWU-HAL-01"):
            return runner.perform("author", task, "Check the optional declarations.", [],
                                  tasks.obj(items=tasks.array(tasks.TEXT, 1)), lambda _: [issue])

    with pytest.raises(DeferredDraft):
        run()
    request_path = next((tmp_path / "draft-recovery").glob("*/request.json"))
    initial = tasks.read(request_path)
    grant = {"request": initial["sha256"], "correction": "f" * 64, "answer": {"items": ["WrongReplacement"]}}
    monkeypatch.setattr(recovery, "permission", lambda _: grant)
    monkeypatch.setattr(tasks.structured, "call", lambda *a, **k: pytest.fail("Invalid correction reached the author"))

    with pytest.raises(DeferredDraft):
        run()
    resumed = tasks.read(request_path)
    assert resumed["state"] == "NEEDS_VERIFIED_REPAIR" and resumed["generation"] == 2
    assert resumed["scope"] == initial["scope"] and resumed["issues"] == [issue]
    assert resumed["proposal"] == initial["proposal"]
    assert not list((tmp_path / "tasks" / task).glob("[a-f0-9]" * 64 + ".json"))


def test_scoped_repair_summary_recognizes_exact_consumed_author_checkpoint(tmp_path):
    order = {"order_sha256": "a" * 64}
    key = "b" * 64
    unit, operation = "SWU-LL-07", "Driver_Stop"
    scope = {"stage": "specification", "unit": unit, "operation": operation}
    recovery = tmp_path / "draft-recovery" / key
    request = {"order": order["order_sha256"], "key": key, "scope": scope, "task": "correct-source-reference",
               "issues": ["SWE3_USPEC_AUTHORITY_UNRESOLVED:missing locator"], "started_epoch": time.time() - 30,
               "state": "NEEDS_VERIFIED_REPAIR"}
    request["sha256"] = tasks.identity(request)
    tasks.save(recovery / "request.json", request)
    repaired = {"receipt_sha256": "c" * 64}
    proof = {"order": order["order_sha256"], "request": request["sha256"], "scope": scope, "receipt": repaired["receipt_sha256"]}
    proof["sha256"] = tasks.identity(proof)
    tasks.save(recovery / "qualified-operation.json", proof)
    swe3_phase.checkpoint(tmp_path, order, f"{unit}-{operation}", "operation-specifications", lambda: repaired)
    assert summary(tmp_path, order)[0]["state"] == "REPAIR_READY"

    aggregate = tmp_path / "stages" / f"unit-{unit}-specifications.json"
    swe3_phase.checkpoint(tmp_path, order, unit, "specifications", lambda: {operation: {"receipt_sha256": "d" * 64}})
    assert summary(tmp_path, order)[0]["state"] == "REPAIR_READY"
    aggregate.unlink()
    swe3_phase.checkpoint(tmp_path, order, unit, "specifications", lambda: {operation: repaired})
    assert summary(tmp_path, order)[0]["state"] == "RECOVERED"
    assert not (recovery / "completed.json").exists()
    damaged = tasks.read(aggregate)
    damaged["sha256"] = "e" * 64
    tasks.save(aggregate, damaged)
    assert summary(tmp_path, order)[0]["state"] == "REPAIR_READY"


def test_macro_reference_repair_requires_a_unique_delivered_invocation():
    issue = "SWE3_VENDOR_IDENTIFIER:__TYPED_RELEASE:use the exact sealed C identifier"
    assert swe3_design.operation_macro_bindings("__VENDOR_RELEASE(handle);", [issue]) == {
        "__TYPED_RELEASE": "__VENDOR_RELEASE",
    }
    assert swe3_design.operation_macro_bindings("__VENDOR_RELEASE;", [issue]) == {}
    assert swe3_design.operation_macro_bindings("__VENDOR_RELEASE(handle); __OTHER_RELEASE(handle);", [issue]) == {}


def test_authority_correction_retains_the_approved_scenario_and_prior_interfaces():
    original = "SC_DRIVER_03. IF_DRIVER_LOCK. IF_UNAPPROVED."
    approved = {"IF_DRIVER_LOCK", "IF_DRIVER_DMA"}
    corrected = swe3_design.retain_architecture_authority(original, "Delivered function.", "SC_DRIVER_03", approved,
                                                         derived=True)
    assert corrected == "Delivered function. Approved architecture scenario SC_DRIVER_03. Approved interface IF_DRIVER_LOCK."
    assert swe3_design.retain_architecture_authority(original, corrected, "SC_DRIVER_03", approved,
                                                    derived=True) == corrected


def test_reference_repair_can_include_an_independently_rejected_oracle():
    row = {"authority": "Unresolved source digest.", "oracle": "Observe the unsupported register."}
    issues = ["SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:use the approved source",
              "SWE3_USPEC_REGISTER_SCOPE:choose registers from the approved input"]
    assert swe3_design.reference_repair_scope(row, issues, {"oracle"}) == {"authority": None, "oracle": None}
    assert swe3_design.reference_repair_scope(row, issues) == {}


def test_native_gateway_contention_yields_with_the_same_task_checkpoint(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.run, runner.ws, runner.previous = tmp_path, tmp_path, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "fixture"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    candidates = iter([{"errors": ["CALL_REFUSED:admission_wait_timeout"]}, {"errors": [], "doc": {"authority": "sealed"}}])
    monkeypatch.setattr(tasks.structured, "call", lambda *a, **k: next(candidates))
    monkeypatch.setattr(tasks.time, "sleep", lambda seconds: None)
    with tasks.native_batch(), pytest.raises(tasks.ContinueStage):
        runner.perform("author", "bind-authority", "Cite the source", [], tasks.obj(authority=tasks.TEXT), lambda _: [])
    assert not list((tmp_path / "tasks/bind-authority").glob("*.visit-2.json"))
    assert tasks.read(tmp_path / "activity.json")["state"] == "WAITING_FOR_GATEWAY"
    with tasks.native_batch():
        receipt = runner.perform("author", "bind-authority", "Cite the source", [], tasks.obj(authority=tasks.TEXT), lambda _: [])
    assert receipt["answer"] == {"authority": "sealed"}
    attempts = sorted((tmp_path / "tasks/bind-authority").glob("*.visit-*.json"))
    assert [tasks.read(path)["result"] for path in attempts] == ["WAITING_FOR_GATEWAY", "VALID"]


def test_qualified_operation_publishes_only_new_receipts_and_one_checkpoint(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    publish = runpy.run_path(str(REPO_ROOT / "tools/swe3_scoped_operation_repair.py"))["publish_repair"]
    detail, staged = tmp_path / "detail", tmp_path / "staged"
    key = tasks.identity("correction")
    proposal = {"key": key, "task": "correct-reference", "role": "swe3-author", "answer": {"authority": "verified"}}
    correction = {**proposal, "receipt_sha256": tasks.identity(proposal)}
    relative = f"tasks/correct-reference/{key}.json"
    unrelated = detail / "stages/unit-SWU-Other-specification-review.json"
    tasks.save(unrelated, {"evidence": "prior independent review"})
    before = unrelated.read_bytes()
    order = {"order_sha256": tasks.identity("order")}
    intent = {"request": "current request", "scope": {"unit": "SWU-01", "operation": "Init"}, "capa": "CAPA-TEST",
              "source": "qualified runtime", "sha256": "qualified intent", "native": "original run", "key": key}
    result = {"receipt_sha256": tasks.identity("validated specification")}
    tasks.save(staged / relative, correction)
    proof = publish(detail, staged, order, "SWU-01-Init", result, correction, intent)
    assert proof["native"] == "original run" and proof["receipt"] == result["receipt_sha256"]
    assert swe3_phase.checkpoint(detail, order, "SWU-01-Init", "operation-specifications") == result
    assert unrelated.read_bytes() == before and not (detail / "offline_review.json").exists()
    replacement = {**proposal, "answer": {"authority": "different"}}
    tasks.save(staged / relative, {**replacement, "receipt_sha256": tasks.identity(replacement)})
    with pytest.raises(ValueError, match="SWE3_SCOPED_REPAIR_WOULD_REPLACE_RECEIPT"):
        publish(detail, staged, order, "SWU-01-Init", result, correction, intent)
    assert tasks.read(detail / relative) == correction


def test_qualified_checkpoint_slot_releases_the_same_native_run_after_a_failed_repair(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import swe3_qualification_window as window

    entry = runpy.run_path(str(REPO_ROOT / "tools/swe3_scoped_operation_repair.py"))["run_at_checkpoint"]
    native = "native-id"
    marker = tmp_path / "continuation.json"
    tasks.save(marker, {"phase": "IDLE"})
    controls = []
    status = {"state": "running"}

    class Station:
        lane = worker = tmp_path
        marker = tmp_path / "continuation.json"

        def __init__(self, _):
            pass

        def native_pid(self):
            return 42

        def window(self):
            return {"deadline": time.time() + 3600}

        def control(self, action, rid):
            controls.append((action, rid))
            status["state"] = "paused" if action == "pause" else "running"

    monkeypatch.setattr(window, "Station", Station)
    monkeypatch.setattr(window, "native_status", lambda lane, rid: status["state"])
    monkeypatch.setitem(entry.__globals__, "load_order", lambda path: {"work_order": "original-order"})
    monkeypatch.setitem(entry.__globals__, "authorize_runtime", lambda *a: None)
    gateway = {"configured": False}

    def preflight(*_):
        if not gateway["configured"]:
            raise ValueError("SWE3_LOCAL_GPU_GATEWAY_REQUIRED")

    monkeypatch.setitem(entry.__globals__, "ScopedAuthor", preflight)

    def failed_repair(command, **kwargs):
        assert status["state"] == "paused" and command[0] == "nsenter"
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", failed_repair)
    with pytest.raises(ValueError, match="SWE3_LOCAL_GPU_GATEWAY_REQUIRED"):
        entry(tmp_path, tmp_path, tmp_path / "intent.json", {"native": native, "checkpoint_slot": native},
              tmp_path, tmp_path / "window.json")
    assert not controls and status["state"] == "running"
    gateway["configured"] = True
    with pytest.raises(subprocess.CalledProcessError):
        entry(tmp_path, tmp_path, tmp_path / "intent.json", {"native": native, "checkpoint_slot": native},
              tmp_path, tmp_path / "window.json")
    assert controls == [("pause", native), ("unpause", native)] and status["state"] == "running"


@pytest.mark.parametrize(("family", "requires_maintainer"), [("TIM", False), ("SPI", True), ("NEW_DRIVER", False)])
def test_stalled_draft_resumes_after_independent_work_without_reopening_approvals(tmp_path, monkeypatch, family,
                                                                                requires_maintainer):
    work_order = f"WO-SWE3-{family}-RECOVERY-01"
    root = tmp_path / work_order / "detailed-design"
    units = [
        {"id": "SWU-HAL-01", "component": f"HAL_{family}", "operations": [
            {"operation": "Init", "scenario": "SC-01"}, {"operation": "Reset", "scenario": "SC-02"},
            {"operation": "ReadState", "scenario": "SC-04"},
        ]},
        {"id": "SWU-LL-01", "component": f"LL_{family}", "operations": [
            {"operation": "Enable", "scenario": "SC-03"},
        ]},
    ]
    checks = review_profile()
    body = {"work_order": work_order, "phase": "SWE.3", "through": "handoff", "scope_count": 4,
            "units": units, "staged_review_version": 1,
            "progress_steps": swe3_order.staged_progress(checks["progress"])}
    order = {**body, "order_sha256": tasks.identity(body)}
    tasks.save(root / "order.json", order)
    tasks.save(root / "stages/decomposition.json", {"evidence": {"answer": {"units": [
        {"id": unit["id"], "needs_activity": False, "needs_state": False} for unit in units
    ]}}})
    bundle = {"units": units, "functions": {op: {} for op in ("Init", "Reset", "ReadState", "Enable")},
              "catalog": {op: {"path": f"{family.lower()}.c", "locator": op, "sha256": "seal"}
                          for op in ("Init", "Reset", "ReadState", "Enable")}, "handoff": {"design": {"interfaces": {}}}}
    workspace = root.parent / "workspace"
    (workspace / ".forge-run").mkdir(parents=True)
    (workspace / ".forge-run/fabro_run_id").write_text("native-original")
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = workspace, root, None
    runner.roles, runner.intake = {"author": "local-author"}, {}
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 2},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    calls = []

    def author_response(packet, **kwargs):
        calls.append(packet)
        assigned = any("supervisor-assigned" in instruction for instruction in packet["criteria"])
        corrections = [row for row in packet["sources"] if row["path"] == "validated-scoped-correction"]
        if corrections:
            correction, = corrections
            doc = json.loads(correction["text"])
            assert doc == {"authority": "sealed source"}
            assert packet["output_schema"]["properties"]["authority"]["enum"] == ["sealed source"]
            return {"errors": [], "doc": doc}
        repaired = assigned and not requires_maintainer
        return {"errors": [], "doc": {"authority": "sealed source" if repaired else "invented source"}}

    def specification(run, _, unit, op, receipt):
        authority = "sealed source"
        if op == "Init":
            fixed = run.perform("author", "attribute-init", "Correct one authority.", [], tasks.obj(authority=tasks.TEXT),
                                lambda proposal: [] if proposal["authority"] == authority else
                                ["SWE3_USPEC_AUTHORITY_UNRESOLVED:use the approved source"])
            authority = fixed["answer"]["authority"]
        return {"answer": {"items": [{"statement": op, "requirements": [], "authority": authority, "oracle": "Observe."}]}}

    def item_review(_, __, operation, ___, items, *args, **kwargs):
        calls.append(("inspect", operation))
        if operation == "ReadState":
            progress = tasks.read(root / "floor-progress.json")["specification"]
            assert (progress["operation"], progress["reviewed"], progress["approved"]) == ("ReadState", 1, 1)
        return {key: {"IQ-01": {"status": "PASS"}} for key in items}

    monkeypatch.setattr(tasks.structured, "call", author_response)
    monkeypatch.setattr(swe3_phase.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(swe3_phase.design, "design_operation", lambda *a: {"answer": {}, "receipt_sha256": "contract"})
    monkeypatch.setattr(swe3_phase.design, "inherited_reviewed_specs", lambda *a: {})
    monkeypatch.setattr(swe3_phase.design, "spec_operation", specification)
    monkeypatch.setattr(swe3_phase.design, "design_view", lambda *a, **k: {
        "answer": {"plantuml": "@startuml\n@enduml\n", "rationale": "sealed"},
    })
    monkeypatch.setattr(swe3_review, "inspect_operation_items", item_review)
    monkeypatch.setattr(swe3_review, "inspect_specification_set", lambda *a, **k: {"SQ-01": {"status": "PASS"}})
    monkeypatch.setattr(swe3_review, "inspect_design_views", lambda *a, **k: {"view": {"status": "PASS"}})

    with tasks.native_batch():
        with pytest.raises(tasks.ContinueStage):
            swe3_phase.staged_design(root, order, bundle, checks, runner)
    assert (root / "stages/unit-SWU-HAL-01-Reset-operation-specifications.json").is_file()
    assert not (root / "stages/unit-SWU-HAL-01-specification-review.json").exists()
    approved_path = root / "stages/unit-SWU-LL-01-specification-review.json"
    approved = approved_path.read_bytes()
    assert len(calls) == 6 and calls[-3:] == [("inspect", "Reset"), ("inspect", "ReadState"), ("inspect", "Enable")]
    assert summary(root, order)[0]["state"] == "REQUESTED"
    floor = swe3_floor.view(root, 0, work_order)
    assert floor["state"] == "RUNNING" and floor["draft_recovery"][0]["operation"] == "Init"
    assert not (root / "offline_gap.json").exists()
    assert dispatch(root, order, "native-original") == 1
    assert dispatch(root, order, "native-original") == 0
    if requires_maintainer:
        with tasks.native_batch(), pytest.raises(tasks.ContinueStage):
            swe3_phase.staged_design(root, order, bundle, checks, runner)
        assert summary(root, order)[0]["state"] == "NEEDS_VERIFIED_REPAIR"
        assert dispatch(root, order, "native-original") == 0
        request_path, = (root / "draft-recovery").glob("*/request.json")
        request = tasks.read(request_path)
        correction = {"order": order["order_sha256"], "key": request["key"], "capa": "CAPA-TEST",
                      "request": request["sha256"], "answer": {"authority": "sealed source"}}
        correction_hash = tasks.identity(correction)
        tasks.save(request_path.with_name("maintainer-correction.json"), {**correction, "sha256": correction_hash})

        class Registry:
            verified = False

            def get(self, capa):
                assert capa == "CAPA-TEST"
                return {"root_cause_status": "VERIFIED" if self.verified else "HYPOTHESIS", "state": "EFFECTIVENESS_OBSERVING"}

            def links(self, capa, kind):
                assert capa == "CAPA-TEST"
                return [work_order] if kind == "WORK_ORDER" else ["sha256:" + correction_hash]

        registry = Registry()
        assert dispatch(root, order, "native-original", registry) == 0
        registry.verified = True
        assert dispatch(root, order, "native-original", registry) == 1
        assert dispatch(root, order, "native-original", registry) == 0
    with tasks.native_batch():
        result = swe3_phase.staged_design(root, order, bundle, checks, runner)
    assert set(result["operations"]) == {"Init", "Reset", "ReadState", "Enable"}
    assert summary(root, order)[0]["state"] == "RECOVERED"
    assert approved_path.read_bytes() == approved and calls.count(("inspect", "Enable")) == 1
    assert calls.count(("inspect", "Reset")) == calls.count(("inspect", "ReadState")) == 1
    assert len(list((root / "tasks/attribute-init").glob("*.visit-*.json"))) == (5 if requires_maintainer else 4)
    receipt, = (root / "tasks/attribute-init").glob("[a-f0-9]" * 64 + ".json")
    saved = tasks.checked_receipt(receipt, receipt.stem)
    assert saved["answer"] == {"authority": "sealed source"}
    assert not (root / "offline_review.json").is_file()


@pytest.mark.parametrize(
    ("profile_id", "candidate", "origin", "origin_binding", "expected"),
    [
        ("gpu", True, True, True, None),
        ("cpu", True, False, False, {}),
        ("cpu", True, True, False, "origin"),
        ("cpu", False, True, True, "origin"),
        ("cpu", False, True, False, None),
        ("cpu", False, False, False, None),
    ],
)
def test_native_entry_reaches_the_adapter_only_for_bound_cpu_work(tmp_path, profile_id, candidate, origin,
                                                                  origin_binding, expected):
    """C2a.3a: GPU and unbound work never call the native experiment adapter; a candidate names its origin."""
    work, original = tmp_path / "candidate", tmp_path / "original"
    for path, present in ((work, candidate), (original, origin_binding)):
        (path / ".forge-run").mkdir(parents=True)
        if present:
            (path / ".forge-run/durable-binding.json").write_text("{}")
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.profile = work, {"id": profile_id}
    if origin:
        runner.native_origin = original
    assert runner._native_entry() == ({"origin_ws": original} if expected == "origin" else expected)


def test_native_entry_without_the_attribute_matches_no_origin(tmp_path):
    (tmp_path / ".forge-run").mkdir()
    (tmp_path / ".forge-run/durable-binding.json").write_text("{}")
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.profile = tmp_path, {"id": "cpu"}
    assert not hasattr(runner, "native_origin") and runner._native_entry() == {}


def test_c2a3b_last_note_attempt_reads_only_this_keys_order_local_notes(tmp_path):
    assert tasks.last_note_attempt(tmp_path / "missing", "k") == 0
    assert tasks.last_note_attempt(tmp_path, "k") == 0
    for name in ("k.visit-1.json", "k.visit-3.json", "j.visit-9.json", "k.json", ".publish-x"):
        (tmp_path / name).write_text("{}")
    assert tasks.last_note_attempt(tmp_path, "k") == 3


def test_c2a3b_experimental_notes_are_published_once_and_ordinary_notes_still_replace(tmp_path):
    path = tmp_path / "notes" / "k.visit-1.json"
    note = {"task": "t", "attempt": 1, "request_id": "r1"}
    raw = tasks.canonical_json(note) + b"\n"
    tasks.save_note(path, note, True)
    status = path.stat()
    assert path.read_bytes() == raw and status.st_mode & 0o777 == 0o600 and status.st_nlink == 1
    assert not list(path.parent.glob(".publish-*"))
    tasks.save_note(path, note, True)
    assert path.read_bytes() == raw and path.stat().st_ino == status.st_ino
    with pytest.raises(ValueError, match="IMMUTABLE_ARTIFACT_CHANGED"):
        tasks.save_note(path, {**note, "request_id": "r2"}, True)
    assert path.read_bytes() == raw and not list(path.parent.glob(".publish-*"))
    tasks.save_note(path, {**note, "request_id": "r3"}, False)
    assert tasks.read(path)["request_id"] == "r3"
