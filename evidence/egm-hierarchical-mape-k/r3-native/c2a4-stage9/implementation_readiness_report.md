# C2a.4 job task-note outcomes: Stage 9 implementation readiness

Each review used a fresh, independent Goldfish reviewer with read-only access to the target commit.

| Review | Target | Verdict | Findings |
| --- | --- | --- | --- |
| `egm-implementation-readiness` | revision 1 (`d3c51bf6`) | HOLD | 1 Blocker, 4 Majors, 5 Nits |
| `egm-codebase-details` | revision 1 (`d3c51bf6`) | HOLD | 1 Blocker, 6 Majors, 10 Nits |
| bounded re-audit, `egm-implementation-readiness` | revision 2 (`9f85ef3d`) | HOLD | 1 Blocker, 3 Majors, 6 Nits |

**Confirmed by the reviewers.**
- **Receipt attribution.** The withdrawal is factually sound: the cited writers exist and are reachable, and no later slice needs note-to-receipt attribution.
- **Join fields.** Every field the join compares has the same representation in C2a.2 rows and in `_perform` notes.
- **Reader reuse.** Reusing `_rework_dir` with `fault_observer.read_bytes` is appropriate for production 2700 trees; `_Snapshot` requires exactly 0700.
- **Refusal classification.** The "refused before sending" class matches what `observe_job_requests` produces for:
  - pre-refusals;
  - registered pre-refusals;
  - capture refusals;
  - `REQUEST_REFUSAL` rows.
- **Fixture.** The fixture projection is CLOSED.

**Revision 3.** Under the bounded Stage 9 rule, revision 3 records the resolution of every re-audit finding and proceeds to implementation. The contract's resolution tables list each resolution. The re-audit findings were:
- **Blocker:**
  - list each directory completely before reading;
  - a `.publish-` entry is INCOMPLETE first;
  - a second link without one is INVALID.
- **Majors:**
  - a deterministic injected non-note file;
  - donor construction of notes for unregistered ids;
  - tests for registered pre-refusal, `REQUEST_REFUSAL` and capture-refusal rows.

The independent Goldfish source review of the implementation is the next gate.
