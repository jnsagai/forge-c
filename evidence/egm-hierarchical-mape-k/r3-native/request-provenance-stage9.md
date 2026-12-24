# Exact request provenance — isolated Stage 9

**Commit ids.** Twelve of the commits in this file were private when they were reviewed and tested. Since 2026-12-23 the text names the published commits with exactly the same patch. Their parents differ, so the full trees can differ from the ones that were tested. The [list of commit ids](../commit-references.md) marks them as "Corrected in the reports" and gives the original ids.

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

## Deterministic A1–A4 qualification

The model-free network-isolated test container ran the complete 34-test `test_afo_native_request_provenance.py` verification on composed revision `ee02049f7ef3237178b6c7d86bd2a520171bce17`; all 34 passed. The existing native request measurement, gateway, capture and self-optimization suites collected 42 tests and passed all 42. A1–A4 now have deterministic implementation, independent source review, and actual test evidence. The test corpus includes exact SHA-256 across matched raw application bytes; mismatched serialized bytes and length; all scope mutations; binding and model mismatches; bounded body and receipt reads; nested parser and privacy controls; no-follow directory/leaf refusal; real competing threads, exact replay and differing first publication; named-directory replacement; and pre-/post-link injected publication fault with retained-file recovery.

The same container run passed 756 of 757 collected tests with zero failures/errors and one unrelated archived HAL workspace case skipped. The archived case passed in the separate 36-test host suite. JUnit SHA-256 `51cfe7f1318c80f2b2d83d662d07e87d6aa173713b53bb6cf5674348ee02f953`; the raw reports and evidence index are in `forge-egm-v19-cancel-terminal-evidence-20261218` (manifest SHA-256 `0c3fabb951149491418989a0485de1336aa2b06eadfd5e03c81b0f410650e5ae`). All static design and traceability checks passed. No provider, production service or model was used for the deterministic receipt tests.

Increment A is qualified under the documented trusted private directory and independent digest-pin assumptions. HM-T05 still requires the protected native sender/receiver integration and exact CRE/Comparison binding. HM-T06 accounting and actual native matched-pair handoff, the admitted pinned CPU runtime and EXP-001 remain pending. The receipt component has no production call site.

## C1 deterministic native comparison and CRE identity join

The scoped design at `0758807dc` received three independent fresh-context EGM Stage 9 reviews. Implementation Readiness passed the design, with clarification requests for canonical serialization, test paths and overflow handling. Codebase Details and Style held readiness on the native Change-reference length limit, insufficiently independent refusal and outcome controls, and the precise return/refusal contract. The Elephant resolved these in `6bab58770` and `7ba3f88a5a5988be8093382c5b9cebbf277f80f2`. A separate bounded fresh implementation-readiness reviewer inspected the exact final C1 plan and returned PASS. The reviews did not execute tests.

C1 reuses the native read-only `_cre_snapshot`, existing CRE schema and `tree_sha256` for exact revision and tree identity, and `Comparison.outcome` for the native comparison. It requires independently retained scope and pins, bounded canonical promotion bytes from the actual ledger, canonical comparison bytes, and exact pairing, result, policy and experiment identity. It preserves distinct native outcomes and always returns TRACE_ONLY with no production authorization. The native pre-run review and CRE policy remain unchanged.

An independent source Goldfish examined `7ea08c3df1e2b36a75199a84ef4c6234822f122c` and returned HOLD because finite float operands can produce infinite gains without raising `OverflowError`, and the promotion ID test did not prove refusal before ledger access. Commit `203bd43f57498879c2da1a2745210e5d44c05ebf` adds the C1-local finite-gain verification and separately re-pinned floating arithmetic and ledger-access tripwire tests. A fresh bounded Stage 9 source re-audit of that exact commit returned PASS, confirming the raised and silent overflow paths, pre-ledger identifier check, independent pins and incumbent behavior. No tests were run by the reviewer.

The isolated no-network test image executed all 76 tests on `203bd43f57498879c2da1a2745210e5d44c05ebf` with zero failures, errors or skips. This includes 54 new C1 cases, 12 existing crosswalk cases and 10 incumbent continuous-improvement cases. The new tests create disposable real Git commits and an isolated CRE ledger. They demonstrate exact revision/tree correspondence, alternative commit with identical tree refusal, coherently false tree pin refusal, full expected scope mutations, independently pinned canonical/schema/encoding/size failures, native outcome invariants, both raised and silent overflow, and preservation of distinct rejected, inconclusive and regressing outcomes. JUnit SHA-256 `059b2e3c7cf2d32fe1c0e47194f4947de3484dc26f5caf45cf796a6b3c230e3a` (external report directory `forge-egm-native-c1-result.qO8UR9WZ`). The intermediate 74-test suite passed on `7ea08c3df` before the overflow improvement; JUnit `1c5ea99a6d4186a29fa4e6151386ef95f7093ee9adb138004e79e85c7a56c2ee`. All 15 design checks and all 14 requirement traceability links passed on the final source.

C1 is deterministically qualified within its documented trusted scope. HM-T05 still needs the actual sender/gateway protected transport join and the native runner's verified source of the independent C1 pins. HM-T06 must qualify native costs, handoffs and observed outcomes. No model or live order was used, and this result establishes no EXP-001 efficacy.


## B1a signed experiment manifest, source and CIA consensus

The B1a implementation is a read-only deterministic increment. The reviewed native manifest schema SHA-256 is `bf722b5d1c7db4680e61263fe4929f130d3a593066b695e2fc7509885ff1df36` and the implementation plan SHA-256 is `fccc707947ec12f122558f834130d1ded74ac891a5615fad7c0cb0bed350d7ad`. Source `ab1395ffdc1b225b2f6601b88b38b193afab0160` introduced content-addressed manifest and CIA snapshot verification, strict finite schema validation, exact matched source treatment, protected role/profile identity and separate manifest grant intersection. On Omniverse2 the first 26-case deterministic suite passed, JUnit SHA-256 `d2591da2931e0c852be2e9fad49d9ac3bc94a5df8fd119e4abb77575294ecf10`.

