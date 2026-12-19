"""CRE D2 (CRE-T011..T016): bounded retries, breaker, leases, replay classes, supervisor integration, FSM properties
(AT-008..AT-013)."""
import json
import multiprocessing as mp
import os
import random
import sqlite3
import sys
import time

import pytest
from forge_factory.reliability import policy as RP
from forge_factory.reliability import recovery as R
from forge_factory.reliability.store import CREStore
from forge_factory.supervisor import probes as P
from forge_factory.supervisor import service as S
from forge_factory.supervisor.dispatch import dispatch
from forge_factory.supervisor.store import IncidentStore


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_EVENTS_DIR", str(tmp_path / "ev"))
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    return tmp_path


def pol():
    return RP.load()


# ---- CRE-T011 / AT-008 -------------------------------------------------------------------------------------------
def test_retries_stay_bounded_across_restarts_and_use_deterministic_jitter(env):
    db = env / "i.sqlite3"
    t = 1_000_000.0
    decisions = []
    for restart in range(4):  # persistent 429 + a forced supervisor restart before every call
        adm = R.RetryAdmission(CREStore(db), pol())
        d = adm.admit("mcp:forge-tests-mcp:run_unit|WO-1", failure_class="TRANSIENT_DEPENDENCY",
                      replay_class="REPLAY_WITH_IDEMPOTENCY_KEY", now=t + restart * 1000)
        decisions.append(d)
    admitted = [d for d in decisions if d.allowed]
    assert len(admitted) == pol().get("recovery.max_transient_retries_per_operation") == 2
    assert decisions[-1].reason.startswith("RETRY_BUDGET_EXHAUSTED")
    a, b = R.RetryAdmission(CREStore(db), pol()), R.RetryAdmission(CREStore(env / "j.sqlite3"), pol())
    assert a.backoff("k", 3) == b.backoff("k", 3) and 2 * 4 * 0.8 <= a.backoff("k", 3) <= 2 * 4 * 1.2
    assert a.backoff("k", 30) <= 60 * 1.2  # capped by max_backoff_seconds


@pytest.mark.parametrize("cls,replay,op,reason", [
    ("PRODUCT_QUALITY", "REPLAY_SAFE", "", "NOT_RETRYABLE_CLASS:PRODUCT_QUALITY"),
    ("TRANSIENT_DEPENDENCY", "NON_REPLAYABLE", "", "NON_REPLAYABLE"),
    ("TRANSIENT_DEPENDENCY", "REPLAY_SAFE", "hardware_flash", "NON_REPLAYABLE:hardware_flash"),
])
def test_non_retryable_requests_are_denied_with_a_reason(env, cls, replay, op, reason):
    d = R.RetryAdmission(CREStore(env / "i.sqlite3"), pol()).admit("op", failure_class=cls, replay_class=replay,
                                                                    op_class=op)
    assert not d.allowed and d.reason.startswith(reason)


def test_backoff_is_honoured_and_budgets_deny(env):
    adm = R.RetryAdmission(CREStore(env / "i.sqlite3"), pol())
    first = adm.admit("op", failure_class="TRANSIENT_DEPENDENCY", replay_class="REPLAY_SAFE", now=100.0)
    early = adm.admit("op", failure_class="TRANSIENT_DEPENDENCY", replay_class="REPLAY_SAFE", now=100.5)
    assert first.allowed and not early.allowed and early.reason.startswith("BACKOFF_PENDING")
    assert adm.admit("op2", failure_class="TRANSIENT_DEPENDENCY", replay_class="REPLAY_SAFE",
                     budget_tokens_left=0).reason == "TOKEN_BUDGET_EXHAUSTED"


# ---- CRE-T012 / AT-009 -------------------------------------------------------------------------------------------
def test_breaker_opens_blocks_during_cooldown_and_probes_in_half_open(env):
    store = CREStore(env / "i.sqlite3")
    br = R.Breaker(store, pol())
    adm = R.RetryAdmission(store, pol())
    calls = 0
    for i in range(50):  # failure storm against one dependency
        if br.allow("mcp", now=1000.0 + i):
            calls += 1
            br.record_failure("mcp", now=1000.0 + i)
    assert calls == br.threshold and br.state("mcp")["state"] == "OPEN"  # throttled after the threshold
    d = adm.admit("x", failure_class="TRANSIENT_DEPENDENCY", replay_class="REPLAY_SAFE", dependency="mcp",
                  breaker=br, now=1100.0)
    assert d.reason == "CIRCUIT_OPEN:mcp"
    later = 1000.0 + br.cooldown + 60
    assert br.allow("mcp", now=later) and not br.allow("mcp", now=later + 1)  # exactly one probe
    br.record_failure("mcp", now=later + 2)
    assert br.state("mcp")["state"] == "OPEN"
    assert br.allow("mcp", now=later + 2 + br.cooldown + 1)
    br.record_success("mcp")
    assert br.state("mcp")["state"] == "CLOSED"
    with sqlite3.connect(store.path) as c:
        hist = [r[0] for r in c.execute("select to_state from cre_breaker_history where dependency='mcp' order by seq")]
    assert hist == ["OPEN", "HALF_OPEN", "OPEN", "HALF_OPEN", "CLOSED"]


