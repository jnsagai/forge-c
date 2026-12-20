"""Synthetic, model-free checks for expanded UT identity and the compile-only host backend."""

import json

import pytest
from forge_factory.common import canonical_json, sha256_bytes, sha256_file
from forge_factory.inspection import swtrace, uspec_plan
from forge_factory.lrtx import swe4
from forge_factory.mcp import sdk
from forge_factory.mcp.servers import evidence
from forge_factory.mcp.servers import tests as host


def test_allocate_more_than_1900_cases_and_preserve_legacy_ids(tmp_path):
    unit = tmp_path / swtrace.UNITS_MD
    unit.parent.mkdir(parents=True)
    unit.write_text(
        "## SWU-HAL-01 Synthetic unit\n- Functions: operation\n"
        + "".join(f"- **USPEC-HAL-01-{i:02d}** The operation shall return {i}U.\n" for i in range(1, 1902))
    )
    plan = uspec_plan.build(tmp_path)
    ids = [row["ut"] for row in plan["tasks"]]
    assert len(ids) == len(set(ids)) == 1901
    assert (ids[0], ids[998], ids[999], ids[-1]) == ("UT-001", "UT-999", "UT-1000", "UT-1901")
    trace = tmp_path / uspec_plan.TRACE
    trace.parent.mkdir(parents=True)
    trace.write_text("requirement_id,test_id,test_file\nSWR-001,UT-1901,software/tests/unit/test_old.c\n")
    shifted = uspec_plan.build(tmp_path)
    assert shifted["tasks"][0]["ut"] == "UT-1902"
    assert shifted["tasks"][-1]["ut"] == "UT-3802"
    assert shifted["superseded_swe1_unit_rows"][0]["test_id"] == "UT-1901"


def test_long_ids_remain_distinct_in_source_and_execution_evidence(tmp_path):
    cpp = tmp_path / "test_cases.cpp"
    cpp.write_text("""/** @test UT-001 @verifies USPEC-HAL-01-01 */
TEST(SWU_HAL_01, UT_001) { EXPECT_TRUE(true); }
/** @test UT-1000 @verifies USPEC-HAL-01-02 */
TEST(SWU_HAL_01, UT_1000) { EXPECT_TRUE(true); }
/** @test UT-1901 @verifies USPEC-HAL-01-03 */
TEST(SWU_HAL_01, UT_1901) { EXPECT_TRUE(false); }
/** @test UT-10000 @verifies USPEC-HAL-01-04 */
TEST(SWU_HAL_01, UT_10000) { EXPECT_TRUE(true); }
""")
    ids = ["UT-001", "UT-1000", "UT-1901", "UT-10000"]
    assert list(host.gtest_ids([cpp])) == ids
    assert [row["test"] for row in swtrace.tagged_tests([cpp], tmp_path)] == ids
    assert list(evidence._gtest_bodies(cpp.read_text())) == ids
    xml = tmp_path / "results.xml"
    xml.write_text(
        '<testsuites><testsuite name="SWU_HAL_01">'
        + "".join(
            f'<testcase name="{ut.replace("-", "_")}" classname="SWU_HAL_01" status="run">'
            + ('<failure message="assertion failed"/>' if ut == "UT-1901" else "")
            + "</testcase>"
            for ut in ids
        )
        + "</testsuite></testsuites>"
    )
    results = host.gtest_results(xml)
    assert [row["id"] for row in results] == ids
    log = tmp_path / "results.log"
    log.write_text(
        "".join(f"{row['id']} {row['status']}\n" for row in results)
        + "UT-1000-RESULT PASS\nUT-1901a FAIL\nIT-002-EXTRA PASS\n"
    )
    assert swtrace.check_results([log]) == {
        "UT-001": "PASS",
        "UT-1000": "PASS",
        "UT-1901": "FAIL",
        "UT-10000": "PASS",
        "IT-002": "PASS",
    }
    assert swe4._failures({"issues": ["GTEST_FAIL:test_cases.cpp#UT-1901:assertion failed"]}) == {
        "UT-1901": ["GTEST_FAIL:test_cases.cpp#UT-1901:assertion failed"]
    }


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    (ws / "software/tests/unit").mkdir(parents=True)
    for key, value in {
        "FORGE_MCP_TRUST": "env",
        "FORGE_WORKSPACE": str(ws),
        "FORGE_ROLE": "swe4-author",
        "FORGE_PHASE": "SWE.4",
        "FORGE_STATE_DIR": str(tmp_path / "state"),
        "FORGE_EVENTS_DIR": str(tmp_path / "events"),
    }.items():
        monkeypatch.setenv(key, value)
    return ws


