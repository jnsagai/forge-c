# EXP-001 result: no token saving shown, experiment stopped by rule F1 (2026-12-24)

**Outcome: `INCONCLUSIVE`, rule `F1`, conclusion `NO_DEMONSTRATED_EFFICIENCY_GAIN`, recommendation `KEEP_CURRENT_INSTRUCTION`.**
The changed Author instruction ([variant](variant/README.md)) did not show the 10% token saving that was needed to go on. The
current instruction stays. Nothing here authorizes a production change.

Protocol: [registered replay](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/exp001-request-replay-retrospective.md)
with the [stage B amendment of 2026-12-23](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/exp001-stage-b-amendment.md).
The amendment was made **after registration and after outcomes existed for two of the cases**. It added the early stop used here.

## Measured

16 matched cases, one Author reply per arm, real recorded requests, replayed on the CPU with the pinned local model. All 32
Author replies finished normally, and all 32 passed the deterministic gate G.

| Endpoint | Variant / control, geometric mean | 95% interval | Needed to continue |
| --- | ---: | ---: | --- |
| Author completion tokens (E-T, decides) | 1.063 | 0.977 to 1.156 | upper bound below 0.90 |
| Author elapsed time (E-W, descriptive) | 1.059 | 0.961 to 1.169 | not used |

- On the registered log scale, E-T has mean 0.0606, standard deviation 0.1576 and interval −0.0234 to 0.1446. The limit is
  ln 0.90 = −0.1054.
- In total the variant used 217,653 completion tokens and the control 205,971. The variant used fewer in 5 of the 16 cases.
- One case (`bdfd0110…`) has by far the largest difference, 13,952 against 7,896 tokens. Without it the mean ratio would be
  1.027. That is a look after the fact and changes nothing: the interval stays far from 0.90.

## What this does and does not show

- It shows that a saving of at least 10% was **not demonstrated** in 16 cases.
- It does not show that both instructions use the same number of tokens. It cannot rule out a small saving of up to about 2%,
  or a cost of up to about 16%.
- **Quality was not assessed.** Three inspections were scored before the amendment: control not accepted and variant accepted
  in one case, variant accepted in a second case whose control was not inspected. That is descriptive only. The registered
  quality rules (rule 2, B1 and B2) were not applied, so a variant that is accepted more often would not have been found.
- The amended design could miss a real saving. The amendment lists the chances, for example 14% to detect a true saving of
  15% if the log ratios scatter by 0.20. Here they scattered by 0.16.
- The cases come from two past orders (r24 and r25), 104 eligible of 141 recorded requests. Earlier summaries of that
  population existed before registration, so the experiment is neither blind nor prospective.

## Accounting

All 47 requests of stages A and B are accounted for: 44 Author replies (12 of stage A, 16 per arm of stage B) and 3 Inspector
replies. No retry, no unknown, no truncated reply, and the ledger is complete.

| Record in the private root | SHA-256 |
| --- | --- |
| `result/result.json` | `404a5648bdd02c3eba5b211d8ac072e691a8b782c957a448c17117edafc7e310` |
| `result/stage-b-phase1.json` | `55998153ff2592860c01667f1b5f56c287b07aaaad5c19217cf84b30bb515c8a` |
| `result/stage-b.json` | `d36ed0c99cf0634bd7f5330fdaa772632e9a3b87cba71153abd66540f513178d` |
| `result/stage-a.json` | `95cdbbc9f46cb3ca8f15f999bf94f3168ae6f9d45ea8ab8cf75b1d32f44c8706` |

- The interval was recomputed from the 32 token counts with a separate short script. It matches the stored result.
- The driver recorded stage B as `COMPLETE` at 22:50:02 UTC and the result stage at 22:51:45 UTC. Afterwards systemd killed four
  waiting helper processes of each unit after its stop timeout, so the journal records `timeout` for both units. The records
  were already written.
- The four Author replies of cases 1 and 2 were sent before the amendment, from 2026-12-22 23:33 to 2026-12-23 05:26 UTC, and
  count among the 16 cases. The other 28 followed under the second driver, from 2026-12-23 07:33 to 2026-12-24 22:50 UTC. The
  registered pacing rule pauses the replay while no production order is running, so this is not pure computing time.

[stage-b-result-summary.json](stage-b-result-summary.json) holds the token counts per case. The replies stay in the private root.
