## What this proposes

Forge-C would coordinate protection, recovery, configuration, optimization and learning through existing controls. The first implementation increment would qualify EXP-001 in an isolated CPU lab, comparing equivalent work orders that differ by one Author instruction and measuring all attempts through independent disposition. A separate heterogeneous workstream would validate optional deterministic preflight and, with additional authorization, measure whether it improves accepted work on a production-equivalent GPU. Experiment results would support offline review, with runtime admission handled separately.

## How the existing system works, per this document

The native work-order workflow produces sealed checkpoints and artifacts. The Author drafts the work, the independent Inspector judges it, and deterministic gates contribute to final acceptance. The supervisor and AFO conductor control operations and resource access. Existing proposal, job, comparison, CRE, CAPA and knowledge mechanisms record decisions and evidence, while a separately developed optional preflight path can supply matching advisory evidence to the Inspector.

## Findings

The native fresh-context Comprehension Goldfish completed Stage 6 against SHA-256 `f141be3462467374ee967487fff14ba147f56283d45355e53071b0584d6e566b`. The reviewer used the target alone, with no external context or standard.

- **C6-M1 — Major. Overview and Alternatives Considered, “CPU model authoring or repair as the first product work type.”** “The first increment will qualify a CPU experiment” introduces EXP-001, which changes an Author instruction. “The owner's first experiment keeps the product intervention deterministic” appears to describe the separate HET preflight experiment. Identify which first increment changes an Author prompt and which changes deterministic evidence preparation.
- **C6-M2 — Major. Qualification provenance and Detailed Implementation Plan, “Work order and exit conditions.”** The target says to freeze the candidate Git tree and overlay and to run CRE against the candidate and baseline revisions, but leaves unclear if both arms share a tree and which receipt binds CRE verification to the prompt that each arm actually executes.
- **C6-M3 — Major. Goals and Experiment design and acceptance evidence.** The declared Author tokens/time per “independently verified” artifact becomes generated tokens/time per “independently accepted” artifact. Define role-specific numerator, positive acceptance denominator and accounting for retries, stopped cases, rejected artifacts and zero acceptances, together.
- **C6-M4 — Major. Component responsibilities and timescales; Admission and shared resource authority.** The supervisor and conductor own control, but “One controller owns each resource decision” does not assign who grants capacity, claims it and stops an already running job. Identify the controller for each step.
- **C6-M5 — Major. Native artifact boundary and Planned files and contracts for the first approved scope.** The target first calls `run_lane` existing, then says to import it from PR #60. Identify which tree contains the original worker, which has `run_lane`/`inspection_evidence`, and which combines them.
- **C6-N1 — Nit. Corrective evidence.** Define “line CAPA” when distinguishing its ownership and purpose from the CRE CAPA.
- **C6-N2 — Nit. Experiment design and acceptance evidence.** Explain that “R24” is the current native production order rather than assuming the identifier is familiar.
