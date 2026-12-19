# ADR-DA-028: Owner signature waiver for EXP-001 grant records

- **Status:** accepted, revision 3 (FINAL under EGM), with the revision-4 delta of the EXP-001 request-replay contract (section 6: the `cpu_request_replay` action). Implemented on the PR #59 branch after it absorbed `main` containing PR #60 (combined checkout). The owner's quote is **CONFIRMED**: the coordinator checked it character for character against the owner's own message of 2026-12-19. Decision 4 becomes effective only after the P0 pre-deploy check passes; qualification evidence is in `evidence/egm-hierarchical-mape-k/w0/`.
- **Date:** 2026-12-19
- **Decided by:** the owner (the waiver itself); the coordinator, holding delegated owner authority, for the limits in decisions 2–9 (2026-12-19; revision 3 decisions on the re-audits the same day).
- **Context documents:** `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/owner-signature-waiver.md` (W0 contract), `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md` (C2a), `specs/005-autonomous-factory-operations/contracts/authorization.schema.json`, `factory/python/forge_factory/afo/authz.py`, `factory/python/forge_factory/afo/policy.py`, `factory/python/forge_factory/onboarding/approval.py`

## Context

**Signed grants today.** AFO-T006 made every PILOT/ACTIVE authority an owner-signed record: a detached `ssh-keygen -Y sign` signature, checked in `afo/authz.py:57-62` and `:82-83` against the owner's public key. The hierarchical MAPE-K and EXP-001 designs require signed records for the AFO and Line grants, the control grant, the manifest grant, the role trials and the Line policy grant. An agent never holds the owner's key, so every one of them waits for the owner.

**Owner (2026-12-19, about 09:55Z, verbatim, confirmed):** "Forget about signatures, I never requested that, move on from now on without it".

**What the owner did not waive.**
- The CIA and the reviewer agreement must still come from real reviewer runs.
- A GPU canary, a rollout and each merge still need separate owner approval.
- The quality gates stay.

**What revision 1 got wrong** (Stage 9, 2026-12-19). A denylist of profile ids missed `codex-claude` and unknown model strings, which the factory routes to Codex/Claude over ACP or to the cloud gateway. A waived PILOT policy would have opened code gated only by mode and a policy flag: the recovery planner, the factory maintainer and its draft-PR publication. The production-base rule was a denylist. Mixed signed/waived sets were not fully refused. Decision logs recorded `ALLOWED` without saying a waiver was behind it.

**Precedent.** On 2026-11-11 the owner waived the onboarding sign-off in similar words; `onboarding/approval.py:115-134` records it as a constant with the verbatim words and a principal (`OWNER_WAIVER_2026-11-11`) that is not a key, and every other package check still applies.

## Decisions

1. **A waiver is recorded, never forged.** A record stands for the owner's waiver when its `approver` is `OWNER_WAIVER_2026-12-19`. Its `<id>.sig` holds a canonical JSON body (schema `forge-c/afo-owner-waiver/1`) with the owner's quote, the record id and `sha256` of the record's message. No code writes SSH signature bytes for the owner or calls `ssh-keygen` for such a record. `sign` stays owner-only.

2. **One choke point, with request rules.** The change is in `afo/authz.py` `verify`. For a waived record the signature step is replaced by an allowlisted base, the record limits and the body binding; schema, revocation, time, policy, mode, action and scope checks run unchanged and in order. Three request rules follow: an order-creating action must name its order; a service action must be in the record's list and name its order and model; and a request may name **no model but `cpu`**, for any action, `recover_workorder` included. EXP-001 arms run without the recovery permit (C2a.7 Q12), so no EXP-001 step needs a role-alias request; native product jobs and their seal are refused under a waiver.

