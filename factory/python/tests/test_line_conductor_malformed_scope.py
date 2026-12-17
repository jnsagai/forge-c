import json
import time

from forge_factory.afo import line_conductor as c


def test_bad_order_scope_surfaces_a_local_issue_and_preserves_its_neighbour(tmp_path):
    for name,value in (("bad",["SWE.3"]),("healthy",{"stop_after":"SWE.3"})):
        run=tmp_path/"workorders"/name/"workspace"/".forge-run"
        run.mkdir(parents=True)
        (run/"manifest.json").write_text(json.dumps({"work_order":name,"phase_scope":value}))
    rows=c.scan_orders(tmp_path,time.time(),300)
    assert [r["wo"] for r in rows]==["bad","healthy"]
    assert c.classify_order(rows[0],None,{})["error_code"]=="WORK_ORDER_PHASE_SCOPE_INVALID"
    assert rows[1]["phase"]=="SWE.3" and not rows[1].get("metadata_issue")
