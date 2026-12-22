# Forge-C SWE.3 rework kit | Stage 2

**Start with [the Codex prompt](Forge-C-SWE3-Codex-Prompt.md).** The [implementation plan](Forge-C-SWE3-Rework-Plan.md) explains the staged rollout and the inventory profiler. Run these commands from a new, private extraction directory using Python 3.9 or later. No packages, network, GPU, driver source or model are needed for the demo.

```bash
python3 -B -m unittest discover -v
python3 -B demo_stage2.py
```

The demo uses two synthetic driver families. Each has three proposals, an ordinary semantic fallback and a hold on ambiguous evidence. The tests add a third identifier set. It also shows a late local defect returning to its owner, a shared check routed to coordination, and an interface issue requiring general review. The example produces no native decisions. A separate [profiler](swe3_rework_profile.py) reads the archived r31 files when present. The kit contains no proprietary source, runtime credentials or archived finding rows.

## What runs

| File | Purpose |
|---|---|
| `cell_scope.py` | Resolves ownership before rule dispatch and checks the exit inventory for missing closures or unacknowledged transfers. |
| `test_cell_scope.py` | Exercises local ownership, changed scope, blocked cells, late findings and integration handoff. |
| `repair_registry.json` | Three versioned, offline-only rules. Empty qualification references are intentional. |
| `deterministic_repair.py` | Validates pinned inputs and the registry, selects a single rule, transforms a private copy, checks protected fields, emits a proposal and supports exact replay. No model or filesystem writes. |
| `demo_stage2.py` | Constructs synthetic normalized cases and executes the routing examples. |
| `test_deterministic_repair.py` | Tests transformations, refusal paths, source scope, replay and protection of unrelated fields. |
| `test_profile_offline.py` | Tests the retained inventory profiler. If present, `evidence-summary.json` must be the pinned r31 review summary. |

## Run one synthetic case

The following example prints the entire provisional result, including the field patch. The fixture derives its own digests solely for the demo. Production must obtain expected identities and authorization independently from the existing trusted evidence and runtime manifests.

```bash
python3 -B - <<'PY'
import json
from demo_stage2 import example, REGISTRY
from deterministic_repair import canonical, execute, replay, sha
raw = canonical(example("locator", "Custom", "Read_Status", "V2"))
pins = dict(case_sha256=sha(raw), registry_sha256=sha(REGISTRY))
proposal = execute(raw, REGISTRY, **pins)
assert replay(proposal, raw, REGISTRY, **pins)
print(json.dumps(proposal, indent=2))
PY
```

The command-line interface also accepts `--case`, `--registry`, `--case-sha256` and `--registry-sha256`. Those pins cover exact file bytes. `PROPOSED` exits 0, `FALLBACK` exits 1, `HOLD` exits 2, `RETURN_TO_OWNER` exits 3, `COORDINATE` exits 4 and `CROSS_DOMAIN` exits 5. Treat a tool error or an absent response as unavailable evidence. A successful process exit has no acceptance meaning.

## Cell ownership

The reference routes the finding before executing a repair. `LOCAL` continues to deterministic selection. `FALLBACK` means use a different local repair method. `RETURN_TO_OWNER` sends a locally solvable defect found downstream to its producer. `COORDINATE` calls for the earliest shared review. `HOLD` preserves unresolved work. Only `CROSS_DOMAIN` can request final rework. The integration reviewer must acknowledge it and keep it open.

The example consumes a **normalized impact assessment**. The production adapter must derive that assessment from real ownership, permitted writes and transitive dependencies. Recompute it on the actual candidate, including new split children or changed consumers. If scope expands, discard the local proposal for acceptance purposes and route the updated case again.

`cell_scope.audit_exit(owner, revision, inventory, records)` compares a complete, revision-bound inventory keyed by obligation occurrence with independently verified native closure or transfer records. Use `test_cell_scope.py` for the data shape. The caller must verify receipt bodies and populate the inventory independently of the records. The helper treats supplied verification flags as fixture inputs. Missing or stale records remain unresolved. Empty results cannot authorize publication. A real cell stays pending until the native process verifies the reconciliation.

## Boundary with native Forge-C

The example uses a normalized input. `demo_stage2.example()` defines its exact shape. The profiler output is a descriptive summary and cannot be passed to the executor. A native adapter must extract the following data from independently verified records.

| Inputs | Adapter responsibility |
|---|---|
| Cell and impact assessment | Bind current and owner cells, write cells, dependent check cells, domains, impact digest, completeness, freshness, general-review requirement and reason. Verify against the parent and updated candidate. |
| Order, request, parent, inspector receipt, attempt, policy, profile, active state and remaining budget | Check freshness, exact baseline and authority before planning and again before publication. Recover previous patch identities from native history. |
| Finding, scope, field, quote, cause, classification, target and write mask | Derive the precise mechanical defect from the authorized finding, source and item. Treat untrusted classifications and ambiguous evidence as a hold. |
| Catalog, operation, unit, variant, path and original source digest | Bind source identity and ownership. Verify source bytes and locator using the native catalog. Feed only unique, applicable records to proposal generation. |
| Items and dependencies | Preserve all siblings and every other field. Build and verify the full work products in the native isolated workspace. A digest over the example item map covers only that projection. |

The reference uses UTF-8 fixture text and a normalized `path#operation:Lfirst-Llast` locator. It checks bounds and identity against the supplied catalog. It does not parse C or prove that a line range owns a symbol. Native integration must resolve that fact from approved source evidence, hash original bytes without re-encoding and handle each supported source format explicitly. Unavailable proof cannot justify a guess.

## Extend the registry

1. Characterize one recurring cause with positive and near-miss cases. Specify the only writable fields and the evidence needed to prove the edit. Preserve all unrelated fields.
2. Add a reviewed pure operator to the fixed implementation table and a matching versioned descriptor. Do not embed executable code, driver names, arbitrary imports, mutable paths or expressions in rule data. New driver names alone require no operator change.
3. Prove deterministic output, exact change, no further edit on corrected input, identity preservation, negative cases and independent rejection of a deliberately wrong fix. Keep rules without native CRE evidence disabled for production.
4. Store release identity, regression evidence, applicable CAPA, approval scope and historical effectiveness in the existing Forge-C mechanisms. Disable or revert through a newly approved registry revision. Preserve prior versions for replay.