# ---- CRE-T013 / AT-010 -------------------------------------------------------------------------------------------
def _grab(args):
    db, owner = args
    from forge_factory.reliability.recovery import ScopeLeases
    from forge_factory.reliability.store import CREStore
    return ScopeLeases(CREStore(db)).acquire("incident:inc-1", owner, 120)


def test_concurrent_ticks_yield_exactly_one_lease_and_fabro_down_uses_the_external_worker(env):
    db = env / "i.sqlite3"
    CREStore(db)
    with mp.get_context("spawn").Pool(6) as pool:
        got = pool.map(_grab, [(db, f"sup-{i}") for i in range(6)])
    assert sum(got) == 1
    st = IncidentStore(db)
    inc, _ = st.open_or_dedup("fabro:READINESS_FAILURE:-:0.4", "fabro", "READINESS_FAILURE")
    st.transition(inc["incident_id"], "TRIAGED")
    marker = env / "worker"
    res = dispatch(st.must(inc["incident_id"]), st, fabro_healthy=False,
                   launcher=[sys.executable, "-c", f"open({str(marker)!r},'w').write('ok')"])
    for _ in range(50):
        if marker.exists():
            break
        time.sleep(0.1)
    assert res["path"] == "external_local_worker" and marker.read_text() == "ok"  # no Fabro needed


# ---- CRE-T014 / AT-011 -------------------------------------------------------------------------------------------
def test_crash_after_side_effect_never_duplicates_a_non_replayable_action(env):
    store = CREStore(env / "i.sqlite3")
    j = R.SideEffectJournal(store, pol())
    effects = []

    def flash_then_crash(key):
        effects.append(key)
        raise KeyboardInterrupt("power loss before acknowledgement")

    with pytest.raises(KeyboardInterrupt):
        j.perform("flash:board-1", "hardware_flash", "REPLAY_SAFE", flash_then_crash)  # policy floor: NON_REPLAYABLE
    again = R.SideEffectJournal(CREStore(env / "i.sqlite3"), pol()).perform(
        "flash:board-1", "hardware_flash", "REPLAY_SAFE", lambda k: effects.append(k))
    assert again["status"] == "REQUIRES_OFFLINE_ATTENTION" and effects == ["flash:board-1"]  # executed exactly once
    calls = []
    with pytest.raises(KeyboardInterrupt):
        j.perform("upload:1", "artifact_upload", "REPLAY_WITH_IDEMPOTENCY_KEY",
                  lambda k: (calls.append(k), (_ for _ in ()).throw(KeyboardInterrupt()))[0])
    ok = j.perform("upload:1", "artifact_upload", "REPLAY_WITH_IDEMPOTENCY_KEY", lambda k: calls.append(k) or "rcpt")
    assert ok["status"] == "DONE" and calls == ["upload:1", "upload:1"]  # same idempotency key on resume
    assert j.perform("upload:1", "artifact_upload", "REPLAY_WITH_IDEMPOTENCY_KEY", lambda k: 1 / 0)["status"] == \
        "ALREADY_DONE"
    with pytest.raises(R.RecoveryError):
        j.perform("x", "op", "MAYBE", lambda k: None)


@pytest.fixture
def private_launch(env):
    from forge_factory.fabro.private_observation import ExpectedRun, ObservedRun, PrivateFabroInstance

    store = CREStore(env / "private-cre.sqlite3")
    boot = R.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    namespace = os.readlink("/proc/self/ns/net")
    instance = PrivateFabroInstance("http://127.0.0.1:38001", "fixture", 10, boot, "1", os.getuid(), namespace,
                                    "/fixture/fabro", "0" * 64, (1, 2), "/fixture/store", (1, 3), (1, 4), "5")
    expected = ExpectedRun("WO-PRIVATE", "order_a1", "fixture-job", "nonce_1", "/fixture/workspace", "a" * 64)
    identity = store.path.stat()
    binding = R.PrivateLaunchBinding("afo-fixture", "b" * 64, 1, (2, 1), (identity.st_dev, identity.st_ino), (2, 2),
                                     expected, instance)

    def observe(run_id="r" * 128):
        labels = (("forge", expected.work_order), ("afo_attempt", expected.attempt_id),
                  ("afo_agent", expected.job_id), ("afo_nonce", expected.nonce))
        return ObservedRun(instance, run_id, "succeeded", expected.workspace, labels, expected.graph_sha256,
                           time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME))

    return store, R.SideEffectJournal(store, pol()), binding, observe


