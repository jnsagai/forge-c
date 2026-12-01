# Measured impact

A self-contained summary, so that it travels with the package. Every number comes from stored run records in the
repository (`specs/023-high-integrity-vmodel-skills/evidence/impact-report.md` and `evidence/eval/`). Targets were
written down before the first run, and missed targets are reported as missed.

**Example:** the fictional Safety Supervisor (15 stakeholder needs, 7 constraints, product decisions). **Models:**
Claude Sonnet as author, GPT-6.1 Terra as inspector, through their CLIs with the owner's accounts.

## 1. What a reviewer still has to find (the main result)

Finished requirement sets were judged **fresh** with the package's inspector skill (one item round over all items and
one set round, no rework). The judge for the headline is **Claude Opus 5.5**, a model from another family that judged
none of these sets before. Each pair shares its inputs: the package's accepted set of a run, and one call with a
carefully written prompt (the package's rules, "ask, do not guess") on that run's inputs.

| Inputs (decisions) | One call: with a blocking or major defect | Package: with a blocking or major defect |
|---|---|---|
| run 6 (`a7c519`) | 27 of 97 (27.8 per 100) | 17 of 93 (18.3) |
| run 5 (`6e0085`) | 33 of 99 (33.3) | 11 of 85 (12.9) |
| run 4 (`d825ac`) | 21 of 78 (26.9) | 10 of 58 (17.2) |
| **all three** | **81 of 274 (29.6)** | **38 of 236 (16.1)** |

- The package's set had fewer defective requirements in all three pairs; pooled, about 45 % fewer. Fisher's exact
  test on the pooled requirements gives p ≈ 0.0003, but requirements in one set are not independent, so the safer
  reading is 3 pairs out of 3.
- **Equal compute.** One call, then one plain review and one fix by the same model (three calls, run 6 inputs): 23 of
  101 (22.8 per 100). Better than one call, worse than the package (18.3), not significant on one pair (p ≈ 0.48); its
  fix round also raised the rule violations to 14.9 per 100.
- **The package's own inspector** (GPT-6.1 Terra, run 6 pair): 23 of 97 against 4 of 93. Part of that larger gap is the
  package fitting the inspector it was reworked against, so the independent figure is the one to quote.
- Severity grading differs between judges (Terra calls most of these blocking, Opus major), so the comparable count is
  blocking **or** major. Set-level findings are counted separately (Opus: 1 for the one-call set and 1 for the
  package's run 6 set, an unspecified latched mode that can lead to a reset loop).
- The one-call sets' defects are mostly contradictions with the given constraints and wrong values; those left in the
  package's sets include cases where a watchdog reset can interrupt a required reaction.

Counting rule, the same for every arm (`evaluation/residual_summary.py`): findings that only say the governance file is
absent are left out (the set-up gave no arm one), coverage-matrix rows are left out, a requirement counts once.
Records: `eval/residual-*.json` with their `.found.json`, `eval/baseline-[4-7]*.json`.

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
so neither is the package's value. Its value is fewer defects left for the reviewer (about 45 % fewer by an
independent judge over three pairs, section 1), checks that are enforced instead of requested, and evidence a reviewer can verify. It
costs about 25 times the model time.

## 3. Seeded defects

23 defects were planted in a copy of an accepted set (two samples). The package's inspection named the defective item
for 91.3 % of them, a plain review by the same model for 84.8 % (only sample 2 was audited by reading each hit; Claude
wrote the corpus, the answer key and the audit). The pre-registered target, the right checklist class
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
