import json

import pytest

from forge_factory.lrtx import swe3_rework as rework, swe3_vendor as vendor
from forge_factory.lrtx.swe3_tasks import save


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_item_repair_brief_binds_the_quote_source_trace_and_check(family):
    item_id, unit = "USPEC-HAL-02-02001", "SWU-HAL-02"
    operation = f"HAL_{family}_Configure"
    quote = "and release the handle lock"
    item = {
        "operation": operation, "unit": unit, "statement": f"The {operation} function shall update the register {quote}.",
        "oracle": "Observe the register and handle state.", "authority": "Delivered C and register description.",
        "requirements": ["SWR-003"],
    }
    source = {"path": f"software/hal/{family.lower()}.c", "locator": f"{operation}:L10-L14", "source_sha256": "a" * 64}
    interfaces = {"items": {item_id: item}, "operations": {operation: source}, "views": {}}
    criterion = {"id": "IQ-05", "criterion": "Specify one independently judgeable obligation."}
    criteria = {"uspec_quality": {"individual": [criterion]}}
    finding = {
        "finding_id": f"items/{item_id}/IQ-05", "group": "items", "scope_id": item_id, "target": item_id,
        "check": "IQ-05", "quotation": quote, "evaluation": "The register and lock actions can fail independently.",
        "required_action": "Split the register and lock obligations.", "revalidation": ["IQ-05"],
    }
    brief = rework.item_repair_brief(finding, interfaces, criteria)
    assert brief["fields_with_exact_quote"] == ["statement"] and brief["inspector_quote"] == quote
    assert brief["assigned_fields"] == ["statement"]
    assert brief["item"] == item_id and brief["operation"] == operation and brief["unit"] == unit
    assert brief["criterion"] == {"id": "IQ-05", "expected": criterion["criterion"]}
    assert brief["recheck"] == ["IQ-05"] and brief["preserve"]["swe1_trace"] == ["SWR-003"]
    assert brief["source"] == {"path": source["path"], "locator": source["locator"],
                               "sha256": source["source_sha256"], "item_authority": item["authority"]}
    unmatched = rework.item_repair_brief({**finding, "quotation": "outside the frozen item"}, interfaces, criteria)
    assert unmatched["fields_with_exact_quote"] == []
    assert rework.item_repair_brief({**finding, "group": "units"}, interfaces, criteria) is None
    trace_rule = {"id": "IQ-12", "criterion": "Keep the trace narrative and structured allocation consistent."}
    criteria["uspec_quality"]["individual"].append(trace_rule)
    trace_finding = {**finding, "check": "IQ-12", "target": f"{item_id} authority narrative and requirements field",
                     "quotation": "Delivered C", "revalidation": ["IQ-12"]}
    trace_brief = rework.item_repair_brief(trace_finding, interfaces, criteria)
    assert trace_brief["assigned_fields"] == ["authority", "requirements"]
    assert trace_brief["fields_with_exact_quote"] == ["authority"]
    assert trace_brief["current_swe1_trace"] == ["SWR-003"] and "swe1_trace" not in trace_brief["preserve"]


