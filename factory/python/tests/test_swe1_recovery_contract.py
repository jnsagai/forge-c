"""Regression cases for the prospective SWE.1 vendor-recovery contract."""
import json
from copy import deepcopy

import pytest
from forge_factory.common import sha256_bytes
from forge_factory.governance import vendor_recovery as source
from forge_factory.inspection import recovery_findings as repairs
from forge_factory.inspection import recovery_lineage as lineage
from forge_factory.inspection import swe1_progress as progress
from forge_factory.lrtx import review, visit


def test_structured_finding_routes_only_faulty_targets():
    names = {f"SWR-{i:03d}": {"task": "ll" if i < 158 else "dma", "key": str(i)}
             for i in [96, 97, 101, *range(158, 176)]}
    fix = {"targets": ["SWR-101"], "examples": [f"SWR-{i:03d}" for i in range(158, 176)], "group": "ll",
           "category": "atomicity", "action": "Separate the independently callable operations.",
           "closure": "Verify every operation and its effect in the source."}
    message = repairs.encode(fix, "SWR-101 bundles three operations. SWR-158 through SWR-175 are correct.")
    tasks, report = visit.attribute_findings([message], {"swr": names}, "state")
    assert set(tasks) == {"ll"} and repairs.target_keys(tasks["ll"]) == {"101"}
    assert report[0]["examples"] == fix["examples"]
    assert repairs.validate({"repairs": [dict(fix, targets=fix["examples"])], "findings": ["bad"]})
    governance = {**fix, "targets": [], "group": "SET", "category": "source_conflict"}
    owners, _ = visit.attribute_findings([repairs.encode(governance, "Conflicting manual limits")], {}, "state")
    assert set(owners) == {"governance"}


def test_lineage_requires_all_changed_successors_to_pass_and_preserves_unchanged_approvals():
    meta = {"inspection": "I", "checklist": "C", "guideline": "G"}
    old = {**meta, "baseline": "old", "content": {"A": "a", "B": "b"}, "approved": ["A", "B"],
           "material": ["check:02:atomicity:A"]}
    new = {**meta, "baseline": "new", "content": {"A": "a2", "A2": "s", "B": "b"}, "approved": ["A", "B"],
           "material": ["check:03:behavior:B"], "successors": {"old": {"A": ["A", "A2"], "B": ["B"]}}}
    assert progress.comparison(old, new)["regressed"] == ["A"]
    new["approved"].append("A2")
    assert progress.comparison(old, new)["progress"]
    new["successors"]["old"]["A"] = []
    assert progress.comparison(old, new)["regressed"] == ["A"]


def test_lineage_snapshots_are_hash_bound_and_preserve_rows_on_renumber(tmp_path):
    p = tmp_path / lineage.ATTR
    p.parent.mkdir(parents=True)
    row = {"id": "SWR-001", "task": "ll", "key": "toggle", "operations": ["set", "get"]}
    raw = json.dumps({"requirements": [row]}).encode()
    p.write_bytes(raw)
    baseline = {"files": {lineage.ATTR: sha256_bytes(raw)}}
    current = lineage.snapshot(tmp_path, baseline, current=True)
    p.write_text("{}")
    assert lineage.snapshot(tmp_path, baseline) == current
    with pytest.raises(ValueError, match="SNAPSHOT_CHANGED"):
        lineage.snapshot(tmp_path, baseline, current=True)
    before = current["ll|toggle"]
    split = {"ll|set": {**before, "operations": ["set"]}, "ll|get": {**before, "operations": ["get"]}}
    assert lineage.candidates(before, split) == split
    assert not lineage.candidates(before, {"ll|set": split["ll|set"]})


def test_repeat_encoding_preserves_all_attributes_and_resists_marker_collision():
    contents = "".join(f"- **SWR-{k:03d}** Output {k}.\n  - Precondition: The peripheral is enabled.\n"
                       "  - Verification method: test\n" for k in range(50))
    src = {"path": "requirements", "text": contents, "sha256": sha256_bytes(contents.encode())}
    encoded, dictionary = review._compact_requirement_attributes(src)
    bindings = json.loads(dictionary["text"])["lines"]
    assert "".join(bindings.get(line.strip(), line) for line in encoded["text"].splitlines(True)) == contents
    collision = {**src, "text": contents + "  @attr:1\n"}
    assert review._compact_requirement_attributes(collision) == [collision]


