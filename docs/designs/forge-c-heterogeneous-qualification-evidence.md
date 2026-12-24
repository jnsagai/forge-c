# Forge-C heterogeneous qualification evidence

**Date** 2026-12-17 UTC. **Candidate** `808190979c5c8b318fc46bd66a5c3e590ccd33bb`. **Integration baseline** draft [PR #59](https://github.com/jnsagai/forge-c/pull/59) at `84a6892c83f4553c4fb99cd274ea7cf4f8e3ef54`, stacked on [PR #58](https://github.com/jnsagai/forge-c/pull/58). Results here describe isolated read-only replay and regression verification.

| Check | Result | Evidence |
| --- | --- | --- |
| Source and dependency identity | Verified full candidate revision and its common base `a22e48c5`. Shared SWE.3 phase and preflight files match before applying the lane patch. The source branch also carries unrelated CPU/NPU laboratory history. | Candidate-specific diff is `10f629c6..80819097`. A dedicated review branch can carry the scoped patch without the laboratory history. |
| Targeted regression | 576 passed. Includes preflight, compute profiles, task recovery, staged SWE.3, and legacy packaging. | Private JUnit SHA-256 `76fb2db95072a394ede56a5da33fe3c28191ab4738c2084dd4f96fa6fa80b55a` |
| Static design | 15 passed. | `python3 tests/spec/validate_design.py`, log SHA-256 `e18bc51c31466b3289bf0430bf88f5d091613381a8034655ff03cf20ced475a0` |
| Default disabled | CLI returned `DISABLED` and created no worker root. | Copied native replay and unchanged tracked configuration. Regression also covers the normal inspection path with no optional attachment. |
| Default memory floor | Three offline candidate trials deferred at `MEMORY_HEADROOM` against the 16 GiB floor. | Report SHA-256 `24075ce4fe6dc6af3e8402071609132ea6825e4388b55e3483c6ba9905ebc334` |
| Workstation-only 4 GiB floor | Three pairs passed five checks each, including native PlantUML, with the same sealed receipt `aa08687870adabffb97456c0994a01d45993909ea82041b96cbda077f308f2c3`. Existing/candidate median 1.623/2.084 s. Three trials are insufficient for a tail estimate or a productivity claim. | Report SHA-256 `e91a3d62433e4f5884bea59173cc586267a228590fa78c2f8d25f3148981532b` |
| Stop and rollback | The isolated copied policy transitioned from enabled to disabled after two `BACKLOG` cycles and one `PASS`. The next call returned `DISABLED` and the complete worker file digest listing stayed identical. | Listing SHA-256 `f2a0436918c4b627dbd930b146d6d12fe4abcf27059f511b2899f8d126ae1e67`. Hard process timeout and GPU interference belong to the isolated mixed-workload qualification. |
| LLVM MC/DC | Unverified with the current workstation Clang 12. | The original native GCC host demo passed. No new coverage claim. |

The focused command used `PYTHONPATH=factory/python`, `FORGE_REPO_ROOT` set to the candidate worktree and `FORGE_DATA_ROOT` set to the existing isolated PlantUML tool cache. The test selection was `test_swe3_cpu_preflight.py`, `test_heterogeneous_preflight.py`, `test_compute_profiles.py`, `test_swe3_task_recovery.py`, `test_swe3_design_run.py` and `factory/release-manager/tests/test_packager.py`. The CLI replays used the archived five-check fixture, native worker-root lock convention and separate policy copies. The original source, accepted architecture and isolated order envelope matched their archived proof. No private inputs or traces are included here.

| Phase | Current result |
| --- | --- |
| HET-R0 | Deterministic replay and disable rehearsal passed in scope. Accepted work products/hour and incumbent GPU QoS remain unmeasured. |
| EXP-HET-001A | BLOCKED pending an authorized isolated hardware-equivalent GPU or idle qualification window. R24 still uses the production GPU. |
| EXP-HET-001B | BLOCKED pending the same resource and a verified completed A baseline. |
| EXP-HET-001C | BLOCKED pending qualified B, reviewed resource arbitration and owner authorization. |
| EGM integration | The owner approved the independently reviewed architecture. R2-B05 and R2-B06 hold native integration pending exact reader and worker contracts, verification and scope approval. [Feature 014 extension](../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/spec.md) |

The scoped implementation is available for independent code review in draft [PR #60](https://github.com/jnsagai/forge-c/pull/60) at `271db3060cb5220bfccdb814c433ea77b08a303b`, based on PR #58. The implementation and regression files are byte-identical to their source in `80819097`. The scoped branch passed 573 targeted tests and all 15 static design checks. Its private JUnit evidence SHA-256 is `1bf4e08b8349396cf2c1dbe192cd2a6178e88fec4a6dbebbfa1e4e43870687ff`. The earlier 576-test run covered the separate compute profiles as well. PR #59 remains the gated integration target.

## Source review limits to carry into Goldfish review

- The optional report currently attaches to inspection progress. The code still calls the same Inspector with the same workload. HET-R0 tests evidence equivalence and rollback. Whether any matching isolated factory run closes accepted work faster remains an experiment question. [Progress attachment and Inspector call](https://github.com/jnsagai/forge-c/blob/271db3060cb5220bfccdb814c433ea77b08a303b/factory/python/forge_factory/lrtx/swe3_phase.py)
- The current lane samples CPU and RAM at admission and checks the enabled flag, terminal-order state and deadline at cycle boundaries. A mixed workload also needs a measured in-flight production guard in the existing supervisor/launcher. The standalone lane is therefore suitable for isolated deterministic work within its policy, while A/B/C depend on the additional host and GPU measurements. [Admission and cycle boundary](https://github.com/jnsagai/forge-c/blob/271db3060cb5220bfccdb814c433ea77b08a303b/tools/swe3_cpu_preflight.py)
- The existing service wraps preflight in `flock`, while the optional lane takes the same lock internally. The review candidate leaves the installed service template intact. The approved isolated configuration must assign lock ownership exactly once before it enables the optional lane. [Existing service wrapper](../../deploy/systemd/afo/forge-swe3-cpu-preflight.service.in)
