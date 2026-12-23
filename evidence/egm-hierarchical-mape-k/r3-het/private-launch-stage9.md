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

At combined revision `53a58120`, these synthetic marker rehearsals used a fixture controller callback. The callback demonstrates the existing interface and fault window. Phase B still needs the signed prepared SWE.3 intake validator, scoped AFO integration, and authenticated re-validation on every adoption and cancellation path. The probe does not establish a prepared-product launch, live snapshot attachment or EXP-001 outcome.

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

The initial Stage 9 technical reviewers held the B1 design before verifier implementation. The [resolution report](goldfish_review_report.md) preserves their findings and how the revised validator contract addresses them. This preparation review covered fixture inputs. The later B1 and sealed intake sections record subsequent evidence.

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

The [new Draft 2020-12 schema](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-prepared-launch.schema.json) covers the exact native, worker and Fabro identity records and no-inference intake purpose. Its contract tests passed all 24 cases, including all five prepared file hashes, the no-digest-cycle request shape, and reconstruction of the existing AFO envelope and order ID. The schema alone checks document shape. The subsequent B1 section records descriptor and signature verification separately. Contract JUnit SHA-256 `577c57930d4006c8fcd2b375c6387ddbb6a58f6d6a5f51ec05f99b22be7193ac`.

The schema, AFO policy and queue regression ran 47 cases with 46 passing. The one failure was the existing shipped-policy test, which expects `PILOT` based on a signature file's existence even after that grant expires. The unchanged combined baseline reproduced the same failure. A separate read-only clock check confirmed the current policy permits the unmodified grant within its signed period and reports `AUTH_NOT_CURRENT` at expiry and now. No policy or grant was changed. Broader JUnit SHA-256 `d6cb682afd40991fe63dd12a1297c1dac6f9836f85ebbcfef13394e198289775`.

## Phase B1 read-only verifier

PR #59 source `f02eae0d7cb4201edd8a872e135b99feb5bd376f` implements `validate_prepared_launch` with the existing AFO envelope, signed policy and operations fence. The approved input and generated program checks use the existing SWE.3 source reader, producer field list, graph and TOML renderers. The verification target combined both draft substrates at `c0a867171ea2cc16471511aa8e9c6ee3d75adc66` on top of `53a581206b0f23c007aa370d87e8231937c7afab`.

The fixture used the accepted SWE.2 and SWE.1 archive, an isolated OpenSSH key and operations record, and local executable and SQLite file identities. A successful result matched the ordinary read-only AFO intake order ID. The checkout index and the private tree had identical bytes and mtimes before and after the read. The fixture reserves local ports without listening and intercepts Python outbound connection calls. It does not create an AFO order row, a managed worker invocation or a Fabro run. It verifies database custody at the file boundary without treating the fixture as a live server.

The first independent code review held source `08512997` for tool and interpreter ordering, malformed nested input, refusal attribution and missing race tests. The bounded recheck held `68e8a0bf` on the remaining path alias, running-interpreter identity, malformed accepted-source reader and lock/storage attribution cases. The correction pins the canonical root-owned command path and checks the interpreter against the running process image before Git or OpenSSH, scopes failures at those boundaries and translates malformed archive shapes. It also checks the product grant's lower time bound at the final fence. The final suite exercises re-signed worker path and descriptor inconsistencies, late worker changes, taken and missing operations locks, clock rollback and the actual same-commit checkout safety cases.

Initial fixture runs on this workstation filled default disk scratch and falsely attributed unrelated inbound traffic on disposable listeners to the verifier. On the earlier `68e8a0bf` pin, the revised fixture and independent process-tree trace passed 63 tests and recorded zero IPv4 or IPv6 connection calls. The final fixture deletes its copied inputs and fixture-only signing key after each case. Use explicit external scratch and a canonical tool path for a reproducible clean run.

```bash
export TMPDIR="$PRIVATE_TEST_SCRATCH/temporary"
mkdir -p "$TMPDIR"
env -u GIT_PAGER -u SSH_AUTH_SOCK \
  PATH=/usr/local/bin:/usr/bin GIT_OPTIONAL_LOCKS=0 \
  PYTHONPATH="$PWD/factory/python" FORGE_HET_NATIVE_REVIEW_ARCHITECTURE="$APPROVED_SWE2_ARCHITECTURE" \
  "$FACTORY_PYTHON" -B -X "pycache_prefix=$PRIVATE_TEST_SCRATCH/empty-bytecode" -m pytest -q -o addopts= \
  --basetemp "$PRIVATE_TEST_SCRATCH/pytest" factory/python/tests/test_afo_private_prepared_launch.py \
  --junitxml="$PRIVATE_TEST_SCRATCH/prepared-intake.xml"
```

Both the parent and a fresh-context Goldfish ran the final suite on `c0a86717`. Each passed all 69 cases, including 43 using the native archive, with zero failures or skips. The independent process-tree trace recorded zero IPv4 or IPv6 connection attempts.

