# Goldfish review resolution proposals

Status: resolved

The five-stage official EGM review used ten fresh-context reviewers. The immutable [review target](design-as-reviewed.md) has SHA-256 `f141be3462467374ee967487fff14ba147f56283d45355e53071b0584d6e566b`. The [consolidated review](consolidated_review_report.md) carries the 62 source finding IDs, their severity, and links to the original reports. The owner replied `auto accept` on 2026-12-17. The fourteen proposed edits were applied in one documentation batch. One Nit was declined as documented below. The r1 snapshot stays immutable. Revised design verification and the owner baseline decision follow separately.

## MAPEK-B01 · Blocker · PROPOSE FIX

**Where:** Admission and shared resource authority, arbitration, M1-A, M1-C and mixed HET prerequisites.

**Proposed design text:** Run initial native CPU trials on an authorized physically separate CPU host. A shared-host trial requires proof that the existing supervisor capacity authority fences all participating launch paths across private roots. The launcher holds the same scoped guard from admission until the last trial child exits and publication ends. It binds the private store, ownership epoch, service or process group and process start identity. Guard or telemetry loss fences launches and publication immediately. The launcher cancels and reaps only the verified trial-owned group under a measured hard deadline. It confirms quiescence before releasing capacity. The private VerificationJobs store never points at a live store. A directory lock coordinates only invocations using the same lock inode. The existing preflight worker takes that lock once. Gate both same-host mixed qualification and any trial lacking an authorized separate CPU venue as `BLOCKED`.

**Evidence:** The consolidated finding traces multiple independent reviewers to the store-local scan and scoped locks. The CPU lab, preflight wrapper and GPU line have distinct launch paths.

## MAPEK-B02 · Blocker · PROPOSE FIX

**Where:** Qualification provenance, M1-B, M1-C and MAPEK-R3.

**Proposed design text:** Select exactly one generic SWE.3 Author draft instruction change in `swe3_design.py` for EXP-001. Commit it to a private isolated candidate tree after approval. The trusted qualifier compares the candidate against the baseline, verifies the single permitted delta, seals the source tree and deterministic export, and verifies the exact exported instruction and skill bytes in the launched role and request construction. The CRE revision, pinned tool and endpoint identity, launched work order, and resulting native request receipt must refer to those same bytes. Capture hashes in qualification evidence and retain private prompt material within the authorized evidence root. Refuse mismatched or unrelated trees, exports, or prompt substitutions. Fixture-only wording experiments may produce diagnostic evidence under their own stated scope.

**Evidence:** The draft currently permits a fixture overlay for a comparison whose native CRE evidence is Git-backed. Reviewers found no check joining these objects to the actual request.

## MAPEK-B03 · Blocker · PROPOSE FIX

**Where:** Work order and exit conditions, native artifact boundary and planned paths.

**Proposed design text:** Route paired product cases through the existing native `lrtx.swe3_order.launch` entry. It uses `prepare` and `workorder.launch_run` with a distinct order identity, private state and Fabro identity, verified accepted SWE.2 and bound SWE.1, and a private local profile with different authorized Author and Inspector model identities. Product-claim orders execute through handoff and require `swe3_disposition.verified_handoff` and `accepted_handoff`; failed cases preserve canonical native outcomes and any gap package. A trusted isolated adapter collects existing receipts and attempt costs without creating a scheduler or acceptance path. Keep seeded Feature 014 qualification intake and deterministic `tools/cre_qualification_batch.py` in their current roles. Until a private launch, CPU role placement and scoped cancellation are proven, a full product trial is blocked.

**Evidence:** The reviewers identified seeded protocol scope and missing native product dispatch. The existing launch and receipt functions establish the proposed reuse path.

## MAPEK-B04 · Blocker · PROPOSE FIX

**Where:** Owner decisions, qualification provenance, M1-A and M1-B.

**Proposed design text:** The existing Continuous Improvement Agent remains the source of the proposal. Supervisor and maintainer dispositions approve the existing proposal digest for isolated evaluation. The existing owner-authorized operational path separately binds the exact trial scope through the trusted native launcher. Its protected authorization joins proposal, both reviewer receipts, candidate and baseline, both input manifests, private endpoints, fixture and oracle digests, work-order identities, resource and stop budgets, and validity window. Revalidate each before enrollment, dispatch and evidence publication. Refuse absent, expired, changed or cross-trial authority. Record an explicit implementation dependency where the current native authorization cannot bind one of these fields. Reuse its policy and current authority for that scoped amendment.

