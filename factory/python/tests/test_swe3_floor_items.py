from forge_factory.common import sha256_file
from forge_factory.lrtx import swe3_floor_items as floor
from forge_factory.lrtx.swe3_tasks import identity, save


def test_review_counts_distinct_complete_uspecs_including_findings_and_visible_partial_checks(tmp_path, monkeypatch):
    root = tmp_path
    order = {"order_sha256": "order", "criteria_sha256": "criteria", "input_receipt": "source", "roles": {"inspector": "qwen"}}
    ids = ["USPEC-HAL-10-01001", "USPEC-HAL-10-01002"]
    catalog = {"items": {spec: {} for spec in ids}}
    save(root / "catalog", catalog)
    manifest = {"files": {floor.CATALOG: sha256_file(root / "catalog")}, "criteria": "criteria", "source": "source"}
    baseline = identity(manifest)
    base = root / "baselines" / baseline
    save(base / floor.CATALOG, catalog)
    save(base / "baseline.json", {**manifest, "baseline": baseline})
    evidence = {"baseline": baseline}
    save(root / "stages/verification.json", {"stage": "verification", "order": "order", "evidence": evidence, "sha256": identity(evidence)})
    monkeypatch.setattr(floor, "item_checks", lambda _: {"IQ-01", "IQ-02"})

    def receipt(spec, checks, suffix="", role="swe3-inspector", folder="tasks"):
        task = f"inspect-{spec}-1{suffix}"
        rec = {"task": task, "role": role, "model": "qwen", "key": identity(task), "answer": {k: {"status": v} for k, v in checks.items()}}
        save(root / folder / task / (rec["key"] + ".json"), {**rec, "receipt_sha256": identity(rec)})

    receipt(ids[0], {"IQ-01": "PASS", "IQ-02": "FINDING"})
    receipt(ids[0], {"IQ-02": "FINDING"}, "-IQ-02")
    receipt(ids[1], {"IQ-01": "JUSTIFIED"}, "-retained")
    receipt(ids[1], {"IQ-02": "PASS"}, "-IQ-02", role="swe3-author")
    receipt(ids[1], {"IQ-02": "PASS"}, folder="unverified-tasks")
    receipt("USPEC-LL-88-00999", {"IQ-01": "PASS", "IQ-02": "PASS"})
    active = {"task": f"cite-inspect-{ids[1]}-1-IQ-02"}
    bar = floor.item_review_bar(root, order, True, active)
    assert (bar["done"], bar["total"], bar["unit"]) == (1, 2, "unit specifications reviewed")
    assert bar["sub"] == ids[1] + " · 1/2 checks judged"
    receipt(ids[1], {"IQ-02": "FINDING"}, "-IQ-02")
    assert floor.item_review_bar(root, order, True, {"task": "inspect-whole-1"}) == {
        "kind": "measured", "done": 2, "total": 2, "unit": "unit specifications reviewed",
        "running": True, "sub": "Inspecting whole",
    }
    # Rework shares the task store. Its new judgment belongs to a different baseline.
    initial = {spec: {key: {"scope": spec, "check": key, "status": "FINDING", "receipt": identity(spec + key)}
                      for key in ("IQ-01", "IQ-02")} for spec in ids}
    sealed = {"baseline": baseline, "verdicts": {"items": initial}}
    save(root / "stages/independent_review.json",
         {"stage": "independent_review", "order": "order", "evidence": sealed, "sha256": identity(sealed)})
    receipt(ids[0], {"IQ-02": "PASS"}, "-IQ-02")
    assert floor.item_review_bar(root, order, False, {}) == {
        "kind": "measured", "done": 2, "total": 2, "unit": "unit specifications reviewed", "running": False,
    }


def test_authoring_uses_known_item_count_and_only_sets_total_after_the_stage_is_sealed(tmp_path):
    order = {"order_sha256": "order", "roles": {"author": "ornith"}, "units": [{"operations": [{"operation": "Init"}, {"operation": "Stop"}]}]}
    rec = {"task": "spec-Init", "key": identity("Init"), "role": "swe3-author", "model": "ornith", "answer": {"items": [{}, {}, {}]}}
    save(tmp_path / "tasks/spec-Init" / (rec["key"] + ".json"), {**rec, "receipt_sha256": identity(rec)})
    live = floor.authored_bar(tmp_path, order, True, {})
    assert live["kind"] == "step" and live["activity"] == "3 unit specifications authored · 1/2 operations specified"
    evidence = {"Init": rec, "Stop": {"answer": {"items": [{}]}}}
    save(tmp_path / "stages/specification.json", {"stage": "specification", "order": "order", "evidence": evidence, "sha256": identity(evidence)})
    assert floor.authored_bar(tmp_path, order, False, {}) == {
        "kind": "measured", "done": 4, "total": 4, "unit": "unit specifications authored", "running": False,
    }
