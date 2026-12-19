# SWE.3 detailed design and unit construction

This draft extends the Forge-C vendor-code recovery workflow. It uses the STRADA workshops and the USART Enterprise Architect export to define the SWE.3 work products, unit boundaries and review sequence. The active workflow needs a separate integration and qualification before using this draft on a live order.

## The software unit

A SWE.3 software unit belongs to one accepted SWE.2 software component and implements a cohesive responsibility. It can contain several public functions and their owned private helpers. The unit is independently specifiable, inspectable and verifiable in SWE.4. Individual functions and specification items retain their own trace and review evidence.

Use the accepted HAL or LL component and its interface families as the starting point. Prefer a single primary unit for each coherent interface responsibility. Each public operation has one implementation owner for an applicable variant. A broader interface can be split across units with an explicit operation allocation and a rationale. Use a single-function unit when its independent responsibility or verification boundary warrants it. File boundaries and API counts are supporting evidence for the grouping.

Retain the existing `SWU-HAL-nn`, `SWU-LL-nn` and `USPEC-<layer>-<unit>-<item>` formats on first allocation. Preserve IDs as API order changes. A split or merge records the superseded identities and their replacements. Keep ownership of common constraints at the component level with references from the applicable units.

## From workshop to Forge-C

| Source pattern | Forge-C work product |
| --- | --- |
| One detailed-design area under each component, with unit and datatype views | One static PlantUML view per component plus the unit-level `detailed_design/<SWU-id>.puml` expected by the existing trace tooling. Show external boundaries, any private helper ownership, interfaces and data definitions. |
| Unit specification records grouped by responsibility | `unit_specifications.md` holds individually identified, verifiable specifications. Export per-unit ReqIF with the existing exporter when the trace profile calls for it. |
| Interaction, control flow and state shown at implementation granularity | PlantUML sequences by behavior family for meaningful interactions. Use activities for complex control flow and state diagrams where state affects behavior. Record the evidence that supports any inapplicable view. |
| Existing EA elements reused and related by identifiers | Reference the accepted SWE.1, SWE.2, unit and code identifiers. Generate bidirectional trace views from those relationships. |
| Design rationale, review records and implementation handoff kept with the module | `detailed_design.md` records decisions, assumptions and alternatives. Per-unit receipts record the reviewed evidence. The freeze binds the implementation, design, trace and applicable tool results. |

The USART export contains distinct HAL and LL unit breakdown views. Its LL static design includes separate core, communication, configuration, DMA, FIFO and interrupt units. The example contains **13 sequences and one statechart** in its SWE.3 package. Use the same organization by responsibility while selecting the views that describe applicable behavior for the target. For example, a DMA transfer unit may need an interaction view for setup, completion and abort, while an LL register query can use a simple operation contract and register-effect specification.

## Work sequence

The staged workflow uses the module identity from the accepted SWE.2 components and checks it against the upstream receipt. The order seals the selected peripheral rules. Common stages, checklists, progress reporting and handoff apply across modules. Peripheral-specific checks use the accepted documentation and delivered code for that module. A local C correction requires a qualified conformance case that demonstrates the divergence. [Peripheral rules](../../config/factory/swe3-module-rules.yaml)

| Step | Smallest reviewable increment | Evidence to save |
| --- | --- | --- |
| Verify intake | One accepted baseline or one inherited finding | Original SWE.1 and SWE.2 receipts, exact input hashes and the source or assumption record. |
| Allocate responsibilities | One software unit or interface operation | Owning SWC, responsibility, operation and helper inventory, dependencies, and variant applicability. |
| Specify static and dynamic design | One unit contract or behavior scenario | Typed interfaces and ranges, data and state ownership, source-linked PlantUML behavior, and decisions. |
| Refine software requirements | One USPEC item | Named unit and operation, trigger and expected result, applicable branches and links to the accepted SWR and SWE.2 model elements. |
| Construct or reconcile | One implementation symbol or verified defect | Exact source locator and fingerprint, code trace, construct or preserve decision, and any scoped local patch. |
| Verify the candidate | One deterministic check result | Tool version, inputs, exact design and code hashes, result and bounded gaps. |
| Inspect units, then the whole design | One independent USPEC, unit or whole-design verdict | Inspector identity, scope, source and checklist digests, verdict and closure condition. |
| Rework an open finding | One inspector finding | Author checklist, affected artifacts and consumers, repeated checks and independent verdict on the revised baseline. |
| Accept and communicate to SWE.4 | One phase receipt | Agreed design and code revisions, full verdict inventory, carried findings and assumptions, and a recorded handoff to the receiving parties. |

