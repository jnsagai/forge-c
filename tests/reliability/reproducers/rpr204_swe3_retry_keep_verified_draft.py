"""Reproduce an author retry losing its most verified draft after a regression."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from forge_factory.lrtx import swe3_tasks as tasks


SIGNATURE = "the SWE.3 author retry uses a regressed draft instead of verified progress"


def affected(family):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        name = f"author-unit-{family}"
        runner = object.__new__(tasks.TaskRunner)
        runner.ws, runner.run, runner.previous = root, root / "detail", None
        runner.roles, runner.intake = {"author": "local"}, {}
        runner.context, runner.gateway = 4096, "http://127.0.0.1"
        checks = {"initial": ["FIELD_A:fix A", "FIELD_B:fix B"], "better": ["FIELD_B:fix B"],
                  "regressed": ["FIELD_A:fix A", "FIELD_B:fix B"]}
        calls = []

        def packet(**kwargs):
            return {**kwargs, "input_hash": tasks.identity(kwargs), "accounting": {"estimated_prompt_tokens": 2}}

        def response(request, **kwargs):
            calls.append(request)
            option = ("initial", "better", "regressed", None, "regressed")[len(calls) - 1]
            return {"errors": ["RESPONSE_SCHEMA:invalid shape"], "doc": None} if option is None else {
                "errors": [], "doc": {"candidate": option},
            }

        with (
            patch.object(tasks.structured, "skill", return_value={"sha256": "fixture"}),
            patch.object(tasks.structured, "packet", side_effect=packet),
            patch.object(tasks.structured, "semantic_key", side_effect=lambda request: request["input_hash"]),
            patch.object(tasks.structured, "call", side_effect=response),
        ):
            try:
                runner.perform("author", name, "Repair the assigned fields.", [], tasks.obj(candidate=tasks.TEXT),
                               lambda doc: checks[doc["candidate"]], reserve=32)
            except ValueError as exc:
                assert str(exc).startswith(f"SWE3_TASK_REQUIRES_MAINTENANCE:{name}:FIELD_A:")
            else:
                raise AssertionError("The exhausted author task was accepted")
        draft_path, = (runner.run / "unverified-tasks" / name).glob("*.json")
        draft = tasks.checked_receipt(draft_path, draft_path.stem, seal="proposal_sha256")
        assert len(calls) == 5 and calls[2]["keep_fixed"] == {"findings": ["FIELD_A:fix A"]}
        if calls[3]["previous"] != {"candidate": "better"}:
            assert calls[3]["previous"] == {"candidate": "regressed"}
            assert draft["answer"] == {"candidate": "regressed"}
            return True
        assert [request["findings"] for request in calls[3:]] == [["FIELD_B:fix B"]] * 2
        assert calls[4]["previous"] == draft["answer"] == {"candidate": "better"}
        return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