| Evidence identity | SHA-256 |
| --- | --- |
| Parent JUnit | `ba517d9ec80669244d63dd195e132f94cc0609369a53dfa813a1ad496ac24e94` |
| Independent JUnit | `7806fd84839695bcf65d53b87f85f5ebf2af849f9ed45b904471a5a722fbb794` |
| Independent process-tree connection trace | `8294c8197bff1745c93a19bd3f2df3b107ce7b35b34d1be2b6b28b375041ebca` |

The separate regression covered policy, queue, disposable Fabro observation and the existing managed preflight selection. All 81 selected cases passed on their final observed attempt. Eight cases initially stopped at the existing managed-worker memory reserve, then passed in smaller reruns on the same source with the same guard. A private scratch data root on a separately mounted local volume let the original durability check run. The previously reproduced expired shipped-grant assertion was deselected from this regression.

| Regression evidence | JUnit SHA-256 |
| --- | --- |
| Main run on private mounted storage | `e292346d0c8e63e2a532d90706ab7a0d4a2959f28b860ee8fadf445a5a53ce48` |
| Managed selection retry, eight cases | `408b86b537eb63dbcf64b3471815063bc59ac0ed129c866ee99781fa5a3d3b1b` |
| Managed selection retry, two cases | `989218d78ff6aa60f9ec8a83439b4919bf86f678145b384f6acc291460de110f` |
| Final single case | `d9ee6a549ccc10e447c99c7de4f579409a4fb953e9e23d043773a600fc870970` |

B1 is qualified for read-only native intake. The remaining HM-T09c scope is the authenticated dispatch, adoption and live advisory attachment.

### B2 integration dependency

The existing dispatcher accepts `commands`, a `manifest_loader` and `name_for`. Its loader runs before the outbox claim and permanently quarantines the command on a refusal. B2 must leave an operations-lock collision pending through the existing owner's defer path and repeat validation at the irreversible-send boundary under the original lock. The worker's current `_authorized` helper acquires that same operations lock. B2 must reuse its verification under the original fence without recursively locking or enrolling a worker. Generic `product_job.from_native` and `Executions.reconcile` can both adopt based on native nonce observations, so the exact-instance check must guard both paths as well as dispatch and cancellation. This review assessed the pre-adapter source at `c0a86717`. The later sealed rehearsal below verifies the native intake fixture. Authenticated operational dispatch, model placement and EXP-001 remain separate acceptance items. [Dispatcher](../../../factory/python/forge_factory/afo/dispatch.py) · [Product-job adoption](../../../factory/python/forge_factory/afo/product_job.py) · [Runtime reconciliation](../../../factory/python/forge_factory/afo/execution_lifecycle.py)

## Sealed native AFO/Fabro rehearsal

The [new rehearsal](probe-private-native-fabro-handoff.py) ran on combined source `c0a867171ea2cc16471511aa8e9c6ee3d75adc66` with Fabro `0.362.0-nightly.0` from `a192bce`. It used the real accepted SWE.2 and SWE.1 input copies, an intake-only SWE.3 pilot, a fixture-signed product envelope and the qualified B1 check with the original captured Fabro process. The fixture used the existing AFO scheduler, finite mission ledger and product binding with an external controller callback. The callback exited just after the CLI accepted the exact prepared TOML. Both real policy hook processes and one real native intake stage executed. Its receipt was `8e49718d47cb8ee27cb5b6e6e8576acc86f53b2b88d162c6aec2972405afeca5`, equal to the direct intake rehearsal.

When the original view was unavailable, AFO retained the lease and the CRE `NON_REPLAYABLE` decision forbade another dispatch. Authenticated observation identified a single original run through the exact nonce, job, attempt, source workspace and graph. The original command became `ACKED` and the lease was released after the verified terminal and quiescence. The peer stayed empty. All five prepared-file hashes matched before and after the launch. The stage recorded zero tokens and the trace recorded zero attempts to the denied inference provider.

