# CIA review path: Goldfish source review

The reviewer was a fresh `egm-codebase-details` reviewer with Read, Grep and Glob only. It was given the frozen design (revision 2), the changed files, the config and the service loop.

## Review of `a8336631`: ACCEPT (0 Blockers, 0 Majors)

**Confirmed**

- **D1–D6 are implemented exactly:**
  - the query has no cap and runs in ascending order;
  - every fetched row's digest is checked before the line skip;
  - each heartbeat is read once per pass, with the stated taxonomy;
  - `REVIEWER_HEARTBEAT_STALE` is raised only when no line is usable;
  - the deferred count is the return value;
  - the receipt keeps its nine fields;
  - validation runs where the design places it, including global path uniqueness after `resolve(strict=False)`.
- **No cross-line or cross-role receipt path** exists.
- **V1, V2, V3, V5 and V7 fail for the defects they name.** V1 and V2 fail under the deployed ascending `LIMIT 20`.

**Nits resolved in the follow-up commit**

- Four V6 cases would still pass if their named rule were removed. Each V6 case now matches its exact rejection message. The non-identifier line is added to `sources`, so only the identifier rule can reject it.
- V4 now includes a proposal on the unusable line. It asserts that this proposal is skipped and left out of the count, and that a deferred same-line proposal is counted.
- Design erratum: the service reports `type(exc).__name__` (`ObservationUnavailable`), not the exception message.

**Accepted residuals**

- Some config types raise errors other than `ValueError` at startup: `reviewers` as a list, `~nosuchuser` paths, and `resolve` on a symlink loop.
- A heartbeat with very deep JSON nesting raises `RecursionError`, which stops the reviewer process. That behaviour predates this change.
- Path uniqueness is checked at startup only. A link retargeted afterwards is not detected.
- No test covers an invalid status, `RESPONSE_TOO_LARGE` or `INVALID_OBJECT`.
- No test covers the digest check on an uncovered row.
- A pass has no bound on its cost or lock time as deferred proposals accumulate.
- The docs do not mention the requirement that each line be a key in `sources`, or how paths are normalized.
