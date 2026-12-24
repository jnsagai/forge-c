# Exact private Fabro confirmation

The private Conductor reconstructs the original work order, attempt, nonce, reservation, send fence and Fabro identity from existing custody. It independently observes the original Fabro run and commits confirmation to the existing CRE journal. The confirmed receipt binds the full native ID and the original launch digest. This checkpoint establishes evidence for the guarded AFO adoption transaction. [Checkpoint plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-fabro-adoption.md)

## Independent Goldfish findings and resolution

The official Stage 9 Codebase Details, Implementation Readiness and Style reviewers read the checkpoint plan and existing implementation independently. The bounded re-audit examined the composed source and its signed fixture.

| Severity and disposition | Finding | Resolution |
| --- | --- | --- |
| Blocker · PROPOSE FIX | The pending writer required a rollback descriptor during exact no-op replay. | The original transaction checks whether it will append. An append must prove custody of the new rollback descriptor. An exact replay requires the sidecar to be absent and verifies the existing pair through a fresh original reader. |
| Blocker · PROPOSE FIX | The source used to sign the order and build its canonical audits was underspecified. | The signed rehearsal uses one clean composed source for send and confirmation. Previously signed orders from another revision remain held under the existing source custody rule. |
| Major · PROPOSE FIX | The audit needed a binding to the observed native ID and rejection of orphan audit rows. | The audit stores the SHA-256 of the entire canonical confirmation receipt and keeps the original launch digest. The historical verifier checks known audit IDs and rejects unexpected audit IDs under the same launch correlation. The receipt digest supports native IDs longer than the audit schema's `run_id` field. |
| Major · PROPOSE FIX | Venue and credential checks could consume the time between authority verification and catalog access. The product binding inode was compared across reads without retaining the descriptor. | The original authority, queue, journal and retained product file are checked after credential preflight. The original observation freshness limit is unchanged. The SQLite writer avoids one redundant verification during the confirmation append while retaining its pre-transaction and final custody checks. |
| Major · PROPOSE FIX | Restart needed explicit behavior after both a cold rollback and a committed confirmation whose response was lost. | The existing checked cold-sidecar cleanup precedes the historical read. Hot or unverified state holds. The signed fixture includes process exits immediately before and after the actual confirmation commit. |
| Major · PROPOSE FIX | The entry point needed machine-readable outcomes, and the later use of the confirmed record needed an explicit AFO scope. | The separate one-shot action reports a confirmed identity, an authenticated hold or a scoped refusal. It uses the original v12 identity records and does not advance the attempt or release resources. AFO adoption, STOP and terminal evidence remain in the parent contract. |
| Major · PROPOSE FIX | A concurrent SQLite reader could defer acquisition of the writer's exclusive lock until after the final observation-age check. An indexed audit type differing from its record could hide an unexpected correlated event. | Scoped confirmation obtains the exclusive journal lock before the transaction's freshness checks. The final freshness check authorizes COMMIT under that lock. The audit scan checks both the indexed and canonical record types. Tests exercise a concurrent reader and a misindexed correlated record. |

## Signed evidence

The final untraced rehearsal passed at `09ee88bfbdc09a32e3f8a8ded667103af23ab593`. The real Fabro CLI launched once and the sender exited 90 before returning an observation. A process exit immediately before confirmation commit left the exact pending pair and a cold rollback sidecar. A fresh process verified and cleared the sidecar, independently observed the original run and committed one confirmation pair before exiting 92. A final fresh confirmation returned `replayed: true` one second after the historical scheduler lease expired. The signed window remained valid under the fixture clock. The exact confirmed journal and v12 queue were byte-identical across replay. The original run `01MA2PV8Q38DQ5A7CHTYR5GMWG` had a successful intake event and zero model tokens. The peer inventory held zero runs.

| Final rehearsal artifact | SHA-256 |
| --- | --- |
| Result | `36b9550e6aeffd824f6dc1faf2581fe5c1db54d6cb277c7cbadf3dfd7a02a576` |
| Original CRE binding | `e8d818bf200b370952d428a588b545fa54e7cd17b1d5f47f046a018b2eb8788b` |
| Confirmed receipt | `07bd98380171e560ad1455ce516c6545327c40854ff51a90f3e6ae00ab4180c5` |
| Confirmation audit | `ba21c0951ee76e967b9d2ccd7bf99eee8f8bf20fec16f02064e841fa0f677d63` |
| Exact v12 queue | `cb6697acd9ee0d8f82a0d697f9304f030a779234bd45b5766377fd903e2b2935` |

The independent signed rehearsal passed on the same pin. Its trace recorded one descriptor-backed Fabro launch, one exit each at the sender loss and the two confirmation fault points, and zero gateway connections. Original run `01MA2PXSRN0JEX207F3VSD2Y7D` completed intake with zero model tokens. The independent result SHA-256 is `d22ed1d859f17c675b45014d8d68b5d67090393f06548d3ba091162725b76a70` and the trace SHA-256 is `04f245921733df9a0e4794d3479770133ed7af9fd455a8aaf7d076646ded6c1d`. The separate send-loss proof also passed on the closure pin, with result SHA-256 `487a492d8cf4de4eb5c0b3d9724bf783743196fe88a42468b96771b081be9f79`.

An earlier candidate returned an uncertain outcome on the post-commit fault path. The next candidate preserved the one-second observation limit and removed a redundant verification after observation. The final candidate also fences the SQLite commit against concurrent readers. The isolated proof covers same-revision confirmation under authorized scope. Adoption, terminal settlement, expired or changed operations authority and cross-revision custody remain open.

## Reproduction

Apply PR #59 commits `45f6e5f1`, `15845e16` and `22e1646b` to the [qualified prior composition](private-native-send-review.md#reproduction) at `402d8a43e55b6d78a4a6aa256a245ce78852e164`. Prepare a new signed order at the exact clean composed HEAD. Use the same [loopback venue and sealed input archive](../private-launch-stage9.md#ownership-preserving-loopback-venue) with separate scratch directories and run `probe-private-native-fabro-venue.py` with `--native-confirm-proof` and `--native-send-loss-proof`. The latter verifies the reused send boundary independently of the confirmation action. The existing private AFO, CRE, Fabro observation and worker regression suite uses the same pinned runtime.

The final composed regression ran 438 checks, with 437 passed and one skipped for an archived HAL workspace unavailable inside the OCI mount. The exact-pin host regression passed 24 checks, including that archived workspace. Static design passed 15 checks and traceability validated 14 requirements. Result JSON, traces, launcher commands and JUnit results are retained in the private evidence archive with a verified SHA-256 manifest.
