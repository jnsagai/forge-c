# Goldfish readiness and signed baselines for private pre-send closure

This evidence covers the design of closure before native dispatch and the existing signed predecessor states. The [implementation plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-pre-send-closure.md) adds a separate closure decision only after current ended authority and the original CRE journal establish that no launch started. The v16 writer, migration and restart behavior remain unverified.

## Stage 9 findings and disposition

Three fresh-context Goldfish reviewers used the installed EGM 0.2.0 Implementation Readiness, Codebase Details and Style personas. The reviewed plan was `34d0f446b5eaceff1112f7d6172369a52d2f91ec`, SHA-256 `16f8093bd2157021ce8f145a469ba48d954a78b6a7369a84ad87437c40154bd2`. The reviewers inspected exact two-head source `1668f2af4a6d80990f7d30b64b63d5fc7f71cc49`. All three required revision. Their reviews were static.

| Severity · decision | Finding | Resolution in revision 0.2 |
| --- | --- | --- |
| Blocker · PROPOSE FIX | Queue versions v10–v12 do not identify the signed manifest version or the executing checkout. The existing historical reader also cannot independently recover a launch witness that does not exist before PENDING. | Scope the new qualification to v2 manifests created on the exact candidate source. Authenticate enrollment from the bound queue/root markers and authenticated original operations ownership. Keep previous pins and v1 manifests held. |
| Blocker · PROPOSE FIX | The existing correlation lookup skips invalid JSON, and a v10 order has no nonce from which to derive a candidate event ID. The effect payload does not independently supply its idempotency key. | Inspect bounded SQL and strict canonical audit data, join SQL and body identities, and use both the first-attempt correlation namespace and any known derived ID. Hold malformed or contradictory evidence and explicitly allow well-formed unrelated rows. |
| Blocker · PROPOSE FIX | v15 expiry expects a REAL product deadline even where no job was booked. Chronology omitted dispatch intent, and replay could not authenticate the worker reference without its old authority files. | Define typed v16 cause members, exact optional product deadline, original prepared cutoff, timestamp sequence, current-control rechecks, and the protected worker manifest and policy record needed for original-epoch replay. |
| Major · PROPOSE FIX | The sender may leave an empty receipt directory, a staged binding, or two hard links before PENDING. No retained CRE record identifies the original inode at that point. | Accept exact observed sealed staged, linked or published artifacts, verify custody and preserve them by name, inode and digest. Hold an unsealed stage, contradictory receipt or foreign artifact. |
| Major · PROPOSE FIX | The v15 migration guards and reconstructed `RUNNING` state do not cover pre-dispatch failure. The first-read prefix, proof fields and ordinary lifecycle constraints needed exact shapes and order. | Define the producer event prefix, frozen v16 transition sequence, schema guard replacements, no-dispatch proof and exact `NOT_STARTED` release projection. Scope replay to typed predecessor row substitution and preserve the original accounting and owner identity. |
| Major · PROPOSE FIX | The first-read, cold unlink, first-write, COMMIT and replay guards lacked an exact chronological sequence. Verification referred to earlier source heads for new v16 evidence. | Name each authorization boundary, require a new clean candidate composition for v16 tests, and record exact repository paths and separate no-effect, mutation and signed-regression checkpoints. |

## Signed source baselines

The legacy preparation probes on `1668f2af4a6d80990f7d30b64b63d5fc7f71cc49` reproduced v10, v11 and v12, including a committed PENDING record and matching audit without a native run. These controls test preparation behavior. They do not prove historical v2 custody for those predecessor images. The first local compatibility invocation used the ordinary contract registry for the execution-lifecycle schema and was refused. A corrected invocation used the installed durable validator and passed all five shape checks. It showed that v10, v11 and v12 can each apply the existing v15 reference DDL inside one memory transaction and roll back exactly. Both proposed `NOT_STARTED/NONE` liveness projections satisfy the existing lifecycle schema. This does not test new v16 DDL.

