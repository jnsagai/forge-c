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

| Step | Smallest reviewable increment | Evidence to save |
| --- | --- | --- |
| Verify intake | One accepted baseline or one inherited finding | Original SWE.1 and SWE.2 receipts, exact input hashes and the source or assumption record. |
| Allocate responsibilities | One software unit or interface operation | Owning SWC, responsibility, operation and helper inventory, dependencies, and variant applicability. |
| Specify static and dynamic design | One unit contract or behavior scenario | Typed interfaces and ranges, data and state ownership, source-linked PlantUML behavior, and decisions. |
| Refine software requirements | One USPEC item | Named unit and operation, trigger and expected result, applicable branches and links to the accepted SWR and SWE.2 model elements. |
| Construct or reconcile | One implementation symbol or verified defect | Exact source locator and fingerprint, code trace, construct or preserve decision, and any scoped local patch. |
| Verify the candidate | One deterministic check result | Tool version, inputs, exact design and code hashes, result and bounded gaps. |
| Inspect and accept | One independent verdict or phase acceptance record | Original inspector identity, checklist and evidence digests, findings and closure conditions, and final disposition. |

Freeze every completed increment against its evidence and dependencies. Carry forward an independent PASS when the unit or item ID, inputs, checklist and inspector configuration are compatible and the evidence and its dependencies match. A change to a shared public contract, type, resource or timing assumption reopens its consumers. Preserve the source receipt of every reused verdict. On a finding, the author records the expected correction, the change, evidence of closure and adjacent checks before moving to the next item. The inspector independently closes findings. Continue rework when quality progress is verified.

The author renders each detailed-design PlantUML file through the Forge-C docs MCP tool. If rendering fails, the author uses the compiler diagnostic to repair the affected file and retries within the existing author budget. The freeze gate independently renders the final work products, including supplemental diagrams. Inspection starts after this check passes. If the author cannot resolve a render failure, keep the draft and report the compiler diagnostic.

The [SWE.3 review profile](checklists/SWE.3.yaml) assigns checks to individual units and to the whole detailed design. Its progress stages give the floor the countable work for each cell. The [shared process policy](../../config/factory/process-acceptance-policy.yaml) supplies the ASPICE threshold and default automatic handoff, with manual rework available as an operator setting. A score above threshold supports pass with findings only after the recorded quality loop reaches its stopping condition, the mandatory evidence passes and the remaining findings qualify for carry-forward.

## Source precedence and implementation

The pinned datasheet and reference manual govern documented device behavior. The delivered code supplies evidence of implementation and software behavior outside the coverage of those documents. Preserve the accepted SWE.1 and SWE.2 baselines. Carry justified upstream assumptions with their original finding IDs and revalidation steps. Record unresolved document applicability or contradictory authorities as engineering findings with the affected scope kept conditional.

Build an explicit chain from **SWE.1 SWR → SWE.2 component, operation, scenario or constraint → SWE.3 unit and USPEC → C file and symbol → SWE.4 verification input**. Each link resolves in both directions. Use Doxygen annotations where the trace profile applies. For frozen vendor files, use the existing [brownfield code trace map](../../factory/python/forge_factory/brownfield/trace.py) to bind exact external source locators and hashes. Build and simulation are verification sources. Carry approved allocations and record timing, CPU, stack, static RAM and flash estimates with their methods and configuration.

Keep the original delivery immutable. If the work order permits a local `FIX_ALLOWED` repair and conformance evidence verifies a document-to-code divergence, correct the affected behavior in an isolated copy. Bind the repair to the normative reference, accepted requirement, architecture element, unit and allowed code scope. Reproduce the original failure, verify the corrected copy with the same independent check and run applicable regressions. Use the inspected final code revision when freezing or rebuilding the as-built detail design.

## Defensive C and allocated safety mechanisms

For each applicable operation, record pointer direction, nullability and bounds, allowed input and output domains, and the specified result on success and failure. Distinguish an output-only parameter from an in/out parameter. Record conditions that relate otherwise valid values and any allocated data-integrity check. Cite the accepted requirement, architecture or HSI that defines the condition and reaction. Model behavior-affecting guards and reactions in PlantUML and link the code and USPEC to them.

