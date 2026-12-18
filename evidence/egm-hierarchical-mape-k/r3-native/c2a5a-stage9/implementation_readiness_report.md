# C2a.5a sealed historical authority: Stage 9 implementation readiness

Each review used a fresh, independent Goldfish reviewer with read-only access to the target commit.

| Review | Target | Verdict | Findings |
| --- | --- | --- | --- |
| `egm-implementation-readiness` | revision 1 (`8d146d47`) | HOLD | 1 Blocker, 5 Majors, 6 Nits |
| `egm-codebase-details` | revision 1 (`8d146d47`) | HOLD | 1 Blocker, 6 Majors, 8 Nits |
| bounded re-audit, `egm-implementation-readiness` | revision 2 (`50b31dc1`) | HOLD | 0 Blockers, 3 Majors, 9 Nits |

**Confirmed by the reviewers:**
- **Second defect.** Line admission writes the Line policy SHA (`line_orders.py:1631-1632`), while C2a.2 compares it with the arm's AFO policy SHA (`native_experiment_accounting.py:171-172`). No other reader of `order["policy_sha256"]` on this route breaks.
- **Authority set.** The at-use verifiers are listed completely, with their requests and actions, and the Line defaults resolve exactly as stated.
- **Grouped admission fixture.** Once it admits with the Line SHA, it seals end to end through `bind_native`.

**Revision 3.** Under the bounded Stage 9 rule, revision 3 records the resolution of the re-audit's three Majors and proceeds to implementation. The Majors were:
- the type of the receipt's `grants` values;
- a detail-code table, the evaluation order and the G3 file name;
- a G3-only expiry in the fixture.

The contract's resolution tables list every resolution. The independent Goldfish source review of the implementation is the next gate.
