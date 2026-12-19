# Private Fabro scheduler transfer qualification

The existing Conductor's internal scheduler adapter can acquire an expired lease for a prepared private launch. It checks the original signed worker, product, Fabro, operations and CRE journal custody. Transfer changes only the scheduler lease, order version and scheduling epoch, and outbox fencing epoch. It keeps the original execution, nonce, attempt, command, revision-2 intent, inference ownership and product charge. The new private v12 queue adds one immutable evidence row per transfer. The ordinary Store continues to use v11, with the same v11 SQLite schema bytes. [Sender contract](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-fabro-send-fence.md)

## Independent Goldfish review

Implementation Readiness and Codebase Details held the initial plan at `3515f09e`. The bounded review resolved ordinary migration compatibility, exact temporal cutoffs, SQL and Python validation responsibilities, a bounded transfer chain and windows long enough to qualify both expiries. Both reviewers gave GO on `3273e06e`. The Style reviewer identified wording around replay at equality, the two CAS counters, queue lock timing and fixture scope. Revision `c80a2949` clarified those cases.

The runtime Goldfish held combined pin `692f127d`. SQLite needed additional joins to check the exact revision-2 intent against the booked job, execution, inference owner and original scheduler epoch. Sender projection mismatches needed one scoped refusal. Targeted coverage needed to exercise changed order, command and attempt records, and changed intent fields inside the SQL write. The independently reviewed closure at `3169ab47cf8e5ddffed525abad98bcfb228797d9` corrected those cases. An earlier host run found that converting the original lease verifier to a static method broke the previous interruption fixture. The existing method signature was restored before qualification.

## Signed process evidence

Two independently run signed probes passed on final combined pin `3169ab47cf8e5ddffed525abad98bcfb228797d9`. Exit 85 after the transfer writes and before commit left the exact v11 schema, initial lease, order, outbox and receipts untouched. Exit 86 after commit left exactly one transfer through epoch 2. A second sender got a read-only busy refusal while that lease was live. At its exact expiry the second sender acquired epoch 3 and order version 5, still with the original job, nonce, attempt, command, intent and inference lease at epoch 1. Its replay returned the same transfer. The earlier sender got busy against the live successor.

Both Fabro inventories remained empty and the process traces showed zero provider connections. The five bound prepared files, three worker records, original CRE journal and held product accounting were unchanged. The durable product binding and intake receipt remained absent. These observations qualify the scheduler transfer in isolation through the existing signed authority path.

The isolated regression suite passed 397 cases and skipped the one archived HAL workspace case available only on the workstation. The workstation run passed all 167 of its cases, including that archive case. Repository checks passed all 15 static design checks and all 14 requirement and verification links.

| Evidence | SHA-256 |
| --- | --- |
| Signed scheduler transfer result | `ced24bd848de396636ea97bdc40617b0fc9523f72df341c289d0ecd15781cb5e` |
| Signed scheduler transfer trace | `bb9370a7031299618790802dd894e6d30c741c595a0f049e2fc78ed315f2f8d3` |
| Independent signed scheduler transfer result | `8bfd855b7e95f20345a6a82371b8b2c463a4bc7fe34058896e86fe6c19d6284b` |
| Independent signed scheduler transfer trace | `477739fbf620a66b133749f4aaad159879aeeace166bf971312aa1fcf0bd2dce` |
| Shared loopback venue | `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15` |
| Isolated regression JUnit | `6f7b4e8515a241436c8fb045cbfbdce7b8ae5f35264289a028f513bb5cfe26db` |
| Host AFO regression JUnit | `7d4d9bc7b6b25dce106ac415ac649a48278baf64c8da7cd06977e39cd90b5b86` |

## Reproduction

Compose the exact candidate from `70a816d9` with PR #59 commits `3515f09e`, `ac626b71`, `54d82455`, `43937f24`, `3273e06e`, `c80a2949`, `9a051e86`, `abf303cc` and `a68556aa`. Use the [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with `--send-fence-proof`, fresh scratch and the existing archived accepted architecture and sealed native intake inputs. The probe creates signed authorities with enough time for two successive Scheduler leases. Its child overrides only the AFO clock during transfer qualification. In those processes the signed scope still covers the observed transfer instants.

Run the AFO queue, lifecycle, product, gateway, native preparation, managed worker, CRE and Fabro identity regressions on that composed source. For the native worker suite use the sealed replay whose first unit has a complete operation checkpoint. The container launcher uses `-B -X pycache_prefix` and the read-only local case mounts. Run the existing host AFO tests for the HAL archive available only on the workstation.

The increment ends before the ordinary durable product binding, CRE `PENDING`, authenticated send and native adoption. Targeted cancellation, terminal settlement and attachment still require the [B2 verification](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-dispatch.md#verification-and-decision).