Freeze every completed increment against its evidence and dependencies. Carry forward an independent PASS when the unit or item ID, inputs, checklist and inspector configuration are compatible and the evidence and its dependencies match. A change to a shared public contract, type, resource or timing assumption reopens its consumers. Preserve the source receipt of every reused verdict. On a finding, the author records the expected correction, the change, evidence of closure and adjacent checks before moving to the next item. The inspector independently closes findings. Continue rework when quality progress is verified.

The author renders each detailed-design PlantUML file through the Forge-C docs MCP tool. If rendering fails, the author uses the compiler diagnostic to repair the affected file and retries within the existing author budget. The freeze gate independently renders the final work products, including supplemental diagrams. Inspection starts after this check passes. If the author cannot resolve a render failure, keep the draft and report the compiler diagnostic.

The [SWE.3 review profile](checklists/SWE.3.yaml) assigns checks to individual units and to the whole detailed design. Its progress stages give the floor the countable work for each cell. The [shared process policy](../../config/factory/process-acceptance-policy.yaml) supplies the ASPICE threshold and default automatic handoff, with manual rework available as an operator setting. A score above threshold supports pass with findings only after the recorded quality loop reaches its stopping condition, the mandatory evidence passes and the remaining findings qualify for carry-forward.

## Source precedence and implementation

The pinned datasheet and reference manual govern documented device behavior. The delivered code supplies evidence of implementation and software behavior outside the coverage of those documents. Preserve the accepted SWE.1 and SWE.2 baselines. Carry justified upstream assumptions with their original finding IDs and revalidation steps. Record unresolved document applicability or contradictory authorities as engineering findings with the affected scope kept conditional.

For TIM order `WO-F014-SWE2-TIMM-20261211-19`, decision D1 records direct register access by the delivered HAL and LL. Section 5 of ST's Cube2 HAL SAD v1.2 explicitly uses TIM as its HAL-on-LL example. The inspector must evaluate this difference against the exact STM32CubeN6 delivery, the accepted architecture and the scope of the guideline. Record the disposition and its downstream implications. A change to this component boundary requires upstream change control. [ST guideline](../../examples/0002-arm_55_rcc_st/hal_driver_guideline.md)

Build an explicit chain from **SWE.1 SWR → SWE.2 component, operation, scenario or constraint → SWE.3 unit and USPEC → C file and symbol → SWE.4 verification input**. Each link resolves in both directions. Use Doxygen annotations where the trace profile applies. For frozen vendor files, use the existing [brownfield code trace map](../../factory/python/forge_factory/brownfield/trace.py) to bind exact external source locators and hashes. Build and simulation are verification sources. Carry approved allocations and record timing, CPU, stack, static RAM and flash estimates with their methods and configuration.

Approved USPEC items are the primary source for SWE.4 unit tests. Derive each requirements-based test's setup, inputs and expected results from the linked USPEC and its referenced contract. Cover applicable nominal, boundary and error behavior. Link the test directly to the USPEC ID. Record a finding when the approved specification leaves the expected result ambiguous. Use the implementation to locate the code under test and assess coverage.

Apply the 12 individual SWE.1 quality criteria to each USPEC and the 10 set criteria to the complete unit specifications using the adaptations in the [unit checklist](checklists/SWE.3-units.yaml). Each EARS statement expresses one independently observable obligation with one `shall`. Name the exact operation, types, states, register effects and ordering where they form part of the contract. In a grouped unit each USPEC identifies the particular operation it specifies. A SWE.4 author must be able to determine the expected result before reading the implementation.

