# EGM Stage 9 evidence for managed preflight selection

## Design review

The independent reviewers used the installed Google EGM 0.2.0 Codebase Details, Implementation Readiness and Style personas. The initial [selection design](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/het-managed-selection.md) at `275da6590bd5804d52c4b3867fdc752e70341fe1` had SHA-256 `a8f8c3438be44fbb45455226e59e487c6c0900c35b7fce2dca64a2285704fbbd`. The technical reviewers held the increment until the plan specified the durable commit, exact authority and historical terminal proof. Style found inconsistent references to `latest.json`, ambiguous lock outcomes and missing negative-case expectations.

The single technical design re-audit examined `b6cf27cbf3c2a038631eac229f4e13073629360e`, SHA-256 `2f9437660f3c08a172f0794df3a15ba48b5bdc214aca3394a1c4bce282b1d240`. The reviewers held a rename-visible receipt before directory sync, idle authority reconciliation, the full snapshot join and insufficient coverage of two eligible ordinals, lock contention and detach. The updated plan resolves these findings through directory sync at attach, advisory projection checks, explicit idle reconciliation through the private settlement poll, and signed native negative cases. Authenticated scheduling remains HM-T09c.

## First implementation audit

The independent audit of `6eb824548c8f1897da329406023cad3e9a680161` passed 11 focused tests. Its managed replay ran 16 checks in the first invocation and 24 in the second, including 16 reused results. Each state produced 85 item packets and one set packet. The ordered packet digest was `a423c9e7c00d22885097f296500e0daea980f1da31e0b2cf609b7d6332f42aa0` and the sealed verdict digest was `69f21ed31ce0738a73009ab2e2b051700e233563127a6e8e635119aad1dd4a5e` for all three states. Independent JUnit SHA-256 `096e5e721a972d4bc5b04fc682c87c1a0e80f518a2587cd0233bc83789861acd`. The parent regression passed 696 tests. JUnit SHA-256 `efc8405fdb861da7fa41081582816abe85b0b788f09b867c7938318083cb0f26`. These runs used the in-process packet fixture. The audit held the initial implementation despite those results.

| Audit finding | Correction in the candidate |
| --- | --- |
| The generated native stage cannot import the worker CLI from its `factory/python` package path. The earlier packet fixture adds the tools directory. | Share the checkpoint inventory inside the package and verify publication in a fresh process with the generated stage package path. |
| Selection and attach can open a replacement operations lock. Existing stage and worker paths already pin the original lock. The initial commit also needed boundary rechecks for worker custody and reader generation. | Check the original operations device and inode at selection, attach and projection. Reopen the named worker root and output and recheck generation before selecting. |
| Historical evidence does not join every managed result field to its attempt witness and can accept Boolean exit or counter values. | Reuse the exact typed report-to-result join and reject a noninteger exit code. Exercise re-sealed historical fixtures with incorrect claims. |
| The initial controller recovers all recognized stages, omits their bytes, and can hide a malformed prior selection behind a new ordinal. | Keep eligibility stages in the budget. Recover only the abandoned stage for the selected ordinal and verify the current eligibility before creating a new one. |
| The initial projection samples expiry too early and checks the signed renderer only for diagram reports. Corrupt advisory state can change a settlement response. | Verify regular Java and JAR inputs for all reports. Check authorization after input validation. Keep corrupt advisory reader state outside the terminal settlement result. |
| The operations guide still describes managed selection as future work. | Document the private controller, exact digest attachment, detachment, and the remaining authenticated launch scope. |

## Independent reproduction after correction

The independent correction audit at `c174ed03ee79f513bfc8f851d4b396b29aabad48` passed four tests for package-only progress publication, replacement operations lock refusal, Boolean exit refusal and mismatched witness counter refusal. Its JUnit SHA-256 is `cc0cba479cc3501e22b5c8d7f650dd623c8ad959338fb30312b0e4111b440518`. The parent replay passed 17 cases, JUnit SHA-256 `a84b2897f3df06d1600428da4866c3f576410872286c9ad9977b68cb4125a2b4`. The reviewer found three remaining boundary gaps involving package-only first settlement, a replacement worker lock after input verification, and signed files changing after the first authority check.

