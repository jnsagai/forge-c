# Omniverse self-management and repair

**30-day review for Astra · 29 October–28 November 2026 UTC**

Omniverse demonstrated automatic service recovery and parts of the repair workflow. The strongest live repair sequence in this period combined an operator-authored fix with independent factory verification, deployment, and an automatic TIM retry. The retained owner-lane records contain no local-model proposal that can be traced through both import and live deployment by proposal ID. At the cutoff, Qwen was working on a new TIM failure while production waited for independent proof.

The export covers **2026-10-29 15:53:34.633976 UTC inclusive through 2026-11-28 15:53:34.633976 UTC exclusive**, using the Omniverse clock. Start with the report, then use the small analysis tables to select the primary records Astra should load.

| Start here | Use |
| --- | --- |
| [summary.json](summary.json) | Cohort sizes, outcomes, and repair attribution |
| [daily.csv](daily.csv) | Queue, observer, maintenance, and intervention activity by UTC day |
| [tim-history.csv](tim-history.csv) | TIM module attempts with source revisions, inspection loops, threshold receipts, and CAPA links |
| [data/catalog.json](data/catalog.json) | Dataset origins, coverage, dropped or undated row counts, and content hashes |
| [Prior evidence](prior-evidence.md) | Earlier qualification, controlled repairs, and pipeline evidence already published in this repository |
| [analyze.py](analyze.py) | Offline integrity checks and reproduction of all three summary files |

## What the factory managed by itself

| Capability | Evidence | Assessment |
| --- | --- | --- |
| Recover a stopped service | On 4 November an enabled watchdog restarted the failed conductor during an intentionally induced drill. The recorded queue, mission history, and spend were identical and the repair used zero native model calls. The original run's post-processing error is retained beside the reconciliation. | Demonstrated for the conductor fault. |
| Schedule, observe, and preserve failures | The local queue contains 180 orders, 155 attempts, and 1,929 lifecycle events. There are 115 attempt records with a Fabro run ID. The observer recorded failure imports, CAPA transitions, and deterministic test results. | Demonstrated. These are overlapping event and state populations. |
| Recover a stalled order | Two automatic action records close stalled orders. The recovery planner has 56 plans in its snapshot, four marked executed, 44 validated, and eight rejected. | Demonstrated for recorded actions. A plan or a closed order establishes only that step. |
| Admit a new product run after a verified fix | The independent gates accepted the operator-authored CAPA-278 candidate. Omniverse deployed it and admitted TIM L52T as a successor to L52S. | Demonstrated for deployment and retry. L52T then failed SWE.1 and sealed a blocked package. |
| Author, qualify, and deploy a live repair without operator help | The defect ledger has two review-eligible results. Neither has a confirmed live deployment in the retained import ledger. The one imported candidate with a recorded commit names the CAPA-278 operator proposal. | Partial. The October controlled work and the live November pipeline are separate cohorts. |
| Learn from outcomes and prevent recurrence | The learning store contains 1,580 job experiences and final dispositions of 770 `NO_NEW_LESSON` and 810 `DEFERRED_BUDGET`. One lesson is validated and one is retracted. The lesson-usage table contains zero retained rows. | Capture and validation occurred. Reuse and improved outcomes caused by lessons remain unmeasured. |

Sources for the table include the [4 November watchdog reconciliation](../../v0.4/runs/M5-ACTUAL-RECOVERY-20261104/reconciled-result.json), [order lifecycle](data/afo_lifecycle_events.jsonl), [recovery plans](data/afo_recovery_plans.jsonl), [automatic actions](data/owner_auto_actions.jsonl), [deployer state](data/owner_deployer_state.jsonl), and [learning dispositions](data/learning_dispositions.jsonl).

## Repair history

**29–31 October.** Local Qwen produced a receipt-bound repair that passed an independent frozen reproducer for an earlier diagram-rendering failure. The full SWE.3 replay still had two unresolved findings. In a separate overnight campaign, two of three fresh candidates reached terminal functional evidence for the small CRC IDR slice. The owner stopped the third at the deadline during SWE.3. These records show scoped repair and delivery under controlled conditions. See the [receipt-bound repair](../../014-durable-local-autonomy/afo-receipted-rework-20261029/README.md) and [overnight Astra review](../../../docs/reports/ASTRA-OVERNIGHT-REVIEW-20261030-31.md).