3. **What a waived record may authorize (record limits).**
   - **Mode:** PILOT only. **Orders:** 1 to 64 enumerated ids. **Validity:** at most 14 days, timezone-aware.
   - **Actions:** only `submit_workorder`, `launch_workorder`, `recover_workorder`, `het_preflight_check` and, since W0 revision 4, `cpu_request_replay`: the EXP-001 request-replay driver's per-send check (EXP-001 contract revision 3, section 6, decision EXP-D12). It creates no order; its `order_id` is the replay id, and it is order-bound like the order-creating actions.
   - **Service actions:** only `line_stack_restart`. **No `maintenance_window_ref`.**
   - **Models — an allowlist for `scope.models`:** `cpu`, `hf.co/ornith-ai/Ornith-1.5-35B-A3B-GGUF:Q8_0` and `qwen3.8:27b-q8_0` (the CPU role aliases, pinned by a test to `lrtx/compute_profile.py` `REFERENCE_MODELS`; they may appear in scope only because the native seal compares the scope set with `{cpu, *role models}`). The allowlist holds only while `config/factory/profiles/cpu.yaml` is a regular file describing CPU workers; if it is missing or changed, no model is waivable (fail closed). Every other string is refused, including `codex-claude`, `deepseek-*`, unknown names, `local-rtx-*` and `cloud-bridge-*`.
   - **Runbooks:** none, or `line-recovery-014`, `sha256`, `qualification-product-014`, `het-preflight` or `private-fabro`, each with a 64-hex digest.
   - **Evidence reference:** `approval_evidence_ref` names this ADR; the id starts with `WAIVED-` and is at most 124 characters.

   A waiver therefore never authorizes `operate_service` (GPU canary, rollouts), CRE actions, capacity amendments, deadline extensions, older qualification campaigns, cross-revision factory changes, GPU or cloud work, merges, signing or promotion.

4. **Where a waiver can be read (positive rule).** A waived record is accepted only from a base that, after resolving symlinks, lies below `/mnt/data/forge-c-cpu-qualification` or `/mnt/data/forge-c-egm-qualification-20261218` and not inside the checkout's `config/`; or from a private staged directory directly in the temp dir, owned by the user, mode `0o700`, named with one of the staging prefixes of the private prepared launch (`forge-private-launch-verification-`, `forge-private-worker-history-`) or of the #60 preflight cohort (`forge-preflight-authority-`, accepted by the coordinator). Everything else is refused, including the shipped `config/factory/afo-authorizations`, any `FORGE_AFO_AUTH_DIR` outside the roots and any explicit Line or soak `auth_base` outside them. **What the staged rule means for the private launch:** it is name-based, so parked intake (submit, validate, historical replay) is verified from a staged copy of **any** owner-uid `0o700` private root, inside the roots or not; claim, reserve and dispatch re-load the policy at the real root, which must lie below the roots, so nothing is claimed, reserved or dispatched from a root outside them. `private_prepared_launch.py` is unchanged. **Production lanes are unchanged only if every production auth base lies outside the allowlist.** That is not assumed: a read-only pre-deploy check (P0) lists every Forge-C unit's auth bases, Line origin bases and sealed native receipts on Omniverse2 and blocks deploy unless every production base is refused. Because the staged-prefix rule is name-based, P0 must be re-run before any new Line-origin or soak `auth_base` is introduced.

5. **No mode-only authority under a waiver.** `policy.load` gives a waived PILOT only if `engineering.enable_recovery_planner`, `maintenance.enable_factory_maintainer`, `maintenance.allow_proposal_pr` and `engineering.allow_scoped_product_draft_rework` are all false and `notifications` holds no adapter key; otherwise it returns `OBSERVE_ONLY` with the issue `MODE_PILOT_NOT_AUTHORIZED:OWNER_WAIVER_FORBIDS:<flags>`. Under a waiver the conductor runs no planner, no maintainer, no proposal publication and no scoped draft rework; its remaining PILOT work passes a per-order grant or is local only. EXP-001 needs none of them. **The Line sends nothing outward under a waiver either:** with a waived Line grant the Escalator runs as a dry run that persists nothing, so no GitHub issue is opened and nothing is written to `escalations.jsonl`; the escalation is visible only in the cycle's actions/status and in `placement.jsonl`, and a later signed grant still raises the issue.

