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

## Stage 9 source preparation review

Fresh implementation-readiness, codebase-details and style Goldfish used Google EGM 0.2.0 and examined the exact initial 27-line plan at SHA-256 `7b1883a8adbe16bab90e4d8110573d4bc87cb1e09880f456a2200f5f9d28d2a0`. The technical reviews used the exact callable source at `d0090d1e0a98cc7dff279aca32d766db88875840`. They held P1 as proposed and maintained the separate P2 hold.

| Finding | Severity | Proposed resolution |
| --- | --- | --- |
| The standard model-profile producer emits an unlimited token marker. The Supervisor's governor would skip grouped usage checks. | Blocker | Read the Author default already selected in the actual native `workflow.toml`. Preserve the existing governor path. |
| Assurance and floor readers can infer two roles from the model-profile default. The `UNKNOWN` outcome could incorrectly become `PARTIAL` and pass a blocking condition. | Blocker | Preserve the absent grouped model-profile record. Keep actual role evidence under P2. |
| The common revision producer labels its evidence `recorded_at_launch`. Maintenance and recurrence consumers treat that value as an actual launch observation. | Blocker | Reuse the producer and record `recorded_at_prepare` with its observed commit and dirty state. |
| A graph or configuration write can fail after grouped preparation already published `QUEUED`. The `launch` error handler starts after `prepare` returns. | Blocker | Publish order and queue status after the manifest, graph, policy binding and TOML writes complete. Verify an injected failure. |
| The readiness recipe needs the exact profile, copied source layout, trust fixture and full regression entry points. | Major | Pin the previously measured pinned profile and input layout and keep real source and configuration checks. Establish the exact existing refusal codes with the native regression. |
| The protected P2 callback still lacks a verified launch-owned exact order and file reference contract. | Major | Preserve the P2 hold under HM-T04. A source-only P1 bind contains no role, runtime or launch authorization. |

The named P1 regression returned `SOURCE_FACTORY_PROVENANCE_MISMATCH` on the unmodified producer. Its baseline JUnit SHA-256 is `3ad1b826764517bd71a9c470122b9afe6abd820cd42f0041353b3b6b461a8bf5`.

## Bounded preparation follow-up

Two new technical Goldfish independently reviewed the revised 29-line plan at SHA-256 `4f0f46d2c287eea4383c107ff3f1aca2a9a2a1f73f86a5f3d660df0bff21d8d8` against the pinned source. They confirmed the governor and assurance issue was addressed by keeping the grouped model-profile record absent, the new revision basis describes preparation, and the proposed write ordering eliminates false `QUEUED` status for a workflow write failure. They held the grouped binder change. Independent readiness found that downstream recovery callers can write checkpoint evidence after a successful source bind. Codebase review identified that the grouped CLI bypasses ordinary `profile.select` and that the revision producer can yield a false clean claim on Git status failure. Both requested explicit grouped-order file and field authority checks.

PR #59 implements the preparation-only portion. Grouped preparation requires successful Git probes, records `recorded_at_prepare` and the selected profile, writes the existing workflow files and then publishes the order and queue status. The production `line_recovery.bind` and its checkpoint-writing callers keep their previous behavior. The proposed grouped source checks are held as P1b under HM-T04, with signed request values and local order consistency called out separately. The following grouped role context and native CPU runtime remain under P2 and HM-T03b.

A local producer proof showed the current assurance result was `UNKNOWN`, the governor path remained `WITHIN_BUDGET` on an empty usage fixture and an injected workflow-write failure published neither `order.json` nor `status.json`. It recorded zero model calls and zero Fabro dispatches. Producer observation SHA-256 is `1ceafbbe822f246cd3c24727d8ec55d0a674cba7ea844b40a7733a4c4d1ba7cd`. The first intermediate regression with only the producer changed reached the existing `SOURCE_MODEL_PROFILE_INVALID` refusal. Its JUnit SHA-256 is `74102ef19e957d1232851b3c6135cca03d0d130ca28cfd5179b3dd1ba2d49565`.