def test_bound_launch_keeps_legacy_digest_and_names_preparation(private_launch):
    from dataclasses import replace

    _, _, binding, _ = private_launch
    instance = replace(binding.instance, boot_id="fixture-boot", uid=1000, network_namespace="net:[1]")
    legacy = replace(binding, instance=instance, journal_id=(3, 5))
    prepared = replace(legacy, preparation=R.PrivateLaunchPreparation("c" * 64, (4, 6), "d" * 64))
    assert legacy.sha256() == "700717d4ef9b05c867dd668d8b87d7a5b466fb19914e08518d5240f99733fd99"
    assert prepared.sha256() == "fdce574ff7ab4c41c68d189f087aa1a6774ecb60048554ba6f888c4c0d9f15ea"
    witnessed = replace(prepared, preparation=replace(prepared.preparation, authority_sha256="e" * 64))
    assert witnessed.sha256() == "b6419779d6701410803b0d56848e9aa9a3e0ca9b50e63a8841c680e047d0eff0"


def test_witnessed_pending_refuses_stripped_authority(private_launch):
    from dataclasses import replace

    store, _, legacy, _ = private_launch
    prepared = replace(legacy, preparation=R.PrivateLaunchPreparation("c" * 64, (4, 6), "d" * 64))
    witnessed = replace(prepared, preparation=replace(prepared.preparation, authority_sha256="e" * 64))
    with store.conn() as c:
        assert R.SideEffectJournal.begin_private_launch_in(c, prepared, lambda: None, pol())
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_HISTORY_CONFLICT"):
            R.SideEffectJournal.private_pending_authority(c, witnessed)
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUTHORITY_INVALID"):
            R.SideEffectJournal.begin_private_launch_in(c, witnessed, lambda: None, pol())


def test_private_pending_verifier_requires_exact_canonical_audit(private_launch):
    from dataclasses import replace

    store, journal, binding, _ = private_launch
    binding = replace(binding, preparation=R.PrivateLaunchPreparation("c" * 64, (4, 6), "d" * 64))
    with store.conn() as c:
        assert journal.begin_private_launch_in(c, binding, lambda: None, pol())
        journal.verify_private_pending(c, binding, pol())
        c.execute("DROP TRIGGER cre_events_no_update")
        c.execute("UPDATE cre_events SET ts_utc='2025-01-01T00:00:00Z'")
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUDIT_CONFLICT"):
            journal.verify_private_pending(c, binding, pol())


@pytest.mark.parametrize("outcome", (None, "DONE", "FAILED", "REQUIRES_OFFLINE_ATTENTION"))
def test_scoped_cre_confirmation_binds_run_to_audit_and_replays(private_launch, outcome):
    store, journal, binding, observe = private_launch
    with store.conn() as c:
        assert journal.begin_private_launch_in(c, binding, lambda: None, pol())
        if outcome:
            assert journal.note_private_launch(c, binding, lambda: None, outcome, "r" * 128 if outcome == "DONE" else None)
        assert journal.confirm_private_launch_in(c, binding, lambda: None, pol(), observe())
        assert not journal.confirm_private_launch_in(c, binding, lambda: None, pol(), observe())
        receipts = journal.private_confirmation_history(c, binding, pol())
        assert len(receipts) == (3 if outcome else 2)
        assert receipts[-1] == {"kind": "confirmed", "binding_sha256": binding.sha256(), "run_id": "r" * 128}
        records = [json.loads(row[0]) for row in c.execute("SELECT record FROM cre_events")]
        confirmed, = [event for event in records if event["payload"]["receipt_kind"] == "confirmed"]
        assert confirmed["payload"]["confirmation_receipt_sha256"] == R.sha256_bytes(R.canonical_json(receipts[-1]))
        assert confirmed["evidence_sha256"] == binding.sha256()
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_HISTORY_CONFLICT"):
            journal.confirm_private_launch_in(c, binding, lambda: None, pol(), observe("other"))


