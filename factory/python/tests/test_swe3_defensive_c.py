"""The approved SWE.3 docs tool classifies direct output-pointer accesses."""

import json
import shutil

import pytest
from forge_factory.common import sha256_file
from forge_factory.mcp.sdk import ToolContext, ToolDenied
from forge_factory.mcp.servers.docs import ValidateIn, validate_artifact


@pytest.mark.skipif(not shutil.which("clang"), reason="requires the existing host Clang tool")
def test_defensive_lint_uses_the_header_output_contract(tmp_path):
    code = tmp_path / "software" / "hal"
    code.mkdir(parents=True)
    (code / "driver.h").write_text("""typedef struct { unsigned value; } sample_t;
/** @param[out] result The output.
 * @param[in,out] context The state.
 */
unsigned read_sample(sample_t *result, unsigned *context);
""")
    source = code / "driver.c"
    source.write_text("""#include "driver.h"
unsigned before(unsigned *value) { return (*value)++; }
unsigned read_sample(sample_t *out, unsigned *context)
{
    out->value = *context;
    const unsigned *address = &out->value;
    const unsigned old = out[0].value;
    out->value++;
    out += 1;
    (void) address;
    return old;
}
""")
    ctx = ToolContext("forge-docs-mcp", "validate_artifact", "swe3-author", "SWE.3", tmp_path, "WO-DEFENSIVE-C")
    request = ValidateIn(path="software/hal/driver.c", check="defensive_c")
    observed = validate_artifact(ctx, request)
    assert observed["status"] == "FAIL", observed
    assert observed["metrics"] == {"source_sha256": sha256_file(source), "definitions": 2, "output_parameters": 1}
    [artifact] = observed["artifact_refs"]
    digest = artifact.removeprefix("artifact:sha256:")
    report = json.loads((tmp_path / "evidence" / "raw" / f"{digest}.json").read_bytes())
    assert report["workspace_contract_sha256"]["software/hal/driver.h"] == sha256_file(code / "driver.h")
    assert set(observed["issues"]) == {"SVP-I-OUTPUT_READ:7:read_sample:out", "SVP-I-OUTPUT_READ:8:read_sample:out",
                                       "SVP-I-OUTPUT_POINTER_REBOUND:9:read_sample:out"}

    source.write_text(source.read_text().replace("const unsigned old = out[0].value;", "const unsigned old = *context;")
                      .replace("out->value++;", "out->value = old + 1U;").replace("out += 1;", ""))
    fixed = validate_artifact(ctx, request)
    assert fixed["status"] == "PASS" and fixed["issues"] == []
    assert fixed["metrics"]["source_sha256"] != observed["metrics"]["source_sha256"]


@pytest.mark.skipif(not shutil.which("clang"), reason="requires the existing host Clang tool")
def test_defensive_lint_reports_limits_and_rejects_out_of_scope_sources(tmp_path):
    rel = "software/ll/driver.h"
    source = tmp_path / rel
    source.parent.mkdir(parents=True)
    source.write_text("static inline void increment(unsigned *inout) { (*inout)++; }\n")
    ctx = ToolContext("forge-docs-mcp", "validate_artifact", "swe3-inspector", "SWE.3", tmp_path, "WO-DEFENSIVE-C")
    unsupported = validate_artifact(ctx, ValidateIn(path=rel, check="defensive_c"))
    assert unsupported["status"] == "UNSUPPORTED"
    assert unsupported["issues"] == ["DEFENSIVE_C_NO_EXPLICIT_OUTPUT_CONTRACT"]
    source.write_text("broken C\n")
    blocked = validate_artifact(ctx, ValidateIn(path=rel, check="defensive_c"))
    assert blocked["status"] == "BLOCKED" and blocked["issues"] == ["DEFENSIVE_C_AST_COMPILE_FAILED"]

    stray = tmp_path / "stray.c"
    stray.write_text("int stray;\n")
    with pytest.raises(ToolDenied, match="SWE3_DEFENSIVE_C_SCOPE"):
        validate_artifact(ctx, ValidateIn(path=stray.name, check="defensive_c"))