Use the deterministic defensive C report to review covered source constructs. Review guard placement, aliasing, arithmetic behavior and failure reactions using appropriate control-flow or data-flow evidence and the approved unit contract. Link applicable boundary cases, individually valid but inconsistent inputs, and corrupted data to SWE.4 verification objectives with expected results. Report deviations in frozen vendor code against the original delivery and route local changes through the existing defect authorization.

## Automotive SPICE SWE.3

The 4.0 base practices cover static design (`BP1`), dynamic design (`BP2`), unit construction (`BP3`), consistency and bidirectional traceability (`BP4`), and communication of the agreed design and developed units (`BP5`). The [review profile](checklists/SWE.3.yaml) maps each practice to checks and records the four corresponding information items. [VDA QMC PAM 4.0, §4.4.3](https://vda-qmc.de/wp-content/uploads/2023/12/Automotive-SPICE-PAM-v40.pdf#page=49)

## ISO 26262 ASIL B methods and properties

Under ISO 26262-6:2018 clause 8.4.3, the detailed design should demonstrate consistency, comprehensibility, maintainability and verifiability. Table 5 rates natural language and informal notation `++` for ASIL B. The proposal combines precise natural-language unit specifications with PlantUML, the selected UML notation. Semi-formal UML has a `+` rating in this table. [ISO 26262-6:2018](https://www.iso.org/standard/68388.html)

Clause 8.4.5 checks whether the implementation preserves execution order, interface consistency, correct control and data flow, simplicity, readability, robustness, suitability for modification and verifiability. Table 6 gives eight ASIL B `++` ratings. They cover a single entry and exit, avoidance of dynamic objects or creation-time checks, initialization, avoiding reuse of variable names, limiting pointer use, avoiding implicit conversions, making control and data dependencies visible, and avoiding unconditional jumps. [Unit checklist](checklists/SWE.3-units.yaml)

Bind each applicable property to the allocated software requirements, architecture and HSI. Record the selected method and the reason it meets the objective. For a justified alternative, the independent inspector evaluates the evidence under clause 4.3. Tool evidence has the scope of its checked rules and configuration. The package carries the design specification under 8.5.1 and the unit implementation under 8.5.2. [ISO 26262-6:2018](https://www.iso.org/standard/68388.html)

## First implementation slice

Use one bounded TIM responsibility with a small operation family and complete, accepted upstream trace. Configure the unit map and produce one static unit view, one behavior view where applicable, the unit specification and code bindings. Exercise the normal intake, tooling, independent inspection and checkpoint path. Demonstrate that a change to one unit leaves an unrelated unit reusable and reopens its actual consumers. Use the existing Feature 025 qualification for any local source correction.

The [TIM base-lifecycle example](examples/TIM-base-lifecycle.puml) shows how two public functions can share one unit with separate USPEC items and C symbols. It uses `SWR-005`, `SWR-006` and `SWR-007` from `BL-SWE.1-003` and the delivered `HAL_TIM_Base_Init` and `HAL_TIM_Base_DeInit` bodies. Its SWE.2 references illustrate the proposed mapping and require confirmation against the accepted architecture receipt before reuse in a real order.

```markdown
## SWU-HAL-01: Base timer lifecycle
- SWC: HAL_TIM
- Functions: HAL_TIM_Base_Init, HAL_TIM_Base_DeInit
- **USPEC-HAL-01-01** On a valid handle and base configuration, HAL_TIM_Base_Init invokes platform initialization only in RESET, configures the time base, sets the handle READY and returns HAL_OK. Traces: SWR-005
- **USPEC-HAL-01-02** On a NULL handle, HAL_TIM_Base_Init returns HAL_ERROR before accessing the handle. Traces: SWR-006
- **USPEC-HAL-01-03** On an initialized handle, HAL_TIM_Base_DeInit issues the peripheral disable, invokes the platform deinitialization callback, resets the channel and handle states, and returns HAL_OK. Traces: SWR-007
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
