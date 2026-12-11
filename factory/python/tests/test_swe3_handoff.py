"""A grouped SWE.3 pilot may only intake a sealed and intact SWE.2 candidate."""

import pytest

from forge_factory.common import sha256_file
from forge_factory.lrtx import swe2_acceptance as swe2
from forge_factory.lrtx import swe2_aligned
from forge_factory.lrtx.swe3_handoff import accepted_architecture, review_profile, unit_inventory


def seal(path, row, field):
    body = {key: value for key, value in row.items() if key != field}
    swe2.write(path, {**body, field: swe2.identity(body)})


def upstream(tmp_path, *, with_finding=False):
    run = tmp_path / "WO-SWE2-HANDOFF" / "architecture"
    checks = [f"SWE2-{index:02d}" for index in range(1, 12)]
    policy = {"phase": "SWE.2", "checks": {"HAL_TIM": checks}, "threshold": 90, "manual_rework": False,
              "deferrable_checks": ["SWE2-07"], "required_artifacts": ["architecture_static.puml"]}
    policy["sha256"] = swe2.identity(policy)
    source = {"order": "WO-SWE1-HANDOFF", "baseline": "BL-SWE.1-001"}
    inputs, checklist = "intake-sha", "checklist-sha"
    swe2.register(run, policy, source, inputs)
    design = {"static": "@startuml\n@enduml", "dynamic": "", "state": "", "decisions": "Driver lifecycle",
              "allocation": [], "scenarios": []}
    baseline = swe2.identity({"design": design, "inputs": inputs, "checklist": checklist})
    frozen = run / "baselines" / baseline
    frozen.mkdir(parents=True)
    (frozen / "architecture_static.puml").write_text(design["static"] + "\n")
    (frozen / "architecture_static.svg").write_text("<svg/>")
    (frozen / "software_architecture.md").write_text(design["decisions"] + "\n")
    swe2.write(frozen / "architecture_evidence.json", {"allocation": [], "scenarios": []})
    files = {path.name: sha256_file(path) for path in frozen.iterdir()}
    swe2.write(frozen / "baseline.json", {"baseline": baseline, "inputs": inputs, "checklist": checklist, "files": files})

    verdicts = dict.fromkeys(checks, "PASS")
    findings, stop = [], None
    if with_finding:
        verdicts["SWE2-07"] = "FAIL"
        findings = [{"scope": "HAL_TIM", "id": "SWE2-07"}]
    total = len(checks)
    inspection = {"baseline": baseline, "passed": total - len(findings), "total": total, "findings": findings}
    inspection_sha = swe2.identity(inspection)
    if with_finding:
        stop = {"reason_code": "NO_VERIFIED_PROGRESS", "inspection_sha256": inspection_sha, "completed": 1, "limit": 1}
    review = {"verified_baseline": baseline, "asil_b": [],
              "items": [{"id": check, "verdict": verdict} for check, verdict in verdicts.items()]}
    seal(run / "review-checkpoint.json", {"baseline": baseline, "inputs": inputs, "checklist": checklist,
                                        "policy": policy["sha256"], "reviews": {"HAL_TIM": review}}, "sha256")
    outcome = "PASS_WITH_OPEN_FINDINGS" if with_finding else "PASS"
    seal(run / swe2.FINAL, {"work_order": run.parent.name, "phase_outcome": outcome, "baseline": baseline,
                           "package_status": "REVIEW_CANDIDATE", "source": source, "policy_sha256": policy["sha256"],
                           "settings": swe2.settings(run, policy), "inspection": inspection,
                           "inspection_sha256": inspection_sha, "holds": [], "stop": stop,
                           "open_findings": findings, "upstream_assumptions": []}, "receipt_sha256")
    return run, frozen


@pytest.mark.parametrize("with_finding", [False, True])
def test_swe3_carries_the_accepted_swe2_result_and_original_findings(tmp_path, with_finding):
    run, frozen = upstream(tmp_path, with_finding=with_finding)
    swe2.write(run / "inspection-000.json", {"baseline": "prior-rework-cycle"})
    handoff = accepted_architecture(run)
    assert handoff["baseline"] == frozen.name
    assert handoff["outcome"] == ("PASS_WITH_OPEN_FINDINGS" if with_finding else "PASS")
    assert len(handoff["open_findings"]) == with_finding


@pytest.mark.parametrize("with_finding", [False, True])
def test_swe3_reads_the_receipt_sealed_by_the_swe2_producer(tmp_path, with_finding):
    run, frozen = upstream(tmp_path, with_finding=with_finding)
    checkpoint_path = run / "review-checkpoint.json"
    checkpoint = swe2.read(checkpoint_path)
    review = checkpoint["reviews"]["HAL_TIM"]
    review.update(inspected_baseline=frozen.name, inspector="swe2-inspector", reused=False,
                  skill_sha256=swe2.identity("inspector-skill"))
    checks = {row["id"]: {"severity_if_failed": "minor"} for row in review["items"]}
    if with_finding:
        finding = next(row for row in review["items"] if row["verdict"] == "FAIL")
        finding.update(carry_forward=True, downstream_impact="Diagram caption only", closure_check="Compare labels",
                       affected_element="Static view caption", correction="Correct label", evidence="architecture_static.puml")
    seal(checkpoint_path, checkpoint, "sha256")
    summary = swe2_aligned.score(checkpoint["reviews"], checks)
    archived = {"baseline": frozen.name, "by_scope": checkpoint["reviews"], **summary}
    inspection_path = run / "inspection-001.json"
    swe2.write(inspection_path, archived)
    (run / swe2.FINAL).unlink()
    stop = swe2_aligned.quality_stop(summary, 1, "NO_VERIFIED_PROGRESS") if with_finding else None
    assert swe2_aligned.finish(run, frozen.name, summary, stop=stop) == 0
    assert accepted_architecture(run)["outcome"] == ("PASS_WITH_OPEN_FINDINGS" if with_finding else "PASS")

    for changed in ({"baseline": "other"}, {"by_scope": {}}, {"passed": 0}):
        swe2.write(inspection_path, {**archived, **changed})
        with pytest.raises(ValueError, match="SWE3_SWE2_INSPECTION_CHANGED"):
            accepted_architecture(run)
    inspection_path.unlink()
    with pytest.raises(ValueError, match="SWE3_SWE2_INSPECTION_CHANGED"):
        accepted_architecture(run)


