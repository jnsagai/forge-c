"""EXP-001 section 1: eligibility rules 1-5, T0, nonce and ranking, allocation (EXP-D7, EXP-D17, EXP-D23), seal,
author cap and the deadline check (EXP-D16, EXP-D18). Model-free."""
from __future__ import annotations

import hashlib
import json
import os
import stat

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, digest


def capture(task="propose-uspec-OpA", at="2026-12-16T10:00:00Z", input_hash="a" * 64, content=None, role="swe3-author"):
    content = content if content is not None else "TASK SWE.3 / " + task + ":\nSpecify.\n\nSOURCE E01 (sha256 x):\nz"
    return {"task": task, "role": role, "at": at, "input_hash": input_hash,
            "request": {"model": "m", "messages": [{"role": "system", "content": "s"},
                                                   {"role": "user", "content": content}]}}


def raw(value):
    return json.dumps(value).encode()


def note(packet, result="VALID", at="2026-12-16T08:00:00Z"):
    return {"packet": packet, "result": result, "at": at}


def codes(rows):
    return [row["code"] for row in rows]


@pytest.mark.parametrize("mutate,code", [
    (lambda c, n: n.clear(), "NOTE_UNLINKED"),
    (lambda c, n: n.__setitem__(0, note(c["input_hash"], "WAITING_FOR_GATEWAY")), "NOTE_UNLINKED"),
    (lambda c, n: n.append(note(c["input_hash"], "REVISE")), "NOTE_UNLINKED"),  # two linked notes
    (lambda c, n: c["request"]["messages"][1].update(content="TASK x\n[REDACTED:key]"), "REDACTED"),
    (lambda c, n: c["request"]["messages"][1].update(content="TASK x\nYOUR PREVIOUS ANSWER"), "RETRY_CONTEXT"),
    (lambda c, n: c["request"]["messages"][1].update(content="TASK x\nFINDINGS TO FIX"), "RETRY_CONTEXT"),
    (lambda c, n: c["request"]["messages"][1].update(content="TASK x\n" + X.KEEP_FIXED_HEADER), "RETRY_CONTEXT"),
    (lambda c, n: c["request"]["messages"][1].update(content="TASK x\n" + X.RECOVERY_MARKER), "RECOVERY_CONTEXT"),
    (lambda c, n: c["request"]["messages"][1].update(content="TASK\nSOURCE .forge-run/knowledge/l1"), "LESSONS_CONTEXT"),
    (lambda c, n: c["request"]["messages"][1].update(content="If you followed one of the reference lessons"),
     "LESSONS_CONTEXT"),
    (lambda c, n: None, "ELIGIBLE"),
])
def test_each_content_rule_gives_its_code(mutate, code):
    c = capture()
    notes = [note(c["input_hash"])]
    mutate(c, notes)
    assert codes(X.population([("c.json", raw(c))], {c["task"]: notes}, "2026-12-31T00:00:00Z")) == [code]


def test_duplicates_keep_the_earliest_by_at_then_file_name_and_rules_apply_in_order():
    late, early, tie = capture(at="2026-12-16T11:00:00Z"), capture(at="2026-12-16T09:00:00Z"), capture(at="2026-12-16T09:00:00Z")
    rows = X.population([("z.json", raw(late)), ("b.json", raw(tie)), ("a.json", raw(early) + b" ")],
                        {"propose-uspec-OpA": [note("a" * 64)]}, "2026-12-31T00:00:00Z")
    assert [(row["file"], row["code"]) for row in rows] == [
        ("a.json", "ELIGIBLE"), ("b.json", "DUPLICATE_CAPTURE"), ("z.json", "DUPLICATE_CAPTURE")]
    # a REDACTED duplicate is reported as the duplicate (rule 2 comes before rule 3)
    red = capture(at="2026-12-16T12:00:00Z", content="TASK\n[REDACTED")
    rows = X.population([("a.json", raw(early)), ("r.json", raw(red))], {"propose-uspec-OpA": [note("a" * 64)]},
                        "2026-12-31T00:00:00Z")
    assert codes(rows) == ["ELIGIBLE", "DUPLICATE_CAPTURE"]


