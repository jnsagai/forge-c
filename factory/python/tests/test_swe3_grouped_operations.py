"""The SWE.3 operation named by a USPEC survives the SWE.4 handoff."""
import json
from pathlib import Path

import pytest
from jsonschema import ValidationError, validate

from forge_factory.inspection import swtrace, uspec_plan
from forge_factory.lrtx import swe3_design, swe3_phase


def specifications(ws: Path, text: str):
    path = ws / swtrace.UNITS_MD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.mark.parametrize(("family", "sibling_covers_parent"), [("TIM", True), ("SPI", False)])
def test_inherited_trace_repair_exposes_only_links_and_authority(tmp_path, monkeypatch, family, sibling_covers_parent):
    operation = f"HAL_{family}_ReadStatus"
    scenario = f"SC_{family}_READ"
    parent = "SWR-010"
    source = {"path": f"software/{family.lower()}.c", "locator": f"{operation}:L10-L14",
              "text": f"int {operation}(int ready) {{ return ready ? 1 : 0; }}"}
    material = {"code": source, "direct": [{"id": parent}], "scenario": {"element": scenario}}
    monkeypatch.setattr(swe3_design, "operation_sources", lambda bundle, op: material)
    monkeypatch.setattr(swe3_design, "op_material", lambda bundle, unit, op: [])
    original = {
        "statement": f"When the ready flag is set, the {operation} function shall return 1.",
        "authority": f"Approved scenario {scenario}. The requirements list is empty.",
        "oracle": "Observe a return value of 1 after setting the ready flag.",
        "requirements": [parent],
    }
    sibling = {
        "statement": f"When the ready flag is clear, the {operation} function shall return 0.",
        "authority": f"Approved scenario {scenario}.",
        "oracle": "Observe a return value of 0 after clearing the ready flag.",
        "requirements": [parent] if sibling_covers_parent else [],
    }
    expected_parents = [] if sibling_covers_parent else [parent]

    class Runner:
        def perform(self, role, task, brief, sources, schema, verify, **kwargs):
            assert role == "author"
            assert task == f"amend-retained-uspec-{operation}-1"
            assert set(schema["properties"]) == {"authority", "requirements"}
            assert "separate clauses" not in brief
            required = next(row for row in sources if row["path"] == "required-direct-parents")
            assert json.loads(required["text"]) == expected_parents
            changed = {"requirements": [], "authority": f"Approved scenario {scenario}."}
            with pytest.raises(ValidationError):
                validate({**changed, "oracle": "Use a different stimulus."}, schema)
            with pytest.raises(ValidationError):
                validate({**changed, "requirements": ["SWR-099"]}, schema)
            if not sibling_covers_parent:
                assert verify(changed) == [
                    "SWE3_USPEC_INHERITED_PARENT_SCOPE:preserve the operation's approved parent coverage"
                ]
            changed["requirements"] = expected_parents
            validate(changed, schema)
            assert not verify(changed)
            return {"answer": changed, "receipt_sha256": "a" * 64}

    earlier = {"task": f"spec-{operation}", "receipt_sha256": "b" * 64}
    issues = swe3_design.empty_trace_claim_issues(original, 1)
    repaired = swe3_phase.repair_retained_specifications(
        tmp_path, Runner(), {}, {"id": "SWU-HAL-01"}, operation, {"answer": {}},
        (earlier, [original, sibling], {0: issues}),
    )
    updated, retained = repaired["answer"]["items"]
    assert updated == {**original, "authority": f"Approved scenario {scenario}.", "requirements": expected_parents}
    assert retained == sibling


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_inherited_register_check_repairs_the_oracle_without_rewriting_the_statement(tmp_path, monkeypatch, family):
    operation = f"HAL_{family}_Start"
    register = f"{family}_CR1"
    scenario = f"SC_{family}_START"
    source = {"path": "software/driver.c", "locator": f"{operation}:L10-L14",
              "text": f"int {operation}(int ready) {{ if (!ready) return 1; {register} = 1; return 0; }}"}
    material = {"code": source, "direct": [{"id": "SWR-010"}], "scenario": {"element": scenario}}
    monkeypatch.setattr(swe3_design, "operation_sources", lambda bundle, op: material)
    monkeypatch.setattr(swe3_design, "op_material", lambda bundle, unit, op: [])
    original = {
        "statement": f"When the input is busy, the {operation} function shall leave {register} unchanged.",
        "authority": f"Approved scenario {scenario}.",
        "oracle": f"Set the input busy and call {operation}. Assert {register} changed from its pre-call value.",
        "requirements": ["SWR-010"],
    }
    fixed_oracle = f"Set the input busy and call {operation}. Assert {register} equals its pre-call value."

    class Runner:
        def perform(self, role, task, brief, sources, schema, verify, **kwargs):
            assert role == "author" and task == f"amend-retained-uspec-{operation}-1"
            assert set(schema["properties"]) == {"oracle"}
            assert "separate clauses" not in brief
            assert verify({"oracle": original["oracle"]})[0].startswith("SWE3_USPEC_ORACLE_CHANGE_CONTRADICTION")
            answer = {"oracle": fixed_oracle}
            with pytest.raises(ValidationError):
                validate({**answer, "statement": "Replace the inherited behavior."}, schema)
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "a" * 64}

    earlier = {"task": f"spec-{operation}", "receipt_sha256": "b" * 64}
    issues = swe3_design.preserved_register_oracle_issues(original)
    assert len(issues) == 1
    repaired = swe3_phase.repair_retained_specifications(
        tmp_path, Runner(), {}, {"id": "SWU-HAL-01"}, operation, {"answer": {}},
        (earlier, [original], {0: issues}),
    )
    assert repaired["answer"]["items"] == [{**original, "oracle": fixed_oracle}]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_inherited_oracle_binds_a_single_delivered_locator_and_preserves_its_observation(tmp_path, monkeypatch, family):
    operation = f"HAL_{family}_Reset"
    source = {"path": f"software/vendor_hal_{family.lower()}.c", "locator": f"{operation}:L10-L14",
              "text": f"int {operation}(void) {{ return HAL_OK; }}"}
    material = {"code": source, "direct": [{"id": "SWR-010"}], "scenario": {"element": f"SC_{family}_RESET"}}
    monkeypatch.setattr(swe3_design, "operation_sources", lambda bundle, op: material)
    monkeypatch.setattr(swe3_design, "op_material", lambda bundle, unit, op: [])
    damaged = f"vendor_{family.lower()}.c:L12"
    corrected = f"{source['path']}#{operation}:L12"
    inherited = {
        "statement": f"The {operation} function shall return HAL_OK.",
        "authority": f"{source['path']}#{source['locator']}",
        "oracle": f"Observe the returned HAL_OK. Locator: delivered {damaged}; approved static model.",
        "requirements": ["SWR-010"],
    }
    found = swe3_design.oracle_source_range_issues(inherited, source)
    assert len(found) == 1
    assert swe3_design.bound_delivered_oracle_locator(inherited, source, found) == (damaged, corrected)
    ambiguous = {**source, "support": [{**source, "path": "software/another.c", "locator": "another:L10-L14"}]}
    assert swe3_design.bound_delivered_oracle_locator(inherited, ambiguous, found) is None

    class Runner:
        def perform(self, role, task, brief, sources, schema, verify, **kwargs):
            assert role == "author" and task == f"amend-retained-uspec-{operation}-1"
            assert set(schema["properties"]) == {"locator"}
            answer = {"locator": corrected}
            assert verify({"locator": f"{source['path']}#{operation}:L13"})
            with pytest.raises(ValidationError):
                validate({**answer, "oracle": "Remove the expected return value."}, schema)
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "a" * 64}

    earlier = {"task": f"spec-{operation}", "receipt_sha256": "b" * 64}
    recovered = swe3_phase.repair_retained_specifications(
        tmp_path, Runner(), {}, {"id": "SWU-HAL-01"}, operation, {"answer": {}},
        (earlier, [inherited], {0: found}),
    )
    assert recovered["answer"]["items"] == [{**inherited, "oracle": inherited["oracle"].replace(damaged, corrected, 1)}]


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


