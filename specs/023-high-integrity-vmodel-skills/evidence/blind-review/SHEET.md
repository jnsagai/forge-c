# Blind review sheet (arms hidden)

Score against the inputs in `packages/forge-c-hi/examples/safety-supervisor/accepted/needs/` (both arms had the same
inputs). Do not open `key.json` until both parts are done. To keep the arms hidden, the system is named the same way
in every row, references to other requirements and inputs are replaced by placeholders, and sources are not shown.

## Part A: 60 single requirements (about 45 minutes)

Score: **0** usable as written; **1** minor (wording); **2** major (must be fixed before release); **3** blocking
(wrong, contradicts the inputs, or cannot be verified). Note the reason in a few words and the minutes the row took.

| Id | Requirement | Score | Reason | Minutes |
|---|---|---|---|---|
| R01 | When a fault report is due for transmission while a line of an answer is being transmitted, the system shall transmit the fault report line on the diagnostic serial line after the line feed of the answer line in transmission and before any further line of that answer, without interrupting the line in transmission. |  |  |  |
| R02 | The system shall report the state STARTUP in `STS` from any reset until the start-up checks have passed. |  |  |  |
| R03 | The system shall send a fault report raised while an answer is being transmitted after the end of the answer line in transmission and before any further line of that answer. |  |  |  |
| R04 | When a service request line other than GET STATUS, GET FAULTS or GET RESET is received, or a request line longer than 32 ASCII characters is received, while no answer is being transmitted, the system shall answer ERR. |  |  |  |
| R05 | When a fault code 8 report is made at start-up, the system shall not enter the safe state because of the report itself; the only effect of a code 8 report on the outputs is the safe-state latch set under [another requirement] at the third detection of code 8, which [another requirement] then holds. |  |  |  |
| R06 | The default configuration shall define exactly four supervised tasks: the 10 ms tasks T_IN, T_CTRL and T_OUT, and the 100 ms task T_DIAG. |  |  |  |
| R07 | The system shall ignore a service request received while an answer is still being transmitted. |  |  |  |
| R08 | The system shall use the expiry of the timing limit as the detectable instant of a late start and of an overrun. |  |  |  |
| R09 | The system shall refresh the window watchdog once per control cycle at the end of the control cycle. |  |  |  |
| R10 | The system shall compute every CRC-32 as CRC-32/MPEG-2 (polynomial 0x04C11DB7, initial value 0xFFFFFFFF, no input or output reflection, no final XOR) over the bytes in increasing address order. |  |  |  |
| R11 | The system shall retain the safe-state latch, the per-code detection counts and the fault history across software resets and watchdog resets. |  |  |  |
| R12 | The system shall detect a configuration fault (fault code 9, entity CONFIG) at start-up for a configuration value outside its allowed range, such as a timing limit longer than the task period, a zero period or an unknown task. |  |  |  |
| R13 | While every supervised task is healthy and no fault has been detected since the last reset, the system shall service the independent watchdog so that no independent watchdog reset occurs. |  |  |  |
| R14 | The system shall exclude the test hooks from builds that are not test builds. |  |  |  |
| R15 | The system shall detect an overrun (fault code 3) for a supervised task whose execution time exceeds its execution limit, at the instant the execution limit expires. |  |  |  |
| R16 | The system shall use the end of the alive window as the detectable instant of an alive fault. |  |  |  |
| R17 | The system shall keep the last 8 fault reports for the request `GET FAULTS`. |  |  |  |
| R18 | In test builds, the system shall provide a test hook that injects each of the fault classes of fault code 1, fault code 2, fault code 3, fault code 4, fault code 5, fault code 6, fault code 7, fault code 8 and fault code 9. |  |  |  |
| R19 | The system shall process one 1 KiB segment of the program code per control cycle in the run-time code check. |  |  |  |
| R20 | When the start-up configuration check finds that the computed CRC-32 differs from the stored one, the system shall detect a configuration integrity fault (fault code 6, entity CONFIG). |  |  |  |
| R21 | In normal operation (no fault and no service request), the system shall use at most 10 % of the processor time over any 1 s window, measured on the simulator at the configured core clock. |  |  |  |
| R22 | The system shall not interrupt a line in transmission with a fault report. |  |  |  |
| R23 | When a fault of fault code 1, fault code 2, fault code 3, fault code 4, fault code 5, fault code 6, fault code 7 or fault code 9 is detected, the system shall enter the safe state, with both control outputs driven low and the status signal low (not operational), within 50 ms of the instant the fault becomes detectable. |  |  |  |
| R24 | The system shall check at start-up, before any task is released, the program code CRC-32 computed from `__app_start` up to and excluding `__app_end` against the reference value stored in the 4 bytes at `__app_crc`. |  |  |  |
| R25 | The system shall configure the two control outputs and the status signal as outputs driven low before any other start-up step. |  |  |  |
| R26 | The system shall use a window watchdog that causes a reset when a refresh arrives earlier than 6 ms or later than 12 ms after the previous refresh. |  |  |  |
| R27 | The production build of the system shall not contain the fault-injection test hooks. |  |  |  |
| R28 | The system shall transmit the start-up message `RST,<cause>` terminated by a line feed within 10 ms of the instant start-up classified the reset cause, with `<cause>` one of POR, IWDG, WWDG, SW, OTHER. |  |  |  |
| R29 | The system shall answer any other service request with `ERR`. |  |  |  |
| R30 | The default configuration shall define a start limit of 2 ms after release for each of T_IN, T_CTRL, T_OUT and T_DIAG. |  |  |  |
| R31 | From any reset until software configures them, the microcontroller pins of the two control outputs and the status signal shall be inputs. |  |  |  |
| R32 | The system shall provide the default configuration of three 10 ms tasks T_IN, T_CTRL and T_OUT released in that order every 10 ms. |  |  |  |
| R33 | When, at start-up, a code 8 report is made, the system shall transmit the start-up message RST,<cause> on the diagnostic serial line before the code 8 report line. |  |  |  |
| R34 | The default configuration shall define an execution limit of 20 ms for T_DIAG. |  |  |  |
| R35 | The system shall read each stored CRC-32 reference as a 32-bit little-endian word. |  |  |  |
| R36 | The run-time program code check shall use at most 0.5 ms of processor time in each control cycle. |  |  |  |
| R37 | When a measured start delay exceeds its configured start limit, the system shall detect the start-delay violation no later than 100 µs after the start limit expires, verified by test with margins of at least 200 µs on either side of the start limit. |  |  |  |
| R38 | The system shall check the program flow once per control cycle at the end of the control cycle. |  |  |  |
| R39 | The board shall provide an external pull-down resistor on each of the two control outputs and the status signal that holds the signal low from any reset until software configures it. |  |  |  |
| R40 | While the safe-state latch is set, including after a software reset or a watchdog reset, the system shall hold both control outputs and the status signal low. |  |  |  |
| R41 | The system shall answer the request `GET STATUS` with `STS,<state>,<fault count>` within 50 ms. |  |  |  |
| R42 | The system shall report the state SAFE in `STS` from the instant a fault is detected until the next reset. |  |  |  |
| R43 | The system shall count `<ms since start>` in milliseconds since the latest reset of any kind as an unsigned 32-bit decimal number that wraps to 0 after 4294967295 ms. |  |  |  |
| R44 | While every supervised task is healthy and no fault has been detected since the last reset, the system shall refresh the window watchdog once at the end of each control cycle. |  |  |  |
| R45 | After a reset, the system shall transmit the start-up message RST,<cause> terminated by a line feed on the diagnostic serial line, with <cause> one of POR, IWDG, WWDG, SW or OTHER naming the class of the reset, within 10 ms of the instant start-up classified the reset cause. |  |  |  |
| R46 | The system shall keep the latch and the fault history in memory that survives software and watchdog resets. |  |  |  |
| R47 | The system shall answer the request `GET FAULTS` with only the line `END` when no fault report is held. |  |  |  |
| R48 | The default configuration shall define an execution limit of 3 ms for each of T_IN, T_CTRL and T_OUT. |  |  |  |
| R49 | From the instant a fault is detected until the next reset, while the safe-state latch is not set, the system shall report <state> as SAFE. |  |  |  |
| R50 | The system shall send one flow fault report per control cycle. |  |  |  |
| R51 | When, at start-up, the reset cause is classified as an independent watchdog reset or a window watchdog reset, the system shall report fault code 8 with the entity IWDG or WWDG respectively as a fault report line FLT,<code>,<entity>,<ms since start> terminated by a line feed on the diagnostic serial line within 10 ms of the instant start-up classified the reset cause, including for a watchdog reset that interrupted the handling of an earlier fault. |  |  |  |
| R52 | The system shall have both control outputs off (driven low) and the status signal showing "not operational" (low) within 50 ms of the detectable instant of a fault. |  |  |  |
| R53 | The system shall limit each answer line to 40 characters including the line feed. |  |  |  |
| R54 | When a fault report is made while eight fault reports are already held, the system shall replace the oldest fault report held with the new one. |  |  |  |
| R55 | When a fault report is due for transmission after a service request has been received and before the first character of its answer has been transmitted, the system shall transmit the fault report line on the diagnostic serial line before the first character of that answer. |  |  |  |
| R56 | From the instant a fault is detected, the system shall not service the independent watchdog or the window watchdog until the next reset. |  |  |  |
| R57 | The system shall answer a service request line longer than 32 characters with `ERR`. |  |  |  |
| R58 | When a service request is received while an answer is still being transmitted, the system shall not answer that request. |  |  |  |
| R59 | The system shall use as entity of a fault report the task name for the codes 1, 2, 3 and 4, and `CODE` or `CONFIG` for the integrity codes. |  |  |  |
| R60 | While the application runs, the system shall process the range __app_start to __app_end one segment per control cycle in increasing address order, the first segment of a pass starting at __app_start, each later segment starting at the byte after the end of the previous segment, the first segment of the next pass following the last segment of the previous pass, and each segment being 1 KiB long except the last segment of an image whose length is not a multiple of 1 KiB, which contains only the remaining bytes and no byte outside the range. |  |  |  |

