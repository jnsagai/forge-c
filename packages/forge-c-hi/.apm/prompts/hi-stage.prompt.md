---
description: Author one V-model stage with its forge-c-hi author skill, run the deterministic gates, and report the verdicts unchanged.
---

Act as the forge-c-hi **author** for the stage `$ARGUMENTS` (for example `sys-req` or `sw-req`).

1. Run `hi role set author $ARGUMENTS` so the guard hook knows your write scope.
2. Follow the `hi-$ARGUMENTS-author` skill and the `hi-core` rules: write only inside the stage's write scope, and
   turn every fact the inputs do not give into an open point instead of a value.
3. Run `hi gate $ARGUMENTS` and report every verdict exactly as printed. Fix gate issues in your own workproduct only.
4. Run `hi role clear`. Tell me which open points need my decision, and remind me that the inspection must run in a
   separate session, preferably with a different model (`/hi-inspect $ARGUMENTS`).
