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
