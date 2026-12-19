# Native SWE.3 paired experimental accounting and runner

This implementation increment refines the approved C02, C04 and C05 contracts in [contracts.md](contracts.md) and HM-T06/HM-T07 in [tasks.md](tasks.md). It uses the frozen [experiment manifest and protected request identity](native-request-provenance.md). The existing Line controller, native product queue, supervisor, maintainer, CIA and CRE remain the only execution and promotion authorities. EXP-001 is a private CPU experiment. GPU production receives no scheduling, model, configuration or acceptance change.

## Detailed Implementation Plan

### C2a — Bounded original arm evidence

Add `afo/native_experiment_accounting.py` as a read-only projector. Entry `project_arm(root, manifest_ref, work_order, timing_ref)` loads the canonical manifest with the existing B1 checker and resolves exactly one preallocated arm. Validate the original registered spec, Line campaign and control with the existing bound order, signed policy and source functions. Refuse an ordinary, private intake-only, substituted or unregistered product. Current authority is checked before qualification publication; an expired, revoked or incomplete arm may retain observations classified as unqualified or inconclusive. The projector creates no job, authority, reconciliation, model call or release.

Use `queue.order_id_for("line-local", work_order)`, the original attempts, the signed arm's mission and all corresponding registered product jobs. Read the queue, mission executions, original job records, execution records, request ledger, request metadata/refusals and original native terminal/QUIESCENCE evidence in one `ReadSnapshot` transaction. Query by exact original order, job and mission, verify the existing record hashes and canonical typed identities, require no duplicate or foreign request IDs, and reconcile original job/attempt/nonce/lease/operations/source references. Reuse `Executions.observed_terminal` on that read-only snapshot. An unknown, possibly live or ambiguous job remains inconclusive, and never becomes evidence of zero cost. Each accepted full product requires a confirmed original native run, terminal success and released inference ownership under the existing native proof and queue closure.

Add a bounded enumeration entry in `native_experiment_visit.py` for one existing job evidence directory, using the existing descriptor flock and exact immutable reads. Validate every discovered registration/index/cursor relation and original sender/receiver pin with the existing `join`; protect request identity against interrupted slot/index writes. Do not repair or allocate during observation. Mark a pending marker, missing index, conflicting scope or missing pin as incomplete or invalid as applicable. Read at most 200,000 directory entries and 256 MiB aggregate ledger evidence within the existing maximum observation duration; a bound breach yields an explicit incomplete observation, never a partial eligible projection. Scope these limits to qualification evidence reading, without altering the native execution budgets. Locate original task notes by bounded enumeration of the prepared order's task directories, and compare task key, visit ordinal, request ID, role, model, packet hash and typed refusal information. Pre-registration refusals are read from the existing append-only execution evidence event kind, and must have no corresponding provider-send record. Retain all original request/receipt hashes and count each logical durable request once. No contents of raw model messages or nonce are copied to the report.

For each registered visit join the request ID to the native ledger and its original request metadata. Verify exact job, mission, role/model identity and measured context body SHA-256. The raw application-body digest and sanitized measurement digest are deliberately separate. Verify the signed arm source/tree/export, current-at-use skill and model weight pins and original native process/run receipt through the existing B2 record and actual evidence. A sent request requires both original pins and the existing measured provider binding; a missing peer on a sent request is invalid. A reservation without a send, a typed pre-send refusal, an interruption, a retry, an unknown effect and a completed send are distinct evidence states. For a terminal request without observed usage keep reported tokens unknown and retain the original charged upper bound. Never infer usage from a context estimate or a response length. A request proved never sent has zero provider tokens but keeps its attempt/refusal and elapsed contribution. If the terminal quiescence, request note or send accounting is absent or contradictory, keep the corresponding observation incomplete.

Observe a native handoff from the existing per-order `swe3_disposition.verified_handoff` using the exact arm checkout. A positive or holdout case is eligible only with the verified full non-pilot `REVIEW_CANDIDATE`, allowed existing pass disposition, actual SWE.4 handoff, complete scope, no mandatory holds and the existing independent terminal and package verdict. Bind all relevant receipt digests and quality counts. Do not count progress status, an API success or a bare archive as acceptance. The independent preregistered case oracle is a bounded canonical record, exact fields schema=`forge-c/native-experiment-oracle/1`, case_id, repeat, kind, input_receipt, swe1_source_sha256, expected_outcome, checks. Positive and holdout expect `ACCEPTED_FULL_HANDOFF` and independently selected applicable checks. A seeded negative expects `DETECTED_SEEDED_DEFECT`; each check identifies immutable authoritative source evidence and the existing independent native check/finding identity, with the expected defect observation or independently verified correction history. A blocked or repaired negative outcome receives oracle credit only on this actual evidence, never merely by stopping. Do not seed or alter accepted vendor input, requirements, architecture or inspection criteria in place. Select an independently accepted private case containing the preregistered targeted defect evidence; if no such case exists, report that prerequisite and keep the experiment incomplete. The holdout oracle remains outside the author/inspector prompt and only the independent observer reads it.

The arm evidence schema is `forge-c/native-experiment-arm-evidence/1`. Its exact immutable projection includes manifest/case/repeat/arm/order/source/policy identities, job and terminal evidence digests, handoff and oracle digest/observed status, a digest of sorted canonical per-request projections, measured role counts/tokens and unknown/charged counts, observed elapsed seconds and timing evidence, and outcome `ELIGIBLE|INCOMPLETE|INVALID` with typed reasons. The request projection contains request ID, job/attempt, note outcome, role/model/packet, original pair digests when available, admission measurement digest, provider effect state, actual reported input/output/cache tokens and original reserved/charged tokens. Retain per-request projections outside the work-order workspace under the existing private qualification evidence directory. Publish deterministic content-addressed arm evidence only when original input identities are rechecked under the existing authority. A partial arm report may be retained with its typed incomplete status.

For timing, reuse actual native start/terminal receipts and the runner's trusted original clock observations around the existing Line controller submission and final independent verification. Record the manifest/arm/order, boot ID, UTC and monotonic clock readings and observation interval in an immutable start and terminal receipt. Preserve original start after restart; a changed boot or missing start/end prevents a measured speed claim. Include queue/admission, retry, refusal and incomplete work time in the arm duration. The existing `runmetrics` stage window can provide supplemental diagnostics only after binding the canonical native run and log. It must not substitute a time-window token estimate for the exact joined request ledger. No extrapolation across missing intervals.

### C2b — Existing Comparison and CRE binding

Build a paired cohort only from the exact declared cases and repetitions. Require all baseline and candidate arm evidence in canonical immutable form, distinct declared orders, exact common accepted inputs, policy, role and treatment checks, matching oracle, original accounting and verified closure. Any invalid or incomplete arm, uncertain provider usage, unverified negative seed, changed authority or missing mandatory measurement blocks an eligible comparison. Report the observed counts and reason without manufacturing an eligible record.

Use the existing `improvement_comparison.Comparison` contract with `matched-live-runs`. The two actual full positive order IDs identify the cohort anchors; the baseline/candidate evidence digests bind the complete ordered lists of real arm evidence and all case pairs, and paired_items equals the exact number of declared pairs. If more than one positive pair is declared, use the first in canonical manifest order and retain all actual order IDs in the cohort evidence. Bind experiment digest to the actual manifest, paired_inputs to its exact digest, acceptance_policy to its signed pin and candidate_runtime to the independently verified existing candidate runtime manifest. Missing runtime manifest evidence prevents the existing comparison publication.

Use existing quality measures for independently expected case outcomes, accepted full handoffs, mandatory holds and independent check results. Require zero mandatory holds and no quality regression before crediting speed. Compute actual Author tokens and total model tokens separately, both role output counts, refusals, retries and unknowns. Sum all eligible attempted arm time and tokens across cases, including negatives and refused attempts with known outcomes. Divide by the actual accepted full handoff count for each cohort; no positive denominator means inconclusive. Use the signed minimum relative Author token and wall-time reductions as exact absolute positive minimums for the existing measures. Report both thresholds independently, any speed regression and the existing `Comparison.outcome()`; claim a speed improvement only when quality is preserved and the signed speed criteria are demonstrated. Use the existing CRE promotion record and `self_optimize.verify_native_comparison_binding` to match checked full Git revisions, tree, exact cohort evidence, existing promotion-policy identity and comparison. A CPU experiment result is qualification evidence only. GPU canary, rollout and merge retain separate authorization.

### C2c — Private paired runner and real EXP-001

Add an operator entry `tools/swe3_native_experiment.py` that uses this projector and the existing Line controller. It performs one authorized arm at a time in the same private CPU stack with distinct registered work orders and fresh serving lifetime as already implemented by the existing stop/start/claim. Validate the signed selected arm, isolated root, private runtime and exact current AFO and Line policy/control, approved campaign, source pair and original operations intent before calling the existing `line_conductor` in ACT mode for that one committed campaign only. Its existing placement, outbox, claim, mission ledger, Supervisor and Maintainer govern admission, restart and cancellation. The tool records the original start observation once and polls/reopens original state after a lost response. It refuses to dispatch a second arm until existing terminal and provider quiescence evidence closes the first, and does not issue a fresh order or reset budget to conceal an incomplete result. A policy or grant change fences future sends; existing owner stop and recovery paths remain in control. No alternate queue, repair loop or scheduler is introduced.

Reuse `tools/swe3_cpu_qualification.prepare_order` for the six or more preallocated case/arm work orders, frozen original accepted input, exact baseline and one generic wording-only candidate. Use the verified private CPU runtime, pinned Ornith Author and Qwen Inspector, same profile and role skills, independent role-trial permissions, same native acceptance criteria and matched predeclared conditions. The real CIA proposal and original independent Supervisor/Maintainer AGREE records are a prerequisite to constructing the manifest. Do not synthesize their approval. The existing owner signing CLI must sign each finite control, manifest, Line and role grant with the owner's authorized private key; the implementation agent may prepare unsigned records but must never represent them as authorized. Obtain actual model placement and allocation evidence under scoped CPU resource limits. A missing seed/holdout oracle, real CIA agreement, grant, provider placement, canonical native closure or protected comparison is an explicit reported prerequisite, not a passing EXP-001.

### Verification

C2a deterministic tests should exercise a successful full positive row, an independently verified seeded negative row, holdout oracle custody, duplicate or wrong request/job/role/manifest, missing or corrupt original pins/notes, reserved-but-never-sent refusal, unknown usage, stopped/retried/ambiguous native execution, incomplete timing and missing handoff. Prove the existing store stays read-only and no provider effect occurs from projection. Run the existing native execution, visit/provenance, accounting, disposition and static/SDD-1 regressions in the isolated Omniverse2 checkout. C2b fixture tests must cover all expected case pairs, aggregate including incomplete/refused attempts, no accepted denominator, quality regression despite speed gain, threshold boundaries and existing exact CRE comparison binding. C2c requires actual pinned runtime and model-bearing signed controlled native runs. Reproducible canonical native start/terminal and handoff evidence, matched reports and review records are required for an EXP-001 result. Do not infer completion from synthetic or transport-only fixtures.


## C2a.1 — Read-only protected visit inventory (implementation-ready slice)

The initial Stage 9 readiness review of `602eb0e5` returned HOLD for C2a–C2c because historical authority cannot be obtained through the active-only B1/B2 helpers, the descriptor lock must not be reentered, output and oracle schemas and comparison measure fields need freezing, and the runner must preserve one existing ACT owner and singleton campaign. This slice resolves only the descriptor inventory seam. The broader projector, comparison, and runner remain held until their exact contracts and historical evidence sources are defined and independently cleared. No new runtime or authorization mechanism is introduced.

Modify only `factory/python/forge_factory/afo/native_request_provenance.py`, `factory/python/forge_factory/afo/native_experiment_visit.py` and `factory/python/tests/test_native_experiment_visit.py` for this slice. Extend the existing provenance `_directory(root, *, try_only=False)` context manager so the default exclusive flock is unchanged. For `try_only=True`, acquire the same directory descriptor with `LOCK_SH | LOCK_NB`; a lock conflict raises `Refused("NATIVE_REQUEST_OBSERVATION_BUSY")` immediately. Existing no-follow, verified owner-only directory opening and recheck are unchanged. No lock file or writable operation is added.

Add `native_experiment_visit.observe(root: Path, *, max_entries: int = 200000, timeout_s: float = 120) -> dict`. Refuse invalid exact integer entry budget (1..200000) or finite numerical duration (0 < seconds <=120, excluding bool) with `NATIVE_EXPERIMENT_VISIT_INVALID`. The absolute root name must be the product job grammar `afo-product-[a-f0-9]{24}` and its parent the 64-hex manifest digest followed by `-evidence` beneath `state/afo/qualification-manifests`; nonempty registered scopes use the existing `_root_matches`. Use `time.monotonic()` and the nonblocking read lock. Enumerate at most max_entries physical entries with `os.scandir`, checking the deadline at each item, each record and before return. Bound failure raises `NATIVE_EXPERIMENT_VISIT_OBSERVATION_BOUND`. An interrupted pending marker or temporary leaf named with the existing `.visit-cursor-` or `.publish-` prefixes raises `NATIVE_EXPERIMENT_VISIT_INCOMPLETE` without recovery. Unknown, orphan or conflicting names/typed relations raise `NATIVE_EXPERIMENT_VISIT_CONFLICT`; preserve the existing typed custody/parse refusals. An empty inventory is only an observation and never proof of a job or zero cost.

Parse cursor and visit filenames using the exact existing 64-lowercase-hex task grammar, decimal ordinal 1..2147483647 without leading zeros. Read each with existing `_cursor` (initialize=False) and `_slot`, never call register/recover or public join. For each task, require exactly 1..cursor.last_visit, no missing/extra visit, identical `_static_scope` values between its visits, exact immutable `_index_for(slot)` against `_checked_index`, unique request ID across tasks. A legitimate zero cursor has zero visits. Verify each existing original sender/gateway pin using `_pin`, read its exact existing receipt with `provenance._read_leaf`, verify SHA-256, canonical receipt scope and observer with `_receipt`. If both are absent for an observer, that observer digest remains null. If only one of pin/receipt exists, raise INCOMPLETE (no recreation). If both observers are present, use the existing `provenance._join_locked` directly under the same retained directory descriptor to verify exact body equality, never reacquire. Build the expected filename set from every cursor, slot, request index, and present paired pin/receipt; require equality with the scanned names. A missing required cursor, earlier slot, or earlier index raises INCOMPLETE. The incumbent `_cursor` also validates the pinned latest slot and index, so a missing or changed latest slot/index is CONFLICT; preserve that exact writer-compatible classification without changing `_cursor`. Any unexpected name or other mismatch raises CONFLICT. Verify nonempty registered scopes use the specified root grammar and compare observed cursor/visit filenames against the scanned inventory. The inventory never repairs evidence. Verify original scope root, directory custody and time at return.

Return exactly `{"schema":"forge-c/native-experiment-visit-inventory/1","job_id":str,"manifest_sha256":hex,"cursors":[{"task_key":hex,"sha256":hex}],"visits":[{"scope": scope, "registration_sha256":hex,"index_sha256":hex,"sender_receipt_sha256":hex|null,"gateway_receipt_sha256":hex|null,"body_sha256":hex|null}]}`. The cursor list is sorted by task_key; visits sorted by (task_key, integer visit). Digests use existing canonical durable digest; the body digest is populated only when the original pair joins. A complete inventory with missing observer pairs is structural evidence only; subsequent ledger integration must establish which requests actually sent, before treating missing receipts as incomplete/invalid or proving zero provider usage. No output file, raw request, nonce, provider effect, completion or authority claim. All failure paths return existing fixed `Refused` code (no model data) and no partial result.

Add tests in the existing visit module using existing fixture constructors: a multi-task/two-role inventory with two author visits and independent inspector, joined, sender-only and no pins (check exact ordered fields, nulls and file hashes unchanged); zero cursor+empty observation; pending marker retained; missing earlier slot/index (INCOMPLETE), missing latest slot/index (CONFLICT), extra and corrupted slot/index/cursor; duplicated request ID and inter-visit scope mismatch; orphan pin/receipt and single missing component; invalid/modified pair; arbitrary unexpected file; entry and duration bounds, invalid parameters, foreign root, and independent descriptor writer lock busy then successful read (no nested flock). Existing writer/public join tests must pass unchanged. Execute remotely with private Python interpreter using `PYTHONPATH=factory/python python -B -m pytest -q factory/python/tests/test_native_experiment_visit.py factory/python/tests/test_afo_native_request_provenance.py` plus `python3 tests/spec/validate_design.py`. No provider call in this slice. Scope closure requires independent final source review and these exact tests.


The independent C2a.1 implementation-readiness Goldfish found that the existing cursor helper intentionally treats missing latest pinned records as a conflict. The above explicit refusal classification resolves the finding while keeping its existing writer semantics.

## C2a.2 — Original job request-accounting projection

This slice resolves the job-level original records and accounting truth table. It returns read-only observation, never qualification or an accepted handoff. Historical signed grant/CIA/source-tree revalidation, filesystem task-note inventory, original timing, oracle, and arm closure remain separately held. Files for this slice are `factory/python/forge_factory/afo/native_experiment_accounting.py` and `factory/python/tests/test_native_experiment_accounting.py`. No schema migration, model call, publication, admission or release is added.

Implement `observe_job_requests(reader: ReadSnapshot, root: Path, job_id: str) -> dict`. Require an open actual ReadSnapshot at the exact canonical private `root/state/supervisor/line-queue.sqlite3`, with remaining_rows <=200000, remaining_bytes <=256 MiB and timeout_s <=120; require regular non-symlink database owned by the operator inside the protected root (caller opens a maximum 200000-row, 256 MiB read transaction). Root is the canonical absolute owner-protected private root verified using existing `_Snapshot`. Use fixed parameterized SELECT statements. From `afo_product_jobs` read the exact job_id row and verify canonical strict JSON (per-row 4 MiB), job ID derived by `product_job._job_id(job["attempt_id"])`, profile=cpu, original grouped and experimental references, work_class=PRODUCT, truthy line-origin, clean revision, exact operations epoch, original private workspace and mode-0400 durable binding against job's nonce/mission/order/attempt/epoch. Existing `native_experiment_manifest.load` validates the original manifest referenced in the job; choose exactly one manifest case/arm whose `queue.order_id_for("line-local", arm.work_order)` equals job.order_id. Compare job revision, grouped-source ref, policy, profile, mission and exact role-trial map against arm/manifest. Read the bound grouped source via `manifest._source_record` and use its order_sha256, graph hash and work_order. Recheck original input custody. Verify queue order ID, request ID, tenant, policy, linked mission and attempt ID against their actual relational columns; verify attempt sequence and record identity/state fields using existing contracts, rather than requiring nonexistent record hash columns. Require canonical record for afo_mission_executions at identity=job_id, with kind PRODUCT and matching mission/identity columns; retain initial envelope separately from per-request charges (never sum the wrapper and individual request reservations twice). The outer projector later verifies all jobs/attempts, signed historical authority and independent source proof. Refuse missing original job/source/attempt/manifest as INCOMPLETE; inconsistent identities, malformed types, canonical content or record digests as INVALID.

Read canonical `afo_execution_liveness` record for job and require exact job, mission, nonce, execution ID derived from original identities and existing execution-lifecycle schema. Obtain existing `Executions(reader).observed_terminal(job_id)`; read canonical hash-checked QUIESCENCE row. Closure is `CLOSED` only if original observed native terminal exists, exactly one confirmed native run, liveness=QUIESCENT, resource_lease=RELEASED, quiescence row matches authoritative terminal proof and execution.quiescence_evidence_ref, no inference owner for job and no generation holder in its ledger. An otherwise coherent but still active, missing terminal or incomplete closure is `UNPROVEN`, which prevents any zero-cost inference by absence. Local no-native launch closure remains for the outer arm projector; no registered visits may claim a nonexistent native run. Use the C2a.1 `visit.observe` on the exact `native_experiment_adapter.evidence_directory(root, job)`, without recovery. If directory missing, report INCOMPLETE. For every visit scope require exact manifest SHA, case_id, arm, order/native order/order hash, attempt/job, original confirmed native run, source revision/tree/export, graph and role/model/weight/skill from manifest; compare original role pins using accepted role labels only. No raw messages or nonce leave the function.

Read entire request-ledger subset `SELECT request_id,mission_id,job_id,state,record FROM afo_request_ledger WHERE job_id=?` and all relevant execution evidence `SELECT kind,record,sha256 FROM afo_execution_evidence WHERE job_id=? AND (kind LIKE 'REQUEST_METADATA:%' OR kind LIKE 'REQUEST_REFUSAL:%' OR kind LIKE 'NATIVE_EXPERIMENT_PRE_REGISTRATION_REFUSAL:%')`. Parse strict bounded canonical JSON, verify exact relational IDs/state and digest of execution evidence and exact key kind (REQUEST_METADATA:id, REQUEST_REFUSAL:id:body-sha, pre-reg prefix:id). Match each ledger row and metadata/refusal to exactly one registered request; only pre-registration refusals may have no registration. An unmatched ledger or metadata/refusal, duplicate request evidence of a conflicting body/type, or an incompatible pre-reg refusal and ledger/pin is INVALID. A pre-reg record's exact fields must be those recorded by `native_experiment_adapter._record_pre_registration_refusal`, state REFUSED_BEFORE_REGISTRATION and provider_called=False, role/model matching manifest. If registration exists with a pre-reg refusal, require matching task hash, packet and role/model and both pins absent. All events are advisory until joined with terminal quiescence and the original ledger.

For each ledger row require accounting=settled-usage/1; state one of RESERVED/SENT/UNKNOWN/QUIESCENT; request id grammar; body_sha256 hex; exact nonnegative integers for input_tokens_reserved, output_cap, reserved_tokens=input+cap and charge; positive input and output cap; no sent_at for RESERVED, valid timezone-aware sent_at for SENT, optional valid timezone-aware sent_at for UNKNOWN/QUIESCENT; reported_tokens either null or exact nonnegative int equal to input_tokens+output_tokens (both strictly integers), cached_tokens null or exact nonnegative <=input (cache is a subset, never additive). With no reported usage, any supplied non-null component is INVALID and charge remains >=reserved. With known usage, charge >=reported and in QUIESCENT equals reported. Known usage before sent_at is INVALID. A ledger row without REQUEST_METADATA is incomplete even if closed/zero-known. Existing metadata records must include exact request ID, role/model, body digest, policy, output cap and measurement dict; match measurement.sha256 to sanitized body digest, positive input_tokens to ledger reservation, and measurement.provider_instance_sha256 to digest(ledger.provider_instance). The raw paired body SHA and sanitized measurement SHA are separate values and are never compared as equal. REQUEST_REFUSAL has upstream_called=False, exact body/measurement/model/role/policy/cap and typed code; it excludes a ledger row because it precedes reservation. A pre-reg refusal excludes metadata/refusal other than its own. For every sent_at, require both original observer pins and raw join; missing pair is INVALID.

Historical native serving identity can be checked without live helpers: read job.native_fabro_instance_ref with `native_experiment_runtime._record` and `_instance_record` from exact root/run/fabro-instances/<sha>.json mode 0400. For every ledger or measured refusal provider digest, read exact root/run/provider-instances/<sha>.json (mode 0400, canonical; ledger instance must equal it), use `provider_process.validate` (structural, no live PID operation), and validate CPU root/profile/manifest runtime and original Fabro boot/network namespace against the provider init boot and outer holder namespace. Recompute the original Fabro observation subject exactly as FabroClient constructor using SHA-256 of `json.dumps({"url":instance.base_url,"netns":instance.network_namespace,"boot":instance.boot_id},sort_keys=True).encode()`, then `digest({"fabro_instance":fabro_ref.sha256,"serving_instance":provider_sha,"observation_identity":subject})`. Require equality to the matching registered visit's original native_instance_sha256. Unmeasured registered refusals can use the one matching original provider identity from another observed request in the same job. If unavailable, record NATIVE_INSTANCE_UNPROVEN (never qualify from a current services.json or live API). Multiple provider lifetimes within the same job are INVALID for this experiment's fresh-lifetime policy. Do not retain raw provider body in the output.

Exact request state truth table: a closed registered or pre-reg request with no ledger, or closed QUIESCENT ledger with no sent_at, and no contradictory evidence has effect=NOT_SENT, provider input/output/reported tokens=0, cached_tokens=null. Preserve any original reservation and charge, and typed refusal evidence. If NOT_SENT is proved but no required ledger metadata exists, include MISSING_REQUEST_METADATA and keep accounting_complete=false. If closure unproven, absence of ledger/send is EFFECT_UNPROVEN and usage null. A valid row with sent_at and actual reported tokens has effect=SENT_MEASURED (keeps values even if closure unproven); a row with sent_at, no actual usage is SENT_UNKNOWN (all usage null, reserved/charged retained). A nonquiescent row or unknown effect/usage remains incomplete. A missing complete task note, historical grant/hand-off/oracle/timing proof is evaluated by the outer projector; this slice measures ledger completeness only. A refusal affects attempts regardless of effect. Code/refusal evidence included when present; no claim that an absence of refusal row is a successful task.

Return exactly schema=`forge-c/native-experiment-job-usage/1`, job_id, mission_id, order_id, attempt_id, manifest_sha256, case_id, arm, native_run_id (str or null), job_sha256, inventory_sha256, execution_sha256, terminal_sha256 (hex|null), quiescence_sha256 (hex|null), closure (CLOSED|UNPROVEN), accounting_complete (bool), requests (list sorted lexicographically by request_id). Each request object has request_id, role, model, task_key, packet_sha256, visit (positive int|null on pre-reg), registration_sha256, sender_receipt_sha256, gateway_receipt_sha256, raw_body_sha256, ledger_sha256, metadata_sha256, refusal_sha256, measurement_sha256, provider_instance_sha256 (all hash fields hex or null except task/packet), refusal_code (str|null), ledger_state (str|null), effect (NOT_SENT|EFFECT_UNPROVEN|SENT_MEASURED|SENT_UNKNOWN), input_tokens, output_tokens, cached_tokens, reported_tokens, reserved_tokens, charged_tokens (nonnegative int|null; no ledger means reservation and charge 0 only when CLOSED, otherwise null), and reasons (sorted unique enum list from NATIVE_INSTANCE_UNPROVEN, MISSING_REQUEST_METADATA, NATIVE_CLOSURE_UNPROVEN, PROVIDER_EFFECT_UNPROVEN, PROVIDER_USAGE_UNKNOWN, REQUEST_NOT_QUIESCENT). accounting_complete iff closure CLOSED and no row reasons and all effects NOT_SENT or SENT_MEASURED. It is ledger completeness only, not eligibility. Actual caught parsing/custody errors normalize to fixed `NATIVE_EXPERIMENT_ACCOUNTING_INVALID` without raw values; absent necessary original evidence to `NATIVE_EXPERIMENT_ACCOUNTING_INCOMPLETE`; preserve fixed observation busy/bound codes. No partial result on invalid data. DB and custody input rechecked before return; no launch/repair/owner actions.

Tests use existing fixture_document/write_manifest/private_dir, actual temporary Store/ReadSnapshot, bound grouped-source and real visit capture with both observers, actual original job/mission/attempt/execution evidence rows, no genuine signatures or provider calls for this deterministic slice. Exercise two roles, measured known cache subset, sent unknown charged upper bound, pre-reg no ledger, registered refusal no ledger, reserved but never sent released, active and stopped/ambiguous closure, changed/missing metadata and pair, unexpected ledger request, mismatched source/model/provider, corrupt canonical/digest/type, no native evidence, read-only snapshot and unchanged DB/files. Include actual historical instance sealed fixtures and distinct raw vs sanitized digests. Run `pytest -q factory/python/tests/test_native_experiment_accounting.py factory/python/tests/test_native_experiment_visit.py factory/python/tests/test_afo_native_request_provenance.py` using remote private interpreter and static design/SDD-1. Signed model-bearing observations and task note/arm qualification remain next.

### C2a.2 bounded readiness resolution

The independent Stage 9 reviewer at `586bbe2c` held on global request ownership, measurement/refusal truth table, precise role/envelope and original instance pins, ambiguous later native execution, and shared snapshot custody. The following binding refinements supersede any ambiguity above.

1. Add `database_identity(root: Path) -> tuple[int,int]`, using canonical absolute root, exact owner-protected directory chain via `_Snapshot.directory` and lstat on exact queue path (regular non-symlink owner-controlled, no group/other write). Return dev/inode, never DB bytes. Caller computes that tuple before entering ReadSnapshot and passes keyword-only `database_id` to `observe_job_requests(reader, root, job_id, *, database_id)`. Require matching tuple at entry and final return, reader.path exactly that absolute resolved path, and actual open reader.connect(). Limit remaining rows/bytes at entry as above, use reader.deadline shared monotonic deadline; check before each DB/filesystem projection and after final recheck; pass max_entries=200000 and strictly positive remaining deadline (max 120) to visit.observe. Errors in queue observation/custody map to ACCOUNTING_INCOMPLETE for missing unavailable original sources, ACCOUNTING_INVALID for changed malformed records, preserve exact NATIVE_REQUEST_OBSERVATION_BUSY / NATIVE_EXPERIMENT_VISIT_OBSERVATION_BOUND and use NATIVE_EXPERIMENT_ACCOUNTING_BOUND for shared deadline or ReadSnapshot bound. No changes to queue.py or DB. Use one retained `_Snapshot(root)` for the bound manifest canonical bytes, grouped-source canonical bytes, durable binding, original Fabro/provider receipts. Compare raw digest and canonical exact content against existing manifest.load/_source_record and retain those same bytes in _Snapshot; recheck all registered paths before return. Compare source.input_receipt to case.input_receipt, source.quality digest to manifest acceptance_policy_sha256. Actual accepted_architecture receipt+source verification via manifest._arm_inputs L340–348 and actual checked Git/code/role source proof belong once per arm to the outer projector, not repeated per job; no claim of historical input authority here.

2. Validate actual `job["product_role_trials"] == {document["roles"][role]["model"]: arm["role_trials"][role] for role in ("author","inspector")}`. Validate queue envelope and attempt strictly decoded with existing contracts.require, relational envelope request_id/tenant and record attempt_id/order_id/attempt_seq/state plus exact workorder workspace_ref, revision and conditional native run. Their original serialization uses ordinary json.dumps: do not require canonical bytes for them. The canonical mission record (afo_missions) must have mission_id/lineage/initial limits equal to arm, authorization_ref as exact declared line control. The canonical mission wrapper (afo_mission_executions) has identity, kind and reserved tokens equal to job identity/PRODUCT/job.reserved_tokens, imported is exactly False, charge a nonnegative integer; relational columns match separately, mission_id is not assumed in wrapper JSON. Return additional top-level `mission_execution_sha256`, `mission_reserved_tokens`, `mission_charged_tokens` (hex and two exact nonnegative ints); `execution_sha256` is existing liveness record digest. Never sum wrapper and individual request reservations twice.

3. Read both NATIVE_TERMINAL and QUIESCENCE row with canonical strict JSON and digest; if absent closure remains UNPROVEN; malformed/digest/identity contradiction INVALID. Existing observed_terminal tuple must match the canonical terminal row and current liveness. A later ambiguous native execution can retain observation: closure UNPROVEN, native_run_id=null, all registered visits refer to the same original known ID in execution.native_run_ids; no accepted or zero effect inferred by absence. For CONFIRMED singleton use that run. Other execution without confirmed/known ID permits no registered visit; classify original record absence INCOMPLETE. An older valid partial terminal receipt with consistent job/native run subset under a later ambiguous execution remains UNPROVEN, never eligible.

4. In addition to job-local ledger and evidence sets, execute per-roster/pre-reg exact primary-key lookup `SELECT request_id,mission_id,job_id,state,record FROM afo_request_ledger WHERE request_id=?` under the same read snapshot; require it is absent or exactly the job-local row, with the original job/mission. This catches globally reserved foreign IDs; foreign ledger INVALID. Require metadata iff a ledger row; a missing metadata on an existing row yields MISSING_REQUEST_METADATA and no eligible account, while metadata without row or metadata+refusal is INVALID. Measured refusal must have no ledger or metadata. Require both pins and joined body for measured metadata/refusal (before provider reserve) as well as any sent_at. Pre-reg event has neither measurement nor ledger/pins; exact role/model/task/packet if registered. No-ledger registered refusal without measured metadata is valid evidence of a possible pre-send refusal, subject to closure and future note join. Consistency requires all visit native_instance_sha256 values equal within job even if no measured provider can be recovered.

5. Require ledger.provider_instance_sha256 exactly equals digest(ledger.provider_instance), original sealed historical provider filename/hash and, when available, metadata.measurement.provider_instance_sha256. Provider receipt is canonical mode 0400 and same value as ledger provider record, exact original runtime/profile/root; provider original uid equals Fabro instance.uid, boot and outer network namespace exact. Fabro ref has exact path and sha256 keys, filename hash verifies raw bytes, storage=private root/fabro/storage, original uid operator, and existing _instance_record supplies original boot, URL, network. The original observation subject is computed without live helper/current services as specified above. For measured refusal verify the same historical provider record from its measurement digest. Reject inconsistent provider digest/instance/role/body, or differing provider lifetimes within job. For an otherwise unmeasured registered scope with no provider source available, NATIVE_INSTANCE_UNPROVEN reason. Pre-reg unregistered has no original native instance pin and requires none. Include explicit sealed Fabro/provider digests in request/accounting observations through existing fields (Fabro digest is job-bound).

6. Reasons exact: NATIVE_CLOSURE_UNPROVEN on every row if closure UNPROVEN; REQUEST_NOT_QUIESCENT iff ledger exists and state != QUIESCENT; MISSING_REQUEST_METADATA iff ledger exists and metadata absent; PROVIDER_EFFECT_UNPROVEN iff effect EFFECT_UNPROVEN; PROVIDER_USAGE_UNKNOWN iff effect SENT_UNKNOWN; NATIVE_INSTANCE_UNPROVEN iff registered visit lacks available matching original provider identity after all job rows and refusal measurements are read. NOT_SENT requires closure CLOSED AND (no ledger or a QUIESCENT ledger without sent_at); actual charge/reservation from ledger if exists, zero when closed and no ledger, null when unproven and absent. Actual observed usage values persist even when closure unproven, but reasons prevent completeness. Empty closed roster and ledger yields structurally complete zero-request observation only; the arm projector must check every attempt, task note and independent terminal handoff before any qualification. Empty unproven roster has accounting_complete=false. No ledger-without-visit except pre-reg event (which itself cannot have ledger) is valid. Tests explicitly assert full reason sets, foreign global ledger row, corrupted metadata/execution, later ambiguous native identity, measured refusal with absent pair, exact historical provider pin, path replacement and shared deadline failure, and both empty states. Use fixture original job/mission records with existing field names, actual private source receipt, sealed provider and Fabro identity, original queue and execution contract; no real approvals or provider calls for this deterministic tests-only scope.