**Evidence:** The stored `Store.disposition` approval type refers to generic isolated evaluation. Reviewers found no exact CPU trial authorization binding.

## MAPEK-B05 · Blocker · PROPOSE FIX

**Where:** Corrective evidence, arbitration, MAPEK-R3 and M2–M4.

**Proposed design text:** Keep offline qualification for proactive opportunities available without a CAPA. Use the existing corrective successor path only for actual defects and linked CAPAs. At the existing admission fence authenticate the protected role receipt producers and recheck current candidate, policy, authority, CAPA state and CRE decisions. A reopened issue, recurrence, superseding activation or restart with stale evidence cancels the affected eligibility and records its retraction. Require fresh exact-candidate evidence and existing owner authority for any later activation. The repository wrapper `scripts/swe3_admission_with_role_reviews.py` is the identified corrected-successor caller. Proactive GPU admission remains blocked until its existing authority, protected receipt ingress and freshness behavior are proven. Deployment of the wrapper requires separate operational evidence.

**Evidence:** The reviewers found custody, role identity and stale evidence gaps. The repository inspection identified the wrapper outside the earlier Stage 7 directory scope.

## MAPEK-M01 · Major · PROPOSE FIX

**Where:** User journeys, native artifact boundary and A/B/C.

**Proposed design text:** The PR #60 evidence attaches to progress and preserves the Inspector payload and acceptance checks. Both A and B keep incumbent preflight configuration constant. B adds only the optional lane, so it tests evidence correctness, latency and resource interference. No closure benefit is established by an evidence attachment. State the expected causal change in measured product work before claiming productivity. A scoped reuse of exact native render evidence may be reviewed as a separate candidate with pinned source and tool versions and independent confirmation. Keep B disabled after slower or inconclusive results. C requires a qualified B and its own resource approval.

**Evidence:** Offline HET-R0 showed sealed evidence equivalence. Reviewers identified no native consumer work removed by PR #60.

## MAPEK-M02 · Major · PROPOSE FIX

**Where:** Admission, rollback and HET implementation.

**Proposed design text:** The native graph allows the evidence directory variable only within the approved isolated launch. Use the existing worker lock and one acquisition per invocation. Rollback closes new intake, disables the copied lane policy, stops and reaps the isolated worker, and detaches the inspection evidence directory from that isolated workflow. Retain immutable reports. Verify that even the latest still-valid report stops appearing in inspection metadata, and test the hard child deadline with a blocked check.

**Evidence:** The preflight flag governs the writer while the inspection attachment has a separate environment input. The reviewed native graph currently uses an explicit environment allowlist.

## MAPEK-M03 · Major · PROPOSE FIX

**Where:** Goals, oracle custody, experiment design and M1-C.

**Proposed design text:** Pre-register matched positive cases, seeded defects and holdout, selectors, repeats, cache conditions, acceptable uncertainty and stopping limits. Use unique, independently verified accepted positive product handoffs as the throughput denominator. Record all terminal states, stops, retry time and tokens, rework and queue wait separately by role. Measure false decision rates against the protected oracle. Track pilot and product outcomes independently. Zero confirmed accepted products or missing required telemetry makes the relevant performance conclusion inconclusive. Keep the existing quality-first native comparison and CRE criteria authoritative. Report an offline quality gain independently when the paired performance result is flat, worse or inconclusive.

**Evidence:** Reviewers identified ambiguous denominators and missing attempted-work attribution. Observations from R24 include zero completed handoffs in the baseline interval.

## MAPEK-M04 · Major · PROPOSE FIX

**Where:** Overview, paired experiment and M1-A.

**Proposed design text:** Before native EXP-001, attest actual CPU execution for both pinned role models, their quantization and model blobs, templates, effective context and request settings. Record the approved fixture sizes and prove each fits both profiles without truncation. Existing Qwen CPU evidence covers an 8,192-token laboratory profile and is separate from the observed 262,144-token Ornith GPU setting. Declare CPU-scope-only results where settings differ. Block native EXP-001 until both authorized CPU roles can complete representative cases under the approved scope.

**Evidence:** The review distinguished actual CPU Qwen lab evidence from complete dual-role placement. Production-equivalent context remains unproven.

