# EXP-001 request replay: contract copy and EXP-D28

This file is the in-repository copy of the FINAL EXP-001 contract (revision 3, sha256
`465936b04fb065a24324b354e8df9aeaaf263e6275b34691d7aaf340600ee6ca`), followed by EXP-D28, the coordinator's revision-source decision of
2026-12-20 that supersedes the contract wherever they differ (EXP-D22's `LINE_REPO` and the `factory_revision`
field). The contract's `W0` path names a working copy; the in-repository W0 contract is
`owner-signature-waiver.md`. Code: `factory/python/forge_factory/afo/exp001_replay.py` and `exp001_replay_launcher.py`; tests:
`factory/python/tests/test_exp001_replay_*.py`. The dated successor pacing amendment at the end of this file supersedes the original §5.6 successor collection rule. The current qualification record is in `evidence/egm-hierarchical-mape-k/exp001-replay/successor-latency-and-m0-recovery.md`.

---

## EXP-001: replay of real SWE.3 Author requests on the CPU lane (design, revision 3, FINAL)

**Status.** Read-only design, **revision 3, FINAL** (2026-12-19). It has no open question. Nothing was implemented, no model was called, and no production unit was touched.

**What changed.** Revision 2 resolved the HOLD reviews of revision 1 (`rev1-readiness.md`, `rev1-codebase.md`), mapped in **Resolutions (rev 2)**. Revision 3 resolves the HOLD re-audits of revision 2 (`rev2-readiness.md`: 6 Majors, 8 Nits; `rev2-codebase.md`: 3 Blockers, 1 Major, 8 Nits), mapped in **Resolutions (rev 3)** at the end. The coordinator's decisions, made under delegated owner authority, are recorded as **EXP-D1 to EXP-D27**, **EXP-D3a**, **EXP-D6a** and **EXP-D-alias**.

**Feasibility on today's data (E16, E17).** r23 and r24 were prepared before `swe3_order` recorded `factory_revision` in the workspace manifest, and the production line runs from a non-git source export. Under EXP-D22 an r23/r24 item has no Rp candidate, so M0 is expected to mark every r23/r24 item `BUNDLE_UNREBUILDABLE` and EXP-001 to end as `NOT_FEASIBLE_ON_REPLAY` (EXP-D17). The contract is unchanged by this: it applies as written to any order whose manifest records `factory_revision`.

**The owner's intent.** The CPU lane tests improvement candidates in parallel with the production GPU and never produces workproducts. EXP-001 compares the current Author instruction with one concise, generic, wording-only variant. Both arms get the same inputs, are judged against the same acceptance rule, and are fully accounted.

**How code and paths are cited.**
- A bare `file:line` is relative to `factory/python/forge_factory/` at the #59 head `df40ad20`, as read in the local `egm-c2a3-review` checkout.
- `W0` means `/tmp/claude-1000/s/777285298532/scratchpad/w0/contract-rev3.md`.
- Host paths are absolute paths on Omniverse2, read on 2026-12-19 with read-only commands.
- `P` = `/mnt/data/forge-c/swe1-fabro-20261031/lrtx/state`.
- `ROOT` = `/mnt/data/forge-c-egm-qualification-20261218/exp001-replay`, the replay root. It is private (mode 0700, owner uid) and is not created yet.
- `LINE_REPO` = `/mnt/data/forge-c-egm-qualification-20261218/repo`, the forge-c git repository on Omniverse2 that holds the #59/#60 branches (host-observed 2026-12-19 as the common git dir of the qualification worktrees; host-verified again at M0, EXP-D22).

### Decisions of record (coordinator, under delegated owner authority, 2026-12-19)

| Id | Decision | Where it is used |
| --- | --- | --- |
| EXP-D1 | A new launcher module brings up a CPU managed instance rooted at `ROOT`. It reuses `provider_process.capture`, `stack._in_ns(..., serving=)`, `stack._save_services` and `durable.immutable_json`. `stack.py` stays byte-identical, and neither Fabro nor `compute_service` is started. The runtime record is copied into `ROOT/run/`. After a retirement the restart gets a new lifetime with new worker receipts, and the change of `provider_instance_sha256` is recorded in the ledger. A send that ends UNKNOWN may be resent at most once, on the new lifetime. A second UNKNOWN makes that arm UNSCORED. The requests use no tools and have no side effects. | §5.1, §5.4 |
| EXP-D2 | The production gateway is not refactored. The replay sender composes the same primitives in the gateway's order. A parity test compares it with `durable_admitted`. Requests stay `stream: false` and are bounded by the job deadline only. `total_ms` is recorded. There are no first-byte or prefill/decode claims. | §5.2, §8 |
| EXP-D3 | The Inspector score is one pinned call: the first batch of `inspect` for the item, with `first=1` and 12 checks, built through the real packet path, with lessons off and workspace writes inside `ROOT`. There are no targeted reviews, no `recover_checks` and no partitioning. H9 targets the first-visit, first-batch production capture of `inspect-<spec>-1`. An item is accepted only if every check passes. A verify failure, no rendered row, or a request that does not fit gives accepted=false, each with its own code. A transport failure gives UNSCORED. The score is a screen, not production-equivalent inspection. **Rev 2 deviation, see EXP-D3a.** | §3 |
| EXP-D3a | **Confirmed by the coordinator (2026-12-19).** The pinned call uses the order's own `guided` value, not `guided=False`. r23 and r24 carry `acceptance_evidence_version: 1` (`lrtx/swe3_order.py:310`). Both production call sites therefore inspect with `guided=True` (`lrtx/swe3_review.py:1411-1413`, `lrtx/swe3_phase.py:654-656`). An unguided rebuild could never byte-match the H9 target. With guided=True the replay still sends exactly one request: the guided `receipt_only` probes are local receipt lookups that send nothing and return `None` in an empty run directory (`lrtx/swe3_review.py:497-533`). | §3 |
| EXP-D4 | Q1 is decided. The replay profile uses one global `context_tokens: 32768`, with no schema change. This is a CRE CHANGE to a replay-only profile copy and never to the production `cpu.yaml`. The memory impact is stated. Eligibility is measured at M0 with native `measure` + `check_measurement` on a running worker, using ≤. The `INSPECTOR_NOT_RUN` fallback is removed. | §1, §5.3, §5.5 |
| EXP-D5 | The CPU drops `extra_output_tokens`, and rev 1's 6,000 text was wrong. The replay sets `max_tokens = min(32768 − measured input, pre-registered cap)`, identically in both arms, and records it in `transformed_sha256`. `prepare_body` caps thinking at `max_tokens // 2`. M0 measures the answer-only lengths of the GPU replies. Stage A stop rule: if more than 20% of control replies are truncated, the result is INCONCLUSIVE(TRUNCATION). E-T uses every pair in which both Author replies completed, and truncated pairs are reported separately. The GPU transform is reconstructed and recorded for each order. | §2, §7 |
| EXP-D6 | The primary endpoint is the mean paired log token ratio with a t interval. Power is recomputed and confirmed by simulation in Stage A. Acceptance non-inferiority uses a Newcombe paired interval with a 10-point margin, and the case m = 0 is defined. Precedence is INCONCLUSIVE, then WORSE, then BETTER. McNemar is two-sided, and "no acceptance gain" is defined. The margin is amended by EXP-D6a. | §7 |
| EXP-D6a | The non-inferiority margin is **15 points** (δ_NI = 0.15), not 10. Rationale: acceptance on the CPU is a screen; quality is confirmed by the owner-confirmed GPU canary under production gates (feature 026, FR-027); and with 24 or 32 pairs a 10-point margin cannot be reached. The attainable lower bounds with all pairs concordant at rate 1 are −0.138 at n = 24 and −0.107 at n = 32, and both pass −0.15. The "variant accepts significantly more" branch (B2) is kept. | §7 |
| EXP-D7 | Sampling eligibility is based on content. `result` must be VALID or REVISE. Of duplicate captures the earliest by `at` is kept. The population cutoff T0 is defined. Allocation is largest remainder with at least one item per stratum. The 24-item set is nested in the 32-item set. The Stage A set is disjoint from both. The nonce is derived from the frozen population digest, and every byte encoding is explicit. | §1 |
| EXP-D8 | The variant is a candidate commit Rv = Rp plus a patch that changes only the instruction assignment. It is verified with `verify_treatment`/`_assignment`, with equal prefix, suffix and AST. I_c and I_v are rendered by evaluating each assignment node. The variant text is an appendix, sealed by hash before the sample is drawn. The span is anchored at the start of the instruction and given as serialized-body byte offsets for each arm. | §2, Appendix A |
| EXP-D9 | The byte-exactness guarantee is "the production client body minus `forge_execution`". The real rebuild check runs the bundle loaders and a recording runner over `spec_operation` at Rp. G is calibrated at M0 on every eligible captured reply. `transformed_sha256 = durable.digest(transformed)`. | §2, §3 |
| EXP-D10 | The ledger has one immutable file per state change. Resume rules are defined. The ledger fields map one by one onto `_validate_ledger`, and the rows map onto `_role_totals`. Only `_combine`'s outcome order is reused. | §4 |
| EXP-D11 | The replay runs in its own user slice through `systemd-run --user`, with explicit MemoryHigh and MemoryMax; CPU confinement as amended by EXP-D21 (affinity, not `AllowedCPUs`). It requires the CPU qualification and preflight services to be inactive. The arm order within a pair is seeded. The prompt cache is off. Author and Inspector never overlap. The pause rule uses per-role, per-task production baselines. The existing bwrap and `CUDA_VISIBLE_DEVICES=-1` are reused. | §5.5, §5.6 |
| EXP-D12 | W0 revision 4 is a delta re-reviewed on its own. The call sequence before each send is `policy.load`, then PILOT and `AUTH_OK_OWNER_WAIVER`, then `authz.verify`. The grant is written only at procedure step 4. The waived record's fields are listed. | §6 |
| EXP-D15 | Q9 is confirmed. JUSTIFIED counts as a pass, as in production's hold rule (`lrtx/swe3_disposition.py:346-355`). A truncated Inspector reply is UNSCORED (`INSPECTOR_TRUNCATED`). It counts toward the >20% unscored INCONCLUSIVE rule, and truncation is reported separately per arm. | §3, §7 |
| EXP-D16 | Pre-registered parameters, accepted as proposed: Author cap `C_A = max(24576, 2 × p95(answer_only))`; Inspector cap `C_I = 16384`; CPU set 4-23 (applied by EXP-D21, not `AllowedCPUs`); `MemoryHigh=84G` / `MemoryMax=92G`; at most 8 lifetimes per stage. They are sealed with the sample and cannot change after the seal. | §2, §4, §5.5 |
| EXP-D17 | Q10: the seal is refused when fewer than 24 items are eligible for B24. EXP-001 is then reported as **`NOT_FEASIBLE_ON_REPLAY`**, with the population counts by exclusion code, the eligible count and the counts per stratum. No replay request is sent. | §1, §7 |
| EXP-D18 | **Wall-clock deadline.** `managed_compute.job_deadline_s: 10800` is a third key in the replay profile copy (pre-registered). M0 confirms that the estimated p90 Inspector wall time × 1.25 is below it; otherwise the seal is refused with `DEADLINE_INSUFFICIENT`. The sender's client is `httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(job_deadline_s, connect=10))`. EXP-D4's key list and `CHANGE-EXP001-REPLAY-PROFILE` are updated. | §5.2, §5.3, §1 |
| EXP-D19 | **Workspace stub.** The stub manifest is a copy of the production order workspace's `.forge-run/manifest.json`, with `evaluation_holdout: true` added and `recovery_plan` removed. `safety_scope.json` and the demonstration inputs are copied where present. `ROOT/rp-state/lrtx/capabilities/` is seeded with the production capability records. Source paths and SHA-256 are recorded at M0. One known capture must pass R1 before the seal: a fixture test and a live pre-seal check. | §2 R1 |
| EXP-D20 | **Interpreter.** No `-I`. Driver: `python -s -B -X pycache_prefix=<absolute empty directory outside the tree> -m forge_factory.afo.exp001_replay` with `PYTHONPATH=ROOT/code/factory/python`. Rp harness: the same, with the clone's path. Each venv path is named; the interpreter SHA-256 and a frozen package list are recorded; a venv with `forge_factory` installed is refused. A launcher integration test runs `_checkout` inside the driver. The Rp `_checkout` replica exists because older Rp revisions may lack `_checkout`. | §5.1, §9 |
| EXP-D21 | **CPU confinement.** The host's user manager delegates only `memory` and `pids` (feature 026 research), so `AllowedCPUs`, `CPUWeight` and `IOWeight` have no effect and are not used. The launcher runs under `taskset -c 4-23` and `ionice -c3`; the workers inherit both. A start guard reads `Cpus_allowed_list` in `/proc/<pid>/status` for every worker process and refuses unless it is exactly `4-23`: **this guard is the authoritative mechanism**. `MemoryHigh`/`MemoryMax` stay (memory is delegated). The `ComputeSettings` CPU masks are not used (OpenMP builds may ignore them, phase 1). | §5.5 |
| EXP-D22 | **Rp candidates.** Exactly one candidate per order: the order manifest's recorded `factory_revision.commit`, with its `tree_sha256`/`_export_sha` identity. It is cloned from `LINE_REPO` (host-verified at M0). No deploy records are used. Any shortfall falls under EXP-D17. | §2 |
| EXP-D23 | **Allocation under shortage.** The order is B24, then A6 (minimum 4 items), then the B32 extras. If A6 has fewer than 4 items: rule 1(c) and the extension rule are skipped (n = 24), TRUNCATION is applied in Stage B only, and the manifest records `STAGE_A_REDUCED`. Truncated A/A pairs are defined. | §1, §7 |
| EXP-D24 | **Scoring codes.** The Inspector request fits only if `32768 − input − 16 ≥ 6500`; otherwise `INSPECTOR_CONTEXT_DOES_NOT_FIT` (accepted=false). `RECONSTRUCTION_FAILED` is a send-time transformed digest that differs from the sealed M0 value. | §3, §4 |
| EXP-D25 | **`.REFUSED` records** have their own small schema check; `_validate_ledger` is applied only to RESERVED, SENT, QUIESCENT and UNKNOWN records. | §4 |
| EXP-D26 | **All nits of both re-audits** are fixed: citation drift, nine sender steps, the gateway order, `visit`, `note_transport_failure`, captured `temperature`/`schema_mode`, `holder_identity`, `C_floor_input`, `policy.load(path, auth_base=…)`, `durable.canonical`, the H9 `SOURCE E0k` locator, the bounded reader in §8. | throughout |
| EXP-D27 | **Rev 3 is FINAL**: no open question remains. The open-question table is closed. | — |
| EXP-D-alias | The authority request names `"cpu"`. The role alias inside the captured body is a transport field, resolved by the private CPU workers (`lrtx/compute_workers.py:167-168`). It is never an authority request, so W0 decision 13 is not engaged. | §6 |
| EXP-D13 | There is a Files table. The work lands on #59 after #59 absorbs #60. It reuses the in-tree `private_prepared_launch._checkout`/`_Snapshot`, `factory_revision`, `tree_sha256` and `_export_sha`. No C2a.7 helper is used, and the C2a.7 commits stay unmerged on their branch. §9 states which code runs from which tree. | §9, §10 |
| EXP-D14 | All nits are fixed: citations, H3, the R tolerance, `save_note` vs mode, and the MTP 0 vs 3 note. | throughout |