def test_t0_and_population_membership():
    keep = capture(at="2026-12-16T10:00:00Z", input_hash="1" * 64)
    after = capture(at="2026-12-20T10:00:00Z", input_hash="2" * 64)
    other_task = capture(task="design-OpA", input_hash="3" * 64)
    inspector = capture(role="swe3-inspector", input_hash="4" * 64)
    notes = {"propose-uspec-OpA": [note("1" * 64), note("2" * 64)]}
    rows = X.population([(f"{i}.json", raw(c)) for i, c in enumerate((keep, after, other_task, inspector))]
                        + [("bad.json", b"{not json")], notes, "2026-12-19T00:00:00Z")
    # a capture that cannot be parsed is listed, not dropped (review A6)
    assert [(row["input_hash"], row["code"]) for row in rows] == [("1" * 64, "ELIGIBLE"), (None, "CAPTURE_UNREADABLE")]
    assert rows[0]["capture_sha256"] == hashlib.sha256(raw(keep)).hexdigest() and rows[0]["op"] == "OpA"


def test_nonce_rank_and_arm_order_golden_vectors():
    population = [{"capture_sha256": "00" * 32, "code": "ELIGIBLE", "stratum": "r24|T1|CLEAR"}]
    frozen, population_digest, seed = X.freeze(population)
    assert population_digest == digest(frozen) == hashlib.sha256(
        b'[{"capture_sha256":"' + b"0" * 64 + b'","code":"ELIGIBLE","stratum":"r24|T1|CLEAR"}]').hexdigest()
    assert seed == hashlib.sha256(b"forge-c/exp001-replay-nonce/1\x00" + bytes.fromhex(population_digest)).digest()
    assert X.rank_key(seed, "11" * 32) == hashlib.sha256(seed + bytes.fromhex("11" * 32)).hexdigest()
    first = X.arm_first(seed, "11" * 32)
    bit = hashlib.sha256(seed + bytes.fromhex("11" * 32) + b"arm-order").digest()[0] & 1
    assert first == ("control" if bit == 0 else "variant")
    # the population is sorted by capture_sha256, so input order does not matter
    rows = [{"capture_sha256": h * 64, "code": "ELIGIBLE", "stratum": None} for h in "fa0"]
    assert X.freeze(rows)[1] == X.freeze(list(reversed(rows)))[1]


def items(sizes, seed=b"s"):
    out = []
    for stratum, size in sizes.items():
        for i in range(size):
            sha = hashlib.sha256(f"{stratum}{i}".encode()).hexdigest()
            out.append({"capture_sha256": sha, "stratum": stratum, "rank": X.rank_key(seed, sha)})
    return out


def test_largest_remainder_with_one_per_stratum_and_nesting():
    pool = items({"r24|T1|CLEAR": 30, "r24|T2|CLEAR": 20, "r24|T3|HOLD": 10, "r25|T1|CLEAR": 1})
    out = X.allocate(pool)
    by = {row["capture_sha256"]: row["stratum"] for row in pool}
    count = {key: sum(1 for sha in out["B24"] if by[sha] == key) for key in sorted({row["stratum"] for row in pool})}
    # k = 4, 20 left over N_s - 1 = 29, 19, 9, 0 (57): quotas 10.18, 6.67, 3.16, 0 -> 10, 6, 3 + 1 to T2 (.67)
    assert count == {"r24|T1|CLEAR": 11, "r24|T2|CLEAR": 8, "r24|T3|HOLD": 4, "r25|T1|CLEAR": 1}
    assert len(out["B24"]) == 24 and len(out["A6"]) == 6 and len(out["B32"]) == 32
    assert set(out["B24"]) < set(out["B32"]) and not set(out["A6"]) & set(out["B32"])
    assert out["B32"][:24] == out["B24"] and not out["stage_a_reduced"]
    # within a stratum items are taken by ascending rank key
    t1 = sorted((row for row in pool if row["stratum"] == "r24|T1|CLEAR"), key=lambda row: row["rank"])
    assert [sha for sha in out["B24"] if by[sha] == "r24|T1|CLEAR"] == [row["capture_sha256"] for row in t1[:11]]
    assert X.allocate(list(reversed(pool))) == out  # reproducible


@pytest.mark.parametrize("eligible,a6,extras,reduced", [(24, 0, 0, True), (27, 3, 0, True), (28, 4, 0, False),
                                                        (30, 6, 0, False), (33, 6, 3, False), (38, 6, 8, False)])
