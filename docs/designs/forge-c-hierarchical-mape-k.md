# Forge-C Safety-Bounded Hierarchical MAPE-K

- **Author** jnsagai
- **Status** Revised for targeted Goldfish verification. On 2026-12-17 the owner approved the draft for review and accepted the proposed resolution edits. The implementation baseline awaits targeted verification and a separate owner decision.
- **Date** 2026-12-17

## Overview

Forge-C should detect when engineering work stops progressing, recover within its existing authority, and test changes that could improve the speed or quality of the artifacts it delivers. The production Author, independent Inspector and deterministic gates retain their roles. The existing supervisor decides when an operation can run and when an authorized recovery can proceed.

Hierarchical Monitor–Analyze–Plan–Execute–Knowledge (MAPE-K) gives each adaptation a responsible loop and an evidence trail. Protection checks run continuously. Recovery responds to incidents. Configuration changes enter the existing admission path. Optimization starts from measured opportunities and runs isolated comparisons. The loops consult the existing incident, improvement and knowledge records and share the checks that protect scope, evidence and acceptance.

EXP-001 is the first self-optimization experiment. It compares two isolated CPU arms with exactly one concise Author instruction change. The existing Continuous Improvement Agent evaluates sealed monitoring reports and proposes changes with evidence. Supervisor and Maintainer review the proposals, and the trusted runner uses native paired comparison and Continuous Reliability Engineering (CRE) qualification. The CPU arms use the same authorized models, tools, settings, evidence obligations and independent Inspector. The measured result applies to that CPU scope.

HET-R0 and EXP-HET-001A/B/C are a separate qualification family. HET-R0 replays deterministic preflight. A establishes a completed-product GPU control, B tests adding optional CPU evidence, and C tests separately approved CPU lab contention after B qualifies. The heterogeneous patch is under separate draft code review. Each experiment has its own evidence and authorization.

Autonomous Factory Operations (AFO) owns existing operational control. A native work order executes through a directed acyclic graph (DAG). Corrective and preventive action (CAPA) tracks verified defects. Quality of service (QoS) measures the timing and resource effects seen by the production line.

## The Problem

The factory can observe that a model is healthy while the engineering artifact is overdue. On December 16 UTC in native TIM SWE.3 run R24, one Author request took 807 seconds elapsed and reported 95,423 completion tokens with zero measured admission wait. The elapsed time includes the whole request. The task validator accepted the draft when the request finished. The result still needed independent inspection. CPU use, GPU activity and valid task responses measure useful intermediate facts. The factory needs separate evidence that the change delivered more accepted work with the same engineering controls.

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
4. Run EXP-001 as a reproducible CPU-only paired experiment under the existing qualification process. Measure total closure time and tokens per independently verified accepted positive product handoff, with Author and Inspector costs and all attempts recorded. Test preservation of mandatory behavior, source citations, traceability, independent verdicts and deterministic gates on matched inputs.
5. Demonstrate that unavailable evidence, rejected candidates and conflicting resource claims result in an explicit disposition with intact production state. Verify cancellation, failure recovery and rollback before any rollout review.
6. Produce an owner-approved architecture baseline, versioned requirements and contracts, requirements-to-test traceability, and separately qualified implementation increments. Record empirical outcomes against the exact comparison scope.

## Non-Goals

- The first implementation increment covers isolated CPU qualification and evidence from EXP-001. A GPU canary or production promotion requires its own owner authorization through existing change control.
- Supervisor decisions, admission, CAPA transitions, CRE promotion and knowledge validation remain in their current authoritative components. The architecture connects them through explicit evidence and decisions.
- Work-product acceptance continues through the current Author, independent Inspector and deterministic engineering gates. An experiment receipt describes the measured experiment and its qualification scope.

## Owner decisions before experiments

- Approve the exact trial manifest, its isolated CPU host, both work-order identities, representative fixtures, independent oracles, measures, thresholds and repeat counts before either arm runs.
- Confirm the isolated GPU resource or window for A/B/C and the measured resource bounds that will cancel qualification. Hardware and workload observations inform that decision.

## Critical user journeys

