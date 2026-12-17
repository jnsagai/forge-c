# Goldfish verification of the private worker deadline

The [absolute deadline contract](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-worker-deadline.md) extends the previous model-free wait qualification. The existing managed start, stop and Inspector boundaries remain authoritative. Checker execution, cumulative attempt settlement and authenticated native attachment are separate parts of HM-T09b and HM-T09c.

## Design review and resolution

Google EGM 0.2.0 Stage 9 ran Implementation Readiness, Codebase Details and Style in independent fresh contexts. The first target was `b58c234210cfd0f7d4a13166cc264f09bc109774`, SHA-256 `6cb588162970557cba0ad326180a0fb716f831378212ab0c0b691c2dd927de59`. Both technical reviewers held that design. The single technical re-audit used `10c139127bb59f5f5480195cc300670b0c192054`, SHA-256 `93dc56f5ea95326ed606f73206a0975d5f123a7ea34c5f2fbfa1d4f0a1022a4a`. Readiness approved isolated implementation and kept runtime verification open. Codebase Details confirmed the attribution and quarantine corrections and found a clock-domain defect that needed an additional design constraint and implementation evidence.

| Finding | Severity | Disposition |
| --- | --- | --- |
| A UTC rollback before launch can extend the original attempt if boot time is anchored at launch. Clock namespaces can also be recreated with a reused inode. | Blocker | **Resolve.** Persist the original boot timestamp and boot identity at reservation. Pin and compare the current and child time namespaces and require zero offsets. Compare elapsed UTC and boot time before submitting. |
| Linux can list a disarmed timer in proc. The proposed worker evidence did not encode exact arming and readback. | Blocker | **Resolve.** Bind the cutoffs to the original intent and compare actual one-shot remaining time to a bracketed sample in each clock domain. Use the proc records to identify clock, target, notification and signal cookie. Validate before taking the lease and again under the native fence before publishing hello. |
| Relative manager timeout and cooperative exit could mask the kernel timer. | Blocker | **Resolve.** Run the stopped managed worker with earlier absolute limits, retain the manager exit code and verify closure. In the guest run each kernel clock separately and keep a stopped peer with no timer. |
| A process can die before arming or binding. Expiry can cross receipt publication. | Major | **Resolve.** Keep pre-bind attempts unresolved. Enforce cutoffs around active receipt creation. Historical ownership remains available where it was previously proved. No automatic reissue or settlement occurs for unproved work. |
| ABI, source allowlist, and commands were underspecified. Style also flagged ambiguous timing terms and negative outcomes. | Major | **Resolve.** Pin the supported x86-64 glibc ABI, distinguish opaque handle zero from failure, verify proc availability and use numeric cookies. Record the repository paths, pinned guest fixture and actual commands below. |

## Standalone guest results

The diskless Ubuntu Linux 6.8.0-149 guest entered ACPI S3 and resumed. Elapsed `CLOCK_BOOTTIME` was 5.8431 seconds and elapsed monotonic time was 0.0526 seconds. The target received SIGKILL and was reaped 4.478 ms after resume. The stopped peer with no timer remained alive. The forward UTC control terminated the realtime target in 1.771 ms of boot time following the clock step. A separate backward UTC step left the boot-time expiry in force and the target was reaped 2.123 ms after its cutoff. The fixture action after SIGSTOP did not occur. The host runner exited 0 after reading `QUAL_PASS`, then terminated only the disposable VM. The first exploratory run reached the same test verdict and later panicked during guest poweroff. The final harness keeps the guest parked after the verdict and stops it from the host.

