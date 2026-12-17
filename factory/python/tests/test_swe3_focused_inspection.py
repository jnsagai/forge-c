import json

import pytest
from forge_factory.common import sha256_file
from forge_factory.lrtx import swe3_design as design
from forge_factory.lrtx import swe3_review as review
from forge_factory.lrtx import swe3_tasks as tasks
from forge_factory.lrtx.swe3_disposition import inspector_records


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_closed_instance_predicate_is_supplied_only_to_the_author_and_affected_item(tmp_path, monkeypatch, family):
    operation = f"HAL_{family}_Stop"
    predicate = f"IS_{family}_EXTENDED_INSTANCE"
    helper = f"{family}_DisableExtended"
    header = tmp_path / "device.h"
    header.write_text(
        f"#if defined(SECURE)\n#define {predicate}(x) (((x) == {family}1_S) || \\\n"
        f"  ((x) == {family}1_NS) || ((x) == {family}8_S))\n"
        f"#else\n#define {predicate}(x) (((x) == {family}1_NS) || ((x) == {family}8_NS))\n#endif\n"
    )
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14", "sha256": "a" * 64,
            "text": f"void {operation}(Handle *h) {{ if ({predicate}(h->Instance) != RESET) {{ {helper}(h); }} }}"}
    rule = {"manual": "reference.md", "prefix": family, "operation_prefixes": [f"HAL_{family}_"],
            "valid_numbers": ["2", "3", "4", "5"]}
    monkeypatch.setattr(design.swe3_module, "rules", lambda _: {"oracle_instances": rule})
    bundle = {"source": tmp_path, "files": {"reference.md": "b" * 64}, "manifest": {"target": {}},
              "delivery": {"files": [{"path": "device.h", "sha256": sha256_file(header)}]},
              "catalog": {operation: code}, "handoff": {"design": {"interfaces": []}}}
    monkeypatch.setattr(design, "operation_sources", lambda *a, **k: {
        "code": code, "scenario": {}, "signature": {}, "direct": [], "scenario_requirements": [],
        "applicability": [], "hardware": [],
    })
    author = design.op_material(bundle, {"id": "SWU-HAL-01", "responsibility": "Stop the peripheral"}, operation)
    selected = [source for source in author if source["path"] == design.INSTANCE_CAPABILITY_EVIDENCE]
    assert len(selected) == 1
    facts, = json.loads(selected[0]["text"])
    assert facts["predicate"] == predicate and facts["approved_instances_matching"] == []
    assert facts["approved_scope"]["instances"] == [family + str(number) for number in range(2, 6)]
    assert len(facts["definitions"]) == 2 and facts["guarded_body"] == f"{helper}(h);"
    item = {"authority": f"Review the branch that invokes {helper}.", "statement": "Preserve the accepted scope.", "oracle": ""}
    assert selected[0] in review.specification_item_sources(bundle, operation, [], "USPEC-HAL-01-01001", item)
    unconnected = {**item, "authority": "Review the return status."}
    assert selected[0] not in review.specification_item_sources(bundle, operation, [], "USPEC-HAL-01-01002", unconnected)
    assert not design.instance_capability_evidence(bundle, operation, {**code, "text": code["text"].replace("!=", "==")})

    original = header.read_text()
    for changed in (original.replace(f"{family}8_NS", f"{family}2_NS"),
                    original.replace(f"((x) == {family}8_NS)", "supports_extended(x)"),
                    original + f"#undef {predicate}\n"):
        header.write_text(changed)
        bundle["delivery"]["files"][0]["sha256"] = sha256_file(header)
        assert not design.instance_capability_evidence(bundle, operation, code)


def test_swe3_instance_evidence_reopens_only_correctness_and_testability(monkeypatch):
    frozen = [tasks.source("operation-source", "Sealed operation")]
    capability = tasks.source(design.INSTANCE_CAPABILITY_EVIDENCE, {"approved_instances_matching": []})
    checks = [(f"IQ-{index:02d}", f"Criterion {index}") for index in range(1, 13)]
    inspected = []

    def inspect(_runner, _scope, assigned, evidence, *, receipt_only=False, **_kwargs):
        inspected.append(([key for key, _ in assigned], evidence, receipt_only))
        return {key: {"receipt": "retained" if receipt_only else "rechecked"} for key, _ in assigned}

    monkeypatch.setattr(review, "inspect", inspect)
    result = review.inspect_specification(object(), "USPEC-HAL-01-01001", checks, [*frozen, capability], guided=True)
    assert inspected == [([key for key, _ in checks], frozen, True),
                         (["IQ-02"], [*frozen, capability], False), (["IQ-06"], [*frozen, capability], False)]
    assert {key for key, value in result.items() if value["receipt"] == "rechecked"} == {"IQ-02", "IQ-06"}


@pytest.mark.parametrize("family", ["TIM", "SPI"])
@pytest.mark.parametrize("existing", [False, True])
def test_macro_citation_preserves_exact_source_and_existing_focused_verdicts(tmp_path, family, existing):
    macro = f"IS_{family}_INSTANCE"
    text = (f"#define {macro}(instance) \\\n"
            f"  ((instance) == {family}_FIRST || \\\n"
            f"   (instance) == {family}_SECOND || \\\n"
            f"   (instance) == {family}_THIRD)")
    code = tasks.source(f"vendor/driver.h#{macro}:L20-L23", text)
    other = tasks.source("review-notes", text)
    spec, key = "USPEC-HAL-01-01003", "IQ-02"
    task = f"inspect-{spec}-1"
    folded = f"(instance) == {family}_FIRST || \\ (instance) == {family}_SECOND || (instance) == {family}_THIRD"
    row = {"status": "PASS", "reference": "E01", "quotation": folded, "classification": "NONE",
           "work_product": "NONE", "evaluation": "The specified instances agree.", "target": "", "action": ""}
    calls = []

    class Inspector:
        run = tmp_path

        def perform(self, role, request, prompt, evidence, schema, verify, **kwargs):
            assert role == "inspector"
            if request == task and kwargs.get("receipt_only"):
                assert verify({key: row})
                current = schema["properties"][key]["properties"]["quotation"].get("minLength")
                if existing and current:
                    return {"task": request, "key": "older", "answer": {key: row},
                            "proposal_sha256": "older", "role": "swe3-inspector", "skill": "skill",
                            "model": "qwen", "at": "now", "packet": "sealed"}
                return None
            calls.append(request)
            if request == task:
                assert "may include or omit its physical backslash line joins" in prompt
                assert not verify({key: row})
                assert not verify({key: {**row, "quotation": folded.replace(" \\ ", " ")}})
                for bad in ({**row, "reference": "E02"},
                            {**row, "quotation": folded.replace("SECOND", "FOURTH")},
                            {**row, "quotation": folded.replace("FIRST ||", "FIRST \\ ||")}):
                    assert verify({key: bad})
                return {"task": request, "answer": {key: row}, "receipt_sha256": "folded-source"}
            assert request == f"cite-{task}-{key}"
            answer = {"decision": "FINDING/TECHNICAL/USPEC", "evidence": "E01",
                      "verbatim": f"(instance) == {family}_THIRD", "evaluation": "The third instance is supported.",
                      "target": spec, "action": "List the third instance in the supported interface."}
            assert not verify({key: answer})
            return {"task": request, "key": "focused", "answer": {key: answer}, "receipt_sha256": "focused",
                    "role": "swe3-inspector", "skill": "skill", "model": "qwen", "at": "now", "packet": "sealed"}

    observed = review.inspect(Inspector(), spec, [(key, "Check the supported instances.")], [code, other], guided=True)
    assert calls == ([f"cite-{task}-{key}"] if existing else [task])
    assert observed[key]["status"] == ("FINDING" if existing else "PASS")


def test_aggregate_inspection_keeps_the_same_evidence_after_a_native_checkpoint(tmp_path):
    observed = {
        "ISO6-8.4.5-H": {"status": "PASS", "receipt": "assessed-state-limit"},
        "ISO6-8.4.4-A": {
            "status": "FINDING", "receipt": "assessed-interface", "action": "State the bound.",
            "classification": "TECHNICAL",
        },
    }
    fresh = tasks.source("assessed-methods", review.normalized_verdicts(observed))
    path = tmp_path / "independent-receipt.json"
    tasks.save(path, {"answer": observed})
    checkpointed = json.loads(path.read_bytes())["answer"]
    assert tuple(checkpointed) != tuple(observed)
    resumed = tasks.source("assessed-methods", review.normalized_verdicts(checkpointed))
    assert resumed == fresh
    assert next(row for row in json.loads(resumed["text"]) if row["status"] == "FINDING") == {
        "check": "ISO6-8.4.4-A", "status": "FINDING", "evidence": "assessed-interface",
        "action": "State the bound.", "classification": "TECHNICAL",
    }


