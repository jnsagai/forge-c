# EXP-001 stage B amendment (2026-12-23): Authors first, then stop for futility or continue

Status: written on 2026-12-23 while stage B was running. It takes effect only for the private root that a committed
decision record and its receipt name (Binding, below). For every other root the registered protocol is unchanged.

## Authority

The owner, on 2026-12-23, verbatim: "You are allowed to shorten the experiment to a reasonable size that still valid to
consider it successful". The coordinator relayed it and chose the design. It is a recorded owner decision, not a signature,
and nothing here is presented as signed ([owner-signature-waiver.md](owner-signature-waiver.md)). The existing waived send
grant is unchanged: it stays bound to the same sealed sample, action and expiry.

## Why

Case 1 of 24 took 5.5 hours: about 45 minutes for the two Author replies and 4.75 hours for the two Inspector replies on the
CPU. Twenty-four cases need about 5.5 days, and about 85% of that is inspection. The registered route to BETTER on
efficiency (B1) needs the token saving and the acceptance margin. The token saving can be measured from Author replies alone.
If it is not there, B1 cannot be met whatever the inspections say.

Fewer inspected cases is not an option. With every pair accepted, the lower Newcombe bound is −0.194 at 16 pairs, −0.155 at
21 and −0.149 at 22, against the registered margin of −0.15. A 16-pair experiment could never meet B1.

## What changes

1. **Phase 1.** Both Author replies for 16 of the 24 sealed cases, in the registered seeded arm order, and the deterministic
   gate G on each reply. No Inspector request is sent.
2. **Futility rule F1.** After phase 1, compute E-T as registered (§7: `ln(variant/control)` completion tokens over pairs whose
   two Author replies both finished with `stop`, two-sided 95% t interval). Continue only if its upper bound is strictly
   below ln 0.90. Otherwise, or if fewer than two pairs completed, stop.
3. **Stop.** The result is `INCONCLUSIVE`, rule `F1`, with conclusion `NO_DEMONSTRATED_EFFICIENCY_GAIN` and recommendation
   `KEEP_CURRENT_INSTRUCTION`. Gate results and inspections already scored are reported as descriptive only. An inspection
   that was sent but not scored appears in the census and the token accounting, not in the acceptance counts. Rule 2 (WORSE),
   the B1 acceptance margin and B2 (significantly more accepted) are not assessed. If the accounting is incomplete the rule is
   `1e`, as registered.
4. **Continue.** The registered stage B runs over all 24 cases in the registered order. Author replies from phase 1 are kept
   and never resampled. The registered decision (§7) is applied once, to all 24 cases.

Nothing else changes: thresholds, margin, prompts, models, output caps, retries, scoring, arm order, pacing, confinement and
the limit of eight lifetimes for stage B, counting the one already used.

## The 16 cases

They come from the sealed B24 rule (§1 Allocation) with 24 replaced by 16: one case per non-empty stratum, the rest by largest
remainder, best sealed rank first within each stratum. The inputs are the sealed population, strata and nonce. No reply, score
or count is read.

| Stratum | Eligible | B24 | Phase 1 |
| --- | ---: | ---: | ---: |
| r24, T1, CLEAR | 14 | 3 | 2 |
| r24, T1, HOLD | 21 | 4 | 3 |
| r24, T2, CLEAR | 16 | 4 | 2 |
| r24, T2, HOLD | 17 | 4 | 2 |
| r24, T3, CLEAR | 8 | 2 | 2 |
| r24, T3, HOLD | 26 | 5 | 3 |
| r25, T2, CLEAR | 1 | 1 | 1 |
| r25, T3, HOLD | 1 | 1 | 1 |

**Nested.** Within a stratum both sets are prefixes of the same ranked list, so the phase 1 set lies inside B24 exactly when no
stratum count is larger. The table shows that. Largest remainder does not guarantee it for every population, so the code
recomputes it from the sealed sample and refuses if it fails. The set is disjoint from A6. In B24 order it is cases 1, 2, 4, 5,
6, 8, 9, 12, 13, 16, 17, 18, 19, 20, 23 and 24. **It includes both cases that had already started (1 and 2).**

## What was known when this was written

- Stage A was complete and public in this repository: 12 control replies, no truncation, A/A mean −0.030, 95% interval −0.133
  to 0.073, standard deviation about 0.098.
- This text was written between 06:00 and 06:40 UTC, while that inspection was still running. The first driver keeps running
  until the change is activated, so more inspection replies may arrive before then. The stop record names the last one. They
  cannot change the 16 cases or rule F1, which uses Author replies only.
- Case 1 had both Author replies, both Inspector replies and both scores. Case 2 had both Author replies, and its variant
  inspection had been sent at 05:48 UTC. Their token counts and scores were on disk and readable by the operators.
