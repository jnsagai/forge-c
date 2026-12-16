"""Check that direct C pointer writes reach the author before the first contract proposal."""

import json

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 author sees proven pointer writes only after a rejected contract"


def affected(family):
    operation = f"HAL_{family}_Configure"
    accepted = {"parameters": [{"name": "handle", "direction": "inout"},
                               {"name": "config", "direction": "in"}]}
    source = "if (handle->State == READY) { handle->Init.Flags |= config->Flags; }"
    bundle = {"functions": {operation: {"params": [{"name": "handle", "type": f"{family}_Handle *"},
                                                  {"name": "config", "type": "const Config *"}]}},
              "catalog": {operation: {"text": source}}}

    class Author:
        pointer_writes = []

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            self.pointer_writes = [json.loads(row["text"])["parameters"] for row in evidence
                                   if row["path"] == "direct-pointer-writes"]
            incorrect = {"parameters": [{**accepted["parameters"][0], "direction": "in"}, accepted["parameters"][1]]}
            assert [issue.split(":")[:2] for issue in verify(incorrect)] == [["SWE3_PARAMETER_DIRECTION", "handle"]]
            assert not verify(accepted)
            return {"answer": accepted}

    design.op_material = lambda *_: []
    author = Author()
    design.design_operation(author, bundle, {}, operation)
    if not author.pointer_writes:
        return True
    assert author.pointer_writes == [["handle"]]
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