| Journey | Preconditions and trigger | Observable completion |
| --- | --- | --- |
| The production line prepares a new evidence revision | A sealed native checkpoint has a supported scope, the copied policy enables preflight, and the worker obtains its scoped capacity. | A deterministic report names the exact inputs and executable checks. The floor can display exact matching evidence. The Inspector receives the ordinary payload and uses the existing acceptance checks. The native DAG proceeds when the attachment is absent or invalid. |
| A verified issue recurs during qualification | The supervisor observes a matching production incident while a separate CPU job is running. | The existing resource authority defers or drains the experiment, preserves its evidence and forwards the occurrence to the current native CAPA. The affected lesson and candidate evidence need revalidation. |
| An approved opportunity reaches a decision | Supervisor and maintainer approve a sealed improvement proposal for isolated qualification. The owner has approved the applicable design and granted the exact native trial scope. | The runner returns the paired results and native gate evidence. A failed, negative or inconclusive result survives in the record. Any candidate for runtime change needs a separate exact-candidate admission request. |

## Technical Plan

### Component responsibilities and timescales

The managed factory consists of the native work-order DAG, artifact and acceptance gates, tool and model runtime instances, physical host resources, and the sealed evidence they emit. The existing supervisor and AFO conductor own operational control. Monitoring and qualification workers act through their existing narrow permissions. MAPE-K defines responsibility and precedence within that control plane.

| Loop | Monitor and analyze | Plan and execute | Knowledge and time horizon |
| --- | --- | --- | --- |
| Protection | Verify process and lease identity, role grants, immutable inputs and thresholds. Observe GPU availability, request queue and service time, host pressure and watchdog state. | Existing guards deny an unsafe transition. The supervisor defers or stops the isolated workload at the first qualifying pressure or telemetry failure. | Protected policy versions, host observations, refusal and rollback receipts. Continuous during admitted work. |
| Recovery | Watch native checkpoints and terminal outcomes separately from heartbeats or token generation. Classify repeated defects with CRE. | Use the existing scoped dispatcher, independent maintainer verifier and authorized restart or rollback. Preserve the native stage and re-use verified results only where their full bindings match. | Incidents, verified CAPA, prevention and effectiveness. Event-driven with existing bounded intervals. |
| Configuration | Compare native runtime scope, capability, exact source and current lease against the proposed change. | Existing admission admits only an authorized candidate with current evidence. Protected config changes, GPU canary and rollback scope come from the owner-authorized change record. | Versioned runtime and approval receipts. Per change. |
| Product preflight | Observe ready sealed SWE.3 checkpoints and their content versions. | The optional deterministic worker reuses the native checkpoint validators. It produces a report under the existing CPU worker root. | Content-addressed CPU findings and provenance. Per ready checkpoint and bounded cycle. |
| Optimization | Read sealed outcomes and model-log evidence through existing Continuous Improvement operations. Distinguish a conforming opportunity from a proven nonconformity. | Supervisor and Maintainer review the proposal. The existing owner-authorized qualification path binds the exact trial. The trusted runner collects native CPU-only product evidence against the protected oracle. | Proposal and comparison records, CRE outcomes and rejected hypotheses. By representative windows and admitted experiments. |
| Learning | Analyze qualified prevention, comparison or later effectiveness evidence for a specific scope. | Existing lesson validation and retrieval perform admission, expiry, application verification and retraction. | Versioned source, applicability and consumers. On verified change or recurrence. |

```mermaid
flowchart LR
    DAG[Native SWE workflow] --> Checkpoint[Sealed checkpoint]
    Checkpoint --> Verdict[Independent inspection and disposition]
    Checkpoint --> Preflight[Optional CPU preflight]
    Preflight --> Progress[Exact evidence on progress]
    Verdict --> Observe[Sealed monitoring reports and native visits]
    Observe --> Proposal[Continuous Improvement Agent proposal]
    Proposal --> Roles[Supervisor and Maintainer dispositions]
    Roles --> OwnerTrial[Exact owner-authorized isolated trial]
    OwnerTrial --> Lab[Trusted isolated CPU experiment]
    Lab --> CRE[Native comparison and CRE offline result]
    CRE --> Review[Existing exact-candidate five-role review]
    Review --> CanaryGrant[Separate owner GPU canary authorization]
    CanaryGrant --> Canary[Independent canary evidence]
    Canary --> Rollout[Separate owner rollout and existing admission]
    Supervisor[Existing Supervisor and AFO resource authority] --> Preflight
    Supervisor --> Lab
    Supervisor --> Rollout
    Observe --> Incident[Existing incident and linked CAPA]
    Incident --> Lessons[Existing lesson validation]
    CRE --> Lessons
    Lessons --> Knowledge[Existing Knowledge Store]
```