Source commit `b1c3c66d` passed 507 scoped tests and all 15 static design checks with the installed Fabro 0.362.0-nightly.0 explicitly selected for the legacy `resume --help` capability check. The suite exercised the real grouped preparation fixture, injected Git status and workflow-write failures, observed the unchanged grouped source-binder refusal, and checked existing assurance and governor behavior. The full JUnit SHA-256 is `ac1aee3f378caf275b361bcb106358a92bc64955a87622b4a4e749881cff0cbc`. The design traceability check passed with all 14 requirements and their frozen baseline links.

A separate fresh-context implementation auditor verified commit `b1c3c66d3503ad97a78ba9f23aedff142d9f0d95` and independently ran the two targeted preparation tests. Both passed in 1.81 seconds. The auditor confirmed that strict Git checks apply to grouped preparation, `QUEUED` follows completed preparation writes, and the existing grouped source-binder refusal and role authority remain in force. The auditor used fixture-backed upstream authorization and made zero model or Fabro calls. This evidence covers HM-T03a.

## Integrated CPU runtime plan bounded re-audit

Two fresh EGM reviewers held the initial integrated CPU plan on the native measurement routes, managed provider lifetime, grouped source and role context, and finite line authority. The revised plan selected the existing private finite PILOT/ACTIVE line-local store and ordinary signed model-bearing dispatch, preserved the existing managed provider lifetime and unknown-effect fence, and bound the CPU profile and role identity routes. The final bounded review found that P1b was still missing before P2. The protected `bind_native` calls `line_recovery.context`, and ordinary `valid_job` revalidates the same source. Grouped preparation intentionally omits `model-profile.json`. The Omniverse2 revision explicitly adds authenticated P1b before role capture, independent order/graph/TOML identity, existing ordinary continuation and restart source checks, and corresponding regression files. A fresh, independent read-only implementation-readiness Goldfish reviewed the remote plan and returned PASS for this bounded finding. No model execution or implementation qualification follows from the design review.

## CPU profile and mandatory native measurement routes

The first remote implementation increment on Omniverse2 (`10af5522`) reused the pinned compute-lab profile and CPU argument producer while preserving the original profile reference and the production GPU profile. The effective CPU profile digest binds the source, reference and resolved configuration. GPU-only additional output reserves are removed and both explicitly configured CPU model routes require native template/serialized measurement. The initial focused remote regression passed 60 tests. An independent Goldfish returned HOLD because swapping the Author and Inspector aliases could preserve the measurement route set while mismatching the role-keyed GGUF pins. The correction at `3733d0a94e2ba41b373d48704a9418bd0cff3654` requires the exact Ornith-author and Qwen-inspector mapping in both profile resolution and measurement policy and aligns the inspector runtime effort with the effective reasoning policy. It tests swapped reference YAML, swapped effective roles and the changed reasoning identity. A fresh scoped implementation Goldfish returned PASS for this exact revision.

The focused remote regression ran `test_compute_profiles.py`, `test_lrtx_profile.py`, `test_lrtx_v2_profile.py`, `test_lrtx_native_request_measurement.py` and `test_llm_gateway.py` on Omniverse2 using the private qualification checkout and state root, with CPU affinity 20–23 and no accelerator access requested. All 62 cases passed, with zero failures, errors or skips. JUnit SHA-256 `2f560e906ddc025b925fcc184bda2b4efe9eccb3e009ae2b86164b15795fd460`, private file `evidence/remote-cpu-profile-revision.xml`. The static design run passed all 15 checks, log SHA-256 `51145e5956292209c50c93aba49329ebd882ea7230b49f9ce9d9ea7a6aa4b3a0`. The earlier 60-case JUnit digest is `6f5d7d6ea7e4e2587645ec9399a2fe2af2417c3528f20b1e07c05df7dc0b98f7`. This increment qualifies configuration and route policy only. The worker lifecycle, production-isolated serving identity, protected native role binding and actual model-dependent experiment are still open. No model was loaded or production service modified.
