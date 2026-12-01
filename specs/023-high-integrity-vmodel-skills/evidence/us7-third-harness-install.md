# SC-002: install for a third harness (GitHub Copilot)

Recorded 2026-12-01 by Claude. APM 0.37.0, current package from the local branch, `--target copilot`. The consumer was
a fresh, empty git repository with no Forge-C checkout.

## What APM placed

| Kind | Where |
|---|---|
| 23 skills (`hi-gates` with its scripts and references, 9 author/inspector pairs, intake, conductor, supervisor, release) | `.agents/skills/` |
| 3 agents (`hi-author`, `hi-inspector`, `hi-release`) | `.github/agents/*.agent.md` |
| Instructions `hi-core` | `.github/instructions/hi-core.instructions.md` |
| Write-scope guard (preToolUse hook) | `.github/hooks/forge-c-hi-hi-write-scope.json` |
| MCP server `forge-c-hi` | `.mcp.json` (Copilot CLI) |

## Checks

| Check | Result |
|---|---|
| `apm install --target copilot` | installed 1 APM dependency and 1 MCP server |
| `apm audit` | 29 files scanned, no issues |
| `python3 -B .agents/skills/hi-gates/scripts/hi.py --version` | `forge-c-hi 0.1.0` |
| The installed MCP server answers `initialize` and `tools/list` over stdio | server `forge-c-hi` 0.1.0, 10 tools: `hi_init`, `hi_doc_index`, `hi_validate`, `hi_quality_rules`, `hi_governance_check`, `hi_trace_check`, `hi_scope_check`, `hi_gate`, `hi_status`, `hi_seal_package` |

## Not checked

- No Copilot session used the skills: Copilot made no model call. This is installation evidence only.
- The guard hook's command uses `CLAUDE_PROJECT_DIR`, with `.` as the fallback. Whether Copilot runs it from the
  project folder was not checked.
- The install came from the local branch, not from the tag link; the tag does not exist yet (T077).
- Kiro and Cursor were not tried.