### Interfaces, evidence and ownership

- **Native product and evidence boundary.** Use the existing native SWE.3 work order from accepted SWE.2 and bound SWE.1 through independent review and handoff. A trial receives a dedicated order, workspace, Fabro identity, local endpoints and separate Author and Inspector identities. A trusted runner checks output receipts through native disposition. Optional deterministic preflight reads a sealed ready revision and its verified source and architecture. Its immutable report binds the order, artifact receipt, executable checker fingerprints and the PlantUML jar where used. PR #60 attaches a matching report to progress. In either configuration the Inspector receives the ordinary review payload and closes its ordinary verdict.
- **Resource authority.** Use an authorized physically distinct CPU host for initial native experiments. Shared-host qualification stays blocked until the existing Supervisor capacity owner can fence every competing launch path across private roots and a measured guard can protect incumbent work. The experiment launcher verifies the private runtime and scope, and holds its guard until its verified child group is quiescent and its publication is complete. A private AFO verification store supports only trial-owned jobs. Directory-local locks coordinate invocations sharing that lock. The launcher owns the hard deadline, verifies process and epoch before cancellation, and promptly fences dispatch and publication on guard or telemetry loss.
- **Proposal and exact trial authority.** Supervisor and Maintainer dispositions review the existing proposal digest for isolated evaluation. An existing AFO owner-signed authorization binds the exact product trial by a signed runbook reference containing the trial manifest digest. The protected trial record joins both role receipts, baseline and candidate, work-order and input identities, oracle and holdout fingerprints, solver endpoints, resource and stop budgets and validity window. Revalidate it at enrollment, dispatch and evidence publication. Refuse missing, expired, different or revoked authority. The native product trial remains blocked until the existing signed path can bind and enforce this scope.
- **Candidate provenance.** In EXP-001 the private candidate Git tree contains exactly one change to the targeted SWE.3 Author draft instruction. The trusted qualifier compares both trees, seals the deterministic export and checks the exported instruction and role-skill bytes against the launched role and recorded native request construction. Independent CRE qualification receives that exact revision. Work-order and request evidence bind the source tree, export, instruction, role and tool/model identities. An optional fixture-only wording test is diagnostic evidence. The existing PR #59 crosswalk can suggest native references for verification by the trusted qualifier.
- **Corrective evidence.** For a defect, record the existing CRE occurrence, freeze the reproducer, verify causal contrast and register the prevention test before an effectiveness decision. Link the line CAPA and CRE CAPA explicitly. At the existing admission fence authenticate the protected role receipt producers and recheck candidate, policy, authority, CAPA and CRE status. A recurrence, reopened CAPA, superseding activation or restart with stale evidence cancels the affected eligibility and records a retraction. Renew exact-candidate review before any later admission. The repository corrected-successor wrapper supports that specific path. Proactive opportunities can produce offline CRE evidence. Their GPU promotion remains blocked until existing admission can prove its authority, receipt provenance and freshness on that path.
- **Oracle custody.** The trusted qualification side owns frozen baseline evidence, expected verdicts, seeded defects and holdout. Candidate process permissions protect expected outputs, policy and scores. Keep private model exchanges, raw source and full logs in the approved evidence root. Public review gets claim-level evidence and hashes. Use backend token counts when supplied and record unknown splits. The native Inspector remains independent of the experiment and the deterministic tests.

### Arbitration, state and interaction

