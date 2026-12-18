# C2a.3b native note contract: Stage 9 implementation readiness

Each review below used a fresh, independent Goldfish reviewer with read-only access to the target commit.

| Review | Target | Verdict | Findings |
| --- | --- | --- | --- |
| `egm-implementation-readiness` | revision 1 (`f1162c0b`) | HOLD | 1 Blocker, 2 Majors, 7 Nits |
| `egm-codebase-details` | revision 1 (`f1162c0b`) | HOLD | 1 Blocker, 5 Majors, 7 Nits |
| bounded re-audit, `egm-implementation-readiness` | revision 2 (`d2d9b55c`) | HOLD | 0 Blockers, 2 Majors, 5 Nits |

**What the reviewers confirmed.** Revision 2's code changes in §1 to §3 were confirmed exact against the code:
- the `first_visit` refactor is behaviour-identical;
- `native_registration_sha256` equals the registry's `registration_sha256`;
- `immutable_bytes` behaves as described, with 0600 bytes identical to `swe2_acceptance.write`;
- the collision error propagates to BLOCKED;
- the batch test is constructible and fails under the defect;
- integration steps 2 and 3 reach a model call, and the ledger row exists before the refusal.

**Revision 3.** Under the bounded Stage 9 rule, revision 3 records the resolution of every re-audit finding and proceeds to implementation. The contract's resolution table lists each resolution. The re-audit Majors were:
- **A.** A unique receipt join (`receipt_sha256` on VALID experimental notes) and typed note outcomes `NOTED`, `ABSENT` and `CONFLICTING`, each with its arm effect.
- **B.** `chr(10).encode()` in the non-raw script string.

The independent Goldfish source review of the implementation is the next gate.
