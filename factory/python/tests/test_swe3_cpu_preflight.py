"""Exercise source-context parity in the background checkpoint reader."""

import pytest

from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import swe3_tasks as tasks


@pytest.mark.parametrize("module, issue", [("Serial", ""), ("Counter", "SWE3_USPEC_FIXTURE:unsupported effect")])
def test_cpu_preflight_uses_the_same_support_as_native_validation(tmp_path, monkeypatch, module, issue):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    import swe3_cpu_preflight as preflight

    operation = f"HAL_{module}_Reset"
    unit = {"id": "SWU-HAL-01", "component": f"HAL_{module}", "operations": [{"operation": operation}]}
    order = {"order_sha256": tasks.identity(module), "architecture": "/fixture/design", "source": "/fixture/source",
             "input_receipt": tasks.identity("input-" + module), "units": [unit]}
    detail = tmp_path / "detail"
    bare = {"path": f"{module.lower()}.c", "locator": operation}
    actual = {**bare, "support": [{"path": "config.h", "locator": "RESET_GUARD"}]}
    bundle = {"handoff": {"receipt_sha256": order["input_receipt"]}, "catalog": {operation: bare}}
    scope = f"{unit['id']}-{operation}"
    step = "operation-specifications"
    item = {"statement": "Apply the reset guard.", "authority": "config.h#RESET_GUARD"}
    body = {"order": order["order_sha256"], "scope": scope, "step": step,
            "evidence": {"answer": {"items": [item]}}}
    tasks.save(detail / "stages" / f"unit-{scope}-{step}.json", {**body, "sha256": tasks.identity(body)})
    monkeypatch.setattr(preflight, "load_order", lambda _detail: order)
    monkeypatch.setattr(preflight.phase, "open_sources", lambda *_paths: bundle)
    monkeypatch.setattr(preflight.design, "plantuml_jar", lambda: None)
    monkeypatch.setattr(preflight.design, "operation_sources", lambda *_args: {"code": actual})
    checked = []

    def authority(selected_bundle, selected_operation, selected_item, selected_code):
        assert (selected_bundle, selected_operation, selected_item, selected_code) == (bundle, operation, item, actual)
        checked.append(selected_operation)
        return []

    monkeypatch.setattr(preflight.design, "specification_authority_issues", authority)
    monkeypatch.setattr(preflight.design, "specification_behavior_issues", lambda *_args: [issue] if issue else [])
    output = tmp_path / "proofs"
    report = preflight.preflight(detail, output, 2)
    assert report["result"] == ("FINDINGS" if issue else "PASS")
    assert report["rows"][0]["issues"] == ([f"1:{issue}"] if issue else [])
    assert report["model_calls"] == 0
    assert preflight.preflight(detail, output, 2) == report
    assert checked == [operation]
