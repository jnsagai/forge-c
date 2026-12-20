# Feature 027 qualification and Goldfish resolution record

## Scope and implementation

This draft implements the first native staged SWE.4 route. The existing SWE.4 route remains available. The branch is isolated from live TIM production. No inference, GPU production change, or production merge is part of the qualification.

| Cell | Unit | Implementation and entry evidence |
| --- | --- | --- |
| Prepare verification | Module | `swe4_order.prepare`, verified full SWE.3 handoff, reopened sealed SWE.1/SWE.2 authority, frozen workspace input inventory |
| Define strategy | Module | `swe4_staged.stage`, stable UT/USPEC/SWU/SWR plan and host verification scope |
| Specify unit tests | UT | `swe4_specification.SPEC_SCHEMA`, `case_spec`, normative oracle and fixture, role packet |
| Inspect specifications | UT | `review`, exact checklist and independent role; scoped correction and immutable attempt history |
| Implement and compile | UT | Deterministic C or GoogleTest renderer, one approved harness, `forge-tests-mcp.compile_unit`, zero executions |
| Inspect implementation | UT | Exact approved spec, generated test, compile receipt and independent model review |
| Execute tests | UT | `implementation_binding`, exact test inventory, input and compiler receipt check before `run_unit` |
| Static verification | Module | Current Cppcheck and Clang analyzer results, raw evidence and journal |
| Coverage closure | Module | Fresh executed-profile inventory, actual LLVM coverage and validated trace; scoped rework for mapped gaps |
| Verify units and module | SWU and module | Independent review, content-addressed receipts, verified final candidate and neutral exports |

## Native entry and dependencies

`python -m forge_factory.workorder --wo ORDER --purpose ASPICE_ONLY --stop-after SWE.4 --profile PROFILE --swe4-from ACCEPTED_SWE3_DETAILED_DESIGN`

Optional `--swe4-previous PREVIOUS_UNIT_VERIFICATION` imports exact unchanged independently approved specifications from a prior order in the same work-order store. It checks the source, specification, oracle, harness, model and policy binding. Compilation, execution, coverage and final verification are fresh. This route uses the existing profile, role-based task admission and MCP tool dispatcher. Do not mix it with `--example`, SWE.3 launch, or the legacy resume route.

Each Fabro node invokes `python -m forge_factory.lrtx.swe4_staged ROOT STAGE`. The stage requires complete prerequisite receipts, holds the existing filesystem lock, emits bounded continuations and routes scoped rework back to specification review. Model-level progress persists through existing structured-task checkpoints. A content or tool failure produces a BLOCKED gap package. The completed package is independently verifiable via `verified_handoff(work_order)`.

## Exact test contract

The Python schema is authoritative for the versioned neutral record. Actions have `op`, `target`, `operands`, and `authority`; assertions cite a verbatim normative oracle. `RESET`, `DECLARE`, `SET`, `CALL`, `ASSERT_EQUAL`, `ASSERT_NOT_EQUAL`, `ASSERT_TRUE`, `ASSERT_FALSE` are supported. Operands are restricted expressions, without arbitrary calls, assignments, directives or statements. The renderer emits test tags and either GoogleTest assertions or a single C `CHECK` aggregating assertions. The approved operation is the only explicit invocation in CALL. `steps` include an action and expected assertions. Each case has an objective, technique rationales, preconditions, postconditions and cleanup. An independent checklist must pass before any implementation is executed. No automatic test edit can bypass reapproval.

The evidence contract is fixed per order. A scope receipt binds exact order, scope, status and immutable evidence bytes. Current pointers are atomically replaced and history retained. An invalidation removes affected current credit before publishing a corrected specification. A changed specification reopens its own approval plus dependent compile, implementation approval, execution, coverage and final acceptance. The first implementation reuses exact approved specs between orders; changing source/policy/model invalidates that eligibility. No cross-order execution or coverage credit is claimed.

## Portable exports

The accepted package emits `unit_test_specifications.json`, `unit_test_specifications.csv`, `unit_test_build_manifest.json`, `unit_verification_report.json` and `unit_verification_report.md` under `workproducts/SWE.4`, plus the exact generated test source and existing unit test plan. Codebeamer import mapping uses External ID = UT, Step ID = UT plus step ordinal, SWU, USPEC and SWR trace fields, Precondition, Action, Expected Result, Postcondition and Cleanup. The JSON is canonical and includes normative citations and technique rationale. The build manifest binds source and harness hashes and the compile result for recreation in Parasoft or Coverity. A production-tool importer and a target qualification campaign remain separate work.

## Independent Goldfish review history