@pytest.mark.parametrize("operation", ["LL_TIM_EnableCounter", "LL_SPI_Enable"])
@pytest.mark.parametrize("check", ["S3-CO-01", "S3-RV-01"])
def test_unit_followup_cites_new_primary_evidence_instead_of_repeating_a_method_finding(operation, check):
    code = tasks.source("sealed-vendor-implementation", f"{operation} performs a register write before validating its input.")
    method = tasks.source("assessed-methods", review.normalized_verdicts({review.VENDOR_NAMING_PROPERTY: {
        "status": "FINDING", "classification": "TECHNICAL", "action": "Evaluate the naming deviation.",
        "receipt": "original-independent-method-verdict",
    }}))

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "inspector"
            finding = {"status": "FINDING", "reference": "E02", "quotation": method["text"],
                       "evaluation": "Independent evaluation", "classification": "TECHNICAL", "work_product": "CODE",
                       "target": operation, "action": "Evaluate the naming deviation."}
            assert any(issue.startswith(f"SWE3_METHOD_FINDING_DUPLICATE:{check}:") for issue in verify({check: finding}))
            procedural = {**finding, "classification": "MISSING_EVIDENCE", "work_product": "DECISION",
                          "action": "Link the existing method verdict to its review record."}
            assert not verify({check: procedural})
            primary = {**finding, "reference": "E01", "quotation": code["text"],
                       "action": "Validate the input before the register write."}
            assert not verify({check: primary})
            return {"answer": {check: primary}, "receipt_sha256": task, "task": task}

    verdicts = review.inspect(Inspector(), "SWU-LL-13", [(check, "Assess the evidence for the unit.")], [code, method])
    assert verdicts[check]["action"] == "Validate the input before the register write."


@pytest.mark.parametrize("module", ["TIM", "SPI"])
def test_unmapped_inherited_assumptions_have_citable_scope_and_retain_the_technical_finding(module):
    operation = f"LL_{module}_Enable"
    assigned = [{"assumption": {"id": "open-scope-mapping"}, "applicability": "INDEPENDENT_REVIEW_REQUIRED",
                 "affected_operations": []},
                {"assumption": {"id": "outside-qualification"}, "applicability": "RETAIN_FOR_FULL_MODULE",
                 "affected_operations": [f"LL_{module}_Reset"]}]
    architecture = {"interfaces": [], "analyses": [], "deviations": [], "upstream_assumptions": []}
    sources = [tasks.source("handoff", {"pilot": [operation]}), tasks.source("agreed-architecture", architecture),
               tasks.source("trace-and-tools", {}), tasks.source("design-decisions", "Scoped design decision.")]
    units = {"SWU-LL-01": {"public_interfaces": {operation: {"signature": "void"}}, "verdicts": [], "method_open": []}}
    criterion = "S3-IN-02"

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "inspector" and list(schema["properties"]) == [criterion]
            scope = next(row for row in evidence if row["text"].startswith("inherited-assumption-implementation\n"))
            details = json.loads(scope["text"].split("\n", 1)[1])
            assert details["independent_review_required"] == ["open-scope-mapping"]
            assert details["retain_for_full_module"] == ["outside-qualification"]
            finding = {"status": "FINDING", "reference": scope["path"], "quotation": details["scope"],
                       "evaluation": "This inherited limitation still needs an evidence-based applicability decision.",
                       "classification": "MISSING_EVIDENCE", "work_product": "DECISION",
                       "target": "open-scope-mapping", "action": "Identify applicable implementation evidence or confirm the unresolved scope."}
            assert not verify({criterion: finding})
            return {"answer": {criterion: finding}, "receipt_sha256": task, "task": task}

    verdicts = review.inspect_full_design(Inspector(), [(criterion, "Inspect inherited assumptions")], sources, units,
                                         architecture, assigned, guided=True)
    assert verdicts[criterion]["status"] == "FINDING"


@pytest.mark.parametrize("module", ["TIM", "SPI"])
def test_presentation_progress_requires_signed_closure_and_an_untouched_existing_occurrence(tmp_path, monkeypatch, module):
    from forge_factory.lrtx import swe3_disposition as gate, swe3_rework as rework

    parent, trial = tmp_path / "original", tmp_path / "trial"
    finding_id = "presentation/presentation/SWE3-90"
    old_quote = f"The {module} unit describes executable behavior and behavioural scope."
    new_quote = "The write is initialized after the handle is initialised."
    before = "executable behavior"
    after = "executable behaviour"
    original = old_quote + "\n" + new_quote + "\n"
    for location, narrative in ((parent, original), (trial, original.replace(before, after))):
        document = location / gate.REPORT
        document.parent.mkdir(parents=True)
        document.write_text(narrative)
    tasks.save(trial / gate.DECISION_EDITS, [{"before": before, "after": after, "finding": finding_id, "receipt": "author-1"}])
    first = {"finding_id": finding_id, "group": "presentation", "status": "FINDING", "classification": "PRESENTATION",
             "work_product": "DECISION", "target": gate.REPORT, "quotation": old_quote, "receipt": "independent-1"}
    second = {**first, "quotation": new_quote, "receipt": "independent-2"}
    previous = {"holds": [], "inventory": [finding_id], "approved": [], "baseline_hash": "original", "inspection_id": "first",
                "findings": [first]}
    current = {**previous, "baseline_hash": "trial", "inspection_id": "second", "findings": [second]}

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify):
            assert role == "inspector" and task.startswith("inspect-presentation-closure-")
            answer = {"status": "PASS", "excerpt": after, "evaluation": "Same technical meaning with consistent spelling."}
            assert not verify(answer)
            assert verify({**answer, "excerpt": before})
            return {"answer": answer, "receipt_sha256": "focused-inspector"}

    proof = rework.editorial_progress(Inspector(), previous, current, first, parent, trial)
    assert proof["closure_receipt"] == "focused-inspector"
    record = {"task": gate.editorial_repair_task(proof), "answer": {"status": "PASS", "excerpt": after}}
    monkeypatch.setattr(gate, "verify_baseline", lambda *_: None)
    monkeypatch.setattr(gate, "inspector_records", lambda *_: {"focused-inspector": record})
    old_assessment, new_assessment = (dict(verdicts={"presentation": {"SWE3-90": row}}) for row in (first, second))
    disposition = {"finding": finding_id, "editorial_closure": proof, "accepted": True, "target_closed": True,
                   "introduced": [], "lost_approvals": [], "closed": [gate.editorial_occurrence_id(finding_id, proof)]}
    gate.verify_editorial_rework(tmp_path, {}, old_assessment, new_assessment, parent, trial, disposition)
    record["answer"]["excerpt"] = before
    with pytest.raises(ValueError, match="SWE3_EDITORIAL_REWORK_EVIDENCE_CHANGED"):
        gate.verify_editorial_rework(tmp_path, {}, old_assessment, new_assessment, parent, trial, disposition)
    assert not rework.editorial_progress(Inspector(), previous, {**current, "holds": [finding_id]}, first, parent, trial)
    assert not rework.editorial_progress(Inspector(), previous, {**current, "findings": [first]}, first, parent, trial)
    assert not rework.editorial_progress(Inspector(), previous, {**current, "findings": [
        {**second, "quotation": old_quote.replace(before, after)},
    ]}, first, parent, trial)
    (trial / gate.REPORT).write_text(original.replace(before, after) + "Additional unassigned edit.\n")
    assert not rework.editorial_progress(Inspector(), previous, current, first, parent, trial)


@pytest.mark.parametrize("operation", ["LL_TIM_EnableCounter", "LL_SPI_Enable"])
def test_rework_checklist_schema_limits_generation_to_the_current_authorized_targets(operation):
    from forge_factory.lrtx import structured, swe3_disposition as gate, swe3_rework as rework

    editorial = rework.scoped_checklist_schema({"DECISION": [gate.REPORT]})
    answer = {key: "Evidence" for key in editorial["required"]}
    answer.update(action="DECISION", target=gate.REPORT)
    assert not structured.validate(answer, editorial)
    assert structured.validate({**answer, "action": "VIEW", "target": gate.REPORT + " (narrative)"}, editorial)
    technical = rework.scoped_checklist_schema({"CONTRACT": [operation], "SPLIT_USPEC": ["USPEC-LL-01-01001"]})
    assert not structured.validate({**answer, "action": "CONTRACT", "target": operation}, technical)
    assert not structured.validate({**answer, "action": "SPLIT_USPEC", "target": "USPEC-LL-01-01001"}, technical)
    assert structured.validate({**answer, "action": "CODE", "target": operation}, technical)


def test_staged_unit_control_keeps_unrelated_verdict_packets_after_a_correction_changes_scope(monkeypatch):
    observed = {}

    def inspect(_, uid, checks, inputs, *, first, guided, criterion_sources):
        assert uid == "SWU-HAL-10" and guided
        for key, criterion in checks:
            observed[key] = (first, checks, inputs, criterion, [item for name, _ in checks
                                                              for item in criterion_sources.get(name, [])])
        return {key: key for key, _ in checks}

    monkeypatch.setattr(review, "inspect", inspect)
    checks = [(key, key) for key in ("S3-RV-01", "S3-VE-02", "S3-VE-03", "S3-VE-04")]
    inputs = [tasks.source("unit-evidence", "unchanged")]
    original = {}
    for label in ("unit correction under review", "correction moved to the LL unit"):
        observed.clear()
        verdicts = review.inspect_unit_controls(
            None, "SWU-HAL-10", checks, inputs, {"S3-VE-03": [tasks.source("correction", label)]},
            guided=True, staged=True,
        )
        assert set(verdicts) == {key for key, _ in checks}
        assert observed["S3-VE-03"][0] == 91 and observed["S3-VE-03"][-1]
        assert not observed["S3-VE-02"][-1]
        if original:
            assert observed["S3-VE-03"] != original["S3-VE-03"]
            assert all(observed[key] == original[key] for key in ("S3-RV-01", "S3-VE-02", "S3-VE-04"))
        original = dict(observed)


