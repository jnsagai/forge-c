"""Explicit, deterministic node procedures for small local models (qwen3:8b).

Observed (ADR-0005): "follow the skill" is insufficient for an 8B model; it froze baselines before writing
any workproduct. Node prompts therefore spell out read -> write -> validate -> freeze -> reply, with the
exact file formats the deterministic gates check. The SKILL remains the role contract (loaded first).
"""
from __future__ import annotations

from pathlib import Path

from ..inspection.engine import load_checklist

READ = ("When you write_file, put real line breaks in the content (one C statement per line); never write \\n escape "
        "sequences as text. Work step by step. After every tool result, immediately continue with the next numbered step; never summarize or "
        "explain tool output. Never read inputs/index.md or the large inputs/*.md documents; read only the section files "
        "named in these steps, each at most once. For existing artifacts, use edit_file or apply_patch directly on "
        "the affected output files and retain the other content. These file tools write or patch text; they do not "
        "execute Python helpers. Use the tools actually exposed to your role for the complete transformation.")
SECTIONS: dict[str, str] = {}  # section number -> section file path, set by the workflow builder per work order


def sec(*nums: str) -> str:
    return ", ".join(SECTIONS.get(n, f"(section {n} unavailable)") for n in nums)
REPLY = ('Finish with ONLY this JSON (no other text): {"status":"PASS","artifacts":["<paths you wrote>"],'
         '"issues":[],"next_action":"next"}. next_action is one literal enum value: next, rework, halt, package, '
         'escalate, none or retry; put any explanation in issues.')
# Prospective planning clarification after CRC SWE.6 L34D: the test author repaired 14 -> 22/24 cases, but
# the report author spent its bounded visits on discovery before it could edit the remaining scenarios.
# This is not a larger tool budget or evidence of improved model performance; the live escalation is retained.
PROVIDED_HAL_SWE6_PLAN = (
    "SWE.6 DELIVERABLE PLAN: the previous test-author step already supplied the Robot suite and C scenarios. "
    "Use the first run_robot result to choose the next action, before discovery. Read the cited SWE.1 requirement "
    "once and read each implicated scenario at most once; use the exact paths and check IDs in the result and "
    "the existing Robot suite. Do not repeatedly glob the workspace or search its parents, the factory, model "
    "configuration, other skills or tool implementations. Reserve remaining tool calls for the actual edits, "
    "their TEST declaration when required, a fresh run_robot, validate_trace and the required report. "
    "Do not create C/Python verification helpers: file tools do not execute them. Edit the actual scn_*.c and "
    "test_rcc_requirements.robot files directly through your approved file tools. Undefined TCHECK IDs, "
    "NOT IMPLEMENTED placeholders and missing access-log/phase evidence are test-evidence gaps to diagnose "
    "against the requirement, not proof of a driver defect. Preserve every required test, tag and functional "
    "predicate; never turn absent observations into PASS. Use the defect rule for a genuine driver or API "
    "violation, with requirement_ids, requirement_quote and test_files. When run_robot PASSes, complete "
    "validate_trace and write workproducts/SWE.6/software_verification_report.md from the real results before "
    "replying PASS. If the tool budget is exhausted, stop and reply status BLOCKED with the remaining gaps; "
    "do not change skill, policy, budget, prior baselines or gate records.")


def _rework_steps(phase: str, steps: list[str]) -> list[str]:
    from ..attempt_carry import prompt_note as carry_note
    from ..rework_context import prompt_note

    note = prompt_note(ASSESSMENT["manifest"], phase) + carry_note(ASSESSMENT["manifest"], phase)
    if not note:
        return steps
    # Retain SWE.6 evidence-first ordering while loading the data before author edits.
    index = 3 if len(steps) > 2 and steps[2].startswith("Call mcp__forge_tests_mcp__run_robot FIRST") else 2
    return steps[:index] + note + steps[index:]


FIX = "If inspection/{p}/ has INS-*.json files or .forge-run/gates/gate-log.jsonl has {p} entries, read the newest and fix every listed finding first."
# ADR-0008 loopbacks. Upstream owners (SWE.1-3) fix defects routed to them; downstream roles report instead of bending.
FIX_DEFECTS = ("glob .forge-run/defects/DEF-*.json and read every defect with target_phase {p} and status IN_FIX: "
               "fix it in your phase's work products FIRST (its requirement_ids, summary and cited test files are the "
               "evidence; never edit the cited tests). First compare the defect with the cited requirement text in "
               "workproducts/SWE.1/software_requirements.md: a requirement as written always wins. If the defect asks "
               "for behaviour the requirement does not demand or contradicts, or is not in your phase, call "
               "mcp__forge_evidence_mcp__reject_defect with defect_id and a reason instead of changing anything.")
DEFECT_RULE = ("When a test fails, decide where the fault is. If the test matches the SWE.1 requirement and the driver "
               "code or the API/architecture is wrong, do NOT change the test: call "
               "mcp__forge_evidence_mcp__report_defect with kind CODE (the code violates the requirement AS WRITTEN; "
               "requirement_quote = the violated clause copied verbatim) or ARCHITECTURE (the API cannot express the "
               "clause copied verbatim into requirement_quote; first check that the requirement really demands the "
               "missing function - a test that calls a function the header does not declare is usually a TEST "
               "error), requirement_ids, test_files (the failing test files) and a summary, then finish with "
               "status REWORK. If you believe the requirement itself is wrong (e.g. real hardware behaves "
               "differently), report kind REQUIREMENT - never ask for code that contradicts a requirement. If the test "
               "itself is wrong, correct it and declare that with report_defect kind TEST (requirement_ids, "
               "test_files, requirement_quote = the clause the corrected test checks, why it was wrong). A defect you "
               "reported that is REJECTED in .forge-run/defects carries the owner's reason: correct your test (declare "
               "it as TEST) or, if the requirement itself is wrong, report kind REQUIREMENT - never re-report it. If a "
               "defect you reported turns out to be your own test error, correct the test and declare kind TEST on "
               "the same test file: that withdraws your defect. An expected value comes from the requirement, never from what the "
               "code produced: do not tune it until it matches (r76 tried +0, +1, +2, 12345 for a read count); if the "
               "requirement states a bound ('at most N'), check the bound (<=), not an exact count.")
INSPECT_DEFECT = ("If a finding is caused upstream (driver code, architecture or requirement - not in this phase's "
                  "work products), also record it with mcp__forge_evidence_mcp__report_defect (kind CODE, "
                  "ARCHITECTURE or REQUIREMENT, requirement_ids, summary; for CODE and ARCHITECTURE requirement_quote "
                  "= the clause copied verbatim) before check_inspection.")

# r77: the manifest's target.hsi_contract / target.safety_allocation record the owner's scope decision while
# upstream.status reports the unfilled approval template as NOT_PROVIDED; inspectors judged SWE1-01 both ways
# CAPA-007 (r80): SWE5-03 failed for "no interrupt interaction tested" although the work order excludes interrupts
WORK_ORDER_SCOPE_NOTE = ("Read .forge-run/manifest.json 'scope' once. A checklist item about behaviour that the scope "
                         "lists as 'Out of scope' (e.g. interrupts, PLL, low-power modes) is not applicable: judge it "
                         "PASS with 'N/A by work-order scope' when the report states the exclusion (FAIL only if the "
                         "report omits it or claims such behaviour was tested); never fail an item for not testing "
                         "excluded behaviour.")
# CAPA-046 (r103 SWE3-02, r159 SWE3-01): the SWE.3 inspector failed the mandated register access ("no RCC base
# 0x56028000 in the code"); the author then added an integer-to-pointer address unit and the phase ran out of budget
REGISTER_BLOCK_NOTE = ("Register access is fixed by the SWE.2 architecture (ADR-0009): the driver uses only the extern "
                       "volatile uint32_t ll_rcc_regs array, which the linker places at the RCC base on target and the "
                       "test harness defines on host. No base address, no defining unit and no integer-to-pointer "
                       "cast in the driver code is the required design, not a finding: never ask for them.")
# CAPA-111 (run WO-F014-CMP-SWE2-OBL-20261102-06): in instance mode the note above told the SWE.2 inspector that the
# extern register-block array is mandatory, so every correct caller-instance architecture failed SWE2-02/04/06 three
# times. A work order that declares a caller-supplied instance gets this note instead.
INSTANCE_REGISTER_NOTE = ("Register access is fixed by the work order's caller-supplied instance (operation_scope."
                          "instance): every LL function takes the {type_name} *{parameter} parameter and reaches the "
                          "registers only through its members, declared by the pinned device header {device_header}; "
                          "the caller passes the instance macro {macro} (the peripheral base on target, a RAM object in "
                          "host tests). No register-block array, no extern register symbol, no base address and no "
                          "integer-to-pointer cast in the driver code is the required design, not a finding: never ask "
                          "for them.")


def register_note(ws=None) -> str:
    """The register-access note of the SWE.2/SWE.3 inspectors: the declared caller instance (instance mode), else the
    ADR-0009 register-block array."""
    if ws is not None:
        from ..layer import ll_instance

        try:
            inst = ll_instance(ws)
        except ValueError:
            inst = None
        if inst:
            return INSTANCE_REGISTER_NOTE.format(**{k: inst[k] for k in ("type_name", "parameter", "device_header",
                                                                         "macro")})
    return REGISTER_BLOCK_NOTE


OWNER_SCOPE_NOTE = ("SWE1-01: if .forge-run/manifest.json target.hsi_contract / target.safety_allocation record an owner "
                    "decision (e.g. HSI = RM0486 chapter, safety allocation OUT_OF_SCOPE or PENDING owner allocation review), "
                    "judge SWE1-01 against that "
                    "scope; upstream.status NOT_PROVIDED placeholders of the optional approval template are gaps to be "
                    "recorded in traceability/upstream_gaps.md, not a failure of SWE1-01.")

OUT_OF_CONTEXT_NOTE = ("SWE1-01/SWE1-05: .forge-run/manifest.json upstream.status OUT_OF_CONTEXT records the owner "
                       "decision that this driver is developed out of context: no upstream system requirement and no "
                       "allocated software safety requirement exist. The upstream baseline is the reference manual "
                       "(its register and functional sections are the HSI) plus the work-order scope and budgets. "
                       "SWE1-01 is met when that baseline is stated and every requirement cites its reference-manual "
                       "section and page; SWE1-05 is met when every requirement traces to a reference-manual section "
                       "(or a work-order budget) and back. The absence of upstream system requirements, of an approved "
                       "upstream template or of a safety allocation is not a finding.")

GATE_DECLARED_CHECK = ("glob .forge-run/defects/DEF-*.json: for every kind TEST defect with detected_phase {p} "
                       "(declared by the author, or by the route-gate after an upstream fix) read the CURRENT version "
                       "of each file in its test_files (it may have been corrected again after the declaration) and "
                       "the cited requirement, and FAIL the test-related item if the test no longer checks the "
                       "requirement as written (weakened check, removed case, or check bent to the code).")

AUTHOR_STEPS = {
    "SWE.1": [
        "read_file these RM0486 section files: {s1}.",
        "write_file workproducts/SWE.1/software_requirements.md: a '# Software requirements' title, then 8-15 requirements, "
        "one per line exactly like: - **SWR-001** When the HSI enable is requested, the RCC driver shall set RCC_CR.HSION. "
        "Each statement uses EARS (The/When/While/Where/If..then), exactly one 'shall', the system name 'RCC driver', and ends "
        "with a period. Put '  - Source: RM0486 p.<page>' and '  - Verification: <test method and pass criterion>' on "
        "the next lines under each requirement (the pass criterion uses the requirement's own bound, e.g. 'at most "
        "HAL_RCC_TIMEOUT_VALUE polling iterations', never an exact count of register reads or other implementation "
        "steps), and end the file with '## Open points' listing unresolved ambiguities "
        "(or 'none'). Add three measurable "
        "resource requirements from the .forge-run/manifest.json budgets, e.g. '- **SWR-0nn** The RCC driver shall occupy "
        "at most 4096 bytes of flash.' (likewise static RAM and stack), with '  - Source: work-order budget (owner "
        "development target)'. Add reset/startup requirements phrased as RCC driver behaviour with 'the RCC driver' as "
        "subject (e.g. '- **SWR-0nn** While no oscillator enable has been requested after reset, the RCC driver shall "
        "leave RCC_CR.HSEON at its reset value 0.'), one requirement per failure response (ready timeout -> the driver clears the "
        "enable bit it set (driver fallback state: oscillator/clock off) and returns HAL_TIMEOUT; invalid parameter -> "
        "HAL_ERROR without register writes, naming the invalid values: a NULL pointer, an unknown selector, and a "
        "timeout argument of 0 or greater than HAL_RCC_TIMEOUT_VALUE), and one measurable timing "
        "requirement (every wait is bounded by HAL_RCC_TIMEOUT_VALUE = 1000 polling iterations).",
        "write_file safety/software_safety_requirements.md: if the manifest target safety_allocation is OUT_OF_SCOPE, state "
        "'QM development scope: no software safety requirements are allocated (work-order owner decision)' and list no "
        "safety items; if it says 'software safety allocation PENDING owner allocation review', state 'Target <the ASIL "
        "from target.safety_allocation> (<its scope id>): software safety allocation PENDING owner allocation review - no "
        "software safety requirement is allocated yet; this is an open gap, not a QM claim', list no safety items and "
        "never write QM; otherwise list the safety-relevant SWR IDs.",
        "If inputs/upstream-inputs.yaml exists (human-approved HSI contract, safety allocation, budgets), read it and write "
        "one requirement per allocated software safety requirement with '  - Source: <SSR id>'. write_file "
        "traceability/upstream_gaps.md: '# Upstream coverage', (a) one row per upstream input from the manifest target "
        "(HSI contract, safety allocation, budgets): input | status as stated in the manifest | affected SWR IDs, and (b) "
        "a bidirectional trace table: upstream id (RM0486-<section number> or WO-BUDGET) | SWR IDs, plus for every SWR its "
        "upstream id. Never invent an allocation.",
        "write_file traceability/requirements_to_tests.csv with header requirement_id,test_id,test_file and one row per SWR: "
        "test_id UT-001.. and test_file software/tests/unit/test_rcc.c for requirements a host unit test verifies; for "
        "flash, static RAM, stack, target-only and reset/startup ('While no ... after reset') requirements test_id = the SWR "
        "id and test_file = "
        "software/tests/software/test_rcc_requirements.robot (verified by the SWE.6 Robot suite).",
        "Call mcp__forge_docs_mcp__validate_artifact with path workproducts/SWE.1/software_requirements.md and check ears; "
        "fix and repeat until status PASS.",
        "Do not call freeze_baseline: when you reply PASS the deterministic gate freezes the SWE.1 baseline."],
    "SWE.2": [
        "Read workproducts/SWE.1/software_requirements.md and these RM0486 section files: {s1}.",
        "write_file workproducts/SWE.2/software_architecture.md with sections: Components (LL header-only stm32n6xx_ll_rcc.h, "
        "HAL stm32n6xx_hal_rcc.c/.h), Register access (extern volatile uint32_t register-block array placed at the RCC "
        "base by the linker, indexed by offset/4; no integer-to-pointer casts; host tests define the array), Interfaces (each HAL_RCC_ API with hal_status_t, named exactly HAL_RCC_<Name>_Enable, HAL_RCC_<Name>_Disable, "
        "HAL_RCC_<Name>_Reset or HAL_RCC_<Name>_ReleaseReset where <Name> is HSI, HSE, MSI, LSI, LSE, PLL1..PLL4 or the "
        "peripheral, e.g. HAL_RCC_HSI_Enable), Timeouts and error handling, Memory and "
        "stack budget (flash<=4096 B, RAM<=64 B, stack<=128 B), Requirement allocation table (SWR -> function), and a "
        "Register table with one row per register/bit used: name | offset | bit position(s) | access | RM0486 page. RCC base "
        "address 0x56028000 (RM0486 p.176). SWE.3 will implement only from this table.",
        "Call mcp__forge_docs_mcp__validate_artifact with path workproducts/SWE.2/software_architecture.md and check "
        "architecture; fix every finding (rewrite the file with write_file) and repeat until status PASS. Never write "
        "your JSON reply into a workproduct file.",
        "write_file workproducts/SWE.2/architecture_static.puml: PlantUML component view between '@startuml' and "
        "'@enduml' with components named stm32n6xx_hal_rcc (HAL) and stm32n6xx_ll_rcc (LL, header-only), the RCC register "
        "block (0x56028000) and their dependencies (HAL -> LL -> registers).",
        "write_file workproducts/SWE.2/architecture_dynamic.puml: PlantUML sequence view(s) between '@startuml' and "
        "'@enduml' with participants Caller, stm32n6xx_hal_rcc, stm32n6xx_ll_rcc, RCC, showing an oscillator enable with "
        "the ready path (HAL_OK) and the timeout path (HAL_TIMEOUT) using the allocated HAL_RCC_ function names, plus a "
        "peripheral clock enable or reset sequence.",
        "Call mcp__forge_docs_mcp__validate_artifact with check plantuml; fix every finding and repeat until PASS.",
        "Do not call freeze_baseline: when you reply PASS the deterministic gate freezes the SWE.2 baseline."],
    "SWE.3": [
        "read_file workproducts/SWE.2/software_architecture.md (Memory and stack budget section only, use offset/limit).",
        "Call mcp__forge_analysis_mcp__cppcheck and mcp__forge_analysis_mcp__clang_analyze, then "
        "mcp__forge_build_mcp__measure_elf and mcp__forge_build_mcp__stack_usage with profile target-cm55-gcc. If "
        "cppcheck reports any finding, fix it in the code (MISRA 15.5: single return via a status variable; MISRA 11.9: "
        "use NULL, never 0, as null pointer constant; style variableScope: innermost block; no suppressions), re-run "
        "cppcheck and validate_artifact check swe3_all until both PASS, then measure.",
        "write_file workproducts/SWE.3/detailed_design.md: '# Detailed design'; a table | Function | Purpose | "
        "Registers/bits (RM0486 page) | SWR IDs | with one row per HAL_RCC_ function; '## Static analysis and MISRA "
        "(subset)' with the cppcheck and clang results exactly as the tools reported them (rules hit, counts; state that "
        "MISRA compliance is not claimed); '## Resource usage' with the measured flash/RAM (measure_elf) and maximum "
        "stack frame (stack_usage) next to the architecture budgets.",
        "Do not call freeze_baseline: when you reply PASS the deterministic gate freezes the SWE.3 baseline."],
    "SWE.4": [
        "read_file software/tests/unit/test_rcc.c (written by the unit-test step) and traceability/requirements_to_tests.csv.",
        "Call mcp__forge_tests_mcp__run_unit. Fix each failing test or compile error with ONE small edit_file call (at most "
        "40 lines) and run again until PASS. Never weaken a check to make it pass; a real driver defect is reported as an "
        "issue.",
        "Call mcp__forge_tests_mcp__llvm_coverage.",
        "write_file workproducts/SWE.4/unit_verification_report.md with these sections (SWE.4 checklist): '## Measures, "
        "environment, entry/exit criteria and regression' (host clang build, fake register array; entry: SWE.3 baseline "
        "frozen; exit: all UT PASS and coverage goal met or deviation recorded; regression: full suite re-run on every "
        "change); '## Test cases' table | UT id | function | SWR ids | kind (positive/negative/boundary/error) | result | "
        "with EXACTLY the UT ids of software/tests/unit/test_rcc.c; '## Mock fidelity' (plain RAM register array: no "
        "write-1-to-clear, read-only or hardware side effects; ready flags preset by the test; limitations listed); "
        "'## Static analysis' (cppcheck/clang results from SWE.3, deviations: none or listed); '## Coverage' (goal: 100% "
        "statement/branch of driver code; the llvm_coverage numbers exactly as reported; any shortfall listed as a "
        "deviation with reason); '## Findings' (open issues or 'none').",
        "read_file traceability/requirements_to_tests.csv (owned by SWE.1; you cannot edit it): every UT id it cites "
        "for software/tests/unit/test_rcc.c must appear in a CHECK of that file - add or rename your tests to match "
        "it (never cite or invent other ids). Then call mcp__forge_evidence_mcp__validate_trace and fix your tests "
        "until PASS; if the trace itself is wrong, report_defect kind REQUIREMENT.",
        "Do not call freeze_baseline: when you reply PASS the deterministic gate freezes the SWE.4 baseline."],
    "SWE.5": [
        "Read workproducts/SWE.2/software_architecture.md, software/hal/stm32n6xx_hal_rcc.h and software/tests/unit/test_rcc.c.",
        "write_file software/tests/integration/test_rcc_integration.c: self-checking host program exercising HAL+LL together "
        "(enable oscillator then peripheral clock then reset sequence, and a forced timeout).",
        "Call mcp__forge_tests_mcp__run_integration; fix failures.",
        "Call mcp__forge_sim_mcp__run_renode once (the target tests were written and run by the previous step) to get "
        "the target results for the report. If it reports NO_TESTS (no software/tests/target/test_*.c - e.g. on rework "
        "after the target-test step wrote none), write software/tests/target/test_rcc_target.c and "
        "test_rcc_target_timeout.c yourself as described for the target-test step (TCHECK checks on the API return "
        "values and register bits, scenario never_ready for the timeout file) and run run_renode until it PASSes.",
        "write_file workproducts/SWE.5/integration_verification_report.md with sections: '## Plan' (component and "
        "integration measures), '## Integration sequence' (matches the architecture interfaces), '## Clock/reset "
        "interactions tested', '## Robustness, fault propagation, timing/resource budgets' (timeout paths, measured sizes), "
        "'## Results' (host results and the Renode target results exactly as reported), '## Simulation vs target "
        "limitations' (simulated Cortex-M55 with a behavioural RCC model: no clock-tree timing, no security filtering, no "
        "silicon verification), '## Scope exclusions' (each interaction the .forge-run/manifest.json scope lists as "
        "'Out of scope', e.g. interrupts or low-power modes, marked 'not applicable: excluded by work-order scope', or "
        "'none') and '## Open defects' (or 'none').",
        "Do not call freeze_baseline: when you reply PASS the deterministic gate freezes the SWE.5 baseline."],
    "SWE.6": [
        "Call mcp__forge_tests_mcp__run_robot FIRST (the scenario files and software/tests/software/"
        "test_rcc_requirements.robot were written by the previous step). Use only run_robot and validate_trace in this "
        "step - never run_integration, run_renode or build tools.",
        "REQUIREMENT_NOT_OBSERVED means YOUR test never checks what the requirement demands: add exactly the named "
        "TCHECK to the named scenario file and 'Target Check Should Pass    <n>' to that SWR test (an edit_file each), "
        "then run_robot again - this is not a tool problem, do not search the factory. "
        "If run_robot FAILs a check, decide BEFORE anything else, in at most 5 tool calls: read "
        "workproducts/SWE.1/software_requirements.md and use the CHECK_EXPR / REQUIREMENT_NOT_OBSERVED issues (they "
        "show what each failing check tests). For each failing requirement either correct the scenario/suite (and "
        "declare it with report_defect kind TEST) or, if the test is right, call report_defect (CODE or ARCHITECTURE "
        "with requirement_quote) and then finish immediately with status REWORK - do not write the report. A failing "
        "check that calls the driver and tests what the requirement names (e.g. 'rc == HAL_ERROR with rc = "
        "HAL_RCC_...(...)') is right by construction: never change, weaken or remove it - report it as CODE.",
        "When run_robot PASSes: call mcp__forge_evidence_mcp__validate_trace, then read the SWE.4 and SWE.5 reports.",
        "write_file workproducts/SWE.6/software_verification_report.md with: a table SWR -> Robot test -> pass/fail -> "
        "evidence (build/robot/output.xml, log.html), covering normal, boundary and failure behaviour; '## Fault responses "
        "and target constraints'; '## Regressions and defect status' (list every defect in .forge-run/defects); and "
        "'## Unverified items' stating accurately: host tests plus simulated Cortex-M55 target (Renode, behavioural RCC "
        "model) only, no silicon/board verification, safety allocation out of scope by owner decision.",
        "Do not call freeze_baseline: when you reply PASS the deterministic gate freezes the SWE.6 baseline."],
}


