# Monitor Forge-C with n8n

Start with the included zero-inference policy. A five-minute check sends an incident email for degraded service, missing telemetry or a current native watch alert. A separate 08:00 Europe/Lisbon digest summarizes observations and diagnostic attempts. Both workflows import inactive.

The gateway reads Forge-C's health export. It has no endpoint for editing files, approving changes, launching a repair or restarting the factory. Native recovery, maintenance, evidence and promotion stay with Forge-C. Optional inference suggests one operator check such as `queue_age`. A healthy poll never invokes a model.

## Test without touching a factory

Use the repository's [Python 3.12 environment](../../docs/OSS-SETUP.md) and Node 24. From the repository root run

```bash
PYTHONPATH=factory/python python3 -B -m unittest discover -s ops/n8n/tests -v
node --test ops/n8n/tests/workflow.test.mjs
```

With a local n8n CLI on PATH, run the disposable integration test. It starts a gateway on loopback, creates temporary n8n data, supplies an artificial queue stall, substitutes a deterministic provider and captures two messages locally. It never uses the operator's n8n database or SMTP credentials.

```bash
python3 -B -m ops.n8n.tests.smoke_n8n
```

## Bring up one observer

1. Use a dedicated OS identity with read access to the approved health export. Keep the gateway close to the data. A separate n8n host can warn when this host is offline. Give the observer its own writable directory outside factory data and the checkout.
2. Set `FORGE_STATE_DIR` to the state directory containing `supervisor/health.json`. Alternatively set `FORGE_DATA_ROOT` to use its `state` directory. Load `FORGE_SUPERVISOR_TOKEN` from a secret store. Use a fresh 32-byte random value encoded as hex. The gateway rejects short values and has no default password.
3. Launch from the repository root. This example binds only to loopback and uses the shipped [zero-call policy](policy.example.json).

```bash
umask 077
export FORGE_OBSERVER_HOME="$HOME/.local/state/forge-c-n8n"
export FORGE_OBSERVER_POLICY="$PWD/ops/n8n/policy.example.json"
PYTHONPATH=factory/python python3 -B -m uvicorn ops.n8n.gateway:from_environment \
  --factory --host 127.0.0.1 --port 8787 --workers 1 --no-access-log
```

Use one private persistent directory per line. A second observer using a separate cache has a separate budget. Keep the token out of command history and workflow exports. To run n8n elsewhere, expose the three routes through an authenticated private HTTPS reverse proxy. Restrict ingress to the intended n8n service. Keep any host-specific URL, connection settings and credentials outside Git. A container's loopback address belongs to that container.

## Connect n8n

1. Import [forge-c-supervision.json](workflows/forge-c-supervision.json) and optionally [forge-c-digest.json](workflows/forge-c-digest.json) using **Import from File**.
2. Replace the example origin `http://forge-supervisor:8787` on **Read assessment**, **Request diagnosis** and **Read summary** with the reachable gateway origin. For a same-host, non-containerized test use `http://127.0.0.1:8787`. Keep the paths and redirect settings.
3. Create an n8n **Header Auth** credential. Set the name to `Authorization` and the value to `Bearer <the gateway token>`. Select it on each HTTP node. No provider credentials belong in n8n.
4. Configure **Notify operator** and **Send digest** with an SMTP credential. Replace both `.invalid` addresses in each node. Use a test inbox for manual runs. Confirm the n8n timezone and the delivery schedule.
5. Check the digest first. A zero assessment count means there is no coverage yet. Run **Check now** once, inspect the route and verify the next digest. Publish each workflow only when ready for scheduled delivery. The observer never requires the Execute Command node, access to a Docker socket, or a mounted checkout in n8n.

The workflow attempts SMTP delivery up to three times. Cooldown starts at the gateway's decision or reservation, before email delivery. A manual assessment counts as a poll and can suppress the next alert. If all delivery attempts fail, check n8n's own execution monitoring. A gateway outage emits a fixed warning on each failed run because the cooldown store is unreachable. Use independent monitoring for a stopped n8n schedule. The workflows disable saved execution payloads.

