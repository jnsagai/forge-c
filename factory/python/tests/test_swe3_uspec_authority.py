import json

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
