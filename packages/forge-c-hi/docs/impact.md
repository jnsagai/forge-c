# Measured impact

A self-contained summary, so that it travels with the package. Every number comes from stored run records in the
repository (`specs/023-high-integrity-vmodel-skills/evidence/impact-report.md` and `evidence/eval/`). Targets were
written down before the first run, and missed targets are reported as missed.

**Example:** the fictional Safety Supervisor (15 stakeholder needs, 7 constraints, product decisions). **Models:**
Claude Sonnet as author, GPT-6.1 Terra as inspector, through their CLIs with the owner's accounts.

## 1. What a reviewer still has to find (the main result)

The same independent inspector (GPT-6.1 Terra, the package's inspector skill, one item round and one set round, no
rework) judged two finished requirement sets **fresh**, written from the same inputs:

| Requirement set | Items | Requirements still holding a blocking defect | Blocking findings | Major findings |
|---|---|---|---|---|
| One call with a carefully written prompt (the package's rules, "ask, do not guess") | 97 | **20 (20.6 per 100)** | 24 | 6 |
| The package's accepted output (run 6) | 93 | **1 (1.1 per 100)** | 2 | 8 |

Counting rule, applied to both arms alike: findings that only say the governance file is absent are left out (the
test set-up gave neither arm one, and both got that complaint); coverage-matrix rows are left out; a requirement
counts once however many blocking findings name it. Unadjusted counts are in the records.

The blocking findings on the one-call set are mostly contradictions with the given constraints (detection "at the
instant" a limit expires where the constraints allow 100 µs; an unconditional watchdog refresh where servicing must
stop at a fault) and wrong values. They are the kind of defect a human review exists to find; the package's inspection
and rework removed nearly all of them before review. The package's set has slightly more major findings, and the one
blocking defect it still holds (SYS-SUP-025, a safe-state timing that a watchdog reset can interrupt) passed its own
inspections. Records: `eval/residual-engineered.json`, `eval/residual-package.json` and their `.found.json`.

## 2. Three ways to write the same requirements

| | Plain prompt | Carefully written prompt | Package |
|---|---|---|---|
| Rule violations per 100 requirements (package's own wording rules) | 38.2 | 6.2 | 0.0, enforced by a gate |
| Questions recorded on inputs that still had gaps, same author model | 0 | 10 | 12 (run 3) |
| Numeric values not found in the inputs | 0 | 0 | 0 (3 derived bit widths) |
| Trace coverage | 100 % | 100 % | 100 %, re-checked when sealed |
| Evidence | a JSON file | a JSON file | hashed review package, READY or BLOCKED, verifiable |
| Model time per requirement | under 1 s | under 1 s | about 18 s (run 6, both stages) |

**How to read it:** a good prompt closes most of the wording gap and asks about as many questions with the same model,
so neither is the package's value. Its value is that a set comes out with far fewer defects left for the reviewer
(section 1), with the checks enforced instead of requested, and with evidence a reviewer can verify. It costs about 25
times the model time.

## 3. Seeded defects

23 defects were planted in a copy of an accepted set (two samples). The package's inspection named the defective item
for 91.3 % of them, a plain review by the same model for 84.8 %. The pre-registered target, the right checklist class
for at least 80 %, was **missed** (56.5 % and 60.9 %).

## 4. Cost

From full-V pass 62 on, the conductor records every call's tokens: 1,039 calls, about 1.25 billion prompt tokens (91 %
from cache) and 8.6 million output tokens. The only measured money is $98.15 for 67 inspector calls on the Anthropic
API, about $1.46 per call. The requirement demo predates the recording.

## 5. What is not measured yet

- **Person time.** Claude played the product owner in every run. A timed run by a person is prepared
  (`specs/023-high-integrity-vmodel-skills/evidence/person-timed/PROTOCOL.md`).
- **Correctness beyond inspection.** Two timing defects in run 6's accepted requirements passed its inspections and
  were found only when later stages designed and tested the code.
- **Scale and variance.** One fictional product and few runs per arm; model output varies between runs.
