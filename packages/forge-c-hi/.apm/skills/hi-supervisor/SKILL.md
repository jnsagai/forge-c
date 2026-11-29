---
name: hi-supervisor
description: Supervise unattended forge-c-hi conductor runs without any model - classify why a pass stopped (usage limit, killed run, stall, stale role lock, product question, package defect, model not converging), count strikes, propose the rule-based recovery and, only with an owner grant, start the next pass after a usage-limit reset or a killed run. Use when the user wants runs watched, resumed after limits, or asks why the line stopped.
license: Apache-2.0
metadata:
  version: 0.1.0
  role: supervisor
  stage: all
  write_scope: "its own state folder outside the projects (issues feed, journal, heartbeat, actions, grant)"
---

# Supervisor: watch and resume conductor runs

The supervisor is a deterministic script (`scripts/hi_supervisor.py`). It makes no model call on a healthy cycle: a
socket guard refuses every connection of its process except an optional floor adapter's health port, and the refused
attempts are reported. It reads the projects' run records and writes one issues feed, `forge-c/supervisor-issues/1`
(contract in `references/supervisor-issues.schema.json`, checked every cycle), the same feed the Forge-C plant floor
shows in its supervisor station.

## Run

```sh
python3 <this-skill>/scripts/hi_supervisor.py --project demo=/path/to/project --state /path/outside/the/project \
    [--interval 60] [--mode ACT] [--launch-env RENODE=/path/to/renode] [--floor-port 32412 --floor-unit my-floor]
python3 <this-skill>/scripts/hi_supervisor.py --project demo=/path --state DIR --once    # one cycle, then exit
```

Keep the state folder outside every project: the conductor's scope gate counts any file written inside a project
during a role call as a write outside the role's scope. For a long watch, run it as a user service.

## What a cycle does

1. Reads, for each project, `.hi/runs/*/events.jsonl` and `summary.json`, `.hi/state.json`, `.hi/active-role.json`,
   the stage work products (blocking open points), `.hi/answers.json`, the input files' times, the process table (a
   live conductor in that folder), memory and disk.
2. Classifies the last stop. Classes as in the Forge-C factory:
   - `INFRA`: usage limit, run killed (no summary), stall (no event past the role timeout), stale role lock, host
     memory or disk low, floor adapter down, harness failure.
   - `PRODUCT`: a blocking open point only a person can decide (`returned_to` empty). It is NEEDS_OWNER at once. When
     the point is answered (`hi answer`) or the inputs changed after the pass, it becomes resumable.
   - `MODEL_CONVERGENCE`: blocking findings or gate issues the rework did not settle, returns used up.
   - `FACTORY_DEFECT`: a conductor crash or error, a write outside the scope.
   - `UNKNOWN`: everything else; never a guessed class.
3. One issue per fingerprint, lineage (project) and stage. The same stop after a new pass with no further accepted
   stage is a strike. More than 3 strikes stops the line: ESCALATED, LINE_STOPPED, `SAME_ISSUE_EXCEEDED_3`. Progress
   resolves the issue. Every retry resumes from the last good part, because the conductor keeps accepted stages.
4. Writes RULE proposals (for example RESUME_AFTER_LIMIT_RESET, OWNER_PRODUCT_DECISION, FIX_PACKAGE), the last good
   part per project (`progress`), the `placement` block, a journal (`issues.jsonl`) and a heartbeat. Summaries come
   from fixed templates; no model or agent text enters the feed.

## Acting needs an owner grant

`--mode ACT` acts only while `grant.json` in the state folder is valid. The owner writes it; the supervisor and its
agents never do:

```json
{"authorization_id": "GRANT-1", "granted_by": "owner", "decision": "why", "expires_at": "2026-12-07T23:59:59Z",
 "allowed_actions": ["START_NEXT_PASS", "PROBE_LIMIT", "CLEAR_ROLE_LOCK", "RESTART_FLOOR_ADAPTER"]}
```

With a valid grant (supervisor mode PILOT), the supervisor:
- clears a role lock that no conductor holds;
- restarts the floor adapter unit, when one is configured;
- starts the next pass after a usage-limit stop, once a short probe through the same role binding answers. The
  probe runs at most every 15 minutes, and only on an unhealthy cycle;
- starts the next pass after a killed run, once enough memory is free;
- starts the next pass after a stop the next pass may settle.

Before a pass it commits an interrupted pass's files as found. It paces itself (cooldown, recoveries per hour). It
never acts on PRODUCT, FACTORY_DEFECT, UNKNOWN or an escalated issue. It never edits inputs, product decisions,
answers or the package, and never pushes. Delete the grant to return to observing.

## Owner acknowledgement

```sh
python3 <this-skill>/scripts/hi_supervisor.py ack SUP-0123456789 --by owner --note "seen" --state DIR
```

The acknowledgement is journaled with a hash of the note. It marks the escalation as seen; it does not resolve it.