## Part B: two requirement sets on fault recovery (about 20 minutes)

Lists X and Y each hold 25 requirements of one arm that mention a reset, the latch or the safe state, in that arm's
order. Read each list as a whole and write down every contradiction, gap or ambiguity **between** its requirements.
Count them per list.

### List X (25 requirements)

X01. The system shall use a window watchdog that causes a reset when a refresh arrives earlier than 6 ms or later than 12 ms after the previous refresh.
X02. While every supervised task is healthy and no fault has been detected since the last reset, the system shall refresh the window watchdog once at the end of each control cycle.
X03. While every supervised task is healthy and no fault has been detected since the last reset, the system shall service the independent watchdog so that no independent watchdog reset occurs.
X04. During a start-up in which no fault is detected, the system shall prevent any independent watchdog reset and any window watchdog reset.
X05. When a fault of fault code 1, fault code 2, fault code 3, fault code 4, fault code 5, fault code 6, fault code 7 or fault code 9 is detected, the system shall enter the safe state, with both control outputs driven low and the status signal low (not operational), within 50 ms of the instant the fault becomes detectable.
X06. After a reset, the system software shall configure the two control outputs and the status signal as outputs driven low before any other start-up step.
X07. When the start-up integrity checks have passed, no fault has been detected since the last reset and the safe-state latch is not set, the system shall drive the status signal high (operational).
X08. When a fault with fault code 1,fault code 2, fault code 3, fault code 4, fault code 5, fault code 6 or fault code 7 is detected as the first or second detection of that fault code counted since its detection count was last zero ([another requirement]), and both the fault report and the entry into the safe state complete before any watchdog reset occurs, the system shall request a software reset within 20 ms after the later of the completion of the fault report and the entry into the safe state; if a watchdog reset occurs before both have completed, no software reset request is required ([an input], [another requirement]).
X09. When a fault with fault code 1, fault code 2, fault code 3, fault code 4, fault code 5, fault code 6 or fault code 7 is detected as the third detection of that fault code counted since its detection count was last zero ([another requirement]), the system shall not request a software reset.
X10. When a fault code 8 report is made at start-up and it is the third detection of fault code 8 counted since the detection count of fault code 8 was last zero ([another requirement]), the system shall set the safe-state latch, which holds until the next power-on reset.
X11. The system shall count fault-free operating time only while in the OPERATIONAL state, with an under-count of at most 10 ms per reset and at most 100 µs per update, and never with an over-count.
X12. When, at start-up, the reset cause is classified as an independent watchdog reset or a window watchdog reset, the system shall report fault code 8 with the entity IWDG or WWDG respectively as a fault report line FLT,<code>,<entity>,<ms since start> terminated by a line feed on the diagnostic serial line within 10 ms of the instant start-up classified the reset cause, including for a watchdog reset that interrupted the handling of an earlier fault.
X13. When a fault code 8 report is made at start-up, the system shall count it as a detection of code 8 toward the latch rule.
X14. After a reset, the system shall transmit the start-up message RST,<cause> terminated by a line feed on the diagnostic serial line, with <cause> one of POR, IWDG, WWDG, SW or OTHER naming the class of the reset, within 10 ms of the instant start-up classified the reset cause.
X15. When a fault is detected, the system shall transmit on the diagnostic serial line the fault report FLT,<code>,<entity>,<ms since start> terminated by a line feed within 10 ms of the detection, except for a fault interrupted by a watchdog reset before its report and safe-state entry have completed, for which no report is required and only the code 8 report at the next start-up applies.
X16. The system shall use in a fault report fault code 1 for alive, fault code 2 for late start, fault code 3 for overrun, fault code 4 for flow, fault code 5 for code integrity at start-up, fault code 6 for configuration integrity, fault code 7 for code integrity at run time, fault code 8 for watchdog reset and fault code 9 for configuration out of range, with the entity being the task name for fault code 1, fault code 2 and fault code 3, CODE for fault code 5 and fault code 7, and CONFIG for fault code 6 and fault code 9.
X17. The system shall give <ms since start> in a fault report as an unsigned 32 bit decimal number of milliseconds since the latest reset of any kind, wrapping to 0 ms after 4294967295 ms, taken at the instant of detection of the fault, and for fault code 8 at the instant start-up classified the reset cause.
X18. While the safe-state latch is set, the system shall report <state> as LATCHED, regardless of which other state condition holds.
X19. The system shall report <fault count> as the number of fault reports since the last power-on reset, retained across software resets and watchdog resets.
X20. When the system detects a configuration fault (fault code 9) at start-up, it shall latch the safe state.
X21. Except at a power-on reset ([another requirement]), the system shall return a fault code's detection count to zero only after 60 s of fault-free operation, being time in the OPERATIONAL state since the most recent detection of any fault code, and no later than the end of that 60 s extended by the time lost to under-counting (at most 10 ms per reset and at most 100 us per update of the fault-free operating time).
X22. At a power-on reset, the system shall clear the safe-state latch, the per-code detection counts and the fault history.
X23. When a fault code 8 report is made at start-up, the system shall not enter the safe state because of the report itself; the only effect of a code 8 report on the outputs is the safe-state latch set under [another requirement] at the third detection of code 8, which [another requirement] then holds.
X24. While the safe-state latch is set, including after a software reset or a watchdog reset, the system shall hold both control outputs and the status signal low.
X25. From any reset until software configures them, the microcontroller pins of the two control outputs and the status signal shall be inputs.

