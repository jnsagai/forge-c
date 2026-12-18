# C2a.5a source review — sealed historical authority at native binding

Contract: `native-experiment-accounting.md` § "C2a.5a — Sealed historical authority at native binding", revision 3 (`e9cb786d`).
Reviewer: fresh `egm-codebase-details` (Goldfish; task, target and code paths only), read-only.

## Round 1 — implementation `2bd60aa2`: HOLD

| # | Severity | Finding | Resolution in `691d0b0a` |
|---|----------|---------|--------------------------|
| 1 | Blocker | Grouped admission receipt assertion in `fixture_launch` referenced locals of the test function (`root`, `afo_ref`, `arm`, `line_ref`, `line_pol`, `policy_sha`) — `NameError` in the experiment case | `exercise_model_free_runtime(..., *, expected_authority)` built at the only call site; `fixture_launch` reads only that |
| 2 | Major | `[POLICY:afo]` test tripped the arm/eff pre-check, not the staged-copy SHA comparison in `verify_staged` | Live AFO policy changed after `policy.load()` (same `authorization_ref`); separate arm-SHA test |
| 3 | Major | Success test did not assert every receipt value | ids, SHAs, exact `grants` entries, exact `files` key set, `captured` asserted |
| 4 | Nit | eff/arm `POLICY:afo` check ran before the replay comparison | Moved into `seal` after the replay comparison, before any directory is created |
| 5 | Nit | `ERROR:Refused:<code>` and `ARM` details not named by the contract | `ERROR:<class>`; unmatched arm raises `ValueError` → `ERROR:ValueError` |
| 6 | Nit | `seal_job` exception tuple narrower than `seal` | Completed |
| 7 | Nit | Replay "writes nothing" check excluded parent listing and directory mtimes | Covered |
| 8 | Nit | `boot_id` only checked truthy | Equality with `provider_process.boot_id()` |
| 9 | Nit | `authority.json` mode/links unchecked | 0400 and one link asserted |
| 10 | Nit (contract) | Crash between staging and receipt, then a re-bind after a live file vanished, leaves an unlisted final copy | Not changed: the receipt `files` map is authoritative; recorded for C2a.5b |

The reviewer verified the production code against the contract in round 1: authority set G1–G4 and their order and detail codes, request equality with the at-use checks, read order, staging then publication, replay comparison before any write, error mapping, side effects limited to `<sha>-authority/`, and the `bind_native` call site (after `durable_native_header`, before the only `PRODUCT_NATIVE_SUBMIT_INTENT` save, outside any `try`).

## Round 2 — fix commit `691d0b0a`: ACCEPT

All nine findings resolved; nothing new introduced. Finding 10 remains a contract-level note.