The fresh independent Codebase Details Goldfish held this source on three material findings. The selected arm had to authenticate the exact original finite Line control signature and its signer, including actual revocation and expiry. The paired source proof needed to validate both real prepared grouped orders and the current selected source, rather than a self-consistent synthetic receipt. The CIA snapshot reader also needed the existing 64 KiB row bounds when verifying frozen evidence. Correction `351e6f0b01275253d11139a0d067d516cf7b33cb` uses the existing authorization verifier, full grouped native source verification, and bounded review records. Its 49-case remote suite passed in 98.195 seconds, JUnit SHA-256 `1c828e0259363c4ce6ca379c6d2895a3172c55c41902cd7fae53abb07b84c062`.

A fresh Goldfish re-audit cleared those three findings and identified two further wording-only controls. Normalization had to preserve the contents of interpolated expressions and the tracked source mode had to remain unchanged. The typed refusal for an unresolved revision also needed to be preserved. Corrections `bcd7d76f6a40781b71dabfb629a3e8d87d2ee486` and `5f3bdffae4430f28cd54e2a55b7afd61131406e0` preserve expression, formatting, non-wording source, and file-mode identity. A fresh scoped independent Codebase Details Goldfish returned PASS for these remaining source findings at `5f3bdffa`. No reviewer executed the tests.

The final regression on the exact `5f3bdffa` source ran in Omniverse2's private Python 3.12.14 environment on CPU cores 20–23 with no requested accelerator access, using the protected accepted architecture and delivered SWE.1 fixture. All 50 tests passed in 105.762 seconds, zero failures, errors or skips. JUnit `remote-native-experiment-manifest3.xml` SHA-256 `b0e14aae2237d943e4d6c0520770dfeafca51cbfee659b177015cbced4812db6`; static design checks 15/15, log SHA-256 `ef028b88639788afd2e3df9a49b3f3aef8b035755bcbb718f7c87e9c4a59d4be`. The real deterministic fixture prepares both exact Git trees from the accepted input, creates ephemeral fixture signers and finite signed control/manifest grants, and exercises foreign signer, expired/missing/revoked/underscoped grant, incorrect original control, changed prepared graph in either arm, canonical snapshot bounds, substituted review and changed source-treatment semantics. It makes no actual model calls, grants no production authority and submits no native Fabro run. Evidence files are retained in the private remote qualification directory.

B1a qualifies the standalone deterministic verification functions. B1b original product lifecycle propagation, B2 immutable pre-send visit/observer pin integration, actual native two-role CPU runtime and EXP-001 remain separate unqualified gates.


## B2 protected visit registry and original observer pins

The B2 storage primitive at `417ef3b006bd7b6eece755d50cf29dffcb1c5d06` adds exact immutable visit and request-index records, a protected per-task monotonic ordinal, and original application-observer digest pins under the existing directory descriptor lock. It preserves the A1 public capture and join behavior. The first remote deterministic suite passed 52 cases, JUnit SHA-256 `68300089c9ee857fa95504d326b4d5ce3dbe5fcd1203996a1ceb9bf328c98bf5`.

The fresh independent Codebase Details Goldfish held this source on strict typed index validation and request identity between slot and index publication across tasks. Correction `60729a6657a21146ae173f48e4be867708b20896` revises the B2 contract to include one bounded job-wide pending-registration marker under the same directory lock. This marker binds the original request before slot publication, is recovered before registration of any other task, and is removed after checked cursor advancement with directory synchronization. It uses no additional scheduler, provider dispatch or unbounded historical scan. The exact immutable index is validated for canonical typed values even during recovery. The bounded fresh Goldfish re-audit returned SOURCE PASS with zero major or blocking findings. Test execution was NOT_RUN by the reviewer.

On Omniverse2 the final deterministic B2 registry and incumbent A1 application-byte provenance regression at `60729a66` passed 56 tests, zero failures, errors or skips. JUnit `remote-native-visit2.xml` SHA-256 `0e4f92d0a29cdf38d0495aa43b40012dbf3b564f4f575958f242f8acf065bece`; static design checks 15/15 SHA-256 `52c1c5e34d157881f18de7c946e7b9a8e86ce3c99d27380f3fc426da4fc7d462`. Tests exercise both roles, interruption after the five publication boundaries, same-task and cross-task recovery, corrupt Boolean/floating-point index ordinals, conflicting request identity, concurrent allocation, missing cursor, receipt capture before a missing pin, changed original pin, missing registration, changed native lifetime and differing wire bytes. The deterministic storage helper does not interact with Fabro, the provider or acceptance. Native instance observation, sender/gateway integration and actual CPU role execution remain open.


## B1b signed original product lifecycle and role admission

The B1b implementation at `3081db4dea8ac8664fba5bdb3e65e52ad024e102` propagates the exact optional manifest reference from the existing signed grouped CPU Line control through original job registration, launcher payload, native claim and parameter verification, protected role context, and both existing generation admission fences. The standalone manifest checks are reused at these boundaries. Ordinary product paths remain unchanged. The first 131-case remote regression passed in 181.412 seconds, JUnit SHA-256 `87f5738e24cfa9ad129ae6be242e9347b136d3faf189b95fcfee883067ce0758`.

A fresh Codebase Details Goldfish passed the implementation source and held B1b qualification on the need to exercise actual native binding across interpreter restart, wrong native identity/nonce/epoch, changed experiment reference at both request admission fences, and complete request data for revocation. Correction `83d97cde4d67c55dccd59a8134d5a578d2be7b30` adds the original operations-epoch comparison for experimental jobs through the existing authority gate and expands the real signed private fixture. It produces separate fixture role-trial signatures, uses the actual launcher payload and local claim, runs the actual native parameter and binding callbacks from the protected per-order checkout, reopens the original job in a separate interpreter, and exercises both role reservations, start fences and simulated reconciliation. It checks wrong native run, wrong nonce and epoch, missing manifest reference at reserve and start, the private prepared-intake inference denial, and full-request control revocation. The external Fabro label observation, header transport prerequisite, gateway health and provider effect are explicitly substituted with deterministic fixture results. The test claims no actual native model run, capability or acceptance.