Existing safety and release constraints take precedence, followed by recovery of the live line, production and its bounded evidence preparation, then experiments in available capacity. Loss of a required health signal fences further dispatch and publication. A stopped trial remains part of its cohort. Persist cumulative limits for scan, validation, retries, elapsed time and retained bytes under existing worker or job ownership. Restart, version conflict and unrelated progress cannot renew the cohort budget. Keep sealed partial attempts within the retention limit. A changed input or budget requires a separately recorded authorized cohort.

| Existing state or observation | Authority and transition |
| --- | --- |
| CPU preflight disabled, missing input, busy lease or pressure | The isolated worker stays idle or defers. The native workflow proceeds through its ordinary Inspector. |
| Backlog, timed-out check, revision change or malformed seal | Preserve sealed matching partial evidence. Bound attempts and quarantine under the existing worker policy. |
| Experiment ready or dispatching | Verify the signed trial against both proposal approval receipts, immutable inputs, both orders, CPU placement, current capacity and private process scope. The existing job epoch fences dispatch where a verifier job is used. |
| Guard loss, deadline or operator stop | Close intake and publication, cancel only the verified trial-owned group under a hard deadline, reap it and confirm quiescence. Preserve stopped outcomes and confirm incumbent health read-only before releasing capacity. |
| Experiment complete | Revalidate authority, source and payload bindings before sealing. Native comparison and CRE report the offline result. Eligible offline evidence may be submitted to exact-candidate five-role review. |
| Later canary or rollout | Require a separate owner authorization for the isolated GPU canary, independent canary results, then a separate owner rollout decision through existing admission. Rollback uses that scope and the pinned previous runtime. |

The trusted runner's launch sequence is authorization and fixture revalidation, private order preparation, resource acquisition, native dispatch, Author and Inspector receipts, verified terminal disposition, result publication, and quiescence. Compare both arms after recording each terminal or stopped attempt. Lesson validation precedes any shared knowledge entry.

### Experiment design and acceptance evidence

| Scope | Controlled pair and required evidence |
| --- | --- |
| HET-R0 | Verify branch revision `808190979c5c8b318fc46bd66a5c3e590ccd33bb` and draft PR #60 provenance. Re-run baseline, disabled and enabled deterministic checks on private copies. Test lock collision, hard deadline, cancellation, quarantine, malformed and stale receipts, exact code/artifact binding, backlog and rollback. Preserve the tracked 16 GiB admission floor. An isolated control can show the positive path when the default correctly defers a smaller workstation. |
| EXP-HET-001A | Run the approved cohort to independent disposition on a separately authorized equivalent GPU or an approved idle window, with the optional lane off. Bind source, model blobs/versions, role profile, toolchain, acceptance policy, fixtures, canonical receipts and end-to-end wall time. Freeze incumbent preflight configuration for both A and B. |
| EXP-HET-001B | Hold A constant and enable one deterministic worker through a copied policy. Alternate paired order, distinguish cache conditions and include all attempts. Verify exact evidence, acceptance, traceability and resource effects. The PR #60 attachment removes no product review work. A productivity claim requires a separately reviewed causal reduction in native work, such as scoped reuse of exact pinned render evidence. B stays disabled after slower or inconclusive results and C remains pending. |
| EXP-HET-001C | After B and resource arbitration qualify, add the separately bounded and authorized CPU lab workload while leaving B product inputs and checks fixed. Measure product throughput and QoS. Report independently judged lab results separately. |
| EXP-001 | In an authorized separate CPU lab, select one committed Author instruction delta. Attest actual CPU placement and each pinned model, profile, template, effective context and tools in both arms. Use distinct native product orders with matched positive cases, seeded defects and a protected holdout. Keep mandatory rationale, policy and independent Inspector fixed. |

Pre-register sample size, uncertainty, cohort, cache controls, stopping rules, minimum effect and guard thresholds. Accepted positive product handoffs must be unique, independently verified and sealed through native disposition. Use those handoffs as the throughput denominator. Record all terminal outcomes, queue waits, elapsed and retry times, rework and generated tokens by role, plus false decisions against the protected oracle. Separate pilot receipts from product receipts. Zero accepted handoffs or missing required telemetry makes that performance conclusion inconclusive. Use existing quality-first `Comparison` and CRE criteria. Report any independently established offline quality gain separately from a flat, worse or inconclusive performance result.

