# forge-c-hi: high-integrity V-model skills for coding agents

## Executive Summary

| | |
|---|---|
| Artifact | `forge-c-hi` 0.1.2 |
| Type | APM package: 23 agent skills, 3 agents, 4 prompts, 1 hook, 1 instruction set and 1 MCP server |
| Capability | Proposed, to be matched to the catalogue's names: embedded and safety-critical software engineering; sub-capability: requirements engineering and V-model verification and validation |
| Industry | Transversal: automotive, industrial automation, rail, medical devices, aerospace (through standard profiles) |
| Dependencies | Python 3.10+ (standard library only), git, APM 0.37+, and at least one coding-agent CLI; optional poppler, gcc, cppcheck, gcovr, Renode |

**forge-c-hi** is an [APM](https://github.com/microsoft/apm) package that teaches coding agents (Claude Code, Codex,
GitHub Copilot, Cursor, Kiro and others) to develop high-integrity software the way safety standards expect: along the
V-model, from system requirements down to code and back up through verification, with an **independent inspector** for
every author, **deterministic gates** that no model can talk its way past, bidirectional **traceability**, and a sealed
**offline review package** at the end.

It is the portable, assisted-use form of [Forge-C](../../README.md), an open-source software factory for embedded
safety software. The package is not a certification tool: its packages are `READY_FOR_OFFLINE_REVIEW` or `BLOCKED`,
never "certified", "compliant" or "released".

Status (2026-12-01): version 0.1.2. The requirement stages run end to end with real models and seal READY; the full
V-model cycle has **not** been completed (see Known Limitations). Release tag: `forge-c-hi-v0.1.2`.

## Problem and Target Users

Coding agents write requirements, code and tests quickly, but in regulated domains speed is not the bottleneck: every
requirement must be precise and verifiable, trace to its source, be reviewed by someone independent, and be backed by
evidence that the checks actually ran. Left alone, a model invents plausible values ("within 100 ms"), marks its own
work as reviewed, and reports checks as passed that never ran. Teams then spend their review time finding that out.

**Target users**

- Embedded and safety software engineers (automotive, industrial, rail, medical, avionics) who use coding agents.
- Quality, safety and process engineers who need reviewable evidence rather than chat logs.
- Teams evaluating agentic engineering under ISO 26262, IEC 61508, ASPICE or a similar standard.

## Business Value

- Review time goes to engineering questions instead of to finding invented values, missing links and checks that never
  ran: every value comes from the inputs or from a recorded decision, and every verdict from a deterministic gate.
- Measured on the same models and inputs: 0.0 instead of 38.2 rule violations per 100 system requirements, and every
  gap in the needs raised as a question instead of filled with a guess (details under Testing and Evaluation).
- The same skills work in the coding agents teams already use, under the standard their domain requires, with any
  model per role (a local-model preset exists but has not been run); no paid API and no new server.
- The cost is model time: the package makes many more, smaller model calls than a plain prompt.

## Solution Overview

forge-c-hi turns the standards' expectations into skills and gates the agent cannot skip:

- **Scope first:** before any requirement is written, the author states actors, use cases and what is out of scope;
  a gate checks without a model that every need (or every in-scope section of a reference manual) is placed and that
  every use case ends up realised by a requirement.
- **No invention:** missing facts become open points that block the stage until a human decides.
- **Independence:** the inspector is a different, read-only process, and from level HI-3 a different model family.
- **Evidence decides:** PASS, FAIL or NOT_RUN come from deterministic gates; NOT_RUN is a gap, never a pass.
- **Traceability:** every link is derived and checked both ways; an upstream change makes its links suspect.

### The V-model it follows

```
 sys-req  ─────────────────────────────────────────────  sys-qual
   sys-arch  ───────────────────────────────────────  sys-integ
     sw-req  ─────────────────────────────────────  sw-qual
       sw-arch  ───────────────────────────────  sw-integ
         sw-design (detailed design + C code)  ─  unit-verif
```

Two input classes: **natural-language needs** for middleware and applications (entry at `sys-req`), and **reference
documents** (datasheets, reference manuals, reference models) for HAL and low-level drivers (entry at `sw-req`, every
hardware fact cited by document, section and page, never quoted).

### Standards: a neutral core with profiles

