# forge-c-hi: high-integrity V-model skills for coding agents

| | |
|---|---|
| Artifact | `forge-c-hi` 0.1.4, APM package: 23 agent skills, 4 agents, 4 prompts, 1 hook, 1 instruction set, 1 MCP server |
| Capability | Proposed, to be matched to the catalogue's names: embedded and safety-critical software engineering; sub-capability: requirements engineering and V-model verification and validation |
| Industry | Transversal. Shipped profiles: generic (ISO/IEC/IEEE 29148 quality), ISO 26262, IEC 61508, Automotive SPICE 4.0; others from a template |
| Agents | Run with Claude Code and Codex; installs for GitHub Copilot, Kiro, Cursor and other APM targets (not yet run there) |
| Dependencies | Python 3.10+ (standard library only), git, APM 0.37+, one coding-agent CLI; optional poppler, gcc, cppcheck, gcovr, Renode |

**forge-c-hi makes coding agents write requirements for safety software in a form a reviewer can check.** An author
writes them with a skill; an **independent inspector** (another session and another model; from level HI-3 another model family) judges them; **deterministic
gates** check wording, sources and coverage without a model; every gap in the inputs becomes a **question for a
person** instead of a guess; and the result is a hashed **review package** that is READY or BLOCKED, with a ReqIF 1.2 export
for requirements tools such as DOORS, Polarion or Jama (structure tested; not yet imported into one).

**Shown end to end** (on one fictional product and one driver): system and software requirements, from natural-language
needs or from a vendor reference manual, with two-way traceability. **Experimental:** the same pattern for architecture, design, code and verification down and up
the V-model; those skills are included and have run, but a full cycle has not been completed.

## See it in 10 seconds, without a model

```sh
git clone --branch forge-c-hi-v0.1.4 https://github.com/jnsagai/forge-c.git && cd forge-c/packages/forge-c-hi
python3 scripts/demo_no_model.py /tmp/forge-c-hi-demo
```