def test_staged_build_verdict_reuse_depends_on_actual_verification_evidence(monkeypatch):
    observed = {}

    def inspect(_, uid, checks, inputs, *, first, guided, criterion_sources):
        for key, _ in checks:
            observed[key] = (first, inputs, criterion_sources.get(key, []))
        return {key: key for key, _ in checks}

    monkeypatch.setattr(review, "inspect", inspect)
    criteria = [(key, key) for key in ("S3-RV-01", "S3-VE-02", "S3-VE-03", "S3-VE-04")]
    register = {"S3-VE-02": [tasks.source("verified-register-map", "The source-bound register probes passed.")]}

    def inspect_candidate(build, requirements):
        inputs = [tasks.source(path, value) for path, value in {
            "unit-contracts": "Exact delivered unit ABI", "implementation-and-tools": build,
            "unit-resource-measurement": "Header syntax checked. Caller stack evidence planned.",
            "upstream-assumptions": [], "unit-specifications": requirements,
        }.items()]
        verdicts = review.inspect_unit_controls(None, "SWU-LL-08", criteria, inputs, register, guided=True, staged=True)
        assert set(verdicts) == {key for key, _ in criteria}
        return dict(observed)

    original = inspect_candidate("verified compiler A", "one specification")
    corrected = inspect_candidate("verified compiler A", "two separately testable specifications")
    changed = inspect_candidate("verified compiler B", "two separately testable specifications")
    assert original["S3-VE-02"] == corrected["S3-VE-02"] != changed["S3-VE-02"]
    assert original["S3-VE-02"][0] == 92 and original["S3-VE-02"][2] == register["S3-VE-02"]
    assert original["S3-RV-01"] != corrected["S3-RV-01"]


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_Init", "HAL_SPI_Init"])
def test_inspector_cannot_propose_a_zero_check_omitting_verified_discrete_field_bits(operation, monkeypatch):
    family = operation.split("_")[1]
    register = f"{family}_CTRL"
    mask = 0x300070 if family == "TIM" else 0x800070
    fields = [{"register": register, "fields": [{"field": "SELECT", "mask": mask}]}]
    item = {"statement": f"The {operation} function shall clear SELECT in {register}."}
    spec = "USPEC-HAL-01-01001"
    profile = {"uspec_quality": {"individual": [{"id": "IQ-06", "criterion": "Judge the oracle."}]}}
    monkeypatch.setattr(review, "op_material", lambda *_: [])
    monkeypatch.setattr(review, "register_clear_groups", lambda *_: fields)

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            finding = {"status": "FINDING", "reference": "E02", "quotation": item["statement"],
                       "evaluation": "The intended check is missing.", "classification": "TECHNICAL",
                       "work_product": "USPEC", "target": spec,
                       "action": f"Add ({register} & 0xF8U) == 0U to the oracle to verify SELECT[4:0] == 00000."}
            assert verify({"IQ-06": finding}) == [
                f"SWE3_REVIEW_REGISTER_CLEAR_MASK:IQ-06:use the manual and delivered mask 0x{mask:08X}"
            ]
            correct = {**finding, "action": finding["action"].replace("0xF8", f"0x{mask:08X}")}
            assert not verify({"IQ-06": correct})
            assert not verify({"IQ-06": {**finding, "action": finding["action"].replace(register, "OTHER_CTRL")}})
            return {"task": task, "answer": {"IQ-06": correct}, "receipt_sha256": "source-bound-test"}

    verdicts = review.inspect_operation_items(Inspector(), {}, operation, {}, {spec: item}, {}, profile, guided=True)
    assert f"0x{mask:08X}" in verdicts[spec]["IQ-06"]["action"]


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_Init", "HAL_SPI_Init"])
def test_set_structure_review_keeps_wording_findings_at_their_individual_requirement(operation):
    spec = "USPEC-HAL-01-01001"
    statement = f"The {operation} function shall initialize the driver."
    items = {operation: {spec: {"statement": statement}}}
    profile = {"uspec_quality": {"set": [{"id": "SQ-04", "criterion": "Judge organization and release scope."}]}}
    individual = {spec: {"IQ-11": {"status": "FINDING", "classification": "PRESENTATION"}}}

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "inspector" and task == "inspect-SWU-HAL-01-set-21"
            repeated = {"status": "FINDING", "reference": "E01", "quotation": statement,
                        "classification": "PRESENTATION", "work_product": "USPEC", "target": spec,
                        "action": "Correct the grammar of the statement.", "evaluation": "An item wording issue."}
            assert verify({"SQ-04": repeated}) == [
                "SWE3_SET_WORDING_ALREADY_RECORDED:SQ-04:the item wording correction is already "
                "assigned to IQ-11. Judge the set's organization, identifiers and release scopes. "
                "Cite the separate set-level defect if there is one."
            ]
            structural = {**repeated, "action": "Organize this requirement under its assigned operation and release scope."}
            assert not verify({"SQ-04": structural})
            assert not verify({"SQ-04": {**repeated, "target": "USPEC-HAL-01-01002"}})
            assert not verify({"SQ-04": {**repeated, "classification": "TECHNICAL"}})
            return {"task": task, "answer": {"SQ-04": structural}, "receipt_sha256": "independent-structural-finding"}

    judged = review.inspect_specification_set(
        Inspector(), {"id": "SWU-HAL-01"}, items, {"manifest": {"target": {}}}, profile,
        guided=True, staged=True, item_verdicts=individual,
    )
    assert judged["SQ-04"]["status"] == "FINDING"
    assert judged["SQ-04"]["action"].startswith("Organize this requirement")
    assert individual[spec]["IQ-11"]["status"] == "FINDING"


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_Init", "HAL_SPI_Init"])
@pytest.mark.parametrize(("key", "evidence_path", "rejection"), [
    ("S3-SP-02", "specification-trace-scope", "SWE3_WHOLE_SPEC_DUPLICATE"),
    ("S3-WH-03", "downstream-handoff-scope", "SWE3_HANDOFF_FINDING_EVIDENCE"),
])
def test_whole_review_requires_underlying_evidence_for_an_additional_finding(operation, key, evidence_path, rejection):
    local_action = "Document the overlapping implementation witnesses for " + operation
    cross_unit_trace = "The same verification identifier is allocated to two different operations."
    inputs = [
        tasks.source("set-quality-assessment", {"SWU-HAL-10": [
            {"check": "SQ-05", "status": "FINDING", "evidence": "original-set-verdict", "action": local_action},
        ]}),
        tasks.source(evidence_path, cross_unit_trace),
    ]

    class ObservedChecks(Exception):
        pass

    class Runner:
        def perform(self, role, task, instructions, sources, schema, verify, **options):
            finding = {
                "status": "FINDING", "reference": "E01", "quotation": local_action, "target": "SWU-HAL-10",
                "evaluation": "An existing set finding is still tracked.", "action": "Link the two witnesses.",
                "classification": "TECHNICAL", "work_product": "USPEC",
            }
            assert verify({key: finding})[0].startswith(f"{rejection}:{key}:")
            suffix_with_metadata = local_action.split("implementation ", 1)[1] + '","check":"SQ-05"'
            assert suffix_with_metadata in inputs[0]["text"]
            crossed_field = {**finding, "quotation": suffix_with_metadata}
            assert verify({key: crossed_field})[0].startswith(f"{rejection}:{key}:")
            assert not verify({key: {**finding, "status": "PASS", "action": "", "target": "",
                                     "classification": "NONE", "work_product": "NONE"}})
            assert not verify({key: {**finding, "reference": "E02", "quotation": cross_unit_trace,
                                     "action": "Give each operation its own verification identifier."}})
            raise ObservedChecks

    with pytest.raises(ObservedChecks):
        review.inspect(Runner(), "whole", [(key, "Review complete USPEC trace and coverage.")], inputs, first=93, guided=True)


@pytest.mark.parametrize("operation", ["LL_TIM_EnableCounter", "LL_SPI_Enable"])
def test_design_decision_finding_cites_the_actual_artifact_instead_of_a_prior_disposition(operation):
    key = "S3-DD-04"
    prior = f"Remove the unsupported helper shown beside {operation}."
    underlying = "The decision orders release after the register write."
    inputs = [
        tasks.source("assessed-methods", [{"action": prior, "check": "ISO6-8.4.5-E", "status": "FINDING"}]),
        tasks.source("rendered-design", underlying),
    ]

    class ObservedChecks(Exception):
        pass

    class Runner:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            finding = {
                "status": "FINDING", "reference": "E01", "quotation": prior + '","check":"ISO6-8.4.5-E"',
                "target": "SWU-LL-07-static", "action": "Remove the unsupported helper.", "work_product": "VIEW",
                "classification": "TECHNICAL", "evaluation": "This issue is already tracked in the method review.",
            }
            assert verify({key: finding})[0].startswith("SWE3_DESIGN_FINDING_EVIDENCE:S3-DD-04:")
            assert not verify({key: {**finding, "reference": "E02", "quotation": underlying,
                                    "action": "Reconcile the order of the write and release."}})
            raise ObservedChecks

    with pytest.raises(ObservedChecks):
        review.inspect(Runner(), "SWU-LL-07", [(key, "Review design decisions and diagrams.")], inputs, guided=True)


