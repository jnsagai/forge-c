"""Reproduce a specification selecting source cases outside an approved register map."""

from unittest.mock import patch

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 checker accepts named selector cases that reach an excluded register"


def exercise(peripheral):
    operation = f"HAL_{peripheral}_Configure"
    stem = f"{peripheral}_MODE"
    code = {"text": f"""
        switch (mode) {{
        case {stem}_1: handle->Instance->CTRL = 1; break;
        case {stem}_2: handle->Instance->RESERVED = 2; break;
        case {stem}_3: handle->Instance->CTRL = 3; break;
        default: break;
        }}
    """}

    def scoped_map(bundle, op, item, source):
        assert op == operation and source is code
        return ["REGISTER_OUTSIDE_SCOPE:RESERVED"] if item["statement"] == "access RESERVED" else []

    with patch.object(design.swe3_module, "rules", return_value={"register_scope": True}), \
            patch.object(design, "register_map_access_issues", scoped_map):
        def verify(selector, response):
            item = {
                "statement": f"If the operation is called with mode {selector} on an approved instance, "
                             f"then the {operation} function shall {response}.",
                "oracle": "Observe the selected outcome.",
            }
            return design.register_switch_scope_issues({}, operation, item, code)

        range_issues = verify(f"{stem}_1..{stem}_3", "return OK")
        list_issues = verify(f"selector is {stem}_1 or {stem}_2", "execute the selected branch")
        assert not verify(f"{stem}_1", "execute the selected branch")
        assert not verify(f"selector is {stem}_1 or {stem}_2", "reject the invocation")
        for issues in (range_issues, list_issues):
            assert not issues or (len(issues) == 1 and f"for {stem}_2." in issues[0])
        return not (range_issues and list_issues)


cases = [exercise(name) for name in ("COUNTER", "SERIAL", "CONVERTER")]
assert len(set(cases)) == 1
if cases[0]:
    print(f"SYMPTOM_PRESENT:{SIGNATURE}")
    raise SystemExit(1)
print("SYMPTOM_ABSENT")
