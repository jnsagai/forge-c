"""Check the installed SWE.3 role/tool contract before reserving inference for authoring."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..common import REPO_ROOT, sha256_file
from ..inspection.swtrace import DESIGN_DIR
from . import structured, tools


def check_runtime(diagram=None):
    """Run isolated tool probes. Their outputs are never product work or inspection credit."""
    lock = json.loads((REPO_ROOT / "config/factory/skills.lock.json").read_bytes())["skills"]
    roles = ("swe3-author", "swe3-inspector")
    skills = {}
    for role in roles:
        skill = structured.skill(role)
        if lock[role] != {"path": skill["path"], "sha256": skill["sha256"]}:
            raise ValueError(f"SWE3_RUNTIME_SKILL_LOCK:{role}")
        skills[role] = skill["sha256"]
    with TemporaryDirectory(prefix="forge-swe3-runtime-") as directory:
        probe = Path(directory)
        rel = f"{DESIGN_DIR}/SWU-HAL-01.puml"
        puml = probe / rel
        puml.parent.mkdir(parents=True)
        puml.write_text(diagram or "@startuml\nclass Timer\n@enduml\n")
        src = probe / "software/hal/probe.c"
        src.parent.mkdir(parents=True)
        src.with_suffix(".h").write_text("/** @param[out] result The output. */\nvoid write_value(unsigned *result);\n")
        src.write_text('#include "probe.h"\nvoid write_value(unsigned *result) { *result = 1U; }\n')
        checks = {}
        for role in roles:
            args = {"path": rel, "check": "unit_plantuml"}
            if role == "swe3-author":
                args["candidate"] = puml.read_text()
            validations = [
                (args, puml),
                ({"path": "software/hal/probe.c", "check": "defensive_c"}, src),
            ]
            for arguments, source in validations:
                check = arguments["check"]
                result = tools.call(probe, "forge-docs-mcp", "validate_artifact", arguments, role, "SWE.3", "SWE3-RUNTIME-PROBE")
                metrics = result.get("metrics", {})
                if result["status"] != "PASS" or metrics.get("source_sha256") != sha256_file(source):
                    raise ValueError(f"SWE3_RUNTIME_TOOL:{role}:{check}:{result.get('issues', [])}")
                if check == "defensive_c" and (metrics.get("definitions"), metrics.get("output_parameters")) != (1, 1):
                    raise ValueError(f"SWE3_RUNTIME_DEFENSIVE_C_COVERAGE:{role}")
                checks[f"{role}/{check}"] = metrics["source_sha256"]
        return {"skills": skills, "checks": checks}
