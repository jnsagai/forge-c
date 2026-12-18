# CIA independent review path: starvation and per-line reviewer heartbeats

**Status:** frozen design, revision 1. It resolves the Stage 9 readiness HOLD on revision 0 (`c2ebed34`): 2 Blockers, 7 Majors and 4 Nits, listed under "Resolution of revision 0 findings". It needs a bounded Stage 9 re-audit before implementation.

## Problem (observed 2026-12-18)

Read-only analysis of the deployed CIA (`continuous_improvement.py` at `16930962`) and of this module at PR #59 found:

1. **Starvation.** `Store.review` selects the oldest 20 proposals not yet reviewed by the role (`ORDER BY rowid LIMIT 20`). It then skips (`continue`) proposals whose line the reviewer does not cover, and proposals whose decision is deferred (`None`). 36 `omniverse2` proposals are queued, so both deployed reviewers stay at "pending 20" and never reach newer proposals of any line. The same blockage happens when 20 older deferred proposals of a covered line exist.
2. **Report proposals crash the deployed maintainer.** The deployed `review_proposal` reads `evidence["samples"]` for every maintainer decision. A `ten-minute-report` brief created by `record_report` has no `samples`, so the deployed build raises `KeyError('samples')`.
3. **One heartbeat per role.** Each reviewer config has one `heartbeat` file and a `lines` list. Nothing binds a heartbeat to a single line, and nothing prevents both roles from naming the same file.

## Design

**D1. No cap; every covered proposal is evaluated on every pass (fixes 1).**
- `Store.review` fetches all proposals that do not yet have a receipt from this role, in ascending `rowid` order. The query has no `LIMIT`.
- It verifies `digest(body) == id` for every fetched row, of every line, and raises `ValueError("Sealed proposal changed")` exactly as today. Tamper detection is therefore unchanged.
- It evaluates every proposal whose line has a usable heartbeat (D3) and skips the others.
- `REVIEW_BATCH` and the 20-row limit are removed. Evaluation is pure; the only per-proposal cost is one `brief()` read. No proposal can block any other, older or newer.

**D2. Report proposals (fixes 2 by deployment).** This module's `review_proposal` returns for `REPORT_RULE` before it reads `samples` or `rule["seconds"]`: the supervisor at lines 544–545 and the maintainer at lines 546–551. No code change is needed here. Deploying this module replaces the deployed build that raises `KeyError('samples')`. A regression test (V7) pins the behaviour through the real report flow.

**D3. Per-line heartbeats, validated at startup (fixes 3).** A reviewer entry has exactly one of two forms:
- **Per-line form:** `{"heartbeats": {line: path}}`. The mapping is non-empty. Each key is an `identifier()` and a key of `config["sources"]`. Each path is a non-empty string. No two lines share a path.
- **Legacy form:** `{"heartbeat": path, "lines": [line]}`. The `lines` list has exactly one entry, which is an `identifier()` and a key of `config["sources"]`. The path is a non-empty string. It resolves to `{line: path}`.

Rejected configurations:
- `heartbeats` together with `heartbeat` or `lines`;
- any other key combination;
- legacy `lines` with more than one entry;
- the same expanded path used for one line by both roles, compared after `Path(path).expanduser()`.

`read_config` validates all of this through `reviewer_heartbeats(config, role) -> dict[str, str]` and raises `ValueError` before the service starts. The checked-in `config/factory/continuous-improvement.json` (legacy form, `twin` only, distinct paths) is unchanged and remains valid.

**D4. Reading heartbeats.** At the start of each pass, `Store.review` reads every configured line's heartbeat once.

A line is **usable** when:
- `read_json` succeeds;
- `fresh(updated_at, now)` holds;
- `identifier(status)` is truthy.

A line is **unusable**, and is skipped for this pass, when:
- the read raises `OSError` (any kind, including not found), `ObservationUnavailable` (too large, not an object) or `ValueError` (malformed JSON);
- the heartbeat is stale;
- the status is invalid.

If no configured line is usable, the pass raises `ObservationUnavailable("REVIEWER_HEARTBEAT_STALE")`. For the legacy form, a missing heartbeat file therefore now reports `REVIEWER_HEARTBEAT_STALE` instead of `FileNotFoundError`. That is the only legacy-visible difference besides D1. Every receipt cites the heartbeat state read at the start of the pass, through `reviewer_state` and `reviewer_heartbeat`.

**D5. Return value.** `Store.review` returns an `int`: the number of proposals on usable lines that still have no receipt from this role after the pass, i.e. the deferred ones. Proposals on unusable lines and on uncovered lines are not counted. The reviewer service already reports this value as `pending`.

**D6. Receipts and independence.** The receipt keys stay exactly the nine current fields, so `validate_qualification_consensus` continues to accept them. A heartbeat is consulted only for proposals of the line it is configured for, and D3 forbids sharing a path across lines or across roles. A reviewer that does not observe a line never writes a receipt for it.

## Out of scope: CIA proposal `af66a01a…`

`af66a01a…` is an `omniverse2` `ten-minute-report` proposal about the production TIM run. It can be approved only when a Supervisor and a Maintainer that genuinely observe that production order and its Fabro run write their own heartbeats. No such reviewer heartbeat exists on Omniverse2 today.

