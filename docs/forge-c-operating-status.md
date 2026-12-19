# Forge-C operating status

Snapshot from December 16, 2026.

Forge-C is a dark factory for embedded software development. Its brownfield workflow derives requirements, design, and verification work products from sealed vendor code and its applicable datasheet and reference manual. The author and independent inspector work against the same approved scope. Deterministic checks validate artifact structure, source binding, traceability, and applicable engineering rules. A supervisor coordinates work and recovery through persisted evidence, and the maintainer qualifies scoped corrections in an isolated runtime.

## Engineering workflow

- SWE.1 recovers source-backed requirements and preserves unchanged independent verdicts across retries and successor orders.
- SWE.2 derives component interfaces and behavior from the accepted requirements and vendor inputs. PlantUML carries the architecture. Markdown records design decisions, justified alternatives, and upstream assumptions.
- SWE.3 works in small units and operation checkpoints. It derives EARS unit specifications, static and dynamic PlantUML design, and code-related work products. It checks each specification and the assembled set separately, then prepares the SWE.4 handoff after acceptance.
- The Plant Floor displays the six SWE halls, current scope, independent verdicts, reuse and activity. Acceptance policy controls full pass, pass with documented findings, or a gap disposition. An authorized manual rework mode can pause an otherwise eligible transition.

The [source and design workflow](../specs/025-vendor-code-recovery/swe3-detailed-design.md) defines the implemented SWE.3 sequence and acceptance checks.

## Omniverse2

The installed example uses an RTX 6000 Ada GPU with 48 GB VRAM, a Core Ultra 9 285K, and about 125 GiB RAM. Ornith 1.5 35B-A3B Q8 authors, and Qwen 3.8 27B Q8 independently inspects. The pinned Qwen configuration sets multi-token prediction depth to 3. The models alternate in one GPU inference slot. The [module-independent Omniverse profile](../config/factory/profiles/local-rtx-v2-omniverse2-ornith-q38-mtp3.yaml) captures the selected model and inference configuration for new orders.

The full TIM SWE.3 run R23 uses 20 units and 228 operation contracts. At the 11:53 UTC checkpoint on December 16, it remained in independent unit specification review with 737 specifications reviewed and 616 approved. The run has its own pinned runtime and model profile.

## Background CPU work

Omniverse2 uses a low-priority user service group for detached corrective-action replays, sealed SWE.3 checkpoint preflight, and captured model-log analysis. The work shares a lock to limit concurrent CPU demand, and qualification uses up to 16 workers with a temporary ledger in RAM. The three jobs make zero model calls while live inference continues on the GPU.

An isolated set of 196 historical reproductions took 40.627 seconds with one worker and 3.740 seconds with sixteen. The test verdicts matched. This measures the replay workload.

The model-log KPI job runs every ten minutes during an enrolled order. It reads existing captures, pairs them with native task visits using the request hash and timing, and saves an aggregate snapshot outside the order. Results include prompt and completion tokens, first-attempt validation, rejected output and retry spend, call latency, and shared prompt-prefix bytes. Missing counters receive incomplete coverage or a null ratio. A valid model task means its output passed the task validator. Independent specification approval and release acceptance have their own evidence.

In the 10:48–11:48 UTC measurement window, all 31 captured calls matched native records. The 24 Qwen calls produced 20 valid outputs, with about 37,450 tokens and 141 seconds of summed call time per valid output. Outputs sent for revision accounted for 19.8% of its tokens. Consecutive Qwen calls shared 63.7% of later prompt-message bytes. The backend counters reported zero cached tokens in that sample. Cache effectiveness requires a controlled cold/warm replay.

For an explicit measurement window, run from the project checkout with the factory Python environment and an enrolled order's existing capture and task directories.

```bash
PYTHONPATH=factory/python python -B tools/model_log_kpis.py \
  "$CAPTURE_DIRECTORY" "$WORK_ORDER" --visits "$NATIVE_TASK_DIRECTORY" \
  --start "$START_UTC" --end "$END_UTC" --output "$DERIVED_KPI_FILE"
```

The [user-service template](../deploy/systemd/afo/forge-model-log-kpis.service.in) binds the capture directory, native order, Python environment, and shared worker directory. Its timer samples the trailing hour. Captured prompts and replies stay in the private trace store, and the KPI snapshot carries their aggregate evidence fingerprint.

The Plant Floor starts with Factory Performance. It shows production, lead time, quality, reliability, resources and safety measures across orders in the configured production ledger. The factory worker refreshes the rolling seven-day snapshot every minute on CPU. The selectable history charts retain five-minute observations and can be backfilled from dated ledger events. The backfill includes only metrics whose historical inputs can be reconstructed. A low sample or absent observation stays explicit.

The [factory KPI service template](../deploy/systemd/afo/forge-factory-kpis.service.in) writes a sealed snapshot. Set `FORGE_FLOOR_FACTORY_KPI_FILE` on its floor server, and set `FORGE_FLOOR_FACTORY_KPI_LINE` on a multi-line relay to the source line's ID. This keeps the factory scope stable across line and order selection. Run the sampler with `--backfill-days 30` to generate the initial dated points, then run its timer for new observations.

Order KPIs below that section show inspection progress and model efficiency for the selected order. Inspection counts follow the floor's normal five-second refresh. Model cards show the latest completed hour, its bounds, and the number of calls. Set `FORGE_FLOOR_EFFICIENCY_ROOT` to the per-order worker's `kpi` directory. The floor sends only the cohort aggregates to the browser.

## Changes under qualification

The continuous improvement observer consumes the same progress reports as the operator. A Codex Sol 6.2 proposer uses medium reasoning in the monitoring session and submits evidence-linked hypotheses. Changing a qualified runtime requires reviews of the same candidate from continuous improvement, author, inspector, supervisor, and maintainer. The [operating guide](continuous-improvement-agent.md) explains the proposal and admission flow.

The isolated candidates cover scoped repair scheduling, source citation binding, approved register selectors, and independent review of delegated register effects. The new selector and delegated-effect reproducers demonstrated their defects on older revisions and their absence on the corresponding candidates. The current order completes its native review and source verification before the release manager can issue an offline review candidate and a SWE.4 handoff.