The proposed 15% productivity target and 5% incumbent GPU throughput guardrail await owner confirmation against the actual cohort. Existing Qwen CPU tests cover an 8,192-token laboratory profile. R24 used a 262,144-token Ornith GPU setting. Verify both authorized CPU role capabilities and representative input fit without truncation before EXP-001. Report CPU-scope-only outcomes when configurations differ. A/B/C require a separately approved GPU resource or window. The available local RTX 4070 Laptop with about 8 GiB VRAM is not hardware-equivalent to the production RTX 6000 Ada. The live Omniverse2 GPU remains allocated to R24.

### Requirements traceability and verification

| Design requirement | Check and required evidence |
| --- | --- |
| MAPEK-R1. A worker cannot publish an accepted product or alter the Inspector's acceptance authority. | Run disabled-route and enabled integration fixtures. Compare the native Inspector payload, mandatory checks and canonical terminal receipts. Inject stale and tampered evidence. |
| MAPEK-R2. Resource ownership and production priority remain deterministic across restart and contention. | Prove scoped lock and job identity; inject collision, loss of telemetry, pressure, timeout and launcher death. Verify stop targets and a clean subsequent isolated admission. |
| MAPEK-R3. Native experiment, candidate and evidence identities are auditable from the originating proposal. | Verify the signed trial and candidate-to-request digests in native qualification and evaluation receipts. Inject mismatched exports, unrelated oracles, untrusted role evidence, stale CAPA and changed artifacts. |
| MAPEK-R4. A performance claim requires preserved quality and a matching denominator. | Run the paired protocol with independent acceptance and protected holdout. Verify false acceptance/rejection, rework and retry counts, throughput, queue and observed resource effects. Preserve negative arms. |
| MAPEK-R5. Recovery and rollout use the existing authority and can be reversed within scope. | Rehearse cancellation and disable on an isolated job and verify live read-only process and order observations. Verify distinct offline eligibility, exact-candidate role review, owner canary grant, independent canary evidence and owner rollout approval. |

