# Measured impact

A self-contained summary, so that it travels with the package. Every number comes from stored run records in the
repository (`specs/023-high-integrity-vmodel-skills/evidence/impact-report.md` and `evidence/eval/`). Targets were
written down before the first run, and missed targets are reported as missed.

**Example:** the fictional Safety Supervisor (15 stakeholder needs, 7 constraints, product decisions). **Models:**
Claude Sonnet as author, GPT-6.1 Terra as inspector, through their CLIs with the owner's accounts.

## 1. What a reviewer still has to find (the main result)

Three pairs of finished requirement sets: in each pair, one call with a carefully written prompt (the package's rules,
"ask, do not guess") and the package's accepted set, written from the same inputs by the same author model (Claude
Sonnet). Every set was judged **fresh** by four judge set-ups. Requirements with a blocking or major defect:

| Judge and rubric | One call (3 sets, 274 requirements) | Package (3 sets, 236 requirements) | Pairs with fewer in the package |
|---|---|---|---|
| GPT-6.1 Terra, the package's inspector skill and checklist (run 6 pair only) | 23 of 97 (23.7 per 100) | 4 of 93 (4.3) | 1 of 1 |
| Claude Opus, the package's inspector skill and checklist | 81 (29.6) | 38 (16.1) | 3 of 3 |
| GPT-6.1 Terra, a neutral reviewer prompt | 53 (19.3) | 15 (6.4) | 3 of 3 |
| **Claude Opus, a neutral reviewer prompt** | **59 (21.5)** | **46 (19.5)** | 2 of 3 (run 4: 27.6 against 26.9) |

**What this shows.** The package's sets were reworked against two things: the package's checklist and the judgement
of GPT-6.1 Terra, its inspector in these runs. Every judge that shares one of them finds clearly fewer defects in the
package's sets. The one that shares neither finds about the same. The honest reading: the package reliably delivers what
it optimises for, and an independent reviewer has not yet confirmed fewer defects. Requirements in a set are not
independent, so the per-requirement test statistics (pooled Fisher p from about 0.00001 to 0.6 depending on the judge)
overstate the certainty; there are three pairs.

**Equal compute.** One call, then one plain review and one fix by the same model (run 6 inputs, 101 requirements):
Opus with the checklist 22.8 per 100 and Terra neutral 9.9, both between one call and the package; Opus neutral 16.8,
worse than both one call (15.5) and the package (15.1). Its fix round also raised the rule violations to 14.9 per 100.

**Next.** `specs/023-high-integrity-vmodel-skills/evidence/blind-review/`: 40 requirements, 20 from each arm of the run
6 pair, in random order with the arms hidden, for a person to score.

Counting rule, the same for every arm (`evaluation/residual_summary.py`): findings that only say the governance file is
absent are left out (the set-up gave no arm one), coverage-matrix rows are left out, a requirement counts once.
Records: `eval/residual-*.json`, `eval/neutral-*.json` (each with its `.found.json`), `eval/baseline-[4-7]*.json`.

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
so neither is the package's value. Fewer defects left for the reviewer is shown by three judge set-ups but not by
the most independent one (section 1), checks that are enforced instead of requested, and evidence a reviewer can verify. It
costs about 25 times the model time.

## 3. Seeded defects

23 defects were planted in a copy of an accepted set (two samples). The package's inspection named the defective item
for 91.3 % of them, a plain review by the same model for 84.8 % (only sample 2 was audited by reading each hit; Claude
wrote the corpus, the answer key and the audit). The pre-registered target, the right checklist class
for at least 80 %, was **missed** (56.5 % and 60.9 %).

## 4. Cost

- **Requirement stages (what is shown):** run 6 took 109 model calls and about 60 minutes of model time for 93 system
  and 104 software requirements, about 18 s per requirement, against under 1 s for one call. Tokens and money were not
  recorded for those runs; the presets now ask the harnesses for their usage, so new runs record it per call.
- **Person time:** the run 6 example needed 47 product decisions for 15 needs. How long that takes a person is not
  measured yet.
- **Experimental later stages (for scale only):** from full-V pass 62 the conductor recorded 1,039 calls, about 1.25
  billion prompt tokens (91 % from cache) and 8.6 million output tokens; the only measured money is $98.15 for 67
  inspector calls on the Anthropic API. That cycle has not been completed.

## 5. What is not measured yet

- **Person time.** Claude played the product owner in every run. A timed run by a person is prepared
  (`specs/023-high-integrity-vmodel-skills/evidence/person-timed/PROTOCOL.md`).
- **Correctness beyond inspection.** Two timing defects in run 6's accepted requirements passed its inspections and
  were found only when later stages designed and tested the code.
- **Scale and variance.** One fictional product and few runs per arm; model output varies between runs.
