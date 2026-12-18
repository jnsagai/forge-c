# Private native cancellation qualification

## Actual Fabro dialect discovery

The signed, model-free disposable loopback venue ran the discovery fixture on combined revision `1468ddcbaea9a65617eee65fac93d448ffede0b5` using `--private-native-cancel-dialect`. Its original signed v12 launch lost its response and remained `DISPATCH_PENDING`. The fixture selected that exact run using the original instance, four labels, workspace and graph. It initiated a model-free peer on the separate private instance and exercised the existing Fabro cancellation API once against the original disposable run.

| Observation | Result |
| --- | --- |
| Original native state | `running` |
| Cancel response | HTTP 202 |
| Original state at 0.006 s | `running` |
| Original state at 0.109 s | `failed`, reason `cancelled` |
| Separate peer before cancellation | `runnable` |
| Separate peer terminal | `succeeded`, reason `completed` |
| Original queue and complete historical fingerprint before and after the cancel probe | Identical |
| Original and peer model usage | Zero tokens |

The sampled lifecycle contained `approval`, `archived`, `archived_at`, `error`, `pending_control`, `queue_position` and `status`. The status contained `kind`, and on terminal response also `reason`. No explicit cancellation-in-progress value was observed. This single run establishes the observed API dialect and actual scoped effect. It does not establish a bound on native cancellation latency or durability of the factory request. The fixture used the existing direct API only within the model-free disposable venue, with zero effective capabilities and only a loopback interface. The live TIM production GPU and Omniverse2 factory were not accessed.

The original raw result SHA-256 is `b3e8f8ea4965ab57893c2b320c50bac77aee85bce353c4d06f9fb4e4fe5e382c`. The venue record SHA-256 is `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15`. Both are retained on the operator's external evidence volume (`forge-egm-v17-result.1qz6big3`). Reproduce via the existing [disposable loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) on the recorded combined revision.

## Stage 9 implementation-readiness review

Three fresh-context Goldfish agents completed the official EGM implementation-readiness, codebase-details and style review of the [durable cancellation design](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-native-cancellation.md) at `6c73f502fa7364a4b7f5724afbfe44868248a2d0`. Each read the installed persona and standard, complete plan and linked predecessor evidence, and relevant local source. These reviews were read-only and performed no runtime tests. The initial result was FAIL. All material findings were classified PROPOSE FIX and the scoped plan was revised before code changes.

| Severity | Consolidated finding | Resolution in the revised plan |
| --- | --- | --- |
| Blocker | v17 schema trigger only authorizes version 17 (`private_unadopted_schema.py:267–270`, `queue.py:988–993`) | Explicit guarded immutable version-18 insertion with exact prior inventory. |
| Major | Missing-result continuation and acknowledgment/unavailable status precedence were ambiguous | Durable spent ordinal with optional prior result; immutable missing older result; explicit precedence, reasons, timestamps and exit status; distinguish 202 header from committed acknowledgment. |
| Major | v13 historical reader closes its CRE transaction and original callback only verifies product/receipt (`private_terminal_settlement.py:499–520`) | Explicit retained-reader path, full-scope original CRE verification, stable history digest and repeated checks. |
| Major | Evidence INSERT rowid collision could replace original evidence (`private_unadopted_schema.py:142–146`) | Existing rowid and composite-key collision guards, including file-backed replace controls. |
| Major | Adopted clock selection does not compare consecutive wall/dual-clock samples, and final observation freshness was underspecified | Explicit monotonic and wall sample discipline, durable timestamp lower bound and final incumbent one-second freshness check before transport. |
| Major | Distinguish original inference lease from new invocation-local denied-provider sockets (`private_native_dispatch.py:136–168`) | Acquire retained sockets and verified original credentials anew; verify through both writers and transport, preserve durable owner. |
| Major | Missing exact scope and named tests/CLI results (`conductor.py:304–308`) | Exact file allowlist, phased tests and typed compact returns with existing conventions. |
| Nit | The 600 seconds was described as an existing acknowledgment deadline | Explicit new attention deadline equal to the existing probe-delay ceiling. |

