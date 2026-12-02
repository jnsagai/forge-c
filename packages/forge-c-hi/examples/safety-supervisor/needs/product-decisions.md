# Safety Supervisor: product-owner decisions

**Fictional demo product.** These decisions were written by Claude on the owner's behalf (the owner was not asked about
each one; see the feature's owner-decisions record). Some relax a need or rest on hardware or timing assumptions without
evidence, and say so. They stand for the answers a product owner gives after the first run stopped BLOCKED on open
points (the stakeholder needs alone leave these values undecided, and the package refuses to guess them). They are
demo inputs, not recommendations for a real product. Requirements may cite them like constraints.

| ID | Decision |
|---|---|
| CON-SUP-101 | Supervised tasks: three 10 ms tasks, T_IN, T_CTRL and T_OUT, released in that order every 10 ms, and one 100 ms task, T_DIAG, released after T_OUT in every tenth 10 ms period. The 10 ms period is the control cycle. |
| CON-SUP-102 | Alive supervision starts when the start-up integrity checks have passed. A supervised task that has not completed an execution for 2 consecutive periods of its own has stopped. |
| CON-SUP-103 | Timing limits per task are configuration values. Defaults: a task starts at most 2 ms after its release; a 10 ms task executes for at most 3 ms and T_DIAG for at most 20 ms. Times are measured with a 100 µs resolution. A start later than the limit is a late start; an execution longer than the limit is an overrun, detected when the limit expires. |
| CON-SUP-104 | Program flow is checked once per control cycle at its end: the checkpoints of the tasks released in that cycle must arrive in the configured order; a missing or out-of-order checkpoint is a flow fault. |
| CON-SUP-105 | The 50 ms reaction time of STK-SUP-009 counts from the instant the fault becomes detectable by its rule (end of the alive window, expiry of a timing limit, end of the control cycle for flow, completion of the failing integrity computation) to both control outputs being off and the status signal showing "not operational". |
| CON-SUP-106 | Independent watchdog timeout: 100 ms. Window watchdog: one refresh per control cycle at its end; a refresh earlier than 6 ms or later than 12 ms after the previous refresh causes a reset. Register values are derived in the design from the reference manual. |
| CON-SUP-107 | Program code is the application image in flash between the linker symbols `__app_start` and `__app_end` (at most 1 MiB). Configuration data is one block with its own stored CRC-32 (polynomial 0x04C11DB7). Both are checked at start-up before any task is released. |
| CON-SUP-108 | The run-time code check processes one 1 KiB segment per control cycle and must complete a full pass of a 1 MiB image within 11 s. It uses at most 0.5 ms of processor time per control cycle. |
| CON-SUP-109 | Control outputs: two digital outputs; "off" means driven low. Status signal: one digital output, high = operational, low = not operational. From any reset until the start-up checks pass, both control outputs and the status signal are low. |
| CON-SUP-110 | After entering the safe state the supervisor transmits the fault report and then requests a software reset within 20 ms. A fault is "the same" when its fault code is the same. Three consecutive supervisor resets with the same fault code, without 60 s of fault-free operation in between, latch the safe state until a power-on reset. The latch and the fault history are kept in memory that survives software and watchdog resets but not power loss. |
| CON-SUP-111 | Reset causes are classified at start-up from the reset flags as: power-on, independent watchdog, window watchdog, supervisor (software) reset, or other. The cause is sent in a start-up message and is readable by the service tool. |
| CON-SUP-112 | Fault report line: `FLT,<code>,<entity>,<ms since start>` terminated by a line feed, sent within 10 ms of detection. Codes: 1 alive, 2 late start, 3 overrun, 4 flow, 5 code integrity at start-up, 6 configuration integrity, 7 code integrity at run time, 8 watchdog reset, 9 configuration out of range. Entity: the task name or `CODE` / `CONFIG`. |
| CON-SUP-113 | Service requests on the diagnostic line: `GET STATUS` returns `STS,<state>,<fault count>` and `GET FAULTS` returns the last 8 fault reports, each answered within 50 ms. Any other request is answered `ERR`. |
| CON-SUP-114 | Processor time (STK-SUP-014) is the supervisor's execution time over any 1 s window in normal operation (no fault, no service request), measured on the simulator at the configured core clock. |
| CON-SUP-115 | A configuration value outside its allowed range (a timing limit longer than the task period, a zero period, an unknown task) is a configuration fault (code 9) at start-up and latches the safe state. |
| CON-SUP-116 | Each fault class can be injected through test hooks that exist only in test builds; integration and system tests run on the Renode simulator. |

**Second round.** Answers to the four blocking open points of run 4 (same fictional demo product owner).

| ID | Decision |
|---|---|
| CON-SUP-117 | The safe state latches at the **third detection** of the same fault code without 60 s of fault-free operation since the first: the first and second detections each lead to the safe state, the fault report and a supervisor reset; the third leads to the safe state and the fault report and requests no reset. The latch holds until a power-on reset. This is how "three consecutive supervisor resets" in CON-SUP-110 is to be read. |
| CON-SUP-118 | The service request `GET RESET` returns `RST,<cause>` with `<cause>` one of `POR`, `IWDG`, `WWDG`, `SW`, `OTHER` (the classes of CON-SUP-111), answered within 50 ms. It is added to the requests of CON-SUP-113. |
| CON-SUP-119 | Fault report entity for code 8 (watchdog reset): `IWDG` or `WWDG`, the watchdog whose reset flag was set. For code 9 (configuration out of range): `CONFIG`. |
| CON-SUP-120 | The fault report and the safe-state entry are independent: the report is transmitted within 10 ms of detection (CON-SUP-112) and the safe state is entered within 50 ms of the detectable instant (CON-SUP-105), in either order. The supervisor reset of CON-SUP-110 is requested within 20 ms after the later of the two has completed. This replaces "after entering the safe state the supervisor transmits the fault report" in CON-SUP-110. |

**Third round.** Answers to the two blocking open points left after the second round.

| ID | Decision |
|---|---|
| CON-SUP-121 | Watchdog servicing stops at fault detection (STK-SUP-005 applies without exception). If a watchdog reset comes before the fault report and safe-state entry have completed, the reset itself puts the outputs in the reset state of CON-SUP-109 (safe), and the fault is reported at the next start-up as code 8 with the watchdog's name as entity (CON-SUP-119). No report is required for the fault that was being handled. |
| CON-SUP-122 | Entity for fault code 4 (program flow): the first task, in the configured release order, whose checkpoint is missing or out of order in that control cycle. One report per control cycle. |

**Fourth round.** Clarifies CON-SUP-122 (open point after the third round).

| ID | Decision |
|---|---|
| CON-SUP-123 | To find the entity of a flow fault (CON-SUP-122), the checkpoints received in the control cycle are compared with the configured release order position by position. The entity is the task expected at the first position where the received checkpoint differs or is missing. Example: expected T_IN, T_CTRL; received T_CTRL, T_IN: the entity is T_IN. |

**Fifth round.** The inspector judged five deferred open points to be needed at system level; the product owner
decides them.

| ID | Decision |
|---|---|
| CON-SUP-124 | Program code integrity uses the same CRC-32 as the configuration block (CON-SUP-107). The reference value is stored in the 4 bytes at linker symbol `__app_crc`, outside the checked range `__app_start`..`__app_end`. |
| CON-SUP-125 | `<state>` in `STS,<state>,<fault count>` is one of `STARTUP`, `OPERATIONAL`, `SAFE`, `LATCHED`. `<fault count>` is the number of fault reports since the last power-on reset; like the fault history it survives software and watchdog resets (CON-SUP-110). |
| CON-SUP-126 | `<ms since start>` counts milliseconds since the latest reset of any kind, as an unsigned 32-bit decimal number that wraps to 0 after 4294967295 ms. |
| CON-SUP-127 | A measured start delay or execution time equal to its limit is within the limit. Because times are measured with 100 µs resolution, a violation may be detected up to 100 µs after the limit expires; verification uses margins of at least 200 µs on either side of a limit. |
| CON-SUP-128 | A supervised task that has not started when its start limit expires has a late start (code 2), detected when the start limit expires. |

**Sixth round.** Completes CON-SUP-124 and CON-SUP-125.

| ID | Decision |
|---|---|
| CON-SUP-129 | The CRC-32 of CON-SUP-107 and CON-SUP-124 is CRC-32/MPEG-2: polynomial 0x04C11DB7, initial value 0xFFFFFFFF, no input or output reflection, no final XOR, computed over the bytes in increasing address order. Each stored reference is a 32-bit little-endian word. |
| CON-SUP-130 | Status states: `STARTUP` from any reset until the start-up checks pass; `OPERATIONAL` while supervising with no fault; `SAFE` from the instant a fault is detected (during start-up or operation) until the next reset; `LATCHED` while the latch of CON-SUP-117 is set (it overrides the others). A code 8 report at start-up is a report only: it counts as a detection of code 8 for CON-SUP-117 but does not by itself enter the safe state, and start-up continues. |

