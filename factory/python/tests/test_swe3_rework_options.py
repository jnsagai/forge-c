from forge_factory.lrtx import swe3_rework as rework, swe3_vendor as vendor
from forge_factory.lrtx.swe3_tasks import save


def test_documentation_findings_cannot_offer_unqualified_vendor_edits(tmp_path):
    uid, item = "SWU-LL-13", "USPEC-LL-13-02001"
    counter_case, inline = vendor.OPERATION, "LL_TIM_EnableCounter"
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", {
        "operations": {counter_case: {"id": uid}, inline: {"id": uid}},
        "items": {item: {"unit": uid, "operation": inline}}, "views": {},
    })
    order = {"units": [{"id": uid}]}
    finding = {"scope_id": uid, "group": "units", "work_product": "CODE"}
    bundle = {"manifest": {"code_mode": "FIX_ALLOWED"}}
    hardware = tmp_path / vendor.REPORT
    save(hardware, {"applicable": False})
    _, allowed = rework.inputs_for(tmp_path, order, finding, bundle)
    assert allowed["CODE"] == set() and allowed["DECISION"] == {rework.gate.REPORT}
    save(hardware, {"applicable": True, "open_divergence": True})
    assert rework.inputs_for(tmp_path, order, finding, bundle)[1]["CODE"] == {counter_case}
    assert rework.inputs_for(tmp_path, order, {**finding, "scope_id": item, "group": "items"}, bundle)[1]["CODE"] == set()
    assert rework.inputs_for(tmp_path, order, finding, {"manifest": {"code_mode": "READ_ONLY"}})[1]["CODE"] == set()