def test_whole_specification_verdict_depends_on_actual_trace_and_set_review(monkeypatch):
    seen = {}

    def inspect(_, scope, checks, inputs, *, first, guided):
        for key, detail in checks:
            seen[key] = (first, detail, inputs)
        return {key: key for key, _ in checks}

    monkeypatch.setattr(review, "inspect", inspect)
    criteria = [
        ("S3-SP-02", "Review coverage across the complete specification set."),
        ("S3-RV-02", "Review the current rework disposition."),
        ("S3-WH-03", "Review item bindings for SWE.4."),
    ]
    arch = {"interfaces": [], "analyses": [], "deviations": [], "upstream_assumptions": []}

    def run(baseline, trace, set_verdict, handoff_scope="approved items"):
        evidence = [
            tasks.source("handoff", {"scope": 2, "candidate_baseline": baseline}),
            tasks.source("agreed-architecture", arch),
            tasks.source("trace-and-tools", {"compiler": baseline}),
            tasks.source("design-decisions", "Reviewed evidence for both units."),
            tasks.source("set-quality-assessment", set_verdict),
            tasks.source("rework-and-handoff-controls", {"attempt": baseline}),
            tasks.source("specification-trace-scope", {"forward": trace, "reverse": trace}),
            tasks.source("downstream-handoff-scope", handoff_scope),
        ]
        assert review.inspect_full_design(None, criteria, evidence, {}, arch, [], guided=True) == {
            key: key for key, _ in criteria
        }
        return dict(seen)

    original = run("baseline-1", "trace-a", {"covered": "a"})
    rebuilt = run("baseline-2", "trace-a", {"covered": "a"})
    changed_trace = run("baseline-2", "trace-b", {"covered": "a"})
    changed_set = run("baseline-2", "trace-a", {"covered": "b"})
    assert original["S3-SP-02"] == rebuilt["S3-SP-02"]
    assert original["S3-RV-02"] != rebuilt["S3-RV-02"]
    assert original["S3-SP-02"] != changed_trace["S3-SP-02"]
    assert original["S3-SP-02"] != changed_set["S3-SP-02"]
    assert original["S3-SP-02"][0] == 93
    change_handoff = run("baseline-1", "trace-a", {"covered": "a"}, "changed approved bindings")
    assert original["S3-WH-03"] != change_handoff["S3-WH-03"]
    assert original["S3-RV-02"] == change_handoff["S3-RV-02"]
    assert original["S3-WH-03"][0] == 94


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_Init", "HAL_SPI_Init"])
def test_handoff_scope_keeps_open_items_and_records_the_actual_downstream_target(operation):
    catalog = {"items": {
        "approved": {"operation": operation, "statement": "Initialise the handle.", "oracle": "Observe ready state."},
        "open": {"operation": operation, "statement": "Set the mode.", "oracle": "Observe the expected mode."},
    }}
    plan = {"tasks": [
        {"uspec": "approved", "unit": "SWU-HAL-10", "ut": "UT-001", "functions": [operation], "swrs": ["SWR-002"],
         "behaviour": "Initialise the handle."},
        {"uspec": "open", "unit": "SWU-HAL-10", "ut": "UT-002", "functions": ["UnexpectedOperation"], "swrs": [],
         "behaviour": "Reset the mode."},
    ]}
    verdicts = {
        "approved": {"IQ-01": {"status": "PASS", "receipt": "accepted"}},
        "open": {"IQ-01": {"status": "FINDING", "receipt": "retained-finding"}},
    }
    scope = json.loads(review.downstream_handoff_scope(catalog, plan, verdicts)["text"])
    assert scope["items"]["approved"]["item_quality_approved"]
    assert not scope["items"]["open"]["item_quality_approved"]
    assert scope["items"]["open"]["open_item_checks"] == {"IQ-01": "retained-finding"}
    assert scope["items"]["approved"]["test_plan_bindings"][0]["matches_authored_statement"]
    mismatched = scope["items"]["open"]["test_plan_bindings"][0]
    assert not mismatched["matches_authored_statement"]
    assert mismatched["functions"] == ["UnexpectedOperation"]


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_Init", "HAL_SPI_Init"])
def test_dynamic_design_evidence_ignores_only_downstream_oracle_changes(monkeypatch, operation):
    seen = []

    def inspect(_, scope, checks, inputs, **options):
        seen.append((checks, inputs, options))
        return {key: key for key, _ in checks}

    monkeypatch.setattr(review, "inspect", inspect)
    monkeypatch.setattr(review, "delivered_unit_source", lambda *_: tasks.source("delivery", "Frozen implementation"))
    unit = {"id": "SWU-HAL-10"}
    key = "USPEC-HAL-10-01001"
    item = {
        "operation": operation, "statement": f"The {operation} function shall report success.",
        "requirements": ["SWR-002"], "scenario": "SC_01", "authority": "Delivered C, lines 3–8",
        "oracle": "Observe the expected expected status.",
    }

    def evidence(specification):
        data = {"operations": {operation: {"design_receipt": "operation-commit"}}, "views": {},
                "items": {operation: {key: specification}}}
        assert review.inspect_design_views(None, unit, {}, data, {}, {}, static=False) == {
            check: check for check in review.DYNAMIC_VIEW_CHECKS
        }
        return seen[-1]

    original = evidence(item)
    assert evidence({**item, "oracle": "Observe the expected status."}) == original
    assert evidence({**item, "statement": f"The {operation} function shall return an error."}) != original
    assert evidence({**item, "authority": "Delivered C, lines 10–14"}) != original


@pytest.mark.parametrize("invalid", [1, 3, 7])
def test_focused_inspection_retains_valid_checks_and_independent_findings_across_orders(tmp_path, monkeypatch, invalid):
    def order(name, prev):
        root = tmp_path / name / "detailed-design"
        data = {
            "work_order": name,
            "input_receipt": "architecture",
            "profile_sha256": "profile",
            "previous": str(prev) if prev else None,
        }
        tasks.save(root / "order.json", {**data, "order_sha256": tasks.identity(data)})
        return root

    first = order("WO-FIRST", None)
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = first.parent, first, None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"inspector": "independent-fixture"}, {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "independent-skill"})

    def packet(**kw):
        return {**kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 400}}

    monkeypatch.setattr(tasks.structured, "packet", packet)
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda p: p["input_hash"])
    good = {
        "status": "PASS",
        "reference": "E01",
        "quotation": "the actual return value",
        "evaluation": "Observable return.",
        "action": "",
        "target": "",
        "work_product": "NONE",
        "classification": "NONE",
    }
    bad = {
        **good,
        "status": "FINDING",
        "quotation": "invented citation",
        "evaluation": "The alternate branch lacks an oracle.",
        "action": "Specify its observable status.",
        "target": "USPEC-X",
        "work_product": "USPEC",
        "classification": "TECHNICAL",
    }
    calls = []
    missing = [f"IQ-{n:02d}" for n in range(2, 2 + invalid)]
    groups = [missing[offset:offset + 4] for offset in range(0, invalid, 4)] if invalid > 1 else []
    grouped = []

    def inspector(p, **kwargs):
        calls.append(p["task"])
        assert p["role"] == "swe3-inspector"
        if p["task"] == "inspect-USPEC-X-1":
            return {"errors": [], "doc": {"IQ-01": good, **dict.fromkeys(missing, bad)}}
        keys = list(p["output_schema"]["properties"])
        if p["task"].endswith("-citations"):
            grouped.append(keys)
            assert keys in groups
            menus = json.loads(next(s["text"] for s in p["sources"] if s["path"] == "verbatim-excerpt-menus"))
            return {"errors": [], "doc": {
                key: {"decision": "FINDING/TECHNICAL/USPEC", "evidence": next(iter(menus[key])),
                      "verbatim": "altered" if invalid == 3 and key == "IQ-04" else "", "evaluation": bad["evaluation"],
                      "action": bad["action"], "target": bad["target"]}
                for key in keys
            }}
        assert keys == ["IQ-04" if invalid == 3 else "IQ-02"] and invalid < 7
        menu = json.loads(next(s["text"] for s in p["sources"] if s["path"] == "verbatim-excerpt-menu"))
        selected = next(iter(menu))
        assert menu[selected]["quotation"] == "Observe the actual return value during the alternate branch."
        return {"errors": [], "doc": {keys[0]: {
            "decision": "FINDING/TECHNICAL/USPEC", "evidence": selected, "verbatim": "",
            "evaluation": bad["evaluation"], "action": bad["action"], "target": bad["target"],
        }}}

    monkeypatch.setattr(tasks.structured, "call", inspector)
    source = tasks.source("contract", "Observe the actual return value during the alternate branch.")
    criteria = [("IQ-01", "observable"), *((key, "Verify this source-backed criterion") for key in missing)]
    args = ("USPEC-X", criteria, [source])
    decisions = review.inspect(runner, *args)
    roles = {"roles": runner.roles}
    records = inspector_records(first, roles)
    expected_calls = ["inspect-USPEC-X-1", *(["cite-inspect-USPEC-X-1-citations"] * len(groups))]
    if invalid == 1:
        expected_calls.append("cite-inspect-USPEC-X-1-IQ-02")
    elif invalid == 3:
        expected_calls.append("cite-inspect-USPEC-X-1-IQ-04")
    assert grouped == groups
    assert calls == expected_calls and len(records) == len(criteria)
    assert decisions["IQ-01"]["evaluation"] == good["evaluation"]
    assert decisions["IQ-02"]["status"] == "FINDING" and decisions["IQ-02"]["quotation"] == source["text"]
    runner.run, runner.previous = order("WO-NEXT", first), first
    assert review.inspect_specification(runner, *args, guided=True) == decisions
    assert inspector_records(runner.run, roles) == records and calls == expected_calls
    raw = next((runner.run / "unverified-tasks/inspect-USPEC-X-1").glob("*.json"))
    changed = json.loads(raw.read_bytes())
    changed["answer"]["IQ-01"]["evaluation"] = "altered"
    tasks.save(raw, changed)
    with pytest.raises(ValueError, match="CHANGED"):
        inspector_records(runner.run, roles)