**Seventh round.** Software-level questions raised while deriving the software requirements.

| ID | Decision |
|---|---|
| CON-SUP-131 | `<ms since start>` in a fault report is the time of **detection** of the fault (the instant its rule fires, CON-SUP-105), not of transmission. |
| CON-SUP-132 | From any reset until software configures them, the two control outputs and the status signal are held low by external pull-down resistors on the board; the microcontroller pins are inputs in that interval. Software configures them as outputs driven low before any other start-up step. |
| CON-SUP-133 | Of the 50 ms reaction time (CON-SUP-105), the output stage on the board takes at most 1 ms from the pin change to the output level; software must have changed the pins within 49 ms of the detectable instant. |
| CON-SUP-134 | `GET FAULTS` returns the fault reports held, oldest first, at most 8, one per line, followed by a line `END`; with none held it returns only `END`. |
| CON-SUP-135 | The 60 s of fault-free operation in CON-SUP-110 and CON-SUP-117 count only time in the `OPERATIONAL` state; time in reset, start-up or the safe state does not count. |

**Eighth round.**

| ID | Decision |
|---|---|
| CON-SUP-136 | The fault-free operating time of CON-SUP-135 may **under-count** by at most 10 ms per reset (time since its last update may be lost at an unannounced reset) and by at most 100 µs per update from measurement resolution; it must never over-count. An under-count only makes the latch of CON-SUP-117 more conservative and is accepted. |

**Ninth round.** Raised by the clean run 5.

| ID | Decision |
|---|---|
| CON-SUP-137 | A code 8 report at start-up (CON-SUP-130) records a reset that already happened; it is **not** a fault detection in the sense of CON-SUP-121. Watchdog servicing during start-up continues as for any start-up, and the report counts only toward the latch rule of CON-SUP-117. |
| CON-SUP-138 | A service request is a line of at most 32 ASCII characters ended by a line feed. It counts as received when its line feed is received. The 50 ms answer time of CON-SUP-113 runs from that instant to the end of the answer's last character on the line. A line longer than 32 characters is answered `ERR`. |

**Tenth round.**

| ID | Decision |
|---|---|
| CON-SUP-139 | The service tool sends a request only after it has received the complete answer to its previous one. A request received while an answer is still being transmitted is ignored (no answer). Fault reports have priority over answers: the 50 ms answer time of CON-SUP-138 is extended by the transmission time of the fault reports sent between the request and its answer. |
| CON-SUP-140 | Each fault code keeps its own count for the latch of CON-SUP-117: a detection of a different code neither resets nor advances it (codes 1, 2, 1, 1 latch at the third detection of code 1). A count returns to zero only after 60 s of fault-free operation (CON-SUP-135). This replaces "consecutive" in CON-SUP-110. |

**Eleventh round.**

| ID | Decision |
|---|---|
| CON-SUP-141 | The `<ms since start>` of a code 8 report is the time, since the latest reset, at which start-up classified the reset cause (CON-SUP-111). |

**Twelfth round.** Raised by run 6, the first run with the governance step.

| ID | Decision |
|---|---|
| CON-SUP-142 | The configuration data block lies between the linker symbols `__cfg_start` and `__cfg_end`. Its stored CRC-32 reference is the 4 bytes at linker symbol `__cfg_crc`, outside the checked range `__cfg_start`..`__cfg_end`: the same treatment as for program code (CON-SUP-124). |
| CON-SUP-143 | A fault report raised while an answer is being transmitted waits only for the end of the answer line in transmission (its line feed); it is sent before any further line of that answer. Answer lines are at most 40 characters including the line feed (at most 3.5 ms at 115200 baud), so the 10 ms of CON-SUP-112 still holds. A fault report never interrupts a line in the middle. |
| CON-SUP-144 | The code 8 report at start-up (CON-SUP-130) is transmitted within 10 ms of the instant start-up classified the reset cause (CON-SUP-141). |

**Thirteenth round.** Raised by run 6 pass 2.

| ID | Decision |
|---|---|
| CON-SUP-145 | The start-up message of CON-SUP-111 is the line `RST,<cause>` (the form and causes of CON-SUP-118) terminated by a line feed. It is transmitted within 10 ms of the instant start-up classified the reset cause, and before the code 8 report of CON-SUP-144 when there is one. |

**Fourteenth round.** Raised by run 6 pass 3.

| ID | Decision |
|---|---|
| CON-SUP-146 | The end symbols `__app_end` and `__cfg_end` are the address **after** the last byte: the checked ranges are `__app_start` up to and excluding `__app_end`, and `__cfg_start` up to and excluding `__cfg_end`. |

**Fifteenth round.** Raised by run 6 pass 4.

| ID | Decision |
|---|---|
| CON-SUP-147 | Behaviour at exact equality with a timing limit (CON-SUP-127: equal is within the limit) is verified by **analysis** of the measurement and the comparison (100 µs resolution, a fault only when the measured value is greater than the limit). Tests keep the margins of CON-SUP-127. A requirement that states the equality rule therefore names analysis as its verification method. |

**Sixteenth round.** Raised by the architecture stages of the full-V run. CON-SUP-149 and CON-SUP-150 correct two
contradictions between earlier decisions.

| ID | Decision |
|---|---|
| CON-SUP-149 | **Replaces the part of CON-SUP-104 that concerns T_DIAG.** The end-of-cycle program flow check covers T_IN, T_CTRL and T_OUT only. T_DIAG is preemptible by the 10 ms tasks, may span control cycles, and is supervised by the alive, late-start and overrun rules. Its execution limit is elapsed time from its start, preemption included. The end-of-cycle watchdog servicing does not wait for T_DIAG to finish. |
| CON-SUP-150 | **Replaces the 10 ms claim of CON-SUP-143 for several reports, and limits CON-SUP-112 and CON-SUP-120 accordingly.** The 10 ms apply to a fault report that has no other fault report pending. Reports detected while others are pending are sent in detection order, each within 10 ms after the previous one completes. Up to 16 reports can be pending; a further one is dropped and still counted in the fault count. A fault history entry is kept for every report, dropped or not. |
| CON-SUP-151 | The safe-state latch, the detection counts, the fault count and the fault history are kept in a RAM region that start-up code does not initialise, protected by its own CRC-32 (CON-SUP-129). At start-up after a power-on reset, or when that CRC is wrong, the region is set to its power-on values. The design confirms from the reference manual, by section and page, that the chosen region keeps its content across software and watchdog resets. |
| CON-SUP-152 | The configured core clock is 200 MHz. |
| CON-SUP-153 | The board's electrical design is outside this product: supply range, power-on reset timing, pin and output-stage voltage levels, drive capability and pull-down values belong to the board project and its review. This product specifies and verifies these interfaces at logical level (low, high) and in time only. |
| CON-SUP-154 | On a framing, noise or overrun error on the diagnostic line, the characters received since the last line feed are discarded up to and including the next line feed, without an answer and without a fault report. |
| CON-SUP-155 | The window watchdog is enabled at the end of the first control cycle after the start-up integrity checks have passed, and refreshed once per control cycle from then on. During the start-up checks only the independent watchdog runs; it is serviced after every 64 KiB checked. |
| CON-SUP-156 | There is no memory protection between the supervisor and the application tasks on the shared core. The application tasks are developed to the same integrity level as the supervisor, and freedom from interference is not claimed. |
| CON-SUP-157 | Withdrawn; replaced by CON-SUP-166: the missing models were built. |
| CON-SUP-158 | **Measurement (fact).** A table-driven CRC-32/MPEG-2 loop compiled with arm-none-eabi-gcc 10.3.1 (`-mcpu=cortex-m55 -O2`) has 6 instructions per byte, about 6150 for a 1 KiB segment. The 0.5 ms limit at 200 MHz is 100 000 core cycles. Cycles per instruction and memory wait states were not measured. Execution-time evidence on the target is not available in this project; see CON-SUP-167. |

**Seventeenth round.**

| ID | Decision |
|---|---|
| CON-SUP-159 | A fault is entered in the fault history and counted in the fault count when it is detected, not when its report is sent. Fault reports still pending or partly sent when a reset occurs are lost and are not sent again after the reset; CON-SUP-112 and CON-SUP-150 do not apply to them. Their faults stay in the history and the count as CON-SUP-125 and CON-SUP-151 say. |

