# T076 / T077: install from the tag link in a clean consumer

Recorded on 2026-12-01 by Claude, after the tag `forge-c-hi-v0.1.0` was pushed. The tag points to commit 24d87fff, as
`git ls-remote` showed.

## Set-up

- The consumer was an empty git repository with a **fresh, empty home directory**: no APM cache, no APM
  configuration, and `GITHUB_TOKEN` and `GH_TOKEN` unset. There was no Forge-C checkout in the consumer.
- It ran on the owner's workstation, not in a fresh user account or a container. APM 0.37.0 was already installed in
  a virtual environment, so `pip install apm-cli` is not part of the timing.

## Steps, following the package README

| Step | Command | Result | Machine time |
|---|---|---|---|
| Install from the link | `apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.0 --target claude,codex` | 1 APM dependency and 1 MCP server installed; 23 skills in `.claude/skills`; one warning, already listed in the README limitations: the Codex `hi-inspector` agent loses its `tools` field | 9 s |
| Audit | `apm audit` | 57 files scanned, no issues | under 1 s |
| Engine | `hi.py --version` | `forge-c-hi 0.1.0` | under 1 s |
| Demo inputs | `cp -r "$EX/needs" .` | copied | under 1 s |
| Configure | `hi init --from "$EX/hi-project.example.json"` | DONE: generic profile, HI-2, entry `sys-req`, 3 inputs | under 1 s |
| Status | `hi status` | next stage `sys-req`, no gate run yet | under 1 s |
| Seal before any stage | `hi seal` | BLOCKED, 2 gaps (`STAGE-MISSING` sys-req and sw-req), as expected | under 1 s |

## Not done here

- **The conductor step was not run in this consumer.** It is the model part of the demo, and the same accounts were
  running full-V pass 80 at the time. The model part on an equal set-up is recorded in
  `us1-p1-demo/` (run 6: 5 passes, about 60 minutes of model time; the person's own work is answering open points).
- **Hands-on minutes (SC-001) were not timed with a person new to Forge-C.** Typing the seven commands above takes a
  few minutes; the model run and the answers to open points take longer. Run 6 needed several rounds of product
  decisions. SC-001 is therefore **not shown**.

## Repeated for tag `forge-c-hi-v0.1.1` (2026-12-01)

Same set-up (empty git repository, fresh empty home folder, no GitHub token). The tag points to commit fb171db6.

| Step | Result | Machine time |
|---|---|---|
| `apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.1 --target claude,codex` | 1 APM dependency and 1 MCP server; 23 skills in `.claude/skills`; the known `hi-inspector` Codex `tools` warning | 9 s |
| `apm audit` | 57 files scanned, no issues | under 1 s |
| `hi --version` | `forge-c-hi 0.1.1` | under 1 s |
| Package contents under `apm_modules/` | `README.md`, `LICENSE`, `apm.yml`, `docs/`, `examples/`, `scripts/`, `tests/`, `tools/`, requirements files | |

## Repeated for tag `forge-c-hi-v0.1.2` (2026-12-01)

Same set-up, with `--target claude,codex,kiro`. The tag points to commit 9e807e4e.

| Step | Result | Machine time |
|---|---|---|
| `apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.2 --target claude,codex,kiro` | 23 skills; 4 prompts as Claude Code commands and Kiro prompts; agents, rules and hooks for all three targets; 1 MCP server | 9 s |
| `apm audit` | 93 files scanned, no issues | under 1 s |
| `hi --version` | `forge-c-hi 0.1.2` | under 1 s |

## Repeated for tag `forge-c-hi-v0.1.3` (2026-12-01)

Same set-up, `--target claude,codex,kiro`; the tag points to commit 4ba44fe8.

| Step | Result | Machine time |
|---|---|---|
| `apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.3 --target claude,codex,kiro` | 1 APM dependency, 1 MCP server | 10 s |
| `apm audit` | 93 files scanned, no issues | under 1 s |
| `hi --version` | `forge-c-hi 0.1.3` | under 1 s |
| `python3 <installed package>/scripts/demo_no_model.py DIR --fast` | every break caught, READY again, exit 0 | about 6 s |

## Repeated for tag `forge-c-hi-v0.1.4` (2026-12-02)

Same set-up, `--target claude,codex,kiro`; the tag points to commit 7d38eadd.

| Step | Result | Machine time |
|---|---|---|
| `apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.4 --target claude,codex,kiro` | 1 APM dependency, 1 MCP server; Claude Code commands for the 4 prompts; `hi-inspector-kiro` in `.kiro/agents` | 10 s |
| `apm audit` | 96 files scanned, no issues | under 1 s |
| `hi --version` | `forge-c-hi 0.1.4` | under 1 s |
| no-model demo from the installed copy, and from `git clone --branch forge-c-hi-v0.1.4` | every break caught, READY again, exit 0 | about 2 s each |
