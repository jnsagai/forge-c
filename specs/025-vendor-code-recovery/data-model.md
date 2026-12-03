# Vendor-code recovery data model

## Work-order selection

The selection belongs to the work order and becomes part of the sealed execution identity. It identifies the target and API scope, the delivered code revision and intake fingerprint, and the applicable datasheet and reference manual. Verification settings carry their own identity. A change to those settings invalidates affected verification records without changing the normative source identity.

## Requirement evidence

A requirement links to a specific manual or datasheet section, or to a bounded function or line range in the frozen delivery. A code-derived software behavior records the scope in which the documents are silent and the observed behavior is established. Source records include a digest, a revision, a locator, and an applicability basis.

## Divergence and correction

A divergence binds one requirement to its documented behavior, the observed behavior, and the affected API, configuration, and original source. A confirmed discrepancy carries the independent failure record used to authorize a defect. A local change binds its actual function-level diff and new fingerprint to that defect. The correction can be verified only when the same check succeeds on the candidate and applicable regression checks pass.

An unresolved document conflict or inconclusive baseline result leaves a pending finding. A missing contract leaves a blocked attempt. A verified correction is eligible for the normal offline review package.
