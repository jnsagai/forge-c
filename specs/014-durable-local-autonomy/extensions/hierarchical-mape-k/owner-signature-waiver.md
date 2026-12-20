## W0 — Owner signature waiver for EXP-001 grant records (implementation-ready slice)

### W0 frozen implementation contract (revision 3, FINAL; revision 4 delta applied)

**Revision 4 (2026-12-19).** A delta defined by the EXP-001 request-replay contract (revision 3, FINAL, section 6, decision EXP-D12) and re-reviewed on its own: `cpu_request_replay` joins `WAIVABLE_ACTIONS` and `ORDER_BOUND_ACTIONS` (C1, S5), so truth-table row 13 requires its `order_id`; rows 13 and 15 gain the replay action in their examples; T1, T3, T7 and T8 gain replay cases; ADR-DA-028 lists the action. Nothing else changes.

Revision 3 is FINAL under EGM: the bounded re-audits of revision 2 resolved every revision-1 finding and found no new Blocker in the codebase audit. Revision 3 folds the coordinator's decisions on the re-audit findings (readiness NB1, NM1; codebase N1–N3) and on the revision-2 additions into the body. "Resolutions (rev 2)" maps the revision-1 findings; "Resolutions (rev 3)" at the end maps the re-audit findings. This draft changes no code, no git state and no test. **Implementation waits until #59 has absorbed `main` containing #60** (P1).

**Landing base (coordinator decision 4).** W0 lands on PR #59, **after #59 has absorbed `main` containing PR #60**. Code, tests and qualification all run on that combined checkout. Today `main` (`897631eed`) has the same tree as `a22e48c5a`, the merge base of #59 (`df40ad20`) and #60 (`5dab37889`); #60 is not in `main` yet.

**Citation bases.** A bare `file:line` is relative to `factory/python/forge_factory/`. On the combined checkout, a file has the version of the side that changed it; only `afo/operations.py`, `lrtx/swe2_acceptance.py` and `lrtx/swe3_order.py` were changed by both sides, and W0 cites none of them except T22's use of `swe3_order.prepare`. So:
- **Unmarked** citations are the #59 head `df40ad20` lines (checkout `egm-c2a3-review`, HEAD `9b2dda528`, `factory` and `config` identical to `df40ad20`). This holds for every file W0 changes except `afo/policy.py`. `afo/authz.py`, `afo/authority.py`, `afo/readiness.py`, `afo/owner_profile_bootstrap.py`, `afo/line_orders.py`, `afo/scheduler.py`, `afo/maintainer.py` and `afo/mission_admin.py` have the same blob in #59, #60 and the merge base.
- **#60** marks the #60 head `5dab37889` (checkout `pr60-review`). `afo/policy.py` is cited **only** at #60 lines, because #60 changed it (`load` gains `allowed_signers=` at `:86-87`, `:119-120`) and #59 did not. The combined checkout has the #60 version.
- `afo/native_experiment_authority.py`, `afo/private_prepared_launch.py` and `config/factory/profiles/cpu.yaml` exist only in #59; `lrtx/swe3_preflight_*.py` and `lrtx/heterogeneous_preflight.py` only in #60.

Paths that begin with `factory/`, `specs/`, `config/`, `docs/`, `tests/` or `evidence/` are relative to the repository root.

**Owner decision.** Owner, 2026-12-19 at about 09:55Z, verbatim: "Forget about signatures, I never requested that, move on from now on without it". **CONFIRMED:** the coordinator checked this quote character for character against the owner's own message of 2026-12-19.

**What the owner did not waive.** This slice changes none of these:
- the CIA and reviewer agreement must still come from real reviewer runs;
- a GPU canary, a rollout and each merge still need separate owner approval;
- the quality gates stay.

**Problem.** The hierarchical MAPE-K and EXP-001 designs authorize work through owner-signed grant records: AFO and Line grants, the control grant, the manifest grant, role trials and the Line policy grant. Every one is decided in `afo/authz.py:73-99`. The only step that needs the owner is `:82-83`, the `ssh-keygen -Y verify` call in `signature_valid` (`:57-62`). The owner will not sign anything, so without a change no EXP-001 record can be admitted.

**Shape of the solution.**
- A record is waived when `approver == "OWNER_WAIVER_2026-12-19"`. Its `<authorization_id>.sig` holds a canonical JSON waiver body bound to `sha256(message(auth))`.
- For a waived record, `verify` replaces the signature step with four checks: an **allowlisted base**, the **record limits** (including a **model allowlist**), and the **body binding**. Every other check of `verify` still runs in the same order. Three request rules follow the scope check.
- A waived decision returns `AUTH_OK_OWNER_WAIVER`, never `AUTH_OK`. That code is carried into `policy.load`'s `Effective` and log, and into `authority.decide`'s `Decision` and log.
- `policy.load` refuses PILOT under a waiver while the recovery planner, the factory maintainer, proposal PRs or scoped product-draft rework are enabled (mode-only gates).
- A waived request may name no model but `"cpu"`; the CPU role aliases may appear only in `scope.models`.
- A waived Line grant never opens a GitHub escalation issue; the escalation stays in the cycle's actions/status and `placement.jsonl` (C7).
- The C2a native seal refuses a set whose role-trial or Line-policy approver differs from the control approver.
- `owner_profile_bootstrap`, which acts under the production GPU lock, refuses any waived decision.

Nothing in this slice calls `ssh-keygen` for a waived record, writes SSH signature bytes, or lets a waived record satisfy a check that claims "signed".

**Trust assumption.** As in C2a.2 and C2a.5b, the private root is protected by the owner uid and its writers cooperate. A waiver authenticates nobody: any process that can write an allowlisted base can write a waiver. Containment comes from where a waiver can be read (decision 3), what a waived record can authorize (decisions 1, 2, 5), the refusal at the GPU-lock path (decision 7) and the fact that a waiver is always visible as one.

#### Decisions of record (coordinator, holder of delegated owner authority, 2026-12-19)

| # | Decision | Where encoded |
| --- | --- | --- |
| 1 | Models allowlist: `"cpu"` plus the exact CPU role-model aliases; everything else refused (including `codex-claude`, `deepseek-*`, unknown strings, `local-rtx-*`, `cloud-bridge-*`). Depends on `config/factory/profiles/cpu.yaml`; fail closed if missing | C1 `WAIVABLE_MODELS`, `cpu_profile_present`; T3, T10 |
| 2 | Under `AUTH_OK_OWNER_WAIVER`, `policy.load` returns `OBSERVE_ONLY` with a named issue unless `engineering.enable_recovery_planner`, `maintenance.enable_factory_maintainer`, `maintenance.allow_proposal_pr` and every notification adapter are false. Every mode-only gate is audited | C3; mode-only gate audit; T13 |
| 3 | Waived records are read only from `/mnt/data/forge-c-cpu-qualification`, `/mnt/data/forge-c-egm-qualification-20261218` and the private staged temp dirs; everything else refused; symlinks resolved; test-configurable | C1 `WAIVER_ROOTS`, `waiver_base_allowed`; T9 |
| 4 | Land on #59 after #59 absorbs main with #60; qualify there; T22 must not skip | Landing base; Procedure |
| 5 | Every role-trial and Line-policy approver equals the control/manifest approver | C6; T20 |
| 6 | `authority.decide` records the underlying auth code; `policy.load`'s `policy_evaluation` records it | C3, C4; T12, T14 |
| 7 | `owner_profile_bootstrap` refuses waived decisions outright; every other omitted caller audited | C5; caller audit; T18 |
| 8 | B1 read hardening; relative-date fixtures (T6, T8, T16 on valid signed records); `durable.immutable_bytes` for `waive`; T5(d) fixed; ADR decision 4 conditional on a pre-deploy read-only check | C1; Tests; Procedure P0 |
| 9 | Revision-2 additions accepted: the cohort staging prefix `forge-preflight-authority-`; the 124-character id cap | C1; T9, T24, T3 ab |
| 10 | Line escalation (Q16): under a waived Line grant the `Escalator` runs with `dry_run=True` and `persist=None`; nothing is written to `escalations.jsonl`, so a later signed grant still raises the issue; the escalation is visible only in the cycle's `actions`/status and in `placement.jsonl`. Literal `"AUTH_OK_OWNER_WAIVER"`, no new import | C7; mode-only gate audit; T16 |
| 11 | Q17: `engineering.allow_scoped_product_draft_rework` joins `WAIVER_FALSE_FLAGS` | C3; T13 |
| 12 | Staged-prefix trust (NM1): `private_prepared_launch.py` unchanged; the real property is stated (parked intake verified from a staged copy of any owner-uid `0o700` private root; claim, reserve and dispatch re-load at the real root, which must be in `WAIVER_ROOTS`); P0 re-runs before any new Line-origin or soak `auth_base` | caller audit; T23; ADR decision 4 |
| 13 | Role aliases (N3), narrowed: EXP-001 arms run without the recovery permit (C2a.7 Q12), so **no waived request may name a role-alias model, for any action, `recover_workorder` included**. Aliases may still appear in `scope.models` (the native seal needs set equality, `afo/native_experiment_authority.py:154`, `:210`), but `verify` refuses any waived request whose `model` is not exactly `"cpu"` | C1 row 15; truth table; caller audit; T1, T3, T8, T10, T15, T19, T20; Q7 |
| 14 | T24 expected codes are the ones #60 produces (N2); `main` prints `waive`'s result without re-reading; T23 decodes `packed["files"]["signature"]["base64"]`; P1 checks the B3 dependencies (`cpu.yaml`, #60 `policy.load(allowed_signers=)`) | C1; T23, T24; P1 |

#### Source discoveries that shape this slice

Each was checked in the code.

**S1. Every grant path ends in `authz.verify`.** `find` (`afo/authz.py:102-117`) calls `verify` (`:117`). Direct `verify` callers: `afo/line_recovery_control.py:154`; `afo/native_experiment_manifest.py:327`; `afo/private_prepared_launch.py:471`, `:2673`; `afo/mission_capacity.py:100`; `afo/mission_deadline.py:92`; `afo/mission_admin.py:38`; **#60** `lrtx/swe3_preflight_cohort.py:160`. `find` callers: **#60** `afo/policy.py:121`; `afo/authority.py:73`; `afo/cli.py:41`; `afo/readiness.py:29`; `afo/line_orders.py:204`, `:227`; `afo/native_experiment_authority.py:193`; `afo/product_role_trial.py:120`; `afo/recovery.py:557`; `afo/runtime.py:110`; `afo/protocol_faults.py:164`; `afo/mission_admin.py:30`, `:96`; `afo/qualification.py:313`, `:436`; `afo/qualification_intake.py:218`; `afo/operational_campaign.py:120`, `:139`; `lrtx/role_capability.py:138`. Callers through `policy.load` or `authority.decide` are listed in the caller audit.

**S2. No production code compares the decision code with `"AUTH_OK"`.** The literal appears only at `afo/authz.py:99` in both PRs. Callers read `.allow`; where they record `.code` it is on refusal or as an opaque string (`afo/line_orders.py:209` `Grant.view`; `afo/cli.py:48`). Tests that name `"AUTH_OK"` or build `AuthDecision(True, ...)` (grep over both PRs): `test_afo_m2_queue.py`, `test_da014_overnight.py`, `test_line_conductor_m3.py`, `test_line_recovery_binding.py`, `test_line_recovery_control.py`, `test_line_recovery_coordination.py`, `test_line_recovery_product_bridge.py`, `test_line_service_boot.py`, `test_owner_supervised_development.py`, `test_verified_factory_cause_hold.py`. All use signed or stubbed grants; all are in the procedure's test list.

**S3. One caller reads the decision as a "signed" fact.** `afo/readiness.py:29-30` → `:49` publishes `"signed PILOT authorization valid"` (C2).