def test_focused_decision_binds_evidence_and_finding_fields_without_changing_the_judgment():
    excerpt = "USPEC-X refines the requirement SWR-007."
    refs = {"E10": excerpt}
    token = f"E10#{tasks.identity(excerpt)[:12]}"
    menu = {token: {"reference": "E10", "quotation": excerpt}}
    schema = review.focused_schema(refs, menu)
    passing = {"decision": "PASS", "evidence": token, "verbatim": "", "evaluation": "Trace confirmed.", "action": "", "target": ""}
    assert not tasks.structured.validate(passing, schema)
    assert review.resolved_quote(passing, menu) == {
        **menu[token], "status": "PASS", "classification": "NONE", "work_product": "NONE",
        "evaluation": "Trace confirmed.", "action": "", "target": "",
    }
    decorated = {**passing, "evidence": f"{excerpt} ({token})"}
    assert tasks.structured.validate(decorated, schema)
    with pytest.raises(ValueError, match="unknown evidence"):
        review.resolved_quote(decorated, menu)
    with pytest.raises(ValueError, match="verbatim"):
        review.resolved_quote({**passing, "verbatim": "different text"}, menu)
    with pytest.raises(ValueError, match="action and target"):
        review.resolved_quote({**passing, "action": "Repair a missing trace."}, menu)
    assert tasks.structured.validate({**passing, "decision": "PASS/TECHNICAL/USPEC"}, schema)
    custom = {**passing, "evidence": "E10", "verbatim": "refines the requirement"}
    assert review.resolved_quote(custom, menu)["quotation"] in refs["E10"]


def test_guided_verdict_selects_a_contiguous_source_without_copying_it(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detail", None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"inspector": "independent-fixture"}, {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "independent-skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 400},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    calls = []

    def judge(packet, **kwargs):
        calls.append(packet["task"])
        key = "S3-IN-01"
        menu = json.loads(next(row["text"] for row in packet["sources"] if row["path"] == "exact-excerpt-menu-by-criterion"))
        selected = next(iter(menu[key]))
        fields = packet["output_schema"]["properties"][key]["properties"]
        reference = menu[key][selected]["reference"]
        assert reference in fields["reference"]["enum"] and selected not in fields["reference"]["enum"]
        assert fields["quotation"]["minLength"] == 8
        return {"errors": [], "doc": {key: {
            "status": "PASS", "reference": reference, "quotation": selected, "evaluation": "Verified source receipt.",
            "action": "", "target": "", "work_product": "NONE", "classification": "NONE",
        }}}

    monkeypatch.setattr(tasks.structured, "call", judge)
    evidence = "The accepted source receipt matches all the immutable program files."
    inputs = ("whole", [("S3-IN-01", "Check approved source receipt")], [tasks.source("intake", evidence)])
    result = review.inspect(runner, *inputs, guided=True)
    assert result["S3-IN-01"]["reference"] == "E01"
    assert result["S3-IN-01"]["quotation"] == evidence
    records = inspector_records(runner.run, {"roles": runner.roles})
    assert records[result["S3-IN-01"]["receipt"]]["answer"]["S3-IN-01"]["quotation"] == evidence
    assert review.inspect(runner, *inputs, guided=True) == result
    assert calls == ["inspect-whole-1"]


@pytest.mark.parametrize("native_evidence", [False, True])
def test_unit_inspection_can_use_original_vendor_body_and_helper_without_reopening_items(tmp_path, monkeypatch, native_evidence):
    class ObservedUnitScope(Exception):
        pass

    uid, spec = "SWU-HAL-10", "USPEC-HAL-10-01004"
    helper = {"path": "hal_tim.h", "locator": "__HAL_TIM_DISABLE:L1283-L1292", "text": "CCER & TIM_CCER_CCxE_MASK"}
    bundle = {
        "catalog": {
            "Init": {"path": "tim.c", "locator": "Init:L1-L2", "text": "void Init(void) { __HAL_TIM_DISABLE(); }", "support": [helper]},
            "DeInit": {"path": "tim.c", "locator": "DeInit:L8-L9", "text": "void DeInit(void) { __HAL_TIM_DISABLE(); }", "support": [helper]},
        },
        "manifest": {"target": "TIM"},
        "handoff": {"design": {"upstream_assumptions": []}},
    }
    data = {"operations": {"Init": {}, "DeInit": {}}, "items": {"Init": {spec: {}}}, "views": {}}
    profile = {
        "asil_b_design_practices": {k: [] for k in ("design_properties", "notations", "implementation", "implementation_properties")},
        "per_unit": ["S3-SP-01"], "uspec_quality": {"individual": []},
    }
    profile["asil_b_design_practices"]["coding_guidelines"] = []
    monkeypatch.setattr(review, "unit_evidence", lambda *_: data)
    monkeypatch.setattr(review, "check_lists", lambda _: {"S3-SP-01": "Check the specification."})
    monkeypatch.setattr(review, "op_material", lambda *_: [])
    inspected = []

    def inspect(_, scope, checks, inputs, **kwargs):
        inspected.append(scope)
        vendor = [item["text"] for item in inputs if item["path"] == "sealed-vendor-implementation"]
        if scope != uid:
            assert not vendor
            return {}
        assert len(vendor) == 1
        assert vendor[0].count(helper["locator"]) == 1
        assert vendor[0].count(helper["text"]) == 1
        assert all(row["text"] in vendor[0] for row in bundle["catalog"].values())
        assert "exact spelling" in checks[0][1]
        assert kwargs["guided"] is native_evidence
        raise ObservedUnitScope

    monkeypatch.setattr(review, "inspect", inspect)
    with pytest.raises(ObservedUnitScope):
        order = {"units": [{"id": uid, "operations": [{"operation": op} for op in data["operations"]]}]}
        if native_evidence:
            order["acceptance_evidence_version"] = 1
        review.review_all(tmp_path, tmp_path, order, bundle, profile, None, {"by_unit": {uid: {}}}, lambda *a, **k: None)
    assert inspected == [spec, uid + "-methods", uid]


def test_attribution_can_cite_the_exact_uspec_id_on_its_frozen_source_header():
    scope = "USPEC-LL-13-01002"
    sources = [tasks.source("other-evidence", "unrelated item"), tasks.source(scope, {"authority": "RM0486", "requirements": ["SWR-093"]})]
    good = {"status": "PASS", "reference": "E02", "quotation": scope, "evaluation": "Exact identity with allocated parent and authority.",
            "action": "", "target": "", "work_product": "NONE", "classification": "NONE"}

    class Probe:
        def perform(self, role, task, instructions, evidence, schema, verify, **kwargs):
            assert role == "inspector" and evidence[1]["text"].startswith(scope + "\n")
            assert not verify({"IQ-12": good})
            assert verify({"IQ-12": {**good, "reference": "E01"}})
            assert verify({"IQ-12": {**good, "quotation": "USPEC-LL-13-01003"}})
            assert verify({"IQ-02": good})
            return {"receipt_sha256": "independent-fixture", "answer": {"IQ-12": good}}

    assert review.inspect(Probe(), scope, [("IQ-12", "Identifiable and attributable")], sources)["IQ-12"]["status"] == "PASS"