The fresh-context bounded Stage 9 re-audit examined revised design `a3a01f026d49a9ff9b07be8a55ccac3b07231e0a` and returned PASS for all eight consolidated findings, with no remaining material readiness issue for this checkpoint. The reviewer also noted that incumbent observation/history helpers raise `RecoveryError`, so the implementation must translate those into the specified phase-dependent refusal or held status. The re-audit was read-only. Durable reservation, retry, terminal settlement and effective STOP remain unqualified.

## Increment A — bounded transport and backoff

An independent fresh-context EGM source inspection of `81b3bce82026d0e081efd55004838f23da93bc49` returned PASS. The reviewed implementation preserves ordinary cancellation and dependency-wait behavior, uses one bounded exact-ID POST with no response body, redirect or environment proxy, and covers invalid arguments, timeout, lost response and one-attempt behavior with model-free tests. The reviewer recorded the design-review evidence update in the same commit as an administrative file-boundary exception. Runtime changes remained within the three listed increment A files.

The composed revision `812d502a203ff3a53b22e6c4cda71f65b78e86c2` passed 211 tests, zero failures, errors or skips, in `test_fabro_private_cancel.py`, `test_fabro_private_observation.py`, `test_fabro_run_inventory.py` and `test_da014_integration.py`. The initial container run had 210 passing tests and one preexisting dependency-wait regression failed because the configured host data root was absent in the isolated container. Repeating the complete suite with `FORGE_DATA_ROOT=/scratch` (the private writable fixture volume) passed. No implementation or test changes were needed for this correction. The final JUnit SHA-256 is `5bdd2cd526c83678d6291618680cc97de52eec02c72e80b5ea6d52d3958d8074`; the initial JUnit SHA-256 is `887d7a49ae816e2a6059e68be62f1c703c4dd2c60adb9d0a3697df134e81dba4`. The raw reports remain on the external evidence volume (`forge-egm-cancel-transport-result.FmR5pp4H` and `forge-egm-cancel-transport-result.pjVBjgul`). The pinned local test container had no network access and a read-only source tree. No production order, service or model was used.

Increment A is qualified at the transport-unit and existing regression boundary. Increment B, the protected durable intent and result transaction and private scoped caller, remains pending. Model-free signed end-to-end cancellation and ownership retention still require Increment C.

## Increment B implementation and qualification progress

The v18 guarded migration, immutable scoped intent/result records and Conductor selector were implemented at `dc50b9a6cde0a39d66ed4d6df0fbeb5877b972a9`. The independent source reviewer identified four major findings. The implementation-side findings were missing final custody checks on read-only replay/terminal results, ordinary COMMIT exception normalization before acknowledgment capture, and malformed timestamp/canonical data escaping typed refusal. The fourth finding was insufficient interruption and custody test coverage. Source changes at `e3a68e4759d5613ea6b6392e8478f5ae8ad68991` and `6a555d95312849ad0e6bea9a9cd41acace4b0f0f` add the predicate and result handling corrections and deterministic typed-refusal/CLI checks. The independent bounded source re-audit confirmed those three implementation defects resolved. The re-audit retained its major qualification finding for additional result-commit and pre-effect custody controls; these fixture paths have been added at `357c5befc4651b1feac424f2569ecbf3d0aebd41` and qualification is in progress. No further implementation readiness claim is made from the source audit alone.

| Isolated scenario | Observed outcome | Composed revision | Raw result SHA-256 |
| --- | --- | --- | --- |
| Unadopted v12 | One committed request and 202, terminal cancelled, no replay POST, original business projection and inference epoch retained, peer success | `0d5a98f0c0f6500f04a7205bb603850db7b9dfab` | `1a02300e8ea58c880ef17517ea10c3de508d79755a323efa1a6693580cb3b150` |
| Adopted v13 | Same scoped request and replay behavior with original native acknowledgment preserved | `43c2e289eb8d0e8d95d2a711c1a94094f8e7b70c` | `51879463eb84fab4464e6cd208cbb8b06c98a4a6a26b48bb3af3a12ff0f9d7d7` |
| Interrupted before intent COMMIT | Actual subprocess exit, raw predecessor unchanged, verified cold rollback recovered, one subsequent ordinal and actual HTTP 202 without repeat | `5755fe5dea18eaabfa0b664fd6d265df94f2ee6a` | `af2c79c0bf522317de7eda056355859bede1fda2654f4f53ef4f98b76d28c9a4` |