@pytest.mark.parametrize("orphan_type", ["predicted", "unexpected", "misindexed"])
def test_scoped_cre_confirmation_refuses_orphan_audit(private_launch, orphan_type):
    store, journal, binding, observe = private_launch
    with store.conn() as c:
        assert journal.begin_private_launch_in(c, binding, lambda: None, pol())
        orphan = journal._private_event(binding, binding.sha256(), pol(), "confirmed", run_id="r" * 128)
        if orphan_type != "predicted":
            orphan["event_id"] = R.E.event_id("cre.side_effect", "unexpected-audit-id")
        if orphan_type == "misindexed":
            c.execute("INSERT INTO cre_events(event_id,type,ts_utc,record) VALUES (?,?,?,?)",
                      (orphan["event_id"], "cre.policy_decision", orphan["ts_utc"], R.canonical_json(orphan).decode()))
        else:
            assert CREStore._insert_event(c, orphan)
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUDIT_CONFLICT"):
            journal.confirm_private_launch_in(c, binding, lambda: None, pol(), observe())
        assert c.execute("SELECT status FROM cre_side_effects").fetchall()[0][0] == "PENDING"


def test_prelaunch_audit_absence_checks_other_nonces_for_same_attempt(private_launch):
    from dataclasses import replace

    store, journal, binding, _ = private_launch
    with store.conn() as c:
        journal.verify_private_launch_audit_absent(c, binding.expected.attempt_id, binding.expected.nonce)
        other = replace(binding, expected=replace(binding.expected, nonce="different_nonce"))
        orphan = journal._private_event(other, other.sha256(), pol(), "pending")
        assert CREStore._insert_event(c, orphan)
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUDIT_CONFLICT"):
            journal.verify_private_launch_audit_absent(c, binding.expected.attempt_id, binding.expected.nonce)


def test_pre_send_reader_allows_unrelated_effect_and_audit_in_retained_snapshot(private_launch):
    store, journal, unrelated, _ = private_launch
    attempt = "afo-" + "1" * 16 + "-a1"
    with store.conn() as c:
        assert journal.begin_private_launch_in(c, unrelated, lambda: None, pol())
        audit = R.E.build("cre.retry_decided", "unrelated-retry", {"allowed": False}, policy_sha256=pol().sha256,
                          correlation_id=unrelated.key)
        assert CREStore._insert_event(c, audit)
        c.execute(
            "INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
            ("unrelated-upload", "artifact_upload", "NON_REPLAYABLE", "PENDING", audit["ts_utc"], None),
        )
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_BINDING_INVALID"):
            journal.verify_private_pre_send_absent(c, attempt)
        c.execute("BEGIN")
        journal.verify_private_pre_send_absent(c, attempt)
        journal.verify_private_pre_send_absent(c, attempt, "2" * 32)
        assert c.execute("SELECT COUNT(*) FROM cre_side_effects").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM cre_events").fetchone()[0] == 2


@pytest.mark.parametrize("kind", R._PRIVATE_LAUNCH_STATES)
def test_pre_send_reader_preserves_every_original_audit_id(private_launch, kind):
    store, journal, _, _ = private_launch
    attempt = "afo-" + "1" * 16 + "-a1"
    nonce = "2" * 32
    audit = R.E.build("cre.side_effect", "unrelated-upload", {
        "op_class": "artifact_upload", "replay_class": "REPLAY_SAFE", "state": "DONE",
    }, policy_sha256=pol().sha256, correlation_id="unrelated-upload")
    audit["event_id"] = R.E.event_id("cre.side_effect", f"{R._PRIVATE_LAUNCH_PREFIX}{attempt}:{nonce}|{kind}")
    with store.conn() as c:
        assert CREStore._insert_event(c, audit)
        c.execute("BEGIN")
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUDIT_CONFLICT"):
            journal.verify_private_pre_send_absent(c, attempt, nonce)


@pytest.mark.parametrize("scope", ["audit_without_nonce", "effect_alternate_nonce", "duplicate_audit", "oversized_audit"])
def test_pre_send_reader_holds_effect_or_audit_ambiguity(private_launch, scope):
    from dataclasses import replace

    store, journal, unrelated, _ = private_launch
    attempt = "afo-" + "1" * 16 + "-a1"
    alternate = replace(unrelated, expected=replace(unrelated.expected, attempt_id=attempt, nonce="3" * 32))
    with store.conn() as c:
        if scope == "effect_alternate_nonce":
            assert journal.begin_private_launch_in(c, alternate, lambda: None, pol())
        elif scope == "audit_without_nonce":
            assert CREStore._insert_event(c, journal._private_event(alternate, alternate.sha256(), pol(), "pending"))
        else:
            audit = journal._private_event(unrelated, unrelated.sha256(), pol(), "pending")
            raw = R.canonical_json(audit).decode()
            if scope == "duplicate_audit":
                raw = '{"correlation_id":"private-scope-altered",' + raw[1:]
            else:
                raw += " " * R._PRE_SEND_AUDIT_BYTES
            c.execute("INSERT INTO cre_events(event_id,type,ts_utc,record) VALUES (?,?,?,?)",
                      (audit["event_id"], audit["type"], audit["ts_utc"], raw))
        c.execute("BEGIN")
        error = "PRIVATE_LAUNCH_HISTORY_CONFLICT" if scope == "effect_alternate_nonce" else "PRIVATE_LAUNCH_AUDIT_CONFLICT"
        with pytest.raises(R.RecoveryError, match=error):
            journal.verify_private_pre_send_absent(c, attempt, None if scope == "audit_without_nonce" else "2" * 32)