def test_grouped_handoff_without_legacy_swe2_packets_preserves_independent_test_oracle(tmp_path):
    import json
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe4
    specifications(tmp_path, GROUP)
    module = tmp_path / "workproducts/SWE.3"
    parsed = swtrace.parse_units(GROUP)[0]
    items = {s["id"]: {"statement":s["text"],"unit":parsed["id"],"operation":fn,"scenario":"SC_TIM_10",
                       "oracle":"Check the returned HAL status.","authority":"vendor:tim.c"} for s,fn in zip(
                           parsed["specs"],parsed["functions"],strict=True)}
    catalog = {"schema":"forge-c/swe3-grouped-interfaces/1",
               "spec_sha256":sha256_file(tmp_path/swtrace.UNITS_MD), "items":items,
               "operations":{fn:{"id":parsed["id"],"function":{"name":fn,"params":[],"returns":"HAL_StatusTypeDef"}}
                             for fn in parsed["functions"]}}
    path=module/"operation_interfaces.json"
    path.write_text(json.dumps(catalog))
    cases=swe4.plan_cases(tmp_path,write=False)
    assert cases[0]["oracle"] == "Check the returned HAL status."
    assert "HAL_TIM_Base_Init" in swe4._oracle_artifacts(tmp_path,cases[0])[0]["text"]
    items["USPEC-HAL-01-01"]["operation"]="HAL_TIM_Base_DeInit"
    path.write_text(json.dumps(catalog))
    with pytest.raises(uspec_plan.PlanError,match="SWE4_GROUPED_ORACLE_CHANGED"):
        swe4.plan_cases(tmp_path,write=False)


def test_architecture_only_operation_keeps_its_scenario_parent_in_reqif():
    from xml.etree import ElementTree as ET
    from forge_factory.inspection import swtrace

    text = ("## SWU-HAL-10: TIM base\n- SWC: HAL_TIM\n- Functions: F\n"
            "- **USPEC-HAL-10-01001** The F function shall return. Operation: F Traces: SC_TIM_10\n")
    unit, = swtrace.parse_units(text)
    assert unit["specs"][0]["swrs"] == []
    root = ET.fromstring(swtrace.unit_reqif(unit, {}, {"SC_TIM_10": "Base control"}))
    objects = {row.get("IDENTIFIER"): row.get("LONG-NAME") for row in root.findall(".//{*}SPEC-OBJECT")}
    relation, = root.findall(".//{*}SPEC-RELATION")
    assert objects[relation.findtext("{*}SOURCE/{*}SPEC-OBJECT-REF")] == "USPEC-HAL-10-01001"
    assert objects[relation.findtext("{*}TARGET/{*}SPEC-OBJECT-REF")] == "SC_TIM_10"
    types = {row.get("IDENTIFIER"): row.get("LONG-NAME") for row in root.findall(".//{*}SPEC-RELATION-TYPE")}
    assert types[relation.findtext("{*}TYPE/{*}SPEC-RELATION-TYPE-REF")] == "refines architecture scenario"
