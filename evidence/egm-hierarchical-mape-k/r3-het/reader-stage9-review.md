# EGM Stage 9 review of the isolated native reader

Three fresh-context Goldfish used the installed Google EGM 0.2.0 implementation-readiness, codebase-details and style personas. They independently verified the same 33-line design, SHA-256 `da0b0085deca1327755a39ee44cbe7f2820f301ce269d52fd3b76c167522498e`, and used the architecture baseline and the preceding Stage 9 review as context. The technical reviewers checked PR #60 at `24a9833317470c96da96ecd29140221037c5ea8f` and held the initial isolated implementation plan. The style reviewer found two major clarity issues. The reviewers performed source review. The preparation and intake observations below are separate executions by the implementation engineer.

| Finding | Level | Verified source and required resolution |
| --- | --- | --- |
| Reader publication point | Blocker | `swe3_phase.staged_design` publishes the annotation at item announcement before the Inspector call. Set, partial, completed specification and subsequent progress use different calls. Pin the exact qualifying progress row and observe it during the native stage, including declared behavior for a retained or partial review. |
| Fresh Inspector comparison | Blocker | `test_native_worker_termination_and_checkpoint_reuse` exercises the worker only. `swe3_phase.checkpoint` and `swe3_tasks.TaskRunner._perform` can skip Inspector calls on a replay. Pin the staged native entry, same-directory reset, deterministic time, scoped reply corpus and nonzero item/set capture. |
| Bound entry and writers | Blocker | `swe3_phase.main` currently takes the path-based acceptance lock before resolving and loading the order. The exception path also reads status outside its eventual projection. Define binding validation before the lock, the local failure diagnostic, and a single progress transaction for direct native writers. |
| Native watchdog | Major | `record_native_gap` checks that the current visible stage matches the reported node. Test the positive status-write case and mismatch control without changing the existing gate. |
| Report matching and detach recovery | Major | The lane publishes `latest.json` by input key and receipt SHA. Match full canonically hashed checkpoint receipts and the producer's PlantUML JAR or null value. Specify how to handle a missing worker root or absent history, how to retry an interrupted detach and how to handle invalid candidate data. |
| Qualification paths and claims | Major | Name the exact implementation files, cases and verification steps. Mark Inspector equivalence, authenticated launch and managed-worker qualification as pending. Define the unbound default and enabled/disabled digest contract. |

## Native preparation and intake evidence

The isolated replay ran the actual `swe3_order.prepare` at PR #60 `24a98333`, with the accepted SWE.2 receipt `559391bf0d8bbedf68166c0c7e2575835d6a7d23f8e10f2b1a22c00c9dee1ddd`. It produced a full grouped order for 228 operations, a graph, a run TOML and separate Ornith and Qwen role declarations. The prepared order seal is `a241812f75aa28d7a429a52fc96e27818aea957d9f5f438c9c1a0b44f4797ab0`. The generated graph and TOML hashes are `bf58b1196177d8a2eefd18d18977d271154617a0d592a8635c4970fb77b5c229` and `b29e6a0876de4a6f791eb1d8cc31d6d24e56f8fb91ab2cadf61aa0238a4a25d1`. The private preparation record SHA-256 is `ff107d5c7f8e4236b3c2cd25137a6eb1109d8df9c33be3083d6377982133afde`.

`swe3_phase.main([detail, "intake", "--native-batches"])` then reached `STAGE_COMPLETE` on that same order. It checked the locked SWE.3 Author and Inspector skills and exercised the real PlantUML and defensive-C validators for each role. Current and historical intake status agreed. The harness counted zero structured model calls and performed zero Fabro dispatches. Native intake record SHA-256 is `4e747d2953d3151394c4c543ab3a1fbbac124b67de4ac53b939ff00b976c70da`. This evidence establishes the preparation and entry seam. The reviewed reader path and authenticated private launch remain pending.

The local integration checkout of PRs #59 and #60 completed all 575 selected regression tests and 15 static design checks. That run used the actual offline worker interruption fixtures. JUnit SHA-256 is `208a26cfe3bcab06ff834191138a5428f1fa175e26266b5ba421d4c6e12b024a`.

## Fresh Inspector baseline

The prepared order reused 24 sealed operation-contract and specification envelopes from the complete first unit in archive order `1b8142843ae6783e5cbc793031bf5fd90547c40c828dfd388d15f55940390b40`. An attempt to use archived replies by exact packet identity reached the native Inspector but missed the archived identity. The miss is recorded under SHA-256 `fcde68a3e3457fa3f794a2e608114919e77b3d553b1a180f601ac0ebcfdf4098`.

Two fresh baseline executions on the same prepared order restored the pre-review task state and froze the receipt clock. Each exercised `swe3_phase.main` with `detailed_design --native-batches` and returned deterministic negative replies at `structured.call`. Each captured 85 item packets and one set packet, sealed the same negative specification-review result, and recorded zero network calls. The packet sequence SHA-256 was `803cd1997d99bc40a7983405c1bd61d4ff2a7ef0cfd53312a592e25f0ce8718d` and the sealed checkpoint file SHA-256 was `0654df8b569d5635cfeebe698aa5349c8817f163bb7cfa6823918b97e2c31b91`. Both observation documents had SHA-256 `cc3d661a453fe5a6b412a3f11d2c55451e9b623b08e8aea5caf85a5aea4a0089`. A future reader test can compare disabled, attached and detached states using the proven native fixture. The measurements establish baseline fixture repeatability.

## Bounded Stage 9 follow-up

The one technical re-audit used two new independent Goldfish and the revised 33-line target SHA-256 `594b3941f4454ae5e593370b289cb7ba5160ce9740718f582a1f02724e0f26b0`. The implementation-readiness and codebase-details reviewers both held implementation. The revision established the qualifying item announcement and the watchdog's stage match in the design. Remaining findings apply to execution and retain their original authority gate.

| Residual finding | Disposition for the next implementation candidate |
| --- | --- |
| First bound stage has no `acceptance.lock` | The bound preparation path should create the native lock with an owner-only mode before publishing the order. The stage must verify that file descriptor before any stage or progress write. The ordinary order keeps lazy creation. |
| Reattach of an identical worker pointer | Every explicit attach with the requested digest equal to the current valid pointer is eligible, including reattach of identical pointer bytes. The reader generation advances for every successful explicit attach. Pointer freshness has no separate timestamp. |
| Unit identity absent from the existing report rows | Preserve the producer schema. Derive operation ownership by requiring the operation to occur exactly once in the sealed order. Use the resulting unit with the announced operation and match the full receipt hash to one report row. Unknown or repeated ownership, and multiple rows matching one operation, refuse the optional projection. |
| First checkpoint selected tests that require stage wiring | The fixture baseline can run independently. The reader, wiring and writer interleavings qualify together because all share the same progress boundary. |
| Worker-cycle limits and fixture reset | Use a private policy. With 24 entries and a 16-check bound, run two explicit worker cycles. Require a fully sealed pointer before attaching. The native packet baseline verified an inert loopback address, no network dispatch, fresh task and draft state, deterministic exact cited excerpts and both packet types. |

The table records proposed resolutions after the bounded audit. HET-V02a–c remain pending. The native baseline includes zero model calls. Authenticated launch, managed-worker publication and EXP-001 remain under their existing qualification tasks.
