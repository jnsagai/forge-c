# Forge-C — Safety-bounded hierarchical MAPE-K

**Status:** architecture proposal and read-only integration increment (PR #59,
stacked on PR #58). Neither qualification nor production deployment is authorized
by this document. References are to the underlying versioned implementation,
not a new parallel manager.

## 1. Architectural decision

Adopt hierarchical Monitor–Analyze–Plan–Execute–Knowledge (MAPE-K) as the
cross-cutting architectural pattern for the existing Forge-C control,
optimization, reliability and knowledge planes. Preserve the existing
[Dark Factory architecture](DARK-FACTORY-ARCHITECTURE-v0.4.md) and
[continuous-improvement operating contract](continuous-improvement-agent.md).
The managed system is the software engineering factory, including its product
workflows, model runtimes, tools, services, resources and acceptance artifacts.
A successful product workflow is not by itself evidence that the factory is
self-adapting.

The architecture distinguishes immediate recovery, causal corrective and
preventive action, and proactive efficiency improvement. They use shared
knowledge and existing verification machinery, but have different purposes
and authorization boundaries.

```mermaid
flowchart TD
    POLICY[Owner policy, safety and release constraints]
    SUP[Existing supervisor / conductor / admission authority]
    HEAL[Self-healing: operational recovery]
    CONFIG[Self-configuration: approved runtime and work-order configuration]
    OPT[Self-optimization: Continuous Improvement Agent]
    GUARD[Self-protection: independent enforcement and invariants]
    CRE[CRE reliability assurance: registry, reproducer, prevention, promotion gate]
    CAPA[CAPA: verified corrective and preventive action]
    LAB[Isolated CPU qualification]
    CANARY[Explicit GPU canary and change control]
    PROD[GPU 4C production: author, independent inspector, deterministic gates]
    KNOW[Existing knowledge and incident ledgers / sealed evidence]
    POLICY --> SUP
    POLICY --> GUARD
    SUP --> HEAL
    SUP --> CONFIG
    SUP --> OPT
    HEAL --> CRE
    CRE --> CAPA
    CAPA --> LAB
    OPT --> LAB
    CONFIG --> LAB
    LAB --> CRE
    CRE --> CANARY
    GUARD --> CANARY
    CANARY --> PROD
    PROD --> SUP
    PROD --> OPT
    PROD --> KNOW
    KNOW --> CAPA
    KNOW --> OPT
    KNOW --> HEAL
    GUARD --> PROD
```

Arrows express logical responsibility and feedback, not a new executable
scheduler. In this increment the existing supervisor and admission
mechanisms retain authority. A higher-level arbitration policy is a future
integration of those mechanisms, not a second supervisor.

## 2. Loop decomposition and authorities

| Loop | Monitor | Analyze | Plan | Execute | Knowledge |
|---|---|---|---|---|---|
| Self-healing (fast) | Existing model-free probes, health/heartbeat, incident events | Supervisor router and CRE failure classifier | Existing recovery policy, bounded retry/breaker, scoped repair dispatcher | Existing Fabro or independent repair worker, verified rollback | Incident and CRE ledgers; validated repair lessons |
| Self-configuration (event-driven) | Runtime inventory, immutable work-order input and role status | Existing readiness, compatibility, resource checks | Pinned runtime/change manifest, role/owner review | Existing authorized conductor/admission; reversible changes only as allowed | Versioned runtime manifests, qualifications, work-order provenance |
| Self-optimization (slow) | PR #58 observer, sealed model-call and manufacturing KPIs, private exchange export | Existing report assessment, evidence-linked improvement proposal | Native hypothesis/experiment and independent supervisor + maintainer approval | Isolated matched CPU replay, CRE qualification, native changed-runtime review, separate GPU canary | Improvement ledger, CRE evidence, measured comparison and validated lessons |
| Self-protection (continuous) | Scope, policy, evidence hashes, privileges, resource telemetry | Deterministic invariant enforcement, audit and detection | Deny, contain, pause, offline escalation under existing policy | Existing sandbox, role grants, quality gates, supervisor, release controls | Protected policy versions, audit events, retractions |

A CAPA is a causal sub-loop within CRE, not a generic recovery attempt:
Monitor = registered occurrence; Analyze = triage and frozen reproducer;
Plan = verified cause, correction and preventive test; Execute = isolated
candidate plus independent verification and authorized change; Knowledge =
CAPA history, reproducer, prevention and effectiveness observations. A
recurrence reopens the existing CAPA and retracts affected lessons. No new
CAPA state machine or failure registry is introduced.

### Arbitration policy (design target; no new runtime in PR #59)

1. Immutable product and protection constraints have precedence over every
   adaptive objective. Quality, mandatory evidence, traceability, independent
   inspection and acceptance policy must not be weakened.
2. Live recovery and production continuity have priority over experimental
   work; if production latency, memory pressure, IO or thermals degrade, the
   authorized resource controller suspends qualification first.
3. Keep the existing per-scope leases, bounded retries and circuit breakers.
   No concurrent adaptation of the same candidate/configuration. Changes that
   affect different loops require explicit interaction review rather than
   independently deploying two changes against the same baseline.
4. Escalate an unrepairable or exhausted incident to offline attention.
   Reject or preserve an unproven optimization as an experiment; never
   silently lower an acceptance threshold or repeatedly retry without evidence.
5. The proposal agent cannot write live runtime state, change the verifier,
   frozen fixtures, policy or protected files, approve itself, or self-promote.
   Any later automation must run through existing authorization, model-free
   supervision and change control. No administrative capability is granted
   by this proposal.

The timescales are relative to the workload, not new polling settings:
protection is continuous, repair is event/health-poll driven, configuration is
event driven, and optimization analyzes completed/representative windows or
qualified opportunities. Knowledge updates only on verified events and can
expire/retract.

## 3. Use the existing implementation (no duplication)

| Contract / mechanism | Authority |
|---|---|
| Private model-exchange export, native KPI measurement, sealed case-level snapshots | Existing LRTX exporter, PR #58 floor/KPI workers, improvement_efficiency |
| Opportunity, assessment, proposed experiment, two independent eligibility reviewers | PR #58 continuous_improvement.Store and MCP; approval authorizes **isolated qualification only** |
| Fault fingerprint, reproducer, causal contrast, preventive test, recurrence and effectiveness | Native CRE/CapaRegistry, existing CAPA lifecycle |
| Policy, security and quality qualification, frozen golden and holdout suite | Native CRE promotion evaluator; hard gates determine result, not speed |
| Paired comparison of quality and speed | PR #58 improvement_comparison.Comparison, sealed comparison.json |
| Role review for changed successor runtime | PR #58 improvement_pre_run: continuous-improvement, author, inspector, supervisor, maintainer; exact candidate and every listed change |
| Supervisor admission and actual release/change control | Existing runtime admission, supervisor and owner authorization; no new path |
| Verified lessons, expiry and retraction | Existing Knowledge Store and CRE links, not a new knowledge store |

CRE has an existing seven-step promotion gate (protected files; policy
integrity; reproducer; prevention; process/quality; golden benchmark;
holdout). **Do not implement another promotion gate.** Its
ELIGIBLE_FOR_OFFLINE_REVIEW never authorizes deployment. Its declared mode
must be read from the relevant deployed policy, not from assumptions about
main; the repository policy remains OBSERVE_ONLY unless legitimately changed.

PR #58 already defines quality-first comparison: no quality regression,
and a demonstrated quality gain or speed gain without speed-measure
regression. It also binds comparison evidence to the candidate runtime and
predecessor and requires all five role evaluations. The original PR #59
prototype's independent heuristic planner and fixed 20%/15%/p95 gate are
removed. Thresholds belong in the trusted, pre-registered native experiment
Comparison measures, not a separate optimizer policy or a retrospective
candidate choice. Per-artifact generated tokens, total closure time, retry
tokens, cache and tail latency can be included as native measures with
explicit units, matching inputs and definitions. Never count fixture-level
FAIL as product acceptance; false acceptances are quality regressions.

### Corrective versus proactive work

- **Corrective:** a classified failure/nonconformity already tracked in the
  CRE registry requires its existing CAPA, frozen RPR and preventive evidence.
  Reopen an existing CAPA on recurrence instead of creating duplicates.
- **Opportunity:** a slower-than-desired but conforming process enters the
  Continuous Improvement Agent's proposal ledger, not a fabricated CAPA.
  If experiments expose a real defect, link to the native CAPA process.
- Both use CRE qualification of the affected change and the PR #58 paired
  comparison / role admission path when a runtime change is requested.
  Module-independent process improvement is not permission to change product
  acceptance requirements.

## 4. Native evidence crosswalk — implemented in this PR

The revised self_optimize module is a read-only projection of existing
records. It reads a selected sealed improvement brief using Store.brief,
the native proposal disposition using Store.disposition, and the specified
CAPA and CRE promotion records from the existing incident database using
SQLite URI mode=ro/query_only (CREStore's normal constructor migrates and
must not be invoked for this read). It validates the existing CRE JSON
contracts and ledger projection. It uses native Change models and, when
explicitly requested, delegates review/comparison evaluation to the native
improvement_pre_run.check. It neither creates nor advances a CAPA, proposal,
promotion record, experiment or reviewer decision.

```bash
PYTHONPATH=factory/python python -m forge_factory.lrtx.self_optimize \
  --improvement-db /approved/path/improvement.sqlite3 \
  --evidence-id "$IMPROVEMENT_BRIEF_SHA256" \
  --kind corrective \
  --cre-db /approved/path/incidents.sqlite3 \
  --capa-id "$EXISTING_CRE_CAPA_ID" \
  --promotion-id "$EXISTING_CRE_PROMOTION_DECISION_ID"
```

For a proactive opportunity use `--kind opportunity`; omit CAPA unless it
already exists and is relevant. At the early proposal stage promotion and
review evidence may not exist; omit those arguments. Use
`--review-directory /approved/path/pre-run-reviews/WO-...` to inspect the
existing request, evaluations and comparison in the native format. Do not
infer a full admission from the displayed native check: native check_successor
also verifies runtime overlay, qualification receipt and local changed CAPA.

The crosswalk emits only references/statuses, not raw logs, free-text
proposals, findings, private evidence bodies or model reasoning. The following
optional reference entries use **the exact existing Change schema** and are
intended for the trusted qualification runner to include in a *new* native
qualification receipt and review request alongside all required native changes:

| Change.id | Change.evidence |
|---|---|
| CI-PROPOSAL | Existing content-addressed proposal ID |
| CRE-CAPA:<id> | SHA-256 of canonical current CAPA record |
| CRE-PROMOTION:<id> | SHA-256 of canonical existing CRE decision record |

All entries must be included in the qualification receipt before calculating
its digest and collecting the existing role evaluations; never retrofit an
approved request. These are provenance references, not extra approval states.
Native local line CAPAs (e.g. LCAPA) must not be confused with global CRE CAPA
IDs; explicitly map relevant IDs in the qualification evidence. Preserve the
native FACTORY_RUNTIME_DIFF and actual changed local CAPA entries.

At review time the trusted runner recomputes these references and verifies
the same candidate and provenance. The crosswalk displays whether a reference
matches currently selected records; a reopened/changed CAPA can make an old
reference stale even if historical native reviews remain readable.
A mismatch, missing evidence or reopened relevant cause requires independent
review through existing controls, not editing historical receipts. The
crosswalk itself never returns an approval; TRACE_ONLY means records were
read, not that they are sufficient, authorized, fresh or mutually causal.
An eligible native review is shown separately from reference matching.
The operator-supplied selection is not proof of causal association.

**Hash domain distinction:** a CRE decision binds the SHA-256 of the Git tree
listing and policy/benchmark; a runtime review binds the runtime overlay
manifest SHA-256 and qualification receipt. They are distinct hash domains
and must not be equated. The trusted qualification runner must establish
their provenance mapping to the same candidate, verify actual evidence
contents and authenticate the reviewer/runner. This read-only increment does
not enforce that mapping in live admission, verify signatures, run CPU/GPU
inference, schedule experiments, or open a release channel.

CLI code 0 = readable trace only, code 2 = unavailable/invalid reference.
Every output has production_authorized=false. No persistent ledger or
second state transition is introduced.

## 5. OmniVerse2 CPU / GPU workflow (next increment)

1. Inspect actual deployment revisions and CPU model/runtime digests, including
   Ornith and Qwen template, quantization, placement, context, affinity, seed,
   batch size and memory residency. Use separate ports, worktrees, state and
   low-priority qualification slice already described in PR #58. Protect GPU
   production; do not assume CPU and GPU are resource-independent.
2. Read native KPIs and an existing improvement brief. Record an opportunity
   using the existing MCP assessment/proposal mechanism. Obtain the supervisor
   and maintainer native qualification authorization. For defects, link the
   existing CAPA/reproducer and prevention tests.
3. Freeze comparable valid and defective fixtures with independent expected
   results, golden and hidden holdout suites outside candidate scope. Predeclare
   sampling, repeats, cold/warm protocol, token meter, closure time, quality
   and thresholds. Run matched baseline/candidate CPU tests in randomized or
   interleaved order; include all repeats, retries, repairs and failure outcomes.
   CPU model quality is a screen; do not extrapolate wall-clock speed to GPU.
4. Use the existing CRE promotion evaluator on the candidate and baseline
   commit (FIX with RPR for a defect; CHANGE for a process opportunity). No
   skip-quality for release qualification. Bind actual candidate, frozen
   fixture hashes, oracle results and CRE decision into the existing sealed
   comparison and qualification receipt; collect the crosswalk references from
   native records. A qualified defect also needs its native CAPA lifecycle
   evidence; do not mark EFFECTIVE from synthetic or single-run data.
5. For a changed runtime gather the native five independent role evaluations
   of this exact request, all changes, comparison and receipt. Preserve
   existing changed-runtime admission. Separately authorize the GPU canary
   with the real production model/runtime on isolated work. Repeat matched
   quality/time checks; only owner change control may approve rollout.
6. Monitor real subsequent comparable exposures. Use CRE effectiveness
   evaluation and lesson validation/retraction; on regression use the native
   rollback and incident/CAPA mechanisms. Record negative results in existing
   provenance/measurement ledgers. Reopen rather than erase failed experiments.

### First experiment

EXP-001: compact Author output on an unchanged, qualified workflow. Measure
generated tokens per independently accepted artifact, total closure time, first
pass approvals, retries, false accepts, mandatory evidence and required
rationale. Pre-register fixture-specific thresholds and native balanced
quality/speed measures. Preserve all ASPICE artifacts and safety/process
requirements. Compare native baseline and candidate outputs, not narrative
length alone. Subsequent experiment opportunities: structured inspection,
delta repair, tool result reuse with invalidation, context selectivity,
adaptive effort, deterministic offload and stop-on-verified-evidence.

## 6. Traceability, validation and implementation boundaries

| Increment | Deliverable |
|---|---|
| Current PR #59 | Architectural decision, hierarchy, responsibility/authority mapping and read-only native evidence crosswalk; tests using actual PR #58 source and synthetic native stores |
| Next | Integrate crosswalk into trusted CPU runner that assembles existing comparison/qualification receipts and verifies candidate/provenance mapping; run EXP-001 using existing services |
| Later | Coordinate resource arbitration through existing supervisor/conductor, then controlled canary, rollback and verified learning via native control plane |

Test the integration without models:

```bash
PYTHONPATH=factory/python python -m unittest discover \
    -s factory/python/tests -p test_self_optimize.py -v
```

Tests use native improvement, pre-run comparison and CRE store code, including
stale CAPA reference detection, missing evidence, pending role reviews and the
absence of a separate production authority. Full qualification on OmniVerse2,
authentication of linked evidence, actual CPU/GPU efficacy, full CI and
active production authorization are not established by these tests.

## 7. Foundations

Kephart & Chess, *The Vision of Autonomic Computing* (IEEE Computer, 2003),
and IBM's MAPE-K autonomic manager pattern provide the conceptual foundation.
The Forge-C design extends the pattern with independent reliability assurance,
explicit qualification of adaptations and safety/process constraints; it does
not imply ISO 26262 compliance, an ASPICE capability rating or a safety release.
