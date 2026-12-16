import pytest

from forge_factory.lrtx import swe3_design as design


@pytest.mark.parametrize(
    ("operation", "selector", "stem"),
    [
        ("HAL_TIM_PWM_ConfigChannel", "Channel", "TIM_CHANNEL"),
        ("HAL_SPI_SetTransferMode", "mode", "SPI_MODE"),
        ("HAL_ADC_SelectInput", "input", "ADC_INPUT"),
    ],
)
def test_scoped_register_check_resolves_selector_ranges_to_delivered_cases(
    monkeypatch, operation, selector, stem,
):
    bundle = {}
    source = {"text": f"""
        switch ({selector}) {{
        case {stem}_1: handle->Instance->R1 = 1; break;
        case {stem}_2: handle->Instance->R1 = 2; break;
        case {stem}_3: handle->Instance->R2 = 3; break;
        case {stem}_4: handle->Instance->R1 = 4; break;
        default: break;
        }}
    """}
    monkeypatch.setattr(design.swe3_module, "rules", lambda current: {"register_scope": {"section": "2"}})

    def scoped_map(current, name, item, code):
        assert current is bundle and name == operation and code is source
        return ["REGISTER_OUTSIDE_SCOPE:R2"] if item["statement"] == "access R2" else []

    monkeypatch.setattr(design, "register_map_access_issues", scoped_map)

    def findings(selection):
        item = {
            "statement": f"If the operation is called with {selector} {selection}, "
                         f"then the {operation} function shall return OK.",
            "oracle": "Observe the return code.",
        }
        return design.register_switch_scope_issues(bundle, operation, item, source)

    for separator in ("..", "...", "–", " - "):
        issues = findings(f"{stem}_1{separator}{stem}_4")
        assert len(issues) == 1 and f"for {stem}_3." in issues[0]
    assert not findings(f"{stem}_1..{stem}_2")
    assert not findings(f"{stem}_1..UNKNOWN_4")
    assert not findings(f"{stem}_1..{stem}_7")
    assert not findings(f"is outside {stem}_1..{stem}_4")
    assert not findings(f"{stem}_1..{stem}_4 and the handle is valid for the selected channel")
    assert not design.explicit_switch_range(
        f"If the operation is not called with {selector} {stem}_1..{stem}_4",
        selector, {f"{stem}_{index}" for index in range(1, 5)},
    )


@pytest.mark.parametrize(("operation", "selector", "stem"), [
    ("HAL_TIM_PWM_ConfigChannel", "Channel", "TIM_CHANNEL"),
    ("HAL_SPI_SetTransferMode", "mode", "SPI_MODE"),
    ("HAL_ADC_SelectInput", "input", "ADC_INPUT"),
])
def test_scoped_register_check_follows_an_explicit_dispatch_obligation(
    monkeypatch, operation, selector, stem,
):
    source = {"text": f"""
        switch ({selector}) {{
        case {stem}_1: handle->Instance->R1 = 1; break;
        case {stem}_2: handle->Instance->R2 = 2; break;
        default: break;
        }}
    """}
    monkeypatch.setattr(design.swe3_module, "rules", lambda current: {"register_scope": {"section": "2"}})
    monkeypatch.setattr(
        design, "register_map_access_issues",
        lambda current, name, item, code: ["REGISTER_OUTSIDE_SCOPE:R2"] if item["statement"] == "access R2" else [],
    )

    def findings(selection, response):
        item = {
            "statement": f"If the {selector} selector is {selection} on an approved instance, "
                         f"then the {operation} function shall {response}.",
            "oracle": "Observe the return code.",
        }
        return design.register_switch_scope_issues({}, operation, item, source)

    selected = f"{stem}_1 or {stem}_2"
    issues = findings(selected, "execute the selected branch while preserving the approved register scope")
    assert len(issues) == 1 and f"for {stem}_2." in issues[0]
    assert not findings(f"{stem}_1", "execute the selected branch")
    assert not findings(selected, "reject the invocation")
    assert not findings(selected, "execute no register-access branch")
    assert not findings(selected, "execute the default branch")
    assert not findings(f"not {stem}_2", "execute the selected branch")