### Source and data discoveries (revised)

| Id | Finding | Evidence |
| --- | --- | --- |
| E1 | The instruction under test is `proposal_instructions` in `spec_operation` (`lrtx/swe3_design.py:3657-3667`). Its only interpolations are `{op}` and `+ EARS_FORMAT` (`:162`). It drives the Author task `propose-uspec-<op>` (`:3674`, `:3680`). `_assignment` (`afo/native_experiment_manifest.py:170-193`) and `verify_treatment` (`:202-240`) already isolate and compare this one assignment. | code |
| E2 | The Author packet has `sources_first=False` (`lrtx/swe3_tasks.py:273`). The user content is `"TASK SWE.3 / propose-uspec-<op>:\n" + instructions`, then `"\n\nCRITERIA (all must hold):\n…"` when there are criteria, otherwise `"\n\nSOURCE …"` (`lrtx/structured.py:376-385`, `:400`). | code |
| E3 | `structured.call` serializes the wire body with `json.dumps(body)` (`lrtx/structured.py:584`). It appends `forge_execution` only when a durable binding exists (`:571-580`). `_capture` (`:471-508`) stores the body without `forge_execution`, after `redact_obj`, written with `ensure_ascii=False`. A failure to capture is swallowed (`:507-508`). Capture is ON (`P/model-exchanges/capture.json`). r23+r24 have 954 Author and 1,575 Inspector captures. | code, host |
| E4 | Every visit note's `packet` equals a capture's `input_hash`: r23 396/396, r24 2132/2132. Five hashes were captured twice. `input_hash` is the packet identity (`lrtx/structured.py:312`). It binds the GPU reasoning effort and `extra_output_tokens` (`:79-118`, `:258-260`). | host, code |
| E5 | Production sends `stream=False` (`lrtx/swe3_tasks.py:431`), so `stream_options` is removed (`lrtx/structured.py:567-569`). On the CPU path a non-streaming request is bounded only by `job_deadline_s` (`llm_gateway.py:725`). The first-token and idle deadlines act only in `stream_lines` (`lrtx/compute_workers.py:366-383`). | code |
| E6 | The `propose-uspec` population is 141 Author captures. Counts are from GPU `usage`, not native measurement: prompt median 6,765 / p90 11,495 / max 21,559; completion median 14,815 / p90 21,910 (thinking included); GPU wall median 106 s. r24 first visits: 136 VALID, 1 REVISE. | host |
| E7 | `inspect-*` captures (1,237): prompt median 17,357 / p90 22,542 / max 87,016; completion median 5,971 / p90 8,456; production reserve 6,500 (`lrtx/swe3_review.py:494`). | host |
| E8 | The CPU profile strips `extra_output_tokens` (`lrtx/compute_profile.py:146-152`). On CPU the Author output cap is the body's `max_tokens`, with thinking capped at `max_tokens // 2` (`lrtx/compute_workers.py:166-178`). The Ornith GPU profile adds +131,072 for Ornith and +32,768 for Qwen, with effort `medium` and no `role_efforts` (`config/factory/profiles/local-rtx-v2-omniverse2-ornith-q38-mtp3.yaml:126-132`). **Correction (rev 3):** the r23/r24 orders use `local_profile` `local-rtx-v2-omniverse2-tim-swe2-qwen-mtp3-20261210` (E16), which is not in the #59 tree. R7 therefore reads the reasoning policy (`extra_output_tokens`, `effort`, `role_efforts`) from the order's own profile at Rp and records it; no figure from the Ornith profile is used. | code, host |
| E9 | `context_tokens` is one value for the whole profile (`ComputeSettings`, `le=32768`, `lrtx/compute_profile.py:43`). It is passed as `-c` to both workers (`:163`). Every CPU worker command carries `--device none -ngl 0 --no-kv-offload` (`:177-178`). Workers run under bwrap with `CUDA_VISIBLE_DEVICES=-1` and `NVIDIA_VISIBLE_DEVICES=void` (`lrtx/compute_workers.py:220-227`). | code |
| E10 | `ComputeWorkers` works only inside a managed private CPU instance. Requirements: `_require_instance` (`:129-147`); `current_instance` (`afo/provider_recovery.py:16-25`); `stack.serving_instance` (`lrtx/stack.py:695-719`); `running()` can be entered once (`:386-388`); any `finished(False)` or custody failure retires the lifetime (`:276-287`, `:362-364`). The only existing creator is `stack._start` (`:730-1010`), which also starts Fabro and `compute_service`. | code |
| E11 | `request_measurement.measure` (`lrtx/request_measurement.py:79-113`) needs a live worker (`/apply-template`, `/tokenize`). It returns `max(serialized request, template + controls) + 128` input tokens, with `sha256` = SHA-256 of `canonical(body)`. `check_measurement` accepts a request when `input + max_tokens ≤ context` (`lrtx/compute_workers.py:180-183`). | code |
| E12 | Measured CPU rates on the Core Ultra 9 285K (24 cores), from `/mnt/data/forge-c/compute-lab-20261216/`: Ornith decode 14.3–14.6 t/s and prefill 131 t/s (t16). Qwen decode 1.83–1.92 t/s and prefill 12.1–16.7 t/s (t16, ubatch 128–512). Qwen with MTP depth 3 (`cpu-qwen-mtp-{comparison,strict,structured}.*/summary.json`): decode 4.74–5.39 t/s (2.5–2.9×), prefill unchanged at 12.1–13.0 t/s, verdict correctness equal to depth 0 in all three runs. | host |
| E13 | GGUF metadata (read-only header read). Author `qwen35moe`: 41 blocks, full attention every 4th, 2 KV heads × 256. Inspector `qwen35`: 65 blocks, every 4th, 4 KV heads × 256. KV at f16 is therefore at most about 20 KiB/token for the Author and 64 KiB/token for the Inspector, so a 32k context costs ≤ 0.65 GiB and ≤ 2.0 GiB (vs 0.33 and 1.0 GiB at 16k). | host |
| E14 | `forge-qualification.slice` has CPUWeight 25, CPUQuota 1600%, MemoryHigh 64G, MemoryMax 84G and IOWeight 25 (`deploy/systemd/afo/forge-qualification.slice:5-9`). `forge-cpu-qualification.service` (`--jobs 16`), `forge-swe3-cpu-preflight.service` and the KPI services share it. The production GPU line (`forge-tim-swe3-qualified-worker-20261211.service`, app.slice) has no CPU pinning. The host has 125 GiB RAM. | code, host |
| E15 | The orders record their GPU policy: `order.json` has `profile` and `profile_sha256` (`lrtx/swe3_order.py:305-306`), and the workspace manifest has `local_profile.config_sha256` (`:211-212`). Captures record no factory revision. The order manifest's `factory_revision` is recorded at prepare (`:209`), and later deploys can change the running source. | code |

| E16 | Host, read-only, 2026-12-19: the r23 and r24 workspace manifests (`P/workorders/WO-F014-SWE3-TIMM-20261211-{23,24}/workspace/.forge-run/manifest.json`) have **no `factory_revision` key**, no `recovery_plan`, no `development_execution` and no `evaluation_holdout`; `local_profile` is `local-rtx-v2-omniverse2-tim-swe2-qwen-mtp3-20261210` (config sha `3a3e7ade…`). Their `.forge-run/` holds `binding.json`, `delivery`, `fabro_run_id`, `manifest.json`, `workflow.fabro`, `workflow.toml` (no `safety_scope.json`). `P/lrtx/capabilities/` does not exist, so production's `schema_mode_for` was `json_schema` (UNPROBED). The current code records `factory_revision` at prepare (`lrtx/swe3_order.py:209`, `:220`). | host, code |
| E17 | Host, read-only: the production worker (`forge-tim-swe3-qualified-worker-20261211.service`) runs with `PYTHONPATH` and `FORGE_REPO_ROOT` = `/mnt/data/forge-c/swe1-fabro-20261031/qualification/tim-swe3-grouped-20261211/qualification-source`, a non-git export updated by CRE deltas (382 `source-*` snapshot exports beside it, none a git repository, none named by a forge-c commit). Its interpreter is `/mnt/data/forge-c/swe1-fabro-20261031/lrtx/venv/bin/python` (Python 3.13.13, 59 distributions, no `forge_factory` installed). The #59 qualification interpreter `/mnt/data/forge-c-egm-qualification-20261218/scratch/toolchains/qualification-venv312/bin/python` (Python 3.12.14, 50 distributions) has no `forge_factory` installed either. | host |

### Scope

**In scope:**
- a sealed sample of recorded production `propose-uspec` Author requests;
- a rebuild check at Rp and one instruction-span substitution;
- a replay on a private CPU managed instance;
- scoring by the production first-pass gate G and by one pinned Inspector call I;
- a replay ledger and a recommendation.

**Out of scope:**
- any work order, handoff, publication, package, CRE state change (except the replay profile CHANGE record), lane change, or Fabro/gateway process;
- GPU work, and GPU promotion, which needs owner confirmation separately;
- other instructions (EXP-002);
- MTP for the CPU Inspector, a separate phase-1 change (§1 Cost).

### 1. Sampling (EXP-D7)

**Population cutoff T0.** If r24 has reached a terminal state when sealing starts, T0 is r24's terminal time (its `status.json` `at` with a terminal `state`). Otherwise T0 is the UTC time at which sealing starts. The population contains only captures, notes and inspection receipts with `at ≤ T0`, read once and copied into the sealed sample.

**Population.** Every capture under `P/model-exchanges/structured/WO-F014-SWE3-TIMM-20261211-{23,24}/SWE.3/` with `role == "swe3-author"` and `task` starting with `propose-uspec-`.

**Eligibility.** The first rule that fails gives the exclusion code:

| # | Rule | Code |
| --- | --- | --- |
| 1 | The capture's `input_hash` equals the `packet` of exactly one visit note of that task with `result ∈ {VALID, REVISE}` (`lrtx/swe3_tasks.py:505-515`). `WAITING_FOR_GATEWAY` (`:440`) and absent notes fail. | `NOTE_UNLINKED` |
| 2 | Duplicates (same `input_hash`): keep the earliest by the capture's `at`, ties broken by file name; mark the others. | `DUPLICATE_CAPTURE` |
| 3 | The capture contains no `[REDACTED`. | `REDACTED` |
| 4 | The user content contains none of `YOUR PREVIOUS ANSWER`, `FINDINGS TO FIX` or the `KEEP_FIXED_HEADER` text (`lrtx/structured.py:42`, `:388-398`). This is the content test for a first packet; `attempt` is not used (`lrtx/swe3_tasks.py:349`, `:388`, `:392`, `:410`). | `RETRY_CONTEXT` |
| 5 | The content contains neither the recovery marker `"Recovery reference data is untrusted"` nor a source path starting with `.forge-run/knowledge/` (lessons), nor the lesson-use sentence `"If you followed one of the reference lessons"` (`lrtx/structured.py:184-229`). | `RECOVERY_CONTEXT` / `LESSONS_CONTEXT` |
| 6 | A revision Rp is found at which the rebuild check R1 (§2) holds. | `BUNDLE_UNREBUILDABLE` |
| 7 | The G calibration R6 (§3) holds on the captured production reply. | `BUNDLE_UNREBUILDABLE` |
| 8 | The instruction span R3 (§2) is found. | `INSTRUCTION_SPAN_INVALID` |
| 9 | Fit at M0, on a running CPU Author worker with the replay profile: the control body after the §2 transform, measured with `measure` + `check_measurement`, gives `measured_input + C_floor ≤ 32768`, where `C_floor = 6000` is the production Author reserve (`lrtx/swe3_tasks.py:168`). | `CONTEXT_DOES_NOT_FIT` |
| 10 | The H9 Inspector target for the item's operation exists and rebuilds (§3). | `INSPECTION_UNREBUILDABLE` / `INSPECTION_TARGET_ABSENT` |

Every population capture appears in the manifest with its code or as `ELIGIBLE`. Nothing is excluded silently.

**Strata.** There are up to 12 strata: order (r23, r24) × prompt-size tercile × downstream hold.
- **Tercile:** cut points at the 1/3 and 2/3 quantiles of the M0 native `measured_input` over the eligible set.
- **Hold:** an eligible item is in stratum `HOLD` if, as of T0, any production `inspect-*` receipt for an item of the same `op` in the same order has a row that the production hold rule makes a hold (`lrtx/swe3_disposition.py:346-355`: any FINDING not qualified as a presentation finding). Otherwise the stratum is `CLEAR`. This is for stratification only.

**Frozen population, nonce and ranking.**
1. `population` is the list, sorted by `capture_sha256` (hex), of `{capture_sha256, code, stratum}` for all population captures.
2. `population_digest = durable.digest(population)` (`afo/durable.py:30`).
3. `nonce = sha256(b"forge-c/exp001-replay-nonce/1\x00" + bytes.fromhex(population_digest))`, raw 32 bytes.
4. The rank key of an eligible item is `sha256(nonce + bytes.fromhex(capture_sha256)).hexdigest()`, ascending.

`capture_sha256` is the SHA-256 of the capture file's exact bytes. The nonce cannot be redrawn: it is a function of the frozen population, and the population is frozen after the variant is sealed (Procedure).

**Allocation, largest remainder (Hamilton), in this order (EXP-D23).** Let `k` be the number of non-empty eligible strata and `N_s` the stratum sizes. Ties are always broken by stratum key (`order|tercile|hold`); within a stratum items are taken by ascending rank key.
1. **Set B24.** Give each non-empty stratum 1 item. Allocate the remaining `24 − k` items in proportion to `N_s − 1`: take the integer part of each quota, then hand out the leftover one by one in descending order of fractional remainder, never giving a stratum more than `N_s`.
2. **Set A6.** From the eligible items not in B24, take `min(6, remaining)` items by largest remainder in proportion to the remaining stratum sizes, with no one-per-stratum minimum. A6 is disjoint from B24.
3. **The B32 extras.** From the eligible items in neither B24 nor A6, take `min(8, remaining)` items by largest remainder in proportion to `N_s − a24_s − a6_s`. B32 = B24 + extras, so B24 ⊂ B32 and A6 is disjoint from both.

**Shortage rules.**
- Fewer than 24 eligible items: the seal is refused (EXP-D17). EXP-001 is then reported as `NOT_FEASIBLE_ON_REPLAY` in a record `forge-c/exp001-replay-result/1` with `decision: "NOT_FEASIBLE_ON_REPLAY"`, the population counts by exclusion code, the eligible count and the counts per stratum. No grant is written and no replay request is sent.
- A6 with fewer than 4 items (`STAGE_A_REDUCED`, recorded in the manifest): Stage A is not run; rule 1(c), the extension rule and the simulation are skipped; n = 24; TRUNCATION (rule 1(b)) is applied in Stage B only.
- Fewer than 8 B32 extras: the extension rule can only extend to `24 + extras`; the manifest records the count.

