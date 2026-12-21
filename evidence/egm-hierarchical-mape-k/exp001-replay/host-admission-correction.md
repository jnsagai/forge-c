# Private CPU host admission corrective action

During the first actual M0 admission, both the M0 and the attempted result launch returned `SERVING_INSTANCE_REFERENCE_INVALID`. No lifetime, frozen population, request ledger, model generation or product change was created. The preserved private root is `exp001-campaign-20261221` (R_code `bc1725397c8c95562fbf19ff380d040b1dd4d96a`). The captured raw profile digest `fd00ce59ea9a69203918d13243f6df74c8d8e13629552e97db4364cb6c28795a` did not equal the native managed-profile identity `cdfeec38ab4d7452a1919c005e2f67ea8b270ed8da34d44794c5052cb618a4b4`. The service projection had mode 0600 and the root matched. The reference profile and resolved effective data participate in the existing native digest. The launcher now obtains that digest through `lrtx.profile.load` and aligns result verification, campaign environment and native serving-instance projection.

## Corrective and preventive evidence

`CAPA-EXP001-CPU-PROFILE-IDENTITY` in the private qualification CRE store (`scratch/exp001-profile-identity-cre-state`) reached EFFECTIVENESS_OBSERVING through the existing guarded registry. `RPR-EXP001-CPU-PROFILE-IDENTITY` is a deterministic module-agnostic reproducer in the existing manifest. All three native CRE runs used Bubblewrap verification isolation.

| Role | Revision | Verdict | Native run |
| --- | --- | --- | --- |
| Baseline | `e06a22b8` | SYMPTOM_PRESENT | `rr-bdf6d90b35a25a5554f9` |
| Candidate | `7d2b5f96` | SYMPTOM_ABSENT | `rr-d5e18e3fc59a3cf9924d` |
| Regression | `0dc1372f` | SYMPTOM_ABSENT | `rr-12c929144179df387279` |

Log digests baseline `7e2eadd9439613867d43b9b8efa7ccaa978cf00d099528477dc9980220dfcd7b`, candidate and regression `96fe637c51b1566355cadbb9678fdb0db7d6977e7b196b95a0377576de2c9fce`. Existing registry verified the cause, registered the fix and prevention. Longer-term effectiveness remains open.

Fresh official EGM codebase-details Goldfish independently ACCEPTed the scoped correction, checking native effective digest, fail-closed serving identity, stage outcome profile binding and holder path. Exact reviewed source hashes: replay `df4b3583222c8f25a6fea3da75028162ba18856f1356a1850c2848251971ceca`, launcher `e83e4a089a029cec8a7593bfe8f598706c080ff4cf52b88385d5b4fcf0960eea`, launcher test `3c263412208b6cdbaece5e543255cb16e3341bc3e60ad99b1c8d112441afe0eb`, private campaign script `eac388d72a0eff5af13d25ef65d9284578c3e0196087c48b2327eb8857e270bd`. Focused regression **21 passed**. Reviewer did not run models.

## Matched regression evidence

Clean main `66991dcd` and activation candidate `e06a22b8` used the same 25 existing changed test files as the common census, with the candidate also running newly added files. Of 444 shared test IDs, all 401 previously passing tests still passed, 4 remained skipped, 16 previously failed tests passed, and 23 previously failed tests still failed. The candidate initial broader run had 1950 pass, 79 skip, 24 fail, 13 setup errors. All 14 new failing/error cases belonged to the CPU qualification host test file: the root-filesystem temporary path was refused by the durable-volume guard, and a relative PYTHONPATH became invalid in the provider namespace. Repeating that entire file with a private temporary directory on the mounted qualification volume and absolute PYTHONPATH yielded **26 passed**. Native RCC CTest passed on both trees. The exact existing failure set and host rerun JUnit records remain indexed privately; no preexisting failures were reclassified as passing.

The private qualification successor `exp001-campaign-20261221-r2` is required because the prior immutable launch records bind the failed R_code. The prior attempt did not acquire population data. New R_code `d615d2c00ab25d57ecc4fbefecf76d46d67234f8`, approved retrospective registration SHA `daa34c989e3709aac02c90cc213dd79b522c9b91f0c3b4c30abd78f7564b0795`, private profile-change SHA `5c8e442d4e2eb995866fc126328a9ce30f9efabd6295f3e90789de5ed6d1e85a`. The second host admission successfully established the first provider lifetime and interpreter binding and started M0 population freezing at 04:52 UTC. Actual sample feasibility, generation and independent outcome review are pending. GPU production remains unchanged.
