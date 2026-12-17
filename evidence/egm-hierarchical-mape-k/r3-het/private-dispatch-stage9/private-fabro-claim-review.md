# Private Fabro claim prerequisites

Fresh Google EGM 0.2.0 Codebase Details and Implementation Readiness reviews assessed planned claim revision `4b79c421`. Both held the full claim. The scope cleared separately was read-only proof of an already enrolled worker under the original operations fence. [Claim plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-fabro-claim.md)

PR #59 now joins signed prepared intake to enrolled worker authority and validates the original Fabro process. Ordinary AFO launch, deadline, reconciliation and validation paths defer marked private orders. PR #60 verifies the current enrolled worker manifest and publication state under the same operations fence. The queue claim transaction, durable replay and terminal settlement still require independent verification.

The isolated probe on combined source `0b06f304e3910ee9239cb99434747620859076ad` joined the signed parked order to the enrolled worker in the loopback OCI venue. Both disposable Fabro inventories were empty. The five prepared files and three worker records retained their bytes. When the original Fabro process stopped, the proof refused with `PRIVATE_FABRO_PROCESS_UNAVAILABLE`. A fresh Goldfish independently reproduced the result and confirmed idempotent public CLI replay in a separate parked-mode probe. The latter preserved one queued order with zero attempts, outbox records and native runs.

| Evidence | SHA-256 |
| --- | --- |
| PR #60 worker ownership regression, 20 passed | 94c67ddf5f74d6aab8e254986834fca03a6e9829578e97d75629f90f59d2b31a |
| PR #59 ordinary AFO queue regression, 59 passed | dc330064f80ce8157b27975c31264a79eb13f8b1c8ff50cd31b25dac351ce3e7 |
| Combined signed intake regression, 81 passed | eb069d35fb2fad517b60e90788e7bab816c43731145f587d79056c2782c68123 |
| Joined worker probe | 68a07d3497bb17cd042aaac329644a092ba0fd76a43986dd9a5b71c8a4d12ddf |
| Independent joined worker probe | b6988b6273c4d6e79e6ab63f860bd38658a1e285cda8553361a4ffb8213b379d |
| Independent parked CLI probe | bbd2e3b581d686f3d662f001f98475623cc8cf924224d18e2329a661c840515b |
| Shared venue report | 8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15 |

Use the [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with the pinned Fabro and sealed archive. Pass `--worker-proof` to the joined probe to verify worker custody or `--park-only` for the CLI and queue replay control. The raw traces and regression logs are retained in private evidence storage.