All three used the network-isolated model-free venue and independently verified the original job, held inference owner and unchanged business rows through terminal observation. No terminal release is performed by this checkpoint. The raw reports remain on the external evidence volume (`forge-egm-v17-result.I9TK08wg`, `forge-egm-v17-result.dPAmgfFg`, `forge-egm-v17-result.WlLVdLWW`). Subsequent corrections and expanded controls require qualification on their exact composed revisions. Local deterministic tests also passed reference schema, populated v12/v13 migration, immutable projection, ordinal cap, acknowledgment precedence, typed CLI outcomes and malformed timestamp cases; the final combined regression and signed fault matrix are pending.

### Signed fault matrix

All 11 requested arms in the serial matrix passed on combined revision `f3408cf868eec1b199e6c2b0e4c232f5df363070`. Every final observation retained the original inference owner and business rows, and the original and separate peer generated zero tokens. `cap` spent three ordinals with zero scoped POSTs, then the fixture performed a separate one-time cleanup of its disposable native process after verifying the cap. The resulting terminal observation is fixture cleanup evidence and does not count as a factory cancellation effect. Uncertain results and attempts interrupted before POST remain spent. The expanded unadopted case also exercised occupied provider, foreign observation, clock rollback and missing run before acknowledgment, plus queue/provider changes and missing or active observations after 202. The result-precommit case recovered the v18 cold rollback with the intent preserved and no result, then observed the exact terminal run without sending again. The cause-change arm preserved the counter across an original worker revocation followed by STOP.

Qualification uses controlled wall-clock samples relative to the archived witness for timeout and backoff assertions. The native Fabro processes, scoped POSTs, process exits, rollback images and terminal observations are actual disposable-venue effects. Foreign, missing and post-acknowledgment active observations, rollback of the wall-clock sample and queue/provider-verifier refusal are injected controls. The provider-before-POST and provider-before-result cases inject a verifier refusal after its actual check. The occupied-provider case uses a real listening socket in the isolated venue. The token-before-result case temporarily changes the actual disposable credential file bytes after the real POST and restores them without recording the token. These controls demonstrate the predicate failures and retained ownership, without claiming native cancellation latency or external service failures. For cases with missing or uncertain result the fixture's HTTP-status display is not a committed acknowledgment. Only exact canonical result rows containing verified 202 establish that status. The cap cleanup POST belongs solely to the fixture.

| Arm | Ordinals spent | Scoped POST count | Raw result SHA-256 | External evidence directory |
| --- | ---: | ---: | --- | --- |
| `unadopted` | 1 | 1 | `18e8ca80f43b3bb9219c05bba0d9774f38243493168603d73a8a3882ec9d42af` | `forge-egm-v17-result.FguXKnfk` |
| `result-precommit` | 1 | 1 | `d95a6d12f62b07ca9d6e0b5f6bd9717ffdf3e4ecfba2cf7a370e133224daafdc` | `forge-egm-v17-result.Eu7lfOin` |
| `cause-change` | 2 | 1 | `93b00122779ba7bc8caf392cc8e1bc73d9deabe0768ecb319fb8679c1370bacb` | `forge-egm-v17-result.k2iauCDJ` |
| `before-post` | 2 | 1 | `b964c5a82ba117d83a11a13cfd00d218a05f8fdcb5e799dc3d7530451b4e7108` | `forge-egm-v17-result.w9s0qAdn` |
| `intent-commit` | 2 | 1 | `bc7965077958ce24f10a33886a31b6574e9d57554981a72a25dfadece21a44b6` | `forge-egm-v17-result.Bt9B58YL` |
| `result-commit` | 1 | 1 | `4f2dd58877e08b3659c65116c91864d3501dc92d9e56cf7c26220b87173923a1` | `forge-egm-v17-result.wZTs3L0A` |
| `lost-response` | 1 | 1 | `e0f6d304c9723486f0be60f327310e4a081d270ef20f91eada0faeca4e051d49` | `forge-egm-v17-result.OY2MNtrE` |
| `cap` | 3 | 0 | `beb5e67145a4d7d0d50f2fee268dbfda9fa1fa5c03a7a2c7593442fb3d766dc9` | `forge-egm-v17-result.E6M8wQES` |
| `provider-before-post` | 2 | 1 | `afd85449e33326d9321e774d834a68831e73e228ae9ed627cc0a015a3c8d6503` | `forge-egm-v17-result.Eg4FJtuy` |
| `provider-before-result` | 1 | 1 | `9c376077d7e2ffdb78d68a080507882642677ef9a4899fcf86c6f307c0de3356` | `forge-egm-v17-result.uInrjSSZ` |
| `token-before-result` | 1 | 1 | `465b317ca75d399ac32521370e28a7393729904c6555accb2c3df03673f8d5b7` | `forge-egm-v17-result.b4VmTaCL` |

