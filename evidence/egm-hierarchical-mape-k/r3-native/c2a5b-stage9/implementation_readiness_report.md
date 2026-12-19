# C2a.5b Stage 9 implementation readiness — read-only historical authority observation

Contract: `native-experiment-accounting.md` § "C2a.5b — Read-only historical authority observation".
Reviewers: fresh `egm-implementation-readiness` and `egm-codebase-details` (Goldfish; task, target and code paths only), read-only, with one bounded re-audit each.

## Revision 1 (`112ee48f`): HOLD (both)

- Readiness: 3 Blockers, 8 Majors, 8 Nits.
- Codebase: 1 Blocker, 6 Majors, Nits.

Shared Blockers:
- the UNBOUND outcome was unreachable, because a CLOSED projection implies a native run;
- the read-only test forbade the `ssh-keygen` and third `git` calls that the algorithm requires;
- the fixture could not be built from `job_fixture` (readiness).

Main Majors:
- `ssh-keygen` signer validity options are evaluated at wall-clock time;
- files were checked by hand-written `lstat`, then re-read by path, with no recheck;
- the projection was trusted from the caller;
- tests contradicted the algorithm;
- timestamp comparison was undefined;
- paths depended on the environment;
- the refusal mapping had gaps;
- the helper was misdescribed.

The readiness reviewer asked whether every send falls inside every grant window. Code inspection showed that each send re-verifies G1, G2 and G3 at use, and its own role's G4 (`request_admission.py:224-259`).

## Revision 2 (`35392a54`): bounded re-audit HOLD (both)

All revision 1 Blockers were resolved. New Majors:
- the fixture deadline was later than the manifest `expires_utc`;
- the fixture control lacked `authorization_ref`;
- `_inputs` lacked `order`;
- each send re-checks only its own role's G4, and G1 under that role's model (codebase);
- test 8(d) was refused by C2a.2 first (readiness).

## Revision 3 (`4e51bbc1`): proceeds under the bounded rule

Revision 3 resolves every finding above, with each resolution recorded in the contract's resolution tables. The main design change is per-role verification at each role's first and last sends (`verify_staged(..., roles=(R,))`, with that role's `job_request`), plus the role-model and per-role G4 tests.