def test_swe3_refuses_a_blocked_unsealed_or_modified_swe2_baseline(tmp_path):
    run, frozen = upstream(tmp_path)
    final = run / swe2.FINAL
    receipt = swe2.read(final)
    final.unlink()
    with pytest.raises(ValueError, match="SWE3_NEEDS_SEALED_SWE2_ACCEPTANCE"):
        accepted_architecture(run)
    swe2.write(final, {"phase_outcome": "BLOCKED", "package_status": "BLOCKED"})
    with pytest.raises(ValueError, match="SWE3_NEEDS_ACCEPTED_SWE2_BASELINE"):
        accepted_architecture(run)
    swe2.write(final, receipt)
    (frozen / "architecture_static.puml").write_text("modified")
    with pytest.raises(ValueError, match="FROZEN_ARCHITECTURE_BINDING_CHANGED"):
        accepted_architecture(run)


def test_swe3_refuses_a_pass_that_disagrees_with_the_frozen_verdicts(tmp_path):
    run, _ = upstream(tmp_path)
    path = run / "review-checkpoint.json"
    checkpoint = swe2.read(path)
    checkpoint["reviews"]["HAL_TIM"]["items"][0]["verdict"] = "FAIL"
    seal(path, checkpoint, "sha256")
    with pytest.raises(ValueError, match="SWE3_SWE2_MANDATORY_EVIDENCE_INCOMPLETE"):
        accepted_architecture(run)


def test_swe3_groups_operations_without_losing_scope_or_scenario_bindings():
    operations = ["HAL_TIM_Base_Init", "HAL_TIM_Base_DeInit"]
    design = {"scenarios": [{"component": "HAL_TIM", "operation": name, "element": "SC_TIM_10"} for name in operations]}
    group = {"id": "SWU-HAL-01", "component": "HAL_TIM", "responsibility": "Time base lifecycle",
             "operations": operations}
    [unit] = unit_inventory(design, [group])
    assert unit["id"] == "SWU-HAL-01"
    assert unit["operations"] == [{"operation": name, "scenario": "SC_TIM_10"} for name in sorted(operations)]
    with pytest.raises(ValueError, match="SWE3_UNALLOCATED_OPERATIONS:1"):
        unit_inventory(design, [{**group, "operations": operations[:1]}])
    with pytest.raises(ValueError, match="SWE3_INVALID_OPERATION_OWNER"):
        unit_inventory(design, [group, {**group, "id": "SWU-HAL-02"}])


def test_swe3_review_profile_binds_disjoint_scopes_and_shared_acceptance():
    profile = review_profile()
    assert profile["settings"] == {"threshold": 90, "manual_rework": False}
    assert not set(profile["per_unit"]) & set(profile["whole_detailed_design"])
    assert "S3-DD-01" in profile["per_unit"]
    assert {"S3-DD-05", "S3-CO-03", "S3-CO-04", "S3-VE-04"} <= set(profile["per_unit"])
    assert "S3-WH-01" in profile["whole_detailed_design"]
    assert [row["id"] for row in profile["progress"]][-2:] == ["rework", "handoff"]


def test_swe3_uspec_review_preserves_swe1_quality_at_unit_design_level():
    from forge_factory.common import REPO_ROOT, load_yaml

    profile = review_profile()["uspec_quality"]
    source = load_yaml(REPO_ROOT / "config/factory/swe1-requirements-quality.yaml")
    for level in ("individual", "set"):
        assert [row["id"] for row in profile[level]] == [row["id"] for row in source[level]]
    individual = {row["id"]: row for row in profile["individual"]}
    assert individual["IQ-05"] == source["individual"][4]
    assert "API" in individual["IQ-08"]["criterion"]
    assert "unit" in individual["IQ-10"]["criterion"]
    assert "EARS" in individual["IQ-11"]["criterion"]
    assert "SWE.4" in profile["set"][-1]["criterion"]


def test_swe3_profile_binds_the_aspice_practices_and_asil_b_methods_and_properties():
    profile = review_profile()
    assert set(profile["aspice_base_practices"]) == {f"SWE.3.BP{number}" for number in range(1, 6)}
    assert "S3-WH-03" in profile["aspice_base_practices"]["SWE.3.BP5"]
    practices = profile["asil_b_design_practices"]
    assert {row["id"] for row in practices["notations"] if row["asil_b"] == "++"} == {
        "ISO6-T05-1A", "ISO6-T05-1B",
    }
    assert {row["id"] for row in practices["implementation"] if row["asil_b"] == "++"} == {
        f"ISO6-T06-1{entry}" for entry in "ABCDFGHI"
    }
    for property_group, clause, items in (("design_properties", "8.4.3", "ABCD"),
                                          ("implementation_properties", "8.4.5", "ABCDEFGH")):
        rows = practices[property_group]
        assert {row["id"] for row in rows} == {f"ISO6-{clause}-{entry}" for entry in items}
        assert all(set(row) == {"id", "property", "evidence"} and row["evidence"] for row in rows)