CHUNK = {"lines": 40}  # set per run by the workflow builder: 40 for local models (dropped long calls), larger for cloud
LAYER = {"layer": "LL+HAL"}  # ADR-0009: set per run by the workflow builder (LL | HAL | LL+HAL)
STANDALONE = {"on": False}  # F015 (ST HAL): the delivered HAL accesses the registers itself - no provided LL
TRACE = {"on": False}  # owner addendum 2026-10-17 (EASA-OR-001..011): set per run by the workflow builder
ISOLATION = {"on": False}  # CAPA-038: HAL unit tests run on the generated LL test double (set by the builder)
BROWNFIELD = {"mode": None, "style": None}  # feature 008: mode None | FROZEN | FIX_ALLOWED; delivery code style


def small() -> str:
    n = CHUNK["lines"]
    if n <= 40:
        return ("Keep every write_file/edit_file content under 40 lines; long tool calls are lost. Make one call per "
                "function group and continue with the next group after each result. Never call freeze_baseline in "
                "this step.")
    return (f"Keep every write_file/edit_file content under {n} lines and put SEVERAL function groups into one call "
            "when coherent. Continue until the complete assigned scope is covered; the active role policy supplies "
            "the tool-call allowance. Never call freeze_baseline in this step.")
REENTRY = ("If the file you are about to write already contains functions (an upstream defect sent the run back "
           "here), keep every existing function: only add or change what the defects in .forge-run/defects (status "
           "IN_FIX) and the changed architecture require; never duplicate a function.")


LL_STEPS = [
    "read_file software/ll/stm32n6xx_ll_rcc.h: its register definitions (LL_RCC_<REG>_OFFSET, LL_RCC_<REG>_<FIELD>_POS, "
    "LL_RCC_<REG>_<FIELD>_MSK) were GENERATED from RM0486; never change or add register defines. Then read "
    "workproducts/SWE.2/software_architecture.md (Interfaces and Requirement allocation only).",
    "For EACH oscillator/PLL and each peripheral the HAL needs, make ONE edit_file call on software/ll/stm32n6xx_ll_rcc.h "
    "with old_string exactly '{marker}' and new_string = that group's functions, a blank line, then the same marker "
    "line again (so the next group can be inserted). A group is: static inline void LL_RCC_<Name>_Enable(void) and "
    "LL_RCC_<Name>_Disable(void), plus static inline uint32_t LL_RCC_<Name>_IsReady(void) (oscillators/PLLs, flag "
    "in RCC_SR) or LL_RCC_<Name>_IsEnabled(void) (peripherals); each body is one statement on "
    "ll_rcc_regs[LL_RCC_<REG>_OFFSET / 4U] using only the generated _MSK defines (enables in RCC_CR / RCC_AHB1ENR, "
    "resets in RCC_AHB1RSTR with LL_RCC_<Name>_ForceReset/ReleaseReset). Real line breaks only.",
    "Call mcp__forge_docs_mcp__validate_artifact with check register_map; it must be PASS.",
    "Reply with the list of LL_RCC_ function names you declared.",
]
HAL_EXAMPLE = ("hal_status_t HAL_RCC_HSI_Enable(void)\n{\n    uint32_t count = 0U;\n    LL_RCC_HSI_Enable();\n"
               "    while ((LL_RCC_HSI_IsReady() == 0U) && (count < HAL_RCC_TIMEOUT_VALUE))\n    {\n        count++;\n"
               "    }\n    return (LL_RCC_HSI_IsReady() != 0U) ? HAL_OK : HAL_TIMEOUT;\n}")
HAL_MARKER = "// HAL_RCC API implementation (SWE.3 HAL author)"
HAL_H_MARKER = "// HAL_RCC API prototypes (SWE.3 HAL author)"
HAL_STEPS = [
    "read_file software/ll/stm32n6xx_ll_rcc.h (use only the LL_RCC_ functions and defines declared there; never invent "
    "LL names) and workproducts/SWE.2/software_architecture.md (Interfaces and Requirement allocation).",
    "write_file software/hal/stm32n6xx_hal_rcc.h with exactly: '#ifndef STM32N6XX_HAL_RCC_H', '#define "
    "STM32N6XX_HAL_RCC_H', '#include \"stm32n6xx_ll_rcc.h\"', 'typedef enum {HAL_OK=0U,HAL_ERROR=1U,HAL_TIMEOUT=2U} "
    "hal_status_t;', '#define HAL_RCC_TIMEOUT_VALUE 1000U', the line '{hmarker}', '#endif /* STM32N6XX_HAL_RCC_H */' and "
    "a final newline.",
    "Insert the API prototypes with edit_file on that header: old_string exactly '{hmarker}', new_string = at most 8 "
    "prototypes using EXACTLY the HAL_RCC_ names of the SWE.2 Requirement allocation table and EXACTLY the parameter "
    "lists and types given in the SWE.2 Interfaces section ('(void)' only where the architecture specifies no "
    "parameters; declare any configuration struct type it names, lower case ending _t, before the prototypes), a "
    "blank line, then the marker again; repeat until every allocated function is declared.",
    "Never define ll_rcc_regs or add other source files: the register block is placed by the linker on target and "
    "defined by the test harness on host; only the extern declaration in the LL header exists.",
    "write_file software/hal/stm32n6xx_hal_rcc.c with exactly: '#include \"stm32n6xx_hal_rcc.h\"', a blank line, the line "
    "'{marker}' and a final newline.",
    "For each API group (or several groups per call, see the size rule) make an edit_file call on software/hal/stm32n6xx_hal_rcc.c with old_string exactly '{marker}' "
    "and new_string = that group's function definitions (at most 40 lines), a blank line, then the marker again. Each "
    "function calls only LL_RCC_ functions and keeps the exact signature declared in the header. Oscillator/PLL Enable "
    "functions wait for the ready flag with a timeout like this example (adapt names; if the architecture passes a "
    "timeout or config parameter, use it instead of HAL_RCC_TIMEOUT_VALUE and check pointer parameters for NULL and "
    "a timeout of 0 or greater than HAL_RCC_TIMEOUT_VALUE first, returning HAL_ERROR before any register write): ```{hal_example}``` Disable functions wait until IsReady() == 0U the same "
    "way; peripheral clock enable/disable and reset functions call the LL function and return HAL_OK.",
    "Call mcp__forge_docs_mcp__validate_artifact with check swe3_all and fix what it reports (missing functions, guideline "
    "naming such as hal_ prefixed lower-case types ending _t) before replying.",
    "Reply with the list of HAL_RCC_ functions you implemented.",
]


UT_EXAMPLE = ("static void ut_hsi_enable(void)\n{\n    hal_status_t st;\n    ut_reset_regs();\n"
              "    ll_rcc_regs[LL_RCC_SR_OFFSET / 4U] = LL_RCC_SR_HSIRDY_MSK;\n    st = HAL_RCC_HSI_Enable();\n"
              "    CHECK(\"UT-001\", (st == HAL_OK) && ((ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] & LL_RCC_CR_HSION_MSK) != 0U));\n"
              "    ut_reset_regs();\n    st = HAL_RCC_HSI_Enable();\n    CHECK(\"UT-002\", st == HAL_TIMEOUT);\n}")
FAKE_UT_EXAMPLE = ("static void ut_hse_enable(void)\n{\n    hal_status_t st;\n    ut_reset();\n"
                   "    ll_fake_return_from(LL_FAKE_LL_RCC_HSE_IsReady, 3U, 1U);  /* ready from the 3rd poll on */\n"
                   "    st = HAL_RCC_HSE_Enable(10U);\n"
                   "    CHECK(\"UT-001\", st == HAL_OK);\n"
                   "    CHECK(\"UT-001-ENABLED\", ll_fake_calls(LL_FAKE_LL_RCC_HSE_Enable) == 1U);\n"
                   "    CHECK(\"UT-001-ORDER\", ll_fake_index_of(LL_FAKE_LL_RCC_HSE_Enable, 1U) < "
                   "ll_fake_index_of(LL_FAKE_LL_RCC_HSE_IsReady, 1U));\n"
                   "    ut_reset();  /* never ready */\n    st = HAL_RCC_HSE_Enable(10U);\n"
                   "    CHECK(\"UT-002\", st == HAL_TIMEOUT);\n"
                   "    CHECK(\"UT-002-ROLLBACK\", ll_fake_calls(LL_FAKE_LL_RCC_HSE_Disable) == 1U);\n}")
FAKE_UT_FIRST = (
    "read_file software/tests/unit/test_rcc.c (GENERATED harness: CHECK(id, cond), ut_reset(), markers; never change "
    "it), software/tests/unit/ll_fake/stm32n6xx_ll_rcc.h (GENERATED test double of the provided LL API - read its "
    "'test double API' block: ll_fake_return_from(fn, n, value) makes an LL query return value from its n-th call on "
    "(default 0U = flag never set; a query of a bit an LL function writes, e.g. IsEnabled after Enable/Disable, follows "
    "that bit like the LL; IsReady-type hardware flags stay 0U until scripted), ll_fake_set_state(query_fn, value) "
    "presets the state an IsEnabled-type query reads (e.g. already enabled) without an LL call, ll_fake_calls(fn), "
    "ll_fake_index_of(fn, k) for call order, ll_fake_last_arg; never call ll_fake_internal_* (run_unit fails); never "
    "change it), software/hal/stm32n6xx_hal_rcc.h and traceability/requirements_to_tests.csv. HAL unit tests observe "
    "the HAL only through these LL calls (there is no register array); register effects are verified with the real LL "
    "in SWE.5. Count polls and order exactly as the HAL code does them and assert what the requirement states. Name "
    "every check of a test with that test's id: 'UT-007' or 'UT-007-<suffix>' inside the function tagged @test UT-007.")
UT_STEPS = [
    "read_file software/tests/unit/test_rcc.c (GENERATED harness: fake ll_rcc_regs, ut_reset_regs(), CHECK(id, cond), "
    "markers; never change it), software/hal/stm32n6xx_hal_rcc.h (the HAL_RCC_ functions to test) and "
    "traceability/requirements_to_tests.csv (the UT ids per SWR).",
    "For EACH HAL_RCC_ function (or Enable/Disable pair) make ONE edit_file call on software/tests/unit/test_rcc.c "
    "with old_string exactly '{cases}' and new_string = ONE complete static void test function with its body, a "
    "blank line, then the marker again. Never add prototypes or #define lines. Follow this example exactly (adapt "
    "names, registers and UT ids; use ONLY LL_RCC_<REG>_OFFSET / _MSK defines that exist in "
    "software/ll/stm32n6xx_ll_rcc.h - never registers from other STM32 families such as BDCR): ```{example}``` Wait-for-ready functions get a ready case and a timeout case; "
    "peripheral enable/reset functions check the bit in RCC_AHB1ENR / RCC_AHB1RSTR.",
    "Make ONE edit_file call with old_string exactly '{calls}' and new_string = one call line per test function "
    "(e.g. 'ut_hsi_enable();') followed by the marker again.",
    "Each CHECK call site needs its own complete id across all test files. Keep one base UT id per test and use "
    "unique suffixes for its other assertions, e.g. UT-007, UT-007-RESULT, UT-007-PRESERVED, in the same @test "
    "UT-007 function; retain its requirement and unit-spec trace links. If only duplicate ids fail, change ids only. "
    "Preserve every existing predicate and its evaluation order; do not combine checks or remove assertions to "
    "satisfy metadata. Call mcp__forge_tests_mcp__run_unit once and report its summary.",
    "Reply with the list of UT ids you wrote.",
]


TARGET_MODEL = ("The simulated RCC (factory/sim/stm32n6/rcc_model.py) is behavioural: every register starts at 0 and is "
                "plain read/write storage EXCEPT RCC_SR (offset 0x004), which is read-only and always reads back "
                "RCC_CR & 0x00000F1F (ready flag = enable bit at the same position: LSI 0, LSE 1, MSI 2, HSI 3, HSE 4, "
                "PLL1..4 8..11), or 0 in scenario never_ready; writes to RCC_SR have no visible effect. Expected values "
                "in target checks follow this model.")  # CAPA-023 (r86): authors assumed RCC_SR was writable storage
PROVIDED = ("forge_target_test.h (TCHECK, FORGE_TEST_BEGIN/END, mailbox) and the Robot library ForgeTarget are provided by "
            "the factory build and run tools: do not search for them. " + TARGET_MODEL)

TARGET_STEPS = [
    "read_file software/hal/stm32n6xx_hal_rcc.h (the HAL API and its exact signatures). " + PROVIDED,
    "Target tests on the Renode STM32N6 (Cortex-M55) model: write software/tests/target/test_rcc_target.c (RCC model sets "
    "each RCC_SR ready flag when its RCC_CR enable bit is set) and software/tests/target/test_rcc_target_timeout.c (RCC "
    "model never sets ready flags: every wait must end in HAL_TIMEOUT). Each file: '#include \"stm32n6xx_hal_rcc.h\"', "
    "'#include \"forge_target_test.h\"', the line 'FORGE_MAILBOX_DEFINE;', then 'int main(void) { FORGE_TEST_BEGIN(); "
    "... FORGE_TEST_END(); return 0; }' with checks 'TCHECK(<number>, <condition>);' on HAL return values and "
    "ll_rcc_regs[LL_RCC_<REG>_OFFSET / 4U] bits. No printf, no stdlib, no ll_rcc_regs definition (the linker places it).",
    "Call mcp__forge_sim_mcp__run_renode; fix failing checks or build errors and repeat until it PASSes.",
    "Reply with the run_renode summary.",
]