@pytest.mark.parametrize(("correction", "op"), [
    ("locator", "HAL_TIM_Base_DeInit"),
    ("terminology", "HAL_TIM_Base_DeInit"),
    ("duplicate word", "HAL_TIM_Base_DeInit"),
    ("duplicate word", "HAL_SPI_DeInit"),
])
def test_exact_uspec_repair_preserves_unrelated_fields(tmp_path, monkeypatch, correction, op):
    uid, sid = "SWU-HAL-10", "USPEC-HAL-10-01001"
    parent = "SWR-007"
    old, new = "STM32N657xx.h __HERQ_TIMER_DISABLE", "stm32n6xx_hal_tim.h __HAL_TIM_DISABLE (L1283-L1292)"
    item = {"statement": f"When the timer has no active output, the {op} function shall clear CEN.",
            "oracle": f"Read CEN. Locator {old}.", "requirements": [parent], "authority": op}
    before = {"operations": {op: {"id": uid}}, "views": {}, "items": {sid: {**item, "unit": uid, "operation": op}}}
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", before)
    save(tmp_path / vendor.REPORT, {"applicable": False})
    for stage, evidence in {
        "detailed_design": {"operations": {op: {"answer": {}}}}, "decomposition": {},
        "specification": {op: {"answer": {"items": [item]}, "receipt_sha256": "original-spec"}},
    }.items():
        save(tmp_path / f"stages/{stage}.json", {"evidence": evidence})
    order = {"order_sha256": "bound-order", "units": [{"id": uid, "operations": [{"operation": op}]}]}
    finding = {"group": "items", "check": "IQ-08", "scope_id": sid, "finding_id": f"items/{sid}/IQ-08",
               "action": f"Replace the oracle locator '{old}' with '{new}' to match the actual delivered macro in E08."}
    monkeypatch.setattr(rework.design, "operation_sources", lambda *_: {"direct": [{"id": parent}]})
    monkeypatch.setattr(rework.design, "op_material", lambda *_: [])
    corrected = {"oracle": item["oracle"].replace(old, new)}
    answer = corrected

    if correction == "terminology":
        old, new = "CMCRRx", "CCMR1/CCMR2/CCMR3"
        item.update(statement=f"The {op} function shall leave {old} unchanged.",
                    oracle=f"Compare the {old} values before and after the call.")
        before["items"][sid].update(item)
        save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", before)
        save(tmp_path / "stages/specification.json",
             {"evidence": {op: {"answer": {"items": [item]}, "receipt_sha256": "original-spec"}}})
        finding.update(classification="PRESENTATION", quotation="TIMx_CR1/CCMR1-3/CCER",
                       action="Replace 'CMCRRx' with 'CCMR1/CCMR2/CCMR3' (per E03) or 'CCMRx' "
                              "(per E14) in both the statement and the oracle to use the source-defined name.")
        assert rework.terminology_repair({**finding, "quotation": "CCER and DMAR"}, item) is None
        corrected = {key: item[key].replace(old, new) for key in ("statement", "oracle")}
        answer = {"replacement": new}
    elif correction == "duplicate word":
        item.update(statement=f"The {op} function shall report success.",
                    oracle="Invoke with an authorised authorised handle. Observe successful return.")
        before["items"][sid].update(item)
        save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", before)
        save(tmp_path / "stages/specification.json",
             {"evidence": {op: {"answer": {"items": [item]}, "receipt_sha256": "original-spec"}}})
        finding.update(check="IQ-11", classification="PRESENTATION", work_product="USPEC", target=f"{sid} oracle field",
                       action=f"Replace 'authorised authorised' with 'authorised' (or 'permitted') in the oracle text of {sid}.")
        corrected = answer = {"oracle": "Invoke with an authorised handle. Observe successful return."}
        assert rework.duplicate_oracle_word_repair({**finding, "classification": "TECHNICAL"}, item) is None
        assert rework.duplicate_oracle_word_repair(finding, {**item, "oracle": "authorised authorised authorised"}) is None
        _, allowed = rework.inputs_for(tmp_path, order, finding, {"manifest": {"code_mode": "READ_ONLY"}})
        assert {key: values for key, values in allowed.items() if values} == {"USPEC": {sid}}

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            assert task == f"repair-{op}-uspec"
            assert schema["required"] == list(answer)
            if correction == "terminology":
                assert schema["properties"]["replacement"]["enum"] == [new]
                assert verify({"replacement": "CCMRx"})
            else:
                assert verify({"oracle": corrected["oracle"] + " Unrelated change."})
                if correction == "duplicate word":
                    assert schema["properties"]["oracle"]["enum"] == [corrected["oracle"]]
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "author-receipt"}

    rework.repair_one(tmp_path, tmp_path, order, {"manifest": {"code_mode": "READ_ONLY"}}, Author(), finding,
                      {"action": "USPEC", "target": sid}, {"baseline": "parent"})
    result = json.loads((tmp_path / "stages/specification.json").read_bytes())["evidence"][op]
    assert result["answer"]["items"] == [{**item, **corrected}]


@pytest.mark.parametrize(("family", "check", "label"), [("TIM", "IQ-02", "oracle"), ("SPI", "IQ-06", "oracle field")])
def test_explicit_oracle_repair_preserves_the_obligation(tmp_path, monkeypatch, family, check, label):
    from forge_factory.lrtx import structured

    uid, sid = "SWU-HAL-03", "USPEC-HAL-03-01001"
    operation, parent = f"HAL_{family}_Start", "SWR-003"
    item = {"statement": f"When the instance is busy, the {operation} function shall leave its control register unchanged.",
            "oracle": "Call with an idle handle and verify the register changed.", "authority": "Delivered C L6-L8.",
            "requirements": [parent]}
    neighbor = {**item, "statement": f"The {operation} function shall preserve its error status."}
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", {
        "items": {sid: {**item, "operation": operation, "unit": uid}},
        "operations": {operation: {"id": uid}}, "views": {},
    })
    save(tmp_path / vendor.REPORT, {"applicable": False})
    save(tmp_path / "stages/detailed_design.json", {"evidence": {"operations": {operation: {"answer": {}}}}})
    save(tmp_path / "stages/decomposition.json", {"evidence": {}})
    save(tmp_path / "stages/specification.json", {
        "evidence": {operation: {"answer": {"items": [item, neighbor]}, "receipt_sha256": "original-spec"}},
    })
    bundle = {"manifest": {"code_mode": "READ_ONLY"}}
    order = {"order_sha256": "order", "units": [{"id": uid, "operations": [{"operation": operation}]}]}
    finding = {"group": "items", "scope_id": sid, "work_product": "USPEC", "check": check,
               "target": f"{sid} {label}", "required_action": "Use a busy handle and observe no change."}
    monkeypatch.setattr(rework.design, "operation_sources", lambda *_: {"direct": [{"id": parent}]})
    monkeypatch.setattr(rework.design, "op_material", lambda *_: [])
    _, allowed = rework.inputs_for(tmp_path, order, finding, bundle)
    assert {kind for kind in allowed if allowed[kind]} == {"USPEC", "DECISION"}
    assert not rework.assigned_oracle_only({**finding, "target": f"{sid} statement and oracle"})
    assert not rework.assigned_oracle_only({**finding, "target": f"{sid}9 oracle"})
    answer = {"oracle": "Call with a busy handle and verify the register did not change."}

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            assert role == "author" and task == f"repair-{operation}-uspec"
            assert schema["required"] == ["oracle"]
            assert structured.validate({**answer, "statement": "Unassigned modification."}, schema)
            assert not structured.validate(answer, schema) and not verify(answer)
            return {"answer": answer, "receipt_sha256": "author-receipt"}

    rework.repair_one(tmp_path, tmp_path, order, bundle, Author(), finding,
                      {"action": "USPEC", "target": sid}, {"baseline": "parent"})
    result = json.loads((tmp_path / "stages/specification.json").read_bytes())["evidence"][operation]
    assert result["answer"]["items"] == [{**item, **answer}, neighbor]


