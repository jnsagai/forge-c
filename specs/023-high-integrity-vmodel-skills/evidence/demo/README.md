# T075: demo capture

## What is here

| File | What it shows |
|---|---|
| `terminal-capture.txt` | The deterministic end of the P1 demo, captured on 2026-12-01: `hi status`, `hi gate sys-req`, `hi gate sw-req`, `hi trace` and `hi seal` on a copy of the accepted run 6 project, with the current package installed. All gates PASS, trace PASS, seal `READY_FOR_OFFLINE_REVIEW` with 0 gaps. |
| `demo_capture.sh` | The script that produced the capture. Run it on any project to repeat it. |

## Where the model part is recorded

This capture makes no model call. When it was recorded, no model could run:

- the author's ChatGPT account limit was reached;
- the OpenAI API credit was used up;
- the Anthropic API credit was used up.

The model part of the demo, with the authors, the inspectors and the open points that blocked the first passes, is
recorded as run evidence rather than as a terminal capture:

- `../us1-p1-demo/run6-pass1-blocked/` to `run6-pass5-accepted/`: the conductor's summary and event log of each pass of
  run 6, and the workproducts, gates and inspections;
- `../us1-p1-demo/README.md`: what each pass found and what it cost.

## How the capture was made

1. The accepted run 6 project was copied to a scratch folder.
2. The installed files were removed and the current package was installed with APM from the local branch.
3. The install was committed in the copy, because the scope gate counts uncommitted files as writes outside the role's
   scope. An earlier attempt without this commit showed both stages BLOCKED on the scope gate, for that reason only.
4. The script was run.

The copy is not part of the evidence. Rerunning the script repeats the capture, apart from the date and the package
name.

## No screenshots

There are no screenshots. The plant-floor view used during the runs shows host details that stay private.
