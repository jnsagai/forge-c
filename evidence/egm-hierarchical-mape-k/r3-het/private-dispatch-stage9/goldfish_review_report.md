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
