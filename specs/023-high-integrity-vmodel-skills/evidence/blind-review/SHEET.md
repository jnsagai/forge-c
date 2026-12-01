# Blind review sheet (40 requirements, arms hidden)

Score each requirement against the inputs in `packages/forge-c-hi/examples/safety-supervisor/accepted/needs/` (both
arms had the same inputs). Do not open `key.json` until every row is scored. To keep the arms hidden, the name of the
system is written the same way in every row ("the system"), references to other requirements are replaced by
"[another requirement]", and the sources are not shown.

Score: **0** usable as written; **1** minor (wording); **2** major (must be fixed before release); **3** blocking
(wrong, contradicts the inputs, or cannot be verified). Note the reason in a few words and the minutes the row took.

| Id | Requirement | Score | Reason | Minutes |
|---|---|---|---|---|
| R01 | When the start-up integrity checks have passed, no fault has been detected since the last reset and the safe-state latch is not set, the system shall drive the status signal high (operational). |  |  |  |
| R02 | The production build of the system shall not contain the fault-injection test hooks. |  |  |  |
| R03 | The system shall answer any other service request with `ERR`. |  |  |  |
| R04 | At the end of each control cycle, when the checkpoints of the tasks released in that cycle are missing or have not arrived in the configured release order, the system shall detect a program flow fault (fault code 4). |  |  |  |
| R05 | The system shall use the diagnostic serial line at 115200 baud, 8 data bits, no parity and 1 stop bit. |  |  |  |
| R06 | While the application runs, the system shall complete a full run-time check pass over a program code image of 1 MiB within 11 s. |  |  |  |
| R07 | Except at a power-on reset ([another requirement]), the system shall return a fault code's detection count to zero only after 60 s of fault-free operation, being time in the OPERATIONAL state since the most recent detection of any fault code, and no later than the end of that 60 s extended by the time lost to under-counting (at most 10 ms per reset and at most 100 us per update of the fault-free operating time). |  |  |  |
| R08 | When a fault code 8 report is made at start-up, the system shall not enter the safe state because of the report itself; the only effect of a code 8 report on the outputs is the safe-state latch set under [another requirement] at the third detection of code 8, which [another requirement] then holds. |  |  |  |
| R09 | The system shall provide a default start limit of 2 ms after release for each supervised task, configurable per task. |  |  |  |
| R10 | The system shall check at start-up, before any task is released, the program code CRC-32 computed from `__app_start` up to and excluding `__app_end` against the reference value stored in the 4 bytes at `__app_crc`. |  |  |  |
| R11 | The system shall give <ms since start> in a fault report as an unsigned 32 bit decimal number of milliseconds since the latest reset of any kind, wrapping to 0 ms after 4294967295 ms, taken at the instant of detection of the fault, and for fault code 8 at the instant start-up classified the reset cause. |  |  |  |
| R12 | The system shall continue servicing the watchdogs during start-up when the reset cause is a watchdog reset reported at start-up. |  |  |  |
| R13 | The system shall detect a flow fault (fault code 4) when the checkpoints of the tasks released in a control cycle do not arrive in the configured order, or a checkpoint is missing. |  |  |  |
| R14 | The system shall transmit a fault report within 10 ms of the detection of the fault. |  |  |  |
| R15 | The system shall not interrupt a line in transmission with a fault report. |  |  |  |
| R16 | When a service request is received while an answer is still being transmitted, the system shall not answer that request. |  |  |  |
| R17 | The system shall configure the independent watchdog with a timeout of 100 ms. |  |  |  |
| R18 | When the service request GET RESET is received while no answer is being transmitted, the system shall answer RST,<cause> with <cause> one of POR, IWDG, WWDG, SW or OTHER, naming the class of the latest reset, within 50 ms measured from receipt of the terminating line feed, extended by the transmission time of the fault reports sent between the request and its answer. |  |  |  |
| R19 | The system shall count a service request as received when its line feed is received, and shall measure the 50 ms answer time from that instant to the end of the last character of the answer on the line. |  |  |  |
| R20 | At start-up before any task is released, the system shall compute the CRC-32/MPEG-2 (polynomial 0x04C11DB7, initial value 0xFFFFFFFF, no reflection, no final XOR) over the configuration data block from linker symbol __cfg_start up to and excluding the byte at linker symbol __cfg_end, taken in increasing address order, and compare it with the 32 bit little-endian reference word stored at linker symbol __cfg_crc, outside that range. |  |  |  |
| R21 | The system shall check the program flow once per control cycle at the end of the control cycle. |  |  |  |
| R22 | From any reset until the start-up checks pass, while no fault has been detected since that reset and the safe-state latch is not set, the system shall report <state> as STARTUP (a detected fault is reported as SAFE per [another requirement] and a set latch as LATCHED per [another requirement], which takes priority per [an input]); a code 8 report at start-up does not by itself cause SAFE and leaves the reported state at STARTUP (counting of that report toward the latch rule is covered by [another requirement]). |  |  |  |
| R23 | The system shall process one 1 KiB segment of the program code per control cycle in the run-time code check. |  |  |  |
| R24 | The verification of timing limits shall use margins of at least 200 µs on either side of a limit. |  |  |  |
| R25 | The system shall send one flow fault report per control cycle. |  |  |  |
| R26 | The system shall use an independent watchdog (IWDG) as one of the two hardware watchdogs. |  |  |  |
| R27 | While the safe-state latch is set, the system shall report <state> as LATCHED, regardless of which other state condition holds. |  |  |  |
| R28 | The system shall keep a separate detection count for each fault code, so that a detection of a different code neither resets nor advances it. |  |  |  |
| R29 | The system shall detect a late start (fault code 2) for a supervised task that has not started when its start limit expires, at the instant the start limit expires. |  |  |  |
| R30 | The application image from linker symbol __app_start up to and excluding the byte at linker symbol __app_end shall be at most 1 MiB long. |  |  |  |
| R31 | While the safe-state latch is set, including after a software reset or a watchdog reset and after the start-up integrity checks have passed, the system shall not release any supervised task. |  |  |  |
| R32 | When, at start-up, a code 8 report is made, the system shall transmit the start-up message RST,<cause> on the diagnostic serial line before the code 8 report line. |  |  |  |
| R33 | The system shall detect a run-time code integrity fault (fault code 7, entity CODE) when the CRC-32 of a full pass differs from the reference value. |  |  |  |
| R34 | The system shall provide the default configuration of three 10 ms tasks T_IN, T_CTRL and T_OUT released in that order every 10 ms. |  |  |  |
| R35 | When, at start-up, a configuration value is outside its allowed range (a timing limit longer than its task period, a zero period or an unknown task), the system shall detect a configuration fault (fault code 9, entity CONFIG). |  |  |  |
| R36 | The system shall use the time of detection of the fault as `<ms since start>`. |  |  |  |
| R37 | The system shall not enter the safe state by a code 8 report at start-up alone. |  |  |  |
| R38 | When, at start-up, the reset cause is classified as an independent watchdog reset or a window watchdog reset, the system shall report fault code 8 with the entity IWDG or WWDG respectively as a fault report line FLT,<code>,<entity>,<ms since start> terminated by a line feed on the diagnostic serial line within 10 ms of the instant start-up classified the reset cause, including for a watchdog reset that interrupted the handling of an earlier fault. |  |  |  |
| R39 | From any reset until the start-up integrity checks have passed, the system shall hold both control outputs and the status signal low. |  |  |  |
| R40 | The system shall use the end of the control cycle as the detectable instant of a flow fault. |  |  |  |