def test_pre_send_reader_refuses_inventory_beyond_the_proof_limit(private_launch, monkeypatch):
    store, journal, unrelated, _ = private_launch
    monkeypatch.setattr(R, "_PRE_SEND_INVENTORY_LIMIT", 1)
    with store.conn() as c:
        for kind in ("pending", "unknown"):
            assert CREStore._insert_event(c, journal._private_event(unrelated, unrelated.sha256(), pol(), kind))
        c.execute("BEGIN")
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_INVENTORY_LIMIT"):
            journal.verify_private_pre_send_absent(c, "afo-" + "1" * 16 + "-a1")


def test_pre_send_reader_holds_private_audit_with_truncated_correlation(private_launch):
    from dataclasses import replace

    store, journal, unrelated, _ = private_launch
    long_binding = replace(unrelated, expected=replace(unrelated.expected, nonce="3" * 128))
    audit = journal._private_event(long_binding, long_binding.sha256(), pol(), "pending")
    assert audit["correlation_id"] != long_binding.key
    with store.conn() as c:
        assert CREStore._insert_event(c, audit)
        c.execute("BEGIN")
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUDIT_CONFLICT"):
            journal.verify_private_pre_send_absent(c, "afo-" + "1" * 16 + "-a1")


@pytest.mark.parametrize("oversize", ["effect_metadata", "effect_receipt", "audit_metadata"])
def test_pre_send_reader_holds_oversized_sql_fields_even_when_unrelated(private_launch, oversize):
    store, journal, _, _ = private_launch
    attempt = "afo-" + "1" * 16 + "-a1"
    large_metadata = "x" * (R._PRE_SEND_METADATA_BYTES + 1)
    with store.conn() as c:
        if oversize == "audit_metadata":
            c.execute("INSERT INTO cre_events(event_id,type,ts_utc,record) VALUES (?,?,?,?)",
                      (large_metadata, "cre.side_effect", "2026-01-01T00:00:00Z", "{}"))
        else:
            operation = large_metadata if oversize == "effect_metadata" else "artifact_upload"
            receipt = "x" * (R._PENDING_RECEIPT_LIMIT + 1) if oversize == "effect_receipt" else None
            c.execute("INSERT INTO cre_side_effects(idem_key,op_class,replay_class,status,at,receipt) VALUES (?,?,?,?,?,?)",
                      ("unrelated-upload", operation, "NON_REPLAYABLE", "PENDING", "2026-01-01T00:00:00Z", receipt))
        c.execute("BEGIN")
        error = "PRIVATE_LAUNCH_AUDIT_CONFLICT" if oversize == "audit_metadata" else "PRIVATE_LAUNCH_HISTORY_CONFLICT"
        with pytest.raises(R.RecoveryError, match=error):
            journal.verify_private_pre_send_absent(c, attempt)


@pytest.mark.parametrize("conflict", ("oversized_audit", "alternate_nonce", "unrelated_audit"))
def test_retained_history_preflights_conflicts_before_incumbent_reader(private_launch, monkeypatch, conflict):
    from dataclasses import replace

    store, journal, binding, _ = private_launch
    expected = replace(binding.expected, attempt_id="afo-" + "1" * 16 + "-a1", nonce="2" * 32)
    original = replace(binding, expected=expected,
                       preparation=R.PrivateLaunchPreparation("c" * 64, (4, 6), "d" * 64, "e" * 64))

    def unexpected(*args):
        pytest.fail("Conflicting retained history reached the incumbent reader")

    monkeypatch.setattr(R.SideEffectJournal, "private_confirmation_history", unexpected)
    with store.conn() as c:
        alternate = replace(binding, expected=replace(expected, nonce="3" * 32))
        if conflict == "oversized_audit":
            c.execute("INSERT INTO cre_events(event_id,type,ts_utc,record) VALUES (?,?,?,?)",
                      ("other", "cre.side_effect", "2026-01-01T00:00:00Z", " " * (R._PRE_SEND_AUDIT_BYTES + 1)))
        elif conflict == "alternate_nonce":
            assert journal.begin_private_launch_in(c, alternate, lambda: None, pol())
        else:
            assert CREStore._insert_event(c, journal._private_event(alternate, alternate.sha256(), pol(), "pending"))
        c.execute("BEGIN")
        error = "PRIVATE_LAUNCH_HISTORY_CONFLICT" if conflict == "alternate_nonce" else "PRIVATE_LAUNCH_AUDIT_CONFLICT"
        with pytest.raises(R.RecoveryError, match=error):
            journal.verify_private_retained_history(c, original, pol())


