# Battery Temperature Monitor: platform constraints

These are given facts, not needs. Requirements may cite them; they must not invent others.

| ID | Constraint |
|---|---|
| CON-BAT-001 | Four NTC temperature sensors, one per cell group, read by a 12-bit ADC. |
| CON-BAT-002 | The main power switch and the charge enable are separate outputs of the controller. |
| CON-BAT-003 | The display unit shows a fault code (two digits) and a warning symbol sent by the controller. |
| CON-BAT-004 | Language: C11, no dynamic memory allocation. |
