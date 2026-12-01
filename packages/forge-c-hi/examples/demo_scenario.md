# Demo scenario: Safety Supervisor, from loose needs to a sealed review package

## Story (5 minutes)

| Time | Part | What to show |
|---|---|---|
| 0:00–0:30 | Problem | Coding agents invent values, review their own work and report checks that never ran. In safety software, reviewers then spend their time finding that out. |
| 0:30–1:00 | Solution | forge-c-hi: an author and an independent inspector per V-model stage, deterministic gates no model can talk past, traceability both ways, and a sealed package that is `READY_FOR_OFFLINE_REVIEW` or `BLOCKED`, never "certified". |
| 1:00–1:45 | Architecture | `docs/architecture.md`: skills, conductor, gates, guard hook, MCP server; one harness and model per role. |
| 1:45–3:45 | Live workflow | The commands below: install, configure, run the requirement stages, gates, seal. |
| 3:45–4:30 | Evidence | `docs/evaluation.md`: 14 evaluation cases, and the measured impact (0.0 against 38.2 rule violations per 100 requirements). |
| 4:30–5:00 | Close | Any standard through profiles, any model per role, the same skills in Claude Code, Codex, Copilot, Cursor or Kiro. Next: complete a full V cycle and run a local model. |

## Inputs

`examples/safety-supervisor/needs/`:

| File | Content |
|---|---|
| `stakeholder-needs.md` | 15 stakeholder needs (`STK-...`) for a supervisor on a small Cortex-M55 controller, deliberately loose |
| `constraints.md` | constraints (`CON-...`) |
| `product-decisions.md` | the answers to open points given while recording the evidence; **fictional**, written by Claude for the owner |

`examples/safety-supervisor/hi-project.example.json`: generic profile, level HI-2, entry stage `sys-req`, Claude
Code as author and Codex CLI as inspector.

## Set-up

```sh
sh scripts/setup.sh          # checks python3 >= 3.10, git, apm, the agent CLIs and the optional tools
```

Log in to the agent CLIs you use (`claude`, `codex`) with your own account. No API key is needed.

## Run

Without a model (about 15 seconds; shows install, configuration and the gate that refuses to seal an empty project):

```sh
sh scripts/run_demo.sh ~/forge-c-hi-demo
```

With the models (author and inspector on the two requirement stages; run 6 took 5 passes and about 60 minutes of
model time):

```sh
sh scripts/run_demo.sh ~/forge-c-hi-demo --with-models
```

The same steps by hand are in the README, "How to Run".

## Expected outputs

| Step | Expected | Recorded output |
|---|---|---|
| `hi init` | `DONE`, generic profile, HI-2, 3 inputs | `safety-supervisor/expected_outputs/fresh-project-status-and-seal.txt` |
| `hi seal` before any stage | `BLOCKED`, 2 gaps `STAGE-MISSING` (exit 1) | same file |
| First conductor pass | often `BLOCKED` on open points the needs leave open; never an invented value | run evidence in the repository: `specs/023-high-integrity-vmodel-skills/evidence/us1-p1-demo/` |
| After the open points are answered | `sys-req` and `sw-req` `ACCEPTED`, every gate PASS | same |
| `hi gate`, `hi trace`, `hi seal` on the accepted project | all PASS, seal `READY_FOR_OFFLINE_REVIEW` with 0 gaps | `safety-supervisor/expected_outputs/accepted-gates-and-seal.txt` |

**Success criteria:** every gate verdict is PASS, FAIL or NOT_RUN from a deterministic check; no requirement holds a
value the inputs do not give; the seal is READY only with zero gaps.

## Reset

Delete the demo folder and run the script again. The demo never writes outside its folder.

## Fallback if the live run fails

- Model accounts at their limit, or no network: run without `--with-models` and show
  `expected_outputs/accepted-gates-and-seal.txt` (a terminal capture of the accepted project's gates and seal).
- The recorded model runs, pass by pass, with every workproduct, gate and inspection, are in the repository under
  `specs/023-high-integrity-vmodel-skills/evidence/us1-p1-demo/`.
- There are no screenshots: the run view used during recording shows private host details.
