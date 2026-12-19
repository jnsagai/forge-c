# Private intake queue Stage 9 review

The installed Google EGM 0.2.0 Codebase Details and Implementation Readiness Goldfish independently reviewed the private intake plan at e139e2ac. Both held the private writer and cleared the ordinary submission guard as a separate increment. The guard checks the same bytes used for hash verification and rejects either exact private marker before ordinary approval or a queue transaction. It retains the existing public read-only validation contract.

| Finding | Disposition and decision |
| --- | --- |
| The ordinary Store constructor can migrate, chmod and configure WAL before an outer identity check. | Blocker. Revision 0.2 proposes a descriptor-pinned existing SQLite connection, no-clobber bootstrap, sidecar custody and operations checks around all mutation. The storage experiment below confirms the candidate mechanism under namespace replacement. |
| Older Store versions accept newer schemas and ignore new scope fields. The earlier rehearsal also created unmarked private rows. | Blocker. Add a parked-order fence in the DB as well as application checks. Reject old private stores. Preserve ordinary previous-schema rows through the existing migration owner. |
| B1 can change a queue conflict into a generic validation refusal, and ordinary conflict auditing can write after rollback. | Blocker. Preserve the private queue refusal across the verification context and keep ordinary conflict audit behavior only for normal-to-normal conflicts. |
| CLI parsing, writer wait, operation lock, migration and sidecar acceptance require exact tests. | Major. Use bounded private input and SQLite IO, signed same-ID conflict controls, isolated process evidence and exact stored event types. Complete the private writer proof before marking the queue subphase qualified. |

[Queue plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-queue-admission.md) · [Parent adapter review](goldfish_review_report.md)

## SQLite descriptor experiment

The [local fixture](../probe-private-queue-storage.py) ran with the existing isolated Python environment and SQLite 3.53.1. It opened the original directory descriptor, renamed that directory, and placed a different SQLite file at the previous pathname. SQLite opened the original inode through the directory descriptor. It opened its WAL and shared-memory files beneath the original directory. The replacement database bytes stayed identical and the replacement directory received no sidecars. SQLite existing-file mode rejected an absent file and created none.

The experiment proves the runtime storage addressing mechanism for the tested Linux venue. Verification of the Forge-C private writer, operation authority, migration under contention and sidecar replacement remains open.

| Evidence | SHA-256 |
| --- | --- |
| Reproduction script | ac68cfe21a7c6803ea95cd8018713f50f6ad68c305f23e8cfcc5dc8578273e7e |
| Result JSON | 44fd322c9dc52c7f0a676361d2d0aede5dbb96e3e4ffd9822cb56c58cf47f75d |

## Ordinary-route implementation and verification

PR #59 source f918bc75 implements the cleared refusal. A combined candidate applied that exact source patch to c0a867171ea2cc16471511aa8e9c6ee3d75adc66 as 840b2bc1. The combined candidate includes the descriptor-aware B1 implementation and PR #60 interfaces. Both fixture suites ran with fresh private scratch.

| Scope | Passed | Failed | Skipped | JUnit SHA-256 |
| --- | ---: | ---: | ---: | --- |
| PR #59 queue, recovery, qualification-intake and CRE regression | 83 | 0 | 0 | b73d826fee643c51dd9dd038a11711a581c9e21fff3691b2cd22b2c6b2534b54 |
| Combined signed B1 native intake, network-none OCI venue | 69 | 0 | 0 | bbb3b580ac29f79b08b9786fc62e0b36ef4e046ea0b83e77870dcebddf5589d8 |
| Combined ordinary queue, isolated mounted test data root | 16 | 0 | 0 | 70e5ffe967069564f1202d9bede513f909658bd297879bb1232a2c01c3bfde76 |
| Initial combined OCI regression, without the mounted queue test data root | 82 | 3 | 0 | aa973543050a182f0139cd03905a0ab82e82837b203e5bd58e62ab82cc3b0ff6 |

