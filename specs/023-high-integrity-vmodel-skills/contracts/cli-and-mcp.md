# Contract: `hi` CLI and `forge-c-hi` MCP tools

The same functions are available both ways. The CLI is `python3 <skills-root>/hi-gates/scripts/hi.py <cmd>`. The MCP
server is `hi_mcp.py`, a stdlib JSON-RPC 2.0 stdio server implementing `initialize`, `tools/list` and `tools/call`.

All commands:

- print one compact JSON object to stdout (at most 2 KB) and write full results to disk;
- exit `0` on PASS or DONE, `1` on FAIL or BLOCKED, `2` on usage or configuration error;
- report NOT_RUN in the JSON, never as exit `0` with a pass.

| CLI command | MCP tool | Purpose | Writes |
|---|---|---|---|
| `hi init --profile P --level HI-n --class C` | `hi_init` | create `.hi/project.json` and hash the inputs | `.hi/project.json`, `.hi/inputs.lock.json` |
| `hi doc-index <pdf> --doc-id ID` | `hi_doc_index` | section/page outline of a user-supplied reference document; NOT_RUN without poppler | `.hi/docs/<ID>.index.json` (never redistributed) |
| `hi validate <workproduct>` | `hi_validate` | schema and envelope check | gate result |
| `hi quality <stage>` | `hi_quality_rules` | deterministic IQ/SQ subset (R4) | gate result |
| `hi governance <stage> [--before-requirements]` | `hi_governance_check` | governance package coverage of the entry stage (feature 020 port) | gate result (not with `--before-requirements`) |
| `hi trace [--stage S]` | `hi_trace_check` | bidirectional completeness, dangling links, suspect links, document-source resolution | gate result, `hi/trace-matrix.md` |
| `hi scope --role R --stage S` | `hi_scope_check` | changed files ⊆ role write scope (diff or snapshot backstop) | gate result |
| `hi gate <stage>` | `hi_gate` | run all of the profile's required gates for the stage at the configured level | `hi/<stage>/gates/*.json` |
| `hi status` | `hi_status` | V-model position, verdicts, open findings | none |
| `hi answer <stage> <OP-id> --by <who> --text <answer>` | - | A person answers a process question of one stage; held to the wording of the point, kept in `.hi/answers.json` and in the sealed package, never evidence. Product decisions go in the inputs | `.hi/answers.json` |
| `hi seal` | `hi_seal_package` | READY or BLOCKED review package | `hi/packages/<run_id>/…` |
| `hi role set <role> <stage>` | none (conductor/skills) | write `.hi/active-role.json` for the guard hook | `.hi/active-role.json` |

## Conductor

`python3 <skills-root>/hi-conductor/scripts/conduct.py --stage S [--until S2] [--dry-run]`

For each stage it runs these steps, using each role's command template from `.hi/project.json`:

1. author
2. gate
3. item inspection
4. rework of the flagged items, each alone
5. re-judge of the reworked items
6. set inspection
7. gate
8. one of: next stage, BLOCKED, or the rework limit reached

`python3 <skills-root>/hi-conductor/scripts/conduct.py --rebind ROLES_JSON --note "<why the existing content is the old author's>"`

Changes the author and inspector bindings inside a project (owner decision 2026-11-29). `ROLES_JSON` holds the new
`author` and `inspector` bindings; the inspector must be read-only and the two must be of different model families.
Accepted stages that nothing changed stay accepted and keep the family of the inspector who accepted them
(`judged_by_family` in `.hi/state.json`); a role change alone no longer changes a stage's fingerprint. The first rebind
starts `.hi/authorship.json`, which records the model family that last wrote each item and author file; the conductor
updates it after every author call. Where the profile requires separate model families (HI-3 and above in the generic
profile), the independence gate reports every item or file last written by the family of the inspector who judges it
(`IND-ITEM-SAME-FAMILY`), and the author rewrites it before the stage can pass. Output:
`{"cmd":"rebind","status":"DONE","kept":[...],"changed_since_acceptance":[...],"ledger":...}`.

**Account or API access per role (owner decision 2026-11-29).** A role binding may hold `modes` with an `account`
and an `api` variant and a `mode_file`. Before every call of that role the conductor reads `{"mode": "account"|"api"}`
from the file (missing or unreadable: `default_mode`, else `account`), so a change takes effect at the next author or
inspector call, also inside a running pass. A variant may replace `command` and `model` and shape the environment:
`env` (variables to set), `env_file` (`KEY=VALUE` lines, for an API key; values are never logged) and `env_unset`
(variables to remove, so that an account call cannot be billed to an API key by accident). Every role event records
`access`. The plant floor's account/API switch writes these files (`claude-mode.json` for Anthropic models,
`inspector-mode.json` for OpenAI models), and the floor's forge-c-hi line shows one switch per role that has modes.

It writes `.hi/runs/<run_id>/events.jsonl` (see the data model). Raw prompts are captured only when
`trace_capture.raw_prompts` is true.

## Guard hook

The `PreToolUse` hook runs `sh -c '<locator> guard.py'`. The guard reads the tool input JSON on stdin and
`.hi/active-role.json`, then:

- exits `0` to allow;
- exits `2` with a reason on stderr to deny a write outside the role's scope.

With no active role, no project files are guarded and the guard allows. The gate backstop then applies.