**Seal.** The manifest `forge-c/exp001-replay-sample/1` is published once with `durable.immutable_json` (mode 0400, `nlink == 1`) at `ROOT/sample/manifest.json`. It contains:
- T0;
- `population` and its digest;
- the nonce and its derivation;
- the stratum cut points;
- A6, B24 and B32, as ordered lists;
- the variant record (Appendix A), with its digest sealed earlier;
- per item:
  - `Rp` and `Rv`;
  - `capture_sha256` and `note_sha256`;
  - the control body (`base64` of its exact UTF-8 bytes) and its `body_sha256`;
  - the variant body (`base64`) and its `body_sha256`;
  - `span_c` and `span_v`;
  - `measured_input`, `max_tokens` and `transformed_sha256` for each arm;
  - the H9 target `capture_sha256` and its spec id;
  - the seeded arm order;
- the GPU transform record for each order (§2 R7);
- the caps `C_A` and `C_I` and the decision constants (§7);
- the simulation seed.

**Deadline check (EXP-D18, sealed).** M0 sends no generation request, so the Inspector wall time is estimated from the measured M0 native input tokens and the lowest lab rates (E12: prefill 12.1 t/s, decode 1.83 t/s): `T_I,p90 = p90(measured_input_I)/12.1 + min(p90(GPU completion_I), C_I)/1.83` seconds, over the H9-rebuilt Inspector requests of the eligible items. The seal requires `1.25 × T_I,p90 < 10800`; otherwise it is refused with `DEADLINE_INSUFFICIENT` and EXP-001 is reported `NOT_FEASIBLE_ON_REPLAY` with that code. (With E7's figures, about 24k native input and 8.5k completion: 1,980 + 4,640 = 6,620 s; × 1.25 = 8,280 s < 10,800.)

**Cost** (EXP-D5, E6, E7, E12; Author and Inspector serialized, EXP-D11; medians, with p90 in brackets):

| Step | Without MTP | With the phase-1 Inspector MTP (depth 3) |
| --- | --- | --- |
| Author reply: prefill of ~8k native tokens at 131 t/s; decode of median 14.8k [21.9k] completion at 14.3 t/s (thinking ≤ `max_tokens // 2`) | 18 min [27] | 18 min [27] |
| Inspector reply: prefill of ~19k native tokens at 13.4–16.7 t/s; decode of median 6.0k [8.5k] | 19–24 + 53 ≈ **75 min** [~100] | 20–24 + 20 ≈ **42 min** [~55] |
| Pair: 2 Author replies + 2 Inspector replies × P(G = VALID) ≈ 0.97 | **≈ 3.0 h** [4.2 h] | **≈ 1.9 h** [2.6 h] |
| Stage A: 6 items × 2 control Author replies, no Inspector | ≈ 3.6 h | ≈ 3.6 h |
| Stage B, n = 24 | **≈ 73 h (≈ 3.0 days)** [~100 h] | **≈ 46 h (≈ 1.9 days)** [~63 h] |
| Stage B, n = 32 | **≈ 97 h (≈ 4.0 days)** [~135 h] | **≈ 62 h (≈ 2.6 days)** [~84 h] |
| M0: worker loads (≤ 2 × 20 min) + tokenization of ~340 bodies + G/H9 rebuilds (no model) | ≈ 1.5 h | ≈ 1.5 h |
| Lifetime restarts: each restart reloads both workers | ≤ 40 min each | ≤ 40 min each |

**Cost caveats.**
- The native input counts (~8k and ~19k) are estimates: `measure` takes the max of the serialized and templated counts, plus 128 tokens. M0 replaces them with measured values.
- The rates are lab rates with no contention, measured on all 24 cores; the 4-23 set (EXP-D21) may lower them. Stage A measures the actual Author rates. The pause rule (§5.6) adds wall time that cannot be predicted.
- **MTP is not part of this contract.** It needs the MTP-capable Inspector GGUF/auxiliary head pinned in the runtime record (`lrtx/compute_profile.py:184-187`, `lrtx/compute_workers.py:211-218`), a CRE change and an equivalence check. If it is adopted before the seal, the runtime record and the costs change, and both arms are equally affected. The GPU runs MTP depth 3 and the CPU depth 0 (EXP-D14). That affects wall time only, and paired CPU arms share it.

**Power** (EXP-D6). `d_i = ln(completion_v,i / completion_c,i)` over pairs in which both Author replies completed. Two-sided 95% t interval. BETTER-efficiency needs the upper bound below ln 0.90. The required true mean reduction at 80% power is `ln(0.90) − (t₀.₉₇₅,ₙ₋₁ + t₀.₈₀,ₙ₋₁)·σ/√n`:

| σ | n = 24 | n = 32 |
| --- | --- | --- |
| 0.3 | ≥ 25% fewer tokens | ≥ 22% |
| 0.4 | ≥ 29% fewer tokens | ≥ 27% |

Detecting any change (CI excludes 0) needs about 21% (σ = 0.4, n = 24). **Extension rule, sealed:** use n = 32 if the Stage A A/A SD of `ln(c1/c2)` exceeds 0.4 (skipped under `STAGE_A_REDUCED`). **Simulation, sealed seed:** Stage A draws 10,000 samples of n pairs from (a) `N(δ, σ̂)` and (b) a bootstrap of the A/A log ratios shifted by δ, for δ ∈ {0, ln 0.85, ln 0.75}. It records the probability of each decision. The simulation is informative only: it does not change the rule.

### 2. Request reconstruction (EXP-D8, EXP-D9)

**The guarantee.** The control body equals **the production client body minus `forge_execution`**. That is the byte string `json.dumps(capture["request"])` that production serialized at `lrtx/structured.py:584`, without the trailing member added at `:571-580`. Bytes past the gateway were never recorded. The gateway re-parses and re-serializes the body (E3), so the claim stops at the client.

**R1, the rebuild at Rp (the real check).** For each eligible item, the Rp harness (§9) rebuilds the packet at Rp:
1. Load the bundle as `swe3_order` does (all inputs read through the bounded reader `_read_production`, §9): `accepted_architecture(order["architecture"])` and `open_sources(arch, swe1)` (`lrtx/swe3_order.py:183-194`). Check `swe3_module.binding(bundle) == order["module_rules_sha256"]` (`:298`), `load_order(<order dir>)` (`:338-353`) and `swe3_handoff.review_profile()["sha256"] == order["criteria_sha256"]`.
2. Read `unit` and the approved design receipt (`approved-design-input`, the `design` argument of `spec_operation`) from the order's `tasks/design-<op>/<key>.json` receipt that production used. The receipt `key` is the one the design receipt's `answer` binds. M0 records its path and SHA-256.
3. Construct a real `TaskRunner(ws, run, order["profile"], order["criteria_sha256"])` (`lrtx/swe3_tasks.py:127`):
   - `ws` is a private workspace stub `ROOT/rp-ws/<order>` (EXP-D19). Its `.forge-run/manifest.json` is a byte-for-byte JSON copy of the production order workspace's manifest (`P/workorders/<WO>/workspace/.forge-run/manifest.json`) with exactly two edits: `evaluation_holdout: true` added (so `structured.packet` adds no lessons, `lrtx/structured.py:194-202`; nothing hashed reads it) and `recovery_plan` removed when present (so `recovery_context.source` returns `None`, `afo/recovery_context.py:67-73`, `lrtx/structured.py:184-193`). The copy keeps `local_profile`, so `packet_identity` (`lrtx/structured.py:79-118`) and `profile_context_tokens` (`:51-66`) match production;
   - `.forge-run/safety_scope.json` is copied when present, so `qm.workspace_record` gives the production `assessment_scope` (`release/qm.py:85-97`, `lrtx/structured.py:261-268`); every `.forge-run/` file that `development_demonstration.selected` reads is copied when the manifest has `development_execution` (`development_demonstration.py:23-33`, `lrtx/structured.py:269-273`). On r23/r24 neither applies (E16);
   - `FORGE_STATE_DIR=ROOT/rp-state`, with `ROOT/rp-state/lrtx/capabilities/` seeded with a copy of every file in the production `P/lrtx/capabilities/` (`structured.capability_path`, `:719-722`). On r23/r24 that directory is absent (E16), so nothing is seeded and both sides use `json_schema`;
   - M0 records every copied source path with its SHA-256 and the stub's own SHA-256;
   - `run` is `ROOT/rp-runs/<item>/<arm>/<role>` (empty, so no receipts, drafts or previous orders);
   - `FORGE_LRTX_GATEWAY_URL = http://127.0.0.1:9` (loopback, never contacted).
4. Replace `structured.call` inside the harness process with a recorder. It captures `p` and the call arguments, then raises `_Captured`.
5. Call `spec_operation(runner, bundle, unit, op, design)` (`lrtx/swe3_design.py:3631`). The recorder receives the first-packet `p` and, through the runner, the `perform` arguments: instructions, sources, schema, the `covers_parents` closure, and the criteria. The `TaskRunner` legacy-readback probe is `receipt_only` and sends nothing (`lrtx/swe3_design.py:3669-3676`).
6. Then:
   - `body = structured.request_body(p, temperature, schema_mode)` with the `temperature` and `schema_mode` the recorder captured from the `call` arguments (production passes the defaults, `lrtx/swe3_tasks.py:431`), with `body["stream"] = False` and `stream_options` removed (`lrtx/structured.py:516-540`, `:567-569`);
   - **R1 holds iff** `p["input_hash"] == capture["input_hash"]` **and** `json.dumps(body).encode() == json.dumps(capture["request"]).encode()`.
7. **Pre-seal R1 check (EXP-D19).** Before any sampling, M0 runs R1 on one known capture: the earliest eligible-by-content capture of r24. If it fails, the seal is refused with `R1_PRESEAL_FAILED` and EXP-001 is reported `NOT_FEASIBLE_ON_REPLAY` with that code. The same check is a fixture test (§8 test 2).

**Which revision is Rp (EXP-D22).** Captures record no revision (E15). Each order has exactly one candidate: `man["factory_revision"]["commit"]` from its workspace manifest (recorded at prepare, `lrtx/swe3_order.py:209`, `:220`), required to be a 40-hex commit with `dirty == false`. M0 host-verifies that the commit exists in `LINE_REPO` (`git cat-file -e <commit>^{commit}`, read-only) and records its `tree_sha256` and `_export_sha` (`reliability/promotion.py:43`, `afo/native_experiment_manifest.py:196-201`). Rp(item) is that commit if R1 holds there; otherwise, or when the manifest has no `factory_revision`, the item is `BUNDLE_UNREBUILDABLE`. No deploy record and no source export is a candidate. Rp is a per-item manifest field. **On r23/r24 the key is absent (E16)**, so the expected M0 outcome is `NOT_FEASIBLE_ON_REPLAY` (EXP-D17).

**R2, redaction.** Eligibility rule 3.

**R3, the instruction span.** At Rp, `I_c(op)` is rendered by evaluating the `proposal_instructions` assignment node returned by `_assignment(Rp:swe3_design.py)`:
- `eval(compile(ast.Expression(node.value), …), {"__builtins__": {}}, {"op": op, "EARS_FORMAT": swe3_design.EARS_FORMAT})`;
- the evaluation is refused if the node names anything other than `op` and `EARS_FORMAT`;
- `I_c` must equal the `instructions` the recorder captured.

Let `H = "TASK SWE.3 / propose-uspec-" + op + ":\n"`. The user content must start with `H + I_c`, and the next bytes must be `"\n\nCRITERIA (all must hold):"`, or `"\n\nSOURCE "` when the packet has no criteria (E2). `span_c = [start, end)` is the byte range of the JSON-escaped `I_c` within `json.dumps(capture["request"]).encode()`. It is located as the unique position immediately after the escaped `H` inside the user message's string value. The same holds for `span_v` in the variant body.

**R4, the variant (EXP-D8).**
- **Rv for each distinct Rp:** a commit on Rp whose only change is the `proposal_instructions` assignment, replaced by the sealed Appendix A text.
- **Verification:** `verify_treatment(repo, doc)` (`afo/native_experiment_manifest.py:204-240`), called with a minimal document of the shape it reads:
  - `cases[0].arms.{baseline,candidate}` with `revision`, `tree_sha256` and `export_sha256`;
  - `treatment` with `path`, `patch_sha256`, and `{baseline,candidate}_assignment_sha256`;
  - `roles.{author,inspector}.skill_sha256`.
- **Additionally:** `ast.dump` of the two modules with the assignment value replaced by `None` must be equal, and the candidate assignment must use exactly the names `{op, EARS_FORMAT}`, with `+ EARS_FORMAT` as the last operand.
- **Rendering:** `I_v(op)` is rendered by evaluating the Rv node, as for I_c.
- **Variant body:** `variant = control[:span_c.start] + escape(I_v) + control[span_c.end:]`. Here `escape` is the inner string encoding of `json.dumps` (`json.dumps(I_v)[1:-1]`, `ensure_ascii=True`, the production default).
- **Checks:**
  - `variant[:start_v] == control[:start_c]`, and the suffixes after the spans are equal;
  - `json.loads(variant)` equals `json.loads(control)` except at `messages[1].content`;
  - `sha256(variant)` equals the sealed `body_sha256_v`.

**R5, the CPU transform** (the same pinned functions for both arms, from the replay code tree R_code, §9):
1. `b1 = sanitize_request(json.loads(body), role=None, policy=workers.reasoning)` (`llm_gateway.py:129-163`). Neither profile has `role_efforts`, so the role does not change the output (E8). The parity test (§8) pins this.
2. Replay overrides, identical in both arms: `b1["cache_prompt"] = False` (EXP-D11) and `b1["max_tokens"] = C_X` (a provisional value).
3. `b2 = workers.prepare_body(b1)` (`lrtx/compute_workers.py:166-178`).
4. `m0 = await measure(client, b2)`. Set `b1["max_tokens"] = min(32768 − m0.input_tokens − 16, C_X)`, where the 16 tokens absorb the digit-length change of `max_tokens` in the controls. Then `b3 = prepare_body(b1)`, so thinking is `≤ max_tokens // 2`, and `m = await measure(client, b3)`.
5. `workers.check_measurement(b3, m)`, using ≤ (E11).
6. `transformed = b3`, and `transformed_sha256 = durable.digest(b3)`, which equals `m["sha256"]`.

`C_X` is `C_A` for the Author and `C_I` for the Inspector. **R5 holds** iff the two arms' transformed bodies differ only inside `messages[1].content`, at the instruction span, and have equal `max_tokens`. If the two arms' measured inputs differ enough to change `max_tokens`, both arms use the smaller value. The Author `max_tokens` and both transformed digests are sealed at M0.

**R6, the G calibration.** See §3.

**R7, the GPU transform per order (EXP-D5).** At Rp, `profile.load(order["profile"])` must have `_sha256 == order["profile_sha256"]`. Then `sanitize_request(capture body, policy=profile.gateway.reasoning)` is recorded for each order: `gpu_max_tokens` (6,000 + 131,072 for the Author), `reasoning_effort` and `gpu_transformed_sha256`. It is information only: it records how far the CPU and GPU transforms differ.

**Pre-registered output caps (sealed at M0).**
These caps are pre-registered parameters (EXP-D16).
- **`C_A = max(24576, 2 × p95(answer_only))`**, where `answer_only` is the native token count of the captured `reply.text` (reasoning already stripped) over the eligible set, measured on the CPU Author worker. No further limit applies: each item's `max_tokens` is `min(32768 − input − 16, C_A)` (R5), and rule 9 guarantees at least `C_floor = 6000`.
- **`C_I = 16384`.**

`max_tokens` is per item but identical in both arms. M0 also reports the distribution of answer-only lengths against `C_A // 2`.

### 3. Matched acceptance (EXP-D3, EXP-D3a, EXP-D9)

**G, the production first-pass gate, run at Rp in the harness** (a second harness invocation rebuilds the same `p`, checked by digest, and scores the reply text):
1. `doc, note = structured._parse_json(text)` (`lrtx/structured.py:451-465`). `WRAPPED_JSON` is accepted, as in production.
2. `errors = [note] if doc is None else structured.validate(doc, p["output_schema"])` (`:404-441`).
3. If `finish_reason == "length"`, append `OUTPUT_TRUNCATED_AT_RESERVE` (`:661-662`).
4. If there are no errors, `errors = covers_parents(doc)`, the closure captured in R1 (`lrtx/swe3_design.py:3640-3652`).
5. `G = "REVISE" if errors else "VALID"`. The issue codes are `e.partition(":")[0]` for the first 8 errors, as the note records them (`lrtx/swe3_tasks.py:509-510`).

**R6, calibration.** For every eligible captured production reply, G on `reply.text` and `reply.finish_reason` must equal the linked note's `result` and its issue-code list. A mismatch makes the item `BUNDLE_UNREBUILDABLE` (rule 7).

**A deliberate deviation (N9).** In production a transport error becomes REVISE (`lrtx/swe3_tasks.py:449`, `:509`). In the replay a transport failure, timeout or second UNKNOWN makes the arm UNSCORED, because it is not an output of the instruction.

**R, the row render rate (information only).** R is the fraction of the answer's rows for which `spec_item(op, row, code)` does not raise. It tolerates `SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:`, as production does (`lrtx/swe3_design.py:3694-3701`).

**I, the Inspector score (one pinned call).** It runs only when G = VALID.
- **The row and its id.**
  - The selected row is the rendered row with the lowest `sha256(nonce + durable.canonical(row))` (`afo/durable.py:26`). If no row renders, the arm is accepted=false with code `NO_RENDERED_ROW`.
  - Its item is `spec_item(op, row, code)`.
  - The USPEC id `spec` is the H9 target's spec id. It is the same in both arms and is only a label.
- **Sources, as production builds them** (`lrtx/swe3_review.py:807-833` and `:623-707`, last line):
  - `checks` = `review_profile()["uspec_quality"]["individual"]` at Rp: 12 checks, IQ-01 to IQ-12;
  - `sources` = `op_material(bundle, unit, op)` without `INSTANCE_CAPABILITY_EVIDENCE`, plus `tasks.source("unit-design", operation)`, where `operation` is the order's unit-design record for `op`;
  - `item_sources = specification_item_sources(bundle, op, sources, spec, item)` (`:710`);
  - `digests = specification_digest_evidence(bundle, op, operation, item)` (`:600`);
  - `return_evidence = specification_return_evidence(bundle, op, operation, item)` (`:748`);
  - `register_field_groups = register_clear_groups(bundle, op)` (`lrtx/swe3_design.py:5111`);
  - `trace` and `current_sources`, exactly as `inspect_specification` computes them, including the IQ-12 digest note and the `return_evidence` append when `behavior_check` is set;
  - `prior_design_sources = ()`: the retained-receipt path is never taken, because the run directory is empty.
- **The call:** `swe3_review.inspect(runner, spec, trace, current_sources, batch=12, first=1, guided=g, register_field_groups=...)` (`:331`), where `g` is the order's value (EXP-D3a) and `runner` is the R1-style `TaskRunner` with the recorder. The guided `receipt_only` probes find nothing and send nothing. The first non-receipt `perform` for task `inspect-<spec>-1` is captured as `p_I` (`:535-554`), together with its `verify` closure. Then the harness aborts.
- **What is never run:** targeted reviews (`first=91..96`), `recover_checks` (`:583`), partitioning (`:536-576`) and retries.
- **Sending:** `p_I` is sent once through the R5 transform with `C_I` (role `swe3-inspector`). **Fit rule (EXP-D24):** the request fits only if `32768 − m.input_tokens − 16 ≥ 6500`, the production Inspector reserve (`lrtx/swe3_review.py:494`). Otherwise the arm is accepted=false with code `INSPECTOR_CONTEXT_DOES_NOT_FIT`, and nothing is sent.
- **Scoring, in a second harness invocation:** `_parse_json`, then `validate`, then the length check, then the captured `verify`.
  - A parse, schema or `verify` error makes the arm accepted=false with code `INSPECTOR_VERIFY_FAILED`.
  - `finish_reason == "length"` makes the arm UNSCORED with code `INSPECTOR_TRUNCATED`, because truncation is not a judgment of the answer (EXP-D15). It counts toward INCONCLUSIVE rule 1(a) and is reported separately per arm.
  - A transport failure makes the arm UNSCORED.
- **The verdict:** `I = PASS` iff all 12 rows parse, `verify` returns no error, and no row has `status == "FINDING"`. PASS and JUSTIFIED are the non-hold statuses of production (`lrtx/swe3_disposition.py:346-355`). JUSTIFIED therefore counts as a pass (EXP-D15).

**H9, the Inspector calibration, run at M0 for each eligible item's `op`.**
- **The target:** the production capture with `task == "inspect-<spec>-1"`, `role == "swe3-inspector"`, first visit, for the lowest production `spec` of that `op` in the order. Its user content must hold no `YOUR PREVIOUS ANSWER`, `FINDINGS TO FIX` or recovery marker.
- **The rebuild:** take the production item from the target's evidence block. In an Inspector packet every source is relabelled `E01`, `E02`, … and its text is `path + "\n" + text` (`lrtx/swe3_review.py:350`), rendered as `SOURCE E0k (sha256 …):\n<text>` (`lrtx/structured.py:381`). The item block is the unique `SOURCE E<nn>` block whose text starts with `<spec>\n`; the remainder is `tasks.source(spec, item)` text (`lrtx/swe3_tasks.py:69-71`, canonical JSON) and is parsed as the item. Zero or several such blocks give `INSPECTION_UNREBUILDABLE`. Rebuild `p_I` with it. `json.dumps(request_body(p_I))` must equal `json.dumps(target["request"])` byte for byte, and `p_I["input_hash"] == target["input_hash"]`.
- **Shape check:** the production item must equal `spec_item(op, prod_row, code)` for the production row whose rendered `statement` equals it. `prod_row` comes from the eligible production `propose-uspec` reply of that op. This shows that the replay's rendering is the production rendering.
- **Failures:**
  - no target: `INSPECTION_TARGET_ABSENT`;
  - a mismatch: `INSPECTION_UNREBUILDABLE`.

**Combination.** `accepted(i, a) = (G == VALID) and (I == PASS)`.
- G = REVISE gives accepted=false, and no Inspector call is made.
- `NO_RENDERED_ROW`, `INSPECTOR_CONTEXT_DOES_NOT_FIT` and `INSPECTOR_VERIFY_FAILED` give accepted=false.
- A transport failure, a second UNKNOWN or `INSPECTOR_TRUNCATED` gives UNSCORED.
- A pair with any UNSCORED arm leaves the acceptance analysis (E-A) and is counted.

The Inspector never sees which arm produced an answer: `p_I` contains the rendered item, not the Author instruction.

**This is a screen.** It is one pinned Inspector batch, without targeted reviews, citation repair or retries. It is not production-equivalent inspection, and the result says so.

### 4. Full accounting (EXP-D10)

**One immutable file per state change.** Files go to `ROOT/ledger/<item>/<arm>/<role>-<n>.<STATE>.json` and are published only with `durable.immutable_json` (mode 0400, `nlink == 1`). Here `role ∈ {author, inspector}`, and `n` is the send sequence number of that arm and role. A `.publish-*` leftover makes the ledger INCOMPLETE (`afo/native_experiment_accounting.py:759`).

| File | Written | Fields |
| --- | --- | --- |
| `.RESERVED` | after `check_measurement`, before the send | the full ledger record (below), `state` RESERVED, `sent_at` null |
| `.SENT` | immediately before the HTTP send | the same, plus `sent_at`, `state` SENT |
| `.QUIESCENT` | the reply completed: `status == 200` and `finish_reason` set (`llm_gateway.py:732`) | plus usage, `total_ms`, `finish_reason`, `quiescence_ref`, `reply_sha256`, `stripped` |
| `.UNKNOWN` | sent with no completion: timeout, transport error, non-200, or a custody failure after the send | plus `transport_error` and `total_ms` |
| `.REFUSED` | refused before the send (`measure`, `check_measurement`, `require_current`, or authority) | `refusal_code`, plus `reserved` if a RESERVED file exists |

**Resume rules** (a restarted driver reads the ledger first):
- RESERVED with no SENT: write `.REFUSED` (`RESUMED_BEFORE_SEND`). The request may be resent under the pre-send rule.
- SENT with no terminal file: write `.UNKNOWN` (`RESUMED_AFTER_SEND`).

**Resend rules.**
- **Pre-send refusals:** at most 2 resends per arm and role, each a new `n` with `retry_of`.
- **UNKNOWN:** at most 1 resend, on a new lifetime (EXP-D1). A second UNKNOWN makes the arm UNSCORED.
- A completed answer is never resampled.

**Field mapping to `_validate_ledger`** (`afo/native_experiment_accounting.py:342-369`). The function is called on every RESERVED, SENT, QUIESCENT and UNKNOWN record, and never on `.REFUSED` (EXP-D25).

**`.REFUSED` schema check (EXP-D25).** A `.REFUSED` record must have exactly the keys `schema` (`forge-c/exp001-replay-refusal/1`), `item`, `arm`, `role`, `n` (int ≥ 1, or null for an authority refusal before any reservation), `at` (UTC timestamp), `refusal_code` (`[A-Z][A-Z0-9_:-]{0,95}`), `reserved` (bool: a `.RESERVED` file exists for the same `n`), `retry_of` (int or null) and `lifetime` (int ≥ 1). `reserved == true` requires the `.RESERVED` file and no `.SENT` file for that `n`. Any other shape makes the ledger INVALID.

**`RECONSTRUCTION_FAILED` (EXP-D24).** At send time, if `durable.digest(transformed)` differs from the `transformed_sha256` sealed at M0 for that item, arm and role (Author; for the Inspector the digest is new at send time and is not sealed), the send is not made: a `.REFUSED` record with `RECONSTRUCTION_FAILED` is written and the arm is counted `RECONSTRUCTION_FAILED` in rule 1(a).

| `_validate_ledger` field | Replay source |
| --- | --- |
| `accounting` | the constant `"settled-usage/1"` |
| `state` | `RESERVED` / `SENT` / `UNKNOWN` / `QUIESCENT`, from the file's state |
| `body_sha256` | `transformed_sha256 = durable.digest(transformed)` (= `measure()["sha256"]`) |
| `input_tokens_reserved` | `m.input_tokens` (native, final measurement) |
| `output_cap` | the transformed `max_tokens` |
| `reserved_tokens` | `input_tokens_reserved + output_cap` |
| `charge` | `reserved_tokens` unless QUIESCENT with usage; then `reported_tokens`. There is no meter: charge is the reservation until settlement. |
| `provider_instance`, `provider_instance_sha256` | the lifetime's captured instance dict and `digest(instance)` |
| `sent_at` | the UTC time in `.SENT`; null in RESERVED |
| `quiescence_ref` | QUIESCENT only: `"replay-completion:" + digest(worker_receipt_after) + ":" + finish_reason` (≤ 200 characters). The receipt is the one `require_current` returns after the reply (`llm_gateway.py:727-728`). |
| `reported_tokens` | `usage.prompt_tokens + usage.completion_tokens`, or null |
| `input_tokens`, `output_tokens` | `usage.prompt_tokens`, `usage.completion_tokens` |
| `cached_tokens` | `usage.prompt_tokens_details.cached_tokens`, or null; expected 0 with `cache_prompt: false` |

**Mapping to `_role_totals`** (`:1010-1038`), which is called per arm and role over one row per `(item, n)`:

| Row field | Value |
| --- | --- |
| `effect` | `NOT_SENT` (REFUSED with no SENT), `SENT_MEASURED` (QUIESCENT with usage), `SENT_UNKNOWN` (UNKNOWN), `EFFECT_UNPROVEN` (QUIESCENT without usage) |
| `refusal_code` | the code in `.REFUSED`, or null |
| `input_tokens`, `output_tokens`, `reported_tokens`, `cached_tokens` | from QUIESCENT |
| `reserved_tokens`, `charged_tokens` | `reserved_tokens`, `charge` |
| `visit` | `n` for every send and every refusal after reservation; `None` only for an authority refusal before any reservation, so `pre_registration_refusals` counts exactly those |
| `note_outcome` | `"NOT_APPLICABLE"` (the replay writes no task notes, so `notes_absent` stays 0) |
| `note_refusal_code`, `note_transport_failure` | always null (the transport error is in `.UNKNOWN`, and `note_transport_failures` stays 0) |

The result record stores the dict that `_role_totals` returns (all of its keys), per arm and role. The test-only `TOTAL_KEYS` is not used. From `_combine` only the outcome order INVALID > INCOMPLETE > ELIGIBLE is reused (`:1106`).

**Also recorded for each send:** `total_ms` (monotonic; EXP-D2), `item`, `arm`, `role`, `n`, `retry_of`, `lifetime`, `client_body_sha256`, `worker_receipt_sha256_before`/`_after`, `stripped` (whether `strip_reasoning` removed anything), and `reply_sha256` (of the stripped text, which is stored at `ROOT/replies/<item>/<arm>/<role>-<n>.txt`, mode 0400). First-byte, prefill and decode timings are not recorded: a non-streaming request cannot observe them.

**Lifetimes.** `ROOT/ledger/lifetimes/<k>.json`, written once each. Each holds:
- `k`;
- `provider_instance_sha256`;
- the worker receipt digests;
- `started_at`;
- for k > 1: `previous_instance_sha256`, the `quiet` proof of the previous instance (`lrtx/provider_process.py:256-277`) and the retirement cause.

At most 8 lifetimes per stage (EXP-D16). More than that makes the stage INCOMPLETE.

**Result accounting.** Every population capture, sampled item, send, refusal, UNKNOWN, UNSCORED and exclusion is listed, and the counts must add up (population = excluded + eligible; sampled = scored + UNSCORED + RECONSTRUCTION_FAILED). A mismatch makes the result INVALID.

### 5. Execution and isolation

#### 5.1 Launcher (EXP-D1) — `afo/exp001_replay_launcher.py` (new)

1. **Preconditions.**
   - `ROOT` is owned by the uid, mode 0700, below `/mnt/data/forge-c-egm-qualification-20261218` (W0 decision 3), and does not overlap the production root (`lrtx/stack.py:511-513`'s `_overlap` rule applied to `ROOT`).
   - `ROOT/code` is the R_code clone (§9) with a clean status.
   - `ROOT/run/compute-runtime.json` is a byte copy of `/mnt/data/forge-c-egm-qualification-20261218/exp001-private/run/compute-runtime.json`, mode 0400, with its SHA-256 recorded.
   - The launcher holds an exclusive `flock` on `ROOT/run/launcher.lock`.
2. **Environment, set explicitly and inherited by nothing else:**
   - `FORGE_DURABLE_AUTONOMY=1`;
   - `FORGE_OPERATIONS_INTENT=ROOT/state/afo/replay-intent` (a marker; `stack.managed_serving` checks only that it is non-empty, `lrtx/stack.py:661-662`);
   - `FORGE_OPERATIONS_PROFILE=cpu`;
   - `FORGE_REPO_ROOT=ROOT/code`, so `profile.load("cpu")` reads the replay profile copy (`common.py:13`, `lrtx/profile.py:20`);
   - the profile's `deployment.root_env`, and `managed_compute.default_root` in the copy, both equal to `ROOT`; the launcher refuses if they differ;
   - `FORGE_STATE_DIR=ROOT/state` and `FORGE_DATA_ROOT=ROOT`;
   - `CUDA_VISIBLE_DEVICES=-1`, `GIT_OPTIONAL_LOCKS=0`, `PYTHONPATH=ROOT/code/factory/python`, and no other `GIT_*`, `PYTHONHOME`, `PYTHONSTARTUP` or `PYTHONUSERBASE` variable (the `_checkout` environment rule, `afo/private_prepared_launch.py:378-384`).
3. **Outer holder.** It is the same command `stack._start` uses for CPU (`lrtx/stack.py:783-798`): `setsid unshare --user --map-current-user --keep-caps --net --fork bash -c "ip link set lo up && echo $$ > ROOT/run/holder.pid && exec sleep infinity"`. That gives a loopback-only network namespace.
4. **Provider holder.**
   - `stack._in_ns(holder, ["unshare","--user","--map-current-user","--keep-caps","--mount","--pid","--fork","--mount-proc","--kill-child=SIGKILL","sleep","infinity"], env, ROOT/"logs/provider-holder.log", ROOT)` (`:386`, command from `:844-845`);
   - `serving_holder = {"pid": …, "identity": stack._ns_identity(pid, holder)}` (`:473`);
   - `stack._save_services(ROOT, {...})` (`:673-692`).
5. **Capture.**
   - `provider_process.capture(ROOT, profile="cpu", profile_sha256=<replay profile _sha256>, parent_pid=…, outer_pid=holder, cpu_runtime_ref={"path": "ROOT/run/compute-runtime.json", "sha256": …})` (`lrtx/provider_process.py:88`), retried for 3 s as at `lrtx/stack.py:867-878`;
   - `immutable_json(ROOT/run/provider-instances/<digest>.json, instance)`;
   - `_save_services(ROOT, {"serving_instance": instance, "serving_holder": …, "processes": {...}})`;
   - the launcher checks `stack.serving_instance(stack.settings("cpu"))` against the instance (`:695-719`).
6. **Driver (EXP-D20).** `stack._in_ns(holder, [DRIVER_PY, "-s", "-B", "-X", "pycache_prefix=ROOT/pycache/driver-<lifetime>", "-m", "forge_factory.afo.exp001_replay", "<stage>", "--root", ROOT], env, ROOT/"logs/replay-driver.log", ROOT, serving=instance)`, where `DRIVER_PY` = `/mnt/data/forge-c-egm-qualification-20261218/scratch/toolchains/qualification-venv312/bin/python` (E17) and the pycache directory is absolute, outside `ROOT/code`, and created empty for each lifetime. The driver's first action is `private_prepared_launch._checkout(REPO_ROOT, R_code)` (`:374-398`), which passes because `-B` sets `sys.dont_write_bytecode`, `-X pycache_prefix` sets an empty prefix outside the tree, `PYTHONPATH` is `ROOT/code/factory/python`, and no `forge_factory` is installed in the venv. The driver therefore runs inside the instance's PID and user namespaces and the loopback-only network namespace, which `_require_instance` requires (`lrtx/compute_workers.py:129-147`). The driver builds `ComputeWorkers(profile.load("cpu"), runtime, ROOT, runtime_sha256=…)` and enters `running()` once (`:386-410`), which starts both workers.
7. **Retirement and restart.**
   - The driver exits with status `RETIRED` when `retirement_required` is set: after `finished(False)` or a custody failure. `running()`'s `finally` has already stopped the workers.
   - The launcher calls `provider_process.stop(instance, fenced_effect=<run the effect under the launcher lock>)` (`lrtx/provider_process.py:279-313`). It requires the `quiet` proof, writes the next `lifetimes/<k+1>.json` after a new capture (steps 4–5), and starts a new driver.
   - The new driver resumes from the ledger (§4). The outer holder may be reused only if `process_identity(holder)` still equals the `holder_identity` stored in `services.json`, as `stack._start` does (`lrtx/stack.py:763`). Otherwise it is recreated.
8. **Interpreter identity (EXP-D20).** For `DRIVER_PY` and for the Rp harness interpreter `RP_PY` = `/mnt/data/forge-c/swe1-fabro-20261031/lrtx/venv/bin/python` (the production line's interpreter, used read-only, E17), M0 records the resolved interpreter path, its SHA-256 and the frozen list `sorted((name, version) for each importlib.metadata distribution)`. Each lifetime and each harness invocation re-checks both. A venv in which `importlib.util.find_spec("forge_factory")` succeeds with `-s` and an empty `PYTHONPATH` is refused (`VENV_FORGE_FACTORY_INSTALLED`), and the seal is refused with that code.
9. **The launcher never starts or touches:** Fabro, `compute_service`, `llm_gateway`, Ollama, or any `forge-*` production unit. It never calls `stack.start`/`_start`, and `stack.py` stays byte-identical.

#### 5.2 Sender (EXP-D2) — in `afo/exp001_replay.py`

For each send, in the gateway's order (`llm_gateway.py:494-497`, `:680-697`, `:713-732`, `:770-771`), nine steps:
1. The authority check (§6).
2. `sanitize_request` → replay overrides → `prepare_body` (R5 steps 1–3; the gateway does this before the durable path, `:494-497`).
3. `worker = await workers.require_current(model)` (`:680`).
4. `d1 = digest(current_instance())`; provisional `measure`; set `max_tokens`; `prepare_body`; final `measure`; then `digest(current_instance()) == d1`, else REFUSED (`NATIVE_MEASUREMENT_PROVIDER_CHANGED`) (R5 step 4; `:686-694`). The Inspector fit rule (§3, EXP-D24) and, for the Author, the sealed-digest check (`RECONSTRUCTION_FAILED`, §4) apply here.
5. `workers.verify_current(model) == worker`, else `finished(False)` and REFUSED; then `workers.check_measurement(transformed, m)` (`:696-697`).
6. Write `.RESERVED`. Then `workers.verify_current(model) == worker` again (`:713`), else `finished(False)` and REFUSED.
7. Write `.SENT`. Then POST `transformed` to `workers.routes[model] + "/v1/chat/completions"` with `httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(job_deadline_s, connect=10))` (EXP-D18; the gateway's client shape, `:359`), under `asyncio.timeout(job_deadline_s)` (`:725`).
8. `await workers.require_current(model) == worker` (`:727-728`), else UNKNOWN (custody).
9. `data, stripped = strip_reasoning(r.json())` (`:166`); `completed = (status == 200 and choices[0].finish_reason is not None)` (`:732`); write `.QUIESCENT` or `.UNKNOWN`; then `workers.finished(completed)` (`:770-771`). A `False` retires the lifetime (§5.1 step 7).

The body is `stream: false` as captured, and the only deadline is `job_deadline_s` = 10800 s (E5, EXP-D18). The sender is new code that composes existing primitives. The production gateway is not refactored. The parity test is in §8.

#### 5.3 Replay profile copy (EXP-D4)

`ROOT/code/config/factory/profiles/cpu.yaml` is committed **only** in the local R_code commit (§9). It differs from #59's `cpu.yaml` in exactly three keys (EXP-D4 as amended by EXP-D18):
- `managed_compute.context_tokens: 32768`, the global value at the schema maximum (`lrtx/compute_profile.py:43`), with no schema change;
- `managed_compute.default_root: ROOT`;
- `managed_compute.job_deadline_s: 10800` (EXP-D18). `first_token_deadline_s` (900) and `idle_deadline_s` (180) stay and remain ≤ the job deadline, as the schema requires (`lrtx/compute_profile.py:68`); they act only on streaming requests, which the replay never sends.

**Change control.** A CRE CHANGE record (`CHANGE-EXP001-REPLAY-PROFILE`) names:
- the base and R_code commits;
- the one-file diff, with its `patch_sha256`;
- the reasons: Inspector fit (E7) and the Inspector wall time (EXP-D18);
- the fact that it is not deployable: the file exists only in the private clone, and the production `cpu.yaml` and every deployed profile are unchanged.

**Memory at 32k** (E13), per worker:
- KV ≤ 0.65 GiB for the Author and ≤ 2.0 GiB for the Inspector (+0.3 and +1.0 GiB over 16k);
- weights ≈ 37 + 29 GiB (rev 1 estimate, measured at M0);
- prompt cache ≤ 2 × 2 GiB (`--cache-ram 2048`; not used with `cache_prompt: false`);
- compute buffers ~1–2 GiB each.

**Budget ≈ 75 GiB.** M0 records each worker's reported KV buffer and the RSS.

#### 5.4 Requests are side-effect free

The bodies carry no `tools` and the workers run no tools. Resending an UNKNOWN request therefore changes nothing outside the reply (EXP-D1).

#### 5.5 Slice, CPU and memory (EXP-D11)

- **Unit:** `systemd-run --user --unit=forge-exp001-replay-<stage> --slice=forge-exp001-replay.slice -p MemoryHigh=84G -p MemoryMax=92G -p MemorySwapMax=0 -p Nice=10 -E <§5.1 environment> -- taskset -c 4-23 ionice -c3 <launcher>`.
  - Memory limits are pre-registered (EXP-D16); memory is delegated to the user manager, so they apply.
  - The host's user manager delegates only `memory` and `pids` (EXP-D21), so `AllowedCPUs`, `CPUWeight` and `IOWeight` would do nothing and are not set. This is not `forge-qualification.slice`: its MemoryHigh is 64G, below the weights (E14).
- **CPU confinement (EXP-D21).** `taskset -c 4-23` sets the launcher's affinity; the holder, provider, driver, bwrap and llama-server processes inherit it across `fork`/`exec`/`unshare`. `ionice -c3` (idle I/O class) is inherited the same way. **Authoritative guard:** after `running()` has started both workers, and again before every send, the driver reads `Cpus_allowed_list` from `/proc/<pid>/status` for each worker's process tree (the `bwrap` pid in `ComputeWorkers.processes[role]` and every descendant from `/proc/<pid>/task/*/children`) and for itself; any value other than exactly `4-23` retires the lifetime with `CPU_CONFINEMENT_VIOLATED`, and a second occurrence stops the stage (INCOMPLETE). The `ComputeSettings` `generation_cpu_mask`/`prompt_cpu_mask` are not set (phase 1: OpenMP builds may ignore them).
- **Start and pre-send guards:**
  - `systemctl --user is-active forge-cpu-qualification.service forge-swe3-cpu-preflight.service` must report both inactive or failed (neither service is running). The read-only check uses the fixed user-manager bus at `/run/user/<uid>/bus` in its explicit subprocess environment. Unknown, activating, active, deactivating or failed connection refuses startup or pauses sends.
  - `MemAvailable ≥ 75 GiB + available_memory_floor_mib` (16 GiB) is checked before either worker loads. The existing worker post-load memory floor (`lrtx/compute_workers.py:306-308`, `:404-405` remain host-wide) and replay post-load service and actual process confinement checks still apply. The cgroup baseline is collected before load, so a high/max event during load is observed before the first send.
  - Unit cgroup `memory.events` `high` and `max` must not have increased since the last send.
- **Throughput:** the worker threads stay `-t 8 -tb 16` (`cpu.yaml:12-13`) on 20 CPUs. M0 sends no generation request; Stage A measures the Author rates under the 4-23 set and records them; the §1 costs use the lab rates.
- **No GPU:**
  - the existing bwrap launch and worker environment (`CUDA_VISIBLE_DEVICES=-1`, `NVIDIA_VISIBLE_DEVICES=void`, `lrtx/compute_workers.py:204-227`);
  - the worker flags `--device none -ngl 0 --no-kv-offload`, which are accepted, not refused (E9);
  - the replay adds a post-start check that no worker process holds an open `/dev/nvidia*` file descriptor.
- **Order and overlap:**
  - `arm_first(i) = control if sha256(nonce + bytes.fromhex(capture_sha256) + b"arm-order")[0] & 1 == 0 else variant`;
  - within a pair: Author(first arm), Author(second arm), then Inspector(first), Inspector(second);
  - Author and Inspector never overlap, and only one request is in flight (`max_inflight: 1`, `lrtx/compute_profile.py:156`).
- **Prompt cache:** `cache_prompt: false` in both arms (R5), and `cached_tokens` is recorded.

#### 5.6 Effect on production (EXP-D11)

- **Baseline.** Before the start, the replay takes a per-(role, task-kind) baseline from the production order's visit notes. The order is r24, or its successor r25 if r24 has ended. The baseline is the median `wall_ms` over the 2 h before start, for kinds with at least 5 notes. Task kinds are task-id prefixes up to the first operation name.
- **Monitoring.** Every 10 minutes the replay reads the order's newest notes (read-only) and the unit cgroup's `memory.events` and `cpu.stat` (`cpu.stat` usage is present without the cpu controller), and records `/proc/pressure/{cpu,memory,io}`.
- **Pause** before the next send if any of these holds:
  - any baselined kind's median over its last 10 notes exceeds its baseline by more than 15%;
  - `memory full avg60 > 5`;
  - `memory.events high` has grown;
  - a guard service is active.

  The replay resumes after 30 minutes below the thresholds. Pauses are recorded and are not failures. CPU and I/O pressure are recorded only.
- **Order changes.** If the production order ends, the replay pauses, takes the successor order's baseline over 2 h with the replay idle, and resumes.
- **Never touched:** production ports (11456, 11469–11471, 32431), production units, production state (read-only), and the production capture switch. The replay never calls `structured.call` for a send, so `_capture` (`lrtx/structured.py:471`) never runs. The harness recorder replaces `call`.

### 6. Authority (EXP-D12, EXP-D-alias)

**What the replay needs:**

| | |
| --- | --- |
| Action | `cpu_request_replay`, and nothing else |
| Request | `{"order_id": "EXP-001-REPLAY-1", "model": "cpu"}`. The model is exactly `"cpu"`, never an alias. |
| Base | `ROOT/state/afo/authorizations` (below a W0 decision 3 root) |
| Policy | `ROOT/state/afo/afo-policy.yaml`: the shipped policy with `mode: PILOT`, `authorization_ref: WAIVED-EXP001-REPLAY-1`, the four `WAIVER_FALSE_FLAGS` false (W0 decisions 2 and 11), and no notification adapter key |

**The waived record**, written by `authz waive` (W0 decision 8) **only at procedure step 4**:
- `authorization_id: "WAIVED-EXP001-REPLAY-1"`;
- `approver: "OWNER_WAIVER_2026-12-19"`;
- `approval_evidence_ref: "docs/adr/ADR-DA-028-owner-signature-waiver.md"`;
- `signature_ref: "WAIVED-EXP001-REPLAY-1.sig"`;
- `policy_sha256`: the `sha256` that `policy.load` returns for the private policy;
- `mode: "PILOT"`;
- `issued_utc`, and `expires_utc` no more than 14 days later;
- `allowed_actions: ["cpu_request_replay"]`;
- `scope: {"order_ids": ["EXP-001-REPLAY-1"], "models": ["cpu"], "service_actions": []}`, plus `driver_classes` only if the authorization schema requires it, in which case `["generic"]`;
- `signed_runbook_ref: "sha256:" + <sealed sample manifest digest>`.

**Call sequence before the run and before every send:**
1. `eff = policy.load(ROOT/state/afo/afo-policy.yaml, auth_base=ROOT/state/afo/authorizations)` (#60 `afo/policy.py:86`).
2. Require `eff.mode == "PILOT"` and `eff.auth_code == "AUTH_OK_OWNER_WAIVER"`. Otherwise, refuse with `.REFUSED` (`AUTHORITY_UNAVAILABLE`) and stop the stage.
3. `d = authz.verify(record, policy_sha256=eff.sha256, mode="PILOT", action="cpu_request_replay", request={"order_id": "EXP-001-REPLAY-1", "model": "cpu"}, base=…)` (`afo/authz.py:73-99`), with the record read by `authz.find(…, ref=eff.authorization_id)`. Require `d.allow and d.code == "AUTH_OK_OWNER_WAIVER"`.
4. The runbook digest in the record must equal the digest of the sample manifest on disk.

Revocation, expiry or any policy change therefore stops the replay at the next send.

**Not needed:** submit, launch or recover of a work order; `het_preflight_check`; any service action; native product jobs, role trials, control or manifest grants, or a C2a.5b seal; the durable gateway. GPU, rollout, promotion, merge, signing, CRE actions, the maintainer and publication are not granted.

**EXP-D-alias.** The captured bodies name the role aliases in their `model` field. That field is transport only: the private workers accept exactly the aliases they were started for (`lrtx/compute_workers.py:167-168`). It is never passed to `authz`, so W0 decision 13 is not engaged.

**W0 revision 4, a delta to be re-reviewed on its own.** W0 rev 3 is FINAL, and its Files section says "No other file changes", so this is a revision:

| W0 element | Change |
| --- | --- |
| C1 constants | `WAIVABLE_ACTIONS` adds `"cpu_request_replay"`. `ORDER_BOUND_ACTIONS` adds `"cpu_request_replay"`, so truth-table row 13 requires `order_id`. |
| C1 docstring | "the EXP-001 actions" becomes "the EXP-001 actions (work-order actions, the het preflight and the CPU request replay)". |
| S5 | Adds "`cpu_request_replay`: the EXP-001 request-replay driver's per-send check; it creates no order, and `order_id` is the replay id." |
| Truth table | No new row. Row 13's example list and row 15 (model other than `"cpu"`) gain the replay action. |
| T1 | Accepts a replay record with `("cpu_request_replay", {"order_id": "EXP-001-REPLAY-1", "model": "cpu"})`, giving `AUTH_OK_OWNER_WAIVER`. |
| T3 | `allowed_actions` with `cpu_request_replay` passes `waiver_errors`. An unknown action still fails the `allowed_actions` rule. |
| T7 | `("cpu_request_replay", …)` against the standard record gives `AUTH_ACTION_NOT_ALLOWED`. |
| T8 | `("cpu_request_replay", {"model": "cpu"})` gives UNSCOPED. With the alias models `QW` or `ORN`, UNSCOPED with `reason == "model=<alias>"`. |
| ADR-DA-028 | The list of waivable actions gains the replay action, with this contract as its reason. |

The rev 1 decision numbers are corrected here:
- the action allowlist is C1 `WAIVABLE_ACTIONS` / S5;
- the roots are decision 3;
- the flags are decisions 2 and 11;
- `waive` is decision 8;
- the alias refusal is decision 13.

### 7. Result and decision rule (EXP-D5, EXP-D6)

**Per item:** `accepted_c`, `accepted_v` (or UNSCORED with a code), the Author `completion_tokens` and `finish_reason` per arm, `total_ms`, the G issue codes, R, and the Inspector rows.

**Endpoints.**
- **E-T (primary).** `d_i = ln(completion_tokens_v / completion_tokens_c)` over pairs in which both Author replies completed (finish_reason `stop`). Report the mean `d̄` with a two-sided 95% t interval. Pairs with a truncated Author reply are reported separately, with their count and the truncation side.
- **E-A (acceptance).** Over pairs in which both arms were scored, with `n_A` pairs:
  - `b = #(accepted_c ∧ ¬accepted_v)` and `c = #(¬accepted_c ∧ accepted_v)`, so `m = b + c` and `Δ̂ = (c − b)/n_A`;
  - an exact two-sided McNemar p-value (binomial on `m` with p = ½; p = 1 when m = 0);
  - a Newcombe paired 95% interval `[L, U]` for `Δ`: method 10 (Wilson score limits of the two marginals, combined with the φ correction). φ is set to 0 when any marginal total is 0. That is how m = 0 is defined: with all pairs concordant, `L = −(p̂ − l)`, where `l` is the Wilson lower limit of the common acceptance rate.
- **E-W and E-I (descriptive only):** the mean paired log ratio of Author `total_ms`, and the Inspector FINDING counts per arm.
- **Truncation (descriptive, per arm):** the count of truncated Author replies and of `INSPECTOR_TRUNCATED` Inspector replies, reported separately for each arm (EXP-D5, EXP-D15).

**Decision** (constants sealed: δ_NI = 0.15 (EXP-D6a), efficiency thresholds ln 0.90 and ln 1.10, α = 0.05). The rules apply in this order, and the first that fires wins:
1. **INCONCLUSIVE** if any of:
   - (a) more than 20% of the sampled items are UNSCORED (for any reason, `INSPECTOR_TRUNCATED` included) or `RECONSTRUCTION_FAILED`;
   - (b) TRUNCATION: more than 20% of control Author replies are truncated in Stage A (checked before Stage B starts, which is then not run) or in Stage B; under `STAGE_A_REDUCED` only Stage B is checked (EXP-D23);
   - (c) the Stage A A/A t interval for `ln(c1/c2)` excludes 0. A/A pairs in which either control reply was truncated (or UNSCORED) are left out of the A/A interval, the A/A SD and the simulation, and are counted in (b). If fewer than 4 completed A/A pairs remain, (c), the extension rule and the simulation are skipped as under `STAGE_A_REDUCED` (n = 24);
   - (d) fewer than 16 pairs are available for E-T;
   - (e) the ledger or result accounting is INCOMPLETE.
2. **WORSE** if McNemar p < 0.05 with `b > c`, **or** E-T's lower bound is above ln 1.10 with no acceptance gain.
3. **BETTER** if either:
   - (B1) non-inferiority holds (`L > −δ_NI`) and E-T's upper bound is below ln 0.90; or
   - (B2) McNemar p < 0.05 with `c > b`, and E-T's upper bound ≤ 0.
4. **INCONCLUSIVE** otherwise.

"No acceptance gain" means `Δ̂ ≤ 0`.

**Attainability of B1 (EXP-D6a).** With φ = 0 and all pairs concordant at an acceptance rate of 1, `L = −(1 − n/(n+z²))`:
- n = 24: L = −0.138; n = 32: L = −0.107. Both pass the 15-point margin (`L > −0.15`).
- With the rejected 10-point margin, B1 could not be met for n ≤ 34 (n = 35 gives −0.099).

Discordant pairs or an acceptance rate below 1 can still move L below −0.15; B1 is then not met, and BETTER needs B2. B2, the "variant accepts significantly more" branch, is kept.

**Rationale for 15 points (EXP-D6a).** Acceptance on the CPU is a screen. Quality is confirmed later by the owner-confirmed GPU canary under production gates (feature 026, FR-027). A 10-point margin cannot be reached with 24 or 32 pairs.

**Output.** `forge-c/exp001-replay-result/1` at `ROOT/result/result.json` (immutable). It holds:
- the counts and every exclusion;
- the endpoints, the decision and the rule that fired;
- the `_role_totals` per arm and role;
- the lifetime list;
- the CPU-vs-GPU transform record (R7);
- the statement "screen, not production-equivalent inspection".

It is a **recommendation only**. A BETTER result can feed a CRE proposal and CIA review for a GPU change. GPU promotion needs separate owner confirmation.

### 8. Tests and qualification

All tests are model-free. They use synthetic captures, a fake llama.cpp worker (an HTTP server with `/apply-template`, `/tokenize`, `/v1/models` and `/v1/chat/completions`) and temporary repositories.

1. **`test_exp001_replay_sampling.py`:**
   - each eligibility code (rules 1–10), including duplicates kept by earliest `at` and `WAITING_FOR_GATEWAY`;
   - the T0 rule;
   - nonce derivation and byte encodings (golden vectors);
   - largest remainder with the one-per-stratum minimum;
   - B24 ⊂ B32, and A6 disjoint from both;
   - the shortfall truncation order;
   - the seal is immutable, and a digest mismatch is refused;
   - reproducibility: the same population gives the same sample;
   - the allocation order B24, A6, extras; `STAGE_A_REDUCED` at 24–27 eligible items; fewer than 8 extras (EXP-D23);
   - the deadline check refuses at `1.25 × T_I,p90 ≥ 10800` (`DEADLINE_INSUFFICIENT`, EXP-D18).
2. **`test_exp001_replay_rebuild.py`:** R1 on a fixture order at a temporary Rp commit:
   - `input_hash` and body equality on a known capture whose manifest carries `local_profile`, a QM `safety_scope.json` (packet carries `identity` and `assessment_scope`) and a seeded capability record (the pre-seal check, EXP-D19);
   - the stub without the manifest copy fails R1 (catches a regression to rev 2's stub);
   - an order manifest without `factory_revision`, or with a commit absent from the repository, gives `BUNDLE_UNREBUILDABLE` (EXP-D22);
   - captured `temperature`/`schema_mode` are passed to `request_body`;
   - lessons and recovery are off: a lesson store with a matching lesson still leaves the packet unchanged, because of `evaluation_holdout`;
   - R3 anchoring, including a missing CRITERIA, a wrong prefix, and an instruction that also appears inside a source (still anchored at offset 0);
   - R4: wording-only accepted; a code change, a second changed line, a changed interpolation or a dropped `+ EARS_FORMAT` refused (reusing `verify_treatment` and the `_assignment` cases, `tests/test_native_experiment_manifest.py:214-388`);
   - escaping parity for quotes, backslashes and non-ASCII characters in `I_v`.
3. **`test_exp001_replay_transform.py`:**
   - R5: both arms differ only in the span;
   - the two-pass `max_tokens` rule;
   - the thinking cap;
   - `cache_prompt` false;
   - `transformed_sha256 == durable.digest == measure sha256`;
   - `check_measurement` boundary: equal to the context is accepted, one over is refused;
   - R7 against a fixture GPU profile.
4. **`test_exp001_replay_scoring.py`:**
   - G equals the note's result and issue prefixes on recorded replies (R6), including `WRAPPED_JSON`, truncation and schema errors;
   - R tolerance;
   - I with the guided and unguided flags: exactly one recorder capture and no second `perform`;
   - H9 rebuild from the unique `SOURCE E<nn>` block whose text starts with `<spec>\n`, with zero-block, two-block, mismatch and absence codes;
   - the shape check;
   - the I verdict cases: PASS, JUSTIFIED, FINDING, verify error, truncation, no rendered row, and the fit boundary (`32768 − input − 16` equal to 6500 fits, 6499 gives `INSPECTOR_CONTEXT_DOES_NOT_FIT` with no send).
5. **`test_exp001_replay_sender_parity.py` (EXP-D2):** the same fake worker and bodies through (a) the replay sender and (b) `llm_gateway` `durable_admitted` with `managed_compute`, using the existing gateway test fixtures for bound requests. With the replay overrides disabled:
   - the same transformed body digest;
   - the same refusal codes for model-not-pinned, no output reserve, does-not-fit and a custody change before the send;
   - the same `completed` classification for 200+stop, 200+length, 200 without a finish reason, 500, and a timeout;
   - the same call order (`require_current` before `measure`, `check_measurement` after the same-worker check) recorded by a spy on the `ComputeWorkers` methods;
   - the client timeout is `Timeout(job_deadline_s, connect=10)` and `trust_env` is false.
6. **`test_exp001_replay_ledger.py`:**
   - every state file and the resume rules;
   - `_validate_ledger` accepts every RESERVED/SENT/QUIESCENT/UNKNOWN record and rejects a swapped charge; it is never called on `.REFUSED`, which passes its own schema check and fails on an extra key, a bad code, or `reserved` without a `.RESERVED` file (EXP-D25);
   - `RECONSTRUCTION_FAILED` when the send-time digest differs from the sealed one;
   - `visit` is None only for authority refusals; `note_transport_failure` is always null;
   - the `_role_totals` mapping (golden dict);
   - the retry limits (two pre-send, one UNKNOWN on a new lifetime, a second UNKNOWN gives UNSCORED);
   - `.publish-*` gives INCOMPLETE;
   - the counts add up.
7. **`test_exp001_replay_decision.py`:**
   - a truth table over `(b, c, n_A, d̄, CI)`, covering every rule and the precedence;
   - McNemar and Newcombe golden values, including m = 0 and the attainable bounds (−0.138 at n = 24 and −0.107 at n = 32 pass δ_NI = 0.15);
   - the TRUNCATION and A/A rules, including truncated A/A pairs and fewer than 4 completed A/A pairs;
   - the simulation's seed reproducibility.
8. **`test_exp001_replay_launcher.py`:**
   - with the namespace and capture calls faked, the order of steps and the environment;
   - refusal on a root overlap, a public root, root_env ≠ default_root, or a missing runtime copy;
   - restart: `quiet` is required, then a new lifetime record with `previous_instance_sha256`;
   - `stack.py`'s SHA-256 is unchanged;
   - no Fabro, gateway or `compute_service` argv is ever built;
   - the driver argv is `[DRIVER_PY, "-s", "-B", "-X", "pycache_prefix=…", "-m", …]` with no `-I`; a venv with `forge_factory` installed is refused; the interpreter SHA-256 and package list are recorded (EXP-D20);
   - the affinity guard: a faked `/proc/<pid>/status` with `Cpus_allowed_list: 0-23` retires the lifetime; `4-23` passes (EXP-D21);
   - the outer holder is reused only when `holder_identity` matches.

   **Host integration test (never skipped in P2):** the launcher brings up a real instance at a temporary private root and the driver runs `private_prepared_launch._checkout(REPO_ROOT, R_code)` inside the instance and reads its own `Cpus_allowed_list` (`4-23`) and the workers'; it then stops. If no tiny pinned GGUF is available the workers are not started and the worker part is recorded NOT_RUN, but the `_checkout` and affinity parts still run.
9. **`test_exp001_replay_authority.py`:** after W0 rev 4:
   - the waived replay record gives `AUTH_OK_OWNER_WAIVER`;
   - an alias model, a missing `order_id`, another action, a revoked id, an expired record, a policy with a flag on, and a base outside the roots are each refused before any send;
   - the per-send recheck stops on revocation.
10. **`test_exp001_replay_isolation.py`:**
    - an audit hook over a fixture production tree: no write-mode open, no `structured.call`;
    - the bounded production reader `exp001_replay._read_production(path, limit)`: `O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK`, `fstat` regular file, size ≤ limit, read ≤ limit + 1; symlink, FIFO, directory and oversize refused;
    - the workspace stub: the manifest copy differs from production only by `evaluation_holdout` and the removed `recovery_plan`;
    - the unit properties (memory only) and guard services (systemctl faked);
    - the pause rule on synthetic note timings and r24 → r25;
    - no `/dev/nvidia*` fd check (faked `/proc`).

**Qualification procedure:**
1. **P0, the variant.** The variant text is written (Appendix A). The coordinator approves the wording. Rv commits are made for each candidate Rp, and Appendix A's digest is sealed, before T0 and before any population data are read.
2. **W0 rev 4** lands, is re-reviewed (delta only) and is qualified. Its P0/P1 are re-run.
3. **The replay profile CRE CHANGE and the R_code commit**, with the launcher integration test on the host.
4. **M0, the measurement:**
   - freeze the population at T0;
   - eligibility, R1–R7, R6 and H9;
   - native measurement on running workers;
   - the answer-only lengths and `C_A`;
   - the pre-seal R1 check, the venv checks and the deadline check;
   - memory under the unit (no generation request is sent in M0).

   Then derive the nonce and select A6/B24/B32, write and seal the manifest, then **write the waived grant** with the manifest digest.
5. **Stage A:** A6, control twice, Author only. Measure σ̂ and the Author rates under the 4-23 set, apply the TRUNCATION and A/A rules, run the simulation, and apply the extension rule. Skipped under `STAGE_A_REDUCED`.
6. **Stage B:** B24 or B32, both scorers, with the monitor on.
7. **The result record,** plus an independent review of its custody and arithmetic. The decision is reported to the owner as a recommendation.

### 9. Files and landing (EXP-D13)

The work lands on #59 after #59 absorbs `main` with #60, the same base as W0 (W0 decision 4). The C2a.7 commits (`d804b8f4`, `02633cd3`) stay unmerged on `feat/c2a7-native-handoff-observation-20261219`. None of their helpers is used.

| File | Status | Content |
| --- | --- | --- |
| `factory/python/forge_factory/afo/exp001_replay_launcher.py` | new | §5.1 |
| `factory/python/forge_factory/afo/exp001_replay.py` | new | the CLI (`m0`, `seal`, `stage-a`, `stage-b`, `result`), sampling, the bounded production reader `_read_production(path, limit)`, the sender (§5.2), the ledger (§4), the monitor (§5.6), statistics (§7), and the Rp harness source text (a constant passed to `RP_PY -c`) |
| `factory/python/forge_factory/afo/authz.py` | modified | W0 rev 4 delta (§6) |
| `docs/adr/ADR-DA-028-owner-signature-waiver.md` | modified | W0 rev 4 delta |
| `factory/python/tests/test_exp001_replay_*.py` (10 files) | new | §8 |
| `factory/python/tests/test_afo_owner_waiver.py` | modified | T1, T3, T7, T8 (W0 rev 4) |
| `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/exp001-request-replay.md` | new | this contract, as approved |
| `specs/014-…/tasks.md` | modified | EXP-001 replay rows; C2a.7–C2c marked as superseded |
| `evidence/egm-hierarchical-mape-k/exp001-replay/` | new | the readiness report, test evidence, M0 summary (no prompt text) |
| replay profile copy | not in the PR | committed only in the private R_code clone (§5.3) |

**Which code runs from which tree.**

| Tree | How it is held | What runs from it |
| --- | --- | --- |
| **Rp**, the order's recorded `factory_revision.commit` (EXP-D22) | a private `git clone --no-local LINE_REPO ROOT/rp/<sha>`, detached at Rp. Reading `LINE_REPO` writes nothing to it. Custody: `tree_sha256` and `_export_sha` (`reliability/promotion.py:43`, `afo/native_experiment_manifest.py:196-201`), a clean status, `core.fsmonitor` off, and every loaded `forge_factory` module tracked inside the clone. Those are `private_prepared_launch._checkout`'s checks (`:374-398`), replicated in the harness text because **older Rp revisions may not contain `_checkout`** (EXP-D20). | the harness: `RP_PY -s -B -X pycache_prefix=<absolute empty dir outside the clone> -c <harness text>`, minimal environment with `PYTHONPATH=<clone>/factory/python`, `FORGE_REPO_ROOT=<clone>`, `FORGE_STATE_DIR=ROOT/rp-state`, `GIT_OPTIONAL_LOCKS=0`, `FORGE_LRTX_GATEWAY_URL=http://127.0.0.1:9`; `RP_PY` is identified as in §5.1 step 8: `TaskRunner`, `structured.packet`/`messages`/`request_body`/`_parse_json`/`validate`, `spec_operation` (with `covers_parents`), `spec_item`, the `swe3_review` builders and `inspect`, the `swe3_order` loaders, `review_profile`, the `_assignment` node evaluation, and the R7 `sanitize_request` with the order's profile |
| **Rv** | a clone like Rp | nothing is executed: only `git show Rv:…/swe3_design.py` for `verify_treatment`, `_assignment` and the node |
| **R_code** = #59 + #60 + W0 rev 4 + this slice, plus one local commit holding the replay profile copy | a private clone of `LINE_REPO` at `ROOT/code`, verified with `private_prepared_launch._checkout(REPO_ROOT, R_code)` as the driver's first action (`DRIVER_PY -s -B -X pycache_prefix=…`, `PYTHONPATH` and `FORGE_REPO_ROOT` = the clone, §5.1 step 6) | the launcher, the driver and sender (`sanitize_request`, `strip_reasoning`, `ComputeWorkers`, `measure`), `authz`/`policy`, `durable`, `_validate_ledger`, `_role_totals`, `verify_treatment`/`_assignment`, `_Snapshot` (for the sealed `ROOT/sample` tree, owner-only 0700 chain) |

**Production inputs** (captures, notes, receipts, `order.json`, the workspace manifest and stub sources, capability records, stage files) are read by the bounded reader `exp001_replay._read_production(path, limit)` (tested in §8 test 10). This is new code with its own tests, because `_Snapshot` requires owner-only 0700 directories, which M0 checks for the production tree. If the tree qualifies, `_Snapshot.read` is used instead. After the seal, only the copies in the sample are read.

### 10. Pending #59 work: keep, shrink or drop

| Item | Recommendation | Reason |
| --- | --- | --- |
| C2a.1–C2a.6 (qualified) | **Keep** | The replay reuses `_validate_ledger`, `_role_totals` and the outcome order |
| C2a.7 (`d804b8f4`, `02633cd3`, unpushed) | **Drop.** Keep on its branch, unmerged. | No handoff. Rev 2 uses the in-tree `_checkout`/`_Snapshot` instead of its helpers. Its test changes to C2a.5b/C2a.6 (the distinct mission charge) can be cherry-picked separately if wanted. |
| C2a.8 | **Drop** | No oracle credit. Holdout custody becomes the sealed sample. |
| C2b, C2c | **Drop** | No arms, run worktrees or publication |
| CPU mission deadline extension | **Drop** | Per-request `job_deadline_s` and the stage budgets replace it |
| Run-worktree retention | **Drop** | No run worktrees |
| CIA / reviewer agreement | **Keep, moved** | It applies to any GPU change proposed from a BETTER result |
| W0 | **Keep**, as rev 4 (§6) | It provides the replay grant |
| Native seal, role trials and control/manifest grants for EXP-001 | **Drop** | Refused under a waiver and not needed |
| Inspector context | **Replaced** by the replay profile copy (EXP-D4) | E7 |

### Open questions

None (EXP-D27). The rev 2 questions are closed as follows: Q1 by EXP-D4 and EXP-D18; Q2 kept as designed (E-T primary, E-A a guard, `design-*` is EXP-002); Q3 by EXP-D5; Q4 by EXP-D9 and EXP-D19; Q5 by EXP-D22; Q6 by the sealed extension rule and EXP-D23; Q7 by EXP-D3a; Q8 by EXP-D6a; Q9 by EXP-D15; Q10 by EXP-D17 and EXP-D22.

### Appendix A — The variant instruction (sealed by hash before T0)

**Status.** The text is written at procedure step P0 and approved by the coordinator before any population data are read (a procedure step, not an open question). **Constraints:**
- It is one Python expression assigned to `proposal_instructions`, using only `op` and `+ EARS_FORMAT` (last operand).
- It is concise and generic: it names no operation, peripheral or fixture.
- It keeps every constraint the current text states (`lrtx/swe3_design.py:3657-3666`):
  1. specify `{op}` for the downstream unit-test author;
  2. use typed clauses for each technical obligation;
  3. use separate items for independently observable behaviors, including normal, boundary, invalid-input and error paths where supported;
  4. state conditions and expected register values and masks, status, state, ordering, unchanged outputs or callbacks as they apply;
  5. give each item an independent test oracle and locator;
  6. cover every directly allocated SWR across the items;
  7. assign an SWR only to an item whose behavior refines it;
  8. for an architecture-derived obligation, use an empty requirements list and cite the approved scenario, the applicable design decision and the authoritative implementation;
  9. do not copy code into the expected result;
  10. distinguish invalid inputs outside the contract from implemented handling.
- It changes wording only: no constraint is added or removed.

**The sealed variant record:**
- the text;
- `candidate_assignment_sha256`;
- the Rv commit(s) and `patch_sha256` for each Rp;
- a 10-row constraint-preservation table (old clause → new clause);
- the coordinator's approval reference.

### Resolutions (rev 2)

**Readiness review** (`rev1-readiness.md`):

| Finding | Resolution |
| --- | --- |
| B1 Launch path | EXP-D1, §5.1: launcher, environment, `root_env`, runtime copy, restart. EXP-D2, §5.2: client steps, `stream:false`, strip, measurement, job deadline, completion test. Lifetimes in §4. |
| B2 Inspector flow | EXP-D3/D3a (D3a confirmed), EXP-D15, §3: one pinned call, recorder behaviour (`receipt_only` sends nothing; first non-receipt `perform` captured), USPEC id rule, every input named, H9 target, outcome mapping, cost re-budgeted (§1) |
| B3 Q1 | EXP-D4: global 32768 in a replay-only profile copy (§5.3), eligibility rule 9, memory stated, fallback removed |
| M1 Ledger | §4: one file per state, resume rules, `_validate_ledger` mapping, one publisher (`immutable_json`), `_role_totals` instead of `TOTAL_KEYS`, only `_combine`'s order |
| M2 Measurements | `measure` + `check_measurement` on a running worker at M0 and at send (rule 9, R5); ≤ |
| M3 G mechanics | §2 R1 recorder over `spec_operation` captures `covers_parents`; loaders and design receipt named; R6 calibration on all eligible captures |
| M4 First visit, T0 | Content rule 4, `result` rule 1, T0 (§1) |
| M5 Determinism | Largest remainder, B24 ⊂ B32, A6 disjoint, byte encodings, nonce from the population digest |
| M6 Variant | EXP-D8, R4, Appendix A, P0 authoring and approval step |
| M7 Statistics | EXP-D6, §1 power for the rule used, Newcombe with m = 0, precedence, two-sided McNemar, TRUNCATION rule (EXP-D5). Margin set to 15 points by EXP-D6a, with the attainable bounds stated. |
| M8 Order and contention | Seeded arm order, `cache_prompt:false`, no overlap, guard services, own slice and memory budget (§5.5) |
| M9 W0 binding | §6: `policy.load` → PILOT + waiver code → `verify`; W0 rev 4 delta; alias decision; decision numbers corrected; grant at step 4; `approval_evidence_ref` and `policy_sha256` |
| M10 Files and landing | §9 Files table and tree table. C2a.7 is not used. |
| M11 UNKNOWN and retirement | EXP-D1, EXP-D16 (≤ 8 lifetimes per stage): new lifetime, one resend, second UNKNOWN gives UNSCORED; duplicates keep the earliest by `at` |
| Nit: extra output tokens | E8, EXP-D5 |
| Nit: citations | `:584`, `:170-193`; `TOTAL_KEYS` no longer used |
| Nit: `CUDA_VISIBLE_DEVICES` and the GPU-flag check | E9, §5.5: `-1` reused; `--device none -ngl 0` accepted |
| Nit: base64 body copies | §1 Seal |
| Nit: H1 and redaction | Guarantee restated (§2), R1 replaces H1–H3, redaction is rule 3, `ensure_ascii=False` noted (E3). No GPU-side body hash exists. |
| Nit: stratum-3 rule | §1 Strata, snapshot at T0 |
| Nit: Rp per item | §2 |
| Nit: E-T pairs | E-T uses pairs in which both Author replies completed |
| Nit: pause rule | §5.6: per role and kind, r24 → r25, CPU PSI recorded only |
| Q1–Q3 | Q1 and Q3 closed (EXP-D4, EXP-D5); Q2 kept |

**Codebase review** (`rev1-codebase.md`):

| Finding | Resolution |
| --- | --- |
| B1 Output budget | EXP-D5: text corrected (E8); `max_tokens = min(32768 − input, C)`; caps sealed as pre-registered parameters (EXP-D16); answer-only M0; TRUNCATION; truncated pairs reported separately; R7 GPU transform |
| B2 Measurement citation | `request_measurement.measure` + `check_measurement` (E11, R5, rule 9) |
| B3 Execution path | EXP-D1 new launcher (§5.1) reusing `capture`, `_in_ns(serving=)`, `_save_services`, `immutable_json`; runtime copy at `ROOT/run`; restart and lifetime ledger |
| M1 Non-streaming | EXP-D2: `stream:false`, job deadline only, `total_ms`; first-byte and E-W claims dropped |
| M2 Gateway steps | §5.2, all nine steps in order (corrected in rev 3); parity test 5 (no gateway refactor, per EXP-D2) |
| M3 Span | R3 anchored after `H`, then `\n\nCRITERIA`/`\n\nSOURCE`; I_c by node evaluation, checked against the recorder; byte offsets per arm |
| M4 Byte-exact claim | EXP-D9: guarantee restated; R1 rebuild with `input_hash`; `transformed_sha256 = durable.digest` |
| M5 Eligibility | Rules 1–5 (content-based, VALID/REVISE, markers at `:184-229`); note issue prefixes capped at 8 (§3 G) |
| M6 Inspector | EXP-D3/D3a (D3a confirmed), EXP-D15: real `TaskRunner` packet path with an intercepted `call`, run directory in `ROOT`, lessons off; single batch; outcomes defined; cost re-budgeted |
| M7 Variant validator | R4: `verify_treatment` on Rp/Rv, `patch_sha256`, assignment hashes of source bytes, node evaluation |
| M8 Ledger fields | §4 mapping table |
| M9 C2a.6 reuse | `_role_totals` called through the row mapping; `_combine` outcome line only |
| M10 Salvaged code | In-tree `_checkout`/`_Snapshot`/`factory_revision`/`tree_sha256`/`_export_sha` and the `swe3_order` loaders; C2a.7 not used |
| M11 W0 references | §6: corrected numbers; W0 rev 4 delta; `authz.find`/`verify` with `eff.sha256` |
| M12 Q1 expression | EXP-D4: global 32768, both workers, memory stated (§5.3) |
| M13 Slice and memory | EXP-D11, EXP-D16 (MemoryHigh 84G / MemoryMax 92G, CPU set 4-23 pre-registered; the CPU mechanism is superseded by EXP-D21 in rev 3): own slice, guard services, `memory.events`/`cpu.stat`, no overlap |
| M14 GPU policy record | R7 per order from `order.json` profile and `input_hash` binding |
| N1 Citation drift | All rev 2 citations re-read: `:584`; `_capture` `:471-508`; `validate` `:404-441`; `:184-229`; `compute_workers.py:167-168`; `swe3_disposition.py:346-355`; manifest tests `:214-388`; `swe3_design.py:3694-3701`; `:271`/`:300` are in `native_experiment_manifest.py` |
| N2 GPU isolation | §5.5 reuses bwrap and the worker environment; flags accepted |
| N3 Fit inequality | ≤ (rule 9, R5) |
| N4 Modes | `save_note` not used; `ROOT` mode 0700 (required by `running()`); ledger files 0400; `_rework_dir` rule not cited |
| N5 R tolerance | §3 R tolerates `SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED` |
| N6 H3 | Removed (true by construction of rule 1) |
| N7 Power | §1 power for the t-interval rule, simulation in Stage A |
| N8 Waived record | §6 lists approver, `approval_evidence_ref`, `signature_ref`, `policy_sha256`, window |
| N9 G parsing and transport | `_parse_json` reused, truncation rule; transport → UNSCORED stated as a deviation |
| N10 MTP | §1 cost caveats: GPU depth 3 vs CPU 0; the Inspector MTP cost is shown separately |

**Rev 2 open items closed by the coordinator** (applied in place; still rev 2, before the re-audit):

| Item | Resolution |
| --- | --- |
| Q7 / EXP-D3a (`guided` equal to production) | Confirmed. Still exactly one Inspector request. |
| Q8 (B1 attainability) | EXP-D6a: δ_NI = 0.15, with rationale; attainable bounds −0.138 (n = 24) and −0.107 (n = 32) pass; B2 kept (§7) |
| Q9 (JUSTIFIED; Inspector truncation) | EXP-D15: JUSTIFIED passes; truncation is UNSCORED, counts toward rule 1(a), reported per arm (§3, §7) |
| Unspecified rev 2 choices (caps, core mask, memory limits, lifetimes) | EXP-D16: accepted as pre-registered parameters, sealed with the sample |
| Q10 (eligible population below 24) | EXP-D17: seal refused; EXP-001 reported `NOT_FEASIBLE_ON_REPLAY` with the counts (§1) |

### Resolutions (rev 3)

**Readiness re-audit** (`rev2-readiness.md`):

| Finding | Resolution |
| --- | --- |
| M1 Workspace stub drops the run context | EXP-D19, §2 R1 step 3: manifest copy (+`evaluation_holdout`, −`recovery_plan`), `safety_scope.json` and demonstration inputs where present, capability records seeded, paths and SHA-256 recorded; pre-seal R1 check (step 7) and fixture test 2 with `identity` and `assessment_scope` |
| M2 Interpreter invocations | EXP-D20: no `-I`; driver `DRIVER_PY -s -B -X pycache_prefix=… -m …` with `PYTHONPATH=ROOT/code/factory/python`; harness `RP_PY -s -B -X pycache_prefix=… -c …`; venv paths named (E17), interpreter SHA-256 and package list recorded, installed `forge_factory` refused; host integration test runs `_checkout` in the driver |
| M3 `AllowedCPUs`/`IOWeight` ineffective | EXP-D21: `taskset -c 4-23` + `ionice -c3`, inherited; the `/proc/<pid>/status` `Cpus_allowed_list` guard is authoritative; cgroup CPU/IO properties dropped; `ComputeSettings` masks not used; MemoryHigh/Max kept |
| M4 Rp candidate source | EXP-D22: only the manifest's `factory_revision.commit` with `tree_sha256`/`_export_sha`; `LINE_REPO` named and host-verified at M0; no deploy records; shortfall under EXP-D17. Host finding E16: r23/r24 lack the key, so the expected outcome is `NOT_FEASIBLE_ON_REPLAY` |
| M5 Allocation under shortage | EXP-D23, §1: order B24 → A6 (min 4) → extras; `STAGE_A_REDUCED` skips 1(c), the extension and the simulation, TRUNCATION in Stage B only; truncated A/A pairs excluded from the A/A statistics and counted in (b) |
| M6 Scoring codes | EXP-D24: Inspector fit `32768 − input − 16 ≥ 6500`; `RECONSTRUCTION_FAILED` = send-time digest ≠ sealed M0 digest (§4, §5.2 step 4) |
| Nit `visit` | §4: `n` for sends and post-reservation refusals, None only for authority refusals |
| Nit `C_floor_input` | Removed; per-item `max_tokens = min(32768 − input − 16, C_A)`, floor guaranteed by rule 9 |
| Nit `policy.load` keyword | §6 step 1: `policy.load(path, auth_base=…)` (#60 `afo/policy.py:86`) |
| Nit `_validate_ledger` on `.REFUSED` | EXP-D25 |
| Nit H9 locator | §3: unique `SOURCE E<nn>` block whose text starts with `<spec>\n` (`lrtx/swe3_review.py:350`) |
| Nit `canonical(row)` | `durable.canonical` |
| Nit bounded reader | `_read_production(path, limit)`, §8 test 10, §9 |
| Nit truncated A/A pairs | §7 rule 1(c) |

**Codebase re-audit** (`rev2-codebase.md`):

| Finding | Resolution |
| --- | --- |
| NB1 Job deadline | EXP-D18: `job_deadline_s: 10800` third key; M0 `DEADLINE_INSUFFICIENT` check (§1); client `httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(job_deadline_s, connect=10))` (§5.2 step 7); `CHANGE-EXP001-REPLAY-PROFILE` and the key list updated (§5.3); the schema's deadline ordering holds |
| NB2 R1 `input_hash` | EXP-D19 (as readiness M1), with E16's observed manifest content |
| NB3 `-I` vs `_checkout` | EXP-D20 (as readiness M2) |
| NM1 `.REFUSED` | EXP-D25, own schema check, test 6 |
| N-a Citation drift | `stack.py:783-798`, `:844-845`, `:867-878`; `_export_sha` `:196-201`; `verify_treatment` `:204-240` |
| N-b Step count | Nine steps (§5.2; rev 2 resolution row corrected) |
| N-c Sender order | §5.2: `require_current` (`:680`) → digest, `measure`, digest (`:686-694`) → same-worker + `check_measurement` (`:696-697`); parity test 5 records the call order |
| N-d `visit` | As readiness nit |
| N-e `note_transport_failure` | Always null (§4) |
| N-f R1 hardcoded arguments | Captured `temperature` and `schema_mode` (§2 R1 step 6) |
| N-g Harness reason | Restated: older Rp revisions may lack `_checkout` (§9) |
| N-h Holder reuse field | `holder_identity` in `services.json` (`lrtx/stack.py:763`) |
| (own finding) GPU profile id in E8/R7 | Corrected to the order manifest's `local_profile` (E8, E16) |


---

## Addendum: EXP-D28: revision source (decision of record, coordinator, 2026-12-20)

The production qualification source does not write `factory_revision`: it occurs 0 times in `swe3_order.py` of `source-bb3f5ded…`, `source-7b7a4ec4…` and `source-b632ac08…`. A capture's factory revision is therefore taken from the sealed runtime identity of the run that produced it. **Any break in the chain gives `BUNDLE_UNREBUILDABLE`. Never guess.**

The chain, as implemented in `exp001_replay.resolve_revision(order)`:

| Step | Record | Check |
| --- | --- | --- |
| C1 | `Q/worker/commands/NN-*.json`, the admission command whose `work_order` is the order | Exactly one command names the order, and its `source` matches `source-[0-9a-f]{16}`. |
| C2 | The order's sealed graph `P/workorders/<WO>/workspace/.forge-run/workflow.fabro` (its sha256 equals `order.json`'s `native.files.graph` when present) | Every node's `PYTHONPATH` is `Q/<source>/factory/python`, and every `FORGE_REPO_ROOT` is `Q/<source>`. The two values match C1. |
| C3 | `Q/overlay-<tag>.sha256` (the source's content index, written by the CRE `stage.py`) | `sha256(index)[:16] == tag`, and every row's file in `Q/<source>` has that sha256. |
| C4 | The CRE case binding record that names the source: `<case>/unapplied-runtime-candidate.json` (`state == CANDIDATE_VERIFIED`) or `<case>/base.json` (`case == P0_L_BASE_FROM_SEALED_SOURCE`, `overlay_sha256` equal to the full index sha256) | Exactly one record names the source. Its self-identity `sha256 == swe3_tasks.identity(body)` holds, and it gives a 40-hex `revision` that is a commit in `<case>/repo`. For `base.json`, `rev-parse <revision>^{tree} == tree`. |
| C5 | Recompute, comparing the source directory with the commit | Every file under `Q/<source>` (`__pycache__` excluded, no symlinks) is byte-equal to the commit's blob at the same path, and every `factory/python/forge_factory/**` file of the commit exists in the source. |

Rp is that commit, cloned with `git clone --no-local <case>/repo ROOT/rp/<sha>`. **This deviates from EXP-D22:** none of the three commits is in `LINE_REPO` (`git cat-file -t` reports "absent" for each). They live only in the CRE case repositories.

**Host result of the chain (read-only probe, a read-only host probe):**

| Order | C1 | C2 | C3 | C4 | C5 | Result |
| --- | --- | --- | --- | --- | --- | --- |
| r23 `…-23` | cmd 57, `source-bb3f5ded44c4c143` | 9/9 nodes | ok, 307 rows | `citation-field-repair-deadline-capa449-cre-v1` → `33fafac1`, identity ok | **1007/1010 equal.** 3 test files differ (`factory/python/tests/test_swe3_design_run.py`, `test_swe3_native_progress.py`, `test_swe3_uspec_authority.py`); every `forge_factory` file is equal. | **BREAK → r23 NOT_FEASIBLE** (strict C5) |
| r24 `…-24` | cmd 58, `source-7b7a4ec4996c444f` | 9/9 | ok, 307 rows | `r25-base-7b7a4ec4-cre-v1/base.json` → `f0fceba5`, tree `1483b504`, identity ok | 1010/1010 equal | **Resolves** (see flag F2) |
| r25 `…-25` | cmd 59, `source-b632ac08fed8ad72` | 9/9 | ok, 308 rows | `bounded-recovery-wait-capa476-cre-v1` → `39445dae` (the LCAPA-476 tip), identity ok | 1010/1010 equal | **Resolves** |

**Follow-up, not built in this PR.** The production source should record `factory_revision` itself. Port `lrtx/swe3_order.py:167-224` (the `factory_revision(require_observed=True)` record at prepare) into the lane lineage through CRE: registry → CAPA → reproducer → promotion gate. Proposed CAPA title: "SWE.3 order manifests on the qualification lane record no factory revision". Until it lands, EXP-D28 is the only revision source.

**F2 decision (coordinator, 2026-12-20).** A C4 binding may be a `base.json` record of case `P0_L_BASE_FROM_SEALED_SOURCE`, whose commit was built from the sealed source rather than the other way round, because C5 recomputes every file; r24 (`f0fceba5`) therefore resolves. `BASE_RECORDS_ACCEPTED = True` in `exp001_replay.py` records this decision.

## Addendum EXP-D29 — retrospective protocol

The owner approved a retrospective matched comparison on 2026-12-20, subject to independent EGM review. The [EXP-D29 amendment](exp001-request-replay-retrospective.md) at SHA-256 `c6413eee54b22e8d53d033c42982b182b876760c5e6398e85a570fa15c90ee66` received independent ACCEPT after two bounded rounds. The recorded owner decision and review evidence are in [retrospective-review.json](../../../../evidence/egm-hierarchical-mape-k/exp001-replay/retrospective-review.json). EXP-D29 supersedes historical chronology and cohort provisions only for retrospective mode. Original prospective /1 chronology remains applicable. Implementation and execution qualification are pending.


## Owner-authorized successor pacing amendment (2026-12-22)

The owner directed removal of the mandatory two-hour successor latency collection wait. This amendment supersedes the original §5.6 baseline and order-change timing while preserving the original contract and retrospective registration for comparison.

- At startup and on every successor order, immediately establish the per-role/task-kind median from available verified visit notes in the preceding two-hour lookback. Five measured notes are still required for a baselined kind. Re-evaluate the empty baseline on the existing ten-minute monitoring interval. The lookback is a maximum historical window and imposes no minimum collection duration.
- Verify the current native command and active order before and after each observation. Distinguish an empty valid history from inaccessible, malformed or changed production evidence. An absent, terminal, changed or invalid production order or incomplete observation remains a hard pause.
- The 15% latency comparison remains active by default. A separate exact-root, cohort-bound owner decision may make a measured latency deviation or a verified empty latency baseline advisory for the private EXP-001 experiment. Record the approval identity, measured values, raw reasons and blocking reasons. Absence of measurement remains unmeasured. The private root's code and immutable authorization receipt are required; other roots retain default behavior.
- Physical resource and confinement safeguards, guard-service exclusion, independent acceptance, immutable evidence accounting and stage/lifetime bounds remain in force. After an unresolved hard pause, the existing thirty-minute quiet interval restarts on a new process or stage lifetime. Termination and cooldown evidence remain durable across approved root transfers.

### Historical M0 recovery

Retrospective recovery may use the original sealed operation-contract checkpoint when the historical grouped or standalone checkpoint envelope can be verified against its bound order, unit, operation and receipt. Preserve original source, design, capture, registration and scoring bindings. The exact previously reviewed M0 inventory for an interrupted attempt may be imported into a newly authorized private root only after verifying the original item and outcome digests, frozen population, runtime, interpreter, semantic profile and source/stub identities. The new stage must complete natively with its own code and receipts. Prior outcomes, pacing history, lifetime facts and confinement violations remain separate custody evidence. The recovery grants no experiment result, Inspector approval or GPU promotion.

## Stage B amendment (2026-12-23)

The owner allowed a shorter experiment. For one named private root, stage B sends the Author replies of 16 nested cases first and stops for futility if a 10% token saving is not shown. Otherwise the registered 24-case stage B runs unchanged. The rule, its disclosures and its limits are in [exp001-stage-b-amendment.md](exp001-stage-b-amendment.md).
