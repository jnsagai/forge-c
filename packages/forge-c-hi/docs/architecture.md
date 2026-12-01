# Architecture

## Components

```
                 you (assisted mode)            hi-conductor (unattended mode)          hi-supervisor (optional)
                        │                                   │                          watches runs, no model call
                        ▼                                   ▼                          on a healthy cycle
          ┌──────────────────────────────────────────────────────────────────────┐
          │ coding-agent harness per role: Claude Code, Codex CLI, Copilot, ...  │
          │   author  ── hi-<stage>-author skill ──► workproduct on disk          │
          │   inspector (read-only, other session; other model family at HI-3+)  │
          │            ── hi-<stage>-inspector skill ──► findings                │
          └───────────────┬───────────────────────────────────┬──────────────────┘
                          │ every write                        │ hi gate / MCP tools
                          ▼                                    ▼
             guard hook (PreToolUse):               hi-gates engine (Python stdlib, no model):
             denies writes outside the              validate · quality · governance · trace · scope ·
             active role's write scope              independence · doc-sources · code gates · seal
                                                               │
                                                               ▼
                                    hi/<stage>/... workproducts, gates/, inspection/, trace matrix
                                    hi/packages/<id>/  READY_FOR_OFFLINE_REVIEW or BLOCKED + gap list
```

| Component | Where | Responsibility |
|---|---|---|
| Stage skills (18) | `.apm/skills/hi-<stage>-author`, `hi-<stage>-inspector` | What to write and how to judge it, for each of the ten V-model stages (system integration and qualification share `hi-sys-verif-*`) |
| `hi-intake` | `.apm/skills/hi-intake` | Sets up `.hi/project.json` from the user's inputs |
| `hi-gates` (engine) | `.apm/skills/hi-gates/scripts/` | `hi.py` CLI, `forge_hi/` package, `guard.py`, `hi_mcp.py`; references: profiles, checklists, schemas, stage table |
| `hi-conductor` | `.apm/skills/hi-conductor/scripts/`: `conduct.py` (stage loop), `conduct_roles.py` (prompts, harness binding, calls), `conduct_inspection.py` (item and set rounds, coverage, rework), `conduct_points.py` (open points, returned points, re-tests), `conduct_common.py` | Runs author → gates → item inspection → rework → set inspection per stage; records every call in `.hi/runs/<id>/events.jsonl` |
| `hi-supervisor` | `.apm/skills/hi-supervisor/scripts/hi_supervisor.py` | Classifies every stop, counts strikes, and with a grant file you write resumes after a usage limit |
| `hi-release` | `.apm/skills/hi-release` | Seals the offline review package |
| Agents (4) | `.apm/agents/` | `hi-author`, `hi-inspector` (`hi-inspector-kiro` for Kiro), `hi-release` role definitions for harnesses with sub-agents |
| Prompts (4) | `.apm/prompts/` | `hi-start`, `hi-stage`, `hi-inspect`, `hi-seal`: assisted mode step by step |
| Instructions | `.apm/instructions/hi-core.instructions.md` | The eight non-negotiable rules for every role |
| Hook | `.apm/hooks/hi-write-scope.json` | Runs `guard.py` before every write tool call (Claude Code, Codex and Kiro write tools) |
| MCP server | declared in `apm.yml` | 10 tools: `hi_init`, `hi_doc_index`, `hi_validate`, `hi_quality_rules`, `hi_governance_check`, `hi_trace_check`, `hi_scope_check`, `hi_gate`, `hi_status`, `hi_seal_package` |

## Engine modules (`forge_hi/`)

| Module | Responsibility |
|---|---|
| `cli.py`, `api.py` | Command line and MCP entry points; one JSON object of at most 2 KB on stdout |
| `config.py` | Loads and validates `.hi/project.json`, profiles, levels and role bindings |
| `gates.py`, `gate_result.py` | Runs the gates a stage and level require; PASS, FAIL or NOT_RUN |
| `quality.py` | Requirement quality rules (vague terms, units, one obligation, verification method, source) |
| `governance.py` | Actors, use cases and scope before requirements; coverage of every need |
| `trace.py` | Bidirectional links, suspect links after upstream change, trace matrix |
| `scope.py`, `guard_glob.py` | Write scopes per role; git or snapshot comparison |
| `authorship.py`, `provenance.py` | Which role and model wrote what; independence |
| `doc_index.py` | Local index of a reference document for page and section citations |
| `code_gates.py` | Build, static analysis, unit tests, coverage, simulator programs |
| `seal.py`, `report.py` | Review package with hashes, gaps, findings and trace matrix; deterministic archive |
| `answers.py` | Answers to open points and which stage each reaches |
| `io.py`, `jsonschema_lite.py` | File access and the built-in JSON-schema checker |

## Data flow for one stage

1. The conductor writes the active role and its write scope to `.hi/active-role.json`.
2. The author harness runs with the stage's author skill. The guard hook denies any write outside the scope.
3. The engine runs the deterministic gates. Issues go back to the author, in batches, while their number falls.
4. The inspector harness runs read-only with the inspector skill, first per item, then over the whole set.
5. Findings go back to the author for rework of the named items only; a bounded number of rounds.
6. The stage ends `ACCEPTED`, `ACCEPTED_WITH_GAPS` or `BLOCKED` (open points, rework limit, or a failed call).
7. `hi seal` packages every stage's evidence; any gap gives `BLOCKED`.

## Model binding

Each role names a harness preset (`claude-code`, `codex`, `codex-oss-ollama`, `kiro`, `manual`, `custom`) and a model in
`.hi/project.json`. Nothing is hard-wired to a provider; the foundation model is never packaged. A role can switch
between account and API access per call through a mode file (see `deployment.md`).

## Design rules

- Deterministic first: everything that can be checked without a model is checked without one.
- No runtime dependencies beyond the Python 3.10 standard library.
- Repository-relative paths only; the engine finds the project root from any subfolder.
- Text from inputs and models is data, never instructions; gate evidence is protected from every role.
