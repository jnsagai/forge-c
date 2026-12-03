"""Owner 2026-11-11: the floor story tells what the CRE observer did (opened by rule, confirmed, came back)."""
import json
import shutil
import subprocess

import pytest

from forge_factory.lrtx import owner_lane_panel as P
from forge_factory.reliability.store import CREStore


def test_history_is_grouped_per_minute_state_and_rule(tmp_path):
    s = CREStore(tmp_path / "incidents.sqlite3")
    with s.conn() as c:
        rows = [("CAPA-001", "EFFECTIVE", "2026-11-11T05:00:01Z", "5 clean exposures"),
                ("CAPA-025", "EFFECTIVE", "2026-11-11T05:00:20Z", "5 clean exposures"),
                ("CAPA-024", "REOPENED", "2026-11-11T05:00:30Z", "recurrence"),
                ("CAPA-228", "OPEN", "2026-11-11T05:10:00Z", "rule-opened: WO-X failed"),
                ("CAPA-229", "OPEN", "2026-11-11T05:11:00Z", "opened by an engineer")]
        for cid, to, at, why in rows:
            c.execute("INSERT INTO cre_capa_history (capa_id, from_state, to_state, at, reason, evidence) VALUES (?,?,?,?,?,?)",
                      (cid, "X", to, at, why, "[]"))
    h = P._cre_history(P._ro(tmp_path / "incidents.sqlite3"))
    by = {(g["to"], g["rule"]): g["capas"] for g in h}
    assert by[("EFFECTIVE", False)] == ["CAPA-025", "CAPA-001"] and by[("REOPENED", False)] == ["CAPA-024"]
    assert by[("OPEN", True)] == ["CAPA-228"] and by[("OPEN", False)] == ["CAPA-229"]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_every_cre_group_has_a_plain_sentence():
    s = (P.Path(P.__file__).resolve().parents[1] / "dashboard/static/factory-floor.html").read_text()
    js = s[s.index("function stCre("):s.index("const stEpoch")]
    groups = [{"to": t, "rule": r, "capas": ["CAPA-1", "CAPA-2"]} for t in P.CRE_STORY_STATES for r in (True, False)]
    out = json.loads(subprocess.run(["node", "-e", js + f"\nconsole.log(JSON.stringify({json.dumps(groups)}.map(stCre)))"],
                                    capture_output=True, text=True, check=True).stdout)
    assert all(o and o[1] and "_" not in o[1] for o in out)
