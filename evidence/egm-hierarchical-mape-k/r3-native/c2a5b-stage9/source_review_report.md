# C2a.5b source review — read-only historical authority observation

Contract: `native-experiment-accounting.md` § "C2a.5b", revision 3 (`4e51bbc1`).
Reviewer: fresh `egm-codebase-details` (Goldfish; task, target and code paths only), read-only.

## Round 1 — implementation `e5d45096`: ACCEPT, with 9 Nits

The reviewer confirmed conformance of every step (0–9), the except-clause order, the result fields, the read-only path, the `_inputs` extraction, the `verify_staged(roles=…)` default and the `build_job` override order. Each named test fails for its defect, except 5(a) and 5(b), which step 6 also refuses with the same code. The implementation author verified `git diff 4e51bbc1 e5d45096`: only `_collect`'s literal and the `verify_staged` loop changed in the module, and only the fixture plumbing changed in the accounting tests.

Fixed in `38ff7c2c`:
- the tie rule for `last` (lowest request id);
- the dead local;
- `SENT_ROLE` derived from `ROLES`;
- full `grants` assertion in test 1;
- fixture clock independence (`valid_from_utc = t0 - 1 min`);
- a new test for G1 under the sending role's model.

Left as they are:
- Nit 4: 5(a) and 5(b) are covered either way, and refusals carry no detail;
- Nit 6: descriptor opens are the subprocess stdin pipe;
- Nit 7: per-test sealing and `service_actions` in the fixture scope.

## Round 2 — `38ff7c2c`: HOLD (1 Major)

The new tied-last test passed on the old code: both tied sends had the same string.

## Round 3 — `a6dbae10`: ACCEPT

The tied sends are one instant in two string forms. The author verified the test FAILS against the `e5d45096` module and passes at `a6dbae10`. No finding remains open.