def test_digest_scope_repair_only_changes_the_authority_field(tmp_path, monkeypatch):
    from forge_factory.common import sha256_bytes

    uid, op, sid = "SWU-HAL-08", "SPI_Start", "USPEC-HAL-08-01001"
    text = "void SPI_Start(void) {}"
    excerpt = sha256_bytes(text.encode())
    whole_file = sha256_bytes(('#include "spi.h"\n' + text).encode())
    path, locator = "software/hal/spi.c", "SPI_Start:L6-L6"
    prior = {"statement": "The SPI_Start function shall report success.", "requirements": ["SWR-002"],
             "oracle": "Observe the expected success status.",
             "authority": f"{path}#{locator} (source excerpt SHA-256 {excerpt})"}
    operation = {"id": uid, "path": path, "locator": locator, "source_sha256": whole_file}
    code = {"path": path, "locator": locator, "sha256": whole_file, "text": text}
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", {
        "operations": {op: operation}, "items": {sid: {**prior, "unit": uid, "operation": op}}, "views": {},
    })
    save(tmp_path / vendor.REPORT, {"applicable": False})
    save(tmp_path / "stages/detailed_design.json", {"evidence": {"operations": {op: {"answer": {}}}}})
    save(tmp_path / "stages/decomposition.json", {"evidence": {"answer": {"units": []}}})
    save(tmp_path / "stages/specification.json", {"evidence": {op: {"answer": {"items": [prior]}, "receipt_sha256": "prior"}}})
    monkeypatch.setattr(rework.design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-002"}], "code": code})
    monkeypatch.setattr(rework.design, "op_material", lambda *_: [])
    finding = {"scope_id": sid, "group": "items", "check": "IQ-12", "target": f"{sid} authority SHA-256 field",
               "action": "Reconcile the SHA-256 and document the distinct hash scope."}
    order = {"order_sha256": "order", "units": [{"id": uid, "operations": [{"operation": op}]}]}
    bundle = {"manifest": {"code_mode": "READ_ONLY"}, "catalog": {op: code}}
    fixed = f"{prior['authority']}. The complete delivered file SHA-256 is {whole_file}."
    _, allowed = rework.inputs_for(tmp_path, order, finding, bundle)
    assert {key: values for key, values in allowed.items() if values} == {"USPEC": {sid}}

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            assert role == "author" and schema["required"] == ["authority"]
            assert schema["properties"]["authority"]["enum"] == [fixed]
            assert verify({"authority": "A different scope."})
            assert not verify({"authority": fixed})
            return {"answer": {"authority": fixed, "requirements": ["SWR-999"]}, "receipt_sha256": "trace-receipt"}

    rework.repair_one(tmp_path, tmp_path, order, bundle, Author(), finding,
                      {"action": "USPEC", "target": sid}, {"baseline": "frozen"})
    items = json.loads((tmp_path / "stages/specification.json").read_bytes())["evidence"][op]["answer"]["items"]
    assert items == [{**prior, "authority": fixed}]


def test_documentation_findings_cannot_offer_unqualified_vendor_edits(tmp_path):
    uid, item = "SWU-LL-13", "USPEC-LL-13-02001"
    counter_case, inline = "LL_TIM_SetCounter", "LL_TIM_EnableCounter"
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", {
        "operations": {counter_case: {"id": uid}, inline: {"id": uid}},
        "items": {item: {"unit": uid, "operation": inline}}, "views": {},
    })
    order = {"units": [{"id": uid}]}
    finding = {"scope_id": uid, "group": "units", "work_product": "CODE"}
    bundle = {"manifest": {"peripheral": "tim", "code_mode": "FIX_ALLOWED"}}
    hardware = tmp_path / vendor.REPORT
    save(hardware, {"applicable": False})
    _, allowed = rework.inputs_for(tmp_path, order, finding, bundle)
    assert allowed["CODE"] == set() and allowed["DECISION"] == {rework.gate.REPORT}
    save(hardware, {"applicable": True, "open_divergence": True,
                    "current": [{"operation": counter_case, "status": "DIVERGENCE"}]})
    assert rework.inputs_for(tmp_path, order, finding, bundle)[1]["CODE"] == {counter_case}
    assert rework.inputs_for(tmp_path, order, {**finding, "scope_id": item, "group": "items"}, bundle)[1]["CODE"] == set()
    assert rework.inputs_for(tmp_path, order, finding, {"manifest": {"peripheral": "spi", "code_mode": "FIX_ALLOWED"}})[1]["CODE"] == set()
    assert rework.inputs_for(tmp_path, order, finding, {"manifest": {"code_mode": "READ_ONLY"}})[1]["CODE"] == set()


