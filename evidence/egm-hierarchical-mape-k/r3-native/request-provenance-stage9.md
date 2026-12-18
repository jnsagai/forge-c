# Exact request provenance — isolated Stage 9

## Independent design review and resolution

Three fresh-context Goldfish agents used Google EGM 0.2.0 implementation-readiness, codebase-details and style personas. They reviewed the [scoped design](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-request-provenance.md) at commit `7037ccc09f18d9c5fe9de55581fb1a86b2167c4f`, SHA-256 `1b8982fc56c546e54b82f247334a8f9ab631b35ec3a27b0289f0c69641c78303`. Technical reviewers read the implementation-readiness standard, existing capture and admission sources, native transport and visit sources, and the M1-B contract. The initial result was HOLD for the isolated deterministic receipt increment. No tests or production operations were performed by the reviewers.

| Independent finding | Severity | Resolution |
| --- | --- | --- |
| The incumbent immutable helper performs an unbounded replay read on an existing destination, and the proposal lacked a precise custody and concurrency contract. | Blocker | Require a private 0700 owned root, retained directory descriptor and cooperative flock, bounded no-follow owner/mode/link checks for existing leaves, exact canonical bytes on replay and immutable publication only for an absent leaf. Require publication recovery and identity checks. |
| The incumbent strict JSON parser accepts exponent overflow and can disclose rejected input keys through exception details. | Blocker | Require strict UTF-8, recursive finite-value and Unicode validation, exact binding comparison and fixed refusal codes with no input details or chained traceback. |
| Scope identifiers, strict types, filenames, APIs, result field mapping and receiver comparison were insufficiently precise. | Major | Freeze the exact scope fields and existing native ID grammars, capture and join API, canonical filename list and observer-specific pinned digests. |
| Canonical replacement of both file records could otherwise escape the paired body comparison. | Major | Require independently retained exact receipt digests as join inputs and verify before parsing each bounded file. |
| Verification did not cover all scope/body/receipt mutations, privacy and custody boundaries. | Major | Specify the full mutation/refusal matrix, exact size boundaries, both observer roles and replay, and the no-overwrite/no-secret conditions. |
| Correlation ownership was ambiguous between HM-T05 and HM-T06. | Major | HM-T05 owns exact request provenance, trusted CRE comparison binding and foreign-tree control. HM-T06 follows for native accounting, terminal disposition and matched handoff. |

The Elephant resolved these findings in commit `bc18dac9ed5a99c19d7411d67554f0a39d919d01` (document SHA-256 `2b78db12a48785bc53eac082b393bc9ca07c534d6ceb3e38503572cee69b261b`) and ran the single bounded re-audit through three other fresh-context Goldfish.

The codebase reviewer returned material PASS for deterministic increment A. The implementation-readiness and style reviewers held final qualification for an omitted concurrent publication/custody/recovery test, explicit equality of both body digest and byte count, refusal precedence and malformed receipt tests with independently selected pin values. The codebase reviewer also noted these clarifications. All agreed the protected transport, native execution and CRE/accounting integration remain held. No reviewer ran tests.

The Elephant incorporated every remaining explicit test and contract correction in `3a89173f22e77dce13c5b72d3e043941974ff875`. No architectural finding or rejected alternative remains open for synthetic increment A. The independent re-audit HOLD is retained in this record and does not establish a qualification pass. A source/test review and actual deterministic execution are required before closing A1–A4. The protected runtime integration and the exact CRE decision correlation retain their separate prerequisites. The synthetic scope establishes no EXP-001 outcome.

## Independent source inspection

A fresh implementation-readiness Goldfish reviewed implementation revision `4f078aeb77cf59c0c637e3b0538be3a7ebbec082` against the finalized design (SHA-256 `e926204bd26d351aa6aac5b4d3b0f04ac9d35519a35bd75f32ea2b8dd92bd137`) and returned source PASS, with zero blockers or major findings within the trusted/cooperative directory scope. The reviewer verified strict wire and scope identity, normalized parser errors, the anchored directory lock and bounded leaf reads, immutable replay and pinned receipt equality of both byte digest and length. No production transport or model-admission interface changed.

The reviewer requested more precise scope-mutation refusal tests and concurrent identical first publication. Commit `6387cbe52fa0ee9c58eb4adcadbdb0e1ca6af6b8` adds those tests and nested duplicate-key/surrogate privacy controls. The reviewer did not execute tests. A1–A4 qualification remains pending the isolated regression result.