It takes the project the package produced in run 6 (15 needs, 93 system and 104 software requirements, accepted),
breaks it five ways, shows the gates catching each one, then seals it READY again, exports ReqIF and writes a review
report. It ends with the 12 questions the models actually asked on a fresh five-need example (recorded), instead of
guessing values ([screenshot](https://github.com/jnsagai/forge-c/blob/forge-c-hi-v0.1.4/specs/023-high-integrity-vmodel-skills/evidence/demo/report.png)).

![The no-model demo](docs/images/demo-no-model.svg)

**And live, with a model (under a minute of model time):** `python3 scripts/demo_live.py /tmp/forge-c-hi-live` makes
one author call through your logged-in Claude Code on the five-need example, runs the gates, and shows the questions
the model asked instead of guessing. A recording of a real run:

![The live demo](docs/images/demo-live.svg)

## The problem, and who it is for

Coding agents write requirements quickly, but in regulated domains speed is not the bottleneck: every requirement must
be precise, trace to its source, be reviewed by someone independent, and be backed by evidence that the checks ran. A
single prompt leaves contradictions and gaps for the human reviewer to find, and nothing a reviewer can verify later.

For embedded and safety software engineers who use coding agents (automotive and industrial profiles ship; other
domains through the profile template);
for quality, safety and process engineers who need reviewable evidence; for teams adopting agentic engineering under
ISO 26262, IEC 61508, Automotive SPICE or a similar standard.

## Measured impact

Three pairs of requirement sets, each written from the same inputs by the same author model: one call with a carefully
written prompt, and the package's accepted output. Judges looked at all six sets fresh ([docs/impact.md](docs/impact.md)).
Requirements with a blocking or major defect, per 100:

| Judge | One call, carefully written prompt | forge-c-hi |
|---|---|---|
| GPT-6.1 Terra with the package's checklist (run 6 pair only) | 23.7 | **4.3** |
| GPT-6.1 Terra with a neutral reviewer prompt | 19.3 | **6.4** |
| Claude Opus with the package's checklist | 29.6 | **16.1** |
| **Claude Opus with a neutral reviewer prompt** | **21.5** | **19.5** |

**How to read it, honestly.** Three judge set-ups find clearly fewer defects in the package's sets, but each shares
something with the package: its checklist, or GPT-6.1 Terra, the inspector the package's sets were reworked against.
The cleanest judge, which shares neither, finds about the same. So the package reliably delivers what it enforces: every requirement checked by gates
for wording, sources and coverage (0.0 against 5.1 to 6.2 rule violations per 100), every gap a question, an
independent inspection whose findings must be resolved, and a sealed, verifiable record. A defect reduction that an
independent reviewer would confirm is **not shown yet**; a blind review by a person is prepared for that. The questions
are real work for a person: the run 6 example needed 47 product decisions for 15 needs before its system requirements
were accepted. The package
costs about 25 times the model time of one call. Other results: seeded defects found 91.3 % against 84.8 %, but the
pre-registered class-match target (80 %) was missed; no arm invented numeric values; person time is not measured yet.

## Install and run

```sh
pip install apm-cli==0.37.0
mkdir my-project && cd my-project && git init
apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.4 --target claude,codex   # or copilot, kiro, cursor
EX=apm_modules/jnsagai/forge-c/packages/forge-c-hi/examples/battery-monitor
cp -r "$EX/needs" . && python3 .claude/skills/hi-gates/scripts/hi.py init --from "$EX/hi-project.example.json"
git add -A && git commit -qm set-up
python3 .claude/skills/hi-conductor/scripts/conduct.py --stage sys-req      # author, gates, inspection, rework
python3 .claude/skills/hi-gates/scripts/hi.py --human status                # BLOCKED on questions, or ACCEPTED
```

Answer the questions in `needs/product-decisions.md`, run the conductor again, then `hi seal`, `hi export` and
`scripts/render_report.py .`. Or work **assisted** in your agent with the prompts `hi-start`, `hi-stage`, `hi-inspect`
(in a new session) and `hi-seal`. No API key is needed: each role runs through your own logged-in agent CLI.
On AWS: a `kiro` preset runs Kiro headless, and Claude Code can reach Claude through Amazon Bedrock (both documented,
neither run yet; [docs/deployment.md](docs/deployment.md#on-aws)).

**Inputs:** needs (`STK-...`) and constraints (`CON-...`) in Markdown, or your own copy of a reference manual (cited by
section and page, never quoted). **Outputs:** `hi/<stage>/requirements.json`, gate and inspection records,
`hi/trace-matrix.md`, `hi/packages/<id>/` (hashed review package), `requirements.reqif` or `.csv`. **Parameters:**
standard profile, integrity level, harness and model per role, in `.hi/project.json` via `hi init`.

Full guide (configuration, supported models, examples, troubleshooting): [docs/guide.md](docs/guide.md). Architecture:
[docs/architecture.md](docs/architecture.md). Deployment and Kiro: [docs/deployment.md](docs/deployment.md).

## Examples

| Example | Shows | Recorded result |
|---|---|---|
| `examples/safety-supervisor` | 15 loose needs to system and software requirements | ACCEPTED in 5 passes, 93 + 104 requirements, 98 inspector findings resolved, sealed READY |
| `examples/safety-supervisor/accepted` | that accepted project, for the no-model demo | gates PASS, seal READY |
| `examples/iwdg-driver` | driver requirements from a vendor reference manual you supply | 51 requirements, 73 page citations all resolving, sealed READY |
| `examples/battery-monitor` | 5 needs, for a person answering the questions | first pass BLOCKED on questions; person run pending |

## Trust and limits

- Roles write only in their stage's scope; no agent tool call may write gate evidence, in any mode; the inspector is
  read-only; inputs and model output are data, never instructions; no secret is needed
  ([docs/security.md](docs/security.md)).
- **Not a certification tool.** Packages are `READY_FOR_OFFLINE_REVIEW` or `BLOCKED`, input for qualified people.
  A sealed package can be signed with an SSH key (`scripts/sign_package.sh`) so reviewers can check who sealed it.
  Standards are cited by clause id only; no standard or vendor text is included.
- Inspection is not proof: two timing defects in run 6's accepted requirements were found only by later stages.
- The full V-model cycle has not been completed; the local-model preset and Kiro have not run with a model; the
  example's product decisions were written by Claude ([docs/limitations.md](docs/limitations.md)).

Testing: `sh scripts/validate_package.sh` runs the test suite (fake model harness, no cost), 14 behaviour cases and the
publish check ([docs/evaluation.md](docs/evaluation.md)).

## Team and licence

Built by the Forge-C project (GitHub `jnsagai`) for the Capgemini Global Agentic Engineering Hackathon 2026, with
Claude Code and Codex as coding agents. Apache-2.0, see [LICENSE](LICENSE). It is the portable form of
[Forge-C](https://github.com/jnsagai/forge-c/blob/forge-c-hi-v0.1.4/README.md), an open-source software factory for embedded safety software.