The current [handoff probe](../probe-private-native-fabro-handoff.py) adds `--witnessed-before-send` for the first five arguments below. It checks read-only same-source historical custody, attempt-wide CRE absence through the incumbent readers and unchanged protected files after STOP. The candidate composition is `7f49dd55c93e859729eb172d74231c40ae4508b2`, whose parents are PR #59 test source `8f6592c135fbd9efc6b2b289ab28f7f3fb946844` and PR #60 `6d3d58a06c99aea281c3c63bdc8e872de20bea57`. All tests used disposable Fabro and no model inference. The test only observes the existing producer stages. The new, stricter absence reader remains to be implemented.

| Venue argument | Verified predecessor or limit | Raw result SHA-256 |
| --- | --- | --- |
| `--park-only --witnessed-before-send` | Parked v10 with a v2 manifest and no attempt, command, or run. Read-only custody remained valid after STOP. | `e65ed29247be6521d5591bbcec31b52e2b387c84f6f8cb186a76a185a87c1883` |
| `--claim-proof --witnessed-before-send` | Claimed v11 with exact attempt and outbox, no booking, no CRE launch effect and no run. | `d47c1cf53ed9dcc5776506ba4490937d913ecea7554c4efae634498649574c46` |
| `--reservation-proof --witnessed-before-send` | Booked v11 with original `NOT_STARTED` execution and its held inference slot. No request or run. | `6fd8d2949b9db3df0ab171432fd065c6934d009f79f4a918b68bb0aef8efd03d` |
| `--dispatch-intent-ack-proof --witnessed-before-send` | v11 with an exact committed dispatch intent and `POSSIBLY_LIVE` execution. Its original CRE journal still proved the absence of an effect. | `af932a21005775cbf306a3f26e19413f02fe6325c98a44a693eba7cf6a85d56c` |
| `--send-fence-proof --witnessed-before-send` | v12 with exact scheduler transfers and the original held inference lease. No CRE or Fabro launch was recorded. | `7efb5fcc5f9060d5fe5fe297ea6991389191795993bc91ad2a72a696f2c05bf5` |
| `--native-send-postcommit-proof` | The prepared v2 sender committed one PENDING effect and one audit, then refused the native call after its authority ended. Zero original or peer runs. The empty native catalog cannot establish absence here. | `702e5c51787a9430545393010974f6d2ec53b5db273327f232a8c980aa4a5133` |

Each of the five absence arms verified the original schema under the retained historical reader and compared protected fingerprints before and after the read. The separate postcommit control confirms the reason for holding a v12 PENDING image. None of these arms closed an order or released a slot. Raw reports and fingerprints remain in the private evidence archive.

## Bounded re-audit and read-only reader checkpoint

The independent Implementation Readiness Goldfish reviewed `175a924120e028ce79b042d29f12a9a1cb2eea3f` and held full v16 implementation readiness. It confirmed the exact-source v2 eligibility and ordered write/readback design. It found two omitted private audit states, the lack of an aggregate audit byte ceiling, the need to identify the original worker enrollment for parked non-STOP causes, and gaps in the terminal-only SQL freeze. The plan now requires the existing five-state set, exact untruncated correlation and ID derivation, a bounded stream and byte limit, exact original worker enrollment for original-epoch causes, and explicit terminal SQL protections including the lifecycle forwarding column. The amended writer design and v16 release still need verification.

The first reader checkpoint adds `SideEffectJournal.verify_private_pre_send_absent`. The new method is called only by the signed fixture at this checkpoint. The incumbent CRE dispatch and historical readers retain their original entry points. The reader requires the caller's existing transaction and checks the expected first-attempt namespace, all five derived IDs when a nonce is known, canonical audit coherence, bounded row and byte counts, and valid unrelated private proofs. It performs only reads. The closure transaction that will hold this proof across a new queue write is outside the checkpoint.

At exact combined source `aedef6bf9b07667efab582b068218a425901bc0a`, the same six signed arguments as above exercised the stronger reader. The five absence cases passed and left the enrolled queue and CRE journal unchanged. The PENDING control held the original v12 image with one durable effect and one audit, despite zero original or peer Fabro runs.

