# T068: the later V-model stages, once each (US4)

## Attempt 1 (`attempt1/`): no stage accepted; distorted by a package defect

| Stage | Outcome | Open findings | Raised by the conductor itself | Blocking open points |
|---|---|---|---|---|
| sys-arch | BLOCKED | 90 | 84 | 5 |
| sw-arch | BLOCKED | 119 | 114 | 3 |
| sw-design | BLOCKED (build and static-analysis FAIL) | 20 | 15 | 4 |
| unit-verif, sw-integ, sw-qual, sys-integ, sys-qual | author harness failed (exit 1); the cause was not recorded | - | - | - |

- **Defect (Claude's, T089):** the coverage matrix ran in every stage. Outside the requirement stages every "covered" row
  became a gap, and the conductor raised bogus SQ-01 findings that went to the author as rework. The coverage matrix is
  now limited to the requirement stages. The earlier accepted runs were requirement stages only and had no such rows.
- **Defect:** build and static-analysis issues were never sent to the author (fixed in d9873f59).
- **Real findings on the accepted run 6 requirements:**
  - `T_DIAG` may run for 20 ms in a 10 ms control cycle whose program flow is checked at its end (CON-SUP-101/103/104);
  - a burst of four fault reports behind an answer line can take 12.9 ms against the 10 ms limit (CON-SUP-143).
  Both come from Claude's fictional decisions, and both passed the requirement inspections of run 6.

A first try at attempt 2 (software design onward) was stopped after a few minutes when the coverage defect was found.

## Attempt 2: no result

Attempt 2 is the stopped try named above. It has no evidence folder.

## Attempt 3 (`attempt3/`): not finished

Generic profile, HI-2. Passes 1 to 59: author Claude Sonnet, inspector GPT-6.1 Terra. From pass 60: author GPT-6.2
Sol (Codex, high), inspector Claude Opus 5.5 (high), each through the owner's account or, when the owner switched it,
the provider's API. One pass is one start of the conductor from
system requirements. A stage that nothing changed keeps its result; a stage that gets changed input or a returned point
gets new rework rounds. A stage accepted after many passes has therefore had many more rounds than one run allows.

### How far each pass got

The stage named is the last one in the pass's `summary.json`. A stage that returned a point upward drops out of that
list when the upstream stage then blocks, so passes 20, 24, 27 and 28 had worked further than shown; row 31 names the
returned integration result as well. Every pass up to 42 ended BLOCKED, except pass 35, which was stopped and has no summary.

| Passes | Last stage in the summary | What stopped it |
|---|---|---|
| 1-6, 9-12, 15, 17, 18, 21, 22, 27, 28 | system requirements | mostly gaps or conflicts in the fictional product decisions |
| 8, 13 | system architecture | deadline bound; counter arithmetic |
| 7, 14, 16, 20, 24, 26 | software architecture | hardware facts, timing, rework limits |
| 19, 23, 25 | software design | architecture conflict; missing drivers; usage limit (25) |
| 29, 30 | unit verification | 29: coverage 99.9/97.1 of 100. 30: tests and coverage PASS, two major findings on kept evidence |
| 31 | software integration, 24 of 25 PASS; then software design BLOCKED | ITC-SIM-002 FAIL, caused by the simulator's timer model |
| 32 | unit verification | the author account's usage limit (not a verdict) |
| 33 | software integration, 35 of 36 PASS (the corrected simulator cases PASS); unit verification ACCEPTED_WITH_GAPS; then software design BLOCKED | ITC-BUD-001: deadline check 511 us of 260, dispatch 25.6 us of 16 (upper bounds with instrumentation). The design stage changed the code but could not run it |
| 34 | software integration BLOCKED: 40 of 43 cases PASS, 3 NOT_RUN. SWE.1 to SWE.4 stages ACCEPTED | one test did not prove that its signal came during an activation; three analyses need a person |
| 35 | software integration ACCEPTED_WITH_GAPS (40 PASS, 3 NOT_RUN); software qualification written and first inspected | stopped by Claude: 46 of 52 cases were declared manual. The package now asks for a program or a reason, and the platform has a monitor for what an outside observer sees |
| 36 | software requirements BLOCKED (OP-SWR-036) | software qualification found that the alive window was never defined; answered by CON-SUP-201 |
| 37 | software architecture BLOCKED (OP-SWC-044); the three stages above ACCEPTED again after CON-SUP-201 | a hardware fact on interrupt re-entry was missing; CON-SUP-202 |
| 38 | software architecture | the author account's usage limit (not a verdict) |
| 39 | software requirements BLOCKED (OP-SWR-039) | CON-SUP-202, Claude's, left the hardware time of an exception entry outside the limits; CON-SUP-203 |
| 40 | system architecture BLOCKED (OP-SYE-011) | the report time had no defined origin (a gap since run 6); CON-SUP-204 |
| 41 | system architecture BLOCKED (OP-SYE-012) | CON-SUP-204, Claude's, gave no tolerance; CON-SUP-205 |
| 42 | software architecture BLOCKED (OP-SWC-051), after two returned points were settled inside the pass | the allowances of a timing chain exceeded its limit once the exception time of CON-SUP-203 was counted; answered with `hi answer` (allowances may be tightened, limits stay) |
| 43 | software architecture and detailed design ACCEPTED; unit verification returned one point (OP-UTC-501) to the design; stopped during the design rework by the author account's usage limit, not a verdict | the answer to OP-SWC-051 was accepted; the inspector found three blocking points in the retained-data unit (latch read for interrupts, latch written with the fault records, order of invalidating the two copies) |
| 44 | detailed design and unit verification ACCEPTED; software integration ACCEPTED_WITH_GAPS; software qualification returned one point (OP-QTC-005) to the design; stopped by the author account's usage limit, not a verdict | first pass with SWE.1 to SWE.5 all accepted on the same code; system integration and qualification not yet reached |
| 45 | software qualification returned test failures to the design three times (OP-QTC-005, -021, -023); each was settled and integration accepted again with gaps; the run then had no returns left, so the design ended BLOCKED with OP-SWU-041 returned to the architecture | a release that arrives while the execution deadline of the earlier release is armed replaced that deadline, so an overrun went unreported (QTC-TIM-004); the architecture must decide how one armed deadline serves both cases |
| 46 | the architecture took OP-SWU-041; its follow-on points went to the system architecture and software requirements, which accepted them; after three returns the architecture ended BLOCKED with OP-SWC-058 returned to software requirements | SWR-SCH-007 asked for more than its parent SYE-SUP-072 (an order for captures made before a return-path mark can take effect); the architecture asks software requirements to follow the parent |
| 47 | the architecture accepted OP-SWU-041 again; the design took OP-QTC-023 and returned OP-SWU-042 to the architecture; stopped at 04:31 during that rework because Claude Code killed the background pass when the host ran out of memory (another build used it), not a verdict | the partial state was committed as found and the pass was restarted as pass 48 once memory was free |
| 48 | the architecture took OP-SWU-042, then ended BLOCKED with OP-SWC-059: a fault record that cannot be saved has no stated reaction | product decision CON-SUP-206 (round 48): such an update is a code 7 fault, not retried; the unrecorded faults are exempt from the 1 ms and 2 ms limits |
| 49 | the left side accepted CON-SUP-206; the architecture ended BLOCKED with OP-SWC-061 | CON-SUP-206, Claude's, covered only the faults of the failed update and not those detected after it; CON-SUP-207 (round 49) |
| 50 | the system requirements accepted CON-SUP-207, then the system architecture returned OP-SYE-014 and the system requirements ended BLOCKED with OP-SYS-025 | CON-SUP-206 required the data of the last completed update after the reset, which a failed start-up write can make impossible; CON-SUP-208 (round 50) defers to the existing reset rule CON-SUP-164 |
| 51 | the system requirements accepted CON-SUP-208; the system architecture ended BLOCKED with OP-SYE-013 | CON-SUP-206 named a refused write or read of the retained memory, which no device fact lets the software detect or a test cause; CON-SUP-209 (round 51) keeps only detectable failures, states the test means and adds a fourth hardware assumption |
| 52 | system requirements to detailed design all ACCEPTED with CON-SUP-209 (OP-SWU-042 and OP-QTC-023 settled); stopped in unit verification by the author account's usage limit, not a verdict | the CON-SUP-206 to 209 chain is settled on the left side |
| 53 | unit verification updated its tests and returned one point (OP-UTC-402) to the design; both stopped by the author account's usage limit, not a verdict | - |
| 54 | the design settled OP-UTC-402 and then OP-UTC-502 (test failures); unit tests and coverage PASS; unit verification stopped in its update (trace gate open) by the author account's usage limit, not a verdict | - |
| 55 | unit verification ACCEPTED; software integration returned test failures twice (OP-ITC-016, OP-ITC-018), each settled by the design; unit verification then ended BLOCKED with OP-UTC-601 | a manual source inspection (UTC-DSP-732) that only a person can make; answered with `hi answer`: it stays NOT_RUN, a gap of the package |
| 56 | unit verification ACCEPTED_WITH_GAPS; integration returned OP-ITC-020 to the architecture, settled down to unit verification; integration then stopped in its rework by the author account's usage limit, not a verdict | open integration findings: the CON-SUP-209 failure paths (differing read-back, repeated failed updates) are not yet tested with a stated test means (F-sw-integ-set-r21-005) |
| 57 | unit verification ACCEPTED_WITH_GAPS; software integration ended BLOCKED after its set rework stopped making progress | the inspector kept a blocking finding: the failed-update safety mechanism was listed as a gap instead of being tested; answered with `hi answer`: test it with the CON-SUP-209 means and measure its times |
| 58 | software integration added fault-injection cases for the failed-update paths (ITC-FLT-010, ITC-FLT-011 and others; 58 cases); its rework stopped by the author account's usage limit, not a verdict | the verification gate failed on the new cases; the item inspection found that two of them cannot tell a reset before the call returns from a successful return |
| 59 | software integration ACCEPTED_WITH_GAPS after its fault-injection cases (the blocking finding of pass 57 cleared); qualification updated its cases and its item inspection raised 24 findings; stopped in rework by the author account's usage limit, not a verdict | last pass with Sonnet as author and Terra as inspector |
| 60 | first pass with GPT Sol 6.2 (high, Codex) as author and Claude Opus 5.5 (high) as inspector; the five accepted stages were kept, unit verification stayed ACCEPTED_WITH_GAPS; stopped by Claude at 08:49 | the Codex author replied blocked without writing: the prompt forbade every shell command and Codex reads files only through its shell; fixed in the package (harness-dependent rule), then restarted as pass 61 |
| 61 | Sol 6.2 and Opus 5.5 with the access switch: software integration settled its rework; from 09:40 UTC both roles ran through the APIs (owner switch on the floor); stopped by Claude at 09:56 in software qualification to install usage capture | the calls made before the stop carry no token or cost records |
| 62 | first pass with token and cost records (both roles through the APIs); software integration ACCEPTED_WITH_GAPS again, software qualification ACCEPTED_WITH_GAPS (verification NOT_RUN, 3 open findings), system integration ran for the first time: its tests failed and returned OP-SIT-004 to the system architecture and OP-SIT-006, OP-SIT-007 to the design; the system architecture then ended BLOCKED | OP-SYE-015 (may the scheduler wait for an interrupt when idle, given the no-low-power-mode rule) and OP-SYE-016 (does the simulator's window watchdog reproduce the allocated setting and timing); answered by CON-SUP-210 and CON-SUP-211 |
| 63 | system requirements re-opened by the changed decisions (round 52) and ended BLOCKED; all gates PASS | OP-SYS-026 (watchdog service instants, also during service requests), OP-SYS-027 (what runs after start-up with the latch set), OP-SYS-028 (who keeps the clocks running in CPU Sleep); answered by CON-SUP-212 to 214 |
| 64 | the system requirements settled OP-SYS-026 to 028 with round 53 (all gates PASS) and ended BLOCKED on one new point after the item rework limit | OP-SYS-029 (does a failed count-clearing update use the count before or after clearing); answered by CON-SUP-215, the stricter choice |
| 65 | the system requirements ACCEPTED with round 54; the system architecture ended BLOCKED after its rework limits | OP-SYE-017 (which element commands the control outputs on, and when); answered by CON-SUP-216: the application requests, the supervisor applies on only in `OPERATIONAL` |
| 66 | the system requirements ACCEPTED with round 55; the system architecture stopped when one Opus inspector call through the API exited 1 after 47 s (no cause recorded), not a verdict | the conductor now records the harness's error type and makes such a call once more; OP-SYE-019 (output request calls per cycle), raised before the stop, answered by CON-SUP-217 |
| 67 | stopped in the system requirements' first inspector call: through the API it ended in 2 s twice (the new retry), "Credit balance is too low", not a verdict | the Anthropic API credit is used up; the conductor now names it and does not retry, the supervisor sends it to the owner; Claude switched the inspector back to account access (the default) at 18:21 UTC |
| 68 | inspector on account access: system requirements ACCEPTED again (CON-SUP-217 re-checked); system architecture BLOCKED on OP-SYE-021 after four set inspections | where the checked memory lies on the target and how a refused check read shows and is recovered in the same call; Claude answered it with round 57 (CON-SUP-218) |
| 69 | system requirements BLOCKED on OP-GOV-001 after round 57 changed the inputs | what recovers from another processor fault before the independent watchdog counts; Claude answered with round 58 (CON-SUP-219): the fault handler starts the independent watchdog itself with the outputs low |
| 70 | system requirements ACCEPTED; system architecture BLOCKED on OP-SYE-022 after four set inspections (item rework limit reached once) | the reset cause when the independent watchdog flag comes with a lockup, low-power or brownout flag; Claude answered with round 59 (CON-SUP-220): independent watchdog wins, the conservative error |
| 71 | system requirements ACCEPTED; system architecture BLOCKED on OP-SYE-023 after one set inspection | whether "inputs" in CON-SUP-132 covers the analog reset mode of the pins; Claude answered with round 60 (CON-SUP-221): it means not driven, high impedance |
| 72 | system requirements ACCEPTED; system architecture ACCEPTED (first time in attempt 3 since pass 61); software requirements stopped by the account's usage limit in an item inspection | no product question; the next pass resumes after the limit resets |
| 73 | temp files on loop29: system requirements, system architecture (kept) and software requirements ACCEPTED; software architecture sent a point back, system architecture then BLOCKED on OP-SYE-024 | whether the checked memory must be readable from interrupt handlers; Claude answered with round 61 (CON-SUP-222): yes, in Handler mode too, part of the sixth integrator item |
| 74 | system requirements ACCEPTED; system architecture BLOCKED on OP-SYE-025 (one item stuck in rework) | the reaction to a check read rejected before any load; Claude answered with round 62 (CON-SUP-223): it is a failed check, code 5, 6 or 7, instant at the rejection |
| 75 | system requirements, system architecture and software requirements ACCEPTED; software architecture stopped by the account's usage limit in an item inspection | no product question; the next pass resumes after the limit resets |
| 76 | system requirements, system architecture, software requirements (kept) and software architecture ACCEPTED; software design returned OP-SWU-058 to the software architecture; then every author call through the OpenAI API ended "Quota exceeded. Check your plan and billing details." | the OpenAI API credit is used up; the conductor took it for a usage limit and now names it; Claude switched the author to account access (the default) after a test call through the account answered |
| 77 | author and inspector both on account access: requirements and architecture kept; software architecture BLOCKED on OP-SWC-066 with one blocking finding (OP-SWU-058 returned by the software design) | the fault entries and the checked load of CON-SUP-218 cannot be written in C11; Claude answered with round 63 (CON-SUP-224): short target-only assembly veneers |
| 78 | requirements and both architectures ACCEPTED (the software architecture for the first time since pass 62); software design BLOCKED on five open points (core facts) and two blocking findings that follow from them (empty idle preparation, checked load that never refuses on the target) | Claude answered with round 64: CON-SUP-225 (Armv8-M core facts: system control, interrupt target state, IPSR, exception return value, frame, fault status, accepted refusal frame) and CON-SUP-226 (slowest watchdog clock for bounding waits, 28 kHz) |
| 79 | system requirements, system architecture, software requirements, software architecture and software design ACCEPTED (first time in attempt 3 for the design since pass 62); unit verification stopped by the author's ChatGPT account usage limit, which resets on 2026-12-05 | the OpenAI API credit was already used up (pass 76) and the Anthropic API credit too (pass 67); no second model family is available until the owner adds credit or the account resets |
| 80 | the five accepted stages kept; unit verification: the author (Sol, ChatGPT account, which worked again on 2026-12-01) updated the 665 of 700 test items whose software-design links changed, in 223 calls of 3 items each (one unreadable-JSON slip fixed in one call); the pass was stopped at about 15:30 UTC when Claude Code killed it for low host memory, after the inspector had started and before any inspection result | not a run failure: other programs on the host were using the memory; the author's work is kept in the run project, so the next pass starts at the inspection |
| 81 | the five accepted stages kept; unit verification started the 665 author updates again from the first call, because the conductor kept no record of the batches pass 80 had finished; stopped by Claude after 116 of about 223 calls (4 h) | package cause, fixed with a test (finished update calls are recorded and skipped on resume). The progress record for pass 82 was seeded from the events of passes 80 and 81: pass 80 finished all 223 calls against the same upstream, unchanged since |
| 82 | the five accepted stages kept (software design reworked once for the code defects unit verification returned, then ACCEPTED again); the resumed update batches skipped all 659 finished items; **unit verification passed every gate for the first time: 733 cases, unit tests and coverage PASS**; BLOCKED only on three open points asking a person to inspect code (UTC-DSP-732, UTC-DRV-280, UTC-DRV-273), one of which an earlier answer had already made non-blocking; set rework stuck on the same three | product answer CON-SUP-227 (round 65): manual inspection cases are left to the offline review, NOT_RUN, non-blocking, listed as gaps; no person's record is invented |
| 83 | **unit verification ACCEPTED for the first time**; system requirements to unit verification all ACCEPTED; software integration BLOCKED: three test failures returned to software design; the design author then raised OP-SWU-068: the shared simulator fixture built only C sources, so 20 integration programs stopped at link time | package cause in the example's fixture, fixed with a test (assembly sources, fault vectors, function-size symbols); all 20 programs now build and 19 cases pass on the simulator; OP-SWU-068 answered as done |
| 84 | system requirements to unit verification ACCEPTED again (software design and unit verification re-judged after the fixture fix); software integration now fails one test (OP-ITC-043, returned to software design); software design then returned two points to software architecture (OP-SWU-070, OP-SWU-071); stopped by the Claude account's usage limit at 10:59 UTC during the inspections | not a package defect; the owner added usage credit and the next pass resumes |

Before pass 39 the Lexar drive with the disk image was remounted (2026-11-26 08:19) and the image gave input/output
errors; it was attached again with the owner's approval, and `git fsck` of the run repository was clean.

System integration and system qualification had no result up to pass 42; software qualification had 7 executed cases.

### Where attempt 3 ended (2026-12-01, the owner's cut-off)

The owner set 2026-12-01 as the cut-off for a complete cycle; the cycle was not completed. After pass 79 neither
model family could run: the author's ChatGPT account limit resets on 2026-12-05, the OpenAI API credit was used up in
pass 76 and the Anthropic API credit in pass 67. The owner chose to submit what exists.

| Stage | State after pass 79 |
|---|---|
| System requirements | ACCEPTED |
| System architecture | ACCEPTED |
| Software requirements | ACCEPTED |
| Software architecture | ACCEPTED |
| Software design | ACCEPTED |
| Unit verification | NOT FINISHED: started again after the design changed; stopped by the usage limit; tests and coverage FAIL at that point |
| Software integration | ACCEPTED_WITH_GAPS in an earlier pass, on an earlier design; not run again on this design |
| Software qualification | ACCEPTED_WITH_GAPS in an earlier pass, on an earlier design; not run again on this design |
| System integration | ran once (pass 62) and its tests failed; the failures went back to the architecture and design |
| System qualification | NOT_RUN: never reached |

So the left side of the V is accepted end to end, and the right side has results only from earlier designs, one
failed system integration and no system qualification. No review package was sealed for this state.

### Limits a reader must know

- **The product is fictional.** Claude wrote the product decisions, so Claude answered the questions the stages raised.
  Several blocks came from Claude's own earlier decisions: CON-SUP-151 was unsafe and was replaced, and the inspector
  refused the deviation in CON-SUP-165.
- **Seventeen decisions relaxed something:** CON-SUP-170, 171, 172, 177, 187, 191, 192, 198, 201, 204 with 205, 206 with 207, 208 and 209,
  210 (the idle wait for an interrupt is not a low-power mode) and 213 (no alive supervision and independent watchdog
  service in `LATCHED`) and 218 (the refusal instant of a check read is taken up to 2 µs late, at the fault
  handler's entry) and 220 (the independent watchdog flag decides the reset cause even when another flag may mark a
  later reset) and 224 (short assembly veneers for the fault entries and the checked load) (196 and 197 were
  withdrawn by 198).
- **CON-SUP-195 is a hardware assumption accepted without evidence.** The owner let the work continue with it; that is
  not a confirmation of the hardware.
- **CON-SUP-202 is a second hardware assumption accepted without evidence:** an enabled TIM2 flag that is still set when
  the handler returns enters the handler again. Vendor documents for other Cortex-M cores describe this for
  level-sensitive interrupts; the Cortex-M55 text was not found and no hardware was used.
- **CON-SUP-203 is a third hardware assumption accepted without evidence:** every exception entry and return takes at
  most 1 µs, and every time limit includes it. The simulator counts no such time.
- **CON-SUP-209 is a fourth hardware assumption accepted without evidence:** the retained memory never ends a write or
  a read in a processor fault. No device indication of a refused access is cited, so the supervisor detects only a CRC
  computation that cannot be carried out and a read-back that differs. Tests that cause these failures show the
  supervisor's reaction only.
- **CON-SUP-214 is a fifth item the integrator confirms on the target:** the clock paths stay enabled during the
  CPU Sleep idle wait (CON-SUP-210). The simulator has no clock tree, so nothing here verifies it.
- **CON-SUP-218 is a sixth item the integrator confirms on the target:** where the checked memory lies, that it stays
  readable, and that a refused check read ends in a precise bus fault the supervisor recovers from. The simulator
  cannot refuse a permitted read, so here only the software reaction to an injected refusal is tested.
- **CON-SUP-189 and CON-SUP-225 are core facts from Claude's knowledge of the Armv8-M architecture,** given as
  product input. They were not checked against an Arm document in the controlled inputs.
- **CON-SUP-200 is an observation**, made by Claude on the simulator. It is not a product decision.
- **Coverage is measured on the test build** (`HI_TEST_BUILD`), not on the product build.
- **Simulation is not hardware.** Renode is not cycle accurate (50 MIPS assumed). Timing results say nothing about
  the real device.
- **Simulator defect (Claude's platform):** Renode's stock `STM32_Timer` drops the pending compare match of a channel
  when the interrupt-enable register is written. ITC-SIM-002 failed because of it. `HiTimer` replaces the model, and
  `sim/selftest/test_rearm.c` fails on the stock model. With product and tests unchanged, the four simulator cases
  passed in a scratch run, and in the package run of pass 33.
- **Unit results up to pass 33 come from the instrumented run:** the coverage gate ran after the unit-test gate and
  overwrote its results and logs, so the hash in the unit-test verdict did not match. Fixed after pass 33.
- **Three integration analyses are NOT_RUN** (ITC-BUD-004 to 006: single time allocations, worst-case interference,
  worst-case stack). They need a person and nobody performs them here; exception entry and exit time is not judged by
  any case. Claude answered the stage's question (`hi answer`) so that the run could go on; nothing was relaxed, and
  both stay gaps.
- **A changed input makes every stage be judged again,** and a fresh inspection then finds older gaps (pass 40 found
  one present since run 6). Each decision costs a pass over the left side.
- **The package changed between passes.** Defects found by one pass were fixed in the package before the next, so the
  passes do not measure one fixed version.
- No certification is claimed. READY would mean ready for human review.
