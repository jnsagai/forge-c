import json

import pytest
from forge_factory.lrtx import swe3_review as review
from forge_factory.lrtx import swe3_tasks as tasks
from forge_factory.lrtx.swe3_disposition import inspector_records


def test_focused_inspection_retains_valid_checks_and_independent_findings_across_orders(tmp_path, monkeypatch):
    def order(name, prev):
        root = tmp_path / name / "detailed-design"
        data = {
            "work_order": name,
            "input_receipt": "architecture",
            "profile_sha256": "profile",
            "previous": str(prev) if prev else None,
        }
        tasks.save(root / "order.json", {**data, "order_sha256": tasks.identity(data)})
        return root

    first = order("WO-FIRST", None)
    runner = object.__new__(tasks.TaskRunner)
    runner.ws, runner.run, runner.previous = first.parent, first, None
    runner.context, runner.gateway = 262144, "http://127.0.0.1"
    runner.roles, runner.intake = {"inspector": "independent-fixture"}, {}
    monkeypatch.setattr(tasks.structured, "skill", lambda _: {"sha256": "independent-skill"})

    def packet(**kw):
        return {**kw, "input_hash": tasks.identity(kw), "accounting": {"estimated_prompt_tokens": 400}}

    monkeypatch.setattr(tasks.structured, "packet", packet)
    monkeypatch.setattr(tasks.structured, "semantic_key", lambda p: p["input_hash"])
    good = {
        "status": "PASS",
        "reference": "E01",
        "quotation": "the actual return value",
        "evaluation": "Observable return.",
        "action": "",
        "target": "",
        "work_product": "NONE",
        "classification": "NONE",
    }
    bad = {
        **good,
        "status": "FINDING",
        "quotation": "invented citation",
        "evaluation": "The alternate branch lacks an oracle.",
        "action": "Specify its observable status.",
        "target": "USPEC-X",
        "work_product": "USPEC",
        "classification": "TECHNICAL",
    }
    calls = []

    def inspector(p, **kwargs):
        calls.append(p["task"])
        assert p["role"] == "swe3-inspector"
        if p["task"] == "inspect-USPEC-X-1":
            return {"errors": [], "doc": {"IQ-01": good, "IQ-02": bad}}
        assert list(p["output_schema"]["properties"]) == ["IQ-02"]
        menu = json.loads(next(s["text"] for s in p["sources"] if s["path"] == "verbatim-excerpt-menu"))
        selected = next(iter(menu))
        assert menu[selected]["quotation"] == "Observe the actual return value during the alternate branch."
        return {"errors": [], "doc": {"IQ-02": {
            "decision": "FINDING/TECHNICAL/USPEC", "evidence": selected, "verbatim": "",
            "evaluation": bad["evaluation"], "action": bad["action"], "target": bad["target"],
        }}}

    monkeypatch.setattr(tasks.structured, "call", inspector)
    source = tasks.source("contract", "Observe the actual return value during the alternate branch.")
    args = ("USPEC-X", [("IQ-01", "observable"), ("IQ-02", "complete")], [source])
    decisions = review.inspect(runner, *args)
    roles = {"roles": runner.roles}
    records = inspector_records(first, roles)
    assert len(calls) == 2 and len(records) == 2
    assert decisions["IQ-01"]["evaluation"] == good["evaluation"]
    assert decisions["IQ-02"]["status"] == "FINDING" and decisions["IQ-02"]["quotation"] == source["text"]
    runner.run, runner.previous = order("WO-NEXT", first), first
    assert review.inspect(runner, *args) == decisions and inspector_records(runner.run, roles) == records and len(calls) == 2
    raw = next((runner.run / "unverified-tasks/inspect-USPEC-X-1").glob("*.json"))
    changed = json.loads(raw.read_bytes())
    changed["answer"]["IQ-01"]["evaluation"] = "altered"
    tasks.save(raw, changed)
    with pytest.raises(ValueError, match="CHANGED"):
        inspector_records(runner.run, roles)


def test_focused_decision_binds_evidence_and_finding_fields_without_changing_the_judgment():
    excerpt = "USPEC-X refines the requirement SWR-007."
    refs = {"E10": excerpt}
    token = f"E10#{tasks.identity(excerpt)[:12]}"
    menu = {token: {"reference": "E10", "quotation": excerpt}}
    schema = review.focused_schema(refs, menu)
    passing = {"decision": "PASS", "evidence": token, "verbatim": "", "evaluation": "Trace confirmed.", "action": "", "target": ""}
    assert not tasks.structured.validate(passing, schema)
    assert review.resolved_quote(passing, menu) == {
        **menu[token], "status": "PASS", "classification": "NONE", "work_product": "NONE",
        "evaluation": "Trace confirmed.", "action": "", "target": "",
    }
    decorated = {**passing, "evidence": f"{excerpt} ({token})"}
    assert tasks.structured.validate(decorated, schema)
    with pytest.raises(ValueError, match="unknown evidence"):
        review.resolved_quote(decorated, menu)
    with pytest.raises(ValueError, match="verbatim"):
        review.resolved_quote({**passing, "verbatim": "different text"}, menu)
    with pytest.raises(ValueError, match="action and target"):
        review.resolved_quote({**passing, "action": "Repair a missing trace."}, menu)
    assert tasks.structured.validate({**passing, "decision": "PASS/TECHNICAL/USPEC"}, schema)
    custom = {**passing, "evidence": "E10", "verbatim": "refines the requirement"}
    assert review.resolved_quote(custom, menu)["quotation"] in refs["E10"]