## Optional Plant Floor monitoring

Set `FORGE_WATCH_CONFIG` to an approved [continuous-improvement config](../../config/factory/continuous-improvement.json) and `FORGE_WATCH_LINE` to its line key, for example `omniverse2`. Resolve the database path for the observer account. A tilde refers to this account's home. Grant read-only access to the existing native database and any necessary SQLite sidecar files. The existing native observer must be running. Do not initialize a second observer database for Plant Floor.

When health is clear, the gateway matches the current loopback feed to the native watch fingerprint, sample count, observation interval and freshness. A matching watch can alert for `maintenance_wait` or `unchanged_progress`. Missing evidence produces `watch_unavailable` when a watch is required. None of these signals invoke a model. A healthy supervisor alone gives no assurance of engineering progress or release readiness.

## Optional per-incident model selection

The [Codex example](policy.codex.example.json) is inactive until selected in `FORGE_OBSERVER_POLICY` and the gateway restarted. Choose only models that the service account can use and that have been evaluated for the task. The mapping is illustrative. For lower cost, omit the triage route for known faults. Omitting a tier produces a direct alert.

| Condition | Routing tier | Example |
| --- | --- | --- |
| Healthy, telemetry problem, open recovery without a failing probe, native watch | No inference | Local decision |
| One recognized infrastructure fault | triage | GPT-6 Luna |
| Stalled stage or queue, MCP failure or unclassified fault | investigate | GPT-6.1 Terra |
| Multiple fault codes or a persistent fault after cooldown | complex | GPT-6.2 Sol |

Set each route independently with `backend` and `model`. No client can submit a model, provider URL, file path, shell command or prompt. There is no automatic provider substitution.

- **codex** starts a fresh `codex exec --model` invocation in an empty directory with a read-only sandbox, shell tools disabled and a required output schema. Use a dedicated, minimally provisioned CLI account with no external tools, apps or hooks. Check CLI flags and model access on that host. The CLI uses its own sign-in or `CODEX_API_KEY`. A local model ID in a policy does not grant account access.
- **local** accepts a loopback chat-completions server set in `FORGE_ADVISORY_LOCAL_URL`, for example `http://127.0.0.1:8080/v1/chat/completions`. Use the server's model ID. Confirm spare capacity and isolation before enabling it.
- **openai** uses `OPENAI_API_KEY` with the Responses API and no tools. Only enable external processing for approved aggregate information. HTTP providers have a 512-token output ceiling. All three routes have a 75-second timeout.

The example cooldown is 1,800 seconds. The health freshness default of 180 seconds assumes the usual 60-second poll. Adjust it for a slower native interval. An advisory request ID expires after 120 seconds and can fund at most one call. A persistent episode has up to two attempts. `budget_24h` counts attempted invocations across routes in the preceding 24 hours, including failed and abandoned reservations. It does not impose a dollar, token or subscription limit. Use provider-side limits as appropriate.

## Operations and rollback

| Endpoint | Contract |
| --- | --- |
| GET `/v1/assessment` | Records a poll and returns `decision`, `notify`, `incident_id`, `reason` and `status`. Use only for the polling workflow. |
| POST `/v1/diagnose` | Accepts only a JSON object with the opaque `incident_id` from a diagnosis decision. Rechecks the observation before and after the provider call. |
| GET `/v1/summary` | Reads aggregate counts. Direct alerts count notification decisions independent of SMTP delivery. An episode is one observed fingerprint between clear polls. |

Use the incident ID from email to correlate the observer's private `observer.sqlite3` polls and jobs. Native incident IDs stay local. Stale and duplicate requests consume no additional budget. Stale results are withheld. After an interrupted call, a reserved record remains counted. A missing required backend, model error or rejected response results in an operator warning.

To stop inference, revert to the zero-route policy and restart the gateway. To remove the extension, unpublish both workflows, stop the gateway, revoke its credentials and retain or retire the observer cache under your data policy. Keep native supervision running throughout.

[Feature 026](../../specs/026-n8n-supervision/spec.md) · [Validation](../../specs/026-n8n-supervision/validation.md)