@pytest.mark.parametrize("operation", ["LL_TIM_EnableCounter", "LL_SPI_Enable"])
def test_set_completeness_rework_appends_all_assigned_items_and_preserves_accepted_items(tmp_path, monkeypatch, operation):
    uid, existing = "SWU-LL-07", "USPEC-LL-07-01001"
    parent = "SWR-009"
    subject = {"id": uid, "operations": [{"operation": operation}]}
    order = {"order_sha256": "frozen-order", "units": [subject]}
    prior = {"statement": f"The {operation} function shall leave the device configuration unchanged.",
             "requirements": [parent], "oracle": "Compare the configuration.", "authority": "Delivered C."}
    before = {"operations": {name: {"id": uid, "detailed_design": {}} for name in (operation, "Other_Enable")}, "views": {},
              "items": {existing: {**prior, "unit": uid, "operation": operation}}}
    interface = tmp_path / "workproducts/SWE.3/operation_interfaces.json"
    save(interface, before)
    save(tmp_path / vendor.REPORT, {"applicable": False})
    for stage, evidence in {
        "detailed_design": {"operations": {operation: {"answer": {}}}}, "decomposition": {},
        "specification": {operation: {"answer": {"items": [prior]}, "receipt_sha256": "original-spec"}},
    }.items():
        save(tmp_path / f"stages/{stage}.json", {"evidence": evidence})
    finding = {"group": "sets", "check": "SQ-02", "scope_id": uid, "work_product": "USPEC",
               "finding_id": f"sets/{uid}/SQ-02", "target": existing,
               "action": f"Add USPECs for {operation} covering: (a) starting from disabled; (b) repeated enable."}
    bundle = {"manifest": {"code_mode": "READ_ONLY"}}
    _, allowed = rework.inputs_for(tmp_path, order, finding, bundle)
    assert {key: values for key, values in allowed.items() if values} == {
        "ADD_USPEC": {operation}, "DECISION": {rework.gate.REPORT},
    }
    assert not rework.set_addition_cases({**finding, "action": finding["action"].replace("(b)", "(c)")}, operation)
    monkeypatch.setattr(rework.design, "operation_sources", lambda *_: {"direct": [{"id": parent}]})
    monkeypatch.setattr(rework.design, "op_material", lambda *_: [])
    enabled = {"form": "when", "condition": "the peripheral is disabled", "response": "enable the peripheral",
               "requirements": [parent], "oracle": "Observe the enabled state.", "authority": "Delivered C."}
    repeated = {**enabled, "condition": "the peripheral is already enabled", "response": "retain its enabled state"}
    proposal = {"case_a": enabled, "case_b": repeated}
    plan = {"action": "ADD_USPEC", "target": operation}

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("repair-"):
                assert schema["required"] == list(proposal)
                assert verify({"case_a": enabled})[0].startswith("SWE3_ASSIGNED_OBLIGATIONS_REQUIRED")
                assert verify({"case_a": enabled, "case_b": enabled})
                answer = proposal
            else:
                excerpts = next(row["text"] for row in evidence if row["path"] == "exact-corrected-excerpts")
                assert set(json.loads(excerpts)["new_statements"]) == {"USPEC-LL-07-01002", "USPEC-LL-07-01003"}
                answer = {"corrected_excerpt_ref": "new_statements"}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "author-receipt"}

    rework.repair_one(tmp_path, tmp_path, order, bundle, Author(), finding, plan, {"baseline": "frozen"})
    after = json.loads((tmp_path / "stages/specification.json").read_bytes())["evidence"][operation]["answer"]["items"]
    assert after == [prior, rework.design.spec_item(operation, enabled), rework.design.spec_item(operation, repeated)]
    new = {f"USPEC-LL-07-0100{i}": {**item, "operation": operation} for i, item in enumerate(after[1:], 2)}
    checked = {**before, "items": {**before["items"], **new}}
    save(interface, checked)
    verification = {"baseline": "verified", "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}
    assert rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, verification, {}) == "author-receipt"
    save(interface, {**checked, "items": {**checked["items"], existing: {**before["items"][existing], "oracle": "Changed."}}})
    with pytest.raises(ValueError, match="SWE3_CORRECTION_CHANGED_PROTECTED_WORK"):
        rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, verification, {})
    checked["items"].pop("USPEC-LL-07-01003")
    save(interface, checked)
    with pytest.raises(ValueError, match="SWE3_ASSIGNED_OBLIGATIONS_REQUIRED"):
        rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, verification, {})


