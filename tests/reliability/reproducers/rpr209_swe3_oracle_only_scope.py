"""Reproduce editable requirement fields when an inspector assigns only the oracle."""

from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_rework as rework, swe3_vendor as vendor
from forge_factory.lrtx.swe3_tasks import save


SIGNATURE = "a SWE.3 oracle-only finding offers broader repair actions than the assigned field"


def affected(family, check, label):
    uid, item_id = "SWU-HAL-03", "USPEC-HAL-03-01001"
    operation = f"HAL_{family}_Start"
    item = {"operation": operation, "unit": uid, "statement": f"The {operation} function shall keep the register unchanged.",
            "oracle": "Verify that the register changed.", "authority": "Delivered C.", "requirements": ["SWR-003"]}
    order = {"units": [{"id": uid, "operations": [{"operation": operation}]}]}
    finding = {"group": "items", "scope_id": item_id, "target": f"{item_id} {label}", "work_product": "USPEC",
               "check": check, "required_action": "Observe that the register did not change."}
    with TemporaryDirectory() as temporary:
        workspace = Path(temporary)
        save(workspace / vendor.REPORT, {"applicable": False})
        save(workspace / "workproducts/SWE.3/operation_interfaces.json", {
            "items": {item_id: item}, "operations": {operation: {"id": uid}}, "views": {},
        })
        bundle = {"manifest": {"code_mode": "READ_ONLY"}}
        _, actions = rework.inputs_for(workspace, order, finding, bundle)
        _, ambiguous = rework.inputs_for(workspace, order, {**finding, "target": f"{item_id} statement and oracle"}, bundle)
    assert ambiguous["CONTRACT"] == {operation}
    assert actions["USPEC"] == {item_id} and actions["DECISION"] == {rework.gate.REPORT}
    return {kind for kind in actions if actions[kind]} != {"USPEC", "DECISION"}


if __name__ == "__main__":
    observations = [affected("TIM", "IQ-02", "oracle"), affected("SPI", "IQ-06", "oracle field")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
