# forge-c-hi: submission pack (Capgemini Global Agentic Engineering Hackathon 2026)

Draft prepared by Claude for the owner, who submits personally (deadline 2026-12-07 23:59 CET). Items marked
**OPEN** are not done yet.

## 1. The artifact

| | |
|---|---|
| Name | `forge-c-hi`, version 0.1.3 |
| Kind | APM package: 23 skills, 4 agents, 4 prompts, 1 hook, instructions and an MCP server for coding agents |
| Capability (catalogue mapping) | **Owner to confirm against the catalogue's list.** Proposed: embedded and safety-critical software engineering; sub-capability: requirements engineering and V-model verification and validation |
| Industry | Transversal (automotive, industrial automation, rail, medical devices, aerospace, through standard profiles) |
| Install | `apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.3 --target claude,codex` |
| Install link status | Tag `forge-c-hi-v0.1.3` on commit 4ba44fe8, pushed on 2026-12-01. Installed from the link in a clean consumer with an empty home folder for Claude Code, Codex and Kiro: 10 s, `hi --version` 0.1.3, `apm audit` 93 files, no issues; the no-model demo ran from the installed copy and caught every break. Earlier releases v0.1.2 (9e807e4e), v0.1.1 (fb171db6) and v0.1.0 (24d87fff) stay (`evidence/us7-clean-install.md`) |
| Source | `packages/forge-c-hi/` on branch `feat/023-high-integrity-vmodel-skills` of the public repository |
| Capgemini Artifacts Catalogue | **OPEN (T078): publish there and map to at least one capability.** With no internal route, the fallback agreed in the plan is the public GitHub tag link above |

## 2. What to read

| Document | Path |
|---|---|
| README (problem, users, install and run, inputs, outputs, parameters, supported models, prerequisites, benefits, examples, limitations) | `packages/forge-c-hi/README.md` |
| Measured impact, with missed targets reported as missed | `specs/023-high-integrity-vmodel-skills/evidence/impact-report.md` |
| Kiro install (no model call) | `specs/023-high-integrity-vmodel-skills/evidence/us7-kiro-install.md` |
| Demo: terminal capture of the gates and the seal | `specs/023-high-integrity-vmodel-skills/evidence/demo/README.md` |
| Demo: the model runs of the requirement stages (run 6) | `specs/023-high-integrity-vmodel-skills/evidence/us1-p1-demo/README.md` |
| The later V-model stages (attempt 3, not completed) | `specs/023-high-integrity-vmodel-skills/evidence/us4-full-v/README.md` |

## 3. Results in one paragraph