The fresh bounded independent Goldfish returned SOURCE PASS on B1b at `83d97cde`. The two-case actual signed private/ordinary fixture passed in 71.196 seconds, JUnit `remote-native-experiment-binding2.xml` SHA-256 `410dc4a1ecde6001b24371c9feb3bab3d104ca6f1abece827a70f5d3cdcc2454`. The final scoped regression passed 131/131 tests in 190.810 seconds with zero failures, errors or skips, JUnit `remote-native-experiment-binding3.xml` SHA-256 `b861ed86932f944a5729542637de66a480a779f5fcef8784e27924137f2d9c67`. Static checks passed 15/15, SHA-256 `ef028b88639788afd2e3df9a49b3f3aef8b035755bcbb718f7c87e9c4a59d4be`. The reviewed changes were then cherry-picked onto the already qualified B2 registry branch. The published commits `3081db4d` and `83d97cde` are the result. The private fixture invokes current engineering inputs, actual ephemeral signatures, real queue and mission ledger, and no model calls. The actual native Fabro lifetime, sender/gateway byte observation, CPU provider model placement and completed native handoff still require B2 and subsequent qualification.


## B2 original Fabro and CPU serving identity

Source `ed11d8477f40e4da44655689950dc7196f4b769a` enrolls the original live private CPU Fabro child after the existing startup health checks, retaining its checked process, listener, executable, SQLite and network namespace identity in the existing protected services record. It binds that exact receipt to the original registered product context at the pre-native callback. The sender and receiver derive the same native instance digest from the original Fabro receipt, current scoped provider lifetime and namespace-specific authenticated Fabro observation subject. Only the outer observer performs host-PID revalidation. Both use the original run ID, workspace and labels and refuse foreign or changed evidence. The first 85-case remote suite included real disposable pinned Fabro processes and passed, JUnit SHA-256 `bf53c5f42bf3fa721f120659dbd0222b86931f5af0faae705aaa30f801e585da`.

Independent Codebase Details Goldfish passed the main source seams and held enrollment on the need to verify the bounded existing immutable leaf before replay. Correction `b571f30768357c0950bc2723a0cd8b9e3b3a911a` verifies no-follow owner-only receipt custody and exact canonical bytes prior to immutable replay, with a fresh readback and original identity. It also reads the private token through the existing bounded descriptor snapshot, requiring one exact bearer and never retaining its bytes in observation evidence. The fresh scoped independent Goldfish returned SOURCE PASS on the correction. The final regression including real disposable authenticated Fabro observations, original signed private product lifecycle, incumbent stack lifecycle and native-product bridge passed 158 tests in 333.138 seconds, zero failures, errors or skips. JUnit `remote-native-instance2.xml` SHA-256 `efe68147e0747316f24706d7434ccae8e8cf6dd0d3bff7c5a9f8c25747fe12b8`; static design checks 15/15 SHA-256 `ef028b88639788afd2e3df9a49b3f3aef8b035755bcbb718f7c87e9c4a59d4be`. The real Fabro fixture uses disposable servers with the pinned binary and denied provider. Both fixture observers share a kernel namespace and the provider/registered execution projections are deterministic fixtures. No actual provider model is called, and actual protected split-PID namespace topology, source-role sender/gateway integration and real CPU role execution remain subsequent qualification requirements.

## B2 native sender and gateway call sites

The isolated implementation at `27f17e0f` hooks the original native TaskRunner and the authenticated gateway's original application request before provider selection and start. Original independent registration, sender and gateway pins, native scope, model identity, and lifetime are joined through the existing protected visit registry. The first verification exposed an invalid fixture expectation about repeated measurement calls. The independent source review held the candidate on typed refusal detail in the task visit record and experimental workspace custody checks affecting ordinary CPU jobs. Corrections `c10aeb17` and `67422295` preserve the concrete refusal and original request ID, verify the early cost-cap path, and defer experimental custody checks until the registered control selects an experiment. A regression against an ordinary minimally constructed TaskRunner exposed an absent fixture profile. Correction `2d10193a88cb39f56f51a48d982aa7e4c8c637e1` preserves this existing entry point. Fresh independent Codebase Details Goldfish returned SOURCE PASS on the final source and no remaining material findings in the scoped review.

The final Omniverse2 isolated regression on the exact source passed 550/550 tests, zero failures, errors or skips, in 251.445 seconds. JUnit `remote-native-wiring3.xml` SHA-256 `4b1efeb6099bffc57075317f18e0907527ebb2243d0c894b8f1c24836f93782e`. Static design checks passed 15/15, SHA-256 `2a4e7fdd700a67b01cb4c0867ae14d65c2c6e4828716a4239caa7d54fb2b0b92`. The suite covers native design and request measurement, grouped admission, signed CPU fixture lifecycle, protected visit/provenance, gateway capture and ordinary/durable routing regressions. Real provider inference was substituted; the original private split serving topology, real CPU model-bearing execution, matched accounting and verified handoff remain unqualified. The separate prior actual Fabro fixture covers original instance observation without model execution. No GPU service or production order was changed.

## C2a.1 protected visit inventory