The bounded fresh readiness re-audit at `cb42b59f` cleared global ownership, wrapper accounting, exact reasons and original provider/Fabro binding, and held three precision points. Resolve them as follows, without extending the approved implementation file boundary.

- Original attempt and outbox: use exactly one ordinary `FABRO_LAUNCH` outbox row with matching order_id and attempt_id, idempotency_key=`launch:<attempt_id>` and positive integer fencing_epoch; strict ordinary JSON payload exact keys attempt_id, operations_epoch and line_worker (Store._enqueue then line_recovery_coordination._bind_command). Match attempt_id and original operations_epoch. line_worker exact keys schema, mode, order_id, attempt_id, spec_ref, control_ref, line_origin; schema equals line_recovery_coordination.REQUEST_SCHEMA, mode=PRODUCT, original relational order/attempt, control_ref=job.line_role_authority_ref, line_origin equal job.line_origin and keys subset of line_recovery.ORIGIN_KEYS. The exact spec_ref path is root/state/supervisor/line-orders/<work_order>.json and SHA-256 binds the actual file bytes (ordinary serialization allowed, retained _Snapshot owner/single-link read with mode_mask=0 for files under private chain). Verify existing line_orders.ORDER_SCHEMA, _digest(spec), same payload_digest from queue envelope, spec.wo, profile cpu, revision, phase SWE.3, and durable_control equal worker.control_ref. Historical signed line control verification is outer scope; no live bound_order call. The delayed-ACK test uses the real enriched worker shape and retained spec receipt. Require exactly one original `nonce:<job.nonce>` evidence_ref in attempt.record, and workspace_ref=`workorder:<arm.work_order>` once the original product job exists. Allow factory_revision equal to arm.revision, "pending" or "unknown" (ordinary dispatch/recovery can retain placeholders); any other revision is invalid, and historical source qualification uses the original job+source proof rather than placeholder. An original native request can arrive before queue ACK (product_job.py:497–499); if attempt.fabro_run_id is null with state DISPATCH_PENDING or UNKNOWN, or launch command is not yet ACKED, native provider accounting remains observable but closure is UNPROVEN. If attempt.fabro_run_id exists it must equal a known execution.native_run_ids ID; for confirmed singleton it equals that ID, for later AMBIGUOUS it is one member only and closure remains UNPROVEN. If outbox state ACKED require ack_ref=`fabro_run:<attempt.fabro_run_id>`; otherwise any nonnull native ACK must match that same ID. Closure CLOSED additionally requires ACKED and exact known confirmed run in attempt. An attempt with no original job/outbox/nonce or impossible PREPARED job state is INCOMPLETE (source changed/foreign references INVALID). This accounts for original cost even when queue acknowledgment has been lost, without admitting or repairing. Tests exercise delayed ACK with actual confirmed native ID and populated requests, then closed exact acknowledgment, wrong ACK, nonce and operation epoch.

