# C2a.3a Goldfish source review

The reviewer was a fresh `egm-codebase-details` reviewer with Read/Grep/Glob only. It received the task, the contract section, the changed files and the supporting modules, and was not told the author's conclusions.

## Review of `455b9703`: HOLD (0 Blockers, 1 Major, 5 Nits)

**What the reviewer confirmed:**
- **Code matches the contract:** every source change follows revision 3, including signatures, check order, refusal placement relative to the pre-registration row, the registration key and type checks, the capture recheck, exception mapping and file limits.
- **Authority comes only from the original:** no path takes authority from the candidate copy.
- **Ordinary paths are unchanged:** ordinary CPU, GPU and unbound work behave as before.
- **Restores are complete:** each case's restore and positive re-run is complete.

**Findings:**
- **Major:** the P3 path-shape guard (grandparent `D/revisions`, final name `workspace`) had no isolated case.
- **Nits:**
  - P4 overlaps check 2;
  - K3 overlaps check 4;
  - the rework branch was a bare `else`;
  - the umask assumption is undocumented;
  - imports sat outside the mapped `try`.

## Verification of `a0b186e6`: RESOLVED (no new Blocker or Major)

The new `p3-outside-revisions` and `p3-not-named-workspace` cases each fail first on, and only on, the corresponding guard. Both restore fully and reach `prepare_sender`. The 26-case count matches both assertions.

**New Nits:**
- a stale "24 cases" comment;
- a failed setup rename can mask its own error in `finally`;
- a weakened `ws.parent.parent.name == "revisions"` guard would not be detected.

These Nits and the earlier P4/K3 overlaps are accepted residuals. They do not change behaviour. The qualified commit is kept unchanged.
