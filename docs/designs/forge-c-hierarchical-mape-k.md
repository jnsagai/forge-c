# Forge-C Safety-Bounded Hierarchical MAPE-K

- **Author** jnsagai
- **Status** Proposed for Goldfish review. The owner approved all draft sections for review on 2026-12-17. Approval of the reviewed implementation baseline is pending.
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

## Owner decisions before experiments

- Approve the exact representative fixtures, independent oracles, measures, thresholds and repeat counts for the selected experiment before either arm runs.
- Confirm the isolated GPU resource or window for A/B/C and the measured resource bounds that will cancel qualification. Hardware and workload observations inform that decision.

## Critical user journeys

| Journey | Preconditions and trigger | Observable completion |
| --- | --- | --- |
| The production line prepares a new evidence revision | A sealed native checkpoint has a supported scope, the copied policy enables preflight, and the worker obtains its scoped capacity. | A deterministic report names the exact inputs and executable checks. The independent Inspector can reference a matching report as it judges the ordinary artifact. A missed or invalid report leaves the ordinary inspection path available. |
| A verified issue recurs during qualification | The supervisor observes a matching production incident while a separate CPU job is running. | The existing resource authority defers or drains the experiment, preserves its evidence and forwards the occurrence to the current native CAPA. The affected lesson and candidate evidence need revalidation. |
| An approved opportunity reaches a decision | Supervisor and maintainer approve a sealed improvement proposal for isolated qualification. The owner has approved the applicable design and experiment scope. | The runner returns the paired results and native gate evidence. A failed, negative or inconclusive result survives in the record. Any candidate for runtime change needs a separate exact-candidate admission request. |

## Technical Plan

### Component responsibilities and timescales

The managed factory consists of the native work-order DAG, artifact and acceptance gates, tool and model runtime instances, physical host resources, and the sealed evidence they emit. The existing supervisor and AFO conductor own operational control. Monitoring and qualification workers act through their existing narrow permissions. MAPE-K defines responsibility and precedence within that control plane.

| Loop | Monitor and analyze | Plan and execute | Knowledge and time horizon |
| --- | --- | --- | --- |
| Protection | Verify process and lease identity, role grants, immutable inputs and thresholds. Observe GPU availability, request queue and service time, host pressure and watchdog state. | Existing guards deny an unsafe transition. The supervisor defers or stops the isolated workload at the first qualifying pressure or telemetry failure. | Protected policy versions, host observations, refusal and rollback receipts. Continuous during admitted work. |
| Recovery | Watch native checkpoints and terminal outcomes separately from heartbeats or token generation. Classify repeated defects with CRE. | Use the existing scoped dispatcher, independent maintainer verifier and authorized restart or rollback. Preserve the native stage and re-use verified results only where their full bindings match. | Incidents, verified CAPA, prevention and effectiveness. Event-driven with existing bounded intervals. |
| Configuration | Compare native runtime scope, capability, exact source and current lease against the proposed change. | Existing admission admits only an authorized candidate with current evidence. Protected config changes, GPU canary and rollback scope come from the owner-authorized change record. | Versioned runtime and approval receipts. Per change. |
| Product preflight | Observe ready sealed SWE.3 checkpoints and their content versions. | The optional deterministic worker reuses the native checkpoint validators. It produces a report under the existing CPU worker root. | Content-addressed CPU findings and provenance. Per ready checkpoint and bounded cycle. |
| Optimization | Read sealed outcomes and model-log evidence through existing Continuous Improvement operations. Distinguish a conforming opportunity from a proven nonconformity. | Independently approve the proposal for experiment, then run paired CPU-only evaluation under the existing qualification lease and oracle. The trusted runner produces native evidence. | Proposal and comparison records, CRE outcomes and rejected hypotheses. By representative windows and admitted experiments. |
| Learning | Analyze qualified prevention, comparison or later effectiveness evidence for a specific scope. | Existing lesson validation and retrieval perform admission, expiry, application verification and retraction. | Versioned source, applicability and consumers. On verified change or recurrence. |