def test_changed_specification_first_inspection_offers_exact_id_without_a_citation_retry(tmp_path, monkeypatch):
    root = tmp_path / "detailed-design"
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, root, None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"inspector": "independent-fixture"}, {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "independent-skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 400},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    scope = "USPEC-HAL-10-01005"
    calls = []

    def inspector(packet, **kwargs):
        calls.append(packet["task"])
        menus = json.loads(next(s["text"] for s in packet["sources"] if s["path"] == "exact-excerpt-menu-by-criterion"))
        match = next(k for k, v in menus["IQ-12"].items() if v == {"reference": "E01", "quotation": scope})
        return {"errors": [], "doc": {"IQ-12": {"status": "PASS", "reference": "E01", "quotation": match,
            "evaluation": "The artifact preserves its attributable identity.", "action": "", "target": "",
            "classification": "NONE", "work_product": "NONE"}}}

    monkeypatch.setattr(tasks.structured, "call", inspector)
    check = [("IQ-12", "Identifiable and attributable")]
    sources = [tasks.source(scope, {"authority": "RM0486", "requirements": ["SWR-007"]})]
    answer = review.inspect_specification(runner, scope, check, sources, guided=True)["IQ-12"]
    assert calls == [f"inspect-{scope}-1"] and answer["status"] == "PASS" and answer["quotation"] == scope
    assert inspector_records(root, {"roles": runner.roles})[answer["receipt"]]["answer"]["IQ-12"]["quotation"] == scope


def test_typed_source_digests_are_verified_and_reinspect_only_the_affected_trace_check(monkeypatch):
    from forge_factory.common import sha256_bytes

    text = "void SPI_Start(void) {}"
    excerpt = sha256_bytes(text.encode())
    whole_file = sha256_bytes(('#include "spi.h"\n' + text).encode())
    path, locator, op = "software/hal/spi.c", "SPI_Start:L6-L6", "SPI_Start"
    code = {"path": path, "locator": locator, "text": text, "sha256": whole_file}
    operation = {"path": path, "locator": locator, "source_sha256": whole_file}
    item = {"authority": f"{path}#{locator} (source excerpt SHA-256 {excerpt})"}
    bundle = {"catalog": {op: code}}
    proof = review.specification_digest_evidence(bundle, op, operation, item)
    declared = json.loads(proof["text"])
    assert declared["unit_design.source_sha256"] == {"scope": "complete delivered file", "sha256": whole_file}
    assert declared["operation_excerpt"] == {"scope": "exact operation excerpt", "sha256": excerpt}
    assert review.specification_digest_evidence(bundle, op, operation, {
        "authority": item["authority"].replace(excerpt, whole_file),
    }) is None
    assert review.specification_digest_evidence(bundle, op, {**operation, "source_sha256": excerpt}, item) is None

    sources = [tasks.source("unit-design", operation)]
    checks = [("IQ-05", "One independent obligation"), ("IQ-12", "Verified traceability")]
    previous = {"IQ-05": {"status": "PASS", "receipt": "accepted-atomicity"},
                "IQ-12": {"status": "FINDING", "evaluation": "Unexplained SHA-256 mismatch"}}
    calls = []

    def inspect(_runner, _scope, assigned, evidence, **kwargs):
        calls.append((assigned, evidence, kwargs))
        if kwargs.get("receipt_only"):
            return dict(previous)
        return {"IQ-12": {"status": "PASS", "receipt": "independent-new-trace"}}

    monkeypatch.setattr(review, "inspect", inspect)
    result = review.inspect_specification(None, "USPEC-HAL-10-01001", checks, sources, guided=True, digests=proof)
    assert result["IQ-05"] == previous["IQ-05"] and result["IQ-12"]["receipt"] == "independent-new-trace"
    assert [row[0] for row in calls[1][0]] == ["IQ-12"] and calls[1][1][-1] == proof


@pytest.mark.parametrize("peripheral", ["Timer", "Serial"])
def test_swe3_partitions_an_unreadable_inspection_and_resumes_verified_subsets(tmp_path, monkeypatch, peripheral):
    runner = object.__new__(tasks.TaskRunner)
    runner.run, runner.intake = tmp_path, {"criteria": "frozen-checklist"}
    scope = f"SWU-{peripheral}-set"
    checks = [(f"SQ-0{i}", f"Check item {i}.") for i in range(1, 5)]
    inputs = [tasks.source("evidence", "This supplied source supports the verified checks.")]
    evidence = {"status": "PASS", "reference": "E01", "quotation": "This supplied source",
                "evaluation": "Verified from the assigned source.", "classification": "NONE",
                "work_product": "NONE", "target": "", "action": ""}
    calls = []
    saved = {}
    interrupts = iter([True, False])

    def perform(role, task, prompt, sources, schema, verify, **kwargs):
        assigned = tuple(schema["properties"])
        if kwargs.get("receipt_only"):
            return saved.get(assigned)
        calls.append(assigned)
        if len(assigned) == 4:
            raise ValueError(f"SWE3_TASK_REQUIRES_MAINTENANCE:{task}:NOT_JSON:Expecting ',' delimiter")
        if assigned == ("SQ-03", "SQ-04") and next(interrupts):
            raise tasks.ContinueStage("checkpoint")
        proposed = {key: evidence for key in assigned}
        assert not verify(proposed)
        receipt = {"answer": proposed, "receipt_sha256": tasks.identity(proposed)}
        saved[assigned] = receipt
        return receipt

    monkeypatch.setattr(runner, "perform", perform)
    with pytest.raises(tasks.ContinueStage):
        review.inspect(runner, scope, checks, inputs, first=21, guided=True)
    markers = list((tmp_path / "tasks").glob("*/*.partition.json"))
    assert len(markers) == 1 and tasks.read(markers[0])["cause"] == "NOT_JSON"
    result = review.inspect(runner, scope, checks, inputs, first=21, guided=True)
    assert list(result) == [key for key, _ in checks]
    assert calls.count(("SQ-01", "SQ-02", "SQ-03", "SQ-04")) == 1
    assert calls.count(("SQ-01", "SQ-02")) == 1
    assert len({row["receipt"] for row in result.values()}) == 2
    before = len(calls)
    assert review.inspect(runner, scope, checks, inputs, first=21, guided=True, receipt_only=True) == result
    assert len(calls) == before


def test_swe3_uses_the_original_inspection_error_for_a_failed_validation(tmp_path, monkeypatch):
    runner = object.__new__(tasks.TaskRunner)
    runner.run, runner.intake = tmp_path, {}

    def perform(role, task, *args, **kwargs):
        if not kwargs.get("receipt_only"):
            raise ValueError(f"SWE3_TASK_REQUIRES_MAINTENANCE:{task}:SWE3_REVIEW_RETURN_SOURCE_MISMATCH:IQ-02")

    monkeypatch.setattr(runner, "perform", perform)
    with pytest.raises(ValueError, match="SWE3_REVIEW_RETURN_SOURCE_MISMATCH"):
        review.inspect(runner, "item", [("IQ-01", "Trace"), ("IQ-02", "Correctness")],
                       [tasks.source("source", "frozen source")], guided=True)
    assert not list(tmp_path.rglob("*.partition.json"))


@pytest.mark.parametrize("peripheral", ["TIM", "SPI"])
@pytest.mark.parametrize("case", ["same-contract", "changed-contract", "cites-previous-receipt"])
def test_swe3_retains_independent_item_verdicts_after_equivalent_contract_reseal(tmp_path, monkeypatch, peripheral, case):
    from forge_factory.lrtx import swe3_order as orders, swe3_phase as phase

    root, previous = tmp_path / "current", tmp_path / "previous"
    active = {"order_sha256": tasks.identity("current")}
    earlier = {"order_sha256": tasks.identity("previous")}
    runner = object.__new__(tasks.TaskRunner)
    runner.previous, runner.run = previous, root
    unit = {"id": "SWU-HAL-01"}
    name = f"HAL_{peripheral}_Stop"
    scope = "USPEC-HAL-01-01001"
    payload = {"answer": {"effect": "Stop the peripheral."}, "task": f"design-{name}", "at": "original"}
    original = {**payload, "receipt_sha256": tasks.identity(payload)}
    original_id = original["receipt_sha256"]
    phase.checkpoint(previous, earlier, f"{unit['id']}-{name}", "operation-contract", lambda: original)
    monkeypatch.setattr(tasks, "previous_orders", lambda *args: iter((root, previous)))
    monkeypatch.setattr(orders, "load_order", lambda path: earlier if path == previous else active)
    monkeypatch.setattr(review, "op_material", lambda *_: [])
    monkeypatch.setattr(review, "register_clear_groups", lambda *_: ())
    operation = {"design_receipt": "a" * 64, "detailed_design": original["answer"]}
    if case == "changed-contract":
        operation["detailed_design"] = {"effect": "Stop the peripheral and raise an interrupt."}
    old_verdict = {"status": "PASS", "receipt": "previous-independent-review",
                   "quotation": original_id[:12] if case == "cites-previous-receipt" else "Stop the peripheral."}
    fresh_verdict = {"status": "PASS", "receipt": "current-independent-review"}
    seen = []

    def inspect(_, __, checks, inputs, **kwargs):
        source = json.loads(next(item["text"] for item in inputs if item["path"] == "unit-design"))
        lookup = kwargs.get("receipt_only", False)
        seen.append((source["design_receipt"], lookup))
        if source["design_receipt"] == original_id:
            assert lookup and source["detailed_design"] == original["answer"]
            return {"IQ-01": old_verdict}
        return None if lookup else {"IQ-01": fresh_verdict}

    monkeypatch.setattr(review, "inspect", inspect)
    profile = {"uspec_quality": {"individual": [{"id": "IQ-01"}]}}
    item = {"statement": f"The {name} function shall stop the peripheral.", "oracle": "Observe control state."}
    result = review.inspect_operation_items(runner, unit, name, operation, {scope: item}, {}, profile, guided=True)[scope]
    assert result["IQ-01"] == (old_verdict if case == "same-contract" else fresh_verdict)
    assert any(receipt == original_id for receipt, _ in seen) == (case != "changed-contract")
    assert any(not lookup for _, lookup in seen) == (case != "same-contract")


@pytest.mark.parametrize("peripheral", ["TIM", "SPI"])
def test_digest_annotation_reuses_only_independently_reviewed_unchanged_criteria(tmp_path, monkeypatch, peripheral):
    from forge_factory.common import sha256_bytes

    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detailed-design", None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"inspector": "independent-fixture"}, {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "independent-skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 400},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda packet: packet["input_hash"])
    monkeypatch.setattr(review, "op_material", lambda *_: [])
    op = f"HAL_{peripheral}_Start"
    path, locator, scope = f"software/{peripheral.lower()}.c", f"{op}:L2-L2", "USPEC-HAL-10-01001"
    body = f"void {op}(void) {{}}"
    whole_file = sha256_bytes(("/* Delivered source */\n" + body).encode())
    operation = {"path": path, "locator": locator, "source_sha256": whole_file}
    bundle = {"catalog": {op: {"path": path, "locator": locator, "sha256": whole_file, "text": body}}}
    profile = {"uspec_quality": {"individual": [{"id": "IQ-05"}, {"id": "IQ-12"}]}}
    item = {"statement": "The function shall start the operation.", "requirements": ["SWR-009"],
            "authority": f"{path}#{locator} (source excerpt SHA-256 {sha256_bytes(body.encode())})"}
    calls = []

    def inspector(packet, **kwargs):
        criteria = list(packet["output_schema"]["properties"])
        calls.append(criteria)
        menus = json.loads(next(s["text"] for s in packet["sources"] if s["path"] == "exact-excerpt-menu-by-criterion"))
        return {"errors": [], "doc": {check: {
            "status": "PASS", "reference": next(iter(menus[check].values()))["reference"], "quotation": next(iter(menus[check])),
            "evaluation": "Verified against the supplied source.", "action": "", "target": "",
            "classification": "NONE", "work_product": "NONE",
        } for check in criteria}}

    monkeypatch.setattr(tasks.structured, "call", inspector)

    def review_item(candidate):
        return review.inspect_operation_items(runner, {}, op, operation, {scope: candidate}, bundle, profile, guided=True)[scope]

    initial = review_item(item)
    corrected = {**item, "authority": item["authority"] + f". The complete delivered file SHA-256 is {whole_file}."}
    refreshed = review_item(corrected)
    assert calls == [["IQ-05", "IQ-12"], ["IQ-12"]]
    assert refreshed["IQ-05"] == initial["IQ-05"] and refreshed["IQ-12"]["receipt"] != initial["IQ-12"]["receipt"]
    assert review_item(corrected) == refreshed and len(calls) == 2
    for changed in ({**corrected, "statement": "The function shall return without starting."},
                    {**corrected, "requirements": ["SWR-010"]},
                    {**corrected, "authority": corrected["authority"].replace(whole_file, "0" * 64)}):
        changed_verdict = review_item(changed)
        assert calls[-1] == ["IQ-05", "IQ-12"] and changed_verdict["IQ-05"]["receipt"] != initial["IQ-05"]["receipt"]
    assert len(calls) == 5


