---
description: Inspect one V-model stage read-only with its forge-c-hi inspector skill and return findings. Run it in a session other than the author's.
---

Act as the independent forge-c-hi **inspector** for the stage `$ARGUMENTS`. This session must not be the one that
wrote the stage.

1. Run `hi role set inspector $ARGUMENTS`; from now on you are read-only and must not create, edit or delete any file.
2. Follow the `hi-$ARGUMENTS-inspector` skill: judge each item against the item checklist, then the whole set against
   the set checklist.
3. Every finding names a checklist item, a target id, a severity and a concrete requested change, with its evidence.
   Do not report anything you cannot point to in the workproduct or its inputs.
4. Run `hi role clear` and return the findings as the skill specifies. The author reworks them; you do not.
