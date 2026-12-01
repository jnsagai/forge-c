# Battery Temperature Monitor: stakeholder needs

Input class: natural language. A small, fictional example for a **timed run by a person**: five needs, written loosely
on purpose, so that the author and inspector raise questions and a person answers them. See
`specs/023-high-integrity-vmodel-skills/evidence/person-timed/PROTOCOL.md` in the repository.

## Context

An electric bicycle's battery pack has a small controller that measures the cell temperatures and can open the main
power switch. The monitor is the software that protects the pack from overheating while it is charged or used.

## Needs

- **STK-BAT-001** The monitor must stop charging when the battery gets too hot.
- **STK-BAT-002** The monitor must cut the power to the motor if the battery becomes dangerously hot while riding.
- **STK-BAT-003** A broken or disconnected temperature sensor must not go unnoticed.
- **STK-BAT-004** The rider must be told when the battery is too hot, and why the bike stopped.
- **STK-BAT-005** After the battery has cooled down, the bike must become usable again without a workshop visit.
