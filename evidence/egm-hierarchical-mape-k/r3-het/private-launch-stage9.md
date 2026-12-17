# EGM Stage 9 evidence for authenticated private SWE.3 launch

## Independent initial review

Three fresh contexts used the installed Google EGM 0.2.0 Codebase Details, Implementation Readiness and Style personas. The implementation plan at `ee74771649239141f99852ec2ed12267f2d60c46` had SHA-256 `1780d6181443dc324d66d186ea160783203b021f0ab3588453e943c8c65db804`. The technical reviews used combined source `8ab4b8fcca1240502a0f6247d2aded12cd80c84d`. Both technical reviewers held the implementation. Style reported five Major findings and one Nit on the accuracy of existing capability claims and the specificity of implementation and qualification steps.

| Consolidated finding | Disposition in the revised plan |
| --- | --- |
| Blocker. Ordinary runtime regenerates launch input. The private prepared-order launch must join the approved envelope, scheduler lease, outbox, mission, product binding and exact native workspace. | Use the existing dispatcher callback and a hash-verified custom manifest loader. Keep the product launch phase held until its adapter and signed scope are resolved. [Dispatch](../../../factory/python/forge_factory/afo/dispatch.py) · [Queue](../../../factory/python/forge_factory/afo/queue.py) |
| Blocker. Immediate adoption, lost ACK, execution reconciliation and early gateway fallback use different native joins. Same labels cannot establish Fabro process or database identity. | Require a single verified observation of the original process, listener, database, authenticated API, canonical workspace, identity labels and graph bytes. Phase A implements read-only identity and does not change the existing consumers. [Client](../../../factory/python/forge_factory/fabro/client.py) · [Execution lifecycle](../../../factory/python/forge_factory/afo/execution_lifecycle.py) · [Product job](../../../factory/python/forge_factory/afo/product_job.py) |
| Blocker. The existing launch helper can reuse a cached ID before its operations fence. Product and preflight grants name different request identities and omitted scope fields are possible. | Specify the distinct signed scopes, protected manifests, and single original operations lock. Uncertain effects stay under original reconciliation; a cache entry alone cannot authorize adoption. [Work-order launcher](../../../factory/python/forge_factory/workorder.py) · [Scope verifier](../../../factory/python/forge_factory/afo/authz.py) |
| Blocker. The existing reader generation and eligible worker receipt do not authenticate the Fabro stage. Local publication has an intentional nonblocking lock exception and can require a second cleanup attempt. | Keep lifecycle and publication authority separate. Preserve the existing lock order and require an adopted job and current matched stage before authenticated attachment. Explicit cleanup must read back both files independently of worker settlement. [Progress](../../../factory/python/forge_factory/lrtx/swe3_preflight_progress.py) |
| Blocker. Grouped role capture and provider controls remain unqualified. A synthetic marker at the Fabro interface cannot establish product launch or Inspector equivalence. | Separate the disposable Fabro observation, signed product intake smoke, existing deterministic Inspector packet equivalence and later authenticated native projection. [Grouped role source](../../../factory/python/forge_factory/afo/line_product_context.py) · [Managed selection evidence](worker-selection-stage9.md) |
| Major. Acceptance criteria and rollback lacked the exact uncertainty, expiry, custody and independent evidence boundaries. | Record the original command and lease for late or missing acknowledgment, verify terminal and provider closure separately from detach, and retain published evidence and approved artifacts. [Revised plan](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-native-launch.md) |

## Disposable Fabro observation

The probe ran the installed Fabro `0.362.0-nightly.0` in two temporary directories, using separate loopback listeners, processes, generated credentials and open `db/fabro.sqlite3` files. It used the existing Forge-C `FabroClient` for authenticated detail, event and complete-inventory observations. Both received the same workflow package and identical labels. The canonical `source_directory` matched each server's own fixture workspace. A credential from the peer returned HTTP 401. Looking up the peer's run using valid local credentials returned HTTP 404. The authenticated run graph source matched the submitted graph bytes. The ordinary run `workflow` response was a summary rather than a receipt for the registered version or TOML.

The first marker ran one local script and reached `succeeded`. The peer stayed `submitted`. Fabro reported `marker@1` and both `command.started` and `command.completed`. The script's parent lineage included only its original Fabro server among the two known servers. Its inspected environment contained no `FABRO_RUN_ID`, `FABRO_NODE_ID` or `FABRO_STAGE_ID`. The probe registered zero connections at the denied local provider socket and zero tokens in the native run. Both temporary servers exited after the probe.

