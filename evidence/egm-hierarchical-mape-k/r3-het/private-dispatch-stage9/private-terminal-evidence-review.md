# Goldfish Stage 9 review of terminal evidence

Codebase Details, Implementation Readiness and Style reviewed the initial [terminal evidence plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-terminal-evidence.md) in three isolated contexts. The archived initial draft SHA-256 is `b2a5dbd10cc0bc546dc9e35830e119c95736ab1fc53099a2d1be6b1835e1025f`. The disposition records design resolutions. Implementation, signed real-stage rehearsal and settlement remain separate verification results.

| Severity and disposition | Source-backed finding | Design resolution |
| --- | --- | --- |
| Blocker · PROPOSE FIX | The rule rejected Fabro’s structural `start` and `exit` completions. Ordinary `FabroClient.events` filters returned sequences, so it cannot detect a cursor regression. [Captured native events](../../../../factory/python/tests/fixtures/fabro-0.362-probe-events.jsonl) · [Client transport](../../../../factory/python/forge_factory/fabro/client.py) | Require exact structural and intake completions and the run result. Use the raw ascending bounded response, inclusive cursor, explicit metadata and sequence continuity. Test the actual shapes on the pinned binary. |
| Blocker · PROPOSE FIX | The confirmation entry can mutate the queue, CRE history or rollback sidecars. It checks active authority and cannot validly recover after STOP by relaxing only the scheduler lease. [Prepared authority](../../../../factory/python/forge_factory/afo/private_prepared_launch.py) | Provide an internal live-v13 read-only context and require clear sidecars, exact original custody and signed authority. Keep cancellation and historical authority in the parent settlement work. Preserve the earlier inventory clocks. |
| Major · PROPOSE FIX | The existing review helper checks a subset of the native evidence. It does not prevent same-UID replacement before the verifier opens the file. The native runtime probe executes tools. [Receipt producer](../../../../factory/python/forge_factory/lrtx/swe3_phase.py) · [Review consumer](../../../../factory/python/forge_factory/lrtx/swe3_review.py) | Share the complete expected evidence calculation. Produce a native-event commitment to the exact file bytes using the existing script routing output. Share runtime fixture bytes and pinned role checks with the verifier while retaining actual stage tools. |
| Major · PROPOSE FIX | A new process cannot retain the old launch descriptor. CRE stores the device and inode for `stages` and the sealed order binds the parent detail directory. Unchanged absence and custody loss have different consequences. [CRE identity](../../../../factory/python/forge_factory/reliability/recovery.py) · [Signed detail and intake verification](../../../../factory/python/forge_factory/afo/private_prepared_launch.py) | Reopen and recheck both original directories, then pin the receipt through consumption. Define typed outcomes for stable missing evidence, incompatible terminal evidence and unresolved custody. |
| Major · PROPOSE FIX | The plan did not define the terminal reasons, concrete bounds, file-level changes, coherent two-PR pin, qualified negative cases or final ownership. [Fabro OpenAPI](../../../v0.4/fabro-audit/fabro-0.362.0-openapi.json) · [Mission Ledger](../../../../factory/python/forge_factory/afo/mission_ledger.py) | Record the exact predecessor composition, expected terminal reason mapping, transport and freshness bounds, expected test outcomes, and existing execution, mission and qualification owners. |

## Native dialect evidence

The scratch probe reused the model-free private Fabro instance with a loopback-only kernel network and the same pinned binary as the qualified adoption. It registered two three-node script workflows. Both successfully completed `start@1` at sequence 16, `intake@1` at sequence 22 and `exit@1` at sequence 26, with `run.completed` at sequence 27. The lifecycle was `succeeded` with reason `completed`. Pagination with a five-record limit began at sequence 1 and returned the requested starting sequence. The last nonempty response had `meta.has_more=false`, followed by an empty response. Both runs reported zero native model tokens.

The script wrote the same marker bytes in both arms. With Fabro `output_schema="routing"`, the server recorded the exact marker file SHA-256 in `stage.completed.properties.context_updates.forge_swe3_intake_receipt_sha256`. The unchanged output mode recorded no commitment. A new run must verify the mechanism on the actual signed SWE.3 stage. This probe establishes the transport and one viable commitment mechanism.

| Artifact | SHA-256 |
| --- | --- |
| Pinned Fabro `0.362.0-nightly.0` binary | `e9d7b28207d2bb51f4764e7231f08bfe5a5ccc166d335f6bec786b3fed37581a` |
| Scratch probe script | `53f4ae309312a8c506643d40157dd9a58fc516489faf786246ec4f552a19c864` |
| Scratch result JSON | `35496c96dbc1d27a437e7f39675eee55abf740107b124688d901beab040b68a6` |

## Bounded re-audit and disposition

