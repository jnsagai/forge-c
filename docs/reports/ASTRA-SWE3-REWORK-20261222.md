# SWE.3 rework throughput and resilience — independent ASTRA review brief

- **Prepared** 22 December 2026
- **Scope** Forge-C native SWE.3 factory workflow, with TIM as the observed workload
- **Status** Qualified and deployed to the r32 successor. Production effectiveness remains under observation.
- **Review requested** Assess the problem diagnosis, the implemented proposal, the evidence supporting admission, and the remaining risks before wider adoption.

## 1. Executive summary

Forge-C is a software engineering factory that reverse-engineers vendor driver code, normative hardware documentation and accepted SWE.1/SWE.2 artifacts into detailed design and unit specifications. During SWE.3, the Author (Ornith) corrects findings and the independent Inspector (Qwen) evaluates the resulting artifacts against the configured engineering and safety criteria.

TIM repeatedly reached a formal SWE.3 quality score of 286/329 (86.9%) and then spent substantial time on localized rework. Each correction required a complete integrated comparison, including the affected unit, sets, methods and whole-design criteria. Local correction success therefore frequently failed to translate into a committed improvement. In r31, only one of five correction attempts was accepted. The last three attempts independently rejected the trial baseline after introducing different findings or losing previous approvals. The accepted baseline remained intact, and the run concluded `BLOCKED/HOLD` at 03:49:59 UTC.

The implemented proposal batches two to four eligible mandatory item findings from different operations in the same software unit. Each repair must pass its own checklist, scoped deterministic verification and independent operation-item inspection. A single integrated assessment then adjudicates the approved components together. Three supporting corrections strengthen the treatment of incomplete operation descriptions, duplicated corrective actions and newly exposed defects on demonstrably unchanged parent evidence.

The final composed runtime passed 324/324 registered prevention cases and all five CRE qualification gates. All five independent admission roles approved it, and native admission launched r32 at 06:24 UTC with the batch marker enabled and r31 as its predecessor. The deterministic two-component fixture demonstrated two accepted closures with one integrated review instead of two. No production throughput increase or final SWE.3 acceptance has yet been established.

## 2. Observed problem

### 2.1 Native status and quality accounting

| Measure | r31 terminal |
| --- | ---: |
| Formal SWE.3 score | 286/329 (86.9%) |
| Grouped independent checks approved at initial review | 667/729 |
| Initial open finding inventory | 614 |
| Accepted terminal open finding inventory | 612 |
| Mandatory holds in sealed terminal inventory | 611 |
| Rework attempts | 5 |
| Accepted attempts | 1 |
| Committed item finding closures | 2 |
| Terminal | `BLOCKED/HOLD` |
| Stop reason | `NO_VERIFIED_PROGRESS` |

The formal score, the count of grouped checks, and the total finding inventory have different scopes. An item closure does not necessarily advance the formal score, because an aggregate criterion may remain open. At the configured 90% threshold, 297 of 329 formal checks would be required, leaving an arithmetic gap of 11. The ordinary disposition also evaluates its mandatory holds and evidence conditions.

### 2.2 Evidence from r31

| Attempt | Target | Locally closed in trial | Introduced findings or lost approvals at integrated comparison | Committed? |
| --- | --- | ---: | --- | --- |
| 1 | `USPEC-HAL-01-07014/IQ-05` | 2 | `S3-DD-05`, `S3-RV-01` | No |
| 2 | Same | 2 | None | Yes |
| 3 | `USPEC-HAL-01-09007/IQ-05` | 1 | `USPEC-HAL-01-09008/IQ-12` | No |
| 4 | Same | 1 | Whole `S3-WH-01`, `S3-WH-02` | No |
| 5 | Same | 1 | Set `SQ-05` | No |

The accepted second attempt closed `IQ-05` and `IQ-11` on the same item. Its native comparison had zero introduced findings and zero lost approvals. Attempts 3–5 each addressed their target inside the trial, but the integrated comparison rejected the resulting baseline. The three consecutive unproductive comparisons triggered the existing stop rule.

The first rejected integrated review exposed two distinct process problems upon examination. The `S3-RV-01` finding repeated an existing open item finding with the same target, classification and corrective action. The `S3-DD-05` finding referred to an unchanged specification and associated callback evidence. Earlier review changes also exposed placeholder-only behavioral descriptions in four delivered operation contracts. The evidence supports a combination of repeated expensive integrated work, review duplication, incomplete contract content and inconsistent discovery of previously existing defects. The findings arising during attempts 3–5 may contain genuine technical defects and remain subject to normal independent judgment.

### 2.3 Time and throughput evidence

A historical r30 sample recorded the following completed model requests during one localized rework. The whole-design inspection was still running when the sample was taken.

