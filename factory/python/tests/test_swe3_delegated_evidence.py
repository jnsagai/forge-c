import hashlib
import json

import pytest
from forge_factory.lrtx import swe3_design as design
from forge_factory.lrtx import swe3_review as review
from forge_factory.lrtx import swe3_tasks as tasks


@pytest.mark.parametrize("peripheral", ["COUNTER", "SERIAL", "CONVERTER"])
def test_uspec_callee_evidence_is_same_file_cited_and_directly_called(tmp_path, peripheral):
    path = "driver.c"
    operation = f"HAL_{peripheral}_Configure"
    helper = f"{peripheral}_PORT"
    body = f"""void {operation}(Registers *target)
{{
    {helper}1_Configure(target);
    {helper}2_Configure(target);
    {peripheral}_Uncited(target);
}}
"""
    delivered = body + "\n".join(
        f"static void {name}(Registers *target) {{ target->CTRL = saved_value; }}"
        for name in (f"{helper}1_Configure", f"{helper}2_Configure", f"{helper}3_Configure", f"{peripheral}_Uncited")
    )
    (tmp_path / path).write_text(delivered)
    digest = hashlib.sha256(delivered.encode()).hexdigest()
    bundle = {"source": tmp_path, "catalog": {operation: {"path": path, "sha256": digest, "text": body}}}
    item = {
        "statement": "Keep the original enable value.",
        "oracle": f"Read CTRL and verify ENABLE is set as defined by {helper}x_Configure.",
    }
    evidence = design.specification_callee_evidence(bundle, operation, item)
    assert evidence["path"] == design.DELEGATED_SPECIFICATION_EVIDENCE
    sources = json.loads(evidence["text"])
    assert [row["locator"].split(":")[0] for row in sources] == [f"{helper}1_Configure", f"{helper}2_Configure"]
    assert all(row["path"] == path and row["sha256"] == digest and "saved_value" in row["text"] for row in sources)
    assert design.specification_callee_evidence(bundle, operation, {"oracle": "Read the initial value."}) is None
    assert design.specification_callee_evidence(
        bundle, operation, {"oracle": f"Verify that {helper}x_Configure is called."},
    ) is None
    assert design.specification_callee_evidence(
        bundle, operation, {"oracle": f"Read STATUS and verify DONE is set after {helper}x_Configure."},
    ) is None


def test_delegated_evidence_refreshes_behavior_and_preserves_independent_criteria(monkeypatch):
    base = tasks.source("delivered-C", "Configure(handle);")
    callee = tasks.source(design.DELEGATED_SPECIFICATION_EVIDENCE, {"change": "restores the entry value"})
    checks = [(f"IQ-{index:02d}", f"Criterion {index}") for index in range(1, 13)]
    previous = {key: {"receipt": f"previous-{key}"} for key, _ in checks}
    refreshed = {"receipt": "fresh-IQ-02"}

    def inspect(_runner, _scope, rows, evidence, *, receipt_only=False, guided=False, **kwargs):
        if receipt_only:
            if guided and evidence == [base]:
                return previous.copy()
            return None
        assert guided and evidence == [base, callee] and kwargs["first"] == 96
        assert rows == [("IQ-02", "Criterion 2")]
        return {"IQ-02": refreshed}

    monkeypatch.setattr(review, "inspect", inspect)
    result = review.inspect_specification(None, "USPEC-HAL-01-00001", checks, [base, callee], guided=True)
    assert result == {**previous, "IQ-02": refreshed}


def test_delegated_behavior_pass_must_cite_the_callee():
    base = tasks.source("delivered-C", "Configure(handle);")
    callee = tasks.source(design.DELEGATED_SPECIFICATION_EVIDENCE, {"text": "CCER = saved_value;"})

    class Inspector:
        def perform(self, role, task, prompt, evidence, schema, verify, **kwargs):
            assert role == "inspector" and "cited callee definitions" in prompt
            row = {
                "status": "PASS", "reference": "E01", "quotation": "Configure(handle);",
                "evaluation": "The original register value is restored.",
                "action": "", "target": "", "classification": "NONE", "work_product": "NONE",
            }
            assert verify({"IQ-02": row}) == [
                "SWE3_REVIEW_DELEGATED_EFFECT:IQ-02:cite the delivered callee that supports the effect",
            ]
            row.update(reference="E02", quotation="CCER = saved_value;")
            assert not verify({"IQ-02": row})
            return {"answer": {"IQ-02": row}, "receipt_sha256": "independent-receipt"}

    result = review.inspect(Inspector(), "USPEC-HAL-01-00001", [("IQ-02", "Verify behavior")], [base, callee])
    assert result["IQ-02"]["reference"] == "E02"