On the fictional Safety Supervisor example, the same independent inspector judged, fresh, a requirement set written
by one carefully prompted call (the package's rules, "ask, do not guess") and the package's accepted set, from the
same inputs: the one-call set still held a blocking defect in 20 of 97 requirements, the package's in 1 of 93.
A good prompt fixes the wording (6.2 against 0.0 rule violations per 100) and asks about as many questions with the
same model (10 against 12), so the package's value is what it leaves for the reviewer, the checks it enforces, and the
sealed, verifiable evidence with a ReqIF export. It costs about 25 times the model time. Seeded-defect detection was
91.3 % against 84.8 %; the pre-registered class-match target (80 %) was missed. Person time is not measured yet.

The full V-model cycle was **not** completed. System requirements through software design were accepted. Unit
verification did not finish because both model accounts ran out. Integration and qualification have results only on an
earlier design. System integration failed once. System qualification never ran.

## 4. Legal and IP acknowledgement

Accepted by the owner on 2026-12-01 as drafted ("go with your recommendation"); the owner submits it.

- The package is released under the Apache License 2.0 (`packages/forge-c-hi/LICENSE`).
- The package and its examples contain no text of any standard (ISO 26262, IEC 61508, Automotive SPICE and others) and
  no vendor reference-manual text. Standards are cited by clause identifier only, and the reference manual by
  document, section and page. Users supply their own copy of a reference manual; it is never redistributed.
- No private benchmark data is included. A publish check (`packages/forge-c-hi/tools/publish_check.py`) scans the
  package for private literals, e-mail addresses, quoted standard or manual text, hidden Unicode and binary documents.
  It passes with 0 violations.
- The example's product decisions are fictional. They were written by Claude on the owner's behalf and are labelled so.
- The package does not certify, qualify or approve anything. Its output is input for an offline review by qualified
  people.
- Third-party tools are used, not bundled: APM, Python, Claude Code, Codex CLI, and optionally poppler, gcc, cppcheck,
  gcovr and Renode. Each keeps its own licence.

## 5. Jury-style review (2026-12-01) and what was done

A cold review by a reviewer playing an AI and embedded CTO on the jury scored the package about 58 of 100 and named
what stops it from winning. What changed:

| Point | Done |
|---|---|
| Impact measured with the package's own rules against a weak prompt | Fair baseline added (same model told the rules: 6.2 and 0.0 violations per 100, 10 questions against 47); values-not-in-inputs proxy (no arm invented numeric values; README claim corrected); tokens and the one measured cost; impact report section 7 |
| Nothing to watch | `scripts/demo_no_model.py` (accepted project, five breaks caught, READY again, 10 s, no model), animated recording, readable HTML report (`scripts/render_report.py`), `hi --human` |
| Kiro and AWS absent | `kiro` harness preset, Kiro throttling handled, Running in Kiro section; run protocol for a machine with Kiro (owner) |
| Promise larger than proof | Pitch narrowed to requirements (proven); later stages labelled experimental |
| No person answered the questions | Five-need example and a timing protocol (owner) |
| Catalogue publication open | Owner |
| Inconsistencies (guard scope, waivers, versions, profile tables, stale rows, "agent evaluation") | Fixed in README and docs |

## 6. Delivery guideline check

Against the hackathon's *Project Delivery Guideline* (received 2026-12-01). The guideline's own rule applies: where
the APM convention differs from its recommended layout, the APM convention is kept (runtime code lives in
`.apm/skills/*/scripts/`, because APM installs skills with their scripts).

| Guideline item | Where | State |
|---|---|---|
| README with the recommended sections (summary to team) | `packages/forge-c-hi/README.md` (one page: card, problem, impact, install and run, examples, limits, team) and `docs/guide.md` (the remaining sections in full) | done |
| `LICENSE`, `.gitignore`, `.env.example` (placeholders only), dependency declaration | package root; `requirements.txt` (no runtime dependency), `requirements-dev.txt` (pinned) | done |
| `apm.yml` and `.apm/` (agents, skills, instructions, hook) | package root | done |
| Agent definitions with role, objective, inputs, workflow, tools, guardrails, output, failure handling, escalation | `.apm/agents/*.agent.md` | done |
| `docs/`: architecture, deployment, security, limitations, evaluation | `packages/forge-c-hi/docs/` | done |
| `scripts/`: setup, run demo, validate package | `packages/forge-c-hi/scripts/` | done; `validate_package.sh` gives VALIDATION PASS |
| Unit and integration tests | `tests/` (481 test cases, all passing; split by level in `docs/evaluation.md`, files not moved) | done |
| 5–15 evaluation cases with recorded results | `tests/evaluation/cases.json`, `scripts/run_evaluation.py`; 14 of 14 PASS | done |
| `examples/demo_scenario.md`, inputs, expected outputs, reset, fallback | `packages/forge-c-hi/examples/` | done; fallback is a terminal capture, no screenshots or video |
| Clean installation tested | `evidence/us7-clean-install.md` | done for the tag; not with a person new to Forge-C |
| Primary use case end to end | requirement stages: yes (run 6), and the accepted project ships with the package. Later V-model stages are labelled experimental; full cycle: **no** | done for the scoped claim |
| Five-minute demo rehearsed | | **owner** |
| Fallback video | `packages/forge-c-hi/docs/images/demo-no-model.svg` (animated recording of the no-model demo, plays on GitHub and in a browser), `evidence/demo/report.png` | done (no voice-over video) |
| Final commit pushed and tagged; commit id recorded | tag `forge-c-hi-v0.1.3`, commit 4ba44fe8 | done |
| Asset Engine / required repository | T078 | **open** |
| Points the guideline asks to confirm (APM folder convention, archive, form fields, Kiro CLI) | | **owner** |

## 7. Checklist before submitting

- [x] Tag `forge-c-hi-v0.1.0` pushed and installed from a clean consumer (T077; T076 partly)
- [ ] Published in the Capgemini Artifacts Catalogue and mapped to a capability (T078), or the GitHub tag link as the fallback
- [x] Legal and IP text above confirmed by the owner
- [x] New tag `forge-c-hi-v0.1.3` (4ba44fe8) with the jury-review changes (no-model demo, fair-baseline impact, Kiro preset)
- [ ] Five-minute demo rehearsed by the owner (`packages/forge-c-hi/examples/demo_scenario.md`; the live part is
      `python3 scripts/demo_no_model.py /tmp/demo`, about 10 seconds, no model)
- [ ] Capability confirmed against the catalogue's list (README card, "Proposed")
- [ ] Kiro run on a machine with Kiro (`evidence/kiro-run/PROTOCOL.md`, about 30 minutes)
- [ ] Timed run by a person answering the questions (`evidence/person-timed/PROTOCOL.md`, about 30 minutes)
- [ ] Submission form filled in by the owner, with the install link and this pack