- Native measurement: metadata/refusal measurement exact fields as emitted by lrtx.request_measurement.measure plus two managed enrichments: sha256 (hex sanitized canonical body), serialized_bytes (positive int <= MAX_REQUEST_BYTES), input_tokens (positive int), method equals existing METHOD, native_measured is True, counts exact three keys serialized_request/chat_template/non_message_controls each positive integer <=MAX_REQUEST_BYTES, framing_reserve_tokens equals integer 128, chat_template_sha256 hex, wall_ms finite nonnegative real excluding bool, provider_instance_sha256 hex and cpu_worker_receipt_sha256 hex. Require input_tokens = max(counts.serialized_request, counts.chat_template + counts.non_message_controls)+128 and exact body/role/model/cap/policy and provider digest binding. Require input_tokens + cap <= manifest role context_tokens for ledger and recorded measured refusal (gateway managed measurement check occurs before reserve); all measured metadata/refusal has pair evidence. Read exact mode-0400 root/run/provider-workers/<cpu_worker_receipt_sha256>.json using retained Snapshot, strict canonical and hash equality, schema=forge-c/managed-cpu-worker/1, backend=cpu, role=role without swe3-, alias=manifest role model, instance_sha256=provider digest, runtime_sha256=arm.cpu_runtime_ref.sha256, model.sha256=manifest role weight_sha256; no live process or current namespace checks. Include `cpu_worker_receipt_sha256` and `sanitized_body_sha256` hash|null per request. measurement_sha256 is digest of the complete original measurement record; sanitized_body_sha256 is its sha256 field (or the ledger's bound body digest where metadata is missing). Role placement/actual inference qualification still requires separately authorized runtime observation. Tests mutate method, counted shape/equation, booleans, CPU worker receipt, context bound and receipt model/runtime.

- Final inventory custody: use retained Snapshot.directory for the exact visit directory chain (including job leaf) and original root/parent ownership and directory revisions before first observe, then after DB read and all sealed file checks, re-observe with remaining shared deadline and compare the entire canonical inventory digest. If inventory changes, report ACCOUNTING_INCOMPLETE for retry, never return an eligible complete observation; check deadline and database pathname identity after directory and sealed-file rechecks. DB dev/inode before opening and after observation are taken by stat(...,dir_fd=verified parent,follow_symlinks=False); supported private-root owner/cooperative-writer assumption excludes hostile inode swap-and-restore between these checks, and mutable SQLite DB bytes are never hashed. Both inventory observations share reader.deadline; each physical roster is capped 200000, and DB has the same total 256 MiB read bound. Test a new valid receipt appended between observations, directory replacement, shared deadline and original file identity replacement. Preserve native writer and receiver behavior.

The final delta reviewer at 681677ae cleared measurement and custody and held the two-key outbox description on mandatory Line worker enrichment; the corrected original payload and spec checks above resolve that blocker.

Final scoped source-review resolution at `5e3d3c21`: validate NATIVE_TERMINAL and QUIESCENCE independently when either is retained; only require equality when both exist, and keep closure UNPROVEN if either missing, with known measured token observations preserved. Validate the existing LAUNCH_NOT_STARTED execution evidence if present and require its exact agreement with any local terminal/quiescence copy. The LOCAL_LAUNCH_NOT_STARTED proof uses the existing `Executions._check_not_dispatched` state/identity predicate and exact kind/job_id/launch_nonce/lease_epoch/failure_type/evidence_ref, including the original reference formula from `Executions.not_dispatched`. Reject foreign/malformed or contradictory receipts. NOT_DISPATCHED proof has the original RESERVED state, no native IDs and exact execution-intent reference. This does not qualify local closure as an accepted native handoff. Tests cover each separately missing proof, malformed retained proof, actual local no-start identity, foreign or mismatched copies and unchanged known usage.

## C2a.3a — Original experiment authority during native rework

A discovery after scoped C2a.2 qualification found two real launch/accounting seams that must be resolved before complete arm qualification. In `lrtx/swe3_rework.copy_candidate`, lines 198–228, the native rework creates `detailed-design/revisions/<ordinal>/workspace`, copies the previous accepted workspace including durable binding, and writes the existing `copy-complete.json`. In `swe3_rework.run`, lines 991–992, the existing repair calls construct a TaskRunner using that copied workspace while leaving task evidence under the original detailed-design root. `native_experiment_adapter._workspace_job`, lines 54–77, currently requires the job's original registered workspace string to equal the task workspace. An experimentally admitted rework request in the copy can consequently be refused before registration. Ordinary workspace behavior remains incumbent. The second seam is the per-job protected ordinal overwriting the native work-order-local file noted below. Neither finding establishes actual model-bearing failure; actual paired EXP-001 has not yet run.

### Exact scoped correction

Modify only `factory/python/forge_factory/lrtx/swe3_tasks.py`, `factory/python/forge_factory/lrtx/swe3_rework.py`, `factory/python/forge_factory/afo/native_experiment_adapter.py`, and the corresponding existing native adapter/rework tests for this slice. No change to job registration, source proof, gateway admission, AFO control, provider, role/task identity, source workspace, ordinary development execution or product acceptance.

Extend `TaskRunner.__init__(ws, run, profile_id, criteria_sha, previous=None, *, native_origin=None)` with optional original workspace path. Default `native_origin=None`, preserving all existing callers. Only the existing trusted rework constructor in `swe3_rework.run` supplies `native_origin=runner.ws` for the actual `effort` created by `copy_candidate`; the original phase runner remains unchanged. Do not change `structured.RECOVERY_WORKSPACE`, ordinary recovery material, file access or model accounting context. Pass optional origin to the existing `native_experiment_adapter.prepare_sender(ws, task_key, packet, request_id, *, origin_ws=None)` only for this native call-site. The ordinary CPU job and other profiles preserve their existing behavior.

The adapter extends `_workspace_job(ws, *, origin_ws=None)`. Read the actual workspace's existing binding with the current bounded no-follow reader. Identify the existing registered job and experimental selection through `_experimental_job`; ordinary jobs return through the existing branch before any new strict checks. For an experimental job, the authority path is always its original registered job.workspace. Without explicit origin, retain the exact strict original-workspace check. With explicit origin, require canonical absolute Path, no symlink redirects, exact byte-equivalent original durable binding, original job/mission/order/attempt/nonce/operations epoch and existing registered/source/group/control checks. Use `_Snapshot(root)` and the existing 0400 original binding mode on the exact original path, compare existing selected job and complete original binding values (as `product_job.resolve`), and recheck original protected custody. Never elevate copied data into authority.

The task workspace, if different from original, is allowed only with the explicit trusted rework origin matching the registered original job.workspace and an actual currently selected native candidate. The original workspace is the registered `root/state/workorders/<native_order>/workspace`; the canonical candidate path must be exactly `original.parent/detailed-design/revisions/<five-digit positive ordinal>/workspace`, no symlinks or foreign parents. The original detailed-design order record is checked by existing `swe3_order.load_order` and must match the registered grouped-source order/source. If `rework-progress.json` exists, use the existing state seal equation and bound order hash, require appropriately typed history list, current root/baseline and candidate ordinal `len(history)+1`. Its current root is either empty or exact `revisions/<earlier positive ordinal>/detailed-design`; source workspace is that root's parent/workspace or the original workspace. If state is absent, only ordinal 1 is allowed, and use the exact bound original independent-review stage's baseline (using existing stage wrapper identity equation and order hash). The candidate `copy-complete.json` has the exact existing `source` and `baseline` fields matching that selected parent and baseline. The candidate binding itself is bounded, no-follow, regular, owned by the operator and byte-identical to the independently verified original binding. Candidate paths must be canonical under the protected original work-order directory; do not assume that mutable revision paths have the original strict directory mode or introduce unwarranted production permission changes. The adapter verifies/rechecks original state/copy/binding identities and exact path after reading, using a bounded read and existing no-follow descriptor semantics; a changed/missing copy or sealed current parent rejects the candidate without issuing or authorizing generation. Ordinary original workspace behavior remains exact. Never accept a copied binding from an arbitrary path, interrupted candidate, stale ordinal, unrelated order, or foreign live job.

The existing prepare_sender return remains `{"scope":..., "root":...}` for original workspace. For an explicitly verified experimental rework candidate also return trusted `"origin_workspace": str(original)` and `"request_workspace": str(ws)`. `capture_sender` reuses this original binding proof with the actual current RECOVERY_WORKSPACE, requiring exact original/candidate match, rechecking origin and the current original active rework parent before capturing, and preserving the existing static scope, native run, packet hash, original registered role/model and expanded request binding. The gateway independently enforces the same original registered job and request ID and original application-byte pair. No alternate gateway, generation lease, signature, model API, or accepted artifact is introduced. Use the existing fixed refusal codes.

### Qualification

Use existing signed model-free grouped fixture and actual TaskRunner sender/gateway route; extend it to perform a genuine copied rework candidate using the existing rework copy semantics and original task workspace, original registered job and real protected binding. Exercise normal original path and valid explicit rework candidate across Author and Inspector, original job/role/native instance/body pair, exact unchanged source and acceptance. Refuse candidate without explicit origin, foreign original, wrong copied binding, symlink/foreign path, stale/reused ordinal, copy-parent or baseline changed, changed sealed original state, original binding changed, altered task packet and changed gateway context. Verify no reservation/provider effect in these invalid cases and existing nonexperimental rework behavior. Run isolated scoped native source/TaskRunner/rework/admission/provenance/accounting tests with existing private interpreter and actual deterministic fixtures; never claim model-bearing runtime qualification from stubs.

### C2a.3a frozen implementation contract (revision 3)

This section replaces lines 111–125 and the C2a.3a paragraphs of "C2a.3a source discovery and bounded refinement". It is complete: no earlier C2a.3a text applies. Revision 2 (`993c2bcf`) and the bounded Stage 9 re-audit findings are resolved here and recorded in the [Stage 9 report](../../../../evidence/egm-hierarchical-mape-k/r3-native/c2a3a-stage9/implementation_readiness_report.md). A requirement from the earlier text is either listed under "Disposition of earlier requirements" or no longer applies.

**Terms.**

| Term | Meaning |
| --- | --- |
| origin workspace `O` | the registered `job["workspace"]` string of the experimental job; `swe3_phase.stage` makes it canonical, and it is the stage runner's `runner.ws` |
| stage root `D` | `O.parent / "detailed-design"`; the `root` argument of `swe3_rework.run` and the `run` argument of both runners |
| candidate workspace `C` | `D / "revisions" / R / "workspace"`, created by `swe3_rework.copy_candidate` |
| revision name `R`, ordinal `n` | `R` is ASCII digits with `R == f"{int(R):05d}"` and `int(R) >= 1`; `n = int(R)`; no upper bound |
| `BINDING` | new module constant `BINDING = ".forge-run/durable-binding.json"` in `native_experiment_adapter.py`; `swe3_tasks.py` uses the same literal string |
| `native_origin` | new keyword-only `TaskRunner` parameter and attribute holding `O` |
| `origin_ws` | new keyword-only `prepare_sender` parameter holding `O` |
| `origin_workspace`, `request_workspace` | registration keys holding `str(O)` and `str(C)` |
| `CODE` | the existing `NATIVE_EXPERIMENT_REQUEST_SCOPE_CHANGED`; every new refusal in this slice uses it |

Authority comes only from `O`. The copied binding in `C` is compared byte for byte with it and never identifies a job.

**File boundary.** Modify exactly:

- `factory/python/forge_factory/lrtx/swe3_tasks.py`
- `factory/python/forge_factory/lrtx/swe3_rework.py`
- `factory/python/forge_factory/afo/native_experiment_adapter.py`
- `factory/python/tests/test_grouped_native_admission.py`
- `factory/python/tests/test_swe3_task_recovery.py` (unit tests of `TaskRunner._native_entry` only)
- this document, `tasks.md` (status only) and new evidence files.

`structured.py` is NOT changed. `capture_sender` already receives the current `RECOVERY_WORKSPACE`, and check 6 proves that `C`'s copied binding has exactly the bytes of `O`'s. So the existing `structured.call` lookup at line 571, which reads `C`'s copy, produces the same `forge_execution` body. Nothing else changes: registration, source proof, gateway admission, AFO control, provider, role/task identity, `reserve_call`, ordinary execution, acceptance and C2a.3b note behaviour stay as they are.

#### 1. `swe3_tasks.TaskRunner`

- Signature: `__init__(self, ws, run, profile_id, criteria_sha, previous=None, *, native_origin=None)`, with `self.native_origin = native_origin` set as the first statement.
- New method:

```python
def _native_entry(self):
    """None: no native experiment call. Otherwise the keyword arguments for prepare_sender."""
    binding = ".forge-run/durable-binding.json"
    if getattr(self, "profile", {}).get("id") != "cpu":
        return None
    origin = getattr(self, "native_origin", None)
    if (self.ws / binding).is_file() or (origin is not None and (Path(origin) / binding).is_file()):
        return {"origin_ws": origin} if origin is not None else {}
    return None
```

- In `_perform`, replace the condition at line 369 with `entry = self._native_entry()` and `if entry is not None:`. Replace the call at line 377 with `native_experiment_adapter.prepare_sender(self.ws, key, p, request_id, **entry)`. Everything else in that block stays unchanged.
- The `origin` alternative exists for one case: `O` holds a binding but `C`'s copy is missing. Without it the call would skip registration. With it, `prepare_sender` refuses at check 6 and writes a row.

#### 2. `swe3_rework.run`

At line 992:

```python
origin = getattr(runner, "ws", None)
local = tasks.TaskRunner(effort, root, order["profile"], criteria["sha256"], runner.previous,
                         **({"native_origin": origin} if origin is not None else {}))
```

#### 3. `native_experiment_adapter`

- `_workspace_job(ws)` is unchanged.
- `prepare_sender(ws, task_key, packet, request_id, *, origin_ws=None)`:

```python
rework = (isinstance(origin_ws, (str, Path)) and str(origin_ws) != str(ws)
          and (Path(origin_ws) / BINDING).is_file())
store, job, binding = _workspace_job(Path(origin_ws) if rework else ws)
if job is None:
    return None
try:
    dynamic = _packet_fields(packet, task_key, request_id)
    static = _static_scope(store, job, packet["role"], packet["model"], provenance.SENDER)
    _require((packet.get("skill") or {}).get("sha256") == static["skill_sha256"])
    if rework:
        _verify_rework_workspace(Path(ws), Path(origin_ws), binding, static["order_sha256"])
    path = evidence_directory(data_root(), job)
    scope = visit.register(path, {**static, **dynamic})
    result = {"scope": scope, "root": str(path)}
    if rework:
        result.update(origin_workspace=str(origin_ws), request_workspace=str(ws))
    return result
except Refused as exc:
    _record_pre_registration_refusal(store, job, packet, task_key, request_id, exc)
    raise
```

- `capture_sender(ws, packet, registration, raw, *, nonce)` begins with:

```python
keys = set(registration) if type(registration) is dict else set()
if keys == {"scope", "root"}:
    origin = None
elif (keys == {"scope", "root", "origin_workspace", "request_workspace"}
      and type(registration["origin_workspace"]) is str and type(registration["request_workspace"]) is str
      and registration["request_workspace"] == str(ws)):
    origin = Path(registration["origin_workspace"])
else:
    raise Refused(CODE)
store, job, binding = _workspace_job(origin if origin is not None else ws)
```

  The existing nonce, scope, root, static and dynamic checks follow, unchanged. Immediately before `visit.capture(...)` add `if origin is not None: _verify_rework_workspace(Path(ws), origin, binding, static["order_sha256"])`.
- `receive` and `recheck_receiver` are unchanged.

New `_rework_read(path, limit) -> tuple[object, bytes, tuple]`:
- It `os.lstat(path)`s and requires a regular file with `st_nlink == 1`, `st_uid == os.getuid()` and `st_mode & 0o022 == 0`.
- It reads `raw = fault_observer.read_bytes(path, limit)`, parses `value = strict_json(raw, limit)`, then takes `os.lstat(path)` again and requires its `_revision` to equal the first one. `_revision` is the existing `private_prepared_launch._revision`.
- It returns `(value, raw, revision)`.
- Limits: `MAX_BYTES` (16 MiB, the existing observer bound) for `rework-progress.json`, `stages/independent_review.json` and `copy-complete.json`; 16384 for bindings, as in `_workspace_job`.

New `_rework_dir(path) -> tuple` `os.lstat`s a directory and requires a directory (not a symlink) with `st_uid == os.getuid()` and `st_mode & 0o022 == 0`. It returns `_revision(info)`.

New `_verify_rework_workspace(ws: Path, origin: Path, binding: dict, order_sha256: str) -> None`. The whole body runs inside `try:`. Any `Refused` it raises is re-raised as `Refused(CODE)`, and so is any `OSError`, `ValueError`, `TypeError`, `KeyError` or `AttributeError`. Checks, in order:

1. **Paths.** Compare literally, without `resolve()`. Require:
   - `origin.is_absolute()` and `os.path.realpath(origin) == str(origin)`;
   - `D = origin.parent / "detailed-design"` with `os.path.realpath(D) == str(D)`;
   - `str(ws.parent.parent) == str(D / "revisions")`, `ws.name == "workspace"`, and `R = ws.parent.name` a valid revision name, `n = int(R)`;
   - `os.path.realpath(ws) == str(ws)`.
2. **Directories.** Apply `_rework_dir` to `D`, `D / "stages"`, `D / "revisions"`, `D / "revisions" / R`, `ws` and `ws / ".forge-run"`.
3. **Origin binding.** `_rework_read(origin / BINDING, 16384)` must return bytes equal to `canonical(binding)`. `binding` is the dict `_workspace_job(origin)` already verified under the strict original `_Snapshot`.
4. **Progress state.** If `D / "rework-progress.json"` exists, read it as `state` and require:
   - `swe2_acceptance.identity({k: v for k, v in state.items() if k != "seal"}) == state["seal"]`;
   - `state["order"] == order_sha256`;
   - `type(state["history"]) is list` and `n == len(state["history"]) + 1`;
   - `state["root"] == ""`, or `state["root"] == f"revisions/{m:05d}/detailed-design"` for an integer `1 <= m < n`;
   - `type(state["baseline"]) is str` and non-empty.

   `root` and `baseline` are taken from it. `state["initial"]` is not re-derived, because `gate.assessment` is unavailable in the adapter; `swe3_rework.run` keeps checking it.

   If the file is absent, require `n == 1`, read `D / "stages/independent_review.json"` as `ir`, and require `ir["order"] == order_sha256`, `ir["sha256"] == identity(ir["evidence"])` and `type(ir["evidence"]["baseline"]) is str`. Then set `root = ""` and `baseline = ir["evidence"]["baseline"]`.
5. **Copy marker.** The parent workspace string is `str(origin)` when `root == ""`. Otherwise it is `str(D / root)` with its final `/detailed-design` replaced by `/workspace`. `_rework_read(ws.parent / "copy-complete.json", MAX_BYTES)` must equal exactly `{"source": <parent workspace string>, "baseline": baseline}`.
6. **Copied binding.** `_rework_read(ws / BINDING, 16384)` bytes must equal `canonical(binding)`, with `st_mode & 0o777 == 0o400`.
7. **Recheck.** Take `_revision` again for every directory from check 2 and every file read. They must be unchanged, and a progress file that was absent must still be absent.

`swe2_acceptance.lock(<order root>)` at `swe3_phase` line 929 serializes rework. The adapter relies on that lock but cannot verify it. Check 7 detects changes only within the helper's own window.

**Disposition of earlier requirements.**
- "`load_order` must match the registered grouped-source order": covered by `_static_scope` (grouped source, `runtime=True`), which supplies `order_sha256`; check 4 binds the state to it. There is no separate `load_order` call.
- "Complete original binding values (mission/order/attempt/epoch)": covered by `_experimental_job` (`product_job.resolve(store, job_id) == job`), `_workspace_job` (strict `_Snapshot` read and nonce) and `_static_scope`.
- "Canonical absolute origin": check 1. "Origin binding bytes equal `canonical(binding)`": check 3.
- "Currently selected native candidate": check 4 (`n == len(history) + 1`, or `n == 1` with no state).

**Refusal table.** All refusals use `CODE`. "Row" means an `afo_execution_evidence` row of kind `NATIVE_EXPERIMENT_PRE_REGISTRATION_REFUSAL:<request_id>`.

Prepare-stage refusals (`TaskRunner.perform` raises `Refused`):
- `D / "activity.json"` records `state == "REFUSED_BEFORE_REGISTRATION"` and `code == CODE`.
- `visit.lookup(evidence, request_id)` refuses.
- There is no `afo_request_ledger` row for `request_id` and the gateway double is not called.

| # | Case | Fails in | Row |
| --- | --- | --- | --- |
| P1 | `TaskRunner(C)` without `native_origin`, `C` holding the copied experimental binding | `_workspace_job(C)`: strict `_Snapshot` read or workspace equality | absent |
| P2 | `native_origin` is another directory holding a copy of `O`'s binding | `_workspace_job(other)` | absent |
| P3 | candidate outside `D/revisions/R/workspace`, or `R` spelled `"1"` or `"000001"` | check 1 | present |
| P4 | `D/revisions/R` replaced by a symlink to a copy | check 1 | present |
| P5 | `D/revisions/R` or `D/stages` group-writable | check 2 | present |
| P6 | broken seal, other order hash, or stale ordinal (`n != len(history)+1`) | check 4 | present |
| P7 | absent state with `n == 2`, or independent-review wrapper bound to another order | check 4 | present |
| P8 | marker baseline or source changed, or an extra marker key | check 5 | present |
| P9 | copied binding missing, re-serialized with a trailing newline, or mode `0600` | check 6 (or 3 for `_rework_read`) | present |
| P10 | copied binding hard-linked (`st_nlink == 2`) | check 6 | present |
| P11 | `_rework_read` monkeypatched to raise `ValueError` | exception mapping | present |

Capture-stage refusals (`structured.call` returns `CALL_REFUSED:` + `CODE`, `TaskRunner` treats it as `terminal_call`, saves the note with `refusal_code == CODE`, and `perform` raises `ValueError` containing `CALL_REFUSED:` + `CODE`):
- `visit.lookup(evidence, request_id)` returns the registered scope.
- There is no sender pin (`visit._pin_name(request_id, provenance.SENDER)` absent), no gateway pin, no `afo_request_ledger` row, and the gateway double is not called.

| # | Case, applied after `prepare_sender` returns | Fails in |
| --- | --- | --- |
| K1 | marker baseline changed | `capture_sender` → check 5 |
| K2 | `registration["request_workspace"]` replaced by another string, or `origin_workspace` replaced by a non-string | `capture_sender` key and type check |
| K3 | `RECOVERY_WORKSPACE` set to a different directory than `request_workspace` | `capture_sender` key check |

#### 4. Verification

**Unit tests** (`test_swe3_task_recovery.py`, with `object.__new__(TaskRunner)` doubles). `_native_entry` returns:

| `profile["id"]` | `C` binding | `native_origin` set | `O` binding | Result |
| --- | --- | --- | --- | --- |
| `"gpu"` | any | any | any | `None` |
| `"cpu"` | present | no | — | `{}` |
| `"cpu"` | present | yes | — | `{"origin_ws": O}` |
| `"cpu"` | absent | yes | present | `{"origin_ws": O}` |
| `"cpu"` | absent | no or absent | absent | `None` |

A double without the `native_origin` attribute behaves like `native_origin=None`. These cases prove the GPU and non-native paths never call the adapter, and the existing `structured.call` is untouched.

**Signed integration** (`test_grouped_native_admission.py`):
- `fixture_launch` runs the existing embedded script for the modes `("bind", "restart", "rework")`, in that order, in separate interpreters. The script runs from the committed source worktree, as today.
- Mode `"rework"` re-establishes the same substitutions as the end of `"restart"`: `native_runtime.observe_identity`, the `exchange` gateway double, and `urllib.request.urlopen`. It then:
  1. **Candidate 1.** `O = Path(job["workspace"])`, `D = O.parent / "detailed-design"`, `order = swe3_order.load_order(D)`.
     - Write `D/stages/{decomposition,detailed_design,specification}.json` with `swe3_rework.write_stage(D, order, name, {"fixture": name})` unless they already exist.
     - Write `independent_review` with evidence `{"baseline": "baseline-0", "padding": "x" * 20000}`. The wrapper is larger than 16 KiB, which proves the read bound.
     - Call `swe3_rework.copy_candidate(O, D, {"root": "", "baseline": "baseline-0"}, 1)`.
  2. **Positive n = 1.** `TaskRunner(C1, D, "cpu", criteria, native_origin=O)` performs `"rework-1-author"` as author and `"rework-1-inspector"` as inspector.
     - `adapter.prepare_sender` is wrapped to record its result; each result has the four keys.
     - Every observed scope equals `adapter._static_scope(store, job, role, model, provenance.SENDER)` on all static fields, which excludes `task_key`, `packet_sha256`, `request_id` and `visit`.
     - The gateway's `receive` and `recheck_receiver` accept the request, and the answer is `{"answer": "fixture"}`.
  3. **Candidate 2.** Write `D/rework-progress.json` with `tasks.save`:

     ```python
     {"order": order["order_sha256"], "initial": "0" * 64,
      "history": [{"decision_sha256": "1" * 64}],
      "root": "revisions/00001/detailed-design", "baseline": "baseline-1",
      "unproductive": 0, "target": None}
     ```

     The seal is `identity` of that dict. Then call `copy_candidate(O, D, {"root": "revisions/00001/detailed-design", "baseline": "baseline-1"}, 2)`.
  4. **Positive n = 2.** As in step 2, with task ids `"rework-2-author"` and `"rework-2-inspector"`.
  5. **Negatives.** Run P1–P11 and K1–K3 against candidate 2 (P7 also uses candidate 1 with progress removed).
     - Each case uses its own task id, `"neg-<case>"`, so every request has a new task key and request ID.
     - Each case applies one mutation and restores it in a `finally` block: byte rewrites keep the original mode, and `chmod`, rename or symlink changes are reversed.
     - Capture-stage mutations are applied by wrapping `adapter.prepare_sender` so that the mutation runs after it returns.
     - Each case asserts the expected results from the tables above, and that no visit registration exists for prepare-stage cases.
     - After every case, positive n = 2 is re-run with a fresh task id and must pass, which proves the restore.
  6. The script prints `{"mode": "rework", "cases": <count>, "model_calls": 0}`. `fixture_launch` asserts the count and return code 0. The subprocess timeout for this mode is 2400 s. The fixture signs its grants for 45 minutes and its manifest and arm missions for 40 minutes, with `max_requests` 128. The first run (`cccddd44`) showed that the existing 10-minute window and 8-request mission could not cover the roughly 56 reserved requests that the rework mode makes.
- The existing `experiment=False` branch also asserts `prepare_sender(workspace, "fixture-task", {}, "fixture-request", origin_ws=workspace) is None`.

**Procedure.** Commit the implementation first: the script needs a clean committed worktree. Then run on Omniverse2:

```bash
base="${FORGE_QUALIFICATION_BASE:?isolated qualification workspace}"
repo="$base/native-accounting"
py="$base/scratch/toolchains/qualification-venv312/bin/python"
trial="c2a3a-$(git -C "$repo" rev-parse --short HEAD)-$(date -u +%Y%m%dT%H%M%SZ)"
cd "$repo"
export PYTHONPATH="$repo/factory/python" FORGE_REPO_ROOT="$repo" FORGE_DATA_ROOT="$base/scratch" \
  FORGE_STATE_DIR="$base/scratch/state" PYTHONDONTWRITEBYTECODE=1 CUDA_VISIBLE_DEVICES="" GIT_OPTIONAL_LOCKS=0 \
  FORGE_HET_NATIVE_REVIEW_ARCHITECTURE="$base/scratch/grouped-fixture.c7J7Ds/inputs/WO-F014-SWE2-TIMM-20261211-19/architecture" \
  FORGE_PRIVATE_FABRO_BINARY="${FORGE_PRIVATE_FABRO_BINARY:?pinned private Fabro binary}"
test -z "$(git status --porcelain)"
nice -n 15 taskset -c 20-23 "$py" -B -m pytest -q \
  factory/python/tests/test_grouped_native_admission.py factory/python/tests/test_swe3_task_recovery.py \
  factory/python/tests/test_native_experiment_visit.py factory/python/tests/test_native_experiment_accounting.py \
  factory/python/tests/test_afo_native_request_provenance.py factory/python/tests/test_swe3_rework_options.py \
  factory/python/tests/test_swe3_design_run.py factory/python/tests/test_swe3_native_progress.py \
  --basetemp "$base/scratch/mode0700-tests/$trial" --junitxml "$base/evidence/remote-$trial.xml"
"$py" -B - "$base/evidence/remote-$trial.xml" <<'PY'
import sys, xml.etree.ElementTree as ET
cases = [c for c in ET.parse(sys.argv[1]).iter("testcase") if "test_grouped_native_admission" in c.get("classname", "")]
assert cases and not any(c.find("skipped") is not None for c in cases), "grouped admission skipped"
PY
nice -n 15 taskset -c 20-23 "$py" -B tests/spec/validate_design.py
```

Then run the authored SDD-1 check exactly as in the handoff: it extracts the `### SDD-1 traceability check` block from `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/plan.md` and executes it with `"$py" -B`.

The pass criterion is zero failures, zero errors and zero skips in grouped admission. A fresh independent Goldfish source review of the exact commit follows. Stubs never establish model-bearing qualification.

**C2a.3b status.** C2a.3b is NOT READY. Its receipt design is withdrawn in favour of the immutable native-note direction. Its own frozen contract and Stage 9 review must come before any code, and must cover:
- the non-batch ordinal rule (`first_visit` 0);
- `native_retry.attempt` binding;
- the no-replacement publication primitive;
- collision handling;
- lifecycle notes;
- the file list and test command.

## C2a.3b — Preserve original task outcomes across registered job attempts (separate readiness slice)

`native_experiment_visit.register` allocates visit ordinals in the protected job-specific directory. `TaskRunner._perform` lines 323, 367–384, 413 and 488 currently overwrites note.attempt with that protected ordinal, then `swe3_tasks.save` delegates to `swe2_acceptance.write`, whose atomic replace overwrites the existing work-order-native `<key>.visit-<attempt>.json` path. When the same native order and semantic task key are entered under a new registered job/attempt, that job's visit ordinal starts at 1 independently; the previous work-order-local note can be overwritten and the native retry checkpoint's sequential lookup can regress. The same issue exists if a fresh semantic task attempt encounters an existing native note in a non-batch path. Historical accounting must distinguish the protected visit ordinal (per job) and the existing native task-note attempt ordinal (per native order/task).

Design a small versioned outcome receipt in the same protected job evidence directory, using the existing visit registry lock and immutable publication/sealed receipt checks. Preserve native TaskRunner's work-order-local note sequence and ordinary retry checkpoint semantics (never overwrite previous note IDs or reset the remaining counter). For an experimental registered visit, choose a fresh strictly greater existing native note attempt ordinal when necessary and store the separate protected ordinal as a field on the experimental note. Preserve ordinary behavior. The final original note for a VALID, REVISE or WAITING_FOR_GATEWAY result must be sealed once under the original request ID, exact original scope/registration digest, both ordinal identities, original native note path/hash (exact canonical JSON plus newline from existing `write`), task/packet/role/model and typed refusal/transport outcome. Capture after the actual native note is persisted and before proceeding with the next task or returning. Keep no raw model text, prompt, API secret, bearer or nonce in the new evidence. If a call is interrupted before original note/receipt publication, retain original registration and ledger cost and report incomplete; never synthesize an outcome from later mutable files. Pre-registration typed refusal remains the existing append-only execution evidence event, without a fictitious registered visit. The existing bounded read-only visit inventory must recognize and verify any new note leaf; its absence is an explicitly incomplete outcome for the outer arm, while the existing ledger-only observation retains known cost. Historical note files from earlier attempts are not reinterpreted as trusted new evidence. Existing ordinary source and gate behavior stay unchanged.

Before implementation of this second slice, freeze exact schema, names, bounded APIs, output/compatibility, error classification, publication sequence and tests. Include independent original note equality, no-overwrite/replay, same task key across two distinct registered jobs, native retry checkpoint position, absent/foreign/partial/conflicting outcome, terminal/in-flight and early refusal handling, final bounded read-only inventory and original ledger correlation. No new queue or knowledge store. Only after these corrections can the outer complete original arm projector safely bind all attempts and native task notes.

### C2a.3b frozen implementation contract (revision 3)

This section supersedes the C2a.3b paragraphs above and the C2a.3b paragraph of "C2a.3a source discovery and bounded refinement". It is complete: no earlier C2a.3b text applies. Revision 1 (`f1162c0b`) was held by both Stage 9 reviewers, and revision 2 (`d2d9b55c`) by the bounded re-audit. Their findings, and how each was resolved, are at the end of this section. Under the bounded Stage 9 rule, revision 3 records those resolutions and proceeds to implementation. The independent source review is the next gate.

This contract supersedes the test list in the C2a.3b introduction. Inventory enumeration and the absent, foreign, partial and conflicting outcome cases belong to C2a.4, which must implement the §4 rule. In the C2a projector text, "visit ordinal" now means `protected_visit`, and the join to a registration is on `native_registration_sha256`.

**Scope.** Experimental native task notes:
- no longer reuse the protected per-job visit ordinal as their file number;
- are never replaced;
- carry the registry's own identity of their registration.

The C2a.4 task-note projector, which reads notes into arm accounting, is a separate slice and out of scope here. So is any reinterpretation of historical notes. This slice states the accounting rules that C2a.4 must apply to what it produces (§4).

**Terms.**

| Term | Meaning |
| --- | --- |
| experimental call | an iteration of the `while remaining` loop in `TaskRunner._perform` (`swe3_tasks.py`) in which `native_visit` is not `None` |
| note directory `N` | `path.parent`, which is `self.run / "tasks" / task` |
| order-local attempt `a` | the integer in `N / f"{key}.visit-{a}.json"`. It is the existing note sequence of the work order and is read by the native retry checkpoint |
| protected ordinal `v` | `native_visit["scope"]["visit"]`, which `native_experiment_visit.register` allocates per job evidence directory and per task key, through `cursor-{task_key}.json` |

**File boundary.** Modify exactly these files:
- `factory/python/forge_factory/lrtx/swe3_tasks.py`
- `factory/python/tests/test_swe3_task_recovery.py`, for the unit tests in §5
- `factory/python/tests/test_swe3_native_progress.py`, for the batch test in §5
- `factory/python/tests/test_grouped_native_admission.py`, for the signed integration in `rework` mode
- this document
- `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/tasks.md`, status only
- new evidence files under `evidence/egm-hierarchical-mape-k/r3-native/c2a3b-stage9/`

Do not change the adapter, the registry, the ledger, the inventory, `structured.py`, `swe3_phase.py` or `tools/model_log_kpis.py`. Ordinary notes, meaning those written without a `native_visit`, keep using `save` with its atomic replacement. Their numbering is unchanged.

#### 1. One parser for the order-local note sequence

Add a module-level function to `swe3_tasks.py`, placed directly after `def save`:

```python
def last_note_attempt(directory, key):
    """The highest work-order-local note attempt of a task key in a note directory (0 when none)."""
    return max((int(file.stem.rsplit("-", 1)[1]) for file in directory.glob(f"{key}.visit-[0-9]*.json")), default=0)
```

Replace the existing `first_visit` expression, currently `swe3_tasks.py:335-336`, with:

```python
first_visit = last_note_attempt(path.parent, key) if batch or (recovery and recovery.scope) else 0
```

This changes nothing for ordinary calls: the glob and the parsing are identical. It makes the retry checkpoint and the experimental numbering share one reader by construction.

#### 2. Experimental note identity

In the experimental block of `_perform`:
- Change the existing local import `from ..afo.durable import Refused` (currently `:386`) to `from ..afo.durable import Refused, digest`.
- Add `from ..afo import native_experiment_visit` next to the existing `from ..afo import native_experiment_adapter`.
- Replace `note.update(attempt=native_visit["scope"]["visit"], request_id=request_id)` (currently `:396`) with:

```python
scope = native_visit["scope"]
note.update(attempt=last_note_attempt(path.parent, key) + 1, request_id=request_id,
            native_job_id=scope["job_id"], protected_visit=scope["visit"],
            native_registration_sha256=digest({"schema": native_experiment_visit.VISIT, "scope": scope}))
```

`native_registration_sha256` is exactly the registry's `registration_sha256`, which `native_experiment_visit._index_for` computes as `digest(slot)` with `slot = {"schema": VISIT, "scope": scope}`. `register` returns that same `scope`, which reaches the caller through `prepare_sender` as `native_visit["scope"]`. C2a.4 therefore joins notes to registrations, pins and the accounting projection on this one existing identity.

The field is named `protected_visit`, not `native_visit`, so that it does not collide with the `native_visit` audit key of `tools/model_log_kpis.py`. The new fields hold identifiers and a digest only: no model text, prompt, nonce, bearer or secret.

The IN_FLIGHT activity (`:397`), `remember_retry` (`:355`) and both note file names (`:426`, `:501`) all read `note["attempt"]`. In batch mode, every iteration's note is written before the next iteration starts. Each iteration therefore gets `last_note_attempt(...) + 1 == first_visit + n`, and the checkpoint binding `retry["attempt"] == first_visit` (`:342-344`) matches exactly as it does for ordinary notes.

#### 3. No-replacement publication for experimental notes

Add a module-level function to `swe3_tasks.py`, directly after `last_note_attempt`:

```python
def save_note(path, note, experimental):
    """Persist a task note. An experimental note is published once and never replaced."""
    if not experimental:
        return save(path, note)
    from ..afo.durable import immutable_bytes

    immutable_bytes(path, canonical_json(note) + b"\n", 0o600)
```

Use the existing primitive `durable.immutable_bytes` (`afo/durable.py:78-102`). It:
- creates the parent directory;
- stages the bytes with `mkstemp(prefix=".publish-")`, then writes, fsyncs and chmods them;
- publishes with `os.link`;
- on `FileExistsError`, accepts identical bytes and otherwise raises `Refused("IMMUTABLE_ARTIFACT_CHANGED", path)`, which is a `ValueError`;
- fsyncs the directory;
- always unlinks the staged file.

The bytes are exactly those of `swe2_acceptance.write`: canonical JSON plus a newline, with mode 0600. The staging name cannot match the `*.visit-*.json` globs.

**Receipt binding.** Directly before the final note save (`:501`), insert:

```python
if native_visit is not None and not last_issues:
    note["receipt_sha256"] = identity(body)
```

`identity(body)` is exactly the seal that `:503` gives the task receipt written right after this note. A draft promoted later from the same call carries the same seal, because `proposal_sha256` and the promoted `receipt_sha256` are both `identity(body)` over the same body. Every body has a fresh `at`, so the seal names exactly one call. Ordinary notes do not get the field.

At both note save sites, `:426` (WAITING_FOR_GATEWAY) and `:501` (final), replace `save(path.parent / f"{key}.visit-{note['attempt']}.json", note)` with:

```python
save_note(path.parent / f"{key}.visit-{note['attempt']}.json", note, native_visit is not None)
```

**Guarantee and precondition.** No experimental writer replaces an existing note file. Ordinary writers still replace. Experimental and ordinary calls on the same order and task key would require a non-experimental job on a workspace whose admitted job is experimental, which current grouped admission does not allow. This slice does not change that ordinary behaviour.

An identical replay is reachable only in tests, because every note carries a fresh `at` and `request_id`.

**Error classification.**
- `IMMUTABLE_ARTIFACT_CHANGED` (a collision): `swe2_acceptance.lock(order)` in `swe3_phase.main` (`swe3_phase.py:929`) wraps `stage()` and serializes the processes writing `N`. Inside one stage, the threads of `independent_item_reviews` (`swe3_phase.py:464-468`) work on distinct task directories. A collision therefore means another writer violated that lock. The `Refused` exception propagates out of `perform`. `swe3_phase.main` publishes it as its generic BLOCKED status, with `str(exc)` as the reason. This classification is intended, and no new code is added for it.
- `OSError` (for example a filesystem without hard links): fails closed through the same path, unclassified.
- Symlinks: a symlink at the note path pointing at identical bytes is accepted as a replay, as for every other `immutable_bytes` artifact.

#### 4. Interrupted or refused publication: runtime behaviour and the accounting rule for C2a.4

The runtime is unchanged, and this is intended:
1. **Draft promotion.** The author draft (`self.run / "unverified-tasks" / task / (key + ".json")`, written at `:459`, `:469` or `:474`) precedes the note at `:501`. If publication is refused or the process stops between them, a later `perform` may promote that draft through the existing draft path (`:288-305`). That path re-runs schema and `verify` validation and makes no model call. This is existing, validator-gated product behaviour and is not changed here.
2. **Reused attempt numbers.** An attempt number can be reused after an unpublished request. The order-local sequence counts published notes only. A request that was registered but never noted leaves its number free, and the next call takes it under a different `request_id`. A stale IN_FLIGHT activity is overwritten by the next activity save, as today.
3. **Pre-registration refusals** keep their existing activity record and execution-evidence row. They write no note.

**Amended by C2a.4 contract revision 3:** receipt attribution below is withdrawn, and the per-request note outcomes are those of C2a.4 §5; the arm-effect column still applies to the arm slice. The accounting rule that C2a.4 must implement is fixed here. It uses the per-request `note outcome` field of the existing arm request projection, plus the typed arm outcome `ELIGIBLE|INCOMPLETE|INVALID`. Let `R` be a registered request of the arm, with registration `(scope, registration_sha256)`, and let `notes(R)` be the notes in the prepared order's task directories that carry `request_id == R`.

| Condition | Note outcome | Arm effect |
| --- | --- | --- |
| `notes(R)` has exactly one note, with equal `native_registration_sha256`, `native_job_id == scope.job_id`, `protected_visit == scope.visit` and `key == scope.task_key` | `NOTED` | none |
| `notes(R)` is empty | `ABSENT` | `INCOMPLETE`, reason `NOTE_ABSENT`. Ledger cost is still counted |
| `notes(R)` has two or more notes, or one note whose identity fields differ from the registration | `CONFLICTING` | `INVALID`, reason `NOTE_CONFLICT` |

An `ABSENT` request makes the whole arm `INCOMPLETE`, as the C2a.3b introduction requires. This is intended: an arm interrupted mid-call is not credited and is rerun as a new declared repetition. WAITING_FOR_GATEWAY and refused calls do write notes, so only a stopped process or a refused publication produces `ABSENT`.

Receipt attribution uses `receipt_sha256`. A task receipt of the order is attributed to the unique experimental note whose `result == "VALID"` and whose `receipt_sha256` equals the receipt's seal.
- If no note matches, the receipt is unattributed and the arm is `INCOMPLETE`, reason `RECEIPT_UNATTRIBUTED`. This covers a draft promoted after a refused or interrupted publication.
- If more than one note matches, the arm is `INVALID`, reason `RECEIPT_CONFLICT`.

A draft promoted after a stop between `:501` and `:504` matches its own published note and is attributed correctly. No outcome is ever derived from activity files, drafts or `packet` equality.

#### 5. Verification

**Unit tests (`test_swe3_task_recovery.py`)**

`last_note_attempt`:
- An empty or missing directory returns 0.
- With `k.visit-1.json`, `k.visit-3.json`, `j.visit-9.json` (another key), `k.json` (a receipt) and `.publish-x` present, it returns 3.

`save_note`:
1. **Experimental, new path.** The bytes equal `canonical_json(note) + b"\n"`. The mode is 0600, `st_nlink == 1`, and no `.publish-` file remains.
2. **Experimental replay.** The same note again leaves the bytes and the inode unchanged.
3. **Experimental collision.** A different note raises `ValueError` matching `IMMUTABLE_ARTIFACT_CHANGED`. The original bytes are unchanged, and no `.publish-` file remains.
4. **Ordinary.** Saving over an existing file replaces it, which shows the unchanged ordinary semantics.

**Batch test (`test_swe3_native_progress.py`)**

Add `test_experimental_native_author_numbers_notes_order_locally_and_keeps_its_retry_budget`, parametrized over `progress` exactly like `test_native_author_yields_at_the_batch_deadline_and_retains_its_retry_budget`. It imports `native_experiment_adapter` and `native_experiment_visit` from `forge_factory.afo`, and `digest` from `forge_factory.afo.durable`. It uses the same runner setup, the same outcome sequences and the same per-index loop, plus:
- `runner._native_entry = lambda: {}`;
- `monkeypatch.setattr(native_experiment_adapter, "prepare_sender", fake)`, where `fake(ws, key, packet, request_id, **kw)` returns the following and records `(key, request_id)`. Every call returns protected ordinal 1, which emulates a fresh registered job for each stage invocation:

  ```python
  {"scope": {"job_id": "job-fixture", "visit": 1, "request_id": request_id, "task_key": key}, "root": str(tmp_path)}
  ```

- a wrapper around `tasks.save` that records every path it is given.

It asserts:
1. **Note files and retry budget.** The note files are exactly `visit-1` to `visit-k`, where `k == len(outcomes)`. The `native_retry.remaining` sequence equals the ordinary test's expected sequence, `[2, 2, 3, 2, 1]` or `[2, 2, 1]`.
2. **Note fields.** For every note:
   - `attempt` equals its file number;
   - `native_retry["attempt"]`, if present, equals `attempt`;
   - `protected_visit == 1`;
   - `request_id` equals the recorded request for that call;
   - `native_registration_sha256` equals `digest({"schema": VISIT, "scope": fake scope})`.
3. **WAITING note.** `visits[1]["result"] == "WAITING_FOR_GATEWAY"`.
4. **No replacing writer.** No path recorded by the `tasks.save` wrapper contains `.visit-`. This shows that both experimental save sites, including WAITING_FOR_GATEWAY at `:426`, use `save_note` and not the replacing `save`.

Under revision 0 behaviour, every note would be written to `visit-1`, so assertions 1 and 2 fail.

**Signed integration (`test_grouped_native_admission.py`, mode `rework`)**

Insert the steps between `assert len(cases) == len(set(cases)) == 26, cases` and the summary `print`. They use the script's existing names:
- `perform(origin, "notes-namespaces", runner_origin=None)`, which builds `TaskRunner(origin, detail, "cpu", criteria)`;
- `registrations`;
- `ledger_row`;
- `digest`.

Use `swe3_tasks.canonical_json` for bytes and `visit.VISIT` for the visit schema. Because the script is a non-raw string literal, write a newline byte as `chr(10).encode()`, never as a backslash-n bytes literal. Let:
- `N = detail / "tasks" / "notes-namespaces"`
- `U = detail / "unverified-tasks" / "notes-namespaces"`
- `key = registrations[-1]["scope"]["task_key"]`, read after step 1.

1. **First call.**
   - `perform` returns the fixture answer.
   - `N / f"{key}.visit-1.json"` has:
     - `attempt == 1` and `protected_visit == 1`;
     - `native_job_id == job["job_id"]`;
     - `request_id == registrations[-1]["scope"]["request_id"]`;
     - `native_registration_sha256 == digest({"schema": visit.VISIT, "scope": registrations[-1]["scope"]})`;
     - `receipt_sha256` equals the `receipt_sha256` of the receipt `N / f"{key}.json"`.
   - Its bytes equal `swe3_tasks.canonical_json(json.loads(bytes)) + chr(10).encode()`.

2. **Fresh attempt over existing notes.**
   - Delete `N / f"{key}.json"` (the receipt) and `U / f"{key}.json"` (the draft), so that the same task key is attempted again with a model call.
   - Write ordinary notes `visit-2` and `visit-3` for that key with `swe3_tasks.save`, with contents `{"task": "notes-namespaces", "attempt": n}`,, and record the bytes of `visit-1` to `visit-3`.
   - Call `perform` again. Then:
     - the new registration has `visit == 2`;
     - `N / f"{key}.visit-4.json"` exists with `attempt == 4` and `protected_visit == 2`, mode 0600 and one link;
     - `visit-1` to `visit-3` are byte-identical to before.

3. **Collision.**
   - Delete the receipt and the draft again.
   - Patch `swe3_tasks.last_note_attempt = lambda directory, task_key: 0`, so the next experimental attempt is 1. Inside a `try`/`finally` that restores the original:
     - `perform` raises `ValueError` matching `IMMUTABLE_ARTIFACT_CHANGED`;
     - `visit-1` is byte-identical to before;
     - `ledger_row(registrations[-1]["scope"]["request_id"])` is non-empty, so the request was registered with its cost;
     - no file in `N` contains that `request_id`, so its outcome is unpublished.

The summary becomes `{"mode": "rework", "cases": 26, "notes": 3, "model_calls": 0}`, where `notes` counts the three steps. Update the assertion in `fixture_launch` to match.

The cross-job case required by the C2a.3b introduction is emulated inside one registered job. The protected ordinal restarts in the batch unit test and differs from the order-local attempt in the integration test. A second normal job on the same workspace is not admitted today.

**Procedure.** Use the C2a.3a qualification procedure on the committed exact revision:
- the same 8 test files;
- zero grouped skips;
- `validate_design` and SDD-1;
- trial prefix `c2a3b-`.

A fresh, independent Goldfish source review follows.

#### Revision 1 Stage 9 findings and their resolution

| Finding | Resolution |
| --- | --- |
| Integration steps 2 and 3 were promoted from the draft without a call (Blocker, both reviewers) | Steps 2 and 3 now delete `U / f"{key}.json"` as well as the receipt |
| Outcome after a collision or interruption was unspecified; draft promotion; reused numbers (Major, both) | §4 states the unchanged runtime and fixes the C2a.4 accounting rule |
| `publish_note` duplicated `durable.immutable_bytes` and was weaker: no directory fsync, staged file could leak (Major) | `save_note` uses `immutable_bytes` |
| A bare-scope digest was a second identity (Major) | `native_registration_sha256` is the registry's `registration_sha256` |
| `tools/model_log_kpis.py` classifies `attempt == 1`; its `native_visit` key collided with the new field (Major) | Field renamed to `protected_visit`. Experimental first calls over existing notes now count as retries, which is the same order-level meaning batch numbering already has. The tool is unchanged |
| The no-overwrite guarantee was broader than the code (Major) | §3 limits it to experimental writers and states the admission precondition |
| WAITING_FOR_GATEWAY site and batch retry checkpoint untested (Major) | Added the batch test in `test_swe3_native_progress.py`, including the `save`-path recorder |
| Nits: imports, tautological unit test, undefined symbols, which `tasks.md`, lock location, `expect_capture`, replay reachability, step 3 assertion, symlink and `OSError` classes, trial prefix | Exact imports given. Shared `last_note_attempt` used by `first_visit`. Script names used. `tasks.md` path named. Lock cited in `swe3_phase.main`. Replay reachability stated. Concrete step 3 assertions. Error classes stated. Prefix `c2a3b-`. `expect_capture` is unaffected because each `neg-*` task has a fresh key, so both ordinals are 1 |
| Re-audit of revision 2, Major A: a `packet` join is not unique; the outcome name and level were undefined; partial matches were not classified | VALID experimental notes carry `receipt_sha256`. §4 now uses typed note outcomes `NOTED`, `ABSENT` and `CONFLICTING`, each with its arm effect and reason |
| Re-audit Major B: a backslash-n bytes literal breaks the non-raw script string | Use `chr(10).encode()` |
| Re-audit Nits: `visit.VISIT`; note contents; the meaning of `notes`; batch test imports; patch signature; thread wording; superseded introduction tests; the C2a "visit ordinal" mapping | All are stated in revision 3 |

### C2a.3a source discovery and bounded refinement

Independent Codebase Details Goldfish at `cc4a8a64` confirmed a normal experimental-rework blocker and the two ordinal namespaces. It also clarified that currently admitted grouped orders fence ordinary retries/previous orders and that immutable original binding installation prevents simply rebinding a second normal job on the same workspace. Cross-job filename overwrite is therefore a conditional defect in numbering semantics, not a demonstrated currently admitted second-job behavior. Keep the two identities separate without weakening existing launch/group/source admission.

The precise C2a.3a source allowlist adds `factory/python/forge_factory/lrtx/structured.py` to the four named source files and existing `factory/python/tests/test_grouped_native_admission.py` plus focused deterministic native/rework tests. The original stage runner provides `native_origin=runner.ws` to the rework TaskRunner; optional argument passed only when not None (preserve uninitialized ordinary fixtures and old monkeypatch entry points). For CPU rework, check original binding presence as well as candidate presence when entering the experiment path; this catches missing copied binding before an experimental generation attempt. Ordinary jobs without experimental selection keep the original nullable registration path. Use the actual candidate for all normal RECOVERY_WORKSPACE logic. When native_visit includes verified original/candidate fields, structured.call reads the original workspace binding to construct the existing forge_execution body, and capture_sender independently revalidates original and candidate against the actual context before sending. The copied binding is never used to select or derive authority.

In prepare_sender/capture_sender use original strict `_workspace_job(origin_ws if provided else ws)`. For experimental jobs require its original protected binding bytes equal existing canonical(binding), exact original registered job workspace, and same original authoritative binding recheck. For a rework candidate call the scoped `_verify_rework_workspace(ws, original, binding, order_sha256)` inside the existing authenticated registration try (pre-registration refusal remains durable). Derive current static scope with the existing actual source/role/identity check; its original order_sha256 anchors the original rework state. When capturing, verify exact registration keys, original/candidate paths and scope, and re-run the same candidate check before original sender capture. Ordinary job remains None. Original valid experimental path unchanged.

The candidate helper uses a bounded regular-file reader under the exact canonical original detailed-design root; require each used path and its directory components canonical (no symlink), owner-controlled with no group/other writes, regular single-link file. Compare dev/inode/size/mtime_ns/ctime_ns before/after existing bounded `fault_observer.read_bytes` (MAX_BYTES) and retain exact bytes/revision including optional absent progress file; recheck them at helper return. Do not rely on candidate directory mode 0700 because normal rework creates owner-controlled descendants beneath the private original root. Never relax the existing strict original _Snapshot. Canonical decimal revision directory spelling equals `f"{positive_ordinal:05d}"` (minimum width, no artificial retry ceiling). Validate existing `rework-progress.json` seal, original order_sha256, typed history, canonical current root and baseline; the expected candidate is len(history)+1. Require previous root empty or a canonical earlier revision detailed-design, and exact copy marker source workspace/baseline. If absent, only first revision; use original independent_review stage wrapper bound to order and evidence digest, and its baseline. Compare the candidate copied 0400 durable-binding bytes with exact canonical original binding; never use the copy to authorize. The candidate path, marker, original source/parent and original/candidate binding are checked again at capture. This retains the existing original source checks and acceptance, and the trusted stage lock serializes ordinary rework work.

For C2a.3b use the simpler existing native note path as immutable original evidence. No additional outcome store is necessary. A new experimental result retains native task file attempt as the existing order-local sequence and explicit separate job ID, protected native_visit ordinal and request_id; publish the exact ordinary note bytes canonical JSON + newline without replacement under the trusted existing native stage lock (bounded exact replay, no overwrite of an existing different leaf; preserve prior notes and native_retry.attempt semantics). Nonexperimental note-save is unchanged. The later outer task-note projector reads bounded owner-controlled immutable note files from the exact order root, checks all original job/request/visit/key/packet/role/model relations, computes hash of exact original bytes, and never reconstructs a missing outcome. Prior notes without explicit new fields may be observed only when exact request-ID lookup uniquely proves the original job/visit/key/role/model/packet and legacy attempt equals protected ordinal; missing, contradictory or duplicated evidence remains incomplete or invalid as appropriate. This avoids a second note database and preserves original runtime semantics. C2a.3b still requires its own frozen exact note contract and review before implementation.

## C2a.4 — Read-only job task-note outcomes (implementation-ready slice)

### C2a.4 frozen implementation contract (revision 3)

Revision 1 (`d3c51bf6`) was held by both Stage 9 reviewers, and revision 2 (`9f85ef3d`) by the bounded re-audit. The resolution tables at the end of this section list every finding and its resolution. Under the bounded Stage 9 rule, revision 3 records those resolutions and proceeds to implementation; the independent source review is the next gate. This revision is complete and supersedes revisions 1 and 2.

**Scope.** C2a.4 adds one read-only function, `observe_job_notes`. It joins the per-request rows of a closed C2a.2 job projection (`observe_job_requests`) to the task notes of that job's prepared order, and gives every request a typed note outcome. The C2a.2 projection, its `accounting_complete` field and its tests are unchanged.

The later arm slice does the arm aggregation. It also cross-checks each note's typed refusal or transport outcome against the row's `refusal_code` and `effect`; this slice emits both, but does not compare them. Oracle, timing and handoff remain later C2a slices.

**Amendment to C2a.3b §4 (receipt attribution).** A read-only inventory of every writer under `D/tasks` and `D/unverified-tasks` (2026-12-18, at `06554edb`) found receipts in native experimental orders that legitimately have no matching VALID note:

- inspection subsets derived by `swe3_review.inspected_subset` (`swe3_review.py:164-177`), under `tasks/<task>-resolved|retained|<check>/`;
- combined specification receipts from `swe3_design.spec_operation` (`swe3_design.py:4419-4428`), under `tasks/spec-<op>/`;
- current-run drafts that `_perform` promotes without a new call (`swe3_tasks.py:302-319`) when a draft saved by an earlier call now passes verification. The note of that earlier call reads `REVISE`;
- when the staged `detailed_design` stage runs with draft recovery, contract-identifier recovery by `swe3_design.recover_contract_identifiers` (`swe3_design.py:1306-1337`).

Writers that copy receipts from a previous order (`swe3_tasks.py:295-296`, `swe3_checkpoint_import.py:263`, `swe3_phase.py:54,212`) are unreachable here, because `grouped_native_source.py:133-136` requires `order["previous"] is None`.

The C2a.3b receipt-attribution paragraph, with its `RECEIPT_UNATTRIBUTED` and `RECEIPT_CONFLICT` reasons, is therefore **withdrawn**. Receipts are not visit evidence. Arm acceptance comes only from the verified native handoff and the oracle. The VALID note's `receipt_sha256` is reported for diagnosis only. The C2a.3b note-outcome rule is replaced by the exact rules of §5.

**Measured production tree** (TIM order `WO-F014-SWE3-TIMM-20261211-24`, 2026-12-18 20:35Z):
- `D`, `D/tasks` and all 4102 task directories are mode 2700, owned by the service user;
- all 5651 files are mode 0600 with one link;
- the only entries are `<key>.json` and `<key>.visit-<n>.json`.

**File boundary.** Modify exactly:
- `factory/python/forge_factory/afo/native_experiment_accounting.py`
- `factory/python/tests/test_native_experiment_accounting.py`
- this document
- `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/tasks.md` (status only)
- new evidence files under `evidence/egm-hierarchical-mape-k/r3-native/c2a4-stage9/`

#### 1. API

Add to `native_experiment_accounting.py`:

```python
NOTES_SCHEMA = "forge-c/native-experiment-job-notes/1"
NOTE_NAME = re.compile(r"([0-9a-f]{64})\.visit-([1-9][0-9]{0,9})\.json")
NOTE_RESULTS = ("VALID", "REVISE", "WAITING_FOR_GATEWAY")
EXPERIMENTAL_NOTE_FIELDS = ("request_id", "native_job_id", "protected_visit", "native_registration_sha256")
PRODUCT_JOB = re.compile(r"afo-product-[a-f0-9]{24}")
NOTE_ENTRY_LIMIT = 200000
NOTE_BYTE_LIMIT = 256 * 1024 * 1024


def observe_job_notes(root: Path, work_order: str, projection: dict, *, max_entries: int = NOTE_ENTRY_LIMIT,
                      max_bytes: int = NOTE_BYTE_LIMIT, timeout_s: float = 120) -> dict:
```

The function reads files only. It writes nothing, opens no database, and makes no model or network call.
- It calls `native_experiment_adapter._rework_dir` and `fault_observer.read_bytes` through their module attributes, imported locally with `from . import fault_observer, native_experiment_adapter`. Tests monkeypatch those attributes.
- `strict_json` keeps its existing by-name import.
- `_revision` is imported locally from `.private_prepared_launch`.
- "Owner-owned" means `st_uid == os.getuid()`.

#### 2. Input checks

Every failed check is INVALID unless stated otherwise.

- `root` is an absolute `Path` with `os.path.realpath(root) == str(root)`.
- `projection` is a dict with `projection["schema"] == SCHEMA`, and `PRODUCT_JOB.fullmatch(projection["job_id"])` holds.
- `projection["closure"] == "CLOSED"`. If it is not, raise **INCOMPLETE**: notes of a live job cannot be final.
- `work_order` is a `str` with `work_order == Path(work_order).name`, `work_order not in ("", ".", "..")`, and `order_id_for("line-local", work_order) == projection["order_id"]`.
- `max_entries` is an `int` (not `bool`) with `1 <= max_entries <= NOTE_ENTRY_LIMIT`.
- `max_bytes` is an `int` (not `bool`) with `1 <= max_bytes <= NOTE_BYTE_LIMIT`.
- `timeout_s` is an `int` or `float` (not `bool`), finite, with `0 < timeout_s <= 120`.

Set `deadline = time.monotonic() + timeout_s`.

#### 3. Bounded enumeration

Let `D = root / "state/workorders" / work_order / "detailed-design"` and `T = D / "tasks"`. Every directory listing uses `os.scandir`.

**Counting.** Each entry yielded by a first-pass listing adds 1 to `entries`, including the task directories in `T`. Exceeding `max_entries` raises **BOUND**. The §6 re-listing is not counted, and the output `entries` is the first-pass count.

**Deadline.** Before every listing and every file read, `time.monotonic() > deadline` raises **BOUND**.

**List before read.** Every directory is listed completely before any entry in it is read. The `.publish-` check covers the whole listing of a task directory before any of its notes is read.

1. **No tree.** If `os.path.lexists(T)` is false, no notes exist.
2. **Tree present.**
   - Require `os.path.realpath(D) == str(D)`, then pass `D` and `T` through `_rework_dir`. That check requires an owner-owned directory, not a symlink, with no group or other write; a setgid bit is accepted.
   - Each entry of `T` must be a task directory that passes `_rework_dir`. Any other entry is INVALID.
   - Record the `_revision` of each checked directory.
3. **Entries of a task directory `T/<task>`.**
   - If any name in the complete listing begins with `.publish-`, raise **INCOMPLETE** before reading. An immutable publication is in progress or was interrupted, the same rule as C2a.1. Such a publication also leaves its note with two links, so the INCOMPLETE takes precedence over the static one-link check in §4.
   - A name matching `NOTE_NAME` is read as a note (§4).
   - Every other name is counted and never read: receipts `<key>.json`, `<key>.partition.json` markers, and `tmp*` staging files of the replacing `save`.

#### 4. Reading and classifying a note

**Reading `p = T/<task>/<n>`:**
- Take `before = os.lstat(p)`. It must be a regular file, owner-owned, with one link, no group or other write, and `st_size <= LIMIT`; otherwise INVALID.
- `before.st_size` is added to the byte total. Exceeding `max_bytes` raises **BOUND**, before the file is read.
- Read `raw = fault_observer.read_bytes(p, LIMIT)`. A `Refused` or `OSError` from that call, or `_revision(os.lstat(p)) != _revision(before)` afterwards, means the file changed during the read: **INCOMPLETE**.
- `v = strict_json(raw, LIMIT)`. A parse failure is INVALID.

**Classifying `v`.** Let `n` match `NOTE_NAME` with groups `(key, attempt)`.
- `v` must be a dict with `v["task"] == <task>`, `v["key"] == key` and `type(v["attempt"]) is int and v["attempt"] == int(attempt)`; otherwise INVALID.
- If none of `EXPERIMENTAL_NOTE_FIELDS` is present, the note is an **ordinary note** and is **INVALID**. A grouped experimental order registers every CPU call through `prepare_sender` (C2a.3b §3), so an ordinary note there is a model call outside the experiment accounting.
- If only some of `EXPERIMENTAL_NOTE_FIELDS` are present, the note is INVALID. This covers a pre-C2a.3b experimental note; historical formats are not reinterpreted.
- An **experimental note** has all four fields, and must also satisfy every condition below; otherwise it is INVALID:
  - `request_id` matches `provenance.ID_PATTERNS["request_id"]`;
  - `PRODUCT_JOB.fullmatch(native_job_id)` holds;
  - `protected_visit` is an `int` with `1 <= protected_visit <= visit.MAX_VISIT`;
  - `native_registration_sha256` and `packet` are 64-hex;
  - `role` and `model` are `str`;
  - `result` is in `NOTE_RESULTS`;
  - `receipt_sha256` is present exactly when `result == "VALID"`, and is then 64-hex.
- Two experimental notes with the same `request_id` anywhere under `T` are **CONFLICTING**, so INVALID.

#### 5. Join and note outcomes

Let `rows = projection["requests"]`, and let `note(R)` be the unique experimental note under `T` whose `request_id == R`, selected by `request_id` alone, whatever its `native_job_id`.

A row is **refused before sending** when it is either of these:
- `row["visit"] is None`: a pre-registration refusal;
- `row["refusal_code"] is not None and row["sender_receipt_sha256"] is None`: a registration that `visit.register` published and then refused. C2a.2 accepts that pairing, and no sender pin can exist (`native_experiment_accounting.py:567-571`). A `REQUEST_REFUSAL` row always carries a sender pin, so it is not in this class.

For each row:
1. **Refused before sending.** `note(R)` must not exist; if it does, the result is INVALID. `note_outcome` is `None`.
2. **Otherwise, no note.** `note_outcome = "ABSENT"`.
3. **Otherwise, a note exists.** It must satisfy all of the following:
   - `native_job_id == projection["job_id"]`;
   - `protected_visit == row["visit"]`;
   - `key == row["task_key"]`;
   - `native_registration_sha256 == row["registration_sha256"]`;
   - `role == row["role"]`;
   - `model == row["model"]`;
   - `packet == row["packet_sha256"]`.

   If it does, `note_outcome = "NOTED"`. If not, the note is **CONFLICTING**, so INVALID.

**Unmatched notes.** An experimental note whose `request_id` matches no row:
- is INVALID if its `native_job_id == projection["job_id"]`. The projection is closed, so the job registered no such request;
- otherwise belongs to another attempt of the same order. It is listed in `other_job_notes` (§7), for the arm slice to verify against that job's own projection.

#### 6. Re-observation and errors

After the join:
- If `T` was absent, it must still be absent (`os.path.lexists(T)` is false).
- Otherwise:
  - every directory is listed again, and the sorted names must be identical;
  - each directory's `_revision(os.lstat(dir))` must equal its recorded revision;
  - each read note's `_revision(os.lstat(p))` must equal its read revision.

Any difference raises **INCOMPLETE**.

The function wraps its body. Errors map in this order:
1. A `Refused` with code `INVALID`, `INCOMPLETE` or `BOUND` passes through as `Refused(code)`.
2. Any other `Refused` becomes `INVALID`. `Refused` is a `ValueError`, so this clause precedes the generic one.
3. `FileNotFoundError` becomes `INCOMPLETE`.
4. `OSError`, `ValueError`, `KeyError`, `TypeError`, `AttributeError`, `RecursionError` and `OverflowError` become `INVALID`.

The C2a.3b reason names, and the INVALID causes named above, describe the cases. As in C2a.2, the function exposes only the fixed `Refused` code.

**Arm effects.** The C2a.3b §4 arm-effect column still applies, to the later arm slice:
- an `ABSENT` request makes the arm INCOMPLETE (`NOTE_ABSENT`), and its ledger cost is still counted;
- a CONFLICTING note makes the arm INVALID.

**For the deferred cross-check.** Some notes legitimately carry a `refusal_code` while their row's `refusal_code` is `None`, so the arm slice must not treat these as mismatches:
- capture-refusal notes;
- WAITING_FOR_GATEWAY notes, which carry `admission_wait_timeout`.

The reason is that a row takes its `refusal_code` only from pre-registration and `REQUEST_REFUSAL` events.

#### 7. Output

```python
{"schema": NOTES_SCHEMA, "job_id": projection["job_id"], "order_id": projection["order_id"],
 "work_order": work_order, "projection_sha256": digest(projection), "entries": <int>, "note_bytes": <int>,
 "notes": [{"request_id": R, "note_outcome": "NOTED" | "ABSENT" | None,
            "note_path": <str path relative to D> | None, "note_sha256": <sha256 of the raw bytes> | None,
            "result": v["result"] | None, "receipt_sha256": v.get("receipt_sha256"),
            "refusal_code": v.get("refusal_code"), "transport_failure": v.get("transport_failure")}
           for each row, in row order],
 "other_job_notes": [{"native_job_id": J, "request_ids": <sorted list>} for each J, sorted by J],
 "notes_complete": <every row that is not refused before sending is NOTED>}
```

Fields that come from a note are `None` when there is no note. No note body, issue text, model text or prompt is copied.

#### 8. Verification (`tests/test_native_experiment_accounting.py`)

**Helper.** Add `_note(f, request, *, task="fixture-task", attempt=1, name_attempt=None, drop=(), **changes)`:
1. Let `scope = visit.lookup(f.directory, request)`. Build the note `_perform` writes:
   ```python
   {"task": task, "role": scope["role"], "model": scope["model_id"], "attempt": attempt, "at": utc_now(),
    "key": scope["task_key"], "packet": scope["packet_sha256"], "result": "VALID", "request_id": request,
    "native_job_id": scope["job_id"], "protected_visit": scope["visit"],
    "native_registration_sha256": digest({"schema": visit.VISIT, "scope": scope}), "receipt_sha256": digest("receipt")}
   ```
2. Apply `changes`, then remove every key in `drop`.
3. Create the directory with `private_dir(f.root, f"state/workorders/{f.arm['work_order']}/detailed-design/tasks/{task}")`. This makes every level 0700 regardless of umask.
4. Write `<dir>/{note['key']}.visit-{name_attempt or attempt}.json` with `swe3_tasks.save_note(path, note, True)`, and return the path.

**Notes for unregistered request ids.** `request` names a registered *donor* request. Its scope supplies the note's fields, and `changes` may override `request_id` and `native_job_id`. A note for an unregistered, pre-refused or other-job request id is written as `_note(f, donor, task=<distinct task>, request_id=X[, native_job_id=J])`. The distinct task gives a distinct path, because the same key and attempt in one directory would collide in `immutable_bytes`.

**Registered refusal rows.** `_scope(f, index, role="author")` returns the scope dict that `_request` builds, unregistered. It is a factored copy of that code: `_request` keeps its own text and is not changed.
- **Registered pre-refusal:** `visit.register(f.directory, scope)` plus `_event(f, accounting.PRE_REFUSAL + request, {"request_id", "task_key", "packet_sha256", "role", "model": scope["model_id"], "code": "FIXTURE_REFUSAL", "state": "REFUSED_BEFORE_REGISTRATION", "provider_called": False})`.
- **Capture refusal:** `visit.register(f.directory, scope)` alone. There is no capture, event or ledger row.

`_notes(f, projection=None, **kw)` calls `observe_job_notes(f.root, f.arm["work_order"], projection or _observe(f), **kw)`. The fixture projection is closed by default (`job_fixture` inserts both proofs). Test 1 asserts `projection["closure"] == "CLOSED"`.

**Tests.** Each INVALID case first shows that the unchanged baseline observes without error. A baseline row is `NOTED`, or `None` for refused-before-sending rows.
1. **Outcomes.**
   - These requests are `NOTED`:
     - a measured request with a VALID note;
     - an unmeasured request with a `REVISE` note (`drop=("receipt_sha256",)`, `result="REVISE"`);
     - a request with a `WAITING_FOR_GATEWAY` note, also without `receipt_sha256`.
   - A registered request without a note is `ABSENT`.
   - A pre-registration refusal gives `None`.
   - A registered pre-refusal gives `None`.
   - A `REQUEST_REFUSAL` row (`_request(f, i, kind="refused")`) is `ABSENT`, then `NOTED` once its note is added.
   - A capture-refusal row is `ABSENT`, then `NOTED` once its note is added.

   Together these three cases distinguish the classification from the three single-condition variants: `visit is None` alone, `refusal_code is not None` alone, and `sender_receipt_sha256 is None` alone.
   - `notes_complete` is false. After the missing note is added, it is true.
   - An empty projection with no tree gives `notes == []` and `notes_complete` true.
2. **Ignored files.** A receipt `<key>.json`, a partition marker `<key>.partition.json` and a `tmpX` file are counted in `entries` and never read: `fault_observer.read_bytes` is patched to record paths.
3. **Another job's note** carries a request id that is not in the projection. It appears in `other_job_notes` with its job id and does not affect `notes_complete`.
4. **INVALID**, each case in isolation:
   - two notes carrying one request id;
   - another job's `native_job_id` on this job's request id;
   - a mismatch in each of `protected_visit`, `key`, `native_registration_sha256`, `role`, `model` and `packet` (parametrized; for `key`, the file name follows the changed key);
   - a note for a pre-registration refusal;
   - a note for a registered pre-refusal;
   - a second hard link to a note, placed outside `T` (`f.root / "extra-link"`), with no `.publish-` entry;
   - a this-job note for an unregistered request id;
   - a note missing one experimental field (parametrized over the four with `drop`);
   - an ordinary note (all four dropped);
   - a VALID note without `receipt_sha256`;
   - a REVISE note with `receipt_sha256`;
   - a note whose `attempt` disagrees with its name (`name_attempt=2`);
   - a regular file directly under `T`;
   - a group-writable task directory;
   - a note replaced by a symlink to an identical file.
5. **BOUND:**
   - `max_entries` set to the measured `entries` minus one;
   - `max_bytes` set to the notes' total size minus one;
   - an expired deadline, with a notes tree present. Patch `accounting.time.monotonic` after `_observe(f)`. Its first call returns `start` and every later call returns `start + 121`.
6. **INCOMPLETE:**
   - a `.publish-X` file in a task directory;
   - a second hard link to a note named `.publish-X` in the note's own directory, which is a staging leftover;
   - a file `"0" * 64 + ".json"`, content `{}`, mode 0600, written into the already-listed task directory by a patched `fault_observer.read_bytes` on its first call. It is not a note, so only the §6 re-listing can detect it;
   - a projection whose `closure` is not `CLOSED`.
7. **Input errors** give INVALID:
   - a `work_order` that does not match the projection's `order_id`;
   - a projection with another `schema`;
   - `max_entries=True`;
   - a relative `root`.

**Procedure.** Use the C2a.3a qualification procedure, trial prefix `c2a4-`:
- the same 8 test files; `test_native_experiment_accounting.py` is one of them;
- zero grouped skips;
- `validate_design` and SDD-1.

A fresh, independent Goldfish source review follows.

#### Revision 1 Stage 9 findings and their resolution

| Finding | Resolution |
| --- | --- |
| Other-job notes were dropped before the join, so the `native_job_id` check could never fail; this contradicted C2a.3b §4 (Blocker, both reviewers) | `note(R)` is selected by `request_id` alone. A job mismatch is CONFLICTING. Only unmatched request ids go to `other_job_notes` |
| The `_note` helper could not drop fields, mismatch the attempt or avoid an umask-dependent mode (readiness Majors 1 and 4) | `drop`, `name_attempt`, and every level created by `private_dir` |
| A live projection raced with new notes (Major, both) | `closure == "CLOSED"` is required; otherwise INCOMPLETE |
| A registered request with a pre-registration refusal could never be noted (Major, both) | Classified as refused before sending; `note_outcome` is `None` |
| Publication and concurrency transients were treated as INVALID (codebase Major) | `.publish-*`, a second link, and changes during a read are INCOMPLETE. A pre-read `lstat` classifies static violations as INVALID |
| Ordinary notes could hide unregistered model calls (codebase Major) | Ordinary notes are INVALID in experimental orders |
| An `other_job_notes` count alone cannot be verified (codebase Major) | The output lists job ids with their request ids; the job id pattern is required |
| No typed-refusal cross-check (codebase Major) | Deferred explicitly to the arm slice; the note's `refusal_code` and `transport_failure` are emitted |
| Nits: error-mapping order, reason visibility, patch targets, `scandir` counting and caps, `bool` inputs, size checked before read, drafts are not in `T`, previous-order fence, draft-promotion condition, root checks, re-observation of absence and directory revisions, missing test cases, ordinary-note `key` | All are stated in this revision |

#### Revision 2 bounded re-audit findings and their resolution

| Finding | Resolution |
| --- | --- |
| A second hard link was both INVALID (§4) and INCOMPLETE (test 6), and the result depended on `scandir` order (Blocker) | Each directory is listed completely before any read, and a `.publish-` entry gives INCOMPLETE first. A second link without a `.publish-` entry is INVALID. Both tests give exact paths |
| The injection test was nondeterministic (Major) | List-before-read, and the injected entry is a non-note receipt-shaped file that only re-observation detects |
| The helper could not build notes for unregistered ids (Major) | Donor construction through `changes`, with a distinct task |
| No tests distinguished the refused-before-sending classification (Major) | Registered pre-refusal, `REQUEST_REFUSAL` and capture-refusal rows, plus a note on a registered pre-refusal |
| Nits: closure assertion, re-listing count, imports and owner wording, deadline test details, arm-slice refusal-code note, C2a.3b §4 amendment marker and arm effects | All stated. C2a.3b §4 carries an amendment marker |

## C2a.5a — Sealed historical authority at native binding (implementation-ready slice)

### C2a.5a frozen implementation contract (revision 3)

Both Stage 9 reviewers held revision 1 (`8d146d47`), and the bounded re-audit held revision 2 (`50b31dc1`). The resolution tables at the end of this section list every finding. Under the bounded Stage 9 rule, revision 3 records those resolutions and proceeds to implementation; the independent source review is the next gate. This revision is complete and supersedes revisions 1 and 2.

**Problem.** A read-only discovery of the native experiment route (2026-12-18, at `c1220953`) found that the signed authority verified at use is never retained.
- **What is verified at use.** On this route, `bind_native` and the functions it calls verify the signed grants at the current time against live config:
  - `policy.load` → `authz.find` (`policy.py:118`);
  - `local_agent.authorized` and `authorized_job` → `authority.decide` → `authz.find` (`authority.py:73`);
  - `line_recovery_control.signed_control_grant`;
  - `native_experiment_manifest.select_control` → `_grant`;
  - `product_role_trial.authorized`;
  - `line_recovery.bind_inputs` → `line_orders.verify_grant` and `Grant.permit`.
- **What is mutable.** That config is all mutable: the grant JSON and signature files, the allowed-signers files, `revoked.txt`, and the AFO and Line policy files. Grants can be re-signed under the same id, and `revoked.txt` has no timestamps.
- **What is recorded.** None of these functions writes a receipt.
  - The product job records the AFO policy SHA and grant-carrying references.
  - The mission records the control authorization id.
  - The order row records the Line policy SHA and the Line grant id.

A read-only historical observer therefore has nothing original to verify, and every real arm would stay INCOMPLETE. C2a.5a seals the exact signed bytes once, at use. C2a.5b will verify them offline.

**Second defect.** `line_orders._admit` writes the **Line** policy SHA and the Line grant id into `afo_work_orders` (`line_orders.py:1631-1633`). C2a.2 requires `order.policy_sha256 == arm.policy_sha256`, which is the **AFO** policy SHA (`native_experiment_accounting.py:171-172`; `select_control` at `native_experiment_manifest.py:379`). Both fixtures hide this, because they admit with the AFO SHA (`test_grouped_native_admission.py:190`, `test_native_experiment_accounting.py:121-124`). A real arm admitted by the Line controller would be refused as INVALID.

**File boundary.** Modify exactly these files:
- `factory/python/forge_factory/afo/native_experiment_authority.py` (new)
- `factory/python/forge_factory/afo/line_recovery_product.py` (one new branch in `bind_native`)
- `factory/python/forge_factory/afo/native_experiment_accounting.py` (the C2a.2 order check)
- `factory/python/tests/test_native_experiment_authority.py` (new)
- `factory/python/tests/test_native_experiment_accounting.py` (one regression test)
- `factory/python/tests/test_grouped_native_admission.py` (admit with the Line SHA; assert the receipt)
- this document
- `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/tasks.md` (status only)
- new evidence under `evidence/egm-hierarchical-mape-k/r3-native/c2a5a-stage9/`

#### 1. Authority set sealed for one experimental job

**Requests.** Let `request = local_agent.request_for(order)`. This is the request `bind_native` passes to `configuration`, and it equals the one built by `bind_inputs`, `_grant` and `product_role_trial.authorized`. Let `job_request = {**request, "model": job["model"]}`, which is the request `local_agent.authorized(order, eff, job["model"])` and `authorized_job` apply to G1 (`local_agent.py:73-81`). Every check uses `action="recover_workorder"`.

**Policies:**

| Name | Source | Checks |
| --- | --- | --- |
| AFO policy | the file `policy.load` reads: `$FORGE_AFO_POLICY` or `policy.POLICY_PATH` | `sha256_bytes(canonical_json(load_yaml(path))) == eff.sha256 == arm["policy_sha256"]`; `eff.mode in ("PILOT", "ACTIVE")`; its `authorization_ref` is G1's id |
| Line policy | `line_paths["policy_path"]` | `line_orders.load_policy(path)` has no issues; `get("mode") == "PILOT"`; `get("line") == "local"`; its `authorization_ref` is G3's id; its `sha256 == order["policy_sha256"]` |

**Grants.** The expected id is checked against the record's own `authorization_id`, as `authz.find` does.

| Grant | Domain | Expected id | Verified with | Extra equalities |
| --- | --- | --- | --- | --- |
| G1 control | AFO | `control["authorization_ref"] == arm["line_control_authorization_id"]` | `authz.find(eff.mode, eff.sha256, ref=id, action, request=request)` and again with `request=job_request` | `signed_runbook_ref == "line-recovery-014:" + digest(control)`; `arm["mission"]["limits"]["deadline"] <= expires` |
| G2 manifest | AFO | `arm["manifest_authorization_id"]` | `authz.find(eff.mode, eff.sha256, ref=id, action, request=request)` | the `_grant` equalities of `native_experiment_manifest.py:320-326`: approver equals G1's; `signed_runbook_ref == "sha256:" + digest(document)`; actions ⊇ the three; the exact scope sets; deadline <= expires |
| G3 Line policy | Line | `arm["line_policy_authorization_id"] == order["authorization_id"]` | `line_orders.verify_grant(load_policy(<staged>), now=…, base=…, allowed_signers=…)` must allow with that `authorization_id`, then `.permit("recover_workorder", request)` must allow | — |
| G4 role trial, one per role in `native_experiment_manifest.ROLES` | AFO | `product_role_trial.resolve(arm["role_trials"][role])["authorization_ref"]` | `authz.find(eff.mode, eff.sha256, ref=id, action, request=request)` | `signed_runbook_ref == "qualification-product-014:" + arm["role_trials"][role]["sha256"]` |

**Bases, signers and revocation:**
- **AFO domain:** base `authz.AUTH_DIR`, allowed signers `authz.ALLOWED_SIGNERS`, revocation `authz.AUTH_DIR / "revoked.txt"`.
- **Line domain:** base `line_paths["auth_base"]`, allowed signers `line_paths["allowed_signers"]`, revocation `<Line base>/revoked.txt`.
- **`line_paths` defaults.** `line_paths` is `line_recovery._origin_paths(store, job["line_origin"])`, with the defaults of `bind_inputs`:
  - `policy_path`: `$FORGE_LINE_POLICY`, else `line_orders.POLICY_PATH`;
  - `auth_base`: `authz.AUTH_DIR`;
  - `allowed_signers`: `authz.ALLOWED_SIGNERS`.

**Not sealed here.** These inputs are digest-bound elsewhere or checked by C2a.5b:
- the Line campaign approval, a git commit pinned in the order spec;
- the control document, pinned by `line_role_authority_ref`;
- the role-trial documents, which are content-addressed.

**Refused route.** An owner-development grant (`owner-development-*`), or a development-mode AFO policy, is outside this route and is refused.

**Intended new fences.** These apply to experimental jobs only. Each makes `bind_native` refuse where today it would proceed. A refused arm records no submit intent and is rerun, never counted:
1. The current Line policy differs from the policy the order was admitted under (`order["policy_sha256"]`).
2. A grant id or `signature_ref` is not a flat name that fully matches `NAME`, or it is one of the reserved names in `RESERVED`.
3. An authority file is larger than `MAX_BYTES`.

#### 2. Module `afo/native_experiment_authority.py`

```python
SCHEMA = "forge-c/native-experiment-authority/1"
NAME = re.compile(r"[A-Za-z0-9_.:-]{1,128}")     # also not "." or "..", and not in RESERVED
RESERVED = ("policy.yaml", "allowed-signers", "revoked.txt")
MAX_BYTES = native_experiment_manifest.MAX_BYTES  # 4 MiB, the at-use grant read limit
CHANGED = "NATIVE_EXPERIMENT_AUTHORITY_CHANGED"
UNSEALED = "NATIVE_EXPERIMENT_AUTHORITY_UNSEALED"


def authority_directory(root: Path, job: dict) -> Path:
    """root/state/afo/qualification-manifests/<manifest sha>-authority/<job_id>: a sibling of the visit evidence
    directory, because visit.observe refuses unknown names in its own directory."""


def seal(root: Path, *, job: dict, order: dict, control: dict, eff, document: dict, case: dict, name: str,
         line_paths: dict, captured: dict) -> dict:
    """Read the live authority bytes, verify private staged copies, publish them and the receipt."""


def verify_staged(directory: Path, inputs: dict) -> None:
    """Re-verify every rule of §1 from the files under directory/afo and directory/line only."""


def seal_job(store, job: dict, order: dict, control: dict, eff) -> dict:
    """bind_native entry: resolve the manifest arm, Line paths and clock, then call seal."""
```

`arm = case["arms"][name]` throughout.

**`seal_job`:**
- Sets `root = data_root()`.
- Loads the document with `native_experiment_manifest.load(job["native_experiment_ref"], root)`.
- Selects the single `(case, name)` whose arm satisfies `order_id_for("line-local", arm["work_order"]) == job["order_id"]`; zero or several matches is `UNSEALED`.
- Resolves `line_paths` as in §1.
- Sets `captured = {"utc": datetime.now(UTC).isoformat(), "boot_id": provider_process.boot_id()}`, using `lrtx.provider_process.boot_id`.
- Calls `seal`.

**`seal`.** Every refusal carries a fixed detail string, named below in brackets, so that tests can assert which rule fired.

1. **Read the live bytes once.** Read each policy, grant record, signature and allowed-signers file of §1, following symlinks. This is at least as permissive as the at-use readers; G1 and G2 are read at use with `O_NOFOLLOW`.
   - `os.open(path, os.O_RDONLY)`; `fstat` must show a regular file of at most `MAX_BYTES`; then read it.
   - A missing file is `[MISSING:<domain>/<name>]`, and any other bad file is `[UNREADABLE:<domain>/<name>]`.
   - `revoked.txt` is absent exactly when `not Path(path).is_file()`, the rule of `authz.revoked_ids`.

   **Read order and ids.** Files are read in this order, and every expected id is checked before its grant file is read:
   1. The AFO policy. Its `authorization_ref` must equal `control["authorization_ref"]`, which must equal `arm["line_control_authorization_id"]`; otherwise `[ID:control]`.
   2. The Line policy. Its `authorization_ref` must equal `arm["line_policy_authorization_id"]`, which must equal `order["authorization_id"]`; otherwise `[ID:line_policy]`. The G3 file is `<Line base>/<that id>.json`.
   3. Then G1, G2, G4 (in `ROLES` order) and G3. Each grant is followed by its signature, then each domain's allowed signers and `revoked.txt`.

   **Grants and names:**
   - Grants are parsed with `strict_json(raw, MAX_BYTES)` and must be dicts; otherwise `[UNREADABLE:<domain>/<name>]`.
   - A grant id or `signature_ref` for which `NAME.fullmatch` fails, or which is `"."` or `".."`, is `[NAME_INVALID]`.
   - A name in `RESERVED` is `[NAME_RESERVED]`.
   - Two equal file names in one domain are `[NAME_COLLISION]`.

   Build the candidate receipt (§2, step 4) from these bytes.
2. **Re-binding.** If `<authority_directory>/authority.json` exists:
   - Compare the candidate with the stored receipt, both without `captured`. Any difference is `CHANGED`.
   - Otherwise, return the stored receipt.

   This happens before any verification or write. A changed live policy or a re-signed grant is therefore always `CHANGED`.
3. **Stage and verify.**
   - Create `<manifest sha>-authority` with `private_subdirectory(root, <qualification-manifests directory>, "<sha>-authority")`. Then create a fresh staging directory `.stage-<job_id>-<secrets.token_hex(8)>`, and its `afo/` and `line/` subdirectories, with `private_subdirectory`, one level at a time. All are mode 0700.
   - Write each byte string there with `os.open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o400)`, a full write and `fsync`, under these names: `policy.yaml`, `allowed-signers`, `revoked.txt` (only when present), `<id>.json`, and `<signature_ref>`.
   - Call `verify_staged(staging, inputs)`. A failure removes the staging directory and is `UNSEALED` with `[AUTH:<grant>:<code>]` or `[POLICY:<afo|line>]`.

   A refused seal therefore leaves no published file.
4. **Publish.** Create `authority_directory(root, job)` and its `afo` and `line` subdirectories with `native_experiment_runtime.private_subdirectory`.
   - Publish each staged byte string with `durable.immutable_bytes(<final>/<domain>/<name>, raw, 0o400)`. An `IMMUTABLE_ARTIFACT_CHANGED` refusal becomes `CHANGED`.
   - Last, publish the receipt with `durable.immutable_json(<final>/authority.json, receipt)`, then remove the staging directory:
     ```python
     {"schema": SCHEMA, "job_id": job["job_id"], "order_id": job["order_id"],
      "manifest_sha256": job["native_experiment_ref"]["sha256"], "case_id": case["case_id"],
      "repeat": case["repeat"], "arm": name, "work_order": arm["work_order"],
      "afo_policy_sha256": eff.sha256, "afo_mode": eff.mode, "line_policy_sha256": order["policy_sha256"],
      "line_authorization_id": order["authorization_id"], "control_sha256": digest(control),
      "document_sha256": digest(document), "request": request, "job_model": job["model"],
      "grants": {"control": {"authorization_id": G1, "domain": "afo", "record": "afo/<G1>.json",
                              "signature": "afo/<G1 signature_ref>"},
                 "manifest": {...G2, "afo"...}, "line_policy": {...G3, "line"...}, "role_trial:<role>": {...G4, "afo"...}},
      "files": {"afo/<name>": sha256, ..., "line/<name>": sha256, ...},
      "revocation_absent": sorted(<"afo"/"line" where revoked.txt was absent>),
      "captured": captured}
     ```
   - **Crash recovery.** A crash before the receipt leaves final files without a receipt. A crash in step 3 leaves a `.stage-*` directory, which is never read and never removed automatically.
     - **Normal recovery.** `_native_prepare_claim` (`line_recovery_product.py:746`) already prevents a second `bind_native` for the same job, so the job is not re-bound and its arm is rerun.
     - **Re-bind without the claim.** If a later `seal` for the same job does run, it repeats steps 1, 3 and 4. Identical live bytes replay; changed live bytes give `CHANGED`.
5. **`verify_staged(directory, inputs)`.** `inputs` is a dict with exactly the keys below; nothing is read from `state_dir()` or live config. The equality `control["authorization_ref"] == arm id` is checked in `seal`, step 1.
   - `request` and `job_request`;
   - `afo_sha256` and `afo_mode`;
   - `control_sha256` and `document_sha256`;
   - `control_id`, `manifest_id`, `line_id` and `role_trial_ids` (`{role: id}`);
   - `role_trial_sha256` (`{role: sha}`);
   - `deadline`;
   - `work_order`, `driver_class` and `models` (the exact G2 scope model set);
   - `order_policy_sha256` and `order_authorization_id`;
   - `captured_utc`.

   The same values, listed by their sources:
   - `request` and `job_request`;
   - `eff.sha256` and `eff.mode`;
   - `digest(control)` and `digest(document)`;
   - the arm's `line_control_authorization_id`, `manifest_authorization_id`, `line_policy_authorization_id`, mission deadline, and role-trial SHAs;
   - the G4 ids from `resolve`;
   - the work order and driver class, and the expected models;
   - `order["policy_sha256"]` and `order["authorization_id"]`;
   - `captured["utc"]`.

   It applies every rule of §1, with these sources:
   - **AFO grants:** `authz.find(..., base=directory/"afo", allowed_signers=directory/"afo/allowed-signers", now=<captured utc>)`, with the revocation list read by `authz` itself from `base/"revoked.txt"`.
   - **Grant records:** read from the staged `<id>.json` for the extra equalities.
   - **Line grant:** `line_orders.verify_grant(line_orders.load_policy(directory/"line/policy.yaml"), now=<captured utc>.timestamp(), base=directory/"line", allowed_signers=directory/"line/allowed-signers")` and `.permit`.
   - **AFO policy SHA:** recomputed with `common.load_yaml` on the staged `policy.yaml`.

**Evaluation order and detail codes in `verify_staged`.** The first failure wins:

| Order | Check | Detail |
| --- | --- | --- |
| 1 | AFO policy SHA, or mode not PILOT/ACTIVE | `[POLICY:afo]` |
| 2 | Line policy issues, mode, `line`, or SHA versus `order_policy_sha256` | `[POLICY:line]` |
| 3 | G1: `authz.find` with `request`, then with `job_request` | `[AUTH:control:<authz code>]` |
| 3 | G1 runbook | `[AUTH:control:RUNBOOK]` |
| 3 | G1 deadline > expiry | `[AUTH:control:DEADLINE]` |
| 4 | G2: `authz.find` | `[AUTH:manifest:<authz code>]` |
| 4 | G2 approver | `[AUTH:manifest:APPROVER]` |
| 4 | G2 runbook | `[AUTH:manifest:RUNBOOK]` |
| 4 | G2 actions | `[AUTH:manifest:ACTIONS]` |
| 4 | G2 scope | `[AUTH:manifest:SCOPE]` |
| 4 | G2 deadline | `[AUTH:manifest:DEADLINE]` |
| 5 | G4, per role in `ROLES` order: `authz.find` | `[AUTH:role_trial:<role>:<authz code>]` |
| 5 | G4 runbook | `[AUTH:role_trial:<role>:RUNBOOK]` |
| 6 | G3: `verify_grant` not allowed | `[AUTH:line_policy:<grant code>]` |
| 6 | G3 `authorization_id` differs from `line_id` | `[AUTH:line_policy:LINE_ID_MISMATCH]` |
| 6 | G3 `permit` not allowed | `[AUTH:line_policy:<permit code>]` |

Read-step details are `[MISSING:…]`, `[UNREADABLE:…]`, `[NAME_INVALID]`, `[NAME_RESERVED]`, `[NAME_COLLISION]`, `[ID:control]` and `[ID:line_policy]`.

**Error mapping:**
- `Refused(CHANGED)` passes through unchanged.
- Every other failure becomes `Refused(UNSEALED, detail)`. That covers every other `Refused`, and every `OSError`, `ValueError`, `KeyError`, `TypeError`, `AttributeError`, `subprocess.SubprocessError` or `yaml.YAMLError`. A failure without a named detail uses `[ERROR:<exception class>]`.

**Side effects.** Writes happen only under `<manifest sha>-authority/`. There are no database, network or model calls. `ssh-keygen -Y verify` reads the staged files.

#### 3. Call site in `line_recovery_product.bind_native`

Add a new branch after the `durable_native_header` check and immediately before `Executions(store)._save_evidence(jid, "PRODUCT_NATIVE_SUBMIT_INTENT", …)`:

```python
    if job.get("native_experiment_ref") is not None:
        from .native_experiment_authority import seal_job

        seal_job(store, job, order, control, eff)
```

A refusal propagates through the existing `before_native` hook. That hook records `PRODUCT_NATIVE_ADMISSION_REFUSAL` with the seal code (`line_recovery_product.py:786-788`), so no submit intent is recorded and no native submission happens. Ordinary product jobs are unchanged.

#### 4. C2a.2 order-policy join correction

At `native_experiment_accounting.py:171-172`, the order-row check becomes:

```python
_require(order["launch_scope"] is None and (order["request_id"], order["tenant_scope"]) == (work_order, "line-local")
         and order["authorization_id"] == arm["line_policy_authorization_id"] and _hex(order["policy_sha256"])
         and (envelope["request_id"], …unchanged…))
```

- The job's own `policy_sha256 == arm["policy_sha256"]` check at line 147 is unchanged, because that one is the AFO policy.
- C2a.5b will check that `order["policy_sha256"]` equals the sealed Line policy, through `authority.json`.
- Every other C2a.2 rule and output is unchanged.

#### 5. Verification

**`tests/test_native_experiment_authority.py` fixture:**
- Set `FORGE_DATA_ROOT=<root>` and `FORGE_STATE_DIR=<root>/state` for a private `tmp_path` root. Every directory level, including `state/afo/qualification-manifests`, is created with `private_dir`, mode 0700.
- Create an ephemeral ed25519 key with `ssh-keygen`. Write an AFO base and a separate Line base, each with its own allowed-signers file for that key.
- Monkeypatch `authz.AUTH_DIR`, `ALLOWED_SIGNERS` and `REVOKED`; set `FORGE_AFO_POLICY`.
- Write the AFO and Line policies.
- Write a control and a manifest document with one case and one arm. Write the two role-trial documents with `immutable_json` under `state/afo/product-role-trials/`.
- Sign G1–G4 with `authz.sign`.
  - G1 scope `models` includes `"cpu"` and the job model.
  - G2 scope `models` equals exactly `{"cpu", <author model>, <inspector model>}`, with the job model being the author model.
  - G1, G2 and G4 expire at `now + 45 min`. G3 expires at `now + 20 min`. The mission deadline is `now + 15 min`.
  - Success uses `captured = now`. The pattern is that of `test_grouped_native_admission.py:63-161`.
- The order is a dict shaped like a `Store.order` row:
  ```python
  {"request_id": wo, "policy_sha256": <Line SHA>, "authorization_id": G3,
   "envelope": json.dumps({"request_id": wo, "driver_class": dc, "model_profile": "cpu"})}
  ```
- The job is `{"job_id", "order_id", "native_experiment_ref", "model": <author model>, "line_origin": {"campaign_path", "policy_path", "auth_base", "allowed_signers"}}`. The campaign path need not be read by `seal`.
- `eff = policy.load()`.
- `captured` uses a fixed UTC inside the grant window.

**Tests:**
1. **Success.**
   - The receipt has exactly the §2 fields and values.
   - Every final file is mode 0400 with one link, and every final directory is mode 0700.
   - No `.stage-*` directory remains.
   - With no live `revoked.txt`, `revocation_absent == ["afo", "line"]`.
   - With a live `revoked.txt` that names another id, the list is published and its digest recorded.
2. **Replay.**
   - A second `seal` with another `captured` returns the first receipt byte-identically and writes nothing; directory listings and `mtime`s are unchanged.
   - Then re-sign G2 under the same id with an extra `service_actions` entry, which leaves its authority intact. `seal` raises `CHANGED`.
   - On a fresh fixture after the first seal, change the live Line policy's `pacing.infra_backoff_base_s` from 60 to 61. Re-sign G3 for the new SHA, and admit the order row with that SHA. `seal` raises `CHANGED`.
3. **Refusals.** Each case starts from a fresh fixture and asserts `UNSEALED` with the named detail. It also asserts that neither `authority.json`, nor any final file, nor a `.stage-*` directory exists afterwards.
   - G4 signature missing gives `[MISSING:afo/<sig>]`.
   - G2 signed by a key absent from the allowed signers gives `[AUTH:manifest:AUTH_SIGNATURE_INVALID]`.
   - G1 named in the live `revoked.txt` gives `[AUTH:control:AUTH_REVOKED]`.
   - `captured = now + 21 min`, after G3's expiry and before the others', gives `[AUTH:line_policy:AUTH_NOT_CURRENT]`.
   - G1 scope `models` without the job model gives `[AUTH:control:AUTH_OUT_OF_SCOPE]`. With the `job_request` check removed, this passes.
   - `<G2>.json` holding a valid record gives `[AUTH:manifest:AUTH_ID_MISMATCH]`. The record has a fresh id outside the set, with its own new `signature_ref` file, and is otherwise G2's content.
   - An AFO policy whose SHA is not `eff.sha256` gives `[POLICY:afo]`.
   - An order whose `policy_sha256` is not the Line SHA gives `[POLICY:line]`.
   - An order whose `authorization_id` is not G3 gives `[ID:line_policy]`.
   - G1 `signed_runbook_ref` for another control gives `[AUTH:control:RUNBOOK]`.
   - G4 `signature_ref` `"revoked.txt"`, with a live `revoked.txt` present so the read succeeds, gives `[NAME_RESERVED]`.
   - G4 `signature_ref` `"x/y.sig"`, with the file present at that relative path, gives `[NAME_INVALID]`.
   - G2 and G4 sharing one `signature_ref` gives `[NAME_COLLISION]`.
   - **Seal fails, then succeeds.** A G3 expiry refusal at `captured = now + 21 min` is followed by re-signing G3 under the same id with expiry `now + 40 min`. The second seal, at the same `captured`, succeeds, because the first left nothing.
4. **Copies alone suffice.**
   - After a successful seal, delete the live AFO and Line bases. `verify_staged(<final directory>, inputs)` passes, with `inputs` built as in step 5.
   - Then make one final signature file writable and flip one byte. `verify_staged` raises `UNSEALED` with `[AUTH:<grant>:AUTH_SIGNATURE_INVALID]`.
5. **`seal_job`.** The store is `queue.Store(state_dir() / "supervisor/line-queue.sqlite3")`, so that `_origin_paths` accepts it, and `native_experiment_manifest.load` is monkeypatched to the fixture document.
   - It selects the arm by order id and passes `captured` with the real `boot_id`.
   - A document whose arms match no order is `UNSEALED`.
6. **Call order (AST)** of `line_recovery_product.bind_native`:
   - exactly one `Call` whose function is the name `seal_job`;
   - inside an `If` whose test is `job.get("native_experiment_ref") is not None`;
   - positioned after the `If` that tests `health.get("durable_native_header")`;
   - before the only `_save_evidence` call with the argument `"PRODUCT_NATIVE_SUBMIT_INTENT"`;
   - not inside any `Try`.

**`tests/test_grouped_native_admission.py`:**
- Admit with `policy_sha256=line_pol.sha256` at line 190.
- After the `experiment=True` bind-mode subprocess succeeds, assert that `authority_directory(root, job)/authority.json` exists, with:
  - `grants[<g>]["authorization_id"]` equal to the fixture ids;
  - `line_policy_sha256 == line_pol.sha256`;
  - `afo_policy_sha256 == policy_sha`.
- This is the end-to-end behavioural proof that `bind_native` seals before submission.

**`tests/test_native_experiment_accounting.py`:**
- An order admitted with a Line SHA different from `arm["policy_sha256"]`, and with `authorization_id == arm["line_policy_authorization_id"]`, observes successfully.
- The same order with another `authorization_id` is INVALID.

**Procedure.** Use the C2a.3a qualification procedure with trial prefix `c2a5a-`:
- the same 8 files, plus `test_native_experiment_authority.py` and `test_native_experiment_manifest.py`;
- zero grouped skips;
- `validate_design` and SDD-1.

A fresh, independent Goldfish source review follows.

**Not in this slice.** C2a.5b, the read-only historical observer, covers:
- verifying `authority.json` and its copies against the C2a.2 projection;
- every request `sent_at` inside every grant's window;
- `order["policy_sha256"]` equal to the sealed Line policy;
- the campaign commit;
- the current revocation for final publication.

#### Revision 1 Stage 9 findings and their resolution

| Finding | Resolution |
| --- | --- |
| The grouped admission test drives `bind_native` and admits with the AFO SHA, so qualification would fail; the "no test drives `bind_native`" claim was false (Blocker, both) | The test enters the boundary, admits with the Line SHA, and asserts the receipt end to end. The false claim is removed and the AST test kept as an addition |
| G1 is also checked at use with `job["model"]` (codebase Major) | `job_request`: G1 verified with both requests; `job_model` recorded; a discriminating test |
| `authz.verify` skips the record-id check (both) | `authz.find` and `verify_grant`/`permit` on the staged base; an id-mismatch test |
| The fixture order cannot produce a request (both) | The order carries an `envelope` JSON string |
| Replay codes contradicted the algorithm (both) | Comparison before any verification or write; exact replay mutations |
| Files from a refused seal fence the job forever (both) | Private staging, then verification, then publication; refusal tests assert no files; a fail-then-succeed test |
| New refusals with no counterpart at use (codebase Major) | Reads follow symlinks with `is_file` absence for revocation; `NAME` admits `:`; the remaining fences are listed as intended |
| Two refusal tests were not discriminating; helper unnamed (readiness Major) | Fixed detail strings, file present so only the named rule fires, `verify_staged` named with explicit inputs |
| Inaccurate problem statement (codebase Major) | Corrected: the full at-use verifier list and what each row records |
| Nits: G2 deadline, `NAME` with `:` and dot names, `yaml.YAMLError`, `MAX_BYTES`, `seal` arguments for case and name, `seal_job` root and paths, fixture store and roots, AST branch and import, campaign, control and trial documents not sealed, `load_yaml`, `boot_id` reuse, pre-native refusal evidence | All stated in this revision |

#### Revision 2 bounded re-audit findings and their resolution

| Finding | Resolution |
| --- | --- |
| The value type of the receipt `grants` was undefined (Major) | Each value is `{authorization_id, domain, record, signature}` |
| Detail codes, check order and the G3 file name were incomplete (Major) | Read order and ids in step 1, `[ID:…]` codes, an evaluation-order and detail table, and the G3 file named by the Line policy `authorization_ref` |
| The G3 expiry test expired every grant (Major) | G3 expires at `now + 20 min`, the others at `now + 45 min`; exact `captured` values |
| Nits: ID-mismatch fixture, the Line policy key, the G2 scope wording, fixture roots and `line_origin`, staging primitives, `verify_staged` input keys, `fullmatch`, `RESERVED` as a fence, read wording, `AttributeError`, crash recovery with the prepare claim and stale staging | All stated |

## C2a.5b — Read-only historical authority observation (implementation-ready slice)

### C2a.5b frozen implementation contract (revision 3)

**Problem.** C2a.5a seals the exact signed authority that `bind_native` verified for an experimental job. It does not yet check that authority later. Without that check, three things stay unproven:
- the C2a.2 projection joins its order by the Line grant id, but nothing binds `order["policy_sha256"]` to a verified Line policy;
- nothing shows that every provider send happened while every grant was current;
- nothing shows that the Line campaign the order was bound to was the owner-approved commit.

The plan requires all three before an arm can be qualified. It also requires a check of *current* revocation before publication. That check classifies an arm as unqualified; it does not refuse the observation.

**Why a send outside a grant window is a defect.** Every send passes through `request_admission`'s `authorized()` callback (`request_admission.py:236-259`) inside `MissionLedger.start_request` (`mission_ledger.py:344-373`). For a grouped product, that callback runs `local_agent.authorized_job(order, eff, job, runtime=True)`. That path re-verifies against live config at the current time:
- G1, through `authorized` and `line_recovery_control.configuration`;
- G4, through `product_role_trial.bind` inside `line_product_context.request_job`;
- G3, through `line_recovery.valid_job` → `grouped_context` → `bind_order` → `bind_inputs` → `line_orders.verify_grant(now=time.time())` and `permit`.

These run inside `authorized()`, with `job` replaced by `request_job(job, role, model, eff)` (`request_admission.py:224-234`). So G1 is checked with the sending role's model. G4 is checked only for the sending role's own trial (`line_product_context.py:247-251` → `product_role_trial.bind`), at `request_admission.py:234`.

So a legitimate send falls inside the windows of G1, G2, G3 and **its own role's** G4. Step 6 verifies exactly that set at each role's send instants, so a sealed history outside it is INVALID, not unqualified.

**Accepted conservative gap.** `sent_at` is stamped after `authorize()` returns (`mission_ledger.py:373`). A send authorized less than one `authorize()` duration before a boundary can therefore be recorded just after the boundary, and is then INVALID. The arm is rerun; it is never counted.

**Trust assumption.** This is the same as C2a.2's. The qualification root is protected by the owner uid, and the writers to it cooperate. The observer detects:
- accidental change;
- crash leftovers;
- mismatched or partial evidence;
- concurrent change during the observation.

A process running as the owner uid could rewrite the sealed copies, the signers and the receipt consistently. That is outside this threat model, and no test claims otherwise. Verification uses the checked-out code. Qualification therefore runs the observer from the arm's own `revision`, and a code-rule change between bind and observation is a separate review event.

**Entry point.** In `afo/native_experiment_authority.py`:

```python
def observe_job_authority(reader: ReadSnapshot, root: Path, job_id: str, *, database_id: tuple[int, int]) -> dict
```

The function writes nothing. It makes no database write, file write, network call or model call, and does no repair or locking beyond the given `ReadSnapshot`. It reads, and makes subprocess calls, only as listed here:
- the queue database, through `reader`;
- the C2a.2 inputs, through `observe_job_requests`;
- the sealed directory `D`, through a `_Snapshot`;
- the manifest, through `native_experiment_manifest.load`;
- the role-trial documents, through `product_role_trial.resolve`;
- the control, through `fault_observer.bound_json`;
- the campaign git repository, through exactly four `git` calls (step 7). `cat-file --filters` runs the repository's configured filter drivers; Forge-C campaign repositories configure none, so no network call is made. A repository that configures a filter driver is outside this contract;
- `ssh-keygen -Y verify`: 7 times for the `t0` call (G1 ×2, G2, G4 ×2, G3 in `verify_grant` and in `permit`), and 6 times for each single-role call (one G4);
- the two current revocation lists (step 8).

**Files.**

| Mark | File | Change |
| --- | --- | --- |
| Modify | `forge_factory/afo/native_experiment_authority.py` | Add `_inputs` and `observe_job_authority`. `_collect` calls `_inputs` in place of its `inputs = {...}` literal, at the same position. `verify_staged(directory, inputs, *, roles=native_experiment_manifest.ROLES)` gains the `roles` keyword; G4 is checked only for `roles`, and the default leaves C2a.5a behaviour unchanged |
| Modify | `specs/.../native-experiment-accounting.md`, `specs/.../tasks.md` | This contract; HM-T06 evidence row |
| Create | `evidence/egm-hierarchical-mape-k/r3-native/c2a5b-stage9/` | Readiness and source review reports |
| Create | `tests/test_native_experiment_job_authority.py` | The tests below |
| Modify | `tests/test_native_experiment_accounting.py` | Test-only refactor: `build_job` and the `_request(..., sent_at=None)` keyword (see Fixture) |

**`_inputs` (extracted; behaviour unchanged).**
- Signature: `_inputs(*, request, job, order, eff_sha256, eff_mode, control, document, arm, trial_ids) -> dict`.
- It returns exactly the 17-key dict that `_collect` builds today, including `role_trial_ids` from `trial_ids` and `order_policy_sha256`/`order_authorization_id` from `order`. It never includes `captured_utc`, the 18th `verify_staged` input.
- `_collect` still computes `trial_ids` where it does now, before the read plan. Only the final literal becomes a call, so the refusal order does not change.
- The C2a.5a tests must pass unmodified.

**Algorithm.** The steps run in this order. The first failure wins.

0. **Roots.** Require `state_dir().resolve() == (root / "state").resolve()`, else INVALID.
1. **Projection.** Call `projection = observe_job_requests(reader, root, job_id, database_id=database_id)` with the same reader; its refusals pass through. `projection["closure"]` must be `"CLOSED"`, else INCOMPLETE.

   A job refused before its native submission has no CLOSED projection. It is therefore INCOMPLETE here, and arm aggregation handles it from C2a.2.
2. **Original rows.** Using `connection = reader.connect()` and the C2a.2 helpers `_row`, `_decode` and `_ledger`, read:
   - `job`, the decoded `afo_product_jobs` record;
   - `order`, the `afo_work_orders` row;
   - `envelope`, from `_decode(order["envelope"], sealed=False)`;
   - `ledger = _ledger(connection, job, check)`.

   Require, else INVALID:
   - `digest(job) == projection["job_sha256"]`;
   - the ledger request ids equal exactly the projection rows whose `ledger_sha256` is not `None`;
   - `digest(ledger[r]) == row["ledger_sha256"]` for each such row;
   - `(order["manifest_sha256"], order["input_manifest_ref"]) == (envelope["manifest_sha256"], envelope["input_manifest_ref"])`, as `bind_order` requires (`line_recovery.py:76-77`);
   - `order["authorization_id"] == envelope["authorization_ref"]`.

   **Sends.**
   - `sends` is the list of ledger records whose `sent_at is not None`, taken from the records themselves and not from projection labels.
   - Each `sent_at` must satisfy `_timestamp`. Each is parsed as `datetime.fromisoformat(v.replace("Z", "+00:00"))`, timezone-aware.
   - `first` is the earliest instant and `last` the latest. Ties keep the lowest request id. Each keeps its original string.
3. **Custody of `D`.** Let `D = authority_directory(root, job)` and `snapshot = _Snapshot(root)`. For each directory `X` in `(D, D/afo, D/line)`:
   - open it with `snapshot.directory(X, code=INVALID)`. That checks every component from `root`: 0700, owned by `os.getuid()`, opened with `O_NOFOLLOW`;
   - record `snapshot.directory_listings[X] = tuple(sorted(os.listdir(fd)))`.

   Then check, in order:
   1. A name starting with `.publish-` in any of the three listings is INCOMPLETE. That is a crash leftover from `immutable_bytes` or `immutable_json`.
   2. `raw = snapshot.read(D / "authority.json", limit=MAX_BYTES, mode=0o400, code=INVALID)`. Then `receipt = _decode(raw)`: canonical bytes, sealed.
   3. The listing of `D` must be exactly `("afo", "authority.json", "line")`.
   4. The listings of `D/afo` and `D/line` must equal exactly the names in the receipt's `files` keys for that domain.
   5. Every listed file is read with `snapshot.read(D / rel, limit=MAX_BYTES, mode=0o400, code=INVALID)`. Its SHA-256 must equal `receipt["files"][rel]`.

   `snapshot.read` also enforces a regular file, the owner uid, `st_nlink == 1` and `O_NOFOLLOW`. Any deviation in this step, including a missing file or directory, is INVALID.
4. **Receipt shape.** Require, else INVALID:
   - the receipt has exactly the C2a.5a §2 fields, and `schema == SCHEMA`;
   - `captured` has exactly the keys `{"utc", "boot_id"}`, and `_timestamp(captured["utc"])` holds;
   - for each domain, the domain is in `revocation_absent` if and only if `"<domain>/revoked.txt"` is not in `files`.
5. **Receipt binding.**
   - Load `document = native_experiment_manifest.load(job["native_experiment_ref"], root)`. Select `(case, name, arm)` by the one `order_id_for` match, as C2a.2 does.
   - Load `control = fault_observer.bound_json(job["line_role_authority_ref"])`. The hash is checked there; it is the same dict `bind_native` used (`line_recovery_control.py:110-133`, `line_recovery_product.py:387`).
   - `trial_ids` comes from `product_role_trial.resolve(arm["role_trials"][role])["authorization_ref"]` for each role.

   Require, else INVALID:
   - `(job_id, order_id, manifest_sha256, case_id, repeat, arm, work_order)` equal the projection and the selection;
   - `afo_policy_sha256 == arm["policy_sha256"]` and `afo_mode in ("PILOT", "ACTIVE")`;
   - `line_policy_sha256 == order["policy_sha256"]`. **This is the Line policy SHA binding deferred by C2a.2;**
   - `line_authorization_id == order["authorization_id"] == arm["line_policy_authorization_id"]`;
   - `control_sha256 == digest(control)` and `document_sha256 == digest(document)`;
   - `request == local_agent.request_for(order)` and `job_model == job["model"]`;
   - `grants` equals exactly the five C2a.5a entries for `arm` and `trial_ids`: each `record` is `<domain>/<id>.json`, and each `signature` is `<domain>/<signature_ref of that sealed record>`.

   **Signer validity options.** In both sealed `allowed-signers` files, every line that is not blank and not `#` must have one of two forms:
   - `principals keytype key [comment]`, where `keytype` starts with `ssh-`, `ecdsa-` or `sk-`;
   - the same with an options field that fully matches `namespaces="[^"]*"`.

   A line is checked with `fullmatch` against `(\S+)\s+(?:namespaces="[^"]*"\s+)?((?:ssh-|ecdsa-|sk-)\S+)\s+\S+(?:\s.*)?`. A line that does not match is INCOMPLETE if it contains `valid-after`, `valid-before` or `cert-authority`, and INVALID otherwise. `ssh-keygen -Y verify` checks `valid-after`, `valid-before` and `cert-authority` against the wall clock, not against the instant being verified (`authz.py:60-61` passes no `-Overify-time`), so such a history cannot be verified offline.
6. **Historical verification at three instants.**
   - `inputs = _inputs(request=local_agent.request_for(order), job=job, order=order, eff_sha256=receipt["afo_policy_sha256"], eff_mode=receipt["afo_mode"], control=control, document=document, arm=arm, trial_ids=trial_ids)`.
   - Let `t0 = parse(captured["utc"])`. If `sends` is non-empty, require `t0 <= first`, else INVALID: the seal precedes the submit intent, and every send follows it.
   - **Role of a send.** For each send, the projection row of its request id gives `row["role"]`, which must be `"swe3-" + R` with `R` in `ROLES` (else INVALID), and `row["model"]`, which must equal `document["roles"][R]["model"]` (else INVALID). For each role `R` with at least one send, `first_R` and `last_R` are that role's earliest and latest sends, with ties broken as above.
   - The verification calls, in order. Before each call, run `_remaining(reader)` and require `native_experiment_manifest._time(document["valid_from_utc"]) <= t.timestamp() < arm["mission"]["limits"]["deadline"]`, the interval rule used at use (`native_experiment_manifest.py:372-373`, `line_recovery_control.py:164`):
     1. `verify_staged(D, {**inputs, "captured_utc": s0})` at `t0`, with all roles: the seal instant;
     2. for each `R` in `ROLES` order with sends, at `t = first_R` and then `t = last_R` (both calls even when equal): `verify_staged(D, {**inputs, "captured_utc": s, "job_request": {**inputs["request"], "model": document["roles"][R]["model"]}}, roles=(R,))`. This is the set each send re-verified at use: G1 under the sending role's model, G2, G3 and that role's G4.

     `s` is the original string of the instant. Any refusal is INVALID. With sends by both roles, `ssh-keygen` runs 7 + 4 × 6 = 31 times.

   **Why these instants suffice.** Every rule here is either independent of time or a half-open interval in `t`:
   - `issued_utc <= t < expires_utc` in `authz.verify` (`authz.py:86`), which `line_orders.verify_grant` and `permit` also use;
   - `valid_from <= t < deadline`.

   The signer options are excluded by step 5. The sealed bytes are fixed, so all rules hold together on an intersection of intervals, which is itself an interval. If a role's rule set holds at `first_R` and `last_R`, it holds at every send of that role between them.
7. **Campaign commit.** Let `c` be such that `envelope["approved_by"] == "campaign-commit:" + c`, with `c` exactly 40 lowercase hex characters (else INVALID). Let `p = Path(job["line_origin"]["campaign_path"])`.

   Each call is `subprocess.run([...], capture_output=True, timeout=min(30, _remaining(reader)))` with byte output, never `text=True`. The four calls run in this order:
   1. `git -C <p.parent> rev-parse --show-toplevel`. A non-zero exit (for example, a missing directory) or a `FileNotFoundError` (no git executable) is INCOMPLETE. `top` is the stripped output.

      `rel = p.resolve().relative_to(Path(top).resolve()).as_posix()`, else INVALID. `rel` must equal `envelope["input_manifest_ref"]`, else INVALID.
   2. `git -C <top> cat-file -e <c>^{commit}`. A non-zero exit is INCOMPLETE: the commit is not available in this checkout.
   3. `git -C <top> cat-file --filters <c>:<rel>`. This gives the working-tree bytes that were hashed at use. A non-zero exit, or output longer than `MAX_BYTES`, is INVALID. Its SHA-256 must equal `envelope["manifest_sha256"]`, else INVALID.
   4. `git -C <top> log -1 --format=%H <c> -- <rel>`. The stripped output must equal `c`, else INVALID: at use, the approval commit is the last commit that changed the file.

   `subprocess.TimeoutExpired` from any call is BOUND.
8. **Current revocation (classification only).** Read `authz.revoked_ids(path)`, where an absent file means none:
   - AFO: `authz.AUTH_DIR / "revoked.txt"`;
   - Line: `Path(job["line_origin"].get("auth_base") or authz.AUTH_DIR) / "revoked.txt"`.

   `revoked` is the sorted list of sealed grant ids found in their own domain's current list. `publication` is `"CURRENT"` if `revoked` is empty, else `"REVOKED"`. Expiry is not reapplied: every grant expires by design.
9. **Re-observation.**
   - `snapshot.recheck()`: the listings and file identities are unchanged, so `verify_staged` read the checked bytes.
   - `database_identity(root) == database_id`, else INVALID.

   A sealed file or listing that changes during the observation is INVALID, unlike C2a.2's INCOMPLETE for a changing visit inventory. The sealed files are immutable and 0400, so a change is a defect, not a benign race.
   - `_remaining(reader)`.

**Result** (outcome `VERIFIED` only).

| Field | Value |
| --- | --- |
| `schema` | `forge-c/native-experiment-job-authority/1` |
| `job_id` | the job id |
| `outcome` | `"VERIFIED"` |
| `projection` | the step 1 C2a.2 dict, so the arm aggregator does not observe twice |
| `authority_sha256` | SHA-256 of the `authority.json` bytes |
| `captured` | the receipt's `captured` |
| `sends` | `{"count": n, "first": s or None, "last": s or None}`, with the original ledger strings |
| `campaign` | `{"commit": c, "rel": rel, "sha256": envelope["manifest_sha256"]}` |
| `grants` | `{key: {"authorization_id", "issued_utc", "expires_utc"}}`, from the sealed records |
| `revoked` | the sorted list |
| `publication` | `"CURRENT"` or `"REVOKED"` |

**Refusals.** These are the C2a.2 `INVALID`, `INCOMPLETE` and `BOUND` codes, raised as `Refused(code)` with no detail. The except clauses run in this order:
1. `QueueError` and `sqlite3.Error`: exactly the C2a.2 mapping.
2. `subprocess.TimeoutExpired`: BOUND.
3. `Refused`: the codes `INVALID`, `INCOMPLETE`, `BOUND`, `provenance.OBSERVATION_BUSY` and `visit.OBSERVATION_BOUND` pass through unchanged, as at `native_experiment_accounting.py:636-639`. Every other code becomes INVALID. That covers `UNSEALED` from `verify_staged`, `strict_json` codes, `_Snapshot` codes and `bound_json` codes.

   Note: `Refused` subclasses `ValueError`, which is why this clause comes before step 5's.
4. `FileNotFoundError`: INCOMPLETE. This applies only outside steps 3 and 7, which classify their own missing paths as stated above.
5. `OSError`, `ValueError`, `KeyError`, `TypeError`, `AttributeError`, `RecursionError`, `OverflowError`, `yaml.YAMLError`, `jsonschema.exceptions.ValidationError` and `jsonschema.exceptions.SchemaError`: INVALID.

**Fixture.**

*`tests/test_native_experiment_accounting.py`, test-only refactor.*
- The body of `job_fixture` becomes `build_job(tmp_path, *, prepare=None)`, and `job_fixture` returns `build_job(tmp_path)`.
- `prepare(root, doc, case, arm)` runs immediately before `ref = write_manifest(root, doc)`. It may change `doc` in place. It returns a dict whose optional keys are applied in this order:
  1. `"origin"`: replaces `origin`, before `job` and the outbox `payload` are built;
  2. `"control_ref"`: replaces `control_ref`;
  3. `"job"`: merged into `job` before the binding file is written;
  4. `"envelope"`: merged into `envelope`;
  5. `"order_policy_sha256"`: replaces the order row's `policy_sha256`.
- The order row's `input_manifest_ref` column becomes `envelope["input_manifest_ref"]` instead of the literal `"fixture"`. The default envelope value is `"fixture"`, so behaviour is unchanged.
- `_request(f, index, *, role, kind, pair, sent_at=None)` uses `sent_at` instead of `utc_now()` when it is given.
- Every existing test must pass unmodified.

*`tests/test_native_experiment_job_authority.py`.* The fixture `fx(tmp_path, monkeypatch)` does the following, with `T0 = now` rounded to whole seconds.
1. Sets `FORGE_DATA_ROOT=<root>` and `FORGE_STATE_DIR=<root>/state` inside `prepare`, which knows `root`. It deletes the two `FORGE_OWNER_DEVELOPMENT_*` variables.
2. `prepare`:
   - creates 0700 AFO and Line bases under `tmp_path`, with one ephemeral ed25519 key and identical `allowed-signers` files (`fixture <pubkey>`);
   - monkeypatches `authz.AUTH_DIR`, `ALLOWED_SIGNERS` and `REVOKED` to the AFO base;
   - writes the AFO policy: repository `afo-policy.yaml` with `mode=PILOT` and `authorization_ref=arm["line_control_authorization_id"]`, through `FORGE_AFO_POLICY`. It sets `arm["policy_sha256"]` to its `sha256_bytes(canonical_json(...))`;
   - writes the Line policy: repository `line-policy.yaml` with `mode=PILOT` and `authorization_ref=arm["line_policy_authorization_id"]`;
   - for each role, writes an immutable role-trial document `{"schema": "forge-c/product-role-trial/1", "authorization_ref": "AUTH-JOB-ROLE-<role>", "role": role}` under `state/afo/product-role-trials`, and sets `arm["role_trials"][role]` to its ref;
   - sets `arm["mission"]["limits"]["deadline"] = T0 + 15 min` and `doc["expires_utc"] = (T0 + 30 min).isoformat()`, so that `valid_from < deadline <= expires_utc` holds (`native_experiment_manifest.py:122`);
   - writes an immutable control document `{"authorization_ref": arm["line_control_authorization_id"], "fixture": "job-authority"}` at `root/control.json`. Its ref is `{"path", "sha256"}` of the bytes;
   - creates a private git repository `tmp_path/campaign` (commits use `git -c user.name=fixture -c user.email=fixture`) and commits `campaign.yaml`. It records commit `C1` and the file's SHA-256, then adds a second commit `C2` that changes only `other.yaml`;
   - returns:
     - `origin`: all four keys, with the Line base and signers;
     - `control_ref`;
     - `job`: `{"model": author model}`;
     - `envelope`: `{"manifest_sha256": <sha>, "input_manifest_ref": "campaign.yaml", "approved_by": "campaign-commit:" + C1, "driver_class": "generic"}`;
     - `order_policy_sha256`: the Line policy SHA.
3. After `build_job`, the fixture signs with its own `sign` helper. The C2a.5a helper hard-codes its order, driver class and model, so it is not reused. Every grant has:
   - `approver` `"fixture"`;
   - `signature_ref` `<id>.sig`;
   - `allowed_actions` `submit_workorder`, `launch_workorder` and `recover_workorder`;
   - G2's scope;
   - `mode` `PILOT`;
   - `policy_sha256` equal to the AFO policy SHA (the Line SHA for G3);
   - `issued_utc = T0 - 5 s` and `expires_utc = T0 + 45 min`, unless noted.

   The grants:
   - G1, with runbook `line-recovery-014:` + `digest(control)`;
   - G2, with `"sha256:" + digest(f.doc)` and scope `{order_ids: [wo], driver_classes: ["generic"], models: {"cpu", author, inspector}}`;
   - G4 for each role, with `qualification-product-014:` + the trial SHA;
   - G3, in the Line base, with `expires_utc = T0 + 12 min`.

   It then seals with `A.seal(root, job=f.job, order=<order row as dict>, control=control, eff=policy.load(), document=f.doc, case=f.case, name="baseline", line_paths=<the three Line paths>, captured={"utc": T0.isoformat(), "boot_id": "fixture"})`.
4. The fixture `fx` makes no requests. The helper `add_sends(f, author=<T0 + 1 min>, inspector=<T0 + 5 min>)` calls `_request(f, 1, sent_at=…)` and `_request(f, 2, role="inspector", sent_at=…)` with `utc_now`-format strings. Tests that need sends call it. The projection is always recomputed inside the observer.

**Tests.** `observe(f)` calls `observe_job_authority` with a fresh `ReadSnapshot` and `database_identity`.
1. **VERIFIED** (with `add_sends`).
   - The exact result: every field.
   - `sends` equals `{"count": 2, "first": <T0+1 string>, "last": <T0+5 string>}`.
   - `grants` ids are G1, G2, G3 and `AUTH-JOB-ROLE-*`.
   - `publication == "CURRENT"` and `revoked == []`.
   - `projection` equals `_observe(f)`, and the database file is byte-identical before and after.
2. **No sends.** With no requests, the result is VERIFIED with `sends == {"count": 0, "first": None, "last": None}`.
3. **Not CLOSED.** Remove the `NATIVE_TERMINAL` evidence row, as in `test_native_terminal_missing_keeps_usage_but_not_closure`. The result is INCOMPLETE.
4. **Custody.** Each case states its exact mutation:
   - (a) `D/afo/<G2>.json` set to mode 0444: INVALID;
   - (b) a hard link to `D/line/policy.yaml` created at `tmp_path/outside`: INVALID;
   - (c) an extra 0400 file `D/afo/extra`: INVALID;
   - (d) `D/afo/<G2>.sig` unlinked: INVALID;
   - (e) `D/line` renamed and replaced by a symlink to it: INVALID;
   - (f) a 0600 file `D/afo/.publish-x`: INCOMPLETE;
   - (g) one byte of `D/afo/policy.yaml` flipped (`chmod 0600`, edit, `chmod 0400`): INVALID;
   - (h) `D/authority.json` unlinked: INVALID.
5. **Binding.**
   - (a) The order row's `policy_sha256` set to another valid hex value: INVALID (C2a.2 accepts any hex, so step 5 decides).
   - (b) Seal with a different immutable control object (G1 re-signed for its digest; job record unchanged): INVALID (`control_sha256`, step 5).
   - (c) The job record's `model` set to the inspector model: INVALID (`job_model`).
   - (d) The order row's `input_manifest_ref` column set to `"other.yaml"`, with the envelope unchanged: INVALID (step 2).
6. **Windows.**
   - (a) The inspector send at exactly `T0 + 12 min` (G3 `expires_utc`, excluded): INVALID. At `T0 + 12 min - 1 s`: VERIFIED.
   - (d) Per-role G4: inspector G4 re-signed with `expires_utc = T0 + 3 min` before the seal, with the author send at `T0 + 4 min` and the inspector send at `T0 + 2 min`: VERIFIED. The author's sends are not checked against the inspector's G4. With the inspector send moved to `T0 + 4 min`: INVALID.
   - (b) The first send at `T0 - 1 s`, inside every grant's issue window: INVALID, by the `t0 <= first` rule alone.
   - (c) A sealed copy changed consistently: seal with a live AFO `revoked.txt` of `AUTH-UNRELATED`. Then append G2's id to `D/afo/revoked.txt` (`chmod 0600`, append, `chmod 0400`) and rewrite `authority.json` with the recomputed `files` entry, canonical and at mode 0400. The result is INVALID, from step 6 (`AUTH:manifest:AUTH_REVOKED` inside `verify_staged`). This shows a revocation present at use is detected. Under the trust assumption, it does not claim that tampering is impossible.
7. **Signer options.** Rewrite `D/afo/allowed-signers` as `fixture valid-after="20260101" <pubkey>`, with the receipt rewritten as in 6(c): INCOMPLETE.
8. **Campaign.**
   - (a) `approved_by` set to `C2` in the envelope (row updated): the blob still matches, so only the `log` check fires. INVALID.
   - (b) An unknown 40-hex commit: INCOMPLETE.
   - (c) `manifest_sha256` set to another value in both the envelope and the row column: INVALID.
   - (d) `tmp_path/campaign` renamed away after the seal, with the job and the outbox unchanged: INCOMPLETE (step 7.1).
9. **Publication.** After the seal, the live Line `revoked.txt` names G3. The result is VERIFIED with `publication == "REVOKED"` and `revoked == [arm["line_policy_authorization_id"]]`.
10. **Read-only.**
    - A module-level `sys.addaudithook` is installed once and active only while a module flag is set around the call.
    - During the call it records no `open` event with a write, append, create or `+` mode or with `O_WRONLY`/`O_RDWR`/`O_CREAT` flags, and no `os.mkdir`, `os.rename`, `os.remove`, `os.rmdir`, `os.chmod` or `os.link` event.
    - Its `subprocess.Popen` events, matched by the basename of `args[0]`, are exactly 4 `git` and exactly 31 `ssh-keygen` (with `add_sends`).
    - The test imports every module first and sets `sys.dont_write_bytecode = True`, so no `.pyc` write can appear.
11. **Roots.** `FORGE_STATE_DIR` pointing elsewhere: INVALID.

**Procedure.** Use the C2a.3a qualification procedure with trial prefix `c2a5b-`:
- the C2a.5a file set plus `test_native_experiment_job_authority.py`;
- zero grouped skips;
- `validate_design` and SDD-1.

A fresh, independent Goldfish source review follows.

**Not in this slice.**
- Arm aggregation over jobs, including jobs refused before submission, other-job notes and the typed-refusal cross-check.
- Timing.
- The oracle.
- The native handoff.
- Publication of arm evidence.

#### Revision 1 Stage 9 findings and their resolution

| Finding | Resolution |
| --- | --- |
| UNBOUND unreachable: CLOSED implies a native run (Blocker, both) | UNBOUND removed; non-CLOSED is INCOMPLETE; pre-submission refusals belong to arm aggregation |
| Read-only test forbade the required `ssh-keygen` and third `git` calls (Blocker, both) | Read-only list names them; the audit hook is flag-gated and expects exactly 4 `git` and 21 `ssh-keygen` |
| Fixture could not be built from `job_fixture` (readiness Blocker) | `build_job(prepare=…)` with ordered overrides, every placeholder replaced, `_request(sent_at=…)`, env roots |
| `ssh-keygen` validity options checked at wall-clock time (codebase Major) | Sealed signer lines limited to `namespaces=`; others INCOMPLETE |
| Hand-written `lstat` checks, re-read by path, no recheck (codebase Major) | `_Snapshot` custody from `root`, `_decode` for the receipt, `recheck()` after verification |
| Projection fields trusted from the caller (codebase Major) | The observer derives the projection itself; sends come from digest-bound ledger records; order columns cross-checked |
| Test/algorithm contradictions: missing file, revocation case, "tampering cannot pass" (both) | Missing file INVALID; the revocation case refused by step 6; trust assumption stated |
| Wrong test ids, send-before-capture not isolated (readiness) | Fixture-arm ids; send at `T0 - 1 s` |
| Timestamp comparison undefined (both) | Parsed timezone-aware datetimes; original strings passed and reported |
| Env-dependent paths (both) | `state_dir() == root/state` required; Line base resolved directly |
| Refusal-mapping gaps and order; `OSError` contradiction (both) | Explicit clause order; pass-through list; per-step missing-path rules |
| Helper misdescribed; no file list (both) | `_inputs` extracted from `_collect` at the same position; file table |
| Nits: step numbering, `sent` source, timeouts vs reader deadline, binary git output and filters, later-commit test, extra checks (`revocation_absent`, order columns, `valid_from`/deadline), crash leftovers, `sends` format | All stated |
| Is every send inside every grant window? (readiness) | Yes: each send re-verifies G1, G4 and G3 at use; cited above |

#### Revision 2 bounded re-audit findings and their resolution

| Finding | Resolution |
| --- | --- |
| Fixture deadline beyond manifest `expires_utc` (both) | `doc["expires_utc"] = T0 + 30 min` |
| Fixture control lacks `authorization_ref`, so `seal` refuses `[ID:control]` (both) | Control carries `arm["line_control_authorization_id"]` |
| `_inputs` lacks `order`; key count wrong (both) | `order` added; 17 keys, `captured_utc` excluded |
| Each send re-checks only its own role's G4, and G1 under that role's model (codebase Major) | Per-role verification at `first_R`/`last_R` with `roles=(R,)` and that role's `job_request`; `verify_staged` gains `roles`; test 6(d) |
| Test 8(d) refused by C2a.2 first (readiness Major) | Repository renamed away; job and outbox unchanged |
| Nits: test 5(b) not discriminating; fixture grant details; `args[0]` and bytecode; signer-line grammar; which `_time`; `git -C` wording; concurrent-change code; `--filters` network; file table; `SchemaError`; `sent_at` stamp gap | All stated |

## C2a.6 — Read-only arm request accounting aggregation (implementation-ready slice)

### C2a.6 frozen implementation contract (revision 3)

Revision 3 is final. Revision 1 (mirror commit `d956e611`) was held by both Stage 9 reviewers; revision 2 (`ba5093e4`) was held by both bounded re-audits. Under the bounded rule, revision 3 records the resolutions of the re-audit findings, and implementation proceeds with no further audit. The two resolution tables are at the end: "Stage 9 readiness resolution (revision 1 → 2)" and "Stage 9 re-audit resolution (revision 2 → 3)".

**Citation bases.** A bare `file:line` (for example `afo/dispatch.py:210`) is relative to `factory/python/forge_factory/` in the reviewed checkout (`egm-c2a3-review`, detached HEAD). A bare `:line` means `afo/native_experiment_accounting.py`. Paths that begin with `factory/`, `specs/`, `tests/` or `evidence/` are relative to the repository root. "Line N" with no file means this contract document (`specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md`).

**Problem.** C2a.2, C2a.4 and C2a.5b each observe **one** product job. The parent design (C2a, lines 11 and 13) needs a per-arm view: every attempt and every registered product job of the arm's preallocated order, each logical request counted once, and one typed accounting outcome. Three frozen slices explicitly deferred this to "arm aggregation":
- C2a.4 (line 664): the arm aggregation itself, and the cross-check of each note's typed refusal or transport outcome against the row's `refusal_code` and `effect`;
- C2a.5b (line 1367): jobs refused before native submission, which have no CLOSED projection; (line 1465): reuse the C2a.5b `projection` "so the arm aggregator does not observe twice";
- C2a.5b "Not in this slice" (line 1582): arm aggregation over jobs, jobs refused before submission, other-job notes and the typed-refusal cross-check.

This slice delivers exactly that, and only for the accounting part of the arm outcome.

#### Source discoveries that shape this slice

Each discovery was checked in the code. Each one changes what a naive "loop over jobs and sum" would do.

**D1. C2a.2 cannot project a job refused before native submission.** C2a.5b line 1367 says arm aggregation "handles it from C2a.2". The code does not allow that:
- The settlement of a local launch refusal is `dispatch._settle_local_refusal` (`afo/dispatch.py:238-251`). It moves the attempt to `FAILED` with no `fabro_run_id` (`:248` there). C2a.2 `_execution` then raises INCOMPLETE, because a null `fabro_run_id` is accepted only for `DISPATCH_PENDING`, `UNKNOWN` or `CANCELLED` (`:256-257`).
- C2a.2 also raises INCOMPLETE when the evidence directory is absent (`:526`) or `native_fabro_instance_ref` is absent (`:540-541`). `bind_native` sets the reference (`afo/line_recovery_product.py:423`, stored by the `UPDATE` at `:460-469`) and creates the directory (`:426`). A job refused before `bind_native` has neither. A job refused inside `bind_native` after `:426` has an empty directory and may have the reference (D2, test 27).
- C2a.2 never returns `CLOSED` for a local not-started job: `closed` requires an observed native terminal and a confirmed run (`:280-284`).

So the arm needs its own read-only proof that such a job made no provider request. This slice adds it (`_not_started_job`, step 7) by reusing C2a.2 helpers.

**D2. At most one job per arm can own the binding, so at most one job gets a C2a.2 projection.** Every product job of the order uses the same workspace and binding path (`afo/product_job.py:22-33`, `:43-63`; C2a.2 checks `job["workspace"]` and `job["binding"]` at `:153-155`). The binding is installed only by the launcher, after the dispatch intent: `Executions.dispatch_intent` (`afo/dispatch.py:210`), then the launcher (`:212`), which installs the binding immutably (`workorder.py:1377-1378`, `afo/product_job.py:395-399`). A second install with other values is refused (`afo/product_job.py:280-355`, code `PRIVATE_PRODUCT_BINDING_CUSTODY_CHANGED` at `:205`). That refusal calls `refused_before_native` (`workorder.py:1379-1380`, wired to `record_pre_native_refusal` at `afo/line_recovery_product.py:805` and `:708-714`) before `before_native_launch` (`workorder.py:1384`). C2a.2 compares the on-disk binding to the job and raises **INVALID** on a mismatch (`:157-160`). Calling C2a.2 on a job that does not own the binding gives INVALID even when that job never ran.

This slice therefore reads the binding once, identifies its owner (step 6), and calls C2a.5b or C2a.2 only for the owner (step 8). The owner is unique, so at most one job has a projection. A cross-job duplicate-request check would be dead code and is not specified. `_combine` refuses an input with two projections (test 19).

**D3. C2a.5b embeds C2a.2.** `observe_job_authority` calls `observe_job_requests` with the same reader (`afo/native_experiment_authority.py:398`) and returns it as `projection` (`:553`). It raises INCOMPLETE for a projection that is not CLOSED (`:399`) and gives no other way to obtain that projection. This slice calls C2a.5b first and uses its `projection`. C2a.2 runs exactly once on the VERIFIED path and on the INVALID path. Only when C2a.5b refuses INCOMPLETE does this slice call C2a.2 a second time to retain the known cost (open question Q1).

**D4. Notes of other jobs.** C2a.4 lists a note whose `request_id` matches no row of the job, and whose `native_job_id` is another job, in `other_job_notes` (`:777-782`, `:798-799`; `:781` guarantees the other job is not the observed job). It does not verify those notes. This slice classifies them (step 10).

**D5. What a note's `refusal_code` and `transport_failure` mean.** `structured.call` sets `refusal_code` only for a single `CALL_REFUSED:<code>` error whose code matches `[A-Za-z][A-Za-z0-9_:-]{0,95}` (`lrtx/structured.py:549-557`). It sets `transport_failure` only on `URLError`, `OSError` or `ValueError`, as `"TIMEOUT"` or the exception class name (`:637-651`, value at `:650`). Each visit builds a fresh note (`lrtx/swe3_tasks.py:392`), and `TaskRunner._perform` copies both fields onto it (`:433-435`). Every gateway HTTP error yields a `refusal_code`: the response's `error.type` if it matches the same grammar, else `HTTP_<status>` (`lrtx/structured.py:623-631`). C2a.4 does not type these two fields (`:666-679`), so this slice does (rule X0). The gateway routes are listed in Q5. These facts ground the cross-check (step 9).

**D6. A `NOT_DISPATCHED` settlement gets no credit (policy, quality first).** `Executions.reconcile` settles an execution still in `admission_state == "RESERVED"` with a `NOT_DISPATCHED` proof (`afo/execution_lifecycle.py:305-308`). `_quiescent` saves it as `NATIVE_TERMINAL` and `QUIESCENCE`, writes `NOT_STARTED` and releases the lease (`:463-489`, `:469-471`, `:487-489`). C2a.2 validates it (`:300-303`). The code facts:
- A `RESERVED` job cannot reserve or send a request. Request admission resolves a product job through its installed binding (`afo/request_admission.py:56-58`): `product_job.resolve` requires the binding file to equal the job (`afo/product_job.py:402-415`), and the binding is installed only after `dispatch_intent` (D2: `afo/dispatch.py:210`, `:212`). The send is also refused for `NOT_STARTED` liveness (`afo/mission_ledger.py:370`); a reserved record starts `NOT_STARTED` (`afo/execution_lifecycle.py:67`), and only `dispatch_intent` changes that to `POSSIBLY_LIVE` (`:164-167`). `bind_native` also requires `DISPATCH_INTENT_RECORDED` (`afo/line_recovery_product.py:404`).
- Such an attempt can still reach a terminal state: on a campaign `LAUNCH_FAILED` for an `ADMITTED` order, `line_orders.py:1771-1775` moves a `DISPATCH_PENDING` or `PREPARED` attempt to `FAILED`. Otherwise it keeps a non-terminal state, and step 5 adds `ATTEMPT_NOT_TERMINAL`.

The code would therefore support a credit with `_not_started_job` checks 8 and 9. This slice still gives none, as a quality-first policy choice: such a job never reached the launch boundary that the experiment controls, so the arm is not a clean run of the experiment. The job gets the reason `JOB_NOT_DISPATCHED` (INCOMPLETE), whatever its attempt's state, and the item is listed under "Not established".

**D7. A recovery attempt has a launch-command shape that C2a.2 refuses as INVALID.** Attempts are created by two writers:
- `Store._admit_in` (`afo/queue.py:1535-1572`): `seq` is `MAX(seq)+1` (`:1535`), the record's `recovery_plan_id` is the caller's (`:1548`), and the payload is `{"attempt_id"}` (`:1572`), extended with `operations_epoch` (`:1392-1394`) and later `line_worker` (`afo/line_recovery_coordination.py:52-56`). This is exactly the shape `_launch_command` accepts (`:219`). A re-admitted attempt with `seq >= 2` is handled like attempt 1.
- `checkpoints.new_attempt` (`afo/checkpoints.py:60-89`), called by `recovery.py:500` and `:627`: the record has `recovery_plan_id` set and `checkpoint_refs == ["resume_from:<wo>"]` (`afo/checkpoints.py:76-80`), and the payload adds `resume_from` and `recovery_plan_id` (`:86-87`).

The Line durable recovery path also reaches `_admit_in` with a plan id: `afo/line_orders.py:1585-1586` passes `(o.get("durable_recovery") or {}).get("plan_id")` to `_admit`, which passes it to `Store.admit` (`afo/line_orders.py:1631-1633`), so the attempt record has `recovery_plan_id` set (`afo/queue.py:1548`) with the ordinary payload. It is a recovery attempt by this slice's definition. For a native experiment arm, such an order's spec has `durable_recovery`, which `grouped_native_source._order_scope` refuses (`afo/grouped_native_source.py:33`), reached from the line manifest loader through `native_experiment_manifest.select_source` (`afo/native_experiment_manifest.py:423`) and `grouped_native_source._worktree` (`afo/grouped_native_source.py:43`), before `product_job.prepare` registers a job. Such an attempt therefore has no job.

The reviewer's first option (a recovery attempt is refused before its job is registered) does not hold: `dispatch_pending` merges `resume_from` into the manifest (`afo/dispatch.py:172-180`), and neither the line manifest loader (`afo/line_recovery_product.py:126-183`) nor `product_job.prepare` (`afo/product_job.py:40-157`) refuses on it; the native fences on `recovery_plan` (`afo/line_recovery_product.py:642`, `:761`) read the manifest's `recovery_plan`, which this payload does not set. So the second option holds: the shape occurs, the job is registered, and `_launch_command` refuses it INVALID on the payload keys (`:219`). The proven-not-submitted requeue (`afo/dispatch.py:355-358`) reuses the same attempt, and durable orders take the branch at `:343-345` before it.

This slice does not run C2a.2 checks on a recovery attempt's job. Any recovery attempt, with or without a job, adds the arm reason `RECOVERY_ATTEMPT` (INCOMPLETE), the same treatment as a recovery planner execution (Q4). An arm with any recovery attempt is therefore never ELIGIBLE, even if that attempt is the binding owner and ran (Q10). Test 29 uses the `new_attempt` shape and the jobless shape.

#### Scope

In scope:
- enumerate the order's attempts, their registered product jobs, and the arm mission's executions and ledger rows;
- per job, reuse C2a.5b, C2a.2 and C2a.4 as stated in step 8, or prove a local not-started launch;
- cross-check note outcomes against request rows;
- classify other-job notes;
- refuse foreign request ids and foreign mission executions;
- count each logical request once, aggregate per role, compute a digest of the sorted canonical per-request projections;
- classify the accounting outcome `ELIGIBLE`, `INCOMPLETE` or `INVALID` with typed reasons.

`ELIGIBLE` here means only that the arm's request accounting is complete and consistent. It is not qualification, not acceptance and not an eligible comparison.

**Terms.**

| Term | Meaning |
| --- | --- |
| arm | the one manifest arm whose `work_order` equals the input `work_order` |
| order | `queue.order_id_for("line-local", work_order)` (`afo/queue.py:844-845`) |
| attempt | an `afo_attempts` row of the order (`afo/queue.py:92-95`) |
| recovery attempt | an attempt whose record has `record.get("recovery_plan_id") is not None` (D7). The key is optional in the attempt contract (`specs/005-autonomous-factory-operations/contracts/attempt.schema.json:6-15`); both writers always set it (`afo/queue.py:1548`, `afo/checkpoints.py:78`), the test fixture's record omits it (`factory/python/tests/test_native_experiment_accounting.py:113-115`) |
| job of an attempt | the `afo_product_jobs` row keyed `product_job._job_id(attempt_id)` (`afo/product_job.py:36-37`), if present |
| binding owner | the job whose binding fields equal the on-disk `workspace/.forge-run/durable-binding.json` (step 6) |
| OBSERVED job | a job for which a C2a.2 projection was obtained (only the binding owner can be one) |
| NOT_STARTED job | a job with a verified local not-started proof (step 7) |
| UNOBSERVED job | a job that is neither OBSERVED nor NOT_STARTED and is not INVALID |

**Trust assumption.** Unchanged from C2a.2 and C2a.5b: the private root is owner-uid protected and its writers cooperate. The observer detects accidental change, crash leftovers, contradictory or partial evidence and concurrent change. It does not defend against a process running as the owner uid that rewrites the evidence consistently.

#### Entry point

In `factory/python/forge_factory/afo/native_experiment_accounting.py`:

```python
def observe_arm_requests(reader: ReadSnapshot, root: Path, manifest_ref: dict, work_order: str, *,
                         database_id: tuple[int, int]) -> dict:
```

The function writes nothing. It makes no database write, file write, network call, model call, repair, allocation or lock beyond the given `ReadSnapshot` and the locks its callees already take. Everything it reads, and every subprocess it runs, goes through this list:
- `reader` (all queue reads, including `afo_attempts`, `afo_product_jobs`, `afo_mission_executions`, `afo_request_ledger`, `afo_execution_evidence`, `afo_execution_liveness`, `afo_commands_outbox`, `afo_resource_ownership`);
- one `_Snapshot(root)` (`afo/private_prepared_launch.py:221-371`) for: the binding file (step 6); and, inside `_not_started_job`, the reads `_product_context` already makes (sealed manifest, grouped source, line-order spec via `_launch_command`, and the owner's binding) and the evidence directory listing;
- `state_dir()`, which reads `FORGE_STATE_DIR` (step 0);
- `native_experiment_manifest.load` (`afo/native_experiment_manifest.py:146-150`), `contracts.fsm()` (`afo/contracts.py:51-52`, reads `specs/005-autonomous-factory-operations/contracts/queue-fsm.yaml`), `contracts.require` and `durable.validate` (read their schema files);
- `observe_job_authority` (C2a.5b), at most once per arm (only for the binding owner, step 8). It runs 4 `git` calls and 31 `ssh-keygen` calls in the two-send baseline: 7 at the seal instant plus 6 for each role send instant (C2a.5b "Entry point" and step 6; `factory/python/tests/test_native_experiment_job_authority.py:393`), and reads the AFO and Line `revoked.txt` files (`afo/native_experiment_authority.py:545-546`);
- `observe_job_requests` (C2a.2), at most twice, only for the owner; `observe_job_notes` (C2a.4), at most once, only for the owner.

The parent design names `project_arm(root, manifest_ref, work_order, timing_ref)` (line 9). That outer entry is not built here. It will compose this function with the timing, handoff and oracle slices.

#### Files

| Mark | File (from the repository root) | Change |
| --- | --- | --- |
| Modify | `factory/python/forge_factory/afo/native_experiment_accounting.py` | Two behaviour-preserving changes of C2a.2 helpers (below); new constants; `_refusal_code`, `_not_started_job`, `_cross_check`, `_combine` and `observe_arm_requests` |
| Create | `factory/python/tests/test_native_experiment_arm_requests.py` | Fixture helpers and the tests below |
| Modify | `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md` | This contract |
| Modify | `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/tasks.md` | HM-T06 status/evidence row only |
| Create | `evidence/egm-hierarchical-mape-k/r3-native/c2a6-stage9/` | Readiness and source review reports |

No other file changes. `native_experiment_authority.py`, `native_experiment_visit.py`, `queue.py`, the gateway, the adapter, `swe3_tasks.py` and every existing test file are unchanged.

**Changes to C2a.2 helpers (behaviour unchanged).** Both are pure edits. Every existing C2a.2, C2a.4, C2a.5a and C2a.5b test must pass unmodified.
1. `_product_context(connection, snapshot, root, job_id, check, *, check_binding=True)`. The keyword is named `check_binding` because the function already has a local `binding` (the path, `:154`). When `check_binding` is `True`, the function is exactly today's. When `False`, it skips only `:156-160` (the `check()`, the `snapshot.read(binding, ...)`, the INCOMPLETE on absence and the equality). The path equality at `:155` still runs. The inline tuple at `:159-160` is replaced by `BINDING_FIELDS`, with the same six names in the same order. No existing caller passes the keyword.
2. `_liveness(connection, job, check) -> dict` is extracted from `_execution` lines `:243-249` only: the `_row` read of `afo_execution_liveness`, `_decode`, `validate("execution-lifecycle", ...)`, the expected execution id and the identity tuple. Inside the helper, `job_id` is `job["job_id"]`. `_execution` keeps `job_id = job["job_id"]` at `:242`, because `:263-284` use it, and replaces `:243-249` with `execution = _liveness(connection, job, check)`.

The C2a.2 except chain (`:619-643`) is not extracted; changing it would be a third edit of frozen code. The new `_refusal_code` (below) reproduces it, and test 30 pins the mapping.

**Constants** (module level, next to the C2a.4 constants at `:646-653`):

```python
ARM_SCHEMA = "forge-c/native-experiment-arm-requests/1"
BINDING_FIELDS = ("job_id", "nonce", "mission_id", "order_id", "attempt_id", "operations_epoch")  # :159-160; dispatch.py:206-208
STRUCTURED_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_:-]{0,95}")  # the literal at lrtx/structured.py:555 and :628
ROW_REASONS = ("MISSING_REQUEST_METADATA", "NATIVE_CLOSURE_UNPROVEN", "NATIVE_INSTANCE_UNPROVEN",
               "PROVIDER_EFFECT_UNPROVEN", "PROVIDER_USAGE_UNKNOWN", "REQUEST_NOT_QUIESCENT")  # C2a.2 refinement 6
ARM_INVALID_REASONS = ("BINDING_FOREIGN", "FOREIGN_MISSION_EXECUTION", "FOREIGN_REQUEST", "JOB_OBSERVATION_INVALID",
                       "NOTE_EFFECT_CONFLICT", "NOTE_REFUSAL_CONFLICT", "NOTES_INVALID", "OTHER_JOB_NOTE_CONFLICT")
ARM_INCOMPLETE_REASONS = ("ATTEMPT_NOT_TERMINAL", "AUTHORITY_UNVERIFIED", "JOB_LAUNCH_UNSETTLED", "JOB_NOT_DISPATCHED",
                          "JOB_UNOBSERVED", "NO_PRODUCT_JOB", "NON_PRODUCT_MISSION_EXECUTION", "NOTE_ABSENT",
                          "NOTES_UNOBSERVED", "ORDER_NOT_TERMINAL", "OTHER_JOB_NOTE_UNVERIFIED", "RECOVERY_ATTEMPT",
                          *ROW_REASONS)
ARM_LEVEL_REASONS = ("ATTEMPT_NOT_TERMINAL", "BINDING_FOREIGN", "FOREIGN_MISSION_EXECUTION", "FOREIGN_REQUEST",
                     "NO_PRODUCT_JOB", "NON_PRODUCT_MISSION_EXECUTION", "ORDER_NOT_TERMINAL", "RECOVERY_ATTEMPT")
```

The two outcome tuples are disjoint. `ARM_LEVEL_REASONS` are recorded only at arm level; every other reason is recorded on one job (see "Where reasons are recorded").

**`_refusal_code(exc, reader) -> str`.** It maps one exception to a code, exactly as C2a.2's chain (`:619-643`) and with the two extra types C2a.5b catches (`afo/native_experiment_authority.py:376-378`):

| Exception | Code |
| --- | --- |
| `QueueError` | `BOUND` for `OBSERVATION_SNAPSHOT_BOUND_EXCEEDED` and `OBSERVATION_SNAPSHOT_NOT_CURRENT`; `INCOMPLETE` for `OBSERVATION_DATABASE_UNAVAILABLE`; else `INVALID` (`:619-626`) |
| `sqlite3.Error` | `BOUND` for `SQLITE_INTERRUPT`, `SQLITE_TOOBIG` or `time.monotonic() > reader.deadline`; `INCOMPLETE` for `SQLITE_BUSY`, `SQLITE_LOCKED`, `SQLITE_CANTOPEN`; else `INVALID` (`:627-635`) |
| `Refused` | the code itself for `INVALID`, `INCOMPLETE`, `BOUND`, `provenance.OBSERVATION_BUSY`, `visit.OBSERVATION_BOUND`; `INCOMPLETE` for `visit.INCOMPLETE`; else `INVALID` (`:636-639`). `Refused` subclasses `ValueError`, so it is matched before the last row |
| `FileNotFoundError` | `INCOMPLETE` (`:640-641`); matched before `OSError` |
| `OSError`, `ValueError`, `KeyError`, `TypeError`, `AttributeError`, `RecursionError`, `OverflowError`, `yaml.YAMLError`, `jsonschema.exceptions.ValidationError`, `jsonschema.exceptions.SchemaError` | `INVALID` |

Any other exception type is not caught. `MAPPED` is the tuple of the exception types in the table. `yaml.YAMLError` is needed because the arm calls `contracts.fsm()`, which loads YAML.

#### Algorithm

The steps run in this order. `check()` means `_remaining(reader)` (`:112-115`). The whole body runs in `try: ... except MAPPED as exc: raise Refused(_refusal_code(exc, reader)) from None`.

- Steps 0–3, the binding read in step 6, and step 11 **raise** on failure.
- Step 3 (`RECOVERY_ATTEMPT`) and steps 4–6 add **arm reasons** to the set `arm_reasons`.
- Steps 7–9 build one **per-job entry** for each job and add **job reasons** to that entry.
- Step 10 is `_combine`, which reads only its arguments. Step 12 is part of `_combine`.

0. **Inputs.** Require, else INVALID:
   - `isinstance(reader, ReadSnapshot) and reader.path == _queue_path(root) and reader.remaining_rows <= 200000 and reader.remaining_bytes <= 256 * 1024 * 1024 and reader.timeout_s <= 120 and database_identity(root) == database_id`, the same predicate as C2a.2 (`:510-512`);
   - `state_dir().resolve() == (root / "state").resolve()`, as C2a.5b step 0 (`afo/native_experiment_authority.py:396`). Checking it here makes an environment mismatch an arm-level refusal and not a per-job INVALID;
   - `type(work_order) is str`;
   - `ref = native_experiment_manifest.validate_ref(manifest_ref)` (`afo/native_experiment_manifest.py:140-143`).
1. **Manifest and arm.** `document = native_experiment_manifest.load(ref, root)` (`:146-150` there). The arms are `[(case, name, arm) for case in document["cases"] for name, arm in case["arms"].items() if arm["work_order"] == work_order]`; exactly one, else INVALID. `validate_manifest` already makes `work_order` and `mission_id` unique across arms (`afo/native_experiment_manifest.py:113-116`). Let `order_id = order_id_for("line-local", work_order)` and `mission_id = arm["mission"]["mission_id"]`.
2. **Order and mission link.** `connection = reader.connect()`.
   - `order = _row(connection, "SELECT * FROM afo_work_orders WHERE order_id=?", (order_id,), check)`. Absent: INCOMPLETE (`_row`, `:82-86`): the arm was never submitted.
   - Require `(order["request_id"], order["tenant_scope"], order["launch_scope"]) == (work_order, "line-local", None)`, else INVALID (as `:172`).
   - `link = _row(connection, "SELECT mission_id FROM afo_mission_orders WHERE order_id=?", (order_id,), check)`. Absent: INCOMPLETE. `link["mission_id"] != mission_id`: INVALID.
3. **Attempts and jobs.**
   - `attempts = connection.execute("SELECT attempt_id,seq,state,record FROM afo_attempts WHERE order_id=? ORDER BY seq", (order_id,)).fetchall()`.
   - For each row: `record = _decode(row["record"], sealed=False)`; `contracts.require("attempt", record)`; require `row["attempt_id"] == order_id + "-a" + str(row["seq"])` (the formula C2a.2 checks, `:181`) and `(record["attempt_id"], record["order_id"], record["attempt_seq"], record["state"]) == (row["attempt_id"], order_id, row["seq"], row["state"])` (as `:178-180`); else INVALID. `recovery_plan_id = record.get("recovery_plan_id")` and `recovery = recovery_plan_id is not None` (D7); a recovery attempt adds the arm reason `RECOVERY_ATTEMPT`.
   - For each attempt, `jid = product_job._job_id(row["attempt_id"])` and `found = connection.execute("SELECT record FROM afo_product_jobs WHERE job_id=?", (jid,)).fetchone()`. If found, `job = _decode(found["record"])` and require `job["job_id"] == jid`, `job["order_id"] == order_id` and `job["native_experiment_ref"] == ref`, else INVALID.
   - `jobs` is the ordered list of `(attempt row, recovery, jid, job)` for attempts with a job. An attempt with no job is reported with `job_id: None`. `product_job.prepare` registers the job, its mission execution and its liveness row in one transaction (`afo/product_job.py:160-177`), so an attempt refused before registration has no request evidence and no cost. Such an attempt stays `DISPATCH_PENDING`: the transition happens before preparation (`afo/dispatch.py:147-151`) and a preparation refusal only quarantines the command (`:195-201`). Step 5 then adds `ATTEMPT_NOT_TERMINAL`.
4. **Mission executions and mission ledger** (arm reasons). With `job_ids = {jid for _, _, jid, _ in jobs}`:
   - `executions = connection.execute("SELECT identity,kind FROM afo_mission_executions WHERE mission_id=?", (mission_id,)).fetchall()`;
   - a `PRODUCT` identity not in `job_ids` adds `FOREIGN_MISSION_EXECUTION`. This includes the product jobs of a continuation order: `MissionLedger._link_in` links a continuation to its parent's mission (`afo/mission_ledger.py:62-74`), so a continuation of the arm order makes the arm INVALID;
   - any other kind (`DIAGNOSIS`, `MAINTENANCE` or `LEARNING`, `afo/mission_ledger.py:178`) adds `NON_PRODUCT_MISSION_EXECUTION`. Recovery-planner and maintenance jobs are charged to the order's mission as `DIAGNOSIS` or `MAINTENANCE` (`afo/local_agent.py:350-355`), and their model tokens are outside product request accounting (Q4). Let `other = {identity for non-PRODUCT rows}`;
   - `ledger_jobs = connection.execute("SELECT request_id,job_id FROM afo_request_ledger WHERE mission_id=?", (mission_id,)).fetchall()`. A row whose `job_id` is in neither `job_ids` nor `other` adds `FOREIGN_REQUEST`. Ledger rows of the owner are verified by C2a.2's `_ledger` and global lookup (`:315-329`, `:553-559`), those of a NOT_STARTED job by `_not_started_job`; those of any other job are not counted, and that job's reason keeps the arm INCOMPLETE.
5. **Terminality** (arm reasons).
   - `order["state"] not in contracts.fsm()["order_terminal"]` adds `ORDER_NOT_TERMINAL`. `queue-fsm.yaml` lists the `order_terminal` states (`specs/005-autonomous-factory-operations/contracts/queue-fsm.yaml:16-20`) with no allowed exit edges, and `Store._transition` enforces those edges (`afo/queue.py:1308`). A non-terminal order can still create attempts.
   - Any attempt with `row["state"] in queue.ATTEMPT_EDGES` (`afo/queue.py:159-164`: `PREPARED`, `DISPATCH_PENDING`, `RUNNING`, `UNKNOWN`) adds `ATTEMPT_NOT_TERMINAL`.
   - `jobs == []` adds `NO_PRODUCT_JOB`.
6. **Binding owner.** If `jobs == []`, this step is skipped: `owner = None`, the binding file is not read, and `BINDING_FOREIGN` is never added. Otherwise:
   - `snapshot = _Snapshot(root)`; `path = root / "state/workorders" / work_order / "workspace/.forge-run/durable-binding.json"`; `check()`; `raw = snapshot.read(path, limit=16384, optional=True, mode=0o400, code=INVALID)`, exactly the C2a.2 read (`:157`).
   - `raw is None`: `owner = None`.
   - Otherwise `binding = _decode(raw)`. A job matches when `{key: job[key] for key in BINDING_FIELDS if key in job} == binding`, the formula the dispatcher uses to build the binding (`afo/dispatch.py:206-208`). Job ids differ, so at most one job matches. `owner` is that job's id. If none matches, `owner = None` and the arm reason `BINDING_FOREIGN` is added.
7. **Per-job class** (job reasons). For each job, in attempt order, after `check()`, the first matching rule applies. Rules (b) and (d) read evidence through `_evidence` (`:118-126`); rules (b) to (e) run inside `try: ... except MAPPED as exc:` with `code = _refusal_code(exc, reader)`: `INVALID` gives class INVALID and reason `JOB_OBSERVATION_INVALID`, `INCOMPLETE` gives class UNOBSERVED and reason `JOB_UNOBSERVED`, any other code is raised as `Refused(code)`.
   - (a) **Recovery attempt.** `recovery` is true: class UNOBSERVED, with no job reason (the arm reason `RECOVERY_ATTEMPT` from step 3 covers it). No evidence is read and no callee runs for this job (D7). This rule precedes (c), so a recovery attempt that owns the binding is not observed either.
   - (b) **Not started.** `_evidence(connection, jid, "LAUNCH_NOT_STARTED", check) is not None`: call `_not_started_job` (below). It returns: class NOT_STARTED.
   - (c) **Native.** `jid == owner`: step 8.
   - (d) **Not dispatched.** `terminal = _evidence(connection, jid, "NATIVE_TERMINAL", check)` is not `None` and `terminal["kind"] == "NOT_DISPATCHED"`: class UNOBSERVED, reason `JOB_NOT_DISPATCHED` (D6), whatever the attempt's state. The proof is not validated further: no credit is given for it.
   - (e) **Launch unsettled.** Otherwise: class UNOBSERVED, reason `JOB_LAUNCH_UNSETTLED`. No C2a.2, C2a.4 or C2a.5b call is made, because C2a.2 would refuse INVALID on the binding (D2) although the job may never have run.

   **`_not_started_job(reader, connection, snapshot, root, jid, *, is_owner, case_id, arm_name, check) -> dict`.** `is_owner` is `jid == owner`; `case_id` and `arm_name` are the step 1 `case["case_id"]` and `name`. It proves a local launch that made no provider request. Its refusals are those of its helpers, classified by rule (b). It requires, in order:
   1. `job, document, case, name, arm, source, attempt, outbox, wrapper = _product_context(connection, snapshot, root, jid, check, check_binding=is_owner)`. This reuses every C2a.2 identity check of the job, manifest arm, grouped source, order, attempt record, launch command, mission and wrapper (`:130-201`), and the binding check only for the owner. `(case["case_id"], name) == (case_id, arm_name)`, else INVALID.
   2. `execution = _liveness(connection, job, check)`.
   3. `proof = _evidence(connection, jid, "LAUNCH_NOT_STARTED", check)` has `kind == "LOCAL_LAUNCH_NOT_STARTED"` and passes `_validate_terminal_proof(proof, execution)` (`:289-313`, case at `:304-311`). That call runs `Executions._check_not_dispatched` (`afo/execution_lifecycle.py:184-191`): `DISPATCH_INTENT_RECORDED`, no native run ids, identity `NONE` or `UNCONFIRMED`. Else INVALID.
   4. `terminal = _evidence(..., "NATIVE_TERMINAL", ...)` and `quiet = _evidence(..., "QUIESCENCE", ...)` are each `None` or equal to `proof`, else INVALID (as `:266-273`). `quiet is None`: INCOMPLETE. `Executions._quiescent` saves `NATIVE_TERMINAL`, then writes the record, then saves `QUIESCENCE` and releases the lease (`afo/execution_lifecycle.py:463-489`), so an interrupted settlement has no `QUIESCENCE`.
   5. `_evidence(..., "PRODUCT_NATIVE_SUBMIT_INTENT", ...) is None`, else INVALID. The launcher raises `LaunchNotStarted` only without a submit intent (`afo/line_recovery_product.py:248-282`), and `bind_native` records that intent last (`:493-497`).
   6. `execution["execution_liveness"] == "NOT_STARTED"` and `execution["resource_lease"] == "RELEASED"`, else INCOMPLETE (`afo/execution_lifecycle.py:469-471`, `:489`). The `inference` ownership holder is not `jid` (as `:279`), else INCOMPLETE.
   7. `attempt.get("fabro_run_id") is None`, `outbox["state"] != "ACKED"` and `outbox["ack_ref"] is None`, else INVALID. `attempt["state"] in ("DISPATCH_PENDING", "UNKNOWN")`: INCOMPLETE (settlement moves them to `FAILED`, `afo/dispatch.py:247-248`). `attempt["state"] not in ("FAILED", "CANCELLED")`: INVALID. (`PREPARED` is already INCOMPLETE at `:183`.)
   8. `_ledger(connection, job, check) == {}` and every dict of `_request_evidence(connection, jid, check)` (`:362-378`) is empty, else INVALID.
   9. `directory = native_experiment_adapter.evidence_directory(root, job)` (`afo/native_experiment_adapter.py:25-27`). `check()`; `with snapshot.directory(directory, optional=True, code=INVALID) as fd:` if `fd` is not `None`, `names = tuple(sorted(os.listdir(fd)))` must be `()`, else INVALID; then `snapshot.directory_listings[directory] = names`, so the step 11 recheck (`afo/private_prepared_launch.py:365-369`) proves it stayed empty (the C2a.5b pattern, `afo/native_experiment_authority.py:430`). An entry that appears concurrently fails that recheck with `INPUT_CHANGED` (`afo/private_prepared_launch.py:369`), which `_refusal_code` maps to INVALID for the whole arm. This is `_Snapshot` custody, the same as C2a.5b; C2a.2 instead reports a changed visit inventory as INCOMPLETE (`:603`). The asymmetry is deliberate: an empty directory has no inventory to compare, and the recheck is the existing custody primitive. If `fd` is `None` (the directory is absent), `absent_directory = directory`, else `None`; step 11 requires it to be still absent. The recheck does not cover absent paths (`afo/private_prepared_launch.py:365-371` iterates only opened directories). `prepare_evidence` creates only directories (`afo/native_experiment_adapter.py:30-35`), and only a visit registration writes into the directory, so an empty directory is legitimate. `bind_native` creates it (`afo/line_recovery_product.py:426`) before it can refuse (`:428-492`; test 27).

   It returns `{"failure_type": proof["failure_type"], "execution_sha256": digest(execution), "proof_sha256": digest(proof), "mission_reserved_tokens": wrapper["reserved_tokens"], "mission_charged_tokens": wrapper["charge"], "absent_directory": absent_directory}`.
8. **Native job** (the binding owner without a recovery or not-started rule):

   | Call | Result | Effect |
   | --- | --- | --- |
   | `authority = native_experiment_authority.observe_job_authority(reader, root, jid, database_id=database_id)` | VERIFIED | `authority_state = "VERIFIED"`; `projection = authority["projection"]` (CLOSED by `afo/native_experiment_authority.py:399`). C2a.2 has run once |
   | same | `Refused(INVALID)` | `authority_state = "INVALID"`; class INVALID, reason `JOB_OBSERVATION_INVALID`. No further call. The INVALID may come from C2a.2 inside C2a.5b; both are INVALID evidence |
   | same | `Refused(INCOMPLETE)` | `authority_state = "INCOMPLETE"`; call `observe_job_requests(reader, root, jid, database_id=database_id)` |
   | `observe_job_requests` (fallback only) | returns | `projection` is that dict (CLOSED or UNPROVEN); reason `AUTHORITY_UNVERIFIED`. C2a.2 has run twice (Q1) |
   | same | `Refused(INVALID)` | class INVALID, reason `JOB_OBSERVATION_INVALID` |
   | same | `Refused(INCOMPLETE)` | class UNOBSERVED, reason `JOB_UNOBSERVED` |
   | any | any other code | raised (`BOUND`, `provenance.OBSERVATION_BUSY`, `visit.OBSERVATION_BOUND`) |

   Both callees already normalize their exceptions to these codes (`:619-643`, `afo/native_experiment_authority.py:350-378`). With a projection, the job is OBSERVED. Require `(projection["job_id"], projection["order_id"], projection["manifest_sha256"], projection["case_id"], projection["arm"]) == (jid, order_id, ref["sha256"], case["case_id"], name)`, else class INVALID and `JOB_OBSERVATION_INVALID` (the projection is dropped). If `projection["closure"] != "CLOSED"`, add `NATIVE_CLOSURE_UNPROVEN` (also for an empty request list). Add every reason of every projection row.
9. **Notes, then the typed-refusal cross-check** (job reasons). For an OBSERVED job with `projection["closure"] == "CLOSED"`:
   - `notes = observe_job_notes(root, work_order, projection, max_entries=NOTE_ENTRY_LIMIT, max_bytes=NOTE_BYTE_LIMIT, timeout_s=_remaining(reader))`. C2a.4 runs at most once per arm (only the owner has a projection), so its own limits of 200,000 entries and 256 MiB (`:652-653`) are the arm's note bounds.
   - `Refused(INVALID)`: reason `NOTES_INVALID`, `notes = None`. `Refused(INCOMPLETE)`: reason `NOTES_UNOBSERVED`, `notes = None`. `BOUND` is raised.
   - `notes["notes"]` is in projection row order (`:751-776`). Require `[e["request_id"] for e in notes["notes"]] == [r["request_id"] for r in projection["requests"]]`, else reason `NOTES_INVALID` and `notes = None`.
   - A pair whose `note_outcome == "ABSENT"` adds `NOTE_ABSENT` (C2a.3b §4 arm effect, kept by C2a.4 §6). Its ledger cost is still counted.
   - Each pair whose `note_outcome == "NOTED"` adds the reasons `_cross_check(row, entry)` returns.

   **`_cross_check(row, entry) -> set[str]`** is a pure function. Each rule names the code fact it relies on. X0 runs first: if it fails, `_cross_check` returns exactly `{"NOTE_REFUSAL_CONFLICT"}` and X1–X5 are not evaluated, so they only ever see `None` or string values. Otherwise each failed rule among X1–X5 adds the reason in its last column.

   | Rule | Requirement | Grounding | Reason |
   | --- | --- | --- | --- |
   | X0 | `entry["refusal_code"]` is `None` or a `str` that `STRUCTURED_CODE.fullmatch`es; `entry["transport_failure"]` is `None` or a `str` with `.isidentifier()` | the only writers: `lrtx/structured.py:555-556` (grammar) and `:650` (`"TIMEOUT"` or a class `__name__`), copied by `lrtx/swe3_tasks.py:433-435`; C2a.4 does not type them (`:666-679`) | `NOTE_REFUSAL_CONFLICT` |
   | X1 | not both `entry["refusal_code"]` and `entry["transport_failure"]` set; and `entry["result"] == "VALID"` implies both are `None` | `refusal_code` only for a single `CALL_REFUSED:` error, `transport_failure` only on the `CALL_FAILED` branch (`lrtx/structured.py:549-557`, `:637-651`). Either error makes `last_issues` non-empty (`lrtx/swe3_tasks.py:492`; later code only adds issues), hence `REVISE` (`:509`) | `NOTE_REFUSAL_CONFLICT` |
   | X2 | both `None` (the call received a 2xx answer) implies `row["effect"] in ("SENT_MEASURED", "SENT_UNKNOWN")` | every non-2xx answer yields a `refusal_code` (`lrtx/structured.py:623-631`); on the durable route the answer comes from the provider only after `request_admission.start` (`llm_gateway.py:719`, returned at `:747-750`), which stamps `sent_at` (`afo/mission_ledger.py:373`); C2a.2 maps a ledger row with `sent_at` to a `SENT_*` effect (`:476-481`). All other gateway answers to a bound request are non-2xx (Q5) | `NOTE_EFFECT_CONFLICT` |
   | X3 | `entry["refusal_code"]` starting with `"admission_"` implies `row["effect"] == "NOT_SENT"`, `row["ledger_sha256"] is None` and `row["gateway_receipt_sha256"] is None` | for a bound request the only `admission_` answer is `llm_gateway.py:645-651` (the other writer, `:787`, serves unbound requests after `:502-503` has returned); it precedes the receiver capture (`:679`, `afo/native_experiment_adapter.py:310`) and the reservation (`llm_gateway.py:700`, `:702`) | `NOTE_EFFECT_CONFLICT` |
   | X4 | `entry["result"] == "WAITING_FOR_GATEWAY"` implies `entry["refusal_code"] == "admission_wait_timeout"` | the only writer of that result requires `ans["errors"] == ["CALL_REFUSED:admission_wait_timeout"]` (`lrtx/swe3_tasks.py:439-443`) | `NOTE_REFUSAL_CONFLICT` |
   | X5 | for a measured-refusal row (`row["refusal_code"] is not None and row["sender_receipt_sha256"] is not None`, a `REQUEST_REFUSAL` row): `entry["result"] == "REVISE"`, and either `entry["transport_failure"] is not None` or `entry["refusal_code"] in allowed`, where `status = 400 if row["refusal_code"] in ("CAPABILITY_LIMIT", "COMPUTE_CONTEXT_DOES_NOT_FIT") else 429` and `allowed = {"HTTP_" + str(status), "HTTP_500"} | ({row["refusal_code"]} if STRUCTURED_CODE.fullmatch(row["refusal_code"]) else set())` | `reserve` saves the refusal with its code and re-raises it (`afo/request_admission.py:135-151`); the gateway answers `error.type` = that code with status 400 for `CAPABILITY_LIMIT` and `COMPUTE_CONTEXT_DOES_NOT_FIT` (`llm_gateway.py:707-708`), else 429 (`:709`); `structured.call` keeps `HTTP_<status>` when the code is outside the grammar (`lrtx/structured.py:624`, `:628`) or when reading or parsing the body fails (`:630-631`), so the status-derived code is accepted for every row. The handler first calls `meter.refusal` (`llm_gateway.py:705`), which appends to the meter file (`:219-228`); if that raises, the server answers a non-JSON 500, which `structured.call` maps to `HTTP_500` (`lrtx/structured.py:624-631`) | `NOTE_REFUSAL_CONFLICT` |

   No other constraint is derived. A note `refusal_code` on a row whose `refusal_code` is `None` is expected (C2a.4 §6: capture refusals and WAITING_FOR_GATEWAY) and may come with any effect, because gateway refusals also occur after a send (`llm_gateway.py:753-768`). A note's `usage` field is never read: usage comes only from the ledger.

   Rows that are refused before sending (C2a.4 §5) have `note_outcome is None`; C2a.4 already refuses a note for them (`:753-757`).
10. **Combination**: `result = _combine(arm_reasons, entries)` (below).
11. **Re-observation.** `snapshot.recheck()` (if step 6 created a snapshot); for each entry whose `not_started["absent_directory"]` is not `None`, `_require(not os.path.lexists(path), INCOMPLETE)` (the C2a.4 pattern, `:785`), so a directory that appeared after step 9 makes the arm INCOMPLETE; `database_identity(root) == database_id`, else INVALID; `_remaining(reader)`; `reader.connect()`. Each callee rechecks its own inputs before it returns.
12. **Outcome.** Computed in `_combine` (below).

#### Per-job entry and `_combine`

**Per-job entry.** Steps 7–9 build exactly these keys for each job, in attempt order:

| Key | Value |
| --- | --- |
| `job_id`, `attempt_id` | the job's |
| `job_class` | `"OBSERVED"`, `"NOT_STARTED"`, `"UNOBSERVED"` or `"INVALID"` (steps 7–8) |
| `binding_owner` | `jid == owner` (step 6) |
| `projection` | the step 8 projection for an OBSERVED job, else `None` |
| `notes` | the step 9 C2a.4 result, else `None` |
| `authority` | the C2a.5b return value if it returned, else `None` |
| `authority_state` | `"VERIFIED"`, `"INCOMPLETE"`, `"INVALID"` (step 8), or `None` when C2a.5b was not called |
| `not_started` | the `_not_started_job` return value for a NOT_STARTED job, else `None` |
| `reasons` | a set of job reasons |

**`_combine(arm_reasons: set[str], entries: list[dict]) -> dict`** depends only on its arguments and does not mutate them: it first copies them, `arm_reasons = set(arm_reasons)` and `entries = [{**e, "reasons": set(e["reasons"])} for e in entries]`, and works on the copies. It returns a dict with exactly the keys `jobs`, `requests`, `requests_sha256`, `totals`, `revoked`, `publication`, `reasons` and `outcome`. In order:
1. **One projection.** `sum(e["projection"] is not None for e in entries) <= 1`, else `Refused(INVALID)`. Unreachable through step 6 (D2); test 19 covers it.
2. **Other-job notes.** For the entry `A` with a non-`None` `notes`, for each `{"native_job_id": J, "request_ids": ids}` in `A["notes"]["other_job_notes"]`: if `J` is the `job_id` of an entry whose `job_class == "UNOBSERVED"`, add `OTHER_JOB_NOTE_UNVERIFIED` to the copy's `A["reasons"]`; otherwise (`J` is not an arm job, or is NOT_STARTED or INVALID) add `OTHER_JOB_NOTE_CONFLICT`. `J` is never `A` (`:781`) and never another OBSERVED job (rule 1). A NOT_STARTED job has an empty evidence directory, so no visit and no note can be its own.
3. **Per-request projections**, **totals** and the **digest**, below.
4. **`jobs`**, below.
5. **Reasons and outcome.** `reasons = sorted(arm_reasons | set().union(*(e["reasons"] for e in entries)))`. `outcome = "INVALID" if set(reasons) & set(ARM_INVALID_REASONS) else "INCOMPLETE" if reasons else "ELIGIBLE"`.

**Where reasons are recorded.** A reason in `ARM_LEVEL_REASONS` is about the order, its attempts (including `RECOVERY_ATTEMPT`), the mission or the binding file. It is recorded only in `arm_reasons` and appears only in the top-level `reasons`. Every other reason is about one job: it is recorded in that job's entry (`reasons`) and appears in that job's `jobs[i]["reasons"]` and in the top-level `reasons`. A projection row's own `reasons` are copied to its job (step 8) and stay on the row. The top-level `reasons` is always the union of the arm reasons and all job reasons.

**`jobs[i]` fields and their sources** (one per entry, in attempt order):

| Field | Source |
| --- | --- |
| `job_id`, `attempt_id`, `job_class`, `binding_owner` | the entry |
| `closure` | `projection["closure"]` (`:616`), else `None` |
| `accounting_complete` | `projection["accounting_complete"]` (`:617-618`), else `None` |
| `projection_sha256` | `digest(projection)`, else `None`. Equal to C2a.4's `projection_sha256` (`:796`) |
| `notes_sha256` | `digest(notes)`, else `None` |
| `authority` | `authority_state` |
| `authority_sha256` | `authority["authority_sha256"]` (`afo/native_experiment_authority.py:554`), else `None` |
| `publication` | `authority["publication"]` (`:561` there), else `None` |
| `revoked` | `authority["revoked"]` (`:561` there), else `[]` |
| `launch_failure_type` | `not_started["failure_type"]`, else `None` |
| `execution_sha256` | `projection["execution_sha256"]` (`:613`), else `not_started["execution_sha256"]`, else `None` |
| `not_started_proof_sha256` | `not_started["proof_sha256"]`, else `None` |
| `mission_reserved_tokens`, `mission_charged_tokens` | `projection[...]` (`:614-615`), else `not_started[...]`, else `None` |
| `reasons` | `sorted(entry["reasons"])`, after rule 2 |

Top-level `revoked` is the sorted union of `jobs[i]["revoked"]`. `publication` is `"REVOKED"` if `revoked` is non-empty, `"CURRENT"` if some `authority_state == "VERIFIED"`, else `None`. Current revocation does not change the accounting `outcome`: C2a.5b classifies it as an input to publication, not to observation (C2a.5b step 8).

#### Per-request projection

For every row of the OBSERVED job's projection, one dict:
- every key of the C2a.2 row, unchanged (`:490-504`: `request_id`, `role`, `model`, `task_key`, `packet_sha256`, `visit`, `registration_sha256`, `sender_receipt_sha256`, `gateway_receipt_sha256`, `raw_body_sha256`, `ledger_sha256`, `metadata_sha256`, `refusal_sha256`, `measurement_sha256`, `sanitized_body_sha256`, `provider_instance_sha256`, `cpu_worker_receipt_sha256`, `refusal_code`, `ledger_state`, `effect`, `input_tokens`, `output_tokens`, `cached_tokens`, `reported_tokens`, `reserved_tokens`, `charged_tokens`, `reasons`);
- plus seven keys. With `notes`, the row's note entry is `notes["notes"][i]` for the row at index `i` (step 9 proves the order):

| Key | Value |
| --- | --- |
| `job_id`, `attempt_id` | the entry's |
| `note_outcome` | the entry's `note_outcome` (`"NOTED"`, `"ABSENT"` or `None`); `"UNOBSERVED"` when `notes is None` |
| `note_sha256` | the entry's `note_sha256`, else `None` |
| `note_result` | the entry's `result`, else `None` |
| `note_refusal_code` | the entry's `refusal_code`, else `None` |
| `note_transport_failure` | the entry's `transport_failure`, else `None` |

`requests` is that list sorted by `request_id`. `requests_sha256 = digest(requests)` (`afo/durable.py:26-31`, canonical JSON). No raw body, message, nonce or note text is included. These are the fields the parent design lists for the request projection (line 19): request id, job/attempt, note outcome, role/model/packet, pair digests, admission measurement digest, provider effect, reported tokens and reserved/charged tokens.

**Each logical request is counted once.**
- Only the binding owner's projection contributes rows (D2, `_combine` rule 1), and its request ids are unique (`:550`).
- C2a.2 proves that each of the owner's ledger rows belongs to it alone (`:553-559`) and that metadata, refusal and pre-registration evidence are disjoint per request (`:531-533`).
- A NOT_STARTED job has no ledger row and no request evidence (`_not_started_job` check 8). Any other job contributes no row, and its reason keeps the arm INCOMPLETE. A ledger row of the arm mission outside every arm job is `FOREIGN_REQUEST`.
- The mission wrapper reservation (`mission_reserved_tokens`, `mission_charged_tokens`) is reported per job and never added to request totals, as C2a.2 requires (refinement 2, line 85) and as `MissionLedger._usage` does (`afo/mission_ledger.py:101-104`).

#### Totals

`totals` has keys `"author"`, `"inspector"` and `"all"`. A row belongs to role `R` when `row["role"] == "swe3-" + R`. Every row has one of the two roles: a registered row's role is checked by the provenance scope (`afo/native_request_provenance.py:70`), and a pre-registration row's by C2a.2 (`:566`). `"all"` is the key-wise sum of the two roles (for `refusal_codes`, the summed counts). Each value is:

| Key | Definition over the role's rows |
| --- | --- |
| `requests` | count |
| `not_sent`, `sent_measured`, `sent_unknown`, `effect_unproven` | count per `effect` |
| `input_tokens`, `output_tokens`, `reported_tokens` | sum over `SENT_MEASURED` rows |
| `cached_tokens` | sum of non-null `cached_tokens` over `SENT_MEASURED` rows (a subset of input, never added to it) |
| `cached_unreported` | count of `SENT_MEASURED` rows with `cached_tokens is None` |
| `unknown_usage` | `sent_unknown + effect_unproven` |
| `unknown_charged_tokens` | sum of non-null `charged_tokens` over `SENT_UNKNOWN` and `EFFECT_UNPROVEN` rows: the charged upper bound of the unknown usage |
| `unknown_unbounded` | count of `EFFECT_UNPROVEN` rows with `charged_tokens is None` (no ledger row, closure unproven) |
| `reserved_tokens`, `charged_tokens` | sum of non-null values |
| `refusals` | count with `refusal_code is not None` |
| `refusal_codes` | `{code: count}` over those rows, keys sorted |
| `pre_registration_refusals` | count with `visit is None` |
| `notes_absent` | count with `note_outcome == "ABSENT"` |
| `note_refusals`, `note_transport_failures` | count with a non-null `note_refusal_code`, `note_transport_failure` |

Usage is never inferred from a context estimate, a note, a response length or a wrapper reservation.

#### Result

| Field | Source |
| --- | --- |
| `schema` | `ARM_SCHEMA` |
| `manifest_sha256` | `ref["sha256"]` |
| `case_id`, `repeat`, `arm`, `work_order` | step 1: `case["case_id"]`, `case["repeat"]`, `name`, `work_order` |
| `order_id`, `mission_id`, `order_state` | steps 1–2 |
| `attempts` | step 3: `[{"attempt_id", "seq", "state", "recovery_plan_id" (`record.get("recovery_plan_id")`), "job_id" (str or None), "job_class" (str or None)}]` in `seq` order |
| `binding_owner` | step 6 `owner` (str or None) |
| `arm_reasons` | `sorted(arm_reasons)` |
| `note_entries`, `note_bytes` | `notes["entries"]`, `notes["note_bytes"]` (`:796-797`) of the job with notes, else 0 |
| `jobs`, `requests`, `requests_sha256`, `totals`, `revoked`, `publication`, `reasons`, `outcome` | `_combine` |

#### Refusals

The function raises only `Refused(code)` with no detail. `code` is `INVALID`, `INCOMPLETE` or `BOUND` (`:30-32`), or the passed-through `provenance.OBSERVATION_BUSY` or `visit.OBSERVATION_BOUND`. It raises for:
- steps 0–3, the step 6 binding read, `_combine` rule 1, and step 11;
- any `BOUND`, busy or visit-bound code from a callee or from the shared deadline. A bound breach never yields a partial result.

From step 7 on, a callee's or helper's `INVALID` or `INCOMPLETE` becomes the typed job reason stated in steps 7–9, and the function returns. The outer clause is `except MAPPED as exc: raise Refused(_refusal_code(exc, reader)) from None`.

#### Bounds

- **Database.** One `ReadSnapshot`, opened by the caller with at most 200,000 rows, 256 MiB and 120 s (the entry predicate, step 0; the class defaults are larger, `afo/queue.py:1746-1748`). Every callee shares its row, byte and deadline budget, and C2a.2 re-checks the entry predicate (`:510-512`).
- **Time.** `_remaining(reader)` runs before each job, each callee and each C2a.4 call. C2a.4 receives `timeout_s=_remaining(reader)`. C2a.5b's `git` calls are bounded by `min(30, _remaining(reader))` (`afo/native_experiment_authority.py:526-530`).
- **Notes.** C2a.4 runs at most once per arm, with its own limits of 200,000 entries and 256 MiB (`:652-653`).
- **Visit inventories.** Only C2a.2 observes inventories, for the owner only. It runs at most twice (Q1) and observes twice each (`:527`, `:602`), each capped at 200,000 entries (`afo/native_experiment_visit.py:359-361`): at most 4 inventories and 800,000 entries per arm. `_not_started_job` lists one directory and requires it empty, so it reads no inventory.
- **Output.** `requests` has one entry per projection row, so it is bounded by the database row budget.

No native execution budget changes.

#### Fixture (`factory/python/tests/test_native_experiment_arm_requests.py`)

Imports `fx`, `seal`, `sign`, `add_sends`, `_stamp`, `_rewrite`, `_update` and `_AUDIT` from `test_native_experiment_job_authority` (importing `_AUDIT` also installs that module's audit hook once, `factory/python/tests/test_native_experiment_job_authority.py:25-34`), and `RUN`, `NONCE`, `_request`, `_event`, `_note`, `_registered`, `_scope`, `_set_attempt`, `_set_command`, `_set_execution`, `_clear_proof` and `_observe` from `test_native_experiment_accounting`, and `private_dir` from `test_native_experiment_manifest`. No existing test file changes.

- `settle(f, *, order="READY_FOR_OFFLINE_REVIEW", attempt="SUCCEEDED")`: `_update(f, "UPDATE afo_work_orders SET state=? WHERE order_id=?", order, f.job["order_id"])`; `f.attempt_record = {**f.attempt_record, "state": attempt}`; `_set_attempt(f, f.attempt_record)`. `SUCCEEDED` is in the attempt contract enum (`specs/005-autonomous-factory-operations/contracts/attempt.schema.json`), and `local_agent.request_for` does not read the order state (`afo/local_agent.py:65-67`), so the seal stays valid.
- **Rule for attempt helpers.** `settle` writes job 1's attempt from `f.attempt_record`, whose fixture value has `state="RUNNING"` and `fabro_run_id=RUN` (`factory/python/tests/test_native_experiment_accounting.py:113-115`). Every helper that changes job 1's attempt record therefore also assigns `f.attempt_record` (`settle`, `owner_not_started`), and tests change job 1's attempt state only through `settle`. Helpers that add attempt 2 or later write only their own attempt, so a later `settle` does not touch them.
- `arm(f)`: `identity = accounting.database_identity(f.root)`; `with ReadSnapshot(f.store.path, max_rows=200000, max_bytes=256 * 1024 * 1024) as reader: return accounting.observe_arm_requests(reader, f.root, f.job["native_experiment_ref"], f.arm["work_order"], database_id=identity)`.
- `job_event(f, jid, kind, value)`: as `_event`, for a given job id.
- `not_started(f, record, *, quiescence=True, failure_type="WORKORDER_LAUNCH_FAILED")`: the proof `{"kind": "LOCAL_LAUNCH_NOT_STARTED", "job_id", "launch_nonce", "lease_epoch", "failure_type", "evidence_ref"}` with the formula of `Executions.not_dispatched` (`afo/execution_lifecycle.py:173-180`), saved for `record["job_id"]` as `LAUNCH_NOT_STARTED` and `NATIVE_TERMINAL`, and as `QUIESCENCE` when `quiescence`. `WORKORDER_LAUNCH_FAILED` is the code a workorder refusal with a recorded admission refusal produces (`afo/line_recovery_product.py:281-282`; `afo/local_agent.py:436-442` keeps it as `failure_type`). Returns the proof.
- `add_attempt(f, *, seq=2, shape="not_started", quiescence=True, attempt_state=None, lease="RELEASED", submit=False, job=True)` adds attempt `seq` of the order and, when `job`, its registered job, as the real writers leave them. `attempt_state` defaults to `"DISPATCH_PENDING"` for `shape="not_dispatched"` and to `"FAILED"` otherwise. With `job=False` only the attempt row is written (an attempt refused before job registration):
  - `attempt = f.job["order_id"] + f"-a{seq}"`, `jid = _job_id(attempt)`, `nonce = "d" * 32`;
  - the job record `{**f.job, "job_id": jid, "nonce": nonce, "attempt_id": attempt}` without `native_fabro_instance_ref`;
  - the attempt row and record `{**f.attempt_record, "attempt_id": attempt, "attempt_seq": seq, "state": attempt_state, "factory_revision": "pending", "fabro_run_id": None, "evidence_refs": ["nonce:" + nonce]}`;
  - a `FABRO_LAUNCH` outbox row copied from job 1's (`f.command`) with `command_id = Store._command_id("FABRO_LAUNCH", "launch:" + attempt)`, `idempotency_key = "launch:" + attempt`, `attempt_id = attempt`, `ack_ref = None`, state `QUARANTINED`, and payload `{**f.payload, "attempt_id": attempt, "line_worker": {**f.payload["line_worker"], "attempt_id": attempt}}`;
  - a `PRODUCT` mission wrapper row copied from job 1's, with the row's `identity` and the record's `identity` both `jid` (`_product_context` compares both, `:197-198`);
  - a liveness row: `{**f.execution, "job_id": jid, "launch_nonce": nonce, "execution_id": "execution-" + digest([mission_id, jid, nonce])[:24], "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "NONE", "native_run_ids": [], "execution_liveness": "NOT_STARTED", "resource_lease": lease, "quiescence_evidence_ref": None}`, validated with `validate("execution-lifecycle", ...)` (the existing pattern, `factory/python/tests/test_native_experiment_accounting.py:655-668`);
  - by `shape`:
    - `"not_started"`: `not_started(f, record, quiescence=quiescence)`, and the `PRODUCT_NATIVE_ADMISSION_REFUSAL` row `{"job_id": jid, "nonce": nonce, "failure_type": "PRIVATE_PRODUCT_BINDING_CUSTODY_CHANGED"}` that `record_pre_native_refusal` saves for a refused binding install (`afo/line_recovery_product.py:708-714`, `afo/product_job.py:205`);
    - `"not_dispatched"`: the liveness record with `admission_state = "RESERVED"`, the attempt in `attempt_state`, the outbox `UNKNOWN`, and `{"kind": "NOT_DISPATCHED", "evidence_ref": "execution-intent:" + execution_id}` saved as `NATIVE_TERMINAL` and `QUIESCENCE` (as `factory/python/tests/test_native_experiment_accounting.py:485-497`);
    - `"recovery"`: as `"not_started"`, plus the attempt record's `recovery_plan_id = "plan-fixture"` and `checkpoint_refs = ["resume_from:" + f.case["upstream_order"]]` (`afo/checkpoints.py:76-80`), and the payload extended with `resume_from` and `recovery_plan_id` (`afo/checkpoints.py:86-87`);
  - a `PRODUCT_NATIVE_SUBMIT_INTENT` row `{"job_id": jid, "nonce": nonce}` when `submit`;
  - the binding file is not touched, so job 1 stays the owner.

  It returns `SimpleNamespace(job_id, attempt_id, job, execution, proof)`.
- `owner_not_started(f)`: makes job 1 a not-started owner, as a refusal inside `bind_native` after `prepare_evidence` leaves it: `_clear_proof(f)`; `f.attempt_record = {**f.attempt_record, "state": "FAILED", "factory_revision": "pending", "fabro_run_id": None}`; `_set_attempt(f, f.attempt_record)`; `_set_command(f, state="QUARANTINED", ack=None)`; `record = {**f.execution, "admission_state": "DISPATCH_INTENT_RECORDED", "identity_state": "NONE", "native_run_ids": [], "execution_liveness": "NOT_STARTED", "quiescence_evidence_ref": None}`; `validate("execution-lifecycle", record)`; `_set_execution(f, record)`; `not_started(f, record)`. Because `f.attempt_record` is updated, a later `settle(f, attempt="FAILED")` keeps `fabro_run_id: None`. The binding file and the empty `f.directory` stay.
- `spies(monkeypatch)` wraps `accounting.observe_job_requests`, `accounting.observe_job_notes`, `accounting._not_started_job` and `native_experiment_authority.observe_job_authority` and records the job id of each call. Module attributes are resolved at call time, and C2a.5b calls `acc.observe_job_requests` (`afo/native_experiment_authority.py:398`), so its inner call is recorded too.
- The baseline arm is: `fx`, `seal(f)`, `add_sends(f)` (a measured author and a measured inspector request), one `_note` per request on distinct tasks, `settle(f)`. Each INVALID or INCOMPLETE test first shows that this baseline is `ELIGIBLE` with `reasons == []`.

#### Tests

Each test names the defect it catches. Without the named check, the asserted outcome or field differs. Every test that expects INVALID or INCOMPLETE asserts the exact `reasons` list, and the exact `jobs[i]["reasons"]` of the job concerned.

1. **Baseline aggregation is exact.** On the baseline arm: `outcome == "ELIGIBLE"`; `requests[i] == {**_observe(f)["requests"][i], "job_id": f.job["job_id"], "attempt_id": f.job["attempt_id"], "note_outcome": "NOTED", "note_sha256": <sha256 of the note bytes>, "note_result": "VALID", "note_refusal_code": None, "note_transport_failure": None}`; `requests_sha256 == digest(requests)`; `totals["author"]` has `input_tokens == 12`, `output_tokens == 4`, `cached_tokens == 3`, `reported_tokens == 16`, `charged_tokens == 16`, and likewise the inspector; `totals["all"]["reported_tokens"] == 32`; `jobs[0]` has `authority == "VERIFIED"`, `mission_reserved_tokens` and `mission_charged_tokens` equal to `_observe(f)`'s, `binding_owner` true; `binding_owner == f.job["job_id"]`; `publication == "CURRENT"`; the result keys are exactly those of "Result". *Catches:* a wrong field mapping, double counting, adding cached tokens to input, and adding the wrapper into request totals.
2. **Unknown usage keeps the charged upper bound.** Build the baseline with `_request(f, 2, role="inspector", kind="unknown", sent_at=_stamp(f.t0 + timedelta(seconds=300)))` in place of the inspector send of `add_sends` (`factory/python/tests/test_native_experiment_job_authority.py:150-153`; `_stamp` is imported too) (sent, no usage, charge 281: any kind other than those `_request` names, `factory/python/tests/test_native_experiment_accounting.py:218-221`). `totals["inspector"]` has `sent_unknown == 1`, `unknown_usage == 1`, `unknown_charged_tokens == 281`, `reported_tokens == 0`; `reasons == ["PROVIDER_USAGE_UNKNOWN"]`; INCOMPLETE. *Catches:* treating unknown usage as zero, or dropping the charged bound.
3. **Reserved but never sent.** `_request(f, 3, kind="reserved")` with a REVISE note carrying `refusal_code="REQUEST_START_FENCED"` and no `receipt_sha256`. The row is `NOT_SENT` with tokens 0 and `charged_tokens == 281`; ELIGIBLE; `totals["author"]["charged_tokens"] == 16 + 281`. *Catches:* losing the reservation of a request that was never sent.
4. **A second attempt refused before native submission.** Baseline plus `add_attempt(f)`. ELIGIBLE; `attempts` has two entries; `jobs[1]` has `job_class == "NOT_STARTED"`, `launch_failure_type == "WORKORDER_LAUNCH_FAILED"`, `binding_owner` false, `mission_reserved_tokens == f.job["reserved_tokens"]`; `requests` equal to test 1's. Spies: C2a.5b once (job 1), C2a.2 once (job 1, inside C2a.5b), C2a.4 once (job 1), `_not_started_job` once (job 2). *Catches:* calling C2a.2 on the non-owner job, which refuses INVALID on the binding (D2); repeated observation of the VERIFIED job.
5. **Not-started proof** (parametrized, each on test 4's arm, with the expected job 2 class, reasons and outcome):
   - (a) `quiescence=False`: UNOBSERVED, `["JOB_UNOBSERVED"]`, INCOMPLETE;
   - (b) `submit=True`: INVALID, `["JOB_OBSERVATION_INVALID"]`, INVALID;
   - (c) a canonical ledger row for job 2 in the arm mission: INVALID, `["JOB_OBSERVATION_INVALID"]`, INVALID;
   - (d) `lease="HELD"`: UNOBSERVED, `["JOB_UNOBSERVED"]`, INCOMPLETE;
   - (e) the attempt record with `fabro_run_id = RUN`: INVALID, `["JOB_OBSERVATION_INVALID"]`, INVALID;
   - (f) `attempt_state="DISPATCH_PENDING"`: job 2 UNOBSERVED with `["JOB_UNOBSERVED"]`; arm `reasons == ["ATTEMPT_NOT_TERMINAL", "JOB_UNOBSERVED"]`, INCOMPLETE;
   - (g) job 2's evidence directory created with `private_dir(f.root, "state/afo/qualification-manifests/" + sha + "-evidence/" + jid)` (as `factory/python/tests/test_native_experiment_accounting.py:104`), then `visit.register(directory, {**_scope(f, 9), "job_id": jid, "attempt_id": attempt})`: INVALID, `["JOB_OBSERVATION_INVALID"]`, INVALID;
   - (h) `NATIVE_TERMINAL` with a different `failure_type` than `LAUNCH_NOT_STARTED`: INVALID, `["JOB_OBSERVATION_INVALID"]`, INVALID;
   - (i) the outbox row `ACKED` with `ack_ref = "fabro_run:" + RUN`: INVALID, `["JOB_OBSERVATION_INVALID"]`, INVALID;
   - (j) control: job 2's evidence directory created as in (g) and left empty: ELIGIBLE.

   *Catches,* in order: an interrupted settlement taken as proof; a submit intent contradicting the proof; a request under a job claimed to have none; a held lease; a native run under a not-started proof; an unsettled attempt; a registered visit under a not-started job; a terminal copy differing from the proof; a native ACK; and (j) a rule stricter than the code.
6. **Launch unsettled.** `add_attempt(f)` then delete its `LAUNCH_NOT_STARTED` row. Job 2 is UNOBSERVED with `["JOB_LAUNCH_UNSETTLED"]`; INCOMPLETE; the spies show no call for job 2. *Catches:* calling C2a.2 on a non-owner (INVALID instead of INCOMPLETE), or skipping an unsettled job.
7. **Closure unproven keeps usage and skips notes.** Baseline, then `_clear_proof(f)`. Job 1: `authority == "INCOMPLETE"`, `closure == "UNPROVEN"`, and `reasons == sorted({"AUTHORITY_UNVERIFIED", "NATIVE_CLOSURE_UNPROVEN"} | {r for row in _observe(f)["requests"] for r in row["reasons"]})` (the row reasons C2a.2 itself reports after the same change); every row has `note_outcome == "UNOBSERVED"`; `totals["all"]["reported_tokens"] == 32`; spies: C2a.2 twice for job 1, C2a.4 not called. *Catches:* dropping the known cost of a non-CLOSED job, and calling C2a.4 on a non-CLOSED projection.
8. **Authority incomplete with a CLOSED projection.** Baseline, then rename `f.repo` away (C2a.5b test 8(d)). `closure == "CLOSED"`; notes observed (`note_outcome == "NOTED"`); INCOMPLETE with `reasons == ["AUTHORITY_UNVERIFIED"]`. *Catches:* treating an unverified authority as eligible.
9. **Authority invalid.** Baseline, then the order row's `policy_sha256` set to `digest("other")` (C2a.5b test 5(a)). `reasons == ["JOB_OBSERVATION_INVALID"]`, INVALID; C2a.2 called exactly once (no fallback after INVALID). *Catches:* an INVALID authority masked by the fallback.
10. **Absent note.** Baseline without the inspector note: `reasons == ["NOTE_ABSENT"]`, INCOMPLETE, and the inspector's 16 tokens are still in `totals`. *Catches:* crediting an arm with an unpublished outcome, or dropping its cost.
11. **Notes invalid.** Baseline plus a second note carrying the author request id on another task (C2a.4 test 4, first case): `reasons == ["NOTES_INVALID"]`, INVALID; every row has `note_outcome == "UNOBSERVED"`. *Catches:* swallowing a C2a.4 refusal.
12. **Typed-refusal cross-check** (parametrized; each starts from a row and note that pass, then changes one note field; each case asserts `outcome` and `reasons` exactly):

    | Case | Row | Note | `reasons`, outcome |
    | --- | --- | --- | --- |
    | X0a | `kind="unmeasured", pair=False` | REVISE with `refusal_code=7` | `["NOTE_REFUSAL_CONFLICT"]`, INVALID, returned (not raised): X1–X5 do not run, so X3's `startswith` never sees an `int` |
    | X0b | `kind="unmeasured", pair=False` | REVISE with `transport_failure="not a class"` | `["NOTE_REFUSAL_CONFLICT"]`, INVALID |
    | X1a | measured author | VALID with `refusal_code="CAPABILITY_LIMIT"` | `["NOTE_REFUSAL_CONFLICT"]`, INVALID |
    | X1b | measured author | REVISE with `refusal_code="CAPABILITY_LIMIT"` and `transport_failure="TIMEOUT"`, no receipt | `["NOTE_REFUSAL_CONFLICT"]`, INVALID |
    | X2 | `kind="reserved"` | REVISE with neither field, no receipt | `["NOTE_EFFECT_CONFLICT"]`, INVALID |
    | X3 | measured author | REVISE with `refusal_code="admission_queue_full"`, no receipt | `["NOTE_EFFECT_CONFLICT"]`, INVALID |
    | X3 control | `kind="unmeasured", pair=False` | REVISE with `refusal_code="admission_queue_full"` | `[]`, ELIGIBLE |
    | X4 | `kind="unmeasured", pair=False` | WAITING_FOR_GATEWAY with `refusal_code="admission_queue_full"` | `["NOTE_REFUSAL_CONFLICT"]`, INVALID |
    | X4 control | same row | WAITING_FOR_GATEWAY with `refusal_code="admission_wait_timeout"` | `[]`, ELIGIBLE |
    | X5 | `kind="refused"` (code `CAPABILITY_LIMIT`) | REVISE with `refusal_code="OTHER_CODE"` | `["NOTE_REFUSAL_CONFLICT"]`, INVALID |
    | X5 control a | same | REVISE with `refusal_code="CAPABILITY_LIMIT"` | `[]`, ELIGIBLE |
    | X5 control b | same | REVISE with `transport_failure="TIMEOUT"` and no `refusal_code` | `[]`, ELIGIBLE |
    | X5 control c | same | REVISE with `refusal_code="HTTP_500"` | `[]`, ELIGIBLE |
    | X5 control d | same (`CAPABILITY_LIMIT`, answered with status 400) | REVISE with `refusal_code="HTTP_400"` (body not parsed, `lrtx/structured.py:630-631`) | `[]`, ELIGIBLE |
    | X5 status | same | REVISE with `refusal_code="HTTP_429"` (the wrong status for this code) | `["NOTE_REFUSAL_CONFLICT"]`, INVALID |
    | X5 fallback | `kind="refused"`, then its `REQUEST_REFUSAL` record rewritten with code `"9LIMIT.X"` (valid for C2a.2 `_code`, `:57-58`; not for `STRUCTURED_CODE`) and its `sha256` recomputed, via `_update` | REVISE with `refusal_code="HTTP_429"` | `[]`, ELIGIBLE; with `"9LIMIT.X"` in the note: `["NOTE_REFUSAL_CONFLICT"]`, INVALID |

    *Catches:* each rule X0–X5 individually; the controls catch a rule that is stricter than the code.
13. **A foreign job's note.** Baseline plus `_note(f, donor, task="foreign", request_id=<unregistered id>, native_job_id="afo-product-" + "0" * 24)`. C2a.4 lists it in `other_job_notes`; `reasons == ["OTHER_JOB_NOTE_CONFLICT"]`, INVALID, on `jobs[0]`. *Catches:* the C2a.4 gap (D4); without `_combine` rule 2 the arm is ELIGIBLE.
14. **A not-started job's note.** Test 4's arm plus such a note with `native_job_id` = job 2: `reasons == ["OTHER_JOB_NOTE_CONFLICT"]`, INVALID. *Catches:* a note attributed to a job that never ran.
15. **An unverified other-job note.** Test 6's arm (job 2 unsettled) plus such a note for job 2: `reasons == ["JOB_LAUNCH_UNSETTLED", "OTHER_JOB_NOTE_UNVERIFIED"]`, INCOMPLETE. *Catches:* silently accepting a note whose job could not be observed, or calling it a conflict.
16. **Foreign mission ledger row.** Baseline plus an `afo_request_ledger` row with the arm mission and `job_id = "afo-product-" + "1" * 24`: `reasons == ["FOREIGN_REQUEST"]`, `arm_reasons == ["FOREIGN_REQUEST"]`, INVALID, and every `jobs[i]["reasons"] == []`. *Catches:* a request charged to the arm mission outside every arm job; an arm reason recorded on a job.
17. **Mission executions.** (a) A `PRODUCT` execution with identity `"afo-product-" + "2" * 24` in the arm mission: `["FOREIGN_MISSION_EXECUTION"]`, INVALID. (b) Parametrized over `DIAGNOSIS`, `MAINTENANCE` and `LEARNING`: such an execution in the arm mission, plus a ledger row under its identity: `["NON_PRODUCT_MISSION_EXECUTION"]`, INCOMPLETE (no `FOREIGN_REQUEST`). *Catches:* foreign product cost; uncounted planner cost.
18. **Terminality** (parametrized): `settle(f, order="RUNNING")` gives `["ORDER_NOT_TERMINAL"]`; `settle(f, attempt="RUNNING")` gives `["ATTEMPT_NOT_TERMINAL"]`; both INCOMPLETE. *Catches:* aggregating an order that can still create attempts.
19. **`_combine` (unit).** Built from one real baseline C2a.5b result and C2a.4 result. (a) Two entries that both carry a projection: `Refused(INVALID)`. (b) One OBSERVED entry with job reason `NOTE_ABSENT` and `arm_reasons = {"ORDER_NOT_TERMINAL"}`: `jobs[0]["reasons"] == ["NOTE_ABSENT"]`, `reasons == ["NOTE_ABSENT", "ORDER_NOT_TERMINAL"]`, INCOMPLETE. (c) The return keys are exactly the eight listed. (d) `set(ARM_INVALID_REASONS).isdisjoint(ARM_INCOMPLETE_REASONS)` and `set(ARM_LEVEL_REASONS) <= set(ARM_INVALID_REASONS) | set(ARM_INCOMPLETE_REASONS)`. (e) With an entry whose notes list an other-job note, `deepcopy` of `arm_reasons` and `entries` taken before the call equals them after it, while the returned job carries the added reason. *Catches:* counting a request twice through two projections; a reason recorded at the wrong level; an unclassified reason; a `_combine` that mutates its input.
20. **Binding.** (a) The binding file rewritten (chmod, write, chmod 0400) to a job id outside the arm: `reasons == ["BINDING_FOREIGN", "JOB_LAUNCH_UNSETTLED"]`, INVALID, `binding_owner is None`. (b) The binding file removed, job 1 without a not-started proof: `["JOB_LAUNCH_UNSETTLED"]`, INCOMPLETE. *Catches:* trusting an unowned binding; calling C2a.2 without an owner.
21. **No product job.** On `fx` with `settle(f)` and no sends (so no ledger row names job 1), delete job 1's `afo_product_jobs`, `afo_mission_executions`, `afo_execution_liveness` and `afo_execution_evidence` rows. (a) Also unlink the binding file: `attempts[0]["job_id"] is None`, `jobs == []`, `reasons == ["NO_PRODUCT_JOB"]`, INCOMPLETE. (b) Leave the binding file: the same exact result (no `BINDING_FOREIGN`, because step 6 is skipped when no job exists). *Catches:* reporting an empty arm as complete; reading a binding when there is no job to own it.
22. **Bounds.** (a) An expired deadline before the call, and (b) a spy on C2a.4 that advances `accounting.time.monotonic` past `reader.deadline`: both raise `BOUND` with no result. (c) The spy records `max_entries == NOTE_ENTRY_LIMIT`, `max_bytes == NOTE_BYTE_LIMIT` and `0 < timeout_s <= 120`. (d) `NOTE_ENTRY_LIMIT` patched to the measured `note_entries - 1`: BOUND. *Catches:* a partial result after a bound breach; note limits that are not wired.
23. **Read-only.** The C2a.5b audit-hook pattern (`factory/python/tests/test_native_experiment_job_authority.py:372-393`, with `sys.dont_write_bytecode` set and the imported `_AUDIT`) around one call on test 4's arm: no write-mode `open`, no `os.mkdir`, `os.rename`, `os.remove`, `os.rmdir`, `os.chmod` or `os.link`; `subprocess.Popen` events are exactly 4 `git` and 31 `ssh-keygen`; the database file is byte-identical before and after. *Catches:* any write, and extra subprocess calls from the not-started path.
24. **Inputs** (each INVALID): an unknown `work_order`; a `manifest_ref` with another path; a `database_id` of `(0, 0)`; a reader opened with `max_rows=200001`; `FORGE_STATE_DIR` pointing elsewhere. Order row absent (fresh `work_order` of another manifest arm): INCOMPLETE. *Catches:* observing the wrong arm or store.
25. **Revocation does not change accounting.** After the seal, the live Line `revoked.txt` names G3 (C2a.5b test 9): ELIGIBLE, `publication == "REVOKED"`, `revoked == [f.G3]`. *Catches:* conflating publication with accounting.
26. **Pre-registration refusal.** Baseline plus `_request(f, 4, kind="pre")`: the row has `note_outcome is None`; `totals["author"]` has `pre_registration_refusals == 1`, `refusals == 1`, `refusal_codes == {"FIXTURE_REFUSAL": 1}`; ELIGIBLE. *Catches:* demanding a note for a refusal that cannot have one, or losing the refusal count.
27. **Not-started owner with an existing empty evidence directory.** `fx`, `seal(f)`, no sends, `owner_not_started(f)`, `settle(f, attempt="FAILED")`. `f.directory` exists and is empty, and the binding file names job 1. ELIGIBLE with `reasons == []`; `jobs[0]` has `job_class == "NOT_STARTED"`, `binding_owner` true, `launch_failure_type == "WORKORDER_LAUNCH_FAILED"`; `requests == []`; spies: no C2a.5b, C2a.2 or C2a.4 call, `_not_started_job` once. *Catches:* requiring the evidence directory to be absent (a job refused inside `bind_native` after `afo/line_recovery_product.py:426` has it); calling C2a.2 for an owner with a not-started proof.
28. **Not dispatched.** (a) Baseline plus `add_attempt(f, shape="not_dispatched")` (attempt `DISPATCH_PENDING`). Job 2 is UNOBSERVED with `["JOB_NOT_DISPATCHED"]`; `reasons == ["ATTEMPT_NOT_TERMINAL", "JOB_NOT_DISPATCHED"]`; INCOMPLETE; no `_not_started_job` call. (b) The same with `attempt_state="FAILED"`, as `afo/line_orders.py:1771-1775` can leave it: `reasons == ["JOB_NOT_DISPATCHED"]`, INCOMPLETE. *Catches:* labelling a settled not-dispatched job as unsettled (D6), or crediting it, including once its attempt is terminal.
29. **Recovery attempt.** (a) Baseline plus `add_attempt(f, shape="recovery")`. Job 2 is UNOBSERVED with `jobs[1]["reasons"] == []`; `arm_reasons == reasons == ["RECOVERY_ATTEMPT"]`; `attempts[1]["recovery_plan_id"] == "plan-fixture"` and `attempts[0]["recovery_plan_id"] is None` (the fixture record has no such key); INCOMPLETE, not INVALID; no `_not_started_job` call. (b) Baseline plus `add_attempt(f, shape="recovery", job=False)` (the Line durable recovery shape, which never registers a job, D7): `attempts[1]["job_id"] is None`, `reasons == ["RECOVERY_ATTEMPT"]`, INCOMPLETE. *Catches:* a `KeyError` on an attempt record without `recovery_plan_id`; running the C2a.2 launch-command check on a recovery attempt, which refuses its payload (D7) and would make the arm INVALID; an arm with a jobless recovery attempt reported ELIGIBLE (Q10).
30. **`_refusal_code` (unit, parametrized).** One case per table row of `_refusal_code`, including each named `QueueError` code, each named SQLite error code (built as `sqlite3.OperationalError` with `sqlite_errorcode` set), each pass-through `Refused` code, `visit.INCOMPLETE`, another `Refused` code, `FileNotFoundError`, `PermissionError`, `yaml.YAMLError` and `jsonschema.exceptions.ValidationError`; and `RuntimeError` is not caught. *Catches:* a mapping that differs from C2a.2's chain or misses a type that the arm's own calls raise.
31. **Evidence-directory custody after `_not_started_job`** (test 4's arm; a spy wraps `accounting._not_started_job` and acts after it returns for job 2). (a) Job 2's evidence directory is absent; the spy then creates it with `private_dir`: `Refused(INCOMPLETE)`, no result. (b) Job 2's evidence directory exists and is empty; the spy then writes one file into it: `Refused(INVALID)`, no result (`INPUT_CHANGED` from the recheck, mapped by `_refusal_code`). *Catches:* an absent directory that is never rechecked; an empty-directory listing that is not recorded for the recheck.

#### Procedure

Use the C2a.3a qualification procedure with trial prefix `c2a6-`:
- the C2a.5b file set plus `factory/python/tests/test_native_experiment_arm_requests.py`. The existing C2a.2, C2a.4 and C2a.5b tests prove the two C2a.2 changes are behaviour-preserving;
- zero grouped skips;
- `python3 tests/spec/validate_design.py` and SDD-1.

A fresh, independent Goldfish source review follows.

#### Not established by this slice

- The oracle (`forge-c/native-experiment-oracle/1`) and oracle credit.
- Timing: start/terminal receipts, boot id, elapsed seconds.
- The native handoff (`swe3_disposition.verified_handoff`) and package verdict.
- Publication of `forge-c/native-experiment-arm-evidence/1`, and retention of the per-request projections under the private qualification evidence directory.
- Once-per-arm source and input proof: `native_experiment_manifest._arm_inputs` (`afo/native_experiment_manifest.py:340-358`) and `verify_source_proof` (`:269-305` there), which C2a.2 refinement 1 assigns to the outer projector.
- The C2b comparison and the C2c runner.
- Accounting of non-product (`DIAGNOSIS`, `MAINTENANCE`, `LEARNING`) executions in the arm mission. They make the arm INCOMPLETE; they are not counted (Q4).
- Accounting of recovery attempts (`RECOVERY_ATTEMPT`, D7) and of continuation orders linked to the arm mission (`FOREIGN_MISSION_EXECUTION`).
- A credit for a `NOT_DISPATCHED` settlement (`JOB_NOT_DISPATCHED`, D6). The code would support one (a `RESERVED` job cannot reserve or send); withholding it is a quality-first policy choice, and the reason stays whatever the attempt's state.
- The task notes of an arm with no OBSERVED job (Q9).
- A definition of task-level "retries" for C2b. This slice reports attempts, refusals and per-request outcomes only.
- Any reconciliation, repair or settlement of an unsettled job.

#### Open questions for Stage 9

| Id | Question | Proposed answer |
| --- | --- | --- |
| Q1 | C2a.2 runs twice when C2a.5b refuses INCOMPLETE. Strict "exactly once" needs a `projection=` keyword on `observe_job_authority`, which changes frozen C2a.5b | Accept the second run: it happens only on the non-eligible path, on the same snapshot |
| Q2 | This slice changes frozen C2a.2 code: the `check_binding` keyword on `_product_context` (with `BINDING_FIELDS` in place of the inline tuple) and the `_liveness` extraction from `:243-249` | Both are behaviour-preserving; the unchanged C2a.2 tests are the evidence. The except chain is not extracted; `_refusal_code` reproduces it and test 30 pins it |
| Q3 | A non-owner job without a proof is INCOMPLETE (`JOB_LAUNCH_UNSETTLED`), not INVALID, even if it has native evidence | Never eligible either way. INVALID would need a C2a.2 projection, which the binding check forbids |
| Q4 | A recovery planner run charged to the arm mission makes the arm INCOMPLETE permanently | Decided (implementation owner, quality first): any non-product execution charged to the arm mission is a confound of the controlled comparison, so the arm stays INCOMPLETE with its typed reason. No accounting of planner or maintenance jobs is added |
| Q5 | X2 and X3 depend on gateway routing | Answers to a request with a durable binding on `/chat/completions`, all in `llm_gateway.py`: `MODEL_SUSPENDED` 503 (`:460-461`); `cost_cap` 429 (`:462-465`); invalid JSON 400 with no `type`, seen as `HTTP_400` (`:472-473`); a native-header binding refusal 429 (`:487-488`); a sanitize refusal 400 (`:493-501`); then the durable route (`:502-503`): `admission_<reason>` 429 (`:645-651`), a receive, measurement or reservation refusal 400 or 429 (`:703-709`), a refusal after the reservation 429 (`:753-755`), outcome unknown 502 (`:756-768`), and the provider's answer after `start` (`:719`, `:747-750`); an unhandled exception gives a non-JSON 500, seen as `HTTP_500` (`lrtx/structured.py:624-631`). Every answer before `:679` leaves no receiver capture and no ledger row, and every one except the last is non-2xx, so it carries a `refusal_code` and X2 does not apply. Client side, `lrtx/swe3_tasks.py:417-422` sends an inspector recovery visit to `FORGE_SWE3_INSPECTOR_OUTPUT_RECOVERY_URL` (same host only). That endpoint could answer 2xx without a ledger row of this arm; X2 then makes the arm INVALID, which is conservative. The variable is refused in a grouped native render scope (`afo/grouped_native_source.py:83`) and in the private prepared launch environment (`afo/private_prepared_launch.py:507-511`), and allowed in the ordinary graph environment (`lrtx/swe3_order.py:106`) |
| Q6 | No arm-wide visit-inventory cap was specified | Bound is concrete: at most 4 inventories of at most 200,000 entries each, all for the owner (see "Bounds"); `_not_started_job` reads no inventory. The shared 120 s deadline bounds the total time |
| Q7 | `queue-fsm.yaml` is marked `status: SPECIFICATION_ONLY` (`:2` there), although `Store._transition` enforces its edges | Use it; the terminal states have no exits |
| Q8 | Rules unreachable through real data | Removed: the cross-job duplicate check, a second note budget, and the other-job-note branches for an OBSERVED other job. The one remaining guard (`_combine` rule 1) is unit-tested (test 19) |
| Q9 | An arm whose jobs are all NOT_STARTED is ELIGIBLE without reading task notes, because C2a.4 needs a CLOSED projection (`:699`) | Accept. Notes carry no cost (usage comes only from the ledger). Each NOT_STARTED job has an empty evidence directory, so no visit, and a note gets native fields only after a visit registration (`lrtx/swe3_tasks.py:403-413`). A stray note cannot change any total |
| Q10 | Any recovery attempt makes the arm INCOMPLETE (`RECOVERY_ATTEMPT`), although C2a.2 would refuse its job INVALID on the launch-command payload (D7) | Accepted by both re-audits. The payload shape is legitimate factory behaviour, not contradictory evidence; INCOMPLETE matches the Q4 treatment of recovery planner runs. An arm with any recovery attempt, with or without a job, is never ELIGIBLE, even if that attempt is the binding owner and ran: rule 7(a) precedes rule 7(c), and `RECOVERY_ATTEMPT` is an arm reason |
| Q11 | A continuation order linked to the arm mission makes the arm INVALID (`FOREIGN_MISSION_EXECUTION`) | Accept: its product jobs are outside the arm's order and the controlled comparison. Revisit if a native experiment ever uses continuations |

#### Deferred items and where this slice resolves them

| Deferred item | Source | Resolution |
| --- | --- | --- |
| Arm aggregation over all jobs and attempts | C2a.4 line 664; C2a.5b line 1582; parent line 11 | Steps 3–10 |
| Typed-refusal and transport cross-check against `refusal_code` and `effect` | C2a.4 line 664 and §6 | Step 9, rules X0–X5, test 12 |
| Jobs refused before native submission | C2a.5b line 1367 | D1; `_not_started_job`; tests 4–6, 27 |
| Do not observe twice; reuse the C2a.5b `projection` | C2a.5b line 1465 | Step 8; Q1 states the one exception |
| Other-job notes | C2a.4 §5 and §7; C2a.5b line 1582 | D4; `_combine` rule 2; tests 13–15 |
| `ABSENT` makes the arm INCOMPLETE, cost still counted; `CONFLICTING` makes it INVALID | C2a.3b §4, amended by C2a.4 §6 | `NOTE_ABSENT`; `NOTES_INVALID`; tests 10–11 |
| No duplicate or foreign request ids | parent line 11 | D2 (one projection); step 4; `_combine` rule 1; tests 16, 17, 19 |
| Count each logical durable request once; never sum wrapper and request reservations | parent line 13; C2a.2 refinement 2 | "Each logical request is counted once"; test 1 |
| Unknown or ambiguous job never evidence of zero cost | parent line 11 | `JOB_UNOBSERVED`, `JOB_LAUNCH_UNSETTLED`, `JOB_NOT_DISPATCHED`, `RECOVERY_ATTEMPT`, `NATIVE_CLOSURE_UNPROVEN`, `unknown_unbounded`; tests 6, 7, 28, 29 |
| Unknown usage keeps the charged upper bound | parent line 15 | `unknown_charged_tokens`; test 2 |
| Pre-registration refusals, with no provider send, count as attempts and refusals | parent line 13 | `pre_registration_refusals`, `refusals`; test 26 |
| Digest of the sorted canonical per-request projections | parent line 19 | `requests_sha256`; test 1 |
| Current revocation classifies, never refuses | C2a.5b step 8; parent line 9 | `publication`, `revoked`; test 25 |
| Bound breach is explicit, never a partial eligible projection | parent line 13 | "Bounds", "Refusals"; test 22 |

#### Stage 9 readiness resolution (revision 1 → 2)

Reviewers: **CD** = codebase details (technical accuracy, 6 Major, 10 Nit); **IR** = implementation readiness (3 Major, 11 Nit). Every Major is resolved. Every Nit is resolved; none is kept.

| Finding | Reviewer | Resolution |
| --- | --- | --- |
| Major: the `_liveness` extraction from `:242-249` removes `job_id`, which `:263-284` still use (NameError) | CD M1 | Extract `:243-249` only; `_execution` keeps `:242` ("Changes to C2a.2 helpers", item 2) |
| Major: the `binding=` keyword collides with the local `binding` path at `:154` | CD M2; IR N1 | Renamed `check_binding`; the reason is stated (item 1) |
| Major: test 21 leaves the binding file, so it gets `BINDING_FOREIGN` (INVALID) instead of the expected INCOMPLETE `NO_PRODUCT_JOB` | CD M3; IR M1 | Test 21(a) unlinks the binding and expects exactly `["NO_PRODUCT_JOB"]`. Step 6 is skipped when no job exists, so `BINDING_FOREIGN` is never added then; test 21(b) proves it with the binding left in place |
| Major: Q5 inaccurate; the gateway answers bound requests before `:502`, and the inspector recovery URL can give a 2xx without a ledger row | CD M4 | Q5 replaced by the full route list with lines, including `lrtx/swe3_tasks.py:417-422`; X2 on that route is stated as conservative INVALID; X2 now says 2xx |
| Major: a `NOT_DISPATCHED` settlement (`afo/execution_lifecycle.py:305-308`, `:469-471`, `:489`; `:300-303`) is labelled `JOB_LAUNCH_UNSETTLED` forever | CD M5 | New rule 7(d) gives the distinct reason `JOB_NOT_DISPATCHED`; listed under "Not established"; test 28. (Revision 2's basis was wrong; revision 3 restates D6 as a policy choice, see re-audit row CD N-M3) |
| Major: no test for a not-started owner with an existing empty evidence directory | CD M6 | Test 27 expects ELIGIBLE. `_not_started_job` check 9 now requires an empty listing, recorded for the recheck, instead of a visit inventory; test 5(j) is the non-owner control |
| Major: attempt creators for `seq >= 2` uncited; a recovery attempt's payload fails `_launch_command` (`:219`) and makes the arm INVALID | IR M2 | D7 cites both writers (`afo/queue.py:1535-1572`, `:1392-1394`; `afo/checkpoints.py:60-89` via `afo/recovery.py:500`, `:627`) and decides from code that the second option holds (the job is registered; no earlier refusal). New rule 7(a) skips the C2a.2 checks and `RECOVERY_ATTEMPT` (INCOMPLETE, Q10) is recorded (an arm reason since revision 3); fixture `shape="recovery"` uses the `new_attempt` shape; test 29 |
| Major: `_combine` return shape, per-job versus top-level reasons, and `jobs[]` field sources undefined | IR M3 | New section "Per-job entry and `_combine`": exact entry keys, exact eight return keys, `ARM_LEVEL_REASONS` and the recording rule, and a source for every `jobs[i]` field; test 19 |
| Nit: citation offsets | CD N1 | Every changed citation re-read in the mirror; corrected, among others: `afo/line_recovery_product.py:423`, `:426`, `:460-469`, `:493-497`; `afo/product_job.py:22-33`, `:43-63`, `:160-177`; `:540-541`; citation bases defined at the top. (Revision 2 also shifted three `afo/native_experiment_authority.py` citations wrongly; revision 3 restores `:396`, `:398`, `:399`, see re-audit row CD N4) |
| Nit: the role guarantee is `afo/native_request_provenance.py:70` and `:566`, not `:392` | CD N2 | "Totals" cites both |
| Nit: `LEARNING` is a mission execution kind (`afo/mission_ledger.py:178`) | CD N3 | Step 4 names it; test 17(b) parametrizes it |
| Nit: in X5, a raising `meter.refusal` gives `HTTP_500` | CD N4 | X5 accepts `HTTP_500` with its grounding (`llm_gateway.py:705`, `:219-228`); test 12 "X5 control c" |
| Nit: note `refusal_code` and `transport_failure` are untyped | CD N5 | New rule X0; tests X0a, X0b |
| Nit: fixture `failure_type` should be `WORKORDER_LAUNCH_FAILED`; test 2 should use kind `"unknown"`; test 5(g) needs the directory | CD N6 | All three applied; the admission refusal row carries `PRIVATE_PRODUCT_BINDING_CUSTODY_CHANGED`; test 5(g) creates the directory with `private_dir` |
| Nit: a shared except mapper; reuse `_evidence`; `BINDING_FIELDS` duplicates `:159-160` | CD N7 | `_refusal_code` is the one mapper for the arm and its per-job rules (test 30); the C2a.2 chain is not edited (Q2). Rules 7(b) and 7(d) use `_evidence`. `BINDING_FIELDS` replaces the inline tuple at `:159-160` |
| Nit: continuation orders (`afo/mission_ledger.py:62-74`) give `FOREIGN_MISSION_EXECUTION` | CD N8 | Documented in step 4, Q11 and "Not established" |
| Nit: `yaml.YAMLError` is not mapped | CD N9 | `_refusal_code` maps it and the two `jsonschema` errors to INVALID, as C2a.5b does |
| Nit: Q6 needs a concrete bound | CD N10 | Q6 and "Bounds": at most 4 inventories of at most 200,000 entries |
| Nit: `_not_started_job` needs the case and arm to compare | IR N2 | Signature takes `case_id` and `arm_name`; check 1 compares them |
| Nit: X5 `HTTP_<status>` fallback (`lrtx/structured.py:630-631`; 400 for `CAPABILITY_LIMIT`, `llm_gateway.py:707-708`) | IR N3 | Partly resolved in revision 2; completed in revision 3 (re-audit row IR N1): X5 accepts the status-derived `HTTP_<status>` |
| Nit: dead other-job-note branches in step 10 | IR N4 | Removed: with one projection, the other job is never OBSERVED; two branches remain, both tested (tests 13–15) |
| Nit: test 23 needs the `_AUDIT` import | IR N5 | The fixture imports `_AUDIT`; test 23 cites the pattern and `sys.dont_write_bytecode` |
| Nit: fixture details | IR N6 | Fixture rewritten with exact rows and records, `owner_not_started`, three `add_attempt` shapes, and the existing test patterns cited |
| Nit: test 12 assertions are loose | IR N7 | Every case asserts `reasons` and `outcome` exactly; every INVALID/INCOMPLETE test asserts exact reasons |
| Nit: the reads-only list is incomplete | IR N8 | "Entry point" lists every read source, including `state_dir()`, schema files, the line-order spec and the revocation files |
| Nit: steps 4–6 add reasons but the text says they raise | IR N9 | The step preamble now states which steps raise and which add arm or job reasons |
| Nit: an all-NOT_STARTED arm never inspects notes | IR N10 | Resolved by decision Q9, made consistent with the coordinator-required ELIGIBLE outcome of test 27; listed under "Not established" |
| Nit: `ARM_SCHEMA` defined twice; path bases unclear | IR N11 | Defined once (constants); "Citation bases" paragraph; the Files table uses repository-root paths |

#### Stage 9 re-audit resolution (revision 2 → 3)

Re-audits of revision 2 (`ba5093e4`): **IR** = readiness (1 Major, 6 Nits); **CD** = codebase (3 Majors, 4 Nits). Both accepted Q9, Q10 and Q11. Every finding is resolved below; revision 3 is final under the bounded rule.

| Finding | Reviewer | Resolution |
| --- | --- | --- |
| Major: step 3 reads `record["recovery_plan_id"]`, a `KeyError` on the fixture attempt (`factory/python/tests/test_native_experiment_accounting.py:113-115`; the key is optional in `attempt.schema.json:6-15`) | IR Major; CD N-M2 | Step 3 and `attempts[]` use `record.get("recovery_plan_id")`; the "recovery attempt" term cites the optional key and both writers (`afo/queue.py:1548`, `afo/checkpoints.py:78`); test 29(a) asserts `attempts[0]["recovery_plan_id"] is None` |
| Major: test 27 calls `settle(f, attempt="FAILED")`, which rewrites the attempt from `f.attempt_record` with `fabro_run_id=RUN` and makes check 7 INVALID | CD N-M1 | `owner_not_started` (and `settle`) assign `f.attempt_record`; a new fixture rule says every helper that changes job 1's attempt does so and tests change it only through `settle`. Every other `settle` combination was checked: test 18 now uses `settle(f, attempt="RUNNING")` and `settle(f, order="RUNNING")`; `add_attempt` writes only its own attempt, which `settle` never touches (tests 4–6, 14, 15, 23, 28, 29) |
| Major: D6's basis was wrong; a `RESERVED` job cannot reserve or send (`afo/request_admission.py:56-58` → `afo/product_job.py:402-415`; `afo/mission_ledger.py:370`; `afo/execution_lifecycle.py:67`, `:164-167`), and `afo/line_orders.py:1771-1775` can move the attempt to `FAILED` | CD N-M3 | D6 restated as a quality-first policy choice (INCOMPLETE, no credit) with those code facts; the wrong claims are deleted; the reason stays `JOB_NOT_DISPATCHED` whatever the attempt's state (rule 7(d)); test 28(b) with a `FAILED` attempt; "Not established" updated |
| Nit: X5 should accept the status-derived `HTTP_<status>` (`lrtx/structured.py:630-631`) besides `expected` and `HTTP_500` | IR N1 | X5's `allowed` set is `expected` (if in the grammar), `HTTP_400` or `HTTP_429` by the row's code, and `HTTP_500`; test 12 adds "X5 control d" (`HTTP_400` on a `CAPABILITY_LIMIT` row, ELIGIBLE) and "X5 status" (`HTTP_429` on it, INVALID) |
| Nit: evaluate X1–X5 only when X0 passes | IR N2; CD N1 | A failed X0 returns exactly `{"NOTE_REFUSAL_CONFLICT"}` without running X1–X5; test X0a uses an `int` code on a row where X3 would otherwise raise |
| Nit: `_combine` is called pure but mutates `reasons` | IR N3 | `_combine` copies `arm_reasons` and every entry (with its `reasons` set) first and never mutates its arguments; test 19(e) |
| Nit: `owner_not_started` must pass the record; the copied wrapper row must set its `identity` (`:197-198`) | IR N4 | `owner_not_started` builds, validates and passes `record` to `not_started`; `add_attempt` sets both the row's and the record's `identity` to `jid` |
| Nit: an evidence directory absent at step 9 is not rechecked at step 11 (`afo/private_prepared_launch.py:365-369`) | IR N5 | `_not_started_job` returns `absent_directory`; step 11 requires `not os.path.lexists(path)`, else INCOMPLETE (the C2a.4 pattern, `:785`); test 31(a) |
| Nit: `_not_started_job`'s keyword `owner` shadows the caller's `owner` | IR N6 | Renamed `is_owner` |
| Nit: D7 omits the Line durable recovery `_admit` path (`afo/line_orders.py:1585-1586` → `:1631-1633`) and the `durable_recovery` refusal (`afo/grouped_native_source.py:33`) | CD N2 | D7 describes the path and states that `_order_scope` refuses `durable_recovery` before the job is registered (via `afo/native_experiment_manifest.py:423` and `afo/grouped_native_source.py:43`); `RECOVERY_ATTEMPT` became an arm reason so a jobless recovery attempt also counts; test 29(b) |
| Nit: a concurrent entry in an empty evidence directory gives INVALID (`afo/private_prepared_launch.py:369`) while C2a.2 gives INCOMPLETE for a changed inventory (`:603`) | CD N3 | Kept INVALID (`_Snapshot` custody, as C2a.5b); the asymmetry and its reason are stated in check 9; test 31(b) |
| Nit: authority citations regressed; they are `:396` (`state_dir`), `:398` (`observe_job_requests`), `:399` (CLOSED) | CD N4 | Re-verified in the mirror and restored in step 0, D3, the step 8 table and `spies` |
| Q10 documentation: an arm with any recovery attempt is never ELIGIBLE, even if the owner ran | IR (Q10 acceptance) | Stated in D7 and Q10 |