| Evidence identity | SHA-256 |
| --- | --- |
| Fabro binary | `e9d7b28207d2bb51f4764e7231f08bfe5a5ccc166d335f6bec786b3fed37581a` |
| Reproduction script | `5221b3f6306db4263836203e86d68d91b2d99dc770d0580426503b0abef649f3` |
| Private result JSON | `f6ec785b45138fab5481a90f156485e6e1e131efe615a4e1caa787e6ba5d0875` |

A fresh-context Goldfish independently repeated the disposable probe with the exact source, Fabro binary and reproduction script. It reproduced distinct processes, listeners and SQLite inodes, HTTP 401 and 404 for the two controls, complete matched inventories, and one successful marker with zero provider connections and tokens. Independent result SHA-256 `6d8fb2391a9d44c2d3a00756e900ec47bcf5eb31127a66e2d118a2076e9b4581`.

The combined source baseline ran the Fabro inventory, runconfig and CLI compatibility suites alongside AFO reconciliation, CRE effect journal and kernel provider-process regressions. It passed 147 tests. One live Fabro capability test was skipped because its existing live flag was disabled. The disposable observer probe above covers its own explicit endpoints. Baseline JUnit SHA-256 `d722c50969ec2be2111f631d3a60400aa7b717519e75b2eeed13fa06c12e7971`.

From the exact combined checkout, use its existing Python environment and run the [probe script](probe-private-fabro-identity.py) with a new private evidence file.

```bash
PYTHONPATH=factory/python python3 "$FORGE_REVIEW_WORKTREE/evidence/egm-hierarchical-mape-k/r3-het/probe-private-fabro-identity.py" \
  --binary "$PINNED_FABRO_BINARY" --evidence "$PRIVATE_EVIDENCE_FILE"
```

Scope covered by this run is public authenticated Fabro observation, private runtime custody and a synthetic script stage. AFO product admission and the real SWE.3 graph were outside the probe. HM-T09c remains open.

## Bounded technical re-audit and resolution

The two fresh technical reviewers assessed `128d9341813ad77a3ce83172fc378e45a740d1ff` against combined source `8ab4b8fcca1240502a0f6247d2aded12cd80c84d`. They found the read-only Phase A independently testable and held it pending explicit executable and SQLite file custody and final observation semantics. The Codebase Details reviewer also held unbounded direct response reads. Both confirmed that scope A leaves AFO admission, authoritative adoption and stage publication under the held B and C phases.

