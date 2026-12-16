from datetime import UTC, datetime, timedelta

from forge_factory.common import canonical_json, sha256_bytes
from forge_factory.kpi.floor_history import atomic_write, history, record
from forge_factory.kpi.floor_snapshot import build
from forge_factory.lrtx.floor_production import observation


def sealed(document, field):
    return {**document, field: sha256_bytes(canonical_json(document))}


def test_factory_snapshot_preserves_scope_lineage_and_historical_evidence(tmp_path, monkeypatch):
    root = tmp_path / "workorders"
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path))
    when = datetime(2026, 12, 16, 13, tzinfo=UTC)
    state = root / "WO-001" / "workspace/.forge-run"
    atomic_write(state / "manifest.json", {"created_at": "2026-12-13T00:00:00Z",
                                          "phase_scope": {"stop_after": "SWE.1"}})
    atomic_write(state / "package.json", {
        "package_status": "BLOCKED", "finalized_at": "2026-12-13T02:00:00Z", "gap_count": 1,
        "gaps": ["phase scope ended"], "archive_sha256": "a" * 64, "archive_ref": "archive:scope",
        "archive": "scope.zip",
    })
    architecture = root / "WO-002/architecture"
    atomic_write(architecture / "pilot-order.json", {
        "schema": "forge-c/swe2-pilot-order/1", "work_order": "WO-002", "created_at": "2026-12-14T01:00:00Z",
        "policy": sealed({"purpose": "ASPICE_ONLY"}, "sha256"), "source": {"execution_mode": "gpu"},
    })
    atomic_write(architecture / "offline_review.json", sealed({
        "work_order": "WO-002", "package_status": "REVIEW_CANDIDATE", "phase_outcome": "PASS", "holds": [],
    }, "receipt_sha256"))
    atomic_write(architecture / "status.json", {"state": "PASS", "updated_at": "2026-12-14T02:00:00Z"})
    for wo in ("WO-003", "WO-004"):
        atomic_write(root / wo / "workspace/.forge-run/manifest.json", {
            "created_at": "2026-12-15T00:00:00Z" if wo == "WO-003" else "2026-12-15T01:00:00Z",
            "resume_lineage": {"root_work_order": "WO-003"},
        })

    report = build("Test production", 7, stamp=when)
    assert report["phase_output"] == {"SWE.1": 0, "SWE.2": 1, "SWE.3": 0}
    assert report["open_orders_older_than_seven_days"] == 0
    rows = report["floor_metrics"]
    assert next(row for row in rows if row["metric_id"] == "K18")["value"] == 1
    assert all(row["value"] == 0 for row in rows if row["metric_id"] == "K04")
    assert {row["metric_id"] for row in rows} == {f"K{i:02}" for i in range(1, 21)}

    path = tmp_path / "latest.json"
    atomic_write(path, report)
    monkeypatch.setenv("FORGE_FLOOR_FACTORY_KPI_FILE", str(path))
    public = observation(when.timestamp())
    assert public["scope"] == "Test production" and not public["stale"]
    assert "source_event_refs" not in repr(public)
    assert observation(when.timestamp() + 901)["stale"]
    earlier = build("Test production", 7, stamp=when - timedelta(days=3))
    directory = tmp_path / "history"
    record(directory, earlier, historical=True)
    record(directory, report)
    trend = history(directory, 7, now=when)
    assert len(trend["timestamps"]) == 2 and trend["backfilled"] == 1
    output = next(series for series in trend["series"] if series["id"] == "phase-handoffs")
    assert [point["value"] for point in output["points"]] == [0, 1]
    oee = next(series for series in trend["series"] if series["id"] == "K19")
    assert oee["points"][0] is None