**S4. Runbooks.** EXP-001 and the private launch need five forms, each followed by 64 lowercase hex (`afo/durable.py:30-31`; **#60** `lrtx/heterogeneous_preflight.py:185-186`): `line-recovery-014:` (`afo/line_recovery_control.py:158`, `afo/native_experiment_authority.py:200`), `sha256:` (`afo/native_experiment_manifest.py:321`, `afo/native_experiment_authority.py:206`), `qualification-product-014:` (`afo/product_role_trial.py:124`, `afo/native_experiment_authority.py:215`), `private-fabro:` (`afo/private_prepared_launch.py:455`), `het-preflight:` (`afo/private_prepared_launch.py:2661`, **#60** `lrtx/swe3_preflight_cohort.py:147`). Excluded because they open authority outside EXP-001: `mission-capacity-amendment-014:` (`afo/mission_capacity.py:104`), `mission-deadline-extension-014:` (`afo/mission_deadline.py:96`), `qualification-014:` (`lrtx/role_capability.py:142`, `afo/qualification.py:317`, `:447`, `afo/protocol_faults.py:168`), `factory-revision:` (`afo/runtime.py:118`).

**S5. Actions.** `submit_workorder`, `launch_workorder`, `recover_workorder`, `het_preflight_check` are the strings the EXP-001 and private paths request (rev 1 table unchanged). `cpu_request_replay` (revision 4): the EXP-001 request-replay driver's per-send check; it creates no order, and `order_id` is the replay id. `operate_service` (`afo/operational_campaign.py:120`, `:139`; GPU canary and rollout), the AFO `WORK` actions `reconcile_run`, `finalize_blocked`, `dead_letter`, `notify` and the CRE actions (`afo/authority.py:20-22`) are never waivable.

**S6. Line placement needs `line_stack_restart`** bound to order and profile (`afo/line_orders.py:1512-1513`, whole plan refused at `:1544-1547`; `afo/line_stack_lifecycle.py:215-218`, `:232-233`; `afo/line_recovery_product.py:660-665`; `afo/line_recovery_runtime.py:85`). `line_orphan_sweep` (`:1518-1519`) and `line_run_worktree_cleanup` (`:1817`) are not waivable.

**S7. Deliberate order-less requests.** `afo/line_orders.py:1713` (`recover_workorder`, `{}`); `lrtx/role_capability.py:138` (no request); mode-level calls with no action (**#60** `afo/policy.py:121`, `afo/line_orders.py:227`, `afo/readiness.py:29`); `afo/qualification_intake.py:218-219` (`launch_workorder`, request `{"model": ...}` only). The request rules bind only order-creating actions, service actions and role-alias models.

**S8. Structural `.sig` and signer-file requirements** (unchanged from rev 1): `signature_ref == f"{ref}.sig"` at `afo/private_prepared_launch.py:453`, `:2660`, **#60** `lrtx/swe3_preflight_cohort.py:145`; `.sig` inside the base at `afo/line_soak_snapshot.py:72-75`; signature bytes copied at `afo/native_experiment_authority.py:125-129`, `afo/private_prepared_launch.py:429-434`, `:478-481`, `:2666`, `:2713`, **#60** `lrtx/swe3_preflight_cohort.py:100`, `:510-511`, **#60** `lrtx/swe3_preflight_selection.py:285`; signer file must exist (`afo/native_experiment_authority.py:131`, `:486-492`) and hold at least one key line (`afo/private_prepared_launch.py:2649-2653`). The private `_Snapshot` reader requires owner uid, `nlink == 1` and no group/other bits (`afo/private_prepared_launch.py:290-292`); `durable.immutable_bytes` publishes mode `0o400` with `nlink == 1` (`afo/durable.py:78-102`).

**S9. Approver comparisons that exist today**: manifest vs control (`afo/native_experiment_manifest.py:320`, `afo/native_experiment_authority.py:205`); product grant vs envelope `approved_by` (`afo/private_prepared_launch.py:454`). **Not** compared today: the role-trial grants (`afo/native_experiment_authority.py:213-216`) and the Line policy grant (`:218-224`). C6 adds both. The native Line order's own `approved_by` is `campaign-commit:<sha>` (`afo/native_experiment_authority.py:519-522`) and is not an approver of a grant.

**S10. No environment opt-in gate** (rev 1, unchanged): node environments are allowlisted (`lrtx/stack.py:165-190`, `afo/local_agent.py:28-38`, `workflow/builder.py:569-575`), and `lrtx/stack.py` is pinned (`afo/line_native_transport.py:16`; `tests/test_modelservice_external_mode.py:11`, `:63-69`).

**S11. Precedents.** `onboarding/approval.py:115-134`, `:145-156` (pattern followed; W0 adds a distinct code). `afo/owner_supervised_development.py:28-36` is not reused (bound to another mission, its mode fails `afo/native_experiment_authority.py:252` and `afo/native_experiment_manifest.py:373`).

**S12. Model routing outside the profile catalogue (readiness B1).** `afo/runtime.py:38-39` defines `codex-claude` (Codex authors, Claude inspectors over ACP); `afo/runtime.py:43-45` routes any model profile it does not define to the cloud gateway; `config/factory/afo-policy.yaml:46-47` pre-approves `codex-claude`. A catalogue denylist misses both. Hence an allowlist (decision 1).

**S13. CPU role-model aliases.** `lrtx/compute_profile.py:14-17` `REFERENCE_MODELS = {"author": "hf.co/ornith-ai/Ornith-1.5-35B-A3B-GGUF:Q8_0", "inspector": "qwen3.8:27b-q8_0"}`. `compute_profile.resolve` (`:139-145`) requires the CPU profile's role models to equal it; `lrtx/profile.py:21`, `:33-62` resolve `cpu.yaml` through `local-rtx-v2-omniverse2-ornith-q38-mtp3`, whose role models are the same aliases (`config/factory/profiles/local-rtx-v2-omniverse2-ornith-q38-mtp3.yaml:119-121`). The native scope is exactly `{"cpu", *document role models}` (`afo/native_experiment_authority.py:154`, checked at `:208-210`; `afo/native_experiment_manifest.py:315`). The aliases appear in grant requests only with `recover_workorder`, and only on the native product-job (recovery-permit) path: the control grant's `job_request` (`afo/native_experiment_authority.py:155`, `:199`, `:516`), `afo/local_agent.py:76` with a job model (`authorized_job`, `:79-81`) and its consumers (`afo/request_admission.py:96-97`, `:255-258`; `afo/product_job.py:532`; `afo/native_experiment_adapter.py:204`; `afo/line_recovery_product.py:396`, `:470-471`; `afo/line_maintenance_coordinator.py:69`), and `afo/product_role_trial.py:120`. Order-creating requests carry `"cpu"` (`afo/native_experiment_manifest.py:317`, `:365`) or a profile id. EXP-001 arms run without the recovery permit (C2a.7 Q12), so decision 13 refuses every alias request under a waiver. `cpu.yaml` is a regular file with `id: cpu` and `managed_compute.workers.{author,inspector}.backend: cpu`; it exists only in #59, so it is present on the landing base.

**S14. Mode-only gates (readiness B2).** A PILOT `Effective` opens code that checks only the mode and a policy flag, not a per-order grant: the conductor PILOT block (`afo/conductor.py:104-156`) with the recovery planner (`:112-121`), `maintainer.open_cases` (`:137`; `afo/maintainer.py:970-971`), `local_agent.sweep_maintenance` (`:138`; `afo/local_agent.py:890-894`), `local_agent.enabled` (`afo/local_agent.py:112-114`), `deadletter.sweep`/`alerts.deliver` (`afo/conductor.py:141-143`), `learning_cycle` (`:156`); `afo/maintenance_binding.py:31`; `afo/maintenance_rework.py:69`; and `maintainer.publish` (`afo/local_agent.py:1043`), which pushes a branch and opens a draft PR when `maintenance.allow_proposal_pr` (`afo/maintainer.py:934-961`). The flags are free booleans in the schema (`specs/005-autonomous-factory-operations/contracts/afo-policy.schema.json`, `engineering.enable_recovery_planner`, `maintenance.enable_factory_maintainer`, `maintenance.allow_proposal_pr`; all three are required keys), and the shipped policy has `enable_recovery_planner: true` (`config/factory/afo-policy.yaml:45`). **Notification adapters:** the schema's `notifications` object is `additionalProperties: false` with only `dedupe_window_seconds` and `minimum_local_audit`; `alerts.deliver` takes adapters only as a call argument (`afo/alerts.py:71`, `:174`); the conductor passes none (`afo/conductor.py:143`) and every other caller passes `adapters={}` (`afo/controller_escalation.py:229`, `afo/line_progress_supervisor.py:200`, `:238`). No code builds an adapter from a policy. C3 still checks the `notifications` keys as defence in depth.

**S15. Waived EXP-001 policies need the planner off.** The native fixture (`tests/test_native_experiment_job_authority.py:66-70`), the private package (`tests/test_afo_private_prepared_launch.py`) and the #60 cohort fixture (**#60** `tests/test_swe3_preflight_cohort.py:88-91`) copy the shipped `afo-policy.yaml`, so their waived variants must set `engineering.enable_recovery_planner: false`. In those flows the AFO policy's `authorization_ref` is itself a grant (the control grant, the product grant, the het grant), so the gate of decision 2 applies to them.

#### Scope

In scope:
- `afo/authz.py`: constants, base allowlist, record limits with the model allowlist, body binding, request rules, codes, `waive` and its CLI;
- `afo/policy.py`: `auth_code` in `Effective` and its log; the waiver mode-only gate;
- `afo/authority.py`: `auth_code` in `Decision` and its log;
- `afo/readiness.py`: a waiver is not a signed authorization;
- `afo/owner_profile_bootstrap.py`: refuse waived decisions;
- `afo/native_experiment_authority.py`: role-trial and Line-policy approver checks;
- `afo/line_orders.py`: no outward escalation under a waived Line grant (C7);
- tests, fixture refactors, the ADR, the pre-deploy check and qualification evidence.

Out of scope:
- the authorization schema, receipt schemas, the frozen C2a slices' receipts;
- the pinned `lrtx/stack.py`, the policy files, the shipped records and allowed-signers files;
- writing any real waived record (M1 of the EXP-001 plan, after qualification and the P0 check);
- GPU, service, promotion, merge, signing and rollout authority.

**Terms.**

| Term | Meaning |
| --- | --- |
| waiver principal | `OWNER_WAIVER["id"] == "OWNER_WAIVER_2026-12-19"` |
| waived record | a record whose `approver` equals the waiver principal |
| waiver body | `canonical_json({"authorization_id", "quote", "record_sha256": sha256(message(auth)), "schema": "forge-c/afo-owner-waiver/1", "waiver"})` (`common.py:40-42`) |
| allowlisted base | a base whose resolved path is below a resolved `WAIVER_ROOTS` entry and not inside `REPO_ROOT/config`, or a private staged dir (C1 `waiver_base_allowed`) |
| waivable scope model | `"cpu"`, `"hf.co/ornith-ai/Ornith-1.5-35B-A3B-GGUF:Q8_0"`, `"qwen3.8:27b-q8_0"` in `scope.models`, and only while `cpu.yaml` passes `cpu_profile_present` |
| waivable request model | exactly `"cpu"` (or no `model` key) |

#### Files

| Mark | File (from the repository root) | Change |
| --- | --- | --- |
| Modify | `factory/python/forge_factory/afo/authz.py` | C1 |
| Modify | `factory/python/forge_factory/afo/readiness.py` | C2 (`:26-30`) |
| Modify | `factory/python/forge_factory/afo/policy.py` | C3 (#60 `:36-42`, `:86-126`) |
| Modify | `factory/python/forge_factory/afo/authority.py` | C4 (`:25-31`, `:49-50`, `:73-82`) |
| Modify | `factory/python/forge_factory/afo/owner_profile_bootstrap.py` | C5 (`:165`, `:222`, `:251`, new helper after `:28`) |
| Modify | `factory/python/forge_factory/afo/native_experiment_authority.py` | C6 (`:213-224`) |
| Modify | `factory/python/forge_factory/afo/line_orders.py` | C7 (`:1388-1389`) |
| Create | `factory/python/tests/test_afo_owner_waiver.py` | T1–T18, T16b (imports the `tests/test_line_conductor_m3.py` fixture and helpers; that file is unchanged) |
| Create | `factory/python/tests/test_native_experiment_owner_waiver.py` | T19, T20, T22–T25 |
| Modify | `factory/python/tests/test_native_experiment_job_authority.py` | behaviour-preserving fixture refactor (`build_fx`, `waive` helper) |
| Modify | `factory/python/tests/test_swe3_preflight_cohort.py` (#60) | behaviour-preserving `create_case(..., waived=False)` option |
| Create | `docs/adr/ADR-DA-028-owner-signature-waiver.md` | the ADR |
| Create | `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/owner-signature-waiver.md` | this contract |
| Create | `tools/w0_auth_base_check.py` | P0 read-only pre-deploy check |
| Create | `evidence/egm-hierarchical-mape-k/w0/` | Stage 9 reports, P0 output, junit, CLI transcript, source review |

No other file changes. Byte-identical: `lrtx/stack.py`, `workflow/builder.py`, `afo/local_agent.py`, `afo/conductor.py`, `afo/maintainer.py`, `afo/private_prepared_launch.py` (decision 12), every other `private_*`, `line_*` and `native_experiment_*` module except `line_orders.py` and `native_experiment_authority.py`, `product_role_trial.py`, `lrtx/role_capability.py`, the authorization and policy schemas, every config file, and every existing test except the two fixture refactors.

#### C1. `afo/authz.py`

**Imports** (`:14-22`): add `hashlib`, `re`, `stat`; `timedelta` in the `datetime` import. (`functools` is no longer needed: no cache.)

**Docstring** (`:1-11`), one paragraph: "ADR-DA-028: a record whose approver is `OWNER_WAIVER_2026-12-19` stands for the owner's recorded signature waiver, not a signature. It is read only from the ADR-DA-028 roots or a private staged copy, and accepted only for PILOT, exact order scope, the EXP-001 actions (work-order actions, the het preflight and the CPU request replay), the CPU model allowlist, the EXP-001 runbooks and at most 14 days, with `<id>.sig` holding the waiver body bound to this record. It decides `AUTH_OK_OWNER_WAIVER`. `sign` stays owner-only; `waive` is agent-runnable and writes no signature."

**Constants**, after `:31`:

```python
# ADR-DA-028. Owner 2026-12-19 ~09:55Z (verbatim, confirmed against the owner's own message): "Forget about signatures,
# I never requested that, move on from now on without it". Nobody signs for the owner: a waived record decides
# AUTH_OK_OWNER_WAIVER, never AUTH_OK, and is never presented as signed.
OWNER_WAIVER = {
    "id": "OWNER_WAIVER_2026-12-19",
    "since": "2026-12-19",
    "quote": "Forget about signatures, I never requested that, move on from now on without it",
    "evidence_ref": "docs/adr/ADR-DA-028-owner-signature-waiver.md",
}
WAIVER_OK = "AUTH_OK_OWNER_WAIVER"
WAIVER_SCHEMA = "forge-c/afo-owner-waiver/1"
WAIVER_PREFIX = "WAIVED-"
WAIVER_ID_MAX = 124  # "<id>.sig" stays inside the 128-character file NAME of the native receipts
WAIVER_LIMIT = 4096
WAIVER_MAX_DAYS = 14
WAIVER_MAX_ORDERS = 64
WAIVABLE_ACTIONS = frozenset({"submit_workorder", "launch_workorder", "recover_workorder", "het_preflight_check",
                              "cpu_request_replay"})
ORDER_BOUND_ACTIONS = frozenset({"submit_workorder", "launch_workorder", "het_preflight_check", "cpu_request_replay"})
WAIVABLE_SERVICE_ACTIONS = frozenset({"line_stack_restart"})
# The CPU role-model aliases of config/factory/profiles/cpu.yaml (lrtx/compute_profile.py REFERENCE_MODELS; a test
# pins the equality). An allowlist: every other model string is refused under a waiver.
WAIVABLE_ROLE_MODELS = frozenset({"hf.co/ornith-ai/Ornith-1.5-35B-A3B-GGUF:Q8_0", "qwen3.8:27b-q8_0"})
WAIVABLE_MODELS = frozenset({"cpu"}) | WAIVABLE_ROLE_MODELS
CPU_PROFILE = REPO_ROOT / "config/factory/profiles/cpu.yaml"
WAIVABLE_RUNBOOK = re.compile(
    r"(?:line-recovery-014|sha256|qualification-product-014|het-preflight|private-fabro):[0-9a-f]{64}")
# Positive base rule: a waived record is read only below these roots, or from a private staged copy.
WAIVER_ROOTS = (Path("/mnt/data/forge-c-cpu-qualification"), Path("/mnt/data/forge-c-egm-qualification-20261218"))
WAIVER_STAGE_PREFIXES = ("forge-private-launch-verification-", "forge-private-worker-history-",
                         "forge-preflight-authority-")


class WaiverRefused(ValueError):
    def __init__(self, code: str, reason: str = ""):
        super().__init__(code, reason)
        self.code, self.reason = code, reason
```

`WAIVER_ROOTS` and `CPU_PROFILE` are module attributes read at call time, so tests point them at `tmp_path` with `monkeypatch.setattr`. `WAIVER_ROOTS` is absolute and does not move with `FORGE_REPO_ROOT` (`common.py:13`); `CPU_PROFILE` moves with it, which can only make the model rule fail closed. The stage prefixes are the literal `TemporaryDirectory(prefix=...)` values at `afo/private_prepared_launch.py:461`, `:2663` and **#60** `lrtx/swe3_preflight_cohort.py:150`. The third is an **addition beyond decision 3** (the #60 cohort stages its het grant there before `verify`, `:150-163`); without it T24 and every waived het preflight fail. **Accepted** by the coordinator (decision 9).

**What the staged-prefix rule does and does not prove (decision 12).** The rule is name-based: it accepts any user-owned `0o700` directory directly in the temp dir with an allowed prefix, wherever its bytes came from. For the private prepared launch this means: `submit_prepared_launch` and `validate_prepared_launch` (`afo/private_prepared_launch.py:2111`, `:815`) go through `_prepared_launch_authority` → `_verify_locked` → `_product_window` → `_verify_product_grant` (`:790-807`, `:757-765`, `:437-482`), which copy `root/authority` and the product into a staged dir and verify there, so **parked intake is verified from a staged copy of any owner-uid `0o700` private root**, inside or outside `WAIVER_ROOTS`; the historical path does the same (`:2663`). `claim_prepared_launch`, `reserve_prepared_product` and `prepare_private_dispatch` (`:2129`, `:2134`, `:2139`) go through `_prepared_worker_authority`, which **re-loads the policy at the real root** (`:828-831`), so a waived grant is honoured there only if that root is below `WAIVER_ROOTS`; otherwise `policy.load` falls back to `OBSERVE_ONLY` and `:834` refuses `PRIVATE_PREPARED_AUTHORITY_CHANGED`. Parking an order therefore needs no allowlisted root, but nothing is claimed, reserved or dispatched from one outside it (T23). `private_prepared_launch.py` stays unchanged. Because the rule is name-based, P0 must be re-run before any new Line-origin or soak `auth_base` is introduced.

**Functions**, after `signature_valid` (`:57-62`):

```python
def is_waived(auth) -> bool:
    return isinstance(auth, dict) and auth.get("approver") == OWNER_WAIVER["id"]


def waiver_body(auth: dict) -> bytes:
    return canonical_json({"schema": WAIVER_SCHEMA, "waiver": OWNER_WAIVER["id"], "quote": OWNER_WAIVER["quote"],
                           "authorization_id": auth["authorization_id"],
                           "record_sha256": hashlib.sha256(message(auth)).hexdigest()})


def cpu_profile_present() -> bool:
    """The waiver's model allowlist depends on the CPU profile of this tree; absent or changed -> no model is waivable."""
    import yaml

    try:
        info = os.lstat(CPU_PROFILE)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            return False
        prof = yaml.safe_load(CPU_PROFILE.read_bytes())
        workers = prof["managed_compute"]["workers"]
        return (prof["id"] == "cpu" and set(workers) == {"author", "inspector"}
                and all(worker["backend"] == "cpu" for worker in workers.values()))
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        return False


def waiver_base_allowed(base) -> bool:
    """ADR-DA-028 positive rule: below WAIVER_ROOTS, or a private staged copy directly in the temp dir; the base is
    resolved first, so a symlink that escapes is judged by its target. Never inside the checkout's config/."""
    try:
        real = Path(base).resolve(strict=True)
        if real.is_relative_to((REPO_ROOT / "config").resolve()):
            return False
        if any(real.is_relative_to(Path(root).resolve()) for root in WAIVER_ROOTS):
            return True
        info = os.stat(real)
        return (real.parent == Path(tempfile.gettempdir()).resolve() and real.name.startswith(WAIVER_STAGE_PREFIXES)
                and stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077)
    except (OSError, RuntimeError, ValueError):
        return False


def _window_ok(auth: dict) -> bool:
    try:
        start, end = _ts(auth["issued_utc"]), _ts(auth["expires_utc"])
        return (start.tzinfo is not None and end.tzinfo is not None
                and timedelta(0) < end - start <= timedelta(days=WAIVER_MAX_DAYS))
    except (TypeError, ValueError):
        return False


def waiver_errors(auth: dict) -> list[str]:
    """The record-level limits a waived record must meet, as the names of the failed rules, in this order."""
    scope, aid, runbook = auth.get("scope") or {}, str(auth["authorization_id"]), auth.get("signed_runbook_ref")
    rules = (
        ("authorization_id", aid.startswith(WAIVER_PREFIX) and len(aid) <= WAIVER_ID_MAX),
        ("approval_evidence_ref", auth["approval_evidence_ref"] == OWNER_WAIVER["evidence_ref"]),
        ("signature_ref", auth["signature_ref"] == f"{aid}.sig"),
        ("mode", auth["mode"] == "PILOT"),
        ("window", _window_ok(auth)),
        ("allowed_actions", bool(auth["allowed_actions"]) and set(auth["allowed_actions"]) <= WAIVABLE_ACTIONS),
        ("order_ids", 1 <= len(scope.get("order_ids") or ()) <= WAIVER_MAX_ORDERS),
        ("service_actions", set(scope.get("service_actions") or ()) <= WAIVABLE_SERVICE_ACTIONS),
        ("models", bool(scope.get("models")) and set(scope["models"]) <= WAIVABLE_MODELS and cpu_profile_present()),
        ("maintenance_window_ref", "maintenance_window_ref" not in scope),
        ("signed_runbook_ref", runbook is None or WAIVABLE_RUNBOOK.fullmatch(str(runbook)) is not None),
    )
    return [name for name, ok in rules if not ok]


def _waiver_matches(auth: dict, base: Path) -> bool:
    """<base>/<signature_ref> is a regular file holding exactly waiver_body(auth); never blocks, never raises."""
    fd = None
    try:
        fd = os.open(Path(base) / auth["signature_ref"],
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > WAIVER_LIMIT:
            return False
        raw = b""
        while len(raw) <= WAIVER_LIMIT and (chunk := os.read(fd, WAIVER_LIMIT + 1 - len(raw))):
            raw += chunk
    except OSError:
        return False
    finally:
        if fd is not None:
            os.close(fd)
    return raw == waiver_body(auth)
```

The schema runs first (`:78-80`), so `waiver_errors` indexes required fields directly; `scope` keys are optional (hence `scope.get`). The schema already limits `authorization_id` to `[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}`, so `signature_ref` cannot carry a path separator once the `signature_ref` rule holds. `O_NONBLOCK` makes opening a FIFO return at once; `fstat` + `S_ISREG` then refuses FIFOs, directories and devices before any read; the whole open/stat/read sits under `except OSError`, and the descriptor is always closed. There is no cache: `cpu.yaml` (about 1 KiB) is read per waived decision.

**`verify`.** Replace `:82-83` with:

```python
    waived = is_waived(auth)
    if waived:
        if not waiver_base_allowed(base):
            return AuthDecision(False, "AUTH_WAIVER_BASE_NOT_ALLOWED", "base outside the ADR-DA-028 roots", aid)
        failed = waiver_errors(auth)
        if failed:
            return AuthDecision(False, "AUTH_WAIVER_SCOPE_INVALID", ",".join(failed), aid)
        if not _waiver_matches(auth, base):
            return AuthDecision(False, "AUTH_WAIVER_INVALID", f"no {WAIVER_SCHEMA} body bound to this record", aid)
    elif str(aid).startswith(WAIVER_PREFIX):
        return AuthDecision(False, "AUTH_WAIVER_ID_RESERVED", "WAIVED- ids are for waived records only", aid)
    elif not signature_valid(auth, (base / auth["signature_ref"]).resolve(), allowed_signers):
        return AuthDecision(False, "AUTH_SIGNATURE_INVALID", f"no valid {NAMESPACE} signature by {auth['approver']}", aid)
```

Lines `:84-98` are unchanged. Replace `:99` with:

```python
    if waived:
        if action in ORDER_BOUND_ACTIONS and not req.get("order_id"):
            return AuthDecision(False, "AUTH_WAIVER_REQUEST_UNSCOPED", f"{action} without order_id", aid)
        if "service_action" in req and (req["service_action"] not in (scope.get("service_actions") or ())
                                        or not req.get("order_id") or not req.get("model")):
            return AuthDecision(False, "AUTH_WAIVER_REQUEST_UNSCOPED", f"service_action={req['service_action']}"[:160], aid)
        if "model" in req and req["model"] != "cpu":
            return AuthDecision(False, "AUTH_WAIVER_REQUEST_UNSCOPED", f"model={req['model']}"[:160], aid)
        return AuthDecision(True, WAIVER_OK, OWNER_WAIVER["id"], aid)
    return AuthDecision(True, "AUTH_OK", "", aid)
```

The third request rule is decision 13. A waived request may name no model but `"cpu"`. Any other model outside `scope.models` is already refused by the scope check (`AUTH_OUT_OF_SCOPE`), so the rule bites on the role aliases: they stay allowed in `scope.models`, because the native seal compares the scope set with `{"cpu", *role models}` (`afo/native_experiment_authority.py:154`, `:208-210`), but no request may use them. The aliases are shared with the GPU profile (S13), and `afo/runtime.py:43-45` routes an undefined model profile to the cloud gateway; EXP-001 arms run without the recovery permit, so nothing on the EXP-001 path needs an alias request.

**`waive`**, after `sign` (`:120-130`):

```python
def waive(auth_path: Path) -> dict:
    """Agent CLI (ADR-DA-028): publish <id>.sig as the owner's recorded waiver for a record inside the waiver limits.
    Writes no signature and reads no key; refuses what verify would refuse on the record alone. Returns the waiver
    path, the record id, the record digest and the waiver-body digest."""
    from .durable import Refused, immutable_bytes

    auth_path = Path(auth_path)
    try:
        auth = json.loads(auth_path.read_text())
    except (OSError, ValueError) as exc:
        raise WaiverRefused("WAIVE_RECORD_UNREADABLE", type(exc).__name__) from None
    errors = schema_errors(auth) if isinstance(auth, dict) else ["<root>: not an object"]
    if errors:
        raise WaiverRefused("AUTH_SCHEMA_INVALID", errors[0])
    if not is_waived(auth):
        raise WaiverRefused("WAIVE_APPROVER_NOT_WAIVER", str(auth["approver"])[:80])
    if auth_path.name != f"{auth['authorization_id']}.json":
        raise WaiverRefused("WAIVE_RECORD_NAME", auth_path.name)
    if not waiver_base_allowed(auth_path.parent):
        raise WaiverRefused("AUTH_WAIVER_BASE_NOT_ALLOWED", str(auth_path.parent)[:160])
    failed = waiver_errors(auth)
    if failed:
        raise WaiverRefused("AUTH_WAIVER_SCOPE_INVALID", ",".join(failed))
    out, body = auth_path.parent / auth["signature_ref"], waiver_body(auth)
    result = {"waiver": str(out), "authorization_id": auth["authorization_id"],
              "record_sha256": hashlib.sha256(message(auth)).hexdigest(), "waiver_sha256": hashlib.sha256(body).hexdigest()}
    if os.path.lexists(out):
        if _waiver_matches(auth, auth_path.parent):
            return result  # replay: the same body is already there
        raise WaiverRefused("WAIVE_TARGET_EXISTS", out.name)
    try:
        immutable_bytes(out, body)  # temp + fsync + link: never a partial or overwritten body
    except Refused:
        raise WaiverRefused("WAIVE_TARGET_EXISTS", out.name) from None
    return result
```

`durable.immutable_bytes` (`afo/durable.py:78-102`) writes a temp file in the same directory, fsyncs it, sets mode `0o400`, publishes it with `os.link` (never over an existing name), fsyncs the directory and removes the temp. `durable` imports only `..common` at module level, so the local import adds no cycle. The `lexists` pre-check routes an existing name through `_waiver_matches`, which refuses a symlink (`O_NOFOLLOW`); `immutable_bytes`' own replay branch would follow one. A concurrent writer that publishes different bytes first surfaces as `IMMUTABLE_ARTIFACT_CHANGED`, mapped to `WAIVE_TARGET_EXISTS`. `waive` never overwrites or deletes a file.

**`main`** (`:133-152`): add `w = sub.add_parser("waive", help="agent-runnable: record the owner's signature waiver (ADR-DA-028) for an EXP-001 record")` and `w.add_argument("auth", type=Path)`. Before the `verify` branch:

```python
    if a.cmd == "waive":
        try:
            result = waive(a.auth)
        except WaiverRefused as exc:
            print(json.dumps({"refused": exc.code, "reason": exc.reason}))
            return 1
        print(json.dumps({**result, "basis": "OWNER_WAIVER"}))  # waive's own digests; the record is not re-read
        return 0
```

The `sign` help and docstring ("never run by an agent") stay.

#### C2. `afo/readiness.py:26-30`

```python
    if pilot_authorized is None:
        from . import authz

        d = authz.find("PILOT", eff.sha256 or "", ref=eff.authorization_id) if eff.authorization_id else None
        pilot_authorized = bool(d and d.allow and d.code == "AUTH_OK")  # ADR-DA-028: a waiver is not a signature
```

`:49` keeps `"signed PILOT authorization valid"`.

#### C3. `afo/policy.py` (#60 lines)

`Effective` (#60 `:36-42`): add a last field `auth_code: str | None = None`. All existing constructions stay valid: they are positional up to `authorization_id` or keyword (`afo/owner_supervised_development.py:1123`, `afo/private_pre_send_closure.py:157`, tests such as `tests/test_mission_capacity.py:40`).

After `record`/before `load`, add:

```python
# ADR-DA-028 mode-only gates: a waived PILOT opens nothing that is not bound to an order grant.
WAIVER_FALSE_FLAGS = ("engineering.enable_recovery_planner", "maintenance.enable_factory_maintainer",
                      "maintenance.allow_proposal_pr", "engineering.allow_scoped_product_draft_rework")
NOTIFICATION_KEYS = frozenset({"dedupe_window_seconds", "minimum_local_audit"})


def waiver_conflicts(pol: dict) -> list[str]:
    """Flags that must be present and false under an owner waiver, in order; an extra notifications key counts too."""
    probe = Effective("PILOT", "PILOT", None, pol)
    held = [flag for flag in WAIVER_FALSE_FLAGS if probe.get(flag) is not False]
    if set(pol.get("notifications") or {}) - NOTIFICATION_KEYS:
        held.append("notifications.adapters")
    return held
```

Replace #60 `:121-126` with:

```python
            d = authz.find(req, sha, ref=pol.get("authorization_ref"), now=now, **kw)
            if d.allow and d.code == authz.WAIVER_OK and (held := waiver_conflicts(pol)):
                d = authz.AuthDecision(False, "OWNER_WAIVER_FORBIDS", ",".join(held), d.authorization_id)
            eff = Effective(req, req, sha, pol, [], d.authorization_id, d.code) if d.allow else \
                Effective("OBSERVE_ONLY", req, sha, pol, [f"MODE_{req}_NOT_AUTHORIZED:{d.code}:{d.reason}"[:300]],
                          auth_code=d.code)
    if log:
        record({"kind": "policy_evaluation", "mode": eff.mode, "requested_mode": eff.requested_mode,
                "policy_sha256": eff.sha256, "authorization_id": eff.authorization_id, "auth_code": eff.auth_code,
                "issues": eff.issues[:10]})
    return eff
```

The issue reads `MODE_PILOT_NOT_AUTHORIZED:OWNER_WAIVER_FORBIDS:engineering.enable_recovery_planner` (names joined by commas, in the order above). A signed record never reaches the gate. The fourth flag is decision 11 (schema `:223`, shipped `false` at `config/factory/afo-policy.yaml:44`). The schema requires all four flags, so "present and false" adds no new failure for a schema-valid policy. `auth_code` is `None` for `DISABLED`, explicit `OBSERVE_ONLY` and owner-supervised development, which never call `find`.

#### C4. `afo/authority.py`

- `Decision` (`:25-31`): add a last field `auth_code: str | None = None`.
- `_decide` (`:73-82`): the two allowing returns become `Decision(True, "ALLOWED_AFO_AND_CRE", action, m, cm, a.code)` and `Decision(True, "ALLOWED", action, m, auth_code=a.code)`; the refusal `Decision(False, f"AFO_{a.code}", action, m)` is unchanged (the code is already in it).
- `decide` record (`:49-50`): add `"auth_code": d.auth_code`.

No caller compares a `Decision` for equality or unpacks it (checked by grep); `tests/test_afo_m0_policy_authz.py:162` reads only `decision_id` and `kind`.

#### C5. `afo/owner_profile_bootstrap.py`

After `require` (`:26-28`):

```python
def _launch_decision_allowed(request: dict, eff) -> None:
    """ADR-DA-028: the bootstrap holds the production GPU lock (GPU_LOCK); it never acts on a waived grant."""
    from .authority import decide

    decision = decide("launch_workorder", request, afo=eff, log=False)
    require(decision.allow, "BCD_SERVICE_ACTION_REFUSED")
    require(decision.auth_code != "AUTH_OK_OWNER_WAIVER", "BCD_OWNER_WAIVER_REFUSED")
```

Replace `:222` and `:251` (`require(decide(...).allow, "BCD_SERVICE_ACTION_REFUSED")`) with `_launch_decision_allowed(request, eff)`. The request names `model=record["profile"]` (`:215-217`), a GPU profile id, so decision 1 already refuses it as `AUTH_OUT_OF_SCOPE` (code `OWNER_BOOTSTRAP_BCD_SERVICE_ACTION_REFUSED`, as today at `tests/test_owner_profile_bootstrap.py:440`); C5 refuses even a waived record that someone scoped to a CPU model. The local `from .authority import decide` at `:165` becomes unused and is removed (the helper imports it itself).

#### C6. `afo/native_experiment_authority.py` (`verify_staged`, `:213-224`)

In the role loop after the runbook check (`:215-216`):

```python
        _check(trial.get("approver") == control.get("approver"), f"AUTH:role_trial:{role}:APPROVER")
```

After the `LINE_ID_MISMATCH` check (`:221-222`):

```python
    line_record = strict_json((line / f"{inputs['line_id']}.json").read_bytes(), MAX_BYTES)
    _check(line_record.get("approver") == control.get("approver"), "AUTH:line_policy:APPROVER")
```

`control` is the record `find` returned at `:198`; the manifest approver already equals it (`:205`), so after C6 every grant of a sealed arm has one approver. The checks raise `Refused(UNSEALED, detail)` through `_check`/`_fail` (`:34-41`). `verify_staged` also runs in the C2a.5b observer (`:513-517`), so a historical receipt with mixed approvers would now be refused; P0 step 4 checks that none exists.

#### C7. `afo/line_orders.py` (`Placer.cycle`, `:1388-1389`)

Replace

```python
        esc = Escalator(self.line, str(policy.get("escalation.github_repo") or "jnsagai/forge-c"),
                        dry_run=not acting, now=now)
```

with

```python
        # ADR-DA-028: under a waived Line grant an escalation is recorded, never sent and never persisted, so a later
        # signed grant still raises it.
        waived = getattr(grant, "code", None) == "AUTH_OK_OWNER_WAIVER"
        esc = Escalator(self.line, str(policy.get("escalation.github_repo") or "jnsagai/forge-c"),
                        dry_run=not acting or waived, now=now)
```

`persist` stays `None`, so `Escalator.__init__` sets `persist = not dry_run = False` (`:1202-1204`): `raise_once` builds a `DRY_RUN` record, calls no `line.gh` (`:1233-1234`) and appends nothing to `escalations.jsonl` (`:1239-1240`). Because `_done()` counts `DRY_RUN` records as done (`:1207-1216`), persisting them would suppress the issue under a later signed grant; with nothing persisted, the first signed cycle raises it. Under a waiver the escalation is visible **only** in the cycle's returned `actions` (status `DRY_RUN`, `:1405-1416`, returned at `:1452`) and, because the cycle is acting, in `supervisor/placement.jsonl` (`:1436-1440`; logged once per conductor process by the in-memory `_logged` set). The comparison uses the literal: `line_orders` does not import `authz` (`:40-51`), and no import is added. `getattr` keeps the development grant (`afo/owner_supervised_development.py:1172`, code `OWNER_SUPERVISED_DEVELOPMENT_UNACCEPTED`) and the signed `Grant` on today's behaviour.

#### Reason codes

| Code | Raised by | Meaning |
| --- | --- | --- |
| `AUTH_OK_OWNER_WAIVER` | `verify` | allowed under the owner's waiver; `reason` is `OWNER_WAIVER_2026-12-19` |
| `AUTH_WAIVER_BASE_NOT_ALLOWED` | `verify`, `waive` | the base does not resolve below a `WAIVER_ROOTS` entry, is inside `REPO_ROOT/config`, or is not a private staged dir |
| `AUTH_WAIVER_SCOPE_INVALID` | `verify`, `waive` | one or more record limits fail; `reason` lists the failed rule names in `waiver_errors` order |
| `AUTH_WAIVER_INVALID` | `verify` | `<id>.sig` is missing, a symlink, not a regular file, larger than 4096 bytes, or not byte-equal to `waiver_body(auth)` |
| `AUTH_WAIVER_ID_RESERVED` | `verify` | a record that is not waived uses a `WAIVED-` id |
| `AUTH_WAIVER_REQUEST_UNSCOPED` | `verify` | a waived grant asked for an order-creating action without `order_id`; for a `service_action` outside its list or without `order_id` and `model`; or with a request `model` other than `"cpu"` (any action) |
| `OWNER_WAIVER_FORBIDS` | `policy.load` (inside the `MODE_PILOT_NOT_AUTHORIZED` issue) | a waived PILOT with a forbidden flag on; `reason` lists the flags |
| `AUTH:role_trial:<role>:APPROVER`, `AUTH:line_policy:APPROVER` | `verify_staged` (detail of `NATIVE_EXPERIMENT_AUTHORITY_UNSEALED`) | the grant's approver differs from the control approver |
| `OWNER_BOOTSTRAP_BCD_OWNER_WAIVER_REFUSED` | `owner_profile_bootstrap` | the bootstrap's launch decision rests on a waiver |
| `WAIVE_RECORD_UNREADABLE`, `WAIVE_APPROVER_NOT_WAIVER`, `WAIVE_RECORD_NAME`, `WAIVE_TARGET_EXISTS` | `waive` | CLI-only refusals; `waive` writes nothing when it refuses |

Existing codes and their order are unchanged.

#### Truth table of `verify` (first failing row wins)

| # | Applies to | Condition | Code |
| --- | --- | --- | --- |
| 1 | all | schema invalid (`:78-80`) | `AUTH_SCHEMA_INVALID` |
| 2 | waived | base not allowlisted | `AUTH_WAIVER_BASE_NOT_ALLOWED` |
| 3 | waived | any rule in `waiver_errors` fails | `AUTH_WAIVER_SCOPE_INVALID` |
| 4 | waived | body file missing, symlink, not regular, oversize, or not byte-equal | `AUTH_WAIVER_INVALID` |
| 5 | not waived | id starts with `WAIVED-` | `AUTH_WAIVER_ID_RESERVED` |
| 6 | not waived | `ssh-keygen -Y verify` fails | `AUTH_SIGNATURE_INVALID` |
| 7–12 | all | revoked; not current; policy, mode, action, scope (`:84-98`) | unchanged codes |
| 13 | waived | order-bound action (submit, launch, het preflight, CPU request replay) without `order_id` | `AUTH_WAIVER_REQUEST_UNSCOPED` |
| 14 | waived | `service_action` present and (not in a non-empty list, or no `order_id`, or no `model`) | `AUTH_WAIVER_REQUEST_UNSCOPED` |
| 15 | waived | request has a `model` other than `"cpu"` (in practice a role alias in `scope.models`), any action, `cpu_request_replay` included | `AUTH_WAIVER_REQUEST_UNSCOPED` |
| 16 | waived | otherwise | `AUTH_OK_OWNER_WAIVER` |
| 17 | not waived | otherwise | `AUTH_OK` |

A signed record never reaches rows 2–4 or 13–16; it differs from today only by row 5, which no shipped record meets. `revoked_utc` is outside `message` (`:31`, `:42-43`), so revocation needs no re-waive.

**Request truth table.** Waived record: actions submit/launch/recover; scope `order_ids [WO-W0-1]`, `driver_classes [generic]`, `models [cpu, <Ornith alias>, <Qwen alias>]`, `service_actions [line_stack_restart]`.

| Request (action, request) | Real caller | Signed record | Waived record |
| --- | --- | --- | --- |
| none, none | #60 `policy.py:121`, `line_orders.py:227`, `readiness.py:29` | `AUTH_OK` | `AUTH_OK_OWNER_WAIVER` |
| submit, order+driver+`cpu` | `cli.py:41`, `line_orders.py:1647` | `AUTH_OK` | `AUTH_OK_OWNER_WAIVER` |
| launch, order+driver+`cpu`+`line_stack_restart` | `line_orders.py:1513`, `line_stack_lifecycle.py:215` | `AUTH_OK` | `AUTH_OK_OWNER_WAIVER` |
| recover, `{}` | `line_orders.py:1713` | `AUTH_OK` | `AUTH_OK_OWNER_WAIVER` |
| recover, order+driver+role alias | `native_experiment_authority.py:199`, `local_agent.py:76` | `AUTH_OK` | `AUTH_WAIVER_REQUEST_UNSCOPED` |
| launch or submit, order+driver+role alias | none on the EXP-001 path | `AUTH_OK` | `AUTH_WAIVER_REQUEST_UNSCOPED` |
| recover, order+driver+`cpu` | `local_agent.py:76` without a job model | `AUTH_OK` | `AUTH_OK_OWNER_WAIVER` |
| launch, order `WO-W0-1`, model `codex-claude` | `scheduler.py:201-208`, `dispatch.py:112` | `AUTH_OUT_OF_SCOPE` | `AUTH_OUT_OF_SCOPE` (and no waived record can list it) |
| recover, order+`line_orphan_sweep` | `line_orders.py:1519` | `AUTH_OUT_OF_SCOPE` | `AUTH_OUT_OF_SCOPE` |
| recover, `line_run_worktree_cleanup` only | `line_orders.py:1817` | `AUTH_OUT_OF_SCOPE` | `AUTH_OUT_OF_SCOPE` |
| launch, order `WO-OTHER` | any | `AUTH_OUT_OF_SCOPE` | `AUTH_OUT_OF_SCOPE` |
| launch, `{"model": "cpu"}` only | `qualification_intake.py:218-219` | `AUTH_OK` | `AUTH_WAIVER_REQUEST_UNSCOPED` |
| launch, order+`line_stack_restart`, no model | none today | `AUTH_OK` | `AUTH_WAIVER_REQUEST_UNSCOPED` |
| `operate_service`, any | `operational_campaign.py:120` | `AUTH_ACTION_NOT_ALLOWED` | `AUTH_ACTION_NOT_ALLOWED` (and no waived record can list it) |

#### Mode-only gate audit (decision 2)

A waived PILOT `Effective` exists only when the four flags are false and `notifications` holds only its two schema keys (C3). Outcomes below assume that.

| Gate | What it opens | Under a waived PILOT |
| --- | --- | --- |
| `afo/conductor.py:104` PILOT block | `dispatch_pending` (`:107`; each command decided per order, `afo/dispatch.py:89`, `:112`), `reconcile_inflight`, `reconcile_running` with `recovery.make_recover` (each recovery decided per order, `afo/recovery.py:557-572`) | runs; every side effect passes a per-order waived grant (truth table) |
| `afo/conductor.py:112-121` recovery planner (Fabro planner on the Claude login, or the local agent) | `engineering.enable_recovery_planner` | **off** (C3); `planner = None`. The comment at `:112` ("owner-signed policy") becomes stale wording under a waiver; not edited (file stays byte-identical) |
| `afo/conductor.py:137` `maintainer.open_cases` | `maintenance.enable_factory_maintainer` (`afo/maintainer.py:970-971`) | **off**, returns `[]` |
| `afo/conductor.py:138` `local_agent.sweep_maintenance` | the same flag (`afo/local_agent.py:892-894`) | **off**, returns `[]` |
| `engineering.allow_scoped_product_draft_rework` (decision 11) | scoped product-draft rework | **off** (C3) |
| `afo/local_agent.py:112-114` `enabled` | planner flag for the planner role, maintainer flag otherwise | **False** for both roles |
| `afo/local_agent.py:1043` `maintainer.publish` → `git push`, `gh pr create --draft` (`afo/maintainer.py:934-961`) | `maintenance.enable_factory_maintainer` (`afo/maintainer.py:911-912`) and `maintenance.allow_proposal_pr` (`:934`) | **refused** `MAINTAINER_DISABLED_BY_POLICY`; two independent flags are false |
| `afo/maintenance_binding.py:31`, `afo/maintenance_rework.py:69` | jobs created by `sweep_maintenance`; rework also needs `L.enabled` | no job is created under a waiver; rework refused `MAINTENANCE_REWORK_AUTHORITY_CHANGED` |
| `afo/conductor.py:141-144` `deadletter.sweep`, `alerts.deliver(store)`, `store.forward_events` | local case records, the local notification file and the 002 ledger | runs, local only: no adapter exists (S14) |
| `afo/conductor.py:156` `learning_cycle` | local lesson capture, a Fabro read, CAPA routing into the local CRE store | runs, local only; lessons stay untrusted until CRE validation (unchanged). It also runs outside PILOT under `FORGE_DURABLE_AUTONOMY=1` (`:88-89`), so it is not opened by the waiver |
| `afo/cli.py:39` intake approval | then `find(submit_workorder, order request)` | per-order rules |
| `afo/mission_admin.py:18` | then `find`/`verify` `recover_workorder` | in-scope orders only (Q11) |
| `afo/mission_capacity.py:85`, `afo/mission_deadline.py:79` | then runbook-bound `verify` | refused by the runbook rule |
| `afo/line_recovery_control.py:119` (CPU profile needs PILOT) | then the control grant | allowed in scope |
| `afo/native_experiment_authority.py:252`, `afo/native_experiment_manifest.py:373` | then every grant and the approver checks | allowed for an all-waived set |
| `afo/private_prepared_launch.py:468`, `:2672`; **#60** `lrtx/swe3_preflight_cohort.py:157` | then grant id equality and `verify` | allowed from an allowlisted base |
| `reliability/policy.py:144`, `:151`, `reliability/recovery.py:240`, `reliability/production.py:37`, `:54` | the CRE policy's own mode and authorization | unaffected: not `afo/authz` |
| `afo/owner_supervised_development.py` mode | its own directive | unaffected |
| Line cycle `afo/line_orders.py:1379-1416` (`acting = grant.allow`) | `_reconcile`, `coordinate`, `_cleanup`, and the `Escalator` (`gh issue create`, `:1223-1240`) | reconcile/coordinate go through `permit` per request; cleanup refused (service scope); **no issue is created and nothing is written to `escalations.jsonl`** (C7): the escalation shows only in the cycle's `actions`/status and in `placement.jsonl` |

#### Caller and evidence audit

"None" = caller code unchanged; outcome for a waived record shown.

| Caller | Depends on | Waived record | Change |
| --- | --- | --- | --- |
| **#60** `afo/policy.py:121-126` | `.allow`, `.code`, `.authorization_id` | PILOT with `auth_code AUTH_OK_OWNER_WAIVER` only if the flags are false; else OBSERVE_ONLY `OWNER_WAIVER_FORBIDS` | **C3** |
| `afo/authority.py:49-50`, `:73-82` | `.allow`, `.code` | `ALLOWED` with `auth_code AUTH_OK_OWNER_WAIVER`; logged | **C4** |
| `afo/readiness.py:29-30`, `:49` | "signed PILOT authorization valid" | false | **C2** |
| `afo/owner_profile_bootstrap.py:215-222`, `:250-251` (GPU lock `:22`, `:299`) | `decide(launch_workorder, model=<GPU profile>, line_stack_restart)` | refused: GPU profile out of scope; any waived decision `BCD_OWNER_WAIVER_REFUSED` | **C5** |
| `afo/native_experiment_authority.py:188-224` | grants, approver equality | all-waived set seals; mixed set refused | **C6** |
| `afo/cli.py:39-48`; `afo/queue.py:880-882`; `afo/overnight.py:27-29` | `ok`; code on refusal | `(True, "AUTH_OK_OWNER_WAIVER")` for in-scope `cpu` envelopes | none |
| `lrtx/operator_chat_runtime.py:62-65` | `approve(env, eff)` with the production policy | the production policy's base is not allowlisted, so a waived `authorization_ref` is refused `AUTH_WAIVER_BASE_NOT_ALLOWED` | none |
| `afo/dispatch.py:89`, `:112` (default `decide`), `:441` | `.allow` per command / per order | allowed only for in-scope orders with model `cpu`; refused for `codex-claude`, any other model and any alias | none |
| `afo/scheduler.py:89-90`, `:201-208` | `allowed_model_profiles`, then `decide(launch)` | as `dispatch`; a policy that lists an alias still cannot launch it (row 15) | none |
| `afo/local_agent.py:70-76` | `decide(recover_workorder, order request [+ model])` | allowed in scope for the order's own `cpu` model; with a job model (a role alias, `authorized_job` `:79-81`) refused (alias rule) | none |
| `afo/request_admission.py:96-97`, `:255-258` | `local_agent.authorized_job` / `authorized(order, eff, job["model"])` | refused under a waiver (alias rule) | none |
| `afo/product_job.py:532` | `authorized_job` / `authorized(order, eff, job["model"])` | refused under a waiver (alias rule) | none |
| `afo/native_experiment_adapter.py:204` | `local_agent.authorized_job(row, eff, role_job, runtime=True)` | refused under a waiver (alias rule) | none |
| `afo/line_recovery_product.py:396`, `:470-471` | `local_agent.authorized(order, eff, job["model"])`, `authorized_job` | refused under a waiver (alias rule); `seal_job` (`:492`) is therefore not reached | none |
| `afo/line_maintenance_coordinator.py:69` | `L.enabled(ROLE, eff)` and `L.authorized_job` | refused under a waiver (maintainer flag off; alias rule) | none |
| `afo/line_cloud.py:147-151` | `verify_grant` (default base), `model = spec["profile"]` (cloud) | refused: base not allowlisted; cloud profile out of scope | none |
| `afo/line_orders.py:195-231`, `Grant.view` `:209`, status `:1352`, `:1452`; `afo/line_recovery.py:180` | `.allow`, `.code` | status shows `AUTH_OK_OWNER_WAIVER` | none |
| `afo/line_orders.py:1388-1416` `Escalator` | `dry_run`, `persist` | dry run, nothing persisted, no `gh` call | **C7** |
| `afo/line_orders.py:1512-1519`, `:1544-1547`, `:1647-1650`, `:1713`, `:1800`, `:1817`, `:1824`; `afo/line_stack_lifecycle.py:215`, `:232`; `afo/line_recovery_product.py:313`, `:660`; `afo/line_recovery.py:128`; `afo/line_recovery_coordination.py:236` | `permit(...).allow` | request truth table | none |
| `afo/line_orders.py:1260`, `:1341` (explicit `auth_base`); `afo/line_recovery_runtime.py:83`; `afo/line_soak_intake.py:138` | explicit Line bases | waived records accepted only if that base is allowlisted; production bases are not (P0) | none |
| `afo/line_recovery_control.py:154-158` | `.allow`, `line-recovery-014:` | allowed | none |
| `afo/native_experiment_manifest.py:313-335` | approver equality `:320`, `sha256:` runbook | allowed when control and manifest are both waived; mixed refused `AUTHORITY` | none |
| `afo/private_prepared_launch.py:437-482`, `:757-765`, `:790-807` (submit/validate, historical `:2663`) | staged copy of `root/authority` and the product; `approved_by`; runbooks; at least one signer line | verified from a staged copy of **any** owner-uid `0o700` private root (name-based staged rule), with `approved_by = OWNER_WAIVER_2026-12-19`, a `cpu` `model_profile` and the flags false | none (decision 12) |
| `afo/private_prepared_launch.py:822-835` (claim `:2129`, reserve `:2134`, dispatch `:2139`) | `policy.load(root/authority/afo.yaml, auth_base=root/authority, allowed_signers=)` at the real root (`:828-831`) | allowed only if `root` is below `WAIVER_ROOTS`; otherwise `OBSERVE_ONLY` → `PRIVATE_PREPARED_AUTHORITY_CHANGED` (`:834`) | none |
| `afo/product_role_trial.py:118-125` | `find(recover_workorder, request)`, `qualification-product-014:` | reached only from product-job admission, which the alias rule refuses; with a `cpu` request allowed | none |
| `lrtx/role_capability.py:138-143`; `afo/qualification.py:313-317`, `:436-447`; `afo/protocol_faults.py:164-168`; `afo/scheduler.py:147` | `qualification-014:` runbook | refused | none |
| `afo/mission_capacity.py:100-105`, `afo/mission_deadline.py:92-97` | amendment / extension runbooks | refused | none |
| `afo/runtime.py:110-118` | `factory-revision:` | refused | none |
| `afo/operational_campaign.py:120`, `:139` | `operate_service` | refused | none |
| `afo/mission_admin.py:25-41`, `:66-86`, `:96` | `find`/`verify` `recover_workorder` from `authz.AUTH_DIR`; continuation records `grant_sha256` | allowed in scope when `AUTH_DIR` is allowlisted; the continuation record's grant digest identifies the waived record | none (Q11) |
| `afo/recovery.py:557-572` | `.allow`, scope | allowed in scope | none |
| `afo/line_soak_snapshot.py:64-79`, `afo/line_soak_prerequisites.py:300-306`, `:311-333` | `.sig` in base; byte capture | unchanged; production soak bases are not allowlisted | none |
| **#60** `lrtx/swe3_preflight_cohort.py:100`, `:145-163`, `:510-511`; **#60** `lrtx/swe3_preflight_selection.py:246-254`, `:285`; **#60** `lrtx/swe3_preflight_execution.py:286-290` | `policy.load(path, auth_base=<common parent>/authority, allowed_signers=)`; het grant; `.sig` capture | allowed when the authority dir is allowlisted (cohort staging allowed by its prefix) and the flags are false | none |
| `afo/owner_supervised_development.py:1180-1196` | own `AuthDecision` | not reached | none |
| `afo/audit.py:64-65` | regex on `def verify(`, `NAMESPACE =` | still present | none |

**How a waived record appears in evidence.** No receipt schema changes. Five independent markers:
1. the `WAIVED-` id in every receipt, snapshot, Line status and log that names a grant;
2. `approver: OWNER_WAIVER_2026-12-19` and `approval_evidence_ref: docs/adr/ADR-DA-028-owner-signature-waiver.md` in every record copy;
3. every copied `.sig` is self-describing JSON (`"schema": "forge-c/afo-owner-waiver/1"`, the quote), never `-----BEGIN SSH SIGNATURE-----`;
4. `AUTH_OK_OWNER_WAIVER` wherever `verify`'s code is recorded: `Grant.view`, `cli.approve`, **the `policy_evaluation` log (`auth_code`) and the `authority` decision log (`auth_code`)** (C3, C4);
5. `readiness` never counts it as signed (C2).

The frozen field names `signature` (`afo/native_experiment_authority.py:128-129`, `afo/private_prepared_launch.py:480`, `:2666`, `:2713`) keep their names (Q9).

#### Tests

Each test names the defect it catches. **No fixture uses a fixed date**: every time is relative to `NOW = datetime.now(UTC).replace(microsecond=0)` taken in the fixture, as `tests/test_native_experiment_job_authority.py:48`, `:127-128` do.

**Common fixture, `test_afo_owner_waiver.py`:**
- `W = authz.OWNER_WAIVER["id"]`; `ORN, QW = sorted(authz.WAIVABLE_ROLE_MODELS)` by role (`ORN` the Ornith alias).
- `env(tmp_path, monkeypatch)`: its own fixture (it does **not** reuse `tests/test_afo_m0_policy_authz.py`'s, which wraps `authz.verify` at `:25`, `:30-36`):
  - `FORGE_STATE_DIR = tmp_path/"state"`; delete `FORGE_OWNER_DEVELOPMENT_RECORD`/`_SHA256`;
  - owner key by `ssh-keygen -t ed25519`; `allowed_signers` = `owner namespaces="forge-afo-authorization" <pub>`;
  - `root = tmp_path/"root"`, `auth = root/"auth"` (mode `0o700`); `monkeypatch.setattr(authz, "WAIVER_ROOTS", (root,))`;
  - monkeypatch `authz.AUTH_DIR`, `authz.ALLOWED_SIGNERS`, `authz.REVOKED` to these paths.
- `policy_file(tmp_path, ref, **flags)`: the shipped `config/factory/afo-policy.yaml` with `mode: PILOT`, `authorization_ref: ref`, **`engineering.enable_recovery_planner: false`** and any `flags` overrides, written to `tmp_path/"afo-policy.yaml"`; returns the path and `policy.load(path).sha256`.
- `record(sha, aid="WAIVED-EXP001-T1", **over)`:

  ```
  {"schema_version": "1.0", "authorization_id": aid, "approver": W,
   "approval_evidence_ref": authz.OWNER_WAIVER["evidence_ref"],
   "issued_utc": (NOW - timedelta(minutes=5)).isoformat(), "expires_utc": (NOW + timedelta(days=7)).isoformat(),
   "policy_sha256": sha, "mode": "PILOT",
   "allowed_actions": ["submit_workorder", "launch_workorder", "recover_workorder"],
   "scope": {"order_ids": ["WO-W0-1"], "driver_classes": ["generic"], "models": ["cpu", ORN, QW],
             "service_actions": ["line_stack_restart"]},
   "signature_ref": aid + ".sig", "signed_runbook_ref": None, **over}
  ```

- `signed(sha, aid="OWNER-T1", **over)`: the same record with `approver "owner"`, `approval_evidence_ref "fixture:w0"`, written and signed with `authz.sign(path, key)`. **This replaces every use of the expired m0 record** (rev 1 T6/T8/T16).
- `put(rec, *, waive=True, base=auth)`: writes `<id>.json` (`canonical_json`, `0o600`), removes an existing `.sig`, then `authz.waive(path)`; with `waive=False` it writes `authz.waiver_body(rec)` directly (to show `verify` refuses on its own).
- `check(rec, action=None, request=None, mode="PILOT", now=NOW, base=auth)` → `authz.verify(...)`.
- `REQ = {"order_id": "WO-W0-1", "driver_class": "generic", "model": "cpu"}`.

**T1. Accepted in scope.** `check(rec, "launch_workorder", REQ) == AuthDecision(True, "AUTH_OK_OWNER_WAIVER", W, "WAIVED-EXP001-T1")`; `check(rec).code` same; `("recover_workorder", {**REQ, "model": QW})` gives `AUTH_WAIVER_REQUEST_UNSCOPED` although `QW` is in `scope.models` (decision 13); a het record (`allowed_actions ["het_preflight_check"]`, `models ["cpu"]`, runbook `het-preflight:` + `"a"*64`) gives it for `("het_preflight_check", {"order_id": "WO-W0-1"})`; a spy on `authz.signature_valid` records zero calls. Revision 4: a replay record (`allowed_actions ["cpu_request_replay"]`, `order_ids ["EXP-001-REPLAY-1"]`, `models ["cpu"]`, `service_actions []`, runbook `sha256:` + 64 hex) gives it for `("cpu_request_replay", {"order_id": "EXP-001-REPLAY-1", "model": "cpu"})`. *Catches:* a waiver that still needs a signature or returns `AUTH_OK`.

**T2. Waiver body and CLI write.** After `put(rec)`: the `.sig` equals `waiver_body(rec)`; it parses to exactly five keys with `record_sha256 == sha256(message(rec))`; it does not start with `b"-----BEGIN SSH SIGNATURE-----"`; mode `0o400`, `st_nlink == 1`; the directory holds exactly the `.json` and `.sig` (no `.publish-*` left). `waive` returns `{"waiver": str(path), "authorization_id": ..., "record_sha256": sha256(message(rec)), "waiver_sha256": sha256(body)}`; a second `waive` returns the same dict with bytes and `st_mtime_ns` unchanged. After the record is rewritten with a second order id, `waive` raises `WAIVE_TARGET_EXISTS` and the `.sig` is unchanged. With `durable.immutable_bytes` monkeypatched to raise `Refused("IMMUTABLE_ARTIFACT_CHANGED")` on a fresh record, `waive` raises `WAIVE_TARGET_EXISTS`. *Catches:* overwrite, partial writes, a body that looks like a signature.

**T3. Record limits.** Parametrized; each case changes `record()` and uses `put(..., waive=False)`. Expected `AUTH_WAIVER_SCOPE_INVALID` with `reason` equal to the rule. Except case o, the same record through `authz.main(["waive", str(path)])` exits 1, prints `{"refused": "AUTH_WAIVER_SCOPE_INVALID", ...}` and writes no `.sig`.

| Case | Change | Rule |
| --- | --- | --- |
| a | `mode="ACTIVE"`, checked with `mode="ACTIVE"` | `mode` |
| b | `scope` without `order_ids` | `order_ids` |
| c | `order_ids: []` | `order_ids` |
| d | 65 order ids | `order_ids` |
| e | actions + `operate_service` | `allowed_actions` |
| f | actions + `reconcile_run` | `allowed_actions` |
| g | `allowed_actions: []` | `allowed_actions` |
| h | `service_actions: ["line_orphan_sweep"]` | `service_actions` |
| i | `service_actions: ["line_stack_restart", "service_restart"]` | `service_actions` |
| j | `scope` without `models` | `models` |
| k | `models: ["cpu", "local-rtx-v2"]` | `models` |
| l | `models: ["cloud-bridge-claude-author-claude-inspector"]` | `models` |
| m | `expires_utc` = issued + 14 d + 1 s | `window` |
| n | `expires_utc == issued_utc` | `window` |
| o | naive `issued_utc`/`expires_utc` (no offset). Asserted: `authz._window_ok(rec) is False` and `verify(...).allow is False` with `code in {"AUTH_SCHEMA_INVALID", "AUTH_WAIVER_SCOPE_INVALID"}` (the schema's `date-time` format is enforced when `rfc3339-validator` is installed, and then row 1 wins). Exempt from the CLI assertion | `window` |
| p | `approval_evidence_ref: "owner chat"` | `approval_evidence_ref` |
| q | `signature_ref: "other.sig"` | `signature_ref` |
| r | `aid="EXP001-T1"` (files named to match) | `authorization_id` |
| s | runbook `mission-capacity-amendment-014:` + `"a"*64` | `signed_runbook_ref` |
| t | runbook `qualification-014:` + `"a"*64` | `signed_runbook_ref` |
| u | runbook `factory-revision:` + `"a"*40` | `signed_runbook_ref` |
| v | runbook `sha256:` + `"A"*64` | `signed_runbook_ref` |
| w | `models: ["cpu", "codex-claude"]` | `models` |
| x | `models: ["cpu", "deepseek-flash"]` | `models` |
| y | `models: ["cpu", "made-up-model"]` (unknown string) | `models` |
| z | `models: ["cpu", "local-rtx-v9-not-in-catalogue"]` (no such profile file) | `models` |
| aa | `scope.maintenance_window_ref: None` (present, null) | `maintenance_window_ref` |
| ab | `aid = "WAIVED-" + "x"*118` (125 characters) | `authorization_id` |

Boundaries accepted: exactly 14 days; exactly 64 order ids; `aid` of 124 characters; each of the five runbook forms with `"a"*64`; `models: ["cpu"]` alone; `models: ["cpu", ORN, QW]` (aliases in scope are accepted at record level; requests naming them are refused, T8). Combined b + e gives `reason == "allowed_actions,order_ids"`. Revision 4: `allowed_actions` with `cpu_request_replay` passes `waiver_errors`; an unknown action still fails the `allowed_actions` rule. *Catches:* each missing limit, off-by-one, a widened runbook pattern, any model outside the allowlist.

**T4. Forged or broken waiver body.** `AUTH_WAIVER_INVALID` for: (a) a body bound to another record; (b) the record edited after `waive`; (c) another `quote`; (d) schema `/2`; (e) no `.sig`; (f) 4097 bytes; (g) a real `ssh-keygen -Y sign` of `message(rec)`; (h) a symlink to a file holding the correct body; (i) a directory named `<id>.sig` — and `verify` returns, no exception escapes, and `find` and `policy.load` return normally; (j) a FIFO named `<id>.sig` — `verify` runs in a thread joined with a 5 s timeout and must have returned. A spy on `os.close` shows the descriptor closed in (i) and (j). *Catches:* digest not bound, symlink following, a directory or FIFO that raises or blocks, fd leaks.

**T5. Approver is not the waiver principal.** Each record has a correct `waiver_body` in its `.sig`: (a) `approver="owner"`, id `OWNER-1`: `AUTH_SIGNATURE_INVALID`; (b) `approver="OWNER_WAIVER_2026-11-11"`, id `OWNER-2`: `AUTH_SIGNATURE_INVALID`; (c) `approver="owner"`, id `WAIVED-X`, genuine SSH signature: `AUTH_WAIVER_ID_RESERVED`, `signature_valid` not called; (d1) `approver=W + " "`, id `WAIVED-EXP001-T1`: `AUTH_WAIVER_ID_RESERVED`; (d2) `approver=W + " "`, id `OWNER-4`: `AUTH_SIGNATURE_INVALID`. *Catches:* a waiver for any approver; a signed record presented as waived.

**T6. The real signature path is unchanged.** `signed(sha)` (valid now, actions submit/launch/recover, same scope as `record`) gives `AuthDecision(True, "AUTH_OK", "", "OWNER-T1")`; the `signature_valid` spy records one call. `tests/test_afo_m0_policy_authz.py` passes unmodified. *Catches:* a regression of the owner-signed path.

**T7. Every non-signature check still applies.** From `put(rec)`: `revoked_utc` set after waiving: `AUTH_REVOKED`; id in `revoked.txt`: `AUTH_REVOKED`; `now` = issued − 1 s and `now` = expires: `AUTH_NOT_CURRENT`; `policy_sha256="0"*64` (waived): `AUTH_POLICY_MISMATCH`; extra field: `AUTH_SCHEMA_INVALID`; `("het_preflight_check", {"order_id": "WO-W0-1"})`: `AUTH_ACTION_NOT_ALLOWED`; `("operate_service", ...)`: `AUTH_ACTION_NOT_ALLOWED`; `("cpu_request_replay", …)` (revision 4): `AUTH_ACTION_NOT_ALLOWED`; `REQ` with `WO-OTHER`, `local-rtx-v2` or driver `other`: `AUTH_OUT_OF_SCOPE`. *Catches:* a waiver path that skips later checks.

**T8. Request rules.** Waived record: `("launch_workorder", {"driver_class": "generic", "model": "cpu"})` and the same for submit, and `("het_preflight_check", {})` on the het record: `AUTH_WAIVER_REQUEST_UNSCOPED`; `("launch_workorder", {"model": "cpu"})` (the `qualification_intake.py:219` shape): same; `("recover_workorder", {})`: `AUTH_OK_OWNER_WAIVER`; `("recover_workorder", {"service_action": "line_run_worktree_cleanup"})`: `AUTH_OUT_OF_SCOPE`; launch with `line_stack_restart` and no model: UNSCOPED; with `scope.service_actions` absent, launch with `line_stack_restart`: UNSCOPED; `("launch_workorder", {**REQ, "model": QW})`, `("submit_workorder", {**REQ, "model": ORN})`, `("recover_workorder", {**REQ, "model": QW})` and `(None, {"model": ORN})`: UNSCOPED with `reason == "model=<alias>"`; `("recover_workorder", REQ)` (model `cpu`): `AUTH_OK_OWNER_WAIVER`. The same requests against `signed(sha)` give today's codes (`AUTH_OK` for the order-less launch and every alias request). Revision 4: `("cpu_request_replay", {"model": "cpu"})` gives UNSCOPED; with the alias models `QW` or `ORN` (on a replay record whose `scope.models` lists them), UNSCOPED with `reason == "model=<alias>"`. *Catches:* order-less admission, a service action through an empty list, any alias request under a waiver.

**T9. Base allowlist.**
- `authz.WAIVER_ROOTS` default equals `(Path("/mnt/data/forge-c-cpu-qualification"), Path("/mnt/data/forge-c-egm-qualification-20261218"))` and `WAIVER_STAGE_PREFIXES` equals the three literals (pins).
- A base outside the roots (`tmp_path/"outside"`): `AUTH_WAIVER_BASE_NOT_ALLOWED`; `waive` there refuses with the same code and writes nothing.
- `REPO_ROOT/"config/factory/afo-authorizations"`: refused without opening a file. With `WAIVER_ROOTS = (REPO_ROOT,)` monkeypatched, still refused (`config/` belt).
- `root/"link"` → symlink to `tmp_path/"outside"`: refused (escape). `tmp_path/"elsewhere"` → symlink to `auth`: accepted (judged by its target).
- Staged dirs, with `WAIVER_ROOTS = ()` and `tempfile.tempdir` monkeypatched to `tmp_path/"tmp"`: `TemporaryDirectory(prefix=p)` for each of the three prefixes accepted; prefix `forge-other-` refused; a staged dir chmod `0o755` refused; a subdirectory of a staged dir refused; a symlink named `forge-private-launch-verification-x` in the temp dir pointing to `tmp_path/"outside"`: refused (judged by its resolved target).
- A nonexistent base: refused (strict resolve).
*Catches:* a waiver read from production or an arbitrary directory; a symlink escape.

**T10. CPU profile dependency and alias pin.**
- `authz.CPU_PROFILE` monkeypatched to a missing path, to a symlink to the real `cpu.yaml`, to a copy with `id: gpu`, and to a copy with `inspector.backend: cuda`: `AUTH_WAIVER_SCOPE_INVALID` with `models` for each, and `models: ["cpu"]` alone too.
- The real tree: `authz.cpu_profile_present() is True`.
- Pin: `authz.WAIVABLE_ROLE_MODELS == set(compute_profile.REFERENCE_MODELS.values()) == set(profile.role_models(profile.load("cpu")).values())`. The pin keeps `scope.models` equal to what the native seal expects; it grants no request (decision 13): for each alias `a`, `check(rec, "recover_workorder", {**REQ, "model": a}).code == "AUTH_WAIVER_REQUEST_UNSCOPED"`. (Needs `httpx`, which the Omniverse2 venv has; it is not installed on the drafting host.)
*Catches:* a missing CPU profile that leaves models waivable; aliases drifting from the CPU runtime.

**T11. CLI round trip.** In-process (`authz.main([...])` with `capsys`), because `WAIVER_ROOTS` is a module attribute that a subprocess would not see monkeypatched; `FORGE_AFO_POLICY` points at the fixture policy (read at call time by `policy.load`). `main(["waive", path])` returns 0 and prints JSON with exactly `waiver`, `authorization_id`, `basis` (`"OWNER_WAIVER"`), `record_sha256`, `waiver_sha256`; `main(["verify", path, "--mode", "PILOT", "--action", "launch_workorder"])` returns 0 and prints `"code": "AUTH_OK_OWNER_WAIVER"`. A record with `approver "owner"`: `waive` returns 1 with `WAIVE_APPROVER_NOT_WAIVER`, no file written. *Catches:* broken wiring; a refusal that writes.

**T12. `policy.load` evidence.** Waived record and `policy_file(..., ref)`: `mode == "PILOT"`, `authorization_id == "WAIVED-EXP001-T1"`, `auth_code == "AUTH_OK_OWNER_WAIVER"`, `issues == []`. With `log=True`, the last `policy_evaluation` line has `auth_code == "AUTH_OK_OWNER_WAIVER"`. After the record is edited without re-waiving: `OBSERVE_ONLY`, `auth_code == "AUTH_WAIVER_INVALID"`, `issues[0]` starts with `MODE_PILOT_NOT_AUTHORIZED:AUTH_WAIVER_INVALID`. With `signed(sha)`: `PILOT`, `auth_code == "AUTH_OK"`. *Catches:* a waived PILOT logged without its basis.

**T13. Mode-only gates.** Parametrized over the four `WAIVER_FALSE_FLAGS` (including `engineering.allow_scoped_product_draft_rework`, decision 11): `policy_file(..., ref, **{flag: True})` with the waived record gives `OBSERVE_ONLY`, `authorization_id is None`, and `issues == [f"MODE_PILOT_NOT_AUTHORIZED:OWNER_WAIVER_FORBIDS:{flag}"]`. All four on: the reason lists them in `WAIVER_FALSE_FLAGS` order. `policy.waiver_conflicts({**pol, "notifications": {**pol["notifications"], "slack": {}}})` returns `["notifications.adapters"]` (and `policy.load` of that file is `DISABLED` by the schema). The same flags with `signed(sha)`: `PILOT` (signed path unchanged). With the waived PILOT `eff`: `local_agent.enabled("afo-recovery-planner", eff) is False` and the same for the maintainer role; `maintainer.open_cases(store, eff) == []`; `local_agent.sweep_maintenance(store, eff) == []`; `maintainer.publish(stub, "p1", eff)` raises `MaintainerDenied("MAINTAINER_DISABLED_BY_POLICY")` (stub: `proposal = lambda pid: {"status": "ELIGIBLE_FOR_OFFLINE_REVIEW"}`). *Catches:* planner, maintainer or PR publication reachable under a waiver.

**T14. `authority.decide` evidence.** With T12's `eff`: `decide("launch_workorder", REQ, afo=eff, cre=None, log=True)` returns `Decision(True, "ALLOWED", "launch_workorder", "PILOT", None, "AUTH_OK_OWNER_WAIVER")`, and the last `authority` log record has `auth_code == "AUTH_OK_OWNER_WAIVER"` and `authorization_id == "WAIVED-EXP001-T1"`. `WO-OTHER`: `code == "AFO_AUTH_OUT_OF_SCOPE"`. `service_restart`: `AFO_AUTH_ACTION_NOT_ALLOWED`. With a signed policy: `auth_code == "AUTH_OK"`. *Catches:* `ALLOWED` recorded without the basis.

**T15. `cli.approve`.** Envelope `{"request_id": "WO-W0-1", "driver_class": "generic", "model_profile": "cpu", "authorization_ref": "WAIVED-EXP001-T1"}`: `(True, "AUTH_OK_OWNER_WAIVER")`. `model_profile` `local-rtx-v2`: `(False, "AUTH_OUT_OF_SCOPE")`; `codex-claude`: `(False, "AUTH_OUT_OF_SCOPE")`; `QW` and `ORN`: `(False, "AUTH_WAIVER_REQUEST_UNSCOPED")`, although both are in the record's `scope.models`.

**T16. Line grant.** `config/factory/line-policy.yaml` with `mode: PILOT`, `authorization_ref: WAIVED-EXP001-T1` in `tmp_path`; the waived record bound to `line_orders.load_policy(p).sha256` in `auth`; `g = line_orders.verify_grant(load_policy(p), now=NOW.timestamp(), base=auth)`. `g.allow`, `g.code == g.view()["code"] == "AUTH_OK_OWNER_WAIVER"`; `g.permit` gives the waived column of the request truth table, with the exact request shapes of the cited lines. The same with `base=tmp_path/"outside"` holding a copy: `AUTH_WAIVER_BASE_NOT_ALLOWED`.

**T16b. No outward escalation under a waived Line grant (C7).** In `tests/test_line_conductor_m3.py`'s `env` (`:206-235`; its fake line records `gh_calls`, `:76`, `:166-168`, and `free`, `:156`), using its `write_campaign`, `lineage`, `grant`, `placer`, `drive`, `lin`, `X` and `GB`, with `monkeypatch.setattr(authz, "WAIVER_ROOTS", (env["tmp"],))` and a local helper `waived_line_grant(env, ref)` that rewrites `env["tmp"]/"line-policy.yaml"` with `authorization_ref: ref` and writes the waived record (approver `W`, `order_ids` = the fixture's work orders, `models ["cpu"]`, `service_actions ["line_stack_restart"]`, issued now − 60 s, expires now + 7 d) to `env["tmp"]/"auth"` with `authz.waive`:
- (a) **ESCALATED plan.** Drive the `:499-517` scenario with the signed `grant(env)` until `lin(out, "crc-ll")["state"] == "ESCALATED"`; then remove `escalations.jsonl`, clear `env["line"].gh_calls`, switch to `waived_line_grant(env, "WAIVED-LINE-T16")` and run one `pl.cycle()`. Expected: `out["authorization"]["code"] == "AUTH_OK_OWNER_WAIVER"`; `env["line"].gh_calls == []`; `out["actions"]` holds `{"action": "ESCALATE", "lineage": "crc-ll", "status": "DRY_RUN", ...}`; `escalations.jsonl` does not exist; `placement.jsonl`'s last lines include that action.
- (b) **Low disk.** Fresh `env`, `waived_line_grant` from the start, `env["line"].free = 20 * GB`, two cycles: `gh_calls == []`; each cycle's `actions` holds `{"action": "ESCALATE", "reason": "DISK_BELOW_GUARD", "status": "DRY_RUN"}`; `escalations.jsonl` is unchanged (absent).
- (c) **A later signed grant still raises it.** After (b), switch back to the signed `grant(env)` (policy `authorization_ref: AUTH-T`) and run one cycle: exactly one `gh` call whose title contains `disk below`, and `escalations.jsonl` holds one `CREATED` record.
- The existing `:499-524` and `:728-739` tests pass unmodified (signed path unchanged).
*Catches:* a GitHub issue opened under a waiver; a dry-run record that suppresses the later real issue.

**T17. Readiness never counts a waiver as signed.** `readiness.assess({"tasks": tasks}, soaks=[])` (tasks as `tests/test_afo_m7_readiness.py:104-105`), `FORGE_AFO_POLICY` the waived policy: `"signed PILOT authorization valid"` is missing. With `signed(sha)` and its policy: met. Onboarding precedent: `onboarding.approval.OWNER_WAIVER["decided_by"] == "OWNER_WAIVER_2026-11-11"`, `tests/test_onboarding_approval.py` passes unmodified.

**T18. `owner_profile_bootstrap` refuses waived decisions.** `owner_profile_bootstrap._launch_decision_allowed(request, eff)` with T12's waived `eff`: (a) request `{order WO-W0-1, driver generic, model "cpu", service_action "line_stack_restart"}`: raises `Refused("OWNER_BOOTSTRAP_BCD_OWNER_WAIVER_REFUSED")`; (b) model `local-rtx-v2-omniverse2-ornith-q38-mtp3`: raises `OWNER_BOOTSTRAP_BCD_SERVICE_ACTION_REFUSED`; (c) a signed policy and record with the same scope: returns `None`. `tests/test_owner_profile_bootstrap.py` passes unmodified. *Catches:* the production-GPU-lock path acting on a waiver.

**Native fixture refactor, `test_native_experiment_job_authority.py`:**
- `fx` (`:46-121`) becomes a thin fixture over `build_fx(tmp_path, monkeypatch, *, waived=frozenset())`, `waived ⊆ WAIVABLE_KEYS = {"control", "manifest", "role_trial", "line_policy"}`. With the empty set, the body is today's byte for byte.
- When `waived` is non-empty: `monkeypatch.setattr(authz, "WAIVER_ROOTS", (tmp_path,))`. When `"control" in waived`: `prepare` (`:63`) sets `raw["engineering"]["enable_recovery_planner"] = False` before writing `afo.yaml` (`:69`), because the control grant is the AFO policy's `authorization_ref` (S15).
- Ids are prefixed `"WAIVED-"` in `prepare` before `raw.update` (`:67`): `control` → `arm["line_control_authorization_id"]`; `manifest` → `arm["manifest_authorization_id"]`; `line_policy` → `arm["line_policy_authorization_id"]`; `role_trial` → the trial `authorization_ref` at `:77`, which becomes `"WAIVED-AUTH-JOB-ROLE-" + role`. `paired_inputs` does not cover these ids (`afo/native_experiment_manifest.py:89-93`).
- For those keys the fixture calls `waive(...)` instead of `sign(...)` at `:112-117`, same arguments.
- `waive(f, ref, policy_sha, runbook, *, expiry=None, base=None, models=None)` builds the record exactly as `sign` (`:123-138`; scope at `:130-131`, relative dates at `:127-128`), with `approver = authz.OWNER_WAIVER["id"]`, `approval_evidence_ref = authz.OWNER_WAIVER["evidence_ref"]`; removes an existing `.sig` as `:133-135`; calls `authz.waive(path)`.
- Every existing test in the file passes unmodified.

**#60 cohort fixture refactor, `test_swe3_preflight_cohort.py`:** `create(..., waived=False)` (**#60** `:34-36`). With `waived=True`: `ref = "WAIVED-AUTH-HET-FIXTURE"`; `pol["engineering"]["enable_recovery_planner"] = False` (`:88-91`); the grant (`:111-115`) gets `approver W`, `approval_evidence_ref` the ADR path, `scope {"order_ids": [...], "models": ["cpu"]}`; `authz.waive(grant_path)` replaces `authz.sign` (`:117`); `monkeypatch.setattr(authz, "WAIVER_ROOTS", (tmp_path,))`; and the fixture asserts `expiry - (now - 1 s) <= 14 days`. Every existing test passes unmodified.

**`test_native_experiment_owner_waiver.py`** imports `build_fx`, `waive`, `sign`, `seal`, `add_sends`, `observe`, `_AUDIT`, `_WATCHED` from `test_native_experiment_job_authority` (`:25-26`, `:123`, `:141`, `:150`, `:156`), `native_package` from `test_afo_private_prepared_launch`, and `create_case` from `test_swe3_preflight_cohort`. Fixture `wfx = build_fx(..., waived=WAIVABLE_KEYS)`; its first assertion is that every model in the fixture scope (`:125`) is in `authz.WAIVABLE_MODELS`.

**T19. An all-waived set is not sealed (decision 13).** `seal(wfx)` raises `Refused` with `code == native_experiment_authority.UNSEALED` and `detail == "AUTH:control:AUTH_WAIVER_REQUEST_UNSCOPED"`: the control grant's `job_request` names the author alias (`afo/native_experiment_authority.py:155`, `:199`). This matches the production path: native product jobs are refused before `seal_job` (`afo/line_recovery_product.py:396`, `:470-471`, `:492`). No sealed authority directory is left (`:275`). *Catches:* a native product job sealed under a waiver.

**T20. Mixed sets are refused (decision 5).** With a signed control grant, so the alias request at `:199` is signed and the C6 checks are reached. Each raises `Refused` with `code == native_experiment_authority.UNSEALED` and the stated `detail`:
- (a) `waived={"manifest"}`: `"AUTH:manifest:APPROVER"` (`:205`);
- (b) `waived={"role_trial"}`: `"AUTH:role_trial:author:APPROVER"` (C6);
- (c) `waived={"line_policy"}`: `"AUTH:line_policy:APPROVER"` (C6);
- (d) `waived={"control", "manifest"}`: `"AUTH:control:AUTH_WAIVER_REQUEST_UNSCOPED"` (`:199`, before any approver check);
- (e) all signed (the existing `fx`): seals as today.
*Catches:* half-waived authority sets.

(Revision 2's T21, the historical observation of a sealed waived set, is withdrawn: no waived set can be sealed, so the C2a.5b observer never replays one. The existing signed observation test, `(4, 31, 35)` at `tests/test_native_experiment_job_authority.py:393`, passes unmodified.)

**T22. Manifest selection with waived control and manifest.** Modelled on `tests/test_native_experiment_manifest.py:389-470`: arm ids prefixed `WAIVED-` before `write_manifest`; `signed()` replaced by `waived()` (same grant, waiver principal and evidence ref, `authz.waive`); `WAIVER_ROOTS = (tmp_path,)`; the AFO policy copy with the planner off. `native.select(...)` returns the same selection dict; with the control runbook changed to `"line-recovery-014:" + "b"*64` and re-waived, `select` raises `Refused` with code `AUTHORITY` (detail `LINE_RECOVERY_CONTROL_NOT_OWNER_SIGNED` via `afo/native_experiment_manifest.py:332-335`).

**T23. Private product grant, CPU only — must run, not skip.** In `native_package` (requires `FORGE_HET_NATIVE_REVIEW_ARCHITECTURE`, `tests/test_afo_private_prepared_launch.py:123-125`, and the #60 modules imported at `:120`), helper `rewaive(pkg, ref="WAIVED-AUTH-PRIVATE-INTAKE-FIXTURE", model="cpu")`: removes the old record and `.sig`; sets `authorization_ref = ref`, `approved_by = W`, `model_profile = model` in `pkg.request` and `pkg.signed["request"]`; sets `pkg.policy["authorization_ref"] = ref` and `pkg.policy["engineering"]["enable_recovery_planner"] = False`; sets `pkg.grant` `authorization_id`, `signature_ref`, `approver = W`, `approval_evidence_ref`, `scope.models = [model]`; repeats the writes of `resign()` (`:236-243`); `WAIVER_ROOTS = (pkg.product,)`; calls `authz.waive`. Then `private_prepared_launch._verify_product_grant(pkg.request, files, capture=True, now=pkg.now)` (files named by `_product_window`, `afo/private_prepared_launch.py:440-441`): returns a window, `packed["ref"] == ref`, `base64.b64decode(packed["files"]["signature"]["base64"]) == authz.waiver_body(grant)`; with `approved_by = "fixture"`: `Refused(AUTHORITY_CHANGED)`; with `model = "local-rtx-v2-omniverse2-ornith-q38-mtp3"` (`:168`): `waive` refuses `AUTH_WAIVER_SCOPE_INVALID`, and with the body written directly `_verify_product_grant` raises `Refused(AUTHORITY_CHANGED)` (policy falls back to OBSERVE_ONLY on `models`). **Root outside `WAIVER_ROOTS` (decision 12):** with `WAIVER_ROOTS = ()` and the same waived package, `validate_prepared_launch(pkg.product, REPO_ROOT, pkg.request)` still passes (verified from its staged copy), while `claim_prepared_launch(pkg.product, REPO_ROOT, pkg.request, worker_grant)` and `prepare_private_dispatch(pkg.product, REPO_ROOT, pkg.request, worker_grant)`, with the package's het worker grant id, raise `Refused("PRIVATE_PREPARED_AUTHORITY_CHANGED")` (`:828-834`) and write nothing.

**T24. #60 cohort, waived het grant — must run, not skip.** `case = create_case(waived=True)` (native cases need `FORGE_HET_NATIVE_REVIEW_FIXTURE`, **#60** `:44-47`); `args = case.detail, case.output, case.authority`:
- `case.authority.effective.auth_code == "AUTH_OK_OWNER_WAIVER"`; `cohort.enroll_cohort(*args) == {"status": "ENROLLED", "cohort": identity(case.manifest)}` (the het grant is staged in a `forge-preflight-authority-` dir and verified there).
- **Prefix removed.** With `WAIVER_STAGE_PREFIXES` monkeypatched to the two private-launch prefixes, a fresh `create_case(waived=True)` and `enroll_cohort` raises `Refused("PREFLIGHT_COHORT_AFO_POLICY_CHANGED")`: the staged `policy.load` runs before the staged `verify` and falls back to `OBSERVE_ONLY` (**#60** `lrtx/swe3_preflight_cohort.py:156-159`). This is the evidence for the prefix.
- **`.sig` replaced, fresh enroll.** On a fresh `create_case(waived=True)`, replace `<ref>.sig` (same name, mode `0o600`, one link) with a waiver body bound to another record: `enroll_cohort` raises `Refused("PREFLIGHT_COHORT_AFO_POLICY_CHANGED")` (staged `policy.load` refuses `AUTH_WAIVER_INVALID` first).
- **`.sig` replaced inside an open session.** Modelled on **#60** `tests/test_swe3_preflight_cohort.py:166-191`: enroll, then within `inspect_enrolled(*args, operations_lock_id=lock_id, expected_manifest_sha256=...)` replace the `.sig` bytes and call `verify()`: `Refused("PREFLIGHT_COHORT_AUTHORITY_CHANGED")` from `_AuthoritySession.verify_locked` (**#60** `:192-195`).

**T25. Historical grant files keep a real signer line (regression guard; code unchanged).** `_historical_grant_files` with the waived set passes with the fixture public-key line and raises `Refused(LAUNCH_AUTHORITY_UNVERIFIED)` with `signers = b"# waived\n"`. It documents the operator note of Q12; it tests no W0 change.

#### Bounds

- `verify` for a waived record: at most one `cpu.yaml` read (≤ 64 KiB, about 1 KiB today), one `.sig` read (≤ 4096 bytes, non-blocking), a few `stat`/`resolve` calls; no subprocess. A signed record costs one extra string comparison.
- `policy.load`: three dictionary reads more for a waived record.
- `waive` writes one temp file and one hard link; never overwrites or deletes the final name.

#### Draft check (not qualification)

Revision 2's C1 code was assembled into a scratch copy of `afo/authz.py` outside the repository and run against the reviewed checkout's modules (no repository write; the checkout stayed clean). With relative dates:
- T1 → `AUTH_OK_OWNER_WAIVER`; T2: mode `0o400`, `nlink 1`, directory holds only `.json` and `.sig`, replay returns the body digest; `WAIVE_TARGET_EXISTS` after an edit; `main waive` prints the refusal and returns 1;
- T3 models `codex-claude`, `deepseek-flash`, `made-up`, `local-rtx-v2-omniverse2-ornith-q38-mtp3`, `cloud-bridge-claude-author-claude-inspector` → `AUTH_WAIVER_SCOPE_INVALID` `models`; `maintenance_window_ref: null` → that rule; ids of 125/124 characters → refused/accepted;
- row 15 (revision-2 form): alias launch and alias submit → `AUTH_WAIVER_REQUEST_UNSCOPED`; alias recover → allowed. Revision 3 narrows the rule (decision 13); the narrowed rule was re-run in a second scratch copy: alias requests for recover, launch and no action → `AUTH_WAIVER_REQUEST_UNSCOPED` with `reason "model=<alias>"`; `cpu` recover, `{}` recover and `cpu` launch with `line_stack_restart` → `AUTH_OK_OWNER_WAIVER`;
- `CPU_PROFILE` missing → `models`;
- `.sig` directory → `AUTH_WAIVER_INVALID`, no exception; `.sig` FIFO → `AUTH_WAIVER_INVALID`, returned at once;
- T5 (d1) → `AUTH_WAIVER_ID_RESERVED`, (d2) → `AUTH_SIGNATURE_INVALID`;
- bases: outside root, symlink escaping a root, and `REPO_ROOT/config/...` refused; inside root and a symlink into a root accepted; staged `forge-private-launch-verification-` and `forge-preflight-authority-` (mode `0o700`) accepted; `forge-other-` and `forge-private-worker-history-` at `0o755` refused; a subdirectory of a staged dir refused; `waive` outside the roots refused with no `.sig` written.

C2–C7 and the tests were not run; `compute_profile`/`profile.load("cpu")` could not be imported on the drafting host (`httpx` missing), so T10's pin is checked only statically (the constant equals `lrtx/compute_profile.py:14-17`). None of this is qualification evidence.

#### Procedure

**P0. Pre-deploy read-only base check (decision 8; ADR decision 4 depends on it).** Before W0 is deployed to any unit, and again as part of qualification, run `tools/w0_auth_base_check.py` on Omniverse2 with the W0 commit's `authz`. It is read-only and scoped to Forge-C units only (never `x-verse_fabric`):
1. List `forge-c*` systemd user units (`systemctl --user list-units 'forge-c*' --all --plain --no-legend`). For each, read `systemctl --user show -p Environment -p EnvironmentFiles -p DropInPaths -p WorkingDirectory` and the files named there; collect `FORGE_AFO_AUTH_DIR`, `FORGE_AFO_ALLOWED_SIGNERS`, `FORGE_AFO_POLICY`, `FORGE_LINE_POLICY`, `FORGE_DATA_ROOT`, `FORGE_STATE_DIR`, `FORGE_REPO_ROOT` (unset `FORGE_AFO_AUTH_DIR` = that checkout's `config/factory/afo-authorizations`).
2. Collect explicit Line bases: every distinct `auth_base` in Line origins of each unit's `supervisor/line-queue.sqlite3` (opened `file:...?mode=ro`, `uri=True`) and the soak intake paths the units name.
3. For every base, print `path`, `realpath`, `authz.waiver_base_allowed(path)` and the unit.
4. Under each `FORGE_DATA_ROOT`, list sealed native receipts (`state/afo/qualification-manifests/**/authority.json`) and, for each, whether all grant approvers are equal (C6 would refuse a mixed historical set in the observer).

Pass: every base of a unit that runs production work (it holds or can open `/mnt/data/forge-c/line/gpu.lock`, or serves the codex-claude/cloud lines) gives `False`; any `True` is on a unit named in the evidence as an EXP-001/qualification unit; step 4 finds no mixed set. Any other result blocks deploy and is reported, not fixed in place. Output goes to `evidence/egm-hierarchical-mape-k/w0/p0-auth-bases.json`.

**P1. Combined checkout.** On the branch of #59 after it has absorbed `main` with #60:

```bash
git merge-base --is-ancestor df40ad20 HEAD && git merge-base --is-ancestor 5dab37889 HEAD
test -z "$(git status --porcelain)"
test -f config/factory/profiles/cpu.yaml && ! test -L config/factory/profiles/cpu.yaml
PYTHONPATH=factory/python "$py" -c 'import inspect; from forge_factory.afo import policy; assert "allowed_signers" in inspect.signature(policy.load).parameters'
```

These are the B3 dependencies: `cpu.yaml` (from #59) for the model rule, and #60's `policy.load(allowed_signers=)` for the private-launch and cohort callers. If either check fails, stop: W0 is not implemented on that base.

**P2. Tests**, on Omniverse2 with the C2a.3a environment (`specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md:349-358`), trial prefix `w0-`, plus `FORGE_HET_NATIVE_REVIEW_ARCHITECTURE`, `FORGE_HET_NATIVE_REVIEW_FIXTURE`, `FORGE_HET_NATIVE_FIXTURE` and `FORGE_DATA_ROOT` set to the pinned values of `het-worker-reservation.md:35` and `native-grouped-role-context.md:61`:

```bash
nice -n 15 taskset -c 20-23 "$py" -B -m pytest -q -rs \
  factory/python/tests/test_afo_owner_waiver.py factory/python/tests/test_native_experiment_owner_waiver.py \
  factory/python/tests/test_afo_m0_policy_authz.py factory/python/tests/test_afo_m7_readiness.py \
  factory/python/tests/test_onboarding_approval.py factory/python/tests/test_modelservice_external_mode.py \
  factory/python/tests/test_owner_profile_bootstrap.py factory/python/tests/test_owner_supervised_development.py \
  factory/python/tests/test_native_experiment_job_authority.py factory/python/tests/test_native_experiment_authority.py \
  factory/python/tests/test_native_experiment_manifest.py factory/python/tests/test_native_experiment_accounting.py \
  factory/python/tests/test_native_experiment_arm_requests.py factory/python/tests/test_afo_private_prepared_launch.py \
  factory/python/tests/test_afo_private_fabro_dispatch.py factory/python/tests/test_swe3_preflight_cohort.py \
  factory/python/tests/test_heterogeneous_preflight.py factory/python/tests/test_line_order_authorization_scope.py \
  factory/python/tests/test_line_recovery_binding.py factory/python/tests/test_line_recovery_control.py \
  factory/python/tests/test_line_recovery_coordination.py factory/python/tests/test_line_recovery_product_bridge.py \
  factory/python/tests/test_line_service_boot.py factory/python/tests/test_afo_m2_queue.py \
  factory/python/tests/test_afo_m4_recovery.py factory/python/tests/test_da014_overnight.py \
  factory/python/tests/test_da014_dispatch_faults.py factory/python/tests/test_da014_protocol_faults.py \
  factory/python/tests/test_da014_qualification_intake.py factory/python/tests/test_da014_qualification_reservations.py \
  factory/python/tests/test_da014_qualification_scope.py factory/python/tests/test_da014_qualification_state.py \
  factory/python/tests/test_da014_workflow_capacity.py factory/python/tests/test_da014_product_role_trial.py \
  factory/python/tests/test_grouped_native_admission.py factory/python/tests/test_line_conductor_m3.py \
  factory/python/tests/test_line_orphan_queue.py factory/python/tests/test_line_soak_intake.py \
  factory/python/tests/test_line_soak_mission_renewal.py factory/python/tests/test_line_soak_prerequisites.py \
  factory/python/tests/test_mission_capacity.py factory/python/tests/test_mission_deadline.py \
  factory/python/tests/test_verified_factory_cause_hold.py \
  --basetemp "$base/scratch/mode0700-tests/$trial" --junitxml "$base/evidence/remote-$trial.xml"
nice -n 15 taskset -c 20-23 "$py" -B tests/spec/validate_design.py
```

Then SDD-1 as in C2a.3a.

Pass criterion:
- zero failures, zero errors;
- **zero skips** in `test_afo_owner_waiver.py`, `test_native_experiment_owner_waiver.py` (T23, T24 included), `test_grouped_native_admission.py` and `test_modelservice_external_mode.py` (the last proves `lrtx/stack.py` is byte-identical); every other skip is listed with its reason (`-rs`) in the evidence;
- `git diff --stat <base>..HEAD` names only the files in "Files";
- `git diff <base>..HEAD -- config/` is empty;
- P0 passed.

Evidence in `evidence/egm-hierarchical-mape-k/w0/`: the junit file and skip list, the diff stat, P0 output, a transcript of T11's `waive`/`verify` on a fixture record (showing `AUTH_OK_OWNER_WAIVER` and the body bytes), the Stage 9 reports and the source review. A fresh, independent Goldfish source review of the exact commit follows. Stubs never establish model-bearing qualification.

#### Not established by this slice

- **Authenticity** of any waived record (trust assumption unchanged).
- **Real records.** None exists. M1 of the EXP-001 plan creates them with `authz waive` after qualification and P0; their AFO policy copies must have the four flags false and their data roots inside `WAIVER_ROOTS`.
- **Production auth bases** until P0 has run; ADR decision 4 is conditional on it.
- **Native product jobs under a waiver.** Refused by design (decision 13): the C2a.5a seal and C2a.5b observation of a waived set are not exercised (T19 shows the refusal); `product_role_trial.authorized` is reached only from those jobs.
- **Wording.** "Signed" in specs, docs and comments (for example `afo/conductor.py:112`) is not renamed; C2a.5b's "31 `ssh-keygen` calls" stays as specified for signed sets.
- **Report fields.** No `authority_basis` in the C2b and CRE reports (those slices do not exist); they derive it from `auth_code` or `authz.is_waived(record)`.
- **What W0 does not touch.** The CIA and reviewer agreement, any GPU canary, rollout or merge, and the quality gates.

#### Open questions for Stage 9

| Id | Question | Proposed answer |
| --- | --- | --- |
| Q1 | Environment opt-in gate? | No (S10) |
| Q2 | `line_stack_restart` allowed? | Yes, only it, bound to order and model (S6) |
| Q3 | Exclude `line_orphan_sweep`? | Yes |
| Q4 | `recover_workorder` without `order_id` stays allowed (S7) | Accept |
| Q5 | 14-day window enough? | Yes, records per arm / per repeat batch; raise only by revision before any record is written |
| Q6 | 64-order cap? | Yes |
| Q7 | Model guard | **Decided (decisions 1, 13)**: `scope.models` allowlist `cpu` + the two CPU role aliases, fail closed without `cpu.yaml`; a waived **request** may name only `"cpu"`, for every action. The aliases are shared with the GPU profile (S13) and stay in scope only for the seal's set equality. GPU arms need the owner's separate approval |
| Q8 | Why a new code instead of `AUTH_SIGNATURE_INVALID`? | A waiver is not a signature |
| Q9 | Frozen receipt fields named `signature` | Keep; markers 1–5 identify the basis |
| Q10 | Quote authenticity | **Closed: CONFIRMED** by the coordinator character for character against the owner's own message of 2026-12-19 |
| Q11 | `mission_admin.register` accepts a waived grant in scope | Accept (EXP-001 arm missions) |
| Q12 | `allowed-signers` stays populated? | Yes (T25) |
| Q13 | Production bases | **Decided (decisions 3, 8)**: positive allowlist + P0 |
| Q14 | Withdrawal | `revoked.txt` in each allowlisted base, then revert W0 |
| Q15 | Require `driver_classes`? | No. Het grants must carry `models: ["cpu"]` (the waiver requires non-empty models); the het request has no model, so the list is not compared (**#60** `lrtx/swe3_preflight_cohort.py:144-147`, `:160-161`) |
| Q16 | Does a waived Line grant open GitHub escalation issues? | **Decided (decision 10)**: no. C7 runs the `Escalator` with `dry_run=True` and `persist=None` under a waived grant; nothing is persisted, so a later signed grant raises the issue; the escalation shows only in the cycle's `actions`/status and in `placement.jsonl` (T16b) |
| Q17 | Force `engineering.allow_scoped_product_draft_rework` false? | **Decided (decision 11)**: yes, fourth `WAIVER_FALSE_FLAGS` entry (T13) |
| Q18 | The cohort stage prefix `forge-preflight-authority-` | **Accepted (decision 9)**; T24 shows it is needed |

#### Deferred items and where this slice resolves them

| Deferred item | Source | Resolution |
| --- | --- | --- |
| "No owner-waiver path in `afo/authz.py`" | EXP-001 plan §6 | C1 |
| Waiver records for R1/R2, M2–M4 and EXP-001 | EXP-001 plan §3 | Out of scope; M1 after qualification and P0; R1/R2 need GPU approval |
| `authority_basis` in the EXP-001/C2b report and CRE promotion evidence | EXP-001 plan §3 step 7 | Source now exists: `auth_code` in the `policy_evaluation` and `authority` logs (C3, C4) and `authz.is_waived` |
| "Leave `line_soak_snapshot.py:72-73` untouched" | EXP-001 plan §3 step 8 | Untouched |

#### Resolutions (rev 2)

**Readiness review (HOLD: B1, B2, M1–M3, Nits).**

| Finding | Resolution |
| --- | --- |
| B1 model denylist misses `codex-claude` and unknown strings | Decision 1: `WAIVABLE_MODELS` allowlist (`cpu` + the two CPU role aliases), `cpu_profile_present` fail-closed dependency; row 15 confines aliases to `recover_workorder` (revision 3, decision 13: no waived request may name an alias at all); T3 w–z, T8, T10, T15; caller audit rows for `cli`, `dispatch`, `scheduler`, `recovery`, `line_cloud` |
| B2 a waived PILOT unlocks mode-only gates | Decision 2: C3 `waiver_conflicts` → `OBSERVE_ONLY` `OWNER_WAIVER_FORBIDS:<flags>`; S14; mode-only gate audit table (every gate, incl. `maintainer.publish`); T13; waived fixtures set the planner off (S15) |
| M1 production-base denylist; explicit auth bases | Decision 3: positive `waiver_base_allowed` (two roots + three staged prefixes, resolved, `config/` belt); explicit bases listed in the caller audit; P0 reads unit environments and Line origins; T9, T16 |
| M2 fixed dates | All fixtures relative to `NOW`; `signed()` replaces the expired m0 record (T6, T8, T12, T14, T17, T18) |
| M3 inconsistent base / `allowed_signers=` | Landing base stated (decision 4); citation rules per file; `policy.py` cited only at #60 lines; P1 ancestry check; T23/T24 must not skip |
| Nit: T3 case o | `code in {AUTH_SCHEMA_INVALID, AUTH_WAIVER_SCOPE_INVALID}`, exempt from the CLI assertion |
| Nit: quote CONFIRMED | Owner decision paragraph, Q10, ADR status |
| Nit: T18–T24 unchecked; T20 reaches `:205` first | Renumbered T19–T25; T20(a) expects `:205`'s `AUTH:manifest:APPROVER`, (b)/(c) the new C6 details; still unchecked, stated in "Draft check" |
| Nit: require `scope.maintenance_window_ref` absent | Rule `maintenance_window_ref` (absent, not merely null); T3 aa |
| Nit/presentation: stale comment `conductor.py:112` | Noted in the mode-only audit and "Not established"; file kept byte-identical |
| Nit/presentation: `Effective`/`policy_evaluation` PILOT without a code | C3 `auth_code` field and log key; T12 |
| Presentation: receipt slots named `signature` | Unchanged (Q9); markers 1–5 |

**Codebase-details review (HOLD: B1–B3, M1–M7, Nits).**

| Finding | Resolution |
| --- | --- |
| B1 `_waiver_matches` directory/FIFO, fd leak | `O_NONBLOCK`, `fstat` + `S_ISREG` before any read, whole open/stat/read under `except OSError`, `finally: os.close`; T4 (i), (j); draft check confirmed |
| B2 fixed dates; T6 expired m0 record; T8 m0 actions | Relative dates; `signed()` helper with submit/launch/recover; T6, T8, T17 use it |
| B3 T22 needs #60; `policy.load(allowed_signers=)` only in #60 | Decision 4 landing base; P1; required env vars; T23 (old T22) and T24 must not skip |
| M1 mixed sets not truly refused | Decision 5: C6 role-trial and Line-policy approver checks; T20 (a)–(d); S9 corrected; P0 step 4 for historical receipts |
| M2 omitted callers | Caller audit adds `owner_profile_bootstrap` (C5), `line_cloud`, `dispatch` `:89`/`:112`/`:441`, `scheduler` `:89`/`:208`, `local_agent` `:70-76`, `operator_chat_runtime` `:62-65`, `private_prepared_launch` `:822-835`, `line_soak_prerequisites` `:300-306`, `mission_admin` `:25-41`/`:66-86`, #60 `swe3_preflight_selection` `:246-254`, `swe3_preflight_execution` `:286-290` |
| M3 `authority.decide` and `policy.load` hide the basis | Decision 6: C4 `Decision.auth_code` + log; C3 `Effective.auth_code` + log; T12, T14 |
| M4 denylist weaker than the ADR; no `cpu.yaml` in pr60; `FORGE_REPO_ROOT` moves roots | Allowlist (B1); `cpu.yaml` present on the landing base and fail-closed otherwise; `WAIVER_ROOTS` absolute, independent of `FORGE_REPO_ROOT`; `CPU_PROFILE` moving can only fail closed |
| M5 reuse `durable.immutable_bytes` | `waive` publishes through it (mode `0o400`, link, fsync); `IMMUTABLE_ARTIFACT_CHANGED` → `WAIVE_TARGET_EXISTS`; T2 |
| M6 T5(d) gives `AUTH_WAIVER_ID_RESERVED` | Split into (d1) `WAIVED-` id → `AUTH_WAIVER_ID_RESERVED`, (d2) plain id → `AUTH_SIGNATURE_INVALID`; draft check confirmed |
| M7 ADR decision 4 unverified | Decision 4 now conditional on P0 (read-only unit/base scan) as a pre-deploy and qualification step |
| Nit: S9 citation | `afo/native_experiment_authority.py:519-522` |
| Nit: S2 enumeration incomplete | Grep-based list of ten test files over both PRs; all in P2 |
| Nit: `qualification_intake` request is `{"model"}` only | Truth-table row and T8 use that shape (`:218-219`) |
| Nit: reason-table wording | Rewritten; new codes added |
| Nit: m0 fixture wraps `authz.verify` | `env` is W0's own fixture and does not reuse the m0 one |
| Nit: native fixture `prepare` `:63`, scope `:130-131` | Re-cited (`prepare` def `:63`, `raw.update` `:67`, trial ref `:77`, signing `:112-117`, dates `:127-128`, scope `:130-131`) |
| Nit: `waive` main `type=Path`; return digest/body | `type=Path`; `waive` returns `(path, body sha256)`; CLI prints `basis` and `waiver_sha256` |
| Nit: `lru_cache` never refreshes | Removed; `cpu.yaml` read per waived decision |
| Nit: het grants need non-empty models | Q15; #60 cohort fixture `models: ["cpu"]`; T1 het record, T24 |
| Nit: T20 expected exception shape | `Refused` with `code == UNSEALED`, `detail` asserted |
| Nit: T23 tests unchanged code | Kept as T25, labelled a regression guard for Q12 |
| Nit: `NAME` 128 + `.sig` | `WAIVER_ID_MAX = 124`; T3 ab and the 124 boundary |

#### Resolutions (rev 3)

**Readiness re-audit of revision 2 (HOLD: NB1, NM1).**

| Finding | Resolution |
| --- | --- |
| NB1 Q16/Q17 decided only in an appendix; body contradicted it (Files kept `line_orders.py` byte-identical, gate audit said issues are created, Q16, ADR; three flags in `WAIVER_FALSE_FLAGS`, T13, ADR decision 5) | Folded into the body: decisions 10–11; `line_orders.py` moved to Modify with **C7** (`dry_run=not acting or waived`, `persist=None`, literal `"AUTH_OK_OWNER_WAIVER"`, no import); gate-audit row, caller-audit row, Q16, Q17 rewritten; fourth flag in `WAIVER_FALSE_FLAGS`, C3 text, T13; **T16b** (ESCALATED plan and low disk: `gh` 0 calls, action in status and `placement.jsonl`, `escalations.jsonl` unchanged; a later signed grant raises the issue); ADR decisions 5 and the Line consequence updated. The revision-2 appendix is removed |
| NM1 the staged-prefix path trusts the source root; ADR:39 and audit row :561 false | Decision 12: `private_prepared_launch.py` unchanged; the real property stated after the C1 constants and in the two split audit rows (staged verification from any owner-uid `0o700` root; claim/reserve/dispatch re-load at the real root, `:828-831`, which must be in `WAIVER_ROOTS`); T23 asserts claim and dispatch refuse `PRIVATE_PREPARED_AUTHORITY_CHANGED` when `pkg.product` is outside `WAIVER_ROOTS`; ADR decision 4 corrected and given the P0 re-run sentence |

**Codebase re-audit of revision 2 (new Majors and Nits).**

| Finding | Resolution |
| --- | --- |
| N1 Q16 escalation reachable | Same as NB1: C7, T16b |
| N2 T24 expected codes not what #60 produces | Prefix removed → `PREFLIGHT_COHORT_AFO_POLICY_CHANGED` (staged `policy.load` first, `:156-159`); `.sig` replaced → `PREFLIGHT_COHORT_AFO_POLICY_CHANGED` on a fresh enroll and `PREFLIGHT_COHORT_AUTHORITY_CHANGED` through `verify_locked` in an open session (`:192-195`); both tested |
| N3 role aliases reach `recover_workorder` consumers | Decision 13: any waived request with a `model` other than `"cpu"` is refused (row 15, C1); aliases remain allowed in `scope.models`; consumers listed in the caller audit as refused (`request_admission.py:96-97`, `:255-258`; `product_job.py:532`; `native_experiment_adapter.py:204`; `line_recovery_product.py:396`, `:470-471`; `line_maintenance_coordinator.py:69`); T1, T3, T8, T10, T15 updated; T19 now expects the seal to refuse at `:199`; T20 re-based on a signed control; revision-2 T21 withdrawn; Q7 updated |
| Nit: `main` re-reads the record | `waive` returns `{waiver, authorization_id, record_sha256, waiver_sha256}`; `main` prints it plus `basis`; T2, T11 |
| Nit: role-trial id | `"WAIVED-AUTH-JOB-ROLE-" + role` (native fixture refactor) |
| Nit: T23 decode | `base64.b64decode(packed["files"]["signature"]["base64"])` |
| Nit: B3 dependency | P1 checks `cpu.yaml` and `policy.load(allowed_signers=)` on the combined base before anything is implemented |

#### Revision 3.1 notes: implementation deviations accepted at review (2026-12-20)

The independent review of `b59b7681..034d32ab` (verdict HOLD on proof, hardening and documentation; no authority-widening path found) accepted these deviations from the text above. Where they differ, these notes win.

| Item | Text above | Implemented (rev 3.1) | Why |
| --- | --- | --- | --- |
| T11 | `verify --action launch_workorder` returns 0 with `AUTH_OK_OWNER_WAIVER` | The CLI `verify` of an order-less mode check and of `recover_workorder` return 0 with `AUTH_OK_OWNER_WAIVER`; `verify --action launch_workorder` returns 1 with `AUTH_WAIVER_REQUEST_UNSCOPED` | The CLI passes no request, so there is no `order_id`; row 13 of the truth table refuses an order-bound action without one. The text contradicted its own truth table. |
| T23 | `validate_prepared_launch` passes with `WAIVER_ROOTS = ()`; `claim_prepared_launch` and `prepare_private_dispatch` raise `PRIVATE_PREPARED_AUTHORITY_CHANGED` end to end | **Parked intake:** the staged product check that `validate_prepared_launch` runs (`_product_window` over a `_Snapshot` of the real root) passes with `WAIVER_ROOTS = ()`. **Claim and dispatch:** both public calls are run with only `_prepared_launch_authority` (the parked-intake verifier) stubbed and the cohort join after `:834` replaced by a sentinel. Outside the roots both raise exactly `PRIVATE_PREPARED_AUTHORITY_CHANGED` from the real-root `policy.load` plus the `authorization_id == worker_grant` check (`_prepared_worker_authority`, `:828-834`), before the sentinel. Inside the roots (positive control) both pass `:834` and reach the sentinel with the waived PILOT policy (`AUTH_OK_OWNER_WAIVER`). | The fixture's order is prepared for the GPU profile, and a waiver forces the envelope's model profile to `cpu`, so the full intake chain refuses earlier with `PRIVATE_PREPARED_INPUT_CHANGED` (`_prepared_graph`). The earlier assertion `code.startswith("PRIVATE_PREPARED_")` matched that refusal whatever the roots were, so it proved nothing and is removed. **End-to-end claim/reserve/dispatch on a waived `cpu` order: NOT_RUN until EXP-001 builds one.** |
| P0 step 1 | `forge-c*` loaded units, `show` environment | All `forge*` units: loaded units (`list-units --all`) and unit files (`list-unit-files`, so unloaded and template units are included), read with `systemctl --user cat`; for loaded units also the resolved `Environment` | `forge-c*` misses the production line units (`forge-line-conductor-local`, `forge-supervisor`, `forge-owner-autodeploy`, the swe3 qualification units). |
| P0 steps 2–3 | `FORGE_AFO_AUTH_DIR` and Line-queue `auth_base` | Also every absolute path a unit names (path-valued `FORGE_*` keys, `Exec*=` path words, `WorkingDirectory=`), the `auth_base`/`line_origin` values in JSON files a unit names (soak intake descriptors), and whether a unit's text names a waiver root. Each base is reported as allowed, or as "would be allowed once created" (missing but lexically below a root); both fail. The Line queue is opened `mode=ro&immutable=1`. | Review item 3: the tool must prove, not assume, that no production unit reaches a root. |
| Root rule (new) | Roots accepted by path | `waiver_base_allowed` accepts a root only while it exists and resolves to a directory owned by the current uid with no `0o077` bits (`authz.waiver_root_private`); P0 reports each root's existence, owner and mode and fails on a missing or non-private root. Both roots exist as `0700` directories owned by the Forge-C account. | The check stops a root created first by another account and a loose root. **It does not stop a swap during a verification:** `/mnt/data` is group-writable (`route25`) without the sticky bit, so a group member can exchange our root for a directory of their own between the root `stat` and the by-path reads of the record and `.sig` (re-review: 239/3000 `AUTH_OK_OWNER_WAIVER` with `renameat2(RENAME_EXCHANGE)`). The residual risk is no larger than what the same swap gives over every `/mnt/data/forge-c*` tree, production included, and the waiver limits still bound a forged record. The fix is host-level and an owner decision (`chmod +t /mnt/data` by its owner or an admin, or roots on a fully owned path); fd-pinned `openat` reads are optional hardening to do together with it. P0 warns on a non-sticky root parent. |
| Fixtures | — | The cohort fixture leaves the waived `.sig` at `0o400`, as `authz waive` publishes it; only `_replace_sig` makes it writable | Review nit: the enrolment case must see the production mode. |
