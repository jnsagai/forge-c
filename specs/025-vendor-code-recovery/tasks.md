# Tasks for Feature 025

## Setup and foundation

- [ ] T001 Pin the Omniverse2 target revision and verify the legacy regression environment for `specs/025-vendor-code-recovery/quickstart.md`.
- [ ] T002 Add the opt-in work-order, manifest, readiness, and resume contract in `config/schemas/workorder/swe1-block.schema.json`, `governance/level.py`, `workorder.py`, `input_readiness.py`, and `brownfield/resume.py`.

## Recovered requirements

- [ ] T003 [US1] Test real TIM intake, normative inputs, source identity, and independence from bench settings in `factory/python/tests/test_f025_vendor_recovery.py`.
- [ ] T004 [US1] Build bounded source evidence from frozen code and applicable docs in `governance/inventory.py` and inject it into the existing functional author and inspection packets.
- [ ] T005 [US1] Enforce the allowed source identities and locators across `lrtx/swe1_functional.py`, `lrtx/review.py`, and `assurance/swe1_functional_checks.py`. Retain legacy role references and carry rules.

## Document-to-code divergence

- [ ] T006 [US2] Qualify the functional-to-CMSIS architecture handoff and corresponding conformance records in `brownfield/conformance.py` and `workflow/builder.py`.
- [ ] T007 [US2] Bind a document-backed contradiction to one affected requirement, API, and sealed source. Verify the document-agree, code-only, and inconclusive controls in the Feature 025 suite.

## Scoped local repair

- [ ] T008 [US3] Enforce the one-defect write and diff boundary, before/after conformance, and independent regression in `brownfield/gates.py`, `brownfield/verify.py`, and `inspection/defects.py`.
- [ ] T009 [US3] Run the seeded CMSIS repair acceptance and negative tests in the Feature 025 suite.

## Next TIM work order

- [ ] T010 Qualify the exact candidate through the owner gate with the registered RPR-273 test and verify next-order admission.
- [ ] T011 Apply the qualified mode to the next TIM work order and verify the sealed launch revision and configuration.

The dependencies are T001 → T002 → T003–T005 → T006–T007 → T008–T009 → T010–T011. Existing no-model baseline tests can run while a later work package is prepared.