The initial traced run also recorded outbound HTTPS connection attempts. Turning off telemetry in the disposable Fabro CLI and server still left one attempt. In the final replay an unprivileged Linux Landlock ABI 4 rule allowed TCP connections only to the two disposable Fabro ports. The process trace recorded 52 permitted loopback connects, and the sole nonlocal TCP attempt was a Fabro `__send_analytics` subprocess connecting to port 443. The kernel refused it with `EACCES`. The Landlock rule is destination-port based. The trace establishes what the fixture did. B2 retains a separately verified loopback-only network boundary for the completed launch adapter. The external request body was outside this evidence. [Pinned Fabro telemetry switch](https://raw.githubusercontent.com/fabro-sh/fabro/a192bce/lib/foundation/fabro-telemetry/src/lib.rs) · [Linux Landlock TCP rules](https://docs.kernel.org/userspace-api/landlock.html#network-flags)

| Evidence identity | SHA-256 |
| --- | --- |
| Native handoff script | `038e3a1cdd369d9e0ad79b1936738d4ff0ad6d8784ce6c81cf4bdae2b6af5e34` |
| Private Fabro process helper | `377e7047dae8d3f5920cd842757fb02987fa9e589ecbea3e53105c896a087bd8` |
| Private CLI helper | `d02275f65936cf16b3ddf005f056a3d8a18825a336e395fc0aefc9e003595ea6` |
| Initial fixture result | `f8456a3b5338e0d6cfda50b57fa5b9bf4fcb11fcfd0e4c296f24e024679c0fa2` |
| Telemetry-off control trace | `5533e7aab4fd096c855332b06368a6a902fad41cb02c2f76c696f7931f567c2c` |
| TCP-restricted result | `a7c92b5945eadc40700905fe9b917a87181064cf349d77c782abc47331805f0b` |
| TCP-restricted process trace | `fd07c7ddf875948faa47b9c2e48bd78f1ab6c24b5ddcbfae4f234a3d71d64078` |

From the pinned combined source, run with the existing isolated Python environment and x86-64 Linux Landlock network support. Use a new external evidence filename and keep the raw process trace private.

```bash
env -u GIT_PAGER PATH=/usr/local/bin:/usr/bin GIT_OPTIONAL_LOCKS=0 PYTHONPATH="$PWD/factory/python" \
  strace -f -e trace=connect,execve,clone,clone3 -o "$PRIVATE_PROCESS_TRACE" \
  "$FACTORY_PYTHON" -B -X "pycache_prefix=$PRIVATE_TEST_SCRATCH/empty-bytecode" \
  "$FORGE_REVIEW_WORKTREE/evidence/egm-hierarchical-mape-k/r3-het/probe-private-native-fabro-handoff.py" \
  --binary "$PINNED_FABRO_BINARY" --archive "$PRIVATE_NATIVE_DETAIL" \
  --architecture "$APPROVED_SWE2_ARCHITECTURE" --plantuml "$PINNED_PLANTUML_JAR" --evidence "$PRIVATE_NATIVE_RESULT"
```

This rehearsal verifies intake transport, native execution and recovery on disposable fixture credentials. Enrolled worker authority, alternate adoption consumers, AFO cancellation and operational B2 deployment are still open. Those are acceptance tests in the [file-level B2 plan](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-private-dispatch.md).


## Targeted Fabro cancellation transport

The [cancellation probe](probe-private-fabro-cancel-lifecycle.py) ran with the qualified Phase A source `c0a86717` and the same pinned Fabro `0.362.0-nightly.0` executable. It ran two genuine disposable Fabro workflows on distinct instances inside a rootless loopback-only network namespace. The primary and peer were both running before the cancel. The original instance returned HTTP 202, then recorded `lifecycle.status.kind=failed` and `reason=cancelled`. The authenticated Phase A observer read the same original run as `failed`. The peer completed successfully and the primary used zero model tokens. The verified response informs B2's terminal mapping. Its AFO STOP, revocation, provider quiescence and lease settlement cases remain unqualified.

| Evidence | SHA-256 |
| --- | --- |
| Cancellation probe | `63ab7f5a0d200eddd035959394548af03c531eb5da53e2227299bfe412842b01` |
| Cancellation result JSON | `1ed252a57934b081b80d85de7880e63d7adb8699d47de1db55d251910ea138c1` |
| Loopback-only Phase A regression JUnit | `7e31f0670e970f3b4dc5ca3aac94b1c678b772a7c503d4b46125a7c15437c14d` |

From the combined worktree, use the same pinned Fabro binary and isolated Python environment as above. Write evidence to a fresh absolute filename outside the checkout.

```bash
PYTHONPATH="$PWD/factory/python" unshare --user --map-root-user --net -- \
  sh -c 'ip link set lo up && exec "$@"' sh "$FACTORY_PYTHON" -B \
  "$FORGE_REVIEW_WORKTREE/evidence/egm-hierarchical-mape-k/r3-het/probe-private-fabro-cancel-lifecycle.py" \
  --binary "$PINNED_FABRO_BINARY" --evidence "$PRIVATE_CANCEL_RESULT"
```

All 29 Phase A cases passed in the same rootless network setup. The rootless user mapping represented existing root-owned tools as UID 65534, which the B1 ownership checks reject. A disposable OCI network-none control preserved regular operator UID 1000 and had loopback only. Its full intake trial reached Fabro with `workflow_error` and did not verify successful B1-to-Fabro operation in that venue. The follow-up below repeats native intake in a corrected OCI venue without changing the existing ownership requirements.

## Ownership-preserving loopback venue

The [venue probe](probe-private-native-fabro-venue.py) ran the same sealed handoff fixture on combined revision `c0a867171ea2cc16471511aa8e9c6ee3d75adc66` in the locally installed Ubuntu OCI image `sha256:c847a562cd51fccc7a4a756c7afe6fba01e5249a7c8d611e7501137f4bcbb7bd`. The corrected read-only container included host JDK configuration, font configuration and Java trust files alongside the pinned tools. It preserved operator UID 1000 and the Git executable's host UID 0, with zero effective capabilities and no privilege gain. Its only interface was loopback. Nonlocal IPv4 and IPv6 TCP controls both received `ENETUNREACH` before Fabro started.

Two repeats with the same archived pilot produced intake evidence digest `506e6fdad11087cd59d6afcea858dcd93a565466d2f688fcf3c1a9aab6addccf` and input receipt `559391bf0d8bbedf68166c0c7e2575835d6a7d23f8e10f2b1a22c00c9dee1ddd`. Each had one original run, zero peer runs and zero model tokens. The lost-ack path kept the lease while Fabro was unobservable and released it after exact terminal proof. The five bound prepared files matched within each run. This OCI evidence establishes a reproducible venue for the fixture. The latest result has a different native evidence digest from the earlier host rehearsal, so the two venue reports do not establish matched artifact equivalence. The enrolled-worker launch, current CRE confirmation, scoped STOP and the live attachment remain under B2. [Re-audit disposition](private-dispatch-stage9/goldfish_review_report.md#bounded-stage-9-re-audit)

| Evidence | SHA-256 |
| --- | --- |
| Venue probe script | `33e1bb356ad569deff4361a58f0c5afebecbbe83dba754ddb2d02edd242baf75` |
| Diagnostic rehearsal | `68a34fe7c81366bec228d1bdcafa7b597de9fb87ef5f5637eef4a1acf6ae0990` |
| Repeat venue record | `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15` |
| Repeat native handoff record | `a89cf83925ddcd37d3055d0d0f9babc2436c8c39a913771332c111772e684401` |

Set the variables to the pinned runtime and private snapshot paths. The architecture input root contains the accepted SWE.2 directory and its sibling SWE.1 workspace and delivered files. The archive input is the detailed-design directory of TIM SWE.3 run 24. Use a fresh writable scratch directory with mode 0700 owned by the operator. Supply the linked worktree's common Git directory and the Python virtual environment and its interpreter base as read-only mounts at their original absolute paths.

```bash
docker run --rm --pull=never --network=none --user 1000:1000 \
  --cap-drop=ALL --security-opt=no-new-privileges --read-only --shm-size=512m \
  --tmpfs /tmp:rw,nosuid,nodev,size=128m --workdir "$COMBINED_CHECKOUT" \
  -e "PYTHONPATH=$COMBINED_CHECKOUT/factory/python" \
  -v /usr:/usr:ro -v /etc/alternatives:/etc/alternatives:ro \
  -v /etc/java-11-openjdk:/etc/java-11-openjdk:ro -v /etc/fonts:/etc/fonts:ro \
  -v /etc/ssl/certs/java:/etc/ssl/certs/java:ro \
  -v "$COMMON_GIT:$COMMON_GIT:ro" -v "$COMBINED_CHECKOUT:$COMBINED_CHECKOUT:ro" \
  -v "$REVIEW_PROBES:$REVIEW_PROBES:ro" -v "$FACTORY_VENV:$FACTORY_VENV:ro" \
  -v "$PYTHON_BASE:$PYTHON_BASE:ro" -v "$PINNED_FABRO_BINARY:$PINNED_FABRO_BINARY:ro" \
  -v "$ARCHITECTURE_INPUT_ROOT:$ARCHITECTURE_INPUT_ROOT:ro" \
  -v "$PRIVATE_NATIVE_DETAIL:$PRIVATE_NATIVE_DETAIL:ro" \
  -v "$PINNED_PLANTUML_JAR:$PINNED_PLANTUML_JAR:ro" -v "$PRIVATE_TEST_SCRATCH:/scratch:rw" \
  sha256:c847a562cd51fccc7a4a756c7afe6fba01e5249a7c8d611e7501137f4bcbb7bd \
  "$FACTORY_VENV/bin/python" -B -X pycache_prefix=/scratch/empty-bytecode \
  "$REVIEW_PROBES/probe-private-native-fabro-venue.py" --venue-evidence /scratch/venue.json \
  --binary "$PINNED_FABRO_BINARY" --archive "$PRIVATE_NATIVE_DETAIL" \
  --architecture "$APPROVED_SWE2_ARCHITECTURE" --plantuml "$PINNED_PLANTUML_JAR" \
  --evidence /scratch/result.json
```

## Active synthetic script-stage dialect discovery

For Phase C current-stage discovery, [`probe-private-fabro-stage-dialect.py`](probe-private-fabro-stage-dialect.py) executes two identical synthetic marker graphs on separate local single-run Fabro servers. The marker writes its process ID and waits for a release file. The caller captures the original server and verifies its actual native private run while the marker remains active. It samples only event metadata and property keys. Both markers complete after their respective local release files appear. An ordinary local process in the first workspace serves as an ancestry control.

At source `ed1afa8957f75fb5eb8b13d6916a88e0fca4a76d`, both servers reported Fabro `0.362.0-nightly.0`, state `running`, and an identical event dialect. Sequence 19 was `stage.started` with node `marker` and stage `marker@1`, followed by `command.started` at sequence 20. The active event stream contained no marker completion. On release the same run recorded `command.completed` at 21, `stage.completed` at 22 and `run.completed` at 27. The original server was an ancestor of its own marker, while the other instance and ordinary workspace process were excluded. Both terminal runs had all five token counters at zero, and no connection was accepted by the denied local provider listener. The fixture graph SHA-256 was `4b061b3a3ef2ca82c10d0a4d22e3f7d090fba2ffc09bd275d2fa141dbcfdd54c`. Raw metadata result SHA-256 `610b1176624a68d769ad63ee9565f929603b08f326e652931055904e489e81b4` (external report directory `forge-egm-stage-dialect.Oq8OPNAe`). The network-isolated, read-only-source image was the same pinned image as the native venue command above. The probe requires only the factory Python environment, pinned Fabro executable, network-isolated loopback and a writable private scratch path. It accepts `--binary` and `--evidence`.

A fresh independent Stage 9 source/evidence Goldfish returned PASS for this synthetic discovery, with HOLD for the authoritative Phase C join. The review verified the exact original/peer event and ancestry assertions, both zero-token terminal observations and denied-provider listener check. The observed one-page event keys contain no stage process PID. The fixture sampled ancestry before the event observation, tested an ordinary `sleep` process rather than actual Python authorization, and did not verify event freshness jointly with process identity, owner or grants. Long, gapped, malformed, retried and parallel stage streams remain unqualified. The sentinel shows no connection to its fixture listener; provider-accounting qualification remains separate. These observations identify the event dialect for a narrow authenticated-stage design. They establish no live SWE.3 attachment, product authorization, or native acceptance result.

## C0 bounded native current script-stage event projection

Three fresh EGM Stage 9 reviewers held the initial C0 plan at `af9400436` on ambiguous startup ordering and retry semantics. The second model-free marker probe at `0733dff364e9bd5714c0ddf836dd3672c1bc0a4f` repeated the two genuine marker cases and recorded only the relevant nonsecret lifecycle values. Both originals reported `run.start_requested.resume=false`, and their first start, marker and exit stages reported `attempt=1`, `graph_visit=1` and `max_attempts=1` on start with matching completion values. Raw report SHA-256 `4ae943c3356619ecf520fcf76ad1a26e0398ac866ee3432395d3645130372316` (external directory `forge-egm-stage-dialect.XgDxVUoY`). The Elephant revised the plan at `6846532bd28b960bfada6332db3c02bb4b3cc36e` to require the exact seven ordered startup events, original non-resumed first visit, complete canonical row and aggregate bounds, and explicit refusal controls. A separate bounded fresh implementation-readiness Goldfish returned PASS.

An independent source Goldfish examined `da7408fe2235464ca1191545cef971c22294673b` and returned PASS for the pure current-stage projection. It verified exact identifiers and sequence, initial serial state, non-resumed first visits, command/stage transition pairing, canonical JSON bounds, normalized refusal and absence of changes to the existing terminal observer. No tests were run by the reviewer.

The focused isolated regression on the same source passed 110 of 110 tests with zero failures, errors or skips, including 54 new projection cases and 56 incumbent private observation cases. JUnit SHA-256 `a9651f26e949d67d729ee203e0da4842030f184fc6037dad79aafbc8bcf56044` (external directory `forge-egm-stage-c0-result.4AGKzgab`). The actual two-server synthetic marker probe on the same source exited zero and projected the running marker stage and command event hashes at sequences 19 and 20 in both runs. It refused each foreign-run and completed-marker projection. Both runs completed with all five model token counters zero and no socket connection accepted at the denied-provider listener. Raw result SHA-256 `821fb9885b56f5bffa7d6c6cfdab8f6a458e8936698faae84503e404c33e8e65` (external directory `forge-egm-stage-dialect.QQuzUPQz`).

C0 is qualified for the exact first-visit serial event dialect on a trusted supplied prefix. It has no production caller and does not attest that an arbitrary process or native order owns a stage, that the snapshot is current, or that advisory evidence is authorized. The owner-adoption receipt, same-run stage and process proof, freshness under grants, both progress surfaces and actual native attachment remain held.

A separate fresh Goldfish evidence audit compared the C0 report and JUnit hashes and all 110 test results, verified both actual projected native markers and their peer/completed negative assertions against the exact fixture, and returned PASS for this bounded model-free projection. Full raw event bodies were intentionally omitted, so the retained report permits observation checks but does not independently reconstruct the four start-event digests. The auditor did not rerun tests.

The later composed source `75166e863d9efb1ccf509a93c43c0fcce9386543` ran the broad combined C0, C1 comparison, private STOP, native lifecycle, and existing regression suites: 932 passed of 933 collected, zero failures or errors, one archived workspace skip that passed in the unchanged host verification previously recorded. JUnit SHA-256 `ce0da4be3b6bf1783dba0c377a5bc8e24a73eea7db86179a0c429d1a6b7fce91`. Separate recorded static design (15 checks) and requirement links (14 checks) passed. Their raw log SHA-256 values are `a2452184fa5216d029d718d50354b08a8a9110502f9d01067ecb2aa9c4dd20a3` and `cb1ab7a02a030cb7162f134e69d472d410b5edb0e312a312b4eb4f029d96237c`. The consolidated external archive `forge-egm-private-stop-evidence-20261218` contains 138 hashed report/log files, manifest SHA-256 `5bb595206e9de68ff6f2cf40b9bc57472a823e5d777829c0e82a4dfa6e01786d`. These same-source tests remain model-free and isolated.


## C1 authenticated original-instance active script-stage observation

Three genuine Stage 9 reviewers examined the C1 plan at `607d601dd1742bd5d7c703ab688cf9f41e2ea361`. Implementation Readiness passed, while Codebase Details and Style held on active callback semantics, inventory/refusal precedence, and a negative proving the complete canonical prefix is compared even when the projected stage and command digests remain the same. The revised plan at `292fb0fcb2ad4757d01ac319fdd996378281f0e5` made the scope and fixed refusal precedence explicit and specified the ignored-event mutation test. A fresh bounded reviewer returned PASS.

The read-only implementation at `eeb5e4ccfe42bc8e054256354fc98581854cfd25` reuses the original private observer's authentication, kernel and exact-run checks. It requires a singleton original run, two equal complete bounded event prefixes under the original six-second budget, final exact detail state, original inventory freshness, and the optional trusted authorization check before HTTP and at the final validation. The incumbent observe_run signature and behavior remain intact. An independent source Goldfish returned PASS for this exact source and fixture, with no material findings. Test-only commit `b3f5d80f7831e02fe17e6fc09766d278e2808078` adds explicit noncallable active-authority refusal and a deterministic stale callback boundary.

The focused no-network suite passed all 138 tests on `b3f5d80f7831e02fe17e6fc09766d278e2808078` (84 private observation including 28 active-stage cases, and 54 incumbent C0 cases), zero failures, errors or skips. JUnit SHA-256 `2ef00564b1e5be6d3f06ac907be35a7acf4cd4fbfb7fa5cad70ad8fa14ff4225` (external directory `forge-egm-stage-c0-result.EhjtjIe1`). Both actual private synthetic markers on `eeb5e4ccfe42bc8e054256354fc98581854cfd25` authenticated the original active run, matched the exact in-memory C0 projection, observed two successful authority callbacks, refused the foreign run ID and completed marker, and completed with zero model token counters and no accepted provider connection. Raw result SHA-256 `a2b5ff61f0157bdb7d484873922db7d868a98c64ed6d2e5e2f222e3b8564a87e` (external directory `forge-egm-stage-dialect.gP7jEgBV`). A fresh independent evidence audit verified both file hashes, the exact 138 passing cases and the observed native fixture assertions, and returned PASS for C1. The source and evidence reviews did not rerun tests.

C1 qualifies a momentary read-only original-instance stage observation of the known model-free script dialect. It does not identify a process from events alone, establish owner adoption or grant continuity through publication, or qualify actual native SWE.3 preflight attachment.


## C2 owner-pinned local stage process custody and ancestry

Three genuine independent Stage 9 reviewers held the initial C2 design at `29dce13b13768d4d98b6ac03f995e6703e62a85b` on exact workspace recapture and typed process pin, bounded procfs/PPID reads, inherited outer callback permission semantics, matching-workspace peer ancestry and shared-budget controls. The Elephant resolved these at `e264a4a5f316c5aca879a6a0f8ca4f51e93e2532`. A bounded reviewer required exact named-workspace inode equality at the final reopen, added in `b4cbcbf6e865c014aff0a2c19d01d7edc6f4a860` with the ordinary directory substitution test. A fresh scoped reviewer passed the correction.

The implementation at `223d0bdbf0c102b1167230ff9786227218b7da6f` captures and rechecks the owner-selected process identity, directory/executable inodes, bounded command digest and original live Fabro ancestry at both C1 read callbacks. C1's full event, authority, original inventory and timing checks remain in force. A fresh source Goldfish returned PASS for the exact three-file change, including the process, workspace, callback and synthetic peer/ordinary/exited controls. No tests were run by the reviewer.

The focused network-isolated suite on the same source passed 171 of 171 cases with zero failures, errors or skips: 33 stage-process, 84 private observation and 54 current-stage event projection cases. JUnit SHA-256 `ca029c669990826063cfcfeee8a3af1e718d5629f082e154618b5bd9dfeee9b7` (external directory `forge-egm-stage-c2-result.JNMrSXHU`). Both actual private synthetic marker processes produced the exact original active C1 stage projection and distinct canonical ancestry digests, with two outer authorization callbacks per combined process observation. A real separate ordinary Python process with a valid pin in the first workspace, the peer marker process and both exited original processes refused under the scoped authority barrier. Both native runs succeeded with all five token counters zero and no accepted provider connection. Raw result SHA-256 `317b5ef5d3222c46344ec72f6268f695ada9baafee925098a6ba5e87c9900773` (external directory `forge-egm-stage-dialect.eAAodSQb`). A fresh independent evidence audit verified the report hashes, 171-case JUnit counts, exact source and fixture assertion provenance and returned scoped PASS. Full command and ancestry bodies are intentionally absent from the retained report.

C2 qualifies observed custody of a process independently pinned by a trusted synthetic owner and its original live Fabro ancestry at the two read boundaries. It does not derive an actual native stage PID from the event stream, implement production process registration or owner adoption, or authorize publication. The actual SWE.3 stage, authenticated product and worker authority under the progress locks, and both progress-surface attachment remain held.

The later composed source `0f39b5bb069ea22f7d4baf1671cf100d3628d61c`, including C1/C2, passed 993 of 994 collected tests with zero errors or failures and one archived-workspace skip (the unchanged host control passed separately). JUnit SHA-256 `bf77f5e0c60bbb7a51c022d188c8a01bdff70726ff2e77d8b74882d05e955e8c`.

The separate static design and traceability checks passed 15 and 14 checks, respectively. Their raw log SHA-256 values are `dbe828a3926ccbea894a2d6e0928d0bcc86c6411582391489840a4908744129a` and `cb1ab7a02a030cb7162f134e69d472d410b5edb0e312a312b4eb4f029d96237c`. The external archive includes 146 hashed evidence files, manifest SHA-256 `f53c82c7becbe8769172228e82a93691d6b4b9aace1c0b34fc15fe68d4bef713`; earlier manifest is retained as `manifest-75166e8.json`.

## C3 signed stage adoption receipt projection

The EGM design and source reviews cleared the bounded read-only projection after the final checkout recheck at `9ec46672b` and the additional malformed-type, scope and changed-confirmation controls at `6ef25824d`. The final independent source reviewer verified the actual combined PR #59 and #60 source `ab42ffc856e769a271d254efcd789ec554e0ed1e`. This composition supplies the descriptor-retaining private operations interface from PR #60.

The initial signed fixture on `b070` could not complete its preparation because its 120-second rehearsal budget equaled the scheduler lease interval. The fixed fixture separates these intervals and completed an interim replay on `368226a7`. The final signed loopback rehearsal on the composed `ab42ffc8` checkout exited zero. It independently reconstructed canonical receipt SHA-256 `6c7881f8cc290cb229aefda9104e3570236918adfba72d39187112e0e37f4383` twice after exact v13 owner adoption. The original native run count was one, the peer count zero, and model token counts zero. The execution reservation remained held at adoption revision 3. The projection rejected missing predecessors, malformed type or scope, wrong grant, cold rollback sidecars, changed CRE confirmation, source or operations epoch changes, a late source recheck, and expiry at or during projection. The exact negative paths preserved the protected files and held owner. The projection did not invoke file publication or private queue writers. Raw result SHA-256 `d981103bf83b1a83c4384b947c23b06b35bfdfea6f5d503c59e2465e57ca3681`, venue SHA-256 `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15`, external directory `forge-egm-v17-result.cQzLjzN8`. A fresh evidence Goldfish returned PASS for this bounded model-free projection.

The composed regression on the same checkout passed 993 of 994 collected tests, zero failures or errors and the previously recorded archived-workspace skip. JUnit SHA-256 `0888b4451bdc87b92041a1131156abf2bbf1dea0b6e51b3618c4bc903dd7a252`, external directory `forge-egm-private-stage-c3-regression-result.3UkctG55`.

C3 qualifies the receipt projection for the existing signed intake-only predecessor. It does not publish an immutable receipt, register a model-bearing native stage or authorize advisory attachment. Those remain separate acceptance criteria.

## C4 immutable stage adoption receipt publication

The bounded EGM source HOLD at `87365ef0d` identified incomplete final file-revision verification and incomplete queue/CRE identity assertions in the signed fixture. The correction at `54c59f8f9` compares the complete retained file revision across final authorization and compares both protected database identities and byte hashes. A separate fresh Goldfish returned PASS for the actual composed source `df28cef7e2cd479f9e37ff71701d8c5f84a0ca36`. The focused test run on the same production source at `e496bbdeb` passed all 354 collected tests with no errors, failures or skips. JUnit SHA-256 `bae6b22e5f308d068f94a7b22dac9a1de2a2f2d92f55f1ee8e60649a107a2f56`. A fixture-only missing import was corrected at `b3827358c` before the final signed rehearsal.

The signed loopback rehearsal exited zero at the final composed revision, retaining the exact canonical receipt SHA-256 `26a98e6ca3a702f59cad526cb2be93956cd89d0e6a1533622913fbe7ad4ece46` after the independently reconstructed projection. The original run count was one, the peer count zero, and model token counts zero. The execution reservation remained held. The same file was replayed without replacement. Conflicting receipt and expired authority were refused, and the same-body named directory substitution was refused. The protected queue/CRE identity and byte comparisons passed. Result SHA-256 `2f679262b7e1c8e24f58a5149c8cf573dd1b5950e5af834717be6802c5d3cf83`, venue SHA-256 `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15`. The evidence was copied to the private Omniverse2 qualification workspace and all three hashes were verified there. The final independent review explicitly limited the PASS to the signed intake-only receipt. Owner-stage registration, model-bearing native launch and authenticated attachment remain unqualified.

## C5 bounded owner-confirmed active intake observation

The new source verifies the exact retained C4 record revision, named run directory, native process pin, expected executable and command, original owner authority and current event projection. The production-compatible pidfd helper corrects a missing direct CPython 3.13 API without changing the existing kernel-backed custody check. Independent source reviews cleared `ca3c801bacc73a5e64e114428bad9f3691921ed0`; the bounded private fixture selection re-audit cleared `2f6c50cb7e2612a10d849821fddaf02d50b3a754`. The exact six-suite native regression for the unchanged production implementation collected 538 cases, passed 477, skipped 61 venue-dependent cases and recorded zero failures or errors. JUnit SHA-256 `9bac01a992188968eeea82fa4c3bf01cf4033f537b6b3932ff433962b8171d23`. The focused pidfd regression passed 13/13, and static design validation passed 15/15.

The actual signed real-clock R9 rehearsal of the exact reviewed candidate completed at 02:43 UTC on December 23, 2026. A prior actual run reached active owner observation and refused final native intake when the disposable runtime lacked Java drawing libraries. The unchanged native tool probe then identified the missing Clang path. The private venue was corrected by explicit read-only library mounts and a symlink to the existing installed Clang in its disposable image. The corrected probe completed all four role/tool checks, with the expected pinned skill and input hashes. Probe log SHA-256 `d6dab7001822d1159d85d01411436aaf247d2b9244aada707358d0eb9a65fffb`. The image was pinned at `sha256:5dd4c915af206d93e43df6fd5d8ebc499f47ec2e3c632e156df2a9d9c0951927`, with no GPU access, network isolated loopback, no new privileges, all capabilities dropped, and the original source and input mounts read-only. Only private scratch and evidence were writable. The original signed lease was allowed to expire in real time before the single native send.

The result preserves the original one native run, zero peer runs, held reservation and read-only queue/CRE/C4 projection. Active observation digest `78cec6edfcdbd7eb22e2e5a57c736b8e0e43774505a98a4186804ead15b9ea2c`, original retained C4 digest `77b4025237c0c1d10e9a3145cdc410388ca51c0f2fa4a4969a030ccb260b1320`. An unrelated process was refused. The same original native intake completed successfully, receipt `5e1aa185bdb4befa71cc9416e3f02d84785adaa9c3a943bfee892423315d26ff`, with protected records and reservation unchanged. The completed-stage observation was refused. All five model token counters were zero. Raw result SHA-256 `d2c1802e0fb3fee12fb586c00b427b56d9ecb54b8e0541d0867ff9a50a4cf024`.

The connect-only trace SHA-256 `494c8566730c25c2918997b812d05c76fdf77a9abcccdf90e43a53e9594949eb` contained 276 attempts. Independent recount verified 170 UNIX-socket attempts, 102 allowed loopback IPv4 attempts and four external DNS attempts which all failed with `ENETUNREACH`. No attempt reached the denied provider port. No external connection succeeded. The derived audit SHA-256 is `1a8df56c69db9e1105c950e2c2667e393cd0efb7afd4edf1352e6c48f658059c`. The actual fixture result, trace and tool probe were copied and independently hash-verified. A fresh Goldfish evidence review passed the bounded positive, wrong-process and completed-stage controls. It retained the limitation that runtime-probe JSON alone does not independently establish launcher invocation provenance, and actual remote source, image and signature execution evidence is supplied by the venue operator.

The remaining joined signed negative matrix is open. HM-T04 and HM-T09c still require authenticated model-bearing attachment and lifecycle proof. This evidence does not confer an advisory attachment, production admission, threshold change, or deployment permission.

## C5 joined negative matrix, run R14

R14 ran the fixture at `9365813512dbc505c3d269475c5039654f30f25b` in the same disposable, network-less, CPU-only venue on December 23, 2026 and wrote its result file. Production source is unchanged from the R12 candidate; only the test fixture changed. R12 and R13 failed on one case, a separate process with a matching command line. The fixture expected a single internal refusal and did not allow for its own Landlock sandbox hiding an ancestor process.

- **Refusals:** 26 distinct named negative cases were refused. The original run is the only run, there are zero peer runs, and all five model token counters are zero.
- **Matching-command case:** it was refused with `PROVIDER_PROCESS_OBSERVATION_UNAVAILABLE:PermissionError`. R14 did not natively reach "Original Fabro server is not a stage ancestor". The recorded process prefix shows that the process and the Fabro server are siblings under the fixture.
- **Fixture assertions:** "intake completed once", "reservation held" and "protected records unchanged" are assertions made by the fixture. The databases and events were not retained.
- **Network:** of 747 connection attempts, 434 were to a missing UNIX socket, 309 to permitted loopback ports and 4 to external DNS, which all failed with `ENETUNREACH`. None used the denied provider port.

| Artifact | SHA-256 |
| --- | --- |
| Result `active-owner-r14.json` | `0f9205850cac4dd9183e51bde220a86b06f0957c120cad85535f2880ea62f94a` |
| Connect trace `active-owner-r14-connect.log` | `3604f89954ba65c23301ec5c9f59f43b6c88106cfac2f34438fed854b29f424a` |

An independent evidence review accepted this bounded result.

**Not proven by R14:** model-bearing attachment, a production caller, real-time grant expiry (9 of the 26 cases use a simulated condition), the internal cause of 12 of the 13 cases that share one public refusal code, process ID reuse, and repeatability, since this is a single run. The result file does not record the commit, image, binary digest or exit code. HM-T04 and HM-T09c stay open. No attachment, admission or deployment permission follows from this evidence.
