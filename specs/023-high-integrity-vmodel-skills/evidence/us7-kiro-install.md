# Install for Kiro (`--target kiro`)

Recorded 2026-12-01 by Claude. APM 0.37.0, the current package from the local branch (after the Kiro fixes below), in
a fresh git repository with an empty home folder. Kiro itself was **not** installed: no Kiro session used the package
and no model call was made. This is installation evidence only.

## What APM placed

| Kind | Where |
|---|---|
| 23 skills (with their scripts and references) | `.kiro/skills/` |
| 4 prompts (`hi-start`, `hi-stage`, `hi-inspect`, `hi-seal`) | `.kiro/prompts/` |
| Agents `hi-author`, `hi-release` | `.kiro/agents/` |
| Instructions `hi-core` | `.kiro/steering/hi-core.md` |
| Write-scope guard (PreToolUse hook) | `.kiro/hooks/` |
| MCP server `forge-c-hi` | `.kiro/settings/mcp.json` |

## Checks

| Check | Result |
|---|---|
| `apm install ... --target kiro` | 1 APM dependency, 1 MCP server |
| `apm audit` | 32 files scanned, no issues |
| `python3 -B .kiro/skills/hi-gates/scripts/hi.py --version` | `forge-c-hi 0.1.1` |
| MCP server from `.kiro/settings/mcp.json` answers `initialize` and `tools/list` | server `forge-c-hi` 0.1.1, 10 tools |
| Hook matcher | covers Kiro's write tools `fs_write`, `fs_append`, `str_replace`, `delete_file` |

## Fixed for Kiro

- **Hook matcher.** Kiro matches the hook's `matcher` as a regular expression against its own tool IDs
  (kiro.dev/docs/hooks/types). The matcher named only the Claude and Codex write tools, so in Kiro the guard would not
  have run. Kiro's write-tool IDs are now included; a test checks that the matcher covers all three harnesses.
- **Guard input.** Kiro sends `tool_name` and `tool_input` with the file in `path`, and blocks a tool call on any
  non-zero exit (kiro.dev/docs/hooks/actions). The guard already read `path` and exits 2 to deny; a test now runs it
  with Kiro-shaped input for each write tool, inside and outside the scope. Kiro does not document the input fields
  of its write tools, so `path` for them is an assumption; any other shape fails closed while a role is active.

## Not working or not checked

- **The `hi-inspector` agent is not deployed for Kiro.** Its `tools` field uses Claude Code's tool names, which Kiro
  rejects, and APM then skips the agent. Changing it to Kiro's `read` tag would break the Claude Code agent. In Kiro,
  run the inspection with the `hi-inspect` prompt in a separate session; it sets the inspector role, under which the
  guard denies every write.
- Whether Kiro passes the project folder to the hook as its working directory (Kiro's docs say hooks run in the project
  root) was not checked in a running Kiro.
- No Kiro session, so no model run in Kiro.
