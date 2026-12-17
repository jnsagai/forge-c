# Private native Fabro dispatch

The existing Conductor now has an authenticated route to launch one signed model-free SWE.3 intake after the durable CRE boundary. Its observed native result is evidence for later settlement. The existing AFO state and inference reservation stay held through this phase. [Scoped contract](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-fabro-native-send.md)

## Independent Goldfish findings and resolution

Fresh official Stage 9 Codebase Details, Implementation Readiness and Style reviewers read the scoped design and existing implementation. The targeted re-audit and implementation reviews followed material findings at the send and process custody boundaries.

| Severity and disposition | Finding | Resolution |
| --- | --- | --- |
| Blocker · PROPOSE FIX | The existing context exposed the binding only after the commit. The catalog could not be checked before PENDING. | The private callback receives the exact binding after the read-only queue projection and before the CRE writer opens. The precommit tests require the journal and audit to stay empty. |
| Blocker · PROPOSE FIX | Existing launch history blocked reconstruction through the send action. A refusal after commit and before the context yielded looked like an ordinary precommit rejection. | The public send reports settlement required for a held claim, an uncertain commit or a refusal after the known commit. The loss fixture reconstructs the binding from the actual original queue, file and journal proof, then calls the authenticated observer. Recovery and adoption in the live controller remain B2.3. |
| Blocker · PROPOSE FIX | The PR #59 draft alone lacked the PR #60 managed worker and native graph interfaces. | Qualification used a detached composed source. The relevant prior design and venue files were copied from the exact previous PR #59 head into the private composition to keep the reproduction links resolvable. |
| Blocker · PROPOSE FIX | A late spawn could use a freshly restarted timeout or wait for CPython's synchronous process-creation handshake. Reaping the leader at expiry could leave its process group unsignaled. | The native and signed intervals remain absolute across process creation. The already verified interpreter checks both original clocks in the child immediately before executing the pinned descriptor. The parent uses a pidfd to observe exit without reaping first. At expiry it signals the group while it still owns the direct child and holds the fence until reap. The delayed-spawn regression waits for the child to exit before allowing parent cleanup. |
| Major · PROPOSE FIX | The credential source, path ownership, exact exec, allowed process environment and confined network were underspecified. | The B1 snapshot retains both credential projections and the explicit original target. The observer uses the same server token. The code checks loopback-only kernel routing, caller and server namespace and capability state, and the denied model port. The native executable is the signed descriptor. |
| Major · PROPOSE FIX | The interpreter's exec status can coincide with a Fabro exit status. | A possible exec failure still permits bounded authenticated original observation. The wrapper status supplies diagnostic context only. Pending work stays reserved when observation cannot identify the original result. |

The parent and child clock checks cover a scheduling delay before native exec begins. Linux offers no atomic clock-and-exec operation. The durable pending record and original observation remain authoritative when transport overlaps timeout or its outcome is ambiguous.

## Signed evidence

The positive rehearsal passed at `402d8a43e55b6d78a4a6aa256a245ce78852e164` without tracing. Conductor returned `NATIVE_OBSERVED` and exit 0. Original run `01MA2NSJ93F5ZM6GBY6D6V1FMQ` completed native intake with the authenticated stage event at sequence 22 and the same canonical receipt as the loss rehearsal. The peer inventory held zero runs and model token counts were zero. The result SHA-256 is `8b0259cba4881fc23889ae683475015e6efbc8c30d885a7dc78356f76fdb0c32`.

The independent loss rehearsal passed at `402d8a43e55b6d78a4a6aa256a245ce78852e164`. One descriptor-backed detached CLI completed, the sender exited 90 before returning an observation, and a fresh authenticated fixture reader found the same successful original run `01MA2NMMWR66076R27DSKA4WVC`. The process trace recorded zero gateway connects and five peer connects from the fixture's observer. The peer inventory held zero runs. The two scheduler replays returned exit 2 with `SETTLEMENT_REQUIRED` and preserved the one PENDING row, matching audit, existing AFO state and held reservation. The original run reported zero model tokens.

| Independent loss artifact | SHA-256 |
| --- | --- |
| Committed CRE binding | `734fb6683a9a508d5f8eb2015df56462f2d2d6f735f926c21b0c392439302b2e` |
| Authenticated intake event 22 | `f9b6b6e6213954c56be66763042d361b39790811081c0d278982a75331a0d10d` |
| Canonical intake receipt | `506e6fdad11087cd59d6afcea858dcd93a565466d2f688fcf3c1a9aab6addccf` |
| Result | `3bd9ddb91351205deed4d6a6059b73f17afd3bc6f33c781e8f296a51f38a2cba` |
| Venue | `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15` |
| Trace | `73d0b271f6d60cd7d85ddc3c59de16ade2c7a4642d1ab6f374f6c0f6fc191c3c` |

Two tracing invocations exited 139 during native fixture activity and produced no final result. The independent loss result above used the narrower trace and completed. A separate traced positive at `814a3fb887398d630e20b6a6a51ef3136bb34f2a` proved one descriptor-backed send and completed intake before the final ambiguous-exit observation fix. Nonlocal diagnostic and resolver attempts returned `ENETUNREACH`.

The postcommit refusal, CLI timeout and CLI nonzero fixtures passed at `814a3fb887398d630e20b6a6a51ef3136bb34f2a`. The process-start refusal passed on the closure pin. Each returned exit 2 with settlement required, zero original and peer runs, one pending/audit pair and an unchanged held reservation. The timeout trace includes the real `sleep` stand-in executed through the descriptor gate. Native-budget expiry, occupied model port, mismatched credential files, original authentication refusal and competing scheduler authority were refused before the CRE commit in the signed fixture.

## Reproduction

Start from the [prior composed CRE boundary](private-cre-launch-boundary-review.md#reproduction) at `137dd841a54e3bc44c76131b27463607f3d7a286`. Apply PR #59 commits `a935d809`, `0d858c58`, `2e05a2cf`, `49c7575b`, `e64e2e92` and `c739ab70` in order. The closure composition at `402d8a43e55b6d78a4a6aa256a245ce78852e164` also contains the referenced Markdown designs and evidence copied from `f5be29c27f087bad21f8458b4d4a0cd6050abcb4`. Work in a clean detached checkout. The signed envelope captures its exact source revision.

Use the [existing loopback venue and sealed native inputs](../private-launch-stage9.md#ownership-preserving-loopback-venue) with separate scratch directories. Run `probe-private-native-fabro-venue.py` with `--native-send-proof` and `--native-send-loss-proof`, then with `--native-send-postcommit-proof`, `--native-send-cli-timeout-proof`, `--native-send-cli-nonzero-proof` and `--native-send-cli-spawn-proof`. The last three modes inject a harmless stand-in only at the already journaled process execution point. The real wrapper is exercised in each. The fixture uses the exact pinned Fabro `0.362.0-nightly.0` executable, SHA-256 `e9d7b28207d2bb51f4764e7231f08bfe5a5ccc166d335f6bec786b3fed37581a`, and the approved disposable OCI image. Its local scheduler test clock advances the existing private lease while preserving the original signed grants.

The isolated regression at `814a3fb887398d630e20b6a6a51ef3136bb34f2a` recorded 427 passes and one skip for an archived HAL workspace unavailable inside the OCI mount. The final closure-pin host run passed 10 checks, including that archived workspace and all nine focused dispatch controls. Static design passed 15 checks and the traceability projection validated 14 requirements. The test selectors, result JSON, raw traces and JUnit results are retained in the private evidence archive.