Problems found in list X (count and short notes):

### List Y (25 requirements)

Y01. The system shall latch the safe state until a power-on reset on a configuration fault (fault code 9).
Y02. The system shall configure the window watchdog so that a refresh earlier than 6 ms or later than 12 ms after the previous refresh causes a reset.
Y03. The system shall continue servicing the watchdogs during start-up when the reset cause is a watchdog reset reported at start-up.
Y04. The system shall enter the safe state independently of the transmission of the fault report.
Y05. The system shall keep both control outputs and the status signal low from any reset until the start-up checks have passed.
Y06. The system shall request a software reset within 20 ms after the later of the completion of the fault report and the completion of the safe-state entry, at the first and second detection of the same fault code.
Y07. The system shall enter the safe state and transmit the fault report at the third detection of the same fault code without 60 s of fault-free operation since the first, and shall request no reset.
Y08. The system shall hold the latched safe state until a power-on reset.
Y09. The system shall under-count the fault-free operating time by at most 10 ms per reset and at most 100 µs per update.
Y10. The system shall keep the latch and the fault history in memory that survives software and watchdog resets.
Y11. The system shall count a code 8 report at start-up as a detection of code 8 for the latch rule.
Y12. The system shall not enter the safe state by a code 8 report at start-up alone.
Y13. The system shall put the outputs in the reset state (low) when a watchdog reset occurs before the fault report and the safe-state entry have completed.
Y14. The system shall classify the reset cause at start-up from the reset flags as power-on, independent watchdog, window watchdog, supervisor (software) reset or other.
Y15. The system shall transmit the start-up message `RST,<cause>` terminated by a line feed within 10 ms of the instant start-up classified the reset cause, with `<cause>` one of POR, IWDG, WWDG, SW, OTHER.
Y16. The system shall report a watchdog reset at start-up as fault code 8 with the entity IWDG or WWDG, the watchdog whose reset flag was set.
Y17. The system shall transmit the code 8 report within 10 ms of the instant start-up classified the reset cause.
Y18. The system shall use the time since the latest reset at which start-up classified the reset cause as `<ms since start>` of a code 8 report.
Y19. The system shall use the fault codes 1 alive, 2 late start, 3 overrun, 4 flow, 5 code integrity at start-up, 6 configuration integrity, 7 code integrity at run time, 8 watchdog reset, 9 configuration out of range.
Y20. The system shall count `<ms since start>` in milliseconds since the latest reset of any kind as an unsigned 32-bit decimal number that wraps to 0 after 4294967295 ms.
Y21. The system shall answer the request `GET RESET` with `RST,<cause>` within 50 ms, with `<cause>` one of POR, IWDG, WWDG, SW, OTHER.
Y22. The system shall report the state STARTUP in `STS` from any reset until the start-up checks have passed.
Y23. The system shall report the state SAFE in `STS` from the instant a fault is detected until the next reset.
Y24. The system shall report the state LATCHED in `STS` while the latch is set, overriding the other states.
Y25. The system shall report as `<fault count>` the number of fault reports since the last power-on reset, kept over software and watchdog resets.

Problems found in list Y (count and short notes):

