# C2a.3a/C2a.3b — EGM Stage 9 implementation readiness report

**Target:** `specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md`, lines 107–145, at design commit `e0ff9301aafac5497d0e521f92d18448cb5a8f44`. Lines 1–106 were read as context only.

**Reviewers:** three fresh official EGM Goldfish subagents ran in parallel, in Claude Code 2.1.352 with `omitClaudeMd`, read-only tools, and only the task, target, persona/standard paths and Goldfish context. Their reports are summarized here.

| Reviewer | Persona and standard | Verdict |
| --- | --- | --- |
| `egm-implementation-readiness` | `implementation_readiness.md` with `implementation-readiness-standard.md` | HOLD. C2a.3a: 0 Blockers, 4 Majors, 6 Nits. C2a.3b: 2 Blockers, 1 Major |
| `egm-codebase-details` | `codebase_details.md` with `implementation-readiness-standard.md` | HOLD. 0 Blockers. Every factual code claim checked out. C2a.3a: 3 Majors, 8 Nits. C2a.3b: 2 Majors, 1 Nit |
| `egm-style` | `style.md` | HOLD. C2a.3a: 3 Blockers, 13 Majors, 9 Nits. C2a.3b contradictions reported |

## Consolidated findings and resolution

Each finding below is resolved in "C2a.3a frozen implementation contract (revision 2)".

1. **Two incompatible `_workspace_job` contracts with no precedence statement.** Lines 117 and 141 disagreed. All three reviewers raised this; style rated it a Blocker.
   - Resolution: revision 2 states that it supersedes the earlier text. `_workspace_job(ws)` is unchanged, and the new `_verify_rework_workspace` is defined once, with exact `prepare_sender` and `capture_sender` code.
2. **Which binding identifies the job.** Style rated this a Blocker.
   - Resolution: the job is identified only from the origin binding. The copied binding is compared byte for byte, and its mode must be 0400.
3. **The file allowlist didn't add up.** The text claimed "four named" files and included unnamed tests. Style rated this a Blocker.
   - Resolution: there is now one exact list of 4 source files and 1 test file.
4. **Pre-registration refusal placement was not frozen.** This came from readiness and codebase.
   - Resolution: a refusal table gives each case its location, its code (`NATIVE_EXPERIMENT_REQUEST_SCOPE_CHANGED`) and whether a row is written.
5. **Exception mapping was unspecified.** `ValueError` or `OSError` could escape. This came from readiness.
   - Resolution: the helper normalizes every exception to `Refused(CODE)`. `capture_sender` refusals become `CALL_REFUSED:CODE`.
6. **The TaskRunner entry condition read as either AND or OR, and the `structured.call` behaviour was underspecified.** This came from readiness and codebase.
   - Resolution: exact code is given. The attribute is read with `getattr`, so test doubles keep working. GPU and ordinary CPU regressions are required.
7. **No test file, fixture, expected results or command was named.** All three reviewers raised this.
   - Resolution: a fixture helper using the real `copy_candidate`, the positive and negative matrices, single-mutation negatives and the exact command are now specified.
8. **Width of the revision directory name.** Line 119 said five digits; line 143 said minimum width.
   - Resolution: `R == f"{int(R):05d}"`, `n >= 1`, with no ceiling.
9. **Undefined terms and inconsistent naming.** Examples: `effort`, "state seal equation", "current/previous root", origin/candidate synonyms, and three senses of "original".
   - Resolution: a terms table, exact JSON fields, and `swe2_acceptance.identity` named as the seal function. `state["initial"]` is explicitly not re-derived.
10. **File checks were phrased as applying to directories; owner and umask were undefined.**
    - Resolution: separate directory and file rules, the owner defined as `os.geteuid()`, and a stated umask assumption.
11. **Nits.**
    - "existing" `prepare_sender(origin_ws)` is now labelled as new.
    - The trusted stage lock is named: `swe2_acceptance.lock` at `swe3_phase` line 929.
    - Literal path comparison, without `resolve()`, is stated.
    - The `_workspace_job` line range is corrected to 54–81.
    - The visit ordinal is defined per job and task key.
12. **C2a.3b.** The design contradicts itself (receipt vs native note). Readiness rated this a Blocker.
    - Resolution: C2a.3b is explicitly NOT READY, and the receipt design is withdrawn. Its own contract must freeze the non-batch ordinal rule, the `native_retry.attempt` binding, a no-replacement publication primitive, collision handling, lifecycle notes, files and tests.

## Not adopted

- Codebase Nit 6 suggested reusing `product_job.verify_private_binding` under `_Snapshot.directory` for the origin binding. It was not adopted: `_workspace_job(origin)` already verifies the origin through the existing strict `_Snapshot` read and recheck, so no second implementation is added.

## Owner-constraint check (all reviewers)

- No authority is derived from the copied binding. No gateway, lease or signature is added. Independent inspection and acceptance gates are unchanged.
- The remaining production-behaviour risk was the CPU entry condition. Revision 2 confines it to the CPU profile and requires byte-identical regressions for ordinary CPU jobs and for GPU.

**Next:** one bounded Stage 9 re-audit of revision 2 (EGM allows at most one re-run), then implementation.

## Bounded Stage 9 re-audit of revision 2 (`993c2bcf`)

Fresh `egm-implementation-readiness` and `egm-codebase-details` Goldfish reviewers both returned **HOLD**:
- readiness: 1 Blocker, 6 Majors, 6 Nits;
- codebase: 4 Majors, 6 Nits.

Both confirmed every integration point:
- line references;
- copy marker and progress-root formats;
- the seal and wrapper equations;
- `runner.ws == job["workspace"]`;
- binding mode 0400 kept by `copytree`;
- refusal-row placement;
- test-double compatibility.

Revision 3 resolves the findings:

| Finding | Resolution in revision 3 |
| --- | --- |
| Test harness structure undetermined (Blocker) | New `"rework"` mode of the existing embedded signed script, after `"bind"`/`"restart"`, run from the committed worktree. Exact steps, task ids, fixture values, the mutate/restore rule, a 600 s timeout and a reported case count |
| Capture cases cannot show "no registration" | Separate prepare-stage and capture-stage tables with distinct expected states: registration present for capture, no pins or ledger row, note `refusal_code`, `ValueError` |
| Positive scope equality impossible (cached receipts) | Distinct task ids for each n and role; equality only on static fields |
| "Silent → earlier text applies" re-imports requirements | Revision 3 is complete; an explicit disposition list covers `load_order`, complete binding values, canonical origin, origin bytes and the selected candidate |
| Parse/read bound (16 KiB default would refuse real wrappers) | `_rework_read` uses `MAX_BYTES` for read and parse; the fixture's independent-review wrapper is larger than 16 KiB |
| `D/stages` unchecked | Added to checks 2 and 7 |
| Regression "identical bytes" not executable | Replaced by a `_native_entry` unit truth table plus the ordinary `origin_ws` `None` assertion; `structured.py` is no longer changed |
| Command incomplete (skips, variables, SDD-1, commit) | Full procedure: environment, clean-commit precondition, junit zero-skip assertion for grouped admission, SDD-1 |
| Nits | `BINDING` constant; named `_rework_read`/`_rework_dir`; `_revision` reused for files and directories; `os.getuid()` as in existing custody code; P9 missing copied binding; K3 location corrected; P1 description; non-string registration values refused before `Path()` |

The EGM re-audit allowance is used. Revision 3 proceeds to implementation. The fresh Goldfish source review of the exact implementation commit is the next independent gate.