**Eighteenth round.**

| ID | Decision |
|---|---|
| CON-SUP-160 | Withdrawn; replaced by CON-SUP-164. It prescribed a storage mechanism, which is a design matter. |
| CON-SUP-161 | The history entry, the fault count and the per-code detection count of a fault are updated together, in one update of the retained data, completed within 1 ms of the detection. After a reset during that update the fault is either completely present (entry and both counts) or completely absent; both are acceptable. |

**Nineteenth round.**

| ID | Decision |
|---|---|
| CON-SUP-162 | Withdrawn; replaced by CON-SUP-164. It prescribed a storage mechanism, which is a design matter. |
| CON-SUP-163 | Withdrawn; replaced by CON-SUP-164. It prescribed a storage mechanism, which is a design matter. |

**Twentieth round.** Withdraws CON-SUP-160, 162 and 163.

| ID | Decision |
|---|---|
| CON-SUP-164 | After a reset other than power-on, the retained data of CON-SUP-151 is either the data before or the data after the update the reset interrupted, never a mixture; a reset never clears the safe-state latch by interrupting an update. This replaces the wrong-CRC rule of CON-SUP-151: if no intact retained data is found after a reset other than power-on, the system starts with the safe state latched, the counts and the history empty, and reports no additional fault for it. After a power-on reset the retained data has its power-on values. The storage mechanism is chosen in the design; there is no limit on the number of updates. |
| CON-SUP-165 | Withdrawn; the deviation from STK-SUP-015 is no longer needed (CON-SUP-166). |

**Twenty-first round.** Withdraws CON-SUP-157 and CON-SUP-165.

| ID | Decision |
|---|---|
| CON-SUP-166 | **Verification environment (fact).** Host tests with the hardware interface replaced by fakes, and one combined simulator platform (`sim/`, Renode, Cortex-M55) with time-driven IWDG, WWDG, reset flags, USART1, GPIOA, TIM2, CRC and retained RAM, on which every fault class can be injected and its complete reaction observed. The watchdog reset times measured on it are 100.0 ms (IWDG) and 10.49 ms (WWDG). Its limits are listed in `sim/README.md`; in particular it is not cycle accurate: execution time is verified on it only under the assumption of CON-SUP-167. |

**Twenty-second round.**

| ID | Decision |
|---|---|
| CON-SUP-167 | **Timing assumption.** Processor-time limits (CON-SUP-108, CON-SUP-114) are verified by test on the simulator platform, which executes 50 million instructions per second: an assumed average of 4 clock cycles per instruction at the 200 MHz of CON-SUP-152. A limit is met when the time measured there is within it. The assumption is not confirmed on hardware. Confirming it on the target is an obligation on the integrator of the product, listed in the review package; until then the result holds under this assumption only. |

**Twenty-third round.** Raised by the architecture stages of the full-V run. CON-SUP-170 and CON-SUP-171 relax two bounds that earlier decisions stated without counting concurrent work.

| ID | Decision |
|---|---|
| CON-SUP-168 | **Replaces the wording of CON-SUP-114 on cycles.** The only limit on the supervisor's total processor time in normal operation is 10 % over any 1 s window. There is no limit per control cycle on the total; CON-SUP-108 alone limits the run-time code check per cycle. A per-cycle budget in an architecture is a design allocation; a cycle that also clears the detection counts (CON-SUP-140) may exceed it as long as the 1 s limit holds and the end-of-cycle watchdog service stays inside its window. |
| CON-SUP-169 | **Clarifies CON-SUP-139.** An answer counts as being transmitted from the instant its request is accepted (its line feed is received while no answer is being transmitted) to the end of the last character of the answer. A request received in that time is ignored. |
| CON-SUP-170 | **Replaces the 1 ms of CON-SUP-161 for concurrent faults.** One update of the retained data may record any number of faults that are pending when it starts. A fault detected while no update is running is recorded by an update completed within 1 ms of the detection; a fault detected while an update is running is recorded by the next update, completed within 2 ms of the detection. An update, whatever number of faults it records, uses at most 0.5 ms of processor time, verified under CON-SUP-167. |
| CON-SUP-171 | **Extends CON-SUP-140.** The check that 60 s of fault-free operation have passed is made once per control cycle. The counts return to zero at the latest 20 ms after the end of the 60 s (as extended by the under-count of CON-SUP-136), and never before it. The 60 s start at the instant the supervisor recognises the fault in software; after a reset that follows a detection, time from before that detection does not count. |

**Twenty-fourth round.** Raised by the system architecture stage of the full-V run. CON-SUP-127 allowed for the measurement resolution only, not for the time the supervisor needs to notice an expired limit.

| ID | Decision |
|---|---|
| CON-SUP-172 | **Replaces the 100 µs detection bound of CON-SUP-127.** A late start or an overrun is detected no later than 200 µs after the limit expires: 100 µs for the measurement resolution and 100 µs for the supervisor's reaction. A task that starts or completes no more than 100 µs after its limit may be treated as within the limit or as a violation; both are accepted. A task that starts or completes within its limit is never a violation. The verification margins of at least 200 µs on either side of a limit stay as they are; a test may check the 200 µs bound with a violation that lasts longer than 200 µs. |

**Twenty-fifth round.** Raised by the system requirements stage of the full-V run. One rule instead of separate exceptions.

| ID | Decision |
|---|---|
| CON-SUP-173 | **Recorded fault.** A fault is recorded when the update of the retained data that contains it has completed. Every rule that a fault is in the fault count, in the fault history or in its detection count (CON-SUP-125, CON-SUP-140, CON-SUP-150, CON-SUP-159, CON-SUP-161, CON-SUP-170), also for a dropped report, applies to recorded faults and to the retained data as it is until the next power-on reset or the next start-up without intact retained data (CON-SUP-164). A fault that is detected but not yet recorded when a reset occurs, whether or not its update has begun, is after a reset other than power-on either completely present or completely absent; both are accepted. Requirements state this rule once and refer to "a recorded fault" instead of listing the resets as exceptions. |

**Twenty-sixth round.**

| ID | Decision |
|---|---|
| CON-SUP-174 | The fault history holds the entries of the 8 most recently recorded faults (the ones `GET FAULTS` returns, CON-SUP-113); recording a further fault replaces the oldest entry. The fault count is an unsigned 32-bit number, reported in decimal, that stays at 4294967295 when it reaches it. A detection count stays at 3 when it reaches it (the latch value of CON-SUP-117). Replacing an entry and staying at a maximum are part of the update that records the fault and are not a loss of a recorded fault. |

**Twenty-seventh round.**

| ID | Decision |
|---|---|
| CON-SUP-175 | A commanded or controlled shutdown is out of scope: the product has no shutdown command and no low-power mode. Power is removed without notice. The software has no function for it; the output levels while unpowered belong to the board project (CON-SUP-153), the retained data is lost (CON-SUP-110), and the next start is a power-on reset. |

**Twenty-eighth round.**

| ID | Decision |
|---|---|
| CON-SUP-176 | **Permitted configurations (STK-SUP-004).** The application tasks are the four tasks of CON-SUP-101: T_IN, T_CTRL and T_OUT with a period of 10 ms and T_DIAG with a period of 100 ms. A configuration sets, for each of them, whether it is supervised and its timing limits, and it sets the release order of the 10 ms tasks. At least one 10 ms task is supervised. The periods are 10 ms and 100 ms as given (CON-SUP-006); any other period, an unknown task, a task listed twice, a missing task or no supervised 10 ms task is a configuration fault (code 9, CON-SUP-115). All four tasks are released whether supervised or not. Program flow supervision (CON-SUP-104, CON-SUP-149) covers the supervised 10 ms tasks in their configured order; checkpoints of an unsupervised task are ignored and it raises no fault. |

**Twenty-ninth round.** CON-SUP-177 answers the software architecture stage of the full-V run. CON-SUP-178..180 answer open points that the architecture stages had deferred to the design.

| ID | Decision |
|---|---|
| CON-SUP-177 | When the line feed of a request is received within 1 ms before or after the end of the last character of an answer, the request may be accepted or ignored; both are accepted, and nothing else may happen (no partial answer, no wrong answer). This limits CON-SUP-139 and CON-SUP-169. |
| CON-SUP-178 | **Platform allocation.** The boot code, which is not part of this product, starts the supervisor with these clocks: core, TIM2 and USART1 at 200 MHz, WWDG input clock 50 MHz, IWDG 32 kHz. The time base is TIM2 and its interrupt, the diagnostic line is USART1 and its interrupt. The control outputs are PA0 and PA1, the status signal is PA2. A software reset is requested through the system control block of the processor core. Register details and the retained memory region are taken from RM0486 by section and page in the design. |
| CON-SUP-179 | **Task dispatch.** The supervisor's scheduler dispatches the application tasks: the released 10 ms tasks run to completion one after the other in release order; T_DIAG runs when no 10 ms task is pending and is preempted by them. There is no operating system. The supervisor may use at most 64 KiB of code and 32 KiB of RAM, stacks included. A scheduler activation that comes too late has no fault code of its own: the window watchdog is then not refreshed. |
| CON-SUP-180 | The application supplies the task entry functions and identities in a constant table at linker symbol `__task_table`, part of the program code, that is checked with it (CON-SUP-107). Its format is defined in the design. |