The initial OCI suite passed all signed B1 and guard cases. Three ordinary queue tests needed the existing mounted storage and capacity contract. The repeat ran the unchanged ordinary queue tests with a private test data root on a recognized mounted volume. Static design passed 15 checks and SDD-1 passed 14 requirement references.

## Bounded re-audit and storage follow-up

Both technical Goldfish held the private writer at 9d5ec64dc7c44f8d24fe5197f8a36913653a7cc8 after the single re-audit. The Style Goldfish requested clearer scope and proof labels. The ordinary submission restriction remains implemented and qualified for its stated scope.

| Material finding | Disposition |
| --- | --- |
| Ordinary WAL initialization can change the file before the guarded writer transaction. The first-sidecar and close paths require custody as well as mutation SQL. | HOLD. The storage probe now demonstrates a fresh rollback-journal transaction, rollback before commit, and recovery after a real interrupted write. A subsequent private writer specification must fence journal recovery before the first SQLite read that can trigger it and preserve the original lock through connection close. |
| SQLite can store a canonical pathname even when opened through a directory descriptor. | HOLD. The added after-open replacement control verified that SQLite 3.53.1 refuses a moved database in that controlled case. It does not prove custody across arbitrary concurrent namespace changes. Specify one operations-fenced private writer and safe readers in the fixture, including during startup, sidecar recovery and close. |
| An already migrated database from the earlier rehearsal can contain unmarked private work. Older schedulers can reach health preflight before admission. | HOLD. Require a durable private bootstrap identity created with the first verified queue transaction, refuse existing stores without that provenance, and keep ordinary and legacy schedulers away from the live private fixture. Retain SQL attempt, outbox and admission protections and exercise legacy paths on isolated copies. |
| The re-audit plan did not identify precisely which verified root descriptor the B1 context yields, or which candidate supplies the complete B1 substrate. | HOLD until the private writer's contract defines ownership and release of its original root and directory descriptors, nonblocking opens and the pre-commit cutoff. Combined validation source 840b2bc141944739d80832933179f1b859c0b3e4 includes the qualified ordinary guard and B1 dependencies. |

The extended probe [source](../probe-private-queue-storage.py) SHA-256 is bf825589506b216ce59fb318f38be4760176f11c23332bb71d8335175c22d1a0. Its result SHA-256 is 6b807843a63ad45f15f634ba48636fc53596ed473801eb95c1dce105efd8d2ed. The initial storage result above used the probe at commit 9d5ec64d. Reproduce the extended result from the repository root with its isolated Python environment and a fresh private evidence filename.

```bash
"$FACTORY_PYTHON" -B evidence/egm-hierarchical-mape-k/r3-het/probe-private-queue-storage.py \
  --evidence "$PRIVATE_QUEUE_STORAGE_RESULT"
```

The deliberately interrupted child exited after writing a dirty transaction and left a real rollback journal. The read-only connection could not recover it. The controlled writer restored committed data and removed the journal. In a separate after-open pathname replacement, SQLite returned `SQLITE_READONLY_DBMOVED`. The unmodified replacement received no rollback sidecar. Forge-C private store mutation, migration, legacy-scheduler exclusion and parked submission remain unqualified.

## Authenticated parked intake

The implementation follows the in-memory bootstrap and no-replace publication design at 7da583eb. The Codebase Details and Implementation Readiness Goldfish found that bootstrap needed a durable parent-directory entry, a pre-recovery identity, and refusal of orphan sidecars. They verified that the proposed root and main-inode provenance, fsync barriers, and exact staged-request replay address those findings within the existing owner-only fixture contract. The private command uses the existing AFO migration, submit, and event logic under the original verifier fence. SQLite does not see a newly serialized database until it is complete and linked to its final name. Existing-store recovery checks root and inode provenance before opening SQLite.