def test_author_checkoff_binds_the_candidate_and_selects_an_exact_changed_excerpt(tmp_path):
    item = "USPEC-HAL-10-01002"
    original = {"statement": "Handle NULL.", "oracle": "Observe the assertion handler."}
    fixed = "Assert when the non-null handle has an invalid Instance."
    before = {"operations": {}, "views": {}, "items": {item: original}}
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", {
        **before, "items": {item: {**original, "statement": fixed}},
    })
    baseline = "4c605d72db68" * 5 + "ff00"
    evidence = {"baseline": baseline, "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}
    finding = {"finding_id": f"items/{item}/IQ-02"}
    plan = {"action": "USPEC", "target": item}
    stamp = {"baseline": "frozen-parent"}

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            assert role == "author" and task.startswith("complete-checklist-")
            reported = json.loads(next(s["text"] for s in sources if s["path"] == "verified-tools"))
            assert reported["baseline"] == baseline
            assert kwargs["repair"] == {**stamp, "verified_candidate": baseline}
            assert "verified_baseline" not in schema["properties"]
            excerpts = json.loads(next(s["text"] for s in sources if s["path"] == "exact-corrected-excerpts"))
            assert excerpts == {"statement": fixed}
            assert schema["properties"]["corrected_excerpt_ref"]["enum"] == ["statement"]
            answer = {"authority": "Delivered HAL implementation", "corrected_excerpt_ref": "statement",
                      "observed_result": "Invalid-instance assertion is described.", "protected_evidence": "Only this item changed."}
            rejected_quote = "Actual corrected artifact: " + fixed + " The prior statement was: Handle NULL."
            assert verify({**answer, "corrected_excerpt_ref": rejected_quote})
            assert verify({**answer, "corrected_excerpt_ref": "oracle"})
            assert not verify(answer)
            return {"receipt_sha256": "bound-checkoff-receipt"}

    assert rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, evidence, stamp) == "bound-checkoff-receipt"


def test_diagram_checkoff_selects_exact_changed_rendered_lines(tmp_path):
    target, path = "SWU-LL-08-sequence", "models/sequence.puml"
    prior = tmp_path / "prior"
    old = "@startuml\nCaller -> Unit : Mode = SPI_MODE_ACTVE\nUnit -> Caller : Done\n@enduml\n"
    current = old.replace("SPI_MODE_ACTVE", "SPI_MODE_ACTIVE")
    for root, diagram in ((prior, old), (tmp_path, current)):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(diagram)
    before = {"items": {}, "operations": {}, "views": {target: {"path": path, "sha256": "before", "rationale": "Allocated"}}}
    after = {**before, "views": {target: {**before["views"][target], "sha256": "candidate"}}}
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", after)
    evidence = {"baseline": "sealed-candidate", "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            assert role == "author" and kwargs["repair"]["verified_candidate"] == "sealed-candidate"
            assert schema["properties"]["corrected_excerpt_ref"]["enum"] == ["line-2"]
            choices = json.loads(next(s["text"] for s in sources if s["path"] == "exact-corrected-excerpts"))
            assert choices == {"line-2": "Caller -> Unit : Mode = SPI_MODE_ACTIVE"}
            assert verify({"corrected_excerpt_ref": "line-3"})
            assert not verify({"corrected_excerpt_ref": "line-2"})
            return {"receipt_sha256": "sequence-checkoff"}

    plan = {"action": "VIEW", "target": target}
    finding = {"finding_id": "units/SWU-LL-08/S3-DD-02"}
    assert rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, evidence, {},
                             previous_baseline=prior) == "sequence-checkoff"
    removed = current.replace("Caller -> Unit : Mode = SPI_MODE_ACTIVE\n", "")
    assert rework.changed_view_excerpts(current, removed) == {"line-2": "Unit -> Caller : Done"}


