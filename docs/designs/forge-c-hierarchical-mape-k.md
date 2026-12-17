# Forge-C Safety-Bounded Hierarchical MAPE-K

- **Author** jnsagai
- **Status** Draft, Overview & Goals awaiting owner review
- **Date** 2026-12-17

## Overview

Forge-C should detect when engineering work stops progressing, recover within its existing authority, and test changes that could improve the speed or quality of the artifacts it delivers. The production Author, independent Inspector and deterministic gates retain their roles. The existing supervisor decides when an operation can run and when an authorized recovery can proceed.

Hierarchical Monitor–Analyze–Plan–Execute–Knowledge (MAPE-K) gives each adaptation a responsible loop and an evidence trail. Protection checks run continuously. Recovery responds to incidents. Configuration changes enter the existing admission path. Optimization starts from measured opportunities and runs isolated comparisons. The loops consult the existing incident, improvement and knowledge records and share the checks that protect scope, evidence and acceptance.

The first increment will qualify a CPU experiment through the existing Continuous Improvement Agent, supervisor, maintainer, paired comparison and Continuous Reliability Engineering (CRE) gate. EXP-001 will compare a production-equivalent baseline with exactly one concise Author prompt change. The experiment must measure time and tokens through independently verified closure, including all retries and rejected replies. Both arms use the same models, tools, settings, product content requirements, rationale requirements and Inspector.

## The Problem

The factory can observe that a model is healthy while the engineering artifact is overdue. During a native TIM SWE.3 run, one Author request spent 807 seconds generating 95,423 completion tokens with zero measured admission wait. The task validator accepted the draft when the request finished. The result still needed independent inspection. CPU use, GPU activity and valid task responses measure useful intermediate facts. The factory needs separate evidence that the change delivered more accepted work with the same engineering controls.

An operational recovery, a proposed speed improvement and a change to an installed profile can also compete for the same resources and produce different conclusions about the same run. The current mechanisms already enforce parts of that decision. The design has to define how they exchange evidence and defer or refuse conflicting work. It also needs to prove that an experiment binds the reviewed inputs, exact runtime, acceptance policy, measurements and candidate before anyone proposes to deploy it.

## Stakeholders and concerns

| Stakeholder | Decision or evidence they need |
| --- | --- |
| Factory owner | Which changes require approval, what was qualified, which rollout is authorized, and how to reverse it. |
| Floor manager and supervisor | Whether work is progressing, which action is authorized now, and when production needs priority over experiments. |
| Maintainer | Which incident or opportunity owns the proposed change, what can change, and how to reproduce and verify the result. |
| Author and independent Inspector | Exact work inputs, unaltered review criteria, reuse of evidence that still applies, and auditable disagreements. |
| Safety, process and release reviewers | Preserved mandatory gates and traceability. Separate receipts for technical checks, independent findings, qualification and release review. |
| Continuous Improvement Agent | Measurements joined to real tasks, isolated experiments with a falsifiable hypothesis, and dispositions with recorded reasons. |

## Goals

1. Assign monitoring, analysis, planning, execution and knowledge responsibilities for self-healing, self-configuration, self-optimization, self-protection and self-learning. Identify which existing component makes each decision.
2. Resolve conflicting actions through the current supervisor, resource leases and admission controls. Keep the existing protection and engineering checks authoritative when a recovery or performance objective conflicts with them.
3. Use current CAPA and CRE records for corrective work, including evidence of cause, prevention and effectiveness. Use existing improvement proposals for proactive work. Bind cross-references to the applicable immutable evidence.
4. Run EXP-001 as a reproducible CPU-only paired experiment under the existing qualification process. Measure total Author tokens and time per independently verified artifact, including repair and retry cost. Test preservation of mandatory behavior, source citations, traceability, independent verdicts and deterministic gates on matched inputs.
5. Demonstrate that unavailable evidence, rejected candidates and conflicting resource claims result in an explicit disposition with intact production state. Verify cancellation, failure recovery and rollback before any rollout review.
6. Produce an owner-approved architecture baseline, versioned requirements and contracts, requirements-to-test traceability, and separately qualified implementation increments. Record empirical outcomes against the exact comparison scope.

## Non-Goals

- The first implementation increment covers isolated CPU qualification and evidence from EXP-001. A GPU canary or production promotion requires its own owner authorization through existing change control.
- Supervisor decisions, admission, CAPA transitions, CRE promotion and knowledge validation remain in their current authoritative components. The architecture connects them through explicit evidence and decisions.
- Work-product acceptance continues through the current Author, independent Inspector and deterministic engineering gates. An experiment receipt describes the measured experiment and its qualification scope.

## Open questions for the technical plan

- Which existing executor should run the first trusted experiment, and which deployment and dependency constraints does that choice impose?
- Which comparable cases, independent verdicts, measures and thresholds will qualify EXP-001 before either arm runs?
- Which existing controls can prove production resource isolation on Omniverse2 during qualification, and what condition cancels the experimental job?

## Evidence

The capability matrix identifies the current mechanisms, the live Omniverse2 observations and the gaps for the first increment. The existing draft PR describes the read-only evidence crosswalk. This design extends that work within the owner's phase gates. [Architecture discovery](forge-c-hierarchical-mape-k-discovery.md), [existing MAPE-K proposal](../SELF-OPTIMIZING-FACTORY.md), [implementation plan](../EGM-MAPEK-IMPLEMENTATION-PLAN.md), [PR #59](https://github.com/jnsagai/forge-c/pull/59)
