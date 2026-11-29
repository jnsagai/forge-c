# Feature specification for vendor-code recovery

**Feature branch** `feat/025-vendor-code-recovery`
**Created** 2026-11-29
**Status** Draft
**Related incident** CAPA-279
**Input** Generate ASPICE software work products from frozen vendor code, its datasheet, and its reference manual. Where the code diverges from those documents, use the documented behavior and correct the specific issue on a local copy during SWE.3.

## User Scenarios & Testing

### User Story 1 - Recover requirements and architecture for a vendor delivery (Priority P1)

An engineer selects vendor-code recovery for a work order and supplies the delivery, datasheet, reference manual, and in-scope APIs. Forge-C produces SWE.1 requirements and SWE.2 architecture evidence with source references. Observable software behavior supported solely by the delivery can be traced to the code that implements it. The datasheet and reference manual govern documented behavior for the selected device and revision.

**Independent test** Take a small delivery with a documented peripheral behavior and a separate software API behavior visible only in the source. Generate and inspect both work products. Change only the simulation and test settings, repeat with the same sources, and compare requirement statements and source references.

**Acceptance scenarios**

1. Given a delivery and matching documents, when Forge-C derives an in-scope behavior, then the published requirement links to the source location, source revision, and applicable API.
2. Given a hardware behavior covered by an applicable document, when the same behavior is also observed in code, then the requirement follows the document and the code is evidence of conformance.
3. Given an API behavior supported by vendor code where the documents are silent, when its behavior is established for the work-order scope, then the requirement links to the code and identifies it as observed software behavior.
4. Given a change confined to a benchmark, simulation setting, test fixture, or test result, when the same sources are analyzed, then the requirements and source links are identical.

### User Story 2 - Record a document-to-code divergence (Priority P1)

An engineer can see where the vendor implementation differs from the documented behavior, which requirement is affected, and what the local repair must accomplish. The recovered architecture identifies the affected software element and records the divergence while the code is still as delivered.

**Independent test** Provide a delivered function whose behavior visibly contradicts the reference manual. Generate SWE.1 and SWE.2 and inspect the resulting requirement and defect.

**Acceptance scenarios**

1. Given an applicable document and code that conflicts with it, when Forge-C reviews the sources, then the requirement follows the document and a defect records the expected and observed behaviors, the affected API, and both source locations.
2. Given inconsistent documentation applicable to the same target, when the sources cannot establish the intended behavior, then Forge-C records the conflict as an open engineering decision before any repair.
3. Given incomplete evidence for a suspected discrepancy, when Forge-C cannot reproduce the difference, then the discrepancy remains unverified with its available evidence.

### User Story 3 - Repair the scoped defect in SWE.3 (Priority P1)

An engineer selects the local repair option for a vendor delivery. Forge-C corrects the verified document-to-code divergence in an isolated copy during SWE.3 and produces the change evidence for review.

**Independent test** Reproduce the same discrepancy on the original delivery, authorize a local repair for its affected API, and compare the tested repair with the original fingerprints and behavior.

**Acceptance scenarios**

1. Given a verified divergence and a work order authorized for local repair, when SWE.3 corrects it, then the patch is linked to the defect and its document-backed requirement. The patch stays within the scope justified by that defect.
2. Given the original and corrected copies, when the same independent check runs, then it reproduces the defect in the original and confirms the documented behavior in the correction. Applicable regression checks pass.
3. Given a protected or unrelated edit, a failed regression, or a missing repair authorization, when the candidate reaches review, then the defect stays open and the package records the blocker and available evidence.

### Edge cases

- A datasheet or manual for a different device or revision leaves the disputed behavior unresolved until applicability is established.
- A behavior can be documented for one instance or configuration only. The requirement carries that scope and the repair checks the same configuration.
- A proposed patch affects multiple functions. Each affected function needs evidence linking it to the specific verified defect.
- A later delivery changes a source file or document cited by a recovered requirement. The affected trace and verification evidence are revalidated.
- A frozen work order records a discrepancy and retains its normal review flow. Local repair is selected when the work order is created.

## Requirements

### Functional requirements

- **FR-001** Forge-C MUST support vendor-code recovery as an explicit work-order option and identify the delivery, applicable datasheet, applicable reference manual, target revision, and API scope.
- **FR-002** Generated requirements in this mode MUST have provenance from the vendor code, datasheet, or reference manual. Evidence for a generated requirement MUST identify the source version and specific location.
- **FR-003** The applicable datasheet and reference manual MUST take precedence over conflicting vendor code. Software behavior outside document coverage MAY be recovered from the code when the behavior and scope can be established from the delivery.
- **FR-004** Simulation models, test benches, benchmarks, test cases, and measurements MUST provide verification evidence. Their inputs and results MUST be excluded from requirement derivation and normative trace links.
- **FR-005** Forge-C MUST produce linked SWE.1 requirements, SWE.2 architecture, and SWE.3 detailed design and unit construction records for the vendor-code recovery work order.
- **FR-006** A document-to-code divergence MUST create a traceable defect containing the requirement reference, affected API and configuration, expected behavior, observed behavior, and supporting source locations. An unresolved conflict between authoritative documents MUST be recorded for an engineering decision.
- **FR-007** A verified divergence MAY authorize a SWE.3 correction under the existing local repair mode. The delivered original MUST remain available with its intake fingerprints. The correction MUST be linked to the defect and bounded to its affected behavior.
- **FR-008** A local correction MUST demonstrate the failure against the original, pass the same independent check against the corrected copy, and pass applicable regression checks before it can be packaged as a verified correction.
- **FR-009** The review package MUST include the source references, defect, local diff, before-and-after fingerprints, and check results. Unresolved scope, evidence, or verification gaps MUST be recorded with a blocked disposition.

### Key entities

- **Versioned source** The delivered source code, datasheet, or reference manual, with identity, revision, and applicability.
- **Recovered requirement** The required behavior, API scope, and source locations.
- **Divergence** The documented and observed behaviors, their evidence, and the affected requirement and software element.
- **Local correction** The defect-bound change, original and corrected fingerprints, and independent test results.

## Success criteria

### Measurable outcomes

- **SC-001** Every requirement in the pilot has a verifiable source reference in one or more of the three allowed source classes.
- **SC-002** Changing or omitting bench settings for the same pilot inputs changes zero requirement statements and zero normative source links.
- **SC-003** Each of three pilot controls has the expected disposition for document agreement, confirmed code divergence, and unresolved disagreement between authoritative documents.
- **SC-004** The pilot correction has one linked defect, a failing original and passing corrected check, passing applicable regressions, and zero edits outside the approved defect scope.
- **SC-005** The existing requirements-led and frozen-delivery controls pass their normal acceptance checks when the new option is absent.

## Assumptions

- The option applies to functional recovery for vendor deliveries. Existing owner-approved safety allocations and release authority are governed by their established processes.
- The first qualification uses one bounded driver API slice with sealed vendor code and device-specific documentation. The TIM pilot is a candidate for qualification.
- Local correction uses the existing `FIX_ALLOWED` brownfield mode. The functional pilot currently runs SWE.1, so the new option needs to integrate the SWE.2 and SWE.3 work-product path before end-to-end qualification.
