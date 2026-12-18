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
