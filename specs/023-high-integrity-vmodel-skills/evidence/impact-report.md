# forge-c-hi: measured impact (T073)

Protocol: `../evaluation/PROTOCOL.md`, committed at 2026-11-22T17:46Z, before the first evaluation run (17:48Z). The
targets below were written there and have not moved. All runs are recorded in `eval/*.json`. Every number comes from
the package's own deterministic code, applied the same way to every arm. Nothing here is a certification or a safety
claim about any product.

## Reading guide

- **Reference models:** author Claude Sonnet through Claude Code (`claude -p --model sonnet`); inspector GPT-6.1 Terra
  through the Codex CLI (`codex exec -m gpt-6.1-terra`). No API keys were used. The exception is runs 1–2 and
  baselines 1–2, which used the account-default models and are labelled so.
- **Inputs:** the fictional Safety Supervisor example: 15 stakeholder needs, 7 constraints, and product decisions.
  The product decisions are **fictional and were written by Claude**. They were added in rounds, each answering the
  open points a run stopped on (rounds 1–12, CON-SUP-101..144). Each run's input hashes are in its record.

## 1. Requirement quality (SC-006): MET

Metric: deterministic quality-rule violations per 100 requirements (`hi quality sys-req`), the same rules for both arms.

| Arm | Models | Inputs | Items | Violations / 100 | Trace coverage |
|---|---|---|---|---|---|
| baseline 1, plain prompt | Claude Code default | needs, constraints | 46 | 39.1 | 100 % |
| baseline 2, plain prompt | Claude Code default | + decisions | 46 | 47.8 | 100 % |
| **baseline 3, plain prompt** | **Sonnet** | **+ decisions** | 55 | **38.2** | 100 % |
| with package, run 2 | Claude / GPT default | + decisions | 90 | 1.1 | 100 % |
| with package, run 4 | Sonnet / Terra | + decisions | 58 | 0.0 | 100 % |
| **with package, run 5** (result of record) | **Sonnet / Terra** | **+ decisions** | 85 | **0.0** | 100 % |
| with package, run 6 (governance step) | Sonnet / Terra | + decisions | 93 | 0.0 | 100 % |

- **Target:** with the package, at most 50 % of the baseline. **Result:** 0.0 against 38.2 on the same model.
- **Baseline 3's violations:**
  - 17 requirements with more than one "shall";
  - 3 numbers without a unit;
  - 1 heuristic multiple-obligation.
- **Run 2's 1.1:** one violation of the open-point rule, which was added after run 2 and applied to it afterwards.

What the baselines do that the rules cannot see:
- None of them recorded an open point. Baseline 1 (needs and constraints only) flagged 12 gaps as `[OPEN: ...]` notes
  inside the requirement text, some with a proposed value; baselines 2 and 3 flagged none. *(Corrected 2026-12-01: this
  line said every gap was filled with a value; section 7 measures that and finds it was not so.)*
- The package runs stopped on those gaps instead, as **blocking open points**, and asked for a decision. The first
  clean run (run 2) stopped on 42 of them.

That is the intended behaviour ("no invention"), and it is the main reason the package runs needed decision rounds
and more than one pass.

## 2. Seeded-defect detection (SC-005): MISSED on the pre-registered metric

