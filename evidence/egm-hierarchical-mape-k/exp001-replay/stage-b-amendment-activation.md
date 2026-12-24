# EXP-001 stage B amendment: qualification and activation (2026-12-23)

Protocol: [exp001-stage-b-amendment.md](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/exp001-stage-b-amendment.md).
Authority: the owner's recorded words, relayed by the coordinator. Not a signature. No result, promotion or production change
is established here.

| Item | Value |
| --- | --- |
| Public change | `b6019809` on `exp001-short-stage-b` |
| Private revision before / after | `926bdd3e` / `3d43f357e159359c32f2b552c8334818721a47f5` |
| Decision record SHA-256 | `ea1309119d7cbe3222027a43065602c49ffc8021680cb46c999f1c09a07d4981` |
| Receipt `run/stage-b-amendment.json` | `ed6a1773430209af2cabc2fbc0d4cc66fc60a227b43ab4618658af2a0c600f49` |
| CRE `Change` | `CHANGE-EXP001-STAGE-B-AUTHORS-FIRST`, evidence `4385142e7f63610d02be0e4ee054ac562174d6873a2a2ca5e4b83d1e8156604f` |
| Independent review | [ACCEPT, second round](stage-b-amendment-review.md), SHA-256 `406f1af4a843ef9d361bf3e3f92fdf2d1776963a91340605f1678768dcf9b4c3` |

- **Tests.** Full EXP-001 suite on the exact change over `5721fd16`: 436 tests, 435 passed, 1 skipped, no failures. On the
  private revision `test_profile_copy_changes_exactly_three_keys` fails, because it expects an unpatched `cpu.yaml` and that
  branch carries the approved patched one. Activation was rehearsed on a copy of the root mounted at the live path.
- **Review.** The first round returned REVISE with two must-fix items: a transient gate failure could invalidate a legitimate
  continuation, and the stop order could settle a final result. Both were fixed and reviewed again.
- **Stop.** The campaign wrapper was stopped at 06:59:45 UTC. The first driver was terminated at 07:31:52 UTC, after case 2's
  variant inspection had finished and been scored, with no request in flight. The launcher recorded stage B as `INCOMPLETE`
  (sequence 4, driver status −15). No final result was settled.
- **Kept.** All 6,576 inventoried records had the same SHA-256 after the restart. A full copy of the root was archived first.
- **Phase 1.** Started at 07:33:54 UTC as lifetime 5, the second of eight for stage B. The first new Author request (case 4,
  control) was sent at 07:34:38 UTC. No outcome value was read for the design, the review record or this file.
- **Open.** The phase 1 outcome, and everything after it.