def test_scoped_confirmation_refuses_stale_observation_and_corrupt_confirmed_audit(private_launch):
    from dataclasses import replace

    store, journal, binding, observe = private_launch
    with store.conn() as c:
        assert journal.begin_private_launch_in(c, binding, lambda: None, pol())
        proof = observe()
        stale = replace(proof, observed_boottime=proof.observed_boottime - 2)
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_OBSERVATION_STALE"):
            journal.confirm_private_launch_in(c, binding, lambda: None, pol(), stale)
        assert journal.confirm_private_launch_in(c, binding, lambda: None, pol(), observe())
        c.execute("DROP TRIGGER cre_events_no_update")
        c.execute("UPDATE cre_events SET ts_utc='2025-01-01T00:00:00Z' WHERE event_id=?",
                  (R.E.event_id("cre.side_effect", f"{binding.key}|confirmed"),))
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUDIT_CONFLICT"):
            journal.confirm_private_launch_in(c, binding, lambda: None, pol(), observe())


def test_scoped_confirmation_obtains_exclusive_lock_before_checking_observation(private_launch):
    import sqlite3

    store, journal, binding, observe = private_launch
    with store.conn() as writer:
        assert writer.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
        writer.execute("PRAGMA busy_timeout=0")
        assert journal.begin_private_launch_in(writer, binding, lambda: None, pol())
        with store.conn() as reader:
            reader.execute("BEGIN")
            assert reader.execute("SELECT COUNT(*) FROM cre_side_effects").fetchone()[0] == 1
            with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                journal.confirm_private_launch_in(
                    writer, binding, lambda: pytest.fail("Confirmation started before exclusive custody"), pol(), observe(),
                )
            assert reader.execute("SELECT COUNT(*) FROM cre_side_effects").fetchone()[0] == 1
            reader.execute("ROLLBACK")
        assert journal.confirm_private_launch_in(writer, binding, lambda: None, pol(), observe())


def test_private_launch_two_writers_commit_only_one_pending(private_launch):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace

    store, journal, binding, observe = private_launch

    def claim():
        with store.conn() as c:
            return journal.begin_private_launch(c, binding, lambda: None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: claim(), range(2))) == [False, True]
    rebound = replace(binding, expected=replace(binding.expected, nonce="another"))
    with store.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM cre_events").fetchone()[0] == 1
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_NONCE_CONFLICT"):
            journal.begin_private_launch(c, rebound, lambda: None)
    # An underscore in the first attempt is literal. This is a different attempt.
    different = replace(binding, expected=replace(binding.expected, attempt_id="orderXa1"))
    with store.conn() as c:
        assert journal.begin_private_launch(c, different, lambda: None)


@pytest.mark.parametrize("outcome", [None, "DONE", "FAILED", "REQUIRES_OFFLINE_ATTENTION"])
def test_private_launch_confirms_exact_original_once_after_restart(private_launch, outcome):
    from dataclasses import replace

    store, journal, binding, observe = private_launch
    with store.conn() as c:
        assert journal.begin_private_launch(c, binding, lambda: None)
        if outcome:
            run_id = "r" * 128 if outcome == "DONE" else None
            assert journal.note_private_launch(c, binding, lambda: None, outcome, run_id)
            assert not journal.note_private_launch(c, binding, lambda: None, outcome, run_id)
    restarted_store = CREStore(store.path)
    restarted = R.SideEffectJournal(restarted_store, pol())
    with restarted_store.conn() as c:
        assert not restarted.begin_private_launch(c, binding, lambda: None)
        wrong = replace(observe(), instance=replace(binding.instance, pid=11))
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_OBSERVATION_MISMATCH"):
            restarted.confirm_private_launch(c, binding, lambda: None, wrong)
        assert restarted.confirm_private_launch(c, binding, lambda: None, observe())
        assert not restarted.confirm_private_launch(c, binding, lambda: None, observe())
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_HISTORY_CONFLICT"):
            restarted.confirm_private_launch(c, binding, lambda: None, observe("other"))
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_BINDING_REQUIRED"):
            restarted.perform(binding.key, "workorder_launch", "REPLAY_SAFE", lambda key: pytest.fail(key))
        rows = [json.loads(row[0]) for row in c.execute("SELECT receipt FROM cre_side_effects ORDER BY seq")]
        assert rows[0]["kind"] == "pending" and rows[-1]["kind"] == "confirmed"
        assert rows[-1]["run_id"] == "r" * 128
        assert rows[0]["binding_sha256"] == rows[-1]["binding_sha256"]
        assert len(rows) == (3 if outcome else 2) == c.execute("SELECT COUNT(*) FROM cre_events").fetchone()[0]


