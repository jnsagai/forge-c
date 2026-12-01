# Timed run by a person (prepared 2026-12-01, not yet run)

**Why:** in every recorded run, Claude played the product owner and answered the open points. The jury review asked
for the one number that is missing: how long a person spends when the package asks them questions, and whether the
questions are worth answering. This exercise measures that on a small example.

**Who:** a person who did not write the example's needs; ideally an embedded engineer who has not used forge-c-hi.

## Prepared: the machine part of pass 1 (2026-12-01)

Pass 1 has been run with Claude Sonnet as author and Claude Opus as inspector (27 calls, 18.5 minutes of model time):
8 system requirements, **12 blocking questions** and 2 deferred to software requirements. The questions are in
`machine-pass1/QUESTIONS.md`, with the requirements, the inspection rounds and the events. The project is kept on the
owner's workstation (`repos/f023-battery-demo`), so the person can start at step 3 below and the clock measures only
their own work. To start from nothing instead, follow the set-up.

## Set-up (not timed)

```sh
mkdir bat && cd bat && git init
apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.4 --target claude,codex
EX=apm_modules/jnsagai/forge-c/packages/forge-c-hi/examples/battery-monitor
cp -r "$EX/needs" . && python3 .claude/skills/hi-gates/scripts/hi.py init --from "$EX/hi-project.example.json"
git add -A && git commit -qm set-up
```

## Steps (timed with a clock; write the times in the table)

1. Start the clock. Read `needs/stakeholder-needs.md` and `needs/constraints.md` (5 needs, 4 constraints).
2. Run `python3 .claude/skills/hi-conductor/scripts/conduct.py --stage sys-req`. Do something else while it runs; the
   model time is recorded by the conductor, not by you.
3. When it stops `BLOCKED`, run `python3 .claude/skills/hi-gates/scripts/hi.py status` and read the open points in
   `hi/sys-req/requirements.json` (`open_points`).
4. For each blocking open point, write an answer as one row in `needs/product-decisions.md`
   (`| CON-BAT-1xx | <your decision; cite OP-SYS-nnn> |`). Commit. Note for each question: **useful** (you would have
   had to decide it anyway), **obvious** (you would not have needed to be asked), or **wrong** (it misreads the needs).
5. Run the conductor again. Repeat 3 and 4 until the stage is `ACCEPTED` or you stop.
6. Run `python3 .claude/skills/hi-gates/scripts/hi.py seal` and `python3 apm_modules/jnsagai/forge-c/packages/forge-c-hi/scripts/render_report.py .`, and skim the report.
7. Stop the clock.

## Record

| Item | Value |
|---|---|
| Person (role, years of experience; no name) | |
| Date, package version | |
| Passes until ACCEPTED (or stopped) | |
| Open points asked, in total | |
| ... of which useful / obvious / wrong | |
| Person minutes reading needs | |
| Person minutes reading questions and writing answers | |
| Person minutes reviewing the result | |
| Model minutes (from `.hi/runs/*/events.jsonl`, `duration_s`) | |
| Requirements accepted | |
| Would you have found these gaps yourself before review? (free text) | |
| Would you use this on a real project? Why or why not? (free text) | |

Copy the project's `hi/` and `.hi/runs/` into this folder afterwards, and commit them with the filled table.