```mermaid
flowchart LR
    DAG[Native SWE workflow] --> Checkpoint[Sealed checkpoint]
    Checkpoint --> Authoritative[Independent inspection and disposition]
    Checkpoint --> Preflight[Optional CPU preflight]
    Preflight --> Match[Exact optional evidence match]
    Match --> Authoritative
    DAG --> Observe[Sealed observations and native visits]
    Observe --> Proposal[Continuous Improvement proposal]
    Proposal --> Lab[Trusted isolated CPU experiment]
    Lab --> CRE[Existing comparison and CRE checks]
    CRE --> Review[Existing changed-runtime review]
    Review --> Admission[Supervisor and owner-authorized admission]
    Supervisor[Existing supervisor and AFO resource authority] --> Preflight
    Supervisor --> Lab
    Supervisor --> Admission
    CRE --> Knowledge[Existing CAPA and Knowledge Store]
    Authoritative --> Observe
```

### Interfaces, evidence and ownership

- **Native artifact boundary.** The product DAG uses `swe3_order`, `swe3_phase`, `swe3_tasks`, `swe3_review` and `swe3_disposition`. The preflight may read only the sealed ready revision and its verified source and architecture. The existing implementation in `tools/swe3_cpu_preflight.py` uses `run_lane` for an opt-in cycle. Its immutable report binds the order identity, artifact receipt digest, executable checker fingerprints and the PlantUML jar when applicable. The report pointer is scoped to the order. The existing `inspection_evidence` consumer checks the pointer and report seals and matches the exact operation receipt. Evidence is advisory status metadata. The Inspector receives its ordinary review payload and closes its ordinary verdict. With the flag disabled or the evidence absent, native behavior has no dependency on the CPU lane.
- **Admission and shared resource authority.** Use the existing `forge-qualification.slice`, `worker.lock`, and AFO job ownership. The detached qualification launcher can reuse `VerificationJobs.ensure`, `dispatch`, and `claim` to fence experiment identity, deadline, epoch and process ownership when its native lifecycle applies. One controller owns each resource decision. A job holding a verification lease still needs the applicable shared capacity before running. A separate isolated configuration root receives its own lock, and the supervising launcher controls whether that root can compete for capacity. A shared lock blocks duplicate or overlapping heavy work on the same host scope. On a disabled route the existing preflight wrapper holds `worker.lock`; the opt-in lane acquires it itself. Use one lock acquisition per worker invocation so a nested `flock` cannot defer every candidate cycle. The low-priority slice limits are ceilings, so CPU affinity, shared memory bandwidth, I/O and thermal headroom still require a measured guard.
- **Qualification provenance.** Bind the approval to the existing proposal digest. Freeze the candidate source revision, CRE Git tree, stable export/overlay manifest, environment, tool and model versions, fixtures, baseline, holdout and independent verification before evaluation. Record the identity mapping from the actual exported tree to the overlay files. Distinct Git tree and overlay digests serve distinct purposes. Require the candidate and both result artifacts to match those receipts. The PR #59 `self_optimize.trace` is a read-only evidence projection. It can supply native `Change` references for the trusted runner to include in a *new* qualification receipt and review request. Use `improvement_comparison.Comparison`, `improvement_pre_run.check_successor` and the existing supervisor on the exact candidate. Keep the two-role experiment approval, CRE eligibility, five-role runtime review and owner change decision as separate events.
- **Corrective evidence.** With an observed defect, record its existing CRE occurrence, freeze the reproducer, verify causal contrast and register the prevention test before an effectiveness decision. Preserve line and CRE CAPA identities through explicit evidence links. A stale or reopened CAPA invalidates affected later claims, triggers existing retraction and requires a newly bound candidate review. An opportunity with conforming output remains an ordinary improvement proposal until evidence supports classification as a defect.
- **Oracle custody.** The trusted qualification side owns frozen baseline evidence, expected verdicts, seeded defects and holdout. Candidate process permissions prevent reading hidden expected outputs or changing their files, policy or scores. Keep private model exchanges, raw source and complete private logs in the approved evidence root. Public review gets only claim-level summaries, hashes and scope. Record token counts already supplied by the backend and preserve unknown subdivisions. Independence includes the authorized native Inspector even when a deterministic test passes.