**Thirtieth round.** CON-SUP-101 gave a release order but no release instants; with run-to-completion (CON-SUP-179) the 2 ms start limit could not hold.

| ID | Decision |
|---|---|
| CON-SUP-181 | **Release instants, measured from the start of the control cycle.** The first 10 ms task in the configured release order is released at 0 ms, the second at 3 ms and the third at 6 ms; T_DIAG is released at 9 ms of every tenth control cycle. The defaults of CON-SUP-103 hold with these instants: each 10 ms task may execute for its 3 ms before the next is released. The start limit is measured from the release instant of the task itself. A task that has been released waits while an earlier 10 ms task still runs; the resulting late start is a fault of the waiting task when its start limit expires, in addition to the overrun of the running one. |

**Thirty-first round.**

| ID | Decision |
|---|---|
| CON-SUP-182 | In normal operation each release instant of CON-SUP-181 is at most 100 µs early and at most 500 µs late, measured from the start of its control cycle; the start of a control cycle is at most 500 µs from 10 ms after the previous one. While a fault or a service request is handled these tolerances do not apply. Start and execution limits are measured from the actual release and the actual start. The limits of CON-SUP-103 and the end-of-cycle flow check of CON-SUP-104 apply independently: a 10 ms task that is within its start and execution limits but has not completed at the end of its control cycle is a flow fault. |
| CON-SUP-183 | **Workload of the application (assumption for budgets, not a requirement on the supervisor).** In normal operation each 10 ms task needs at most 1 ms of processor time per cycle and T_DIAG at most 5 ms per 100 ms. The limits of CON-SUP-103 stay as they are. |

**Thirty-second round.**

| ID | Decision |
|---|---|
| CON-SUP-184 | **Integrity check that cannot be completed.** An integrity check whose memory cannot be read inside its stated range, or whose CRC computation cannot be carried out, counts as a failed check: code 5 or 6 at start-up, code 7 at run time, with the reaction of that code. The instant the fault becomes detectable (CON-SUP-105) is when the read or the computation is refused. The CRC unit is used by the supervisor only, and its uses never overlap. |

**Thirty-third round.**

| ID | Decision |
|---|---|
| CON-SUP-185 | **Replaces the last sentence of CON-SUP-184.** From the instant the boot code starts the supervisor (CON-SUP-178) only the supervisor uses the CRC unit, and its uses never overlap; that the application tasks and test software leave the unit alone is an assumption on the integrator. What the boot code does with the unit before that instant is outside this product; the supervisor sets the unit up itself before its first use. |

**Thirty-fourth round.**

| ID | Decision |
|---|---|
| CON-SUP-186 | **Limits CON-SUP-170.** One update of the retained data has to record at most 16 pending faults. The 0.5 ms of processor time and the 1 ms and 2 ms of CON-SUP-170 hold for up to 16 and are verified with 16. With four tasks, at most one fault of each of the codes 1, 2 and 3 per task, one flow fault and one code 7 fault in a control cycle, more cannot be pending at once; what happens with more is not specified. |
| CON-SUP-187 | **Content of an answer, relaxes the exact instant of reception.** The fault history of a `GET FAULTS` answer, and the state and fault count of a `GET STATUS` answer, are those held at one instant not more than 1 ms before and not more than 1 ms after the request's line feed is received. A fault recorded, or a state entered, inside that interval may be in the answer or not; both are accepted. The content is never a mixture of two instants. |

**Thirty-fifth round.** Answers the design stage (OP-SWU-008): the boundary between the supervisor and what is not part of it.

| ID | Decision |
|---|---|
| CON-SUP-188 | **Boundary of the product, extends CON-SUP-178.** The boot code starts the supervisor by calling its one start entry function in privileged thread mode, in the secure state; it has enabled the clocks of the peripherals of CON-SUP-003 and routed the two USART1 signals to their pins. Everything else is set up by the supervisor, through the secure addresses of the peripherals (RM0486), the modes of PA0, PA1 and PA2 and the interrupt priorities included. The drivers are part of the product. The integrator's vector table calls these handlers, which the supervisor defines as far as it needs them: `TIM2_IRQHandler`, `USART1_IRQHandler`, `SysTick_Handler`, `PendSV_Handler`, `SVC_Handler`, and, for the interrupts 117 and 118, which only the supervisor's software pends, `SPARE0_IRQHandler` and `SPARE1_IRQHandler`. The integrator's linker script provides the symbols of CON-SUP-107, 124, 142 and 180 and a section `.noinit`, which start-up code leaves as it is, for the retained data. |

**Thirty-sixth round.** Answers the design stage (OP-SWU-014, OP-SWU-017, OP-SWU-020).

| ID | Decision |
|---|---|
| CON-SUP-189 | **Processor core facts, completes CON-SUP-188 (the interrupt priorities are set in the core registers below, not in a register of RM0486).** Cortex-M55, Armv8.1-M Mainline. Exception numbers: SVCall 11, PendSV 14, SysTick 15; interrupt n (RM0486 section 24.1.2) is exception 16 + n. Each interrupt has one 8-bit priority field of which the upper 4 bits are implemented; a lower value is a higher priority. Registers, 32-bit unless stated: interrupt set-enable from 0xE000E100, set-pending from 0xE000E200, clear-pending from 0xE000E280 (one bit per interrupt, 32 per word); priority from 0xE000E400 (one byte per interrupt); interrupt control and state 0xE000ED04 (bit 28 sets, bit 27 clears PendSV pending); reset control 0xE000ED0C (key 0x05FA in bits 31:16, bits 10:8 priority grouping, bit 2 requests the system reset); SVCall priority in bits 31:24 of 0xE000ED1C; PendSV priority in bits 23:16 and SysTick priority in bits 31:24 of 0xE000ED20. When the boot code starts the supervisor, every interrupt is disabled and not pending, the priority grouping, PRIMASK, FAULTMASK and BASEPRI are 0, and the main stack is in use. The order of the priorities is a design matter within the requirements. |
| CON-SUP-190 | **Dispatch is supervisor code, clarifies CON-SUP-179.** The supervisor itself makes a released task run and preempts T_DIAG; the application supplies nothing for it but the table of CON-SUP-180. Interrupts 117 and 118 (CON-SUP-188) and PendSV may be used for it; which context runs what is a design matter. |
| CON-SUP-191 | **Deviation from CON-SUP-004, relaxes it.** The compiler's `__asm__` form is permitted for single core instructions that C11 cannot express (special register access, barriers, wait for interrupt, exception return), only in target-only code under `#if defined(__arm__)` of the driver that gives access to the core. Everything else stays C11. |
| CON-SUP-192 | **Independent watchdog, accepted limits; relaxes the exact 100 ms of CON-SUP-166 and of the timeout setting.** With its 32 kHz clock taken as exact, the reset comes 100 ms after the last service, accepted from 99.5 ms to 100.5 ms. Where a service interval must be shorter than the 100 ms timeout, it shall be shorter than 99.5 ms. The tolerance of the 32 kHz oscillator is an assumption on the integrator and is not part of the verification. Neither watchdog is running when the boot code starts the supervisor. |

**Thirty-seventh round.** Answers the design stage (OP-SWU-024) and the deferred OP-SWC-035.

| ID | Decision |
|---|---|
| CON-SUP-193 | **Retained data in `.noinit`, completes CON-SUP-188.** The integrator's linker script reserves in the section `.noinit` 4096 bytes for the supervisor, aligned to 8 bytes, between the symbols `__noinit_start` and `__noinit_end`. The supervisor reaches its retained data through these symbols, as it reaches the configuration data through `__cfg_start`; no compiler extension is needed. When the boot code starts the supervisor this memory is clocked, readable and writable. |

**Thirty-eighth round.** Answers the software architecture (OP-SWC-038, OP-SWC-040; OP-SWC-039 follows from CON-SUP-195).

