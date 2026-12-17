"""Regression coverage for independent ASIL B ++ verdicts in the aligned SWE.2 pilot."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from forge_factory.lrtx import swe2_aligned as pilot


@pytest.fixture
def design():
    static = """@startuml
' BEGIN SHARED
actor Caller
' END SHARED
' BEGIN HAL_SPI
component "SPI HAL" <<SWC>> as HAL_SPI
' END HAL_SPI
' BEGIN LL_SPI
component "SPI LL" <<SWC>> as LL_SPI
' END LL_SPI
@enduml"""
    return {"static": static, "dynamic": static.replace("actor Caller", "participant Caller"),
            "state": "", "decisions": "The caller initiates an SPI transfer.",
            "analyses": "The SPI interrupt owns the completion acknowledgement.",
            "interfaces": [], "allocation": [], "scenarios": [], "deviations": [], "asil_b_alternatives": [],
            "upstream_assumptions": [],
            "repair": {"expected": "", "changed": "", "evidence": "", "adjacent_checks": ""}}


def verdict(item, result="PASS"):
    return {"id": item, "verdict": result, "evidence": "Reviewed the SPI design and recorded the observed behavior.",
            "affected_element": "SPI transfer", "expected": "The IRQ acknowledges completion.",
            "observed": "The IRQ and caller both acknowledge completion.", "correction": "Assign acknowledgement to the IRQ."}


def keyed_verdicts(rows):
    return {row["id"]: {key: value for key, value in row.items() if key != "id"} for row in rows}


def test_review_batches_share_an_evidence_prefix_with_distinct_packet_identities():
    options = dict(phase="SWE.2", task="inspect:HAL_TIM", role="swe2-inspector", model="test-inspector",
                   instructions="Review only the assigned check.", output_schema=pilot.obj(verdict=pilot.TEXT),
                   sources=[{"path": "frozen.puml", "sha256": "a" * 64, "text": "HAL_TIM --> TIM2"}],
                   with_skill=False)
    first = pilot.structured.packet(**options, criteria=["SWE2-13"], sources_first=True)
    second = pilot.structured.packet(**options, criteria=["SWE2-18"], sources_first=True)
    legacy = pilot.structured.packet(**options, criteria=["SWE2-13"])
    assert first["_messages"][0] == second["_messages"][0]
    prefixes = [row["_messages"][1]["content"].partition("TASK SWE.2")[0] for row in (first, second)]
    assert prefixes[0] == prefixes[1] and "HAL_TIM --> TIM2" in prefixes[0]
    assert first["sources"] == second["sources"] == legacy["sources"]
    assert first["output_schema"] == second["output_schema"] == legacy["output_schema"]
    assert len({row["input_hash"] for row in (first, second, legacy)}) == 3
    assert legacy["_messages"][1]["content"].startswith("TASK SWE.2")


def test_tim_rebuild_fits_without_resending_invalid_design(design, monkeypatch):
    from forge_factory.lrtx import profile

    components = ("HAL_TIM", "LL_TIM")
    profile_id = "local-rtx-v2-omniverse2-ornith-think-afo-finite-review-20261104"
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot, "COMPONENTS", components)
    monkeypatch.setattr(pilot, "BLOCKS", (*components, "SHARED"))
    monkeypatch.setenv("FORGE_LRTX_PROFILE", profile_id)
    local = profile.load(profile_id)
    monkeypatch.setattr(pilot.structured, "CONTEXT_TOKENS", local["runtime"]["context_limit_tokens"])
    model = profile.role_models(local)["author"]
    monkeypatch.setattr(pilot, "AUTHOR", model)
    monkeypatch.setattr(pilot, "evidence", lambda *args, **kwargs: [
        {"path": "sealed evidence", "sha256": "a" * 64, "text": "a" * 253489},
    ])
    blank_view = dict.fromkeys(pilot.BLOCKS, "")
    contract = {"scenarios": {"SC_TIM_01": {"operations": ["HAL_TIM_Base_Start"], "component": "HAL_TIM", "group": "time base"}},
                "allocation": [{"requirement": key, "component": "HAL_TIM", "element": "SC_TIM_01"}
                               for key in ("SWR-001", "SWR-002")],
                "assumptions": {"A01": {"id": "opaque-finding-id", "scope": pilot.OVERALL}}}
    monkeypatch.setattr(pilot, "tim_author_contract", lambda _: contract)
    response = {**{key: value for key, value in design.items() if key not in ("allocation", "scenarios")},
                "interfaces": [{"id": "IF_hal_api", "contract": "Starts the timer"}],
                "static": {**blank_view, "HAL_TIM": 'component "HAL TIM driver" <<SWC>> as HAL_TIM\nHAL_TIM --> IF_hal_api',
                           "SHARED": 'interface "HAL API" as IF_hal_api'},
                "dynamic": {"SHARED": "participant Client\nparticipant Driver",
                                                   "SC_TIM_01": "Client -> Driver : start timer"},
                "state": {**blank_view, "HAL_TIM": "@startuml\n[*] --> Idle\n@enduml"},
                "upstream_assumptions": {"A01": {
                    "assumption": "Keep the behavior conditional", "rationale": "Source applicability is unresolved",
                    "evidence": "Upstream source gap", "downstream_impact": "HAL and LL behavior",
                    "revalidation": "Confirm the source before integration",
                }}}

    def call(packet, **kwargs):
        assert packet["task"] == "rebuild-after-validation"
        assert "previous design" not in {row["path"] for row in packet["sources"]}
        assert all(missing in packet["_messages"][-1]["content"] for missing in ("SWR-001", "SWR-002"))
        assert not pilot.structured.validate(response, packet["output_schema"])
        return {"doc": response, "errors": []}

    monkeypatch.setattr(pilot.structured, "call", call)
    remedies = {"id": "AUTHOR_VALIDATION", "scope": pilot.OVERALL,
                "observed": ["ALLOCATION_TARGET_MISSING:SWR-001", "ALLOCATION_TARGET_MISSING:SWR-002"]}
    issued = pilot.create_design(Path.cwd(), {}, {**design, "decisions": "unfrozen scratch " * 5000}, remedies)
    assert set(pilot.view_blocks(issued["static"])) == set(pilot.BLOCKS)
    assert "<<SWC>> as HAL_TIM" in issued["static"] and "<<SWC>> as LL_TIM" in issued["static"]
    assert 'interface "IF_hal_api" as IF_hal_api' in issued["static"]
    assert issued["static"].count("as HAL_TIM") == issued["static"].count("as IF_hal_api") == 1
    assert "HAL_TIM --> IF_hal_api" in issued["static"]
    assert issued["state"].count("@startuml") == issued["state"].count("@enduml") == 1
    assert "[*] --> Idle" in issued["state"]
    assert [row["requirement"] for row in issued["allocation"]] == ["SWR-001", "SWR-002"]
    assert issued["scenarios"] == [{"operation": "HAL_TIM_Base_Start", "component": "HAL_TIM", "element": "SC_TIM_01"}]
    assert "HAL_TIM_Base_Start" in issued["dynamic"]
    assert issued["upstream_assumptions"][0]["id"] == "opaque-finding-id"
    assert issued["upstream_assumptions"][0]["scope"] == pilot.OVERALL
    monkeypatch.setattr(pilot.structured, "call", lambda *a, **k: {
        "doc": {}, "errors": ["$.dynamic: unexpected author text"],
    })
    with pytest.raises(pilot.RepairRefused, match=r"AUTHOR_OUTPUT_INVALID:design:\$\.dynamic$"):
        pilot.create_design(Path.cwd(), {})


def test_scoped_repair_requires_unique_original_text_and_preserves_peer(design):
    patch = {"edits": [{"location": "static/HAL_SPI", "before": '"SPI HAL"', "after": '"SPI HAL IRQ"'}],
             "repair": {"expected": "Name IRQ ownership", "changed": "Changed the HAL label",
                        "evidence": "HAL static view", "adjacent_checks": "LL unchanged"}}
    revised = pilot.apply_scoped_repair(design, "HAL_SPI", patch)
    assert '"SPI HAL IRQ"' in revised["static"]
    assert not pilot.unaffected_component_changed(design, revised, "HAL_SPI")
    assert revised["dynamic"] == design["dynamic"]
    assert revised["repair"] == patch["repair"]
    assert '"SPI HAL IRQ"' not in design["static"]

    patch["edits"][0]["before"] = "missing anchor"
    with pytest.raises(pilot.RepairRefused, match="REPAIR_ANCHOR_IS_NOT_UNIQUE"):
        pilot.apply_scoped_repair(design, "HAL_SPI", patch)
    patch["edits"][0]["location"] = "static/LL_SPI"
    with pytest.raises(pilot.RepairRefused, match="REPAIR_LOCATION_OUTSIDE_SCOPE"):
        pilot.apply_scoped_repair(design, "HAL_SPI", patch)


def test_tim_rework_schema_requires_each_checklist_answer(design, monkeypatch):
    monkeypatch.setattr(pilot, "evidence", lambda *_: [])
    checks, scopes, _, _ = pilot.checklist()
    fix = {**verdict("SWE2-20", "FAIL"), "scope": "HAL_SPI"}

    def author(_model, _role, _task, _instructions, _sources, _criteria, schema, **options):
        invalid = {"edits": [], "repair": {**design["repair"], "changed": "  "}}
        errors = pilot.structured.validate(invalid, schema)
        assert all(any(error.startswith(f"$.repair.{field}:") for error in errors) for field in design["repair"])
        valid = {"edits": [], "repair": dict.fromkeys(design["repair"], "Verified the targeted change.")}
        assert not pilot.structured.validate(valid, schema)
        return valid

    monkeypatch.setattr(pilot, "model_call", author)
    result = pilot.tim_scoped_repair(Path.cwd(), {}, design, fix, checks, scopes)
    assert all(value.strip() for value in result["repair"].values())


def test_tim_hal_lifecycle_repair_pins_operation_sources(design, monkeypatch):
    intake = [{"path": f"input-{index}"} for index in range(3)]
    code = [
        {"path": "software/hal/stm32n6xx_hal_tim.c#HAL_TIM_Base_Init:L263-L326",
         "text": "htim->Lock = HAL_UNLOCKED;"},
        {"path": "software/hal/stm32n6xx_hal_tim.c#HAL_TIM_Base_Stop_DMA:L597-L645",
         "text": "htim->State = HAL_TIM_STATE_READY;"},
    ]
    unrelated = {"path": "software/hal/stm32n6xx_hal_tim.c#HAL_TIM_IC_Init:L100-L200"}
    monkeypatch.setattr(pilot, "evidence", lambda *_: [*intake, *code, unrelated])
    checks, scopes, _, _ = pilot.checklist()
    fix = {**verdict(pilot.TIM_HAL_LIFECYCLE_CHECK, "FAIL"), "scope": pilot.COMPONENTS[0],
           "correction": "Acquire __HAL_LOCK at Base_Init before MSP initialization."}

    def author(_model, _role, _task, instructions, sources, _criteria, _schema, *, optional_sources):
        assert all(source in sources for source in code)
        assert optional_sources == [unrelated]
        assert "Lock field initialization from an __HAL_LOCK acquisition" in instructions
        return {"edits": [], "repair": dict.fromkeys(design["repair"], "Checked delivered state changes.")}

    monkeypatch.setattr(pilot, "model_call", author)
    pilot.tim_scoped_repair(Path.cwd(), {}, design, fix, checks, scopes)


def test_scoped_repair_binds_numbered_table_row_without_an_echo(design):
    original = {"id": "IF_IRQ", "contract": "The platform configures the interrupt."}
    neighbor = {"id": "IF_DMA", "contract": "The software owns its DMA callback."}
    candidate = {**design, "interfaces": [original, neighbor]}
    revised = {**original, "contract": "The platform configures the interrupt priority before enabling it."}
    old_json = json.dumps(original, indent=2, sort_keys=True)
    for before in ("", old_json):
        patch = {"edits": [{"location": "interfaces/0", "before": before, "after": json.dumps(revised)}],
                 "repair": design["repair"]}
        assert pilot.apply_scoped_repair(candidate, "HAL_SPI", patch, allowed={"interfaces/0"})["interfaces"] == [
            revised, neighbor]
    patch["edits"][0]["before"] = json.dumps(neighbor)
    with pytest.raises(pilot.RepairRefused, match="REPAIR_ANCHOR_IS_NOT_UNIQUE:interfaces/0"):
        pilot.apply_scoped_repair(candidate, "HAL_SPI", patch, allowed={"interfaces/0"})
    with pytest.raises(pilot.RepairRefused, match="REPAIR_LOCATION_OUTSIDE_SCOPE:interfaces/0"):
        pilot.apply_scoped_repair(candidate, "HAL_SPI", patch, allowed={"interfaces/1"})
    assert candidate["interfaces"] == [original, neighbor]


def test_author_candidate_resume_checks_the_input_and_content_binding(tmp_path, design):
    run = tmp_path / "order" / "architecture"
    checks, scopes, checklist_seal, _ = pilot.checklist()
    policy = pilot.swe2_acceptance.profile(checks, {scope: pilot.checks_for(scope, scopes, {}) for scope in pilot.SCOPES})
    pilot.swe2_acceptance.register(run, policy, {"order": "SWE1"}, "sealed-source")
    failure = "PLANTUML_RENDER_FAILED:architecture_static.puml:line 7:section HAL_SPI"
    pilot.save_author_candidate(run, design, "sealed-source", checklist_seal, failure)
    assert pilot.recover_author_candidate(run, "sealed-source", checklist_seal, policy) == (design, failure)
    with pytest.raises(pilot.Refused, match="SWE2_PREVIOUS_AUTHOR_CANDIDATE_BINDING_CHANGED"):
        pilot.recover_author_candidate(run, "other-source", checklist_seal, policy)
    saved = pilot.read(run / pilot.AUTHOR_CANDIDATE)
    saved["design"]["decisions"] = "tampered"
    pilot.write(run / pilot.AUTHOR_CANDIDATE, saved)
    with pytest.raises(pilot.Refused, match="SWE2_PREVIOUS_AUTHOR_CANDIDATE_BINDING_CHANGED"):
        pilot.recover_author_candidate(run, "sealed-source", checklist_seal, policy)


def test_static_view_canonicalizes_supported_syntax_and_preserves_note_text():
    original = '''rectangle Timer peripheral boundary {
object "Timer registers" as TIM_Periph
}
appSW --(up) TIM_Periph : platform wiring
left of HAL_TIM
object "literal in notes" as EXAMPLE
end note
'''
    expected = '''rectangle "Timer peripheral boundary" {
rectangle "Timer registers" as TIM_Periph <<object>>
}
appSW -up- TIM_Periph : platform wiring
note left of HAL_TIM
object "literal in notes" as EXAMPLE
end note
'''
    assert pilot.normalize_static_body(original) == expected
    assert pilot.normalize_static_body(expected) == expected


def test_static_syntax_repair_preserves_draft_without_a_model_call(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot, "model_call", lambda *a, **k: pytest.fail("Static syntax fix needs no model call"))
    body = pilot.view_blocks(design["static"])
    body["SHARED"] += 'rectangle Peripheral boundary {\nobject "Registers" as REG\n}\n'
    previous = {**design, "static": pilot.compose_view(body)}
    fix = {"id": "AUTHOR_VALIDATION", "scope": pilot.OVERALL,
           "observed": ["PLANTUML_RENDER_FAILED:architecture_static.puml:line 4:section SHARED"]}
    repaired = pilot.create_design(Path.cwd(), {}, previous, fix)
    assert 'rectangle "Registers" as REG <<object>>' in repaired["static"]
    assert {field: value for field, value in repaired.items() if field != "static"} == {
        field: value for field, value in previous.items() if field != "static"
    }


def test_sequence_shorthand_preserves_labels_without_inventing_an_endpoint():
    original = "Client -> HAL : configure\n->[ready] update the register\nnote: Keep prior IRQ ownership\n```\n"
    expected = ("Client -> HAL : configure\nnote right of HAL\n[ready] update the register\nend note\n"
                "note across\nKeep prior IRQ ownership\nend note\n")
    assert pilot.normalize_sequence_body(original) == expected
    assert pilot.normalize_sequence_body(expected) == expected


def test_state_view_preserves_transitions_and_explanatory_context():
    assert pilot.normalize_state_body("statechart\n[*] --> RESET\nRESET --> READY\n", "HAL_SPI") == (
        "[*] --> RESET\nRESET --> READY\n"
    )
    assert pilot.normalize_state_body("note left\nstatechart\nShared boundary\nENDNOTE\n", "SHARED") == (
        "legend left\nstatechart\nShared boundary\nendlegend\n"
    )
    assert pilot.normalize_state_body("note left of LL_SPI (stateless driver)\nNo LL state machine.\nENDNOTE\n", "LL_SPI") == (
        "footer\nLL_SPI (stateless driver)\nNo LL state machine.\nendfooter\n"
    )


def test_missing_design_documentation_repairs_existing_draft(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot, "evidence", lambda *_: [])
    previous = {**design, "analyses": ""}

    def patch(model, role, task, instructions, sources, criteria, schema, **kwargs):
        assert task == "repair-draft-validation"
        evidence = json.loads(sources[-1]["text"])
        assert evidence["editable_sections"]["analyses"] == ""
        assert "DECISIONS_OR_ANALYSIS_MISSING" in evidence["finding"]["deterministic_validation"]
        return {"edits": [{"location": "analyses", "before": "", "after": "The ISR owns timer flag acknowledgement."}],
                "repair": design["repair"]}

    monkeypatch.setattr(pilot, "model_call", patch)
    fix = {"id": "AUTHOR_VALIDATION", "scope": pilot.OVERALL, "observed": ["DECISIONS_OR_ANALYSIS_MISSING"]}
    repaired = pilot.create_design(Path.cwd(), {}, previous, fix)
    assert repaired == {**previous, "analyses": "The ISR owns timer flag acknowledgement."}


def test_compiler_repair_sees_only_the_failed_view(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    unrelated = "Retain independent assumptions in the architecture record. " * 1600
    previous = {**design, "analyses": unrelated}
    fix = {"id": "AUTHOR_VALIDATION", "scope": pilot.OVERALL,
           "observed": ["PLANTUML_RENDER_FAILED:architecture_dynamic.puml:line 3:section SHARED"]}

    def patch(model, role, task, instructions, sources, criteria, schema):
        assert task == "repair-draft-plantuml"
        assert len(sources) == 1 and unrelated not in sources[0]["text"]
        sections = json.loads(sources[0]["text"])["editable_sections"]
        assert all(key.startswith("dynamic/") for key in sections)
        assert set(schema["properties"]["edits"]["items"]["properties"]["location"]["enum"]) == set(sections)
        return {"edits": [{"location": "dynamic/SHARED", "before": "participant Caller", "after": "actor Caller"}],
                "repair": design["repair"]}

    monkeypatch.setattr(pilot, "model_call", patch)
    repaired = pilot.create_design(Path.cwd(), {}, previous, fix)
    assert repaired["analyses"] == unrelated
    assert repaired["static"] == previous["static"]
    assert "actor Caller" in repaired["dynamic"]
    monkeypatch.setattr(pilot, "model_call", lambda *a, **k: {"edits": [], "repair": design["repair"]})
    with pytest.raises(pilot.RepairRefused, match="REPAIR_CHANGED_NO_COMPILER_EVIDENCE"):
        pilot.create_design(Path.cwd(), {}, previous, fix)


def test_tim_inspection_retries_an_empty_reply_with_the_same_frozen_scope(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot.structured, "schema_mode_for", lambda *_: ("json_schema", "test"))
    modes = []

    def inspect(ws, scope, manifest, current, checks, assigned, *, schema_mode=None, stream=True):
        assert current is design and scope == "HAL_TIM" and assigned == ["SWE2-20"]
        modes.append((schema_mode, stream))
        if len(modes) < 3:
            raise pilot.Refused("EMPTY_MODEL_OUTPUT:swe2-inspector")
        return {"items": [verdict("SWE2-20")]}

    monkeypatch.setattr(pilot, "inspect", inspect)
    assert pilot.inspect_scope(Path.cwd(), "HAL_TIM", {}, design, {}, ["SWE2-20"]) == {
        "items": [verdict("SWE2-20")], "response_mode": "json_schema",
    }
    assert modes == [(None, True), ("json_object", True), ("json_schema", False)]


def test_tim_intake_check_retries_with_the_frozen_receipt_and_scope(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot.structured, "schema_mode_for", lambda *_: ("json_schema", "test"))
    options = []

    def inspect(ws, scope, manifest, current, checks, assigned, **kwargs):
        assert current is design and scope == pilot.OVERALL and assigned == ["SWE2-10"]
        options.append(kwargs)
        if len(options) == 1:
            raise pilot.Refused("EMPTY_MODEL_OUTPUT:swe2-inspector")
        return {"items": [verdict("SWE2-10")]}

    monkeypatch.setattr(pilot, "inspect", inspect)
    result = pilot.inspect_scope(Path.cwd(), pilot.OVERALL, {}, design, {}, ["SWE2-10"], include_assumptions=False)
    assert result["items"] == [verdict("SWE2-10")]
    assert options == [{"include_assumptions": False},
                       {"include_assumptions": False, "schema_mode": "json_object", "intake_only": True}]


def test_tim_retries_a_malformed_json_object_with_the_strict_response_schema(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    modes = []

    def inspect(ws, scope, manifest, current, checks, assigned, *, schema_mode=None):
        assert current is design and assigned == ["SWE2-20"]
        modes.append(schema_mode)
        if schema_mode == "json_object":
            raise pilot.Refused("INSPECTOR_OUTPUT_CONTRACT:swe2-inspector:SCHEMA")
        return {"items": [verdict("SWE2-20")]}

    monkeypatch.setattr(pilot, "inspect", inspect)
    assert pilot.inspect_scope(Path.cwd(), "LL_TIM", {}, design, {}, ["SWE2-20"], schema_mode="json_object") == {
        "items": [verdict("SWE2-20")], "response_mode": "json_schema",
    }
    assert modes == ["json_object", "json_schema"]


def test_tim_successor_starts_with_the_recovery_mode_for_only_the_failed_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    scope = pilot.SCOPES[0]
    terminal = tmp_path / pilot.swe2_acceptance.FINAL
    pilot.write(terminal, {"phase_outcome": "BLOCKED",
                           "reason": f"INSPECTION_RETRY_EXHAUSTED:{scope}:MODEL_RESPONSE_REFUSED:swe2-inspector:NOT_JSON:Expecting value"})
    assert pilot.inspection_retry_modes(tmp_path) == {scope: "json_object"}
    pilot.write(terminal, {"phase_outcome": "BLOCKED",
                           "reason": f"INSPECTION_RETRY_EXHAUSTED:{scope}:EMPTY_MODEL_OUTPUT:swe2-inspector"})
    assert pilot.inspection_retry_modes(tmp_path) == {}
    pilot.write(terminal, {"phase_outcome": "BLOCKED", "reason": f"INSPECTION_RETRY_EXHAUSTED:{scope}:INSPECTION_INCOMPLETE"})
    assert pilot.inspection_retry_modes(tmp_path) == {}


def test_tim_component_contract_keeps_assumption_evidence_in_scope(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot, "evidence", lambda *_: [])
    scope = pilot.COMPONENTS[0]
    assumption = {"id": "tim-dma-ownership", "scope": pilot.OVERALL, "assumption": "Ownership is provisional",
                  "revalidation": "Confirm ownership against the vendor reference"}
    design = {**design, "upstream_assumptions": [assumption]}
    item = "SWE2-07"
    checks = {item: {"criterion": "Document the design decisions", "severity_if_failed": "major"}}
    include_assumption_verdict = False

    def model_call(model, role, task, instructions, sources, criteria, schema):
        material = json.loads(sources[-1]["text"])["design"]
        row, = material["upstream_assumptions"]
        assert row["id"] == assumption["id"]
        items = [dict(verdict(item), editorial=False, carry_forward=False, downstream_impact="", closure_check="")]
        response = {"items": keyed_verdicts(items), "asil_b": {}}
        if task == f"inspect:{scope}":
            assert "Return only items and asil_b" in instructions
            assert "upstream_assumptions" not in schema["properties"]
            misplaced = {**response, "upstream_assumptions": keyed_verdicts([verdict(row["id"])])}
            assert pilot.structured.validate(misplaced, schema)
            extra_property = {**response, "asil_b": keyed_verdicts([verdict("ISO6-T02-1A")])}
            assert pilot.structured.validate(extra_property, schema)
        else:
            assert row["revalidation"] == assumption["revalidation"]
            response["upstream_assumptions"] = keyed_verdicts([verdict(row["id"])]) if include_assumption_verdict else {}
        errors = pilot.structured.validate(response, schema)
        if task != f"inspect:{scope}" and not include_assumption_verdict:
            assert errors == [f"$.upstream_assumptions.{row['id']}: required"]
        else:
            assert not errors
        return response

    monkeypatch.setattr(pilot, "model_call", model_call)
    assert pilot.inspect(Path.cwd(), scope, {}, design, checks, [item])["upstream_assumptions"] == []
    with pytest.raises(pilot.Refused, match="UPSTREAM_ASSUMPTION_INSPECTION_INCOMPLETE"):
        pilot.inspect(Path.cwd(), pilot.OVERALL, {}, design, checks, [item])
    include_assumption_verdict = True
    result = pilot.inspect(Path.cwd(), pilot.OVERALL, {}, design, checks, [item])
    assert result["upstream_assumptions"] == [verdict(assumption["id"])]


def test_tim_assumption_batch_contract_exposes_only_assigned_records(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    target = {"id": "assigned", "evidence": "Reference manual 54.4.4", "revalidation": "Check the wrap state"}
    design = {**design, "upstream_assumptions": [target, {**target, "id": "other"}]}

    def evidence(*args, assumption_ids, assumption_evidence):
        assert assumption_ids == [target["id"]]
        assert assumption_evidence == target["evidence"]
        return []

    def model_call(model, role, task, instructions, sources, criteria, schema):
        assert json.loads(sources[-1]["text"])["design"]["upstream_assumptions"] == [target]
        assert schema["properties"]["upstream_assumptions"]["required"] == [target["id"]]
        answer = {"items": {}, "asil_b": {}, "upstream_assumptions": keyed_verdicts([verdict(target["id"])])}
        assert not pilot.structured.validate(answer, schema)
        return answer

    monkeypatch.setattr(pilot, "evidence", evidence)
    monkeypatch.setattr(pilot, "model_call", model_call)
    result = pilot.inspect(Path.cwd(), pilot.OVERALL, {}, design, {}, [], assumption_ids=[target["id"]])
    assert result["upstream_assumptions"] == [verdict(target["id"])]


def test_tim_rework_exposes_only_the_assumption_named_in_the_finding(design, monkeypatch):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot, "evidence", lambda *_: [])
    original = {"id": "pinned-assumption", "scope": pilot.OVERALL, "assumption": "Unconfirmed vendor behavior",
                "evidence": "Bound vendor input", "rationale": "Open upstream", "downstream_impact": "Conditional",
                "revalidation": "Keep the complete original evidence for unrelated work"}
    design = {**design, "upstream_assumptions": [original]}
    checks, scopes, _, _ = pilot.checklist()
    fix = {"id": "SWE2-20", "scope": pilot.OVERALL, "correction": "Document the interrupt ownership"}
    before = json.dumps(original, ensure_ascii=False, separators=(",", ":"))
    changed = {**original, "revalidation": "Verify the referenced interrupt contract"}
    after = json.dumps(changed, ensure_ascii=False, separators=(",", ":"))
    seen = []

    def model_call(model, role, task, instructions, sources, criteria, schema, **options):
        context = json.loads(sources[-1]["text"])
        seen.append(context)
        edit_fields = schema["properties"]["edits"]["items"]["properties"]
        assert set(edit_fields["location"]["enum"]) == set(context["editable_sections"])
        invented = {"edits": [{"location": "dynamic/HAL_TIM (SC_TIM_03)", "before": "a", "after": "b"}],
                    "repair": design["repair"]}
        assert any("$.edits[0].location" in error for error in pilot.structured.validate(invented, schema))
        if "assumption" in schema["properties"]:
            assert context["registered_assumption"] == original
            assert "upstream_assumptions/0" not in context["editable_sections"]
            assert not any(key.startswith(("allocation/", "scenarios/")) for key in context["editable_sections"])
            answer = {"edits": [], "assumption": {key: value for key, value in changed.items() if key != "id"},
                      "repair": dict.fromkeys(design["repair"], "Verified the targeted revalidation.")}
            assert not pilot.structured.validate(answer, schema)
            return answer
        return {"edits": [{"location": "upstream_assumptions/0", "before": before, "after": after}],
                "repair": design["repair"]}

    monkeypatch.setattr(pilot, "model_call", model_call)
    with pytest.raises(pilot.RepairRefused, match="REPAIR_LOCATION_OUTSIDE_SCOPE"):
        pilot.tim_scoped_repair(Path.cwd(), {}, design, fix, checks, scopes)
    assert "upstream_assumptions/0" not in seen[0]["editable_sections"]
    assert seen[0]["assumption_inventory"] == [{"id": original["id"], "scope": pilot.OVERALL}]
    targeted = {**fix, "id": "SWE2-10", "assumption_id": original["id"]}
    repaired = pilot.tim_scoped_repair(Path.cwd(), {}, design, targeted, checks, scopes)
    assert repaired["upstream_assumptions"] == [changed]
    assert design["upstream_assumptions"] == [original]


def test_tim_repair_drops_only_optional_sources_if_final_framing_exceeds_budget(monkeypatch):
    from forge_factory.lrtx import profile

    profile_id = "local-rtx-v2-omniverse2-ornith-think-afo-finite-review-20261104"
    monkeypatch.setenv("FORGE_LRTX_PROFILE", profile_id)
    monkeypatch.setattr(pilot, "MODULE", "tim")
    local = profile.load(profile_id)
    model = profile.role_models(local)["author"]
    input_limit = local["runtime"]["context_limit_tokens"] - 20000 - local["gateway"]["reasoning"][model]["extra_output_tokens"]
    required = {"path": "frozen finding", "text": "Required evidence", "sha256": "required"}
    optional = {"path": "extra source", "text": "Optional excerpt", "sha256": "optional"}
    sizes = []

    def packet(*, sources, **_):
        sizes.append(len(sources))
        estimated = input_limit + 1 if sources == [required, optional] else input_limit - 1
        return {"sources": sources, "accounting": {"estimated_prompt_tokens": estimated, "serialized_chars": 100}}

    def call(packet, **_):
        assert packet["sources"] == [required]
        return {"doc": {}, "errors": []}

    monkeypatch.setattr(pilot.structured, "packet", packet)
    monkeypatch.setattr(pilot.structured, "call", call)
    assert pilot.model_call(model, "swe2-author", "repair", "Correct the finding", [required], [], {},
                            optional_sources=[optional]) == {}
    assert sizes == [1, 2, 1]


@pytest.fixture
def inspection(tmp_path, monkeypatch, design):
    checks, scopes, checklist_seal, _ = pilot.checklist()
    inputs = "pinned-swe1-and-delivery"
    run = tmp_path / "run"
    controls = pilot.swe2_acceptance.profile(checks, {scope: pilot.checks_for(scope, scopes, {}) for scope in pilot.SCOPES})
    pilot.swe2_acceptance.register(run, controls, {"order": "SPI-SWE1"}, inputs)

    def render(root, doc):
        for field, name in pilot.VIEWS.items():
            if doc[field]:
                (root / name).write_text(doc[field].strip() + "\n")
                (root / Path(name).with_suffix(".svg")).write_text("<svg/>")

    monkeypatch.setattr(pilot, "render", render)
    monkeypatch.setattr(pilot.structured, "skill", lambda _: {"sha256": "inspector-skill"})
    monkeypatch.setattr(pilot, "evidence", lambda *_: [{
        "path": "workproducts/SWE.1/requirement_attributes.json",
        "sha256": "pinned-swe1", "text": "The SPI driver shall complete the transfer."}])
    inspections = []
    failures = set()

    def model_call(model, role, task, _instructions, sources, criteria, schema):
        assert (model, role, schema) == (pilot.INSPECTOR, "swe2-inspector", pilot.REVIEW)
        packet = next(row for row in sources if "frozen PlantUML" in row["path"])
        material = json.loads(packet["text"])["design"]
        scope = task.split(":", 1)[1]
        alternatives = {proposal["item"] for proposal in material["asil_b_alternatives"] if proposal["scope"] == scope}
        inspections.append(scope)
        sent_checks = {line.split()[0] for line in criteria}
        assigned = [item for item in pilot.checks_for(scope, scopes, {}) if item in sent_checks]
        properties = pilot.asil_b_items(checks, assigned)
        assert all(any(line.startswith(item) for line in criteria) for item in properties)
        locator = f"design/static/{scope}" if scope != pilot.OVERALL else "design/static"
        response = {"items": [dict(verdict(item), editorial=False, carry_forward=False, downstream_impact="", closure_check="") for item in assigned], "asil_b": []}
        response["upstream_assumptions"] = [
            verdict(row["id"], "FAIL" if (scope, row["id"]) in failures else "PASS")
            for row in material["upstream_assumptions"] if scope == pilot.OVERALL
        ]
        for item in properties:
            cited_component = "HAL_SPI" if scope == pilot.OVERALL else scope
            citations = [{"source": locator, "excerpt": f"as {cited_component}"}]
            if item == "ISO6-T04-1B":
                citations.append({"source": "input/1", "excerpt": "shall complete the transfer"})
            failed = (scope, item) in failures
            assessment = "REJECTED_ALTERNATIVE" if failed else "ACCEPTED_ALTERNATIVE"
            response["asil_b"].append({**verdict(item, "FAIL" if failed else "PASS"), "citations": citations,
                                       "approach_assessment": assessment if item in alternatives else "DIRECT"})
        assert pilot.structured.validate(response, schema) == []
        return response

    monkeypatch.setattr(pilot, "model_call", model_call)
    baseline = pilot.freeze(run, design, inputs, checklist_seal)
    cache = {}

    def inspect(doc=design, baseline_id=baseline):
        return pilot.inspect_all(tmp_path, run, {}, doc, baseline_id, inputs, checks, scopes, checklist_seal, cache)

    return inspect, run, baseline, inputs, checks, checklist_seal, inspections, failures, cache


def test_tim_publishes_and_recovers_individual_inspection_batches(inspection, design, monkeypatch):
    _, fixture_run, _, inputs, checks, seal, _, _, _ = inspection
    _, scopes, _, _ = pilot.checklist()
    monkeypatch.setattr(pilot, "MODULE", "tim")
    manifest = {"trace_profile": True}
    controls = pilot.swe2_acceptance.profile(checks, {scope: pilot.checks_for(scope, scopes, manifest) for scope in pilot.SCOPES})
    previous_run = fixture_run.with_name("batched") / "architecture"
    pilot.swe2_acceptance.register(previous_run, controls, {"order": "SPI-SWE1"}, inputs)
    assumption = {"id": "tim-upstream-constraint", "scope": pilot.OVERALL, "assumption": "Bound the interface"}
    design = {**design, "upstream_assumptions": [assumption]}
    baseline = pilot.freeze(previous_run, design, inputs, seal)
    calls = []
    interrupt_second_batch = True

    def inspect_scope(ws, scope, manifest, current, review_checks, assigned, *, include_assumptions=True, schema_mode=None):
        assert schema_mode is None
        calls.append((scope, tuple(assigned)))
        if interrupt_second_batch and len(calls) == 2:
            raise pilot.Refused("no verdict in this batch")
        if not interrupt_second_batch and len(calls) == 1:
            size = pilot.TIM_COMPONENT_INSPECTION_BATCH_SIZE
            assert pilot.read(ws / "status.json")["progress"] == {"judged": size, "passed": size - 1, "total": 74}
        practices = pilot.asil_b_items(review_checks, assigned)
        assumptions = [verdict(assumption["id"])] if scope == pilot.OVERALL and include_assumptions else []
        assert bool(assumptions) == (scope == pilot.OVERALL and "SWE2-10" in assigned)
        failed_item = assigned[0] if interrupt_second_batch and len(calls) == 1 else None
        return {
            "items": [verdict(item, "FAIL" if item == failed_item else "PASS") for item in assigned],
            "asil_b": [dict(verdict(item), parent_check=parent) for item, (parent, _) in practices.items()],
            "upstream_assumptions": assumptions,
            "response_mode": "json_object",
        }

    monkeypatch.setattr(pilot, "inspect_scope", inspect_scope)
    with pytest.raises(pilot.Refused, match="no verdict in this batch"):
        pilot.inspect_all(previous_run, previous_run, manifest, design, baseline, inputs, checks, scopes, seal, {})
    first_scope, first_checks = calls[0]
    saved = pilot.read(previous_run / "status.json")
    assert saved["progress"] == {"judged": len(first_checks), "passed": len(first_checks) - 1, "total": 74}
    assert not (previous_run / pilot.swe2_acceptance.FINAL).exists()

    recovered, cache = pilot.recover_checkpoint(previous_run, inputs, seal, controls)
    resumed_run = previous_run.parent.with_name("successor") / "architecture"
    pilot.swe2_acceptance.register(resumed_run, controls, {"order": "SPI-SWE1"}, inputs)
    assert pilot.freeze(resumed_run, recovered, inputs, seal) == baseline
    calls.clear()
    interrupt_second_batch = False
    target_scope = pilot.COMPONENTS[1]
    target = pilot.checks_for(target_scope, scopes, manifest)[-1]
    review = pilot.inspect_all(resumed_run, resumed_run, manifest, recovered, baseline, inputs, checks, scopes, seal,
                               cache, priority=(target_scope, target))
    assert calls[0][0] == target_scope and calls[0][1][0] == target
    assert all(len(batch) <= pilot.TIM_COMPONENT_INSPECTION_BATCH_SIZE
               for scope, batch in calls if scope in pilot.COMPONENTS)
    assert not (set(first_checks) & {item for scope, batch in calls if scope == first_scope for item in batch})
    assert review[first_scope]["reused_checks"] == sorted(first_checks)
    assert review[pilot.OVERALL]["upstream_assumptions"] == [verdict(assumption["id"])]
    score = pilot.score(review, checks)
    assert (score["passed"], score["total"]) == (73, 74)
    assert {row["id"] for row in score["findings"]} == {first_checks[0]}


def test_tim_recovers_verified_assumptions_before_judging_parent(inspection, design, monkeypatch):
    _, fixture_run, _, inputs, checks, seal, _, _, _ = inspection
    _, scopes, _, _ = pilot.checklist()
    monkeypatch.setattr(pilot, "MODULE", "tim")
    manifest = {"trace_profile": True}
    controls = pilot.swe2_acceptance.profile(
        checks, {scope: pilot.checks_for(scope, scopes, manifest) for scope in pilot.SCOPES})
    attempts = [("finding-" + str(i)) for i in range(9)]
    design = {**design, "upstream_assumptions": [
        {"id": item, "scope": pilot.OVERALL, "assumption": "Bound the interface"} for item in attempts]}
    source = {"order": "SPI-SWE1", "assumption_sources": dict.fromkeys(attempts, {})}
    earlier = fixture_run.with_name("earlier") / "architecture"
    pilot.swe2_acceptance.register(earlier, controls, source, inputs)
    baseline = pilot.freeze(earlier, design, inputs, seal)
    reviewed = []
    seen_parent = []

    def inspect_scope(ws, scope, manifest, current, review_checks, assigned, *, assumption_ids=None,
                      include_assumptions=True):
        if assumption_ids is not None:
            assert scope == pilot.OVERALL and not assigned
            reviewed.extend(assumption_ids)
            if ws == earlier and assumption_ids[0] == attempts[4]:
                raise pilot.Refused("no verdict in this batch")
        if assigned == ["SWE2-10"]:
            assert not include_assumptions
            checkpoint = pilot.read(ws / "review-checkpoint.json")["reviews"][pilot.OVERALL]
            assert [row["id"] for row in checkpoint["pending_upstream_assumptions"]] == attempts
            assert checkpoint["items"] == []
            seen_parent.append(True)
        practices = pilot.asil_b_items(review_checks, assigned)
        return {
            "items": [verdict(item) for item in assigned],
            "asil_b": [dict(verdict(item), parent_check=parent) for item, (parent, _) in practices.items()],
            "upstream_assumptions": [verdict(item, "FAIL" if item == attempts[0] else "PASS")
                                     for item in assumption_ids or []],
        }

    monkeypatch.setattr(pilot, "inspect_scope", inspect_scope)
    with pytest.raises(pilot.Refused, match="no verdict in this batch"):
        pilot.inspect_all(earlier, earlier, manifest, design, baseline, inputs, checks, scopes, seal, {})
    activity = pilot.read(earlier / "status.json")
    assert activity["progress"] == {"judged": 48, "passed": 48, "total": 74}
    order = pilot.swe2_acceptance.order(earlier)
    acceptance = pilot.swe2_acceptance.snapshot(earlier, doc=order, activity=activity)
    floor = pilot.swe2_progress.view(earlier, order, activity, acceptance)
    cell = next(cell for cell in floor["cells"] if cell["id"] == "independent_inspection")
    assert cell["assumption_progress"] == {"judged": 4, "total": 9}
    assert cell["totals"]["judged"] == 48
    assert not seen_parent
    recovered, cache = pilot.recover_checkpoint(earlier, inputs, seal, controls)
    resumed = earlier.parent.with_name("resumed") / "architecture"
    pilot.swe2_acceptance.register(resumed, controls, source, inputs)
    assert pilot.freeze(resumed, recovered, inputs, seal) == baseline
    reviewed.clear()
    review = pilot.inspect_all(resumed, resumed, manifest, recovered, baseline, inputs, checks, scopes, seal, cache)
    assert reviewed == attempts[4:]
    assert seen_parent == [True]
    score = pilot.score(review, checks)
    assert (score["passed"], score["total"]) == (73, 74)
    assert [(row["id"], row["assumption_id"]) for row in score["findings"]] == [("SWE2-10", attempts[0])]


def test_tim_wrong_domain_claim_requires_authoritative_evidence_even_after_inspector_pass(design, monkeypatch):
    claim = "A wrong-domain pointer silently programs the wrong register space."
    architectural_context = "The peripheral has separate secure and nonsecure addresses."
    candidate = {**design, "interfaces": [
        {"id": "IF_TIM_REGISTERS", "contract": f"{architectural_context} {claim}"}]}
    docs = {"rm.md": architectural_context, "delivery-notes.md": claim}
    manifest = {"inputs": [{"path": "rm.md", "role": "reference_manual_memory_map"},
                           {"path": "delivery-notes.md", "role": "conversion_provenance"}]}
    monkeypatch.setattr(pilot, "source", lambda _, path: {"text": docs[path]})
    findings = pilot.tim_access_evidence_finding(Path.cwd(), manifest, candidate)
    assert len(findings) == 1
    item = pilot.TIM_WRONG_DOMAIN_CHECK
    checks, _, _, _ = pilot.checklist()
    independent = {"items": [verdict(item)], "asil_b": [], "upstream_assumptions": [],
                   "authority_findings": findings, "inspected_baseline": "frozen", "verified_baseline": "frozen",
                   "inspector": pilot.INSPECTOR, "skill_sha256": "skill", "reused": False}
    summary = pilot.score({"HAL_TIM": independent}, checks)
    assert (summary["passed"], summary["total"]) == (0, 1)
    assert independent["items"][0]["verdict"] == "PASS"
    assert pilot.finding_key(summary["findings"][0]) == ("HAL_TIM", item, "TIM_WRONG_DOMAIN_WRITE_SOURCE")
    group, = pilot.swe2_progress.inspection_groups({"HAL_TIM": [item]}, {"HAL_TIM": independent})
    assert (group["passed"], group["total"]) == (0, 1)
    assert any("Evidence finding" in row["text"] for row in group["details"])

    docs["rm.md"] += "\n" + claim
    assert not pilot.tim_access_evidence_finding(Path.cwd(), manifest, candidate)
    docs["rm.md"] = architectural_context
    candidate["interfaces"][0]["contract"] = architectural_context + " The wrong-domain access outcome is unverified."
    assert not pilot.tim_access_evidence_finding(Path.cwd(), manifest, candidate)


def test_tim_initial_pseudostate_arrows_do_not_describe_hal_lifecycle(design):
    static_state = pilot.compose_view({
        **dict.fromkeys(pilot.BLOCKS, ""),
        pilot.COMPONENTS[0]: "[*] --> RESET\n[*] --> READY : configured\n[*] --> BUSY : start",
    })
    candidate = {**design, "state": static_state}
    finding, = pilot.tim_state_evidence_finding(candidate)
    assert finding["id"] == "SWE2-21"
    candidate["state"] = static_state.replace("[*] --> READY", "RESET --> READY").replace("[*] --> BUSY", "READY --> BUSY")
    assert not pilot.tim_state_evidence_finding(candidate)


def test_tim_static_relationships_must_reach_the_declared_drivers(design, monkeypatch):
    monkeypatch.setattr(pilot, "COMPONENTS", ("HAL_TIM", "LL_TIM"))
    static = ('component "HAL TIM" as HAL_TIM\ncomponent "LL TIM" as LL_TIM\n'
              'hal <-->> appsw : handle\nll ..> periph : registers\nisr -> hal : IRQ\n'
              'appsw --> LL_TIM : prose may mention ll\n')
    candidate = {**design, "static": static}
    finding, = pilot.tim_static_driver_alias_finding(candidate)
    assert pilot.finding_key(finding) == ("HAL_TIM", "SWE2-13", "TIM_STATIC_DRIVER_RELATIONSHIP_ENDPOINTS")
    assert "hal → HAL_TIM, ll → LL_TIM" in finding["correction"]
    candidate["static"] = static.replace("hal <--", "HAL_TIM <--").replace("ll ..>", "LL_TIM ..>")
    candidate["static"] = candidate["static"].replace("-> hal :", "-> HAL_TIM :")
    assert not pilot.tim_static_driver_alias_finding(candidate)


def test_tim_missing_ll_trace_includes_device_register_authority(tmp_path, monkeypatch):
    operation = "LL_TIM_CC_EnablePreload"
    manual = pilot.TIM_REGISTER_AUTHORITY
    implementation = "software/ll/stm32n6xx_ll_tim.h"
    entries = [
        {"kind": "reference_manual", "path": manual, "locator": "54.5.2", "general": False,
         "input_id": "IN-02", "sha256": "manual", "text": "Bits 2:0 Reserved, must be kept at reset value."},
        {"kind": "vendor_code", "path": implementation, "locator": f"{operation}:L2200-L2214",
         "operation": operation, "sha256": "implementation", "text": "SET_BIT(TIMx->CR2, TIM_CR2_CCPC);"},
    ]
    guide = tmp_path / "guide.md"
    guide.write_text("Guide fixture\n")
    monkeypatch.setattr(pilot.vendor_recovery, "load", lambda *_: entries)
    monkeypatch.setattr(pilot, "input_file", lambda *_: guide)
    monkeypatch.setattr(pilot, "read", lambda *_: {"api": []})
    ordinary = pilot.tim_sources(tmp_path, pilot.OVERALL, {}, [], operations={operation})
    focused = pilot.tim_sources(tmp_path, pilot.OVERALL, {}, [], operations={operation}, ll_trace=True)
    added = {row["path"] for row in focused} - {row["path"] for row in ordinary}
    assert added == {f"{manual}#54.5.2", f"{implementation}#{operation}:L2200-L2214"}

    linked_operation = "LL_TIM_EnableCounter"
    linked_locator = f"{linked_operation}:L1900-L1910"
    entries.append({"kind": "vendor_code", "path": implementation, "locator": linked_locator,
                    "operation": linked_operation, "sha256": "implementation", "text": "SET_BIT(TIMx->CR1, TIM_CR1_CEN);"})
    entries.append({"kind": "reference_manual", "path": manual, "locator": "54.5.1", "general": False,
                    "input_id": "IN-02", "sha256": "manual", "text": "Control register 1"})
    requirements = [{"operations": [linked_operation], "links": [{"input_id": "IN-10", "locator": linked_locator},
                                                                 {"input_id": "IN-02", "locator": "54.5.1"}]}]
    isolated = pilot.tim_sources(tmp_path, "LL_TIM", {}, requirements, operations={operation, linked_operation},
                                 ll_trace=True, ll_trace_only=True)
    assert f"{implementation}#{linked_locator}" not in {row["path"] for row in isolated}
    locator_list = next(row["text"] for row in isolated if row["path"] == pilot.vendor_recovery.PATH)
    assert f"{implementation}#{linked_locator}" in locator_list
    assert f"{manual}#54.5.1" in locator_list


def test_tim_ll_requires_distinct_hardware_exclusions_and_requirement_gaps(design, monkeypatch):
    components = ("HAL_TIM", "LL_TIM")
    monkeypatch.setattr(pilot, "COMPONENTS", components)
    monkeypatch.setattr(pilot, "BLOCKS", (*components, "SHARED"))
    manual = pilot.TIM_REGISTER_AUTHORITY
    manifest = {"inputs": [{"path": manual}], "scope": ["TIM2/TIM3/TIM4/TIM5", "Out of scope: LL commutation"]}
    sections = {"54.5.2": "Bits 2:0 Reserved, must be kept at reset value.",
                "54.5.8": "OC1FE output compare fast enable", "54.5.10": "OC3FE output compare fast enable"}
    monkeypatch.setattr(pilot.vendor_recovery, "load", lambda *_: [
        {"kind": "reference_manual", "path": manual, "locator": key, "text": value}
        for key, value in sections.items()])
    monkeypatch.setattr(pilot, "inventory", lambda *_: [*pilot.TIM_LL_COMMUTATION, *pilot.TIM_LL_FAST_MODE])
    monkeypatch.setattr(pilot, "selected_requirements", lambda *_: [])
    blocks = {"SHARED": "participant Client\nparticipant Driver", "HAL_TIM": "", "LL_TIM": ""}
    candidate = {**design, "dynamic": pilot.compose_view(blocks)}
    findings = pilot.tim_ll_applicability_findings(Path.cwd(), manifest, candidate)
    assert {row["validation_code"] for row in findings} == {
        "TIM_LL_APPLICABILITY_UNRECORDED", "TIM_LL_REQUIREMENT_GAP_UNRECORDED"}

    excluded = ", ".join(pilot.TIM_LL_COMMUTATION)
    gaps = ", ".join(pilot.TIM_LL_FAST_MODE)
    candidate["decisions"] = (f"{excluded} are out of scope. RM0486 section 54.5.2 identifies the CR2 bits as reserved.\n\n"
                              f"{gaps} remain a SWE.1 gap under RM0486 section 54.5.8. Revalidate before detailed design.")
    assert not pilot.tim_ll_applicability_findings(Path.cwd(), manifest, candidate)
    blocks["LL_TIM"] = "Client -> Driver : LL_TIM_CC_EnablePreload(TIM2)"
    candidate["dynamic"] = pilot.compose_view(blocks)
    finding, = pilot.tim_ll_applicability_findings(Path.cwd(), manifest, candidate)
    assert finding["validation_code"] == "TIM_LL_APPLICABILITY_UNRECORDED"
    assert "LL_TIM_CC_EnablePreload" in finding["observed"]


def test_rework_routes_one_bound_scenario_before_its_component_finding():
    broad = {"scope": "LL_TIM", "id": "SWE2-18", "severity": "major", "editorial": False}
    earlier = {**broad, "scenario_id": "SC_TIM_11"}
    later = {**broad, "scenario_id": "SC_TIM_12"}
    critical = {**broad, "id": "SWE2-26", "severity": "critical"}
    assert sorted([broad, later, critical, earlier], key=pilot.rework_priority) == [critical, earlier, later, broad]


@pytest.mark.parametrize("preservation,origin,excerpt,passed,progress", [
    ("PRESERVED", "EXISTING", "participant Caller", 2, True),
    ("PRESERVED", "EXISTING", "participant Caller", 1, True),
    ("PRESERVED", "INTRODUCED", "participant Caller", 2, False),
    ("PRESERVED", "EXISTING", "participant Absent", 2, False),
    ("REGRESSION", "EXISTING", "participant Caller", 2, False),
])
def test_rework_progress_requires_independent_evidence_for_newly_recorded_findings(
        design, tmp_path, monkeypatch, preservation, origin, excerpt, passed, progress):
    old_target = {**verdict("SWE2-13", "FAIL"), "scope": "HAL_SPI"}
    old_peer = {**verdict("SWE2-14", "FAIL"), "scope": "HAL_SPI"}
    added = {**verdict("SWE2-20", "FAIL"), "scope": "HAL_SPI"}
    previous = {"passed": 1, "total": 3, "findings": [old_target, old_peer]}
    latest = {"passed": passed, "total": 3, "findings": [added, old_peer] if passed == 1 else [added]}
    candidate = {**design, "static": design["static"].replace('"SPI HAL"', '"SPI HAL driver"')}
    monkeypatch.setattr(pilot, "verify_frozen", lambda *_: None)

    def compare(_model, role, task, _instructions, sources, _criteria, schema):
        assert role == "swe2-inspector" and task == "compare-repair-progress"
        material = json.loads(sources[0]["text"])
        assert '"SPI HAL driver"' in material["changed_evidence"]["static/HAL_SPI"]["after"]
        assert "participant Caller" in material["unchanged_evidence"]["dynamic/SHARED"]
        assert material["newly_recorded_findings"] == {"1": added}
        assert schema["properties"]["findings"]["required"] == ["1"]
        return {"preservation": preservation, "evidence": "Inspected the changed component relationship.",
                "findings": {"1": {"origin": origin, "location": "dynamic/SHARED", "excerpt": excerpt}}}

    monkeypatch.setattr(pilot, "model_call", compare)
    assert pilot.compare_repair(tmp_path, (previous, design, "prior"), (latest, candidate, "revised"),
                                pilot.finding_key(old_target), "inputs", "checklist", 2) is progress
    receipt = pilot.read(tmp_path / "rework-comparison-002.json")
    assert receipt["new_findings"] == {"1": added} and receipt["verified_progress"] is progress


def test_tim_reinspection_transmits_a_prior_finding_for_the_same_check(inspection, design, monkeypatch):
    _, fixture_run, _, inputs, checks, seal, _, _, _ = inspection
    _, scopes, _, _ = pilot.checklist()
    monkeypatch.setattr(pilot, "MODULE", "tim")
    manifest = {"trace_profile": True}
    controls = pilot.swe2_acceptance.profile(
        checks, {scope: pilot.checks_for(scope, scopes, manifest) for scope in pilot.SCOPES})
    run = fixture_run.with_name("revised") / "architecture"
    pilot.swe2_acceptance.register(run, controls, {"order": "SPI-SWE1"}, inputs)
    baseline = pilot.freeze(run, design, inputs, seal)
    scope = pilot.COMPONENTS[0]
    original = verdict("SWE2-21", "FAIL")
    prior = {scope: {"items": [original], "verified_baseline": "previous"}}

    def inspect_scope(ws, owner, manifest, current, review_checks, assigned, *, previous_findings):
        assert owner == scope and assigned[0] == "SWE2-21"
        assert previous_findings == [original]
        raise pilot.Refused("fixture ends before model call")

    monkeypatch.setattr(pilot, "inspect_scope", inspect_scope)
    with pytest.raises(pilot.Refused, match="fixture ends before model call"):
        pilot.inspect_all(run, run, manifest, design, baseline, inputs, checks, scopes, seal,
                          prior, priority=(scope, "SWE2-21"))


def test_tim_replaces_only_the_corrupt_sequence_body_and_keeps_source_links(design, monkeypatch):
    scope = pilot.COMPONENTS[0]
    operation = "HAL_TIM_Base_Start"
    broken = "appsw -> HAL : HAL_TIM_TIMTIT_TIMTIT_TIMTIT(instance)"
    first = f"group SC_TIM_01 start\nnote across\n{operation}\nend note\n{broken}\nend"
    second = f"group SC_TIM_02 start\nnote across\n{operation}\nend note\n{broken}\nend"
    shapes = {**dict.fromkeys(pilot.BLOCKS, ""), "SHARED": "participant appsw\nparticipant HAL",
              scope: first + "\n" + second}
    candidate = {**design, "dynamic": pilot.compose_view(shapes)}
    findings = pilot.tim_sequence_evidence_findings(candidate)
    assert [row["scenario_id"] for row in findings] == ["SC_TIM_01", "SC_TIM_02"]
    monkeypatch.setattr(pilot, "tim_author_contract", lambda _: {
        "scenarios": {"SC_TIM_01": {"component": scope, "operations": [operation]}}})
    monkeypatch.setattr(pilot, "selected_requirements", lambda *_: [{"id": "SWR-001", "operations": [operation]}])
    monkeypatch.setattr(pilot, "tim_sources", lambda *_, operations:
                        [{"path": "delivered implementation", "text": next(iter(operations))}])

    def model_call(model, role, task, instructions, sources, criteria, schema, *, optional_sources):
        assert role == "swe2-author" and task == "repair-sequence:SC_TIM_01"
        context = json.loads(sources[0]["text"])
        assert context["requirements"] == [{"id": "SWR-001", "operations": [operation]}]
        assert broken not in sources[0]["text"]
        assert optional_sources[0]["text"] == operation
        return {"body": f"appsw -> HAL : {operation}(instance) · SWR-001", "repair": design["repair"]}

    monkeypatch.setattr(pilot, "model_call", model_call)
    repaired = pilot.tim_sequence_repair(Path.cwd(), {}, candidate, findings[0])
    assert [row["scenario_id"] for row in pilot.tim_sequence_evidence_findings(repaired)] == ["SC_TIM_02"]
    assert second in repaired["dynamic"]
    assert f"note across\n{operation}\nend note\nappsw -> HAL : {operation}" in repaired["dynamic"]
    assert repaired["scenarios"] == candidate["scenarios"]
    assert repaired["allocation"] == candidate["allocation"]


def test_all_nine_verdicts_at_each_scope_and_immutable_review_reuse(inspection, design):
    inspect, run, baseline, inputs, checks, seal, calls, _, cache = inspection
    report = pilot.score(inspect(), checks)
    assert report["passed"] == report["total"]
    assert not report["findings"]
    assert set(report["asil_b"]) == set(pilot.SCOPES)
    for result in report["asil_b"].values():
        assert len(result["items"]) == 9
        assert result["inspected_baseline"] == result["verified_baseline"] == baseline
        assert all(ref["source_sha256"] for entry in result["items"] for ref in entry["citations"])
    assert calls == list(pilot.SCOPES)

    # A cached parent PASS without the row-level inspection cannot be reused.
    cache["HAL_SPI"].pop("asil_b")
    assert not inspect()["HAL_SPI"]["reused"]
    assert calls[-1] == "HAL_SPI"

    candidate = deepcopy(design)
    candidate["static"] = candidate["static"].replace('"SPI HAL"', '"SPI HAL revised"')
    new_baseline = pilot.freeze(run, candidate, inputs, seal)
    reviewed = inspect(candidate, new_baseline)
    assert reviewed["LL_SPI"]["reused"]
    assert reviewed["LL_SPI"]["inspected_baseline"] == baseline
    assert reviewed["LL_SPI"]["verified_baseline"] == new_baseline
    assert not reviewed["HAL_SPI"]["reused"]
    assert not reviewed[pilot.OVERALL]["reused"]


def test_failed_asil_items_fail_parent_once_and_hold_above_threshold(inspection):
    inspect, run, baseline, _, checks, _, _, failures, _ = inspection
    failures.update({("HAL_SPI", "ISO6-T03-1F"), ("HAL_SPI", "ISO6-T03-1I")})
    report = pilot.score(inspect(), checks)
    assert report["above_threshold"]
    assert report["passed"] == report["total"] - 1
    assert report["scope_verdicts"]["HAL_SPI"] == "FAIL"
    assert {pilot.finding_key(row) for row in report["findings"]} == {
        ("HAL_SPI", "SWE2-20", "ISO6-T03-1F"), ("HAL_SPI", "SWE2-20", "ISO6-T03-1I")}
    assert pilot.finish(run, baseline, report, stop=pilot.quality_stop(report, 3, "NO_VERIFIED_PROGRESS")) == 2
    package = pilot.read(run / "offline_review.json")
    assert package["phase_outcome"] == "BLOCKED"
    assert package["inspection"]["asil_b"] == report["asil_b"]


def test_unchanged_scope_reuses_individual_passes_and_rechecks_failed_parent(inspection):
    inspect, run, baseline, _, checks, _, calls, failures, _ = inspection
    failures.add(("HAL_SPI", "ISO6-T03-1F"))
    first = inspect()["HAL_SPI"]
    result = inspect()["HAL_SPI"]
    assert calls[len(pilot.SCOPES):] == ["HAL_SPI"]
    assert set(result["reused_checks"]) == {row["id"] for row in first["items"]} - {"SWE2-20"}
    assert result["reused_check_sources"]["SWE2-13"] == {"order": run.parent.name, "baseline": baseline}
    assert pilot.score({"HAL_SPI": result}, checks)["findings"][0]["asil_b_id"] == "ISO6-T03-1F"


def test_floor_reports_the_seven_steps_and_verified_rework_closure(inspection, design, tmp_path, monkeypatch):
    from forge_factory.lrtx import floor_api

    _, _, _, _, _, _, _, failures, _ = inspection
    order_id = "WO-SWE2-SPI-TEST"
    run = tmp_path / "workorders" / order_id / "architecture"
    manifest = {"inputs": [{"path": "hal_driver_guideline.md"}]}
    handoff = {"order": "SWE1-SPI", "baseline": "BL-SWE.1-001", "decision": "PASS", "findings": []}
    requirement = {"id": "SWR-001", "operations": ["HAL_SPI_Send"]}
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(pilot, "bind_inputs", lambda _: (manifest, "bound-inputs"))
    monkeypatch.setattr(pilot, "swe1_handoff", lambda _: handoff)
    monkeypatch.setattr(pilot, "selected_requirements", lambda *_: [requirement])
    monkeypatch.setattr(pilot, "inventory", lambda _, scope: [] if scope == "LL_SPI" else ["HAL_SPI_Send"])
    design["static"] = design["static"].replace("actor Caller", "actor Caller\n' IF_SPI")
    design["dynamic"] = design["dynamic"].replace("participant Caller", "participant Caller\n' SC-01 HAL_SPI_Send")
    design.update(interfaces=[{"id": "IF_SPI", "contract": "SPI transfer"}],
                  allocation=[{"requirement": "SWR-001", "component": "HAL_SPI", "element": "HAL_SPI"}],
                  scenarios=[{"operation": "HAL_SPI_Send", "component": "HAL_SPI", "element": "SC-01"}])
    failures.add(("HAL_SPI", "ISO6-T03-1F"))

    def report():
        hall = next(row for row in floor_api.floor(focus=order_id)["halls"] if row["id"] == "SWE.2")
        progress = hall["swe2_progress"]
        return progress, {cell["id"]: cell for cell in progress["cells"]}

    def create(_, manifest, current, fix):
        view, cells = report()
        assert cells["intake"]["state"] == "complete"
        if not fix:
            assert view["active"] == "architecture_authoring"
            assert cells["independent_inspection"]["totals"]["judged"] == 0
            return deepcopy(design)
        assert view["active"] == "rework"
        assert any("acknowledgement" in row["text"] for row in cells["rework"]["details"])
        assert cells["rework"]["summary"] == "0 verified closures · 1 author attempt"
        failures.clear()
        return {**current, "static": current["static"].replace('"SPI HAL"', '"SPI HAL IRQ"'),
                "repair": {key: "IRQ acknowledgement checked" for key in current["repair"]}}

    monkeypatch.setattr(pilot, "create_design", create)
    assert pilot.run_pilot(tmp_path, run) == 0
    view, cells = report()
    assert list(cells) == list(pilot.swe2_progress.STEPS)
    assert all(cell["state"] == "complete" for cell in cells.values())
    assert cells["freeze"]["summary"] == "2 diagrams rendered · 1 trace link resolved"
    totals = cells["independent_inspection"]["totals"]
    assert totals["judged"] == totals["passed"] == totals["total"] and totals["reused"] > 0
    assert cells["rework"]["summary"].startswith("1 verified closure")
    assert view["active"] == "acceptance_and_handoff"


def test_floor_drops_prior_baseline_verdicts_and_keeps_recovery_context(inspection, monkeypatch):
    inspect, run, baseline, _, checks, _, _, _, _ = inspection
    score = pilot.score(inspect(), checks)
    acceptance = pilot.swe2_acceptance
    frame = acceptance.floor_order(run, 0, None)["swe2_progress"]
    assert frame["baseline"] == baseline and frame["cells"][4]["totals"]["passed"] > 0
    pilot.status(run, state="INSPECTING", baseline="another-baseline", score=score, score_baseline=baseline)
    monkeypatch.setattr(acceptance, "worker_identity", lambda *_: None)
    frame = acceptance.floor_order(run, 0, None)["swe2_progress"]
    assert frame["interrupted"] and frame["reason"] == "SWE2_WORKER_EXITED"
    assert frame["cells"][4]["state"] == "blocked"
    assert frame["cells"][4]["totals"]["judged"] == 0
    assert frame["cells"][4]["previous_baseline_score"] == {"passed": score["passed"], "total": score["total"]}
    assert frame["cells"][4]["summary"] == "Current inspection checkpoint unavailable"


@pytest.mark.parametrize("case", ["missing", "duplicate", "invented", "foreign", "no-upstream"])
def test_inspection_requires_current_scoped_property_evidence(case, design):
    checks, _, _, _ = pilot.checklist()
    assigned = ["SWE2-28"]
    item = "ISO6-T04-1B"
    material = pilot.review_material("HAL_SPI", design)
    refs = pilot.citation_sources(material, [{"path": "SWE1", "text": "Transfer shall complete", "sha256": "input"}])
    row = {**verdict(item), "approach_assessment": "DIRECT", "citations": [
        {"source": "design/static/HAL_SPI", "excerpt": "as HAL_SPI"},
        {"source": "input/1", "excerpt": "Transfer shall complete"},
    ]}
    rows = [row]
    if case == "missing":
        rows = []
    elif case == "duplicate":
        rows.append(row)
    elif case == "invented":
        row["citations"][0]["excerpt"] = "Unrecorded protection"
    elif case == "foreign":
        row["citations"][0] = {"source": "design/static/LL_SPI", "excerpt": "as LL_SPI"}
    else:
        row["citations"].pop()
    response = {"items": [dict(verdict("SWE2-28"), editorial=False)], "asil_b": rows}
    with pytest.raises(pilot.Refused, match="ASIL_B_(INSPECTION_INCOMPLETE|CITATION_UNBOUND|UPSTREAM_EVIDENCE_MISSING)"):
        pilot.validate_review("HAL_SPI", response, assigned, pilot.asil_b_items(checks, assigned), refs, {})


@pytest.mark.parametrize("outcome", ["bound", "unknown", "no-design"])
def test_tim_retries_only_rejected_citations_without_changing_the_verdict(design, monkeypatch, outcome):
    monkeypatch.setattr(pilot, "MODULE", "tim")
    monkeypatch.setattr(pilot.structured, "schema_mode_for", lambda *_: ("json_schema", "test"))
    monkeypatch.setattr(pilot, "evidence", lambda *_: [
        {"path": "accepted SWE.1", "text": "Transfer shall complete", "sha256": "req"},
        {"path": "unrelated input", "text": "Unrelated delivery notes", "sha256": "notes"},
    ])
    checks, _, _, _ = pilot.checklist()
    scope = pilot.COMPONENTS[0]
    assigned = ["SWE2-20", "SWE2-28"]
    property_ids = pilot.asil_b_items(checks, assigned)
    trace = "ISO6-T04-1B"
    rejected = {trace, "ISO6-T03-1F"}
    citation = {"source": f"design/static/{scope}", "excerpt": f"as {scope}"}
    response = {
        "items": [dict(verdict(item), editorial=False, carry_forward=False, downstream_impact="", closure_check="")
                  for item in assigned],
        "asil_b": [
            {**verdict(item, "FAIL" if item == "ISO6-T03-1F" else "PASS"), "approach_assessment": "DIRECT",
             "citations": [{"source": citation["source"], "excerpt": "Invented model element"}]
             if item in rejected else [citation]}
            for item in property_ids
        ],
    }
    calls = []

    def model_call(model, role, task, instructions, sources, criteria, schema, *, schema_mode=None):
        calls.append((task, schema_mode))
        if task == f"inspect:{scope}":
            keyed = {field: keyed_verdicts(items) for field, items in response.items()}
            assert not pilot.structured.validate(keyed, schema)
            return keyed
        assert model == pilot.INSPECTOR and role == "swe2-inspector"
        targets = set(schema["required"])
        assert targets <= rejected
        assert {line.split(":")[0] for line in criteria} == targets
        assert not any("unrelated input" in row["path"] for row in sources)
        assert any(row["path"].startswith("input/1") for row in sources) == (trace in targets)
        if targets == rejected or (trace in targets and not schema_mode):
            raise pilot.Refused("EMPTY_MODEL_OUTPUT:swe2-inspector")
        design_rows = next(row["text"] for row in sources if row["path"].startswith(f"design/static/{scope} — "))
        design_choice = next(line.split()[0] for line in design_rows.splitlines() if f"as {scope}" in line)
        if trace in targets:
            input_choice = next(row["text"].split()[0] for row in sources if row["path"].startswith("input/1 — "))
            trace_choices = {"bound": [design_choice, input_choice], "unknown": ["C99999999"], "no-design": [input_choice]}
            result = {trace: trace_choices[outcome]}
        else:
            result = {"ISO6-T03-1F": [design_choice]}
        assert not pilot.structured.validate(result, schema)
        return result

    monkeypatch.setattr(pilot, "model_call", model_call)
    if outcome == "bound":
        review = pilot.inspect(Path.cwd(), scope, {}, design, checks, assigned)
        assert review["items"] == response["items"]
        before = {row["id"]: row["verdict"] for row in response["asil_b"]}
        assert {row["id"]: row["verdict"] for row in review["asil_b"]} == before
        original_trace = next(row for row in response["asil_b"] if row["id"] == trace)
        assert original_trace["citations"][0]["excerpt"] == "Invented model element"
    else:
        expected = "INSPECTION_CITATION_REFERENCE_UNKNOWN" if outcome == "unknown" else "ASIL_B_DESIGN_EVIDENCE_MISSING"
        with pytest.raises(pilot.Refused, match=expected):
            pilot.inspect(Path.cwd(), scope, {}, design, checks, assigned)
    assert calls == [(f"inspect:{scope}", None), *[(f"inspect-citations:{scope}", None)] * 3,
                     (f"inspect-citations:{scope}", "json_object")]


@pytest.mark.parametrize("rehash", [False, True])
def test_tampered_frozen_plantuml_refuses_inspection(inspection, rehash):
    inspect, run, baseline, _, _, _, calls, _, _ = inspection
    frozen = run / "baselines" / baseline
    static = frozen / pilot.VIEWS["static"]
    static.write_text("different architecture")
    expected = "FROZEN_ARCHITECTURE_CHANGED"
    if rehash:
        receipt = pilot.read(frozen / "baseline.json")
        receipt["files"][static.name] = pilot.sha256_file(static)
        pilot.write(frozen / "baseline.json", receipt)
        expected = "FROZEN_ARCHITECTURE_MODEL_CHANGED"
    with pytest.raises(pilot.Refused, match=expected):
        inspect()
    assert not calls


@pytest.fixture
def alternative():
    return {"scope": "HAL_SPI", "item": "ISO6-T03-1I",
            "approach": "Use a scheduler-owned transfer queue to serialize peripheral access.",
            "rationale": "One consumer holds the transfer's register and buffer ownership through completion.",
            "evidence": "Sequence SPI-Transfer and the owner table in the resource analysis."}


def test_alternative_requires_independent_decision_and_reinspection(inspection, design, alternative):
    inspect, run, baseline, inputs, checks, seal, _, failures, _ = inspection
    inspect()
    changed = deepcopy(design)
    changed["asil_b_alternatives"] = [alternative]
    assert pilot.structured.validate(changed, pilot.DESIGN) == []
    proposed_baseline = pilot.freeze(run, changed, inputs, seal)
    assert proposed_baseline != baseline
    stored = pilot.read(run / "baselines" / proposed_baseline / "architecture_evidence.json")
    assert stored["asil_b_alternatives"] == [alternative]
    verified = inspect(changed, proposed_baseline)
    assert not verified["HAL_SPI"]["reused"]
    assert verified["LL_SPI"]["reused"]
    assert not verified[pilot.OVERALL]["reused"]
    rows = {r["id"]: r for r in verified["HAL_SPI"]["asil_b"]}
    assert rows[alternative["item"]]["author_alternative"] == alternative
    assert rows[alternative["item"]]["approach_assessment"] == "ACCEPTED_ALTERNATIVE"
    accepted = pilot.score(verified, checks)
    assert accepted["findings"] == []
    assert accepted["passed"] == accepted["total"]

    failures.add(("HAL_SPI", alternative["item"]))
    # Force a fresh inspection with an updated rationale on a newly frozen model.
    changed["asil_b_alternatives"] = [{**alternative, "rationale": "Revised rationale for the queue."}]
    next_baseline = pilot.freeze(run, changed, inputs, seal)
    report = pilot.score(inspect(changed, next_baseline), checks)
    finding, = report["findings"]
    assert finding["approach_assessment"] == "REJECTED_ALTERNATIVE"
    assert finding["asil_b_id"] == alternative["item"]
    assert report["above_threshold"]
    assert pilot.finish(run, next_baseline, report) == 2


@pytest.mark.parametrize(("change", "code"), [
    ({"item": "ISO6-T99-1A"}, "TARGET_UNKNOWN"),
    ({"scope": "OTHER"}, "TARGET_UNKNOWN"),
    ({"rationale": " "}, "JUSTIFICATION_MISSING"),
])
def test_alternative_proposal_targets_and_justification(design, alternative, change, code):
    design["asil_b_alternatives"] = [{**alternative, **change}]
    finding, = pilot.validate_asil_b_alternatives(design)
    assert finding.startswith(f"ASIL_B_ALTERNATIVE_{code}")


def test_alternative_for_an_unaffected_component_is_preserved(design, alternative):
    candidate = {**design, "asil_b_alternatives": [alternative]}
    assert pilot.unaffected_component_changed(design, candidate, "LL_SPI")
    assert not pilot.unaffected_component_changed(design, candidate, "HAL_SPI")


def test_proposal_cannot_replace_the_inspectors_assessment(design, alternative):
    checks, _, _, _ = pilot.checklist()
    assigned = ["SWE2-20"]
    properties = pilot.asil_b_items(checks, assigned)
    refs = pilot.citation_sources(pilot.review_material("HAL_SPI", design), [])
    rows = [{**verdict(item), "approach_assessment": "DIRECT",
             "citations": [{"source": "design/static/HAL_SPI", "excerpt": "as HAL_SPI"}]} for item in properties]
    response = {"items": [dict(verdict("SWE2-20"), editorial=False)], "asil_b": rows}
    with pytest.raises(pilot.Refused, match="ASIL_B_ALTERNATIVE_ASSESSMENT_MISSING_OR_INCONSISTENT"):
        pilot.validate_review("HAL_SPI", response, assigned, properties, refs, {alternative["item"]: alternative})


@pytest.mark.parametrize(("scenario", "expected"), [
    ("automatic", "PASS_WITH_OPEN_FINDINGS"),
    ("manual", "MANUAL_REWORK_REQUIRED"),
    ("no-quality-stop", "BLOCKED"),
    ("at-threshold", "BLOCKED"),
    ("mandatory", "BLOCKED"),
])
def test_shared_acceptance_dispositions(inspection, scenario, expected):
    inspect, run, baseline, _, checks, _, _, _, _ = inspection
    judgment = inspect()
    target = "SWE2-20" if scenario == "mandatory" else "SWE2-07"
    row = next(item for item in judgment["HAL_SPI"]["items"] if item["id"] == target)
    row.update(verdict="FAIL", carry_forward=True,
               downstream_impact="The explanation needs revision. Component behavior and contracts are unchanged.",
               closure_check="Verify the revised decision record against the same interface contracts.")
    summary = pilot.score(judgment, checks)
    assert summary["above_threshold"]
    if scenario == "manual":
        pilot.swe2_acceptance.configure(run, {"revision": 0, "enabled": True, "manual_rework": True}, "floor")
    elif scenario == "at-threshold":
        summary.update(passed=9, total=10, percentage=90, above_threshold=False)
    stop = None if scenario == "no-quality-stop" else pilot.quality_stop(summary, 4, "NO_VERIFIED_PROGRESS")
    rc = pilot.finish(run, baseline, summary, stop=stop)
    package = pilot.read(run / "offline_review.json")
    assert package["phase_outcome"] == expected
    assert package["inspection"]["findings"]
    assert bool(rc) != (expected == "PASS_WITH_OPEN_FINDINGS")
    assert package["safety_approval"] is None
    if scenario == "automatic":
        gap, = package["open_findings"]
        assert gap["downstream_disposition"] == "INDEPENDENT_REVIEW_BEFORE_USE"
        assert gap["closure_check"]


def test_new_run_reuses_bound_checkpoints_only(inspection, design):
    inspect, run, baseline, inputs, checks, seal, calls, _, _ = inspection
    inspect()
    controls = pilot.swe2_acceptance.order(run)["policy"]
    current, reused = pilot.recover_checkpoint(run, inputs, seal, controls)
    assert current == design
    with pytest.raises(pilot.Refused, match="PREVIOUS_REVIEW_BINDING_CHANGED"):
        pilot.recover_checkpoint(run, "different-swe1", seal, controls)
    newer = run.parent / "next"
    pilot.swe2_acceptance.register(newer, controls, {"order": "SPI-SWE1"}, inputs, run)
    copied = pilot.freeze(newer, current, inputs, seal)
    pilot.checkpoint(newer, copied, inputs, seal, {}, reused)
    assert pilot.recover_checkpoint(newer, inputs, seal, controls) == (current, reused)
    _, scopes, _, _ = pilot.checklist()
    result = pilot.inspect_all(newer.parent, newer, {}, current, copied, inputs, checks, scopes, seal, reused)
    assert copied == baseline
    assert all(row["reused"] for row in result.values())
    assert calls == list(pilot.SCOPES)


def test_observer_recovers_only_the_orders_registered_scopes(inspection, monkeypatch):
    inspect, run, baseline, inputs, _, seal, _, _, _ = inspection
    inspect()
    doc = pilot.swe2_acceptance.order(run)
    monkeypatch.setattr(pilot, "SCOPES", ("HAL_TIM", "LL_TIM", pilot.OVERALL))
    assert pilot.swe2_acceptance.checkpoint_available(run, doc)

    pilot.checkpoint(run, baseline, inputs, seal, {"HAL_TIM": {"items": []}})
    assert not pilot.swe2_acceptance.checkpoint_available(run, doc)


def test_refused_inspection_retries_same_revision_without_author_rework(monkeypatch, design):
    calls = []

    def inspect(*args):
        calls.append(args[3])
        if len(calls) == 1:
            raise pilot.Refused("INSPECTION_INCOMPLETE")
        return {"items": [], "asil_b": []}

    monkeypatch.setattr(pilot, "inspect", inspect)
    assert pilot.inspect_scope(Path("."), "HAL_SPI", {}, design, {}, []) == {"items": [], "asil_b": []}
    assert calls == [design, design]


def upstream_assumption():
    finding = {"finding_id": "SWE1-F-009", "criterion": "Source trace",
               "evidence": "Exact integration start condition is open.",
               "downstream_impact": {"requirements": ["SWR-009"]}}
    assumption = {"id": finding["finding_id"], "scope": pilot.OVERALL,
                  "assumption": "Architecture starts transfers only in a caller-confirmed ready state.",
                  "rationale": "The source describes the ready state but leaves integration timing open.",
                  "evidence": "SWR-009 and the transfer precondition in the SPI reference manual.",
                  "downstream_impact": "Transfer start integration depends on the ready-state confirmation.",
                  "revalidation": "Confirm the start contract before SWE.3 implements it."}
    return finding, assumption


@pytest.mark.parametrize(("review", "expected"), [("PASS", "PASS"), ("FAIL", "BLOCKED"), ("MISSING", "BLOCKED")])
def test_upstream_assumption_controls_architecture_acceptance(inspection, design, review, expected):
    inspect, run, _, inputs, checks, seal, _, failures, _ = inspection
    finding, assumption = upstream_assumption()
    original = {"order": "SPI-SWE1", "baseline": "BL-SWE.1-001", "decision": "PASS_WITH_OPEN_FINDINGS",
                "findings": [finding], "assumption_sources": {finding["finding_id"]: finding}}
    record = pilot.swe2_acceptance.order(run)
    pilot.swe2_acceptance.write(run / pilot.swe2_acceptance.RECORD, {**record, "source": original})
    candidate = {**design, "upstream_assumptions": [assumption]}
    baseline = pilot.freeze(run, candidate, inputs, seal)
    if review == "FAIL":
        failures.add((pilot.OVERALL, finding["finding_id"]))
    summary = pilot.score(inspect(candidate, baseline), checks)
    if review == "MISSING":
        summary["upstream_assumption_reviews"].clear()
    if review == "FAIL":
        assert summary["passed"] == summary["total"] - 1
        assert summary["scope_verdicts"][pilot.OVERALL] == "FAIL"
    else:
        assert summary["passed"] == summary["total"]
    pilot.finish(run, baseline, summary)
    package = pilot.read(run / pilot.swe2_acceptance.FINAL)
    assert package["phase_outcome"] == expected
    assert package["source"] == original
    registered, = package["upstream_assumptions"]
    assert registered["assumption"] == assumption["assumption"]
    assert registered["upstream_finding"] == finding
    assert pilot.swe2_acceptance.snapshot(run)["upstream_assumptions"] == [registered]
    if expected == "PASS":
        assert not package["holds"]
        assert registered["inspection"]["verdict"] == "PASS"


def test_tim_inherited_assumptions_use_the_recorded_subject(monkeypatch):
    upstream = {
        "first": {"requirement_id": "SWR-126", "evidence": "SQ-05 SWR-070: conditional stop"},
        "set": {"requirement_id": "SET", "required_action": "Cover HAL_TIM_IC_MspInit and HAL_TIM_IC_MspDeInit."},
    }
    assert pilot.tim_assumption_subject(upstream["first"]) == {
        "requirement": "SWR-126", "different_requirement_in_evidence": "SWR-070"}
    monkeypatch.setattr(pilot, "selected_requirements", lambda *_: [
        {"id": "SWR-126", "operations": ["LL_TIM_OC_DisablePreload"]}])
    design = {"upstream_assumptions": [
        {"id": "first", "assumption": "Apply the conditional stop to SWR-070."},
        {"id": "set", "evidence": "SWR-097 provides the ARR bound."},
    ]}
    findings = pilot.tim_assumption_evidence_findings(Path.cwd(), design, upstream)
    assert {row["assumption_id"] for row in findings} == {"first", "set"}
    assert all(row["id"] == "SWE2-10" and not row["carry_forward"] for row in findings)
    design["upstream_assumptions"] = [
        {"id": "first", "assumption": "LL_TIM_OC_DisablePreload clears the selected preload enable bit."},
        {"id": "set", "evidence": "Revalidate the provision for HAL_TIM_IC_MspInit and HAL_TIM_IC_MspDeInit."},
    ]
    assert not pilot.tim_assumption_evidence_findings(Path.cwd(), design, upstream)


def test_every_inherited_finding_requires_an_explicit_assumption():
    finding, assumption = upstream_assumption()
    unbounded = {**finding, "finding_id": "SWE1-F-SET", "downstream_impact": {"requirements": []}}
    handoff = {"order": "SPI-SWE1", "findings": [finding, unbounded]}
    registered = pilot.assumption_sources(handoff, [])
    assert set(registered) == {row["finding_id"] for row in handoff["findings"]}
    assert list(pilot.assumption_sources(handoff, [], include_whole=False)) == [unbounded["finding_id"]]
    assert pilot.validate_assumptions([assumption], registered) == ["UPSTREAM_ASSUMPTION_COVERAGE"]
    assert pilot.validate_assumptions([assumption, {**assumption, "id": unbounded["finding_id"]}], registered) == []
    assert pilot.validate_assumptions(
        [{**assumption, "revalidation": ""}, {**assumption, "id": unbounded["finding_id"]}], registered
    ) == [f"UPSTREAM_ASSUMPTION_INCOMPLETE:{assumption['id']}"]


def test_unknown_impact_requires_architecture_wide_assumption():
    finding, assumption = upstream_assumption()
    finding["downstream_impact"]["requirements"] = []
    register = {finding["finding_id"]: finding}
    assert pilot.validate_assumptions([{**assumption, "scope": "HAL_SPI"}], register) == [
        f"UPSTREAM_ASSUMPTION_SCOPE_INVALID:{assumption['id']}"]
    assert pilot.validate_assumptions([assumption], register) == []
