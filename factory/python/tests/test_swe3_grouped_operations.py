"""The SWE.3 operation named by a USPEC survives the SWE.4 handoff."""
from pathlib import Path

import pytest

from forge_factory.inspection import swtrace, uspec_plan


def specifications(ws: Path, text: str):
    path = ws / swtrace.UNITS_MD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


GROUP = """## SWU-HAL-01: Base timer lifecycle
- SWC: HAL_TIM
- Functions: HAL_TIM_Base_Init, HAL_TIM_Base_DeInit
- **USPEC-HAL-01-01** If htim is NULL, then the HAL_TIM_Base_Init function shall return HAL_ERROR. Traces: SWR-006
- **USPEC-HAL-01-02** When HAL_TIM_Base_Init has succeeded, the HAL_TIM_Base_DeInit function shall reset the handle state before returning. Traces: SWR-007
"""


def test_grouped_plan_selects_the_operation_under_test_and_replaces_a_stale_binding(tmp_path):
    specifications(tmp_path, GROUP)
    plan = uspec_plan.build(tmp_path)
    expected = [["HAL_TIM_Base_Init"], ["HAL_TIM_Base_DeInit"]]
    assert [t["functions"] for t in plan["tasks"]] == expected
    for t in plan["tasks"]:
        t["functions"] = ["HAL_TIM_Base_Init", "HAL_TIM_Base_DeInit"]
    uspec_plan.write(tmp_path, plan)
    assert [t["functions"] for t in uspec_plan.current(tmp_path)["tasks"]] == expected


def test_grouped_plan_requires_an_unambiguous_operation_and_accepts_explicit_metadata(tmp_path):
    text = GROUP.replace("the HAL_TIM_Base_Init function shall", "the base timer unit shall")
    specifications(tmp_path, text)
    with pytest.raises(uspec_plan.PlanError, match="USPEC-HAL-01-01"):
        uspec_plan.build(tmp_path)
    specifications(tmp_path, text.replace("HAL_ERROR. Traces:", "HAL_ERROR. Operation: HAL_TIM_Base_Init Traces:"))
    task = uspec_plan.build(tmp_path)["tasks"][0]
    assert task["functions"] == ["HAL_TIM_Base_Init"]
    assert task["behaviour"].endswith("shall return HAL_ERROR.")
    for other in ("HAL_TIM_Base_DeInit", "Unknown"):
        specifications(tmp_path, GROUP.replace("HAL_ERROR. Traces:", f"HAL_ERROR. Operation: {other} Traces:"))
        with pytest.raises(uspec_plan.PlanError, match="USPEC-HAL-01-01"):
            uspec_plan.build(tmp_path)


def test_single_operation_legacy_uspec_keeps_its_test_target(tmp_path):
    specifications(tmp_path, GROUP.split("- **USPEC-HAL-01-02**")[0]
                   .replace(", HAL_TIM_Base_DeInit", "").replace("the HAL_TIM_Base_Init function shall", "the unit shall"))
    assert uspec_plan.build(tmp_path)["tasks"][0]["functions"] == ["HAL_TIM_Base_Init"]


def test_swe4_case_and_test_body_use_the_exact_operation(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3, swe4
    from forge_factory.mcp.servers.evidence import _plan_findings
    import json

    specifications(tmp_path, GROUP)
    effects = tmp_path / "workproducts/SWE.1/register_effects.json"
    effects.parent.mkdir(parents=True)
    effects.write_text(json.dumps({"effects": []}))
    monkeypatch.setattr(swe3, "units", lambda ws: [
        {"id": f"SWU-LL-{n:02d}", "function": {"name": name}}
        for n, name in enumerate(("HAL_TIM_Base_Init", "HAL_TIM_Base_DeInit"), 1)])
    uspec_plan.write(tmp_path, uspec_plan.build(tmp_path))
    cases = swe4.plan_cases(tmp_path, write=False)
    assert [(c["unit"]["id"], c["unit"]["function"]["name"]) for c in cases] == [
        ("SWU-HAL-01", "HAL_TIM_Base_Init"), ("SWU-HAL-01", "HAL_TIM_Base_DeInit")]
    tests = tmp_path / "software/tests/unit/test_tim.cpp"
    tests.parent.mkdir(parents=True)
    tests.write_text("TEST(SWU_HAL_01, UT_001) { HAL_TIM_Base_DeInit(); }\n"
                     "TEST(SWU_HAL_01, UT_002) { HAL_TIM_Base_DeInit(); }\n")
    findings, count = _plan_findings(tmp_path)
    assert count == 2
    assert [f for f in findings if "DOES_NOT_CALL" in f] == [
        "TEST_DOES_NOT_CALL_UNIT_API:UT-001:USPEC-HAL-01-01:HAL_TIM_Base_Init"]