This design does not create one. Deriving one from production state, or from the isolated qualification lane, would misrepresent who observed what. Separating isolated-lane evidence from production `omniverse2` evidence would need a lane key, a heartbeat schema and an order/run binding for isolated evidence. Those belong to the C2c paired-runner contract.

Until then:
- `af66a01a…` stays `AWAITING_INDEPENDENT_REVIEWS`;
- HM-T07 records CIA consensus as an open prerequisite;
- no receipt is inserted by hand.

## Files

- `factory/python/forge_factory/lrtx/continuous_improvement.py`: `reviewer_heartbeats`, `read_config` validation, `Store.review`.
- `factory/python/tests/test_continuous_improvement.py`: new tests V1–V8.
- `config/factory/continuous-improvement.json` is not changed.

## Verification

Each case uses the existing `setup` fixture, real `watch`/`propose` (or `record_report`/`assess_report`/`propose`), and real `Store.review`:

- **V1. Other lines do not count.** One older `twin` proposal for the heartbeat's order and run, followed by 25 newer `omniverse2` proposals. One supervisor pass writes the `twin` receipt (`AGREE`) and returns 0. A 20-row cap that counts other lines would fail this.
- **V2. Deferred proposals do not starve older ones.** One older `twin` proposal for the current order, followed by 25 newer `twin` proposals for other orders. One pass reviews the older proposal (`AGREE`). The 25 deferred proposals have no `reviews` row. The pass returns 25. A newest-first cap of 20 would fail this.
- **V3. Per-line isolation.** The supervisor has `heartbeats = {"twin": fresh A, "omniverse2": stale B}`. A is fresh and observes order `WO-001` and run `RUN-001`. Both a `twin` proposal and an `omniverse2` proposal are sealed for exactly `WO-001`/`RUN-001`. One pass reviews only the `twin` proposal and returns 0, and the `omniverse2` proposal has no receipt. Using A for the `omniverse2` proposal would fail this.
- **V4. One unusable line.** The `omniverse2` path points to a missing file and `twin` is fresh. The `twin` proposal is reviewed and no exception is raised.
- **V5. No usable line.** All configured heartbeats are stale or missing, so `review` raises `ObservationUnavailable("REVIEWER_HEARTBEAT_STALE")`.
- **V6. Configuration validation.** `read_config` raises `ValueError` for each of:
  - an empty `heartbeats`;
  - `heartbeats` with `heartbeat`;
  - `heartbeats` with `lines`;
  - a non-identifier line;
  - a line that is not in `sources`;
  - an empty path;
  - two lines sharing a path;
  - legacy `lines` with 2 entries;
  - legacy without `heartbeat`;
  - the same path for both roles on one line.

  The checked-in config is accepted, and `reviewer_heartbeats` returns `{"twin": <its path>}` for each role.
- **V7. Report proposal reaches a maintainer decision.** Run `record_report` (line `twin`, order `WO-001`, run `RUN-001`, one SHA-256 evidence reference), then `assess_report` with `OPPORTUNITY`, then `propose`. A maintainer pass with the fixture heartbeat (`WO-001`/`RUN-001`) writes `AGREE`. Without the evidence reference, the decision is `DECLINE`. No `KeyError` is raised.
- **V8. Existing tests still pass.** All existing tests in `test_continuous_improvement.py` pass unchanged. That includes `test_local_reviewers_cannot_approve_an_omniverse_case`, the cross-line guard.

The command runs on Omniverse2 under the PR #59 qualification environment:

```bash
python -B -m pytest -q factory/python/tests/test_continuous_improvement.py
python -B tests/spec/validate_design.py
```

Deployment to the local CIA services (`forge-continuous-improvement`, `forge-continuous-improvement-review@{supervisor,maintainer}`) follows only after:
- independent source review;
- these tests passing;
- a backup of the deployed module.

Deployment changes no production line, GPU or owner gate.

## Resolution of revision 0 findings

| Finding | Resolution |
| --- | --- |
| B1: newest-first cap starves older proposals | D1 removes the cap and evaluates every covered proposal in each pass; V2 |
| B2: D4 is not expressible and needs misrepresenting heartbeats | `af66a01a…` is declared out of scope with the reason; the isolated-lane binding moves to C2c |
| M1: `pending` undefined | D5 formula; asserted in V1–V3 |
| M2: SQL or Python filter; digest scope | Python loop; every fetched row's digest is checked (D1) |
| M3: config schema and validation | D3 forms, rejections and startup validation; V6 |
| M4: error taxonomy and "exactly as before" | D4 taxonomy, one read per pass, and the stated legacy difference; V4, V5 |
| M5: cross-line and cross-role reuse | D3 requires one line per path and distinct role paths; D6; V3, V6 |
| M6: weak verification cases | V1–V3 rebuilt to fail for the named defects; V4–V6 added; V8 names the guard |
| M7: D2 test not constructible | V7 uses the real report flow and states the expected decisions |
| N1, N2: stale citations; `KeyError('samples')` | Corrected in Problem item 2 and D2 |
| N3: receipt key set | D6 |
| N4: checked-in config | Files section: unchanged; covered by V6 |
