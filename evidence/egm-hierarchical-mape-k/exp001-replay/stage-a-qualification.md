# EXP-D29-3 Stage A execution qualification

2026-12-21 UTC, isolated Omniverse2 CPU qualification. Candidate baseline 23866c555d3b4ea7af91ea19057929aa33d9cf5c.

| Reviewed file | SHA-256 |
| --- | --- |
| `factory/python/forge_factory/afo/exp001_replay.py` | `34b7f34542438990bc5834aaa96a6de223cfc5011d02c9944e674436663d5371` |
| `factory/python/tests/test_exp001_replay_execution_stages.py` | `0ac14e6df6f1f5b9309e61983de1472c97cd36751c9115b54ce435cc5b5f586b` |

## Independent review and resolution

Fresh-context Google EGM codebase-details reviewers read the installed persona and implementation-readiness standard, approved protocol and exact source/test hashes. The initial review returned REVISE. It identified retirement after the second UNKNOWN or lost custody, a lost pressure event between the pacer and sender, premature publication before sampler quiescence, missing whole-attempt validation, a lifetime budget applied to global rather than per-stage numbering, and zero-variance simulation. The first delta accepted the five other corrections and held whole-attempt validation. The next delta verified cross-attempt history and separate immutable-permission tests, with two residual issues in noncanonical filename aliases and mandatory pinned role receipts. The final bounded scope review returned ACCEPT for both fixes. The exact final source requires both pinned role receipt digests and rejects alias/extra attempt entries, terminal/retry violations, same-lifetime UNKNOWN retry and future or cross-stage lifecycle identity. The pacer latches one-shot pauses under the sampler lock, retains failed attempts, and publishes READY only after sampler completion and the final guard. Zero-variance simulation uses the registered decision thresholds.

## Reproduction

`CUDA_VISIBLE_DEVICES= PYTHONPATH=factory/python taskset -c 20-23 python -m pytest -o addopts= -q factory/python/tests/test_exp001_replay*.py`

332 passed, 1 skipped, zero failures in 26.06 seconds. 20 focused Stage A tests passed; static design validation 15/15. JUnit file is private, SHA-256 `b611bca539090148b6d7860f35fc0a3a64d3629eb2c0d6358ea8c45280ef5709`.

The Stage A runner is registered and remains disabled under `ENABLED_STAGES`. Actual M0 measurement, native CPU model loading, calibration and Stage B execution are pending the complete replay runner, scoring input closure, profile change and qualification. No production service or model was changed.
