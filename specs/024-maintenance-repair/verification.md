# Feature 024 verification

The implementation starts at handoff revision `93dd7472d5b5c5593d4f7101e26105d7305801f1` on `feat/024-maintenance-repair`, based on L52Q runtime `a3f88c663da6703aa39f278169031926a76d681f`. The tested implementation is `721f949894eee7280b239697dfdb3cbf4881d7a6`, including `b642d8794acb4d2f438fb2b8e08eaa18e2d5e416`. The independent history checkout is `5ec60cbd1dde6aaf225ecea447efaf5bb5832462`.

The repository implementation instructions and constitution governed the change. The normal entry points exercised here are the model-service maintenance dispatcher and window, the authorized maintainer MCP submit tool and case broker, the CRE observer and CAPA registry, the line conductor, and the read-only maintenance report. The published dispatcher retains the configured two-window attempt limit and counts known reclassifications against the same sealed order. The dispatcher uses the existing shared-GPU exclusion. L52T's installed dispatcher and owner services require a separate port and qualification.

## Offline evidence

| Acceptance | Evidence |
| --- | --- |
| A01 | The four branch-local archive rows pass through the observer and line classifier. L52S yields `INSPECTOR_CHECK_RETRY_EXHAUSTED` with `SWE1-02` and one failed inspection. L52T yields `REWORK_BUDGET_EXHAUSTED` with three. The legacy CRE fingerprint is common and the scoped line identifiers differ. |
| A02 | Real temporary Git revisions and an independent frozen reproducer establish presence, absence, changed input, missing input and runner error. The registry reopens on presence, gives one clean exposure to absence, and gives zero clean exposures to an inconclusive assessment. Duplicate delivery preserves the receipt and count. |
| A03 | The MCP service distinguishes no submit call, oversized summary, missing metadata, and unknown legacy telemetry. A metadata correction submits the same source and reproducer bytes. |
| A04–A06 | Interruption before and after commit converges on one commit and receipt. Concurrent recovery delivers the same receipt. Existing tests cover altered requests, parent, tree, message and missing receipts. The legacy control generates an artifact using the pre-receipt broker at `c5a88d328329cf41dad7a5102a2b8b8ee62f4981`. A retained draft is reused only with the same verified inputs and baseline. Restart with a finished producer reconciles without opening a new window. |
| A07 | The archive report links CAPA-265 to `GUARDED_TOO_LARGE`, leaves CAPA-275 eligibility with unknown owner disposition, and joins CAPA-278's operator proposal to the imported and deployed revision. Synthetic late evidence verifies exact identity joins and idempotence. |
| A08 | Dispatcher controls show an exhausted sealed order does not block eligible work, reclassification consumes the original allowance, and a parallel worker is refused. The installed host timer and backoff remain pending native qualification. |
| A09 | The real maintenance entry point uses a fake Ornith reply and the existing Qwen author path. Tests cover repeat and A→B→A recognition, unavailable source or service, exhausted budget, restart and administrative recovery with zero additional model calls. The diagnostic record remains an untrusted hypothesis. |
| A10 | The synthetic allocation comparison uses the same independent verifier and wall-time allowance per arm. Mis-scoped RAM fails, the faithful allocation clears the scoped check, and ambiguous source has an open engineering decision. The synthetic unrelated hold is retained. Native A10 is `NOT_RUN`. |
| A11 | The report deduplicates deliveries, keeps explicit attempt, order, candidate and proposal denominators, and separates operator attribution from local-model attribution. Unknown GPU accounting yields an unknown rate. |
| A12 | The offline window test writes a broker receipt and verifies baseline presence and candidate absence plus a separate regression invocation. Synthetic owner controls exercise eligibility-only and a scoped fix with a separately blocked successor. The full native promotion plan and live delivery are `NOT_RUN`. |

Before implementation the new observer and broker tests failed on the missing scoped evidence, absent submission disposition, and absent reconciliation entry point. An initial existing-suite baseline in the worktree virtual environment had 131 passes, four skipped host replays, and three setup failures. The repository's media-volume Python environment resolved the Podman interpreter paths. Three ignored vendor inputs already present in the original local checkout were copied into this worktree to make the existing RCC test fixture runnable. The copies are local test inputs excluded from the implementation diff.

## Reproduction commands

The test environment used Python 3.13.13 with pytest 9.0.3 and HTTPX 0.28.1, Git 2.34.1, and Ruff 0.17.0. From the feature worktree, source the documented environment and force imports to resolve to this checkout.

