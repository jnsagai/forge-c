# EXP-D29-1 registration and immutable per-order acquisition

Independently reviewed candidate, 2026-12-20. Exact SHA-256 identities

| File | SHA-256 |
| --- | --- |
| factory/python/forge_factory/afo/exp001_replay.py | 03f3f8936a6b7c5c049efae65a8a7739d67a17d0380e40ba880f313eea50d119 |
| factory/python/tests/test_exp001_replay_population_freeze.py | 9c727fb305d14b31614d0b74d13e39c730406336d7bd11520cfddd9a1ae8a438 |
| factory/python/tests/test_exp001_replay_review_r2.py | cfc3639634eba159410218c0d6b794faa4fbfee6108b07265caf127f17f05c12 |
| evidence/egm-hierarchical-mape-k/exp001-replay/retrospective-review.json | 806fe9edf89a2acb0bff268582764d5cc6cbee793da18a50f64afa8f36127e58 |

Fresh-context official EGM codebase-details review round 1 returned REVISE. Resolutions verify each registered variant pair before enumeration even with a broken reconstruction chain, bind canonical task evidence paths to their own order, compare exact native terminal state and timestamp before acquisition, and enforce mandatory version-2 attempt/manifest field and projection equality. Round 2 used a fresh context, verified all four identities and returned ACCEPT with no outstanding major or blocker in this increment. The independent scope ends at registration, frozen population, and active M0 per-order propagation.

The private qualification environment ran all replay tests with `PYTHONPATH=factory/python python -m pytest -q factory/python/tests/test_exp001_replay*.py`. 287 passed, one skipped, zero failures (288 collected). Private JUnit SHA-256 8be40b7563bbf32177b1f5c64a795d596472628a208c946dfe3f9d5382f58c75. The skipped host-dependent test remains separately qualified only where actual host evidence is available.

The actual approved variant record and Appendix A hashes were verified, and the two private Rp/Rv clones passed `verify_variant_binding` using a synthetic registration instant later than the recipe. For each of r24 and r25, actual Git author and committer timestamps were both 2026-12-20T02:00:00+00:00, matching the original recipe. No actual registration was published, no production population was acquired, and no model inference was invoked.

D29-2 sample and seal, D29-3 stage/runtime qualification and D29-4 observed experimental outcome remain NOT_RUN. The original prospective chronology guard remains supported.
