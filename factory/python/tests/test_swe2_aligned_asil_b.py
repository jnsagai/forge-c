"""Regression coverage for independent ASIL B ++ verdicts in the aligned SWE.2 pilot."""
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
            "interfaces": [], "allocation": [], "scenarios": [], "deviations": [],
            "repair": {"expected": "", "changed": "", "evidence": "", "adjacent_checks": ""}}


def verdict(item, result="PASS"):
    return {"id": item, "verdict": result, "evidence": "Reviewed the SPI design and recorded the observed behavior.",
            "affected_element": "SPI transfer", "expected": "The IRQ acknowledges completion.",
            "observed": "The IRQ and caller both acknowledge completion.", "correction": "Assign acknowledgement to the IRQ."}


@pytest.fixture
def inspection(tmp_path, monkeypatch, design):
    checks, scopes, checklist_seal, _ = pilot.checklist()
    inputs = "pinned-swe1-and-delivery"
    run = tmp_path / "run"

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
        assert any("frozen PlantUML" in row["path"] for row in sources)
        scope = task.split(":", 1)[1]
        inspections.append(scope)
        assigned = pilot.checks_for(scope, scopes, {})
        properties = pilot.asil_b_items(checks, assigned)
        assert all(any(line.startswith(item) for line in criteria) for item in properties)
        locator = f"design/static/{scope}" if scope != pilot.OVERALL else "design/static"
        response = {"items": [dict(verdict(item), editorial=False) for item in assigned], "asil_b": []}
        for item in properties:
            cited_component = "HAL_SPI" if scope == pilot.OVERALL else scope
            citations = [{"source": locator, "excerpt": f"as {cited_component}"}]
            if item == "ISO6-T04-1B":
                citations.append({"source": "input/1", "excerpt": "shall complete the transfer"})
            response["asil_b"].append({**verdict(item, "FAIL" if (scope, item) in failures else "PASS"),
                                       "citations": citations})
        return response

    monkeypatch.setattr(pilot, "model_call", model_call)
    baseline = pilot.freeze(run, design, inputs, checklist_seal)
    cache = {}

    def inspect(doc=design, baseline_id=baseline):
        return pilot.inspect_all(tmp_path, run, {}, doc, baseline_id, inputs, checks, scopes, checklist_seal, cache)

    return inspect, run, baseline, inputs, checks, checklist_seal, inspections, failures, cache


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
    assert pilot.finish(run, baseline, report, clean=True) == 2
    package = pilot.read(run / "offline_review.json")
    assert package["phase_outcome"] == "BLOCKED"
    assert package["inspection"]["asil_b"] == report["asil_b"]


@pytest.mark.parametrize("case", ["missing", "duplicate", "invented", "foreign", "no-upstream"])
def test_inspection_requires_current_scoped_property_evidence(case, design):
    checks, _, _, _ = pilot.checklist()
    assigned = ["SWE2-28"]
    item = "ISO6-T04-1B"
    material = pilot.review_material("HAL_SPI", design)
    refs = pilot.citation_sources(material, [{"path": "SWE1", "text": "Transfer shall complete", "sha256": "input"}])
    row = {**verdict(item), "citations": [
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
        pilot.validate_review("HAL_SPI", response, assigned, pilot.asil_b_items(checks, assigned), refs)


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
