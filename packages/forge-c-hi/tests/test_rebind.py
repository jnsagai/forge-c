"""Owner decision 2026-11-29: change the author and inspector models inside a run (rebind, authorship ledger)."""
from __future__ import annotations

import json
import sys

from conftest import SKILLS
from hi_helpers import SYS_ITEMS, make_project, write
from test_conductor import FAKE, clean_scenario, conduct, setup

sys.path.insert(0, str(SKILLS / "hi-gates" / "scripts"))
from forge_hi import authorship, gates  # noqa: E402


def roles(author_family, inspector_family):
    return {"author": {"harness": "custom", "command": [sys.executable, str(FAKE), "author"],
                       "model": f"{author_family}-model", "model_family": author_family},
            "inspector": {"harness": "custom", "command": [sys.executable, str(FAKE), "inspector"],
                          "model": f"{inspector_family}-model", "model_family": inspector_family, "read_only": True}}


def rebind(root, new_roles, note="every author call so far was the old author (run records)"):
    f = root.parent / f"{root.name}-roles.json"
    f.write_text(json.dumps(new_roles))
    return conduct(root, root.parent / f"{root.name}-scenario.json", "--rebind", str(f), "--note", note)


def accepted(tmp_path, name, level, scenario=None):
    root = tmp_path / name
    root.mkdir()
    sc = setup(root, scenario or clean_scenario(), level=level)   # author fake-a, inspector fake-b
    code, out, _ = conduct(root, sc, "--stage", "sys-req")
    assert code == 0, out
    (root.parent / f"{name}-calls.jsonl").unlink()
    return root, sc


def test_a_model_change_keeps_accepted_stages_judged_by_their_inspector(tmp_path):
    root, sc = accepted(tmp_path, "p", "HI-3")
    code, out, _ = rebind(root, roles("fake-b", "fake-a"))     # the two families swap roles
    assert code == 0 and out["kept"] == ["sys-req"] and out["changed_since_acceptance"] == []
    st = json.loads((root / ".hi/state.json").read_text())["stages"]["sys-req"]
    assert st["judged_by_family"] == "fake-b"
    led = authorship.load(root)
    assert {e["family"] for e in led["stages"]["sys-req"].values()} == {"fake-a"}
    assert "item:SYS-SUP-001" in led["stages"]["sys-req"]
    code, out, calls = conduct(root, sc, "--stage", "sys-req")
    assert code == 0 and calls == [] and out["stages"][0].get("kept") is True


def test_after_a_model_change_the_new_inspector_does_not_judge_its_own_familys_work_at_hi3(tmp_path):
    patch = {i["id"]: {"text": i["text"].replace("The supervisor shall", "The safety supervisor shall")}
             for i in SYS_ITEMS}
    sc_doc = dict(clean_scenario(), author={"items": SYS_ITEMS, "update": {"patch": patch}})
    root, sc = accepted(tmp_path, "p", "HI-3", sc_doc)
    assert rebind(root, roles("fake-b", "fake-a"))[0] == 0
    needs = root / "needs" / "stakeholder-needs.md"
    needs.write_text(needs.read_text() + "\nA clarification.\n")
    code, out, calls = conduct(root, sc, "--stage", "sys-req")
    led = authorship.load(root)["stages"]["sys-req"]
    assert led["item:SYS-SUP-001"]["family"] == "fake-b"   # rewritten by the new author in its update
    assert led["file:hi/sys-req/governance.json"]["family"] == "fake-a"
    fix = [c for c in calls if c["phase"] == "fix-gates"]
    assert fix, calls                                       # the old author's file goes back to the new author
    res = gates.independence(root, "sys-req", write=False)
    assert [i["target_id"] for i in res["issues"]] == ["hi/sys-req/governance.json"]
    assert res["issues"][0]["code"] == "IND-ITEM-SAME-FAMILY"
    assert out["stages"][0]["outcome"] == "BLOCKED"


def test_at_hi2_separate_sessions_suffice_after_a_model_change(tmp_path):
    root, sc = accepted(tmp_path, "p", "HI-2")
    assert rebind(root, roles("fake-b", "fake-a"))[0] == 0
    needs = root / "needs" / "stakeholder-needs.md"
    needs.write_text(needs.read_text() + "\nA clarification.\n")
    code, out, _ = conduct(root, sc, "--stage", "sys-req")
    assert code == 0 and out["stages"][0]["outcome"] == "ACCEPTED", out
    assert gates.independence(root, "sys-req", write=False)["issues"] == []


def test_rebind_refuses_one_family_for_both_roles_and_a_writing_inspector(tmp_path):
    root, _ = accepted(tmp_path, "p", "HI-2")
    code, out, _ = rebind(root, roles("fake-a", "fake-a"))
    assert code == 2 and "same model family" in out["error"]
    bad = roles("fake-b", "fake-a")
    bad["inspector"]["read_only"] = False
    code, out, _ = rebind(root, bad)
    assert code == 2 and "read_only" in out["error"]
    assert not authorship.present(root)


def test_ledger_records_only_changed_units_and_flags_unknown_writers(tmp_path):
    root = tmp_path / "p"
    make_project(root, level="HI-3", sys_items=SYS_ITEMS)
    authorship.seed(root, family="claude", model="sonnet", note="test")
    assert set(authorship.not_independent(root, "sys-req", "claude")) >= {"item:SYS-SUP-001", "item:SYS-SUP-002"}
    assert authorship.not_independent(root, "sys-req", "gpt") == []
    before = authorship.units(root, "sys-req")
    p = root / "hi/sys-req/requirements.json"
    doc = json.loads(p.read_text())
    doc["items"][0]["text"] = "The safety supervisor shall detect a missing alive indication within 20 ms."
    write(p, doc)
    changed = authorship.record(root, "sys-req", before, authorship.units(root, "sys-req"), family="gpt",
                                model="sol", run_id="r1")
    assert changed == ["item:SYS-SUP-001"]
    assert "item:SYS-SUP-001" not in authorship.not_independent(root, "sys-req", "claude")
    doc["items"][1]["text"] = "Changed outside an author call."
    write(p, doc)
    assert "item:SYS-SUP-002" in authorship.not_independent(root, "sys-req", "gpt")   # unknown writer
