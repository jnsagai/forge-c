import json

import pytest
from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks


def test_missing_authority_only_reasks_for_the_locator_and_preserves_oracles(tmp_path, monkeypatch):
    op = "HAL_TIM_Base_Init"
    first = {"form": "when", "condition": "the handle is valid", "response": "return HAL_OK",
             "oracle": "Read the returned status.", "requirements": ["SWR-005"], "authority": "RM0486 §54.4.3"}
    second = {**first, "response": "write the prescaler value", "oracle": "Read PSC.", "authority": "unused-removed"}
    locator = "stm32n6xx_hal_tim.c#HAL_TIM_Base_Init:L285-L324"
    visits = []

    class Role:
        run = tmp_path

        def perform(self, role, task, instructions, sources, schema, verify, **kwargs):
            visits.append(task)
            assert role == "author"
            if task == f"propose-uspec-{op}":
                answer = {"items": [first, second]}
            else:
                assert task == f"attribute-uspec-{op}-2" and set(schema["properties"]) == {"authority"}
                assert verify({"authority": second["authority"]})
                assert json.loads(next(s["text"] for s in sources if s["path"] == "item-to-correct")) == second
                answer = {"authority": locator}
            assert not verify(answer)
            receipt = {"task": task, "key": tasks.identity(task), "answer": answer}
            return {**receipt, "receipt_sha256": tasks.identity(receipt)}

    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-005"}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    output = design.spec_operation(Role(), {}, {}, op, {"answer": {}})
    assert visits == [f"propose-uspec-{op}", f"attribute-uspec-{op}-2"]
    assert output["answer"]["items"] == [design.spec_item(op, r) for r in (first, {**second, "authority": locator})]
    saved = tmp_path / "tasks" / f"spec-{op}" / (output["key"] + ".json")
    assert len(output["correction_receipts"]) == 1 and tasks.checked_receipt(saved, output["key"]) == output


@pytest.mark.parametrize("authority,valid", [
    ("stm32n6xx_hal_tim.c#__HAL_TIM_DISABLE, L1283-L1292", False),
    ("stm32n6xx_hal_tim.h#__HAL_TIM_DISABLE L1283-L1292", True),
    ("stm32n6xx_hal_tim.h#__HAL_TIM_ENABLE L1283-L1292", False),
    ("software/hal/stm32n6xx_hal_tim.c#HAL_TIM_Base_DeInit:L328-L369", True),
    ("stm32n6xx_hal_tim.c#L328-L370; RM0486 section 54.4.3", False),
    ("stm32n6xx_hal_tim.h#__HAL_TIM_DISABLE, L1292-L1283", False),
    ("hal_tim.h L1291; RM0486 54.4.3", True),
    ("RM0486 54.4.3; STM32N6 data sheet 3.38.3", True),
])
def test_explicit_c_authority_must_resolve_in_the_exact_operation_or_its_helper(authority, valid):
    code = {"path": "software/hal/stm32n6xx_hal_tim.c", "locator": "HAL_TIM_Base_DeInit:L328-L369", "support": [
        {"path": "software/hal/stm32n6xx_hal_tim.h", "locator": "__HAL_TIM_DISABLE:L1283-L1292"},
    ]}
    issues = design.authority_issues({"authority": authority}, code)
    assert not issues if valid else issues[0].startswith("SWE3_USPEC_AUTHORITY_UNRESOLVED:")


def test_uspec_c_register_mask_spelling_matches_the_scoped_vendor_helper():
    actual = ["TIM_CCER_CCxE_MASK", "TIM_CCER_CCxNE_MASK"]
    code = {"text": "__HAL_TIM_DISABLE(htim);", "support": [{
        "text": "if (((htim)->Instance->CCER & TIM_CCER_CCxE_MASK) == 0UL) "
        "if (((htim)->Instance->CCER & TIM_CCER_CCxNE_MASK) == 0UL) {} "
        "/* TIM_CCER_CCNX_MASK is not an implemented name. */",
    }]}
    item = {"statement": "Check TIM_CCER_CCNX_MASK and TIM_CCER_CCXNE_MASK.",
            "oracle": "Observe TIM_CCER_CCNX_MASK."}
    issues = design.specification_mask_issues(item, code)
    assert len(issues) == 2 and all(value in issues[0] for value in actual)
    item = {"statement": "Check TIM_CCER_CCxE_MASK and TIM_CCER_CCxNE_MASK.",
            "oracle": "Observe TIM_OTHER_ENABLED_MASK separately."}
    assert not design.specification_mask_issues(item, code)