The host runs the fixture with QEMU TCG, one CPU, 256 MiB RAM and no disk or network. All clock and ACPI changes occur inside the guest. The standalone guest has no service manager. It establishes the timer semantics and does not establish managed cgroup closure or checker write authority. [Linux timer API](https://man7.org/linux/man-pages/man2/timer_create.2.html)

| Input or evidence | SHA-256 |
| --- | --- |
| [Guest fixture](deadline-guest/deadline-guest.c) | `dfcaaf43bc57067f15b9b6a4268f48f70da41f5fa5750392d84468874e1f9054` |
| [Guest runner](deadline-guest/run-deadline-guest.py) | `aacf2c46b986ba5b1b1fc2b475787a0f67586e570cb1a8228ac5ac46b5a16035` |
| Ubuntu unsigned kernel extracted from the package indexed by the installed apt metadata | `15906e86c4610ccecea7b07be9ced84d06206d67fdad3d500749bc07f6dd2559` |
| Final private serial log | `e787af389d717a445daed69cb1b0d589a6e7e11340bfc10af277a6264ffbc57e` |

The official package is `linux-image-unsigned-6.8.0-149-generic` version `6.8.0-149.149~22.04.1` for amd64. Verify package SHA-512 `df7a6c9ead622385c9cfa17bbe5067baa9e0e28527e01ae9de3a7d0366f71d41246d1730970745a5c819ee5444c085d3efd54c5f5ed5843a7234f331d9e89a15`, extract it without installing it and pass the kernel and private serial destination to the runner. The caller needs Python, a static C toolchain, cpio and QEMU.

```bash
python3 evidence/egm-hierarchical-mape-k/r3-het/deadline-guest/run-deadline-guest.py \
  "$PRIVATE_KERNEL" "$PRIVATE_SERIAL_LOG"
```

## Native worker reproduction

Use the isolated user manager and [native signed rehearsal inputs](worker-invocation-stage9.md#reproduction), the project Python virtual environment and the same toolchain paths. Add `factory/python/tests/test_swe3_preflight_deadline.py` to the earlier regression command. The first implementation run passed 43 focused cases. Its real worker recorded both timers, exited on SIGKILL 283.851 ms before the earliest manager runtime cutoff and retained its original invocation. The controller proved closure through the ordinary scoped stop transaction.

The independent Codebase Details audit verified source `2c54c9dc1534e6398ca9e1d3474b84624a26e67c`. It reproduced all 45 focused cases with no skips, JUnit SHA-256 `45fcb2f60297af4343234f942b8dbe27365f0904e30c2d74e17bc1091d12ecf6`. The real signed worker exited on SIGKILL 291.916 ms before the earliest manager runtime cutoff. The controller verified the original invocation and cgroup closure. Managed observation SHA-256 `6d7158fba69fa8465247253320f44f1803573b514bfadf7d755d8d6611c62fb2`. Three extra independent probes covered unsupported platform refusal, the original boot allowance after a small rollback, and real scoped stop after revocation with a surviving peer. JUnit SHA-256 `478a51bb15fb6234fb0bc5c632a4a378faa9f0c6150941eb465f15bbd31fd865`.

The full pinned candidate passed all 673 scoped tests, with no failures or skips. JUnit SHA-256 `1ea1ea51f1df31d94c04517b3b3614a67f83884d5249e0b893cf50d0e804c266`. The default service and line startup suite passed 41 tests, SHA-256 `6e60f289ebb169319c98cbd667e769d3ff740c8ee7187cd6a3bd37cdc1d7e4c6`. All 15 static design checks and all 14 requirement trace links passed. The combined private checkout `143ad6bbaca3253406a4e2ec44004e53ab6a1188` passed the real absolute managed wait and both grouped provenance controls, SHA-256 `e0b27d571560dda2ef404bd6b33ab286fe83e436fd46d59ebd5a2103c3a46e58`.

One separate local mechanism probe armed the candidate timer module in a disposable systemd unit and started a real PlantUML Java process blocked on its input pipe. Systemd retained the same invocation, the timer delivered SIGKILL and the Java process and original cgroup were gone in the terminal sample 27.987 ms after the boot-time cutoff. The unrelated peer remained alive. Evidence SHA-256 `b932499a5b146f2872387bc714f02cebf62ed6c8c73b5a1483131975baa3096c`. This was a renderer containment probe. The managed wait entry and the native checker had no connection in that rehearsal.

The supported guard is scoped to the x86-64 glibc ABI, the verified zero-offset time domain and the successfully armed private worker. A worker that cannot prove both arms has no lease or authorization to perform checks. An unproved invocation retains its budget. The supervised checker and cumulative settlement still require their own tests for child containment, budget-exhausted writes and expired, interrupted or conflicted attempts.
