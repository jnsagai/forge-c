# C2a.6 Stage 9 implementation readiness — read-only arm request accounting aggregation

Contract: `native-experiment-accounting.md` § "C2a.6 — Read-only arm request accounting aggregation".
Reviewers: fresh `egm-implementation-readiness` and `egm-codebase-details` (Goldfish; task, target and code paths only), read-only, one bounded re-audit each.

## Revision 1 (`d956e611`): HOLD (both)

- Readiness: 3 Majors, 11 Nits.
- Codebase: 6 Majors, 10 Nits.

The reviewers confirmed three points: one durable binding owner per order (D2), the cross-check rules X1–X5, and the `LOCAL_LAUNCH_NOT_STARTED` proof.

Main Majors:
- the `_liveness` extraction dropped a local still in use;
- the `binding` keyword collided with a local variable;
- test 21 contradicted step 6;
- the gateway route list in Q5 was incomplete;
- the `NOT_DISPATCHED` settlement was unhandled;
- no test covered the not-started owner;
- recovery attempts (`checkpoints.new_attempt`) had a payload that C2a.2 refuses;
- the `_combine` result shape was undefined.

## Revision 2 (`ba5093e4`): bounded re-audit HOLD (both)

All revision 1 Majors were resolved in substance. New Majors:
- step 3 read `recovery_plan_id` with a KeyError (both reviewers);
- a test 27 fixture overwrote the attempt record;
- D6's code basis was wrong.

## Revision 3 (`7e83c391`): proceeds under the bounded rule

Revision 3 resolves every finding, recorded in the contract's resolution tables:
- `record.get` for `recovery_plan_id`;
- fixture attempt-record discipline;
- `JOB_NOT_DISPATCHED` restated as a quality-first policy choice with accurate code facts;
- the X0 short-circuit, and X5 accepting the status-derived fallback;
- `_combine` copies its input;
- an arm-level `RECOVERY_ATTEMPT`;
- an absent evidence directory must remain absent.
