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