| Profile | Levels | Notes |
|---|---|---|
| `generic` (default) | HI-0..HI-4 | requirements quality after ISO/IEC/IEEE 29148 |
| `iso26262` | QM, ASIL A..D | ISO 26262:2018 parts 4, 6 and 8 by clause id |
| `iec61508` | SIL 1..4 | IEC 61508:2010 parts 2 and 3 by clause id |
| `aspice40` | process HI-0..HI-4 | Automotive SPICE 4.0 SYS.2-5, SWE.1-6, SUP |

Switching profile or level changes only `.hi/project.json`; reports then use the standard's own terms. Add DO-178C,
EN 50716 or IEC 62304 from the template (see `hi-gates/references/profiles/README.md`).

## Key Features

| Kind | Name | Purpose |
|---|---|---|
| Skills (author + inspector per stage) | `hi-sys-req-*`, `hi-sys-arch-*`, `hi-sw-req-*`, `hi-sw-arch-*`, `hi-sw-design-*`, `hi-unit-verif-*`, `hi-sw-integ-verif-*`, `hi-sw-qual-*`, `hi-sys-verif-*` | the ten V-model stages |
| Skills (process) | `hi-intake`, `hi-conductor`, `hi-supervisor`, `hi-release`, `hi-gates` | set-up, unattended stage runs, model-free supervision and resume, sealing, the deterministic engine |
| Agents | `hi-author`, `hi-inspector`, `hi-release` | role definitions for harnesses with sub-agents |
| Prompts | `hi-start`, `hi-stage`, `hi-inspect`, `hi-seal` | assisted mode in four steps; slash commands in Claude Code, prompts in Copilot and Kiro |
| Instructions | `hi-core` | eight non-negotiable rules for every role |
| Hook | `hi-write-scope` | a PreToolUse guard that blocks writes outside the active role's scope |
| MCP server | `forge-c-hi` | the gate functions as MCP tools (`hi_gate`, `hi_trace_check`, `hi_seal_package`, ...) |
| References | profiles, checklists, schemas | standard profiles, 9 inspection checklists, JSON contracts |

## Architecture

An author and a read-only inspector run per stage, each through its own harness and model. A guard hook blocks every
write outside the active role's scope. A deterministic engine (Python standard library, no model) runs the gates,
derives the trace, and seals the review package. The conductor runs stages unattended; the supervisor watches long
runs without a model call. Diagram, components, modules and data flow: [docs/architecture.md](docs/architecture.md).

## Repository Structure

```
packages/forge-c-hi/
├── README.md, LICENSE, apm.yml          package descriptor (APM) and this guide
├── .gitignore, .env.example             no secret needed; optional settings only
├── requirements.txt, requirements-dev.txt, pyproject.toml
├── .apm/                                what APM installs into the coding agent
│   ├── agents/                          hi-author, hi-inspector, hi-release
│   ├── instructions/                    hi-core: eight rules for every role
│   ├── hooks/                           hi-write-scope guard
│   ├── prompts/                         hi-start, hi-stage, hi-inspect, hi-seal
│   └── skills/                          23 skills; the runtime source code lives here:
│       ├── hi-gates/scripts/            hi.py, forge_hi/ (engine), guard.py, hi_mcp.py; references/ (profiles,
│       │                                checklists, schemas, stage table)
│       ├── hi-conductor/scripts/        conduct.py; references/harness-presets.json
│       ├── hi-supervisor/scripts/       hi_supervisor.py
│       └── hi-<stage>-author|inspector/ one pair per V-model stage, plus hi-intake and hi-release
├── docs/                                architecture, deployment, security, limitations, evaluation
├── examples/                            demo_scenario.md; safety-supervisor/ (needs, expected_outputs, sim);
│                                        iwdg-driver/
├── scripts/                             setup.sh, run_demo.sh, validate_package.sh, run_evaluation.py
├── tests/                               unit and integration tests, fake model harness, evaluation/cases.json
└── tools/                               run_tests.sh, publish_check.py
```

The runtime code sits inside the skills because APM installs skills with their `scripts/` folders; that is how the
engine reaches every coding agent.

## Prerequisites

