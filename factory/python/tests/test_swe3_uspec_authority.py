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
