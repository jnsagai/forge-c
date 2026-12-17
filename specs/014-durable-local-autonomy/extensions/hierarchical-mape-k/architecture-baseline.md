# Hierarchical MAPE-K architecture baseline, revision 1

The Forge-C owner approved the architecture decisions on 2026-12-17 after reviewing the options to approve the architecture with increments held or review the execution contracts first. The reply was “eu aprovo”. Approval covers the architecture decisions with the reviewed blockers still open.

The reviewed design is `805a82e0c078249a117f91495f2f1423e7c6e33d`, SHA-256 `3dc41c7b891ef36f6bc54c7bc013b83f2cab4facf09c2dc14f8f2e6edabaadbb`. The [reviewed design](../../../../docs/designs/forge-c-hierarchical-mape-k.md) and its [frozen review copy](../../../../evidence/egm-hierarchical-mape-k/r2/design-as-reviewed.md) have identical bytes. The [first review and resolution](../../../../evidence/egm-hierarchical-mape-k/r1/goldfish_review_report.md) applied fourteen accepted design edits and recorded one declined Nit. The [targeted review](../../../../evidence/egm-hierarchical-mape-k/r2/targeted_review_report.md) records six residual blockers.

## Adopted architecture constraints

| Design reference | Approved constraint | Required evidence before affected runtime work advances |
| --- | --- | --- |
| MAPEK-R1 | The existing product work order, Author, independent Inspector and deterministic gates own product acceptance. Optional preflight evidence remains advisory. | Native acceptance and Inspector input equivalence, plus exact-artifact checks and stale evidence rejection. |
| MAPEK-R2 | The Supervisor and AFO retain resource and operational control. Initial native CPU trials require a physically separate authorized host. Shared-host trials require verified host-wide protection. | Scoped admission, ownership and quiescence. Test cancellation, restart, capacity interference and failed telemetry. |
| MAPEK-R3 | The existing Continuous Improvement Agent turns sealed observation into evidence-linked proposals. Supervisor and Maintainer review them. Existing CRE, CAPA and admission retain authority. | Protected role and owner receipts, exact trial and candidate-to-request binding, freshness checks and corrective evidence. |
| MAPEK-R4 | Existing native comparison and CRE govern quality-first qualification. Measure accepted product handoffs with complete attempt accounting. | Independent native product disposition, bound oracle and matched, finite eligible measurements. Preserve inconclusive outcomes. |
| MAPEK-R5 | Keep separate native authorization for isolated trial, later GPU canary and rollout. Existing knowledge validation controls lessons. | Exact scoped authorization, verified rollback, independent canary results and a separate rollout decision. |

## Development authorization

Architecture decisions are approved. R2-B01 through R2-B04 hold M1-A/B/C native execution and the EXP-001 runner. R2-B05 and R2-B06 hold HET integration. The independent PR #60 offline patch retains its HET-R0 evidence scope. Mixed A/B/C, GPU canary and rollout require their own scope and authorization.

This record establishes the design-to-requirement boundary for SDD. Pending execution contracts and implementation tasks require resolution of the applicable findings and review of their exact scope. The current patch does not change runtime code, services, production configuration or admission policy.