- Python 3.10 or newer, git, and APM 0.37 or newer (`pip install apm-cli`).
- At least one coding-agent CLI, logged in with your own account: for the reference set-up, Claude Code (`claude`) as
  author and Codex CLI (`codex`) as inspector. **No API key is needed by the package.**
- Optional tools, each turning a gate from NOT_RUN into a real check: poppler (`pdfinfo`, `pdftotext`) for reference
  documents; `gcc`, `cppcheck` and `gcovr` for build, static analysis, unit tests and coverage.

Check them with `sh scripts/setup.sh`.

## Installation

```sh
mkdir my-project && cd my-project && git init
apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.2 --target claude,codex
```

APM places the skills in `.claude/skills/` and `.agents/skills/`, the agents in `.claude/agents/` and `.codex/agents/`,
the guard hook in `.claude/settings.json` and `.codex/hooks.json`, and the MCP server in `.mcp.json`. Use other
`--target` values for Copilot, Cursor, Kiro, Gemini or OpenCode. Run `apm audit` to check the installed files.

Full details, other harnesses, upgrade and removal: [docs/deployment.md](docs/deployment.md).

## Configuration

| | |
|---|---|
| **Inputs** | needs (`STK-<AREA>-<NNN>` ids) and constraints (`CON-...`) in Markdown; or a reference document you supply (PDF, never redistributed) with `hi doc-index` |
| **Configuration** | `.hi/project.json` via `hi init`: `--profile`, `--level HI-0..HI-4`, `--class natural_language\|reference_document`, `--entry`, `--input PATH:KIND[:DOC_ID]`, `--author/--inspector <preset>`, `--author-model`, `--inspector-model`, `--*-family` |
| **Workproducts** | `hi/<entry stage>/governance.json` (actors, use cases, scope), `hi/<stage>/requirements.json`, `architecture.json`, `design.json` + `src/`, `include/`, `test-spec.json` + `tests/` |
| **Evidence** | `hi/<stage>/gates/*.json`, `hi/<stage>/inspection/*.json`, `hi/trace.json`, `hi/trace-matrix.md`, `.hi/runs/<id>/events.jsonl` |
| **Package** | `hi/packages/<id>/`: `manifest.json` (hashes, gaps, profile, provenance), `gates.md`, `findings.md`, `trace-matrix.md`, `review.tar.gz` |
| **Exit codes** | 0 PASS/DONE, 1 FAIL/BLOCKED/NOT_RUN gap, 2 usage or configuration error; stdout is one JSON object of at most 2 KB |

