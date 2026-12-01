# Deployment and configuration

## Execution model

forge-c-hi runs entirely on the user's machine, inside the user's project folder. It starts no server and needs no
cloud service of its own. Model calls go only through the coding-agent CLIs the user has installed and logged in to
(for example Claude Code and Codex CLI). The MCP server is a local stdio process started by the harness.

| Dependency | Version validated | Required |
|---|---|---|
| Python | 3.10.12 (any 3.10 or newer) | yes |
| git | any recent | yes (scope gate; without git it falls back to snapshots) |
| APM (`apm-cli`) | 0.37.0 | yes, to install |
| Claude Code, Codex CLI, or another agent CLI | current | for model runs; not for gates or assisted mode |
| poppler (`pdfinfo`, `pdftotext`) | any | only for reference documents |
| gcc, cppcheck, gcovr | any | only for code stages; missing tools give NOT_RUN |
| Renode | 1.17.0 | only for simulator tests in the full-V example |

## Install

```sh
sh scripts/setup.sh                    # check prerequisites (add --dev for a .venv with apm-cli and pytest)
mkdir my-project && cd my-project && git init
apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.4 --target claude,codex
apm audit
python3 .claude/skills/hi-gates/scripts/hi.py --version     # forge-c-hi 0.1.4
```

Other harnesses: `--target copilot`, `cursor`, `kiro`, `gemini`, `opencode`; the skills then land in `.agents/skills/`
or the harness's own folder, and every command below works with that path.

## Configuration

Non-secret behaviour is in `.hi/project.json`, written by `hi init`:

```sh
python3 .claude/skills/hi-gates/scripts/hi.py init \
  --profile generic --level HI-2 --class natural_language --entry sys-req \
  --input needs/stakeholder-needs.md:needs --input needs/constraints.md:constraints \
  --author claude-code --inspector codex
```

| Setting | Values | Default |
|---|---|---|
| `--profile` | `generic`, `iso26262`, `iec61508`, `aspice40` | `generic` |
| `--level` | `HI-0`..`HI-4` (or the profile's own names: QM, ASIL A–D, SIL 1–4) | `HI-2` |
| `--class` | `natural_language`, `reference_document` | from the entry stage |
| `--entry` | a V-model stage | `sys-req` |
| `--input PATH:KIND[:DOC_ID]` | needs, constraints, reference document | none: at least one is required |
| `--author`, `--inspector` | `claude-code`, `codex`, `codex-oss-ollama`, `kiro`, `manual` | none |
| `--author-model`, `--inspector-model`, `--*-family` | any model id and family | the preset's |
| `--from FILE` | start from an example project file | |

Rework limit, raw-prompt capture (off by default), coverage targets and timeouts are in the same file and in the
profile. Every `hi` command and the conductor check `.hi/project.json` against its schema when they start; an invalid
file stops them with status `ERROR` and the list of schema violations (`hi` exits with code 2).

Precedence: a role's mode file (account or API) → environment variables → `.hi/project.json` → profile defaults.

## Secrets

None by default. If a role should use an API instead of an account, give it an `api` mode in `.hi/project.json` with
an `env_file` that holds the key (`KEY=VALUE` lines, outside the repository). The conductor reads it only for that
call and never logs its values. `.env.example` lists the optional environment variables; `.env` is ignored by git.

## Unattended runs

```sh
python3 .claude/skills/hi-conductor/scripts/conduct.py --stage sys-req --until sw-req --timeout 3600
python3 .claude/skills/hi-supervisor/scripts/hi_supervisor.py --project demo=$PWD --state ../demo.supervisor
```

The supervisor observes by default. It starts the next pass itself only in `--mode ACT` and only while a
`grant.json` that you write in its state folder allows it.

## Running in Kiro

Install with `--target kiro`: skills in `.kiro/skills/`, the four prompts in `.kiro/prompts/`, the rules in
`.kiro/steering/`, the write guard in `.kiro/hooks/`, the MCP server in `.kiro/settings/mcp.json`.

- **Assisted:** in a Kiro chat, use the prompts in order: `hi-start`, `hi-stage sys-req`, then `hi-inspect sys-req` in
  a **new** session, then `hi-seal`. In Kiro, the inspector agent is `hi-inspector-kiro`, which has only Kiro's read-only `read`
  tools; the `hi-inspect` prompt also sets the inspector role, under which the guard denies writes.
- **Unattended:** `hi init --author kiro --author-model <id> --author-family claude --inspector codex` (or the other
  way round), then the conductor as usual. Get model ids with `kiro-cli chat --list-models`. Log in once with
  `kiro-cli login`, or set `KIRO_API_KEY`. A Kiro throttling error is treated as a usage limit.

The Kiro preset follows Kiro's documented headless CLI and is covered by tests with a fake harness; it has **not** been
run against Kiro yet.

## On AWS

- **Kiro** (AWS): see "Running in Kiro" above.
- **Claude Code on Amazon Bedrock**: Claude Code can use Claude models through Bedrock instead of an Anthropic account
  (`CLAUDE_CODE_USE_BEDROCK=1`, `AWS_REGION`, AWS credentials from your profile). The `claude-code` preset then runs
  unchanged; give the Bedrock model id with `--author-model` / `--inspector-model`. This set-up has **not** been run with
  forge-c-hi; check it against your organisation's Bedrock access before relying on it.
- Nothing in the package calls an AWS service itself; the engine and gates run locally.

## Upgrade and removal

`apm update` moves to a newer tag; `apm uninstall` removes the installed files. Workproducts in `hi/` and evidence in
`.hi/runs/` belong to your project and stay.
