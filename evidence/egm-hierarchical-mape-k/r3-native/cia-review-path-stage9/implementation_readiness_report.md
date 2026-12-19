# CIA review path: Stage 9 implementation readiness

## Revision 0 (`c2ebed34`): HOLD

The reviewer was a fresh `egm-implementation-readiness` reviewer with Read, Grep and Glob only, given the target, the code it changes, its tests and the checked-in config. It found 2 Blockers, 7 Majors and 4 Nits.

**Blockers**
- **B1.** A newest-first ordering with a 20-proposal cap only moves the starvation onto older proposals, because deferred proposals never get a receipt.
- **B2.** The isolated-lane reviewer route (D4) cannot be expressed with per-line keys. It would either never approve, or need a heartbeat that copies production order and run IDs.

**Majors**
- **M1.** The `pending` return value is undefined.
- **M2.** It is undecided whether the line filter runs in SQL or Python, and which rows get the digest check.
- **M3.** The config schema, precedence and validation are unspecified.
- **M4.** The stale/missing error taxonomy is incomplete, and the claim that the legacy form behaves "exactly as before" contradicts D1.
- **M5.** Nothing prevents reusing one heartbeat across lines or across roles.
- **M6.** Several verification cases would pass with a defective implementation.
- **M7.** The D2 regression test cannot be built as described.

**Nits**
- **N1.** Line citations are stale.
- **N2.** The deployed build raises `KeyError('samples')`, not `KeyError('seconds')`.
- **N3.** The design should freeze the receipt key set.
- **N4.** The design does not say whether the checked-in config changes.

The reviewer confirmed the D2 claim against the code.

Revision 1 resolves each finding. Its "Resolution of revision 0 findings" table maps every finding to its resolution.

## Bounded re-audit of revision 1 (`b07b63e0`): HOLD

A fresh readiness reviewer found 0 Blockers, 3 Majors and 6 Nits. All revision 0 findings were resolved, or partly resolved where the Majors below say so.

**Majors**
- **Major 1.** One heartbeat path could be shared across roles and lines, and paths were compared textually.
- **Major 2.** V1 and V2 did not recreate the observed starvation, because in both the reviewable proposal was the oldest row.
- **Major 3.** The deployed user configuration and the operator documentation were not covered. All three services validate the config at startup and would crash-loop on a rejected one.

**Nits**
- The legacy-visible differences were listed incompletely.
- `REVIEW_BATCH` was named but does not exist in the code.
- Where validation runs was not decided.
- The type checks were not specified.
- Test construction details were missing.
- The static-check command does not test this change.

Revision 2 resolves each finding. See "Resolution of the revision 1 re-audit" in the design. The re-audit allowance is used, so the independent source review of the implementation is the next gate.