def test_atomicity_repair_replaces_only_the_named_item_and_appends_its_second_obligation(tmp_path, monkeypatch):
    uid, op = "SWU-LL-13", "LL_TIM_EnableCounter"
    item, protected, added = "USPEC-LL-13-02001", "USPEC-LL-13-02002", "USPEC-LL-13-02003"
    parent = "SWR-092"
    candidate = {
        "first": {"form": "unconditional", "condition": "", "response": "return no value", "oracle": "Check the void signature.",
                  "requirements": [parent], "authority": "Delivered LL implementation"},
        "second": {"form": "unconditional", "condition": "", "response": "invoke no callback", "oracle": "Observe no callback invocation.",
                   "requirements": [parent], "authority": "Delivered LL implementation"},
    }
    initial = {"statement": f"The {op} function shall return no value and invoke no callback.", "requirements": [parent],
               "oracle": "Check both behaviours.", "authority": "Delivered LL implementation"}
    sibling = {**initial, "statement": f"The {op} function shall set the counter enable bit."}
    meta = {"unit": uid, "operation": op}
    before = {"operations": {op: {"id": uid, "detailed_design": {}}}, "views": {},
              "items": {item: {**initial, **meta}, protected: {**sibling, **meta}}}
    interfaces = tmp_path / "workproducts/SWE.3/operation_interfaces.json"
    save(interfaces, before)
    save(tmp_path / vendor.REPORT, {"applicable": False})
    for stage, evidence in {
        "detailed_design": {"operations": {op: {"answer": {}}}},
        "decomposition": {},
        "specification": {op: {"answer": {"items": [initial, sibling]}, "receipt_sha256": "prior-spec"}},
    }.items():
        save(tmp_path / f"stages/{stage}.json", {"evidence": evidence})
    order = {"order_sha256": "bound-order", "units": [{"id": uid, "operations": [{"operation": op}]}]}
    finding = {"group": "items", "check": "IQ-05", "scope_id": item, "finding_id": f"items/{item}/IQ-05"}
    bundle = {"manifest": {"code_mode": "READ_ONLY"}}
    assert rework.inputs_for(tmp_path, order, finding, bundle)[1]["SPLIT_USPEC"] == {item}
    assert not rework.inputs_for(tmp_path, order, {**finding, "check": "IQ-02"}, bundle)[1].get("SPLIT_USPEC")
    scenario = "SC_TIM_13"
    monkeypatch.setattr(rework.design, "operation_sources", lambda *_: {
        "direct": [{"id": parent}], "scenario": {"element": scenario},
    })
    monkeypatch.setattr(rework.design, "op_material", lambda *_: [])

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            if task.startswith("complete-checklist-"):
                assert schema["properties"]["corrected_excerpt_ref"]["enum"] == ["both_statements"]
                proof = json.loads(next(s["text"] for s in sources if s["path"] == "exact-corrected-excerpts"))
                assert set(proof["both_statements"]) == {item, added}
                answer = {"corrected_excerpt_ref": "both_statements"}
            else:
                assert verify({**candidate, "second": candidate["first"]})
                assert verify({**candidate, "second": {**candidate["second"], "requirements": []}})
                derived = {**candidate["second"], "requirements": [],
                           "authority": f"Delivered LL implementation and approved scenario {scenario}."}
                assert not verify({**candidate, "second": derived})
                assert verify({"first": {**derived, "response": candidate["first"]["response"]}, "second": derived})
                answer = candidate
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "author-evidence"}

    runner, plan, stamp = Author(), {"action": "SPLIT_USPEC", "target": item}, {"baseline": "prior"}
    rework.repair_one(tmp_path, tmp_path, order, bundle, runner, finding, plan, stamp)
    written = json.loads((tmp_path / "stages/specification.json").read_bytes())["evidence"][op]["answer"]["items"]
    assert len(written) == 3 and written[1] == sibling
    after = {**before, "items": {key: {**row, **meta} for key, row in zip((item, protected, added), written)}}
    save(interfaces, after)
    evidence = {"baseline": "revised", "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}
    assert rework.self_check(runner, plan, finding, before, tmp_path, tmp_path, evidence, stamp) == "author-evidence"
    after["items"][protected]["statement"] = "Unrelated approved statement was changed."
    save(interfaces, after)
    with pytest.raises(ValueError, match="SWE3_CORRECTION_CHANGED_PROTECTED_WORK"):
        rework.self_check(runner, plan, finding, before, tmp_path, tmp_path, evidence, stamp)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
@pytest.mark.parametrize("action", [
    "Split into four separate USPEC entries, with an independent oracle for each.",
    "Restructure into a single scoped prohibition (e.g., shall not access any listed registers) "
    "or split into four separate USPECs, one per prohibition.",
    "Split the compound effect constraint into separate USPEC entries (one per mechanism) "
    "or restate it as one obligation.",
    "Split into four separate ARCHITECTURE_REFINEMENT statements, one per obligation.",
])
def test_atomicity_repair_handles_all_four_assigned_obligations(tmp_path, monkeypatch, family, action):
    from forge_factory.lrtx import structured

    unit, operation = "SWU-HAL-03", f"HAL_{family}_Start"
    ids = [f"USPEC-HAL-03-0100{i}" for i in range(1, 6)]
    target, protected, *new_ids = ids
    shared = {"form": "unconditional", "condition": "", "authority": "Delivered implementation.", "requirements": ["SWR-003"]}
    candidates = [{**shared, "response": response, "oracle": oracle} for response, oracle in (
        ("preserve the handle state", "Observe an identical state before and after the call."),
        ("perform no handle locking", "Observe zero lock acquisitions by the call."),
        ("invoke no callback", "Observe zero callback invocations by the call."),
        ("leave the status register unchanged", "Read an identical status register value before and after the call."),
    )]
    initial = rework.design.spec_item(operation, {**shared, "response": "perform no unsolicited effects",
                                                   "oracle": "Observe the operation effects."})
    sibling = rework.design.spec_item(operation, {**shared, "response": "return the status", "oracle": "Read the return value."})
    meta = {"unit": unit, "operation": operation}
    before = {"operations": {operation: {"id": unit, "detailed_design": {}}}, "views": {},
              "items": {target: {**initial, **meta}, protected: {**sibling, **meta}}}
    interfaces = tmp_path / "workproducts/SWE.3/operation_interfaces.json"
    save(interfaces, before)
    save(tmp_path / vendor.REPORT, {"applicable": False})
    save(tmp_path / "stages/detailed_design.json", {"evidence": {"operations": {operation: {"answer": {}}}}})
    save(tmp_path / "stages/decomposition.json", {"evidence": {}})
    save(tmp_path / "stages/specification.json", {
        "evidence": {operation: {"answer": {"items": [initial, sibling]}, "receipt_sha256": "original-spec"}},
    })
    order = {"order_sha256": "order", "units": [{"id": unit, "operations": [{"operation": operation}]}]}
    finding = {"group": "items", "scope_id": target, "check": "IQ-05", "finding_id": f"items/{target}/IQ-05",
               "work_product": "USPEC", "required_action": action,
               "evaluation": "This bundles four independently judgeable negative obligations: "
                             "(1) state unchanged, (2) no locking, (3) no callback, (4) status register unchanged."}
    plan = {"action": "SPLIT_USPEC", "target": target}
    bundle = {"manifest": {"code_mode": "READ_ONLY"}}
    monkeypatch.setattr(rework.design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}]})
    monkeypatch.setattr(rework.design, "op_material", lambda *_: [])

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            if task.startswith("complete-checklist-"):
                exact = json.loads(next(row["text"] for row in sources if row["path"] == "exact-corrected-excerpts"))
                assert set(exact["split_statements"]) == {target, *new_ids}
                answer = {"corrected_excerpt_ref": "split_statements"}
            else:
                assert schema["properties"]["items"]["minItems"] == schema["properties"]["items"]["maxItems"] == 4
                assert structured.validate({"items": candidates[:-1]}, schema)
                assert verify({"items": candidates[:-1]})
                assert verify({"items": [*candidates[:-1], candidates[0]]})
                answer = {"items": candidates}
                assert not structured.validate(answer, schema)
            assert role == "author" and not verify(answer)
            return {"answer": answer, "receipt_sha256": "checked"}

    rework.repair_one(tmp_path, tmp_path, order, bundle, Author(), finding, plan, {"baseline": "parent"})
    written = json.loads((tmp_path / "stages/specification.json").read_bytes())["evidence"][operation]["answer"]["items"]
    rendered = [rework.design.spec_item(operation, fields) for fields in candidates]
    assert written == [rendered[0], sibling, *rendered[1:]]
    after = {**before, "items": {key: {**row, **meta} for key, row in zip(ids, written)}}
    save(interfaces, after)
    evidence = {"baseline": "candidate", "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}
    assert rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, evidence, {}) == "checked"
    del after["items"][new_ids[-1]]
    save(interfaces, after)
    with pytest.raises(ValueError, match="SWE3_ASSIGNED_OBLIGATIONS_REQUIRED"):
        rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, evidence, {})