def test_unannotated_vendor_output_review_keeps_the_tool_limit_and_scoped_oracle():
    path = "software/hal/spi.c"
    output = {"name": "status", "direction": "out", "domain": "SPI_Status", "constraints": "valid output pointer"}
    report = {"status": "UNSUPPORTED", "issues": ["DEFENSIVE_C_NO_EXPLICIT_OUTPUT_CONTRACT"],
              "metrics": {"source_sha256": "sealed-source-digest"}, "artifact_refs": ["lint-evidence"]}
    op = {"path": path, "source_sha256": "sealed-source-digest", "locator": "SPI_Start:L6-L8",
          "detailed_design": {"parameters": [output, {"name": "mode", "direction": "in"}]}}
    data = {"operations": {"SPI_Start": op, "SPI_Stop": {**op, "source_sha256": "other-digest"}},
            "items": {"SPI_Start": {"USPEC-HAL-08-01001": {"oracle": "Observe the expected SPI status."}}}}
    tools = {"source_files": {path: "sealed-source-digest"}, "defensive_c": {path: report}}
    evidence = json.loads(review.defensive_output_review_evidence(data, tools)["text"])
    assert evidence["lint"] == {path: report}
    assert set(evidence["operations"]) == {"SPI_Start"}
    assert evidence["operations"]["SPI_Start"]["output_parameter_contracts"] == [output]
    assert evidence["operations"]["SPI_Start"]["draft_SWE4_verification_objectives"] == {
        "USPEC-HAL-08-01001": "Observe the expected SPI status.",
    }
    assert "await execution" in evidence["inspection_obligation"]
    assert review.defensive_output_review_evidence(data, {**tools, "source_files": {path: "changed"}}) is None


def test_ll_unit_reinspection_receives_actual_resource_scope_and_only_current_unit_decisions(tmp_path, monkeypatch):
    from forge_factory.lrtx.swe3_verification import unit_resource_measurement

    class ObservedUnitScope(Exception):
        pass

    uid, op = "SWU-LL-13", "LL_TIM_EnableCounter"
    check = "S3-VE-02"
    path = "software/ll/stm32n6xx_ll_tim.h"
    bundle = {
        "catalog": {op: {"path": path, "locator": "L1747-L1750", "text": "static inline void LL_TIM_EnableCounter(void) {}"}},
        "manifest": {"target": "TIM"}, "handoff": {"design": {"upstream_assumptions": []}},
    }
    data = {"operations": {op: {}}, "items": {op: {}}, "views": {}}
    iso = {k: [] for k in ("design_properties", "notations", "implementation", "implementation_properties", "coding_guidelines")}
    profile = {"asil_b_design_practices": iso, "per_unit": [check]}
    monkeypatch.setattr(review, "unit_evidence", lambda *_: data)
    monkeypatch.setattr(review, "check_lists", lambda _: {check: "Inspect the compile and static evidence."})
    art = tmp_path / "workproducts/SWE.3"
    decisions = [
        {"finding": f"units/{uid}/{check}", "after": "TIMx follows a delivered vendor convention. Author requests independent evaluation.", "receipt": "candidate-receipt"},
        {"finding": f"units/{uid}/{check}", "after": "Superseded earlier justification.", "receipt": "stale"},
        {"finding": f"units/SWU-HAL-10/{check}", "after": "Other unit decision.", "receipt": "elsewhere"},
    ]
    tasks.save(art / "decision_edits.json", decisions)
    (art / "detailed_design.md").write_text(decisions[0]["after"] + "\n" + decisions[2]["after"])
    metrics = {"build": "ARM object build", "tool": "GCC", "limits": "Inline code is measured with its callers.",
               "units": [{"file": "software/hal/tim.c", "text": 100, "stack_usage": []}]}
    tools = {"by_unit": {uid: {"resource_measurement": unit_resource_measurement(metrics, {path}, {op: path})}}}

    def inspect(_, scope, checks, inputs, **kwargs):
        payload = {row["path"]: row["text"] for row in inputs}
        if scope.endswith("-methods"):
            assert "unit-resource-measurement" not in payload and "candidate-receipt" not in str(payload)
            return {}
        assert scope == uid
        measurement = json.loads(payload["unit-resource-measurement"])
        assert measurement["header_defined_operations"] == {op: path}
        assert measurement["translation_units"] == [] and "no standalone object" in measurement["header_measurement_scope"]
        assert measurement["caller_follow_up"]["phase"] == "SWE.5"
        assert measurement["caller_follow_up"]["status"] == "PLANNED"
        assert measurement["caller_follow_up"]["operations"] == [op]
        assert json.loads(payload["author-unit-decisions-for-independent-evaluation"]) == [{
            "finding": decisions[0]["finding"], "authored_decision": decisions[0]["after"], "author_receipt": decisions[0]["receipt"],
        }]
        raise ObservedUnitScope

    monkeypatch.setattr(review, "inspect", inspect)
    order = {"units": [{"id": uid, "operations": [{"operation": op}]}]}
    with pytest.raises(ObservedUnitScope):
        review.review_all(tmp_path, tmp_path, order, bundle, profile, None, tools, lambda *a, **k: None)


def test_local_item_correction_supplies_the_original_and_rechecked_same_criterion(tmp_path, monkeypatch):
    class ObservedUnitScope(Exception):
        pass

    uid, op, item = "SWU-HAL-10", "HAL_TIM_Base_DeInit", "USPEC-HAL-10-01002"
    original = {"group": "items", "scope_id": item, "check": "IQ-02", "status": "FINDING",
                "receipt": "previous-independent-receipt", "evaluation": "NULL handling is unsupported.",
                "finding_id": f"items/{item}/IQ-02"}
    corrected = {"status": "PASS", "receipt": "rechecked-independent-receipt", "evaluation": "Matches the invalid Instance behavior."}
    tools = {"baseline": "frozen-candidate", "by_unit": {uid: {}}}
    rework = {"finding": original, "baseline": "frozen-parent", "plan": {"action": "USPEC", "target": item}}
    data = {"operations": {op: {}}, "items": {op: {item: {}}}, "views": {}}
    bundle = {"catalog": {op: {"path": "tim.c", "locator": "L328-L369", "text": "read the actual Instance"}},
              "manifest": {"target": "TIM"}, "handoff": {"design": {"upstream_assumptions": []}}}
    checks = {"S3-VE-03": "Check the local correction and regression evidence.", "S3-VE-04": "Check defensive C."}
    iso = {key: [] for key in ("design_properties", "notations", "implementation", "implementation_properties", "coding_guidelines")}
    profile = {"asil_b_design_practices": iso, "per_unit": list(checks), "uspec_quality": {"individual": [{"id": "IQ-02"}]}}
    monkeypatch.setattr(review, "unit_evidence", lambda *_: data)
    monkeypatch.setattr(review, "check_lists", lambda _: checks)
    monkeypatch.setattr(review, "op_material", lambda *_: [])

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assigned = list(schema["properties"])[0]
            source = next((row for row in evidence if "assigned-local-correction" in row["text"]), None)
            if assigned == "S3-VE-03":
                assert source is not None
                proof = json.loads(source["text"].split("\n", 1)[1])
                assert proof["assigned_finding"] == original["finding_id"]
                assert proof["original_result"]["receipt"] == original["receipt"]
                assert proof["candidate_result_for_same_check"] == corrected
                assert proof["comparison_status"] == "FACTORY_COMPARISON_RUNS_AFTER_THIS_INDEPENDENT_REVIEW"
            else:
                assert assigned == "S3-VE-04" and source is None
                raise ObservedUnitScope
            return {"receipt_sha256": "fixture-paired", "answer": {assigned: {"status": "PASS"}}}

    real_inspect = review.inspect

    def inspect(runner, scope, assigned, inputs, **kwargs):
        if scope == item:
            return {"IQ-02": corrected}
        if scope.endswith("-methods"):
            return {}
        assert scope == uid
        assert "currently assigned correction" in assigned[0][1]
        return real_inspect(runner, scope, assigned, inputs, batch=1, **kwargs)

    monkeypatch.setattr(review, "inspect", inspect)
    order = {"units": [{"id": uid, "operations": [{"operation": op}]}]}
    with pytest.raises(ObservedUnitScope):
        review.review_all(tmp_path, tmp_path, order, bundle, profile, Inspector(), tools, lambda *a, **k: None, rework=rework)