### Arbitration, state and interaction

Existing safety and release constraints take precedence, followed by recovery of the live line, production work and its bounded evidence preparation, and isolated experiments in available capacity. Loss of the incumbent health signal has the same qualification effect as an exceeded limit. The experiment is fenced and the reason is recorded. Any service control targets a verified experiment-owned process group. An unresolved lock or runtime identity denies further qualification rather than releasing another process's lease. A stopped trial remains part of its cohort.

| Existing state or observation | Authority and transition |
| --- | --- |
| CPU preflight `DISABLED`, missing input, busy lease or pressure | The isolated worker stays idle or defers. The native DAG remains eligible to continue under the normal Inspector. |
| `BACKLOG`, timeout, changed revision or malformed seal | The worker retains already sealed matching evidence. Retry is bounded by the policy and exact input revision. A failed candidate report cannot carry acceptance and repeated failures can quarantine the worker input. |
| Experiment ready or dispatching | Native job enrollment binds proposal, plan and scope. The existing dispatcher fences launch by epoch. The worker claims the exact job, then verifies host guard, shared capacity, read-only fixtures and CPU placement. |
| Experiment running with guard loss, deadline or operator stop | Disable isolated intake, reach a safe checkpoint or cancel the verified child process group, preserve timed-out outcomes and release the owned capacity. Revalidate live GPU service and current order read-only. |
| Experiment complete | The trusted runner seals the native comparison and qualification evidence. CRE may return rejected, inconclusive or eligible for offline review. Any future runtime request still needs separately bound reviews and the applicable owner authorization. |
| Runtime window ends or rollback is requested | Use the existing scoped authority to return only the isolated worker to its disabled state in this increment. A later permitted canary needs its own pinned previous runtime and recovery proof. |

### Experiment design and acceptance evidence

| Scope | Controlled pair and required evidence |
| --- | --- |
| HET-R0 | Verify `808190979c5c8b318fc46bd66a5c3e590ccd33bb` and its provenance. Re-run baseline, disabled and enabled deterministic checks on private replay copies. Test lock collision, timeout, cancellation, quarantine, malformed and stale receipts, exact code/artifact binding, backlog and rollback. Preserve the tracked 16 GiB admission floor. An isolated control can show the positive path when the default correctly defers that workstation. |
| EXP-HET-001A | Run the agreed cohort to independent disposition on a separately authorized equivalent GPU or an approved idle window, with the optional lane off. Bind source, model blobs/versions, role profile, toolchain, acceptance policy, fixtures, independent receipts and end-to-end wall time. This creates the completed-work denominator. |
| EXP-HET-001B | Hold A constant and enable one deterministic worker through a copied policy in the isolated runtime. Alternate paired order, distinguish cache conditions, include all attempts, and check quality, evidence, traceability, unique artifacts and reviewer authority. A slower or inconclusive B stays disabled and does not qualify C. |
| EXP-HET-001C | After B and resource arbitration qualify, add the separately bounded CPU lab workload while leaving the B production inputs and checks fixed. Measure product throughput and QoS and report actual independent lab outcomes separately. No lab output enters the product count. |
| EXP-001 | In the isolated CPU lab, select exactly one Author prompt change. Keep model/template/settings, fixtures, tools, mandatory rationale, quality checks and independent Inspector fixed. Use both good and seeded-defect cases and a protected holdout. Count all terminal outcomes, generated tokens and complete closure time per independently accepted artifact. Preserve negative or inconclusive results. |