An independent Implementation Readiness Goldfish reviewed the original C2a–C2c draft `e128b51060d5a26fe7dcb0d721b36b3b403989f1`. Its HOLD is retained for the historical authority path, exact evidence schemas and provider accounting, negative-oracle semantics, existing Comparison threshold binding, and singleton ACT runner. The checkpoint refinement scoped only the protected evidence inventory. The first independent readiness review of `e4999514` held on missing latest slot/index refusal precedence. Correction `ab5375969ea4cc3061ff11b343c05212e23a01b0` preserves the incumbent cursor's conflict classification and specifies missing earlier evidence separately. A fresh implementation-readiness Goldfish returned PASS for that exact slice with no material findings. All remaining C2a–C2c work stays held until its contracts are resolved.

Source `d899392a947300df50075cd732e33244e0b68a27` adds a nonblocking shared observation lock and complete, bounded, read-only inventory of every original cursor, registration, index, observer pin and receipt. It verifies both sides of the filename roster, typed ordinal continuity, unique request identities and original application-body pair, and never repairs or allocates. The initial focused regression passed. The independent Codebase Details Goldfish held the first source on checking the deadline between individual reads and after final directory custody. Correction `d9637ea4b43d8f13bd47fbffc93d8c55c0899d6b` adds the per-read and post-context checks with unchanged ordinary writer behavior. A fresh independent source re-audit returned PASS with no material findings. Its minor test observability note was addressed by the test-only `22ff47af`, which also spies on direct receipt reads.

The final source regression on Omniverse2 passed 96/96 tests in 54.439 seconds with zero failures, errors or skips. JUnit `remote-visit-inventory2.xml` SHA-256 `b2a12318bb512983dffef6178a2898580fbb032120a0dae6b0eed582d70261cc`; static design checks 15/15 SHA-256 `f94afdf29e350188b5be8d237ee5b1611a8a5c52b53029322937832cf7536a02`. The expanded direct-record/receipt expiry tests passed 5/5, JUnit `remote-visit-inventory-deadline.xml` SHA-256 `f09109ac796128b711e81aec0d21435c3540f8cea5e739346e97bbf3424c07fc`. This is a deterministic evidence inventory with no claim of provider usage, historical authority, acceptance or matched experiment result.

## C2a.2 read-only original native job request accounting

The C2a.2 implementation readiness review identified global request ownership, measurement/refusal truth table, precise original role/envelope/provider history, ambiguous native identity, and common observation custody. The independent re-audits also exposed the mandatory Line-worker outbox enrichment and the exact native measurement and historical worker receipt contract. The resolved contracts are in native-experiment-accounting.md, through `6e1e117e`. Source `85d8f2fc737d9005d00e2985604affcbc0ee0d8e` added a read-only projection of original job/mission/attempt/Line-worker, protected visit receipts and exact mission request ledger including distinct reported, reserved and charged tokens. The first targeted run stopped with nine passes and one failure on the fixture expectation for a missing original worker receipt.

The first independent source review held the candidate on competing nonce references and duplicate launch commands, original QUIESCENCE evidence, fixed SQLite and missing-evidence classifications, the legitimate NOT_DISPATCHED predecessor, missing-metadata context bounds and omitted regressions. Correction `556660c8a5f2bf6eb610c7bce3dc6c5406b75187` implements these source and fixture changes. Its initial composed model-free regression passed 115/115, JUnit SHA-256 `c3c4e526f01aff77e791ef5101e9e6d5eba9b4290e19d474068f6a8f6528ef44`. Test-only `5e3d3c210e963336c6d798da862579508656132d` adds 25 specific original-dispatch, quiescence, historical worker, SQLite and custody review regressions. Its focused accounting suite passed 44/44, JUnit SHA-256 `10f578b0eb2b0d479327ddf06fe7c87c30d8c597ba1aa016de9e7056233b2d24`. The combined 140-case regression also passed, JUnit SHA-256 `5426bb3a534ba83d54fe779354b6bb2e0b5483fc058dd76f2c7d946a846feea6`.

The fresh independent source re-audit held the expanded candidate on two remaining original proof classifications: a surviving valid QUIESCENCE with missing NATIVE_TERMINAL must preserve known measured usage as UNPROVEN, and a LOCAL_LAUNCH_NOT_STARTED receipt must bind actual job, nonce, lease, failure and reference. Correction `d073776fb040c15edaae4f7f933db1f550ecb5a5` validates each available proof independently, compares both only when present, validates the historical local launch proof using the existing execution predicate and reference formula, and adds specific regressions. Independent review cleared that source logic but required a valid NOT_STARTED fixture with null quiescence reference and a truly isolated local source-copy mismatch test. Corrections `1c7e9cb287f73ccb49f74cdb32e82589e35d8a08` and `2678f25888d359bd1e21ef32b5272ea730ffa214` resolve both test findings. The targeted 12 terminal tests passed at `1c7e9cb2`, JUnit SHA-256 `433a13843e27372113c3bbdce23bdc88cfb1adf793f7dc7e04b4fa3b2958b838`. Fresh independent Goldfish confirmed the final isolated fixture delta PASS at `2678f258`.

The final exact Omniverse2 isolated regression on `2678f25888d359bd1e21ef32b5272ea730ffa214` passed 151/151 accounting, visit and original request-provenance tests in 214.527 seconds, zero failures, errors or skips. JUnit `remote-handoff-final-terminal-check.xml` SHA-256 `9aa03e004b88f8ff1d8ff56a76ba90edd781bd5e9e8a223b162be5af79aaebef`; static 15/15. All qualification here is deterministic protected-record and read-only SQLite observation, with model calls and owner authority absent. It establishes original job request-accounting completeness within this scoped contract, not historical signed authority, actual model-bearing CPU generation, independent handoff acceptance, arm/seed/oracle/timing/CRE comparison or EXP-001 efficacy. The implementation and evidence were prepared in the separate handoff verification checkout; publication remains for the implementation owner after checking concurrent edits.

## C2a.3a native rework origin authority

**Scope.** A native rework candidate (`D/revisions/R/workspace`) now keeps the original registered workspace as its only execution authority. Its copied binding is compared byte for byte with the original and never identifies a job. The frozen [C2a.3a contract revision 3](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md) records the design.