ROBOT_STEPS = [
    "read_file software/tests/software/test_rcc_requirements.robot (GENERATED: one test case per SWR with its tags and "
    "the allowed keywords in its header; every body is a 'Fail    NOT IMPLEMENTED' placeholder), "
    "workproducts/SWE.1/software_requirements.md and software/hal/stm32n6xx_hal_rcc.h (exact HAL signatures). "
    + PROVIDED + " Read nothing else: no other sources, tests, reports or tools are needed in this step.",
    "Write the C scenario files software/tests/software/scn_<topic>.c (group requirements by topic, several checks per "
    "file) in the same form as the target tests: '#include \"stm32n6xx_hal_rcc.h\"', '#include \"forge_target_test.h\"', "
    "'FORGE_MAILBOX_DEFINE;', then 'int main(void) { FORGE_TEST_BEGIN(); TCHECK(<n>, <condition>); ... FORGE_TEST_END(); "
    "return 0; }' with conditions on HAL return values and ll_rcc_regs[LL_RCC_<REG>_OFFSET / 4U] & "
    "LL_RCC_<REG>_<FIELD>_MSK bits (always the _MSK macro, e.g. LL_RCC_CR_HSION_MSK; never LL_RCC_CR_HSION). No "
    "printf, no stdlib, no ll_rcc_regs definition.",
    "Rewrite software/tests/software/test_rcc_requirements.robot with ONE write_file: keep the header comment, "
    "'*** Settings ***', 'Library    ForgeTarget', every test case name and its [Tags] line exactly; replace each "
    "'Fail    NOT IMPLEMENTED' line by keywords, e.g. 'Run Target Scenario    scn_<topic>.c' then 'Target Check Should "
    "Pass    <n>' (add '    scenario=never_ready' for timeout behaviour; use 'Driver Flash Size Should Be At Most' / "
    "'Driver Static RAM Should Be At Most' / 'Driver Stack Should Be At Most' for size and stack requirements; "
    "'Target Check Should Pass    <n>' needs TCHECK(<n>, ...) in the scenario run last). Separate keyword and arguments with 4 spaces. "
    "The suite may use ONLY ForgeTarget keywords, keywords you define in the same file and Log/Should Be Equal: "
    "run_robot rejects any other library (Process, OperatingSystem), Resource/Variables imports, Evaluate, Run "
    "Keyword and inline Python expressions. Never write shell scripts.",
    "Call mcp__forge_tests_mcp__run_robot; fix build errors, UNCOVERED_REQUIREMENT and REQUIREMENT_NOT_OBSERVED "
    "issues (add exactly the named TCHECK and its 'Target Check Should Pass' line) and failing checks your test got "
    "wrong, and repeat until it PASSes - OR until the only failing checks call the driver and test exactly what the "
    "requirement names (e.g. CHECK_EXPR 'rc == HAL_ERROR with rc = HAL_RCC_...(...)' for 'shall return HAL_ERROR'). "
    "Then STOP editing: such a check is the evidence of a driver defect - never change, weaken or remove it; apply "
    "the defect rule below (report_defect kind CODE).",
    "Reply with the run_robot summary.",
]


def robot_test_author_prompt() -> str:
    """SWE.6 step 1 (fresh context): Robot requirement tests written and made to pass before the report author (r56)."""
    robot = LL_ROBOT_STEPS if _layer() == "LL" or STANDALONE["on"] else ROBOT_STEPS  # F015: ST HAL tests as ST LL
    steps = ["Call use_skill with skill_name swe6-author.", READ, small()] + robot + trace_step("vt") + [DEFECT_RULE] + \
        [REPLY]
    return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.6", steps), 1))


def target_test_author_prompt() -> str:
    """SWE.5 step 1 (fresh context): Renode target tests written and made to pass before the integration author."""
    target = LL_TARGET_STEPS if _layer() == "LL" or STANDALONE["on"] else TARGET_STEPS
    steps = ["Call use_skill with skill_name swe5-author.", READ, small()] + target + trace_step("tt") + [DEFECT_RULE] + \
        [REPLY]
    return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.5", steps), 1))


def unit_test_author_prompt() -> str:
    """SWE.4 step 1 (fresh context): unit tests inserted into the generated harness in small edits."""
    from .scaffold import TEST_CALLS_MARKER, TEST_CASES_MARKER

    if UNIT_VERIFICATION["gtest"]:  # owner 2026-11-03: one GoogleTest TEST per USPEC item of the SWE.4 plan
        steps = ["Call use_skill with skill_name swe4-author.", READ, small()] + \
            gtest_unit_test_steps(TEST_CASES_MARKER) + trace_step("ut") + [DEFECT_RULE, REPLY]
        return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.4", steps), 1))
    ut, example = (LL_UT_STEPS, LL_UT_EXAMPLE) if _layer() == "LL" or STANDALONE["on"] else (UT_STEPS, UT_EXAMPLE)
    if ISOLATION["on"] and _layer() == "HAL":  # CAPA-038
        ut, example = [FAKE_UT_FIRST] + [x.replace("adapt names, registers and UT ids; use ONLY LL_RCC_<REG>_OFFSET / "
                                                  "_MSK defines that exist in software/ll/stm32n6xx_ll_rcc.h - never "
                                                  "registers from other STM32 families such as BDCR",
                                                  "adapt names and UT ids; use ONLY LL_FAKE_<LL function> ids from the "
                                                  "test double") for x in UT_STEPS[1:]], FAKE_UT_EXAMPLE
    steps = ["Call use_skill with skill_name swe4-author.", READ, small()] + \
        [x.replace("{cases}", TEST_CASES_MARKER).replace("{calls}", TEST_CALLS_MARKER).replace("{example}", example)
         for x in ut] + trace_step("ut") + [DEFECT_RULE, REPLY]
    return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.4", steps), 1))


FIX3_STEPS = [
    "read_file software/hal/stm32n6xx_hal_rcc.h and software/hal/stm32n6xx_hal_rcc.c (the LL header register defines "
    "are machine-verified; read the LL header only if a compile error points into it). Never change the generated "
    "register defines.",
    "Call mcp__forge_build_mcp__compile with profile target-cm55-gcc, then with profile host-clang. Fix each error with "
    "an edit_file call (old_string = the exact lines to replace), then compile again. For 'no newline at end of file' "
    "replace the last line (e.g. the final #endif line) with the same text followed by a line break.",
    "Call mcp__forge_docs_mcp__validate_artifact with check swe3_all (HAL guideline + register map + implementation "
    "completeness in ONE call); fix every finding and repeat until it PASSes; re-compile after changes.",
    "Call mcp__forge_analysis_mcp__cppcheck; fix EVERY reported finding (MISRA and general/style) by restructuring the "
    "code, e.g. rule 15.5: one return at the end using a status variable; style variableScope: declare the variable in "
    "the innermost block that uses it; rule 11.9: NULL as null pointer constant; never add suppression comments. "
    "Repeat cppcheck until it PASSes, then re-run "
    "compile and swe3_all.",
    "Reply PASS only when both compiles, swe3_all and cppcheck PASS.",
]


TRIAGE_READ = {1: "workproducts/SWE.1/software_requirements.md",
               2: "workproducts/SWE.1/software_requirements.md and workproducts/SWE.2/software_architecture.md",
               3: "workproducts/SWE.1/software_requirements.md and software/hal/stm32n6xx_hal_rcc.h"}


# ---- ADR-0009: LL-only work order (header-only register access; the HAL is a later, separate work order) --------
LL_UT_EXAMPLE = ("static void ut_hsi(void)\n{\n    ut_reset_regs();\n"
                 "    ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] = LL_RCC_CR_HSEON_MSK;\n    LL_RCC_HSI_Enable();\n"
                 "    CHECK(\"UT-001\", ((ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] & LL_RCC_CR_HSION_MSK) != 0U) &&\n"
                 "          ((ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] & LL_RCC_CR_HSEON_MSK) != 0U));\n"
                 "    CHECK(\"UT-002\", LL_RCC_HSI_IsReady() == 0U);\n"
                 "    ll_rcc_regs[LL_RCC_SR_OFFSET / 4U] = LL_RCC_SR_HSIRDY_MSK;\n"
                 "    CHECK(\"UT-003\", LL_RCC_HSI_IsReady() == 1U);\n}")
LL_API = ("static inline functions named exactly LL_RCC_<Name>_Enable, LL_RCC_<Name>_Disable, LL_RCC_<Name>_IsReady "
          "(oscillators: ready flag in RCC_SR), LL_RCC_<Name>_IsEnabled (peripheral clocks), "
          "LL_RCC_<Name>_ForceReset and LL_RCC_<Name>_ReleaseReset (peripheral resets), where <Name> is HSI or HSE "
          "(the oscillators in the work-order scope; never MSI, LSI, LSE or PLLs) or a peripheral of the provided "
          "RM sections; all take (void); Enable/Disable/Reset return void, IsReady/IsEnabled return uint32_t 1U or "
          "0U; list in Interfaces exactly the functions of the allocation table")
LL_AUTHOR_STEPS = {
    "SWE.1": [
        "read_file these RM0486 section files: {s1}.",
        "write_file workproducts/SWE.1/software_requirements.md: a '# Software requirements' title, then 12-26 requirements "
        "for the header-only RCC LL driver (register access only: no waiting, no timeouts, no parameters, no error "
        "codes - a separate HAL work order adds those later), one per line exactly like: - **SWR-001** When the HSI "
        "enable function is called, the RCC LL driver shall set RCC_CR.HSION. Each statement uses EARS "
        "(The/When/While/Where/If..then), exactly one 'shall', the system name 'RCC LL driver', and ends with a period. "
        "Put '  - Source: RM0486 p.<page>' and '  - Verification: <test method and pass criterion>' on the next lines "
        "under each requirement, and end the file with '## Open points' listing unresolved ambiguities (or 'none'). "
        "Cover: oscillator enable/disable (set/clear the enable bit), ready-flag queries (return 1U when the RCC_SR flag "
        "is set, else 0U), and for EACH peripheral bit documented in the RCC_AHB1ENR and RCC_AHB1RSTR section files "
        "(name the peripheral and the bit, e.g. RCC_AHB1ENR.GPDMA1EN - never 'the named bit of the addressed "
        "register') one requirement each for clock enable, clock disable, clock is-enabled query, reset assert and "
        "reset release; then that every "
        "write changes only the named bit and preserves all other bits of the register, and a reset/startup "
        "requirement (e.g. '- **SWR-0nn** While no LL function has been called after reset, the RCC LL driver shall "
        "not write any RCC register.'). Add three measurable resource requirements from the .forge-run/manifest.json "
        "budgets (flash, static RAM - the LL driver keeps no state - and stack) with '  - Source: work-order budget "
        "(owner development target)'. Every requirement must be verifiable by a host or target test that checks "
        "register bits and return values on the register array, or by the size/stack tools: never require a "
        "count of register accesses or other internal behaviour a RAM register array cannot observe.",
        AUTHOR_STEPS["SWE.1"][2], AUTHOR_STEPS["SWE.1"][3], AUTHOR_STEPS["SWE.1"][4], AUTHOR_STEPS["SWE.1"][5],
        AUTHOR_STEPS["SWE.1"][6]],
    "SWE.2": [
        "Read workproducts/SWE.1/software_requirements.md and these RM0486 section files: {s1}.",
        "write_file workproducts/SWE.2/software_architecture.md with sections: Components (only the LL header-only "
        "stm32n6xx_ll_rcc.h; no HAL in this work order - a later HAL work order builds on this LL), Register access "
        "(extern volatile uint32_t register-block array placed at the RCC base by the linker, indexed by offset/4; no "
        "integer-to-pointer casts; host tests define the array; read-modify-write that preserves other bits), "
        "Interfaces (each LL_RCC_ API: " + LL_API + "; one concrete function per oscillator and per peripheral, e.g. "
        "LL_RCC_GPDMA1_Enable - never a placeholder such as LL_RCC_<Peripheral>_Enable), Timing and error handling (no waiting and no error codes at "
        "LL level: each function is one register access; callers bound their own polling), Memory and stack budget "
        "(flash<=4096 B, RAM 0 B: no state, stack<=128 B), Concurrency and reentrancy (the LL keeps no state and is "
        "reentrant; a read-modify-write of a shared RCC register is not atomic: state whether the documented "
        "set/clear registers are used for atomic single-bit writes or that callers serialise access, e.g. in a "
        "critical section, and that no LL function is called from an ISR concurrently with the same register), "
        "Requirement allocation table (SWR -> the concrete LL_RCC_ "
        "function(s); a requirement on all functions lists them or says 'all LL functions'), "
        "and a Register table with one row per register/bit used: name | offset | bit position(s) | access | RM0486 "
        "page. RCC base address 0x56028000 (RM0486 p.176). SWE.3 will implement only from this table.",
        AUTHOR_STEPS["SWE.2"][2],
        "write_file workproducts/SWE.2/architecture_static.puml: PlantUML component view between '@startuml' and "
        "'@enduml' with a Caller, the component stm32n6xx_ll_rcc (LL, header-only) and the RCC register block "
        "(0x56028000) and their dependencies (Caller -> LL -> registers).",
        "write_file workproducts/SWE.2/architecture_dynamic.puml: PlantUML sequence view(s) between '@startuml' and "
        "'@enduml' with participants Caller, stm32n6xx_ll_rcc, RCC, showing an oscillator enable followed by the "
        "caller polling the LL ready query (the caller bounds the loop), plus a peripheral clock enable and a reset "
        "assert/release sequence, using the allocated LL_RCC_ function names.",
        AUTHOR_STEPS["SWE.2"][5], AUTHOR_STEPS["SWE.2"][6]],
    "SWE.3": [AUTHOR_STEPS["SWE.3"][0],
              AUTHOR_STEPS["SWE.3"][1].replace("then mcp__forge_build_mcp__measure_elf", "then "
                                               "mcp__forge_build_mcp__measure_elf (the generated compile unit "
                                               "software/src/stm32n6xx_ll_rcc.c includes the header-only LL)"),
              "write_file workproducts/SWE.3/detailed_design.md: '# Detailed design'; a table | Function | Purpose | "
              "Registers/bits (RM0486 page) | SWR IDs | with one row per LL_RCC_ function; '## Static analysis and "
              "MISRA (subset)' with the cppcheck and clang results exactly as the tools reported them (rules hit, "
              "counts; state that MISRA compliance is not claimed); '## Resource usage' with the measured flash/RAM "
              "(measure_elf) and maximum stack frame (stack_usage) of the compile unit next to the architecture "
              "budgets, noting that header-only inline code is accounted at its call sites.",
              AUTHOR_STEPS["SWE.3"][3]],
    "SWE.4": AUTHOR_STEPS["SWE.4"],
    "SWE.5": [
        "Read workproducts/SWE.2/software_architecture.md, software/ll/stm32n6xx_ll_rcc.h and software/tests/unit/test_rcc.c.",
        "write_file software/tests/integration/test_rcc_integration.c: self-checking host program (define "
        "'volatile uint32_t ll_rcc_regs[LL_RCC_REG_COUNT];' and a CHECK macro like the unit harness) exercising the LL "
        "sequences a HAL will use: oscillator enable then a bounded poll of the ready query with the flag preset, the "
        "same poll ending without ready when the flag is never set, peripheral clock enable then reset assert and "
        "release, and that operations on different groups preserve each other's bits.",
        AUTHOR_STEPS["SWE.5"][2], AUTHOR_STEPS["SWE.5"][3],
        AUTHOR_STEPS["SWE.5"][4].replace("(timeout paths, measured sizes)", "(bounded polling by the caller, "
                                         "measured sizes)"),
        AUTHOR_STEPS["SWE.5"][5]],
    "SWE.6": [AUTHOR_STEPS["SWE.6"][0],
              AUTHOR_STEPS["SWE.6"][1].replace("'rc == HAL_ERROR with rc = HAL_RCC_...(...)'",
                                               "'r == 1U with r = LL_RCC_..._IsReady()'"),
              AUTHOR_STEPS["SWE.6"][2],
              AUTHOR_STEPS["SWE.6"][3].replace("safety allocation out of scope by owner decision",
                                               "safety allocation out of scope by owner decision, HAL not part of "
                                               "this work order"),
              AUTHOR_STEPS["SWE.6"][4]],
}
LL_LL_STEPS = [
    LL_STEPS[0],
    "For EACH function group of the SWE.2 Requirement allocation table make ONE edit_file call (or several groups "
    "per call, see the size rule) on software/ll/stm32n6xx_ll_rcc.h with old_string exactly '{marker}' and "
    "new_string = that group's functions, a blank line, then the same marker line again (so the next group can be "
    "inserted). Interfaces: " + LL_API + ". Each body is one statement on ll_rcc_regs[LL_RCC_<REG>_OFFSET / 4U] using "
    "only the generated _MSK defines: Enable/ForceReset '|= MSK', Disable/ReleaseReset '&= ~MSK', IsReady/IsEnabled "
    "'return ((ll_rcc_regs[...] & MSK) != 0U) ? 1U : 0U;'. Implement exactly the allocated functions, no more: no helper functions, no HAL_ names, no loops or waiting (swe3_all fails IMPL:LL_NOT_ALLOCATED / HAL_CODE_IN_LL / LL_WAITS). Real "
    "line breaks only.",
    "Call mcp__forge_docs_mcp__validate_artifact with check swe3_all (register map + guideline + every allocated "
    "LL_RCC_ function defined) and fix what it reports; it must be PASS.",
    "Reply with the list of LL_RCC_ function names you declared.",
]
LL_FIX3_STEPS = [
    "read_file software/ll/stm32n6xx_ll_rcc.h (the access functions after the register defines). Never change the "
    "generated register defines or software/src/stm32n6xx_ll_rcc.c (generated compile unit).",
    *FIX3_STEPS[1:],
]
LL_UT_STEPS = [
    "read_file software/tests/unit/test_rcc.c (GENERATED harness: fake ll_rcc_regs, ut_reset_regs(), CHECK(id, cond), "
    "markers; never change it), software/ll/stm32n6xx_ll_rcc.h (the LL_RCC_ functions to test) and "
    "traceability/requirements_to_tests.csv (the UT ids per SWR).",
    "For EACH LL_RCC_ function group make ONE edit_file call on software/tests/unit/test_rcc.c with old_string exactly "
    "'{cases}' and new_string = ONE complete static void test function with its body, a blank line, then the marker "
    "again. Never add prototypes or #define lines. Follow this example exactly (adapt names, registers and UT ids; use "
    "ONLY LL_RCC_<REG>_OFFSET / _MSK defines that exist in software/ll/stm32n6xx_ll_rcc.h): ```{example}``` "
    "Enable/Disable and ForceReset/ReleaseReset cases check the named bit AND that a preset unrelated bit of the same "
    "register is preserved; IsReady/IsEnabled get a flag-set and a flag-clear case.",
    UT_STEPS[2], UT_STEPS[3], UT_STEPS[4],
]
LL_TARGET_STEPS = [
    "read_file software/ll/stm32n6xx_ll_rcc.h (the LL API and its exact names). " + PROVIDED,
    "Target tests on the Renode STM32N6 (Cortex-M55) model: write software/tests/target/test_rcc_target.c (RCC model sets "
    "each RCC_SR ready flag when its RCC_CR enable bit is set: Enable then a poll of at most 1000 iterations sees "
    "IsReady() == 1U; Disable clears the enable bit) and software/tests/target/test_rcc_target_timeout.c (RCC model "
    "never sets ready flags: after Enable, IsReady() stays 0U for 1000 polls). Each file: '#include "
    "\"stm32n6xx_ll_rcc.h\"', '#include \"forge_target_test.h\"', the line 'FORGE_MAILBOX_DEFINE;', then 'int "
    "main(void) { FORGE_TEST_BEGIN(); ... FORGE_TEST_END(); return 0; }' with checks 'TCHECK(<number>, <condition>);' "
    "on LL return values and ll_rcc_regs[LL_RCC_<REG>_OFFSET / 4U] bits. No printf, no stdlib, no ll_rcc_regs "
    "definition (the linker places it).",
    TARGET_STEPS[2], TARGET_STEPS[3],
]
LL_ROBOT_STEPS = [x.replace("software/hal/stm32n6xx_hal_rcc.h (exact HAL signatures)",
                            "software/ll/stm32n6xx_ll_rcc.h (exact LL names)")
                  .replace("'#include \"stm32n6xx_hal_rcc.h\"'", "'#include \"stm32n6xx_ll_rcc.h\"'")
                  .replace("conditions on HAL return values", "conditions on LL return values")
                  .replace("(e.g. CHECK_EXPR 'rc == HAL_ERROR with rc = HAL_RCC_...(...)' for 'shall return HAL_ERROR')",
                           "(e.g. CHECK_EXPR 'r == 1U with r = LL_RCC_..._IsReady()' for 'shall return 1U')")
                  for x in ROBOT_STEPS]
