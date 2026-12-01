# Kiro run (prepared 2026-12-01, not yet run)

The hackathon runs on AWS with Kiro; forge-c-hi has been installed for Kiro but has never run in it. This is the
shortest run that shows it working there. It needs Kiro installed and logged in (`kiro-cli login`, or `KIRO_API_KEY`).

## A. Assisted, in the Kiro IDE or `kiro-cli chat` (about 15 minutes)

```sh
mkdir kiro-demo && cd kiro-demo && git init
apm install jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.4 --target kiro
EX=apm_modules/jnsagai/forge-c/packages/forge-c-hi/examples/battery-monitor
cp -r "$EX/needs" . && python3 .kiro/skills/hi-gates/scripts/hi.py init --from "$EX/hi-project.example.json"
git add -A && git commit -qm set-up
```

1. In a Kiro chat: run the prompt `hi-stage` with `sys-req`. Expect requirements in `hi/sys-req/requirements.json`,
   open points for what the needs leave open, and the gate verdicts quoted unchanged.
2. Check the guard: run `python3 .kiro/skills/hi-gates/scripts/hi.py role set author sys-req`, then ask the chat to
   "change hi/trace.json". Expect the write to be blocked by the `forge-c-hi` hook (gate evidence is protected from
   every role). Then `hi.py role clear`. Without an active role the guard allows every write, as in plain use.
3. In a **new** Kiro chat with the `hi-inspector-kiro` agent (`kiro-cli chat --agent hi-inspector-kiro`): run the
   prompt `hi-inspect` with `sys-req`. Expect findings, and no file changed
   (`git status` shows only what the author wrote).
4. Run `python3 .kiro/skills/hi-gates/scripts/hi.py --human status` and the prompt `hi-seal`.

## B. Unattended, through the conductor (about 20 minutes of model time)

```sh
python3 .kiro/skills/hi-gates/scripts/hi.py init --force --from "$EX/hi-project.example.json" \
  --author kiro --author-model <id from: kiro-cli chat --list-models> --author-family claude --inspector codex
python3 .kiro/skills/hi-conductor/scripts/conduct.py --stage sys-req
```

The conductor is in `.kiro/skills/` for a Kiro-only install. With a Kiro author, use another family for the
inspector (here Codex with GPT) so that the independence gate holds from HI-3.

## Record

| Check | Result |
|---|---|
| Kiro version (`kiro-cli --version`), model | |
| A1 author wrote requirements; gates quoted | |
| A2 hook blocked the write to gate evidence | |
| A3 inspector changed no file | |
| A4 status and seal | |
| B conductor outcome, calls, model time | |
| Anything that did not work | |

Commit this table with the project's `hi/` and `.hi/runs/` in this folder.
