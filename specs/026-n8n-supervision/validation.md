# Feature 026 · Isolated validation, 2026-12-20

## Scope and versions

The integration uses selected native source files and the supervisor policy and incident schema from main `9b808f31c6fb9a804103ee1691466652293fd5e1`. The same tests ran against the corresponding files at draft PR #59 `d6e1dd55f8226e1ea56dbcf70c61ed2219565fc7`. The two runs exercise the same cases and are counted once. No deployed service or work order was used.

Python 3.12.16, FastAPI 0.143.1, Uvicorn 0.54.0, HTTPX 0.28.1, Pydantic 2.13.4, PyYAML 6.0.3, Node 24.24.0, n8n 2.50.16, n8n-workflow 2.50.13 and Ruff 0.17.0. Codex CLI 0.172.0-alpha.2 help and feature declarations were inspected. Live authentication and inference were not exercised.

## Reproduction from a checkout

Run from the root with the approved Python environment. Install n8n separately for the integration test. The tests do not require provider credentials.

| Check | Command | Result | Exit |
| --- | --- | --- | --- |
| Native and observer tests | `PYTHONPATH=factory/python python3 -B -m unittest discover -s ops/n8n/tests` | 25 passed, zero skipped on each revision | 0 |
| Workflow logic | `node --test ops/n8n/tests/workflow.test.mjs` | 7 passed with the built-in evaluator, repeated with n8n-workflow on NODE_PATH | 0 |
| Disposable integration | `python3 -B -m ops.n8n.tests.smoke_n8n` | One synthetic advisory, one incident email and one digest captured on loopback | 0 |
| Static analysis | `ruff check ops/n8n` | Passed using the repository lint settings | 0 |
| File integrity | `sha256sum --check specs/026-n8n-supervision/SHA256SUMS` | 17 files matched | 0 |

The isolated environment supplied native files and pinned dependencies via PYTHONPATH and the equivalent extracted project settings via Ruff's config option. Native tests need the actual factory package. A skip without that package is incomplete validation. The Starlette test client emitted an HTTPX deprecation warning. The repository dependency pins were left unchanged.

## Observations

- An isolated native Supervisor.poll_once wrote the actual health export with mock probes, temporary incident storage, disabled dispatch and finalizer, and stubbed CRE and dashboard hooks. Healthy, stalled, recovery-pending, cleared and unavailable states projected correctly.
- The Plant Floor tests used the real native watch implementation, a temporary SQLite store and simulated loopback responses. Matching progress, changed progress, incomplete evidence, missing storage and stale sources were covered.
- Eight simultaneous diagnostic requests consumed one reservation. A process restart, an intervening telemetry loss, stale result, changed fingerprint, duplicate ID, expired ID, timeout, malformed provider response and exhausted allowance were exercised.
- An executable stand-in tested the Codex argument vector, input, isolated directory and environment. HTTP providers used mock transports. No provider capability, cost savings or diagnosis accuracy is established by these checks.
- The CLI smoke test makes credential-bound copies of the inactive graphs, substitutes loopback destinations, and runs both through the real n8n CLI and Uvicorn gateway. A QUEUE_STALL selected the example investigation route and returned queue_age through a stub provider. A local SMTP capture verified the incident and digest. No external email was sent.

## Outstanding qualification

Full repository CI, live factory integration, scheduling under host failure, independent delivery reliability, authorized provider access, token spend, diagnostic accuracy and production rollback are unverified. The feature makes no production, functional safety or approval claim.
