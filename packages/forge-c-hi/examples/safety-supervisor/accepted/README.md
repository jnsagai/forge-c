# The accepted Safety Supervisor project (run 6)

This is the project the package produced in run 6, kept as it was accepted on 2026-11-23, so that anyone can inspect it
and run the gates on it without a model.

- `needs/`: the inputs: 15 stakeholder needs, 7 constraints and the product decisions of rounds 1 to 15. The
  decisions are **fictional and were written by Claude** playing the product owner.
- `hi/sys-req/`: governance package (actors, use cases, scope), 93 system requirements, gate results, and every item
  and set inspection round (84 findings plus 56 coverage rows that point at them, all resolved).
- `hi/sw-req/`: 104 software requirements, gates, inspections (14 findings, all resolved).
- `hi/trace.json`, `hi/trace-matrix.md`: the links from each need to its requirements.
- `.hi/`: the project settings and the accepted state the gates compare against. The run event logs and sealed
  packages are not included (so a seal of this copy holds 71 files, against 81 in the original run); they are in the
  repository's evidence folder.

Author Claude Sonnet (Claude Code), inspector GPT-6.1 Terra (Codex CLI), 5 passes, 109 model calls. Try it:

```sh
python3 ../../../scripts/demo_no_model.py /tmp/forge-c-hi-demo
python3 ../../../scripts/render_report.py /tmp/forge-c-hi-demo
```
