"""Model-free orchestration and renderer regression tests (model replies are test doubles)."""

from pathlib import Path

import pytest
from forge_factory.common import sha256_file
from forge_factory.lrtx import swe4_order
from forge_factory.lrtx import swe4_specification as spec
from forge_factory.lrtx import swe4_staged as flow
from forge_factory.lrtx.swe2_acceptance import identity
from forge_factory.lrtx.swe4_floor import STAGES, scope_receipt


def action(op, target="", operands=(), authority=""):
    return {"op": op, "target": target, "operands": list(operands), "authority": authority}


ORACLE = "The operation shall return the configured value."


def case(uid="UT-1001", unit="SWU-LL-01", operation="ReadValue"):
    return {
        "ut": uid,
        "unit": {"id": unit, "function": {"name": operation, "returns": "uint32_t"}},
        "uspec": f"{unit.replace('SWU', 'USPEC')}-01",
        "swrs": ["SWR-010"],
    }


def document(target="registers[0]"):
    expected = action("ASSERT_EQUAL", operands=("actual", "7U"), authority=ORACLE)
    return {
        "objective": "Return the configured value",
        "environment": "HOST",
        "limitations": "Synthetic host state only",
        "techniques": [
            {
                "method": method,
                "applicability": "APPLIED" if method == "requirements" else "NOT_APPLICABLE",
                "rationale": "synthetic scope",
            }
            for method in sorted(spec.METHODS)
        ],
        "preconditions": [action("RESET"), action("SET", target, ("7U",))],
        "steps": [{"action": action("CALL", "actual"), "expected": [expected]}],
        "postconditions": [expected],
        "cleanup": [action("RESET")],
    }


@pytest.mark.parametrize(
    "layer,operation,fixture,gtest",
    [("LL", "ReadValue", "registers[0]", False), ("HAL", "ReadHandle", "handle.Value", True)],
)
def test_render_and_export_are_module_agnostic(layer, operation, fixture, gtest):
    c = case(unit=f"SWU-{layer}-01", operation=operation)
    d = document(fixture)
    code = spec.render(c, d, ORACLE, gtest=gtest)
    assert operation + "()" in code and "@test UT-1001" in code
    assert ("EXPECT_EQ" if gtest else 'CHECK("UT-1001", swe4_ok)') in code
    assert "7U" in code and "ut_reset_regs()" in code
    exported = spec.export([(c, d)])
    assert "UT-1001-001" in exported and c["uspec"] in exported and "SWR-010" in exported


@pytest.mark.parametrize("operand", ["f()", "1; x=0", "x++", "x=1", "(x", "x/*y*/", "a,b"])
def test_operand_language_rejects_non_declarative_code(operand):
    with pytest.raises(ValueError):
        spec.expression(operand)


def test_authority_and_checklist_are_required():
    d = document()
    d["steps"][0]["expected"][0]["authority"] = "invented result"
    with pytest.raises(ValueError, match="AUTHORITY"):
        spec.render(case(), d, ORACLE)
    assert spec.review_errors(
        {"verdict": "PASS", "checks": [{"id": "authority", "verdict": "PASS", "reason": "source"}]}, flow.SPEC_CHECKS
    )


def setup_order(tmp_path, monkeypatch):
    parent = tmp_path / "ORDER-1"
    root, ws = parent / "unit-verification", parent / "workspace"
    root.mkdir(parents=True)
    ws.mkdir()
    harness = ws / "test_fixture.cpp"
    harness.write_text("pristine fixture")
    cases = [case(), case("UT-1002", "SWU-HAL-01", "ReadHandle")]
    ids = [c["ut"] for c in cases]
    inventory = [
        ["module"],
        ["module"],
        ids,
        ids,
        ids,
        ids,
        ids,
        ["module"],
        ["module"],
        ["SWU-LL-01", "SWU-HAL-01", "module"],
    ]
    body = {
        "schema": "forge-c/swe4-staged-order/1",
        "work_order": parent.name,
        "roles": {"author": "author-test", "inspector": "inspector-test"},
        "upstream_receipt": "upstream",
        "baseline_files": {},
        "stages": [
            {"id": name, "name": name, "unit": "scope", "scope_ids": inv}
            for name, inv in zip(STAGES, inventory, strict=True)
        ],
    }
    order = {**body, "order_sha256": identity(body)}
    flow.save(root / "order.json", order)
    monkeypatch.setattr(flow.swe4, "plan_cases", lambda *_a, **_kw: cases)
    monkeypatch.setattr(flow.swe4, "_harness", lambda _: harness)
    monkeypatch.setattr(flow.swe4, "_with_tests", lambda _, tests: "\n".join(code for _, code in tests))
    monkeypatch.setattr(flow.swe4, "_oracle_artifacts", lambda *_: [flow.task_source("oracle", ORACLE)])
    monkeypatch.setattr(
        flow.V,
        "write_scoped",
        lambda workspace, files, _: [(workspace / rel).write_text(content) for rel, content in files.items()],
    )
    monkeypatch.setattr(flow, "compile_digest", lambda _: sha256_file(harness))
    monkeypatch.setattr(
        flow,
        "case_spec",
        lambda _ws, c, _order, _budget, findings=None: {
            "document": document(),
            "packet": c["ut"],
            "role": "author-test",
            "oracle": identity(flow.oracle_sources(ws, c)),
        },
    )

    def review(_ws, _order, _budget, task, checks, documents):
        return {
            "document": {
                "verdict": "PASS",
                "checks": [{"id": check, "verdict": "PASS", "reason": "fixture"} for check in checks],
            },
            "packet": task,
            "role": "inspector-test",
            "inputs": identity(documents),
        }

    monkeypatch.setattr(flow, "review", review)
    calls = []

    def tool(_ws, _server, operation, args=None):
        calls.append(operation)
        return {
            "status": "PASS",
            "metrics": {"executed_tests": 0, "compile_input_sha256": sha256_file(harness)},
            "issues": [],
        }

    monkeypatch.setattr(flow, "tool", tool)
    monkeypatch.setattr(flow, "tool_evidence", lambda *_: [])
    monkeypatch.setattr(flow, "journal_evidence", lambda *_: None)
    monkeypatch.setattr(flow, "checked_compile", lambda *_, **_kw: {})
    monkeypatch.setattr(flow.swtrace, "check_results", lambda _: dict.fromkeys(ids, "PASS"))
    monkeypatch.setattr(flow, "coverage_inputs", lambda _: {"test.profraw": "fixture"})
    monkeypatch.setattr(flow.coverage_gate, "evaluate", lambda *_: {"status": "PASS", "target_met": True})
    monkeypatch.setattr(flow.coverage_gate, "report_lines", lambda _: ["fixture coverage"])
    return root, ws, order, calls


