# Codex implementation handoff

Implement Forge-C Feature 024 on `feat/024-maintenance-repair` in `jnsagai/forge-c`. The first delivery is runnable code and regression tests for M0–M2. Continue to the opt-in local-model path in M3 after the deterministic tests pass. Keep M4 recorded as pending when the sealed inputs, matching installation or existing execution authority are unavailable. Work in the feature checkout and submit implementation commits for review.

1. Read the repository instructions applicable to changed files, the [constitution](../../.specify/memory/constitution.md), [specification](spec.md), [plan](plan.md), [tasks](tasks.md) and [acceptance matrix](acceptance.md).
2. Start with [the four archived rows](fixtures/tim-gate-routes.json). They are present on this branch for network-free CPU tests. Use them to demonstrate the L52S/L52T distinction through the existing observer. Implement T01–T06 in small increments. Include before/after behavior and run the existing regression suites for the components you touch.
3. Implement the proposal-to-live evidence join and reporting in T07–T08. Exercise CAPA-265 refusal, CAPA-275 missing confirmation, and CAPA-278 operator origin. Then complete T09–T10 using a fake model service before any native experiment. Retain the source and tests on this branch or an implementation PR based on it.
4. Verify that implementation changes address real entry points and that successful local recovery needs no extra model calls. Run `python3 tests/spec/validate_design.py`. Record exact commands, revisions and results. For a host-only component, state the exact missing code or input and finish independent offline work.
5. Return the diff or PR, test results, remaining native checks, and the existing checkout/rollout procedure relevant to those checks. Deployment and live production work use the owner's existing process.

## Evidence and test setup

From the repository root, run the following against a local extracted copy of the supplied history. Its root contains `evidence/`. The first command verifies the full catalog and the second verifies the specific historical controls used by this feature.

```bash
python3 "$FORGE_HISTORY_ROOT/evidence/omniverse-history/20261029-20261128/analyze.py" --check
python3 specs/024-maintenance-repair/check_evidence.py "$FORGE_HISTORY_ROOT"
```

An existing Git checkout of evidence revision `5ec60cbd1dde6aaf225ecea447efaf5bb5832462` can also serve as `FORGE_HISTORY_ROOT`. A cloud checkout with access to the repository can obtain it separately:

```bash
git fetch origin publish/omniverse-history-20261128
git worktree add --detach ../forge-c-024-evidence 5ec60cbd1dde6aaf225ecea447efaf5bb5832462
export FORGE_HISTORY_ROOT="$(cd ../forge-c-024-evidence && pwd)"
```

When the full export is unavailable, use the branch-local fixture and isolated synthetic broker/owner cases. The full historical check can run later. Its five PASS lines validate captured inputs only. Runtime acceptance still requires the implemented product paths to pass [A01–A12](acceptance.md) in their respective environments.

Existing tests on the feature base include the following names under `factory/python/tests/`. Use the repository's documented Python environment.

- `test_da014_maintenance.py`, `test_afo_maintenance_rework.py`, `test_f022_maintenance_on_tier.py` and `test_f022_defect_mode.py` for submission and recovery.
- `test_cre_d3_capa.py` for existing effectiveness and recurrence behavior.

The runtime base is the published November 27 L52Q revision. The November 28 export and the sealed L52T live revision serve different purposes. See the [base and worktree notes](plan.md).
