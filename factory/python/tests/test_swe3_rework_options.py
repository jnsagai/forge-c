import json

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


def test_author_checkoff_binds_the_candidate_and_selects_an_exact_changed_excerpt(tmp_path):
    item = "USPEC-HAL-10-01002"
    original = {"statement": "Handle NULL.", "oracle": "Observe the assertion handler."}
    fixed = "Assert when the non-null handle has an invalid Instance."
    before = {"operations": {}, "views": {}, "items": {item: original}}
    save(tmp_path / "workproducts/SWE.3/operation_interfaces.json", {
        **before, "items": {item: {**original, "statement": fixed}},
    })
    baseline = "4c605d72db68" * 5 + "ff00"
    evidence = {"baseline": baseline, "summary": {"compile": {"status": "PASS"}, "delivered_checks": {}}}
    finding = {"finding_id": f"items/{item}/IQ-02"}
    plan = {"action": "USPEC", "target": item}
    stamp = {"baseline": "frozen-parent"}

    class Author:
        def perform(self, role, task, prompt, sources, schema, verify, **kwargs):
            assert role == "author" and task.startswith("complete-checklist-")
            reported = json.loads(next(s["text"] for s in sources if s["path"] == "verified-tools"))
            assert reported["baseline"] == baseline
            assert kwargs["repair"] == {**stamp, "verified_candidate": baseline}
            assert "verified_baseline" not in schema["properties"]
            excerpts = json.loads(next(s["text"] for s in sources if s["path"] == "exact-corrected-excerpts"))
            assert excerpts == {"statement": fixed}
            assert schema["properties"]["corrected_excerpt_ref"]["enum"] == ["statement"]
            answer = {"authority": "Delivered HAL implementation", "corrected_excerpt_ref": "statement",
                      "observed_result": "Invalid-instance assertion is described.", "protected_evidence": "Only this item changed."}
            rejected_quote = "Actual corrected artifact: " + fixed + " The prior statement was: Handle NULL."
            assert verify({**answer, "corrected_excerpt_ref": rejected_quote})
            assert verify({**answer, "corrected_excerpt_ref": "oracle"})
            assert not verify(answer)
            return {"receipt_sha256": "bound-checkoff-receipt"}

    assert rework.self_check(Author(), plan, finding, before, tmp_path, tmp_path, evidence, stamp) == "bound-checkoff-receipt"
