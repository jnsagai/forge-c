"""Owner 2026-11-14: "eta should be dynamically updated". The floor ETA comes from the measured completion times of the
step's own items (the pace of the last ETA_WINDOW completions, the step start counting as the first point), not from
elapsed / done: it follows a change of pace, moves forward with the clock while the item at work runs over the pace, is
never a time already past, and the page shows the time left from the ETA epoch it receives on every load."""
import json
import time

from forge_factory.lrtx import progress_api as P

T0 = 1_800_000_000.0


def test_steady_pace_charges_the_item_at_work_what_is_left_of_one_item():
    stamps = [T0 + 60 * n for n in range(1, 11)]  # 10 items, one per minute
    left, hhmm, at = P.eta(stamps, 10, 20, T0, now=T0 + 610)
    assert left == 50 + 9 * 60 and at == round(T0 + 610 + left) and hhmm == time.strftime("%H:%M", time.gmtime(at))


def test_the_pace_is_the_recent_one_not_the_whole_history():
    slow = [T0 + 600 * n for n in range(1, 6)]
    fast = [slow[-1] + 60 * n for n in range(1, 11)]
    left, _h, _a = P.eta(slow + fast, 15, 25, T0, now=fast[-1])
    assert left == 10 * 60  # 10 items to go at the last 10 items' minute, not the mean of 200 s


def test_an_overrunning_item_moves_the_eta_with_the_clock_and_never_into_the_past():
    stamps = [T0 + 60 * n for n in range(1, 11)]
    _l1, _h1, at1 = P.eta(stamps, 10, 20, T0, now=T0 + 900)  # the item at work has run 5 min at a 1 min pace
    _l2, _h2, at2 = P.eta(stamps, 10, 20, T0, now=T0 + 1500)
    assert at2 - at1 == 600 and at1 >= T0 + 900 and at2 >= T0 + 1500
    left, _h, at = P.eta(stamps, 19, 20, T0, now=T0 + 5000)  # the last item, long overdue: still ahead of now
    assert left > 0 and at > T0 + 5000


def test_no_estimate_without_a_measured_item_or_when_done():
    assert P.eta([], 0, 10, T0, now=T0 + 100) == (None, None, None)
    assert P.eta([T0 + 10], 10, 10, T0, now=T0 + 100) == (None, None, None)
    assert P.eta([T0 + 10], 1, 10, None, now=T0 + 100) == (None, None, None)  # one point is no pace


def test_the_set_inspection_bar_carries_the_measured_eta_epoch(tmp_path):
    ws = tmp_path / "WO-T/workspace"
    d = ws / ".forge-run/lrtx/SWE.1"
    (d / "packets").mkdir(parents=True)
    (d / "phase1").mkdir()
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"work_order": "WO-T"}))
    now = time.time()
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))  # noqa: E731
    sv = d.parent / "SWE.1-inspect"
    (sv / "packets").mkdir(parents=True)
    (sv / "visit-state.json").write_text(json.dumps({"calls": 4, "open": True, "started_at": iso(now - 2400)}))
    for n in range(1, 5):  # SQ-01..04 valid, 8 min apart, the last one 2 min ago
        (d / f"packets/inspect__SQ-0{n}.json").write_text(json.dumps(
            {"task": f"inspect:SQ-0{n}", "status": "VALID", "at": iso(now - 120 - 480 * (4 - n))}))
    a = P.progress(ws)["active"]
    assert a["step"] == "inspect" and a["done"] == 4 and a["eta_at"] and a["eta_at"] > now
    assert abs(a["eta_s"] - (a["eta_at"] - now)) <= 2 and f"ETA {a['eta_utc']} UTC" in a["text"]


def test_before_the_first_item_the_prior_pace_of_the_same_work_counts_from_the_step_start():
    assert P.pace([T0, T0 + 100, T0 + 220, T0 + 9000]) == 120  # median of 100 and 120; the 2.4 h gap is a pause
    left, _h, at = P.eta([], 0, 6, T0, now=T0 + 30, prior=120.0)
    assert left == 90 + 5 * 120 and at == round(T0 + 30 + left)
    assert P.eta([], 0, 6, T0, now=T0 + 30) == (None, None, None)  # no prior: no estimate


