"""Verify that a known hardware mask defect receives a scoped, measurement-preserving correction."""

from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 author can replace an entire group of specifications to fix one verified register-clear mask"


def affected(family, root):
    operation = f"HAL_{family}_Configure"
    register = f"{family}_CTRL"
    parent = "SWR-003"
    expected = "0x00001005"
    initial = {"form": "when", "condition": "the input is valid", "requirements": [parent],
               "response": "clear MODE and SEL before selecting the configuration",
               "oracle": f"Observe {register} at the write. (REG & 0x7FU) == 0 (MODE and SEL cleared).",
               "authority": "Delivered source and reference manual."}
    fixed = {"response": initial["response"], "oracle": initial["oracle"].replace("0x7F", expected)}
    group = {"register": register, "fields": [{"field": "MODE"}, {"field": "SEL"}], "expected_mask": expected}
    design.operation_sources = lambda *_: {"direct": [{"id": parent}]}
    design.op_material = lambda *_: []
    design.register_clear_groups = lambda *_: [group]

    class Author:
        run = root
        excessive_scope = None

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task == f"propose-uspec-{operation}":
                answer = {"items": [initial]}
            elif task == f"amend-uspec-{operation}-1":
                self.excessive_scope = "items" in schema["properties"]
                answer = {"items": [{**initial, **fixed}]}
            else:
                assert task == f"correct-uspec-clear-mask-{operation}-1"
                assert set(schema["properties"]) == {"response", "oracle"}
                assert verify({**fixed, "oracle": "Observe the register at the write."})
                self.excessive_scope = False
                answer = fixed
            assert not verify(answer)
            return {"task": task, "answer": answer, "receipt_sha256": task}

    author = Author()
    result = design.spec_operation(author, {}, {}, operation, {"answer": {}})
    assert result["answer"]["items"] == [design.spec_item(operation, {**initial, **fixed})]
    return author.excessive_scope


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        observations = [affected(family, Path(directory)) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
