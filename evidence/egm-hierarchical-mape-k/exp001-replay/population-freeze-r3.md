# EXP-001 population freeze — bounded Goldfish resolution

2026-12-20, isolated CPU qualification checkout. Scope is the immutable population-freeze implementation under the original prospective contract. No production capture acquisition, model calls or production changes were made.

| Candidate file | SHA-256 |
| --- | --- |
| factory/python/forge_factory/afo/exp001_replay.py | 36cd22436cddfba7e03476048cec40ea610f4da53f51b82f431d84e4439e1b0d |
| factory/python/tests/test_exp001_replay_population_freeze.py | 0b6ce8ba4eb1b5687663426613f4419d5903b148238bd10cf05c9e95f66a371d |
| factory/python/tests/test_exp001_replay_review_r2.py | 7b407487b065a4bcc3a27404695279e69fbbf394a4c11862861065d62fbf27f8 |

The preceding review identified four scoped issues. The resolution adds active-stage freeze and resume coverage, moves costly source verification under the production pacer, compares actual Git author and committer timestamps with the bound variant recipe, and recognizes QUEUED as nonterminal. Durable attempt, exact time cutoff, immutable object custody and closed manifest remain required.

A fresh-context, read-only EGM Goldfish using the official codebase-details persona and implementation-readiness standard independently verified all three file hashes and returned ACCEPT. It reviewed the active-stage test's pacing and no-reacquisition proof, actual Git timestamp fixture, and native status coverage. The review disclosed that its verdict concerns only this increment, with seal construction and Stage A/B qualification pending. The historical P0 timing remains blocked under the original prospective contract.

Reproduction from the reviewed checkout with its private qualification Python:

```sh
PYTHONPATH=factory/python python -m pytest -q \
  factory/python/tests/test_exp001_replay_population_freeze.py \
  factory/python/tests/test_exp001_replay_stage_guards.py \
  factory/python/tests/test_exp001_replay_review_r2.py
```

76 passed, zero failures. Private JUnit SHA-256 39a5fe322d95ddcc355274ab43158f1264a7e3478b32e36fc3208f670811ca92. End-to-end experimental execution NOT_RUN.