HAL_ON_PROVIDED_LL = ("The LL header software/ll/stm32n6xx_ll_rcc.h is PROVIDED read-only by an earlier, verified LL "
                      "work order (.forge-run/manifest.json 'provided'): never write or edit it; use only the LL_RCC_ "
                      "functions it already declares.")


def _layer() -> str:
    return LAYER["layer"]


def _t() -> tuple[str, str]:
    """(unit/spec id infix, developed SWC) of this work order."""
    return ("LL", "SWC_LL") if _layer() == "LL" else ("HAL", "SWC_HAL")


def trace_step(kind: str) -> list[str]:
    """Owner trace rules, only for work orders prepared with the owner trace profile (deterministically gated)."""
    if not TRACE["on"]:
        return []
    x, swc = _t()
    other = ("no SWC_LL (the delivered HAL accesses the registers through its handle; the HAL framework and CMSIS "
             "device headers are delivered dependencies, not components)" if STANDALONE["on"] else
             "the PROVIDED LL as SWC_LL (no allocation to it)" if _layer() == "HAL" else "no SWC_HAL")
    rules = {
        "swe2": "OWNER TRACE RULES (gate-checked, ARCH:* issues): in workproducts/SWE.2/architecture_static.puml the LL "
                "and the HAL are separate components, each exactly ONE element with the <<SWC>> stereotype - "
                f"'component \"RCC_{x}\\nstm32n6xx_{x.lower()}_rcc\" <<SWC>> as {swc}' (keep the module name "
                f"stm32n6xx_{x.lower()}_rcc in the label: the view check requires it) and {other}. Allocate EVERY SWR of "
                f"workproducts/SWE.1/software_requirements.md to {swc} with a note IN the diagram: 'note right of {swc}', "
                "'Allocated: SWR-001, SWR-002, ...', 'end note'. Label EVERY connection with a unique interface id, e.g. " +
                (f"'{swc} --> RCC : IF-01 register access'" if _layer() == "LL" or STANDALONE["on"] else
                 # CAPA-230: a HAL on the provided LL never connects to the register block itself
                 "'SWC_HAL --> SWC_LL : IF-01 LL_RCC_* calls' and 'SWC_LL --> RCC : IF-02 register access' (the HAL "
                 "never connects to the register block: it reaches the registers only through the LL)") +
                ". The gate generates "
                "workproducts/SWE.2/traceability/matrix_1_swr_to_architecture.csv.",
        "code": f"OWNER TRACE RULES: software units are the function groups of the SWE.2 allocation table (unit ids "
                f"SWU-{x}-01, SWU-{x}-02, ... in table order; one unit per group, e.g. HSI, HSE, ADC12, GPDMA1). Put a "
                "Doxygen block directly above EVERY function definition you write, in the same edit: '/**', ' * @brief "
                f"<one line>', ' * @unit SWU-{x}-01', ' * @spec USPEC-{x}-01-01', ' */' - number the spec items of a "
                f"unit USPEC-{x}-<unit nn>-01, -02, ... (one item per distinct behaviour: set, clear, query, wait, "
                "error). Static helper functions belong to the unit that calls them and get the same block.",
        "keep": "Keep every Doxygen /** ... @unit ... @spec ... */ block above its function when you edit code.",
        "swe3": "OWNER TRACE RULES (gate-checked, UNIT:*/CODE:* issues): the factory GENERATED "
                "workproducts/SWE.3/unit_specifications.md, one as-built PlantUML design per unit under "
                "workproducts/SWE.3/detailed_design/ and workproducts/SWE.3/misra_deviations.md from the code tags and "
                "tool results. Replace EVERY 'TODO' in unit_specifications.md (one edit_file per unit): each spec item gets "
                "the behaviour text and 'Traces: SWR-...'. You may refine the designs; the gate adds each design's "
                "USPEC citation itself. Do not rewrite these files from scratch. Resource budgets (flash/RAM/stack) "
                "and initial-state invariants ('While no ... has been called ...') are component-level: do NOT create "
                "units or functions for them and never edit "
                "software/src/stm32n6xx_ll_rcc.c (generated). Format reference: "
                f"for each unit '## SWU-{x}-nn: <name>', "
                f"'- SWC: {swc}', '- Functions: <exact C function names of the unit, incl. static helpers>', '- Design: "
                f"workproducts/SWE.3/detailed_design/SWU-{x}-nn.puml' and one line per spec item used in the code: "
                f"'- **USPEC-{x}-nn-mm** <the behaviour the unit shall implement> Traces: SWR-001, SWR-003' (only SWRs "
                f"allocated to {swc} in the architecture diagram; every allocated SWR is traced by at least one item). "
                "For EACH unit write_file workproducts/SWE.3/detailed_design/<unit id>.puml: a PlantUML activity "
                "diagram between @startuml and @enduml whose title contains the unit id and which names every function "
                "of the unit. Use forge-docs-mcp.validate_artifact with check=unit_plantuml on each diagram. Fix each "
                "rendering failure in its draft and recheck internally before returning PASS. The gate generates "
                "workproducts/SWE.3/unit_specifications/<unit>.reqif, runs Doxygen and "
                "writes workproducts/SWE.3/traceability/matrix_2 and matrix_3.",
        "ut": "OWNER TRACE RULES: directly above each test function put '/** @test UT-00n @verifies USPEC-...-.. */' "
              "with the UT id its CHECKs print and the unit specification items (workproducts/SWE.3/unit_"
              "specifications.md) it verifies. @verifies lists ONLY USPEC ids - never SWR-, SWU- or IF- ids (the gate "
              "rejects them as UNKNOWN_SPEC_REF). Every USPEC item must be verified by a passing test (UT:* issues).",
        "tt": "OWNER TRACE RULES: start each target test file with '/** @file <file name> @verifies IF-01 IF-02 */' "
              "naming the architecture interfaces (IF ids of workproducts/SWE.2/architecture_static.puml) it exercises.",
        "it": "OWNER TRACE RULES: directly above each integration test function put '/** @test IT-00n @verifies IF-01 "
              f"{swc} */' (interface ids and SWCs of workproducts/SWE.2/architecture_static.puml); the CHECK ids it "
              "prints start with that IT id. Every interface must be verified by a passing integration or target test "
              "(IT:* issues; matrix 5).",
        "vt": "OWNER TRACE RULES: every Robot test keeps its SWR tag; every SWR needs a passing test (VT:* issues; "
              "matrix 6).",
    }
    if kind == "it" and _layer() == "HAL" and UNIT_VERIFICATION["gtest"] and PROVIDED_API["api"]:
        rules[kind] += (
            " HOST RESULT PROTOCOL: every executed host check prints its id followed immediately by PASS or FAIL "
            "on its own line, for example 'IT-001-NOMINAL PASS' or 'IT-001-INVALID FAIL'. Inside the function tagged "
            "@test IT-001 use IT-001 or unique IT-001-<suffix> ids; IT-101 does not verify IT-001. Host C uses "
            "<stdio.h>; forge_target_test.h and TCHECK belong to the Renode target tests, not this host program. "
            "A CHECK(id, "
            "condition) helper evaluates condition once into ok, emits printf(\"%s %s\\n\", id, ok ? \"PASS\" : "
            "\"FAIL\"); and counts a failure when ok is false; main returns nonzero for any failure. Do not put "
            "CHECK, descriptions or an arrow before the id or between the id and its result. Keep descriptions on "
            "separate lines. Preserve every functional predicate and assertion, and print its evaluated result; "
            "never replace checks with fixed PASS text. The trace gate requires observed per-test results as well "
            "as the host process exit code.")
    return [rules[kind]]


def triage_prompt(k: int) -> str:
    """ADR-0008 L12: the upstream owner judges routed defects in a small, edit-free step before any fix."""
    steps = [f"Call use_skill with skill_name swe{k}-author.",
             f"This step only TRIAGES defects routed to SWE.{k}; use at most 8 tool calls and do NOT write or edit any "
             "file (a later step fixes accepted defects).",
             f"glob .forge-run/defects/DEF-*.json and read every defect with target_phase SWE.{k} and status IN_FIX.",
             f"read_file {TRIAGE_READ[k].replace('software/hal/stm32n6xx_hal_rcc.h', 'software/ll/stm32n6xx_ll_rcc.h') if _layer() == 'LL' else TRIAGE_READ[k]}.",
             "For each defect: if the requirement AS WRITTEN demands what the defect asks and your phase's work product "
             "does not provide it, ACCEPT it (do nothing). Otherwise - the requirement does not demand it, contradicts "
             "it, or the downstream test calls something the requirement never asked for - call "
             "mcp__forge_evidence_mcp__reject_defect with defect_id and a reason that quotes the requirement.",
             'Finish with ONLY this JSON: {"status":"PASS","artifacts":[],"issues":["DEF-nnn ACCEPTED|REJECTED"],'
             '"next_action":"next"}']
    return " ".join(f"{i}) {s}" for i, s in enumerate(steps, 1))


def fix3_author_prompt() -> str:
    """SWE.3 fix step (rework entry): make the code compile on both profiles and pass the deterministic checks."""
    if BROWNFIELD["mode"]:  # feature 008: work products first; delivered code only for an IN_FIX CODE defect
        steps = ["Call use_skill with skill_name swe3-author.", READ, small(), delivered_note(), FIX.format(p="SWE.3"),
                 FIX_DEFECTS.format(p="SWE.3")] + brownfield_fix3_steps() + [REPLY]
        return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.3", steps), 1))
    steps = ["Call use_skill with skill_name swe3-author.", READ, small(), FIX.format(p="SWE.3"),
             FIX_DEFECTS.format(p="SWE.3")] + (LL_FIX3_STEPS if _layer() == "LL" else FIX3_STEPS) + \
        ([hal_on_provided_ll()] if _layer() == "HAL" and not STANDALONE["on"] else []) + trace_step("keep") + [REPLY]
    return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.3", steps), 1))


def ll_author_prompt() -> str:
    """SWE.3 step 1 (fresh, small context): LL access functions on the generated register map; HAL comes next."""
    from ..inspection.regmap import FUNCTIONS_MARKER

    steps = ["Call use_skill with skill_name swe3-author.", READ, small()] + \
        [x.replace("{marker}", FUNCTIONS_MARKER) for x in (LL_LL_STEPS if _layer() == "LL" else LL_STEPS)] + \
        (trace_step("code") + [CONTRACT_SWE3] if _layer() == "LL" else []) + [REENTRY] + [REPLY]
    return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.3", steps), 1))


def hal_author_prompt() -> str:
    """SWE.3 step 2 (fresh context): HAL header/source built incrementally in small edits against the LL header."""
    steps = ["Call use_skill with skill_name swe3-author.", READ, small()] + \
        [x.replace("{marker}", HAL_MARKER).replace("{hmarker}", HAL_H_MARKER).replace("{hal_example}", HAL_EXAMPLE)
         for x in HAL_STEPS] + ([hal_on_provided_ll()] if _layer() == "HAL" and not STANDALONE["on"] else []) + \
        trace_step("code") + \
        [CONTRACT_SWE3, REENTRY] + \
        [REPLY]
    return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps("SWE.3", steps), 1))


# owner decision 2026-10-19 (option B): the independent EASA oracle reads this contract, never the code
CONTRACT_SWE1 = (
    "write_file workproducts/SWE.1/register_effects.json (machine-readable register contract of your requirements; an "
    "independent oracle tests the code against it): {{\"schema\":\"forge-c/register-effects/1\",\"effects\":[...]}} "
    "with one entry per tested case of EVERY requirement that sets or clears a register bit - one entry per bit and "
    "per oscillator/peripheral/function (HSI enable and HSE enable are two entries), e.g. {example}. 'register' and "
    "'field' are the RM0486 names your requirement text uses; op is set, clear or no_write (no_write WITH "
    "register/field: the call does not write that register; WITHOUT them: no register access at all).{extra} Every "
    "case id is unique UPPER_CASE. Never add an entry the requirement text does not state.")
CONTRACT_SWE1_HAL = (
    " Oscillator enable: \"ready\":\"RCC_SR.<FLAG>RDY\" and status HAL_OK; ready timeout: op clear (the driver "
    "clears the enable bit it set), \"ready\":\"never\", status HAL_TIMEOUT; invalid parameter: one entry per invalid "
    "value (NULL pointer, unknown selector, timeout 0, timeout above HAL_RCC_TIMEOUT_VALUE) with op no_write and status "
    "HAL_ERROR (no register/field); reset (assert then release): op clear on the reset bit with status HAL_OK.")
CONTRACT_SWE1_LL = " LL functions return nothing: no status and no ready; reset assert is set, release is clear."
CONTRACT_SWE2 = (
    "write_file workproducts/SWE.2/api_calls.json: {{\"schema\":\"forge-c/api-calls/1\",\"calls\":{{\"<case>\":"
    "{{\"function\":\"<function>\",\"args\":[...]}}}}}} with one entry per case of "
    "workproducts/SWE.1/register_effects.json: function = one your allocation table allocates to that case's SWR; args "
    "= C argument expressions using only the interface types and constants you define in Interfaces{example} - no "
    "function calls, no ';'. SWE.3 must implement the interface so that these calls compile.")
CONTRACT_SWE3 = ("Implement the interface exactly as workproducts/SWE.2/api_calls.json calls it (names, types, "
                 "constants): the gate compiles those calls against your header.")


def contract_step(phase: str) -> list[str]:
    if (ASSESSMENT["manifest"] or {}).get("vendor_code_recovery"):
        return []
    hal = _layer() != "LL"
    if phase == "SWE.1":
        ex = ('{\"case\":\"HSE_ENABLE\",\"swr\":\"SWR-002\",\"register\":\"RCC_CR\",\"field\":\"HSEON\",'
              '\"op\":\"set\",\"ready\":\"RCC_SR.HSERDY\",\"status\":\"HAL_OK\"}' if hal else
              '{\"case\":\"HSI_ENABLE\",\"swr\":\"SWR-001\",\"register\":\"RCC_CR\",\"field\":\"HSION\",'
              '\"op\":\"set\"}')
        extra = CONTRACT_SWE1_HAL if hal else CONTRACT_SWE1_LL
        if (ASSESSMENT["manifest"] or {}).get("purpose") in ("ASPICE_ONLY", "QM"):
            if not hal:
                extra = (" Function return types and values come from the requirements: queries return the specified "
                         "value, not void. Do not add HAL status or ready contract fields to an LL case. Reset assert "
                         "is set and release is clear.")
                pr = PERIPHERAL["profile"]
                if pr and pr["id"] != "rcc":
                    extra += " " + (pr.get("prompt") or {}).get("swe1_effect_rule", "")
            extra += (" Include every read/query requirement too. For a call that preserves the queried register, "
                      "use op no_write WITH the exact named register and field; that case checks preservation of "
                      "register state. A calculation or update call can write and then read the same register: "
                      "declare its actual write effects, never assert no_write on a register that call changes. "
                      "Specify returned data and verify it in the separate requirement-based tests. Each case "
                      "must name a register/field present in its own SWR text.")
        return [CONTRACT_SWE1.format(example=ex, extra=extra)]
    if phase == "SWE.2":
        ex = (', e.g. \"&(const hal_rcc_osc_config_t){ .oscillator = HAL_RCC_OSC_HSE }\" and \"{timeout}\" where '
              'the caller passes the timeout; invalid cases pass the invalid value (NULL, 0U, HAL_RCC_TIMEOUT_VALUE + 1U, '
              'an unknown selector)' if hal else
              # CAPA-230: delivered CMSIS LL functions take the instance first, then their values as delivered
              ' (each delivered LL function takes the instance {i} first, then its value arguments as delivered, e.g. '
              '["{i}"] for a query and ["{i}", "<a constant of the delivered LL header>"] for a setter)'.format(
                  i=cmsis_instance()[0]) if BROWNFIELD["mode"] and BROWNFIELD.get("style") == "cmsis" else
              ' (LL functions take no arguments: args [])')
        return [CONTRACT_SWE2.format(example=ex)]
    if phase == "SWE.3":
        return [CONTRACT_SWE3]
    return []


# ---- feature 008: brownfield (delivered existing code) -------------------------------------------------------------
TRACE_MAP = "workproducts/SWE.3/code_trace_map.json"


def delivered_note() -> str:
    mode = BROWNFIELD["mode"]
    rule = ("FROZEN: never write or edit any delivered file (the policy refuses it); describe and verify the code exactly "
            "as delivered" if mode == "FROZEN" else
            "FIX_ALLOWED: a delivered file may change ONLY to fix a CODE defect that is IN_FIX for that file, with the "
            "smallest change; everything else is described and verified as delivered")
    return ("DELIVERED CODE (brownfield work order): the driver code under software/ (see .forge-run/manifest.json "
            f"'delivery' and 'delivered') existed before this work order. {rule}. If the delivered code disagrees with "
            "a requirement, that is a CODE defect against the delivered code (report it with evidence; in FROZEN mode it "
            "goes to the owner), never a reason to weaken a requirement or a test.")


