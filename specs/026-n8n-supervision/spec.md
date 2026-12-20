# Feature 026 · External n8n supervision and maintenance advice

**Branch** `feat/026-n8n-supervision` · **Created** 2026-12-20 · **Status** Implemented for isolated evaluation, inactive by default.

## Operator outcome

An operator can see when Forge-C stops reporting, distinguish that from an observed factory fault, and request a bounded diagnostic check without manually changing the model in a CLI session. The native supervisor, Plant Floor and maintainer continue to work if the entire extension is offline.

## Scenarios and acceptance criteria

| ID | Priority | Given and when | Expected outcome |
| --- | --- | --- | --- |
| FR-01 | P1 | A fresh native export is healthy, including optional unknown probes | Record a poll. No requests to a model and no incident mail. |
| FR-02 | P1 | Telemetry is stale, malformed, missing, too large or inconclusive | An operator receives a distinct telemetry code. Never infer a product failure or request a model. |
| FR-03 | P1 | A live issue is observed with model routes disabled | Emit a direct alert. Preserve native repair ownership, including for unavailable Fabro. |
| FR-04 | P1 | An authenticated client requests diagnosis | Require one current, single-use, short-lived incident ID. Reject extra input. Resolve a configured route on the gateway using the current native evidence. |
| FR-05 | P1 | Duplicate requests, a restart, a missing sample or an unavailable provider occur | Atomically reserve a slot before inference. No retry through another provider. Preserve previous limits. Recheck evidence before returning advice. |
| FR-06 | P1 | A provider returns a result | Accept only a category and enumerated operator check. Never expose raw telemetry, commands or model text to operators. |
| FR-07 | P2 | An optional Plant Floor watch is enabled | Match the current native watch to current projected facts. Forward an alert only after the native observation window. A previous brief alone is insufficient. |
| FR-08 | P2 | The digest runs | Show 24-hour poll and diagnostic totals, the configured attempt ceiling and seven-day attempt and episode counts. Distinguish zero observations from healthy operation. |
| FR-09 | P2 | The gateway cannot be reached | Route to a fixed connectivity warning. Never use a model to guess factory status. SMTP delivery has bounded retries. |

## Constraints and success measures

- Exercise eight concurrent requests for the same ID. At most one may reach the diagnostic provider.
- The example policy allows six attempted invocations in any rolling day and two per continuous fault fingerprint. The shipped default allows zero.
- Healthy, missing-data, supervisor-recovery and Plant Floor paths use zero inference calls. No factory service depends on n8n.
- No raw prompt, completion, native order ID, metrics dictionary, log, path or source excerpt enters an alert or advisory request. Only the versioned task instructions, fixed enums, status counts and active incident count reach the provider.
- The feature accepts the same infrastructure contracts for every module. It consumes no MCU, driver or product configuration. No alternate CAPA, CRE, release, approval or recovery state machine is introduced.

## Authority

This is an external, optional observer. The operator owns use of external processing, alert recipients and the allowed provider list. A recommendation has no execution authority. Human approval for a factory change stays with the existing change-control process. Production tool access, autonomous repair, model quality qualification, source promotion and deployment are outside this feature.

See the [implementation plan](plan.md), [task coverage](tasks.md), [validation record](validation.md) and [operator guide](../../ops/n8n/README.md).
