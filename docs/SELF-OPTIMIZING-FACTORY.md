# Forge-C — Safety-bounded self-optimization

**Status:** experimental, offline MVP. No production authorization.  
**Initial environment:** OmniVerse2 CPU qualification lane; GPU remains production.  
**Related:** [Dark Factory architecture v0.4](DARK-FACTORY-ARCHITECTURE-v0.4.md),
[operations](OPERATIONS-v0.4.md), LRTX model-exchange exporter.

## 1. Goal

Maximize **correct, independently accepted work products per wall-clock hour**
instead of maximizing model tokens per second. Reduce computation that does not
improve work-product quality. This is process optimization, not relaxation of
ASPICE or functional safety obligations. The quality oracle and release policy
are outside the optimizer's authority.

A product workflow repairs product defects; the existing supervisor repairs
factory incidents. The new optimization lane improves **how** the factory works,
using past executions as measurements and experiments as evidence. These three
loops must remain separately authorized.

```mermaid
flowchart TD
    GPU[GPU production: version-pinned Author and Inspector] --> OBS[Read-only telemetry]
    OBS --> ANALYZE[Deterministic profiler / hypotheses]
    ANALYZE --> BACKLOG[Experiment backlog]
    BACKLOG --> PATCH[Scoped candidate change in isolated worktree]
    PATCH --> CPU[CPU: matched baseline and candidate fixtures]
    CPU --> ORACLE[Independent oracle and deterministic checks]
    ORACLE --> GATE[Advisory comparison gate]
    GATE -->|Rejected / blocked| BACKLOG
    GATE -->|Eligible| REVIEW[Human review of evidence and protected diff]
    REVIEW --> CANARY[Explicit GPU canary authorization]
    CANARY -->|Regression| ROLLBACK[Revert to pinned baseline]
    CANARY -->|No regression and approval| PROMOTE[Versioned production promotion]
    PROMOTE --> GPU
    PROMOTE --> KNOWLEDGE[Validated lessons and experiment journal]
    KNOWLEDGE --> BACKLOG
```

Only **profiler hypotheses and the advisory comparison gate** are implemented
by this PR. The other boxes describe planned integration, not delivered runtime
capabilities. No daemon, production connection, tool dispatch, scheduled run,
candidate patch generation, actual GPU canary, or automatic promotion is added.

## 2. Boundaries

| Plane | CPU qualification | GPU production |
|---|---|---|
| Runtime | Separate existing CPU-only server, endpoint, process and state | Existing pinned 4C configuration |
| Data | Frozen authorized fixture snapshots; separate worktree and outputs | Live work orders; metrics may be observed read-only |
| Change authority | One allowlisted optimization per experiment | Explicit owner-approved release only |
| Safety and quality | Independent reference oracle, same required checks | Existing independent Inspector and all gates |
| Resources | Resource-controlled best-effort work | Priority; qualification pauses on production degradation |

The optimizer must not alter policies, mandatory checklist coverage, release
criteria, evidence integrity, input requirements, independent Inspector identity,
test oracles, security permissions, model signatures, or production endpoints.
Noncompliance results in BLOCKED, never a conditional PASS. No ISO 26262,
ASPICE capability, safety release, or production release can be inferred from
an experiment result.

Before integrating a runner, enforce these constraints outside the LLM with
isolated service account, filesystem permissions, process/cgroup limits, egress
restrictions, and an allowlisted diff checker. The experiment agent must not have
a write-capable production Git credential. Never put raw model exchanges,
customer code, credentials or audit evidence in a public experiment branch.
Keep private outputs on the workstation; only sanitized aggregate measurements
or authorized fixtures may be shared.

## 3. M0: implemented CLI (read-only, no dependencies beyond Python)

Use the checkout and Python environment of the isolated qualification line.
The existing exporter writes private reports; do not commit them. Point the
export at the correct Fabro store and selected run(s), not a whole production
history by default.

```bash
umask 077
python -m forge_factory.lrtx.model_exchanges runs --db "$FABRO_DB"
python -m forge_factory.lrtx.model_exchanges export \
    --db "$FABRO_DB" --run "$RUN_ID" --out "$AUDIT_DIR"

python -m forge_factory.lrtx.self_optimize propose \
    --nodes "$AUDIT_DIR/nodes.csv" --limit 10
```

The planner uses the actual exporter column names and emits only JSON status,
node identifiers, aggregate counts and suggested experiment classes. It flags
identical tool calls, repeated visits/retries, large output per call (excluding
nodes with observed truncation), and large prompt per call. Initial output and
prompt thresholds (respectively 1,000 and 8,000 tokens per call) are deliberately
simple observation heuristics, not estimates of redundant tokens or universal
limits. Ranking is by observed node model time, **not projected savings**.
A repeated tool call can be necessary; a large prompt can be appropriate.
No hypothesis itself changes the workflow.

### 3.1 Paired comparison

```bash
python -m forge_factory.lrtx.self_optimize evaluate \
    --manifest "$QUALIFICATION_DIR/experiment-results.json"
```

