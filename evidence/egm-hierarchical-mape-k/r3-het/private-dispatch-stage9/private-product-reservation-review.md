# Private product reservation qualification

The existing Conductor can now book a verified private claim with `--reserve-private-product`. The bound writer uses one transaction for mission accounting, product job, inference ownership and liveness. The job starts at `RESERVED` with `NOT_STARTED` native liveness. The original claim, attempt, outbox and scheduler lease retain their identities. This command makes no native send. [Reservation contract](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-product-reservation.md)

## Independent review

Codebase Details and Implementation Readiness Goldfish reviewed the first revision at `36a230db`. Their material findings concerned the shorter signed product deadline, durable job identity, exact replay, request origin and the separation of actual signed runtime verification from offline gateway controls. The approved bounded follow-up completed at `526802bb`.

The implementation audit of `26fc2397` found two request-routing gaps and three record-integrity gaps. The normal gateway could reach measurement when a caller reused a private request ID under a different job. The cached native path could accept a job ID whose stored JSON disagreed with the SQL row. The same receipt could replay with altered accounting time, and ordinary repair needed to refuse an ambiguous launch or a rebound job identity. The implementation at combined pin `f8b7ca62ebd5a023c6225dee0588b6a70900e7eb` checks the stored request owner before provider discovery, verifies matching SQL and JSON job identities, binds accounting time to the reserved product row and refuses unsafe ordinary repair. The original auditor independently verified all five dispositions on that pin. The final combined source `09fba043f61fe04bac5c330d863e779c85b9229d` differs only in the ordinary gateway measurement test fixtures.

## Execution evidence

The signed probe used the exact qualified claim on the existing accepted SWE.3 archive, distinct signed product and worker authority, the enrolled worker and the original CRE journal. After process exit 81 following its booking writes, the database retained its full pre-booking snapshot. After exit 82 following commit, a fresh process returned the same `RESERVED` receipt and inference lease epoch. The only changed tables were the existing product job, mission execution, execution liveness and resource ownership tables. The one accounting token was a reservation ceiling. The parent and an independent reviewer reproduced the signed probe on the exact final source. The request ledger stayed empty and both servers recorded zero native runs. The five bound prepared files, three worker records and CRE journal kept their byte hashes. The native policy hook binding was among the five retained files. The probe checked the absence of a durable product binding and an intake-stage receipt.

The syscall trace shows two disposable Fabro server starts and only the fixture's loopback API connections and deliberately refused test-network probes. The model endpoint received no connection. The offline gateway controls use a separate ordinary Store on a copy of the enrolled queue, with provider measurement enabled. They verify explicit and both cached and unresolved native-header refusals before provider discovery, tokenizer, upstream calls or generic native adoption. Low-level checks also refuse a stored private request under a different caller job. Timing controls exercise final signed and product cutoff refusal, late commit durability, late replay refusal and unknown outcomes after commit, close, fsync and authority teardown.

The ordinary fixture follow-up repaired missing policy modes and work-order context in 13 historical product tests. The same tests failed on the untouched prior combined source before reaching the assertions. The updated fixtures exercise existing product allocation, product outcomes and provider capacity without altering the ordinary workspace or policy requirements. Three gateway measurement cases initially supplied a fake Store without a transaction API. The final fixtures use a real empty SQLite test store and retain their original metering assertions.

The isolated regression run passed 302 of 303 cases. The archived HAL case skipped in that venue because the workspace was unavailable there and passed in the supplemental host run. The host runs passed 20 queue and archive cases and seven product allocation cases.

| Evidence | SHA-256 |
| --- | --- |
| Final signed reservation result | 372dc35d56bd2841fef4ae8b630df5f7fb7099c9472db036d621fc6c821f4468 |
| Final reservation process trace | 0789b42668aad362c99d8497a09143affabdc182366b660d0b1b52292737d939 |
| Independent signed reservation rerun | a058a31d37b1a15b977089a02af2fb9a782279d33cb3c98a6e9d067e6581b8ba |
| Independent process trace | f052d44890b7764a96063afc921c1669972c1e0389409f4290fea9d224246ff7 |
| Earlier ordinary product fixture baseline | 39f7fabc38150b13c9b0eb71a6ffc6a5b37115989ca69c8d22f3690b4c2b3a51 |
| Shared loopback venue | 8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15 |
| Isolated regression JUnit | 60e3a1d7867b4da1aaf89046fbc2d4541559f4786034ae200e44ae67c729ebac |
| Host queue and archive JUnit | f38e570e300ddc9482a73b46514e3791e65ba4b4ed801a58e0e225f055848dd9 |
| Host product allocation JUnit | 60bc30e8b8b6d8f03b92aed95c4b8f2deef53abe5ae4f69e9ae51843bb21e53e |

Reproduce from the previous combined claim pin `2514548d` with PR #59 implementation commits `cd688b2e`, `beb69057`, `3d83ce0a` and `6ef6c71d`. Include the reservation contract from the latest commit when composing it onto the claim pin. Use the existing [ownership-preserving loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) with `--reservation-proof`. Native dispatch intent, CRE launch journal mutation, native send, adoption, cancellation and terminal settlement still require their own verification under HM-T09c.
