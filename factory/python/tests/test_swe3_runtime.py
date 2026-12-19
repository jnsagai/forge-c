"""Reproduce the installed role/tool mismatch before a model is asked to produce a diagram."""

import shutil

import pytest
from forge_factory.inspection.views import plantuml_jar
from forge_factory.lrtx import swe3_runtime


@pytest.mark.skipif(plantuml_jar() is None or not shutil.which("clang"), reason="requires installed PlantUML and Clang")
def test_author_and_inspector_use_the_installed_operation_schema_and_real_tools():
    result = swe3_runtime.check_runtime()
    assert set(result["checks"]) == {
        f"swe3-{role}/{op}" for role in ("author", "inspector") for op in ("unit_plantuml", "defensive_c")
    }


def test_tool_returning_pass_for_other_bytes_fails_runtime_qualification(monkeypatch):
    def stale(*args):
        return {"status": "PASS", "metrics": {"source_sha256": "0" * 64}, "issues": []}

    monkeypatch.setattr(swe3_runtime.tools, "call", stale)
    with pytest.raises(ValueError, match="SWE3_RUNTIME_TOOL:swe3-author:unit_plantuml"):
        swe3_runtime.check_runtime()