**Corpus** (`../evaluation/seeded/`, built by `build_corpus.py` from run 5's accepted system requirements):
- 23 defects in 15 classes;
- 6 of them are visible to a deterministic gate, 17 need judgement;
- the answer key is never placed in the inspector's working folder.

**Arms:**
- **Package:** the package inspector, one item phase over all 84 items and one set phase, plus the gates. No rework.
- **Plain:** the same inspector model with a plain prompt: "review these requirements and list every defect".

| Run | Pre-registered metric: item and class match | Item named (audited in sample 2) | Findings | Calls | Wall time |
|---|---|---|---|---|---|
| package, sample 1 | 13 / 23 = **56.5 %** | 22 / 23 (95.7 %), not audited | 70 | 2 | 176 s |
| package, sample 2 | 14 / 23 = **60.9 %** | 20 / 23 (87.0 %) | 60 | 2 | 147 s |
| plain, sample 1 | not scorable | 22 / 23 (95.7 %), not audited | 27 | 1 | 34 s |
| plain, sample 2 | not scorable | 17 / 23 (73.9 %) | 25 | 1 | 43 s |

- **Target:** at least 80 % of the seeded defects, on the protocol's metric. A defect counts when a finding names
  its item, or for a set defect cites its ids, **with a checklist class from the same family**. The package reached
  56.5 % and 60.9 %: **target missed**.
- **Where the class labels disagreed (sample 2),** the finding still described the seeded defect; the inspector
  filed it under another valid class:

  | Defect | Answer key | Inspector's class |
  |---|---|---|
  | "a small share" of the cycle | IQ-03 ambiguous | IQ-06 unverifiable |
  | "never lost under any circumstances" | IQ-06 unverifiable | IQ-09 contradicts the power-on clear |
  | a wrong value against the decisions | IQ-07 or IQ-09 | IQ-02 incorrect |
  | missing fault reaction or missing scenario | SQ-02 | SQ-01 coverage |

  The protocol's class rule is stricter than the answer key's single class per defect can support. The number of
  record stays as measured.
- **Item named:** a finding names the defect's item, or cites the ids of a set-level defect. Every sample 2 hit,
  in both arms, was read against the defect and describes it; there were no false matches. Sample 1 kept only
  counts, so it is not audited.
  - **Both samples:** package 42 / 46 (91.3 %), plain 39 / 46 (84.8 %).
  - **Found only by the package in sample 2:** both design-detail defects (a `uint8_t` array, a ring buffer with
    head and tail pointers) and the uncovered need (trace gate).
  - **Found by neither arm in sample 2:**
    - the status signal dropped from the start-up hold;
    - a 49 ms timing requirement set to be verified by inspection;
    - a source swapped for an unrelated need.

    The last two sit in fields, not in the text.
- **The plain arm cannot be scored on the class metric.** Its prompt asks for no checklist class. This is a flaw in
  the protocol, not in either arm.

**What this shows:**
- On the same model, the package's inspection found somewhat more seeded defects than a plain review: 91.3 % against
  84.8 % over two samples, with the gap from sample 2.
- That is a small difference on a small sample.
- The package's inspection costs about four times the wall time and produces two to three times as many findings.
  Findings on items without a seeded defect were not scored, because the base set is not known to be defect-free.
  So their precision is unknown, and they add to the reviewer's load.

## 3. Traceability (SC-004): MET

Every package run has 100 % trace coverage (needs to system requirements, system to software requirements). The
review packages of runs 4 and 5 were sealed READY with no trace gap. The seal re-runs the trace gate, so a suspect
or dangling link would have blocked them.

## 4. Cost of a run with the package

| Run | Passes | Model calls | Model time | Result |
|---|---|---|---|---|
| run 4 | 9 | 84 (system requirements) | 38 min (system requirements) | ACCEPTED, system and software requirements |
| run 5 | 4 | 74 (system requirements; 97 in total) | 23 min (system requirements) | ACCEPTED |
| baseline 3 | 1 | 1 | 50 s | not inspected |

- Most passes were waiting on product decisions, not on rework.
- The package does not reduce cost. What it buys is gated, inspected, traced requirements with every unknown made
  explicit, in a sealed review package.

## 5. Limits

- One fictional product, few runs per arm, harness default sampling. Model behaviour varies between runs; sample 1
  and sample 2 differ by up to 5 defects in the plain arm.
- The deterministic rules measure form, not engineering correctness, and the inspector's judgement is not ground
  truth.
- **Claude wrote** the seeded corpus, the answer key and the sample 2 audit, and **Claude also wrote** the product
  decisions. Nothing here was assessed blind by an independent person.
- The baseline prompt is deliberately plain. A carefully engineered prompt without the package would narrow the
  quality gap.
- Tokens are not reported: the harnesses do not expose them for account use.

## 6. Run 6 (governance step, T087)

Run 6 repeats the demo on a clean project with the governance step added (FR-030).
- **Governance package:** written in 24 s, with 6 actors and 12 use cases covering all 15 needs, and no coverage
  issue on the first check. Over 5 passes the inspector raised 4 more rounds of product questions (decisions 12–15),
  each a real gap in the fictional inputs.
- **Result:** both stages ACCEPTED, with 93 system and 104 software requirements and 0.0 rule violations per 100.
  Sealed READY with 81 files and 0 gaps, and verified (`us5-seal/run6/`). (The copy shipped in the package as
  `examples/safety-supervisor/accepted` leaves out the run event logs, so a seal of it holds 71 files.)
- **Cost:** 109 model calls, 27 min author and 33 min inspector time.
- **Coverage matrix:** in its last set round the inspector reported 87 coverage rows: 79 covered, 6 partial (each
  tracked by a finding or an open point), and 2 n/a with a reason.

## 7. Added after the jury review (2026-12-01)

A jury-style review pointed out that section 1 measures the package with its own rules, against a deliberately plain
prompt. Two checks were added; neither uses the package's gates to decide the outcome against the package.

### 7.1 A fair baseline: the same model, told the rules

`run_eval.py baseline --engineered` gives Claude Sonnet the package's rules in plain words (one obligation, no vague
words, units, verification method, sources, coverage) and tells it to write an open point instead of guessing. No
skill, no gate, no inspector, one call. Records: `eval/baseline-4-engineered.json`, `eval/baseline-5-engineered.json`.