```bash
. scripts/forge-env.sh
export PYTHONPATH="$PWD/factory/python"
python -m pytest -ra \
  factory/python/tests/test_f024_maintenance_repair.py \
  factory/python/tests/test_afo_commit_reconciliation.py \
  factory/python/tests/test_cre_d1_observe.py \
  factory/python/tests/test_review_feedback.py \
  factory/python/tests/test_line_maintenance.py \
  factory/python/tests/test_line_maintenance_coordinator.py \
  factory/python/tests/test_line_maintenance_deadline.py \
  factory/python/tests/test_line_maintenance_renewal.py \
  factory/python/tests/test_da014_maintenance.py \
  factory/python/tests/test_afo_maintenance_rework.py \
  factory/python/tests/test_f022_maintenance_on_tier.py \
  factory/python/tests/test_f022_defect_mode.py \
  factory/python/tests/test_cre_d3_capa.py \
  factory/python/tests/test_afo_m5_maintainer.py \
  factory/python/tests/test_line_conductor_m1.py \
  factory/python/tests/test_line_conductor_m3.py \
  factory/python/tests/test_line_maintenance_dispatch.py \
  factory/python/tests/test_capa267_second_defect_attempt.py
```

```bash
git diff --check 93dd7472d5b5c5593d4f7101e26105d7305801f1..721f9498
git diff --name-only -z 93dd7472d5b5c5593d4f7101e26105d7305801f1..721f9498 -- '*.py' | xargs -0 .venv/bin/ruff check
python3 tests/spec/validate_design.py
make test
python3 -m unittest discover -s factory/release-manager/tests -p 'test_*.py'
```

The focused Python run passed 237 tests. Four existing host replay tests skipped because their read-only Omniverse replay directories were unavailable. Pytest exited 0 in 202.89 seconds.

The static design and registry check passed 15 checks. The v0.1 unit suite passed 16 tests and the v0.3 packager passed seven. Ruff and the patch whitespace check passed.

```bash
export FORGE_HISTORY_ROOT=/tmp/forge-omniverse-history-20261128
python3 "$FORGE_HISTORY_ROOT/evidence/omniverse-history/20261029-20261128/analyze.py" --check
python3 specs/024-maintenance-repair/check_evidence.py "$FORGE_HISTORY_ROOT"
history_data="$FORGE_HISTORY_ROOT/evidence/omniverse-history/20261029-20261128/data"
python -m forge_factory.modelservice.maintenance report \
  --attempts "$history_data/maintenance_attempts.jsonl" \
  --owner-state "$history_data/owner_deployer_state.jsonl" \
  --proposals "$history_data/afo_maintainer_proposals.jsonl" \
  --line-decisions "$history_data/line_cre_promotion_decisions.jsonl" \
  --evidence-scope archive
python -m forge_factory.modelservice.maintenance compare-allocations \
  --fixture specs/024-maintenance-repair/fixtures/synthetic-allocation-arms.json \
  --budget-seconds 45
```

The archive catalog verified 403,958 rows in 82 datasets. Its five feature controls passed. The archived defect cohort contains 14 attempts, nine terminal `NO_SUBMISSION` cases with unknown broker disposition, and one attempt open at cutoff. The only joined recorded deployment in the supplied controls has operator origin. These counts describe the captured history.

## Native qualification remains pending

T11 and T12 require the actual installed owner checkout, the sealed TIM allocation and SWR-041 source set, the current owner observer and importer, and existing authorization to run the protected workflow. This environment has neither `/mnt/data/forge-c/owner-autodeploy/deployer/autodeploy.py` nor the native workspaces under `/mnt/data/forge-c/swe1-fabro-20261031/lrtx/state/workorders`. L52T revision `5ee782fcabbf614776f38740f2c1ea2e6c9768ea` is reported in the archive and is absent from the local Git object store. The exporter and read-only report exercise the versioned owner-record boundary. The installed writers and readers remain unverified.

Follow the [source and worktree plan](plan.md#source-and-worktree) to identify the deployed revision and create a detached worktree on the owner host. Cherry-pick `b642d879` and `721f9498` onto that isolated revision, resolve against the newer dispatcher and observer, and rerun the affected tests. Run A10 under the existing window procedure with the sealed inputs, qualifying the faithful, mis-scoped and ambiguous cases under identical limits. Keep `--alternate-diagnosis` opt-in for the paired local trial. Use the existing [owner deployer window controls](../017-model-service-split/window-controls.md) for any authorized live work, retaining the owner import mapping, promotion decision, deployment record, and independently replayed successor. Record the complete successor product outcome separately.

## Evidence digests

| Result | SHA-256 |
| --- | --- |
| Focused pytest output | `718cb03f84ac367fc0046a3e0f0e6b9d638996915240319add9d79ebc09b1bdd` |
| Archived handoff report | `e1213b08b08d3dc8322c22a10404ac6d784c5fa5eb60e1acbb9144ae11abaac1` |
| Synthetic paired comparison | `47eca105db32dbddc32fe6a0811f5d1bf65c8971d19189fc795d079258ddc527` |
