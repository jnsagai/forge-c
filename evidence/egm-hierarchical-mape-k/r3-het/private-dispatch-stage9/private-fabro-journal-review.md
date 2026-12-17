# Scoped CRE launch receipt verification

## EGM decisions

Fresh Codebase Details, Implementation Readiness and Style reviews used installed Google EGM 0.2.0 personas. The implementation uses the one-second Phase A inventory freshness limit on both clocks and rechecks inside the transaction. The original owner converts the disposable CRE database to rollback journal mode before binding it. Scoped writes require FULL or EXTRA synchronization. Operational WAL and controller custody remain under the parent gate.

The codebase review found that the generic production wrapper could execute after a private-key journal refusal in observe-only or no-policy mode. Its reserved-prefix check now runs before policy lookup. The new journal API reserves one nonce per attempt and writes the CRE audit event in the same transaction. It rejects incompatible receipt histories, preserving identical repeats without new rows. [Plan](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-fabro-journal.md)

## Integrated fixture evidence

PR #59 implementation commit 92405da8 was composed on the qualified B1 and parked-intake pin fe71b38ffac4f0b09caf9895c4d11ef204fa1d64. The clean test pin was 060830d8e48f95fd6110bd5740d51b5f79295aa4, including the three existing fixture entry points. The pinned Fabro 0.362.0-nightly.0 ran in the ownership-preserving OCI venue.

The signed private order remained QUEUED with zero AFO attempts and outbox commands. A separate disposable native callback used the exact signed graph, original Fabro identity, and fixture-only attempt, job and nonce labels. It committed the scoped PENDING receipt and audit event, which a second SQLite connection verified before the CLI ran. The callback exited at the lost-acknowledgment boundary. A restarted reader refused another send. Fresh Phase A observation verified the original run ID. CRE recorded one DONE confirmation and a second observation repeated that confirmation without another write.

The durable history contains exactly two journal rows and two audit events. The original Fabro catalog contains one completed intake run and the peer contains none. Both runs of the fixture preserved the prepared file hashes and recorded zero model tokens. Native intake produced 506e6fdad11087cd59d6afcea858dcd93a565466d2f688fcf3c1a9aab6addccf, matching the prior same-venue intake. The initial trace recorded 93 approved loopback connections, two deliberate venue controls and four resolver connection attempts rejected by the isolated kernel. Both traces recorded zero attempts to connect to the denied inference provider. Strace reported four ignored process exits in each trace. The sealed stage receipt and authenticated native inventory establish the observed run, and the kernel namespace enforced nonlocal isolation.

| Evidence | SHA-256 |
| --- | --- |
| Native fixture script | 67c61708f5abda748b28c175947fdf7ada66cc12e8f6e7db8872596b02907614 |
| Venue wrapper script | 33e1bb356ad569deff4361a58f0c5afebecbbe83dba754ddb2d02edd242baf75 |
| Journal and native outcome | c5d50810907bca0a1f1aa1f61607f62ea31588c35e8f629fbe4d0d6b28839d59 |
| Venue result | 8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15 |
| Private process-tree trace | 7e954d4546e6b25675b407e95950eb45c34dd6995e209e1cd56a9efd87e72fda |
| Independent Goldfish outcome, identical source and clean checkout | 362914d3d2978e9d6ce354f05071e5d3bda1489b4657951f9d6a207a73251b6c |
| Independent private process trace | c4bbd1ee81fbfad133a829c63e2e5bb3e57aa52d92cbc2f883014f120cbcef4c |
| Combined CRE and AFO reconciliation regression, 47 passed with zero skips | 3097471cd8dcf048951e666b2d6fc80f9497955e7e74f2dfa58cb26eabb0ef10 |

Reproduce from the clean combined checkout using the documented [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue), the same pinned Fabro binary, Python environment, PlantUML tool and accepted archive. Add --bound-journal to the final venue probe invocation and place strace -f -e trace=connect,execve,clone,clone3 -o /scratch/process.strace before the Python executable for the connection evidence. Keep the raw trace in private storage.

The tests cover contention between two intent writers, distinct literal attempt keys, nonce drift, provisional failed and unknown outcomes, a maximum-length native ID, stale or future timestamps, expiry before commit, atomic audit rollback, and generic-route exclusion. Static design passed 15 checks and SDD-1 passed 14 requirement references. The authenticated queue dispatch, worker join and exact AFO settlement remain under HM-T09c.
