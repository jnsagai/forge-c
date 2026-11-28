# Implementation plan

## Source and worktree

The feature branches from the published L52Q runtime `a3f88c663da6703aa39f278169031926a76d681f` on `fix/omniverse-qwen-maintainer`. The evidence commit `5ec60cbd1dde6aaf225ecea447efaf5bb5832462` contains the November 28 export on an older source line. Use the supplied feature branch for offline implementation. When the owner checkout is available, compare the actual installed service and its source with this branch. The report names `5ee782fcabbf614776f38740f2c1ea2e6c9768ea` for L52T. Later operator changes may be present. Transfer the feature commits to an isolated worktree based on that checkout and rerun affected tests there before proposing a native run.

## Integration points

Paths below are relative to `factory/python/forge_factory/`. Verify actual callers on the implementation revision.

| Existing component | Work |
| --- | --- |
| `modelservice/maintenance.py` and `afo/maintainer.py` | Trace agent exit, receipt lookup and the quarantine decision. Use `process_case`, the existing submit intent, receipt reader, lock, commit validation and rework flow. Classify file absence, input rejection and integrity errors explicitly. Retain the minimum evidenced checkpoint before cleanup. |
| `mcp/servers/maintainer.py` and `afo/maintenance_rework.py` | Capture the real `submit_candidate` result at its existing boundary. Supply validated, bounded feedback at the point the next attempt reads it. Reconcile exact requests only. A digest alone cannot reconstruct missing inputs. |
| `afo/line_conductor.py`, `afo/line_verified_causes.py`, `reliability/capa.py`, `reliability/reproduce.py` | Follow the failure from the gate through the actual observing service into CAPA effectiveness. Preserve source and route evidence. Reuse independent frozen-reproducer execution and its presence, absence and error results. Distinguish a new cause, a confirmed recurrence and an inconclusive replay. |
| Owner importer, deployer and observer | Locate the writer and reader of the owner disposition using the export catalog and installed revision. Reuse the existing proposal and import records. Expose an explicit refusal or missing confirmation and reconcile late records idempotently. If a host adapter is outside the published checkout, implement and test the versioned boundary and identify the unverified host integration. |
| Local model service, role configuration and bounded work orders | Keep the selected maintenance author. Only route an eligible engineering disagreement to the existing second local model, with read-only diagnostic scope. Run this after the deterministic milestones pass. |

## Evidence contract

These are logical fields. Reuse compatible fields in existing records before introducing a format or table.

- For an attempt, retain the case or CAPA, sealed order, revision and input digest, attempt and proposal IDs, producer state, last evidenced step, machine-readable disposition, time and artifact references. When applicable capture the candidate hash, receipt or intent identity, refusing field and bounded reason. Separate the failure to restore the GPU window from a submission outcome.
- For recurrence, retain the gate and phase, originating rule and referenced targets, scoped source and baseline, registered reproducer and independent result. A per-occurrence identity includes the order and revision. Cross-run matching uses the target, failure semantics and replay evidence across those different occurrences.
- For promotion, retain the original candidate, line-side decision, owner import acknowledgment or refusal, imported commit, deploy decision and successor replay. Join a late owner acknowledgment to the same record without creating a duplicate deploy or changing history. Keep author provenance on each step.
- Retain only allowed technical facts. Store large artifacts using the existing sealed case mechanism. Use references or hashes in summaries. Record an absent field in legacy data as unknown. A verified completed observation of no calls may support a stronger conclusion.

## Recovery decisions

| Evidence at the last step | Controller action |
| --- | --- |
| Metadata rejected, candidate intact | Return the exact field failure and retry only the existing submission with corrected metadata and the same candidate. Validate corrections under the existing broker contract. |
| Authorized intent and exact existing matching commit, receipt incomplete | Wait for producer quiescence, reconcile through the broker, validate and emit one logical receipt. On a second invocation return the same result. |
| Receipt mismatch, concurrent active producer or insufficient legacy evidence | Preserve the candidate and recorded facts. Wait on a known active producer or report the specific unresolved condition. |
| Independently verified engineering defect with available source | Use a targeted candidate from the last validated checkpoint. If repeated and budget remains, allow one distinct Ornith hypothesis. Faults in the checker go to factory maintenance. Missing upstream decisions go to the responsible input owner. |
| Owner guard refusal or missing acknowledgment | Persist the actual status and reconcile using the same proposal identity. Eligibility does not authorize import or deployment. |

For the dual-model experiment, compare Qwen-only with Qwen plus one selective Ornith diagnosis on matched frozen cases. Hold the source, verifier, budget, time accounting and acceptance policy fixed. Record false acceptance, independent fixes, end-to-end completion and GPU-hours including model swaps where measurable. Retain single-model operation when the alternate is unavailable.