| Signed case | Raw result SHA-256 |
| --- | --- |
| Parked v10 | `639903f0113298d546f1a083352007c93c87612aea5c5ffaad8b916801fc3416` |
| Claimed v11 | `b28d64ce8210cea2f81c56ab5903ef344e4b107324b7933667a0ac054631c8e2` |
| Booked v11 | `89f92d66010085abe40c703dfc00d29c8068d5b4de8e80945bd3fe3beb13c76a` |
| v11 dispatch intent | `0fda4f525a14bf31b85335a693d27098ed26bb533d40cff0cdb0e6a900f2deea` |
| v12 send fence | `0cf4eb98551ebefd8b0692f1882fca748cddfc42bd23c92fc148abf7852bdf12` |
| v12 durable PENDING, held | `8fd95ec2c0d223d871258d4528ed4c5e0d86440a03360fa6623b5d37d3bc7f85` |

## Corrected reader verification

An independent EGM Codebase Details review of `aedef6bf9b07667efab582b068218a425901bc0a` found three Major issues. SQL initially bounded raw bodies but returned unconstrained keys and metadata, and it conflated an oversized unrelated receipt with a legacy SQL `NULL`. It also held a valid unrelated retry event with a private correlation, and the five derived-ID tests could fail for the wrong predicate. The revised reader bounds every selected field, distinguishes SQL `NULL` from a clipped receipt, and applies private producer checks to unmatched `cre.side_effect` rows. The derived-ID controls use otherwise admissible canonical ordinary audits. The reviewer independently checked the corrections on `5831e7a234cb852792426dd99fe2b8952772f3dd` and closed all three findings. This was static review. It covered the read-only reader and its checks.

The final combined source `5831e7a234cb852792426dd99fe2b8952772f3dd` has parents `2df65aba47934b348f6e6b52ebeb1fea8e37a2e7` and `6d3d58a06c99aea281c3c63bdc8e872de20bea57`. All five signed v2 predecessor observations passed after STOP with the stricter reader, no native runs, and unchanged original queue and CRE fingerprints. The sixth arm held on one PENDING effect and one audit, also with zero native runs. The same six probe arguments and model-free venue reproduced both positive absence and the expected refusal. No closure writer ran.

| Signed case | Raw result SHA-256 |
| --- | --- |
| Parked v10 | `7b0854fb2686169c62cdc5e76a84e8eb031d08aeaa81a1b59736eb0437aef550` |
| Claimed v11 | `b69d180a2c1f42b57d3ffedb85d5fe731e55766ea6b82ef8e25e79070e6cc696` |
| Booked v11 | `4b625a48b5080c365523cee2430886c378c064467cb7984748c91fc23dce4bed` |
| v11 dispatch intent | `57ac2f9d5450bd0e214f830045976db6489248368052058d957c0a7fcb4e3b70` |
| v12 send fence | `30413f305c574804443412e009ccd8cfb924ed4f0ebd7e31a1c85e03b3e45661` |
| v12 durable PENDING, held | `9c9a2e98f259a240b04d8fa238c3c52b4532f0ae61f1cd039d7485e1640513dd` |

The CRE recovery suite passed all 50 tests on the final PR #59 implementation. JUnit SHA-256 `17fb6383582e635435b4524f1f8a8f264852b1dfb9f592fae0026763cc0d6914`. The combined regression passed 517 tests with one archived HAL skip inside the isolated venue. The archived HAL case passed separately on the host. Their JUnit digests are `a5236fd2299913ab76607f3d3030097eda084a2bc85c0a9b5de3b76115720736` and `e2be422a78edbe24cbbcf63acdefd1b188fd8dc1e5f01181f55092041ea499bf`. The combined source passed the 15 static design checks and all 14 requirement and verification links. The original v15 qualification remains the evidence for adopted settlement. The next checkpoint joins this reader to the exact predecessor and guarded v16 writer, then exercises crash and replay.

## Reader and in-memory transaction checkpoint

The fresh EGM Codebase Details review held `ab152d18662dbce0bb4ca40f35927ddcf63a3ae9` on named file rechecks, the missing original admission timestamp, and the fixture's use of two clock domains. It also found that extra mission, link and control records could escape the check and that an originally enrolled ACTIVE worker was excluded. The bounded follow-up at `232a26e016aa2d4d1f579d73abcf9ea2a059eb4f` confirmed the inventory and file rechecks and the worker mode change. It held on ordering across the admission and reservation transactions, a circular clock test, and missing binding and identity controls.

