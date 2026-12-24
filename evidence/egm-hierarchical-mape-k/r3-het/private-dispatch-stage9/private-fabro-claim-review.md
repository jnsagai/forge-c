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

## Stage 9 closure for isolated claim implementation

Fresh Codebase Details and Implementation Readiness Goldfish reviewed `0fc3ae81` against `1d6e76f9`. They held the claim pending the missing scheduler heartbeat in the receipt, the v11-without-projection behavior, and the distinction between an authorized commit that finishes late and a fresh replay. They identified two concrete source gaps. Published parked intake could accept a differently signed order on the same queue, and SQLite conflict replacement required guards for both the old and new sides of an update.

The bounded follow-up assessed `ea08217e7026eafeb489b02150924d71515b5668` and the queue fix `e0c6e84d`. Both reviewers cleared their findings for local implementation. The receipt now includes its original lease heartbeat. Exact eligible v10 creates the claim and exact v11 replays or holds. The response distinguishes commit-entry authority, uncertain completion and fresh replay. Every enrolled intake reopen matches its original order and envelope before opening SQLite. The reviewed v11 design also requires protected old and new identities on replacement checks. Crash rollback, lost responses, v11 writer and replay, direct mutation refusal and the zero-native-effect regression remain required on the final candidate.

## Original CRE journal and final signed authority

PR #59 now binds the original CRE directory and database through the product-signed manifest and reads its indexed journal history under the joined worker and operations fence. An independent Goldfish repeated the probe on clean combined source `fc733c5c07b91b6341c11c5875970c30cadaff22`. Both runs returned `PRIVATE_PREPARED_JOURNAL_UNVERIFIED` for a byte-identical copy substituted after SQLite opened the original. The authentic journal remained unchanged. The queue inspection showed one parked order, zero attempts and zero outbox rows. Both native inventories were empty. Five prepared files and three worker records retained their digests.

PR #60 now returns the exact signed worker time bounds after checking its retained descriptors and grant. PR #59 samples time after the last journal read and compares that sample with the joined signed interval without rounding the issue time. The combined probe on `c67302cddb7e3c7e2d0cafc370a6502bda2a4275` returned `PRIVATE_PREPARED_EXPIRED` when a fixture clock reached cutoff during the last read. The fixture again verified the original journal and rejected the replacement. Both Fabro inventories remained empty. This is the verification callback that the claim writer will call at commit entry.

| Evidence | SHA-256 |
| --- | --- |
| Original signed-journal result at fc733c5c | c5c628faf1a3877931a32c3efa5c8c110dfdb971d0019639c7bfa59ed158310a |
| Independent signed-journal rerun | 9c7deffd785adef84381c73e18ed136f70f6897877756790f412459ed84c15b8 |
| Independent signed-journal process trace | 42c733ce200dea5860a51b1cc481a94a4551317fd65961fb3e1ac0c426aa4a74 |
| Signed-journal and final cutoff result at c67302cd | 2598f01cba83749e6ed536559c0b77fa638c82325f9004662ab61e46df8fc823 |
| Signed-journal and final cutoff process trace | cf0247f6eb23c5e746a53f84d6f3c975c28b4ef2434bc8d2203466a154d59e6d |
| Independent signed-journal and final cutoff rerun | 10f69e7404603064bd457bef1cb981dabea1e5ac5982f82767e7795a501d4c1c |
| Independent signed-journal and final cutoff process trace | 54fa1820dfad5f2e0be78f4b8eaa6f72792164fcbc3e389320590d08e2c8bfb1 |
| Final container regression | 26a481d2f761833c0edc9e2a818d5cfbb5e0030a2f2db76df7af3e7ee5ab787a |
| Same-source archive and migration regressions | bd31dfa18c2d1888bc97b9e86c34cc19ff03d5f5da973fa0b5d17be756aa6090 |