def test_the_per_requirement_rework_has_an_eta_before_its_first_fix(tmp_path):
    ws = tmp_path / "WO-T/workspace"
    b = ws / ".forge-run/lrtx/SWE.1"
    (b / "phase1-rework").mkdir(parents=True)
    (b / "phase1").mkdir()
    (ws / ".forge-run/manifest.json").write_text(json.dumps({"work_order": "WO-T"}))
    now = time.time()
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000000Z", time.gmtime(t))  # noqa: E731
    (b / "assembly.json").write_text(json.dumps({"swr": {f"SWR-{n:03d}": {} for n in range(1, 5)}}))
    (b / "phase1/verdicts.jsonl").write_text("".join(json.dumps(
        {"tk": f"t|k{n}", "swr": f"SWR-{n:03d}", "task": "t", "passed": n > 2, "sha": f"s{n}", "at": iso(now - 4000 + n)})
        + "\n" for n in range(1, 5)))
    (b / "phase1/reworks.jsonl").write_text("".join(json.dumps(  # an earlier round: one fix every 3 min
        {"tk": f"t|old{n}", "swr": "SWR-0", "status": "CHANGED", "at": iso(now - 3600 + 180 * n)}) + "\n"
        for n in range(1, 5)))
    (b / "phase1-rework/visit-state.json").write_text(json.dumps({"calls": 1, "open": True, "started_at": iso(now - 60)}))
    a = P.progress(ws)["active"]
    # 2026-11-15: the prior is the earlier round's time per fix from its start (last verdict now-3996, last fix
    # now-2880, 4 fixes: 279 s), not the 180 s median gap; 219 s left of the fix at work + 279 s for the other
    assert (a["done"], a["total"]) == (0, 2) and a["eta_at"] and 498 - 5 <= a["eta_s"] <= 498 + 5


def test_reinspection_progress_and_eta_only_count_the_current_visit(tmp_path, monkeypatch):
    now = time.time()
    monkeypatch.setattr(P.time, "time", lambda: now)
    base = tmp_path / ".forge-run/lrtx/SWE.1"
    visit = base / "phase1"
    visit.mkdir(parents=True)

    def iso(when):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))

    def history(name, rows, **extra):
        (visit / (name + ".jsonl")).write_text("".join(
            json.dumps({"tk": key, "swr": "SWR-" + key, "at": iso(now + offset), **extra, **row}) + "\n"
            for key, offset, row in rows))

    (base / "assembly.json").write_text(json.dumps({"swr": {"SWR-A": {}, "SWR-B": {}, "SWR-C": {}}}))
    history("reworks", [("A", -900, {"after": "a1"}), ("B", -890, {"after": "b1"}),
                        ("A", -150, {"after": "a2"}), ("C", -130, {"after": "c1"})], status="CHANGED")
    history("verdicts", [("A", -1200, {"sha": "a0"}), ("B", -1100, {"sha": "b0"}),
                         ("C", -1000, {"sha": "c0"}), ("A", -800, {"sha": "a1"}),
                         ("B", -780, {"sha": "b1"}), ("A", -30, {"sha": "a2"})], passed=True)
    (visit / "visit-state.json").write_text(json.dumps(
        {"calls": 1, "open": True, "started_at": iso(now - 120), "continuations": 1}))

    active = P.progress(tmp_path)["active"]
    assert (active["done"], active["total"], active["current"]) == (1, 2, "SWR-C")
    assert active["unit"] == "rewritten requirements re-judged"
    assert active["eta_at"] > now and active["eta_s"] > 0


def test_reinspection_counts_requirements_changed_by_the_full_set_author(tmp_path, monkeypatch):
    now = time.time()
    monkeypatch.setattr(P.time, "time", lambda: now)
    base = tmp_path / ".forge-run/lrtx/SWE.1"
    visit = base / "phase1"
    visit.mkdir(parents=True)
    (base / "assembly.json").write_text(json.dumps({"swr": dict.fromkeys(("SWR-001", "SWR-002", "SWR-003"))}))
    iso = lambda offset: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + offset))  # noqa: E731
    (visit / "visit-state.json").write_text(json.dumps({"open": True, "started_at": iso(-120)}))
    (visit / "reworks.jsonl").write_text(json.dumps(
        {"tk": "task|b", "swr": "SWR-002", "status": "CHANGED", "after": "old-fixed", "at": iso(-600)}) + "\n")
    results = [
        {"tk": "task|a", "sha": "unchanged", "swr": "SWR-001", "at": iso(-900), "passed": True},
        {"tk": "task|b", "sha": "old-fixed", "swr": "SWR-002", "at": iso(-500), "passed": True},
        {"tk": "task|b", "sha": "changed", "swr": "SWR-002", "at": iso(-30), "passed": False},
    ]
    (visit / "verdicts.jsonl").write_text("".join(json.dumps(v) + "\n" for v in results))
    reads = []

    def read_ids(ws, code):
        reads.append((ws, code))
        return [["task|a", "unchanged", "SWR-001"], ["task|b", "changed", "SWR-002"],
                ["task|c", "added", "SWR-003"]]

    monkeypatch.setattr(P, "_read_run_json", read_ids)
    active = P.progress(tmp_path)["active"]
    assert (active["done"], active["total"], active["current"]) == (1, 2, "SWR-003")
    assert active["unit"] == "new or changed requirements judged"
    with (visit / "verdicts.jsonl").open("a") as log:
        log.write(json.dumps({"tk": "task|c", "sha": "added", "swr": "SWR-003", "at": iso(-1), "passed": True}) + "\n")
    active = P.progress(tmp_path)["active"]
    assert (active["done"], active["total"], active["current"]) == (2, 2, None)
    assert len(reads) == 1