| ID | Decision |
|---|---|
| CON-SUP-194 | **Where `.noinit` lies, completes CON-SUP-193.** The integrator maps the 4096 bytes to AXISRAM3. Nothing but the supervisor uses them, and nobody erases them after the first start. |
| CON-SUP-195 | **Assumption on the hardware, accepted for this product without evidence.** When a reset other than power-on interrupts the supervisor, (1) an aligned 32-bit store to the retained memory that was in progress leaves the old word, the new word or a bitwise mixture of the two in that word and changes no other word; (2) every store completed before a data synchronisation barrier that has completed is kept; (3) of the stores issued after the last completed barrier, each has either been made, been interrupted as in (1) or not been made. CON-SUP-164 is met and verified under this assumption. Confirming it on the device is a task of the integrator and not part of the verification of this product; it is recorded as an unconfirmed assumption. |

**Thirty-ninth round.** Answers the system requirements (OP-SYS-023) and the software architecture (OP-SWC-041).

| ID | Decision |
|---|---|
| CON-SUP-196 | Withdrawn, replaced by CON-SUP-198. |
| CON-SUP-197 | Withdrawn, replaced by CON-SUP-198. |

**Fortieth round.** Answers the system requirements (OP-SYS-023, OP-SYS-024) and the software architecture (OP-SWC-041) with one rule; CON-SUP-196 and CON-SUP-197 are withdrawn.

| ID | Decision |
|---|---|
| CON-SUP-198 | **The fault-free operating time is not retained. Replaces the under-count per reset of CON-SUP-136.** The fault-free operating time (CON-SUP-135) is zero at every start-up, whatever the reset and the retained data, and becomes zero again whenever the supervisor recognises a fault. So 60 s of fault-free operation are 60 s in `OPERATIONAL` since the latest start-up and the latest recognised fault, whichever is later. The under-count of at most 100 µs per update, the rule that it never over-counts, and CON-SUP-171 stay as they are, with no extension for resets. A reset makes the detection counts return to zero later, never earlier. |

**Forty-first round.** Answers unit verification (OP-UTC-002).

| ID | Decision |
|---|---|
| CON-SUP-199 | Test builds define the macro `HI_TEST_BUILD`; product builds do not. The unit, integration, qualification and system tests run on test builds, so the fault-injection hooks of CON-SUP-116 are present there. A product build contains neither a hook nor a call to one. |

**Forty-second round.** Answers the software design (OP-SWU-030) and software integration (OP-ITC-002) with an observation on the simulator.

| ID | Decision |
|---|---|
| CON-SUP-200 | The cause of the missing code 2 in ITC-SIM-002 was observed and is the simulator platform, not a unit. Observed: the deadline check ran 44 times and then never again, with TIMx_CNT far past TIMx_CCR2, CC2IE set and CC2IF clear; a program without product code shows the same loss after any write to TIMx_DIER, whatever its value. The platform's timer model was replaced and has a self-test for this (`sim/selftest/test_rearm.c`). On the corrected platform ITC-SIM-001 to ITC-SIM-004 pass with the product and the tests unchanged. No unit changes because of this point, and the expected result of ITC-SIM-002 stays. |

**Forty-third round.** Answers the software requirements (OP-SWR-036, OP-SWR-037), raised by software qualification (OP-QTC-001).

| ID | Decision |
|---|---|
| CON-SUP-201 | **Alive window. Says what the periods of CON-SUP-102 and the alive window of CON-SUP-105 are; relaxes a reading that counts from the last completion.** The periods of a task for alive supervision are fixed to the control cycles: one control cycle for T_IN, T_CTRL and T_OUT, ten control cycles for T_DIAG. The first period of every task begins with the first control cycle, which is the first one after the start-up integrity checks have passed; alive supervision starts with it. At the end of each period the supervisor judges, once, whether the task completed an execution in it. An alive fault is detected at the end of the second of two consecutive periods without a completion, and the fault becomes detectable (CON-SUP-105) at that end. A completion counts for the period in which the supervisor processes it; one that comes between the end of a period and the judgement of that period may count for either, and both are accepted. The judgement belongs to the supervision at the end of the control cycle; it has no time limit of its own besides the reaction time of CON-SUP-105. So nearly three periods may pass between two completions without an alive fault, and this is accepted. The end of a period can be observed from outside only through the cycle of the tasks. |

**Forty-fourth round.** Answers the software architecture (OP-SWC-044).

| ID | Decision |
|---|---|
| CON-SUP-202 | **Assumption on the hardware, accepted for this product without evidence.** The TIM2 interrupt request is level-sensitive: it is raised as long as a TIM2 status flag is set whose interrupt enable is set. When the request is still raised at the return of `TIM2_IRQHandler`, because a flag was left set or became set during the run, the interrupt becomes pending again and the handler is entered again without any further event. A request that is no longer raised at the return does not enter it again, except that a request raised once may still give one entry with no flag set, which the handler tolerates. The delay of the further entry is that of an exception entry; its hardware time is not known and is not part of the verification. Confirming this on the device is a task of the integrator and not part of the verification of this product; it is recorded as an unconfirmed assumption. The simulator model behaves so (`sim/selftest/test_level.c`), which is no evidence for the device. |

**Forty-fifth round.** Answers the software requirements (OP-SWR-039) and the architecture's question behind it (OP-SWC-046).

| ID | Decision |
|---|---|
| CON-SUP-203 | **Assumption on the hardware, accepted for this product without evidence. Replaces the sentence of CON-SUP-202 on the delay of a further entry.** Every entry into an exception handler of the supervisor, and every return from one, takes at most 1 µs of hardware time (200 core cycles at 200 MHz), whether the exception is taken from thread mode, preempts another handler or follows one directly: this includes the stacking and unstacking of registers and the fetch of the vector. Every time limit of this product includes this time: an analysis adds 1 µs for each entry and each return on the path it judges. The simulator counts no time for it, so a value measured there is short of it; a time judged on the simulator adds 1 µs for each entry and return in what it measured, or states that it does not. Confirming this bound on the device is a task of the integrator and not part of the verification of this product; it is recorded as an unconfirmed assumption. |

**Forty-sixth round.** Answers the system architecture (OP-SYE-011).

| ID | Decision |
|---|---|
| CON-SUP-204 | **Origin of the report time; relaxes "since the latest reset" of CON-SUP-126, CON-SUP-131 and CON-SUP-141.** `<ms since start>` counts from the instant the boot code calls the supervisor's start entry function (CON-SUP-188) after the latest reset of any kind, not from the reset itself. The time the boot code takes before that call is outside this product and is not counted, so the value is short of the time since the reset by that time; the integrator states it. Every other rule on the value stays: milliseconds, unsigned 32 bits, wrapping to 0 after 4294967295, taken at detection (code 8: when start-up classified the reset cause). |

**Forty-seventh round.** Answers the system architecture (OP-SYE-012).

| ID | Decision |
|---|---|
| CON-SUP-205 | **Tolerance of the report time; completes CON-SUP-204 and relaxes it.** The count of `<ms since start>` may begin up to 100 µs after the boot code's call of the start entry function. A reported value is correct when it equals the whole milliseconds elapsed from the call to the detection, or is 1 ms less than that; both are accepted. A value greater than the whole milliseconds elapsed from the call is never correct. Everything else in CON-SUP-204 stays. |

**Forty-eighth round.** Answers the software architecture (OP-SWC-059): an update of the retained data that cannot be completed.

| ID | Decision |
|---|---|
| CON-SUP-206 | **Retained-data update that cannot be completed; relaxes CON-SUP-170 and CON-SUP-186 for that case.** An update of the retained data cannot be completed when its CRC computation cannot be carried out, or when the retained memory cannot be written or read back inside its stated range. Such an update counts as a code 7 fault with entity `CODE`, at run time and at start-up alike, with the reaction of code 7: safe state, the fault report line within 10 ms, and watchdog servicing stopped (CON-SUP-121). The instant the fault becomes detectable (CON-SUP-105) is when the computation, the write or the read is refused. The update is not retried and no later update is attempted until the next reset. The faults that update was to record, and this code 7 fault itself, are not recorded: the 1 ms and 2 ms of CON-SUP-170 do not apply to them, and after the next reset the retained data is that of the last completed update (CON-SUP-164); a report of them on the diagnostic line before that reset is required as for any fault, their absence from the fault history after it is accepted. Everything else in CON-SUP-170 and CON-SUP-186 stays. |

**Forty-ninth round.** Answers the software architecture (OP-SWC-061): faults detected after an update that could not be completed.

