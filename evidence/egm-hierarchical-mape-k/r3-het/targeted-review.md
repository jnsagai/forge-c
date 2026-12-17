# EGM Stage 9 follow-up for heterogeneous preflight

## Review identity

Two distinct fresh-context reviewers used the installed Google EGM 0.2.0 implementation-readiness and codebase-details personas. Both reviewed the [initial integration design](design-initial.md), SHA-256 `b00a333bfbd7dba893fe84204d3f1480ba80d43bd60b62a7ddcb5cb3335eaf19`, detailed plan lines 9–37. Two new isolated reviewers and the official style persona independently completed the follow-up review of the revised design, SHA-256 `e0e9a2d24f7946db1d30c68de1260ae38977a235bab86b352e8d01a8c01db84d`, detailed plan lines 9–43. Reviewers confirmed the target hashes, read the supplied baseline and verified the callable source against PR #60 at `271db3060cb5220bfccdb814c433ea77b08a303b`. Runtime verification did not form part of either Goldfish pass.

## Findings and disposition

| Original finding | Reviewed changes | Residual blocker and scope |
| --- | --- | --- |
| R2-B05 | Named a same-order reader, immutable selection, generation fence, separate progress lock and cleanup of every historical stage row. | The native CLI prepares and starts together and rejects its durable launch flag. The final execution fence requires an epoch from a durable binding absent in plain prepare. Close the exact prepared-order path through the existing admission owner. Pin both `workflow.fabro` and `workflow.toml`. Require explicit opt-in at the stage entry, authenticated storage ownership and a fail-closed open. Include the qualification watchdog among writers or prove it cannot write to the isolated order. Bind report input and receipt digests to the proper lookup format. HET integration stays held. |
| R2-B06 | Named the isolated systemd unit, accountable cohort, writer revocation, terminal receipt before pointer and protected no-model worker tests. | The reviewed design lacks complete start/stop serialization and manager invocation custody under a deadline. The report needs durable publication proof independent of later pointer replacement. Cumulative accounting needs exact recovery rules for partially written cache, backlog, temporary diagram output and interrupted commit. The supervised worker stays held. |
| Test scope and clarity | Named the raw progress files, Inspector observation points and expected tests. | The style reviewer required clearer ownership of PR #60 offline work and later PR #59 integration, named source contracts, a single quiescence rule and executable qualification entry points. |

## New evidence and remaining work

PR #60 reproduced the isolated five-check replay. Both a timeout and an explicit stop interrupted the actual preflight worker while its diagram tool was blocked. The independently owned peer remained alive, no final pointer survived and four valid cached checks were reused on restart. The two regression cases ran in the 575-test suite with zero failures, errors or skips. This establishes cancellation and reuse for the current offline worker under private OS containment. Same-order native reader detachment, supervised publication and cumulative restart accounting remain held under the findings above. [PR #60](https://github.com/jnsagai/forge-c/pull/60)

The next resolution separates the offline evidence producer from native reader enablement. The isolated projection can be tested using the actual stage command and the same prepared order. The existing private AFO launch adapter is responsible for a real authorized native run after its admission integration is independently reviewed. A separate budget test must bind every writer and validate the stop and publication boundaries before the supervised worker is used.
