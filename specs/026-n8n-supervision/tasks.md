# Feature 026 task coverage

| Task | Requirements | Implemented artifact and check |
| --- | --- | --- |
| T01 · Project native health | FR-01–03 | `telemetry.py`, `test_native_export.py`, `test_gateway.py` |
| T02 · Read a current native watch | FR-07 | `native_watch.py`, `test_native_watch.py` |
| T03 · Restrict HTTP inputs and revalidate evidence | FR-04–05 | `gateway.py`, `router.py`, `test_gateway.py` |
| T04 · Bound and persist routing decisions | FR-04–05 | `policy*.json`, `router.py`, restart, overlap and stale-result tests |
| T05 · Isolate optional diagnostic providers | FR-06 | `SKILL.md`, `advisory.py`, `test_advisory.py` |
| T06 · Notify operators and report rolling usage | FR-03, FR-08–09 | Two inactive workflow exports, `workflow.test.mjs`, `smoke_n8n.py` |
| T07 · Document pilot and rollback | All | [Operator guide](../../ops/n8n/README.md) and [validation record](validation.md) |

## Deployment work remaining

- [ ] Select an authorized test line, private gateway URL and test delivery channel. Confirm one reporting source with no inference enabled.
- [ ] Compare notifications to the native incident timeline across a normal shift, a telemetry outage and recovery. Confirm independent monitoring of n8n and SMTP failures.
- [ ] Before enabling any route, verify model availability, data-use approval, useful advice, latency, cost and isolation from production inference. Keep unqualified tiers absent.
- [ ] Record the deployment decision under the existing change-control process. This branch grants no production authorization.