6. **Mixed sets are refused.** All grants of one native arm have one approver: the manifest already must match the control grant, and every role-trial grant and the Line policy grant must now match it too. A private product grant must match its envelope's `approved_by`. A set is all signed or all waived.

7. **Always visible as a waiver.** Five markers, with no schema change: the `WAIVED-` id (a signed record may not use the prefix); the waiver approver and this ADR as evidence reference; the self-describing `.sig` body; the decision code `AUTH_OK_OWNER_WAIVER`, never `AUTH_OK`, carried as `auth_code` in `policy.load`'s effective policy and `policy_evaluation` log and in `authority.decide`'s decision and `authority` log; and `readiness` never counting a waiver as a "signed PILOT authorization". Existing receipt fields named `signature` keep their names.

8. **The production GPU-lock path never acts on a waiver.** `owner_profile_bootstrap`, which acts under `/mnt/data/forge-c/line/gpu.lock`, refuses any launch decision whose `auth_code` is `AUTH_OK_OWNER_WAIVER`, in addition to decision 3 refusing its GPU profile.

9. **An agent may write a waiver; it cannot widen one.** `python -m forge_factory.afo.authz waive <record.json>` applies the same base and record checks as `verify`, publishes `<id>.sig` once through `durable.immutable_bytes` (temp file, fsync, hard link, mode `0o400`), is idempotent for an identical body, and never overwrites or deletes a file.

10. **No process-level switch.** Grants are verified in Fabro node processes behind environment allowlists, and `lrtx/stack.py`, one of those allowlists, is a pinned source of the owner-signed transport proof. Containment rests on decisions 3–8.

11. **Landing and qualification.** W0 lands on PR #59 after #59 has absorbed `main` containing PR #60, and is qualified on that combined checkout with no skipped waiver test (the private-launch and preflight-cohort cases included).

12. **Withdrawal.** The owner can withdraw the waiver at once by listing every `WAIVED-` id in `revoked.txt` of each allowlisted base (revocation needs no new waiver); W0 is then reverted in a reviewed change.

## Consequences

- **EXP-001 can proceed without owner signatures** for its private CPU arms, managed preflight and private prepared launch, inside decisions 3–6, once W0 is qualified and P0 has passed. Its AFO policy copies must switch the recovery planner off.
- **Not authentication.** A waiver proves no identity; any process that can write an allowlisted base can write one (the C2a trust assumption: owner-uid private root, cooperating writers). Integrity comes from the body binding, scope from the limits, reach from the base rule and visibility from the markers.
- **The signed path is unchanged** except that a signed record may not use a `WAIVED-` id and that decision records gain an `auth_code` field.
- **The role-model aliases are shared with the GPU profile.** They may appear only in a waived record's `scope.models`; no waived request may name them, for any action. Native product jobs (the recovery-permit path) therefore cannot run under a waiver, and an order with an alias as its model profile can never be submitted, launched or recovered under one.
- **Line escalations stay local under a waiver.** A waived Line grant makes the Line acting, but its "needs you" escalations are dry runs: no GitHub issue, no `escalations.jsonl` record; they show in the cycle's actions/status and in `placement.jsonl`. The owner sees them on the floor, not on GitHub, until a signed grant is in force, which then raises the issue once.
- **GPU work needs a separate decision.** GPU arms and any GPU canary need the owner's separate approval; given in words, that becomes its own reviewed waiver constant and never widens this one.
- **Operator note.** Each allowlisted authorization directory keeps a copy of `config/factory/afo-allowed-signers` with its public key line, because existing structural checks require at least one valid signer line.
- **Limits.** The 14-day window and 64-order cap mean grants per arm or per repeat batch; a longer window needs a contract revision before any record is written. A new storage root for waived records needs a revision of decision 4.