def _call(operation, coverage=False):
    op = next(op for op in host.OPERATIONS if op.name == operation)
    return sdk.invoke("forge-tests-mcp", op, {"coverage": coverage})


def _artifact(ws, ref, suffix):
    return ws / "evidence/raw" / (ref.rsplit(":", 1)[-1] + suffix)


def test_compile_only_links_but_does_not_run_failing_host_test(workspace):
    source = workspace / "software/tests/unit/test_cases.c"
    source.write_text('#include <stdio.h>\nint main(void) { puts("UT-1901 FAIL"); return 7; }\n')
    result = _call("compile_unit")
    assert result["status"] == "PASS", result
    assert result["metrics"]["executed_tests"] == 0
    assert result["metrics"]["compiled"] == 1
    log = _artifact(workspace, result["artifact_refs"][0], ".log").read_text()
    assert "clang" in log and " -> exit " not in log and "UT-1901 FAIL" not in log
    receipt_path = _artifact(workspace, result["artifact_refs"][1], ".json")
    assert sha256_file(receipt_path) == result["artifact_refs"][1].rsplit(":", 1)[-1]
    receipt = json.loads(receipt_path.read_text())
    assert receipt["inputs"] == host.unit_compile_inputs(workspace)
    assert receipt["input_sha256"] == sha256_bytes(canonical_json(receipt["inputs"]))
    assert receipt["input_sha256"] == result["metrics"]["compile_input_sha256"]
    exe = workspace / "build/tests-unit-compile/test_cases"
    assert receipt["executables"][str(source.relative_to(workspace))]["sha256"] == sha256_file(exe)
    assert not (workspace / "build/tests-unit").exists()
    assert not (workspace / "evidence/test-integrity.jsonl").exists()
    assert not list(exe.parent.glob("*.profraw"))
    run = _call("run_unit")
    assert run["status"] == "FAIL"
    assert "UT-1901 FAIL" in run["issues"]
    assert (workspace / "evidence/test-integrity.jsonl").is_file()
    source.write_text(source.read_text().replace("return 7", "return 0"))
    assert host.unit_compile_inputs(workspace) != receipt["inputs"]


def test_compile_only_reports_link_failure_and_refuses_other_role(workspace, monkeypatch):
    (workspace / "software/tests/unit/test_cases.c").write_text(
        "extern int missing(void); int main(void) { return missing(); }\n"
    )
    result = _call("compile_unit")
    assert result["status"] == "FAIL" and result["metrics"]["executed_tests"] == 0, result
    assert "BUILD_FAIL:test_cases.c" in result["issues"]
    assert not (workspace / "evidence/test-integrity.jsonl").exists()
    monkeypatch.setenv("FORGE_ROLE", "swe3-author")
    denied = _call("compile_unit")
    assert denied["status"] == "BLOCKED" and "ROLE_NOT_GRANTED" in denied["issues"][0]


def test_compile_only_blocks_target_adapter_without_executing(workspace, monkeypatch):
    from forge_factory.workflow.unit_target_observation import DECLARATION

    (workspace / DECLARATION).write_text("{}")
    monkeypatch.setattr(host, "run_argv", lambda *_args, **_kwargs: pytest.fail("must not execute"))
    result = _call("compile_unit")
    assert result["status"] == "BLOCKED"
    assert result["issues"] == ["UNIT_COMPILE_TARGET_BACKEND_UNSUPPORTED"]
    assert result["metrics"]["executed_tests"] == 0


def test_compile_only_uses_the_real_googletest_link_backend(workspace):
    from forge_factory import gtest_toolchain

    try:
        gtest_toolchain.load()
    except gtest_toolchain.GtestToolchainError as exc:
        pytest.skip(str(exc))
    source = workspace / "software/tests/unit/test_cases.cpp"
    source.write_text("#include <gtest/gtest.h>\nTEST(Toy, UT_1901) { EXPECT_EQ(1, 2); }\n")
    result = _call("compile_unit")
    assert result["status"] == "PASS", result
    receipt = json.loads(_artifact(workspace, result["artifact_refs"][1], ".json").read_text())
    assert "gtest" in receipt["toolchain"] and "clangxx" in receipt["toolchain"]
    assert result["metrics"]["executed_tests"] == 0
    assert not list((workspace / "build/tests-unit-compile").glob("*.xml"))
    run = _call("run_unit")
    assert run["status"] == "FAIL", run
    assert any(issue.startswith("GTEST_FAIL:test_cases.cpp#UT-1901:") for issue in run["issues"])