Freeze repeat count, sampling, cache controls, stopping rules, minimum effect and guard thresholds before execution. Use native `Comparison` quality-first measures, preserve hard CRE gate outcomes, and report paired distributions and sample size. The proposed 15% productivity target and 5% incumbent GPU throughput guardrail await owner confirmation against the actual cohort. A single request, partial artifact counts, three offline trials or a CPU inference gain supplies no completed-work throughput comparison. A/B/C currently require a separately approved GPU resource or window. The available local RTX 4070 Laptop with about 8 GiB VRAM is not hardware-equivalent to the production RTX 6000 Ada. The live Omniverse2 GPU remains allocated to R24.

### Requirements traceability and verification

| Design requirement | Check and required evidence |
| --- | --- |
| MAPEK-R1. A worker cannot publish an accepted product or alter the Inspector's acceptance authority. | Run disabled-route and enabled integration fixtures. Compare the native Inspector payload, mandatory checks and canonical terminal receipts. Inject stale and tampered evidence. |
| MAPEK-R2. Resource ownership and production priority remain deterministic across restart and contention. | Prove scoped lock and job identity; inject collision, loss of telemetry, pressure, timeout and launcher death. Verify stop targets and a clean subsequent isolated admission. |
| MAPEK-R3. Native experiment, candidate and evidence identities are auditable from the originating proposal. | Validate exact digests and evidence payloads in the original native qualification and evaluation requests. Inject mismatched overlays, unrelated oracles, stale CAPA and changed artifacts. |
| MAPEK-R4. A performance claim requires preserved quality and a matching denominator. | Run the paired protocol with independent acceptance and protected holdout. Verify false acceptance/rejection, rework and retry counts, throughput, queue and observed resource effects. Preserve negative arms. |
| MAPEK-R5. Recovery and rollout use the existing authority and can be reversed within scope. | Rehearse cancellation and disable on an isolated job and verify live read-only process and order observations. Require independently reviewed receipts and the owner decision before testing any later GPU activation. |

