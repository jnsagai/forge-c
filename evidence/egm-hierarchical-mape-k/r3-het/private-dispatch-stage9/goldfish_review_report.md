# Goldfish Annotated Review Report

**Target** [Private dispatch implementation plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-dispatch.md#detailed-implementation-plan), Stage 9.
**Reviewed design** c3e7f3baf46e295d790d7c5582604e53c8c9bd51.
**Reviewed combined source** c0a867171ea2cc16471511aa8e9c6ee3d75adc66.
**Disposition** Both technical personas held B2 implementation. The Style persona held the document pending evidence and scope corrections. All three used fresh contexts and the installed EGM 0.2.0 bundle.

## Prioritized Findings and AI Suggestions

| Issue and EGM reviewers | Severity | Affected scope and rationale | AI suggestion and applied edit |
| --- | --- | --- | --- |
| 1 · Codebase Details, Implementation Readiness, Style | Blocker | B2.1 lacked a private Conductor entry point and migration owner. The scheduler and ordinary launch paths could act on the same queued work. | PROPOSE FIX. Name the Conductor flag, additive Store migration, persisted scope marker, private scheduler filter and default route exclusions. Keep configuration selection distinct from the existing signed authority. |
| 2 · Codebase Details, Implementation Readiness | Blocker | B2.2 split the claim and nonce. A crash could leave a missing liveness reservation, or leave execution adopted with an incomplete queue projection. | PROPOSE FIX. Specify one queue claim transaction, immutable attempt digest, existing execution CAS, same-nonce recovery and an idempotent AFO projection. Test every separate commit boundary. |
| 3 · Codebase Details, Implementation Readiness | Blocker | B2.3 could use ordinary runtime adoption, deadline handling or shutdown. Unscoped terminal evidence could release a marked job, and there was no neutral final work-order disposition. | PROPOSE FIX. Define the existing owners for exact observation, cancellation under the original lock, STOP/deadline route and provider quiescence. Tie the existing neutral qualification result to the exact native receipt. The cancellation probe establishes the observed lowercase kind and reason. |
| 4 · Codebase Details, Implementation Readiness | Blocker | B2.2 and B2.3 could use a generic journal result or a separate check and append. Recovery did not distinguish an unstarted effect from an ambiguous one. | PROPOSE FIX. Define the specific non-replayable journal key, deterministic receipt, allowed prior states and locked check plus append. Require current exact observation again after a crash. |
| 5 · Codebase Details, Implementation Readiness | Blocker | A gateway caller can provide an explicit execution binding. Native-ID adoption guards alone leave an alternate request path. | PROPOSE FIX. Route both product lookups and direct reserve/start checks through the stored scope. Require and verify a finite no-inference mission. |
| 6 · Codebase Details, Implementation Readiness, Style | Blocker | The launch prerequisites did not identify enrolled worker custody, the original lock, tool ownership or kernel egress controls. The rehearsal blocked an observed analytics connection using a port rule. | PROPOSE FIX. Pin worker enrollment, existing grant and verification methods, original operations fence and private environment. Require compatible host UID ownership, exact namespace evidence and controlled IPv4 and IPv6 egress before venue qualification. |
| 7 · Implementation Readiness, Style | Major | Verification needed explicit departure and terminal oracles, an independently live peer and clear fixture versus operational authority. Evidence text needed to distinguish fixture results from implementation. | PROPOSE FIX. Specify exact state assertions and private peer on an independent store, proof requirements for release, and separate operational approval. Pin earlier evidence to its assessed phase. |
| 8 · Style | Nit | Historical open-state language obscured which evidence was superseded by later intake and observer results. | PROPOSE FIX. Anchor earlier observations by revision or phase and link the new cancellation evidence. |

The edits follow the owner's standing auto-accept instruction for proposed review fixes. The single Stage 9 re-audit determines whether the revised implementation plan clears the material findings. The linked fixtures use disposable identities and produce qualification evidence for their stated scope.

[Implementation plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-dispatch.md) · [Native rehearsal and cancellation evidence](../private-launch-stage9.md)

## Bounded Stage 9 re-audit

The Codebase Details and Implementation Readiness Goldfish reviewed revision `a8f83c1b510fc9a71566ab645ebe19df3927d232` against combined source `c0a867171ea2cc16471511aa8e9c6ee3d75adc66`. Both held the full B2 adapter and cleared the transaction-body extraction as a separately implementable change. This consumes the re-audit for that revision. The unresolved findings prevent implementation of the affected B2 components. Revision 0.3 records the proposed decisions for subsequent scoped increments.

| Residual finding | Impact and source | Proposed decision in revision 0.3 |
| --- | --- | --- |
| Route identity first stored too late | BLOCKER. `queue.Store.submit` creates a selectable order before `Store.admit`. | Store checked private scope and canonical envelope digest in the transaction that creates the order. Exclude marked work before ordinary selection. |
| Scheduler takeover and partially committed intent | BLOCKER. `Store.acquire_lease` advances the epoch for a new owner. `Executions.dispatch_intent` expects a reserved record. | Allow fenced same-nonce rebinding only before a proved absent journal entry. Reuse an existing exact dispatch-intent record. Test stale-owner and terminal-projection interruptions. |
| Provider contact before request admission | BLOCKER. `llm_gateway.py` can measure an explicit execution request against the provider before calling `request_admission.reserve`. | Refuse scoped bindings before provider discovery and measurement, with reserve and start retaining their independent backstops. |
| Original journal custody and confirmation join | BLOCKER for Readiness and Major for Codebase Details. `CREStore` normally opens by path with creation and migrations. An ordinary pending effect has a null receipt. | Bootstrap once. Open the already enrolled journal with creation disabled and original identity checked. Bind the pending receipt before the external effect. |
| STOP before execution liveness exists | BLOCKER. Ordinary watchdog and STOP construct default stores and use execution rows to decide terminal shutdown. | Add explicit private route selection and original lock verification to these existing entry points. Include private commands and partial reservations in effective STOP. Cancel only the exact persisted execution. |
| Stale intake receipt and terminal projection gap | BLOCKER. The native intake receipt binds stage and order evidence. It does not carry the Fabro run identity. A fully settled execution can still have an open order after a crash. | Verify an empty slot before send and join the fresh receipt to exact native intake evidence. Rescan incomplete order and attempt closure even after execution release. |
| Cancellation ceiling and authority after revocation | MAJOR. Existing retry counts do not cap cancellation POSTs. | Persist bounded cleanup attempts for the original signed job and keep the lease on ambiguity. |
| Finite mission and native budget | MAJOR. The AFO fixture registers a mission separately and the native order has its own existing resume budget gate. | Derive the exact stable mission from checked scope, verify the existing mission and native resume limits, and hold before launch on mismatch. |

### Independent queue change

Commit `53b214ac` extracted the existing attempt transition body into a helper that accepts the caller's open transaction. The original public method still opens its own transaction and invokes the same FSM, schema and event checks. The change supplies the atomic private claim with a reusable primitive. It neither creates scoped commands nor enables dispatch. The existing queue and reconciliation suites passed all 24 cases. JUnit SHA-256 `eef0edb14550b7b8c928f13908b6126854738aa47bb1bf20bd5e113e2690abc7`.

The final draft branch at `db953655` passed all 87 selected cases inside a loopback-only namespace, including the two disposable authenticated Fabro integrations. The selection covers the queue, reconciliation, ordinary recovery, CRE dispatch admission and Phase A observer. JUnit SHA-256 `7d03a98f31714703d5c35a2539bd94fea7c05b804a3e14a23e2cff24f0ba4cda`. The static design suite passed 15 checks and SDD-1 verified all 14 requirement references.

The [OCI fixture](../private-launch-stage9.md#ownership-preserving-loopback-venue) cleared the environmental check for sealed intake transport after the re-audit. The scoped adapter and EXP-001 still require their own implementation and verification.
