# Qualification for vendor-code recovery

## Existing controls

Run the existing brownfield and functional-level tests from the documented Forge-C Python environment with pinned RCC inputs in the example input directory.

```bash
PYTHONPATH=factory/python python -m pytest -q \
  factory/python/tests/test_brownfield_fix.py \
  factory/python/tests/test_brownfield_frozen.py \
  factory/python/tests/test_brownfield_conformance.py \
  factory/python/tests/test_f020_level_setting.py
python3 tests/spec/validate_design.py
```

These tests passed on the feature's source baseline with the pinned inputs, with 54 test passes and 15 design checks. They cover the existing controls.

## Next TIM admission evidence

Before enabling the new mode, record the results of these controls against a sealed TIM API and the actual scheduled candidate revision.

1. Prepare identical delivered and document inputs with different benchmark settings and with the benchmark removed. The requirements and normative source links match, and the input check accepts the missing benchmark in this mode.
2. Check a document-backed expectation, an API behavior supported by code with silent documents, and an applicable document-to-code disagreement. Require the expected source and a linked finding for the disagreement. Keep disagreement between applicable documents pending.
3. Carry the disputed API through SWE.2 and into the local SWE.3 conformance route. The exact original fails, the narrow authorized correction passes, unrelated behavior remains intact, and applicable regressions pass.
4. Exercise missing conformance evidence, the wrong device revision, and an unrelated source edit. Each case records its own blocked result.
5. Independently verify the CAPA-273 gate for the exact launch and scheduled revisions. After the owner deployer restores the lane and the next order is admitted, verify the sealed mode, actual version, source policy, and phase scope.

**Current native status** Feature 025 is awaiting implementation and qualification. The live checks recorded a required benchmark gate, a SWE.1-only functional phase limit, and the CAPA-273 retry hold.
