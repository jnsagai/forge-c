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

## Claim revision 0.3 and shared transaction

The follow-up Stage 9 technical and Style reviews held the mutation at `d55fea994ccbfc26c3c840e43f6ac888bbe3c47b`. The first Codebase Details invocation was incomplete. A fresh, read-only replacement returned the Codebase Details verdict. The main findings were an ambiguous source composition, missing original CRE journal identity, underspecified SQLite transitions and mission preimage, and unclear distinctions between signed authority and scheduler lease expiry. The proposed resolution at `1997c5aafa95400360b6b74611a47c18050f0c1f` specifies original signed journal custody, complete migration history, exact transaction order, a frozen receipt and the individual failure checks. The independent re-audit covers that revision.

The independently scoped source change `586f410f` extracts the existing bounded CLI envelope reader and descriptor-checked queue transaction. The writer now shares one existing-file identity, journal sidecar and pre-commit verification path. The parked-intake CLI keeps its original result format. This change contains no claim mutation or dispatch entry.

Combined source `b3a9b9a4e989ae8b55253c8a4e25525a29950f07` passed 81 signed intake cases with zero skips. The first container invocation omitted the required Python bytecode-cache prefix and failed at the existing source check. The repeat set the documented prefix and used the same clean source. The signed CLI probe repeated the earlier parked-path result on that pin, with one queued order, two lifecycle events, zero attempts, zero outbox commands, zero Fabro runs and no changed prepared files. Static design passed 15 checks and SDD-1 passed 14 requirement references.

| Evidence | SHA-256 |
| --- | --- |
| Complete signed-intake regression | dbdc5075f9d4d8bd52e850103161f5422cdcddec8f4e05176e4a5cccd3380780 |
| Parked CLI probe | da8e0145b194c81bc76951c159bc4e21364e44730dfef93774fdcd4b56cdc183 |
| Venue report | 8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15 |
| Isolated process trace | db46e3acfc3a5c4e5b2f289785fb077e0b05f8b74945dd903b51f49939b67a2f |

## Bounded technical re-audit

Fresh Implementation Readiness and Codebase Details Goldfish independently reviewed the exact `1997c5aa` plan and `b3a9b9a` source. Both held the claim mutation. The next candidate records the decisions below. The earlier held verdict applies until the revised design and implementation evidence establish the exact scope.

| Material finding | Candidate decision |
| --- | --- |
| The existing queue context owns commit and can fail a directory sync after SQLite commits. The worker and B1 checks sample time before additional I/O. | Place the claim’s final verification inside the writer just before COMMIT. Read the authority and live scheduler deadline after the last verification I/O. Preserve the committed receipt on an unknown response. Test expiry before COMMIT, expiry during COMMIT, and a failed directory sync after COMMIT as separate outcomes. |
| A second order can link to the claimed mission. The projection had ambiguous field counts, versions and epochs. | Require one link in each direction and check all six durable records. Freeze the exact schema, version and payload mapping. Keep scheduler fencing distinct from the original operations epoch. |
| Parked intake needs explicit migration targets and exact history. CRE must verify the actual signed SQLite inode and read current history. | Specify the existing statement-by-statement migration executor’s targets and retain the original journal descriptors with a fresh read-only lookup in the commit boundary. The parked-intake custody check now rejects both missing and duplicate migration rows. |
| Ordinary reconciliation queried native inventory on an admitted private-only queue because it had zero running orders. The earlier synthetic control began with a private order already running. | Defer native inventory for a private-only queue with no running orders. Exercise both admitted and running private states. A genuinely empty ordinary queue keeps its inventory callback. The signed public claim control remains due with the claim implementation. |

The claim record schema passed Draft 2020-12 validation. The review addressed the existing isolated private work path. The sender and operational STOP still require independent verification and their existing release decision.

Combined source `1d6e76f9ee3b207279ca6f7f7291f371ed518c6d` passed 99 tests in the isolated container. These include all 83 signed-intake tests and the admitted private-only and empty ordinary inventory controls. One legacy archive checkpoint case skipped because the container lacked its historical HAL workspace. The same test passed on the same source with the existing archive available on the workstation. The resulting 100 cases all have passing evidence across the two venues. The first targeted inventory check used a system Python without the repo’s HTTP dependency. The repeat used the installed project environment.

| Evidence | SHA-256 |
| --- | --- |
| Combined signed intake and inventory regressions | c0f91c1002e3dad2a7c88eaf5d80d55de1a702c1ccf113237cacf83754d93891 |
| Historical HAL archive checkpoint follow-up | f052998d474ca01680b09b5ce794963f5839da1deafa57d4162f580f31de740b |
