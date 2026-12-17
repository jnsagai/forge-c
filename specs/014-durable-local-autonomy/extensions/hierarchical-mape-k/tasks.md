# Hierarchical MAPE-K tasks

**Revision 0.1 · Execution status.** The checklist follows the [approved architecture](architecture-baseline.md) and [implementation plan](plan.md). Completion requires the linked verification evidence.

| Task | Work and completion evidence | Prerequisite |
| --- | --- | --- |
| HM-T01 | Record the exact EGM design digest and explicit owner architectural decision. Verify the SHA-256 against the frozen review copy. | Architecture approval |
| HM-T02 | Verify every requirement and contract reference in this extension and run the existing static design checks. Record actual results in PR #59. | HM-T01 |
| HM-T03 | Select and verify the private two-role CPU runtime and existing authoritative admission bindings. Capture context, placement, identity and rejection evidence. | R2-B01/B03 review and authorized venue |
| HM-T03a | Verify the [grouped preparation record](native-grouped-role-context.md) with the native producer, publication failure controls, and existing token-budget and assurance consumers. Retain the current grouped-admission hold. | Accepted upstream inputs and scoped preparation review |
| HM-T03b | Bind the grouped Author and Inspector to the admitted job through the existing role context. Verify both registered capabilities and the effective native CPU runtime. | HM-T03a, HM-T04 private launch interface, and authorized compute venue |
| HM-T04 | Verify private worker-to-Fabro-to-order closure with loss, ambiguity, restart, expiry and cancellation controls. | HM-T03 and reviewed C02 |
| HM-T05 | Build the scoped provenance hook and trusted comparison adapter. Verify emitted-byte and exact-tree mismatch controls. | HM-T04, R2-B02/B04 review and scoped approval |
| HM-T06 | Verify native matched accounting, seeded outcomes and full positive handoff with incomplete and invalid cohorts. | HM-T05 |
| HM-T07 | Register and run EXP-001 with exact scope, roles and frozen cases. Record only the measured outcome from the independent evidence. | HM-T06 and signed trial manifest |
| HM-T08 | Reproduce independent offline HET-R0 evidence on pinned PR #60. | Isolated deterministic fixture and approved offline scope |
| HM-T09 | Review and implement the existing reader attachment boundary and worker ownership integration with failure and rollback controls. | HM-T08, R2-B05/B06 review and scoped approval |
| HM-T09a | Verify a prepared private order and native stage entry. Review, implement and qualify the [same-order detachment contract](het-reader-detachment.md) using isolated status/history, fresh Inspector packets and forced interruption. | HM-T08 and independent readiness of the isolated boundary |
| HM-T09b | Qualify managed worker ownership, bounded cancellation, durable publication and cumulative restart accounting. [Signed enrollment and first reservation](../../../../evidence/egm-hierarchical-mape-k/r3-het/worker-reservation-stage9.md) covers HET-V03d–f. The [private managed wait gate](../../../../evidence/egm-hierarchical-mape-k/r3-het/worker-invocation-stage9.md) covers HET-V03g–i. The [absolute deadline verification](../../../../evidence/egm-hierarchical-mape-k/r3-het/worker-deadline-stage9.md) covers HET-V03j–l for the native awake-host wait and standalone guest power and clock controls. Budgeted checker execution, integrated expiry and publication, cumulative restart accounting and attempt settlement remain open. | HM-T08 and R2-B06 resolution |
| HM-T09b.1 | Verify the [worker publication contract](het-worker-publication.md) with an actual worker exit, a durable attempt receipt, and evidence lookup from the native Inspector projection. | HM-T08 and independent readiness of HET-V03a–c |
| HM-T09c | Bind the attachment to an authenticated private native launch, including both generated workflow files, and verify authority through publication. | HM-T09a/b, private launch and R2-B05 resolution |
| HM-T10 | Qualify the isolated mixed workload and applicable downstream promotion, rollback and knowledge evidence. | HM-T09 or applicable EXP-001 outcome, existing admission and separate stage grants |

HM-T03a has [grouped preparation evidence](../../../../evidence/egm-hierarchical-mape-k/r3-native/targeted-review.md), and HM-T08 has the [offline replay evidence](https://github.com/jnsagai/forge-c/pull/60). The private native fixture qualified [HM-T09a](../../../../evidence/egm-hierarchical-mape-k/r3-het/reader-stage9-review.md#het-v02ac-completed-in-the-isolated-native-scope). [HM-T09b.1](../../../../evidence/egm-hierarchical-mape-k/r3-het/worker-publication-stage9.md) qualifies process exit and replay. The remaining runtime and managed integration tasks require their listed prerequisites. HM-T10 remains subject to each phase's independent decision and authority.
