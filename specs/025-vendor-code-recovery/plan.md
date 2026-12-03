# Implementation plan for vendor-code recovery

**Branch** `feat/025-vendor-code-recovery`
**Date** 2026-11-29
**Specification** [Feature 025](spec.md)
**First deployment target** The next qualifying TIM module work order on Omniverse2

## Summary

Add an explicitly selected brownfield mode that recovers requirements from three versioned inputs. Bind normative behavior to the applicable datasheet or reference manual, and use delivered code to substantiate otherwise undocumented software behavior. Use the existing licensed local repair workflow for a reproduced discrepancy. Qualify the full path on a bounded TIM API before setting the option on the next native order.

## Technical context

- Python work-order preparation, structured SWE.1 authoring and independent inspection, and the existing Fabro registry and repair tools.
- The functional TIM module is a frozen STM32CubeN6 CMSIS delivery with two components. Its present functional profile permits SWE.1.
- The owner lane currently holds TIM on CAPA-273. CAPA-279 tracks benchmark values entering normative requirements and records the requested source precedence and local repair.
- Intake and verification must operate offline on the sealed vendor delivery, datasheet, and reference manual. Bench parameters are available to downstream verification.

## Constitution check

- The datasheet and reference manual remain authoritative for device semantics. Resolve documentation applicability and discrepancies through the established authority.
- Keep the delivered baseline and existing signed controls independently verifiable. Qualify the local correction through the existing defect workflow and offline review disposition.
- Keep production author and inspector roles independent. Provide bounded input evidence through the existing versioned skill and MCP interfaces.
- Preserve the normal default behavior of current work orders and qualification of the v0.1 demonstration and v0.3 packager.
- Report an open or blocked outcome for a missing contract, an inconclusive comparison, or failed verification.

## Project structure

- `governance/level.py`, `workorder.py`, `input_readiness.py`, and the work-order contract hold and validate the explicit mode.
- `governance/inventory.py`, `governance/package.py`, and `lrtx/swe1_functional.py` prepare bounded evidence and source-linked requirements.
- `lrtx/review.py` and the functional author and inspector checks enforce the source rule for each requirement and the whole set.
- `brownfield/conformance.py`, `brownfield/gates.py`, and `inspection/defects.py` join verified divergences to the local SWE.3 repair. Reuse the delivery store and change report.
- [Research](research.md), [data model](data-model.md), [evidence contract](contracts/requirement-source.schema.json), and [qualification](quickstart.md) define what must be checked.

## Implementation sequence

1. Add the opt-in work-order and manifest contract. Verify source applicability, sealed inputs, preparation without a benchmark, unchanged input projections under benchmark-only changes, and the normal requirements-led controls. Bind the new source rules to carry and resume identities.
2. Feed the functional author and independent inspector bounded, hash-bound excerpts of the three source classes. Use the vendor delivery store and the existing function index to extract only the affected API bodies. The normal author packet, the rework packet, and whole-set inspection must enforce the same source constraints. Produce a requirement trace and a pending divergence when a document and code disagree.
3. Qualify the native CMSIS SWE.2 path to allocate each recovered requirement and emit machine-checkable expected behavior for the affected API. Implement the conformance handoff within the existing phase and authorization model. Receipt meanings distinguish uncertainty and actual contradictions.
4. Exercise SWE.3 with a defect bound to one function and file in the original delivery. Reject missing or inconclusive conformance evidence and edits outside the approved defect scope. Run the same verifier on the original and correction and run applicable regressions. Use the normal change report and review package.
5. Verify the next TIM work-order specification at its actual scheduled revision. Use independent, registered CAPA-273 evidence and the existing owner promotion and window process. Enable the mode and its phase scope only when those admission and end-to-end checks pass.

## Complexity tracking

The functional work-order guard stays in place until the SWE.2 output and SWE.3 CMSIS conformance path can prove the required behavior. The Forge-style `FIX_ALLOWED` tests establish shared repair controls. Qualification of the new vendor-code workflow needs its own real CMSIS control and independent verification on both copies.
