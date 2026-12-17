# Atomic adoption of the confirmed private Fabro run

The private Conductor verifies the original queue, CRE confirmation and a fresh scoped Fabro observation. One AFO transaction binds the exact run to execution revision 3, records adoption evidence, advances the attempt and order to `RUNNING`, and acknowledges the dispatch command. The original inference reservation stays held, including when Fabro has already finished. Terminal settlement requires its own evidence. [Checkpoint plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-afo-adoption.md)

## Independent Goldfish findings and resolution

The official Stage 9 Codebase Details, Implementation Readiness and Style reviewers examined the plan in independent contexts. A bounded re-audit examined the implementation and signed fixture on successive exact composed revisions.

| Severity and disposition | Finding | Resolution |
| --- | --- | --- |
| Blocker · PROPOSE FIX | Execution adoption and queue projection could be visible at different revisions after a crash. | The schema transition, typed execution compare-and-swap, attempt, dispatch acknowledgment, order, and immutable adoption evidence commit in one existing queue transaction. The signed fixture injects process exits after the execution mutation and after the commit. |
| Major · PROPOSE FIX | An active SQLite writer could race cold-journal cleanup. | Cleanup validates the original database and sidecar, retains their identities, and takes a nonblocking Linux POSIX lock that conflicts with SQLite before unlinking. An active writer holds custody. A separate SQLite process exercises that case. |
| Major · PROPOSE FIX | Replay could accept adopted rows with missing or altered lifecycle events. | The adoption receipt binds the prior lifecycle sequence. Replay validates the original records and reconstructs the exact two adopted events, with their identifiers, payloads and persisted timestamp. |
| Major · PROPOSE FIX | Slow custody checks and SQLite contention could consume the authority or observation window before commit. | The writer obtains the exclusive lock before the final checks. It rechecks signed UTC authority and observation age immediately before committing and verifies them again before returning an existing adoption. |
| Major · PROPOSE FIX | Missing confirmation could obscure a correlated CRE orphan or contradictory v13 custody. | Exact v12 custody before a confirmed launch can hold. A correlated orphan audit or a v13 adoption without its original confirmation refuses. The signed fixture exercises contradictory custody, an incompatible observed identity and tampered lifecycle evidence. |

## Qualification history

The independent signed rehearsal at `bc42b7d5d54c776610508c1d05446ecbca75ffb1` launched the original Fabro run once. It exercised exit codes 90 through 94 and reached the final negative control after exact rollback, replay, and lifecycle tamper checks. The disposable fixture removed the CRE event DELETE trigger but left the separate `cre_side_effects` DELETE trigger in effect. SQLite rejected the fixture mutation before the final test and before the result manifest could be written. The trace SHA-256 is `4162639279cdb971d57b735fe2dbbe63016f47079a9d9bf0fa1aa475c718f39f`. The sibling untraced rehearsal stopped at the same fixture assertion. Commit `b98c121de` corrects the isolated mutation by removing both exact DELETE triggers in one transaction, asserting one removed confirmation row per table and restoring the original triggers.

## Signed evidence

Both corrected rehearsals passed at `2a98ea36eb77bd2b6ed6ec908852d0265914b5bb`. The original run reached `succeeded` before adoption. On each rehearsal, the sender exited 90 after one acceptance, CRE exited immediately before and after confirmation commit (91 and 92), and AFO exited after execution CAS before projection and after committing adoption (93 and 94). Fresh processes recovered the byte-identical v12 state with the held lease and then replayed the exact committed v13 state after expiry of the historical scheduler lease. Replay verified one adoption record, two lifecycle events and the original CRE confirmation without another launch. The result retains execution revision 3 and the held inference lease. Unit checks also exercise adoption of a fresh running observation.

Wrong grant, expired authority, STOP, an incompatible native ID, stale observation, expiry at commit, an active rollback writer and forbidden direct writes are covered by the signed controls or the targeted integration tests. A missing v13 CRE confirmation or a tampered lifecycle event refused before HTTP. The independent trace recorded one descriptor-backed Fabro launch. Its TCP calls targeted the two allowed loopback Fabro ports. Gateway attempts were zero and nonlocal probes and resolver connections failed. The traced and untraced runs each recorded one original run, zero peer runs, zero request ledger rows and zero model tokens. The traced process reported four unknown-PID exit bookkeeping warnings and returned zero with all five injected exits observed.

| Evidence | Independent traced rehearsal | Direct untraced rehearsal |
| --- | --- | --- |
| Original native run | `01MA2RX4JSHEJK7ZYXGHTGZWNX` | `01MA2RVYNNZGH62Z2HVMC98J2D` |
| Full result SHA-256 | `b9ace51b540383df12a4b06e2df139802535642d712d069e11089648489354df` | `739284a0fb5c138701780b842b4429cd82a120c612c05719b88f1d46629711fb` |
| Exact v12 rollback queue SHA-256 | `8ce97761617ac3d0fdd9b1cf641ec0f6fa5a94a0ff30b5ed0cf5ede4525ce906` | `757e1ea2ee7257aaa9eeeee354141b2b2fc141b4b771cbf25b397fe03f09d0fc` |
| Replayed v13 queue SHA-256 | `ee133e5df70554eed51d238a226d0d1306d581d60763e41149753600a11d452f` | `fd71e2f82e32ba79d925c5bd5c09dc9a4c424e71c28c929d146499ea602a6777` |
| Adoption receipt SHA-256 | `e2da0d748e549a0e0aff50a33a038770c2bcc2277a1469ac29ce767684816e25` | `87578fd4bb9aae849f8d471c101293d69d7bc86b02754b74d639e55942b8a51e` |
| CRE confirmation SHA-256 | `b0a2fed9420815f6709944d4df5b15f3f1970e1d6e1e63c1e1ec3258eeb15b08` | `5f5667041c06ec9a85c9c6d69da473d222b0f539c53b9b7d070c7391e8fbf168` |
| Process trace SHA-256 | `7bcc4aa001ddb607b328a987fbadf31f6c22b17d82c68fe2d665794547a443e5` | Untraced control |

The private evidence archive retains the complete result JSON, original trace, venue checks, launcher commands and regression records with a SHA-256 manifest. The venue SHA-256 is `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15`. The final signed composition passed the broad regression with 443 passed and one skipped for an archived HAL workspace excluded from the OCI mount. Its JUnit SHA-256 is `7aae0462efe5564b682ded9e6ff4ce0d7d885e4ff0751294b751b89b6de4388d`. A 30-test host regression on the same production code passed, including the archived HAL workspace. Static design passed 15 checks and traceability validated 14 requirements. The proof covers scoped same-revision adoption under live signed authority. Terminal settlement, post-expiry custody, cancellation and verified live attachment remain open.

## Reproduction

Compose code commits `d67121df5`, `520434802` and `5c3cfa14a` on the previously qualified combined checkout at `09ee88bfbdc09a32e3f8a8ded667103af23ab593`. Apply confirmation documentation commit `697a1fe6d`, retaining its task ledger, and signed fixture correction `b98c121de`. Include the previously qualified `private-native-send-review.md` from `b98c121de` for link verification. The final tested composition is `2a98ea36eb77bd2b6ed6ec908852d0265914b5bb`. Prepare a new sealed order signed for the exact clean composition. Use the existing [loopback venue and sealed input archive](../private-launch-stage9.md#ownership-preserving-loopback-venue) with separate scratch directories and run `probe-private-native-fabro-venue.py` with `--native-adopt-proof`. The program runs the real send, CRE confirmation and AFO adoption entry points. Run the existing private AFO, CRE, Fabro observation and managed worker suite on the same revision.