def test_atomicity_repair_recognizes_an_explicit_refinement_count():
    action = "Split USPEC-HAL-03-10024 into three separate refinements: (1) handle, (2) instance, (3) DMA handle."
    assert rework.assigned_split_count({"required_action": action}) == 3
    assert rework.assigned_split_count({"required_action": "Split into five separate SWR_REFINEMENT obligations."}) == 5
    assert rework.assigned_split_count({"required_action": "Split the item into independently testable statements."}) == 2
    assert rework.assigned_split_count({"required_action": "Do not rewrite or split into four separate USPECs."}) == 2
    ambiguous = "Rewrite as one obligation or split into four USPECs or split into three refinements."
    assert rework.assigned_split_count({"required_action": ambiguous}) == 2
    partial = {"group": "items", "check": "IQ-05", "work_product": "USPEC",
               "required_action": "Split into separate USPEC entries (one per mechanism).",
               "evaluation": "It bundles five independently testable obligations: (1) state, (2) lock, (4) callback."}
    assert rework.assigned_split_count(partial) == 2


def test_next_rework_sees_the_actual_comparison_for_the_same_finding():
    target = "items/USPEC-HAL-10-01002/IQ-02"
    regression = "units/SWU-HAL-10/S3-DD-02"
    attempt = {"finding": target, "outcome": "No verified closure without regressions or newly introduced findings",
               "closed": [target], "introduced": [regression], "lost_approvals": [regression], "accepted": False,
               "decision_sha256": "sealed-comparison", "trial": "prior-candidate"}
    unrelated = {**attempt, "finding": "items/USPEC-LL-13-02003/IQ-06"}
    assert rework.previous_attempts([attempt, unrelated], target) == [{
        "outcome": attempt["outcome"], "accepted": False, "closed": [target],
        "introduced": [regression], "lost_approvals": [regression], "decision_sha256": "sealed-comparison",
    }]
    assert rework.previous_attempts([attempt], unrelated["finding"]) == []