The revised reader checks the parked event tail against the original claim heartbeat and the booking against the completed claim event tail. It reopens both binding names and the receipt directory under retained custody. The signed v12 fixture carries its own integer-second successor heartbeat into the observer and checks one microsecond before it. It independently verifies original SQL row digests and receipt identities. The graduated binding fixture verifies all three permitted named states and refuses the same bytes on a substitute inode. The signed parked control uses an ACTIVE worker and a controlled clock to check expiry at the prepared cutoff and matching revocation precedence.

The new v16 reference schema and terminal projection run against in-memory copies of the disposable signed predecessors. The store rejects a file-backed migration to v16. The original queue and CRE fingerprints stay anchored in read-only transactions. These controls supply evidence for transactional row creation, once-only release in the copy, and rollback. Qualification of the file-backed writer still requires exclusive custody, cold rollback, crash and committed readback checks. No Omniverse2 service or production resource was used.

The separate Codebase Details review of the memory SQL at `15941a20e5875426beacc440a5686b23cc360d77` found two blockers and two majors. The v12 receipt must match the retained transfer before capacity can release. Lifecycle SQL must check the actual assigned event ordinal, including an explicit negative value, and validate the event body. Reference migration must require an in-flight transaction. The release control must retry the release itself using its original owner. The single follow-up at `f5b5736672ddec82c105053097bcfe7adb4fc69d` confirmed these corrections and identified a remaining JSON type mismatch. The current trigger requires an object payload and an array of evidence references, and the negative test checks both serialized-string forms. The final correction was exercised by deterministic tests. No further Goldfish review is claimed.

The final combined source is `adbf0c4c05473f5ebd39ffcdda9e995351897628`, with PR #59 implementation parent `04d422aa02bb988b4b294f09ce1f04a1968b3402` and PR #60 parent `6d3d58a06c99aea281c3c63bdc8e872de20bea57`. The two-parent checkout uses the previously reviewed resolution of the SWE.3 order merge conflict. The signed probes use the project loopback-only Fabro venue and archived inputs and record their exact combined commit. The in-memory tests attempt an independent second release on each booked copy and verify that the holder and epoch stay unchanged. The v12 arm also refuses a contradictory transfer digest before the valid projection. The parked arm applies the EXPIRED and REVOKED projections to isolated memory copies as well as STOP.

| Signed case | Verified outcome | Raw result SHA-256 |
| --- | --- | --- |
| Parked v10 | STOP, EXPIRED and REVOKED project and roll back in memory. An originally enrolled ACTIVE worker authorizes the non-STOP causes. | `1f7a305852b0a14a0e08c7e7879fe48346ab327114fcdeae16c69f722452c5a3` |
| Claimed v11 | Existing attempt fails and command is quarantined in the memory copy. No booked slot exists. | `51387df6a4ee178f03aee508b07b3a71eed0ec262ef8964646e9687869ec12f8` |
| Booked v11 | The original inference slot releases once. A direct retry leaves its state and epoch unchanged. | `cdf52eabf8c0a91ebe70a1559693cb9f4380f299c3688b7e403af1780537ede8` |
| v11 dispatch intent | The original intent stays in evidence and the booked slot releases once in memory. | `1d2fd86da4d8d4fc24ffe4b47fbbf77058962576b768ab48948200a12c118e37` |
| v12 send fence | A contradictory transfer digest is refused. The no-binding, staged, linked and published states each project and roll back in memory. Same-content inode replacement is refused. | `f1fbdc6d44ad63092bf5cce10f1873536651b12503a424501d435b277a438f54` |
| v12 durable PENDING | CRE absence is refused and no memory write is attempted. | `38a9deabb54f07ae0fad87991f83509912a2939eafc3182b8b217c6a8ef95e64` |

The isolated container regression passed 517 tests with one archived HAL case skipped. JUnit SHA-256 `4a78f3ed0a6787a107340eca27d0a4c6bb8eabf198e573ffd328491fd5f28d5f`. The 25 queue tests and the archived HAL case all passed separately on the local workstation. JUnit SHA-256 `e9cc70d61b9c907dd4f83c0f1f51686e59139715d3837cdbcf3c3217a707aead`. The static design suite passed 15 checks and the extension traceability test verified all 14 requirement links. The prepared predecessor and guarded memory transaction checks advance HM-T04 and HM-T09c. Both tasks remain open for file-backed recovery, and EXP-001 still requires its separate native CPU venue.

