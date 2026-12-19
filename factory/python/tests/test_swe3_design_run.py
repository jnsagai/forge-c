"""Conservation of reviewed unit ownership and dependency-bound SWE.3 checkpoints."""

import json

import pytest
from forge_factory.lrtx import swe3_sources as sources


@pytest.mark.parametrize("private,through", [(False, "intake"), (True, "intake"), (True, "handoff")])
def test_native_intake_publishes_the_exact_receipt_commitment_only_for_private_intake(
        tmp_path, monkeypatch, capsys, private, through):
    from contextlib import nullcontext

    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_phase, swe3_runtime
    from forge_factory.lrtx import swe3_order

    order = {"through": through, "criteria_sha256": "criteria", "architecture": "architecture", "source": "source", "scope_count": 1,
             "input_receipt": "approved-architecture", "order_sha256": "sealed-order", "pilot_operations": [],
             "units": [{"id": "SWU-LL-01", "operations": [{"operation": "driver_start"}]}]}
    bundle = {"files": {"software/ll/driver.c": "driver-digest"}, "handoff": {"receipt_sha256": order["input_receipt"],
              "design": {"upstream_assumptions": []}, "open_findings": [], "source": {"order": "approved-requirements"}},
              "requirements": {"SWR-001": {}}, "functions": {"driver_start": {}}, "units": order["units"]}
    monkeypatch.setattr(swe3_phase.preflight, "stage_scope", lambda *_: nullcontext())
    monkeypatch.setattr(swe3_order, "load_order", lambda _: order)
    monkeypatch.setattr(swe3_order, "selected_units", lambda units, _: units)
    monkeypatch.setattr(swe3_phase, "review_profile", lambda: {"sha256": "criteria"})
    monkeypatch.setattr(swe3_phase, "open_sources", lambda *_: bundle)
    monkeypatch.setattr(swe3_phase, "publish", lambda *_: None)
    monkeypatch.setattr(swe3_runtime, "check_runtime", lambda: {"skills": {}, "checks": {}})

    graph, _ = swe3_order.graph(tmp_path, "offline", through, private_preflight=private)
    intake_node = next(line for line in graph.splitlines() if line.startswith("  intake ["))
    marks_receipt = private and through == "intake"
    assert ('output_schema="routing"' in intake_node) == marks_receipt
    args = [str(tmp_path), "intake"]
    if private:
        args.append("--private-preflight")
    assert swe3_phase.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    receipt = tmp_path / "stages/intake.json"
    assert json.loads(receipt.read_bytes())["order"] == order["order_sha256"]
    if marks_receipt:
        assert result == {"context_updates": {"forge_swe3_intake_receipt_sha256": sha256_file(receipt)}}
    else:
        assert result == {"phase": "SWE.3", "stage": "intake", "state": "STAGE_COMPLETE"}


def test_architectural_groups_conserve_operation_identity_and_synthetic_trace_is_rejected():
    rows = [
        {"component": "HAL_TIM", "element": "SC_TIM_10", "operation": op} for op in ["HAL_TIM_Base_DeInit", "HAL_TIM_Base_Init"]
    ]
    rows.append({"component": "LL_TIM", "element": "SC_TIM_14", "operation": "LL_TIM_EnableDMA"})
    inventory = sources.group_inventory({"scenarios": rows})
    assert [(u["id"], u["component"], [o["operation"] for o in u["operations"]]) for u in inventory] == [
        ("SWU-HAL-10", "HAL_TIM", ["HAL_TIM_Base_DeInit", "HAL_TIM_Base_Init"]),
        ("SWU-LL-14", "LL_TIM", ["LL_TIM_EnableDMA"]),
    ]
    assert sources.group_inventory({"scenarios": list(reversed(rows))}) == inventory
    with pytest.raises(ValueError):
        sources.group_inventory({"scenarios": rows + [rows[-1]]})


def test_exact_signature_is_extracted_from_definition_and_not_a_comment():
    code = "/* Call Foo_Init() first. */\n__weak HAL_StatusTypeDef Foo_Init(\n Device *dev, uint32_t mask)\n{\n}"
    assert sources.signature("Foo_Init", code, 2) == {
        "name": "Foo_Init",
        "returns": "HAL_StatusTypeDef",
        "params": [{"type": "Device *", "name": "dev"}, {"type": "uint32_t", "name": "mask"}],
    }
    with pytest.raises(ValueError, match="DEFINITION"):
        sources.signature("Bar_Init", code, 2)


@pytest.mark.parametrize("style,compiler", [("cmsis", "arm-none-eabi-gcc"), ("forge", "clang")])
def test_delivery_reports_the_used_compiler_and_executed_syntax_check(monkeypatch, style, compiler):
    from pathlib import Path
    from subprocess import CompletedProcess
    from forge_factory.brownfield import delivery
    from forge_factory.common import sha256_bytes

    tool = f"/compiler/bin/{compiler}"
    version = f"{compiler} exact fixture version"
    invocations = []
    monkeypatch.setattr(delivery.shutil, "which", lambda name: tool if name == compiler else None)

    def run(argv, **kwargs):
        invocations.append(argv)
        if argv[1:] == ["--version"]:
            return CompletedProcess(argv, 0, version + "\nOther banner line\n", "")
        return CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(delivery.subprocess, "run", run)
    result = delivery.build_check({"software/ll/driver.h": b"static inline int call(void) { return 0; }"}, style, [])
    assert result["status"] == "PASS" and result["compiler_version"] == version
    assert result["command"][0] == compiler and "-fsyntax-only" in result["command"]
    assert all(call[0] == tool for call in invocations) and Path(invocations[1][-1]).name == "_check_driver.c"
    assert result["log"] == f"$ {compiler} --version\n{version}\n$ {compiler} ... _check_driver.c\n"
    assert result["log_sha256"] == sha256_bytes(result["log"].encode())


def test_authority_digest_preserves_the_difference_between_an_excerpt_and_its_file():
    from forge_factory.common import sha256_bytes
    from forge_factory.lrtx import swe3_design as design

    text = "void Init(void) { }"
    excerpt = sha256_bytes(text.encode())
    whole_file = sha256_bytes(("#include <spi.h>\n" + text).encode())
    source = {"path": "software/hal/spi.c", "locator": "Init:L12-L12", "text": text, "sha256": whole_file}
    label = source["path"] + "#" + source["locator"]
    assert design.bind_authority_digests(f"{label} (sha256 {excerpt[:12]})", source) == (
        f"{label} (source excerpt SHA-256 {excerpt})"
    )
    assert design.bind_authority_digests(f"{label} (sha256 {whole_file[:12]})", source) == (
        f"{label} (delivered file SHA-256 {whole_file})"
    )
    assert design.bind_authority_digests(label, source) == label
    with pytest.raises(ValueError, match="SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED"):
        design.bind_authority_digests(f"{label} (sha256 123456789abc)", source)


def test_swe3_authority_recognizes_the_bound_parent_excerpt_of_a_cited_range():
    from forge_factory.common import sha256_bytes
    from forge_factory.lrtx import swe3_design as design

    lines = ["void Driver_Stop(void) {", "    disable();", "    reset();", "}"]
    exact = "\n".join(lines)
    parent = sha256_bytes(exact.encode())
    cited = sha256_bytes("\n".join(lines[1:3]).encode())
    code = {"path": "software/driver.c", "locator": "Driver_Stop:L10-L13", "text": exact,
            "sha256": sha256_bytes(("/* available source */\n" + exact).encode())}
    ref = "driver.c#Driver_Stop:L11-L12"
    assert design.bind_authority_digests(f"{ref} (sha256 {parent[:12]})", code) == f"{ref} (source excerpt SHA-256 {cited})"
    assert design.bind_authority_digests(f"{ref} (sha256 {cited[:12]})", code) == f"{ref} (source excerpt SHA-256 {cited})"
    for locator in ("driver.c#Driver_Stop:L11-L14", "other.c#Driver_Stop:L11-L12", "driver.c#Driver_Start:L11-L12"):
        with pytest.raises(ValueError, match="SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED"):
            design.bind_authority_digests(f"{locator} (sha256 {parent[:12]})", code)
    incomplete = {**code, "locator": "Driver_Stop:L10-L14"}
    with pytest.raises(ValueError, match="SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED"):
        design.bind_authority_digests(f"{ref} (sha256 {parent[:12]})", incomplete)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "FUTURE_DRIVER"])
def test_swe3_binds_damaged_support_citations_without_rewriting_valid_neighbors(family):
    from forge_factory.lrtx import swe3_design as design

    op, macro = f"{family}_Disable", f"__HAL_{family}_DISABLE"
    shorthand = "driver_hal.h"
    exact_path = f"software/hal/driver_hal_{family.lower()}.h"
    actual = f"{exact_path}#{macro}:L60-L66"
    current = {"path": "software/hal/driver.c", "locator": f"{op}:L10-L14", "text": f"{macro}(handle);",
               "support": [{"path": exact_path, "locator": f"{macro}:L60-L66", "text": f"#define {macro}(x) (x)"}]}
    main = f"{current['path']}#{current['locator']}"
    wrong = f"{shorthand}#{macro}:L60-L66"
    misspelling = f"{shorthand}#{macro.replace('__HAL', '__AL')}:L60-L66"
    row = {"authority": f"Reviewed scenario SC-01; {wrong}; {main}",
           "oracle": f"Observe the disabled state. Locator: {misspelling}; {main}."}
    assert design.bound_support_citation_pair(row, current) == (actual, {
        "authority": row["authority"].replace(wrong, actual), "oracle": row["oracle"].replace(misspelling, actual),
    })
    unrelated = {**row, "oracle": row["oracle"].replace("L60-L66", "L61-L66")}
    assert design.bound_support_citation_pair(unrelated, current) is None
    conflicting = {**row, "oracle": row["oracle"].replace("__AL_", "__XX_")}
    assert design.bound_support_citation_pair(conflicting, current) is None
    second_header = {**current, "support": [*current["support"],
                     {**current["support"][0], "path": "software/hal/driver_hal_alternate.h"}]}
    assert design.bound_support_citation_pair(row, second_header) is None
    damaged = {**row, "authority": row["authority"].replace(wrong, misspelling),
               "condition": f"the channel remains enabled when {macro.replace('__HAL', '__AL')} executes",
               "response": "preserve the control register"}
    assert design.bound_support_citation_pair(damaged, current) is None
    invoked = {**current, "text": f"void {op}(Handle *handle) {{ {macro}(handle); }}"}
    assert design.bound_support_citation_pair(damaged, invoked) == (actual, {
        "authority": damaged["authority"].replace(misspelling, actual),
        "oracle": damaged["oracle"].replace(misspelling, actual),
        "condition": f"the channel remains enabled when {macro} executes",
    })


@pytest.mark.parametrize("family", ["TIM", "SPI", "FutureDriver"])
def test_short_explicit_source_digest_requires_a_resolvable_reference(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"Driver_{family}_Start"
    source = {"path": "software/driver.c", "locator": f"{operation}:L10-L14"}
    authority = "Reference manual ch.3; delivered source sha256 c4007 (callback path) L10-14"
    issue, = design.specification_authority_issues({}, operation, {"authority": authority}, source)
    assert issue.startswith("SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:c4007:")
    label = f"{source['path']}#{source['locator']}"
    assert not design.specification_authority_issues({}, operation, {"authority": label}, source)
    assert not design.specification_authority_issues({}, operation, {
        "authority": f"{label}; reference manual review packet sha256 ab123",
    }, source)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "ANALOG"])
def test_swe3_quoted_authority_must_resolve_and_repair_requires_the_exact_excerpt(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"{family}_Read"
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14", "text": f"void {operation}(void) {{}}",
            "sha256": "a" * 64}
    digest = design.sha256_bytes(code["text"].encode())[:12]
    corrupted = f"software/drivver.c#'Unreadable {family} function':L10-L14 (SHA-256 {digest}); scenario SC-1."
    failures = design.authority_issues({"authority": corrupted}, code)
    assert len(failures) == 1 and failures[0].startswith("SWE3_USPEC_AUTHORITY_UNRESOLVED:software/drivver.c#")
    locator = f"software/driver.c#{operation}:L10-L14"
    assert design.bound_digest_authority_locator(corrupted, code, failures) == (
        locator, f"{locator} (SHA-256 {digest}); scenario SC-1.",
    )
    valid_quoted = f"software/driver.c#'{operation}':L10-L14"
    assert not design.authority_issues({"authority": valid_quoted}, code)
    for rejected in (corrupted.replace(digest, "b" * 12), corrupted.replace("L10-L14", "L11-L14"),
                     corrupted.replace("drivver.c", "other.c")):
        problems = design.authority_issues({"authority": rejected}, code)
        assert problems and design.bound_digest_authority_locator(rejected, code, problems) is None
    duplicate = {**code, "support": [{**code, "path": "software/alternate.c"}]}
    assert design.bound_digest_authority_locator(corrupted, duplicate, failures) is None


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "ANALOG"])
def test_swe3_review_points_to_ambiguous_negation_without_replacing_the_inspector_verdict(family):
    from forge_factory.lrtx import swe3_review as review

    operation = f"{family}_Read"
    spec = "USPEC-HAL-01-01001"
    prefix = f"When the device is enabled, the {operation} function shall "
    ambiguous = {"statement": prefix + "invoke no input handling, no retry, fault or crash, and return void.",
                 "oracle": "The observer expects neither a fault nor a crash."}
    item, evidence = review.specification_item_sources({}, operation, [], spec, ambiguous)
    assert item["path"] == spec
    assert evidence["path"] == review.NEGATION_SCOPE_EVIDENCE
    payload = json.loads(evidence["text"])
    assert payload["criterion"] == "IQ-11" and payload["uspec"] == spec
    assert payload["response_span"] in ambiguous["statement"] and "status" not in payload
    clear = {**ambiguous, "statement": prefix + "not cause a fault or crash."}
    assert [row["path"] for row in review.specification_item_sources({}, operation, [], spec, clear)] == [spec]


@pytest.mark.parametrize("family, placeholder", [("COUNTER", "x"), ("SERIAL", "X.X."), ("FUTURE_DRIVER", "A")])
def test_swe3_uspec_placeholder_authority_cannot_pass_authoring_or_inspection(family, placeholder):
    from forge_factory.lrtx import swe3_design as design, swe3_review as review

    operation = f"{family}_Read"
    spec = "USPEC-HAL-01-01001"
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14", "text": f"void {operation}(void) {{}}"}
    bundle = {"catalog": {operation: code}}
    item = {"authority": placeholder, "statement": f"The {operation} function shall leave the state unchanged.",
            "requirements": ["SWR-010"], "oracle": "Compare the state before and after the operation."}
    issue, = design.specification_authority_issues(bundle, operation, item, code)
    assert issue.startswith("SWE3_USPEC_AUTHORITY_UNRESOLVED:")
    evidence = review.specification_item_sources(bundle, operation, [], spec, item)
    assert [row["path"] for row in evidence] == [spec, review.AUTHORITY_PLACEHOLDER_EVIDENCE]

    class Inspector:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            passage = {"reference": "E02", "quotation": "The authority is a placeholder or empty.",
                       "evaluation": "Review the source citation independently from the parent link."}
            passed = {**passage, "status": "PASS", "classification": "NONE", "work_product": "NONE",
                      "target": "", "action": ""}
            if kwargs.get("receipt_only"):
                if task == f"inspect-{spec}-93":
                    return None
                original = {**passed, "reference": "E01", "quotation": item["statement"]}
                rows = {key: original for key in schema["properties"]}
                assert not verify(rows)
                return {"answer": rows, "receipt_sha256": "original-review"}
            assert task in {f"inspect-{spec}-1", f"inspect-{spec}-93"}
            assert set(schema["properties"]) == {"IQ-12"}
            error, = verify({"IQ-12": passed})
            assert error.startswith("SWE3_REVIEW_AUTHORITY_PLACEHOLDER:IQ-12:")
            finding = {**passage, "status": "FINDING", "classification": "MISSING_EVIDENCE",
                       "work_product": "USPEC", "target": spec, "action": "Cite the delivered operation."}
            assert not verify({"IQ-12": finding})
            return {"answer": {"IQ-12": finding}, "receipt_sha256": "placeholder-finding"}

    result = review.inspect(Inspector(), spec, [("IQ-12", "Verify evidence traceability")], evidence)
    assert result["IQ-12"]["status"] == "FINDING"
    retained = review.inspect_specification(Inspector(), spec, [("IQ-01", "Verify identity"),
                                            ("IQ-12", "Verify evidence traceability")], evidence, guided=True)
    assert retained["IQ-01"]["receipt"] == "original-review"
    assert retained["IQ-12"]["receipt"] == "placeholder-finding"
    corrected = {**item, "authority": f"{code['path']}#{code['locator']}"}
    assert not design.specification_authority_issues(bundle, operation, corrected, code)
    assert [row["path"] for row in review.specification_item_sources(bundle, operation, [], spec, corrected)] == [spec]


@pytest.mark.parametrize("family", ["TIM", "SPI", "FutureDriver"])
def test_fingerprinted_locator_recovers_symbol_spelling_from_the_delivered_excerpt(family):
    from forge_factory.common import sha256_bytes
    from forge_factory.lrtx import swe3_design as design

    symbol = f"Driver_{family}_Start"
    text = f"void {symbol}(void) {{}}"
    digest = sha256_bytes(text.encode())
    path = "software/hal/driver.c"
    source = {"path": path, "locator": f"{symbol}:L12-L12", "text": text, "sha256": sha256_bytes(("/* header */" + text).encode())}
    alias = f"{path}#{symbol.casefold().replace('_', '')}:l12-l12"
    assert design.bind_authority_digests(f"{alias} (sha256 {digest[:12]})", source) == (
        f"{path}#{symbol}:L12-L12 (source excerpt SHA-256 {digest})"
    )
    for wrong in (f"{alias} (sha256 123456789abc)", f"{alias.replace('12', '13')} (sha256 {digest[:12]})"):
        with pytest.raises(ValueError, match="SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED"):
            design.bind_authority_digests(wrong, source)


def test_compound_ears_repair_can_preserve_a_supporting_macro_citation():
    from forge_factory.lrtx import swe3_design as design

    row = {"form": "complex", "condition": "where the device is enabled and if the output remains active",
           "authority": "software/hal/driver.h#__WRONG_DISABLE:L7-L11 and the approved reference manual"}
    macro = {"path": "software/hal/driver.h", "locator": "__DRIVER_DISABLE:L7-L11"}
    code = {"path": "software/hal/driver.c", "locator": "Driver_Stop:L20-L30", "support": [macro]}
    corrected = {"condition": "where the device is enabled, if the output remains active",
                 "authority": "software/hal/driver.h#__DRIVER_DISABLE:L7-L11 and the approved reference manual"}
    assert design.compound_condition_fields(row, code) == corrected
    code["support"].append({**macro, "locator": "__OTHER_DISABLE:L7-L11"})
    assert design.compound_condition_fields(row, code) == {"condition": corrected["condition"]}


@pytest.mark.parametrize("peripheral", ["tim", "spi"])
def test_uspec_citation_canonicalizes_only_a_uniquely_anchored_delivered_path(peripheral):
    from forge_factory.common import sha256_bytes
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{peripheral.upper()}_GetState"
    text = f"unsigned {op}(void) {{ return 0; }}"
    digest = sha256_bytes(text.encode())
    path = f"software/hal/driver_{peripheral}.c"
    alias = f"sources/software/hal/driver_{peripheral.upper()}.c"
    source = {"path": path, "locator": f"{op}:L12-L12", "text": text, "sha256": sha256_bytes(("/* header */" + text).encode())}
    fields = {"form": "unconditional", "condition": "", "response": "return the driver state",
              "oracle": "Observe the driver state.", "requirements": ["SWR-003"],
              "authority": f"Delivered code {alias}#{op}:L12-L12 (sha256 {digest[:12]}); SWR-003"}

    item = design.spec_item(op, fields, source)
    assert item["authority"] == f"Delivered code {path}#{op}:L12-L12 (source excerpt SHA-256 {digest}); SWR-003"
    assert not design.authority_issues(item, source)
    assert item["oracle"] == fields["oracle"]

    for locator in (f"{alias}#{op}:L11-L12", f"{alias}#{op}Extra:L12-L12", f"{alias}:L12-L12",
                    f"other/{path}#{op}:L12-L12"):
        assert design.bind_authority_digests(locator, source) == locator
        assert design.authority_issues({"authority": locator}, source)
    other = {**source, "path": f"software/hal/driver_{peripheral.upper()}.c"}
    ambiguous = {**source, "support": [other]}
    locator = f"{alias}#{op}:L12-L12"
    assert design.bind_authority_digests(locator, ambiguous) == locator
    with pytest.raises(ValueError, match="SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED"):
        design.bind_authority_digests(f"{locator} (sha256 123456789abc)", source)


def test_module_identity_comes_from_the_accepted_components_and_upstream_receipt():
    from forge_factory.lrtx import swe3_module

    units = [{"component": "HAL_SPI"}, {"component": "LL_SPI"}]
    module = sources.module_identity(units, "SPI")
    bundle = {"module": module, "manifest": {"peripheral": "onboarded:0011m-spi-hal"}}
    assert module == "spi"
    assert swe3_module.rules(bundle) == {}
    with pytest.raises(ValueError, match="SWE3_UPSTREAM_MODULE_MISMATCH"):
        sources.module_identity(units, "TIM")
    with pytest.raises(ValueError, match="SWE3_UNBOUND_MODULE_COMPONENTS"):
        sources.module_identity([units[0], {"component": "LL_TIM"}], "SPI")


@pytest.mark.parametrize(
    ("form", "condition"),
    [
        ("unconditional", ""),
        ("when", "the call starts"),
        ("while", "the timer is disabled"),
        ("where", "channel 1 is selected"),
        ("if", "the argument is zero"),
        ("complex", "Where channel 1 is selected, while the timer is disabled, if the argument is zero"),
    ],
)
def test_operation_earns_ears_and_parent_checks_for_the_actual_authored_obligation(form, condition):
    from forge_factory.lrtx import structured
    from forge_factory.lrtx import swe3_design as design

    fields = {
        "form": form,
        "condition": condition,
        "response": "return HAL_ERROR",
        "requirements": ["SWR-003"],
        "oracle": "Observe the return value.",
        "authority": "Test fixture.",
    }
    op = "HAL_TIM_Base_DeInit"
    item = design.spec_item(op, fields)
    assert not design.specification_issues(op, {"SWR-003"}, {"items": [item]})
    assert "HAL_TIM_Base_DeInit function shall return HAL_ERROR." in item["statement"]
    assert item["requirements"] == fields["requirements"] and item["oracle"] == fields["oracle"]
    assert structured.validate({**fields, "requirements": ["SWR-099"]}, design.spec_item_schema({"SWR-003"}))
    assert structured.validate(fields, design.spec_item_schema(set()))
    assert not structured.validate({**fields, "requirements": []}, design.spec_item_schema(set()))
    bad = design.spec_item(op, {**fields, "response": "return HAL_ERROR and shall reset the timer"})
    assert any("NOT_ATOMIC" in e for e in design.specification_issues(op, {"SWR-003"}, {"items": [bad]}))


def test_typed_ears_preserves_the_authored_behavior_and_rejects_other_subjects():
    from forge_factory.lrtx import swe3_design as design

    op = "HAL_TIM_Base_DeInit"
    fields = {
        "form": "when",
        "condition": "when the timer is stopped",
        "response": "the HAL_TIM_Base_DeInit function shall return HAL_OK.",
        "oracle": "Observe the return value.",
        "requirements": ["SWR-003"],
        "authority": "test fixture",
    }
    item = design.spec_item(op, fields)
    assert item["statement"] == "When the timer is stopped, the HAL_TIM_Base_DeInit function shall return HAL_OK."
    assert not design.specification_issues(op, {"SWR-003"}, {"items": [item]})
    for bad in ["the other function shall return HAL_OK", fields["response"].rstrip(".") + " and shall reset the timer"]:
        item = design.spec_item(op, {**fields, "response": bad})
        assert any("NOT_ATOMIC" in v for v in design.specification_issues(op, {"SWR-003"}, {"items": [item]}))


@pytest.mark.parametrize("operation", ["HAL_TIM_Encoder_Start", "HAL_SPI_Transfer"])
def test_typed_ears_response_does_not_change_the_condition_form(operation):
    from forge_factory.lrtx import swe3_design as design

    fields = {
        "form": "when", "condition": "the operation is requested",
        "response": "complete the operation and, when ready, return HAL_OK",
        "authority": "Delivered source.", "oracle": "Observe the expected result.", "requirements": ["SWR-003"],
    }
    item = design.spec_item(operation, fields)
    assert item["statement"] == (
        f"When the operation is requested, the {operation} function shall complete the operation and, when ready, return HAL_OK."
    )
    assert not design.specification_issues(operation, {"SWR-003"}, {"items": [item]})


@pytest.mark.parametrize(
    ("operation", "form", "condition", "expected_prefix"),
    [
        ("HAL_TIM_SlaveConfig", "if", "the helper returns HAL_ERROR.", "If the helper returns HAL_ERROR, then"),
        ("HAL_SPI_Transfer", "when", "the driver is ready (TXE == 1).", "When the driver is ready (TXE == 1),"),
        ("HAL_SPI_Transfer", "complex", "Where full duplex is enabled, if TXE is set., then",
         "Where full duplex is enabled, if TXE is set, then"),
        ("HAL_TIM_SlaveConfig", "while", "ratio equals 1.", "While ratio equals 1.,"),
        ("HAL_SPI_Transfer", "when", "the US code is U.S.", "When the US code is U.S.,"),
        ("HAL_SPI_Transfer", "when", "the revision is 1.2 and TXE is set.", "When the revision is 1.2 and TXE is set,"),
        ("FutureDriver_Stop", "when", "the channel is in {FIRST, SECOND}.", "When the channel is in {FIRST, SECOND},"),
        ("FutureDriver_Stop", "if", "the channel is in {FIRST, SECOND};", "If the channel is in {FIRST, SECOND}, then"),
    ],
)
def test_typed_ears_removes_a_sentence_period_at_the_generated_clause_separator(operation, form, condition, expected_prefix):
    from forge_factory.lrtx import swe3_design as design

    fields = {
        "form": form,
        "condition": condition,
        "response": "return HAL_ERROR",
        "requirements": ["SWR-003"],
        "oracle": "Observe the return value.",
        "authority": "Test fixture.",
    }

    item = design.spec_item(operation, fields)

    assert item == {
        "statement": f"{expected_prefix} the {operation} function shall return HAL_ERROR.",
        **{key: fields[key] for key in ("oracle", "requirements", "authority")},
    }


@pytest.mark.parametrize(("op", "delimiter"), [("HAL_TIM_Base_Init", "},{"), ("HAL_SPI_Init", "}}```json{")])
def test_uspec_transport_artifacts_get_a_field_scoped_author_correction(tmp_path, monkeypatch, op, delimiter):
    from forge_factory.lrtx import swe3_design as design

    parent = "SWR-003"
    clean = {"form": "unconditional", "condition": "", "response": "copy the configuration to the unit",
             "requirements": [parent], "oracle": "Observe the configuration.", "authority": "RM0486 §54.5.1"}
    row1 = {**clean, "response": clean["response"] + delimiter}
    row2 = {**clean, "response": "return HAL_OK", "authority": clean["authority"] + "</br>authority-fragment-"}
    valid_braces = {**clean, "response": "apply the configuration values {1, 2}"}
    assert not design.specification_issues(op, {parent}, {"items": [design.spec_item(op, valid_braces)]})
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": parent}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    attempts = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            attempts.append(task)
            if task == f"propose-uspec-{op}":
                answer = {"items": [row1, row2]}
            elif task == f"correct-uspec-response-{op}-1":
                assert set(schema["properties"]) == {"response"}
                assert verify({"response": row1["response"]})
                assert verify({"response": "return HAL_ERROR"})[0].startswith("SWE3_USPEC_RESPONSE_SCOPE:")
                answer = {"response": clean["response"]}
            else:
                assert task == f"attribute-uspec-{op}-2" and set(schema["properties"]) == {"authority"}
                assert verify({"authority": row2["authority"]})
                answer = {"authority": clean["authority"]}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    rows = design.spec_operation(Author(), {}, {}, op, {"answer": {}})["answer"]["items"]
    assert attempts == [f"propose-uspec-{op}", f"correct-uspec-response-{op}-1", f"attribute-uspec-{op}-2"]
    assert rows == [design.spec_item(op, clean), design.spec_item(op, {**row2, "authority": clean["authority"]})]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
@pytest.mark.parametrize("covered_elsewhere", [True, False])
def test_uspec_trace_alignment_preserves_operation_coverage(tmp_path, monkeypatch, family, covered_elsewhere):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Configure"
    parent = "SWR-029"
    scenario = f"SC_{family}_01"
    draft = {"form": "unconditional", "condition": "", "response": "leave the handle ready",
             "requirements": [parent], "oracle": "Read the handle state at return. Expect READY.",
             "authority": f"{scenario}; the requirements list is empty."}
    direct = {**draft, "response": "configure the selected channel",
              "authority": f"{scenario}; refines directly allocated {parent}."}
    derived = {**draft, "requirements": []}
    aligned = derived if covered_elsewhere else {**draft, "authority": direct["authority"]}
    authored = [draft, direct] if covered_elsewhere else [draft]
    monkeypatch.setattr(design, "operation_sources", lambda *_: {
        "direct": [{"id": parent}], "scenario": {"element": scenario},
    })
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    calls = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            if task == f"propose-uspec-{op}":
                answer = {"items": authored}
            else:
                assert task == f"amend-uspec-{op}-1"
                assert bool(verify({"items": [derived]})) is not covered_elsewhere
                assert verify({"items": [{**aligned, "response": "return HAL_OK"}]})[0].startswith(
                    "SWE3_USPEC_AMENDMENT_SCOPE:")
                assert verify({"items": [{**aligned, "requirements": ["SWR-999"]}]})[0].startswith(
                    "SWE3_USPEC_DIRECT_TRACE:")
                answer = {"items": [aligned]}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    expected = [aligned, direct] if covered_elsewhere else [aligned]
    assert result["answer"]["items"] == [design.spec_item(op, item) for item in expected]
    assert calls == [f"propose-uspec-{op}", f"amend-uspec-{op}-1"]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
@pytest.mark.parametrize(("draft", "expected"), [
    ("suppresses the unused-argument warning", "suppress the unused-argument warning"),
    ("leaves the handle unchanged", "leave the handle unchanged"),
    ("returns void", "return void"),
    ("accepts an operation handle", "accept an operation handle"),
    ("returns_error when the status is invalid", "returns_error when the status is invalid"),
    ("do not acquire the caller's lock", "not acquire the caller's lock"),
    ("record the 'do not start' reason", "record the 'do not start' reason"),
])
def test_uspec_uses_the_base_verb_after_its_generated_modal(family, draft, expected):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_DeInit"
    row = {"form": "unconditional", "condition": "", "response": draft, "requirements": ["SWR-003"],
           "authority": "Delivered operation.", "oracle": "Observe the expected result."}
    item = design.spec_item(operation, row)
    assert item == {"statement": f"The {operation} function shall {expected}.", "requirements": row["requirements"],
                    "authority": row["authority"], "oracle": row["oracle"]}


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_uspec_removes_the_extra_separator_before_the_generated_comma(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start_DMA"
    item = {"form": "where", "condition": "the transfer is configured; Length is between 1 and 65535;",
            "response": "arm the transfer", "authority": "Delivered C L6-L8.",
            "oracle": "Observe NDT=Length; preserve the transferred data.", "requirements": ["SWR-003"]}
    rendered = design.spec_item(operation, item)
    assert rendered == design.spec_item(operation, {**item, "condition": item["condition"].removesuffix(";")})
    assert rendered["statement"] == (f"Where the transfer is configured; Length is between 1 and 65535, "
                                      f"the {operation} function shall arm the transfer.")
    assert rendered["oracle"] == item["oracle"] and rendered["authority"] == item["authority"]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_uspec_keeps_each_exact_parent_once_without_changing_allocation(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Stop_DMA"
    fields = {"form": "unconditional", "condition": "", "response": "stop the transfer", "oracle": "Observe the transfer.",
              "authority": "Delivered C L6-L8.", "requirements": ["SWR-009", "SWR-003", "SWR-009", "SWR-003"]}
    rendered = design.spec_item(operation, fields)
    assert rendered == design.spec_item(operation, {**fields, "requirements": ["SWR-009", "SWR-003"]})
    assert fields["requirements"] == ["SWR-009", "SWR-003", "SWR-009", "SWR-003"]
    assert not design.specification_issues(operation, {"SWR-003", "SWR-009"}, {"items": [rendered]})
    assert design.specification_issues(operation, {"SWR-009"}, {"items": [rendered]})


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_operation_coverage_allows_an_architecture_derived_sibling(family):
    from forge_factory.lrtx import structured, swe3_design as design
    from forge_factory.lrtx.swe3_workproducts import operation_items

    op = f"HAL_{family}_Configure"
    parent, scenario = "SWR-003", f"SC_{family}_06"
    directly_allocated = {
        "form": "unconditional", "condition": "", "response": "clear the external clock mode",
        "oracle": "Observe the external clock mode field reset.", "requirements": [parent],
        "authority": f"{parent} and delivered operation {op}.",
    }
    architecture_derived = {
        "form": "unconditional", "condition": "", "response": "release the handle lock",
        "oracle": "Observe the handle lock becomes unlocked.", "requirements": [],
        "authority": f"Accepted scenario {scenario} and delivered operation {op}.",
    }
    schema = design.spec_item_schema({parent})
    assert not structured.validate(directly_allocated, schema)
    assert not structured.validate(architecture_derived, schema)
    assert structured.validate({**architecture_derived, "requirements": ["SWR-999"]}, schema)

    direct, derived = (design.spec_item(op, row) for row in (directly_allocated, architecture_derived))
    assert not design.specification_issues(op, {parent}, {"items": [direct, derived]}, scenario=scenario)
    assert design.specification_issues(op, {parent}, {"items": [derived]}, scenario=scenario) == [
        f"SWE3_MISSING_DIRECT_REQUIREMENTS:{parent}",
    ]
    assert design.specification_issues(op, {parent}, {"items": [direct, derived]}, scenario="SC_OTHER_01") == [
        "SWE3_USPEC_ARCHITECTURE_TRACE:cite the approved architecture scenario SC_OTHER_01",
    ]
    row = {"operation": op, "scenario": scenario}
    unit = {"id": "SWU-HAL-03", "operations": [row]}
    items = operation_items(unit, row, {"answer": {"items": [direct, derived]}}, unit)
    allocated, architectural = items.values()
    assert allocated["relation"] == "SWR_REFINEMENT" and allocated["requirements"] == [parent]
    assert architectural["relation"] == "ARCHITECTURE_REFINEMENT" and architectural["requirements"] == []
    assert architectural["scenario"] == scenario and architectural["operation"] == op


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_assertion_oracle_binds_only_the_explicitly_selected_definition(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Stop_IT"
    header = f"inputs/vendor/include/{family.lower()}_config.h"
    on = {"path": header, "locator": "assert_param:L12-L12",
          "text": "#define assert_param(expr) ((expr) ? (void)0 : assert_failed(__FILE__, __LINE__))"}
    off = {"path": header, "locator": "assert_param:L16-L16", "text": "#define assert_param(expr) ((void)0)"}
    active, inactive = (f"{header}#{item['locator']}" for item in (on, off))
    code = {"path": f"software/hal/{family.lower()}.c", "locator": f"{op}:L50-L60",
            "text": "assert_param(IS_SUPPORTED(instance));", "support": [on, off]}
    evidence = {"code": code, "direct": [{"id": "SWR-003"}], "assertions": {"definition_conditions": {
        active: [("ifdef", "USE_FULL_ASSERT", "then")], inactive: [("ifdef", "USE_FULL_ASSERT", "else")],
    }}}
    old = f"{family.lower()}_config.h assert_macro"
    row = {"form": "when", "condition": "the assert-enabled variant is explicitly selected (USE_FULL_ASSERT=1)",
           "response": "call assert_failed on a rejected instance", "authority": "reviewed evidence",
           "oracle": f"Observe the failure before any access. Locator: {old}", "requirements": ["SWR-003"]}
    calls = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            if task == f"propose-uspec-{op}":
                answer = {"items": [row]}
            else:
                assert task == f"bind-uspec-assertion-oracle-{op}-1"
                assert schema["properties"]["locator"]["enum"] == [active]
                assert verify({"locator": inactive})
                answer = {"locator": active}
            assert role == "author" and not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    monkeypatch.setattr(design, "operation_sources", lambda *_: evidence)
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    output = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    expected = {**row, "oracle": row["oracle"].replace(old, active)}
    assert output["answer"]["items"] == [design.spec_item(op, expected, code)]
    assert output["correction_receipts"] == calls[1:] == [f"bind-uspec-assertion-oracle-{op}-1"]
    assert design.assertion_oracle_binding({**row, "condition": "the approved default build runs"}, evidence) is None
    assert design.assertion_oracle_binding(row, {**evidence, "assertions": {}}) is None


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_compound_ears_preserves_behavior_and_binds_an_exact_operation_citation(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Start_IT"
    path = f"software/hal/{family.lower()}_driver.c"
    code = {"path": path, "locator": f"{op}:L50-L60", "text": "return HAL_OK;"}
    expected_condition = "Where interrupt mode is configured, when both inputs are ready"
    authority = f"source/hal/{family.lower()}_driver.c#HAL_{family}_StartIT:L50-L60; reviewed allocation"
    draft = {"form": "complex", "condition": expected_condition.replace(", when", ", and when"),
             "authority": authority, "response": "return HAL_OK", "oracle": "Observe the returned status.",
             "requirements": ["SWR-003"]}
    fixed = {"condition": expected_condition, "authority": f"{path}#{code['locator']}; reviewed allocation"}
    calls = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            if task == f"propose-uspec-{op}":
                answer = {"items": [draft]}
            else:
                assert task == f"bind-uspec-compound-condition-{op}-1"
                assert set(schema["properties"]) == set(fixed)
                assert verify({"condition": draft["condition"], "authority": fixed["authority"]})
                assert verify({**fixed, "authority": fixed["authority"].replace("L60", "L61")})
                answer = fixed
            assert role == "author" and not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    output = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    assert output["answer"]["items"] == [design.spec_item(op, {**draft, **fixed}, code)]
    assert output["correction_receipts"] == calls[1:] == [f"bind-uspec-compound-condition-{op}-1"]
    wrong_range = {**draft, "authority": authority.replace("L60", "L61")}
    assert design.compound_condition_fields(wrong_range, code) == {"condition": expected_condition}
    repeated = {**draft, "condition": draft["condition"] + ", and if the endpoint fails"}
    assert not design.compound_condition_fields(repeated, code)


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_source_identifier_bindings_require_a_matching_operation_or_disabled_assertion(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Start"
    code = {"locator": f"{op}:L50-L60", "text": "assert_param(IS_SUPPORTED(instance));"}
    assertions = {"assert_param_effect": "NO_OP",
                  "definition_conditions": {"config.h#assert_param:L12-L12": [("ifdef", "USE_FULL_ASSERT", "else")]}}
    material = {"code": code, "assertions": assertions}
    old_operation = f"{family}_{family}_Start"
    old_assertion = f"USE_{family}_{family}_ASSERT"
    text = f"Read the source of {old_operation}. Confirm the build uses {old_assertion} unset."
    assert design.operation_identifier_bindings(op, material, text) == {
        old_operation: op, old_assertion: "USE_FULL_ASSERT"}
    assert not design.operation_identifier_bindings(op, material, f"{old_operation} is externally visible.")
    assert not design.operation_identifier_bindings(op, material, f"Run with {old_assertion} enabled.")
    assert not design.operation_identifier_bindings(op, {"code": code}, f"{old_assertion} unset.")


@pytest.mark.parametrize("family,mode", [("TIM", "IC"), ("SPI", "BUS"), ("FUTURE", "IO")])
def test_swe3_binds_a_single_missing_segment_in_the_operation_under_test(family, mode):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_{mode}_Start_DMA"
    short = f"HAL_{family}_Start_DMA"
    path = "software/driver.c"
    locator = f"{operation}:L10-L14"
    code = {"path": path, "locator": locator, "text": f"void {operation}(Handle *handle, unsigned channel, void *data, unsigned length) {{}}"}
    material = {"code": code, "signature": {"name": operation, "params": [
        {"name": name} for name in ("handle", "channel", "data", "length")
    ]}}
    row = {"authority": f"{path}#{locator}", "condition": "the driver is initialized", "response": "start the transfer",
           "oracle": f"Run: status = {short}(handle, SELECTED_CHANNEL, data, length). Verify the returned status."}
    issue = f"SWE3_VENDOR_IDENTIFIER:{short}:use the exact sealed C or architecture identifier"
    assert design.bound_oracle_operation(operation, material, row, [issue]) == {short: operation}
    assert not design.bound_oracle_operation(operation, material, row, [])
    assert not design.bound_oracle_operation(operation, {**material, "code": {**code, "text": code["text"] + f"\nvoid {short}(void);"}}, row, [issue])
    for changed in (
        {"authority": f"software/other.c#{locator}"},
        {"oracle": f"Prepare by calling {short}(handle, SELECTED_CHANNEL, data, length)."},
        {"oracle": f"Run: {short}(handle, SELECTED_CHANNEL, extra)."},
        {"oracle": f"Run: {short}(dev, SELECTED_CHANNEL, buffer, length)."},
        {"response": f"call {short} before starting the transfer"},
    ):
        assert not design.bound_oracle_operation(operation, material, {**row, **changed}, [issue])


@pytest.mark.parametrize("family,member", [("TIM", "IC"), ("SPI", "BUS"), ("FUTURE", "IO")])
def test_swe3_binds_default_callback_case_from_the_exact_assigned_member(family, member):
    from forge_factory.lrtx import swe3_design as design

    field = f"{member}_MspDeInitCallback"
    actual = f"HAL_{family}_{member}_MspDeInit"
    alias = f"HAL_{family}_{member.lower()}_MspDeInit"
    source = f"if (handle->{field} == NULL) {{ handle->{field} = {actual}; }}"
    context = f"Assign the default {alias} to {field} when the member is null."
    assert design.callback_identifier_bindings({"text": source}, context) == {alias: actual}
    assert not design.callback_identifier_bindings({"text": source}, f"The caller invokes {alias}.")
    assert not design.callback_identifier_bindings({"text": f"/* {source} */"}, context)
    assert not design.callback_identifier_bindings({"text": source, "support": [{"text": f"void {alias}(void);"}]}, context)
    unrelated = f"handle->{field} = applicationCallback;"
    assert not design.callback_identifier_bindings({"text": unrelated}, f"Retain APPLICATIONCALLBACK in {field}.")


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_callback_macro_and_ears_form_are_rebound_without_rewriting_the_obligation(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design
    from forge_factory.common import sha256_file

    op = f"HAL_{family}_Start"
    original = f"USE_{family}_{family}_REGISTER_CALLBACKS"
    vendor = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": "start_transfer();",
            "support": [{"path": "software/driver.c", "locator": "transfer_done:L80-L90", "text": f"#if {vendor}"}]}
    path = tmp_path / code["path"]
    path.parent.mkdir()
    path.write_text(f"#define {vendor} 1\n")
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": code["path"], "sha256": sha256_file(path)}]}}
    row = {"form": "complex", "condition": "Where the transfer feature is enabled",
           "response": f"install the completion handler when {original} is set",
           "oracle": f"Observe the completion handler with {original} set.",
           "authority": f"driver.c#{op}:L52-L53", "requirements": ["SWR-003"]}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    assert design.callback_identifier_bindings({**code, "support": []}, row["oracle"]) == {}
    assert design.callback_identifier_bindings({**code, "text": f"#define {original}"}, row["oracle"]) == {}

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task == f"propose-uspec-{op}":
                answer = {"items": [row]}
            else:
                assert task == f"bind-uspec-callbacks-{op}-1"
                assert kwargs["request_timeout"] == 120
                assert verify({"form": "where", "symbols": {"symbol_1": original}})
                assert verify({"form": "when", "symbols": {"symbol_1": vendor}})
                answer = {"form": "where", "symbols": {"symbol_1": vendor}}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    receipt = design.spec_operation(Author(), bundle, {}, op, {"answer": {}})
    fixed = {**row, "form": "where", **{key: row[key].replace(original, vendor) for key in ("response", "oracle")}}
    assert receipt["answer"]["items"] == [design.spec_item(op, fixed, code)]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_callback_case_mismatch_reaches_the_source_bound_repair(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start_DMA"
    canonical, alias = f"{family}_DMAError", f"{family.title()}_DMAError"
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14",
            "text": f"handle->XferErrorCallback = {canonical};"}
    row = {"form": "unconditional", "condition": "", "response": f"install {alias}",
           "oracle": f"Observe XferErrorCallback equals {alias}.", "authority": f"driver.c#{operation}:L11-L12",
           "requirements": ["SWR-003"]}
    direct = [{"id": "SWR-003"}]
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": direct, "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    original = design.spec_item(operation, row, code)
    assert design.specification_behavior_issues({}, operation, original, code) == [
        f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {canonical}",
    ]
    ambiguous = {**code, "text": code["text"] + f" handle->XferErrorCallback = {canonical.lower()};"}
    assert not design.specification_behavior_issues({}, operation, original, ambiguous)

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task == f"propose-uspec-{operation}":
                answer = {"items": [row]}
            else:
                assert task == f"bind-uspec-callbacks-{operation}-1"
                assert verify({"form": "unconditional", "symbols": {"symbol_1": alias}})
                answer = {"form": "unconditional", "symbols": {"symbol_1": canonical}}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), {}, {}, operation, {"answer": {}})
    assert result["answer"]["items"] == [{**original, "statement": original["statement"].replace(alias, canonical),
                                           "oracle": original["oracle"].replace(alias, canonical)}]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_vendor_identifier_feedback_names_only_an_unambiguous_delivered_spelling(tmp_path, family):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start"
    exact, wrong = f"HAL_{family}_IC_MspInit", f"HAL_{family}_ic_MspInit"
    path = tmp_path / "driver.c"
    path.write_text(f"void {exact}(void) {{}}\nvoid {operation}(void) {{}}\n")
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": path.name, "sha256": sha256_file(path)}]}}
    item = {"ownership": f"Call {wrong} from the configured platform provider."}
    assert design.vendor_identifier_issues(bundle, operation, item) == [
        f"SWE3_VENDOR_IDENTIFIER:{wrong}:use the exact delivered identifier {exact}",
    ]
    assert not design.vendor_identifier_issues(bundle, operation, {"ownership": exact})
    with path.open("a") as source:
        source.write(f"void HAL_{family}_Ic_MspInit(void) {{}}\n")
    bundle["delivery"]["files"][0]["sha256"] = sha256_file(path)
    assert design.vendor_identifier_issues(bundle, operation, item) == [
        f"SWE3_VENDOR_IDENTIFIER:{wrong}:use the exact sealed C or architecture identifier",
    ]


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE"])
def test_contract_feedback_names_the_unique_delivered_sibling_operation(tmp_path, monkeypatch, family):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design

    op, sibling, alternate = (f"HAL_{family}_Start", f"HAL_{family}_Dispatch", f"LL_{family}_Dispatch")
    alias = f"{family}_{family}_Dispatch"
    path = tmp_path / "driver.c"
    bodies = {name: f"void {name}(void) {{}}" for name in (op, sibling, alternate)}
    path.write_text("\n".join(bodies.values()))
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": path.name, "sha256": sha256_file(path)}]},
              "functions": {name: {"name": name, "params": []} for name in bodies},
              "catalog": {name: {"text": body, "locator": f"{name}:L{i}-L{i}"}
                          for i, (name, body) in enumerate(bodies.items(), 1)}}
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    draft = {"parameters": [], "ordered_behavior": ["Complete the event."],
             "returned": f"Any follow-up processing may be done by {alias}."}

    class Author:
        def __init__(self, hint):
            self.hint = hint

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            issue, = verify(draft)
            assert issue.startswith(f"SWE3_VENDOR_IDENTIFIER:{alias}:")
            assert (f"verified sibling operation {sibling}" in issue) == self.hint
            answer = {**draft, "returned": draft["returned"].replace(alias, sibling)}
            assert not verify(answer)
            return {"answer": answer}

    design.design_operation(Author(True), bundle, {"operations": [{"operation": op}, {"operation": sibling}]}, op)
    design.design_operation(Author(False), bundle, {"operations": [{"operation": name} for name in bodies]}, op)


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_operation_contract_reuses_a_draft_with_only_source_bound_identifier_fixes(tmp_path, monkeypatch, family):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    op = f"HAL_{family}_Init"
    typ, alias = f"{family}_HandleTypeDef", f"{family.title()}_HandleTypeDef"
    macro, short = f"USE_HAL_{family}_REGISTER_CALLBACKS", f"USE_{family}_REGISTER_CALLBACKS"
    code = f"void {op}({typ} *handle) {{\n#if {macro} == 1\n    handle->State = READY;\n#endif\n}}"
    file = tmp_path / "driver.c"
    file.write_text(code)
    signature = {"params": [{"name": "handle", "type": f"{typ} *"}]}
    bundle = {"source": tmp_path, "functions": {op: signature}, "catalog": {op: {"text": code}},
              "delivery": {"files": [{"path": file.name, "sha256": sha256_file(file)}]}}
    monkeypatch.setattr(design, "op_material", lambda *_: [tasks.source("delivered-C", code)])
    draft = {"purpose": "Initialize the operation.",
             "parameters": [{"name": "handle", "direction": "inout", "domain": f"{alias} pointer", "constraints": "Valid handle."}],
             "ordered_behavior": [f"Set the state when {short} == 1."], "returned": "No status.",
             "effects": "Only the selected state changes."}
    seals = {"key": "d" * 64, "task": f"design-{op}", "answer": draft, "proposal_sha256": "sealed-proposal"}
    asked = []

    class Author(tasks.TaskRunner):
        run = tmp_path
        previous = tmp_path / "prior"

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if kwargs.get("receipt_only"):
                return None
            asked.append(task)
            if kwargs.get("proposal_only"):
                assert not verify(draft)
                assert verify({**draft, "ordered_behavior": [f"Call HAL_{family}_FakeOperation."]})
                return seals
            assert task == f"bind-contract-identifiers-{op}"
            answer = {"symbols": {alias: typ, short: macro}}
            assert verify({"symbols": {alias: alias, short: macro}}) and not verify(answer)
            return {"receipt_sha256": "confirmed-identifiers", "answer": answer}

    result = design.design_operation(Author.__new__(Author), bundle, {}, op)
    assert asked == [f"design-{op}", f"bind-contract-identifiers-{op}"]
    assert result["answer"] == {**draft, "parameters": [{**draft["parameters"][0], "domain": f"{typ} pointer"}],
                                "ordered_behavior": [f"Set the state when {macro} == 1."]}
    assert result["identifier_receipt"] == "confirmed-identifiers" and result["prior_proposal"] == "sealed-proposal"
    assert tasks.checked_receipt(tmp_path / "tasks" / f"design-{op}" / (result["key"] + ".json"), result["key"]) == result


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_operation_contract_confirms_own_name_bound_by_delivered_excerpt(tmp_path, monkeypatch, family):
    from forge_factory.common import sha256_bytes
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    op, alias = f"HAL_{family}_Gate_Stop", f"HAL_{family}_Date_Stop"
    file = tmp_path / "driver.c"
    code = f"void {op}(void) {{\n    disable_gate();\n}}"
    file.write_text("\n" * 10 + code)
    excerpt = sha256_bytes(code.encode())[:12]
    source = {"path": file.name, "locator": f"{op}:L11-L13", "text": code,
              "sha256": sha256_bytes(file.read_bytes())}
    bundle = {"source": tmp_path, "functions": {op: {"params": []}}, "catalog": {op: source},
              "delivery": {"files": [{"path": file.name, "sha256": source["sha256"]}]}}
    monkeypatch.setattr(design, "op_material", lambda *_: [tasks.source("delivered-C", code)])
    draft = {"purpose": f"Detailed unit design for {alias}.", "parameters": [],
             "applicability": f"Delivered function {file.name}#{alias} L11-L13 (sha256 {excerpt}).",
             "ordered_behavior": ["Disable the gate."], "returned": "No status.", "effects": "Only the gate changes."}
    seal = {"key": "e" * 64, "task": f"design-{op}", "answer": draft, "proposal_sha256": "sealed-proposal"}

    class Author(tasks.TaskRunner):
        run = tmp_path
        previous = tmp_path / "prior"

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if kwargs.get("receipt_only"):
                return None
            if kwargs.get("proposal_only"):
                assert not verify(draft)
                assert verify({**draft, "applicability": draft["applicability"].replace(excerpt, "0" * 12)})
                assert verify({**draft, "applicability": draft["applicability"].replace("L13", "L12")})
                assert verify({**draft, "ordered_behavior": [f"Call {alias}()."]})
                return seal
            assert task == f"bind-contract-identifiers-{op}" and "cited owning operation" in prompt
            reply = {"symbols": {alias: op}}
            assert not verify(reply)
            return {"receipt_sha256": "confirmed-identifier", "answer": reply}

    result = design.design_operation(Author.__new__(Author), bundle, {}, op)
    assert result["answer"] == {**draft, "purpose": draft["purpose"].replace(alias, op),
                                "applicability": draft["applicability"].replace(alias, op)}
    assert result["identifier_receipt"] == "confirmed-identifier"


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_packet_metadata_hash_only_requires_a_scoped_authority_correction(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    op = f"HAL_{family}_Init"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": "return HAL_OK;",
            "sha256": "8" * 64}
    metadata = tasks.source("unit-and-operation", {"operation": op, "unit": "SWU-HAL-01"})
    c_locator = f"driver.c#{op}:L52-L53"
    good = f"{c_locator}; accepted architecture interface for initialization."
    raw = good.replace(c_locator, f"{c_locator} (sha256 {metadata['sha256'][:12]})")
    row = {"form": "unconditional", "condition": "", "response": "return HAL_OK", "authority": raw,
           "oracle": "Observe the return value.", "requirements": ["SWR-003"]}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [metadata])
    correct_file = raw.replace(metadata["sha256"][:12], code["sha256"][:12])
    unrelated = raw.replace(metadata["sha256"][:12], "123456789abc")
    assert design.remove_misattributed_packet_digest(correct_file, code, [metadata]) == correct_file
    assert design.remove_misattributed_packet_digest(unrelated, code, [metadata]) == unrelated
    assert design.remove_misattributed_packet_digest(raw, code, [{**metadata, "path": "inputs/evidence.md#3"}]) == raw
    calls = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            calls.append(task)
            if task == f"propose-uspec-{op}":
                answer = {"items": [row]}
            else:
                assert task == f"bind-uspec-authority-digest-{op}-1"
                assert set(schema["properties"]) == {"authority"}
                assert verify({"authority": raw})
                assert verify({"authority": good.replace("L52-L53", "L62-L63")})
                answer = {"authority": good}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    receipt = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    assert calls == [f"propose-uspec-{op}", f"bind-uspec-authority-digest-{op}-1"]
    assert receipt["answer"]["items"] == [design.spec_item(op, {**row, "authority": good}, code)]


@pytest.mark.parametrize("family,mode_bits,select_bits,expected", [
    ("TIM", (16, 2, 1, 0), (21, 20, 6, 5, 4), "0x00310077"),
    ("SPI", (10, 2, 1, 0), (23, 12, 11, 6, 4), "0x00801C57"),
])
def test_swe3_register_clear_oracle_and_inspector_use_the_same_physical_bits(
        tmp_path, monkeypatch, family, mode_bits, select_bits, expected):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design, swe3_review as review

    register = f"{family}_CTRL"
    operation = f"HAL_{family}_Configure"
    manual = "inputs/RM-test-registers.md"
    header = "inputs/vendor/device.h"
    snippets = {
        manual: f"#### 2.1 Control ({register})\nAddress offset: 0x10\n" + "\n".join(
            f"Bits {', '.join(map(str, positions))} {field}[{len(positions) - 1}:0]: mode selection"
            for field, positions in (("MODE", mode_bits), ("SEL", select_bits))
        ),
        header: "\n".join(
            f"#define {register}_{field}_Pos ({min(positions)}UL)\n"
            f"#define {register}_{field}_Msk ({sum(1 << (bit - min(positions)) for bit in positions):#x}UL << {register}_{field}_Pos)\n"
            f"#define {register}_{field} {register}_{field}_Msk"
            for field, positions in (("MODE", mode_bits), ("SEL", select_bits))
        ),
    }
    hashes = {path: sha256(text.encode()).hexdigest() for path, text in snippets.items()}
    for path, text in snippets.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    body = (f"value = handle->Instance->CTRL; value &= ~({register}_MODE | {register}_SEL); "
            "handle->Instance->CTRL = value;")
    bundle = {"source": tmp_path, "files": hashes, "delivery": {"files": [{"path": header, "sha256": hashes[header]}]},
              "catalog": {operation: {"path": "driver.c", "locator": f"{operation}:L1-L5", "text": body}}}
    item = {"oracle": f"Read {register} at the write. (REG & 0x7FU) == 0 (MODE and SEL cleared)."}
    claim, = design.register_clear_claims(bundle, operation, item)
    assert claim["expected_mask"] == expected and not claim["correct"]
    assert [field["bits"] for field in claim["fields"]] == [list(mode_bits), list(select_bits)]
    response = f"clear MODE and SEL (bits 0:6) in {register} before configuring the new mode"
    assert design.bound_register_clear_response(response, [claim]) == response.replace("(bits 0:6)", f"(mask {expected}U)")
    assert design.bound_register_clear_response(response.replace("MODE and SEL", "SEL"), [claim]) is None
    assert design.bound_register_clear_response(response.replace("0:6", "0:5"), [claim]) is None
    assert design.register_clear_claims(bundle, operation, {"oracle": item["oracle"].replace("REG &", "OTHER &")}) == []
    assert design.register_clear_claims(bundle, operation, {"oracle": item["oracle"].replace("MODE and SEL", "MODE")}) == []
    fixed = {"oracle": item["oracle"].replace("0x7F", expected)}
    assert design.register_clear_claims(bundle, operation, fixed)[0]["correct"]
    annotated = (
        f"Read {register} at the write: (REG & {expected}U) == 0 — {register}_MODE (physical bits 0–16) "
        f"and {register}_SEL (physical bits 4–21) cleared —."
    )
    assert design.register_clear_claims(bundle, operation, {"oracle": annotated})[0]["correct"]
    assert not design.register_clear_claims(bundle, operation, {"oracle": annotated.replace(expected, "0x7F")})[0]["correct"]
    assert design.register_clear_claims(bundle, operation, {"oracle": annotated.replace("REG &", "OTHER &")}) == []
    assert design.register_clear_claims(bundle, operation, {"oracle": annotated.replace(register + "_SEL", "RESERVED")}) == []
    assert design.register_clear_claims(bundle, operation, {"oracle": annotated.replace(" == 0", " == 01")}) == []
    spec = "USPEC-HAL-01-01001"
    sources = review.specification_item_sources(bundle, operation, [], spec, item)
    finding = {"status": "FINDING", "classification": "TECHNICAL", "work_product": "USPEC", "target": spec,
               "action": "Replace the mask 0x7FU with 0xFFU.", "reference": "E01", "quotation": "MODE and SEL cleared",
               "evaluation": "Check the documented fields."}

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            errors = verify({"IQ-02": finding})
            assert errors == [f"SWE3_REVIEW_REGISTER_CLEAR_MASK:IQ-02:use the manual and delivered mask {expected}"]
            answer = {"IQ-02": {**finding, "action": f"Replace the mask 0x7FU with {expected}U."}}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "inspected-source-mask"}

    assert review.inspect(Inspector(), spec, [("IQ-02", "Source conformance")], sources)["IQ-02"]["status"] == "FINDING"

    helper = f"{family}_ApplyConfiguration"
    update = (f"void {helper}(Handle *handle, const Config *config) {{ "
              "value = handle->Instance->CTRL; "
              f"value &= ~{register}_MODE; value |= config->Mode; "
              f"value &= ~{register}_SEL; value |= config->Selection; "
              "handle->Instance->CTRL = value; }")
    direct = {"path": "driver.c", "locator": f"{operation}:L1-L5", "text": update}
    delegated = {**direct, "text": f"{helper}(handle, config);",
                 "support": [{**direct, "locator": f"{helper}:L6-L14"}]}
    item = {"oracle": (f"In {helper}, (handle->Instance->CTRL & 0x7FU) equals config->Mode and "
                       "(handle->Instance->CTRL & 0x1C0U) == config->Selection.")}
    for operation_code in (direct, delegated):
        bound = design.register_field_oracles(bundle, operation_code, item)
        assert [row["symbol"] for row in bound] == [f"{register}_MODE", f"{register}_SEL"]
        assert [row["mask"] for field in bound for row in field["fields"]] == [
            sum(1 << bit for bit in mode_bits), sum(1 << bit for bit in select_bits)]
        assert all(not row["correct"] for row in bound)
        exact = {**item, "oracle": item["oracle"].replace("0x7F", bound[0]["expected_mask"]).replace(
            "0x1C0", bound[1]["expected_mask"])}
        assert all(row["correct"] for row in design.register_field_oracles(bundle, operation_code, exact))
    assert design.register_field_oracles(bundle, {**delegated, "text": f"{helper}(other, config);"}, item) == []
    assert design.register_field_oracles(bundle, delegated, {"oracle": item["oracle"].replace(helper, "the function")}) == []
    assert design.register_field_oracles(bundle, delegated, {"oracle": item["oracle"].replace("CTRL", "OTHER")}) == []
    nonmatching_fields = {**item, "oracle": item["oracle"].replace("config->", "other->")}
    assert design.register_field_oracles(bundle, delegated, nonmatching_fields) == []
    same_file = f"{update}\nvoid {operation}(Handle *handle, const Config *config) {{ {delegated['text']} }}\n"
    (tmp_path / "driver.c").write_text(same_file)
    with_source = {**bundle, "files": {**hashes, "driver.c": sha256(same_file.encode()).hexdigest()}}
    excerpt = {**direct, "text": delegated["text"]}
    assert [row["symbol"] for row in design.register_field_oracles(with_source, excerpt, item)] == [
        f"{register}_MODE", f"{register}_SEL"]
    row = {**item, "form": "unconditional", "condition": "", "response": "apply the configuration",
           "authority": f"driver.c#{operation}:L1-L5", "requirements": ["SWR-003"]}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": excerpt})
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task == f"propose-uspec-{operation}":
                answer = {"items": [row]}
            else:
                assert task == f"bind-uspec-field-masks-{operation}-1"
                assert verify({"check_1": "0x7F", "check_2": "0x1C0"})
                answer = {key: rule["enum"][0] for key, rule in schema["properties"].items()}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), with_source, {}, operation, {"answer": {}})
    assert result["answer"]["items"] == [design.spec_item(operation, {**row, "oracle": exact["oracle"]}, excerpt)]


@pytest.mark.parametrize("mode", ["previous_excerpt", "new_excerpt", "new_verbatim"])
def test_swe3_guided_review_requires_a_quotation_and_reuses_the_previous_format(tmp_path, mode):
    import json

    from forge_factory.lrtx import structured, swe3_review as review, swe3_tasks as tasks

    key = "IQ-02"
    evidence = "The register writes its documented field and preserves the other fields."
    verdict = {"status": "PASS", "classification": "NONE", "work_product": "NONE", "action": "", "target": "",
               "evaluation": "The stated field write agrees with the source."}
    calls = []

    class Inspector:
        run = tmp_path

        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            receipt_only = kwargs.get("receipt_only", False)
            calls.append(receipt_only)
            options = json.loads(sources[-1]["text"])[key]
            excerpt, citation = next(iter(options.items()))
            quote_schema = schema["properties"][key]["properties"]["quotation"]
            if receipt_only:
                if mode != "previous_excerpt" or quote_schema.get("minLength"):
                    return None
                answer = {key: {**verdict, "reference": excerpt, "quotation": ""}}
            else:
                blank = {key: {**verdict, "reference": "E01", "quotation": ""}}
                assert quote_schema.get("minLength") == 8 and structured.validate(blank, schema)
                quotation = excerpt if mode == "new_excerpt" else evidence
                answer = {key: {**verdict, "reference": citation["reference"], "quotation": quotation}}
            assert not structured.validate(answer, schema) and not verify(answer)
            body = {"task": task, "key": tasks.identity(answer), "answer": answer, "role": "swe3-inspector",
                    "model": "local-inspector", "skill": "test-skill", "packet": "sealed-packet", "at": "recorded"}
            return {**body, "receipt_sha256": tasks.identity(body)}

    result = review.inspect(Inspector(), "USPEC-HAL-01-01001", [(key, "Check the register write")],
                            [tasks.source("vendor-source", evidence)], guided=True)
    assert result[key]["reference"] == "E01" and result[key]["quotation"] in evidence
    assert calls == ([True, True] if mode == "previous_excerpt" else [True, True, False])


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_swe3_cannot_approve_dispatch_from_a_proven_weak_noop(tmp_path, family):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design, swe3_review as review

    operation = f"HAL_{family}_DefaultCallback"
    header = tmp_path / "vendor-definitions.h"
    header.write_text("#define UNUSED(Arg) (void)Arg\n")
    body = f"__weak void {operation}(Handle *handle) {{ UNUSED(handle); }}"
    code = {"text": body, "path": "driver.c", "locator": f"{operation}:L10-L14", "sha256": sha256(body.encode()).hexdigest()}
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": header.name, "sha256": sha256(header.read_bytes()).hexdigest()}]},
              "functions": {operation: {"returns": "void", "params": [{"name": "handle"}]}},
              "catalog": {operation: code}}
    item = {"statement": f"When the interrupt handler calls it, the {operation} function shall dispatch the default callback."}
    claim = design.weak_callback_claim(bundle, operation, item)
    assert claim["path"] == "driver.c" and claim["locator"] == code["locator"]
    truthful = {"statement": f"The {operation} function shall return without invoking another callback."}
    assert design.weak_callback_claim(bundle, operation, truthful) is None
    for prohibition in ("dispatch no ISR channel callback", "call neither the update callback nor the error callback"):
        assert design.weak_callback_claim(bundle, operation, {"statement": f"The {operation} function shall {prohibition}."}) is None
    assert design.weak_callback_claim(bundle, operation, {
        "statement": f"The {operation} function shall dispatch the callback when no override is present.",
    }) is not None
    code["text"] = f"__weak void {operation}(Handle *handle) {{ ActualDispatch(handle); }}"
    assert design.weak_callback_claim(bundle, operation, item) is None
    code["text"] = f"__weak void {operation}(Handle *handle) {{ UNUSED(handle->state); }}"
    assert design.weak_callback_claim(bundle, operation, item) is None
    code["text"] = body
    original_macros = header.read_bytes()
    header.write_bytes(original_macros + b"#undef UNUSED\n")
    bundle["delivery"]["files"][0]["sha256"] = sha256(header.read_bytes()).hexdigest()
    assert design.weak_callback_claim(bundle, operation, item) is None
    header.write_bytes(original_macros)
    bundle["delivery"]["files"][0]["sha256"] = sha256(original_macros).hexdigest()
    spec = "USPEC-HAL-01-01001"
    sources = review.specification_item_sources(bundle, operation, [], spec, item)
    assert [row["path"] for row in sources] == [spec, design.WEAK_CALLBACK_EVIDENCE]

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            action = {"reference": "E02", "quotation": "The sealed default void function performs no call or dispatch.",
                      "evaluation": "Compare the statement with the delivered weak body."}
            passed = {**action, "status": "PASS", "classification": "NONE", "work_product": "NONE", "target": "", "action": ""}
            assert verify({"IQ-02": passed}) == ["SWE3_REVIEW_WEAK_CALLBACK_EFFECT:IQ-02:the sealed weak body performs no callback dispatch"]
            finding = {**action, "status": "FINDING", "classification": "TECHNICAL", "work_product": "USPEC", "target": spec,
                       "action": "Describe the default callback as returning without dispatch."}
            assert not verify({"IQ-02": finding})
            return {"answer": {"IQ-02": finding}, "receipt_sha256": "exact-weak-callback-review"}

    result = review.inspect(Inspector(), spec, [("IQ-02", "Verify delivered behavior")], sources)
    assert result["IQ-02"]["status"] == "FINDING"


@pytest.mark.parametrize("family", ["TIM", "SPI", "FutureDriver"])
def test_swe3_reopens_only_source_correctness_for_a_disproved_return(monkeypatch, family):
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks

    operation = f"HAL_{family}_Reset"
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14", "sha256": "a" * 64,
            "text": f"Status {operation}(void) {{ return HAL_OK; }}"}
    contract = {"path": code["path"], "locator": code["locator"], "source_sha256": code["sha256"]}
    bundle = {"catalog": {operation: code}}
    profile = {"uspec_quality": {"individual": [{"id": "IQ-01"}, {"id": "IQ-02"}]}}
    scope = "USPEC-HAL-01-01001"
    item = {"statement": f"The {operation} function shall return HAL_OK.",
            "oracle": "The sole return statement yields HAL_STATUS_OK. No branch stores or returns HAL_ERROR."}
    monkeypatch.setattr(review, "op_material", lambda *_: [tasks.source("delivered-C", code["text"])])
    monkeypatch.setattr(review, "register_clear_groups", lambda *_: ())
    good = {"status": "PASS", "classification": "NONE", "work_product": "NONE", "target": "", "action": "",
            "reference": "E01", "quotation": "return HAL_OK;", "evaluation": "Check the delivered return."}
    focused = []

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assigned = set(schema["properties"])
            if task == f"inspect-{scope}-1":
                assert kwargs["receipt_only"] and assigned == {"IQ-01", "IQ-02"}
                assert not verify({key: good for key in assigned})
                return {"answer": {key: good for key in assigned}, "receipt_sha256": "original-review"}
            assert role == "inspector" and assigned == {"IQ-02"}
            assert any("has only the literal HAL_OK return" in row["text"] for row in evidence)
            assert verify({"IQ-02": good})[0].startswith("SWE3_REVIEW_RETURN_SOURCE_MISMATCH:IQ-02:")
            finding = {**good, "status": "FINDING", "classification": "TECHNICAL", "work_product": "USPEC",
                       "target": scope, "action": "Use HAL_OK in the expected return of the oracle."}
            assert not verify({"IQ-02": finding})
            focused.append(task)
            return {"answer": {"IQ-02": finding}, "receipt_sha256": "focused-review"}

    result = review.inspect_operation_items(Inspector(), {}, operation, contract, {scope: item}, bundle, profile, guided=True)
    assert result[scope]["IQ-01"]["receipt"] == "original-review"
    assert result[scope]["IQ-02"]["receipt"] == "focused-review" and focused == [f"inspect-{scope}-92"]
    corrected = {**item, "oracle": item["oracle"].replace("HAL_STATUS_OK", "HAL_OK")}
    assert review.inspect_operation_items(Inspector(), {}, operation, contract, {scope: corrected}, bundle, profile,
                                          guided=True)[scope]["IQ-02"]["receipt"] == "original-review"
    wrong_file = {**contract, "source_sha256": "b" * 64}
    assert review.inspect_operation_items(Inspector(), {}, operation, wrong_file, {scope: item}, bundle, profile,
                                          guided=True)[scope]["IQ-02"]["receipt"] == "original-review"


@pytest.mark.parametrize("family", ["Counter", "Serial"])
def test_swe3_reopens_source_correctness_for_a_normative_undefined_pointer_invocation(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_review as review, swe3_tasks as tasks

    operation = f"HAL_{family}_Reset"
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14", "sha256": "a" * 64,
            "text": f"void {operation}(Handle *handle) {{ handle->State = READY; }}"}
    contract = {"path": code["path"], "locator": code["locator"], "source_sha256": code["sha256"]}
    bundle = {"catalog": {operation: code}}
    profile = {"uspec_quality": {"individual": [{"id": "IQ-01"}, {"id": "IQ-02"}]}}
    scope = "USPEC-HAL-01-01001"
    item = {
        "statement": f"If handle is NULL, then the {operation} function shall dereference handle to reset State.",
        "oracle": "A null handle causes undefined behavior. Record this as a design limitation.",
    }
    assert design.unsupported_pointer_obligation_issues(item)
    safe = {**item, "statement": f"If handle is NULL, then the {operation} function shall return without access."}
    assert not design.unsupported_pointer_obligation_issues(safe)
    safe = {**item, "statement": f"When the handle is valid, the {operation} function shall dereference handle to reset State."}
    assert not design.unsupported_pointer_obligation_issues(safe)
    monkeypatch.setattr(review, "op_material", lambda *_: [tasks.source("delivered-C", code["text"])])
    monkeypatch.setattr(review, "register_clear_groups", lambda *_: ())
    good = {"status": "PASS", "classification": "NONE", "work_product": "NONE", "target": "", "action": "",
            "reference": "E01", "quotation": "handle->State = READY;", "evaluation": "Check the delivered operation."}

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assigned = set(schema["properties"])
            if task == f"inspect-{scope}-1":
                assert kwargs["receipt_only"] and assigned == {"IQ-01", "IQ-02"}
                assert not verify({key: good for key in assigned})
                return {"answer": {key: good for key in assigned}, "receipt_sha256": "original-review"}
            assert role == "inspector" and assigned == {"IQ-02"} and task == f"inspect-{scope}-94"
            assert any("invocation as undefined" in source["text"] for source in evidence)
            assert verify({"IQ-02": good})[0].startswith("SWE3_REVIEW_UNDEFINED_POINTER_OBLIGATION:IQ-02:")
            finding = {**good, "status": "FINDING", "classification": "TECHNICAL", "work_product": "USPEC",
                       "target": scope, "action": "State the supported caller precondition."}
            assert not verify({"IQ-02": finding})
            return {"answer": {"IQ-02": finding}, "receipt_sha256": "focused-review"}

    result = review.inspect_operation_items(Inspector(), {}, operation, contract, {scope: item}, bundle, profile, guided=True)
    assert result[scope]["IQ-01"]["receipt"] == "original-review"
    assert result[scope]["IQ-02"]["receipt"] == "focused-review"


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "FUTURE_DRIVER"])
def test_swe3_named_api_refinement_preserves_an_explicit_parent_error_branch(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"{family}_Start"
    code = {"text": f"Status {op}(bool ready) {{ if (!ready) return RESULT_ERROR; return RESULT_OK; }}"}
    parent = {"id": "SWR-010", "statement": f"When {op} is called with an initialised handle, the driver shall "
              "start transfer and return a status; a channel that is not ready yields an error status."}
    success = {"requirements": [parent["id"]], "statement": f"When ready, the {op} function shall return RESULT_OK.",
               "oracle": "Use a ready input and verify no branch returns RESULT_ERROR in this case."}
    literal = {**success, "statement": f"If no channel is ready, then the {op} function shall return RESULT_ERROR.",
               "oracle": "Verify that the return equals RESULT_ERROR."}
    generic = {**literal, "statement": f"If no channel is ready, then the {op} function shall return an error status."}
    issue, = design.direct_error_return_coverage_issues(op, [parent], [success], code)
    assert issue.startswith(f"SWE3_USPEC_REQUIRED_ERROR_BRANCH:SWR-010:{op}:")
    assert "RESULT_ERROR" in issue
    assert not design.direct_error_return_coverage_issues(op, [parent], [success, literal], code)
    assert not design.direct_error_return_coverage_issues(op, [parent], [success, generic], code)
    assert design.direct_error_return_coverage_issues(op, [parent], [success, {**literal, "requirements": []}], code)
    assert design.direct_error_return_coverage_issues(op, [parent], [success, {**generic, "oracle": success["oracle"]}], code)
    excluded = {**parent, "statement": parent["statement"].replace("yields an error status", "never yields an error status")}
    assert not design.direct_error_return_coverage_issues(op, [excluded], [success], code)
    assert not design.direct_error_return_coverage_issues(op, [parent], [success], {"text": "return RESULT_OK;"})
    assert not design.direct_error_return_coverage_issues(op + "Other", [parent], [success], code)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FutureDriver"])
def test_malformed_complex_form_allows_independent_actions_to_be_split(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Dispatch"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": f"void {op}(void) {{ clear(); notify(); }}"}
    original = {"form": "complex", "condition": "Where event mode is enabled; when an event arrives; if delivery is enabled",
                "response": "clear the pending flag; notify the caller",
                "oracle": "Observe the flag clear and the notification.",
                "authority": f"{code['path']}#{code['locator']}", "requirements": ["SWR-003"]}
    split = [
        {**original, "condition": "Where event mode is enabled, when an event arrives", "response": "clear the pending flag",
         "oracle": "Observe the pending flag clear."},
        {**original, "condition": "Where event mode is enabled, when an event arrives and delivery is enabled",
         "response": "notify the caller", "oracle": "Observe the caller receive the notification."},
    ]

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task == f"propose-uspec-{op}":
                answer = {"items": [original]}
            else:
                assert task == f"amend-uspec-{op}-1"
                assert "maxItems" not in schema["properties"]["items"]
                failed, = (row["text"] for row in evidence if row["path"] == "failed-checks")
                assert "one final When or If clause" in failed
                assert "source-backed guard for each action" in prompt
                answer = {"items": split}
            assert role == "author" and not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    output = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    assert output["answer"]["items"] == [design.spec_item(op, item, code) for item in split]


@pytest.mark.parametrize("family", ["Timer", "Serial"])
def test_swe3_gives_first_ears_amendment_the_required_architecture_citation(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Dispatch"
    scenario = f"SC_{family}_EVENT"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": f"void {op}(void) {{ clear(); dispatch(); }}"}
    authority = f"{code['path']}#{code['locator']}"
    direct = {"form": "when", "condition": "the interrupt is enabled", "response": "clear the pending flag",
              "oracle": "Observe the pending flag clear.", "authority": authority, "requirements": ["SWR-003"]}
    derived = {"form": "complex", "condition": "when an event arrives, and where dispatch is enabled",
               "response": "dispatch the pending event", "oracle": "Observe the pending event being delivered.",
               "authority": authority, "requirements": []}
    fixed = {**derived, "form": "when", "condition": "a pending event arrives while dispatch is enabled",
             "authority": f"{authority}. Approved architecture scenario {scenario}."}

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task == f"propose-uspec-{op}":
                answer = {"items": [direct, derived]}
            else:
                assert task == f"amend-uspec-{op}-2" and "Cite the supplied approved architecture scenario" in prompt
                trace, = [source["text"] for source in evidence if source["path"] == "approved-architecture-scenario"]
                assert trace == scenario
                assert verify({"items": [{**fixed, "authority": authority}]})[0].startswith("SWE3_USPEC_ARCHITECTURE_TRACE:")
                answer = {"items": [fixed]}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    monkeypatch.setattr(design, "operation_sources",
                        lambda *_: {"direct": [{"id": "SWR-003"}], "code": code, "scenario": {"element": scenario}})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    output = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    assert output["answer"]["items"] == [design.spec_item(op, item, code) for item in (direct, fixed)]


@pytest.mark.parametrize("document,operation,field", [
    ("RM1201", "HAL_Timer_Dispatch", "CC2IE"), ("RM2401", "HAL_Serial_Dispatch", "RX2IE"),
    ("RM3601", "HAL_Analog_Dispatch", "TR2IE"),
])
def test_swe3_scopes_invalid_field_aliases_to_the_cited_manual_table(tmp_path, monkeypatch, document, operation, field):
    from forge_factory.lrtx import swe3_design as design, swe3_phase as phase

    alias = field[:-1] + "H"
    source = {"kind": "reference_manual", "path": f"inputs/{document}-interface.md", "locator": "5.4.3",
              "text": f"See Table 10 for signal mapping.\n\nTable 10. Interrupt routing\n{field}   Enable\n"
                      f"\nTable 11. Alternate device\n{alias}   Enable\n"}
    bundle = {"authorities": [source]}
    code = {"path": "software/driver.c", "locator": f"{operation}:L50-L60", "text": f"void {operation}(void) {{}}"}
    authority = f"{code['path']}#{code['locator']}; {document} §5.4.3 Table 10 ({alias}/{field})."
    issues = design.specification_authority_issues(bundle, operation, {"authority": authority}, code)
    assert issues == [f"SWE3_USPEC_MANUAL_FIELD_ALIAS:{alias}:use {field} from {document} §5.4.3 Table 10."]
    assert design.reference_repair_scope({"authority": authority}, issues) == {"authority": None}
    assert not design.manual_field_alias_issues(authority.replace(f"{alias}/", ""), [source])
    assert not design.manual_field_alias_issues(authority.replace("Table 10", "Table 12"), [source])
    both_fields = {**source, "text": source["text"].replace(f"{field}   Enable", f"{field} or {alias}   Enable")}
    assert not design.manual_field_alias_issues(authority, [both_fields])
    assert design.bound_manual_field_authority(authority, [both_fields], issues) is None
    assert design.bound_manual_field_authority(authority, [source], [*issues, "SWE3_USPEC_FORM:repair scope"]) is None

    corrected = authority.replace(f"{alias}/", "")
    original = {"statement": f"When an event is pending, the {operation} function shall service that event.",
                "requirements": ["SWR-003"], "authority": authority, "oracle": "Observe delivery of the pending event."}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kw):
            assert role == "author" and task == f"amend-retained-uspec-{operation}-1"
            assert set(schema["properties"]) == {"authority"}
            assert schema["properties"]["authority"]["enum"] == [corrected]
            assert verify({"authority": authority}) and verify({"authority": corrected.replace("Table 10", "Table 11")})
            assert not verify({"authority": corrected})
            return {"answer": {"authority": corrected}, "receipt_sha256": "manual-author-confirmation"}

    prior = {"task": f"spec-{operation}", "receipt_sha256": "earlier-specification"}
    revised = phase.repair_retained_specifications(tmp_path, Author(), bundle, {}, operation, {"answer": {}},
                                                   (prior, [original], {0: issues}))
    assert revised["answer"]["items"] == [{**original, "authority": corrected}]


@pytest.mark.parametrize("family", ["Timer", "Serial", "Analog"])
def test_swe3_keeps_single_event_test_setup_out_of_the_normative_trigger(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_phase as phase

    op = f"HAL_{family}_Dispatch"
    parent = {"operations": [op], "statement": f"The {family} driver shall dispatch each enabled and pending event."}
    setup = ", and no other enabled event is pending"
    item = {"statement": f"When the receive event is enabled and pending{setup}, the {op} function shall dispatch it.",
            "oracle": "Disable other events for this test and observe the receive callback.", "requirements": ["SWR-003"]}
    bundle = {"requirements": {"SWR-003": parent}}
    issues = design.specification_behavior_issues(bundle, op, item, None)
    assert len(issues) == 1 and issues[0].startswith("SWE3_USPEC_EVENT_TEST_ISOLATION:SWR-003:")
    assert not design.event_isolation_condition_issues(bundle, op, {**item, "statement": item["statement"].replace(setup, "")})
    assert not design.event_isolation_condition_issues(bundle, op, {**item, "requirements": []})
    explicit = {"requirements": {"SWR-003": {**parent, "precondition": "No other enabled event is pending"}}}
    assert not design.event_isolation_condition_issues(explicit, op, item)
    explicit["requirements"]["SWR-003"]["precondition"] = "Exactly one enabled event is pending"
    assert not design.event_isolation_condition_issues(explicit, op, item)
    assert design.bound_event_isolation_statement(explicit, op, item, issues) is None
    assert design.bound_event_isolation_statement(bundle, op, {**item, "oracle": "Observe the callback."}, issues) is None

    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": f"void {op}(void) {{}}"}
    item.update(oracle="Set the receive event and leave all other events disabled. Observe the receive callback.",
                authority=f"{code['path']}#{code['locator']}.")
    corrected = item["statement"].replace(setup, "")
    assert design.bound_event_isolation_statement(bundle, op, item, issues) == corrected
    assert design.bound_event_isolation_statement(bundle, op, item, [*issues, "SWE3_USPEC_FORM:repair scope"]) is None
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kw):
            assert role == "author" and task == f"amend-retained-uspec-{op}-1"
            assert set(schema["properties"]) == {"statement"}
            assert schema["properties"]["statement"]["enum"] == [corrected]
            assert verify({"statement": item["statement"]}) and not verify({"statement": corrected})
            return {"answer": {"statement": corrected}, "receipt_sha256": "event-scope-confirmation"}

    prior = {"task": f"spec-{op}", "receipt_sha256": "earlier-specification"}
    revised = phase.repair_retained_specifications(tmp_path, Author(), bundle, {}, op, {"answer": {}},
                                                   (prior, [item], {0: issues}))
    assert revised["answer"]["items"] == [{**item, "statement": corrected}]


@pytest.mark.parametrize("document,peripheral,heading,priority_type", [
    ("RM1201", "TIMER", "NVIC position", "Settable"), ("RM2401", "SERIAL", "Vector position", "Configurable"),
])
def test_swe3_distinguishes_interrupt_vector_positions_from_the_priority_column(document, peripheral, heading, priority_type):
    from forge_factory.lrtx import swe3_design as design

    source = {"kind": "reference_manual", "path": f"inputs/{document}-vectors.md", "locator": "5.4.3",
              "text": f"{heading}    Priority    Priority type    Acronym    Description    Address\n"
                      f"22 29    {priority_type}    {peripheral}1    First global interrupt    0x0000 0098\n"
                      f"23 30    {priority_type}    {peripheral}2    Second global interrupt    0x0000009C\n"}
    oracle = f"Confirm the vectors ({document} §5.4.3, positions 29-30 at 0x0098-0x009C) target the entry."
    item = {"statement": f"The HAL_{peripheral}_Dispatch function shall dispatch the pending interrupt.",
            "oracle": oracle}
    issues = design.specification_behavior_issues({"authorities": [source]}, f"HAL_{peripheral}_Dispatch", item, None)
    assert issues == [f"SWE3_USPEC_VECTOR_POSITION:{document} §5.4.3 assigns vector positions 22-23 at offsets 0x0098-0x009C. "
                      "The cited values are from the manual's separate priority column."]
    assert design.reference_repair_scope(item, issues) == {"oracle": None}
    assert not design.vector_position_issues(oracle.replace("29-30", "22-23"), [source])
    assert not design.vector_position_issues(oracle.replace("5.4.3", "5.4.4"), [source])
    assert not design.vector_position_issues(oracle.replace("0x009C", "0x00A0"), [source])


@pytest.mark.parametrize("family", ["Timer", "Serial"])
def test_swe3_scopes_a_truncated_build_flag_to_the_oracle(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Dispatch"
    prefix = f"USE_{family.upper()}_"
    item = {"statement": f"The {operation} function shall leave assertions disabled.",
            "oracle": f"Enter with {prefix}'=unset and observe no assertion call."}
    issues = design.specification_behavior_issues({}, operation, item, None)
    assert len(issues) == 1 and issues[0].startswith(f"SWE3_USPEC_ORACLE_REFERENCE:{prefix}:")
    assert design.reference_repair_scope(item, issues) == {"oracle": None}
    corrected = {**item, "oracle": item["oracle"].replace(f"{prefix}'", "USE_FULL_ASSERT")}
    assert not design.specification_behavior_issues({}, operation, corrected, None)
    quoted = {**item, "oracle": item["oracle"].replace(f"{prefix}'", f"'{prefix}'")}
    assert not design.specification_behavior_issues({}, operation, quoted, None)


@pytest.mark.parametrize("family", ["Timer", "Serial"])
def test_swe3_asks_author_to_split_responses_for_distinct_build_variants(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Dispatch"
    macro = f"BUILD_{family.upper()}_CALLBACKS"
    original = {"form": "if", "condition": f"the build defines {macro}", "requirements": ["SWR-003"],
                "response": "install registered callbacks in variant 1, or call the default handler in variant 0",
                "oracle": "Observe the selected callback path.", "authority": "Delivered source for this operation."}
    variants = [
        {**original, "form": "when", "condition": f"the build selects {macro} variant {variant}",
         "response": response, "oracle": oracle}
        for variant, response, oracle in [(1, "install registered callbacks", "Inspect the installed callbacks."),
                                          (0, "call the default handler", "Observe the call to the default handler.")]
    ]
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task == f"propose-uspec-{op}":
                answer = {"items": [original]}
            else:
                assert task == f"amend-uspec-{op}-1" and "each supported build variant" in prompt
                assert verify({"items": [original]})[0].startswith("SWE3_USPEC_BUILD_VARIANTS:")
                answer = {"items": variants}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    output = design.spec_operation(Author(), {}, {}, op, {"answer": {}})
    assert output["answer"]["items"] == [design.spec_item(op, item) for item in variants]
    allowed = design.spec_item(op, {**original, "response": "accept the callback setting in variant 1, or variant 0"})
    assert not design.build_variant_response_issues(allowed)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FutureDriver"])
def test_retained_operation_repairs_only_the_specification_with_stale_evidence(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_phase as phase, swe3_tasks as tasks

    op = f"HAL_{family}_Reset"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": "Status reset(void) { return HAL_OK; }"}
    bundle = {}
    contract = {"answer": {"returned": "The operation returns HAL_OK."}}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    common = {"form": "when", "requirements": ["SWR-003"], "authority": f"{code['path']}#{code['locator']}"}
    typed = [
        {**common, "condition": "the caller completes reset", "response": "return HAL_OK", "oracle": "Observe the returned HAL_OK."},
        {**common, "condition": "the caller resets the requested instance", "response": "return HAL_OK",
         "oracle": "Observe the return statement yields HAL_STATUS_OK."},
        {**common, "condition": "the caller resets after initialization", "response": "return HAL_OK",
         "oracle": "Observe the literal return HAL_OK."},
    ]
    earlier = [design.spec_item(op, row, code) for row in typed]
    body = {"task": f"spec-{op}", "key": "1" * 64, "answer": {"items": earlier}, "role": "swe3-author"}
    sealed = {**body, "receipt_sha256": tasks.identity(body)}
    ancestor, root = tmp_path / "old", tmp_path / "new"
    tasks.save(ancestor / "tasks" / body["task"] / (body["key"] + ".json"), sealed)
    verdicts = {f"spec-{i}": {"IQ-02": {"status": "PASS", "receipt": str(i)}} for i in range(len(earlier))}
    planned = {}
    assert phase.retained_reviewed_specification(root, ancestor, bundle, op, contract, contract, sealed,
                                                verdicts, {"IQ-02"}, planned) is None
    assert list(planned[op][2]) == [1]
    calls = []

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            assert role == "author" and verify({"items": [typed[1]]})
            change = {**typed[1], "oracle": "Observe the return statement yields HAL_OK."}
            result = {"items": [change]}
            assert not verify(result)
            return {"answer": result, "receipt_sha256": "corrected-second-item"}

    result = phase.repair_retained_specifications(root, Author(), bundle, {}, op, contract, planned[op])
    assert calls == [f"amend-retained-uspec-{op}-2"]
    assert result["answer"]["items"][::2] == earlier[::2]
    assert result["answer"]["items"][1]["oracle"] == "Observe the return statement yields HAL_OK."
    assert result["inherited_specification_correction"]["author_receipts"] == {"2": "corrected-second-item"}
    assert tasks.checked_receipt(root / "tasks" / body["task"] / (result["key"] + ".json"), result["key"]) == result


@pytest.mark.parametrize("family", ["TIM", "SPI", "FutureDriver"])
def test_swe3_retained_trace_repairs_only_contradictory_allocations(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_phase as phase, swe3_tasks as tasks

    operation = f"HAL_{family}_Reset"
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14", "text": "void reset(void) { clear(); }"}
    scenario = "SC_UNIT_01"
    authority = f"{code['path']}#{code['locator']}"
    contract = {"answer": {"effects": "Clear the selected flag."}}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {
        "direct": [{"id": "SWR-003"}], "code": code, "scenario": {"element": scenario},
    })
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    rows = [
        {"form": "when", "condition": f"reset path {i} is selected", "response": "clear the flag",
         "oracle": "Observe the flag clear.", "requirements": ["SWR-003"],
         "authority": authority if i == 1 else authority + ". Implementation-derived, so the requirements list is empty."}
        for i in range(1, 4)
    ]
    items = [design.spec_item(operation, fields, code) for fields in rows]
    task = f"spec-{operation}"
    key = "a" * 64
    body = {"task": task, "key": key, "answer": {"items": items}, "role": "swe3-author"}
    prior = {**body, "receipt_sha256": tasks.identity(body)}
    before, after = tmp_path / "previous", tmp_path / "current"
    tasks.save(before / "tasks" / task / (key + ".json"), prior)
    verdicts = {f"spec-{i}": {"IQ-04": {"status": "PASS"}} for i in range(3)}
    plans = {}
    assert phase.retained_reviewed_specification(after, before, {}, operation, contract, contract, prior,
                                                verdicts, {"IQ-04"}, plans) is None
    assert list(plans[operation][2]) == [1, 2]
    calls = []

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            assert role == "author" and set(schema["properties"]) == {"authority", "requirements"}
            old = items[int(task.rsplit("-", 1)[1]) - 1]
            unresolved = {field: old[field] for field in ("authority", "requirements")}
            corrected = {"requirements": [], "authority": authority + f". Approved architecture scenario {scenario}."}
            assert verify(unresolved)
            assert verify({**corrected, "requirements": ["SWR-004"]})
            assert not verify(corrected)
            return {"answer": corrected, "receipt_sha256": task}

    result = phase.repair_retained_specifications(after, Author(), {}, {}, operation, contract, plans[operation])
    assert calls == [f"amend-retained-uspec-{operation}-{i}" for i in (2, 3)]
    assert result["answer"]["items"][0] == items[0]
    assert [row["requirements"] for row in result["answer"]["items"]] == [["SWR-003"], [], []]
    for before_item, after_item in zip(items, result["answer"]["items"], strict=True):
        assert before_item["statement"] == after_item["statement"]
        assert before_item["oracle"] == after_item["oracle"]
    assert not design.specification_issues(operation, {"SWR-003"}, result["answer"], scenario=scenario)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE"])
def test_swe3_binds_an_exact_callback_guard_without_rewriting_observations(tmp_path, monkeypatch, family):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Start"
    short, actual = f"USE_{family}_REGISTER_CALLBACKS", f"USE_HAL_{family}_REGISTER_CALLBACKS"
    path = tmp_path / "software" / "driver.c"
    path.parent.mkdir()
    path.write_text(f"void {op}(void) {{\n#if ({actual} == 1)\n dispatch();\n#endif\n}}\n")
    rel = str(path.relative_to(tmp_path))
    code = {"path": rel, "locator": f"{op}:L1-L5", "text": path.read_text()}
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": rel, "sha256": sha256_file(path)}]},
              "catalog": {op: code}}
    draft = {"form": "when", "condition": "callback delivery is configured",
             "response": "invoke the configured callback", "requirements": ["SWR-003"],
             "authority": f"{rel}#{op}:L1-L5 illustrates the {short} branch.",
             "oracle": f"In the {short} variant, observe the configured callback once."}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    calls = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            calls.append(task)
            if task == f"propose-uspec-{op}":
                answer = {"items": [draft]}
            else:
                assert task == f"bind-uspec-source-identifiers-{op}-1"
                answer = {"form": "when", "symbols": {"symbol_1": actual}}
                assert verify({**answer, "symbols": {"symbol_1": short}})
            assert role == "author" and not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), bundle, {}, op, {"answer": {}})
    fixed = {**draft, **{key: draft[key].replace(short, actual) for key in ("authority", "oracle")}}
    assert result["answer"]["items"] == [design.spec_item(op, fixed, code)]
    assert calls[-1] == f"bind-uspec-source-identifiers-{op}-1"
    issue = f"SWE3_VENDOR_IDENTIFIER:{short}:use the exact sealed C or architecture identifier"
    assert not design.operation_macro_bindings(code["text"] + f"\n#if ({short} == 1)\n#endif", [issue])
    assert not design.operation_macro_bindings(
        code["text"] + f"\n#if (USE_LL_{family}_REGISTER_CALLBACKS == 1)\n#endif", [issue],
    )


@pytest.mark.parametrize("module,contact", [("TIM", "IC"), ("SPI", "BUS"), ("FUTURE", "IO")])
def test_swe3_contract_repairs_only_a_uniquely_bound_called_identifier(module, contact):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{module}_{contact}_DeInit"
    called = f"HAL_{module}_{contact}_MspDeInit"
    alias = f"HAL_{module}{contact}_MspDeInit"
    signature = {"params": [{"name": "handle", "type": "HandleTypeDef *"}]}
    binding = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {called}"
    source = f"void {operation}(HandleTypeDef *handle) {{ {called}(handle); }}"
    assert design.contract_identifier_replacements(operation, signature, source, [binding]) == {alias: called}
    for ineligible in (
        f"void {operation}(HandleTypeDef *handle) {{ /* {called}(handle); */ }}",
        f"void {operation}(HandleTypeDef *handle) {{ {called}(handle); {alias}(handle); }}",
        f"void {operation}(HandleTypeDef *handle) {{ {called}(handle); HAL_{module}{contact}_Msp_DeInit(handle); }}",
    ):
        assert not design.contract_identifier_replacements(operation, signature, ineligible, [binding])
    ambiguous = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact sealed C or architecture identifier"
    assert not design.contract_identifier_replacements(operation, signature, source, [ambiguous])
    assert not design.contract_identifier_replacements(operation, signature, source, [binding, "NEW_DEFECT:answer"])


@pytest.mark.parametrize(("family", "service"), [("TIM", "PWM"), ("SPI", "BUS"), ("ADC", "GROUP")])
def test_swe3_contract_recovers_a_unique_owning_operation_spelling(family, service):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_{service}_MspDeInit"
    alias = f"HAL_{family}{service}MspDeInit"
    signature = {"name": operation, "params": [{"name": "handle", "type": "HandleTypeDef *"}]}
    code = f"__weak void {operation}(HandleTypeDef *handle) {{ UNUSED(handle); }}"
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {operation}"
    assert design.contract_identifier_replacements(operation, signature, code, [issue]) == {alias: operation}
    competing = f"HAL_{family}_{service}MspDeInit"
    assert not design.contract_identifier_replacements(
        operation, signature, code.replace("UNUSED(handle);", f"{competing}(handle);"), [issue],
    )
    assert not design.contract_identifier_replacements(operation, {**signature, "name": competing}, code, [issue])
    assert not design.contract_identifier_replacements(
        operation, signature, code, [issue.replace(alias, "Wrong_Service")],
    )


@pytest.mark.parametrize(("family", "service"), [("TIM", "IC"), ("SPI", "BUS"), ("ADC", "GROUP")])
def test_swe3_retains_valid_contract_before_attempting_to_repair_older_draft(tmp_path, monkeypatch, family, service):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    operation = f"HAL_{family}_{service}_MspInit"
    alias = f"HAL_{family}{service}MspInit"
    code = f"__weak void {operation}(HandleTypeDef *handle) {{ UNUSED(handle); }}"
    path = tmp_path / "driver.c"
    path.write_text(code)
    signature = {"name": operation, "params": [{"name": "handle", "type": "HandleTypeDef *"}]}
    bundle = {
        "source": tmp_path, "delivery": {"files": [{"path": path.name, "sha256": sha256_file(path)}]},
        "catalog": {operation: {"text": code}}, "functions": {operation: signature},
    }
    valid = {"parameters": [{"name": "handle", "direction": "in"}], "purpose": f"{operation} is a weak hook."}
    sealed = {"answer": valid, "receipt_sha256": "already-validated"}
    draft = {"answer": {**valid, "purpose": f"{alias} is a weak hook."}, "proposal_sha256": "older-draft"}
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author(tasks.TaskRunner):
        def __init__(self):
            self.previous = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if kwargs.get("receipt_only"):
                assert not verify(valid)
                return sealed if "Bind preconditions" in prompt else None
            if kwargs.get("proposal_only"):
                assert not verify(draft["answer"])
                return draft
            raise tasks.CheckpointImportMiss(task)

    assert design.design_operation(Author(), bundle, {}, operation) == sealed


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "FUTURE"])
def test_swe3_contract_feedback_explains_mixed_identifier_findings(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Mode_Configure"
    selector = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    aliases = [f"USE_{family}_REGISTER_CALLBACKS", f"HAL_{family}_STATE_", f"HAL_{family}_Configure", "Unknown_Callback"]
    code = f"""void {operation}(HandleTypeDef *handle) {{
#if {selector} == 1
    ConfigureCallback(handle);
#endif
    handle->State = HAL_{family}_STATE_READY;
    handle->State = HAL_{family}_STATE_BUSY;
}}"""
    signature = {"params": [{"type": "HandleTypeDef *"}]}
    issues = [f"SWE3_VENDOR_IDENTIFIER:{name}:use the exact sealed C or architecture identifier" for name in aliases]
    assert not design.contract_identifier_replacements(operation, signature, code, issues)
    hints = [design.contract_identifier_hint(operation, signature, code, name, issue, {})
             for name, issue in zip(aliases, issues)]
    assert hints[0] == f"use the exact delivered identifier {selector}"
    assert hints[1].endswith(f"HAL_{family}_STATE_BUSY, HAL_{family}_STATE_READY.")
    assert hints[2].startswith(f"use {operation} for references to this operation's own behavior.")
    assert hints[3] is None
    assert design.contract_identifier_hint(operation, signature, code, aliases[3], issues[3],
                                           {aliases[3].casefold(): "VerifiedSibling"}).startswith(
        "refer to the verified sibling operation VerifiedSibling")


def test_swe3_bound_contract_receipt_completes_its_original_scoped_recovery(tmp_path):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks
    from forge_factory.lrtx.swe3_task_recovery import DeferredDraft, DraftRecovery, summary

    operation = "HAL_FUTURE_Shutdown"
    task = f"design-{operation}"
    actual, typo = "HAL_FUTURE_MspRelease", "HAL_FUTUREMspRelease"
    source = f"void {operation}(HandleTypeDef *handle) {{ {actual}(handle); }}"
    signature = {"params": [{"type": "HandleTypeDef *"}]}
    issue = f"SWE3_VENDOR_IDENTIFIER:{typo}:use the exact delivered identifier {actual}"
    order = {"order_sha256": "a" * 64, "work_order": "WO-TEST"}
    key = "b" * 64
    answer = {"behavior": f"Call {typo} and leave the device disabled."}
    raw = {"key": key, "task": task, "role": "swe3-author", "answer": answer}
    draft = {**raw, "proposal_sha256": tasks.identity(raw)}
    tasks.save(tmp_path / "unverified-tasks" / task / (key + ".json"), draft)
    recovery = DraftRecovery(tmp_path, order)

    class Author:
        run = tmp_path
        draft_recovery = recovery

        def perform(self, role, name, instructions, sources, schema, verify, **options):
            assert role == "author" and not (self.run / "tasks" / task / (key + ".json")).exists()
            if options.get("proposal_only"):
                assert name == task and not verify(answer)
                return draft
            assert name == "bind-contract-identifiers-" + operation
            confirmed = {"symbols": {typo: actual}}
            assert not verify(confirmed)
            return {"answer": confirmed, "receipt_sha256": "author-identifier-confirmation"}

    with recovery.scoped("detailed_design", "SWU-HAL-01", operation):
        with pytest.raises(DeferredDraft):
            recovery.defer(task, key, draft["proposal_sha256"], [issue], None)
        assert summary(tmp_path, order)[0]["state"] == "REQUESTED"
        receipt = design.recover_contract_identifiers(
            Author(), task, operation, signature, source, "Repair the retained contract", [], design.DESIGN,
            lambda fields: [issue] if typo in fields["behavior"] else [], [],
        )
    assert receipt["answer"] == {"behavior": answer["behavior"].replace(typo, actual)}
    assert tasks.checked_receipt(tmp_path / "tasks" / task / (key + ".json"), key) == receipt
    assert summary(tmp_path, order)[0]["state"] == "RECOVERED"


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_closed_contract_case_repair_retains_prior_author_receipt(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    op = f"HAL_{family}_Configure"
    task = f"design-{op}"
    selector = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    predicate = f"IS_{family}_INSTANCE"
    case = {selector.replace("_HAL_", "_hal_"): selector, predicate.replace("IS_", "Is_"): predicate}
    aliases = list(case)
    signature = {"name": op, "params": []}
    source = f"void {op}(void) {{\n#if {selector}\n    CHECK({predicate}(instance));\n#endif\n}}"
    original = {"behavior": f"Under {aliases[0]} evaluate {aliases[1]}.", "notes": "No unrelated changes."}
    schema = tasks.obj(behavior=tasks.TEXT, notes=tasks.TEXT)
    runner = object.__new__(tasks.TaskRunner)
    runner.run = tmp_path / "initial"
    runner.ws, runner.previous = tmp_path, None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"author": "fixture"}, {}
    monkeypatch.setattr(tasks.structured, "packet", lambda **kw: {
        "input_hash": kw["task"], "accounting": {"estimated_prompt_tokens": 15},
    })
    calls = []

    def model(packet, **_):
        task_name = packet["input_hash"]
        calls.append(task_name)
        answer = original if task_name == task else {"symbols": case}
        return {"doc": answer, "errors": []}

    monkeypatch.setattr(tasks.structured, "call", model)
    old = runner.perform("author", task, "Describe the operation.", [], schema, lambda _: [])
    predecessor = runner.run
    saved = predecessor / "tasks" / task / (old["key"] + ".json")
    (predecessor / "unverified-tasks" / task / saved.name).unlink()
    runner.run, runner.previous = tmp_path / "successor", predecessor
    monkeypatch.setattr(tasks, "previous_orders", lambda current, previous: (current, previous))

    def verify(doc):
        return design.source_constant_case_issues({"text": source}, doc["behavior"])

    with tasks.importing_checkpoints(), pytest.raises(tasks.CheckpointImportMiss):
        design.recover_contract_identifiers(
            runner, task, op, signature, source, "Describe the operation.", [], schema, verify, [],
        )
    assert calls == [task] and not (runner.run / "tasks").exists()
    corrected = design.recover_contract_identifiers(
        runner, task, op, signature, source, "Describe the operation.", [], schema, verify, [],
    )
    assert calls == [task, f"bind-contract-identifiers-{op}"]
    assert corrected["answer"] == {**original, "behavior": f"Under {selector} evaluate {predicate}."}
    assert corrected["prior_contract_receipt"] == old["receipt_sha256"]
    assert tasks.checked_receipt(saved, old["key"]) == old
    assert tasks.checked_receipt(runner.run / "tasks" / task / saved.name, old["key"]) == corrected


@pytest.mark.parametrize("namespace", ["HAL", "SPI_STATUS", "FUTURE_STATUS"])
def test_swe3_does_not_read_a_negative_return_clause_as_a_guarantee(namespace):
    from forge_factory.lrtx import swe3_design as design

    okay, error, busy = (f"{namespace}_{status}" for status in ("OK", "ERROR", "BUSY"))
    code = f"Status start(void) {{ if (invalid()) return {error}; return {okay}; }}"
    negative = f"The function shall leave the state unchanged and neither acquire __HAL_LOCK nor return {busy}."
    item = {"statement": negative, "oracle": f"Observe the result on both {okay} and {error} paths."}
    expect = f"SWE3_USPEC_UNSUPPORTED_RETURN:{busy}:"
    assert not design.uspec_return_claim_issues(code, item)
    assert not design.uspec_return_claim_issues(f"Status start(void) {{ return {okay}; }}", item)
    positive = {**item, "statement": f"The function shall leave the state unchanged and return {busy}."}
    assert design.uspec_return_claim_issues(code, positive)[0].startswith(expect)
    conflicting = {**item, "oracle": f"When the input is invalid, the function returns {busy}."}
    assert design.uspec_return_claim_issues(code, conflicting)[0].startswith(expect)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_rejects_transport_delimiters_after_a_complete_response(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_GetState"
    response = f"The {op} function shall return the state member"
    original = {"statement": response + ".", "requirements": [], "authority": f"driver.c#{op}:L1-L5.",
                "oracle": "Return the observed state from a valid object."}
    for suffix in ("}]}```<tool_call>{.", "}} ``` <function_call> {", "}}```json{"):
        malformed = {**original, "statement": response + suffix}
        assert any(issue.startswith("SWE3_USPEC_RESPONSE_DELIMITER:1:")
                   for issue in design.specification_issues(op, set(), {"items": [malformed]}))
        assert design.SPECIFICATION_RESPONSE_DELIMITER.sub("", malformed["statement"]) == response
    assert not design.specification_issues(op, set(), {"items": [original]})
    literal = {**original, "statement": f"The {op} function shall preserve the struct literal `{{.state = READY}}`."}
    assert not any(issue.startswith("SWE3_USPEC_RESPONSE_DELIMITER:")
                   for issue in design.specification_issues(op, set(), {"items": [literal]}))


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_rejects_a_normative_invalid_memory_dereference(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_GetState"
    item = {
        "statement": f"If handle is NULL or is outside its supported domain, then the {op} function shall perform an "
                     "unvalidated dereference without returning a defined state.",
        "oracle": "Passing NULL dereferences invalid memory instead of returning a defined state.",
    }
    assert design.unsupported_pointer_obligation_issues(item)[0].startswith("SWE3_USPEC_UNDEFINED_POINTER_OBLIGATION:")
    supported = {
        "statement": f"If the handle refers to a valid object, then the {op} function shall return its stored state.",
        "oracle": "Read the stored state, call with a valid handle and compare the value.",
    }
    assert not design.unsupported_pointer_obligation_issues(supported)
    guarded = {**item, "statement": f"If handle is NULL, then the {op} function shall return HAL_ERROR."}
    assert not design.unsupported_pointer_obligation_issues(guarded)


@pytest.mark.parametrize("module,field", [("TIM", "TIMx_CR1 CEN"), ("SPI", "SPI_CR1 SPE"), ("FutureDriver", "control->MODE")])
def test_swe3_when_clause_cannot_assume_the_assignment_of_its_own_call(module, field):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{module}_Start"
    action = f"the {operation} function shall set {field} to 1 after validating the input."
    suspect = f"When {field} has been set to 1 by this call, {action}"
    assert design.repeated_call_effect_issues(suspect)[0].startswith(f"SWE3_USPEC_CIRCULAR_TRIGGER:{field}:")
    for precondition in (
        f"the input is valid and {field} is 0",
        f"{field} has been set to 1 by an earlier call",
        f"the trace cannot show that {field} has been set to 1 by this call",
        f"{field} has been set to 1 by this call or the device remains disabled",
        f"OTHER_STATE has been set to 1 by this call",
        f"{field} has been set to 0 by this call",
    ):
        assert not design.repeated_call_effect_issues(f"When {precondition}, {action}")


@pytest.mark.parametrize("operation,register,bit", [
    ("HAL_TIM_Start", "TIMx_CR1", "CEN"), ("HAL_SPI_Start", "SPI_CR1", "SPE"),
    ("FutureDriver_Start", "control->DEV_CFG", "ENABLE"),
])
def test_swe3_uspec_oracle_cannot_expect_a_change_in_a_preserved_register(operation, register, bit):
    from forge_factory.lrtx import swe3_design as design

    statement = (
        f"When the input is invalid, the {operation} function shall return DRIVER_ERROR and leave "
        f"the handle state, OTHER_REG and {register} unchanged."
    )
    broken = f"Call the operation with invalid input; assert the return is DRIVER_ERROR and {register} {bit} changed from its pre-call value."
    issue, = design.preserved_register_oracle_issues({"statement": statement, "oracle": broken})
    assert issue.startswith(f"SWE3_USPEC_ORACLE_CHANGE_CONTRADICTION:{register} {bit}:")
    for oracle in (
        f"Assert that {register} {bit} did not change from its pre-call value.",
        f"Assert no {register} {bit} changed from its pre-call value.",
        f"Verify whether {register} {bit} changed from its pre-call value in the diagnostic capture.",
        f"Confirm SOME_OTHER_REG {bit} changed from its pre-call value.",
    ):
        assert not design.preserved_register_oracle_issues({"statement": statement, "oracle": oracle})


@pytest.mark.parametrize("family", ["TIM", "SPI", "FutureDriver"])
@pytest.mark.parametrize("separator", [" ", ""])
def test_swe3_source_revision_with_bare_locator_still_requires_the_exact_symbol(family, separator):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Start"
    previous = f"HAL_{family}_Init"
    helper = f"HAL_{family}_Dispatch"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": "Status start(void) { return HAL_OK; }",
            "support": [{"path": "software/driver.c", "locator": f"{helper}:L80-L88", "text": "Status dispatch(void);"}]}
    item = {"authority": f"Architecture decision SC_UNIT_04; delivered C revision{separator}{previous}:L50-L60."}
    bad, = design.specification_authority_issues({}, op, item, code)
    assert bad.startswith(f"SWE3_USPEC_AUTHORITY_UNRESOLVED:{previous}:L50-L60 ")
    assert f"software/driver.c#{op}:L50-L60" in bad
    valid = {"authority": f"Delivered C revision {op}:L50-L58. See C source {helper}:L80-L88."}
    assert not design.specification_authority_issues({}, op, valid, code)
    unrelated = {"authority": f"Architecture decision {previous}:L50-L60."}
    assert not design.authority_issues(unrelated, code)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE"])
def test_swe3_malformed_api_reference_binds_only_an_unambiguous_delivered_operation(tmp_path, family):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Start"
    expected = f"HAL_{family}_Init"
    missing_separator = f"hal{family}_Init"
    wrong_case = f"hal_{family}_Init"
    path = tmp_path / "driver.c"
    path.write_text(f"void {op}(void) {{}}\nvoid {expected}(void) {{}}\n")
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": path.name, "sha256": sha256_file(path)}]},
              "functions": {op: {}, expected: {}}}
    for alias in (missing_separator, wrong_case):
        issues = design.vendor_identifier_issues(bundle, op, {"condition": f"{alias} completed successfully."})
        assert issues == [f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {expected}"]
    ambiguous = {**bundle, "functions": {**bundle["functions"], f"HAL_{family}_I_nit": {}}}
    assert not any("use the exact delivered identifier" in issue for issue in
                   design.vendor_identifier_issues(ambiguous, op, {"condition": missing_separator}))
    with path.open("a") as out:
        out.write(f"void {missing_separator}(void) {{}}\n")
    bundle["delivery"]["files"][0]["sha256"] = sha256_file(path)
    assert not design.vendor_identifier_issues(bundle, op, {"condition": missing_separator})


def test_retained_assertion_repair_specifies_the_approved_build_before_authoring(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_design as design, swe3_phase as phase

    op = "HAL_FutureDriver_Start"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60",
            "text": "Status start(Handle *ptr) { assert_param(valid(ptr)); return HAL_OK; }"}
    original = {"statement": f"When USE_FULL_ASSERT is enabled, the {op} function shall call assert_failed.",
                "oracle": "Observe the optional assertion hook.", "requirements": ["SWR-003"],
                "authority": f"{code['path']}#{code['locator']}"}
    fixed = {"form": "when", "condition": "the approved build receives a supported instance",
             "response": "leave the assertion predicate unevaluated",
             "oracle": "Inspect the approved preprocessing result for an empty assertion expansion.",
             "requirements": ["SWR-003"], "authority": original["authority"]}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {
        "direct": [{"id": "SWR-003"}], "code": code, "assertions": {"assert_param_effect": "NO_OP"},
    })
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and task == f"amend-retained-uspec-{op}-1"
            assert "only the approved build in each normative item" in prompt
            assert "approved preprocessed implementation" in prompt
            answer = {"items": [fixed]}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "assertion-scope-repair"}

    earlier = {"task": f"spec-{op}", "receipt_sha256": "earlier-role-receipt"}
    plan = (earlier, [original], {0: ["SWE3_USPEC_ASSERTION_BUILD_SCOPE:use the approved build"]})
    result = phase.repair_retained_specifications(tmp_path, Author(), {}, {}, op, {"answer": {}}, plan)
    assert result["answer"]["items"] == [design.spec_item(op, fixed, code)]


@pytest.mark.parametrize("family", ["Counter", "Serial", "Converter"])
def test_retained_amendment_reports_syntax_and_independent_source_findings_together(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_phase as phase

    op = f"HAL_{family}_Reset"
    code = {"path": "software/driver.c", "locator": f"{op}:L50-L60", "text": f"Status {op}(void) {{ return HAL_OK; }}"}
    correct = {"form": "when", "condition": "the caller completes reset", "response": "return HAL_OK",
               "oracle": "Observe HAL_OK.", "requirements": ["SWR-003"], "authority": f"{code['path']}#{code['locator']}"}
    prior = design.spec_item(op, {**correct, "oracle": "Observe HAL_BUSY."}, code)
    sibling = design.spec_item(op, {**correct, "condition": "the caller resets the supported instance"}, code)
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}], "code": code})
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and task == f"amend-retained-uspec-{op}-1"
            bad_form = {**correct, "form": "complex", "condition": "When reset starts, if the caller is ready,"}
            bad_return = {**correct, "response": "return HAL_BUSY", "oracle": "Observe HAL_BUSY."}
            findings = verify({"items": [bad_form, bad_return]})
            assert any(row.startswith("SWE3_USPEC_FORM:") and row.endswith("Returned item 1.") for row in findings)
            assert any(row.startswith("SWE3_USPEC_UNSUPPORTED_RETURN:HAL_BUSY") and row.endswith("Returned item 2.")
                       for row in findings)
            reply = {"items": [correct]}
            assert not verify(reply)
            return {"answer": reply, "receipt_sha256": "exact-amendment"}

    prior_receipt = {"task": f"spec-{op}", "receipt_sha256": "earlier-role-receipt"}
    plan = (prior_receipt, [prior, sibling], {0: ["SWE3_USPEC_UNSUPPORTED_RETURN:HAL_BUSY"]})
    result = phase.repair_retained_specifications(tmp_path, Author(), {}, {}, op, {"answer": {}}, plan)
    assert result["answer"]["items"] == [design.spec_item(op, correct, code), sibling]


def test_specification_repairs_only_compound_row_and_seals_each_oracle(tmp_path, monkeypatch):
    from forge_factory.lrtx import structured
    from forge_factory.lrtx import swe3_design as design
    from forge_factory.lrtx import swe3_tasks as tasks

    op = "HAL_TIM_Base_DeInit"
    valid = {
        "form": "when",
        "condition": "when the driver exits",
        "response": "the " + op + " function shall return HAL_OK.",
        "oracle": "Read the returned status.",
        "requirements": ["SWR-003"],
        "authority": "reviewed fixture",
    }
    compound = {**valid, "response": "write HAL_TIM_STATE_BUSY and shall clear CEN", "oracle": "Observe the state and CR1."}
    repaired = [
        {**valid, "response": "write HAL_TIM_STATE_BUSY", "oracle": "Read State."},
        {**valid, "response": "clear CEN", "oracle": "Read CR1.CEN."},
    ]
    calls = []

    class Role:
        run = tmp_path

        def perform(self, role, task, instruction, sources, schema, verify, **kwargs):
            calls.append(task)
            answer = {"items": [valid, compound] if len(calls) == 1 else repaired}
            if len(calls) == 2:
                scope = next(x["text"] for x in sources if x["path"] == "item-to-correct")
                assert "write HAL_TIM_STATE_BUSY and shall clear CEN" in scope
                assert "Read the returned status" not in scope
                assert verify({"items": [compound]})
            assert role == "author" and not structured.validate(answer, schema) and not verify(answer)
            body = {"task": task, "key": tasks.identity(task), "answer": answer}
            return {**body, "receipt_sha256": tasks.identity(body)}

    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-003"}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    output = design.spec_operation(Role(), {}, {}, op, {"answer": {}})
    assert len(calls) == 2 and len(output["correction_receipts"]) == 1
    result = output["answer"]["items"]
    assert result[0] == design.spec_item(op, valid)
    assert [row["oracle"] for row in result] == ["Read the returned status.", "Read State.", "Read CR1.CEN."]
    assert not design.specification_issues(op, {"SWR-003"}, {"items": result})
    assert tasks.checked_receipt(tmp_path / "tasks" / ("spec-" + op) / (output["key"] + ".json"), output["key"]) == output


def test_pilot_cannot_accept_a_whole_module_and_plan_rejects_the_wrong_provider(tmp_path):
    from forge_factory.lrtx.swe3_order import STAGES, graph, selected_units

    groups = sources.group_inventory(
        {
            "scenarios": [
                {"component": "HAL_TIM", "element": "SC_TIM_10", "operation": "A"},
                {"component": "LL_TIM", "element": "SC_TIM_11", "operation": "B"},
                {"component": "LL_TIM", "element": "SC_TIM_11", "operation": "C"},
            ]
        }
    )
    assert sum(len(u["operations"]) for u in selected_units(groups, ["A", "B"])) == 2
    with pytest.raises(ValueError):
        selected_units(groups, ["A", "unavailable"])
    dot, nodes = graph(tmp_path, "profile")
    assert tuple(nodes) == STAGES
    assert "detailed_design -> specification" in dot and "specification -> construction" in dot
    assert list(graph(tmp_path, "profile", through="intake")[1]) == ["intake"]


def test_receipt_reuse_requires_the_same_task_inputs_and_untampered_answer(tmp_path):
    from forge_factory.lrtx.swe2_acceptance import identity
    from forge_factory.lrtx.swe3_tasks import checked_receipt, save

    path = tmp_path / "unit.json"
    rec = {"key": "A", "answer": {"decision": "REWORK"}}
    save(path, {**rec, "receipt_sha256": identity(rec)})
    assert checked_receipt(path, "A")["answer"]["decision"] == "REWORK"
    assert checked_receipt(path, "B") is None
    save(path, {**rec, "answer": {"decision": "PASS"}, "receipt_sha256": identity(rec)})
    with pytest.raises(ValueError, match="RECEIPT_CHANGED"):
        checked_receipt(path, "A")


def test_fabro_failed_stage_keeps_its_gap_and_cannot_run_a_successor(tmp_path):
    from forge_factory.lrtx.swe3_order import NATIVE_BATCH_STAGES, STAGES, graph

    dot, _ = graph(tmp_path, "local")
    for pos, stage in enumerate(STAGES):
        declaration = next(line for line in dot.splitlines() if line.startswith(f"  {stage} ["))
        assert "goal_gate=true" in declaration
        if pos + 1 < len(STAGES):
            completed = "outcome=succeeded"
            if stage in NATIVE_BATCH_STAGES:
                completed += " && context.swe3_pending=false"
                assert f'  {stage} -> {stage} [condition="outcome=succeeded && context.swe3_pending=true"]' in dot
                assert 'output_schema="routing"' in declaration
            assert f'  {stage} -> {STAGES[pos + 1]} [condition="{completed}"]' in dot
            assert f"  {stage} -> exit\n" in dot


def test_author_plantuml_lines_have_safe_envelope_and_specific_repair_feedback():
    from forge_factory.lrtx.swe3_design import diagram_source

    assert diagram_source({"lines": ["class Handle", "class Timer", "Handle --> Timer"]}) == (
        "@startuml\nclass Handle\nclass Timer\nHandle --> Timer\n@enduml\n"
    )
    assert diagram_source({"plantuml": "@startuml\nA -> B\n@enduml"}) == "@startuml\nA -> B\n@enduml"
    with pytest.raises(ValueError, match=r"LINE_2.*include"):
        diagram_source({"lines": ["class Timer", "!include another.puml"]})
    with pytest.raises(ValueError, match="LINE_1"):
        diagram_source({"lines": ["```plantuml", "class Timer"]})


def test_accessed_register_with_no_manual_probe_cannot_pass_even_when_recorded(tmp_path, monkeypatch):
    from forge_factory.brownfield import checks
    from forge_factory.lrtx.swe3_tasks import save

    finding = "REGISTER_NOT_IN_RM:TIM_CR1"
    monkeypatch.setitem(
        checks.RUN,
        "delivered_register_definitions",
        lambda ws, m: {"build": "NOT_RUN", "registers": ["CR1"], "probes": 0, "findings": [finding]},
    )
    save(tmp_path / checks.FINDINGS, {"code_checks": {"findings": [finding]}})
    result = checks.item(tmp_path, "delivered_register_definitions")
    assert result["verdict"] == "FAIL"
    assert "ACCESSED_REGISTER_HAS_NO_COMPILED_PROBE" in result["major_findings"]


def test_sealed_manual_sections_feed_the_existing_register_parser(tmp_path):
    import json

    from forge_factory.inspection import regmap

    man = tmp_path / ".forge-run/manifest.json"
    man.parent.mkdir()
    man.write_text(json.dumps({"peripheral": "tim"}))
    refs = {
        "inputs/RM0486-rev4-ch54.md": b"#### 54.5.1 TIMx control register 1 (TIMx_CR1)(x = 2 to 5)\nAddress offset: 0x000\nBit 0 CEN: Counter enable\n"
    }
    for path, content in sources.manual_sections(refs).items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    assert regmap.rm_registers(tmp_path)["TIM_CR1"]["fields"]["CEN"] == (0, 0)


def test_grouped_disposition_requires_real_full_scope_and_strict_threshold(tmp_path):
    from forge_factory.lrtx import swe3_disposition as gate
    from forge_factory.lrtx.swe3_handoff import review_profile

    criteria = review_profile()
    full = {"pilot_operations": [], "scope_count": 228, "total_operations": 228, "through": "handoff"}
    evidence = {"total": 100, "passed": 100, "findings": [], "holds": [], "inspection_sha256": "independent"}
    assert gate.disposition(tmp_path, full, criteria, evidence, None)[:2] == ("PASS", "REVIEW_CANDIDATE")
    pilot = {**full, "pilot_operations": ["A", "B"], "scope_count": 2}
    assert gate.disposition(tmp_path, pilot, criteria, evidence, None)[:2] == ("QUALIFICATION_COMPLETE", "QUALIFICATION_EVIDENCE")
    stop = {"reason_code": "NO_VERIFIED_PROGRESS", "inspection_sha256": "independent", "completed": 3, "limit": 3}
    gaps = {**evidence, "passed": 90, "findings": [{"finding_id": "presentation"}]}
    assert gate.disposition(tmp_path, full, criteria, gaps, stop)[:2] == ("HOLD", "BLOCKED")
    gaps["passed"] = 91
    assert gate.disposition(tmp_path, full, criteria, gaps, stop)[:2] == ("PASS_WITH_OPEN_FINDINGS", "REVIEW_CANDIDATE")
    assert gate.disposition(tmp_path, full, criteria, {**gaps, "holds": ["ISO-evidence"]}, stop)[:2] == ("HOLD", "BLOCKED")


def test_pilot_defers_only_assumptions_with_resolvable_out_of_scope_allocations():
    from forge_factory.lrtx.swe3_review import inherited_review_scope

    requirements = {
        "SWR-001": {"operations": ["HAL_TIM_Base_Init"]},
        "SWR-002": {"operations": ["LL_TIM_SetEncoderMode"]},
    }
    origins = {
        assumption: {"downstream_impact": {"requirements": refs}}
        for assumption, refs in {"active": ["SWR-001"], "later": ["SWR-002"], "mixed": ["SWR-002", "unknown"]}.items()
    }
    assumptions = [{"id": name, "scope": "whole_architecture"} for name in [*origins, "unmapped"]]
    bundle = {
        "requirements": requirements,
        "handoff": {
            "source": {"assumption_sources": origins},
            "design": {
                "upstream_assumptions": assumptions,
                "scenarios": [{"operation": operation} for row in requirements.values() for operation in row["operations"]],
            },
        },
    }
    rows = inherited_review_scope({"pilot_operations": ["HAL_TIM_Base_Init"]}, bundle)
    assert [row["assumption"] for row in rows] == assumptions
    assert [row["applicability"] for row in rows] == [
        "INDEPENDENT_REVIEW_REQUIRED", "RETAIN_FOR_FULL_MODULE", "INDEPENDENT_REVIEW_REQUIRED", "INDEPENDENT_REVIEW_REQUIRED",
    ]
    assert rows[1]["original_finding"] == origins["later"] and rows[1]["affected_operations"] == ["LL_TIM_SetEncoderMode"]
    assert all(
        row["applicability"] == "INDEPENDENT_REVIEW_REQUIRED"
        for row in inherited_review_scope({"pilot_operations": []}, bundle)
    )


def test_full_unit_inspection_keeps_global_and_unresolved_assumptions():
    from forge_factory.lrtx.swe3_review import unit_assumptions

    def row(name, scope, operations):
        return {"assumption": {"id": name, "scope": scope, "revalidation": "Check the inherited constraint."},
                "affected_operations": operations}

    active = row("unit", "HAL_TIM", ["HAL_TIM_Base_Init"])
    elsewhere = row("other-unit", "LL_TIM", ["LL_TIM_SetEncoderMode"])
    cross = row("global", "whole_architecture", ["LL_TIM_SetEncoderMode"])
    unresolved = row("unmapped", "LL_TIM", [])
    unknown_scope = row("unrecognized-scope", "system", ["LL_TIM_SetEncoderMode"])
    inventory = [active, elsewhere, cross, unresolved, unknown_scope]
    target = {"HAL_TIM_Base_Init"}
    assert unit_assumptions(inventory, target, {"HAL_TIM", "LL_TIM"}) == [
        r["assumption"] for r in (active, cross, unresolved, unknown_scope)
    ]
    assert len(inventory) == 5


def test_swe3_review_command_preserves_flags_and_results_but_ignores_build_scratch_names():
    from forge_factory.lrtx.swe3_review import review_tool_facts

    def evidence(scratch, defines):
        return {
            "build": {"status": "PASS", "exit_code": 0, "log_sha256": "sealed-compiler-log",
                      "command": ["arm-none-eabi-gcc", "-mcpu=cortex-m55", f"-I{scratch}/inputs/vendor/include",
                                  f"-I{scratch}/software/hal", "-I/opt/shared/include", f"-D{defines}"]},
            "source_files": {"software/hal/stm32n6xx_hal_tim.c": "sealed-delivery"},
        }

    first = evidence("/tmp/forge-bf-build-ab123cd_", "STM32N657xx")
    second = evidence("/var/tmp/forge-bf-build-55wqkm7x", "STM32N657xx")
    measured = review_tool_facts(first, "build")
    assert measured == review_tool_facts(second, "build")
    assert measured != review_tool_facts(evidence("/tmp/forge-bf-build-55wqkm7x", "OTHER_VARIANT"), "build")
    assert measured["build"]["command"][2:] == [
        "-I<delivery>/inputs/vendor/include", "-I<delivery>/software/hal", "-I/opt/shared/include", "-DSTM32N657xx",
    ]
    assert measured["build"]["log_sha256"] == first["build"]["log_sha256"]
    assert first["build"]["command"][2].startswith("-I/tmp/")


def test_swe3_method_progress_reports_each_verified_batch_without_counting_a_revision_twice():
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks

    checks = [(f"design-{i}", "Check design evidence") for i in range(10)]
    checks.append(("implementation", "Check delivered code"))
    evidence = tasks.source("design", "Sealed evidence of a source-bound obligation.")
    decision = tasks.source("author-decision", "Independently review this documented method decision.")
    reports = []

    class Inspector:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            revised = any("author-decision" in source["text"] for source in sources)
            rows = {key: {"status": "JUSTIFIED" if revised else "PASS", "reference": "E01",
                          "quotation": "Sealed evidence of a source-bound obligation.", "evaluation": "Evidence assessed.",
                          "classification": "NONE", "work_product": "NONE", "action": "", "target": ""}
                    for key in schema["properties"]}
            assert role == "inspector" and not verify(rows)
            return {"answer": rows, "receipt_sha256": task, "task": task}

    final = review.inspect_unit_methods(Inspector(), "methods", checks, [evidence], {"implementation"}, evidence,
                                       decisions={"design-0": decision}, on_batch=reports.append)
    assert [len(rows) for rows in reports] == [8, 10, 10, 11]
    assert reports[1]["design-0"]["status"] == "PASS"
    assert final["design-0"]["status"] == "JUSTIFIED"
    assert reports[-1] == final


@pytest.mark.parametrize("module, operation", [("tim", "LL_TIM_EnableCounter"), ("spi", "LL_SPI_Enable")])
def test_swe3_independently_reviews_a_prior_naming_disposition_for_exact_vendor_evidence(tmp_path, module, operation):
    import json

    import yaml

    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks, swe3_verification as verification

    path = f"software/ll/{module}.h"
    source = tmp_path / "release" / f"{module}.h"
    source.parent.mkdir()
    source.write_text(f"void {operation}(int *Device) {{ (void) Device; }}\n")
    digest = sha256_file(source)
    example = f"approved-{module}"
    spec = tmp_path / "examples" / example / "workorder.json"
    spec.parent.mkdir(parents=True)
    reference = {"delivery": {"origin": "Released vendor code", "code_mode": "FROZEN", "source": str(source.parent),
                              "files": [{"from": source.name, "to": path}], "scope": {"functions": [operation]}}}
    spec.write_text(json.dumps(reference))
    policy_path = tmp_path / "config/factory/verification-dispositions.yaml"
    policy_path.parent.mkdir(parents=True)
    approval = {"id": "OD-APPROVED", "disposition": "ACCEPTED_VENDOR_NAMING_STYLE", "approved_by": "Engineering Owner",
                "approved_at": "2026-10-25", "reference": "Signed engineering decision", "examples": [example],
                "delivered_finding_regex": r"^GUIDELINE:GL-ARG-01:software/ll/\w+\.h:\d+$",
                "limitation": "Accept the naming deviation in this unchanged vendor operation."}
    policy_path.write_text(yaml.safe_dump({"dispositions": [approval]}))
    bundle = {"delivery": {"files": [{"role": "delivered_code", "origin": "Released vendor code",
                                     "sha256": digest, "path": path}]}}
    signal = {"rule": "GL-ARG-01", "file": path, "line": 1, "detail": f"{operation}: parameter Device not lower case"}

    def prior(signals, scope, digest):
        return verification.prior_naming_dispositions(bundle, signals, scope, {path: digest}, repo=tmp_path)

    approved = prior([signal], {operation}, digest)
    assert len(approved) == 1 and approved[0]["id"] == approval["id"]
    assert approved[0]["source_sha256"] == digest and approved[0]["policy_sha256"] == sha256_file(policy_path)
    assert not prior([signal], {operation}, "modified")
    assert not prior([signal], {"different_operation"}, digest)
    assert not prior([{**signal, "rule": "other-rule"}], {operation}, digest)
    source.write_text("changed vendor baseline")
    assert not prior([signal], {operation}, digest)

    naming = review.VENDOR_NAMING_PROPERTY
    neighboring = "ISO6-8.4.5-B"
    raw = tasks.source("implementation-and-tools", signal["detail"])
    code = tasks.source("sealed-vendor-implementation", "Original declaration and implementation evidence.")
    seen = []

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            keys = list(schema["properties"])
            seen.append(keys)
            assert role == "inspector"
            rows = {key: {"status": "PASS", "reference": "E01", "quotation": signal["detail"],
                          "evaluation": "Engineering review", "classification": "NONE", "work_product": "NONE",
                          "action": "", "target": ""} for key in keys}
            if len(keys) == 2:
                rows[naming].update(status="FINDING", classification="TECHNICAL", work_product="CODE",
                                    action="Resolve the parameter naming lint", target=operation)
            else:
                assert keys == [naming]
                assert any(review.VENDOR_NAMING_EVIDENCE in item["text"] for item in evidence)
                assert any(issue.startswith("SWE3_NAMING_DISPOSITION_EVIDENCE:") for issue in verify(rows))
                rows[naming].update(status="JUSTIFIED", reference="E03", quotation=approval["limitation"])
            assert not verify(rows)
            return {"answer": rows, "receipt_sha256": task, "task": task}

    verdicts = review.inspect_unit_methods(Inspector(), "methods", [(neighboring, "Interfaces"), (naming, "Readability")],
                                           [raw], set(), code, naming_dispositions=approved)
    assert seen == [[neighboring, naming], [naming]]
    assert verdicts[neighboring]["status"] == "PASS" and verdicts[naming]["status"] == "JUSTIFIED"
    assert verdicts[neighboring]["receipt"] != verdicts[naming]["receipt"]


def test_swe3_implementation_methods_reuse_identical_code_review_inputs_after_uspec_rework(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks
    from forge_factory.lrtx.swe3_handoff import review_profile

    iso = review_profile()["asil_b_design_practices"]
    checks = [(row["id"], str(row)) for name in (
        "design_properties", "notations", "implementation", "implementation_properties",
    ) for row in iso[name]]
    implementation = {row["id"] for row in iso["implementation"]}

    def captured(spec, source, decisions=None, *, staged=False, diagram="unchanged PlantUML"):
        requests = {}

        def judge(runner, scope, assigned, evidence, *, first=1, guided=False):
            assert scope == "SWU-HAL-10-methods"
            assert guided
            for key, _ in assigned:
                requests[key] = (first, [(s["path"], s["sha256"]) for s in evidence])
            return {key: {} for key, _ in assigned}

        monkeypatch.setattr(review, "inspect", judge)
        evidence = [
            tasks.source("unit-contracts", "unchanged declarations and call order"),
            tasks.source("unit-specifications", spec),
            tasks.source("rendered-design", diagram),
            tasks.source("implementation-and-tools", "verified tool evidence"),
            tasks.source("unit-IQ", spec),
        ]
        result = review.inspect_unit_methods(None, "SWU-HAL-10-methods", checks, evidence, implementation,
                                             tasks.source("sealed-vendor-implementation", source),
                                             decisions=decisions, staged=staged)
        assert set(result) == {key for key, _ in checks}
        return requests

    before = captured("original specification", "same delivered source")
    after = captured("reworked specification", "same delivered source")
    code_and_design = {"ISO6-8.4.3-B", *(f"ISO6-8.4.5-{key}" for key in "ABCDE")}
    code_and_specs = {f"ISO6-8.4.5-{key}" for key in "FGH"}
    assert {key for key in before if before[key] == after[key]} == implementation | code_and_design
    code_digest = tasks.source("sealed-vendor-implementation", "same delivered source")["sha256"]
    with_code = implementation | code_and_design | code_and_specs
    assert all(("sealed-vendor-implementation", code_digest) in after[key][1] for key in with_code)
    assert all(any(path == "unit-specifications" for path, _ in after[key][1]) for key in code_and_specs)
    edited = captured("reworked specification", "changed source")
    assert all(after[key] != edited[key] for key in with_code)
    target = "ISO6-T06-1F"
    decision = {
        "finding": f"methods/SWU-HAL-10/{target}", "after": "The caller must supply a supported initialized handle.",
        "receipt": "author-method-decision",
    }
    workproducts = tmp_path / "workproducts" / "SWE.3"
    tasks.save(workproducts / "decision_edits.json", [decision, {**decision, "after": "Removed decision."}])
    (workproducts / "detailed_design.md").write_text(decision["after"])
    accepted_evidence, = review.unit_decision_evidence(tmp_path, checks, "SWU-HAL-10", group="methods")
    assert accepted_evidence["author_receipt"] == decision["receipt"]
    source = tasks.source("author-method-decision-for-independent-evaluation", accepted_evidence)
    rescoped = captured("reworked specification", "same delivered source", {target: source})
    assert {key for key in after if after[key] != rescoped[key]} == {target}
    assert rescoped[target][1] == [*after[target][1], (source["path"], source["sha256"])]
    notation = "ISO6-T05-1C"
    original = captured("original specification", "same delivered source", staged=True)
    repaired = captured("reworked specification", "same delivered source", staged=True)
    assert {key for key in original if original[key] == repaired[key]} == implementation | code_and_design | {notation}
    assert ("rendered-design", tasks.source("rendered-design", "unchanged PlantUML")["sha256"]) in repaired[notation][1]
    changed_view = captured("reworked specification", "same delivered source", staged=True, diagram="edited PlantUML")
    assert repaired[notation] != changed_view[notation]


def test_swe3_other_units_keep_the_same_correction_review_inputs():
    from forge_factory.lrtx import swe3_review as review

    original = {"software/ll/tim.h": "sealed-vendor-source"}
    spec = "USPEC-HAL-10-01009"
    previous = {"status": "FINDING", "receipt": "first-review", "evaluation": "Correct the register name"}
    repaired = {"status": "PASS", "receipt": "new-review", "evaluation": "Register name matches the manual"}
    rework = {
        "baseline": "prior-baseline",
        "plan": {"action": "USPEC", "target": spec},
        "finding": {"group": "items", "scope_id": spec, "check": "IQ-03",
                    "finding_id": f"items/{spec}/IQ-03", **previous},
    }

    initial = review.unit_correction_review(None, "SWU-LL-13", {}, {}, "prior-baseline", original)
    other_unit = review.unit_correction_review(rework, "SWU-LL-13", {}, {}, "new-baseline", original)
    assert initial == other_unit
    _, paired = review.unit_correction_review(
        rework, "SWU-HAL-10", {spec: {"IQ-03": repaired}}, {}, "new-baseline", original,
    )
    expected = '"candidate_baseline":"new-baseline"'
    assert paired["path"] == "assigned-local-correction-and-regression-evidence"
    assert expected in paired["text"]
    assert review.unit_correction_review(rework, "SWU-LL-13", {}, {}, "new-baseline", None) is None


def test_swe3_specification_set_reconsiders_only_the_check_with_a_recorded_decision(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks
    from forge_factory.lrtx.swe3_handoff import review_profile

    profile = review_profile()
    unit = {"id": "SWU-HAL-10"}
    bundle = {"manifest": {"target": "TIM2–TIM5"}}
    checks = [(row["id"], row) for row in profile["uspec_quality"]["set"]]
    scoped = "sets/SWU-HAL-10/SQ-05"
    report = tmp_path / "workproducts/SWE.3"
    rationale = "The retained items have distinct trace parents and independent test targets."
    tasks.save(report / "decision_edits.json", [
        {"finding": scoped, "after": rationale, "receipt": "author-decision"},
        {"finding": "sets/SWU-LL-13/SQ-05", "after": rationale, "receipt": "unrelated"},
    ])
    (report / "detailed_design.md").write_text(rationale)
    decisions = review.unit_decision_evidence(tmp_path, checks, unit["id"], group="sets")
    calls = []

    def judge(runner, scope, assigned, evidence, **kwargs):
        assert scope == "SWU-HAL-10-set"
        supplied = {row["path"]: row["text"] for row in evidence}
        calls.append((tuple(key for key, _ in assigned), supplied))
        return {key: {"status": "PASS"} for key, _ in assigned}

    monkeypatch.setattr(review, "inspect", judge)
    found = review.inspect_specification_set(
        None, unit, {}, bundle, profile, guided=True, staged=True, configuration={"document": "reviewed.reqif"},
        decisions=decisions,
    )
    assert set(found) == {key for key, _ in checks}
    assert len(calls) == 3 and calls[-1][0] == ("SQ-05",)
    source = "author-set-decisions-for-independent-evaluation"
    assert source not in calls[0][1] and source not in calls[1][1]
    assert rationale in calls[-1][1][source] and "unrelated" not in calls[-1][1][source]


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_specification_set_surfaces_a_disabled_upstream_assertion(family, monkeypatch):
    from forge_factory.lrtx import swe3_review as review

    operation = f"HAL_{family}_Configure"
    macro = {"path": "vendor_config.h", "locator": "assert_param:L3-L3", "sha256": "1" * 64,
             "text": "#define assert_param(expr) ((void)0U)"}
    source = {"path": "driver.c", "locator": f"{operation}:L10-L14", "sha256": "2" * 64,
              "text": f"void {operation}(int value) {{ assert_param(IS_VALID(value)); }}", "support": [macro]}
    req = {"id": "SWR-010", "statement": f"When called, {operation} shall validate the input, asserting on an invalid parameter."}
    facts = {"assert_param_effect": "NO_OP", "build": {"defines": []}, "definition_conditions": {
        "vendor_config.h#assert_param:L3-L3": [("ifdef", "USE_FULL_ASSERT", "else")],
    }}
    material = {"code": source, "direct": [req], "assertions": facts}
    bundle = {"source": "fixture", "manifest": {"target": family}, "handoff": {"design": {"deviations": []}}}
    unit = {"id": "SWU-HAL-01"}
    items = {operation: {"USPEC-HAL-01-01001": {"requirements": [req["id"]]}}}
    profile = {"uspec_quality": {"set": [{"id": "SQ-06", "property": "Trace consistency"}]}}
    monkeypatch.setattr(review, "operation_sources", lambda actual, op: material if op == operation else None)

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            citation = next(row for row in evidence if row["text"].startswith(review.ASSERTION_REFINEMENT_EVIDENCE + "\n"))
            details, = json.loads(citation["text"].split("\n", 1)[1])
            assert details["selected_definition"] == macro and details["operation"] == operation
            assert details["linked_specifications"] == ["USPEC-HAL-01-01001"]
            assert details["requirement"] == req["id"] and details["statement"] == req["statement"]
            verdict = {"status": "PASS", "classification": "NONE", "work_product": "NONE", "action": "", "target": "",
                       "evaluation": "The operation documents the compiled implementation.", "reference": citation["path"],
                       "quotation": macro["text"]}
            assert any(row.startswith("SWE3_REVIEW_ASSERTION_REFINEMENT:") for row in verify({"SQ-06": verdict}))
            verdict.update(status="FINDING", classification="TECHNICAL", work_product="DECISION",
                           target="workproducts/SWE.3/detailed_design.md", action="Resolve SWR-010 for the approved build.")
            assert not verify({"SQ-06": verdict})
            return {"answer": {"SQ-06": verdict}, "receipt_sha256": "inspector-receipt"}

    result = review.inspect_specification_set(Inspector(), unit, items, bundle, profile, guided=False)
    assert result["SQ-06"]["status"] == "FINDING"
    detect = review.upstream_assertion_discrepancies
    assert not detect(bundle, operation, {**material, "assertions": {**facts, "assert_param_effect": "CHECK_SELECTED_DEFINITION"}})
    optional = {**req, "precondition": "the build enables USE_FULL_ASSERT"}
    assert not detect(bundle, operation, {**material, "direct": [optional]})
    unrelated = {"requirement": req["id"], "observed": "The clock defaults to an alternate provider.",
                 "disposition": "Use the documented configuration.", "source": "clock_config.h:L10-L14"}
    bundle["handoff"]["design"]["deviations"] = [unrelated]
    assert detect(bundle, operation, material)
    bundle["handoff"]["design"]["deviations"].append({
        "requirement": req["id"], "observed": "The selected definition is a no-op.",
        "disposition": "The downstream configuration carries an explicit invalid-input boundary.",
        "source": f"{macro['path']}#{macro['locator']}",
    })
    assert not detect(bundle, operation, material)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_uses_the_caller_return_from_the_selected_lock_macro(tmp_path, family):
    from hashlib import sha256
    from forge_factory.lrtx import swe3_design as design, swe3_review as review

    op = f"HAL_{family}_Configure"
    config = "inputs/config.h"
    header = "inputs/common.h"
    macro = "\n".join(("#if (USE_RTOS == 1)", "#error unsupported", "#else", "#define __HAL_LOCK(p) \\",
                      "  do { if ((p)->Lock == HAL_LOCKED) { return HAL_BUSY; } \\",
                      "  else { (p)->Lock = HAL_LOCKED; } } while (0)", "#endif"))
    files = {config: "#define USE_RTOS 0U\n", header: macro}
    delivery = []
    for path, content in files.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        delivery.append({"path": path, "sha256": sha256(content.encode()).hexdigest()})
    code = f"Status {op}(Handle *value) {{\n  __HAL_LOCK(value);\n  return HAL_OK;\n}}"
    bundle = {"source": tmp_path, "delivery": {"files": delivery}, "manifest": {"delivery": {"build": {"defines": []}}},
              "catalog": {op: {"text": code}}}
    evidence = design.lock_return_evidence(bundle, code)
    assert evidence["status"] == "HAL_BUSY" and evidence["guard_value"] == "HAL_LOCKED" and evidence["operand"] == "value"
    assert evidence["path"] == header and evidence["locator"] == "__HAL_LOCK:L4-L6"
    assert evidence["selector"]["path"] == config and evidence["selector"]["locator"] == "USE_RTOS:L1-L1"
    item = {"statement": f"When the incoming handle is locked, {op} shall return HAL_BUSY.",
            "oracle": "Observe HAL_BUSY.", "requirements": []}
    assert not design.uspec_return_claim_issues(code, item, bundle=bundle, operation=op)
    assert design.uspec_return_claim_issues(code, item)
    assert design.uspec_return_claim_issues(code, {**item, "statement": item["statement"].replace("HAL_BUSY", "HAL_ERROR")},
                                           bundle=bundle, operation=op)
    assert design.contract_lock_return_issues({"returned": "The function always returns HAL_OK."}, evidence)
    assert not design.contract_lock_return_issues({"returned": "Returns HAL_BUSY if the handle is locked. Otherwise returns HAL_OK."}, evidence)
    assert not design.contract_lock_return_issues({"returned": "When the handle is unlocked, the function always returns HAL_OK."}, evidence)
    assert "approved-lock-return" in {source["path"] for source in review.specification_item_sources(bundle, op, [], "USPEC-X", item)}
    gated_code = code.replace("  __HAL_LOCK(value);", "#if ENABLE_LOCK\n  __HAL_LOCK(value);\n#endif")
    assert design.lock_return_evidence(bundle, gated_code) is None
    bundle["manifest"]["delivery"]["build"]["defines"] = ["USE_RTOS=1"]
    assert design.lock_return_evidence(bundle, code) is None


def test_swe3_unit_specification_configuration_binds_exact_revision_without_claiming_acceptance(tmp_path):
    from hashlib import sha256
    from forge_factory.inspection.swtrace import UNITS_DIR
    from forge_factory.lrtx.swe3_verification import unit_specification_baselines

    first, second = "SWU-HAL-10", "SWU-LL-13"
    order = {"work_order": "WO-TIM", "units": [{"id": first}, {"id": second}],
             "upstream_order": "WO-ARCH", "input_receipt": "sealed-architecture",
             "roles": {"author": "ornith", "inspector": "qwen"},
             "created_at": "2026-12-11T00:00:00Z", "pilot_operations": []}
    catalog = {"items": {"USPEC-HAL-10-01001": {"unit": first, "statement": "Base initialization"},
                         "USPEC-LL-13-01001": {"unit": second, "statement": "Enable counter"}}}
    docs = tmp_path / UNITS_DIR
    docs.mkdir(parents=True)
    for uid in (first, second):
        (docs / f"{uid}.reqif").write_bytes(uid.encode())
    a = unit_specification_baselines(tmp_path, order, catalog)
    assert a[first]["document_id"] == f"WO-TIM/{first}"
    assert a[first]["document_sha256"] == sha256(first.encode()).hexdigest()
    assert a[first]["status_at_freeze"] == "CANDIDATE_PENDING_INDEPENDENT_DISPOSITION"
    assert a[first]["independent_inspector_model"] == "qwen"
    assert a[first]["disposition_and_open_issues"] == "offline_review.json"
    assert a[first]["handoff_recipients"] == ["release-manager", "swe4-author", "swe4-inspector"]
    (docs / f"{first}.reqif").write_bytes(b"edited document")
    catalog["items"]["USPEC-HAL-10-01001"]["statement"] = "Initialize the prescaler"
    b = unit_specification_baselines(tmp_path, order, catalog)
    assert b[second] == a[second]
    assert b[first]["document_sha256"] != a[first]["document_sha256"]
    assert b[first]["source_specification_revision"] != a[first]["source_specification_revision"]


def test_swe3_activity_rejects_garbled_vendor_constant_before_rendering(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_design as design, tools

    op = "HAL_TIM_Base_DeInit"
    unit = {"id": "SWU-HAL-10", "responsibility": "Time base"}
    member = "htim->DMABurstState"
    exact = "HAL_DMA_BURST_STATE_RESET"
    broken = "HAL_DMA_BUR1:128;CLOCK/NVIC teardown"
    bundle = {"catalog": {op: {"text": f"{member} = {exact};"}, "Another_Unit": {
        "text": f"{member} = HAL_DMA_BUR1;",
    }}}
    rendered = []

    def renderer(plantuml):
        rendered.append(plantuml)
        return b"<svg></svg>"

    monkeypatch.setattr(design, "render_diagram", renderer)
    monkeypatch.setattr(tools, "call", lambda *a, **k: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and task == "view-SWU-HAL-10-activity"
            exact_source = next(row["text"] for row in evidence if row["path"] == "member-assignments-in-delivered-source")
            assert exact in exact_source and "HAL_DMA_BUR1" not in exact_source
            fixed = {"steps": [{"action": f"{member} = {exact}", "guard": "", "on_true": [], "on_false": []}],
                     "rationale": "Tracks reset."}
            damaged = {**fixed, "steps": [{**fixed["steps"][0], "action": f"{member} = {broken}"}]}
            issues = verify(damaged)
            assert issues == [f"SWE3_DIAGRAM_SOURCE_CONSTANT:DMABurstState:HAL_DMA_BUR1:use the exact applicable value from {exact}"]
            assert not rendered
            assert not verify(fixed)
            return {"answer": fixed}

    output = design.design_view(Author(), unit, "activity", {op: {}}, bundle=bundle)
    assert exact in output["answer"]["steps"][0]["action"]
    assert len(rendered) == 1 and exact in rendered[0]


def test_sequence_rejects_source_constant_spelling_before_rendering(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_design as design, tools

    op = "SPI_Enable"
    unit = {"id": "SWU-LL-08", "responsibility": "SPI control"}
    bundle = {"catalog": {op: {"text": "ctl->Mode = SPI_MODE_ACTIVE;"}},
              "functions": {op: {"returns": "void", "params": []}}}
    rendered = []
    monkeypatch.setattr(design, "render_diagram", lambda diagram: rendered.append(diagram) or b"<svg></svg>")
    monkeypatch.setattr(tools, "call", lambda *args, **kwargs: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("declare-"):
                return {"answer": {"participants": [{"name": "Caller", "kind": "actor"},
                                                     {"name": "SPI", "kind": "participant"}]},
                        "receipt_sha256": "declaration"}
            message = {"sender": "Caller", "receiver": "SPI", "kind": "call", "condition": "",
                       "message": "set ctl->Mode = SPI_MODE_ACTVE"}
            assert verify({"messages": [message], "rationale": "Set the delivered mode."}) == [
                "SWE3_DIAGRAM_SOURCE_CONSTANT:Mode:SPI_MODE_ACTVE:use the exact applicable value from SPI_MODE_ACTIVE"
            ]
            assert verify({"messages": [{**message, "message": "Mode = AP_MODE_ACTIVE"}],
                           "rationale": "Set the delivered mode."}) == [
                "SWE3_DIAGRAM_SOURCE_CONSTANT:Mode:AP_MODE_ACTIVE:use the exact applicable value from SPI_MODE_ACTIVE"
            ]
            assert not design.diagram_constant_issues("UnknownMode = AP_MODE_ACTIVE", {"Mode": ["SPI_MODE_ACTIVE"]})
            assert not design.diagram_constant_issues("Mode = AP_MODE_ACTIVE", {"Mode": ["SPI_MODE_ACTIVE", "ALT_MODE_ACTIVE"]})
            assert not rendered
            message["message"] = "set ctl->Mode = SPI_MODE_ACTIVE"
            fixed = {"messages": [message], "rationale": "Set the delivered mode."}
            assert not verify(fixed)
            return {"answer": fixed, "receipt_sha256": "connections"}

    design.design_view(Author(), unit, "sequence", {op: {}}, bundle=bundle)
    assert len(rendered) == 1 and "SPI_MODE_ACTIVE" in rendered[0]


@pytest.mark.parametrize("peripheral", ["TIM", "SPI"])
def test_source_bound_sequence_label_repair_preserves_interactions(tmp_path, monkeypatch, peripheral):
    from forge_factory.lrtx import swe3_design as design, tools

    op = f"{peripheral}_Enable"
    unit = {"id": "SWU-LL-08", "responsibility": "Control"}
    target = unit["id"] + "-sequence"
    typo, exact = f"{peripheral}_MODE_ACTVE", f"{peripheral}_MODE_ACTIVE"
    other_typo, other_exact = f"{peripheral}_MODE_IDEL", f"{peripheral}_MODE_IDLE"
    bundle = {"catalog": {op: {"text": f"ctl->Mode = {exact};\nctl->Mode = {other_exact};"}},
              "functions": {op: {"returns": "void", "params": []}}}
    participants = [{"name": "Caller", "kind": "actor"}, {"name": "Controller", "kind": "participant"}]
    first = {"sender": "Caller", "receiver": "Controller", "kind": "call", "condition": "Input accepted",
             "message": f"Set ctl->Mode = {typo}"}
    second = {**first, "condition": "When released", "message": f"Set ctl->Mode = {other_typo}"}
    untouched = {**first, "message": f"Return using {op}"}
    contents = {"participants": participants, "messages": [first, second, untouched], "rationale": "Tracks the delivered sequence."}
    prior = {"answer": contents, "receipt_sha256": "original-view", "declaration_receipt": "original-participants"}
    action = f"Correct '{typo}' to '{exact}' and '{other_typo}' to '{other_exact}' in the {target} PlantUML message labels."
    rendered = []
    monkeypatch.setattr(design, "render_diagram", lambda diagram: rendered.append(diagram) or b"<svg></svg>")
    monkeypatch.setattr(tools, "call", lambda *args, **kwargs: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and task == f"correct-{target}-labels" and kwargs["repair"] == {"checklist": ["Use exact labels"]}
            answer = {"replacements": {typo: exact, other_typo: other_exact}}
            assert verify({"replacements": {typo: other_exact}})
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": "label-correction"}

    revised = design.design_view(Author(), unit, "sequence", {op: {}}, bundle=bundle,
                                 repair={"checklist": ["Use exact labels"]}, prior_spelling=(prior, action))
    assert revised["answer"] == {**contents, "messages": [
        {**first, "message": first["message"].replace(typo, exact)},
        {**second, "message": second["message"].replace(other_typo, other_exact)}, untouched,
    ]}
    assert revised["declaration_receipt"] == "original-participants" and revised["relationship_receipt"] == "label-correction"
    assert len(rendered) == 1 and all(token in rendered[0] for token in (exact, other_exact))
    constants = design.view_member_constants(bundle, {op: {}})
    assert design.sequence_constant_repair(contents, target, action.replace(other_exact, "OTHER_MODE_IDLE"), constants) is None
    assert design.sequence_constant_repair(contents, target, action + " Remove the callback.", constants) is None
    unsafe = {**contents, "messages": [first, second, {**untouched, "message": f"Return {typo}"}]}
    assert design.sequence_constant_repair(unsafe, target, action, constants) is None


def test_swe3_activity_rejects_split_vendor_api_name_before_rendering(tmp_path, monkeypatch):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design, tools

    op = "HAL_TIM_Base_Init"
    exact = "HAL_TIM_Base_MspInit"
    path = "software/hal/tim.c"
    delivered = tmp_path / "delivered"
    source = delivered / path
    source.parent.mkdir(parents=True)
    source.write_text(f"void {exact}(void) {{}}")
    bundle = {"source": delivered, "delivery": {"files": [{"path": path, "sha256": sha256_file(source)}]},
              "catalog": {op: {"text": "Initialize the timer."}}}
    rendered = []

    def render(text):
        rendered.append(text)
        return b"<svg></svg>"

    monkeypatch.setattr(design, "render_diagram", render)
    monkeypatch.setattr(tools, "call", lambda *args, **kwargs: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            step = {"guard": "", "on_true": [], "on_false": []}
            split = {"steps": [{**step, "action": "Call HAL TIM Base_MspInit"}], "rationale": "Initialize the timer"}
            assert verify(split) == [f"SWE3_DIAGRAM_API_SPELLING:HAL TIM Base_MspInit:use the delivered {exact} identifier"]
            assert not rendered
            fixed = {**split, "steps": [{**step, "action": f"Call {exact} after HAL TIM preparation"}]}
            assert not verify(fixed)
            return {"answer": fixed}

    design.design_view(Author(), {"id": "SWU-HAL-10", "responsibility": "Time base"}, "activity", {op: {}}, bundle=bundle)
    assert len(rendered) == 1


def test_swe3_compare_mode_register_correction_respects_the_sealed_timer_scope(tmp_path):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design, swe3_module, swe3_rework as rework

    rules = swe3_module.rules_for("tim")["register_scope"]
    relative = rules["manual"]
    manual = tmp_path / relative
    manual.parent.mkdir()
    manual.write_text(
        "#### 54.5.7 TIMx capture/compare mode register 1 (TIMx_CCMR1)(x = 2 to 5)\n"
        "#### 54.5.9 TIMx capture/compare mode register 2 (TIMx_CCMR2)(x = 2 to 5)\n"
        "An unrelated sentence mentions the TIMx_CCMR3 register.\n"
    )
    bundle = {"manifest": {"peripheral": "tim"}, "source": tmp_path, "files": {relative: sha256_file(manual)}}
    operation = "HAL_TIM_Base_DeInit"
    authored = {"statement": "The driver shall preserve CMCRRx.", "oracle": "Read back CMCRRx."}
    finding = {"classification": "PRESENTATION",
               "action": "Replace 'CMCRRx' with 'CCMR1/CCMR2/CCMR3' in both the statement and the oracle.",
               "quotation": "The inspector cited CCMR1-3 here."}
    registers = design.register_scope(bundle, operation, rules)
    assert registers == {"CCMR1", "CCMR2"}
    assert rework.terminology_repair(finding, authored, registers=registers) == ("CMCRRx", ["CCMR1/CCMR2"])
    third = {"statement": "Preserve CCMR1-3.", "oracle": "Read TIMx_CCMR1/CCMR2/CCMR3."}
    issues = design.register_scope_issues(bundle, operation, third)
    assert len(issues) == 1 and issues[0].startswith("SWE3_USPEC_REGISTER_SCOPE:CCMR3:")
    accepted = {"statement": "Preserve CCMR1-2.", "oracle": "Read TIMx_CCMR1/CCMR2."}
    assert not design.register_scope_issues(bundle, operation, accepted)


def test_swe3_oracle_uses_registers_from_the_supported_timer_under_test():
    from forge_factory.lrtx import swe3_design as design, swe3_module

    manual = swe3_module.rules_for("tim")["oracle_instances"]["manual"]
    scope = {"manifest": {"peripheral": "tim"}, "files": {manual: "sealed-approval"}}
    operation = "HAL_TIM_Base_DeInit"
    item = {
        "statement": "The driver shall clear TIMx_CR1.CEN.",
        "oracle": "Call on an initialised TIM2 handle with zero in TIM1_CCER, then observe TIM1_CR1.CEN.",
    }
    findings = design.oracle_instance_issues(scope, operation, item)
    assert {issue.split(":")[1] for issue in findings} == {"TIM1_CCER", "TIM1_CR1"}
    fixed = {**item, "oracle": "Call on a TIM2 handle with zero in TIM2_CCER. Observe TIM2_CR1.CEN. Locator: TIM1_CR1."}
    assert not design.oracle_instance_issues(scope, operation, fixed)
    unsupported = {**item, "oracle": "Call on an unsupported TIM1 handle and observe no change in TIM1_CR1."}
    assert not design.oracle_instance_issues(scope, operation, unsupported)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_testability_evidence_keeps_the_existing_operation_contract_receipt(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    operation = f"HAL_{family}_Stop"
    bundle = {"functions": {operation: {"returns": "void", "params": []}},
              "catalog": {operation: {"text": f"void {operation}(void) {{}}"}}}
    sources = [tasks.source("delivered-C", bundle["catalog"][operation]["text"])]
    capability = tasks.source(design.INSTANCE_CAPABILITY_EVIDENCE, {"approved_instances_matching": []})
    monkeypatch.setattr(design, "op_material", lambda *_: [*sources, capability])
    existing = {"answer": {"parameters": []}, "receipt_sha256": "exact-existing-receipt"}

    def author(runner, role, task, prompt, evidence, schema, verify, **kwargs):
        assert role == "author" and task == f"design-{operation}"
        assert kwargs["receipt_only"] and evidence == sources
        return existing

    monkeypatch.setattr(tasks.TaskRunner, "perform", author)
    runner = object.__new__(tasks.TaskRunner)
    assert design.design_operation(runner, bundle, {}, operation) == existing


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_new_capability_evidence_reuses_guided_reviews_for_other_criteria(monkeypatch, family):
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks

    base = tasks.source("delivered-C", f"HAL_{family}_Stop(handle);")
    capability = tasks.source(review.INSTANCE_CAPABILITY_EVIDENCE, {"approved_instances_matching": []})
    digest_evidence = tasks.source("verified-C-fingerprint-scopes", {"delivery": family})
    checks = [(f"IQ-{index:02d}", f"Criterion {index}") for index in range(1, 13)]
    prior = {key: {"receipt": f"prior-{family}-{key}"} for key, _ in checks}
    fresh = []

    def inspect(_runner, _scope, rows, sources, *, receipt_only=False, guided=False, **_kwargs):
        if receipt_only:
            if guided and sources == [base, digest_evidence]:
                assert {key for key, _ in rows} == set(prior)
                return prior.copy()
            return None
        assert guided and capability in sources and len(rows) == 1
        key, _ = rows[0]
        fresh.append(key)
        return {key: {"receipt": f"fresh-{family}-{key}"}}

    monkeypatch.setattr(review, "inspect", inspect)
    result = review.inspect_specification(None, f"USPEC-{family}-01-00001", checks, [base, capability],
                                          digests=digest_evidence, guided=True)
    assert fresh == ["IQ-02", "IQ-06"]
    assert result == {**prior, **{key: {"receipt": f"fresh-{family}-{key}"} for key in fresh}}


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_contract_reuses_valid_receipt_when_related_readback_evidence_expands(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    operation = f"HAL_{family}_Start"
    code = f"void {operation}(Handle *handle) {{ handle->State = BUSY; }}"
    bundle = {"functions": {operation: {"returns": "void", "params": [{"name": "handle", "type": "Handle *"}]}},
              "catalog": {operation: {"text": code}}}
    core = tasks.source("delivered-C", code)
    getter = tasks.source("related-state-getter", f"HAL_{family}_GetState")
    capability = tasks.source(design.INSTANCE_CAPABILITY_EVIDENCE, {"approved_instances_matching": []})
    monkeypatch.setattr(design, "op_material", lambda *_, include_readbacks=True:
                        [core, getter, capability] if include_readbacks else [core, capability])
    monkeypatch.setattr(design, "state_readback_operations", lambda *_: {"state": getter})
    existing = {"answer": {"parameters": []}, "receipt_sha256": "exact-existing-receipt"}

    def author(_runner, role, task, _prompt, sources, _schema, _verify, **kwargs):
        assert role == "author" and task == f"design-{operation}"
        assert kwargs["receipt_only"] and capability not in sources
        if [source["path"] for source in sources] == ["delivered-C", "direct-pointer-writes"]:
            return existing
        return None

    monkeypatch.setattr(tasks.TaskRunner, "perform", author)
    runner = object.__new__(tasks.TaskRunner)
    runner.previous = True
    assert design.design_operation(runner, bundle, {}, operation) == existing


@pytest.mark.parametrize("module", ["TIM", "SPI"])
def test_swe3_contract_shows_pointer_writes_without_invalidating_approved_receipts(monkeypatch, module):
    import json

    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    op = f"HAL_{module}_Init"
    handle = f"h{module.lower()}"
    bundle = {"functions": {op: {"params": [
        {"name": handle, "type": f"{module}_HandleTypeDef *"}, {"name": "config", "type": "const Config *"}
    ]}}, "catalog": {op: {"text": f"""
    if ({handle}->State == HAL_{module}_STATE_READY) {{
        {handle}->Lock = HAL_UNLOCKED;
        {handle}->Init.Flags |= config->Flags;
    }}
    /* config->Flags = 0; is not actual code. */
    """}}}
    monkeypatch.setattr(design, "op_material", lambda *a: [])
    accepted = {"answer": {"parameters": [{"name": handle, "direction": "inout"},
                                         {"name": "config", "direction": "in"}]}, "receipt_sha256": "exact-receipt"}
    calls = []

    def author(runner, role, task, prompt, evidence, schema, verify, **kwargs):
        receipt_only = kwargs.get("receipt_only", False)
        calls.append(receipt_only)
        if receipt_only:
            assert not evidence
            return accepted if runner.previous and schema != design.DESIGN else None
        assert [row["path"] for row in evidence] == ["direct-pointer-writes"]
        assert json.loads(evidence[0]["text"])["parameters"] == [handle]
        inputs = {"parameters": [{"name": handle, "direction": "in"}, {"name": "config", "direction": "in"}]}
        findings = verify(inputs)
        assert len(findings) == 1 and findings[0].startswith(f"SWE3_PARAMETER_DIRECTION:{handle}:")
        inputs["parameters"][0]["direction"] = "inout"
        assert not verify(inputs)
        return {"answer": inputs}

    monkeypatch.setattr(tasks.TaskRunner, "perform", author)
    runner = object.__new__(tasks.TaskRunner)
    runner.previous = True
    assert design.design_operation(runner, bundle, {}, op) == accepted
    assert calls == [True, True]
    calls.clear()
    runner.previous = None
    assert design.design_operation(runner, bundle, {}, op)["answer"] == accepted["answer"]
    assert calls == [True, True, False]


@pytest.mark.parametrize("module", ["TIM", "SPI"])
def test_swe3_callback_contract_binds_parameter_names_and_keeps_unprovided_overrides_outside_the_delivered_behavior(
    tmp_path, monkeypatch, module,
):
    from forge_factory.lrtx import structured, swe3_design as design, swe3_tasks as tasks

    operation = f"HAL_{module}_TransferCallback"
    handle = f"{module}_HandleTypeDef *"
    bundle = {"source": tmp_path, "delivery": {"files": []},
              "functions": {operation: {"name": operation, "returns": "void", "params": [{"name": "handle", "type": handle}]}},
              "catalog": {operation: {"text": f"__weak void {operation}({handle}handle) {{ UNUSED(handle); }}"}},
              "handoff": {"design": {"interfaces": [{"id": "IF_HAL_API", "contract": "Application-facing API"}]}}}
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    calls = []
    approved = {"answer": {"parameters": [{"name": "handle", "direction": "in"}]}, "receipt_sha256": "exact-existing-receipt"}

    def author(runner, role, task, prompt, evidence, schema, verify, **kwargs):
        calls.append(kwargs.get("receipt_only", False))
        assert role == "author" and task == "design-" + operation
        if kwargs.get("receipt_only"):
            assert schema == design.DESIGN
            return approved if runner.previous else None
        assert "IF_HAL_API" in prompt and "unverified behavior" in prompt
        answer = {key: "Evidence" for key in schema["required"]}
        answer.update(parameters=[{"name": "handle", "direction": "in", "domain": handle,
                                   "constraints": f"Use IF_{module}_API."}],
                      ordered_behavior=["Suppress the unused argument diagnostic."],
                      verification_observations=["Observe return without an effect in the delivered body."])
        assert structured.validate({**answer, "parameters": []}, schema)
        incorrect_name = {**answer, "parameters": [{**answer["parameters"][0], "name": "invented"}]}
        assert structured.validate(incorrect_name, schema)
        assert any(issue.startswith(f"SWE3_VENDOR_IDENTIFIER:IF_{module}_API:") and "IF_HAL_API" in issue
                   for issue in verify(answer))
        answer["parameters"][0]["constraints"] = "The delivered implementation leaves the handle untouched."
        assert not structured.validate(answer, schema) and not verify(answer)
        return {"answer": answer}

    monkeypatch.setattr(tasks.TaskRunner, "perform", author)
    runner = object.__new__(tasks.TaskRunner)
    runner.previous = tmp_path
    assert design.design_operation(runner, bundle, {}, operation) == approved
    assert calls == [True]
    calls.clear()
    runner.previous = None
    assert design.design_operation(runner, bundle, {}, operation)["answer"]["parameters"][0]["name"] == "handle"
    assert calls == [True, False]


def test_swe3_assertion_evidence_keeps_build_flags_and_both_verbatim_guard_definitions(tmp_path):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design

    conf = "inputs/vendor/include/stm32n6xx_hal_conf.h"
    device = "inputs/vendor/include/stm32n657xx.h"
    files = {
        conf: "/* #define USE_FULL_ASSERT 1U */\n#ifdef USE_FULL_ASSERT\n"
              "#define assert_param(expr) ((expr) ? (void)0U : assert_failed(__FILE__, __LINE__))\n"
              "#else\n#define assert_param(expr) ((void)0U)\n#endif\n",
        device: "#define IS_TIM_INSTANCE(x) ((x)==TIM1_NS || \\\n (x)==TIM2_NS)\n"
                "#define IS_UNRELATED_INSTANCE(x) ((x)==DEV_A)\n",
    }
    for path, contents in files.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(contents)
    build = {"defines": ["STM32N657xx"], "secure": True, "style": "cmsis"}
    bundle = {"source": tmp_path, "delivery": {"files": [
        {"path": path, "sha256": sha256(contents.encode()).hexdigest()} for path, contents in files.items()
    ]}, "manifest": {"delivery": {"build": build}}}
    code = "assert_param(IS_TIM_INSTANCE(htim->Instance));"
    facts, macros = design.assertion_evidence(bundle, code)
    assert facts["full_assert_flag"] is False and facts["sealed_full_assert_definitions"] == []
    assert facts["assert_param_effect"] == "NO_OP"
    assert [row["locator"] for row in macros] == ["IS_TIM_INSTANCE:L1-L2", "assert_param:L3-L3", "assert_param:L5-L5"]
    assert "TIM1_NS" in macros[0]["text"] and "TIM2_NS" in macros[0]["text"]
    assert design.assertion_evidence(bundle, "/* assert_param(IS_TIM_INSTANCE(htim->Instance)); */ return HAL_OK;") == ({}, [])
    operation = {"text": code + "\nreturn HAL_OK;"}
    draft = {"statement": "When assert_param compiles to a no-op, the HAL_TIM_Base_DeInit function shall dereference "
                          "htim->Instance without asserting or returning a status."}
    expected = [
        "SWE3_USPEC_ASSERTION_RETURN:assert_param has no early return in this build. The delivered operation returns HAL_OK "
        "on normal completion. Do not prescribe a return outcome for an unsupported instance.",
    ]
    assert design.assertion_return_issues(bundle, draft, operation) == expected
    unsupported = {"statement": "When htim is NULL or htim->Instance is out of scope, the HAL_TIM_Base_DeInit function "
                                "shall dereference the out-of-contract instance pointer with no guard and yield no returned status."}
    assert design.assertion_return_issues(bundle, unsupported, operation) == expected
    corrected = {"statement": "Where assert_param compiles to a no-op, the HAL_TIM_Base_DeInit function shall continue "
                              "without an early status from the assertion."}
    assert not design.assertion_return_issues(bundle, corrected, operation)
    build["defines"].append("USE_FULL_ASSERT=1")
    enabled, _ = design.assertion_evidence(bundle, code)
    assert enabled["full_assert_flag"] is True and enabled["assert_param_effect"] == "CHECK_SELECTED_DEFINITION"
    assert not design.assertion_return_issues(bundle, draft, operation)


@pytest.mark.parametrize(("op", "handle"), [("HAL_TIM_Base_DeInit", "htim"), ("HAL_SPI_DeInit", "hspi")])
def test_swe3_rejects_a_guaranteed_status_when_its_only_parents_precondition_is_false(op, handle):
    from forge_factory.lrtx import swe3_design as design

    parent = "SWR-007"
    requirement = {"operations": [op], "precondition": "the handle is initialised and no transfer is ongoing",
                   "statement": f"When {op} is called on an initialised handle, the HAL driver shall return the OK status."}
    bundle = {"requirements": {parent: requirement}, "functions": {op: {"params": [
        {"name": handle, "type": f"{handle[1:].upper()}_HandleTypeDef *"},
    ]}}}
    item = {"statement": f"When the precondition holds as false, the {op} function shall still return HAL_OK.",
            "oracle": f"Call {op} with a supported initialized handle and check HAL_OK on normal completion.",
            "requirements": [parent]}
    assert design.precondition_status_issues(bundle, op, item)[0].startswith(f"SWE3_USPEC_PRECONDITION_STATUS:{parent}")
    assert not design.precondition_status_issues(bundle, op, {
        **item, "statement": f"When the function completes with the precondition met, the {op} function shall return HAL_OK.",
    })
    assert design.precondition_status_issues(bundle, op, {
        **item, "statement": f"The {op} function shall return HAL_OK.",
        "oracle": f"Unit test: call {op} while a transfer is ongoing and assert it still returns HAL_OK.",
    })[0].startswith(f"SWE3_USPEC_PRECONDITION_STATUS:{parent}")
    for outcome in ("return HAL_OK", "raise a HardFault"):
        invalid = {**item, "statement": f"When {handle} is NULL or {handle}->Instance is NULL, the {op} function shall {outcome}."}
        assert design.precondition_status_issues(bundle, op, invalid)[0].startswith(f"SWE3_USPEC_PRECONDITION_STATUS:{parent}")
    assert not design.precondition_status_issues(bundle, op, {
        **item, "statement": f"When {handle} is NULL, the {op} function shall return HAL_OK if the function returns.",
    })
    nominal = {**item, "statement": f"The {op} function shall return HAL_OK on normal completion."}
    null_test = {**nominal, "oracle": f"Invoke {op} with a NULL Instance and assert the call reaches return HAL_OK."}
    assert design.precondition_status_issues(bundle, op, null_test)[0].startswith(f"SWE3_USPEC_PRECONDITION_STATUS:{parent}")
    assert not design.precondition_status_issues(bundle, op, {
        **nominal, "oracle": f"Invoke {op} with an initialised handle and assert the call returns HAL_OK.",
    })
    outside = {
        **nominal,
        "oracle": f"Invoke {op} with an instance outside the configured devices' approved scope, "
                  "and assert the call completes with no assertion message, reaching return HAL_OK.",
    }
    assert design.precondition_status_issues(bundle, op, outside)[0].startswith(f"SWE3_USPEC_PRECONDITION_STATUS:{parent}")
    assert not design.precondition_status_issues(bundle, op, {
        **outside, "oracle": "Verify in the selected build that assert_param expands to a no-op. "
                             "Calls outside the approved scope have no specified runtime outcome.",
    })
    requirement["statement"] = f"If the handle is null, the {op} function shall return HAL_ERROR."
    assert not design.precondition_status_issues(bundle, op, item)
    assert not design.precondition_status_issues(bundle, op, outside)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_does_not_confuse_proven_observer_state_with_the_owning_return(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_review as review

    operation, observer = f"HAL_{family}_Start", f"HAL_{family}_GetState"
    state = f"{family}_STATE_BUSY"
    parent = "SWR-002"
    origin = {"path": "driver.c", "locator": f"{operation}:L10-L14", "sha256": "a" * 64,
              "text": f"int {operation}(Handle *handle) {{ if (!handle) return HAL_ERROR; "
                      f"handle->State = {state}; return HAL_OK; }}"}
    reported = {"path": "driver.c", "locator": f"{observer}:L20-L22", "sha256": origin["sha256"],
                "text": f"int {observer}(const Handle *handle) {{ return handle->State; }}"}
    param = {"name": "handle", "type": "Handle *"}
    bundle = {"catalog": {operation: origin, observer: reported},
              "functions": {operation: {"params": [param]}, observer: {"params": [{**param, "type": "const Handle *"}]}},
              "requirements": {parent: {"operations": [operation],
                                        "statement": f"The busy state shall be reported by {observer}."}}}
    contract = {"path": origin["path"], "locator": origin["locator"], "source_sha256": origin["sha256"]}
    spec = {"statement": f"When the operation completes normally, the {operation} function shall report the busy "
                         f"state through {observer}, which returns {state}.",
            "oracle": f"{observer} unconditionally reads handle->State and returns {state}.", "requirements": [parent]}
    monkeypatch.setattr(design, "bound_operation_sources", lambda *_: {"code": origin})
    assert design.operation_sources(bundle, operation)["code"]["support"] == [reported]
    assert not design.uspec_return_claim_issues(origin["text"], spec, bundle=bundle, operation=operation)
    assert review.specification_return_evidence(bundle, operation, contract, spec) is None
    false_return = {**spec, "oracle": spec["oracle"] + f" The owning service returns {state}."}
    wrong_parent = {**spec, "requirements": []}
    wrong_target = {**spec, "oracle": spec["oracle"].replace(observer, operation)}
    for wrong in (false_return, wrong_parent, wrong_target):
        issue, = design.uspec_return_claim_issues(origin["text"], wrong, bundle=bundle, operation=operation)
        assert issue.startswith(f"SWE3_USPEC_UNSUPPORTED_RETURN:{state}:")
        assert review.specification_return_evidence(bundle, operation, contract, wrong)
    bundle["catalog"][observer] = {**reported, "text": reported["text"].replace("handle->State", "handle->Mode")}
    assert not design.state_readback_operations(bundle, operation)
    assert design.uspec_return_claim_issues(origin["text"], spec, bundle=bundle, operation=operation)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_corrects_only_the_names_in_a_retained_readback_obligation(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    operation, observer = f"HAL_{family}_Start", f"HAL_{family}_GetState"
    old_operation, old_observer = operation.replace("_", " ", 1), observer.replace("_", " ", 1)
    state, parent = f"{family}_STATE_BUSY", "SWR-002"
    requirement = {"id": parent, "operations": [operation], "statement": f"The busy state shall be reported by {observer}."}
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14", "sha256": "a" * 64,
            "text": f"int {operation}(Handle *handle) {{ if (!handle) return HAL_ERROR; "
                    f"handle->State = {state}; return HAL_OK; }}"}
    observer_code = {**code, "locator": f"{observer}:L20-L22",
                     "text": f"int {observer}(Handle *handle) {{ return handle->State; }}"}
    params = [{"name": "handle", "type": "Handle *"}]
    bundle = {"catalog": {operation: code, observer: observer_code}, "requirements": {parent: requirement},
              "functions": {operation: {"params": params}, observer: {"params": params}}}
    material = {"code": {**code, "support": [observer_code]}, "direct": [requirement]}
    monkeypatch.setattr(design, "operation_sources", lambda *_: material)
    monkeypatch.setattr(design, "op_material", lambda *_, include_readbacks=True: [
        tasks.source("delivery", "full" if include_readbacks else "legacy"),
    ])
    raw = {"form": "when", "condition": "the operation completes normally",
           "response": f"report the busy state through {old_observer}, which returns {state}",
           "authority": f"Delivered source driver.c#{old_operation}:L10-L14 with SWR-002.",
           "oracle": f"{old_observer} unconditionally reads handle->State and returns {state}.", "requirements": [parent]}
    called = []

    class Author(tasks.TaskRunner):
        run = tmp_path
        previous = None

        def __init__(self):
            pass

        def perform(self, role, task, prompt, evidence, schema, verify, **options):
            assert role == "author"
            called.append(task)
            if task == f"propose-uspec-{operation}":
                assert options.get("receipt_only") and evidence[0]["text"] == "legacy"
                answer = {"items": [raw]}
            else:
                assert task == f"correct-uspec-references-{operation}-1"
                assert evidence[0]["text"] == "full"
                answer = {key: value["enum"][0] for key, value in schema["properties"].items()}
                assert set(answer.values()) == {operation, observer}
                assert verify({**answer, "symbol_1": old_observer})
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), bundle, {}, operation, {"answer": {}})
    normalized = {**raw, **{key: raw[key].replace(old_operation, operation).replace(old_observer, observer)
                            for key in ("oracle", "response", "authority")}}
    assert result["answer"]["items"] == [design.spec_item(operation, normalized, material["code"])]
    assert called == [f"propose-uspec-{operation}", f"correct-uspec-references-{operation}-1"]


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_assertion_predicate_cannot_supply_the_returned_state(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_GetState"
    predicate = f"IS_{family}_INSTANCE"
    reader = f"READ_{family}_STATE"
    code = {"text": f"assert_param({predicate}(handle->Instance));\n"
                    f"State state = {reader}(handle);\nreturn state;"}
    condition = f"When the instance is supported, the {operation} function shall "
    item = {"statement": condition + f"return a state value selected from the domain-admitted {predicate} table."}
    issue, = design.assertion_predicate_return_issues(item, code)
    assert issue.startswith(f"SWE3_USPEC_ASSERTION_RETURN_SOURCE:{predicate}:")
    assert not design.assertion_predicate_return_issues(item, None)
    assert not design.assertion_predicate_return_issues(
        {"statement": condition + f"return the value read from {reader}."}, code,
    )
    assert not design.assertion_predicate_return_issues(
        item, {"text": code["text"].replace("return state;", f"return {predicate}(handle->Instance);")},
    )


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_rejects_an_unsupported_input_return_guarantee(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_GetState"
    parent = "SWR-002"
    requirement = {"operations": [op], "statement": (
        "When the input names a supported resource, the driver shall return the corresponding state. "
        "An input that does not name a supported resource is outside the accepted parameter set."
    )}
    bundle = {"requirements": {parent: requirement}}
    item = {
        "statement": f"If the resource selector is outside the accepted parameter set, then the {op} function "
                     "shall return one state value.",
        "oracle": f"Call {op} with an invalid resource selector and check the returned state.",
        "requirements": [],
    }
    issue, = design.outside_parameter_set_issues(bundle, op, item)
    assert issue.startswith(f"SWE3_USPEC_PRECONDITION_STATUS:{parent}:")
    observation = {**item, "oracle": "Examine the delivered helper and note how it determines the default index."}
    assert not design.outside_parameter_set_issues(bundle, op, observation)
    assert not design.outside_parameter_set_issues(bundle, op, {
        **item, "statement": item["statement"].replace("outside the accepted parameter set", "in the supported parameter set"),
    })
    assert not design.outside_parameter_set_issues({"requirements": {parent: {**requirement, "operations": []}}}, op, item)


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_DeInit", "HAL_SPI_DeInit"])
def test_contract_repair_plan_cannot_promise_a_return_absent_from_the_delivered_operation(operation):
    from forge_factory.lrtx import swe3_design as design

    delivered = f"Status {operation}(Handle *handle) {{ deactivate(handle); return HAL_OK; }}"
    planned = "Document runtime enforcement requiring a valid handle and returning HAL_ERROR on violation."
    expected = f"Invoke {operation} with a null handle and observe the contract-mandated result."
    errors = design.contract_return_claim_issues(delivered, planned, expected)
    assert len(errors) == 1 and errors[0].startswith("SWE3_CONTRACT_UNSUPPORTED_RETURN:HAL_ERROR:")
    assert not design.contract_return_claim_issues(
        delivered, "The caller guarantees a valid initialized handle. The operation does not return HAL_ERROR.",
        "Check that the operation returns HAL_OK on normal completion under the approved precondition.",
    )
    guarded = f"Status {operation}(Handle *handle) {{ if (!handle) return HAL_ERROR; return HAL_OK; }}"
    assert not design.contract_return_claim_issues(guarded, planned, expected)


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_DeInit", "HAL_SPI_DeInit"])
def test_contract_repair_revalidates_scoped_edits_and_preserves_accepted_fields(monkeypatch, operation):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    prior = {"parameters": [], "ordered_behavior": ["Deactivate the peripheral."],
             "returned": "HAL_OK on normal completion.", "prerequisites": "An initialized handle."}
    bundle = {"functions": {operation: {"params": []}}, "catalog": {operation: {"text": "return HAL_OK;"}}}
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    updated = {"prerequisites": "The caller keeps the initialized handle valid for the duration of the call."}

    class Author:
        def perform(self, role, task, instructions, sources, schema, verify, **options):
            assert role == "author" and task == f"design-{operation}" and not schema["required"]
            assert sources == [tasks.source("prior-operation-contract", prior)]
            assert verify({}) and verify({"returned": prior["returned"]})
            assert verify({"parameters": [{"name": "unallocated"}]})[0].startswith("SWE3_PARAMETER_COVERAGE:")
            assert not verify(updated)
            return {"task": task, "answer": updated, "receipt_sha256": "sealed-author-edit"}

    revised = design.design_operation(Author(), bundle, {}, operation, repair={"prior": prior, "finding": "pointer-lifetime"})
    assert revised["answer"] == {**prior, **updated}
    assert revised["repair_receipt"] == "sealed-author-edit"
    assert revised["prior_contract_sha256"] == design.identity(prior)
    assert revised["receipt_sha256"] == design.identity({key: value for key, value in revised.items() if key != "receipt_sha256"})


def test_swe3_contract_rejects_punctuation_in_place_of_ordered_behavior(monkeypatch):
    from forge_factory.lrtx import swe3_design as design

    op = "HAL_TIM_Base_Init"
    bundle = {"functions": {op: {"params": []}}, "catalog": {op: {"text": "return HAL_OK;"}}}
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    corrected = {"parameters": [], "ordered_behavior": ["return HAL_OK"]}

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert task == "design-" + op
            assert verify({**corrected, "ordered_behavior": [","]}) == [
                "SWE3_ORDERED_BEHAVIOR:1:describe an actual operation step from the supplied source",
            ]
            assert verify({**corrected, "ordered_behavior": ["return HAL_OK", "},{"]})
            assert not verify(corrected)
            return {"answer": corrected}

    assert design.design_operation(Author(), bundle, {}, op)["answer"] == corrected


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_contract_rejects_response_structure_in_ordered_behavior(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_GetState"
    code = f"int {operation}(void) {{ return states[ready_index()]; }}"
    bundle = {"functions": {operation: {"params": []}}, "catalog": {operation: {"text": code}}}
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    clean = {"parameters": [], "ordered_behavior": ["Read the selected state from states[ready_index()]."]}
    fragments = ['"], which describes a read-only query.', "ordered_behavior", "parameters", "returned"]

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and task == "design-" + operation
            damaged = {**clean, "ordered_behavior": fragments}
            issues = verify(damaged)
            assert [issue.split(":")[:2] for issue in issues] == [
                ["SWE3_ORDERED_BEHAVIOR", str(index)] for index in range(1, len(fragments) + 1)
            ]
            assert not verify(clean)
            return {"answer": clean}

    assert design.design_operation(Author(), bundle, {}, operation)["answer"] == clean
    assert not design.contract_ordered_behavior_issues({"ordered_behavior": ["returned", "parameters"]},
                                                       "return returned(parameters);")


def test_swe3_contract_checks_vendor_symbols_without_rejecting_architecture_ids(tmp_path, monkeypatch):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design

    op, rel = "HAL_TIM_Base_DeInit", "stm32n6xx_hal_tim.c"
    code = "void HAL_TIM_Base_DeInit(void) { __HAL_TIM_DISABLE(htim); __HAL_UNLOCK(htim); }"
    (tmp_path / rel).write_text(code)
    bundle = {
        "source": tmp_path, "delivery": {"files": [{"path": rel, "sha256": sha256(code.encode()).hexdigest()}]},
        "functions": {op: {"params": []}}, "catalog": {op: {"text": code}},
        "handoff": {"design": {"interfaces": [{"id": "IF_TIM_HANDLE"}]}},
    }
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    corrected = {"parameters": [], "ordered_behavior": ["Call __HAL_TIM_DISABLE(htim) and __HAL_UNLOCK(htim) under IF_TIM_HANDLE."]}

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            invented = {**corrected, "ordered_behavior": ["Call HE_TIM_QTimer_DISABLE(htim) under IF_TIM_HANDLE."]}
            assert verify(invented) == [
                "SWE3_VENDOR_IDENTIFIER:HE_TIM_QTimer_DISABLE:use the exact sealed C or architecture identifier",
            ]
            invented_lock = {**corrected, "ordered_behavior": ["Call __HERQ_UNLOCK(htim) under IF_TIM_HANDLE."]}
            assert verify(invented_lock) == [
                "SWE3_VENDOR_IDENTIFIER:__HERQ_UNLOCK:use the exact sealed C or architecture identifier",
            ]
            aliases = {**corrected, "ordered_behavior": [
                "Record HAS_STATE_RESET, then invoke HALTIM_Base_MspDeInit and TIMTIM_Base_MspInit.",
            ]}
            assert [issue.split(":")[1] for issue in verify(aliases)] == [
                "HALTIM_Base_MspDeInit", "HAS_STATE_RESET", "TIMTIM_Base_MspInit",
            ]
            assert not verify(corrected)
            return {"answer": corrected}

    assert design.design_operation(Author(), bundle, {}, op)["answer"] == corrected


@pytest.mark.parametrize(("family", "service"), [("TIM", "PWM"), ("SPI", "BUS"), ("ADC", "GROUP")])
def test_swe3_contract_binds_mixed_case_macros_and_callback_references(tmp_path, monkeypatch, family, service):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_{service}_DeInit"
    selector = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    member = f"{service}_MspDeInitCallback"
    code = (f"void {operation}(HandleTypeDef *handle) {{\n"
            f"#if ({selector} == 1)\n"
            f"    handle->{member}(handle);\n"
            "#endif\n"
            "    __HAL_UNLOCK(handle);\n}\n")
    path = tmp_path / "driver.c"
    path.write_text(code)
    interface = f"IF_{family}_CALLBACK"
    bundle = {
        "source": tmp_path, "delivery": {"files": [{"path": path.name, "sha256": sha256_file(path)}]},
        "functions": {operation: {"params": [{"name": "handle", "type": "HandleTypeDef *"}]}},
        "catalog": {operation: {"text": code}},
        "handoff": {"design": {"interfaces": [{"id": interface}]}},
    }
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    contract = {
        "parameters": [{"name": "handle", "direction": "inout"}],
        "ordered_behavior": [f"With {selector}, call handle->{member}(handle) under {interface}."],
        "concurrency": "Release the handle with __HAL_UNLOCK(handle).",
    }

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and not verify(contract)
            short_selector = f"USE_{family}_REGISTER_CALLBACKS"
            previous_format = {
                **contract,
                "ordered_behavior": [contract["ordered_behavior"][0].replace(selector, short_selector)],
            }
            assert verify(previous_format) == [
                f"SWE3_VENDOR_IDENTIFIER:{short_selector}:use the exact delivered identifier {selector}",
            ]
            invalid = {
                **contract,
                "ordered_behavior": [
                    f"With USE{service.lower()}_RegisterCallbacks, call handle->Garbled_MspDeInitCallback(handle)."
                ],
                "concurrency": "Release the handle with __fabricated_release(handle).",
            }
            issues = {issue.split(":", 2)[1]: issue for issue in verify(invalid)}
            assert set(issues) == {f"USE{service.lower()}_RegisterCallbacks", "Garbled_MspDeInitCallback",
                                   "__fabricated_release"}
            assert selector in issues[f"USE{service.lower()}_RegisterCallbacks"]
            assert member in issues["Garbled_MspDeInitCallback"]
            punctuation = {
                **contract,
                "ordered_behavior": [f"See §{interface} for the caller's constraints."],
                "concurrency": "The caller manages its own __HAL_LOCKed state.",
            }
            assert not verify(punctuation)
            assert set(design.contract_identifier_fields(invalid, list(issues.values()))) == {
                "ordered_behavior", "concurrency",
            }
            return {"answer": contract}

    assert design.design_operation(Author(), bundle, {}, operation)["answer"] == contract


@pytest.mark.parametrize("compact", [False, True])
def test_swe3_specification_repairs_invalid_symbol_in_its_own_clause(tmp_path, monkeypatch, compact):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design

    op, rel = "HAL_TIM_Base_DeInit", "stm32n6xx_hal_tim.c"
    code = "void HAL_TIM_Base_DeInit(void) { if (USE_HAL_TIM_REGISTER_CALLBACKS) HAL_TIM_Base_MspDeInit(htim); __HAL_UNLOCK(htim); }"
    (tmp_path / rel).write_text(code)
    bundle = {
        "source": tmp_path, "delivery": {"files": [{"path": rel, "sha256": sha256(code.encode()).hexdigest()}]},
        "handoff": {"design": {"interfaces": [{"id": "IF_TIM_HANDLE"}]}},
    }
    code_authority = {"path": rel, "locator": f"{op}:L328-L369", "text": code}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [], "code": code_authority})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    first = {"form": "unconditional", "condition": "", "oracle": "observe the callback invocation",
             "requirements": [], "response": "invoke HAL_TIM_Base_MspDeInit", "authority": op}
    second = {**first, "response": "release IF_TIM_HANDLE", "oracle": "observe the released handle"}
    canonical = f"{rel}#{op}:L328-L369"
    damaged = "stm32n6 xx_hal_tim.c#HALTIM_Base_DeInit L328-L369"
    third = {**first, "response": "install HAL_TIM_Base_MspDeInit", "authority": canonical,
             "oracle": f"Observe the callback with USE_HAL_TIM_REGISTER_CALLBACKS. Locator: {canonical} and IF_TIM_HANDLE."}
    fourth = {**first, "response": "release the handle lock", "authority": canonical,
              "oracle": f"Observe the released lock. Locator: {canonical} (and IF_TIM_HANDLE)."}
    header_path = "stm32n6xx_hal_tim.h"
    header_text = "#define __HAL_TIM_DISABLE(htim) /* delivered body */"
    (tmp_path / header_path).write_text(header_text)
    bundle["delivery"]["files"].append({"path": header_path, "sha256": sha256(header_text.encode()).hexdigest()})
    code_authority["support"] = [{"path": header_path, "locator": "__HAL_TIM_DISABLE:L1283-L1292", "text": header_text}]
    header = "stm32n6xx_hal_tim.h#__HAL_TIM_DISABLE:L1283-L1292"
    fifth = {**first, "response": "clear the counter enable bit", "authority": header,
             "oracle": f"Read the counter enable bit. Locator: {header} and IF_TIM_HANDLE."}
    config = "inputs/vendor/include/stm32n6xx_hal_conf.h"
    selected_assertion = f"{config}#assert_param:L506-L506"
    code_authority["support"].append({
        "path": config, "locator": "assert_param:L506-L506", "text": "#define assert_param(expr) ((void)0U)",
    })
    sixth = {**first, "form": "when", "condition": "the approved build selects the no-op assertion",
             "response": "omit evaluation of the assertion predicate", "authority": selected_assertion,
             "oracle": f"Inspect the preprocessed assertion for absence of its argument. Locator: {selected_assertion}."}
    draft = [{**first, "response": "invoke HAL_TIM_BASE_MspDeInit"}, {**second, "authority": "STMR_TIM_Base_DeInit"},
             {**third, "response": "install HALTIM<Base>_MspDeInit",
              "oracle": f"Observe the callback with USE_TIM_TIM_REGISTER_CALLBACKS. Locator: {damaged} and IF_TIM_HANDLE.",
              "authority": "Delivered C" + damaged},
             {**fourth, "oracle": "Observe the released lock. Locator: stm32n6 xx_hal_tim.c#__HAL_UNLOCK (and IF_TIM_HANDLE).",
              "authority": "Delivered Cstm32n6 xx_hal_tim.c#__HAL_UNLOCK."},
             {**fifth, "oracle": "Read the counter enable bit. Locator: stm32n6 xx_hal_tim.c#__HAL_TIM_DISABLE L1283-L1292 and IF_TIM_HANDLO.",
              "authority": "Delivered Cstm32n6xx_hal_tim.c#__HAL_TIM_DISABLE L1283-L1292."},
             {**sixth, "authority": "stm32n6 xx_hal_conf.h#assert_param L502/L506",
              "oracle": "Inspect the preprocessed assertion. Locator: approved-assertion-configuration and stm32n6 xx_hal_conf.h#assert_param L502/L506."}]
    tasks_seen = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            tasks_seen.append(task)
            responses = {
                f"propose-uspec-{op}": {"items": draft},
                f"correct-uspec-references-{op}-1": {
                    "response": "HAL_TIM_Base_MspDeInit" if compact else first["response"],
                },
                f"attribute-uspec-{op}-2": {"authority": op},
                f"bind-uspec-citations-{op}-3": {"authority": canonical, "oracle_locator": canonical,
                    "symbols": {"symbol_1": "HAL_TIM_Base_MspDeInit", "symbol_2": "USE_HAL_TIM_REGISTER_CALLBACKS"}},
                f"bind-uspec-citations-{op}-4": {"authority": canonical, "oracle_locator": canonical},
                f"bind-uspec-citations-{op}-5": {"authority": header, "oracle_locator": header,
                    "symbols": {"symbol_1": "IF_TIM_HANDLE"}},
                f"correct-uspec-citation-fields-{op}-6": {key: sixth[key] for key in ("authority", "oracle")},
            }
            if task in (f"correct-uspec-references-{op}-1", f"correct-uspec-citation-fields-{op}-6"):
                assert kwargs["request_timeout"] == design.tasks.SCOPED_AUTHOR_REPAIR_TIMEOUT
            assert not verify(responses[task])
            return {"answer": responses[task], "receipt_sha256": task}

    result = design.spec_operation(Author(), bundle, {}, op, {"answer": {}})
    assert result["answer"]["items"] == [design.spec_item(op, row) for row in (first, second, third, fourth, fifth, sixth)]
    assert tasks_seen == [f"propose-uspec-{op}", f"correct-uspec-references-{op}-1", f"attribute-uspec-{op}-2",
                          f"bind-uspec-citations-{op}-3", f"bind-uspec-citations-{op}-4", f"bind-uspec-citations-{op}-5",
                          f"correct-uspec-citation-fields-{op}-6"]


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "FUTURE_DRIVER"])
def test_swe3_compact_reference_replies_expand_only_one_listed_identifier(family):
    from forge_factory.lrtx import swe3_design as design

    old, correct = f"{family}_STATTE_READY", f"{family}_STATE_READY"
    prior = {"response": f"preserve {old} and {old}_LATCH.",
             "oracle": f"Observe state equals {old}.", "authority": "Delivered source."}
    compact = {"response": correct, "oracle": correct, "authority": "Unrelated"}
    scope = {"response": {old}, "oracle": {old}, "authority": None}
    restored = design.expand_reference_identifiers(prior, compact, scope)
    assert restored == {"response": f"preserve {correct} and {old}_LATCH.",
                        "oracle": f"Observe state equals {correct}.", "authority": "Unrelated"}
    for field in ("response", "oracle"):
        assert design.identifier_changes_only(prior[field], restored[field], scope[field])
    assert design.expand_reference_identifiers(prior, {"response": correct}, {"response": {old, "OTHER"}}) == {
        "response": correct,
    }


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_scoped_citation_correction_requests_only_the_proven_identifier(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import structured, swe3_design as design, swe3_tasks as tasks

    operation, exact = f"HAL_{family}_GetResult", f"HAL_{family}_ReadState"
    alias = f"HAL{family}_ReadState"
    source = f"int {operation}(void) {{ return {exact}(); }}\n"
    (tmp_path / "driver.c").write_text(source)
    code = {"text": source, "path": "driver.c", "locator": f"{operation}:L1-L1",
            "sha256": design.sha256_bytes(source.encode())}
    bundle = {"source": tmp_path, "functions": {operation: {}, exact: {}}, "delivery": {"files": [code]},
              "catalog": {operation: code}}
    scenario = f"SC_{family}"
    authority = f"Approved scenario {scenario}, delivered driver.c#{operation}:L1-L1."
    prior = {"form": "unconditional", "condition": "", "response": "return the stored result", "requirements": [],
             "authority": authority.replace(operation, "UnknownResult"),
             "oracle": f"Compare the result read by {alias}; observe {alias} again with the same input."}
    material = {"direct": [], "scenario": {"element": scenario}, "code": code}
    monkeypatch.setattr(design, "operation_sources", lambda *_: material)
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    calls = []

    class Author(tasks.TaskRunner):
        run = tmp_path
        previous = None

        def __init__(self):
            pass

        def perform(self, role, task, prompt, evidence, schema, verify, **options):
            assert role == "author"
            if task == f"propose-uspec-{operation}":
                answer = {"items": [prior]}
            else:
                assert task == f"correct-uspec-references-{operation}-1"
                fields = schema["properties"]
                calls.append(bool(options.get("receipt_only")))
                if options.get("receipt_only"):
                    assert "enum" not in fields["oracle"]
                    return None
                assert fields["oracle"]["enum"] == [exact] and "enum" not in fields["authority"]
                assert "return only that identifier" in prompt
                retyped = prior["oracle"].replace(alias, exact).replace(".", "。")
                assert structured.validate({"authority": authority, "oracle": retyped}, schema)
                assert verify({"authority": authority, "oracle": retyped})[0].startswith("SWE3_USPEC_REFERENCE_REPAIR_SCOPE:")
                answer = {"authority": authority, "oracle": exact}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    fixed = design.spec_operation(Author(), bundle, {}, operation, {"answer": {}})
    assert calls == [True, False]
    assert fixed["answer"]["items"] == [design.spec_item(operation, {
        **prior, "authority": authority, "oracle": prior["oracle"].replace(alias, exact),
    }, code)]
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {exact}"
    assert not design.reference_identifier_choices({"oracle": {alias}}, [issue], {"text": source.replace(exact, alias)})


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_repairs_both_citations_when_only_the_oracle_flags_the_shared_case_alias(family):
    from forge_factory.lrtx import swe3_design as design

    op, alias = f"HAL_{family}_Stop", f"Hal_{family}_Stop"
    code = {"path": "vendor/driver.c", "locator": f"{op}:L10-L14", "text": f"int {op}(void) {{ return HAL_OK; }}"}
    bundle = {"functions": {op: {}}}
    draft = {"authority": f"Delivered vendor/driver.c#{alias}:L10-L14 and approved SWR-004.",
             "oracle": f"Observe HAL_OK following vendor/driver.c#{alias}:L10-L14."}
    pending = design.source_identifier_case_issues(draft["oracle"], {op}, {op}, "SWE3_USPEC_ORACLE_SYMBOL_CASE")
    pending += design.c_symbol_reference_issues(draft["oracle"], code, "SWE3_USPEC_ORACLE_REFERENCE")
    assert len(pending) == 2
    assert design.bound_paired_operation_case(bundle, op, code, draft, pending) == {
        field: text.replace(alias, op) for field, text in draft.items()
    }
    assert not design.bound_paired_operation_case(bundle, op, code, draft, [*pending, "SWE3_USPEC_UNSUPPORTED_RETURN:HAL_BUSY"])
    wrong_range = {**draft, "authority": draft["authority"].replace("L10-L14", "L40-L44")}
    assert not design.bound_paired_operation_case(bundle, op, code, wrong_range, pending)


def test_swe3_citation_without_line_numbers_resolves_in_the_named_c_file():
    from forge_factory.lrtx import swe3_design as design

    op = "HAL_TIM_Base_DeInit"
    source = {
        "path": "software/hal/stm32n6xx_hal_tim.c", "locator": f"{op}:L328-L369",
        "text": f"void {op}(void) {{ __HAL_TIM_DISABLE(htim); }}",
        "support": [{"path": "software/hal/stm32n6xx_hal_tim.h", "locator": "__HAL_TIM_DISABLE:L1283-L1292",
                     "text": "#define __HAL_TIM_DISABLE(htim) /* delivered body */"}],
    }
    item = {"statement": "The HAL_TIM_Base_DeInit function shall stop the counter.",
            "oracle": "Read CEN. Locator STM32N657xx.h __HERQ_TIMER_DISABLE (CCER gate).",
            "authority": "STM32N657xx.h __HERQ_TIMER_DISABLE (CCER gate); RM0486 section 54.4.3"}
    assert design.specification_authority_issues({}, op, item, source)[0].startswith("SWE3_USPEC_AUTHORITY_UNRESOLVED:")
    assert design.specification_behavior_issues({}, op, item, source)[0].startswith("SWE3_USPEC_ORACLE_REFERENCE:")
    actual = "software/hal/stm32n6xx_hal_tim.h#__HAL_TIM_DISABLE:L1283-L1292"
    corrected = {**item, "authority": actual, "oracle": "Read CEN. Locator " + actual}
    assert not design.specification_authority_issues({}, op, corrected, source)
    assert not design.specification_behavior_issues({}, op, corrected, source)
    line_only = {**corrected, "authority": "stm32n6xx_hal_tim.c#L332"}
    assert not design.specification_authority_issues({}, op, line_only, source)
    wrong_file = {**corrected, "oracle": "Read CEN. Locator another_header.h __HAL_TIM_DISABLE"}
    assert design.specification_behavior_issues({}, op, wrong_file, source)
    prose = {**corrected, "oracle": "Use stm32n6xx_hal_tim.c to identify the relevant register access."}
    assert not design.specification_behavior_issues({}, op, prose, source)


def test_swe3_mode_independent_counter_oracle_keeps_all_authoritative_count_directions(monkeypatch, tmp_path):
    from forge_factory.lrtx import swe3_design as design

    op = "LL_TIM_EnableCounter"
    bundle = {"source": tmp_path}
    evidence = {"direct": [{"statement": "The counter starts counting in its configured mode."}], "hardware": [
        {"text": "The counter can count up, down or both up and down."},
    ]}
    monkeypatch.setattr(design, "operation_sources", lambda *_: evidence)
    wrong = {"statement": f"When CEN stays set, the {op} function shall begin incrementing the counter in its configured up/down mode.",
             "oracle": "Assert TIMx_CNT increments across successive reads."}
    assert design.counter_direction_issues(bundle, op, wrong) == [
        "SWE3_USPEC_COUNT_DIRECTION:the accepted requirement covers counting in the configured mode. Distinguish up, down "
        "and up/down in the observation, or give the exact applicable mode as a precondition.",
    ]
    correct = {**wrong, "statement": f"When CEN stays set, the {op} function shall count in the configured mode.",
               "oracle": "TIMx_CNT increments in up mode and decrements in down mode."}
    assert not design.counter_direction_issues(bundle, op, correct)
    scoped = {**wrong, "statement": f"When CEN stays set in up mode, the {op} function shall begin incrementing the counter."}
    assert not design.counter_direction_issues(bundle, op, scoped)
    evidence["hardware"] = []
    assert not design.counter_direction_issues(bundle, op, wrong)


def test_swe3_records_unsupported_invocations_as_applicability_evidence():
    from forge_factory.lrtx import swe3_design as design, swe3_module

    op = "HAL_TIM_Base_DeInit"
    rule = swe3_module.rules_for("tim")["unsupported_invocations"][op]
    code = {"path": "tim.c", "locator": "HAL_TIM_Base_DeInit:L1-L7",
            "text": "HAL_StatusTypeDef HAL_TIM_Base_DeInit(TIM_HandleTypeDef *htim) {\n"
                    "assert_param(IS_TIM_INSTANCE(htim->Instance));\nhtim->State = HAL_TIM_STATE_BUSY;\n"
                    "__HAL_TIM_DISABLE(htim);\nreturn HAL_OK;\n}"}
    material = {"direct": [{"id": "SWR-007", "statement": f"When {op} is called on an initialized handle, the driver shall stop TIM.",
                            "precondition": "the handle is initialised and no transfer is ongoing"}], "code": code}
    row = {"form": "complex", "requirements": ["SWR-007"],
           "condition": "when htim is NULL, or htim->Instance is NULL, or htim->Instance addresses across the "
                        "TrustZone secure/nonsecure domain boundary"}
    scope = design.unsupported_specification_scope(row, op, material, rule)
    assert scope["parent"] == "SWR-007" and scope["source"] == "tim.c#HAL_TIM_Base_DeInit:L1-L7"
    for condition in ("when htim->Base_MspDeInitCallback is NULL", "when htim is NULL or a valid channel is active",
                      "when htim is NULL and the DMA transfer is active"):
        assert not design.unsupported_specification_scope({**row, "condition": condition}, op, material, rule)
    guarded = {**code, "text": code["text"].replace("assert_param", "if (htim == NULL) return HAL_ERROR;\nassert_param")}
    assert not design.unsupported_specification_scope(row, op, {**material, "code": guarded}, rule)


def test_swe3_dedicated_editorial_review_binds_findings_to_the_exact_narrative():
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks

    path = "workproducts/SWE.3/detailed_design.md"
    text = "The handle is initialized.\nUse the selected spelling convention."
    key = "SWE3-90"
    correct = {"status": "FINDING", "classification": "PRESENTATION", "work_product": "DECISION",
               "reference": "E01", "quotation": "The handle is initialized.", "target": path,
               "action": "Use initialised", "evaluation": "This changes presentation only."}

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "inspector" and path in prompt
            for change in ({"work_product": "USPEC"}, {"target": "other.md"},
                           {"quotation": "The handle is initialized. Use the selected spelling convention."}):
                assert verify({key: {**correct, **change}})[0].startswith(f"SWE3_REVIEW_PRESENTATION_BINDING:{key}:")
            assert not verify({key: correct})
            return {"answer": {key: correct}, "receipt_sha256": "independent-receipt"}

    evidence = review.inspect(Inspector(), "presentation", [(key, "Review the narrative")], [tasks.source(path, text)])
    assert evidence[key]["work_product"] == "DECISION"


def test_swe3_sequence_checks_delivered_timer_disable_and_lock_order():
    from forge_factory.lrtx import swe3_design as design

    op = "HAL_TIM_Base_DeInit"
    code = "\n".join((
        "htim->State = HAL_TIM_STATE_BUSY;",
        "__HAL_TIM_DISABLE(htim);",
        "htim->Base_MspDeInitCallback(htim);",
        "htim->DMABurstState = HAL_DMA_BURST_STATE_RESET;",
        "TIM_CHANNEL_STATE_SET_ALL(htim, HAL_TIM_CHANNEL_STATE_RESET);",
        "TIM_CHANNEL_N_STATE_SET_ALL(htim, HAL_TIM_CHANNEL_STATE_RESET);",
        "htim->State = HAL_TIM_STATE_RESET;",
        "__HAL_UNLOCK(htim);",
    ))
    bundle = {"manifest": {"peripheral": "tim"}, "catalog": {op: {"text": code}}}
    sealed = design.sealed_sequence_order(bundle, [op])

    def messages(texts):
        return [{"sender": op, "kind": "call", "message": text} for text in texts]

    baseline = messages(code.splitlines())
    assert not design.sequence_source_order_issues(baseline, sealed)
    reordered = [*baseline[:1], baseline[2], baseline[1], baseline[-1], *baseline[3:-1]]
    issues = design.sequence_source_order_issues(reordered, sealed)
    assert len(issues) == 2
    assert all(row.startswith(f"SWE3_SEQUENCE_SOURCE_ORDER:{op}:") for row in issues)
    assert not design.sealed_sequence_order(bundle, ["HAL_TIM_Base_Init"])
    assert design.sealed_sequence_order({**bundle, "manifest": {"peripheral": "spi"}}, [op]) == {}
    assert not design.sealed_sequence_order(None, [op])


def test_swe3_sequence_pointer_type_matches_the_delivered_typedef_without_requiring_c_spacing():
    from forge_factory.lrtx import swe3_design as design

    signature = {"returns": "void", "params": [{"name": "TIMx", "type": "TIM_TypeDef *"}]}
    bundle = {"functions": {"LL_TIM_EnableCounter": signature, "LL_TIM_DisableCounter": signature}}
    types = design.view_pointer_types(bundle, {"LL_TIM_EnableCounter": {}, "LL_TIM_DisableCounter": {}})
    wrong = "N1 -> N2 : read Tim_TypeDef* and TimTypeDef*"
    assert design.diagram_type_issues(wrong, types) == [
        "SWE3_DIAGRAM_SOURCE_TYPE:TimTypeDef:use the delivered pointer type TIM_TypeDef",
        "SWE3_DIAGRAM_SOURCE_TYPE:Tim_TypeDef:use the delivered pointer type TIM_TypeDef",
    ]
    assert not design.diagram_type_issues("N1 -> N2 : read TIM_TypeDef* and TIM_TypeDef const *", types)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_supplies_sealed_enum_return_and_member_evidence_without_a_typedef_suffix(tmp_path, monkeypatch, family):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design, swe3_review as review

    operation = f"HAL_{family}_GetState"
    adjacent = f"HAL_{family}_Start"
    enum, handle = f"{family}_State", f"{family}_HandleTypeDef"
    header = (f"typedef enum {{\n {family}_IDLE = MAKE_STATE(0, INTERNAL, 1),\n {family}_READY\n}} {enum};\n"
              f"typedef struct {{\n {enum} state;\n uint32_t count;\n}} {handle};\n")
    path = "driver.h"
    (tmp_path / path).write_text(header)
    digest = sha256(header.encode()).hexdigest()
    signature = {"returns": enum, "params": [{"name": "handle", "type": f"const {handle} *"}]}
    delivered = {"path": "driver.c", "locator": f"{operation}:L10-L14", "text": "{ return handle->state; }"}
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": path, "sha256": digest}]},
              "functions": {operation: signature, adjacent: {**signature, "returns": "void"}},
              "catalog": {operation: delivered, adjacent: {**delivered, "text": "{ return; }"}}}
    monkeypatch.setattr(design, "bound_operation_sources", lambda *_: {"code": delivered})

    evidence = design.enum_return_evidence(bundle, operation)
    assert evidence["enumerators"] == [f"{family}_IDLE", f"{family}_READY"]
    enum_declaration, member_declaration = evidence["sources"]
    assert enum_declaration["text"] == "\n".join(header.splitlines()[:4])
    assert enum_declaration["locator"] == f"{enum}:L1-L4"
    assert member_declaration == {"path": path, "sha256": digest, "locator": f"{handle}.state:L6-L6", "text": f" {enum} state;"}
    assert design.operation_sources(bundle, operation)["code"]["support"] == evidence["sources"]
    independent = review.delivered_unit_source(bundle, [operation])["text"]
    assert f"{path}#{enum}:L1-L4" in independent and f"{path}#{handle}.state:L6-L6" in independent

    unit = {"id": "SWU-HAL-01"}
    known, types = design.static_type_evidence(bundle, {operation: signature})
    nodes = {node["name"]: node["members"] for node in design.source_static_elements(unit, {operation: signature}, types)}
    assert enum in known and nodes[enum] == evidence["enumerators"]
    assert f"{enum} state" in nodes[handle]
    assert not design.enum_return_evidence(bundle, adjacent)
    _, adjacent_types = design.static_type_evidence(bundle, {adjacent: bundle["functions"][adjacent]})
    assert enum not in adjacent_types and f"{enum} state" not in adjacent_types[handle][0]["declarations"]


def test_swe3_static_declaration_anchors_operations_and_types_to_the_delivered_source(tmp_path, monkeypatch):
    from hashlib import sha256
    import json

    from forge_factory.lrtx import swe3_design as design, tools

    op = "HAL_TIM_Base_DeInit"
    source = (
        "typedef enum {\n HAL_TIM_STATE_RESET = 0,\n HAL_TIM_STATE_READY = 1\n} HAL_TIM_StateTypeDef;\n"
        "typedef struct { HAL_TIM_StateTypeDef State; } TIM_HandleTypeDef;\n"
        "typedef enum {\n HAL_OK = 0\n} HAL_StatusTypeDef;\n"
        "#define TIM_COUNTERMODE_UP 0U\n"
        "HAL_StatusTypeDef HAL_TIM_Base_DeInit(TIM_HandleTypeDef *htim);\n"
    )
    (tmp_path / "tim.h").write_text(source)
    bundle = {
        "source": tmp_path, "delivery": {"files": [{"path": "tim.h", "sha256": sha256(source.encode()).hexdigest()}]},
        "catalog": {op: {"text": "return HAL_OK;"}},
        "functions": {op: {"returns": "HAL_StatusTypeDef", "params": [{"name": "htim", "type": "TIM_HandleTypeDef *"}]}},
    }
    extra = {"kind": "helper", "name": "Counter mode", "members": ["Counter configuration", "HALTIM_COUNTERMODE_UP"]}
    normalized_extra = {**extra, "members": ["Counter configuration", "TIM_COUNTERMODE_UP"]}
    authored_unit = {"kind": "unit", "name": "SWU-HAL-10", "members": ["Timer lifecycle"]}
    links = {"relationships": [{"source": op, "target": "HAL_TIM_StateTypeDef",
                               "relationship": "Reset state through htim of type HALLHandle *"}],
             "rationale": "Matches the documented handle type."}
    monkeypatch.setattr(design, "render_diagram", lambda _: b"<svg></svg>")
    monkeypatch.setattr(tools, "call", lambda *a, **k: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("declare-"):
                assert "operation-contracts" not in {row["path"] for row in evidence}
                assert "sealed-static-collaborators" in {row["path"] for row in evidence}
                typedefs = json.loads(next(row["text"] for row in evidence if row["path"] == "typedefs-and-fields-in-delivered-source"))
                assert ["HAL_TIM_StateTypeDef", "State"] in typedefs["TIM_HandleTypeDef"][0]["fields"]
                assert "HAL_TIM_STATE_RESET" in typedefs["HAL_TIM_StateTypeDef"][0]["enumerators"]
                source_nodes = json.loads(next(row["text"] for row in evidence if row["path"] == "sealed-structural-elements"))
                assert {node["name"] for node in source_nodes} >= {op, "HAL_TIM_StateTypeDef", "TIM_HandleTypeDef"}
                assert verify({"elements": [{"kind": "type", "name": "HAS_StateTypeDef", "members": []}]})[0].startswith(
                    "SWE3_DIAGRAM_SOURCE_DECLARATION"
                )
                assert verify({"elements": [{**extra, "name": op}]})[0].startswith("SWE3_DIAGRAM_DUPLICATE_ELEMENT")
                assert verify({"elements": [authored_unit, {**authored_unit, "members": ["Different scope"]}]})[0].startswith(
                    "SWE3_DIAGRAM_DUPLICATE_ELEMENT"
                )
                distinct = {**extra, "name": "External helper"}
                assert verify({"elements": [extra, extra, distinct, distinct]}) == [
                    "SWE3_DIAGRAM_DUPLICATE_ELEMENT:Counter mode",
                    "SWE3_DIAGRAM_DUPLICATE_ELEMENT:External helper",
                ]
                assert verify({"elements": [{**extra, "members": ["HAS_StatusTypeDef"]}]})[0].startswith(
                    "SWE3_DIAGRAM_UNDECLARED_TYPE"
                )
                answer = {"elements": [authored_unit, extra, {"kind": "unit", "name": op, "members": []}]}
            else:
                assert "operation-contracts" in {row["path"] for row in evidence}
                assert verify({**links, "relationships": [{**links["relationships"][0], "relationship": "uses HAS_StateTypeDef"}]})
                rejected = verify({**links, "relationships": [{**links["relationships"][0], "relationship": "writes HAS_STATE_RESET"}]})
                assert rejected[0].startswith("SWE3_VENDOR_IDENTIFIER:HAS_STATE_RESET:")
                answer = links
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.design_view(Author(), {"id": "SWU-HAL-10", "responsibility": "Base lifecycle"}, "static",
                                {op: {}}, bundle=bundle)
    bound = {row["name"]: row["members"] for row in result["answer"]["elements"]}
    assert bound[op] == [f"HAL_StatusTypeDef {op}(TIM_HandleTypeDef *htim)"]
    assert bound["HAL_TIM_StateTypeDef"] == ["HAL_TIM_STATE_READY", "HAL_TIM_STATE_RESET"]
    assert bound["TIM_HandleTypeDef"] == ["HAL_TIM_StateTypeDef State"]
    assert result["answer"]["elements"][0] == authored_unit
    assert result["answer"]["elements"][-1] == normalized_extra
    assert result["answer"]["relationships"][0]["relationship"] == "Reset state through htim of type TIM_HandleTypeDef *"
    assert links["relationships"][0]["relationship"].endswith("HALLHandle *")


@pytest.mark.parametrize("family", ["Counter", "Serial", "Converter"])
def test_swe3_static_declaration_packet_keeps_authoritative_collaborators(family):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

    op, helper, port = f"HAL_{family}_Reset", f"{family}_Release", f"IF_{family}_CONTROL"
    bundle = {"catalog": {op: {"text": f"void {op}(Handle *handle) {{ {helper}(handle); handle->State=0; }}"}},
              "handoff": {"design": {"interfaces": [{"id": port}, {"id": "IF_UNRELATED"}]}}}
    contracts = {op: {"prerequisites": f"Use {port}.", "behavior": "Long operational description. " * 1000}}
    sources = [tasks.source("scope", "Reset unit"), tasks.source("operation-contracts", contracts),
               tasks.source("sealed-structural-elements", [op])]
    packet = {row["path"]: row["text"] for row in design.static_declaration_sources(sources, bundle, contracts)}
    assert set(packet) == {"scope", "sealed-structural-elements", "sealed-static-collaborators"}
    evidence = json.loads(packet["sealed-static-collaborators"])
    assert evidence == {"accepted_interface_ids": [port], "delivered_references": {
        op: {"calls": [helper], "referenced_members": ["State"]},
    }}
    assert sum(len(row.encode()) for row in packet.values()) < len(sources[1]["text"].encode()) // 10


@pytest.mark.parametrize("family", ["Counter", "Serial", "Converter"])
def test_swe3_static_repair_proposes_removing_only_unbound_optional_helpers(family):
    from forge_factory.lrtx import swe3_design as design

    alias = f"{family}_UnsupportedCallback"
    optional = {"kind": "helper", "name": alias, "members": []}
    supported = {"kind": "helper", "name": f"{family}_Reset", "members": []}
    register = {"kind": "register", "name": f"{family}_Control", "members": ["Enable"]}
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact sealed C or architecture identifier"
    assert design.unsupported_static_helpers({"elements": [optional, supported, register]}, [issue]) == {
        "elements": [supported, register],
    }
    assert design.unsupported_static_helpers({"elements": [optional, optional]}, [issue]) is None
    assert design.unsupported_static_helpers({"elements": [{**optional, "members": ["Callback"]}]}, [issue]) is None
    assert design.unsupported_static_helpers({"elements": [optional, {**register, "members": [alias]}]}, [issue]) is None
    assert design.unsupported_static_helpers({"elements": [optional, register]},
                                             [issue, "SWE3_DIAGRAM_DUPLICATE_ELEMENT:Control"]) is None


def test_swe3_static_declaration_rejects_an_inverted_single_bit_idempotence_note(tmp_path, monkeypatch):
    from hashlib import sha256
    import json

    from forge_factory.lrtx import swe3_design as design, tools

    enable, disable = "LL_TIM_EnableCounter", "LL_TIM_DisableCounter"
    header = (
        "#define SET_BIT(REG, BIT) ((REG) |= (BIT))\n"
        "#define CLEAR_BIT(REG, BIT) ((REG) &= ~(BIT))\n"
        "#define TIM_CR1_CEN_Msk (0x1UL << TIM_CR1_CEN_Pos)\n"
        "#define TIM_CR1_CEN TIM_CR1_CEN_Msk\n"
    )
    (tmp_path / "device.h").write_text(header)
    signature = {"returns": "void", "params": [{"name": "TIMx", "type": "TIM_TypeDef *"}]}
    code = {op: {"text": f"void {op}(TIM_TypeDef *TIMx) {{ {macro}(TIMx->CR1, TIM_CR1_CEN); }}"}
            for op, macro in ((enable, "SET_BIT"), (disable, "CLEAR_BIT"))}
    api = "\n".join(v["text"] for v in code.values())
    (tmp_path / "api.h").write_text(api)
    bundle = {
        "source": tmp_path, "delivery": {"files": [{"path": name, "sha256": sha256(text.encode()).hexdigest()}
                                                  for name, text in (("device.h", header), ("api.h", api))]},
        "handoff": {"design": {}},
        "functions": {enable: signature, disable: signature},
        "catalog": code,
    }
    note = "real precondition CR1.CEN==1 (counter enabled); idempotent no-op when already 0"
    nodes = [{"name": name, "kind": "operation", "members": [note]} for name in ("EnableCounter", disable)]
    fixed_note = "See the LL_TIM_EnableCounter contract for call prerequisites. SET_BIT preserves CR1.CEN when it is already 1 " \
                 "and still performs a read-modify-write."
    corrected = {**nodes[0], "members": [fixed_note]}
    links = {"rationale": "Calls are independently scoped.", "relationships": [
        {"source": "EnableCounter", "target": disable, "relationship": "Share the counter bit"},
    ]}
    monkeypatch.setattr(design, "render_diagram", lambda _: b"<svg></svg>")
    monkeypatch.setattr(tools, "call", lambda *a, **k: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("declare-"):
                declaration = {"elements": nodes}
                assert not verify(declaration)
                return {"answer": declaration, "receipt_sha256": "declaration"}
            if task.startswith("correct-"):
                assert schema["properties"]["member"]["enum"] == [fixed_note]
                assert verify({"member": note})
                assert not verify({"member": fixed_note})
                return {"answer": {"member": fixed_note}, "receipt_sha256": "focused-bit-note"}
            frozen = json.loads(next(row["text"] for row in evidence if row["path"] == "declared-elements"))
            assert frozen["elements"] == [corrected, nodes[1]]
            assert not verify(links)
            return {"answer": links, "receipt_sha256": "links"}

    answer = design.design_view(Author(), {"id": "SWU-LL-13", "responsibility": "Counter lifecycle"}, "static",
                                {enable: {}, disable: {}}, bundle=bundle)
    assert answer["answer"]["elements"] == [corrected, nodes[1]]
    assert answer["declaration_repair_receipts"] == ["focused-bit-note"]
    oracle = {"statement": f"When the configured timer is passed, the {enable} function shall set CR1.CEN.",
              "oracle": "Only the mask-aligned bit differs from the pre-read value."}
    assert design.specification_behavior_issues(bundle, enable, oracle, None) == [
        "SWE3_USPEC_ORACLE_BIT_CHANGE:CR1.CEN:SET_BIT preserves the bit value when it is already 1. Allow zero bits to differ.",
    ]
    fixed_oracle = {**oracle, "oracle": "At most the mask-aligned bit differs from the pre-read value."}
    assert not design.specification_behavior_issues(bundle, enable, fixed_oracle, None)
    conditional = {**oracle, "statement": f"When CR1.CEN == 0, the {enable} function shall set CR1.CEN."}
    assert not design.specification_behavior_issues(bundle, enable, conditional, None)


@pytest.mark.parametrize(("operation", "mask", "macro", "expansion"), [
    ("LL_TIM_EnableCounter", "TIM_CR1_CEN", "SET_BIT", "((REG) |= (BIT))"),
    ("LL_SPI_Disable", "SPI_CR1_SPE", "CLEAR_BIT", "((REG) &= ~(BIT))"),
])
def test_swe3_specification_cannot_deny_the_read_in_a_verified_compound_assignment(
    tmp_path, operation, mask, macro, expansion,
):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design

    code = {"text": f"void {operation}(Registers *instance) {{ {macro}(instance->CR1, {mask}); }}"}
    header = f"#define {macro}(REG, BIT) {expansion}\n#define {mask} {mask}_Msk\n"
    header += f"#define {mask}_Msk (1UL << {mask}_Pos)\n{code['text']}\n"
    (tmp_path / "device.h").write_text(header)
    bundle = {"source": tmp_path, "functions": {operation: {}}, "catalog": {operation: code},
              "delivery": {"files": [{"path": "device.h", "sha256": sha256(header.encode()).hexdigest()}]}}
    subject = f"The {operation} function shall "
    item = {"statement": subject + "issue exactly one store to instance->CR1 and perform no read of CR1.",
            "oracle": "A capture shows exactly one WRITE to instance->CR1 and no READ of CR1."}
    assert design.specification_behavior_issues(bundle, operation, item, code) == [
        f"SWE3_USPEC_REGISTER_READ:CR1:{macro} uses the current register value in a compound assignment.",
    ]
    for statement in (
        subject + "write the updated CR1 value once using its pre-read value.",
        subject + "perform no additional reads of CR1 after its compound assignment.",
        subject + "update CR1 without reading CR2.",
    ):
        valid = {"statement": statement, "oracle": "Observe the scoped register operations."}
        assert not design.specification_behavior_issues(bundle, operation, valid, code)
    literal_store = {"text": f"void {operation}(Registers *instance) {{ instance->CR1 = {mask}; }}"}
    bundle["catalog"][operation] = literal_store
    assert not design.specification_behavior_issues(bundle, operation, item, literal_store)


@pytest.mark.parametrize(("operation", "mask"), [
    ("LL_TIM_EnableCounter", "TIM_CR1_CEN"), ("LL_SPI_Enable", "SPI_CR1_SPE"),
])
def test_swe3_direct_register_operation_cannot_promise_a_fault_on_undefined_access(tmp_path, operation, mask):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design

    source = f"void {operation}(Registers *instance) {{ SET_BIT(instance->CR1, {mask}); }}"
    header = f"#define SET_BIT(REG, BIT) ((REG) |= (BIT))\n#define {mask} {mask}_Msk\n"
    header += f"#define {mask}_Msk (1UL << {mask}_Pos)\n{source}\n"
    (tmp_path / "device.h").write_text(header)
    code = {"text": source}
    bundle = {"source": tmp_path, "functions": {operation: {}}, "catalog": {operation: code},
              "delivery": {"files": [{"path": "device.h", "sha256": sha256(header.encode()).hexdigest()}]}}
    fault_claim = "A NULL or misaligned instance dereferences the register interface and faults the core."
    item = {"statement": f"If the caller supplies a NULL or misaligned instance pointer, then the {operation} "
                         "function shall dereference the pointer, faulting the core instead of returning a code.",
            "oracle": "Observe the reported CPU fault."}
    issues = design.specification_behavior_issues(bundle, operation, item, code)
    assert len(issues) == 1 and issues[0].startswith("SWE3_DIRECT_POINTER_OUTCOME:")
    assert design.direct_pointer_outcome_issues(bundle, operation, fault_claim) == issues
    assert not design.direct_pointer_outcome_issues(
        bundle, operation, "A NULL or misaligned instance is outside the call domain and may cause a processor fault.",
    )
    assert not design.direct_pointer_outcome_issues(
        bundle, operation, "A NULL or misaligned pointer might fault the core in a particular platform configuration.",
    )
    guarded = {"text": f"void {operation}(Registers *instance) {{ if (instance == NULL) cpu_trap(); "
                       f"SET_BIT(instance->CR1, {mask}); }}"}
    bundle["catalog"][operation] = guarded
    assert not design.direct_pointer_outcome_issues(bundle, operation, fault_claim)


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_swe3_direct_member_read_cannot_promise_a_platform_fault(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_GetState"
    parameter = {"name": "handle", "type": f"const {family}_Handle *"}
    source = f"int {operation}({parameter['type']}handle) {{ return handle->state; }}"
    bundle = {"functions": {operation: {"params": [parameter]}}, "catalog": {operation: {"text": source}}}
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    clean = {"parameters": [{"name": "handle", "direction": "in", "domain": parameter["type"], "constraints": "Valid handle"}],
             "ordered_behavior": ["Read the state member."], "failure_paths": "A NULL handle is outside the call domain."}
    claims = ("A NULL pointer dereferences into a hard fault.", "Passing a NULL handle produces a hard fault.")

    class Author:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author" and task == "design-" + operation
            for updated in ({"failure_paths": claims[0]}, {"verification_observations": [claims[1]]}):
                issue, = verify({**clean, **updated})
                assert issue.startswith("SWE3_DIRECT_POINTER_OUTCOME:")
            assert not verify(clean)
            return {"answer": clean}

    assert design.design_operation(Author(), bundle, {}, operation)["answer"] == clean
    assert not design.direct_pointer_outcome_issues(bundle, operation, "A NULL handle might cause a hard fault.")
    assert not design.direct_pointer_outcome_issues(bundle, operation, "A NULL handle does not cause a hard fault here.")
    guarded = source.replace("return handle->state;", "if (!handle) return 0; return handle->state;")
    bundle["catalog"][operation]["text"] = guarded
    assert not design.direct_pointer_outcome_issues(bundle, operation, *claims)


@pytest.mark.parametrize("operation", ["LL_TIM_EnableCounter", "LL_SPI_Enable"])
def test_swe3_placeholder_schema_output_cannot_become_a_unit_specification(operation):
    from forge_factory.lrtx import swe3_design as design

    item = {"statement": f"When <string>, the {operation} function shall <string>.",
            "oracle": "<string>", "authority": "<STRING>", "requirements": ["SWR-003"]}
    assert design.specification_issues(operation, {"SWR-003"}, {"items": [item]}) == [
        "SWE3_USPEC_SCHEMA_PLACEHOLDER:1:replace the placeholders in statement, oracle, authority with source-backed text",
    ]
    actual = {**item, "statement": f"When x < limit, the {operation} function shall enable the peripheral.",
              "oracle": "Read the enable bit.", "authority": "Delivered header <string.h> and accepted call contract."}
    assert not design.specification_issues(operation, {"SWR-003"}, {"items": [actual]})


@pytest.mark.parametrize("operation", ["HAL_TIM_Base_DeInit", "HAL_SPI_DeInit"])
@pytest.mark.parametrize("compound", [False, True])
def test_swe3_amendment_splits_only_when_resolving_the_assigned_obligation(tmp_path, monkeypatch, operation, compound):
    from forge_factory.lrtx import swe3_design as design

    parent = "SWR-003"
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": parent}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    released = {
        "form": "while", "condition": "the handle holds the lock",
        "response": "release the handle lock", "oracle": "Observe the unlocked handle state.",
        "authority": f"Delivered C implementation of {operation}", "requirements": [parent],
    }
    initial = {**released, "form": "complex", "condition": "While the handle holds the lock, where locking is enabled"}
    unrelated = {**released, "response": "clear the control register", "oracle": "Read the cleared register."}
    repaired = {"items": [released]}
    if compound:
        initial = {**released, "response": f"release the handle lock and the {operation} function shall clear the control register"}
        repaired["items"].append(unrelated)

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            proposal = task.startswith("propose-")
            answer = {"items": [initial]} if proposal else repaired
            if not proposal and not compound:
                assert schema["properties"]["items"]["maxItems"] == 1
                assert verify({"items": [released, unrelated]}) == [
                    "SWE3_USPEC_AMENDMENT_SCOPE:fix the assigned obligation without introducing other behaviors",
                ]
            if not proposal and compound:
                assert "maxItems" not in schema["properties"]["items"]
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    assert design.spec_operation(Author(), {}, {}, operation, {"answer": {}})["answer"] == {
        "items": [design.spec_item(operation, row) for row in repaired["items"]],
    }


@pytest.mark.parametrize("operation", ["LL_TIM_DisableCounter", "LL_SPI_Disable"])
@pytest.mark.parametrize("explicit", [False, True])
def test_swe3_single_condition_binding_repairs_the_form_without_rewriting_the_obligation(
    tmp_path, monkeypatch, operation, explicit,
):
    from forge_factory.lrtx import swe3_design as design

    parent = "SWR-003"
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": parent}]})
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    condition = "the device is enabled, the peripheral clock is active, and at least one other control bit is set"
    original = {
        "form": "complex", "condition": "While " + condition if explicit else condition,
        "response": "clear the enable bit without changing the other control bits",
        "oracle": "Read both values before and after the operation.", "authority": f"Delivered C implementation of {operation}",
        "requirements": [parent],
    }

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("propose-"):
                answer = {"items": [original]}
            else:
                assert task == f"bind-uspec-form-{operation}-1"
                assert schema["required"] == ["form"]
                forms = schema["properties"]["form"]["enum"]
                assert forms == (["while"] if explicit else ["when", "while", "where", "if"])
                assert verify({"form": "complex"})[0].startswith("SWE3_USPEC_FORM_SELECTION")
                answer = {"form": "while"}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), {}, {}, operation, {"answer": {}})
    assert result["answer"] == {"items": [design.spec_item(operation, {**original, "form": "while"})]}
    assert result["correction_receipts"] == [f"bind-uspec-form-{operation}-1"]
    assert not design.single_ears_forms("Where the option is enabled, when the device is called")


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_swe3_static_declaration_retains_the_sealed_operation_over_an_exact_helper_copy(family):
    from forge_factory.lrtx import swe3_design as design, swe3_diagrams as diagrams

    op, typedef = f"LL_{family}_Enable", f"{family}_TypeDef"
    distinct = {"name": "external_helper", "kind": "helper", "members": []}
    unit = {"name": "SWU-LL-07", "kind": "unit", "members": []}
    exact = {"name": op, "kind": "operation", "members": [f"void {op}({typedef} *instance)"]}
    copy = {"name": op, "kind": "helper", "members": [f"void {op}( {typedef} * instance );"]}
    declared = [unit, exact]
    assert design.bind_static_elements([unit, copy, distinct], {}, {}, declared) == [*declared, distinct]
    dotted = f"LL_{family}.Enable"
    dotted_copy = {**copy, "name": dotted, "members": [copy["members"][0].replace(op, dotted)]}
    external = {**distinct, "name": "external.helper", "members": ["CR1.FLAG"]}
    assert design.bind_static_elements([unit, dotted_copy, external], {}, {}, declared) == [*declared, external]
    placeholder = {"name": op, "kind": "unit", "members": []}
    assert design.bind_static_elements([unit, placeholder, external], {}, {}, declared) == [*declared, external]
    assert design.bind_static_elements([{**placeholder, "name": dotted}, external], {}, {}, declared) == [*declared, external]
    informative = {**placeholder, "members": ["Alternative type ownership"]}
    with pytest.raises(ValueError, match="SWE3_DIAGRAM_DUPLICATE_ELEMENT"):
        diagrams.element_names("static", design.bind_static_elements([informative], {}, {}, declared))
    conflict = {**copy, "members": [f"int {op}({typedef} *instance)"]}
    with pytest.raises(ValueError, match="SWE3_DIAGRAM_DUPLICATE_ELEMENT"):
        diagrams.element_names("static", design.bind_static_elements([unit, conflict], {}, {}, declared))
    dotted_conflict = {**conflict, "name": dotted, "members": [conflict["members"][0].replace(op, dotted)]}
    with pytest.raises(ValueError, match="SWE3_DIAGRAM_DUPLICATE_ELEMENT"):
        diagrams.element_names("static", design.bind_static_elements([unit, dotted_conflict], {}, {}, declared))
    assert design.bind_static_elements([copy], {}, {}) == [copy]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_swe3_static_relationship_labels_are_distinct_from_c_identifiers(tmp_path, monkeypatch, family):
    from hashlib import sha256

    from forge_factory.lrtx import swe3_design as design, tools

    op, typedef = f"LL_{family}_Enable", f"{family}_TypeDef"
    uid = "SWU-LL-07"
    header = f"typedef struct {{\n  uint32_t CTRL;\n}} {typedef};\nvoid {op}({typedef} *instance);\n"
    (tmp_path / "device.h").write_text(header)
    bundle = {"source": tmp_path, "functions": {op: {"returns": "void", "params": [
        {"type": f"{typedef} *", "name": "instance"},
    ]}}, "handoff": {"design": {"interfaces": [
        {"id": "IF_TEST_LOCK", "contract": f"{op} does not acquire __CALLER_LOCK."},
    ]}}, "catalog": {op: {"text": header}},
        "delivery": {"files": [{"path": "device.h", "sha256": sha256(header.encode()).hexdigest()}]}}
    links = {"rationale": "Source-backed dependencies.", "relationships": [
        {"source": uid, "target": op, "relationship": "HAS_OPERATION Implements the enable operation."},
        {"source": typedef, "target": "CTRL", "relationship": f"HAS_FIELDS Control register of {family.title()}_TypeDef."},
        {"source": op, "target": typedef, "relationship": f"parameter_INSTANCE = {family.title()} GetType*(in)"},
    ]}
    monkeypatch.setattr(design, "render_diagram", lambda _: b"<svg></svg>")
    monkeypatch.setattr(tools, "call", lambda *a, **k: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("declare-"):
                candidate = {"elements": [{"name": "CTRL", "kind": "register", "members": []}]}
                assert not verify(candidate)
                return {"answer": candidate, "receipt_sha256": "declaration"}
            assert not verify(links)
            invalid = {**links, "relationships": [
                {**links["relationships"][0], "relationship": "HAS_OPERATION writes HAS_STATE_RESET"},
            ]}
            assert verify(invalid) == ["SWE3_VENDOR_IDENTIFIER:HAS_STATE_RESET:use the exact sealed C or architecture identifier"]
            lock_claim = {**links, "relationships": [
                {"source": op, "target": "CTRL", "relationship": "acquires __CALLER_LOCK while accessing the register"},
            ]}
            issue, = verify(lock_claim)
            assert issue.startswith(f"SWE3_LOCK_ACQUISITION_SCOPE:{op}:__CALLER_LOCK:")
            return {"answer": links, "receipt_sha256": "relationships"}

    result = design.design_view(Author(), {"id": uid, "responsibility": "Enable"}, "static", {op: {}}, bundle=bundle)
    assert [row["relationship"] for row in result["answer"]["relationships"]] == [
        "Has operation. Implements the enable operation.", f"Has field. Control register of {typedef}.",
        f"parameter_INSTANCE = {typedef}*(in)",
    ]
    assert result["relationship_receipt"] == "relationships"
    raw = {"source": op, "target": typedef, "relationship": f"parameter_instance = {family.title()} GetType*(in)"}
    protected = [
        {**raw, "target": "CTRL"},
        {**raw, "relationship": raw["relationship"].replace("*", "**")},
        {**raw, "relationship": raw["relationship"].replace("instance", "other")},
        {**raw, "relationship": raw["relationship"] + " requires a different call boundary"},
        {**raw, "relationship": raw["relationship"].replace(f"{family.title()} GetType", "Other_TypeDef")},
    ]
    assert design.bind_static_relationships(
        {"relationships": protected}, bundle["functions"],
        [*result["answer"]["elements"], {"name": "Other_TypeDef", "kind": "type"}], {},
    )["relationships"] == protected


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "FUTURE_DRIVER"])
def test_swe3_direct_lock_claim_agrees_with_operation_specific_interface_and_source(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"Read_{family}"
    code = "void read(void) { read_register(); }"
    bundle = {"handoff": {"design": {"interfaces": [{
        "contract": f"{op} does not acquire __INBOUND_LOCK. The caller may hold __OTHER_LOCK."
    }]}}}
    excluded = design.source_bound_lock_exclusions(bundle, op, code)
    assert excluded == ["__INBOUND_LOCK"]
    wrong = "The handler acquires __INBOUND_LOCK before reading state."
    issue, = design.lock_acquisition_issues(op, wrong, excluded)
    assert issue.startswith(f"SWE3_LOCK_ACQUISITION_SCOPE:{op}:__INBOUND_LOCK:")
    assert not design.lock_acquisition_issues(op, "The handler does not acquire __INBOUND_LOCK.", excluded)
    assert not design.lock_acquisition_issues(op, "The caller acquires __INBOUND_LOCK.", excluded)
    assert not design.lock_acquisition_issues(op, wrong.replace("__INBOUND_LOCK", "__OTHER_LOCK"), excluded)
    assert not design.source_bound_lock_exclusions(bundle, f"{op}Alternate", code)
    assert not design.source_bound_lock_exclusions(bundle, op, code.replace("read_register()", "__INBOUND_LOCK(ctx)"))


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "FUTURE_DRIVER"])
def test_swe3_helper_register_claims_use_delivered_writes(tmp_path, family):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_design as design

    op, helper = f"{family}_Start", f"{family}_Configure"
    header = tmp_path / "device.h"
    header.write_text(f"""typedef struct {{
    volatile uint32_t CONTROL;
    volatile uint32_t DATA;
    volatile uint32_t CHANNEL1;
    volatile uint32_t CHANNEL2;
    volatile uint32_t CHANNEL3;
}} {family}_TypeDef;
#define INSTANCE_READY(PERIPH) (((PERIPH) == INSTANCE1) || \\
                               ((PERIPH) == INSTANCE2))
#define SET_BIT(REG, BIT) ((REG) |= (BIT))
""")
    main = f"""void {op}(Handle *handle)
{{
    {helper}(handle->instance, handle->value);
}}
"""
    implementation = f"""static void {helper}({family}_TypeDef *port, uint32_t value)
{{
    uint32_t snapshot;
    snapshot = port->CONTROL;
    if (INSTANCE_READY(port)) {{
        port->DATA = value;
        port->CHANNEL1 = snapshot;
    }}
    SET_BIT(port->CONTROL, ENABLE_FLAG);
}}
"""
    source = tmp_path / "driver.c"
    source.write_text(main + implementation)
    code = {"path": source.name, "text": main, "sha256": sha256_file(source)}
    bundle = {"source": tmp_path, "catalog": {op: code}, "delivery": {"files": [
        {"path": header.name, "sha256": sha256_file(header)}, {"path": source.name, "sha256": code["sha256"]},
    ]}}
    good = {"effects": f"{helper} writes the value into CONTROL/DATA/CHANNEL1."}
    bad = {"effects": f"{helper} places the value into CONTROL/DATA/CHANNEL1-3."}
    assert not design.helper_register_claim_issues(bundle, op, good)
    problem, = design.helper_register_claim_issues(bundle, op, bad)
    assert problem.startswith(f"SWE3_HELPER_REGISTER_SCOPE:{helper}:driver.c#{helper}:L5-L")
    assert "writes only CHANNEL1, CONTROL, DATA through port" in problem
    assert "unsupported effects CHANNEL2, CHANNEL3" in problem
    assert design.helper_register_claim_issues(bundle, op, {"ordered_behavior": [f"{helper} writes CONTROL/CHANNEL2."]})
    assert not design.helper_register_claim_issues(bundle, op, {"effects": f"{helper} reads CONTROL/DATA/CHANNEL1-3."})
    assert not design.helper_register_claim_issues(bundle, op, {"effects": f"{helper} writes no values into CONTROL/CHANNEL2."})
    assert not design.helper_register_claim_issues(bundle, op, {"effects": f"Unrelated fills CONTROL/DATA/CHANNEL1-3."})
    assert not design.helper_register_claim_issues(bundle, op, {"effects": f"{helper} writes the value into CONTROL/FLAGS."})

    for indirect in ("external_write(port);", "another_instance->CHANNEL2 = value;"):
        source.write_text(main + implementation.replace("SET_BIT", f"{indirect}\n    SET_BIT"))
        code["sha256"] = sha256_file(source)
        bundle["delivery"]["files"][1]["sha256"] = code["sha256"]
        assert not design.helper_register_claim_issues(bundle, op, {"effects": f"{helper} writes CONTROL/CHANNEL2."})


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "FUTURE_DRIVER"])
def test_swe3_containment_uses_the_sealed_operation_declaration(family):
    from forge_factory.lrtx import swe3_design as design

    uid, op = "SWU-LL-07", f"LL_{family}_Read"
    response, unknown = f"{family}_StateTypeDef", f"{family}_StatteTypeDef"
    signature = {"returns": response, "params": [{"type": "const DriverTypeDef *", "name": "instance"}]}
    elements = [
        {"name": uid, "kind": "unit", "members": []},
        {"name": op, "kind": "operation", "members": [f"{response} {op}(const DriverTypeDef *instance)"]},
    ]
    edge = {"source": uid, "target": op, "relationship": f"contains; sig: {unknown} {op}(const DriverTypeDef)"}
    out = design.bind_static_relationships({"relationships": [edge]}, {op: signature}, elements, {})
    assert out["relationships"] == [{**edge, "relationship": "contains"}]
    assert response in elements[1]["members"][0]
    for protected in (
        {**edge, "relationship": edge["relationship"].replace("contains", "exports a different ABI")},
        {**edge, "relationship": edge["relationship"].replace(op, f"{op}Other")},
        {**edge, "relationship": edge["relationship"] + "; available after initialization"},
        {**edge, "source": op, "target": uid},
    ):
        out = design.bind_static_relationships({"relationships": [protected]}, {op: signature}, elements, {})
        assert out["relationships"] == [protected]


def test_swe3_static_relationship_task_gets_frozen_members_with_exact_vendor_type_spelling(tmp_path, monkeypatch):
    import json
    from forge_factory.lrtx import swe3_design as design, tools

    op = "LL_TIM_EnableCounter"
    unit = {"id": "SWU-LL-13", "responsibility": "Counter enable"}
    bundle = {"functions": {op: {"returns": "void", "params": [{"name": "TIMx", "type": "TIM_TypeDef *"}]}}}
    declaration = {"elements": [
        {"name": op, "kind": "operation", "members": ["real parameter TIMx: Tim_TypeDef *"]},
        {"name": "TIM_TypeDef", "kind": "type", "members": ["TIM peripheral"]},
    ]}
    relationships = {"rationale": "Uses the TIM peripheral.", "relationships": [
        {"source": op, "target": "TIM_TypeDef", "relationship": "Accesses the selected timer."},
    ]}
    monkeypatch.setattr(design, "render_diagram", lambda _: b"<svg></svg>")
    monkeypatch.setattr(tools, "call", lambda *a, **k: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("declare-"):
                wrong = {**declaration["elements"][0], "members": ["signature void LL_TIM_EnableCounter(Typedef *TIMx)"]}
                assert verify({"elements": [wrong, declaration["elements"][1]]}) == [
                    "SWE3_DIAGRAM_SIGNATURE_TYPE:LL_TIM_EnableCounter:TIMx:Typedef:use the delivered TIM_TypeDef pointer type",
                ]
                assert not verify(declaration)
                return {"answer": declaration, "receipt_sha256": "original-declaration"}
            fixed = json.loads(next(s["text"] for s in evidence if s["path"] == "declared-elements"))
            assert fixed["elements"][0]["members"] == ["real parameter TIMx: TIM_TypeDef *"]
            assert not verify(relationships)
            return {"answer": relationships, "receipt_sha256": "relationships"}

    answer = design.design_view(Author(), unit, "static", {op: {}}, bundle=bundle)
    assert declaration["elements"][0]["members"] == ["real parameter TIMx: Tim_TypeDef *"]
    assert answer["declaration_receipt"] == "original-declaration"
    assert answer["answer"]["elements"][0]["members"] == ["real parameter TIMx: TIM_TypeDef *"]


def test_swe3_whole_inspection_receives_inline_measurement_limits_without_fabricated_sizes(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from forge_factory.lrtx import swe2_acceptance, swe3_disposition, swe3_review as review
    from forge_factory.lrtx.swe3_verification import register_observation_evidence

    class ObservedPhaseScope(Exception):
        pass

    uid, op = "SWU-LL-13", "LL_TIM_EnableCounter"
    key = "S3-WH-02"
    unit = {"id": uid, "operations": [{"operation": op}]}
    path = "software/ll/stm32n6xx_ll_tim.h"
    bundle = {"catalog": {op: {"path": path, "locator": "L1741-L1750", "text": "inline C fixture"}},
              "manifest": {"target": "TIM"}, "requirements": {},
              "handoff": {"design": {"upstream_assumptions": [], "deviations": [], "interfaces": [], "analyses": []}}}
    inventory = {op: {"function": "void LL_TIM_EnableCounter(TIM_TypeDef *TIMx)",
                      "detailed_design": {"effects": "enable counting", "concurrency": "caller allocation"}}}
    iso = {k: [] for k in ("design_properties", "notations", "implementation", "implementation_properties", "coding_guidelines")}
    profile = {"asil_b_design_practices": iso, "per_unit": [], "settings": {},
               "uspec_quality": {"individual": [], "set": []}, "whole_detailed_design": [key]}
    facts = {"header_defined_operations": {op: path}, "translation_units": [], "limits": "Caller build required."}
    order = {"units": [unit], "pilot_operations": [op], "scope_count": 1, "total_operations": 2, "upstream_order": "WO-ARCH",
             "input_receipt": "sealed-architecture", "acceptance_evidence_version": 1}
    art = tmp_path / "workproducts/SWE.3"
    art.mkdir(parents=True)
    (art / "detailed_design.md").write_text("Scope links to architecture.")
    monkeypatch.setattr(review, "unit_evidence", lambda *_: {"operations": inventory, "items": {op: {}}, "views": {}})
    monkeypatch.setattr(review, "check_lists", lambda _: {key: "Verify implementation resource evidence."})
    monkeypatch.setattr(swe2_acceptance, "settings", lambda *_: {})
    monkeypatch.setattr(swe3_disposition, "rework_history", lambda *_: [])

    def inspect(_, scope, checks, inputs, **kwargs):
        if scope != "whole":
            return {}
        assert kwargs["first"] == 1
        assert not any(s["path"] == "inherited-assumption-implementation" for s in inputs)
        resources = json.loads(next(s["text"] for s in inputs if s["path"] == "trace-and-tools"))
        assert resources["unit_resource_measurement"] == {uid: facts}
        assert resources["register_map_evidence"] == {
            "artifact": "workproducts/SWE.3/verification/vendor-checks.json",
            "native_verdict": "PASS", "compiled_probe_status": "PASS", "compiled_probes": 2,
            "recorded_observations": ["FIELD_NOT_IN_RM:SPI_CR1_VENDOR_MASK"], "blocking_findings": [],
        }
        assert checks[0][0] == key and "do not infer zero" in checks[0][1]
        raise ObservedPhaseScope

    monkeypatch.setattr(review, "inspect", inspect)
    register = register_observation_evidence({
        "verdict": "PASS", "report": {"build": "PASS", "probes": 2}, "major_findings": [],
        "recorded_findings": ["FIELD_NOT_IN_RM:SPI_CR1_VENDOR_MASK"],
    })
    tools = {"summary": {"register_map_evidence": register}, "baseline": "frozen-baseline",
             "by_unit": {uid: {"resource_measurement": facts}}}
    with pytest.raises(ObservedPhaseScope):
        review.review_all(tmp_path, tmp_path, order, bundle, profile, SimpleNamespace(run=tmp_path), tools, lambda *a, **k: None)


@pytest.mark.parametrize(("operation", "typo", "parameter_type", "type_typo"), [
    ("LL_TIM_EnableCounter", "LL_tim_EnableCounter", "TIM_TypeDef", "Tim_TypeDef"),
    ("LL_SPI_Enable", "LL_spi_Enable", "SPI_TypeDef", "Spi_TypeDef"),
])
def test_author_preserves_delivered_identifier_case_in_oracles_and_parameter_domains(operation, typo, parameter_type, type_typo):
    from forge_factory.lrtx import swe3_design as design

    bundle = {"functions": {operation: {}}}
    item = {"statement": f"The {operation} function shall return void.", "oracle": f"Call {typo} and observe the return."}
    assert design.specification_behavior_issues(bundle, operation, item, None) == [
        f"SWE3_USPEC_ORACLE_SYMBOL_CASE:{typo}:use the exact delivered identifier {operation}",
    ]
    assert not design.specification_behavior_issues(bundle, operation, {**item, "oracle": f"Call {operation}."}, None)
    declared_variant = {"functions": {operation: {}, typo: {}}}
    assert not design.specification_behavior_issues(declared_variant, operation, item, None)

    signature = {"params": [{"name": "instance", "type": f"const {parameter_type} *"}]}
    domain = f"{type_typo} * pointing to an allocated register block."
    assert design.parameter_type_case_issues(signature, [{"name": "instance", "domain": domain}]) == [
        f"SWE3_PARAMETER_TYPE_CASE:{type_typo}:use the exact delivered identifier {parameter_type}",
    ]
    correct_domain = domain.replace(type_typo, parameter_type)
    assert not design.parameter_type_case_issues(signature, [{"name": "instance", "domain": correct_domain}])


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_author_checks_case_of_delivered_macro_invocations_without_a_family_prefix_rule(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Reset"
    exact, alias = f"{family}_STATE_SET_ALL", f"{family}_STATE_SET_all"
    code = {"text": f"void {operation}(void) {{ {exact}(object, 0); }}", "path": "driver.c", "locator": operation}
    row = {"statement": f"The operation shall execute {alias}.", "oracle": f"Observe the call to {alias}."}
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {exact}"
    assert design.specification_behavior_issues({}, operation, row, code) == [issue]
    assert not design.specification_behavior_issues({}, operation, {key: value.replace(alias, exact) for key, value in row.items()}, code)
    assert not design.specification_behavior_issues({}, operation, row, {**code, "support": [{"text": f"#define {alias}(a,b) 0"}]})
    unused = {**code, "text": f"void {operation}(void) {{ /* {exact}(object, 0); */ }}"}
    assert not design.specification_behavior_issues({}, operation, row, unused)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_uspec_citations_use_the_delivered_callable_and_constant_indices(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"Driver_{family}_Stop"
    callee, alias = f"{family}_DMA_Abort", f"{family}_Dma_Abort"
    indices = [f"{family}_DMA_CH1", f"{family}_DMA_CH2"]
    calls = [f"{callee}(handle->buffers[{index}])" for index in indices]
    absent = "MISSING_DMA_CHx"
    code = {"text": f"void {operation}(Handle *handle) {{ {calls[0]}; {calls[1]}; }}",
            "path": "software/driver.c", "locator": f"{operation}:L10-L14"}
    item = {"authority": f"Delivered source calls {calls[0]}.", "oracle": f"Observe {calls[1]}.",
            "statement": f"The {operation} function shall call {callee} for each selected channel."}
    authority = {**item, "authority": item["authority"].replace(callee, alias).replace(indices[0], absent)}
    issues = design.specification_authority_issues({}, operation, authority, code)
    assert f"SWE3_USPEC_AUTHORITY_UNRESOLVED:{alias}:use the exact delivered identifier {callee}" in issues
    assert any(issue.startswith(f"SWE3_USPEC_CALL_INDEX:{absent}:") and all(index in issue for index in indices)
               for issue in issues)
    oracle = {**item, "oracle": item["oracle"].replace(indices[1], absent)}
    issue, = design.specification_behavior_issues({}, operation, oracle, code)
    assert issue.startswith(f"SWE3_USPEC_CALL_INDEX:{absent}:")
    assert not design.specification_authority_issues({}, operation, item, code)
    assert not design.specification_behavior_issues({}, operation, item, code)
    for selector in ("selected", "index_map[selected]"):
        dynamic = {**code, "text": code["text"].replace(indices[1], selector)}
        assert not design.specification_behavior_issues({}, operation, oracle, dynamic)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_uspec_oracle_source_range_is_bound_to_the_evidenced_c_excerpt(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"Driver_{family}_Read"
    source = {"text": f"void {op}(void) {{ Observe(); }}", "path": "software/driver.c", "locator": f"{op}:L50-L70"}
    oracle = "Observe the read. Locator: reference manual L40-L75; source register load L40-L75."
    item = {"statement": f"The {op} function shall read the selected register.",
            "authority": f"{op} register load L50-L70", "oracle": oracle}
    issue, = design.specification_behavior_issues({}, op, item, source)
    assert issue.startswith("SWE3_USPEC_ORACLE_REFERENCE:L40-L75:") and source["locator"] in issue
    correct = {**item, "oracle": oracle.replace("source register load L40-L75", "source register load L55-L56")}
    assert not design.specification_behavior_issues({}, op, correct, source)
    assert not design.specification_behavior_issues({}, op, {**item, "authority": "Manual section 3."}, source)
    helper = {"text": "void Support(void) {}", "path": "include/helper.h", "locator": "Support:L35-L80"}
    assert not design.specification_behavior_issues({}, op, item, {**source, "support": [helper]})


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_uspec_oracle_delivered_file_and_lines_must_resolve_to_one_excerpt(family):
    from forge_factory.lrtx import swe3_design as design

    op = f"Driver_{family}_Read"
    name = f"vendor_{family.lower()}_driver.c"
    wrong_file = name.replace("_driver", "")
    helper = {"text": "void Support(void) {}", "path": "include/helper.h", "locator": "Support:L10-L30"}
    source = {
        "text": f"void {op}(void) {{ Observe(); }}", "path": f"software/{name}",
        "locator": f"{op}:L50-L70", "support": [helper],
    }
    item = {
        "statement": f"The {op} function shall read the selected register.",
        "authority": f"software/{name}#{op}:L50-L70",
        "oracle": f"Observe the read. Locator: configured unit test, delivered {name}:L65; "
                  "delivered helper.h#Support:L12-L20.",
    }
    assert not design.specification_behavior_issues({}, op, item, source)
    for bad_locator in (f"{wrong_file}:L65", f"{name}:L20", "helper.h:L65"):
        broken = {**item, "oracle": item["oracle"].replace(f"{name}:L65", bad_locator)}
        issue, = design.specification_behavior_issues({}, op, broken, source)
        assert issue.startswith(f"SWE3_USPEC_ORACLE_REFERENCE:{bad_locator}:") and source["path"] in issue
    test_only = {**item, "oracle": f"Observe the read. Locator: unit test {wrong_file}:L65."}
    assert not design.specification_behavior_issues({}, op, test_only, source)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_uspec_requires_the_source_return_literal_in_its_response_and_oracle(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Reset"
    actual, invented = "RESULT_OK", "RESULT_STATUS_OK"
    code = {"text": f"Status {operation}(void) {{ return {actual}; }}", "path": "driver.c", "locator": operation}
    item = {"statement": f"The operation shall return {invented}.", "oracle": f"Capture the returned Status and assert it equals {invented}."}
    fixed = {field: text.replace(invented, actual) for field, text in item.items()}
    for candidate in (item, {**fixed, "statement": item["statement"]}, {**fixed, "oracle": item["oracle"]}):
        issue, = design.specification_behavior_issues({}, operation, candidate, code)
        assert issue.startswith(f"SWE3_USPEC_UNSUPPORTED_RETURN:{invented}:") and actual in issue
    assert not design.specification_behavior_issues({}, operation, fixed, code)
    assert not design.specification_behavior_issues({}, operation, {**fixed, "statement": f"The operation shall not return {invented}."}, code)
    tail_oracle = "The sole return statement yields RESULT_STATUS_OK. Assert no statement in the body stores or returns RESULT_ERROR or RESULT_BUSY."
    issue, = design.uspec_return_claim_issues(code["text"], {**fixed, "oracle": tail_oracle})
    assert issue.startswith(f"SWE3_USPEC_UNSUPPORTED_RETURN:{invented}:")
    assert not design.uspec_return_claim_issues(code["text"], {**fixed, "oracle": tail_oracle.replace(invented, actual)})
    for negative in (
        "Assert the result equals RESULT_OK and assert no branch returns RESULT_ERROR, RESULT_TIMEOUT or RESULT_BUSY.",
        "Verify no path in this function returns RESULT_ERROR.",
    ):
        assert not design.uspec_return_claim_issues(code["text"], {**fixed, "oracle": negative})
    positive = "If no branch is taken the function returns RESULT_ERROR."
    issue, = design.uspec_return_claim_issues(code["text"], {**fixed, "oracle": positive})
    assert issue.startswith("SWE3_USPEC_UNSUPPORTED_RETURN:RESULT_ERROR:")
    multiple = {**code, "text": f"Status {operation}(void) {{ if (flag) return {actual}; return {invented}; }}"}
    assert not design.specification_behavior_issues({}, operation, item, multiple)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_uspec_validates_the_return_domain_of_an_initialized_local_status(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start"
    code = (f"Status {operation}(void) {{ Status result = RESULT_OK; if (busy) return RESULT_BUSY; "
            "if (invalid) result = RESULT_ERROR; return result; }")
    item = {"statement": f"When busy, the {operation} function shall return UNKNOWN_BUSY.",
            "oracle": "UNKNOWN_BUSY is returned before the register is written."}
    corrected = {field: text.replace("UNKNOWN_BUSY", "RESULT_BUSY") for field, text in item.items()}
    assert design.finite_return_statuses(code) == {"RESULT_OK", "RESULT_BUSY", "RESULT_ERROR"}
    for candidate in (item, {**corrected, "oracle": item["oracle"]}, {**corrected, "statement": item["statement"]}):
        issue, = design.uspec_return_claim_issues(code, candidate)
        assert issue.startswith("SWE3_USPEC_UNSUPPORTED_RETURN:UNKNOWN_BUSY:") and "RESULT_BUSY" in issue
    assert not design.uspec_return_claim_issues(code, corrected)
    assert not design.uspec_return_claim_issues(code, {
        **corrected, "statement": f"When busy, the {operation} function shall never return UNKNOWN_BUSY.",
    })
    external = code.replace("return result;", "externally_update(&result); return result;")
    assert not design.finite_return_statuses(external)
    assert not design.uspec_return_claim_issues(external, item)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_uspec_normative_assertion_requires_an_approved_enabled_build(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start"
    code = {"text": "assert_param(channel); return RESULT_OK;"}
    item = {"statement": f"When the assert-enabled variant is built (USE_FULL_ASSERT), the {operation} function shall "
                         "invoke assert_failed for an invalid channel."}
    approved = {"assert_param_effect": "NO_OP"}
    monkeypatch.setattr(design, "assertion_evidence", lambda *_: (approved, []))
    issue, = design.assertion_build_scope_issues({}, item, code)
    assert issue.startswith("SWE3_USPEC_ASSERTION_BUILD_SCOPE:")
    described = {"statement": f"When assert_param is compiled so that an invalid channel invokes assert_failed, "
                             f"the {operation} function shall invoke assert_failed before writing state."}
    assert design.assertion_build_scope_issues({}, described, code) == [issue]
    enter = {"statement": f"When an assertion-enabled build is used and the capacity is invalid, the {operation} "
                          "function shall enter assert_failed and retain the prior state."}
    terminate = {**enter, "statement": enter["statement"].replace("enter assert_failed", "terminate via assert_failed")}
    assert design.assertion_build_scope_issues({}, enter, code) == [issue]
    assert design.assertion_build_scope_issues({}, terminate, code) == [issue]
    negative = {"statement": item["statement"].replace("shall invoke", "shall never invoke")}
    assert not design.assertion_build_scope_issues({}, negative, code)
    assert not design.assertion_build_scope_issues(
        {}, {"statement": described["statement"].replace("shall invoke", "shall never invoke")}, code,
    )
    alternate_oracle = {**negative, "oracle": "Compile the unit with USE_FULL_ASSERT defined and call the operation."}
    assert design.assertion_build_scope_issues({}, alternate_oracle, code) == [issue]
    direct = {"text": code["text"] + "assert_failed(__FILE__, __LINE__);"}
    assert not design.assertion_build_scope_issues({}, item, direct)
    assert not design.assertion_build_scope_issues({}, described, direct)
    assert not design.assertion_build_scope_issues({}, enter, direct)
    approved["assert_param_effect"] = "CHECK_SELECTED_DEFINITION"
    assert not design.assertion_build_scope_issues({}, item, code)
    assert not design.assertion_build_scope_issues({}, described, code)
    assert not design.assertion_build_scope_issues({}, enter, code)
    assert not design.assertion_build_scope_issues({}, alternate_oracle, code)


@pytest.mark.parametrize("family", ["TIM", "SPI", "FUTURE_DRIVER"])
def test_uspec_noop_assertion_variant_cannot_claim_an_enabled_expansion(monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start"
    code = {"text": "assert_param(channel); return RESULT_OK;"}
    enabled, inert = "(expr) ? (void)0U : assert_failed", "(void)0U"
    condition = f"If the approved no-op assert variant (assert_param compiles to {enabled})"
    item = {"statement": f"{condition}, then the {operation} function shall continue past the guard.",
            "oracle": "Observe that the guard emits no call."}
    approved = {"assert_param_effect": "NO_OP"}
    monkeypatch.setattr(design, "assertion_evidence", lambda *_: (approved, []))
    issue, = design.assertion_build_scope_issues({}, item, code)
    assert issue.startswith("SWE3_USPEC_ASSERTION_BUILD_SCOPE:")
    corrected = {**item, "statement": item["statement"].replace(enabled, inert)}
    assert not design.assertion_build_scope_issues({}, corrected, code)
    assert not design.assertion_build_scope_issues(
        {}, {**item, "statement": item["statement"].replace("compiles to", "does not compile to")}, code,
    )
    wrong_oracle = {**corrected, "oracle": f"In the no-op assertion build (`assert_param` expands to {enabled})."}
    assert design.assertion_build_scope_issues({}, wrong_oracle, code) == [issue]
    assert design.assertion_build_scope_issues({}, item, {"text": code["text"] + "assert_failed(__FILE__, __LINE__);"}) == [issue]
    approved["assert_param_effect"] = "CHECK_SELECTED_DEFINITION"
    assert not design.assertion_build_scope_issues({}, item, code)


def test_full_whole_design_packets_keep_every_criterion_and_unabridged_boundary_contract(monkeypatch):
    import json
    from copy import deepcopy
    from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks
    from forge_factory.lrtx.swe3_handoff import review_profile

    checks = [(key, key) for key in review_profile()["whole_detailed_design"]]
    units = {
        "SWU-HAL-10": {"public_interfaces": {"HAL_TIM_Base_Init": {"signature": "HAL_StatusTypeDef",
                        "effects": "program the shared counter", "concurrency": "no concurrent register writes"}}},
        "SWU-LL-13": {"public_interfaces": {"LL_TIM_EnableCounter": {"signature": "void",
                        "effects": "enable the shared counter", "concurrency": "caller excludes concurrent access"}}},
    }
    for record in units.values():
        record.update(verdicts=[
            {"check": "S3-DD-02", "status": "PASS", "evidence": "original-boundary-review"},
            {"check": "S3-SP-01", "status": "FINDING", "evidence": "original-uspec-review"},
            {"check": "S3-VE-03", "status": "JUSTIFIED", "evidence": "original-correction-scope"},
        ], method_open=[], view_fingerprints={"sequence": "sealed-view"}, implementation_fingerprints={"code": "sealed-code"})

    def sources(baseline, model_units, pilot=()):
        return [tasks.source("handoff", {
            "candidate_baseline": baseline, "input_receipt": "same-architecture-receipt", "pilot": pilot,
        }), tasks.source("trace-and-tools", {
            "counts": {"operations": 2, "interface_sha256": baseline, "handoff_plan_sha256": baseline},
        })] + [
            tasks.source(path, path) for path in (
                "agreed-architecture", "design-decisions", "set-quality-assessment", "rework-and-handoff-controls",
            )
        ] + [tasks.source(uid, record) for uid, record in model_units.items()]
    architecture = {"interfaces": ["shared counter"], "analyses": "ownership", "deviations": [], "upstream_assumptions": []}
    constraints = [{"affected_operations": ["HAL_TIM_Base_Init"]}]
    seen = []

    def inspector(runner, scope, assigned, evidence, *, first, guided):
        assert scope == "whole"
        assert guided
        ids = [key for key, _ in assigned]
        indexed = {row["path"]: row["text"] for row in evidence}
        seen.append((first, ids, indexed))
        return {key: {"scope": scope, "check": key} for key in ids}

    monkeypatch.setattr(review, "inspect", inspector)
    verdicts = review.inspect_full_design(None, checks, sources("original", units), units, architecture, constraints, guided=True)
    assert set(verdicts) == {key for key, _ in checks}
    assert [first for first, _, _ in seen] == [1, 3, 92, 4]
    assert seen[1][1] == ["S3-WH-01"]
    for uid in units:
        record = json.loads(seen[1][2][uid])
        assert record["public_interfaces"] == units[uid]["public_interfaces"]
        assert record["implementation_fingerprints"] == units[uid]["implementation_fingerprints"]
        assert "concurrency" not in seen[3][2][uid]
    assert "HAL_TIM_Base_Init" in seen[0][2]["inherited-assumption-implementation"]
    assert "LL_TIM_EnableCounter" not in seen[0][2]["inherited-assumption-implementation"]
    assert "LL_TIM_SetEncoderMode" not in seen[0][2]["inherited-assumption-implementation"]
    assert "set-quality-assessment" in seen[3][2] and "rework-and-handoff-controls" in seen[3][2]
    original = list(seen)
    corrected = deepcopy(units)
    changed = corrected["SWU-HAL-10"]
    changed["verdicts"][0]["evidence"] = "new-receipt-for-the-same-interface"
    changed["verdicts"][1].update(status="PASS", evidence="fixed-unit-specification")
    changed["verdicts"][2].update(status="PASS", evidence="new-correction-scope")
    seen.clear()
    review.inspect_full_design(None, checks, sources("new-specification-baseline", corrected), corrected, architecture, constraints, guided=True)
    assert seen[0] == original[0]
    assert seen[1] == original[1]
    assert seen[2] == original[2]
    assert seen[3] != original[3]
    ownership = [("S3-UN-02", "Verify operation ownership"), ("S3-RV-02", "Verify current rework disposition")]
    scoped = []
    for baseline, model_units in (("original", units), ("corrected", corrected)):
        seen.clear()
        review.inspect_full_design(None, ownership, sources(baseline, model_units), model_units, architecture, constraints, guided=True)
        assert seen[0][0:2] == (92, ["S3-UN-02"]) and seen[1][1] == ["S3-RV-02"]
        scoped.append(list(seen))
    assert scoped[0][0] == scoped[1][0] and scoped[0][1] != scoped[1][1]
    changed_source = sources("corrected", corrected)
    changed_source[1] = tasks.source("trace-and-tools", {"counts": {"operations": 3}})
    seen.clear()
    review.inspect_full_design(None, checks, changed_source, corrected, architecture, constraints, guided=True)
    assert seen[0] != original[0]
    changed["view_fingerprints"]["sequence"] = "fixed-view"
    seen.clear()
    review.inspect_full_design(None, checks, sources("new-view-baseline", corrected), corrected, architecture, constraints, guided=True)
    assert all(seen[n] != original[n] for n in (0, 1, 2))
    seen.clear()
    review.inspect_full_design(None, ownership, sources("new-view-baseline", corrected), corrected, architecture, constraints, guided=True)
    assert seen[0] != scoped[0][0]
    seen.clear()
    pilot = ["HAL_TIM_Base_Init", "LL_TIM_EnableCounter"]
    off_pilot = [{"affected_operations": ["HAL_TIM_Base_Init", "LL_TIM_SetEncoderMode"]}]
    review.inspect_full_design(None, checks, sources("pilot-baseline", units, pilot), units, architecture, off_pilot, guided=True)
    assert set(json.loads(seen[0][2]["inherited-assumption-implementation"])) == {"HAL_TIM_Base_Init"}
    assert set(check for _, ids, _ in seen for check in ids) == {key for key, _ in checks}

    intake = tasks.source("sealed-source-intake", {"accepted_swe2": "unchanged"})
    isolated = []
    for baseline, model_units in (("original", units), ("corrected", corrected)):
        seen.clear()
        verdicts = review.inspect_full_design(
            None, checks, [*sources(baseline, model_units), intake], model_units, architecture, constraints, guided=True,
        )
        assert set(verdicts) == {key for key, _ in checks}
        assert [first for first, _, _ in seen] == [91, 1, 3, 92, 4]
        assert seen[1][1] == ["S3-IN-02"]
        isolated.append(seen[0])
    assert isolated[0] == isolated[1] == (91, ["S3-IN-01"], {"sealed-source-intake": intake["text"]})


@pytest.mark.parametrize("changed", [None, "contract", "code", "inspection", "author_receipt"])
@pytest.mark.parametrize("interrupted", [False, True])
@pytest.mark.parametrize("module", ["TIM", "SPI"])
def test_successor_reuses_verified_reworked_unit_specs_only_under_the_same_dependencies(
    tmp_path, monkeypatch, changed, interrupted, module,
):
    from forge_factory.lrtx import swe3_design as design, swe3_disposition as gate, swe3_tasks as tasks
    from forge_factory.lrtx.swe2_acceptance import identity

    previous = tmp_path / "WO-PRIOR/detailed-design"
    root = tmp_path / "WO-NEXT/detailed-design"
    facts = {
        "input_receipt": "same-frozen-input", "criteria_sha256": "same-checklist", "profile_sha256": "same-profile",
        "roles": {"author": "ornith", "inspector": "qwen"},
    }
    older = dict(facts, work_order="WO-PRIOR", previous=None)
    older["order_sha256"] = identity(older)
    order = dict(facts, work_order="WO-NEXT", previous=str(previous))
    order["order_sha256"] = identity(order)
    tasks.save(previous / "order.json", older)
    tasks.save(root / "order.json", order)
    if not interrupted:
        tasks.save(previous / gate.FINAL, {"fixture": "independent handoff checked elsewhere"})
    active = previous / "revisions/00004/detailed-design"
    archived = active / "baselines/frozen"
    operation = f"HAL_{module}_{'Base_Init' if module == 'TIM' else 'Init'}"
    uspec = "USPEC-HAL-10-01001"
    path = f"software/hal/stm32n6xx_hal_{module.lower()}.c"
    current_contract = {"signature": f"{module}_HandleTypeDef *handle", "effects": "leave the peripheral disabled"}
    corrected = {"form": "when", "condition": "the peripheral is initialized", "response": "return HAL_OK",
                 "oracle": "Observe HAL_OK as the return value.", "requirements": ["SWR-005"],
                 "authority": f"{operation}:L285-L324"}
    item = design.spec_item(operation, corrected)
    repair = {
        "key": identity("repair"), "task": f"repair-{operation}-uspec",
        "model": "other" if changed == "author_receipt" else facts["roles"]["author"], "role": "swe3-author",
        "answer": corrected,
    }
    repair["receipt_sha256"] = identity(repair)
    tasks.save(previous / "tasks" / repair["task"] / (repair["key"] + ".visit-1.json"), {"result": "VALID"})
    tasks.save(previous / "tasks" / repair["task"] / (repair["key"] + ".json"), repair)
    spec = {"answer": {"items": [item]}, "revision_receipt": repair["receipt_sha256"]}
    spec["receipt_sha256"] = identity(spec)
    spec_stage = {"stage": "specification", "order": older["order_sha256"], "evidence": {operation: spec}}
    tasks.save(active / "stages/specification.json", {**spec_stage, "sha256": identity(spec_stage["evidence"])})
    catalog = {
        "operations": {operation: {"path": path, "source_sha256": "original-code", "detailed_design": current_contract}},
        "items": {uspec: {**item, "operation": operation, "unit": "SWU-HAL-10", "scenario": "SC_TIM_10",
                          "relation": "SWR_REFINEMENT"}},
    }
    tasks.save(archived / "workproducts/SWE.3/operation_interfaces.json", catalog)
    inspection = {"verdicts": {"items": {uspec: {"IQ-01": {"status": "FINDING" if changed == "inspection" else "PASS"}}}}}
    tasks.save(active / "stages/independent_review.json", {"evidence": inspection})
    handoff = {
        "baseline_path": str(archived.relative_to(previous)), "baseline": "frozen",
        "receipt_sha256": "sealed", "inspection_sha256": identity(inspection), "files": {path: "original-code"},
    }
    monkeypatch.setattr(gate, "verified_handoff", lambda predecessor: handoff)
    checkpoint = {k: v for k, v in handoff.items() if k != "receipt_sha256"}
    checkpoint["rework_checkpoint"] = "accepted-correction"
    monkeypatch.setattr(gate, "verified_interrupted_rework", lambda predecessor, order: checkpoint)
    monkeypatch.setattr(design, "operation_sources", lambda *_: {"direct": [{"id": "SWR-005"}]})
    bundle = {"catalog": {operation: {"path": path, "sha256": "new-code" if changed == "code" else "original-code"}}}
    designs = {operation: {"answer": {} if changed == "contract" else current_contract}}
    rows = design.inherited_reviewed_specs(root, order, bundle, designs, previous)
    if changed:
        assert not rows
    else:
        receipt = rows[operation]
        assert receipt["answer"] == spec["answer"] and receipt["reused_from"]["baseline"] == "frozen"
        assert receipt["reused_from"]["specification_receipt"] == spec["receipt_sha256"]
        provenance = {"rework_checkpoint": "accepted-correction"} if interrupted else {"handoff": "sealed"}
        assert all(receipt["reused_from"].get(key) == value for key, value in provenance.items())
        assert receipt["receipt_sha256"] == identity({k: v for k, v in receipt.items() if k != "receipt_sha256"})

        middle = tmp_path / "WO-MIDDLE/detailed-design"
        middle_order = dict(facts, work_order="WO-MIDDLE", previous=str(previous))
        middle_order["order_sha256"] = identity(middle_order)
        tasks.save(middle / "order.json", middle_order)
        tasks.save(middle / gate.FINAL, {"fixture": "blocked for an unrelated finding"})
        order["previous"] = str(middle)
        order["order_sha256"] = identity({key: value for key, value in order.items() if key != "order_sha256"})
        tasks.save(root / "order.json", order)
        tasks.save(middle / "baselines/frozen/workproducts/SWE.3/operation_interfaces.json", catalog)
        tasks.save(middle / "stages/independent_review.json", {"evidence": inspection})
        middle_handoff = {**handoff, "baseline_path": "baselines/frozen", "receipt_sha256": "sealed-middle"}
        monkeypatch.setattr(gate, "verified_handoff", lambda predecessor: middle_handoff if predecessor == middle else handoff)

        def rebaseline(stored):
            envelope = {"stage": "specification", "order": middle_order["order_sha256"], "evidence": {operation: stored}}
            tasks.save(middle / "stages/specification.json", {**envelope, "sha256": identity(envelope["evidence"])})

        rebaseline(receipt)
        assert design.inherited_reviewed_specs(root, order, bundle, designs, middle) == {operation: receipt}

        wrong_lineage = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
        wrong_lineage["reused_from"] = {**receipt["reused_from"], "work_order": "WO-UNRELATED"}
        rebaseline({**wrong_lineage, "receipt_sha256": identity(wrong_lineage)})
        assert not design.inherited_reviewed_specs(root, order, bundle, designs, middle)


def test_handoff_binds_rework_to_reviewed_revisions_and_rejects_altered_closure(tmp_path):
    from forge_factory.common import sha256_file
    from forge_factory.lrtx import swe3_disposition as gate
    from forge_factory.lrtx.swe2_acceptance import identity
    from forge_factory.lrtx.swe3_tasks import save

    order = {"order_sha256": "order"}

    def inspection(root, baseline):
        evidence = {"baseline": baseline, "verdicts": {}}
        digest = identity(evidence)
        save(root / "stages/independent_review.json", {
            "stage": "independent_review", "order": order["order_sha256"], "evidence": evidence, "sha256": digest,
        })
        return digest

    original = inspection(tmp_path, "original")
    no_rework = {"attempts": 0, "closed": 0, "baseline": "original", "root": ""}
    assert gate.rework_history(tmp_path, order) == []
    assert gate.rework_handoff(tmp_path, order, no_rework) == {"initial_inspection": original, "attempts": []}

    dispositions = []
    for number, (trial, accepted) in enumerate((("rejected", False), ("corrected", True)), 1):
        revision = tmp_path / "revisions" / f"{number:05d}" / "detailed-design"
        decision = {
            "parent": "original", "trial": trial, "inspected": inspection(revision, trial), "accepted": accepted,
            "closed": ["items/USPEC-HAL-10-01001/IQ-12"] if accepted else [],
        }
        decision["decision_sha256"] = identity(decision)
        save(revision / "finding-closure.json", decision)
        dispositions.append(decision)
    ledger = {"order": order["order_sha256"], "initial": original, "history": dispositions}
    save(tmp_path / "rework-progress.json", {**ledger, "seal": identity(ledger)})
    active = {"attempts": 2, "closed": 1, "baseline": "corrected", "root": "revisions/00002/detailed-design"}
    evidence = gate.rework_handoff(tmp_path, order, active)
    assert evidence["initial_inspection"] == original
    assert evidence["attempts"] == [
        {"path": path, "sha256": sha256_file(tmp_path / path)}
        for path in ("revisions/00001/detailed-design/finding-closure.json", "revisions/00002/detailed-design/finding-closure.json")
    ]
    with pytest.raises(ValueError, match="REWORK_SUMMARY_CHANGED"):
        gate.rework_handoff(tmp_path, order, {**active, "closed": 2})
    save(tmp_path / evidence["attempts"][1]["path"], {**dispositions[1], "accepted": False})
    with pytest.raises(ValueError, match="REWORK_ATTEMPT_UNVERIFIED"):
        gate.rework_handoff(tmp_path, order, active)


def test_correction_compares_product_content_and_protects_neighboring_duties():
    from forge_factory.lrtx.swe3_rework import semantic_changes

    old = {
        "operations": {"Init": {"detailed_design": {"purpose": "init"}, "design_receipt": "a"}},
        "items": {"X": {"statement": "a"}, "Y": {"statement": "y"}},
        "views": {"S": {"sha256": "image1", "rationale": "before", "svg_sha256": "render1"}},
    }
    new = {
        "operations": {"Init": {"detailed_design": {"purpose": "init"}, "design_receipt": "b"}},
        "items": {"X": {"statement": "changed"}, "Y": {"statement": "y"}},
        "views": {"S": {"sha256": "image1", "rationale": "before", "svg_sha256": "render2"}},
    }
    assert semantic_changes(old, new) == {"operations": [], "items": ["X"], "views": []}


@pytest.mark.parametrize(
    "view",
    [
        {
            "elements": [
                {"name": "HAL_TIM_Base_Init", "kind": "operation", "members": ["TIM_HandleTypeDef *htim", "mask < 4"]},
                {"name": "TIM_TypeDef", "kind": "type", "members": ["CR1"]},
            ],
            "relationships": [
                {"source": "HAL_TIM_Base_Init", "target": "TIM_TypeDef", "relationship": "initializes the selected timer"}
            ],
        },
        {
            "participants": [{"name": "Caller", "kind": "actor"}, {"name": "Timer HAL", "kind": "participant"}],
            "messages": [
                {
                    "sender": "Caller",
                    "receiver": "Timer HAL",
                    "kind": "call",
                    "condition": "",
                    "message": "HAL_TIM_Base_Init(htim)",
                },
                {
                    "sender": "Timer HAL",
                    "receiver": "Caller",
                    "kind": "return",
                    "condition": "htim == NULL",
                    "message": "HAL_ERROR",
                },
            ],
        },
        {
            "states": ["RESET", "READY"],
            "transitions": [
                {"source": "INITIAL", "target": "RESET", "relationship": "constructed"},
                {"source": "RESET", "target": "READY", "relationship": "init succeeds"},
            ],
        },
        {
            "steps": [
                {
                    "action": "Read the handle",
                    "guard": "htim == NULL",
                    "on_true": ["Return HAL_ERROR"],
                    "on_false": ["Configure the selected timer"],
                }
            ]
        },
    ],
)
def test_qualified_renderer_compiles_every_supported_view(view):
    from forge_factory.inspection.views import plantuml_jar
    from forge_factory.lrtx.swe3_design import diagram_source, render_diagram

    if not plantuml_jar():
        pytest.skip("pinned PlantUML renderer is unavailable")
    assert b"<svg" in render_diagram(diagram_source(view))


def test_named_relationship_cannot_reference_an_undeclared_participant():
    from forge_factory.lrtx.swe3_design import diagram_source

    view = {
        "participants": [{"name": "HAL", "kind": "participant"}],
        "messages": [{"sender": "HAL", "receiver": "unallocated", "kind": "call", "condition": "", "message": "write"}],
    }
    with pytest.raises(ValueError, match="UNKNOWN_ENDPOINT:unallocated"):
        diagram_source(view)


def test_state_view_requires_transitions_for_each_declared_state():
    from forge_factory.lrtx.swe3_design import diagram_source

    view = {"states": ["Idle", "Ready", "Busy"], "transitions": [
        {"source": "INITIAL", "target": "Idle", "relationship": "Reset"},
    ]}
    with pytest.raises(ValueError, match="SWE3_DIAGRAM_UNCONNECTED_STATES:Busy, Ready:"):
        diagram_source(view)
    view["transitions"].extend([
        {"source": "Idle", "target": "Ready", "relationship": "Initialisation succeeds"},
        {"source": "Ready", "target": "Busy", "relationship": "Transfer starts"},
        {"source": "Busy", "target": "Ready", "relationship": "Transfer finishes"},
    ])
    assert diagram_source(view).count("-->") == 4


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_state_view_tracks_progress_per_disconnected_state(tmp_path, monkeypatch, family):
    from collections import Counter

    from forge_factory.lrtx import swe3_design as design, tools

    init = f"HAL_{family}_Init"
    ready, pending, unlocked = f"HAL_{family}_READY", f"HAL_{family}_QUEUE_PENDING", f"HAL_{family}_UNLOCKED"
    bundle = {"catalog": {init: {"text": f"dev->State = {ready}; dev->QueueState = {pending}; dev->Lock = {unlocked};"}}}
    transitions = [
        {"source": "INITIAL", "target": state, "relationship": f"{init} initializes {member} to {state}"}
        for state, member in ((ready, "State"), (pending, "QueueState"), (unlocked, "Lock"))
    ]
    renders = []
    monkeypatch.setattr(design, "render_diagram", lambda diagram: renders.append(diagram))
    monkeypatch.setattr(tools, "call", lambda *a: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("declare-"):
                answer = {"states": [ready, pending, unlocked]}
            else:
                answer = {"transitions": transitions, "rationale": "Separate members have independent initializations."}
                both = verify({**answer, "transitions": transitions[:1]})
                one = verify({**answer, "transitions": transitions[:2]})
                assert Counter(one) < Counter(both)
                assert len(one) == 1 and f":{unlocked}:" in one[0] and "assigns this value to Lock" in one[0]
                assert any(f":{pending}:" in issue and "assigns this value to QueueState" in issue for issue in both)
                effect = f"{init} [State == {ready}] / QueueState = {pending}"
                unrelated = {"source": ready, "target": pending, "relationship": effect}
                cross = verify({**answer, "transitions": [transitions[0], unrelated, transitions[2]]})
                assert len(cross) == 1 and cross[0].startswith(f"SWE3_DIAGRAM_CROSS_MEMBER_TRANSITION:{ready}:{pending}:")
                with_effect = {"source": ready, "target": ready, "relationship": effect}
                assert not design.state_cross_member_issues([with_effect], {"State": [ready], "QueueState": [pending]})
                ambiguous = {"State": [ready], "QueueState": [pending], "Other": [pending]}
                assert not design.state_cross_member_issues([unrelated], ambiguous)
                assert renders == []
            assert role == "author" and not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.design_view(Author(), {"id": "SWU-HAL-01", "responsibility": "Handle initialization"},
                                "state", {init: {}}, bundle=bundle)
    assert result["answer"]["transitions"] == transitions
    assert len(renders) == 1


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_state_view_retries_unlabelled_transitions_before_rendering(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, tools

    states = ["Ready", "Busy"]
    op = f"HAL_{family}_Start"
    transitions = [
        {"source": "Ready", "target": "Busy", "relationship": "placeholder"},
        {"source": "Busy", "target": "Ready", "relationship": "Parameter."},
    ]
    corrected = {"transitions": [
        {**transitions[0], "relationship": f"{op} accepts the command and acquires the operation lock"},
        {**transitions[1], "relationship": f"{op} completes and releases the operation lock"},
    ], "rationale": "The operation owns the state during the transition."}
    renders = []
    monkeypatch.setattr(design, "render_diagram", lambda diagram: renders.append(diagram))
    monkeypatch.setattr(tools, "call", lambda *args: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "author"
            if task.startswith("declare-"):
                answer = {"states": states}
            else:
                assert task == "view-SWU-HAL-01-state"
                bad = {**corrected, "transitions": transitions}
                issues = verify(bad)
                assert [issue.split(":")[1] for issue in issues] == ["1", "2"]
                assert verify({**bad, "transitions": [corrected["transitions"][0], transitions[1]]}) == issues[1:]
                assert renders == []
                answer = corrected
            assert not verify(answer)
            return {"task": task, "answer": answer, "receipt_sha256": task}

    result = design.design_view(Author(), {"id": "SWU-HAL-01", "responsibility": "Operation state"}, "state", {op: {}})
    assert result["answer"] == {"states": states, **corrected}
    assert len(renders) == 1 and op in renders[0] and "placeholder" not in renders[0]


@pytest.mark.parametrize("family", ["TIM", "SPI"])
def test_state_view_rejects_operation_and_parameter_names_before_binding_edges(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design, tools

    start, stop = f"HAL_{family}_Transfer_Start_DMA", f"HAL_{family}_Transfer_Stop"
    contracts = {start: {}, stop: {}}
    declared = ["Ready", "Busy"]
    bundle = {"catalog": {operation: {"text": ""} for operation in contracts},
              "functions": {operation: {"params": [{"name": "handle"}]} for operation in contracts}}
    transitions = [{"source": "Ready", "target": "Busy", "relationship": f"{start} acquires handle"},
                   {"source": "Busy", "target": "Ready", "relationship": f"{stop} releases handle"}]
    rendered = []
    monkeypatch.setattr(design, "render_diagram", lambda plantuml: rendered.append(plantuml))
    monkeypatch.setattr(tools, "call", lambda *a: {"status": "PASS"})

    class Author:
        ws = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            if task.startswith("declare-"):
                rejected = {"states": [*declared, start, "Start_DMA", "handle"]}
                assert {issue.split(":")[1] for issue in verify(rejected)} == {start, "Start_DMA", "handle"}
                answer = {"states": declared}
            else:
                assert schema["properties"]["transitions"]["items"]["properties"]["source"]["enum"] == [*declared, "INITIAL"]
                answer = {"transitions": transitions, "rationale": "Calls are transition events."}
            assert role == "author" and not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.design_view(Author(), {"id": "SWU-HAL-01", "responsibility": "Transfer state"},
                                "state", contracts, bundle=bundle)
    assert result["answer"]["states"] == declared and result["answer"]["transitions"] == transitions
    assert start in rendered[0] and "handle" in rendered[0]


def test_author_relationship_choices_bind_to_frozen_element_names():
    from forge_factory.lrtx import swe3_diagrams as diagrams
    from jsonschema import Draft202012Validator

    schema = diagrams.links_schema("static", ["Timer HAL", "TIM_HandleTypeDef"])
    validator = Draft202012Validator(schema)
    relation = {"source": "Timer HAL", "target": "TIM_HandleTypeDef", "relationship": "accepts the handle"}
    assert validator.is_valid({"relationships": [relation], "rationale": "public operation"})
    assert not validator.is_valid({"relationships": [{**relation, "target": "unallocated"}], "rationale": "invented"})


@pytest.mark.parametrize(("family", "placeholder"), [
    ("TIM", "Not allowed"),
    ("SPI", " N/A. "),
    ("ADC", "TBD"),
])
def test_author_retries_only_the_diagram_rationale_before_rendering(tmp_path, monkeypatch, family, placeholder):
    from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks, tools

    operation = f"HAL_{family}_Start"
    transitions = [
        {"source": "INITIAL", "target": "Ready", "relationship": "Initialize the handle"},
        {"source": "Ready", "target": "Busy", "relationship": f"{operation} starts the operation"},
    ]
    rationale = "Start is not allowed in Busy because the operation already owns the handle."
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = tmp_path, tmp_path / "detailed-design", None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"author": "fixture"}, {}
    renders = []
    model_fields = []
    monkeypatch.setattr(design, "render_diagram", renders.append)
    monkeypatch.setattr(tools, "call", lambda *args: {"status": "PASS"})

    def packet(**kwargs):
        return {**kwargs, "accounting": {"estimated_prompt_tokens": 15}, "input_hash": "packet"}

    def author(packet, **kwargs):
        fields = packet["output_schema"]["required"]
        model_fields.append(fields)
        if fields == ["states"]:
            answer = {"states": ["Ready", "Busy"]}
        elif fields == ["transitions", "rationale"]:
            answer = {"transitions": transitions, "rationale": placeholder}
        else:
            assert fields == ["rationale"] and not renders
            assert packet["previous"]["transitions"] == transitions
            assert packet["findings"][0].startswith(f"{design.DIAGRAM_RATIONALE_PLACEHOLDER}:")
            answer = {"rationale": rationale}
        return {"doc": answer, "errors": []}

    monkeypatch.setattr(tasks.structured, "packet", packet)
    monkeypatch.setattr(tasks.structured, "call", author)
    unit = {"id": "SWU-HAL-01", "responsibility": "Operation state"}
    accepted = design.design_view(runner, unit, "state", {operation: {}})
    assert model_fields == [["states"], ["transitions", "rationale"], ["rationale"]]
    assert accepted["answer"]["transitions"] == transitions
    assert accepted["answer"]["rationale"] == rationale
    assert len(renders) == 1


def test_frozen_handoff_rejects_relabelled_source_even_if_artifacts_match(tmp_path):
    from forge_factory.common import sha256_bytes
    from forge_factory.lrtx.swe2_acceptance import identity
    from forge_factory.lrtx.swe3_disposition import verify_baseline
    from forge_factory.lrtx.swe3_tasks import save

    facts = {"files": {"detail.puml": sha256_bytes(b"unit")}, "source": "architecture", "criteria": "criteria"}
    key = identity(facts)
    base = tmp_path / key
    base.mkdir()
    (base / "detail.puml").write_bytes(b"unit")
    save(base / "baseline.json", {**facts, "baseline": key})
    order = {"input_receipt": "architecture", "criteria_sha256": "criteria"}
    assert verify_baseline(base, order)["baseline"] == key
    save(base / "baseline.json", {**facts, "source": "unreviewed", "baseline": key})
    with pytest.raises(ValueError, match="SEALED_BASELINE_MISMATCH"):
        verify_baseline(base, order)


@pytest.fixture
def completed_pilot(tmp_path, request):
    """A synthetic receipt fixture exercises the consumer only. The actual engineering verdict comes from the live inspector."""
    from forge_factory.lrtx import swe3_disposition as gate
    from forge_factory.lrtx import swe3_vendor
    from forge_factory.lrtx.swe2_acceptance import identity
    from forge_factory.lrtx.swe3_handoff import review_profile
    from forge_factory.lrtx.swe3_order import STAGES
    from forge_factory.lrtx.swe3_rework import write_stage
    from forge_factory.lrtx.swe3_tasks import save
    from forge_factory.lrtx.swe3_verification import freeze

    root = tmp_path / "lrtx/state/workorders/WO-FIXTURE/detailed-design"
    ws = root.parent / "workspace"
    profile = review_profile()
    order = {
        "work_order": "WO-FIXTURE",
        "phase": "SWE.3",
        "units": [{"id": "SWU-HAL-01"}, {"id": "SWU-LL-01"}],
        "pilot_operations": ["A", "B"],
        "scope_count": 2,
        "total_operations": 228,
        "through": "handoff",
        "communication_version": 1,
        "input_receipt": "accepted-architecture",
        "upstream_order": "WO-ARCH",
        "criteria_sha256": profile["sha256"],
        "profile_sha256": "local-test",
        "roles": {"author": "test-author", "inspector": "test-inspector"},
    }
    order["order_sha256"] = identity(order)
    save(root / "order.json", order)
    items = {"USPEC-HAL-01-01001": {}, "USPEC-LL-01-01001": {}}
    save(ws / "workproducts/SWE.3/operation_interfaces.json", {"items": items})
    save(ws / swe3_vendor.REPORT, {"open_divergence": False})
    (ws / gate.REPORT).write_text("Fixture description for checking trace consumers.")
    for name in STAGES[:4]:
        write_stage(root, order, name, {})
    write_stage(root, order, "construction", {"original_delivery_hashes": {}, "handoff_plan_sha256": "unit-test-facts"})
    baseline = freeze(ws, root, order)
    write_stage(root, order, "verification", {"baseline": baseline})
    verdicts = {}
    sample = {
        "status": "PASS",
        "reference": "E01",
        "quotation": "Fixture description",
        "evaluation": "Fixture",
        "action": "",
        "target": "",
        "work_product": "NONE",
        "classification": "NONE",
    }
    hold = getattr(request, "param", False)
    for group, scopes in gate.expected_checks(order, profile, items).items():
        verdicts[group] = {}
        for scope, checks in scopes.items():
            tag = scope + {"sets": "-set", "methods": "-methods"}.get(group, "")
            task = "inspect-" + tag + "-1"
            replies = dict.fromkeys(checks, sample)
            if group == "whole" and hold:
                replies["S3-RV-02"] = {
                    **sample, "status": "FINDING", "classification": "MISSING_EVIDENCE", "work_product": "UNIT",
                    "target": "SWU-HAL-01", "action": "Provide the stage-bound rework evidence.",
                }
            body = {
                "key": identity(task),
                "task": task,
                "role": "swe3-inspector",
                "model": "test-inspector",
                "answer": replies,
            }
            seal = identity(body)
            save(root / "tasks" / task / (body["key"] + ".json"), {**body, "receipt_sha256": seal})
            rows = {
                key: {**reply, "scope": tag, "check": key, "receipt": seal, "evidence_sha256": "fixture"}
                for key, reply in replies.items()
            }
            if group in ("whole", "presentation"):
                verdicts[group] = rows
            else:
                verdicts[group][scope] = rows
    inspection = {"baseline": baseline, "verdicts": verdicts}
    write_stage(root, order, "independent_review", inspection)
    active = {"root": "", "assessment": identity(inspection), "baseline": baseline, "stop": None}
    write_stage(root, order, "rework", active)
    handoff = gate.finish(root, order, profile, active)
    write_stage(root, order, "handoff", handoff)
    return root


def test_offline_consumer_rechecks_inspector_inventory_and_never_promotes_a_pilot(completed_pilot):
    from forge_factory.lrtx import swe3_disposition as gate
    from forge_factory.lrtx.swe2_acceptance import read
    from forge_factory.lrtx.swe3_tasks import save

    root = completed_pilot
    handoff = read(root / gate.FINAL)
    assert gate.accepted_handoff(root)["phase_outcome"] == "QUALIFICATION_COMPLETE"
    assert handoff["passed"] == handoff["total"] == 2 * 16 + 8 + 1
    assert set(handoff["communication"]) == {"release-manager"}
    notice = root / handoff["communication"]["release-manager"]["path"]
    original_notice = notice.read_bytes()
    notice.write_bytes(original_notice + b"\n")
    with pytest.raises(ValueError, match="COMMUNICATION_RECORD_CHANGED"):
        gate.accepted_handoff(root)
    notice.write_bytes(original_notice)
    published = root.parent / "workspace/workproducts/SWE.3/operation_interfaces.json"
    original = published.read_bytes()
    published.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="PUBLISHED_FILE_CHANGED"):
        gate.accepted_handoff(root)
    published.write_bytes(original)
    first = next((root / "tasks").glob("inspect-*/*.json"))
    changed = read(first)
    changed["model"] = "test-author"
    save(first, changed)
    with pytest.raises(ValueError, match="RECEIPT_CHANGED"):
        gate.accepted_handoff(root)


@pytest.mark.parametrize("completed_pilot", [True], indirect=True)
def test_only_a_qualified_exact_blocked_handoff_can_trigger_retry(completed_pilot, tmp_path, monkeypatch):
    import hashlib
    import json
    import runpy
    import sqlite3
    import sys
    import time

    from forge_factory.common import REPO_ROOT
    from forge_factory.lrtx import swe3_disposition as gate
    from forge_factory.lrtx.swe3_tasks import save

    root = completed_pilot
    final = gate.verified_handoff(root)
    assert final["package_status"] == "BLOCKED" and final["holds"] == ["whole/whole/S3-RV-02"]
    assert "communication" not in final and not (root / "offline_gap.json").exists()
    with pytest.raises(ValueError, match="HANDOFF_ACCEPTANCE_NOT_VERIFIED"):
        gate.accepted_handoff(root)
    tick = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["tick"]
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("FORGE_REPO_ROOT", str(REPO_ROOT))
    lane, dep = tmp_path / "qualification/test", tmp_path / "deployer"
    worker = lane / "worker"

    def runtime(content):
        manifest = (hashlib.sha256(content).hexdigest() + "  revision\n").encode()
        key = hashlib.sha256(manifest).hexdigest()[:16]
        source = lane / f"source-{key}"
        source.mkdir(parents=True)
        (source / "revision").write_bytes(content)
        (lane / f"overlay-{key}.sha256").write_bytes(manifest)
        return source.name

    old, fixed = runtime(b"prior"), runtime(b"qualified correction")
    request = {"work_order": "WO-FIXTURE", "source": old, "operations": ["A", "B"], "through": "handoff"}
    save(worker / "commands/01-pilot.json", request)
    save(worker / "done/01-pilot.json", {"work_order": "WO-FIXTURE", "exit": 0, "fabro_run_id": "native-pilot"})
    save(lane / "worker-status.json", {"state": "READY"})
    window = {"STOP": "test-window", "deadline": time.time() + 3600}
    save(dep / "WINDOW.json", window)
    save(dep / "state.json", {"window": window})
    rid = root.parent / "workspace/.forge-run/fabro_run_id"
    rid.parent.mkdir(parents=True)
    rid.write_text("native-pilot")
    database = worker / "fabro/storage/db/fabro.sqlite3"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE runs (id TEXT, status TEXT)")
        db.execute("INSERT INTO runs VALUES ('native-pilot','failed')")
    cre = tmp_path / "lrtx/state/supervisor/incidents.sqlite3"
    cre.parent.mkdir()
    with sqlite3.connect(cre) as db:
        db.execute("CREATE TABLE cre_capa (capa_id TEXT,record TEXT)")
        db.execute("CREATE TABLE cre_capa_links (capa_id TEXT,kind TEXT,ref TEXT)")
        case = {"state": "EFFECTIVENESS_OBSERVING", "root_cause_status": "VERIFIED", "prevention_test_id": "prevention:fixture"}
        db.execute("INSERT INTO cre_capa VALUES ('LCAPA-TEST',?)", (json.dumps(case),))
        db.executemany("INSERT INTO cre_capa_links VALUES ('LCAPA-TEST',?,?)", [
            ("WORK_ORDER", "WO-FIXTURE"), ("FIX_REVISION", "review-fix"), ("QUALIFIED_RUNTIME", fixed),
        ])
    handoff_evidence = {
        "receipt_sha256": final["receipt_sha256"],
        "finding_id": final["holds"][0],
        "inspector_receipt": final["open_findings"][0]["receipt"],
    }
    ticket = lane / "qualified-corrections/WO-FIXTURE.json"
    fix = {
        "previous": "WO-FIXTURE", "previous_source": old, "work_order": "WO-RETRY",
        "source": fixed, "step": "handoff", "capa_id": "LCAPA-TEST", "fix_revision": "review-fix",
        "fabro_run_id": "native-pilot",
    }
    save(ticket, {**fix, "handoff_evidence": {**handoff_evidence, "inspector_receipt": "wrong-finding"}})
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_CORRECTION_REQUIRED"
    assert not list((worker / "commands").glob("*-verified-correction.json"))
    save(ticket, {**fix, "handoff_evidence": handoff_evidence})
    assert tick(lane, dep, "WO-MODULE") == "QUALIFIED_RETRY_QUEUED"
    assert json.loads((worker / "commands/02-verified-correction.json").read_text()) == {
        **request, "source": fixed, "previous": "WO-FIXTURE", "work_order": "WO-RETRY",
    }
    assert tick(lane, dep, "WO-MODULE") == "AWAITING_FABRO_ADMISSION"


@pytest.mark.parametrize("upgrade", [False, True])
def test_module_admission_waits_for_native_success_and_rechecks_inspection(completed_pilot, tmp_path, monkeypatch, upgrade):
    import hashlib
    import json
    import runpy
    import sqlite3
    import sys
    import time

    from forge_factory.common import REPO_ROOT
    from forge_factory.lrtx.swe3_tasks import save

    tick = runpy.run_path(str(REPO_ROOT / "tools/swe3_qualification_admission.py"))["tick"]
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("FORGE_REPO_ROOT", str(REPO_ROOT))
    lane, dep = tmp_path / "qualification/test", tmp_path / "deployer"
    work = lane / "worker"
    content = b"qualified"
    manifest = (hashlib.sha256(content).hexdigest() + "  revision\n").encode()
    key = hashlib.sha256(manifest).hexdigest()[:16]
    source = lane / ("source-" + key)
    source.mkdir(parents=True)
    (source / "revision").write_bytes(content)
    (lane / f"overlay-{key}.sha256").write_bytes(manifest)
    entry = "01-pilot.json"
    save(
        work / "commands" / entry,
        {"work_order": "WO-FIXTURE", "operations": ["A", "B"], "through": "handoff", "source": source.name},
    )
    save(work / "done" / entry, {"work_order": "WO-FIXTURE", "exit": 0, "fabro_run_id": "native-pilot"})
    rid = completed_pilot.parent / "workspace/.forge-run/fabro_run_id"
    rid.parent.mkdir(exist_ok=True, parents=True)
    rid.write_text("native-pilot")
    dbfile = work / "fabro/storage/db/fabro.sqlite3"
    dbfile.parent.mkdir(parents=True)
    with sqlite3.connect(dbfile) as db:
        db.execute("CREATE TABLE runs (id TEXT, status TEXT)")
        db.execute("INSERT INTO runs VALUES ('native-pilot','running')")
    assert tick(lane, dep, "WO-MODULE") == "AWAITING_NATIVE_PILOT"
    with sqlite3.connect(dbfile) as db:
        db.execute("UPDATE runs SET status='succeeded'")
    assert tick(lane, dep, "WO-MODULE") == "AWAITING_GPU_WINDOW"
    window = {"STOP": "window-receipt", "deadline": time.time() + 3600}
    save(dep / "WINDOW.json", window)
    save(dep / "state.json", {"window": window})
    save(lane / "worker-status.json", {"state": "READY"})
    (source / "revision").write_bytes(b"modified")
    with pytest.raises(ValueError, match="QUALIFIED_RUNTIME_CHANGED"):
        tick(lane, dep, "WO-MODULE")
    (source / "revision").write_bytes(content)
    chosen = source.name
    if upgrade:
        review_file = "factory/python/forge_factory/lrtx/swe3_review.py"

        def candidate_file(extra):
            manifest_rows = {"revision": content, review_file: b"qualified reviewer", **extra}
            new_manifest = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                                   for name, data in manifest_rows.items()).encode()
            candidate_key = hashlib.sha256(new_manifest).hexdigest()[:16]
            output = lane / ("source-" + candidate_key)
            for name, data in manifest_rows.items():
                member = output / name
                member.parent.mkdir(parents=True, exist_ok=True)
                member.write_bytes(data)
            (lane / f"overlay-{candidate_key}.sha256").write_bytes(new_manifest)
            return output.name

        chosen = candidate_file({
            "factory/python/forge_factory/lrtx/swe3_rework.py": b"qualified rework scope",
            "factory/python/forge_factory/lrtx/swe3_design.py": b"qualified source-attribution correction",
        })
        outside = candidate_file({"config/factory/process-acceptance-policy.yaml": b"changed gate"})
        ticket = lane / "qualified-module-review" / "WO-FIXTURE.json"
        change = {"previous": "WO-FIXTURE", "previous_source": source.name, "fabro_run_id": "native-pilot",
                  "source": chosen, "corrections": {"LCAPA-TEST": "review-fix"}}
        save(ticket, {**change, "fabro_run_id": "different-run"})
        with pytest.raises(ValueError, match="MODULE_REVIEW_CORRECTION_UNBOUND"):
            tick(lane, dep, "WO-MODULE")
        db = completed_pilot.parent.parent.parent / "supervisor/incidents.sqlite3"
        db.parent.mkdir(exist_ok=True)
        with sqlite3.connect(db) as store:
            store.execute("CREATE TABLE cre_capa (capa_id TEXT, record TEXT)")
            store.execute("CREATE TABLE cre_capa_links (capa_id TEXT, kind TEXT, ref TEXT)")
            store.execute("INSERT INTO cre_capa VALUES ('LCAPA-TEST', ?)", (json.dumps({
                "state": "EFFECTIVENESS_OBSERVING", "root_cause_status": "VERIFIED", "prevention_test_id": "test",
            }),))
            store.executemany("INSERT INTO cre_capa_links VALUES ('LCAPA-TEST', ?, ?)",
                              [("WORK_ORDER", "WO-FIXTURE"), ("FIX_REVISION", "review-fix"), ("QUALIFIED_RUNTIME", outside)])
        save(ticket, change)
        with pytest.raises(ValueError, match="MODULE_REVIEW_CORRECTION_UNQUALIFIED"):
            tick(lane, dep, "WO-MODULE")
        save(ticket, {**change, "source": outside})
        with pytest.raises(ValueError, match="MODULE_REVIEW_CORRECTION_SCOPE"):
            tick(lane, dep, "WO-MODULE")
        with sqlite3.connect(db) as store:
            store.execute("INSERT INTO cre_capa_links VALUES ('LCAPA-TEST','QUALIFIED_RUNTIME',?)", (chosen,))
        save(ticket, change)
    assert tick(lane, dep, "WO-MODULE") == "MODULE_QUEUED"
    assert tick(lane, dep, "WO-MODULE") == "MODULE_QUEUED"
    files = sorted((work / "commands").glob("*.json"))
    assert len(files) == 2
    assert json.loads(files[-1].read_bytes()) == {
        "work_order": "WO-MODULE", "previous": "WO-FIXTURE", "through": "handoff", "source": chosen,
    }


def test_final_proposal_survives_tool_failure_and_an_interrupted_successor_without_earning_early_credit(tmp_path, monkeypatch):
    from forge_factory.lrtx import swe3_tasks as tasks
    from forge_factory.lrtx.swe2_acceptance import identity

    def order(name, prev):
        root = tmp_path / name / "detailed-design"
        data = {
            "work_order": name,
            "input_receipt": "architecture",
            "profile_sha256": "profile",
            "previous": str(prev) if prev else None,
        }
        tasks.save(root / "order.json", {**data, "order_sha256": identity(data)})
        return root

    first = order("WO-FIRST", None)
    interrupted = order("WO-SECOND", first)
    successor = order("WO-THIRD", interrupted)
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = first.parent, first, None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"author": "fixture"}, {}
    packet = {"accounting": {"estimated_prompt_tokens": 15}, "input_hash": "packet"}
    monkeypatch.setattr(tasks.structured, "packet", lambda **kwargs: packet)
    calls = []

    def model(*args, **kwargs):
        calls.append(True)
        return {"doc": {"design": "produced by the test double"}, "errors": []}

    monkeypatch.setattr(tasks.structured, "call", model)
    args = ("author", "one-operation", "describe it", [], tasks.obj(design=tasks.TEXT))

    def broken(doc):
        raise RuntimeError("installed tool does not support the request")

    with pytest.raises(RuntimeError, match="installed tool"):
        runner.perform(*args, broken)
    assert not list((first / "tasks").glob("*/*.json"))
    assert len(list((first / "unverified-tasks").glob("*/*.json"))) == 1
    runner.run, runner.previous = successor, interrupted
    validations = []

    def restored(doc):
        validations.append(doc["design"])
        return []

    proposal = runner.perform(*args, restored, proposal_only=True)
    assert "proposal_sha256" in proposal and "receipt_sha256" not in proposal
    assert not list((successor / "tasks").glob("*/*.json"))
    assert runner.perform(*args, lambda _: ["unverified expected result"], proposal_only=True) is None
    assert calls == [True] and validations == ["produced by the test double"]
    validations.clear()
    result = runner.perform(*args, restored)
    assert len(calls) == 1 and validations == ["produced by the test double"]
    assert tasks.checked_receipt(successor / "tasks/one-operation" / (result["key"] + ".json"), result["key"]) == result

    runner.run, runner.previous = interrupted, successor
    with pytest.raises(ValueError, match="UNBOUND_PREVIOUS_ORDER"):
        list(tasks.previous_orders(runner.run, runner.previous))


def test_floor_reports_one_grouped_order_and_counts_contracts_separately_from_inspection(tmp_path, monkeypatch):
    from forge_factory.common import utc_now
    from forge_factory.lrtx import floor_api
    from forge_factory.lrtx.swe2_acceptance import identity
    from forge_factory.lrtx.swe3_tasks import save

    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    wo = "WO-TEST-SWE3-TIM-QUAL"
    base = tmp_path / "workorders" / wo
    (base / "workspace/.forge-run").mkdir(parents=True)
    root = base / "detailed-design"
    at = utc_now()
    order = {
        "work_order": wo,
        "created_at": at,
        "through": "handoff",
        "phase": "SWE.3",
        "input_receipt": identity("accepted-architecture"),
        "pilot_operations": ["A", "B"],
        "units": [{"component": "HAL_TIM"}, {"component": "LL_TIM"}],
    }
    save(root / "order.json", {**order, "order_sha256": identity(order)})
    save(root / "stages/intake.json", {"stage": "intake"})
    save(
        root / "status.json",
        {
            "work_order": wo,
            "stage": "detailed_design",
            "state": "RUNNING",
            "completed": 1,
            "total": 2,
            "operation": "B",
            "unit": "SWU-LL-13",
            "at": at,
        },
    )
    result = floor_api.floor(focus=wo)
    assert [row["wo"] for row in result["orders"]] == [wo]
    assert [h["state"] for h in result["halls"][:2]] == ["pending", "pending"]
    assert result["focus"]["phases_passed"] == 0
    evidence = {"swe2": order["input_receipt"], "source": "WO-ACCEPTED-SWE1"}
    intake = {"stage": "intake", "order": identity(order), "evidence": evidence, "sha256": identity(evidence)}
    save(root / "stages/intake.json", {**intake, "order": identity("another-order")})
    assert floor_api.floor(focus=wo)["focus"]["phases_passed"] == 0
    save(root / "stages/intake.json", intake)
    result = floor_api.floor(focus=wo)
    assert [(h["state"], h["entered"], h["passed"]) for h in result["halls"][:2]] == [("carried", 0, 0)] * 2
    assert result["focus"]["phases_passed"] == 2
    assert [h["state"] for h in floor_api.floor()["halls"][:2]] == ["idle", "idle"]
    hall = next(h for h in result["halls"] if h["id"] == "SWE.3")
    assert hall["passed"] == hall["inspected"] == 0
    assert len(hall["cells"]) == 9
    (current,) = (c for c in hall["cells"] if c["current"])
    assert current["bar"] == {"kind": "measured", "done": 1, "total": 2, "unit": "operation contracts", "running": True}
    from forge_factory.lrtx import swe3_floor

    save(root / "activity.json", {"task": "declare-HAL_TIM-static", "role": "swe3-author", "attempt": 1, "at": at})
    cell = next(c for c in swe3_floor.view(root, 0, wo)["swe3_cells"] if c["current"])
    assert "HAL_TIM · static diagram" in cell["job"] and "SWU-LL-13" not in cell["job"]
def test_sequence_labels_bind_only_source_proven_identifier_spelling():
    from forge_factory.lrtx import swe3_design as design

    op = "LL_SPI_Enable"
    other = "HAL_SPI_Setup"
    mixed_case = "LL_spi_ENABLE"
    functions = {op: {}, other: {}}
    effects = {op: ("CR1.SPE", "SET_BIT", "1")}
    message = {"sender": "Caller", "receiver": "Controller", "kind": "call",
               "message": f"{mixed_case} sets CR1.spe; preserve LL_spi_Other and node.CR1.spe",
               "condition": "CR1.spe is clear"}
    answer = {"messages": [message], "rationale": "Retain the source order."}
    spellings = design.sequence_identifier_spellings({"functions": functions}, {op: {}}, effects)
    revised = design.bind_sequence_identifiers(answer, spellings)
    assert revised == {**answer, "messages": [{**message,
        "message": "LL_SPI_Enable sets CR1.SPE; preserve LL_spi_Other and node.CR1.spe",
        "condition": "CR1.SPE is clear",
    }]}
    ambiguous = {**functions, "LL_SPI_ENABLE": {}}
    spellings = design.sequence_identifier_spellings({"functions": ambiguous}, {op: {}}, {})
    assert design.bind_sequence_identifiers(answer, spellings) == answer


@pytest.mark.parametrize("family,field", [("TIM", "Period"), ("SPI", "Prescaler"), ("ADC", "ConversionCount")])
def test_assertion_bound_claim_reopens_only_the_affected_condition(family, field):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Init"
    predicate = f"IS_{family}_{field.upper()}"
    alias = predicate.lower()
    raw_claim = f"{alias} does not reject {field} <= 0U"
    row = {"form": "when", "condition": f"the approved build uses no-op assertions ({raw_claim})",
           "response": "return HAL_OK", "requirements": [], "authority": "Source authority",
           "oracle": f"Run {operation}(handle) and observe HAL_OK."}
    shape = "((MODE(handle) == 1) ? (((__VALUE__) > 0U) && (__VALUE__ <= 16U)) : ((__VALUE__) > 0U))"
    macro = {"path": "driver.h", "locator": f"{predicate}:L5-L6", "text": f"#define {predicate}(handle, __VALUE__) {shape}"}
    code = {"text": f"void {operation}(void) {{ assert_param({predicate}(handle, handle->Init.{field})); }}",
            "support": [macro]}
    item = design.spec_item(operation, row)
    issues = design.assertion_predicate_bound_issues(code, item)
    assert len(issues) == 1 and issues[0].startswith(f"SWE3_USPEC_ASSERTION_PREDICATE:{predicate}:")
    assert design.reference_repair_scope(row, [*issues, "SWE3_USPEC_AUTHORITY_UNRESOLVED:driver.c"]) == {
        "condition": None, "authority": None,
    }
    corrected = {**row, "condition": f"the approved build uses no-op assertions and {field} is 0U"}
    assert not design.assertion_predicate_bound_issues(code, design.spec_item(operation, corrected))
    for different_expression in (
        f"({shape} || MODE(handle) == 2)", f"({shape}, MODE(handle) == 2)",
        "(MODE(handle) ? (__VALUE__ > 0U) : (__VALUE__ >= 0U))", "(__VALUE__ > 0UL)",
        "(__VALUE__ > 0U ? (__VALUE__ <= 16U) : 1)",
    ):
        other = {**macro, "text": f"#define {predicate}(handle, __VALUE__) {different_expression}"}
        assert not design.assertion_predicate_bound_issues({**code, "support": [other]}, item)
    assert not design.assertion_predicate_bound_issues({**code, "support": [macro, macro]}, item)


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_weak_callback_repair_confines_the_author_to_the_delivered_body(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_DefaultCallback"
    scenario = f"SC_{family}_01"
    body = f"__weak void {operation}(void) {{ }}"
    code = {"text": body, "path": "driver.c", "locator": f"{operation}:L10-L14",
            "sha256": design.sha256_bytes(body.encode())}
    (tmp_path / code["path"]).write_text(body)
    bundle = {"source": tmp_path, "delivery": {"files": [{"path": code["path"], "sha256": code["sha256"]}]},
              "functions": {operation: {"returns": "void", "params": []}},
              "handoff": {"design": {"scenarios": [{"element": scenario}]}},
              "catalog": {operation: code}}
    authority = f"Approved architecture scenario {scenario} and driver.c#{code['locator']}."
    raw = {"form": "unconditional", "condition": "", "response": "dispatch the default callback",
           "requirements": [], "authority": authority, "oracle": "Observe the default callback call."}
    revised = {**raw, "response": "return without dispatching a callback",
               "oracle": "Inspect the delivered function body and confirm it contains no callback call."}
    monkeypatch.setattr(design, "operation_sources", lambda *_: {
        "direct": [], "scenario": {"element": scenario}, "code": code,
    })
    monkeypatch.setattr(design, "op_material", lambda *_: [])
    calls = []

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kw):
            assert role == "author"
            calls.append(task)
            if task.startswith("propose-uspec-"):
                answer = {"items": [raw]}
            else:
                assert schema["properties"]["items"]["maxItems"] == 1
                assert f"driver.c#{code['locator']}" in prompt and "application overrides" in prompt
                assert any(source["path"] == design.WEAK_CALLBACK_EVIDENCE for source in evidence)
                extra = {**revised, "response": "leave the peripheral state unchanged"}
                assert verify({"items": [revised, extra]})[0].startswith("SWE3_USPEC_AMENDMENT_SCOPE:")
                answer = {"items": [revised]}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), bundle, {}, operation, {"answer": {}})
    assert calls == [f"propose-uspec-{operation}", f"amend-uspec-{operation}-1"]
    assert result["answer"]["items"] == [design.spec_item(operation, revised, code)]


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
@pytest.mark.parametrize("cites_evaluating_definition", [False, True])
def test_swe3_records_an_unselected_assertion_build_as_applicability(tmp_path, monkeypatch, family, cites_evaluating_definition):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Init"
    scenario = f"SC_{family}_01"
    macro = {"path": "config.h", "locator": "assert_param:L3-L3", "text": "#define assert_param(expr) ((void)0U)"}
    enabled = {"path": "config.h", "locator": "assert_param:L2-L2",
               "text": "#define assert_param(expr) ((expr) ? (void)0U : assert_failed(__FILE__, __LINE__))"}
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14", "support": [macro, enabled],
            "text": f"int {operation}(void) {{ assert_param(Check()); return HAL_OK; }}"}
    material = {"direct": [], "scenario": {"element": scenario}, "code": code,
                "assertions": {"assert_param_effect": "NO_OP", "definition_conditions": {
                    "config.h#assert_param:L2-L2": [["ifdef", "USE_FULL_ASSERT", "then"]],
                }}}
    authority = f"Approved architecture scenario {scenario} and driver.c#{code['locator']}."
    supported = {"form": "unconditional", "condition": "", "response": "return HAL_OK",
                 "requirements": [], "authority": authority, "oracle": "Observe HAL_OK on return."}
    alternate = {**supported, "form": "where",
                 "condition": "the build enables assert (USE_FULL_ASSERT defined, assert_param expands to L2) and the input is invalid",
                 "response": "invoke assert_failed at the failing predicate", "oracle": "Observe the assertion hook."}
    if cites_evaluating_definition:
        alternate.update(form="if", response="terminate via assert_failed at the failing predicate",
                         condition="the build defines USE_FULL_ASSERT (assert_param expands per L2 to the evaluating form) "
                         "and the input is invalid")
    monkeypatch.setattr(design, "operation_sources", lambda *_: material)
    monkeypatch.setattr(design, "op_material", lambda *_: [])

    class Author:
        run = tmp_path

        def perform(self, role, task, prompt, evidence, schema, verify, **kw):
            assert role == "author" and task == f"propose-uspec-{operation}"
            assert verify({"items": [alternate]})[0].startswith("SWE3_USPEC_PROPOSAL_OUTSIDE_BUILD:")
            answer = {"items": [supported, alternate]}
            assert not verify(answer)
            return {"answer": answer, "receipt_sha256": task}

    result = design.spec_operation(Author(), {}, {}, operation, {"answer": {}})
    assert result["answer"]["items"] == [design.spec_item(operation, supported, code)]
    (exclusion,) = result["excluded_proposals"]
    assert {k: exclusion[k] for k in ("entry", "proposal", "parent", "source")} == {
        "entry": 2, "proposal": design.identity(alternate), "parent": scenario, "source": "config.h#assert_param:L3-L3",
    }
    assert design.unsupported_assertion_variant({**alternate, "requirements": ["SWR-002"]}, material) is None
    assert design.unsupported_assertion_variant({**alternate, "condition": "USE_FULL_ASSERT is not defined"}, material) is None
    assert design.unsupported_assertion_variant({**alternate, "condition": alternate["condition"] + " or the input is empty"},
                                                material) is None
    if cites_evaluating_definition:
        assert design.unsupported_assertion_variant({**alternate, "condition": alternate["condition"].replace("L2", "L3")},
                                                    material) is None
    assert design.unsupported_assertion_variant({**alternate, "response": "invoke assert_failed and return HAL_ERROR"}, material) is None
    assert design.unsupported_assertion_variant(alternate, {**material, "assertions": {}}) is None
    direct_call = {**code, "text": code["text"].replace("assert_param(Check())", "assert_failed(0, 0)")}
    assert design.unsupported_assertion_variant(alternate, {**material, "code": direct_call}) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_corrects_an_abbreviated_delivered_trigger_from_exact_source(tmp_path, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Transfer_Notify"
    alias = f"HAL_{family}_Notify"
    source = f"void {operation}(void) {{}}\n"
    (tmp_path / "driver.c").write_text(source)
    code = {"path": "driver.c", "locator": f"{operation}:L1-L1", "text": source,
            "sha256": design.sha256_bytes(source.encode())}
    bundle = {"source": tmp_path, "functions": {operation: {}}, "delivery": {"files": [code]},
              "handoff": {"design": {"note": f"{alias} is the architecture responsibility label."}}}
    item = {"statement": f"When the caller invokes the notification via {alias}, the {operation} function shall preserve its state.",
            "authority": f"Delivered source driver.c#{code['locator']}.", "oracle": "Observe the state after the call.",
            "requirements": []}
    assert not design.vendor_identifier_issues(bundle, operation, item["statement"])
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {operation}"
    assert issue in design.specification_behavior_issues(bundle, operation, item, code)
    revised = design.bind_archived_operation_trigger(bundle, operation, item, code)
    assert revised == {**item, "statement": item["statement"].replace(alias, operation)}
    assert issue not in design.specification_behavior_issues(bundle, operation, revised, code)
    for different in (
        {**item, "authority": item["authority"].replace("driver.c", "another.c")},
        {**item, "statement": item["statement"].replace("invokes the notification via", "has an interface labelled")},
    ):
        assert design.bind_archived_operation_trigger(bundle, operation, different, code) == different
    official = {**bundle, "functions": {operation: {}, alias: {}}}
    assert design.bind_archived_operation_trigger(official, operation, item, code) == item


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_detects_a_truncated_family_in_an_explicit_test_invocation(tmp_path, family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start_Transfer"
    alias = f"HAL_{family[0]}_Start_Transfer"
    source = f"void {operation}(void) {{}}\n"
    (tmp_path / "driver.c").write_text(source)
    code = {"path": "driver.c", "locator": f"{operation}:L1-L1", "text": source,
            "sha256": design.sha256_bytes(source.encode())}
    bundle = {"source": tmp_path, "functions": {operation: {}}, "delivery": {"files": [code]}}
    item = {"statement": f"The {operation} function shall start the transfer.", "oracle": f"With a valid handle, call {alias} and observe the transfer.",
            "authority": f"Delivered source driver.c#{code['locator']}.", "requirements": []}
    issues = design.specification_behavior_issues(bundle, operation, item, code)
    assert any(issue.startswith(f"SWE3_USPEC_ORACLE_INVOCATION_ALIAS:{alias}:") for issue in issues)
    assert design.reference_repair_scope({"oracle": item["oracle"]}, issues) == {"oracle": {alias}}
    revised = design.bind_archived_oracle_invocation(bundle, operation, item, code)
    assert revised == {**item, "oracle": item["oracle"].replace(alias, operation)}
    assert not design.specification_behavior_issues(bundle, operation, revised, code)
    ambiguous = {**bundle, "functions": {operation: {}, f"HAL_{family[0]}X_Start_Transfer": {}}}
    registered = {**bundle, "functions": {operation: {}, alias: {}}}
    for different in (ambiguous, registered):
        assert design.bind_archived_oracle_invocation(different, operation, item, code) == item
    for different in ({**item, "oracle": "Do not " + item["oracle"].split(", ")[1]},
                      {**item, "authority": item["authority"].replace("driver.c", "other.c")}):
        assert design.bind_archived_oracle_invocation(bundle, operation, different, code) == different


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_checks_the_exact_called_implementation_in_return_predicates(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start_Transfer"
    callee = f"{family}_DMA_Start_IT"
    alias = f"{family.title()}DMA_Start_IT"
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14",
            "text": f"int {operation}(void) {{ if ({callee}() != HAL_OK) {{ return HAL_ERROR; }} return HAL_OK; }}"}
    item = {"statement": f"If {alias} returns non-OK, then the {operation} function shall return HAL_ERROR.",
            "authority": f"Delivered source driver.c#{code['locator']}.", "requirements": [],
            "oracle": f"Inject a valid supported state where {alias} returns HAL_ERROR. Observe HAL_ERROR."}
    issue = f"SWE3_VENDOR_IDENTIFIER:{alias}:use the exact delivered identifier {callee}"
    assert issue in design.specification_behavior_issues({}, operation, item, code)
    expected = {**item, "statement": item["statement"].replace(alias, callee), "oracle": item["oracle"].replace(alias, callee)}
    assert design.bind_archived_called_return_names({}, operation, item, code) == expected
    assert issue not in design.specification_behavior_issues({}, operation, expected, code)
    wrong_file = {**item, "authority": item["authority"].replace("driver.c", "other.c")}
    assert design.bind_archived_called_return_names({}, operation, wrong_file, code) == wrong_file
    distinct_api = {"functions": {alias: {}}}
    assert design.bind_archived_called_return_names(distinct_api, operation, item, code) == item
    ambiguous = {**code, "text": code["text"] + f"\nvoid Wrapper(void) {{ {family.title()}_DMA_Start_IT(); }}"}
    assert design.bind_archived_called_return_names({}, operation, item, ambiguous) == item


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_does_not_infer_a_clear_after_state_from_a_skipped_write(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Enable"
    code = {"path": "driver.c", "locator": f"{operation}:L10-L14",
            "text": f"void {operation}(Handle *h) {{ if (!TriggerMode(h)) {{ Enable(h); }} }}"}
    item = {"statement": f"If trigger mode is selected, then the {operation} function shall leave the enable bit (ARM in CTRL) cleared.",
            "oracle": "For trigger mode, observe that ARM is clear after the call.", "requirements": [],
            "authority": f"Delivered source driver.c#{code['locator']}. The trigger branch skips the enable write. "
                         "The remains-clear observation requires a clear ARM at entry."}
    issue = design.preservation_precondition_issues(operation, item, code)
    assert len(issue) == 1 and issue[0].startswith("SWE3_USPEC_PRESERVATION_PRECONDITION:ARM:")
    assert issue[0] in design.specification_behavior_issues({}, operation, item, code)
    preserved = {**item, "statement": item["statement"].replace("leave the enable bit (ARM in CTRL) cleared",
                                                                "preserve the pre-call value of ARM in CTRL"),
                 "oracle": "Observe that ARM equals its pre-call value."}
    assert not design.preservation_precondition_issues(operation, preserved, code)
    precondition = {**item, "statement": item["statement"].replace("mode is selected", "mode is selected and ARM is clear at entry")}
    assert design.preservation_precondition_issues(operation, precondition, code)
    assert not design.preservation_precondition_issues(operation, {**precondition, "oracle": "Set a clear ARM before the call."}, code)
    different = {**item, "authority": item["authority"].replace("skips the enable write", "executes the enable write")}
    assert not design.preservation_precondition_issues(operation, different, code)


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_reference_repair_can_bind_an_unranged_owning_operation(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start_DMA"
    malformed = f"HAL_{family}Start_DMA"
    code = {"path": "drivers/peripheral.c", "locator": f"{operation}:L10-L14",
            "text": f"int {operation}(void) {{ return HAL_OK; }}"}
    bundle = {"functions": {operation: {}}}
    draft = {"authority": f"peripheral.c#{malformed}", "oracle": "observe HAL_OK"}
    diagnostics = design.c_symbol_reference_issues(draft["authority"], code, "SWE3_USPEC_AUTHORITY_UNRESOLVED")
    assert len(diagnostics) == 1
    assert design.bound_unranged_operation_authority(bundle, operation, code, draft, diagnostics) == (
        f"drivers/peripheral.c#{operation}:L10-L14"
    )
    assert design.bound_unranged_operation_authority(bundle, operation, code, draft, [*diagnostics, "unrelated"]) is None
    assert design.bound_unranged_operation_authority({"functions": {malformed: {}}}, operation, code, draft, diagnostics) is None
    for different in (f"unrelated/peripheral.c#{malformed}", f"peripheral.c#{malformed}:L4-L8",
                      f"peripheral.c#{malformed} and another claim", f"peripheral.c#HAL_{family}_Stop_DMA"):
        changed_issues = design.c_symbol_reference_issues(different, code, "SWE3_USPEC_AUTHORITY_UNRESOLVED")
        assert design.bound_unranged_operation_authority(bundle, operation, code, {**draft, "authority": different}, changed_issues) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_attribution_restores_only_the_owning_operation_case(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Stop_DMA"
    alias = f"HAL_{family.lower()}_Stop_DMA"
    code = {"path": "drivers/peripheral.c", "locator": f"{operation}:L10-L14", "text": f"int {operation}(void) {{}}"}
    draft = {"authority": f"peripheral.c#{alias}:L10-L14"}
    original = design.authority_issues(draft, code)
    assert len(original) == 1
    assert design.bound_ranged_authority_case(operation, code, draft, original) == {
        "authority": f"drivers/peripheral.c#{operation}:L10-L14",
    }
    for different in (f"unrelated/peripheral.c#{alias}:L10-L14", f"peripheral.c#{alias}:L11-L12",
                      f"peripheral.c#{alias}:L9-L13", f"peripheral.c#HAL_{family}_Start_DMA:L10-L14"):
        changed = {"authority": different}
        assert design.bound_ranged_authority_case(operation, code, changed, design.authority_issues(changed, code)) is None
    ambiguous = {**code, "support": [{**code, "locator": f"{alias}:L20-L24"}]}
    assert design.bound_ranged_authority_case(operation, ambiguous, draft, design.authority_issues(draft, ambiguous)) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_inline_template_token_is_rejected_before_review(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Configure"
    row = {"form": "if", "condition": f"{operation} is called with an enabled handle",
           "response": "return HAL_OK", "requirements": [], "authority": "Delivered implementation.",
           "oracle": "Observe HAL_OK on return."}
    for token in ("@argop@", "@OPERATION@", "@function@"):
        invalid = {**row, "condition": row["condition"].replace(operation, token)}
        issues = design.specification_issues(operation, set(), {"items": [design.spec_item(operation, invalid)]})
        assert any(issue.startswith("SWE3_USPEC_SCHEMA_PLACEHOLDER:1:") for issue in issues)
    assert not design.specification_issues(operation, set(), {"items": [design.spec_item(operation, row)]})


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_binds_split_operation_citation_only_with_its_exact_range(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start_DMA"
    alias = f"HAL_{family}Start DMA"
    code = {"path": "drivers/peripheral.c", "locator": f"{operation}:L10-L14", "text": f"int {operation}(void) {{}}"}
    bundle = {"functions": {operation: {}}}
    draft = {"authority": f"Delivered peripheral.c#{alias}:L10-L14 (trigger branch). Approved architecture scenario SC_01.",
             "condition": "the trigger build is selected"}

    def bind(row, known=bundle):
        issues = design.c_symbol_reference_issues(row["authority"], code, "SWE3_USPEC_AUTHORITY_UNRESOLVED")
        return design.bound_split_operation_authority(known, operation, code, row, issues)

    assert bind(draft) == (f"Delivered drivers/peripheral.c#{operation}:L10-L14 (trigger branch). "
                           "Approved architecture scenario SC_01.")
    assert bind(draft, {"functions": {operation: {}, f"HAL_{family}Start_DMA": {}}}) is None
    for changed in (draft["authority"].replace("L10-L14", "L10-L13"),
                    draft["authority"].replace("peripheral.c", "different/peripheral.c"),
                    draft["authority"].replace("Start DMA", "Stop DMA")):
        assert bind({**draft, "authority": changed}) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_binds_a_damaged_owning_citation_within_its_original_line_range(family):
    from forge_factory.lrtx import swe3_design as design

    operation = f"HAL_{family}_Start_DMA"
    alias = f"Hal_{family}Start_DMA"
    code = {"path": "drivers/peripheral.c", "locator": f"{operation}:L10-L14"}
    bundle = {"functions": {operation: {}}}
    original = {"authority": f"SC_01; IF_Setup; peripheral.c#{alias}:L11-L13"}

    def bind(row, source=bundle):
        issues = design.authority_issues(row, code)
        return design.bound_ranged_operation_authority(source, operation, code, row, issues)

    assert bind(original) == f"SC_01; IF_Setup; drivers/peripheral.c#{operation}:L11-L13"
    assert bind(original, {"functions": {operation: {}, alias: {}}}) is None
    for field, changed in (("peripheral.c", "mismatched/peripheral.c"), ("L11-L13", "L9-L13"),
                           ("L11-L13", "L11-L17"), ("L11-L13", "L13-L11"), (alias, f"Hal_{family}Stop_DMA")):
        assert bind({"authority": original["authority"].replace(field, changed)}) is None


@pytest.mark.parametrize("family", ["TIM", "SPI", "ADC"])
def test_swe3_register_inventory_reopens_unsupported_access_and_its_oracle(tmp_path, monkeypatch, family):
    from forge_factory.lrtx import swe3_design as design

    op = f"HAL_{family}_Reset"
    manual = "scoped-reference.md"
    text = (f"### 4.5 Supported registers\n#### 4.5.1 Control ({family}x_CTRL)\n"
            f"#### 4.5.2 Status ({family}x_STAT)\n#### 4.5.3 {family}x register map\n"
            f"Table 7. {family} register map and reset values\nOffset   Register name\n"
            f"0x00 {family}x_CTRL\n0x04 {family}x_STAT\n")
    path = tmp_path / manual
    path.write_text(text)
    bundle = {"source": tmp_path, "files": {manual: design.sha256_bytes(text.encode())}}
    rule = {"manual": manual, "section": "4.5", "operation_prefixes": [f"HAL_{family}_"],
            "authority_label": "Reference manual register definitions for the approved devices",
            "heading_pattern": r"(CFG\d+)", "mention_pattern": r"\bCFG(\d+)(?:-CFG(\d+))?\b", "register_stem": "CFG"}
    monkeypatch.setattr(design.swe3_module, "rules", lambda *_: {"register_scope": rule})
    code = {"text": "void Reset(Handle *h) { if (SupportsOptional(h)) { ClearOptional(h); } }",
            "support": [{"text": "#define ClearOptional(h) ((h)->Instance->OPTION = 0U)"}]}
    row = {"condition": "the supported hardware instance is selected", "response": "keep the OPTION_EN bit unchanged",
           "oracle": f"Set {family}x_OPTION_EN and call {op}(h). Read OPTION back."}
    issues = design.register_map_access_issues(bundle, op, {"statement": row["response"], "oracle": row["oracle"]}, code)
    assert len(issues) == 1 and issues[0].startswith("SWE3_USPEC_REGISTER_MAP_ACCESS:OPTION:")
    fields = design.register_scope_fields(bundle, op, row, code)
    assert design.reference_repair_scope(row, issues, fields) == {"response": None, "oracle": None}
    assert not design.register_map_access_issues(bundle, op, {"statement": "skip the optional helper",
                                                     "oracle": "Do not read OPTION. Verify the helper is skipped."}, code)
    assert not design.register_map_access_issues(bundle, op, {"statement": "skip the optional helper",
                                                     "oracle": "Do not set or read OPTION."}, code)
    for oracle in ("Set or read OPTION.", "Do not set CTRL, then read OPTION.",
                   "Do not set or read OPTION. Read OPTION again."):
        assert design.register_map_access_issues(bundle, op, {"statement": "skip the optional helper", "oracle": oracle}, code)
    assert not design.register_map_access_issues(bundle, op, {"statement": "read CTRL", "oracle": "Set CTRL_EN."}, code)
    basic, extended = (f"{family}_MODE_BASIC", f"{family}_MODE_EXTENDED")
    dispatch = {"text": (
        f"int {op}(Handle *h, int Mode) {{ switch (Mode) {{ "
        f"case {basic}: h->Instance->CTRL = 0; break; "
        f"case {extended}: h->Instance->OPTION |= 1; break; default: return ERROR; }} return OK; }}"
    )}
    description = {
        "statement": f"If Mode is {basic} or {extended} on a supported device, then the {op} function shall return OK.",
        "oracle": "Call the function with each selected mode and observe the return.",
    }
    scoped = design.register_switch_scope_issues(bundle, op, description, dispatch)
    assert len(scoped) == 1 and scoped[0].startswith("SWE3_USPEC_REGISTER_MAP_ACCESS:OPTION:")
    assert f"for {extended}." in scoped[0] and f"for {basic}" not in scoped[0]
    guarded = {**description, "statement": description["statement"].replace("on a supported device",
                                                                                 "on a supported device valid for that mode")}
    assert not design.register_switch_scope_issues(bundle, op, guarded, dispatch)
    simple = {**description, "statement": description["statement"].replace(f" or {extended}", "")}
    assert not design.register_switch_scope_issues(bundle, op, simple, dispatch)
    discarded = {**description, "statement": description["statement"].replace(f"{basic} or {extended}", f"not {extended}")}
    assert not design.register_switch_scope_issues(bundle, op, discarded, dispatch)
    default_claim = {**guarded, "oracle": "Every unsupported Mode value routes to the default branch and returns ERROR."}
    diagnosed, = design.register_switch_scope_issues(bundle, op, default_claim, dispatch)
    assert f"for {extended}." in diagnosed and "no explicit switch case" in diagnosed
    correct_default = {**default_claim, "oracle": "Call with a value that matches no explicit switch case. Expect ERROR."}
    assert not design.register_switch_scope_issues(bundle, op, correct_default, dispatch)
    numbered = {**dispatch, "text": dispatch["text"].replace(basic, f"{family}_MODE_0").replace(extended, f"{family}_MODE_7")}
    unsupported = {
        "statement": f"When the build compiles assert_param to a no-op and an unsupported Mode "
                     f"(Mode 7 on the approved device) is supplied, the {op} function shall run the branch and return OK.",
        "oracle": "Observe the return using Mode 0.",
    }
    approval = {"assert_param_effect": "NO_OP"}
    monkeypatch.setattr(design, "assertion_evidence", lambda *_: (approval, []))
    unsupported_issue, = design.register_switch_scope_issues(bundle, op, unsupported, numbered)
    assert f"for {family}_MODE_7." in unsupported_issue and "leaves the register access unguarded" in unsupported_issue
    valid_mode = {**unsupported, "statement": unsupported["statement"].replace("Mode 7", "Mode 0")}
    assert not design.register_switch_scope_issues(bundle, op, valid_mode, numbered)
    approval["assert_param_effect"] = "CHECK_SELECTED_DEFINITION"
    assert not design.register_switch_scope_issues(bundle, op, unsupported, numbered)
    partial = text.replace(f"0x04 {family}x_STAT", "")
    path.write_text(partial)
    partial_bundle = {**bundle, "files": {manual: design.sha256_bytes(partial.encode())}}
    assert not design.register_map_access_issues(partial_bundle, op, {"statement": row["response"], "oracle": row["oracle"]}, code)