| Request group | Completed visits | Request wall time (s) | Tokens |
| --- | ---: | ---: | ---: |
| Author | 2 | 144.9 | 30,042 |
| Item | 4 | 333.2 | 83,560 |
| Method | 2 | 311.8 | 170,180 |
| Unit, including citation recovery | 6 | 953.5 | 528,331 |
| Set | 2 | 158.0 | 70,950 |
| Whole | In flight | Unmeasured | Unmeasured |

Method, unit and set requests alone consumed 1,423.3 seconds (23.7 minutes). The first independently committed r30 correction required approximately 2,973 seconds overall. The r31 integrated rework attempts each occupied roughly 45–55 minutes. These observations establish a material cost for repeated integrated review and a poor conversion of trial fixes into accepted progress. They do not isolate model service time from all queue and orchestration costs.

## 3. Proposal and implemented design

### 3.1 Bounded batches

The batch path applies to full native staged SWE.3 work orders with `batch_rework_version=1`. It starts at the native mandatory item priority, when no failed rework target is already being retried and no joined-view scope is active. Selection requires at least two eligible mandatory item findings. A batch has at most four targets, from distinct operations in a single software unit. Each target must be an eligible specification amendment or split. Code, operation contracts, architecture, design views and unrelated existing specifications are protected in the batch.

| Step | Responsibility | Required evidence |
| --- | --- | --- |
| 1. Select | Native rework orchestrator | Sealed selection, active accepted parent and target inventory |
| 2. Plan and edit each component | Author | Scoped correction checklist, source evidence, amended artifacts and explicit checkoff |
| 3. Verify component | Deterministic factory validators | Valid construction, compilation and applicable artifact checks, catalog and protected-scope comparison |
| 4. Independently inspect component | Inspector | Complete applicable item verdicts for the affected operation, target closed and no new finding |
| 5. Combine | Native rework orchestrator | Exact binding to the common frozen parent, verified disjoint deltas and at least two approved components including the primary |
| 6. Verify combined baseline | Deterministic factory validators | Reconstructed work products, coherent traceability, protected-scope and immutable baseline proof |
| 7. Perform integrated review | Inspector | Existing unit, methods, sets and whole criteria, complete affected evidence |
| 8. Commit or reject | Native disposition and ledger | All included targets closed, verified progress, zero introduced findings and zero lost approvals |

Each locally approved component is provisional until the integrated native comparison commits it. Rejected secondary components may remain outside the combined baseline. If the primary fails, fewer than two components qualify, or the applicable proof cannot be established, the ordinary single-finding path remains available through the existing fallback. A rejected integrated trial records an unproductive comparison, and the ordinary retry and stop rules continue to govern the next attempt. The implementation uses bounded serial preparation of components, so it does not depend on concurrent model calls or additional GPUs.

### 3.2 Supporting corrective actions

| CAPA | Problem and correction | Quality boundary |
| --- | --- | --- |
| LCAPA-545 | Repeated integrated inspection for independent item repairs. Add bounded disjoint-operation batch composition and proof. | Every included component receives independent local review. Final integrated comparison remains authoritative. |
| LCAPA-546 | Previously accepted operation contracts contained explicit placeholder-only concurrency or effects descriptions. Detect those values, recover the correctly bound retained contract, and request a correction scoped to the invalid fields. | All valid retained receipt variants take precedence over recovery. Changed content requires source-backed description and normal independent inspection. |
| LCAPA-547 | Integrated findings can duplicate an existing item action exactly. Detect the same target, classification, action and original-action citation, and request independent reassessment of the duplicate. | The original finding stays open until properly corrected and accepted. |
| LCAPA-548 | An integrated reviewer can expose a genuine defect on unchanged evidence during unrelated rework. Extend the existing latent-parent confirmation mechanism to eligible `S3-DD-05` boundary findings, using exact source, artifact and related-operation bindings. | Independent confirmation against the original parent is required. Mandatory candidate holds remain in force, and changed evidence is judged afresh. |

All four corrections use the existing rework, quality, CAPA, CRE and admission mechanisms. The CLI enables batching for qualified full staged work orders. Pilot orders and the explicit `--no-swe3-batch-rework` option use ordinary rework. Historical sealed orders retain their original semantics. The delivered vendor code, normative source bindings, acceptance criteria and production model assignments are unchanged.

### 3.3 Expected efficiency

If `b` disjoint local corrections jointly pass, one integrated review replaces `b` integrated reviews. For `b = 2, 3, 4`, the integrated review count reduction is 50.0%, 66.7% and 75.0% respectively. Authoring, deterministic validation, local inspection, combined proof verification and fallback still incur costs.