The evaluator accepts a JSON manifest with this exact top-level shape:

```text
schema                    "forge-c/self-optimize/1"
experiment_id             unique experiment identifier (e.g. EXP-001)
change                    exactly one supported change name, see §5
lane                      "cpu-qualification"
fixture_manifest_sha256   SHA-256 of frozen independent fixture definitions
baseline_config_sha256    SHA-256 of frozen baseline config
candidate_config_sha256   SHA-256 of changed candidate config
cases                     [{id, expected_verdict: PASS | FAIL}, ...]
pairs                     [{case_id, repeat, baseline: trial, candidate: trial}, ...]
```

Each trial has exactly the following attributes:

| Attribute | Meaning |
|---|---|
| run_id | Unique Fabro run identifier; no duplicates across either side |
| context_sha256 | Digest of matched execution context (fixture, seed/sampling settings, model blob hashes, runtime/build, CPU placement, prompt/context limits, tools, meter, load protocol); excludes only the declared experimental config delta |
| config_sha256 | Corresponding full baseline/candidate configuration hash |
| evidence_sha256 | Digest of independent runner evidence bundle for this trial |
| verdict | PASS / FAIL / BLOCKED according to the observed product run |
| input_tokens | Actual metered input tokens for the complete trial, including repair/retry calls; counting definition must be matched |
| output_tokens | Actual metered generated tokens for the complete trial, including hidden reasoning counts only when the runtime's output count includes them, never double-counting |
| wall_ms | End-to-end wall-clock duration in milliseconds, positive |
| checks | Exact boolean keys listed in the module's REQUIRED_CHECKS |

The independent runner must produce all six checks: fixture oracle (including
expected finding identities/severities for defective fixtures), mandatory
evidence completeness, traceability, Inspector independence, quality-gate
integrity, and no unexpected changes. A negative fixture is a deliberate defect:
the correct outcome is FAIL, with the expected defects identified; a PASS on
that fixture is a false acceptance. A true `quality_gate_integrity` for a negative
fixture means the gate operated correctly, **not** that the bad artifact passed.
A BLOCKED, missing result, false assertion or wrong verdict is not acceptable.

**Trust limitation of M0:** the evaluator validates field structure, hash
format, matching config/context claims, unique run IDs, balanced pairs and
outcomes. It does not retrieve the underlying artifacts, recompute the fixture
or evidence hashes, prove measurement authenticity, verify the scope of the
actual configuration diff, attest execution on CPU or authenticate the runner.
The manifest must be constructed outside the optimizer from independently
collected measurements; never let the candidate manufacture the check values.
An eligible report is merely a review signal; runner provenance and actual
evidence must be verified before any canary. The manifest is not a signed
qualification package.

### 3.2 Gate and metric definitions

- Require at least one known-good and one known-defective fixture, the same
  set of at least three repeats for every fixture, and exactly one baseline
  and one candidate per pair. Require unique run IDs and matching context hash
  inside each pair. A broader representative fixture suite and more repeats
  are mandatory before drawing general conclusions about production.
- Require every baseline run to satisfy the independent oracle; otherwise
  the experiment is BLOCKED. Require every candidate to satisfy it, otherwise
  REJECTED. A missing required check is invalid input, not a pass.
- Generated tokens per approved positive artifact =
  total output tokens across **all** trials (including expected negative
  runs and retries) divided by independently correct positive approvals.
  The denominator is kept identical through the quality gate. Input tokens
  are reported separately (cached and uncached breakdown belongs in the
  full runner evidence). Counts alone are not a proxy for elapsed time.
- Initial thresholds: at least 20% lower generated tokens per approved artifact,
  at least 15% lower **total** wall time, no more than 10% regression in
  the nearest-rank p95 of candidate/baseline paired wall-clock ratios.
  Tail and aggregate metrics limit tradeoffs hidden by averages.
  These owner-reviewable research defaults are not validated production targets;
  relaxations require a separate policy change, never an optimizer patch.
- Always report `production_authorized: false`. Exit codes:
  0 for hypotheses or ELIGIBLE_FOR_GPU_CANARY_REVIEW; 1 for REJECTED;
  2 for BLOCKED/malformed evidence. No command performs a promotion.

The synthetic unittest fixtures exercise all branches without starting a model.
A demonstration of improvement on synthetic data is not a hardware result.

```bash
PYTHONPATH=factory/python python -m unittest discover \
    -s factory/python/tests -p test_self_optimize.py -v
```

## 4. M1: implement the CPU experiment runner next (not in M0)

1. **Discovery and isolation:** inventory actual 4C production commit, workflow
   and prompt versions, Fabro store, locally deployed CPU model digests/runtime
   and GPU resource usage. Do not infer identity merely from filenames or
   quantization labels. Check actual CPU-only placement via runtime telemetry.
   Use separate ports, data roots, job IDs, worktrees, state and logs. Preserve
   immutable product inputs. Verify no experimental deployment or process is
   attached to the live production tree.