The three fresh reviewers confirmed that the measured native dialect resolves the structural-event, pagination and digest-commitment findings. They identified two remaining implementation ambiguities and one outcome ambiguity. The revised plan now binds archive parsing to the existing snapshot bytes and checks delivery completeness against a sealed input list. The read-only consumer explicitly remains on v13. The future writer gets separate pre-write and commit checks on its exclusive connection and verifies its own rollback descriptor. The outcome table now gives uncertainty precedence over definitive receipt failure, pins the native failure enum, checks agreement with `run.completed`, and holds orders signed before the new routing-bearing graph. These are resolved design decisions. Qualification of these changes remains open until the focused controls and signed rehearsal run.

## First implementation evidence

The scoped observer passed 48 focused tests. The pinned Fabro marker rehearsal exercised the implemented observer against the real loopback transport. It returned the exact sequence and file digest for the routing arm, and no qualifying intake completion for the arm without a commitment. Each recorded zero native tokens. The first attempt reused correlation labels across the two workflows and the observer rejected the ambiguous second run. The corrected test used separate correlation labels for each fixture. The executed probe SHA-256 is `1e4f47369751e3c871c7fbaf9169fdffab1792d6f418bd23550d0bcd9c9bd618`. Its result SHA-256 is `1d406ab9b3df65da1eec3d0cb66e4c6016bf45031c7c95ec1cce71b1b9e82b99`. The observer JUnit SHA-256 is `a8a4ab33900b2c6d71df8d7d1adb4e5b120c57a8d5e82c006f31af2c123d1483`.

PR #60 producer commit `0102705848931b6ff6d10cb93c84811589fe135c` uses the ordinary receipt encoding and emits the same-byte digest only for the private intake-only graph. Its regression passed 437 tests with 12 managed fixture cases skipped because the optional five-check replay fixture was outside this invocation. The suite included the real PlantUML and C tool probes and matched their reported digests to the pure calculation. The JUnit SHA-256 is `915bef8be1dd049aaf6004a75219f3b25742cdc2810c9a83dc14b9e3e8730027`.

## Signed native stage and transport

Compose PR #59 commits `3613f5e27` and `bc039f43b`, PR #60 producer `010270584`, and PR #59 observer and probe `65d98752d` on the [qualified prior combined checkout](private-afo-adoption-review.md#reproduction) at `2a98ea36eb77bd2b6ed6ec908852d0265914b5bb`. The tested composition is `dc43e4230fe1625ed6c0227817109e4c3459a4c2`. Prepare fresh signed orders at that exact revision. Run `probe-private-native-fabro-venue.py --native-adopt-proof` through the same [sealed loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue), with separate scratch for the traced and independent untraced rehearsals.

Both rehearsals passed the real SWE.3 intake and each reestablished the original run through the send, CRE confirmation and AFO adoption crash controls. Exactly one run was launched and the peer inventory stayed empty in each case. The authenticated terminal observer recovered the exact intake event at sequence 22 and its commitment matched the full on-disk receipt SHA-256. The queue's table and schema snapshot matched across the event read. Neither run recorded model tokens or request ledger rows. The trace counted one descriptor-backed Fabro launch and zero gateway connections. The inference lease stayed held after adoption. It was never released by the transport read.

| Evidence | Traced rehearsal | Independent untraced rehearsal |
| --- | --- | --- |
| Original native run | `01MA2T14T4EB9KDF9XTPF7N5F7` | `01MA2T22WWVEQ55TSZZ01FG63N` |
| Full result JSON SHA-256 | `26c478d1042d6895a5485ce5763882d2e2575d081e58a05463100e97f8d9483d` | `fe0ebb9f0f3ef18d2189aa0da456b4795f14e591615c8908fd0f4a6e58be4490` |
| Authenticated intake event SHA-256 | `cbc2753c5bb63ccb5125efdef539ebc91a7b890845bb2bdff72fd18fd7091cac` | `868fd7508e43e420b5beba1c4c0e2c1157a72e6d47a02dbd1e0e5b7fc7ecf71b` |
| Exact emitted file SHA-256 | `66a5108d9e0a4538eaae55e03ea7fbfcbe399c6e8867336e5b7bd22f6228a240` | `6dcccfab5949cb74fe39f26797d68435ba6f2841f49495652ba8327dacde898e` |
| Evidence object SHA-256 | `506e6fdad11087cd59d6afcea858dcd93a565466d2f688fcf3c1a9aab6addccf` | `506e6fdad11087cd59d6afcea858dcd93a565466d2f688fcf3c1a9aab6addccf` |
| Process trace SHA-256 | `5ef13bd38fa7a04384894617aa664f1965d9ea6b5a95bb6ef6f4643063270b9a` | Untraced control |

The traced process emitted four unknown-PID exit bookkeeping warnings and returned zero. The separate binary, source and venue pins are retained with the private evidence archive. Static design passed 15 checks and traceability validated 14 requirements on the tested composition. The full private AFO evidence constructor, pinned source reader, disposition and settlement remain open.