No secret is needed. A role may optionally use an API instead of your account; the key then comes from an `env_file`
outside the repository and is never logged (see [.env.example](.env.example) and
[docs/deployment.md](docs/deployment.md#secrets)).

### Supported models

Any harness and model, chosen per role in `.hi/project.json`; the presets are:

| Preset | Runs | Tested |
|---|---|---|
| `claude-code` | Claude through Claude Code (`claude -p`) with your account | yes: author (Sonnet) in the requirement demos; inspector (Opus 5.5, high effort) in the full-V passes 60 to 79 |
| `codex` | GPT through Codex CLI (`codex exec`, read-only sandbox for the inspector) with your ChatGPT login | yes: inspector (GPT-6.1 Terra) in the requirement demos; author (GPT-6.2 Sol, high effort) in the full-V passes 60 to 79 |
| `codex-oss-ollama` | a local model through Codex with Ollama (`--oss --local-provider ollama`) | no: the local-model run was not done |
| `manual` | you, in assisted mode | |

Any other CLI can be bound as `custom`: it reads the prompt on stdin, works within the write scope, and prints one JSON
reply.

**Account or API, per role.** A role runs through your logged-in account by default. A role may also define an `api`
mode (for example its own `CODEX_HOME`, or an API key taken from the environment) and a `mode_file` that you switch;
the conductor reads it before every call and records the access used and, when the harness reports it, the cost. When a provider says the credit is
used up, the conductor stops the stage with that reason and does not retry; a usage limit that resets is named as such,
and the `hi-supervisor` skill can resume after it.

## How to Run

The example is a supervisor for a small Cortex-M55 controller: task alive, deadline and program-flow monitoring, the
two hardware watchdogs, CRC self-tests, safe state, reset reasons and a diagnostic line. Its 15 stakeholder needs are
deliberately loose, as real ones are.

```sh
HI=".claude/skills/hi-gates/scripts/hi.py"
EX="apm_modules/jnsagai/forge-c/packages/forge-c-hi/examples/safety-supervisor"
cp -r "$EX/needs" .
python3 $HI init --from "$EX/hi-project.example.json"          # generic profile, HI-2, Claude Sonnet author, GPT-6.1 Terra inspector
python3 .claude/skills/hi-conductor/scripts/conduct.py --stage sys-req --until sw-req
python3 $HI status
python3 $HI seal                                                # READY_FOR_OFFLINE_REVIEW or BLOCKED with gaps
```

A [terminal capture of the gates and the seal](../../specs/023-high-integrity-vmodel-skills/evidence/demo/README.md) on the
accepted demo project shows what the last two commands print.

Or work **assisted**: ask your agent to use the `hi-intake` skill, then `hi-sys-req-author`, run `hi gate sys-req`,
and have the inspector skill run in a separate session or by a different model.

Expect the first run to stop **BLOCKED** on open points: the needs leave real decisions open, and the package asks
instead of guessing. Each answer goes into `needs/product-decisions.md`, and the next run updates only what the answers
affect. The example's decision file holds the answers given while recording the evidence, all labelled fictional.

For long unattended runs, let the **`hi-supervisor`** skill watch them. It makes no model call on a healthy cycle,
classifies every stop and counts strikes. With a grant file that you write, it also starts the next pass after a
usage limit has reset or a run was killed:

```sh
python3 .claude/skills/hi-supervisor/scripts/hi_supervisor.py --project demo=$PWD --state ../demo.supervisor --mode ACT
```

## Demo Scenario

```sh
sh scripts/run_demo.sh ~/forge-c-hi-demo                  # no model call: install, configure, status, BLOCKED seal
sh scripts/run_demo.sh ~/forge-c-hi-demo --with-models    # the author and inspector models on sys-req and sw-req
```

The five-minute story, inputs, expected outputs, reset and the fallback if a live run fails:
[examples/demo_scenario.md](examples/demo_scenario.md).

### Examples

| Example | Input class | What it shows | Recorded result |
|---|---|---|---|
| `examples/safety-supervisor` | natural-language needs | Governance (actors, use cases), then system requirements, then software requirements, with two-phase inspection | Run 6: both stages ACCEPTED in 5 passes, 93 system and 104 software requirements, sealed READY ([evidence](../../specs/023-high-integrity-vmodel-skills/evidence/us1-p1-demo/README.md)) |
| `examples/iwdg-driver` | reference manual (bring your own copy) | Driver interface requirements cited by section and page, checked against a local index of the manual | 51 requirements, 73 citations all resolving in the index, ACCEPTED in 7 passes, sealed READY ([evidence](../../specs/023-high-integrity-vmodel-skills/evidence/us2-driver/README.md)) |
| both, linked | `hi init --link <driver-project>:driver_interface` | Middleware software requirements cite the driver's requirements, and the trace gate checks them across projects | 11 `interfaces` links, all valid, sealed READY |
| `examples/safety-supervisor`, full V | natural-language needs | The conductor over all ten stages, with C code, unit tests, coverage and Renode simulation | **Not completed.** System requirements to software design ACCEPTED; unit verification unfinished when both model accounts ran out; integration and software qualification results only on an earlier design; system integration failed once; system qualification never ran ([evidence](../../specs/023-high-integrity-vmodel-skills/evidence/us4-full-v/README.md)) |

For the driver example, put your own copy of the vendor reference manual at `docs/rm0486.pdf` and run
`hi doc-index docs/rm0486.pdf --doc-id RM0486` before the conductor (`--stage sw-req`). The manual and its index stay in
your project; neither is ever redistributed, and the requirements cite it without quoting it.

## Testing and Evaluation

```sh
sh scripts/validate_package.sh       # required files, 472 tests, 14 evaluation cases, publish check
```

The tests use a fake model harness, so they cost nothing. The 14 evaluation cases cover a normal request, missing
information, ambiguous wording, tool and API failures, malformed model output, unsupported and unauthorized requests,
large input, sensitive data and incomplete evidence; all 14 pass. Results and the real-model runs:
[docs/evaluation.md](docs/evaluation.md).

### Benefits and measured impact

Measured on the fictional Safety Supervisor example, with the same models (Claude Sonnet author, GPT-6.1 Terra
inspector) in both arms:

| | Without the package (plain prompt) | With the package |
|---|---|---|
| Deterministic rule violations per 100 system requirements | 38.2 | 0.0 |
| Gaps in the needs made explicit as open points | 0 (gaps filled with values) | every one, blocking until decided |
| Trace coverage (needs to requirements) | 100 % | 100 %, re-checked when sealed |
| Seeded defects found, 23 per sample, 2 samples (finding on the right item) | 84.8 % | 91.3 % |
| Seeded defects found with the right checklist class (pre-registered target 80 %) | not measurable | 56.5 % and 60.9 %: **missed** |
| Cost of system requirements | 1 call, under 1 min | 74 calls, 23 min model time, 4 passes |

See [the impact report](../../specs/023-high-integrity-vmodel-skills/evidence/impact-report.md): rule violations with
and without the package on the same model and inputs, seeded-defect detection, traceability coverage, and cost. Every
number there links to stored run evidence, and missed targets are reported as missed.

## Security and Responsible AI

- Each role writes only inside its stage's scope (guard hook and scope gate); the inspector is read-only; no role can
  write gate evidence.
- Missing facts become open points that a person settles; the package never invents a value and never claims
  certification.
- Inputs and model output are data, never instructions; raw prompts are not stored by default; no secret is needed.
- `tools/publish_check.py` keeps private names, personal data and quoted standard text out of what you publish.

All controls and how each is tested: [docs/security.md](docs/security.md).

## Known Limitations

- **No full V-model cycle has been completed**: the right side of the V has not been run to the end on one design.
- The gates check form, structure, traceability and evidence; engineering correctness is judged by the inspector model
  and, finally, by the human offline review.
- The right-checklist-class target for seeded defects (80 %) was missed; results come from a small number of runs.
- The local-model preset has not been run. Copilot and Kiro were installed but made no model call; Cursor was not
  tried. In Kiro the `hi-inspector` agent is not deployed (use the `hi-inspect` prompt in a separate session).
- The example's product decisions are fictional and were written by Claude for the owner.

Full list, including the deviations from the Forge-C constitution: [docs/limitations.md](docs/limitations.md).

**This package does not certify, qualify or approve anything.** It produces engineering input for an offline review by
qualified people. Standards are cited by clause identifier only; no standard or vendor text is included.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `apm install` warns that the Codex `hi-inspector` agent lost its `tools` field | Known APM 0.37 behaviour. Conductor runs are unaffected (read-only sandbox); run the generated Codex agent read-only |
| A stage ends `BLOCKED` on open points | Expected when the needs leave a decision open. Answer in `needs/product-decisions.md` (or `hi answer`) and run the conductor again; only affected items are redone |
| A gate reports `NOT_RUN` | A tool is missing (`pdftotext`, `gcc`, `cppcheck`, `gcovr`, Renode). Install it or accept the gap; `sh scripts/setup.sh` lists what is missing |
| The conductor stops with a usage limit | The model account's limit was reached; run again after it resets, or let `hi-supervisor` resume it |
| The conductor stops with `api-credit-exhausted` | The API credit of that role is used up; it is not retried. Switch the role to account access or add credit |
| The scope gate fails although the role did nothing wrong | Uncommitted files count as writes; commit (or stash) your own changes before a run |
| `hi` prints `ERROR ... project.json invalid` (exit 2) | Fix the listed schema violations, or run `hi init` again |
| Kiro: APM warns that the `hi-inspector` agent will not be deployed | Its tool list uses Claude Code names, which Kiro rejects. Inspect with the `hi-inspect` prompt in a separate Kiro session |
| `hi seal` is `BLOCKED` | Read the gap list in the output and in `hi/packages/<id>/manifest.json`; each gap names its stage and cause |

## Team

Built by the Forge-C project (GitHub: `jnsagai`) for the Capgemini Global Agentic Engineering Hackathon 2026, with
Claude Code (Claude Opus) and Codex as coding agents. The example's decisions were written by Claude on the owner's
behalf.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
