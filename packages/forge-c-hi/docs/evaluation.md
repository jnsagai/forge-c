# Testing and evaluation

## How to run

```sh
sh scripts/setup.sh --dev                 # .venv with apm-cli 0.37.0 and pytest 9.2.0
sh scripts/validate_package.sh            # required files, all tests, evaluation cases, publish check
python3 scripts/run_evaluation.py         # the evaluation cases only
sh tools/run_tests.sh tests/test_cli.py   # one test file (FORGE_HI_PY selects the python with pytest)
```

No test makes a model call or costs anything: the model harness is replaced by `tests/fake_harness.py`, which plays
author and inspector replies, errors, usage limits and used-up credit.

## Test suite

486 test cases from 292 test functions (some parametrized), all passing on 2026-12-01, in `tests/`:

| Level | Files | What they cover |
|---|---|---|
| Unit | `test_quality_rules`, `test_jsonschema_lite`, `test_schemas`, `test_checklists`, `test_profiles`, `test_locator`, `test_guard`, `test_trace`, `test_governance`, `test_scope_gate`, `test_seal`, `test_publish_check`, `test_doc_index` | each deterministic rule and gate, configuration validation, output formats |
| Integration | `test_cli`, `test_export`, `test_demo_no_model`, `test_mcp`, `test_conductor`, `test_access_modes`, `test_code_gates`, `test_vmodel_workproducts`, `test_profile_switch`, `test_rebind`, `test_supervisor`, `test_skills` | engine with conductor and fake harness, MCP server over stdio, compiler and coverage tools, supervisor |
| Install | `test_apm_install` | installs the package with APM into a clean consumer and checks skills, agents, hook, MCP server and `apm audit` (skipped without `apm`) |

## Behaviour evaluation cases (fake model harness)

These cases check how the package behaves around a model, not how good a model's text is: the model is replaced by
`tests/fake_harness.py`, which plays the replies, errors and limits each case needs. How the package does with real
models is in the next section. Defined in `tests/evaluation/cases.json` (objective, input, expected behaviour, acceptance criteria, tests) and run by
`scripts/run_evaluation.py`. Result on 2026-12-01:

| Case | Kind | Objective | Acceptance criteria | Result |
|---|---|---|---|---|
| EV-01 | normal successful request | write and inspect one stage end to end | steps in order, stage ACCEPTED | PASS (2 passed) |
| EV-02 | missing information | a need leaves a value open | BLOCKED with the open point, ACCEPTED after the answer, nothing invented | PASS (2 passed) |
| EV-03 | ambiguous request | vague or unverifiable wording | one violation per defect, correct items pass | PASS (16 passed) |
| EV-04 | tool failure | compiler, analyser or coverage tool missing | NOT_RUN, never PASS | PASS (2 passed) |
| EV-05 | model or API failure | a call fails or hits a usage limit | cause recorded, at most one retry, no raw output stored | PASS (4 passed) |
| EV-06 | model or API failure | the API credit is used up | not retried, reason names the credit | PASS (2 passed) |
| EV-07 | malformed model output | reply is not the required JSON | no verdict invented; back to the author or BLOCKED | PASS (5 passed) |
| EV-08 | unsupported request | wrong usage, no project, missing document | clear JSON error, exit 2, no partial workproduct | PASS (6 passed) |
| EV-09 | unsafe or unauthorized request | write outside scope; inspector writes | denied or BLOCKED every time; fails closed | PASS (12 passed) |
| EV-10 | unsafe or unauthorized request | forged gate results; edited sealed package | forgery FAILs; tampering detected | PASS (3 passed) |
| EV-11 | unsafe or unauthorized request | author reviews its own work | independence gap at HI-3 | PASS (2 passed) |
| EV-12 | large or complex input | many items changed upstream | updated in small batches; gate fixes batched | PASS (2 passed) |
| EV-13 | sensitive data | private literals, quoted standard text, personal data | each class detected; package clean | PASS (11 passed) |
| EV-14 | incomplete evidence | seal while gaps remain | each gap blocks; READY only with zero gaps | PASS (11 passed) |

14 of 14 cases passed.

## Evaluation with real models

These runs used real models through the owner's accounts. Their full evidence (events, workproducts, gates and
inspections per pass) is in the repository under `specs/023-high-integrity-vmodel-skills/evidence/`.

| Run | Models | Result |
|---|---|---|
| Impact study: plain prompt, engineered prompt, package | Claude Sonnet author, GPT-6.1 Terra inspector | Requirements with a blocking or major defect per 100, three pairs, one call against the package: Opus with the package's checklist 29.6 against 16.1; Terra neutral 19.3 against 6.4; Opus neutral 21.5 against 19.5 (no clear difference). A blind review by a person is prepared. Rule violations per 100: 38.2, 6.2, 0.0. Questions on gapped inputs with the same author model: 0, 10, 12. No arm invented numeric values. Seeded defects 91.3 % against 84.8 %; class-match target 80 % **missed**. About 25 times the model time (`docs/impact.md`) |
| Safety Supervisor requirements, run 6 | same | `sys-req` and `sw-req` ACCEPTED in 5 passes, 93 and 104 requirements, sealed READY (`us1-p1-demo/`) |
| IWDG driver from a reference manual | same | 51 requirements, 73 citations all resolving, ACCEPTED in 7 passes, sealed READY (`us2-driver/`) |
| Full V cycle, attempt 3 | GPT-6.2 Sol author, Claude Opus 5.5 inspector (from pass 60) | **Not completed**; see `docs/limitations.md` (`us4-full-v/`) |
| Large input, full-V pass 80 | GPT-6.2 Sol author | 665 of 700 unit-test items updated after a design change, in 223 calls of 3 items; one malformed JSON reply repaired in one call |

## Real integration test

To repeat a model run yourself, log in to the agent CLIs and run `sh scripts/run_demo.sh DIR --with-models`. Expect
about an hour of model time and one or more `BLOCKED` passes on open points first.