2. **Freeze:** snapshot the baseline config and approved fixture manifest,
   including positive, deliberately defective, boundary and ambiguity cases.
   Associate expected finding IDs, gate/evidence templates, traceability and
   possible upstream invalidations. Use authorized fixtures from SWE.1–SWE.6;
   start with a small matched subset and expand. Keep a holdout set inaccessible
   during candidate generation to avoid overfitting. Hash artifacts and tool
   versions; record seeds/sampling parameters and load protocol.
3. **Run:** change only one prompt/config property in the candidate. Execute
   interleaved or randomized baseline/candidate orders with identical CPU
   model files, prompt template, context, quantization, affinity, threads,
   tools, seeds where supported, and comparable initial cache state. Record
   cold and warm runs separately; do not mix measurements. Include all
   repeated and failed calls, not selected successful attempts. Avoid
   concurrent heavy CPU jobs in a paired measurement unless the same
   controlled concurrency is part of both conditions.
4. **Protect:** use CPU service cgroup and resource guard that pauses
   qualification if production GPU service degrades (latency, VRAM, host
   memory pressure, swap activity, thermals or power considerations).
   Determine limits by measuring this host, not by guessing. Ensure
   production tasks and compilation have headroom; CPU and GPU still share
   host memory, IO, power and thermal budgets.
5. **Observe:** export sanitized per-node metrics plus full end-to-end wall
   time, acceptance state, retries, tool time and token counts from trusted
   process/run events. Treat missing counters as unknown, not zero. Capture
   artifact/evidence hashes and independent oracle results in append-only
   records owned by the runner, not the model. Recompute and verify hashes,
   trust boundary and actual changed paths before invoking M0.
6. **Evaluate:** run independent reference checks and the advisory comparison.
   Archive manifests, logs and rejection reasons. Add a confidence interval
   and sample-size policy for a representative suite before any regular
   promotion. Do not cherry-pick repeats, change fixture outcomes or tune
   thresholds to rescue a candidate.
7. **Canary:** after review, explicitly authorize an isolated GPU run with the
   actual pinned production model and runtime. Re-run matched quality and
   throughput checks, including load. A CPU result shows algorithm/workflow
   promise, not GPU speed or behavior. Do not let a candidate write live
   production work products during canary.
8. **Promote:** owner-approved versioned change with independent evidence,
   protected-diff enforcement, rollback commit/config and health guard.
   Stage rollout; rollback on any quality or throughput regression. Record
   lessons only after verification, with provenance and retraction support.

## 5. Initial experiment backlog

| ID | Change field | Experiment | Preserve |
|---|---|---|---|
| EXP-001 | concise-output | Author: do work, emit compact result; eliminate redundant narration | Complete workproducts, required rationale and tools |
| EXP-002 | structured-inspection | Inspector: verdict, findings, evidence references | All checklist items, separate session, finding accuracy |
| EXP-003 | delta-repair | Repair only findings and impacted dependencies | Full reinspection where required; upstream invalidation |
| EXP-004 | deduplicate-tools | Reuse unchanged, successful deterministic read results | Invalidate cache on artifact change; do not suppress required repeats |
| EXP-005 | context-selectivity | Refer to evidence; avoid redundant tool output/context | Required context, cache/prefix behavior, causal dependencies |
| EXP-006 | adaptive-effort | Task-calibrated reasoning, escalation on uncertainty/failure | Difficult and safety-relevant work retains needed effort |
| EXP-007 | deterministic-offload | Use deterministic validation instead of LLM judgment where specified | Tool coverage, versioning, failure reporting |
| EXP-008 | stop-on-evidence | Orchestrator stops only after verified completion | Independent gate, quality and evidence completion |

Start with EXP-001 alone on a small known-good and known-defect suite. If the
CPU context and templates match GPU use, token counts may transfer; elapsed time
will not necessarily transfer. A short visible response does not imply less
reasoning, tool IO or total execution time.

## 6. M2/M3: self-optimization control loop (future)

Use a separately authorized deterministic scheduler and finite state machine:
OBSERVED → PROPOSED → OWNER/ALLOWLIST ELIGIBLE → CANDIDATE → CPU QUALIFICATION
→ REJECTED/BLOCKED or GPU CANARY REVIEW → GPU CANARY → PROMOTION REVIEW →
VERSIONED RELEASE or ROLLBACK. Persist experiment IDs, configuration hashes,
evidence references and status transitions; make retries idempotent and bounded.
Store failure/rejected hypotheses as lessons to prevent recurrent experiments.
Stop experimentation when no useful improvement is found or quotas expire;
there is no incentive to generate more experiments than the evidence supports.

The proposal agent may draft a narrow patch only after the control plane grants
an allowed change; it cannot change the gate, its own permissions, the oracle,
the frozen fixtures, or promotion policy. Consider independent review, signed
runner attestations and reproducible qualification before enabling unattended
experiments. Automatic production promotion is explicitly out of scope.

The knowledge plane stores effect sizes, workloads, applicability limits,
negative results, regression evidence and withdrawal conditions. Optimize
for accepted work products per hour under mandatory safety/process constraints,
rather than rewarding token cuts independently of task success.