BROWNFIELD_SWE2 = (
    "The code is DELIVERED and already exists: read the delivered files listed in .forge-run/manifest.json 'delivered' "
    "(role delivered_code) and describe the architecture the delivered code ACTUALLY has (components, register access, "
    "the functions it defines) - never a design it does not have. In the requirement allocation table and in "
    "workproducts/SWE.2/api_calls.json use the delivered function names exactly. If NO delivered function implements a "
    "requirement case, set that case's api_calls function to \"NONE\" (args []) and write 'NONE (no delivered code)' in "
    "its allocation row: the gate reports it as a NO_CODE finding for the owner. Add a section '## Delivered functions "
    "without requirement' listing every delivered scope function that no requirement needs (or 'none').")
VENDOR_SWE2_CASES = (
    "Read the recovered requirement attributes and their cited document excerpts using read_file offsets. Allocate "
    "the functional requirements to their actual vendor operations. Write workproducts/SWE.2/vendor_conformance_cases.json "
    "with schema forge-c/vendor-conformance-cases/1 and a cases array. Each case contains id, requirement (SWR id), "
    "operation (exact API), source (input_id, locator, verbatim quote), configuration (applicable device and mode), "
    "args (instance and scalar as C literals), register (RM register), mask and expected (integers). The observer "
    "qualifies LL_TIM_SetCounter on TIM2 under RM0486 Rev 4 section 54.5.12 in configuration 'TIM2 UIFREMAP=0 DITHEN=0' "
    "with register TIM_CNT and mask 4294967295. Select a high-bit test input and derive the expected full counter "
    "value from the applicable passage. This is one verified case, with other operations outside this observer's "
    "qualified coverage. Carry unresolved conflicts as DOCUMENT_CONFLICT and uncertain evidence as SOURCE_UNCERTAIN "
    "in the architecture with the cited sources and affected operations.")
VENDOR_SWE2_REVIEW = (
    "Independently check workproducts/SWE.2/vendor_conformance_cases.json against the frozen SWE.1 requirement and "
    "the cited applicable datasheet or reference manual. Use the document section files from inputs/index.md. Confirm the "
    "case configuration, mask and expected value using the document and the case inputs. Cite the case and the "
    "document passage. Mark contradictory or inconclusive source evidence as an input gap. The vendor implementation "
    "and the test bench do not define the expected value.")
# CAPA-242 (SPI LL L41E-G: every SWE.2 author request refused CAPABILITY_LIMIT at ~115k input tokens): the manifest
# without its resume identity, and the delivered code by line ranges from the factory's API index.
BROWNFIELD_SWE2_BRIEF = (
    "read_file .forge-run/delivery/swe2-brief.json: it is .forge-run/manifest.json without the resume identity (the "
    "same scope, delivery and delivered entries); read it instead of the manifest. The delivered files are large: "
    "read_file .forge-run/delivery/api-index.md, which lists every in-scope delivered function with its signature and "
    "the line range of its comment and body, and read delivered code only with read_file offset/limit on those ranges "
    "(each range once); never read a whole delivered file.")
# CAPA-243 (SPI HAL L46: 2 of 3 SWE.2 author cycles refused CAPABILITY_LIMIT at ~115k input tokens after reading the
# whole provided ST LL header): the provided LL through the factory's index (brownfield/api_index.write_provided).
PROVIDED_LL_INDEX = (
    "the PROVIDED LL software/ll/stm32n6xx_ll_rcc.h (frozen) through its index: read_file .forge-run/provided-ll-api.md "
    "(its constant groups and every LL function with signature and line range), then read the header only with "
    "read_file offset/limit on the ranges you need (each range once; never the whole header)")
BROWNFIELD_SWE3 = [
    "read_file workproducts/SWE.3/delivered_code_facts.json (deterministic facts of the delivered scope functions: "
    "file, line, kind, register effects) and workproducts/SWE.3/code_trace_map.seed.json.",
    "Call mcp__forge_analysis_mcp__cppcheck and mcp__forge_analysis_mcp__clang_analyze, then "
    "mcp__forge_build_mcp__measure_elf and mcp__forge_build_mcp__stack_usage with profile target-cm55-gcc. Do NOT fix "
    "findings in the delivered code: report them as the tools gave them.",
    "write_file workproducts/SWE.3/detailed_design.md: '# Detailed design'; a table | Function | Purpose | "
    "Registers/bits (RM0486 page) | SWR IDs | with one row per delivered scope function, describing what the delivered "
    "code DOES (from its source and delivered_code_facts.json); '## Static analysis and MISRA (subset)' with the "
    "cppcheck and clang results exactly as reported (MISRA compliance is not claimed); '## Resource usage' with the "
    "measured values next to the architecture budgets; '## Deviations of the delivered code' listing every place where "
    "the delivered code does not do what an allocated requirement states (or 'none').",
    "UNIT SPECIFICATIONS (gate-checked, UNIT:*/CODE:* issues): write_file workproducts/SWE.3/unit_specifications.md - "
    "the software units are the function groups of the SWE.2 allocation table (one unit per group, e.g. HSI, HSE, "
    "GPDMA1, ADC12; unit ids SWU-{x}-01, SWU-{x}-02, ... in table order). For each unit: '## SWU-{x}-nn: <name>', "
    "'- SWC: {swc}', '- Functions: <exact delivered C function names of the unit>', '- Design: "
    "workproducts/SWE.3/detailed_design/SWU-{x}-nn.puml', then one line per behaviour of the delivered functions: "
    "'- **USPEC-{x}-nn-mm** <the behaviour the unit shall implement> Traces: SWR-001, SWR-003' (only SWRs allocated to "
    "{swc}; every allocated SWR traced by at least one item; resource budgets and initial-state invariants are "
    "component-level, not units). For EACH unit write_file workproducts/SWE.3/detailed_design/<unit id>.puml: a "
    "PlantUML activity diagram between @startuml and @enduml whose title contains the unit id and which names every "
    "function of the unit. Validate each diagram with forge-docs-mcp.validate_artifact check=unit_plantuml. "
    "Keep any failed draft, repair its reported syntax and rerun the check internally before returning PASS.",
    "CODE TRACE MAP (the delivered code has no trace tags and must not be edited): write_file " + TRACE_MAP + " - "
    "the seed with every row's 'unit' and 'uspecs' filled: {\"schema\":\"forge-c/code-trace-map/0.1\",\"rows\":"
    "[{\"function\":\"<name>\",\"file\":\"<path>\",\"sha256\":\"<as in the seed>\",\"unit\":\"SWU-{x}-01\","
    "\"uspecs\":[\"USPEC-{x}-01-01\"]}, ...]}. Keep file and sha256 exactly as in the seed; every delivered scope "
    "function appears once and every USPEC item is mapped to at least one delivered function. A function that several "
    "units use (e.g. one bus clock function for two peripherals) lists all of them: \"unit\":[\"SWU-{x}-03\","
    "\"SWU-{x}-04\"] with the USPEC items of each.",
    "Do not call freeze_baseline: when you reply PASS the deterministic gate freezes the SWE.3 baseline."]


INSPECT_DELIVERED = (
    "DELIVERED CODE (brownfield): the code under software/ existed before this work order and is judged, not authored, "
    "here. Judge this phase's work products against the requirements AND against the delivered code (a work product "
    "that describes behaviour the code does not have FAILS). A defect in the delivered code itself is reported with "
    "mcp__forge_evidence_mcp__report_defect kind CODE (it goes to the owner in FROZEN mode); it is not a finding "
    "against a work product that describes the code correctly.")


def brownfield_swe3_steps() -> list[str]:
    x, swc = _t()
    fix = [FIX_DEFECTS.format(p="SWE.3") + " For each such CODE defect against the delivered code, change the "
           "delivered file with the smallest edit inside the scope functions that makes it meet the quoted "
           "requirement, then compile with mcp__forge_build_mcp__compile (profiles target-cm55-gcc and host-clang); "
           "describe the correction in detailed_design.md '## Corrections of the delivered code'."] \
        if BROWNFIELD["mode"] == "FIX_ALLOWED" else []
    return fix + [s.replace("{x}", x).replace("{swc}", swc) for s in BROWNFIELD_SWE3]


def brownfield_fix3_steps() -> list[str]:
    if BROWNFIELD["mode"] == "FIX_ALLOWED":
        return ["Fix the SWE.3 work products (detailed design, unit specifications, " + TRACE_MAP + ") for every "
                "finding. For each CODE defect IN_FIX (glob .forge-run/defects/DEF-*.json), change the delivered file "
                "it names with the smallest edit that makes the code meet the quoted requirement, then call "
                "mcp__forge_build_mcp__compile with profile target-cm55-gcc and host-clang. Change only lines inside "
                "the delivered scope functions; keep the trace map rows (the delivered fingerprints stay valid). Never "
                "change a delivered file without an IN_FIX CODE defect, and never add a new source file.",
                "Reply PASS when the work products are fixed and both compiles PASS."]
    return ["Fix ONLY the SWE.3 work products (workproducts/SWE.3/detailed_design.md, unit_specifications.md, the "
            "unit designs and " + TRACE_MAP + ") for every finding of the newest inspection or gate entry. The "
            "delivered code is FROZEN: never write or edit software/ (a problem in the delivered code is a CODE defect "
            "for the owner, never a code change).", "Reply PASS when every work-product finding is fixed."]


ASSESSMENT = {"manifest": None}


def complete_scope_sections(keys: list[str]) -> list[str]:
    manifest = ASSESSMENT["manifest"] or {}
    if manifest.get("purpose") not in ("ASPICE_ONLY", "QM"):
        return keys
    from ..lrtx.obligations import scope_sections
    from ..peripheral import load

    pr = PERIPHERAL["profile"] or load("rcc")  # Existing RCC work orders omit the default peripheral key.
    selected = scope_sections(manifest.get("scope", []), pr["rm"]["doc"], keys)
    missing = [key for key in selected if key not in SECTIONS]
    if missing and manifest.get("purpose") == "ASPICE_ONLY":
        raise ValueError("WORKFLOW_SCOPE_SECTION_MISSING:" + ",".join(missing))
    return selected


def assessment_scope_note() -> str:
    manifest = ASSESSMENT["manifest"] or {}
    if manifest.get("purpose") not in ("ASPICE_ONLY", "QM"):
        return ""
    note = ("The full work-order scope in .forge-run/manifest.json is authoritative. Catalog seed sections and "
            "example requirement counts do not narrow it. Account for every requested source section and field; "
            "record justified exclusions against the actual out-of-scope text, never an omitted catalog entry. "
            "Missing coverage is a finding, not a completed reduced product. ")
    if manifest.get("vendor_code_recovery"):
        return note + ("Use the applicable datasheet and reference manual for documented behavior and the vendor code "
                       "for observed API behavior outside their coverage. Treat the work-order targets and all benches "
                       "as verification context. Record the estimated static RAM footprint in SWE.2.")
    if "semantic_required_operations" in manifest:
        note += ("semantic_required_operations lists source-bound engine capability preflight forms. Preserve "
                 "that frozen catalog; it does not allocate additional driver APIs or query requirements. "
                 "Derive required behavior from the literal work-order scope and its declared layer, including "
                 "every requested read/query. Do not invent getter functions from the preflight catalog. ")
    from ..simulation_performance import FIELD, validate

    if FIELD in manifest:
        perf = validate(manifest[FIELD])
        return note + (f"Use the explicit simulation_performance allocation: at most {perf['instructions_per_call']} "
                       f"executed target instructions and {perf['microseconds_per_call']} microseconds of virtual "
                       f"time per measured API call at {perf['performance_mips']} MIPS. State the measured scenario "
                       "inputs; this is not a bound for unmeasured timeout paths or physical hardware WCET. "
                       "SWE.6 must run the declared instrumented target test and Simulation Performance Should Meet "
                       "Budget. Independent instruction/time records must cover every scoped API; missing or "
                       "over-budget measurements fail. Preserve the separate functional timeout tests.")
    return note + ("CPU/timing limits must come from an explicit work-order allocation; never invent a target cycle "
                   "bound or substitute a host watchdog. Record a missing allocation as an unresolved input gap; "
                   "do not claim its verification passed.")


def native_swe3_timing_note() -> str:
    """Explain the existing factory-owned measurement only for an explicitly budgeted provided-CMSIS HAL."""
    from ..simulation_performance import FIELD, validate

    manifest = ASSESSMENT["manifest"] or {}
    if not (_layer() == "HAL" and PROVIDED_API["api"] and manifest.get("provided")
            and (manifest.get("provided_build") or {}).get("style") == "cmsis" and FIELD in manifest):
        return ""
    validate(manifest[FIELD])
    return ("SWE.3 FACTORY TIMING GATE: after this author reply, the deterministic factory author gate runs "
            "static_timing.gate before it honors the author status. It computes the bound and, for paths needing "
            "measurement, attempts the pinned Renode measurement on the frozen SWE.2 api_calls.json cases. "
            "The factory generates or refreshes workproducts/SWE.3/static_timing_bound.json and the timing "
            "section of detailed_design.md. A separate author timing MCP operation is not required. Complete "
            "your assigned source, design and current call-contract obligations first; when those author outputs "
            "are complete, truthfully reply PASS for that author work instead of self-BLOCKED solely because no "
            "timing tool is exposed. The independent gate can still reject missing, unbounded or over-budget "
            "timing; author PASS does not mean SWE.3 inspection or full software verification passed. Never "
            "fabricate measurements, edit the factory timing record, or claim a measurement ran before its "
            "record exists. Cite only the actual measured cases, arguments and conditions; do not infer coverage "
            "for other input lengths, timeout paths or hardware WCET. SWE.6 still performs its separate "
            "requirement verification and instrumented performance test.")


def provided_code_ownership_note(phase: str) -> str:
    if not (PROVIDED_CODE_HANDOFF["enabled"] and phase in ("SWE.1", "SWE.2", "SWE.3")
            and _layer() == "HAL" and UNIT_VERIFICATION["gtest"]
            and PROVIDED_API["api"] and not BROWNFIELD["mode"]):
        return ""
    return ("PROVIDED LL CODE OWNERSHIP: the versioned provided-input correction policy permits a linked, "
            "workspace-only correction of the supplied software/ll header in SWE.3. If its implementation "
            "contradicts a declared SWR, report kind CODE with that exact requirement quote and the supplied "
            "header file:line as evidence. In SWE.1/SWE.2 keep the header unchanged: this pending CODE is "
            "deferred to its normal SWE.3 owner, not a forward upstream loop. Complete and independently "
            "review your own requirements/architecture honestly; a pending CODE finding does not excuse "
            "incorrect architecture or imply any phase PASS. Normal SWE.3 entry claims the pending record "
            "IN_FIX; preserve its original snapshot and public LL API, and produce the linked diff, reasons "
            "and required human-review record. Do not edit vendor inputs or bypass the provided LL through "
            "LL_WriteReg/LL_ReadReg or raw register access. Later real tests and independent inspection must "
            "verify the correction; INPUT remains appropriate for genuinely missing or wrong approved inputs.")


def hal_on_provided_ll() -> str:
    if not provided_code_ownership_note("SWE.3"):
        return HAL_ON_PROVIDED_LL
    return HAL_ON_PROVIDED_LL.replace("never write or edit it", "keep it unchanged except for a normal linked "
                                    "IN_FIX CODE correction in this SWE.3 workspace") + " " + \
        FIX_DEFECTS.format(p="SWE.3") + " " + provided_code_ownership_note("SWE.3")


