"""Check the installed SWE.3 role/tool contract before reserving inference for authoring."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..common import REPO_ROOT, sha256_bytes, sha256_file
from ..inspection.swtrace import DESIGN_DIR
from . import structured, tools


_ROLES = ("swe3-author", "swe3-inspector")
_DIAGRAM = "@startuml\nclass Timer\n@enduml\n"
_C_HEADER = "/** @param[out] result The output. */\nvoid write_value(unsigned *result);\n"
_C_SOURCE = '#include "probe.h"\nvoid write_value(unsigned *result) { *result = 1U; }\n'


def expected_runtime(diagram=None):
    """Identify the pinned skills and probe inputs without running tools."""
    lock = json.loads((REPO_ROOT / "config/factory/skills.lock.json").read_bytes())["skills"]
    skills = {}
    for role in _ROLES:
        skill = structured.skill(role)
        if lock[role] != {"path": skill["path"], "sha256": skill["sha256"]}:
            raise ValueError(f"SWE3_RUNTIME_SKILL_LOCK:{role}")
        skills[role] = skill["sha256"]
    inputs = {"unit_plantuml": sha256_bytes((diagram or _DIAGRAM).encode("utf-8")),
              "defensive_c": sha256_bytes(_C_SOURCE.encode("utf-8"))}
    return {"skills": skills, "checks": {f"{role}/{check}": sha for role in _ROLES for check, sha in inputs.items()}}


def check_runtime(diagram=None):
    """Run isolated tool probes. Their outputs are never product work or inspection credit."""
    expected = expected_runtime(diagram)
    with TemporaryDirectory(prefix="forge-swe3-runtime-") as directory:
        probe = Path(directory)
        rel = f"{DESIGN_DIR}/SWU-HAL-01.puml"
        puml = probe / rel
        puml.parent.mkdir(parents=True)
        puml.write_text(diagram or _DIAGRAM, encoding="utf-8")
        src = probe / "software/hal/probe.c"
        src.parent.mkdir(parents=True)
        src.with_suffix(".h").write_text(_C_HEADER, encoding="utf-8")
        src.write_text(_C_SOURCE, encoding="utf-8")
        for role in _ROLES:
            args = {"path": rel, "check": "unit_plantuml"}
            if role == "swe3-author":
                args["candidate"] = puml.read_text(encoding="utf-8")
            validations = [
                (args, puml),
                ({"path": "software/hal/probe.c", "check": "defensive_c"}, src),
            ]
            for arguments, source in validations:
                check = arguments["check"]
                result = tools.call(probe, "forge-docs-mcp", "validate_artifact", arguments, role, "SWE.3", "SWE3-RUNTIME-PROBE")
                metrics = result.get("metrics", {})
                expected_sha = expected["checks"][f"{role}/{check}"]
                if result["status"] != "PASS" or metrics.get("source_sha256") != expected_sha or sha256_file(source) != expected_sha:
                    raise ValueError(f"SWE3_RUNTIME_TOOL:{role}:{check}:{result.get('issues', [])}")
                if check == "defensive_c" and (metrics.get("definitions"), metrics.get("output_parameters")) != (1, 1):
                    raise ValueError(f"SWE3_RUNTIME_DEFENSIVE_C_COVERAGE:{role}")
    return expected