The original case matrix index and stdout/stderr logs remain in `forge-egm-cancel-matrix.55rP3e9o` on the external evidence volume. Each arm uses `--private-native-cancel-proof <arm>` through the existing disposable model-free venue on the recorded source. The additional active-authority refusal and result-postcommit process exit controls and full combined regression are running separately.

The three supplemental signed arms also passed on combined revision `320cca8a2f5cbae8ba1509b384f793b464797b09`. The unadopted control additionally proves original live-authority refusal before any ordinal is reserved. The result-postcommit case exits the actual process immediately after SQLite COMMIT and before capture, then verifies a single committed result and no sidecar or additional POST. The adopted case reproduces the original held v13 projection and preserved ACK with the final source implementation. The prior v12 intent-precommit proof checks raw predecessor SHA before rerunning. The result-precommit proof uses the actual page-preimage validator and unchanged original projection; a separate raw database/preimage archive pair was not retained.

| Supplemental arm | Raw result SHA-256 | External evidence directory |
| --- | --- | --- |
| `unadopted` | `90a5546eaebce3ee814b19933a7ae43e57b79d4de3d3e55a250fd8aee62785b4` | `forge-egm-v17-result.7yHkFOdF` |
| `result-postcommit` | `75ddf2a17b24e0b6aeb3a63e5677e8e802fd9bc3e927e0924edad2c4977bce62` | `forge-egm-v17-result.6dpf3CSm` |
| `adopted` | `c4f4ede2e261f617424a7cf5eedefeb0f314c0ee7b4e68dd18ae375aecb12ce1` | `forge-egm-v17-result.WnNOfEjR` |

An independent fresh-context EGM evidence audit verified all 11 primary receipt hashes, the supplemental unadopted and result-postcommit evidence and source assertions, including real process exits, provider/credential custody refusal, active authority, clock and foreign/missing observations, cause change, acknowledged-request suppression and cap. The audit returned PASS for the previous qualification residuals, conditional on the final adopted receipt and combined regression. It performed no further runtime actions. The final adopted receipt now passes and is indexed above. The broad regression is running separately.

## Final isolated qualification

The final combined revision `320cca8a2f5cbae8ba1509b384f793b464797b09` passed 720 of 721 collected regression tests with zero failures/errors and one archived HAL workspace case skipped in the read-only network-isolated container (JUnit SHA-256 `2c0f018727c860c0017ee549f43600ae33c9223a735372f1b3154c6751f71bdd`). The separate host queue, archived HAL workspace and v0.3 packager suite passed all 35 tests, including the container-skipped case (JUnit SHA-256 `74bb6a5c9f91c96e0fe55cf7dce57a6f8854cf744837f191b0ed6ad94ff20bd9`). The v0.1 RCC demo compiled with GCC 11.4 and passed CTest (SHA-256 `fbe171db705dfd19567ab2b69a67e0ad2e41bd2229530e378b36d88e8cb7da3a`). This is native demo verification without instrumentation. The 15 static design checks and all 14 requirement/verification links passed. The consolidated external archive `forge-egm-v18-cancel-evidence-20261218` contains 54 hash-verified files; its JSON manifest SHA-256 is `6ea7c7fc71c893c69df5cc18855e4b76e36d2867b6a8e122c452da78c1278b25`.

The protected v18 cancellation request, bounded transport, exact read-only decisions and ownership-preserving interruption controls are qualified in the isolated model-free scope. The 15 signed matrix and supplemental/initial rollback cases exercised the documented distinct source compositions; the remaining initial v12/v13 receipts are retained for review history. The final unadopted and adopted happy-readback paths ran on the final combined revision. The independent evidence audit's final adopted and regression conditions are both met. Terminal settlement after cancellation, effective STOP and watchdog integration, verified live attachment and full native CPU model qualification remain pending. The live TIM production and Omniverse2 GPU were not touched.
