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