## File-backed v16 closure and read-only acknowledgment

The official Stage 9 Implementation Readiness and Style reviewers held candidate `7211d8967b5d01c4906c686afeabfa95e486443a` on missing file-backed original-epoch causes and binding publication states, incomplete migration and acknowledgment controls, and an untyped malformed worker enrollment. A Codebase Details invocation failed in the review service's automated cybersecurity risk check and produced no review result. The independent Implementation Readiness and Style reports remain the source of the recorded findings. The bounded fresh Implementation Readiness follow-up at `5f9765963f44deaf79f3779945dd3c709327dd3b` confirmed the material corrections in the actual scope. It found one remaining type-exactness nit for JSON device/inode components, corrected by canonical typed comparisons and exercised in the final signed matrix. No additional reviewer success is attributed to the failed invocation.

The actual Conductor entry uses the original retained historical custody and one anchored CRE reader through the exclusive queue transaction and acknowledgment. Its v16 migration authorization is attached to that transaction. The writer validates the original predecessor, the ended cause, and exact terminal rows. The committed acknowledgment reconstructs the original rows and reuses the audited claim, reservation, fence and CRE checks. The final candidate excludes the exact closure and the two bound release-proof rows when checking the original projection. The original cause and captured policies are available for replay after the current authority changes.

The final signed combined source is `4090fc85a7c4052d8c929e04d6dff6bf3ae2f64a`, with PR #59 implementation parent `da4974b9cae911634e91a07ab2df52d0d76e813b` and PR #60 parent `6d3d58a06c99aea281c3c63bdc8e872de20bea57`. The reviewed merged SWE.3 order resolution is `d73385a224420e8f252a414cf52b7cd188f39146`. Each raw result records the exact combined commit. The tests used the [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with the pinned image and archived inputs and `--prior-intake` as in the earlier terminal rehearsal. Append the following flags to the existing signed venue command. Each positive arm closes the actual disposable file-backed queue, checks the exact v16 receipt and final order, verifies one epoch advance for an already booked slot, and confirms read-only acknowledgment after a newer STOP, RESUME, retired policy/worker-marker files and the original Fabro server stopped. Each original Fabro and peer catalog is empty before the server stops. In a separate child, the fixture forbids all network connections during closure and replay.

| File-backed case | Probe arguments after `--pre-send-closure-proof` | Raw result SHA-256 |
| --- | --- | --- |
| Parked STOP and process loss | `parked --pre-send-closure-faults` | `c9d420efdd0503ecef7adf2391015c9f47a2990898e692b077b646cf1c458cba` |
| Claimed STOP | `claimed` | `b141c33cd67651a670ea6cd70752a969f9aa7809d604677f7b2c5472d7a2b51a` |
| Reserved STOP | `reserved` | `a851523913c07b7a34db20edb8f44b5b35417edd925d4c3f1d0bd32c279cab30` |
| Intent STOP | `intent` | `6fd96c3c6d9bf0a0307ddd5b6051b9d986f81f03a148339f34844b9de7c60d54` |
| Unbooked precise cutoff | `parked --pre-send-closure-authority expire-prepared` | `c5537343304a3fa34a7f7c209a950226a89a28b79bcf699f28895318b1403b8c` |
| Booked precise deadline | `reserved --pre-send-closure-authority expire-booked` | `bed8a593b23b649d75a98102a61512efcee5581ca2568740267e87e40c91d45d` |
| Original product revocation | `intent --pre-send-closure-authority revoke-product` | `5d95b641221d7344964129ba1f9ae3f07e1e9a9ec17bae76fad6a562dceea146` |
| Original worker revocation | `intent --pre-send-closure-authority revoke-worker` | `7ea573f7f8a6420da27646fcef17e1d19dcde005304fa81fd0a388d392ce5481` |
| Staged publisher interruption | `fenced --pre-send-closure-binding STAGED` | `f1e0ce4b53b1ddc6fe83d7261ca16f20cfe6b5284c5a1ba1d75dd89b6d044058` |
| Linked interruption and uncertain COMMIT | `fenced --pre-send-closure-binding LINKED --pre-send-closure-faults --pre-send-closure-commit-fault ack-io` | `2e4817954906b255961b4a6cca7ced46e9795c217df18c9ed3b22f2fa3b1d816` |
| Published binding | `fenced --pre-send-closure-binding PUBLISHED` | `ae28aecfd6795dc77161b8c3771a51a3e9c7e137f3e5becd1410ebcac14b4294` |
| Durable PENDING without native send | `pending` | `008d0019a408f5d966c0f95c90975084ca70f303294da90438b4bb59bab038b2` |

