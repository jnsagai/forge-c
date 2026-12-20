# EXP-001 Appendix A: variant instruction, P0

The coordinator (Claude, the self-X environment the owner designated) wrote this on 2026-12-20 under the owner's autonomy grant, and approves it with this file. It was written from the code and the contract only: no population data or replay results were read.

## The variant expression (assigned to `proposal_instructions`)

```python
(
    f"Specify {op} for its unit-test author. Use typed clauses for every technical obligation. "
    "Give each independently observable behavior its own item: normal, boundary, invalid-input and error paths "
    "where supported. State conditions and, as applicable, expected register values/masks, status, state, "
    "ordering, unchanged outputs or callbacks. Each item needs its own test oracle and locator. Cover every "
    "directly allocated SWR across the items; assign an SWR only to an item whose behavior refines it. For an "
    "architecture-derived obligation, leave the requirements list empty and cite its approved scenario, "
    "applicable design decision and authoritative implementation, even if other items refine an SWR. Never "
    "copy code into the expected result. Keep invalid inputs outside the contract separate from implemented "
    "handling. " + EARS_FORMAT
)
```

It uses only `op` and `+ EARS_FORMAT`, which comes last. It names no operation, peripheral or fixture.

## Constraint preservation (10 rows)

| # | Current clause (b632 `swe3_design.py:3771-3781`) | Variant clause |
|---|---|---|
| 1 | Specify {op} for the downstream unit-test author. | Specify {op} for its unit-test author. |
| 2 | Supply typed clauses for each technical obligation. | Use typed clauses for every technical obligation. |
| 3 | Use separate items for independently observable behaviors, including normal, boundary, invalid-input and error paths when supported. | Give each independently observable behavior its own item: normal, boundary, invalid-input and error paths where supported. |
| 4 | Specify conditions and expected register values/masks, status, state, ordering, unchanged outputs or callbacks as applicable. | State conditions and, as applicable, expected register values/masks, status, state, ordering, unchanged outputs or callbacks. |
| 5 | Give each item an independent test oracle and locator. | Each item needs its own test oracle and locator. |
| 6 | Cover every directly allocated SWR across this operation's items. | Cover every directly allocated SWR across the items; |
| 7 | Assign an SWR to an item only when that item's behavior refines it. | assign an SWR only to an item whose behavior refines it. |
| 8 | For an architecture-derived obligation, use an empty requirements list and cite its approved scenario, applicable design decision and authoritative implementation, even when other items for the operation refine an SWR. | For an architecture-derived obligation, leave the requirements list empty and cite its approved scenario, applicable design decision and authoritative implementation, even if other items refine an SWR. |
| 9 | Do not copy code into the expected result. | Never copy code into the expected result. |
| 10 | Distinguish invalid inputs that are outside the contract from implemented handling. | Keep invalid inputs outside the contract separate from implemented handling. |

No constraint is added or removed.

## Approval
Coordinator approval: APPROVED, 2026-12-20, EXP-001 P0, session 01X1wxwGcRiqExnbrEpqt2kY. Seal this file's sha256 together with `candidate_assignment_sha256` and the Rv `patch_sha256` for each Rp, before T0.

If an Rp's current text differs from b632's (r24's Rp is f0fceba5), the row mapping must be re-checked against that Rp's own text. If any constraint differs, stop and report back; do not adapt the variant.
