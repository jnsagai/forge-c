# Known limitations

## Scope of the claims

- **Not a certification tool.** The package does not certify, qualify or approve anything. Its packages are input for
  an offline review by qualified people.
- The gates check form, structure, traceability and evidence. Engineering correctness is judged by the inspector model
  and, finally, by the human review.
- The levels and rigor values in the profiles are Forge-C defaults, not readings of the standards' tables.

## What has and has not been run

| Area | State |
|---|---|
| Requirement stages (`sys-req`, `sw-req`) with models | Done: Safety Supervisor ACCEPTED and sealed READY (run 6); IWDG driver from a reference manual ACCEPTED and sealed READY |
| Full V-model cycle on one design | **Not completed.** System requirements to software design ACCEPTED; unit verification passes every gate but is not yet accepted; integration and software qualification have results only on an earlier design; system integration failed once; system qualification never ran |
| Local model (`codex-oss-ollama`) | Not run |
| Harnesses | Claude Code and Codex CLI with models; Copilot and Kiro installed only (no model call); Cursor not tried |
| MC/DC coverage | Not measured: levels that require it report NOT_RUN |
| A person new to Forge-C timed through the demo | Not done |

## Measured results with missed targets

- Seeded defects found with the right checklist class: 56.5 % and 60.9 %, against a pre-registered target of 80 %:
  **missed**.
- Results come from a small number of runs; model output varies between runs.
- The package costs more model time than a plain prompt (system requirements in run 6: 91 calls and 49 minutes of model time
  against 1 call under 1 minute). A carefully written prompt (the same rules, "ask, do not guess") reaches 6.2 or 0.0
  violations per 100 in one call; the package's added value is in what is left for the reviewer (three of four judge set-ups find
  clearly fewer defective requirements after the package; the most independent one, Claude Opus with a neutral prompt,
  finds about the same: 21.5 against 19.5 per 100), the enforced checks
  and the sealed evidence, not in wording or in the number of questions (10 against 12 with the same model).
- Person time spent answering the questions has not been measured: Claude played the product owner.
- Tokens and cost are recorded per call only from full-V pass 62 on: 1,039 calls, about 1.25 billion prompt tokens (91 %
  cached) and 8.6 million output tokens; the only measured money is $98.15 for 67 inspector calls on the Anthropic API
  (impact report, section 7.3).

## Deviations from the Forge-C constitution

- At HI-0 the inspector may share the author's session, and HI-0 and HI-1 do not require the independence gate.
- Sealed packages carry no tool-confidence or deviation list of their own.
- There is no per-role call or token budget, only bounded rework rounds.

## Example content

- The example's product decisions are fictional and were written by Claude for the owner. Some relax the needs, and the
  processor-core facts in them were not checked against an Arm document.

## Tooling

- APM 0.37 drops the `tools` list when it generates the Codex version of the `hi-inspector` agent (it warns at
  install), so that agent may see every MCP server of the session. In conductor runs the inspector is sandboxed by
  `codex exec -s read-only` and the guard hook, and any write still fails the scope gate. When you use the generated
  Codex agent interactively, run it read-only.
- The guard hook's command uses `CLAUDE_PROJECT_DIR` with `.` as fallback; whether Copilot and Kiro run it from the
  project folder was not checked.
- Agent tool names differ per harness and APM has no per-target tool list, so Kiro gets a separate
  `hi-inspector-kiro` agent (read-only `read` tools). APM also deploys that copy to Claude Code, where its tool name
  means nothing; use `hi-inspector` there.
- Kiro does not document the input fields of its write tools; the guard assumes `path` and fails closed otherwise.
- Long runs depend on the model accounts' usage limits; a used-up limit stops a stage until it resets (the
  `hi-supervisor` skill can resume it).
