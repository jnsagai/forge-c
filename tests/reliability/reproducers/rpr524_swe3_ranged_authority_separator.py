"""A unique, exact ranged owning citation with one lost separator needs bounded source correction."""
import inspect
from forge_factory.lrtx import swe3_design as design

SIGNATURE = "the factory repeatedly reworks an exact owning authority locator whose identifier lost a separator"
f = design.bound_ranged_authority_case
has_bundle = "bundle" in inspect.signature(f).parameters
outcomes = []
for family in ("COUNTER", "SERIAL", "CONVERTER"):
    operation = f"HAL_{family}_Reset"
    alias = f"HAL{family}_Reset"
    code = {"path": "drivers/peripheral.c", "locator": f"{operation}:L10-L14",
            "text": f"int {operation}(void) {{ return HAL_OK; }}"}
    bundle = {"functions": {operation: {}, f"HAL_{family}_Read": {}}}
    draft = {"authority": f"peripheral.c#{alias}:L10-L14", "protected": "unchanged"}
    issues = design.authority_issues(draft, code)
    assert len(issues) == 1
    bound = f(operation, code, draft, issues, bundle=bundle) if has_bundle else f(operation, code, draft, issues)
    expected = {**draft, "authority": f"drivers/peripheral.c#{operation}:L10-L14"}
    outcomes.append(bound == expected and not design.authority_issues(bound, code))
    if not has_bundle:
        continue
    assert not f(operation, code, draft, issues)
    assert not f(operation, code, draft, issues + ["another issue"], bundle=bundle)
    assert not f(operation, code, draft, issues, bundle={"functions": {operation: {}, alias: {}}})
    ambiguous = {**code, "support": [{**code, "locator": f"HAL_{family}Reset:L20-L24"}]}
    assert not f(operation, ambiguous, draft, design.authority_issues(draft, ambiguous), bundle=bundle)
    for citation in (f"elsewhere/other.c#{alias}:L10-L14", f"peripheral.c#{alias}:L11-L12",
                     f"peripheral.c#HAL_{family}_Start:L10-L14"):
        row = {**draft, "authority": citation}
        assert not f(operation, code, row, design.authority_issues(row, code), bundle=bundle)
    case = {**draft, "authority": f"peripheral.c#HAL_{family.lower()}_Reset:L10-L14"}
    assert f(operation, code, case, design.authority_issues(case, code)) == expected
assert len(set(outcomes)) == 1
if not all(outcomes):
    print("SYMPTOM_PRESENT:" + SIGNATURE)
    raise SystemExit(1)
print("SYMPTOM_ABSENT")
