# EGM Stage 9 review for EXP-001 native execution

## Review identity

Three fresh-context Goldfish reviewers used the installed Google EGM 0.2.0 implementation-readiness, codebase-details and style personas. Each reviewed the [native experiment design](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-design.md), detailed range 9–37, SHA-256 `4b053e15954ca9c4b9910d97f2329abc9d45938b2ebb6f1a465641267072f353`. The technical reviews used the PR #59 source at `69275d5b6d737e42ca909daf4e09e175d8d521fa`. The reviewers reported readable context and source-backed results. Native execution and model inference were outside the review scope.

## Readiness findings

| Finding | Evidence and resolution boundary |
| --- | --- |
| R2-B01 · Private admission and closure | Native `swe3_order.prepare` creates a work order and graph. `afo.dispatch.dispatch_pending` consumes an already authorized AFO order, linked mission and outbox command. Its normal and lost-ack adoption paths need the exact private store and Fabro identity, epoch, nonce and matching native receipts. Terminal acceptance requires provider and execution closure for the bound job. Define admission and publication ordering against grant revocation and stop. |
| R2-B02 · Exact request evidence | `structured.call` mints an ID at serialization. The native visit receipt does not carry that ID, and the gateway's generic refusal meter cannot join every early refusal. Preserve durable pre-send identity, exact sender and trusted receiver bytes by hash, provider identity and outcome, and immutable candidate-to-CRE evidence. The gateway's canonical measurement digest is a different artifact. |
| R2-B03 · Two-role native CPU execution | The existing role-context capture supports prompt nodes and scripts invoking `lrtx.runner --model`. It refuses the grouped SWE.3 graph that invokes `swe3_phase`. The approved roles and existing per-model trial/capability checks need a verified native grouped context producer. The separate CPU venue still needs both exact models, effective rendered contexts, protected profiles, isolation and signed authority. |
| R2-B04 · Pairing and accounting | Join each canonical run, request, provider effect and handoff. Preserve unknown costs and negative cases separately from eligible positive throughput. Use the existing full module handoff predicate, preregister the exact wording and workload, and verify paired timing, usage, quality and model identity before crediting an outcome. |

The style review requested unambiguous canonical-manifest signing, dated hardware evidence, an explicit token denominator and reproducible SDD-1 verification. M1-A, M1-B and M1-C remain held.

## Isolated reproduction

A read-only experiment generated the actual grouped graph with `swe3_order.graph` and configured a private workspace with `fabro.runconfig.write_run`. The existing `line_product_context.capture` refused it with `LINE_PRODUCT_MODEL_CONTEXT_EMPTY` when given an otherwise valid default model fixture. A control graph using `lrtx.runner --model` and a matching `_serve` edge produced a bound Author context. Both used profile digest `944d35be9d5ae40da92946b56471785b833bb3fbb9cf95c55300d38ab89e78e0` in the same source revision. Context proof SHA-256 `7389a384bcd581f9de681cb17199cbd598f8105eff6d6493678b5be0823a1a70`. The check created no Fabro runs and made zero model calls. The missing `.forge-run/model-profile.json` in current grouped `prepare` remains a separate input gap. The fixture supplied an explicit default-model record to expose the next authority failure.

Read-only model-file stat on Omniverse2 at 08:05 UTC on December 17 recorded the pinned Ornith blob at 37,802,149,280 bytes and Qwen at 29,047,084,384 bytes. The local workstation reported 33,337,815,040 bytes total RAM and 13,522,550,784 bytes available during the contemporaneous observation. These measurements establish the actual model file sizes and observed workstation capacity. A private, separate authorized CPU runtime for both roles and a representative native request inventory remain prerequisites for EXP-001.

## Grouped preparation source proof

The December 17 replay ran `swe3_order.prepare` from clean PR #59 `d0090d1e0a98cc7dff279aca32d766db88875840` against a private copy of accepted inputs. The prepared order seal is `d9fa5a295f52a3d59b28746a95ab15a94e7782f37a2a0b0707743ee35135c8bd`. It called the real `line_recovery.bind` while supplying a fixture result only at its upstream order/campaign authorization seam. The binder checks of actual workspace location, revision, phase, profile and default-model files remained in effect.

| Isolated case | Existing outcome |
| --- | --- |
| Fresh grouped preparation | `SOURCE_FACTORY_PROVENANCE_MISMATCH` |
| Exact factory revision recorded | `SOURCE_LOCAL_PROFILE_BINDING_CHANGED` |
| Complete pinned profile identity also recorded | `SOURCE_MODEL_PROFILE_INVALID` |
| Existing `workorder.model_profile` record also present | `BOUND_CONTEXT_ONLY_NO_DISPATCH`, with `dispatch_authorized: false` |
| Actual grouped model-role capture after source metadata was complete | `LINE_PRODUCT_MODEL_CONTEXT_EMPTY` |

The proof made zero model calls and performed zero Fabro dispatches. Its SHA-256 is `a798276f7e068e310d33b3d19f17a0e70aaffbf12c6df459ed06bb7e7c1c6644`. It establishes preparation prerequisites with an explicit authorization fixture. The remaining grouped role lookup uses the existing admission boundary and still needs its own native integration evidence. [Grouped role provenance plan](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-grouped-role-context.md)
