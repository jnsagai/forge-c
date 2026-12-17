# Forge-C — EGM implementation plan for safety-bounded hierarchical MAPE-K

**Status** The owner approved the reviewed architecture decisions on
2026-12-17. Six implementation blockers remain open. The
[approval and scope](../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/architecture-baseline.md)
bind the frozen design and both reviews. The
[Feature 014 extension](../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/spec.md)
records the derived execution contracts, verification and tasks. CPU qualification, HET integration,
GPU canary and rollout remain gated. PR [#59](https://github.com/jnsagai/forge-c/pull/59)
remains a draft, stacked on [#58](https://github.com/jnsagai/forge-c/pull/58).

## 1. Purpose and source of truth

Improve accepted work products per wall-clock hour without weakening mandatory
quality, evidence, traceability or safety/process constraints. Formalize the
existing factory as a hierarchy of autonomic feedback loops and implement the
smallest independently qualified self-optimization increment first.

This plan specifies the **development and design-review process**, not a new
runtime. Read the [reviewed hierarchical MAPE-K architecture](designs/forge-c-hierarchical-mape-k.md),
[architecture v0.4](DARK-FACTORY-ARCHITECTURE-v0.4.md),
[continuous-improvement contract](continuous-improvement-agent.md)
and [operating status](forge-c-operating-status.md). Re-inventory the source
and installed services before claiming any capability is active.

Feature 014 provides an earlier EGM precedent: [EGM
design/review evidence](https://github.com/jnsagai/forge-c/commit/31231e0c081084e7c78b54ec7f66e211000717f2).
Reuse the review method, not historic approvals, open findings, or mission
grants. A new review is required for the proposed adaptation.

Official EGM references: [repository](https://github.com/google/elephant-goldfish-model),
[Codex integration](https://github.com/google/elephant-goldfish-model/blob/main/docs/codex.md),
[design drafting](https://github.com/google/elephant-goldfish-model/blob/main/docs/designs/draft.md)
and [review and resolution](https://github.com/google/elephant-goldfish-model/blob/main/docs/designs/review.md).

## 2. Separation of concerns

| Mechanism | Responsibility | Authority |
|---|---|---|
| Elephant–Goldfish Model (EGM) | Design authorship, independent critique, resolution and readiness | Design review only; human approval of baseline |
| Hierarchical MAPE-K | Logical runtime coordination of self-healing, configuration, optimization and protection | Existing supervisor, conductor, policy and admission, not a second manager |
| Continuous Improvement Agent | Sealed observations, evidence-linked hypotheses, independent qualification authorization | Existing proposal and supervisor/maintainer reviews |
| CRE and CAPA | Fault classification, reproducer/causal contrast, prevention, effectiveness and independent qualification | Existing protected gate chain and CAPA lifecycle |
| Existing comparison and role admission | Quality-first paired evidence and exact-candidate five-role review | Existing native admission and owner change control |
| Knowledge Store | Evidence-backed lessons, applicability, expiry/retraction | Existing validation and provenance |
| CPU lab and GPU production | Isolated experimentation and qualified production | Resource priority, separate state, explicit canary authorization |

EGM is a development-time method. It is not a new agent in the live factory,
a release authority, a scheduler, a replacement for the independent Inspector,
a CRE decision, or an additional production promotion gate. Preserve the
non-interference and protected-path invariants.

## 3. Sequential gates and deliverables

### EGM-0 — Preflight and source inventory

- Inspect the actual current PR #58/#59 heads and base, applicable AGENTS.md,
  repository instructions, architecture, existing specs/tasks/evidence, and
  available Codex tools. Use an isolated worktree; protect concurrent commits.
- Follow the installed official EGM Codex workflow. Verify the full plugin
  including personas and standards, actual installed version/commit, available
  commands, writable design artifacts and native fresh-context subagent support.
  Check required capability before each phase.
- If missing a required capability, record EGM_REVIEW_NOT_RUN (or exact affected
  phase), missing capability, attempted preflight and remediation. Do not
  pretend same-context review is independent, invent agents or bypass the gate.
  Read-only inventory and unrelated deterministic verification can continue.
- Create a repository source inventory with actual paths, revisions, roles,
  interfaces and tests. Distinguish implemented, deployed, qualified, active
  and demonstrated. Record unknowns, rather than assuming live host access.
- Inspect actual local CPU/GPU endpoints and process/resource boundaries using
  authorized read-only diagnostics. Check current model file digests, model
  templates, quantization, runtime versions and placement. Do not restart,
  install, reconfigure or stop production services during discovery.

**Exit:** preflight record, evidence-backed capability matrix, source inventory
and isolation constraints. Stop any phase whose prerequisites are unavailable.

### EGM-1 — Elephant design drafting

Treat the architecture in PR #59 as a proposal to inspect and refine, not an
approved specification. Use the actual installed EGM draft skill and follow its
section gates and user decisions. Reuse an existing appropriate design under
docs/designs/ if one exists; otherwise propose
docs/designs/forge-c-hierarchical-mape-k.md. Preserve the EGM document format and
semantic boundaries from the installed skill.

Cover the following with concrete source paths, contracts, alternatives and
verification criteria:

- Managed system, observer/effector interfaces, loop hierarchy and timescales.
- Responsibility and authority map for supervisor, AFO/conductor, CRE/CAPA,
  Continuous Improvement Agent, qualification runner and Knowledge Store.
- Cross-loop contention, scope leases, bounded retries, idempotency, arbitration,
  stale evidence, failure escalation, rollback and restart consistency.
- Product acceptance and safety evidence invariants; immutable policy, oracles
  and holdout; protected paths and independent verification; no new gates.
- Existing native Change references, exact-candidate evidence and distinction
  between CRE Git-tree hash and runtime overlay/receipt hash.
- CPU qualification isolation, GPU production priority and resource safeguards.
- Experiment methodology, measurement semantics, known-good and known-defect
  fixtures, pre-registered thresholds and stopping rules.
- Traceable requirements, candidate slices, test strategy and rollback evidence.
- Explicit non-goals: no new scheduler, ledger, promotion policy, LLM router,
  self-approval, model-based forcing of a release, or broad rewrite.

**Exit:** versioned design and owner decisions for each required section.
No design approval is inferred from drafting.

### EGM-2 — Independent Goldfish review

Use the installed EGM review workflow and actual fresh-context reviewers.
Give only the target design and explicitly permitted source context. Do not
transfer the Elephant's discussion history or access hidden holdout answers.
Follow the installed stage-specific standards and gates, including strategic
zoom-out, comprehension, critic/structural review, simplification review and
implementation-readiness checks.

Require source-backed findings and testable observations, especially:

- Is a new Autonomic Factory Manager needed, or do existing supervisor and AFO
  cover coordination? Can deterministic rules suffice?
- Do any proposals duplicate CRE, CAPA, comparison, role admission or the
  continuous-improvement ledger? Are all claimed APIs found in the code?
- Are loop priorities and ownership defined under simultaneous production
  recovery and CPU experimentation? Can the optimizer starve production?
- Can the candidate tamper with oracle, holdout, thresholds, policy, evidence,
  or reviews? Is a stale/reopened CAPA correctly surfaced and escalated?
- Does the same-candidate binding prove the distinct tree/overlay identities
  through authentic native receipts, rather than comparing unrelated hashes?
- Is quality-first comparison correctly applied to known-defective fixtures?
  Are cached inputs, output/reasoning counters, retries and blocked runs handled?
- Can the smallest end-to-end increment be implemented without speculative
  new components, fake approval, uncontrolled CPU/GPU effects or runtime drift?

**Exit:** immutable review target revision/digest, native reviewer isolation
evidence, source inventory, severity-ranked findings and review status.
Keep authorized private evidence outside the public Git repository.

### EGM-3 — Elephant resolution and design baseline

Use the native EGM resolution procedure. Record each material finding,
source-backed response, owner decision where required, affected requirement and
test. Revise the design with explicit change rationale. Allow one full
review/resolution cycle per scoped design revision, then targeted re-review of
changed blocking findings. Treat the cap as a stop/escalation mechanism, not a
permission to ignore a blocker.

No implementation of affected code while blockers remain. Architectural or
safety/authority ambiguities that affect multiple increments block all affected
increments. Ask the owner to approve the exact reviewed design baseline and its
open/deferred findings. An unreviewed or rejected baseline remains unapproved.

**Exit:** reviewed design digest/revision, resolved/deferred finding ledger,
owner approval of the applicable scope, or explicit blocked status.

### SDD-1 — Derive implementation specifications

After the applicable design baseline is approved, follow the repository's
existing Spec-Kit/spec-driven conventions (investigate before assigning a new
feature number). Maintain traceability from approved design to requirement,
task, interface, test and qualification evidence. Plan small independently
qualified slices. Update PR #59, retaining draft status. Do not implement a
new architecture merely to satisfy the plan.

**Exit:** scoped requirements, contracts, implementation plan, dependency/task
ledger, acceptance criteria and verification matrix; all versioned.

## 4. Implementation increments after the design gate

| ID | Increment | Exit criteria |
|---|---|---|
| M1-A | CPU qualification boundary and baseline capture | Verified CPU-only placement, separated state/ports/worktrees, model/runtime/config hashes, resource guard and baseline metrics; no GPU config change |
| M1-B | Trusted paired experiment runner | Existing approved proposal intake, immutable inputs and oracle, native CRE evaluation, actual evidence verification, native comparison/qualification receipt and existing Change references |
| M1-C | EXP-001 | Matched representative baseline/candidate results with quality, tokens, closure time, retries and independent evidence; no claim on inconclusive data |
| M2 | Cross-loop resource coordination | Existing supervisor/conductor handles contention, pause, scope ownership and escalation through tested deterministic controls |
| M3 | Controlled GPU canary (separate authorization) | Matched GPU-specific quality/speed evidence, native five-role review and owner decision; isolated from live work products |
| M4 | Verified knowledge feedback and rollback | Existing lesson validation, CAPA recurrence/effectiveness, versioned rollback tested and recorded |

Do not treat the original read-only crosswalk in PR #59 as a qualification
runner. Integrate it into the trusted runner without changing its lack of
production authority. Generate native sealed receipts before reviewer
evaluation; never retrofit an already approved request. Verify provenance and
candidate mapping; a matching reference format is not evidence authenticity.

### EXP-001: concise Author output

Hypothesis: concise task/action/result output at an unchanged Author workload
reduces generated tokens and closure time without degrading product quality.
Compare the approved isolated CPU baseline with one candidate prompt change.
Bind both arms to the same authorized model, quantization, effort, context, tool
policy and Inspector. Report results within the measured CPU scope. Mandatory artifact content and rationale, independent
inspection, all ASPICE requirements and safety evidence remain unchanged.

Protocol:
1. Use authorized fixed fixtures (known-good and known-defective, representative
   work orders, separate holdout). Record fixture IDs, content hashes, expected
   findings/verdicts, tools and oracle versions. Candidate cannot modify them.
2. Run matched CPU baseline/candidate with verified same model artifacts and
   settings, workload, approved tools and acceptance policy. Separate cold/warm
   cache runs; interleave or randomize run order, record seeds where supported
   and load; choose repeat count and uncertainty method **before** running.
3. Include all attempts, repair/retry tokens, failures, timeouts and blocked runs.
   Missing measures are unknown, not zero. Work product denominator refers to
   independently accepted positive products; known negative fixtures test false
   acceptance, not productivity credit.
4. Use the existing native paired Comparison contract, with pre-registered
   measurable benefit thresholds and no quality regression. Record generated
   tokens/accepted product, input/cache counters, closure time/accepted product,
   first-pass approval, retries, tool time/duplicates, false acceptance/rejection,
   mandatory evidence/traceability, coverage and tail latency. Distinguish
   visible output, reasoning counts when metered, and end-to-end time; never
   request/store hidden thought text. Do not double-count reasoning tokens.
5. Apply the existing CRE protected-files, policy integrity, reproducer,
   prevention, process/quality, golden and holdout checks as applicable.
   Preserve native semantics for FIX vs CHANGE, no quality bypass. Corrective
   work references an existing CAPA; a conforming efficiency opportunity uses
   the existing proposal ledger instead of a fabricated CAPA.
6. If improvement is not demonstrated, preserve the negative/inconclusive
   evidence and revise or close the hypothesis under existing controls. A CPU
   improvement is not proof of GPU improvement.

### Resource and deployment authority

Use installed CPU-only Ornith/Qwen profiles and the existing low-priority
qualification mechanisms in PR #58. Verify no experimental work shares the
live runtime root or endpoints; maintain resource limits and a production guard
for RAM/swap, CPU competition, IO, thermals and GPU service latency. Stop
qualification before contention threatens the live factory. Existing supervisor
and resource arbitration retain priority. No new GPU process, runtime change,
production restart, rollout, policy mode change, merge, or canary without
explicit authorization and all required native approvals.

## 5. Reporting and definition of done

At each milestone record code revision, EGM status, approval status, executed
commands/test summaries, evidence references, blocked items, limitations, and
next increment. Treat a plan, synthetic tests, isolated replay, qualification
and actual production results as distinct evidence classes. Use statuses such
as NOT_RUN, BLOCKED, FAILED, PASS and INCONCLUSIVE with reasons; don't advance
the native state machine based on generated prose.

The first delivery is successful when the applicable EGM-reviewed and
owner-approved design scope is traced to the native implementation and evidence,
a CPU experiment can traverse Monitor → Analyze → Plan → Execute →
Knowledge feedback using the existing mechanisms, and any claimed improvement
is backed by comparable independent measurements. This may produce a negative
result: honest rejection is a valid experiment outcome. GPU admission and
deployment remain separate. Update PR #59 (still draft) and leave main and
production untouched. Rebase/retarget onto the merged PR #58 when appropriate
and revalidate the diff; do not merge on the owner's behalf.