def test_private_launch_owner_or_audit_collision_rolls_back_both_rows(private_launch):
    store, journal, binding, observe = private_launch
    checks = iter([True, False])
    with store.conn() as c:
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_OWNER_REFUSED"):
            journal.begin_private_launch(c, binding, lambda: next(checks))
        assert c.execute("SELECT COUNT(*) FROM cre_side_effects").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM cre_events").fetchone()[0] == 0
        c.execute("INSERT INTO cre_events(event_id,type,ts_utc,record) VALUES (?,?,?,?)",
                  (R.E.event_id("cre.side_effect", f"{binding.key}|pending"), "cre.side_effect", R.utc_now(), "{}"))
        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_AUDIT_CONFLICT"):
            journal.begin_private_launch(c, binding, lambda: None)
        assert c.execute("SELECT COUNT(*) FROM cre_side_effects").fetchone()[0] == 0


@pytest.mark.parametrize("clock", ["observed_monotonic", "observed_boottime"])
def test_private_launch_refuses_stale_or_future_observations_and_rechecks_at_commit(private_launch, clock, monkeypatch):
    from dataclasses import replace

    store, journal, binding, observe = private_launch
    with store.conn() as c:
        assert journal.begin_private_launch(c, binding, lambda: None)
        for offset in (-5, 5):
            proof = observe()
            with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_OBSERVATION_STALE"):
                journal.confirm_private_launch(c, binding, lambda: None,
                                               replace(proof, **{clock: getattr(proof, clock) + offset}))
        proof = observe()
        checks = iter([0, 5])
        real_monotonic = R.time.monotonic
        real_boottime = R.time.clock_gettime

        def recheck():
            shift = next(checks)
            if clock == "observed_monotonic":
                monkeypatch.setattr(R.time, "monotonic", lambda: real_monotonic() + shift)
            else:
                monkeypatch.setattr(R.time, "clock_gettime", lambda value: real_boottime(value) + shift)

        with pytest.raises(R.RecoveryError, match="PRIVATE_LAUNCH_OBSERVATION_STALE"):
            journal.confirm_private_launch(c, binding, recheck, proof)
        assert c.execute("SELECT COUNT(*) FROM cre_side_effects").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM cre_events").fetchone()[0] == 1


# ---- CRE-T015 / AT-012 -------------------------------------------------------------------------------------------
class HealthyProbes:
    def all(self, db):
        return [P.Sample("fabro", "fabro_readiness", "HEALTHY"), P.Sample("gpu", "gpu", "UNKNOWN")]


class BrokenProbes:
    def all(self, db):
        return [P.Sample("evidence_store", "evidence_store_writable", "DOWN", fault_type="DISK_PRESSURE",
                         detail="No space left on device")]


def test_100_healthy_polls_with_cre_make_zero_model_calls_and_change_nothing(env):
    S.install_model_guard()
    S.MODEL_CALLS["blocked_attempts"] = 0
    sup = S.Supervisor(S.load_policy(), HealthyProbes(), home=env / "sup", finalizer_enabled=False)
    sup.poll_once()
    db = sup.store.path
    snap = lambda: [sqlite3.connect(db).execute(f"select count(*) from {t}").fetchone()[0]  # noqa: E731
                    for t in ("cre_events", "cre_breakers", "cre_recovery", "cre_failure_observations")]
    before = snap()
    for _ in range(100):
        h = sup.poll_once()
    assert h["model_calls"] == 0 and h["model_tokens"] == 0 and h["status"] == "HEALTHY"
    assert snap() == before == [0, 0, 0, 0]  # closure: healthy polling leaves healthy state unchanged
    assert sup.cre is not None


def test_permanent_unfixable_fault_terminates_in_offline_attention(env):
    sup = S.Supervisor(S.load_policy(), BrokenProbes(), home=env / "sup", finalizer_enabled=False)
    for _ in range(5):
        sup.poll_once()
    [inc] = sup.store.all()  # live finding: the 002 router opened one new incident per poll for an unbroken fault
    assert inc["state"] == "REQUIRES_OFFLINE_ATTENTION"
    ctl = R.RecoveryController(CREStore(sup.store.path), RP.load())
    rec = ctl.get(f"incident:{inc['incident_id']}")
    assert rec["state"] == "REQUIRES_OFFLINE_ATTENTION" and rec["failure_class"] == "INFRASTRUCTURE"
    assert R.Breaker(CREStore(sup.store.path), RP.load()).state("evidence_store")["state"] == "OPEN"