A projection from a historical r29 inventory of 525 item findings across 313 item scopes and 159 operations estimated a theoretical lower bound of 166 integration cycles with cap four, compared with 525 individual cycles (68.4% fewer). For a unit with `n` findings, maximum per-operation finding count `m` and cap `b`, the per-unit lower bound is `max(m, ceil(n/b))`. That projection assumes every eligible correction is compatible and ultimately accepted. It excludes other rework types, failures and newly introduced findings. It is an upper-bound opportunity estimate for integration count, separate from a production throughput forecast.

## 4. Qualification and deployment evidence

| Evidence | Result | Interpretation |
| --- | --- | --- |
| Focused suite on the exact final composite | 94 passed | Source-level focused regression checks |
| Native CRE prevention | 324/324 symptom absent | Frozen prevention cases passed, including the older RPR-332 |
| CRE hard gates | 5/5 PASS | Protected files, policy integrity, independent review, contrast, prevention |
| Controlled two-component RPR-545 fixture | 2 closures in both arms, integration reviews 2 to 1 | Deterministic orchestration evidence with controlled model responses |
| Actual r30 frozen single-component replay | 228 IQ rows across 19 specifications, original 176-file snapshots verified, zero model calls | Evidence receipt reuse on a genuine historical correction |
| Historical r31 sealed handoff replay on candidate | Identical handoff, zero model calls | Compatibility with historical accepted baseline and terminal evidence |
| Runtime source audit | 338 immutable members, 13 changed paths, zero module-specific specialization detected | Exact deployed revision binding, subject to independent review of generic applicability |
| Native successor admission | Five roles unanimously APPROVE | Bounded successor launch authorized by existing gate |

The earlier composite `611cbc68f51a99ba4c73677fac30258330dc9a5a` failed one of 324 prevention cases. RPR-332 exposed the possibility of description recovery taking precedence over a valid retained receipt variant. The final candidate queues missed variants, checks all legitimate approved receipts, and only then performs existing identifier or targeted description recovery. The original RPR-332 passed on the final composite. The native design checker also retained five pre-existing failures related to missing archival material in the trimmed lane checkout. Those checks cannot be counted as passing, and the limitations are unchanged from the baseline.

The lane decision was `ELIGIBLE_FOR_OFFLINE_REVIEW` and did not itself allow deployment. The independent runtime reviews and native admission were performed separately. The four CAPAs are in `EFFECTIVENESS_OBSERVING` with the exact composite revision and prevention evidence recorded.

| Identity | Value |
| --- | --- |
| Native baseline Git revision | `b2cbae452e948087a79a17ab79ac3296cc11b4f5` |
| Native candidate Git revision | `d5805fdaa73934b90f008d5a24abfa5622aabfb7` |
| Deployed immutable runtime | `source-03ccd9675e815af4` |
| Overlay SHA-256 | `03ccd9675e815af4a68aff61b1d554a2ed592c41b63f71bfd29b5fcc398e87a7` |
| CRE decision | `lpd-f6443ead20399a031953` |
| Archived CRE decision SHA-256 | `678aec6c6bcf047f0aba4a75c01e221e40553c564f135b8b00150de2ee310965` |
| 324-case manifest SHA-256 | `cbc234ec19a7b3a4f248c6de369fdcb5b6cbdc63e30c485cb68076a449b38aa2` |
| Native role request SHA-256 | `38aeaa5c4e9a55f692e54b4c2c8f780dfd43532176733654a539bb481307e3b6` |
| r31 accepted baseline SHA-256 | `307aa6a3d4c79436e60a4dd053b9ecad44fc27e1fabb6b89a00b8724554acea0` |
| r32 work order | `WO-F014-SWE3-TIMM-20261211-32` |
| r32 Fabro run | `01MAE6R0YN24HZFCBR4382CKQG` |

## 5. Current production status

At 06:31:49 UTC on 22 December 2026, the native database recorded r32 `running`. Its sealed order binds r31 as predecessor, covers all 228 operations and carries `batch_rework_version=1`.

| Native floor indicator | Latest recorded snapshot |
| --- | ---: |
| Decomposition | 20/20 |
| Detailed design | 224/228 |
| Specifications authored and reviewed | 1,904 |
| Specifications approved | 1,601 |
| Specification findings | 519 |
| Static design | 13/22 judged, 13 approved |
| Dynamic design | 30/37 judged, 30 approved |
| Successor import receipts | 21 |
| Persisted model-task visit files at capture | 0 |

These are intermediate restoration and construction counters. They establish that r32 is reusing prior work and has not yet reached final independent review. An in-flight model request may precede its persisted visit record. The current formal score is pending recomputation. In particular, stricter contract content checks are now encountered for the previously incomplete descriptions, so the successor may require scoped additional authoring before completion. No batch has yet demonstrated a committed live speed gain at this snapshot.