def test_document_limit_is_admitted_only_with_its_source_and_a_real_verification_criterion():
    src = {"input_id": "IN-02", "locator": "3.8", "kind": "datasheet", "text": "Maximum latency is 1 ms."}
    row = {"links": [{"kind": "trace", "input_id": "IN-02", "locator": "3.8"}],
           "statement": "The driver shall return within 1000 µs.", "operations": [],
           "verification_criterion": "Measure the elapsed time between the request and its return."}
    assert source.behavior_findings(row, [src]) == []
    wrong = deepcopy(row)
    wrong["statement"] = "The driver shall use no more than 64 B of static RAM."
    assert "RECOVERY_RESOURCE_EVIDENCE" in dict(source.behavior_findings(wrong, [src]))
    wrong = {**row, "verification_criterion": "The test observes the behaviour the statement specifies."}
    assert "RECOVERY_VERIFICATION_INTENT" in dict(source.behavior_findings(wrong, [src]))


@pytest.mark.parametrize("family", ["COUNTER", "SERIAL", "CONVERTER"])
def test_recovered_assertion_obligation_uses_the_selected_build(family):
    operation = f"HAL_{family}_Configure"
    path = "inputs/vendor/config.h"
    header = ("#ifndef VENDOR_CONFIG_H\n#define VENDOR_CONFIG_H\n#ifdef USE_FULL_ASSERT\n"
              "#define assert_param(expr) ((expr) ? (void)0U : assert_failed(__FILE__, __LINE__))\n"
              "#else\n#define assert_param(expr) ((void)0U)\n#endif\n#endif\n").encode()
    rows = {path: {"sha256": sha256_bytes(header)}}
    build = {"delivery": {"build": {"defines": [family]}}}
    configuration = source.selected_no_op_assertion(build, rows, {path: header})
    assert configuration["selected_definition"] == {
        "path": path, "locator": "assert_param:L6-L6", "sha256": rows[path]["sha256"],
        "text": "#define assert_param(expr) ((void)0U)",
    }
    code = {"kind": "vendor_code", "input_id": "IN-06", "locator": f"{operation}:L10-L14", "operation": operation,
            "text": f"void {operation}(int value) {{ assert_param(IS_VALID(value)); }}",
            "assertion_configuration": configuration}
    request = {
        "statement": f"When {operation} is called, the driver shall validate the input, asserting on an invalid parameter.",
        "precondition": "the driver is initialized", "operations": [operation],
        "links": [{"kind": "derive", "input_id": "IN-06", "locator": code["locator"]}],
        "verification_criterion": "Invoke the operation with a value outside the supported range and observe the assertion hook.",
    }
    assert "RECOVERY_ASSERTION_BUILD_SCOPE" in dict(source.behavior_findings(request, [code]))
    assert not source.behavior_findings({**request, "precondition": "the build enables USE_FULL_ASSERT"}, [code])
    assert not source.behavior_findings(request, [{**code, "text": "void fn(void) { assert_failed(0, 0); }"}])
    assert not source.behavior_findings({**request, "statement": "When called, the driver shall configure the valid input."}, [code])
    build["delivery"]["build"]["defines"].append("USE_FULL_ASSERT=1")
    assert source.selected_no_op_assertion(build, rows, {path: header}) is None


def test_split_review_uses_independent_inspector_and_keeps_a_replayable_ledger(tmp_path, monkeypatch):
    from forge_factory.inspection.engine import Store

    ws = tmp_path
    source_path = ws / lineage.ATTR
    source_path.parent.mkdir(parents=True)
    inputs = [{"input_id": "IN-01", "locator": "3.8", "path": "inputs/manual", "text": "Set or query status."}]
    monkeypatch.setattr(source, "load", lambda *_: inputs)
    item = {"task": "ll", "key": "toggle", "id": "SWR-002", "operations": ["set", "read"],
            "links": [{"input_id": "IN-01", "locator": "3.8"}], "statement": "Set and return status."}

    def baseline(tag, rows):
        raw = json.dumps({"requirements": rows}).encode()
        rec = {"baseline_hash": tag, "files": {lineage.ATTR: sha256_bytes(raw)}}
        source_path.write_bytes(raw)
        return rec

    old = baseline("A", [item])
    monkeypatch.setattr(Store, "baselines", lambda *_: [old])
    assert lineage.review(ws, old, "local-test", {})["sources"] == {}
    pair = [{**item, "key": op, "statement": op + " status.", "operations": [op]} for op in item["operations"]]
    new = baseline("B", pair)
    monkeypatch.setattr(Store, "baselines", lambda *_: [old, new])

    def inspector(ws, phase, task, build, check, budget):
        packet = build(None, None)
        assert packet["role"] == "swe1-inspector"
        assert any("Set or query status" in s["text"] for s in packet["sources"])
        doc = {"verdict": "PRESERVED", "successors": ["ll|set", "ll|read"], "evidence": "3.8 covers both operations."}
        assert check({**doc, "successors": ["ll|set"]}) and not check(doc)
        return {"status": "VALID", "doc": doc}

    monkeypatch.setattr(visit, "run_task", inspector)
    monkeypatch.setattr("forge_factory.lrtx.structured.packet", lambda **kw: kw)
    approved = lineage.review(ws, new, "local-test", {})
    assert lineage.read(ws, old)["baseline"] == "A" and lineage.read(ws, new) == approved
    assert approved["sources"]["A"] == {"ll|toggle": ["ll|set", "ll|read"]}
    # A missing original branch has no valid successor, even when the remaining row keeps the old public key.
    lost = baseline("C", [{**item, "operations": ["set"], "statement": "Set status."}])
    monkeypatch.setattr(Store, "baselines", lambda *_: [old, lost])
    assert lineage.review(ws, lost, "local-test", {})["sources"]["A"]["ll|toggle"] == []


