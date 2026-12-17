# Omniverse2 deterministic CPU preflight

This review candidate extracts the deterministic lane from local commit `808190979c5c8b318fc46bd66a5c3e590ccd33bb` onto PR #58's existing preflight and SWE.3 workflow. It supports the design work in [PR #59](https://github.com/jnsagai/forge-c/pull/59). It adds bounded CPU evidence preparation on immutable checkpoints. The normal native Inspector and product acceptance still govern all work products.

## Scope and evidence

The tracked policy is disabled by default. Its rehearsal values are one worker, four reserved host cores, 16 GiB available memory, up to 16 new checks per cycle, and a 120-second cooperative deadline. Report and pointer seals bind the work order, relevant artifacts and executable checks. The optional lookup enriches inspection progress only when the evidence matches the current order and artifacts. The worker makes zero model calls. The patch excludes CPU/NPU model services and deployment changes.

The original branch passed 576 targeted tests and all 15 static design checks. Three paired local replays of a five-check fixture, including an archived native PlantUML view, produced identical sealed receipts. The 16 GiB policy correctly deferred each trial on the smaller workstation. A private 4 GiB policy copy allowed the positive control. Existing and candidate median evidence latency was 1.623 s and 2.084 s on that control. The original observation window had no completed handoffs. Factory throughput, tail latency, and mixed GPU interference remain unmeasured. LLVM MC/DC remains unverified with the current workstation toolchain.

This scoped review tree passed 573 targeted tests covering preflight, staged SWE.3, task recovery and release packaging, plus all 15 static design checks. CPU/NPU model-profile tests belong to the separate original branch. The scoped test report SHA-256 is `1bf4e08b8349396cf2c1dbe192cd2a6178e88fec4a6dbebbfa1e4e43870687ff`.

Aggregate proof references include the HET-R0 test report (`76fb2db95072a394ede56a5da33fe3c28191ab4738c2084dd4f96fa80b55a`), deterministic replay report (`e91a3d62433e4f5884bea59173cc586267a228590fa78c2f8d25f3148981532b`) and disable rehearsal (`48c7065bee9218d0fc727770d20818db0624daef143021f8a3d96affdfc7e406`). The raw fixtures and logs stay in the authorized private replay store.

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

Set `FORGE_SWE3_CPU_PREFLIGHT_DIR` only on the isolated workflow when testing attachment behavior. Set the private policy to `enabled: false` to stop new cycles, and unset the attachment variable to restore ordinary inspection status. The worker retains already sealed evidence. A hard timeout may stop only the isolated worker process tree. Verify the untouched live order and service read-only after the rehearsal.

## Review boundaries

Integration into PR #59 requires approval of the applicable independently reviewed EGM design. A matched GPU baseline, optional-preflight arm, and later coexistence arm require authorized equivalent resources, distinct work-order identities with matched inputs, canonical independent outcomes, and unchanged quality gates. Production rollout remains subject to existing CRE, native role review, and owner authorization.
