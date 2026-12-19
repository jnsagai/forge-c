# C2a.6 source review — read-only arm request accounting aggregation

Contract: C2a.6 revision 3 (`7e83c391`). Reviewer: fresh `egm-codebase-details` (Goldfish), read-only.

## Round 1 — implementation `3f6c1dda`: ACCEPT, 7 Nits

The reviewer confirmed conformance:
- steps 0–11 and the constants;
- `_refusal_code` and its order;
- the not-started checks 1–9;
- the step 8/9 tables;
- X0–X5;
- the `_combine` keys and where each reason is recorded;
- the read-only path;
- both refactors behaviour-preserving (`_liveness` verbatim; `check_binding=True` byte-equivalent).

The five implementer-declared deviations were accepted.

Coverage gaps fixed in `9b2dda52`:
- isolating tests for the `_not_started_job` sub-checks;
- every output field pinned, with non-zero scenarios (tests 32, 33);
- an isolating X5 REVISE case (`X5-result`, test 36);
- a `VERIFIED`-outcome guard in `_native_job` (test 37).

The implementer's mutation check grew from 14/14 to 33/33 caught.

## Round 2 — `9b2dda52`: ACCEPT

Two new Nits, carried:
- a non-VERIFIED authority result leaves `authority` empty. This is recorded as implementer deviation 6.
- the fixture's mission wrapper `charge` equals its `reserved_tokens`, so a swap of those two per-job information fields is undetected. A test-only fix is carried to the next C2a slice.