def author_prompt(phase: str) -> str:
    n = phase[-1]
    pr = PERIPHERAL["profile"]  # feature 009 (i001): the work order's key RM sections (RCC: 14.10.1/2/79/64)
    keys = pr["rm"]["key_sections"] if pr else ["14.10.1", "14.10.2", "14.10.79", "14.10.64"]
    keys = complete_scope_sections(keys)
    fills = {"s1": sec(*keys)}
    # F015: an ST HAL's verification steps (SWE.4-6) are those proven on ST's delivered LL (the CMSIS host/target
    # forms); its requirements and architecture (SWE.1/2) keep the HAL steps (status, failure responses, handle API)
    table = LL_AUTHOR_STEPS if _layer() == "LL" or (STANDALONE["on"] and phase in ("SWE.4", "SWE.5", "SWE.6")) \
        else AUTHOR_STEPS
    body = [x.format(**fills) if "{s" in x else x for x in table[phase]]
    scope_note = assessment_scope_note()
    if phase == "SWE.4" and provided_ll_unit_note():
        scope_note += (" " if scope_note else "") + provided_ll_unit_note()
    if phase == "SWE.4" and unit_target_timing_note():
        scope_note += (" " if scope_note else "") + unit_target_timing_note()
    if phase == "SWE.4" and unit_target_wwdg_timing_note():
        scope_note += (" " if scope_note else "") + unit_target_wwdg_timing_note()
    if phase == "SWE.4" and unit_target_observation_note():
        scope_note += (" " if scope_note else "") + unit_target_observation_note()
    if phase == "SWE.4" and ll_call_arguments_note():
        scope_note += (" " if scope_note else "") + ll_call_arguments_note()
    timing_note = native_swe3_timing_note() if phase == "SWE.3" else ""
    if timing_note:
        scope_note += (" " if scope_note else "") + timing_note
    if provided_code_ownership_note(phase):
        scope_note += (" " if scope_note else "") + provided_code_ownership_note(phase)
    if scope_note and phase == "SWE.1":
        body = [x.replace("then 12-26 requirements", "then enough atomic requirements to cover the full scope")
                .replace("then 8-15 requirements", "then enough atomic requirements to cover the full scope")
                .replace("RCC_AHB1ENR and RCC_AHB1RSTR section files",
                         "in-scope clock-enable and reset register section files" if not pr or pr["id"] == "rcc"
                         else "RCC_AHB1ENR and RCC_AHB1RSTR section files")
                for x in body]
    if BROWNFIELD["mode"] and phase == "SWE.3":  # feature 008: describe the delivered code, never write it
        body = brownfield_swe3_steps()
    elif BROWNFIELD["mode"] and phase == "SWE.2":
        if (ASSESSMENT.get("manifest") or {}).get("vendor_code_recovery"):
            body = [
                "Read the frozen SWE.1 requirements and requirement_attributes.json. Use inputs/index.md to find the "
                "manual sections cited by the relevant requirements. Describe the actual delivered components, "
                "their interfaces, dependencies and register access. Capture timing, failures, concurrency, and an "
                "estimated memory and stack footprint. Map each SWR to its actual delivered APIs. Document unresolved "
                "engineering decisions and delivered functions without requirements.",
                "Write workproducts/SWE.2/software_architecture.md and the corresponding component and sequence views "
                "in architecture_static.puml and architecture_dynamic.puml under workproducts/SWE.2. Use the applicable "
                "hardware register names and names of delivered operations. Validate the work products using "
                "mcp__forge_docs_mcp__validate_artifact.",
                VENDOR_SWE2_CASES,
                "Reply PASS when the work products are ready for the deterministic gate.",
            ]
        else:
            body = body[:1] + [BROWNFIELD_SWE2] + body[1:]
    if BROWNFIELD["mode"] and phase != "SWE.1":
        body = [delivered_note()] + body
    if _layer() == "HAL" and phase == "SWE.2" and STANDALONE["on"]:  # F015: ST's HAL on the registers, no LL
        body = [x.replace("Components (LL header-only stm32n6xx_ll_rcc.h, HAL stm32n6xx_hal_rcc.c/.h)",
                          "Components (the delivered HAL stm32n6xx_hal_rcc.c/.h and its extension, FROZEN; the HAL "
                          "framework headers stm32n6xx_hal.h, stm32n6xx_hal_def.h, stm32n6xx_hal_conf.h and the CMSIS "
                          "device header are delivered dependencies)") for x in body]
    elif _layer() == "HAL" and phase == "SWE.2":  # ADR-0009: the HAL is designed on the PROVIDED, frozen LL
        ll = (PROVIDED_LL_INDEX if PROVIDED_API["api"] else  # CAPA-243: a provided ST LL header is large
              "software/ll/stm32n6xx_ll_rcc.h (PROVIDED LL, frozen)")
        body = [x.replace("Read workproducts/SWE.1/software_requirements.md and",
                          f"Read workproducts/SWE.1/software_requirements.md, {ll} and")
                 .replace("Components (LL header-only stm32n6xx_ll_rcc.h, HAL stm32n6xx_hal_rcc.c/.h)",
                          "Components (PROVIDED LL header-only stm32n6xx_ll_rcc.h from the verified LL work order - the "
                          "HAL calls only the LL_RCC_ functions it declares; HAL stm32n6xx_hal_rcc.c/.h)")
                 .replace("and a Register table with one row per register/bit used:",  # CAPA-230
                          "and a Register table with one row per register/bit the HAL reaches through the LL functions "
                          "it calls:")
                 for x in body]
    manifest = [] if phase in ("SWE.3", "SWE.4") else ["read_file .forge-run/manifest.json."]  # saves turn budget
    if BROWNFIELD["mode"] and phase == "SWE.2":  # CAPA-242: the native author's context stays under its bound
        manifest = [BROWNFIELD_SWE2_BRIEF]
    extra = [FIX_DEFECTS.format(p=phase)] if phase in ("SWE.1", "SWE.2") else \
        [DEFECT_RULE] if phase in ("SWE.4", "SWE.5", "SWE.6") else []
    tr = {"SWE.2": "swe2", "SWE.3": "swe3", "SWE.4": "ut", "SWE.5": "it", "SWE.6": "vt"}.get(phase)
    if BROWNFIELD["mode"] and phase == "SWE.3":
        tr = None  # the brownfield SWE.3 steps carry their own unit/trace rules (no generated scaffold, no code tags)
    if tr and trace_step(tr):  # owner trace rules go before the final 'gate freezes the baseline' step
        body = body[:-1] + trace_step(tr) + body[-1:]
    if contract_step(phase):  # owner decision 2026-10-19 (B), also before the final step
        body = body[:-1] + contract_step(phase) + body[-1:]
    if UNIT_VERIFICATION["gtest"] and phase in NEGATIVE_RULES:  # owner 2026-11-03: negative paths and corner cases
        body = body[:-1] + [NEGATIVE_RULES[phase]] + body[-1:]
    steps = [f"Call use_skill with skill_name swe{n}-author.", READ] + ([scope_note] if scope_note else []) + manifest + [FIX.format(p=phase)] + extra + body \
        + [REPLY]
    if (phase == "SWE.6" and _layer() == "HAL" and TRACE["on"] and UNIT_VERIFICATION["gtest"]
            and PROVIDED_API["api"] and not BROWNFIELD["mode"]):
        # Keep the exact legacy graph in every other scope. Evidence first is an ordering clarification of
        # the existing FIRST instruction; all deterministic gates, budgets and defect/report rules remain.
        steps = [f"Call use_skill with skill_name swe{n}-author.", READ, body[0], PROVIDED_HAL_SWE6_PLAN] + \
            ([scope_note] if scope_note else []) + manifest + [FIX.format(p=phase)] + extra + body[1:] + [REPLY]
    return " ".join(f"{i}) {s}" for i, s in enumerate(_rework_steps(phase, steps), 1))


def inspector_prompt(phase: str, checklist: dict | None = None) -> str:
    n = phase[-1]
    checks = (checklist or load_checklist(phase, brownfield=bool(BROWNFIELD["mode"])))["checks"]  # OD-2026-10-20-02
    items = "; ".join(f"{c['id']}: {c['criterion'][:70]}" for c in checks)
    cite = phase == "SWE.2"  # CAPA-231: a SWE.2 PASS cites the baseline file and section examined
    example = "; ".join(f"{c['id']}=PASS" + ("[workproducts/SWE.2/software_architecture.md#Interfaces]" if cite else "")
                        for c in checks[:2])
    steps = [f"Call use_skill with skill_name swe{n}-inspector.",
             f"glob configuration/baselines/{phase}/BL-*.json and read the newest one: note its baseline_id and files.",
             "read_file each listed workproduct (use offset/limit for long files). Never edit any file. Use the active "
             "role policy's tool-call allowance, reserving calls to submit the complete inspection: read the evidence "
             "each item needs first, one read per file, never the same file twice. Reuse recorded "
             "analyzer/validator results: items with a deterministic_check are recomputed automatically; their reports "
             "are in verification/static/ and inspection/<phase>/deterministic/. An empty grep or glob result is no "
             "evidence that text is absent: read_file the file. Call check_inspection after examining the required "
             "evidence. A FAIL states a defect you found in the evidence; never FAIL or PASS an item on evidence you "
             "did not examine: give it ID=FAIL:NOT_EXAMINED:<file or section not examined> (the factory records an "
             "INCOMPLETE inspection and re-inspects; it is no finding for the author).",
             f"read_file .forge-run/checklists/{phase}.json once (the full checklist; it is NOT elsewhere, do not "
             f"search for it). Judge each checklist item: {items}.",
             *([INSPECT_DEFECT] if phase != "SWE.1" else [OWNER_SCOPE_NOTE]),
             *([provided_code_ownership_note(phase)] if provided_code_ownership_note(phase) else []),
             *([INSPECT_DELIVERED] if BROWNFIELD["mode"] and phase != "SWE.1" else []),
             *([VENDOR_SWE2_REVIEW]
               if phase == "SWE.2" and (ASSESSMENT.get("manifest") or {}).get("vendor_code_recovery") else []),
             *([REGISTER_BLOCK_NOTE] if phase in ("SWE.2", "SWE.3") else []),
             *([GATE_DECLARED_CHECK.format(p=phase)] if phase in ("SWE.4", "SWE.5", "SWE.6") else []),
             *([WORK_ORDER_SCOPE_NOTE] if phase in ("SWE.4", "SWE.5", "SWE.6") else []),
             *([PROVIDED_CHANGES_NOTE] if UNIT_VERIFICATION["gtest"] and phase in ("SWE.3", "SWE.4", "SWE.5", "SWE.6")
               else []),
             f"Call mcp__forge_evidence_mcp__check_inspection with phase {phase}, baseline_id <id>, and verdicts as ONE plain "
             f"string covering EVERY item, e.g. \"{example}; ...\" and for a failed item ID=FAIL:<short finding>. "
             "Items decided by deterministic tools are recomputed automatically." +
             (" Every PASS of an item the tools do not decide names in [...] the baseline file(s), each with the "
              "section you examined for it (file#section, comma separated); a PASS without them is not recorded."
              if cite else ""),
             'Finish with ONLY JSON: {"status":"PASS" or "REWORK","artifacts":["inspection/' + phase +
             '/<INS id>.json"],"issues":["<item id: finding>"],"next_action":"next" or "rework"}']
    if phase == "SWE.1" and assessment_scope_note():
        steps.insert(1, assessment_scope_note())
    return " ".join(f"{i}) {s}" for i, s in enumerate(steps, 1))


# ---- feature 009: prompts for a peripheral other than RCC -----------------------------------------------------------
PERIPHERAL = {"profile": None}  # set by the builder: the work order's peripheral profile (None or RCC: unchanged)


def peripheralize(text: str) -> str:
    """The RCC prompt with the work order's peripheral: RCC domain fragments are replaced by the profile's prompt texts,
    then RCC identifiers by the profile's names. RCC (or no profile) returns the text unchanged."""
    from ..layer import hal_waits_of

    pr = PERIPHERAL["profile"]
    if not pr or pr["id"] == "rcc":
        return text
    t = dict(pr.get("prompt") or {})
    if STANDALONE["on"]:  # F015: ST's classic HAL API texts replace the factory HAL texts of the profile
        t.update(pr.get("prompt_st_hal") or {})
    swe1 = LL_AUTHOR_STEPS["SWE.1"][1]
    cover = swe1[swe1.index("Cover:"):swe1.index("Add three measurable")]
    frags = [
        # F015: RCC's set/clear alias registers do not exist on other peripherals (the CMSIS note named
        # CRC_CSR/CRC_CCR for CRC); every peripheral's host map is forge_host_<prefix>, not forge_host_rcc
        ("; RM0486 set/clear registers are written with 1s only for the bits to change (RCC_CSR/RCC_CCR -> RCC_CR, "
         "RCC_<bus>ENSR/ENCR -> RCC_<bus>ENR, RCC_<bus>RSTSR/RSTCR -> RCC_<bus>RSTR)", ""),
        (CMSIS_UT_EXAMPLE, t.get("ut_example", CMSIS_UT_EXAMPLE)),  # the peripheral's example, not RCC's HSI one
        ("forge_host_rcc", f"forge_host_{pr['register_prefix'].lower()}"),
        ("(the RCC model applies the set/clear registers to their target, so check the target, e.g. RCC->CR & "
         "RCC_CR_HSION; include stm32n6xx_ll_bus.h too for the bus functions)", "(e.g. RCC->CR & RCC_CR_<FIELD>)"),
        ("(e.g. RCC->CR & RCC_CR_HSION; the RCC model applies the set/clear registers to their target; include "
         "stm32n6xx_ll_bus.h too for the bus functions)", "(e.g. RCC->CR & RCC_CR_<FIELD>)"),
        (cover, t.get("swe1_cover", "") + " "),
        ('{\"case\":\"HSI_ENABLE\",\"swr\":\"SWR-001\",\"register\":\"RCC_CR\",\"field\":\"HSION\",\"op\":\"set\"}',
         t.get("swe1_effect_example", "")),
        ('{"case":"HSI_ENABLE","swr":"SWR-001","register":"RCC_CR","field":"HSION","op":"set"}', t.get("swe1_effect_example", "")),
        (CONTRACT_SWE1_LL, " LL functions return nothing: no status and no ready. " + t.get("swe1_effect_rule", "")),
        ("op is set, clear or no_write", 'op is set, clear, write (with "value") or no_write'),
        (LL_API, t.get("ll_api", LL_API)),
        ("one concrete function per oscillator and per peripheral, e.g. LL_RCC_GPDMA1_Enable - never a placeholder such "
         "as LL_RCC_<Peripheral>_Enable", "one concrete function per key, value and flag - never a placeholder"),
        ("a Caller, the component stm32n6xx_ll_rcc (LL, header-only) and the RCC register block (0x56028000) and their "
         "dependencies (Caller -> LL -> registers)", t.get("swe2_static_view", "")),
        ("participants Caller, stm32n6xx_ll_rcc, RCC, showing an oscillator enable followed by the caller polling the LL "
         "ready query (the caller bounds the loop), plus a peripheral clock enable and a reset assert/release sequence, "
         "using the allocated LL_RCC_ function names", t.get("swe2_dynamic_view", "")),
        (LL_UT_EXAMPLE, t.get("ut_example", "")),
        ("Enable/Disable and ForceReset/ReleaseReset cases check the named bit AND that a preset unrelated bit of the same "
         "register is preserved; IsReady/IsEnabled get a flag-set and a flag-clear case.", t.get("ut_rule", "")),
        ("(e.g. 'ut_hsi_enable();')", "(e.g. 'ut_" + pr["id"] + "_start();')"),
        (TARGET_MODEL, t.get("target_model", "")),
        ("always the _MSK macro, e.g. LL_RCC_CR_HSION_MSK; never LL_RCC_CR_HSION",
         f"always the _MSK macro, e.g. {t.get('field_mask_example', '')}; never the field name without _MSK"),
        ("'r == 1U with r = LL_RCC_..._IsReady()'", f"'r == 1U with r = {t.get('query_example', '')}'"),
        ("When the HSI enable function is called, the RCC LL driver shall set RCC_CR.HSION.",
         t.get("requirement_example", "")),
        ("no waiting, no timeouts, no parameters, no error codes", "no waiting, no timeouts, no error codes"),
        ("(e.g. interrupts, PLL, low-power modes)", "(e.g. interrupts, low-power modes)"),
        ("// LL_RCC access functions", f"// LL_{pr['register_prefix']} access functions"),
        ("one unit per group, e.g. HSI, HSE, ADC12, GPDMA1", "one unit per function group"),
        ("EVERY requirement that sets or clears a register bit - one entry per bit and per oscillator/peripheral/function "
         "(HSI enable and HSE enable are two entries)",
         "EVERY requirement that sets, clears or writes a register field - one entry per field, value and function "
         "(the start key and the refresh key are two entries)"),
        ("(one unit per group, e.g. HSI, HSE, GPDMA1, ADC12;", "(one unit per function group;"),
    ]
    hal = [  # HAL layer (owner request 2026-10-20); skipped when the profile has no HAL text
        ("exactly like: - **SWR-001** When the HSI enable is requested, the RCC driver shall set RCC_CR.HSION.",
         "exactly like: - **SWR-001** " + t["hal_requirement_example"] if "hal_requirement_example" in t else None),
        ("(e.g. '- **SWR-0nn** While no oscillator enable has been requested after reset, the RCC driver shall leave "
         "RCC_CR.HSEON at its reset value 0.')", t.get("hal_reset_example")),
        ("one requirement per failure response (ready timeout -> the driver clears the enable bit it set (driver fallback "
         "state: oscillator/clock off) and returns HAL_TIMEOUT; invalid parameter -> HAL_ERROR without register writes, "
         "naming the invalid values: a NULL pointer, an unknown selector, and a timeout argument of 0 or greater than "
         "HAL_RCC_TIMEOUT_VALUE)", t.get("hal_failure_responses")),
        ("Interfaces (each HAL_RCC_ API with hal_status_t, named exactly HAL_RCC_<Name>_Enable, HAL_RCC_<Name>_Disable, "
         "HAL_RCC_<Name>_Reset or HAL_RCC_<Name>_ReleaseReset where <Name> is HSI, HSE, MSI, LSI, LSE, PLL1..PLL4 or the "
         "peripheral, e.g. HAL_RCC_HSI_Enable)", t.get("hal_api")),
        ("showing an oscillator enable with the ready path (HAL_OK) and the timeout path (HAL_TIMEOUT) using the "
         "allocated HAL_RCC_ function names, plus a peripheral clock enable or reset sequence", t.get("hal_dynamic_view")),
        ("Oscillator/PLL Enable functions wait for the ready flag with a timeout like this example (adapt names; if the "
         "architecture passes a timeout or config parameter, use it instead of HAL_RCC_TIMEOUT_VALUE and check pointer "
         "parameters for NULL and a timeout of 0 or greater than HAL_RCC_TIMEOUT_VALUE first, returning HAL_ERROR before "
         "any register write): ", t["hal_wait_rule"] + " " if "hal_wait_rule" in t else None),
        (HAL_EXAMPLE, t.get("hal_example")),
        (" Disable functions wait until IsReady() == 0U the same way; peripheral clock enable/disable and reset functions "
         "call the LL function and return HAL_OK.", " " + t["hal_wait_rest"] if "hal_wait_rest" in t else None),
        ("// HAL_RCC API", f"// HAL_{pr['register_prefix']} API"),
        (CONTRACT_SWE1_HAL, " " + t["hal_contract_rule"] if "hal_contract_rule" in t else None),
        ('{"case":"HSE_ENABLE","swr":"SWR-002","register":"RCC_CR","field":"HSEON","op":"set","ready":"RCC_SR.HSERDY",'
         '"status":"HAL_OK"}', t.get("hal_effect_example")),
        (', e.g. "&(const hal_rcc_osc_config_t){ .oscillator = HAL_RCC_OSC_HSE }" and "{timeout}" where the caller passes '
         'the timeout; invalid cases pass the invalid value (NULL, 0U, HAL_RCC_TIMEOUT_VALUE + 1U, an unknown selector)',
         t.get("hal_args_example")),
        (FAKE_UT_EXAMPLE, t.get("hal_ut_example")),
        ("Wait-for-ready functions get a ready case and a timeout case; peripheral enable/reset functions check the bit "
         "in RCC_AHB1ENR / RCC_AHB1RSTR.", t.get("hal_ut_rule")),
        ("(enable oscillator then peripheral clock then reset sequence, and a forced timeout)", t.get("hal_integration")),
        ("write software/tests/target/test_rcc_target.c (RCC model sets each RCC_SR ready flag when its RCC_CR enable bit "
         "is set) and software/tests/target/test_rcc_target_timeout.c (RCC model never sets ready flags: every wait must "
         "end in HAL_TIMEOUT)", t.get("hal_target_tests")),
    ]
    hal.append(("ready flags preset by the test", "status flags preset by the test"))
    tb = pr["hal"].get("time_base")
    if tb:  # SSA-IWDG FND-07: the HAL's waits are bounded in time by the system time base, not by iterations
        hal += [("e.g. 'at most HAL_RCC_TIMEOUT_VALUE polling iterations'", f"e.g. 'within timeout_ms of {tb}()'"),
                (", and one measurable timing requirement (every wait is bounded by HAL_RCC_TIMEOUT_VALUE = 1000 polling "
                 "iterations)", ""),
                ("'#define HAL_RCC_TIMEOUT_VALUE 1000U'", f"'#define HAL_RCC_TIMEOUT_MS 48U', 'uint32_t {tb}(void);'"),
                ("(group requirements by topic, several checks per file) in the same form as the target tests:",
                 f"(group requirements by topic, several checks per file; each file defines 'uint32_t {tb}(void)' as a "
                 "counter that advances 1 per call - the HAL's time base) in the same form as the target tests:")]
    elif not hal_waits_of(pr):  # CAPA-126: a no-wait HAL (CRC) gets no timeout requirement, define or example
        hal += [("e.g. 'at most HAL_RCC_TIMEOUT_VALUE polling iterations', ", ""),
                (", and one measurable timing requirement (every wait is bounded by HAL_RCC_TIMEOUT_VALUE = 1000 polling "
                 "iterations)", ""),
                ("'#define HAL_RCC_TIMEOUT_VALUE 1000U', ", ""),
                ("Timeouts and error handling, ", "Error handling and timing, ")]
        if LAYER["layer"] != "LL":  # CAPA-127: SWE.5/SWE.6 of the HAL - no timeout target file, scenario or path
            hal += [
                ("write software/tests/target/test_rcc_target.c and test_rcc_target_timeout.c yourself as described for "
                 "the target-test step (TCHECK checks on the API return values and register bits, scenario never_ready "
                 "for the timeout file)",
                 "write the software/tests/target/test_*.c files of the target-test step yourself as described there "
                 "(TCHECK checks on the API return values and register bits)"),
                ("(timeout paths, measured sizes)", "(error paths, measured sizes)"),
                ("(add '    scenario=never_ready' for timeout behaviour; use ", "(use ")]
    if "hal_api" in t:  # NULL checks of the configuration pointer need <stddef.h> (the LL includes <stdint.h> only)
        hal.append(("'#include \"stm32n6xx_ll_rcc.h\"', 'typedef enum",
                    "'#include <stddef.h>', '#include \"stm32n6xx_ll_rcc.h\"', 'typedef enum"))
    frags += [(o, n) for o, n in hal if n is not None]
    for old, new in frags:
        text = text.replace(old, new)
    import re as _re

    m = _re.search(r"write software/tests/target/test_rcc_target\.c \(.*?\) and software/tests/target/test_rcc_target_"
                   r"timeout\.c \(.*?polls\)", text)
    if m and t.get("target_tests"):
        text = text.replace(m.group(0), t["target_tests"])
    m = _re.search(r"exercising the LL sequences a HAL will use: .*?preserve each other's bits\.", text)
    if m and t.get("integration"):
        text = text.replace(m.group(0), f"exercising the LL sequences a caller will use: {t['integration']}.")
    pfx, llh, halh = pr["register_prefix"], Path(pr["ll"]["header"]).stem, Path(pr["hal"]["header"]).stem
    names = [("stm32n6xx_ll_rcc", llh), ("stm32n6xx_hal_rcc", halh), ("LL_RCC_", pr["ll"]["function_prefix"]),
             ("HAL_RCC_", pr["hal"]["function_prefix"]), ("ll_rcc_regs", pr["ll"]["register_block"]),
             ("test_rcc", f"test_{pr['id']}"), ("rcc_model.py", pr["sim"]["model"]), ("0x56028000", pr["base_address"]),
             ("p.176", f"p.{pr.get('mm_page', 0)}"), ("RCC LL driver", pr["system_name"])]
    for old, new in names:
        text = text.replace(old, new)
    text = _re.sub(r"\bRCC_", f"{pfx}_", text)
    text = _re.sub(r"\bRCC\b", pfx, text)
    if STANDALONE["on"]:  # F015 ST HAL: whole fragments of the final (peripheral-named) text, profile prompt_st_hal
        for old, new in t.get("replace") or []:
            text = text.replace(old, new)
    return text


