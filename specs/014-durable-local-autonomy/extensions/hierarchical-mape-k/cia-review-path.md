# CIA independent review path: starvation and per-line reviewer heartbeats

**Status:** frozen design, revision 2. Revision 1 (`b07b63e0`) resolved the Stage 9 readiness HOLD on revision 0 (`c2ebed34`). The bounded re-audit of revision 1 held on 3 Majors and 6 Nits. Revision 2 resolves those, as listed under "Resolution of the revision 1 re-audit". The re-audit allowance is used; the independent source review of the implementation is the next gate.

## Problem (observed 2026-12-18)

Read-only analysis of the deployed CIA (`continuous_improvement.py` at `16930962`) and of this module at PR #59 found:

1. **Starvation.** `Store.review` selects the oldest 20 proposals not yet reviewed by the role (`ORDER BY rowid LIMIT 20`). It then skips (`continue`) proposals whose line the reviewer does not cover, and proposals whose decision is deferred (`None`). 36 `omniverse2` proposals are queued, so both deployed reviewers stay at "pending 20" and never reach newer proposals of any line. The same blockage happens when 20 older deferred proposals of a covered line exist.
2. **Report proposals crash the deployed maintainer.** The deployed `review_proposal` reads `evidence["samples"]` for every maintainer decision. A `ten-minute-report` brief created by `record_report` has no `samples`, so the deployed build raises `KeyError('samples')`.
3. **One heartbeat per role.** Each reviewer config has one `heartbeat` file and a `lines` list. Nothing binds a heartbeat to a single line, and nothing prevents both roles from naming the same file.

## Design

**D1. No proposal can block another; a pass writes at most 20 receipts (fixes 1).**
- `Store.review` fetches all proposals that do not yet have a receipt from this role, in ascending `rowid` order. The query has no `LIMIT`.
- It verifies `digest(body) == id` for every fetched row, of every line, and raises `ValueError("Sealed proposal changed")` exactly as today. Tamper detection is therefore unchanged.
- It evaluates the proposals whose line has a usable heartbeat (D3), oldest first, until it has written 20 receipts. It then only counts the rest of them. It skips proposals of other lines.
- The 20-row `LIMIT` is removed from the query. **Amended 2026-12-23:** one pass now writes at most 20 receipts (`REVIEWS_PER_PASS`). Only proposals on lines the reviewer observes, and that it can decide, count toward it. Proposals for other lines and deferred proposals never use it up, so no proposal can block a newer one. The rest wait for the next pass and are included in the returned count. Both reviewers are fixed rules and call no model, so a long queue cannot load the local model. A pass over 4,000 deferred proposals took 0.6 s on a laptop, against a 30 s poll interval.

**D2. Report proposals (fixes 2 by deployment).** This module's `review_proposal` returns for `REPORT_RULE` before it reads `samples` or `rule["seconds"]`: the supervisor at lines 544–545 and the maintainer at lines 546–551. No code change is needed here. Deploying this module replaces the deployed build that raises `KeyError('samples')`. A regression test (V7) pins the behaviour through the real report flow.

**D3. Per-line heartbeats, validated at startup (fixes 3).**

`reviewer_heartbeats(config, role) -> dict[str, str]` validates one role's entry and returns its line-to-path mapping. It raises `ValueError` in each of these cases:
- `config["sources"]` is missing or not a dict;
- the reviewer entry is not a dict;
- the entry's key set is neither exactly `{"heartbeats"}` (per-line form) nor exactly `{"heartbeat", "lines"}` (legacy form).

**Per-line form:** `heartbeats` must be a non-empty dict.

**Legacy form:** `lines` must be a list with exactly one string entry, and the form resolves to `{lines[0]: heartbeat}`.

For every resulting `(line, path)`, all of the following must hold:
- `identifier(line) == line`;
- `line in config["sources"]`;
- `type(path) is str`, and the path is not empty.

**Uniqueness across the whole reviewer set.** `validate_reviewers(config)` calls `reviewer_heartbeats` for both roles. It then requires every heartbeat path, across both roles and all lines, to be distinct after `Path(path).expanduser().resolve(strict=False)`. One file therefore backs exactly one role on exactly one line.

