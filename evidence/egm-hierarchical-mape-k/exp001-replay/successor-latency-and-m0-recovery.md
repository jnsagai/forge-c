# EXP-001 successor latency collection and historical M0 recovery

Owner decision, 2026-12-22: remove the mandatory two-hour latency baseline collection wait. The reviewed implementation immediately uses available retrospective production measurements, retains the native physical guards and hard pauses for invalid or unavailable production evidence, and requires a separately bound private authorization for advisory-only latency. The original registered retrospective cohort and quality gates are preserved.

## Evidence at activation

- Published PR baseline `559c13bc963d93d828956766c02042193d2f04f5`. Generic correction `5721fd161562fbb4f76ee966f36be36102d4e1e1`, source SHA-256 `c579a202e2f593d400a49d41cc1d95ab8bdb2170d5b81b4a4f4b1e9085935b4f`.
- Fresh-context independent review accepted conditional private activation after correcting incomplete monitor enumeration, malformed visit validation, third-observation hard-pause persistence and restart quiet-interval recovery. The final targeted suite ran on Omniverse2 with 96 passes, zero failures or skips (75.307 s). The expanded EXP-001 suite subsequently completed with 387 passed and one opt-in host probe skipped, no failures or errors (548.020 s). All 15 static design checks passed. The private JUnit evidence SHA-256 is `b8f7ebc718681fdd4860b50c908724425e48f95962a210ce08cf656248b07c35` and design-check log SHA-256 is `2a4e7fdd700a67b01cb4c0867ae14d65c2c6e4828716a4239caa7d54fb2b0b92`.
- Private R5 code/profile `926bdd3eebff5464e8ecc3c7eeab290ab4a51d20`. Transfer verified 5,757 files (199,303,031 bytes), 95 reusable original M0 receipts and 140 eligible original native checkpoint envelopes. Original frozen population seal `7a41e5e8ece4b5dc06207fdff86a7b272c4df230742df4ae986ebd34a4af5665`, transfer receipt `8834e73263b50443ca60b0e1e86e83da43027ef92e4ca60b1d76f12cadcc3f10`.
- Previous private campaign R4 had a completed M0, an interrupted and natively settled INCOMPLETE seal, and an INCOMPLETE/INCONCLUSIVE result. Exact old outcomes were preserved separately. The verified custody receipt `e25110c72b4d80f01e1d1b571682c3e7e64016187e55fc97bc73c6a4307aaede` binds 39 monitor records and 11 archive records. Predecessor scoped cgroups were quiet and recorded confinement violations were zero.
- The new private R5 campaign was active at 15:29 UTC. The first observation at 15:29:57 UTC used the current active production TIM order and immediately found a baselined task kind with no latency-related pause. The prior hard production-unavailability pause retains its thirty-minute native quiet interval. At activation the GPU production run remained active and its configuration and services were untouched. At 15:59:58 UTC, the native quiet interval ended and the replay resumed (1801.7 seconds). The current production monitor found ten recent notes, no latency-related pause, and the M0 receipt inventory reached 38 by 16:00:47 UTC.

The root-specific approval, exact receipt inventories and raw monitoring evidence remain in the operator's private evidence root. No completed matched experiment, performance improvement, production canary or promotion is established by these observations. PR #59 remains draft pending the actual reproducible experiment outcome and final qualification.


## Live private qualification, 19:10 UTC

The original 140-case population remained bound to the private R5 campaign.
M0 completed at 16:06:12 UTC and the population seal completed at 16:09:12 UTC.
Native Stage A then started its registered control repeats. Six of twelve
control requests were quiescent at the 19:00 UTC observation, with the seventh
in flight. Each completed request reported finish_reason=stop.

| Control pair | Input tokens per request | Output tokens, repeat 1 / 2 | Wall seconds, repeat 1 / 2 |
| --- | ---: | ---: | ---: |
| 1 | 3,971 | 13,253 / 13,417 | 1,439.239 / 1,476.303 |
| 2 | 5,837 | 13,799 / 13,179 | 1,684.792 / 1,702.126 |
| 3 | 7,396 | 13,429 / 13,867 | 1,671.112 / 1,749.105 |

The quiescent native receipt inventory is the source of these aggregate timing
and token observations. The private root retains the original sealed receipts.
The production monitor's sample at 19:00:48 UTC confirmed the current active
production work order, 61 recent notes, no pacing pause and zero high/max
memory events. Both the native driver and Stage A service were independently
observed live. The mandatory two-hour idle baseline collection no longer
delays the private campaign. No production GPU configuration or service was
changed.

Stage A controls establish measured baseline behavior for the registered
sample. Actual candidate-arm comparisons, independent quality adjudication
and final CRE result settlement remain pending. No efficacy or promotion
decision is asserted. The private experimental data and raw outputs remain
in their original custody.

## Stage A completed and Stage B admitted, 23:33 UTC

The actual isolated Omniverse2 campaign R5 completed Stage A at 23:31:13 UTC. The native launcher recorded `COMPLETE` on pinned private source `926bdd3eebff5464e8ecc3c7eeab290ab4a51d20`, profile `4eaec869111827e5fa5989fc74961d27c90ef9228a8b6ca6bf5b964f180def7d`, and CPU runtime `a3f115c463be4c210d979015de43ebfe1a6c0f5489b19d449631d3353956aa53`. The registered Stage A result was `READY`, with all 12 control replies measured, no truncation and 24 selected Stage B cases. The native sealed sample digest remains `960ab9ce171462b87e1cf8df9be2e9f511f27369da011b54e2f657ffc66985ba`.

| Registered control measurement | Actual value |
| --- | ---: |
| Completed control replies | 12 / 12 |
| Total output tokens | 154,960 |
| Aggregate measured response time | 19,178.503 s |
| Effective output rate | 8.0799 tokens/s |
| Control truncation | 0% |
| A/A paired interval, lower / mean / upper | −0.13265 / −0.02960 / 0.07345 |
| Stage B selection | 24 cases |

Stage A result file SHA-256 `95cdbbc9f46cb3ca8f15f999bf94f3168ae6f9d45ea8ab8cf75b1d32f44c8706`; native terminal stage record SHA-256 `5fb2efa803b06c990540af23c1e06a6b8ad8720208cd44f02f9bd57ca28bbc66`. The existing privately admitted campaign authorizes both stages against the immutable sample before invoking the native launcher. Its Stage B service automatically entered RUNNING and durably sent the first variant Author request at 23:33:21 UTC (SENT receipt SHA-256 `ddae2573dc172091a3730e4c7565e802dcad646b56a4c292bcbe4e03923034b1`). No separate production activation occurred. The observed production guard continued to identify active TIM r34 without a hard pause.

The `READY` decision supports executing the registered matched comparison. It is not the final EXP-001 efficacy or CRE result. Stage B candidate and baseline Author outputs, eligible independent Inspector adjudications, complete call accounting and final result settlement remain pending. The private root retains all original evidence and raw model outputs.