The implementation sequence follows M1-A CPU-only placement and evidence capture, M1-B trusted paired runner, M1-C EXP-001, then M2 shared resource coordination. HET-R0 can supply deterministic evidence while the design is reviewed. A/B/C require the separate authorization and baseline above. Any GPU canary belongs to a separately approved M3 scope; knowledge and rollback checks continue through existing mechanisms in M4. The design review and native qualification decisions bind the exact implementation increment. [PR #59 phased plan](../EGM-MAPEK-IMPLEMENTATION-PLAN.md)

Keep the heterogeneous code review separate from PR #59 integration until the affected architecture is approved. The local heterogeneous branch and PR #59 share PR #58 commit `a22e48c5`. Their existing `swe3_phase.py` and `tools/swe3_cpu_preflight.py` bases match. PR #59 does not yet include the separately developed `lrtx/compute_workers.py` CPU/NPU backend. Preserve the deterministic lane as a scoped patch and qualify a laboratory backend separately before the trusted runner is allowed to use it. A branch-level test result for a compute profile is insufficient evidence that the combined PR #59 tree can dispatch it.

## Alternatives Considered

### A separate Autonomic Factory Manager service

An independent service could hold a consolidated model of all activities and apply a single planning algorithm. That simplifies one control diagram. At execution time it would need its own view of admission, recovery ownership, experiment approvals and the state of a running job. When those views diverge, two services could act on the same runtime or each assume the other owns the rollback. The owner's reuse boundary excludes this option. The proposed technical plan coordinates through the existing Supervisor, AFO control and CRE mechanisms. A read-only view may join their records without owning transitions. [Current supervisor handoff and fencing](../../factory/python/forge_factory/afo/line_progress_supervisor.py)

### Independent resource limits for each worker

Separate CPU and memory ceilings are easy to configure and can protect an individual job from consuming the entire host. When several under-limit processes run together, they can still saturate RAM bandwidth, I/O or thermal headroom. Resource ceilings remain useful inside the existing slice. The owner's arbitration boundary requires shared admission and production priority, with the current lock arrangement and a measured host guard. A hard timeout belongs to the experiment launcher and uses the experiment's own process identity. [Qualification slice](../../deploy/systemd/afo/forge-qualification.slice), [preflight service](../../deploy/systemd/afo/forge-swe3-cpu-preflight.service.in)

### CPU model authoring or repair as the first product work type

A CPU Author might prepare independent drafts while the GPU performs inspection, and a CPU repair worker might free GPU time if most repairs fit a bounded scope. Both also add candidates to the same inspection queue and consume shared host memory. The sampled inspection activity and CPU token measurements do not establish which work would improve accepted artifact throughput. The owner's first experiment keeps the product intervention deterministic. Supplementary model authoring and repair require separate acceptance and throughput comparisons once the evidence backlog and production constraints are observed. [HET-R0 evidence and blocked mixed-workload tests](forge-c-heterogeneous-qualification-evidence.md)

### An efficiency score and promotion policy in the optimizer

A standalone score and fixed thresholds would give the Continuous Improvement Agent a simple decision during observation. The original PR #59 prototype took this approach. Its limits would constitute a second authority and could pass a change with attractive latency but an invalid independent verdict or protected-file change. PR #59 explicitly removed that mechanism. The owner requires the native paired comparison, CRE gate and changed-runtime review to decide distinct parts of qualification. [PR #59 proposal history](../SELF-OPTIMIZING-FACTORY.md)

### Treat equivalent deterministic evidence as qualification for product acceptance

An exact replay can prove that a new worker preserves a checker decision for the same bytes and check versions. The native Inspector still evaluates product semantics and the end-to-end gates establish the accepted outcome. Treating a preflight result as that outcome could hide false acceptance or inflate the performance numerator. The owner restricts evidence replays to deterministic qualification. A→B and B→C need independently verified, completed and comparable native outcomes. [HET replay evidence](forge-c-heterogeneous-qualification-evidence.md), [native independent review](../../factory/python/forge_factory/lrtx/swe3_review.py), [native disposition](../../factory/python/forge_factory/lrtx/swe3_disposition.py)

### Qualification GPU venue

Two venues remain viable under the approved scope. An isolated hardware-equivalent GPU keeps the current production schedule independent, provided runtime, model, driver and workload equivalence can be demonstrated. A separately authorized idle Omniverse2 window offers closer machine fidelity, provided the production order has naturally completed or the owner has placed it out of service. It also needs separate runtime and work-order state so the experiment cannot alter production. The owner chooses the venue when a verified resource or window is available. The current authorized work is local replay and passive observation.

## Detailed Implementation Plan

### Work order and exit conditions

1. **SDD-1.** After owner approval of the reviewed design digest, add the versioned Feature 014 extension. Freeze requirements, scoped file changes and the requirement-to-interface-to-test matrix. Record all approved increments and pending runtime gates. The reviewed r1 and r2 evidence stays immutable.
2. **M1-A, verify the existing CPU lab.** The trusted launcher uses AFO `authz` and verifies that the signed runbook reference binds the exact product trial manifest. Its contents carry the trial input digests. Reuse the signature, policy, expiry and immutable input checks of the qualification path. Check both work-order IDs and models explicitly. A missing required scope value is refused. The existing `qualification_intake.enroll` is seeded protocol intake and stays unchanged. Attest host, private roots, sockets and process ownership, pinned executable, GGUF, quantization, template and effective context for both roles. Exercise scoped deadline, cap accounting and cancellation. Close M1-A only when both roles and guard proofs apply to the authorized private resource.
3. **M1-B, native paired runner.** The isolated adapter invokes `lrtx.swe3_order.launch`, which uses `prepare` and `workorder.launch_run` in the private Fabro environment. Preserve the factory's admission and native workflow. Keep separate order IDs, private state and endpoints, verified accepted SWE.2 and bound SWE.1, and independent local role models. Product cases run through handoff. Check canonical terminal status, `swe3_disposition.verified_handoff` and `accepted_handoff`, or the native gap output for failed cases. Collect exact attempt costs and bound output. Use existing verifier jobs only with private stores. Preserve deterministic CRE batch replay as a separate activity. Verify candidate tree, deterministic export, role skills, launch and native request bindings before sending native comparison and CRE evidence to their existing owners.
4. **M1-C, EXP-001.** Pre-register the cohort, matched cases, cache conditions, oracle provenance, minimum repeat count, thresholds, uncertainty and stopping rules in the authorized manifest. Use an isolated candidate tree with one verified change to the generic Author's `proposal_instructions` in `lrtx/swe3_design.py`. Verify ordinary policy, oracle and independent inspection on both arms. Archive signed scope and repeatable outcome, including negative and inconclusive results.
5. **HET integration.** After applicable baseline approval, integrate the eight-file scope of [draft PR #60](https://github.com/jnsagai/forge-c/pull/60) with provenance from `80819097`. Keep default execution disabled. For isolated rehearsal, use a copied policy and an explicit private environment allowlist entry for `FORGE_SWE3_CPU_PREFLIGHT_DIR` in native graph assembly. Resolve the path inside the owned worker root. The existing wrapper or opt-in lane holds `worker.lock` once. Rollback disables the policy, stops and reaps only the isolated worker, and detaches the reader from that isolated workflow at its native launch/configuration boundary. Preserve immutable evidence and verify that a previously matching report disappears from status after detachment. A/B/C need separately authorized capacity.
6. **M2–M4 and GPU qualification.** Reuse the existing AFO capacity and admission owners after their shared-host guarantees are demonstrated. Use `scripts/swe3_admission_with_role_reviews.py:bind` and `lrtx.improvement_pre_run.check_successor` only for the existing corrected-successor path. Prove trusted role custody and freshness at the admission fence and establish whether the wrapper is deployed before relying on it. Track proactive GPU admission as an unresolved design capability. Require owner canary authorization, independent results and later rollout approval through existing control. Existing lesson validation governs knowledge feedback and retraction.

### Planned files and contracts for the first approved scope

Paths identify intended edits for later approved increments. M2–M4 and changes to production service configuration or owner policy are outside this list.

| Increment | Change | Path and contract |
| --- | --- | --- |
| SDD-1 | Modify | `docs/designs/forge-c-hierarchical-mape-k.md`, `docs/SELF-OPTIMIZING-FACTORY.md`, `docs/EGM-MAPEK-IMPLEMENTATION-PLAN.md`, `docs/designs/forge-c-heterogeneous-qualification-evidence.md` and `specs/014-durable-local-autonomy/README.md`. Link frozen design and approval, native evidence owners, scope and outcome by trial. |
| SDD-1 | Create | Under `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/`, create `spec.md`, `plan.md`, `tasks.md`, `contracts.md` and `traceability.csv`. Bind each invariant and verification step to a named native interface and independently approved scope. |
| M1-A/B | Create | `tools/swe3_cpu_qualification.py` and `factory/python/tests/test_swe3_cpu_qualification.py`. A trusted isolated adapter attests CPU roles and protected trial scope, launches native paired orders, collects canonical outcomes and derives evidence for existing comparison and CRE owners. Test fixtures never claim product evidence. |
| M1-A/B | Reuse | `factory/python/forge_factory/afo/authz.py`, `afo/qualification.py`, `afo/qualification_intake.py`, `afo/verification_job.py`, `factory/python/forge_factory/workorder.py`, `lrtx/swe3_order.py`, `lrtx/swe3_disposition.py`, existing private CPU profiles and `tools/cre_qualification_batch.py`. Keep seeded intake and deterministic replay separate. Any required verifier or authority amendment beyond the named adapter has to return through design review. |
| M1-B | Modify | `factory/python/forge_factory/lrtx/swe3_tasks.py` and `factory/python/tests/test_swe3_task_recovery.py` only for an isolated, explicit evidence projection. Bind the actual Author role, work-order identity, rendered instruction and request bytes to the trial receipt using digests. Normal request construction and lifecycle remain authoritative. |
| M1-B | Reuse | `factory/python/forge_factory/lrtx/self_optimize.py`, `lrtx/continuous_improvement.py`, `lrtx/improvement_comparison.py` and the existing CRE qualification interfaces. Crosswalk references are advisory input to the trusted verifier. |
| M1-C | Modify | `factory/python/forge_factory/lrtx/swe3_design.py`, only in the private experiment candidate tree. Freeze the one generic `proposal_instructions` delta and verify the exported request binding. |
| HET | Create | `config/factory/heterogeneous-preflight.yaml`, `factory/python/forge_factory/lrtx/heterogeneous_preflight.py`, `tools/benchmark_heterogeneous_preflight.py`, `tools/heterogeneous_baseline.py`, `factory/python/tests/test_heterogeneous_preflight.py` and `docs/omniverse2-heterogeneous-factory.md`. Import reviewed PR #60 scope and the disabled policy with the tracked 16 GiB floor. |
| HET | Modify | `tools/swe3_cpu_preflight.py`, `factory/python/forge_factory/lrtx/swe3_phase.py` and `factory/python/forge_factory/lrtx/swe3_order.py`. Import PR #60 worker and status changes. Review the additional graph allowlist and detachment separately with exact path, role and environment boundaries. |

### Verification by increment

Run `python3 tests/spec/validate_design.py` and the applicable unit and integration suites per approved increment. The commands for the proposed adapter and its new tests specify intended interfaces and are pending implementation.

| Increment | Command and input | Required success and refusal evidence |
| --- | --- | --- |
| SDD-1 | `python3 tests/spec/validate_design.py` and a traceability check against the approved design digest | All referenced requirements, contract owners and executable verification entries resolve. A missing or mismatched approval halts implementation. |
| M1-A | `python3 tools/swe3_cpu_qualification.py preflight --manifest "$TRIAL_MANIFEST"` and `python3 -m pytest factory/python/tests/test_swe3_cpu_qualification.py factory/python/tests/test_da014_qualification_intake.py` | Owner grants bind both roles and order IDs. An invalid signature, scope, endpoint, process identity, policy, context or stale input refuses dispatch. A blocked child is reaped under the deadline with other processes untouched. |
| M1-B | `python3 -m pytest factory/python/tests/test_swe3_cpu_qualification.py factory/python/tests/test_swe3_task_recovery.py factory/python/tests/test_self_optimize.py` | The trusted adapter accepts exact native terminal evidence. Tampered receipt, oracle, role or candidate bytes fail closed. Test zero-outcome pairs, interrupted attempts and restart against the original budget. |
| M1-C | `python3 tools/swe3_cpu_qualification.py run --manifest "$TRIAL_MANIFEST"` on the approved isolated CPU host | Signed manifest, paired native results, request digests, independently verified handoffs or gap records, complete attempted-work costs and the existing CRE decision. Interrupted work retains evidence and the trial-owned process ends. A missing denominator, scope mismatch or insufficient evidence yields a recorded refusal or inconclusive result. |
| HET | `python3 -m pytest factory/python/tests/test_heterogeneous_preflight.py` plus `PYTHONPATH=factory/python python3 tools/benchmark_heterogeneous_preflight.py "$ISOLATED_DETAIL" --policy "$PRIVATE_POLICY" --repeat 3 --output "$PRIVATE_REPORT"` | Verify default, enabled exact receipt, lock collision, stale metadata detachment, child deadline and unchanged Inspector inputs. Disable through the private policy, detach the variable and verify the matching historical report remains sealed while the status no longer carries it. |

CPU model venue or backend changes outside the allowlist require an explicit design decision before that implementation or trial. Unsupported role context, missing owner grants and absent resource proof remain named blockers. See the [heterogeneous qualification record](forge-c-heterogeneous-qualification-evidence.md) for completed offline results and the status of A/B/C.

## Evidence

The capability matrix identifies the current mechanisms, the live Omniverse2 observations and the gaps for the first increment. The existing draft PR describes the read-only evidence crosswalk. This design extends that work within the owner's phase gates. [Architecture discovery](forge-c-hierarchical-mape-k-discovery.md), [existing MAPE-K proposal](../SELF-OPTIMIZING-FACTORY.md), [implementation plan](../EGM-MAPEK-IMPLEMENTATION-PLAN.md), [PR #59](https://github.com/jnsagai/forge-c/pull/59)