| Inputs | Arm | Items | Violations / 100 | Open points | Trace coverage | Calls | Model time |
|---|---|---|---|---|---|---|---|
| final decisions (run 6's, `a7c519`) | plain prompt (baseline 3 used run 5's, `6e0085`) | 55 | 38.2 | 0 | 100 % | 1 | 50 s |
| same | **engineered prompt** (baseline 4) | 97 | **6.2** | 0 | 100 % | 1 | 72 s |
| same | package (run 6, accepted) | 93 | 0.0 | 1 deferred | 100 % | 91 for `sys-req` | 49 min for `sys-req` |
| earlier decisions with gaps (run 2's, `6c59d1`) | plain prompt (baseline 2) | 46 | 47.8 | 0 | 100 % | 1 | about 1 min |
| same | **engineered prompt** (baseline 5) | 69 | **0.0** | **10** | 100 % | 1 | 75 s |
| same | package (run 2, blocked) | 90 | 1.1 | **47** | 100 % | 68 | |

**What this shows, plainly:**
- A well-written prompt closes most of the wording gap: 6.2 and 0.0 violations per 100 instead of 38.2 and 47.8. The
  38.2-to-0.0 headline compares the package with a weak prompt and should not be read as the package's own effect.
- On inputs that still had gaps, the package recorded 47 questions in run 2 and the engineered prompt 10, but run 2
  used the account-default models of the time. With the same author model (run 3, Sonnet) the package recorded 12,
  against the engineered prompt's 10: **the number of questions does not separate the arms.** *(Corrected 2026-12-01
  after a second review; the README had claimed 47 against 10 on the same inputs.)*
- What a prompt cannot give, the package adds: the rules are enforced by a gate rather than requested; an independent
  inspector raised 98 findings on run 6 (66 blocking, 32 major; plus 56 coverage-matrix rows that point at
  them), all resolved before acceptance; and the result is a
  sealed, verifiable package.
- The cost difference is large: about 25 times the model time per requirement (run 6: about 18 s per requirement over
  both stages; engineered prompt: under 1 s). Person time for the questions was not measured, because Claude played the
  product owner.

### 7.2 Values that the inputs do not contain

`evaluation/unsupported_values.py` extracts every number with a unit from each requirement and checks whether the same
value with the same unit appears anywhere in that run's inputs. It uses none of the package's gates.