def test_order_enforces_independent_pre_execution_gates(tmp_path, monkeypatch):
    root, ws, order, calls = setup_order(tmp_path, monkeypatch)
    with pytest.raises(flow.Blocked, match="PREREQUISITE"):
        flow.stage(root, "execution", {})
    assert calls == []
    for name in STAGES[:5]:
        assert flow.stage(root, name, {})
    assert calls == ["compile_unit"]
    with pytest.raises(flow.Blocked, match="PREREQUISITE"):
        flow.stage(root, "execution", {})
    assert flow.stage(root, "implementation_review", {})
    (ws / "test_fixture.cpp").write_text("changed after independent review")
    with pytest.raises(flow.Blocked, match="SOURCE_CHANGED"):
        flow.stage(root, "execution", {})
    assert calls == ["compile_unit"]
    flow.invalidate(root, "implementation")
    for name in STAGES[4:]:
        assert flow.stage(root, name, {})
    assert calls == [
        "compile_unit",
        "compile_unit",
        "run_unit",
        "cppcheck",
        "clang_analyze",
        "llvm_coverage",
        "validate_trace",
    ]
    assert flow.verified_handoff(root.parent)["status"] == "PASS"
    assert scope_receipt(root, order, "execution", "UT-1001")[0] == "PASS"
    (ws / "workproducts/SWE.4/unit_test_specifications.csv").write_text("tampered")
    assert flow.verified_handoff(root.parent) is None


def test_failed_independent_spec_review_never_compiles(tmp_path, monkeypatch):
    root, _, order, calls = setup_order(tmp_path, monkeypatch)
    for name in STAGES[:3]:
        assert flow.stage(root, name, {})

    def fail(_ws, _order, _budget, _task, checks, _documents):
        return {
            "document": {
                "verdict": "FAIL",
                "checks": [{"id": c, "verdict": "FAIL", "reason": "fixture finding"} for c in checks],
            }
        }

    monkeypatch.setattr(flow, "review", fail)
    with pytest.raises(flow.Blocked, match="NO_PROGRESS"):
        flow.stage(root, "specification_review", {})
    assert calls == []
    assert scope_receipt(root, order, "specification_review", "UT-1001")[0] == "FAIL"
    assert list((root / "history").glob("*.json"))


def test_native_graph_has_all_stages_and_no_legacy_execute_path():
    dot, nodes = swe4_order.graph(Path("/isolated/order/unit-verification"), "local")
    assert tuple(nodes) == STAGES
    assert nodes["specification_review"]["role"] == "swe4-inspector"
    assert nodes["implementation_review"]["role"] == "swe4-inspector"
    assert "implementation_review -> execution" in dot
    assert "forge_factory.lrtx.runner tests" not in dot


def test_extra_unreviewed_test_cannot_compile(tmp_path, monkeypatch):
    root, ws, _, calls = setup_order(tmp_path, monkeypatch)
    for name in STAGES[:4]:
        assert flow.stage(root, name, {})
    (ws / "test_unreviewed.c").write_text("int main(void) { return 0; }")
    with pytest.raises(flow.Blocked, match="UNREVIEWED_TEST_EXECUTABLE"):
        flow.stage(root, "implementation", {})
    assert calls == []


def test_scope_coverage_missing_functions_is_blocking(tmp_path, monkeypatch):
    from forge_factory.brownfield import DELIVERY_DIR

    flow.save(tmp_path / DELIVERY_DIR / "scope.json", {"functions": [{"name": "first"}, {"name": "second"}]})
    monkeypatch.setattr(flow, "tool_evidence", lambda *_: [])
    monkeypatch.setattr(flow.coverage_gate, "evaluate", lambda *_: {"status": "PASS", "rows": []})
    result = {
        "status": "PASS",
        "metrics": {
            "scope_functions": 2,
            "scope_inventory_sha256": identity(["first", "second"]),
            "scope_missing_count": 1,
            "scope_unexecuted_count": 1,
        },
    }
    assert flow.checked_coverage(tmp_path, result)["status"] == "FAIL"
    result["metrics"].update(scope_missing_count=0, scope_unexecuted_count=0)
    assert flow.checked_coverage(tmp_path, result)["status"] == "PASS"


def test_blocked_gap_package_preserves_progress(tmp_path, monkeypatch):
    root, _, order, _ = setup_order(tmp_path, monkeypatch)
    assert flow.stage(root, "prepare", {})
    flow.blocked(root, order, "strategy", "fixture failure")
    package = flow.read(root / "blocked.json")
    assert package["package_status"] == "BLOCKED"
    assert package["scope_status"]["prepare"]["module"] == "PASS"
    assert package["scope_status"]["strategy"]["module"] == "NOT_RUN"
    assert flow.verified_handoff(root.parent) is None