CMSIS_UT_EXAMPLE = ("static void ut_hsi(void)\n{\n    ut_reset_regs();\n    LL_RCC_HSI_Enable();\n"
                    "    CHECK(\"UT-001\", forge_host_rcc.CSR == RCC_CSR_HSIONS);\n"
                    "    CHECK(\"UT-002\", LL_RCC_HSI_IsReady() == 0U);\n"
                    "    forge_host_rcc.SR = RCC_SR_HSIRDY;\n    CHECK(\"UT-003\", LL_RCC_HSI_IsReady() == 1U);\n}")
CMSIS_REGS = ("the delivered code accesses the peripheral as RCC-><REG> (CMSIS); RM0486 set/clear registers are written "
              "with 1s only for the bits to change (RCC_CSR/RCC_CCR -> RCC_CR, RCC_<bus>ENSR/ENCR -> RCC_<bus>ENR, "
              "RCC_<bus>RSTSR/RSTCR -> RCC_<bus>RSTR)")


def cmsisize(text: str) -> str:
    """Feature 008 (ST pilot): test prompts for a CMSIS delivery (vendor code with RCC->REG access and vendor masks)
    instead of the factory register array; identity for every other work order."""
    if not (BROWNFIELD["mode"] and BROWNFIELD.get("style") == "cmsis"):
        return text
    frags = [
        ("software/tests/unit/test_rcc.c (GENERATED harness: fake ll_rcc_regs, ut_reset_regs(), CHECK(id, cond), markers; "
         "never change it), software/ll/stm32n6xx_ll_rcc.h (the LL_RCC_ functions to test)",
         "software/tests/unit/test_rcc.c (GENERATED harness: the RCC instance is the host RAM struct forge_host_rcc of "
         "software/tests/host_device/forge_host_device.h, ut_reset_regs() clears it, CHECK(id, cond), markers; never "
         "change it), the delivered headers of .forge-run/manifest.json 'delivered' (the scope functions to test are in "
         ".forge-run/delivery/scope.json)"),
        ("For EACH LL_RCC_ function group", "For EACH group of delivered scope functions"),
        ("use ONLY LL_RCC_<REG>_OFFSET / _MSK defines that exist in software/ll/stm32n6xx_ll_rcc.h",
         "observe registers ONLY as forge_host_rcc.<REG> with the vendor masks RCC_<REG>_<FIELD> of "
         "inputs/vendor/include/stm32n657xx.h (" + CMSIS_REGS + "; on the host every register is plain RAM, so check the "
         "register the code writes)"),
        (LL_UT_EXAMPLE, CMSIS_UT_EXAMPLE),
        ("Enable/Disable and ForceReset/ReleaseReset cases check the named bit AND that a preset unrelated bit of the same "
         "register is preserved;",
         "Enable/Disable and ForceReset/ReleaseReset cases check that exactly the named bit is written to the set/clear "
         "register (a write of other bits would change them on silicon);"),
        ("on LL return values and ll_rcc_regs[LL_RCC_<REG>_OFFSET / 4U] bits. No printf, no stdlib, no ll_rcc_regs "
         "definition (the linker places it).",
         "on LL return values and RCC-><REG> & RCC_<REG>_<FIELD> bits of the vendor header (the RCC model applies the "
         "set/clear registers to their target, so check the target, e.g. RCC->CR & RCC_CR_HSION; include "
         "stm32n6xx_ll_bus.h too for the bus functions). No printf, no stdlib."),
        ("with conditions on LL return values and ll_rcc_regs[LL_RCC_<REG>_OFFSET / 4U] & LL_RCC_<REG>_<FIELD>_MSK bits "
         "(always the _MSK macro, e.g. LL_RCC_CR_HSION_MSK; never LL_RCC_CR_HSION). No printf, no stdlib, no ll_rcc_regs "
         "definition.",
         "with conditions on LL return values and RCC-><REG> & RCC_<REG>_<FIELD> bits of the vendor header (e.g. "
         "RCC->CR & RCC_CR_HSION; the RCC model applies the set/clear registers to their target; include "
         "stm32n6xx_ll_bus.h too for the bus functions). No printf, no stdlib."),
        (REGISTER_BLOCK_NOTE, "Register access is the DELIVERED vendor design: the delivered code accesses the "
         "peripheral through the CMSIS instance (RCC->REG, the vendor device header's base address and RCC_TypeDef); on "
         "host tests the factory maps it to a RAM struct (forge_host_device.h), on target the platform maps the secure "
         "RCC base. That is the delivered design, not a finding against this phase's work products."),
        ("(define 'volatile uint32_t ll_rcc_regs[LL_RCC_REG_COUNT];' and a CHECK macro like the unit harness)",
         "(first '#define FORGE_HOST_DEVICE_IMPLEMENTATION' and '#include \"forge_host_device.h\"', then the delivered "
         "headers and a CHECK macro like the unit harness; " + CMSIS_REGS + "; observe forge_host_rcc.<REG>)"),
    ]
    inst, typedef = cmsis_instance()
    frags.append((  # CAPA-230: the SWE.2 architecture of delivered vendor code describes its CMSIS access
        "Register access (extern volatile uint32_t register-block array placed at the RCC base by the linker, indexed "
        "by offset/4; no integer-to-pointer casts; host tests define the array; read-modify-write that preserves other "
        "bits)",
        f"Register access (as DELIVERED: the vendor LL reaches the registers through the device header's CMSIS instance, "
        f"the {typedef} pointer {inst}, with the CMSIS macros SET_BIT, CLEAR_BIT, READ_BIT, MODIFY_REG and WRITE_REG "
        "on its members; there is no register-block array; on host tests the factory maps the instance to a RAM struct "
        "(forge_host_device.h); state which functions write a whole register and which read-modify-write and preserve "
        "the other bits)"))
    for old, new in frags:
        text = text.replace(old, new)
    return text


def cmsis_instance() -> tuple[str, str]:
    """CAPA-230: (instance, CMSIS type) of the work order's peripheral, e.g. ("SPI1", "SPI_TypeDef")."""
    pr = PERIPHERAL["profile"] or {}
    prefix = pr.get("register_prefix") or "RCC"
    return (pr.get("hal") or {}).get("host_instance") or prefix, f"{prefix}_TypeDef"


UNIT_VERIFICATION = {"gtest": False}  # owner 2026-11-03: set by the builder for work orders with unit_verification
PROVIDED_CHANGES_NOTE = (
    "If workproducts/SWE.3/provided_code_changes.md exists, read it: provided code (a provided LL or FROZEN delivered "
    "code) was changed in this work order for linked CODE defects. Judge each change against its reasons (defect, "
    "failing test, SWR/USPEC); a change without a linked reason is a finding.")
NEGATIVE_RULES = {
    "SWE.1": ("NEGATIVE PATHS AND CORNER CASES (owner 2026-11-03): besides the positive path, every functional "
              "requirement set states the software's behaviour in its negative paths and corner cases as far as the "
              "inputs support them - an argument outside its field width or valid range (kept to the field bits or "
              "rejected), a NULL or invalid instance or pointer where the API takes one, a repeated or idempotent call, "
              "a call in the wrong state or order, timeout and not-ready paths of a waiting function, and the register "
              "bits that must stay unchanged. Ground each in the provided RM/datasheet/guideline/owner obligations or "
              "state it as the driver's defined behaviour ('as the driver's defined behaviour, ...'); never invent a "
              "hardware fact."),
    "SWE.3": ("NEGATIVE AND CORNER-CASE USPEC ITEMS (owner 2026-11-03): besides the nominal behaviour, give each unit "
              "its negative and corner-case behaviours as their own '- **USPEC-...**' items where the requirements "
              "state them (invalid or out-of-range argument, NULL or invalid instance, timeout and not-ready paths, a "
              "repeated call, register bits left unchanged, the flag-clear result). Each USPEC item gets its own "
              "requirement-based SWE.4 test. Never invent a behaviour the requirements do not state."),
}
PLAN_MD = "workproducts/SWE.4/unit_test_plan.md"
USPEC_FRAGMENTS = [
    # SWE.1 keeps the verification criteria and the SWR -> SWE.6 qualification-test allocation only
    ("one row per SWR: "
     "test_id UT-001.. and test_file software/tests/unit/test_rcc.c for requirements a host unit test verifies; for "
     "flash, static RAM, stack, target-only and reset/startup ('While no ... after reset') requirements test_id = the SWR "
     "id and test_file = "
     "software/tests/software/test_rcc_requirements.robot (verified by the SWE.6 Robot suite).",
     "one row per SWR: test_id = the SWR id and test_file = software/tests/software/test_rcc_requirements.robot (every "
     "requirement is qualified by the SWE.6 Robot suite). Never write UT ids: SWE.4 derives the unit tests from the "
     "SWE.3 unit specification and assigns their UT ids."),
    ("traceability/requirements_to_tests.csv (the UT ids per SWR).",
     PLAN_MD + " (GENERATED from the frozen SWE.3 unit specification: one row per USPEC item with its UT id - write "
     "exactly one test per row)."),
    ("software/hal/stm32n6xx_hal_rcc.h and traceability/requirements_to_tests.csv. HAL unit tests",
     "software/hal/stm32n6xx_hal_rcc.h and " + PLAN_MD + " (GENERATED: one row per USPEC item with its UT id - write "
     "exactly one test per row). HAL unit tests"),
    ("read_file software/tests/unit/test_rcc.c (written by the unit-test step) and traceability/requirements_to_tests.csv.",
     "read_file software/tests/unit/test_rcc.c (written by the unit-test step) and " + PLAN_MD + "."),
    ("'## Test cases' table | UT id | function | SWR ids |", "'## Test cases' table | UT id | USPEC | function | SWR ids |"),
    ("read_file traceability/requirements_to_tests.csv (owned by SWE.1; you cannot edit it): every UT id it cites "
     "for software/tests/unit/test_rcc.c must appear in a CHECK of that file - add or rename your tests to match "
     "it (never cite or invent other ids).",
     "read_file " + PLAN_MD + " (GENERATED from the frozen SWE.3 unit specification; you cannot edit it): every UT id "
     "it lists must be the @test of exactly one test that @verifies that row's USPEC id - add or rename your tests to "
     "match it (never cite or invent other ids)."),
    ("with the UT id its CHECKs print and the unit specification items (workproducts/SWE.3/unit_"
     "specifications.md) it verifies.",
     "with the UT id of its row in " + PLAN_MD + " and that row's USPEC id."),
]


def uspecize(text: str) -> str:
    """Owner 2026-11-03 (V-model): SWE.1 allocates only SWE.6 qualification tests and SWE.4 writes one GoogleTest test
    per USPEC item of the generated plan (test_<id>.cpp); identity for work orders without unit_verification."""
    if not UNIT_VERIFICATION["gtest"]:
        return text
    for old, new in USPEC_FRAGMENTS:
        text = text.replace(old, new)
    text = text.replace("'## Measures, environment, entry/exit criteria and regression' (host clang build,",
                        "'## Measures, environment, entry/exit criteria and regression' (host GoogleTest/GoogleMock "
                        "1.11.0 build with clang++,")
    text = text.replace("must appear in a CHECK of that file", "must be the @test of one TEST of that file")
    text = text.replace(
        " Call mcp__forge_tests_mcp__llvm_coverage. ",
        " Call mcp__forge_tests_mcp__llvm_coverage. Coverage closure (owner 2026-11-03): each COVERAGE_GAP issue names "
        "an uncovered decision (kind, file:line, function, missing outcome, decision text). For each, add ONE TEST "
        "tagged '/** @test <next free UT id> @verifies <the USPEC ids of that function's unit whose behaviour takes "
        "the missing outcome> */' that reaches it through the unit's API, with expected values ONLY from those USPEC "
        "items and their requirements; when no USPEC item or requirement states a behaviour that reaches it (code "
        "without a requirement behind it), call report_defect kind CODE with evidence_refs '<file>:<line>' instead - "
        "never invent a requirement or an expectation. Then run_unit and llvm_coverage again. ")
    text = text.replace("'## Coverage' (goal: 100% statement/branch of driver code; the llvm_coverage numbers exactly as "
                        "reported; any shortfall listed as a deviation with reason)",
                        "'## Coverage' (BLOCKING gate, owner 2026-11-03: 100% line and 100% branch coverage of the "
                        "driver code, plus 100% MC/DC when the work-order purpose is a safety purpose; not applicable "
                        "only where llvm-cov counts no branch points or decisions; the llvm_coverage numbers exactly as "
                        "reported; a shortfall is never a deviation - write the coverage-closure tests the factory "
                        "names, or report_defect kind CODE for a decision no requirement or USPEC can reach)")
    import re as _re

    return _re.sub(r"software/tests/unit/test_rcc\.c\b(?!pp)", "software/tests/unit/test_rcc.cpp", text)


GTEST_LL_EXAMPLE = ("/** @test UT-001 @verifies USPEC-LL-01-01 */\nTEST(SWU_LL_01, UT_001)\n{\n    ut_reset_regs();\n"
                    "    ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] = LL_RCC_CR_HSEON_MSK;\n    LL_RCC_HSI_Enable();\n"
                    "    EXPECT_NE(ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] & LL_RCC_CR_HSION_MSK, 0U);\n"
                    "    EXPECT_NE(ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] & LL_RCC_CR_HSEON_MSK, 0U);  /* preserved */\n}")
GTEST_HAL_EXAMPLE = ("/** @test UT-001 @verifies USPEC-HAL-01-01 */\nTEST(SWU_HAL_01, UT_001)\n{\n    ut_reset_regs();\n"
                     "    ll_rcc_regs[LL_RCC_SR_OFFSET / 4U] = LL_RCC_SR_HSIRDY_MSK;\n"
                     "    EXPECT_EQ(HAL_RCC_HSI_Enable(), HAL_OK);\n"
                     "    EXPECT_NE(ll_rcc_regs[LL_RCC_CR_OFFSET / 4U] & LL_RCC_CR_HSION_MSK, 0U);\n}")
GTEST_FAKE_EXAMPLE = ("/** @test UT-001 @verifies USPEC-HAL-02-01 */\nTEST(SWU_HAL_02, UT_001)\n{\n    ut_reset();\n"
                      "    ll_fake_return_from(LL_FAKE_LL_RCC_HSE_IsReady, 3U, 1U);  /* ready from the 3rd poll on */\n"
                      "    EXPECT_EQ(HAL_RCC_HSE_Enable(10U), HAL_OK);\n"
                      "    EXPECT_EQ(ll_fake_calls(LL_FAKE_LL_RCC_HSE_Enable), 1U);\n"
                      "    EXPECT_LT(ll_fake_index_of(LL_FAKE_LL_RCC_HSE_Enable, 1U), "
                      "ll_fake_index_of(LL_FAKE_LL_RCC_HSE_IsReady, 1U));\n}")
GTEST_MOCK_RULE = (
    "The HAL time base is a GoogleMock seam: without a mock each call of the tick advances 1 ms; a test whose expected "
    "result depends on elapsed time scripts it, e.g. 'UtTimeBaseMock tb; EXPECT_CALL(tb.mock, Tick())"
    ".WillOnce(::testing::Return(0U)).WillRepeatedly(::testing::Return(11U));' before the call (timeout path).")