| Arm | Items | Values with a unit | Items with a value not in the inputs |
|---|---|---|---|
| baseline 1 (plain, no decisions) | 46 | 10 | 1 (a proposed 100 µs resolution, marked `[OPEN]`) |
| baseline 2 (plain) | 46 | 25 | 0 |
| baseline 3 (plain) | 55 | 33 | 0 |
| baseline 4 (engineered) | 97 | 36 | 0 |
| baseline 5 (engineered) | 69 | 25 | 0 |
| package run 5 | 85 | 40 | 0 |
| package run 6 | 93 | 48 | 3 (each a derived width such as "32 bits" from CRC-32 or a 32-bit counter) |

**What this shows:** neither arm invented numeric values on these inputs. The plain prompt without decisions mostly
avoided numbers (10 values in 46 requirements) rather than inventing them. The README's earlier wording, that a model
left alone "invents plausible values", is not supported by this example and has been changed.

### 7.3 Tokens and money, where recorded

From full-V pass 62 the conductor records each call's tokens and, when the harness reports it, its cost
(`us4-full-v/attempt3/pass62` to `pass81`, `events.jsonl`, field `usage`). These are the experimental later stages,
not the requirement demo, whose runs predate the recording.

| Role, model, access | Calls | Prompt tokens (cached) | Output tokens (reasoning) | Model time | Cost |
|---|---|---|---|---|---|
| author, GPT-6.2 Sol, ChatGPT account | 579 | 624 M (571 M) | 3.56 M (0.89 M) | 26.1 h | covered by the account |
| author, GPT-6.2 Sol, OpenAI API | 270 | 275 M (252 M) | 1.99 M (0.53 M) | 8.2 h | not reported by Codex |
| inspector, Claude Opus 5.5, Claude account | 123 | 250 M (237 M) | 1.92 M | 6.1 h | covered by the account |
| inspector, Claude Opus 5.5, Anthropic API | 67 | 96 M (85 M) | 1.15 M | 3.2 h | **$98.15** (reported by Claude Code) |

- About 91 % of prompt tokens were served from the prompt cache.
- The only measured money is $98.15 for 67 inspector calls on the API, about $1.46 per call. Nothing else is estimated.
- The large prompt totals come from the code stages, where each call reads the design, the code and the tests; the
  requirement stages read far less, but their token counts were not recorded.

### 7.4 What a fresh inspection still finds (added after the second review, 2026-12-01)

> **Superseded in part by 7.6.** The conclusion below, that the independent figure is the one to quote, was made
> before a judge without the package's checklist was tried. With a neutral prompt, Claude Opus finds about the same
> defect rate in both arms; see 7.6.

The fairest measure of what the package is for: how many defects a requirement set still holds when it reaches the
reviewer. The package's inspector skill (one item round over all items and one set round, no rework) judged two
finished sets **fresh**, written from the same inputs (`accepted/needs`, decisions `a7c519`): the engineered-prompt set
of baseline 4 and the package's accepted set of run 6. Runner: `run_eval.py residual`; counting:
`residual_summary.py` (findings that only say the governance file is absent are left out, since the set-up gave
neither arm one and both got that complaint; coverage rows are left out; a requirement counts once).

| Judge | Set | Items | Requirements with a blocking defect | Blocking findings | Major findings |
|---|---|---|---|---|---|
| GPT-6.1 Terra (the inspector that accepted run 6) | engineered prompt, one call | 97 | 20 (20.6 per 100) | 24 | 6 |
| GPT-6.1 Terra | package, run 6 | 93 | 1 (1.1 per 100) | 2 | 8 |
| Claude Opus 5.5 (another family, judged neither set before) | engineered prompt, one call | 97 | 1 (1.0 per 100) | 2 | 31 |
| Claude Opus 5.5 | package, run 6 | 93 | 1 (1.1 per 100) | 2 | 18 |

Requirements with a blocking **or major** defect: Terra 23 of 97 against 4 of 93; **Opus 27 of 97 against 17 of 93**.
The two judges grade severity differently, so the blocking-or-major count is the comparable one. With the judge from
another family, the package's set holds about a third fewer defective requirements; with the judge it was reworked
against, about five times fewer. **The independent figure is the one to quote.**

