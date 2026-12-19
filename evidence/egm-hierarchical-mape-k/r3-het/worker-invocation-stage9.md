# Goldfish review of first managed invocation

The [implementation contract](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-worker-invocation.md) covers the model-free wait entry and scoped stop. HET-V03g–i do not close HM-R11. The managed checker, hard absolute deadline and cumulative attempt settlement remain prerequisites for the next worker increment. The [approved architecture](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/architecture-baseline.md) retains the existing admission and independent Inspector authority.

## Design review and resolution

Google EGM 0.2.0 Stage 9 ran Implementation Readiness, Codebase Details and Style in independent fresh contexts. The first target was source `7eaae390002a66a657594122492e16529dfeb5cf`, document SHA-256 `8320fc32518410213f0f26f8f276e3a1d787523ddd31f4a423f25d45780a46cb`. Two fresh technical reviewers performed the single targeted re-audit at source `f02a423610f424182fbbdc41fe96c4e8853f8395`, document SHA-256 `587f41a57765a2d45f15775decc3d3e46248589d094530668a370fd52ec11cab`. The two technical reviewers held both proposals. The Style reviewer reported three majors and four nits on the original proposal. The resolution compared those findings to the private manager and kernel observations below. No further design review round is claimed.

| Finding | Severity | Disposition |
| --- | --- | --- |
| The unit name can refer to a replacement between check and stop. An explicit stop can unload historical invocation properties. [Stop and record custody](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-worker-invocation.md#stop-and-record-custody) | Blocker | **Resolve.** Signal a freshly verified pidfd and require the retained manager invocation and original cgroup drainage. A replacement creates no predecessor settlement. The test stops only its disposable fixture targets. |
| A send can reach the manager without returning a reply. The proposed wrapper obscured the exact peer, command and typed settings. [Dispatch, identity and recovery](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-worker-invocation.md#dispatch-identity-and-recovery) | Blocker | **Resolve.** Submit through the checked local bus to the captured unique owner using typed `StartTransientUnit`. Retain one durable send claim and treat an unobservable claim as unresolved. Bind the real process and existing worker lease before publication. |
| A systemd relative timer alone cannot prove an absolute UTC or boot-time deadline through queued activation, scheduling delay, host suspension or manager failure. [Dispatch, identity and recovery](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-worker-invocation.md#dispatch-identity-and-recovery) | Blocker for checker execution | **Escalate.** Keep HM-R11 open. The wait entry refuses late activation and checks paired wall and boot clocks. The awake-host test measures relative runtime containment for a verified suspended process. The checker remains gated pending absolute enforcement and settlement. |
| Resource and custody evidence needed precise authority, lock, controller property and record joins. [Signed resources and activation](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-worker-invocation.md#signed-resources-and-activation) | Major | **Resolve.** Use signed CPU and memory settings, verify user cgroup and direct process affinity, bind the pinned lock identities, and seal the five fixed records. Enumerate the adapter and the extended cohort fixture in the scoped files. |
| The initial language combined unit properties with environment variables, combined refusal with unresolved evidence and named a manager deadline without specifying its timer. [Tests and files](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-worker-invocation.md#tests-and-files) | Major | **Resolve.** Name the unit mask, explicit outcome and observed runtime timer separately. Identify the ordinary replay entry and spell out the PID, start time and cgroup comparison. Scope cpuset observations to the installed manager. |

## Local manager capability observations

| Probe | Observation | SHA-256 |
| --- | --- | --- |
| Explicit unit-name stop | The manager initially reported exact argv and invocation. After successful stop, the unit unloaded and its invocation properties disappeared. | `2412758d81fcc33a3a6e149e0b9883dee9cedad96d018587653f5a7756e6198d` |
| pidfd stop with owned child | A private `KillMode=control-group` unit retained its failed invocation after signaling the exact main PID. The fixture main and its child exited, the original cgroup drained and a separate peer survived. | `89301f8c4093a81584eea3d048c1c93e6d01de4ef394955400770e97aa218a61` |
| Child environment | `env -i` received the exact substituted invocation ID and the isolated Python boot sequence ran. The retained service is observed independently of a blocking `systemd-run --wait` client. | `e5f089bc6b89004a1b94e73bb74bc8116f6018a14f88a0cfefa5bbff37bdc71b7` |
| Pinned typed D-Bus start | The manager accepted typed `ExecStart`, `CPUAffinity` and memory settings. The installed systemd 249.11 rejected setting `JobTimeoutUSec` through this call. | `29bdb38707bff8a6689b27b4074b083a5b2591d8c1f2acf084b0361d630a8c3e` |
| Absolute boot-time timer feasibility | A private `CLOCK_BOOTTIME` POSIX timer sent the configured SIGKILL to a SIGSTOP-stopped process. The manager reaped its owned child under `KillMode=control-group`, retained the same invocation, and removed the original cgroup. The peer survived. The observed terminal sample was 24.9 ms after the timer's cutoff, with the manager's relative limit at 9 s. The host was awake throughout. This standalone probe informs the next increment. [Linux timer interface](https://man7.org/linux/man-pages/man2/timer_create.2.html) | `431f60be6764cf38106a16e8a602ccd84ac7f9f6be1dc3d5b4ee760bbeaeabc9` |

The owned-child fixture proves manager behavior on the installed host. The managed wait entry itself does not spawn checker subprocesses. No probe used production model services or work orders.

## Candidate implementation audit

The independent Codebase Details audit at source `5ad307a6791c64271c58279a67b4e1bc68444eb2` ran 24 tests with no failures or skips and held the candidate. JUnit SHA-256 `dc2ed25ce52bb565f00fc9ab3a460363628aa83424364abc3968fcde3705a0ef`. It found that binding could accept a replaced signed cohort or operations inode, stop and terminal publication did not fully reverify custody, and the wait could acquire its lock after sampling had consumed its deadline. The corrections revalidate the exact signed reservation before binding, hold the operations and native fences in order on both stop commits, and compare the two clocks again immediately before acquiring the worker lease. Controls cover valid re-signing with different resources, worker-lock substitution, expired owner authority, lost acknowledgement, late entry and missing terminal identity.

The bounded correction verification at source `c9c6e847d2cd9402a813d24a7c0e5452b01f6f23` passed 29 cases, JUnit SHA-256 `566ed7406c37b3989cfcfe754e2bcef18d1101df929e12b59d1646a91a4d3ac0`. The reviewer verified all three corrections and reproduced one more pre-send authority race with a stubbed dispatcher. That probe started no service. The dispatch observed an owner revocation written during the final manager sample and still attempted to send. Probe JUnit SHA-256 `7d6e1be613cf192e5e2dacd5c6f7e0788aaa2ebeecef16f7a3b8cca2528899d1`.

The private start observation recorded one submitted request and the same retained invocation, PID and start ticks on recovery. SHA-256 `7082162401e4368b0bcb0ed613b552e189f672493b9769af87502fe75d805684`. The suspended wait exited after 2.195 seconds with systemd result `timeout` and the same invocation. SHA-256 `f59e8ceb42b160f2fc19e6f480c7f526e5e6a5c1d6cc481f4a01972ca766b858`.

The correction at source `0d09da24c408d4f896aad5a3a30fc2298ec034d3` repeats the authority and deadline check after the last manager observation. The native lock is released before the bounded send and the operations lock remains held. Independent reproduction on that exact source passed the revocation control and all four clock controls. JUnit SHA-256 `58786f68e22b08235e2f1c20eafe8bd9aaa727271158c02bb7b717328f4ea827`. The operations lock serializes cooperating owner operations. A direct authority-file edit outside the lock after the final check can still race with a send. The binding transaction rechecks authority and the managed path remains limited to waiting. Checker qualification requires the corresponding publication and owner-state fence.

The final local repeat exposed a race between hello polling and the worker's native commit lock at source `0d09da24`. Source `920998837731c576c6d9489e607523529ae0788c` detects the atomically published hello without taking that lock. The receipt commit still requires the operations lock followed by the native lock. The independent reproduction held the native lock while polling and passed that regression, real lost-response recovery and same-name replacement safety. All three passed with no skips. JUnit SHA-256 `986b3f7151830ad0453cf4db6919a47a35e409b296ce3a80230d8b354985173c`.

The private integration checkout `1dee930178987a228416665aef277eb1934d8f1c` applied the invocation changes to the previously verified PR #59 and #60 combination. The 35 service and reservation cases and the two grouped provenance cases passed, with no failures or skips. JUnit SHA-256 `833947beea224eb8b507afce5c60b3cce4210345f3418f2cb912ff69d0f596dd`. This checks local composition with the grouped preparation code. Authenticated private native launch stays under HM-T09c.

The final qualification source `920998837731c576c6d9489e607523529ae0788c` passed all 663 scoped tests with zero failures, errors or skips, plus all 15 static design tests and all 14 requirement trace links. JUnit SHA-256 `064fcb7cbbf44ad6952d7e14a0dbd1ff69785d4ee466f0a3716e1790cb72dd9a`. The separate AFO service and line startup suite passed 41 tests with its default data-root configuration. JUnit SHA-256 `3fac93061fc3998800fe6bbea27071a59ed28a1192f43d1bed331491c1863333`. Substituting the specialized PlantUML cache root for those service verification tests produced one rendered-unit verification failure. The separate default-config pass preserves their ordinary entry conditions.

The checker increment can reuse the existing deterministic `_preflight` checks and the `read_selection` receipt comparison. The first budgeted execution contract must account for its cache, report, attempt and pointer writes through the same pinned output. The current ordinary runner can publish its own pointer after committing an attempt. Managed settlement must verify the invocation and stop fence before that output becomes selectable. Test interrupted cache writes, interrupted attempt and pointer commits, an independent reader across the same-order detach boundary, and retained charges when the original invocation cannot be proved. The boot-time capability probe leaves guest suspend and resume, a wall-clock discontinuity, and real checker subprocess containment to that increment's separate evidence.

## Reproduction

Use the isolated systemd user manager, the existing virtual environment, the pinned Java and PlantUML toolchain, and the same sealed source and accepted architecture replay fixtures used for reservation. Set `FORGE_HET_NATIVE_FIXTURE` to the five-check fixture with the native static view, `FORGE_HET_NATIVE_REVIEW_FIXTURE` to the archived order whose first unit is complete, `FORGE_HET_NATIVE_REVIEW_ARCHITECTURE` to its bound SWE.2 architecture, and `FORGE_DATA_ROOT` to the local toolchain directory root. Use your isolated fixture and evidence paths in the command. The fixtures create local temporary grants and scoped transient units.

```bash
PYTHONPATH=factory/python python -m pytest -q -rs -o addopts= -o junit_family=xunit1 \
  --basetemp "$PRIVATE_TEMP" --junitxml "$PRIVATE_EVIDENCE" \
  factory/python/tests/test_swe3_preflight_service.py \
  factory/python/tests/test_swe3_preflight_cohort.py \
  factory/python/tests/test_heterogeneous_preflight.py \
  factory/python/tests/test_swe3_cpu_preflight.py \
  factory/python/tests/test_swe3_design_run.py \
  factory/python/tests/test_swe3_native_progress.py \
  factory/python/tests/test_swe3_qualification_admission.py \
  factory/python/tests/test_swe3_task_recovery.py \
  factory/release-manager/tests/test_packager.py
python3 tests/spec/validate_design.py
```
