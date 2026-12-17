"""Reproduce a missing architecture citation that unnecessarily reopens an EARS statement."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a missing SWE.3 scenario citation sends the author back to rewrite a valid EARS statement"


def affected(family):
    operation = f"HAL_{family}_Configure"
    parent = "SWR-009"
    scenario = f"SC_{family}_01"
    draft = {"form": "complex", "condition": "where diagnostic mode is enabled, if the caller omits configuration",
             "response": "return the existing configuration", "oracle": "Read the existing configuration on return.",
             "requirements": [], "authority": "Delivered implementation of the operation."}
    direct = {**draft, "form": "unconditional", "condition": "", "response": "retain the selected configuration",
              "requirements": [parent]}
    material = {"direct": [{"id": parent}], "scenario": {"element": scenario}}
    calls = []

    class Author:
        def __init__(self, path):
            self.run = Path(path)

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            if task == f"propose-uspec-{operation}":
                candidate = {"items": [draft, direct]}
            elif task == f"bind-uspec-scenario-{operation}-1":
                assert set(schema["properties"]) == {"authority"}
                candidate = {"authority": schema["properties"]["authority"]["enum"][0]}
                assert scenario in candidate["authority"] and draft["authority"] in candidate["authority"]
                assert verify({"authority": draft["authority"]})
            else:
                assert task == f"amend-uspec-{operation}-1"
                assert "items" in schema["properties"]
                candidate = {"items": [{**draft, "authority": scenario}]}
            assert not verify(candidate)
            return {"answer": candidate, "receipt_sha256": task}

    with TemporaryDirectory() as work, patch.object(design, "operation_sources", return_value=material), \
            patch.object(design, "op_material", return_value=[]):
        result = design.spec_operation(Author(work), {}, {}, operation, {"answer": {}})
    if calls[1].startswith("amend-uspec-"):
        return True
    assert calls == [f"propose-uspec-{operation}", f"bind-uspec-scenario-{operation}-1"]
    actual, unchanged = result["answer"]["items"]
    assert {**actual, "authority": draft["authority"]} == design.spec_item(operation, draft)
    assert unchanged == design.spec_item(operation, direct)
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