def test_unresolved_prior_closure_requires_an_action_on_the_same_obligation():
    prior = {"P": {"successors": {"old": ["SWR-003", "SWR-004"]}, "group": "ll"}}
    answer = {"evidence_checked": ["requirements"],
              "repairs": [{"targets": ["SWR-004"], "group": "ll", "closure_ids": ["P"]}],
              "closure_checks": [{"id": "P", "result": "OPEN", "source": "requirements",
                                  "evidence": "The missing state remains on SWR-004."}]}
    assert repairs.validate_closure(answer, prior) == []
    answer["repairs"][0]["targets"] = ["SWR-099"]
    assert repairs.validate_closure(answer, prior) == ["Closure P: its repair must address one of SWR-003, SWR-004."]
    answer["closure_checks"][0]["result"] = "CLOSED"
    assert repairs.validate_closure(answer, prior)
    answer["repairs"][0]["closure_ids"] = []
    assert repairs.validate_closure(answer, prior) == []
    assert repairs.validate_closure({**answer, "closure_checks": []}, prior)
    assert repairs.validate_closure({**answer, "evidence_checked": []}, prior)


def test_attribute_residue_retains_exact_unrendered_trace_rationales(tmp_path, monkeypatch):
    from forge_factory.inspection import recovery_context
    monkeypatch.setattr(recovery_context, "selected", lambda _: True)
    attrs, md = tmp_path / review.FUNCTIONAL_ATTRS, tmp_path / review.FUNCTIONAL_REQS
    attrs.parent.mkdir(parents=True)
    links = [{"kind": "trace", "input_id": "IN-01", "locator": "3.8", "rationale": "First source applies."},
             {"kind": "derive", "input_id": "IN-02", "locator": "L22", "rationale": "Service returns status."}]
    row = {"id": "SWR-002", "task": "ll", "key": "read", "links": links, "verification_method": "test",
           "test_level": "unit", "verification_criterion": "Read the returned status."}
    attrs.write_text(json.dumps({"requirements": [row]}))
    md.write_text("- **SWR-002** The driver shall return the flag.\n"
                  "  - Links: trace IN-01 3.8; derive IN-02 L22 (rationale: Service returns status.)\n"
                  "  - Verification: test (unit); passes when Read the returned status.\n")
    entry, = json.loads(review.attribute_index(tmp_path)["text"])["requirements"]
    assert entry["trace_rationales"] == {"1": links[0]["rationale"]}
    assert "links" not in entry and "verification_criterion" not in entry
    links[1]["locator"] = "L43"
    row["verification_criterion"] += " Verify the boundary."
    attrs.write_text(json.dumps({"requirements": [row]}))
    entry, = json.loads(review.attribute_index(tmp_path)["text"])["requirements"]
    assert entry["links"] == links and entry["verification_criterion"] == row["verification_criterion"]


def test_repeated_source_lines_only_elide_exact_reconstructable_references():
    from forge_factory.lrtx.swe1_functional import _source_line

    registry = [{"input_id": "IN-02", "name": "manual.md", "revision": "Rev 4", "sha256": "a"*64}]
    row = {"links": [{"kind": "trace", "input_id": "IN-02", "locator": "3.8"}]}
    refs = _source_line(row, {"IN-02": registry[0]}, recovery=True)
    rows = [{**row, "id": f"SWR-{i:03d}"} for i in range(25)]
    text = "".join(f"- **{r['id']}** The timer shall return status.\n  - Source: {refs}\n"
                   "  - Links: trace IN-02 3.8\n" for r in rows)
    # A mismatch in one original reference remains visible.
    text = text.replace("  - Source:", "  - Source: other source", 1)
    src = {"path": "requirements", "sha256": sha256_bytes(text.encode()), "text": text}
    compact, table = review._source_lines_from_links(src, registry, rows)
    assert compact["text"].count("  - Source: see Links and the input register\n") == 24
    register = json.loads(table["text"])["inputs"]
    expanded = compact["text"].replace("see Links and the input register", _source_line(row, register, recovery=True))
    assert expanded == src["text"] and json.loads(table["text"])["document_sha256"] == src["sha256"]
