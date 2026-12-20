# EXP-D29-2 sample and seal qualification

2026-12-20, isolated model-free qualification. Final source SHA-256 identities

| File | SHA-256 |
| --- | --- |
| factory/python/forge_factory/afo/exp001_replay.py | 050f2ae96b8c8be9fd54d21aef4eba3bd7e2eea0ce399a82fbcc7754fc97d17f |
| factory/python/tests/test_exp001_replay_seal_builder.py | 80b461fa424af44869018efda9354e41c07978336bab556532b4ab749cdb6974 |
| factory/python/tests/test_exp001_replay_review_r2.py | 629cd8de85d4d25c73b2a565ab3950166501dbb336eb46530e7ac5092455766e |
| factory/python/tests/test_exp001_replay_authority.py | 72c0f850a920b27f7c8bdb302472fd410f714db7710cb8cc18d2f936a2fe855d |

The bounded independent EGM reviews used fresh contexts and the official codebase-details persona. Initial reviews returned REVISE, identifying missing immutable M0 measurement and treatment binding, reproducible cap/deadline evidence, negative result accounting, M0 row and individual evidence reconciliation, cross-mode grant refusal, final native fit semantics, full census reconciling all eligible and excluded captures, failure provenance, designated preseal proof at admission and full terminal object registration verification. The final delta review verified the exact four source/test hashes and returned ACCEPT after confirming the common preseal proof check and complete registration/frozen object verification at sample publication and read. No outstanding material boundary blocker remains in this increment.

The reviewed candidate retains actual M0 measurements, including native answer-only lengths, and verifies the unchanged provisional measurement and final fit separately. It seals all selected pairs with exact registered variant and revision binding, checks the complete frozen census and individual M0 records at publication and grant-bound read, recomputes caps, deadline, strata and allocation, and uses the frozen inspection receipts for hold classification. Synthetic two-order population digest c3e6a418870dccad72dce3b248274e1776485a31529451a1bc5a9a344d21fce9 and nonce 8d4299cedc9019e0893d8b4ceee78cc779f977212b668184675fd4bf3909112f are fixed regression vectors. The optional seal stage uses CPU runtime guards and remains disabled.

Test reproduction with the private qualification Python:
```sh
PYTHONPATH=factory/python python -m pytest -q factory/python/tests/test_exp001_replay*.py
```

313 collected, 312 PASS, 1 SKIP, zero failures. Private JUnit SHA-256 f85b70b7cb7b1fb33821c9d390c9773d76bfbe9e93e211b97595d48b5178b7de. No real population acquired, no reference model inference invoked, no production changes. Stage A/B/result orchestration, real private runtime and experiment execution remain pending D29-3/4.