- The one-call set's blocking findings are mostly contradictions with the given constraints and wrong values; the
  package's inspection and rework removed nearly all of them before review.
- Bias to keep in mind: Terra is the model whose findings the package's set was reworked against. The Claude Opus 5.5
  rows (a judge from another family that judged neither set before) check that.
- The package's set has slightly more major findings; its one remaining blocking defect (SYS-SUP-025) passed its own
  inspections. One sample per arm.

### 7.5 Three pairs and an equal-compute arm (after the third review, 2026-12-01)

The third review asked for more than one sample and for a baseline with the same number of calls. Two more pairs use
the accepted sets of runs 5 and 4 and an engineered-prompt call on each run's own inputs (`baseline-6-engineered`,
`baseline-7-engineered`); the equal-compute arm gives baseline 4's set one plain review and one fix by the same model
(`baseline-4-reviewfix`, `run_eval.py review-fix`). All sets were judged fresh by Claude Opus 5.5.

| Inputs | Arm | Items | With a blocking or major defect | Rule violations / 100 |
|---|---|---|---|---|
| run 6 | one call | 97 | 27 (27.8) | 6.2 |
| run 6 | one call + review + fix | 101 | 23 (22.8) | 14.9 |
| run 6 | package | 93 | 17 (18.3) | 0.0 |
| run 5 | one call | 99 | 33 (33.3) | 5.1 |
| run 5 | package | 85 | 11 (12.9) | 0.0 |
| run 4 | one call | 78 | 21 (26.9) | 5.1 |
| run 4 | package | 58 | 10 (17.2) | 0.0 |

- Pooled: one call 81 of 274 (29.6 per 100), package 38 of 236 (16.1 per 100), about 45 % fewer; the package had fewer
  in each of the three pairs. Fisher's exact test on pooled requirements: p ≈ 0.0003 (requirements in one set are not
  independent; per pair: p ≈ 0.13, 0.002 and 0.22).
- Equal compute narrows the gap on its one pair (22.8 against 18.3, p ≈ 0.48) and raises the rule violations.
- Runs 4 and 5 were accepted with earlier package versions; the comparison is of what reached the reviewer.

### 7.6 A neutral reviewer prompt (after the fourth review, 2026-12-01)

The fourth review pointed out that every judge so far used the package's own inspector skill and checklist, which the
package's sets had been reworked against. `run_eval.py neutral` gives the judge a plain senior-reviewer prompt instead
(contradictions, wrong or missing values, ambiguity, unverifiable wording, uncovered needs; blocking, major or minor),
with GPT-6.1 Terra and with Claude Opus. Same seven sets as 7.5. Requirements with a blocking or major defect:

| Inputs | Arm | Items | Terra, neutral | Opus, neutral |
|---|---|---|---|---|
| run 6 | one call | 97 | 23 (23.7) | 15 (15.5) |
| run 6 | one call + review + fix | 101 | 10 (9.9) | 17 (16.8) |
| run 6 | package | 93 | 2 (2.2) | 14 (15.1) |
| run 5 | one call | 99 | 15 (15.2) | 23 (23.2) |
| run 5 | package | 85 | 7 (8.2) | 16 (18.8) |
| run 4 | one call | 78 | 15 (19.2) | 21 (26.9) |
| run 4 | package | 58 | 6 (10.3) | 16 (27.6) |
| **pooled** | one call / package | 274 / 236 | **19.3 / 6.4** (p ≈ 0.00001) | **21.5 / 19.5** (p ≈ 0.6) |

**Reading.** Both arms were written by the same author model, so what can tilt the comparison is what the package's sets
were reworked against: the package's checklist and Terra's judgement. Each judge that shares one of them (Terra with
any rubric, Opus with the checklist) finds clearly fewer defects in the package's sets; Opus with a neutral prompt,
which shares neither, finds about the same, and on the run 4 pair slightly more. **A defect reduction that an
independent reviewer confirms is therefore not shown.** What the package does show reliably is what it enforces. A
blind review by a person is prepared (`blind-review/`).
