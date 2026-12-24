# Private Fabro CRE launch boundary qualification

The existing Conductor's internal context publishes the canonical product binding and commits exactly one non-replayable CRE `PENDING` record with its audit event. It retains the original operations fence and verified file identities through a single-use handoff for a future Fabro sender. Existing launch history blocks that handoff, including when a fresh process would otherwise be eligible for scheduler takeover. [Boundary contract](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-fabro-cre-launch-boundary.md)

## Independent Goldfish review

Implementation Readiness and Codebase Details held `578a8944`. A process exit could leave a rollback file, while the initial verifier could only refuse any sidecar. The plan also needed explicit directory syncs, exact digest structure, coherent AFO reads, and full revalidation at the one-use handoff. Both approved `118e31fe` after the plan restricted cold cleanup to a checked, read-only snapshot under the original lock, verified the actual versioned CRE policy path and addressed those gaps. The style review clarified the post-transfer snapshot, event reconstruction, and the end of the unknown-commit interval.

The runtime review at `3c47af76` found that a linked binding needed the same durability barrier on recovery, that the product-binding and SQLite rollback inodes needed stronger custody, and that handoff use and teardown needed serialization. It also found a replay evidence gap and an insufficiently isolated product-wall cutoff case. The follow-up pins the product binding by descriptor, compares the named writer sidecar to the SQLite transaction's newly opened descriptor, syncs both binding names before unlink on both creation and recovery, and refuses use from another thread or process or during same-thread reentry. Tests isolate the product deadline with the scheduler lease and signed scope still live. The implementation auditor cleared the final combined source `137dd841a54e3bc44c76131b27463607f3d7a286`.

## Signed process evidence

Two independently run first-handoff probes passed on final combined pin `137dd841a54e3bc44c76131b27463607f3d7a286`. Exit 87 left the staged and final product-binding names on the same inode. The successor synchronized both names before removing the stage name and retained the original binding inode. Exit 88 followed both uncommitted CRE inserts. The main database stayed byte-identical with no visible effect or audit row. The next sender removed the checked cold rollback file under the original lock, kept the original database inode, committed one verified pending record and audit row, and used the internal handoff once. Exact-owner replay and fresh-owner replay after the lease expired were refused.

The separately signed post-COMMIT case exited at checkpoint 89. The original journal retained exactly one pending record and audit entry, and the fresh process refused again with the same holder or an otherwise eligible successor. None of the three exact-pin traces showed a connection to the reserved model provider port or a native launcher invocation. The original and peer catalogs were empty, and the five signed prepared input files and three worker records kept their hashes.

The isolated regression suite passed 418 cases and skipped the archived HAL workspace case available only on the workstation. The workstation run passed all 36 of its cases, including the archive case. All 15 static design checks and all 14 requirement and verification links passed. A first commit-loss fixture timed out while replaying the predecessor reservation under concurrent tracing. Its final replay used the fixture-only 60-second command limit and completed on the verified pin.

| Evidence | SHA-256 |
| --- | --- |
| Signed first-handoff result | `65a83f247bc3fcab247db3a9d0ccec3f77273cd8e0ac85af61047e52e1b7c422` |
| Signed first-handoff trace | `ade1dd635f53b6f321cc7132c04973f42c738b5c2c20317084ac4c7d0466d5da` |
| Independent signed first-handoff result | `b3dbf3f292c000257c08bba436dafc0af8c6bd22cbcc8af39a0ef1d898dc357f` |
| Independent signed first-handoff trace | `92344ae056e6f44496a79b546533790a5ff003e1f17fd0fbc8a885aaa1e33514` |
| Signed post-COMMIT response-loss result | `df2d976c876a678e1f685648700dea648b776d9f3c71e072d37e1ae0771842b3` |
| Signed post-COMMIT response-loss trace | `5ce32d1a7323f23620045505b0db0911a38052dfd40e0fe74d3f9ff5e29e8449` |
| Shared loopback venue | `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15` |
| Isolated regression JUnit | `457c94a49a5e47179e66f3bbee8b31942aeeea78a7c60be72b48994c51a0db09` |
| Host AFO regression JUnit | `8c91e57392f534dabf0d8bb747c236deccb6518238c5193246f2341f8d9c5155` |

## Reproduction

Compose the exact candidate from `3169ab47` with PR #59 commits `578a8944`, `8c77b625`, `118e31fe`, `fbdd80ff`, `e83af106`, `5f7bdf89`, `bd17529a` and `9b217233`. Use the [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with `--cre-launch-boundary-proof` and `--cre-launch-commit-loss-proof` in distinct scratch directories. Use the existing accepted native inputs and worker enrollment. Each probe prepares a new signed order at the exact composed source pin. The fixture uses a longer signed window and a test clock for scheduler expiry while the original signed grants remain valid. No production authorization or credentials are required by the fixture.

Run the AFO, CRE, product, gateway, native preparation, managed worker and Fabro identity regression suites with the existing signed archives on the composed source. For read-only signed source checks, use `-B -X pycache_prefix` and disable Git optional locks. The supplemental host run exercises the archived HAL workspace case available locally.

The internal boundary does not invoke Fabro. Transport, original-instance adoption, cancellation, terminal settlement and live attachment still require the [B2 verification](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-dispatch.md#verification-and-decision). Omniverse2 production is outside the isolated qualification venue.