def test_reinspection_eta_uses_fresh_judgments_and_counts_reused_verdicts(tmp_path, monkeypatch):
    now = T0 + 1000
    started = now - 30
    monkeypatch.setattr(P.time, "time", lambda: now)
    monkeypatch.setattr(P, "_load", lambda path: {"swr": dict.fromkeys("ABC")} if path.name == "assembly.json" else {})

    def verdict(key, sha, ago, **source):
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - ago))
        return {"tk": key, "sha": sha, "swr": key, "passed": True, "at": at, "round": 2, **source}

    verdicts = [verdict("A", "a1", 400), verdict("B", "b1", 300), verdict("C", "c1", 200)]
    verdicts.extend(verdict("A", f"reused-{i}", 180 - i, carried_from={"fixture": True}) for i in range(12))
    verdicts.append(verdict("A", "a2", 20, inherited_from={"fixture": True}))
    rewrites = [{"tk": key, "after": sha, "status": "CHANGED"} for key, sha in (("A", "a2"), ("C", "c2"))]
    monkeypatch.setattr(P, "_jsonl", lambda path: verdicts if path.name == "verdicts.jsonl" else rewrites)

    active = P._phase1(tmp_path, "SWE.1/phase1", {}, started)
    assert (active["done"], active["total"], active["eta_s"]) == (1, 2, 70)
    assert active["eta_at"] == now + 70


def test_a_node_timed_against_earlier_runs_gets_an_eta_typical_then_longest_then_none():
    from forge_factory.lrtx import floor_api as F

    typ = {"s": 600, "n": 3, "max": 1500}
    assert F.node_eta(200, typ, T0) == {"eta": time.strftime("%H:%M", time.gmtime(T0 + 400)), "eta_at": round(T0 + 400),
                                        "eta_basis": "typical"}
    assert F.node_eta(900, typ, T0)["eta_at"] == round(T0 + 600) and F.node_eta(900, typ, T0)["eta_basis"] == "longest"
    assert F.node_eta(1600, typ, T0) == {"eta": None, "eta_at": None, "eta_basis": "past_longest"}
    assert F.node_eta(900, {"s": 600, "n": 1}, T0)["eta_basis"] == "past_longest"  # no longest run recorded


def test_typical_durations_carry_the_longest_earlier_run(tmp_path, monkeypatch):
    from forge_factory.lrtx import floor_api as F

    ws = tmp_path / "workorders/WO-A/workspace/.forge-run"
    ws.mkdir(parents=True)
    (ws / "package.json").write_text("{}")
    (ws / "fabro_run_id").write_text("R1")
    monkeypatch.setattr(F, "state_root", lambda: tmp_path)
    monkeypatch.setattr(F, "_HISTORY", {"at": 0})
    monkeypatch.setattr(F, "fabro_stages", lambda rid, full=False: {
        f"swe1_author@{n}": {"state": "succeeded", "timing": {"wall_time_ms": ms}} for n, ms in enumerate((300e3, 600e3, 900e3))})
    assert F.history(time.time())["typical"]["swe1_author"] == {"s": 600, "n": 3, "max": 900}


def test_an_earlier_round_and_a_pause_are_not_pace():
    old = [T0 + 90 * n for n in range(1, 5)]  # round 1 judged 4 items, 1.5 min apart
    started = T0 + 3 * 3600  # the re-judge step starts 3 h later, nothing judged yet in it
    left, _h, _a = P.eta(old, 4, 8, started, now=started + 30, prior=90.0)
    assert left == 60 + 3 * 90  # the prior pace, not 3 h per item
    left, _h, _a = P.eta([started + 100, started + 4000, started + 4100], 7, 10, started, now=started + 4100)
    assert left == 100 * 3  # gaps 100 and 100; the 3900 s gap is a pause


def test_the_rework_prior_is_the_last_rounds_time_per_fix_from_its_start():
    """Owner 2026-11-15 "the current author cell eta is wrong": L51C round 3 showed 0/3 fixes, ETA in 2 min, from the
    median gap between consecutive fixes (~60 s), which leaves out the slow first fix of a round (model load, first
    call). The prior is now the last finished round's time per fix, from its start (the last verdict before it) to
    its last fix: 4 fixes in 380 s = 95 s each, not the 60 s median gap."""
    verdicts = [T0, T0 + 500, T0 + 1000]
    reworks = [T0 + 1200, T0 + 1260, T0 + 1320, T0 + 1380]
    assert P.pace(reworks) == 60
    assert P.round_pace(verdicts, reworks, before=T0 + 2000) == 95
    # the round in progress (fixes after `before`) is not a finished round; a pause over an hour is not a start
    assert P.round_pace(verdicts, reworks + [T0 + 2100], before=T0 + 2000) == 95
    assert P.round_pace([T0 - 7200], reworks, before=T0 + 2000) == P.pace(reworks)
    assert P.round_pace([], [], before=T0) is None
