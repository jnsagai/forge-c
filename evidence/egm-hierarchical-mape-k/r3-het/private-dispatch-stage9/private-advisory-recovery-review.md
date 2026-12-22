# Managed preflight advisory recovery

HM-T09c requires separate owner-observed cleanup and settlement when advisory authority is disabled. The prior implementation could disable the reader before both progress files were updated, then skip the remaining cleanup on later polls. The existing native operation and progress locks now protect retry and exact output binding. Disabled positive-generation retries retain the generation, durably synchronize both progress surfaces, and report cleanup independently of worker settlement. Missing or invalid custody remains unresolved.

## Evidence

- Source base `89539dc5518d68f7c64a7270c6ce30b21b49f6ff` and candidate `bd4db1e5c8abe85def500ff6b8cf8c3462336b16`.
- Fresh EGM implementation-readiness reviewer `/root/pr59_het_recovery_goldfish` returned PASS for the exact candidate. The review resolved null-versus-absent state and surfaces, stale generation-zero refusal, exact output binding, and uncertainty following the final rename directory synchronization. Reviewer examined source and test coverage; tests were executed independently in the implementation workspace.
- Omniverse2 isolated CPU-only regression at the exact candidate, 2026-12-22. 149 selected cases, 82 passed, 67 skipped, 0 failures and 0 errors. All twelve advisory recovery cases passed. JUnit SHA-256 `6f95a13b58a4c6ef8f92a4ec0184fb4867c2388bea1c059492406204943e1ea0`. The initial fixture attempt inherited a set-group-ID directory bit from the experiment path and failed the strict 0700 custody check. Repeating inside the private temporary mount restored the required fixture permissions without changing the validator.
- Skips comprise 59 tests requiring an isolated systemd user manager, three requiring an isolated sealed detailed-design fixture, three requiring a sealed first-unit review fixture, and two requiring a native order preparation fixture.

Reproduce with Python 3.12 and the existing dependencies, a private 0700 temporary filesystem, no network or GPU inference, and the following selected test files from `factory/python`.

```sh
python -m pytest -q \
  tests/test_swe3_preflight_advisory_recovery.py \
  tests/test_swe3_preflight_selection.py \
  tests/test_swe3_preflight_service.py \
  tests/test_swe3_preflight_cohort.py \
  tests/test_swe3_preflight_execution.py \
  tests/test_swe3_preflight_deadline.py \
  tests/test_swe3_cpu_preflight.py \
  tests/test_heterogeneous_preflight.py
```

HM-T09c remains open for its complete authenticated attachment and managed integration qualification. No production enablement, mixed-workload performance, or phase acceptance is inferred from this increment.