def test_coverage_closure_allocates_next_four_digit_case(tmp_path, monkeypatch):
    from forge_factory.lrtx import tools, visit

    unit = tmp_path / swtrace.UNITS_MD
    unit.parent.mkdir(parents=True)
    unit.write_text(
        "## SWU-HAL-01 Synthetic unit\n- Functions: operation\n- **USPEC-HAL-01-01** The operation shall return 1U.\n"
    )
    trace = tmp_path / uspec_plan.TRACE
    trace.parent.mkdir(parents=True)
    trace.write_text("requirement_id,test_id,test_file\nSWR-001,UT-1899,software/tests/unit/test_old.c\n")
    manifest = tmp_path / ".forge-run/manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"purpose": "ASPICE_ONLY"}))
    gap = {
        "id": "gap1",
        "kind": "branch",
        "file": "software/hal/driver.c",
        "line": 12,
        "function": "operation",
        "text": "input > 0U",
        "missing": "true outcome never taken",
    }
    coverage_before = {"status": "PASS", "metrics": {"line_pct": 100.0, "branch_pct": 50.0, "uncovered": [gap]}}
    coverage_after = {"status": "PASS", "metrics": {"line_pct": 100.0, "branch_pct": 100.0, "uncovered": []}}
    outputs = iter([coverage_before, coverage_after, coverage_after])
    monkeypatch.setattr(tools, "call", lambda *a, **k: next(outputs))
    monkeypatch.setattr(
        swe4,
        "_closure_case",
        lambda ws, g, ut: {
            "ut": ut,
            "gap": g,
            "unit": {"id": "SWU-HAL-01", "function": {"name": "operation"}},
            "swrs": [],
        },
    )
    tasks = []

    def author(ws, phase, task, *args):
        tasks.append(task)
        return {
            "status": "VALID",
            "doc": {
                "verdict": "test",
                "verifies": ["USPEC-HAL-01-01"],
                "kinds": ["positive"],
                "code": "approved test body",
            },
        }

    monkeypatch.setattr(visit, "run_task", author)
    monkeypatch.setattr(
        visit, "write_scoped", lambda ws, files, node: uspec_plan.write(ws, json.loads(files[uspec_plan.PLAN]))
    )
    monkeypatch.setattr(swe4, "_run_and_triage", lambda ws, model, budget, recs, rel: ({"status": "PASS"}, [], recs))
    result, defects, records, gaps, unreachable = swe4._closure(
        tmp_path, "unused-model", {}, [], "software/tests/unit/test_cases.cpp"
    )
    assert result["status"] == "PASS" and not (defects or gaps or unreachable)
    assert tasks == ["test:UT-1901"]
    assert records[0][1] == "UT_1901"
    assert uspec_plan.load(tmp_path)["closure"][0]["ut"] == "UT-1901"


@pytest.mark.parametrize("gtest", [False, True])
def test_rendered_typed_test_builds_and_executes_real_harness(workspace, gtest):
    from forge_factory.lrtx import swe4_specification as specification
    from test_swe4_staged import ORACLE, case, document

    if gtest:
        from forge_factory import gtest_toolchain

        try:
            gtest_toolchain.load()
        except gtest_toolchain.GtestToolchainError as exc:
            pytest.skip(str(exc))
        c = case(unit="SWU-HAL-01", operation="ReadHandle")
        d = document("handle.Value")
        fixture = (
            "#include <gtest/gtest.h>\n#include <stdint.h>\n"
            "static struct { uint32_t Value; } handle;\n"
            "static void ut_reset_regs() { handle.Value = 0U; }\n"
            "static uint32_t ReadHandle() { return handle.Value; }\n"
        )
        suffix = ".cpp"
        tail = ""
    else:
        c = case()
        d = document()
        fixture = (
            "#include <stdint.h>\n#include <stdio.h>\n"
            "static uint32_t registers[1];\nstatic int failures;\n"
            "static void ut_reset_regs(void) { registers[0] = 0U; }\n"
            "static uint32_t ReadValue(void) { return registers[0]; }\n"
            '#define CHECK(id, cond) do { if (cond) puts(id " PASS"); else { puts(id " FAIL"); failures++; } } while (0)\n'
        )
        suffix = ".c"
        tail = "int main(void) { ut_ut_1001(); return failures; }\n"
    source = workspace / ("software/tests/unit/test_typed" + suffix)
    source.write_text(fixture + specification.render(c, d, ORACLE, gtest=gtest) + tail)
    compiled = _call("compile_unit")
    assert compiled["status"] == "PASS", compiled
    assert compiled["metrics"]["executed_tests"] == 0
    run = _call("run_unit")
    assert run["status"] == "PASS", run
    assert swtrace.check_results([_artifact(workspace, run["artifact_refs"][0], ".log")])["UT-1001"] == "PASS"