The exact boundary correction at `95c29745f9b37d549d75a2fecede9fa57964ac2a` uses package-native checkpoint reads during settlement, rechecks the original worker lock when reopening the named output at publication, and rereads the authority files after input validation. The independent rerun passed all three cases without a skip. It settled the worker and projected the attachment in fresh package-only processes and verified that replacing `worker.lock` or revoking the grant during input checks suppressed evidence in both progress files. JUnit SHA-256 `d5474857df7f7a6cc4a24de225ffb2597955f1c1a28536aef21a68862730913a`.

The final source passed 41 AFO service and line startup checks with the default data root and all 15 static design checks. Service JUnit SHA-256 `391bc9b2ce4651140c608639a7b5c8c2391f350fb3615441d85e383154277375`. The combined private checkout `8ab4b8fcca1240502a0f6247d2aded12cd80c84d` passed all eight grouped role-context and preparation tests with the accepted architecture fixture. Combined JUnit SHA-256 `e6349ef3e14acb10833bf3560f1a5d9be910fee60a423d7c916ebe65d8b210ba`. All 14 requirements and their design trace links passed the SDD check.

## HET-V03p qualification

Source `95c29745f9b37d549d75a2fecede9fa57964ac2a` passed all 704 scoped tests with zero failures, errors or skips. JUnit SHA-256 `ed2076cef04b12757904ebb9d3575b9c18489aa6b77b43e2d435cc74c57727df`. The signed worker settled the first cycle after 16 of 24 checks. The second reused those 16 and completed the remaining eight. The three native replay states each generated 85 item packets and one set packet. The packet list, independently sealed negative verdict, accepted source and architecture inputs, native order, graph, TOML and immutable checkpoints matched across all three. Both native progress files projected advisory evidence only in the attached arm. The report recorded zero model calls. This evidence closes the private managed worker and selection checkpoint HM-T09b.

| Reproduction identity | SHA-256 |
| --- | --- |
| Replay order | `6e2a7ff2d833173c1b5d36cf2a078987cda84a2c8fa2c5073a9987557362d2b7` |
| Deterministic worker report | `60809ea1757393827eb1c78e050f7b5cb47aca8dee9595fec320e0b6cc44ea95` |
| Managed eligibility receipt | `295c65889b61b908e92e4bbd6aea7f5d0dc5df83e3942c635686ef6fe4b1b260` |
| Ordered Inspector packet list | `a423c9e7c00d22885097f296500e0daea980f1da31e0b2cf609b7d6332f42aa0` |
| Sealed verdict in each state | `272a8a5e4d1529c6bb61f8496e1423fd46aa5666335e1bf059b737cf0ca1b698` |

## Reproduction

Use the reviewed PR #60 source, the existing virtual environment, a private user systemd manager, Java and the pinned PlantUML JAR. Set `FORGE_HET_NATIVE_REVIEW_FIXTURE` to an isolated native order with its first unit complete and `FORGE_HET_NATIVE_REVIEW_ARCHITECTURE` to the verified matching architecture. The cancellation regressions use `FORGE_HET_NATIVE_FIXTURE` for the separate sealed operation and static-diagram replay. Store JUnit and worker state in private directories. The managed fixtures enforce the real workload admission policy, including available memory.

```bash
PYTHONPATH=factory/python python3 -m pytest -q -rs -o junit_family=xunit1 \
  factory/python/tests/test_swe3_preflight_selection.py \
  'factory/python/tests/test_heterogeneous_preflight.py::test_native_staged_inspector_fixture_replays_same_packets[managed]'
```

For the scoped regression also include `test_swe3_preflight_execution.py`, `test_swe3_preflight_deadline.py`, `test_swe3_preflight_service.py`, `test_swe3_preflight_cohort.py`, `test_heterogeneous_preflight.py`, `test_swe3_cpu_preflight.py`, `test_swe3_design_run.py`, `test_swe3_native_progress.py`, `test_swe3_qualification_admission.py` and `test_swe3_task_recovery.py` from `factory/python/tests`, and `factory/release-manager/tests/test_packager.py`. Run `test_afo_m1_services.py` and `test_line_service_boot.py` separately with the default data root. Run `python3 tests/spec/validate_design.py` and the [SDD traceability check](../../../specs/014-durable-local-autonomy/extensions/hierarchical-mape-k/plan.md).

The controlled Inspector responses exercise native packet construction and verdict sealing. Assessment of model quality, CPU model throughput and mixed CPU and GPU load requires the later qualification increments. The authenticated Fabro launch remains under HM-T09c.