def gtest_unit_test_steps(marker: str) -> list[str]:
    """Owner 2026-11-03: the native SWE.4 unit-test author writes one GoogleTest TEST per row of the plan."""
    fake = ISOLATION["on"] and _layer() == "HAL"
    code = ("software/ll/stm32n6xx_ll_rcc.h (the LL_RCC_ functions to test)" if _layer() == "LL" else
            "software/hal/stm32n6xx_hal_rcc.h (the HAL_RCC_ functions to test)")
    example = GTEST_LL_EXAMPLE if _layer() == "LL" else GTEST_FAKE_EXAMPLE if fake else GTEST_HAL_EXAMPLE
    pr = PERIPHERAL["profile"]
    mock = _layer() != "LL" and fake and bool(((pr or {}).get("hal") or {}).get("time_base") or not pr)
    example_rule = ("Follow this example exactly (adapt names, registers and ids; use ONLY defines that exist in the driver "
                    f"headers): ```{example}``` " + (GTEST_MOCK_RULE if mock else ""))
    from ..brownfield.cmsis import gtest_linkage

    if (_layer() == "LL" and BROWNFIELD.get("style") == "cmsis"
            and gtest_linkage(ASSESSMENT.get("manifest") or {})):
        example_rule = (
            "CMSIS C-ABI HOST TESTS: the generated harness includes the delivered headers with C linkage and shares "
            "the generated forge_host_rcc RAM object with C code. Begin each TEST with ut_reset_regs(); call only the "
            "function allocated to this plan row, using its exact delivered prototype (including a peripheral instance "
            "argument when that prototype requires it). Assert the specified return value or actual vendor register "
            "field with EXPECT_EQ/EXPECT_NE and the vendor masks. Use the register fields exposed by the harness; "
            "there is no ll_rcc_regs array and no generated *_OFFSET register interface. Every TEST must contain an "
            "executed assertion whose expected value comes from its USPEC and requirement. Keep the generated C-ABI "
            "shim, vendor headers and harness unchanged.")
    first = (FAKE_UT_FIRST.replace("software/tests/unit/test_rcc.c (GENERATED harness: CHECK(id, cond), ut_reset(), "
                                   "markers; never change it)",
                                   "software/tests/unit/test_rcc.cpp (GENERATED GoogleTest harness: ut_reset(), the time "
                                   "base seam, the marker; never change it)")
             .replace(" Name every check of a test with that test's id: 'UT-007' or 'UT-007-<suffix>' inside the "
                      "function tagged @test UT-007.", "") if fake else
             "read_file software/tests/unit/test_rcc.cpp (GENERATED GoogleTest harness: the host register store, "
             f"ut_reset_regs(), the marker; never change it), {code} and {PLAN_MD} (GENERATED from the frozen SWE.3 "
             "unit specification: one row per USPEC item with its UT id, unit, function and requirement ids).")
    steps = [first,
            "read_file workproducts/SWE.3/unit_specifications.md (the behaviour of each USPEC item) and "
            "workproducts/SWE.1/software_requirements.md (the expected values of the requirements a USPEC traces). The "
            "expected values come ONLY from them, never from the implementation.",
            f"For EACH row of {PLAN_MD} make ONE edit_file call on software/tests/unit/test_rcc.cpp with old_string "
            f"exactly '{marker}' and new_string = the block '/** @test <UT id> @verifies <USPEC id of the row> */', ONE "
            "complete TEST(<unit id with _>, <UT id with _>) with its body (e.g. TEST(SWU_LL_01, UT_001) for UT-001 of "
            "SWU-LL-01), a blank line, then the marker again. Check results with EXPECT_EQ, EXPECT_NE, EXPECT_TRUE, "
            "EXPECT_FALSE (unsigned constants with U). Never add #include, #define, prototypes or fixtures (TEST_F). "
            + example_rule,
            "Every UT id of the plan is exactly one TEST; never add a test without a plan row and never reuse an id. "
            "Call mcp__forge_tests_mcp__run_unit once and report its summary (GTEST_FAIL lines name the failed TEST "
            "and its expected and actual values).",
            "Reply with the list of UT ids you wrote."]
    note = provided_ll_unit_note()
    if note:
        steps.insert(0, note)
        steps[3] = steps[3].replace("For EACH row", "For each LL call-contract row")
    backend_note = " ".join(n for n in (unit_target_timing_note(), unit_target_wwdg_timing_note(), unit_target_observation_note()) if n)
    if backend_note:
        steps.insert(0, backend_note)
        steps = [s.replace("For EACH row", "For each host-observed row").replace(
            "Every UT id of the plan is exactly one TEST;",
            "Every UT id of the plan has exactly one executed verification backend; each host-observed row is "
            "exactly one TEST;") for s in steps]
    if ll_call_arguments_note():
        steps.insert(0, ll_call_arguments_note())
    return steps


def provided_ll_unit_note() -> str:
    from .provided_ll_unit import MARKER, supported

    if not supported(ASSESSMENT.get("manifest") or {}):
        return ""
    return (
        "PROVIDED LL REGISTER TESTS: choose the observation required by each frozen USPEC row. "
        "Keep call-count/order and scripted-query rows in the existing generated mock harness. "
        "For a row requiring actual register preservation/effects, create a separate "
        "software/tests/unit/test_rcc_registers.cpp whose first line is exactly '" + MARKER + "'. "
        "Only that additional file may add #include <gtest/gtest.h> and, inside extern \"C\" { }, "
        "#include \"stm32n6xx_hal_rcc.h\". The factory compiles the HAL C source against the immutable "
        "provided LL and shares the real vendor register layout in host RAM through RCC. Preset only "
        "the registers required by the specified precondition, call the HAL API, and assert the "
        "specified return/register values with vendor masks. Use the exact planned UT/USPEC tag "
        "once across both files; a register row belongs in this additional file instead of the mock "
        "file. No LL calls, ll_fake_* helpers, replacement driver implementations, fabricated "
        "register effects or edits to generated/vendor inputs. run_unit executes both backends and "
        "llvm_coverage merges their real driver coverage. This is HOST RAM evidence, without "
        "peripheral side effects or target timing. Target-simulation timing requires its actual "
        "measured case with the specified arguments and buffer length; a host test cannot supply it.")


def unit_target_timing_note() -> str:
    from .provided_ll_unit import supported

    manifest = ASSESSMENT.get("manifest") or {}
    if not (supported(manifest) and manifest.get("peripheral") == "crc" and manifest.get("simulation_performance")):
        return ""
    return (
        "SWE.4 TARGET TIMING: for the frozen CRC rows specifying instrumented target simulation "
        "(Init with the valid configuration; Calculate and Accumulate with 64-word buffers), write "
        "software/tests/unit/target_timing.json with exactly schema='forge-c/swe4-crc-target-timing/1', "
        "config={polynomial,polynomial_size,init_value,input_reverse,output_reverse} as unsigned JSON "
        "integers matching a valid HAL_CRC_Init initializer in frozen SWE.2 api_calls.json, and cases "
        "containing exactly the three matching plan rows. Each case has ut,uspec,function,word_count,"
        "expected_status; use its exact planned UT/USPEC/function, word_count=0 for HAL_CRC_Init or "
        "64 for HAL_CRC_Calculate and HAL_CRC_Accumulate, expected_status='HAL_OK'. run_unit generates "
        "a bounded target harness and measures the original HAL through Renode, including the actual "
        "returned status. These three rows belong in that declaration instead of host TESTs; keep every "
        "other row as an executed host TEST. Never use GTEST_SKIP, duplicate a UT across backends, "
        "print a measured result, substitute a one-word measurement or reduce a frozen criterion. "
        "The declaration alone supplies no passing evidence. run_unit and validate_planned_units "
        "must pass, and Matrix 4 recomputes the sealed source, arguments, binary and measurement. "
        "Report host register effects and simulated timing as their actual environments, without "
        "claiming hardware WCET or silicon verification.")


def unit_target_wwdg_timing_note() -> str:
    from .provided_ll_unit import supported

    manifest = ASSESSMENT.get("manifest") or {}
    if not (supported(manifest) and manifest.get("peripheral") == "wwdg" and manifest.get("simulation_performance")):
        return ""
    return (
        "SWE.4 WWDG TARGET TIMING: the frozen per-call target instruction/virtual-time rows for "
        "HAL_WWDG_Init, HAL_WWDG_Refresh, HAL_WWDG_GetEarlyWakeupFlag and HAL_WWDG_ClearEarlyWakeupFlag "
        "require actual typed Renode measurements through run_unit. Host clocks, host disassembly and "
        "constant assertions cannot verify them, even if no declaration exists. Write "
        "software/tests/unit/target_wwdg_timing.json with schema='forge-c/swe4-wwdg-target-timing/1', "
        "scenario='wwdg-declared-per-call-v1', config={prescaler,window,counter,ewi_enable}, "
        "refresh_counter and query_initial as unsigned JSON integers matching the exact valid frozen "
        "SWE.2 api_calls.json arguments, and cases containing exactly those four frozen timing rows. "
        "Each case has ut,uspec,function,expected_status='HAL_OK'. Preserve their exact planned identifiers "
        "and predicates; do not move them to SWE.6 or rewrite the plan. run_unit builds four direct calls "
        "privately and observes their actual returned HAL status, executed instructions and virtual time "
        "at the declared MIPS. Only those four timing rows belong in this declaration. The independent "
        "reserved-write row uses target_observations.json; all remaining host rows still require executed "
        "TESTs. Do not duplicate UT IDs across backends, use GTEST_SKIP, fabricate samples/status, change "
        "arguments or lower a criterion. A declaration alone is never evidence. run_unit, "
        "validate_planned_units and Matrix4 recompute current sealed target proofs. This verifies only "
        "the explicit simulated calls, without silicon timing or hardware WCET claims.")


def unit_target_observation_note() -> str:
    from .provided_ll_unit import supported

    manifest = ASSESSMENT.get("manifest") or {}
    if not (supported(manifest) and manifest.get("peripheral") == "wwdg"):
        return ""
    return (
        "SWE.4 WWDG FLAG OBSERVATION: plain host RAM cannot implement the status register's "
        "write-zero-to-clear semantics. Find the unique frozen plan row for HAL_WWDG_ClearEarlyWakeupFlag "
        "that preserves other writable fields and reserved bits at reset values during writes (or when "
        "clearing the flag), traced to SWR-033 and SWR-034. Use its exact planned UT and USPEC identifiers, "
        "not a guessed numeric offset or the separate nominal clear/return-status row. Write "
        "software/tests/unit/target_observations.json with exactly schema='forge-c/swe4-wwdg-target-observation/1', "
        "ut=<that planned UT>, uspec=<that frozen USPEC>, function='HAL_WWDG_ClearEarlyWakeupFlag', "
        "scenario='wwdg-ewif-clear-v1'. "
        "That row belongs in this target declaration instead of either host TEST file. "
        "run_unit executes the original HAL and provided LL on the existing WWDG Renode model; "
        "the factory observes the real flag precondition, HAL return, register write and status "
        "readback. Every actual call write must preserve reserved reset bits (SR mask 0xFFFFFFFE); "
        "zero readback alone cannot establish correct reserved-bit writes or a silicon RAZ/WI guarantee. "
        "Keep all other rows as executed host TESTs using their appropriate mock or "
        "real-LL RAM backend. Never use GTEST_SKIP, duplicate a UT, mask away the reserved-bit "
        "criterion, or alter HAL/LL code solely to make plain RAM look like the peripheral. "
        "A declaration alone supplies no passing evidence. run_unit, validate_planned_units "
        "and Matrix 4 require the current sealed execution proof. If this exact frozen row "
        "does not match, report the unsupported verification scope rather than changing it. "
        "This is evidence in the existing simulator model, without a silicon-verification claim.")


def ll_call_arguments_note() -> str:
    from .ll_call_arguments import MARKER
    from .provided_ll_unit import supported

    manifest = ASSESSMENT.get("manifest") or {}
    if not (supported(manifest) and manifest.get("peripheral") == "crc"):
        return ""
    return (
        "LL CALL ARGUMENT HISTORY: for tests requiring every Calculate/Accumulate feed value and order, "
        "make the FIRST LINE of the existing software/tests/unit/test_crc.cpp exactly '" + MARKER + "'. "
        "Keep the generated harness body. The factory generates a private build-only extension from the "
        "same provided LL; the original generated fake and vendor inputs remain unchanged. The extended "
        "backend offers uint32_t ll_fake_call_arg(fn,k,j,&observed): k is the function occurrence starting "
        "at1; j is a scalar argument index starting at0, excluding the CMSIS instance pointer. At most two "
        "scalar parameters per call are recorded. The query returns1 only for an actually recorded, "
        "in-range argument; assert that return before comparing observed with the specified input value. "
        "A missing occurrence, invalid function/index, pointer/no-argument slot, NULL output or history "
        "overflow returns0 and changes no output value. Reset invalidates old history. For EACH input word "
        "i, ASSERT_EQ(ll_fake_call_arg(LL_FAKE_LL_CRC_FeedData32,i+1U,0U,&observed),1U), then "
        "EXPECT_EQ(observed,data[i]); use ll_fake_index_of for the specified inter-call order and retain "
        "the count/initialisation/result assertions. Check actual size/reversal configuration values too; "
        "a last-argument assertion alone cannot verify all words. Choose LL function IDs and expected "
        "values from the provided API and frozen USPEC/requirements. This is call observation only, "
        "without register effects or target-timing evidence; keep those rows in their proper backends.")


# CAPA-131: the instance API of a HAL's provided CMSIS LL (brownfield/cmsis.provided_api), set by the builder for a
# HAL work order on ST's LL; None (every other work order) leaves every prompt byte-identical
PROVIDED_API = {"api": None}
PROVIDED_CODE_HANDOFF = {"enabled": False}  # W.run derives this from the actual existing provided-correction scope.


def providedize(text: str) -> str:
    """CAPA-131: on a provided ST (CMSIS) LL every LL function takes the instance first: the LL calls the prompt shows
    (profile examples written for the greenfield LL, e.g. LL_CRC_FeedData32(p_data[i])) get the instance macro
    (LL_CRC_FeedData32(CRC, p_data[i])) and the provided-LL rule names the instance and a real signature."""
    import re as _re

    api = PROVIDED_API["api"]
    if not api or LAYER["layer"] != "HAL":
        return text
    inst, fns = api["instance"], set(api["functions"])

    def call(m: _re.Match) -> str:
        if m.group(1) not in fns:
            return m.group(0)
        return f"{m.group(1)}({inst}" + ("" if m.group(2) else ", ")

    # CAPA-227: a call that already passes the instance (hand profile texts) keeps it once
    text = _re.sub(r"\b(LL_\w+)\((?!\s*" + _re.escape(inst) + r"\s*[,)])(?=(\s*\))?)", call, text)
    shown = [n for n in api["functions"] if f"{n}({inst}" in text]
    ex = (shown or api["functions"])[0]
    rule = (f" It is the delivered vendor (CMSIS) code: each of its LL functions takes the peripheral instance as its "
            f"first argument - pass the instance macro {inst} of the device header, e.g. {api['calls'][ex]}, never a "
            f"register address or a local copy; the exact signatures are in the provided header, e.g. "
            f"{api['signatures'][ex]}.")
    text = _re.sub(r"(use only the LL_\w+ functions it already declares\.)", lambda m: m.group(1) + rule, text, count=1)
    return provided_registers(text, api)


def provided_registers(text: str, api: dict) -> str:
    """CAPA-143 (WO-F014-SWE5-CRCHAL-20261103-L31B): a HAL on a provided ST (CMSIS) LL has no register-block array and
    no <REG>_OFFSET defines - its registers are the CMSIS instance's, reached through the provided LL (CAPA-134) - but
    the peripheralized HAL texts told the SWE.5/SWE.6 test authors to check '<block>[LL_<P>_<REG>_OFFSET / 4U]' bits and
    the SWE.2/SWE.3 notes that the driver uses that extern array, so a target test did not build ('ll_crc_regs'
    undeclared). Each greenfield register sentence becomes the provided-LL one; a text without one is unchanged."""
    import re as _re

    inst = api["instance"]
    pfx = api.get("prefix", inst)  # F016: SPI1 is an SPI_TypeDef; its masks are SPI_<REG>_<FIELD>_Msk
    get = next((n for n in api["functions"] if _re.search(r"_(?:Read|Get|Is)", n)), None)
    via = f" (e.g. {api['calls'][get]})" if get else ""
    regs = (f"the {inst} registers, read through the provided LL functions with the instance {inst}{via} or as "
            f"{inst}-><REG> & the device header's {pfx}_<REG>_<FIELD>_Msk masks; there is no register-block array and "
            "no <REG>_OFFSET define")
    nodef = f"No printf, no stdlib; never define a register block or the instance {inst} (the device header provides it)."
    host = (f"the factory force-includes forge_host_device.h and maps {inst} to the RAM {pfx}_TypeDef "
            f"forge_host_{pfx.lower()}; observe and preset documented members through {inst}-><REG>, never invent "
            "or define a register-block array. Integration tests use the real provided LL, not the unit-only LL fake")
    blk = r"(\w+_regs)"
    subs = [
        # CAPA-149: this generic SWE.2 clause survived the named-array rewrites. Existing architectures then
        # invented __REG___CRC/WWDG_REGISTER_BLOCK, which the SWE.5 host tests followed and could never link.
        (r"Register access \(extern volatile uint32_t register-block array placed at the \w+ base by the linker, "
         r"indexed by offset/4; no integer-to-pointer casts; host tests define the array\)",
         f"Register access (the HAL calls only the provided LL with the device-header instance {inst}; "
         f"no HAL-owned register array, base address or integer-to-pointer cast. For host tests {host})"),
        (r"self-checking host program exercising HAL\+LL together",
         f"self-checking host program exercising HAL+LL together ({host})"),
        (rf"on HAL return values and {blk}\[LL_\w+_<REG>_OFFSET / 4U\] bits\. No printf, no stdlib, no \1 definition "
         r"\(the linker places it\)\.", f"on HAL return values and {regs}. {nodef}"),
        (rf"with conditions on HAL return values and {blk}\[LL_\w+_<REG>_OFFSET / 4U\] & LL_\w+_<REG>_<FIELD>_MSK bits "
         r"\([^)]*\)\. No printf, no stdlib, no \1 definition\.", f"with conditions on HAL return values and {regs}. {nodef}"),
        (rf"Register access is fixed by the SWE\.2 architecture \(ADR-0009\): the driver uses only the extern volatile "
         rf"uint32_t {blk} array, which the linker places at the \w+ base on target and the test harness defines on host\. "
         r"No base address, no defining unit and no integer-to-pointer cast in the driver code is the required design, "
         r"not a finding: never ask for them\.",
         f"Register access is fixed by the provided (CMSIS) LL: the HAL reaches the {inst} registers only through the "
         f"provided LL functions with the instance {inst} (never directly, through a register-block array or an "
         f"address); the device header provides {inst} (on host tests the factory maps it to a RAM struct, "
         "forge_host_device.h). No base address, no register defines and no integer-to-pointer cast in the HAL code is "
         "the required design, not a finding: never ask for them."),
        (rf"Never define {blk} or add other source files: the register block is placed by the linker on target and "
         r"defined by the test harness on host; only the extern declaration in the LL header exists\.",
         f"Never define a register block or the instance {inst} or add other source files: the provided LL header and "
         "the device header declare everything the HAL uses."),
    ]
    for pat, new in subs:
        text = _re.sub(pat, lambda m, new=new: new, text)
    return text


def _peripheral_prompts() -> None:
    """Every prompt builder returns its text through peripheralize() (identity for RCC)."""
    import functools

    for name in ("author_prompt", "inspector_prompt", "ll_author_prompt", "hal_author_prompt", "fix3_author_prompt",
                 "unit_test_author_prompt", "target_test_author_prompt", "robot_test_author_prompt", "triage_prompt"):
        f = globals()[name]
        globals()[name] = functools.wraps(f)(
            lambda *a, _f=f, **k: providedize(peripheralize(uspecize(cmsisize(_f(*a, **k))))))


_peripheral_prompts()