**Review history.**
- The Stage 9 readiness review of revision 1 held. The bounded re-audit of revision 2 (`993c2bcf`) also held: readiness found 1 Blocker, 6 Majors and 6 Nits; codebase found 4 Majors and 6 Nits. Most findings concerned the test contract.
- Revision 3 (`4d154eec`) resolves every finding and is a complete superseding contract. The [Stage 9 report](c2a3a-stage9/implementation_readiness_report.md) records the findings and their resolutions.
- Production measurements on Omniverse2 checked two contract assumptions. Real candidate trees are owner-only (2700 directories, 0600 single-link files). A real `stages/independent_review.json` is 645,609 bytes, so the reader uses `MAX_BYTES` for reading and parsing; the default 16 KiB parse limit would have refused it.

**Implementation.** Commits `cccddd44`, `082c6fa2`, `455b9703` and `a0b186e6` change:
- `TaskRunner.native_origin` and `_native_entry`;
- the stage workspace that `swe3_rework.run` passes;
- `prepare_sender`/`capture_sender` with `origin_ws`;
- `_rework_read`, `_rework_dir` and `_verify_rework_workspace` (checks 1–7).

`structured.call` is unchanged.

**Tests.** The signed model-free grouped harness gains a `rework` mode that runs after `bind`/`restart` in a separate interpreter from the committed worktree. It:
- builds candidates n = 1 (no state; the reviewed wrapper exceeds 16 KiB) and n = 2 (sealed state) with the real `write_stage`/`copy_candidate`;
- passes Author and Inspector through the real TaskRunner, structured request bytes, both adapter roles, visit registry and mission ledger;
- runs 26 single-mutation refusal cases, 22 at prepare and 4 at capture, each followed by a restored positive n = 2 run.

`_native_entry` has a unit truth table: GPU work and unbound work never reach the adapter.

**Independent review.**
- A fresh Goldfish source review of `455b9703` held on one Major: the candidate path-shape guard had no isolated case.
- `a0b186e6` adds `p3-outside-revisions` and `p3-not-named-workspace`. A fresh verification review found the Major RESOLVED with no new Blocker or Major.
- Accepted residuals:
  - P4 is also refused by check 2, and the `realpath` checks have no isolated case;
  - K3 is also refused by check 4;
  - a stale "24 cases" comment;
  - a setup failure in the rename cases can mask its own error;
  - no case covers a `revisions` directory outside `D`.

**Qualification.**
- The fixture's 8-request, 10-minute mission could not cover the rework mode (run `cccddd44` stopped with `MISSION_REQUESTS_EXHAUSTED` after both candidates and P1 passed). Its windows are 40/45 minutes with `max_requests` 128.
- At `455b9703` the 8-file command passed 761/761 with zero skips in 1063.7 s. JUnit SHA-256 `33aa186e278c7a5823f8cd14a01f35ed3be14853b8c1094bce2b12e5bb01838d`.
- The final exact Omniverse2 run on `a0b186e6b678ec9ee42a21083bc9591208fa1b2c` passed 761/761 tests in 1671.6 s with zero failures, errors or skips; the signed grouped experiment case took 1381.0 s. JUnit `remote-c2a3a-a0b186e6-20261218T182840Z.xml`, SHA-256 `94cfc2b96ab6ff4dd279b1c43eec384462d8458b1ee9f6d0e8c42de53e145830`. `validate_design` passed 15/15 and SDD-1 passed 14 requirements.
- The CPU was pinned to cores 20–23, `CUDA_VISIBLE_DEVICES` was empty and model calls were 0.

**Not established.** This qualifies deterministic, model-free rework origin authority within the scoped contract. It does not establish C2a.3b task-note outcomes, historical signed authority, arm/oracle/timing accounting, model-bearing CPU generation, or EXP-001 efficacy.

## C2a.3b order-local immutable experimental task notes

**Scope.** Experimental native task notes:
- take the next order-local note attempt, instead of reusing the protected per-job visit ordinal;
- are published once and never replace an existing note;
- carry the registry's own identity of their registration and, when VALID, the seal of the receipt written right after them.

Ordinary notes are unchanged. The frozen [C2a.3b contract revision 3](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md) records the design and the accounting rule that C2a.4 must implement: typed note outcomes `NOTED`, `ABSENT` and `CONFLICTING`, and receipt attribution by `receipt_sha256`.

**Review history.** The [Stage 9 report](c2a3b-stage9/implementation_readiness_report.md) records every finding and its resolution.
- **Revision 1 (`f1162c0b`).** Both Stage 9 reviewers held it:
  - readiness found 1 Blocker, 2 Majors and 7 Nits;
  - codebase found 1 Blocker, 5 Majors and 7 Nits.

  Both Blockers were the same: the integration re-attempts were promoted from the draft without a call. Codebase also asked to reuse `durable.immutable_bytes` and the registry's `registration_sha256`.
- **Revision 2 (`d2d9b55c`).** The bounded re-audit held it with 2 Majors:
  - a `packet` join is not unique;
  - a backslash-n bytes literal would break the non-raw script string.
- **Revision 3 (`15dfd17f`).** It resolves both Majors and proceeds under the bounded rule.

**Implementation.** Commit `d70e8e5c` changes `swe3_tasks.py`:
- `last_note_attempt`, now shared by `first_visit` and the experimental numbering;
- `save_note`, which calls `immutable_bytes` with mode 0600 for experimental notes and `save` otherwise;
- the experimental note identity fields `native_job_id`, `protected_visit` and `native_registration_sha256`;
- the VALID `receipt_sha256` binding.

**Tests.**
- **Unit tests** cover:
  - the parser: other keys, receipts and staging files are ignored;
  - publication: new, replay, collision, and ordinary replacement.