## 6. Independent verification and measurement requested

ASTRA should evaluate the following questions using the exact candidate patch, the qualification summaries and, when available, the underlying native artifacts. A finding should identify the relevant source path or evidence binding, severity, failure scenario, proposed correction and targeted verification. Distinguish demonstrated behavior from an inference.

| Review question | Required verification or challenge |
| --- | --- |
| Is the diagnosis supported? | Check whether repeated integrated inspection is the dominant measured rework cost. Separate valid new defects, duplicate findings, pre-existing defects and inconsistent model judgment. Challenge any claim that a faster batch alone resolves every r31 stop cause. |
| Are component selection and scope sound? | Examine `select_targets`, `catalog_delta`, `protected_files` and `verify_component` in `swe3_batch_rework.py`. Try dependent operations, collisions, changed source, related interface changes, split children, missing rows and incompatible evidence. |
| Can provisional evidence accidentally be credited as acceptance? | Examine `outcome`, `proof_record`, `verify_comparison`, ledger commitment and successor import. Require included targets closed, zero lost approvals, zero new findings and proof tied to the exact integrated baseline. |
| Is receipt reuse still independent and complete? | Inspect author-context replay, local proposal receipt lookup, integrated unit receipt binding, missing or tampered proofs and source-quotation reconstruction in `swe3_tasks.py`, `swe3_review.py` and `swe3_latent_findings.py`. |
| Do fallback and recovery remain durable? | Exercise primary rejection, insufficient local approvals, a rejected combined comparison, crash at each archive or publication boundary, repeated retries and successor restoration. Check that the run can make verified progress without discarding accepted work. |
| Are new content and duplicate checks over-broad? | Test legitimate explicit absent behaviors, later valid retained variants, similar-but-distinct findings, changed boundary evidence and true new defects. Review the RPR-332 precedence regression and the exact safeguards in the final candidate. |
| Is the solution generic? | Inspect source and fixtures for module-specific assumptions. Rehearse on an independent driver with different operations, unit structure and allocation patterns. |
| Does it improve production throughput without reducing quality? | Run matched individual and batch arms from the same immutable parent, models, criteria and source. Compare accepted findings per hour, token cost per accepted closure, p50/p95 repair cycle duration, integrated reviews per accepted closure, rejection and fallback rates, introduced findings, approval preservation and final disposition. Count failed and incomplete attempts in the denominator. |

The recommended production evidence is a matched comparison with at least two genuinely accepted multi-component batches, equivalent individual repairs on the same frozen inputs, and explicit accounting of all failures. Confirm that earlier verified approvals remain valid and mandatory findings remain visible. Establish whether the observed benefit persists on another module before making a general throughput claim. The actual live r32 outcome and the matched comparison remain open evidence items.

## 7. Review package and requested output

The associated files accompany this report in a dedicated documentation commit. The native patch is the complete code delta between the two native runtime revisions identified above. The documentation commit is based on the repository's `origin/main` snapshot and serves as the transport for this review package. Apply or compare the patch against the specified native baseline for exact source analysis.

- [Native candidate patch](evidence/swe3-rework-20261222/native-candidate.patch) - complete 13-path Git diff, SHA-256 `84ecec159ceba807a0bca04f1b3db056045e90cdd05f8d712a5fed10cb705a8c`.
- [Evidence summary](evidence/swe3-rework-20261222/evidence-summary.json) - a bounded projection from native state, regression records, admission receipts and live floor counters, SHA-256 `8d64f04411c72e822b9da727da9ece94134f31e82b002e6f52b3ffc00c0bd044`.
- [Independent source review binding](evidence/swe3-rework-20261222/source-review-binding.md) - reviewed revision and SHA-256 of all 13 changed files, SHA-256 `aaea8a5a5aa1d77f8a6d6dce983a20bcda88afd09c4ec98ddfcaec824090caff`.

The summary records immutable identities and counts rather than exporting proprietary vendor deliverables, model exchanges or all underlying native logs. The 94-test count and historical timing sample are engineer-reported measurements. The 324-case gate, actual terminal comparisons, source revision, role approvals and r32 snapshot were checked against persisted native records. The supplied package supports independent source and evidence-consistency review. Reproducing the entire native qualification requires the corresponding frozen lane manifest, individual reproducer inputs, original baseline and execution environment.

Requested ASTRA output is a concise independent report with a disposition (`ACCEPT`, `REVISE` or `DECLINE`), severity-ranked findings, evidence-backed reasoning, recommended corrections if any, and a prioritized experimental plan. Assess the proposal against Forge-C's existing quality-first, module-agnostic and independently verified acceptance policy. Any remaining material finding should be resolved through the established CAPA/CRE process before broader promotion.
