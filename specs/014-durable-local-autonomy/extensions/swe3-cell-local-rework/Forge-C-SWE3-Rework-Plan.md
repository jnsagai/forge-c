# Forge-C | Cell-local SWE.3 rework with deterministic repair first

**Revision 2 · Implementation brief for Codex on Omniverse2 · 22 December 2026**

## Start here

Use `Forge-C-SWE3-Codex-Prompt.md` included in the kit. Implement **Stages 0, 1 and 2** as isolated, CPU-only changes under existing governance. Start with cell ownership, then attempt deterministic repair before Author generation. Keep Stages 3–5 as subsequent experiments. Preserve live orders, services, model assignments and sealed work. Do not deploy or launch inference during this task.

From the extracted kit run `python3 -B -m unittest discover -v` and `python3 -B demo_stage2.py`. See `README.md` for the normalized input contract, example and limits.

**Objective.** Reduce elapsed time from a single assigned finding to durable verified closure. Use recurring causes to prevent future defects and use shared dependencies to reduce repeated inspection. A local pass, a smaller queue or a faster terminal hold earns no closure credit.

**Boundary.** The [ASTRA transport commit](https://github.com/jnsagai/forge-c/commit/380c7ed928730ed2387e66e3613b3021c816819c) carries a patch from native `b2cbae4` to `d5805fd`. The reported runtime is `source-03ccd9675e815af4`. Identify the actual installed revision and current work order through existing read-only records. Compare it with the package. Do not apply the transported patch blindly. If exact native source is unavailable, complete independent offline work and label native results unavailable. Use existing repository instructions, review, change control and qualification. Do not assume the draft [PR #59](https://github.com/jnsagai/forge-c/pull/59) is deployed.

## 0. Measure and inventory on CPU

1. Locate a private immutable copy of the archived order `WO-F014-SWE3-TIMM-20261211-31`. Resolve its terminal `offline_review.json`, the catalog under its frozen baseline, rework ledger, independent inspection, task visits and available timing records. Verify provenance with the native readers using an isolated copy. Keep individual findings, quotations, source and traces local. Do not read from a mutable current workspace as a substitute for the frozen inputs.
2. Run the supplied profiler as described below. Reconcile **612 open findings and 611 hold IDs**, including any holds without a finding row. Count unique obligations separately from review IDs. Confirm the trial lineage. Only attempt 2 committed two item closures. Attempts 3–5 share the same accepted parent and target, with different trial hashes.
3. Build two read-only views. The first uses group, check, classification and work product to locate repeated symptoms. Refine them using the exact failure mechanism, affected field, authority and permitted repair. The second uses actual operation and unit membership, read/write dependencies, requirements, set membership, interfaces, callbacks, shared resources and evidence consumers. Do not infer independence from different operation names.
4. For each assigned finding, keep the original start time through all retries. Join task request, cache outcome, queue wait, Author edit and checkoff, deterministic checks, independent inspection, citation recovery, comparison and ledger publication. Record input/output tokens, unique visit IDs, wall time and reason for each cache miss. Derive time on the critical path from timestamps. Do not add overlapping spans or attribute a whole shared call to every finding. Mark unavailable timing as unknown.
5. Produce a private table with counts, mandatory count, affected units, repeat attempts, observed elapsed time, suspected cause, confidence and counterexamples. Where timing exists, prioritize avoidable elapsed time within the existing mandatory ordering. Keep ambiguous and rare high-consequence issues visible. Run twice on identical evidence and compare deterministic results.

**Deliverable.** Return the five most expensive verified causes if supported. Otherwise return descriptive groups with cause or timing marked unknown. The earlier cluster counts were examples. The summary alone cannot reveal the backlog distribution.

### Run the optional profiler

The kit contains a Python 3.9+ standard-library tool and tests. From a private scratch directory containing the extracted kit, set `REPO` to the verified Forge-C checkout. Use a fresh private destination. If the documentation commit is absent, use the identical pinned [summary](https://github.com/jnsagai/forge-c/blob/380c7ed928730ed2387e66e3613b3021c816819c/docs/reports/evidence/swe3-rework-20261222/evidence-summary.json) from the review package. Verify the digest before running the tests.

```bash
set -eu
umask 077
review=380c7ed928730ed2387e66e3613b3021c816819c
summary=docs/reports/evidence/swe3-rework-20261222/evidence-summary.json
digest=8d64f04411c72e822b9da727da9ece94134f31e82b002e6f52b3ffc00c0bd044
git -C "$REPO" show "$review:$summary" > evidence-summary.json
python3 -B swe3_rework_profile.py --summary evidence-summary.json --summary-sha256 "$digest"
python3 -B test_profile_offline.py -v
```

Set `HANDOFF` to the exact archived file and `CATALOG` to the matching frozen `workproducts/SWE.3/operation_interfaces.json`. Both variables name files. Use the same shell and a new output path.

```bash
python3 -B swe3_rework_profile.py --summary evidence-summary.json --summary-sha256 "$digest" \
  --handoff "$HANDOFF" --catalog "$CATALOG" > private-r31-inventory.json
```

With only the summary, the tool intentionally returns `NO_HANDOFF_ROWS`. With a matching handoff alone it counts the inventory but cannot map individual items to units. A mismatched digest, schema or count requires investigation. Do not edit the evidence to fit the tool. A catalog-bound group is a discovery aid. Native verification, approval and causal diagnosis remain separate.

## 1. Protect acceptance before optimizing reuse

Create two independent regression cases against the exact runtime. Use existing CAPAs where cause and scope match. Record new corrective actions only for confirmed distinct defects.

| Risk | Required behavior and test |
|---|---|
| A different obligation occupies the same open criterion | Close two assigned items while changing an existing technical defect to a safety defect on another target under the same ID. Require detection and independent resolution. Check unchanged wording, harmless paraphrases, severity escalation and split children. Retain the old obligation until a verified disposition exists. |
| Incomplete proof replay | Verify that set and whole-design verdicts are bound to their actual evidence packets. Test a valid receipt for a different packet, a missing receipt and a changed dependency. Check commitment, terminal handoff and successor import. Demonstrate equivalent native verification if already present. |

Keep check IDs for scoring. Track continuity using target, affected field, classification, source anchor, obligation and action. Never use free-text similarity alone. Apply checks consistently to individual and combined decisions. Keep existing stop rules and cumulative retry budgets. Require an independent review of the affected change and frozen CRE comparisons before using new reuse logic.

## 2. Resolve findings in their owning cell, with deterministic repair first

**Operating rule.** As soon as a finding has an owner and complete evidence, resolve it there before the cell releases its result. Every eligible individual repair starts with the CPU registry. No local finding waits for the end of the run or a minimum cluster size. Only a documented cross-domain dependency that requires general review belongs in final rework. The final independent review still evaluates the complete frozen baseline.

### 2A. Establish ownership before repair

Map a cell to the existing native work order, engineering stage and smallest owning scope with its own inputs and checkpoints. Bind each finding occurrence to the responsible producer. The detecting Inspector retains its independent role. An item, an operation and a cell may have different boundaries. Build the map from native allocation and evidence, never from a driver name or a screen label.

A finding is self-contained when its allowed edits and all affected checks can be resolved by that owner with complete, current evidence. Reading a frozen upstream reference is allowed. Changing the upstream contract or requiring a verdict from another domain changes the scope. Compute the transitive set of affected consumers before planning and again after the actual delta. Reclassify on every revision. Never infer scope from a criterion ID alone.

| Situation | Required action |
|---|---|
| Local mechanical defect | Try the qualified CPU rule immediately. Use the existing independent cell inspection on the resulting candidate. |
| Local semantic issue, including a split | Keep the case with its owner. Use constrained Author work and independent reinspection. The absence of a deterministic fix changes the method, never the owner. |
| Multiple cells share evidence but no general review is required | Coordinate at the nearest common unit or stage. Retain the issue with its producer, verify affected peers and finish before releasing the dependent scope. |
| Cross-domain obligation requiring general review | Record both or all domains, exact dependency and reason, source and candidate identities, outstanding evidence, accountable owner, acceptance condition and acknowledgement from the integration reviewer. Keep it open and visible. |
| Missing inputs, unresolved ownership, insufficient proof, exhausted retries or operator stop | Preserve the hold in the owning scope. Use native recovery. Keep independent work running where permitted. Never use final rework as overflow. |
| A local defect first appears in final review | Route it back to the owner for a new isolated revision. Invalidate affected consumers and reverify before final disposition. Preserve all earlier receipts. |

**Cell exit.** Reconcile each original, newly discovered and reopened obligation by stable occurrence identity. Require zero unresolved local findings and zero unacknowledged transfers. A local proposal is provisional until independently verified under the cell's normal controls. If the incumbent has no local acceptance contract, retain provisional status and surface the missing contract for qualification. Do not fabricate closure. A recorded integration transfer remains open and counts toward all applicable phase holds. Only native disposition can release work. Never publish an incomplete result as accepted or rewrite first-pass history.

In `swe3_phase.py`, locate the actual unit and review checkpoints for specifications, views and other cells. Insert local correction after the independent finding and before completion. If a checkpoint is already sealed, use supported same-order revision and recovery. No in-place mutation. Keep the existing scheduler. Show open local obligations, confirmed local closures, held local cases, transferred cross-domain obligations and returns to owner separately on the floor.

### 2B. Registry and execution contract

One versioned registry serves every driver. Keep it within the existing knowledge and release mechanism. The kit supplies `repair_registry.json`, `cell_scope.py`, `deterministic_repair.py` and a synthetic demo. All example rules are offline-only. No example grants production authority.

Each native rule binds an ID and revision, exact failure mechanism, work-product and field selectors, allowed actions, positive prerequisites, exclusions, protected fields, operator implementation digest, validators, negative cases, applicable CAPA, CRE and review references, approval scope, rollback and effectiveness counters. Keep changes under existing control. Resolve symbols, variants and source authorities through the sealed driver catalog. New drivers require matching evidence, never a new switch statement. Unknown formats follow the existing scoped path.

| Initial candidate | Evidence needed | Permitted correction |
|---|---|---|
| Duplicated oracle word | IQ-11, presentation-only, exact assigned span, one repetition, unambiguous wording | Delete that one duplicate within the oracle |
| Stale locator | IQ-12, verified unique operation, variant, path, source bytes and locator | Replace only the named reference inside the authority field |
| Wrong full-file digest | IQ-12, explicit file scope, verified original bytes and exactly one affected token | Recompute that reference only. Preserve excerpt hashes and original evidence |

1. Validate order, active request, authority, parent, obligation, current scoped dependencies, stop state and cumulative budget. Pin the registry and implementation to the admitted runtime. Driver-specific facts are data. The registry cannot supply executable code.
2. Run the same preflight before generative planning or editing in ordinary repair, an authorized retry, a batch component or its fallback. Inspect the native equivalents of `plan_repair`, `repair_one`, `prepare_component` and `verify_component`. Adapt proven helpers instead of adding duplicate algorithms. A valid unique qualified match gets the first attempt.
3. Build the exact change in an isolated copy. Apply a compare-before-write check. Reject any unintended change, new dependency, invalid candidate, stale source, repeated failed patch or no-op. Verify the effect twice against the same parent and confirm a corrected input produces no second edit. Recompute the actual dependency map before review.
4. Bind the proposal to the precise rule, operator, registry, order, owner, parent, request, attempt, evidence, before/after hashes and validation results. Retain the native checklist, required Author confirmation, tool reruns and checkoff. An eligible deterministic proposal requires zero generative planning or editing calls. Account separately for mandatory confirmation and Inspector calls. Never impersonate either role.
5. On a clean miss use an applicable reviewed pattern, then a constrained field repair, scoped semantic work or engineering review as appropriate. For a conflict, ambiguous authority, invalid proof or protected delta, keep a local hold. Do not let a model bypass it. A rejected patch consumes the normal budget. Preserve useful parts as evidence and prohibit repeating the identical rejected delta on that parent.
6. Qwen independently reinspects the changed obligation and affected consumers. Keep qualifying unchanged verdicts only where inputs, dependencies, role, model, criteria and controls match. Complete the cell reconciliation and recompute phase acceptance. The final review and any successor import must verify set and whole-design evidence as well.

### 2C. Optimize the remaining time per finding


Start with `USPEC-HAL-01-07014/IQ-05` as a known successful control and `USPEC-HAL-01-09007/IQ-05` as the repeated failure. The first also closed IQ-11. The second produced an IQ-12 finding, then two whole-design findings, then SQ-05 across different trials. Test these separately. Both IQ-05 cases exercise the semantic fallback unless a proven rule covers an exact subproblem. Use verified eligible examples for measuring CPU repair coverage.

| Sequence | Implementation point | Retain |
|---|---|---|
| Scope | `swe3_rework.py` | Give Ornith the exact requested field, relevant source and neighbor constraints. For a split preserve stable IDs, allocation, authority and an independently verifiable outcome for every child. A rejected candidate supplies evidence only. Rebase any useful portion on the accepted parent. |
| Preflight | Existing deterministic validators and `swe3_review.py` | Check scope, links, IDs, quoted source and protected artifacts. Run affected item checks. Determine whether 09008 was new or pre-existing from the catalogs. |
| Earlier rejection | `inspect_specification_set` and existing early-rejection path | When inputs are final, try set review including SQ-05 before expensive methods and unit calls. Compare request identities and verdicts with original ordering. Keep SQ-09 bound to configuration. Never use a partial review to approve. Run the original path if the early result is inconclusive. |
| Reuse | `swe3_tasks.py`, `inspect_unit_controls`, `inspect_unit_methods` | Trace the three most expensive missed receipts. Separate criteria only when dependencies differ. Qualify new evidence contracts with fresh independent verdicts. Reuse an existing verdict only when source, scoped inputs, policies, criteria, model, role and dependencies match. A new baseline always needs its own acceptance decision. |
| Commit | `swe3_disposition.py` and the existing ledger | Qwen judges independently. Re-evaluate the combined candidate with complete evidence, including cross-unit effects, mandatory holds and prior approvals. Persist one verified decision. Reproduce it from the frozen package. |

For a citation-only failure, use existing targeted citation recovery. For a legitimate new defect, keep the rejected delta and exact failure evidence. For an unrelated suspected parent defect, use the native independent parent-confirmation path. Never silently discard a hold. If there is no verified progress, preserve the native stop outcome and route through normal same-order recovery where eligible.

## 3. Learn by cause, inspect by dependency

Expand the Stage 2 registry using one verified cause from the real inventory. Select three to five diverse examples if available, plus at least one similar-looking counterexample. Reserve additional cases for independent testing. Keep every repair individual during this pilot.

- **Deterministic candidate.** A verified unique locator or mechanically derivable metadata may support a bounded transformation. Run it on CPU. Keep required Author confirmation, deterministic evidence and independent Inspector review. Refuse ambiguous authorities.
- **Semantic candidate.** Use constrained Author output for atomicity, wording or oracle defects. Keep the specific evidence and negative cases with the rule. A common IQ code alone never authorizes a correction.
- **Exception.** Leave shared-state, safety-sensitive, unclear and conflicting cases on their ordinary qualified path. Review any exception before expanding the rule.

Clustering is advisory and runs alongside cell work. Never hold a ready local correction while collecting a cluster. Once qualified, apply a rule to compatible items across units while preserving separate work records. Example with four hypothetical targets sharing a cause: A and B have disjoint edits in unit U1, C belongs to U2 and D shares a callback with A. Review A and B as a possible pair. Review C separately. Isolate D and revalidate the interaction with A. Recheck dependencies after every committed parent change.

## 4. Consolidate only compatible inspections

Use the existing `swe3_batch_rework.py` orchestration where available. Pilot pairs within a single owning cell only after the single-finding experiment. A common unit alone is insufficient. Require a common immutable parent, a single unit, distinct operations, disjoint edits and no unresolved dependency conflicts. Observe the existing eligibility, primary-target, retry and maximum-size rules. Never wait for a second item when that would delay a ready individual repair.

Keep one independent local verdict per target. Perform shared method, unit, set and whole checks once per qualifying combined candidate. Commit only when every included target closes with verified progress, no unaccounted defect substitutions, no lost approvals and all required evidence. If composition fails, preserve the parent, charge the attempt, retain provisional work and follow the existing bounded fallback. Do not reset counters or automatically approve surviving components. Test interruption after component save, freeze, proof publication and ledger publication.

## 5. Prevent recurrence earlier in the next run

Feed verified cell-level recurrence patterns into the existing authoring and inspection steps. Cell-local resolution is already required in Stage 2. Prepare draft improvements in isolated workspaces, tied to the exact inspected revision. Invalidate stale proposals. Keep independent gate ownership. Through the existing improvement process, publish only reviewed rules with applicability, exclusions, source evidence, counterexamples, version and rollback. Monitor subsequent recurrence per eligible opportunity on at least one other driver before generalizing.

Map monitoring to native timing and ledgers, analysis to the read-only views, planning to the existing improvement proposals, execution to the existing dispatcher and knowledge to qualified lessons and CRE cases. Avoid a second scheduler, database, promotion policy or acceptance gate.

## Qualification and rollback

| Comparison | Decision |
|---|---|
| A/A, frozen inputs on CPU | Require reproducible inventories, decisions and accounting. Identify unexpected receipt changes. CPU replay cannot establish fresh inference speed. |
| Cell-local routing | Hold unresolved local cases, verify late returns to the producer and invalidate stale dependencies. Require zero leaked local findings. Keep transferred integration issues visible and preserve their holds. |
| A versus B, single target | First isolate cell-local routing, then add deterministic dispatch. Compare identical eligible cases against incumbent generation. Measure earlier rejection, scoped reuse and targeted retry separately. Use the same parent, policies, models, budget, load and cache conditions. Alternate arm order. |
| B versus C, compatible pairs | Compare the optimized individual path with pairs on identical target inventories. Include rejected, interrupted, fallback and incomplete attempts. Measure the effect on each target as well as total throughput. |
| Prevention | Compare first-pass defect rates per eligible item across unseen inputs and a second driver. Watch for displaced findings and regressions. |

**Report by cell and rule revision.** Record evaluated findings, unique eligible matches, proposed patches, independently confirmed repairs, fallback and hold reasons, recurrence, rejected edits, model calls avoided versus matched controls, CPU time and elapsed time. Separate local closures from final acceptance. Track local defects discovered late, local issues incorrectly sent to final rework, returned cases, cross-domain cases and unacknowledged transfers. Never report a speedup from counts alone.

**Suggested engineering target.** Aim for at least 30% lower median assignment-to-verified-closure time on matched individual cases, with equal or higher closure rate by the same deadline. Report time to first actionable rejection, failed time, unresolved ages, cost per committed closure, throughput, approval preservation and final disposition. Show raw times and counts for small samples. Require complete inspection coverage, detection of seeded defects and no unauthorized acceptance. The target is a proposal, not a new native gate.

Use matched model experiments only under existing resource and admission controls. Keep the candidate opt-in. Honor the existing production Inspector latency guard. If quality or latency regresses, stop candidate admission for future orders, retain receipts and restore the prior qualified configuration through native change control. Never patch a running order. Review each change independently and keep deployments separate from offline evidence.

### Evidence references

- [Review scope and production snapshot](https://github.com/jnsagai/forge-c/blob/380c7ed928730ed2387e66e3613b3021c816819c/docs/reports/ASTRA-SWE3-REWORK-20261222.md)
- [Native patch, including selection, comparison, proof and recovery](https://github.com/jnsagai/forge-c/blob/380c7ed928730ed2387e66e3613b3021c816819c/docs/reports/evidence/swe3-rework-20261222/native-candidate.patch)
- [Scoped reuse requirements](https://github.com/jnsagai/forge-c/blob/380c7ed928730ed2387e66e3613b3021c816819c/specs/025-vendor-code-recovery/checklists/SWE.3-units.yaml#L43-L48)
- [Reference handoff structure](https://github.com/jnsagai/forge-c/blob/380c7ed928730ed2387e66e3613b3021c816819c/factory/python/forge_factory/lrtx/swe3_disposition.py#L452-L499)
- [Same-order recovery and prevention](https://github.com/jnsagai/forge-c/pull/61)