def test_mask_only_repair_does_not_rewrite_the_unit_specification(tmp_path, monkeypatch):
    op = "HAL_TIM_Base_DeInit"
    wrong, exact = "TIM_CCER_CCNX_MASK", "TIM_CCER_CCxE_MASK"
    original = {"form": "when", "condition": f"{wrong} reads zero", "response": "clear CR1.CEN",
                "oracle": "Observe CR1.CEN after the call.", "authority": "RM0486 section 54.4.3", "requirements": ["SWR-007"]}
    source = {"direct": [{"id": "SWR-007"}], "code": {
        "path": "stm32n6xx_hal_tim.c", "locator": f"{op}:L328-L369", "text": "__HAL_TIM_DISABLE(htim);",
        "support": [{"path": "stm32n6xx_hal_tim.h", "locator": "__HAL_TIM_DISABLE:L1283-L1292",
                     "text": "CCER & TIM_CCER_CCxE_MASK; CCER & TIM_CCER_CCxNE_MASK;"}],
    }}
    visits = []
    monkeypatch.setattr(design, "operation_sources", lambda *_: source)
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            visits.append(task)
            if task.startswith("propose-"):
                answer = {"items": [original]}
            else:
                assert task == f"bind-uspec-masks-{op}-1"
                assert schema["required"] == [wrong]
                assert schema["properties"][wrong]["enum"] == [exact, "TIM_CCER_CCxNE_MASK"]
                answer = {wrong: exact}
            assert not verify(answer)
            receipt = {"task": task, "key": tasks.identity(task), "answer": answer}
            return {**receipt, "receipt_sha256": tasks.identity(receipt)}

    result = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    fixed = {**original, "condition": original["condition"].replace(wrong, exact)}
    assert result["answer"]["items"] == [design.spec_item(op, fixed)]
    assert visits == [f"propose-uspec-{op}", f"bind-uspec-masks-{op}-1"]


@pytest.mark.parametrize("module,stem,in_response", [("TIM", "CCMR", True), ("SPI", "CFG", False)])
def test_register_scope_correction_preserves_unaffected_obligation_fields(tmp_path, monkeypatch, module, stem, in_response):
    operation = f"HAL_{module}_DefaultCallback"
    manual = tmp_path / "scoped-manual.md"
    manual.write_text(f"## {stem}1\n## {stem}2\n")
    bundle = {"source": tmp_path, "delivery": {"files": []}, "files": {manual.name: design.sha256_bytes(manual.read_bytes())}}
    rule = {"manual": manual.name, "operation_prefixes": [f"HAL_{module}_"], "register_stem": stem,
            "heading_pattern": rf"(?m)^## ({stem}\d+)$",
            "mention_pattern": rf"\b{stem}(\d+)(?:-(?:{stem})?(\d+))?\b",
            "authority_label": "Verified scoped manual"}
    row = {"form": "unconditional", "condition": "", "requirements": ["SWR-010"], "authority": "Manual section 8",
           "response": f"leave {stem}1-3 unmodified" if in_response else "make no peripheral register access",
           "oracle": f"Observe access to {stem}1-3 while executing the function."}
    fixed = {"oracle": "Observe peripheral accesses from function entry to return. Expect none."}
    if in_response:
        fixed["response"] = "make no peripheral register access"
    visits = []
    monkeypatch.setattr(design.swe3_module, "rules", lambda _: {"register_scope": rule})
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-010"}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            visits.append(task)
            if task.startswith("propose-"):
                answer = {"items": [row]}
            else:
                assert task == f"correct-uspec-register-scope-{operation}-1"
                assert set(schema["required"]) == set(fixed)
                assert json.loads(next(s["text"] for s in evidence if s["path"] == "documented-register-scope")) == [
                    f"{stem}1", f"{stem}2"
                ]
                assert any(issue.startswith("SWE3_USPEC_REGISTER_SCOPE:")
                           for issue in verify({**fixed, "oracle": f"Do not observe {stem}3."}))
                answer = fixed
            assert not verify(answer)
            receipt = {"task": task, "key": tasks.identity(task), "answer": answer}
            return {**receipt, "receipt_sha256": tasks.identity(receipt)}

    result = design.spec_operation(Author(), bundle, {}, operation, {"answer": {}})
    assert result["answer"]["items"] == [design.spec_item(operation, {**row, **fixed})]
    assert visits == [f"propose-uspec-{operation}", f"correct-uspec-register-scope-{operation}-1"]
@pytest.mark.parametrize("peripheral", ["TIM", "SPI"])
def test_clear_mask_correction_preserves_the_obligation_and_requires_the_verified_observation(tmp_path, monkeypatch, peripheral):
    operation = f"HAL_{peripheral}_Configure"
    register = f"{peripheral}_CTRL"
    parent = "SWR-003"
    expected_mask = "0x00001005"
    initial = {"form": "when", "condition": "the input is valid", "requirements": [parent],
               "response": "clear MODE and SEL before selecting the configuration",
               "oracle": f"Observe {register} at the write. (REG & 0x7FU) == 0 (MODE and SEL cleared).",
               "authority": "Delivered source and reference manual."}
    fixed = {"response": initial["response"],
             "oracle": initial["oracle"].replace("0x7F", expected_mask)}
    group = {"register": register, "fields": [{"field": "MODE"}, {"field": "SEL"}], "expected_mask": expected_mask}
    monkeypatch.setattr(design, "register_clear_groups", lambda *_: [group])
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": parent}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task == f"propose-uspec-{operation}":
                answer = {"items": [initial]}
            else:
                assert task == f"correct-uspec-clear-mask-{operation}-1"
                assert set(schema["properties"]) == {"response", "oracle"}
                assert any(source["path"] == design.REGISTER_CLEAR_EVIDENCE for source in evidence)
                assert verify({**fixed, "oracle": f"Observe that {register} changes."})[0].endswith(expected_mask)
                assert any(
                    issue.startswith(f"SWE3_USPEC_REGISTER_CLEAR_MASK:{register}:")
                    and f"0x7F conflicts with {expected_mask}" in issue
                    for issue in verify({**fixed, "oracle": initial["oracle"]})
                )
                answer = fixed
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    revised = design.spec_operation(Author(), {}, {}, operation, {"answer": {}})
    assert revised["answer"]["items"] == [design.spec_item(operation, {**initial, **fixed})]