The resolution requires the original live child handle at capture, matching and hashing the actual `/proc/<pid>/exe` descriptor and no-follow descriptor-relative opens for intermediate SQLite directories. It establishes a six-second deadline, raw byte limits for HTTP bodies and a one-second final two-pass inventory freshness check after the detail, graph and kernel reads. It also specifies malformed label refusal before filtering, the four exact label bindings, optional returned-ID behavior, and use of the current lifecycle from detail when immutable fields match. These controls are required in the implementation tests, including the actual GET-only observer against the disposable Fabro fixture. [Resolved observer contract](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-native-launch.md#a--verify-the-private-fabro-observation)

## Phase A implementation verification

The initial source `912e8bbf92bdb93a6b01490247795fdaa17ac0b7` passed 25 independent cases. Additional Goldfish controls found four failures outside that suite. Duplicate inventory keys could hide invalid labels. An overflowing numeric literal and an invalid workspace path escaped as raw errors. A delay in the last namespace read could pass stale inventory and the total deadline. Initial independent JUnit SHA-256 `f9ca579c50c2ec97c27ae87a389ce191d767b9e4ce2c54e8288a00eff1526a04`.

The correction at `5d0c2eb7d3ba3935c642bef7ba8236c700e9c5c6` enables unique-key UTF-8 decoding in private inventory, returns scoped refusal for malformed data, validates the workspace through no-follow descriptors before HTTP, and checks both freshness and remaining deadline after the final namespace observation. The independent re-run passed all 29 cases, including two disposable Fabro tests with zero skips. Controlled clock cases verified refusal at both thresholds independently. JUnit SHA-256 `78b4d1e9029728638569b5e3df5d2bd598e4696f3b1be265aa38fd7c19589c5a`.

| Scope | Result |
| --- | --- |
| PR #59 regression at `5d0c2eb7` | 176 passed. The preexisting live capability test was skipped because its live flag was disabled. The two private observer Fabro cases ran. JUnit SHA-256 `f4de8bd310cb4e979e757793a03178b80dd48e1c19745d1d6b69ac01fb473b35`. |
| Combined PR #59 and #60 source `53a581206b0f23c007aa370d87e8231937c7afab` | 32 passed with zero skips. These cover the observer and the existing managed-reader private settlement, package-only publication and post-validation authority checks. JUnit SHA-256 `677af99996244bb302c63ba70934b24d25ef8ecd6666378976d3dc842b92aab2`. |
| Static and Spec-Driven Development checks | 15 static design checks and all 14 requirement trace links passed. |

Phase A is complete for read-only observation. The new verifier is not wired into AFO dispatch, adoption or cancellation. Authenticated prepared-order launch and stage attachment remain held under Phases B and C. Native CPU inference and EXP-001 remain under their existing qualification and approval gates.

## CLI and AFO lost-acknowledgment rehearsal

The two probes ran on the combined baseline `53a581206b0f23c007aa370d87e8231937c7afab` using the pinned `0.362.0-nightly.0` binary and two disposable authenticated Fabro processes. The [CLI probe](probe-private-fabro-cli.py) gave the CLI an explicit original target and an auth configuration with a different default server. Fabro executed two stage-start hooks from the supplied TOML. The observer discovered the canonical workspace and exact graph without an ID from CLI stdout. Only the original instance recorded a run. It succeeded with zero connections to the denied provider and zero model tokens.

The [AFO and CRE probe](probe-private-afo-lost-ack.py) used a fixture-signed `PILOT` launch scope, the real AFO queue, a finite mission, existing outbox dispatch, product job installation and the private CLI from the first probe. The controller exited after CLI acceptance and before returning an acknowledgment. A reopened AFO store still showed `IN_FLIGHT` and `DISPATCH_PENDING`. An injected unreachable view moved the command to `UNKNOWN` while retaining the lease. The CRE `NON_REPLAYABLE` launch entry was `PENDING` and decided `REQUIRES_OFFLINE_ATTENTION` for replay. The authenticated observer found one exact run on the original instance. Passing only its verified identity to the existing reconciliation adapter moved the AFO command to `ACKED` without a second run. After separately observing native terminal success and provider quiescence, the existing owner released the lease. The peer remained empty and the fixture had zero model tokens and denied-provider connections.

These are synthetic marker rehearsals with a fixture controller callback. The callback demonstrates the existing interface and fault window. Phase B still needs the signed prepared SWE.3 intake validator, scoped AFO integration, and authenticated re-validation on every adoption and cancellation path. The probe does not establish a prepared-product launch, live snapshot attachment or EXP-001 outcome.

| Evidence identity | SHA-256 |
| --- | --- |
| CLI probe script | `895115088bc14d8e3721d8758a95dc88c44cd4f3a1fb6a304a255107dcd798e8` |
| CLI private report | `0abeb6c8b3b2736ef148293db22af50149966d1481f370df9fb388c1c1f2b78b` |
| AFO and CRE probe script | `a50411e134a9693889b227000b5d8935dbe90eb9cf2cf712249cd533885e6969` |
| AFO and CRE private report | `e904a4263cb1ebb5c842991d83915bacb8fc847e389ef5240e8d78714c1fdb62` |

Use the installed binary and exact combined checkout from the observer tests. Run each probe with an unused private evidence path.

```bash
PYTHONPATH=factory/python python3 "$FORGE_REVIEW_WORKTREE/evidence/egm-hierarchical-mape-k/r3-het/probe-private-fabro-cli.py" \
  --binary "$PINNED_FABRO_BINARY" --evidence "$PRIVATE_CLI_EVIDENCE_FILE"
PYTHONPATH=factory/python python3 "$FORGE_REVIEW_WORKTREE/evidence/egm-hierarchical-mape-k/r3-het/probe-private-afo-lost-ack.py" \
  --binary "$PINNED_FABRO_BINARY" --evidence "$PRIVATE_AFO_EVIDENCE_FILE"
```

## Native preparation rehearsal

Using combined source `53a581206b0f23c007aa370d87e8231937c7afab`, the [preparation probe](probe-private-prepared-intake.py) copied the approved SWE.2 and SWE.1 inputs to a private fixture, reopened them using the existing native source verifier and prepared one HAL and one LL operation through `intake`. The accepted receipt was `559391bf0d8bbedf68166c0c7e2575835d6a7d23f8e10f2b1a22c00c9dee1ddd`. The workspace manifest attested qualification-only status and the preparation commit. Graph, TOML and hook binding each matched their ordinary generator. The graph contained only the intake node and changed when the explicit denied gateway changed. Fabro calls and connections to the denied provider were both zero.

The probe uses a tracked fixture profile, `local-rtx-v2-omniverse2-ornith-q38-mtp3`. The archived order's historical runtime profile was absent from the combined checkout. The fixture therefore verifies the approved input and fresh preparation bytes using the tracked profile and establishes no model-runtime capability. Paths, instance ports and preparation timestamps are unique per replay, so the resulting file digests bind that replay.

| Evidence identity | SHA-256 |
| --- | --- |
| Preparation probe | `4def2b2aa2a0a5fe57aa11f4f1fe72c6cf6317f8737e5d740c119884ac90c05c` |
| Private frozen-input report | `55e46b10ea9d0d8d6b7bd6132c7a55f665abcb64b5bd15ef559c617c978abcd5` |

```bash
PYTHONPATH=factory/python python3 "$FORGE_REVIEW_WORKTREE/evidence/egm-hierarchical-mape-k/r3-het/probe-private-prepared-intake.py" \
  --archive "$PRIVATE_NATIVE_DETAIL" --architecture "$APPROVED_SWE2_ARCHITECTURE" \
  --profile local-rtx-v2-omniverse2-ornith-q38-mtp3 --evidence "$PRIVATE_INTAKE_EVIDENCE_FILE"
```

The two initial Stage 9 technical reviewers held the B1 design. The [resolution report](goldfish_review_report.md) preserves their findings and how the revised validator contract addresses them. Signed validation, native AFO launch, and the model-pair trial still require separate evidence.

### Direct native intake and tool checks

The same fixture also completed the native `intake` entry point directly with `--private-preflight`. The first run with `/usr/bin:/bin` correctly blocked the defensive C check because it could not resolve the installed `clang` command. The rerun pinned the path to `/usr/local/bin:/usr/bin:/bin` and supplied the archived PlantUML JAR. Both role probes passed defensive C and PlantUML validation. The sealed stage receipt matched the prepared order and the accepted SWE.2 receipt, and both status files recorded `STAGE_COMPLETE` for intake. There was no handoff, Fabro submission or provider connection. This is native stage and toolchain evidence ahead of the signed dispatch integration.

| Evidence identity | SHA-256 |
| --- | --- |
| Extended preparation probe | `d01f9a88b7d75df2024d94641baa7f442b824ece0d993886fe63868345ec08ba` |
| Direct intake report | `e2e7852e6d841fd2c4881d9a4dbd0c557135dcce3beaf9e18c2cd30659f1f3d6` |
| Native intake stage receipt | `8e49718d47cb8ee27cb5b6e6e8576acc86f53b2b88d162c6aec2972405afeca5` |
| PlantUML JAR | `796e464ece7c2d4ea1d6b75b26603f703bd1032c6e728940d3131963db76441d` |
| Clang executable | `42bbcce53e9906fcd764a77acab9b693e8c495dbccb5491048d6625ac53f7f30` |

Add `--tool-path "$PRIVATE_TOOL_PATH" --plantuml "$PINNED_PLANTUML_JAR"` to the preparation probe to reproduce the direct stage run. The two native probes then use the installed Java and Clang found on that explicit path. Use a new private report filename for each invocation.

### Signed manifest contract

The [new Draft 2020-12 schema](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-prepared-launch.schema.json) covers the exact native, worker and Fabro identity records and no-inference intake purpose. Its contract tests passed all 24 cases, including all five prepared file hashes, the no-digest-cycle request shape, and reconstruction of the existing AFO envelope and order ID. The schema alone checks document shape. The planned descriptor and signature verifier is still open. Contract JUnit SHA-256 `577c57930d4006c8fcd2b375c6387ddbb6a58f6d6a5f51ec05f99b22be7193ac`.

The schema, AFO policy and queue regression ran 47 cases with 46 passing. The one failure was the existing shipped-policy test, which expects `PILOT` based on a signature file's existence even after that grant expires. The unchanged combined baseline reproduced the same failure. A separate read-only clock check confirmed the current policy permits the unmodified grant within its signed period and reports `AUTH_NOT_CURRENT` at expiry and now. No policy or grant was changed. Broader JUnit SHA-256 `d6cb682afd40991fe63dd12a1297c1dac6f9836f85ebbcfef13394e198289775`.