| ID | Decision |
|---|---|
| CON-SUP-207 | **Completes CON-SUP-206.** A fault detected after the instant an update of the retained data could not be completed and before the next reset is treated like the faults that update was to record: it is not recorded, the 1 ms and 2 ms of CON-SUP-170 do not apply to it, and its absence from the fault history after the next reset is accepted. Its report on the diagnostic line follows the same rules as the report of any other fault detected in that interval: the fault report line within 10 ms of its detection, as long as the reset has not occurred. Everything else in CON-SUP-206 stays. |

**Fiftieth round.** Answers the system requirements (OP-SYS-025, OP-SYE-014): what holds after the reset that follows an update that could not be completed.

| ID | Decision |
|---|---|
| CON-SUP-208 | **Replaces the words "after the next reset the retained data is that of the last completed update (CON-SUP-164)" of CON-SUP-206.** After the next reset other than power-on, start-up treats the retained data exactly as after any other reset (CON-SUP-164), whether the update that could not be completed was made at run time or at start-up, including the start-up write made because no intact retained data was found. When start-up finds intact retained data, it uses it. When it finds none, the system starts with the safe-state latch set and with empty fault counts and fault history. A check of the retained data whose read or CRC computation is refused counts as finding no intact retained data, even if the stored data may still be intact. Each of these outcomes is accepted, and in each the faults that were not recorded (CON-SUP-206, CON-SUP-207) may be absent. Everything else in CON-SUP-164, CON-SUP-206 and CON-SUP-207 stays. |

**Fifty-first round.** Answers the system architecture (OP-SYE-013): what a refused access of the retained memory is, and how tests make it happen.

| ID | Decision |
|---|---|
| CON-SUP-209 | **Narrows CON-SUP-206 and CON-SUP-208.** The words "or when the retained memory cannot be written or read back inside its stated range" of CON-SUP-206 are replaced by "or when the data read back after the write differs from the data written"; the supervisor finds this by comparing the two. In CON-SUP-208, a check of the retained data counts as finding no intact retained data only when its CRC computation cannot be carried out, not because of a refused read. No other refused access of the retained memory is detected by the supervisor. That the retained memory never ends a write or a read in a processor fault is an assumption on the integrator, like that of CON-SUP-185; what happens if it does is not specified. **Test means:** integration and qualification tests may make a CRC computation impossible, or a read-back differ, either with a test build in which the result of the CRC driver or of the read-back is replaced, or with the simulator's verification equipment. Such evidence shows the supervisor's reaction to the failure only, not the device's behaviour, and the test report says so. Everything else in CON-SUP-206 and CON-SUP-208 stays. |

**Fifty-second round.** Answers the system architecture (OP-SYE-015, OP-SYE-016): whether the scheduler may wait for an interrupt when nothing is ready, and what the simulator's window watchdog reproduces.

