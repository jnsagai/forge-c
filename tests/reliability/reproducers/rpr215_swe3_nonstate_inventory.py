"""Reproduce freezing operations and formal parameters as state endpoints."""

from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 state diagram freezes operation names and formal parameters in the state inventory"


class DeclarationObserved(Exception):
    pass


def affected(family):
    start, stop = f"HAL_{family}_Transfer_Start_DMA", f"HAL_{family}_Transfer_Stop"
    contracts = {start: {}, stop: {}}
    code = {operation: {"text": ""} for operation in contracts}
    functions = {operation: {"params": [{"name": "handle"}]} for operation in contracts}
    observed = None

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            nonlocal observed
            assert task == "declare-SWU-HAL-03-state" and not verify({"states": ["Ready", "Busy"]})
            observed = verify({"states": ["Ready", start, "Start_DMA", "handle", "Busy"]})
            if observed:
                assert {issue.split(":")[1] for issue in observed} == {start, "Start_DMA", "handle"}
            raise DeclarationObserved

    with TemporaryDirectory() as temporary:
        author = Author()
        author.ws = Path(temporary)
        try:
            design.design_view(author, {"id": "SWU-HAL-03", "responsibility": "Transfer state"}, "state", contracts,
                               bundle={"catalog": code, "functions": functions})
        except DeclarationObserved:
            assert observed is not None
    return not observed


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