Use the [loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with `--claim-journal-proof` and the sealed pilot archive. The independent clean-pin repeat returned both expected refusal codes. Its trace recorded exactly two Fabro executable calls, both to start disposable servers, and no connections to the inference provider port. The final regression passed 161 cases in the container. The one optional HAL checkpoint case skipped without its historical workspace and passed on the same source on the workstation. Three additional migration cases passed there, including rollback of the exact selected migration prefix. Static design passed 15 checks and SDD-1 passed all 14 requirement references. The initial local signed test selection used PR #59 alone and could not import PR #60's cohort code. The final signed suite used the stated combined pin.

## Signed atomic claim and replay

The existing Conductor now claims one parked order on exact schema v10 using the original operations fence and verified product and worker grants. It migrates to v11 and commits the finite mission, linked order, attempt nonce, outbox, lease and lifecycle events in one SQLite transaction. Exact v11 permits receipt replay while the signed authority remains current. Receipt replay preserves the originally committed nonce and requires no new scheduler lease or native call.

The first independent implementation audit found ordinary opener, SQLite replacement, post-commit cleanup and typed replay gaps. The final source excludes the reserved private queue and its inode aliases from ordinary Store paths, protects private rows and their destination keys, preserves the owner marker, retains unknown outcomes after commit, and types malformed stored records and worker grants. The code check closed both final residuals on `2514548d7b7e2615bf44c7cdddb85f0a41239ac2`.

The signed public command was exercised against the sealed native inputs, actually enrolled worker, original CRE journal and two disposable Fabro peers. A child exited after writing the attempt and before commit. Recovery returned exact v10 with byte-equivalent schema definitions and the original nine table snapshots. A second child lost its response after durable commit. The recovered v11 receipt identifies one `DISPATCH_PENDING` attempt and one `IN_FLIGHT` outbox command. A fresh public Conductor replay and an exact intake resubmission preserved every row and schema definition. The malformed worker grant and STOP each refused with unchanged queue state. Independently repeated controls preserved all five prepared files, three worker records and the original CRE journal. Both Fabro inventories were empty and the process trace had zero model provider connections.

The direct controls also exercise signed and lease expiry before COMMIT, an authorized COMMIT that finishes after cutoff, a replay that expires after database close, a directory-sync failure, authority teardown failure, lease takeover, incomplete and malformed v11 records, and row-identity conflicts on protected tables. The ordinary queue control confirms that an explicit private path or inode alias cannot open or migrate the original queue.

| Evidence | SHA-256 |
| --- | --- |
| Final signed crash and replay result | 9b2467823a0c80cdd0f10fa71b035f75b34cee6a5ee90529304524ec63440722 |
| Final private process trace | 4cbb50cd6a06c3747c3fea5bf4d5874bdd674400e6d8785458022f7add6be8be |
| Independent signed rerun | 5147f9a6bd809d2f7fbadded041a63f300bb47edbeb8ddfc811e842ff92de946 |
| Independent process trace | 3dbcb2a626b763a27a79f20c49d95fb55ce22e5d6800b82efb0a1476fbe60f50 |
| Shared loopback venue | 8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15 |
| Ordinary scheduler, queue and archive verification | fb8753f95adccf4293cf9bcbfdd6c47a8146f921ba3361f2f0d3914b24623fc2 |
| Combined signed intake, private claim, worker, AFO and CRE regression | d9d0892c9d4d68518ce9af3b79879e09c99a6c2323963044880bb911565277ff |

The combined container suite passed 226 cases. One historical HAL checkpoint case required a workspace outside the container and passed on the same-source workstation run, alongside 19 ordinary queue and scheduler cases. All 246 cases have passing evidence across the two venues. The static design checks passed all 15 cases and the SDD-1 check verified all 14 requirement references.

Use the [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with `--claim-proof`. The final pin composes the prior signed authority runtime `c67302cd`, the current claim schema from `a7bc3da4` and PR #59 implementation commits `fe0afe2c`, `f79bda37` and `e2e29ce5`. It keeps the worker authority API from PR #60. The phase verifies one durable claim and replay. Native send, original execution adoption, cancellation and terminal settlement remain in HM-T09c.