The implementation sequence follows M1-A CPU-only placement and evidence capture, M1-B trusted paired runner, M1-C EXP-001, then M2 shared resource coordination. HET-R0 can supply deterministic evidence while the design is reviewed. A/B/C require the separate authorization and baseline above. Any GPU canary belongs to a separately approved M3 scope; knowledge and rollback checks continue through existing mechanisms in M4. The design review and native qualification decisions bind the exact implementation increment. [PR #59 phased plan](../EGM-MAPEK-IMPLEMENTATION-PLAN.md)

Keep the heterogeneous code review separate from PR #59 integration until the affected architecture is approved. The local heterogeneous branch and PR #59 share PR #58 commit `a22e48c5`. Their existing `swe3_phase.py` and `tools/swe3_cpu_preflight.py` bases match. PR #59 does not yet include the separately developed `lrtx/compute_workers.py` CPU/NPU backend. Preserve the deterministic lane as a scoped patch and qualify a laboratory backend separately before the trusted runner is allowed to use it. A branch-level test result for a compute profile is insufficient evidence that the combined PR #59 tree can dispatch it.

## Alternatives Considered

### A separate Autonomic Factory Manager service

An independent service could hold a consolidated model of all activities and apply a single planning algorithm. That simplifies one control diagram. At execution time it would need its own view of admission, recovery ownership, experiment approvals and the state of a running job. When those views diverge, two services could act on the same runtime or each assume the other owns the rollback. The owner's reuse boundary excludes this option. The approved technical plan coordinates through the existing supervisor, AFO control and CRE mechanisms. A read-only view may join their records without owning transitions. [Current supervisor handoff and fencing](../../factory/python/forge_factory/afo/line_progress_supervisor.py)

### Independent resource limits for each worker

Separate CPU and memory ceilings are easy to configure and can protect an individual job from consuming the entire host. When several under-limit processes run together, they can still saturate RAM bandwidth, I/O or thermal headroom. Resource ceilings remain useful inside the existing slice. The owner's arbitration boundary requires shared admission and production priority, with the current lock arrangement and a measured host guard. A hard timeout belongs to the experiment launcher and uses the experiment's own process identity. [Qualification slice](../../deploy/systemd/afo/forge-qualification.slice), [preflight service](../../deploy/systemd/afo/forge-swe3-cpu-preflight.service.in)

### CPU model authoring or repair as the first product work type

A CPU Author might prepare independent drafts while the GPU performs inspection, and a CPU repair worker might free GPU time if most repairs fit a bounded scope. Both also add candidates to the same inspection queue and consume shared host memory. The sampled inspection activity and CPU token measurements do not establish which work would improve accepted artifact throughput. The owner's first experiment keeps the product intervention deterministic. Supplementary model authoring and repair require separate acceptance and throughput comparisons once the evidence backlog and production constraints are observed. [HET-R0 evidence and blocked mixed-workload tests](forge-c-heterogeneous-qualification-evidence.md)

### An efficiency score and promotion policy in the optimizer

A standalone score and fixed thresholds would give the Continuous Improvement Agent a simple decision during observation. The original PR #59 prototype took this approach. Its limits would constitute a second authority and could pass a change with attractive latency but an invalid independent verdict or protected-file change. PR #59 explicitly removed that mechanism. The owner requires the native paired comparison, CRE gate and changed-runtime review to decide distinct parts of qualification. [PR #59 proposal history](../SELF-OPTIMIZING-FACTORY.md)

### Treat equivalent deterministic evidence as qualification for product acceptance

An exact replay can prove that a new worker preserves a checker decision for the same bytes and check versions. The native Inspector still evaluates product semantics and the end-to-end gates establish the accepted outcome. Treating a preflight result as that outcome could hide false acceptance or inflate the performance numerator. The owner restricts evidence replays to deterministic qualification. A→B and B→C need independently verified, completed and comparable native outcomes. [Native independent review](../../factory/python/forge_factory/lrtx/swe3_review.py), [native disposition](../../factory/python/forge_factory/lrtx/swe3_disposition.py)

### Qualification GPU venue

Two venues remain viable under the approved scope. An isolated hardware-equivalent GPU keeps the current production schedule independent, provided runtime, model, driver and workload equivalence can be demonstrated. A separately authorized idle Omniverse2 window offers closer machine fidelity, provided the production order has naturally completed or the owner has placed it out of service. It also needs separate runtime and work-order state so the experiment cannot alter production. The owner chooses the venue when a verified resource or window is available. The current authorized work is local replay and passive observation.

## Detailed Implementation Plan

### Work order and exit conditions

1. **SDD-1, following Goldfish review and owner baseline approval.** Add a versioned supplement under `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/`. Record the reviewed design digest and exact approved requirements scope. Specify the experiment and evidence interfaces, trust boundaries, component amendments and acceptance tests. Link from the existing feature README and leave the historical design and review records intact. Split work by M1-A, M1-B, M1-C and the independently approved heterogeneous integration. Exit with a requirement-to-interface-to-test matrix and no unresolved blocker in the increment being started.
2. **M1-A, verify the existing CPU lab.** Enroll one private qualification scope using the native Feature 014 intake, immutable payloads, and registered operator authority. The isolated launcher verifies same-host production and experiment process identity, CPU-only device placement for both intended models, executable revision, GGUF, quantization, template digest, model settings and the authorized budget. Verify the isolated cgroup, root, socket and resource guard before starting. Exercise a cooperative stop and scoped deadline in a local fixture. Record which pieces are verified and which need the actual lab. Exit with reproducible placement and guard receipts for both roles, with production resources observable and unchanged.
3. **M1-B, qualify a matched experiment through native mechanisms.** A proposal assessment supplies a typed question and hypothesis. `Store.disposition` and the underlying supervisor and maintainer evidence establish that the exact digest is approved for the exact isolated scope. The native intake verifies the authorization, input manifest and work-order identities. Use the existing job identity and epoch for the isolated process. The trusted actor collects canonical disposition and tool results from the native workflow. Verify them before constructing the native paired comparison. Run the existing CRE independent verification on the candidate and baseline revisions, establish the tree-to-export binding, include protected-policy and holdout evidence, and assemble suggested `Change` references from the read-only crosswalk only after verifying their source records. Exit with an isolated, reproducible qualification result with accepted and rejected paths tested. It may show no improvement.
4. **M1-C, run EXP-001.** Pre-register the representative cases, sampling, cache conditions, oracle provenance, required evidence, minimum repeat count, meaningful thresholds, and stopping rules in the native authorized trial manifest. Use distinct native work-order identities with equivalent inputs and one fixed concise Author instruction change. Keep the candidate instruction as a fixture overlay inside the trial. Preserve required design rationale and the independent Inspector. Record startup through final independent disposition, all revisions, retry tokens, expected false acceptance/rejection tests and every stopped case. Report paired totals and uncertainty. Exit with a signed-off scope and an honest result, including a rejected or inconclusive comparison if appropriate.
5. **HET integration after the affected design review.** Start from the eight-file scoped [draft PR #60](https://github.com/jnsagai/forge-c/pull/60) and its explicit provenance from `80819097`. Integrate only the reviewed subset into PR #59. Re-run the regression set on the combined tree, with the feature disabled by default. In the privileged, explicitly isolated configuration, select the candidate copied policy and use one acquisition of the shared lock. Keep model-intensive qualification and product preflight under the existing supervisor resource guard. Exit with verified default behavior, injected stale evidence and lock-collision tests, process-scope rollback and an exact candidate manifest. A/B/C remain separately gated on isolation and evidence.
6. **M2–M4 and GPU qualification.** Use the existing AFO resource authority for simultaneous jobs after observing actual production contention. HET A’s completed-work baseline and qualified B precede C. Production-equivalent matched GPU experiments, any live canary and broader knowledge feedback require their own applicable design, scope and authorization. `check_successor` currently verifies a corrected successor with a required CAPA change. A proactive opportunity can produce offline native comparison and CRE records without a CAPA. The design has yet to establish a qualified proactive GPU admission reason under the existing authority. Treat that gap as a blocker to any such live promotion until the existing admission path is reviewed and authorized for it. Never fabricate a CAPA to satisfy the corrected-successor check.

### Planned files and contracts for the first approved scope

Paths below are the proposed change set for SDD-1, M1-A through M1-C and the opt-in HET integration. The exact SDD increment and any change to the set must trace to the approved revision. M2–M4, production services and owner policy changes require separate scope and remain outside this file list.

| File | Proposed change and rationale |
| --- | --- |
| `docs/designs/forge-c-hierarchical-mape-k.md` | Record approved design digest, decisions and qualification links without replacing the reviewed text. |
| `docs/SELF-OPTIMIZING-FACTORY.md` | Link the approved design and each authoritative evidence class from the current proposal and crosswalk. Remove any ambiguity about the authority of an isolated result. |
| `docs/EGM-MAPEK-IMPLEMENTATION-PLAN.md` | Record the scope, EGM review references, authorized increments, blockers and exact EXP-001/A/B/C results. |
| `docs/designs/forge-c-heterogeneous-qualification-evidence.md` | Record scoped HET qualification evidence and independent outcomes by arm and source revision. |
| `specs/014-durable-local-autonomy/README.md` | Link the separately versioned MAPE-K supplement alongside the existing Feature 014 material. |
| `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/spec.md` | Create requirements, safety and resource invariants, user journeys, acceptance conditions and exact approval reference. |
| `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/plan.md` | Create the approved component mapping, increments, test/infrastructure agreements and rollback boundaries. |
| `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/tasks.md` | Create testable and separately qualified tasks with dependencies and verification scope. |
| `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/contracts.md` | Point to native qualification intake, `Comparison`, `Change`, role review, and CRE schemas. Specify how trusted output maps to each existing field. Keep the corresponding schema and decision authorities with their existing owners. |
| `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/traceability.csv` | Link the exact design and requirement IDs to interfaces, implementation and code tests, plus qualification receipts when available. |
| `factory/python/forge_factory/afo/qualification_intake.py` | Extend existing trusted qualification enrollment only for the approved trial scope. Verify proposal, authorization, exact read-only input manifest and candidate identity before a job becomes eligible. Keep the existing refused, active and repeat behavior. |
| `factory/python/forge_factory/afo/verification_job.py` | Reuse existing ownership and scoped deadline transitions. Extend job metadata only if the approved launcher must bind the experiment resource guard to the existing epoch; retain the current schema and cancellation fence. |
| `factory/python/forge_factory/lrtx/self_optimize.py` | Keep `trace` read-only. Expose candidate, proposal and CRE evidence references for the trusted qualifier to validate, and maintain explicit stale/absent provenance. This reader cannot approve a job. |
| `tools/cre_qualification_batch.py` | Add the trusted paired CPU mode as an extension of existing isolated execution. Bind external authorized CPU lab endpoints, collect native canonical case results, verify oracle and candidate provenance, and serialize the existing comparison and qualification evidence. Keep deterministic replay entry points working as before. |
| `factory/python/tests/test_da014_qualification_intake.py` | Cover live-authority exclusion, exact scope and digests, mismatched authorization, retries and denied experiments. |
| `factory/python/tests/test_self_optimize.py` | Cover stale or reopened corrective evidence, mismatched tree/overlay provenance and advisory trace access. |
| `factory/python/tests/test_cpu_qualification_batch.py` | Add bounded trusted-runner integration fixtures for paired controls, end-to-end attempt accounting, missing evidence, out-of-scope stop, stale oracles and mismatched candidate or role receipts. Tests simulate the endpoints as fixtures, with clearly labeled evidence. Real qualification uses the authorized CPU endpoints. |
| `config/factory/heterogeneous-preflight.yaml` | Import the existing disabled opt-in policy from PR #60 with its tracked 16 GiB floor. A copied policy selects rehearsal behavior. |
| `factory/python/forge_factory/lrtx/heterogeneous_preflight.py`, `tools/swe3_cpu_preflight.py` | Import the exact scoped PR #60 lane, immutable report and existing lock. The isolated invocation uses a single owner of the worker lease. |
| `factory/python/forge_factory/lrtx/swe3_phase.py` | Import the optional exact-evidence attachment only. Preserve unchanged review inputs, verdict authority and unconditional default path. |
| `tools/benchmark_heterogeneous_preflight.py`, `tools/heterogeneous_baseline.py` | Import the reproducible offline arm comparison and task/accepted-work observation helpers. Separate descriptive and qualification data. |
| `factory/python/tests/test_heterogeneous_preflight.py` | Import deterministic equivalence, seal, collision, cancellation and rollback coverage. Verify combined-tree default-disabled inspection and optional evidence scope. |
| `docs/omniverse2-heterogeneous-factory.md` | Import the sanitized operation and rollback guide and link the exact isolated proofs. |

The paired CPU job uses already installed isolated model servers with verified runtime/profile digests. The first runner does not require the separate NPU stack or a new production endpoint. If the existing CPU launch cannot provide the approved behavior and provenance, report M1-A blocked and bring the minimized backend dependencies to a reviewed design decision before adding files or running any other experiment.

## Evidence

The capability matrix identifies the current mechanisms, the live Omniverse2 observations and the gaps for the first increment. The existing draft PR describes the read-only evidence crosswalk. This design extends that work within the owner's phase gates. [Architecture discovery](forge-c-hierarchical-mape-k-discovery.md), [existing MAPE-K proposal](../SELF-OPTIMIZING-FACTORY.md), [implementation plan](../EGM-MAPEK-IMPLEMENTATION-PLAN.md), [PR #59](https://github.com/jnsagai/forge-c/pull/59)
