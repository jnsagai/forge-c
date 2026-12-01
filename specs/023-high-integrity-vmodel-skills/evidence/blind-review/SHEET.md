# Blind review sheet (40 requirements, arms hidden)

Score each requirement against `../../../../packages/forge-c-hi/examples/safety-supervisor/accepted/needs/` (the same
inputs both arms had). Do not open `key.json` until every row is scored.

Score: **0** usable as written; **1** minor (wording); **2** major (must be fixed before release); **3** blocking
(wrong, contradicts the inputs, or cannot be verified). Note the reason in a few words.

| Id | Requirement | Sources | Score | Reason |
|---|---|---|---|---|
| R01 | When the start-up integrity checks have passed, no fault has been detected since the last reset and the safe-state latch is not set, the controller shall drive the status signal high (operational). | CON-SUP-109 CON-SUP-117 CON-SUP-130 STK-SUP-009 |  |  |
| R02 | The production build of the supervisor shall not contain the fault-injection test hooks. | CON-SUP-116 STK-SUP-015 |  |  |
| R03 | The supervisor shall answer any other service request with `ERR`. | STK-SUP-013 CON-SUP-113 |  |  |
| R04 | At the end of each control cycle, when the checkpoints of the tasks released in that cycle are missing or have not arrived in the configured release order, the controller shall detect a program flow fault (fault code 4). | STK-SUP-003 CON-SUP-104 |  |  |
| R05 | The controller shall use the diagnostic serial line at 115200 baud, 8 data bits, no parity and 1 stop bit. | CON-SUP-007 STK-SUP-012 STK-SUP-013 |  |  |
| R06 | While the application runs, the controller shall complete a full run-time check pass over a program code image of 1 MiB within 11 s. | STK-SUP-008 CON-SUP-108 CON-SUP-129 |  |  |
| R07 | Except at a power-on reset (SYS-SUP-060), the controller shall return a fault code's detection count to zero only after 60 s of fault-free operation, being time in the OPERATIONAL state since the most recent detection of any fault code, and no later than the end of that 60 s extended by the time lost to under-counting (at most 10 ms per reset and at most 100 us per update of the fault-free operating time). | CON-SUP-140 STK-SUP-010 CON-SUP-135 CON-SUP-136 CON-SUP-117 |  |  |
| R08 | When a fault code 8 report is made at start-up, the controller shall not enter the safe state because of the report itself; the only effect of a code 8 report on the outputs is the safe-state latch set under SYS-SUP-065 at the third detection of code 8, which SYS-SUP-070 then holds. | CON-SUP-130 CON-SUP-137 CON-SUP-117 STK-SUP-010 |  |  |
| R09 | The supervisor shall provide a default start limit of 2 ms after release for each supervised task, configurable per task. | STK-SUP-004 CON-SUP-103 |  |  |
| R10 | The supervisor shall check at start-up, before any task is released, the program code CRC-32 computed from `__app_start` up to and excluding `__app_end` against the reference value stored in the 4 bytes at `__app_crc`. | STK-SUP-007 CON-SUP-107 CON-SUP-124 CON-SUP-146 |  |  |
| R11 | The controller shall give <ms since start> in a fault report as an unsigned 32 bit decimal number of milliseconds since the latest reset of any kind, wrapping to 0 ms after 4294967295 ms, taken at the instant of detection of the fault, and for fault code 8 at the instant start-up classified the reset cause. | STK-SUP-012 CON-SUP-126 CON-SUP-131 CON-SUP-141 |  |  |
| R12 | The supervisor shall continue servicing the watchdogs during start-up when the reset cause is a watchdog reset reported at start-up. | STK-SUP-005 CON-SUP-137 |  |  |
| R13 | The supervisor shall detect a flow fault (fault code 4) when the checkpoints of the tasks released in a control cycle do not arrive in the configured order, or a checkpoint is missing. | STK-SUP-003 CON-SUP-104 CON-SUP-112 |  |  |
| R14 | The supervisor shall transmit a fault report within 10 ms of the detection of the fault. | STK-SUP-012 CON-SUP-112 |  |  |
| R15 | The supervisor shall not interrupt a line in transmission with a fault report. | STK-SUP-012 CON-SUP-143 |  |  |
| R16 | When a service request is received while an answer is still being transmitted, the controller shall not answer that request. | CON-SUP-139 STK-SUP-013 |  |  |
| R17 | The supervisor shall configure the independent watchdog with a timeout of 100 ms. | STK-SUP-006 CON-SUP-106 |  |  |
| R18 | When the service request GET RESET is received while no answer is being transmitted, the controller shall answer RST,<cause> with <cause> one of POR, IWDG, WWDG, SW or OTHER, naming the class of the latest reset, within 50 ms measured from receipt of the terminating line feed, extended by the transmission time of the fault reports sent between the request and its answer. | STK-SUP-011 CON-SUP-139 CON-SUP-118 CON-SUP-111 |  |  |
| R19 | The supervisor shall count a service request as received when its line feed is received, and shall measure the 50 ms answer time from that instant to the end of the last character of the answer on the line. | STK-SUP-013 CON-SUP-138 |  |  |
| R20 | At start-up before any task is released, the controller shall compute the CRC-32/MPEG-2 (polynomial 0x04C11DB7, initial value 0xFFFFFFFF, no reflection, no final XOR) over the configuration data block from linker symbol __cfg_start up to and excluding the byte at linker symbol __cfg_end, taken in increasing address order, and compare it with the 32 bit little-endian reference word stored at linker symbol __cfg_crc, outside that range. | STK-SUP-007 CON-SUP-107 CON-SUP-129 CON-SUP-142 CON-SUP-146 |  |  |
| R21 | The supervisor shall check the program flow once per control cycle at the end of the control cycle. | STK-SUP-003 CON-SUP-104 |  |  |
| R22 | From any reset until the start-up checks pass, while no fault has been detected since that reset and the safe-state latch is not set, the controller shall report <state> as STARTUP (a detected fault is reported as SAFE per SYS-SUP-068 and a set latch as LATCHED per SYS-SUP-069, which takes priority per CON-SUP-130); a code 8 report at start-up does not by itself cause SAFE and leaves the reported state at STARTUP (counting of that report toward the latch rule is covered by SYS-SUP-035). | STK-SUP-013 CON-SUP-125 CON-SUP-130 CON-SUP-137 |  |  |
| R23 | The supervisor shall process one 1 KiB segment of the program code per control cycle in the run-time code check. | STK-SUP-008 CON-SUP-108 |  |  |
| R24 | The verification of timing limits shall use margins of at least 200 µs on either side of a limit. | STK-SUP-002 CON-SUP-127 |  |  |
| R25 | The supervisor shall send one flow fault report per control cycle. | STK-SUP-012 CON-SUP-122 |  |  |
| R26 | The supervisor shall use an independent watchdog (IWDG) as one of the two hardware watchdogs. | STK-SUP-006 CON-SUP-003 |  |  |
| R27 | While the safe-state latch is set, the controller shall report <state> as LATCHED, regardless of which other state condition holds. | STK-SUP-013 CON-SUP-125 CON-SUP-130 CON-SUP-137 |  |  |
| R28 | The controller shall keep a separate detection count for each fault code, so that a detection of a different code neither resets nor advances it. | CON-SUP-140 STK-SUP-010 CON-SUP-135 |  |  |
| R29 | The supervisor shall detect a late start (fault code 2) for a supervised task that has not started when its start limit expires, at the instant the start limit expires. | STK-SUP-002 CON-SUP-103 CON-SUP-128 CON-SUP-112 |  |  |
| R30 | The application image from linker symbol __app_start up to and excluding the byte at linker symbol __app_end shall be at most 1 MiB long. | STK-SUP-007 STK-SUP-008 CON-SUP-107 |  |  |
| R31 | While the safe-state latch is set, including after a software reset or a watchdog reset and after the start-up integrity checks have passed, the controller shall not release any supervised task. | STK-SUP-010 CON-SUP-117 |  |  |
| R32 | When, at start-up, a code 8 report is made, the controller shall transmit the start-up message RST,<cause> on the diagnostic serial line before the code 8 report line. | CON-SUP-145 CON-SUP-144 STK-SUP-011 |  |  |
| R33 | The supervisor shall detect a run-time code integrity fault (fault code 7, entity CODE) when the CRC-32 of a full pass differs from the reference value. | STK-SUP-008 CON-SUP-112 CON-SUP-124 |  |  |
| R34 | The supervisor shall provide the default configuration of three 10 ms tasks T_IN, T_CTRL and T_OUT released in that order every 10 ms. | STK-SUP-004 CON-SUP-101 CON-SUP-006 |  |  |
| R35 | When, at start-up, a configuration value is outside its allowed range (a timing limit longer than its task period, a zero period or an unknown task), the controller shall detect a configuration fault (fault code 9, entity CONFIG). | CON-SUP-115 CON-SUP-119 STK-SUP-004 STK-SUP-009 |  |  |
| R36 | The supervisor shall use the time of detection of the fault as `<ms since start>`. | STK-SUP-012 CON-SUP-131 CON-SUP-105 |  |  |
| R37 | The supervisor shall not enter the safe state by a code 8 report at start-up alone. | STK-SUP-010 CON-SUP-130 CON-SUP-137 |  |  |
| R38 | When, at start-up, the reset cause is classified as an independent watchdog reset or a window watchdog reset, the controller shall report fault code 8 with the entity IWDG or WWDG respectively as a fault report line FLT,<code>,<entity>,<ms since start> terminated by a line feed on the diagnostic serial line within 10 ms of the instant start-up classified the reset cause, including for a watchdog reset that interrupted the handling of an earlier fault. | STK-SUP-009 STK-SUP-011 CON-SUP-112 CON-SUP-119 CON-SUP-121 CON-SUP-144 CON-SUP-141 |  |  |
| R39 | From any reset until the start-up integrity checks have passed, the controller shall hold both control outputs and the status signal low. | CON-SUP-109 CON-SUP-132 CON-SUP-121 STK-SUP-009 |  |  |
| R40 | The supervisor shall use the end of the control cycle as the detectable instant of a flow fault. | STK-SUP-009 CON-SUP-105 |  |  |
