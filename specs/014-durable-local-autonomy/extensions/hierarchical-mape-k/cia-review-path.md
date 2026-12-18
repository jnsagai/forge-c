# CIA independent review path for isolated native qualification (HM-T07 prerequisite)

**Status:** proposed design, revision 0. It needs an EGM Stage 9 readiness review before implementation.

## Problem (observed 2026-12-18)

EXP-001 cannot be authorized until the signed consensus snapshot holds genuine Supervisor and Maintainer `AGREE` receipts for CIA proposal `af66a01a…`. That proposal targets the `omniverse2` line, rule `ten-minute-report`, scope `ISOLATED_QUALIFICATION`. Its reviews are still `{}`. Read-only analysis of the deployed CIA (`continuous_improvement.py` at `16930962`; the same logic is at PR #59 lines 461–552) found three defects and one missing path:

1. **Starvation.** `Store.review` selects the oldest 20 proposals not yet reviewed by the role (`ORDER BY rowid LIMIT 20`), then `continue`s past those whose line the reviewer does not cover. 36 `omniverse2` proposals are queued, so both deployed reviewers stay at "pending 20" and never reach newer proposals of any line.
2. **Missing rule interval (deployed build only).** The deployed `review_proposal` evaluates `rule["seconds"]` for the maintainer. `RULES["ten-minute-report"]` has no `seconds`, so a proposal with at least 3 samples raises `KeyError` instead of being reviewed.
3. **One heartbeat per role.** Each reviewer config has one `heartbeat` file and a `lines` list, so a role cannot observe two lines through their own sources. The deployed reviewers cover only `twin`.
4. **No reviewer observes the isolated qualification lane.**
   - Omniverse2's production line conductor (OBSERVE) holds TIM r24 only as the stale PARKED issue `SUP-8b793f0fa3`, and the production maintainer has no current involvement.
   - An `ISOLATED_QUALIFICATION` proposal is about the private CPU experiment, not production.
   - Mapping production state into a heartbeat that "observes" the proposal's order would misrepresent it. Copying, relabelling or fabricating heartbeats is forbidden.

## Design

- **D1 (fixes 1).** `Store.review` iterates the role's unreviewed proposals newest first (`ORDER BY rowid DESC`), skips other lines without counting them, and evaluates at most 20 proposals whose line the role covers. The heartbeat's `pending` reports that count. A deferred decision (`None`) still leaves the proposal pending, but it can no longer block newer ones.
- **D2 (fixes 2).** No new code is needed. PR #59 (`review_proposal`, lines 543–550) already returns for `REPORT_RULE` before it reads `rule["seconds"]`; the `KeyError` exists only in the deployed build `16930962`, which predates that change. Deploying PR #59's module resolves it, and a regression test pins it: a report proposal with 3 samples must produce no `KeyError`.
- **D3 (fixes 3).** The reviewer config gains an optional `heartbeats: {line: path}` mapping. The existing `heartbeat` plus `lines` form stays valid and means `{line: heartbeat for line in lines}`. For each proposal, `Store.review` reads the heartbeat of that proposal's line. A stale or missing heartbeat for one line skips that line only; it raises `REVIEWER_HEARTBEAT_STALE` only when every configured line is stale.
- **D4 (addresses 4).** This design does NOT create an Omniverse2 production reviewer heartbeat. The isolated qualification lane gets its own reviewer heartbeats, written by the existing role processes of that lane (the C2c paired runner's supervisor and maintainer ownership, through the existing Line controller and ACT owner) under their own observed state. Until C2c exists, `af66a01a…` stays `AWAITING_INDEPENDENT_REVIEWS`, and HM-T07 records CIA consensus as an open prerequisite. No receipt is inserted by hand.

## Files

- `factory/python/forge_factory/lrtx/continuous_improvement.py`
- `factory/python/tests/test_continuous_improvement.py`

## Verification

- A store with 25 older proposals for another line plus one newer proposal for the covered line → that proposal is reviewed in one pass.
- 21 deferred same-line proposals plus one newer one → the newer one is reviewed.
- A maintainer review of a ten-minute-report proposal with 3 samples returns a decision; it never raises `KeyError`.
- A per-line heartbeat: line A fresh and line B stale → only line A is reviewed. The legacy config form behaves exactly as before.
- All existing `test_continuous_improvement.py` tests pass.

Deployment to the local CIA services happens only after Goldfish source review and these tests pass. It changes no production line, GPU or owner gate.
