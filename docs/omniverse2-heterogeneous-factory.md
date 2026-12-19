# Omniverse2 deterministic CPU preflight

This review candidate extracts the deterministic lane from local commit `808190979c5c8b318fc46bd66a5c3e590ccd33bb` onto PR #58's existing preflight and SWE.3 workflow. It supports the design work in [PR #59](https://github.com/jnsagai/forge-c/pull/59). It adds bounded CPU evidence preparation on immutable checkpoints. The normal native Inspector and product acceptance still govern all work products.

## Operation and rollback

This section describes the current head. The [qualification history](#qualification-history) below records earlier source revisions.

### Scope of the change

The change contains:

- the worker and reader code;
- the tracked policy `config/factory/heterogeneous-preflight.yaml`, which has `enabled: false`;
- tests;
- one deployment template change.

The template change is in `deploy/systemd/afo/forge-swe3-cpu-preflight.service.in`. It removes the outer `/usr/bin/flock` from `ExecStart`, because the script now takes the same `worker.lock` itself.

The change adds no CPU or NPU model service, and nothing in it makes a model call. No live unit was redeployed as part of it.

### Behaviour changes for the existing CPU preflight service

These changes apply even while the lane policy is disabled, because the existing timer runs the same script.

- **Lock owner.** The script locks `@CPU_WORKER_ROOT@/worker.lock` with `flock(2)`. If the lock is taken, the ordinary check exits 0 without output, as the outer `flock --conflict-exit-code 0` did before. `forge-model-log-kpis.service` still wraps its worker in `/usr/bin/flock --nonblock --conflict-exit-code 0` on the same file, with `UMask=0077`. Both use whole-file `flock(2)` without blocking, so each excludes the other and neither can deadlock. `test_paired_kpi_unit_and_preflight_exclude_each_other_on_worker_lock` checks this in both directions.
- **Private roots only.** The worker root `@CPU_WORKER_ROOT@` must be a real directory owned by the service user and not group- or world-writable. An existing `worker.lock` must be a regular file with the same ownership and mode. Otherwise the ordinary check exits 2 with `Preflight directory is not private` or `Preflight worker lock is not a private regular file`. The output path may contain no symlink (`Linked preflight directory`, exit 2). Destinations under a `forge-het-managed-<32 hex>` root exit 2 with `PREFLIGHT_MANAGED_ROOT_REQUIRES_ADMISSION`. The lane form also requires private `preflight` and `attempts` directories. Paths containing `..` are refused.
- **One-time recompute.** Cache keys and report identities bind the runtime fingerprint. The fingerprint now also covers `heterogeneous_preflight.py`, `swe3_diagrams.py` and `swe3_tasks.py`. The first cycle after deployment therefore rechecks every ready checkpoint once instead of reusing earlier cached checks.
- **Runtime mismatch.** The unit runs a copied script against a separately deployed runtime. Any `ImportError` while the script loads its runtime exits 2 with `PREFLIGHT_RUNTIME_INCOMPATIBLE: <import error>` instead of a traceback, and the unit shows as failed. The cause is either a script newer than its runtime or a runtime environment that lacks a third-party Python package; the message names the missing name.

### Deployment order and rollback

Two pairings must never run:

- **Old template, new script.** Under the old outer `flock`, the new script's own lock attempt conflicts with its parent's lock. Every cycle then exits 0 without checking anything. This was confirmed on Omniverse2 with `/usr/bin/flock` and a child `flock(2)` on the same file.
- **New template, old script.** The old script takes no lock of its own, so nothing keeps it from running beside `forge-model-log-kpis.service`.

Between deploy steps 4 and 5 below, and between rollback steps 2 and 3, the installed files form one of these pairings. The timer therefore stays stopped from before the first file change until after the last template change and `daemon-reload`.

Deploy in this order:

1. Check that `@CPU_WORKER_ROOT@` and its `preflight` directory are mode 0700 and owned by the service user, and that an existing `@CPU_WORKER_ROOT@/worker.lock` is a regular file (not a symlink) owned by the service user with no group or other permission bits. Stop if they are not.
2. Stop the timer: `systemctl --user stop forge-swe3-cpu-preflight.timer`. Wait until `systemctl --user is-active forge-swe3-cpu-preflight.service` reports `inactive` or `failed`; a running cycle of this oneshot unit reports `activating`.
3. Deploy the runtime: the `factory/python` and `tools` trees at `@NATIVE_RUNTIME@`.
4. Deploy the script copy at `@CPU_WORKER_ROOT@/swe3_cpu_preflight.py`. It must be byte-identical to `@NATIVE_RUNTIME@/tools/swe3_cpu_preflight.py` (see [When attached evidence projects](#when-attached-evidence-projects)).
5. Install the rendered unit from the template, then run `systemctl --user daemon-reload`.
6. Start the timer: `systemctl --user start forge-swe3-cpu-preflight.timer`.

Roll back in the reverse order, with the timer stopped throughout:

1. Stop the timer and wait for the service to go inactive, as in deploy step 2.
2. Restore the template. Restore the previous `ExecStart`, which carries the `/usr/bin/flock --nonblock --conflict-exit-code 0 @CPU_WORKER_ROOT@/worker.lock` prefix. Run `systemctl --user daemon-reload`.
3. Restore the script.
4. Restore the runtime.
5. Start the timer.

The lane policy stays `enabled: false` throughout.

### Entry points

All entry points are Python. There is no managed-controller CLI and no service template for the managed worker.

| Entry | Purpose |
| --- | --- |
| `tools/swe3_cpu_preflight.py DETAIL OUTPUT [--jobs N] [--active-only]` | Ordinary check used by the existing unit. |
| `tools/swe3_cpu_preflight.py DETAIL OUTPUT --lane-policy POLICY [--active-only]` | One bounded optional-lane cycle. |
| `tools/swe3_cpu_preflight.py DETAIL OUTPUT --reader attach --report SHA256` and `--reader detach` | Pin or clear the prepared order's reader. |
| `tools/benchmark_heterogeneous_preflight.py` | Offline paired comparison. |
| `swe3_order.prepare(..., preflight_root=ROOT)` | Prepare a bound order. |
| `swe3_phase` with `--private-preflight` | Run a stage on a bound order. |
| `swe3_preflight_cohort.enroll_cohort`, `reserve_attempt` | Managed enrolment and reservation. |
| `swe3_preflight_service.start_gated`, `stop_gated`, `settle_gated` | Managed start, stop and settlement. |
| `swe3_preflight_selection.select_gated` | Managed selection. |
| `swe3_preflight_progress.change_reader` | Library form of the reader commands. |

The hidden `--managed-wait` argument is the managed worker's own entry. It is valid only inside the transient unit that `start_gated` creates.

### Results and exit codes

| Command | Result | Exit |
| --- | --- | --- |
| Ordinary check | `PASS` or `FINDINGS`, printed with the row count and report digest. | 0 |
| Ordinary check | Lock busy, or `--active-only` on a finished order. No output. | 0 |
| Ordinary check | Path, namespace, runtime or input refusal. | 2 |
| Lane cycle (JSON on stdout) | `DISABLED`, `RESOURCE_SAMPLE_UNAVAILABLE`, `MEMORY_HEADROOM`, `CPU_RESERVATION`, `CPU_PRESSURE`, `NO_ACTIVE_WORK`, `LEASE_BUSY`, `QUARANTINED`, `NO_READY_CHECKPOINTS`, `BACKLOG`, `PASS`, `FINDINGS`, `CANCELLED` | 0 |
| Lane cycle (JSON on stdout) | `FAILED`, `VERSION_CONFLICT`, `TIMED_OUT`, `FAILURE_LEDGER_INVALID` | 2 |
| Reader command | The new reader state as JSON. | 0 |
| Reader command | Refusal: wrong digest, unverifiable binding, or incomplete cleanup. | 2 |
| `swe3_phase --private-preflight` | `SWE3_PRIVATE_PROGRESS_UNAVAILABLE` on stderr. | 2 |

For `swe3_phase --private-preflight`, a refusal at entry changes no progress file. If the binding is lost after the stage has started, the stage records `BLOCKED` where the binding still allows a write.

Admission refusals mean the following:

- `MEMORY_HEADROOM`: available memory, the lower of `MemAvailable` and the factory's own sample, is below `minimum_available_mib`.
- `CPU_RESERVATION`: `workers` exceeds either the affinity core count or the host cores minus `reserved_cores`.
- `CPU_PRESSURE`: the one-minute load average is at least the host cores times `maximum_load_fraction`.

A managed attempt settles as one of the following:

- `PASS` or `FINDINGS`: a complete report.
- `BACKLOG`: checks remain for a later attempt.
- `NO_READY_CHECKPOINTS`.
- `FAILED`.
- `VERSION_CONFLICT`.
- `STAGE_BUSY` (see below).
- `INTERRUPTED`: the worker did not exit cleanly, or a stop was requested.
- `UNSENT_EXPIRED`: the reservation expired before the unit was started.

`settle_gated` returns `UNRESOLVED` while termination or expiry is not yet proven. Every settled attempt, `STAGE_BUSY` included, counts against the signed `attempts`, `checks` and `elapsed_ms` limits.

**`STAGE_BUSY`.** A live native stage holds `acceptance.lock` for its whole run. The managed worker needs that lock, without waiting, for its final consistent snapshot. The worker also settles `STAGE_BUSY` when a native publication holds the progress commit lock longer than the 1.5 s handoff at a fence during the checks. The reason names the lock:

- `PREFLIGHT_NATIVE_STAGE_BUSY:acceptance.lock`: a stage was running at the final snapshot, including a stage that started after the checks finished.
- `PREFLIGHT_NATIVE_STAGE_BUSY:cpu-preflight-progress.lock`: a native publication held the commit lock past the handoff.

In both cases the worker claims no report and exits 0. If the progress commit lock is still held past the handoff at the final result publication, the worker publishes no result and exits with an error, and the attempt settles `INTERRUPTED`. The result records `checked`, `cached` and `pending` as 0, but those counts describe the claimed report only. Checks that finished before the busy fence stay cached on disk under `OUTPUT/<order>/checks/`, and the next attempt reports them as `cached`.

Settlement also needs `acceptance.lock`. While the stage runs, `settle_gated` raises `SWE3_PRIVATE_PROGRESS_UNAVAILABLE` (`Busy`); retry after the stage ends. The next attempt reuses the cached checks. The settlement chain has no refund step, so a busy attempt is not refunded. Plan the `attempts` limit to cover the stages expected during the cohort window.

The managed fences wait up to 1.5 s for the short progress commit lock. Native publications hold that lock only while they replace `status.json` and `floor-progress.json`.

### Quarantine

The lane keeps a sealed ledger at `OUTPUT/last-failure.json` with three fields:

- `input_version`: covers the `detailed-design` path, the policy values, and the name, inode, size and mtime of every stage file.
- `failures`.
- `attempt`.

`FAILED` and `TIMED_OUT` increment `failures` for the same `input_version`. Once `failures` reaches `maximum_failures` (default 3, allowed 1–10), every cycle returns `QUARANTINED` and does no work. Only cycles that read the ledger change it. Before quarantine, such a cycle resets the count to 0 unless it ends `FAILED` or `TIMED_OUT`. Cycles that return before the ledger is read neither reset nor increment it: the admission refusals (`DISABLED`, `RESOURCE_SAMPLE_UNAVAILABLE`, `MEMORY_HEADROOM`, `CPU_RESERVATION`, `CPU_PRESSURE`), `NO_ACTIVE_WORK`, `LEASE_BUSY`, and the early `FAILED` results for a managed output namespace or an invalid evidence path (`PREFLIGHT_EVIDENCE_PATH_INVALID`). Once quarantined, no cycle runs, so only a changed `input_version` (a new, changed or removed stage file, or a changed policy) or removing the ledger resumes work. An unreadable ledger, or one with a bad seal, returns `FAILURE_LEDGER_INVALID` with exit 2.

To clear a quarantine without changing inputs, inspect the failing attempt that the ledger's `attempt` field names, `OUTPUT/attempts/<attempt>.json`. Then remove the ledger while holding the worker lock, so that no cycle reads it at the same time: `flock --nonblock ROOT/worker.lock rm -- ROOT/preflight/last-failure.json`. A non-zero exit means a cycle holds the lock; retry later. No unit in this change runs the lane form. The existing timer runs only the ordinary check, which keeps no ledger.

### On-disk layout

Ordinary lane under `ROOT`:

- `worker.lock`
- `preflight/last-failure.json`
- `preflight/attempts/<uuid>.json`: immutable attempt records.
- `preflight/<order>/checks/<key>.json`: cached sealed checks.
- `preflight/<order>/<input>.json`: sealed reports.
- `preflight/<order>/latest.json`: the version 2 pointer to the completed attempt.

Bound native order under `PARENT/orders/<work order>/detailed-design`:

- `order.json`, whose sealed `preflight` binding records the paths and directory identities.
- `acceptance.lock`: held by a running stage.
- `cpu-preflight-progress.lock`: the progress commit lock.
- `cpu-preflight-reader.json`: the sealed reader state with the pinned pointer.
- `status.json` and `floor-progress.json`.

Managed root `PARENT/forge-het-managed-<32 hex>/`:

- `worker.lock` and `preflight/`.
- `managed-cohort.json`, `managed-cohort-state.json` and `.managed-cohort-bootstrap.json`.
- Per-attempt `attempt-<n>-managed-{launch,worker,invocation,stop-request,stopped,result,settlement,selected}.json`.
- Transient `.*.stage` files during commits.

Each of `PARENT`, `orders`, `detailed-design`, the worker root and `preflight` must be mode exactly 0700 and owned by the service user. Progress writes in `detailed-design` go through a `.progress-<32 hex>` temporary file that is renamed into place. A crash between creation and rename can leave one behind. Such leftovers are never read; remove them only while no stage, worker or reader command runs on the order.

### Authority folder contract

The managed controller reads `PARENT/authority/`, a sibling of `orders` and the worker root. It snapshots these files at reservation:

- `manifest.json`: the signed cohort manifest, including the limits.
- `worker.yaml`: the worker policy. It must have `enabled: true`.
- `<grant>.json` and `<grant>.sig`.
- `allowed-signers`.
- The AFO policy file named by the caller.
- The optional `revoked.txt`.

`operations.json` and `operations.lock` hold the operations epoch. The AFO policy file may not use one of these reserved names. Any change to a snapshotted file refuses further effects with `PREFLIGHT_EXECUTION_AUTHORITY_CHANGED`.

### One-way binding and asymmetric disable

**One-way binding.** An order prepared with `preflight_root` carries the binding inside its sealed `order.json`. Removing the binding changes `order_sha256`, which invalidates every checkpoint. Consequences:

- Stages on a bound order must use `--private-preflight`.
- An unbound stage run refuses a bound order.
- `swe3_order.launch` refuses `preflight_root` (`swe3_order.py:292`).

To stop using CPU evidence on a bound order, detach its reader. The binding stays.

**Asymmetric disable.** Disabling stops new work but does not detach evidence that is already attached.

- **Ordinary lane.** `enabled: false` in the lane policy returns `DISABLED` on the next cycle. A running cycle ends `CANCELLED` at its next boundary.
- **Managed worker.** `enabled: false` in `authority/worker.yaml` refuses new reservations with `PREFLIGHT_COHORT_POLICY_DISABLED`. A running attempt fails at its next fence because the snapshot changed. `stop_gated` stops a running attempt at once.

In both cases, run `--reader detach` to clear the attachment from `status.json` and from the older rows in `floor-progress.json`.

### When attached evidence projects

An attached report changes nothing in the native acceptance path. The stage shows it in `status.json` and `floor-progress.json` as a `cpu_preflight` summary of the report digest, the operation count and the finding count. `Progress.project` adds that summary for the current operation only when all five conditions hold. Otherwise it adds nothing, without an error.

1. **Running specification step.** The order is bound, and `status.json` shows stage `specification`, state `RUNNING`, with the same unit and operation as the stage's candidate.
2. **Current reader.** The reader state is enabled, and its generation equals the generation the stage read when it formed the candidate. An attach or detach during the step stops projection for that step.
3. **One owner, one row.** Exactly one unit in the order owns the operation, and it is the candidate's unit. The attached report has exactly one `operation-specifications` row for the operation, and that row's input digest equals the candidate's checkpoint receipt.
4. **Unchanged checkpoint.** The live `operation-specifications` checkpoint for the unit and operation still has the candidate's receipt digest.
5. **Same runtime.** For an ordinary attached report, every runtime fingerprint in the report equals the fingerprint of the runtime the stage runs. When the report has a diagram row, the pinned PlantUML JAR must be present and its digest must equal the report's. A managed report gets the same runtime comparison each time it is presented, against the signed toolchain's JAR digest, together with its order and input receipt. Presentation also verifies the signed toolchain (`verify_toolchain`) on every call, whether or not the report has a diagram row, and requires the authority snapshot to be unchanged, the grant and the cohort manifest to be unexpired, and the operations epoch to be `RUNNING` at the manifest's epoch. Any failure there projects nothing.

Condition 5 sets a deployment precondition. The ordinary worker fingerprints its own file, `@CPU_WORKER_ROOT@/swe3_cpu_preflight.py`. The stage compares that fingerprint with `@NATIVE_RUNTIME@/tools/swe3_cpu_preflight.py`. The worker's script copy must therefore be byte-identical to the runtime's `tools/swe3_cpu_preflight.py`. If it differs, every report it writes can be attached, but none projects.

Every runtime redeploy that changes a fingerprinted file stops all existing attachments from projecting. The fingerprinted files are `heterogeneous_preflight.py`, `swe3_design.py`, `swe3_diagrams.py`, `swe3_phase.py`, `swe3_sources.py`, `swe3_tasks.py` and `structured.py` under `factory/python/forge_factory/lrtx`, and the preflight script. The same applies to a changed PlantUML JAR for reports with diagrams. After such a redeploy, let the worker produce a new report on the new runtime, then attach it with `--reader attach --report SHA256` (or select it again with `select_gated` for a managed cohort).

### Native watchdog gaps and `NATIVE_GAP_DEFERRED`

When a native pilot or module run fails on a watchdog event, the qualification admission tick (`tools/swe3_qualification_admission.py`) writes `offline_gap.json` for the stalled step and moves a `RUNNING` status to `BLOCKED`. On a bound order it does this inside the progress transaction, which verifies the sealed binding and then waits for the progress commit lock. If the binding cannot be verified, the commit lock file cannot be opened, or `status.json` cannot be read safely, the tick replaces nothing. It prints a `NATIVE_GAP_DEFERRED` JSON note on stderr and returns `NATIVE_GAP_DEFERRED`.

This state is not transient. Lock contention never causes it, because the transaction waits for the lock. The same checks fail on every later tick, so the tick defers again each time and the gap stays unrecorded until an operator repairs the binding. Check, in this order:

1. The mode and owner of `PARENT`, `orders` and `detailed-design`: each must be 0700 and owned by the service user. The transaction checks only these three directories. Restoring them repairs the binding.
2. `cpu-preflight-progress.lock` in `detailed-design`: it must exist as a regular file, not a symlink, owned by the service user with no group or other permission bits. If it was removed or replaced, recreate it as an empty file with mode 0600.
3. `order.json` and `status.json` in `detailed-design`: each must be a regular file, not a symlink, owned by the service user and not group- or world-writable. Restoring owner and mode repairs them.
4. `order.json`: its seal and its `preflight` binding must be intact, and the directories must be the ones it records, at the paths it records. A directory moved by rename keeps its identity but fails the sealed path; moving it back repairs the binding. A copied or recreated directory has a new identity and cannot be repaired in place, because the identities are sealed in `order.json`. Prepare a new order for that work order instead.

`floor-progress.json` has the same owner and mode requirement, but it is read only after the gap and the `BLOCKED` status are written. If that read fails, the tick still reports `NATIVE_GAP_DEFERRED`, but the gap and status are already in place, so the next tick finds nothing to record and does not defer again. Repair the file so later progress writes succeed.

### Platform assumptions

- **Kernel and filesystem.** Linux only. The code uses `flock(2)`, directory file descriptors with `O_NOFOLLOW`, `/proc/self/fd`, `pidfd`, `memfd_create` with file seals (the PlantUML JAR), and `timer_create` on `CLOCK_REALTIME` and `CLOCK_BOOTTIME` through libc.
- **Python.** Python 3.12, which needs `os.memfd_create`.
- **Managed worker.** A reachable systemd user manager at `/run/user/<uid>/bus`, used through `/usr/bin/busctl`, and cgroup v2 under `/sys/fs/cgroup`. Each transient unit uses `KillMode=control-group`, `SendSIGKILL`, `RuntimeMaxSec` and `MemoryMax`. Placement is by CPU affinity, because the user cgroup on Omniverse2 does not delegate the `cpu` controller (see [Resource limits on Omniverse2](#resource-limits-on-omniverse2)).
- **Renderer.** A Java runtime and the pinned PlantUML JAR.
- **KPI unit.** `/usr/bin/flock`.

### Resource limits on Omniverse2

The systemd user manager on Omniverse2 delegates only the `memory` and `pids` controllers. `/sys/fs/cgroup/user.slice/user-<uid>.slice/user@<uid>.service/cgroup.controllers` and its `cgroup.subtree_control` both read `memory pids`. Units under the user manager therefore get no `cpu.weight`, `cpu.max` or `io.weight` files. This was checked read-only on 2026-12-19.

What this means for the units this change touches:

- **Enforced:** `MemoryHigh` and `MemoryMax` on `forge-qualification.slice` and on `forge-swe3-cpu-preflight.service`. Each managed transient unit sets only `MemoryMax`, and it runs in `app.slice`, not in `forge-qualification.slice` (`swe3_preflight_systemd.start`), so the slice's limits do not cover it.
- **Not enforced:** `CPUWeight`, `CPUQuota` and `IOWeight` on the slice and on the preflight service. systemd accepts and shows them, but without the controllers they have no effect.

Enforcing them needs `Delegate=cpu io` (or `Delegate=yes`) on the system's `user@.service`, which is an owner and root action outside this change. Until then, CPU isolation comes only from what the code and the unit do themselves:

- **Ordinary check (the existing timer unit):** `Nice=10` and `--jobs 12`. It has no core pinning and no load or memory admission. Omniverse2 runs with `kernel.sched_autogroup_enabled = 1`, and a systemd service starts its own session and therefore its own autogroup. `Nice=10` then ranks only the threads inside that service's autogroup against each other. It does not lower the service's CPU share against other sessions on the host.
- **Lane cycle (`--lane-policy`):** admission refuses with `CPU_RESERVATION` when `workers` exceeds the process's CPU affinity or the host cores minus `reserved_cores`. It refuses with `CPU_PRESSURE` when the one-minute load average is at least the host cores times `maximum_load_fraction`, and with `MEMORY_HEADROOM` on low memory. It sets no affinity or nice value of its own. It inherits those of its caller.
- **Managed worker:** core pinning to the signed `cpu_ids` through the transient unit's `CPUAffinity`, which the controller verifies with `sched_getaffinity` on the worker's PID. It refuses with `PREFLIGHT_SERVICE_CPU_RESERVATION` when the `cpu_ids` are not all in the controller's affinity, exceed `workers`, or leave fewer than `reserved_cores` free, and with `PREFLIGHT_SERVICE_CPU_PRESSURE` on load average. It also checks a memory reservation and sets `MemoryMax` on the transient unit.

None of these uses the kernel pressure-stall (PSI) files. The CPU guard is the one-minute load average. Nothing in this change limits disk I/O, so a heavy writer elsewhere on the host can still slow the worker's `fsync` calls.

The slice and service values are not in conflict. `forge-qualification.slice` (CPUQuota 1600 %, MemoryHigh 64G, MemoryMax 84G) comes from `deploy/systemd/afo/forge-qualification.slice`, added on `main` by `52c0534a`. `forge-swe3-cpu-preflight.service` (CPUQuota 1200 %, MemoryHigh 48G, MemoryMax 68G) comes from its own template. On 2026-12-19 the installed slice matched `main`'s template exactly. The installed service matched `main`'s template except for the rendered `@...@` values in `ExecStart`, `Environment` and `ConditionPathIsDirectory`. It still carries `main`'s outer `flock`, because this change has not been deployed. Neither installed file had been modified since 2026-12-16. The tracked templates are authoritative. This change alters only the service's `ExecStart` and no limit value.

### Native replay fixture on Omniverse2

In this section, `B` is the qualification root that holds the fixtures. On Omniverse2 it is `/mnt/data/forge-c-egm-qualification-20261218`; on another host, set it to that host's root. The other paths are relative to `$B`.

The original render fixture sealed loop10-only `architecture` and `source` paths, so on Omniverse2 the worker refuses it with `SWE3_NEEDS_SEALED_SWE2_ACCEPTANCE`. The relocated copy is `$B/scratch/composed-native-fixtures/render-omniverse2/HETEROGENEOUS-CPU-PREFLIGHT-R24-RENDER/detailed-design`, with order `bc7f17bf1a0c860c7ed753e985f7ac1e5e88dba7b310140b221eff9240ae0ffe`.

The relocation changes only:

- the two paths;
- the order seal;
- the order binding of each of the five checkpoints.

Every checkpoint's evidence body and the accepted input receipt `559391bf…1ddd` stay the same. The builder refuses if the Omniverse2 architecture resolves to a different receipt. The original fixture is unchanged. Build it with:

```bash
B=<qualification root>   # /mnt/data/forge-c-egm-qualification-20261218 on Omniverse2
OLD=$B/scratch/mode0700-tests/composed-native-fixtures/render/HETEROGENEOUS-CPU-PREFLIGHT-R24-RENDER/detailed-design
ARCH=$B/scratch/grouped-fixture.c7J7Ds/inputs/WO-F014-SWE2-TIMM-20261211-19/architecture
NEW=$B/scratch/composed-native-fixtures/render-omniverse2
umask 077 && mkdir -p "$NEW" && PYTHONPATH=factory/python python3 -B - "$OLD" "$ARCH" "$NEW" <<'PY'
import shutil, sys
from pathlib import Path
from forge_factory.lrtx import swe3_order, swe3_phase, swe3_tasks as tasks
from forge_factory.lrtx.swe3_handoff import accepted_architecture
from forge_factory.lrtx.swe3_sources import open_sources

archive, architecture, target = Path(sys.argv[1]), Path(sys.argv[2]).resolve(strict=True), Path(sys.argv[3])
archived = swe3_order.load_order(archive)
source = architecture.parent.parent / accepted_architecture(architecture)["source"]["order"] / "workspace"
if open_sources(architecture, source)["handoff"]["receipt_sha256"] != archived["input_receipt"]:
    raise SystemExit("accepted input receipt differs")
detail = target / archived["work_order"] / "detailed-design"
(detail / "stages").mkdir(mode=0o700, parents=True)
body = {key: value for key, value in archived.items() if key != "order_sha256"}
body.update(architecture=str(architecture), source=str(source))
order = {**body, "order_sha256": tasks.identity(body)}
tasks.save(detail / "order.json", order)
for name in ("status.json", "floor-progress.json"):
    shutil.copyfile(archive / name, detail / name)
for path in sorted((archive / "stages").glob("*.json")):
    record = tasks.read(path)
    evidence = swe3_phase.checkpoint(archive, archived, record["scope"], record["step"])
    swe3_phase.checkpoint(detail, order, record["scope"], record["step"], lambda: evidence)
print(detail, order["order_sha256"])
PY
```

Set `FORGE_HET_NATIVE_FIXTURE` to the printed directory. The managed fixtures also need:

- `FORGE_HET_NATIVE_REVIEW_FIXTURE=$B/scratch/mode0700-tests/composed-native-fixtures/review/HET-DETACH-ISOLATED-PREPARE/detailed-design`;
- `FORGE_HET_NATIVE_REVIEW_ARCHITECTURE=$ARCH`.

Run them with the qualification Python 3.12 environment and `FORGE_DATA_ROOT` set to the root that holds the pinned PlantUML JAR.

These tests skip, and say why, when their prerequisites are missing:

- The managed tests in `test_swe3_preflight_execution.py`, `test_swe3_preflight_selection.py` and `test_swe3_preflight_service.py` skip without a reachable systemd user manager. The execution tests also skip without `FORGE_HET_NATIVE_FIXTURE`.
- The native tests in `test_heterogeneous_preflight.py` skip without `FORGE_HET_NATIVE_FIXTURE` or `FORGE_HET_NATIVE_REVIEW_FIXTURE`. The native cancellation rehearsal also skips without a user manager. `test_swe3_preflight_cohort.py` skips native order preparation without `FORGE_HET_NATIVE_REVIEW_FIXTURE`.
- The KPI lock test skips without util-linux `flock`, and one `test_swe3_design_run.py` case skips without the pinned PlantUML renderer.

A qualification run must report zero skips in these files. `FORGE_HET_NATIVE_REVIEW_ARCHITECTURE` does not cause a skip: without it, the review fixture's sealed architecture path is used, which fails on a host where that path does not exist. The `test_swe3_design_run.py` stage tests replace `stage_scope` with a no-op, so they do not exercise a bound order; the bound-order cases are in `test_heterogeneous_preflight.py`.

## Qualification history

The subsections below record evidence in the order it was produced. Each test count and digest belongs to the source revision named in its paragraph, not to the current head.

The original branch passed 576 targeted tests and all 15 static design checks. Three paired local replays of a five-check fixture produced identical sealed receipts; the fixture included an archived native PlantUML view. The 16 GiB policy correctly deferred each trial on the smaller workstation. A private 4 GiB policy copy allowed the positive control. On that control, median evidence latency was 1.623 s for the existing preflight and 2.084 s for the candidate. The original observation window had no completed handoffs. Factory throughput, tail latency and mixed GPU interference remain unmeasured. LLVM MC/DC remains unverified with the current workstation toolchain.

The first scoped review tree passed 573 targeted tests and all 15 static design checks. The tests covered preflight, staged SWE.3, task recovery and release packaging. CPU/NPU model-profile tests belong to the separate original branch. The scoped test report SHA-256 is `1bf4e08b8349396cf2c1dbe192cd2a6178e88fec4a6dbebbfa1e4e43870687ff`.

Aggregate proof references:

- HET-R0 test report: `76fb2db95072a394ede56a5da33fe3c28191ab4738c2084dd4f96fa6fa80b55a`. This is the private 576-test JUnit digest. It is recorded in `docs/designs/forge-c-heterogeneous-qualification-evidence.md` (line 8) on PR #59's branch, `origin/experiment/self-optimize-m0-20261216`, for example at commit `df40ad20`; that file is not in this tree. An earlier copy in this document dropped three characters.
- Deterministic replay report: `e91a3d62433e4f5884bea59173cc586267a228590fa78c2f8d25f3148981532b`.
- Disable rehearsal: `48c7065bee9218d0fc727770d20818db0624daef143021f8a3d96affdfc7e406`.

The raw fixtures and logs stay in the authorized private replay store.

### HET-R0 reproduction

The December 17 isolated replay pinned PR #60 at `271db3060cb5220bfccdb814c433ea77b08a303b` and PR #58 at `a22e48c5a3c0584017623fc764a9115f74cbce5b`. The sealed fixture order `38fc19eaf992964e5b6d1c1cd3d076a55d20a151d13a3af169dcafa2641e0fb0` reused the same accepted input receipt and five native checkpoints, including PlantUML.

| Check | Result | Report SHA-256 |
| --- | --- | --- |
| Default policy | `DISABLED`, zero model calls. The requested worker directory remained absent. | `48c7065bee9218d0fc727770d20818db0624daef143021f8a3d96affdfc7e406` |
| Enabled 16 GiB guardrail | All three lane trials deferred at `MEMORY_HEADROOM`. The original preflight passed the five checks each time. | `0d746ea08ce6dfb4741101780ec25c894f793750d6baf17e1f08ea30a52d82af` |
| Isolated 4 GiB positive control | All three pairs gave the same `aa08687870adabffb97456c0994a01d45993909ea82041b96cbda077f308f2c3` receipt. The lane used three cycles of up to two checks. Original and lane median times were 1.257 and 1.565 s across three pairs. | `2fc266a8171663358c0f1bc962c360f0a5bec9f6b4422b83dd93aaa8f35889a6` |
| Scoped regression | 573 passed with zero failures, errors or skips. The repository static design check passed all 15 assertions. | `3b09d79c3e35bbd62eedf5e5d47329f15ef4c340a8b2e74c64bd80b8c7d5e638` |

Use the benchmark command below with the sealed five-check fixture, pinned PlantUML `plantuml-asl-1.2026.8.jar` (`796e464ece7c2d4ea1d6b75b26603f703bd1032c6e728940d3131963db76441d`) and three repeats. Keep the 16 GiB guardrail for the first arm. For the private positive control only, set `minimum_available_mib: 4096` and `checks_per_cycle: 2` in the enabled policy copy. The comparison records no accepted-artifact throughput.

A local transient systemd test stopped an isolated parent and a blocked child in the same cgroup in 4.452 s under a three-second runtime and one-second stop timeout. An unrelated process survived. The report SHA-256 is `24f4f98da42b1261813e3854672737a16a74c980c9ba30e36d30eca9bdd3e4a4`.

### Worker interruption and checkpoint reuse

Run the sealed native replay with at least one operation checkpoint followed by a single PlantUML checkpoint and the same pinned toolchain. The test substitutes a blocked diagram child only inside a private user unit. It exercises automatic timeout and explicit stop against the real PR #60 worker. Each case checks that the worker and child exited, an unrelated process survived, the worker lock was released and no completed report was published. The next invocation runs the real renderer and verifies byte-identical retained checkpoints and a receipt equal to an uninterrupted reference.

```bash
FORGE_HET_NATIVE_FIXTURE="$ISOLATED_DETAIL" FORGE_DATA_ROOT="$PINNED_TOOLCHAINS" \
  PYTHONPATH=factory/python python3 -m pytest -q \
  factory/python/tests/test_heterogeneous_preflight.py -k native_worker_termination
```

Both cases retained four checkpoints and rendered the remaining diagram on restart, yielding receipt `aa08687870adabffb97456c0994a01d45993909ea82041b96cbda077f308f2c3` with zero model calls. All 575 tests in the scoped suite passed, including both native interruption cases. The JUnit SHA-256 is `30b9768881f5a513653f7e0a7c1ab963878108f8b4645bb6e958ece187a40e5b`. Managed native launch, durable cohort accounting and same-order reader detachment remain in integration review.

### Same-order detachment failure reproduction

The December 17 replay used `0ff819897da04ce88623a27946d920eb08465fb4`, the same isolated five-check order, and the 4 GiB positive-control policy. It reproduced a gap between stopping the worker and withdrawing the attachment from the native progress view. The environment-selected `inspection_evidence` lookup used here has since been removed. Evidence now reaches progress only through the bound order's pinned reader (`Progress.project` and `publication_attachment`).

1. Publish the complete five-check receipt from the isolated worker. With `FORGE_SWE3_CPU_PREFLIGHT_DIR` set only in the replay process, call `inspection_evidence` using the order seal and both checkpointed operation-specification receipts. The lookup attaches the sealed result for both operations. Invoke the native specification progress publisher with that attachment.
2. Set `enabled: false` in the same private worker policy and run another cycle. The worker reports `DISABLED`. The same lookup still returns the prior receipt, and the native specification progress publisher still writes the attachment for the same order.
3. Clear the variable in the replay process and publish construction progress. The new `status.json` has no attachment. The older specification row in `floor-progress.json` still carries it.

All five checkpoint envelopes remained byte-identical. The replay recorded zero model calls and zero Fabro dispatches. Its operator evidence SHA-256 is `9e0ce18adb33ecc2820c8391a9b6177e8e79865e3eb8dab5ed9b496e0612adb8`. HET-R1 acceptance requires detachment from both progress files on the same order, including older rows, with the sealed checkpoint and Inspector input digests preserved.

### Native Inspector baseline fixture

Run the staged Inspector fixture against a sealed private archive with a complete first unit and its accepted upstream architecture and SWE.1 source. The architecture override lets an isolated copy resolve files from the private replay directory. The test verifies that the accepted input receipt, criteria and unit inventory equal the archived values. It executes native intake, then runs the actual grouped detailed-design stage twice from the same pre-review state. An offline transport stub supplies negative fixture replies using exact excerpts from the actual packet. Both arms must invoke item and set inspection, produce identical packets and negative verdict receipts, and preserve the order, graph and TOML identities.

```bash
FORGE_HET_NATIVE_REVIEW_FIXTURE="$ARCHIVED_DETAIL" \
FORGE_HET_NATIVE_REVIEW_ARCHITECTURE="$COPIED_ACCEPTED_ARCHITECTURE" \
FORGE_DATA_ROOT="$PINNED_TOOLCHAINS" PYTHONPATH=factory/python python3 -m pytest -q \
  factory/python/tests/test_heterogeneous_preflight.py -k native_staged_inspector_fixture
```

The December 17 prepared-order rehearsal captured 85 item packets and one set packet in each baseline execution. Both produced identical packet-sequence and negative-review checkpoint digests, with zero network calls. Rehearsal record SHA-256 `cc3d661a453fe5a6b412a3f11d2c55451e9b623b08e8aea5caf85a5aea4a0089`. Reader-state equivalence and authenticated native launch remain integration checks.

The paired fixture ran in the 576-test regression with zero failures, errors or skips. All 15 static design checks passed. JUnit SHA-256 `203caf093835fefd44e978d51fe50dbd8202743c4ca8a9ea96ae77cfa8ca6976`. The worker also checked the rehearsal unit's 24 operation envelopes using the private 4 GiB policy and the regular 16-check cycle limit. Its first cycle returned `BACKLOG` with eight checks pending and no pointer. Its second reused all 16 cached checks and published a complete passing receipt with zero model calls. The order and receipt evidence SHA-256 is `340a269658426c28cda2f8609b19d5bd6269bc8e1f25630165ce2e81540c508a`.

### Worker publication failure reproduction

The December 17 replay pinned PR #60 at `f5dad1dd11c84e194cec2aef0910de124bfa1265` and reused the sealed five-check fixture, including the native PlantUML view. Under the private 4 GiB policy the probe exited the worker with code 73 immediately before it wrote its attempt record. The original code had already written `latest.json`. The native evidence lookup attached specification results for two operations even though the attempt directory contained zero records.

Restarting the same worker reused all five cached checks, kept the `aa08687870adabffb97456c0994a01d45993909ea82041b96cbda077f308f2c3` report and rewrote an identical pointer. Five checkpoint envelopes retained identical bytes. The two invocations recorded zero model calls and performed zero Fabro dispatches. Evidence SHA-256 is `f0e5447243fd601689310c5693a58da3185ae1b7461bfa6b0180e0036c70b145`. The reproduction establishes the need to verify a completed attempt before selecting the report for the native progress view.

The optional lane now records the sealed attempt before publishing a version 2 selection pointer. The Inspector progress lookup verifies that pointer against the exact completed attempt and report. Run the native fixture with `FORGE_HET_NATIVE_FIXTURE` and pinned toolchain inputs as above, and select `native_worker_exit_before_attempt`, `preflight_selection_requires_exact_completion`, and `offline_comparison_reports_identical_evidence` from `factory/python/tests/test_heterogeneous_preflight.py`. These cases exercise a real worker process exit, the before/after replacement states, reused checkpoint identity, and same-build receipt equivalence. An earlier version 1 pointer remains in offline evidence. A subsequent enabled lane cycle can produce the new pointer for the current tool revision.

An independent audit of `4a1f9c4afe96b845b06362cadb33248836017699` passed all 10 targeted cases, including exact retained-row identity and terminal-order cancellation before selection. The implementation and tests cover isolated process exit and replay. Host power-loss persistence, managed start and stop, cumulative budgets and same-order detach require their separate qualification evidence.

At that same source revision, 585 scoped regression tests and all 15 static design checks passed. The native tests exercised real worker interruption, explicit stop and checkpoint reuse. JUnit SHA-256 `c431f8223f59e6d9560e454acc2ea1f9685feca4454dabd0a08a61dec14f0aff`. Three matched five-check replays produced equal standalone and lane receipts in every pair. The lane used three bounded cycles in each trial and produced receipt `67d6b9918882a9510eb15379ce35ec73503ac8e65b825bd7c1c703f26112d81b`. Comparison record SHA-256 `097d28ea36d2c9719caaf71f809917649ed51270eb956ecd9892ee13212a4d62`.

### Same-order attach and detach

Prepare the private replay with `swe3_order.prepare(..., preflight_root=worker_root)`. The absolute native orders directory and the worker root are owner-only siblings under an owner-only private replay parent. Create the worker root's `preflight` directory before preparing the native order. The order seals the exact paths and directory identities. A native stage on this order uses `--private-preflight`. The private fixture prepares this order from archived accepted inputs and executes the actual staged Inspector path with a deterministic transport stub.

```bash
FORGE_HET_NATIVE_REVIEW_FIXTURE="$ARCHIVED_DETAIL" \
FORGE_HET_NATIVE_REVIEW_ARCHITECTURE="$COPIED_ACCEPTED_ARCHITECTURE" \
FORGE_DATA_ROOT="$PINNED_TOOLCHAINS" PYTHONPATH=factory/python python3 -m pytest -q \
  factory/python/tests/test_heterogeneous_preflight.py \
  -k '(test_native_staged_inspector_fixture_replays_same_packets and bound) or incomplete_projection or invalid_binding'
```

The fixture executes disabled, attached and detached states on one sealed order. It reads both progress files during the first item call, compares each arm's ordered item and set packets and verifies the sealed negative verdict plus the unchanged order, workflow files and starting checkpoints. Additional controls interrupt cleanup, attempt stale publication, run the watchdog and stage failure writers, substitute the worker directory, and exercise refusal of invalid order bindings.

At source `e2a6c0cbffd0e3db0a89893458b75a883bd9c8db`, every arm sent 85 item packets and one set packet. The ordered packets and negative verdict receipts were identical across all three arms. Both progress files showed the selected CPU evidence for the attached item and omitted it in the disabled and detached arms. The worker checked 24 operation envelopes over two bounded cycles with zero model calls. All 622 scoped regression tests and 15 static design checks passed.

| Replay evidence | SHA-256 |
| --- | --- |
| Sealed replay order | `6a2c23b71637d78c1b803f153a50dc98f7e44cf7cdcc21cbf5c8aae879d75ea1` |
| Selected worker report | `815f0d2b904d7ec5d1af4746956ce16803b1f32a5006ba672fe53256d865be16` |
| Ordered Inspector packet sequence | `a423c9e7c00d22885097f296500e0daea980f1da31e0b2cf609b7d6332f42aa0` |
| Sealed negative verdict | `d172402e358a63aa818a7e28370956b2f83f9c3a768ca1e99427096898609af8` |
| Scoped regression JUnit | `6d58fb253e710030d97b59a0e4dce08f0098506104072001e4e650acfeaef17d` |

This verifies the isolated native reader. Authenticated AFO launch, managed worker budget and invocation checks, and mixed-load qualification retain their separate evidence requirements.

### Managed worker reservation

The private reservation code verifies the existing AFO grant, operations epoch and prepared native order. On a dedicated `forge-het-managed-<32 hex>` worker root it records enrollment, then persists the exact first launch intent before a service can start. The reservation charges one attempt, a bounded lifetime including stop grace, and the planned new checks. The storage limit covers the marker, committed state and staged replacement. A retry validates and returns the same open intent. If a replacement is visible and directory sync cannot confirm it, the caller gets an uncertain result and has no launch authority. The isolated test cases cover this condition and abrupt process exit at multiple commit points.

Ordinary preflight and optional-lane writers share the worker lock. The ordinary CLI still exits successfully when the lock is occupied. The paired legacy service template delegates the lock to the worker CLI. The public preflight, lane and benchmark refuse reserved managed destinations. The tests exercise derived directory and report-path substitution. These changes apply to the paired code and template in this draft; the rehearsal ran in a separate local environment.

```bash
FORGE_HET_NATIVE_REVIEW_FIXTURE="$ARCHIVED_DETAIL" \
FORGE_HET_NATIVE_REVIEW_ARCHITECTURE="$COPIED_ACCEPTED_ARCHITECTURE" \
PYTHONPATH=factory/python python3 -m pytest -q factory/python/tests/test_swe3_preflight_cohort.py
```

The reservation has a signed, durable launch intent. Managed service start, invocation and child verification, service terminal settlement, and enforcing the limits on all worker outputs require the following integration increment. Production resource qualification remains subject to its separate scope and authorization.

At source `2cb9c9d25f727ce44e0d9c05a5332c5316dd2000`, the final scoped regression passed 640 tests with no skips. It included signed native reservation, crash and contention controls, both staged Inspector replay fixtures, and both worker interruption and checkpoint reuse variants. An independent audit verified the fixed benchmark paths and the attempt, pointer and failure-ledger write boundaries. Regression JUnit SHA-256 `b316ae476df9fffd480c0befec46c79cebbfca3aa942ea793f96027f1924d2fa`. Independent JUnit SHA-256 `6e24d686c7735f8cd46ea3ac0f36ef44a69c04cacf5d80755c91de49ddaa1f5d`.

### Private managed wait invocation

The version 2 signed manifest reserves the CPU set and memory cap for one private transient service. A durable dispatch claim permits one typed start request to the verified local user manager. Recovery observes that invocation after an uncertain reply and verifies the main process, actual CPU affinity, kernel memory cap, cgroup and holder of the existing worker lock. The worker's wait entry checks authority cutoffs and holds the lease. Its output stays empty.

The stop request fences the verified invocation under the existing operations and native locks. The controller signals that process through its Linux pidfd. Terminal evidence requires the retained invocation and original cgroup drainage. A same-name replacement or an unloaded unit with missing terminal identity leaves the stop unproved. The awake-host runtime timer and the cooperative UTC and boot-relative cutoffs have separate tests. A hard absolute execution deadline across suspension or manager failure remains a prerequisite for checker execution.

The private tests use temporary owner grants and a local user manager. The ordinary preflight lane continues through its existing entry. Integration with budgeted checker execution, report publication, cumulative restart accounting and signed native launch remains subject to their own evidence. The managed tests generate no model requests and authorize no live service changes.

Source `920998837731c576c6d9489e607523529ae0788c` passed 663 regression cases without failures or skips, including the native interruption, replay and Inspector-equivalence fixtures. JUnit SHA-256 `064fcb7cbbf44ad6952d7e14a0dbd1ff69785d4ee466f0a3716e1790cb72dd9a`. The 41 AFO service and line startup cases passed with their default data-root configuration. All 15 static design checks passed. Independent correction verification exercised real lost-ack recovery, same-name replacement and lock contention at the final source. Independent JUnit SHA-256 `986b3f7151830ad0453cf4db6919a47a35e409b296ce3a80230d8b354985173c`. [Stage 9 review and reproduction](https://github.com/jnsagai/forge-c/pull/59)

### Absolute expiry of the private wait process

The version 3 signed cohort anchors its UTC and boot-time limits at reservation and verifies the same zero-offset time domain at dispatch and binding. The worker installs two Linux one-shot timers before it takes its lease. The timers send `SIGKILL` to the worker process only. A PlantUML Java child is not signalled by them. The manager kills the unit's control group when the main process exits, and the renderer has its own 100-second subprocess timeout. While the manager is unavailable or the host is suspended, the child can outlive the cutoff. Settlement keeps the attempt reserved until the original cgroup drains. The worker reads both timers back and records the readback against the sealed cutoffs, and the controller observes both timer configurations on the verified main PID before writing the invocation receipt. Systemd retains the relative timeout and the existing process-group cleanup behavior. Earlier signed manifest formats remain supported.

The guest power and clock-step fixture qualifies the underlying kernel mechanism. The native managed-worker fixture checks that a stopped worker receives the timer signal before the manager runtime timeout, that the original invocation is retained and that its cgroup drains. Physical reaping may wait for host resume or manager recovery. Missing proof keeps the attempt reserved. The managed entry still performs zero checkpoint checks and produces no Inspector attachment. [Deadline contract and evidence](https://github.com/jnsagai/forge-c/pull/59)

Source `2c54c9dc1534e6398ca9e1d3474b84624a26e67c` passed all 673 scoped tests, 41 AFO service and line startup tests, and all 15 static design checks. Scoped JUnit SHA-256 `1ea1ea51f1df31d94c04517b3b3614a67f83884d5249e0b893cf50d0e804c266`. The independent audit passed all 45 focused cases and all three extra controls. Its real signed worker exited on SIGKILL 291.916 ms before the earliest manager runtime cutoff and the original cgroup drained. Audit JUnit SHA-256 `45fcb2f60297af4343234f942b8dbe27365f0904e30c2d74e17bc1091d12ecf6`. This qualification enables the next isolated checker implementation step under its own signed budgets and evidence requirements.

### Private managed checker and cumulative restart accounting

The version 4 signed manifest enables the existing deterministic checker inside the verified local worker. It binds the Java executable and PlantUML JAR and keeps separate controls and an immutable settlement for each attempt. The worker checks its current lease, signed authority, reader generation and both deadlines at each effect. The storage allowance includes retained evidence, stages and enough reserved bytes to close the attempt even when evidence space is exhausted.

The same native order completed five checks across two managed invocations. The first completed three. The second reused those three results and completed the last two. The resulting deterministic report matched the ordinary offline reference byte for byte. The controller recovered a durable settlement after unit unload and established closure of a cancelled worker and its owned Java process. A change to the complete checkpoint snapshot produces a version conflict.

The worker and its settlement leave the report private. The owner can separately select an eligible settled result for the private reader. [Execution review and reproduction](https://github.com/jnsagai/forge-c/pull/59)

Source `c84b716472107c0e087dc8e8ba64e5f53d16be33` passed all 685 scoped regression cases with no failures or skips, all 41 service and line startup cases, and all 15 static design checks. Scoped JUnit SHA-256 `f9df54c220ade79b0756e51d4e40884547c285e0981ce8029ce7e155f3d8847c`. The independent execution audit reproduced the two-attempt run. Subsequent independent controls verified terminal identity on retry and proved that a durable unsent settlement prevents redispatch after an interrupted state write and a UTC rollback.

### Selecting and attaching a private managed result

The private controller's `select_gated` verifies the latest settled attempt, the original operations lock, signed authority, worker deadlines and exact order and report before making an immutable per-attempt eligibility receipt. The worker's reserved path keeps this receipt at the worker root. The ordinary offline reader uses its own `latest.json` and refuses the managed namespace.

Attach on the prepared order takes the report digest and verifies the current receipt and live authority. Detach advances the private reader generation and clears both native progress views. The report and eligibility receipt remain available on disk. A later selection leaves the existing reader on its captured ordinal until explicit attachment. Expired authority or a mismatched checkpoint snapshot suppresses attachment at the next publication. The owner can also detach an idle order or recheck it through the settlement poll.

The private fixture uses zero live model calls and compares the native Inspector packets, verdict and sealed source through disabled, attached and detached states. A separate fresh Python process exercises publication with the package path in the generated stage command. Authenticated Fabro integration remains a separate qualification step. [Managed selection plan and review](https://github.com/jnsagai/forge-c/pull/59)

Source `95c29745f9b37d549d75a2fecede9fa57964ac2a` passed 704 scoped regression cases, 41 AFO service and startup cases, and 15 static design checks. In the signed replay, cycle one checked 16 of 24 checkpoints. Cycle two reused 16 and completed eight. Disabled, attached and detached each yielded 85 item packets and one set packet with the same verdict. Scoped JUnit SHA-256 `ed2076cef04b12757904ebb9d3575b9c18489aa6b77b43e2d435cc74c57727df`. The independent correction run passed first settlement and publication in fresh package-only processes and verified stale evidence suppression after worker lock replacement or revocation during input validation. Independent JUnit SHA-256 `d5474857df7f7a6cc4a24de225ffb2597955f1c1a28536aef21a68862730913a`. [Reproduction and review history](https://github.com/jnsagai/forge-c/pull/59)

## Isolated rehearsal and rollback

Use a private isolated copy of the native order and its bound inputs. Copy `config/factory/heterogeneous-preflight.yaml` into that worker's root and enable only the copy. Start the optional tool without an outer `flock`; it takes the existing worker root lock itself. Use a scoped launcher timeout for any subprocess that outlives the cooperative cycle limit.

```bash
PYTHONPATH=factory/python python3 tools/swe3_cpu_preflight.py \
  "$ISOLATED_DETAIL" "$ISOLATED_WORKER/preflight" \
  --lane-policy "$ISOLATED_WORKER/policy.yaml" --active-only

PYTHONPATH=factory/python python3 tools/benchmark_heterogeneous_preflight.py \
  "$ISOLATED_DETAIL" --policy "$ISOLATED_WORKER/policy.yaml" \
  --repeat 3 --output "$ISOLATED_WORKER/comparison.json"
```

For a prepared private order, select the exact completed report digest from the worker record and pass the sealed paths to the reader commands.

```bash
PYTHONPATH=factory/python python3 tools/swe3_cpu_preflight.py \
  "$ISOLATED_DETAIL" "$ISOLATED_WORKER/preflight" --reader attach --report "$REPORT_SHA256"

PYTHONPATH=factory/python python3 tools/swe3_cpu_preflight.py \
  "$ISOLATED_DETAIL" "$ISOLATED_WORKER/preflight" --reader detach
```

Detach clears the evidence from the current status and historical floor rows on the same order. The sealed report remains available. Set the private worker policy to `enabled: false` to stop new cycles. The isolated hard timeout rehearsal targets the worker's own process tree.

## Review boundaries

Integration into PR #59 requires approval of the applicable independently reviewed EGM design. A matched GPU baseline, optional-preflight arm, and later coexistence arm require authorized equivalent resources, distinct work-order identities with matched inputs, canonical independent outcomes, and unchanged quality gates. Production rollout remains subject to existing CRE, native role review, and owner authorization.

The private claim verifier can also read the enrolled worker under its original operations fence. This read verifies current grant and enrollment files and returns the signed UTC issue time and cutoff. Its caller combines that interval with the product grant and samples time after reading the original CRE journal. The isolated fixture verified that rechecking the authority at cutoff refuses while the prepared artifacts and worker records retain their digests. Both disposable Fabro inventories stayed empty. [Joint verification evidence](https://github.com/jnsagai/forge-c/blob/a7bc3da4/evidence/egm-hierarchical-mape-k/r3-het/private-dispatch-stage9/private-fabro-claim-review.md#original-cre-journal-and-final-signed-authority)


### Isolated managed-worker startup handoff regression

In the read-only, model-free composition with PR #59 (`b268502d091208c6afa32bbe93cc42d57c53fb37`), a real private systemd worker could publish its HELLO record while it still held the short native progress commit lock. The controller's immediate nonblocking lock attempt could refuse a valid single launch as `PREFLIGHT_COHORT_CUSTODY_INVALID:Unavailable`. The failed combined regression was reproduced on private Python 3.12.14 with the copied accepted native review and renderer fixtures, JUnit SHA-256 `d5495a1a150462e86833c1b376616dbcd3472f165096e7370ed5a87c99e6e210`. An earlier Python 3.13 environment could not exercise the sealed worker because its interpreter lacked the required `os.memfd_create` support.

Correction `3e189d7f10eafee62ad1a32de171b02a4d0c398f` retained the same operations fence and bounded the lock handoff within the existing HELLO observation interval. The resulting isolated combined suite passed 60 cases, JUnit SHA-256 `86f97f5914a3c34b9500ef648d1ca6a0412d7ae3bd7a8aa8fdb8c5201aada645`. Independent Codebase Details Goldfish held the first correction on two material findings. A fixed-delay fixture did not prove the real lock collision, and the retry boundary needed to reject acquisition after its strict monotonic cutoff. Correction `536196efc1b5448bb33eacc4604428386ae1d674` checks the retry deadline before and after each retried lock acquisition and releases a late-acquired lock without entering the critical section. Its deterministic regression observes an actual target-lock collision before letting the competing holder release, and verifies persistent and post-cutoff contention refusal. A fresh scoped independent Goldfish returned SOURCE PASS with zero open findings, preserving all existing authority, worker custody, resource deadline, storage, cancellation and single-launch fences.

The final composed source `dc89941390ca3f1ed7279d46e5e6ddd1e9ec0572` includes the precise PR #60 correction and the previously combined grouped source from PR #59. On Omniverse2 the real private managed-worker service, execution and selection regression passed 61/61 cases in 234.629 seconds, zero failures, errors or skips. JUnit `remote-grouped-composed-worker-lock-final.xml` SHA-256 `d49914d0957619e82e0472c963b0d6dd974e909e703b0a09262bb6c2f64bc04d`; static design checks passed 15/15, SHA-256 `2a4e7fdd700a67b01cb4c0867ae14d65c2c6e4828716a4239caa7d54fb2b0b92`. The private fixture executes the existing same-order worker, cumulative budget, cancellation, checkpoint reuse and selection controls with a pinned PlantUML renderer and local systemd user services. The tests use isolated CPU affinity 19–23 (one worker core and four reserved cores), the previously copied accepted archive, and no requested accelerator access. The exact evidence files remain in the private remote qualification directory. The scope does not establish mixed production throughput, GPU impact or production rollout readiness.
