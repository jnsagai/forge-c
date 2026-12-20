# Data model
- StagedOrder: work_order, upstream_receipt, baseline, profile and role identity, inventory, fixed ten stage scopes, order_sha256. Immutable after intake.
- TestSpecification: stable UT ID and exact linked SWU/USPEC/SWR, objective, technique, typed preconditions, steps with action and expected assertions, postconditions, cleanup action, oracle authorities, environment and applicability. Its exact bytes are hashed and reviewed.
- VerificationReceipt: bound order, stage, scope, result, evidence path+digest and its own canonical receipt digest.
- StageStatus: work order, bound order digest, stage, actual state and observation timestamp.
- VerificationExport: same approved specification records and trace links, stable external IDs and execution configuration; production import mapping is separate.