**4–16 November.** The enabled watchdog recovered a failed conductor on 4 November. In live operation, the intervention log later records several separate obstacles to self-management. A guardian crash could take down the service that hosted maintenance. A stalled `WAITING_RECOVERY` order could appear busy and hold the shared GPU. Stale reproducer manifests and a retry-envelope refusal also required intervention. Operator changes added a stalled-order recovery timer, kept the maintainer runner aligned with the live revision, and enabled another bounded attempt after gate rejection. These are operator changes to the recovery mechanism. See the [intervention index](data/owner_interventions.jsonl), [service journal projection](data/service_journal.jsonl.gz), and [deployer events](data/owner_deployer_log.jsonl).

**17–27 November.** CAPA-265 produced a candidate that reached line-side eligibility after rejected evaluations. The owner importer recorded `GUARDED_TOO_LARGE`. CAPA-275 also reached line-side eligibility with candidate `f144604e` and decision `pd-3e90384b802b2a5003cd`. The report found no matching successful import or deployment. CAPA-273 attempts for L52H and L52I and the two CAPA-277 attempts for L52L ended without a submission. The CAPA-272 guardian-crash ledger retains two rejections and seven no-submission results. The standing maintainer change to Qwen 3.8 is recorded on 27 November. Model identity for older attempts needs the associated job or telemetry record. See [maintenance attempts](data/maintenance_attempts.jsonl), [line-side proposals](data/afo_maintainer_proposals.jsonl), and [deployer events](data/owner_deployer_log.jsonl).

**28 November, CAPA-278.** Three local maintenance attempts for L52S ended `NO_SUBMISSION`. The operator-authored proposal was imported as `5ee782fc`. Its owner-side deterministic decision `pd-c3f6ad51a393254593f8` passed all seven hard gates. The deployer recorded it live at 10:32:56 UTC. The observer moved CAPA-278 to `EFFECTIVENESS_OBSERVING` after the causal and prevention tests, then reopened it at 15:06 UTC after the next run failed. The broad recurring error code alone cannot establish that the same defect returned. See [owner decisions](data/owner_cre_promotion_decisions.jsonl), [CAPA transitions](data/owner_cre_capa_history.jsonl), and [the import and live records](data/owner_deployer_state.jsonl).

**28 November, CAPA-273.** After L52T failed, the dispatcher left the fleet idle because it selected an older CAPA that had exhausted its attempts. An operator change made it scan for eligible cases, give each newly sealed failed order its own bounded attempts, and preserve a single active maintenance window. The verified replay on a copy of the ledger offered L52T a second attempt on the same sealed evidence and selected CAPA-276 when both attempts were consumed. The independent observer was adjusted to replay the latest blocked order's exact failed revision. Subsequent maintenance cases also receive fuller inspection text in their bounded evidence packet. The standard service started CAPA-273 attempt three at 15:20 UTC with L52T pinned explicitly. The model service logged 21 successful Qwen 3.8 request outcomes for the qualification tenant during this window through the cutoff. The attempt remained open and the TIM package remained blocked. See [maintenance attempts](data/maintenance_attempts.jsonl), [GPU windows](data/model_windows.jsonl), [model outcomes](data/model_service_outcomes.jsonl.gz), and [the workspace package index](data/workspaces.jsonl).

## TIM L52T and the threshold

L52T launched at 10:40:20 UTC in owner-supervised development on clean revision `5ee782fcabbf614776f38740f2c1ea2e6c9768ea`. Its package was finalized `BLOCKED` at 14:44:29 UTC. The final SWE.1 route recorded three failed inspections, no earned extension, and `REWORK_BUDGET_EXHAUSTED`.

