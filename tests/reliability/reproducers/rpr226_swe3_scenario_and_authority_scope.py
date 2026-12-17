"""Reproduce a combined authority defect that reopens the entire SWE.3 obligation."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a SWE.3 authority with two citation defects requests a full obligation rewrite"


def affected(family):
    operation = f"HAL_{family}_Reset"
    parent = "SWR-047"
    scenario = f"SC_{family}_02"
    invalid = f"Delivered build variant; IF_{family}_REGISTER."
    draft = {"form": "where", "condition": "the diagnostic assertion is disabled",
             "response": "skip evaluation of the diagnostic expression", "oracle": "Observe the assertion monitor.",
             "requirements": [], "authority": invalid}
    direct = {**draft, "form": "unconditional", "condition": "", "response": "reset the selected channel",
              "requirements": [parent], "authority": "Delivered reset implementation."}
    material = {"direct": [{"id": parent}], "scenario": {"element": scenario}}
    valid_authority = f"Approved assertion configuration in the sealed source; architecture scenario {scenario}."
    calls = []

    def check_authority(_bundle, _op, item, _code):
        return [f"SWE3_USPEC_AUTHORITY_UNRESOLVED:IF_{family}_REGISTER"] if invalid in item["authority"] else []

    class Author:
        def __init__(self, path):
            self.run = Path(path)

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            if task == f"propose-uspec-{operation}":
                candidate = {"items": [draft, direct]}
            elif task == f"attribute-uspec-scenario-{operation}-1":
                assert set(schema["properties"]) == {"authority"}
                assert verify({"authority": f"{invalid} {scenario}"})
                assert verify({"authority": "Approved assertion configuration in the sealed source."})
                candidate = {"authority": valid_authority}
            else:
                assert task == f"amend-uspec-{operation}-1" and "items" in schema["properties"]
                candidate = {"items": [{**draft, "authority": valid_authority}]}
            assert not verify(candidate)
            return {"answer": candidate, "receipt_sha256": task}

    with TemporaryDirectory() as work, patch.object(design, "operation_sources", return_value=material), \
            patch.object(design, "op_material", return_value=[]), \
            patch.object(design, "specification_authority_issues", side_effect=check_authority):
        result = design.spec_operation(Author(work), {}, {}, operation, {"answer": {}})
    if calls[1].startswith("amend-uspec-"):
        return True
    assert calls == [f"propose-uspec-{operation}", f"attribute-uspec-scenario-{operation}-1"]
    assert result["answer"]["items"] == [design.spec_item(operation, {**draft, "authority": valid_authority}),
                                           design.spec_item(operation, direct)]
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