def test_unit_review_evidence_identifies_existing_item_findings(tmp_path, monkeypatch):
    class ObservedUnitReview(Exception):
        pass

    uid, op, sid = "SWU-LL-13", "LL_TIM_EnableCounter", "USPEC-LL-13-02001"
    order = {"units": [{"id": uid, "operations": [{"operation": op}]}]}
    iso = {key: [] for key in ("design_properties", "notations", "implementation", "implementation_properties", "coding_guidelines")}
    profile = {"asil_b_design_practices": iso, "per_unit": ["S3-RV-01"], "uspec_quality": {"individual": []}}
    bundle = {"catalog": {op: {"path": "tim.h", "locator": "L1-L5", "text": "SET_BIT(TIMx->CR1, TIM_CR1_CEN);"}},
              "manifest": {"target": "TIM"}, "handoff": {"design": {"upstream_assumptions": []}}}
    body = {"operations": {op: {}}, "items": {op: {sid: {}}}, "views": {}}
    monkeypatch.setattr(review, "unit_evidence", lambda *_: body)
    monkeypatch.setattr(review, "check_lists", lambda _: {"S3-RV-01": "Verify review completeness."})
    monkeypatch.setattr(review, "op_material", lambda *_: [])
    checked = {"IQ-02": {"status": "FINDING", "classification": "TECHNICAL", "action": "Use the exact bit name.",
                         "receipt": "checked-IQ-02"}, "IQ-03": {"status": "PASS", "receipt": "checked-IQ-03"}}

    def inspect(_, scope, checks, inputs, **kwargs):
        if scope == sid:
            return checked
        if scope.endswith("-methods"):
            return {}
        assert scope == uid
        detail = kwargs["criterion_sources"]["S3-RV-01"]
        assert len(detail) == 1 and detail[0]["path"] == "unit-IQ-findings"
        assert json.loads(detail[0]["text"]) == [{"unit_specification": sid, "check": "IQ-02", "status": "FINDING",
                                                 "classification": "TECHNICAL", "action": "Use the exact bit name.",
                                                 "evidence": "checked-IQ-02"}]
        raise ObservedUnitReview

    monkeypatch.setattr(review, "inspect", inspect)
    with pytest.raises(ObservedUnitReview):
        review.review_all(tmp_path, tmp_path, order, bundle, profile, None, {"by_unit": {uid: {}}}, lambda *a, **k: None)


@pytest.mark.parametrize("original", [True, False])
def test_initial_unit_review_distinguishes_unmodified_delivery_from_a_corrected_copy(tmp_path, monkeypatch, original):
    class ObservedVerification(Exception):
        pass

    uid, op, check = "SWU-LL-13", "LL_TIM_EnableCounter", "S3-VE-03"
    path = "software/ll/tim.h"
    unit = {"id": uid, "operations": [{"operation": op}]}
    method_sections = ("design_properties", "notations", "implementation", "implementation_properties", "coding_guidelines")
    profile = {"asil_b_design_practices": {k: [] for k in method_sections}, "per_unit": [check]}
    bundle = {"catalog": {op: {"path": path, "locator": "L1-L5", "text": "SET_BIT(TIMx->CR1, TIM_CR1_CEN);",
                               "sha256": "original-delivery"}},
              "manifest": {"target": "TIM"}, "handoff": {"design": {"upstream_assumptions": []}}}
    tools = {"by_unit": {uid: {"source_files": {path: "original-delivery" if original else "corrected-delivery"}}}}
    monkeypatch.setattr(review, "unit_evidence", lambda *_: {"operations": {op: {}}, "items": {op: {}}, "views": {}})
    monkeypatch.setattr(review, "check_lists", lambda _: {check: "Verify applicable local corrections."})

    def inspect(_, scope, checks, inputs, **kwargs):
        if scope.endswith("-methods"):
            return {}
        assert scope == uid
        evidence = kwargs["criterion_sources"] or {}
        if original:
            assert "initial independent review" in checks[0][1]
            assert evidence[check][0]["path"] == "initial-unit-correction-scope"
            assert json.loads(evidence[check][0]["text"])["formal_correction"] == "NOT_SUBMITTED"
        else:
            assert check not in evidence
        raise ObservedVerification

    monkeypatch.setattr(review, "inspect", inspect)
    with pytest.raises(ObservedVerification):
        review.review_all(tmp_path, tmp_path, {"units": [unit]}, bundle, profile, None, tools, lambda *a, **k: None)


def test_scoped_reinspection_cannot_require_the_later_gate_decision():
    from forge_factory.lrtx import swe3_tasks as tasks

    check = "S3-VE-03"
    proof = "paired baseline and candidate evidence"
    source = tasks.source("assigned-local-correction-and-regression-evidence", proof)
    genuine = {"status": "FINDING", "classification": "MISSING_EVIDENCE", "work_product": "USPEC",
               "target": "USPEC-HAL-10-01009", "reference": "E01", "quotation": proof,
               "evaluation": "An applicable tool result is missing.", "action": "Provide the scoped tool result."}
    circular = {**genuine, "action": "Complete the phase-gate regression comparison and record the final disposition."}

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            errors = verify({check: circular})
            assert len(errors) == 1 and errors[0].startswith("SWE3_CORRECTION_REVIEW_CIRCULAR_DEPENDENCY:")
            assert not verify({check: genuine})
            return {"answer": {check: genuine}, "receipt_sha256": "sealed-independent-verdict"}

    result = review.inspect(Inspector(), "SWU-HAL-10", [(check, "Verify this correction.")], [],
                            criterion_sources={check: [source]})
    assert result[check]["status"] == "FINDING"


@pytest.mark.parametrize("wrong_reference", [False, True])
def test_method_batch_resolves_exact_excerpt_ids_without_losing_independent_judgments(tmp_path, monkeypatch, wrong_reference):
    root = tmp_path / "detailed-design"
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, root, None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"inspector": "independent-fixture"}, {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "independent-skill"})
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        **kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 400},
    })
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda p: p["input_hash"])
    calls = []

    def inspector(p, **kwargs):
        calls.append(p["task"])
        if p["task"].startswith("cite-"):
            assert list(p["output_schema"]["properties"]) == ["ISO6-T06-1D"]
            return {"errors": [], "doc": {"ISO6-T06-1D": {
                "decision": "FINDING/TECHNICAL/CODE", "evidence": "E01", "verbatim": "the Timer register",
                "evaluation": "Names are ambiguous.", "action": "Disambiguate the variable.", "target": "HAL_TIM_Init",
            }}}
        menu = json.loads(next(s["text"] for s in p["sources"] if s["path"] == "exact-excerpt-menu-by-criterion"))
        match = {key: next(k for k, v in refs.items() if v["reference"] == "E01") for key, refs in menu.items()}
        passed = {"status": "PASS", "reference": "E01", "quotation": match["ISO6-T06-1A"],
                  "evaluation": "There is one deliberate return.", "action": "", "target": "",
                  "work_product": "NONE", "classification": "NONE"}
        finding = {**passed, "status": "FINDING", "quotation": match["ISO6-T06-1D"],
                   "reference": "E02" if wrong_reference else "E01", "target": "HAL_TIM_Init",
                   "work_product": "CODE", "classification": "TECHNICAL", "evaluation": "Names are ambiguous.",
                   "action": "Disambiguate the variable."}
        return {"errors": [], "doc": {"ISO6-T06-1A": passed, "ISO6-T06-1D": finding}}

    monkeypatch.setattr(tasks.structured, "call", inspector)
    evidence = [
        tasks.source("code", "Read the Timer register and then return."),
        tasks.source("build", "The compiler analysed the declared arguments."),
    ]
    checks = [("ISO6-T06-1A", "check the return"), ("ISO6-T06-1D", "check the variable names")]
    decisions = review.inspect(runner, "SWU-HAL-10-methods", checks, evidence, guided=True)
    assert len(calls) == (2 if wrong_reference else 1)
    assert decisions["ISO6-T06-1A"]["status"] == "PASS"
    assert decisions["ISO6-T06-1D"]["status"] == "FINDING"
    assert all(row["quotation"] in evidence[0]["text"] for row in decisions.values())
    records = inspector_records(root, {"roles": runner.roles})
    for key, row in decisions.items():
        assert records[row["receipt"]]["answer"][key]["quotation"] == row["quotation"]
        assert records[row["receipt"]]["independent_source"]