Keep the original delivery immutable. If the work order permits a local `FIX_ALLOWED` repair and conformance evidence verifies a document-to-code divergence, correct the affected behavior in an isolated copy. Bind the repair to the normative reference, accepted requirement, architecture element, unit and allowed code scope. Reproduce the original failure, verify the corrected copy with the same independent check and run applicable regressions. Use the inspected final code revision when freezing or rebuilding the as-built detail design.

## Defensive C and allocated safety mechanisms

For each applicable operation, record pointer direction, nullability and bounds, allowed input and output domains, and the specified result on success and failure. Distinguish an output-only parameter from an in/out parameter. Record conditions that relate otherwise valid values and any allocated data-integrity check. Cite the accepted requirement, architecture or HSI that defines the condition and reaction. Model behavior-affecting guards and reactions in PlantUML and link the code and USPEC to them.

Use the deterministic defensive C report to review covered source constructs. Review guard placement, aliasing, arithmetic behavior and failure reactions using appropriate control-flow or data-flow evidence and the approved unit contract. Link applicable boundary cases, individually valid but inconsistent inputs, and corrupted data to SWE.4 verification objectives with expected results. Report deviations in frozen vendor code against the original delivery and route local changes through the existing defect authorization.

## Automotive SPICE SWE.3

The 4.0 base practices cover static design (`BP1`), dynamic design (`BP2`), unit construction (`BP3`), consistency and bidirectional traceability (`BP4`), and communication of the agreed design and developed units (`BP5`). The [review profile](checklists/SWE.3.yaml) maps each practice to checks and records the four corresponding information items. [VDA QMC PAM 4.0, §4.4.3](https://vda-qmc.de/wp-content/uploads/2023/12/Automotive-SPICE-PAM-v40.pdf#page=49)

## ISO 26262 ASIL B methods and properties

At intake, record the Part 6 clause 8.3 inputs, including the development environment, refined HSI, architecture, allocated software safety requirements and applicable configuration or calibration data. The accepted TIM order records QM scope with ASIL B methods used as engineering practices. For a safety-related unit, check that its design and implementation satisfy its actual allocations and agree with the architecture and applicable HSI under 8.4.2. Under 8.4.4, describe the internal design and behavior in enough detail to implement it. Assess the coding and modelling guidelines and development environment against the applicable Table 1 topics under 5.4.3. [ISO 26262-6:2018](https://www.iso.org/standard/68388.html)

Under ISO 26262-6:2018 clause 8.4.3, the detailed design should demonstrate consistency, comprehensibility, maintainability and verifiability. Table 5 rates natural language and informal notation `++` for ASIL B. The proposal combines precise natural-language unit specifications with PlantUML, the selected UML notation. Semi-formal UML has a `+` rating in this table. [ISO 26262-6:2018](https://www.iso.org/standard/68388.html)

Clause 8.4.5 checks whether the implementation preserves execution order, interface consistency, correct control and data flow, simplicity, readability, robustness, suitability for modification and verifiability. Table 6 gives eight ASIL B `++` ratings. They cover a single entry and exit, avoidance of dynamic objects or creation-time checks, initialization, avoiding reuse of variable names, limiting pointer use, avoiding implicit conversions, making control and data dependencies visible, and avoiding unconditional jumps. [Unit checklist](checklists/SWE.3-units.yaml)

Bind each applicable property to the allocated software requirements, architecture and HSI. Record the selected method and the reason it meets the objective. For a justified alternative, the independent inspector evaluates the evidence under clause 4.3. Tool evidence has the scope of its checked rules and configuration. The package carries the design specification under 8.5.1 and the unit implementation under 8.5.2. [ISO 26262-6:2018](https://www.iso.org/standard/68388.html)

## First implementation slice

Qualify the normal work-order route on a bounded TIM slice with a multi-operation HAL unit and an LL unit. Declare the pilot scope and retain a disposition for the rest of the accepted operation inventory. Produce and render the unit designs, check their USPECs and then reconcile the vendor code. Obtain independent item, unit and whole-design verdicts on the frozen revisions. Rework one finding and verify that the affected unit and any dependent consumers reopen while an unrelated approved unit keeps its original receipt. Use the existing Feature 025 qualification for any local source correction.

Exercise the normal SWE.4 test planner on that handoff. An Init item and a DeInit item in the same unit must resolve to their respective C operations, with expected results from their own approved USPECs. The planner binds each item to its declared operation or unambiguous EARS subject. An ambiguous grouped item is returned to its author. The test trace checker verifies the call to that bound operation. [SWE.4 test planner](../../factory/python/forge_factory/inspection/uspec_plan.py)

The [TIM base-lifecycle example](examples/TIM-base-lifecycle.puml) shows how two public functions can share one unit with separate USPEC items and C symbols. TIM SWE.2 order 19 allocates `SWR-005`, `SWR-006`, `SWR-007` and both operations to `HAL_TIM / SC_TIM_10`. The three illustrative USPECs below each specify one outcome. The complete specification also needs separate sourced obligations for the other observable effects shown in the behavior view.

```markdown
## SWU-HAL-01: Base timer lifecycle
- SWC: HAL_TIM
- Functions: HAL_TIM_Base_Init, HAL_TIM_Base_DeInit
- **USPEC-HAL-01-01** When initialization succeeds for a valid handle and base configuration, the HAL_TIM_Base_Init function shall set htim->State to HAL_TIM_STATE_READY before returning. Traces: SWR-005
- **USPEC-HAL-01-02** If htim is NULL, then the HAL_TIM_Base_Init function shall return HAL_ERROR. Traces: SWR-006
- **USPEC-HAL-01-03** When deinitialization succeeds for an initialized handle, the HAL_TIM_Base_DeInit function shall set htim->State to HAL_TIM_STATE_RESET before returning. Traces: SWR-007
```

The current local LL author enumerates one unit per SWE.2 function and assembles code before rendering the detailed design. Keep that route available for previously issued work orders. The grouped vendor path will need an explicit profile and adapter to the accepted SWE.2 PlantUML evidence and trace inventory. The existing trace parser accepts multiple function names per unit and can be reused with the versioned grouped-unit mapping. See the [local LL author](../../factory/python/forge_factory/lrtx/swe3.py), [trace tooling](../../factory/python/forge_factory/inspection/swtrace.py) and [vendor recovery plan](plan.md).

The first implementation slice verifies the SWE.2 receipt, full inspection and frozen work products. It can also check an authored unit map against the accepted operations and their SWC ownership. Run the read-only preflight with the producing order's architecture directory. For an optional unit map, use a JSON object with a `units` list. Each unit supplies `id`, `component`, `responsibility` and `operations`, and the map covers every accepted operation in scope exactly once.

```bash
PYTHONPATH=factory/python python3 -m forge_factory.lrtx.swe3_handoff \
  /path/to/accepted-swe2-order/architecture --unit-map /path/to/units.json
```

## Workshop evidence

| Input | Evidence used |
| --- | --- |
| 19 June detailed-design workshop transcript from the extracted `Downloads_1` folder | 13:40 on HAL function families, 33:21–35:47 on typed static design and operation mappings, 43:43–44:53 on coherent interface ownership, 45:09–49:54 on USPEC and requirement trace, 50:42–53:30 on unit-level behavior views. |
| 23 June static workshop and the SWE.2 dynamic workshop transcripts in `Downloads_1.zip` | Component responsibilities and interactions remain the architectural input. SWE.3 adds typed input and output contracts, internal unit behavior and testable detail. |
| `Download Updated SWE.3 Workshop Archive.zip` | Six partial excerpts from 19 and 23 June, 7 and 25 September, and 10 and 25 November. The November extracts confirm separate unit specifications, static and dynamic design, implementation, review and traceability. The September extracts connect identified guideline rules with checklist evidence and tool reports. |
| `usart.xml` | EA XMI package `03_SWE3_Software_Detailed_Design` under `UART (LINFLEX)`, including static and dynamic views, HAL and LL decomposition, requirement-to-unit allocation and review areas. The export supplies a design pattern. Target behavior comes from the approved sources for the work order. |

`Downloads_1.zip` is encrypted. The three DOCX files and XMI analyzed here were available as extracted files, with sizes and CRC values matching the archive listing.
