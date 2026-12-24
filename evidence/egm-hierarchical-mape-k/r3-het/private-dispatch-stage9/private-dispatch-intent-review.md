# Private Fabro dispatch intent qualification

The existing Conductor records the prepared private job's intent with `--prepare-private-dispatch`. The transaction changes the exact execution from revision 1 to revision 2 and inserts one bound evidence row. The original signed claim, scheduler lease, attempt, outbox, mission account and inference ownership keep their identities. The result gives no permission to start Fabro. [Dispatch intent contract](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-fabro-dispatch-intent.md)

## Independent Goldfish review

The Codebase Details and Implementation Readiness reviewers held `fc0e3648` over the undefined receipt and state matrix, shared writer ownership, and cutoff and commit recovery tests. Both reviewed the bounded revision `27e9db2b` and cleared the increment. The style reviewer identified ambiguous expectations for the peer instance, missing-receipt cases and cutoff outcomes. Revision `251498cf` clarified which state and response each case requires.

The implementation reviewer audited combined pin `63015649`. The follow-up resolved four items at combined `94da2339`. The signed probe verifies a normal first CLI acknowledgment in its own mode. The cutoff test advances the clock after SQLite commits but before the COMMIT call returns. Replay now samples expiry after the retained queue descriptor closes while the outer operations fence is still held. The signed failure cases advance the worker clock after the intent writes or insert an attempt-scoped history entry in the disposable original CRE journal at the same boundary. Both trigger a rollback. A recomputed receipt digest still fails if its scheduler epoch disagrees with the original claim. An initial run of the worker-expiry test returned the correct refusal but the fixture discarded the CLI exit code. The exact final pin `70a816d94026ae83ac6dcb389c21d3631b00fdaa` corrects that fixture and has identical runtime code.

## Signed process evidence

The disposable venue verified a newly signed package against the archived SWE.2 and SWE.1 inputs. With the verified original Fabro instance and a distinct peer, the public command returned `DISPATCH_INTENT_RECORDED` on the first successful call and replayed the same receipt. An exit at checkpoint 83 after the intent writes left the booking intact with no intent. An exit at checkpoint 84 after commit left exactly one intent and revision 2 for the same job. Reopening returned the same nonce, held lease epoch and revision. The AFO lifecycle was `POSSIBLY_LIVE` and its identity was `UNCONFIRMED`. The request ledger stayed empty. Mocked worker time and an actual attempt-scoped fixture journal row exercised late refusals after intent SQL projection, with no change to the booking. The probe restored the disposable journal's original bytes after the negative check.

A fresh-context Goldfish independently repeated the loss and replay probe on the exact final pin and observed the same outcomes. The signed identities and connection ports are local to each fixture, so the result hashes differ.

Both Fabro inventories remained empty. The traces show two disposable server starts per probe and only the permitted local TCP endpoints and failed external diagnostic controls. There were no connections to the denied provider. The five bound prepared files, three worker records and CRE journal kept their expected hashes. The native stage receipt and durable product binding remained absent.

The isolated regression suite passed 361 cases. One archived HAL workspace case skipped in the container and passed in the supplemental host run, which passed all 36 of its cases. The final regression runner used `-B -X pycache_prefix` and the sealed checkpoint for the first native unit. An earlier runner omitted the bytecode setting and used an archive whose first unit was the time-base pilot for the worker cases. The corrected runner exercised the previous intake, worker and Fabro observation controls with their intended inputs. Repository verification passed 15 static design checks and all 14 requirement and verification links.

| Evidence | SHA-256 |
| --- | --- |
| Signed process loss and replay result | `c7a3944d23fb32c2a6c97f9f4e73d5003bc9bdb6457a5c26f5cffcf7de414c0e` |
| Signed process loss and replay trace | `b7d955eecb0305c2973740172aee56ee9957c8d8dd8834653901f6d7242cb99c` |
| Independent signed process loss and replay result | `e683c54147dd2cf6c00aefdc1ed7c1520c813ee2e2177b8a079f7e6386843b3b` |
| Independent signed process loss and replay trace | `3547ace59b7f0a35d922f199ebecf6988422d7c72eded2eabc8396bab6e564ac` |
| Signed first acknowledgment result | `dcbf625c122fc3478d5d7115086008e8e5d44a31207901c0731b09027459a860` |
| Signed first acknowledgment trace | `706a68b3279c7e8dd90ce8aa2c897e3436a823ea2530df0b5921c4c564f456a2` |
| Shared loopback venue | `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15` |
| Isolated regression JUnit | `9cea2bf0dd8c235d9802b7c1d1355208dd6bf761bbfc04eec4eae71be28a1202` |
| Host AFO queue and reconciliation JUnit | `e5db043923cb473a7d0eab7259e853429c6f27e439103947bc9c079f22a9006c` |

Use the [existing loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) on the final composed source with `--dispatch-intent-proof` and `--dispatch-intent-ack-proof` in separate scratch directories. Compose from `09fba043` with PR #59 commits `fc0e3648`, `bff3f3b3`, `27e9db2b`, `251498cf`, `f8371a67`, `07b99e9c`, `7f091c41` and `6aaa1438`. The two probes regenerate and sign the disposable package at that exact source pin. Later scheduler re-fencing, durable product binding, CRE launch journal writes, native send, adoption, cancellation and terminal settlement still require authenticated verification under HM-T09c.
