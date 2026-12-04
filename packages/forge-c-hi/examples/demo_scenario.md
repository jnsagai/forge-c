# Demo scenario: Safety Supervisor, from loose needs to a sealed review package

## Story (5 minutes)

| Time | Part | What to show |
|---|---|---|
| 0:00–0:30 | Problem | A coding agent writes 90 requirements in a minute, but nobody can tell which gaps it skipped over, nobody independent has checked them, and nothing proves what was checked. In safety software that review work is the real cost. |
| 0:30–1:00 | Solution | forge-c-hi: an author skill and an independent inspector (another session, another model), deterministic gates, every gap a question for a person, and a sealed review package that is READY or BLOCKED, never "certified". |
| 1:00–2:30 | Live, no model | `python3 scripts/demo_no_model.py /tmp/demo`: the accepted project (15 needs, 93 system and 104 software requirements), then a vague word, an invented requirement, a dropped need, an inspector that tries to edit, and a tampered package. Each is caught; then everything is READY again. About 10 seconds; the recording is `docs/images/demo-no-model.svg`. |
| 2:30–3:15 (live option) | One model call | `python3 scripts/demo_live.py /tmp/live`: five loose needs, one Claude Code author call (about 30 to 50 s), gates PASS, then the questions it asks (charge cut-off temperature, reaction time, what a sensor fault does). Recording: `docs/images/demo-live.svg`. |
| 2:30–3:15 | The review report | Open `hi/packages/report.html` from the demo: 15 of 15 needs covered, 98 inspector findings (66 blocking) all resolved, the trace from each need to its requirements; then `hi/packages/requirements.reqif`, ready for DOORS, Polarion or Jama. |
| 3:15–4:15 | Evidence | Three pairs, four judges: three judge set-ups find clearly fewer defective requirements in the package's sets (for example 6.4 against 19.3 per 100); the most independent one finds about the same (19.5 against 21.5). Say it plainly: the package guarantees what it enforces (gates, questions, independent inspection, sealed evidence); a blind review by a person is prepared to settle the rest. About 25 times the model time. |
| 4:15–5:00 | Close | One package, installed in about 10 seconds; run with Claude Code and Codex, installable for Copilot and Kiro (a Kiro run is the next step). Any standard through profiles, any model per role. Next: a person answering the questions on a real project, the blind review, and the later V-model stages out of experimental. |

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

The gates without any model (about 10 seconds, needs only Python and git; no install):

```sh
python3 scripts/demo_no_model.py /tmp/forge-c-hi-demo
```

Install and configure a fresh project, without a model (about 15 seconds; ends on the gate that refuses to seal an
empty project):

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
| `scripts/demo_no_model.py` | five breaks caught, then READY again, exit 0 | `docs/images/demo-no-model.svg`; checked by `tests/test_demo_no_model.py` |

**Success criteria:** every gate verdict is PASS, FAIL or NOT_RUN from a deterministic check; no requirement holds a
value the inputs do not give; the seal is READY only with zero gaps.

## Reset

Delete the demo folder and run the script again. The demo never writes outside its folder.

## Fallback if the live run fails

- Model accounts at their limit, or no network: the no-model demo needs neither; if even that cannot run, play the
  recording `docs/images/demo-no-model.svg` in a browser and show `specs/023-high-integrity-vmodel-skills/evidence/demo/report.png` in the repository.
- The recorded model runs, pass by pass, with every workproduct, gate and inspection, are in the repository under
  `specs/023-high-integrity-vmodel-skills/evidence/us1-p1-demo/`.
- The accepted project itself is in `safety-supervisor/accepted/`, with its README.