- **Batch test.** Protected ordinal 1 is used on every call, which emulates a fresh job per stage invocation. It checks that:
  - the notes are `visit-1` to `visit-k`;
  - the `native_retry` budget sequence is unchanged;
  - the identity fields and registration digest are correct;
  - no note goes through the replacing `save`, including WAITING_FOR_GATEWAY;
  - ordinary notes carry none of the new fields.
- **Signed grouped `rework` mode.** Three steps after the 26 C2a.3a cases, through the real TaskRunner, adapter, registry and mission ledger:
  1. the first note's fields and receipt binding;
  2. a fresh attempt over two existing notes publishes `visit-4` with protected ordinal 2, leaving earlier notes byte-identical;
  3. a forced collision is refused with `IMMUTABLE_ARTIFACT_CHANGED`, leaving `visit-1` unchanged, with the request registered and charged and its outcome unpublished.

**Independent review.** A fresh Goldfish source review of `d70e8e5c` returned [ACCEPT](c2a3b-stage9/source_review_report.md), with 0 Blockers and 0 Majors. Two Nits are resolved in ``6656e3ca``:
- the absent identity fields are now asserted;
- the case comment is updated.

Accepted residuals:
- in step 2, the mode and link checks also hold for `save`;
- `expect_capture` locates notes by the protected ordinal, which works only because every `neg-*` key is fresh.

**Qualification.** All runs used CPU cores 20–23, an empty `CUDA_VISIBLE_DEVICES`, and no model calls.
- `d70e8e5c`: the 8-file command passed 765/765 with zero failures, errors or skips (both grouped cases ran) in 681.2 s. JUnit SHA-256 `1c2c571236adfc635134a76202c4f99963a5f7d010c4188607d92a6c7f583f08`.
- Final exact run on ``6656e3ca19a6419e9ffe24e357a58a1d627336ab``: 765/765 tests passed in 1273.1 s with zero failures, errors or skips; the signed grouped experiment case took 1032.2 s. JUnit `remote-c2a3b-6656e3ca-20261218T195256Z.xml`, SHA-256 `1564b456cbb24f3c6f9ddd2277ebe82792e3dd990d4683ecdcd699f53a57b54c`. `validate_design` passed 15/15 and SDD-1 passed 14 requirements.

**Not established.** This qualifies deterministic, model-free task-note identity and no-replacement publication within the scoped contract. It does not establish:
- the C2a.4 projector that applies the note-outcome rule;
- historical signed authority;
- arm, oracle or timing accounting;
- model-bearing CPU generation;
- EXP-001 efficacy.

## C2a.4 read-only job task-note outcomes

**Scope.** `observe_job_notes` is a read-only function. It joins the request rows of a closed C2a.2 job projection to the order-local experimental task notes of that job's prepared order, by request id. The frozen [C2a.4 contract revision 3](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md) records the design.

Each request gets one outcome:
- `NOTED`: the note matches all seven identity fields;
- `ABSENT`: there is no note;
- `None`: the request was refused before sending.

These cases are refusals:
- a conflicting note, a duplicate note, or a this-job note for an unregistered request is INVALID;
- an ordinary note is INVALID in an experimental order;
- an open projection, a `.publish-` staging leftover, or a change during the observation is INCOMPLETE;
- enumeration past its entry, byte or time bounds is BOUND.

Notes of other jobs are listed with their request ids, so that the arm slice can verify them. The contract withdraws the C2a.3b receipt-attribution rule. An inventory of every writer under `D/tasks` and `D/unverified-tasks` showed that receipts legitimately exist without a matching VALID note. Arm acceptance comes only from the verified native handoff and the oracle.

**Production fit.** The contract's directory and file rules were measured read-only on TIM order `WO-F014-SWE3-TIMM-20261211-24` (2026-12-18 20:35Z):
- `D`, `D/tasks` and all 4102 task directories are mode 2700;
- all 5651 files are mode 0600 with one link;
- the only names are `<key>.json` and `<key>.visit-<n>.json`.

**Review history.** The [Stage 9 report](c2a4-stage9/implementation_readiness_report.md) records every finding and its resolution.
- **Revision 1 (`d3c51bf6`).** Both reviewers held it:
  - readiness found 1 Blocker, 4 Majors and 5 Nits;
  - codebase found 1 Blocker, 6 Majors and 10 Nits.

  The shared Blocker: notes of other jobs were dropped before the join.
- **Revision 2 (`9f85ef3d`).** The bounded re-audit held it with 1 Blocker and 3 Majors:
  - the hard-link classification depended on listing order;
  - the injection test was nondeterministic;
  - the helper could not build notes for unregistered request ids;
  - no test distinguished the refused-before-sending rows.
- **Revision 3 (`388c37c4`).** It resolves all of these and proceeds under the bounded rule.

**Implementation.**
- Commit `323769ba` adds `observe_job_notes` and its 31 tests in `native_experiment_accounting.py` and `test_native_experiment_accounting.py`.
- The tests cover:
  - every outcome, including registered pre-refusal, `REQUEST_REFUSAL` and capture-refusal rows;
  - ignored non-note files and other-job listing;
  - 23 INVALID cases;
  - BOUND at entries, bytes and deadline, with acceptance at the exact bounds;
  - 4 INCOMPLETE cases;
  - input errors.
- Commit `cc08d067` resolves the source review.

**Independent review.** A fresh Goldfish source review held `323769ba` with 2 Majors:
- the §6 re-listing had no deadline check per directory;
- the INVALID cases started from an ABSENT baseline instead of a NOTED one.

Both are fixed in `cc08d067`, which the same reviewer [accepted](c2a4-stage9/source_review_report.md) with no new defect.

**Qualification.** The run used CPU cores 20–23, an empty `CUDA_VISIBLE_DEVICES`, and no model calls. The exact run on `cc08d06768538c485a7f0c99c1f70044ee016cb8`:
- the 8-file command passed 796/796 tests in 1370.0 s, with zero failures, errors or skips;
- the signed grouped experiment case took 981.5 s;
- JUnit `remote-c2a4--cc08d067-20261218T205635Z.xml`, SHA-256 `23460d16887215d4ef50921e4448bae41e40c000062aee83743e2acae0bff124`;
- `validate_design` passed 15/15, and SDD-1 passed 14 requirements.