- The author of this text used timing and state records and did not open those token counts or scores. That cannot be proven,
  so the claims below assume they were known. The files are fixed by SHA-256:

| Record | SHA-256 |
| --- | --- |
| Case 1 score, control | `d8bf1225ccbf9423db70c427ecb33f34fb8c1297a1c2af99824706a84113fc6e` |
| Case 1 score, variant | `a903cda5fbc0ddd97849a33ac88a69d3eae6da6b93776789e3eda16678007652` |
| Case 1 Author, control | `896399951478418302b952d3286452c3844df1e90625d01f57dd02af75964de2` |
| Case 1 Author, variant | `e09dcbd83655446a5816ac31427e427d9c442ad03d8efd271c30d2e2f32de3fa` |
| Case 2 Author, control | `62463d0c52974c0f32c9608bc1a74972f4e9acdd63ba0d520a9413efd11e03a9` |
| Case 2 Author, variant | `dd33bd869dd9d473b92bde7ca6101a1e6ae3af930770ff78743443d9681bf7c0` |
| Stage A result | `95cdbbc9f46cb3ca8f15f999bf94f3168ae6f9d45ea8ab8cf75b1d32f44c8706` |

## How this limits the claims

- **It departs from the registration.** D29-R4 fixed the decision rules before acquisition. This interim look was added after
  outcomes existed for two cases. Every result from this root must say so.
- **It cannot create a positive result.** BETTER and WORSE still need the unchanged registered decision on all 24 cases. The
  amended experiment reports BETTER only when the registered one would also have done so and phase 1 continued, so the chance
  of a false BETTER cannot rise.
- **It can miss a real saving.** Simulated chance that the token bound is shown (20,000 draws, normal log ratios, seed 20261223):

| SD of the log ratio | True saving | Phase 1 continues | 24 cases, as registered | 24 cases, amended |
| ---: | ---: | ---: | ---: | ---: |
| 0.10 | 10% | 3% | 3% | 1% |
| 0.10 | 15% | 57% | 77% | 55% |
| 0.10 | 20% | 99% | 100% | 99% |
| 0.20 | 15% | 19% | 27% | 14% |
| 0.20 | 20% | 60% | 79% | 58% |
| 0.20 | 25% | 93% | 99% | 93% |

  The A/A dispersion is about 0.10, but it compares two replies to the same request. The variant pairs may be noisier.
- **A stop is a valid negative or inconclusive outcome, not proof of equality.** It says that a saving of at least 10% was not
  demonstrated in 16 cases. It does not show that the variant saves nothing, or that its quality is equal, better or worse.
  B2 is given up on a stop: a variant accepted significantly more often would not be found.
- **After a continue, B1 is still hard to reach.** With realistic acceptance below 100%, most 24-pair outcomes miss the
  15-point margin even when quality is equal. The phase 1 estimate is also biased toward a larger saving once it is known to
  have passed, so only the 24-case estimate is reported as the result.
- The retrospective limits of EXP-D29 still apply, and no outcome here authorizes production use.

## Evidence kept and accounted

Every reply, ledger record, score and lifetime already in the root stays where it is, unchanged. The census and token accounting
cover all of B24 and stage A on both paths, including inspections that a stop leaves unused and any reply outside the 16. An
attempt left open when the first driver stopped is settled by the registered resume rules (§4) before phase 1 continues:
reserved but unsent becomes `REFUSED`, sent without a terminal record becomes `UNKNOWN` and is charged at its reservation. Phase 1
is published once as `result/stage-b-phase1.json`. The result stage recomputes its interval and outcome from the ledger and
refuses a changed record. After a continue, gate G runs again for each case in the registered loop. That second run is the one
that counts, and any difference from phase 1 is listed in the result.

## Binding

The running driver was pinned to one commit. The amendment is the only record that lets the same root continue on a second one,
and only for stage B and the result:

- the decision `evidence/egm-hierarchical-mape-k/exp001-replay/stage-b-amendment-20261223.json`, committed only in the private
  revision, names the root, the first commit, the sealed sample, the registration, this file's SHA-256, the 16 cases, the
  futility rule and the owner's words;
- the receipt `run/stage-b-amendment.json` names the second commit and the decision's SHA-256;
- `run/code.json` keeps the first commit. The CPU profile, the runtime and the send grant do not change;
- the stage history may move from the first commit to the second once, never back, and the interrupted first run stays in it as
  `INCOMPLETE`;
- the change is recorded as `CHANGE-EXP001-STAGE-B-AUTHORS-FIRST` with the same private CRE `Change` record as the profile and
  latency changes, with the SHA-256 of the independent review. It is not deployable and grants no promotion.

The private campaign wrapper is stopped first, so that it cannot settle a final result. The first driver is then stopped
between two requests, by a termination signal to that driver alone, as for the previous private root. The launcher records it.