Initial design readiness review returned REVISE. Major findings were missing native route and write boundaries, exact typed schema/review contract, immutable revision and reuse semantics, mandatory gating, upstream correction, portable mapping and concrete fixtures. The reviewed implementation now includes a native staged route, restricted typed renderer, exact sealed receipts and dependency invalidation, compile-only admission, independent review, neutral exports and scoped test correction.

The second independent review returned REVISE for release readiness. Findings included unreviewed extra test executables and old harness contents, missing host input binding, static evidence and review proof validation, missing scope coverage measurements, and TEST attribution requiring an exact normative quote. The branch adds exact test inventory, pristine harness checks, expanded build inputs, verification of raw/journal provenance and review inputs, scoped coverage inventory/counts, and quote validation for both TEST and CODE. Regression verification is recorded separately. These changes have not themselves received a fresh independent final qualification verdict.

## Open qualification and implementation gates

- **Same-order product correction:** the independent inspector can file a CODE defect referencing an unchanged failing test and source requirement. The staged controller holds on that defect. Connecting an independently reviewed corrected SWE.3 revision back into the same active native SWE.4 order, with reviewed scope and retained test expectations, remains open. Do not permit a test agent to patch protected product code.
- **Additional stable closure cases:** mapped coverage gaps currently cause a scoped revision of the affected test specification and rerun through approval. A revision-aware appended-case ledger is still required for new stable UT cases. Unmapped gaps produce BLOCKED.
- **Process threshold and human manual rework:** preserve all established quality and safety gates. The first implementation is strict and does not issue PASS_WITH_OPEN_FINDINGS. Integrate and independently qualify the existing process-acceptance threshold and human-review switch with the new stage evidence, including only permitted non-substantive findings.
- **ASIL B and target execution:** the route is explicitly ASPICE_ONLY, host-only. Safety development and target-specific evidence require the existing applicable safety purpose, tool confidence, supported target adapter, and qualification under the project standards. No Automotive SPICE or ISO 26262 compliance/certification claim.
- **Production tool migration:** neutral records and source/build manifest exist. Validate import against the actual installed Codebeamer, Parasoft and Coverity versions before production use.
- **Live qualification:** use an accepted non-pilot SWE.3 handoff and an independent Ornith/Qwen run in an approved isolated environment. No full completed TIM SWE.3 handoff exists at the time of this draft. Neither the live production GPU nor its service configuration is used for these tests.

The PR must remain draft until the open gates affecting the intended production workflow are implemented and independently qualified.

## Executed qualification on isolated Omniverse2 checkout

2026-12-20 UTC, base `66991dcdab6dddff5e3314cda65e05d1bcf610e2`. Python 3.12 isolated qualification venv, GCC 11.4, Clang 14, pinned GoogleTest 1.11.0 built in a private toolchain. The focused run used `PYTHONPATH=factory/python` and the private GoogleTest root. A Node 12 wrapper enabled the existing V8 syntax flags for the dashboard tests. No production service or model was changed.

- 88 passed, 16 skipped in the staged, compile, USPEC plan, coverage, static routing, test-kind, grouped operation and dashboard focused regression suite. Skips require git-ignored owner datasheet inputs absent in the isolated checkout. The real C and GoogleTest typed-renderer tests compiled, linked and executed host fixtures with coverage disabled; the staged model boundary is represented by explicit test doubles.
- 15 static design tests passed from `python tests/spec/validate_design.py`.
- Native RCC v0.1 demo configured with GCC 11.4 and CTest passed 1/1.
- Ruff and `git diff --check` passed on the new staged code and changed compile backend.
- Earlier broader MCP regression attempt had seven failures involving missing `arm-none-eabi-gcc`, LLVM tools/MC/DC capability and Python `reqif` in the isolated environment. The required complete MCP/target qualification remains unverified. These failures have not been adjudicated as new workflow regressions based on the environment errors alone.

Reproduce the focused Python selection with `python -m pytest -o addopts= -q -ra factory/python/tests/test_swe4_staged.py factory/python/tests/test_swe4_staged_compile.py factory/python/tests/test_swe4_uspec_plan.py factory/python/tests/test_swe4_coverage_gate.py factory/python/tests/test_swe4_coverage_closure.py factory/python/tests/test_swe4_static_routing.py factory/python/tests/test_swe4_kind_applicability.py factory/python/tests/test_swe4_test_kinds.py factory/python/tests/test_swe4_comment_calls.py factory/python/tests/test_swe4_floor.py factory/python/tests/test_swe3_grouped_operations.py factory/python/tests/test_factory_floor.py factory/python/tests/test_floor_hall_progress.py`. Use the repository pin for GoogleTest and the supported LLVM release for coverage-enabled qualification.