@pytest.mark.parametrize("operation", ["LL_TIM_EnableCounter", "LL_SPI_Enable"])
def test_paired_rework_keeps_both_scoped_corrections_and_rechecks_their_common_parent(tmp_path, operation):
    item, view = "USPEC-LL-07-01001", "SWU-LL-07-static"
    item_id, view_id = f"items/{item}/IQ-04", "methods/SWU-LL-07/ISO6-8.4.5-E"
    new_view_finding, new_item_finding = "units/SWU-LL-07/S3-DD-04", "methods/SWU-LL-07/ISO6-8.4.5-H"
    first = {"finding": item_id, "parent": "same-parent", "accepted": False, "closed": [item_id],
             "introduced": [new_view_finding], "lost_approvals": [new_view_finding],
             "next_existing_blocker": {"finding": view_id, "unchanged_view": view}}
    second = {"finding": view_id, "parent": "same-parent", "accepted": False, "closed": [view_id],
              "introduced": [new_item_finding], "lost_approvals": [new_item_finding]}
    current = {"findings": [{"finding_id": item_id, "scope_id": item, "group": "items"}, {"finding_id": view_id}],
               "holds": [item_id, view_id]}
    displaced = [{"finding_id": new_item_finding, "work_product": "USPEC", "target": item,
                  "quotation": "The original specification statement."}]
    path = "design/diagram.puml"
    before = {
        "operations": {operation: {"detailed_design": {"effect": "Enable"}}},
        "items": {item: {"operation": operation, "statement": displaced[0]["quotation"]}},
        "views": {view: {"sha256": "old-view", "rationale": "Interface evidence", "path": path}},
    }
    item_trial = {**before, "items": {item: {**before["items"][item], "statement": "The corrected specification statement."}}}
    view_trial = {**before, "views": {view: {**before["views"][view], "sha256": "new-view"}}}
    scope = rework.joined_rework_scope(first, second, current, before, item_trial, view_trial, displaced)
    assert scope == {"item": item, "operation": operation, "view": view}
    assert rework.joined_rework_scope(first, {**second, "parent": "different"}, current, before,
                                     item_trial, view_trial, displaced) is None
    assert rework.joined_rework_scope(first, second, current, before, item_trial, view_trial,
                                     [{**displaced[0], "quotation": "Unsupported new claim."}]) is None
    assert rework.joined_rework_scope(first, second, current, before, {**item_trial, "views": view_trial["views"]},
                                     view_trial, displaced) is None

    order = {"order_sha256": "sealed-order"}
    staged_spec, staged_view = {"receipt_sha256": "existing-author-spec"}, {"receipt_sha256": "existing-author-view"}
    save(tmp_path / "stages/specification.json", {"evidence": {operation: {}, "Other": {"unchanged": True}}})
    save(tmp_path / "stages/detailed_design.json", {"evidence": {"views": {view: {}, "Other": {"unchanged": True}}}})
    rework.apply_joined_rework(tmp_path, order, (scope, staged_spec, staged_view))
    assert rework.read(tmp_path / "stages/specification.json")["evidence"] == {operation: staged_spec, "Other": {"unchanged": True}}
    assert rework.read(tmp_path / "stages/detailed_design.json")["evidence"]["views"] == {view: staged_view, "Other": {"unchanged": True}}

    prior = tmp_path / "prior"
    for root, message in ((prior, "Old interaction"), (tmp_path, "Corrected interaction")):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text("@startuml\nDriver -> Caller : " + message + "\n@enduml\n")
    interface = tmp_path / "workproducts/SWE.3/operation_interfaces.json"
    save(interface, {**view_trial, "items": item_trial["items"]})
    evidence = {"baseline": "joined-candidate", "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}
    plan = {"action": "VIEW", "target": view}

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            proof = json.loads(next(s["text"] for s in sources if s["path"] == "exact-corrected-excerpts"))
            assert proof["both_corrections"]["specification"] == item_trial["items"][item]
            assert proof["both_corrections"]["diagram_changes"]
            answer = {"corrected_excerpt_ref": "both_corrections"}
            assert not verify(answer)
            return {"receipt_sha256": "joined-author-checkoff"}

    finding = {"finding_id": view_id}
    assert rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, evidence, {},
                             previous_baseline=prior, joined=scope) == "joined-author-checkoff"
    save(interface, view_trial)
    with pytest.raises(ValueError, match="SWE3_JOINED_REWORK_INCOMPLETE"):
        rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, evidence, {}, previous_baseline=prior, joined=scope)


def test_rework_services_known_unchanged_view_before_repeating_resolved_item():
    item = "items/USPEC-LL-13-02006/IQ-05"
    view = "SWU-LL-13-static"
    known = {"finding_id": "units/SWU-LL-13/S3-VE-01", "work_product": "VIEW",
             "target": f"{view} (E03 rendered-design)", "receipt": "prior"}
    additional = {"finding_id": "units/SWU-LL-13/S3-DD-04", "work_product": "VIEW", "target": view, "receipt": "new"}
    current = {"findings": [known, {"finding_id": item}], "holds": [known["finding_id"], item]}
    revised = {"findings": [{**known, "target": view, "receipt": "reinspection"}, additional],
               "holds": [known["finding_id"], additional["finding_id"]]}
    views = {view: {"sha256": "same-source", "svg_sha256": "same-render"}}
    decision = {"finding": item, "accepted": False, "closed": [item],
                "introduced": [additional["finding_id"]], "lost_approvals": [additional["finding_id"]]}

    def select(**changes):
        return rework.unchanged_view_blocker(
            changes.get("decision", decision), current, changes.get("revised", revised), views, changes.get("views", views)
        )

    assert select() == {"finding": known["finding_id"], "unchanged_view": view,
                        "previous_receipt": "prior", "reinspection_receipt": "reinspection"}
    annotated = {**revised["findings"][0], "target": f"{view} (E03 plantuml, N2-->N4 and N3-->N4 label text)"}
    assert select(revised={**revised, "findings": [annotated, additional]}) == select()
    detailed = {**annotated, "target": f"{view} PlantUML diagram (E03, second block), message labels"}
    additional_locator = {**additional, "target": f"{view} plantuml plantuml (E03 rendered-design), source line"}
    assert select(revised={**revised, "findings": [detailed, additional_locator]}) == select()
    uncertain = {**annotated, "target": f"check {view} (E03 plantuml)"}
    assert select(revised={**revised, "findings": [uncertain, additional]}) is None
    other = "SWU-LL-13-sequence"
    assert rework.finding_view({**detailed, "target": f"{view} PlantUML diagram and {other}"},
                              {**views, other: {"sha256": "another-view"}}) is None
    assert select(views={view: {"sha256": "changed"}}) is None
    assert select(decision={**decision, "closed": []}) is None
    assert select(decision={**decision, "accepted": True}) is None
    assert select(revised={**revised, "holds": [additional["finding_id"]]}) is None
    unrelated = {**additional, "target": "other-view"}
    assert select(revised={**revised, "findings": [known, unrelated]}) is None