**Where validation runs.**
- `read_config` calls `validate_reviewers(config)`, so an invalid config fails before any command runs.
- `Store.review` obtains its mapping only through `reviewer_heartbeats(config, role)`.

The checked-in `config/factory/continuous-improvement.json` stays unchanged and valid: legacy form, `twin` only, distinct paths. The deployed user configuration has the same shape.

**D4. Reading heartbeats.** At the start of each pass, `Store.review` reads every configured line's heartbeat once.

A line is **usable** when:
- `read_json` succeeds;
- `fresh(updated_at, now)` holds;
- `identifier(status)` is truthy.

A line is **unusable**, and is skipped for this pass, when:
- the read raises `OSError` (any kind, including not found), `ObservationUnavailable` (too large, not an object) or `ValueError` (malformed JSON);
- the heartbeat is stale;
- the status is invalid.

If no configured line is usable, the pass raises `ObservationUnavailable("REVIEWER_HEARTBEAT_STALE")`. The reviewer service reports `type(exc).__name__` as its `reason`. For the legacy form, an unusable heartbeat therefore now reports `ObservationUnavailable`, where it used to report the raw `FileNotFoundError`, `PermissionError` or `JSONDecodeError`. (Erratum after source review: an earlier wording named the exception message instead of the reported type.) D1's evaluation order and D5's `pending` meaning also change. Every receipt cites the heartbeat state read at the start of the pass, through `reviewer_state` and `reviewer_heartbeat`.

**D5. Return value.** `Store.review` returns an `int`: the number of proposals on usable lines that still have no receipt from this role after the pass. These are the deferred ones and, when the pass reached its limit, the ones waiting for the next pass. A waiting proposal becomes a deferred one if the observed order changes first. Proposals on unusable lines and on uncovered lines are not counted. The reviewer service already reports this value as `pending`.

**D6. Receipts and independence.** The receipt keys stay exactly the nine current fields, so `validate_qualification_consensus` continues to accept them. A heartbeat is consulted only for proposals of the line it is configured for, and D3 forbids sharing a path across lines or across roles. A reviewer that does not observe a line never writes a receipt for it.

## Out of scope: CIA proposal `af66a01a…`

`af66a01a…` is an `omniverse2` `ten-minute-report` proposal about the production TIM run. It can be approved only when a Supervisor and a Maintainer that genuinely observe that production order and its Fabro run write their own heartbeats. No such reviewer heartbeat exists on Omniverse2 today.

This design does not create one. Deriving one from production state, or from the isolated qualification lane, would misrepresent who observed what. Separating isolated-lane evidence from production `omniverse2` evidence would need a lane key, a heartbeat schema and an order/run binding for isolated evidence. Those belong to the C2c paired-runner contract.

Until then:
- `af66a01a…` stays `AWAITING_INDEPENDENT_REVIEWS`;
- HM-T07 records CIA consensus as an open prerequisite;
- no receipt is inserted by hand.

## Files

- `factory/python/forge_factory/lrtx/continuous_improvement.py`: `reviewer_heartbeats`, `validate_reviewers`, `read_config`, `Store.review`.
- `factory/python/tests/test_continuous_improvement.py`: new tests V1–V8.
- `docs/continuous-improvement-agent.md`: deploy step 2 describes both reviewer forms, one line per heartbeat path, and globally distinct paths.
- `config/factory/continuous-improvement.json` is not changed.

## Deployment precondition

Before the local CIA services restart on the new module, the new `read_config` runs against the deployed user configuration (`~/.config/forge-c/continuous-improvement.json`), and its result is recorded.

If it raises, nothing restarts. All three services read the config at startup and restart automatically, so an invalid config would make them crash-loop. A legacy entry with several lines must first be rewritten in the per-line form, with one distinct, genuinely observing heartbeat file per line. The current deployed configuration has one line per role and distinct paths, so it needs no migration.

## Verification

Each case uses the existing `setup` fixture, real `watch`/`propose` (or `record_report`/`assess_report`/`propose`), and real `Store.review`:

- **V1. Other lines do not count.** 25 older `omniverse2` proposals, then one newer `twin` proposal for the heartbeat's order and run. One supervisor pass writes the `twin` receipt (`AGREE`) and returns 0. The deployed ascending 20-row cap fails this case. Each proposal varies its order, which gives it a distinct identity.
- **V2. Deferred proposals do not starve.** Two cases:
  - 25 older `twin` proposals for other orders, then one newer current-order proposal. One pass writes `AGREE` for the newer proposal and returns 25. This fails the deployed ascending cap.
  - One older current-order proposal, then 25 newer deferred proposals. One pass writes `AGREE` for the older proposal and returns 25. This fails a newest-first cap.

  Deferred proposals have no `reviews` row.
- **V3. Per-line isolation.** The supervisor has `heartbeats = {"twin": fresh A, "omniverse2": stale B}`. A is fresh and observes order `WO-001` and run `RUN-001`. Both a `twin` proposal and an `omniverse2` proposal are sealed for exactly `WO-001`/`RUN-001`. One pass reviews only the `twin` proposal and returns 0, and the `omniverse2` proposal has no receipt. Using A for the `omniverse2` proposal would fail this.
- **V4. One unusable line.** The `omniverse2` path points to a missing file and `twin` is fresh. The `twin` proposal is reviewed, the pass returns 0, and no exception is raised. A malformed `omniverse2` file behaves the same way.
- **V5. No usable line.** All configured heartbeats are stale or missing, so `review` raises `ObservationUnavailable("REVIEWER_HEARTBEAT_STALE")`.
- **V6. Configuration validation.** `read_config` raises `ValueError` for each of:
  - a missing `sources` or a non-dict `sources`;
  - a non-dict reviewer entry;
  - an empty `heartbeats` or a non-dict `heartbeats`;
  - `heartbeats` with `heartbeat`, or `heartbeats` with `lines`;
  - a non-identifier line, or a line not in `sources`;
  - an empty path, or a non-string path;
  - two lines of one role sharing a path;
  - a legacy `lines` that is not a list, is empty, or has 2 entries;
  - legacy without `heartbeat`;
  - the same path used by both roles on one line;
  - the same path used by one role on `twin` and the other role on `omniverse2`;
  - a `..` alias of another role's path.

  The checked-in config is accepted, and `reviewer_heartbeats` returns `{"twin": <its path>}` for each role.
- **V7. Report proposal reaches a maintainer decision.** Run `record_report` (line `twin`, order `WO-001`, run `RUN-001`, one SHA-256 evidence reference), then `assess_report` with `OPPORTUNITY`, then `propose`. A maintainer pass with the fixture heartbeat (`WO-001`/`RUN-001`) writes `AGREE`. In a separate store with no evidence reference, the decision is `DECLINE`; separate stores avoid the existing duplicate-report refusal. Both passes return 0, and neither raises `KeyError`.
- **V8. Existing tests still pass.** All existing tests in `test_continuous_improvement.py` pass unchanged. That includes `test_local_reviewers_cannot_approve_an_omniverse_case`, the cross-line guard.

The command runs on Omniverse2 under the PR #59 qualification environment:

```bash
python -B -m pytest -q factory/python/tests/test_continuous_improvement.py
python -B tests/spec/validate_design.py   # repository static regression (validates specs/002), not this change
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

## Resolution of the revision 1 re-audit

| Finding | Resolution |
| --- | --- |
| Major 1: a path can be shared across roles and lines; paths are compared textually | `validate_reviewers` requires globally distinct paths after `expanduser().resolve(strict=False)`; V6 cross-role/cross-line and `..` cases |
| Major 2: V1/V2 do not recreate the observed starvation | V1 and V2 put the reviewable proposal after 25 older skipped or deferred rows (deployed ordering); V2 keeps the newest-first case |
| Major 3: deployed config not covered | Deployment precondition section; docs added to Files; current deployed config verified single-line with distinct paths |
| Nit 1: legacy-visible differences | Listed in D4 |
| Nit 2: `REVIEW_BATCH` | Removed |
| Nit 3: validation placement | `reviewer_heartbeats` per role, `validate_reviewers` in `read_config`, `Store.review` uses `reviewer_heartbeats` |
| Nit 4: type checks | Listed in D3, tested in V6 |
| Nit 5: construction details | V7 uses separate stores; V1/V2 vary the order; V4 asserts the return value |
| Nit 6: unrelated static check; blind-line signal | The command is labelled as a repository regression. A signal for an unusable line is a recorded residual: the service still reports `REVIEWING` |
