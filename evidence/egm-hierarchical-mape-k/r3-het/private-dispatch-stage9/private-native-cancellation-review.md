# Private native cancellation qualification

## Actual Fabro dialect discovery

The signed, model-free disposable loopback venue ran the discovery fixture on combined revision `1468ddcbaea9a65617eee65fac93d448ffede0b5` using `--private-native-cancel-dialect`. Its original signed v12 launch lost its response and remained `DISPATCH_PENDING`. The fixture selected that exact run using the original instance, four labels, workspace and graph. It initiated a model-free peer on the separate private instance and exercised the existing Fabro cancellation API once against the original disposable run.

| Observation | Result |
| --- | --- |
| Original native state | `running` |
| Cancel response | HTTP 202 |
| Original state at 0.006 s | `running` |
| Original state at 0.109 s | `failed`, reason `cancelled` |
| Separate peer before cancellation | `runnable` |
| Separate peer terminal | `succeeded`, reason `completed` |
| Original queue and complete historical fingerprint before and after the cancel probe | Identical |
| Original and peer model usage | Zero tokens |

The sampled lifecycle contained `approval`, `archived`, `archived_at`, `error`, `pending_control`, `queue_position` and `status`. The status contained `kind`, and on terminal response also `reason`. No explicit cancellation-in-progress value was observed. This single run establishes the observed API dialect and actual scoped effect. It does not establish a bound on native cancellation latency or durability of the factory request. The fixture used the existing direct API only within the model-free disposable venue, with zero effective capabilities and only a loopback interface. The live TIM production GPU and Omniverse2 factory were not accessed.

The original raw result SHA-256 is `b3e8f8ea4965ab57893c2b320c50bac77aee85bce353c4d06f9fb4e4fe5e382c`. The venue record SHA-256 is `8c6477883c44aea664a2ab1839fded5c57251d23e04d94d0d6d74120fb6f2c15`. Both are retained on the operator's external evidence volume (`forge-egm-v17-result.1qz6big3`). Reproduce via the existing [disposable loopback venue](../private-launch-stage9.md#ownership-preserving-loopback-venue) on the recorded combined revision.

The [durable cancellation design](../../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/private-native-cancellation.md) is pending independent Stage 9 readiness review. Durable reservation, retry, terminal settlement and effective STOP are not yet qualified.