The terminal threshold receipt recorded **213 of 237 approved (89.87%)**, an enabled **90%** threshold, and **five holds**. It carried the status `WAITING_FOR_LOOP_LIMIT`, while the gate separately recorded the exhausted loop budget. The recorded percentage and holds are sufficient to explain why a partial pass could not release this package. The status discrepancy is useful for checking dashboard and gate behavior.

The last set inspection reported failures on `SWE1-02` and `SWE1-05` around `SWR-041` and the scope of a shared RAM budget. CAPA-273 links nine blocked TIM orders. Early linked orders include different findings. A localized test for L52T has to distinguish a bad statement of the budget from an incorrect inspection finding and establish the result on the failed revision and its candidate. The 18 retained TIM workspace records in the comparison have 16 terminal packages, all blocked. Some earlier runs have no comparable threshold receipt. Requirement and checklist counts must be compared against the particular baseline and scope.

Sources are the [TIM history](tim-history.csv), [gate log](data/gate_events.jsonl), [inspection cycles](data/inspection_cycles.jsonl), [threshold receipts](data/swe1_attempt_evidence.jsonl), and [CAPA links](data/owner_cre_capa_links.jsonl.gz).

## Where autonomy still breaks

**Submission is the largest observed loss in defect maintenance.** Of 14 defect attempts in the retained ledger, nine ended without submission, two reached review eligibility, one was rejected, one recorded a failed restore without an agent outcome, and one was active. An agent exit of zero, an HTTP 200, or a completed GPU window can occur without a proposal. Measure the funnel from dispatch to durable submit, independent acceptance, import, deployment, and verified product retry.

**Local acceptance and owner import need a measurable join.** The records support line-side eligibility in CAPA-265 and CAPA-275 and the independently gated owner import of the CAPA-278 operator proposal. Join by proposal ID and original candidate, then use the owner import record to map to the deployed revision. Treat missing evidence separately from a recorded refusal.

**Same error code is a weak recurrence signal.** CAPA-278 reopened after broad rework exhaustion, while L52T routed to CAPA-273 and retained a more specific set-level finding. Classifying this as the same verified root cause would overcount recurrence and could route the wrong repair. Join findings to the exact work order, baseline, checklist, and tested revision.

**Model availability and product availability have different denominators.** The model-window registry has 1,489 dry-runs and 31 records in execution mode. Three of those execution records ended `RESTORE_FAILED`. The window state and product gate both need to settle before claiming recovery. The factory shares GPU capacity, so a healthy maintenance session can coexist with a held product line.

## Offline analysis notes

- From this directory, run `python3 analyze.py --check` to verify the catalog's hashes and row counts and reproduce the three summary outputs in memory. JSONL is one record per line. Larger tables are gzip-compressed.
- Use `afo_work_orders.order_id` to join queue-owned attempts, lifecycle events, plans, and jobs. Join `request_id` to `work_order` in workspace records. Join corresponding CRE work orders through `owner_cre_capa_links` and use independent decision IDs and the import revision map for deployment.
- Read `time_basis` before ordering records. Linked creation times are bounds from a related record. `undated_snapshot` timestamps are placement markers for retained rows without a native clock. Mutable database rows describe the captured state. Individual databases were read transactionally. The whole host stayed online during capture.
- Cohorts overlap. There are 260 retained workspace records, including work outside the later durable queue. Of the 199 terminal workspace packages, 192 are blocked and seven are ready for offline review. The 180 queue rows include withdrawn, superseded, or blocked work. Neither denominator measures driver yield or ASPICE capability.
- The structured line event stream starts on 31 October, the durable queue on 4 November, the owner deployer log on 7 November, and the explicit intervention log on 12 November. The latter ends on 17 November with 30 entries. Operator actions after that date require the deployer, qualification, proposal, or other receipts. The public October evidence index supplies additional coverage. Missing rows, sparse records, and artifacts from differently scoped trials limit any claims about total downtime or human intervention rates.
- The export keeps the operational fields, public model names, reason codes, and joinable identifiers and hashes. Source text, archived product inputs, raw prompts and responses, hidden reasoning, authentication and network details, and unrestricted service logs remain on the host. The published hashes support content binding where the protected original is available.
