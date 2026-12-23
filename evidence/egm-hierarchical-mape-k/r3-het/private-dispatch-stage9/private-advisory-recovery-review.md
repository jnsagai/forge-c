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

## Supplemental sealed native fixtures, 23:01 UTC

The four previously skipped standalone native-fixture cases passed on the same exact implementation `bd4db1e5c8abe85def500ff6b8cf8c3462336b16` in the isolated Omniverse2 checkout. The first-unit fixture copied and hash-checked 26 source files from archived sealed order `1b8142843ae6783e5cbc793031bf5fd90547c40c828dfd388d15f55940390b40`, including all 24 first-unit contract/specification checkpoints. The separate five-check operation and diagram replay used the existing isolated R24 render fixture. No archive or production work order was changed.

| Test | Result |
| --- | --- |
| Native worker interrupted before attempt publication and exact restart | PASS |
| Native independent Inspector replay, ordinary baseline | PASS |
| Native independent Inspector replay, disabled/attached/detached preflight reader | PASS |
| Signed enrolled native cohort and original operations fence | PASS |

The bound replay preserved identical packet sequence and independent verdict across the three reader states. Each arm generated 85 item packets and one set packet under the controlled native responder. Ordered packet digest `a423c9e7c00d22885097f296500e0daea980f1da31e0b2cf609b7d6332f42aa0`, sealed verdict `663a054abc6905e636acc9520817408e2ca3e36bdbf1d2d1830c96cdb005fe3f`, worker report `1bfb8888f34a4a97b4cd9a6d5f9ad033780cb56705eb58743e7b16c9f2b00987`. The JUnit SHA-256 is `e4b9a45030b6fb2304be304644b9ae93f5a5abf62b73786b7033f933d005ba6f` (4 passed, 0 failures, 0 errors, 0 skips). The unchanged full-repository static design validator independently passed all 15 checks on this same implementation.

Across the two test executions, 86 of the original 149 cases now have passing evidence. The remaining 63 venue-dependent cases, authenticated live attachment, genuine mixed-workload qualification, and production authorization are still open. The native reader comparison used no actual model inference, so it establishes deterministic packet and verdict preservation only.

## Supplemental managed-worker venue, December 23, 00:35 UTC

The original 149 selected cases now all have passing model-free test evidence at repository head `c2ddf5490a7afe73acd509006313a0c84423ec37` (the advisory implementation is unchanged from `bd4db1e5c8abe85def500ff6b8cf8c3462336b16`). The existing local workstation systemd user manager was available for uniquely named disposable fixture units. No Omniverse2 production worker, model endpoint or TIM order was used. The managed fixtures signed their own private CPU and memory allocations. The test process had five eligible cores, including the four reserved cores, and each signed managed worker used a single core. Private 0700 state and cache, existing local Python 3.12.14, installed Java, native toolchain copy and sealed fixtures were used. No existing preflight unit was present before or after execution.

| Execution | Result | JUnit SHA-256 |
| --- | --- | --- |
| Scoped managed-worker stop after revocation | 1 passed | `ab199e73d5bad14540830478dc1254336d69d00d59ef82feb4e6609fcb9fafed` |
| All eight selected test files | 146 passed, 3 failed at native intake because Clang was omitted from the restricted test PATH, 0 errors/skips | `c740c163a478710b2f59281da2d4a8488569e88103de0e58b273f0a078701896` |
| Exact three failed native review fixture arms, installed Clang 12 on PATH | 3 passed, 0 failures/errors/skips | `e90476cc17b5f64c0e4e438000b477215f393ef26ee377feb5ea8ec5fb8c9aa2` |

The retest identities exactly match the three failing cases in the full run. Two preliminary venue attempts omitted tracked sparse-checkout files (checklist, service templates and role skills). The full tracked checkout restored those exact files without changing Git HEAD or any implementation. The full selected execution took 299.015 s. All temporary unit cleanup was explicitly observed.

The native review fixture used the archived first-unit order identified by `1b8142843ae6783e5cbc793031bf5fd90547c40c828dfd388d15f55940390b40`, its locally preserved accepted architecture and the five-check R24 static render replay. The controlled baseline, attached and detached reader arms use the existing independent review path. The bound and managed variants each observed 85 item packets and one unit-set packet, with the same ordered packet digest `a423c9e7c00d22885097f296500e0daea980f1da31e0b2cf609b7d6332f42aa0`. Within each variant, disabled/attached/detached packet sequence and sealed verdict were identical. The bound verdict digest was `d6fef2b194a342c178c2902c4de9893aa12d85085242541dd65eaece5799a03f`; the managed verdict digest was `671e704e91dd4407b5d5e9e82c3b8e90a2a1c7dc2360c2f74105644f962dc8cf`. These separate private orders have separate receipt identities. Managed eligibility digest `11d6d3a019769671015029b80a126d3f131645b0caa0260f7f224cf96fa8920a`, managed worker report `a36df3340ee5fe6b157aee0fe9e3bc4aef50f25d2ac533d5c4543fd96cc00f4b`. Native bound input files remained unchanged.

This closes the previously skipped selected model-free test cases, including the managed systemd states. HM-T04 and HM-T09c still require authenticated live attachment. Genuine mixed-workload qualification, actual protected model-bearing native execution, EXP-001 terminal matched results, CRE and separate rollout authorization continue to govern production. The managed fixture is a test of deterministic behavior and actual scoped transient service lifecycle, with controlled independent Inspector responses. Neither a live model outcome nor an operational promotion is implied.
