"""CAPA-278 localized replay of the frozen L52S timing-consistency finding."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx.review import fact_conflicts

SIGNATURE = "SWE1-02 timing consistency misclassified as missing verification"
FINDING = (
    'SWR-029 (encoder, verification: test/integration), SWR-043 (callbacks, verification: '
    'test/component) and SWR-085 (one-pulse, verification: analysis/component) each specify the 1000 '
    "µs per-call timing budget measured as 'wall-clock execution time' of the function or "
    'invocation, while SWR-173 (LL clock source and synchronisation, verification: '
    "analysis/component) specifies the same 1000 µs budget as 'worst-case per-call wall-clock "
    'execution time measured by worst-case execution-path analysis for a controlled reference '
    'compilation whose compiler, optimisation level, inlining policy and instruction-encoding basis '
    "are fixed by a controlled document'. Each requirement has a stated verification method, but the "
    'measurement approaches are non-equivalent: empirical wall-clock timing and worst-case '
    'execution-path analysis are different techniques that can yield different results for the same '
    'code, so the same 1000 µs module-wide budget is not verifiable by one equivalent procedure '
    'across all service groups, making the requirement set internally inconsistent.'
)
REQUIREMENTS = """
**SWR-029** When any encoder interface function of the TIM HAL driver is called, the TIM HAL driver shall complete the call in at most 1000 microseconds, measured by the wall-clock execution time of each encoder interface function.
  - Source: IN-06 hal_driver_guideline.md Memory and execution-time budget guidance
  - Verification: test (integration); passes when the test observes the behaviour the statement specifies under its precondition
**SWR-043** When a delivered TIM HAL function listed in the operations field of this requirement is invoked, the STM32N6 TIM HAL driver shall complete the invocation within 1000 microseconds of wall-clock time, measured as the wall-clock execution time of a single invocation, this being the microsecond-per-call work-order timing budget declared by the work-order manifest.
  - Source: IN-06 hal_driver_guideline.md hal_driver_guideline
  - Verification: test (component); passes when the test observes the behaviour the statement specifies under its precondition
**SWR-085** When the application invokes a one-pulse HAL service operation, the TIM HAL driver shall keep the wall-clock execution time of that individual operation within its sub-allocation of the module-wide per-call wall-clock time budget declared by the work-order release budget, measured by timing the wall-clock execution duration of each individual one-pulse service operation.
  - Source: IN-06 hal_driver_guideline.md 6
  - Verification: analysis (component); passes when the analysis shows that the statement holds under its precondition
**SWR-173** When the STM32N6 general-purpose timers TIM2/TIM3/TIM4/TIM5 are used through the LL TIM driver, the TIM driver shall complete each operation within at most 1000 microseconds of wall-clock time, the worst-case per-call wall-clock execution time measured by worst-case execution-path analysis for a controlled reference compilation whose compiler, optimisation level, inlining policy and instruction-encoding basis are fixed by a controlled document that specifies those parameters.
  - Source: awaiting traceability (no input states it yet)
  - Verification: analysis (component); passes when the analysis shows that the statement holds under its precondition
"""
REQUIREMENT_PATH = "workproducts/SWE.1/software_requirements.md"
IDS = ("SWR-029", "SWR-043", "SWR-085", "SWR-173")


def replay(root: Path) -> list[str]:
    manifest = root / ".forge-run/manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(json.dumps({"target": {}}))
    req = root / REQUIREMENT_PATH
    req.parent.mkdir(parents=True)
    req.write_text(REQUIREMENTS)

    def review(finding):
        return fact_conflicts(root, "SWE.1", "SWE1-02", [finding])

    denial = "SWR-029 has no verification criterion."
    assert len(review(denial)) == 1, "Keep rejecting a false claim about an existing verification clause"
    assert review(FINDING + " " + denial), "Keep independent absence claims in mixed findings"
    observed = review(FINDING)
    first_verification = next(line for line in REQUIREMENTS.splitlines() if line.strip().startswith("- Verification:"))
    req.write_text(REQUIREMENTS.replace(first_verification + "\n", "", 1))
    assert review(denial) == [], "Keep a legitimate finding when verification really is missing"
    return observed


def test_timing_consistency_finding_is_retained(tmp_path):
    assert replay(tmp_path) == []


if __name__ == "__main__":
    with TemporaryDirectory(prefix="capa278-") as scratch:
        errors = replay(Path(scratch))
    if errors:
        if len(errors) != len(IDS) or any(
            not any(f"{identifier} lacks verification" in message for message in errors) for identifier in IDS
        ):
            raise SystemExit("UNEXPECTED_VALIDATION_ERRORS")
        print("SYMPTOM_PRESENT:" + SIGNATURE)
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