All 11 eligible arms committed one file-backed receipt. Eight booked arms advanced the original inference-owner epoch once. Three unbooked arms retained no resource row. The genuine CRE PENDING control refused before a writable queue open and preserved the original fingerprints. The expiry arms also refused one microsecond before cutoff and held when the original worker marker contained malformed policy or device/inode field types. The three v12 binding arms exercised the actual product publisher and retained both binding names, exact inode, mode, link count, content and receipt-directory identity through closure and replay. Each refused a same-content replacement inode at read-only acknowledgment. All eligible arms verified old-reader refusal and preserved an unsupported rollback sidecar on a committed v16 queue. The original v10–v12 and CRE file contents and identity, except the expected queue commit, remained bound to their original fixture.

The parked fault arm refused a final backward clock, exited before migration and after migration, verified the original cold queue and recovered through the existing guarded rollback path. It exited after the completed write and before acknowledgment. The linked fault arm additionally interrupted after the original owner release and before COMMIT, recovered the exact cold predecessor, and returned `PRIVATE_PREPARED_COMMIT_UNKNOWN` when the captured acknowledgment failed immediately after SQLite committed. Both obtained the original terminal receipt from the read-only reader and did not release another slot.

The 517-regression pass remained valid on the final composed revision, with one archived HAL case skipped in the isolated container (JUnit SHA-256 `6c7fbdfa30b16bbb75bcc145e6d0c95bd7c55b153fa4995e6ac1628b9d1846d9`). All 25 queue cases and the archived HAL case passed on the local workstation (JUnit SHA-256 `40cdb34f216d2023ca2eb49270ef35b45baf6fbf9fc72f2796b6a144e3e9d11e`). The 15 static design checks and all 14 requirement traceability links passed. The previous v15 signed ended STOP route also passed on the new exact composition using `--native-terminal-settlement-proof --ended-native-settlement stop`. It retained one original native run, no peer runs, and read-only ended replay after Fabro stopped (result SHA-256 `746237c3e6cf8d263d87b0536b2b106a05e6523aa15e8875c5643e5d15e08e40`).

Canonical SQLite schema digests for v10–v15 were identical to the earlier composed `adbf0c4c05473f5ebd39ffcdda9e995351897628` baseline:

| Version | SHA-256 |
| --- | --- |
| 10 | `fe18e5fd28dffac46f3389c494f2a8a376f2a4876118e3fddde91210dbb5b41d` |
| 11 | `0d9aaa270a49edf47591d7434358c72827beaa3838a51a63b29791b0e2b3980f` |
| 12 | `c5fdf180c260c195532d6378ad7c740924fb59289796268d8adfc678219cb9d5` |
| 13 | `b3733ed12d7377c8ca80e9a068845c8e131f66909543dcd4a0346ff07d004786` |
| 14 | `3acb9b42104e40e81472ce519a5ef9cf7f578bad2eae4070849cd2755574c088` |
| 15 | `292df3c7ede2d6d64c233b2d18c728ba7aef481423710e854ddacf2edfbc381d` |

The file-backed writer and the specified signed matrix are implemented and reproduced locally. Individual negative inputs covered by the original CRE and queue unit suites are distinct from a signed file-backed qualification of every refusal case in the plan. HM-T04 and HM-T09c still include late unadopted native terminal recovery, live cancellation and verified attachment. Model qualification and EXP-001 still require their own CPU venue. The live Omniverse2 TIM run stayed outside all of these execution venues.