The qualified combined source carries the PR #60 descriptor-aware B1 interfaces and the PR #59 intake implementation. The fixture uses exactly one explicit private queue, in the `conductor/private-prepared.sqlite3` file below the signed root. Schema version 10 is first deployed only from the final draft source. Prototypes that already initialized a different version-10 schema remain disposable. The private writer checks the exact schema and refuses such prototypes. Earlier normal version-9 data migrates in the existing owner path. The default live line keeps its existing deployment gate.

The [Fabro fixture](../probe-private-native-fabro-handoff.py) used the normal module CLI in two fresh Python processes from combined source bda3d348760c4723abd069b42d2d96275204b995. It used the real accepted input archive, pinning receipt 559391bf0d8bbedf68166c0c7e2575835d6a7d23f8e10f2b1a22c00c9dee1ddd, two disposable Fabro processes and a signed prepared order. The first call created one marked `QUEUED` order and the second returned the same ID with `created=false`. The offline SQLite copy contained exactly the two ordinary lifecycle events, zero attempts and zero outbox commands. Both Fabro catalogs were empty, and all five sealed prepared files matched their original hashes. The process trace recorded nine local connections to the fixture endpoints and two intentionally refused nonlocal venue controls. Neither CLI subprocess made a TCP connection.

Use the [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with the combined implementation checkout, adding `--park-only` to the final probe command and placing `strace -f -e trace=connect,execve,clone,clone3 -o /scratch/process.strace` before the Python executable for the network evidence. The raw trace stays in private evidence storage.

| Evidence | SHA-256 |
| --- | --- |
| Parked-intake probe source | b9af7d79fd3276f8526cdaba7bf07e9da9f67167c242de03f10436c150279b1e |
| CLI and offline-store result | cee99f999f0c1900e183e00601d258c56708ea9f7f4c1a8d70d6100a9c02b518 |
| Private process-tree trace | caaccd2c7c6f7b8d623b31cc527abe52d7a49feb375ec804b1d2cc4dda8b3f34 |
| Venue result | 8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15 |
| Ordinary migration and submit extraction regression, 31 passed | a035e1fe75943432e07e58e390a9df3ec9c1f568ae0d3d8c3ed183442cdf5dc6 |
| Final combined queue, reconciliation and CRE regression, 37 passed and one missing RCC archive fixture | f4735c7353f5469710e86a5569ee072f47728b243db8f46c26f5e1b703bfd686 |

The first integrated regression run had a malformed attempt-test INSERT. The corrected test uses named columns and reaches both the attempt and outbox fences. The first signed test run after adding the cutoff and schema controls included two missing imports and one checkout change that invalidated its re-signed fixture. The final rerun uses a fresh detached source and keeps it pinned through the suite.

The pinned final combined source fe71b38ffac4f0b09caf9895c4d11ef204fa1d64 passed all 81 signed B1 and private-intake cases with zero skips. JUnit SHA-256 64756b754d29b82935808e54cd3d7710c7eba21d2aae30ae9f1848d583132da4. The signed controls covered expiry before enrollment and after the root fsync before publication, both publication interruption boundaries, copied or lost database, missing schema guard, writer contention, and all three orphan sidecars.

A fresh independent Goldfish repeated the traced CLI fixture on the same final clean source and confirmed one parked order, exact idempotent replay, two lifecycle events, and zero attempts, commands or Fabro runs. Its result SHA-256 is 23b98bf87ce7efc5d3cb713fbef02af17ab908954aeb4102c7c72864f642cb4b. A separate Goldfish independently passed the 13 selected pure queue tests after correcting the attempt fixture. Its version-10 carryover control confirmed that earlier disposable version-10 images must not be reused, consistent with the fresh-fixture enrollment rule.

The parked intake subphase is verified in isolation. HM-T09c still requires authenticated scheduling and dispatch, original-instance adoption, cancellation/settlement and the verified live attachment.