**Not established.** This qualifies only deterministic, model-free, per-job note outcomes within the scoped contract. It does not establish:
- the arm aggregation, including verification of other-job notes and the typed-refusal cross-check;
- historical signed authority;
- oracle or timing accounting;
- the native handoff;
- model-bearing CPU generation;
- EXP-001 efficacy.

## C2a.5a sealed historical authority at native binding

**Scope.** For an experimental job, `bind_native` now calls `native_experiment_authority.seal_job`. The call happens after every at-use check and before the only `PRODUCT_NATIVE_SUBMIT_INTENT` save. The frozen [C2a.5a contract revision 3](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md) records the design.

`seal_job` proceeds in four steps:
1. It reads the live AFO and Line policies, the grants G1–G4 with their signatures, both allowed-signers files and any `revoked.txt`, once each.
2. It writes these bytes to a private staging directory.
3. It re-verifies every rule using only the staged copies, at the captured instant. The rules cover control, manifest, each role trial and the Line grant, each with its runbook, scope, deadline and permit checks.
4. It publishes the copies at mode 0400 under `<manifest sha>-authority/<job id>/`. The immutable `authority.json` receipt is written last.

Two outcomes are refusals:
- A replay with changed authority is refused as `NATIVE_EXPERIMENT_AUTHORITY_CHANGED`.
- Any failed rule is refused as `NATIVE_EXPERIMENT_AUTHORITY_UNSEALED`, with an exact detail code. The staging directory is removed and nothing is published.

The function makes no database, network or model call.

**Defect corrected.** The Line controller admits an order with the *Line* policy SHA and the Line grant id. C2a.2 compared the order's `policy_sha256` with the arm's *AFO* policy SHA. The fixtures hid this because they admitted with the AFO SHA. C2a.2 now joins the order by the Line grant id. The grouped fixture now admits with the Line SHA. The binding of the Line policy SHA moves to the C2a.5b observer, which checks it against the sealed receipt.

**Review history.** The [Stage 9 report](c2a5a-stage9/implementation_readiness_report.md) records every finding and its resolution.
- **Revision 1 (`8d146d47`).** Both reviewers held it. The Blocker: the grouped test drives `bind_native` with an order admitted under the AFO SHA.
- **Revision 2 (`50b31dc1`).** The bounded re-audit held it with 3 Majors:
  - the receipt's `grants` type;
  - the detail codes, their order and the G3 file name;
  - an expiry test for G3 alone.
- **Revision 3 (`e9cb786d`).** It resolves these and proceeds under the bounded rule.

