# Implementation plan — Staged SWE.4

## Technical context and constraints
Use Python factory runtime, existing native Fabro graph and tools, structured versioned role packets, GoogleTest or compatible existing C harnesses, CMake/GCC/Clang, Cppcheck and LLVM coverage. All factory implementation is module independent. Production toolchain migration is offline and conditional on installed editions, licenses and qualification. Do not deploy from this draft PR.

## Architecture and decisions

- Reuse the native verified SWE.3 handoff and existing work-order creation, staged execution, evidence and defect mechanisms. A new stage route identifies the exact scope, with legacy routes preserved.
- Reuse the existing USPEC allocation, oracle artifact, stable test IDs, model packet builder and independent structured task runner. Implement a versioned unit-test specification as typed pseudocode and a Codebeamer-compatible export from the same record.
- Pre-execution inspection is explicit. Deterministic compilation reuses the same host test build backend as actual execution without running the binary. Actual tool execution runs only after every included test has a valid independent review.
- Coverage-generated tests are additional cases and must use the same design and approval stages. Unsupported coverage or target-only behavior is retained as a gap. Existing verified code correction routing is used rather than mutating the source from SWE.4.
- Independently review immutable case specifications and compiled test implementations, and inspect complete unit evidence before whole-module disposition. Bind every completed scope receipt to its exact work order and evidence bytes.
- Floor cards project receipts from a versioned staged order with fixed inventories. Use familiar card widgets and real evidence, preserve legacy views and prevent a false 100%.
- Preserve approved semantics and permit justified deviations under the existing policy; no automatic safety waiver.

## Constitution check
Principles I–XI are satisfied by authoritative oracles, independent role separation, existing MCP grants, no commercial runtime requirement, actual tool measurements, defect-bounded review and cross-module fixtures. No release or GPU promotion is part of this PR.

## Detailed implementation plan
1. Freeze specification, interface contracts and per-case validation. Peer review the approved design.
2. Extend UT ID support and add compile-only unit verification operation using actual host backend.
3. Implement standardized specification model, safe renderer, per-case packets, validation and exports.
4. Implement staged admission/dispatch and shared evidence controller. Wire real compilation, execution, static/coverage checks and independent reviews.
5. Integrate exact reuse, rework and final disposition with existing mechanisms. Explicitly record unavailable prerequisites.
6. Project ten floor cards, tests and regression suite. Qualify model-free fixtures with two module shapes. Review implementation and open draft PR with actual evidence.

## Concrete implementation and qualification

See [qualification and Goldfish resolution](qualification.md) for exact entry points, evidence, current implementation limits and unresolved gates.
