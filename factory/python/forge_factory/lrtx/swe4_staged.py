"""Native SWE.4 staged verification. Every executable test depends on independent test review."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

from ..common import REPO_ROOT, canonical_json, sha256_bytes, sha256_file, utc_now
from ..inspection import coverage_gate, swtrace
from ..mcp.servers.tests import unit_compile_inputs
from . import structured as S
from . import swe4
from . import swe4_specification as spec
from . import tools as T
from . import visit as V
from .swe2_acceptance import identity, lock, read, write
from .swe4_floor import STAGES, order_record, scope_receipt, sealed_path

PHASE = "SWE.4"
SPEC_CHECKS = (
    "authority",
    "traceability",
    "preconditions",
    "stimulus",
    "expected_results",
    "postconditions",
    "techniques",
    "isolation",
    "mock_fidelity",
    "safety_methods",
)
CODE_CHECKS = ("specification_equivalence", "assertions", "scope", "harness_isolation", "compilation")
FINAL_CHECKS = ("coverage", "traceability", "static_verification", "test_results", "independence", "limitations")
MAX_REPAIRS = 3


def policy_binding():
    paths = (
        "factory/python/forge_factory/lrtx/swe4_staged.py",
        "factory/python/forge_factory/lrtx/swe4_specification.py",
        "factory/python/forge_factory/lrtx/swe4.py",
        "factory/python/forge_factory/mcp/servers/tests.py",
        "factory/python/forge_factory/inspection/coverage_gate.py",
        "config/factory/agents.yaml",
        "config/factory/mcp-registry.yaml",
        ".fabro/skills/swe4-author/SKILL.md",
        ".fabro/skills/swe4-inspector/SKILL.md",
    )
    return {path: sha256_file(REPO_ROOT / path) for path in paths}


def role_binding(ws, roles):
    return {role: S.packet_identity(ws, model, "swe4-" + role) for role, model in roles.items()}


def reuse_specs(ws, root, order, previous):
    prior = order_record(previous)
    if any(prior.get(key) != order.get(key) for key in ("baseline_files", "roles", "role_identity", "policy")):
        return 0
    old_ws = previous.parent / "workspace"
    if swe4._pristine(ws) != swe4._pristine(old_ws):
        return 0
    prior_cases = {case["ut"]: case for case in current_inventory(old_ws, prior)}
    count = 0
    for case in current_inventory(ws, order):
        uid = case["ut"]
        old = prior_cases.get(uid)
        if old is None or old != case:
            continue
        try:
            authored = evidence(previous, prior, "specification", uid)
            reviewed = evidence(previous, prior, "specification_review", uid)
            oracle = oracle_sources(ws, case)
            if (
                authored["oracle"] != identity(oracle)
                or reviewed["specification"] != identity(authored)
                or reviewed["document"]["verdict"] != "PASS"
                or spec.review_errors(reviewed["document"], SPEC_CHECKS)
                or authored["role"] != order["roles"]["author"]
                or reviewed["role"] != order["roles"]["inspector"]
            ):
                continue
            spec.render(case, authored["document"], "\n".join(a["text"] for a in oracle), gtest=swe4.gtest_mode(ws))
        except (ValueError, KeyError, OSError):
            continue
        receipt(root, order, "specification", uid, "PASS", authored)
        receipt(root, order, "specification_review", uid, "PASS", reviewed)
        save(
            root / "reused" / (uid + ".json"),
            {"source_order": prior["order_sha256"], "specification": identity(authored), "review": identity(reviewed)},
        )
        count += 1
    return count


class Blocked(ValueError):
    pass


class RetrySpecification(Exception):
    pass


def repair_specification(ws, root, order, case, budget, findings):
    uid = case["ut"]
    path = root / "rework" / (uid + ".json")
    history = read(path) if path.is_file() else []
    old = evidence(root, order, "specification", uid)
    if len(history) >= MAX_REPAIRS or any(h["findings"] == findings for h in history):
        raise Blocked("SWE4_REWORK_NO_VERIFIED_PROGRESS:" + uid)
    authored = case_spec(ws, case, order, budget, findings)
    if identity(old["document"]) == identity(authored["document"]):
        raise Blocked("SWE4_SPEC_REWORK_NO_PROGRESS:" + uid)
    save(path, [*history, {"findings": findings, "before": identity(old), "after": identity(authored)}])
    invalidate(root, "specification", {uid})
    receipt(root, order, "specification", uid, "PASS", authored)


def compile_findings(ws, result):
    lines = swe4._harness(ws).read_text().splitlines()
    ids = {}
    current = None
    for number, line in enumerate(lines, 1):
        tag = re.search(r"@test (UT-\d+)", line)
        if tag:
            current = tag[1]
        if current:
            ids[number] = current
    found = {}
    for issue in result.get("issues", []):
        match = re.search(re.escape(swe4._harness(ws).name) + r":(\d+):", issue)
        if match and (uid := ids.get(int(match[1]))):
            found.setdefault(uid, []).append(issue)
    return found


TRIAGE_SCHEMA = spec.obj(
    verdict={"type": "string", "enum": ["TEST", "CODE", "UNRESOLVED"]},
    reason=spec.TEXT,
    requirement_quote={"type": "string"},
)


def triage(ws, root, order, case, run, budget):
    from ..inspection import defects

    uid = case["ut"]
    authored = evidence(root, order, "specification", uid)
    implementation = evidence(root, order, "implementation", uid)

    def build(fi, prior):
        return S.packet(
            phase=PHASE,
            task="staged-failure-triage:" + uid,
            role="swe4-inspector",
            instructions="Classify the failure independently. TEST only if the approved expected behavior "
            "or harness setup is wrong; "
            "CODE only if a verified normative requirement is violated; UNRESOLVED if evidence cannot establish the cause. "
            "For CODE and TEST quote a cited SWE.1 requirement verbatim. Give a concrete correction for TEST.",
            sources=[
                *oracle_sources(ws, case),
                task_source("approved-spec", authored["document"]),
                task_source("compiled-test", implementation["code"]),
                task_source("test-run", run),
            ],
            criteria=["normative oracle", "actual failure", "independent attribution"],
            output_schema=TRIAGE_SCHEMA,
            model=order["roles"]["inspector"],
            findings=fi,
            previous=prior,
            assessment_workspace=ws,
        )

    def check(doc):
        quote = doc["requirement_quote"]
        if doc["verdict"] in ("CODE", "TEST") and (
            len(quote) < 20 or not any(quote in v for v in case.get("statements", {}).values())
        ):
            return ["SWE4_TRIAGE_CODE_AUTHORITY_REQUIRED"]
        return []

    reply = V.run_task(ws, PHASE, "staged-failure-triage:" + uid, build, check, budget, reuse_failed_inspection=False)
    if reply["status"] != "VALID":
        raise Blocked("SWE4_TRIAGE_INVALID:" + uid)
    decision = reply["doc"]
    save(root / "triage" / (uid + ".json"), {"decision": decision, "run": run, "packet": reply["base_hash"]})
    if decision["verdict"] == "UNRESOLVED":
        raise Blocked("SWE4_TRIAGE_UNRESOLVED:" + uid)
    defect = defects.report(
        ws,
        detected_phase=PHASE,
        reported_by="swe4-inspector",
        kind=decision["verdict"],
        summary=(uid + ": " + decision["reason"])[:400],
        requirement_ids=case["swrs"],
        test_files=[str(swe4._harness(ws).relative_to(ws))],
        evidence_refs=run.get("artifact_refs", []),
        requirement_quote=decision["requirement_quote"],
    )
    if decision["verdict"] == "CODE":
        raise Blocked("SWE4_UPSTREAM_CORRECTION_REQUIRED:" + defect["id"])
    repair_specification(ws, root, order, case, budget, [decision["reason"]])
    raise RetrySpecification()


def save(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    write(path, doc)


def status(root, order, stage, state, **extra):
    save(
        root / "status.json",
        {
            "schema": "forge-c/swe4-staged-status/1",
            "work_order": order["work_order"],
            "order": order["order_sha256"],
            "stage": stage,
            "state": state,
            "at": utc_now(),
            **extra,
        },
    )


def receipt(root, order, stage, scope, outcome, document):
    encoded = canonical_json(document)
    evidence = root / "objects" / (sha256_bytes(encoded) + ".json")
    if not evidence.exists():
        save(evidence, document)
    elif read(evidence) != document:
        raise Blocked("SWE4_EVIDENCE_CONFLICT")
    body = {
        "schema": "forge-c/swe4-stage-receipt/1",
        "order": order["order_sha256"],
        "stage": stage,
        "scope": scope,
        "status": outcome,
        "evidence": str(evidence.relative_to(root)),
        "evidence_sha256": sha256_file(evidence),
    }
    row = {**body, "receipt_sha256": identity(body)}
    save(root / "history" / (row["receipt_sha256"] + ".json"), row)
    save(root / "evidence" / stage / (scope + ".json"), row)
    return row


def evidence(root, order, stage, scope):
    verdict, unavailable = scope_receipt(root, order, stage, scope)
    if unavailable or verdict != "PASS":
        raise Blocked(f"SWE4_REQUIRED_RECEIPT:{stage}:{scope}")
    row = read(root / "evidence" / stage / (scope + ".json"))
    return read(sealed_path(root, row["evidence"]))


def complete(root, order, stage):
    scopes = next(s["scope_ids"] for s in order["stages"] if s["id"] == stage)
    return all(scope_receipt(root, order, stage, scope)[0] == "PASS" for scope in scopes)


def scopes(order, stage):
    return next(s["scope_ids"] for s in order["stages"] if s["id"] == stage)


def invalidate(root, stage, selected=None):
    """Keep immutable history while dropping current credit, before changing an input."""
    for name in STAGES[STAGES.index(stage) :]:
        for path in (root / "evidence" / name).glob("*.json"):
            if selected is None or name not in ("specification", "specification_review") or path.stem in selected:
                path.unlink()
    (root / "handoff.json").unlink(missing_ok=True)


def task_source(name, value):
    text = value if isinstance(value, str) else canonical_json(value).decode()
    return {"path": name, "text": text, "sha256": sha256_bytes(text.encode())}


def current_inventory(ws, order, *, check_runtime=True):
    if (
        check_runtime
        and "policy" in order
        and (order["policy"] != policy_binding() or order["role_identity"] != role_binding(ws, order["roles"]))
    ):
        raise Blocked("SWE4_RUNTIME_POLICY_OR_MODEL_CHANGED")
    for path, digest in order["baseline_files"].items():
        actual = ws / path
        if (
            not actual.resolve().is_relative_to(ws.resolve())
            or not actual.is_file()
            or actual.is_symlink()
            or sha256_file(actual) != digest
        ):
            raise Blocked("SWE4_FROZEN_BASELINE_CHANGED:" + path)
    if (
        "pristine_harness_sha256" in order
        and sha256_bytes(swe4._pristine(ws).encode()) != order["pristine_harness_sha256"]
    ):
        raise Blocked("SWE4_PRISTINE_HARNESS_CHANGED")
    cases = swe4.plan_cases(ws, write=False)
    if [c["ut"] for c in cases] != scopes(order, "specification"):
        raise Blocked("SWE4_CASE_INVENTORY_CHANGED")
    return cases


def oracle_sources(ws, case):
    return swe4._oracle_artifacts(ws, case)


def case_spec(ws, case, order, budget, findings=None):
    oracle = oracle_sources(ws, case)
    oracle_text = "\n".join(a["text"] for a in oracle)

    def build(fi, prior):
        return S.packet(
            phase=PHASE,
            task="staged-spec:" + case["ut"],
            role="swe4-author",
            instructions="Author one portable test specification. Each step has one typed action "
            "and one or more measurable expected assertions. "
            "Use RESET first, DECLARE(type, optional initial value), SET, CALL(target is optional captured return value), "
            "ASSERT_EQUAL, ASSERT_NOT_EQUAL, ASSERT_TRUE, ASSERT_FALSE. No arbitrary code or function call in operands. "
            "SET target is an lvalue; CALL invokes only the named operation. Each assertion authority is an exact quotation "
            "from the supplied normative oracle. Include requirements technique. Justify applicable equivalence, boundary, "
            "interface, fault and structural methods; list every technique with APPLIED or NOT_APPLICABLE and rationale. "
            "Specify HOST limitations and verify preservation and error behavior when specified. "
            "Use the supplied harness interface for setup and cleanup. Do not infer the result from implementation.",
            sources=[
                task_source(
                    "case-interface",
                    {"ut": case["ut"], "unit": case["unit"], "uspec": case["uspec"], "swrs": case["swrs"]},
                ),
                task_source("test-fixture", swe4._pristine(ws)),
            ],
            artifacts=oracle,
            criteria=list(SPEC_CHECKS),
            output_schema=spec.SPEC_SCHEMA,
            model=order["roles"]["author"],
            findings=fi,
            previous=prior,
            output_reserve=4096,
            assessment_workspace=ws,
        )

    def check(doc):
        try:
            spec.render(case, doc, oracle_text, gtest=swe4.gtest_mode(ws))
        except ValueError as exc:
            return [str(exc)]
        return []

    record = V.run_task(ws, PHASE, "staged-spec:" + case["ut"], build, check, budget, findings=findings)
    if record["status"] != "VALID":
        raise Blocked("SWE4_TEST_SPEC_INVALID:" + case["ut"] + ":" + str(record.get("errors", [])))
    return {
        "document": record["doc"],
        "packet": record["base_hash"],
        "role": order["roles"]["author"],
        "oracle": identity(oracle),
    }


def review(ws, order, budget, task, checks, documents):
    def build(fi, prior):
        return S.packet(
            phase=PHASE,
            task=task,
            role="swe4-inspector",
            instructions="Independently assess every checklist item against the supplied approved evidence. "
            "Return the exact checklist IDs, PASS or FAIL and a concrete source-grounded reason for each. "
            "A PASS requires every item to pass. Identify what the author must correct for every failed check.",
            sources=documents,
            criteria=list(checks),
            output_schema=spec.REVIEW_SCHEMA,
            model=order["roles"]["inspector"],
            findings=fi,
            previous=prior,
            assessment_workspace=ws,
        )

    record = V.run_task(
        ws, PHASE, task, build, lambda doc: spec.review_errors(doc, checks), budget, reuse_failed_inspection=False
    )
    if record["status"] != "VALID":
        raise Blocked("SWE4_INDEPENDENT_REVIEW_INVALID:" + task)
    return {
        "document": record["doc"],
        "packet": record["base_hash"],
        "role": order["roles"]["inspector"],
        "inputs": identity(documents),
    }


def tool(ws, server, operation, args=None):
    return T.call(ws, server, operation, args or {}, "swe4-author", PHASE)


def tool_evidence(ws, result):
    refs = result.get("artifact_refs", [])
    files = [swtrace._raw(ws, ref) for ref in refs]
    if not files or any(path is None or path.is_symlink() for path in files):
        raise Blocked("SWE4_RAW_TOOL_EVIDENCE_MISSING")
    return files


def coverage_inputs(ws):
    directory = ws / "build/tests-unit"
    if not directory.is_dir():
        return {}
    return {
        str(p.relative_to(ws)): sha256_file(p)
        for p in directory.iterdir()
        if p.is_file() and (p.suffix == ".profraw" or (p.name.startswith("test_") and p.suffix in ("", ".gtest")))
    }


def checked_coverage(ws, cov):
    tool_evidence(ws, cov)
    gate = coverage_gate.evaluate(ws, cov)
    metrics = cov.get("metrics", {})
    from ..brownfield import DELIVERY_DIR

    scope_path = ws / DELIVERY_DIR / "scope.json"
    if scope_path.is_file():
        names = sorted({row["name"] for row in read(scope_path)["functions"]})
        if (
            not names
            or metrics.get("scope_functions") != len(names)
            or metrics.get("scope_inventory_sha256") != identity(names)
            or metrics.get("scope_missing_count") != 0
            or metrics.get("scope_unexecuted_count") != 0
        ):
            gate["status"] = "FAIL"
            gate["target_met"] = False
            gate.setdefault("findings", []).append("SWE4_SCOPE_COVERAGE_INCOMPLETE")
    for row in gate.get("rows", []):
        if row.get("minimum") is None:
            continue
        key = row["key"]
        count_key = (
            {"line": "scope_region_count", "branch": "scope_branch_count"}.get(key, key + "_count")
            if "scope_functions" in metrics
            else key + "_count"
        )
        count = metrics.get(count_key)
        if type(count) is not int or count < 0 or (row["value"] is None and (count != 0 or key == "line")):
            gate["status"] = "FAIL"
            gate["target_met"] = False
            gate.setdefault("findings", []).append("SWE4_COVERAGE_MEASUREMENT_UNAVAILABLE:" + key)
    if cov.get("provenance", {}).get("exit_code", 0) != 0:
        gate["status"] = "FAIL"
    return gate


def checked_compile(ws, result, digest, *, check_runtime=True):
    from ..mcp.sdk import tool_version

    records = [read(path) for path in tool_evidence(ws, result) if path.suffix == ".json"]
    if len(records) != 1:
        raise Blocked("SWE4_COMPILE_BINDING_MISSING")
    doc = records[0]
    if (
        doc["schema"] != "forge-c/unit-compile/1"
        or doc["status"] != "PASS"
        or doc["executed_tests"] != 0
        or doc["inputs"] != unit_compile_inputs(ws)
        or doc["input_sha256"] != digest
        or not doc["coverage"]
        or (check_runtime and doc["toolchain"]["clang"] != tool_version("clang"))
    ):
        raise Blocked("SWE4_COMPILE_BINDING_CHANGED")
    if check_runtime and "gtest" in doc["toolchain"]:
        from ..gtest_toolchain import load

        gt = load()
        if (
            doc["toolchain"]["clangxx"] != tool_version("clang++")
            or doc["toolchain"]["gtest"] != gt["record_sha256"]
            or doc["toolchain"]["gtest_main"] != sha256_file(Path(gt["gtest"]).with_name("libgtest_main.a"))
        ):
            raise Blocked("SWE4_COMPILE_TOOLCHAIN_CHANGED")
    return doc


def compile_digest(ws):
    return sha256_bytes(canonical_json(unit_compile_inputs(ws)))


def approved_harness(ws):
    harness = swe4._harness(ws)
    tests = set(harness.parent.glob("test_*.c")) | set(harness.parent.glob("test_*.cpp"))
    if tests != {harness} or harness.is_symlink():
        raise Blocked("SWE4_UNREVIEWED_TEST_EXECUTABLE")
    return harness


def checked_review(order, reviewed, checks, documents):
    if (
        reviewed["role"] != order["roles"]["inspector"]
        or not reviewed["packet"]
        or reviewed["inputs"] != identity(documents)
        or reviewed["document"]["verdict"] != "PASS"
        or spec.review_errors(reviewed["document"], checks)
    ):
        raise Blocked("SWE4_REVIEW_EVIDENCE_CHANGED")


def journal_evidence(ws, order, operation, result):
    journal = ws / "evidence/tool-results.jsonl"
    if not any(
        row.get("op") == operation
        and row.get("phase") == PHASE
        and row.get("role") == "swe4-author"
        and row.get("run_id") == order["work_order"]
        and row.get("caller") == "lrtx-structured-runner"
        and row.get("result") == result
        for row in (json.loads(line) for line in journal.read_text().splitlines())
    ):
        raise Blocked("SWE4_TOOL_JOURNAL_BINDING_MISSING:" + operation)


def assembled(ws, root, order, cases):
    approved_harness(ws)
    rendered = []
    for c in cases:
        authored = evidence(root, order, "specification", c["ut"])
        reviewed = evidence(root, order, "specification_review", c["ut"])
        if reviewed["specification"] != identity(authored) or reviewed["document"]["verdict"] != "PASS":
            raise Blocked("SWE4_SPEC_NOT_INDEPENDENTLY_APPROVED:" + c["ut"])
        oracle = oracle_sources(ws, c)
        checked_review(order, reviewed, SPEC_CHECKS, [*oracle, task_source("test-specification", authored["document"])])
        if (
            authored["role"] != order["roles"]["author"]
            or not authored["packet"]
            or authored["oracle"] != identity(oracle)
        ):
            raise Blocked("SWE4_ORACLE_CHANGED:" + c["ut"])
        code = spec.render(c, authored["document"], "\n".join(a["text"] for a in oracle), gtest=swe4.gtest_mode(ws))
        rendered.append((c["ut"], code))
    return rendered, swe4._with_tests(ws, [(spec.c_name(uid), code) for uid, code in rendered])


def implementation_binding(ws, root, order, cases, *, check_runtime=True):
    rendered, combined = assembled(ws, root, order, cases)
    if swe4._harness(ws).read_text() != combined:
        raise Blocked("SWE4_APPROVED_TEST_SOURCE_CHANGED")
    digest = compile_digest(ws)
    checked = set()
    for case, code in rendered:
        impl = evidence(root, order, "implementation", case)
        inspected = evidence(root, order, "implementation_review", case)
        key = identity(impl["compile"])
        if key not in checked:
            journal_evidence(ws, order, "compile_unit", impl["compile"])
            checked_compile(ws, impl["compile"], digest, check_runtime=check_runtime)
            checked.add(key)
        authored = evidence(root, order, "specification", case)
        checked_review(
            order,
            inspected,
            CODE_CHECKS,
            [
                task_source("approved-specification", authored["document"]),
                task_source("compiled-code", impl["code"]),
                task_source("compile-result", impl["compile"]),
            ],
        )
        if (
            impl["code"] != code
            or impl["compile"]["status"] != "PASS"
            or impl["compile"]["metrics"].get("executed_tests") != 0
            or impl["compile"]["metrics"].get("compile_input_sha256") != digest
            or inspected["implementation"] != identity(impl)
            or inspected["document"]["verdict"] != "PASS"
        ):
            raise Blocked("SWE4_TEST_IMPLEMENTATION_NOT_APPROVED:" + case)
    return digest


def package_inventory(root, order):
    return {
        f"{name}/{scope}": read(root / "evidence" / name / (scope + ".json"))["receipt_sha256"]
        for name in STAGES
        for scope in scopes(order, name)
    }


def verified_handoff(work_order):
    """Read-only verification, used by the dashboard and the next phase."""
    root = Path(work_order) / "unit-verification"
    ws = Path(work_order) / "workspace"
    try:
        order = order_record(root)
        package = read(root / "handoff.json")
        if (
            package["schema"] != "forge-c/swe4-staged-handoff/1"
            or package["order"] != order["order_sha256"]
            or package["package_sha256"] != identity({k: v for k, v in package.items() if k != "package_sha256"})
            or package["status"] != "PASS"
            or not all(complete(root, order, s) for s in STAGES)
            or package["receipts"] != package_inventory(root, order)
        ):
            return None
        cases = current_inventory(ws, order, check_runtime=False)
        digest = implementation_binding(ws, root, order, cases, check_runtime=False)
        run_results = {}
        for c in cases:
            d = evidence(root, order, "execution", c["ut"])
            run_id = identity(d["run"])
            if run_id not in run_results:
                journal_evidence(ws, order, "run_unit", d["run"])
                run_results[run_id] = swtrace.check_results(tool_evidence(ws, d["run"]))
            if (
                d["compile_input"] != digest
                or d["result"] != "PASS"
                or d["run"]["status"] != "PASS"
                or run_results[run_id].get(c["ut"]) != "PASS"
            ):
                return None
        static = evidence(root, order, "static_verification", "module")
        for op in ("cppcheck", "clang_analyze"):
            if static[op]["status"] != "PASS" or static[op].get("issues"):
                return None
            journal_evidence(ws, order, op, static[op])
            tool_evidence(ws, static[op])
        closure = evidence(root, order, "coverage_closure", "module")
        journal_evidence(ws, order, "llvm_coverage", closure["coverage"])
        journal_evidence(ws, order, "validate_trace", closure["trace"])
        if checked_coverage(ws, closure["coverage"]) != closure["gate"]:
            return None
        if closure["gate"]["status"] != "PASS" or closure["trace"]["status"] != "PASS":
            return None
        for scope in scopes(order, "final_verification"):
            final = evidence(root, order, "final_verification", scope)
            checked_review(order, final, FINAL_CHECKS, final_documents(root, order, cases, scope))
        for relative, digest in package["files"].items():
            artifact = ws / relative
            if (
                not artifact.resolve().is_relative_to(ws.resolve())
                or artifact.is_symlink()
                or sha256_file(artifact) != digest
            ):
                return None
        return package
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def stage(root, name, budget):
    order = order_record(root)
    ws = root.parent / "workspace"
    status(root, order, name, "RUNNING")
    for prior in STAGES[: STAGES.index(name)]:
        if not complete(root, order, prior):
            raise Blocked("SWE4_STAGE_PREREQUISITE:" + prior)
    cases = current_inventory(ws, order)
    if complete(root, order, name):
        if name == STAGES[-1]:
            if verified_handoff(root.parent) is None:
                publish(ws, root, order, cases)
            else:
                status(root, order, name, "PASS")
        return True
    if name == "prepare":
        receipt(
            root,
            order,
            name,
            "module",
            "PASS",
            {"upstream_receipt": order["upstream_receipt"], "files": order["baseline_files"]},
        )
    elif name == "strategy":
        receipt(
            root,
            order,
            name,
            "module",
            "PASS",
            {
                "cases": [
                    {"ut": c["ut"], "uspec": c["uspec"], "unit": c["unit"]["id"], "swrs": c["swrs"]} for c in cases
                ],
                "strategy": (
                    "Requirements-derived host verification; equivalence, boundary, interface "
                    "and fault methods as applicable; "
                    "independent review; target limitations recorded"
                ),
            },
        )
    elif name == "specification":
        for c in cases:
            if scope_receipt(root, order, name, c["ut"])[0] != "PASS":
                authored = case_spec(ws, c, order, budget)
                receipt(root, order, name, c["ut"], "PASS", authored)
    elif name == "specification_review":
        for c in cases:
            uid = c["ut"]
            if scope_receipt(root, order, name, uid)[0] == "PASS":
                continue
            for attempt in range(MAX_REPAIRS + 1):
                authored = evidence(root, order, "specification", uid)
                inspected = review(
                    ws,
                    order,
                    budget,
                    "staged-spec-review:" + uid,
                    SPEC_CHECKS,
                    [*oracle_sources(ws, c), task_source("test-specification", authored["document"])],
                )
                inspected["specification"] = identity(authored)
                result = inspected["document"]["verdict"]
                receipt(root, order, name, uid, result, inspected)
                if result == "PASS":
                    break
                if attempt == MAX_REPAIRS:
                    raise Blocked("SWE4_SPEC_REVIEW_NO_APPROVAL:" + uid)
                findings = [
                    f"{x['id']}: {x['reason']}" for x in inspected["document"]["checks"] if x["verdict"] == "FAIL"
                ]
                repair_specification(ws, root, order, c, budget, findings)
    elif name == "implementation":
        rendered, combined = assembled(ws, root, order, cases)
        rel = str(swe4._harness(ws).relative_to(ws))
        V.write_scoped(ws, {rel: combined}, "implementation")
        compile_result = tool(ws, "forge-tests-mcp", "compile_unit")
        passed = (
            compile_result["status"] == "PASS"
            and compile_result["metrics"].get("executed_tests") == 0
            and compile_result["metrics"].get("compile_input_sha256") == compile_digest(ws)
        )
        for uid, code in rendered:
            receipt(root, order, name, uid, "PASS" if passed else "BLOCKED", {"code": code, "compile": compile_result})
        if not passed:
            findings = compile_findings(ws, compile_result)
            for case in cases:
                if case["ut"] in findings:
                    repair_specification(ws, root, order, case, budget, findings[case["ut"]])
                    raise RetrySpecification()
            raise Blocked("SWE4_TEST_COMPILE_UNVERIFIED")
    elif name == "implementation_review":
        for c in cases:
            uid = c["ut"]
            if scope_receipt(root, order, name, uid)[0] == "PASS":
                continue
            authored = evidence(root, order, "specification", uid)
            impl = evidence(root, order, "implementation", uid)
            checked = review(
                ws,
                order,
                budget,
                "staged-code-review:" + uid,
                CODE_CHECKS,
                [
                    task_source("approved-specification", authored["document"]),
                    task_source("compiled-code", impl["code"]),
                    task_source("compile-result", impl["compile"]),
                ],
            )
            checked["implementation"] = identity(impl)
            result = checked["document"]["verdict"]
            receipt(root, order, name, uid, result, checked)
            if result != "PASS":
                findings = [
                    x["id"] + ": " + x["reason"] for x in checked["document"]["checks"] if x["verdict"] == "FAIL"
                ]
                repair_specification(ws, root, order, c, budget, findings)
                raise RetrySpecification()
    elif name == "execution":
        digest = implementation_binding(ws, root, order, cases)
        # Use only artifacts generated by this exact approved execution.
        build = ws / "build/tests-unit"
        if build.exists():
            shutil.rmtree(build)
        run = tool(ws, "forge-tests-mcp", "run_unit")
        if digest != compile_digest(ws):
            raise Blocked("SWE4_EXECUTION_INPUT_CHANGED")
        results = swtrace.check_results(tool_evidence(ws, run))
        profiles = coverage_inputs(ws)
        for c in cases:
            uid = c["ut"]
            passed = results.get(uid) == "PASS"
            receipt(
                root,
                order,
                name,
                uid,
                "PASS" if passed else "FAIL",
                {"result": results.get(uid, "NOT_RUN"), "compile_input": digest, "run": run, "profiles": profiles},
            )
        if run["status"] != "PASS" or not complete(root, order, name):
            for case in cases:
                if results.get(case["ut"]) == "FAIL":
                    triage(ws, root, order, case, run, budget)
            raise Blocked("SWE4_TEST_EXECUTION_INCOMPLETE")
    elif name == "static_verification":
        checked = {op: tool(ws, "forge-analysis-mcp", op) for op in ("cppcheck", "clang_analyze")}
        passed = all(d["status"] == "PASS" and not d.get("issues") for d in checked.values())
        receipt(root, order, name, "module", "PASS" if passed else "BLOCKED", checked)
        if not passed:
            raise Blocked("SWE4_STATIC_VERIFICATION_OPEN")
    elif name == "coverage_closure":
        profiles = coverage_inputs(ws)
        execution = evidence(root, order, "execution", cases[0]["ut"])
        if profiles != execution["profiles"] or not any(p.endswith(".profraw") for p in profiles):
            raise Blocked("SWE4_COVERAGE_INPUT_NOT_FROM_APPROVED_EXECUTION")
        cov = tool(ws, "forge-tests-mcp", "llvm_coverage")
        if profiles != coverage_inputs(ws):
            raise Blocked("SWE4_COVERAGE_INPUT_CHANGED")
        tool_evidence(ws, cov)
        gate = checked_coverage(ws, cov)
        trace = tool(ws, "forge-evidence-mcp", "validate_trace")
        passed = gate["status"] == "PASS" and trace["status"] == "PASS"
        receipt(
            root,
            order,
            name,
            "module",
            "PASS" if passed else "BLOCKED",
            {"coverage": cov, "gate": gate, "trace": trace},
        )
        if not passed:
            if trace["status"] == "PASS":
                gaps = swe4._blocking_gaps(ws, cov)
                for case in cases:
                    mapped = [g for g in gaps if g.get("function") == case["unit"]["function"]["name"]]
                    if mapped:
                        repair_specification(
                            ws,
                            root,
                            order,
                            case,
                            budget,
                            [
                                "Cover this measured structural gap using the unchanged normative oracle: "
                                + json.dumps(g, sort_keys=True)
                                for g in mapped[:8]
                            ],
                        )
                        raise RetrySpecification()
            raise Blocked("SWE4_COVERAGE_OR_TRACE_GAP")
    elif name == "final_verification":
        for scope in scopes(order, name):
            if scope_receipt(root, order, name, scope)[0] == "PASS":
                continue
            checked = review(
                ws, order, budget, "staged-final:" + scope, FINAL_CHECKS, final_documents(root, order, cases, scope)
            )
            verdict = checked["document"]["verdict"]
            receipt(root, order, name, scope, verdict, checked)
            if verdict != "PASS":
                raise Blocked("SWE4_FINAL_REVIEW_FINDINGS:" + scope)
        publish(ws, root, order, cases)
    return complete(root, order, name)


def final_documents(root, order, cases, scope):
    if scope == "module":
        results = [
            {
                "scope": unit,
                "approved": evidence(root, order, "final_verification", unit)["document"]["verdict"],
                "receipt": read(root / "evidence/final_verification" / (unit + ".json"))["receipt_sha256"],
            }
            for unit in scopes(order, "final_verification")
            if unit != "module"
        ]
    else:
        results = [
            {
                "ut": c["ut"],
                "uspec": c["uspec"],
                "swrs": c["swrs"],
                "result": evidence(root, order, "execution", c["ut"])["result"],
                "spec_review": evidence(root, order, "specification_review", c["ut"])["document"]["verdict"],
                "implementation_review": evidence(root, order, "implementation_review", c["ut"])["document"]["verdict"],
            }
            for c in cases
            if c["unit"]["id"] == scope
        ]
    return [
        task_source("scope-results", results),
        task_source("structural-and-trace", evidence(root, order, "coverage_closure", "module")),
        task_source("static-analysis", evidence(root, order, "static_verification", "module")),
        task_source(
            "limitations",
            "Host harness results only; target behavior and production-tool qualification remain separate.",
        ),
    ]


def publish(ws, root, order, cases):
    out = ws / "workproducts/SWE.4"
    docs = [(c, evidence(root, order, "specification", c["ut"])["document"]) for c in cases]
    catalog = {
        "schema": "forge-c/unit-test-specifications/1",
        "cases": [
            {"ut": c["ut"], "uspec": c["uspec"], "swrs": c["swrs"], "unit": c["unit"]["id"], "specification": d}
            for c, d in docs
        ],
    }
    save(out / "unit_test_specifications.json", catalog)
    (out / "unit_test_specifications.csv").write_text(spec.export(docs))
    report = {
        "schema": "forge-c/swe4-verification-report/1",
        "environment": "host",
        "target_evidence": False,
        "cases": len(cases),
        "coverage": evidence(root, order, "coverage_closure", "module"),
        "static": evidence(root, order, "static_verification", "module"),
        "receipts": package_inventory(root, order),
    }
    save(out / "unit_verification_report.json", report)
    compiled = evidence(root, order, "implementation", cases[0]["ut"])["compile"]
    build_manifest = {
        "schema": "forge-c/unit-test-build-manifest/1",
        "environment": "host",
        "inputs": unit_compile_inputs(ws),
        "compile": compiled,
        "notes": "Portable source and harness inventory; production Parasoft/Coverity mappings require separate qualification.",
    }
    save(out / "unit_test_build_manifest.json", build_manifest)
    lines = [
        "# Unit verification report",
        "",
        "Host verification against the accepted SWE.3 baseline.",
        "",
        "## Test measures and scope",
        "",
        "Requirement-based test steps, independent specification and implementation review, "
        "compile-only build, approved execution, static analysis, coverage and trace gates.",
        "",
        "Host mocks cannot establish target timing, hardware side effects or target execution.",
        "",
        "## Results",
        "",
        "| Test | Unit | USPEC | Result |",
        "| --- | --- | --- | --- |",
    ]
    for c in cases:
        lines.append("| " + " | ".join((c["ut"], c["unit"]["id"], c["uspec"], "PASS")) + " |")
    lines.extend(["", "## Coverage", "", *coverage_gate.report_lines(report["coverage"]["gate"])])
    lines.extend(
        [
            "",
            "## Static analysis and trace",
            "",
            "See the content-addressed tool records in unit_verification_report.json.",
            "",
        ]
    )
    (out / "unit_verification_report.md").write_text("\n".join(lines))

    files = {
        str(p.relative_to(ws)): sha256_file(p)
        for p in (
            out / "unit_test_specifications.json",
            out / "unit_test_specifications.csv",
            out / "unit_verification_report.json",
            out / "unit_verification_report.md",
            out / "unit_test_build_manifest.json",
            swe4._harness(ws),
        )
    }
    body = {
        "schema": "forge-c/swe4-staged-handoff/1",
        "order": order["order_sha256"],
        "status": "PASS",
        "package_status": "REVIEW_CANDIDATE",
        "receipts": package_inventory(root, order),
        "files": files,
        "at": utc_now(),
    }
    save(root / "handoff.json", {**body, "package_sha256": identity(body)})
    if verified_handoff(root.parent) is None:
        raise Blocked("SWE4_HANDOFF_VERIFICATION_FAILED")
    status(root, order, STAGES[-1], "PASS")


def blocked(root, order, name, reason):
    status(root, order, name, "BLOCKED", reason=reason[:500])
    rows = {
        stage: {scope: scope_receipt(root, order, stage, scope)[0] or "NOT_RUN" for scope in scopes(order, stage)}
        for stage in STAGES
    }
    body = {
        "schema": "forge-c/swe4-gap-package/1",
        "order": order["order_sha256"],
        "stage": name,
        "package_status": "BLOCKED",
        "reason": reason[:500],
        "scope_status": rows,
        "at": utc_now(),
    }
    save(root / "blocked.json", {**body, "sha256": identity(body)})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("stage", choices=STAGES)
    args = ap.parse_args(argv)
    root = args.root.resolve()
    ws = root.parent / "workspace"
    with lock(root):
        order = order_record(root)
        budget, _ = V.open_visit(ws, PHASE, True, lambda: [], V.MAX_VISIT_CALLS, 480)
        token = S.RECOVERY_WORKSPACE.set(ws)
        try:
            done = stage(root, args.stage, budget)
        except V.Continue:
            done = False
        except RetrySpecification:
            V.close_visit(budget)
            status(root, order, "specification_review", "RUNNING")
            print(json.dumps({"context_updates": {"swe4_pending": False, "swe4_retry": True}}), flush=True)
            return 0
        except (ValueError, OSError, PermissionError, KeyError) as exc:
            blocked(root, order, args.stage, str(exc))
            print(json.dumps({"state": "BLOCKED", "reason": str(exc)[:500]}), flush=True)
            V.close_visit(budget)
            return 2
        finally:
            S.RECOVERY_WORKSPACE.reset(token)
        if done:
            V.close_visit(budget)
        print(json.dumps({"context_updates": {"swe4_pending": not done, "swe4_retry": False}}), flush=True)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
