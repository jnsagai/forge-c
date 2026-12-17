"""The SWE.3 author can repair a failed diagram with the approved docs tool."""

import pytest

from forge_factory.common import sha256_file
from forge_factory.inspection import swtrace
from forge_factory.lrtx import swe3, tools, visit
from forge_factory.mcp.sdk import ToolContext, ToolDenied
from forge_factory.mcp.servers.docs import ValidateIn, validate_artifact


def test_swe3_author_can_validate_the_exact_repaired_diagram(tmp_path, monkeypatch):
    rel = f"{swtrace.DESIGN_DIR}/SWU-HAL-01.puml"
    diagram = tmp_path / rel
    diagram.parent.mkdir(parents=True)
    diagram.write_text("@startuml\ninvalid syntax\n@enduml\n")
    ctx = ToolContext("forge-docs-mcp", "validate_artifact", "swe3-author", "SWE.3", tmp_path, "WO-UNIT-RENDER")
    request = ValidateIn(path=rel, check="unit_plantuml")
    monkeypatch.setattr(swtrace, "render_ok", lambda p: (False, "PlantUML syntax error at line 2")
                        if "invalid" in p.read_text() else (True, ""))

    failed = validate_artifact(ctx, request)
    assert failed["status"] == "FAIL" and failed["issues"] == ["PlantUML syntax error at line 2"]
    assert failed["metrics"]["source_sha256"] == sha256_file(diagram)
    diagram.write_text("@startuml\nstate READY\n@enduml\n")
    fixed = validate_artifact(ctx, request)
    assert fixed["status"] == "PASS" and fixed["metrics"]["source_sha256"] == sha256_file(diagram)
    assert failed["metrics"]["source_sha256"] != fixed["metrics"]["source_sha256"]

    stray = tmp_path / "architecture_static.puml"
    stray.write_text(diagram.read_text())
    with pytest.raises(ToolDenied, match="SWE3_UNIT_DIAGRAM_SCOPE"):
        validate_artifact(ctx, ValidateIn(path=stray.name, check="unit_plantuml"))


def test_supplemental_unit_view_must_also_render_before_freeze(tmp_path, monkeypatch):
    root = tmp_path / swtrace.DESIGN_DIR
    root.mkdir(parents=True)
    primary = root / "SWU-HAL-01.puml"
    sequence = root / "base_lifecycle.puml"
    primary.write_text("primary already checked")
    sequence.write_text("invalid sequence")
    seen = []

    def render(path):
        seen.append(path)
        return (False, "syntax: line 7") if path == sequence else (True, "")

    monkeypatch.setattr(swtrace, "render_ok", render)
    assert swtrace.unit_render_findings(tmp_path, checked=[primary]) == [
        f"UNIT:DESIGN_RENDER_FAILED:{swtrace.DESIGN_DIR}/base_lifecycle.puml:syntax: line 7"
    ]
    assert seen == [sequence]


def test_structured_author_repairs_diagram_internally_before_replacing_draft(tmp_path, monkeypatch):
    rel = f"{swtrace.DESIGN_DIR}/SWU-LL-01.puml"
    path = tmp_path / rel
    path.parent.mkdir(parents=True)
    original = "@startuml\ninvalid\n@enduml\n"
    path.write_text(original)
    context = ToolContext("forge-docs-mcp", "validate_artifact", "swe3-author", "SWE.3", tmp_path, "WO-UNIT-RENDER")
    statuses = []

    def render(diagram):
        candidate = diagram.read_text()
        return (True, "") if "state READY" in candidate else (False, "syntax: line 2")

    def call(ws, server, operation, args, role, phase):
        assert path.read_text() == original
        outcome = validate_artifact(context, ValidateIn(**args))
        statuses.append(outcome["status"])
        return outcome

    def run_task(ws, phase, task, build, check, budget):
        assert check({"before": "invalid", "after": "bad attempt"}) == ["syntax: line 2"]
        fixed = {"before": "invalid", "after": "state READY"}
        assert check(fixed) == []
        return {"status": "VALID", "doc": fixed}

    def write(ws, files, node):
        assert node == "swe3_author" and list(files) == [rel]
        path.write_text(files[rel])

    monkeypatch.setattr(swtrace, "render_ok", render)
    monkeypatch.setattr(tools, "call", call)
    monkeypatch.setattr(visit, "run_task", run_task)
    monkeypatch.setattr(visit, "write_scoped", write)
    assert swe3._render_unit_diagrams(tmp_path, "fixture", {}) == []
    assert statuses == ["FAIL", "FAIL", "PASS"]
    assert path.read_text() == original.replace("invalid", "state READY")
