# C2a.4 job task-note outcomes: independent source review

Reviewer: a fresh `egm-codebase-details` Goldfish agent. It had read-only access to the review mirror. It had no shell, so it read each tree directly.

| Target | Verdict | Findings |
| --- | --- | --- |
| `323769ba` (implementation) | HOLD | 0 Blockers, 2 Majors, 5 Nits |
| `cc08d067` (fixes) | ACCEPT | Both Majors and the four Nits applied are resolved; no new defect |

**Confirmed conformance to contract revision 3:**
- the API, constants and input checks, including excluding `bool`, `isfinite` and `realpath`, and a non-CLOSED projection giving INCOMPLETE;
- `scandir` enumeration with first-pass counting;
- `_rework_dir` on `D`, `T` and every task directory;
- list-before-read, with the `.publish-` check first;
- non-note names are never opened;
- the pre-read `lstat` and the byte bound come before the read, and a change during the read is INCOMPLETE;
- the §4 field rules;
- a duplicate `request_id` is INVALID;
- the refused-before-sending predicate;
- all seven join equalities;
- the unmatched-note rule;
- the §6 re-observation and the error-mapping order;
- the §7 output;
- read-only behaviour: no writes, no database, no network, and `O_NOFOLLOW` reads.

**Test effectiveness.** Each test fails for the defect it names. The registered pre-refusal, `REQUEST_REFUSAL`, capture-refusal and pre-registration rows separate the three single-condition variants of the classification. The `.publish-` hard-link case pins the precedence of INCOMPLETE over the one-link INVALID.

**Findings on `323769ba`, all resolved in `cc08d067`:**
- **Major:** the §6 re-listing had no deadline check per directory. Fixed: `clock()` now runs before each re-listing.
- **Major:** the INVALID cases started from an ABSENT baseline. Fixed: each case first shows a NOTED baseline row from a separate request and task.
- **Nits:**
  - the stale revision comment;
  - the mode 0600 of the injected file;
  - acceptance at the exact `max_entries` and `max_bytes` bounds, with a `note_bytes` assertion;
  - the `transport_failure` passthrough assertion.
- **Import form (Nit):** the contract asks for one combined `from . import fault_observer, native_experiment_adapter`; the code imports the two modules separately in two functions. The behaviour and patch targets are the same, so this was not changed.

**Accepted residuals:**
- The "appears" injection also changes the task directory's revision, so the name comparison of the re-listing is not pinned on its own.
- No test exercises the per-note revision re-check or the absent-tree re-check; §8 does not require either.
- Request a's own unmutated note is not shown NOTED before the mutation, because that note would be immutable. The baseline note of request b differs from it only in index and task.