| ID | Decision |
|---|---|
| CON-SUP-210 | **Clarifies CON-SUP-175 and SYS-SUP-186; relaxes the reading that forbids an idle wait.** The "low-power mode" that CON-SUP-175 and SYS-SUP-186 exclude is a power state of the product: the Stop and Standby modes of the device, and any state in which a clock, a peripheral, an output or a watchdog is reduced, reconfigured or stopped. The device documentation also lists CPU Sleep among its low-power modes; for this product, waiting in CPU Sleep with the wait-for-interrupt instruction is not a low-power mode and is permitted, on all of these terms: (1) only in OPERATIONAL, from the end of the start-up checks until the state is left by a fault reaction or a reset, and only while no supervisor step and no application task is ready; in no other state does the software wait this way; (2) only the core clock stops; the software changes no clock, peripheral, output or watchdog setting to wait, and the deeper modes stay forbidden; (3) both watchdogs keep counting during the wait; (4) the interrupt that ends the wait (at the latest the TIM2 cycle-boundary interrupt) is enabled before the wait, so every wait ends at or before the next cycle boundary and the timing limits of every cycle, the watchdog service window included, stay as they are, with no added tolerance; (5) the instructions that check for ready work and enter the wait are supervisor execution time; the time the core is stopped is nobody's execution time and is not counted in the 10 % limit of CON-SUP-168 over any 1 s window. On the simulator the stopped core executes no instructions, so under CON-SUP-167 the stopped time adds no execution time. |
| CON-SUP-211 | **Completes CON-SUP-166 (verification environment, fact; relaxes nothing).** The window watchdog model (`sim/HiStm32n6Watchdogs.cs`, clock 50 MHz) decrements its 7-bit counter once per 4096 x 2^WDGTB input clocks: with WDGTB = 2 one decrement is 327.68 us (the model's timer runs at 12 207 Hz, an error below 0.001 %). Its prescaler runs freely from the last write of the configuration register: a refresh does not restart it, so the first decrement after an enable or a refresh comes anywhere from just after the write to one full decrement later, depending on the phase; a write of the configuration register restarts the prescaler, which a test may use to fix the phase. A refresh while the counter is above the window value, a write that clears bit 6, and the counter reaching 0x3F each reset the device and set the window watchdog flag in RCC_RSR; the observer records each reset's cause and its time in microseconds of virtual time. The 10.49 ms of CON-SUP-166 is the platform self-test SIM-WWDG-002 with WDGTB = 1, window 0x7F and counter 0x7F: 64 decrements of 163.84 us = 10.486 ms. The allocated setting of SYE-SUP-003 can therefore be configured, read back from the registers and timed at both endpoints on this platform, with a trace uncertainty of 1 us plus the instruction-time assumption of CON-SUP-167. |

**Fifty-third round.** Answers the system requirements (OP-SYS-026, OP-SYS-027, OP-SYS-028): when the window watchdog is written, what the supervisor does after start-up with the safe-state latch set, and who keeps the clocks running during the idle wait.

| ID | Decision |
|---|---|
| CON-SUP-212 | **Watchdog service instants (completes CON-SUP-106; narrows the exemption of CON-SUP-182; relaxes nothing).** The reference for end-of-cycle supervision and watchdog service is the TIM2 boundary that ends one control cycle and starts the next. (1) From the enable of the window watchdog until a fault is detected or a reset occurs, consecutive boundaries are 9.5 ms to 10.5 ms apart, inclusive. This holds in every cycle of that span, also while a service request is handled and across the start and the end of its handling: the exemption of CON-SUP-182 for service requests covers the release instants of the tasks only, not the spacing of the boundaries. (2) The enable and every refresh of the window watchdog are completed 0 ms to 0.9 ms after their boundary, inclusive, after the end-of-cycle supervision of that cycle, whatever runs at the time (T_DIAG, service-request handling, the run-time code check, the clearing of detection counts). (3) The interval from the enable to the first refresh, and between consecutive accepted refreshes, is therefore 8.6 ms to 11.4 ms. The window watchdog setting shall accept every refresh 8.6 ms to 11.4 ms after the enable or the previous accepted refresh at every phase of its prescaler, and keep the reset limits of CON-SUP-106 (a refresh earlier than 6 ms or later than 12 ms causes a reset). (4) While a fault is handled, servicing stops (CON-SUP-121) and these bounds do not apply. |
| CON-SUP-213 | **Operation after start-up with the safe-state latch set (state `LATCHED`).** When the start-up checks pass with the latch set (CON-SUP-117, or SYS-SUP-101), the supervisor stays in `LATCHED` from that instant until the next reset: (1) it releases no supervised task (SYS-SUP-071), and alive, timing and program flow supervision do not run, because there is no released task to judge; the absence of task executions is not a fault; (2) the control outputs stay off and the status signal low; the fault report of the start-up, the status reporting and the service tool stay available on the diagnostic line; (3) the window watchdog is not enabled; (4) the control cycle keeps running from TIM2, and the independent watchdog is serviced once per control cycle while no fault has been detected since the start-up, so a supervisor that stops running still ends in an independent watchdog reset (purpose of STK-SUP-005; with no task released, no supervised task is unhealthy); (5) the run-time code check (CON-SUP-108) continues; a fault it detects is handled as in `SAFE`: report, servicing stops (CON-SUP-121), no reset is requested, and the independent watchdog resets the device, after which start-up runs again with the latch set. No other reset is intended in `LATCHED`. This reads STK-SUP-005 as satisfied while no task is released and drops alive supervision in this state; it is counted as a relaxing decision. |
| CON-SUP-214 | **Clock paths during the idle wait (integrator obligation; fifth item the integrator confirms).** The boot code and the integrator's code are responsible for the clock configuration (CON-SUP-178). While the supervisor is in `OPERATIONAL`, they leave every peripheral clock that runs in Run mode enabled in CPU Sleep (TIM2, USART1, both watchdogs, GPIOA, CRC and the retained memory), and make no change to the clock configuration after the supervisor has started. The supervisor itself changes no clock setting (CON-SUP-210) and does not check this at run time. The simulator has no clock tree (CON-SUP-166), so for the integrated controller SYS-SUP-210 is verified by the integrator on the target; the review package lists it with the hardware assumptions (CON-SUP-195, 202, 203, 209). The supervisor's own part (no clock setting changed to wait) is verified by test and inspection of its code. |

**Fifty-fourth round.** Answers the system requirements (OP-SYS-029): which detection count a failed count-clearing update uses.

| ID | Decision |
|---|---|
| CON-SUP-215 | **A count-clearing update that cannot be completed clears nothing (completes CON-SUP-140 and CON-SUP-206; relaxes nothing).** When the update that returns detection counts to zero after 60 s of fault-free operation (CON-SUP-140) cannot be completed, by a CRC computation that cannot be carried out or a read-back that differs (CON-SUP-209), the counts stay as they were before that update, in the supervisor's working data as well as for the decision on the latch. The code 7 fault of that failure is counted against the code 7 count held before the update: with two earlier code 7 detections it is the third detection, so the safe state latches (CON-SUP-117) and no software reset is requested, and the watchdogs reset the device (CON-SUP-121). As CON-SUP-206 and CON-SUP-208 say, that latch and that detection are not recorded, and after the reset the retained data found intact is used (CON-SUP-164). The same rule holds for both kinds of failure and for every code whose count the update was to clear. Taking the count before the update is the stricter of the two choices. |

**Fifty-fifth round.** Answers the system architecture (OP-SYE-017): who commands the control outputs on, and when.

| ID | Decision |
|---|---|
| CON-SUP-216 | **Output requests from the application (completes CON-SUP-109 and SYS-SUP-150; relaxes nothing).** The application decides the levels of the two control outputs; the supervisor owns the pins and applies the application's requests. (1) The supervisor provides one output request call that takes the output (PA0 or PA1) and the requested level (on or off) and returns whether the request was applied. The application's tasks may call it; in this product T_OUT makes the requests. (2) A request for off is always applied. (3) A request for on is applied only while the status is `OPERATIONAL` (CON-SUP-130): after the start-up checks have passed, with the safe-state latch clear and no fault detected since the last reset. In `STARTUP`, `SAFE` and `LATCHED` it is not applied, the output stays low, and the call returns "not applied"; a request not applied is not a fault and is not reported. (4) An applied request has set the pin level before the call returns. (5) From the instant a fault is detected, the safe output condition (SYS-SUP-024) overrides every earlier request, both outputs stay low until the next reset, and later on requests are not applied. (6) The status signal PA2 is driven by the supervisor alone; the application cannot request it. (7) The time spent in the call is supervisor execution time (CON-SUP-168). |

**Fifty-sixth round.** Answers the system architecture (OP-SYE-019): how many output requests the application makes.

| ID | Decision |
|---|---|
| CON-SUP-217 | **Output request workload (assumption for budgets like CON-SUP-183, not a requirement on the supervisor; relaxes nothing).** In normal operation the application makes at most 4 output request calls (CON-SUP-216) per control cycle in total, from all its tasks: in this product T_OUT requests each of the two outputs at most twice. The allocation of 30 calls per control cycle (DEC-SYE-016) covers it. The supervisor does not count or limit the calls: every call is handled by CON-SUP-216 (an off request is always applied), whatever their number. The processor-time results hold under this workload assumption, as under CON-SUP-183. |

**Fifty-seventh round.** Answers the system architecture (OP-SYE-021): where the checked memory lies in production, how a refused check read shows, and how the supervisor recovers from it.

| ID | Decision |
|---|---|
| CON-SUP-218 | **Refused check reads on the target (completes CON-SUP-184, CON-SUP-188 and SYS-SUP-161 to 164; relaxes SYS-SUP-164 by the entry time below).** (1) **Mapping.** The application image with the task table, the configuration block and both reference words lie in memory that ordinary loads read from privileged thread mode in the secure state, at the addresses of the linker symbols (CON-SUP-107, 124, 142, 180). Which memory that is, and that the boot code has made it readable before it calls the start entry function and leaves it so, is the integrator's (sixth item the integrator confirms, below). The supervisor's own code, stack, data and retained data are not in memory that can refuse a read; this too is the integrator's. (2) **Indication.** A refused check read on the target is a load that ends in a precise data bus fault. The supervisor enables the BusFault exception (system handler control and state 0xE000ED24, bit 17) and gives it a priority higher than every interrupt it uses (system handler priority 0xE000ED18, bits 15:8). It defines `BusFault_Handler` and `HardFault_Handler`, which the integrator's vector table calls (exceptions 5 and 3; extends the handler list of CON-SUP-188). Fault status: 0xE000ED28, bit 9 precise data bus error, bit 15 fault address valid (cleared by writing 1); fault address 0xE000ED38. (3) **Correlation.** Before each check read the supervisor marks the read in progress with the operation and its range, and clears the mark when the read returns. A precise data bus fault with a valid fault address inside the marked range while the mark is set is a refusal of that read; nothing else is. (4) **Instant.** The handler reads the TIM2 count as its first action; that count is the refusal instant of SYS-SUP-164 and CON-SUP-184. It is taken at most 2 µs after the refused load (exception entry and the first instructions); this delay is the relaxation. (5) **Recovery in the same call.** For a refusal the handler clears the fault status, sets the return address in the stacked frame to the read's refusal exit and returns; the read call then returns refusal status, no valid data and the captured count, as SYE-SUP-068 requires. Handler and exit take at most 5 µs, counted in the allocation of the step that made the read; all existing reaction limits stay. (6) **Any other processor fault** (a bus fault outside a marked read, a fault during stacking, a HardFault): the handler drives PA0, PA1 and PA2 low and stops watchdog service; the watchdog reset follows (CON-SUP-121). No report is sent and nothing is recorded. (7) **Verification.** The simulator cannot refuse a permitted read: the software reaction is verified there by the test-build refusal of SYE-SUP-073. The production path (2) to (6) is verified by test of the handler logic with a simulated stacked frame and fault status where the simulator allows, by inspection of the code, and on the target by the integrator: this is the sixth item the integrator confirms, with the clock paths of CON-SUP-214 and the hardware assumptions (CON-SUP-195, 202, 203, 209). It is counted as a relaxing decision. |

**Fifty-eighth round.** Answers the governance of the system requirements (OP-GOV-001): a processor fault before the independent watchdog is counting.

| ID | Decision |
|---|---|
| CON-SUP-219 | **Other processor faults before the independent watchdog counts (completes CON-SUP-218 (6) and CON-SUP-192; relaxes nothing).** The fallback of CON-SUP-218 (6) covers every processor fault that is not a refused check read, from the instant the boot code calls the start entry function, including the interval before the independent watchdog is counting. In that interval the handler drives PA0, PA1 and PA2 low and then starts the independent watchdog itself, with the prescaler and reload it has at that instant (its reset values if the supervisor has not yet set them), and services neither watchdog afterwards. The watchdog reset then follows within the timeout of those settings, and the next start-up classifies it as a watchdog reset (CON-SUP-121). Once the independent watchdog is counting, the handler does not start or set it again. The handler sends no report and records nothing, as CON-SUP-218 (6) says. Until the reset the outputs stay low; the outputs are low in `STARTUP` anyway (SYS-SUP-024), so no output is ever on in that interval. Verification as CON-SUP-218 (7): test of the handler's choice where the simulator allows, inspection of the code, and the integrator on the target. |

**Fifty-ninth round.** Answers the system architecture (OP-SYE-022): the reset cause when the independent watchdog flag is set together with a lockup, low-power or brownout flag.

| ID | Decision |
|---|---|
| CON-SUP-220 | **Independent watchdog flag with other flags: fixed precedence (completes CON-SUP-111 and SYS-SUP-036; relaxes "latest cause" for these combinations).** No evidence available to start-up tells which reset came last when the flags accumulate; none is to be added. When the independent watchdog reset flag is set at start-up together with the lockup, the low-power or the brownout reset flag, in any combination, the cause is independent watchdog: the start-up message says so, the code 8 report with entity IWDG is made (SYS-SUP-034), it counts as a detection of code 8 toward the latch rule (SYS-SUP-035), and the retained data takes the path of every cause that is not power-on (its own CRC decides whether it is used). Reason: of the two possible errors this is the conservative one. It may report and count an independent watchdog reset that was not the latest reset, which can only bring the safe-state latch earlier; it never hides an independent watchdog reset that was the latest. The rules of the architecture for every other combination stay. Because the reported cause can then differ from the latest reset, this is counted as a relaxing decision. |

**Sixtieth round.** Answers the system architecture (OP-SYE-023, carrying OP-SYS-031): what "inputs" in CON-SUP-132 means.

| ID | Decision |
|---|---|
| CON-SUP-221 | **"Inputs" in CON-SUP-132 means not driven (clarifies CON-SUP-132; relaxes nothing).** "The microcontroller pins are inputs in that interval" means that the microcontroller does not drive PA0, PA1 or PA2: their output drivers are off and the pins are high impedance, so only the external pull-downs set the level. The reset state of the selected microcontroller, analog mode with the internal pulls disabled (RM0486), is such a state and is what CON-SUP-132 intends; a digital input mode is not required. An internal pull-up in that interval would not meet CON-SUP-132. Nothing else in CON-SUP-132 changes: software configures the three pins as outputs driven low before any other start-up step. |

**Sixty-first round.** Answers the system architecture (OP-SYE-024): whether the checked memory must be readable from interrupt handlers.

| ID | Decision |
|---|---|
| CON-SUP-222 | **Checked memory readable in Handler mode too (completes CON-SUP-218 (1); relaxes nothing).** Yes. The memory of CON-SUP-218 (1), the application image with the task table, the configuration block and both reference words, is readable by ordinary loads in the secure state in privileged Thread mode and in Handler mode, from any of the supervisor's handlers of CON-SUP-188 and CON-SUP-218 (`SPARE0_IRQHandler` and `SPARE1_IRQHandler` included), from the instant the boot code calls the start entry function until the next reset. Providing that access at the linker addresses is the integrator's, and it is part of the sixth item the integrator confirms (CON-SUP-218 (7)). Which context makes the run-time check reads stays a design matter. |

**Sixty-second round.** Answers the system architecture (OP-SYE-025): the reaction when the supervisor's read routine rejects a request outside the permitted range before any load.

| ID | Decision |
|---|---|
| CON-SUP-223 | **A rejected check read is a failed check (completes CON-SUP-184 and CON-SUP-218; relaxes nothing).** When the read routine of the integrity checks rejects a request outside the permitted range of CON-SUP-146 or the reference word, before issuing any load, the check that made the request has failed, as a check that cannot be completed (CON-SUP-184) does: at start-up code 5 (CODE) for the program code check and code 6 (CONFIG) for the configuration check, including a rejection during configuration validation; at run time code 7 (CODE). The reaction is that of the code. The instant the fault becomes detectable (CON-SUP-105) is the instant the routine rejects the request; it takes the TIM2 count at that instant, as for a refused load (CON-SUP-218 (4)), and the report time is taken from it like every other report time. The rejection returns no data and no part of the check is completed after it. An invalid setting in a configuration block that was read completely stays code 9 (CONFIG). |

**Sixty-third round.** Answers the software architecture (OP-SWC-066, carrying OP-SWU-058): whether the fault entries and the checked load of CON-SUP-218 may be written in assembly.

| ID | Decision |
|---|---|
| CON-SUP-224 | **Short assembly veneers for the fault entries and the checked load (extends the deviation CON-SUP-191; relaxes CON-SUP-004 further).** In addition to the single instructions of CON-SUP-191, target-only assembly is permitted for exactly these parts of the driver that gives access to the core, and nothing else: (1) the entries `BusFault_Handler` and `HardFault_Handler`, which, before any compiler prologue, read the TIM2 count, select the stacked frame from the exception return value (main or process stack), and pass the frame address, the count and the exception return value to the C handler; (2) the return path that restores the exception return value and returns from the exception; (3) the checked load, one load instruction at a fixed address, and its refusal continuation at a fixed address, which the handler of CON-SUP-218 (5) uses as the refusal exit. Each veneer has at most 16 instructions; all of them are in one target-only assembly source of that driver, built only for the target, with every decision (correlation, refusal or fallback of CON-SUP-218 (3) to (6) and CON-SUP-219) taken in C11. Host builds and unit tests use a C stand-in for the veneers. The veneers are verified by inspection of the code and, where the simulator allows, by test on it; on the target they belong to the sixth item the integrator confirms (CON-SUP-218 (7)). It is counted as a relaxing decision. |

**Sixty-fourth round.** Answers the software design (OP-SWU-056, 059, 061, 062, 064): processor core facts the design needs for the idle wait, the interrupt target state, the fault entries and the mode check, and the slowest independent watchdog clock for bounding waits.

| ID | Decision |
|---|---|
| CON-SUP-225 | **More processor core facts (completes CON-SUP-189, CON-SUP-218 and CON-SUP-224; relaxes nothing).** Armv8-M architecture facts for the Cortex-M55 with the security extension, given here as controlled input as CON-SUP-189 was; addresses are those of the secure view. (1) **System control register** 0xE000ED10, 32-bit: bit 1 SLEEPONEXIT (1 = sleep on return from Handler to Thread mode), bit 2 SLEEPDEEP (1 = the wait for interrupt enters deep sleep), bit 3 SLEEPDEEPS (secure only: 1 = SLEEPDEEP is not writable from the non-secure state), bit 4 SEVONPEND; the other bits are reserved and are written back as read. (2) **Interrupt target state** registers from 0xE000E380, one 32-bit word per 32 interrupts, one bit per interrupt: 0 = the interrupt targets the secure state, 1 = the non-secure state; readable and writable only from the secure state; reset value 0. Interrupt 117 is bit 21 of the word at 0xE000E38C; a read-modify-write of that one bit leaves the other routes as they are. (3) **Interrupt program status**: `MRS` of IPSR is permitted in privileged code in either mode and either security state; bits 8:0 hold the current exception number, 0 in Thread mode, nonzero in Handler mode (117 + 16 = 133 for interrupt 117). (4) **Exception return value** (EXC_RETURN, in LR at handler entry): bits 31:24 are 0xFF; bit 0 ES (1 = the exception was taken to the secure state); bit 2 SPSEL (1 = the frame is on the process stack, 0 = on the main stack); bit 3 Mode (1 = return to Thread mode, 0 = to Handler mode); bit 4 FType (1 = standard frame, 0 = frame extended with floating-point state); bit 5 DCRS (1 = default stacking, no additional state context); bit 6 S (1 = the frame is on a secure stack); bits 1 and 7 to 23 are as set by the processor and are not changed. (5) **Stacked frame**: from the frame start, the words R0, R1, R2, R3, R12, LR, return address (offset 0x18) and xPSR (offset 0x1C). An extended frame adds floating-point state above these eight words; the return address stays at offset 0x18. When DCRS is 0, an additional state context of 10 words lies below the frame start, which is then the stack pointer plus 0x28. Bit 9 of the stacked xPSR set means one padding word above the frame for 8-byte alignment. A stacked return address is written with bit 0 clear. (6) **Bus fault status** (bits 15:8 of 0xE000ED28, each cleared by writing 1): bit 8 instruction bus error, bit 9 precise data bus error, bit 10 imprecise data bus error, bit 11 unstacking error, bit 12 stacking error, bit 13 lazy floating-point stacking error, bit 15 fault address valid. **Hard fault status** 0xE000ED2C (cleared by writing 1): bit 1 vector table read fault, bit 30 forced (a configurable fault escalated). (7) **What the supervisor accepts as a refusal frame**: only ES = 1, S = 1 and DCRS = 1 (secure code interrupted in the secure state, which is how all supervisor code runs) with a precise data bus error, a valid fault address and none of the bits 8, 10, 11, 12 and 13 set; any other combination is the fallback of CON-SUP-218 (6) and CON-SUP-219. |
| CON-SUP-226 | **Slowest independent watchdog clock for bounding waits (completes CON-SUP-192; relaxes nothing).** For bounding the time the supervisor waits for an independent watchdog register update or start to take effect, the watchdog's kernel clock is taken as no slower than 28 kHz. This is part of the oscillator tolerance assumption on the integrator (CON-SUP-192). The 100 ms timeout itself and its accepted limits stay as CON-SUP-192 says, with the 32 kHz clock taken as exact. |

**Sixty-fifth round.** Answers the unit verification (OP-UTC-766, 767, 768): who performs the manual inspection cases.

| ID | Decision |
|---|---|
| CON-SUP-227 | **Manual inspection cases are left to the offline review (relaxes the unit-verification exit criterion for manual items).** Nobody performs a manual inspection case in this project: UTC-DSP-732, UTC-DRV-280, UTC-DRV-273 and every other case whose method is inspection by a person. Each stays NOT_RUN, with no verdict and no record written in a person's name, and is a gap of the review package. Each is stated as a **non-blocking** open point of its stage that names the case and what a person has to examine, `deferred_to: sys-qual`, where the review package lists it. Nothing may claim the property it judges as verified; lower-level evidence such as host tests may be named as what it is. No requirement, design or test case changes. |