def test_shortage_order_b24_then_a6_then_extras(eligible, a6, extras, reduced):
    out = X.allocate(items({"r24|T1|CLEAR": eligible - eligible // 3, "r24|T2|CLEAR": eligible // 3}))
    assert (len(out["B24"]), len(out["A6"]), out["extras"], out["stage_a_reduced"]) == (24, a6, extras, reduced)


def test_fewer_than_24_eligible_is_not_feasible():
    with pytest.raises(Refused) as exc:
        X.allocate(items({"r24|T1|CLEAR": 23}))
    assert exc.value.code == "NOT_FEASIBLE_ON_REPLAY" and exc.value.detail == "eligible=23"


def test_hamilton_ties_are_broken_by_stratum_key_and_caps_hold():
    assert X._hamilton(1, {"b": 1, "a": 1}, {"b": 5, "a": 5}) == {"b": 0, "a": 1}
    assert X._hamilton(5, {"a": 10, "b": 1}, {"a": 2, "b": 10}) == {"a": 2, "b": 3}


def test_seal_is_immutable_and_a_digest_mismatch_is_refused(tmp_path):
    manifest = {"schema": X.SAMPLE_SCHEMA, "dry_run": True, "t0": "2026-12-19T00:00:00Z", "items": {"i": {"span": [1, 2]}}}
    sealed = X.seal(tmp_path, manifest)
    path = tmp_path / "sample/manifest.json"
    info = os.lstat(path)
    assert stat.S_IMODE(info.st_mode) == 0o400 and info.st_nlink == 1
    assert X.seal(tmp_path, manifest) == sealed  # identical replay is allowed
    with pytest.raises(Refused) as exc:
        X.seal(tmp_path, {**manifest, "t0": "2026-12-20T00:00:00Z"})
    assert exc.value.code == "IMMUTABLE_ARTIFACT_CHANGED"
    assert X.read_seal(tmp_path, sealed)[1] == sealed
    with pytest.raises(Refused) as exc:
        X.read_seal(tmp_path, "0" * 64)
    assert exc.value.detail == "digest"
    path.chmod(0o600)
    with pytest.raises(Refused) as exc:
        X.read_seal(tmp_path, sealed)
    assert exc.value.detail == "mode"
    with pytest.raises(Refused):
        X.seal(tmp_path / "other", {"schema": "x"})


def test_terciles_author_cap_and_deadline_check():
    assert X.terciles([3, 1, 2, 4, 5, 6]) == pytest.approx((2 + 2 / 3, 4 + 1 / 3))
    assert [X.tercile(v, (2, 4)) for v in (2, 3, 4, 5)] == ["T1", "T2", "T2", "T3"]
    assert X.author_cap([100] * 18 + [20000] * 2) == 40000  # p95, nearest rank: the 19th of 20 values
    assert X.author_cap([100] * 19 + [20000]) == X.C_A_MIN
    assert X.author_cap([100] * 20) == X.C_A_MIN
    ok = X.deadline_check([24000] * 10, [8500] * 10)
    assert ok["t_inspector_p90_s"] == pytest.approx(24000 / 12.1 + 8500 / 1.83, abs=1e-3)
    # 1.25 x T >= 10800 refuses: T = 8640 s is the boundary (104,544 input tokens at 12.1 t/s)
    with pytest.raises(Refused) as exc:
        X.deadline_check([104545], [0])
    assert exc.value.code == "DEADLINE_INSUFFICIENT"
    assert X.deadline_check([104540], [0])
    # the completion term is capped at C_I (16384 / 1.83 = 8953 s, itself above the boundary)
    with pytest.raises(Refused) as exc:
        X.deadline_check([0], [10 ** 9])
    assert float(exc.value.detail) == pytest.approx(X.C_I / 1.83, abs=1e-3)

def test_fractional_cutoff_filters_late_notes_and_captures():
    before = capture(at="2026-12-16T10:00:00.100Z", input_hash="a" * 64)
    after = capture(at="2026-12-16T10:00:00.900Z", input_hash="b" * 64)
    notes = {before["task"]: [note(before["input_hash"], at="2026-12-16T10:00:00.800Z"),
                              note(after["input_hash"], at="2026-12-16T10:00:00.100Z")]}
    rows = X.population([("before.json", raw(before)), ("after.json", raw(after))],
                        notes, "2026-12-16T10:00:00.500Z")
    assert [(row["file"], row["code"]) for row in rows] == [("before.json", "NOTE_UNLINKED")]
    notes[before["task"]].append(note(before["input_hash"], at="2026-12-16T10:00:00.200Z"))
    assert X.population([("before.json", raw(before))], notes, "2026-12-16T10:00:00.500Z")[0]["code"] == "ELIGIBLE"
    with pytest.raises(Refused, match="T0_INVALID"):
        X.population([], {}, "not-a-cutoff")
