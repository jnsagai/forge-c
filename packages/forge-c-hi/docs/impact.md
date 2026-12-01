# Measured impact

A self-contained summary, so that it travels with the package. Every number comes from stored run records in the
repository (`specs/023-high-integrity-vmodel-skills/evidence/impact-report.md` and `evidence/eval/`). Targets were
written down before the first run, and missed targets are reported as missed.

**Example:** the fictional Safety Supervisor (15 stakeholder needs, 7 constraints, product decisions). **Models:**
Claude Sonnet as author, GPT-6.1 Terra as inspector, through their CLIs with the owner's accounts.

## 1. What a reviewer still has to find (the main result)

Two finished requirement sets, written from the same inputs, were judged **fresh** with the package's inspector skill
(one item round over all items and one set round, no rework) by two different judges:

| Judge | Requirement set | Items | With a blocking or major defect | With a blocking defect | Blocking / major findings |
|---|---|---|---|---|---|
| **Claude Opus 5.5** (another family; judged neither set before) | one call, carefully written prompt | 97 | **27 (27.8 per 100)** | 1 | 2 / 31 |
| **Claude Opus 5.5** | package, run 6 (accepted) | 93 | **17 (18.3 per 100)** | 1 | 2 / 18 |
| GPT-6.1 Terra (the inspector run 6 was reworked against) | one call | 97 | 23 (23.7 per 100) | 20 | 24 / 6 |
| GPT-6.1 Terra | package, run 6 | 93 | 4 (4.3 per 100) | 1 | 2 / 8 |

**How to read it.** With the independent judge, the package's set holds about a third fewer defective requirements
(18.3 against 27.8 per 100). With the judge it was reworked against, the difference looks far larger (4.3 against
23.7): part of that is the package fitting its own inspector, so the independent number is the one to quote. The two
judges also grade severity differently (Terra calls most of these defects blocking, Opus major). The defects in the
one-call set are mostly contradictions with the given constraints and wrong values; those left in the package's set
include cases where a watchdog reset can interrupt a required reaction. One sample per arm.

Counting rule, the same for every arm (`evaluation/residual_summary.py`): findings that only say the governance file is
absent are left out (the set-up gave no arm one), coverage-matrix rows are left out, and a requirement counts once.
Records: `eval/residual-*.json` and `.found.json`.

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
so neither is the package's value. Its value is fewer defects left for the reviewer (about a third fewer by an
independent judge, section 1), checks that are enforced instead of requested, and evidence a reviewer can verify. It
costs about 25 times the model time.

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