**Implementation.**
- Commit `2bd60aa2` contains:
  - the new `native_experiment_authority.py`;
  - the `bind_native` branch;
  - the C2a.2 order join;
  - 20 authority tests;
  - the grouped end-to-end receipt assertion;
  - an accounting regression test (Line SHA differs from the arm's but the Line grant matches: observed; another grant: INVALID).
- Commit `691d0b0a` resolves the source review.

**Independent review.** A fresh Goldfish source review held `2bd60aa2` with 1 Blocker and 2 Majors, all in the tests:
- the grouped receipt assertion used names out of scope;
- the `POLICY:afo` test did not reach the staged-copy SHA check;
- the success test did not assert every receipt value.

All of these and six Nits are resolved in `691d0b0a`, which the same reviewer [accepted](c2a5a-stage9/source_review_report.md) with no new defect.

**Qualification.** The run used CPU cores 20–23, an empty `CUDA_VISIBLE_DEVICES`, and no model calls. The exact run on `691d0b0af3b17e9ba28131fc0934558f648cba6d`:
- the 10-file command passed 835/835 tests in 1969.3 s, with zero failures, errors or skips. It covers the 8 C2a files plus `test_native_experiment_authority.py` and `test_native_experiment_manifest.py`;
- the signed grouped experiment case, which seals at bind and asserts the receipt, took 1493.9 s with zero grouped skips;
- JUnit `remote-c2a5a--691d0b0a-20261218T221650Z.xml`, SHA-256 `285a1145371d641a33bc5c3e1a2c25bacf8dfef579072c77b705f546a957c065`;
- `validate_design` passed 15/15, and SDD-1 passed 14 requirements.

**Not established.** This qualifies only the deterministic, model-free seal at binding. It does not establish:
- the C2a.5b read-only historical observer;
- `sent_at` within the grant windows;
- verification of the campaign commit and of current revocation;
- arm aggregation;
- timing;
- the oracle;
- the native handoff;
- model-bearing CPU generation;
- EXP-001 efficacy.

## C2a.5b read-only historical authority observation

**Scope.** `native_experiment_authority.observe_job_authority(reader, root, job_id, *, database_id)` is a read-only function. It verifies, offline, the authority that C2a.5a sealed for one CLOSED experimental job. The frozen [C2a.5b contract revision 3](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md) records the design.

It runs these steps:
- **Projection.** It derives the C2a.2 projection itself, with the same reader, and cross-checks the job record, the order row, the ledger rows and the order columns against it.
- **Custody.** It keeps custody of the sealed directory through `_Snapshot`: 0700 directories from the root, single-link 0400 files, exact listings and a final recheck.
- **Receipt binding.** It binds the receipt to the order. This includes the Line policy SHA that C2a.2 deferred, the control, the manifest, the role trials and the five grant entries.
- **Historical verification.** It re-verifies the sealed copies with `verify_staged`, at the seal instant and at each role's first and last sends. At each instant it checks the set that send re-verified at use: G1 under the sending role's model, G2, G3 and that role's G4. Every rule involved is either time-independent or a half-open interval in time, so verifying at a role's first and last sends covers all of that role's sends.
- **Campaign.** It checks the campaign approval commit with four byte-exact `git` calls.
- **Revocation.** It classifies current revocation as `CURRENT` or `REVOKED` for publication.

Refusals are the C2a.2 codes, `INVALID`, `INCOMPLETE` and `BOUND`. A sealed allowed-signers line with a time-validity option makes the history unverifiable offline, which is INCOMPLETE.

**Review history.** The [Stage 9 report](c2a5b-stage9/implementation_readiness_report.md) records every finding and its resolution.
- **Revision 1 (`112ee48f`).** Both reviewers held it, with 3 Blockers between them:
  - the UNBOUND outcome was unreachable;
  - the read-only test conflicted with the required subprocesses;
  - the fixture could not be built.
- **Revision 2 (`35392a54`).** The bounded re-audit held it. The main finding: each send re-checks only its own role's G4.
- **Revision 3 (`4e51bbc1`).** It resolves all of these and proceeds under the bounded rule.

**Implementation.**
- Commit `e5d45096` adds `_inputs` (extracted from `_collect`, behaviour unchanged), the `roles` keyword on `verify_staged`, the observer, 30 tests, and the test-only `build_job`/`_request(sent_at=…)` refactor.
- Commits `38ff7c2c` and `a6dbae10` resolve the source review.

**Independent review.** A fresh Goldfish source review [accepted](c2a5b-stage9/source_review_report.md) `e5d45096` with 9 Nits. Six are fixed in `38ff7c2c`, including:
- a new test of G1 under the sending role's model;
- independence from the fixture clock;
- the tie rule.

A re-review held `38ff7c2c` because the new tie test passed on the old code. `a6dbae10` makes it discriminating: it was verified to fail against the `e5d45096` module. The reviewer accepted `a6dbae10` with no open finding.

**Qualification.** The run used CPU cores 20–23, an empty `CUDA_VISIBLE_DEVICES`, and no model calls. The exact run on `a6dbae10bc703a176f907f81ff8e80ed17cdb815`:
- the 11-file command passed 867/867 tests in 1840.6 s, with zero failures, errors or skips. It covers the C2a.5a file set plus `test_native_experiment_job_authority.py` (32 tests);
- the signed grouped experiment case took 1093.0 s, with zero grouped skips;
- JUnit `remote-c2a5b--a6dbae10-20261219T000431Z.xml`, SHA-256 `5df5754f06ad7a9765833c21bb66a4a1f97eb52f077bb2e88a1362e79472eae9`;
- `validate_design` passed 15/15, and SDD-1 passed 14 requirements.

**Not established.** This qualifies only the deterministic, model-free, per-job historical authority observation. It does not establish:
- arm aggregation over jobs, including jobs refused before submission, other-job notes and the typed-refusal cross-check;
- timing;
- the oracle;
- the native handoff;
- arm evidence publication;
- model-bearing CPU generation;
- EXP-001 efficacy.

## C2a.6 read-only arm request accounting aggregation

**Scope.** `native_experiment_accounting.observe_arm_requests(reader, root, manifest_ref, work_order, *, database_id)` is read-only. It aggregates one experimental arm's request accounting across every registered product job of the arm's order, including jobs refused before native submission. The [frozen C2a.6 contract revision 3](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/native-experiment-accounting.md) gives the full algorithm.

**Design:**
- **Jobs that never started** are proven from the existing settlement evidence: the `LOCAL_LAUNCH_NOT_STARTED` proof, quiescence, a released lease, no request evidence, and an empty evidence directory.
- **The binding owner** is the only job observed through C2a.5b, C2a.2 and C2a.4; each order has a single immutable durable binding.
- **Note refusals** are cross-checked against the request rows (X0–X5).
- **Counting.** Each request is counted once. Per-role totals keep measured, unknown and charged usage separate.
- **Outcome.** ELIGIBLE, INCOMPLETE or INVALID, with typed reasons at arm and job level.
- **Quality-first policy choices:**
  - recovery attempts, never-dispatched settlements and non-product executions keep an arm INCOMPLETE;
  - foreign requests, foreign executions and a foreign binding make it INVALID.

**Review history.** The [Stage 9 report](c2a6-stage9/implementation_readiness_report.md) records each revision:
- revision 1 (`d956e611`): both reviewers held it, with 9 Majors;
- revision 2 (`ba5093e4`): the bounded re-audit held it, with 4 Majors;
- revision 3 (`7e83c391`): resolves all of them and proceeds under the bounded rule.

**Implementation.**
- `3f6c1dda` adds the slice, with two behaviour-preserving refactors of frozen C2a.2 code (`_liveness`, `check_binding`/`BINDING_FIELDS`).
- `9b2dda52` closes the coverage gaps the [source review](c2a6-stage9/source_review_report.md) found, which accepted both commits.
- The implementer's mutation check disabled 33 individual checks one at a time, and every one was caught by its test.

**Qualification.** The run used CPU cores 20–23, an empty `CUDA_VISIBLE_DEVICES`, and no model calls. The exact run on `9b2dda5280cd19a147442cabb77c029c59325f7f`:
- the 12-file command passed 973/973 tests in 3140.0 s, with zero failures, errors or skips. It covers the C2a.5b file set plus `test_native_experiment_arm_requests.py` (106 tests);
- the signed grouped experiment case took 1230.2 s;
- JUnit `remote-c2a6--9b2dda52-20261219T033517Z.xml`, SHA-256 `4fc630395cc0440a2a83e31070a5b369150afa1c15a864091d489ac71d06190e`;
- `validate_design` passed 15/15, and SDD-1 passed 14 requirements.

**Not established.** This slice does not establish:
- the oracle, timing and native handoff;
- arm evidence publication and retention;
- the once-per-arm source proof;
- the comparison and the runner;
- accounting for non-product jobs;
- model-bearing CPU generation;
- EXP-001 efficacy.

The mission wrapper charge/reservation test discrimination is carried to the next slice.