def test_a_cre_failure_never_stops_supervision(env, monkeypatch):
    from forge_factory.reliability import supervisor_hook as H

    monkeypatch.setattr(H.CREHook, "on_poll", lambda *a, **k: 1 / 0)
    sup = S.Supervisor(S.load_policy(), HealthyProbes(), home=env / "sup", finalizer_enabled=False)
    assert sup.poll_once()["status"] == "HEALTHY"
    evs = [json.loads(x) for x in (env / "ev/factory-events.jsonl").read_text().splitlines()]
    assert any("cre hook degraded: ZeroDivisionError" in e["message"] for e in evs)


# ---- CRE-T016 / AT-013 -------------------------------------------------------------------------------------------
def test_fsm_property_every_signal_sequence_terminates_within_the_bound(env):
    store = CREStore(env / "i.sqlite3")
    ctl = R.RecoveryController(store, pol())
    bound = 3 * (ctl.max_retries + ctl.max_repairs) + 4
    rng = random.Random(20261016)
    seen_terminal = set()
    for case in range(300):
        cls = rng.choice(["TRANSIENT_DEPENDENCY", "INFRASTRUCTURE", "PRODUCT_QUALITY", "POLICY_SECURITY", "UNKNOWN"])
        scope = f"s{case}"
        ctl.open(scope, cls)
        for _ in range(200):
            rec = ctl.step(scope, rng.choice(R.SIGNALS), repairable=rng.random() < 0.8)
            if rec["state"] in R.TERMINAL:
                break
        h = ctl.history(scope)
        assert rec["state"] in R.TERMINAL, (cls, h)
        assert len(h) <= bound
        assert all(x["to_state"] in R.TRANSITIONS[x["from_state"]] for x in h)
        retries = sum(x["to_state"] == "RETRY_SCHEDULED" for x in h)
        repairs = sum(x["to_state"] == "REPAIR_DISPATCHED" for x in h)
        assert retries <= ctl.max_retries and repairs <= ctl.max_repairs
        if cls in ("PRODUCT_QUALITY", "POLICY_SECURITY", "UNKNOWN"):
            assert retries == repairs == 0  # never retried or repaired by infrastructure recovery
        assert ctl.step(scope, "fault")["state"] == rec["state"]  # absorbing
        seen_terminal.add(rec["state"])
    assert seen_terminal == R.TERMINAL
    covered = {(x["from_state"], x["to_state"]) for s in range(300) for x in ctl.history(f"s{s}")}
    table = {(a, b) for a, bs in R.TRANSITIONS.items() for b in bs}
    assert len(covered) >= 0.8 * len(table), sorted(table - covered)


def test_invalid_transition_restart_and_store_outage_fail_closed(env):
    db = env / "i.sqlite3"
    ctl = R.RecoveryController(CREStore(db), pol())
    ctl.open("x", "INFRASTRUCTURE")
    with pytest.raises(R.RecoveryError, match="INVALID_TRANSITION"):
        ctl._move(ctl.get("x"), "RECOVERED", "skip the checks")
    for sig in ("fault", "fault", "unhealthy"):
        ctl.step("x", sig)
    restarted = R.RecoveryController(CREStore(db), pol())  # supervisor watchdog restart: budgets continue
    for _ in range(20):
        restarted.step("x", "unhealthy")
    h = restarted.history("x")
    assert sum(x["to_state"] == "REPAIR_DISPATCHED" for x in h) == restarted.max_repairs
    assert restarted.get("x")["state"] == "REQUIRES_OFFLINE_ATTENTION"
    os.chmod(db, 0o444)  # partial store outage: read-only evidence store
    try:
        ro = R.RecoveryController.__new__(R.RecoveryController)
        ro.s, ro.p, ro.max_retries, ro.max_repairs, ro.max_transitions = CREStore.__new__(CREStore), pol(), 2, 2, 20
        ro.s.path = db
        with pytest.raises(sqlite3.OperationalError):
            ro.open("y", "INFRASTRUCTURE")
        assert ro.get("y") is None  # nothing was claimed as recovered
    finally:
        os.chmod(db, 0o644)


def test_unbroken_fault_is_one_incident_but_a_recurrence_after_recovery_is_new(env):
    probes = BrokenProbes()
    sup = S.Supervisor(S.load_policy(), probes, home=env / "sup", finalizer_enabled=False)
    for _ in range(4):
        sup.poll_once()
    assert len(sup.store.all()) == 1
    sup.probes = HealthyProbes()
    for _ in range(S.load_policy()["thresholds"]["stable_polls_for_recovery"]):
        sup.poll_once()
    sup.probes = probes
    sup.poll_once()
    newest, first = sup.store.all()  # newest first
    assert newest["previous_incident_id"] == first["incident_id"]  # recurrence is linked, history kept