## MAPEK-M05 · Major · PROPOSE FIX

**Where:** Arbitration, state and retention.

**Proposed design text:** Enforce pre-registered cumulative limits for scan, validation, retries, elapsed time and retained bytes per immutable cohort. Persist attempt counts and deadlines under existing job or worker ownership across restart. A version conflict or unrelated stage change does not renew the cohort budget. Keep sealed partial attempts and causes within the trial's private retention budget. When the input or limits change under approved authority, start a separately recorded cohort. Apply the hard deadline to subprocesses and scope or resource failures before further work.

**Evidence:** Existing per-cycle bounds do not establish an overall budget for repeat contention, version conflicts or restart.

## MAPEK-M06 · Major · PROPOSE FIX

**Where:** Controller diagram, owner decisions and MAPEK-R5.

**Proposed design text:** Trace the existing Continuous Improvement Agent from each monitoring report to a proposal with evidence and supervisor and maintainer dispositions. Show the separate exact-trial authorization, isolated result and offline CRE eligibility. After offline eligibility, draw the existing exact-candidate five-role review, distinct owner authorization for an isolated GPU canary, independent canary results and any separately authorized deployment. Only existing lesson validation can promote evidence into shared engineering knowledge. Keep diagrams and corresponding sequence descriptions aligned.

**Evidence:** The diagram and narrative currently combine or omit decision points that have different owners and consequences.

## MAPEK-M07 · Major · PROPOSE FIX

**Where:** Detailed Implementation Plan and planned file table.

**Proposed design text:** Split the file table by SDD-1, M1-A, M1-B, M1-C and separately approved HET integration. Declare Create or Modify for each implementation path and mark native references Reuse. Keep the existing verifier and deterministic batch command reusable without a new dispatch path. Specify the new trusted adapter path, any exact native allowlist amendment, and the isolated single-instruction candidate in their own increments. Provide command, input, identity, success receipt, refusal evidence and stop or rollback assertions per increment. Exercise `python3 tests/spec/validate_design.py`, the affected native unit and integration suites, and scoped HET replay in both disabled and enabled modes. Test changed candidate bytes, scope, owners, caps, endpoint identity, handoff seal, timeout and process isolation before any real trial. The approved SDD revision freezes precise implementation changes and test inputs.

**Evidence:** The reviewers found unresolved write scope, a conditional verifier edit and unclear contract checks.

## MAPEK-M08 · Major · PROPOSE FIX

**Where:** Status, Overview and Alternatives.

**Proposed design text:** EXP-001 qualifies a concise Author instruction using paired isolated CPU product cases. HET-R0 and EXP-HET-001A/B/C qualify optional deterministic evidence and later mixed-workload behavior. They have separate claims and authorization. The current reviewed revision was approved to enter review. Baseline approval follows resolution and bounded targeted Goldfish verification. PR #60 is a draft code review, and GPU experiments, canary and rollout each require their recorded scope and approval.

**Evidence:** Independent readers conflated the experiment names and interpreted drafting approvals as wider decisions.

## MAPEK-N01 · Nit · DECLINE

**Where:** Native artifact boundary.

A per-checkpoint index would add index mutation and retention checks. The current design accepts order-bound sealed evidence with bounded cycles. Consider independent evidence for such an index through the Continuous Improvement Agent if measured publication delay becomes material.

## MAPEK-N02 · Nit · PROPOSE FIX

**Where:** Interfaces, The Problem, Corrective evidence and Alternatives.

**Proposed design text:** Define Autonomous Factory Operations (AFO), corrective and preventive action (CAPA), directed acyclic graph (DAG), and quality of service (QoS) at first use. Say “native TIM SWE.3 run R24, observed December 16 UTC,” and label elapsed task times separately from model decoding metrics. Explain the link between a local CAPA and CRE occurrence. Move exact platform, method and lock detail to the implementation table and link deterministic evidence from the rejected alternatives.

**Evidence:** Independent readers cited ambiguous terms, sample scope and unsupported reading of the comparable deterministic result.

## Resolution outcome

The owner accepted all fourteen proposed fixes. Counts are fourteen accepted, zero contested, zero escalated, one declined and zero owner decisions outstanding for this resolution batch. The design review and implementation approval remain distinct. The next revision is frozen and assessed independently in the targeted follow-up.
